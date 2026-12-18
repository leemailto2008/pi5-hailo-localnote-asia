"""PI5_WHISPER_QUIET_MAX_RMS_DB (12-18)：Whisper 小聲放大的上限。沒設＝原本 (只放大 RMS −70～−55 dBFS)；設 −35 時 USB 收音那種 −45 dBFS 的語音片也放大。"""
import numpy as np
import pytest

from hailo_whisper import engine as eg

ENV = ("PI5_WHISPER_QUIET_MAX_RMS_DB", "PI5_WHISPER_QUIET_MAX_GAIN_DB", "PI5_WHISPER_QUIET_MIN_SPEECH_RATIO")


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for k in ENV:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(eg, "speech_seconds", lambda a: 2.0)      # VAD：3 秒裡 2 秒語音 (佔 0.67)


def _tone_at_rms_db(db, seconds=3.0, sr=16000):
    t = np.arange(int(seconds * sr)) / sr
    amp = (10 ** (db / 20)) * np.sqrt(2)                         # 正弦 RMS＝峰值／√2
    return (amp * np.sin(2 * np.pi * 220 * t)).astype(np.float32)


def test_default_only_boosts_below_minus55():
    assert eg.quiet_boost_gain_db(_tone_at_rms_db(-60)) is not None
    assert eg.quiet_boost_gain_db(_tone_at_rms_db(-45)) is None      # USB 那種音量：預設不放大 (原本的行為)
    assert eg.quiet_boost_gain_db(_tone_at_rms_db(-20)) is None


def test_minus35_boosts_usb_level_only(monkeypatch):
    monkeypatch.setenv("PI5_WHISPER_QUIET_MAX_RMS_DB", "-35")
    g = eg.quiet_boost_gain_db(_tone_at_rms_db(-45))
    assert g is not None and abs(g - 20 * np.log10(0.5 / (10 ** (-45 / 20) * np.sqrt(2)))) < 0.1
    assert eg.quiet_boost_gain_db(_tone_at_rms_db(-30)) is None      # 檔案直送／藍牙那種音量不動
    assert eg.quiet_boost_gain_db(_tone_at_rms_db(-16)) is None
    assert eg.quiet_boost_gain_db(_tone_at_rms_db(-60)) is not None  # 原本的範圍照舊


def test_minus35_still_needs_speech_and_floor(monkeypatch):
    monkeypatch.setenv("PI5_WHISPER_QUIET_MAX_RMS_DB", "-35")
    assert eg.quiet_boost_gain_db(_tone_at_rms_db(-80)) is None      # 低於 −70 底線照舊不放大
    monkeypatch.setattr(eg, "speech_seconds", lambda a: 0.5)         # 語音不到 3 成
    assert eg.quiet_boost_gain_db(_tone_at_rms_db(-45)) is None


def test_bad_env_falls_back_to_default(monkeypatch):
    monkeypatch.setenv("PI5_WHISPER_QUIET_MAX_RMS_DB", "abc")
    assert eg.quiet_boost_gain_db(_tone_at_rms_db(-45)) is None
    assert eg.quiet_boost_gain_db(_tone_at_rms_db(-60)) is not None
