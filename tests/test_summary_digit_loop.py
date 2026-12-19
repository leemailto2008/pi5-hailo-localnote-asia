"""紀要生成迴圈寫滿同一個數字 (11-19 法文紀要「- : 1. 1000…0」)：clean_summary_markdown 整條拿掉 (12-20)。"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "code_dispatcher"))
import summary_utils as su  # noqa: E402


def test_digit_loop_item_dropped():
    md = "## 摘要\n- 25% pour le diesel\n- : 1. 1" + "0" * 114 + "\n## 決議\n- 無"
    out = su.clean_summary_markdown(md)
    assert "0000000000" not in out and "25% pour le diesel" in out


def test_digit_loop_table_row_dropped():
    md = "## 待辦\n| 事項 | 負責人 | 期限 |\n|---|---|---|\n| 試跑 | 王經理 | 1" + "0" * 30 + " |\n| 回覆客戶 | 林主任 | 週三 |"
    out = su.clean_summary_markdown(md)
    assert "000000" not in out and "回覆客戶" in out


def test_digit_loop_dropped_in_long_minutes():
    """長會議逐段重點 (沒有「## 」) 走 assemble_long_minutes，不經過 clean_summary_markdown (11-19 那份就是這條路)。"""
    notes = ["- 25% pour l'essence, 25% pour le diesel\n- : 1. 1" + "0" * 114,
             "- Budget de 105 000 hectares"]
    out = su.assemble_long_minutes(notes, body_todos=[], tail_lines=0)
    assert "0000000000" not in out and "25% pour le diesel" in out and "105 000" in out


def test_real_large_numbers_kept():
    md = ("## 摘要\n- 預算 1,000,000,000,000 元\n- 營收 100000000000 元\n- 序號 12345678901234567890123\n"
          "- 1 trillion = 1000000000000\n## 決議\n- 無")
    out = su.clean_summary_markdown(md)
    for keep in ("1,000,000,000,000", "100000000000", "12345678901234567890123", "1000000000000"):
        assert keep in out
