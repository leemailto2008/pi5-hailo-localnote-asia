"""紀要翻譯 (/api/translate) 遇到錄音：輪流 NPU 模式、那場錄音要用 Whisper 時不送 LLM 請求 (會把 LLM 載回 NPU，Whisper 整場開不了)；
翻到一半開始錄音時 CPU 那路要停 (錄音中禁止 CPU 推論)。和 test_npu_tail_whisper.py 同一個問題的另一個入口 (12-24)。"""
import asyncio
import os
import sys
import types

import pytest

os.environ.setdefault("XDG_RUNTIME_DIR", "/run/user/1000")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "code_dispatcher"))

from fastapi import HTTPException  # noqa: E402
import main as main_mod  # noqa: E402
import meeting_minutes as mm  # noqa: E402
import npu_share as ns  # noqa: E402
import transcript_translate as tt  # noqa: E402


@pytest.fixture
def rig(monkeypatch):
    """state：服務狀態；calls：translate_minutes 收到的 use_cpu；begin(whisper)：翻譯途中開始錄音。"""
    r = types.SimpleNamespace(calls=[], status=types.SimpleNamespace(state="done", job="m_1", metrics={}), midway=None)

    def recording(whisper):
        r.status.state = "recording"
        monkeypatch.setattr(mm.minutes_manager, "_npu_llm_released", [whisper], raising=False)
    r.recording = recording

    async def fake_translate(text, target, should_stop=lambda: False, use_cpu=False):
        r.calls.append(use_cpu)
        for k in range(6):
            await asyncio.sleep(0.01)
            if k == 1 and r.midway is not None:
                r.midway, go = None, r.midway
                go()
            if should_stop():
                return {"text": text, "stopped": True}
        return {"text": "translated", "stopped": False}
    monkeypatch.setattr(tt, "translate_minutes", fake_translate)
    monkeypatch.setattr(mm.minutes_manager, "status", r.status)
    monkeypatch.setattr(mm.minutes_manager, "_npu_llm_released", [False], raising=False)
    monkeypatch.setattr(ns, "shared_group", lambda force_refresh=False: None)
    return r


def _translate():
    return asyncio.run(main_mod.post_demo_translate(main_mod.DemoTranslateRequest(text="【摘要】\n• 訓練訂在九月二日", to="en")))


def _refused():
    with pytest.raises(HTTPException) as e:
        _translate()
    return e.value.status_code == 409 and e.value.detail == main_mod.TRANSLATE_NPU_DETAIL


def test_idle_translates_with_both_backends(rig):
    assert _translate()["text"] == "translated" and rig.calls == [True]


def test_refused_while_recording_needs_whisper(rig):
    rig.recording(whisper=True)
    assert _refused() and rig.calls == []


def test_recording_that_keeps_llm_uses_hailo_only(rig):
    """SenseVoice 固定語系、Qwen3-ASR：LLM 整場留在 NPU，照舊可以翻。"""
    rig.recording(whisper=False)
    assert _translate()["text"] == "translated" and rig.calls == [False]


def test_shared_npu_mode_translates_while_recording(rig, monkeypatch):
    monkeypatch.setattr(ns, "shared_group", lambda force_refresh=False: "HAILO_OLLAMA_SHARED")
    rig.recording(whisper=True)
    assert _translate()["text"] == "translated" and rig.calls == [False]


def test_recording_starts_midway_with_whisper(rig):
    rig.midway = lambda: rig.recording(whisper=True)
    assert _refused() and rig.calls == [True]              # 停掉，不再送第二輪


def test_recording_starts_midway_llm_stays(rig):
    """CPU 那路停掉，改只用 Hailo 重翻。"""
    rig.midway = lambda: rig.recording(whisper=False)
    assert _translate()["text"] == "translated" and rig.calls == [True, False]


def test_whisper_takes_npu_during_hailo_only_translation(rig):
    """錄音中才決定要用 Whisper (例如 SenseVoice＋語系自動第一次要比對外語)：進行中的翻譯停掉。"""
    rig.recording(whisper=False)
    rig.midway = lambda: rig.recording(whisper=True)
    assert _refused() and rig.calls == [False]
