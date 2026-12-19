"""12-19：Whisper 小聲放大的 VAD 判斷可改在「放大到峰值 QUIET_TARGET_PEAK 後」的音訊上做 (PI5_WHISPER_QUIET_VAD_ON_GAIN=1 開；預設關＝原始音訊：開著時合成點擊雜訊會被放大、Whisper 冒幻覺)。
已知限制 #18：小聲錄音 (母帶平均 −62 dB) 選 Whisper 時，原始音訊上 Silero VAD 幾乎找不到語音 → 不放大、整段被 −55 dBFS 擋掉。"""
import numpy as np
import pytest

from hailo_whisper import engine as eg

ENV = ("PI5_WHISPER_QUIET_VAD_ON_GAIN", "PI5_WHISPER_QUIET_MAX_RMS_DB", "PI5_WHISPER_QUIET_MAX_GAIN_DB", "PI5_WHISPER_QUIET_MIN_SPEECH_RATIO")


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for k in ENV:
        monkeypatch.delenv(k, raising=False)


def _tone(rms_db, seconds=3.0, sr=16000):
    t = np.arange(int(seconds * sr)) / sr
    return ((10 ** (rms_db / 20)) * np.sqrt(2) * np.sin(2 * np.pi * 220 * t)).astype(np.float32)


def _vad_by_level(threshold_peak):
    """假的 VAD：音訊峰值 ≥ threshold_peak 才算整片都是語音 (模擬 Silero 對太小聲的語音判不出來)；記下每次收到的峰值。"""
    seen = []

    def vad(a):
        pk = float(np.max(np.abs(a)))
        seen.append(pk)
        return len(a) / 16000 if pk >= threshold_peak else 0.0
    return vad, seen


def test_vad_sees_boosted_audio_when_enabled(monkeypatch):
    monkeypatch.setenv("PI5_WHISPER_QUIET_VAD_ON_GAIN", "1")
    vad, seen = _vad_by_level(0.1)
    monkeypatch.setattr(eg, "speech_seconds", vad)
    a = _tone(-62)                                       # 峰值約 0.0011：原始音訊 VAD 判不出語音
    g = eg.quiet_boost_gain_db(a)
    assert g is not None and abs(seen[-1] - eg.QUIET_TARGET_PEAK) < 1e-3   # VAD 收到的是放大到峰值 0.5 的音訊


def test_default_and_off_keep_raw_audio_for_vad(monkeypatch):
    for off in ("", "0", "false", "off", "no"):
        monkeypatch.setenv("PI5_WHISPER_QUIET_VAD_ON_GAIN", off)
        vad, seen = _vad_by_level(0.1)
        monkeypatch.setattr(eg, "speech_seconds", vad)
        assert eg.quiet_boost_gain_db(_tone(-62)) is None and seen[-1] < 0.01   # 原本的行為：原始音訊判不出 → 不放大


def test_gain_value_unchanged(monkeypatch):
    """改的只有 VAD 看哪一份音訊；放大的 dB 照舊 (峰值到 0.5)。"""
    monkeypatch.setattr(eg, "speech_seconds", lambda a: len(a) / 16000)
    a = _tone(-62)
    want = 20 * np.log10(eg.QUIET_TARGET_PEAK / float(np.max(np.abs(a))))
    assert abs(eg.quiet_boost_gain_db(a) - want) < 1e-6


def test_out_of_range_and_silence_still_not_boosted(monkeypatch):
    monkeypatch.setattr(eg, "speech_seconds", lambda a: len(a) / 16000)
    assert eg.quiet_boost_gain_db(_tone(-80)) is None     # 低於 −70 底線
    assert eg.quiet_boost_gain_db(_tone(-40)) is None     # 高於 −55 (預設上限)
    assert eg.quiet_boost_gain_db(np.zeros(48000, dtype=np.float32)) is None


def test_speech_ratio_still_applies_after_gain(monkeypatch):
    monkeypatch.setattr(eg, "speech_seconds", lambda a: 0.5)   # 3 秒裡 0.5 秒 (< 3 成)
    assert eg.quiet_boost_gain_db(_tone(-62)) is None
