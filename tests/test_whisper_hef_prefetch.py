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
