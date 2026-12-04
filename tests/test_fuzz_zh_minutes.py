"""P89（2026-12-04 localnote@mac）：中文紀要後處理的 hypothesis fuzz (N10 用合成片語；這裡用中文 fixture 的真實台詞)。
範圍 (中文路徑，順序照 meeting_minutes.py)：
  短會議 _generate_summary_llm：clean_summary_markdown → ensure_sections → merge_recap_into_minutes → merge_body_todos
    → fill_missing_topics，再接 _generate_minutes 外層串 (expand_en_month_abbr → ground_todo_table → fix_summary_weekdays
    → … → drop_duplicate_bullets)；
  長會議 _generate_hierarchical_summary_llm：每段 compact_notes(note_len 40, source=該段逐字稿) → strip_unspoken_example_labels
    → assemble_long_minutes(body_todos=transcript_todo_rows)，再接外層串。
性質：
  1. 冪等：外層串第二次之後不再變 (ground_todo_table docstring 的保證)；compact_notes 做兩次相同。
  2. 逐字稿講過、輸入也有的負責人和數字 (金額、日期、數量、百分比) 不會從輸出不見。
  3. 不產生輸入 (紀要＋逐字稿) 沒有的數字或負責人。
  4. 中英混雜的條目 (「Kevin 負責 10 rounds 的回歸測試」)。
比對數字前，紀要和逐字稿兩邊都先把國字數字轉成阿拉伯數字、去千分位 (模型寫 1,500、逐字稿是一千五百)。
- 快速模式：每個性質 25 例、derandomize、不寫 .hypothesis/。PI5_FUZZ_SLOW=1：1,000 例 (PI5_FUZZ_EXAMPLES 可指定)。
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

import summary_utils as su  # noqa: E402
import transcript_translate as tt  # noqa: E402

SLOW = os.environ.get("PI5_FUZZ_SLOW", "").strip() == "1"
N = int(os.environ.get("PI5_FUZZ_EXAMPLES", "0") or 0) or (1000 if SLOW else 25)
CFG = settings(max_examples=N, deadline=None, derandomize=not SLOW, database=None,
               suppress_health_check=[HealthCheck.too_slow, HealthCheck.filter_too_much, HealthCheck.data_too_large])

FX = os.path.join(os.path.dirname(__file__), "..", "tools", "e2e", "fixtures")


def _lines(name):
    with open(os.path.join(FX, f"meeting_{name}.json"), encoding="utf-8") as f:
        d = json.load(f)
    return [l["text"] for s in d["segments"] for l in s["lines"]]


MEETINGS = {k: _lines(k) for k in ("3min", "5min", "10min", "15min", "30min")}
OWNER_RE = re.compile(r"[一-鿿]{1}(?:協理|工程師|課長|經理|專員|副理|主任|組長)")
DUE_RE = re.compile(r"[\d一二三四五六七八九十]+月[\d一二三四五六七八九十]+日前?|週[一二三四五六日]前?|星期[一二三四五六日]")
NOT_SPOKEN_OWNERS = ["趙經理", "孫專員", "周協理"]
NOT_SPOKEN_DUES = ["12月31日", "7月7日前", "週六", "下個月"]
MIXED = ["Kevin 負責 10 rounds 的回歸測試", "ERP 系統 9/4 上線，停機 2 小時", "預算 450,000 元 approved", "John 週五前回覆 Lotus Tech",
         "Q3 良率目標 95%"]
META = ["會議時間：9月3日", "出席人員：李協理、王經理", "- 無", "None"]
TOPIC_LABELS = ["韌體更新", "庫存", "客戶訂單", "品質異常", "行銷活動", "招募", "預算", "工安", "供應商", "教育訓練"]


def _digits(s):
    return tt.cn_numerals_to_digits(s)


@st.composite
def window(draw):
    name = draw(st.sampled_from(sorted(MEETINGS)))
    src = MEETINGS[name]
    i = draw(st.integers(0, max(0, len(src) - 6)))
    lines = src[i:i + draw(st.integers(4, 14))]
    itn = draw(st.booleans())                                        # 即時稿 ITN：國字數字 → 阿拉伯數字
    return [(_digits(l) if itn else l) for l in lines]


def _mutate_item(draw, s):
    k = draw(st.integers(0, 6))
    s = _digits(s) if draw(st.booleans()) else s                   # 模型寫阿拉伯數字
    if k == 1:
        s = draw(st.sampled_from(TOPIC_LABELS)) + "：" + re.sub(r"^第[\d一二三四五六七八九十]+個議題是", "", s)
    elif k == 2:
        s = s[:draw(st.integers(6, max(6, len(s))))]               # 截斷 (num_predict)
    elif k == 3:
        s = s.replace("。", "，")
    elif k == 4:
        s = s + draw(st.sampled_from(["", "。", "，"]))
    return s.strip("。")


def _row_from(draw, line):
    owners = OWNER_RE.findall(line)
    dues = DUE_RE.findall(line)
    owner = owners[0] if owners else draw(st.sampled_from(["-", ""]))
    due = _digits(dues[0]) if dues else "-"
    k = draw(st.integers(0, 5))
    if k == 1:
        owner = draw(st.sampled_from(NOT_SPOKEN_OWNERS))           # 模型編的人
    elif k == 2:
        due = draw(st.sampled_from(NOT_SPOKEN_DUES))                # 模型編的期限
    elif k == 3:
        due = draw(st.sampled_from(["週一", "週二", "週三", "週四", "週五"]))   # 星期寫錯
    act = re.sub(r"^第[\d一二三四五六七八九十]+個議題是|請|負責人是", "", _digits(line)).strip("。")[:draw(st.integers(4, 24))]
    return f"| {act} | {owner} | {due} |"


@st.composite
def case(draw):
    lines = draw(window())
    tr = "".join(lines)
    items = [_mutate_item(draw, draw(st.sampled_from(lines))) for _ in range(draw(st.integers(1, 5)))]
    if draw(st.integers(0, 3)) == 0:
        items.append(draw(st.sampled_from(MIXED)))
    if draw(st.booleans()):
        items.append(items[0])                                       # 重複條目
    decisions = [_mutate_item(draw, draw(st.sampled_from(lines))) for _ in range(draw(st.integers(0, 2)))]
    if draw(st.integers(0, 3)) == 0:
        decisions.append(draw(st.sampled_from(META)))
    cand = [l for l in lines if OWNER_RE.search(l)] or lines
    rows = [_row_from(draw, draw(st.sampled_from(cand))) for _ in range(draw(st.integers(0, 4)))]
    if draw(st.integers(0, 4)) == 0:
        rows.append("| Kevin 負責 10 rounds 的回歸測試 | Kevin | 週五 |")
    md = ("## 摘要\n" + "\n".join("- " + x.lstrip("- ") for x in items) + "\n\n## 待辦\n| 事項 | 負責人 | 時間 |\n|---|---|---|\n"
          + "\n".join(rows) + "\n\n## 決議\n" + ("\n".join("- " + x.lstrip("- ") for x in decisions) or "- 無"))
    return md, tr


def single(md, tr):
    """_generate_summary_llm 的後處理 (模型原文 → 內部格式)。"""
    md = su.ensure_sections(su.clean_summary_markdown(su.to_internal_sections(md)))
    md = su.merge_recap_into_minutes(md, tr)
    md = su.merge_body_todos(md, tr)
    return su.fill_missing_topics(md, tr)


def chain(md, tr):
    """_generate_minutes 外層串 (順序照 meeting_minutes.py)。"""
    from meeting_minutes import MAP_EXAMPLE_LABELS
    md = su.expand_en_month_abbr(md, tr)
    md = su.ground_todo_table(md, tr)
    md = su.fix_summary_weekdays(md, tr)
    md = su.drop_unspoken_years(md, tr)
    md = su.strip_unspoken_example_labels(md, tr, MAP_EXAMPLE_LABELS)
    md = su.fill_decisions_from_transcript(md, tr)
    md = su.drop_listed_todos_from_summary(md)
    md = su.cut_glued_topic_numbers(md)
    md = su.drop_placeholder_items(md)
    md = su.drop_meeting_meta_bullets(md)
    md = su.drop_recap_echo_bullets(md)
    return su.drop_duplicate_bullets(md)


_NUM_RE = re.compile(r"\d+")


def nums(s):
    s = _digits((s or "").translate(str.maketrans("０１２３４５６７８９", "0123456789")))
    return set(_NUM_RE.findall(s.replace(",", "")))


def owners(md):
    out, sec = [], None
    for line in md.splitlines():
        s = line.strip()
        if s.startswith("## "):
            sec = s[3:].strip()
        elif sec == "待辦" and s.startswith("|") and not set(s) <= set("|-: ") and "負責人" not in s:
            cols = [c.strip() for c in s.strip("|").split("|")]
            if len(cols) >= 3:
                out.append(cols[1])
    return out


def _owner_parts(o):
    return [p for p in re.split(r"[、,，/／&和及與\s]+", o) if p and p not in ("-", "無", "待定")]


# ---------- 1. 冪等 ----------
@CFG
@given(case())
def test_zh_chain_stable_after_second(c):
    md, tr = c
    two = chain(chain(single(md, tr), tr), tr)
    assert chain(two, tr) == two, (md, tr, two)


@CFG
@given(window(), st.data())
def test_compact_notes_idempotent(lines, data):
    piece = "".join(lines)
    raw = "\n".join("- " + _mutate_item(data.draw, data.draw(st.sampled_from(lines))) for _ in range(data.draw(st.integers(1, 6))))
    once = su.compact_notes(raw, max_len=40, source=piece)
    assert su.compact_notes(once, max_len=40, source=piece) == once, (raw, once)


# ---------- 2. 講過的負責人、數字不會不見 ----------
@CFG
@given(case())
def test_zh_spoken_owner_and_numbers_kept(c):
    md, tr = c
    out = chain(single(md, tr), tr)
    tr_d = _digits(tr)
    rows = [[c.strip() for c in l.strip().strip("|").split("|")] for l in md.splitlines()
            if l.strip().startswith("|") and not set(l.strip()) <= set("|-: ") and "負責人" not in l]
    acts = [r[0] for r in rows if len(r) >= 3]
    # 依設計拿掉的列不算：
    # - 事項只有「X方面」標籤、沒有期限 (_drop_empty_item_rows 的 docstring；P89 fuzz：「| 出差方面 | 吳副理 | - |」)
    # - 事項是同一人另一列的前綴 (截斷的重複列「許經理會在5月2」與「許經理會在5月25日前提出」，_drop_same_task_rows 去重)
    def designed_drop(r):
        return bool(su._LABEL_ONLY_ITEM_RE.match(r[0])) or any(a != r[0] and a.startswith(r[0]) for a in acts)
    real_owners = {r[1] for r in rows if len(r) >= 3 and not designed_drop(r)}
    for o in real_owners:
        if OWNER_RE.fullmatch(o) and o in tr:
            assert o in out, (o, md, tr, out)
    tr_nums = nums(tr)
    # clean_summary_markdown 依設計只留摘要前 5 條、決議前 3 條 (重複的不算條數)
    kept_items, sec, seen, count = [], None, set(), {}
    for l in md.splitlines():
        t = l.strip()
        if t.startswith("## "):
            sec = t[3:].strip()
        elif t.startswith("- ") and t not in seen and t.lstrip("- ").strip() not in META:
            seen.add(t)
            count[sec] = count.get(sec, 0) + 1
            if count[sec] <= {"摘要": 5, "決議": 3}.get(sec, 99):
                kept_items.append(t)
    body = "\n".join(kept_items + [r[0] for r in rows if len(r) >= 3 and not designed_drop(r)])
    for n in nums(body) & tr_nums:
        assert n in nums(out), (n, md, tr_d, out)


# ---------- 3. 不產生輸入沒有的數字、負責人 ----------
@CFG
@given(case())
def test_zh_no_invented_numbers_or_owners(c):
    md, tr = c
    out = chain(single(md, tr), tr)
    extra = nums(out) - nums(md) - nums(tr)
    assert not extra, (extra, md, tr, out)
    src = md + tr
    for o in owners(out):
        for p in _owner_parts(o):
            assert p in src or p in ("全體", "全員", "各部門"), (o, md, tr, out)


# ---------- 長會議：compact_notes → assemble_long_minutes ----------
@st.composite
def long_case(draw):
    name = draw(st.sampled_from(["15min", "30min"]))
    src = MEETINGS[name]
    k = draw(st.integers(2, 5))
    size = max(4, len(src) // k)
    itn = draw(st.booleans())
    chunks, raws, notes = [], [], []
    for j in range(k):
        lines = [(_digits(l) if itn else l) for l in src[j * size:(j + 1) * size]]
        if not lines:
            break
        piece = "".join(lines)
        raw = "\n".join("- " + _mutate_item(draw, draw(st.sampled_from(lines))) for _ in range(draw(st.integers(1, 5))))
        chunks.append(piece)
        raws.append(raw)
        notes.append(su.compact_notes(raw, max_len=40, source=piece))
    return chunks, raws, notes


@CFG
@given(long_case(), st.sampled_from([0, 4]))
def test_zh_long_assemble_no_invention(c, tail):
    chunks, _raws, notes = c
    tr = "".join(chunks)
    body = su.transcript_todo_rows(tr, max_rows=200)
    out = su.assemble_long_minutes([n for n in notes if n], body_todos=body, tail_lines=tail)
    assert su.assemble_long_minutes([n for n in notes if n], body_todos=body, tail_lines=tail) == out
    extra = nums(out) - nums("\n".join(notes)) - nums(tr)
    assert not extra, (extra, notes, out)
    for o in owners(out):
        for p in _owner_parts(o):
            assert p in tr or p in "\n".join(notes) or p in ("全體", "全員", "各部門"), (o, notes, out)
    final = chain(out, tr)
    two = chain(final, tr)
    assert chain(two, tr) == two, (notes, final)
    assert not (nums(two) - nums(out) - nums(tr)), (notes, two)


@CFG
@given(long_case())
def test_zh_compact_notes_no_partial_numbers(c):
    """compact_notes 截斷不切斷數字：輸出的每個數字都是它輸入 (模型寫的重點) 裡的完整數字 (「1,500」不會變「1,5」或「15」)。"""
    _chunks, raws, notes = c
    for raw, n in zip(raws, notes):
        full = set(re.findall(r"\d[\d,.]*\d|\d", raw))
        for num in re.findall(r"\d[\d,.]*\d|\d", n):
            assert num in full, (num, n, raw)
