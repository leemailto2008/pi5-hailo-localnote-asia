"""P145 方案 b (原型)：高精度稿另外指定 SenseVoice 不支援的語系、引擎會落到 SenseVoice 時，設定直接擋 (400)。"""
import sys
import types

import pytest

sys.modules.setdefault("config", types.SimpleNamespace(WHISPER_MODEL_SIZE="small", WHISPER_DEVICE="cpu", WHISPER_COMPUTE_TYPE="int8",
                                                       DEFAULT_TTS_VOICE="zh-TW-HsiaoChenNeural", DATA_DIR="/nonexistent-p145b"))
import refine_transcript as rt  # noqa: E402

UNSUPPORTED = ("fr", "es", "ms", "ar", "pt", "it", "de")
SUPPORTED = ("auto", "zh", "yue", "en", "ja", "ko")


@pytest.mark.parametrize("lang", UNSUPPORTED)
@pytest.mark.parametrize("engine", ["sensevoice", "whisper"])
def test_blocks_sensevoice_path_for_unsupported_language(engine, lang):
    msg = rt.refine_combo_problem(engine, lang)
    assert msg and "Qwen3-ASR" in msg and "同錄音時" in msg


@pytest.mark.parametrize("lang", UNSUPPORTED)
@pytest.mark.parametrize("engine", ["qwen06", "qwen17"])
def test_qwen_is_allowed(engine, lang):
    assert rt.refine_combo_problem(engine, lang) is None


@pytest.mark.parametrize("lang", SUPPORTED)
@pytest.mark.parametrize("engine", rt.REFINE_ASR_CHOICES)
def test_supported_language_never_blocked(engine, lang):
    assert rt.refine_combo_problem(engine, lang) is None


@pytest.mark.parametrize("engine", rt.REFINE_ASR_CHOICES)
def test_follow_never_blocked(engine):
    assert rt.refine_combo_problem(engine, rt.REFINE_LANG_FOLLOW) is None


def test_every_refine_language_is_classified():
    assert set(rt.REFINE_LANG_CHOICES) == {rt.REFINE_LANG_FOLLOW, *UNSUPPORTED, *SUPPORTED}
