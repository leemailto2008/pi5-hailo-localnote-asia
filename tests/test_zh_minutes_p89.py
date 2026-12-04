"""P89 fuzz 找到的中文待辦表問題 (不需要 hypothesis 的回歸測試)。
_drop_same_task_rows 的中文去重只看事項有沒有「兩個以上相連的字相同」，沒看數字：帶數字、比較完整的那列被刪掉。
修法只對準這個模式 (要被刪的那列有另一列沒有的數字 → 不同的事，不刪)；原本該刪的照刪 (品質事件 6：每個修法 3 個以上不該動的例子)。"""
import pytest

import summary_utils as su

H = "## 待辦\n| 事項 | 負責人 | 時間 |\n|---|---|---|\n"


def _rows(md):
    return [l for l in su._drop_same_task_rows(md).splitlines() if l.startswith("| ") and "事項" not in l]


# ---------- 要救回的真話 ----------
@pytest.mark.parametrize("a,b", [
    # fuzz 最小反例：沒期限、比較完整、帶數字 3 的列被同人另一列 (截斷、有期限) 擠掉
    ("| 人力的部分要再增加3 | 位工程師 | - |", "| 人力的部 | 位工程師 | 週二 |"),
    # 國字數字也算 (模型照抄逐字稿)
    ("| 人力要再增加三位工程師 | 王經理 | - |", "| 人力規劃 | 王經理 | 週五 |"),
    # 同人同期限、數量不同的兩件事 (「0台」兩字相連相同就被當成同一件)
    ("| 交貨120台樣品 | 張工程師 | 1月3日 |", "| 交貨3,000台 | 張工程師 | 1月3日 |"),
    ("| 預算抓8萬元 | 吳副理 | 9月2日 |", "| 預算表送財務部 | 吳副理 | 9月2日 |"),
])
def test_row_with_own_numbers_kept(a, b):
    # 有數字的那列放在後面 (同期限時刪後面那列)
    out = _rows(H + b + "\n" + a)
    assert a in out and b in out, out


# ---------- 原本該刪的照刪 (不該動的行為) ----------
@pytest.mark.parametrize("dup,keep", [
    # docstring 原例：沒期限的列、事項三個字相連相同 → 刪沒期限的
    ("| 送預算表 | 劉課長 | - |", "| 劉課長送預算表 | 劉課長 | 10月7日前 |"),
    # docstring 原例：同期限、事項兩個字相連相同 → 留第一列
    ("| 面試：劉課長主持 | 劉課長 | 8月26日前 |", "| 主持面試 | 劉課長 | 8月26日 |"),
    # 截斷的列數字是另一列的子集 → 照刪
    ("| 試跑100台 | 李協理 | - |", "| 上線前在100台設備上試跑三天 | 李協理 | 10月11日 |"),
    # 沒期限、沒有數字的列 → 照刪
    ("| 提出改善 | 許經理 | - |", "| 許經理會在5月25日前提出改善報告 | 許經理 | 5月25日前 |"),
])
def test_same_task_still_dropped(dup, keep):
    rows = [keep, dup] if "面試：" in dup else [dup, keep]
    out = _rows(H + "\n".join(rows))
    assert keep in out and dup not in out, out


def test_topic_ordinal_is_not_a_fact_number():
    """「第312個議題」的 312 是議題序號，不是事實數字：不因此把同一件事當成兩件 (P89 重放：保留了一堆帶議題序號的雜訊列)。"""
    out = _rows(H + "| 第312個議題是出差安排 | 劉課長 | - |\n| 出差安排報告 | 劉課長 | 5月14日 |")
    assert out == ["| 出差安排報告 | 劉課長 | 5月14日 |"], out


def test_same_due_rows_without_numbers_still_merged():
    """數字保護只看數字：同期限、沒有數字的兩列照舊只留第一列 (「預算抓8萬元」在前時「預算表送財務部」照舊被併掉——
    殘留風險，寫在 P89 報告，不在這次修法範圍)。"""
    out = _rows(H + "| 預算抓8萬元 | 吳副理 | 9月2日 |\n| 預算表送財務部 | 吳副理 | 9月2日 |")
    assert out == ["| 預算抓8萬元 | 吳副理 | 9月2日 |"]


def test_ground_keeps_numbered_row_end_to_end():
    tr = "第六十四個議題是預算。人力的部分要再增加三位工程師。請各部門在週二前把名單交給蔡組長。"
    md = ("## 摘要\n- 預算\n\n" + H + "| 人力的部分要再增加3 | 位工程師 | - |\n| 人力的部 | 位工程師 | 週二 |\n\n## 決議\n- 無")
    out = su.ground_todo_table(md, tr)
    assert "人力的部分要再增加3" in out, out


# ---------- ground_todo_table：「上週三樓」「上週二號倉庫」不算講過「週三」「週二」 ----------
def _due(tr, due="週三"):
    md = "## 摘要\n- x\n\n" + H + f"| 複訓 | 劉課長 | {due} |\n\n## 決議\n- 無"
    out = su.ground_todo_table(md, "劉課長負責。" + tr)
    return [l for l in out.splitlines() if l.startswith("| 複訓")][0].split("|")[3].strip()


@pytest.mark.parametrize("tr,due", [
    ("上週三樓產線發生一起小事故。", "週三"),                   # 上週＋三樓
    ("上週二號倉庫發生一起小事故。", "週二"),                   # 上週＋二號倉庫 (fixture 原句)
    ("上週五位同仁參加訓練。", "週五前"),                       # 上週＋五位
    ("上週三台機器故障。", "週三"),                             # 上週＋三台 (後面不是地名)
    ("上週三人請假。", "週三"),                                 # 上週＋三人
])
def test_weekday_due_not_grounded_by_floor_or_count(tr, due):
    assert _due(tr, due) == "-"


@pytest.mark.parametrize("tr,due", [                                # 不該動的真話：照舊算講過
    ("請在週三前完成複訓。", "週三"),
    ("週三下午開會討論。", "週三"),
    ("下週三再確認一次。", "週三"),
    ("週三、週四都可以。", "週三"),
    ("星期五3人出席。", "星期五"),
    ("上週三樓產線出事，請在週三前完成複訓。", "週三前"),       # 別處真的講了週三
    ("週五台北的客戶來訪。", "週五"),                             # 台北／台中／台南是地名，不是「五台」
    ("週三台中廠開會。", "週三"),
    ("週三人資部面試。", "週三"),                                 # 人資／人事不是「三人」
])
def test_weekday_due_still_grounded(tr, due):
    assert _due(tr, due) == due


# ---------- clean_summary_markdown：點數上限截掉後面的條目，露出的新最後一條在第二次被當成截斷拿掉 ----------
# (P89 慢速 fuzz seed 4 在 test_fuzz_summary 找到；5996fb6 就有)。修法只在「上限截掉了最後那段的條目」時，對結果再做一次同一個截斷檢查。
_HEAD = "## 摘要\n- 預算表送財務部\n\n## 待辦\n| 事項 | 負責人 | 時間 |\n|---|---|---|\n| 交名單 | 黃專員 | 週四前 |\n\n## 決議\n"


@pytest.mark.parametrize("dec", [
    ["22% norm, 22% norm", "22% norm，22% norm。", "22% norm，22% norm", "教育訓練：吳副理1"],     # fuzz 最小反例
    ["許經理5月25日前完成報告", "預算通過", "許經理5月25日前", "名單週四前交"],
])
def test_clean_idempotent_when_limit_exposes_prefix_line(dec):
    md = _HEAD + "\n".join("- " + d for d in dec)
    once = su.clean_summary_markdown(md)
    assert su.clean_summary_markdown(once) == once, once


@pytest.mark.parametrize("dec,keep", [
    # 沒被上限截：在中間的前綴條目照留 (只看最後一條)
    (["許經理5月25日前", "許經理5月25日前完成報告", "預算通過"], 3),
    # 被上限截，但露出的最後一條不是前面條目的前綴：照留 3 條
    (["許經理5月25日前完成報告", "預算通過", "名單週四前交", "教育訓練延後"], 3),
    # 露出的最後一條是「摘要」條目的前綴 (別段)：照留 (N10)
    (["名單週四前交", "教育訓練延後", "預算表送", "工安複訓"], 3),
])
def test_clean_limit_keeps_true_items(dec, keep):
    md = _HEAD + "\n".join("- " + d for d in dec)
    out = su.clean_summary_markdown(md)
    got = [l[2:] for l in out.split("## 決議")[1].splitlines() if l.startswith("- ")]
    assert got == dec[:keep], got


def test_clean_summary_limit_not_final_section_unchanged():
    """摘要被截到 5 條、第 5 條是前面的前綴，但後面還有決議段：照留 (不是最後一行)。"""
    s = ["預算通過三十萬", "名單週四前交", "教育訓練延後", "工安複訓", "預算通過", "多的一條"]
    md = "## 摘要\n" + "\n".join("- " + x for x in s) + "\n\n## 決議\n- 無"
    out = su.clean_summary_markdown(md)
    assert [l[2:] for l in out.split("## 決議")[0].splitlines() if l.startswith("- ")] == s[:5], out


def test_weekday_misheard_ceng_still_counts():
    """PC 12-04 .228 實錄：「週一前」被聽成「週一層」，期限「週一前」照算講過 (層不在排除字裡)。"""
    tr = "剩12個，請各部門在週一層把名單交給於助理。"
    md = "## 待辦\n| 事項 | 負責人 | 時間 |\n|---|---|---|\n| 交名單 | 於助理 | 週一前 |"
    assert "| 週一前 |" in su.ground_todo_table(md, tr)
