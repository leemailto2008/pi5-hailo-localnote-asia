"""待辦事項格「上線測試的部分」→「上線測試」(12-20，summary_utils.tidy_todo_topic_items；定稿才改字、不影響挑哪幾列)。"""
import importlib
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "code_dispatcher"))
import summary_utils as su  # noqa: E402

MD = ("## 摘要\n- 韌體更新：10月11日上線的部分\n\n## 待辦\n| 事項 | 負責人 | 時間 |\n|---|---|---|\n"
      "| 上線測試的部分 | 楊工程師 | 4月26日 |\n| 併單方面 | 林主任 | 週三 |\n| 回覆客戶 | 張工程師 | 週五前 |\n| 部分 | 王經理 | 週一 |\n\n## 決議\n- 無")


def test_tidy_todo_topic_items():
    out = su.tidy_todo_topic_items(MD)
    assert "| 上線測試 | 楊工程師 | 4月26日 |" in out and "| 併單 | 林主任 | 週三 |" in out
    assert "| 回覆客戶 | 張工程師 | 週五前 |" in out and "| 部分 | 王經理 | 週一 |" in out    # 只剩「部分」兩字不動
    assert "- 韌體更新：10月11日上線的部分" in out                                          # 摘要段不動
    assert "| 事項 | 負責人 | 時間 |" in out


def test_no_todo_section_or_no_change():
    assert su.tidy_todo_topic_items("## 摘要\n- 無") == "## 摘要\n- 無"
    md = "## 待辦\n| 事項 | 負責人 | 時間 |\n|---|---|---|\n| 回覆客戶 | 張工程師 | 週五前 |"
    assert su.tidy_todo_topic_items(md) == md


def test_runs_last_in_post_process():
    mm = importlib.import_module("meeting_minutes")
    out = mm.post_process_minutes(MD, "上線測試的部分請楊工程師安排，併單方面請林主任週三處理，請張工程師週五前回覆客戶")
    assert "上線測試的部分" not in out
