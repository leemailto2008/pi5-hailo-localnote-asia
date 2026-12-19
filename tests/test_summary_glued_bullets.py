"""摘要／決議黏在同一行的「- A：x - B：y」定稿時換行 (12-20，summary_utils.split_glued_bullets；不改選哪些條目)。"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "code_dispatcher"))
import summary_utils as su  # noqa: E402


def test_split_in_summary_and_drop_empty_label():
    md = "## 摘要\n- 預算：200萬\n- 萬市活動：45 萬 - 客戶訂單：200 臺 - 教育訓練：20 人 - 公安：\n\n## 待辦\n| 事項 | 負責人 | 時間 |\n|---|---|---|\n\n## 決議\n- 無"
    out = su.split_glued_bullets(md)
    assert "- 萬市活動：45 萬\n- 客戶訂單：200 臺\n- 教育訓練：20 人\n" in out
    assert "公安：" not in out and "- 預算：200萬" in out


def test_decisions_split_and_english():
    md = "## 摘要\n- Budget: $800k - Owner: Mary\n\n## 決議\n- 設備試單：30臺 - 吳副理：週一前回覆"
    out = su.split_glued_bullets(md)
    assert "- Budget: $800k\n- Owner: Mary" in out and "- 設備試單：30臺\n- 吳副理：週一前回覆" in out


def test_not_split():
    md = ("## 摘要\n- 名額 10 - 20 人：週四前報名\n- 預算：200萬元，硬體 30 萬\n"
          "- 時程 - 很長的一段說明文字不是標籤而且超過十二個字：內容\n\n## 待辦\n| 試跑 - 王經理：週三 | 王經理 | 週三 |\n\n## 決議\n- 無")
    assert su.split_glued_bullets(md) == md


def test_split_then_dedupe_in_post_process():
    import importlib
    mm = importlib.import_module("meeting_minutes")
    md = "## 摘要\n- 客戶訂單：60臺試單\n- 萬市活動：45 萬 - 客戶訂單：60臺試單\n\n## 待辦\n| 事項 | 負責人 | 時間 |\n|---|---|---|\n\n## 決議\n- 無"
    out = mm.post_process_minutes(md, "客戶訂單六十臺試單，萬市活動四十五萬")
    assert "- 萬市活動：45 萬" in out and out.count("客戶訂單：60臺試單") == 1 and " - 客戶訂單" not in out
