"""輪流 NPU 模式：上一場錄音中翻譯的尾端不能把 LLM 載回 NPU、害下一場的 Whisper 開不了 (12-24 .228 v79)。
當天順序：葡文會議 (Qwen3-ASR＋錄音中翻譯) 錄完還有 30 段沒翻 → 下一場 SenseVoice＋語系自動開錄、重啟 hailo-ollama 卸 LLM →
尾端照送請求 → 「LLM not loaded」→ 背景重置把 4B 載回 NPU → Whisper 外語比對整場失敗 (葡文 wer 98%)；
再下一場開錄時重置還在載入，卸 LLM 直接放棄 → 義文 99%；第三場 (NPU 空著) 德文 16%。"""
import asyncio
import contextlib
import inspect
import os
import sys
import threading
import types

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "code_dispatcher"))
sys.modules.setdefault("config", types.SimpleNamespace(WHISPER_MODEL_SIZE="small", WHISPER_DEVICE="cpu", WHISPER_COMPUTE_TYPE="int8",
                                                       DEFAULT_TTS_VOICE="x", DATA_DIR=os.path.join(os.path.dirname(os.path.abspath(__file__)), "_tmp_data")))
import live_translate as lt  # noqa: E402
import meeting_minutes as mm  # noqa: E402
import npu_share as ns  # noqa: E402
import stt_worker as sw  # noqa: E402


def _manager():
    m = mm.MeetingJobManager.__new__(mm.MeetingJobManager)
    m.status = types.SimpleNamespace(job="m_1", state="recording", metrics={}, translation_live=None)
    m._cancellation_token = types.SimpleNamespace(is_set=lambda: False)
    m._npu_llm_released = [False]
    m._asr_lang = "pt"
    m.notify_status_update = lambda *a, **k: None
    return m


def _run_tail(monkeypatch, shared, next_uses_whisper):
    """第一場錄完、還有兩段沒翻；第二場開錄。回傳第二場開始後尾端送出的段落。"""
    monkeypatch.setattr(ns, "shared_group", lambda force_refresh=False: shared)
    monkeypatch.setattr(mm, "load_live_translate_preference", lambda alt=False: "zh")
    monkeypatch.setattr(mm, "_save_live_translation", lambda job, data: "")
    monkeypatch.setattr(mm, "LIVE_TRANSLATE_ENGINE", "llm")
    monkeypatch.setattr(lt, "LIVE_TRANSLATE_ENGINE", "llm")
    monkeypatch.setattr(lt, "BATCH_CHARS", 1)          # 一段一批
    monkeypatch.setattr(lt, "BATCH_MAX_CHARS", 1)
    sent, stopped = [], []

    async def fake_flat(units, target, on_progress, should_stop, use_cpu, one_chunk=False):
        sent.extend(units)
        for _ in range(4):                             # 請求進行中也要看得到停止
            await asyncio.sleep(0.02)
            if should_stop():
                stopped.extend(units)
                return {"done": {}, "stopped": True}
        return {"done": {k: "譯" for k, _u in enumerate(units)}}
    monkeypatch.setattr(lt.tt, "_translate_flat", fake_flat)

    async def scenario():
        m = _manager()
        first = m._npu_llm_released
        m._start_live_translate("m_1", alt_llm_resident=lambda: not first[0])
        tr, task = m._live_tr, m._live_tr_task
        assert tr is not None
        for t in ("primeiro", "segundo", "terceiro"):
            tr.add(t)
        tr.close()
        await asyncio.sleep(0.03)                      # 第一段的請求進行中
        # ---- 第二場開錄 (同 _pipeline_worker 的順序：新的 llm_released → 要用 Whisper 就卸 → 換翻譯器)
        m.status = types.SimpleNamespace(job="m_2", state="recording", metrics={}, translation_live=None)
        released = m._npu_llm_released = [False]
        before = len(sent)
        if next_uses_whisper:
            released[0] = True
        m._stop_live_translate(keep_tail=True)
        await asyncio.wait_for(task, 5)
        return sent[before:], tr
    after, tr = asyncio.run(scenario())
    return after, stopped, tr


def test_tail_stops_when_next_recording_needs_whisper(monkeypatch):
    after, stopped, tr = _run_tail(monkeypatch, shared=None, next_uses_whisper=True)
    assert after == [] and stopped == ["primeiro"]              # 進行中的那次停掉、後面的不送
    assert tr.kept_reason == {0: "stopped"} and 1 not in tr.out and 2 not in tr.out


def test_tail_finishes_when_next_recording_leaves_llm(monkeypatch):
    """下一場不用 Whisper (SenseVoice 固定語系、Qwen3-ASR)：LLM 還在 NPU，尾端照舊翻完。"""
    after, stopped, tr = _run_tail(monkeypatch, shared=None, next_uses_whisper=False)
    assert after == ["segundo", "terceiro"] and stopped == [] and len(tr.out) == 3 and tr.kept == 0


def test_shared_npu_mode_tail_unaffected(monkeypatch):
    """共用模式 LLM 和 Whisper 可以同時在 NPU 上：llm_released 沒有意義，尾端照舊翻完。"""
    after, stopped, tr = _run_tail(monkeypatch, shared="HAILO_OLLAMA_SHARED", next_uses_whisper=True)
    assert after == ["segundo", "terceiro"] and stopped == [] and len(tr.out) == 3


# ---------------------------------------------------------------- 開錄時重置還在跑

@pytest.fixture
def rig(monkeypatch):
    import llm_backend as lb
    log = []
    monkeypatch.setattr(ns, "_restart_hailo_ollama", lambda: log.append("restart"))
    monkeypatch.setattr(sw.stt_worker, "paused", lambda: contextlib.nullcontext())
    monkeypatch.setattr(ns, "shared_group", lambda force_refresh=False: None)
    monkeypatch.setattr(lb, "HAILO_KEEP_ALIVE", 1800)
    monkeypatch.setattr(ns, "_reset_state", {"running": False, "last_time": 0.0, "last": None})
    monkeypatch.setattr(ns, "RELEASE_WAIT_POLL_SEC", 0.01)
    monkeypatch.setattr(ns, "_llm_released_at", [0.0])
    return log


def _recording(monkeypatch, state="recording", released=True):
    """假裝服務的 minutes_manager 正在這個狀態；回傳 status (測試中途改 state)。"""
    st = types.SimpleNamespace(state=state, job="m_2", metrics={})
    monkeypatch.setattr(mm.minutes_manager, "status", st)
    monkeypatch.setattr(mm.minutes_manager, "_npu_llm_released", [released], raising=False)
    return st


def _release_in_thread():
    out = []
    th = threading.Thread(target=lambda: out.append(ns.release_llm_for_recording()), daemon=True)     # 等待迴圈壞掉時 pytest 不要跟著卡住
    th.start()
    th.join(0.1)
    return th, out


def test_release_waits_for_running_reset(rig, monkeypatch):
    _recording(monkeypatch)
    ns._reset_state["running"] = True
    th, out = _release_in_thread()
    assert th.is_alive() and rig == []             # 重置還在跑：等
    with ns._reset_lock:
        ns._reset_state["running"] = False
    th.join(5)
    assert out == [True] and rig == ["restart"] and ns._reset_state["running"] is False


def test_release_gives_up_when_recording_ends_while_waiting(rig, monkeypatch):
    st = _recording(monkeypatch)
    ns._reset_state["running"] = True
    th, out = _release_in_thread()
    assert th.is_alive()
    st.state = "processing"                        # 錄完了、紀要要用 LLM
    th.join(5)
    assert out == [False] and rig == [] and ns._reset_state["running"] is True      # 別人的重置，旗標不能動


@pytest.mark.parametrize("state, released", [("done", True), ("recording", False)])
def test_release_does_not_wait_when_whisper_not_needed(rig, monkeypatch, state, released):
    """沒在錄音、或這場不用 Whisper：照舊不等。"""
    _recording(monkeypatch, state, released)
    ns._reset_state["running"] = True
    assert ns.release_llm_for_recording() is False and rig == []
    ns._reset_state["running"] = False
    assert ns.release_llm_for_recording() is True and rig == ["restart"]            # 沒有重置在跑：照舊馬上卸


# ---------------------------------------------------------------- 錄音中的重置不載回 LLM

@pytest.mark.parametrize("state, released, shared, loads", [
    ("recording", True, None, False),                     # 輪流模式、這場用 Whisper：不載回
    ("recording", False, None, True),                     # 這場的 LLM 還在用 (預先整理、錄音中翻譯)：要載回
    ("done", True, None, True),                           # 錄完了
    ("processing", True, None, True),                     # 紀要要用
    ("recording", True, "HAILO_OLLAMA_SHARED", True),     # 共用模式
])
def test_reset_prewarm_only_when_llm_may_use_npu(rig, monkeypatch, state, released, shared, loads):
    monkeypatch.setattr(ns, "shared_group", lambda force_refresh=False: shared)
    monkeypatch.setattr(ns.time, "sleep", lambda s: None)
    _recording(monkeypatch, state, released)
    warmed = []
    assert ns.reset_group("test", prewarm=lambda: warmed.append(1)) is True
    assert rig == ["restart"] and bool(warmed) is loads
    assert (ns._llm_released_at[0] > 0) is (not loads)      # 沒載回要記成已卸掉，不然閒置保溫、下一場都以為 LLM 還在 (Mac P258 低1)


def test_pipeline_wires_the_same_flag():
    """_pipeline_worker：npu_for_whisper 看的就是這場的 llm_released。"""
    src = inspect.getsource(mm.MeetingJobManager)
    assert "llm_released = self._npu_llm_released = [False]" in src
    m = _manager()
    assert m.npu_for_whisper() is False
    m._npu_llm_released[0] = True
    assert m.npu_for_whisper() is True
    del m._npu_llm_released
    assert m.npu_for_whisper() is False
