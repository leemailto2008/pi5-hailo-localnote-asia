"""P92：drop_unspoken_dates 的 hypothesis fuzz。素材：外語短會議 fixture (ar／es／fr／ms／ja／en) 整份當逐字稿，
條目用 en_short 和中文 3 分 fixture 的台詞 (沒有日期的) 前後夾一個插入物：講過的日期 (各種寫法)、沒講過的日期 (各種寫法、含 2 月 30 日)、
不是日期的東西 (版本號、分數、比例、時間、相對日期)。
性質 (比照 P72)：
  1. 關閉時原樣回傳；
  2. 做兩次結果相同；
  3. 只動日期詞：輸出去掉空白標點後 = 前段 + (沒拿掉的插入物) + 後段；講過的日期和不是日期的插入物整條不動；
  4. 不留殘句：條目開頭沒有標點、沒有新出現的「，，」「()」、句尾沒有剩下的介系詞。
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

ENV = "PI5_SUMMARY_DROP_UNSPOKEN_DATES"
FX = os.path.join(os.path.dirname(__file__), "..", "tools", "e2e", "fixtures")
_N = int(os.environ.get("PI5_FUZZ_EXAMPLES") or (1000 if os.environ.get("PI5_FUZZ_SLOW") else 25))
CFG = settings(max_examples=_N, deadline=None, derandomize=not os.environ.get("PI5_FUZZ_SLOW"), database=None,
               suppress_health_check=list(HealthCheck))


def _lines(name):
    with open(os.path.join(FX, f"meeting_{name}.json"), encoding="utf-8") as f:
        d = json.load(f)
    if "lines" in d:
        return [x[1] if isinstance(x, list) else x["text"] for x in d["lines"]]
    return [l["text"] for s in d["segments"] for l in s["lines"]]


SHORT = {k: " ".join(_lines(f"{k}_short")) for k in ("ar", "es", "fr", "ms", "ja", "en")}
SPOKEN = [(9, 2), (8, 15), (3, 15), (2, 28)]          # 六個短會議都講了這四天
EN_NAMES = "January February March April May June July August September October November December".split()
EN_ABBR = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
ES_NAMES = "enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre".split()
CN = "零一二三四五六七八九十"


def _cn(n):
    return CN[n] if n <= 10 else ("十" if n < 20 else CN[n // 10] + "十") + (CN[n % 10] if n % 10 else "")


def _fragments():
    out = []
    for t in _lines("en_short") + _lines("3min"):
        t = t.strip().rstrip("。.!?！？")
        if su._date_candidates(t) or re.search(r"\d+\s*月|月\s*\d|[一二三四五六七八九十]+月", t) or len(t) < 4:
            continue
        if su._DATE_PREP_BEFORE_RE.search(t) or re.search(r"[：:]\s*$", t):
            continue
        out.append(t)
    return out


FRAGS = _fragments()

# 不在任何短會議逐字稿裡的月份、日子 (月份名、數字都沒出現)：拿來造「沒講過」的日期
FREE_MONTHS = [1, 5, 6, 10, 11, 12]
FREE_DAYS = [13, 14, 16, 17, 19, 21, 23, 24, 25, 26, 27, 29]


@st.composite
def date_text(draw, m, d, zh):
    fmt = draw(st.sampled_from(["d/m/y", "dd/mm/yyyy", "ymd", "ymd/", "cjk", "cjk_y", "cjk_cn", "Mon d", "Month d", "d Month",
                                "d Month y", "Month d, y", "es", "md_ctx"]))
    y = draw(st.sampled_from(["2023", "2024"]))
    txt = {"d/m/y": f"{d}/{m}/{y}", "dd/mm/yyyy": f"{d:02d}/{m:02d}/{y}", "ymd": f"{y}-{m:02d}-{d:02d}", "ymd/": f"{y}/{m}/{d}",
           "cjk": f"{m}月{d}日", "cjk_y": f"{y}年{m}月{d}日", "cjk_cn": f"{_cn(m)}月{_cn(d)}日", "Mon d": f"{EN_ABBR[m - 1]} {d}",
           "Month d": f"{EN_NAMES[m - 1]} {d}", "d Month": f"{d} {EN_NAMES[m - 1]}", "d Month y": f"{d} {EN_NAMES[m - 1]} {y}",
           "Month d, y": f"{EN_NAMES[m - 1]} {d}, {y}", "es": f"{d} de {ES_NAMES[m - 1]}", "md_ctx": f"{d}/{m}"}[fmt]
    if fmt == "md_ctx":
        return ("於 " if zh else " on ") + txt + (" 前" if zh and draw(st.booleans()) else "")
    pre = draw(st.sampled_from(["於 ", "在 ", "預計於", ""] if zh else [" on ", " by ", " before ", " "]))
    suf = draw(st.sampled_from(["前", " 前", ""])) if zh else ""
    return pre + txt + suf


@st.composite
def insert(draw, zh):
    kind = draw(st.sampled_from(["spoken", "unspoken", "invalid", "nondate"]))
    if kind == "spoken":
        m, d = draw(st.sampled_from(SPOKEN))
        return kind, draw(date_text(m, d, zh))
    if kind == "unspoken":
        return kind, draw(date_text(draw(st.sampled_from(FREE_MONTHS)), draw(st.sampled_from(FREE_DAYS)), zh))
    if kind == "invalid":
        m, d = draw(st.sampled_from([(2, 30), (2, 31), (4, 31), (6, 31), (9, 31), (11, 31)]))
        return kind, draw(date_text(m, d, zh))
    return kind, draw(st.sampled_from(["版本 1.2.3", " v2.3/4 ", "完成 3/4 的測試", " 2/3 of the units ", " 10:30 ", "比例 3:1",
                                       "下週三", " next Friday ", " 24/7 ", " Q3 2023 ", " 6% ", " 在 50/50 的比例下 ",
                                       " Release 2.30.2023 ", " March 3-5 ", "3月3日至5日"]))


@st.composite
def bullet(draw):
    a = draw(st.sampled_from([""] + FRAGS))
    b = draw(st.sampled_from([""] + FRAGS))
    zh = bool(re.search(r"[一-鿿]", a + b)) and draw(st.booleans()) or (not (a + b) and draw(st.booleans()))
    kind, ins = draw(insert(zh))
    # 「meeting30/2/2023」「百分之九十1月13日」：黏著寫不是真的寫法 (後者分不出月份，依設計不動)
    glue1 = not (re.search(r"[A-Za-z0-9一二三四五六七八九十百千萬]$", a) and re.match(r"[A-Za-z0-9一二三四五六七八九十]", ins))
    sep1 = draw(st.sampled_from((["", "，", ", "] if zh else ["", ", "]) if glue1 else [" ", ", "])) if a else ""
    glue_ok = zh and not re.match(r"[A-Za-z0-9]", b)                  # 英文不會黏著寫「2023Okay」
    sep2 = draw(st.sampled_from(["", "，", ", ", " "] if glue_ok else [", ", " "])) if b else ""
    return a, sep1 + ins + sep2, b, kind


def _norm(s):
    return re.sub(r"[\W_]", "", s).lower()


def _md(bullets):
    return "## 摘要\n" + "\n".join("- " + x for x in bullets) + "\n\n## 待辦\n| 事項 | 負責人 | 時間 |\n|---|---|---|\n| 無 | - | - |\n\n## 決議\n- 無"


def _body(md):
    return [l[2:] for l in md.split("## 待辦")[0].splitlines() if l.startswith("- ")]


@CFG
@given(st.sampled_from(sorted(SHORT)), st.lists(bullet(), min_size=1, max_size=4))
def test_dates_properties(monkeypatch, lang, bs):
    tr = SHORT[lang]
    texts = [(a + ins + b).strip() for a, ins, b, _ in bs]
    md = _md(texts)
    monkeypatch.setenv(ENV, "0")
    assert su.drop_unspoken_dates(md, tr) is md                       # 1. 關閉時原樣
    monkeypatch.setenv(ENV, "1")
    out = su.drop_unspoken_dates(md, tr)
    assert su.drop_unspoken_dates(out, tr) == out, (md, out)          # 2. 冪等
    got = _body(out)
    gi = iter(got)
    for (a, ins, b, kind), t in zip(bs, texts):
        removed = kind in ("unspoken", "invalid")
        if removed and len(_norm(a + b)) < 2:
            continue                                                  # 只有日期的條目：整條拿掉，不比
        o = next(gi)
        if not removed:
            assert o == t, (kind, t, o)                               # 3. 講過的日期／不是日期：整條不動
            continue
        assert _norm(o) == _norm(a) + _norm(b), (kind, t, o)          # 3. 只拿掉日期片語
        assert not re.match(r"^[，,；;：:。.\s]", o), o               # 4. 開頭沒有標點
        for junk in ("，，", ",,", "()", "（）", "，。", " ,", " ."):
            assert junk not in o or junk in t, (junk, t, o)
        assert not re.search(r"(?:\b(?:on|by|before)|[於在])\s*$", o), (t, o)   # 4. 句尾沒有介系詞
    assert next(gi, None) is None


@CFG
@given(st.sampled_from(sorted(SHORT)), st.sampled_from(SPOKEN), st.data())
def test_spoken_dates_never_touched(monkeypatch, lang, md_, data):
    monkeypatch.setenv(ENV, "1")
    t = (data.draw(st.sampled_from(FRAGS)) + data.draw(date_text(*md_, data.draw(st.booleans())))).strip()
    md = _md([t])
    assert su.drop_unspoken_dates(md, SHORT[lang]) == md
