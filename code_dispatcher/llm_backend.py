# -*- coding: utf-8 -*-
"""
llm_backend.py — Unified LLM backend selector for Pi 5 Local Note.

Backends (in preference order, configurable with env PI5_LLM_BACKEND=hailo|cpu):
  1. hailo : hailo-ollama on 127.0.0.1:11435 running qwen3:1.7b on the Hailo-10H NPU
             (CPU stays idle -> zero contention with Bluetooth mSBC / WirePlumber).
  2. cpu   : stock Ollama on 127.0.0.1:11434 running qwen2.5:3b-opt (qwen2.5:3b fallback).

hailo-ollama API quirks verified on 2026-10-22 (hailo-ollama 0.5.1, oatpp server):
  - Only /api/chat honours a system message; /api/generate accepts "system" but ignores it.
  - "keep_alive" MUST be an integer or omitted; the Ollama-style string "24h" -> HTTP 500.
  - Responses carry no eval_duration / prompt_eval_duration -> TPS must be measured client-side.
  - "think": false is accepted (Qwen3 thinking disabled); streaming is NDJSON like Ollama.
  - Message content is embedded into an internal JSON string WITHOUT escaping control characters
    or backslashes (only double quotes are escaped). A raw LF/TAB or a backslash in the prompt ->
    HTTP 500 "Failed to render prompt". _sanitize_for_hailo() pre-escapes them; the model then
    receives the intended newlines because hailo-ollama re-parses that JSON.
"""

import asyncio
import json
import logging
import os
import re
import threading
import time
from dataclasses import dataclass
from typing import Any, AsyncIterator, Callable, Dict, Iterator, List, Optional, Tuple

import httpx
import requests

import request_metrics
from npu_share import SHARED_KEEP_ALIVE, shared_group

logger = logging.getLogger("Pi5LLM")

HAILO_URL = "http://127.0.0.1:11435"
# PI5_HAILO_MODEL：換 Hailo 上的模型 (2026-12-01 HailoRT 5.5.0 起可用 qwen3:4b；由 tools/hailo550/switch.sh 的 drop-in 設定)
HAILO_MODEL = os.environ.get("PI5_HAILO_MODEL", "").strip() or "qwen3:1.7b"
# PI5_HAILO_MODEL_LIVE：錄音中改用的模型 (12-02，.cc_scratch/hailo550/DESIGN_B.md 選項 B)。例：PI5_HAILO_MODEL=qwen3:4b、
# LIVE=qwen3:1.7b → 錄音中即時翻譯／預先整理用 1.7B (4B 翻譯 p50 232–606 s 追不上)，錄音結束換回 4B 出紀要
# (hailo-ollama 換模型 1.7B→4B 約 71 s、4B→1.7B 約 38 s，tools/hailo550/swap_test.sh)。沒設 (預設)＝只用 HAILO_MODEL。
HAILO_MODEL_LIVE = os.environ.get("PI5_HAILO_MODEL_LIVE", "").strip()
_hailo_live_phase = False


def set_hailo_live_phase(live: bool) -> bool:
    """錄音開始 (True)／結束 (False) 時呼叫；有設 HAILO_MODEL_LIVE 且模型因此改變時回傳 True (呼叫端再預熱新模型)。"""
    global _hailo_live_phase
    if not HAILO_MODEL_LIVE or HAILO_MODEL_LIVE == HAILO_MODEL or live == _hailo_live_phase:
        return False
    _hailo_live_phase = live
    logger.info(f"[LLM] Hailo 模型改用 {hailo_model()} ({'錄音中' if live else '錄音後'})")
    return True


def hailo_model() -> str:
    return HAILO_MODEL_LIVE if (_hailo_live_phase and HAILO_MODEL_LIVE) else HAILO_MODEL
CPU_URL = "http://127.0.0.1:11434"
CPU_MODEL = "qwen2.5:3b-opt"
CPU_FALLBACK_MODEL = "qwen2.5:3b"

PREFERRED_BACKEND = os.environ.get("PI5_LLM_BACKEND", "hailo").strip().lower()
# hailo-ollama keep_alive (seconds, integer only). 0 = release the NPU right after each request so that
# HailoWhisper (STT) can open the VDevice during recording. Override with env PI5_HAILO_KEEP_ALIVE.
HAILO_KEEP_ALIVE = int(os.environ.get("PI5_HAILO_KEEP_ALIVE", "0"))
_HEALTH_TTL_SEC = 20.0


_HAILO_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


# hailo-ollama 5.5.0 起訊息用 JSON 序列化器 (utils/dto_json.hpp message_to_json_string)，換行會自己跳脫；
# 這時再預先跳脫，模型看到的是字面的「\n」(反斜線＋n)。兩版 /api/version 都回 0.5.1 分不出來，
# 由 tools/hailo550/switch.sh 的 drop-in 設 PI5_HAILO_PROMPT_ESCAPE=0 (2026-12-01)。
HAILO_PROMPT_ESCAPE = os.environ.get("PI5_HAILO_PROMPT_ESCAPE", "1").strip() != "0"


def _sanitize_for_hailo(text: str) -> str:
    """Pre-escape text so hailo-ollama's internal JSON prompt rendering does not choke on it."""
    out = text.replace("\\", "\\\\")      # backslash -> literal \\  (re-parsed to a single backslash)
    out = out.replace("\r\n", "\n").replace("\r", "\n")
    out = out.replace("\n", "\\n")           # newline  -> literal \n
    out = out.replace("\t", "\\t")           # tab      -> literal \t
    return _HAILO_CONTROL_RE.sub("", out)


def _free_npu_for_llm() -> None:
    """獨占模式下 Hailo-10H 的 VDevice 一次只能給一個行程：送 Hailo LLM 請求前，先請 STT 子行程放開 NPU (沒開就什麼都不做)。
    共用模式 (npu_share.py) 下 Whisper 以 group_id 開著，不必也不會釋放。"""
    try:
        from stt_worker import stt_worker
        stt_worker.release(exclusive_only=True)
    except Exception as e:
        logger.debug(f"[LLM] stt worker release skipped: {e}")


# Hailo LLM 請求進行中計數：NPU 群組重置 (npu_share.maybe_reset) 只在沒有請求、且閒置一段時間後才執行。
_hailo_inflight = 0
_hailo_last_activity = 0.0
_hailo_activity_lock = threading.Lock()


_CONNECTION_LOST = (httpx.NetworkError, httpx.ProtocolError, requests.exceptions.ConnectionError, requests.exceptions.ChunkedEncodingError)


class _hailo_activity:
    """Hailo 請求計數＋每次 LLM 呼叫耗時 (Task 28：記到 request_metrics.stages，/api/metrics 的 stages 看 P50／P95)。"""

    def __init__(self, active: bool, backend_name: Optional[str] = None) -> None:
        self.active = active
        self.backend_name = backend_name
        self._t0 = 0.0

    def __enter__(self) -> "_hailo_activity":
        global _hailo_inflight, _hailo_last_activity
        self._t0 = time.perf_counter()
        if self.active:
            with _hailo_activity_lock:
                _hailo_inflight += 1
                _hailo_last_activity = time.monotonic()
        return self

    def __exit__(self, *exc: Any) -> None:
        global _hailo_inflight, _hailo_last_activity
        if self.active:
            with _hailo_activity_lock:
                _hailo_inflight -= 1
                # 連不上、連線中途斷掉：hailo-ollama 多半重開了，模型不在 NPU 上，不能當成剛用過 (0134 複審 低3)
                dropped = bool(exc and exc[0] is not None and issubclass(exc[0], _CONNECTION_LOST))
                _hailo_last_activity = 0.0 if dropped else time.monotonic()
        if self.backend_name:
            # 呼叫端提早關串流 (GeneratorExit) 或取消 (CancelledError：錄音中預先整理遇到 should_stop) 不算失敗
            # (11-24 .228 回歸：48 次裡 1 次「失敗」其實是預先整理被取消)
            failed = bool(exc and exc[0] is not None and not issubclass(exc[0], (GeneratorExit, asyncio.CancelledError)))
            request_metrics.stages.record(f"llm_{self.backend_name}", "LLM", 500 if failed else 200,
                                          (time.perf_counter() - self._t0) * 1000.0)

    async def __aenter__(self) -> "_hailo_activity":
        return self.__enter__()

    async def __aexit__(self, *exc: Any) -> None:
        self.__exit__(*exc)


def hailo_idle_seconds() -> Optional[float]:
    """距離上一次 Hailo LLM 請求結束幾秒；有請求進行中回傳 0，從未使用回傳 None。"""
    with _hailo_activity_lock:
        if _hailo_inflight > 0:
            return 0.0
        return None if not _hailo_last_activity else time.monotonic() - _hailo_last_activity


def hailo_model_loaded(model: Optional[str] = None, timeout: float = 3.0) -> Optional[bool]:
    """hailo-ollama 現在有沒有把這個模型 (預設 hailo_model()) 放在 NPU 上：問 /api/ps (0.5.1 有，列出已載入的模型)。
    問不到 (沒啟動、沒有 /api/ps) 回 None。hailo_idle_seconds() 只記得這個服務自己的請求，不知道別的行程送過 keep_alive=0
    或 hailo-ollama 被重啟 (12-06 .228：另一個行程卸掉 4B 後，錄音中續命以為還在，實際是錄音中載入 67.6 s)。"""
    name = model or hailo_model()
    try:
        resp = requests.get(f"{HAILO_URL}/api/ps", timeout=timeout)
        resp.raise_for_status()
        models = resp.json().get("models") or []
    except (requests.RequestException, ValueError, AttributeError) as e:
        logger.debug(f"[LLM] hailo-ollama /api/ps 查不到: {e}")
        return None
    return any(isinstance(m, dict) and name in (m.get("name"), m.get("model")) for m in models)


class LLMError(RuntimeError):
    """Raised when every configured backend failed."""


@dataclass(frozen=True)
class LLMBackend:
    name: str          # "hailo" | "cpu"
    base_url: str
    model: str
    is_hailo: bool

    @property
    def chat_url(self) -> str:
        return f"{self.base_url}/api/chat"

    @property
    def active_model(self) -> str:
        """實際送出的模型：Hailo 依錄音階段 (hailo_model)，CPU 固定。"""
        return hailo_model() if self.is_hailo and self.model == HAILO_MODEL else self.model

    @property
    def label(self) -> str:
        return f"{'Hailo-10H NPU' if self.is_hailo else 'CPU Ollama'} {self.active_model}"

    def build_chat_payload(
        self,
        messages: List[Dict[str, str]],
        stream: bool,
        temperature: float = 0.2,
        num_predict: int = 200,
        top_p: Optional[float] = None,
        hailo_keep_alive: Optional[int] = None,
        cpu_keep_alive: int = 0,
        cpu_threads: Optional[int] = None,
    ) -> Dict[str, Any]:
        options: Dict[str, Any] = {"temperature": temperature, "num_predict": num_predict}
        if top_p is not None:
            options["top_p"] = top_p
        if self.is_hailo:
            clean = _sanitize_for_hailo if HAILO_PROMPT_ESCAPE else (lambda t: _HAILO_CONTROL_RE.sub("", t))
            messages = [{"role": m["role"], "content": clean(m["content"])} for m in messages]
        payload: Dict[str, Any] = {
            "model": self.active_model,
            "messages": messages,
            "stream": stream,
            "options": options,
        }
        if self.is_hailo:
            payload["think"] = False
            # NPU 仲裁 (2026-10-22 e2e 實測)：Hailo-10H 的 VDevice 為單一行程獨占。hailo-ollama 未帶 keep_alive 時
            # 模型常駐 NPU 5 分鐘，期間 HailoWhisper 一律 HAILO_OUT_OF_PHYSICAL_DEVICES → STT 全部退回 CPU (錄音中 CPU ~100%)。
            # keep_alive=0：回應完成後約 3 秒即卸載並釋放 NPU，代價為每次冷載入約 +7~8 秒。
            # 長會議 map 階段會連續送多個請求：呼叫端可傳 hailo_keep_alive (秒) 讓模型暫時常駐，最後一個請求再用預設 0 釋放。
            # 共用模式 (2026-10-29，npu_share.py)：Whisper 與 LLM 同時常駐，一律長 keep_alive。
            # 實測在 Whisper 常駐時卸載 LLM，約 2.9 GB 裝置記憶體不歸還，再載入就變兩份 (約 6.5 GB)。
            if shared_group():
                payload["keep_alive"] = SHARED_KEEP_ALIVE
            else:
                ka = HAILO_KEEP_ALIVE if hailo_keep_alive is None else int(hailo_keep_alive)
                # 輪流模式 (switch.sh npu alt 設 PI5_HAILO_KEEP_ALIVE=1800)：LLM 一律留著，不照呼叫端送 0 (長會議最後一段、
                # 補送的釋放請求)；錄音開始由 npu_share.release_llm_for_recording 重啟 hailo-ollama 卸掉 (12-02 .228 30 分：
                # 紀要整理完送 0 卸掉 4B，接著按翻譯又要重載約 70 s)。HAILO_KEEP_ALIVE 0 (舊的獨占模式) 照舊。
                payload["keep_alive"] = max(ka, HAILO_KEEP_ALIVE)
        else:
            # 2026-10-27：LLM 以 Hailo NPU 為主，CPU Ollama 只是備援。原本 "24h" 讓 qwen2.5:3b 一旦被用到就常駐 2.4 GB
            # 到隔天 (e2e RAM 峰值 4.1 GB、swap +247 MB)；改為用完即卸載。cpu_keep_alive：連續送好幾段的呼叫端 (紀要分段兩路
            # 的 CPU 那一路) 留幾秒，下一段不必重新載入 (12-06 .228：每段重開 llama-server 約 5.3 s)；最後一段後幾秒內就卸。
            payload["keep_alive"] = max(0, int(cpu_keep_alive))
            # cpu_threads：錄音中 CPU 推論 (輪流模式 Whisper 錄音中預先整理) 只用 2 執行緒，runner 綁 CPU 2、3 (pin_cpu_runners)
            options["num_thread"] = int(cpu_threads) if cpu_threads else 4
        return payload


HAILO_BACKEND = LLMBackend("hailo", HAILO_URL, HAILO_MODEL, True)


def _http_error(backend: "LLMBackend", status: int, body: Any) -> LLMError:
    """HTTP 錯誤 → LLMError。Hailo 回「LLM not loaded」(模型載入失敗後 hailo-ollama 會一直這樣，12-02 .228 換模型兩次) 時
    順便在背景重置 NPU 群組 (npu_share.heal_not_loaded：重啟 hailo-ollama、載回目前的模型；5 分鐘內最多一次)。"""
    text = body if isinstance(body, str) else repr(body)
    if backend.is_hailo and status == 500 and "LLM not loaded" in text:
        import npu_share
        if npu_share.heal_not_loaded(f"{backend.label} 回 LLM not loaded", prewarm_hailo):
            logger.warning(f"[LLM] {backend.label}：LLM not loaded，背景重置 NPU 群組")
    return LLMError(f"{backend.label} HTTP {status}: {text[:200]}")
CPU_BACKEND = LLMBackend("cpu", CPU_URL, CPU_MODEL, False)
CPU_FALLBACK_BACKEND = LLMBackend("cpu", CPU_URL, CPU_FALLBACK_MODEL, False)

_health_cache: Dict[str, Tuple[float, bool]] = {}
_health_lock = threading.Lock()


def _probe_backend(backend: LLMBackend, timeout: float = 1.5) -> bool:
    try:
        resp = requests.get(f"{backend.base_url}/api/tags", timeout=timeout)
        if resp.status_code != 200:
            return False
        names = {m.get("name", "") for m in resp.json().get("models", [])}
        return backend.active_model in names
    except (requests.RequestException, ValueError) as e:
        logger.debug(f"backend {backend.name} probe failed: {e}")
        return False


def is_backend_healthy(backend: LLMBackend, force_refresh: bool = False) -> bool:
    key = f"{backend.base_url}|{backend.active_model}"
    now = time.monotonic()
    with _health_lock:
        cached = _health_cache.get(key)
        if cached and not force_refresh and now - cached[0] < _HEALTH_TTL_SEC:
            return cached[1]
    ok = _probe_backend(backend)
    with _health_lock:
        _health_cache[key] = (now, ok)
    return ok


def backends_in_order(force_refresh: bool = False) -> List[LLMBackend]:
    """Preferred backend first (only if healthy), then CPU fallbacks."""
    order: List[LLMBackend] = []
    if PREFERRED_BACKEND == "hailo" and is_backend_healthy(HAILO_BACKEND, force_refresh):
        order.append(HAILO_BACKEND)
    order.append(CPU_BACKEND)
    order.append(CPU_FALLBACK_BACKEND)
    return order


CPU_RUNNER_PATTERN = "ollama runner|llama-server"


def pin_cpu_runners(cpus: str = "2,3", nice: int = 10, done: Optional[set] = None) -> List[int]:
    """把 CPU Ollama 的 runner (每次載入模型新開的 llama-server／ollama runner，屬 ollama 使用者，要 sudo) 綁到 cpus、調 nice。
    錄音中的 CPU 推論用：同 sv_worker 綁 CPU 2、3、nice 10 (pipewire／bluetoothd 由 voice_pipeline 綁 CPU 0、1)。
    錄完送 4 執行緒的請求 Ollama 會換一個 runner (執行緒數不同要重新載入)，不必解除。
    done：已綁過的 pid (呼叫端每幾秒呼叫一次，只處理新開的 runner)。回傳這次綁的 pid。"""
    import subprocess
    try:
        out = subprocess.run(["pgrep", "-u", "ollama", "-f", CPU_RUNNER_PATTERN],
                             capture_output=True, text=True, timeout=3).stdout
    except (OSError, subprocess.SubprocessError) as e:
        logger.warning(f"[LLM] 找不到 CPU Ollama runner: {e}")
        return []
    new = [int(p) for p in out.split() if p.isdigit() and (done is None or int(p) not in done)]
    for pid in new:
        for cmd in (["sudo", "-n", "taskset", "-apc", cpus, str(pid)], ["sudo", "-n", "renice", "-n", str(nice), "-p", str(pid)]):
            try:
                res = subprocess.run(cmd, capture_output=True, text=True, timeout=3)
                if res.returncode != 0:
                    logger.warning(f"[LLM] {' '.join(cmd[2:])} 失敗: {res.stderr.strip()[:120]}")
            except (OSError, subprocess.SubprocessError) as e:
                logger.warning(f"[LLM] {' '.join(cmd[2:])} 失敗: {e}")
        if done is not None:
            done.add(pid)
    return new


def cpu_first_backends(force_refresh: bool = False) -> List[LLMBackend]:
    """CPU Ollama 優先、Hailo 備援：錄音後才跑、需要較好中文能力的工作 (潤稿) 用。
    2026-11-11 GS3 實錄潤稿量測：Hailo qwen3:1.7b 幾乎照抄原文 (CER 不變)，CPU qwen2.5:3b 有改善 (見 transcript_polish.py)。"""
    order: List[LLMBackend] = [CPU_BACKEND, CPU_FALLBACK_BACKEND]
    if PREFERRED_BACKEND == "hailo" and is_backend_healthy(HAILO_BACKEND, force_refresh):
        order.append(HAILO_BACKEND)
    return order


def get_backend() -> LLMBackend:
    return backends_in_order()[0]


def build_messages(prompt: str, system: Optional[str] = None) -> List[Dict[str, str]]:
    msgs: List[Dict[str, str]] = []
    if system:
        msgs.append({"role": "system", "content": system})
    msgs.append({"role": "user", "content": prompt})
    return msgs


def extract_token(chunk: Dict[str, Any]) -> str:
    """Token text from a chat (or generate) NDJSON chunk."""
    msg = chunk.get("message")
    if isinstance(msg, dict):
        return msg.get("content", "") or ""
    return chunk.get("response", "") or ""


def _check_chunk(chunk: Any, backend: LLMBackend) -> Dict[str, Any]:
    """回應／串流的一筆 JSON 必須是物件；Ollama 生成失敗時 (HTTP 200 已送出) 會在串流裡送 {"error": "..."}。
    2026-11-23 修正：原本 error 物件當成沒有字的 chunk (錯誤被吞掉、回空字串)，非物件 (null、字串、陣列) 在 extract_token
    拋 AttributeError (不在退避的 except 清單裡)。非物件 → ValueError、error → LLMError，交給原本的退避／中斷邏輯。"""
    if not isinstance(chunk, dict):
        raise ValueError(f"{backend.label} unexpected response chunk: {str(chunk)[:100]}")
    if chunk.get("error"):
        raise LLMError(f"{backend.label} error: {str(chunk['error'])[:200]}")
    return chunk


def _describe(e: Optional[BaseException]) -> str:
    """例外的類型＋訊息。httpx.ReadTimeout 等例外的 str() 是空字串，只印訊息會看到空白（11-11 日誌）。"""
    if e is None:
        return "unknown error"
    text = str(e)
    return f"{type(e).__name__}: {text}" if text else type(e).__name__


# ------------------------------------------------------------------ sync (requests)

def chat_complete(
    prompt: str,
    system: Optional[str] = None,
    temperature: float = 0.2,
    num_predict: int = 200,
    timeout: float = 60.0,
    hailo_keep_alive: Optional[int] = None,
) -> Tuple[str, LLMBackend]:
    """Blocking completion. Tries backends in order; raises LLMError if all fail."""
    last_err: Optional[Exception] = None
    messages = build_messages(prompt, system)
    for backend in backends_in_order():
        if backend.is_hailo:
            _free_npu_for_llm()
        payload = backend.build_chat_payload(messages, stream=False, temperature=temperature, num_predict=num_predict, hailo_keep_alive=hailo_keep_alive)
        try:
            # HTTP 錯誤、{"error"} 的檢查也要在 _hailo_activity 裡面，失敗才會記成失敗 (N4：原本只包 post，失敗記成 200)
            with _hailo_activity(backend.is_hailo, backend.name):
                resp = requests.post(backend.chat_url, json=payload, timeout=timeout)
                if resp.status_code != 200:
                    raise _http_error(backend, resp.status_code, resp.text)
                text = extract_token(_check_chunk(resp.json(), backend)).strip()
            return text, backend
        except (requests.RequestException, ValueError, LLMError) as e:
            last_err = e
            logger.warning(f"[LLM] {backend.label} failed, trying next backend: {_describe(e)}")
    raise LLMError(f"all LLM backends failed: {_describe(last_err)}")


def iter_chat_stream(
    prompt: str,
    system: Optional[str] = None,
    temperature: float = 0.2,
    num_predict: int = 200,
    top_p: Optional[float] = None,
    timeout: float = 60.0,
    hailo_keep_alive: Optional[int] = None,
) -> Iterator[Tuple[str, bool, LLMBackend]]:
    """
    Blocking token generator yielding (token, is_done, backend).
    Falls back to the next backend only if the current one failed before emitting any token.
    """
    last_err: Optional[Exception] = None
    messages = build_messages(prompt, system)
    for backend in backends_in_order():
        if backend.is_hailo:
            _free_npu_for_llm()
        payload = backend.build_chat_payload(messages, stream=True, temperature=temperature, num_predict=num_predict, top_p=top_p, hailo_keep_alive=hailo_keep_alive)
        emitted = False
        try:
            with _hailo_activity(backend.is_hailo, backend.name), requests.post(backend.chat_url, json=payload, stream=True, timeout=timeout) as resp:
                if resp.status_code != 200:
                    raise _http_error(backend, resp.status_code, resp.text)
                for raw in resp.iter_lines():
                    if not raw:
                        continue
                    chunk = _check_chunk(json.loads(raw.decode("utf-8")), backend)
                    tok = extract_token(chunk)
                    done = bool(chunk.get("done", False))
                    if tok:
                        emitted = True
                    yield tok, done, backend
                    if done:
                        return
            return
        except (requests.RequestException, ValueError, LLMError) as e:
            last_err = e
            if emitted:
                raise LLMError(f"{backend.label} stream interrupted: {e}") from e
            logger.warning(f"[LLM] {backend.label} stream failed before first token, trying next backend: {e}")
    raise LLMError(f"all LLM backends failed: {_describe(last_err)}")


def prewarm(timeout: float = 120.0) -> Optional[LLMBackend]:
    """Load weights of the active backend. Returns the backend used, None on failure.

    timeout 45 → 120 s (2026-10-28)：開機時 qwen3 的 2.9 GB HEF 還不在 page cache，要從 SD 卡冷讀。
    raspi543 的 SD 卡約 57 MB/s，冷載入 43.5 s＋生成就超過 45 s，於是退到 CPU Ollama，又冷讀 1.9 GB 再逾時一次。
    """
    try:
        _, backend = chat_complete("Hello", system="Reply with one word.", num_predict=4, timeout=timeout)
        return backend
    except LLMError as e:
        logger.warning(f"[LLM] prewarm failed: {e}")
        return None


def prewarm_hailo(wait_ready_sec: float = 30.0, timeout: float = 120.0,
                  should_abort: Optional[Callable[[], bool]] = None) -> Optional[bool]:
    """只載入 Hailo LLM (NPU 群組重置後用)：等 hailo-ollama 就緒再送 1 token 請求；不退回 CPU Ollama。
    should_abort (選填，12-24 Mac P250 提醒 3)：等就緒的每一輪、放開 NPU 之前與之後 (送請求之前) 各看一次，回 True 就不送、回 None
    (呼叫端分得出「沒送」和「送了失敗」)。輪流模式閒置保溫用：開頭判斷閒置之後才開始錄音時，4B 不要在錄音中載入。"""
    deadline = time.monotonic() + wait_ready_sec
    while not is_backend_healthy(HAILO_BACKEND, force_refresh=True):
        if should_abort is not None and should_abort():
            return None
        if time.monotonic() > deadline:
            logger.warning("[LLM] hailo-ollama not ready, skip Hailo prewarm")
            return False
        time.sleep(1.0)
    payload = HAILO_BACKEND.build_chat_payload(build_messages("Hello", "Reply with one word."), stream=False, num_predict=1)
    # 12-21 .228：和其他 Hailo 請求一樣先請 STT 子行程放開 NPU。錄完 Whisper 還 hold 著 (閒置 10 s 才放) 時閒置保溫就送了，
    # 載入 4B 失敗 (HAILO_OUT_OF_PHYSICAL_DEVICES)，之後 hailo-ollama 每個請求都回「LLM not loaded」，要等下一場開錄重啟才好。
    if should_abort is not None and should_abort():   # 第一次就就緒時上面的迴圈不跑：放開 NPU 前也看一次 (剛開錄時別先把 Whisper 放掉)
        return None
    _free_npu_for_llm()
    if should_abort is not None and should_abort():   # 放開 NPU 可能要等 STT 鎖，這段時間也可能開始錄音
        return None
    try:
        with _hailo_activity(True):
            resp = requests.post(HAILO_BACKEND.chat_url, json=payload, timeout=timeout)
        if resp.status_code != 200:
            # 12-21：.228 閒置保溫偶爾 0.0 s 就失敗、hailo-ollama 也沒留錯誤訊息；把回應碼與內容記下來才查得到原因
            text = getattr(resp, "text", "") or ""
            body = text[:200].replace("\n", " ")
            logger.warning(f"[LLM] Hailo prewarm HTTP {resp.status_code}: {body}")
            print(f"[LLM] Hailo prewarm HTTP {resp.status_code}: {body}", flush=True)
            _http_error(HAILO_BACKEND, resp.status_code, text)   # 「LLM not loaded」→ 背景重置 (npu_share.heal_not_loaded，有間隔限制)
        return resp.status_code == 200
    except requests.RequestException as e:
        logger.warning(f"[LLM] Hailo prewarm failed: {e}")
        return False


# ------------------------------------------------------------------ async (httpx)

async def achat_complete(
    prompt: str,
    system: Optional[str] = None,
    temperature: float = 0.2,
    num_predict: int = 200,
    timeout: float = 60.0,
    hailo_keep_alive: Optional[int] = None,
    hailo_retries: int = 0,
) -> Tuple[str, LLMBackend]:
    """hailo_retries：Hailo 失敗時先等 3 s 重試幾次再換下一個後端 (hailo-ollama 偶發 500 後通常重載即恢復)。"""
    last_err: Optional[Exception] = None
    messages = build_messages(prompt, system)
    # 健康檢查是同步的 requests.get (最長 1.5 s)：放到執行緒，不卡住 event loop (S17)
    for backend in await asyncio.to_thread(backends_in_order):
        if backend.is_hailo:
            await asyncio.to_thread(_free_npu_for_llm)
        payload = backend.build_chat_payload(messages, stream=False, temperature=temperature, num_predict=num_predict, hailo_keep_alive=hailo_keep_alive)
        for attempt in range(1 + (hailo_retries if backend.is_hailo else 0)):
            try:
                async with _hailo_activity(backend.is_hailo, backend.name), httpx.AsyncClient(timeout=timeout) as client:
                    resp = await client.post(backend.chat_url, json=payload)
                    if resp.status_code != 200:
                        raise _http_error(backend, resp.status_code, resp.text)
                    # 和 chat_complete 一樣經過 _check_chunk (N4：{"error"} 原本回空字串當成功、非物件 JSON 拋 AttributeError)
                    return extract_token(_check_chunk(resp.json(), backend)).strip(), backend
            except (httpx.HTTPError, ValueError, LLMError) as e:
                last_err = e
                logger.warning(f"[LLM] {backend.label} failed (attempt {attempt + 1}): {_describe(e)}")
                if backend.is_hailo and attempt < hailo_retries:
                    await asyncio.sleep(3.0)
        logger.warning(f"[LLM] {backend.label} failed, trying next backend: {_describe(last_err)}")
    raise LLMError(f"all LLM backends failed: {_describe(last_err)}")


async def aiter_chat_stream(
    prompt: str,
    system: Optional[str] = None,
    temperature: float = 0.2,
    num_predict: int = 200,
    timeout: float = 90.0,
    hailo_keep_alive: Optional[int] = None,
    hailo_retries: int = 0,
    hailo_retry_wait: float = 5.0,
    hailo_only: bool = False,
    cpu_first: bool = False,
    cpu_keep_alive: int = 0,
    cpu_only: bool = False,
    cpu_threads: Optional[int] = None,
) -> AsyncIterator[Tuple[str, bool, LLMBackend]]:
    """hailo_retries：Hailo 在第一個 token 前就失敗時，先等 hailo_retry_wait 秒重試幾次，再換下一個後端。
    2026-11-02 228 容錯測試：長會議整理途中重啟 hailo-ollama，原本立刻改用 CPU Ollama (qwen2.5:3b)，
    那一段要 81 s (Hailo 約 35 s)，RAM 峰值 3.9 GB；hailo-ollama 重啟到能回應約需 10 s。
    hailo_only：只用 Hailo、不退回 CPU (錄音中禁止 CPU 推論，見 CLAUDE.md；錄音中預先整理用)。
    cpu_first：CPU Ollama 優先 (cpu_first_backends)；呼叫端要在錄音開始時中止串流 (關閉串流 Ollama 就停止生成)。
    cpu_only：只用 CPU Ollama、不退回 Hailo (輪流模式 Whisper 錄音中 NPU 是 Whisper 的，送 Hailo 會把 LLM 載回 NPU)。"""
    last_err: Optional[Exception] = None
    messages = build_messages(prompt, system)
    # 健康檢查是同步的 requests.get (最長 1.5 s，快取 20 s 過期就重探)：放到執行緒，不卡住 event loop (S17)
    if cpu_only:
        order = [CPU_BACKEND, CPU_FALLBACK_BACKEND]
    else:
        order = [HAILO_BACKEND] if hailo_only else await asyncio.to_thread(cpu_first_backends if cpu_first else backends_in_order)
    for backend in order:
        attempts = 1 + (hailo_retries if backend.is_hailo else 0)
        for attempt in range(attempts):
            if backend.is_hailo:
                await asyncio.to_thread(_free_npu_for_llm)
            payload = backend.build_chat_payload(messages, stream=True, temperature=temperature, num_predict=num_predict,
                                                 hailo_keep_alive=hailo_keep_alive, cpu_keep_alive=cpu_keep_alive,
                                                 cpu_threads=cpu_threads)
            emitted = False
            try:
                async with _hailo_activity(backend.is_hailo, backend.name), httpx.AsyncClient(timeout=timeout) as client:
                    async with client.stream("POST", backend.chat_url, json=payload) as resp:
                        if resp.status_code != 200:
                            body = await resp.aread()
                            raise _http_error(backend, resp.status_code, body)
                        async for line in resp.aiter_lines():
                            line = line.strip()
                            if not line:
                                continue
                            chunk = _check_chunk(json.loads(line), backend)
                            tok = extract_token(chunk)
                            done = bool(chunk.get("done", False))
                            if tok:
                                emitted = True
                            yield tok, done, backend
                            if done:
                                return
                        # 正常寫完、寫到 num_predict 上限最後都有 done (.228 hailo-ollama 12-25 實測)：沒有就是服務中途關掉連線，不當成寫完 (Mac P264 中1)
                        raise httpx.RemoteProtocolError("串流沒有結束記號就斷了")
            except (httpx.HTTPError, ValueError, LLMError) as e:
                last_err = e
                if emitted:
                    raise LLMError(f"{backend.label} stream interrupted: {e}") from e
                if attempt + 1 < attempts:
                    logger.warning(f"[LLM] {backend.label} stream failed before first token (attempt {attempt + 1}), retrying in {hailo_retry_wait:.0f}s: {e}")
                    await asyncio.sleep(hailo_retry_wait)
                    continue
                logger.warning(f"[LLM] {backend.label} stream failed before first token, trying next backend: {e}")
    raise LLMError(f"all LLM backends failed: {_describe(last_err)}")
