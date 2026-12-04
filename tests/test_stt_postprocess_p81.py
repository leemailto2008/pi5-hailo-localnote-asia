"""P81 fuzz 找到的 postprocess_transcript 問題 (不需要 hypothesis 的回歸測試)。"""
import pytest

from hailo_whisper import engine as eg

S = "Okay, let's start today's weekly meeting."


@pytest.mark.parametrize("k", [3, 4, 6])
def test_repeated_tail_loop_collapsed_in_one_pass(k):
    """同一句重複 k 次 (重複迴圈幻覺)：一次就收到只剩一句 (原本每次只拿最後一句，做兩次結果不同)。"""
    t = " ".join([S] * k)
    assert eg.drop_repeated_tail(t) == S
    assert eg.postprocess_transcript(t) == S
    assert eg.postprocess_transcript(eg.postprocess_transcript(t)) == eg.postprocess_transcript(t)


def test_only_trailing_repeats_dropped():
    """只從句尾往前拿：中間的句子即使跟更前面重複，後面接了新內容就不動。"""
    t = f"{S} {S} The first topic is training."
    assert eg.drop_repeated_tail(t) == t


def test_pc_real_example_unchanged():
    raw = (" which is 14 days late. Tom will confirm with the supplier and report back on Friday."
           " The next day, the supplier will be able to confirm with the supplier and report back")
    assert eg.postprocess_transcript(raw) == "which is 14 days late. Tom will confirm with the supplier and report back on Friday."


@pytest.mark.parametrize("t,want", [
    ("第二個議題是新版ERP系統上線" * 3, "第二個議題是新版ERP系統上線"),
    ("Kevin 負責 10 rounds 的回歸測試 " * 3, "Kevin 負責 10 rounds 的回歸測試"),
])
def test_cjk_phrase_repeated_three_times_one_pass(t, want):
    """_DUP_PHRASE_RE 一次只收相鄰兩份：3 份要做兩次 (P81 fuzz)。改成收到不再變。"""
    out = eg.postprocess_transcript(t)
    assert out == want and eg.postprocess_transcript(out) == out


@pytest.mark.parametrize("t", [
    "Thanks for watching the demo, everyone. Now the next topic. 字幕製作的費用是三萬元。 - - ",
    "We will review the budget for the next quarter today. 預算三萬元。，",
])
def test_english_heavy_fullwidth_punct_stable(t):
    """英文為主的句子夾中文全形標點：_ascii_punct_if_english 把「。，」換成「. ,」，第二次又被收成「.,」(P81 fuzz)。
    換成半形後句號後面的逗號是停頓雜訊，拿掉；做兩次結果相同。"""
    once = eg.postprocess_transcript(t)
    assert eg.postprocess_transcript(once) == once
    assert not once.endswith((",", ". ,", ".,")), once

@pytest.mark.parametrize("t", [
    "In 1889, when seven ships from Germany, the U.S., and Britain refused to leave the harbor.",   # FLEURS 實錄
    "Please leave the list to Wufu-ri in the week before the week,",                               # .228 即時切片句尾逗號
])
def test_ascii_comma_after_period_and_trailing_comma_kept(t):
    """PC 12-04：只拿全形換半形產生的「. ,」；緊貼的「U.S.,」與即時切片句尾逗號照留。"""
    once = eg.postprocess_transcript(t)
    assert once == t.strip() and eg.postprocess_transcript(once) == once
