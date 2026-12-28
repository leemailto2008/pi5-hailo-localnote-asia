"""12-24 德文複合數字拆開寫 (de_text.de_join_numbers)：Whisper 把 zweiundzwanzig 寫成「Zwei und zwanzig」「2 und 20」。"""
import pytest

from de_text import de_join_numbers
from yue_colloquial import fix_for_language


@pytest.mark.parametrize("src,want", [
    ("2 und 20 Personen haben sich schon angemeldet, also sind noch 8 Plätze frei.",        # v78／v79 檔案直送、v80 藍牙
     "22 Personen haben sich schon angemeldet, also sind noch 8 Plätze frei."),
    ("Zwei und zwanzig Personen haben sich schon angemeldet.", "Zweiundzwanzig Personen haben sich schon angemeldet."),   # v80 藍牙 固定德文
    ("mit 30 Plätzen. 2 und 20 Personen haben", "mit 30 Plätzen. 22 Personen haben"),
    ("Es kamen drei und vierzig Gäste.", "Es kamen dreiundvierzig Gäste."),
    ("bis zum acht und zwanzigsten Februar", "bis zum achtundzwanzigsten Februar"),
    ("Ein und dreißig Tage", "Einunddreißig Tage"),
    ("9 und 90 Teile", "99 Teile"),
])
def test_split_numbers_are_joined(src, want):
    assert de_join_numbers(src) == want and de_join_numbers(want) == want
    for lang in ("de", "auto", ""):
        assert fix_for_language(src, lang) == want


@pytest.mark.parametrize("text", [
    "zwischen zwei und zwanzig Personen", "Zwischen 2 und 20 Personen",                      # 真的是兩個數
    "Die Pakete gibt es mit 5 und 20 Geräten.", "Netzteile mit 5 und 20 Ampere", "5 und 20 Ampere sind möglich.",
    "2 und 20 Prozent", "9 und 20 Uhr", "Seiten 2 und 20 zeigen das.", "Auf den Seiten zwei und zwanzig", "2 und 20 sind gemeint.",
    "12 und 20 Personen", "1,2 und 20 Personen", "2 und 30-40 Personen", "2 und 200 Personen", "zehn und zwanzig Personen", "20 und 2 Personen",
    "zwei und drei Tage", "zwanzig und zwei", "Zweiundzwanzig Personen", "22 Personen", "allein und zwanzig Jahre", "Hund und Katze", "", "und",
])
def test_real_two_numbers_and_others_are_untouched(text):
    assert de_join_numbers(text) == text and fix_for_language(text, "de") == text


@pytest.mark.parametrize("lang", ["en", "fr", "es", "it", "pt", "ms", "ar", "yue"])
def test_other_languages_are_untouched(lang):
    assert fix_for_language("2 und 20 Personen", lang) == "2 und 20 Personen"


@pytest.mark.parametrize("text", ["今天有 22 個人報名。", "待辦事項是許經理負責。", "Two and twenty people", "Dos y veinte personas"])
def test_auto_other_languages_same_as_before(text):
    assert fix_for_language(text, "auto") == text
