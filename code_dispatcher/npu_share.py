# -*- coding: utf-8 -*-
"""
npu_share.py — Hailo-10H 共用模式 (Whisper 與 hailo-ollama 同時常駐，2026-10-29)。

hailo-ollama (hailo-gen-ai-model-zoo >= 5.3.0) 以環境變數 HAILO_OLLAMA_VDEVICE_GROUP_ID 啟動時，
其他 HailoRT 行程建立 VDevice 時帶相同 group_id 就能共用 NPU。本模組：
  1) 從執行中 hailo-ollama 行程的環境變數判斷是否為共用模式 (唯一設定來源：hailo-ollama 的 systemd drop-in)；
  2) 閒置時若 NPU RAM 異常偏高，執行「群組重置」把裝置記憶體全部收回。

raspi543 實測 (HailoRT 5.3.0、hailo-ollama 0.5.1)：
  - 兩者常駐：約 3.7 GB / 7.2 GB，Whisper 30 輪 + LLM 30 次、同時推論都持平。
  - 群組內任一方釋放記憶體 (LLM 卸載、hailo-ollama 重啟、stt_worker 被 kill) 時，只要另一方還活著，
    那份裝置記憶體就不歸還：LLM 卸載/重啟後殘留約 2.9 GB (最多一份)，再載入 → 約 6.5 GB；
    每次 Whisper 行程被 kill 殘留約 0.4 GB。
  - 群組內所有行程都結束時才全部歸還 → 重置 = 先結束 stt_worker 子行程，再重啟 hailo-ollama (實測 6470 → 302 MB)。
所以共用模式下 LLM 一律常駐 (不送 keep_alive=0)，並由 NPU 遙測在閒置時檢查、必要時重置。

環境變數：
  PI5_NPU_SHARE=0                 強制停用共用模式 (退回獨占模式：STT 與 LLM 輪流使用 NPU)
  PI5_HAILO_SHARED_KEEP_ALIVE     共用模式下 hailo-ollama 的 keep_alive 秒數 (預設 604800 = 7 天)
  PI5_NPU_SHARED_RESET_MB         閒置時 NPU RAM 超過此值 (MB) 就重置 (預設 4500；兩者常駐的正常值約 3700，
                                  超過代表有殘留：LLM 卸載約 2.9 GB、每次 STT 子行程結束約 0.4 GB)
"""

import logging
import os
import re
import subprocess
import threading
import time
from typing import Any, Callable, Dict, Optional

logger = logging.getLogger("Pi5NpuShare")

GROUP_ENV = "HAILO_OLLAMA_VDEVICE_GROUP_ID"
SHARED_KEEP_ALIVE = int(os.environ.get("PI5_HAILO_SHARED_KEEP_ALIVE", str(7 * 24 * 3600)))
RESET_MB = int(os.environ.get("PI5_NPU_SHARED_RESET_MB", "4500"))
RESET_MIN_INTERVAL_SEC = 600.0
LLM_IDLE_SEC = 30.0
HAILO_OLLAMA_SERVICE = "hailo-ollama.service"

_GROUP_TTL_SEC = 30.0
_group_cache: Dict[str, Any] = {"time": 0.0, "value": None}
_group_lock = threading.Lock()


def _scan_hailo_ollama_group(proc_root: str = "/proc") -> Optional[str]:
    """回傳執行中 hailo-ollama 行程的 HAILO_OLLAMA_VDEVICE_GROUP_ID；沒有行程或沒設定時回傳 None。"""
    try:
        pids = [p for p in os.listdir(proc_root) if p.isdigit()]
    except OSError:
        return None
    key = (GROUP_ENV + "=").encode()
    for pid in pids:
        try:
            with open(os.path.join(proc_root, pid, "comm"), "rb") as f:
                if f.read().strip() != b"hailo-ollama":
                    continue
            with open(os.path.join(proc_root, pid, "environ"), "rb") as f:
                env = f.read().split(b"\0")
        except OSError:
            continue
        for kv in env:
            if kv.startswith(key):
                value = kv[len(key):].decode("utf-8", "replace").strip()
                return value or None
        return None
    return None


def shared_group(force_refresh: bool = False) -> Optional[str]:
    """共用模式時回傳 VDevice group_id，否則 None (結果快取 30 秒)。"""
    if os.environ.get("PI5_NPU_SHARE", "1").strip() == "0":
        return None
    now = time.monotonic()
    with _group_lock:
        if force_refresh or now - _group_cache["time"] > _GROUP_TTL_SEC:
            _group_cache["value"] = _scan_hailo_ollama_group()
            _group_cache["time"] = now
        return _group_cache["value"]


def npu_models() -> Dict[str, Any]:
    """網頁標示用：NPU 上是哪個 Whisper、哪個 LLM，共用還是輪流 (12-02 Andrew「在 web 上都要標清是那一種」)。
    輪流 (alternate)＝hailo-ollama 沒帶 VDEVICE_GROUP_ID (tools/hailo550/switch.sh npu alt)：錄音中 Whisper 獨占 NPU，
    錄完放開 Whisper 才載入 LLM；錄音中不即時翻譯、不預先整理。llm_live 是選項 B 錄音中的模型 (只有共用模式會用)。"""
    import llm_backend
    hef = os.environ.get("PI5_WHISPER_HEF", "").strip()
    shared = bool(shared_group())
    return {"mode": "shared" if shared else "alternate",
            "whisper": os.path.splitext(os.path.basename(hef))[0] if hef else "Whisper",
            "llm": llm_backend.HAILO_MODEL,
            "llm_live": (llm_backend.HAILO_MODEL_LIVE or None) if shared else None,
            # 即時翻譯引擎 (12-04 demo)：llm＝Hailo LLM 翻譯 (輪流模式錄音中不能用)；whisper＝錄音中的 Whisper 兼做翻譯 (只翻成英文)
            "live_translate_engine": os.environ.get("PI5_LIVE_TRANSLATE_ENGINE", "llm").strip().lower() or "llm"}


def parse_ram_used_mb(ram_usage: Any) -> Optional[int]:
    """hailortcli monitor 的 RAM 欄位 (例如 '3661/7221' 或 '3661 / 7221 MB') → 已用 MB。"""
    if ram_usage is None:
        return None
    m = re.match(r"\s*(\d+)", str(ram_usage))
    return int(m.group(1)) if m else None


# --------------------------------------------------------------------------- 群組重置

_reset_lock = threading.Lock()
_reset_state: Dict[str, Any] = {"running": False, "last_time": 0.0, "last": None}


def reset_status() -> Optional[Dict[str, Any]]:
    return _reset_state["last"]


def _restart_hailo_ollama() -> None:
    subprocess.run(["sudo", "-n", "systemctl", "restart", HAILO_OLLAMA_SERVICE], check=True, timeout=90,
                   stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)


def reset_group(reason: str, prewarm: Optional[Callable[[], Any]] = None) -> bool:
    """先結束 stt_worker 子行程 (期間 STT 呼叫會排隊等候)，再重啟 hailo-ollama，最後重新載入 LLM。"""
    from stt_worker import stt_worker
    t0 = time.time()
    ok, err = True, None
    print(f"[NpuShare] 群組重置開始：{reason}", flush=True)
    try:
        with stt_worker.paused():
            _restart_hailo_ollama()
            for _ in range(30):                      # 等新的 hailo-ollama 行程出現，STT 子行程才會以共用模式重開
                if shared_group(force_refresh=True):
                    break
                time.sleep(0.5)
    except Exception as e:
        ok, err = False, f"{type(e).__name__}: {e}"
    if ok and prewarm is not None:
        try:
            prewarm()
        except Exception as e:
            logger.warning(f"[NpuShare] prewarm after reset failed: {e}")
    _reset_state["last"] = {"time": round(t0, 1), "reason": reason, "ok": ok, "error": err,
                            "duration_s": round(time.time() - t0, 1)}
    print(f"[NpuShare] 群組重置{'完成' if ok else '失敗'} ({time.time() - t0:.1f} s){'' if ok else ' ' + str(err)}", flush=True)
    return ok


def reset_now(reason: str, prewarm: Optional[Callable[[], Any]] = None) -> bool:
    """馬上重置 (不看 RAM 門檻、不看間隔)，和 maybe_reset 共用「正在重置」旗標，已有重置在跑就不重複 (回傳 False)。
    換 Hailo 模型用 (meeting_minutes._swap_hailo_model)。"""
    with _reset_lock:
        if _reset_state["running"]:
            return False
        _reset_state["running"] = True
        _reset_state["last_time"] = time.monotonic()
    try:
        return reset_group(reason, prewarm)
    finally:
        _reset_state["running"] = False


_llm_released_at = [0.0]   # 輪流模式錄音開始重啟 hailo-ollama 卸 LLM 的時間 (time.monotonic)


def alternate_llm_resident(margin_s: float = 120.0) -> bool:
    """輪流模式：LLM 現在應該還在 NPU 上 —— 這個服務用過 Hailo LLM、之後沒有被錄音開始卸掉 (release_llm_for_recording)、
    閒置還沒超過 keep_alive (hailo-ollama 會自己卸；留 margin_s 餘裕)。用來決定錄音中能不能預先整理 (不在 NPU 上就不做，
    免得錄音中載入 4B)。keep_alive 是 0 (用完即卸) 或從沒用過時 False。"""
    import llm_backend
    idle = llm_backend.hailo_idle_seconds()
    if idle is None or llm_backend.HAILO_KEEP_ALIVE <= 0:
        return False
    last = time.monotonic() - idle
    return last > _llm_released_at[0] and idle < llm_backend.HAILO_KEEP_ALIVE - margin_s


# 輪流模式閒置保溫 (12-06)：下一場只用 SenseVoice (語系固定) 時，閒置也讓 LLM 留在 NPU 上——LLM 不在 (服務剛啟動、
# 用完超過 keep_alive 被 hailo-ollama 卸掉) 就先載入，快到 keep_alive 就送 1 token 續命。原本這種時候第一場會議錄音中不預先整理、
# 錄完還要載入 4B (約 70 s)，網頁卻標「常駐 NPU，錄完不必重新載入」。下一場會用到 Whisper 時不做 (錄音開始反正要卸，
# 剛載到一半就錄音要多等約 1 分鐘，4ad591d)。PI5_ALT_KEEP_LLM_WARM=0／false／off／no 關。
ALT_KEEP_LLM_WARM = os.environ.get("PI5_ALT_KEEP_LLM_WARM", "1").strip().lower() not in ("0", "false", "off", "no")
ALT_WARM_CHECK_S = 60.0      # 多久看一次
ALT_WARM_MARGIN_S = 300.0    # 離 keep_alive 到期剩這麼多秒就續命 (至少比 ALT_WARM_CHECK_S 大)
ALT_WARM_FAIL_BACKOFF_S = 600.0


def alt_llm_warm_needed(next_sensevoice_only: bool, npu_busy: bool) -> bool:
    """輪流模式閒置保溫：現在要不要送請求讓 LLM 載入／續命。下一場只用 SenseVoice、NPU 閒著 (沒錄音、沒在整理)、
    LLM 不在 NPU 上或 ALT_WARM_MARGIN_S 內會被卸掉時 True。共用模式、keep_alive 0 (用完即卸) 時一律 False。"""
    import llm_backend
    if not ALT_KEEP_LLM_WARM or not next_sensevoice_only or npu_busy or llm_backend.HAILO_KEEP_ALIVE <= 0:
        return False
    if shared_group():
        return False
    return not alternate_llm_resident(margin_s=ALT_WARM_MARGIN_S)


def alt_llm_refresh_while_recording(sensevoice_only: bool) -> bool:
    """輪流模式錄音中續命 (12-06)：只用 SenseVoice 的錄音 LLM 不會被卸，但錄音中沒有 LLM 請求時 (英文預設不預先整理)，
    閒置超過 keep_alive 會被 hailo-ollama 卸掉，錄完要重新載入 (.228 英文 30 分：錄完第一段多約 70 s)。
    LLM 還在 NPU 上、ALT_WARM_MARGIN_S 內會到期時 True。錄音中只續命不載入：已經不在 (被錄音開始卸掉、早就到期) 一律 False。
    送之前再問 hailo-ollama (/api/ps) 是不是真的還在：服務自己記的閒置時間不知道別的行程卸過模型 (12-06 .228 錄音中續命
    實際載入 67.6 s)。不在就不送，並記成已卸掉 (錄音中預先整理也停、錄完照「要先載入」估時間)；問不到也不送。"""
    import llm_backend
    if not ALT_KEEP_LLM_WARM or not sensevoice_only or llm_backend.HAILO_KEEP_ALIVE <= 0:
        return False
    if shared_group():
        return False
    if not alternate_llm_resident(margin_s=ALT_WARM_CHECK_S) or alternate_llm_resident(margin_s=ALT_WARM_MARGIN_S):
        return False
    loaded = llm_backend.hailo_model_loaded()
    if loaded is False:
        _llm_released_at[0] = time.monotonic()
        print(f"[NpuShare] 輪流模式錄音中續命不送：{llm_backend.hailo_model()} 已不在 NPU 上 (hailo-ollama /api/ps)", flush=True)
    return loaded is True


# 閒置保溫這次是「載入」不是「續命」(請求超過這麼多秒；續命約 1.6 s、載入 4B 33–109 s)：4B HEF (5.66 GB) 讀進來會把
# Whisper HEF 擠出頁快取，下一場改用 Whisper 時載入變慢 (12-06 .228 閒置保溫載入後 14.0 s；在快取約 5 s)
ALT_WARM_LOADED_S = 15.0


def prefetch_after_warm_load(seconds: float, recording: Optional[Callable[[], bool]] = None) -> bool:
    """輪流模式閒置保溫花了 seconds 秒：是載入 (> ALT_WARM_LOADED_S) 就把 Whisper HEF 讀回頁快取 (同「紀要寫完」)。回傳是否開始讀。"""
    if seconds <= ALT_WARM_LOADED_S:
        return False
    return prefetch_whisper_hef("閒置保溫載入", recording)


def release_llm_for_recording(reason: str = "錄音開始") -> bool:
    """輪流模式 (hailo-ollama 不在群組，switch.sh npu alt)：錄音開始時卸掉可能還常駐的 LLM，Whisper 才開得了 NPU (12-02)。
    輪流模式下 LLM 用完會留著 (PI5_HAILO_KEEP_ALIVE，switch.sh npu alt 設 1800 s)：會後翻譯／潤稿這類連續請求才不會
    每次重載 4B (約 70 s)。卸法＝重啟 hailo-ollama (沒有群組就沒有裝置記憶體殘留的問題)。
    共用模式、keep_alive 是 0 (用完即卸)、或正在重置時不做。回傳是否重啟。"""
    import llm_backend
    if shared_group(force_refresh=True) or llm_backend.HAILO_KEEP_ALIVE <= 0:
        return False
    with _reset_lock:
        if _reset_state["running"]:
            return False
        _reset_state["running"] = True
    t0 = time.time()
    try:
        # 重啟期間擋住 STT (同 reset_group)：hailo-ollama 正在載入 4B 時停下來要約 1 分鐘 (12-02 .228 56.8 s)，
        # 這段時間 Whisper 開 NPU 會 HAILO_OUT_OF_PHYSICAL_DEVICES；擋住讓切片排隊等，不要失敗或退回 CPU。
        from stt_worker import stt_worker
        with stt_worker.paused():
            _restart_hailo_ollama()
        _llm_released_at[0] = time.monotonic()
        print(f"[NpuShare] 輪流模式：{reason}，卸掉常駐的 LLM (重啟 hailo-ollama {time.time() - t0:.1f} s)", flush=True)
        return True
    except Exception as e:
        logger.warning(f"[NpuShare] 錄音開始卸 LLM 失敗 (Whisper 可能開不了 NPU)：{type(e).__name__}: {e}")
        return False
    finally:
        _reset_state["running"] = False


# 網頁設定改成下一場會用到 Whisper 時先卸 LLM (12-07)：原本按下錄音才卸 (重啟 hailo-ollama 約 6 s；開機後閒置保溫正在載入 4B 時
# 停不下來要 53 s，12-07 .228 wh30 F 首段推論時差 60.2 s)，第一句即時稿跟著等。改設定時就在背景卸，按錄音時 NPU 已經空了
# (沒載入時錄音開始重啟只要 0.5–1 s)。閒置保溫的請求正在跑 (_warm_inflight) 時直接卸 (下一場用 Whisper 本來就用不到)；
# 其他情況 LLM 要在 NPU 上、而且這個服務 ALT_RELEASE_MIN_IDLE_S 秒內沒用過 (會後翻譯／潤稿／重新整理紀要) 才卸。
# PI5_ALT_RELEASE_ON_WHISPER_SETTING=0／false／off／no 關 (照舊錄音開始才卸)。
ALT_RELEASE_ON_SETTING = os.environ.get("PI5_ALT_RELEASE_ON_WHISPER_SETTING", "1").strip().lower() not in ("0", "false", "off", "no")
ALT_RELEASE_MIN_IDLE_S = 60.0
_warm_inflight = threading.Event()
_warm_last_done = [0.0]   # 上一次閒置保溫請求結束的 time.monotonic()：保溫自己的 1 token 不算「剛用過 LLM」


def release_llm_for_next_whisper(next_sensevoice_only: bool, npu_busy: bool) -> bool:
    """輪流模式、網頁設定剛改：下一場會用到 Whisper (不是只用 SenseVoice)、NPU 沒在忙時先卸 LLM，卸完把 Whisper HEF 讀回頁快取。
    回傳是否卸了。"""
    import llm_backend
    if not ALT_RELEASE_ON_SETTING or next_sensevoice_only or npu_busy:
        return False
    if shared_group() or llm_backend.HAILO_KEEP_ALIVE <= 0:
        return False
    if not _warm_inflight.is_set():
        idle = llm_backend.hailo_idle_seconds()
        since_warm = time.monotonic() - _warm_last_done[0] if _warm_last_done[0] else None
        last_was_warm = idle is not None and since_warm is not None and abs(since_warm - idle) < 2.0
        if idle is not None and idle < ALT_RELEASE_MIN_IDLE_S and not last_was_warm:   # 會後翻譯／潤稿剛用過或正在用
            return False
        if llm_backend.hailo_model_loaded() is False:            # 本來就不在 NPU 上
            return False
    if not release_llm_for_recording("網頁改成下一場用 Whisper"):
        return False
    prefetch_whisper_hef("網頁改成 Whisper")
    return True


HEAL_MIN_INTERVAL_SEC = float(os.environ.get("PI5_NPU_HEAL_MIN_INTERVAL", "300"))

# 輪流模式錄音開始載入 Whisper-Medium (1.43 GB HEF)：.228 (8 GB 主機) 4B 載入 (5.66 GB HEF) 後 Whisper HEF 只剩 23–26% 在頁快取，
# 載入要 19.2–19.9 s、首段即時稿 24 s；先讀進頁快取 (15.5 s) 後載入 6.0 s、首段即時稿 10.3 s (12-05 alt_warm_e2e)。
# 12-04 00:23–07:18 載入 5.1–5.3 s 就是剛好還在快取。PI5_WHISPER_HEF_PREFETCH=0／false／off／no 關。
WHISPER_HEF_PREFETCH = os.environ.get("PI5_WHISPER_HEF_PREFETCH", "1").strip().lower() not in ("0", "false", "off", "no")
_PREFETCH_CHUNK = 8 << 20
_prefetch_lock = threading.Lock()
_prefetch_running = [False]


def prefetch_whisper_hef(reason: str, recording: Optional[Callable[[], bool]] = None, background: bool = True) -> bool:
    """輪流模式：把 Whisper HEF (PI5_WHISPER_HEF) 讀進頁快取，下一場錄音開始載入 Whisper 才快。
    共用模式 (Whisper 常駐)、沒設 HEF、檔案不在、關掉、已經在讀時不做；recording() 為真 (開始錄音) 就停，錄音中不多讀 SD。
    只佔頁快取 (記憶體不夠時核心會收回)。回傳是否開始讀。"""
    hef = os.environ.get("PI5_WHISPER_HEF", "").strip()
    if not WHISPER_HEF_PREFETCH or not hef or not os.path.isfile(hef) or shared_group():
        return False
    with _prefetch_lock:
        if _prefetch_running[0]:
            return False
        _prefetch_running[0] = True

    def run() -> None:
        t0, total, stopped = time.time(), 0, False
        try:
            buf = bytearray(_PREFETCH_CHUNK)
            with open(hef, "rb", buffering=0) as f:
                while True:
                    if recording is not None and recording():
                        stopped = True
                        break
                    n = f.readinto(buf)
                    if not n:
                        break
                    total += n
            note = "，開始錄音就停" if stopped else ""
            print(f"[NpuShare] {reason}：Whisper HEF 讀進頁快取 {total / 1e9:.2f} GB ({time.time() - t0:.1f} s{note})", flush=True)
        except OSError as e:
            logger.warning(f"[NpuShare] Whisper HEF 讀進頁快取失敗 (下一場錄音載入 Whisper 會比較慢)：{e}")
        finally:
            with _prefetch_lock:
                _prefetch_running[0] = False

    if background:
        threading.Thread(target=run, daemon=True, name="whisper-hef-prefetch").start()
    else:
        run()
    return True


def heal_not_loaded(reason: str, prewarm: Optional[Callable[[], Any]] = None) -> bool:
    """hailo-ollama 回「LLM not loaded」(模型載入失敗後就一直這樣，要重啟 hailo-ollama 才好；12-02 .228 兩次) 時在背景重置群組。
    和其他重置共用旗標；HEAL_MIN_INTERVAL_SEC 內重置過就不再做 (避免一直重啟)。回傳是否啟動。"""
    with _reset_lock:
        now = time.monotonic()
        if _reset_state["running"] or (_reset_state["last_time"] and now - _reset_state["last_time"] < HEAL_MIN_INTERVAL_SEC):
            return False
        _reset_state["running"] = True
        _reset_state["last_time"] = now

    def run() -> None:
        try:
            reset_group(reason, prewarm)
        finally:
            _reset_state["running"] = False

    threading.Thread(target=run, daemon=True, name="npu-heal").start()
    return True


def maybe_reset(ram_used_mb: Optional[int], npu_busy: bool, llm_idle_sec: Optional[float],
                prewarm: Optional[Callable[[], Any]] = None, background: bool = True) -> bool:
    """NPU 遙測在閒置時呼叫：共用模式且 NPU RAM >= RESET_MB 時啟動群組重置 (10 分鐘內最多一次)。回傳是否啟動。"""
    if ram_used_mb is None or ram_used_mb < RESET_MB or npu_busy:
        return False
    if llm_idle_sec is not None and llm_idle_sec < LLM_IDLE_SEC:
        return False
    if not shared_group():
        return False
    with _reset_lock:
        now = time.monotonic()
        if _reset_state["running"] or (_reset_state["last_time"] and now - _reset_state["last_time"] < RESET_MIN_INTERVAL_SEC):
            return False
        _reset_state["running"] = True
        _reset_state["last_time"] = now

    def run() -> None:
        try:
            reset_group(f"閒置時 NPU RAM {ram_used_mb} MB >= {RESET_MB} MB", prewarm)
        finally:
            _reset_state["running"] = False

    if background:
        threading.Thread(target=run, daemon=True, name="npu-group-reset").start()
    else:
        run()
    return True


def is_resetting() -> bool:
    return bool(_reset_state["running"])
