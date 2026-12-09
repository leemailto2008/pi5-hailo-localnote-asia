"""P141c（2026-12-09 localnote@mac）：P126 待決的 3 項。規則 (PC localnote)：寧可不換；先有失敗的測試；不改已經通過的行為。
1. pause_cut_index 改用累加和：先比切點。自己產生的 PCM 有不同 (週期訊號) → 不改；比對腳本與結果在 mac_reports/P141_eval/。
2. 錄音切片的窗口 max_bytes = int(hi_s * 32000) 是奇數時 np.frombuffer 丟 ValueError (PI5_FIRST_SLICE_MAX_S=7.0001)：
   改成整數個樣本 (slice_window_bytes)；原本是偶數的值結果完全相同。
3. 輸入比 min 短時回傳長度 (小於 min)：照 PC 的規則不改行為，只補文件；既有測試照舊。
"""
import importlib
import os
import random
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "code_dispatcher"))
sys.path.insert(1, os.path.join(os.path.dirname(__file__), "..", "telegram_agent"))   # voice_pipeline 要 import config

from audio_splice import pause_cut_index  # noqa: E402


@pytest.fixture
def vp(monkeypatch):
    """voice_pipeline，讀環境變數的常數在測試後還原 (重新 import 一次)。"""
    import voice_pipeline
    yield voice_pipeline
    monkeypatch.delenv("PI5_FIRST_SLICE_MAX_S", raising=False)
    monkeypatch.delenv("PI5_LIVE_CHUNK_SEC_MEDIUM", raising=False)
    importlib.reload(voice_pipeline)


@pytest.mark.parametrize("env,value,chunk", [
    ("PI5_FIRST_SLICE_MAX_S", "7.0001", 8.0),        # 第一片上限 7.0001 s → 原本 224003 bytes
    ("PI5_FIRST_SLICE_MAX_S", "6.50005", 8.0),        # → 208001 bytes
    ("PI5_LIVE_CHUNK_SEC_MEDIUM", "5.5001", None),    # 藍牙 Medium 的切片長度 → 上限 7.0001 s
])
def test_odd_byte_window_from_settings(vp, monkeypatch, env, value, chunk):
    """設定值讓 hi_s * 32000 的整數部分是奇數時，原本 np.frombuffer(…, "<i2") 丟 ValueError，錄音的切片迴圈就停了。"""
    monkeypatch.setenv(env, value)
    vp = importlib.reload(vp)
    lo, hi = vp.slice_bounds(chunk if chunk else vp.LIVE_CHUNK_SEC_MEDIUM, first=chunk is not None)
    assert int(hi * 32000) % 2 == 1                                  # 原本的算法：奇數
    n = vp.slice_window_bytes(hi)
    assert n % 2 == 0 and n <= hi * 32000 < n + 2
    window = np.frombuffer(bytes(n), dtype="<i2")                     # 原本在這裡 ValueError
    cut = pause_cut_index(window, 16000, lo, hi)
    assert int(lo * 16000) <= cut <= len(window)


def test_recorder_loop_uses_whole_samples():
    """錄音的切片迴圈用的是 slice_window_bytes (原始碼檢查：那個迴圈在錄音的 async 函式裡，沒有辦法單獨呼叫)。"""
    src = open(os.path.join(os.path.dirname(__file__), "..", "code_dispatcher", "voice_pipeline.py"), encoding="utf-8").read()
    assert "max_bytes = slice_window_bytes(hi_s)" in src
    assert "max_bytes = int(hi_s * 32000)" not in src


def test_whole_sample_window_equals_the_old_value_whenever_that_was_even(vp):
    """不該動的：原本就是偶數的 (所有預設值、小數三位以內的設定) 一個 byte 都不差。"""
    values = [9.5, 7.0, 6.5, 4.5, 5.5, 3.0, 9.0, 7.5, 6.8333, 6.83333, 5.123]
    rng = random.Random(141)
    values += [round(rng.uniform(3.0, 9.5), rng.choice([1, 2, 3])) for _ in range(2000)]
    for chunk in (8.0, 5.0, 9.0, 3.0, 5.5, 4.0, 6.0, 7.0):
        for first in (False, True):
            values.append(vp.slice_bounds(chunk, first)[1])
    for hi in values:
        old = int(hi * 32000)
        if old % 2 == 0:
            assert vp.slice_window_bytes(hi) == old, hi
        else:
            assert vp.slice_window_bytes(hi) == old - 1, hi


def test_short_input_still_returns_its_length():
    """3：輸入比 min 短時回傳長度 (可能小於 min)，照舊；文件寫在 pause_cut_index 的 docstring。"""
    assert pause_cut_index(np.zeros(16000 * 3, np.int16), 16000, 4.0, 9.5) == 16000 * 3
    assert pause_cut_index(np.zeros(0, np.int16), 16000, 4.0, 9.5) == 0
    assert "比 min_s" in (pause_cut_index.__doc__ or "")
