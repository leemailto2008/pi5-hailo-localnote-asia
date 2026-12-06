# -*- coding: utf-8 -*-
"""網頁標示 NPU 上的模型 (12-02 Andrew：「在 web 上都要標清是那一種」)：npu_share.npu_models。"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "code_dispatcher"))

import importlib  # noqa: E402

import npu_share  # noqa: E402


def _lb():
    """npu_models 在呼叫時才 import llm_backend：別的測試會重新載入它，這裡也要拿 sys.modules 裡現在那份。"""
    return importlib.import_module("llm_backend")


def test_alternate_mode_shows_medium_and_4b(monkeypatch):
    lb = _lb()
    monkeypatch.setenv("PI5_WHISPER_HEF", "/home/pi/models/hailo10h-550/Whisper-Medium.hef")
    monkeypatch.delenv("PI5_LIVE_TRANSLATE_ENGINE", raising=False)
    monkeypatch.setattr(npu_share, "shared_group", lambda force_refresh=False: None)
    monkeypatch.setattr(lb, "HAILO_MODEL", "qwen3:4b")
    monkeypatch.setattr(lb, "HAILO_MODEL_LIVE", "qwen3:1.7b")      # 輪流模式不用選項 B：不顯示
    assert npu_share.npu_models() == {"mode": "alternate", "whisper": "Whisper-Medium", "llm": "qwen3:4b", "llm_live": None,
                                      "live_translate_engine": "llm"}
    monkeypatch.setenv("PI5_LIVE_TRANSLATE_ENGINE", "whisper")   # 12-04 demo：即時翻譯用 Whisper 內建翻譯 (switch.sh tr whisper)
    assert npu_share.npu_models()["live_translate_engine"] == "whisper"


def test_shared_mode_with_option_b(monkeypatch):
    lb = _lb()
    monkeypatch.setenv("PI5_WHISPER_HEF", "/home/pi/models/hailo10h-550/Whisper-Small.hef")
    monkeypatch.delenv("PI5_LIVE_TRANSLATE_ENGINE", raising=False)
    monkeypatch.setattr(npu_share, "shared_group", lambda force_refresh=False: "HAILO_OLLAMA_SHARED")
    monkeypatch.setattr(lb, "HAILO_MODEL", "qwen3:4b")
    monkeypatch.setattr(lb, "HAILO_MODEL_LIVE", "qwen3:1.7b")
    assert npu_share.npu_models() == {"mode": "shared", "whisper": "Whisper-Small", "llm": "qwen3:4b", "llm_live": "qwen3:1.7b",
                                      "live_translate_engine": "llm"}
    monkeypatch.setattr(lb, "HAILO_MODEL_LIVE", "")
    assert npu_share.npu_models()["llm_live"] is None
    monkeypatch.delenv("PI5_WHISPER_HEF")
    assert npu_share.npu_models()["whisper"] == "Whisper"


def test_release_llm_only_in_alternate_mode_with_resident_llm(monkeypatch):
    """輪流模式＋LLM 常駐 (keep_alive > 0)：錄音開始重啟 hailo-ollama 卸掉 LLM；共用模式或用完即卸時不動。"""
    lb = _lb()
    restarts = []
    monkeypatch.setattr(npu_share, "_restart_hailo_ollama", lambda: restarts.append(1))
    import contextlib
    from stt_worker import stt_worker
    paused = []
    monkeypatch.setattr(stt_worker, "paused", lambda: (paused.append(1), contextlib.nullcontext())[1])   # 重啟時擋住 STT
    monkeypatch.setitem(npu_share._reset_state, "running", False)
    monkeypatch.setattr(lb, "HAILO_KEEP_ALIVE", 1800)
    monkeypatch.setattr(npu_share, "shared_group", lambda force_refresh=False: "HAILO_OLLAMA_SHARED")
    assert npu_share.release_llm_for_recording() is False and restarts == []
    monkeypatch.setattr(npu_share, "shared_group", lambda force_refresh=False: None)
    assert npu_share.release_llm_for_recording() is True and restarts == [1] and paused == [1]
    assert npu_share._reset_state["running"] is False
    monkeypatch.setattr(lb, "HAILO_KEEP_ALIVE", 0)
    assert npu_share.release_llm_for_recording() is False and restarts == [1]
    monkeypatch.setattr(lb, "HAILO_KEEP_ALIVE", 1800)
    monkeypatch.setitem(npu_share._reset_state, "running", True)       # 正在重置：不重複
    assert npu_share.release_llm_for_recording() is False and restarts == [1]


def test_alternate_mode_never_sends_keep_alive_zero(monkeypatch):
    """輪流模式 (PI5_HAILO_KEEP_ALIVE 1800)：長會議最後一段／補送釋放的 keep_alive 0 改成 1800 (錄音開始才卸)；
    舊獨占模式 (0) 照呼叫端。12-02 .228 30 分：紀要完送 0 卸掉 4B，接著翻譯要重載約 70 s。"""
    lb = _lb()
    monkeypatch.setattr(npu_share, "shared_group", lambda force_refresh=False: None)
    monkeypatch.setattr(lb, "shared_group", lambda force_refresh=False: None, raising=False)
    msgs = lb.build_messages("好")
    monkeypatch.setattr(lb, "HAILO_KEEP_ALIVE", 1800)
    assert lb.HAILO_BACKEND.build_chat_payload(msgs, stream=False, hailo_keep_alive=0)["keep_alive"] == 1800
    assert lb.HAILO_BACKEND.build_chat_payload(msgs, stream=False, hailo_keep_alive=3600)["keep_alive"] == 3600
    monkeypatch.setattr(lb, "HAILO_KEEP_ALIVE", 0)
    assert lb.HAILO_BACKEND.build_chat_payload(msgs, stream=False, hailo_keep_alive=0)["keep_alive"] == 0
    assert lb.HAILO_BACKEND.build_chat_payload(msgs, stream=False, hailo_keep_alive=600)["keep_alive"] == 600


def test_llm_must_load_now_only_in_alternate_mode(monkeypatch):
    """輪流模式要重載 4B 時高精度稿延後 (12-02 .228：同時跑讓 4B 載入 70 → 185 s)。"""
    lb = _lb()
    import importlib as _il
    mm = _il.import_module("meeting_minutes")
    monkeypatch.setattr(npu_share, "shared_group", lambda force_refresh=False: None)
    monkeypatch.setattr(lb, "HAILO_KEEP_ALIVE", 1800)            # switch.sh npu alt
    monkeypatch.setattr(npu_share, "_llm_released_at", [0.0])
    now = npu_share.time.monotonic()
    monkeypatch.setattr(lb, "_hailo_last_activity", now - 60)    # 1 分鐘前用過
    assert mm._llm_must_load_now({"npu_llm_released": True}) is True
    assert mm._llm_must_load_now({}) is False                    # 4B 還常駐 (語系固定＋SenseVoice 沒卸)
    monkeypatch.setattr(lb, "_hailo_last_activity", now - 2000)
    assert mm._llm_must_load_now({}) is True                     # 閒置超過 keep_alive：hailo-ollama 已經卸了 (12-05 30 分 SV)
    monkeypatch.setattr(lb, "_hailo_last_activity", now - 60)
    npu_share._llm_released_at[0] = now - 5
    assert mm._llm_must_load_now({}) is True                     # 之後有一場錄音開始卸掉 (那場沒寫紀要)
    npu_share._llm_released_at[0] = 0.0
    monkeypatch.setattr(lb, "_hailo_last_activity", 0.0)
    assert mm._llm_must_load_now({}) is True                     # 啟動後還沒用過 (不預熱)
    monkeypatch.setattr(npu_share, "shared_group", lambda force_refresh=False: "HAILO_OLLAMA_SHARED")
    assert mm._llm_must_load_now({"npu_llm_released": True}) is False


def test_release_llm_for_next_whisper(monkeypatch):
    """12-07：網頁改成下一場用 Whisper 時先卸 LLM (原本按錄音才卸，保溫載入中要 53 s)。"""
    lb = _lb()
    released, prefetched = [], []
    monkeypatch.setattr(npu_share, "release_llm_for_recording", lambda reason="錄音開始": released.append(reason) or True)
    monkeypatch.setattr(npu_share, "prefetch_whisper_hef", lambda reason, recording=None, background=True: prefetched.append(reason))
    monkeypatch.setattr(npu_share, "shared_group", lambda force_refresh=False: None)
    monkeypatch.setattr(npu_share, "ALT_RELEASE_ON_SETTING", True)
    monkeypatch.setattr(lb, "HAILO_KEEP_ALIVE", 1800)
    monkeypatch.setattr(lb, "hailo_idle_seconds", lambda: 300.0)
    monkeypatch.setattr(lb, "hailo_model_loaded", lambda model=None, timeout=3.0: True)
    f = npu_share.release_llm_for_next_whisper
    assert f(next_sensevoice_only=True, npu_busy=False) is False         # 下一場只用 SenseVoice：4B 留著
    assert f(next_sensevoice_only=False, npu_busy=True) is False         # 錄音中／整理中
    assert released == []
    assert f(next_sensevoice_only=False, npu_busy=False) is True and released == ["網頁改成下一場用 Whisper"] and prefetched
    monkeypatch.setattr(lb, "hailo_idle_seconds", lambda: 10.0)          # 會後翻譯剛用過：不卸
    monkeypatch.setattr(npu_share, "_warm_last_done", [0.0])
    assert f(False, False) is False and len(released) == 1
    import time as _t
    monkeypatch.setattr(npu_share, "_warm_last_done", [_t.monotonic() - 10.0])   # 10 s 前那次是閒置保溫自己的 1 token：照卸
    assert f(False, False) is True and len(released) == 2
    released.pop()
    monkeypatch.setattr(npu_share, "_warm_last_done", [_t.monotonic() - 40.0])   # 保溫在 40 s 前、10 s 前另有請求：不卸
    assert f(False, False) is False and len(released) == 1
    npu_share._warm_inflight.set()                                       # 但閒置保溫正在載入：直接卸
    try:
        monkeypatch.setattr(lb, "hailo_idle_seconds", lambda: 0.0)
        monkeypatch.setattr(lb, "hailo_model_loaded", lambda model=None, timeout=3.0: False)
        assert f(False, False) is True and len(released) == 2
    finally:
        npu_share._warm_inflight.clear()
    monkeypatch.setattr(lb, "hailo_idle_seconds", lambda: 300.0)
    assert f(False, False) is False and len(released) == 2              # 不在 NPU 上 (沒在載入)：不必卸
    monkeypatch.setattr(lb, "hailo_model_loaded", lambda model=None, timeout=3.0: True)
    monkeypatch.setattr(npu_share, "ALT_RELEASE_ON_SETTING", False)
    assert f(False, False) is False                                      # 開關關掉
    monkeypatch.setattr(npu_share, "ALT_RELEASE_ON_SETTING", True)
    monkeypatch.setattr(lb, "HAILO_KEEP_ALIVE", 0)
    assert f(False, False) is False and len(released) == 2              # 不是輪流模式
