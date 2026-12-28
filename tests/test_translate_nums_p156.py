"""P156（2026-12-10 localnote@mac）：外語原文翻中文的數字保護 (transcript_translate＋code_dispatcher/num_words)。
- 共用模組：scoring 的 fr／es／ms_num_norm 就是 num_words 的同一個函式 (不會分岔)；required=False (評分) 結果和原本相同。
- required=True (翻譯)：冠詞 un／una／uno／satu、序數詞、neuf、客套話 mil gracias／mille fois merci 不換。
- 日文、韓文的原生數字換算；原文語系判斷 (foreign_source_lang)。
- 英文、中文原文，和翻成英文：檢查完全照舊 (check_source＝prepare_source、_numbers_ok_for＝numbers_ok)。
- hypothesis：數字寫成字的法／西／馬來／日／韓原文，譯對的過、譯錯的擋。
- 外語原文完全沒有數字時才查多編 (原文有數字時照舊不查，P59／P141a 的測試不變)。
環境變數：PI5_* 清掉；PI5_TRANSLATE_INVENTED_NUMBERS 載入時讀進常數 → 設回預設 keep。
"""
import json
import os
import tempfile

import pytest

import num_words as nw
import scoring
import transcript_translate as tt

try:
    from hypothesis import HealthCheck, given, settings, strategies as st
    from hypothesis.configuration import set_hypothesis_home_dir
    HAVE_HYPOTHESIS = True
except ImportError:
    HAVE_HYPOTHESIS = False


@pytest.fixture(autouse=True)
def _defaults(monkeypatch):
    for k in list(os.environ):
        if k.startswith("PI5_"):
            monkeypatch.delenv(k)
    monkeypatch.setattr(tt, "INVENTED_NUMBERS_MODE", "keep")


def ok(src, tr):
    return tt.unit_ok(src, tt.postfix(src, tr, "zh"), "zh")


# ======================= 共用模組 =======================
def test_scoring_uses_the_same_functions():
    assert scoring.fr_num_norm is nw.fr_num_norm and scoring.es_num_norm is nw.es_num_norm
    assert scoring.ms_num_norm is nw.ms_num_norm and scoring._num_runs is nw._num_runs


@pytest.mark.parametrize("f,src,want", [
    (nw.fr_num_norm, "Nous avons un ordinateur neuf et trente-deux personnes.", "nous avons un ordinateur neuf et 32 personnes."),
    (nw.fr_num_norm, "vingt et un jours, un million, et un autre, trente et une", "21 jours, 1000000, et un autre, 31"),
    (nw.fr_num_norm, "Mille fois merci, mille euros", "mille fois merci, 1000 euros"),
    (nw.es_num_norm, "Hay una persona y treinta y un días, un millón, y una cosa", "hay una persona y 31 días, 1000000, y una cosa"),
    (nw.es_num_norm, "El primer tema, la segunda reunión, uno de ellos", "el primer tema, la segunda reunión, uno de ellos"),
    (nw.es_num_norm, "Mil gracias por las mil unidades", "mil gracias por las 1000 unidades"),
    (nw.ms_num_norm, "satu orang dan satu juta, dua puluh dua", "satu orang dan 1000000, 22"),
])
def test_required_keeps_articles_ordinals_idioms(f, src, want):
    assert f(src, required=True) == want


@pytest.mark.parametrize("f,src", [(nw.fr_num_norm, "un ordinateur neuf"), (nw.es_num_norm, "una persona, el primer tema"),
                                   (nw.ms_num_norm, "satu orang"), (nw.es_num_norm, "mil gracias")])
def test_default_still_converts_for_scoring(f, src):
    """評分 (required=False) 照 P109／P153 原本：冠詞、序數也換 (兩邊一樣)。"""
    assert f(src) != f(src, required=True)


# ======================= 日文、韓文 =======================
@pytest.mark.parametrize("src,want", [
    ("三十二人が登録しました。", "32人が登録しました。"), ("予算は1億2千万円です。", "予算は120000000円です。"),
    ("予算は3万円です。", "予算は30000円です。"), ("二〇二六年", "2026年"), ("3万5千円", "35000円"), ("1,000万円", "10000000円"),
    ("一緒に十分です", "一緒に十分です"), ("十分間休憩", "10分間休憩"), ("一人で行きます", "一人で行きます"),
])
def test_ja_required(src, want):
    assert nw.ja_num_norm(src, required=True) == want


@pytest.mark.parametrize("src,want", [
    ("예산은 3만 원입니다.", "예산은 30000 원입니다."), ("예산은 5천만 원입니다.", "예산은 50000000 원입니다."),
    ("1억 2천만 원", "120000000 원"), ("2.5억 원", "250000000 원"), ("삼십이 명이 등록했습니다.", "32 명이 등록했습니다."),
    ("사람이 서른두 명 등록했습니다.", "사람이 32 명 등록했습니다."), ("3월 15일에 출시합니다.", "3月 15日에 출시합니다."),
    ("한 명", "한 명"), ("이 사람은 세 번 왔어요", "이 사람은 3 번 왔어요"), ("오늘 일 했어요", "오늘 일 했어요"),
])
def test_ko_required(src, want):
    assert nw.ko_num_norm(src, required=True) == want


def test_mixed_cjk_int():
    assert [nw.mixed_cjk_int(r) for r in ("三十二", "二〇二六", "1億2千万", "3万5千", "1,000万", "十", "百五", "二三十")] == \
        [32, 2026, 120000000, 35000, 10000000, 10, 105, None]


# ======================= 原文語系 =======================
@pytest.mark.parametrize("src,want", [
    ("Nous avons trente-deux personnes inscrites.", "fr"), ("Il y a beaucoup de places pour le cours.", "fr"),
    ("Hay treinta y dos personas inscritas.", "es"), ("Hay muchas personas inscritas en la lista.", "es"),
    ("Kami ada satu masalah dengan pembekal.", "ms"), ("三十二人が登録しました。", "ja"), ("삼십이 명이 등록했습니다.", "ko"),
    ("We need thirty seats for the training.", None), ("我們需要三十個座位。", None), ("Next topic.", None),
    ("Wir haben eine Million Euro.", "de"), ("Wij hebben een miljoen euro.", None), ("هناك دورة في مهارات العرض", None),
])
def test_foreign_source_lang(src, want):
    assert tt.foreign_source_lang(src) == want


# ======================= 英文、中文原文和翻成英文：照舊 =======================
def _lines(name):
    with open(os.path.join(os.path.dirname(__file__), "..", "tools", "e2e", "fixtures", f"meeting_{name}.json"),
              encoding="utf-8") as f:
        d = json.load(f)
    if "segments" in d:
        return [l["text"] for s in d["segments"] for l in s["lines"]]
    return [l[1] if isinstance(l, list) else l["text"] for l in d["lines"]]


EN_ZH = _lines("en_short") + _lines("en_long") + _lines("3min") + _lines("5min")
FOREIGN = _lines("fr_short") + _lines("es_short") + _lines("ms_short") + _lines("ja_short")


@pytest.mark.parametrize("src", EN_ZH, ids=[f"{i}" for i in range(len(EN_ZH))])
def test_english_and_chinese_sources_unchanged(src):
    for target in ("zh", "en"):
        assert tt._foreign_check(src, target) is None
        assert tt.check_source(src, target) == tt.prepare_source(src, target)


@pytest.mark.parametrize("src", FOREIGN, ids=[f"{i}" for i in range(len(FOREIGN))])
def test_translating_to_english_unchanged(src):
    """翻成英文 (外語原文、英文聽眾) 照舊：不走 P156 的路。"""
    assert tt._foreign_check(src, "en") is None and tt.check_source(src, "en") == tt.prepare_source(src, "en")


# ======================= 外語多編：原文沒有數字才查 =======================
@pytest.mark.parametrize("src,tr,want", [
    ("Hay muchas personas inscritas en la lista.", "名單上有50人報名。", ["50"]),
    ("Hay una persona inscrita en la lista.", "名單上有50人報名。", ["50"]),           # 冠詞 una 不算原文有數字
    ("Hay una persona inscrita en la lista.", "名單上有1人報名。", []),                # 但譯成 1 不算多編
    ("El primer tema es la formación.", "第1個議題是培訓。", []),                      # 序數照樣是原文有的數
    ("La semaine prochaine nous lançons la version le 3 mars.", "下週我們在3月3日發布版本。", []),
    ("今日は三人来ました。", "今天來了5個人。", []),                                   # 原文有數字：照舊不查 (P59)
    ("Il reste six million dans le budget de cette année.", "這裡有 99 個。", []),       # 同上 (P141a)
])
def test_foreign_invented_only_without_source_numbers(src, tr, want):
    assert tt.invented_in_translation(src, tt.postfix(src, tr, "zh"), "zh") == want


# ======================= 風險：可能把原本放行的擋下 (記錄現況) =======================
@pytest.mark.parametrize("src,tr,want", [
    ("Il y a deux ou trois personnes en retard.", "有兩三個人遲到。", True),               # 概數：譯文另外讀成 2 和 3
    ("Mille fois merci pour votre aide.", "非常感謝您的幫助。", True),                   # 客套話
    ("Mil gracias por tu ayuda en el proyecto.", "非常感謝你對專案的幫助。", True),
    ("Uno de los problemas es el presupuesto.", "其中一個問題是預算。", True),
    ("Nous avons un ordinateur neuf.", "我們有一台新電腦。", True),
    ("한 명이 늦었습니다.", "有一個人遲到了。", True),
    ("十分に確認しました。", "已經充分確認了。", True),
    ("La réunion commence à 15h.", "會議下午3點開始。", True),                           # 15h ↔ 下午3點 (改之前就擋，順手修)
    ("Le budget a augmenté de cinquante pour cent.", "預算增加了一半。", False),         # 意譯成「一半」：現在擋下 (原本放行)
])
def test_known_risks(src, tr, want):
    assert ok(src, tr) is want


# ======================= hypothesis =======================
_FR_U = "zéro un deux trois quatre cinq six sept huit neuf dix onze douze treize quatorze quinze seize".split()
_FR_T = {2: "vingt", 3: "trente", 4: "quarante", 5: "cinquante", 6: "soixante"}


def _fr_lt100(n):
    if n < 17:
        return _FR_U[n]
    if n < 20:
        return "dix-" + _FR_U[n - 10]
    if n < 70:
        t, u = divmod(n, 10)
        return _FR_T[t] + ("" if u == 0 else " et un" if u == 1 else "-" + _FR_U[u])
    if n < 80:
        return "soixante" + (" et onze" if n == 71 else "-" + _fr_lt100(n - 60))
    if n == 80:
        return "quatre-vingts"
    return "quatre-vingt-" + _fr_lt100(n - 80)


def _fr_words(n):
    out = []
    k, n = divmod(n, 1000)
    if k:
        out.append("mille" if k == 1 else _fr_words(k) + " mille")
    h, n = divmod(n, 100)
    if h:
        out.append("cent" if h == 1 else _FR_U[h] + " cent" + ("s" if n == 0 else ""))
    if n:
        out.append(_fr_lt100(n))
    return " ".join(out)


_ES_U = "cero uno dos tres cuatro cinco seis siete ocho nueve diez once doce trece catorce quince dieciséis diecisiete dieciocho diecinueve".split()
_ES_20 = "veinte veintiuno veintidós veintitrés veinticuatro veinticinco veintiséis veintisiete veintiocho veintinueve".split()
_ES_T = {3: "treinta", 4: "cuarenta", 5: "cincuenta", 6: "sesenta", 7: "setenta", 8: "ochenta", 9: "noventa"}
_ES_H = {1: "ciento", 2: "doscientos", 3: "trescientos", 4: "cuatrocientos", 5: "quinientos", 6: "seiscientos", 7: "setecientos",
         8: "ochocientos", 9: "novecientos"}


def _es_lt1000(n):
    if n == 100:
        return "cien"
    out = []
    h, n = divmod(n, 100)
    if h:
        out.append(_ES_H[h])
    if n:
        out.append(_ES_U[n] if n < 20 else _ES_20[n - 20] if n < 30 else _ES_T[n // 10] + (f" y {_ES_U[n % 10]}" if n % 10 else ""))
    return " ".join(out)


def _es_words(n):
    k, n = divmod(n, 1000)
    out = []
    if k:
        out.append("mil" if k == 1 else _es_lt1000(k).replace("uno", "ún" if k == 21 else "un") + " mil")
    if n:
        out.append(_es_lt1000(n))
    return " ".join(out)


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
    k, n = divmod(n, 1000)
    out = []
    if k:
        out.append("seribu" if k == 1 else _ms_lt1000(k) + " ribu")
    if n:
        out.append(_ms_lt1000(n))
    return " ".join(out)


_CN = "零一二三四五六七八九"


def _cn(n):
    if n < 10:
        return _CN[n]
    out, zero = "", False
    for unit, div in (("千", 1000), ("百", 100), ("十", 10)):
        d = n // div % 10
        if d:
            out += ("零" if zero else "") + ("" if (unit == "十" and d == 1 and n < 20) else _CN[d]) + unit
            zero = False
        elif out:
            zero = True
    if n % 10:
        out += ("零" if zero else "") + _CN[n % 10]
    return out


_KO = dict(zip("一二三四五六七八九十百千", "일이삼사오육칠팔구십백천"))


def _ko_sino(n):
    return "".join(_KO[c] for c in _cn(n) if c != "零")


_KO_T = {1: "열", 2: "스물", 3: "서른", 4: "마흔", 5: "쉰", 6: "예순", 7: "일흔", 8: "여든", 9: "아흔"}
_KO_O = {1: "한", 2: "두", 3: "세", 4: "네", 5: "다섯", 6: "여섯", 7: "일곱", 8: "여덟", 9: "아홉"}


def _ko_native(n):
    t, o = divmod(n, 10)
    return (_KO_T.get(t, "") + _KO_O.get(o, "")) if n < 100 else str(n)


TEMPLATES = {
    "fr": ("Nous avons {w} personnes inscrites pour la formation.", "我們有{n}人報名參加培訓。", _fr_words, 2, 999999),
    "es": ("Hay {w} personas inscritas en el curso.", "課程有{n}人報名。", _es_words, 2, 999999),
    "ms": ("Kami ada {w} orang dalam senarai ini.", "我們名單上有{n}人。", _ms_words, 2, 999999),
    "ja": ("{w}人が研修に登録しました。", "有{n}人報名參加研修。", _cn, 2, 9999),
    "ko-sino": ("{w} 명이 교육에 등록했습니다.", "有{n}人報名參加培訓。", _ko_sino, 11, 9999),
    "ko-native": ("{w} 명이 교육에 등록했습니다.", "有{n}人報名參加培訓。", _ko_native, 2, 99),
}


def test_generators_spot_check():
    assert _fr_words(32) == "trente-deux" and _fr_words(71) == "soixante et onze" and _fr_words(99) == "quatre-vingt-dix-neuf"
    assert _es_words(31) == "treinta y uno" and _es_words(2300) == "dos mil trescientos"
    assert _ms_words(2345) == "dua ribu tiga ratus empat puluh lima" and _cn(105) == "一百零五"
    assert _ko_sino(32) == "삼십이" and _ko_native(32) == "서른두"


if not HAVE_HYPOTHESIS:
    def test_hypothesis_properties_need_hypothesis():
        pytest.skip("沒裝 hypothesis")
else:
    set_hypothesis_home_dir(os.path.join(tempfile.gettempdir(), "pi5_localnote_hypothesis"))
    SLOW = os.environ.get("PI5_FUZZ_SLOW", "").strip() == "1"
    N = int(os.environ.get("PI5_FUZZ_EXAMPLES", "0") or 0) or (1000 if SLOW else 50)
    CFG = settings(max_examples=N, deadline=None, derandomize=not SLOW, database=None,
                   suppress_health_check=[HealthCheck.too_slow, HealthCheck.filter_too_much, HealthCheck.function_scoped_fixture])

    @st.composite
    def case(draw):
        lang = draw(st.sampled_from(sorted(TEMPLATES)))
        s, t, words, lo, hi = TEMPLATES[lang]
        n = draw(st.integers(lo, hi))
        return lang, s.format(w=words(n)), t, n, lo, hi

    @CFG
    @given(case())
    def test_number_words_right_translation_passes(c):
        lang, src, t, n, _lo, _hi = c
        assert ok(src, t.format(n=n)), (lang, src)

    @CFG
    @given(case(), st.data())
    def test_number_words_wrong_translation_blocked(c, data):
        lang, src, t, n, lo, hi = c
        m = data.draw(st.integers(lo, hi).filter(lambda x: x != n))
        assert not ok(src, t.format(n=m)), (lang, src, m)

    @CFG
    @given(st.sampled_from(EN_ZH), st.text(alphabet="0123456789一二三四五六七八九十百千萬億，。人台月日點 ", max_size=30))
    def test_english_chinese_number_check_unchanged(src, tr):
        """英文／中文原文：P156 的比對和原本的 numbers_ok(prepare_source) 一模一樣。"""
        for target in ("zh", "en"):
            assert tt._numbers_ok_for(src, tr, target) == tt.numbers_ok(tt.prepare_source(src, target), tr)
