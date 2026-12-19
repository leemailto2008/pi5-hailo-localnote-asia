"""stt_worker.hold (12-19)：SenseVoice＋語系自動錄音中 Whisper 只偶爾比對外語，預設閒置 10 s 就放開 NPU → 每次比對重載 5.5 s。
hold(idle_sec, warm) 改閒置時間、順便先載入。這裡用真的子行程迴圈 (_child_main)＋假的 HailoWhisperEngine／npu_share (暫存資料夾裡複製一份
stt_worker.py，子行程的 sys.path 先找到假的模組)，不需要 Hailo。子行程用 select 等 pipe，Windows 跳過。"""
import os
import shutil
import subprocess
import sys
import time

import numpy as np
import pytest

import stt_worker as sw

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="stt_worker 用 select 等子行程 pipe，Windows 不支援")

CODE_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "code_dispatcher")

FAKE_ENGINE = """
import os
class HailoWhisperEngine:
    def __init__(self, group_id=None):
        with open(os.environ["FAKE_LOADS"], "a", encoding="utf-8") as f:
            f.write("load\\n")
        self._s2t = None
        self._vdevice = None
    def is_hardware_accelerated(self):
        return os.environ.get("FAKE_HAILO_OK", "1") == "1"
    def transcribe(self, audio, **kw):
        return {"text": "好", "raw_text": "好"}
"""


@pytest.fixture
def child(tmp_path, monkeypatch):
    root = tmp_path / "pkg"
    here = root / "code_dispatcher"
    (root / "hailo_whisper").mkdir(parents=True)
    here.mkdir()
    shutil.copy(os.path.join(CODE_DIR, "stt_worker.py"), here / "stt_worker.py")
    (root / "hailo_whisper" / "__init__.py").write_text("", encoding="utf-8")
    (root / "hailo_whisper" / "engine.py").write_text(FAKE_ENGINE, encoding="utf-8")
    (here / "npu_share.py").write_text("def shared_group(force_refresh=False):\n    return None\n", encoding="utf-8")
    loads = tmp_path / "loads.txt"
    loads.write_text("", encoding="utf-8")
    env = dict(os.environ, FAKE_LOADS=str(loads), PI5_STT_IDLE_RELEASE_SEC="10", PYTHONPATH="")
    procs = []

    def start(hailo_ok=True):
        e = dict(env, FAKE_HAILO_OK="1" if hailo_ok else "0")
        p = subprocess.Popen([sys.executable, "-u", str(here / "stt_worker.py"), "--child"],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=e, cwd=str(here))
        procs.append(p)

        def call(cmd, payload=None, timeout=10.0):
            sw._write_frame(p.stdin, (cmd, payload))
            return sw._read_frame(p.stdout.fileno(), time.monotonic() + timeout)
        return call
    yield start, (lambda: loads.read_text(encoding="utf-8").count("load"))
    for p in procs:
        p.kill()
        p.wait(timeout=5)


def test_warm_loads_once_and_transcribe_reuses_it(child):
    start, n_loads = child
    call = start()
    r = call("hold", {"idle_sec": 600, "warm": True})
    assert r["ok"] and r["engine_open"] and r["idle_sec"] == 600 and n_loads() == 1
    a = np.zeros(16000, dtype=np.float32)
    for _ in range(3):
        assert call("transcribe", (a, "en"))["ok"]
    assert n_loads() == 1                                   # 先載好的引擎直接用，不重載


def test_short_idle_releases_and_none_restores_default(child):
    start, n_loads = child
    call = start()
    assert call("hold", {"idle_sec": 0.3, "warm": True})["engine_open"]
    time.sleep(1.0)
    assert call("ping")["engine_open"] is False             # 閒置超過 0.3 s 放開 NPU
    r = call("hold", {"idle_sec": None})
    assert r["ok"] and r["idle_sec"] == 10.0 and not r["engine_open"]   # None＝回到預設 (PI5_STT_IDLE_RELEASE_SEC)
    assert n_loads() == 1


def test_long_hold_keeps_engine_between_sparse_calls(child):
    start, n_loads = child
    call = start()
    assert call("hold", {"idle_sec": 600, "warm": False})["engine_open"] is False   # 不 warm 就不載入
    a = np.zeros(16000, dtype=np.float32)
    assert call("transcribe", (a, "en"))["ok"] and n_loads() == 1
    time.sleep(0.5)
    assert call("ping")["engine_open"] is True
    assert call("transcribe", (a, "en"))["ok"] and n_loads() == 1


def test_warm_failure_reports_error_and_stays_closed(child):
    start, n_loads = child
    call = start(hailo_ok=False)
    r = call("hold", {"idle_sec": 600, "warm": True})
    assert r["ok"] is False and r["error"] == "hailo_unavailable" and r["engine_open"] is False


def test_release_still_works_while_holding(child):
    """LLM 請求前的 release 一定要能放開 (llm_backend._free_npu_for_llm)，hold 不能擋住。"""
    start, _ = child
    call = start()
    assert call("hold", {"idle_sec": 600, "warm": True})["engine_open"]
    assert call("release", {"exclusive_only": True})["engine_open"] is False


def test_bad_idle_value_falls_back_to_default(child):
    start, _ = child
    call = start()
    for bad in (0, -5, "abc"):
        assert call("hold", {"idle_sec": bad})["idle_sec"] == 10.0


def test_client_hold_returns_open_state(monkeypatch):
    w = sw.SttWorker()
    seen = []

    def fake_call(cmd, payload, timeout):
        seen.append((cmd, payload))
        return {"ok": True, "error": None, "engine_open": True, "shared_group": None, "idle_sec": 600}
    monkeypatch.setattr(w, "_call", fake_call)
    assert w.hold(600, warm=True) is True and seen == [("hold", {"idle_sec": 600, "warm": True})]

    def failing(cmd, payload, timeout):
        raise RuntimeError("stt worker hold failed: boom")
    monkeypatch.setattr(w, "_call", failing)
    assert w.hold(None) is False                            # 失敗不丟例外


def test_warm_helper_retries_until_open(monkeypatch):
    import types
    sys.modules.setdefault("config", types.SimpleNamespace(WHISPER_MODEL_SIZE="small", WHISPER_DEVICE="cpu", WHISPER_COMPUTE_TYPE="int8",
                                                           DEFAULT_TTS_VOICE="zh-TW-HsiaoChenNeural", DATA_DIR="/nonexistent-hold"))
    import meeting_minutes as mm
    results = iter([False, False, True])
    calls = []

    def fake_hold(idle_sec, warm=False, timeout=90.0):
        calls.append((idle_sec, warm))
        return next(results)
    monkeypatch.setattr(sw.stt_worker, "hold", fake_hold)
    assert mm._warm_whisper_for_lang_guard(tries=5, wait_s=0) is True
    assert calls == [(mm.LANG_GUARD_HOLD_SEC, True)] * 3
    results2 = iter([False] * 3)
    monkeypatch.setattr(sw.stt_worker, "hold", lambda idle_sec, warm=False, timeout=90.0: next(results2))
    assert mm._warm_whisper_for_lang_guard(tries=3, wait_s=0) is False
