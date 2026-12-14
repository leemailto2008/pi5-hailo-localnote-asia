"""日文／韓文／阿拉伯文即時切片接縫不再補中文「，」(12-14，summary_utils.live_join_sep／clean_live_segment／script_join_lang)。
例子取自 .228 ja／ko／ar_short 的 Whisper-Medium 即時稿。"""
import os
import sys
import types

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "code_dispatcher"))
sys.modules.setdefault("config", types.SimpleNamespace(WHISPER_MODEL_SIZE="small", WHISPER_DEVICE="cpu", WHISPER_COMPUTE_TYPE="int8",
                                                       DEFAULT_TTS_VOICE="zh-TW-HsiaoChenNeural", DATA_DIR="/tmp"))
import summary_utils as su  # noqa: E402


@pytest.mark.parametrize("prev, cur, lang, sep", [
    ("今日はいくつか議題があります", "最初の議題は研修です", "ja", "。"),     # 句末形 → 。
    ("台湾の", "工場", "ja", "、"),
    ("始めます。", "今日は", "ja", ""),
    ("始めます", "今日は", "auto", "。"),                                      # auto：看得出是日文
    ("네", "그럼 오늘 주간 회의를", "ko", " "),
    ("시작하겠습니다.", "오늘은", "auto", " "),
    ("اجتماعنا الأسبوعي اليوم", "لدينا عدة مواضيع", "ar", " "),
    ("اليوم", "لدينا", "auto", " "),
    ("我們開始", "今天的議題", "zh", "，"),                                    # 中文照舊
    ("我們開始", "今天的議題", "auto", "，"),
    ("Okay", "let's start", "en", ", "),
    ("Okay", "let's start", "auto", ", "),
])
def test_join_sep(prev, cur, lang, sep):
    assert su.live_join_sep(prev, cur, lang) == sep


def test_default_language_keeps_old_behaviour_for_chinese():
    assert su.live_join_sep("我們開始", "今天的議題") == "，"
    assert su.live_join_sep("好的。", "今天") == ""


@pytest.mark.parametrize("raw, lang, want", [
    ("네 - - 그럼", "ko", "네 그럼"),
    ("네, 그럼", "ko", "네, 그럼"),                                     # 韓文逗號留著 (Whisper 後處理已經不換成「，」)
    ("اليوم, لدينا", "ar", "اليوم, لدينا"),
    ("今日は - - 議題", "ja", "今日は、議題"),
    ("اليوم - - لدينا", "ar", "اليوم لدينا"),
    ("我們 - - 今天", "zh", "我們，今天"),
    ("Okay, , let's", "en", "Okay, let's"),
])
def test_clean_live_segment_sep(raw, lang, want):
    assert su.clean_live_segment(raw, lang) == want


def test_script_join_lang():
    assert su.script_join_lang("오늘은", "") == "ko"
    assert su.script_join_lang("اليوم", "auto") == "ar"
    assert su.script_join_lang("今日は議題があります", "auto") == "ja"
    assert su.script_join_lang("我們開始", "auto") == ""
    assert su.script_join_lang("오늘은", "zh") == ""          # 語系明確是別的就不看文字


# ---------- Whisper 後處理：韓文／阿拉伯字母後面的「, 」不再換成「，」(hailo_whisper.engine._pause_noise)
def test_whisper_comma_after_hangul_and_arabic_kept():
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
    from hailo_whisper.engine import postprocess_transcript as pp
    assert pp(" 네, 그럼 오늘 주간 회의를 시작하겠습니다.", "ko") == "네, 그럼 오늘 주간 회의를 시작하겠습니다."
    assert pp("حسنا, لنبدأ", "ar") == "حسنا, لنبدأ"
    assert pp("We met Kevin, then left.", "en") == "We met Kevin, then left."
    assert pp("我們, 今天", "zh") == "我們，今天"                      # 中文照舊換全形
