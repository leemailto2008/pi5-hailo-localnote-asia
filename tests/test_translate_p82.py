"""P82 fuzz 找到的 transcript_translate 問題 (不需要 hypothesis 的回歸測試)。"""
import pytest

import transcript_translate as tt


@pytest.mark.parametrize("s", ["週三1台要確認", "週三10台", "星期五3人出席", "周二5場", "禮拜一2人", "礼拜四8台", "下週三1台"])
def test_weekday_then_digit_not_mixed_number(s):
    """「週三1台」是星期三＋1 台，不是混寫的「三1」＝31 台 (原本送模型與逐字稿都變成「週31台」)。"""
    assert tt.fix_mixed_numbers(s) == s
    assert tt.prepare_source(s, "en") == s


@pytest.mark.parametrize("s,want", [
    ("加裝十0只警示燈", "加裝10只警示燈"), ("二十5人", "25人"), ("第1三個議題", "第13個議題"), ("第一7二個", "第172個"),
    ("週三前完成二十5台", "週三前完成25台"),
])
def test_mixed_numbers_still_fixed(s, want):
    assert tt.fix_mixed_numbers(s) == want


def test_postfix_keeps_quantity_after_weekday():
    src = "請蔡組長週三1台要確認"
    assert tt.numbers_ok(tt.prepare_source(src, "en"), "Team Lead Cai: confirm 1 unit on Wednesday")
