"""閒置保溫「開始時閒置」到真送請求之間開始錄音：不送 (4B 不在錄音中載入) (PC 12-24，Mac P250 提醒 3)。

main._alt_llm_keep_warm_loop 在迴圈開頭讀 _npu_pause_reason()，閒置才保溫；之後 llm_backend.prewarm_hailo 還要
(1) 等 hailo-ollama 就緒 (最多 wait_ready_sec，每秒看一次)、(2) _free_npu_for_llm() 請 STT 放開 NPU，才送 1 token 請求 (載 4B 約 70 s)。
這段期間開始錄音，原本照送 → 4B 在錄音中載入 (設計上錄音中不載 4B；要用 Whisper 的場次還會被開錄的重啟打斷)。
修法：prewarm_hailo 選填 should_abort，等就緒的每一輪與放開 NPU 之後再看一次；要放棄就回 None (沒送)。保溫迴圈只在閒置保溫時傳，
拿到 None 不退避 (閒下來再試)。其他呼叫點 (開機預熱、錄完寫紀要前重載) 不傳，行為不變。
"""
import sys
import types

import pytest

import main as main_mod  # noqa: E402  (tests/conftest.py 把 code_dispatcher 放到 sys.path 最前面)
import llm_backend  # noqa: E402
import npu_share  # noqa: E402


class _Stop(Exception):
    pass


class _Rig:
    """假時鐘＋假 hailo-ollama：healthy_after＝第幾次健康檢查起就緒；rec_at＝假時鐘到這秒起開始錄音 (rec_until 之後結束)。"""

    def __init__(self, healthy_after=0, rec_at=None, rec_until=None, free_starts_rec=False, health_starts_rec=False):
        self.clock = 0.0
        self.health_calls = 0
        self.healthy_after = healthy_after
        self.rec_at = rec_at
        self.rec_until = rec_until
        self.free_starts_rec = free_starts_rec
        self.health_starts_rec = health_starts_rec
        self.free_calls = 0
        self.rec_forced = False
        self.posts = []

    def recording(self):
        if self.rec_forced:
            return True
        if self.rec_at is None:
            return False
        return self.rec_at <= self.clock and (self.rec_until is None or self.clock < self.rec_until)

    def healthy(self, backend, force_refresh=False):
        self.health_calls += 1
        if self.health_starts_rec:
            self.rec_forced = True   # 健康檢查 (一次 HTTP) 這段時間開始錄音
        return self.health_calls > self.healthy_after

    def sleep(self, s):
        self.clock += s

    def free_npu(self):
        self.free_calls += 1
        if self.free_starts_rec:
            self.rec_forced = True   # 放開 NPU 等 STT 鎖的這段時間開始錄音

    def post(self, url, json=None, timeout=None):
        self.posts.append(self.clock)
        return types.SimpleNamespace(status_code=200, text="ok")


def _install_llm(monkeypatch, rig):
    monkeypatch.setattr(llm_backend, "time", types.SimpleNamespace(sleep=rig.sleep, monotonic=lambda: rig.clock, time=lambda: rig.clock,
                                                                   perf_counter=lambda: rig.clock))
    monkeypatch.setattr(llm_backend, "is_backend_healthy", rig.healthy)
    monkeypatch.setattr(llm_backend, "_free_npu_for_llm", rig.free_npu)
    monkeypatch.setattr(llm_backend.requests, "post", rig.post)


# ------------------------------------------------------------------ prewarm_hailo 本身

def test_prewarm_without_abort_unchanged(monkeypatch):
    """不給 should_abort：等就緒、送請求 (原本行為)；錄音中也照送。"""
    rig = _Rig(healthy_after=3, rec_at=1.0)
    _install_llm(monkeypatch, rig)
    assert llm_backend.prewarm_hailo(wait_ready_sec=30.0, timeout=240.0) is True
    assert len(rig.posts) == 1


def test_prewarm_abort_during_wait_ready(monkeypatch):
    """等 hailo-ollama 就緒的時候開始錄音：不送、回 None。"""
    rig = _Rig(healthy_after=3, rec_at=1.0)
    _install_llm(monkeypatch, rig)
    assert llm_backend.prewarm_hailo(wait_ready_sec=30.0, timeout=240.0, should_abort=rig.recording) is None
    assert rig.posts == []


def test_prewarm_abort_during_wait_never_ready_is_none_not_false(monkeypatch):
    """等就緒的時候開始錄音、hailo-ollama 又一直沒就緒：回 None (沒送、迴圈不退避)，不是等到逾時回 False (會被當真失敗退避 600 s)。"""
    rig = _Rig(healthy_after=10_000, rec_at=1.0)
    _install_llm(monkeypatch, rig)
    assert llm_backend.prewarm_hailo(wait_ready_sec=30.0, timeout=240.0, should_abort=rig.recording) is None
    assert rig.posts == [] and rig.clock < 30.0


def test_prewarm_ready_at_once_abort_before_free(monkeypatch):
    """hailo-ollama 第一次健康檢查就就緒 (等待迴圈不跑)、檢查這段時間開始錄音：不放開 NPU (別先把 Whisper 放掉)、不送、回 None。"""
    rig = _Rig(healthy_after=0, health_starts_rec=True)
    _install_llm(monkeypatch, rig)
    assert llm_backend.prewarm_hailo(wait_ready_sec=30.0, timeout=240.0, should_abort=rig.recording) is None
    assert rig.posts == [] and rig.free_calls == 0


def test_prewarm_abort_after_free_npu(monkeypatch):
    """hailo-ollama 已就緒、放開 NPU 的時候開始錄音：不送、回 None。"""
    rig = _Rig(healthy_after=0, free_starts_rec=True)
    _install_llm(monkeypatch, rig)
    assert llm_backend.prewarm_hailo(wait_ready_sec=30.0, timeout=240.0, should_abort=rig.recording) is None
    assert rig.posts == []


def test_prewarm_no_abort_sends(monkeypatch):
    """should_abort 一直是 False：照送、回 True。"""
    rig = _Rig(healthy_after=2)
    _install_llm(monkeypatch, rig)
    assert llm_backend.prewarm_hailo(wait_ready_sec=30.0, timeout=240.0, should_abort=lambda: False) is True
    assert len(rig.posts) == 1


def test_prewarm_not_ready_still_false(monkeypatch):
    """沒開始錄音但 hailo-ollama 一直沒就緒：照舊回 False (真的失敗，保溫迴圈退避)。"""
    rig = _Rig(healthy_after=10_000)
    _install_llm(monkeypatch, rig)
    assert llm_backend.prewarm_hailo(wait_ready_sec=5.0, timeout=240.0, should_abort=lambda: False) is False
    assert rig.posts == []


# ------------------------------------------------------------------ 保溫迴圈

def _drive_loop(monkeypatch, rig, checks):
    """跑保溫迴圈 checks 次檢查 (每次 sleep ALT_WARM_CHECK_S)；_npu_pause_reason 照 rig.recording()。"""
    n = [0]

    def loop_sleep(s):
        n[0] += 1
        if n[0] > checks:
            raise _Stop()
        rig.clock += s

    monkeypatch.setattr(main_mod, "time", types.SimpleNamespace(sleep=loop_sleep, monotonic=lambda: rig.clock, time=lambda: rig.clock))
    monkeypatch.setattr(main_mod, "_npu_pause_reason", lambda: "recording" if rig.recording() else None)
    monkeypatch.setattr(main_mod, "_next_meeting_keeps_llm", lambda: True)
    if hasattr(main_mod, "_next_meeting_warm_llm"):
        monkeypatch.setattr(main_mod, "_next_meeting_warm_llm", lambda: True)
    monkeypatch.setattr(npu_share, "alt_llm_warm_needed", lambda want, paused: want and not paused and not rig.posts)
    monkeypatch.setattr(npu_share, "alt_llm_refresh_while_recording", lambda keeps: False)
    monkeypatch.setattr(npu_share, "prefetch_after_warm_load", lambda took, active: None)
    monkeypatch.setattr(llm_backend, "hailo_model", lambda: "qwen3:4b")
    monkeypatch.setitem(sys.modules, "voice_streaming", types.SimpleNamespace(is_any_recording_active=rig.recording))
    with pytest.raises(_Stop):
        main_mod._alt_llm_keep_warm_loop()


def test_loop_recording_starts_during_wait_no_send_then_retry(monkeypatch):
    """檢查 1 (t＝60)：閒置、hailo-ollama 還沒就緒；等待中 t＝61 開始錄音 → 不送。錄音到 t＝200 結束；
    下一次閒置檢查 (t＝240) 照常保溫送出 (沒退避 600 s)。"""
    rig = _Rig(healthy_after=3, rec_at=61.0, rec_until=200.0)
    _install_llm(monkeypatch, rig)
    _drive_loop(monkeypatch, rig, checks=4)
    assert rig.posts, "閒下來後要再保溫"
    assert all(not (61.0 <= t < 200.0) for t in rig.posts), f"錄音中送了保溫請求：{rig.posts}"
    assert rig.posts[0] < 60.0 + npu_share.ALT_WARM_FAIL_BACKOFF_S


def test_loop_refresh_while_recording_still_sends(monkeypatch):
    """錄音中續命 (開頭就在錄音、續命判斷要送) 不帶 should_abort：照送 (原本行為)。"""
    rig = _Rig(healthy_after=0, rec_at=0.0)
    _install_llm(monkeypatch, rig)
    seen = []
    real = llm_backend.prewarm_hailo

    def spy(*a, **k):
        seen.append(k.get("should_abort"))
        return real(*a, **k)
    monkeypatch.setattr(llm_backend, "prewarm_hailo", spy)
    _drive_loop(monkeypatch, rig, checks=1)
    monkeypatch.setattr(npu_share, "alt_llm_refresh_while_recording", lambda keeps: True)
    n = [0]

    def loop_sleep(s):
        n[0] += 1
        if n[0] > 1:
            raise _Stop()
        rig.clock += s
    monkeypatch.setattr(main_mod, "time", types.SimpleNamespace(sleep=loop_sleep, monotonic=lambda: rig.clock, time=lambda: rig.clock))
    with pytest.raises(_Stop):
        main_mod._alt_llm_keep_warm_loop()
    assert seen == [None] and len(rig.posts) == 1


def test_loop_idle_warm_sends(monkeypatch):
    """一直閒置：第一次檢查就送 (原本行為)。"""
    rig = _Rig(healthy_after=0)
    _install_llm(monkeypatch, rig)
    _drive_loop(monkeypatch, rig, checks=2)
    assert len(rig.posts) == 1 and rig.posts[0] == 60.0
