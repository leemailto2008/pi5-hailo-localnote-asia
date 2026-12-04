"""P80：三個「改成預設開」的開關 (R2b、R3a、P72) 關掉的寫法要一致：0／0.0／false／off／no (不分大小寫、前後空白) 都是關。
原本只有 R2b 認 0.0，R3a、P72 只認字串 "0"；設 false／off／no 的三個都照開 (沒有警告)。"""
import numpy as np
import pytest

import summary_utils as su
from hailo_whisper import engine as eg

OFF = ["0", " 0 ", "0.0", "false", "False", "OFF", "no"]
ON = [None, "", "1", "yes", "true"]

MD = "## 摘要\n- Names due by Fri.\n\n## 待辦\n| 事項 | 負責人 | 時間 |\n|---|---|---|\n| Send names | Mary | Thursday |"
TR = "Por favor, envíen sus nombres a Mary antes del jueves."


def _set(monkeypatch, name, val):
    if val is None:
        monkeypatch.delenv(name, raising=False)
    else:
        monkeypatch.setenv(name, val)


def _quiet():
    return (0.001 * np.sin(2 * np.pi * 220 * np.arange(8 * 16000) / 16000)).astype(np.float32)


@pytest.mark.parametrize("val", OFF)
def test_r2b_off_words(monkeypatch, val):
    monkeypatch.setattr(eg, "speech_seconds", lambda a: 0.5)        # 0.06 < 0.3
    _set(monkeypatch, "PI5_WHISPER_QUIET_MIN_SPEECH_RATIO", val)
    assert eg.quiet_boost_gain_db(_quiet()) is not None              # 關：零星語音也放大 (254c4da 行為)


@pytest.mark.parametrize("val", [None, "", "yes", "true"])
def test_r2b_on(monkeypatch, val):
    monkeypatch.setattr(eg, "speech_seconds", lambda a: 0.5)
    _set(monkeypatch, "PI5_WHISPER_QUIET_MIN_SPEECH_RATIO", val)
    assert eg.quiet_boost_gain_db(_quiet()) is None


def _owner():
    r = su._todo_parts_en("- Clement will send the report by Friday")
    return r[1] if r else None


@pytest.mark.parametrize("val", OFF)
def test_r3a_off_words(monkeypatch, val):
    _set(monkeypatch, "PI5_SUMMARY_EN_OWNER_NAMES", val)
    assert _owner() is None


@pytest.mark.parametrize("val", ON)
def test_r3a_on(monkeypatch, val):
    _set(monkeypatch, "PI5_SUMMARY_EN_OWNER_NAMES", val)
    assert _owner() == "Clement"


@pytest.mark.parametrize("val", OFF)
def test_p72_off_words(monkeypatch, val):
    _set(monkeypatch, "PI5_SUMMARY_FIX_BULLET_WEEKDAY", val)
    assert su.fix_summary_weekdays(MD, TR) is MD


@pytest.mark.parametrize("val", ON)
def test_p72_on(monkeypatch, val):
    _set(monkeypatch, "PI5_SUMMARY_FIX_BULLET_WEEKDAY", val)
    assert "- Names due by Thu." in su.fix_summary_weekdays(MD, TR)
