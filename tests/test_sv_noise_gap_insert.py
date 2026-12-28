# -*- coding: utf-8 -*-
"""sv_lang_guard.insert_foreign_gaps (12-21 提案，Mac P228 請看 2)：SenseVoice 當底噪丟掉的片，錄完是外語會議時插回 Whisper 的字。
日文／韓文／英文／西文輸入都測。"""
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "code_dispatcher"))

import sv_lang_guard as g  # noqa: E402

ES = "Hay un curso de técnicas de presentación el dos de septiembre."
MS = "Kita ada beberapa topik untuk dibincangkan. Topik pertama ialah latihan."
EN = "We have a few topics to discuss today, first one is training."
JA = "それでは今週の定例会議を始めます。"
KO = "이번 주 정기 회의를 시작하겠습니다."


def _guard(foreign: bool):
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    guard.foreign_mode = lambda: foreign
    return guard


def _rec(wtext, lang="<|ko|>", text=".", use=None):
    r = {"src": "sv", "text": text, "lang": lang, "emotion": "<|EMO_UNKNOWN|>", "wtext": wtext}
    if use:
        r["use"] = use
    return r


def _strip(s):
    return s.strip()


def _fseg(tag):
    """外語段 (錄音中已換成 Whisper 的字)。"""
    return {"id": tag, "use": "whisper"}


def test_foreign_meeting_inserts_at_recorded_positions():
    """西文／馬來文會議：第 0 段前、第 2 段後各丟了一片 (SenseVoice 只寫「.」)，Whisper 有字 → 照位置插回，recs 一起插。"""
    segs, recs = ["A", "B", "C"], [_fseg("a"), _fseg("b"), _fseg("c")]
    gaps = [(0, _rec(MS)), (2, _rec(ES, lang="<|ja|>"))]
    assert g.insert_foreign_gaps(_guard(True), segs, recs, gaps, _strip) == 2
    assert segs == [MS, "A", "B", ES, "C"]
    assert [r.get("id") or r["wtext"][:4] for r in recs] == [MS[:4], "a", "b", ES[:4], "c"]
    assert gaps[0][1]["use"] == "whisper" and gaps[1][1]["use"] == "whisper"


def test_gap_at_end_and_same_position_keep_order():
    segs, recs = ["A"], [_fseg("a")]
    gaps = [(1, _rec(ES)), (1, _rec(MS))]
    assert g.insert_foreign_gaps(_guard(True), segs, recs, gaps, _strip) == 2
    assert segs == ["A", ES, MS] and len(recs) == 3


def test_not_foreign_meeting_inserts_nothing():
    """日文／韓文會議 (錄完不是外語模式)：底噪片就算 Whisper 寫了字也不插 (＝現行)。"""
    for w in (JA, KO, EN, ES):
        segs, recs = ["A"], [{}]
        assert g.insert_foreign_gaps(_guard(False), segs, recs, [(0, _rec(w))], _strip) == 0
        assert segs == ["A"]


def test_support_verdict_not_inserted_ja_ko():
    """外語模式中的日／韓文片：SenseVoice 標 ja／ko、Whisper 也寫日／韓文 → 判支援，不插 (底噪片本來就沒字)。"""
    for lang, w in (("<|ja|>", JA), ("<|ko|>", KO)):
        segs, recs = ["A"], [{}]
        assert g.insert_foreign_gaps(_guard(True), segs, recs, [(0, _rec(w, lang=lang))], _strip) == 0


def test_english_meeting_mislabeled_ko_inserts_english():
    """英文會議開頭被標 ko 成立外語模式時：底噪片的 Whisper 英文插回 (Whisper 的字比 SenseVoice 亂碼好)。"""
    segs, recs = ["Good morning everyone."], [_rec(EN, lang="<|ko|>", text="본, 그 소라 해.")]   # 前一段是被標 ko、Whisper 寫英文的片
    assert g.insert_foreign_gaps(_guard(True), segs, recs, [(1, _rec(EN))], _strip) == 1
    assert segs[-1] == EN


def test_empty_none_used_or_non_sv_skipped():
    segs, recs = ["A"], [{}]
    gaps = [(0, _rec("")), (0, _rec(None)), (0, _rec("   ")), (0, _rec(ES, use="whisper")),
            (0, {"src": "qwen", "wtext": ES, "lang": "<|ko|>", "text": "."})]
    assert g.insert_foreign_gaps(_guard(True), segs, recs, gaps, _strip) == 0
    assert segs == ["A"]


def test_clean_to_empty_or_punct_skipped():
    segs, recs = ["A"], [{}]
    assert g.insert_foreign_gaps(_guard(True), segs, recs, [(0, _rec("Hola amigos todos aquí"))], lambda s: "。") == 0
    assert segs == ["A"]


def test_guard_none_or_disabled(monkeypatch):
    segs, recs = ["A"], [{}]
    assert g.insert_foreign_gaps(None, segs, recs, [(0, _rec(ES))], _strip) == 0
    monkeypatch.setattr(g, "ENABLED", False)
    assert g.insert_foreign_gaps(_guard(True), segs, recs, [(0, _rec(ES))], _strip) == 0


# ---- Mac P232 低1：插回前看前後段 ----

@pytest.mark.parametrize("lang,text", [("<|ja|>", JA), ("<|ko|>", KO), ("<|en|>", EN)], ids=["ja", "ko", "en"])
def test_neighbors_all_normal_sv_not_inserted(lang, text):
    """外語模式成立 (後半外語) 的會議裡，前半日／韓／英文段中的底噪片 (Whisper 翻譯或幻覺)：前後都是 SenseVoice 正常出字 → 不插。"""
    normal = {"src": "sv", "lang": lang, "text": text}
    segs, recs = [text, text], [dict(normal), dict(normal)]
    assert g.insert_foreign_gaps(_guard(True), segs, recs, [(1, _rec("Thank you for watching everyone here today."))], _strip) == 0
    assert g.insert_foreign_gaps(_guard(True), segs, recs, [(0, _rec(ES))], _strip) == 0
    assert segs == [text, text]


@pytest.mark.parametrize("lang,text", [("<|ja|>", JA), ("<|ko|>", KO), ("<|en|>", EN)], ids=["ja", "ko", "en"])
def test_one_foreign_neighbor_inserted(lang, text):
    """前後段有一段是外語段 (被標 ja／ko 的西文亂碼、Whisper 判外語) → 插。"""
    normal = {"src": "sv", "lang": lang, "text": text}
    junk = _rec(ES, lang="<|ko|>", text="본, 그 소라 해.")
    segs, recs = ["X", text], [junk, dict(normal)]
    assert g.insert_foreign_gaps(_guard(True), segs, recs, [(1, _rec(MS))], _strip) == 1
    assert segs == ["X", MS, text]


@pytest.mark.parametrize("lang,text", [("<|ja|>", JA), ("<|ko|>", KO), ("<|en|>", EN)], ids=["ja", "ko", "en"])
def test_consecutive_gaps_chain_after_foreign_segment(lang, text):
    """12-22 PC 自審：外語段後面連著幾片都被當底噪 (同一個位置)，第一片的鄰段是外語段 → 插；
    第二片的鄰段變成剛插的那片 (use=whisper) → 也插 (連續漏掉的外語句子一起補回)。後面是正常 SV 段也一樣。"""
    normal = {"src": "sv", "lang": lang, "text": text}
    segs, recs = ["X", text], [_fseg("x"), dict(normal)]
    gaps = [(1, _rec(ES)), (1, _rec(MS))]
    assert g.insert_foreign_gaps(_guard(True), segs, recs, gaps, _strip) == 2
    assert segs == ["X", ES, MS, text] and len(recs) == 4
    assert recs[1]["use"] == "whisper" and recs[2]["use"] == "whisper" and recs[3] == normal


def test_gap_between_normal_segments_not_rescued_by_later_foreign():
    """位置在兩個正常 SV 段之間的底噪片不插，即使同一場更後面另有外語段 (只看插回位置的前後一段)。"""
    normal = {"src": "sv", "lang": "<|ja|>", "text": JA}
    segs, recs = [JA, JA, "Y"], [dict(normal), dict(normal), _fseg("y")]
    assert g.insert_foreign_gaps(_guard(True), segs, recs, [(1, _rec(ES))], _strip) == 0
    assert segs == [JA, JA, "Y"]


def test_empty_transcript_inserted():
    segs, recs = [], []
    assert g.insert_foreign_gaps(_guard(True), segs, recs, [(0, _rec(ES))], _strip) == 1 and segs == [ES]


def test_insert_runs_before_live_asr_save():
    """Mac P232 低2：插回 (標 use=whisper) 在 save_live_asr 之前，存檔照實記；錄完補換 (retro) 照舊在後面。"""
    import pathlib
    src = (pathlib.Path(ROOT) / "code_dispatcher" / "meeting_minutes.py").read_text(encoding="utf-8")
    i_gap = src.index("n_gap = insert_foreign_gaps(")
    assert i_gap < src.index("refine_transcript.save_live_asr, raw_ogg, live_asr_slices") < src.index("n_retro = retro_foreign_segments(")
    assert src.count("live_gap_recs.append((len(live_segments), live_rec))") == 2   # 兩條掉字路徑都記 (Mac P232 R9)
