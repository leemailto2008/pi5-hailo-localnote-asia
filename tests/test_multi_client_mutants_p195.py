"""P195：補 tools/mutants/multi_client_mutants.py 跑 tests/test_multi_client.py 時存活或卡住的突變 (main.py 行號＝d46b51f)。
  M01 刪 switch_network_mode 的 _refuse_while_recording (603)          → test_network_switch_endpoint_refused_while_recording
  M16／M17 post_demo_regenerate 拿掉 except JobBusyError／409 改 400 (2313) → test_regenerate_busy_returns_409_with_owner
  M19 post_demo_record 拿掉「會議沒在錄／整理」條件 (2104)             → test_record_while_meeting_recording_says_owner_not_mic_busy
  M20 拿掉 _region_lock.locked() 檢查 (2160)：原測試會永遠卡住       → test_region_lock_busy_fails_fast (2 秒內失敗，不卡)
P195b (mac dr 抽查存活的 4 個)：
  M25 post_demo_record 條件只看 recording (2104)：整理中＋舊語音串流 → MIC_BUSY → test_record_while_meeting_processing_says_owner_not_mic_busy
  M26 post_transcribe_region 不拿 _region_lock (2162)               → test_region_lock_held_while_first_runs
  M27／M28 start_record／regenerate 的 owner 改 None (2107／2311)    → test_record_and_regenerate_remember_owner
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


def test_record_while_meeting_processing_says_owner_not_mic_busy(monkeypatch):
    """P195b M25：紀要整理中 (processing)、舊語音串流也在錄，再按開始：409 要寫「盒子正在整理（Andrew…）」，不是麥克風忙碌那句。"""
    import voice_streaming
    fake = mm.MeetingJobManager()
    fake.status = mm.JobStatus(state="processing", job="m_1")
    fake.job_owner = dict(OWNER)
    monkeypatch.setattr(mm, "minutes_manager", fake)
    monkeypatch.setattr(voice_streaming, "is_any_recording_active", lambda: True)   # 舊的語音串流在錄
    with pytest.raises(HTTPException) as ei:
        asyncio.run(main_mod.post_demo_record(main_mod.DemoRecordRequest(seconds=60), make_request("bbb2", "iPhone")))
    assert ei.value.status_code == 409
    assert ei.value.detail != main_mod.MIC_BUSY_DETAIL
    assert "整理" in ei.value.detail and "Andrew" in ei.value.detail
    assert fake.job_owner["name"] == "Andrew"


def test_region_lock_held_while_first_runs(monkeypatch):
    """P195b M26：第一個局部轉錄還在跑時，第二個要立刻 409 REGION_BUSY；第一個結束後，第三個可以進。"""
    import voice_streaming
    monkeypatch.setattr(voice_streaming, "is_any_recording_active", lambda: False)
    req = main_mod.RegionTranscribeRequest(start_sec=0.0, end_sec=2.0)
    calls = []

    async def scenario():
        monkeypatch.setattr(main_mod, "_region_lock", asyncio.Lock())   # 每次用新的鎖，不和別的測試共用
        release = asyncio.Event()
        entered = asyncio.Event()

        async def fake_transcribe_region(job_id=None, start_sec=0.0, end_sec=0.0):
            calls.append((start_sec, end_sec))
            entered.set()
            await release.wait()
            return {"text": f"#{len(calls)}"}

        monkeypatch.setattr(mm.minutes_manager, "transcribe_region", fake_transcribe_region)
        first = asyncio.ensure_future(main_mod.post_transcribe_region(req))
        await asyncio.wait_for(entered.wait(), 2.0)                     # 第一個已經進到辨識
        try:
            await asyncio.wait_for(main_mod.post_transcribe_region(req), 2.0)
            second = "沒擋"
        except HTTPException as e:
            second = e
        except asyncio.TimeoutError:
            second = "timeout"
        release.set()
        r1 = await asyncio.wait_for(first, 2.0)
        r3 = await asyncio.wait_for(main_mod.post_transcribe_region(req), 2.0)   # 已釋放：可以進
        return second, r1, r3

    second, r1, r3 = asyncio.run(scenario())
    assert isinstance(second, HTTPException), second
    assert second.status_code == 409 and second.detail == main_mod.REGION_BUSY_DETAIL
    assert r1 == {"text": "#1"} and r3 == {"text": "#2"}
    assert len(calls) == 2


@pytest.mark.parametrize("endpoint", ["record", "regenerate"])
def test_record_and_regenerate_remember_owner(monkeypatch, endpoint):
    """P195b M27／M28：開始錄音、重新整理時，要把按的人 (x-ln-client／x-ln-client-name) 交給 minutes_manager，不是 None (訪客)。"""
    import client_presence
    import voice_streaming
    monkeypatch.setattr(voice_streaming, "is_any_recording_active", lambda: False)
    fake = mm.MeetingJobManager()
    got = []

    async def fake_start_record(seconds, bypass_summary=None, owner=None):
        got.append(owner)
        return "m_rec"

    async def fake_regenerate(owner=None):
        got.append(owner)
        return "m_regen"

    monkeypatch.setattr(fake, "start_record", fake_start_record)
    monkeypatch.setattr(fake, "regenerate", fake_regenerate)
    monkeypatch.setattr(mm, "minutes_manager", fake)
    announced = []
    monkeypatch.setattr(client_presence, "announce", lambda kind, who, **kw: announced.append((kind, who.name)))
    request = make_request("bbb2", "iPhone%20Ann")   # 網頁送的名稱是 encodeURIComponent 過的
    if endpoint == "record":
        res = asyncio.run(main_mod.post_demo_record(main_mod.DemoRecordRequest(seconds=60), request))
        assert res == {"job": "m_rec"}
    else:
        res = asyncio.run(main_mod.post_demo_regenerate(request))
        assert res == {"job": "m_regen"}
    assert len(got) == 1 and got[0] is not None, got
    assert got[0]["cid"] == "bbb2" and got[0]["name"] == "iPhone Ann"
    assert announced and announced[0][1] == "iPhone Ann"
