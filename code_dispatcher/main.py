# f:\12_prj_raspi5\code_dispatcher\main.py
"""
Raspberry Pi 5 Code Dispatcher & Task Gateway (FastAPI)
Exposes REST endpoints for pushing code analysis tasks to Redis Queue.
"""

import os
import sys
import subprocess
import logging
import re
import time
import json
import asyncio
import socket
import threading
from typing import Dict, Any, Optional, List
from datetime import datetime
from contextlib import asynccontextmanager

SYSTEM_HOSTNAME = socket.gethostname()
DEFAULT_HOTSPOT_SSID = f"{SYSTEM_HOSTNAME}_AI" if SYSTEM_HOSTNAME not in ("raspberrypi", "localhost") else "raspi543_AI"

logger = logging.getLogger("pi5-dispatcher")

from fastapi import FastAPI, HTTPException, Request, status, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, StreamingResponse, Response, FileResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
import requests

try:
    from redis import Redis
    from rq import Queue
    from rq.job import Job
except ImportError:
    class DummyRedis:
        def ping(self):
            return False

    class DummyRegistry:
        count = 0

    class DummyQueue:
        def enqueue(self, *args, **kwargs):
            raise RuntimeError("Redis/RQ is not installed on this environment.")
        def __len__(self):
            return 0
        started_job_registry = DummyRegistry()
        finished_job_registry = DummyRegistry()
        failed_job_registry = DummyRegistry()

    Redis = lambda **kw: DummyRedis()
    Queue = lambda *args, **kw: DummyQueue()
    Job = None


# Ensure PipeWire / PulseAudio session is accessible for systemd service
os.environ.setdefault("XDG_RUNTIME_DIR", "/run/user/1000")
os.environ.setdefault("PULSE_SERVER", "unix:/run/user/1000/pulse/native")

# Ensure code_dispatcher directory has absolute highest priority in sys.path
_code_dispatcher_dir = os.path.dirname(os.path.abspath(__file__))
if _code_dispatcher_dir in sys.path:
    sys.path.remove(_code_dispatcher_dir)
sys.path.insert(0, _code_dispatcher_dir)

agent_candidate_dirs = [
    os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "telegram_agent")),
    "/home/pi/pi5-llm-arena/telegram_agent",
    os.path.expanduser("~/pi5-llm-arena/telegram_agent"),
    r"f:\12_prj_raspi5\telegram_agent"
]
for d in agent_candidate_dirs:
    if os.path.exists(d) and d not in sys.path:
        sys.path.append(d)

from tasks import analyze_code_task

QUEUE_NAME = "code_review_queue"
REDIS_HOST = "127.0.0.1"
REDIS_PORT = 6379

@asynccontextmanager
async def _lifespan(_app):
    """服務啟動／關閉 (取代已棄用的 @app.on_event)：yield 前＝startup_event，yield 後＝_shutdown_stt_worker。
    兩個函式在下方「啟動／關閉」那段，啟動時才查名字。finally：和舊的 on_event 一樣，離開時一定跑關閉 (含被取消)。"""
    await startup_event()
    try:
        yield
    finally:
        _shutdown_stt_worker()


app = FastAPI(
    title="Pi 5 LLM Code Dispatcher API",
    description="High-performance asynchronous code review and inference queue powered by FastAPI & Redis",
    version="1.0.0",
    lifespan=_lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Task 28：每條 API 路由的耗時 P50／P95／P99（GET /api/metrics）與慢請求 JSON log（request_metrics.py）
import request_metrics  # noqa: E402
import client_presence  # noqa: E402

# 12-16 多人同時連線：錄音中動到藍牙或網路，正在錄的那個人整場就壞了 (HCI 指令會讓 SCO 掉包，見 CLAUDE.md 重點一)
BT_RECORDING_DETAIL = "錄音中不能搜尋、配對、連線或中斷耳麥（會讓正在錄的聲音斷掉）；等這場錄完再做。"
NET_RECORDING_DETAIL = "錄音中不能切換網路（所有人的網頁都會斷線）；等這場錄完再切。"
# 舊的語音 API 與會議錄音用同一個麥克風：同時開兩個收音，兩邊的聲音都會斷斷續續 (錄音中也不能跑 CPU 辨識，重點一)
MIC_BUSY_DETAIL = "麥克風正在錄另一段（會議錄音或語音串流）；等它結束再開始。"


def _refuse_while_recording(detail: str) -> None:
    from voice_streaming import is_any_recording_active
    if is_any_recording_active():
        raise HTTPException(status_code=409, detail=detail)
request_metrics.install(app)

def _shutdown_stt_worker():
    """關閉 STT 子行程 (會先釋放 Hailo NPU)。"""
    try:
        from stt_worker import stt_worker
        stt_worker.shutdown()
    except Exception as e:
        print(f"[Shutdown] stt worker: {e}")


async def startup_event():
    import asyncio
    try:
        from voice_pipeline import get_whisper_model
        print("[Startup] Pre-warming faster-whisper model in background...")
        asyncio.create_task(asyncio.to_thread(get_whisper_model))
    except Exception as e:
        print(f"[Startup] Whisper preload notice: {e}")

    try:
        def prewarm_ollama():
            from llm_backend import prewarm as llm_prewarm
            from npu_share import npu_models
            if npu_models().get("mode") == "alternate":
                # 輪流使用 NPU (switch.sh npu alt)：錄音開始會卸掉 LLM 讓 Whisper 用，預熱沒用；剛重啟就錄音時還得等
                # hailo-ollama 把載到一半的 4B 停下來 (12-02 .228 約 50–57 s，Whisper 這段時間不能用)。第一次用到才載入。
                # 12-06 起：下一場只用 SenseVoice (語系固定) 時由閒置保溫 (_alt_llm_keep_warm_loop) 約 1 分鐘後載入
                print("[Startup] 輪流使用 NPU：不預熱 LLM，第一次用到時才載入 (下一場只用 SenseVoice 時由閒置保溫載入)")
                from npu_share import prefetch_whisper_hef
                from voice_streaming import is_any_recording_active
                prefetch_whisper_hef("服務啟動", is_any_recording_active)   # 第一場錄音載入 Whisper 不必從 SD 讀
                threading.Thread(target=_alt_llm_keep_warm_loop, daemon=True, name="alt-llm-keep-warm").start()
                return
            try:   # 選項 B 閒置常駐錄音中模型 (12-04)：啟動就先載 1.7B，第一場錄音不必等換模型
                import llm_backend
                from meeting_minutes import idle_live_enabled
                if idle_live_enabled() and llm_backend.set_hailo_live_phase(True):
                    print(f"[Startup] 選項 B：閒置時常駐錄音中模型 {llm_backend.hailo_model()}")
                    # 切換 NPU 模式時 hailo-ollama 剛重啟：一般預熱 (llm_prewarm) 等不到就退回 CPU，1.7B 沒載
                    # (12-04 .229 switch.sh npu shared 後「LLM backend ready: CPU Ollama」)。這裡先等 Hailo 就緒再載。
                    if llm_backend.prewarm_hailo(wait_ready_sec=180.0, timeout=240.0):
                        print(f"[Startup] LLM backend ready: Hailo-10H NPU {llm_backend.hailo_model()}")
                        return
                    print("[Startup] 選項 B：Hailo 3 分鐘內沒就緒，改走一般預熱")
            except (ImportError, AttributeError) as e:
                print(f"[Startup] 選項 B 閒置常駐設定失敗，照舊預熱紀要模型: {e}")
            print("[Startup] Pre-warming LLM backend (Hailo-10H qwen3:1.7b preferred, CPU Ollama fallback)...")
            backend = llm_prewarm()
            if backend is not None:
                print(f"[Startup] LLM backend ready: {backend.label}")
            else:
                print("[Startup] LLM prewarm failed on every backend; will retry lazily on first request.")
        asyncio.create_task(asyncio.to_thread(prewarm_ollama))
    except Exception as e:
        print(f"[Startup] Ollama preload notice: {e}")

    try:
        from meeting_minutes import minutes_manager
        minutes_manager.on_meeting_done = _auto_refine
        minutes_manager.on_transcript_ready = _auto_refine_early
        asyncio.create_task(minutes_manager.offline_detector.start())
        print("[Startup] OfflineDetector background watchdog started.")
    except Exception as e:
        print(f"[Startup] OfflineDetector startup notice: {e}")

    try:
        asyncio.create_task(ws_telemetry_loop())
        print("[Startup] WebSocket telemetry background broadcaster started.")
    except Exception as e:
        print(f"[Startup] WebSocket telemetry task error: {e}")

    try:
        asyncio.create_task(bt_auto_reconnect_loop())
        print("[Startup] Bluetooth auto-reconnect background daemon started.")
    except Exception as e:
        print(f"[Startup] Bluetooth auto-reconnect task error: {e}")

    try:
        async def start_port_8000_proxy():
            async def handle_client(reader, writer):
                try:
                    remote_reader, remote_writer = await asyncio.open_connection("127.0.0.1", 80)
                    async def forward(r, w):
                        try:
                            while True:
                                data = await r.read(16384)
                                if not data:
                                    break
                                w.write(data)
                                await w.drain()
                        except Exception as _exc:
                            _log.debug("main.py:164 略過：%s", _exc)
                        finally:
                            try:
                                w.close()
                                await w.wait_closed()
                            except Exception as _exc:
                                _log.debug("main.py:170 略過：%s", _exc)
                    await asyncio.gather(forward(reader, remote_writer), forward(remote_reader, writer))
                except Exception:
                    try:
                        writer.close()
                    except Exception as _exc:
                        _log.debug("main.py:176 略過：%s", _exc)

            try:
                server = await asyncio.start_server(handle_client, "0.0.0.0", 8000)
                print("[Startup] Port 8000 -> Port 80 TCP proxy started successfully on 0.0.0.0:8000.")
            except Exception as e:
                print(f"[Startup] Port 8000 proxy notice: {e}")

        asyncio.create_task(start_port_8000_proxy())
    except Exception as e:
        print(f"[Startup] Error launching port 8000 proxy: {e}")

redis_conn = Redis(host=REDIS_HOST, port=REDIS_PORT, db=0)
task_queue = Queue(QUEUE_NAME, connection=redis_conn)


def _queue_len() -> int:
    """redis 套件已安裝但 redis-server 未執行時 len(task_queue) 會丟 ConnectionError；/health 不應因此回 500。"""
    try:
        return len(task_queue)
    except Exception:
        return 0

HTML_CLIENT_UI_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ui_client.html")
HTML_UI_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ui.html")
HTML_DBG01_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ui_dbg01.html")
HTML_BAK01_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ui_bak01.html")
STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
os.makedirs(STATIC_DIR, exist_ok=True)


class CodeTaskRequest(BaseModel):
    code: Optional[str] = Field(default="", description="Source code snippet or file content to review")
    prompt: Optional[str] = Field(
        default="Perform a thorough code review, identifying potential bugs, security vulnerabilities, edge cases, and performance optimizations.",
        description="Custom instruction or review focus"
    )
    model: Optional[str] = Field(default="qwen2.5-coder:7b", description="Ollama model to use")
    language: Optional[str] = Field(default="python", description="Programming language of the code")
    filename: Optional[str] = Field(default="snippet.py", description="Source filename")
    temperature: Optional[float] = Field(default=0.2, ge=0.0, le=1.0, description="Sampling temperature")
    max_tokens: Optional[int] = Field(default=1500, ge=50, le=4096, description="Max generated tokens")


@app.get("/", response_class=HTMLResponse, tags=["Web UI"])
def get_web_ui():
    """Serve the client-facing LocalNote Meeting Minutes Dashboard."""
    headers = {
        "Cache-Control": "no-cache, no-store, must-revalidate",
        "Pragma": "no-cache",
        "Expires": "0"
    }
    if os.path.exists(HTML_CLIENT_UI_PATH):
        with open(HTML_CLIENT_UI_PATH, "r", encoding="utf-8") as f:
            return HTMLResponse(content=f.read(), headers=headers)
    if os.path.exists(HTML_UI_PATH):
        with open(HTML_UI_PATH, "r", encoding="utf-8") as f:
            return HTMLResponse(content=f.read(), headers=headers)
    return HTMLResponse(content="<h1>LocalNote 聽記盒</h1><p>ui_client.html not found.</p>", headers=headers)


MYTEK_BRAND = "MyTek LocalNote 聽記盒"
# MyTek Logo 依螢幕解析度挑最合適的一張 (2026-11-03 使用者提供 64／256／512／1024 四種尺寸，原本單一張 160×112 的
# 去背不乾淨、在高解析度螢幕上會糊)。四張都已裁掉上下透明留白 (static/logo/，約 1.63:1)；頁首顯示高 40 px
# (手機 32 px)，瀏覽器依 devicePixelRatio 由 srcset 選：一般螢幕用 64、Retina／手機用 256，放大或 4K 用 512／1024。
MYTEK_LOGO_HTML = ('<img class="mytek-logo" src="/static/logo/mytek_logo_256.png" '
                   'srcset="/static/logo/mytek_logo_64.png 64w, /static/logo/mytek_logo_256.png 255w, '
                   '/static/logo/mytek_logo_512.png 508w, /static/logo/mytek_logo_1024.png 1015w" '
                   'sizes="(max-width:600px) 52px, 64px" width="64" height="40" alt="MyTek" decoding="async">')
MYTEK_LOGO_CSS = (".mytek-logo{height:40px;width:auto;flex:none;display:block;object-fit:contain}"
                  "@media (max-width:600px){.mytek-logo{height:32px}}")


@app.get("/Mytek", response_class=HTMLResponse, tags=["Web UI"])
@app.get("/mytek", response_class=HTMLResponse, include_in_schema=False)
@app.get("/MyTek", response_class=HTMLResponse, include_in_schema=False)
def get_mytek_ui():
    """與首頁 (/) 相同的 LocalNote 介面，但頁首最前面加上 MyTek Logo，產品名稱改成「MyTek LocalNote 聽記盒」。
    直接改寫 ui_client.html 的輸出，首頁本身不受影響。"""
    headers = {"Cache-Control": "no-cache, no-store, must-revalidate", "Pragma": "no-cache", "Expires": "0"}
    if not os.path.exists(HTML_CLIENT_UI_PATH):
        return get_web_ui()
    with open(HTML_CLIENT_UI_PATH, "r", encoding="utf-8") as f:
        html = f.read()
    html = html.replace("LocalNote 聽記盒", MYTEK_BRAND)
    html = html.replace('<span class="logo">LN</span>', MYTEK_LOGO_HTML + '\n    <span class="logo">LN</span>', 1)
    html = html.replace("</style>", MYTEK_LOGO_CSS + "\n</style>", 1)
    return HTMLResponse(content=html, headers=headers)


@app.get("/bak01", response_class=HTMLResponse, tags=["Web UI"])
def get_bak01_ui():
    """12-16 版面改版前的首頁 (ui.html @5b2cd1d)，留著對照 (Andrew)；用同一個後端，按鈕照常有效。"""
    headers = {"Cache-Control": "no-cache, no-store, must-revalidate", "Pragma": "no-cache", "Expires": "0"}
    if os.path.exists(HTML_BAK01_PATH):
        with open(HTML_BAK01_PATH, "r", encoding="utf-8") as f:
            return HTMLResponse(content=f.read(), headers=headers)
    return HTMLResponse(content="<h1>LocalNote 聽記盒 (bak01)</h1><p>ui_bak01.html not found.</p>", headers=headers, status_code=404)


@app.get("/dbg01", response_class=HTMLResponse, tags=["Web UI"])
@app.get("/dgb01", response_class=HTMLResponse, include_in_schema=False)
@app.get("/arena", response_class=HTMLResponse, tags=["Web UI"])
def get_dbg01_ui():
    """Serve the original Code Review & LLM Arena interface at /dbg01 and /arena."""
    headers = {"Cache-Control": "no-cache, no-store, must-revalidate", "Pragma": "no-cache", "Expires": "0"}
    if os.path.exists(HTML_DBG01_PATH):
        with open(HTML_DBG01_PATH, "r", encoding="utf-8") as f:
            return HTMLResponse(content=f.read(), headers=headers)
    return HTMLResponse(content="<h1>Pi 5 LLM Arena (DBG01)</h1><p>ui_dbg01.html not found.</p>", headers=headers)


@app.get("/dbg02", response_class=HTMLResponse, tags=["Web UI"])
@app.get("/dgb02", response_class=HTMLResponse, include_in_schema=False)
def get_dbg02_ui():
    """Serve the Engineering Bluetooth Gateway & Voice Application Studio at /dbg02."""
    headers = {"Cache-Control": "no-cache, no-store, must-revalidate", "Pragma": "no-cache", "Expires": "0"}
    if os.path.exists(HTML_UI_PATH):
        with open(HTML_UI_PATH, "r", encoding="utf-8") as f:
            return HTMLResponse(content=f.read(), headers=headers)
    return HTMLResponse(content="<h1>Pi 5 Studio (DBG02)</h1><p>ui.html not found.</p>", headers=headers)


@app.get("/bluetooth", response_class=HTMLResponse, tags=["Web UI"])
@app.get("/bt", response_class=HTMLResponse, include_in_schema=False)
def get_bluetooth_ui():
    """Serve the LocalNote client interface directly on the Bluetooth Management view."""
    headers = {
        "Cache-Control": "no-cache, no-store, must-revalidate",
        "Pragma": "no-cache",
        "Expires": "0"
    }
    if os.path.exists(HTML_CLIENT_UI_PATH):
        with open(HTML_CLIENT_UI_PATH, "r", encoding="utf-8") as f:
            html = f.read()
            html = html.replace('id="viewBt" hidden', 'id="viewBt"').replace('id="viewMain"', 'id="viewMain" hidden')
            return HTMLResponse(content=html, headers=headers)
    return get_web_ui()


# -------------------------------------------------------------
# Task 10: Progressive Web App (PWA) Manifest & Service Worker
# -------------------------------------------------------------
@app.get("/manifest.json", include_in_schema=False)
def get_pwa_manifest():
    """Serve PWA Web App Manifest."""
    manifest_path = os.path.join(STATIC_DIR, "manifest.json")
    if os.path.exists(manifest_path):
        return FileResponse(manifest_path, media_type="application/manifest+json")
    return Response(content="{}", media_type="application/manifest+json")


@app.get("/sw.js", include_in_schema=False)
@app.get("/service-worker.js", include_in_schema=False)
def get_pwa_service_worker():
    """Serve PWA Service Worker with root scope permissions and no-cache policy."""
    sw_path = os.path.join(STATIC_DIR, "sw.js")
    headers = {
        "Service-Worker-Allowed": "/",
        "Cache-Control": "no-cache, no-store, must-revalidate",
        "Pragma": "no-cache",
        "Expires": "0"
    }
    if os.path.exists(sw_path):
        return FileResponse(sw_path, media_type="application/javascript", headers=headers)
    return Response(content="// Service worker not found", media_type="application/javascript", headers=headers)
class TaskEnqueueResponse(BaseModel):
    task_id: str
    status: str
    queue_name: str
    position_in_queue: int
    model: str
    filename: str
    submitted_at: str


class TaskStatusResponse(BaseModel):
    task_id: str
    status: str
    created_at: Optional[str] = None
    started_at: Optional[str] = None
    ended_at: Optional[str] = None
    result: Optional[Dict[str, Any]] = None
    error: Optional[str] = None


@app.get("/health", tags=["Monitoring"])
def get_system_health() -> Dict[str, Any]:
    """Retrieve Pi 5 hardware telemetry and services health."""
    redis_ok = False
    try:
        redis_ok = redis_conn.ping()
    except Exception as _exc:
        _log.debug("main.py:358 略過：%s", _exc)

    ollama_ok = False
    active_models: List[str] = []
    try:
        resp = requests.get("http://127.0.0.1:11434/api/tags", timeout=2)
        if resp.status_code == 200:
            ollama_ok = True
            active_models = [m.get("name") for m in resp.json().get("models", [])]
    except Exception as _exc:
        _log.debug("main.py:368 略過：%s", _exc)

    temp_c = 0.0
    try:
        res = subprocess.run(["vcgencmd", "measure_temp"], capture_output=True, text=True, timeout=2)
        temp_c = float(res.stdout.strip().replace("temp=", "").replace("'C", ""))
    except Exception as _exc:
        _log.debug("main.py:375 略過：%s", _exc)

    free_ram_mb = 0
    total_ram_mb = 0
    try:
        res = subprocess.run(["free", "-m"], capture_output=True, text=True, timeout=2)
        for line in res.stdout.splitlines():
            if line.startswith("Mem:"):
                parts = line.split()
                total_ram_mb = int(parts[1])
                free_ram_mb = int(parts[6])  # available RAM
    except Exception as _exc:
        _log.debug("main.py:387 略過：%s", _exc)

    llm_backend_label = "n/a"
    try:
        from llm_backend import get_backend
        llm_backend_label = get_backend().label
    except Exception as e:
        print(f"[Health] llm backend probe failed: {e}")
    npu: Dict[str, Any] = {}
    try:
        from npu_share import npu_models
        npu = npu_models()
    except Exception as e:
        print(f"[Health] npu models probe failed: {e}")

    return {
        # redis／RQ 是舊的程式碼審查佇列，LocalNote 錄音、紀要、翻譯都不用 (2026-11-20 使用者同意不再算進健康狀態)；
        # 健康 = 有可用的 LLM 後端 (Hailo 或 CPU Ollama)
        "status": "healthy" if (ollama_ok or llm_backend_label.startswith("Hailo")) else "degraded",
        "redis_connected": redis_ok,   # 僅供參考 (舊佇列)，不影響 status
        "ollama_running": ollama_ok,
        "llm_backend": llm_backend_label,
        "npu": npu,
        "available_models_count": len(active_models),
        "cpu_temperature_c": temp_c,
        "ram_available_mb": free_ram_mb,
        "ram_total_mb": total_ram_mb,
        "queue_length": _queue_len() if redis_ok else 0,
        "server_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    }


@app.get("/api/models", tags=["Models"])
def list_models() -> Dict[str, Any]:
    """List available LLM models in local Ollama instance."""
    try:
        resp = requests.get("http://127.0.0.1:11434/api/tags", timeout=5)
        resp.raise_for_status()
        return resp.json()
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Failed to query Ollama models: {str(e)}"
        )


@app.post("/api/tasks", response_model=TaskEnqueueResponse, status_code=status.HTTP_202_ACCEPTED, tags=["Tasks"])
def create_task(req: CodeTaskRequest) -> TaskEnqueueResponse:
    """Submit a new code review task to the Redis Queue."""
    task_payload = req.model_dump()
    job = task_queue.enqueue(
        analyze_code_task,
        task_payload,
        job_timeout=600,
        result_ttl=86400  # Keep result in Redis for 24 hours
    )

    return TaskEnqueueResponse(
        task_id=job.id,
        status=job.get_status() or "queued",
        queue_name=QUEUE_NAME,
        position_in_queue=len(task_queue),
        model=req.model,
        filename=req.filename,
        submitted_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    )


@app.get("/api/tasks/{task_id}", response_model=TaskStatusResponse, tags=["Tasks"])
def get_task_status(task_id: str) -> TaskStatusResponse:
    """Retrieve execution status and generated results of a submitted task."""
    try:
        job = Job.fetch(task_id, connection=redis_conn)
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Task ID '{task_id}' not found in Redis."
        )

    job_status = job.get_status()
    created_at = job.created_at.strftime("%Y-%m-%d %H:%M:%S") if job.created_at else None
    started_at = job.started_at.strftime("%Y-%m-%d %H:%M:%S") if job.started_at else None
    ended_at = job.ended_at.strftime("%Y-%m-%d %H:%M:%S") if job.ended_at else None

    return TaskStatusResponse(
        task_id=task_id,
        status=job_status,
        created_at=created_at,
        started_at=started_at,
        ended_at=ended_at,
        result=job.result if job.is_finished else None,
        error=str(job.exc_info) if job.is_failed else None
    )


@app.get("/api/queue", tags=["Monitoring"])
def get_queue_status() -> Dict[str, Any]:
    """Inspect queue depth and active jobs."""
    try:
        return {
            "queue_name": QUEUE_NAME,
            "queued_jobs_count": len(task_queue),
            "started_jobs_count": task_queue.started_job_registry.count,
            "finished_jobs_count": task_queue.finished_job_registry.count,
            "failed_jobs_count": task_queue.failed_job_registry.count
        }
    except Exception as e:   # redis 套件在、但 redis-server 沒跑 (LocalNote 不需要 redis)
        raise HTTPException(status_code=503, detail=f"任務佇列無法使用 (redis): {e}")


class NetworkSwitchRequest(BaseModel):
    target_mode: str = Field(..., description="'ap' for standalone hotspot (10.20.0.1) or 'sta' for home Wi-Fi")


@app.get("/api/network/status", tags=["Network"])
def get_network_status() -> Dict[str, Any]:
    """Get active Wi-Fi profile, IP address, and operational mode."""
    from hotspot_controller import find_sta_profile

    mode = "unknown"
    active_conn = "none"
    current_ip = "0.0.0.0"

    try:
        # Query active connection for wlan0
        res = subprocess.run(["nmcli", "-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "device"], capture_output=True, text=True, timeout=3)
        for line in res.stdout.splitlines():
            parts = line.strip().split(":")
            if len(parts) >= 4 and parts[0] == "wlan0":
                active_conn = parts[3]
                if "Hotspot" in active_conn or "ap" in active_conn.lower():
                    mode = "ap"
                elif active_conn != "--" and len(active_conn) > 0:
                    mode = "sta"
                break
    except Exception as e:
        _log.debug("main.py:514 略過：%s", e)

    try:
        # Query IP on wlan0
        ip_res = subprocess.run(["ip", "-4", "addr", "show", "wlan0"], capture_output=True, text=True, timeout=3)
        for line in ip_res.stdout.splitlines():
            line = line.strip()
            if line.startswith("inet "):
                current_ip = line.split()[1].split("/")[0]
                break
    except Exception as _exc:
        _log.debug("main.py:525 略過：%s", _exc)

    return {
        "mode": mode,
        "active_connection": active_conn,
        "current_ip": current_ip,
        "hostname": SYSTEM_HOSTNAME,
        "hotspot_gateway_ip": "10.20.0.1",
        "hotspot_ssid": DEFAULT_HOTSPOT_SSID,
        "sta_ssid": find_sta_profile()
    }


@app.post("/api/network/switch", tags=["Network"])
def switch_network_mode(req: NetworkSwitchRequest) -> Dict[str, Any]:
    """Switch Raspberry Pi 5 Wi-Fi mode between Client (STA) and Hotspot (AP) with Watchdog Fail-Safe."""
    import hotspot_controller

    _refuse_while_recording(NET_RECORDING_DETAIL)
    target = req.target_mode.lower()
    if target not in ["ap", "sta"]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="target_mode must be 'ap' (hotspot) or 'sta' (client WiFi)"
        )

    profile_name = f"Pi5-Hotspot ({DEFAULT_HOTSPOT_SSID})" if target == "ap" else hotspot_controller.find_sta_profile() or "家用 Wi-Fi"
    new_ip = "10.20.0.1" if target == "ap" else f"{SYSTEM_HOSTNAME}.local"      # 位址由分享器給，換 Wi-Fi 就不一樣

    if target == "ap":
        hotspot_controller.switch_to_ap(timeout_sec=180)
    else:
        hotspot_controller.switch_to_sta()

    return {
        "status": "success",
        "switched_to": target,
        "profile": profile_name,
        "target_ip": new_ip,
        "watchdog_timeout_sec": 180 if target == "ap" else 0,
        "message": f"切換指令已安全啟動！Pi 5 即將切換至 {profile_name} (IP: {new_ip})。\n🛡️ 防失聯看門狗已啟動：若 3 分鐘內未有連線將自動復歸家用 Wi-Fi！"
    }


@app.post("/api/network/keepalive", tags=["Network"])
def keepalive_network() -> Dict[str, Any]:
    """Signal watchdog that Web UI client is actively browsing, extending AP session."""
    import hotspot_controller
    hotspot_controller.touch_keepalive()
    return {"status": "ok", "message": "Watchdog keepalive touched"}


# =============================================================================
# Bluetooth & Voice Application API Endpoints
# =============================================================================

# Add telegram_agent to sys.path for direct access to bt & voice modules
_possible_agent_dirs = [
    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "telegram_agent"),
    "/home/pi/pi5-llm-arena/telegram_agent",
    "/home/pi/telegram_agent"
]
for d in _possible_agent_dirs:
    if os.path.exists(d) and d not in sys.path:
        sys.path.append(d)

from voice_memory import get_in_memory_cache_dir, get_cache_stats

AUDIO_CACHE_DIR = get_in_memory_cache_dir()
os.makedirs(AUDIO_CACHE_DIR, exist_ok=True)
print(f"[Main] In-Memory Audio Cache initialized at: {AUDIO_CACHE_DIR}")


class BTPairRequest(BaseModel):
    target: str = Field(..., description="Device MAC address, list index, or name")


class BTConnectRequest(BaseModel):
    target: Optional[str] = Field(default=None, description="Device MAC address, or None for default")


class BTAutoConnectRequest(BaseModel):
    mac: str = Field(..., description="Device MAC address")
    auto_connect: bool = Field(..., description="Whether to auto-connect to this device")
    set_default: Optional[bool] = Field(default=False, description="Whether to set as primary default device")


class BTRemoveRequest(BaseModel):
    mac: str = Field(..., description="Device MAC address to untrust and remove")


class VoiceRecordRequest(BaseModel):
    duration_sec: int = Field(default=5, ge=2, le=120, description="Recording duration in seconds")


class VoiceTranslateRequest(BaseModel):
    text: str = Field(..., description="Text to translate")
    direction: str = Field(default="zh2en", description="'zh2en' or 'en2zh'")


class VoiceTTSRequest(BaseModel):
    text: str = Field(..., description="Text to synthesize")
    voice: Optional[str] = Field(default="zh-TW-HsiaoChenNeural", description="Neural TTS Voice")
    play_on_speaker: Optional[bool] = Field(default=True, description="Whether to play on Bluetooth speaker directly")


_last_bt_status_cache: Dict[str, Any] = {}
_last_bt_status_time: float = 0.0
# 同時只有一個執行緒去跑 bluetoothctl／hcitool（11-24 Mac N4 審查：8fe11dc 之後 ws_telemetry_loop／/ws 走 to_thread、
# 同步 API 端點走 threadpool，快取 3 s 過期時幾個執行緒會同時刷新）。拿到鎖後 _impl 會再看一次快取，剛被別人刷新就直接回快取。
_bt_status_lock = threading.Lock()


@app.get("/api/bt/status", tags=["Bluetooth"])
def get_bt_status() -> Dict[str, Any]:
    """Retrieve Bluetooth controller and paired audio devices status."""
    from voice_streaming import is_any_recording_active
    if is_any_recording_active():   # 錄音中只回快取、不排隊等鎖；快取是空的也不刷新（11-24 Mac N6：服務剛重啟就錄音會跑 bluetoothctl）
        return _last_bt_status_cache or _bt_recording_placeholder()
    with _bt_status_lock:
        return _get_bt_status_impl()


def _bt_recording_placeholder() -> Dict[str, Any]:
    """錄音中、還沒有快取時回這個：不跑任何 bluetoothctl／hcitool（CLAUDE.md 重點一 嚴格禁忌 2）。connected=None＝不知道。"""
    return {"status_text": "錄音中，藍牙狀態暫不查詢", "connected": None, "state_hash": "recording", "trusted_devices": []}


def _get_bt_status_impl() -> Dict[str, Any]:
    global _last_bt_status_cache, _last_bt_status_time
    import time
    import re
    from voice_streaming import is_any_recording_active

    now = time.time()
    # 錄音進行中或快取未過期 (3秒內)：直接回傳快取，嚴禁執行任何藍牙終端子進程干擾 SCO 語音
    # 等鎖期間開始錄音、快取又是空的也不跑（11-25 Mac N12：原本只在有快取時才擋，第一個 bluetoothctl 會照跑）
    if is_any_recording_active():
        return _last_bt_status_cache or _bt_recording_placeholder()

    if (now - _last_bt_status_time < 3.0) and _last_bt_status_cache:
        return _last_bt_status_cache

    try:
        from bluetooth_manager import get_full_bt_status, load_bt_config
        status_text = get_full_bt_status()
        config = load_bt_config()

        # 1. 檢測真實連線中的藍牙設備 (優先查詢 devices Connected，避免誤判離線設備)
        connected_mac = None
        connected_name = None
        battery_level = None
        rssi = None
        rssi_kind = None  # "dbm" (BlueZ RSSI property) | "golden_delta" (HCI Read_RSSI: dB relative to Golden Receive Power Range)
        signal_level_pct = 0
        link_quality = 0

        res_conn = subprocess.run(["bluetoothctl", "devices", "Connected"], capture_output=True, text=True, timeout=3)
        for line in res_conn.stdout.strip().split("\n"):
            m_c = re.match(r"^Device\s+([0-9A-Fa-f:]{17})\s*(.*)$", line.strip())
            if m_c:
                connected_mac = m_c.group(1).upper()
                connected_name = m_c.group(2).strip() or None
                break

        # 備用檢查：若 devices Connected 未列出，查詢 bluetoothctl info 確認是否包含 Connected: yes
        if is_any_recording_active():   # 刷新途中開始錄音：後面的 bluetoothctl 都不跑（11-24 Mac N6）
            return _last_bt_status_cache or _bt_recording_placeholder()
        if not connected_mac:
            res_info_any = subprocess.run(["bluetoothctl", "info"], capture_output=True, text=True, timeout=3)
            if "Connected: yes" in res_info_any.stdout:
                m_dev = re.search(r"Device\s+([0-9A-Fa-f:]{17})", res_info_any.stdout)
                if m_dev:
                    connected_mac = m_dev.group(1).upper()
                    m_name = re.search(r"Name:\s*(.+)", res_info_any.stdout)
                    if m_name:
                        connected_name = m_name.group(1).strip()

        # 2. 若有設備已連線，針對該設備提取電池電量與訊號強度
        if is_any_recording_active():
            return _last_bt_status_cache or _bt_recording_placeholder()
        if connected_mac:
            res_dev_info = subprocess.run(["bluetoothctl", "info", connected_mac], capture_output=True, text=True, timeout=3)
            if not connected_name:
                m_n = re.search(r"Name:\s*(.+)", res_dev_info.stdout)
                if m_n:
                    connected_name = m_n.group(1).strip()

            # 電量解析 (支援 0x.. (85) 與純數字 (85))
            m_bat = re.search(r"Battery Percentage:\s*.*\((\d+)\)", res_dev_info.stdout) or re.search(r"Battery Percentage:\s*(\d+)", res_dev_info.stdout)
            if m_bat:
                battery_level = int(m_bat.group(1))

            # RSSI 訊號強度解析
            m_rssi = re.search(r"RSSI:\s*(-?\d+)", res_dev_info.stdout)
            if m_rssi:
                rssi = int(m_rssi.group(1))
                rssi_kind = "dbm"

            # 錄音未進行時，若 BlueZ 未回報 RSSI 且具備 hcitool，嘗試安全獲取
            if rssi is None and not is_any_recording_active():
                try:
                    res_hcitool = subprocess.run(["hcitool", "rssi", connected_mac], capture_output=True, text=True, timeout=2)
                    m_h_rssi = re.search(r"RSSI return value:\s*(-?\d+)", res_hcitool.stdout)
                    if m_h_rssi:
                        rssi = int(m_h_rssi.group(1))
                        # NOTE: for BR/EDR links HCI Read_RSSI is NOT dBm. It is the offset from the
                        # Golden Receive Power Range: 0 = inside the range (ideal), negative = dB below it.
                        rssi_kind = "golden_delta"
                except Exception as _exc:
                    _log.debug("main.py:739 略過：%s", _exc)

            # 計算訊號百分比：dBm 依 -100 ~ -40 轉換；golden_delta 以 0 為滿分、每低 1 dB 扣 3%
            if rssi is not None and rssi_kind == "dbm":
                signal_level_pct = max(10, min(100, int((rssi + 100) * 1.8)))
            elif rssi is not None and rssi_kind == "golden_delta":
                signal_level_pct = max(5, min(100, 100 + rssi * 3)) if rssi <= 0 else 100
            else:
                signal_level_pct = 90
            link_quality = int(signal_level_pct * 2.55)

        state_hash = f"{connected_mac}_{connected_name}_{battery_level}_{rssi}"

        # 3. 取得已信任設備清單
        trusted_devices = []
        if is_any_recording_active():
            return _last_bt_status_cache or _bt_recording_placeholder()
        try:
            res_trusted = subprocess.run(["bluetoothctl", "devices", "Trusted"], capture_output=True, text=True, timeout=3)
            auto_map = config.get("auto_connect_devices", {})
            for line in res_trusted.stdout.strip().split("\n"):
                m_dev = re.match(r"^Device\s+([0-9A-Fa-f:]{17})\s+(.*)$", line.strip())
                if m_dev:
                    d_mac = m_dev.group(1).upper()
                    d_name = m_dev.group(2).strip()
                    is_def = (d_mac == (config.get("default_mac") or "").upper())
                    is_conn = (d_mac == (connected_mac or "").upper())
                    auto_conn = auto_map.get(d_mac, is_def)
                    trusted_devices.append({
                        "mac": d_mac,
                        "name": d_name,
                        "connected": is_conn,
                        "is_default": is_def,
                        "auto_connect": auto_conn,
                        "battery_level": battery_level if is_conn else None,
                        "rssi": rssi if is_conn else None,
                        "rssi_kind": rssi_kind if is_conn else None
                    })
        except Exception as e_t:
            logger.warning(f"Error fetching trusted devices: {e_t}")

        res_data = {
            "status_text": status_text,
            "connected": connected_mac is not None,
            "connected_mac": connected_mac,
            "connected_name": connected_name,
            "battery_level": battery_level,
            "link_quality": link_quality,
            "signal_level_pct": signal_level_pct,
            "rssi": rssi,
            "rssi_kind": rssi_kind,
            "state_hash": state_hash,
            "default_mac": config.get("default_mac"),
            "default_name": config.get("default_name"),
            "trusted_devices": trusted_devices
        }
        _last_bt_status_cache = res_data
        _last_bt_status_time = now
        return res_data
    except Exception as e:
        if _last_bt_status_cache:
            return _last_bt_status_cache
        return {
            "status_text": f"藍牙狀態獲取失敗: {str(e)}",
            "connected": False,
            "state_hash": f"err_{str(e)}",
            "trusted_devices": [],
            "error": str(e)
        }


@app.post("/api/bt/scan", tags=["Bluetooth"])
def scan_bt_devices(timeout_sec: int = 10) -> Dict[str, Any]:
    """Scan for nearby Bluetooth audio devices."""
    _refuse_while_recording(BT_RECORDING_DETAIL)
    try:
        from bluetooth_manager import scan_devices
        devices = scan_devices(timeout_sec=timeout_sec)
        return {
            "status": "success",
            "ok": True,
            "msg": f"找到 {len(devices)} 個可用藍牙音訊設備",
            "count": len(devices),
            "devices": devices
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"藍牙掃描失敗: {str(e)}")


@app.post("/api/bt/pair", tags=["Bluetooth"])
def pair_bt_device(req: BTPairRequest) -> Dict[str, Any]:
    """Pair and trust a target Bluetooth headset."""
    _refuse_while_recording(BT_RECORDING_DETAIL)
    try:
        from bluetooth_manager import pair_and_trust
        ok, msg = pair_and_trust(req.target)
        if not ok:
            raise HTTPException(status_code=400, detail=msg)
        return {"status": "success", "message": msg}
    except Exception as e:
        if isinstance(e, HTTPException):
            raise e
        raise HTTPException(status_code=500, detail=f"配對失敗: {str(e)}")


@app.post("/api/bt/trusted/auto_connect", tags=["Bluetooth"])
def set_bt_device_auto_connect(req: BTAutoConnectRequest) -> Dict[str, Any]:
    """Toggle auto-connect setting or set default for a trusted Bluetooth device."""
    try:
        from bluetooth_manager import load_bt_config, save_bt_config
        config = load_bt_config()
        if "auto_connect_devices" not in config or not isinstance(config["auto_connect_devices"], dict):
            config["auto_connect_devices"] = {}

        target_mac = req.mac.upper()
        config["auto_connect_devices"][target_mac] = req.auto_connect

        if req.set_default:
            config["default_mac"] = target_mac
            # Resolve name
            res_info = subprocess.run(["bluetoothctl", "info", target_mac], capture_output=True, text=True, timeout=3)
            m = re.search(r"Name:\s*(.+)", res_info.stdout)
            if m:
                config["default_name"] = m.group(1).strip()

        save_bt_config(config)

        # Invalidate status cache
        global _last_bt_status_time, _last_bt_status_cache
        _last_bt_status_time = 0.0
        _last_bt_status_cache = {}

        return {
            "status": "success",
            "message": f"已更新 {target_mac} 自動連線設定為 {'啟用' if req.auto_connect else '停用'}",
            "config": config
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"設定失敗: {str(e)}")


@app.post("/api/bt/remove", tags=["Bluetooth"])
@app.post("/api/bt/untrust", tags=["Bluetooth"], include_in_schema=False)
def remove_bt_device(req: BTRemoveRequest) -> Dict[str, Any]:
    """Untrust and remove a paired Bluetooth device."""
    _refuse_while_recording(BT_RECORDING_DETAIL)
    try:
        from bluetooth_manager import load_bt_config, save_bt_config
        target_mac = req.mac.upper()

        # 1. If currently connected, disconnect first
        subprocess.run(["bluetoothctl", "disconnect", target_mac], capture_output=True, text=True, timeout=5)

        # 2. Untrust & Remove from BlueZ
        subprocess.run(["bluetoothctl", "untrust", target_mac], capture_output=True, text=True, timeout=5)
        subprocess.run(["bluetoothctl", "remove", target_mac], capture_output=True, text=True, timeout=5)

        # 3. Clean up config (auto_connect_devices & default_mac)
        config = load_bt_config()
        if "auto_connect_devices" in config and isinstance(config["auto_connect_devices"], dict):
            if target_mac in config["auto_connect_devices"]:
                del config["auto_connect_devices"][target_mac]
        if (config.get("default_mac") or "").upper() == target_mac:
            config["default_mac"] = None
            config["default_name"] = None
        save_bt_config(config)

        # Invalidate status cache
        global _last_bt_status_time, _last_bt_status_cache
        _last_bt_status_time = 0.0
        _last_bt_status_cache = {}

        return {
            "status": "success",
            "ok": True,
            "message": f"已成功移除耳麥設備 {target_mac}",
            "mac": target_mac
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"移除設備失敗: {str(e)}")


@app.post("/api/bt/connect", tags=["Bluetooth"])
def connect_bt_device(req: Optional[BTConnectRequest] = None) -> Dict[str, Any]:
    """Connect to default or specified Bluetooth headset, automatically disconnecting any existing device first."""
    _refuse_while_recording(BT_RECORDING_DETAIL)
    try:
        import time
        from bluetooth_manager import load_bt_config, _switch_pipewire_default_sink
        
        target_mac = req.target.strip() if (req and req.target) else None
        if not target_mac:
            cfg = load_bt_config()
            target_mac = cfg.get("default_mac")
            if not target_mac:
                raise HTTPException(status_code=400, detail="尚未設定預設耳麥，請指定欲連線設備的 MAC 位址。")

        target_mac_upper = target_mac.upper()

        # 0. 查詢目標設備目前狀態，若已經是連線中，直接確保 PipeWire sink 並回傳成功
        res_target_check = subprocess.run(["bluetoothctl", "info", target_mac_upper], capture_output=True, text=True, timeout=3)
        if "Connected: yes" in res_target_check.stdout:
            m_target_name = re.search(r"Name:\s*(.+)", res_target_check.stdout)
            dname = m_target_name.group(1).strip() if m_target_name else "耳麥"
            _switch_pipewire_default_sink(dname)
            return {
                "status": "success",
                "ok": True,
                "msg": f"🎧 耳麥 {dname} ({target_mac_upper}) 已處於連線狀態",
                "message": f"🎧 耳麥 {dname} ({target_mac_upper}) 已處於連線狀態"
            }

        # 1. 偵測目前所有連線中的藍牙設備，若存在非目標設備則先自動中斷 (Auto-Disconnect)
        res_conn = subprocess.run(["bluetoothctl", "devices", "Connected"], capture_output=True, text=True, timeout=4)
        connected_macs = []
        for line in res_conn.stdout.splitlines():
            parts = line.strip().split()
            if len(parts) >= 2 and parts[0].lower() == "device":
                connected_macs.append(parts[1].upper())

        for curr_mac in connected_macs:
            if curr_mac != target_mac_upper:
                print(f"[BT Handover] 自動中斷已連線設備 {curr_mac}，以準備切換至 {target_mac}")
                subprocess.run(["bluetoothctl", "disconnect", curr_mac], capture_output=True, text=True, timeout=5)
                # 等待確認斷開，避免 BlueZ 狀態競爭
                for _ in range(5):
                    time.sleep(0.3)
                    chk = subprocess.run(["bluetoothctl", "info", curr_mac], capture_output=True, text=True, timeout=2)
                    if "Connected: yes" not in chk.stdout:
                        break

        # 2. 連線到目標 MAC (提供 12 秒交握逾時)
        res = subprocess.run(["bluetoothctl", "connect", target_mac_upper], capture_output=True, text=True, timeout=12)
        res_info = subprocess.run(["bluetoothctl", "info", target_mac_upper], capture_output=True, text=True, timeout=3)
        dev_name = "耳麥"
        m = re.search(r"Name:\s*(.+)", res_info.stdout)
        if m:
            dev_name = m.group(1).strip()

        is_conn_now = ("Connected: yes" in res_info.stdout) or ("Connection successful" in res.stdout)
        
        # 3. 若初次連線因交握競態失敗，嘗試第二次快速重試
        if not is_conn_now:
            time.sleep(0.8)
            res2 = subprocess.run(["bluetoothctl", "connect", target_mac_upper], capture_output=True, text=True, timeout=8)
            res_info2 = subprocess.run(["bluetoothctl", "info", target_mac_upper], capture_output=True, text=True, timeout=3)
            is_conn_now = ("Connected: yes" in res_info2.stdout) or ("Connection successful" in res2.stdout)

        # Invalidate cache
        global _last_bt_status_time
        _last_bt_status_time = 0.0

        if is_conn_now:
            _switch_pipewire_default_sink(dev_name)
            return {
                "status": "success",
                "ok": True,
                "msg": f"🎧 已成功連線至耳麥：{dev_name} ({target_mac_upper})",
                "message": f"🎧 已成功連線至耳麥：{dev_name} ({target_mac_upper})"
            }
        else:
            # 分析具體錯誤原因回報
            fail_detail = res.stdout + " " + res.stderr
            if "page-timeout" in fail_detail.lower():
                reason = "連線超時 (Page Timeout)。請確認該耳麥已開機、未在充電倉中，且未被其他手機/電腦佔線。"
            elif "not available" in fail_detail.lower():
                reason = "藍牙控制器回報設備不可用。請確認耳麥處於靠近樹莓派的有效距離內。"
            else:
                reason = "請確認耳麥處於開機或待連線狀態後重試。"
            raise HTTPException(status_code=400, detail=f"連線至 {dev_name} ({target_mac_upper}) 失敗：{reason}")
    except Exception as e:
        if isinstance(e, HTTPException):
            raise e
        raise HTTPException(status_code=500, detail=f"連線失敗: {str(e)}")


@app.post("/api/bt/disconnect", tags=["Bluetooth"])
def disconnect_bt_device() -> Dict[str, Any]:
    """Disconnect active Bluetooth device."""
    _refuse_while_recording(BT_RECORDING_DETAIL)
    try:
        from bluetooth_manager import disconnect_device
        ok, msg = disconnect_device()
        # Invalidate cache
        global _last_bt_status_time
        _last_bt_status_time = 0.0
        return {
            "status": "success" if ok else "failed",
            "ok": ok,
            "msg": msg,
            "message": msg
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"中斷連線失敗: {str(e)}")


@app.get("/api/system/memory_cache", tags=["System"])
def get_memory_cache_info() -> Dict[str, Any]:
    """Retrieve in-memory audio ring buffer capacity, RAM usage, and 0-disk-wear status."""
    return get_cache_stats()


class VoiceProcessRequest(BaseModel):
    audio_id: str = Field(..., description="Unique ID returned from /api/voice/record")


# -------------------------------------------------------------
# Streaming Chunking STT Endpoints (Task 01)
# -------------------------------------------------------------
@app.post("/api/voice/stream/start", tags=["Voice Streaming"])
async def start_voice_stream(req: VoiceRecordRequest) -> Dict[str, Any]:
    """
    Start real-time pipelined audio recording and streaming chunking STT.
    Records via ffmpeg while simultaneously cutting 6s chunks and transcribing in background.
    """
    from voice_streaming import create_streaming_session
    _refuse_while_recording(MIC_BUSY_DETAIL)
    session = create_streaming_session(duration_sec=req.duration_sec, base_dir=AUDIO_CACHE_DIR)
    started = await session.start()
    if not started:
        raise HTTPException(status_code=500, detail="無法啟動串流錄音，請檢查藍牙耳麥是否連線。")
    return {
        "status": "started",
        "session_id": session.session_id,
        "duration_sec": req.duration_sec
    }


@app.get("/api/voice/stream/{session_id}/events", tags=["Voice Streaming"])
async def get_voice_stream_events(session_id: str):
    """
    SSE endpoint providing real-time progressive STT events (chunk, stt_completed, translating, session_completed).
    """
    from voice_streaming import get_streaming_session
    session = get_streaming_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="找不到指定的串流錄音工作階段。")

    return StreamingResponse(
        session.event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no"
        }
    )


@app.post("/api/voice/stream/{session_id}/stop", tags=["Voice Streaming"])
async def stop_voice_stream(session_id: str) -> Dict[str, Any]:
    """Manually stop streaming recording early."""
    from voice_streaming import get_streaming_session
    session = get_streaming_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="找不到指定的串流錄音工作階段。")
    await session.stop()
    return {"status": "stopping", "session_id": session_id}


@app.post("/api/voice/record", tags=["Voice"])
async def record_only_endpoint(req: VoiceRecordRequest) -> Dict[str, Any]:
    """
    Step 1 of progressive voice pipeline:
    Record audio from Bluetooth headset and convert to MP3 within 0.5s.
    Returns immediately so user can preview/playback audio without waiting for AI models.
    """
    import uuid
    import asyncio
    from voice_pipeline import record_audio_from_mic

    _refuse_while_recording(MIC_BUSY_DETAIL)
    record_id = uuid.uuid4().hex[:8]
    raw_ogg = os.path.join(AUDIO_CACHE_DIR, f"rec_{record_id}.ogg")
    mp3_file = f"rec_{record_id}.mp3"
    raw_mp3 = os.path.join(AUDIO_CACHE_DIR, mp3_file)

    # 1. Record from mic (asyncio execution)
    success = await record_audio_from_mic(req.duration_sec, raw_ogg)
    if not success or not os.path.exists(raw_ogg) or os.path.getsize(raw_ogg) == 0:
        raise HTTPException(status_code=500, detail="麥克風錄音失敗，請確認藍牙耳麥連線正常且麥克風開啟。")

    # 2. Non-blocking MP3 conversion via asyncio subprocess
    try:
        proc = await asyncio.create_subprocess_exec(
            "ffmpeg", "-y", "-i", raw_ogg, "-c:a", "libmp3lame", "-b:a", "128k", raw_mp3,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL
        )
        await proc.communicate()
        audio_url = f"/audio/{mp3_file}" if os.path.exists(raw_mp3) else f"/audio/rec_{record_id}.ogg"
    except Exception:
        audio_url = f"/audio/rec_{record_id}.ogg"

    return {
        "status": "success",
        "audio_id": record_id,
        "audio_url": audio_url,
        "duration_sec": req.duration_sec
    }


@app.post("/api/voice/transcribe", tags=["Voice"])
async def transcribe_only_endpoint(req: VoiceProcessRequest) -> Dict[str, Any]:
    """
    Step 2 of progressive voice pipeline:
    Runs faster-whisper STT in a background thread and returns Traditional Chinese text immediately.
    """
    import asyncio
    from voice_pipeline import speech_to_text

    raw_ogg = os.path.join(AUDIO_CACHE_DIR, f"rec_{req.audio_id}.ogg")
    if not os.path.exists(raw_ogg):
        raise HTTPException(status_code=404, detail="音訊檔案不存在，請重新錄音。")

    transcribed_text = await asyncio.to_thread(speech_to_text, raw_ogg)
    if not transcribed_text:
        return {
            "status": "empty",
            "transcribed_text": "",
            "message": "未能辨識出清晰人聲語音。您可點擊上方播放器試聽耳麥是否有錄到聲音。"
        }

    return {
        "status": "success",
        "transcribed_text": transcribed_text
    }


@app.post("/api/voice/transcribe_and_translate", tags=["Voice"])
async def transcribe_and_translate_endpoint(req: VoiceProcessRequest) -> Dict[str, Any]:
    """
    Step 2 of progressive voice pipeline:
    Runs faster-whisper STT and local Ollama translation in background worker threads,
    preventing any event loop blocking.
    """
    import asyncio
    from voice_pipeline import speech_to_text

    raw_ogg = os.path.join(AUDIO_CACHE_DIR, f"rec_{req.audio_id}.ogg")
    if not os.path.exists(raw_ogg):
        raise HTTPException(status_code=404, detail="音訊檔案不存在，請重新錄音。")

    # 1. Run Whisper STT in worker thread (non-blocking)
    transcribed_text = await asyncio.to_thread(speech_to_text, raw_ogg)
    if not transcribed_text:
        return {
            "status": "empty",
            "transcribed_text": "",
            "english_translation": "",
            "message": "未能辨識出清晰人聲語音。您可點擊上方播放器試聽耳麥是否有收到聲音。"
        }

    # 2. Run LLM translation in worker thread (non-blocking; Hailo-10H preferred, CPU fallback)
    def do_translate(text: str) -> str:
        from llm_backend import chat_complete, LLMError
        system = (
            "You are a professional bilingual interpreter. "
            "Translate the user's Traditional Chinese speech into natural, fluent, idiomatic English. "
            "Output ONLY the translated English text without explanations, notes, or Chinese characters."
        )
        try:
            translated, _ = chat_complete(text, system=system, temperature=0.2, num_predict=256, timeout=60)
            return translated
        except LLMError as e:
            return f"[翻譯失敗: {str(e)}]"

    english_translation = await asyncio.to_thread(do_translate, transcribed_text)

    return {
        "status": "success",
        "transcribed_text": transcribed_text,
        "english_translation": english_translation
    }


@app.post("/api/voice/record_and_transcribe", tags=["Voice"])
async def record_and_transcribe(req: VoiceRecordRequest) -> Dict[str, Any]:
    """
    Combined endpoint (backward-compatible, non-blocking):
    Records audio and executes AI processing in background threads.
    """
    import uuid
    import asyncio
    from voice_pipeline import record_audio_from_mic, speech_to_text

    _refuse_while_recording(MIC_BUSY_DETAIL)
    record_id = uuid.uuid4().hex[:8]
    raw_ogg = os.path.join(AUDIO_CACHE_DIR, f"rec_{record_id}.ogg")
    mp3_file = f"rec_{record_id}.mp3"
    raw_mp3 = os.path.join(AUDIO_CACHE_DIR, mp3_file)

    # 1. Record from mic
    success = await record_audio_from_mic(req.duration_sec, raw_ogg)
    if not success or not os.path.exists(raw_ogg) or os.path.getsize(raw_ogg) == 0:
        raise HTTPException(status_code=500, detail="麥克風錄音失敗，請檢查藍牙耳麥是否連線並開啟麥克風。")

    # 2. Fast non-blocking MP3 conversion
    try:
        proc = await asyncio.create_subprocess_exec(
            "ffmpeg", "-y", "-i", raw_ogg, "-c:a", "libmp3lame", "-b:a", "128k", raw_mp3,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL
        )
        await proc.communicate()
        audio_url = f"/audio/{mp3_file}" if os.path.exists(raw_mp3) else f"/audio/rec_{record_id}.ogg"
    except Exception:
        audio_url = f"/audio/rec_{record_id}.ogg"

    # 3. Whisper STT in worker thread
    transcribed_text = await asyncio.to_thread(speech_to_text, raw_ogg)
    if not transcribed_text:
        return {
            "status": "empty",
            "transcribed_text": "",
            "english_translation": "",
            "audio_url": audio_url,
            "message": "未能辨識出清晰人聲語音，但錄音已完成。您可點擊下方播放器試聽錄音內容。"
        }

    # 4. LLM translation in worker thread (Hailo-10H preferred, CPU fallback)
    def do_translate(text: str) -> str:
        from llm_backend import chat_complete, LLMError
        system = (
            "You are a professional bilingual interpreter. "
            "Translate the user's Traditional Chinese speech into natural, fluent, idiomatic English. "
            "Output ONLY the translated English text without explanations, notes, or Chinese characters."
        )
        try:
            translated, _ = chat_complete(text, system=system, temperature=0.2, num_predict=256, timeout=60)
            return translated
        except LLMError as e:
            print(f"[Voice] translation failed: {e}")
            return ""

    english_translation = await asyncio.to_thread(do_translate, transcribed_text)

    return {
        "status": "success",
        "transcribed_text": transcribed_text,
        "english_translation": english_translation,
        "audio_url": audio_url
    }


# -------------------------------------------------------------
# Captive Portal & Hotspot Probes (Prevent OS from dropping Wi-Fi)
# -------------------------------------------------------------
@app.get("/hotspot-detect.html", response_class=HTMLResponse, include_in_schema=False)
def captive_apple():
    """Satisfy Apple iOS / macOS captive portal probe to prevent disconnecting hotspot."""
    return HTMLResponse(content="<HTML><HEAD><TITLE>Success</TITLE></HEAD><BODY>Success</BODY></HTML>")

@app.get("/generate_204", include_in_schema=False)
@app.get("/gen_204", include_in_schema=False)
def captive_google():
    """Satisfy Android / Chrome OS captive portal probe."""
    from fastapi import Response
    return Response(status_code=204)

@app.get("/ncsi.txt", include_in_schema=False)
def captive_windows():
    """Satisfy Windows NCSI probe."""
    from fastapi.responses import PlainTextResponse
    return PlainTextResponse("Microsoft NCSI")

@app.get("/connecttest.txt", include_in_schema=False)
def captive_android_txt():
    """Satisfy Android network probe."""
    from fastapi.responses import PlainTextResponse
    return PlainTextResponse("Microsoft Connect Test")


@app.post("/api/voice/translate", tags=["Voice"])
async def translate_text(req: VoiceTranslateRequest) -> Dict[str, Any]:
    """Translate text between Traditional Chinese and English via local LLM."""
    import asyncio

    clean_text = req.text.strip() if req.text else ""
    if not clean_text:
        return {"status": "success", "translated_text": "（尚無內容可翻譯，請先錄音生成會議紀要）"}

    # 若傳入的文本包含逐字稿段落，自動剝離，僅翻譯核心紀要（摘要、待辦、決議），節省邊緣運算開銷
    for marker in ["## 逐字稿", "## 完整逐字稿", "### 逐字稿", "## Transcript"]:
        if marker in clean_text:
            clean_text = clean_text.split(marker)[0].strip()

    # 針對長篇紀要進行邊緣推論長度保護（600 字以內）
    if len(clean_text) > 600:
        clean_text = clean_text[:600] + "\n..."

    if req.direction == "zh2en":
        prompt = (
            "You are a professional bilingual interpreter. "
            "Translate the following meeting minutes summary and action items into concise, natural, fluent English. "
            "Keep clean bullet points format. Output ONLY the translated English text without explanations, notes, or Chinese characters:\n\n"
            f"{clean_text}"
        )
    else:
        prompt = (
            "請將以下會議紀要翻譯成道地流暢的繁體中文 (台灣)，保持列點格式，人名、公司名與數字照原文，僅輸出翻譯結果，不要包含任何多餘說明：\n\n"
            f"{clean_text}"
        )

    def do_call():
        from llm_backend import chat_complete, LLMError
        try:
            out, _ = chat_complete(prompt, temperature=0.2, num_predict=250, timeout=90)
            return out if out else "（模型未輸出翻譯內容）"
        except LLMError as e:
            if "timed out" in str(e).lower() or "timeout" in str(e).lower():
                return "[翻譯逾時：模型推論忙碌中，請稍後重試]"
            return f"[翻譯失敗: {str(e)}]"

    translated = await asyncio.to_thread(do_call)
    if req.direction != "zh2en":
        # 小模型常寫大陸用語 (11-03：「固件」「軟件」)；OpenCC s2twp 換成台灣用語 (韌體、軟體、影片)
        from summary_utils import to_taiwan_traditional
        translated = to_taiwan_traditional(translated)
    return {"status": "success", "translated_text": translated}


@app.post("/api/voice/tts", tags=["Voice"])
async def text_to_speech_endpoint(req: VoiceTTSRequest) -> Dict[str, Any]:
    """Synthesize text to speech using edge-tts and optionally play on speaker/headset."""
    import uuid
    from voice_pipeline import text_to_speech

    tts_id = uuid.uuid4().hex[:8]
    out_ogg = os.path.join(AUDIO_CACHE_DIR, f"tts_{tts_id}.ogg")

    # 合成裡有同步的 gTTS 網路請求與 ffmpeg 轉檔 (各最長 10 s)：整段放執行緒，不卡住 event loop (11-23)
    ok = await asyncio.to_thread(text_to_speech, req.text, out_ogg, req.voice or "zh-TW-HsiaoChenNeural")
    if not ok or not os.path.exists(out_ogg):
        raise HTTPException(status_code=500, detail="語音合成失敗")

    if req.play_on_speaker:
        # Play asynchronously through PipeWire (to bluetooth headset or onboard speaker)
        subprocess.Popen(["pw-play", out_ogg])

    return {
        "status": "success",
        "audio_url": f"/audio/tts_{tts_id}.ogg",
        "played_on_speaker": req.play_on_speaker
    }


from fastapi.staticfiles import StaticFiles
app.mount("/audio", StaticFiles(directory=AUDIO_CACHE_DIR), name="audio")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


# -------------------------------------------------------------
# Task 31: LocalNote Demo UI Adapter Endpoints
# -------------------------------------------------------------

class DemoRecordRequest(BaseModel):
    seconds: int = Field(default=90, ge=10, le=14400, description="錄音秒數 (最長 4 小時)")
    bypass_summary: Optional[bool] = Field(default=None, description="是否跳過 AI 總結，僅輸出完整逐字稿")


class DemoTranslateRequest(BaseModel):
    text: str = Field(..., description="待翻譯文字")
    to: str = Field(default="en", description="目標語言 'en' 或 'zh'")


class DemoTTSRequest(BaseModel):
    text: str = Field(..., description="待朗讀文字")
    target: str = Field("bt", description="bt：在藍牙耳麥播放；web：只合成，由網頁播放")


class DemoNetSwitchRequest(BaseModel):
    mode: str = Field(..., description="'ap' 切換為獨立熱點或 'sta' 切回家用 Wi-Fi")


class BypassSummaryConfigRequest(BaseModel):
    enabled: bool = Field(..., description="是否啟用調校模式跳過總結")


@app.post("/api/config/bypass_summary", tags=["Demo UI"])
async def set_bypass_summary_config(req: BypassSummaryConfigRequest) -> Dict[str, Any]:
    """Toggle bypassing AI summary for rapid STT tuning."""
    from meeting_minutes import minutes_manager
    minutes_manager.bypass_summary = req.enabled
    return {"bypass_summary": minutes_manager.bypass_summary}


@app.get("/api/config/bypass_summary", tags=["Demo UI"])
async def get_bypass_summary_config() -> Dict[str, Any]:
    """Get current bypass summary setting."""
    from meeting_minutes import minutes_manager
    return {"bypass_summary": getattr(minutes_manager, "bypass_summary", False)}


class MicPreferenceRequest(BaseModel):
    prefer: str = Field(..., description="bluetooth = 藍牙耳麥優先；usb = USB 麥克風優先 (偏好的不在時改用另一種)")


async def _mic_config() -> Dict[str, Any]:
    import json as _json
    from voice_pipeline import list_microphones, load_mic_preference
    try:
        proc = await asyncio.create_subprocess_exec("pw-dump", stdout=asyncio.subprocess.PIPE,
                                                    stderr=asyncio.subprocess.DEVNULL)
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=5)
        mics = list_microphones(_json.loads(out.decode("utf-8", errors="ignore")))
    except (OSError, ValueError, asyncio.TimeoutError) as e:
        logger.warning("pw-dump for microphone list failed: %s", e)
        mics = []
    return {"prefer": load_mic_preference(), "microphones": mics}


@app.get("/api/config/mic", tags=["Demo UI"])
async def get_mic_config() -> Dict[str, Any]:
    """錄音麥克風偏好與目前接著的麥克風 (藍牙耳麥、USB 麥克風)。下一場錄音生效。"""
    return await _mic_config()


class LiveAsrRequest(BaseModel):
    engine: str = Field(..., description="whisper = Hailo-10H Whisper (NPU)；sensevoice = SenseVoice (CPU 2、3；PI5_LIVE_SV_ON_BT=0 時藍牙收音仍用 Whisper)；"
                                         "qwen06／qwen17 = Qwen3-ASR-0.6B／1.7B (CPU 2、3)")


def _asr_engine_options() -> List[Dict[str, Any]]:
    """四種語音辨識引擎 (12-07 Andrew：即時稿、高精度稿都可選)，給網頁選單用。
    npu＝用不用 NPU；unavailable＝這台不能用的原因 (可以用是 None)；langs＝支援的語音語系 (None＝全部)；
    slow＝比即時慢 (當即時稿會越錄越落後)。"""
    import qwen_worker
    import refine_transcript
    from asr_language import ASR_LANG_CHOICES, SV_SUPPORTED
    from npu_share import npu_models
    return [
        {"value": "sensevoice", "label": "SenseVoice（CPU）", "npu": False, "unavailable": refine_transcript.check_available(),
         "langs": [c for c in ASR_LANG_CHOICES if c in SV_SUPPORTED], "slow": False},
        {"value": "qwen06", "label": f"{qwen_worker.NAMES['qwen06']}（CPU）", "npu": False,
         "unavailable": qwen_worker.check_available("qwen06"), "langs": None, "slow": False},
        {"value": "qwen17", "label": f"{qwen_worker.NAMES['qwen17']}（CPU）", "npu": False,
         "unavailable": qwen_worker.check_available("qwen17"), "langs": None, "slow": True},
        {"value": "whisper", "label": f"{npu_models().get('whisper') or 'Whisper'}（NPU）", "npu": True,   # NPU＝Hailo；手機選單放不下「Hailo 」
         "unavailable": None, "langs": None, "slow": False},
    ]


def _live_asr_config() -> Dict[str, Any]:
    from voice_pipeline import LIVE_SV_ON_BT, load_live_asr_preference
    from asr_language import SV_LANG_ENGINE
    import refine_transcript
    from npu_share import npu_models
    return {"engine": load_live_asr_preference(), "sensevoice_unavailable": refine_transcript.check_available(),
            "sensevoice_on_bluetooth": LIVE_SV_ON_BT, "npu": npu_models(),
            "sv_lang_engine": dict(SV_LANG_ENGINE),   # 選 SenseVoice 時這些語系改用表上的引擎 (網頁提示用)
            "engines": _asr_engine_options(), "refine_engine": refine_transcript.load_refine_asr_setting(),   # 關閉時 "off"
            "refine_language": refine_transcript.load_refine_asr_language()}


def _engine_unavailable(engine: str) -> Optional[str]:
    """這台不能用這個引擎的原因 (可以用回 None)；不認得的引擎交給存檔的函式報錯。"""
    for opt in _asr_engine_options():
        if opt["value"] == engine:
            return opt["unavailable"]
    return None


@app.get("/api/config/live_asr", tags=["Demo UI"])
async def get_live_asr_config() -> Dict[str, Any]:
    """錄音中的即時逐字稿引擎 (下一場錄音生效)；sensevoice_unavailable 不為空表示這台沒裝 sherpa-onnx 或模型。"""
    return await asyncio.to_thread(_live_asr_config)


@app.post("/api/config/live_asr", tags=["Demo UI"])
async def set_live_asr_config(req: LiveAsrRequest, request: Request) -> Dict[str, Any]:
    from voice_pipeline import save_live_asr_preference
    reason = await asyncio.to_thread(_engine_unavailable, req.engine)
    if reason:
        raise HTTPException(status_code=400, detail=f"這台不能用 {req.engine}：{reason}")
    try:
        await asyncio.to_thread(save_live_asr_preference, req.engine)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except OSError as e:
        raise HTTPException(status_code=500, detail=f"無法儲存即時逐字稿引擎：{e}")
    client_presence.announce("config", client_presence.who_from(request.headers), key="live_asr", value=req.engine)
    return await asyncio.to_thread(_live_asr_config)


class RefineAsrRequest(BaseModel):
    engine: Optional[str] = Field(None, description="高精度逐字稿的辨識引擎：sensevoice (預設)／qwen06／qwen17 (Qwen3-ASR，CPU)／whisper (Hailo Whisper 即時稿文字)；"
                                                    "off＝關閉高精度逐字稿 (只用即時逐字稿：不分說話人、不自動修同音字)")
    language: Optional[str] = Field(None, description="高精度逐字稿的語系：follow (預設，照這場錄音時的語音語系)／auto／zh／yue／en／ja／ko／fr／es／pt／it／de／ms／ar")


@app.get("/api/config/refine_asr", tags=["Demo UI"])
async def get_refine_asr_config() -> Dict[str, Any]:
    """高精度逐字稿的辨識引擎 (下一次做高精度稿生效)；回傳同 /api/config/live_asr (refine_engine＝目前設定、engines＝四種引擎)。
    refine_engine 是 off＝高精度逐字稿已關閉 (12-08)：會議整理完不自動做，POST /api/refine 回 409。"""
    return await asyncio.to_thread(_live_asr_config)


@app.post("/api/config/refine_asr", tags=["Demo UI"])
async def set_refine_asr_config(req: RefineAsrRequest, request: Request) -> Dict[str, Any]:
    import refine_transcript
    if req.engine is None and req.language is None:
        raise HTTPException(status_code=400, detail="engine 或 language 至少要給一個")
    if req.engine is not None:
        reason = await asyncio.to_thread(_engine_unavailable, req.engine)
        if reason:
            raise HTTPException(status_code=400, detail=f"這台不能用 {req.engine}：{reason}")
    try:
        # P145 方案 b：合併後的組合會辨識成亂碼就擋 (400)；檢查在存檔的鎖裡做 (P222 D-3：鎖外檢查兩個請求交錯會漏)
        await asyncio.to_thread(refine_transcript.save_refine_asr_preference, req.engine, req.language, True)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except OSError as e:
        raise HTTPException(status_code=500, detail=f"無法儲存高精度逐字稿引擎：{e}")
    client_presence.announce("config", client_presence.who_from(request.headers),
                             key="refine_lang" if req.engine is None else "refine_asr",
                             value=req.language if req.engine is None else req.engine)
    return await asyncio.to_thread(_live_asr_config)


class FeedbackClient(BaseModel):
    url: str = Field(default="", max_length=500)
    user_agent: str = Field(default="", max_length=500)
    screen: str = Field(default="", max_length=50)
    errors: List[str] = Field(default_factory=list, max_length=50, description="瀏覽器最近的 JS 錯誤／未處理的 Promise 錯誤")
    toasts: List[str] = Field(default_factory=list, max_length=50, description="最近顯示給使用者的提示訊息")


class FeedbackRequest(BaseModel):
    description: str = Field(..., min_length=1, max_length=5000, description="使用者描述的問題 (必填)")
    name: str = Field(default="", max_length=100)
    include_transcript: bool = False
    include_audio: bool = False
    audio_minutes: int = Field(default=5, ge=1, le=10)
    client: FeedbackClient = Field(default_factory=FeedbackClient)


def _feedback_snapshot() -> Dict[str, Any]:
    """按下 Issue 回報當下的盒子狀態 (只讀：不下藍牙 HCI 指令、不跑推論)。"""
    import socket
    import build_info
    import meeting_glossary
    from asr_language import load_asr_language
    from live_translate import load_live_translate_preference
    from meeting_minutes import minutes_manager
    from voice_pipeline import load_live_asr_preference, load_mic_preference
    snap: Dict[str, Any] = {"time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "host": socket.gethostname(),
                            "version": build_info.version()}
    try:   # 版本細節 (12-04)：上一版、部署後在盒子上改過的檔案 (除錯時對 code 用)
        import release_info
        vi = release_info.version_info()
        rel = vi.get("release") or {}
        snap["release"] = {"prev": (rel.get("changes") or {}).get("prev"), "local_changes": rel.get("local_changes"),
                           "modified_on_box": vi.get("modified_on_box"), "mismatch": vi.get("mismatch")}
    except (OSError, ValueError, ImportError) as e:
        snap["release"] = {"error": str(e)}
    try:
        import refine_transcript
        snap["settings"] = {"asr_language": load_asr_language(), "live_asr": load_live_asr_preference(),
                            "refine_asr": refine_transcript.load_refine_asr_setting(),
                            "refine_language": refine_transcript.load_refine_asr_language(),
                            "live_translate": load_live_translate_preference(), "mic": load_mic_preference(),
                            "glossary_terms": len(meeting_glossary.terms())}
    except (OSError, ValueError) as e:
        snap["settings"] = {"error": str(e)}
    snap["status"] = minutes_manager.status_payload()
    res = minutes_manager.result
    snap["last_result"] = {"job": res.job, "lang": getattr(res, "lang", None)} if res else None
    snap["refine"] = {k: v for k, v in _refine_job.snapshot().items() if k != "result"}
    try:
        snap["health"] = get_system_health()
    except Exception as e:   # 健康檢查本身出錯也要能回報
        snap["health"] = {"error": f"{type(e).__name__}: {e}"}
    snap["bluetooth_cached"] = _last_bt_status_cache or None   # 只用快取，不下 HCI 指令
    try:   # 回報當下有誰開著網頁 (12-16 多人同時連線：多人同時按出的問題要知道當時有幾個人)
        from ws_manager import ws_manager
        snap["presence"] = ws_manager.presence()
    except (ImportError, RuntimeError) as e:
        snap["presence"] = {"error": str(e)}
    return snap


def _feedback_transcript() -> str:
    """本場即時稿、高精度稿、紀要 (Issue 回報可選附件)。"""
    from meeting_minutes import minutes_manager
    st, res = minutes_manager.status, minutes_manager.result
    parts = [f"# job {st.job or (res.job if res else '')}", "", "## 即時稿", st.transcript_live or (res.transcript_live if res else "") or "",
             "", "## 即時翻譯", st.translation_live or ""]
    ref = _refine_job.snapshot()
    job_now = st.job or (res.job if res else "")
    # 只附這一場的：高精度逐字稿關閉 (12-08) 或這一場還沒做完時，留著的是上一場的結果 (refine_last.json 重啟後也還在)；
    # P127 審查重現「# job m_BBB」底下附了 m_AAA 的高精度稿
    if ref.get("result") and ref.get("job") == job_now:
        parts += ["", "## 高精度稿", (ref["result"] or {}).get("transcript") or ""]
    if res and res.markdown:
        parts += ["", "## 紀要", res.markdown]
    return "\n".join(parts)


@app.post("/api/feedback", tags=["Demo UI"])
async def post_feedback(req: FeedbackRequest) -> Dict[str, Any]:
    """Issue 回報：存使用者描述＋當下狀態＋服務 log (＋可選逐字稿／錄音片段)，事後除錯用。"""
    import issue_feedback
    from meeting_minutes import minutes_manager
    snap = await asyncio.to_thread(_feedback_snapshot)
    report = {**snap, "description": req.description, "name": req.name, "client": req.client.model_dump(),
              "include_transcript": req.include_transcript, "include_audio": req.include_audio}
    log_text = await asyncio.to_thread(issue_feedback.service_log)
    transcript = await asyncio.to_thread(_feedback_transcript) if req.include_transcript else None
    audio_src = None
    if req.include_audio:
        if minutes_manager.status.state in ("recording", "processing"):
            # 錄音中母帶還沒合併完成 (11-20 實測 ffmpeg 讀到半截檔)：上一場的錄音照附，這場的不附
            report["audio_note"] = "錄音或整理中，這場的錄音檔還沒完成；附的是上一場的錄音（見 attachments.audio 的 job id）"
            job = minutes_manager.result.job if minutes_manager.result else None
        else:
            job = minutes_manager.status.job or (minutes_manager.result.job if minutes_manager.result else None)
        audio_src = os.path.join(AUDIO_CACHE_DIR, f"{job}.ogg") if job else ""
    try:
        rid = await asyncio.to_thread(issue_feedback.save, report, log_text, transcript, audio_src, req.audio_minutes)
    except OSError as e:
        raise HTTPException(status_code=500, detail=f"Issue 回報存檔失敗：{e}")
    return {"id": rid, "folder": os.path.join(issue_feedback.FEEDBACK_DIR, rid)}


@app.get("/api/version", tags=["Demo UI"])
async def api_version() -> Dict[str, Any]:
    """網頁「🏷️ 版本」(12-04 Andrew)：部署對上的 commit、和上一版之間的改動 (commit 標題)、還沒進 git 的改動
    (打包時工作目錄的改動、部署後在盒子上改過的檔)。讀 release_info.json (tools/ci/make_release_info.py 打包時產生)。"""
    import release_info
    try:
        return await asyncio.to_thread(release_info.version_info)
    except (OSError, ValueError) as e:
        raise HTTPException(status_code=500, detail=f"讀不到版本資訊：{e}")


@app.get("/api/feedback", tags=["Demo UI"])
async def list_feedback() -> Dict[str, Any]:
    import issue_feedback
    return {"reports": await asyncio.to_thread(issue_feedback.list_reports), "folder": issue_feedback.FEEDBACK_DIR}


def _zip_response(path: str, filename: str) -> FileResponse:
    from starlette.background import BackgroundTask
    return FileResponse(path, media_type="application/zip", filename=filename,
                        background=BackgroundTask(lambda: os.path.exists(path) and os.remove(path)))


@app.get("/api/feedback/export.zip", tags=["Demo UI"])
async def export_feedback() -> FileResponse:
    """全部 Issue 回報打包成一個 zip。"""
    import issue_feedback
    import socket
    path = await asyncio.to_thread(issue_feedback.make_zip)
    return _zip_response(path, f"localnote_feedback_{socket.gethostname()}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.zip")


@app.get("/api/feedback/{report_id}", tags=["Demo UI"])
async def get_feedback(report_id: str) -> Dict[str, Any]:
    import issue_feedback
    try:
        return await asyncio.to_thread(issue_feedback.load, report_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except OSError:
        raise HTTPException(status_code=404, detail="找不到這筆回報")


@app.get("/api/feedback/{report_id}/zip", tags=["Demo UI"])
async def get_feedback_zip(report_id: str) -> FileResponse:
    import issue_feedback
    if not issue_feedback.valid_id(report_id) or not os.path.isdir(os.path.join(issue_feedback.FEEDBACK_DIR, report_id)):
        raise HTTPException(status_code=404, detail="找不到這筆回報")
    path = await asyncio.to_thread(issue_feedback.make_zip, [report_id])
    return _zip_response(path, f"{report_id}.zip")


class AsrLanguageRequest(BaseModel):
    language: str = Field(..., description="auto／zh／yue／en／ja／ko／fr／es／pt／it／de／ms／ar；12-07 起不綁定引擎 (SenseVoice 不支援 fr／es／pt／it／de／ms／ar，選了會改用 asr_language.SV_LANG_ENGINE 的引擎或 Whisper)")


def _asr_language_config() -> Dict[str, Any]:
    from asr_language import ASR_LANG_CHOICES, LABELS, SV_SUPPORTED, load_asr_language, locked_engine
    return {"language": load_asr_language(), "choices": [{"value": c, "label": LABELS[c], "sensevoice": c in SV_SUPPORTED,
                                                          "engine": locked_engine(c)} for c in ASR_LANG_CHOICES]}


@app.get("/api/config/asr_language", tags=["Demo UI"])
async def get_asr_language_config() -> Dict[str, Any]:
    """語音語系 (下一場錄音生效)：即時稿、高精度稿、即時翻譯的來源語言都跟著它。"""
    return await asyncio.to_thread(_asr_language_config)


@app.post("/api/config/asr_language", tags=["Demo UI"])
async def set_asr_language_config(req: AsrLanguageRequest, request: Request) -> Dict[str, Any]:
    from asr_language import save_asr_language
    try:
        await asyncio.to_thread(save_asr_language, req.language)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except OSError as e:
        raise HTTPException(status_code=500, detail=f"無法儲存語音語系：{e}")
    client_presence.announce("config", client_presence.who_from(request.headers), key="asr_language", value=req.language)
    return await asyncio.to_thread(_asr_language_config)


class LiveTranslateRequest(BaseModel):
    target: Optional[str] = Field(default=None, description="off = 不翻；auto = 外語翻中文、中文翻英文；en／zh = 一律翻成英文／中文")
    premap: Optional[bool] = Field(default=None, description="即時翻譯開著時錄音中是否照常預先整理紀要 (false：翻譯較快、錄音後紀要較慢)")


def _npu_alternate() -> bool:
    """現在是不是輪流 NPU 模式 (即時翻譯的目標語言在這個模式另存一份，live_translate.LIVE_TR_ALT_DEFAULT)。"""
    from npu_share import npu_models
    return npu_models().get("mode") == "alternate"


def _live_translate_config() -> Dict[str, Any]:
    from live_translate import LIVE_TR_CHOICES, load_live_translate_preference, load_premap_with_translate
    alt = _npu_alternate()
    return {"target": load_live_translate_preference(alt=alt), "premap": load_premap_with_translate(), "choices": list(LIVE_TR_CHOICES),
            "alt": alt}


@app.get("/api/config/live_translate", tags=["Demo UI"])
async def get_live_translate_config() -> Dict[str, Any]:
    """錄音中的即時翻譯目標語言、翻譯時是否預先整理紀要 (下一場錄音生效；只用 Hailo，和錄音中預先整理紀要輪流用 NPU)。"""
    return await asyncio.to_thread(_live_translate_config)


@app.post("/api/config/live_translate", tags=["Demo UI"])
async def set_live_translate_config(req: LiveTranslateRequest, request: Request) -> Dict[str, Any]:
    from live_translate import save_live_translate_preference, save_premap_with_translate
    try:
        if req.target is not None:   # 輪流模式存到輪流模式那一份 (預設關)，不動共用模式的設定
            await asyncio.to_thread(save_live_translate_preference, req.target, await asyncio.to_thread(_npu_alternate))
        if req.premap is not None:
            await asyncio.to_thread(save_premap_with_translate, req.premap)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except OSError as e:
        raise HTTPException(status_code=500, detail=f"無法儲存錄音中翻譯設定：{e}")
    client_presence.announce("config", client_presence.who_from(request.headers),
                             key="live_translate" if req.target is not None else "live_translate_premap",
                             value=req.target if req.target is not None else req.premap)
    return await asyncio.to_thread(_live_translate_config)


@app.post("/api/config/mic", tags=["Demo UI"])
async def set_mic_config(req: MicPreferenceRequest, request: Request) -> Dict[str, Any]:
    from voice_pipeline import save_mic_preference
    try:
        save_mic_preference(req.prefer)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except OSError as e:
        raise HTTPException(status_code=500, detail=f"無法儲存麥克風偏好：{e}")
    client_presence.announce("config", client_presence.who_from(request.headers), key="mic", value=req.prefer)
    return await _mic_config()


# NPU 遙測 (2026-10-27 修正)：
# - 舊版讀不到 hailortcli 輸出時不更新、也沒有時間戳，網頁會一直顯示舊值 (實測 12:27–13:48 凍結在 96.8% / 59.2 °C / 3734 MB)；
#   推論中還會塞入假的 95%。改為只存真實取樣與取樣時間，超過 NPU_STALE_SEC 未更新即標示 stale，前端顯示「—」。
# - hailortcli monitor 連線裝置時若撞上 hailo-ollama / Whisper 建立 VDevice，會造成 HAILO_DEVICE_TEMPORARILY_UNAVAILABLE；
#   因此錄音、語音轉文字與紀要整理期間都暫停取樣 (paused 告知前端原因)。
NPU_STALE_SEC = 10.0
_hailo_cache: Dict[str, Any] = {"time": 0.0, "data": None, "paused": None}
_hailo_monitor_started: bool = False


def _npu_pause_reason() -> Optional[str]:
    """NPU 正被使用 (或即將被使用) 時回傳原因，期間不跑 hailortcli。"""
    try:
        import npu_share
        if npu_share.is_resetting():
            return "npu_reset"
    except Exception as _exc:
        _log.debug("main.py:1695 略過：%s", _exc)
    try:
        from voice_streaming import is_any_recording_active
        if is_any_recording_active():
            return "recording"
    except Exception as _exc:
        _log.debug("main.py:1701 略過：%s", _exc)
    try:
        from meeting_minutes import minutes_manager
        st = minutes_manager.status
        if st.state == "recording":
            return "recording"
        if st.state == "processing":
            return "summary" if st.phase == "summarize" else "stt"
    except Exception as _exc:
        _log.debug("main.py:1710 略過：%s", _exc)
    try:
        from stt_worker import stt_worker
        if stt_worker.is_busy():
            return "stt"
    except Exception as _exc:
        _log.debug("main.py:1716 略過：%s", _exc)
    return None


def _next_meeting_keeps_llm() -> bool:
    """下一場錄音用不到 NPU 上的 Whisper (輪流模式 LLM 可以整場留在 NPU)：即時翻譯不是用 Whisper，而且即時稿是
    SenseVoice＋固定語系 (自動時要用 Whisper 比對外語)＋這台裝了 SenseVoice，或 Qwen3-ASR＋這台裝了那個模型。
    與網頁「🧠 NPU 模型」標「常駐 NPU」的條件相同 (ui.html renderNpuInfo：!npuTrWhisper && live.cpu && !live.probe)。"""
    from asr_language import live_engine_for, load_asr_language
    from npu_share import npu_models
    from voice_pipeline import load_live_asr_preference
    import qwen_worker
    import refine_transcript
    if npu_models().get("live_translate_engine") == "whisper":   # demo：錄音中 Whisper 兼做即時翻譯 (switch.sh tr whisper)
        return False
    lang = load_asr_language()
    engine = live_engine_for(load_live_asr_preference(), lang)
    if engine == "sensevoice":
        return lang != "auto" and refine_transcript.check_available() is None
    if qwen_worker.is_qwen(engine):
        return qwen_worker.check_available(engine) is None
    return False


def _next_meeting_warm_llm() -> bool:
    """閒置保溫要不要讓 LLM 留在 NPU：_next_meeting_keeps_llm()，或提案 svauto-lazy-npu 開著
    (meeting_minutes.LANG_GUARD_LAZY_NPU) 時的 SenseVoice＋語系自動 (開錄不卸 LLM，第一次要比對外語才卸；中文會議多半整場不必比對)。
    只用在閒置保溫；錄音中續命照舊只看 _next_meeting_keeps_llm (Mac P239 低2：續命判斷通過後觸發的重啟拿著 stt 鎖，
    prewarm 等重啟完才送 1 token 請求 → 4B 載回 NPU、Whisper 開不了，那場外語換不了。語系自動錄音中有預先整理的請求，4B 本來就不會閒置到期)。
    網頁「常駐 NPU」照舊用 _next_meeting_keeps_llm 的條件：語系自動的場次錄音中翻譯照舊不開 (翻到一半可能要讓出 NPU)。"""
    if _next_meeting_keeps_llm():
        return True
    from meeting_minutes import LANG_GUARD_LAZY_NPU
    if not LANG_GUARD_LAZY_NPU:
        return False
    from asr_language import live_engine_for, load_asr_language
    from npu_share import npu_models
    from voice_pipeline import load_live_asr_preference
    import refine_transcript
    if npu_models().get("live_translate_engine") == "whisper":
        return False
    lang = load_asr_language()
    return (lang == "auto" and live_engine_for(load_live_asr_preference(), lang) == "sensevoice"
            and refine_transcript.check_available() is None)


def _alt_llm_keep_warm_loop() -> None:
    """輪流模式閒置保溫 (npu_share.alt_llm_warm_needed)：每 ALT_WARM_CHECK_S 秒看一次，要就送 1 token 請求 (LLM 不在就載入約 70 s)。
    錄音中只續命 (npu_share.alt_llm_refresh_while_recording：只用 SenseVoice、LLM 還在 (再問 hailo-ollama /api/ps)、快到期才送；
    不在就不送，錄音中不載入)。閒置保溫是載入時把 Whisper HEF 讀回頁快取 (npu_share.prefetch_after_warm_load)。
    失敗 (hailo-ollama 沒就緒) 後 ALT_WARM_FAIL_BACKOFF_S 內不再試；但閒置保溫開始時 NPU 閒、失敗時 NPU 正被用
    (錄音中、錄完整理中、重置中＝被錄音觸發的重啟打斷) 不退避，閒下來後下一次檢查就再試 (12-24，Mac P250)。"""
    import llm_backend
    import npu_share
    retry_at = 0.0
    while True:
        time.sleep(npu_share.ALT_WARM_CHECK_S)
        if time.monotonic() < retry_at:
            continue
        try:
            pause = _npu_pause_reason()
            if pause == "recording":   # 錄音中只續命 (LLM 還在才送)，不載入
                if not npu_share.alt_llm_refresh_while_recording(_next_meeting_keeps_llm()):   # P239 低2：語系自動不續命
                    continue
                what, wait_s = "錄音中續命", 5.0
            elif npu_share.alt_llm_warm_needed(_next_meeting_warm_llm(), pause is not None):
                what, wait_s = "閒置保溫", 30.0
            else:
                continue
            t0 = time.time()
            # 閒置保溫：開頭判斷閒置之後、真送請求之前開始錄音就不送 (4B 不在錄音中載入；12-24 Mac P250 提醒 3)
            abort = (lambda: _npu_pause_reason() is not None) if pause is None else None
            ok = llm_backend.prewarm_hailo(wait_ready_sec=wait_s, timeout=240.0, should_abort=abort)
            took = time.time() - t0
            if ok is None:   # 沒送：等 hailo-ollama 就緒／放開 NPU 的時候 NPU 開始被用 → 不退避，閒下來再試
                print(f"[NpuShare] 輪流模式{what}沒送：NPU 開始被用 ({_npu_pause_reason()})，閒下來再試 ({took:.1f} s)", flush=True)
                continue
            print(f"[NpuShare] 輪流模式{what} {llm_backend.hailo_model()}：{'OK' if ok else '失敗'} ({took:.1f} s)", flush=True)
            now_pause = _npu_pause_reason() if not ok else None
            if not ok and pause is None and now_pause is not None:
                # 12-24 (.228 v60)：閒置保溫載 4B 時剛好開始錄音、被錄音觸發的重啟 (外語片卸 LLM) 打斷，不是 hailo-ollama 壞掉 →
                # 不退避，NPU 閒下來後下一次檢查就重載。原本 ALT_WARM_FAIL_BACKOFF_S 內不再試，再下一場開錄時 LLM 不在、
                # 錄音中不能預先整理 (zh10 紀要 226 s，v54 同條件 76 s；那場前一場是不寫紀要的測試場次，錄完用 Hailo 寫紀要時紀要自己會把 4B 載回)。
                # ⑩ 讓 SenseVoice＋語系自動也保溫後最常撞；90d1718 在保溫中開錄、這場改用 Whisper (例 PI5_LIVE_SV_ON_BT=0 的藍牙) 時也會撞 (Mac P250 提醒 4)。
                # 判斷：開始時完全閒置 (pause 是 None)、失敗時 NPU 正被用 (錄音中、錄完整理中 stt／summary、重置中) — 很短的錄音在
                # 失敗前已結束 (狀態變整理中) 也算 (Mac P250 前自查)；整場連紀要都在一次 prewarm 內做完才會被當真失敗。
                print(f"[NpuShare] 輪流模式閒置保溫被打斷 ({now_pause})：閒下來再試 (不退避)", flush=True)
            elif not ok:
                retry_at = time.monotonic() + npu_share.ALT_WARM_FAIL_BACKOFF_S
            elif pause != "recording":   # 閒置保溫是載入 4B 的話，把被擠掉的 Whisper HEF 讀回頁快取 (開始錄音就停)
                from voice_streaming import is_any_recording_active
                npu_share.prefetch_after_warm_load(took, is_any_recording_active)
        except Exception as e:
            print(f"[NpuShare] 輪流模式閒置保溫失敗: {type(e).__name__}: {e}", flush=True)
            retry_at = time.monotonic() + npu_share.ALT_WARM_FAIL_BACKOFF_S


def _hailo_telemetry_loop():
    """背景執行緒：只在 NPU 閒置時以 hailortcli monitor 取樣，不阻塞 HTTP。

    2026-10-28 實測 (raspi678)：hailortcli monitor 被 SIGTERM 砍掉 (timeout 的預設訊號) 時不會清理，
    Hailo-10H 裝置端每次漏約 3.7 MB；app 閒置時每 4.5 s 一次 → 每小時約 2.3 GB，是 NPU RAM 一直增加的主因。
    改送 SIGINT 讓它正常結束 (20 次實測不漏)；-k 2 只在它 2 秒內沒結束時才補 SIGKILL。
    """
    cmd = ["script", "-q", "-c", "timeout -s INT -k 2 1.5 hailortcli monitor", "/dev/null"]
    while True:
        reason = _npu_pause_reason()
        _hailo_cache["paused"] = reason
        if reason:
            time.sleep(1.0)
            continue
        try:
            res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, timeout=5.0)
            data_line = next((l.strip() for l in res.stdout.splitlines() if "pci/" in l), "")
            parts = re.split(r"\s{2,}", data_line) if data_line else []
            if len(parts) >= 8:
                _hailo_cache["data"] = {
                    "detected": True,
                    "device": "Hailo-10H",
                    "tops": 40,
                    "device_id": parts[0],
                    "arch": parts[1],
                    "nnc_util_pct": float(parts[2]),
                    "cpu_util_pct": float(parts[3]),
                    "ram_util_pct": float(parts[4]),
                    "ram_usage_mb": parts[5],
                    "temp_c": float(parts[6]),
                    "voltage_mv": int(parts[7]),
                }
                _hailo_cache["time"] = time.time()
                _maybe_reset_npu_group(parts[5])
        except Exception as _exc:
            _log.debug("main.py:1755 略過：%s", _exc)
        time.sleep(3.0)


def _maybe_reset_npu_group(ram_usage: str) -> None:
    """共用模式 (npu_share.py)：閒置時 NPU RAM 異常偏高 (LLM 卸載/重啟或 STT 子行程被 kill 的殘留) → 背景群組重置。"""
    try:
        import npu_share
        from llm_backend import hailo_idle_seconds, prewarm_hailo
        npu_share.maybe_reset(npu_share.parse_ram_used_mb(ram_usage), npu_busy=_npu_pause_reason() is not None,
                              llm_idle_sec=hailo_idle_seconds(), prewarm=prewarm_hailo)
    except Exception as e:
        print(f"[NPU] group reset check failed: {e}")


def get_hailo10_stats() -> Dict[str, Any]:
    """回傳最後一次真實取樣 + 取樣年齡 (age_s)、是否過期 (stale) 與暫停原因 (paused)。"""
    global _hailo_monitor_started
    if not _hailo_monitor_started:
        _hailo_monitor_started = True
        th = threading.Thread(target=_hailo_telemetry_loop, daemon=True, name="hailo-monitor-daemon")
        th.start()
    t = _hailo_cache.get("time") or 0.0
    age = round(time.time() - t, 1) if t else None
    out = dict(_hailo_cache.get("data") or {"detected": True, "device": "Hailo-10H", "tops": 40})
    out.update({"age_s": age, "stale": age is None or age > NPU_STALE_SEC, "paused": _hailo_cache.get("paused")})
    try:
        import npu_share
        out["shared_group"] = npu_share.shared_group()
        out["last_group_reset"] = npu_share.reset_status()
    except Exception as _exc:
        _log.debug("main.py:1786 略過：%s", _exc)
    return out


@app.get("/api/system/hailo", tags=["System"])
def get_hailo_system_status() -> Dict[str, Any]:
    """Live Hailo-10H NPU metrics (temperature, NNC load, RAM utilization)."""
    return get_hailo10_stats()


def get_system_telemetry_payload() -> Dict[str, Any]:
    """Compile comprehensive system and Hailo-10H telemetry for HTTP and WebSocket."""
    from meeting_minutes import minutes_manager
    qr_path = os.path.join(STATIC_DIR, "wifi.png")

    # 探測 Hailo-10H 或 Hailo-8 NPU 狀態
    npu_info = {"detected": False, "device": "CPU ARM Cortex-A76", "tops": 0}
    hailo10 = get_hailo10_stats()
    if hailo10.get("detected"):
        npu_info = {
            "detected": True,
            "device": "Hailo-10H",
            "tops": 40,
            "detail": "Hailo-10H (40 TOPS)",
            "temp_c": hailo10.get("temp_c"),
            "nnc_util_pct": hailo10.get("nnc_util_pct"),
            "ram_usage_mb": hailo10.get("ram_usage_mb"),
            "ram_util_pct": hailo10.get("ram_util_pct"),
            "voltage_mv": hailo10.get("voltage_mv"),
            "age_s": hailo10.get("age_s"),
            "stale": hailo10.get("stale"),
            "paused": hailo10.get("paused"),
        }
    else:
        try:
            hailo_adapter_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "AI_HAT_plus"))
            if os.path.exists(hailo_adapter_path) and hailo_adapter_path not in sys.path:
                sys.path.append(hailo_adapter_path)
            from hailo_engine.device_manager import is_hailo_available, HailoDeviceManager
            if is_hailo_available():
                HailoDeviceManager().get_info()   # 確認裝置可開啟（回傳值不用）
                npu_info = {
                    "detected": True,
                    "device": "AI NPU",
                    "tops": 26,
                    "detail": "AI NPU"
                }
        except Exception as _exc:
            _log.debug("main.py:1834 略過：%s", _exc)

    return {
        "offline": minutes_manager.offline_detector.is_offline,
        "cpu": minutes_manager.get_cpu_load(),
        "temp": minutes_manager.get_temperature(),
        "mode": minutes_manager.get_network_mode(),
        "hostname": SYSTEM_HOSTNAME,
        "ssid": DEFAULT_HOTSPOT_SSID,
        "host": f"{SYSTEM_HOSTNAME}.local",
        "wifi_qr": "/static/wifi.png" if os.path.exists(qr_path) else None,
        "npu": npu_info,
        "hailo": hailo10,
        "bypass_summary": getattr(minutes_manager, "bypass_summary", False)
    }


@app.get("/api/system", tags=["Demo UI"])
def get_demo_system() -> Dict[str, Any]:
    """Retrieve simplified system status for LocalNote client dashboard."""
    return get_system_telemetry_payload()


@app.get("/api/bt", tags=["Demo UI"])
def get_demo_bt() -> Dict[str, Any]:
    """Simplified Bluetooth status without polling overhead."""
    st = get_bt_status()
    return {
        "connected": bool(st.get("connected", False)),
        "name": st.get("connected_name") or ""
    }


@app.post("/api/record", tags=["Demo UI"])
async def post_demo_record(req: DemoRecordRequest, request: Request) -> Dict[str, Any]:
    """Start fixed-duration recording and pipeline job. 已經在錄音／整理時回 409 (detail 寫是誰在什麼時候開始的)。"""
    from meeting_minutes import minutes_manager, JobBusyError
    from voice_streaming import is_any_recording_active
    who = client_presence.who_from(request.headers)
    if minutes_manager.status.state not in ("recording", "processing") and is_any_recording_active():
        raise HTTPException(status_code=409, detail=MIC_BUSY_DETAIL)   # 舊的語音串流正在錄
    try:
        job_id = await minutes_manager.start_record(req.seconds, bypass_summary=req.bypass_summary, owner=who.as_dict())
    except JobBusyError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))
    client_presence.announce("record_start", who, job=job_id, seconds=req.seconds)
    return {"job": job_id}


@app.post("/api/record/cancel", tags=["Demo UI"])
@app.post("/api/job/cancel", tags=["Demo UI"])
async def post_demo_cancel(request: Request) -> Dict[str, Any]:
    """Instantly cancel active recording or inference job and release hardware resources.
    誰都可以取消 (網頁在取消別人開始的錄音前會先確認)；取消後其他人的網頁顯示是誰取消的。"""
    from meeting_minutes import minutes_manager
    who = client_presence.who_from(request.headers)
    was = minutes_manager.status.state
    res = await minutes_manager.cancel_current_job(by=who.name if who.cid else None)
    if was in ("recording", "processing"):
        client_presence.announce("cancel", who, was=was)
    return res


@app.post("/api/record/finish", tags=["Demo UI"])
async def post_demo_finish_record(request: Request) -> Dict[str, Any]:
    """Instantly finish recording early, preserve all captured audio and proceed to minutes synthesis."""
    from meeting_minutes import minutes_manager
    who = client_presence.who_from(request.headers)
    res = await minutes_manager.finish_recording_early(by=who.name if who.cid else None)
    if res.get("status") == "finishing_early":
        client_presence.announce("finish", who)
    return res


class RegionTranscribeRequest(BaseModel):
    job_id: Optional[str] = Field(default=None, description="目標工作 ID")
    start_sec: float = Field(default=0.0, ge=0.0, description="開始秒數")
    end_sec: float = Field(..., gt=0.0, description="結束秒數")


# 12-16 多人同時連線：局部轉錄可能退到 CPU faster-whisper (NPU 被 LLM 占著時)，錄音中跑會搶錄音的 CPU (重點一)；
# 兩個人同時按 (或同一人連按) 也不要同時跑兩個辨識。
REGION_RECORDING_DETAIL = "錄音中不能局部轉錄（會跟錄音搶 CPU）；錄完再試。"
REGION_BUSY_DETAIL = "另一個局部轉錄正在進行（可能是別人按的），請稍候再試。"
_region_lock = asyncio.Lock()


@app.post("/api/transcribe/region", tags=["Demo UI"])
async def post_transcribe_region(req: RegionTranscribeRequest) -> Dict[str, Any]:
    """Transcribe selected audio region via faster-whisper without full-length re-processing.
    錄音中、或已有局部轉錄在跑時回 409。"""
    from meeting_minutes import minutes_manager
    _refuse_while_recording(REGION_RECORDING_DETAIL)
    if _region_lock.locked():
        raise HTTPException(status_code=409, detail=REGION_BUSY_DETAIL)
    async with _region_lock:
        try:
            return await minutes_manager.transcribe_region(
                job_id=req.job_id,
                start_sec=req.start_sec,
                end_sec=req.end_sec
            )
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))


_AUDIO_FILE_RE = re.compile(r"^[A-Za-z0-9_.-]+\.ogg$")
AUDIO_CLIP_MAX_SEC = 4 * 3600.0


def audio_clip_filename(name: str, start_sec: float, end_sec: float) -> str:
    """另存選區的檔名：<母帶檔名去 .ogg>_<開始>-<結束>.ogg (時間 mmss，超過 1 小時 hmmss)。"""
    def t(sec: float) -> str:
        s = int(sec)
        h, m, s = s // 3600, (s % 3600) // 60, s % 60
        return f"{h}{m:02d}{s:02d}" if h else f"{m:02d}{s:02d}"
    return f"{name[:-4]}_{t(start_sec)}-{t(end_sec)}.ogg"


@app.get("/api/audio/clip", tags=["Demo UI"])
async def get_audio_clip(file: str, start: float, end: float) -> Response:
    """錄音母帶的一段另存 (12-16 Andrew：波形與剪輯要能另存音檔)。ffmpeg 在記憶體裡切 (輸出到 stdout，不寫檔，重點三)，
    重新編成 Opus／OGG 讓切點準確。錄音中不做 (重點一：錄音中不在 Pi 跑重工作)。"""
    from meeting_minutes import AUDIO_CACHE_DIR
    from voice_streaming import is_any_recording_active
    if not _AUDIO_FILE_RE.match(file or ""):
        raise HTTPException(status_code=400, detail="檔名不合法")
    path = os.path.join(AUDIO_CACHE_DIR, file)
    if not os.path.isfile(path):
        raise HTTPException(status_code=404, detail="找不到這個錄音檔")
    if not (0 <= start < end) or end - start > AUDIO_CLIP_MAX_SEC:
        raise HTTPException(status_code=400, detail="區間不合法")
    if is_any_recording_active():
        raise HTTPException(status_code=409, detail="錄音中，錄完再另存")
    cmd = ["ffmpeg", "-nostdin", "-loglevel", "error", "-ss", f"{start:.3f}", "-to", f"{end:.3f}", "-i", path,
           "-c:a", "libopus", "-b:a", "48k", "-f", "ogg", "pipe:1"]
    try:
        proc = await asyncio.create_subprocess_exec(*cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        out, err = await asyncio.wait_for(proc.communicate(), timeout=120)
    except asyncio.TimeoutError:
        proc.kill()
        raise HTTPException(status_code=504, detail="切音檔逾時")
    except OSError as e:
        raise HTTPException(status_code=500, detail=f"ffmpeg 不能執行：{e}")
    if proc.returncode != 0 or not out:
        raise HTTPException(status_code=500, detail=f"切音檔失敗：{(err or b'').decode(errors='replace')[:200]}")
    fname = audio_clip_filename(file, start, end)
    return Response(content=out, media_type="audio/ogg",
                    headers={"Content-Disposition": f'attachment; filename="{fname}"'})


@app.get("/api/audio/latest", tags=["Demo UI"])
def get_latest_audio() -> Dict[str, Any]:
    """Retrieve the URL of the most recent meeting audio file for Wavesurfer.js."""
    from meeting_minutes import minutes_manager, AUDIO_CACHE_DIR
    target_ogg = None
    if minutes_manager.status and minutes_manager.status.job:
        cand = os.path.join(AUDIO_CACHE_DIR, f"{minutes_manager.status.job}.ogg")
        if os.path.exists(cand) and os.path.getsize(cand) > 0:
            target_ogg = f"{minutes_manager.status.job}.ogg"

    if not target_ogg and minutes_manager.result and minutes_manager.result.job:
        cand = os.path.join(AUDIO_CACHE_DIR, f"{minutes_manager.result.job}.ogg")
        if os.path.exists(cand) and os.path.getsize(cand) > 0:
            target_ogg = f"{minutes_manager.result.job}.ogg"

    if not target_ogg:
        try:
            ogg_files = [
                f for f in os.listdir(AUDIO_CACHE_DIR)
                if f.endswith(".ogg") and not f.startswith("tts_") and not f.endswith(".smooth.ogg")
            ]
            if ogg_files:
                ogg_files.sort(key=lambda x: os.path.getmtime(os.path.join(AUDIO_CACHE_DIR, x)), reverse=True)
                target_ogg = ogg_files[0]
        except Exception as _exc:
            _log.debug("main.py:1938 略過：%s", _exc)

    if target_ogg:
        global _peaks_cache
        if "_peaks_cache" not in globals():
            _peaks_cache = {}

        peaks = _peaks_cache.get(target_ogg)
        if peaks is None:
            try:
                from two_layer_audio import extract_waveform_peaks
                full_path = os.path.join(AUDIO_CACHE_DIR, target_ogg)
                peaks = extract_waveform_peaks(full_path, num_peaks=200)
                _peaks_cache[target_ogg] = peaks
            except Exception:
                peaks = []

        smooth = target_ogg[:-4] + ".smooth.ogg"
        return {
            "status": "success",
            "audio_url": f"/audio/{target_ogg}",
            "smooth_url": f"/audio/{smooth}" if os.path.exists(os.path.join(AUDIO_CACHE_DIR, smooth)) else None,
            "filename": target_ogg,
            "duration": minutes_manager.result.duration if minutes_manager.result else 0,
            "peaks": peaks
        }
    return {"status": "none", "audio_url": None, "message": "尚未有錄音檔"}


@app.get("/api/presence", tags=["Demo UI"])
def get_presence() -> Dict[str, Any]:
    """目前開著網頁的人 (WebSocket 連線；同一個瀏覽器多個分頁算一位)。"""
    from ws_manager import ws_manager
    return ws_manager.presence()


@app.get("/api/status", tags=["Demo UI"])
def get_demo_status() -> Dict[str, Any]:
    """Poll pipeline progress, ETA, and current stage (含 owner：這一場是誰開始的)."""
    from meeting_minutes import minutes_manager
    return minutes_manager.status_payload()


@app.get("/api/result", tags=["Demo UI"])
def get_demo_result() -> Dict[str, Any]:
    """Fetch meeting minutes result with structured summary, todos, decisions and markdown."""
    from meeting_minutes import minutes_manager
    if not minutes_manager.result:
        return {
            "job": "",
            "title": "會議紀要",
            "started_at": datetime.now().isoformat(),
            "duration": 0,
            "summary": [],
            "todos": [],
            "decisions": [],
            "transcript": "",
            "markdown": ""
        }
    return minutes_manager.result.model_dump()


@app.post("/api/regenerate", tags=["Demo UI"])
@app.post("/api/minutes/regenerate", tags=["Demo UI"], include_in_schema=False)
async def post_demo_regenerate(request: Request) -> Dict[str, Any]:
    """Regenerate meeting summary from transcript without recording again."""
    from meeting_minutes import minutes_manager, JobBusyError
    who = client_presence.who_from(request.headers)
    try:
        job_id = await minutes_manager.regenerate(owner=who.as_dict())
    except JobBusyError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))
    client_presence.announce("regenerate", who, job=job_id)
    return {"job": job_id}


TRANSLATE_NPU_DETAIL = "正在錄音，NPU 給語音辨識用；這時翻譯會讓錄音的字出不來。等這場錄完再翻。"


@app.post("/api/translate", tags=["Demo UI"])
async def post_demo_translate(req: DemoTranslateRequest) -> Dict[str, Any]:
    """Translate the minutes into Mandarin (to='zh') or English (to='en'); text already in that language comes back as is.
    紀要跟著逐字稿的語言 (2026-11-03)，所以來源可能是中文也可能是英文。
    輪流模式、錄音要用 Whisper 時回 409 (12-24)：送 LLM 請求會把 LLM 載回 NPU，那場 Whisper 就開不了 (同錄音中翻譯的尾端)。"""
    # 逐行翻 (transcript_translate.translate_minutes，2026-11-19 多國語言測資自測後改)：
    # 原本整段送模型，數字常翻錯 (「200萬」→「200,000」、「$800,000」→「八百萬美元」)、德文那份完全沒翻、
    # 整份判成英文的會議裡夾的德文／西文行被直接當成英文；現在已是目標語言的行照抄、其他行翻譯並檢查數值。
    from llm_backend import LLMError
    from npu_share import recording_needs_whisper
    from voice_streaming import is_any_recording_active
    from transcript_translate import translate_minutes
    target = "en" if req.to.lower() == "en" else "zh"
    if not (req.text or "").strip():
        return {"text": ""}
    # 錄音中、高精度逐字稿在跑時只用 Hailo (CPU 推論會跟錄音／高精度稿搶 CPU)；其他時候 Hailo 與 CPU 兩路同時翻。
    use_cpu = not is_any_recording_active() and not _refine_job.running

    async def run(cpu: bool) -> Dict[str, Any]:
        # 翻到一半開始錄音：CPU 那路要停 (錄音中禁止 CPU 推論)；那場要用 Whisper 時 Hailo 那路也要停
        stop = lambda: recording_needs_whisper() or (cpu and is_any_recording_active())
        # 兩個人同時按同一份翻譯：第二個等第一個的結果，不再占一次 LLM (12-16 多人同時連線)
        return await client_presence.single_flight(("translate_minutes", target, cpu, req.text),
                                                   lambda: translate_minutes(req.text, target, should_stop=stop, use_cpu=cpu))
    if recording_needs_whisper():
        raise HTTPException(status_code=409, detail=TRANSLATE_NPU_DETAIL)
    try:
        res = await run(use_cpu)
        if res.get("stopped") and use_cpu and not recording_needs_whisper():
            res = await run(False)      # 錄音不用 Whisper、LLM 還在 NPU 上：改只用 Hailo 重翻
    except LLMError as e:
        raise HTTPException(status_code=503, detail=f"翻譯失敗：{e}")
    if res.get("stopped"):
        raise HTTPException(status_code=409, detail=TRANSLATE_NPU_DETAIL)
    return res


class DemoPolishRequest(BaseModel):
    text: str = Field(..., max_length=200000, description="完整逐字稿")
    mode: str = Field(default="fix", description="'fix' 修同音字與漏字 / 'rewrite' 整段重新潤稿")
    source: str = Field(default="live", description="'live' 完整逐字稿（即時 ASR）/ 'refine' 高精度逐字稿（SenseVoice）")
    engine: Optional[str] = Field(default=None, description="修同音字引擎 'llm'（較準、較慢）/ 'csc'（MacBERT4CSC，很快）；省略 = 服務預設")
    glossary: Optional[str] = Field(default=None, max_length=5000,
                                    description="會議詞彙：人名、公司、產品、術語，用逗號、頓號或換行分隔；同音的錯字改成這些詞")


def _fix_engines() -> Dict[str, Any]:
    """網頁「修同音字」區的引擎選項：服務預設與 MacBERT4CSC 能不能用（不載入模型）。"""
    from transcript_polish import FIX_ENGINE
    from csc_corrector import unavailable_reason
    return {"default": FIX_ENGINE, "csc_unavailable": unavailable_reason()}


# 潤稿、高精度逐字稿都是背景工作（single_job.SingleJob）：一小時的會議潤稿約 22 段，Hailo 每段 60–95 秒，
# 同步回應一定超過前端逾時。潤稿狀態只放記憶體（服務重啟就消失，前端會看到 state=idle）；
# 高精度逐字稿的結果另存在 RAM 磁碟（不寫實體磁碟），部署／重啟服務後還在，潤稿也還能選它當來源（重開機才清掉，與錄音檔一樣）。
# 放在錄音快取旁邊的資料夾，不放進 AUDIO_CACHE_DIR：那裡的檔案數會算進錄音環形緩衝的保留筆數。
from single_job import SingleJob, job_started_or_done, meeting_busy_reason  # noqa: E402

_STATE_DIR = os.path.join(os.path.dirname(os.path.abspath(AUDIO_CACHE_DIR)), "localnote_state")
_polish_job = SingleJob("polish")


def _job_busy_detail(job: SingleJob, base: str) -> str:
    """背景工作已在跑時的 409 說明；記得是誰按的就寫出來 (12-16 多人同時連線：start(..., by=名稱))。"""
    by = job.snapshot().get("by")
    return f"{base}（{by} 按的）" if by else base
_refine_job = SingleJob("refine", persist_path=os.path.join(_STATE_DIR, "refine_last.json"))
_JOB_ID_RE = re.compile(r"[A-Za-z0-9_\-]{1,64}")

# 會議詞彙（2026-11-13）：網頁「錄一段會議」卡片填，存在盒子上（meeting_glossary，DATA_DIR，重開機留著）；
# 紀要、會後自動快修、潤稿都讀這一份。
import meeting_glossary  # noqa: E402
_log = logging.getLogger(__name__)


class GlossaryRequest(BaseModel):
    text: str = Field(default="", max_length=meeting_glossary.MAX_CHARS,
                      description="會議詞彙：人名、公司、產品、術語，用逗號、頓號或換行分隔")


@app.get("/api/glossary", tags=["Demo UI"])
async def get_glossary() -> Dict[str, Any]:
    """會議詞彙（盒子上這一份）：text 原文、terms 實際會用的詞（只收 2–12 個中文字的詞）、saved 盒子上存過沒有。"""
    from transcript_polish import parse_glossary
    saved = await asyncio.to_thread(meeting_glossary.is_saved)
    text = await asyncio.to_thread(meeting_glossary.read_text)
    return {"text": text, "terms": parse_glossary(text), "saved": saved}


@app.post("/api/glossary", tags=["Demo UI"])
async def post_glossary(req: GlossaryRequest, request: Request) -> Dict[str, Any]:
    """存會議詞彙；會後自動快修與之後的潤稿都用這一份。"""
    from transcript_polish import parse_glossary
    try:
        await asyncio.to_thread(meeting_glossary.write_text, req.text)
    except OSError as e:
        raise HTTPException(status_code=500, detail=f"會議詞彙存不進去：{e}")
    client_presence.announce("config", client_presence.who_from(request.headers), key="glossary", value=None)
    return {"text": req.text, "terms": parse_glossary(req.text)}


@app.post("/api/polish", tags=["Demo UI"])
async def post_demo_polish(req: DemoPolishRequest, request: Request) -> Dict[str, Any]:
    """啟動 LLM 潤稿背景工作 (待辦 #11)，立即回傳狀態；進度與結果用 GET /api/polish 查詢。

    錄音中或會議紀要生成中回 409；同時只跑一個；錄音一開始就在段落之間停下 (state=stopped，其餘段落保留原文)。
    """
    from voice_streaming import is_any_recording_active
    from meeting_minutes import minutes_manager
    from transcript_polish import FIX_ENGINE, FIX_ENGINES, MODES, parse_glossary, polish_transcript, split_chunks
    busy = meeting_busy_reason(is_any_recording_active(), minutes_manager.status.state)
    if busy:
        raise HTTPException(status_code=409, detail=busy)
    if req.mode not in MODES:
        raise HTTPException(status_code=400, detail="mode 必須是 fix 或 rewrite")
    if req.source not in ("live", "refine"):
        raise HTTPException(status_code=400, detail="source 必須是 live 或 refine")
    if req.engine is not None and req.engine not in FIX_ENGINES:
        raise HTTPException(status_code=400, detail="engine 必須是 llm 或 csc")
    if req.mode == "fix" and (req.engine or FIX_ENGINE) == "csc":
        reason = _fix_engines()["csc_unavailable"]
        if reason:
            raise HTTPException(status_code=400, detail="MacBERT 引擎這台不能用：" + reason)
    if not (req.text or "").strip():
        raise HTTPException(status_code=400, detail="沒有可潤稿的逐字稿")
    if _polish_job.running:
        raise HTTPException(status_code=409, detail=_job_busy_detail(_polish_job, "已有潤稿在進行中，請稍候"))
    glossary = parse_glossary(req.glossary)

    async def runner(job: SingleJob) -> Dict[str, Any]:
        return await polish_transcript(
            req.text, req.mode,
            on_progress=lambda done, total: job.update(done=done, total=total),
            should_stop=is_any_recording_active,
            source=req.source,
            engine=req.engine,
            glossary=glossary,
        )

    return _polish_job.start(runner, mode=req.mode, done=0, total=len(split_chunks(req.text)),
                             by=client_presence.who_from(request.headers).name)


@app.get("/api/polish", tags=["Demo UI"])
async def get_demo_polish() -> Dict[str, Any]:
    """潤稿工作狀態：state = idle / running / done / stopped / error；done 與 stopped 帶 result。
    fix_engines：修同音字引擎選項（服務預設、MacBERT4CSC 不能用的原因；能用為 null）。"""
    return {**_polish_job.snapshot(), "fix_engines": _fix_engines()}


# 完整逐字稿翻譯（2026-11-19，同事回報網頁「Translate to Mandarin／English」只翻紀要）：背景工作，見 transcript_translate。
_translate_job = SingleJob("translate")


class TranscriptTranslateRequest(BaseModel):
    text: str = Field(..., max_length=400000, description="完整逐字稿（高精度稿每行「說話人N：…」或即時逐字稿）")
    to: str = Field(..., description="'zh' 翻成中文 / 'en' 翻成英文")


@app.post("/api/translate_transcript", tags=["Demo UI"])
async def post_translate_transcript(req: TranscriptTranslateRequest, request: Request) -> Dict[str, Any]:
    """啟動完整逐字稿翻譯背景工作，立即回傳狀態；進度（done／total 段）與已翻好的前段（partial）用 GET 查詢。
    錄音中或會議紀要生成中回 409；同時只跑一個；錄音一開始就在段落之間停下（state=stopped，已翻的保留）。"""
    from voice_streaming import is_any_recording_active
    from meeting_minutes import minutes_manager
    from transcript_translate import group_chunks, in_target_language, parse_lines, translate_transcript
    target = (req.to or "").lower()
    if target not in ("zh", "en"):
        raise HTTPException(status_code=400, detail="to 必須是 zh 或 en")
    busy = meeting_busy_reason(is_any_recording_active(), minutes_manager.status.state)
    if busy:
        raise HTTPException(status_code=409, detail=busy)
    if not (req.text or "").strip():
        raise HTTPException(status_code=400, detail="沒有可翻譯的逐字稿")
    if _translate_job.running:
        raise HTTPException(status_code=409, detail=_job_busy_detail(_translate_job, "已有逐字稿翻譯在進行中，請稍候"))
    units = [(i, u) for i, u in enumerate(u for _s, us in parse_lines(req.text) for u in us)
             if not in_target_language(u, target)]

    # 高精度逐字稿正在跑 (CPU SenseVoice＋CAM++，4 執行緒) 時只用 Hailo：翻譯的 CPU 那一路 Ollama 也吃滿 4 核 (11-19 實測約 360%)，
    # 兩個一起跑兩邊都變慢。紀要生成中不能開始翻譯 (上面 409)，高精度稿在紀要之後才開跑，所以開始時看一次就夠。
    use_cpu = not _refine_job.running

    async def runner(job: SingleJob) -> Dict[str, Any]:
        return await translate_transcript(
            req.text, target,
            on_progress=lambda done, total, partial: job.update(done=done, total=total, partial=partial),
            should_stop=is_any_recording_active,
            use_cpu=use_cpu,
        )

    return _translate_job.start(runner, to=target, done=0, total=len(group_chunks(units)), partial="", use_cpu=use_cpu,
                                by=client_presence.who_from(request.headers).name)


@app.get("/api/translate_transcript", tags=["Demo UI"])
async def get_translate_transcript() -> Dict[str, Any]:
    """逐字稿翻譯狀態：state = idle / running / done / stopped / error；running 帶 partial（從頭連續翻好的部分），
    done 與 stopped 帶 result（text、chunks、translated_chunks、units、kept_units、fallback_units）。"""
    return _translate_job.snapshot()


class RefineRequest(BaseModel):
    job: Optional[str] = Field(default=None, description="會議 job id；省略 = 目前這場會議")


# 會議紀要完成後自動跑高精度逐字稿 (SenseVoice＋分說話人)：潤稿也預設用它當來源 (11-11 量測：CER 比即時稿低 4–8 個百分點)。
# 紀要只用 Hailo 時 (CPU 閒著) 逐字稿一收尾就開始 (_auto_refine_early)，否則 state=done 之後才跑；錄音一開始就停。PI5_AUTO_REFINE=0 關閉。
AUTO_REFINE = os.environ.get("PI5_AUTO_REFINE", "1").strip() != "0"
# 紀要整理中提早跑的高精度稿用 3 條 sherpa 執行緒（2026-11-15 .228，80eb696，refine240_thr.sh／thr_ab.sh）：
# 4 小時沿用即時切片 4 → 3 執行緒 483.5 → 483.9 s、最高 70.5 → 68.3 °C；藍牙 30 分 99.6–99.7 → 99.6–100.1 s；
# 整段重新辨識 10 分 65.0 → 66.6 s；輸出完全相同。服務內 4 小時那場同時有紀要（Hailo）＋快修，最高 75.5 °C（門檻 75）。
# 之後的快修（MacBERT，uvicorn 內）也用 3（11-16，.cc_scratch/pe/csc_bench.py，4 小時高精度稿 59,535 字）：
# 4 執行緒 119.0／119.6 s、最高 73.8／74.9 °C；3 執行緒 131.9／132.1 s、最高 71.0／70.5 °C；輸出完全相同。
# 服務內 75.5 °C 那一秒正是快修（uvicorn CPU 386%）；多的十幾秒仍在紀要做完之前（4 小時紀要約 1,620 s）。
EARLY_REFINE_THREADS = 3


def _start_refine(job_id: str, during_summary: bool = False) -> Dict[str, Any]:
    """啟動高精度逐字稿背景工作；不能啟動就丟 HTTPException (409 忙碌／503 不可用／400、404 沒有錄音)。
    during_summary：紀要整理中 (只用 Hailo、CPU 閒著) 提早開始，只擋錄音中。"""
    from voice_streaming import is_any_recording_active
    from meeting_minutes import minutes_manager
    import refine_transcript
    busy = meeting_busy_reason(is_any_recording_active(), None if during_summary else minutes_manager.status.state)
    if busy:
        raise HTTPException(status_code=409, detail=busy)
    if _refine_job.running:
        raise HTTPException(status_code=409, detail=_job_busy_detail(_refine_job, "高精度逐字稿正在處理中，請稍候"))
    if not refine_transcript.load_refine_enabled():
        raise HTTPException(status_code=409, detail=REFINE_OFF_DETAIL)
    reason = refine_transcript.check_available()
    if reason:
        raise HTTPException(status_code=503, detail=f"高精度逐字稿無法使用：{reason}")
    if not _JOB_ID_RE.fullmatch(job_id or ""):
        raise HTTPException(status_code=400, detail="沒有可處理的會議")
    path = os.path.join(AUDIO_CACHE_DIR, f"{job_id}.ogg")
    if not os.path.isfile(path):
        raise HTTPException(status_code=404, detail="找不到這場會議的錄音檔（服務重啟後記憶體磁碟會清空）")

    weights = refine_transcript.progress_weights(path)

    def on_progress(phase: str, frac: float) -> None:
        start, span = weights.get(phase, (0.0, 0.0))
        _refine_job.update(phase=phase, progress=round((start + frac * span) * 100))

    async def runner(job: SingleJob) -> Dict[str, Any]:
        from transcript_polish import quick_fix
        # 子行程執行：sherpa-onnx 分說話人整段持有 GIL，放在本行程的執行緒會卡住整個 API (11-10 實測)。
        # 高精度稿引擎 (12-07) 在這裡讀好帶給子行程：子行程的 sys.path 沒有 config (在 telegram_agent/)，自己讀不到 DATA_DIR
        env = {refine_transcript.REFINE_ASR_ENV: await asyncio.to_thread(refine_transcript.load_refine_asr_preference),
               refine_transcript.REFINE_LANG_ENV: await asyncio.to_thread(refine_transcript.load_refine_asr_language)}
        if during_summary:
            env["PI5_SHERPA_THREADS"] = str(EARLY_REFINE_THREADS)
        result = await refine_transcript.run_in_subprocess(path, is_any_recording_active, on_progress, env_overrides=env)
        if result.get("stopped") or not (result.get("transcript") or "").strip():
            return result
        # 會後自動快修：會議詞彙＋MacBERT（transcript_polish.quick_fix）；transcript 換成修正稿，原稿留在 transcript_raw。
        on_progress("fix", 0.0)
        terms = await asyncio.to_thread(meeting_glossary.terms)
        fix = await quick_fix(result["transcript"], terms, is_any_recording_active,
                              lambda done, total: on_progress("fix", done / max(total, 1)),
                              csc_threads=EARLY_REFINE_THREADS if during_summary else None)
        if fix["status"] == "done":
            result["transcript_raw"] = result["transcript"]
            result["transcript"] = fix.pop("text")
        else:
            print(f"[AutoRefine] 快修{fix['status']}：{fix.get('reason', '')}")
        result["quick_fix"] = fix
        return result

    return _refine_job.start(runner, job=job_id, phase="load", progress=0)


REFINE_OFF_DETAIL = "高精度逐字稿已關閉（設定選了「關閉」，只用即時逐字稿）；要用請先在設定選一個辨識引擎"


def _refine_off() -> bool:
    """設定把高精度逐字稿關了 (12-08 Andrew)：會議整理完不自動做。"""
    import refine_transcript
    return not refine_transcript.load_refine_enabled()


def _auto_refine_early(job_id: str) -> None:
    """minutes_manager.on_transcript_ready：紀要只用 Hailo 時，逐字稿一收尾就開始高精度逐字稿 (CPU 閒著，不必等紀要做完)。
    不能啟動只記 log，紀要做完時 _auto_refine 會再試。"""
    if not AUTO_REFINE or _refine_off():
        return
    try:
        _start_refine(job_id, during_summary=True)
        print(f"[AutoRefine] 紀要整理中提早開始高精度逐字稿：{job_id}")
    except HTTPException as e:
        print(f"[AutoRefine] 紀要整理中沒有提早開始 {job_id}：{e.detail}")


def _auto_refine(job_id: str) -> None:
    """minutes_manager.on_meeting_done：會議整理完自動啟動高精度逐字稿；不能啟動 (已在跑、沒裝模型…) 只記 log。
    這場已經提早跑了 (還在跑或已完成) 就不再跑。"""
    if not AUTO_REFINE:
        return
    if _refine_off():
        print(f"[AutoRefine] 略過 {job_id}：高精度逐字稿已關閉 (設定)，只用即時逐字稿")
        return
    if job_started_or_done(_refine_job.snapshot(), job_id):
        print(f"[AutoRefine] {job_id} 的高精度逐字稿已在紀要整理時開始")
        return
    try:
        _start_refine(job_id)
        print(f"[AutoRefine] 開始自動高精度逐字稿：{job_id}")
    except HTTPException as e:
        print(f"[AutoRefine] 略過 {job_id}：{e.detail}")


@app.post("/api/refine", tags=["Demo UI"])
async def post_refine(req: RefineRequest) -> Dict[str, Any]:
    """高精度逐字稿 (大改第 2、3 項)：錄音結束後用 SenseVoice 重新辨識整段錄音並分說話人 (CPU，背景工作)。

    錄音中或會議紀要生成中回 409；sherpa-onnx 或模型不在回 503；錄音檔不在 (例如服務重啟後 RAM 磁碟已清空) 回 404。
    處理中一開始錄音就停下 (state=stopped)。進度與結果用 GET /api/refine 查詢。會議整理完成後也會自動啟動 (AUTO_REFINE)。
    """
    from meeting_minutes import minutes_manager
    return _start_refine(req.job or (minutes_manager.status.job or ""))


@app.get("/api/refine", tags=["Demo UI"])
async def get_refine() -> Dict[str, Any]:
    """高精度逐字稿工作狀態；unavailable 不為空表示這台沒有安裝 sherpa-onnx 或模型。"""
    import refine_transcript
    snap = _refine_job.snapshot()
    snap["unavailable"] = refine_transcript.check_available()
    snap["disabled"] = not await asyncio.to_thread(refine_transcript.load_refine_enabled)   # 設定選了「關閉」(12-08)
    return snap


@app.post("/api/tts", tags=["Demo UI"])
async def post_demo_tts(req: DemoTTSRequest) -> Dict[str, Any]:
    """Synthesize text and play directly on Bluetooth headset."""
    voice = "en-US-AriaNeural" if any(ord(c) < 128 and c.isalpha() for c in req.text[:20]) else "zh-TW-HsiaoChenNeural"
    web = (req.target or "bt").lower() == "web"
    v_req = VoiceTTSRequest(text=req.text, voice=voice, play_on_speaker=not web)
    res = await text_to_speech_endpoint(v_req)
    return {"ok": res.get("status") == "success", "audio_url": res.get("audio_url"), "target": "web" if web else "bt"}


@app.post("/api/net/switch", tags=["Demo UI"])
def post_demo_net_switch(req: DemoNetSwitchRequest) -> Dict[str, Any]:
    """Switch between standalone AP mode and home Wi-Fi."""
    _refuse_while_recording(NET_RECORDING_DETAIL)
    try:
        from hotspot_controller import switch_to_ap, switch_to_sta
        if req.mode.lower() == "ap":
            switch_to_ap(timeout_sec=180)
        else:
            switch_to_sta()
        return {"ok": True}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"網路切換失敗: {str(e)}")


# -------------------------------------------------------------
# Task 08: WebSocket Real-Time Status & Telemetry Push
# -------------------------------------------------------------
async def ws_telemetry_loop():
    """Periodic telemetry broadcaster replacing high-frequency HTTP polling."""
    from ws_manager import ws_manager

    while True:
        try:
            await asyncio.sleep(1.5)
            if not ws_manager.active_connections:
                continue

            # 1. 廣播系統與 Hailo-10H 硬體指標 (System & Hailo Telemetry)
            sys_data = get_system_telemetry_payload()
            await ws_manager.broadcast("system", sys_data)

            # 2. 廣播藍牙基本狀態 (Bluetooth Status)
            # get_bt_status 沒在錄音、快取過期 (3 s) 時會同步跑好幾個 bluetoothctl (各逾時 3 s)：放執行緒，不卡住 event loop
            st = await asyncio.to_thread(get_bt_status)
            await ws_manager.broadcast("bt", {
                "connected": bool(st.get("connected", False)),
                "name": st.get("connected_name") or ""
            })

            # 3. 廣播藍牙詳細 Hub 狀態 (若有客戶端開啟了藍牙中心)
            await ws_manager.broadcast("bt_hub", st, topic="bt_hub")

            # 4. 有連線因逾時被移除 (手機休眠、分頁凍結)：補廣播連線人數 (12-16 多人同時連線)
            if ws_manager.presence_dirty:
                ws_manager.presence_dirty = False
                await ws_manager.broadcast_presence()

        except asyncio.CancelledError:
            break
        except Exception:
            await asyncio.sleep(2.0)


async def bt_auto_reconnect_loop():
    """Background loop to auto-reconnect trusted Bluetooth headsets when disconnected."""
    logger.info("[Startup] Bluetooth auto-reconnect daemon started.")
    while True:
        try:
            await asyncio.sleep(12)
            # Strict AGENTS.md rule: Zero HCI or contention during recording
            from voice_streaming import is_any_recording_active
            if is_any_recording_active():
                continue

            from bluetooth_manager import auto_reconnect_tick
            await asyncio.to_thread(auto_reconnect_tick)
        except asyncio.CancelledError:
            break
        except Exception as e:
            logger.debug(f"[BT AutoReconnect Loop] Notice: {e}")
            await asyncio.sleep(5)


@app.websocket("/ws/status")
async def websocket_status_endpoint(websocket: WebSocket):
    """Bidirectional WebSocket endpoint for zero-latency status push."""
    from ws_manager import ws_manager
    from meeting_minutes import minutes_manager

    # 網頁用 /ws/status?cid=&name= 帶身分 (12-16 多人同時連線)；舊頁面沒帶＝訪客。query_params 已解碼過 → encoded=False
    await ws_manager.connect(websocket, client_presence.who_from(websocket.query_params, "cid", "name", encoded=False).as_dict())
    try:
        # 連線建立瞬間，立即回傳一筆當前全量狀態快照 (Immediate initial snapshot)
        sys_data = get_system_telemetry_payload()
        await ws_manager.send_personal(websocket, "system", sys_data)
        await ws_manager.send_personal(websocket, "status", minutes_manager.status_payload())
        await ws_manager.broadcast_presence()   # 大家 (含自己) 看到的連線人數更新
        bt_data = await asyncio.to_thread(get_bt_status)
        await ws_manager.send_personal(websocket, "bt", {
            "connected": bool(bt_data.get("connected", False)),
            "name": bt_data.get("connected_name") or ""
        })

        while True:
            text = await websocket.receive_text()
            try:
                cmd = json.loads(text)
                act = cmd.get("action")
                if act == "ping":
                    await websocket.send_text(json.dumps({"type": "pong", "ts": int(time.time())}))
                elif act == "refresh":
                    sys_data = get_system_telemetry_payload()
                    await ws_manager.send_personal(websocket, "system", sys_data)
                    await ws_manager.send_personal(websocket, "status", minutes_manager.status_payload())
                    bt_data = await asyncio.to_thread(get_bt_status)
                    await ws_manager.send_personal(websocket, "bt", {
                        "connected": bool(bt_data.get("connected", False)),
                        "name": bt_data.get("connected_name") or ""
                    })
                elif act == "subscribe_bt_hub":
                    ws_manager.subscribe(websocket, "bt_hub", enable=bool(cmd.get("enable", True)))
            except Exception as _exc:
                _log.debug("main.py:2412 略過：%s", _exc)

    except WebSocketDisconnect:
        await ws_manager.disconnect(websocket)
        await ws_manager.broadcast_presence()
    except Exception as e:
        logger.warning(f"[WS] Exception in client session: {e}")
        await ws_manager.disconnect(websocket)
        await ws_manager.broadcast_presence()



