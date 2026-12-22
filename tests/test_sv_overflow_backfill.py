"""12-22 提案：外語會議成立前標日／韓、但記片名額 (EARLY_DEFER_MAX) 已滿的片只留音訊 (ForeignLangGuard.keep_overflow)，
錄完是外語會議才補比對 (voice_pipeline.backfill_overflow)。.228 v36 藍牙馬來文 3 場有 2 場開頭標 ko 的片 (含底噪片) 有 7 片，
第 7 片沒記、外語會議成立後也沒有 Whisper 文字可換 → 留韓文亂碼。日／韓文會議 (錄完不是外語會議) Whisper 次數不變。"""
import sys
import types

import numpy as np
import pytest

sys.modules.setdefault("config", types.SimpleNamespace(WHISPER_MODEL_SIZE="small", WHISPER_DEVICE="cpu", WHISPER_COMPUTE_TYPE="int8",
                                                       DEFAULT_TTS_VOICE="zh-TW-HsiaoChenNeural", DATA_DIR="/nonexistent-overflow"))
import stt_worker as stw  # noqa: E402
import sv_lang_guard as g  # noqa: E402
import sv_worker as svw  # noqa: E402
import voice_pipeline as vp  # noqa: E402

AUDIO = np.zeros(16000, dtype=np.float32)
KO_JUNK = "디아시파 영치드아 가미와마상와반 왕부 아란."          # v36 B1 第 7 片的 SenseVoice 輸出 (馬來文被寫成諺文)
EN_JUNK = "Dsanghma Uangjiatmas, Davidong Jarato and the brusters."
MS_WH = "Kami telah memasang lapan lampu amaran dan semua orang mesti menamatkan latihan."
JA = "それでは定例会議を始めます。"
KO = "회의를 시작하겠습니다."
EN = "Let us start the weekly meeting now."


def _sv_seq(monkeypatch, seq):
    """sv_worker.transcribe 依序回 (lang, text)。"""
    it = iter(seq)

    def fake(a):
        lang, text = next(it)
        return {"text": text, "raw_text": text, "lang": lang, "emotion": "<|EMO_UNKNOWN|>", "tokens": ["x"], "timestamps": [0.1]}
    monkeypatch.setattr(svw.sv_worker, "transcribe", fake)
    monkeypatch.setattr(vp, "speech_to_text", lambda *a, **k: "不該呼叫")


def _whisper(monkeypatch, text):
    calls = []
    monkeypatch.setattr(stw.stt_worker, "transcribe",
                        lambda a, language=None: calls.append(language) or {"text": text, "model": "Whisper-Medium"})
    return calls


def _run(guard, n):
    """照 meeting_minutes 的接法跑 n 片：有 wtext 記下、跳過比對或留音訊的片掛上切片紀錄 (_rec)。回 (段落, 切片紀錄, sv_out)。"""
    outs = [{} for _ in range(n)]
    recs = [{"src": "sv"} for _ in range(n)]
    segs = []
    for o, r in zip(outs, recs):
        t = vp.speech_to_text_live(AUDIO, "sensevoice", sv_out=o, lang_guard=guard)
        r.update(lang=o.get("lang", ""), text=o.get("raw_text", ""))
        if o.get("wtext") is not None:
            r["wtext"] = o["wtext"]
            if o.get("use") == "whisper":
                r["use"] = "whisper"
        elif o.get("probe_deferred") or o.get("overflow_kept"):
            o["_rec"] = r
        segs.append(t)
    return segs, recs, outs


def _fill(guard):
    for _ in range(g.EARLY_DEFER_MAX):
        assert guard.defer(AUDIO, "<|ko|>", "t", {}, early=True)


def test_keep_overflow_only_after_cap_and_only_ja_ko():
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    assert not guard.keep_overflow(AUDIO, "<|ko|>", "t", {})          # 名額還沒滿：走一般記片 (wants_early_defer)
    _fill(guard)
    for lang in ("<|zh|>", "<|en|>", "<|yue|>"):
        assert not guard.keep_overflow(AUDIO, lang, "t", {})
    outs = [{} for _ in range(g.OVERFLOW_MAX + 1)]
    kept = [guard.keep_overflow(AUDIO, "<|ja|>" if i % 2 else "<|ko|>", "t", o) for i, o in enumerate(outs)]
    assert kept == [True] * g.OVERFLOW_MAX + [False]                   # 上限 OVERFLOW_MAX
    assert [bool(o.get("overflow_kept")) for o in outs] == kept
    assert not any(o.get("probe_deferred") for o in outs)              # 不改 probe_deferred 的意思 (記片才有)
    assert len(guard.take_overflow()) == g.OVERFLOW_MAX and guard.take_overflow() == []


def test_keep_overflow_refuses_tail_disabled_and_foreign_mode(monkeypatch):
    tail = g.ForeignLangGuard(clock=lambda: 0.0)
    _fill(tail)
    tail.tail_only = True
    assert not tail.keep_overflow(AUDIO, "<|ko|>", "t", {})
    fm = g.ForeignLangGuard(clock=lambda: 0.0)
    _fill(fm)
    for _ in range(3):
        fm.decide("<|en|>", EN_JUNK, MS_WH)
    assert fm.foreign_mode() and not fm.keep_overflow(AUDIO, "<|ko|>", "t", {})   # 外語會議已成立：should_probe 會當場比對
    monkeypatch.setattr(g, "ENABLED", False)
    off = g.ForeignLangGuard(clock=lambda: 0.0)
    _fill(off)
    assert not off.keep_overflow(AUDIO, "<|ko|>", "t", {})


def test_overflow_max_zero_keeps_nothing(monkeypatch):
    monkeypatch.setattr(g, "OVERFLOW_MAX", 0)
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    _fill(guard)
    assert not guard.keep_overflow(AUDIO, "<|ko|>", "t", {})


@pytest.mark.parametrize("lang,text,wh", [("<|ja|>", JA, JA), ("<|ko|>", KO, KO)])
def test_ja_ko_meeting_no_extra_whisper_calls(monkeypatch, lang, text, wh):
    """真的日／韓文會議：9 片都標 ja／ko → 6 片記下、後面留音訊，錄音中不叫 Whisper；錄完不是外語會議 → 丟掉，還是 0 次 Whisper，字不換。"""
    n = g.EARLY_DEFER_MAX + 3
    _sv_seq(monkeypatch, [(lang, text)] * n)
    calls = _whisper(monkeypatch, wh)
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    segs, recs, outs = _run(guard, n)
    assert segs == [text] * n and calls == []
    assert [bool(o.get("overflow_kept")) for o in outs] == [False] * g.EARLY_DEFER_MAX + [True] * min(3, g.OVERFLOW_MAX) \
        + [False] * (3 - min(3, g.OVERFLOW_MAX))
    assert vp.backfill_overflow(guard) == 0 and calls == []
    assert not any(r.get("wtext") for r in recs) and g.retro_foreign_segments(guard, segs, recs, lambda s: s) == 0
    assert guard.take_overflow() == []                                  # 錄完已取走


@pytest.mark.parametrize("wh,label", [(MS_WH, "ms"), (EN, "en")])
def test_foreign_meeting_seventh_ko_slice_replaced(monkeypatch, wh, label):
    """v36 情境：開頭 7 片標 ko (藍牙馬來文；英文會議被標 ko 也一樣)，第 8 片標 en 觸發比對 → 外語會議成立、前 6 片換掉；
    第 7 片 (名額外) 錄音中留亂碼，錄完補比對後 retro_foreign_segments 換掉 → 逐字稿沒有諺文。"""
    n_ko = g.EARLY_DEFER_MAX + 1
    _sv_seq(monkeypatch, [("<|ko|>", KO_JUNK)] * n_ko + [("<|en|>", EN_JUNK)])
    calls = _whisper(monkeypatch, wh)
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    segs, recs, outs = _run(guard, n_ko + 1)
    assert guard.foreign_mode()
    assert outs[n_ko - 1].get("overflow_kept") and "wtext" not in recs[n_ko - 1]
    n_live = len(calls)                                                 # 觸發片＋補比對 6 片＝7 次 (同 v3b)
    assert n_live == g.EARLY_DEFER_MAX + 1
    assert vp.backfill_overflow(guard) == 1 and len(calls) == n_live + 1
    assert recs[n_ko - 1]["wtext"] == wh
    g.retro_foreign_segments(guard, segs, recs, lambda s: s)
    assert segs == [wh] * (n_ko + 1)
    assert not any("가" <= ch <= "힯" for s in segs for ch in s)


def test_foreign_meeting_without_proposal_keeps_junk(monkeypatch):
    """對照 (OVERFLOW_MAX=0＝這個提案之前)：第 7 片留韓文亂碼。"""
    monkeypatch.setattr(g, "OVERFLOW_MAX", 0)
    n_ko = g.EARLY_DEFER_MAX + 1
    _sv_seq(monkeypatch, [("<|ko|>", KO_JUNK)] * n_ko + [("<|en|>", EN_JUNK)])
    _whisper(monkeypatch, MS_WH)
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    segs, recs, _ = _run(guard, n_ko + 1)
    assert vp.backfill_overflow(guard) == 0
    g.retro_foreign_segments(guard, segs, recs, lambda s: s)
    assert segs[n_ko - 1] == KO_JUNK


def test_overflow_noise_slice_gets_inserted(monkeypatch):
    """名額外的片是底噪 (SenseVoice 只寫「.」)：錄完補比對留 Whisper 文字 → insert_foreign_gaps 照位置插回 (前後段都是外語段)。"""
    n_ko = g.EARLY_DEFER_MAX
    seq = [("<|ko|>", KO_JUNK)] * n_ko + [("<|ko|>", ".")] + [("<|en|>", EN_JUNK)]
    _sv_seq(monkeypatch, seq)
    _whisper(monkeypatch, MS_WH)
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    outs = [{} for _ in seq]
    segs, recs, gaps = [], [], []
    for o in outs:
        t = vp.speech_to_text_live(AUDIO, "sensevoice", sv_out=o, lang_guard=guard)
        r = {"src": "sv", "lang": o.get("lang", ""), "text": o.get("raw_text", "")}
        if o.get("wtext") is not None:
            r["wtext"] = o["wtext"]
            if o.get("use") == "whisper":
                r["use"] = "whisper"
        elif o.get("probe_deferred") or o.get("overflow_kept"):
            o["_rec"] = r
        if t:
            segs.append(t)
            recs.append(r)
        else:
            gaps.append((len(segs), r))                                 # 底噪片：記下位置 (meeting_minutes 的 live_gap_recs)
    assert len(gaps) == 1 and outs[n_ko].get("overflow_kept")
    assert vp.backfill_overflow(guard) == 1
    g.retro_foreign_segments(guard, segs, recs, lambda s: s)            # 錄音中補換前面的段
    # 前後段有 Whisper 文字且判外語＝外語段 (sv_lang_guard._foreignish)，不必另設 use (P236 R10)
    assert g.insert_foreign_gaps(guard, segs, recs, gaps, lambda s: s) == 1
    assert segs[n_ko] == MS_WH and len(segs) == len(seq)


def test_backfill_overflow_whisper_unavailable(monkeypatch):
    """錄完 Whisper 不能用 (stt_worker 丟 RuntimeError)：不出錯、不寫字。"""
    n_ko = g.EARLY_DEFER_MAX + 1
    _sv_seq(monkeypatch, [("<|ko|>", KO_JUNK)] * n_ko + [("<|en|>", EN_JUNK)])
    _whisper(monkeypatch, MS_WH)
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    segs, recs, _ = _run(guard, n_ko + 1)

    def boom(a, language=None):
        raise RuntimeError("NPU busy")
    monkeypatch.setattr(stw.stt_worker, "transcribe", boom)
    assert vp.backfill_overflow(guard) == 0 and "wtext" not in recs[n_ko - 1]


def test_backfill_overflow_tolerates_guard_without_overflow():
    """測試用的簡化 guard (沒有 take_overflow)：回 0。"""
    assert vp.backfill_overflow(types.SimpleNamespace(foreign_mode=lambda: True)) == 0


def test_backfill_overflow_stops_when_cancelled_midway(monkeypatch):
    """Mac P237 R6 (12-22 修)：錄完補比對進行中取消 (meeting_minutes 傳 _thread_cancellation_token.is_set)：每片之前看一次，
    取消後剩下的片不再叫 Whisper (to_thread 被取消後執行緒照跑)。沒取消時 2 片都補。"""
    n_ko = g.EARLY_DEFER_MAX + 2
    for stop_after, want_calls in ((1, 1), (None, 2)):
        _sv_seq(monkeypatch, [("<|ko|>", KO_JUNK)] * n_ko + [("<|en|>", EN_JUNK)])
        calls = _whisper(monkeypatch, MS_WH)
        guard = g.ForeignLangGuard(clock=lambda: 0.0)
        _run(guard, n_ko + 1)
        assert guard.foreign_mode() and len(guard._overflow) == 2
        n_live = len(calls)
        stop = (lambda: len(calls) - n_live >= stop_after) if stop_after else None
        assert vp.backfill_overflow(guard, stop) == want_calls and len(calls) - n_live == want_calls
        assert guard._overflow == []


def test_trigger_latency_not_counted_in_foreign_on_time(monkeypatch):
    """Mac P237 R1 (12-22 修)：同一次觸發中外語會議成立，記觸發片叫 Whisper 之前的時間 (take_pending 的 now)，
    不是 decide 時的時鐘 (含觸發片＋補比對片的 Whisper 時間)。"""
    clock = [100.0]
    _sv_seq(monkeypatch, [("<|ko|>", KO_JUNK)] * g.EARLY_DEFER_MAX + [("<|en|>", EN_JUNK)])

    def slow_whisper(a, language=None):
        clock[0] += 4.0          # Pi 上 Whisper 每片約 3–5 s
        return {"text": MS_WH, "model": "Whisper-Medium"}
    monkeypatch.setattr(stw.stt_worker, "transcribe", slow_whisper)
    guard = g.ForeignLangGuard(clock=lambda: clock[0])
    for _ in range(g.EARLY_DEFER_MAX + 1):
        vp.speech_to_text_live(AUDIO, "sensevoice", sv_out={}, lang_guard=guard)
    assert guard.foreign_mode() and guard._foreign_on_times == [100.0] and clock[0] > 100.0
    assert guard._trig_t is None   # 觸發片自己投完票就清掉
