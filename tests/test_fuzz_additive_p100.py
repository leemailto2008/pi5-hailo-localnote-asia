"""P100（2026-12-04 localnote@mac）：從逐字稿往紀要「補內容」的函式的 hypothesis fuzz。
對象：fill_decisions_from_transcript、transcript_todo_rows、merge_recap_into_minutes、_recap_notes_en、localize_minutes。
素材：tools/e2e/fixtures/meeting_*.json 的真實台詞 (中文 1／3／5 分、en_long、外語短會議)，變形：換數字、換人名、換日期、
截斷、重複、插入中英混雜句。
性質：
  1. 補進來的數字、人名、日期都出自逐字稿 (國字／阿拉伯數字、千分位、阿拉伯－印度數字視為同一個數)；不產生半個數字。
  2. 做兩次結果相同。
  3. 沒補任何東西時原樣回傳 (連結尾換行)。
  4. localize_minutes 只換標題、表頭、佔位字；換成英文再換回內部格式要回到原樣；中文原樣。
- 預設每項 25 例、derandomize；PI5_FUZZ_SLOW=1：1,000 例 (PI5_FUZZ_EXAMPLES 可指定)。沒裝 hypothesis 時整檔 skip。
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

import summary_utils as su  # noqa: E402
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


ZH = {k: _lines(k) for k in ("1min", "3min", "5min")}
FOREIGN = {k: _lines(k) for k in ("en_long", "en_short", "es_short", "fr_short", "ja_short", "ms_short")}
ZH_NAMES = ["王經理", "李協理", "劉課長", "張工程師", "黃專員", "吳副理", "蔡組長", "林主任", "許經理", "陳主任"]
EN_NAMES = ["Mary", "David", "Kevin", "John", "Grace", "Peter"]
MIXED = ["Kevin 負責 10 rounds 的回歸測試，週五前回報。", "決議是 ERP 系統 9/4 上線，待辦事項是 Grace 通知所有 users。",
         "請 John 在週三前回覆 Lotus Tech。", "預算方面，決議是 budget 兩百萬元，待辦事項是 Mary 送預算表。"]
CN_NUM = ["三", "五", "十二", "二十八", "一百", "兩百", "一千五百", "三十"]
def _cn(n):
    c = "零一二三四五六七八九十"
    return c[n] if n <= 10 else ("十" if n < 20 else c[n // 10] + "十") + (c[n % 10] if n % 10 else "")


ARABIC = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")


def nums(s):
    """數字集合：國字轉阿拉伯數字、去千分位、阿拉伯－印度數字轉一般數字。"""
    t = tt.cn_numerals_to_digits((s or "").translate(ARABIC))
    t = re.sub(r"(?<=\d),(?=\d{3}\b)", "", t)
    return set(re.findall(r"\d+", t))


def _mutate(line, draw):
    op = draw(st.sampled_from(["keep", "keep", "num", "cnnum", "date", "name", "trunc", "dup", "mixed"]))
    if op == "num" and re.search(r"\d", line):
        return re.sub(r"\d+", str(draw(st.integers(1, 3000))), line, count=1)
    if op == "cnnum" and re.search(r"[一二三四五六七八九十兩百千]+(?![月日號\d])", line):
        # 月、日的數字另外換 (換成不存在的「二十八月」不是 STT 會出的錯，見報告待決)
        return re.sub(r"(?<![一二三四五六七八九十兩百千])[一二三四五六七八九十兩百千]+(?![月日號一二三四五六七八九十兩百千\d])",
                      draw(st.sampled_from(CN_NUM)), line, count=1)
    if op == "date" and re.search(r"[一二三四五六七八九十\d]+月[一二三四五六七八九十\d]+[日號]", line):
        m, d = draw(st.integers(1, 12)), draw(st.integers(1, 28))
        new = draw(st.sampled_from([f"{m}月{d}日", f"{_cn(m)}月{_cn(d)}日"]))
        return re.sub(r"[一二三四五六七八九十\d]+月[一二三四五六七八九十\d]+[日號]", new, line, count=1)
    if op == "name":
        for pool in (ZH_NAMES, EN_NAMES):
            hit = [n for n in pool if n in line]
            if hit:
                return line.replace(hit[0], draw(st.sampled_from(pool)))
    if op == "trunc" and len(line) > 6:
        return line[:draw(st.integers(3, len(line) - 1))]
    if op == "dup":
        return line + line
    if op == "mixed":
        return draw(st.sampled_from(MIXED))
    return line


@st.composite
def transcript(draw, langs=("zh",)):
    lang = draw(st.sampled_from(langs))
    pool = ZH if lang == "zh" else FOREIGN
    lines = pool[draw(st.sampled_from(sorted(pool)))]
    # 結尾總結 (最後 2～6 行) 一定帶上，前面取一段
    tail = draw(st.integers(2, min(6, len(lines))))
    start = draw(st.integers(0, max(0, len(lines) - tail - 1)))
    body = lines[start:max(start, len(lines) - tail - draw(st.integers(0, 8)))]
    picked = [_mutate(l, draw) for l in body + lines[-tail:]]
    if draw(st.booleans()):
        picked = [tt.cn_numerals_to_digits(l) for l in picked]
    sep = "" if lang == "zh" or lang == "ja_short" else " "
    return sep.join(picked)


@st.composite
def minutes(draw, tr):
    lines = [x for x in re.split(r"(?<=[。.!?！？])", tr) if x.strip()][:8]
    summary = draw(st.lists(st.sampled_from(lines or ["會議"]), min_size=0, max_size=4, unique=True))
    rows = draw(st.lists(st.tuples(st.sampled_from(["交名單", "回覆客戶", "送預算表", "Send names", "主持面試"]),
                                   st.sampled_from(ZH_NAMES + EN_NAMES + ["-"]), st.sampled_from(["週五", "12月3日前", "-", "Friday"])),
                         max_size=3))
    dec = draw(st.sampled_from(["- 無", f"- {su.SECTION_MISSING_NOTE}", "", "- 替代料持續驗證", "- 無\n- 無"]))
    table = "\n".join(f"| {a} | {b} | {c} |" for a, b, c in rows) or "| 無 | - | - |"
    md = ("## 摘要\n" + ("\n".join("- " + s.strip() for s in summary) or "- 無") + "\n\n## 待辦\n| 事項 | 負責人 | 時間 |\n|---|---|---|\n"
          + table + "\n\n## 決議" + ("\n" + dec if dec else ""))
    return md + draw(st.sampled_from(["", "\n", "\n\n", " \n"]))


def _new_lines(before, after):
    old = {l.strip() for l in before.splitlines()}
    return [l.strip() for l in after.splitlines() if l.strip() and l.strip() not in old]


def _cells(row):
    return [c.strip() for c in row.strip().strip("|").split("|")]


# ---------- fill_decisions_from_transcript ----------
@CFG
@given(st.data())
def test_fill_decisions_from_transcript(data):
    tr = data.draw(transcript(("zh", "foreign")))
    md = data.draw(minutes(tr))
    out = su.fill_decisions_from_transcript(md, tr)
    assert su.fill_decisions_from_transcript(out, tr) == out, (md, out)                # 2. 冪等
    added = _new_lines(md, out)
    if not added:
        assert out == md, (md, out)                                                      # 3. 沒補就原樣
    for l in added:
        assert l.startswith("- ") and l[2:] in tr, (l, tr)                               # 1. 逐字稿原句
        assert nums(l) <= nums(tr), (l, tr)


# ---------- transcript_todo_rows ----------
@CFG
@given(st.data())
def test_transcript_todo_rows_grounded(data):
    tr = data.draw(transcript(("zh", "foreign")))
    rows = su.transcript_todo_rows(tr, max_rows=200)
    assert su.transcript_todo_rows(tr, max_rows=200) == rows
    tn, trc = nums(tr), tt.cn_numerals_to_digits(tr).replace(" ", "")
    for r in rows:
        item, owner, when = _cells(r)
        assert owner.replace("｜", "|") in tr or owner in trc, (r, tr)                  # 人名出自逐字稿
        assert nums(r) <= tn, (r, nums(r) - tn, tr)                                        # 數字 (含日期) 出自逐字稿、不產生半個數
        for wd in re.findall(r"(?:週|星期)[一二三四五六日天]", when):
            assert wd in tr or wd in trc, (r, tr)


# ---------- merge_recap_into_minutes ----------
@CFG
@given(st.data())
def test_merge_recap_grounded_and_stable(data):
    tr = data.draw(transcript(("zh", "foreign")))
    md = data.draw(minutes(tr))
    out = su.merge_recap_into_minutes(md, tr)
    assert su.merge_recap_into_minutes(out, tr) == out, (md, out)                      # 2. 冪等
    added = _new_lines(md, out)
    if out.strip() == md.strip() or not added and re.sub(r"\s", "", out) == re.sub(r"\s", "", md):
        assert out == md, (md, out)                                                      # 3. 內容沒變就原樣 (含結尾換行)
    tn, trc = nums(tr) | nums(md), tt.cn_numerals_to_digits(tr).replace(" ", "")
    for l in added:
        assert nums(l) <= tn, (l, nums(l) - tn, tr)                                        # 1. 數字出自逐字稿
        if l.startswith("|") and not su._is_sep(l):
            c = _cells(l)
            if len(c) >= 3 and c[1] not in ("-", "負責人"):
                for o in re.split(r"[、,，/]", c[1]):
                    assert o.strip() in tr or o.strip() in trc or o.strip() in md, (l, tr)   # 1. 負責人出自逐字稿


# ---------- _recap_notes_en ----------
EN_TOPICS = [m.group(1).strip() for m in su._EN_TOPIC_RE.finditer(" ".join(FOREIGN["en_long"] + FOREIGN["en_short"]))]


@CFG
@given(st.data())
def test_recap_notes_en_only_recap_words(data):
    tr = data.draw(transcript(("foreign",)))
    parts = su.split_with_recap(tr)
    recap = parts[-1]
    topics = data.draw(st.lists(st.sampled_from(EN_TOPICS or ["training"]), max_size=4))
    out = su._recap_notes_en(recap, topics=topics)
    assert su._recap_notes_en(recap, topics=topics) == out
    words = {w.lower() for w in re.findall(r"[^\W_]+", recap)}
    for l in out.splitlines():
        got = {w.lower() for w in re.findall(r"[^\W_]+", l)}
        assert got <= words, (got - words, recap, l)                                       # 不產生總結裡沒有的字 (也不留半個字)
        assert nums(l) <= nums(recap), (l, recap)


# ---------- localize_minutes ----------
@CFG
@given(st.data())
def test_localize_minutes_only_headings(data):
    tr = data.draw(transcript(("zh", "foreign")))
    md = su.to_internal_sections(data.draw(minutes(tr)))
    assert su.localize_minutes(md, "zh") == md                                           # 中文原樣
    en = su.localize_minutes(md, "en")
    assert su.localize_minutes(en, "en") == en                                           # 冪等
    assert su.to_internal_sections(en) == md, (md, en)                                   # 換過去再換回來
    a, b = md.splitlines(), en.splitlines()
    assert len(a) == len(b)
    for x, y in zip(a, b):
        if x != y:                                                                         # 只換標題、表頭、佔位字
            assert x.startswith("## ") or x.startswith("| 事項 ") or re.match(r"^\s*-\s*無\s*$", x) \
                or re.match(r"^\|\s*無\s*\|", x) or su.SECTION_MISSING_NOTE in x, (x, y)
