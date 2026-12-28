"""輪流模式閒置保溫被錄音打斷時不套 600 s 退避 (PC 12-24，.228 v60 觀察)。

⑩ svauto-lazy-npu 讓 SenseVoice＋語系自動的下一場也保溫 (main._next_meeting_warm_llm)：前一場一結束保溫就開始載 4B (約 70 s)。
這時下一場開始錄音、外語片觸發卸 LLM (重啟 hailo-ollama)，載到一半的 prewarm 被打斷 → 失敗。原本一失敗就 ALT_WARM_FAIL_BACKOFF_S
(600 s) 內不再試，再下一場開錄時 LLM 還不在 NPU、錄音中不能預先整理 (.228 v60：zh10 紀要 226 s，v54 同條件 76 s)。
這種失敗不是 hailo-ollama 壞掉：保溫開始時完全閒置、失敗時 NPU 正被用 (錄音中、錄完整理中、重置中) → 不退避，閒下來後下一次檢查就重載。
真的失敗 (前後都閒置) 與錄音中續命失敗 (開始時就在錄音) 照舊退避。90d1718 沒有這條路 (SenseVoice＋語系自動不保溫)。
"""
import sys
import types

import pytest

import main as main_mod  # noqa: E402  (tests/conftest.py 把 code_dispatcher 放到 sys.path 最前面)
import llm_backend  # noqa: E402
import npu_share  # noqa: E402


class _Stop(Exception):
    pass


def _drive(monkeypatch, pauses, prewarm_results, flip_on_call=None, refresh_ok=False):
    """跑 _alt_llm_keep_warm_loop：pauses[i]＝第 i 次檢查時 _npu_pause_reason() 的回傳 (None／"recording"／"summary"…)；
    prewarm_results[i]＝第 i 次 prewarm 回傳；flip_on_call＝{第幾次 prewarm: 那次 prewarm 回來後同一次檢查讀到的 pause}
    (保溫進行中開始錄音／錄音已結束在整理／NPU 重置)。refresh_ok：錄音中續命判斷要不要送。
    回傳 [(檢查序號, 假時鐘秒)]＝每次 prewarm 被叫的時間。"""
    flip_on_call = flip_on_call or {}
    clock = [0.0]
    step = [-1]
    state = {"pause_override": None}
    calls = []

    def sleep(s):
        step[0] += 1
        if step[0] >= len(pauses):
            raise _Stop()
        clock[0] += s
        state["pause_override"] = None

    def pause_reason():
        if state["pause_override"] is not None:
            return state["pause_override"]
        return pauses[step[0]]

    def prewarm(wait_ready_sec, timeout, should_abort=None):   # 提案 alt-warm-abort-before-send：模擬「已送出」路徑，不呼叫
        i = len(calls)
        calls.append((step[0], clock[0]))
        if i in flip_on_call:
            state["pause_override"] = flip_on_call[i]
        return prewarm_results[i] if i < len(prewarm_results) else True

    fake_time = types.SimpleNamespace(sleep=sleep, monotonic=lambda: clock[0], time=lambda: clock[0])
    monkeypatch.setattr(main_mod, "time", fake_time)
    monkeypatch.setattr(main_mod, "_npu_pause_reason", pause_reason)
    monkeypatch.setattr(main_mod, "_next_meeting_warm_llm", lambda: True)
    monkeypatch.setattr(main_mod, "_next_meeting_keeps_llm", lambda: False)
    monkeypatch.setattr(npu_share, "alt_llm_warm_needed", lambda want, paused: want and not paused)
    monkeypatch.setattr(npu_share, "alt_llm_refresh_while_recording", lambda keeps: refresh_ok)
    monkeypatch.setattr(npu_share, "prefetch_after_warm_load", lambda took, active: None)
    monkeypatch.setattr(llm_backend, "prewarm_hailo", prewarm)
    monkeypatch.setattr(llm_backend, "hailo_model", lambda: "qwen3:4b")
    monkeypatch.setitem(sys.modules, "voice_streaming", types.SimpleNamespace(is_any_recording_active=lambda: False))
    with pytest.raises(_Stop):
        main_mod._alt_llm_keep_warm_loop()
    return calls


@pytest.mark.parametrize("busy", ["recording", "summary", "stt", "npu_reset"])
def test_warm_interrupted_retries_when_idle(monkeypatch, busy):
    """檢查 0：閒置、保溫中 NPU 被用 (開始錄音／錄音已結束在整理／重置) → 失敗；檢查 1～2：仍在用；檢查 3：閒下來 → 要再保溫 (不等 600 s)。"""
    pauses = [None, busy, busy, None, None]
    calls = _drive(monkeypatch, pauses, [False, True], flip_on_call={0: busy})
    assert [c[0] for c in calls][:2] == [0, 3]   # 之後的檢查照 alt_llm_warm_needed (這裡假的一律要) 再叫，不影響
    assert calls[1][1] - calls[0][1] < npu_share.ALT_WARM_FAIL_BACKOFF_S


def test_real_failure_still_backs_off(monkeypatch):
    """前後都閒置的失敗 (hailo-ollama 真的沒就緒) 照舊退避：之後 600 s 內 (每 60 s 一次檢查) 不再試。"""
    n = int(npu_share.ALT_WARM_FAIL_BACKOFF_S // npu_share.ALT_WARM_CHECK_S)
    pauses = [None] * (n + 2)
    calls = _drive(monkeypatch, pauses, [False, True])
    assert [c[0] for c in calls][:2] == [0, n]
    assert calls[1][1] - calls[0][1] >= npu_share.ALT_WARM_FAIL_BACKOFF_S


def test_refresh_failure_while_recording_still_backs_off(monkeypatch):
    """錄音中續命 (開始時就在錄音) 失敗照舊退避：不是「閒置保溫被打斷」。"""
    n = int(npu_share.ALT_WARM_FAIL_BACKOFF_S // npu_share.ALT_WARM_CHECK_S)
    pauses = ["recording"] + [None] * (n + 1)
    calls = _drive(monkeypatch, pauses, [False, True], refresh_ok=True)
    assert [c[0] for c in calls][:2] == [0, n]


def test_success_no_extra_calls_while_recording(monkeypatch):
    """保溫成功後開始錄音：錄音中不載入 (續命判斷回 False)，錄音結束後照 alt_llm_warm_needed 決定 (這裡每次都要＝每次叫)。"""
    pauses = [None, "recording", "recording", None]
    calls = _drive(monkeypatch, pauses, [True, True])
    assert [c[0] for c in calls] == [0, 3]
