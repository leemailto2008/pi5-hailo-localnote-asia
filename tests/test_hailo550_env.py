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
    assert [(t, a[0]) for t, a, _ in started] == [(mm._swap_hailo_model, True), (mm._swap_hailo_model, False)]
    assert started[1][1][1] == started[0][1][1] + 1 == mm._HAILO_SWAP_SEQ[0]   # 每次換模型編號 (只有最新那次做完才算)
    mm._HAILO_SWAP_DONE.set()


@pytest.mark.parametrize("live, prewarm_ok, expect_reset", [
    (True, True, True),      # 錄音開始換小模型：也一律重置後再載入 (12-02 直接換 6/7，失敗那次多花約 20 s)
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


def test_swap_retries_after_running_reset_and_only_latest_sets_done(monkeypatch):
    """閒置換回 1.7B 的重置還在跑就又錄完要換 4B：等前一次重置結束再換一次 (12-04)；較早那次做完不算完成。"""
    lb = _reload("llm_backend", monkeypatch, PI5_HAILO_MODEL="qwen3:4b", PI5_HAILO_MODEL_LIVE="qwen3:1.7b")
    import meeting_minutes as mm
    import npu_share
    monkeypatch.setattr(lb, "prewarm_hailo", lambda **kw: True)
    answers, resets = [False, True], []
    monkeypatch.setattr(npu_share, "reset_now", lambda reason, prewarm=None: resets.append(reason) or answers.pop(0))
    monkeypatch.setattr(mm, "_wait_reset_idle", lambda timeout: True)
    mm._HAILO_SWAP_SEQ[0] = 7
    mm._HAILO_SWAP_DONE.clear()
    mm._swap_hailo_model(False, 7)
    assert len(resets) == 2 and "重試" in resets[1] and mm._HAILO_SWAP_DONE.is_set()
    mm._HAILO_SWAP_DONE.clear()
    monkeypatch.setattr(npu_share, "reset_now", lambda reason, prewarm=None: True)
    mm._swap_hailo_model(True, 6)                       # 較早那次 (後面又換了)：做完也不 set
    assert not mm._HAILO_SWAP_DONE.is_set()
    mm._HAILO_SWAP_DONE.set()


def _idle_env(monkeypatch, idle_values, recording=False):
    lb = _reload("llm_backend", monkeypatch, PI5_HAILO_MODEL="qwen3:4b", PI5_HAILO_MODEL_LIVE="qwen3:1.7b")
    import meeting_minutes as mm
    swaps = []

    class FakeThread:   # 閒置守護直接在呼叫端跑；換模型只記下來
        def __init__(self, target, daemon, name, args=()):
            self.target, self.args, self.name = target, args, name

        def start(self):
            if self.name == "hailo-idle-live":
                self.target()
            else:
                swaps.append(self.args[0])

        def is_alive(self):
            return False
    monkeypatch.setattr(mm.threading, "Thread", FakeThread)
    monkeypatch.setattr(mm, "_IDLE_LIVE_POLL_SEC", 0.0)
    monkeypatch.setattr(mm, "_recording_active", lambda: recording)
    vals = list(idle_values)
    monkeypatch.setattr(lb, "hailo_idle_seconds", lambda: vals.pop(0) if len(vals) > 1 else vals[0])
    monkeypatch.setattr(mm, "_idle_live_thread", None)
    lb.set_hailo_live_phase(False)
    mm._HAILO_SWAP_DONE.set()
    return lb, mm, swaps


def test_idle_live_swap_after_llm_idle(monkeypatch):
    """選項 B：會議整理完、LLM 閒置 90 s 才換回錄音中模型 (12-04 .228：錄音開始才換，前 10 段翻譯 116–205 s)。"""
    lb, mm, swaps = _idle_env(monkeypatch, [0.0, 30.0, 95.0])
    mm._schedule_idle_live_swap()
    assert swaps == [True] and lb.hailo_model() == "qwen3:1.7b" and mm._hailo_live_preloaded() == "qwen3:1.7b"
    assert mm._switch_hailo_phase(True) is None          # 下一場錄音開始：已經是 1.7B，不再換
    mm._HAILO_SWAP_DONE.set()


def test_idle_live_swap_skipped_when_recording_or_disabled(monkeypatch):
    lb, mm, swaps = _idle_env(monkeypatch, [500.0], recording=True)
    mm._schedule_idle_live_swap()                        # 新的錄音開始了：錄音開始自己會換
    assert swaps == [] and lb.hailo_model() == "qwen3:4b"
    lb, mm, swaps = _idle_env(monkeypatch, [500.0])
    monkeypatch.setattr(mm, "HAILO_IDLE_LIVE", False)    # PI5_HAILO_IDLE_LIVE=0
    mm._schedule_idle_live_swap()
    assert swaps == [] and not mm.idle_live_enabled() and mm._hailo_live_preloaded() is None
    lb = _reload("llm_backend", monkeypatch, PI5_HAILO_MODEL="qwen3:4b")   # 沒設選項 B：不做事
    monkeypatch.setattr(mm, "HAILO_IDLE_LIVE", True)
    assert not mm.idle_live_enabled()

