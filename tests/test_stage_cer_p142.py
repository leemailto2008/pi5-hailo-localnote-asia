"""P142 (localnote@mac, 2026-12-10)：tools/e2e/stage_cer.compare 英文「改對／改壞」(d95faba) 的性質測試。
  a. broken − fixed + ins_delta ＝ Lev(n(ref), n(after)) − Lev(n(ref), n(before))  (spaced=True、False)
  b. 只換數字寫法 (eight↔8、15th↔15、6 percent↔6%、twenty-two↔22、800,000↔800000、大小寫、標點) → fixed＝broken＝ins_delta＝0
  c. spaced=False 的輸出和 df0b0e1 版 compare 逐欄相同 (下面 _compare_df0b0e1 是那一版的複本)
  d. n(n(x)) ＝ n(x)，n(t) = num_norm(en_num_norm(t))
需要 hypothesis、cn2an、rapidfuzz (沒裝就略過)。不連網、不碰檔案。
"""
import os
import sys

import pytest

pytest.importorskip("cn2an")
pytest.importorskip("rapidfuzz")
pytest.importorskip("hypothesis")
from hypothesis import given, settings, strategies as st  # noqa: E402
from rapidfuzz.distance import Levenshtein  # noqa: E402

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools", "e2e"))

import scoring  # noqa: E402
import stage_cer  # noqa: E402


def n_en(t):
    return scoring.num_norm(scoring.en_num_norm(t))


# ---- 英文句子產生器 ----
WORDS = ["the", "team", "ships", "units", "to", "customers", "in", "plant", "Boston", "and", "Review", "budget", "is", "about", "we", "need",
         "delivery", "on", "Monday", "meeting", "at", "noon", "Alice", "Bob", "don't", "it's", "per", "month", "dollars", "people"]
NUMS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve", "fifteen", "nineteen",
        "twenty", "thirty", "forty", "ninety", "first", "second", "third", "tenth", "twenty-two", "thirty five", "forty-seven",
        "8", "15th", "22", "6%", "6 percent", "800,000", "800000", "5 hundred", "5-thousand", "3 million", "100 dollars", "1st", "42"]
TOKENS = st.one_of(st.sampled_from(WORDS), st.sampled_from(NUMS))
PUNCT = st.sampled_from(["", "", ",", ".", "!", "?", ";"])


@st.composite
def sentences(draw, lo=0, hi=14):
    toks = draw(st.lists(TOKENS, min_size=lo, max_size=hi))
    out = []
    for t in toks:
        t = draw(st.sampled_from([t, t.upper(), t.capitalize()]))
        out.append(t + draw(PUNCT))
    return " ".join(out)


free_text = st.text(alphabet=st.characters(min_codepoint=32, max_codepoint=0x2fff, blacklist_categories=("Cs",)), max_size=60)
any_text = st.one_of(sentences(), free_text)
S = settings(max_examples=int(os.environ.get("PI5_FUZZ_EXAMPLES", "300")), deadline=None)


# ================= a. 帳要平 =================
def _lev_delta(ref, before, after, spaced):
    n = n_en if spaced else scoring.num_norm
    r, a, b = n(ref), n(before), n(after)
    return Levenshtein.distance(r, b) - Levenshtein.distance(r, a)


def _check_a(ref, before, after, spaced):
    c = stage_cer.compare(ref, before, after, spaced=spaced)
    assert c["broken"] - c["fixed"] + c["ins_delta"] == _lev_delta(ref, before, after, spaced), (ref, before, after, c)


@S
@given(any_text, any_text, any_text)
def test_a_ledger_balances_spaced(ref, before, after):
    _check_a(ref, before, after, True)


@S
@given(any_text, any_text, any_text)
def test_a_ledger_balances_unspaced(ref, before, after):
    _check_a(ref, before, after, False)


@S
@given(sentences(1), st.data())
def test_a_ledger_balances_edited_sentences(ref, data):
    """before／after 是 ref 隨機刪、換、插字後的樣子 (比純隨機字串更接近真的辨識稿)。"""
    def mutate(t):
        t = list(t)
        for _ in range(data.draw(st.integers(0, 6))):
            op = data.draw(st.sampled_from("dri"))
            i = data.draw(st.integers(0, max(0, len(t))))
            if op == "d" and t:
                del t[min(i, len(t) - 1)]
            elif op == "r" and t:
                t[min(i, len(t) - 1)] = data.draw(st.sampled_from("abcxyz 0123456789"))
            else:
                t.insert(i, data.draw(st.sampled_from("abcxyz 0123456789")))
        return "".join(t)
    for spaced in (True, False):
        _check_a(ref, mutate(ref), mutate(ref), spaced)


# ================= b. 只換數字寫法 =================
# (寫法 A, 寫法 B)：兩邊在 n() 之後必須完全相同
SPELLINGS = [("eight", "8"), ("zero", "0"), ("nineteen", "19"), ("tenth", "10"), ("third", "3"), ("15th", "15"), ("1st", "1"),
             ("6 percent", "6%"), ("6 percent", "6 %"), ("twenty-two", "22"), ("twenty two", "22"), ("forty-seven", "47"),
             ("800,000", "800000"), ("5 hundred", "500"), ("3 million", "3000000"), ("100 dollars", "100"), ("ninety", "90")]
SPELL_IDS = [f"{a}={b}" for a, b in SPELLINGS]


@S
@given(sentences(0, 5), sentences(0, 5), st.sampled_from(SPELLINGS), st.booleans(), st.booleans(), st.sampled_from(["", ",", ".", "!"]))
def test_b_spelling_only_change_is_free(head, tail, pair, swap, upper, punct):
    a, b = pair if not swap else pair[::-1]
    if upper:
        b = b.upper()
    # 數字前後用空白和單字隔開，避免和鄰近的數字詞黏成另一個數 (例如 "twenty" + "two")
    before = f"{head} xx {a} yy {tail}"
    after = f"{head} xx {b}{punct} yy {tail}"
    for spaced in (True,):
        c = stage_cer.compare(before, before, after, spaced=spaced)
        assert (c["fixed"], c["broken"], c["ins_delta"]) == (0, 0, 0), (before, after, c)
        c = stage_cer.compare(after, before, after, spaced=spaced)       # 參考稿用另一種寫法也一樣
        assert (c["fixed"], c["broken"], c["ins_delta"]) == (0, 0, 0), (before, after, c)


ATOMIC_NUMS = ["eight", "15th", "22", "6%", "twenty-two", "800,000", "800000", "forty-seven", "ten", "1st"]   # 單一個數，中間不能插標點


@S
@given(st.lists(st.tuples(st.sampled_from([w for w in WORDS if w != "dollars"]), st.sampled_from(ATOMIC_NUMS + [None])), min_size=1, max_size=8), st.data())
def test_b_case_and_punctuation_only_change_is_free(pairs, data):
    """每個數字前後都隔著一般單字；只換大小寫、單字之間的標點。(標點插進數字裡面——「800, 000」「5, hundred」——是不同的數，不算寫法。)"""
    toks = [t for w, nm in pairs for t in ((w, nm) if nm else (w,))]
    ref = " ".join(toks)
    sep = lambda: data.draw(st.sampled_from([" ", ", ", " . ", "! "]))
    after = "".join((t.upper() if data.draw(st.booleans()) else t) + (sep() if k < len(toks) - 1 else "") for k, t in enumerate(toks))
    c = stage_cer.compare(ref, ref, after, spaced=True)
    assert (c["fixed"], c["broken"], c["ins_delta"]) == (0, 0, 0), (ref, after, c)


@pytest.mark.parametrize("a,b", SPELLINGS, ids=SPELL_IDS)
def test_b_spellings_table(a, b):
    ref = f"we need {a} units for the team"
    for before, after in ((ref, f"we need {b} units for the team"), (f"we need {b} units for the team", ref)):
        c = stage_cer.compare(ref, before, after, spaced=True)
        assert (c["fixed"], c["broken"], c["ins_delta"]) == (0, 0, 0)
        assert c["fixed_examples"] == [] and c["broken_examples"] == []


# ================= c. spaced=False 和 df0b0e1 逐欄相同 =================
def _compare_df0b0e1(ref, before, after, n_examples=3, ctx=4):
    """df0b0e1 版 compare 原文複本 (只改縮排以外沒動)；align 用現在的 stage_cer.align (d95faba 沒改它)。"""
    r, a, b = scoring.num_norm(ref), scoring.num_norm(before), scoring.num_norm(after)
    ok_a, pos_a, ins_a = stage_cer.align(r, a)
    ok_b, pos_b, ins_b = stage_cer.align(r, b)
    fixed = [i for i in range(len(r)) if not ok_a[i] and ok_b[i]]
    broken = [i for i in range(len(r)) if ok_a[i] and not ok_b[i]]

    def examples(idx):
        out, last_end = [], -1
        for i in idx:
            if i < last_end:
                continue
            lo, hi = max(0, i - ctx), min(len(r), i + ctx + 1)
            last_end = hi + ctx
            sa, sb = a[pos_a[lo]:pos_a[hi]], b[pos_b[lo]:pos_b[hi]]
            if sa != sb:
                out.append({"ref": r[lo:hi], "before": sa, "after": sb})
            if len(out) >= n_examples:
                break
        return out

    return {"fixed": len(fixed), "broken": len(broken), "ins_delta": ins_b - ins_a,
            "fixed_examples": examples(fixed), "broken_examples": examples(broken)}


ZH = ["請劉課長確認庫存", "請劉科長確認庫存", "十月十一日，一千五百台", "10月11日1500台", "百分之十", "10%", "下週一回覆客戶", "12萬", "120000",
      "二十二個人", "22個人", "eight units", "8 units", "第三場", "3rd", "一二三", "", "。"]
zh_text = st.one_of(st.lists(st.sampled_from(ZH), max_size=6).map("".join), free_text)


@S
@given(zh_text, zh_text, zh_text)
def test_c_unspaced_equals_df0b0e1(ref, before, after):
    assert stage_cer.compare(ref, before, after, spaced=False) == _compare_df0b0e1(ref, before, after)
    assert stage_cer.compare(ref, before, after) == _compare_df0b0e1(ref, before, after)      # 預設 spaced=False


@pytest.mark.parametrize("ref,before,after", [
    ("請劉課長確認庫存", "請劉科長確認庫存", "請劉課長確認酷存"), ("下週一回覆客戶", "下週一回覆客戶", "下週一回覆客戶客戶"),
    ("十月十一日，一千五百台", "10月11日1500台", "10月11日，1500台。"), ("", "", ""), ("甲乙丙", "", "甲乙丙")])
def test_c_unspaced_examples(ref, before, after):
    assert stage_cer.compare(ref, before, after, spaced=False) == _compare_df0b0e1(ref, before, after)


# ================= d. 冪等 =================
@S
@given(any_text)
def test_d_n_is_idempotent(t):
    once = n_en(t)
    assert n_en(once) == once, (t, once, n_en(once))


@S
@given(any_text)
def test_d_en_num_norm_alone_is_idempotent_except_stuttered_dollars(t):
    """en_num_norm 單獨做兩次：除了「N dollars dollars」(第二個 dollars 要到第二次才被吃掉) 之外也冪等。
    compare／cer 欄每段文字只做一次 en_num_norm，n() 之後空白都沒了，所以 n(n(x))＝n(x) 不受影響；見報告 P142。"""
    once = scoring.en_num_norm(t)
    twice = scoring.en_num_norm(once)
    if twice != once:
        assert "dollar" in once, (t, once, twice)


# P142 反例 (12-12 PC 決定：不改程式)：en_num_norm 只吃掉數字後面的第一個 dollars，「N dollars dollars」做一次留下一個 dollars。
# 這是要的行為——參考稿只有一個 dollars，辨識稿多念的那個 dollars 照樣算一個插入錯；改成冪等 (連續的 dollars 全吃掉) 會把口吃藏掉。
# compare／cer 每段文字只做一次 en_num_norm，n() 去掉空白後也冪等 (test_d_n_is_idempotent_on_stuttered_dollars)。
@pytest.mark.parametrize("t,once", [("100 dollars dollars", "100 dollars"), ("zero dollars dollars", "0 dollars"),
                                    ("one hundred dollars dollars", "100 dollars")])
def test_d_en_num_norm_stuttered_dollars_keeps_the_extra_dollars(t, once):
    assert scoring.en_num_norm(t) == once
    assert scoring.en_num_norm(once) == once.split()[0]          # 做第二次才吃掉：compare 只做一次，所以多念的 dollars 算錯


@pytest.mark.parametrize("t", ["100 dollars dollars", "zero dollars dollars", "5 dollar dollars", "one hundred dollars dollars"])
def test_d_n_is_idempotent_on_stuttered_dollars(t):
    assert n_en(n_en(t)) == n_en(t)
