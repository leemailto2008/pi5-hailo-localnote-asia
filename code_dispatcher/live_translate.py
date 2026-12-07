# -*- coding: utf-8 -*-
"""
live_translate.py — 錄音中的即時翻譯（2026-11-20，使用者決定做）。

做法：SenseVoice（或 Whisper）即時稿每出一段，就排進這裡；背景工作把還沒翻的段落依序合成一次請求，
用網頁翻譯同一套逐行翻譯 (transcript_translate._translate_flat：數字保護、已是目標語言的照抄、對不上的單獨重翻)。
只用 Hailo (錄音中禁止 CPU 推論，CLAUDE.md 重點一)；和錄音中預先整理紀要都送 hailo-ollama，由它依序排隊，兩者輪流用 NPU。
翻譯落後時下一次請求自動多帶幾段 (最多 BATCH_CHARS 字)，追得上。

目標語言 (網頁選，下一場錄音生效，存在 DATA_DIR/live_translate.json)：
  auto = 外語翻中文、中文翻英文 (同網頁「翻譯」的預設)；en／zh = 一律翻成英文／中文；off = 不翻。
不用兩個 Whisper：11-19 實測 Hailo Whisper 的 TRANSLATE 只能翻成英文，GS3 中文 16 片有 3 片卡在重複迴圈、數字翻錯 (BIG_CHANGE_STATUS #57)。
"""

import asyncio
import json
import logging
import os
import re
import time
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple

from config import DATA_DIR
from summary_utils import simplified_chars_to_traditional
import transcript_translate as tt

logger = logging.getLogger(__name__)

LIVE_TR_CHOICES = ("off", "auto", "en", "zh")
LIVE_TR_DEFAULT = os.environ.get("PI5_LIVE_TRANSLATE_DEFAULT", "auto")   # 2026-11-20 使用者確認預設：外語翻中文、中文翻英文
LIVE_TR_PATH = os.path.join(DATA_DIR, "live_translate.json")
BATCH_CHARS = 120     # 一次請求的原文字數上限 (跟得上時)
# 落後時一次最多帶幾字：每次請求 NPU 都要在 Whisper 與 LLM 之間切換，外語一段就約 120 字，只帶一段時翻譯追不上
# (11-20 德文 6 分：52 段 30 次請求、只翻 30 段、延遲 p50 136 s)
# 即時稿不用 NPU (SenseVoice、中英文會議)：480 字 (11-20 SenseVoice 30 分 p50 20.3 s、紀要 58.7 s；240 字時 23.4 s、72 s)
BATCH_MAX_CHARS = 480
# 即時稿也用 NPU (Hailo Whisper／外語比對)：480 字一次生成約 1 分鐘，期間 Whisper 只能排隊 (德文尾端 21.3 s)，改 240
BATCH_MAX_CHARS_NPU = 240
_CJK_RE = re.compile(r"[一-鿿]")
_LATIN_RE = re.compile(r"[A-Za-z]")


# 即時翻譯開著時錄音中要不要照常預先整理紀要 (2026-11-21 做成選項，預設 True＝維持原本做法；使用者週一決定)：
# 中文 30 分 (.228 W7)：不預先整理時即時翻譯 p50 11.6 s、p90 29.3 s，錄音後紀要 141 s；預先整理時 26.0／64.9 s、紀要 66 s。
# 語速快的 podcast (W8) 不預先整理也追不上 (p50 57 s)，紀要卻從 43 s 變 156 s。
PREMAP_WITH_TRANSLATE_DEFAULT = True


def _read_pref() -> Dict[str, Any]:
    try:
        with open(LIVE_TR_PATH, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        logger.warning("[LiveTranslate] preference unreadable (%s); using defaults", e)
        return {}


def _write_pref(data: Dict[str, Any]) -> None:
    os.makedirs(os.path.dirname(LIVE_TR_PATH), exist_ok=True)
    from atomic_file import write_atomic   # 寫到一半失敗不留 .tmp (2026-11-23)
    write_atomic(LIVE_TR_PATH, lambda f: json.dump(data, f))


# 輪流 NPU 模式 (錄音中 Whisper 獨占 NPU、錄完才載 LLM) 的即時翻譯目標另存一份、預設關 (12-07)：
# 這個模式只有「這場即時稿不用 NPU」(SenseVoice 固定語系、Qwen3-ASR) 時 LLM 才留在 NPU、能邊錄邊翻，而且用的是寫紀要的大模型
# (qwen3:4b，比共用模式的 qwen3:1.7b 慢)、會跟錄音中預先整理紀要輪流用 NPU。沿用共用模式的預設 auto 的話每一場都自動開翻譯。
LIVE_TR_ALT_DEFAULT = "off"
_ALT_KEY = "target_alt"


def load_live_translate_preference(alt: bool = False) -> str:
    """即時翻譯目標語言。alt＝輪流 NPU 模式的那一份 (預設 off)；共用模式預設 LIVE_TR_DEFAULT。"""
    key, default = (_ALT_KEY, LIVE_TR_ALT_DEFAULT) if alt else ("target", LIVE_TR_DEFAULT)
    pref = _read_pref().get(key, default)
    return pref if pref in LIVE_TR_CHOICES else default


def save_live_translate_preference(target: str, alt: bool = False) -> str:
    if target not in LIVE_TR_CHOICES:
        raise ValueError(f"target 必須是 {'/'.join(LIVE_TR_CHOICES)}")
    _write_pref({**_read_pref(), (_ALT_KEY if alt else "target"): target})
    return target


def load_premap_with_translate() -> bool:
    v = _read_pref().get("premap", PREMAP_WITH_TRANSLATE_DEFAULT)
    return v if isinstance(v, bool) else PREMAP_WITH_TRANSLATE_DEFAULT


def save_premap_with_translate(enabled: bool) -> bool:
    _write_pref({**_read_pref(), "premap": bool(enabled)})
    return bool(enabled)


def effective_mode(pref: str, asr_lang: str) -> str:
    """這場即時翻譯實際的模式：網頁選「自動」且語音語系選定時跟著語系 (中文翻英文、其他翻中文)；語系 auto 時逐段判斷。"""
    if pref == "auto" and asr_lang not in ("", "auto"):
        return "en" if asr_lang == "zh" else "zh"
    return pref


def target_for(text: str, mode: str) -> str:
    """這段要翻成哪種語言：auto 時中文 (中文字不少於英文字母的一半、不是日文) 翻英文，其他翻中文。
    日文 (tt.is_japanese) 翻中文 (S14：含漢字的日文原本被判成中文翻英文，日文會議一句英文一句中文交錯)。"""
    if mode in ("en", "zh"):
        return mode
    if tt.source_is_japanese(text):
        return "zh"
    return "en" if len(_CJK_RE.findall(text)) * 2 >= len(_LATIN_RE.findall(text)) and _CJK_RE.search(text) else "zh"


def _percentile(xs: List[float], q: float) -> Optional[float]:
    if not xs:
        return None
    s = sorted(xs)
    return round(s[min(len(s) - 1, int(q * (len(s) - 1) + 0.5))], 1)


class LiveTranslator:
    """一場錄音的即時翻譯。add() 每段即時稿；run() 是背景工作；close() 後翻完剩下的段落就結束。
    on_update(self) 每翻好一批呼叫一次 (更新網頁)。"""

    def __init__(self, mode: str, on_update: Optional[Callable[["LiveTranslator"], Awaitable[None]]] = None,
                 should_stop: Callable[[], bool] = lambda: False, npu_busy: Callable[[], bool] = lambda: False,
                 npu_shared: Callable[[], bool] = lambda: False) -> None:
        self.mode = mode
        self.src: List[str] = []
        self.out: Dict[int, str] = {}
        self.targets: Dict[int, str] = {}
        self._added: List[float] = []
        self.latencies: List[float] = []
        self.kept = 0          # 沒翻成 (數值對不上、模型沒回)：顯示原文
        # 段號 → "llm_error"（整批請求失敗）／"rejected"（模型沒回這段或沒通過數值等檢查）／"stopped"（翻到一半被停掉）
        # ／"error"（後處理等意外錯誤）
        self.kept_reason: Dict[int, str] = {}
        self.requests = 0
        self.llm_calls = 0     # 含單句重翻
        self._event = asyncio.Event()
        self._closed = False
        self._done = 0                  # run() 處理到第幾段 (pending() 用)
        self._go = asyncio.Event()      # 清掉時暫停送新請求 (pause／resume)
        self._go.set()
        self._on_update = on_update
        self._should_stop = should_stop
        # 即時稿也在用 NPU (Hailo Whisper 即時稿，或 SenseVoice 的外語比對) 而且還有切片沒轉完時，先不送翻譯請求
        # (11-20 Whisper＋即時翻譯 5 分：尾端等待 15–24 s，門檻 10 s)
        self._npu_busy = npu_busy
        self._npu_shared = npu_shared   # 這場即時稿也用 NPU：落後時批次上限用 BATCH_MAX_CHARS_NPU

    def add(self, text: str, audio: Any = None) -> None:
        """audio：這段的切片音訊 (Whisper 翻譯引擎用；LLM 翻譯吃文字，不用)。"""
        if text and text.strip():
            self.src.append(text.strip())
            self._added.append(time.time())
            self._event.set()

    def pause(self) -> None:
        """暫停送新請求 (進行中的那次照常翻完)：即時稿用 Hailo Whisper 時，錄音結束後 NPU 先讓給最後幾段即時稿
        (11-20 Whisper＋即時翻譯 5 分：尾端等待 23.6 s，門檻 10 s)。"""
        self._go.clear()

    def resume(self) -> None:
        self._go.set()

    def close(self) -> None:
        self._closed = True
        self._event.set()

    def pending(self) -> bool:
        """還有段落沒翻 (含正在翻的那批)。"""
        return self._done < len(self.src)

    def yield_to(self, other_pending: Callable[[], bool]) -> None:
        """other_pending() 成立時不送新請求 (上一場的尾端讓路給新會議)；原本的 NPU 忙碌條件照舊。"""
        busy = self._npu_busy
        self._npu_busy = lambda: busy() or other_pending()

    @property
    def closed(self) -> bool:
        return self._closed

    def text(self) -> str:
        """目前翻好的部分 (從頭連續)，依目標語言接起來。"""
        parts, prev_t = [], None
        for i in range(len(self.src)):
            if i not in self.out:
                break
            t = self.out[i]
            if parts:
                parts.append(" " if self.targets.get(i) == "en" or prev_t == "en" else "")
            parts.append(t)
            prev_t = self.targets.get(i)
        return "".join(parts)

    def stats(self) -> Dict[str, Any]:
        return {"live_tr_mode": self.mode, "live_tr_segments": len(self.src), "live_tr_done": len(self.out),
                "live_tr_requests": self.requests, "live_tr_llm_calls": self.llm_calls, "live_tr_kept": self.kept,
                "live_tr_lat_p50": _percentile(self.latencies, 0.5), "live_tr_lat_p90": _percentile(self.latencies, 0.9),
                "live_tr_lat_max": round(max(self.latencies), 1) if self.latencies else None}

    def dump(self) -> Dict[str, Any]:
        """逐段原文、譯文、目標語言、延遲 (秒)：存到 RAM 磁碟給量測用 (MeetingMinutes._start_live_translate)。"""
        # 保留原文的段多記 kept 原因（11-24：.228 中文 30 分有 1 段保留原文，事後查不出是請求失敗還是沒通過檢查）
        segs = [{"src": t, "out": self.out.get(i), "target": self.targets.get(i),
                 **({"kept": self.kept_reason[i]} if i in self.kept_reason else {})} for i, t in enumerate(self.src)]
        return {"mode": self.mode, "segments": segs, "latencies": [round(x, 2) for x in self.latencies], **self.stats()}

    def _next_batch(self, start: int) -> List[int]:
        """從 start 起、目標語言相同的段落 (至少一段)：合計 ≤ BATCH_CHARS 字；落後 (還沒翻的超過 BATCH_CHARS 字) 時最多 BATCH_MAX_CHARS 字。"""
        tgt = target_for(self.src[start], self.mode)
        pending = sum(len(t) for t in self.src[start:])
        cap = BATCH_MAX_CHARS_NPU if self._npu_shared() else BATCH_MAX_CHARS
        limit = max(BATCH_CHARS, min(cap, pending)) if pending > BATCH_CHARS else BATCH_CHARS
        idxs, size = [], 0
        for i in range(start, len(self.src)):
            if idxs and (size + len(self.src[i]) > limit or target_for(self.src[i], self.mode) != tgt):
                break
            idxs.append(i)
            size += len(self.src[i])
        return idxs

    async def run(self) -> None:
        done = 0
        while True:
            if self._should_stop():
                return
            if done >= len(self.src):
                if self._closed:
                    return
                self._event.clear()
                await self._event.wait()
                continue
            await self._go.wait()
            while self._npu_busy() and not self._should_stop():
                await asyncio.sleep(0.3)
            if self._should_stop():
                return
            idxs = self._next_batch(done)
            tgt = target_for(self.src[idxs[0]], self.mode)
            units = [self.src[i] for i in idxs]
            self.requests += 1
            # 暫停 (錄音結束、紀要要用 NPU) 時連進行中的請求也停掉，紀要出來後這批整批重翻
            # (11-20：只在批次之間暫停時，進行中的那批連重翻可跑 30 s 以上，紀要仍比關翻譯慢 20–28 s)
            interrupted = lambda: self._should_stop() or not self._go.is_set()
            try:
                res = await tt._translate_flat(units, tgt, None, interrupted, use_cpu=False, one_chunk=True)
                got = res["done"]
                self.llm_calls += res.get("llm_calls", 0)
                stopped = bool(res.get("stopped"))
            except tt.LLMError as e:
                logger.warning("[LiveTranslate] 第 %d–%d 段翻譯失敗，顯示原文：%s", idxs[0] + 1, idxs[-1] + 1, e)
                got = {}
                batch_failed, stopped = "llm_error", False
            except Exception:
                # 後處理／數值檢查的意外錯誤只影響這一批：顯示原文、繼續翻後面的段落 (N5：「1.234.567」的 ValueError
                # 原本讓整個背景工作結束，這場會議後面都不翻)
                logger.exception("[LiveTranslate] 第 %d–%d 段翻譯出錯，顯示原文", idxs[0] + 1, idxs[-1] + 1)
                got = {}
                batch_failed, stopped = "error", False
            else:
                batch_failed = None
            if not self._go.is_set() and not self._should_stop():
                self.requests -= 1
                continue
            now = time.time()
            for k, i in enumerate(idxs):
                if k in got:
                    self.out[i] = simplified_chars_to_traditional(got[k]) if tgt == "zh" else got[k]
                    self.kept_reason.pop(i, None)
                else:
                    self.out[i] = self.src[i]
                    self.kept += 1
                    # 翻到一半被停掉 (should_stop) 的段記 "stopped"：不是模型沒回、也不是沒通過檢查 (N4)
                    self.kept_reason[i] = batch_failed or ("stopped" if stopped else "rejected")
                self.targets[i] = tgt
                self.latencies.append(now - self._added[i])
            done = self._done = idxs[-1] + 1
            if self._on_update is not None:
                try:
                    await self._on_update(self)
                except Exception as e:   # 網頁推送失敗不影響翻譯
                    logger.warning("[LiveTranslate] 更新網頁失敗：%s", e)


# ---------- 12-04 demo 暫時方案：即時翻譯改用 Hailo Whisper 內建翻譯 (task=translate) ----------
# Andrew 12-04：「先用 Whisper (NPU, translate) 暫時 demo，而且要保留之後方便換掉的方案」。
# PI5_LIVE_TRANSLATE_ENGINE：llm (預設，原本的 LLM 翻譯)／whisper。換回 LLM 只改這個設定。
# .228 可行性 (whisper_tr_probe)：Medium 8 s 切片每片 p50 4–5 s、RTF 0.56–0.69，中文 5 分數字 60/62；Small 較快但「十二萬」→ 12,000。
LIVE_TRANSLATE_ENGINE = os.environ.get("PI5_LIVE_TRANSLATE_ENGINE", "llm").strip().lower()
WHISPER_TR_DRAIN_SEC = float(os.environ.get("PI5_WHISPER_TR_DRAIN_SEC", "20"))


def _whisper_translate(audio: Any, language: str) -> str:
    """一片音訊 → 英文 (stt_worker 子行程的 Hailo Whisper，task=translate；不切兩半)。失敗 raise RuntimeError。"""
    from stt_worker import stt_worker
    res = stt_worker.transcribe(audio, language=language or "auto", split_sec=0, task="translate")
    return (res.get("text") or "").strip()


class WhisperLiveTranslator(LiveTranslator):
    """同 LiveTranslator 的介面 (網頁、存檔 dump、統計 stats 都不變)，翻譯改成把這片音訊送 Whisper translate。
    Whisper 只會翻成英文：不論網頁選自動或翻成中文，有音訊的段一律送 NPU 翻成英文 (中文、西／法／日…都是)；
    語系選英文時照抄 (不占 NPU)，語系 auto 遇到英文段 Whisper 會照寫英文。沒有音訊的段照抄原文。
    (12-04 .228 es_short：原本外語照 target_for 判成「翻中文」→ 14 段全部照抄，沒翻)
    輪流模式錄完要把 NPU 交給 4B 寫紀要 (Whisper-Medium 和 4B 不能同時在 NPU)：錄音結束不暫停、繼續翻尾端，
    紀要前呼叫 drain() 翻完 (最多 WHISPER_TR_DRAIN_SEC 秒) 後封住 NPU，之後剩下的段落只顯示原文、不再叫 Whisper。
    close() 之後尾端切片的段落還會陸續 add()：沒封住前閒置 WHISPER_TR_DRAIN_SEC 秒才結束 (不出紀要的路徑也會結束)。"""

    def __init__(self, mode: str, on_update: Optional[Callable[["LiveTranslator"], Awaitable[None]]] = None,
                 should_stop: Callable[[], bool] = lambda: False, npu_busy: Callable[[], bool] = lambda: False,
                 language: str = "auto", translate_fn: Optional[Callable[[Any, str], str]] = None) -> None:
        super().__init__(mode, on_update=on_update, should_stop=should_stop, npu_busy=npu_busy)
        self.language = language or "auto"
        self._audio: Dict[int, Any] = {}
        self._translate_fn = translate_fn or _whisper_translate
        self._npu_sealed = False

    def add(self, text: str, audio: Any = None) -> None:
        if text and text.strip():
            if audio is not None:
                self._audio[len(self.src)] = audio
            super().add(text)

    def pause(self) -> None:
        """錄音結束時不暫停 (LLM 版要把 NPU 讓給尾端切片／紀要)：Whisper 本來就在 NPU 上，尾端照翻，紀要前 drain()。"""

    async def drain(self, timeout: float = WHISPER_TR_DRAIN_SEC) -> None:
        """翻完已收到的段落 (最多 timeout 秒)，之後封住 NPU：剩下的段落只顯示原文 (把 NPU 交給紀要的 LLM 前呼叫)。"""
        end = time.time() + max(0.0, timeout)
        while self.pending() and time.time() < end and not self._should_stop():
            await asyncio.sleep(0.2)
        self._npu_sealed = True
        self._event.set()

    def stats(self) -> Dict[str, Any]:
        return {**super().stats(), "live_tr_mode": "en", "live_tr_engine": "whisper"}   # Whisper 一律翻成英文 (網頁選什麼都一樣)

    @staticmethod
    def _postcheck(src: str, text: str) -> Tuple[Optional[str], Optional[str]]:
        """Whisper 譯文套 LLM 路徑同一套：postfix (編出的時間、重複、職稱…)，再看有沒有多編數字 (P58，INVENTED_NUMBERS_MODE=keep 時
        整段改顯示原文：寧可不翻也不翻錯數字)。漏掉數字不擋 (英文聽眾看少一個數字的譯文，比整句中文好)。
        回傳 (譯文, None) 或 (None, 保留原因)。12-04 .228 10 分前半：postfix 把「晚上…2 小時」譯成的「2 p.m.」改回 in the evening。"""
        try:
            fixed = tt.postfix(src, text, "en") or text
        except Exception:   # 後處理的意外錯誤：用 Whisper 原文，不影響後面的段落
            logger.exception("[LiveTranslate] Whisper 譯文後處理出錯，用原始譯文")
            fixed = text
        try:
            if tt._invented_blocks(src, fixed, "en"):
                return None, "invented_number"
        except Exception:
            logger.exception("[LiveTranslate] Whisper 譯文數字檢查出錯，顯示原文")
            return None, "error"
        return fixed, None

    def _keep(self, i: int, reason: str, target: str) -> None:
        self.out[i], self.targets[i] = self.src[i], target
        self.kept += 1
        self.kept_reason[i] = reason

    async def run(self) -> None:
        while True:
            if self._should_stop():
                return
            if self._done >= len(self.src):
                if self._closed and self._npu_sealed:
                    return
                self._event.clear()
                if not self._closed:
                    await self._event.wait()
                    continue
                try:
                    await asyncio.wait_for(self._event.wait(), WHISPER_TR_DRAIN_SEC)
                except asyncio.TimeoutError:
                    return
                continue
            await self._go.wait()
            i = self._done
            src = self.src[i]
            audio = self._audio.pop(i, None)
            if self.language == "en":
                self._keep(i, "whisper_en_only", "en")          # 語系英文：Whisper 只會翻成英文，原文照抄
            elif audio is None or self._npu_sealed:
                self._keep(i, "sealed" if self._npu_sealed else "no_audio", "zh")
            else:
                while self._npu_busy() and not self._should_stop():
                    await asyncio.sleep(0.3)
                self.requests += 1
                self.llm_calls += 1
                try:
                    text = await asyncio.to_thread(self._translate_fn, audio, self.language)
                except (RuntimeError, OSError, ValueError) as e:
                    logger.warning("[LiveTranslate] 第 %d 段 Whisper 翻譯失敗，顯示原文：%s", i + 1, e)
                    text = ""
                checked, why = self._postcheck(src, text) if text else (None, "whisper_empty")
                if checked:
                    self.out[i], self.targets[i] = checked, "en"
                    self.kept_reason.pop(i, None)
                else:
                    self._keep(i, why or "whisper_empty", "zh")
            self.latencies.append(time.time() - self._added[i])
            self._done = i + 1
            if self._on_update is not None:
                try:
                    await self._on_update(self)
                except Exception as e:   # 網頁推送失敗不影響翻譯
                    logger.warning("[LiveTranslate] 更新網頁失敗：%s", e)


def make_live_translator(mode: str, engine: Optional[str] = None, language: str = "auto", **kw) -> LiveTranslator:
    """依 PI5_LIVE_TRANSLATE_ENGINE (或 engine 參數) 建即時翻譯器：llm → LiveTranslator；whisper → WhisperLiveTranslator。"""
    if (engine or LIVE_TRANSLATE_ENGINE) == "whisper":
        return WhisperLiveTranslator(mode, language=language, on_update=kw.get("on_update"),
                                     should_stop=kw.get("should_stop", lambda: False), npu_busy=kw.get("npu_busy", lambda: False))
    return LiveTranslator(mode, **kw)

