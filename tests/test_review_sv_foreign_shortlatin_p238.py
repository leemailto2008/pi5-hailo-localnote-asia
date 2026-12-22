# -*- coding: utf-8 -*-
"""P238 (localnote@mac，2026-12-23)：審查 sv-foreign-shortlatin (外語會議裡日／韓標記的假名／諺文亂碼配短拉丁字也換成 Whisper，
PC 01968f7＝Mac 0e841b2) 的重現測試，順看 0024 (PC 2c2327b＝Mac 132a577)。只報不修。

審查對象：0e841b2 (25ae59b＋PC 25 個 patch)。主要看 0025 (git diff 132a577 0e841b2)：sv_lang_guard.short_latin_garbage／replace_ok、
decide 的回傳、retro_foreign_segments、refine_whisper_choices 的 short 窗、voice_pipeline._backfill_deferred_probes 留 wtext、backfill_overflow。
報告：mac_reports/P238-localnote-sv-foreign-shortlatin.md。這個檔只在有 sv_lang_guard.short_latin_garbage 的分支上跑 (沒有就整檔 skip)。

做法：
- 沿用 P236 harness (test_review_sv_foreign_overflow_p236._run／_end：切片迴圈、錄完收尾、補換都用 meeting_minutes.py 的原始碼；
  假 sv_worker／stt_worker、假時鐘)。只 import、不改。
- 新舊對照：off＝把 sv_lang_guard.short_latin_garbage 換成永遠 False (decide、retro、refine、_backfill_deferred_probes、backfill_overflow
  都在呼叫時才取這個名字，所以等於 132a577 的行為；報告另在 132a577／0e841b2 的 archive 複本跑同一組情境確認 off＝132a577)。
- 日文、韓文、英文輸入：請看 1～5 每一項都有。日＝外語 (馬來文) 被標 ja；韓＝馬來文被標 ko；英＝英文會議被標 ko
  (Whisper 寫英文，換成英文是想要的)。真的日／韓文會議另有「Whisper 寫成 1～2 個字的英文翻譯／羅馬字」的片 (x_rt_*)。
- 隨機：random.Random(固定種子)。SEED_STR＝2381 (隨機字串 N_STR 組，驗 0.8 那個條件從來不起作用)；
  SEED_FLOW＝2382 (每語 N_FLOW 場隨機會議，新舊對照的不變量＋誤成立頻率；報告另用同一個產生器跑每語 300 場)。
- 會失敗的 (審查判定為問題的) 寫 strict xfail；不改 code_dispatcher/、hailo_whisper/、tools/e2e/，也不改 PC 的測試檔。
- 字元：檔案是 UTF-8。資料字串裡的日文、韓文和全形標點直接寫；半形片假名、諺文相容字母／Jamo、片假名音標擴充、全形拉丁字母、
  乘號 (U+00D7) 一律寫 \\u 跳脫 (註明是什麼字)。這個檔沒有全形空白 (U+3000)、零寬字元 (U+200B 等)。
- 測試執行時不呼叫 git，不讀真的 live_asr.json、紀要、逐字稿；人名用「Encik Wang」這類假名。時間一律是假時鐘，不 sleep。
未在 Windows／Pi 驗證；未用真實資料驗證 (只用自己造的切片文字、合成音訊)。
"""
import collections
import random
import re
import types

import numpy as np  # noqa: F401
import pytest

import test_review_sv_early_p228 as T

if "def short_latin_garbage(" not in T.GUARD_SRC:
    pytest.skip("這檔只審有 short_latin_garbage (提案 sv-foreign-shortlatin) 的分支", allow_module_level=True)

import test_review_sv_foreign_overflow_p236 as Q  # noqa: E402
from test_review_sv_early_p228 import m  # noqa: E402,F401  (module fixture)

L3 = Q.L3
NEU, UNK = T.NEU, T.UNK
SEED_STR, N_STR = 2381, 3000
SEED_FLOW, N_FLOW = 2382, 12

# ---- 這次加的切片種類 (SenseVoice 語言標記, SenseVoice 原始文字, Whisper 文字, emotion) ----
SHORT_SV = {"ja": ("<|ja|>", "バイクはスバゲルムさん。"), "ko": ("<|ko|>", "본, 그 소라 해."), "en": ("<|ko|>", "괜찮아요.")}
SHORT_W = {"ja": "Baikla, Sabagerumusana.", "ko": "Silakan hantarkan.", "en": "Okay, thanks."}   # 2 個詞、≥ 8 個拉丁字母
NOISE_SV = {"ja": ("<|ja|>", "あ。"), "ko": ("<|ko|>", "음."), "en": ("<|ko|>", "본.")}            # sv_is_noise (EMO_UNKNOWN、≤ 3 字)
THANKS = "Thank you."                                                                             # Whisper 對底噪／短片常見的幻覺 (8 個字母)
# 真的日／韓文 (英＝英文被標 ko) 而 Whisper 寫成 1～2 個字的英文 (翻譯)：日／韓換掉是換錯，英換成英文是對的
RT = {"ja": ("<|ja|>", "了解です。", "Understood."), "ko": ("<|ko|>", "감사합니다.", "Thank you."), "en": ("<|ko|>", "땡큐.", "Thank you.")}
ROMAJI = ("<|ja|>", "プロジェクトは。", "Purojekuto wa.")                                          # 真日文，Whisper 寫羅馬字
NEW = {}
for _L in L3:
    NEW[f"x_s_{_L}"] = SHORT_SV[_L] + (SHORT_W[_L], NEU)
    NEW[f"x_n_{_L}"] = NOISE_SV[_L] + (THANKS, UNK)
    NEW[f"x_rt_{_L}"] = RT[_L] + (NEU,)
NEW["x_romaji"] = ROMAJI + (NEU,)
NEW["x_ok_en"] = ("<|en|>", T.EN, T.EN, NEU)


def _kinds(monkeypatch):
    for k, v in NEW.items():
        monkeypatch.setitem(T.KINDS, k, v)


def _run(m, monkeypatch, kinds, off=False, **kw):
    """一場會議 (P236 harness，真的切片迴圈＋錄完收尾＋補換)。off＝short_latin_garbage 永遠 False (＝132a577)。"""
    _kinds(monkeypatch)
    with pytest.MonkeyPatch.context() as mp:
        if off:
            mp.setattr(m.g, "short_latin_garbage", lambda *a, **k: False)
        run = Q._run(m, monkeypatch, kinds, **kw)
    run.votes = list(run.guard._memory._items)
    return run


def _both(m, monkeypatch, kinds, **kw):
    return _run(m, monkeypatch, kinds, **kw), _run(m, monkeypatch, kinds, off=True, **kw)


def _segmap(run):
    """切片索引 → 即時稿 (錄完補換後) 的那段文字。"""
    return {run.rec_idx[j]: s for j, s in enumerate(run.segs)}


def _saved_w(run):
    sv = run.saved[0] if run.saved else []
    return [(s.get("wtext"), s.get("use")) for s in sv]


def _diff(new, off):
    a, b = _segmap(new), _segmap(off)
    return sorted(i for i in set(a) | set(b) if a.get(i) != b.get(i))


# =====================================================================================================================
# 規則本身 (請看 1、3 的單片表)
# =====================================================================================================================

UNIT = [
    # (id, sv_lang, sv_text, wtext, short_latin_garbage, replace_ok)
    ("ja_ms_short", "<|ja|>", "バイクはスバゲルムさん。", "Baikla, Sabagerumusana.", True, True),
    ("ko_ms_short", "<|ko|>", "본, 그 소라 해.", "Silakan hantarkan.", True, True),
    ("en_ko_short", "<|ko|>", "괜찮아요.", "Okay, thanks.", True, True),
    ("ja_real_ja", "<|ja|>", "了解です。", "了解です", False, False),
    ("ko_real_ko", "<|ko|>", "감사합니다.", "감사합니다", False, False),
    ("ja_real_tr1", "<|ja|>", "了解です。", "Understood.", True, True),          # 真日文、Whisper 翻成 1 個英文字 → 換 (外語會議成立時)
    ("ko_real_tr2", "<|ko|>", "감사합니다.", "Thank you.", True, True),          # 真韓文、2 個字 → 換
    ("ja_romaji", "<|ja|>", "プロジェクトは。", "Purojekuto wa.", True, True),    # 真日文、羅馬字 → 換
    ("ja_tr3", "<|ja|>", "了解です。", "Yes, I understand.", False, True),      # 3 個詞：whisper_verdict 本來就判外語
    ("ko_thanks7", "<|ko|>", "감사합니다.", "Thanks.", False, False),           # 6 個字母
    ("ko_gracias", "<|ko|>", "감사합니다.", "Gracias.", False, False),          # 7 個字母
    ("ko_thankyou_bang", "<|ko|>", "감사합니다.", "Thank you!", True, True),    # 8 個字母
    ("ko_terima", "<|ko|>", "감사합니다.", "Terima kasih.", True, True),
    ("ja_merci", "<|ja|>", "ありがとう。", "Merci beaucoup.", True, True),
    ("ja_halluc3", "<|ja|>", "あ。", "Thank you for watching.", False, True),   # 3 個詞的片尾幻覺：原本就判外語 (提案前就會換)
    ("en_tag_en", "<|en|>", "Thank you.", "Terima kasih.", False, False),      # 標 en：不是這條規則
    ("yue_tag", "<|yue|>", "多謝晒。", "Terima kasih.", False, False),
    ("ja_no_kana", "<|ja|>", "ja riika.", "Baikla, Sabagerumusana.", False, False),  # 沒有假名／諺文：不算 (2 個詞 whisper_verdict 也是 None)
    ("ko_one_hangul", "<|ko|>", "ja리riika.", "Silakan hantarkan.", True, True),      # PC 的 v39 例子：只有 1 個諺文
    ("ja_empty_w", "<|ja|>", "あ。", "", False, False),
    ("zh_tag_kana", "<|zh|>", "バイクはスバゲルムさん。", "Baikla, Sabagerumusana.", False, False),   # 標 zh／yue／en 但字裡有假名：不是這條規則
    ("yue_tag_kana", "<|yue|>", "본, 그 소라 해.", "Silakan hantarkan.", False, False),
    ("en_tag_kana", "<|en|>", "괜찮아요.", "Okay, thanks.", False, False),
]


@pytest.mark.parametrize("sv_lang,sv_text,wtext,want_s,want_r", [u[1:] for u in UNIT], ids=[u[0] for u in UNIT])
def test_rule_unit_table(m, sv_lang, sv_text, wtext, want_s, want_r):
    g = m.g
    assert g.short_latin_garbage(sv_lang, sv_text, wtext) is want_s
    assert g.replace_ok(sv_lang, sv_text, wtext) is want_r


def test_rule_no_kana_two_words_is_none(m):
    """沒有假名／諺文的日標記片：2 個詞 whisper_verdict 是 None → replace_ok False (上表 ja_no_kana)。"""
    g = m.g
    assert g.whisper_verdict("<|ja|>", "ja riika.", "Baikla, Sabagerumusana.") is None


# =====================================================================================================================
# 請看 1：真的日／韓文會議會不會被換
# =====================================================================================================================

@pytest.mark.parametrize("lang", L3)
def test_p1_foreign_meeting_short_slice_replaced_everywhere(m, monkeypatch, lang):
    """外語會議 (日＝馬來文標 ja、韓＝標 ko、英＝英文會議標 ko) 成立後：短拉丁字的片即時稿換成 Whisper、存檔 use=whisper、高精度稿也選；
    off (132a577) 留亂碼。票、Whisper 次數兩邊一樣。"""
    kinds = Q._foreign_kinds(lang, n_head=2) + [f"x_s_{lang}", "o_ms"]
    new, off = _both(m, monkeypatch, kinds)
    k = len(kinds) - 2
    assert _segmap(new)[k] == SHORT_W[lang] and Q._is_junk(_segmap(off)[k])
    assert _diff(new, off) == [k]
    assert _saved_w(new)[k] == (SHORT_W[lang], "whisper") and _saved_w(off)[k] == (SHORT_W[lang], None)
    assert k in new.refine and k not in off.refine
    assert new.votes == off.votes and new.fakes.whisper_calls == off.fakes.whisper_calls


@pytest.mark.parametrize("lang", L3)
def test_p1_supported_meeting_output_unchanged(m, monkeypatch, lang):
    """真的日／韓／英文會議 (外語模式不成立)：開頭記下的片有 Whisper 寫 1～2 個英文字的 (x_rt)，觸發片判支援 → 補比對前 2 片：
    即時稿、高精度稿、Whisper 次數、票都和 off 一樣；只有存檔的 wtext 多了那 2 片 (請看 5)。"""
    real = f"o_real_{lang}"
    kinds = [f"x_rt_{lang}"] * 2 + [real] * 4 + ["x_ok_en"] + [real] * 5
    new, off = _both(m, monkeypatch, kinds)
    assert not new.fm_end and not new.guard._foreign_on_times
    assert new.segs == off.segs and new.refine == off.refine == []
    assert new.fakes.whisper_calls == off.fakes.whisper_calls and new.votes == off.votes
    diff_w = [i for i, (a, b) in enumerate(zip(_saved_w(new), _saved_w(off))) if a != b]
    if lang == "en":   # PC 12-23 修 P238 低1：SenseVoice 原文去標點後 ≤ 3 個字 (「땡큐.」) 不換
        assert diff_w == [] and _saved_w(new)[0] == (None, None)
        return
    assert diff_w == [0, 1] and _saved_w(new)[0] == (RT[lang][2], None) and _saved_w(off)[0] == (None, None)


@pytest.mark.parametrize("lang", L3)
def test_p1_misestablished_extra_replacements(m, monkeypatch, lang):
    """外語模式誤成立 (日／韓文會議開頭 6 片 Whisper 寫成英文翻譯、觸發片是口音英文：P230 中1 的情境)：之後真的日／韓文
    (Whisper 寫原文 → 判支援) 一片片把外語模式降下來。這段期間 Whisper 只寫 1～2 個英文字的片 (x_rt)，0e841b2 換成英文 (off 不換)。
    英文會議同樣的情境 (標 ko 的英文) 換成英文是對的。"""
    head = [f"o_tr_{lang}"] * 6 if lang != "en" else [f"o_h{i}_en" for i in range(6)]
    real = f"o_real_{lang}"
    tail = [real, f"x_rt_{lang}"] * 5
    kinds = head + ["o_trig_en"] + tail
    new, off = _both(m, monkeypatch, kinds)
    d = _diff(new, off)
    assert new.votes == off.votes and new.fakes.whisper_calls == off.fakes.whisper_calls
    if lang == "en":   # PC 12-23 修 P238 低1：SenseVoice 原文去標點後 ≤ 3 個字 (「땡큐.」) 不換
        assert d == []
        return
    assert d == [8, 10, 12]                                   # 第 4 張支援票之後外語模式降下來 (4／8 < 六成)，第 14、16 片不換
    assert all(_segmap(new)[i] == RT[lang][2] for i in d)
    assert not new.fm_end and not off.fm_end


@pytest.mark.parametrize("lang", ["ja", "ko"])
def test_p1_romaji_or_translation_in_foreign_meeting(m, monkeypatch, lang):
    """外語會議 (馬來文) 裡夾一句真的日／韓文、Whisper 寫成羅馬字／1～2 個字的英文：0e841b2 換掉 (off 留日／韓文)。
    3 個詞以上的翻譯提案前就會換 (whisper_verdict 判外語)，這條把範圍擴大到 1～2 個字。"""
    k_real = "x_romaji" if lang == "ja" else "x_rt_ko"
    kinds = Q._foreign_kinds(lang, n_head=2) + [k_real, "o_ms"]
    new, off = _both(m, monkeypatch, kinds)
    k = len(kinds) - 2
    assert _diff(new, off) == [k] and not Q._is_junk(_segmap(new)[k]) and Q._is_junk(_segmap(off)[k])


# =====================================================================================================================
# 請看 2：英文會議
# =====================================================================================================================

@pytest.mark.parametrize("lang", L3)
def test_p2_supported_meeting_with_short_mislabel_unchanged(m, monkeypatch, lang):
    """英文會議 (日／韓文會議同樣看) 偶爾一片被標 ko／ja 寫諺文、Whisper 寫 1～2 個英文字：外語模式不成立 → 即時稿、高精度稿和 off 一樣。"""
    real = f"o_real_{lang}"
    kinds = [real] * 8 + [f"x_s_{lang}"] + [real] * 3 + [f"x_s_{lang}"] + [real] * 3
    if lang == "en":
        kinds = ["x_ok_en"] * 8 + ["x_s_en"] + ["x_ok_en"] * 3 + ["x_s_en"] + ["x_ok_en"] * 3
    new, off = _both(m, monkeypatch, kinds)
    assert not new.guard._foreign_on_times
    assert new.segs == off.segs and new.refine == off.refine and new.fakes.whisper_calls == off.fakes.whisper_calls


@pytest.mark.parametrize("lang", L3)
def test_p2_supported_meeting_with_malay_stretch(m, monkeypatch, lang):
    """英／日／韓文會議夾一段馬來文 (4 片標 en 的外語)：外語模式在那段成立，之後的真話把它降下來。成立期間：
    標 ko 的英文短片 (英) 換成 Whisper 的英文 (對的)；日／韓文會議裡 Whisper 寫 1～2 個英文字的真日／韓文 (x_rt) 換成英文 (換錯)。"""
    real = "x_ok_en" if lang == "en" else f"o_real_{lang}"
    n_ms = 4 if lang != "en" else 12   # 英文會議 ok 票滿時每 4 片才比對一次，外語段要夠長
    kinds = [real] * 8 + ["o_ms"] * n_ms + [f"x_rt_{lang}", real, f"x_rt_{lang}", real, real, real, f"x_rt_{lang}", real]
    new, off = _both(m, monkeypatch, kinds)
    d = _diff(new, off)
    assert new.votes == off.votes and new.fakes.whisper_calls == off.fakes.whisper_calls
    if lang == "en":   # PC 12-23 修 P238 低1：SenseVoice 原文去標點後 ≤ 3 個字 (「땡큐.」) 不換
        assert d == []
        return
    assert d == [8 + n_ms, 10 + n_ms]
    assert all(_segmap(new)[i] == RT[lang][2] for i in d)


# =====================================================================================================================
# 請看 3：門檻、字元範圍
# =====================================================================================================================

@pytest.mark.parametrize("lang", L3)
# P238 低1：PC 12-23 修 (short_latin_garbage 要 SenseVoice 原文去標點後 ≥ 4 個字)，strict xfail 拿掉
def test_p3_noise_slice_not_replaced_by_short_latin(m, monkeypatch, lang):
    kinds = Q._foreign_kinds(lang, n_head=2) + [f"x_n_{lang}", "o_ms"]
    new = _run(m, monkeypatch, kinds)
    assert THANKS not in new.segs


@pytest.mark.parametrize("lang", L3)
def test_p3_noise_slice_paths_agree(m, monkeypatch, lang):
    """同一種底噪片 (SenseVoice「あ。」EMO_UNKNOWN、Whisper「Thank you.」)。0e841b2 三條路不一致 (decide 回 whisper 插進即時稿、
    開頭記下的留 wtext 被高精度稿選，只有錄完插回不插)；PC 12-23 修 P238 低1 後三條路都不插＝off (132a577)。"""
    kinds = Q._foreign_kinds(lang, n_head=2) + [f"x_n_{lang}", "o_ms"]
    new, off = _both(m, monkeypatch, kinds)
    k = len(kinds) - 2
    assert k not in _segmap(new) and k not in _segmap(off) and THANKS not in new.segs
    assert _saved_w(new)[k] == _saved_w(off)[k] and k not in new.refine and k not in off.refine
    kinds2 = [f"x_n_{lang}"] + Q._foreign_kinds(lang, n_head=1)
    new2, off2 = _both(m, monkeypatch, kinds2)
    assert new2.fm_end and 0 not in _segmap(new2) and THANKS not in new2.segs          # 錄完插回：不插
    assert _saved_w(new2)[0] == (None, None) == _saved_w(off2)[0]                       # 開頭記下的底噪片不留 wtext
    assert 0 not in new2.refine and 0 not in off2.refine                                # 高精度稿：不選


HALLU_TABLE = [
    # Whisper 對短片／底噪常見的輸出 → (拉丁字母數, 0e841b2 會不會因這條規則換、提案前會不會換)
    ("Thank you.", 8, True, False), ("Thank you!", 8, True, False), ("Thanks.", 6, False, False), ("Okay.", 4, False, False),
    ("Bye-bye.", 6, False, False), ("Gracias.", 7, False, False), ("Terima kasih.", 11, True, False),
    ("Merci beaucoup.", 13, True, False), ("Thank you so much.", 14, False, True), ("Thanks for watching!", 17, False, True),
    ("Sous-titrage ST' 501", 13, False, True), ("you", 3, False, False),
]


@pytest.mark.parametrize("w,n_latin,by_rule,before", HALLU_TABLE, ids=[h[0] for h in HALLU_TABLE])
def test_p3_common_hallucinations(m, w, n_latin, by_rule, before):
    """門檻 8 個字母：「Thank you.」剛好 8 個 → 換；3 個詞以上的幻覺提案前就會換 (whisper_verdict 判外語)。
    PC 12-23：SenseVoice 原文 ≤ 3 個字 (「あ。」) 現在一律不換 (P238 低1)，門檻改用 4 個字以上的亂碼「バイクは。」量。"""
    g = m.g
    assert len(g._LATIN_RE.findall(w)) == n_latin
    assert g.short_latin_garbage("<|ja|>", "バイクは。", w) is by_rule
    assert g.short_latin_garbage("<|ja|>", "あ。", w) is False
    assert (g.whisper_verdict("<|ja|>", "バイクは。", w) == "foreign") is before


CHARS = [
    # (id, sv_text, 有沒有算進假名／諺文)
    ("hiragana", "ありがとう", True), ("katakana", "バイク", True), ("hangul_syllable", "감사", True),
    ("halfwidth_katakana", "\uff8a\uff9e\uff72\uff78", True),      # 半形片假名 (U+FF8A U+FF9E U+FF72 U+FF78，讀音 baiku)；PC 12-23 P238 R6 起算
    ("compat_jamo", "\u314b\u314b", True),                        # 諺文相容字母 U+314B 兩個 (韓文網路的笑聲)；同上
    ("hangul_jamo", "\u1100\u1161", True),                        # 諺文字母 (Jamo) U+1100＋U+1161；同上
    ("kata_ext", "\u31f0\u31f1", True),                           # 片假名音標擴充 (U+31F0 U+31F1)；同上
    ("kata_middle_dot_only", "A・B", True),                   # 只有片假名中點「・」(U+30FB)：也算假名
    ("prolonged_only", "ー", True),                           # 只有長音「ー」(U+30FC)：也算
    ("kanji_only", "日本語", False),
]


@pytest.mark.parametrize("sv_text,counted", [c[1:] for c in CHARS], ids=[c[0] for c in CHARS])
def test_p3_kana_hangul_coverage(m, sv_text, counted):
    """_KANA_HANGUL_RE：PC 12-23 (P238 R6) 起半形片假名、諺文相容字母／Jamo、片假名音標擴充也算；片假名中點、長音照舊算。
    換不換另外要 SenseVoice 原文去標點後 ≥ 4 個字 (P238 低1)。"""
    g = m.g
    assert bool(g._KANA_HANGUL_RE.search(sv_text)) is counted
    long_enough = len(re.sub(r"[\W_]+", "", sv_text)) >= g.SHORT_LATIN_MIN_SV_CHARS
    assert g.short_latin_garbage("<|ja|>", sv_text, "Baikla, Sabagerumusana.") is (counted and long_enough)


def test_p3_latin_letter_metrics(m):
    """_LATIN_RE 和 _LETTER_RE 的口徑：數字、標點兩邊都不算；帶重音的字母算拉丁；全形拉丁字母算字母但不算拉丁
    (whisper_verdict 當成「其他文字」判外語，提案前就這樣)；乘號 U+00D7、除號 U+00F7 在 _LATIN_RE 的 À-ɏ 範圍裡、但不是字母。"""
    g = m.g
    assert g.short_latin_garbage("<|ja|>", "バイクは。", "12345678 90.") is False
    assert g.short_latin_garbage("<|ja|>", "バイクは。", "Été déjà.") is False      # 「Été déjà.」7 個字母
    assert g.short_latin_garbage("<|ja|>", "バイクは。", "Été déjàs.") is True      # 8 個
    fw = "\uff34\uff48\uff41\uff4e\uff4b \uff59\uff4f\uff55"   # 全形拉丁字母 Thank you (U+FF34 起)
    assert g.whisper_verdict("<|ja|>", "バイクは。", fw) == "foreign" and g.short_latin_garbage("<|ja|>", "バイクは。", fw) is False
    times = "\u00d7" * 8                                                                     # 乘號 U+00D7 八個 (不是字母)
    assert g._LETTER_RE.findall(times) == [] and len(g._LATIN_RE.findall(times)) == 8
    assert g.short_latin_garbage("<|ja|>", "バイクは。", times) is False   # PC 12-23 P238 R7：只數真的字母 (原本 0 個字母也算 8 個拉丁字母)


def _rand_text(rnd):
    parts = ["ab", "Thank", "you", "Été", "\u00d7", "\u00f7", "12", "ア", "가", "日本", ".", ",", " ", "'", "\u314b", "\uff8a", "\uff34", "\u0e2a", "\u042f"]   # 乘號、除號、相容字母、半形片假名、全形 T、泰、西里爾
    return "".join(rnd.choice(parts) for _ in range(rnd.randint(0, 9)))


def test_p3_ratio_clause_never_decides(m):
    """short_latin_garbage 原本最後的「n_latin ≥ 0.8 倍字母數」從來不起作用 (whisper_verdict 是 None 時字母 ≥ 4 就已經過了同一個 0.8)。
    PC 12-23 (P238 R7) 拿掉比例、拉丁字母只數真的字母：等於「whisper_verdict 是 None 且真的拉丁字母 ≥ 8」。SEED_STR 組隨機字串 (含乘號、全形、泰、西里爾) 驗。"""
    g = m.g
    rnd = random.Random(SEED_STR)
    seen = collections.Counter()
    for _ in range(N_STR):
        w = _rand_text(rnd) + rnd.choice(["", " Baikla", " Sabagerumusana"])
        lang = rnd.choice(["<|ja|>", "<|ko|>"])
        n_latin = sum(1 for ch in g._LETTER_RE.findall(w) if g._LATIN_RE.match(ch))
        without = g.whisper_verdict(lang, "バイクは。", w) is None and n_latin >= g.SHORT_LATIN_MIN_LETTERS
        assert g.short_latin_garbage(lang, "バイクは。", w) is without
        seen[without] += 1
    assert seen[True] > 50 and seen[False] > 50


# =====================================================================================================================
# 請看 4：只換字、不投票的一致性 (即時稿／錄完補換／高精度稿)
# =====================================================================================================================

@pytest.mark.parametrize("lang", L3)
def test_p4_live_yes_refine_no_short_stretch(m, monkeypatch, lang):
    """規則設計 (PC 刻意的窗規則，提案前判外語的片就這樣)：外語段只有 3 片、後面接 4 片真話 → 即時稿外語模式成立，
    短拉丁字的片換了；高精度稿看前後有判斷的片 (不含自己) 3 外語＋3 支援＝50% → 不選 (判外語的第 1 片窗是 3／5＝60% 選了，第 2、3 片不選)。"""
    real = "x_ok_en" if lang == "en" else f"o_real_{lang}"
    kinds = ["o_ms"] * 3 + [f"x_s_{lang}"] + [real] * 4
    new, off = _both(m, monkeypatch, kinds)
    assert _diff(new, off) == [3] and _segmap(new)[3] == SHORT_W[lang]
    assert new.refine == off.refine == [0]
    assert _saved_w(new)[3] == (SHORT_W[lang], "whisper")      # 存檔寫 use=whisper，高精度稿卻用 SenseVoice 的字


@pytest.mark.parametrize("lang", L3)
def test_p4_refine_yes_live_no_same_as_foreign_early_slice(m, monkeypatch, lang):
    """規則設計 (提案前判外語的開頭片就這樣)：開頭記下的短拉丁字片 (第 1 片)，觸發在 300 s 以後 → 錄音中補換只看遺忘窗內 (min_s)、
    錄完時外語模式已經沒了 (之後 330 s 中文) → 即時稿沒換；高精度稿看前後有判斷的片 (不看時間) → 選。
    同一個位置換成判外語的片 (o_h0) 結果一樣。"""
    times = [0.0] + [8.0 * k for k in range(1, 42)]
    mid = ["zh"] * 40 + ["o_trig_ms"]
    t_trig = times[-1]
    kinds = [f"x_s_{lang}"] + mid + ["o_ms", "o_ms"] + ["zh"] * 42
    times = times + [t_trig + 8.0, t_trig + 16.0] + [t_trig + 24.0 + 8.0 * k for k in range(42)]
    new, off = _both(m, monkeypatch, kinds, times=times)
    assert not new.fm_end and new.guard._foreign_on_times
    assert Q._is_junk(_segmap(new)[0]) and _diff(new, off) == []
    assert 0 in new.refine and 0 not in off.refine
    kinds_f = [f"o_h0_{lang}"] + kinds[1:]
    f = _run(m, monkeypatch, kinds_f, times=times)
    assert Q._is_junk(_segmap(f)[0]) and 0 in f.refine


@pytest.mark.parametrize("lang", L3)
def test_p4_retro_twice_same_text_no_shift(m, monkeypatch, lang):
    """錄音中補換 (外語模式成立那刻) 和錄完補換都換同一片 (retro 不設 use)：同一段文字換兩次、不錯位；錄完補換的段數把它算兩次。"""
    head = [f"x_s_{lang}", f"o_h1_{lang}"]
    kinds = head + ["o_trig_en" if lang == "en" else "o_trig_ms"] + ["o_ms"] * 3
    new, off = _both(m, monkeypatch, kinds)
    assert _segmap(new)[0] == SHORT_W[lang] and Q._is_junk(_segmap(off)[0])
    assert new.rec_idx == off.rec_idx and len(new.segs) == len(off.segs)
    assert new.loc.get("n_gap", 0) == 0


def _rand_meeting(rnd, lang, foreign):
    """隨機會議 (假設的機率，Mac 沒有真實資料)。foreign＝馬來文會議 (日＝標 ja、韓＝標 ko、英＝英文會議標 ko)；
    不然是真的日／韓／英文會議。回傳切片種類序列 (40 片)。"""
    real = "x_ok_en" if lang == "en" else f"o_real_{lang}"
    if foreign:
        table = [(f"o_h{rnd.randrange(16)}_{lang}", 0.30), ("o_ms", 0.35), (f"x_s_{lang}", 0.08), (f"x_n_{lang}", 0.07),
                 ("o_trig_ms" if lang != "en" else "o_trig_en", 0.10), ("zh", 0.05), (real, 0.05)]
    else:
        table = [(real, 0.78), (f"x_rt_{lang}", 0.05), (f"o_tr_{lang}", 0.04), (f"x_n_{lang}", 0.04),
                 ("x_ok_en", 0.05), ("o_trig_en", 0.02), ("zh", 0.02)]
    names, w = zip(*table)
    return [rnd.choices(names, w)[0] for _ in range(40)]


def flow_stats(m, monkeypatch, lang, foreign, n, seed):
    """新舊各跑 n 場：回傳統計，並逐場驗不變量 (票、Whisper 次數、成立時間一樣；即時稿只差在短拉丁字的片)。"""
    rnd = random.Random(seed + L3.index(lang) * 1000 + (500 if foreign else 0))
    st = collections.Counter()
    g = m.g
    for _ in range(n):
        kinds = _rand_meeting(rnd, lang, foreign)
        new, off = _both(m, monkeypatch, kinds)
        assert new.votes == off.votes and new.fakes.whisper_calls == off.fakes.whisper_calls
        assert new.guard._foreign_on_times == off.guard._foreign_on_times
        d = _diff(new, off)
        for i in d:
            lg, tx, w, _e = T.KINDS[kinds[i]]
            assert g.short_latin_garbage(lg, tx, w)
        assert set(off.refine) <= set(new.refine)
        for i in set(new.refine) - set(off.refine):
            lg, tx, w, _e = T.KINDS[kinds[i]]
            assert g.short_latin_garbage(lg, tx, w)
        st["meetings"] += 1
        st["fm_ever"] += bool(new.guard._foreign_on_times)
        st["live_extra"] += len(d)
        st["live_extra_meetings"] += bool(d)
        st["noise_inserted"] += sum(1 for i in d if kinds[i].startswith("x_n_"))
        st["wrong_real"] += sum(1 for i in d if kinds[i].startswith("x_rt_") and lang != "en")
        st["refine_extra"] += len(set(new.refine) - set(off.refine))
        st["refine_noise"] += sum(1 for i in set(new.refine) - set(off.refine) if kinds[i].startswith("x_n_"))
    return st


@pytest.mark.parametrize("lang", L3)
@pytest.mark.parametrize("foreign", [False, True], ids=["supported", "foreign"])
def test_p4_random_meetings_invariants(m, monkeypatch, lang, foreign):
    """隨機會議 (SEED_FLOW，每語每類 N_FLOW 場)：票、Whisper 次數、外語會議成立時間新舊完全一樣；即時稿和高精度稿只差在
    short_latin_garbage 成立的片 (高精度稿只會多選、不會少選)。"""
    st = flow_stats(m, monkeypatch, lang, foreign, N_FLOW, SEED_FLOW)
    assert st["meetings"] == N_FLOW


# =====================================================================================================================
# 請看 5：_backfill_deferred_probes 留 wtext
# =====================================================================================================================

@pytest.mark.parametrize("lang", L3)
def test_p5_kept_wtext_used_by_refine_after_late_foreign(m, monkeypatch, lang):
    """日／韓文會議 (英＝英文會議)：開頭記下的第 1 片是真話、Whisper 寫成 1～2 個英文字 (x_rt) → 補比對判 None、留 wtext (不投票)；
    很久以後 (中間只有不比對的真話) 結尾一段德文讓外語模式成立：錄完補換 (不看時間) 和高精度稿 (窗只數有判斷的片) 都把第 1 片換成英文。
    off 不留 wtext → 不換。P237 R8 (⑦ 前 2 片判外語留 wtext) 的同一類，範圍擴大到 1～2 個字。"""
    real = f"o_real_{lang}"
    kinds = [f"x_rt_{lang}", real, real, "x_ok_en"] + [real] * 40 + ["o_de"] * 8
    if lang == "en":
        kinds = [f"x_rt_{lang}"] + ["zh"] * 43 + ["o_de"] * 8      # 英文會議 ok 票會把窗佔掉，這裡用德文片當觸發
    new, off = _both(m, monkeypatch, kinds)
    assert new.fm_end and off.fm_end
    if lang == "en":   # PC 12-23 修 P238 低1：SenseVoice 原文去標點後 ≤ 3 個字 (「땡큐.」) 不換
        assert _segmap(new)[0] == _segmap(off)[0] == RT[lang][1] and _diff(new, off) == []
        return
    assert _segmap(new)[0] == RT[lang][2] and _segmap(off)[0] == RT[lang][1]
    assert 0 in new.refine and 0 not in off.refine
    assert _diff(new, off) == [0]


@pytest.mark.parametrize("lang", L3)
def test_p5_kept_wtext_no_effect_without_foreign_mode(m, monkeypatch, lang):
    """外語模式沒成立：留下的 wtext 只出現在存檔 (live_asr.json 的 wtext)；即時稿、插回、高精度稿、_foreignish 都不用它。"""
    real = f"o_real_{lang}"
    kinds = [f"x_rt_{lang}", f"x_n_{lang}", real, real, "x_ok_en"] + [real] * 6
    new, off = _both(m, monkeypatch, kinds)
    assert not new.guard._foreign_on_times
    assert new.segs == off.segs and new.refine == off.refine and new.loc.get("n_gap", 0) == 0
    # PC 12-23 修 P238 低1：SenseVoice 原文去標點後 ≤ 3 個字 (「땡큐.」) 不換；底噪片 (x_n「あ。」) 也不留
    assert _saved_w(new)[0] == ((RT[lang][2] if lang != "en" else None), None) and _saved_w(new)[1] == (None, None)
    assert _saved_w(off)[0] == (None, None) and _saved_w(off)[1] == (None, None)
    g = m.g
    assert not g._foreignish(new.slices[0]) and not g._foreignish(new.slices[1])


@pytest.mark.parametrize("lang", ["ja", "ko"])
def test_p5_p228_low1_dilution_unchanged(m, monkeypatch, lang):
    """P228 低1 想保護的：日／韓文會議開頭記下的片判支援不投票 (不稀釋後面一段外語)。短拉丁字的片也不投票、不進別片的窗 →
    後面外語段的高精度稿選片和 off 一樣 (只多了它自己，若窗夠)。"""
    real = f"o_real_{lang}"
    kinds = [real, f"x_rt_{lang}", real, real, real, real, "x_ok_en"] + ["o_de"] * 6 + [real] * 4
    new, off = _both(m, monkeypatch, kinds)
    assert new.votes == off.votes
    assert set(off.refine) == set(new.refine) - {1}


# =====================================================================================================================
# 0024 順看：P237 R6 在 harness 層 (取消 token set → 剩下的片不叫 Whisper)
# =====================================================================================================================

class _CancelAfterFirstEnd(T._Fakes):
    def __init__(self, kinds, run_box):
        super().__init__(kinds)
        self.run_box = run_box

    def whisper(self, audio, language=None, **kw):
        out = super().whisper(audio, language, **kw)
        run = self.run_box.get("run")
        if run is not None and len(self.whisper_calls) > run.n_live:
            run.ns["self"]._thread_cancellation_token.set()     # cancel_current_job (meeting_minutes 1343 行) 在補比對第 1 片之後
        return out


@pytest.mark.parametrize("lang", L3)
def test_r6_cancel_midway_stops_backfill(m, monkeypatch, lang):
    kinds = Q._foreign_kinds(lang, n_head=10)
    box = {}
    fakes = _CancelAfterFirstEnd(kinds, box)
    _kinds(monkeypatch)
    run = Q._run(m, monkeypatch, kinds, fakes=fakes, end=False)
    box["run"] = run
    Q._end(m, run)
    assert run.fakes.whisper_calls[run.n_live:] == [6] and run.guard._overflow == []


# =====================================================================================================================
# 突變 S3a／S3b 存活後補的：refine 的 short 窗＝前後各 REFINE_WINDOW 個有判斷的片、不含自己
# =====================================================================================================================

def _rs(kind_lang, kind):
    """refine_whisper_choices 的一片：kind＝F (判外語)、ok (判支援)、S (短拉丁字)。"""
    if kind == "F":
        return {"sv_lang": "<|en|>", "sv_text": T.EN_JUNK, "wtext": "Encik Wang akan hantar laporan minggu depan."}
    if kind == "ok":
        return {"sv_lang": "<|en|>", "sv_text": T.EN, "wtext": T.EN}
    return {"sv_lang": SHORT_SV[kind_lang][0], "sv_text": SHORT_SV[kind_lang][1], "wtext": SHORT_W[kind_lang]}


@pytest.mark.parametrize("lang", L3)
def test_m_refine_short_window_excludes_self(m, lang):
    """前 F F ok、後 F ok：不含自己 3／5＝60% → 選；自己也算一格 (3／6) 就不選。"""
    sl = [_rs(lang, k) for k in ("F", "F", "ok", "S", "F", "ok")]
    assert 3 in m.g.refine_whisper_choices(sl)


@pytest.mark.parametrize("lang", L3)
def test_m_refine_short_window_four_after(m, lang):
    """短片在最前面，後面 ok ok F F F：窗只到後面第 4 個 (2／4 外語) → 不選；多看 1 個 (3／5) 就會選。
    對照：後面 ok F F F ok → 前 4 個就 3／4 → 選。"""
    sl = [_rs(lang, k) for k in ("S", "ok", "ok", "F", "F", "F")]
    assert 0 not in m.g.refine_whisper_choices(sl)
    sl2 = [_rs(lang, k) for k in ("S", "ok", "F", "F", "F", "ok")]
    assert 0 in m.g.refine_whisper_choices(sl2)


@pytest.mark.parametrize("lang", L3)
def test_m_refine_short_needs_three_foreign(m, lang):
    """突變 S12 (門檻 3→2)：前面只有 2 片判外語 (2／2＝100%) → 不選 (判外語的兩片自己也不到 3 片)。"""
    sl = [_rs(lang, k) for k in ("F", "F", "S")]
    assert m.g.refine_whisper_choices(sl) == []


@pytest.mark.parametrize("lang", L3)
def test_m_decide_short_needs_foreign_mode(m, lang):
    """突變 S15：外語模式沒成立時 decide 對短拉丁字的片回 None (真的切片流程裡外語模式沒成立時日／韓片不會當場比對，
    只有直接呼叫 decide 看得到)。"""
    guard = m.g.ForeignLangGuard(clock=lambda: 0.0)
    assert guard.decide(SHORT_SV[lang][0], SHORT_SV[lang][1], SHORT_W[lang]) is None and not guard.foreign_mode()


@pytest.mark.parametrize("lang", L3)
def test_m_overflow_short_slice_backfilled_and_replaced(m, monkeypatch, lang):
    """突變 S11 (backfill_overflow 改回 whisper_verdict)：記片名額外的片 (第 7、8 片) 是短拉丁字 → 錄完補比對寫 wtext、錄完補換換掉、
    高精度稿也選；off 留亂碼 (錄完多 2 次 Whisper 兩邊一樣)。"""
    kinds = [f"o_h{i}_{lang}" for i in range(6)] + [f"x_s_{lang}"] * 2 + [("o_trig_en" if lang == "en" else "o_trig_ms")] + ["o_ms"] * 3
    new, off = _both(m, monkeypatch, kinds)
    assert new.kept == off.kept == [6, 7]
    assert new.fakes.whisper_calls == off.fakes.whisper_calls and new.fakes.whisper_calls[new.n_live:] == [6, 7]
    assert _diff(new, off) == [6, 7] and _segmap(new)[6] == SHORT_W[lang]
    assert {6, 7} <= set(new.refine) and not ({6, 7} & set(off.refine))
