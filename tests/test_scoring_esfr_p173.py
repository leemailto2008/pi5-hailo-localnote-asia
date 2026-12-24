"""P173（2026-12-12 localnote@mac）：西文、法文 wer_num 的數字寫法統一 (scoring.es_wer_norm／fr_wer_norm)。
現況：code_dispatcher/num_words.py 的 es_num_norm／fr_num_norm (P109、P153) 本來就接在 lang_num_norm；P173 在 tools/e2e 補它漏掉的寫法：
- 法文：septante／huitante／octante／nonante (比、瑞)、序數詞 (premier、deuxième、vingt-deuxième、trente et unième)、「six %」(字後面接 %)。
- 西文：窄不換行空白、不換行空白的千分位 (800 000)。
只統一寫法，不判對錯；兩邊做同一套。產品程式 (num_words.py) 不動，所以 es_num_norm／fr_num_norm 的結果照舊 (這個檔也驗)。
環境變數：PI5_* 清掉。
"""
import os

import pytest

import scoring
import stage_cer

fr = scoring.fr_wer_norm
es = scoring.es_wer_norm


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for k in list(os.environ):
        if k.startswith("PI5_"):
            monkeypatch.delenv(k)
    monkeypatch.setattr(scoring, "ESFR_WER_NORM", True)


# ---------------------------------------------------------------- 法文
FR_VALUES = [
    ("vingt-deux", "22"), ("vingt et un", "21"), ("soixante et onze", "71"), ("soixante-dix", "70"),
    ("quatre-vingt", "80"), ("quatre-vingts", "80"), ("quatre-vingt-dix", "90"), ("quatre-vingt-onze", "91"),
    ("cent", "100"), ("deux cents", "200"), ("deux cent vingt", "220"), ("deux-cent-vingt", "220"), ("mille", "1000"),
    ("deux mille vingt", "2020"), ("mille deux cent trente-quatre", "1234"),
    # 比利時、瑞士
    ("septante", "70"), ("septante-cinq", "75"), ("septante et un", "71"), ("huitante", "80"), ("huitante et un", "81"),
    ("octante", "80"), ("nonante", "90"), ("nonante-neuf", "99"), ("deux cent nonante", "290"), ("deux cents septante-deux", "272"),
    # 序數詞
    ("premier", "1"), ("première", "1"), ("premiers", "1"), ("premières", "1"), ("deuxième", "2"), ("troisième", "3"),
    ("quatrième", "4"), ("cinquième", "5"), ("neuvième", "9"), ("dixième", "10"), ("unième", "1"), ("vingtième", "20"),
    ("vingt-deuxième", "22"), ("trente et unième", "31"), ("quatre-vingtième", "80"), ("centième", "100"),
    ("1er", "1"), ("1re", "1"), ("2e", "2"), ("2ème", "2"), ("3ème", "3"), ("22e", "22"),
    # 百分比
    ("6 %", "6 pourcent"), ("6%", "6 pourcent"), ("six pour cent", "6 pourcent"), ("six %", "6 pourcent"), ("quinze %", "15 pourcent"),
    # 千分位、小數
    ("800 000", "800000"), ("800 000", "800000"), ("800 000", "800000"), ("800.000", "800000"),
    ("3,5", "3,5"), ("3,500", "3,500"), ("0,5 million", "500000"), ("3,5 millions", "3500000"), ("2 millions", "2000000"),
]


@pytest.mark.parametrize("src,want", FR_VALUES, ids=[s for s, _ in FR_VALUES])
def test_fr_values(src, want):
    assert fr(src) == want


FR_SAME = [
    ("premier ministre", "premier ministre"), ("le Premier Ministre", "le premier ministre"),
    ("la seconde", "la seconde"), ("second", "second"), ("seconde", "seconde"), ("un tiers", "1 tiers"),
    ("l'un des", "l'un des"), ("bonjour", "bonjour"), ("ça va très bien", "ça va très bien"),
    ("le septième ciel", "le 7 ciel"), ("la dixième fois", "la 10 fois"),
]


@pytest.mark.parametrize("src,want", FR_SAME, ids=[s for s, _ in FR_SAME])
def test_fr_ordinal_words_and_ordinary_words(src, want):
    assert fr(src) == want


FR_EQUIV = [
    ("vingt-deux personnes", "22 personnes"), ("septante-cinq", "75"), ("nonante", "quatre-vingt-dix"), ("huitante", "quatre-vingts"),
    ("le premier sujet", "le 1er sujet"), ("la deuxième fois", "la 2e fois"), ("la troisième fois", "la 3ème fois"),
    ("six pour cent", "6 %"), ("six %", "6%"), ("quatre-vingt-dix-neuf", "99"), ("trois cent mille", "300 000"),
    ("la vingt-deuxième", "la 22e"), ("trente et unième", "31e"),
]


@pytest.mark.parametrize("a,b", FR_EQUIV, ids=[a for a, _ in FR_EQUIV])
def test_fr_same_number_same_words(a, b):
    assert fr(a) == fr(b)


FR_DIFF = [("vingt-deux", "vingt-trois"), ("septante", "soixante"), ("nonante", "huitante"), ("premier", "deuxième"),
           ("6 %", "7 %"), ("800 000", "800 100"), ("la dixième", "la onzième")]


@pytest.mark.parametrize("a,b", FR_DIFF, ids=[a + "|" + b for a, b in FR_DIFF])
def test_fr_different_number_still_different(a, b):
    assert fr(a) != fr(b)


def test_fr_articles_follow_product_both_sides():
    """un／une 兩邊都換 1 (和 fr_num_norm 一樣；兩邊同一套不影響比對)。"""
    assert fr("un homme") == fr("1 homme") == "1 homme"


def test_fr_keep_articles_mode():
    """keep_articles=True：冠詞 un／une、序數詞原樣 (派工單的字面規格；要這樣量時用)；「vingt et un」仍是 21。"""
    assert fr("un homme", keep_articles=True) == "un homme"
    assert fr("une femme", keep_articles=True) == "une femme"
    assert fr("vingt et un", keep_articles=True) == "21"
    assert fr("deux cents", keep_articles=True) == "200"


# ---------------------------------------------------------------- 西文
ES_VALUES = [
    ("veintidós", "22"), ("treinta y dos", "32"), ("cien", "100"), ("ciento cinco", "105"), ("doscientos", "200"), ("quinientos", "500"),
    ("setecientos", "700"), ("novecientos", "900"), ("mil", "1000"), ("dos mil veinte", "2020"), ("ciento veinte mil", "120000"),
    ("primero", "1"), ("primera", "1"), ("tercer", "3"), ("1.º", "1"), ("1º", "1"), ("1.ª", "1"), ("2.ª", "2"),
    ("seis por ciento", "6 porciento"), ("6 %", "6 porciento"), ("6%", "6 porciento"),
    ("800.000", "800000"), ("800 000", "800000"), ("800 000", "800000"), ("800 000", "800000"),
    ("3,5", "3,5"), ("3,5 millones", "3500000"), ("2 mil", "2000"),
]


@pytest.mark.parametrize("src,want", ES_VALUES, ids=[s for s, _ in ES_VALUES])
def test_es_values(src, want):
    assert es(src) == want


def test_es_plain_space_thousands_not_merged():
    """一般空白不當千分位 (「dos 100」「15 100」可能是兩個數；P153 的決定，這裡不改)。"""
    assert es("800 000") == "800 000"


ES_SAME = [("buenos días", "buenos días"), ("mil gracias", "1000 gracias"), ("1,5", "1,5"), ("el año 2020", "el año 2020")]


@pytest.mark.parametrize("src,want", ES_SAME, ids=[s for s, _ in ES_SAME])
def test_es_other_text(src, want):
    assert es(src) == want


ES_EQUIV = [("veintidós personas", "22 personas"), ("seis por ciento", "6%"), ("el primero", "el 1º"), ("800.000", "800 000"),
            ("treinta y dos", "32"), ("doscientas", "200")]


@pytest.mark.parametrize("a,b", ES_EQUIV, ids=[a for a, _ in ES_EQUIV])
def test_es_same_number_same_words(a, b):
    assert es(a) == es(b)


def test_es_articles_follow_product_both_sides():
    assert es("uno de ellos") == es("1 de ellos") == "1 de ellos"
    assert es("un segundo") == es("1 segundo")


def test_es_keep_articles_mode():
    assert es("uno de ellos", keep_articles=True) == "uno de ellos"
    assert es("un hombre", keep_articles=True) == "un hombre"
    assert es("un segundo", keep_articles=True) == "un segundo"
    assert es("treinta y un años", keep_articles=True) == "31 años"
    assert es("cuarto de hora", keep_articles=True) == "cuarto de hora"


# ---------------------------------------------------------------- 冪等、不動產品函式
ALL_TEXT = [s for s, _ in FR_VALUES] + [s for s, _ in FR_SAME] + [a for a, _ in FR_EQUIV] + [b for _, b in FR_EQUIV]
ALL_ES = [s for s, _ in ES_VALUES] + [s for s, _ in ES_SAME] + [a for a, _ in ES_EQUIV] + [b for _, b in ES_EQUIV]


@pytest.mark.parametrize("src", ALL_TEXT, ids=range(len(ALL_TEXT)))
def test_fr_idempotent(src):
    assert fr(fr(src)) == fr(src)


@pytest.mark.parametrize("src", ALL_ES, ids=range(len(ALL_ES)))
def test_es_idempotent(src):
    assert es(es(src)) == es(src)


@pytest.mark.parametrize("src", ["vingt-deux", "six %", "premier", "septante", "un homme", "1er", "deux cents"], ids=range(7))
def test_product_fr_num_norm_unchanged(src):
    """產品的 fr_num_norm 不被這題改到：「six %」還是 6 %、premier／septante 還是原字。"""
    want = {"vingt-deux": "22", "six %": "6 %", "premier": "premier", "septante": "septante", "un homme": "1 homme", "1er": "1",
            "deux cents": "200"}[src]
    assert scoring.fr_num_norm(src) == want


# ---------------------------------------------------------------- lang_num_norm 接線
def test_lang_num_norm_es_fr_new():
    assert scoring.lang_num_norm("fr") is scoring.fr_wer_norm
    assert scoring.lang_num_norm("es") is scoring.es_wer_norm
    assert scoring.lang_num_norm("FR") is scoring.fr_wer_norm


def test_lang_num_norm_switch_off_is_old():
    scoring.ESFR_WER_NORM = False
    assert scoring.lang_num_norm("fr") is scoring.fr_num_norm
    assert scoring.lang_num_norm("es") is scoring.es_num_norm


def test_lang_num_norm_others_unchanged():
    for lang, f in (("en", scoring.en_num_norm), ("ms", scoring.ms_num_norm), ("ar", scoring.ar_wer_norm), ("ko", scoring.ko_num_norm),
                    ("ja", scoring.ja_num_norm), ("yue", scoring.yue_num_norm), ("zh", scoring.en_num_norm), (None, scoring.en_num_norm),
                    ("de", scoring.de_num_norm), ("pt", scoring.pt_num_norm), ("it", scoring.it_num_norm), ("nl", scoring.en_num_norm)):
        assert scoring.lang_num_norm(lang) is f


@pytest.mark.parametrize("text", ["Twenty-two people, 15th of March, 92 percent", "三十個人 百分之十", "ありがとう 二十二人"], ids=range(3))
def test_other_langs_text_unchanged(text):
    for lang in ("en", "zh", "ja", "ko", "yue", "ar", "ms"):
        assert scoring.lang_num_norm(lang)(text) == scoring._LANG_NUM_NORM.get(lang, scoring.en_num_norm)(text)


# ---------------------------------------------------------------- wer_num：只變低或不變
def wn(ref, hyp, lang, on):
    pytest.importorskip("rapidfuzz")
    scoring.ESFR_WER_NORM = on
    return stage_cer.wer_num(ref, hyp, True, lang=lang)


WER_CASES = [
    ("fr", "le premier sujet est la formation", "le 1er sujet est la formation"),
    ("fr", "il y a septante-cinq personnes", "il y a 75 personnes"),
    ("fr", "une remise de six %", "une remise de 6 pour cent"),
    ("fr", "la vingt-deuxième place", "la 22e place"),
    ("fr", "le deuxième sujet", "le 2ème sujet"),
    ("es", "somos ochocientos mil", "somos 800 000"),
    ("es", "un descuento del 6 por ciento", "un descuento del 6%"),
    ("fr", "il y a vingt-deux personnes", "il y a vingt-trois personnes"),      # 數字錯：兩邊都算錯
    ("fr", "même texte exactement", "même texte exactement"),
    ("es", "el primer tema es la formación", "el primer tema es la formacion"),
]


@pytest.mark.parametrize("lang,ref,hyp", WER_CASES, ids=range(len(WER_CASES)))
def test_wer_num_never_higher(lang, ref, hyp):
    old, new = wn(ref, hyp, lang, False), wn(ref, hyp, lang, True)
    assert new <= old


def test_wer_num_improves_where_expected():
    assert wn("le premier sujet est la formation", "le 1er sujet est la formation", "fr", False) > 0
    assert wn("le premier sujet est la formation", "le 1er sujet est la formation", "fr", True) == 0
    assert wn("il y a septante-cinq personnes", "il y a 75 personnes", "fr", True) == 0
    assert wn("une remise de six %", "une remise de 6 pour cent", "fr", True) == 0
    assert wn("somos ochocientos mil", "somos 800 000", "es", True) == 0


def test_wer_num_wrong_number_still_counts():
    assert wn("il y a vingt-deux personnes", "il y a vingt-trois personnes", "fr", True) > 0
    assert wn("somos ochocientos mil", "somos 800 100", "es", True) > 0


def test_wer_num_default_lang_none_unchanged():
    pytest.importorskip("rapidfuzz")
    """lang 沒給：stage_cer 還是一律 en_num_norm (這題不動)。"""
    assert stage_cer.words("vingt-deux six %", True) == stage_cer.words("vingt-deux six %", True, lang=None)
    assert stage_cer.words("septante", True) == ["septante"]
