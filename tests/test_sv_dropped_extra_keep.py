"""12-24 候選 ⑮ (proposal/sv-dropped-extra-keep)：⑦ v3b 不補的多記日／韓片 (drop_extra_early 丟的、extra_backfill_allowed 不允許的)
改成只留音訊 (ForeignLangGuard.keep_dropped_extra，和 ⑧ 共用 _overflow)，錄完是外語會議才補比對 (voice_pipeline.backfill_overflow)。
.228 v70：西文開頭插 6 s 噪音 (真 Whisper 回空字串、不算外語票)，被推後的第 2 句那片 (ja「モズバリオ.」) 被丟掉、亂碼留在逐字稿。
日／韓文會議錄完不是外語會議 → 不叫 Whisper。"""
import sys
import types

import numpy as np
import pytest

sys.modules.setdefault("config", types.SimpleNamespace(WHISPER_MODEL_SIZE="small", WHISPER_DEVICE="cpu", WHISPER_COMPUTE_TYPE="int8",
                                                       DEFAULT_TTS_VOICE="zh-TW-HsiaoChenNeural", DATA_DIR="/nonexistent-dropkeep"))
import stt_worker as stw  # noqa: E402
import sv_lang_guard as g  # noqa: E402
import sv_worker as svw  # noqa: E402
import voice_pipeline as vp  # noqa: E402

JA_JUNK = "上の엠페モラオ년セ 만でい。"
EN_JUNK = "Iju could show the technique as the presention."
ES = ["Bueno, empecemos la reunión semanal de hoy.", "",
      "Tenemos varios temas que tratar. El primer tema es la formación",
      "Hay un curso de técnicas de presentación el 2 de septiembre con 30 plazas.",
      "Ya se han inscrito 22 personas, así que quedan 8 plazas.",
      "Por favor, envíen sus nombres a Mary antes del jueves.",
      "El segundo tema es la seguridad. La semana pasada hubo un pequeño accidente."]
JA_REAL = "それでは定例会議を始めます。"
# v70 n_white：#0 ja 亂碼、#1 噪音 (Whisper 空字串)、#2 ja「モズバリオ.」(第 2 句)、#3～#6 en 亂碼
V70 = [("<|ja|>", JA_JUNK), ("<|en|>", "."), ("<|ja|>", "モズバリオ."), ("<|en|>", EN_JUNK), ("<|en|>", EN_JUNK),
       ("<|en|>", EN_JUNK), ("<|en|>", EN_JUNK)]


def _audio(k):
    return np.full(16000, 0.001 * (k + 1), dtype=np.float32)


def _key(a):
    return int(round(float(a[0]) * 1000)) - 1


def _sv_seq(monkeypatch, seq):
    it = iter(seq)

    def fake(a):
        lang, text = next(it)
        return {"text": text, "raw_text": text, "lang": lang, "emotion": "<|EMO_UNKNOWN|>", "tokens": ["x"], "timestamps": [0.1]}
    monkeypatch.setattr(svw.sv_worker, "transcribe", fake)
    monkeypatch.setattr(vp, "speech_to_text", lambda *a, **k: "不該呼叫")


def _whisper(monkeypatch, texts):
    """第 k 片 (音訊值) 回 texts[k]；回傳每次被叫的片號。"""
    calls = []

    def fake(a, language=None):
        k = _key(a)
        calls.append(k)
        return {"text": texts[k] if k < len(texts) else texts[-1], "model": "Whisper-Medium"}
    monkeypatch.setattr(stw.stt_worker, "transcribe", fake)
    return calls


def _session(guard, n):
    """照 meeting_minutes 的接法跑 n 片 (同 test_sv_nospeech_gap_keep._session)。回 (segs, recs, gaps, outs, seg_idx)。"""
    segs, recs, gaps, outs, idx = [], [], [], [], []
    for k in range(n):
        o = {}
        t = vp.speech_to_text_live(_audio(k), "sensevoice", sv_out=o, lang_guard=guard)
        r = {"src": "sv", "lang": o.get("lang", ""), "text": o.get("raw_text", ""), "k": k}
        if o.get("wtext") is not None:
            r["wtext"] = o["wtext"]
            if o.get("use") == "whisper":
                r["use"] = "whisper"
        elif o.get("probe_deferred") or o.get("overflow_kept"):
            o["_rec"] = r
        if t:
            segs.append(t)
            recs.append(r)
            idx.append(k)
        else:
            gaps.append((len(segs), r))
        outs.append(o)
    return segs, recs, gaps, outs, idx


def _finish(guard, segs, recs, gaps):
    """錄完：名額外補比對 → 補換 → 插回 (meeting_minutes 的順序)。"""
    n_bf = vp.backfill_overflow(guard)
    g.retro_foreign_segments(guard, segs, recs, lambda s: s)
    g.insert_foreign_gaps(guard, segs, recs, gaps, lambda s: s)
    return n_bf


@pytest.mark.parametrize("on", [True, False], ids=["keep", "off"])
def test_v70_noise_then_extra_garble(monkeypatch, on):
    """⑮ 開：「モズバリオ.」那片 (多記片、前面補比對只有 1 片判外語) 只留音訊，錄完補比對 → 補換成第 2 句。⑮ 關＝e53b33e：亂碼留著。"""
    monkeypatch.setattr(g, "DROPPED_EXTRA_KEEP", on)
    _sv_seq(monkeypatch, V70)
    _whisper(monkeypatch, ES)
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    segs, recs, gaps, outs, idx = _session(guard, len(V70))
    assert guard.foreign_mode()
    assert bool(outs[2].get("overflow_kept")) is on
    _finish(guard, segs, recs, gaps)
    text = " ".join(segs)
    if on:
        assert "モズバリオ" not in text and ES[2] in text
    else:
        assert "モズバリオ" in text and ES[2] not in text


def test_ja_meeting_no_extra_whisper(monkeypatch):
    """日文會議 (後面都是真日文、Whisper 也寫日文＝判支援)：多記片被丟時只留音訊，錄完不是外語會議 → 不叫 Whisper，次數＝⑮ 關。"""
    seq = [("<|ja|>", JA_REAL)] * 8 + [("<|en|>", "OK.")] + [("<|ja|>", JA_REAL)] * 3
    counts = []
    for on in (False, True):
        with monkeypatch.context() as m:
            m.setattr(g, "DROPPED_EXTRA_KEEP", on)
            _sv_seq(m, seq)
            calls = _whisper(m, [JA_REAL])
            guard = g.ForeignLangGuard(clock=lambda: 0.0)
            segs, recs, gaps, _, _ = _session(guard, len(seq))
            assert not guard.foreign_mode()
            n_live = len(calls)
            assert _finish(guard, segs, recs, gaps) == 0 and len(calls) == n_live
            counts.append((n_live, segs))
    assert counts[0] == counts[1]


def test_keep_dropped_extra_refusals(monkeypatch):
    """錄音尾端、guard 關、⑮ 開關關、不是 dict：不留。"""
    item = {"audio": _audio(0), "lang": "<|ko|>", "text": "디아시파.", "sv_out": {}, "t": 0.0, "early": True, "seq": 3}
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    guard.tail_only = True
    assert not guard.keep_dropped_extra(dict(item))
    for name in ("ENABLED", "DROPPED_EXTRA_KEEP"):
        with monkeypatch.context() as m:
            m.setattr(g, name, False)
            assert not g.ForeignLangGuard(clock=lambda: 0.0).keep_dropped_extra(dict(item))
    assert not g.ForeignLangGuard(clock=lambda: 0.0).keep_dropped_extra(None)


def test_keep_dropped_extra_cap_and_evicts_gap():
    """上限 OVERFLOW_MAX (和 ⑧⑬ 共用)；滿時擠掉最新一片 ⑬ 片，沒有 ⑬ 片就不留；被擠掉的 sv_out 標回 False。"""
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    gap_outs = [{} for _ in range(g.OVERFLOW_MAX)]
    assert all(guard.keep_overflow(_audio(0), "<|nospeech|>", ".", o) for o in gap_outs)
    outs = [{} for _ in range(g.OVERFLOW_MAX + 1)]
    kept = [guard.keep_dropped_extra({"audio": _audio(1), "lang": "<|ko|>", "text": "디아시파.", "sv_out": o, "t": 0.0})
            for o in outs]
    assert kept == [True] * g.OVERFLOW_MAX + [False]
    assert all(o.get("overflow_kept") is False for o in gap_outs)
    assert [bool(o.get("overflow_kept")) for o in outs] == kept
    items = guard.take_overflow()
    assert len(items) == g.OVERFLOW_MAX and not any(it["gap"] for it in items)


def test_drop_extra_early_dropped_not_kept(monkeypatch):
    """縮小版 ⑮ 只接 extra_backfill_allowed 那條：drop_extra_early (觸發片不是判外語，多半是日／韓文會議) 丟的多記片照舊不留音訊。"""
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    outs = [{} for _ in range(g.DEFER_MAX + 2)]
    for o in outs:
        assert guard.defer(_audio(0), "<|ko|>", "디아시파 영치드아.", o, early=True)
    assert guard.drop_extra_early("<|en|>", "OK.", "OK.") == 2
    assert not any(o.get("overflow_kept") for o in outs)
    assert len(guard.take_pending()) == g.DEFER_MAX and guard.take_overflow() == []


def test_dropped_extra_ttl(monkeypatch):
    """留下後 EARLY_DEFER_TTL 內外語會議沒成立 (overflow_in_window)：錄完不補 (和 ⑧ 同一套)。"""
    item = {"audio": _audio(2), "lang": "<|ja|>", "text": "モズバリオ.", "sv_out": {}, "t": 0.0}
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    assert guard.keep_dropped_extra(item)
    guard._foreign_on_times.append(g.EARLY_DEFER_TTL + 30.0)
    monkeypatch.setattr(guard, "foreign_mode", lambda: True)
    calls = _whisper(monkeypatch, ES)
    assert vp.backfill_overflow(guard) == 0 and calls == []


def _fill_quota(guard):
    """記片名額 (EARLY_DEFER_MAX) 用完：之後標日／韓的片走 ⑧ 名額外留音訊。"""
    for _ in range(g.EARLY_DEFER_MAX):
        assert guard.defer(_audio(0), "<|ko|>", "t", {}, early=True)


def _dek(guard, o):
    return guard.keep_dropped_extra({"audio": _audio(1), "lang": "<|ja|>", "text": "モズバリオ.", "sv_out": o, "t": 0.0})


def test_jako_evicts_newest_gap_before_any_dek():
    """0092 規格 (Mac 抽查 H2)：名額裡 ⑮ 片和 ⑬ 片都有時，⑧ 的日／韓片先擠「最新一片 ⑬ 片」，⑮ 片不動。
    交錯放 d0、n0、d1、n1 (OVERFLOW_MAX 4 滿) → 擠 n1；先擠 ⑮ 的寫法會擠 d1。"""
    assert g.OVERFLOW_MAX == 4
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    d0, n0, d1, n1 = {}, {}, {}, {}
    assert _dek(guard, d0)
    assert guard.keep_overflow(_audio(2), "<|nospeech|>", ".", n0)
    assert _dek(guard, d1)
    assert guard.keep_overflow(_audio(3), "<|nospeech|>", ".", n1)
    _fill_quota(guard)
    ko = {}
    assert guard.keep_overflow(_audio(4), "<|ko|>", "디아시파.", ko)
    assert n1["overflow_kept"] is False and n0["overflow_kept"] is True
    assert d0["overflow_kept"] is True and d1["overflow_kept"] is True and ko["overflow_kept"] is True
    outs = [it["sv_out"] for it in guard.take_overflow()]
    assert [id(o) for o in outs] == [id(d0), id(n0), id(d1), id(ko)]


def test_jako_evicts_newest_dek_when_no_gap():
    """0092 規格 (Mac 抽查 H1)：名額全是 ⑮ 片 (d0～d3) 時，⑧ 的日／韓片擠「最新一片 ⑮ 片」d3；擠最舊的寫法會擠 d0。"""
    assert g.OVERFLOW_MAX == 4
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    ds = [{} for _ in range(4)]
    assert all(_dek(guard, o) for o in ds)
    _fill_quota(guard)
    ja = {}
    assert guard.keep_overflow(_audio(5), "<|ja|>", "モバリ。テ", ja)
    assert ds[3]["overflow_kept"] is False
    assert all(o["overflow_kept"] is True for o in ds[:3]) and ja["overflow_kept"] is True
    outs = [it["sv_out"] for it in guard.take_overflow()]
    assert [id(o) for o in outs] == [id(ds[0]), id(ds[1]), id(ds[2]), id(ja)]
