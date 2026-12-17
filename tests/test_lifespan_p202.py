"""P202：main.py 啟動／關閉 (@app.on_event → lifespan) 的等價測試。

同一份測試要在 base (d46b51f，on_event 版) 與 lifespan 版都過：只透過 `with TestClient(main.app):` 進出
(和 `app.router.lifespan_context`，兩版都有)，不看 app 內部用哪一種掛法。

全部換成假的 (不真的起服務、不開子行程、不連網路，含 localhost 的 Ollama／port 8000)：
- startup 會 import 的模組 voice_pipeline、llm_backend、npu_share、meeting_minutes、voice_streaming、stt_worker
  → monkeypatch.setitem(sys.modules, ...) 放假模組 (startup／shutdown 都是函式裡才 import，所以拿到假的)；
- main.ws_telemetry_loop、main.bt_auto_reconnect_loop、main._alt_llm_keep_warm_loop → 假函式；
- asyncio.start_server (port 8000 轉發) → 假的，不開 port；asyncio.open_connection、subprocess.Popen、
  socket.create_connection → 一被呼叫就記下來並丟例外 (測試最後斷言都沒被呼叫)。
- asyncio.create_task 包一層記錄 (再交給原本的)：記下 startup 交出去的背景 task 與順序，並等它們跑完才離開，
  離開後斷言沒有殘留的 task 與執行緒。asyncio.to_thread 包一層只為了標出是哪個函式。
"""
import asyncio
import os
import socket
import subprocess
import sys
import threading
import time
import types

import pytest
from fastapi.testclient import TestClient

import main as main_mod  # noqa: E402  (tests/conftest.py 把 code_dispatcher 放到 sys.path 最前面)

WAIT_S = 10.0   # 等背景 task 跑完的上限 (只是防卡死；正常幾毫秒內就完成)

L_WHISPER = "to_thread:get_whisper_model"
L_PREWARM = "to_thread:prewarm_ollama"
L_OFFLINE = "offline_detector.start"
L_WS = "ws_telemetry_loop"
L_BT = "bt_auto_reconnect_loop"
L_PROXY = "port_8000_proxy"
ALL_LAUNCHES = [L_WHISPER, L_PREWARM, L_OFFLINE, L_WS, L_BT, L_PROXY]

P_WHISPER = "[Startup] Pre-warming faster-whisper model in background..."
P_OFFLINE = "[Startup] OfflineDetector background watchdog started."
P_WS = "[Startup] WebSocket telemetry background broadcaster started."
P_BT = "[Startup] Bluetooth auto-reconnect background daemon started."
P_PROXY = "[Startup] Port 8000 -> Port 80 TCP proxy started successfully on 0.0.0.0:8000."
P_LLM_PREWARM = "[Startup] Pre-warming LLM backend (Hailo-10H qwen3:1.7b preferred, CPU Ollama fallback)..."
P_LLM_READY = "[Startup] LLM backend ready: FAKE-LLM"

FAKE_HAILO_MODEL = "fake-hailo:1b"


@pytest.fixture(autouse=True)
def _clear_pi5_env(monkeypatch):
    for k in list(os.environ):
        if k.startswith("PI5_"):
            monkeypatch.delenv(k, raising=False)


class _Boom(RuntimeError):
    pass


def _fake_recording_active():
    return False


class Rig:
    """裝好假的依賴；log 依發生順序記錄 launch:<task>、run:<動作>、shutdown。"""

    def __init__(self, monkeypatch):
        self.mp = monkeypatch
        self.lock = threading.Lock()
        self.log = []
        self.tasks = []           # (label, asyncio.Task)
        self.done = {}            # label -> threading.Event (task 跑完)
        self.tags = {}            # id(coroutine) -> label (asyncio.to_thread 交出來的)
        self._keep = []           # 保留 coroutine 參照，id 不會被重用
        self.forbidden = []       # 不該被呼叫的 (子行程、連線)
        self.start_server_args = []
        self.prewarm_hailo_args = []
        self.prefetch_args = []
        self.alt_threads = []     # (name, daemon)
        self.minutes_manager = None

    def rec(self, item):
        with self.lock:
            self.log.append(item)

    def count(self, item):
        with self.lock:
            return self.log.count(item)

    def launches(self):
        with self.lock:
            return [x[len("launch:"):] for x in self.log if x.startswith("launch:")]

    # ------------------------------------------------------------------
    def install(self, *, mode="shared", idle_live=False, live_phase=False, hailo_ok=False,
                prewarm_result="ok", fail=()):
        """fail：要出錯的步驟 (見各假函式)。prewarm_result：ok／none／raise。"""
        fail = set(fail)
        rig = self
        mp = self.mp

        # --- 背景 task 的記錄 (包在原本的 create_task 外面) ---
        orig_create_task = asyncio.create_task
        orig_to_thread = asyncio.to_thread

        def label_of(coro):
            if id(coro) in rig.tags:
                return rig.tags[id(coro)]
            qn = getattr(coro, "__qualname__", "") or ""
            if qn.endswith(".start_port_8000_proxy"):
                return L_PROXY
            return {"fake_offline_start": L_OFFLINE, "fake_ws_telemetry_loop": L_WS,
                    "fake_bt_auto_reconnect_loop": L_BT}.get(getattr(coro, "__name__", ""))

        async def tracked(coro, ev):
            try:
                return await coro
            finally:
                ev.set()

        def rec_create_task(coro, **kw):
            label = label_of(coro)
            if label is None:          # 不是 startup 交的 (例如 TestClient 自己的)：原樣交出
                return orig_create_task(coro, **kw)
            ev = threading.Event()
            rig.rec("launch:" + label)
            rig.done[label] = ev
            task = orig_create_task(tracked(coro, ev), **kw)
            rig.tasks.append((label, task))
            return task

        def rec_to_thread(func, *a, **k):
            coro = orig_to_thread(func, *a, **k)
            rig.tags[id(coro)] = "to_thread:" + getattr(func, "__name__", "?")
            rig._keep.append(coro)
            return coro

        mp.setattr(asyncio, "create_task", rec_create_task)
        mp.setattr(asyncio, "to_thread", rec_to_thread)

        # --- 不准發生的事 ---
        def forbid(what):
            def _f(*a, **k):
                rig.forbidden.append(what)
                raise AssertionError(f"測試中不該呼叫 {what}")
            return _f

        async def no_open_connection(*a, **k):
            rig.forbidden.append("asyncio.open_connection")
            raise AssertionError("測試中不該連線")

        mp.setattr(asyncio, "open_connection", no_open_connection)
        mp.setattr(subprocess, "Popen", forbid("subprocess.Popen"))
        mp.setattr(socket, "create_connection", forbid("socket.create_connection"))

        # --- port 8000 轉發：假的 start_server ---
        async def fake_start_server(handler, host, port, *a, **k):
            rig.rec("run:start_server")
            rig.start_server_args.append((callable(handler), host, port))
            if "start_server" in fail:
                raise OSError("fake port busy")
            return types.SimpleNamespace(close=lambda: None)

        mp.setattr(asyncio, "start_server", fake_start_server)

        # --- voice_pipeline.get_whisper_model ---
        vp = types.ModuleType("voice_pipeline")
        if "whisper_import" not in fail:
            def get_whisper_model():
                rig.rec("run:get_whisper_model")
                if "whisper_raise" in fail:
                    raise _Boom("whisper boom")
                return object()
            vp.get_whisper_model = get_whisper_model
        mp.setitem(sys.modules, "voice_pipeline", vp)

        # --- llm_backend ---
        lb = types.ModuleType("llm_backend")

        def prewarm():
            rig.rec("run:llm_prewarm")
            if prewarm_result == "raise":
                raise _Boom("prewarm boom")
            return None if prewarm_result == "none" else types.SimpleNamespace(label="FAKE-LLM")

        def set_hailo_live_phase(on):
            rig.rec("run:set_hailo_live_phase")
            return live_phase

        def prewarm_hailo(wait_ready_sec=None, timeout=None):
            rig.rec("run:prewarm_hailo")
            rig.prewarm_hailo_args.append((wait_ready_sec, timeout))
            return hailo_ok

        lb.prewarm = prewarm
        lb.set_hailo_live_phase = set_hailo_live_phase
        lb.prewarm_hailo = prewarm_hailo
        lb.hailo_model = lambda: FAKE_HAILO_MODEL
        mp.setitem(sys.modules, "llm_backend", lb)

        # --- npu_share ---
        ns = types.ModuleType("npu_share")
        ns.npu_models = lambda: {"mode": mode}

        def prefetch_whisper_hef(reason, active_fn):
            rig.rec("run:prefetch_whisper_hef")
            rig.prefetch_args.append((reason, active_fn))

        ns.prefetch_whisper_hef = prefetch_whisper_hef
        mp.setitem(sys.modules, "npu_share", ns)

        vs = types.ModuleType("voice_streaming")
        vs.is_any_recording_active = _fake_recording_active
        mp.setitem(sys.modules, "voice_streaming", vs)

        # --- meeting_minutes.minutes_manager.offline_detector ---
        mm = types.ModuleType("meeting_minutes")
        if "meeting_import" not in fail:
            def start():
                if "offline_raise" in fail:
                    raise _Boom("offline boom")

                async def fake_offline_start():
                    rig.rec("run:offline_start")
                return fake_offline_start()

            rig.minutes_manager = types.SimpleNamespace(
                on_meeting_done=None, on_transcript_ready=None,
                offline_detector=types.SimpleNamespace(start=start))
            mm.minutes_manager = rig.minutes_manager
            mm.idle_live_enabled = lambda: idle_live
        mp.setitem(sys.modules, "meeting_minutes", mm)

        # --- main 的背景迴圈 ---
        def make_loop(name, key):
            async def body():
                rig.rec("run:" + key)
            body.__name__ = name

            def factory():
                if key in fail:
                    raise _Boom(key + " boom")
                return body()
            return factory

        mp.setattr(main_mod, "ws_telemetry_loop", make_loop("fake_ws_telemetry_loop", "ws"))
        mp.setattr(main_mod, "bt_auto_reconnect_loop", make_loop("fake_bt_auto_reconnect_loop", "bt"))

        alt_done = threading.Event()
        self.alt_done = alt_done

        def fake_alt_loop():
            t = threading.current_thread()
            rig.rec("run:alt_keep_warm")
            rig.alt_threads.append((t.name, t.daemon))
            alt_done.set()

        mp.setattr(main_mod, "_alt_llm_keep_warm_loop", fake_alt_loop)

        # --- stt_worker.shutdown ---
        sw = types.ModuleType("stt_worker")
        if "stt_import" not in fail:
            def shutdown():
                rig.rec("shutdown")
                if "shutdown_raise" in fail:
                    raise _Boom("stt boom")
            sw.stt_worker = types.SimpleNamespace(shutdown=shutdown)
        mp.setitem(sys.modules, "stt_worker", sw)
        return self

    # ------------------------------------------------------------------
    def wait_launched_done(self, expect_alt=False):
        deadline = time.monotonic() + WAIT_S
        for label, ev in list(self.done.items()):
            assert ev.wait(max(0.0, deadline - time.monotonic())), f"背景 task {label} 沒跑完"
        if expect_alt:
            assert self.alt_done.wait(max(0.0, deadline - time.monotonic())), "閒置保溫執行緒沒跑"

    def assert_clean(self):
        """離開後：沒有呼叫子行程／連線；startup 交出的 task 都結束；閒置保溫執行緒不留著。"""
        assert self.forbidden == []
        for label, task in self.tasks:
            assert task.done(), f"{label} 還沒結束"
            if not task.cancelled():
                task.exception()   # 取出背景 task 的例外 (預熱丟例外的情境)，免得 GC 時印「never retrieved」
        for t in threading.enumerate():
            if t.name == "alt-llm-keep-warm":
                t.join(WAIT_S)
                assert not t.is_alive()


@pytest.fixture
def rig(monkeypatch):
    return Rig(monkeypatch)


def _in_order(out, lines):
    pos = -1
    for line in lines:
        i = out.find(line, pos + 1)
        assert i > pos, f"沒有照順序印出：{line!r}\n----\n{out}"
        pos = i


def _run(rig, expect_alt=False, request=True):
    before = rig.count("shutdown")
    with TestClient(main_mod.app) as client:
        rig.wait_launched_done(expect_alt=expect_alt)
        assert rig.count("shutdown") == before, "還在服務中就呼叫了 shutdown"
        if request:   # app 照樣起來、能回請求 (request_metrics 掛的路由，不碰外部)
            assert client.get("/api/metrics").status_code == 200
    rig.assert_clean()


# ======================================================================
# 正常啟動／關閉
# ======================================================================
def test_startup_launches_each_task_once_in_order_and_shutdown_on_exit(rig, capsys):
    rig.install()
    _run(rig)

    assert rig.launches() == ALL_LAUNCHES
    for item in ("run:get_whisper_model", "run:llm_prewarm", "run:offline_start", "run:ws", "run:bt",
                 "run:start_server", "shutdown"):
        assert rig.count(item) == 1, item
    assert rig.log[-1] == "shutdown"
    assert rig.log.index("shutdown") > max(i for i, x in enumerate(rig.log) if x.startswith("launch:"))
    assert rig.start_server_args == [(True, "0.0.0.0", 8000)]
    # 閒置常駐 (選項 B) 沒開時不呼叫 set_hailo_live_phase；不是輪流模式不起保溫執行緒
    assert rig.count("run:set_hailo_live_phase") == 0
    assert rig.alt_threads == [] and rig.prefetch_args == []
    # 紀要完成的回呼掛上
    assert rig.minutes_manager.on_meeting_done is main_mod._auto_refine
    assert rig.minutes_manager.on_transcript_ready is main_mod._auto_refine_early

    out = capsys.readouterr().out
    _in_order(out, [P_WHISPER, P_OFFLINE, P_WS, P_BT, P_PROXY])
    _in_order(out, [P_LLM_PREWARM, P_LLM_READY])
    assert "[Shutdown]" not in out
    assert "notice" not in out and "error" not in out.lower()


def test_enter_twice_runs_startup_and_shutdown_each_time(rig):
    rig.install()
    _run(rig, request=False)
    first = rig.launches()
    _run(rig, request=False)
    assert first == ALL_LAUNCHES
    assert rig.launches() == ALL_LAUNCHES * 2
    assert rig.count("shutdown") == 2
    assert rig.count("run:start_server") == 2


def test_alternate_mode_skips_llm_prewarm_and_starts_keep_warm_thread(rig, capsys):
    rig.install(mode="alternate")
    _run(rig, expect_alt=True)

    assert rig.launches() == ALL_LAUNCHES
    assert rig.count("run:llm_prewarm") == 0
    assert rig.prefetch_args == [("服務啟動", _fake_recording_active)]
    assert rig.alt_threads == [("alt-llm-keep-warm", True)]
    assert rig.log.index("run:prefetch_whisper_hef") < rig.log.index("run:alt_keep_warm")
    out = capsys.readouterr().out
    assert "[Startup] 輪流使用 NPU：不預熱 LLM，第一次用到時才載入 (下一場只用 SenseVoice 時由閒置保溫載入)" in out
    assert P_LLM_PREWARM not in out


@pytest.mark.parametrize("hailo_ok", [True, False], ids=["hailo_ready", "hailo_timeout"])
def test_option_b_idle_live_model(rig, capsys, hailo_ok):
    rig.install(idle_live=True, live_phase=True, hailo_ok=hailo_ok)
    _run(rig)

    assert rig.prewarm_hailo_args == [(180.0, 240.0)]
    out = capsys.readouterr().out
    assert f"[Startup] 選項 B：閒置時常駐錄音中模型 {FAKE_HAILO_MODEL}" in out
    if hailo_ok:
        assert f"[Startup] LLM backend ready: Hailo-10H NPU {FAKE_HAILO_MODEL}" in out
        assert rig.count("run:llm_prewarm") == 0
    else:
        _in_order(out, ["[Startup] 選項 B：Hailo 3 分鐘內沒就緒，改走一般預熱", P_LLM_PREWARM, P_LLM_READY])
        assert rig.count("run:llm_prewarm") == 1


def test_llm_prewarm_none_prints_lazy_retry(rig, capsys):
    rig.install(prewarm_result="none")
    _run(rig)
    assert "[Startup] LLM prewarm failed on every backend; will retry lazily on first request." in capsys.readouterr().out


# ======================================================================
# 某一步出錯：只印、不丟，其他照樣啟動
# ======================================================================
FAIL_CASES = {
    # fail 集合, 少掉的 task, 要印的字樣 (前綴)
    "whisper_import": ({"whisper_import"}, {L_WHISPER}, ["[Startup] Whisper preload notice: "]),
    "whisper_raise": ({"whisper_raise"}, set(), []),
    "meeting_import": ({"meeting_import"}, {L_OFFLINE},
                       ["[Startup] OfflineDetector startup notice: ", "[Startup] 選項 B 閒置常駐設定失敗，照舊預熱紀要模型: "]),
    "offline_raise": ({"offline_raise"}, {L_OFFLINE}, ["[Startup] OfflineDetector startup notice: offline boom"]),
    "ws_raise": ({"ws"}, {L_WS}, ["[Startup] WebSocket telemetry task error: ws boom"]),
    "bt_raise": ({"bt"}, {L_BT}, ["[Startup] Bluetooth auto-reconnect task error: bt boom"]),
    "start_server": ({"start_server"}, set(), ["[Startup] Port 8000 proxy notice: fake port busy"]),
}


@pytest.mark.parametrize("case", list(FAIL_CASES), ids=list(FAIL_CASES))
def test_one_startup_step_fails_app_still_starts(rig, capsys, case):
    fail, missing, notices = FAIL_CASES[case]
    rig.install(fail=fail)
    _run(rig)

    assert rig.launches() == [x for x in ALL_LAUNCHES if x not in missing]
    assert rig.count("shutdown") == 1 and rig.log[-1] == "shutdown"
    out = capsys.readouterr().out
    for n in notices:
        assert n in out, n
    if case == "start_server":
        assert P_PROXY not in out
    else:
        assert P_PROXY in out


def test_llm_prewarm_raises_in_thread_app_still_starts(rig, capsys):
    rig.install(prewarm_result="raise")
    _run(rig)
    assert rig.launches() == ALL_LAUNCHES
    assert rig.count("run:llm_prewarm") == 1
    prewarm_task = dict(rig.tasks)[L_PREWARM]
    assert isinstance(prewarm_task.exception(), _Boom)   # 例外留在背景 task 裡，不影響啟動 (原本就沒人 await)
    assert P_LLM_READY not in capsys.readouterr().out


def test_every_startup_step_fails_app_still_starts(rig, capsys):
    rig.install(fail={"whisper_import", "meeting_import", "ws", "bt", "start_server"}, prewarm_result="raise")
    _run(rig)
    assert rig.launches() == [L_PREWARM, L_PROXY]
    out = capsys.readouterr().out
    _in_order(out, ["[Startup] Whisper preload notice: ", "[Startup] OfflineDetector startup notice: ",
                    "[Startup] WebSocket telemetry task error: ws boom",
                    "[Startup] Bluetooth auto-reconnect task error: bt boom",
                    "[Startup] Port 8000 proxy notice: fake port busy"])
    assert rig.count("shutdown") == 1


# ======================================================================
# 關閉
# ======================================================================
@pytest.mark.parametrize("fail, expect", [
    ({"shutdown_raise"}, "[Shutdown] stt worker: stt boom"),
    ({"stt_import"}, "[Shutdown] stt worker: "),
], ids=["shutdown_raise", "stt_import"])
def test_shutdown_error_is_printed_not_raised(rig, capsys, fail, expect):
    rig.install(fail=fail)
    _run(rig)   # 離開 with 不丟例外
    assert expect in capsys.readouterr().out
    assert rig.count("shutdown") == (1 if "shutdown_raise" in fail else 0)


def test_shutdown_runs_when_body_raises(rig):
    """服務中途出錯 (例如被取消) 離開時照樣關 STT 子行程：舊的 on_event 版 (FastAPI _DefaultLifespan.__aexit__) 就是這樣。"""
    rig.install()

    async def go():
        async with main_mod.app.router.lifespan_context(main_mod.app):
            assert rig.count("shutdown") == 0
            raise _Boom("body boom")

    with pytest.raises(_Boom):
        asyncio.run(go())
    assert rig.count("shutdown") == 1
    assert rig.forbidden == []


def test_startup_print_text_matches_source():
    """log 字樣出自 main.py 原始碼 (改字樣要同步本測試的常數)。"""
    from pathlib import Path
    src = (Path(main_mod.__file__).resolve()).read_text(encoding="utf-8")
    for line in (P_WHISPER, P_OFFLINE, P_WS, P_BT, P_PROXY, P_LLM_PREWARM):
        assert line in src, line


def test_no_on_event_handlers_registered():
    """有了 lifespan= 之後，@app.on_event／add_event_handler／帶 on_startup 的 router 會被靜默忽略 (P202 mac dr 提醒)：
    釘住 main.app 不再註冊任何 on_event 處理函式，以後有人加回去會在這裡失敗，而不是悄悄不執行。"""
    assert main_mod.app.router.on_startup == [] and main_mod.app.router.on_shutdown == []
    assert main_mod.app.router.lifespan_context is not None

