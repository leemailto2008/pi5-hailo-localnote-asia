# -*- coding: utf-8 -*-
"""sv_lang_guard.insert_foreign_gaps (12-21 提案，Mac P228 請看 2)：SenseVoice 當底噪丟掉的片，錄完是外語會議時插回 Whisper 的字。
日文／韓文／英文／西文輸入都測。"""
import os
import sys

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


def test_foreign_meeting_inserts_at_recorded_positions():
    """西文／馬來文會議：第 0 段前、第 2 段後各丟了一片 (SenseVoice 只寫「.」)，Whisper 有字 → 照位置插回，recs 一起插。"""
    segs, recs = ["A", "B", "C"], [{"id": "a"}, {"id": "b"}, {"id": "c"}]
    gaps = [(0, _rec(MS)), (2, _rec(ES, lang="<|ja|>"))]
    assert g.insert_foreign_gaps(_guard(True), segs, recs, gaps, _strip) == 2
    assert segs == [MS, "A", "B", ES, "C"]
    assert [r.get("id") or r["wtext"][:4] for r in recs] == [MS[:4], "a", "b", ES[:4], "c"]
    assert gaps[0][1]["use"] == "whisper" and gaps[1][1]["use"] == "whisper"


def test_gap_at_end_and_same_position_keep_order():
    segs, recs = ["A"], [{}]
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
    segs, recs = ["Good morning everyone."], [{}]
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
