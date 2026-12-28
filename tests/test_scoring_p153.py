"""P153（2026-12-10 localnote@mac）：西班牙文、馬來文、阿拉伯文的「數字寫法統一」(scoring.es_num_norm／ms_num_norm／ar_num_norm)，
用意同 en_num_norm、fr_num_norm：只統一數字的寫法，數字本身錯了照算。
- 每個語言一張寫法對照表 (兩種寫法正規化後相同)，和一張「不該動」的表。
- hypothesis：冪等；只換寫法 (數字寫成字 ↔ 阿拉伯數字) 時 WER 是 0；數字本身不同時照算錯。
  數字寫成字用這個檔自己的產生器 (_es_words／_ms_words／_ar_words，照各語言的寫法規則另外寫，不呼叫被測的函式)。
- stage_cer 依語系挑正規化 (預設關：lang_norm=False 時和原本逐字相同)。
- 環境變數：PI5_* 清掉 (scoring／stage_cer 不讀，照規則清)。沒裝 hypothesis 時 hypothesis 那幾項 skip。
"""
import os
import re
import tempfile

import pytest

import scoring

try:      # 對照表不需要 hypothesis；沒裝時只有 hypothesis 那幾項 skip
    from hypothesis import HealthCheck, given, settings, strategies as st
    from hypothesis.configuration import set_hypothesis_home_dir
    HAVE_HYPOTHESIS = True
except ImportError:
    HAVE_HYPOTHESIS = False

if HAVE_HYPOTHESIS:
    set_hypothesis_home_dir(os.path.join(tempfile.gettempdir(), "pi5_localnote_hypothesis"))
    SLOW = os.environ.get("PI5_FUZZ_SLOW", "").strip() == "1"
    N = int(os.environ.get("PI5_FUZZ_EXAMPLES", "0") or 0) or (1000 if SLOW else 50)
    CFG = settings(max_examples=N, deadline=None, derandomize=not SLOW, database=None,
                   suppress_health_check=[HealthCheck.too_slow, HealthCheck.filter_too_much, HealthCheck.function_scoped_fixture])


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for k in list(os.environ):
        if k.startswith("PI5_"):
            monkeypatch.delenv(k)


def W(t):
    """WER 的詞 (同 stage_cer.words(spaced=True) 的取法)。"""
    return re.findall(r"[^\W_]+(?:'[^\W_]+)*", t)


# ======================= 西班牙文 =======================
ES_SAME = [
    ("Hay treinta plazas.", "Hay 30 plazas."),
    ("Se inscribieron veintidós personas.", "Se inscribieron 22 personas."),
    ("Se inscribieron veintidos personas.", "Se inscribieron 22 personas."),           # 沒有重音 (ASR 常漏)
    ("quedan ocho plazas", "quedan 8 plazas"),
    ("treinta y uno de marzo", "31 de marzo"),
    ("cuarenta y cinco minutos", "45 minutos"),
    ("antes del quince de agosto", "antes del 15 de agosto"),
    ("dieciséis unidades", "16 unidades"),
    ("veintiún días", "21 días"),
    ("cien unidades", "100 unidades"),
    ("ciento veinte unidades", "120 unidades"),
    ("doscientas unidades de muestra", "200 unidades de muestra"),
    ("quinientos euros", "500 euros"),
    ("novecientos noventa y nueve", "999"),
    ("mil unidades", "1000 unidades"),
    ("mil unidades", "1.000 unidades"),                                                  # 千分位點
    ("dos mil trescientos", "2300"),
    ("dos mil trescientos", "2.300"),
    ("un millón de euros", "1 millón de euros"),
    ("un millón de euros", "1.000.000 de euros"),
    ("tres millones", "3.000.000"),
    ("dos millones quinientos mil", "2.500.000"),
    ("mil millones", "1.000.000.000"),
    ("el primero de mayo", "el 1º de mayo"),
    ("el primero de mayo", "el 1.º de mayo"),
    ("la segunda reunión", "la 2.ª reunión"),
    ("el tercer trimestre", "el 3er trimestre"),
    ("un seis por ciento", "un 6 %"),
    ("un seis por ciento", "un 6%"),
    ("un 6 por ciento", "un 6%"),
    ("una persona", "1 persona"),                                                        # 冠詞也變 1 (兩邊一樣，不影響比對)
    ("uno", "1"),
]
@pytest.mark.parametrize("a,b", ES_SAME, ids=[a for a, _ in ES_SAME])
def test_es_same_number_same_words(a, b):
    assert W(scoring.es_num_norm(a)) == W(scoring.es_num_norm(b))


@pytest.mark.parametrize("src,want", [
    ("treinta y uno", "31"), ("dos y tres", "2 y 3"), ("dos tres", "2 3"), ("veinte treinta", "20 30"),
    ("3,5 millones", "3500000"), ("2 mil", "2000"), ("ciento uno", "101"), ("mil novecientos noventa y nueve", "1999"),
    ("cero", "0"), ("seis %", "6 porciento"),
])
def test_es_values(src, want):
    assert scoring.es_num_norm(src) == want


@pytest.mark.parametrize("src", ["Hay un curso de técnicas de presentación el 2 de septiembre.", "La versión corregida.",
                                 "Kevin organizará las pruebas."])
def test_es_leaves_other_words(src):
    out = scoring.es_num_norm(src)
    assert [w for w in W(out) if not w.isdigit()] == [w for w in W(src.lower()) if w not in ("un", "una", "uno") and not w.isdigit()]


# ======================= 馬來文 =======================
MS_SAME = [
    ("tiga puluh tempat", "30 tempat"),
    ("dua puluh dua orang", "22 orang"),
    ("lapan tempat", "8 tempat"),
    ("delapan tempat", "8 tempat"),                    # 印尼文寫法 (Whisper 的 ms 用 id 解)
    ("sepuluh pusingan", "10 pusingan"),
    ("sebelas", "11"),
    ("dua belas", "12"),
    ("sembilan belas", "19"),
    ("seratus unit", "100 unit"),
    ("dua ratus unit", "200 unit"),
    ("seratus dua puluh lima", "125"),
    ("seribu", "1000"),
    ("seribu", "1,000"),
    ("seribu", "1.000"),
    ("dua ribu tiga ratus", "2300"),
    ("lima juta", "5000000"),
    ("satu juta", "1,000,000"),
    ("sejuta", "1000000"),
    ("enam peratus", "6%"),
    ("enam peratus", "6 %"),
    ("enam persen", "6 peratus"),
    ("satu", "1"), ("sembilan", "9"), ("empat puluh tujuh", "47"),
]


@pytest.mark.parametrize("a,b", MS_SAME, ids=[a for a, _ in MS_SAME])
def test_ms_same_number_same_words(a, b):
    assert W(scoring.ms_num_norm(a)) == W(scoring.ms_num_norm(b))


@pytest.mark.parametrize("src,want", [
    ("dua tiga", "2 3"), ("dua puluh tiga", "23"), ("seratus satu", "101"), ("sembilan ratus sembilan puluh sembilan", "999"),
    ("sifar", "0"), ("kosong", "0"),
])
def test_ms_values(src, want):
    assert scoring.ms_num_norm(src) == want


@pytest.mark.parametrize("src", ["Ada kursus kemahiran pembentangan pada 2 September.", "Versi yang dibaiki dijangka dilancarkan.",
                                 "Kami telah memasang lampu amaran."])
def test_ms_leaves_other_words(src):
    assert scoring.ms_num_norm(src) == src.lower()


# ======================= 阿拉伯文 =======================
AR_SAME = [
    ("٣٠ مقعدًا", "30 مقعدًا"),                          # 阿拉伯-印度數字
    ("٢٢ شخصًا", "22 شخصًا"),
    ("١٥ أغسطس", "15 أغسطس"),
    ("ثمانية مصابيح", "8 مصابيح"),
    ("عشر جولات", "10 جولات"),
    ("ثلاثة أيام", "3 أيام"),
    ("واحد", "1"),
    ("خمسة وعشرون", "25"),
    ("خمسة و عشرون", "25"),
    ("اثنان وعشرين", "22"),
    ("ثلاثة عشر", "13"),
    ("أحد عشر", "11"),
    ("عشرون", "20"),
    ("مئة وحدة", "100 وحدة"),
    ("مائة وحدة", "100 وحدة"),
    ("مئتا وحدة", "200 وحدة"),
    ("ألف", "1000"),
    ("ألف", "١٠٠٠"),
    ("ثلاثة آلاف", "3000"),
    ("ألف وخمسمئة", "1500"),
    ("مليون", "1000000"),
    ("ستة بالمئة", "6%"),
    ("ستة في المئة", "٦٪"),
]


@pytest.mark.parametrize("a,b", AR_SAME, ids=[a for a, _ in AR_SAME])
def test_ar_same_number_same_words(a, b):
    assert W(scoring.ar_num_norm(a)) == W(scoring.ar_num_norm(b))


@pytest.mark.parametrize("src,want", [("٠١٢٣٤٥٦٧٨٩", "0123456789"), ("۱۲۳", "123"), ("مئة وخمسة وعشرون", "125"),
                                      ("ثلاثة أربعة", "3 4")])
def test_ar_values(src, want):
    assert scoring.ar_num_norm(src) == want


@pytest.mark.parametrize("src", ["هناك دورة في مهارات العرض", "سيتولى كيفن ترتيب الاختبارات", "من المقرر إصدار النسخة المصححة",
                                 "وحدة عينة من مزوّد الطاقة"])
def test_ar_leaves_other_words(src):
    """不是數字的字不換 (只統一 hamza／ى 和數字；「وحدة」不是「واحدة」)。"""
    assert not re.search(r"\d", scoring.ar_num_norm(src))


# ======================= 自己的產生器 (照各語言寫法規則，不呼叫被測函式) =======================
_ES_U = "cero uno dos tres cuatro cinco seis siete ocho nueve diez once doce trece catorce quince dieciséis diecisiete dieciocho diecinueve".split()
_ES_20 = "veinte veintiuno veintidós veintitrés veinticuatro veinticinco veintiséis veintisiete veintiocho veintinueve".split()
_ES_T = {30: "treinta", 40: "cuarenta", 50: "cincuenta", 60: "sesenta", 70: "setenta", 80: "ochenta", 90: "noventa"}
_ES_H = {1: "ciento", 2: "doscientos", 3: "trescientos", 4: "cuatrocientos", 5: "quinientos", 6: "seiscientos", 7: "setecientos",
         8: "ochocientos", 9: "novecientos"}


def _es_lt1000(n, apocope=False):
    if n == 100:
        return "cien"
    out = []
    if n >= 100:
        out.append(_ES_H[n // 100])
        n %= 100
    if n:
        if n < 20:
            out.append(_ES_U[n])
        elif n < 30:
            out.append(_ES_20[n - 20])
        else:
            out.append(_ES_T[n // 10 * 10] + (f" y {_ES_U[n % 10]}" if n % 10 else ""))
    s = " ".join(out)
    if apocope:
        s = re.sub(r"uno$", "ún" if s.endswith("veintiuno") else "un", s) if s.endswith("uno") else s
    return s


def _es_words(n):
    if n == 0:
        return "cero"
    parts = []
    m, n = divmod(n, 10 ** 6)
    if m:
        parts.append("un millón" if m == 1 else _es_lt1000(m, True) + " millones")
    k, n = divmod(n, 1000)
    if k:
        parts.append("mil" if k == 1 else _es_lt1000(k, True) + " mil")
    if n:
        parts.append(_es_lt1000(n))
    return " ".join(parts)


_MS_U = "kosong satu dua tiga empat lima enam tujuh lapan sembilan".split()


def _ms_lt1000(n):
    out = []
    h, n = divmod(n, 100)
    if h:
        out.append("seratus" if h == 1 else f"{_MS_U[h]} ratus")
    if n >= 20:
        out.append(f"{_MS_U[n // 10]} puluh")
        n %= 10
    elif n >= 10:
        out.append({10: "sepuluh", 11: "sebelas"}.get(n) or f"{_MS_U[n - 10]} belas")
        n = 0
    if n:
        out.append(_MS_U[n])
    return " ".join(out)


def _ms_words(n):
    if n == 0:
        return "kosong"
    parts = []
    m, n = divmod(n, 10 ** 6)
    if m:
        parts.append("sejuta" if m == 1 else _ms_lt1000(m) + " juta")
    k, n = divmod(n, 1000)
    if k:
        parts.append("seribu" if k == 1 else _ms_lt1000(k) + " ribu")
    if n:
        parts.append(_ms_lt1000(n))
    return " ".join(parts)


_AR_U = ["", "واحد", "اثنان", "ثلاثة", "أربعة", "خمسة", "ستة", "سبعة", "ثمانية", "تسعة", "عشرة"]
_AR_TEEN = {11: "أحد عشر", 12: "اثنا عشر"}
_AR_T = {2: "عشرون", 3: "ثلاثون", 4: "أربعون", 5: "خمسون", 6: "ستون", 7: "سبعون", 8: "ثمانون", 9: "تسعون"}
_AR_H = {1: "مئة", 2: "مئتان", 3: "ثلاثمئة", 4: "أربعمئة", 5: "خمسمئة", 6: "ستمئة", 7: "سبعمئة", 8: "ثمانمئة", 9: "تسعمئة"}


def _ar_lt1000(n):
    out = []
    h, n = divmod(n, 100)
    if h:
        out.append(_AR_H[h])
    if n:
        if n <= 10:
            out.append(_AR_U[n])
        elif n < 20:
            out.append(_AR_TEEN.get(n) or f"{_AR_U[n - 10]} عشر")
        else:
            out.append((f"{_AR_U[n % 10]} و" if n % 10 else "") + _AR_T[n // 10])
    return " و".join(out)


def _ar_words(n):
    """1–999999。千：ألف／ألفان／3–10 آلاف／11 以上 ألف。"""
    k, n = divmod(n, 1000)
    parts = []
    if k:
        parts.append({1: "ألف", 2: "ألفان"}.get(k) or (f"{_ar_lt1000(k)} آلاف" if k <= 10 else f"{_ar_lt1000(k)} ألف"))
    if n:
        parts.append(_ar_lt1000(n))
    return " و".join(parts)


def test_generators_spot_check():
    assert _es_words(31) == "treinta y uno" and _es_words(2300) == "dos mil trescientos" and _es_words(21000) == "veintiún mil"
    assert _es_words(1_000_000) == "un millón" and _es_words(100) == "cien" and _es_words(101) == "ciento uno"
    assert _ms_words(2345) == "dua ribu tiga ratus empat puluh lima" and _ms_words(11) == "sebelas" and _ms_words(1000) == "seribu"
    assert _ar_words(25) == "خمسة وعشرون" and _ar_words(1500) == "ألف وخمسمئة" and _ar_words(3000) == "ثلاثة آلاف"


LANGS = {
    # 填充字不放「y」：「50 y 1」寫成字就是 cincuenta y uno＝51，本來就分不出來
    "es": (lambda: scoring.es_num_norm, _es_words, 10 ** 9 - 1, ["Hay", "plazas", "el", "de", "marzo", "unidades"]),
    "ms": (lambda: scoring.ms_num_norm, _ms_words, 10 ** 9 - 1, ["Ada", "tempat", "pada", "dan", "unit", "orang"]),
    "ar": (lambda: scoring.ar_num_norm, _ar_words, 999_999, ["هناك", "مقعدا", "يوم", "وحدة", "قبل", "شخصا"]),
}


if not HAVE_HYPOTHESIS:
    def test_hypothesis_properties_need_hypothesis():
        pytest.skip("沒裝 hypothesis：冪等／只換寫法 WER 0／數字不同照算錯 這三項不跑 (對照表照跑)")
else:
    @st.composite
    def sentence(draw, lang):
        """(數字寫成字的句子, 寫成阿拉伯數字的句子, 數字們)：數字之間至少隔一個一般的字。"""
        _f, words, top, fill = LANGS[lang]
        nums = draw(st.lists(st.integers(0 if lang != "ar" else 1, top), min_size=1, max_size=4))
        a, b = [], []
        for n in nums:
            w = draw(st.lists(st.sampled_from(fill), min_size=1, max_size=3))
            a += w + [words(n)]
            b += w + [str(n)]
        tail = draw(st.sampled_from(fill))
        return " ".join(a + [tail]), " ".join(b + [tail]), nums


    @pytest.mark.parametrize("lang", list(LANGS))
    @CFG
    @given(data=st.data())
    def test_only_spelling_differs_wer_zero(lang, data):
        f = LANGS[lang][0]()
        a, b, _nums = data.draw(sentence(lang))
        assert W(f(a)) == W(f(b)), (a, f(a), f(b))


    @pytest.mark.parametrize("lang", list(LANGS))
    @CFG
    @given(data=st.data())
    def test_different_number_still_an_error(lang, data):
        f, words, top, _fill = LANGS[lang]
        f = f()
        a, b, nums = data.draw(sentence(lang))
        k = data.draw(st.integers(0, len(nums) - 1))
        m = data.draw(st.integers(1 if lang == "ar" else 0, top).filter(lambda x: x != nums[k]))
        wrong = b.replace(str(nums[k]), str(m), 1) if b.count(str(nums[k])) == 1 else None
        if wrong is None:
            return
        assert W(f(a)) != W(f(wrong))


    @st.composite
    def noisy(draw, lang):
        _f, words, top, fill = LANGS[lang]
        pieces = draw(st.lists(st.one_of(
            st.sampled_from(fill), st.integers(0, top).map(str), st.integers(1, top).map(words),
            st.sampled_from(["%", ",", ".", "1.000", "2,5", "3º", "1.ª", "٣", "٪", "por ciento", "peratus", "persen", "y", "و"])),
            max_size=12))
        return " ".join(pieces)


    @pytest.mark.parametrize("lang", list(LANGS))
    @CFG
    @given(data=st.data())
    def test_idempotent(lang, data):
        f = LANGS[lang][0]()
        t = data.draw(noisy(lang))
        once = f(t)
        assert f(once) == once, (t, once, f(once))


# ======================= stage_cer：依語系挑正規化 (預設關) =======================
import stage_cer  # noqa: E402


@pytest.mark.parametrize("text", ["Hay treinta plazas y 8 personas.", "Ada tiga puluh tempat.", "هناك ٣٠ مقعدًا", "We have eight seats."])
def test_stage_cer_words_default_unchanged(text):
    """lang 沒給 (預設) 時和原本相同：spaced 一律 en_num_norm。"""
    want = re.findall(r"[^\W_]+(?:'[^\W_]+)*", scoring.en_num_norm(text))
    assert stage_cer.words(text, spaced=True) == want
    assert stage_cer.words(text, spaced=True, lang=None) == want


@pytest.mark.parametrize("lang,ref,hyp", [
    ("es", "Hay treinta plazas.", "Hay 30 plazas."),
    ("ms", "Ada tiga puluh tempat.", "Ada 30 tempat."),
    ("ar", "هناك ثلاثون مقعدا", "هناك ٣٠ مقعدا"),
    ("fr", "Il y a trente places.", "Il y a 30 places."),
    ("en", "We have eight seats.", "We have 8 seats."),
])
def test_stage_cer_lang_norm(lang, ref, hyp):
    pytest.importorskip("rapidfuzz")
    assert stage_cer.wer_num(ref, hyp, spaced=True, lang=lang) == 0
    if lang != "en":
        assert stage_cer.wer_num(ref, hyp, spaced=True) > 0                # 預設 (en_num_norm) 照舊算錯


def test_stage_cer_lang_norm_table():
    # P173 (派工單：es、fr 改走新函式)：es、fr 掛 es_wer_norm／fr_wer_norm (產品 es_num_norm／fr_num_norm 再補寫法)
    assert scoring.lang_num_norm("es") is scoring.es_wer_norm and scoring.lang_num_norm("ms") is scoring.ms_num_norm
    # P154：阿拉伯文改掛 ar_wer_norm (ar_num_norm 再統一書寫變體)
    assert scoring.lang_num_norm("ar") is scoring.ar_wer_norm and scoring.lang_num_norm("fr") is scoring.fr_wer_norm
    assert scoring.lang_num_norm("en") is scoring.en_num_norm
    assert scoring.lang_num_norm("de") is scoring.de_num_norm        # 12-24 加德文
    assert scoring.lang_num_norm("nl") is scoring.en_num_norm and scoring.lang_num_norm(None) is scoring.en_num_norm


def test_stage_cer_compare_default_unchanged():
    """compare(spaced=True) 不給 lang 時照原本 (en_num_norm)；給 lang 用那個語系的。"""
    pytest.importorskip("rapidfuzz")
    ref, before, after = "Hay treinta plazas.", "Hay treinta plazas.", "Hay 30 plazas."
    d = stage_cer.compare(ref, before, after, spaced=True)
    assert d["fixed"] == 0 and d["broken"] > 0
    d2 = stage_cer.compare(ref, before, after, spaced=True, lang="es")
    assert d2["fixed"] == d2["broken"] == 0
