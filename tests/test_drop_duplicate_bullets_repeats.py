"""summary_utils.drop_duplicate_bullets：同一條重複兩次以上也要拿乾淨（2026-11-23 localnote@mac，S18 fuzz 找到）。
原本 removed 記的是「行的文字」：第一次遇到就刪（刪的是第一條，不是 docstring 說的後面那條），之後同樣文字的行全部保留。
hypothesis 最小化：決議三條「- 吳副理」→ 第一次留 2 條、第二次才剩 1 條（不冪等）。
"""
import pytest

import summary_utils as su

HEAD = "# 會議紀要\n\n## 摘要\n{s}\n## 決議\n{d}\n## 待辦\n| 事項 | 負責人 | 期限 |\n|---|---|---|\n"


def _md(summary, decisions):
    return HEAD.format(s="\n".join(summary), d="\n".join(decisions))


def test_three_identical_decisions_keep_one():
    out = su.drop_duplicate_bullets(_md([], ["- 吳副理", "- 吳副理", "- 吳副理"]))
    assert out == _md([], ["- 吳副理"])
    assert su.drop_duplicate_bullets(out) == out


def test_summary_item_repeated_twice_in_decisions():
    out = su.drop_duplicate_bullets(_md(["- 預算追加200萬元"], ["- 預算追加 200萬元。", "- 預算追加200萬元", "- 替代料持續驗證"]))
    assert out == _md(["- 預算追加200萬元"], ["- 替代料持續驗證"])


def test_keeps_first_drops_later():
    out = su.drop_duplicate_bullets(_md(["- A 項", "- B 項", "- A 項"], []))
    assert out == _md(["- A 項", "- B 項"], [])


def test_section_not_emptied():
    md = _md(["- 預算追加200萬元"], ["- 預算追加200萬元", "- 預算追加200萬元"])
    out = su.drop_duplicate_bullets(md)
    assert out == md                                   # 決議全是摘要的重複：該段保留（docstring）


def test_placeholder_never_dropped():
    """佔位「無」不會讓段落變空：每段至少留一條 (12-20 起同一段裡重複的「無」收成一條)。"""
    md = _md(["- 無"], ["- 無", "- 無"])
    assert su.drop_duplicate_bullets(md) == _md(["- 無"], ["- 無"])


def test_repeated_placeholder_in_same_section_collapsed():
    """同一段裡重複的「- 無」只留一條 (12-20 ko_short 決議段三條)；跨段各自的「無」照舊保留。"""
    import summary_utils as su2
    md = "## 摘要\n- 教育：22人\n\n## 決議\n- 無\n- 無\n- 無"
    assert su2.drop_duplicate_bullets(md) == "## 摘要\n- 教育：22人\n\n## 決議\n- 無"
    md2 = "## 摘要\n- 無\n\n## 決議\n- 無"
    assert su2.drop_duplicate_bullets(md2) == md2


# ---- 12-21 Mac P228 低2／R6：各種佔位寫法 (英／日／韓／中) ----

@pytest.mark.parametrize("phs", [["None", "N/A", "None."], ["なし", "特になし"], ["없음", "해당 없음"], ["無", "（無）", "無。"]],
                         ids=["en", "ja", "ko", "zh"])
def test_mixed_placeholders_same_section_keep_first(phs):
    md = "## 摘要\n- " + phs[0] + "\n\n## 決議\n" + "".join(f"- {p}\n" for p in phs)
    out = su.drop_duplicate_bullets(md)
    assert out == "## 摘要\n- " + phs[0] + "\n\n## 決議\n- " + phs[0] + "\n"


@pytest.mark.parametrize("real", ["なしで進める方針", "없음을 확인했습니다", "None of the vendors replied", "無線網路改善"],
                         ids=["ja", "ko", "en", "zh"])
def test_real_items_starting_with_placeholder_words_untouched(real):
    """「なしで…」「없음을…」「None of…」「無線…」是真條目：不當佔位。"""
    md = f"## 決議\n- {real}\n- 王經理負責報價\n"
    assert su.drop_duplicate_bullets(md) == md
    assert su.drop_placeholder_items(md) == md


@pytest.mark.parametrize("ph", ["なし", "特になし", "없음", "None"], ids=["ja", "ja_toku", "ko", "en"])
def test_placeholder_between_real_items_dropped(ph):
    md = f"## 決議\n- 李課長負責交期\n- {ph}\n- 張主任負責驗收\n"
    assert su.drop_placeholder_items(md) == "## 決議\n- 李課長負責交期\n- 張主任負責驗收\n"
