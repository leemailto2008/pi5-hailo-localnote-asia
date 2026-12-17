"""12-16 Andrew：盒子可以多人同時開網頁，多人同時按會出問題。
身分 (client_presence)、連線人數 (ws_manager.presence)、這場是誰開始的 (status.owner)、同時按開始只有一個成功 (409)、
錄音中動藍牙／網路回 409、同一份翻譯只做一次、/bak01 舊版面。"""
import asyncio
import json
import os

import pytest

os.environ.setdefault("XDG_RUNTIME_DIR", "/run/user/1000")

from fastapi import HTTPException  # noqa: E402
from starlette.datastructures import Headers  # noqa: E402
from starlette.requests import Request  # noqa: E402

import client_presence as cp  # noqa: E402
import main as main_mod  # noqa: E402
import meeting_minutes as mm  # noqa: E402
import ws_manager as wm  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def run(coro):
    return asyncio.run(coro)


def make_request(cid: str = "", name: str = "") -> Request:
    headers = []
    if cid:
        headers.append((b"x-ln-client", cid.encode()))
    if name:
        headers.append((b"x-ln-client-name", name.encode()))
    return Request({"type": "http", "method": "POST", "path": "/", "headers": headers, "query_string": b""})


# ---- 身分 ----
def test_who_from_headers_decodes_and_sanitizes():
    who = cp.who_from(Headers({"X-LN-Client": "abc_123", "X-LN-Client-Name": "%E6%9C%83%E8%AD%B0%E5%AE%A4%20iPad"}))
    assert who == cp.Who(cid="abc_123", name="會議室 iPad")
    assert cp.who_from(None) == cp.Who()
    assert cp.clean_cid("../x") == "" and cp.clean_cid("a" * 41) == ""
    assert cp.clean_name("") == cp.GUEST_NAME
    assert cp.clean_name("%3Cb%3Ehi%3C%2Fb%3E\x07") == "b" + "hi" + "/b"   # 拿掉 <> 與控制字元
    assert len(cp.clean_name("x" * 100)) == cp.NAME_MAX
    assert cp.clean_name("%E6%9C") == cp.GUEST_NAME                        # 壞掉的 UTF-8 → 訪客


# ---- 同一個工作只做一次 ----
def test_single_flight_coalesces_concurrent_calls():
    calls = []

    async def work():
        calls.append(1)
        await asyncio.sleep(0.05)
        return {"text": "ok"}

    async def scenario():
        a, b = await asyncio.gather(cp.single_flight("k", work), cp.single_flight("k", work))
        c = await cp.single_flight("k", work)   # 做完之後再呼叫＝重新做
        return a, b, c

    a, b, c = run(scenario())
    assert a == b == c == {"text": "ok"} and len(calls) == 2
    assert cp.inflight_count() == 0


def test_single_flight_shares_exception():
    async def boom():
        await asyncio.sleep(0.02)
        raise RuntimeError("LLM down")

    async def scenario():
        return await asyncio.gather(cp.single_flight("e", boom), cp.single_flight("e", boom), return_exceptions=True)

    r1, r2 = run(scenario())
    assert isinstance(r1, RuntimeError) and isinstance(r2, RuntimeError)
    assert cp.inflight_count() == 0


# ---- 連線人數 ----
class FakeWS:
    def __init__(self):
        self.sent = []

    async def accept(self):
        pass

    async def send_text(self, payload: str):
        self.sent.append(payload)

    async def close(self, code: int = 1000):
        pass


def test_presence_counts_people_not_tabs():
    async def scenario():
        m = wm.ConnectionManager()
        a1, a2, b, g1, g2 = FakeWS(), FakeWS(), FakeWS(), FakeWS(), FakeWS()
        await m.connect(a1, {"cid": "aaa1", "name": "Andrew"})
        await m.connect(a2, {"cid": "aaa1", "name": "Andrew"})     # 同一個瀏覽器第二個分頁
        await m.connect(b, {"cid": "bbb2", "name": "iPhone·BB"})
        await m.connect(g1)                                        # 舊頁面沒帶身分＝各算一位訪客
        await m.connect(g2)
        p = m.presence()
        await m.broadcast_presence()
        await m.disconnect(g2)
        return p, m.presence(), json.loads(b.sent[-1])

    p, after, msg = run(scenario())
    assert p["count"] == 4
    assert p["clients"][0] == {"cid": "aaa1", "name": "Andrew", "tabs": 2}
    assert [c["name"] for c in p["clients"]].count("訪客") == 2
    assert after["count"] == 3
    assert msg["type"] == "presence" and msg["data"]["count"] == 4


# ---- 這場是誰開始的、同時按開始 ----
def test_start_record_busy_raises_with_owner():
    job = mm.MeetingJobManager()
    job.status = mm.JobStatus(state="recording", job="m_1")
    job.job_owner = {"cid": "aaa1", "name": "Andrew", "since": 1797390000.0, "action": "record"}
    with pytest.raises(mm.JobBusyError, match="Andrew 在 .* 開始"):
        run(job.start_record(60, owner={"cid": "bbb2", "name": "iPhone·BB"}))
    payload = job.status_payload()
    assert payload["owner"]["name"] == "Andrew" and payload["state"] == "recording"
    job.job_owner = {}
    assert job.status_payload()["owner"] is None


def test_record_endpoint_returns_409_when_busy(monkeypatch):
    fake = mm.MeetingJobManager()
    fake.status = mm.JobStatus(state="processing", job="m_1")
    fake.job_owner = {"cid": "aaa1", "name": "Andrew", "since": 1797390000.0, "action": "record"}
    monkeypatch.setattr(mm, "minutes_manager", fake)
    with pytest.raises(HTTPException) as ei:
        run(main_mod.post_demo_record(main_mod.DemoRecordRequest(seconds=60), make_request("bbb2", "iPhone")))
    assert ei.value.status_code == 409 and "Andrew" in ei.value.detail and "整理" in ei.value.detail


def test_cancel_and_finish_say_who(monkeypatch):
    job = mm.MeetingJobManager()
    monkeypatch.setattr(job, "notify_status_update", lambda: None)
    job.status = mm.JobStatus(state="recording", job="m_1")
    res = run(job.finish_recording_early(by="iPhone·BB"))
    assert res["status"] == "finishing_early" and job.status.msg.startswith("⏹️ iPhone·BB 按了提前結束")
    run(job.cancel_current_job(by="iPhone·BB"))
    assert job.status.state == "idle" and "iPhone·BB" in job.status.msg
    run(job.cancel_current_job())
    assert job.status.msg == "任務已由使用者手動中斷取消。"   # 腳本／舊頁面沒帶身分：照舊


# ---- 錄音中不能動藍牙／網路 ----
def test_bt_and_network_refused_while_recording(monkeypatch):
    import voice_streaming
    monkeypatch.setattr(voice_streaming, "is_any_recording_active", lambda: True)
    for call in (lambda: main_mod.scan_bt_devices(),
                 lambda: main_mod.disconnect_bt_device(),
                 lambda: main_mod.connect_bt_device(None),
                 lambda: main_mod.pair_bt_device(main_mod.BTPairRequest(target="AA:BB:CC:DD:EE:FF")),
                 lambda: main_mod.remove_bt_device(main_mod.BTRemoveRequest(mac="AA:BB:CC:DD:EE:FF")),
                 lambda: main_mod.post_demo_net_switch(main_mod.DemoNetSwitchRequest(mode="ap"))):
        with pytest.raises(HTTPException) as ei:
            call()
        assert ei.value.status_code == 409


# ---- 頁面 ----
def test_bak01_page_and_presence_endpoint():
    resp = main_mod.get_bak01_ui()
    body = resp.body.decode("utf-8")
    assert resp.status_code == 200 and "bak01" in body and 'id="recBtn"' in body
    assert "LN_CLIENT" not in body                         # 舊版面原樣，只改標題
    assert main_mod.get_presence()["count"] >= 0


def test_ui_has_multi_client_pieces():
    html = open(os.path.join(ROOT, "code_dispatcher", "ui.html"), encoding="utf-8").read()
    for needle in ("window.LN_CLIENT", "X-LN-Client", "X-LN-Client-Name", "/ws/status?cid=",
                   "msg.type === 'presence'", "msg.type === 'activity'", 'id="presencePill"', 'id="ownerBanner"',
                   'id="setCard"', "function handleActivity", "function renderOwnerBanner", "refreshStatusNow();",
                   "api('/api/presence').then(renderPresence)",
                   "if (!wsConnected) { loadLiveAsr(); loadLiveTranslate(); loadMicPref(); }"):
        assert needle in html, needle
    # 開始錄音：後端答應後才清畫面 (兩人同時按，輸的那個畫面不被清掉)
    click = html[html.index("el.recBtn.addEventListener('click'"):]
    click = click[:click.index("\n});")]
    assert click.index("await api(API.record") < click.index("clearPreviousOutputs()")


def test_e2e_script_identifies_itself():
    """e2e 帶身分標頭：網頁上 owner 顯示「e2e 自動測試」，後端解析得出來。"""
    import sys
    sys.path.insert(0, os.path.join(ROOT, "tools", "e2e"))
    import e2e
    who = cp.who_from(Headers(e2e.CLIENT_HEADERS))
    assert who == cp.Who(cid="e2e", name="e2e 自動測試")


def test_region_transcribe_refused_while_recording_or_busy(monkeypatch):
    """局部轉錄：錄音中 409 (可能退到 CPU，會搶錄音)；已有一個在跑時 409 (不同時跑兩個辨識)。"""
    import voice_streaming
    req = main_mod.RegionTranscribeRequest(start_sec=0.0, end_sec=2.0)
    monkeypatch.setattr(voice_streaming, "is_any_recording_active", lambda: True)
    with pytest.raises(HTTPException) as ei:
        run(main_mod.post_transcribe_region(req))
    assert ei.value.status_code == 409 and "錄音中" in ei.value.detail
    monkeypatch.setattr(voice_streaming, "is_any_recording_active", lambda: False)

    async def busy():
        async with main_mod._region_lock:
            with pytest.raises(HTTPException) as ei2:
                # 拿掉 locked() 檢查時會在 async with _region_lock 等鎖 → 加時限讓它失敗而不是卡住整份測試 (P195 突變 M20)
                await asyncio.wait_for(main_mod.post_transcribe_region(req), timeout=5)
            return ei2.value

    err = run(busy())
    assert err.status_code == 409 and err.detail == main_mod.REGION_BUSY_DETAIL


def test_legacy_voice_capture_refused_while_recording(monkeypatch):
    """舊的語音 API 與會議錄音搶同一個麥克風：錄音中 409；舊的語音串流在錄時，會議錄音也 409。"""
    import voice_streaming
    monkeypatch.setattr(voice_streaming, "is_any_recording_active", lambda: True)
    req = main_mod.VoiceRecordRequest()
    for fn in (main_mod.start_voice_stream, main_mod.record_only_endpoint, main_mod.record_and_transcribe):
        with pytest.raises(HTTPException) as ei:
            run(fn(req))
        assert ei.value.status_code == 409 and ei.value.detail == main_mod.MIC_BUSY_DETAIL
    fake = mm.MeetingJobManager()
    monkeypatch.setattr(mm, "minutes_manager", fake)   # 會議沒在錄 (idle)，但語音串流在錄
    with pytest.raises(HTTPException) as ei:
        run(main_mod.post_demo_record(main_mod.DemoRecordRequest(seconds=60), make_request("aaa1", "Andrew")))
    assert ei.value.status_code == 409 and ei.value.detail == main_mod.MIC_BUSY_DETAIL


def test_toast_duration_follows_message_length():
    """409 的說明較長：toast 顯示時間至少照字數 (node 跑 ui.html 裡的 toastMs)。"""
    import re
    import shutil
    import subprocess
    if shutil.which("node") is None:
        pytest.skip("沒有 node")
    html = open(os.path.join(ROOT, "code_dispatcher", "ui.html"), encoding="utf-8").read()
    fn = re.search(r"function toastMs\(msg, ms\) \{.*?\}$", html, re.M).group(0)
    out = subprocess.run(["node", "-e", fn + "console.log([toastMs('開始錄音', 1800), toastMs('x'.repeat(45), 1800),"
                          " toastMs('x'.repeat(500), 1800), toastMs('短', 5000)].join(','))"],
                         capture_output=True, text=True, check=True).stdout.strip()
    assert out == "1800,4350,8000,5000"


def test_perf_and_npu_panels_folded_by_default():
    """12-16 Andrew：效能看板、AI 加速晶片卡片預設收起來 (沒有 open)；NPU 卡片不再寫死舊的模型與 PCIe 規格。"""
    html = open(os.path.join(ROOT, "code_dispatcher", "ui.html"), encoding="utf-8").read()
    assert '<details id="hailoDetails" class="dark-fold">' in html
    assert '<details id="metricsDetails" class="dark-fold">' in html
    for stale in ('id="hailoModelBadge">Whisper-Small + Qwen3', "PCIe Gen2", "NPU 板載 8GB LPDDR4X", ">799 mV<",
                  'id="metricModelBadge">Whisper small'):
        assert stale not in html, stale
    assert "badge.textContent = npu.mode === 'alternate'" in html   # 模型名稱跟著 /api/config/live_asr 的 npu


def test_background_job_busy_says_who(monkeypatch):
    """潤稿／逐字稿翻譯已在跑時，409 寫是誰按的 (start 時記下 by)；沒記到就照舊。"""
    import voice_streaming
    monkeypatch.setattr(voice_streaming, "is_any_recording_active", lambda: False)
    monkeypatch.setattr(mm, "minutes_manager", mm.MeetingJobManager())   # 閒置
    monkeypatch.setattr(main_mod._polish_job, "_state", {"state": "running", "by": "iPhone·BB"})
    with pytest.raises(HTTPException) as ei:
        run(main_mod.post_demo_polish(main_mod.DemoPolishRequest(text="今天開會", mode="fix", engine="llm"),
                                      make_request("aaa1", "Andrew")))
    assert ei.value.status_code == 409 and ei.value.detail == "已有潤稿在進行中，請稍候（iPhone·BB 按的）"
    monkeypatch.setattr(main_mod._translate_job, "_state", {"state": "running"})
    with pytest.raises(HTTPException) as ei:
        run(main_mod.post_translate_transcript(main_mod.TranscriptTranslateRequest(text="今天開會", to="en"),
                                               make_request("aaa1", "Andrew")))
    assert ei.value.status_code == 409 and ei.value.detail == "已有逐字稿翻譯在進行中，請稍候"


def test_live_translate_not_called_realtime():
    """12-16 Andrew：「即時翻譯」容易和即時逐字稿搞混，而且逐字稿出字後才翻、晚很久 → 網頁上叫「錄音中翻譯」並寫明會晚。"""
    import re
    html = open(os.path.join(ROOT, "code_dispatcher", "ui.html"), encoding="utf-8").read()
    visible = re.sub(r"//[^\n]*|/\*.*?\*/|<!--.*?-->", "", html, flags=re.S)   # 只看畫面上的字，不看註解
    assert "即時翻譯" not in visible
    assert '<div class="set-group-title">錄音中翻譯</div>' in html and "比講話晚十幾秒到幾分鐘" in html


def test_refine_box_hidden_when_refine_off():
    """12-16 Andrew：高精度逐字稿設定關閉時，輸出區那一塊也不顯示 (之前的結果也不顯示；正在做時照常顯示)。"""
    html = open(os.path.join(ROOT, "code_dispatcher", "ui.html"), encoding="utf-8").read()
    assert "el.refineBox.hidden = !has || (refineOff && !refineBusy);" in html
    assert html.count("el.refineBox.hidden =") == 1


def test_issue_snapshot_includes_presence():
    """🐞 Issue 回報的快照記下當時有誰開著網頁 (多人同時按出的問題要知道當時幾個人)。"""
    snap = main_mod._feedback_snapshot()
    assert "presence" in snap and "count" in snap["presence"]
    assert "owner" in snap["status"]


def test_drop_marks_presence_dirty():
    """逾時被移除的連線：不在 broadcast 裡再廣播，只標記 presence_dirty (telemetry loop 下一輪補廣播)。"""
    async def scenario():
        m = wm.ConnectionManager()
        a, b = FakeWS(), FakeWS()
        await m.connect(a, {"cid": "aaa1", "name": "A"})
        await m.connect(b, {"cid": "bbb2", "name": "B"})
        assert m.presence_dirty is False
        await m._drop([b], "test")
        await m._drop([b], "again")          # 已移除的再丟一次：不把旗標清掉
        return m

    m = run(scenario())
    assert m.presence_dirty is True and m.presence()["count"] == 1


def test_telemetry_loop_rebroadcasts_presence_when_dirty():
    import inspect
    src = inspect.getsource(main_mod.ws_telemetry_loop)
    assert "if ws_manager.presence_dirty:" in src and "await ws_manager.broadcast_presence()" in src


def test_clean_name_strips_spoofing_characters():
    """12-17 P194 Mac 抽查：雙向控制 (例 U+202E 讓名單顯示順序反轉)、C1 控制、行分隔、零寬空白、BOM 要拿掉；ZWJ 保留 (emoji 組合)。"""
    assert cp.clean_name("%E2%80%AEevil") == "evil"                      # U+202E RLO
    for ch in ("\u202a", "\u202b", "\u202c", "\u202d", "\u2066", "\u2067", "\u2068", "\u2069",
               "\u200e", "\u200f", "\u061c", "\u2028", "\u2029", "\u200b", "\ufeff", "\x85", "\x9f"):
        assert cp.clean_name("a" + ch + "b") == "ab", repr(ch)
    family = "\U0001F468\u200d\U0001F469\u200d\U0001F467"
    assert cp.clean_name(family) == family                               # ZWJ emoji 不動
    for cp_ in (0xD800, 0xDBFF, 0xDC00, 0xDFFF):                          # 落單的 surrogate (和網頁 clean() 一致)
        assert cp.clean_name("a" + chr(cp_) + "b") == "ab"


def test_clean_name_strips_invisible_and_blank_looking_characters():
    """12-17 subclaude 審：看不見的格式字元與畫出來是空白的字也拿掉；只剩這些字＝訪客。旗子 emoji 的 tag 字元不擋。"""
    for c in (0x00AD, 0x115F, 0x1160, 0x180E, 0x2060, 0x2061, 0x2062, 0x2063, 0x2064, 0x206A, 0x206F,
              0x2800, 0x3164, 0xFFA0, 0xFFF9, 0xFFFA, 0xFFFB):
        assert cp.clean_name("a" + chr(c) + "b") == "ab", hex(c)
    assert cp.clean_name(chr(0x3164) * 3) == cp.GUEST_NAME
    assert cp.clean_name(chr(0x2800) + " " + chr(0xFFA0)) == cp.GUEST_NAME
    flag = chr(0x1F3F4) + "".join(chr(0xE0000 + ord(x)) for x in "gbeng") + chr(0xE007F)   # 英格蘭旗
    assert cp.clean_name(flag) == flag


def test_websocket_name_is_decoded_once_like_headers():
    """12-17 subclaude 審：Starlette 的 query_params 已解碼一次，WebSocket 那條不能再 unquote，
    否則名稱「A%41」在連線名單變成「AA」、「50%25off」變「50%off」，和 HTTP 標頭那條 (「這場由 ○○ 開始」) 不同。"""
    from urllib.parse import quote
    from starlette.datastructures import Headers, QueryParams
    for typed in ("A%41", "50%25off", "%FF", "100%", "會議室 A", "a&b=c"):
        enc = quote(typed, safe="-_.!~*'()")                       # 網頁 encodeURIComponent
        via_header = cp.who_from(Headers({"X-LN-Client": "abcd1234", "X-LN-Client-Name": enc})).name
        via_ws = cp.who_from(QueryParams("cid=abcd1234&name=" + enc), "cid", "name", encoded=False).name
        assert via_header == via_ws == typed, (typed, via_header, via_ws)
    src = open(os.path.join(ROOT, "code_dispatcher", "main.py"), encoding="utf-8").read()
    assert 'who_from(websocket.query_params, "cid", "name", encoded=False)' in src


def test_clean_name_only_invisible_is_guest_and_ws_replacement_char():
    """12-17 subclaude 複查：只剩看不見的字 (tag 字元、異體字選擇符、CGJ、蒙古文 FVS、高棉文不發音母音) 當空的 → 訪客；
    WebSocket 那條 Starlette 把無效 % 序列換成 U+FFFD → 當解碼失敗 (和標頭那條一樣回訪客)。"""
    from starlette.datastructures import Headers, QueryParams
    for cps in ((0xE0020, 0xE0041), (0xFE0F,), (0xE0100,), (0x034F, 0x034F), (0x180B,), (0x17B4, 0x17B5), (0x0301,)):
        assert cp.clean_name("".join(chr(c) for c in cps)) == cp.GUEST_NAME, [hex(c) for c in cps]
    assert cp.clean_name("a" + chr(0x0301)) == "a" + chr(0x0301)               # 有看得見的字就留著 (組合記號照留)
    assert cp.clean_name(chr(0x2764) + chr(0xFE0F)) == chr(0x2764) + chr(0xFE0F)  # ❤️ 的異體字選擇符照留
    via_ws = cp.who_from(QueryParams("cid=abcd1234&name=%FF"), "cid", "name", encoded=False).name
    via_header = cp.who_from(Headers({"X-LN-Client-Name": "%FF"})).name
    assert via_ws == via_header == cp.GUEST_NAME


def test_name_max_matches_browser():
    """後端 NAME_MAX 和網頁 LN_CLIENT.setName 的 slice(0, 24) 要一致 (P194 突變 NAME_MAX=25 存活)；網頁的字元清單和後端一樣。"""
    assert cp.NAME_MAX == 24
    html = open(os.path.join(ROOT, "code_dispatcher", "ui.html"), encoding="utf-8").read()
    assert ".filter(whole).slice(0, 24).join('').trim();" in html   # 以 code point 切 (12-17)
    for frag in (r"\u007f-\u009f", r"\u202e", r"\u2066-\u2069", r"\ufeff"):
        assert frag in html, frag
