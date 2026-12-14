"""12-14：評分的數字統一加 billion (英文 en_num_norm) 與 مليار (阿拉伯文 ar_num_norm)。
紀要數字稽核 (.cc_scratch/verify/minutes_num_audit.py) 發現「11 billion」對法文「11 milliards」(已換成 11000000000) 對不上。"""
import os
import sys

sys.path[:0] = [os.path.join(os.path.dirname(__file__), "..", "tools", "e2e"),
                os.path.join(os.path.dirname(__file__), "..", "code_dispatcher")]
import scoring  # noqa: E402


def test_en_billion():
    assert scoring.en_num_norm("11 billion profit") == "11000000000 profit"
    assert scoring.en_num_norm("12 million") == "12000000"          # 原本就有
    assert scoring.en_num_norm("a billion people") == "a billion people"   # 沒有數字不動


def test_ar_billion():
    assert scoring.ar_num_norm("11 مليار") == "11000000000"
    assert scoring.ar_num_norm("2.5 مليون") == "2500000"           # 原本就有
    assert scoring.ar_num_norm("3 الاف") == "3000"


def test_fr_and_en_billion_agree():
    assert scoring.lang_num_norm("fr")("11 milliards") == scoring.en_num_norm("11 billion")
