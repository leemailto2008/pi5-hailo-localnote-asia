"""P167（2026-12-11 localnote@mac）：CER 不分英文大小寫 (scoring.norm)，和英文 WER 一致。
只動「NFKC 之後是一個拉丁字母」的字元，一個字元進、一個字元出；其他文字、①²㈱、半形片假名完全不變。
scoring.LATIN_LOWER＝False 是舊算法 (rescore_case.py 比較用)。環境變數：PI5_* 清掉。
"""
import glob
import json
import os
import sys

import pytest

import scoring

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for k in list(os.environ):
        if k.startswith("PI5_"):
            monkeypatch.delenv(k)


def old(f, *a):
    scoring.LATIN_LOWER = False
    try:
        return f(*a)
    finally:
        scoring.LATIN_LOWER = True


@pytest.mark.parametrize("a,b", [("Mary", "mary"), ("LED", "led"), ("Ｍａｒｙ", "mary"), ("ＬＥＤ燈", "led燈"), ("École", "école"), ("ÑANDÚ", "ñandú"),
                                 ("K", "k"), ("𝐀", "a"), ("MÜLLER", "müller"), ("ẞ", "ß")], ids=lambda s: None)
def test_case_is_not_an_error(a, b):
    assert scoring.norm(a) == scoring.norm(b)
    assert scoring.cer(a, b) == 0 and old(scoring.norm, a) != old(scoring.norm, b)


@pytest.mark.parametrize("lang", [None, "zh", "ja", "ko", "yue"])
def test_cer_and_cer_num(lang):
    pytest.importorskip("cn2an")
    ref, hyp = "請將名單交畀Mary，裝LED燈。", "請將名單交畀mary，裝led燈。"
    assert scoring.cer(ref, hyp, lang) == 0 and scoring.cer_num(ref, hyp, lang) == 0
    assert old(scoring.cer, ref, hyp) > 0


@pytest.mark.parametrize("a,b", [("é", "e"), ("ñ", "n"), ("ß", "ss"), ("Mary", "Marie"), ("LED", "LCD")])
def test_still_an_error(a, b):
    """帶重音的字母只統一大小寫，不去重音。"""
    assert scoring.norm(a) != scoring.norm(b)


@pytest.mark.parametrize("t", ["台灣", "一二三", "ひらがな", "カタカナ", "ｶﾀｶﾅ", "ﾊﾟ", "한국어", "العربية", "①", "²", "㈱", "Ⅳ", "ⅷ", "ﬁ", "１２３", "㎏", "Привет", "ΑΒΓ", "ไทย", "Ⓐ", "İ", "ŉ", "ǅ"])
def test_other_characters_unchanged(t):
    assert scoring.norm(t) == old(scoring.norm, t)


def test_one_char_in_one_char_out():
    bad = []
    for cp in range(sys.maxunicode + 1):
        c = chr(cp)
        x = scoring._latin_lower(c)
        if len(x) != 1 or scoring._latin_lower(x) != x:
            bad.append(hex(cp))
    assert bad == []


def test_only_latin_letters_change():
    import unicodedata
    for cp in range(sys.maxunicode + 1):
        c = chr(cp)
        if scoring._latin_lower(c) != c:
            n = unicodedata.normalize("NFKC", c)
            assert len(n) == 1 and unicodedata.name(n).startswith("LATIN "), hex(cp)


def test_dotted_capital_i_kept():
    assert scoring.norm("İ") == "İ"         # 'İ'.lower() 是兩個字元：照原樣


def test_cer_num_numbers_unchanged():
    pytest.importorskip("cn2an")
    for t in ("十月十一日", "百分之十", "12萬", "一千五百台", "3月15號", "兩百台"):
        assert scoring.num_norm(t) == old(scoring.num_norm, t)
    assert scoring.cer_num("ERP十月十日", "erp10月10日") == 0


def fixture_lines():
    for p in sorted(glob.glob(os.path.join(ROOT, "tools", "e2e", "fixtures", "*.json"))):
        with open(p, encoding="utf-8") as f:
            for _, t in json.load(f)["lines"]:
                yield t


def test_lines_without_latin_identical():
    lines = [t for t in fixture_lines() if not any("a" <= c.lower() <= "z" for c in t)]
    assert len(lines) > 1000
    assert [scoring.norm(t) for t in lines] == [old(scoring.norm, t) for t in lines]


def test_never_higher_and_same_denominator():
    """逐字元換成小寫：本來對的照樣對、字數不變，所以 CER 只會變低或不變。"""
    lines = sorted({t for t in fixture_lines() if any("A" <= c <= "Z" for c in t)})[:150]
    for a, b in zip(lines, lines[1:] + lines[:1]):
        for h in (b, a.lower(), a.upper(), a.swapcase()[1:]):
            assert len(scoring.norm(a)) == len(old(scoring.norm, a))
            assert scoring.cer(a, h) <= old(scoring.cer, a, h)
