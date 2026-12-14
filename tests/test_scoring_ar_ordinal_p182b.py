"""P182b（2026-12-13 localnote@mac）：scoring.ar_wer_norm 的阿拉伯文序數修正 (序數十幾／幾十幾 → 數字)，直接測 scoring。
- 換對：「الخامس عشر」→15、「الثامن والعشرين」→28 等；ar_wer_norm 和 lang_num_norm("ar") 都測。
- 不改壞：單獨序數、基數組合、百分比、數字寫法都和修正前相同 (期望值用修正前的公式 ar_text_norm(ar_num_norm(ar_text_norm(x))) 算，不呼叫新函式)。
- 冪等；只動 ar 路徑 (ar_num_norm、cer_num(lang="ar")、其他語系的 lang_num_norm 不變，期望值是 581732c 版跑出來的)。
- wer_num 端到端：參考稿用數字、辨識稿用序數詞，修正後對上。
已知限制：前面接「و」的「والثامن والعشرين」不處理 (現狀)。未用真實資料驗證／未在 Windows／Pi 驗證 (真實資料的結果在 P182 報告)。
"""
import pytest

import scoring


@pytest.fixture(autouse=True)
def _clear_pi5_env(monkeypatch):
    import os
    for k in [k for k in os.environ if k.startswith("PI5_")]:
        monkeypatch.delenv(k)


def _old(text):
    """修正前的 ar_wer_norm (P154/P153 的兩個函式照舊)。"""
    return scoring.ar_text_norm(scoring.ar_num_norm(scoring.ar_text_norm(text)))


FIXED = [
    ("الخامس عشر", "15"), ("الحادي عشر", "11"), ("الثالث عشر", "13"), ("التاسع عشر", "19"),
    ("الخامسة عشرة", "15"),                                   # 陰性
    ("الثامن والعشرين", "28"), ("الثالث والثلاثين", "33"), ("الحادي والثلاثين", "31"), ("الثاني والعشرين", "22"),
    ("في الخامس عشر من مارس", "في 15 مارس"),        # P182c：數字和月份中間的 من 也拿掉 (原本 "في 15 من مارس")
]


@pytest.mark.parametrize("text,exp", FIXED, ids=lambda x: x[:12])
def test_ordinals_become_digits(text, exp):
    assert scoring.ar_wer_norm(text) == exp
    assert scoring.lang_num_norm("ar")(text) == exp
    assert scoring.lang_num_norm("AR")(text) == exp


def test_old_version_got_ordinal_wrong():
    assert _old("الخامس عشر") == "الخامس 10"        # 修正前：值錯 (這就是修的點)


UNCHANGED = [
    "الموضوع الثالث", "الطابق الاول", "الموضوع الرابع هو طلب العميل",                 # 單獨序數不動
    "خمسة عشر", "ثلاثة عشر", "ثلاثة وعشرين", "ثلاثين", "ثمانية", "عشر جولات", "احد عشر", "اثنا عشر",    # 基數組合
    "خصما بنسبة 6 بالمئة", "6%", "100 وحدة", "الف وخمسمئة", "ثلاثة آلاف", "٣ ايام",
    "حسنا لنبدأ اجتماعنا الأسبوعي اليوم", "", "   ",
]


@pytest.mark.parametrize("text", UNCHANGED, ids=lambda x: x[:12] or "empty")
def test_what_was_right_is_not_changed(text):
    assert scoring.ar_wer_norm(text) == _old(text)


def test_known_limit_prefixed_waw_unchanged():
    """前面接「و」的序數 (والثامن والعشرين) 照現狀不處理：已知限制，不是目標行為。"""
    assert scoring.ar_wer_norm("والثامن والعشرين") == "والثامن والعشرين" == _old("والثامن والعشرين")


@pytest.mark.parametrize("text", [t for t, _ in FIXED] + ["خمسة عشر 6%", "الخامس عشر 6% والثامن والعشرين", "٣ ايام"], ids=lambda x: x[:12])
def test_idempotent(text):
    once = scoring.ar_wer_norm(text)
    assert scoring.ar_wer_norm(once) == once


def test_ar_num_norm_output_unchanged():
    assert scoring.ar_num_norm("ثلاثة عشر الخامس عشر") == "13 الخامس 10"      # 581732c 的輸出
    assert scoring.ar_num_norm("الخامس عشر") == "الخامس 10"                    # ar_num_norm 本身不做序數


def test_cer_num_ar_unchanged():
    pytest.importorskip("cn2an")
    assert scoring.cer_num("الخامس عشر من مارس", "15 من مارس", lang="ar") == 0.6      # 581732c 的值 ("ar" 不在 CER_NUM_LANGS)


@pytest.mark.parametrize("lang,text,exp", [
    ("en", "On March 15th we paid twenty five dollars, 3rd item", "on march 15 we paid 25, 3 item"),
    ("es", "el quince de marzo pagamos veinte euros", "el 15 de marzo pagamos 20 euros"),
    ("fr", "le quinze mars nous avons payé vingt-cinq euros", "le 15 mars nous avons payé 25 euros"),
    ("ko", "3월 15일에 이십오 달러", "3월 15일에 25 달러"),
])
def test_other_languages_unchanged(lang, text, exp):
    assert scoring.lang_num_norm(lang)(text) == exp         # 期望值是 581732c 版跑出來的


def test_wer_num_digit_ref_ordinal_hyp_matches():
    pytest.importorskip("rapidfuzz")
    import stage_cer
    ref, hyp = "قررنا في 15 مارس", "قررنا في الخامس عشر مارس"
    assert stage_cer.wer_num(ref, hyp, spaced=True, lang="ar") == 0
    ref2, hyp2 = "الاجتماع يوم 28 فبراير", "الاجتماع يوم الثامن والعشرين فبراير"
    assert stage_cer.wer_num(ref2, hyp2, spaced=True, lang="ar") == 0


def test_wer_num_wrong_number_still_counts():
    pytest.importorskip("rapidfuzz")
    import stage_cer
    assert stage_cer.wer_num("قررنا في 16 مارس", "قررنا في الخامس عشر مارس", spaced=True, lang="ar") > 0
