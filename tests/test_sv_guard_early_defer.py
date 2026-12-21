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
    for _ in range(g.EARLY_DEFER_MAX):
        assert guard.defer(AUDIO, "<|ko|>", "t", {}, early=True)
    assert not guard.wants_early_defer("<|ko|>")          # 名額用完 (外語會議成立前最多 EARLY_DEFER_MAX 片)
    assert not guard.defer(AUDIO, "<|ko|>", "t", {}, early=True)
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
    assert [bool(o.get("probe_deferred")) for o in outs] == [True] * min(6, g.EARLY_DEFER_MAX) + [False] * (6 - min(6, g.EARLY_DEFER_MAX))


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



def test_malay_meeting_many_korean_junk_slices_all_get_whisper_text(monkeypatch):
    """12-21 藍牙馬來文：前 6 片 SenseVoice 都標 ko (亂碼)，第 7 片標 en。外語會議成立前記下的 6 片在第 7 片時一起補比對，
    retro_foreign_segments 全部換掉 (只記 2 片時第 3～6 片留著亂碼)。"""
    MS_WH = "Baiklah, mari kita mulakan mesyuarat mingguan hari ini."
    _sv_seq(monkeypatch, [("<|ko|>", KO_JUNK)] * 6 + [("<|en|>", EN_JUNK)])
    calls = []
    monkeypatch.setattr(stw.stt_worker, "transcribe",
                        lambda a, language=None: calls.append(language) or {"text": MS_WH, "model": "Whisper-Medium"})
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    outs = [{} for _ in range(7)]
    recs = [{"src": "sv"} for _ in range(7)]
    segs = []
    for o, r in zip(outs, recs):
        t = vp.speech_to_text_live(AUDIO, "sensevoice", sv_out=o, lang_guard=guard)
        o["_rec"] = r
        r.update(lang=o.get("lang", ""), text=o.get("raw_text", ""))
        if o.get("use") == "whisper":
            r["use"] = "whisper"
        segs.append(t)
    n_early = min(6, g.EARLY_DEFER_MAX)
    assert len(calls) == n_early + 1                       # 第 7 片：補 n_early 片＋比對這片
    assert guard.foreign_mode() and segs[6] == MS_WH
    g.retro_foreign_segments(guard, segs, recs, lambda s: s)
    assert segs[:n_early] == [MS_WH] * n_early


def test_early_deferred_slices_expire(monkeypatch):
    """日文會議很久以後才出現一片標 en：多記的日文片 (第 DEFER_MAX 個以後) 超過 EARLY_DEFER_TTL 秒就不補比對；
    前 DEFER_MAX 個記下的片不看時間 (＝8ddcef1，Mac P228 低5)。"""
    now = [0.0]
    guard = g.ForeignLangGuard(clock=lambda: now[0])
    for t in "abcd":
        guard.defer(AUDIO, "<|ja|>", t, {}, early=True)
    now[0] = g.EARLY_DEFER_TTL + 1
    assert [it["text"] for it in guard.take_pending()] == ["a", "b"]
    guard2 = g.ForeignLangGuard(clock=lambda: now[0])
    guard2.defer(AUDIO, "<|ja|>", "a", {}, early=True)
    guard2.defer(AUDIO, "<|en|>", "x", {})                  # 一般 defer 的片不過期
    guard2.defer(AUDIO, "<|ja|>", "c", {}, early=True)      # 第 3 個記下的 early＝多記的
    now[0] += g.EARLY_DEFER_TTL + 1
    assert [it["text"] for it in guard2.take_pending()] == ["a", "x"]


def test_japanese_meeting_english_slice_drops_early_backfill(monkeypatch):
    """日文會議開頭出現一片標 en (真英文)：先比對這片、判支援 → 先記下的日文片丟掉不補 (只叫 1 次 Whisper，不多等)。"""
    _sv_seq(monkeypatch, [("<|ja|>", "それでは始めます。")] * 4 + [("<|en|>", "Okay let's start today's weekly meeting")])
    calls = []
    monkeypatch.setattr(stw.stt_worker, "transcribe",
                        lambda a, language=None: calls.append(language) or {"text": "Okay, let's start today's weekly meeting."})
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    outs = [{} for _ in range(5)]
    texts = [vp.speech_to_text_live(AUDIO, "sensevoice", sv_out=o, lang_guard=guard) for o in outs]
    assert len(calls) == 1 + g.DEFER_MAX                   # 英文那片＋只補前 DEFER_MAX 片 (多記的丟掉，＝8ddcef1 的補比對量)
    assert texts[:4] == ["それでは始めます。"] * 4 and not guard.foreign_mode()
    assert guard.take_pending() == []


def test_drop_extra_early_keeps_normal_deferred_items():
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    for t in "abc":
        guard.defer(AUDIO, "<|ja|>", t, {}, early=True)
    assert guard.drop_extra_early("<|en|>", "hello there my friend", "Hello there my friend, how are you") == 1
    assert [it["text"] for it in guard.take_pending()] == ["a", "b"]    # 前 DEFER_MAX 片照補 (＝8ddcef1)，第 3 片丟
    g2 = g.ForeignLangGuard(clock=lambda: 0.0)
    g2.defer(AUDIO, "<|ko|>", "a", {}, early=True)
    g2.defer(AUDIO, "<|en|>", "x", {})
    assert g2.drop_extra_early("<|en|>", "hello there my friend", "Hello there my friend, how are you") == 0
    assert [it["text"] for it in g2.take_pending()] == ["a", "x"]       # 一般 defer 的片不丟
    g3 = g.ForeignLangGuard(clock=lambda: 0.0)
    for t in "abc":
        g3.defer(AUDIO, "<|ko|>", t, {}, early=True)
    assert g3.drop_extra_early("<|en|>", "Iju could show", "Hay un curso de técnicas de presentación") == 0   # 外語：不丟
    assert [it["text"] for it in g3.take_pending()] == ["a", "b", "c"]


def test_foreign_meeting_with_real_english_greeting_still_fixes_first_two():
    """西文會議開頭一句真英文 (判 ok)：前 DEFER_MAX 片 ko 亂碼照補 (8ddcef1 會換的照換)，只丟多記的。"""
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    for _ in range(4):
        guard.defer(AUDIO, "<|ko|>", KO_JUNK, {}, early=True)
    assert guard.drop_extra_early("<|en|>", "Good morning everyone", "Good morning everyone") == 2
    assert len(guard.take_pending()) == g.DEFER_MAX


# ---- 12-21 v2 (Mac P228 中1／低4／低5／R7)：觸發片不是判外語就丟多記的；多記的照這場記下的順序 (seq) 算 ----

def _pipe_guard(monkeypatch, seq, whisper_text):
    _sv_seq(monkeypatch, seq)
    calls = []

    def tr(a, language=None):
        calls.append(language)
        if whisper_text is None:
            raise RuntimeError("NPU busy")
        return {"text": whisper_text}
    monkeypatch.setattr(stw.stt_worker, "transcribe", tr)
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    outs = [{} for _ in seq]
    texts = [vp.speech_to_text_live(AUDIO, "sensevoice", sv_out=o, lang_guard=guard) for o in outs]
    return guard, calls, texts


def test_v2_unclear_trigger_drops_extra_like_8ddcef1(monkeypatch):
    """中1：日文會議前 6 片標 ja、第 7 片「Thank you.」(Whisper 寫長句、字重疊不到一半 → 看不出來)：只補前 DEFER_MAX 片＋這片＝3 次。"""
    seq = [("<|ja|>", "それでは始めます。")] * 6 + [("<|en|>", "thank you")]
    guard, calls, texts = _pipe_guard(monkeypatch, seq, "Thank you very much everyone.")
    assert g.whisper_verdict("<|en|>", "thank you", "Thank you very much everyone.") != "foreign"
    assert len(calls) == 1 + g.DEFER_MAX and texts[:6] == ["それでは始めます。"] * 6 and guard.take_pending() == []


def test_v2_npu_fail_on_trigger_drops_extra(monkeypatch):
    """R7：觸發片 Whisper 不能用 (NPU 忙)：多記的丟掉，只試補前 DEFER_MAX 片 (一樣不能用就不投票)。"""
    seq = [("<|ko|>", "본, 그 소라 해.")] * 6 + [("<|en|>", "Iju could show")]
    guard, calls, texts = _pipe_guard(monkeypatch, seq, None)
    assert len(calls) == 1 + g.DEFER_MAX and guard.take_pending() == [] and not guard.foreign_mode()


def test_v2_regular_defer_between_early_counts_toward_first_slots():
    """低4：[early ja, 一般 defer en, early ja, early ja]，觸發片判支援 → 只留前 DEFER_MAX 個記下的 (early 0、一般 1)＝8ddcef1 的 3 次。"""
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    guard.defer(AUDIO, "<|ja|>", "j0", {}, early=True)
    guard.defer(AUDIO, "<|en|>", "e1", {})
    guard.defer(AUDIO, "<|ja|>", "j2", {}, early=True)
    guard.defer(AUDIO, "<|ja|>", "j3", {}, early=True)
    assert guard.drop_extra_early("<|en|>", "hello there my friend", "Hello there my friend, how are you") == 2
    assert [it["text"] for it in guard.take_pending()] == ["j0", "e1"]


def test_v2_second_wave_of_early_slices_is_all_extra():
    """日文會議補過一次後再記下的日文片都是多記的 (seq ≥ DEFER_MAX)：下一片判支援時全丟，不會每次都再補 2 片 (8ddcef1 不再記)。"""
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    for t in "ab":
        guard.defer(AUDIO, "<|ja|>", t, {}, early=True)
    assert guard.drop_extra_early("<|en|>", "hello there my friend", "Hello there my friend, how are you") == 0
    assert len(guard.take_pending()) == 2
    for t in "cd":
        assert guard.defer(AUDIO, "<|ja|>", t, {}, early=True)
    assert guard.drop_extra_early("<|en|>", "hello there my friend", "Hello there my friend, how are you") == 2
    assert guard.take_pending() == []


def test_v2_ttl_never_drops_first_slots():
    """低5：西文會議第一片標 en 的片在開錄 96 s 才出現：前 DEFER_MAX 個記下的 ko 亂碼照補 (＝8ddcef1)。"""
    now = [0.0]
    guard = g.ForeignLangGuard(clock=lambda: now[0])
    guard.defer(AUDIO, "<|ko|>", "k0", {}, early=True)
    now[0] = 8.0
    guard.defer(AUDIO, "<|ko|>", "k1", {}, early=True)
    now[0] = 96.0
    assert [it["text"] for it in guard.take_pending()] == ["k0", "k1"]


# ---- 12-21 v3 直接單元測試 (Mac P231 R9) ----

def test_v3_backfill_flag_only_foreign():
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    assert not guard.extra_backfill_allowed()
    for v in ("ok", None, "", "OK"):
        guard.note_backfill_verdict(v)
    assert not guard.extra_backfill_allowed()
    guard.note_backfill_verdict("foreign")
    assert not guard.extra_backfill_allowed()   # P231 低1：1 片判外語還不夠 (開頭一片誤判不整場打開)
    guard.note_backfill_verdict("foreign")
    assert guard.extra_backfill_allowed()
    guard.note_backfill_verdict("ok")          # 一旦成立整場不清
    assert guard.extra_backfill_allowed()


def test_v3_single_misjudged_first_slice_does_not_open(monkeypatch):
    """P231 低1：日文會議第 1 片真日文被 Whisper 寫成英文翻譯 (判外語)、第 2 片判支援，之後 4 片日文，觸發片判外語 →
    只有 1 片佐證，多記的不補 → 觸發片 3 次＝8ddcef1 (原本 1 片就打開：7 次)。"""
    seq = [("<|ja|>", "それでは始めます。")] * 6 + [("<|en|>", "Thank you")]
    _sv_seq(monkeypatch, seq)
    texts = iter(["Let's begin now.", "それでは始めます。"] + ["Merci beaucoup à tous pour votre présence ici"] * 10)
    calls = []
    monkeypatch.setattr(stw.stt_worker, "transcribe", lambda a, language=None: calls.append(1) or {"text": next(texts)})
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    for _ in seq:
        vp.speech_to_text_live(AUDIO, "sensevoice", sv_out={}, lang_guard=guard)
    assert not guard.extra_backfill_allowed() and len(calls) == 1 + g.DEFER_MAX


def test_v3_regular_en_defer_judged_foreign_corroborates(monkeypatch):
    """前 2 個記下的是一般 defer 的 en 片 (外語被 SenseVoice 寫成英文)、Whisper 寫西文 → 判外語 → 多記的 ko 片照補。"""
    seq = [("<|en|>", "I see you cannot see")] * 2 + [("<|ko|>", "본, 그 소라 해.")] * 4 + [("<|en|>", "Iju could show")]
    _sv_seq(monkeypatch, seq)
    calls = []
    monkeypatch.setattr(stw.stt_worker, "transcribe",
                        lambda a, language=None: calls.append(1) or {"text": "Hay un curso de técnicas de presentación el dos."})
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    for _ in seq:
        vp.speech_to_text_live(AUDIO, "sensevoice", sv_out={}, lang_guard=guard)
    assert guard.extra_backfill_allowed() and len(calls) == 1 + 2 + 4


def test_v3_trigger_time_taken_before_trigger_whisper(monkeypatch):
    """TTL 用觸發片叫 Whisper 之前的時間：觸發片 Whisper 花 10 s 時，記下 85 s 的多記片照補 (v2 會丟)。"""
    now = [0.0]
    seq = [("<|ko|>", "본, 그 소라 해.")] * 3 + [("<|en|>", "Iju could show")]
    _sv_seq(monkeypatch, seq)
    calls = []

    def tr(a, language=None):
        calls.append(now[0])
        now[0] += 10.0 if len(calls) == 1 else 0.0       # 觸發片 (第一個叫的) 花 10 s
        return {"text": "Hay un curso de técnicas de presentación el dos."}
    monkeypatch.setattr(stw.stt_worker, "transcribe", tr)
    guard = g.ForeignLangGuard(clock=lambda: now[0])
    for k, _ in enumerate(seq):
        now[0] = 0.0 if k < 3 else 85.0
        vp.speech_to_text_live(AUDIO, "sensevoice", sv_out={}, lang_guard=guard)
    assert len(calls) == 1 + 3                            # 第 3 個記下的 (多記的) 照補：85 s ≤ 90 s


def test_v3_take_pending_now_argument():
    now = [0.0]
    guard = g.ForeignLangGuard(clock=lambda: now[0])
    for k in range(3):
        guard.defer(AUDIO, "<|ja|>", f"j{k}", {}, early=True)
    now[0] = 500.0                                        # 現在早就過期，但給的 now 還在 TTL 內
    assert len(guard.take_pending(g.EARLY_DEFER_TTL)) == 3

