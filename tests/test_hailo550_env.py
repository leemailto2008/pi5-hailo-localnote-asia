# -*- coding: utf-8 -*-
"""HailoRT 5.5.0 切換用的環境變數：PI5_HAILO_MODEL 換 LLM、PI5_WHISPER_HEF 排在 Whisper HEF 候選第一個；沒設時和原本一樣。"""
import importlib
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _reload(name, monkeypatch, **env):
    for k in ("PI5_HAILO_MODEL", "PI5_WHISPER_HEF", "PI5_HAILO_PROMPT_ESCAPE"):
        monkeypatch.delenv(k, raising=False)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    sys.modules.pop(name, None)
    return importlib.import_module(name)


@pytest.fixture(autouse=True)
def _paths(monkeypatch):
    monkeypatch.syspath_prepend(os.path.join(ROOT, "code_dispatcher"))
    monkeypatch.syspath_prepend(ROOT)
    yield
    for name in ("llm_backend", "hailo_whisper.engine"):
        sys.modules.pop(name, None)


def test_hailo_model_default_and_override(monkeypatch):
    assert _reload("llm_backend", monkeypatch).HAILO_MODEL == "qwen3:1.7b"
    lb = _reload("llm_backend", monkeypatch, PI5_HAILO_MODEL="qwen3:4b")
    assert lb.HAILO_MODEL == "qwen3:4b" and lb.HAILO_BACKEND.model == "qwen3:4b"
    assert _reload("llm_backend", monkeypatch, PI5_HAILO_MODEL="  ").HAILO_MODEL == "qwen3:1.7b"


def test_whisper_hef_env_goes_first(monkeypatch):
    default = _reload("hailo_whisper.engine", monkeypatch).HailoWhisperEngine.CANDIDATE_HEF_PATHS
    assert default[0] == "/home/pi/models/hailo10h/Whisper-Small.hef"
    eng = _reload("hailo_whisper.engine", monkeypatch, PI5_WHISPER_HEF="/x/Whisper-Small-550.hef")
    assert eng.HailoWhisperEngine.CANDIDATE_HEF_PATHS == ["/x/Whisper-Small-550.hef"] + default


def test_prompt_escape_switch(monkeypatch):
    msgs = [{"role": "user", "content": "a\nb\x07"}]
    lb = _reload("llm_backend", monkeypatch)
    assert lb.HAILO_BACKEND.build_chat_payload(msgs, stream=False)["messages"][0]["content"] == "a\\nb"   # 5.3.0：預先跳脫
    monkeypatch.setenv("PI5_HAILO_PROMPT_ESCAPE", "0")
    sys.modules.pop("llm_backend", None)
    lb = importlib.import_module("llm_backend")
    assert lb.HAILO_BACKEND.build_chat_payload(msgs, stream=False)["messages"][0]["content"] == "a\nb"
    assert lb.CPU_BACKEND.build_chat_payload(msgs, stream=False)["messages"][0]["content"] == "a\nb\x07"
