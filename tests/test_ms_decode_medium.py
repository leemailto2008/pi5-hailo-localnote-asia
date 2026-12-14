"""Whisper 馬來文解碼語言依型號與收音 (12-14)：Medium 數位／藍牙用 <|ms|>；USB 收音、Small (NPU 共用模式)、不知道型號照舊 <|id|>。"""
import os
import sys
import types

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "code_dispatcher"))
sys.modules.setdefault("config", types.SimpleNamespace(WHISPER_MODEL_SIZE="small", WHISPER_DEVICE="cpu", WHISPER_COMPUTE_TYPE="int8",
                                                       DEFAULT_TTS_VOICE="zh-TW-HsiaoChenNeural", DATA_DIR="/tmp"))
import asr_language as al  # noqa: E402


@pytest.mark.parametrize("model, ms, yue", [
    ("Whisper-Medium.hef", "ms", "zh"),
    ("whisper_medium_10s.hef", "ms", "zh"),
    ("Whisper-Small.hef", "id", "zh"),
    ("", "id", "zh"),
])
def test_decode_language_by_model(model, ms, yue):
    assert al.whisper_language("ms", model) == ms
    assert al.whisper_language("yue", model) == yue
    assert al.whisper_language("auto", model) is None
    for lang in ("zh", "en", "ja", "ko", "fr", "es", "ar"):
        assert al.whisper_language(lang, model) == lang


def test_default_unchanged():
    assert al.whisper_language("ms") == "id"


def test_usb_keeps_id():
    assert al.whisper_language("ms", "Whisper-Medium.hef", usb=True) == "id"
    assert al.whisper_language("yue", "Whisper-Medium.hef", usb=True) == "zh"
    assert al.whisper_language("ms", "Whisper-Medium.hef", usb=False) == "ms"


def test_live_whisper_uses_hef_name(monkeypatch):
    import voice_pipeline as vp
    calls = []
    monkeypatch.setattr(vp, "speech_to_text", lambda a, c=None, info_out=None, **kw: calls.append(kw.get("language")) or "hari Kamis")
    audio = np.zeros(16000, dtype=np.float32)
    monkeypatch.setenv("PI5_WHISPER_HEF", "/home/pi/models/hailo10h-550/Whisper-Medium.hef")
    assert vp.speech_to_text_live(audio, "whisper", language="ms") == "hari Khamis"     # 拼法修正照樣做
    monkeypatch.setenv("PI5_WHISPER_HEF", "/home/pi/models/hailo10h-550/Whisper-Small.hef")
    vp.speech_to_text_live(audio, "whisper", language="ms")
    monkeypatch.delenv("PI5_WHISPER_HEF")
    vp.speech_to_text_live(audio, "whisper", language="ms")
    monkeypatch.setenv("PI5_WHISPER_HEF", "/home/pi/models/hailo10h-550/Whisper-Medium.hef")
    vp.speech_to_text_live(audio, "whisper", language="ms", source="bluez_input.A0_D1_2A_42_12_34.0")
    vp.speech_to_text_live(audio, "whisper", language="ms", source="alsa_input.usb-GS3_GS3_20180508-00.analog-stereo")
    vp.speech_to_text_live(audio, "whisper", language="ms", source="file:/home/pi/x.wav")
    assert calls == ["ms", "id", "id", "ms", "id", "ms"]
