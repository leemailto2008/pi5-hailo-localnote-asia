"""輪流模式 Whisper 錄音中用 CPU 預先整理 (PI5_SUMMARY_PREMAP_WHISPER_CPU，預設關)：路由、只用 CPU 2 執行緒、runner 綁 CPU 2、3。"""
import asyncio
import importlib
import json
import os

import httpx
import pytest

import llm_backend as lb
import meeting_minutes as mm


def _lb():
    """執行時的 llm_backend (test_hailo550_env 會從 sys.modules 拿掉再重新 import，檔案開頭拿到的 lb 可能已經不是它)；
    premap_cpu_notes 呼叫時才 import，要 patch 這一個，不然會真的對 Pi 上的 ollama runner 跑 taskset。"""
    return importlib.import_module("llm_backend")


class _Backend:
    def __init__(self, is_hailo):
        self.is_hailo = is_hailo
        self.label = "Hailo" if is_hailo else "CPU Ollama qwen2.5:3b-opt"


def test_whisper_cpu_premap_default_off():
    if "PI5_SUMMARY_PREMAP_WHISPER_CPU" not in os.environ:
        assert mm.SUMMARY_PREMAP_WHISPER_CPU is False
    assert mm.PREMAP_CPU_THREADS == 2


def test_premap_alt_route(monkeypatch):
    monkeypatch.setattr(mm, "SUMMARY_PREMAP_ALT_LANGS", frozenset({"zh"}))
    monkeypatch.setattr(mm, "SUMMARY_DUAL_LANGS", frozenset({"zh"}))
    monkeypatch.setattr(mm, "SUMMARY_PREMAP_WHISPER_CPU", False)
    r = mm.premap_alt_route
    assert r(None, True, "zh", False) == "wait"                      # 引擎還沒定
    assert r("sensevoice", False, "zh", False) == "hailo"            # 只用 SenseVoice：NPU 上常駐的 4B
    assert r("sensevoice", False, "en", False) == "stop_lang"
    assert r("whisper", True, "zh", False) == "stop_whisper"         # 預設：用 Whisper 就不預先整理 (照舊)
    assert r("sensevoice", True, "zh", False) == "stop_whisper"      # 預期 SenseVoice 但 LLM 已卸 (auto 外語比對)
    monkeypatch.setattr(mm, "SUMMARY_PREMAP_WHISPER_CPU", True)
    assert r("whisper", True, "zh", False) == "cpu"
    assert r("whisper", True, "en", False) == "stop_lang_cpu"        # CPU 只做 SUMMARY_DUAL_LANGS
    assert r("sensevoice", False, "zh", True) == "cpu"               # 已經改用 CPU 就一直用 CPU
    assert r("sensevoice", False, "zh", False) == "hailo"            # 開關不影響只用 SenseVoice 的場次


def _fake_stream(state, text="- 採購：供應商下週三到貨，王專員追蹤進度\n- 預算：硬體費用八十萬元，十月底前送財務部"):
    async def stream(prompt, **kwargs):
        state["kwargs"] = kwargs
        await asyncio.sleep(0.05)
        yield text, True, _Backend(False)
    return stream


def test_premap_cpu_notes_cpu_only_two_threads_and_pins(monkeypatch):
    state, pins = {}, []
    monkeypatch.setattr(mm, "aiter_chat_stream", _fake_stream(state))
    monkeypatch.setattr(mm, "PREMAP_CPU_PIN_S", 0.01)

    def fake_pin(cpus, nice, done):
        pins.append((cpus, nice))
        if 4321 not in done:
            done.add(4321)
            return [4321]
        return []
    monkeypatch.setattr(_lb(), "pin_cpu_runners", fake_pin)
    piece = "第一個議題是採購。" * 40
    text = asyncio.run(mm.premap_cpu_notes(piece, 1, "zh", lambda: False))
    assert text and "採購" in text
    kw = state["kwargs"]
    assert kw["cpu_only"] is True and kw["cpu_threads"] == 2 and kw["cpu_keep_alive"] == mm.PREMAP_CPU_KEEP_ALIVE
    assert pins and pins[0] == ("2,3", 10)


def test_premap_cpu_notes_stops_on_bad_or_stopped(monkeypatch):
    monkeypatch.setattr(_lb(), "pin_cpu_runners", lambda cpus, nice, done: [])
    piece = "第一個議題是採購。" * 80
    monkeypatch.setattr(mm, "aiter_chat_stream", _fake_stream({}, text="- 教育訓練：\n- 預算："))   # 只照抄範例標籤
    assert asyncio.run(mm.premap_cpu_notes(piece, 1, "zh", lambda: False)) is None
    monkeypatch.setattr(mm, "aiter_chat_stream", _fake_stream({}))
    monkeypatch.setattr(mm, "DUAL_MAP_POLL_S", 0.01)
    assert asyncio.run(mm.premap_cpu_notes(piece, 1, "zh", lambda: True)) is None   # 錄音結束：中止


def test_premap_cpu_notes_llm_error_stops(monkeypatch):
    monkeypatch.setattr(_lb(), "pin_cpu_runners", lambda cpus, nice, done: [])

    async def broken(prompt, **kwargs):
        raise mm.LLMError("CPU Ollama 掛了")
        yield  # noqa: unreachable — 讓它是 async generator
    monkeypatch.setattr(mm, "aiter_chat_stream", broken)
    assert asyncio.run(mm.premap_cpu_notes("第一個議題是採購。" * 80, 2, "zh", lambda: False)) is None


def test_cpu_threads_in_payload():
    cpu = lb.LLMBackend(name="cpu", base_url="http://cpu.test", model="m", is_hailo=False)
    msgs = [{"role": "user", "content": "hi"}]
    assert cpu.build_chat_payload(msgs, stream=True)["options"]["num_thread"] == 4
    assert cpu.build_chat_payload(msgs, stream=True, cpu_threads=2)["options"]["num_thread"] == 2


def test_stream_cpu_only_never_uses_hailo(monkeypatch):
    hits = []
    cpu, cpu2 = (lb.LLMBackend(name=n, base_url=f"http://{n}.test", model="m", is_hailo=False) for n in ("cpu", "cpufb"))

    def handler(request):
        host = request.url.host.split(".")[0]
        hits.append((host, json.loads(request.content)["options"].get("num_thread")))
        if host == "cpu":
            raise httpx.ConnectError("down", request=request)
        return httpx.Response(200, text=json.dumps({"message": {"content": "ok"}, "done": True}))

    real_client = httpx.AsyncClient
    monkeypatch.setattr(lb.httpx, "AsyncClient", lambda **kw: real_client(transport=httpx.MockTransport(handler), **kw))
    monkeypatch.setattr(lb, "CPU_BACKEND", cpu)
    monkeypatch.setattr(lb, "CPU_FALLBACK_BACKEND", cpu2)
    monkeypatch.setattr(lb, "cpu_first_backends", lambda *a, **k: pytest.fail("cpu_only 不該查 Hailo 健康狀態"))

    async def collect():
        return [tok async for tok, _d, _b in lb.aiter_chat_stream("hi", cpu_only=True, cpu_threads=2)]
    assert asyncio.run(collect()) == ["ok"]
    assert hits == [("cpu", 2), ("cpufb", 2)]


def test_pin_cpu_runners_only_new_pids(monkeypatch):
    calls = []

    class _R:
        def __init__(self, out="", rc=0):
            self.stdout, self.returncode, self.stderr = out, rc, ""

    def fake_run(cmd, **kw):
        calls.append(cmd)
        return _R("111\n222\n") if cmd[0] == "pgrep" else _R()
    import subprocess
    monkeypatch.setattr(subprocess, "run", fake_run)
    done = {111}
    assert lb.pin_cpu_runners("2,3", 10, done) == [222] and done == {111, 222}
    assert calls[0][:3] == ["pgrep", "-u", "ollama"]
    assert ["sudo", "-n", "taskset", "-apc", "2,3", "222"] in calls and ["sudo", "-n", "renice", "-n", "10", "-p", "222"] in calls
    assert not any("111" in c for c in calls[1:])


def test_premap_cpu_notes_retries_once_when_bad(monkeypatch):
    """12-07 .228：qwen2.5:3b 同一段 3 次有 2 次只照抄範例標籤 → 錄音中 CPU 閒著，寫壞先重寫一次，還壞才停止預先整理。"""
    monkeypatch.setattr(_lb(), "pin_cpu_runners", lambda cpus, nice, done: [])
    outs = []

    def stream_seq(texts):
        async def stream(prompt, **kwargs):
            outs.append(1)
            yield texts[min(len(outs), len(texts)) - 1], True, _Backend(False)
        return stream
    piece = "第一個議題是採購。" * 40   # 500 字以下：不套「整理完太少」，只看照抄標籤要重寫
    good = "- 採購：供應商下週三到貨，王專員追蹤進度\n- 預算：硬體費用八十萬元，十月底前送財務部"
    monkeypatch.setattr(mm, "aiter_chat_stream", stream_seq(["- 教育訓練：- 客戶訂單：- 預算：", good]))
    assert asyncio.run(mm.premap_cpu_notes(piece, 1, "zh", lambda: False)) == good and len(outs) == 2
    outs.clear()
    monkeypatch.setattr(mm, "aiter_chat_stream", stream_seq(["- 教育訓練：- 客戶訂單：- 預算："]))
    assert asyncio.run(mm.premap_cpu_notes(piece, 1, "zh", lambda: False)) is None and len(outs) == mm.PREMAP_CPU_TRIES == 2
