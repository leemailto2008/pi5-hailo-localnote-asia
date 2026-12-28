"""12-24 候選 ⑬ (proposal/sv-nospeech-gap-keep)：外語會議成立前，SenseVoice 標 <|nospeech|>、只寫底噪長度 (例「.」) 的片也只留音訊
(ForeignLangGuard.keep_overflow，和 ⑧ 名額外的日／韓片同一套)，錄完是外語會議才補比對 (voice_pipeline.backfill_overflow)，
⑦ 的 insert_foreign_gaps 才插得回。.228 v66 S1／W2、v68 (現行) 藍牙西文第 2 句「Tenemos varios temas…」整句掉就是這種片
(原本不比對，沒有 Whisper 文字)。非外語會議錄完丟掉、不叫 Whisper；留音訊不觸發 ⑩ 的 on_first_need。"""
import sys
import types

import numpy as np
import pytest

sys.modules.setdefault("config", types.SimpleNamespace(WHISPER_MODEL_SIZE="small", WHISPER_DEVICE="cpu", WHISPER_COMPUTE_TYPE="int8",
                                                       DEFAULT_TTS_VOICE="zh-TW-HsiaoChenNeural", DATA_DIR="/nonexistent-gapkeep"))
import stt_worker as stw  # noqa: E402
import sv_lang_guard as g  # noqa: E402
import sv_worker as svw  # noqa: E402
import voice_pipeline as vp  # noqa: E402

AUDIO = np.zeros(16000, dtype=np.float32)
JA_JUNK = "5のエ페セモルを4瀬マんでおい。"                     # v66 S1 第 1 片 (西文被寫成假名／諺文)
EN_JUNK = "Iju show the technique as the presention."            # v66 S1 第 3 片
ES_WH = "Tenemos varios temas que tratar. El primer tema es la formación"
ZH = "今天的會議先從上週的進度開始報告。"
JA = "それでは定例会議を始めます。"
NOSP = "<|nospeech|>"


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


def _session(guard, n):
    """照 meeting_minutes 的接法跑 n 片：有字的片進 segs／recs，沒字的片記 (位置, 紀錄) 進 gaps (live_gap_recs)；
    有 wtext 記下、先記下或留音訊的片掛上切片紀錄 (_rec)。回 (segs, recs, gaps, outs)。"""
    segs, recs, gaps, outs = [], [], [], []
    for _ in range(n):
        o = {}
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
            gaps.append((len(segs), r))
        outs.append(o)
    return segs, recs, gaps, outs


V66_S1 = [("<|ja|>", JA_JUNK), (NOSP, "."), ("<|en|>", EN_JUNK), ("<|en|>", EN_JUNK), ("<|en|>", EN_JUNK)]


@pytest.mark.parametrize("text,want", [(".", True), ("", True), ("Ah.", True), ("。", True), ("  ", True),
                                       ("Gaga.", False), ("ネモズバ", False), ("Tenemos", False)])
def test_nospeech_gap_keep_noise_length_only(text, want):
    """只認 nospeech＋去標點不到 SHORT_LATIN_MIN_SV_CHARS (4) 字；≥4 字的亂碼歸 ⑫ (guard_lang 改標 ja／ko) 或照舊。"""
    assert g.nospeech_gap_keep(NOSP, text) is want


@pytest.mark.parametrize("lang", ["<|en|>", "<|ja|>", "<|ko|>", "<|zh|>", "<|yue|>", ""])
def test_nospeech_gap_keep_other_labels(lang):
    assert not g.nospeech_gap_keep(lang, ".")


def test_nospeech_gap_keep_switch(monkeypatch):
    monkeypatch.setattr(g, "NOSPEECH_GAP_KEEP", False)
    assert not g.nospeech_gap_keep(NOSP, ".")


def test_keep_overflow_nospeech_before_cap_without_using_quota():
    """名額沒滿也留 (不佔記片名額 _deferred_total、不改 probe_deferred)，上限仍是 OVERFLOW_MAX (和 ⑧ 共用)。"""
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    outs = [{} for _ in range(g.OVERFLOW_MAX + 1)]
    kept = [guard.keep_overflow(AUDIO, NOSP, ".", o) for o in outs]
    assert kept == [True] * g.OVERFLOW_MAX + [False]
    assert [bool(o.get("overflow_kept")) for o in outs] == kept
    assert guard._deferred_total == 0 and not any(o.get("probe_deferred") for o in outs)
    assert not guard.keep_overflow(AUDIO, "<|ko|>", "t", {})       # 日／韓片照舊要名額滿才留 (這裡名額沒滿)


def test_keep_overflow_nospeech_refusals(monkeypatch):
    """錄音尾端 (tail_only)、外語會議已成立、guard 關、⑬ 開關關：不留。"""
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    guard.tail_only = True
    assert not guard.keep_overflow(AUDIO, NOSP, ".", {})
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    monkeypatch.setattr(guard, "foreign_mode", lambda: True)
    assert not guard.keep_overflow(AUDIO, NOSP, ".", {})
    for name in ("ENABLED", "NOSPEECH_GAP_KEEP"):
        with monkeypatch.context() as m:
            m.setattr(g, name, False)
            assert not g.ForeignLangGuard(clock=lambda: 0.0).keep_overflow(AUDIO, NOSP, ".", {})


def test_keep_nospeech_does_not_fire_first_need(monkeypatch):
    """⑩：只留音訊、錄音中不叫 Whisper，不觸發卸 LLM (on_first_need)。"""
    _sv_seq(monkeypatch, [(NOSP, ".")] * 3)
    calls = _whisper(monkeypatch, ES_WH)
    fired = []
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    guard.on_first_need = lambda: fired.append(1)
    _session(guard, 3)
    assert fired == [] and calls == [] and len(guard._overflow) == 3


def test_v66_s1_second_sentence_inserted(monkeypatch):
    """v66 S1 開頭 (ja 亂碼、nospeech「.」、en 亂碼×3)：外語會議成立後錄完補比對那片 → 插回第 2 句的位置。"""
    _sv_seq(monkeypatch, V66_S1)
    calls = _whisper(monkeypatch, ES_WH)
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    segs, recs, gaps, outs = _session(guard, len(V66_S1))
    assert guard.foreign_mode() and outs[1].get("overflow_kept") and len(gaps) == 1
    n_live = len(calls)
    assert vp.backfill_overflow(guard) == 1 and len(calls) == n_live + 1
    g.retro_foreign_segments(guard, segs, recs, lambda s: s)
    assert g.insert_foreign_gaps(guard, segs, recs, gaps, lambda s: s) == 1
    assert segs[1] == ES_WH and len(segs) == len(V66_S1) and recs[1].get("use") == "whisper"


def test_v66_s1_without_gap_keep_drops_sentence(monkeypatch):
    """⑬ 關 (現行)：那片不比對、沒有 Whisper 文字 → 插不回，Whisper 次數少 1。"""
    monkeypatch.setattr(g, "NOSPEECH_GAP_KEEP", False)
    _sv_seq(monkeypatch, V66_S1)
    calls = _whisper(monkeypatch, ES_WH)
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    segs, recs, gaps, outs = _session(guard, len(V66_S1))
    n_live = len(calls)
    assert not outs[1].get("overflow_kept") and vp.backfill_overflow(guard) == 0 and len(calls) == n_live
    g.retro_foreign_segments(guard, segs, recs, lambda s: s)
    assert g.insert_foreign_gaps(guard, segs, recs, gaps, lambda s: s) == 0
    assert len(segs) == len(V66_S1) - 1 and "wtext" not in gaps[0][1]


@pytest.mark.parametrize("lang,text", [("<|zh|>", ZH), ("<|ja|>", JA)])
def test_non_foreign_meeting_no_extra_whisper(monkeypatch, lang, text):
    """中文／日文會議裡的 nospeech 底噪片：錄音中留音訊，錄完不是外語會議 → 丟掉、不叫 Whisper (次數和 ⑬ 關一樣)。"""
    seq = [(lang, text), (NOSP, "."), (lang, text), (NOSP, ""), (lang, text), (lang, text)]
    counts = []
    for on in (False, True):
        with monkeypatch.context() as m:
            m.setattr(g, "NOSPEECH_GAP_KEEP", on)
            _sv_seq(m, seq)
            calls = _whisper(m, text)
            guard = g.ForeignLangGuard(clock=lambda: 0.0)
            segs, _, _, _ = _session(guard, len(seq))
            assert not guard.foreign_mode()
            assert vp.backfill_overflow(guard) == 0 and guard._overflow == []
            counts.append((len(calls), segs))
    assert counts[0] == counts[1]


def test_gap_kept_too_long_before_foreign_mode_not_backfilled(monkeypatch):
    """留下後 EARLY_DEFER_TTL 內外語會議沒成立 (overflow_in_window)：錄完不補 (和 ⑧ 同一套)。"""
    clock = [0.0]
    _sv_seq(monkeypatch, [(NOSP, ".")] + V66_S1)
    calls = _whisper(monkeypatch, ES_WH)
    guard = g.ForeignLangGuard(clock=lambda: clock[0])
    vp.speech_to_text_live(AUDIO, "sensevoice", sv_out={}, lang_guard=guard)    # t=0 留下
    clock[0] = g.EARLY_DEFER_TTL + 30.0
    _session(guard, len(V66_S1))                                                 # 外語會議在 TTL 之後才成立
    assert guard.foreign_mode() and len(guard._overflow) == 2
    n_live = len(calls)
    assert vp.backfill_overflow(guard) == 1 and len(calls) == n_live + 1         # 只補 TTL 內那片 (V66_S1 的第 2 片)


def _fill_quota(guard):
    """記片名額 (EARLY_DEFER_MAX) 用完：之後標日／韓的片才會走名額外留音訊 (⑧)。"""
    for _ in range(g.EARLY_DEFER_MAX):
        assert guard.defer(AUDIO, "<|ko|>", "t", {}, early=True)


def test_jako_evicts_newest_gap_when_full():
    """Mac P254 低1 (候選 D)：OVERFLOW_MAX 被 ⑬ 片佔滿時，名額外的日／韓片擠掉最新一片 ⑬ 片 (總數不變)，被擠掉的 sv_out 標回 False。"""
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    gap_outs = [{} for _ in range(g.OVERFLOW_MAX)]
    assert all(guard.keep_overflow(AUDIO, NOSP, ".", o) for o in gap_outs)
    _fill_quota(guard)
    ko_out = {}
    assert guard.keep_overflow(AUDIO, "<|ko|>", "디아시파 영치드아.", ko_out)
    assert ko_out.get("overflow_kept") is True and gap_outs[-1].get("overflow_kept") is False
    assert all(o.get("overflow_kept") for o in gap_outs[:-1])
    items = guard.take_overflow()
    assert len(items) == g.OVERFLOW_MAX and [it["gap"] for it in items] == [True] * (g.OVERFLOW_MAX - 1) + [False]


def test_gap_never_evicts_and_jako_full_of_jako_refused():
    """⑬ 片不擠別人；名額全是日／韓片時新的日／韓片照舊不留 (＝9def7d7)。"""
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    _fill_quota(guard)
    assert all(guard.keep_overflow(AUDIO, "<|ja|>", "モバリオ.", {}) for _ in range(g.OVERFLOW_MAX))
    assert not guard.keep_overflow(AUDIO, NOSP, ".", {})          # ⑬ 片滿了就不留
    assert not guard.keep_overflow(AUDIO, "<|ko|>", "t", {})      # 沒有 ⑬ 片可擠
    assert len(guard.take_overflow()) == g.OVERFLOW_MAX


def test_evicted_gap_not_backfilled(monkeypatch):
    """被擠掉的 ⑬ 片錄完不補比對：Whisper 次數＝留下的片數。"""
    calls = _whisper(monkeypatch, ES_WH)
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    for _ in range(g.OVERFLOW_MAX):
        guard.keep_overflow(AUDIO, NOSP, ".", {})
    _fill_quota(guard)
    for _ in range(2):
        guard.keep_overflow(AUDIO, "<|ko|>", "디아시파 영치드아.", {})
    monkeypatch.setattr(guard, "foreign_mode", lambda: True)
    monkeypatch.setattr(guard, "overflow_in_window", lambda it: True)
    assert vp.backfill_overflow(guard) == g.OVERFLOW_MAX and len(calls) == g.OVERFLOW_MAX
