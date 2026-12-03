"""P58 fuzz：同一個數換寫法 (原文國字／阿拉伯／萬，譯文千分位／K／million／%) 不能算多編；原文沒有的數一定要抓到。"""
import os

import pytest

hyp = pytest.importorskip("hypothesis")
from hypothesis import given, settings, strategies as st  # noqa: E402

import transcript_translate as tt  # noqa: E402

N = 2000 if os.environ.get("PI5_FUZZ_SLOW") == "1" else 200
_D = "零一二三四五六七八九"


def cn(n: int) -> str:
    """1–99,999,999 → 國字 (萬以上用「X萬Y」)。"""
    def small(k: int) -> str:
        out, zero = "", False
        for unit, base in (("千", 1000), ("百", 100), ("十", 10)):
            d = k // base % 10
            if d:
                if zero:
                    out += "零"
                out += _D[d] + unit
                zero = False
            elif out:
                zero = True
        if k % 10:
            out += ("零" if zero or (out and k % 100 < 10) else "") + _D[k % 10]
        return out.replace("零零", "零") or "零"
    hi, lo = divmod(n, 10000)
    if hi:
        return small(hi) + "萬" + (("零" if lo and lo < 1000 else "") + small(lo) if lo else "")
    return small(lo)


def test_cn_helper():
    assert [cn(x) for x in (3, 10, 15, 22, 105, 2024, 30000, 450000, 12500)] == \
        ["三", "一十", "一十五", "二十二", "一百零五", "二千零二十四", "三萬", "四十五萬", "一萬二千五百"]


def src_forms(v: int):
    out = [f"預計{v}台", f"預計{cn(v)}台"]
    if v % 10000 == 0:
        out.append(f"預算{v // 10000}萬元")
    return out


def tr_forms(v: int):
    out = [f"about {v} units", f"about {v:,} units"]
    if v % 1000 == 0:
        out.append(f"budget {v // 1000}K")
    if v % 1_000_000 == 0:
        out.append(f"{v // 1_000_000} million")
    return out


VAL = st.one_of(st.integers(1, 99), st.integers(100, 99_999), st.integers(1, 9999).map(lambda k: k * 10000))


@settings(max_examples=N, deadline=None)
@given(v=VAL, i=st.integers(0, 10), j=st.integers(0, 10))
def test_rewrites_never_flagged(v, i, j):
    s, t = src_forms(v), tr_forms(v)
    src, tr = s[i % len(s)], t[j % len(t)]
    assert tt.invented_numbers(src, tr, "en") == [], (src, tr)


@settings(max_examples=N, deadline=None)
@given(v=VAL, extra=st.integers(2, 99_999), i=st.integers(0, 10))
def test_extra_number_always_flagged(v, extra, i):
    s = src_forms(v)
    src = s[i % len(s)]
    forms = tt._source_number_forms(src, "en")
    tr = f"about {v:,} units, shipped to {extra:,} stores"
    got = tt.invented_numbers(src, tr, "en")
    assert (float(extra) in got) == (float(extra) not in forms)


@settings(max_examples=N, deadline=None)
@given(h=st.integers(1, 11), half=st.booleans(), pm=st.sampled_from(["晚上", "下午", ""]))
def test_clock_rewrites(h, half, pm):
    src = f"{pm}{cn(h).replace('一十', '十')}點{'半' if half else ''}開會"
    hh = h + 12 if pm else h
    tr = f"Meeting at {hh}:{'30' if half else '00'}."
    assert tt.invented_in_translation(src, tr, "en") == [], (src, tr)


@settings(max_examples=N, deadline=None)
@given(txt=st.text(max_size=60), tr=st.text(max_size=60))
def test_never_crashes(txt, tr):
    out = tt.invented_in_translation(txt, tr, "en") + tt.invented_in_translation(txt, tr, "zh")
    assert all(isinstance(x, str) for x in out)
