"""P67：P65 的 4 個風險項做成開關 (環境變數，預設關＝254c4da 行為)。每項：開啟時救回誤刪、關閉時照舊、原 commit 的真實例子開了照樣處理。"""
import numpy as np
import pytest

import summary_utils as su
from hailo_whisper import engine as eg

ENV = ("PI5_WHISPER_REPEAT_TAIL_KEEP_PUNCT", "PI5_WHISPER_REPEAT_TAIL_N", "PI5_WHISPER_QUIET_MAX_GAIN_DB",
       "PI5_WHISPER_QUIET_MIN_SPEECH_RATIO", "PI5_SUMMARY_EN_OWNER_NAMES", "PI5_SUMMARY_EN_NOUN_SUFFIX_MINLEN",
       "PI5_SUMMARY_EN_NEAR_DUP_CORE")


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for k in ENV:
        monkeypatch.delenv(k, raising=False)


# ---------- 風險 1：drop_repeated_tail ----------
REAL_REPEAT = "We need the report by the end of the month. Please send it by the end of the month."
CONFIRM = "John will reply to the customer by Wednesday. Yes, John will reply to the customer by Wednesday."
PC_HALLU = ("which is 14 days late. Tom will confirm with the supplier and report back on Friday."
            " The next day, the supplier will be able to confirm with the supplier and report back")
PC_HALLU_2 = "Nobody was hurt. We have installed 8 warning lights. We have installed 8 warning lights"


def test_repeat_tail_default_unchanged():
    assert eg.drop_repeated_tail(REAL_REPEAT) == "We need the report by the end of the month."
    assert eg.drop_repeated_tail(CONFIRM) == "John will reply to the customer by Wednesday."


def test_repeat_tail_keep_punct(monkeypatch):
    monkeypatch.setenv("PI5_WHISPER_REPEAT_TAIL_KEEP_PUNCT", "1")
    assert eg.drop_repeated_tail(REAL_REPEAT) == REAL_REPEAT
    assert eg.drop_repeated_tail(CONFIRM) == CONFIRM
    assert eg.drop_repeated_tail(PC_HALLU).endswith("report back on Friday.")          # 幻覺沒有句點：照樣拿
    assert eg.drop_repeated_tail(PC_HALLU_2) == "Nobody was hurt. We have installed 8 warning lights."


def test_repeat_tail_n7(monkeypatch):
    monkeypatch.setenv("PI5_WHISPER_REPEAT_TAIL_N", "7")
    assert eg.drop_repeated_tail(REAL_REPEAT) == REAL_REPEAT                           # 共用 6 字「by the end of the month」
    assert eg.drop_repeated_tail(PC_HALLU).endswith("report back on Friday.")          # 共用 7 字
    assert eg.drop_repeated_tail(CONFIRM) == "John will reply to the customer by Wednesday."   # 整句重複 8 字照拿 (代價)


def test_repeat_tail_bad_env_falls_back(monkeypatch):
    monkeypatch.setenv("PI5_WHISPER_REPEAT_TAIL_N", "abc")
    assert eg.drop_repeated_tail(REAL_REPEAT) == "We need the report by the end of the month."


# ---------- 風險 2：小聲放大 ----------
def _quiet(peak, seconds=3.0, sr=16000):
    t = np.arange(int(seconds * sr)) / sr
    return (peak * np.sin(2 * np.pi * 220 * t)).astype(np.float32)


def test_boost_default_unchanged(monkeypatch):
    monkeypatch.setattr(eg, "speech_seconds", lambda a: 2.0)
    a = _quiet(0.001)                                   # RMS ≈ −63 dBFS
    g = eg.quiet_boost_gain_db(a)
    assert abs(g - 20 * np.log10(0.5 / 0.001)) < 0.1
    out = eg.boost_quiet_speech(a)
    assert abs(float(np.max(np.abs(out))) - 0.5) < 1e-3
    assert eg.quiet_boost_gain_db(_quiet(0.05)) is None                     # 正常音量不動
    monkeypatch.setattr(eg, "speech_seconds", lambda a: 0.0)
    assert eg.quiet_boost_gain_db(a) is None and eg.boost_quiet_speech(a) is a   # VAD 0 不放大


def test_boost_gain_cap(monkeypatch):
    monkeypatch.setattr(eg, "speech_seconds", lambda a: 2.0)
    monkeypatch.setenv("PI5_WHISPER_QUIET_MAX_GAIN_DB", "24")
    a = _quiet(0.001)
    assert eg.quiet_boost_gain_db(a) == 24.0
    assert abs(float(np.max(np.abs(eg.boost_quiet_speech(a)))) - 0.001 * 10 ** (24 / 20)) < 1e-4
    monkeypatch.setenv("PI5_WHISPER_QUIET_MAX_GAIN_DB", "8")      # 上限小到放大後仍低於 −55 dBFS：引擎照舊當靜音擋
    out = eg.boost_quiet_speech(a)
    assert eg.is_near_silent(out)


def test_boost_speech_ratio(monkeypatch):
    a = _quiet(0.001, seconds=4.0)
    monkeypatch.setattr(eg, "speech_seconds", lambda x: 0.8)       # 0.2 < 0.3：零星語音 (別桌)；12-04 起預設就開
    assert eg.quiet_boost_gain_db(a) is None
    monkeypatch.setenv("PI5_WHISPER_QUIET_MIN_SPEECH_RATIO", "0.3")
    assert eg.quiet_boost_gain_db(a) is None
    monkeypatch.setattr(eg, "speech_seconds", lambda x: 2.0)       # 0.5
    assert eg.quiet_boost_gain_db(a) is not None
    monkeypatch.setattr(eg, "speech_seconds", lambda x: 0.8)
    monkeypatch.setenv("PI5_WHISPER_QUIET_MIN_SPEECH_RATIO", "0")  # 關掉：零星語音也放大 (254c4da 行為)
    assert eg.quiet_boost_gain_db(a) is not None


def test_boost_metrics_in_stt_combo():
    from meeting_minutes import SttCombo   # 同 test_asr_labels：conftest 已設好路徑與 config
    c = SttCombo()
    c.add({"engine": "Hailo"})
    assert "quiet_boost_slices" not in c.describe()               # 沒有放大：欄位跟 254c4da 一樣
    c.add({"engine": "Hailo", "quiet_boost_db": 31.2})
    c.add({"engine": "Hailo", "quiet_boost_db": 44.0})
    d = c.describe()
    assert d["quiet_boost_slices"] == 2 and d["quiet_boost_max_db"] == 44.0


# ---------- 風險 3：名詞字尾擋掉人名 ----------
def _owner(name):
    r = su._todo_parts_en(f"- {name} will send the report by Friday")
    return r[1] if r else None


def test_owner_default_names_on(monkeypatch):
    """12-04 起 R3a 預設開 (.228 紀要條目 25,763 行 0 改變)；設 0 回到 254c4da 行為。"""
    assert _owner("Clement") == "Clement" and _owner("Ness") == "Ness" and _owner("Payment") is None and _owner("Kevin") == "Kevin"
    monkeypatch.setenv("PI5_SUMMARY_EN_OWNER_NAMES", "0")
    assert _owner("Clement") is None and _owner("Ness") is None and _owner("Payment") is None and _owner("Kevin") == "Kevin"


def test_owner_names_allowlist_and_context(monkeypatch):
    monkeypatch.setenv("PI5_SUMMARY_EN_OWNER_NAMES", "Fairchild")
    assert _owner("Clement") == "Clement" and _owner("Ness") == "Ness"
    assert _owner("Payment") is None and _owner("Management") is None and _owner("Presentation") is None   # 常見名詞照擋
    assert su._todo_parts_en("- Submit names to Mary by Thursday") is None                               # 01bf9b3 真實例子照擋


def test_owner_minlen(monkeypatch):
    monkeypatch.setenv("PI5_SUMMARY_EN_NOUN_SUFFIX_MINLEN", "8")
    assert _owner("Clement") == "Clement" and _owner("Ness") == "Ness"
    assert _owner("Management") is None
    assert _owner("Payment") == "Payment"                                  # 代價：7 字的常見名詞也放行


# ---------- 風險 4：核心名詞不同的摘要條目 ----------
REG = "Kevin runs regression tests on 100 units before March 15"
PERF = "Kevin runs performance tests on 100 units before March 15"


def test_near_dup_default_unchanged():
    assert su._en_near_dup(PERF, [REG])


def test_near_dup_core(monkeypatch):
    monkeypatch.setenv("PI5_SUMMARY_EN_NEAR_DUP_CORE", "1")
    assert not su._en_near_dup(PERF, [REG])
    assert not su._en_near_dup("Kevin will run stress tests on the power supply", ["Kevin will run regression tests on the power supply"])
    # 0b615a4 真實例子照樣當重複
    kept = ["Presentation course on 2 Sept, 8 spots left. Names to Mary by Thursday.", "David oversees safety refresher by August 15."]
    assert su._en_near_dup("8 spots open; submit names to Mary by Thursday.", kept)
    assert su._en_near_dup("David: Responsible for safety refresher course before August 15.", kept)
    assert su._en_near_dup("Names should be submitted to Mary by Thursday", ["Submit names to Mary by Thursday"])
