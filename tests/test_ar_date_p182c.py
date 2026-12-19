"""P182c (12-14)：阿拉伯文日期「الثاني من سبتمبر」對參考稿「2 سبتمبر」(scoring.ar_wer_norm)。
例子取自 .228 ar_short 的 Whisper-Medium 輸出 (70 場有 56 場寫成序數＋من＋月份)。"""
import os
import sys

import pytest

sys.path[:0] = [os.path.join(os.path.dirname(__file__), "..", "tools", "e2e"),
                os.path.join(os.path.dirname(__file__), "..", "code_dispatcher")]

import scoring  # noqa: E402


@pytest.mark.parametrize("raw, want", [
    ("هناك دورة يوم الثاني من سبتمبر", "هناك دوره يوم 2 سبتمبر"),
    ("الأول من يناير", "1 يناير"),
    ("العاشر أكتوبر", "10 اكتوبر"),
    ("قبل الخامس عشر من أغسطس", "قبل 15 اغسطس"),
    ("الثامن والعشرين من فبراير", "28 فبراير"),
    ("في 15 من مارس", "في 15 مارس"),
])
def test_date_forms(raw, want):
    assert scoring.ar_wer_norm(raw) == want


@pytest.mark.parametrize("text, want", [
    ("يوم 2 سبتمبر", "يوم 2 سبتمبر"),
    ("الطابق الثاني من المبنى", "الطابق الثاني من المبني"),   # 不是月份：序數不換
    ("10 من المشاركين", "10 من المشاركين"),                   # 數字後面不是月份：من 留著
])
def test_non_dates_unchanged(text, want):
    assert scoring.ar_wer_norm(text) == want


def test_wer_num_equal_after_norm():
    pytest.importorskip("rapidfuzz")   # stage_cer.wer_num 用 rapidfuzz；Mac venv 沒裝 (12-19 Mac 基準唯一的 F)
    import stage_cer
    ref = "هناك دورة في مهارات العرض يوم 2 سبتمبر"
    hyp = "هناك دورة في مهارات العرض يوم الثاني من سبتمبر"
    assert stage_cer.wer_num(ref, hyp, True, lang="ar") == 0.0
