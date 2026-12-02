# -*- coding: utf-8 -*-
"""網頁標示 NPU 上的模型 (12-02 Andrew：「在 web 上都要標清是那一種」)：npu_share.npu_models。"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "code_dispatcher"))

import importlib  # noqa: E402

import npu_share  # noqa: E402


def _lb():
    """npu_models 在呼叫時才 import llm_backend：別的測試會重新載入它，這裡也要拿 sys.modules 裡現在那份。"""
    return importlib.import_module("llm_backend")


def test_alternate_mode_shows_medium_and_4b(monkeypatch):
    lb = _lb()
    monkeypatch.setenv("PI5_WHISPER_HEF", "/home/pi/models/hailo10h-550/Whisper-Medium.hef")
    monkeypatch.setattr(npu_share, "shared_group", lambda force_refresh=False: None)
    monkeypatch.setattr(lb, "HAILO_MODEL", "qwen3:4b")
    monkeypatch.setattr(lb, "HAILO_MODEL_LIVE", "qwen3:1.7b")      # 輪流模式不用選項 B：不顯示
    assert npu_share.npu_models() == {"mode": "alternate", "whisper": "Whisper-Medium", "llm": "qwen3:4b", "llm_live": None}


def test_shared_mode_with_option_b(monkeypatch):
    lb = _lb()
    monkeypatch.setenv("PI5_WHISPER_HEF", "/home/pi/models/hailo10h-550/Whisper-Small.hef")
    monkeypatch.setattr(npu_share, "shared_group", lambda force_refresh=False: "HAILO_OLLAMA_SHARED")
    monkeypatch.setattr(lb, "HAILO_MODEL", "qwen3:4b")
    monkeypatch.setattr(lb, "HAILO_MODEL_LIVE", "qwen3:1.7b")
    assert npu_share.npu_models() == {"mode": "shared", "whisper": "Whisper-Small", "llm": "qwen3:4b", "llm_live": "qwen3:1.7b"}
    monkeypatch.setattr(lb, "HAILO_MODEL_LIVE", "")
    assert npu_share.npu_models()["llm_live"] is None
    monkeypatch.delenv("PI5_WHISPER_HEF")
    assert npu_share.npu_models()["whisper"] == "Whisper"
