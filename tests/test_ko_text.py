"""韓文辨識稿標點後面補空白 (12-14，code_dispatcher/ko_text.py＋yue_colloquial.fix_for_language)。
例子取自 .228 ko_short 的 SenseVoice／Qwen3-ASR 輸出。"""
import os
import sys
import types

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "code_dispatcher"))
sys.modules.setdefault("config", types.SimpleNamespace(WHISPER_MODEL_SIZE="small", WHISPER_DEVICE="cpu", WHISPER_COMPUTE_TYPE="int8",
                                                       DEFAULT_TTS_VOICE="zh-TW-HsiaoChenNeural", DATA_DIR="/tmp"))
import ko_text  # noqa: E402
import yue_colloquial as yc  # noqa: E402


@pytest.mark.parametrize("raw, want", [
    ("시작하겠습니다.오늘은 논의할 안건이 몇 가지 있습니다.첫 번째 안건은", "시작하겠습니다. 오늘은 논의할 안건이 몇 가지 있습니다. 첫 번째 안건은"),
    ("네,그럼 오늘", "네, 그럼 오늘"),
    ("교육입니다.9월 2일에", "교육입니다. 9월 2일에"),
    ("괜찮나요?네", "괜찮나요? 네"),
])
def test_space_after_punct(raw, want):
    assert ko_text.ko_punct_space(raw) == want
    assert ko_text.ko_punct_space(want) == want


@pytest.mark.parametrize("text", ["", "버전 3.5입니다", "시작하겠습니다. 오늘은", "Kevin.Test", "我們開始。今天"])
def test_unchanged(text):
    assert ko_text.ko_punct_space(text) == text


def test_fix_for_language_routes():
    assert yc.fix_for_language("네,그럼", "ko") == "네, 그럼"
    assert yc.fix_for_language("네,그럼", "auto") == "네, 그럼"      # auto：有諺文
    assert yc.fix_for_language("네,그럼", "ja") == "네,그럼"
    assert yc.fix_for_language("我們開始。今天", "auto") == "我們開始。今天"
