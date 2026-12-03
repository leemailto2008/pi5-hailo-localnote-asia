"""P65：獨立審查 db3e79a..4530806 時找到的誤刪／誤合併 (Mac，未用真實資料驗證)。
每項都附上原 commit 的真實例子，確認修了之後原本要拿掉的照樣拿掉。"""
import pytest

import summary_utils as su
from hailo_whisper import engine as eg


# ---------- 9d30583：影片片尾字樣只在句尾 (或「by 人名」) 才拿 ----------
@pytest.mark.parametrize("text", [
    "Thanks for watching the demo, everyone. Now the next topic.",
    "Thank you for watching our product video. Any questions?",
    "字幕製作的費用是三萬元。",
    "我們這週要完成字幕製作和配音。",
    "字幕提供的格式要用SRT。",
])
def test_outro_words_in_real_speech_kept(text):
    assert eg.postprocess_transcript(text) == text


@pytest.mark.parametrize("text,want", [
    ("韌體更新字幕提供 by 沈玥", "韌體更新"),
    ("ERP系統上線字幕提供 by 餘凡", "ERP系統上線"),
    ("展覽字幕提供 沈可", "展覽"),
    ("The reported problem is Thanks for watching! Bluetooth disconnection.", "The reported problem is Bluetooth disconnection."),
    ("We will meet again next week. Thanks for watching.", "We will meet again next week."),
    ("議題討論完畢字幕君", "議題討論完畢"),
])
def test_outro_hallucinations_still_removed(text, want):
    assert eg.postprocess_transcript(text) == want


# ---------- da10906：完整句子結尾剛好是 that／is／on／in 不是截斷 ----------
@pytest.mark.parametrize("last", [
    "- David is responsible for that",          # en_short 結尾總結 (fixture 重放抓到)
    "- The new firewall must be turned on",
    "- Kevin will log in",
    "- Production on line 3 will carry on",
])
def test_complete_bullets_not_dropped(last):
    md = "## Decisions\n- Budget approved\n" + last
    assert su._drop_cut_off_final_bullet(md) == md


def test_real_truncation_still_trimmed():
    md = "## Decisions\n- 30-unit trial order agreed. John responds to"
    assert su._drop_cut_off_final_bullet(md) == "## Decisions\n- 30-unit trial order agreed."


# ---------- f50a8de：Mr.／Ms.／Dr.／月份縮寫的句點不是切點 ----------
def test_abbreviation_dot_not_cut_point():
    out = su.compact_notes("- Budget approved for Mr. Lin and Ms. Wu at 450,000 yuan for the Hsinchu exhibition booth next spring",
                           max_len=60)
    assert "Ms" not in out.split()[-1:] and not out.endswith(("Mr", "Ms"))
    out = su.compact_notes("- The fix ships Aug. 15 and Kevin owns ten rounds of regression tests on 100 units before rollout",
                           max_len=40)
    assert "15" in out or not out.endswith("Aug")


def test_sentence_dot_still_cut_point():
    out = su.compact_notes("- Firmware release fixed for March 15. David responsible for the safety refresher training and lights",
                           max_len=60)
    assert out == "- Firmware release fixed for March 15"


# ---------- 01bf9b3：同人同期限、事項字根重疊，但數字不同 → 不同的兩件事 ----------
def test_todo_rows_with_different_numbers_not_merged():
    md = ("| 事項 | 負責人 | 期限 |\n|---|---|---|\n"
          "| Install the warning lights on line 3 | David | August 15 |\n"
          "| Install the warning lights on line 5 | David | August 15 |")
    assert su._drop_same_task_rows(md) == md


def test_todo_rows_same_task_still_merged():
    md = ("| 事項 | 負責人 | 期限 |\n|---|---|---|\n"
          "| conduct 10 regression tests o | Kevin | Mar 15 |\n"
          "| conduct 10 regression tests on 100 units | Kevin | March 15 |")
    out = su._drop_same_task_rows(md)
    assert "tests o |" not in out and "on 100 units" in out


# ---------- 0b615a4：數字不同、或一邊有否定 → 不是同一件事 ----------
@pytest.mark.parametrize("a,b", [
    ("Budget for the Q3 marketing campaign approved at 500,000", "Budget for the Q4 marketing campaign approved at 300,000"),
    ("Lotus Tech requests 200 units with 6% discount", "Lotus Tech requests 500 units with 8% discount"),
    ("Safety refresher training must be completed by August 15", "Safety refresher training was postponed, not completed by August 15"),
])
def test_near_dup_keeps_different_facts(a, b):
    assert not su._en_near_dup(b, [a])


def test_near_dup_still_catches_rephrasing():
    assert su._en_near_dup("Names should be submitted to Mary by Thursday", ["Submit names to Mary by Thursday"])
