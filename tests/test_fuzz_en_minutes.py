"""P71（2026-12-04 localnote@mac）：英文與外語紀要後處理的 hypothesis fuzz (中文見 N10 test_fuzz_summary.py)。
範圍：ground_todo_table、assemble_long_minutes、meeting_minutes._generate_minutes 外層串 (同 meeting_minutes 的順序：
expand_en_month_abbr → ground_todo_table → … → drop_duplicate_bullets)。
性質：
  1. 冪等：外層串做兩次結果相同；ground_todo_table 照 docstring「第二次之後就不再變」。
  2. 逐字稿講過、輸入也有的負責人與數字不會從輸出不見。
  3. 不產生輸入 (紀要＋逐字稿) 沒有的數字或負責人。
素材：tools/e2e/fixtures 的真實台詞 (en_short／en_long／es／fr／ms／ar／ja＋手寫幾句葡文、中英混雜)，做變形
(月份縮寫、星期縮寫、None、重複條目、會議資訊條目、模型多編的年份、逐字稿沒有的人)。
- 快速模式：每個性質 30 例、derandomize、不寫 .hypothesis/。PI5_FUZZ_SLOW=1：1,000 例 (PI5_FUZZ_EXAMPLES 可指定)。
- 沒裝 hypothesis 時整檔 skip。
"""
import glob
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

SLOW = os.environ.get("PI5_FUZZ_SLOW", "").strip() == "1"
N = int(os.environ.get("PI5_FUZZ_EXAMPLES", "0") or 0) or (1000 if SLOW else 30)
CFG = settings(max_examples=N, deadline=None, derandomize=not SLOW, database=None,
               suppress_health_check=[HealthCheck.too_slow, HealthCheck.filter_too_much, HealthCheck.data_too_large])

FX = os.path.join(os.path.dirname(__file__), "..", "tools", "e2e", "fixtures")


def _lines(name):
    with open(os.path.join(FX, f"meeting_{name}.json"), encoding="utf-8") as f:
        d = json.load(f)
    return [l[1] if isinstance(l, list) else l["text"] for l in d["lines"]]


LANGS = {k: _lines(k) for k in ("en_short", "en_long", "es_short", "fr_short", "ms_short", "ar_short", "ja_short")}
LANGS["pt"] = ["Bom, vamos começar a reunião semanal de hoje.", "O primeiro tema é o treinamento.",
               "Há um curso de apresentação em 2 de setembro, com 30 vagas.", "Já se inscreveram 22 pessoas, restam 8 vagas.",
               "Por favor enviem os nomes para a Mary até quinta-feira.", "Instalamos 8 luzes de aviso.",
               "O Kevin fará pelo menos 10 rodadas de testes em 100 unidades.", "O John responde à Lotus Tech até quarta-feira.",
               "A Lotus Tech quer 200 unidades com 6% de desconto antes de 28 de fevereiro."]
EN_ITEMS = LANGS["en_short"] + LANGS["en_long"]
NAMES_IN = ["Mary", "John", "Kevin", "David", "Tom", "Susan"]
NAMES_OUT = ["Peter", "Grace", "Clement"]
DUES = ["Thursday", "Thu", "Fri", "Wednesday", "March 15", "Mar 15", "March 15th", "15 Aug", "Aug. 15", "8/15", "February 28",
        "-", "", "next week", "2023"]
MIXED = ["Kevin 負責 10 rounds 回歸測試", "Mary 收名單 by Thursday", "預算 450,000 元 approved", "John 回覆 Lotus Tech 週三前"]
META = ["Meeting held on March 3, 2023", "Attendees: Mary, John, Kevin", "None", "- None", "N/A"]


def _mutate(draw, s):
    k = draw(st.integers(0, 5))
    if k == 1:
        s = re.sub(r"\b(January|February|March|April|August|September|October|December)\b", lambda m: m.group(1)[:3], s)
    elif k == 2:
        s = re.sub(r"\b(Monday|Tuesday|Wednesday|Thursday|Friday)\b", lambda m: m.group(1)[:3], s)
    elif k == 3:
        s = re.sub(r"\b(\d{1,2})(?:st|nd|rd|th)?\b(?!,\s*\d{4})", lambda m: m.group(0) + ", 2023", s, count=1)   # 模型多編的年份
    elif k == 4:
        s = s.rstrip(".") + "."
    return s


@st.composite
def case(draw):
    lang = draw(st.sampled_from(sorted(LANGS)))
    src = LANGS[lang]
    i = draw(st.integers(0, max(0, len(src) - 4)))
    tr = " ".join(src[i:i + draw(st.integers(3, 12))])
    items = [_mutate(draw, draw(st.sampled_from(EN_ITEMS + MIXED))) for _ in range(draw(st.integers(1, 5)))]
    if draw(st.booleans()):
        items.append(items[0])                                       # 重複條目
    decisions = [_mutate(draw, draw(st.sampled_from(EN_ITEMS))) for _ in range(draw(st.integers(0, 3)))]
    if draw(st.booleans()):
        decisions.append(draw(st.sampled_from(META)))
    rows = []
    for _ in range(draw(st.integers(0, 4))):
        act = draw(st.sampled_from(EN_ITEMS + MIXED)).rstrip(".")[:40]
        owner = draw(st.sampled_from(NAMES_IN + NAMES_OUT + ["-", ""]))
        rows.append(f"| {act} | {owner} | {draw(st.sampled_from(DUES))} |")
    md = "## 摘要\n" + "\n".join("- " + x.lstrip("- ") for x in items) + "\n\n## 決議\n" + \
         ("\n".join("- " + x.lstrip("- ") for x in decisions) or "- None") + "\n\n## 待辦\n| 事項 | 負責人 | 時間 |\n|---|---|---|\n" + "\n".join(rows)
    return md, tr


def chain(md, tr):
    """meeting_minutes._generate_minutes 外層的後處理串 (順序照 meeting_minutes.py 1669–1679 行)。"""
    from meeting_minutes import MAP_EXAMPLE_LABELS
    md = su.expand_en_month_abbr(md, tr)
    md = su.ground_todo_table(md, tr)
    md = su.fix_summary_weekdays(md, tr)   # P72 (PI5_SUMMARY_FIX_BULLET_WEEKDAY，預設關)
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
    return set(_NUM_RE.findall((s or "").replace(",", "")))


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


# ---------- 1. 冪等 ----------
# ground_todo_table 的 docstring：模型寫了、逐字稿沒講過而改成「-」的欄，再呼叫一次會被當成空欄從事項欄補
# (「| Send names to Mary by Thursd | Mary | Thursday |」逐字稿沒講 → 「- | -」→ 第二次把「by Thursd」從事項欄搬走)，
# 「兩次結果不一定相同，第二次之後就不再變」。外層串照同樣的保證測。
# (P71 fuzz 一度找到要第三次才穩定的例子，原因是截斷的星期「Thursd」被當成負責人，修好後兩次就穩定，見回歸測試)
@CFG
@given(case())
def test_chain_stable_after_second(c):
    md, tr = c
    two = chain(chain(md, tr), tr)
    assert chain(two, tr) == two, (md, tr, two)


def test_ground_two_passes_regression():
    """P71：負責人不在逐字稿＋事項尾巴有截斷的期限片段。修正前：第 1 次負責人 → -、第 2 次把「Thursd」當成負責人搬走、
    第 3 次 ground 才補上 Mary (違反 docstring 的「第二次之後不再變」)。修正後第二次之後就不變。"""
    md = ("## 摘要\n- Okay, let's start today's weekly meeting.\n\n## 決議\n- None\n\n## 待辦\n| 事項 | 負責人 | 時間 |\n|---|---|---|\n"
          "| Please send your names to Mary by Thursd | John | Thursday |")
    tr = ("El primer tema es la formación. Hay un curso de técnicas de presentación el 2 de septiembre, con 30 plazas. "
          "Ya se han inscrito 22 personas, así que quedan 8 plazas. Por favor, envíen sus nombres a Mary antes del jueves.")
    seq = [md]
    for _ in range(4):
        seq.append(su.ground_todo_table(seq[-1], tr))
    last = [x.splitlines()[-1] for x in seq[1:]]
    assert last == ["| Please send your names to Mary by Thursd | - | Thursday |"] + ["| Please send your names to Mary by Thursd | Mary | Thursday |"] * 3


@CFG
@given(case())
def test_ground_todo_table_stable_after_second(c):
    md, tr = c
    two = su.ground_todo_table(su.ground_todo_table(md, tr), tr)
    assert su.ground_todo_table(two, tr) == two, (md, tr, two)


@CFG
@given(case())
def test_chain_with_weekday_fix_on(c):
    """P72 開啟時：第二次之後不再變、不產生新的數字或負責人。"""
    md, tr = c
    old = os.environ.get("PI5_SUMMARY_FIX_BULLET_WEEKDAY")
    os.environ["PI5_SUMMARY_FIX_BULLET_WEEKDAY"] = "1"
    try:
        two = chain(chain(md, tr), tr)
        assert chain(two, tr) == two, (md, tr, two)
        assert not (nums(two) - nums(md) - nums(tr)), (md, tr, two)
    finally:
        if old is None:
            os.environ.pop("PI5_SUMMARY_FIX_BULLET_WEEKDAY", None)
        else:
            os.environ["PI5_SUMMARY_FIX_BULLET_WEEKDAY"] = old


# ---------- 2. 講過的負責人、數字不會不見 ----------
@CFG
@given(case())
def test_spoken_owner_and_numbers_kept(c):
    md, tr = c
    out = chain(md, tr)
    for o in owners(md):
        if re.fullmatch(r"[A-Z][a-z]+", o) and re.search(rf"\b{o}\b", tr):
            assert o in out, (o, md, tr, out)
    # 數字：條目與待辦的事項欄 (時間欄是整串對照逐字稿，「8/15」的 8 不等於逐字稿「8 個座位」的 8，交給 ground 的規則)
    tr_nums = nums(tr)
    # 會議資訊條目 (「Meeting held on March 3, 2023」) 由 drop_meeting_meta_bullets 依設計拿掉，不算
    body = "\n".join([l for l in md.splitlines() if l.lstrip().startswith("-") and l.lstrip("- ").strip() not in META] +
                     [l.strip().strip("|").split("|")[0] for l in md.splitlines() if l.strip().startswith("|")])
    for n in nums(body) & tr_nums:
        assert n in nums(out), (n, md, tr, out)


# ---------- 3. 不產生輸入沒有的數字、負責人 ----------
@CFG
@given(case())
def test_no_invented_numbers_or_owners(c):
    md, tr = c
    out = chain(md, tr)
    extra = nums(out) - nums(md) - nums(tr)
    assert not extra, (extra, md, tr, out)
    allowed = set(owners(md)) | set(re.findall(r"\b[A-Z][a-z]+\b", tr)) | {"-", ""}
    for o in owners(out):
        assert all(w in allowed or w in ("and", ",") for w in re.split(r"[\s,、/&]+", o) if w), (o, md, tr, out)


# ---------- assemble_long_minutes：長會議逐段重點 ----------
@st.composite
def notes(draw):
    k = draw(st.integers(1, 6))
    return [ "\n".join("- " + _mutate(draw, draw(st.sampled_from(EN_ITEMS + MIXED))).rstrip(".")
                       for _ in range(draw(st.integers(1, 4)))) for _ in range(k)]


@CFG
@given(notes())
def test_assemble_long_no_invention_and_deterministic(ns):
    out = su.assemble_long_minutes(ns)
    assert su.assemble_long_minutes(ns) == out
    joined = "\n".join(ns)
    assert not (nums(out) - nums(joined)), (ns, out)
    allowed = set(re.findall(r"\b[A-Z][a-z]+\b", joined)) | {"-", ""}
    for o in owners(out):
        assert all(w in allowed for w in re.split(r"[\s,、/&]+", o) if w), (o, ns, out)
