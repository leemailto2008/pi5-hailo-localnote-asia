"""P125（2026-12-09 localnote@mac）：英文數字詞 (en_compound_numbers、en_number_words_to_digits、prepare_source、unit_ok)
的產生器掃描與回歸測試，不需要 hypothesis。產生器在 tests/_en_number_words.py。
- 掃描：1–1,200 全部＋各量級邊界＋亂數 (固定種子 125)，每個數的各種寫法 (hyphen、and、a hundred、twelve hundred、大小寫)。
  PI5_FUZZ_SLOW=1 時亂數 20,000 個。
- 回歸：fuzz 找到的每個問題一組「要修的」＋3 個以上「不該動的」。
"""
import os
import random

import pytest

import _en_number_words as g
import transcript_translate as tt

SLOW = bool(os.environ.get("PI5_FUZZ_SLOW"))
PRE, POST = "We shipped", "units to the customer last month."
ZH = "上個月我們出貨了{}台設備給客戶。"


def digits(text):
    return tt.en_number_words_to_digits(text)


# ---------- 產生器自己 ----------
def test_generator_examples():
    S = g.Style
    assert g.cardinal(22) == "twenty-two" and g.cardinal(22, S(hyphen=False)) == "twenty two"
    assert g.cardinal(105, S(and_=True)) == "one hundred and five"
    assert g.cardinal(150000, S(and_=True)) == "one hundred and fifty thousand"
    assert g.cardinal(2008, S(and_=True)) == "two thousand and eight"
    assert g.cardinal(1250, S(hundreds=True, and_=True)) == "twelve hundred and fifty"
    assert g.cardinal(150, S(a_lead=True, and_=True)) == "a hundred and fifty"
    assert g.cardinal(100000, S(a_lead=True)) == "a hundred thousand"
    assert g.cardinal(999999, S(hyphen=False)) == "nine hundred ninety nine thousand nine hundred ninety nine"
    assert g.cardinal(22, S(case="cap")) == "Twenty-two" and g.cardinal(22, S(case="title")) == "Twenty-Two"
    assert g.ordinal(21) == "twenty-first" and g.ordinal(120, S(hyphen=False)) == "one hundred twentieth"
    assert g.ordinal(200) == "two hundredth" and g.ordinal(12) == "twelfth"
    assert [g.ordinal_suffix(n) for n in (1, 2, 3, 4, 11, 12, 13, 21, 22, 101, 111)] == \
        ["st", "nd", "rd", "th", "th", "th", "th", "st", "nd", "st", "th"]
    assert g.tokens("one hundred and twenty-two") == ["one", "hundred", "twenty", "two"]


# ---------- 掃描：基數 ----------
def _numbers():
    return g.sample_numbers(random.Random(125), 20000 if SLOW else 300)


def test_sweep_cardinals_recognised_and_converted():
    """性質 1、2、4：連著兩個以上的數字詞，數值認得出來、換成阿拉伯數字 (千分位)；單一個詞不換；做兩次不變。"""
    bad = []
    for n in _numbers():
        for s, text in g.distinct_cardinals(n, ("lower", "cap", "title", "upper") if n <= 300 or SLOW else ("lower",)):
            many = len(g.tokens(text)) >= 2
            got = tt.en_compound_numbers(text)
            if (float(n) in got) != (many or text.lower() in ("a hundred", "a thousand")) or any(v != n and v not in (100.0, 1000.0) for v in got):
                bad.append(("compound", text, got))
            src = f"{PRE} {text} {POST}"
            out = digits(src)
            if out != (f"{PRE} {n:,} {POST}" if many else src):
                bad.append(("digits", src, out))
            if digits(out) != out:
                bad.append(("twice", src, out))
    assert not bad, f"{len(bad)} 個失敗，前 10 個：{bad[:10]}"


def test_sweep_cardinals_unit_ok():
    """性質 1、2 接到 unit_ok：譯文寫對的數 (阿拉伯數字、千分位) 通過；寫錯的 (差 1、多一個 0、差 100) 擋下。"""
    bad, judged = [], 0
    for n in _numbers()[::1 if SLOW else 7]:
        for s, text in g.distinct_cardinals(n):
            src = f"{PRE} {text} {POST}"
            if not tt._judgeable_source(src):
                continue
            judged += 1
            assert tt.prepare_source(src, "zh") == digits(src)
            for tr in (ZH.format(n), ZH.format(f"{n:,}")):
                if not tt.unit_ok(src, tt.postfix(src, tr, "zh"), "zh"):
                    bad.append(("right rejected", src, tr))
            for wrong in {n + 1, n * 10, n + 100, max(1, n - 1)} - {n}:
                if tt.unit_ok(src, tt.postfix(src, ZH.format(wrong), "zh"), "zh"):
                    bad.append(("wrong accepted", src, wrong))
    assert judged > 500
    assert not bad, f"{len(bad)} 個失敗，前 10 個：{bad[:10]}"


# ---------- 掃描：序數、日期 ----------
def test_sweep_ordinals():
    """twenty-first → 21st；前面不是月份的「… second」不換 (docstring)；單一個詞不換；
    one hundred twentieth → 120th；結尾是 hundredth／thousandth 的不換 (分數「twenty-five hundredths」分不出來)。"""
    rng = random.Random(125)
    bad = []
    for n in list(range(1, 400)) + [rng.randrange(400, 10 ** 6) for _ in range(5000 if SLOW else 300)]:
        for s in g.all_styles():
            if s.a_lead:
                continue
            text = g.ordinal(n, s)
            toks = g.tokens(text)
            src = f"This is the {text} item on the list for the team."
            want = src
            if len(toks) >= 2 and toks[-1] != "second" and toks[-1] not in ("hundredth", "thousandth"):
                want = f"This is the {n:,}{g.ordinal_suffix(n)} item on the list for the team."
            out = digits(src)
            if out != want or digits(out) != out:
                bad.append((src, out))
    assert not bad, f"{len(bad)} 個失敗，前 10 個：{sorted(set(bad), key=lambda x: len(x[0]))[:10]}"


@pytest.mark.parametrize("hyphen", [True, False])
def test_sweep_dates(hyphen):
    """月份＋日：April twenty eighth → April 28th、May the twenty second → May the 22nd、the twenty-first of May → the 21st of May；
    「the twenty second of May」(月份在後面) 照 docstring 不換；單一個詞的日 (first…twentieth、thirtieth) 不換。
    譯文寫對的月、日一定通過 unit_ok。"""
    bad = []
    for mi, month in enumerate(g.MONTHS, 1):
        for d in range(1, 32):
            o = g.ordinal(d, g.Style(hyphen=hyphen))
            toks = g.tokens(o)
            num = f"{d}{g.ordinal_suffix(d)}"
            for tmpl, month_first in (("The launch is set for {M} {D} at the main office.", True),
                                      ("The launch is set for {M} the {D} at the main office.", True),
                                      ("The launch is set for the {D} of {M} at the main office.", False)):
                src = tmpl.format(M=month, D=o)
                want = src if len(toks) < 2 or (toks[-1] == "second" and not month_first) else tmpl.format(M=month, D=num)
                if digits(src) != want:
                    bad.append((src, digits(src)))
                tr = f"上市定在{mi}月{d}日，地點在總公司。"
                if tt._judgeable_source(src) and not tt.unit_ok(src, tt.postfix(src, tr, "zh"), "zh"):
                    bad.append(("right rejected", src, tr))
    assert not bad, f"{len(bad)} 個失敗，前 10 個：{bad[:10]}"


# ---------- 掃描：不該換的 ----------
def test_sweep_must_not_change():
    """性質 3：小數、不是日期的 second、逐字唸的數字、鐘點、兩段唸的年份、two-way 這類複合詞，原樣不動。"""
    rng = random.Random(125)
    styles = [s for s in g.all_styles() if not s.a_lead]
    bad = []
    for _ in range(20000 if SLOW else 1500):
        s = rng.choice(styles)
        for kind, phrase in (("digits", g.digit_string(rng)), ("two digits", g.digit_string(rng, 2)),
                             ("decimal", g.decimal(rng, s)), ("clock", g.clock(rng, s)), ("year", g.year_pair(rng, s)),
                             ("compound", g.compound(rng)), ("second", "a " + g.second_duration(rng, s))):
            src = f"We talked about {phrase} in the meeting with the team."
            if digits(src) != src:
                bad.append((kind, src, digits(src)))
    assert not bad, f"{len(bad)} 個失敗，前 10 個：{sorted(set(bad), key=lambda x: len(x[1]))[:10]}"


def test_sweep_count_before_compound():
    """數量後面接 two-way 這類複合詞：複合詞不能被併進數量 (twenty two-way radios 不是 22-way)。"""
    rng = random.Random(125)
    styles = [s for s in g.all_styles() if not s.a_lead]
    bad = []
    for _ in range(20000 if SLOW else 1500):
        n = rng.choice([rng.randint(2, 99), rng.randint(100, 999), rng.randint(1000, 99999)])
        c = g.compound(rng)
        src = f"We need {g.cardinal(n, rng.choice(styles))} {c} parts for the team in the plant."
        if not digits(src).endswith(f" {c} parts for the team in the plant."):
            bad.append((src, digits(src)))
    assert not bad, f"{len(bad)} 個失敗，前 10 個：{sorted(set(bad), key=lambda x: len(x[0]))[:10]}"


RANGE_VALUES = [20, 30, 45, 50, 75, 100, 120, 150, 200, 250, 300, 500, 1000, 1500, 2000, 2500, 3000, 5000, 10000,
                20000, 50000, 100000, 200000, 500000]


def test_sweep_ranges_are_not_merged():
    """between X and Y：兩個數不能合成一個 (between fifty and one hundred 不是 5,100)。每一邊可以各自換或不換。"""
    rng = random.Random(125)
    styles = [s for s in g.all_styles() if not s.a_lead]
    bad = []
    for _ in range(20000 if SLOW else 1500):
        a, b = sorted(rng.sample(RANGE_VALUES, 2))
        s = rng.choice(styles)
        ta, tb = g.cardinal(a, s), g.cardinal(b, s)

        def side(text, value):
            return {text, f"{value:,}"} if len(g.tokens(text)) >= 2 else {text}
        src = f"We expect between {ta} and {tb} units from the vendor."
        if digits(src) not in {f"We expect between {x} and {y} units from the vendor." for x in side(ta, a) for y in side(tb, b)}:
            bad.append((src, digits(src)))
        got = tt.en_compound_numbers(src)
        for text, value in ((ta, a), (tb, b)):
            if len(g.tokens(text)) >= 2 and float(value) not in got:
                bad.append(("compound", src, got))
    assert not bad, f"{len(bad)} 個失敗，前 10 個：{sorted(set(bad), key=lambda x: len(x[1]))[:10]}"


# ---------- 回歸 1：大數單位要由大到小 (two thousand and three thousand 不是 5,000) ----------
@pytest.mark.parametrize("src", [
    "We expect between two thousand and three thousand units from the vendor.",     # 原本「between 5,000 units」
    "We expect between ten thousand and twenty thousand units from the vendor.",    # 原本「between 30,000 units」
    "They said two thousand three million last time.",                              # 原本「3,002,000」
    "Sales went from one million two million to three.",
])
def test_scale_words_must_descend(src):
    assert digits(src) == src


@pytest.mark.parametrize("src,want", [
    ("one million two hundred thousand dollars", "1,200,000 dollars"),
    ("two hundred and three thousand dollars", "203,000 dollars"),
    ("one thousand two hundred boxes", "1,200 boxes"),
    ("two billion three million four thousand and five", "2,003,004,005"),
    ("twenty five hundred thousand", "2,500,000"),
])
def test_scale_words_descending_still_convert(src, want):
    assert digits(src) == want


def test_scale_order_values():
    assert tt._en_run_value("two thousand three thousand".split()) is None
    assert tt._en_run_value("two thousand three million".split()) is None
    assert tt._en_run_value("one million two hundred thousand three hundred".split()) == 1200300
    assert tt.en_compound_numbers("between two thousand and three thousand units") == [2000.0, 3000.0]


# ---------- 回歸 2：between … and … 是範圍 ----------
@pytest.mark.parametrize("src", [
    "We expect between five hundred and one thousand units from the vendor.",   # 原本「between 501,000 units」
    "Between one hundred and ten thousand people saw the post.",                # 原本「110,000 people」
    "The price is between nine hundred and two thousand dollars.",              # 原本「902,000 dollars」
])
def test_between_and_is_a_range(src):
    assert digits(src) == src


@pytest.mark.parametrize("src,want", [
    ("It costs five hundred and one thousand dollars.", "It costs 501,000 dollars."),        # 沒有 between：照舊當一個數
    ("The gap between them is one hundred and five units.", "The gap between them is 105 units."),
    ("Between twenty two people we shared one room.", "Between 22 people we shared one room."),  # 沒有 and
    ("between ten and twenty people", "between ten and twenty people"),
    ("between twenty-two and twenty-five people", "between twenty-two and twenty-five people"),
])
def test_between_does_not_touch_other_sentences(src, want):
    assert digits(src) == want


def test_range_sides_are_allowed_forms():
    """範圍兩邊各自的數，譯文寫出來不算多編 (原本只認得合起來的 501000)。"""
    src = "We expect between five hundred and one thousand units from the vendor this year."
    assert {500.0, 1000.0} <= set(tt.en_compound_numbers(src))
    assert tt.unit_ok(src, "我們預計今年從供應商拿到500到1000台。", "zh")
    assert not tt.unit_ok(src, "我們預計今年從供應商拿到500到1200台。", "zh")


# ---------- 回歸 3：and 只能接在 hundred／thousand／million 後面 ----------
@pytest.mark.parametrize("src", [
    "We expect between fifty and one hundred units from the vendor.",       # 原本「between 5,100 units」
    "We ordered twenty and five of them were broken.",                       # 原本「We ordered 25 of them…」
    "There were sixty and six more are coming.",
    "Give me twenty and two hundred.",
])
def test_and_after_tens_is_not_one_number(src):
    assert digits(src) == src


@pytest.mark.parametrize("src,want", [
    ("one hundred and five units", "105 units"), ("in two thousand and eight", "in 2,008"),
    ("one hundred and fifty thousand dollars", "150,000 dollars"),
    ("We need two hundred and fifty units and one thousand five hundred boxes.", "We need 250 units and 1,500 boxes."),
    ("one million and five", "1,000,005"),
])
def test_and_after_scale_still_converts(src, want):
    assert digits(src) == want


# ---------- 回歸 4：序數詞只能在最後 (the first hundred units 不是 the 100 units) ----------
@pytest.mark.parametrize("src", [
    "We shipped the first hundred units to the customer.",      # 原本「the 100 units」
    "The second thousand will ship in May.",                    # 原本「The 2,000 will ship」
    "We passed the third million last week.",                   # 原本「the 3,000,000」
])
def test_ordinal_before_scale_is_not_a_number(src):
    assert digits(src) == src


@pytest.mark.parametrize("src,want", [
    ("on the twenty-first floor", "on the 21st floor"), ("the one hundred and first caller", "the 101st caller"),
    ("the cutover is set for April twenty eighth at night", "the cutover is set for April 28th at night"),
    ("first second third", "first second third"),
])
def test_ordinal_last_still_converts(src, want):
    assert digits(src) == want


@pytest.mark.parametrize("src,want,values", [
    # 序數詞是一個數的結尾，後面的另外算。原本整串合不成一個數：不換，譯文寫 2026 還被當成多編
    ("The launch is set for April first two thousand twenty six at the main office.",
     "The launch is set for April first 2,026 at the main office.", {2026.0}),
    ("The launch is set for June twenty third two thousand twenty six at the main office.",
     "The launch is set for June 23rd 2,026 at the main office.", {23.0, 2026.0}),
    ("The launch is set for April tenth two thousand twenty six at the main office.",       # 舊版就認得 2026，不能變差
     "The launch is set for April tenth 2,026 at the main office.", {2026.0}),
    ("The launch is set for March twenty second two thousand and eight at the main office.",
     "The launch is set for March 22nd 2,008 at the main office.", {22.0, 2008.0}),
    ("We shipped the first two hundred units to the customer.", "We shipped the first 200 units to the customer.", {200.0}),
    ("on the twenty first and two hundred more", "on the 21st and 200 more", {21.0, 200.0}),
])
def test_ordinal_ends_a_number(src, want, values):
    assert digits(src) == want
    assert digits(want) == want
    assert values <= set(tt.en_compound_numbers(src))


@pytest.mark.parametrize("mi,month", list(enumerate(g.MONTHS, 1)))
def test_sweep_date_then_year(mi, month):
    """月份＋日＋年份 (中間沒有逗號，ASR 常這樣)：日照規則換，年份 two thousand twenty six → 2,026；譯文「2026年M月D日」通過。"""
    bad = []
    for d in range(1, 32):
        for hyphen in (True, False):
            o = g.ordinal(d, g.Style(hyphen=hyphen))
            for the in ("", "the "):
                src = f"The launch is set for {month} {the}{o} two thousand twenty six at the main office."
                day = o if len(g.tokens(o)) < 2 else f"{d}{g.ordinal_suffix(d)}"
                want = f"The launch is set for {month} {the}{day} 2,026 at the main office."
                if digits(src) != want or digits(want) != want:
                    bad.append((src, digits(src)))
                tr = f"上市定在2026年{mi}月{d}日，地點在總公司。"
                if not tt.unit_ok(src, tt.postfix(src, tr, "zh"), "zh"):
                    bad.append(("right rejected", src, tr))
                if tt.unit_ok(src, tt.postfix(src, tr.replace("2026", "2025"), "zh"), "zh"):
                    bad.append(("wrong accepted", src))
    assert not bad, f"{len(bad)} 個失敗，前 10 個：{bad[:10]}"


def test_ordinal_before_scale_stays_an_allowed_form():
    """「只會少攔」：the first hundred 的 100 原本就在允許的寫法裡，照舊。"""
    assert 100.0 in tt.en_compound_numbers("the first hundred units")


# ---------- 回歸 5：zero 不會出現在合成的數裡 (逐字唸) ----------
@pytest.mark.parametrize("src", [
    "Please press zero five now.",                   # 原本「press 5」
    "The code is zero zero seven.",                  # 原本「is 7」
    "Dial zero twenty for the front desk.",          # 原本「Dial 20」
    "The reading was one hundred zero.",             # 原本「was 100」
])
def test_zero_is_read_digit_by_digit(src):
    assert digits(src) == src


@pytest.mark.parametrize("src,want", [
    ("items one two three", "items one two three"), ("zero defects", "zero defects"),
    ("one hundred units", "100 units"), ("twenty five units", "25 units"),
])
def test_zero_rule_leaves_others(src, want):
    assert digits(src) == want


# ---------- 回歸 6：數量後面接複合詞 (twenty two-way radios 不是 22-way radios) ----------
@pytest.mark.parametrize("src", [
    "We need twenty two-way radios.",                # 原本「22-way radios」
    "We sold one hundred one-way tickets.",          # 原本「101-way tickets」
    "There were twenty first-time buyers.",          # 原本「21st-time buyers」
    "We signed thirty three-year contracts.",        # 原本「33-year contracts」
])
def test_count_before_hyphen_compound(src):
    assert digits(src) == src


@pytest.mark.parametrize("src,want", [
    ("twenty-four-hour shifts", "24-hour shifts"), ("a two-hundred-page report", "a 200-page report"),
    ("a forty-five-minute call", "a 45-minute call"), ("twenty two people", "22 people"),
    ("We keep a two-way channel and my two cents.", "We keep a two-way channel and my two cents."),
    ("Twenty-two - that is the count.", "22 - that is the count."),
    # tools/e2e/fixtures/meeting_en_30min.json 的寫法：最後一個詞是 hundred／thousand 時，後面的「-字」是這個數的複合詞
    ("a one hundred-device pilot", "a 100-device pilot"), ("the five hundred-unit order", "the 500-unit order"),
    ("a three thousand-unit run", "a 3,000-unit run"), ("a one thousand-unit batch", "a 1,000-unit batch"),
])
def test_hyphen_compound_rule_leaves_others(src, want):
    assert digits(src) == want


# ---------- 回歸 7：後面緊接 hundredth／thousandth 的不換 (原本只換前半「1,002 hundredth」) ----------
@pytest.mark.parametrize("src", [
    "This is the one thousand two hundredth item.",       # 原本「the 1,002 hundredth item」
    "It took twenty five hundredths of a second.",        # 原本「25 hundredths」
    "She was the one hundred thousandth visitor.",        # 原本「the 100 thousandth visitor」
])
def test_run_before_scale_ordinal_is_left(src):
    assert digits(src) == src


@pytest.mark.parametrize("src,want", [
    ("one hundredth of a second", "one hundredth of a second"), ("two tenths", "two tenths"),
    ("twenty five hundred units", "2,500 units"), ("one hundred thousand visitors", "100,000 visitors"),
])
def test_scale_ordinal_rule_leaves_others(src, want):
    assert digits(src) == want


# ---------- 回歸 8：tenth…nineteenth、twentieth…ninetieth 接在百、千後面 (one hundred twentieth → 120th) ----------
@pytest.mark.parametrize("src,want", [
    ("the one hundred twentieth anniversary", "the 120th anniversary"),     # 原本「the 100 twentieth anniversary」
    ("the two hundred tenth day", "the 210th day"),                         # 原本「the 200 tenth day」
    ("the one hundred and twelfth item", "the 112th item"),                 # 原本「the 100 and twelfth item」
    ("the two thousand and thirtieth order", "the 2,030th order"),
])
def test_teen_and_tens_ordinals_join(src, want):
    assert digits(src) == want
    assert float(want.split("th ")[0].split()[-1].replace(",", "")) in tt.en_compound_numbers(src)


@pytest.mark.parametrize("src", [
    "one tenth of the budget", "nine tenths of the budget", "the twentieth of May", "one twentieth of the cost",
    "the tenth eleventh and twelfth floors", "a twentieth century design", "the first tenth of the run",
])
def test_teen_and_tens_ordinals_leave_fractions_and_singles(src):
    assert digits(src) == src


# ---------- 回歸 9：單獨的 thirtieth…ninetieth 是原文的數 (June thirtieth → 6月30日 不算多編) ----------
@pytest.mark.parametrize("src,tr", [
    ("The launch is set for June thirtieth at the main office.", "上市定在6月30日，地點在總公司。"),
    ("This is the fiftieth item on the list for the team.", "這是團隊清單上的第50項。"),
    ("We will meet again on the thirtieth of this month.", "我們這個月30日再開一次會。"),
])
def test_tens_ordinals_are_source_numbers(src, tr):
    assert tt._judgeable_source(src)
    assert tt.invented_in_translation(src, tr, "zh") == []
    assert tt.unit_ok(src, tt.postfix(src, tr, "zh"), "zh")


@pytest.mark.parametrize("src,tr,invented", [
    ("The launch is set for June thirtieth at the main office.", "上市定在6月31日，地點在總公司。", ["31"]),
    ("The launch is set for June thirtieth at the main office.", "上市定在6月13日，地點在總公司。", ["13"]),
    ("The launch is set for June thirtieth at the main office.", "上市定在6月3日，地點在總公司。", ["3"]),
])
def test_tens_ordinals_do_not_hide_wrong_numbers(src, tr, invented):
    assert tt.invented_in_translation(src, tr, "zh") == invented


# ---------- 回歸 10：a hundred and fifty、a hundred thousand、a thousand five hundred ----------
@pytest.mark.parametrize("src,want,value", [
    ("We shipped about a hundred and fifty units to the customer last month.",
     "We shipped about 150 units to the customer last month.", 150),          # 原本不換、en_compound_numbers 只有 100
    ("The budget for the line is a hundred thousand dollars this year.",
     "The budget for the line is 100,000 dollars this year.", 100000),
    ("We have a thousand five hundred boxes in the plant for the team.",
     "We have 1,500 boxes in the plant for the team.", 1500),
    ("We have A Hundred Twenty people on the list for the trip.", "We have 120 people on the list for the trip.", 120),
])
def test_a_hundred_with_more_words(src, want, value):
    assert digits(src) == want
    assert float(value) in tt.en_compound_numbers(src)
    assert tt.prepare_source(src, "zh") == want
    assert tt.unit_ok(src, f"這裡的數量是{value}。", "zh")
    assert not tt.unit_ok(src, f"這裡的數量是{value + 100}。", "zh")


@pytest.mark.parametrize("src", [
    "a hundred units", "about a hundred units, maybe a thousand", "half a million dollars", "a two-way channel",
    "We sold a hundred one-way tickets.", "a hundred percent", "Plan A is ten units.", "a hundred or two",
    "half a million and fifty thousand dollars",
])
def test_a_hundred_alone_is_left(src):
    assert digits(src) == src


def test_a_hundred_alone_values_unchanged():
    assert tt.en_compound_numbers("about a hundred units, maybe a thousand") == [100.0, 1000.0]
    assert tt.en_compound_numbers("a twenty two") == [22.0]
    assert digits("a twenty two") == "a 22"


# ---------- 性質 5：外語裡長得像英文數字詞的字 ----------
@pytest.mark.parametrize("src", [
    "Il reste six million dans le budget de cette année.",              # 法文 six million
    "Le second million est pour le four et les machines.",              # 法文 second、four
    "Hay once personas y ten cuidado con el presupuesto.",              # 西文 ten
    "Wir haben eine Million Euro und der zweite Second Level Support ist neu.",
    "Il y a vingt-deux personnes et le four est à quatre-vingt-dix degrés, twenty-two.",
])
def test_foreign_lookalikes_untouched(src):
    assert tt.prepare_source(src, "zh") == src


# ---------- 沒修、留給 PC 決定的 (報告「待決」)：現在的輸出寫在這裡，改了要一起更新 ----------
@pytest.mark.parametrize("src,now", [
    ("in two thousand twenty four", "in 2,024"),                                    # 年份帶千分位
    ("one thousand, two hundred and fifty", "one thousand, two hundred and fifty"),   # P141b：原本「1,000, 250」(拆成兩個數)；現在兩串都不換
    ("the twenty second of May", "the twenty second of May"),                       # 月份在後面的 second 不換 (docstring)
    ("two hundred million dollars", "200,000,000 dollars"),                         # 「200 million」是 2億，寫成字的不換成萬／億
    ("twenty‑two people", "22 people"),                                       # P141b：U+2011 原本不認；現在當成 hyphen
    ("April twenty eight two thousand twenty six", "April twenty eight two thousand twenty six"),   # 日用基數＋年份：整串合不成、不換
])
def test_open_items_current_output(src, now):
    assert digits(src) == now
