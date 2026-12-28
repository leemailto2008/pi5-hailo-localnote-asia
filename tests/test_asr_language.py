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
    assert al.live_engine_for("sensevoice", "fr") == "qwen06" and al.live_engine_for("sensevoice", "es") == "qwen06"   # 依語系預設 (提案)
    assert al.live_engine_for("whisper", "zh") == "whisper"      # 12-07：中文也能選 Whisper (不再固定 SenseVoice)
    assert al.sv_language("zh") == "zh" and al.sv_language("auto") == "auto" and al.sv_language("fr") == "auto"
    assert al.whisper_language("auto") is None and al.whisper_language("es") == "es"
    assert set(al.ASR_LANG_CHOICES) == {"auto", "zh", "yue", "en", "ja", "ko", "fr", "es", "pt", "it", "de", "ms", "ar"}
    assert al.live_engine_for("sensevoice", "ko") == "qwen06" and al.sv_language("ko") == "ko" and al.whisper_language("ko") == "ko"
    assert al.live_engine_for("sensevoice", "ja") == "sensevoice" and al.sv_language("ja") == "ja" and al.whisper_language("ja") == "ja"
    assert al.live_engine_for("sensevoice", "ar") == "qwen06" and al.live_engine_for("sensevoice", "ms") == "whisper"
    assert al.whisper_language("ar") == "ar" and al.whisper_language("ms") == "id" and al.sv_language("ar") == "auto"
    assert set(al.LABELS) == set(al.ASR_LANG_CHOICES)


@pytest.mark.parametrize("lang", ["auto", "zh", "yue", "en", "ja", "ko", "fr", "es", "pt", "it", "de", "ms", "ar"])
def test_engine_rule_per_language(lang):
    """12-07 Andrew：語系不綁定引擎，四種都可選。選 SenseVoice 時：SV_LANG_ENGINE 的語系 (韓法西阿葡義德→Qwen0.6B，依語系矩陣；韓文 12-22 Mac P235 中1 從 Whisper 改) 改用表上的引擎，
    其他 SenseVoice 不支援的語系 (ms) 改用 Whisper。"""
    assert al.locked_engine(lang) is None
    for pref in ("whisper", "qwen06", "qwen17"):
        assert al.engine_supports(pref, lang) and al.live_engine_for(pref, lang) == pref
    sv_ok = lang in ("auto", "zh", "yue", "en", "ja", "ko")
    assert al.engine_supports("sensevoice", lang) == sv_ok
    assert al.live_engine_for("sensevoice", lang) == al.SV_LANG_ENGINE.get(lang, "sensevoice" if sv_ok else "whisper")


def test_sv_lang_engine_table():
    """依語系預設的表要和 .cc_scratch/verify/engine_default_proposal.md 一致；表上的引擎都支援該語系。"""
    assert al.SV_LANG_ENGINE == {"ko": "qwen06", "fr": "qwen06", "es": "qwen06", "ar": "qwen06", "pt": "qwen06", "it": "qwen06", "de": "qwen06"}
    for lang, eng in al.SV_LANG_ENGINE.items():
        assert al.engine_supports(eng, lang)


def test_chosen_engine_still_falls_back_when_unavailable():
    from voice_pipeline import live_asr_engine
    wanted = al.live_engine_for("sensevoice", "zh")
    assert live_asr_engine(wanted, "alsa_input.usb", sv_available=True) == "sensevoice"
    assert live_asr_engine(wanted, "alsa_input.usb", sv_available=False) == "whisper"
    wanted = al.live_engine_for("qwen06", "fr")
    assert live_asr_engine(wanted, "alsa_input.usb", qwen_available=True) == "qwen06"
    assert live_asr_engine(wanted, "alsa_input.usb", qwen_available=False) == "whisper"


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
