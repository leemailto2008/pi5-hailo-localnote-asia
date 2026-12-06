# -*- coding: utf-8 -*-
"""輪流模式把 Whisper HEF 讀進頁快取 (12-05 .228：4B 載入後 Whisper HEF 只剩約 1/4 在快取，錄音開始載入 Whisper 19.6 s；
先讀進快取 6.0 s)。共用模式、沒設 HEF、關掉、已經在讀時不做；開始錄音就停。"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "code_dispatcher"))

import npu_share  # noqa: E402


def _hef(tmp_path, monkeypatch, size):
    p = tmp_path / "Whisper-Medium.hef"
    p.write_bytes(b"\0" * size)
    monkeypatch.setenv("PI5_WHISPER_HEF", str(p))
    monkeypatch.setattr(npu_share, "shared_group", lambda force_refresh=False: None)   # 輪流模式
    monkeypatch.setattr(npu_share, "WHISPER_HEF_PREFETCH", True)
    monkeypatch.setattr(npu_share, "_PREFETCH_CHUNK", 1024)
    return p


def test_prefetch_reads_whole_file(tmp_path, monkeypatch, capsys):
    _hef(tmp_path, monkeypatch, 4096 + 10)
    assert npu_share.prefetch_whisper_hef("測試", background=False)
    out = capsys.readouterr().out
    assert "Whisper HEF 讀進頁快取 0.00 GB" in out and "開始錄音" not in out
    assert npu_share._prefetch_running[0] is False


def test_prefetch_stops_when_recording_starts(tmp_path, monkeypatch, capsys):
    _hef(tmp_path, monkeypatch, 1024 * 10)
    calls = []

    def recording():
        calls.append(1)
        return len(calls) > 3   # 讀 3 塊後開始錄音
    assert npu_share.prefetch_whisper_hef("測試", recording, background=False)
    assert len(calls) == 4 and "開始錄音就停" in capsys.readouterr().out


def test_prefetch_skipped(tmp_path, monkeypatch):
    _hef(tmp_path, monkeypatch, 100)
    monkeypatch.setattr(npu_share, "shared_group", lambda force_refresh=False: "1")    # 共用模式：Whisper 常駐，不必讀
    assert not npu_share.prefetch_whisper_hef("測試", background=False)
    _hef(tmp_path, monkeypatch, 100)
    monkeypatch.setattr(npu_share, "WHISPER_HEF_PREFETCH", False)
    assert not npu_share.prefetch_whisper_hef("測試", background=False)
    _hef(tmp_path, monkeypatch, 100)
    monkeypatch.setenv("PI5_WHISPER_HEF", str(tmp_path / "missing.hef"))
    assert not npu_share.prefetch_whisper_hef("測試", background=False)
    monkeypatch.delenv("PI5_WHISPER_HEF")
    assert not npu_share.prefetch_whisper_hef("測試", background=False)
    _hef(tmp_path, monkeypatch, 100)
    monkeypatch.setattr(npu_share, "_prefetch_running", [True])                          # 已經在讀
    assert not npu_share.prefetch_whisper_hef("測試", background=False)


def test_alternate_llm_resident(monkeypatch):
    """輪流模式錄音中能不能預先整理：LLM 用過、之後沒被錄音開始卸掉、閒置沒超過 keep_alive (留 120 s)。"""
    import llm_backend
    monkeypatch.setattr(llm_backend, "HAILO_KEEP_ALIVE", 1800)
    monkeypatch.setattr(npu_share, "_llm_released_at", [0.0])
    idle = {"v": None}
    monkeypatch.setattr(llm_backend, "hailo_idle_seconds", lambda: idle["v"])
    assert not npu_share.alternate_llm_resident()                 # 服務啟動後沒用過 (輪流模式不預熱)
    idle["v"] = 60.0
    assert npu_share.alternate_llm_resident()                     # 1 分鐘前剛寫完紀要
    idle["v"] = 1800 - 100.0
    assert not npu_share.alternate_llm_resident()                 # 快到 keep_alive：hailo-ollama 可能已經卸了
    idle["v"] = 60.0
    npu_share._llm_released_at[0] = npu_share.time.monotonic() - 5   # 5 s 前有一場錄音開始卸掉 (Whisper 那場還沒寫紀要)
    assert not npu_share.alternate_llm_resident()
    idle["v"] = 0.0                                               # 卸掉之後又用過 (那場的紀要)
    assert npu_share.alternate_llm_resident()
    monkeypatch.setattr(llm_backend, "HAILO_KEEP_ALIVE", 0)        # 用完即卸
    assert not npu_share.alternate_llm_resident()


def test_alt_llm_warm_needed(monkeypatch):
    """輪流模式閒置保溫 (12-06)：下一場只用 SenseVoice、NPU 閒著、LLM 不在或 5 分內會被卸掉才送請求。"""
    import llm_backend
    monkeypatch.setattr(llm_backend, "HAILO_KEEP_ALIVE", 1800)
    monkeypatch.setattr(npu_share, "_llm_released_at", [0.0])
    monkeypatch.setattr(npu_share, "shared_group", lambda force_refresh=False: None)   # 輪流模式
    monkeypatch.setattr(npu_share, "ALT_KEEP_LLM_WARM", True)
    idle = {"v": None}
    monkeypatch.setattr(llm_backend, "hailo_idle_seconds", lambda: idle["v"])
    assert npu_share.alt_llm_warm_needed(True, False)              # 服務剛啟動、沒用過 → 載入
    assert not npu_share.alt_llm_warm_needed(False, False)         # 下一場會用到 Whisper：不載
    assert not npu_share.alt_llm_warm_needed(True, True)           # 錄音中／整理中：不送
    idle["v"] = 600.0
    assert not npu_share.alt_llm_warm_needed(True, False)          # 10 分前剛用過：還在
    idle["v"] = 1800 - 250.0
    assert npu_share.alt_llm_warm_needed(True, False)              # 5 分內會被 hailo-ollama 卸掉 → 續命
    idle["v"] = 0.0
    assert not npu_share.alt_llm_warm_needed(True, False)          # 請求進行中
    idle["v"] = 60.0
    npu_share._llm_released_at[0] = npu_share.time.monotonic() - 5  # 錄音開始卸掉了 (那場沒寫紀要)
    assert npu_share.alt_llm_warm_needed(True, False)
    monkeypatch.setattr(npu_share, "ALT_KEEP_LLM_WARM", False)     # PI5_ALT_KEEP_LLM_WARM=0
    assert not npu_share.alt_llm_warm_needed(True, False)
    monkeypatch.setattr(npu_share, "ALT_KEEP_LLM_WARM", True)
    monkeypatch.setattr(llm_backend, "HAILO_KEEP_ALIVE", 0)         # 用完即卸 (舊的獨占模式)
    assert not npu_share.alt_llm_warm_needed(True, False)
    monkeypatch.setattr(llm_backend, "HAILO_KEEP_ALIVE", 1800)
    monkeypatch.setattr(npu_share, "shared_group", lambda force_refresh=False: "group")   # 共用模式
    assert not npu_share.alt_llm_warm_needed(True, False)


def test_alt_llm_refresh_while_recording(monkeypatch):
    """輪流模式錄音中續命 (12-06)：只用 SenseVoice、LLM 還在 NPU 上、5 分內會到期才送；不在 (沒用過、被卸、已到期) 不送 (錄音中不載入)。"""
    import llm_backend
    monkeypatch.setattr(llm_backend, "HAILO_KEEP_ALIVE", 1800)
    monkeypatch.setattr(npu_share, "_llm_released_at", [0.0])
    monkeypatch.setattr(npu_share, "shared_group", lambda force_refresh=False: None)   # 輪流模式
    monkeypatch.setattr(npu_share, "ALT_KEEP_LLM_WARM", True)
    idle = {"v": None}
    monkeypatch.setattr(llm_backend, "hailo_idle_seconds", lambda: idle["v"])
    assert not npu_share.alt_llm_refresh_while_recording(True)       # 從沒用過：錄音中不載入
    idle["v"] = 600.0
    assert not npu_share.alt_llm_refresh_while_recording(True)       # 10 分前剛用過：還不必
    idle["v"] = 1800 - 250.0
    assert npu_share.alt_llm_refresh_while_recording(True)           # 5 分內到期 → 續命
    assert not npu_share.alt_llm_refresh_while_recording(False)      # 這場用 Whisper：不送
    idle["v"] = 1800 - 30.0
    assert not npu_share.alt_llm_refresh_while_recording(True)       # 1 分內就到期 (可能已被卸)：不送，免得錄音中載入
    idle["v"] = 1800 - 250.0
    npu_share._llm_released_at[0] = npu_share.time.monotonic() - 5  # 錄音開始卸掉了
    assert not npu_share.alt_llm_refresh_while_recording(True)
    npu_share._llm_released_at[0] = 0.0
    monkeypatch.setattr(npu_share, "ALT_KEEP_LLM_WARM", False)     # PI5_ALT_KEEP_LLM_WARM=0
    assert not npu_share.alt_llm_refresh_while_recording(True)
    monkeypatch.setattr(npu_share, "ALT_KEEP_LLM_WARM", True)
    monkeypatch.setattr(npu_share, "shared_group", lambda force_refresh=False: "group")   # 共用模式
    assert not npu_share.alt_llm_refresh_while_recording(True)
