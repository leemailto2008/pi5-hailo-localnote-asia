"""P82（2026-12-04 localnote@mac）：transcript_translate 的 prepare_source、postfix、number_values 的 hypothesis fuzz
(P10 test_fuzz_translate_postfix 用片段 token；這裡用 fixture 真實台詞＋P58～P62 反例＋合成金額／日期／百分比／單位)。
性質：
  1. 數值不變：prepare_source 不丟、不改原文的數值；postfix 前數值都對的譯文，postfix 後還是對、也不生新數值
     (寧可保留原文，也不把數字翻錯)。
  2. 冪等：prepare_source、postfix 做兩次結果相同。
  3. 職稱、人名、地名、晚上／週幾規則不吃掉數字。
- 快速模式：每個性質 30 例、derandomize、不寫 .hypothesis/。PI5_FUZZ_SLOW=1：1,000 例 (PI5_FUZZ_EXAMPLES 可指定)。
- 沒裝 hypothesis 時整檔 skip。
"""
import json
import os
import re
import tempfile

import pytest

hypothesis = pytest.importorskip("hypothesis")
from hypothesis import HealthCheck, given, settings, strategies as st  # noqa: E402
from hypothesis.configuration import set_hypothesis_home_dir  # noqa: E402

set_hypothesis_home_dir(os.path.join(tempfile.gettempdir(), "pi5_localnote_hypothesis"))

import transcript_translate as tt  # noqa: E402

SLOW = os.environ.get("PI5_FUZZ_SLOW", "").strip() == "1"
N = int(os.environ.get("PI5_FUZZ_EXAMPLES", "0") or 0) or (1000 if SLOW else 30)
CFG = settings(max_examples=N, deadline=None, derandomize=not SLOW, database=None,
               suppress_health_check=[HealthCheck.too_slow, HealthCheck.filter_too_much, HealthCheck.data_too_large])

FX = os.path.join(os.path.dirname(__file__), "..", "tools", "e2e", "fixtures")


def _lines(name):
    with open(os.path.join(FX, f"meeting_{name}.json"), encoding="utf-8") as f:
        d = json.load(f)
    if "segments" in d:
        return [l["text"] for s in d["segments"] for l in s["lines"]]
    return [l[1] if isinstance(l, list) else l["text"] for l in d["lines"]]


ZH = _lines("3min") + _lines("5min") + _lines("10min")
EN = _lines("en_short") + _lines("en_long")
# 外語 → 英文 的對齊譯文對 (人工正確譯文)
PAIRS = [(s, e) for k in ("es_short", "fr_short", "ja_short", "ms_short") for s, e in zip(_lines(k), _lines("en_short"))]
# P58～P62 的反例 (晚上、週幾、for、鐘點、多編年份)
P5862 = [
    ("正式切換定在1月10日晚上，預計停機6小時。", "The formal switch is scheduled for 10 PM on January 10th, with 6 hours of downtime."),
    ("6月15日晚上停機。", "15:00 on June 15th, downtime."),
    ("今晚上線。", "Go live tonight at 21:00."),
    ("週五回報。", "Report the week of the 5th."),
    ("3月21日，在新竹有一場展覽，攤位費45萬元。", "March 21, 2023, there was an exhibition in Hsinchu with a booth fee of 450,000 yuan."),
    ("晚上檢查，抓兩小時。", "Check in the evening, booked for 2:00 hours."),
    ("會議定在晚上8點開始。", "The meeting starts at 20:00."),
    ("預算八十萬。", "Budget 800,000."),
    ("名額3百人", "300 people"),
    ("請蔡組長在週三前交1,200台。", "Please ask Team Lead蔡 to deliver 1,200 units by Wednesday."),
]

NUM = st.one_of(st.integers(1, 99), st.integers(100, 99_999), st.integers(1, 99).map(lambda n: n * 10_000))
UNIT_ZH = st.sampled_from(["台", "人", "萬元", "元", "%", "天", "小時", "個", "支", "箱"])


@st.composite
def zh_with_numbers(draw):
    """真實中文台詞，插入合成的金額／日期／百分比／單位。"""
    base = draw(st.sampled_from(ZH))
    k = draw(st.integers(0, 2))
    extra = []
    for _ in range(k):
        kind = draw(st.integers(0, 3))
        if kind == 0:
            extra.append(f"{draw(NUM)}{draw(UNIT_ZH)}")
        elif kind == 1:
            extra.append(f"{draw(st.integers(1, 12))}月{draw(st.integers(1, 28))}日")
        elif kind == 2:
            extra.append(f"{draw(st.integers(1, 99))}%")
        else:
            extra.append(f"{draw(st.integers(1, 999)):,}台" if draw(st.booleans()) else f"{draw(st.integers(1, 9))}萬{draw(st.integers(1, 9))}千元")
    title = draw(st.sampled_from(["", "蔡組長", "吳副理", "許經理", "李協理", "新竹的", "週三前", "晚上", "星期五"]))
    return title + base + "，".join([""] + extra)


def _vals(s, words=False):
    return set(tt.number_values(s or "", words=words))


def _src_vals(src, target):
    return _vals(tt.prepare_source(src, target))


# ---------- 1. prepare_source：數值不丟、不改；冪等 ----------
@CFG
@given(zh_with_numbers())
def test_prepare_source_keeps_values_and_stable(src):
    p = tt.prepare_source(src, "en")
    # 原文的阿拉伯數字都還在 (「1萬1千元」這種混寫 number_values 讀成 1、1000，prepare_source 才合成 11000：不比，
    # 換算正確性由 test_fuzz_live_prepare 測)；國字星期後面的數字 (「週三1台」) 不能被併進去
    if not re.search(r"\d\s*[萬万千百]\s*\d", src):
        assert _vals(src) <= _vals(p), (src, p)
    assert tt.prepare_source(p, "en") == p, (src, p)


@CFG
@given(st.sampled_from(EN + [e for _s, e in PAIRS]), st.one_of(st.just(""), NUM.map(lambda n: f" {n:,} units"),
                                                               NUM.map(lambda n: f" {n} million")))
def test_prepare_source_en_to_zh_keeps_values(src, extra):
    s = src + extra
    p = tt.prepare_source(s, "zh")
    assert _vals(s) <= _vals(p) or tt.numbers_ok(p, s), (s, p)
    assert tt.prepare_source(p, "zh") == p, (s, p)


# ---------- 2. postfix：數值都對的譯文，後處理後還是對、不生新數值；冪等 ----------
@st.composite
def zh_en_pair(draw):
    src, tr = draw(st.sampled_from(P5862 + [(s, e) for s, e in PAIRS]))
    if draw(st.booleans()):
        n = draw(NUM)
        src, tr = f"{src} 共{n:,}台。", f"{tr} A total of {n:,} units."
    return src, tr


@CFG
@given(zh_en_pair())
def test_postfix_keeps_correct_numbers_and_invents_none(pair):
    src, tr = pair
    out = tt.postfix(src, tr, "en")
    prepared = tt.prepare_source(src, "en")
    if tt.numbers_ok(prepared, tr):
        assert tt.numbers_ok(prepared, out), (src, tr, out)
    new = _vals(out, True) - _vals(tr, True) - _vals(src, True) - _vals(prepared, True)
    assert not new, (src, tr, out, new)
    assert tt.postfix(src, out, "en") == out, (src, tr, out)


@CFG
@given(st.sampled_from(EN), st.sampled_from(["我們", "下一個議題", "共{n}台", "預算{n}元", "{n}%", "週五前", "蔡組長"]), NUM)
def test_postfix_en_to_zh(src, tr_tmpl, n):
    s = f"{src} Total {n:,} units."
    tr = tr_tmpl.format(n=f"{n:,}") + f"，共{n:,}台。"
    out = tt.postfix(s, tr, "zh")
    assert _vals(out) - _vals(tr) - _vals(s, True) == set(), (s, tr, out)
    assert tt.postfix(s, out, "zh") == out, (s, tr, out)


# ---------- 3. 職稱、人名、地名、晚上／週幾不吃數字 ----------
@CFG
@given(st.sampled_from(["蔡組長", "吳副理", "許經理", "王課長", "新竹", "台中", "晚上", "週三", "星期五", "週五前"]),
       NUM, st.sampled_from(["台", "人", "萬元", "%"]), st.sampled_from(["", "，", " ", "的"]))
def test_rules_do_not_eat_numbers(word, n, unit, sep):
    src = f"{word}{sep}{n}{unit}要確認"
    tr = {"台": f"{n:,} units", "人": f"{n:,} people", "萬元": f"{n * 10000:,} yuan", "%": f"{n}%"}[unit]
    for t in (f"{word} {tr} to confirm", f"{tr} {word} to confirm", f"Confirm {tr} with {word}"):
        out = tt.postfix(src, t, "en")
        assert tt.numbers_ok(tt.prepare_source(src, "en"), out), (src, t, out)
