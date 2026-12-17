"""12-15：法／西／馬來文即時切片的逗號旁邊是重音字母或非字母時保留半形「, 」(原本換成全形「，」，錄音中的即時稿出現「là，c'est」)。"""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "code_dispatcher"))
import summary_utils as su  # noqa: E402


@pytest.mark.parametrize("text, lang, want", [
    ("je pense qu'il est déjà là, c'est le Nino", "fr", "je pense qu'il est déjà là, c'est le Nino"),
    ("un marché mondial, ça marche", "fr", "un marché mondial, ça marche"),
    ("on absorbe les 10$, on ne peut pas", "fr", "on absorbe les 10$, on ne peut pas"),
    ("Él dijo: sí, ¿vamos? También, ñandú", "es", "Él dijo: sí, ¿vamos? También, ñandú"),
    ("hingga ancaman, ... dan", "ms", "hingga ancaman, ... dan"),
    ("Bonjour, - oui", "fr", "Bonjour, oui"),
])
def test_latin_languages_keep_halfwidth_comma(text, lang, want):
    assert su.clean_live_segment(text, lang) == want


def test_accented_letters_both_sides_any_language():
    """兩邊都是 (含重音的) 拉丁字母時，語系 zh／auto／"" 也用半形 (和原本兩邊 ASCII 的規則一樣)。"""
    for lang in ("zh", "auto", "", "en"):
        assert su.clean_live_segment("déjà là, c'est", lang) == "déjà là, c'est"


@pytest.mark.parametrize("text, lang", [
    ("我們, 今天", "fr"),       # 中文字旁邊照舊全形
    ("台北, à", "fr"),
    ("Okay, \"yes\"", "zh"),     # zh：只有兩邊都是字母數字才半形 (同原本；12-18 P208 B2 起 en 照拉丁語系規則，這句 en 是半形)
    ("Hola, ¿qué", "auto"),
    ("我們, 今天", "zh"),
])
def test_unchanged_cases(text, lang):
    assert "，" in su.clean_live_segment(text, lang)


def test_latin_alnum():
    assert su._latin_alnum("é") and su._latin_alnum("Ñ") and su._latin_alnum("ç") and su._latin_alnum("7")
    assert not su._latin_alnum("×") and not su._latin_alnum("÷") and not su._latin_alnum("¿")
    assert not su._latin_alnum("") and not su._latin_alnum("我") and not su._latin_alnum("$")


def test_idempotent():
    for text, lang in [("là, c'est, ça", "fr"), ("sí, ¿vamos", "es"), ("ancaman, ... dan", "ms")]:
        once = su.clean_live_segment(text, lang)
        assert su.clean_live_segment(once, lang) == once
