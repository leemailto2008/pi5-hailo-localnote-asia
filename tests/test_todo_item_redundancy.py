"""待辦事項格重複的負責人／時間 (「| 李協理週五回報交期 | 李協理 | 週五 |」) 定稿時拿掉 (12-20，summary_utils.drop_todo_item_redundancy)。"""
import importlib
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "code_dispatcher"))
import summary_utils as su  # noqa: E402

HEAD = "## 待辦\n| 事項 | 負責人 | 時間 |\n|---|---|---|\n"


def _rows(md):
    return [l for l in md.splitlines() if l.startswith("|")][2:]


def test_owner_and_time_dropped():
    md = HEAD + ("| 李協理週五回報交期 | 李協理 | 週五 |\n| 劉課長送預算表 | 劉課長 | 10/7前 |\n"
                 "| 劃定12月3日前完成報到 | 王經理 | 12月3日 |\n| 希望在3月17日前拿到樣品 | 王經理 | 3月17日前 |")
    assert _rows(su.drop_todo_item_redundancy(md)) == [
        "| 回報交期 | 李協理 | 週五 |", "| 送預算表 | 劉課長 | 10/7前 |",
        "| 劃定完成報到 | 王經理 | 12月3日 |", "| 希望拿到樣品 | 王經理 | 3月17日前 |"]


def test_kept_when_nothing_left_or_not_chinese():
    md = HEAD + ("| 王經理 | 王經理 | 週五 |\n| 週五 | 林主任 | 週五 |\n| Send names | Mary | Thursday |\n"
                 "| Mary to reply by Thursday | Mary | Thursday |\n| 回覆客戶 | 王經理 | 週五前 |\n| 確認時程 | - | - |")
    assert su.drop_todo_item_redundancy(md) == md


def test_header_and_other_sections_untouched():
    md = "## 摘要\n- 李協理週五回報交期\n\n" + HEAD + "| 李協理週五回報交期 | 李協理 | 週五 |\n\n## 決議\n- 無"
    out = su.drop_todo_item_redundancy(md)
    assert "- 李協理週五回報交期" in out and "| 回報交期 | 李協理 | 週五 |" in out and "| 事項 | 負責人 | 時間 |" in out


def test_runs_last_in_post_process():
    mm = importlib.import_module("meeting_minutes")
    md = "## 摘要\n- 供應商：替代料驗證\n\n" + HEAD + "| 李協理週五回報交期 | 李協理 | 週五 |\n\n## 決議\n- 無"
    out = mm.post_process_minutes(md, "替代料持續驗證，請李協理週五回報交期。")
    assert "| 回報交期 | 李協理 | 週五 |" in out


def test_japanese_rows_untouched():
    """日文事項 (含假名) 不動：拿掉日期會剩「までに…」「に報告」(12-20)。"""
    md = HEAD + ("| 木曜日までにメアリーさんに名前を送る | メアリー | 木曜日 |\n| 金曜日に報告 | 李協理 | 金曜日 |\n"
                 "| 3月15日までに修正版をリリース | ケビン | 3月15日 |")
    assert su.drop_todo_item_redundancy(md) == md
