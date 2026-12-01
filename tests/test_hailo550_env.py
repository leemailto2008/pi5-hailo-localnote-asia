# -*- coding: utf-8 -*-
"""HailoRT 5.5.0 切換用的環境變數：PI5_HAILO_MODEL 換 LLM、PI5_WHISPER_HEF 排在 Whisper HEF 候選第一個；沒設時和原本一樣。"""
import importlib
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _reload(name, monkeypatch, **env):
    for k in ("PI5_HAILO_MODEL", "PI5_HAILO_MODEL_LIVE", "PI5_WHISPER_HEF", "PI5_HAILO_PROMPT_ESCAPE"):
        monkeypatch.delenv(k, raising=False)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    sys.modules.pop(name, None)
    return importlib.import_module(name)


@pytest.fixture(autouse=True)
def _paths(monkeypatch):
    monkeypatch.syspath_prepend(os.path.join(ROOT, "code_dispatcher"))
    monkeypatch.syspath_prepend(ROOT)
    yield
    for name in ("llm_backend", "hailo_whisper.engine"):
        sys.modules.pop(name, None)


def test_hailo_model_default_and_override(monkeypatch):
    assert _reload("llm_backend", monkeypatch).HAILO_MODEL == "qwen3:1.7b"
    lb = _reload("llm_backend", monkeypatch, PI5_HAILO_MODEL="qwen3:4b")
    assert lb.HAILO_MODEL == "qwen3:4b" and lb.HAILO_BACKEND.model == "qwen3:4b"
    assert _reload("llm_backend", monkeypatch, PI5_HAILO_MODEL="  ").HAILO_MODEL == "qwen3:1.7b"


def test_whisper_hef_env_goes_first(monkeypatch):
    default = _reload("hailo_whisper.engine", monkeypatch).HailoWhisperEngine.CANDIDATE_HEF_PATHS
    assert default[0] == "/home/pi/models/hailo10h/Whisper-Small.hef"
    eng = _reload("hailo_whisper.engine", monkeypatch, PI5_WHISPER_HEF="/x/Whisper-Small-550.hef")
    assert eng.HailoWhisperEngine.CANDIDATE_HEF_PATHS == ["/x/Whisper-Small-550.hef"] + default


def test_prompt_escape_switch(monkeypatch):
    msgs = [{"role": "user", "content": "a\nb\x07"}]
    lb = _reload("llm_backend", monkeypatch)
    assert lb.HAILO_BACKEND.build_chat_payload(msgs, stream=False)["messages"][0]["content"] == "a\\nb"   # 5.3.0：預先跳脫
    monkeypatch.setenv("PI5_HAILO_PROMPT_ESCAPE", "0")
    sys.modules.pop("llm_backend", None)
    lb = importlib.import_module("llm_backend")
    assert lb.HAILO_BACKEND.build_chat_payload(msgs, stream=False)["messages"][0]["content"] == "a\nb"
    assert lb.CPU_BACKEND.build_chat_payload(msgs, stream=False)["messages"][0]["content"] == "a\nb\x07"


def _model_sent(lb):
    return lb.HAILO_BACKEND.build_chat_payload([{"role": "user", "content": "hi"}], stream=False)["model"]


def test_live_phase_model_switch(monkeypatch):
    # 選項 B：錄音中用 PI5_HAILO_MODEL_LIVE，錄音後換回 PI5_HAILO_MODEL；CPU 不受影響
    lb = _reload("llm_backend", monkeypatch, PI5_HAILO_MODEL="qwen3:4b", PI5_HAILO_MODEL_LIVE="qwen3:1.7b")
    assert _model_sent(lb) == "qwen3:4b"
    assert lb.set_hailo_live_phase(True) is True
    assert _model_sent(lb) == "qwen3:1.7b" and lb.HAILO_BACKEND.label.endswith("qwen3:1.7b")
    assert lb.CPU_BACKEND.active_model == lb.CPU_MODEL
    assert lb.set_hailo_live_phase(True) is False          # 已經是錄音中：不用再預熱
    assert lb.set_hailo_live_phase(False) is True and _model_sent(lb) == "qwen3:4b"


def test_live_phase_is_noop_without_live_model(monkeypatch):
    lb = _reload("llm_backend", monkeypatch, PI5_HAILO_MODEL="qwen3:4b")
    assert lb.set_hailo_live_phase(True) is False and _model_sent(lb) == "qwen3:4b"
    lb = _reload("llm_backend", monkeypatch, PI5_HAILO_MODEL="qwen3:1.7b", PI5_HAILO_MODEL_LIVE="qwen3:1.7b")
    assert lb.set_hailo_live_phase(True) is False


def test_meeting_switch_runs_swap_in_background(monkeypatch):
    _reload("llm_backend", monkeypatch, PI5_HAILO_MODEL="qwen3:4b", PI5_HAILO_MODEL_LIVE="qwen3:1.7b")
    import meeting_minutes as mm
    started = []

    class FakeThread:
        def __init__(self, target, args, daemon, name):
            started.append((target, args, name))

        def start(self):
            pass
    monkeypatch.setattr(mm.threading, "Thread", FakeThread)
    assert mm._switch_hailo_phase(True) == "qwen3:1.7b" and not mm._HAILO_SWAP_DONE.is_set()
    assert mm._switch_hailo_phase(True) is None              # 沒換就不載入
    assert mm._switch_hailo_phase(False) == "qwen3:4b"
    assert [(t, a) for t, a, _ in started] == [(mm._swap_hailo_model, (True,)), (mm._swap_hailo_model, (False,))]
    mm._HAILO_SWAP_DONE.set()


@pytest.mark.parametrize("live, prewarm_ok, expect_reset", [
    (True, True, False),     # 錄音開始換小模型：直接換成功就不重置 (不暫停即時稿)
    (True, False, True),     # 直接換失敗才重置
    (False, True, True),     # 錄音結束換大模型：一律重置後再載入 (12-02 直接換兩次都 HAILO_COMMUNICATION_CLOSED)
])
def test_swap_hailo_model_resets_group_when_needed(monkeypatch, live, prewarm_ok, expect_reset):
    lb = _reload("llm_backend", monkeypatch, PI5_HAILO_MODEL="qwen3:4b", PI5_HAILO_MODEL_LIVE="qwen3:1.7b")
    import meeting_minutes as mm
    import npu_share
    resets = []
    monkeypatch.setattr(lb, "prewarm_hailo", lambda **kw: prewarm_ok)
    monkeypatch.setattr(npu_share, "reset_now", lambda reason, prewarm=None: resets.append(reason) or True)
    mm._HAILO_SWAP_DONE.clear()
    mm._swap_hailo_model(live)
    assert bool(resets) is expect_reset and mm._HAILO_SWAP_DONE.is_set()
