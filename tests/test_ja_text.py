"""日文辨識稿拿掉字之間的空白 (12-14，code_dispatcher/ja_text.py＋yue_colloquial.fix_for_language)。
例子取自 .228 ja_short 的 SenseVoice／Whisper-Medium 輸出。"""
import os
import sys
import types

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "code_dispatcher"))
sys.modules.setdefault("config", types.SimpleNamespace(WHISPER_MODEL_SIZE="small", WHISPER_DEVICE="cpu", WHISPER_COMPUTE_TYPE="int8",
                                                       DEFAULT_TTS_VOICE="zh-TW-HsiaoChenNeural", DATA_DIR="/tmp"))
import ja_text  # noqa: E402
import yue_colloquial as yc  # noqa: E402


@pytest.mark.parametrize("raw, want", [
    ("今日はいく つか 議題が あります。最初 の 議題 は 研修 です。", "今日はいくつか議題があります。最初の議題は研修です。"),
    ("始めます 今日は", "始めます。今日は"),                                  # 句末形後面的空白＝句界
    ("けが人はいませんでした 警告と箱設置しました", "けが人はいませんでした。警告と箱設置しました"),
    ("9月2日 に プレゼンテーション スキル", "9月2日にプレゼンテーションスキル"),
    ("定員は 30 名です", "定員は30名です"),
    ("それ で は、今日 の 習辞 ミーティング を 始め ます。", "それでは、今日の習辞ミーティングを始めます。"),
])
def test_despace(raw, want):
    assert ja_text.ja_despace(raw) == want
    assert ja_text.ja_despace(want) == want


@pytest.mark.parametrize("text", [
    "", "iPhone 15を買います", "2 3台", "Lotus Tech は", "We met Kevin, then left.",
])
def test_latin_and_digit_spaces_kept(text):
    assert ja_text.ja_despace(text) == text          # 英文字旁邊、數字和數字之間的空白不動


def test_fix_for_language_routes():
    t = "今日はいく つか 議題が あります。"
    assert yc.fix_for_language(t, "ja") == "今日はいくつか議題があります。"
    assert yc.fix_for_language(t, "auto") == "今日はいくつか議題があります。"   # 看得出是日文
    assert yc.fix_for_language("我們 今天 開會", "auto") == "我們 今天 開會"      # 中文不動
    assert yc.fix_for_language("我們 今天 開會", "zh") == "我們 今天 開會"
    for lang in ("en", "ko", "fr", "es", "ar"):
        assert yc.fix_for_language(t, lang) == t


# ---------- 紀要的母帶保底那條 (12-15 fallback-jako)
def test_minutes_master_fallback_fixes_ja_ko():
    """即時切片為空、改用整段母帶轉錄時也要套日文去空白／韓文標點空白 (即時那條重做結果不變)。"""
    import os
    src = open(os.path.join(os.path.dirname(__file__), "..", "code_dispatcher", "meeting_minutes.py"), encoding="utf-8").read()
    i_master = src.index('transcript = fix_meeting_terms((master_res or "")')
    i_fix = src.index('            elif asr_lang in ("ja", "ko"):\n', i_master)
    i_cancel = src.index("Transcribe aborted by cancellation token.", i_master)
    assert i_master < i_fix < i_cancel
    assert "transcript = yue_colloquial_fix_for_language(transcript, asr_lang)" in src[i_fix:i_cancel]


def test_ja_fix_noop_after_live_tidy():
    """即時切片已經換過的日文，經過送紀要前的整理再換一次，結果不變 (PC 已存 ja e2e 10 份也逐份不變)。"""
    import meeting_minutes as mm
    import summary_utils as su
    from yue_colloquial import fix_for_language
    live = fix_for_language("本日 は 3 階 の 会議 です 次に 進み ましょう。品質 や サービス が 大事です", "ja")
    base = mm.fix_meeting_terms(su.tidy_live_transcript(live))
    assert fix_for_language(base, "ja") == base
