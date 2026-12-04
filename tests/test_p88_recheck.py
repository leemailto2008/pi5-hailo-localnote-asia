"""P88 (重跑慢速 fuzz 時找到的既有問題，非 8d798a9 造成)。"""
import pytest

import summary_utils as su
from hailo_whisper import engine as eg


# ---------- 1. 純英文 (沒有中日韓字) 的逗號插入語被當成「中文裡的英文碎片」刪掉 and／the／as／in ----------
@pytest.mark.parametrize("t", [
    "We need several items, e.g., cables and adapters, i.e., the usual stuff.",
    "Please send it to Mr. Lin, the new manager, by Friday.",
    "John, the sales lead, will reply by Wednesday.",
    "Kevin, as usual, owns the testing.",
    "The budget, in total, is 450,000 dollars.",
])
def test_pure_english_comma_phrase_words_kept(t):
    out = eg.postprocess_transcript(t)
    assert out == t and eg.postprocess_transcript(out) == out


@pytest.mark.parametrize("t,want", [
    ("好的the budget，我們開始", "好的 budget，我們開始"),     # 中文裡的英文碎片照舊處理 (P2)
])
def test_latin_fragment_in_cjk_still_cleaned(t, want):
    assert eg._fix_latin_in_cjk(t).replace("  ", " ") == eg._fix_latin_in_cjk(t)
    assert "the" not in eg._fix_latin_in_cjk(t)


# ---------- 2. 同人一列沒期限、另一列有期限，只共用一個字根就刪沒期限那列：數字不同的不刪 ----------
H = "## 待辦\n| 事項 | 負責人 | 時間 |\n|---|---|---|\n"


def test_no_due_row_with_own_number_kept():
    md = H + "| I suggest we sign a trial order of 30 un | Mary | - |\n| The fourth topic is the customer order | Mary | Thursday |"
    out = su._drop_same_task_rows(md)
    assert "30 un" in out


def test_no_due_row_same_task_still_dropped():
    # c8cf7b6 en_short 的原例照刪
    md = H + "| owns the testing | Kevin | - |\n| Run firmware tests on 100 units for 3 days | Kevin | March 15 |"
    assert "owns the testing" not in su._drop_same_task_rows(md)
    md = H + "| Run tests on 100 units | Kevin | - |\n| Run firmware tests on 100 units for 3 days | Kevin | March 15 |"
    assert "| Run tests on 100 units | Kevin | - |" not in su._drop_same_task_rows(md)
