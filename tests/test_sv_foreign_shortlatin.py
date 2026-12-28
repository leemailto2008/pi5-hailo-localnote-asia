"""12-22 提案 (sv-foreign-shortlatin)：外語會議已成立時，SenseVoice 標日／韓、寫出假名／諺文亂碼，Whisper 寫拉丁字母但不到 3 個詞
(whisper_verdict 判「看不出來」) 也換成 Whisper 的字；只用在換字、不投票，外語會議沒成立不換。
.228 v40 藍牙馬來文第 2 場「バイクはスバゲルムさん。」→ Whisper「Baikla, Sabagerumusana.」留了 11 個假名；v39 藍牙第 1 場「ja리riika.」同類。日韓英都要測。"""
import sys
import types

import numpy as np
import pytest

sys.modules.setdefault("config", types.SimpleNamespace(WHISPER_MODEL_SIZE="small", WHISPER_DEVICE="cpu", WHISPER_COMPUTE_TYPE="int8",
                                                       DEFAULT_TTS_VOICE="zh-TW-HsiaoChenNeural", DATA_DIR="/nonexistent-shortlatin"))
import stt_worker as stw  # noqa: E402
import sv_lang_guard as g  # noqa: E402
import sv_worker as svw  # noqa: E402
import refine_transcript as rt  # noqa: E402
import voice_pipeline as vp  # noqa: E402

AUDIO = np.zeros(16000, dtype=np.float32)
JA_JUNK, MS_SHORT = "バイクはスバゲルムさん。", "Baikla, Sabagerumusana."
KO_JUNK = "ja리riika."
MS_LONG = "Kami telah memasang lapan lampu amaran dan semua orang mesti menamatkan latihan."
EN_JUNK = "Dsanghma Uangjiatmas, Davidong Jarato and the brusters."


@pytest.mark.parametrize("sv_lang,sv_text,wtext,want", [
    ("<|ja|>", JA_JUNK, MS_SHORT, True),                       # 馬來文會議：假名亂碼＋短拉丁字 → 換
    ("<|ko|>", KO_JUNK, "Silakan hantarkan.", True),           # 韓文標記、夾諺文的亂碼＋短拉丁字 (2 個詞) → 換
    ("<|ko|>", KO_JUNK, "Sila hantar nama.", False),           # 3 個詞：原本就判外語 (whisper_verdict)，不是這條規則管的
    ("<|ko|>", "괜찮아요.", "Okay, thanks.", True),             # 英文會議被標 ko、Whisper 寫 2 個英文字 (外語會議已成立時才用得到)
    ("<|ja|>", "それでは始めます。", "それでは始めます", False),   # 真的日文：Whisper 寫日文 → 判支援，不換
    ("<|ko|>", "회의를 시작하겠습니다.", "회의를 시작하겠습니다", False),  # 真的韓文
    ("<|ja|>", "ja riika.", MS_SHORT, False),                  # SenseVoice 沒有假名／諺文 → 不算
    ("<|en|>", "Thank you.", "Terima kasih.", False),          # 標 en 的片走 whisper_verdict 原規則
    ("<|ko|>", "아야마.", "Aya ma", False),                     # 拉丁字母太少 (< 8)
    ("<|ja|>", JA_JUNK, "", False),
])
def test_short_latin_garbage(sv_lang, sv_text, wtext, want):
    assert g.short_latin_garbage(sv_lang, sv_text, wtext) is want
    assert g.replace_ok(sv_lang, sv_text, wtext) is (want or g.whisper_verdict(sv_lang, sv_text, wtext) == "foreign")


@pytest.mark.parametrize("sv_lang,sv_text", [("<|ja|>", "あ。"), ("<|ko|>", "음."), ("<|ja|>", "えっと"), ("<|ko|>", "네, 네.")])
def test_noise_length_sv_text_not_replaced(sv_lang, sv_text):
    """Mac P238 低1：SenseVoice 只寫 3 個字以內 (sv_is_noise 判底噪的長度) 的片，Whisper 寫「Thank you.」也不換。"""
    assert not g.short_latin_garbage(sv_lang, sv_text, "Thank you.")
    assert g.SHORT_LATIN_MIN_SV_CHARS == rt.SV_NOISE_MAX_CHARS + 1


@pytest.mark.parametrize("sv_text", ["\uff8a\uff9e\uff72\uff78\uff8a\uff7d\uff8a\uff9e\uff79\uff9e\uff99\uff91\uff7b\uff9d",   # 半形片假名 ﾊﾞｲｸﾊｽﾊﾞｹﾞﾙﾑｻﾝ
                                     "\u314b\u314b\u314b \u3131\u3134\u3137 ok"])                              # 諺文相容字母 ㅋㅋㅋ ㄱㄴㄷ
def test_halfwidth_kana_and_compat_jamo_count(sv_text):
    """Mac P238 R6：半形片假名、諺文相容字母也算假名／諺文。"""
    assert g.short_latin_garbage("<|ja|>", sv_text, MS_SHORT)


def test_multiplication_sign_not_latin():
    """Mac P238 R7：乘號、除號不是字母，不算拉丁字母。"""
    assert not g.short_latin_garbage("<|ja|>", JA_JUNK, "\u00d7" * 8)
    assert not g.short_latin_garbage("<|ja|>", JA_JUNK, "\u00d7\u00f7 Baik ok")


def test_long_latin_still_foreign():
    assert g.whisper_verdict("<|ja|>", JA_JUNK, MS_LONG) == "foreign" and g.replace_ok("<|ja|>", JA_JUNK, MS_LONG)


def _foreign_guard():
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    for _ in range(3):
        guard.decide("<|en|>", EN_JUNK, MS_LONG)
    assert guard.foreign_mode()
    return guard


def test_decide_replaces_only_in_foreign_mode_without_voting():
    guard = _foreign_guard()
    before = list(guard._memory._items)
    assert guard.decide("<|ja|>", JA_JUNK, MS_SHORT) == "whisper"
    assert list(guard._memory._items) == before and guard.foreign_mode()   # 票照舊是「看不出來」(None，不記票)，不多一張外語票
    fresh = g.ForeignLangGuard(clock=lambda: 0.0)
    assert fresh.decide("<|ja|>", JA_JUNK, MS_SHORT) is None and not fresh.foreign_mode()   # 外語會議沒成立：不換


@pytest.mark.parametrize("sv_text,wtext,lang", [(JA_JUNK, MS_SHORT, "<|ja|>"), (KO_JUNK, "Silakan hantarkan.", "<|ko|>")])
def test_retro_replaces_short_latin_in_foreign_meeting(sv_text, wtext, lang):
    guard = _foreign_guard()
    segs = ["a", sv_text]
    recs = [{"src": "sv", "lang": "<|en|>", "text": EN_JUNK, "wtext": MS_LONG}, {"src": "sv", "lang": lang, "text": sv_text, "wtext": wtext}]
    assert g.retro_foreign_segments(guard, segs, recs, lambda s: s) == 2 and segs[1] == wtext


@pytest.mark.parametrize("sv_text,wtext", [("それでは始めます。", "それでは始めます"), ("회의를 시작하겠습니다.", "회의를 시작하겠습니다")])
def test_retro_keeps_real_ja_ko(sv_text, wtext):
    guard = _foreign_guard()
    segs = [sv_text]
    recs = [{"src": "sv", "lang": "<|ja|>" if "ま" in sv_text else "<|ko|>", "text": sv_text, "wtext": wtext}]
    assert g.retro_foreign_segments(guard, segs, recs, lambda s: s) == 0 and segs == [sv_text]


def _sv_seq(monkeypatch, seq):
    it = iter(seq)

    def fake(a):
        lang, text = next(it)
        return {"text": text, "raw_text": text, "lang": lang, "emotion": "<|EMO_UNKNOWN|>", "tokens": ["x"], "timestamps": [0.1]}
    monkeypatch.setattr(svw.sv_worker, "transcribe", fake)
    monkeypatch.setattr(vp, "speech_to_text", lambda *a, **k: "不該呼叫")


def test_live_path_malay_meeting_short_latin_slice(monkeypatch):
    """馬來文會議：開頭 2 片標 ko (亂碼) 記下、第 3 片標 en 觸發 → 外語會議成立；第 4 片標 ja 寫假名亂碼、Whisper 只寫 2 個字 → 當場改用 Whisper。"""
    _sv_seq(monkeypatch, [("<|ko|>", "본, 그 소라 해."), ("<|ko|>", "본, 그 소라 해."), ("<|en|>", EN_JUNK), ("<|ja|>", JA_JUNK)])
    replies = iter([MS_LONG, MS_LONG, MS_LONG, MS_SHORT])
    monkeypatch.setattr(stw.stt_worker, "transcribe", lambda a, language=None: {"text": next(replies), "model": "Whisper-Medium"})
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    outs = [{} for _ in range(4)]
    texts = [vp.speech_to_text_live(AUDIO, "sensevoice", sv_out=o, lang_guard=guard) for o in outs]
    assert guard.foreign_mode() and texts[3] == MS_SHORT and outs[3].get("use") == "whisper"


def test_live_path_japanese_meeting_unchanged(monkeypatch):
    """真的日文會議：外語會議不成立 → 字照用 SenseVoice、不叫 Whisper (同提案前)。"""
    _sv_seq(monkeypatch, [("<|ja|>", "それでは始めます。")] * 4)
    calls = []
    monkeypatch.setattr(stw.stt_worker, "transcribe", lambda a, language=None: calls.append(1) or {"text": MS_SHORT})
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    texts = [vp.speech_to_text_live(AUDIO, "sensevoice", sv_out={}, lang_guard=guard) for _ in range(4)]
    assert texts == ["それでは始めます。"] * 4 and calls == [] and not guard.foreign_mode()


def test_backfill_early_short_latin_keeps_wtext_without_vote(monkeypatch):
    """開頭記下的日／韓片補比對：短拉丁字 (判看不出來) → 不投票，但留 Whisper 文字 (外語會議成立時錄完補換用得到)。"""
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    out = {}
    rec = {"src": "sv"}
    out["_rec"] = rec
    assert guard.defer(AUDIO, "<|ja|>", JA_JUNK, out, early=True)
    monkeypatch.setattr(stw.stt_worker, "transcribe", lambda a, language=None: {"text": MS_SHORT})
    before = list(guard._memory._items)
    assert vp._backfill_deferred_probes(guard) == 0
    assert out["wtext"] == MS_SHORT and rec["wtext"] == MS_SHORT and list(guard._memory._items) == before


def _sl(lang, text, w):
    return {"sv_lang": lang, "sv_text": text, "wtext": w}


def test_refine_choices_short_latin_in_foreign_window():
    """高精度稿 (SenseVoice 重用即時切片)：假名亂碼配短拉丁字的片，前後有判斷的片六成以上、至少 3 片判外語 → 也換；別片的判斷不變。"""
    fg = _sl("<|en|>", EN_JUNK, MS_LONG)
    slices = [fg, fg, _sl("<|ja|>", JA_JUNK, MS_SHORT), fg, {}]
    assert g.refine_whisper_choices(slices) == [0, 1, 2, 3]
    assert g.refine_whisper_choices([fg, fg, fg, {}]) == [0, 1, 2]


def test_refine_choices_short_latin_not_enough_foreign():
    fg = _sl("<|en|>", EN_JUNK, MS_LONG)
    ok = _sl("<|en|>", "Thank you all for coming today.", "Thank you all for coming today.")
    assert g.refine_whisper_choices([fg, _sl("<|ja|>", JA_JUNK, MS_SHORT), ok, ok]) == []


def test_refine_choices_real_ja_meeting_unchanged():
    ja = _sl("<|ja|>", "それでは始めます。", "それでは始めます")
    assert g.refine_whisper_choices([ja] * 5) == []
