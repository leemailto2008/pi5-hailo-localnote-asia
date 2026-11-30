import os
import sys
import types

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "code_dispatcher"))
sys.modules.setdefault("config", types.SimpleNamespace(WHISPER_MODEL_SIZE="small", WHISPER_DEVICE="cpu", WHISPER_COMPUTE_TYPE="int8",
                                                       DEFAULT_TTS_VOICE="x", DATA_DIR=os.path.join(os.path.dirname(__file__), "_tmp_data")))

import asr_language as al  # noqa: E402
import pytest  # noqa: E402


def test_engine_and_languages():
    assert al.live_engine_for("sensevoice", "auto") == "sensevoice"
    assert al.live_engine_for("sensevoice", "zh") == "sensevoice"
    assert al.live_engine_for("sensevoice", "fr") == "whisper" and al.live_engine_for("sensevoice", "es") == "whisper"
    assert al.live_engine_for("whisper", "zh") == "sensevoice"
    assert al.sv_language("zh") == "zh" and al.sv_language("auto") == "auto" and al.sv_language("fr") == "auto"
    assert al.whisper_language("auto") is None and al.whisper_language("es") == "es"
    assert set(al.ASR_LANG_CHOICES) == {"auto", "zh", "yue", "en", "ja", "ko", "fr", "es", "ms", "ar"}
    assert al.live_engine_for("sensevoice", "ko") == "sensevoice" and al.sv_language("ko") == "ko" and al.whisper_language("ko") == "ko"
    assert al.live_engine_for("sensevoice", "ja") == "sensevoice" and al.sv_language("ja") == "ja" and al.whisper_language("ja") == "ja"
    assert al.live_engine_for("sensevoice", "ar") == "whisper" and al.live_engine_for("sensevoice", "ms") == "whisper"
    assert al.whisper_language("ar") == "ar" and al.whisper_language("ms") == "id" and al.sv_language("ar") == "auto"
    assert set(al.LABELS) == set(al.ASR_LANG_CHOICES)


@pytest.mark.parametrize("lang, locked", [("auto", None), ("en", None), ("zh", "sensevoice"), ("yue", "sensevoice"),
                                          ("ja", "sensevoice"), ("ko", "sensevoice"), ("fr", "whisper"),
                                          ("es", "whisper"), ("ms", "whisper"), ("ar", "whisper")])
def test_engine_rule_per_language(lang, locked):
    assert al.locked_engine(lang) == locked
    for pref in ("sensevoice", "whisper"):
        assert al.live_engine_for(pref, lang) == (locked or pref)


def test_locked_sensevoice_still_falls_back_when_unavailable():
    from voice_pipeline import live_asr_engine
    wanted = al.live_engine_for("whisper", "zh")
    assert live_asr_engine(wanted, "alsa_input.usb", sv_available=True) == "sensevoice"
    assert live_asr_engine(wanted, "alsa_input.usb", sv_available=False) == "whisper"


def test_cantonese_whisper_fallback_decodes_as_chinese():
    assert al.sv_language("yue") == "yue" and al.whisper_language("yue") == "zh"


def test_preference_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setattr(al, "ASR_LANG_PATH", str(tmp_path / "asr_language.json"))
    assert al.load_asr_language() == "auto"
    al.save_asr_language("fr")
    assert al.load_asr_language() == "fr"
    try:
        al.save_asr_language("hi")
        raise AssertionError("should reject")
    except ValueError:
        pass


def test_refine_reads_saved_language(tmp_path):
    import refine_transcript as rt
    cache = tmp_path / "audio_cache"
    cache.mkdir()
    audio = str(cache / "m_1.ogg")
    assert rt.live_asr_language(audio) == "auto"
    rt.save_live_asr(audio, [{"s": 0, "n": 16000, "wtext": "hola"}], 16000, rt.LIVE_WHISPER_SUFFIX, "es")
    assert rt.live_asr_language(audio) == "es"


def test_short_whisper_live_file_still_loads(tmp_path):
    import refine_transcript as rt
    cache = tmp_path / "audio_cache"
    cache.mkdir()
    audio = str(cache / "m_2.ogg")
    rt.save_live_asr(audio, [{"s": 0, "n": 16000 * 6, "wtext": "hola"}], 16000 * 6, rt.LIVE_WHISPER_SUFFIX, "es")
    out = rt.load_live_asr(audio, 16000 * 60, rt.LIVE_WHISPER_SUFFIX)    # 尾端逾時：只蓋到前 6 s
    assert out is not None and out[0]["wtext"] == "hola" and out[-1]["src"] == "tail"
    assert rt.load_live_asr(audio, 16000 * 60) is None                   # SenseVoice 切片檔不放寬
