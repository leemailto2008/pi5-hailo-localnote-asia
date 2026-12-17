"""P195：補 tools/mutants/multi_client_mutants.py 跑 tests/test_multi_client.py 時存活或卡住的突變 (main.py 行號＝d46b51f)。
  M01 刪 switch_network_mode 的 _refuse_while_recording (603)          → test_network_switch_endpoint_refused_while_recording
  M16／M17 post_demo_regenerate 拿掉 except JobBusyError／409 改 400 (2313) → test_regenerate_busy_returns_409_with_owner
  M19 post_demo_record 拿掉「會議沒在錄／整理」條件 (2104)             → test_record_while_meeting_recording_says_owner_not_mic_busy
  M20 拿掉 _region_lock.locked() 檢查 (2160)：原測試會永遠卡住       → test_region_lock_busy_fails_fast (2 秒內失敗，不卡)
只用 monkeypatch／假物件，不碰網路、藍牙、麥克風；突變版跑到後面的程式也只會呼叫假的 hotspot_controller。
Mac 上跑過；未在 Windows／Pi 驗證。"""
import asyncio
import os

import pytest

os.environ.setdefault("XDG_RUNTIME_DIR", "/run/user/1000")

from fastapi import HTTPException  # noqa: E402
from starlette.requests import Request  # noqa: E402

import main as main_mod  # noqa: E402
import meeting_minutes as mm  # noqa: E402


@pytest.fixture(autouse=True)
def _clear_pi5_env(monkeypatch):
    for k in list(os.environ):
        if k.startswith("PI5_"):
            monkeypatch.delenv(k, raising=False)


def make_request(cid: str = "", name: str = "") -> Request:
    headers = []
    if cid:
        headers.append((b"x-ln-client", cid.encode()))
    if name:
        headers.append((b"x-ln-client-name", name.encode()))
    return Request({"type": "http", "method": "POST", "path": "/", "headers": headers, "query_string": b""})


OWNER = {"cid": "aaa1", "name": "Andrew", "since": 1797390000.0, "action": "record"}


@pytest.mark.parametrize("mode", ["ap", "sta"])
def test_network_switch_endpoint_refused_while_recording(monkeypatch, mode):
    """/api/network/switch (舊的網路端點) 錄音中也要 409，而且不能呼叫切換。"""
    import hotspot_controller
    import voice_streaming
    calls = []
    monkeypatch.setattr(hotspot_controller, "switch_to_ap", lambda timeout_sec=180: calls.append("ap"))
    monkeypatch.setattr(hotspot_controller, "switch_to_sta", lambda: calls.append("sta"))
    monkeypatch.setattr(voice_streaming, "is_any_recording_active", lambda: True)
    with pytest.raises(HTTPException) as ei:
        main_mod.switch_network_mode(main_mod.NetworkSwitchRequest(target_mode=mode))
    assert ei.value.status_code == 409 and ei.value.detail == main_mod.NET_RECORDING_DETAIL
    assert calls == []
    monkeypatch.setattr(voice_streaming, "is_any_recording_active", lambda: False)   # 沒在錄：照常切 (假的)
    assert main_mod.switch_network_mode(main_mod.NetworkSwitchRequest(target_mode=mode))["switched_to"] == mode
    assert calls == [mode]


@pytest.mark.parametrize("state", ["recording", "processing"])
def test_regenerate_busy_returns_409_with_owner(monkeypatch, state):
    """重新整理紀要：錄音／整理中 JobBusyError → 409，detail 寫是誰開始的；沒有逐字稿這類一般錯誤照舊 400。"""
    fake = mm.MeetingJobManager()
    fake.result = mm.MeetingResult(job="m_1", started_at="2026-12-17 10:00", transcript="今天開會討論預算")
    fake.status = mm.JobStatus(state=state, job="m_1")
    fake.job_owner = dict(OWNER)
    monkeypatch.setattr(mm, "minutes_manager", fake)
    with pytest.raises(HTTPException) as ei:
        asyncio.run(main_mod.post_demo_regenerate(make_request("bbb2", "iPhone")))
    assert ei.value.status_code == 409 and "Andrew" in ei.value.detail
    assert fake.job_owner["name"] == "Andrew"            # 輸的那個人沒有蓋掉 owner
    fake.result = None
    fake.status = mm.JobStatus(state="idle")
    with pytest.raises(HTTPException) as ei:
        asyncio.run(main_mod.post_demo_regenerate(make_request("bbb2", "iPhone")))
    assert ei.value.status_code == 400


def test_record_while_meeting_recording_says_owner_not_mic_busy(monkeypatch):
    """會議錄音中 (is_any_recording_active 也是 True) 再按開始：409 要寫「Andrew 在…開始」，不是麥克風忙碌那句。"""
    import voice_streaming
    fake = mm.MeetingJobManager()
    fake.status = mm.JobStatus(state="recording", job="m_1")
    fake.job_owner = dict(OWNER)
    monkeypatch.setattr(mm, "minutes_manager", fake)
    assert voice_streaming.is_any_recording_active() is True   # 真的 is_any_recording_active 看會議狀態
    with pytest.raises(HTTPException) as ei:
        asyncio.run(main_mod.post_demo_record(main_mod.DemoRecordRequest(seconds=60), make_request("bbb2", "iPhone")))
    assert ei.value.status_code == 409
    assert ei.value.detail != main_mod.MIC_BUSY_DETAIL and "Andrew" in ei.value.detail


def test_region_lock_busy_fails_fast(monkeypatch):
    """已有局部轉錄在跑：第二個要馬上 409，不能排隊等鎖 (拿掉 locked() 檢查時，這裡 2 秒內失敗而不是卡住)。"""
    import voice_streaming
    monkeypatch.setattr(voice_streaming, "is_any_recording_active", lambda: False)
    req = main_mod.RegionTranscribeRequest(start_sec=0.0, end_sec=2.0)

    async def scenario():
        lock = asyncio.Lock()
        monkeypatch.setattr(main_mod, "_region_lock", lock)   # 每次用新的鎖，不和別的測試共用
        async with lock:
            try:
                await asyncio.wait_for(main_mod.post_transcribe_region(req), timeout=2.0)
            except HTTPException as e:
                return e
            except asyncio.TimeoutError:
                return "timeout"
        return None

    err = asyncio.run(scenario())
    assert isinstance(err, HTTPException), err
    assert err.status_code == 409 and err.detail == main_mod.REGION_BUSY_DETAIL
