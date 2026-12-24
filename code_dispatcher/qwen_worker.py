# -*- coding: utf-8 -*-
"""
qwen_worker.py — Qwen3-ASR (0.6B／1.7B) 在 CPU 上做語音辨識（2026-12-07 Andrew：即時稿、高精度稿都要能選 Qwen3-ASR）。

執行環境：antirez/qwen-asr（純 C、MIT、NEON＋OpenBLAS，直接 mmap 官方 safetensors）＋本專案的常駐程式
tools/qwen_asr/qwen_asr_serve.c（模型載入一次，一行一個請求）；安裝見 tools/qwen_asr/setup_qwenasr.sh。
  - 12-07 .229 實測（2 執行緒、綁 CPU 2、3；4 執行緒沒有更快，溫度多 12 °C）：
      0.6B  耗時／音檔長 0.83–0.95，中文 10 分 cer_num 2.67%、英文 WER 1.12%、日文 5.38%。
            照即時切片 (4–9.5 s) 一片一片送：落後中位 7.0 s、最大 8.8 s、不累積，cer_num 2.57%。內建 --stream 只有 0.17 倍即時，不用。
      1.7B  耗時／音檔長 1.83–2.06（比即時慢，當即時稿會越錄越落後），中文 10 分 2.01%、英文 WER 0.37%、日文 3.54%。
  - CPU：常駐程式綁 CPU 2、3、nice 10、2 執行緒（同 sv_worker；錄音的 ffmpeg 與 PipeWire／bluetoothd 在 CPU 0、1）。
  - 不用 NPU：輪流 NPU 模式下選它當即時稿，LLM 整場留在 NPU（同 SenseVoice）。
  - 沒有逐字時間：高精度稿用 sv_lang_guard.pseudo_tokens 把字平均分在切片裡（同 Whisper 即時稿文字的做法）。
  - 閒置 IDLE_EXIT_SEC 秒自動結束（釋放模型記憶體）；會議錄完主行程也會叫它結束。
  - 沒人講話的片：自動偵測語言時模型輸出空字串；指定語言時會硬吐一句（12-07 .229 0.6B：全零／白噪／粉紅噪／嗡聲 6–9 s，
    中文「嗯。」、粵語「係。」、英文「The.」、法文「Je suis un homme.」、馬來文「Kita boleh buat apa pun yang kita inginkan.」，
    長度不同吐的也不同，沒辦法用固定字串擋）→ 指定語言而 Silero VAD 找不到語音的片改用自動偵測送（no_speech）。
    不是直接跳過：VAD 會漏掉很小聲的真話，交給模型自己判斷才不會掉字。
協定見 qwen_asr_serve.c：啟動「READY<TAB>毫秒」；請求「WAV 路徑<TAB>語言」→「OK<TAB>毫秒<TAB>文字」／「ERR<TAB>原因」。
"""

import json
import os
import queue
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import wave
from typing import Any, Dict, List, Optional

QWEN_DIR = os.environ.get("PI5_QWEN_ASR_DIR", "/home/pi/qwen-asr")
SERVE_BIN = "qwen_asr_serve"
MODELS = {"qwen06": "qwen3-asr-0.6b", "qwen17": "qwen3-asr-1.7b"}
NAMES = {"qwen06": "Qwen3-ASR-0.6B", "qwen17": "Qwen3-ASR-1.7B"}
ENGINES = tuple(MODELS)
THREADS = int(os.environ.get("PI5_QWEN_ASR_THREADS", "2"))
CPUS = os.environ.get("PI5_QWEN_ASR_CPUS", "2,3")
NICE = 10
IDLE_EXIT_SEC = float(os.environ.get("PI5_QWEN_ASR_IDLE_EXIT_SEC", "120"))
LOAD_TIMEOUT_S = 300.0      # 1.7B 4.4 GB，剛開機檔案不在記憶體時要從硬碟讀
# 一片最久等多久：60 s＋音檔長度 × 6（1.7B 約 2 倍即時，留餘裕給剛載入時的讀檔）
SLICE_TIMEOUT_BASE_S = 60.0
SLICE_TIMEOUT_PER_AUDIO_S = 6.0
# 語音語系 (asr_language) → qwen_asr --list-languages 的名稱；auto＝不指定 (模型自己判斷)
LANG_NAMES = {"zh": "Chinese", "yue": "Cantonese", "en": "English", "ja": "Japanese", "ko": "Korean",
              "fr": "French", "es": "Spanish", "pt": "Portuguese", "it": "Italian", "de": "German", "ms": "Malay", "ar": "Arabic"}
LIVE_POST_LABEL = "OpenCC s2twp＋台灣用字修正"


def _log(msg: str) -> None:
    """訊息一律寫 stderr：高精度稿子行程的 stdout 是給主行程讀的 JSON 行 (12-07 .229：載入訊息被主行程當成「unexpected child output」)。"""
    print(msg, file=sys.stderr, flush=True)


def is_qwen(engine: Optional[str]) -> bool:
    return engine in MODELS


def model_dir(engine: str) -> str:
    return os.path.join(QWEN_DIR, MODELS[engine])


_SHARD_RE = re.compile(r"^(.*)-(\d{5})-of-(\d{5})\.safetensors$")
_SAFETENSORS_HEADER_MAX = 64 * 1024 * 1024
_complete_cache: Dict[tuple, Optional[str]] = {}


def safetensors_problem(path: str) -> Optional[str]:
    """safetensors 檔完不完整：檔頭 (前 8 bytes＝JSON 長度，JSON 記每個張量的 data_offsets) 算得出應有的大小，跟實際大小比。
    下載到一半的檔案檔頭是好的、大小不夠。完整回 None，否則回原因。結果依 (路徑, 大小, 修改時間) 快取。"""
    try:
        st = os.stat(path)
    except OSError as e:
        return f"讀不到 {os.path.basename(path)}：{e}"
    key = (path, st.st_size, st.st_mtime_ns)
    if key in _complete_cache:
        return _complete_cache[key]
    problem: Optional[str] = None
    try:
        with open(path, "rb") as f:
            head = f.read(8)
            if len(head) < 8:
                raise ValueError("檔案太短")
            n = struct.unpack("<Q", head)[0]
            if not 0 < n <= _SAFETENSORS_HEADER_MAX:
                raise ValueError(f"檔頭長度不合理 ({n})")
            meta = json.loads(f.read(n))
        end = max((int(v["data_offsets"][1]) for k, v in meta.items() if k != "__metadata__"), default=0)
        want = 8 + n + end
        if st.st_size != want:
            problem = f"{os.path.basename(path)} 不完整（{st.st_size / 1e9:.2f}／{want / 1e9:.2f} GB，還在下載？）"
    except (OSError, ValueError, KeyError, TypeError, IndexError) as e:
        problem = f"{os.path.basename(path)} 不是完整的 safetensors：{e}"
    _complete_cache[key] = problem
    return problem


def check_available(engine: str) -> Optional[str]:
    """這台能不能用這個 Qwen3-ASR 模型；不能用時回原因，可以回 None。
    模型檔要完整 (safetensors_problem)、分片到齊：下載到一半就顯示可選的話，選了會在載入時失敗、那一場退回 Whisper。"""
    if engine not in MODELS:
        return f"不是 Qwen3-ASR 引擎：{engine}"
    serve = os.path.join(QWEN_DIR, SERVE_BIN)
    if not os.path.isfile(serve):
        return f"沒有 {serve}（還沒裝 Qwen3-ASR，見 tools/qwen_asr/setup_qwenasr.sh）"
    mdir = model_dir(engine)
    try:
        names = os.listdir(mdir)
    except OSError:
        return f"沒有模型 {mdir}"
    weights = sorted(n for n in names if n.endswith(".safetensors"))
    if "vocab.json" not in names or not weights:
        return f"模型不完整 {mdir}"
    for n in weights:
        m = _SHARD_RE.match(n)
        if m:   # model-00001-of-00002.safetensors：每一片都要在
            missing = [f"{m.group(1)}-{i:05d}-of-{m.group(3)}.safetensors" for i in range(1, int(m.group(3)) + 1)
                       if f"{m.group(1)}-{i:05d}-of-{m.group(3)}.safetensors" not in names]
            if missing:
                return f"模型不完整 {mdir}（缺 {missing[0]}，還在下載？）"
        problem = safetensors_problem(os.path.join(mdir, n))
        if problem:
            return f"模型不完整：{problem}"
    return None


def language_name(language: str) -> str:
    """語音語系 → 送給常駐程式的語言名稱；auto 或不認得的回空字串 (自動偵測)。"""
    return LANG_NAMES.get(language or "", "")


def label(engine: str, live: bool = True) -> str:
    """網頁「完整逐字稿」區顯示的 ASR 名稱。"""
    return f"{NAMES.get(engine, engine)}（antirez/qwen-asr，CPU {THREADS} 執行緒{'；即時切片' if live else ''}）"


def no_speech(audio: Any) -> bool:
    """Silero VAD（hailo_whisper.engine.speech_seconds，Whisper 路徑同一個）判這一片完全沒有語音。
    VAD 不能用（沒裝 faster-whisper、PI5_WHISPER_VAD=0、出錯）回 False：照指定語言送。"""
    import numpy as np
    try:
        from hailo_whisper.engine import speech_seconds
    except ImportError:
        root = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
        if root not in sys.path:   # repo 裡 hailo_whisper 在上一層（Pi 上部署在同一層），同 sv_lang_guard 的做法
            sys.path.append(root)
        try:
            from hailo_whisper.engine import speech_seconds
        except ImportError as e:
            _log(f"[QwenWorker] VAD unavailable: {e}")
            return False
    arr = np.asarray(audio)
    if arr.dtype.kind in "iu":
        arr = arr.astype(np.float32) / 32768.0
    seconds = speech_seconds(arr)
    return seconds is not None and seconds <= 0.0


def to_pcm16(audio: Any) -> bytes:
    """16 kHz 單聲道音訊 (float −1～1 或 int16) → little-endian int16 位元組。"""
    import numpy as np
    arr = np.asarray(audio)
    if arr.dtype.kind in "iu":
        return arr.astype("<i2", copy=False).tobytes()
    return (np.clip(arr.astype(np.float32, copy=False), -1.0, 1.0) * 32767.0).astype("<i2").tobytes()


def parse_reply(line: str) -> Dict[str, Any]:
    """常駐程式的一行回覆 → {"text", "inference_time_ms"}；ERR 或格式不對 raise RuntimeError。"""
    parts = line.rstrip("\r\n").split("\t", 2)
    if parts[0] == "OK" and len(parts) == 3:
        try:
            ms = int(float(parts[1]))
        except ValueError as e:
            raise RuntimeError(f"qwen worker bad reply: {line[:120]!r}") from e
        return {"text": parts[2].strip(), "inference_time_ms": ms}
    if parts[0] == "ERR":
        raise RuntimeError(parts[1] if len(parts) > 1 else "qwen worker error")
    raise RuntimeError(f"qwen worker bad reply: {line[:120]!r}")


def serve_command(engine: str) -> List[str]:
    """啟動常駐程式的指令：有 taskset／nice 時綁 CPU、降優先權（非 Linux 沒有就照跑）。"""
    cmd = [os.path.join(QWEN_DIR, SERVE_BIN), model_dir(engine), str(THREADS)]
    if CPUS and shutil.which("taskset"):
        cmd = ["taskset", "-c", CPUS] + cmd
    if shutil.which("nice"):
        cmd = ["nice", "-n", str(NICE)] + cmd
    return cmd


class QwenWorker:
    """主行程端代理：一次一段音訊；換模型、常駐程式掛掉或閒置結束後，下一次呼叫自動重啟。"""

    def __init__(self) -> None:
        self._proc: Optional[subprocess.Popen] = None
        self._engine: Optional[str] = None
        self._lines: "queue.Queue[Optional[str]]" = queue.Queue()
        self._lock = threading.Lock()
        self._last_used = 0.0
        tmp_dir = "/dev/shm" if os.path.isdir("/dev/shm") else tempfile.gettempdir()   # 記憶體磁碟，不寫硬碟
        self._wav = os.path.join(tmp_dir, f"qwen_asr_{os.getpid()}_{id(self):x}.wav")

    # ---- 行程管理（呼叫前要拿著 self._lock）

    def _read_lines(self, proc: subprocess.Popen, out: "queue.Queue[Optional[str]]") -> None:
        try:
            for raw in proc.stdout:   # type: ignore[union-attr]
                out.put(raw.decode("utf-8", errors="replace"))
        except (OSError, ValueError) as e:
            _log(f"[QwenWorker] reader: {e}")
        out.put(None)   # EOF：常駐程式結束了

    def _watch_idle(self, proc: subprocess.Popen) -> None:
        while proc.poll() is None:
            time.sleep(5.0)
            with self._lock:
                if self._proc is proc and time.monotonic() - self._last_used > IDLE_EXIT_SEC:
                    _log(f"[QwenWorker] idle {IDLE_EXIT_SEC:.0f} s, exiting {self._engine}")
                    self._stop()
                    return

    def _next_line(self, timeout: float) -> str:
        try:
            line = self._lines.get(timeout=timeout)
        except queue.Empty as e:
            raise TimeoutError(f"no reply in {timeout:.0f} s") from e
        if line is None:
            raise EOFError("qwen_asr_serve exited")
        return line

    def _stop(self) -> None:
        proc, self._proc, self._engine = self._proc, None, None
        if proc is None:
            return
        try:
            if proc.poll() is None and proc.stdin:
                proc.stdin.write(b"\n")   # 空行＝請它結束
                proc.stdin.flush()
            proc.wait(timeout=5)
        except (OSError, ValueError, subprocess.TimeoutExpired):
            try:
                proc.kill()
                proc.wait(timeout=5)
            except (OSError, subprocess.TimeoutExpired) as e:
                _log(f"[QwenWorker] kill: {e}")
        try:
            os.remove(self._wav)
        except FileNotFoundError:
            pass
        except OSError as e:
            _log(f"[QwenWorker] remove {self._wav}: {e}")

    def _ensure(self, engine: str) -> float:
        """這個模型的常駐程式在跑就沿用，否則（換模型也是）重啟並等 READY；回載入毫秒（沿用回 0）。"""
        if self._proc is not None and self._proc.poll() is None and self._engine == engine:
            return 0.0
        self._stop()
        reason = check_available(engine)
        if reason:
            raise RuntimeError(f"Qwen3-ASR 不能用：{reason}")
        self._lines = queue.Queue()
        proc = subprocess.Popen(serve_command(engine), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=None, cwd=QWEN_DIR)
        self._proc, self._engine = proc, engine
        threading.Thread(target=self._read_lines, args=(proc, self._lines), daemon=True, name="qwen-asr-reader").start()
        try:
            line = self._next_line(LOAD_TIMEOUT_S)
        except (EOFError, TimeoutError) as e:
            self._stop()
            raise RuntimeError(f"qwen worker load {engine} failed: {e}") from e
        parts = line.rstrip("\r\n").split("\t")
        if parts[0] != "READY":
            self._stop()
            raise RuntimeError(f"qwen worker load {engine}: unexpected {line[:120]!r}")
        self._last_used = time.monotonic()
        threading.Thread(target=self._watch_idle, args=(proc,), daemon=True, name="qwen-asr-idle").start()
        load_ms = float(parts[1]) if len(parts) > 1 and parts[1].replace(".", "", 1).isdigit() else 0.0
        _log(f"[QwenWorker] {NAMES[engine]} loaded ({load_ms:.0f} ms, pid {proc.pid})")
        return load_ms

    # ---- 對外

    def warm_up(self, engine: str) -> None:
        """錄音一開始先載入模型，第一個切片就不用等。失敗只記 log，切片時會再試。"""
        with self._lock:
            try:
                self._ensure(engine)
            except (RuntimeError, OSError) as e:
                _log(f"[QwenWorker] warm up failed: {e}")

    def transcribe(self, audio: Any, engine: str, language: str = "auto") -> Dict[str, Any]:
        """audio：16 kHz 單聲道 (float32 −1～1 或 int16)；language：語音語系 (auto／zh／yue／en／ja／ko／fr／es／pt／it／de／ms／ar)。
        回傳 {"text" (已轉台灣繁體), "raw_text" (模型原始輸出), "inference_time_ms", "engine", "lang_sent" (實際送的語言名稱，空＝自動)}；
        失敗 raise RuntimeError。指定語言而 VAD 找不到語音的片改用自動偵測送 (見檔頭)。"""
        pcm = to_pcm16(audio)
        lang_name = language_name(language)
        if lang_name and no_speech(audio):
            lang_name = ""
        timeout = SLICE_TIMEOUT_BASE_S + SLICE_TIMEOUT_PER_AUDIO_S * len(pcm) / 2 / 16000.0
        with self._lock:
            try:
                self._ensure(engine)
                with wave.open(self._wav, "wb") as w:
                    w.setnchannels(1)
                    w.setsampwidth(2)
                    w.setframerate(16000)
                    w.writeframes(pcm)
                proc = self._proc
                proc.stdin.write(f"{self._wav}\t{lang_name}\n".encode("utf-8"))   # type: ignore[union-attr]
                proc.stdin.flush()   # type: ignore[union-attr]
                reply = parse_reply(self._next_line(timeout))
            except (EOFError, TimeoutError, OSError, ValueError) as e:
                self._stop()   # 狀態不明 → 結束，下次重啟
                raise RuntimeError(f"qwen worker transcribe failed: {e}") from e
            finally:
                self._last_used = time.monotonic()
        raw = reply["text"]
        if language in ("ja", "ko") or not raw:
            text = raw
        else:   # 指定日文／韓文時不做簡轉繁；自動偵測時 to_taiwan_traditional 依假名判斷 (同 sv_worker)
            from summary_utils import to_taiwan_traditional
            text = to_taiwan_traditional(raw)
        return {"text": text, "raw_text": raw, "inference_time_ms": reply["inference_time_ms"], "engine": engine,
                "lang_sent": lang_name}

    def shutdown(self) -> None:
        """會議錄完／高精度稿做完就結束常駐程式，釋放模型記憶體。"""
        with self._lock:
            self._stop()


qwen_worker = QwenWorker()
