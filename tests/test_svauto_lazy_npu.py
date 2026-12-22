"""12-23 提案 svauto-lazy-npu：SenseVoice＋語系自動，第一次要用 Whisper (第一個要比對、或開頭標日／韓先記下的片) 時才卸 LLM、載 Whisper。
中文會議 (整場標 zh) 一次都不觸發 → 輪流模式 LLM 留在 NPU、錄音中照樣預先整理；英文／外語會議第一片就觸發。日韓英都測。"""
import asyncio
import sys
import threading
import types

import numpy as np
import pytest

sys.modules.setdefault("config", types.SimpleNamespace(WHISPER_MODEL_SIZE="small", WHISPER_DEVICE="cpu", WHISPER_COMPUTE_TYPE="int8",
                                                       DEFAULT_TTS_VOICE="zh-TW-HsiaoChenNeural", DATA_DIR="/nonexistent-lazy-npu"))
import meeting_minutes as mm  # noqa: E402
import stt_worker as stw  # noqa: E402
import sv_lang_guard as g  # noqa: E402
import sv_worker as svw  # noqa: E402
import voice_pipeline as vp  # noqa: E402

AUDIO = np.zeros(16000, dtype=np.float32)
ZH = "今天的會議先討論教育訓練。"
EN = "Let us start the weekly meeting now."
JA = "それでは定例会議を始めます。"
KO = "회의를 시작하겠습니다."


def _sv_seq(monkeypatch, seq):
    it = iter(seq)

    def fake(a):
        lang, text = next(it)
        return {"text": text, "raw_text": text, "lang": lang, "emotion": "<|NEUTRAL|>", "tokens": ["x"], "timestamps": [0.1]}
    monkeypatch.setattr(svw.sv_worker, "transcribe", fake)
    monkeypatch.setattr(vp, "speech_to_text", lambda *a, **k: "不該呼叫")


def _run(monkeypatch, seq, whisper_text):
    _sv_seq(monkeypatch, seq)
    calls = []
    monkeypatch.setattr(stw.stt_worker, "transcribe", lambda a, language=None: calls.append(1) or {"text": whisper_text})
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    fired = []
    guard.on_first_need = lambda: fired.append(len(fired))
    texts = [vp.speech_to_text_live(AUDIO, "sensevoice", sv_out={}, lang_guard=guard) for _ in seq]
    return guard, fired, calls, texts


def test_chinese_meeting_never_needs_whisper(monkeypatch):
    guard, fired, calls, texts = _run(monkeypatch, [("<|zh|>", ZH)] * 12, ZH)
    assert fired == [] and calls == [] and texts == [ZH] * 12


@pytest.mark.parametrize("lang,text", [("<|en|>", EN), ("<|ja|>", JA), ("<|ko|>", KO)])
def test_first_probe_or_early_slice_fires_once(monkeypatch, lang, text):
    """英文 (要比對)、日／韓 (開頭先記下) 的第一片就觸發，之後不再觸發；第一片照出 SenseVoice 的字 (不等 Whisper)。"""
    guard, fired, calls, texts = _run(monkeypatch, [("<|zh|>", ZH)] * 3 + [(lang, text)] * 5, EN)
    assert fired == [0]
    assert texts[:4] == [ZH, ZH, ZH, text]


def test_chinese_meeting_with_one_english_slice_fires_late(monkeypatch):
    """中文會議中段出現一片標 en：那時才觸發 (之前 LLM 一直在 NPU 上)。"""
    seq = [("<|zh|>", ZH)] * 30 + [("<|en|>", EN)] + [("<|zh|>", ZH)] * 5
    _sv_seq(monkeypatch, seq)
    monkeypatch.setattr(stw.stt_worker, "transcribe", lambda a, language=None: {"text": EN})
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    at, n = [], [0]
    guard.on_first_need = lambda: at.append(n[0])
    for i in range(len(seq)):
        n[0] = i
        vp.speech_to_text_live(AUDIO, "sensevoice", sv_out={}, lang_guard=guard)
    assert at == [30]


def test_tail_only_does_not_fire():
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    fired = []
    guard.on_first_need = lambda: fired.append(1)
    guard.tail_only = True
    assert guard.defer(AUDIO, "<|en|>", EN, {}) is False and fired == []


def test_callback_error_does_not_break_slice(monkeypatch, capsys):
    guard = g.ForeignLangGuard(clock=lambda: 0.0)

    def boom():
        raise OSError("fake")
    guard.on_first_need = boom
    assert guard.defer(AUDIO, "<|en|>", EN, {}) is True
    assert "回呼失敗" in capsys.readouterr().out
    guard.on_first_need = lambda: pytest.fail("只呼叫一次")
    guard.defer(AUDIO, "<|en|>", EN, {})


def test_no_callback_is_old_behaviour():
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    assert guard.on_first_need is None and guard.defer(AUDIO, "<|en|>", EN, {}) is True


def _loop_in_thread():
    loop = asyncio.new_event_loop()
    th = threading.Thread(target=loop.run_forever, daemon=True)
    th.start()
    return loop, th


def test_lazy_callback_cancels_premap_then_releases_and_warms(monkeypatch):
    """回呼：先取消進行中的預先整理 (等它真的結束)，再卸 LLM，再先載 Whisper；全部在背景執行緒，回呼本身立刻回傳。"""
    loop, th = _loop_in_thread()
    order = []
    started = threading.Event()

    async def premap():
        started.set()
        try:
            await asyncio.sleep(60)
        except asyncio.CancelledError:
            order.append("premap_cancelled")
            raise
    task = asyncio.run_coroutine_threadsafe(_make_task(premap), loop).result(5)
    assert started.wait(5)
    done = threading.Event()
    warmed = []
    monkeypatch.setattr(mm, "_warm_whisper_for_lang_guard", lambda guard: (warmed.append(guard), order.append("warm"), done.set()))
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    fire = mm.lazy_npu_on_first_need(guard, loop, lambda: order.append("release"), lambda: task, wait_s=5.0)
    fire()
    assert done.wait(10)
    assert order == ["premap_cancelled", "release", "warm"] and task.done()
    assert warmed == [guard]   # Mac P240 突變 Y3：要把這場的 guard 傳給先載 Whisper (P221 #4 tail_only 保護、設 whisper_ready)
    loop.call_soon_threadsafe(loop.stop)
    th.join(5)


async def _make_task(coro_fn):
    return asyncio.ensure_future(coro_fn())


def test_lazy_callback_without_premap(monkeypatch):
    loop, th = _loop_in_thread()
    order = []
    done = threading.Event()
    monkeypatch.setattr(mm, "_warm_whisper_for_lang_guard", lambda guard: (order.append("warm"), done.set()))
    fire = mm.lazy_npu_on_first_need(g.ForeignLangGuard(clock=lambda: 0.0), loop, lambda: order.append("release"), lambda: None)
    fire()
    assert done.wait(10) and order == ["release", "warm"]
    loop.call_soon_threadsafe(loop.stop)
    th.join(5)


def test_record_start_wiring_static():
    """開錄：語系自動＋SenseVoice 且 LAZY 開著時不先卸 LLM、不先載 Whisper，改掛 on_first_need；LAZY 關時照舊 (12-19)。
    錄音中翻譯：語系自動的場次照舊不開 (alt_llm_resident 多看 lang_guard is None)。"""
    src = open(mm.__file__, encoding="utf-8").read()
    i = src.index("if live_uses_npu(live_expected) or (lang_guard is not None and not LANG_GUARD_LAZY_NPU):")
    j = src.index("lang_guard.on_first_need = lazy_npu_on_first_need(", i)
    k = src.index("lang_guard_hold_task = asyncio.create_task(asyncio.to_thread(_warm_whisper_for_lang_guard, lang_guard))", j)
    assert i < j < k
    assert "alt_llm_resident=lambda: not llm_released[0] and lang_guard is None" in src
    assert "lambda: self._premap_task if premap_alt[0] else None" in src[j:k]   # 共用模式的預先整理不停


def test_noise_length_slices_fire_when_filling_quota():
    """Mac P239 低1 (PC 12-23)：底噪長度 (≤3 字) 的要比對片只先記下時不觸發；Mac P241 低1／P242 低1：用掉最後一個 DEFER_MAX 名額的片
    不管長度都觸發 (下一個要比對的片就要當場叫 Whisper，觸發要早至少一片，不然 LLM 還在 NPU 上就叫 Whisper)。
    原本 (觸發一定在第一次叫 Whisper 之前)。"""
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    fired = []
    guard.on_first_need = lambda: fired.append(1)
    assert guard.defer(AUDIO, "<|en|>", ".", {}) is True and fired == []
    assert guard.defer(AUDIO, "<|en|>", "The.", {}) is True and fired == [1]    # 用掉最後一個名額
    assert guard.defer(AUDIO, "<|en|>", "嗯。", {}) is False and fired == [1]    # 只觸發一次
    assert g.need_triggers_npu("Okay.") and not g.need_triggers_npu("嗯。") and not g.need_triggers_npu("네.")


def test_lazy_callback_skips_release_after_recording_ended(monkeypatch):
    """Mac P240 低1 (PC 12-23)：等完取消預先整理時錄音已結束 (guard.tail_only) → 不卸 LLM (紀要要用 LLM)；
    _warm_whisper_for_lang_guard 照叫 (它自己看 tail_only 不載，P221 #4)。"""
    loop, th = _loop_in_thread()
    order = []
    done = threading.Event()
    monkeypatch.setattr(mm, "_warm_whisper_for_lang_guard", lambda guard: (order.append("warm"), done.set()))
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    guard.tail_only = True
    fire = mm.lazy_npu_on_first_need(guard, loop, lambda: order.append("release"), lambda: None)
    fire()
    assert done.wait(5) and order == ["warm"]
    loop.call_soon_threadsafe(loop.stop)
    th.join(5)


def test_lazy_callback_premap_task_error_still_releases(monkeypatch):
    """Mac P240 R6：查預先整理丟例外 → 當沒有，照樣卸 LLM、載 Whisper。"""
    loop, th = _loop_in_thread()
    order = []
    done = threading.Event()
    monkeypatch.setattr(mm, "_warm_whisper_for_lang_guard", lambda guard: (order.append("warm"), done.set()))

    def boom():
        raise RuntimeError("fake")
    fire = mm.lazy_npu_on_first_need(g.ForeignLangGuard(clock=lambda: 0.0), loop, lambda: order.append("release"), boom)
    fire()
    assert done.wait(10) and order == ["release", "warm"]
    loop.call_soon_threadsafe(loop.stop)
    th.join(5)


def test_lazy_callback_waits_release_thread_before_warm(monkeypatch):
    """12-23 syncrel：ensure_npu 回傳卸 LLM 的執行緒 → 等它做完才載 Whisper。
    沒等的話 Whisper 和重啟 hailo-ollama 同時開始：LLM 本來就不在 NPU 上時 Whisper 先載好又被踢掉重載 (.228 v46 5／7 場)。"""
    loop, th = _loop_in_thread()
    order = []
    done = threading.Event()
    gate = threading.Event()
    monkeypatch.setattr(mm, "_warm_whisper_for_lang_guard", lambda guard: (order.append("warm"), done.set()))

    def slow_release():
        gate.wait(5)
        order.append("released")

    def ensure():
        order.append("release")
        t = threading.Thread(target=slow_release, daemon=True)
        t.start()
        return t
    fire = mm.lazy_npu_on_first_need(g.ForeignLangGuard(clock=lambda: 0.0), loop, ensure, lambda: None)
    fire()
    assert not done.wait(0.3) and order == ["release"]     # 卸 LLM 還沒做完：還沒載 Whisper
    gate.set()
    assert done.wait(5) and order == ["release", "released", "warm"]
    loop.call_soon_threadsafe(loop.stop)
    th.join(5)


def test_lazy_callback_release_wait_has_cap(monkeypatch):
    """卸 LLM 卡住超過 release_wait_s → 照樣載 Whisper (_warm_whisper_for_lang_guard 自己會重試)，不永遠卡著。"""
    loop, th = _loop_in_thread()
    order = []
    done = threading.Event()
    stuck = threading.Event()
    monkeypatch.setattr(mm, "_warm_whisper_for_lang_guard", lambda guard: (order.append("warm"), done.set()))

    def ensure():
        t = threading.Thread(target=lambda: stuck.wait(10), daemon=True)
        t.start()
        return t
    fire = mm.lazy_npu_on_first_need(g.ForeignLangGuard(clock=lambda: 0.0), loop, ensure, lambda: None, release_wait_s=0.2)
    fire()
    assert done.wait(5) and order == ["warm"]
    stuck.set()
    loop.call_soon_threadsafe(loop.stop)
    th.join(5)


def test_release_llm_for_recording_returns_started_thread(monkeypatch):
    """_release_llm_for_recording 回傳背景執行緒 (開錄時照舊不等，回傳值沒人用)；做完會設 metrics["npu_llm_released"]。"""
    import npu_share
    monkeypatch.setattr(npu_share, "release_llm_for_recording", lambda: True)
    metrics = {}
    t = mm._release_llm_for_recording(metrics)
    assert isinstance(t, threading.Thread)
    t.join(5)
    assert not t.is_alive() and metrics.get("npu_llm_released") is True


def test_ensure_npu_for_whisper_returns_release_thread_static():
    """_ensure_npu_for_whisper 第一次回傳卸 LLM 的執行緒、已卸過回 None (lazy 回呼靠這個等)。"""
    src = open(mm.__file__, encoding="utf-8").read()
    i = src.index("def _ensure_npu_for_whisper() -> Optional[threading.Thread]:")
    blk = src[i:src.index("\n\n", i)]
    assert "return _release_llm_for_recording(self.status.metrics)" in blk and "return None" in blk
