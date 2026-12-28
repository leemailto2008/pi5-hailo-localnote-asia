"""Mac P253 突變 Z6 (拿掉 _ensure_npu_for_whisper 的 llm_released 防重複) 相關的 12 個檔都沒殺 → 補「呼叫兩次只卸一次」(PC 12-24)。

_ensure_npu_for_whisper 是 meeting_minutes._pipeline_worker (2,000 行 async 方法) 裡的閉包：第一次要用 Whisper 時卸 LLM
(_release_llm_for_recording，輪流模式重啟 hailo-ollama)，之後同一場再呼叫不再卸。呼叫點有兩處 (開錄決定用 Whisper、⑩ 第一次要比對外語)，
兩處都可能走到；沒有 llm_released 防重複的話，同一場會重啟 hailo-ollama 兩次 (第二次正好打斷剛載好的 Whisper)。
照 P228 harness 的做法用 ast 從原始碼取出這個函式，配假的 _release_llm_for_recording 執行。90d1718 就有這段，不是新的。
"""
import ast
import textwrap
import threading
import types
import typing
from pathlib import Path

SRC = (Path(__file__).resolve().parent.parent / "code_dispatcher" / "meeting_minutes.py").read_text(encoding="utf-8")


def _fn_nodes():
    return [n for n in ast.walk(ast.parse(SRC)) if isinstance(n, ast.FunctionDef) and n.name == "_ensure_npu_for_whisper"]


def _load(release):
    nodes = _fn_nodes()
    assert len(nodes) == 1, "meeting_minutes 裡 _ensure_npu_for_whisper 應該只有一個"
    code = textwrap.dedent(ast.get_source_segment(SRC, nodes[0], padded=True))
    ns = {"llm_released": [False], "_release_llm_for_recording": release, "Optional": typing.Optional, "threading": threading,
          "self": types.SimpleNamespace(status=types.SimpleNamespace(metrics={"job": "test"}))}
    exec(compile(code, "<_ensure_npu_for_whisper>", "exec"), ns)
    return ns


def test_release_only_once_per_meeting():
    calls = []
    marker = object()

    def release(metrics):
        calls.append(metrics)
        return marker

    ns = _load(release)
    f = ns["_ensure_npu_for_whisper"]
    assert f() is marker           # 第一次：卸 LLM，回傳背景執行緒 (這裡是假的)
    assert f() is None             # 第二次起不再卸
    assert f() is None
    assert len(calls) == 1 and calls[0] == {"job": "test"}
    assert ns["llm_released"] == [True]


def test_already_released_never_calls():
    """llm_released 已經是 True (同一場前面的呼叫點已卸過)：一次都不卸。"""
    calls = []
    ns = _load(lambda metrics: calls.append(metrics))
    ns["llm_released"][0] = True
    assert ns["_ensure_npu_for_whisper"]() is None
    assert calls == []
