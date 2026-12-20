"""12-21：SenseVoice＋語系自動，開頭標日／韓的片也先記下來 (sv_lang_guard.EARLY_DEFER_LANGS)，之後有要比對的片時一起補比對。
法／西文會議第一片 SenseVoice 常標 <|ko|>／<|ja|> 寫出韓文／假名亂碼 (.228 fr_short 9 場開頭「본, 그 소라 해.」、藍牙 es_short
「上の エペセモスラル を…」)；原本這片沒比對過、沒有 Whisper 文字，外語會議成立後也換不掉。"""
import sys
import types

import numpy as np

sys.modules.setdefault("config", types.SimpleNamespace(WHISPER_MODEL_SIZE="small", WHISPER_DEVICE="cpu", WHISPER_COMPUTE_TYPE="int8",
                                                       DEFAULT_TTS_VOICE="zh-TW-HsiaoChenNeural", DATA_DIR="/nonexistent-early"))
import stt_worker as stw  # noqa: E402
import sv_lang_guard as g  # noqa: E402
import sv_worker as svw  # noqa: E402
import voice_pipeline as vp  # noqa: E402

AUDIO = np.zeros(16000, dtype=np.float32)
KO_JUNK = "본, 그 소라 해."
EN_JUNK = "Iju could show the technique as the presenttaion andem containedtrainos personas."
ES_WH = "Hay un curso de técnicas de presentación el 2 de septiembre con 30 plazas."


def _sv_seq(monkeypatch, seq):
    """sv_worker.transcribe 依序回 (lang, text)。"""
    it = iter(seq)

    def fake(a):
        lang, text = next(it)
        return {"text": text, "raw_text": text, "lang": lang, "emotion": "<|EMO_UNKNOWN|>", "tokens": ["x"], "timestamps": [0.1]}
    monkeypatch.setattr(svw.sv_worker, "transcribe", fake)
    monkeypatch.setattr(vp, "speech_to_text", lambda *a, **k: "不該呼叫")


def test_wants_early_defer_only_ja_ko_at_start():
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    assert guard.wants_early_defer("<|ja|>") and guard.wants_early_defer("<|ko|>")
    assert not guard.wants_early_defer("<|zh|>") and not guard.wants_early_defer("<|en|>") and not guard.wants_early_defer("<|yue|>")
    for _ in range(g.DEFER_MAX):
        guard.defer(AUDIO, "<|ko|>", "t", {})
    assert not guard.wants_early_defer("<|ko|>")          # 名額用完 (每場 DEFER_MAX 片)
    tail = g.ForeignLangGuard(clock=lambda: 0.0)
    tail.tail_only = True
    assert not tail.wants_early_defer("<|ja|>")


def test_wants_early_defer_disabled(monkeypatch):
    monkeypatch.setattr(g, "ENABLED", False)
    assert not g.ForeignLangGuard(clock=lambda: 0.0).wants_early_defer("<|ja|>")


def test_japanese_meeting_never_calls_whisper(monkeypatch):
    """真的日文會議：開頭兩片記下來，後面都標 ja 不觸發比對 → 不叫 Whisper，字照用 SenseVoice。"""
    _sv_seq(monkeypatch, [("<|ja|>", "それでは始めます。")] * 6)
    calls = []
    monkeypatch.setattr(stw.stt_worker, "transcribe", lambda a, language=None: calls.append(1) or {"text": "x"})
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    outs = [{} for _ in range(6)]
    texts = [vp.speech_to_text_live(AUDIO, "sensevoice", sv_out=o, lang_guard=guard) for o in outs]
    assert texts == ["それでは始めます。"] * 6 and calls == []
    assert [bool(o.get("probe_deferred")) for o in outs] == [True, True, False, False, False, False]


def test_spanish_meeting_first_korean_junk_gets_whisper_text(monkeypatch):
    """西文會議：第一片標 ko (亂碼)、後面標 en (亂碼)。第一片記下來 → 第三片時補比對 (3 票外語) → 第一片有 Whisper 文字，
    retro_foreign_segments 換掉；第三片當場改用 Whisper。"""
    _sv_seq(monkeypatch, [("<|ko|>", KO_JUNK), ("<|en|>", EN_JUNK), ("<|en|>", EN_JUNK)])
    calls = []
    monkeypatch.setattr(stw.stt_worker, "transcribe",
                        lambda a, language=None: calls.append(language) or {"text": ES_WH, "model": "Whisper-Medium"})
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    outs = [{} for _ in range(3)]
    recs = [{"src": "sv"} for _ in range(3)]
    segs = []
    for o, r in zip(outs, recs):
        t = vp.speech_to_text_live(AUDIO, "sensevoice", sv_out=o, lang_guard=guard)
        o["_rec"] = r                                      # meeting_minutes 掛上切片紀錄 (lang／text 照 SenseVoice)
        r.update(lang=o.get("lang", ""), text=o.get("raw_text", ""))
        if o.get("use") == "whisper":
            r["use"] = "whisper"
        segs.append(t)
    assert segs[0] == KO_JUNK and segs[1] == EN_JUNK and segs[2] == ES_WH
    assert calls == [None, None, None]                     # 第三片：補前兩片＋比對這片
    assert outs[0]["wtext"] == ES_WH and recs[0]["wtext"] == ES_WH
    assert guard.foreign_mode()
    n = g.retro_foreign_segments(guard, segs, recs, lambda s: s)
    assert n == 2 and segs == [ES_WH, ES_WH, ES_WH]


def test_korean_meeting_with_english_word_compares_early_slices_as_ok(monkeypatch):
    """韓文會議中間有一片標 en：開頭兩片 (ko) 已記下來 → 這片當場比對時一起補比對，Whisper 寫韓文 → 判支援，字都不換。"""
    _sv_seq(monkeypatch, [("<|ko|>", "회의를 시작하겠습니다."), ("<|ko|>", "첫 번째 안건은 교육입니다."), ("<|en|>", "OK good")])
    monkeypatch.setattr(stw.stt_worker, "transcribe", lambda a, language=None: {"text": "회의를 시작하겠습니다 오케이"})
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    outs = [{} for _ in range(3)]
    texts = [vp.speech_to_text_live(AUDIO, "sensevoice", sv_out=o, lang_guard=guard) for o in outs]
    assert texts == ["회의를 시작하겠습니다.", "첫 번째 안건은 교육입니다.", "OK good"]
    assert not guard.foreign_mode() and all(o.get("use") != "whisper" for o in outs)


def test_should_probe_called_once_per_slice(monkeypatch):
    """should_probe 有計數副作用 (英文會議每 OK_PROBE_EVERY 片比對一次)：每片只呼叫一次。"""
    _sv_seq(monkeypatch, [("<|en|>", "hello there")])
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    n = []
    real = guard.should_probe
    monkeypatch.setattr(guard, "should_probe", lambda lang: n.append(lang) or real(lang))
    vp.speech_to_text_live(AUDIO, "sensevoice", sv_out={}, lang_guard=guard)
    assert n == ["<|en|>"]


def test_refine_choices_include_early_korean_junk_slice():
    """高精度稿 (refine_whisper_choices) 也用得到：開頭標 ko 的亂碼片補比對後有 Whisper 文字，和後面判外語的片一起換。"""
    first = {"sv_lang": "<|ko|>", "sv_text": KO_JUNK, "wtext": ES_WH}
    slices = [first] + [{"sv_lang": "<|en|>", "sv_text": EN_JUNK, "wtext": ES_WH} for _ in range(4)]
    assert g.refine_whisper_choices(slices) == [0, 1, 2, 3, 4]
    # 8ddcef1 之前：第一片沒有 Whisper 文字 → 不會被選
    assert 0 not in g.refine_whisper_choices([{"sv_lang": "<|ko|>", "sv_text": KO_JUNK}] + slices[1:])

