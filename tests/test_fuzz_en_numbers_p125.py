"""P125（2026-12-09 localnote@mac）：英文數字詞的 hypothesis fuzz (產生器在 tests/_en_number_words.py)。
對象：transcript_translate 的 en_compound_numbers、en_number_words_to_digits、prepare_source、unit_ok。
一句話由 1–4 段拼成，每段是「該換的」(基數、序數、月份日期，各種寫法) 或「不該換的」(小數、不是日期的 second、逐字唸的數字、
鐘點、兩段唸的年份、two-way 這類複合詞、between X and Y)，中間隔不是數字的字。另有兩種緊接著的：日期＋年份
(April first two thousand twenty six)、序數＋數量 (the first two hundred)。
性質：
  1. 數值認得出來 (en_compound_numbers)。
  2. 該換的換對、3. 不該換的原樣不動 (整句的結果＝每段各自的預期接起來)。
  4. 做兩次結果不變。
  5. 非英文的原文 (法、西、馬來、日、阿拉伯文 fixture 台詞，插一段英文數字詞) 送模型前不動；中文台詞沒有英文數字詞，原樣。
  另：譯文寫對的數通過 unit_ok、寫錯的擋下。
- 預設每項 25 例、derandomize；PI5_FUZZ_SLOW=1：1,000 例 (PI5_FUZZ_EXAMPLES 可指定)。沒裝 hypothesis 時整檔 skip。
"""
import json
import os
import random
import tempfile

import pytest

hypothesis = pytest.importorskip("hypothesis")
from hypothesis import HealthCheck, given, settings, strategies as st  # noqa: E402
from hypothesis.configuration import set_hypothesis_home_dir  # noqa: E402

set_hypothesis_home_dir(os.path.join(tempfile.gettempdir(), "pi5_localnote_hypothesis"))

import _en_number_words as g  # noqa: E402
import transcript_translate as tt  # noqa: E402

FX = os.path.join(os.path.dirname(__file__), "..", "tools", "e2e", "fixtures")
_N = int(os.environ.get("PI5_FUZZ_EXAMPLES") or (1000 if os.environ.get("PI5_FUZZ_SLOW") else 25))
CFG = settings(max_examples=_N, deadline=None, derandomize=not os.environ.get("PI5_FUZZ_SLOW"), database=None,
               suppress_health_check=list(HealthCheck))


def _lines(name):
    with open(os.path.join(FX, f"meeting_{name}.json"), encoding="utf-8") as f:
        d = json.load(f)
    if "segments" in d:
        return [l["text"] for s in d["segments"] for l in s["lines"]]
    return [x[1] if isinstance(x, list) else x["text"] for x in d["lines"]]


FOREIGN = [(k, line) for k in ("fr_short", "es_short", "ms_short", "ja_short", "ar_short") for line in _lines(k)]
CHINESE = [line for k in ("1min", "3min", "5min") for line in _lines(k)]
ENGLISH = [line for k in ("en_short", "en_long") for line in _lines(k)]

STYLE = st.builds(g.Style, hyphen=st.booleans(), and_=st.booleans(), a_lead=st.booleans(), hundreds=st.booleans(),
                  case=st.sampled_from(["lower", "lower", "lower", "cap", "title", "upper"]))
PLAIN = STYLE.map(lambda s: s._replace(a_lead=False))
NUMBER = st.one_of(st.integers(1, 99), st.integers(100, 999), st.integers(1000, 9999), st.integers(10000, 999999),
                   st.sampled_from([100, 1000, 10000, 100000, 500000, 800000, 999999]))
SEED = st.integers(0, 2 ** 32 - 1)
# 段和段中間的字：不是數字詞，結尾不是月份、point、between、a、half (那些會改變下一段的意思)
FILLER = st.sampled_from(["units for the team", "people in the plant", "boxes with the vendor", "items on the list",
                          "dollars, so we said", "percent or", "times; then", "pages to", "rounds because of"])


def _many(text):
    """算不算「連著兩個以上」：a hundred and fifty 的 a 當成 one；單獨的 a hundred 不算。"""
    toks = g.tokens(text)
    return len(toks) + (1 if text.lower().startswith("a ") and len(toks) >= 2 else 0) >= 2


@st.composite
def cardinal_seg(draw):
    n, s = draw(NUMBER), draw(STYLE)
    text = g.cardinal(n, s)
    return text, (f"{n:,}" if _many(text) else text), n


@st.composite
def ordinal_seg(draw):
    n, s = draw(NUMBER), draw(PLAIN)
    text = g.ordinal(n, s)
    last = g.tokens(text)[-1]
    if len(g.tokens(text)) < 2 or last in ("second", "hundredth", "thousandth"):
        return f"the {text}", f"the {text}", None
    return f"the {text}", f"the {n:,}{g.ordinal_suffix(n)}", None


@st.composite
def date_seg(draw):
    month, d = draw(st.sampled_from(g.MONTHS)), draw(st.integers(1, 31))
    form = draw(st.sampled_from(["{M} {D}", "{M} the {D}", "the {D} of {M}"]))
    o = g.ordinal(d, g.Style(hyphen=draw(st.booleans())))
    toks = g.tokens(o)
    keep = len(toks) < 2 or (toks[-1] == "second" and form.startswith("the"))
    return form.format(M=month, D=o), form.format(M=month, D=o if keep else f"{d}{g.ordinal_suffix(d)}"), None


@st.composite
def date_year_seg(draw):
    """日期後面直接接年份 (沒有逗號)：序數詞是一個數的結尾，年份另外換。"""
    text, want, _n = draw(date_seg())
    year = draw(st.integers(1990, 2035))
    return f"{text} {g.cardinal(year, draw(PLAIN)._replace(case='lower'))}", f"{want} {year:,}", None


@st.composite
def ordinal_then_cardinal_seg(draw):
    """the first two hundred、the twenty first fifty-five：序數後面直接接數量，各自換。"""
    o_text, o_want, _n = draw(ordinal_seg())
    c_text, c_want, _n = draw(cardinal_seg().filter(lambda seg: not seg[0].lower().startswith("a ")))
    return f"{o_text} {c_text.lower()}", f"{o_want} {c_want.lower()}", None


@st.composite
def keep_seg(draw):
    rng, s = random.Random(draw(SEED)), draw(PLAIN)
    kind = draw(st.sampled_from(["digits", "two", "decimal", "clock", "year", "compound", "second", "range"]))
    if kind == "range":
        a, b = sorted(rng.sample([20, 30, 45, 50, 75, 100, 120, 150, 200, 250, 500, 1000, 1500, 2000, 3000, 10000, 20000,
                                  100000, 500000], 2))
        text = f"between {g.cardinal(a, s)} and {g.cardinal(b, s)}"
    else:
        text = {"digits": lambda: g.digit_string(rng), "two": lambda: g.digit_string(rng, 2),
                "decimal": lambda: g.decimal(rng, s), "clock": lambda: "at " + g.clock(rng, s),
                "year": lambda: "in " + g.year_pair(rng, s), "compound": lambda: "the " + g.compound(rng),
                "second": lambda: "one " + g.second_duration(rng, s)}[kind]()
    return text, text, None


SEGMENT = st.one_of(cardinal_seg(), cardinal_seg(), ordinal_seg(), date_seg(), date_year_seg(), ordinal_then_cardinal_seg(),
                    keep_seg(), keep_seg())


@st.composite
def sentence(draw):
    segs = draw(st.lists(st.tuples(SEGMENT, FILLER), min_size=1, max_size=4))
    head = draw(st.sampled_from(["We said", "The plan is", "They asked for", "It was"]))
    src = head + "".join(f" {text} {fill}" for (text, _want, _n), fill in segs) + "."
    want = head + "".join(f" {exp} {fill}" for (_text, exp, _n), fill in segs) + "."
    return src, want


@CFG
@given(sentence())
def test_sentence_converted_as_expected(sw):
    """性質 2、3、4：每段各自的預期接起來；做兩次不變；prepare_source (英翻中) 在看得出是英文時一樣，看不出來時原樣。"""
    src, want = sw
    out = tt.en_number_words_to_digits(src)
    assert out == want
    assert tt.en_number_words_to_digits(out) == out
    prepared = tt.prepare_source(src, "zh")
    assert prepared == (want if tt._judgeable_source(src) else src)
    assert tt.prepare_source(prepared, "zh") == prepared
    assert tt.prepare_source(src, "en") == src                     # 翻成英文的方向不換


@CFG
@given(cardinal_seg(), FILLER)
def test_value_recognised(seg, fill):
    """性質 1：連著兩個以上的數字詞，en_compound_numbers 讀得出這個數；單一個詞由 number_values(words=True) 讀。"""
    text, want, n = seg
    src = f"We said {text} {fill}."
    got = tt.en_compound_numbers(src)
    if want != text:
        assert float(n) in got
        assert all(v in (float(n), 100.0, 1000.0) for v in got)   # a hundred／a thousand 另外照舊有 100／1000
    elif text.lower() in ("a hundred", "a thousand"):
        assert got == [float(n)]
    else:
        assert got == [] and float(n) in tt.number_values(src, words=True)


CARRIER = st.sampled_from([("We shipped {} units to the customer last month.", "上個月我們出貨了{}台設備給客戶。"),
                           ("The budget for this line is {} dollars for the year.", "這條產線今年的預算是{}美元。"),
                           ("There are {} people on the list for the training.", "訓練名單上有{}人。"),
                           ("So far we have {} orders from the vendor in the system.", "目前系統裡有供應商的{}張訂單。")])


@CFG
@given(cardinal_seg(), CARRIER, st.sampled_from([1, -1, 10, 100, 1000]), st.booleans())
def test_unit_ok_right_number_passes_wrong_number_blocked(seg, carrier, delta, comma):
    text, _want, n = seg
    src = carrier[0].format(text)
    hypothesis.assume(tt._judgeable_source(src))
    right = carrier[1].format(f"{n:,}" if comma else n)
    assert tt.unit_ok(src, tt.postfix(src, right, "zh"), "zh")
    wrong = n * 10 if delta == 10 else max(1, n + delta)
    hypothesis.assume(wrong != n)
    assert not tt.unit_ok(src, tt.postfix(src, carrier[1].format(wrong), "zh"), "zh")


@CFG
@given(st.sampled_from(FOREIGN), cardinal_seg(), st.integers(0, 40))
def test_foreign_source_untouched(fx, seg, pos):
    """性質 5：非英文的原文送模型前不換英文數字詞。插一段英文數字詞進去：看不出是英文就整句不動；
    短句被插進去的英文字變成「看得出是英文」時 (馬來文「Topik kedua ialah keselamatan.」＋ a hundred and one)，
    那一段只能換成對的數，其他字不動。"""
    _lang, line = fx
    assert not tt._judgeable_source(line)
    assert tt.prepare_source(line, "zh") == tt._EN_SCALED_RE.sub(lambda m: tt.prepare_source(m.group(0), "zh"), line)
    assert tt.en_number_words_to_digits(line) == line              # 真實外語台詞本身沒有連著的英文數字詞
    hypothesis.assume(" " in line and not tt._EN_SCALED_RE.search(line))
    words = line.split(" ")
    pos = min(pos, len(words))
    mixed, want = (" ".join(words[:pos] + [x] + words[pos:]) for x in seg[:2])
    assert tt.prepare_source(mixed, "zh") == (want if tt._judgeable_source(mixed) else mixed)


@CFG
@given(st.sampled_from(CHINESE + ENGLISH))
def test_fixture_lines_twice_same(line):
    """性質 4、5：中文台詞原樣；英文台詞做兩次不變。"""
    once = tt.en_number_words_to_digits(line)
    assert tt.en_number_words_to_digits(once) == once
    if line in CHINESE:
        assert once == line
    p = tt.prepare_source(line, "zh")
    assert tt.prepare_source(p, "zh") == p
