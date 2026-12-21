# -*- coding: utf-8 -*-
"""Hailo 回「LLM not loaded」時自動重置 NPU 群組 (12-02 .228：模型載入失敗後 hailo-ollama 一直回這個，重啟 hailo-ollama 才好)。"""
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "code_dispatcher"))

import llm_backend as lb  # noqa: E402
import npu_share  # noqa: E402

NOT_LOADED = "server=oatpp/1.4.0\ncode=500\ndescription=Internal Server Error\nstacktrace:\n  - LLM not loaded\n"


@pytest.fixture
def heals(monkeypatch):
    calls = []
    monkeypatch.setattr(npu_share, "heal_not_loaded", lambda reason, prewarm=None: calls.append((reason, prewarm)) or True)
    return calls


def test_not_loaded_from_hailo_triggers_heal(heals):
    err = lb._http_error(lb.HAILO_BACKEND, 500, NOT_LOADED)
    assert isinstance(err, lb.LLMError) and "HTTP 500" in str(err) and "LLM not loaded" in str(err)
    assert len(heals) == 1 and heals[0][1] is lb.prewarm_hailo
    lb._http_error(lb.HAILO_BACKEND, 500, NOT_LOADED.encode())          # 串流回應的 body 是 bytes
    assert len(heals) == 2


@pytest.mark.parametrize("backend, status, body", [
    (lambda: lb.CPU_BACKEND, 500, NOT_LOADED),                          # CPU Ollama 不管
    (lambda: lb.HAILO_BACKEND, 500, "Failed to render prompt (status=8)"),
    (lambda: lb.HAILO_BACKEND, 404, NOT_LOADED),
])
def test_other_errors_do_not_heal(heals, backend, status, body):
    lb._http_error(backend(), status, body)
    assert heals == []


def test_heal_is_rate_limited(monkeypatch):
    resets = []

    class SyncThread:
        def __init__(self, target, daemon, name):
            self.target = target

        def start(self):
            self.target()
    monkeypatch.setattr(npu_share.threading, "Thread", SyncThread)
    monkeypatch.setattr(npu_share, "reset_group", lambda reason, prewarm=None: resets.append(reason) or True)
    monkeypatch.setitem(npu_share._reset_state, "running", False)
    monkeypatch.setitem(npu_share._reset_state, "last_time", None)
    assert npu_share.heal_not_loaded("a") is True
    assert npu_share.heal_not_loaded("b") is False          # HEAL_MIN_INTERVAL_SEC 內不再重置
    assert resets == ["a"] and npu_share._reset_state["running"] is False


class _Resp:
    def __init__(self, status, text=""):
        self.status_code, self.text = status, text


def _prewarm_rig(monkeypatch, resp, order):
    monkeypatch.setattr(lb, "is_backend_healthy", lambda b, force_refresh=False: True)
    monkeypatch.setattr(lb, "_free_npu_for_llm", lambda: order.append("free"))
    monkeypatch.setattr(lb.requests, "post", lambda url, json=None, timeout=None: order.append("post") or resp)


def test_prewarm_frees_npu_before_loading(monkeypatch, heals):
    """12-21 .228：錄完 Whisper 還 hold 著 NPU 時閒置保溫就送 → 載入 4B 失敗 (status=74)。prewarm 也要先請 STT 子行程放開 NPU。"""
    order = []
    _prewarm_rig(monkeypatch, _Resp(200), order)
    assert lb.prewarm_hailo(wait_ready_sec=1) is True
    assert order == ["free", "post"] and heals == []


def test_prewarm_not_loaded_triggers_heal(monkeypatch, heals, capsys):
    """12-21 .228：載入失敗後 hailo-ollama 一直回「LLM not loaded」，閒置保溫原本只記失敗，要等下一場開錄重啟才好 → 也走背景重置。"""
    order = []
    _prewarm_rig(monkeypatch, _Resp(500, NOT_LOADED), order)
    assert lb.prewarm_hailo(wait_ready_sec=1) is False
    assert len(heals) == 1 and heals[0][1] is lb.prewarm_hailo
    assert "Hailo prewarm HTTP 500" in capsys.readouterr().out


def test_prewarm_other_error_does_not_heal(monkeypatch, heals):
    order = []
    _prewarm_rig(monkeypatch, _Resp(500, "Expected::expect() failed with status=74."), order)
    assert lb.prewarm_hailo(wait_ready_sec=1) is False and heals == []

