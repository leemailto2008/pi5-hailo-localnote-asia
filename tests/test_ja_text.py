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
