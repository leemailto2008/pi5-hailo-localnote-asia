"""葡、義、德文的數字寫法統一 (num_words_eu) 與翻譯數字保護的語言判斷 (transcript_translate.foreign_source_lang)。
12-24 Andrew 新增義大利文、德文；葡萄牙文是 .229 回報 20261220_110047。原本這三種被判成法／西／馬來文，葡文的「dos」(＝的)
被當成西文的 2，譯文沒有 2 就保留原文。法、西、馬來文的判斷不能變。"""
import json
import os
import subprocess
import sys

import pytest

import minutes_num_audit
import num_words_eu as eu
import punct_audit
import scoring
import stage_cer
import transcript_translate as tt

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIX = os.path.join(ROOT, "tools", "e2e", "fixtures")

PT = [("vinte e dois", "22"), ("cento e vinte e duas pessoas", "122 pessoas"), ("dois mil e quinhentos", "2500"), ("mil e novecentos e oitenta e quatro", "1984"),
      ("dois milhões", "2000000"), ("2,5 milhões", "2500000"), ("dois bilhões", "2000000000"), ("mil milhões", "1000000000"),
      ("seis por cento", "6 porcento"), ("6%", "6 porcento"), ("6 %", "6 porcento"), ("dois e três", "2 e 3"), ("O João e a Maria", "o joão e a maria"),
      ("na quarta-feira", "na quarta-feira"), ("na quinta feira", "na quinta feira"), ("a quarta ronda", "a 4 ronda"), ("dia 1º", "dia 1"), ("1.000 euros", "1000 euros"),
      ("cem unidades", "100 unidades"), ("trinta, quarenta", "30, 40"), ("dezasseis dezesseis", "16 16"), ("um dos primeiros", "1 dos 1")]
IT = [("ventidue", "22"), ("centoventi", "120"), ("duemilacinquecento", "2500"), ("millenovecentottantaquattro", "1984"), ("due milioni trecentomila", "2300000"),
      ("ventotto", "28"), ("ventitré", "23"), ("ventun giorni", "21 giorni"), ("sei per cento", "6 percento"), ("6 percento", "6 percento"), ("6%", "6 percento"),
      ("il terzo piano", "il 3 piano"), ("trenta, quaranta", "30, 40"), ("un milione", "1000000"), ("3,5 miliardi", "3500000000"), ("due tre", "2 3"),
      ("cento unità", "100 unità"), ("duemila trecento", "2300"), ("mille", "1000"), ("non c'è nessuno", "non c'è nessuno")]
DE = [("zweiundzwanzig", "22"), ("einhundertzwanzig", "120"), ("zweitausendfünfhundert", "2500"), ("neunzehnhundertvierundachtzig", "1984"),
      ("zwei Millionen", "2000000"), ("sechs Prozent", "6 prozent"), ("6 %", "6 prozent"), ("am zweiten September", "am 2 september"),
      ("dreißig dreissig", "30 30"), ("tausend", "1000"), ("eintausendzweihundert", "1200"), ("2,5 Millionen", "2500000"),
      ("die Hunde und Katzen", "die hunde und katzen"), ("am einundzwanzigsten Mai", "am 21 mai"), ("hunderttausend", "100000"),
      ("zweitausendsechsundzwanzig", "2026"), ("1.000 Euro", "1000 euro"), ("ein Hund", "1 hund")]


@pytest.mark.parametrize("norm,cases", [(eu.pt_num_norm, PT), (eu.it_num_norm, IT), (eu.de_num_norm, DE)])
def test_number_words(norm, cases):
    for text, want in cases:
        assert norm(text) == want, text
        assert norm(want) == want, want          # 冪等：已經是數字的不再變


@pytest.mark.parametrize("norm,text,want", [
    (eu.pt_num_norm, "Uma pessoa e um cão, o segundo dia, vinte e uma vagas", "uma pessoa e um cão, o segundo dia, 21 vagas"),
    (eu.it_num_norm, "Un cane e una casa, il secondo giorno, ventuno posti", "un cane e una casa, il secondo giorno, 21 posti"),
    (eu.de_num_norm, "Ein Hund und eine Katze, der zweite Tag, einundzwanzig Plätze, eine Million", "ein hund und eine katze, der zweite tag, 21 plätze, 1000000"),
])
def test_required_keeps_articles_and_ordinals(norm, text, want):
    """翻譯用：單獨的冠詞、序數詞不當成數字 (不要求譯文出現)。"""
    assert norm(text, required=True) == want


def test_homographs_are_not_required():
    """義大利文 sei 也是「你是」、德文 Acht geben／außer Acht 是「注意／忽略」：翻譯時不要求譯文出現 6、8；真的數字照舊。"""
    it, de = eu.it_num_norm, eu.de_num_norm
    assert it("Tu sei pronto? Sei sicuro? Non sei solo.", required=True) == "tu sei pronto? sei sicuro? non sei solo."
    assert it("sei per cento, sei %, ventisei, cento sei", required=True) == "6 percento, 6 percento, 26, 106"
    assert it("sono sei persone") == "sono 6 persone"          # 評分兩邊都換，只統一寫法
    assert de("Geben Sie acht, dass nichts passiert. Gib acht! Das darf man nicht außer Acht lassen.", required=True) == \
        "geben sie acht, dass nichts passiert. gib acht! das darf man nicht außer acht lassen."
    assert de("Geben Sie acht Personen Bescheid, in acht Wochen, um acht.", required=True) == "geben sie 8 personen bescheid, in 8 wochen, um 8."


def _lines(lang):
    with open(os.path.join(FIX, f"meeting_{lang}_short.json"), encoding="utf-8") as f:
        return [t for _, t in json.load(f)["lines"]]


@pytest.mark.parametrize("lang,least", [("pt", 24), ("it", 23), ("de", 24)])
def test_new_languages_detected(lang, least):
    got = [tt.foreign_source_lang(t) for t in _lines(lang)]
    assert set(got) <= {lang, None} and got.count(lang) >= least, got


@pytest.mark.parametrize("lang,least", [("fr", 26), ("es", 26), ("ms", 19)])
def test_old_languages_unchanged(lang, least):
    got = [tt.foreign_source_lang(t) for t in _lines(lang)]
    assert set(got) <= {lang, None} and got.count(lang) >= least, got


@pytest.mark.parametrize("text", [
    "Cualquier persona que se proponga conducir en latitudes altas o en pasos de montañas debe prever la posibilidad de que haya nieve, hielo o bajas temperaturas.",
    "Procure no dejar que la tela se caliente demasiado, ya que podría encogerse o, en casos extremos, quemarse.",
])
def test_spanish_with_o_stays_spanish(text):
    """西文的 o (或) 也是葡文的冠詞：不能因此被判成葡文 (FLEURS 真人語句，加葡文時一度判錯)。"""
    assert tt.foreign_source_lang(text) == "es"


def test_portuguese_dos_is_not_two():
    src = "nas reuniões do G oito e dos G vinte isto antes de se tornar embaixador"
    assert tt.foreign_source_lang(src) == "pt"
    out = tt.check_source(src, "zh")
    assert "g 8 e dos g 20" in out and " 2 " not in out


@pytest.mark.parametrize("lang,ref,hyp", [
    ("pt", "Já se inscreveram 22 pessoas, 6 por cento", "já se inscreveram vinte e duas pessoas seis por cento"),
    ("it", "Si sono iscritte 22 persone, 6 per cento", "si sono iscritte ventidue persone 6 percento"),
    ("de", "am 2. September, 6 Prozent, 22 Personen", "am zweiten September sechs Prozent zweiundzwanzig Personen"),
])
def test_wer_ignores_number_style(lang, ref, hyp):
    assert scoring.lang_num_norm(lang) is {"pt": eu.pt_num_norm, "it": eu.it_num_norm, "de": eu.de_num_norm}[lang]
    pytest.importorskip("rapidfuzz")   # stage_cer.wer_num 用；Mac venv 沒裝 (P258 基準)
    assert stage_cer.wer_num(ref, hyp, spaced=True, lang=lang) == 0


@pytest.mark.parametrize("lang", ["pt", "it", "de"])
def test_audit_tools_know_the_languages(lang):
    """中文紀要的「9月2日」：逐字稿寫月份名稱，不算多編；真的多編的 77 照樣列出。"""
    tr = " ".join(_lines(lang))
    zh = "9月2日 30個名額，22人報名，剩8個。8月15日、3月15日"
    assert minutes_num_audit.missing_numbers(zh, tr, lang)[1] == []
    assert minutes_num_audit.missing_numbers(zh + " 77個", tr, lang)[1] == ["77"]
    assert lang in punct_audit.LANGS and lang in punct_audit.NON_ZH


def test_portuguese_marco_milestone_is_not_march():
    assert minutes_num_audit.month_numbers("um marco importante", "pt") == set()
    assert minutes_num_audit.month_numbers("em março", "pt") == {"3"}


def test_scoring_uses_its_own_tree(tmp_path):
    """.228 的 Python 路徑尾端掛著已安裝版 code_dispatcher：命令列評分要用自己這棵樹的 num_words，不是裝的那版 (12-24)。"""
    (tmp_path / "num_words.py").write_text("raise RuntimeError('用到已安裝的舊版')", encoding="utf-8")
    code = ("import sys; sys.path.append(sys.argv[1]); sys.path.insert(0, sys.argv[2]); import scoring, num_words, num_words_eu; "
            "print(num_words.__file__); print(num_words_eu.__file__)")
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    p = subprocess.run([sys.executable, "-c", code, str(tmp_path), os.path.join(ROOT, "tools", "e2e")],
                       capture_output=True, encoding="utf-8", timeout=120, cwd=str(tmp_path / ".."), env=dict(env, PYTHONIOENCODING="utf-8"))
    assert p.returncode == 0, p.stderr
    want = os.path.normcase(os.path.abspath(os.path.join(ROOT, "code_dispatcher")))
    assert [os.path.normcase(os.path.dirname(os.path.abspath(x))) for x in p.stdout.splitlines()] == [want, want]
