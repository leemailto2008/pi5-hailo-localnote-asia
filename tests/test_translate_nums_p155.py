"""P155（2026-12-10 localnote@mac）：外語 (法、西、日、韓) → 中文即時翻譯的數字保護，性質測試。只加測試，不改產品程式。
對象：transcript_translate 的「數值對不上就保留原文」(unit_ok：numbers_ok(prepare_source(原文), 譯文)、_invented_blocks、
_comma_numbers_present；譯文先經 postfix → fix_numerals 把國字數字換成阿拉伯數字)。英文那套 (en_compound_numbers、
_en_number_evidence、prepare_source 的英文數字詞) 是為英→中設計的；外語原文 _judgeable_source 是 False，只剩
「原文的阿拉伯數字 (含萬億、million／millones／juta… 換算) 譯文都要有」這一條。
- hypothesis：原文寫阿拉伯數字時，譯對的 (阿拉伯數字或國字) 都通過；改了數字的擋下。
- 反例標 xfail(strict=True)：譯對的被擋 (小數逗號、韓文 만／천、日文混寫的億千万)、譯錯的放過 (原文的數字寫成字、多編的數字)。
寫法同 P125／P141b：ok(src, tr) = unit_ok(src, postfix(src, tr, "zh"), "zh")。
環境變數：PI5_TRANSLATE_INVENTED_NUMBERS 在模組載入時讀進 INVENTED_NUMBERS_MODE → 清掉 PI5_* 之外，常數設回預設 "keep"。
"""
import os
import tempfile

import pytest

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


_CN = "零一二三四五六七八九"


def cn(n):
    """1–9999 → 國字 (三十二、一百零五、一千五百)。"""
    if n < 10:
        return _CN[n]
    out, zero = "", False
    for unit, div in (("千", 1000), ("百", 100), ("十", 10)):
        d = n // div % 10
        if d:
            if zero:
                out += "零"
            out += ("" if (unit == "十" and d == 1 and n < 20) else _CN[d]) + unit
            zero = False
        elif out:
            zero = True
    if n % 10:
        out += ("零" if zero else "") + _CN[n % 10]
    return out


def test_cn_helper():
    assert [cn(n) for n in (1, 10, 12, 32, 105, 110, 1500, 2026, 9999)] == \
        ["一", "十", "十二", "三十二", "一百零五", "一百一十", "一千五百", "二千零二十六", "九千九百九十九"]


TEMPLATES = {
    "fr": [("Nous avons {n} personnes inscrites pour la formation.", "我們有{n}人報名參加培訓。"),
           ("La réunion dure {n} minutes au total.", "會議總共{n}分鐘。"),
           ("Il reste {n} places pour le cours de sécurité.", "安全課程還剩{n}個名額。")],
    "es": [("Tenemos {n} personas inscritas en el curso.", "課程有{n}人報名。"),
           ("Hay {n} unidades en el almacén de la planta.", "工廠倉庫裡有{n}台。")],
    "ja": [("{n}人が研修に登録しました。", "有{n}人報名參加研修。"),
           ("在庫は{n}台あります。", "庫存有{n}台。")],
    "ko": [("{n}명이 교육에 등록했습니다.", "有{n}人報名參加培訓。"),
           ("재고는 {n}대 있습니다.", "庫存有{n}台。")],
}


# ======================= 原文寫阿拉伯數字：成立的性質 =======================
@pytest.mark.parametrize("lang", list(TEMPLATES))
def test_judgeable_source_is_false_for_these_languages(lang):
    """前提：這四種語言的原文都不走英文那套 (不換數字詞、不查多編)。"""
    for src, _tr in TEMPLATES[lang]:
        assert not tt._judgeable_source(src.format(n=32))


if not HAVE_HYPOTHESIS:
    def test_hypothesis_properties_need_hypothesis():
        pytest.skip("沒裝 hypothesis")
else:
    set_hypothesis_home_dir(os.path.join(tempfile.gettempdir(), "pi5_localnote_hypothesis"))
    SLOW = os.environ.get("PI5_FUZZ_SLOW", "").strip() == "1"
    N = int(os.environ.get("PI5_FUZZ_EXAMPLES", "0") or 0) or (1000 if SLOW else 50)
    CFG = settings(max_examples=N, deadline=None, derandomize=not SLOW, database=None,
                   suppress_health_check=[HealthCheck.too_slow, HealthCheck.filter_too_much, HealthCheck.function_scoped_fixture])
    CASES = [(lang, s, t) for lang, ts in TEMPLATES.items() for s, t in ts]

    @CFG
    @given(st.sampled_from(CASES), st.integers(1, 9999))
    def test_digits_right_translation_passes(case, n):
        _lang, s, t = case
        assert ok(s.format(n=n), t.format(n=n))

    @CFG
    @given(st.sampled_from(CASES), st.integers(1, 9999))
    def test_digits_right_translation_in_cn_numerals_passes(case, n):
        """譯文寫國字 (三十二人) 也算對：postfix → fix_numerals 換成阿拉伯數字再比。"""
        _lang, s, t = case
        assert ok(s.format(n=n), t.format(n=cn(n)))

    @CFG
    @given(st.sampled_from(CASES), st.integers(1, 9999), st.integers(1, 9999))
    def test_digits_wrong_translation_blocked(case, n, m):
        _lang, s, t = case
        if m == n:
            return
        assert not ok(s.format(n=n), t.format(n=m))


# ======================= 反例：譯對的被擋 =======================
RIGHT_BLOCKED = [
    # 1. 小數逗號 (法、西文的小數點是逗號)：原文讀成 3 和 5 (或 5 million)，譯對的 3.5／350萬 對不上
    ("fr-decimal-million", "Le budget est de 3,5 millions d'euros pour cette année.", "今年的預算是350萬歐元。"),
    ("fr-decimal-percent", "Une hausse de 3,5 % par rapport à l'an dernier.", "比去年增加3.5%。"),
    ("es-decimal-million", "Tenemos 2,5 millones de euros de presupuesto.", "我們有250萬歐元的預算。"),
    ("es-decimal-percent", "La inflación fue del 2,5 % este año.", "今年的通膨是2.5%。"),
    # 2. 韓文的 만 (萬)、천 (千)、억 (億) 不換算：原文讀成 3、5，譯對的「3萬」「5000萬」對不上
    ("ko-man", "예산은 3만 원입니다.", "預算是3萬韓元。"),
    ("ko-cheonman", "예산은 5천만 원입니다.", "預算是5000萬韓元。"),
    ("ko-eok", "매출은 2억 원입니다.", "營收是2億韓元。"),
    # 2b. 韓文的「월」(月)：number_values 只略過「N月」的月份，「3월 15일」的 3 被當成要出現的數，譯文「3月15日」的 3 不算
    ("ko-month-day", "3월 15일에 출시합니다.", "3月15日發布。"),
    ("ko-month-day-2", "12월 1일까지 보고서를 보내 주세요.", "請在12月1日前寄出報告。"),
    # 3. 日文混寫「1億2千万」：原文讀成 1億＋2千 (萬沒接上)，譯成「1.2億」對不上 (譯成「1億2千萬」才過)
    ("ja-oku-senman", "予算は1億2千万円です。", "預算是1.2億日圓。"),
]


@pytest.mark.xfail(strict=True, reason="P155 反例 1–3：外語原文的數字讀法和中文譯文的換算不一致 (小數逗號、韓文 만／천／억／월、日文混寫億千万)，譯對的被擋 (保留原文)")
@pytest.mark.parametrize("name,src,tr", RIGHT_BLOCKED, ids=[c[0] for c in RIGHT_BLOCKED])
def test_right_translation_passes(name, src, tr):
    assert ok(src, tr)


def test_japanese_man_and_full_composite_pass():
    """對照：日文的「万」和「億」本來就認得 (number_values 的 万／億)，譯成同樣的寫法會過。"""
    assert ok("予算は3万円です。", "預算是3萬日圓。")
    assert ok("予算は1億2千万円です。", "預算是1億2千萬日圓。")
    assert ok("Hay 1.500 unidades en el almacén.", "倉庫裡有1500台。")          # 西文千分位點 (numbers_ok 的兩種讀法)
    assert ok("Nous avons 105 000 hectares.", "我們有10.5萬公頃。")              # 法文空白千分位
    assert ok("3月15日に発売します。", "3月15日發布。")                          # 日文的月份用「月」，認得


# ======================= 反例：譯錯的放過 =======================
WRONG_PASSES = [
    # 4. 原文的數字寫成字 (Qwen3-ASR 法／西文常這樣寫；日文國字、韓文漢字數詞)：原文讀不到數值，譯文寫什麼都過
    ("fr-words", "Nous avons trente-deux personnes inscrites.", "我們有23人報名。"),
    ("es-words", "Hay treinta y dos personas inscritas.", "有23人報名。"),
    ("ja-kanji", "三十二人が登録しました。", "有23人報名。"),
    ("ko-sino", "삼십이 명이 등록했습니다.", "有23人報名。"),
    ("ko-native", "사람이 서른두 명 등록했습니다.", "有23人報名。"),
    # 5. 外語原文不查多編的數字 (_judgeable_source False → invented_numbers 回空)
    ("es-invented", "Hay muchas personas inscritas en la lista.", "名單上有50人報名。"),
    ("fr-invented", "Il y a beaucoup de places pour le cours.", "課程還有30個名額。"),
    ("ko-invented", "많은 사람이 등록했습니다.", "有50人報名。"),
    ("ja-invented", "たくさんの人が登録しました。", "有50人報名。"),
]


@pytest.mark.xfail(strict=True, reason="P155 反例 4–5：外語原文讀不到數值 (數字寫成字) 或不查多編，譯錯的數字照樣通過")
@pytest.mark.parametrize("name,src,tr", WRONG_PASSES, ids=[c[0] for c in WRONG_PASSES])
def test_wrong_translation_blocked(name, src, tr):
    assert not ok(src, tr)


def test_number_words_right_translation_still_passes():
    """對照 (現況)：原文的數字寫成字時，譯對的也過 (什麼都過)。"""
    assert ok("Nous avons trente-deux personnes inscrites.", "我們有32人報名。")
    assert ok("三十二人が登録しました。", "有32人報名。")
