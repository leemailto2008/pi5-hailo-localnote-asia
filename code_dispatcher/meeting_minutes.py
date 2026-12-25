# code_dispatcher/meeting_minutes.py
"""
LocalNote Meeting Minutes Engine & State Machine
Handles recording lifecycle, non-blocking offline probing, faster-whisper STT,
and Ollama LLM meeting minutes generation with markdown parsing.
"""

import math
import os
import re
import statistics
import time
import asyncio
import subprocess
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Tuple
import threading
import zlib
import collections
from pydantic import BaseModel, Field
import sys
import numpy as np

# Ensure current module directory has highest priority in sys.path
_cur_dir = os.path.dirname(os.path.abspath(__file__))
if _cur_dir in sys.path:
    sys.path.remove(_cur_dir)
sys.path.insert(0, _cur_dir)

# Append telegram_agent to end of sys.path so it never shadows code_dispatcher modules
_agent_dir = os.path.abspath(os.path.join(_cur_dir, "..", "telegram_agent"))
if os.path.exists(_agent_dir) and _agent_dir not in sys.path:
    sys.path.append(_agent_dir)

from voice_memory import get_in_memory_cache_dir
from last_meeting import load_last_meeting, save_last_meeting
from voice_pipeline import (LIVE_SKIP_PEAK, LIVE_SKIP_RMS, NoMicrophoneError, backfill_overflow, live_asr_engine, live_slice_is_quiet,
                            live_chunk_sec_bt, live_chunk_sec_digital, live_chunk_sec_usb, live_split_override, live_uses_npu, load_live_asr_preference,
                            record_audio_from_mic,
                            slice_bounds, source_kind,
                            speech_to_text,
                            speech_to_text_live)

AUDIO_CACHE_DIR = get_in_memory_cache_dir()

# LLM backend selection (Hailo-10H qwen3:1.7b preferred, CPU Ollama fallback) lives in llm_backend.py
from llm_backend import aiter_chat_stream, LLMError
from transcript_translate import english_minutes_lines, fix_mixed_numbers
from live_translate import (LiveTranslator, WhisperLiveTranslator, load_live_translate_preference, load_premap_with_translate,
                            make_live_translator, LIVE_TRANSLATE_ENGINE,
                            effective_mode as effective_live_translate_mode)
from meeting_glossary import apply_to_text as apply_meeting_glossary
from meeting_glossary import restore_tai as restore_glossary_tai
try:
    # 部署後 hailo_whisper 在 code_dispatcher 底下。NPU 每個切片 (約 6 秒) 已各自修過一次術語，
    # 但「最後總結一下，｜舊一是…」「交給吳｜父裡」這類跨切片的句型要等整份逐字稿接起來才看得到，所以全文再修一次 (規則可重複套用)。
    from hailo_whisper.engine import _ascii_punct_if_english, fix_meeting_terms as _engine_fix_terms
except Exception as _fix_err:   # 開發環境找不到時，只是少了跨切片的修正
    print(f"[MeetingMinutes] fix_meeting_terms unavailable: {_fix_err}")

    def _engine_fix_terms(text: str) -> str:
        return text

    def _ascii_punct_if_english(text: str) -> str:
        return text


def fix_meeting_terms(text: str) -> str:
    """引擎的術語／日期修正，再把 ITN 混寫的數字換成阿拉伯數字 (「加裝十0只」→10、「第1三個議題」→13)。
    12-01 已存 58 份逐字稿有 132 處 (「十0」71)，原本只在送翻譯前換 (transcript_translate.prepare_source)，
    逐字稿、紀要、待辦表照樣寫「十0只」。stage_cer.finish_stages 的 S2 用同一套。"""
    fixed = _engine_fix_terms(text)
    out = fix_mixed_numbers(fixed)
    # 「十0只」→「10只」會少中文字，原本判中文的可能變成英文為主：再看一次標點，和 detect_language 一致 (P149b)
    return out if out == fixed else _ascii_punct_if_english(out)
from yue_colloquial import yue_colloquial_fix
from yue_colloquial import fix_for_language as yue_colloquial_fix_for_language
from ms_spelling import ms_spelling_fix
from zh_text import zh_marker_shi
from summary_utils import (SECTION_MISSING_NOTE, SECTION_MISSING_NOTE_EN, SECTION_MISSING_NOTE_JA, _is_placeholder_item, assemble_long_minutes, clean_summary_markdown, compact_notes, ensure_sections, fill_decisions_from_transcript,
                           cut_glued_topic_numbers, detect_language, drop_listed_todos_from_summary, drop_meeting_meta_bullets, drop_placeholder_items, drop_recap_echo_bullets,
                           drop_duplicate_bullets, split_glued_bullets, tidy_todo_topic_items, drop_todo_item_redundancy, fix_decision_shi,
                           drop_unspoken_dates, drop_unspoken_years, expand_en_month_abbr, fill_missing_topics, fix_summary_weekdays,
                           prefer_transcript_terms, strip_topic_name_labels, is_japanese_text,
                           strip_unspoken_example_labels,
                           ground_todo_table, is_recap_chunk, keep_alive_plan, localize_minutes,
                           merge_body_todos, merge_recap_into_minutes, recap_notes, to_internal_sections, transcript_todo_rows,
                           clean_live_segment, live_join_sep, map_notes_complete, minutes_extra_start, line_repeat_start, generation_loop_start, split_with_recap, has_recap_phrase, recap_tail_ratio, summary_limit_chunks, summary_limits, take_stable_chunk, dense_lines_first, english_share,
                           tidy_live_transcript)
import logging
_log = logging.getLogger(__name__)

# 長會議紀要 (2026-10-27 e2e)：Hailo qwen3:1.7b 單次請求約 1500 字就 context full (HTTP 500)，
# 5 分鐘會議 (約 1000 字) 單次整理品質良好 → 1200 字以內維持單次；超過則切成 <= 1000 字的區塊逐段抽重點，
# 再由 summary_utils.assemble_long_minutes() 組成三段式紀要 (1.7B 模型無法跨 20+ 條重點歸納，實測會照抄並擠掉待辦/決議)。
SUMMARY_SINGLE_MAX_CHARS = int(os.environ.get("PI5_SUMMARY_SINGLE_MAX", "1200"))
SUMMARY_CHUNK_CHARS = int(os.environ.get("PI5_SUMMARY_CHUNK", "1000"))
SUMMARY_LONG_SINGLE_CHARS = int(os.environ.get("PI5_SUMMARY_LONG_SINGLE", "800"))   # 單次紀要超過這個字數，輸出上限 480 → 600
# 長會議的結尾總結在這個長度以內就直接用原句 (recap_notes)，不交給 LLM 改寫；設 0 關閉
SUMMARY_RECAP_VERBATIM_MAX = int(os.environ.get("PI5_SUMMARY_RECAP_VERBATIM_MAX", "400"))
# 分段整理期間讓 hailo-ollama 模型常駐，避免每段重新載入 7–28 秒；最後一段用預設 0 釋放 NPU。
# 實測 hailo-ollama 0.5.1：keep_alive 單位為秒，計時從模型載入開始，後續請求「不會」延長。
# 計時到期若剛好撞上下一段請求，會 HAILO_COMMUNICATION_CLOSED → HTTP 500 (30 分鐘實測第 6 段)。
# 因此 keep_alive 取「整個載入視窗」的上限 (段數 × 每段預算 + 餘裕，最多 1800 s)；超過一個視窗的長會議 (最長 4 小時約 55 段)
# 由 summary_utils.keep_alive_plan() 在視窗最後一段主動卸載、下一段重新載入。
SUMMARY_MAP_SEC_PER_CHUNK = int(os.environ.get("PI5_SUMMARY_MAP_SEC_PER_CHUNK", "75"))
SUMMARY_MAP_KEEP_ALIVE_MAX = 1800
# 錄音中預先整理 (2026-11-01)：長會議錄音時，已經穩定的前段逐字稿先逐段交給 LLM 抽重點，錄音結束只剩最後 1–3 段。
# 只在 NPU 共用模式 (Whisper 與 qwen3 同時常駐) 下啟用；LLM 在 NPU 上跑，228 實測整機 CPU 平均 1.7%、單核最高 9%。
# 11-16 之前預設關閉：CLAUDE.md「錄音中禁止背景推論」規則需使用者確認後才改預設。
# 2026-11-01 228 實測代價：同一段 10 分鐘喇叭→藍牙錄音中固定時間打 4 次 LLM 請求 (stage/llm_bursts.py)，
# LLM 在跑的 47 s 時窗內藍牙 mSBC 壞幀 4.2 次/s、超過 20 ms 的封包間隔 0.41 次/s；時窗外 1.7 次/s、0.03 次/s。
# 4 個時窗全部偏高 (不是 RF 起伏)。換來的是 30 分鐘會議紀要 242 s → 82–123 s。CPU 沒有變忙，推測是 NPU 滿載時的干擾。
# (11-01 那時即時稿是 Hailo Whisper，11-13 起是 CPU SenseVoice。deploy/wireplumber.conf.d/51-bluez-cvsd.conf 強制 CVSD，
#  但 11-16 查 .228／.229 都沒裝，藍牙仍走 mSBC (.228 的到達率照 mSBC 標稱速率回報 100%)。)
# 2026-11-16 08:42 使用者決定：預設開。PI5_SUMMARY_PREMAP=0 關閉。錄音中只用 Hailo (hailo_only=True)，不會退回 CPU。
SUMMARY_PREMAP = os.environ.get("PI5_SUMMARY_PREMAP", "1") == "1"
SUMMARY_PREMAP_LAG = int(os.environ.get("PI5_SUMMARY_PREMAP_LAG", "1000"))     # 尾端保留不預先整理的字數
SUMMARY_PREMAP_POLL_S = 10.0
# SenseVoice＋語系自動 (sv_lang_guard) 錄音中 Whisper 閒置多久才放開 NPU (stt_worker.hold；12-19：預設 10 s 會每次比對重載 5.5 s)
LANG_GUARD_HOLD_SEC = float(os.environ.get("PI5_LANG_GUARD_HOLD_SEC", "600"))
# 12-23 提案 (svauto-lazy-npu)：SenseVoice＋語系自動，開錄不卸 LLM、不先載 Whisper，第一次要比對時 (ForeignLangGuard.on_first_need)
# 才停錄音中預先整理、卸 LLM、載 Whisper。中文會議多半整場不必比對 → 輪流模式 LLM 留在 NPU、錄音中照樣預先整理 (紀要快)。
# PI5_LANG_GUARD_LAZY_NPU=0／false／off／no 改回開錄就卸 LLM、先載 Whisper (12-19 的做法)。
LANG_GUARD_LAZY_NPU = os.environ.get("PI5_LANG_GUARD_LAZY_NPU", "1").strip().lower() not in ("0", "false", "off", "no")
# 卸 LLM 前等進行中的預先整理請求取消完的上限 (秒)：取消串流 hailo-ollama 會立刻停止生成
LANG_GUARD_PREMAP_STOP_WAIT = 10.0
# 第一次要比對時等卸 LLM (重啟 hailo-ollama) 做完再載 Whisper 的上限 (秒)。4B 正在載入時重啟要約 1 分鐘 (12-02 .228 56.8 s)；
# 一般 0.2–8 s。沒等的話 LLM 本來就不在 NPU 上時 Whisper 先載好、又被重啟踢掉重載 (12-23 v46 .228：5／7 場，約 18 s 才能用)。
LANG_GUARD_RELEASE_WAIT = 90.0
# 輪流 NPU 模式也預先整理 (只在這場用不到 Whisper、LLM 還常駐、中文時)；PI5_SUMMARY_PREMAP_ALT=0／false／off／no 關。
# 12-05 .228 30 分 SenseVoice 同一份逐字稿離線 A/B 各 3 輪 (premap_offline_ab，f010d74：寫壞重寫＋CPU 太少交回之後)：
# 不預先整理 facts 109／104／109、錄完 221–246 s；預先整理 126–129、91.5 s (實錄只來得及 4 段，約 150–190 s)；recap／topic 都 1.0。
SUMMARY_PREMAP_ALT = os.environ.get("PI5_SUMMARY_PREMAP_ALT", "1").strip().lower() not in ("0", "false", "off", "no")
# 輪流模式錄音中預先整理做哪些語言 (detect_language 的結果，逗號分隔)；預設只做中文，PI5_SUMMARY_PREMAP_ALT_LANGS=zh,en 英文也做。
# 12-06 .228 英文 30 分 (meeting_gen_en，SenseVoice＋en) 同一份逐字稿離線各 3 輪 (premap_offline_ab PREMAP_LANG=en)：
# 英文也預先整理 → 錄完 359–413 → 39.5–40.5 s，但紀要事實 131／137／134 → 114／117／114、topic 1.0 → 0.8 (3 輪都是)
# → 變差，預設不開 (110cf5e 原本預設 zh,en；實錄 B 41.1 s、facts 134 → 119、topic 0.8 同方向)。
SUMMARY_PREMAP_ALT_LANGS = frozenset(x.strip() for x in os.environ.get("PI5_SUMMARY_PREMAP_ALT_LANGS", "zh").split(",")
                                     if x.strip())


def premap_alt_lang_ok(lang: str) -> bool:
    """輪流模式錄音中預先整理做不做這個語言 (SUMMARY_PREMAP_ALT_LANGS)。"""
    return lang in SUMMARY_PREMAP_ALT_LANGS
# 輪流模式預先整理尾端只保留這麼多字 (共用模式照 SUMMARY_PREMAP_LAG)：這種場次即時稿是 SenseVoice (CPU)，NPU 不必讓給 STT，
# 可以整理到更接近錄音結尾。12-05 .228 30 分 SV 實錄 LAG 1000：錄完剩 2 段＋總結，CPU 那一路寫壞交回 4B → 錄完 230／270 s。
# 離線模擬 (premap_lag_sim.py：逐字稿逐步長出來、一段 4B 約 90 s，錄音結束沒做完的段不算)：PC 存的 17 場中文實錄逐字稿
# 錄完要 LLM 做的段平均 2.00 → 1.29 (2 段以上 17 → 5 場)。還沒預先整理的部分出現總結用語就照 SUMMARY_PREMAP_LAG (結尾總結留給錄完)。
SUMMARY_PREMAP_LAG_ALT = int(os.environ.get("PI5_SUMMARY_PREMAP_LAG_ALT", "300"))


def premap_lag(alt: bool, live: str, done_upto: int) -> int:
    """錄音中預先整理這次要在尾端保留幾字：輪流模式 SUMMARY_PREMAP_LAG_ALT，但還沒預先整理的部分有總結用語時照共用模式的
    SUMMARY_PREMAP_LAG (總結不被切進預先整理的段)。"""
    if alt and SUMMARY_PREMAP_LAG_ALT < SUMMARY_PREMAP_LAG and not has_recap_phrase(live, done_upto):
        return SUMMARY_PREMAP_LAG_ALT
    return SUMMARY_PREMAP_LAG
# 沒有辨識到人聲時的逐字稿 (即時切片與母帶轉錄都空)：不送 LLM 出紀要 (2026-12-01 .229 試按出 bug)
NO_SPEECH_TEXTS = frozenset({"（未能辨識出清晰人聲語音）", "（錄音結束，未能從耳麥中辨識出清晰人聲語音）"})


_LABEL_ONLY_LINE = re.compile(r"^-\s*\S?題名稱\s*[：:]\s*\S{0,12}$")   # 4B 常把「議」寫成「譭」(12-05 B3 第 5 段)
MAP_LABEL_ONLY_RETRY_NOTE = "（每行要寫出這個議題的內容：數字、日期、金額、負責人與期限；不要只寫議題名稱，也不要寫「議題名稱」四個字）"


def label_only_notes(text: str) -> bool:
    """中文逐段重點有一半以上只是「- 議題名稱：X」(照抄系統提示的「議題名稱：」，沒寫內容)。
    12-05 .228 30 分 SenseVoice 那份 (1000 字裡 6–7 個議題)：4B 重跑同一段 3 次有 1–2 次這樣，compact_notes 後只剩 10–33 字。"""
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip().startswith("-")]
    if len(lines) < 2:
        return False
    return sum(1 for ln in lines if _LABEL_ONLY_LINE.match(ln)) * 2 >= len(lines)


MAP_RETRY_SOURCE_MIN, MAP_RETRY_KEPT_MIN = 500, 50   # 這麼長的一段 (字) 整理完 (compact_notes 後) 不到這麼多字就重寫
# 分段兩路：CPU 寫壞 (交回 Hailo) 這麼多段、而且不比寫好的段少，就收工。2 → 3 (12-07)：qwen2.5:3b 寫壞多半是隨機照抄範例標籤
# (.228 同一段 3 次 2 次壞)，.228 藍牙 30 分 CPU 先拿的第 6、5 段剛好都壞就收工 → 4B 一個人做 6 段、紀要 625.7 s (同測資 312.6 s)。
# 寫壞的段本來就交回 4B (那段 4B 本來就要做)，CPU 多試一段不拖 4B：sim_cpu_quit (tests/test_summary_dual_map 的假 4B／CPU，
# 7 段) 先壞 2 段 4B 做 7 → 4 段、壞第 1、3 段 6 → 3 段；全部照抄標籤 (podcast)、連壞 3 段、都寫好的耗時不變。
CPU_MAP_REJECT_MAX = 3


def cpu_lane_should_quit(rejected: int, accepted: int) -> bool:
    """CPU 那一路寫壞 rejected 段、寫好 accepted 段時要不要收工：寫壞至少 CPU_MAP_REJECT_MAX 段、而且不比寫好的少
    (podcast 那種整場內容不合 CPU 模型、每段都只照抄範例標籤)。12-06 .228 regenerate WH60 C 逐字稿：CPU 寫好 4 段、
    寫壞 2 段 (0／42 字) 就整路收工，剩 3 段 4B 一個人做，紀要 794 s (同逐字稿實錄兩路 509 s)。"""
    return rejected >= CPU_MAP_REJECT_MAX and rejected >= accepted


async def stream_map_notes(prompt: str, keep_alive: Optional[int] = None, hailo_only: bool = False, lang: str = "zh",
                           on_first_token: Optional[Callable[[], None]] = None, source: Optional[str] = None,
                           on_retry: Optional[Callable[[], None]] = None):
    """逐段抽重點 (_stream_map_notes_once)；中文寫壞時補一句要求寫內容、重寫一次：只列出議題名稱 (label_only_notes)，
    或給了這段逐字稿 (source，>= MAP_RETRY_SOURCE_MIN 字) 而 compact_notes 後不到 MAP_RETRY_KEPT_MIN 字
    (12-05 B2 預先整理第 2 段 998 → 33 字、寫滿 160 token，形式不是「- 議題名稱：」，只看格式抓不到)。
    重寫的結果不是只列名稱、而且留下的比第一次多才用。on_retry：要重寫時呼叫 (紀要進度條把剩餘時間加上重寫的時間)。"""
    text, backend = await _stream_map_notes_once(prompt, keep_alive, hailo_only, lang, on_first_token)
    if lang != "zh":
        return text, backend
    note_len = LANG_LIMITS["zh"]["note_len"]

    def kept(t: str) -> int:
        return len(compact_notes(t or "", max_len=note_len, source=source)) if source else 0
    first_kept = kept(text)
    short = bool(source) and len(source) >= MAP_RETRY_SOURCE_MIN and first_kept < MAP_RETRY_KEPT_MIN
    if label_only_notes(text) or short:
        why = "只列了議題名稱" if label_only_notes(text) else f"整理完只剩 {first_kept} 字"
        print(f"[MeetingMinutes] 逐段重點{why}，要求寫出內容再寫一次 (第一次：{(text or '')[:80]!r})")
        if on_retry is not None:
            on_retry()
        retry, retry_backend = await _stream_map_notes_once(prompt + "\n" + MAP_LABEL_ONLY_RETRY_NOTE, keep_alive, hailo_only,
                                                            lang, None)
        if retry and not label_only_notes(retry) and (not source or kept(retry) > first_kept):
            return retry, retry_backend
    return text, backend


async def _stream_map_notes_once(prompt: str, keep_alive: Optional[int] = None, hailo_only: bool = False, lang: str = "zh",
                                 on_first_token: Optional[Callable[[], None]] = None):
    """長會議逐段抽重點：串流生成，compact_notes() 會留下的 4 條都寫完就停 (map_notes_complete)。
    取消串流時 hailo-ollama 會立刻停止生成 (2026-11-01 228 實測)；非串流必須等 num_predict 用完，模型常多寫一兩條被丟掉。
    Hailo 在第一個 token 前失敗 (例如 hailo-ollama 正在重啟) 時，每 5 s 重試、最多 2 次，才改用 CPU 後端。回傳 (文字, backend)。
    on_first_token：第一個字出來時呼叫一次 (模型載完了；網頁狀態拿掉「先載入」)。"""
    from contextlib import aclosing
    acc, backend = "", None
    lim = LANG_LIMITS.get(lang, LANG_LIMITS["zh"])
    async with aclosing(aiter_chat_stream(prompt, system=lim["map_sys"], temperature=0.2, num_predict=160 if lang == "zh" else 220,
                                          timeout=120.0, hailo_keep_alive=keep_alive, hailo_retries=2,
                                          hailo_only=hailo_only)) as stream:
        async for tok, _done, b in stream:
            backend = b
            if tok:
                if not acc and on_first_token is not None:
                    on_first_token()
                acc += tok
                if map_notes_complete(acc, max_len=lim["note_len"]):
                    break
    return acc.strip(), backend


# 長會議逐段整理同時用 Hailo 與 CPU Ollama (2026-11-15)：Hailo 從第一段往後、CPU 從最後一段往前，碰頭為止。
# 只在錄音結束後的整理階段跑 (processing 狀態不能開始新錄音)；另一條錄音路徑一開始，CPU 那一路立刻關閉串流、把那段交回 Hailo
# (CLAUDE.md 重點一：錄音中不跑 CPU 推論)。.228 實測同一份即時稿 (.cc_scratch/pe/exp_dual_map.py，claude_context/BIG_CHANGE_STATUS.md #30)：
# GS3 30 分 194.9／194.5 → 145.8／142.1 s、藍牙 30 分 176.9／180.6 → 157.9／124.0 s、GS3 120 分 829.4 → 566.1 s；
# recap／議題覆蓋全部不變。Hailo 每段 24–41 s、CPU qwen2.5:3b-opt 每段 49–74 s (每次用完即卸載，見 llm_backend)；
# 最高 74.7 °C、沒有降頻，可用記憶體最低 3.8 GB。
# 預設關閉（2026-11-15 11:00）：CPU 那一路要把 qwen2.5:3b-opt 載進記憶體（.228 實測 MemAvailable 少 2.2 GB；
# options.use_mmap=true 也少 2.0 GB，ollama 0.40.4），整理階段的 RAM 峰值從 1.8–2.4 GB 變 3.4–4.3 GB，
# 開了之後 11 場 10 分以上的 e2e 有 10 場超過 tools/e2e/thresholds.json 的 ram_peak_mb_max 3500
# → 「變快但記憶體變差」，依「沒有變差才採用」先關（見 BIG_CHANGE_STATUS #43）。
# 2026-11-16 08:42 使用者決定：開，e2e RAM 門檻跟著調（tools/e2e/thresholds.json ram_peak_mb_max）。
# 2026-12-07 10:3x Andrew 決定：關 (取代 11-16)。CPU 那一路寫紀要時 4 核全速：.229 核心電流 9.0 A (約 8 W)、CPU 71.9 °C；
# .228 12-07 兩次 NPU 重負載時突然斷電、Andrew 說很燙；模型分工也比較單純 (紀要全由 NPU 上的 4B 寫)。
# 代價：中文長會議錄完到紀要約慢一倍、短會議不切兩半。PI5_SUMMARY_DUAL_MAP=1 開。
SUMMARY_DUAL_MAP = os.environ.get("PI5_SUMMARY_DUAL_MAP", "0") == "1"
# 長會議逐段整理開兩路的語言 (逗號分隔，預設只有中文)。其他外語 CPU qwen2.5:3b 會寫成原文語言 (12-03 西文)，不要開。
# 英文 (12-06 .228 dual_en_ab2，en_30min 兩份逐字稿各 2 輪、4B 常駐)：紀要 413.5 → 200.3 s，但紀要事實 135.8 → 127.3 (−6%；
# 摘要 −8%、待辦 −19%)，recap／topic 都 1.0 → 預設不開，要快可設 PI5_SUMMARY_DUAL_LANGS=zh,en。短會議切兩半仍只看中文。
SUMMARY_DUAL_LANGS = frozenset(x.strip() for x in os.environ.get("PI5_SUMMARY_DUAL_LANGS", "zh").split(",") if x.strip())
DUAL_MAP_POLL_S = 0.5
# 最後剩一段時給「預計比較早做完」的那一路 (2026-11-15 服務內 GS3 30 分：Hailo 做完第 3 段的同一秒 CPU 搶到第 4 段，
# CPU 做了 58 s、Hailo 閒著 → 整理 172 s；同一份實驗稿 Hailo 4 段、CPU 2 段時 142–146 s)。還沒量到時用 .228 實測的每段秒數。
DUAL_MAP_HAILO_PRIOR_S, DUAL_MAP_CPU_PRIOR_S = 36.0, 60.0
# CPU 那一路每段請求留 qwen2.5:3b 幾秒 (llm_backend 預設 0＝用完即卸)：下一段接著送，不必每段重開 llama-server
# (12-06 .228 regenerate WH60 C：每段載入約 5.3 s)。那一路最後一段之後幾秒就卸，不跟會後高精度逐字稿搶記憶體。0＝照舊。
DUAL_MAP_CPU_KEEP_ALIVE = int(os.environ.get("PI5_DUAL_MAP_CPU_KEEP_ALIVE", "20"))
# 輪流 NPU 模式這場用 Whisper (NPU 錄音中是 Whisper 的，4B 不能預先整理)：錄音中改用 CPU qwen2.5:3b 預先整理 (只做 SUMMARY_DUAL_LANGS)。
# 2 執行緒、runner 綁 CPU 2、3＋nice 10 (同 sv_worker；pipewire／bluetoothd 在 CPU 0、1)，錄音中留著 (每段約 5 分鐘才來，
# 不每段重開又重綁)；錄完 4 執行緒的請求 Ollama 會換新 runner。CLAUDE.md「錄音中禁止 CPU 推論」的例外，要先量藍牙：
# 12-07 .228 藍牙 30 分 (GS3→耳麥，Whisper-Medium＋auto) 錄音中連續 CPU 推論 → 見 RESULTS。預設關 (待 Andrew 決定)，
# PI5_SUMMARY_PREMAP_WHISPER_CPU=1／true／on／yes 開。
SUMMARY_PREMAP_WHISPER_CPU = os.environ.get("PI5_SUMMARY_PREMAP_WHISPER_CPU", "0").strip().lower() in ("1", "true", "on", "yes")
PREMAP_CPU_THREADS = 2
PREMAP_CPU_KEEP_ALIVE = 600
PREMAP_CPU_PIN_S = 2.0
PREMAP_CPU_TRIES = 2     # 錄音中 CPU 預先整理一段寫壞就重寫，最多試幾次


def cpu_should_take_last(hailo_secs: List[float], cpu_secs: List[float], hailo_elapsed: Optional[float]) -> bool:
    """只剩一段時 CPU 要不要接：CPU 做一段的時間 < Hailo 做完手上那段 (hailo_elapsed = 已做了幾秒，None = 閒著) 再做一段的時間。"""
    h = sum(hailo_secs) / len(hailo_secs) if hailo_secs else DUAL_MAP_HAILO_PRIOR_S
    c = sum(cpu_secs) / len(cpu_secs) if cpu_secs else DUAL_MAP_CPU_PRIOR_S
    remaining = 0.0 if hailo_elapsed is None else max(0.0, h - hailo_elapsed)
    return c < remaining + h


def dual_map_extra(secs: float, hailo_secs: List[float], cpu_secs: List[float], shared: bool) -> float:
    """4B＋CPU 兩路分段整理時 Hailo 那一路多花 secs 秒 (逐段重寫、CPU 交回的段)，整體晚多少。shared＝CPU 那一路還在做、
    也還有段可拿：兩路一起把剩下的段做完，只晚 secs×c/(h+c) (h、c＝兩路每段秒數；Hailo 那段不含載入模型)；否則晚 secs。
    12-05 .228 Whisper 60 分 (aecadcb)：CPU 交回一段時照 Hailo 平均加 177.8 s (第一段含載入 4B 約 100 s)、第 11 段重寫再加
    48 s → 網頁預估約 754、實際 586 s，在 92%「剩 178 秒」時就做完；照這裡算 528＋47.9＋26.5 ≈ 602 s。"""
    if not shared:
        return secs
    h = statistics.median(hailo_secs) if hailo_secs else float(SUMMARY_MAP_SEC_PER_CHUNK)
    c = statistics.median(cpu_secs) if cpu_secs else DUAL_MAP_CPU_PRIOR_S
    return secs * c / (h + c)


def inflight_eta(now: float, hailo_t0: Optional[float], hailo_loading: bool, hailo_secs: List[float],
                 cpu_t0s: List[float], cpu_secs: List[float]) -> float:
    """分段整理最後 (每段都已經有人在做) 還要多久：兩路手上那段照各路每段平均秒數 (Hailo 不含載入) 還剩多少，取最大 (至少 0)；
    Hailo 那段還在載入模型就再加 LLM_LOAD_EST_S。總預估偏低時網頁原本停在「剩 1 秒」(12-06 .228 Whisper 30 分：
    預估 303 s、實際 327 s，94%「剩 1 秒」約 30 s；最後一段 4B 剛做 61 s、平均 79 s → 這裡算剩 18 s)。"""
    # 中位數：偶爾一段重寫 (多一倍時間) 不把平均拉高 (12-06 SV 30 分預先整理 5 段 78.7–91.4 s、其中 1 段重寫 174.4 s)
    h = statistics.median(hailo_secs) if hailo_secs else float(SUMMARY_MAP_SEC_PER_CHUNK)
    c = statistics.median(cpu_secs) if cpu_secs else DUAL_MAP_CPU_PRIOR_S
    rem = [0.0]
    if hailo_t0 is not None:
        rem.append(h + (LLM_LOAD_EST_S if hailo_loading else 0.0) - (now - hailo_t0))
    rem += [c - (now - t0) for t0 in cpu_t0s]
    return max(rem)


# 英文長會議組紀要前，每段重點裡數字／專有名詞多的條目排前面 (summary_utils.dense_lines_first)；PI5_SUMMARY_EN_DENSE_FIRST=0／false／off／no 關。
# 12-06 .228 英文 30 分同一份逐字稿 3 輪 4B 輸出離線重放 (replay_assemble.py)：紀要 facts 128／134／139 → 139／150／143、topic 1.0 不變。
SUMMARY_EN_DENSE_FIRST = os.environ.get("PI5_SUMMARY_EN_DENSE_FIRST", "1").strip().lower() not in ("0", "false", "off", "no")
EN_4B_SEC_PER_CHAR = 0.0173   # 英文 4B 逐段 (只有 Hailo) 每字秒數，見 estimate_summary_seconds
EN_4B_DUAL_SEC_PER_CHAR = 0.0094   # 英文 4B＋CPU 兩路 (PI5_SUMMARY_DUAL_LANGS 有 en 時) 每字秒數
# 中文 4B 逐段只有 Hailo 一路 (12-07 起兩路預設關) 每字秒數，不含載入 4B：.228 Whisper 30 分 (約 6,000 字、6 段送 LLM、2 段重寫) 739.6 s
# 扣載入約 70 s ≈ 0.11；藍牙 30 分 4B 做 6 段 (5,975 字) 620 s ≈ 0.092；WH60 A 4B 做 12 段 (12,487 字) 1,127 s ≈ 0.085 → 0.095。
# 原本落到 1.7B 的 0.034×1.25：30 分估 327 s，實際 740 s，網頁剩餘時間少一半以上。
ZH_4B_SEC_PER_CHAR = 0.095
LLM_LOAD_EST_S = 70.0   # 輪流 NPU 模式錄完重新載入 qwen3:4b (.228 實測 67–74 s；.229 16 GB 主機較快)
# 短會議 (不超過單次上限) 也切兩半、4B＋CPU 兩路同時抽重點 (2026-12-05 .228 short_dual_ab／ab2，中文 3／5 分逐字稿 665–1057 字)：
# 4B 單次整理 107–162 s (約 2 token/s 寫 250–340 token)，比 10 分會議分段兩路還慢；切兩半 (本程式路徑，5 份×2 輪) 40–75 s，
# 紀要寫到的 fixture 事實 (只算逐字稿有的) 0.615 vs 單次 0.592，recap 都 1.0。4B 每段約 70 s、CPU 約 60 s，跟段長關係小 (看輸出長度)：
# 切 3 段 (每段 400 字) 時有一路要連做兩段 → 100–130 s，不比單次快，所以固定兩段。
# 這個字數以上才切 (3 分會議約 665 字；更短的沒量過)；0＝關 (PI5_SUMMARY_SHORT_SPLIT_MIN=0)。
SUMMARY_SHORT_SPLIT_MIN = int(os.environ.get("PI5_SUMMARY_SHORT_SPLIT_MIN", "500"))


def short_split_chunk(transcript: str, lang: str, big_model: bool, dual_ok: bool) -> int:
    """短會議改成分段兩路時的每段字數 (切兩半)；0＝照舊單次整理。只在中文 (兩路只開中文)、紀要模型是 4B (1.7B 沒量過)、
    兩路可用 (只有 4B 一路逐段寫沒量過)、切完正好 2 段要交給 LLM (結尾總結直接用原句的那段不算) 時。"""
    text = (transcript or "").strip()
    if SUMMARY_SHORT_SPLIT_MIN <= 0 or not (SUMMARY_DUAL_MAP and lang == "zh" and big_model and dual_ok):
        return 0
    if not SUMMARY_SHORT_SPLIT_MIN <= len(text) <= LANG_LIMITS[lang]["single_max"]:
        return 0
    chunk = math.ceil(len(text) / 2) + 20
    pieces = split_with_recap(text, chunk)
    verbatim_recap = len(pieces) > 1 and is_recap_chunk(pieces[-1]) and len(pieces[-1]) <= SUMMARY_RECAP_VERBATIM_MAX
    return chunk if len(pieces) - int(verbatim_recap) == 2 else 0


def estimate_summary_seconds(chars: int, hierarchical: bool, dual: bool = False, big_model: bool = False,
                             lang: str = "zh", load_s: float = 0.0) -> float:
    """紀要預估秒數 (進度條用)。舊式 max(25, 字數/1400×16)：5 分 (約 1,050 字) 估 25 s、實際 74–126 s，進度條 25 s 就到 96% 然後停一分多鐘。
    .228 實測 (2026-11-14／15，Hailo qwen3:1.7b 約 4.2 token/s)：單次整理 5 分 (約 1,055 字) 11 份 74–126 s、平均 95 s ≈ 0.09 s／字；
    逐段只用 Hailo (11-14 的 14 場，10／15／30／45／120／240 分)：最小平方 1.0 s＋0.034 s／字，誤差 −24～＋22 s；
    逐段＋兩路同時 (dual)：10 分 3 段 71 s、30 分 7 段 146–148 s、120 分 24 段 561 s、240 分 46 段 1,138 s ≈ 30 s＋每 1,100 字 24 s。
    big_model (qwen3:4b，約 2 token/s)：12-01／02 .228 實測 llm_duration，10 分 3 段＋CPU 兩路 88–108 s (上式 77 s) → ×1.25；
    單次整理的時間看輸出長度、跟字數關係小：中日文 140–173 s、外語 (英文紀要) 扣掉載入 74–103 s，上式差到 2 倍以上 → 固定值。
    load_s：要先載入模型 (輪流 NPU 模式，見 _llm_must_load_now)；10 分 3 段含載入 148–193 s、外語單次含載入 141–171 s。
    12-03 以前進度條只用上式：輪流模式 3 分約 57 s 就到 96%，實際 170–210 s。"""
    if hierarchical and dual:
        est = 30.0 + chars / 1100.0 * 24.0
    elif hierarchical:
        est = max(25.0, chars * 0.034)
    else:
        est = max(25.0, chars * 0.09)
    if big_model and hierarchical and dual and lang != "zh":
        # 英文 4B＋CPU 兩路 (PI5_SUMMARY_DUAL_LANGS 加 en 才會開)：12-06 .228 dual_en_ab2 en_30min (約 21,400 字) 4 次 195–213 s
        # ≈ 0.0094 s／字；照下面中文兩路的式子會估 768 s
        est = max(25.0, chars * EN_4B_DUAL_SEC_PER_CHAR)
    elif big_model and hierarchical and dual:
        # 4B＋CPU 兩路 (12-05 .228 實測擬合)：不載入 10 分 (2,140 字) 88–108 s、30 分 (6,047 字) 221–246 s
        # (舊式 ×1.25 估 96／202 s：30 分網頁在 94%「剩 1 秒」停約 70 s)；60 分預先整理後剩 1,565 字 72 s。
        est = 23.5 + chars * 0.0348
    elif big_model and hierarchical and lang != "en":
        est = max(25.0, chars * ZH_4B_SEC_PER_CHAR)
    elif big_model and hierarchical and lang == "en":
        # 英文 4B 逐段只有 Hailo 一路 (CPU 那一路只開中文)，每段 3200 字、4B 每段 35–76 s (看輸出長度)。
        # 12-06 .228 英文 30 分 (meeting_gen_en，21,388 字、7 段送 LLM)：扣掉載入共 370 s ≈ 0.0173 s／字；同測資錄音中預先整理
        # 4 段 (2,993–3,165 字) 37.9–64.2 s ≈ 0.0170 s／字。原本照中文 1.7B 的 0.034 s／字 ×1.25 估 909 s (網頁剩餘時間一路多一倍)。
        est = max(25.0, chars * EN_4B_SEC_PER_CHAR)
    elif big_model:
        est = est * 1.25 if hierarchical else (95.0 if lang == "en" else 145.0)
    if big_model and hierarchical and load_s > 0:
        # 要先載入 4B 時 4B 那一路＝載入＋整理第一段 (載入時 CPU 也變慢，先做完的是 CPU)，短會議切兩半也要這麼久：
        # 12-05 .228 輪流模式 Whisper-Medium 3／5／10 分實際 152.5／148.9／157.6 s、上式 125.6／135.9／165.1 s → 段落下限 80 s
        est = max(est, 80.0)
    return est + load_s


def premap_reusable(notes: List[str], prefix: str, pre_lang: str, transcript: str, lang: str) -> bool:
    """錄音中預先整理的段能不能沿用：錄完的逐字稿前段跟預先整理時相同、語言相同 (分段整理與進度條預估用同一個判斷)。"""
    return bool(notes and prefix and transcript.startswith(prefix) and pre_lang == lang)


def _hailo_summary_model() -> str:
    """紀要用的 Hailo 模型名稱 (進度條預估用)；查不到回空字串。"""
    try:
        import llm_backend
        return llm_backend.hailo_model()
    except Exception as e:
        print(f"[MeetingMinutes] 查不到 Hailo 模型名稱: {e}")
        return ""


_HAILO_SWAP_DONE = threading.Event()   # 換 Hailo 模型 (選項 B) 的背景工作做完；紀要開始前等它
_HAILO_SWAP_DONE.set()
_HAILO_SWAP_SEQ = [0]                  # 第幾次換模型：只有最新那次做完才 set _HAILO_SWAP_DONE (閒置換回 1.7B 與錄音結束換 4B 重疊時)
HAILO_SWAP_WAIT_SEC = 180.0
# 選項 B 閒置時常駐錄音中模型 (12-04 Andrew：demo 即時翻譯「中英雙向用 1.7B」)：會議整理完、Hailo LLM 閒置 HAILO_IDLE_LIVE_SEC 秒後，
# 背景先換回錄音中模型 (1.7B)；服務啟動也先載 1.7B。下一場錄音開始不必等換模型。
# 12-04 .228 選項 B 驗證：錄音開始才 4B→1.7B (重置＋載入約 38 s，還遇到一次斷線)，前 10 段翻譯 116–205 s 才出來。
# 代價：閒置時的會後翻譯／潤稿／重新整理紀要用 1.7B (錄音結束照舊換 4B 寫紀要)。PI5_HAILO_IDLE_LIVE=0／false／off／no 關。
HAILO_IDLE_LIVE = os.environ.get("PI5_HAILO_IDLE_LIVE", "1").strip().lower() not in ("0", "false", "off", "no")
HAILO_IDLE_LIVE_SEC = float(os.environ.get("PI5_HAILO_IDLE_LIVE_SEC", "90"))
_IDLE_LIVE_POLL_SEC = 10.0
_idle_live_thread: Optional[threading.Thread] = None


def idle_live_enabled() -> bool:
    """選項 B (有設 PI5_HAILO_MODEL_LIVE 且和紀要模型不同) 而且閒置常駐錄音中模型沒關。"""
    import llm_backend
    return HAILO_IDLE_LIVE and bool(llm_backend.HAILO_MODEL_LIVE) and llm_backend.HAILO_MODEL_LIVE != llm_backend.HAILO_MODEL


def _hailo_live_preloaded() -> Optional[str]:
    """選項 B 閒置時已換回錄音中模型：回傳模型名稱；否則 None。"""
    import llm_backend
    if idle_live_enabled() and llm_backend.hailo_model() == llm_backend.HAILO_MODEL_LIVE:
        return llm_backend.HAILO_MODEL_LIVE
    return None


def _schedule_idle_live_swap() -> None:
    """會議整理結束 (任何路徑) 時呼叫：背景等到沒在錄音、紀要模型載完、Hailo LLM 閒置 HAILO_IDLE_LIVE_SEC 秒，再換回錄音中模型。
    已經是錄音中模型、或新的錄音開始了 (錄音開始自己會換) 就結束。同時只跑一個。"""
    global _idle_live_thread
    if not idle_live_enabled():
        return
    if _idle_live_thread is not None and _idle_live_thread.is_alive():
        return
    import llm_backend

    def run() -> None:
        while True:
            time.sleep(_IDLE_LIVE_POLL_SEC)
            if llm_backend.hailo_model() == llm_backend.HAILO_MODEL_LIVE or _recording_active():
                return
            if not _HAILO_SWAP_DONE.is_set():
                continue
            idle = llm_backend.hailo_idle_seconds()
            if idle is not None and idle < HAILO_IDLE_LIVE_SEC:
                continue
            if (m := _switch_hailo_phase(True)):
                print(f"[MeetingMinutes] 閒置 {HAILO_IDLE_LIVE_SEC:g} s：先換回錄音中模型 {m}，下一場錄音不必等換模型")
            return

    _idle_live_thread = threading.Thread(target=run, daemon=True, name="hailo-idle-live")
    _idle_live_thread.start()


def _wait_reset_idle(timeout: float) -> bool:
    """等正在跑的 NPU 群組重置結束 (最多 timeout 秒)；結束回傳 True。"""
    import npu_share
    end = time.monotonic() + timeout
    while npu_share._reset_state["running"]:
        if time.monotonic() > end:
            return False
        time.sleep(1.0)
    return True


def _swap_hailo_model(live: bool, seq: Optional[int] = None) -> None:
    """背景執行緒：載入新的 Hailo 模型，兩個方向都先重置群組 (重啟 hailo-ollama) 再載入。
    12-02 .228 直接要 hailo-ollama 換模型：錄音結束 1.7B→4B 0/2 成功 (載入途中 HAILO_COMMUNICATION_CLOSED，之後連 1.7B 也載不起來)、
    錄音開始 4B→1.7B 6/7 (失敗那次同時語言防護的 Whisper 在載入，先浪費約 20 s 再重置 35 s)；重置後再載入 6/6 成功。
    重置只在重啟 hailo-ollama 那幾秒暫停 STT 子行程，總時間和直接換成功時差不多 (1.7B 約 38 s、4B 約 74 s)。"""
    import llm_backend
    import npu_share
    prewarm = lambda: llm_backend.prewarm_hailo(wait_ready_sec=60.0, timeout=240.0)
    try:
        ok = npu_share.reset_now(f"換 Hailo 模型 ({llm_backend.hailo_model()})", prewarm)
        # 已有重置在跑 (例如閒置換回 1.7B 還沒做完，就又錄完要換 4B)：等它結束再換一次，不然紀要會用錯的模型
        if not ok and seq is not None and seq == _HAILO_SWAP_SEQ[0] and _wait_reset_idle(HAILO_SWAP_WAIT_SEC):
            ok = npu_share.reset_now(f"換 Hailo 模型 ({llm_backend.hailo_model()}，等前一次重置後重試)", prewarm)
        if not ok:
            print(f"[MeetingMinutes] 換 Hailo 模型 {llm_backend.hailo_model()}：群組重置沒有完成 (已有重置在跑或重啟失敗)")
    finally:
        if seq is None or seq == _HAILO_SWAP_SEQ[0]:   # 較早的那次做完不算 (後面又換了)
            _HAILO_SWAP_DONE.set()


def _switch_hailo_phase(live: bool) -> Optional[str]:
    """選項 B (PI5_HAILO_MODEL_LIVE，見 llm_backend.set_hailo_live_phase)：錄音開始／結束換 Hailo 模型，換了就在背景載入
    (_swap_hailo_model；紀要開始前等 _HAILO_SWAP_DONE)。沒設 LIVE 時不做事，回傳 None。"""
    import llm_backend
    if not llm_backend.set_hailo_live_phase(live):
        return None
    _HAILO_SWAP_DONE.clear()
    _HAILO_SWAP_SEQ[0] += 1
    threading.Thread(target=_swap_hailo_model, args=(live, _HAILO_SWAP_SEQ[0]), daemon=True, name="hailo-swap").start()
    return llm_backend.hailo_model()


def _alt_npu_mode() -> bool:
    """輪流 NPU 模式 (switch.sh npu alt：hailo-ollama 不在群組、LLM keep_alive > 0)；共用模式與舊的用完即卸都不是。"""
    import llm_backend
    from npu_share import shared_group
    return not shared_group() and llm_backend.HAILO_KEEP_ALIVE > 0


# P223 #2：開錄預載的 hold(600, warm) 和上一場收尾的 hold(None) 誰先做沒有保證 (stt_worker._lock 不是先到先得)。
# 兩邊都在這把鎖裡做、預載每次加序號；收尾只在序號沒變 (之後沒有新的預載) 而且沒有新一場時才 hold(None)。
_GUARD_HOLD_LOCK = threading.Lock()
_GUARD_HOLD_SEQ = [0]


def _reset_lang_guard_hold(owner: Any, seq: int) -> bool:
    """上一場收尾：之後沒有新的開錄預載 (序號沒變)、owner 也沒有新一場的 guard 時，stt_worker 閒置改回預設。回傳有沒有做。"""
    from stt_worker import stt_worker
    with _GUARD_HOLD_LOCK:
        if _GUARD_HOLD_SEQ[0] != seq or getattr(owner, "_lang_guard", None) is not None:
            return False
        stt_worker.hold(None)
        return True


def lazy_npu_on_first_need(guard: Any, loop: asyncio.AbstractEventLoop,
                           ensure_npu: Callable[[], Optional[threading.Thread]],
                           premap_task: Callable[[], Optional["asyncio.Task[Any]"]],
                           wait_s: float = LANG_GUARD_PREMAP_STOP_WAIT,
                           release_wait_s: float = LANG_GUARD_RELEASE_WAIT) -> Callable[[], None]:
    """給 ForeignLangGuard.on_first_need 的回呼 (提案 svauto-lazy-npu)：在背景執行緒依序
    ① 取消進行中的錄音中預先整理 (premap_task 回傳要停的那個；輪流模式下它用 NPU 上的 LLM；請求在第一個字前失敗時 llm_backend 會重試，
       hailo-ollama 重啟後重試會把 4B 載回 NPU (約 70 s、keep_alive 1800 s)，Whisper 就開不了 NPU)；
    ② ensure_npu() 卸 LLM (同開錄時的 _ensure_npu_for_whisper；llm_released 變 True 後預先整理不再送 Hailo、錄音中翻譯照舊不開)，
       回傳卸 LLM 的執行緒就等它做完 (最多 release_wait_s)：不等的話 Whisper 會和重啟 hailo-ollama 同時開始，
       LLM 本來就不在 NPU 上時 Whisper 先載好又被重啟踢掉重載 (12-23 v46)，LLM 在 NPU 上時第一次載入必失敗 (hold warm failed)；
    ③ 先載 Whisper (_warm_whisper_for_lang_guard，載好設 guard.whisper_ready)。
    回呼本身在即時切片執行緒裡被叫，只開執行緒就回傳，不擋即時稿。"""
    def worker() -> None:
        try:
            task = premap_task()
        except Exception as e:   # noqa: BLE001 — Mac P240 R6：拿不到就當沒有預先整理 (照樣卸 LLM、載 Whisper)
            print(f"[MeetingMinutes] 第一次要比對外語：查錄音中預先整理失敗：{e!r}")
            task = None
        if task is not None and not task.done():
            async def _cancel() -> None:
                task.cancel()
                await asyncio.wait({task}, timeout=wait_s)
            try:
                asyncio.run_coroutine_threadsafe(_cancel(), loop).result(timeout=wait_s + 2.0)
                print("[MeetingMinutes] 第一次要比對外語：停掉錄音中預先整理 (LLM 要讓出 NPU)")
            except Exception as e:   # noqa: BLE001 — 取消不了也照樣卸 LLM (比對比預先整理重要)
                print(f"[MeetingMinutes] 第一次要比對外語：停錄音中預先整理失敗，照樣卸 LLM：{e!r}")
        if getattr(guard, "tail_only", False):
            # Mac P240 低1：錄音最後幾片才第一次要比對時，等完取消預先整理可能已錄完 (錄完會先 _switch_hailo_phase、紀要要用 LLM)；
            # 這時再重啟 hailo-ollama 會撞上紀要的第一個 LLM 請求。尾端不再比對 (tail_only)，不卸 LLM；
            # _warm_whisper_for_lang_guard 照叫 (它自己看 tail_only 就不載，P221 #4，並設 whisper_ready)
            print("[MeetingMinutes] 第一次要比對外語時錄音已結束：不卸 LLM (紀要要用 LLM)")
        else:
            print("[MeetingMinutes] 第一次要比對外語：卸 LLM、載 Whisper")
            rel = ensure_npu()
            if isinstance(rel, threading.Thread):
                rel.join(timeout=release_wait_s)
                if rel.is_alive():
                    print(f"[MeetingMinutes] 第一次要比對外語：卸 LLM 超過 {release_wait_s:.0f} s 還沒做完，照樣載 Whisper (會重試)")
        _warm_whisper_for_lang_guard(guard)

    def fire() -> None:
        threading.Thread(target=worker, daemon=True, name="lang-guard-npu").start()
    return fire


def _warm_whisper_for_lang_guard(guard: Any = None, tries: int = 6, wait_s: float = 3.0) -> bool:
    """SenseVoice＋語系自動錄音開始：Whisper 閒置不放開 NPU (LANG_GUARD_HOLD_SEC) 並先載好。
    輪流模式的 LLM 是在背景執行緒卸的 (_release_llm_for_recording)，剛開錄時 NPU 可能還被 hailo-ollama 拿著 → 開不了就每 wait_s 秒再試，
    最多 tries 次；都不行就照舊第一次比對時才載入 (閒置設定照樣生效)。回傳最後是否載好。
    做完 (成功或放棄) 都設 guard.whisper_ready：之前要比對的片先跳過 (ForeignLangGuard.defer)，之後當場比對並補前面跳過的。"""
    from stt_worker import stt_worker
    try:
        for i in range(max(1, tries)):
            if getattr(guard, "tail_only", False):   # P221 #4：錄音已結束 (錄完已 hold(None))，別再用 hold(600) 蓋回去
                print("[MeetingMinutes] 錄音已結束，不再重試先載 Whisper")
                return False
            with _GUARD_HOLD_LOCK:
                _GUARD_HOLD_SEQ[0] += 1
                ok = stt_worker.hold(LANG_GUARD_HOLD_SEC, warm=True)
                if ok and getattr(guard, "tail_only", False):   # 載好的同時錄音剛結束：閒置改回預設
                    stt_worker.hold(None)
            if ok:
                return True
            if i + 1 < tries:
                time.sleep(wait_s)
        print(f"[MeetingMinutes] 開錄先載 Whisper 沒成功 ({tries} 次)，照舊第一次比對時才載入")
        return False
    finally:
        ready = getattr(guard, "whisper_ready", None)
        if ready is not None:
            ready.set()


def _release_llm_for_recording(metrics: Dict[str, Any]) -> threading.Thread:
    """輪流模式 (switch.sh npu alt)：錄音開始時在背景卸掉常駐的 LLM，讓 Whisper 開得了 NPU (npu_share.release_llm_for_recording)。
    回傳背景執行緒 (開錄時不等；第一次要比對外語時 lazy_npu_on_first_need 等它做完再載 Whisper)。"""
    def run() -> None:
        try:
            import npu_share
            if npu_share.release_llm_for_recording():
                metrics["npu_llm_released"] = True
        except Exception as e:
            print(f"[MeetingMinutes] 錄音開始卸 LLM 失敗: {e}")
    th = threading.Thread(target=run, daemon=True, name="npu-release-llm")
    th.start()
    return th


def _llm_must_load_now(metrics: Dict[str, Any]) -> bool:
    """輪流 NPU 模式下這場紀要要先載入 LLM：錄音開始卸掉了 (npu_llm_released)，或 LLM 不在 NPU 上
    (服務啟動後還沒用過 (不預熱)、閒置超過 keep_alive 被 hailo-ollama 卸了，見 npu_share.alternate_llm_resident)。共用模式一律 False。
    12-05 .228：30 分 SenseVoice 那場錄音前 4B 已閒置 30 分 (keep_alive 1800 s) 被卸，紀要第 1 段含載入 170 s，原本這裡回 False
    → 進度條沒算載入 (估 202、實際 332 s)、也沒寫「先載入」。"""
    try:
        from npu_share import alternate_llm_resident, shared_group
        if shared_group():
            return False
        return bool(metrics.get("npu_llm_released")) or not alternate_llm_resident(margin_s=0.0)
    except Exception as e:
        print(f"[MeetingMinutes] 查不到 LLM 是否常駐: {e}")
        return False


def _recording_active() -> bool:
    """任何錄音路徑 (會議錄音、即時口譯串流) 正在錄音。"""
    try:
        from voice_streaming import is_any_recording_active
    except ImportError as e:
        print(f"[MeetingMinutes] 無法檢查錄音狀態，CPU 整理那一路不啟動: {e}")
        return True
    return is_any_recording_active()


def summary_may_use_cpu(lang: str, hierarchical: bool = True) -> bool:
    """紀要整理會不會用到 CPU：兩路同時 (中文長會議逐段整理)、或 Hailo 不是首選／不可用 (退回 CPU Ollama)。
    不會用到時 main.py 在整理的同時就開始高精度逐字稿 (CPU)，不必等紀要做完。
    hierarchical=False (短會議單次整理) 不會開 CPU 那一路。"""
    import llm_backend
    if SUMMARY_DUAL_MAP and lang in SUMMARY_DUAL_LANGS and hierarchical:
        return True
    return not (llm_backend.PREFERRED_BACKEND == "hailo" and llm_backend.is_backend_healthy(llm_backend.HAILO_BACKEND))


async def premap_cpu_notes(piece: str, idx: int, lang: str, should_stop: Callable[[], bool]) -> Optional[str]:
    """輪流模式 Whisper 錄音中用 CPU 預先整理一段 (SUMMARY_PREMAP_WHISPER_CPU)：只用 CPU Ollama (不退回 Hailo)、2 執行緒，
    runner 綁 CPU 2、3＋nice 10 (請求進行中每 PREMAP_CPU_PIN_S 秒看一次有沒有新開的 runner)。
    寫壞 (沒有重點，或中文長段只剩一點點，同 CPU 那一路的判斷) 先重寫一次 (qwen2.5:3b 寫壞多半是隨機照抄範例標籤：
    12-07 .228 同一段跑 3 次 1 次寫好、2 次「- 教育訓練：- 客戶訂單：- 預算：…」；錄音中 CPU 閒著，每 1000 字約 287 s 才來一段)；
    還是寫壞、失敗、錄音結束中止 → 回傳 None＝停止預先整理 (錄完從這段起由 4B＋CPU 兩路照常整理)。"""
    lim = LANG_LIMITS[lang]
    for attempt in range(PREMAP_CPU_TRIES):
        text = await _premap_cpu_once(piece, idx, lang, should_stop)
        if text is None:
            return None
        kept = compact_notes(text, max_len=lim["note_len"], source=piece)
        if kept and not (lang == "zh" and len(piece) >= MAP_RETRY_SOURCE_MIN and len(kept) < MAP_RETRY_KEPT_MIN):
            return text
        print(f"[MeetingMinutes] 錄音中 CPU 預先整理第 {idx} 段沒有寫出重點 (整理完 {len(kept)} 字)"
              f"{'，重寫一次' if attempt + 1 < PREMAP_CPU_TRIES else '，停止預先整理'}")
    return None


async def _premap_cpu_once(piece: str, idx: int, lang: str, should_stop: Callable[[], bool]) -> Optional[str]:
    """premap_cpu_notes 的一次請求 (runner 綁 CPU 2、3)；失敗或中止回傳 None。"""
    import llm_backend
    pinned: set = set()
    done = asyncio.Event()

    async def pin_loop() -> None:
        while not done.is_set():
            new = await asyncio.to_thread(llm_backend.pin_cpu_runners, "2,3", 10, pinned)
            if new:
                print(f"[MeetingMinutes] 錄音中 CPU 預先整理：runner {new} 綁 CPU 2,3、nice 10")
            try:
                await asyncio.wait_for(done.wait(), timeout=PREMAP_CPU_PIN_S)
            except asyncio.TimeoutError as _exc:
                _log.debug("premap pin loop：%s", _exc)

    pin_task = asyncio.create_task(pin_loop())
    try:
        text, _backend, stopped = await stream_map_notes_cpu(
            map_user_prompt(piece, idx, 0, lang), lang=lang, should_stop=should_stop,
            cpu_only=True, cpu_threads=PREMAP_CPU_THREADS, keep_alive=PREMAP_CPU_KEEP_ALIVE)
    except LLMError as e:
        print(f"[MeetingMinutes] 錄音中 CPU 預先整理第 {idx} 段失敗，停止預先整理: {e}")
        return None
    finally:
        done.set()
        await pin_task
    if stopped:
        return None
    return text or ""


def live_translate_allowed(alt: bool, llm_resident: Optional[Callable[[], bool]]) -> bool:
    """這場能不能邊錄邊翻 (LLM 翻譯)：共用 NPU 模式一律可以；輪流模式只有 LLM 還留在 NPU 時可以
    (llm_resident()：即時稿不用 NPU、沒有為 Whisper 卸掉 LLM；沒給＝不知道，當作不行)。"""
    return not alt or (llm_resident is not None and bool(llm_resident()))


def premap_alt_route(live_engine: Optional[str], llm_released: bool, lang: str, cpu_now: bool) -> str:
    """輪流模式錄音中預先整理這一段怎麼做：'wait' 引擎還沒定 (不知道收音來源)；'hailo' 即時稿不用 NPU (SenseVoice／Qwen3-ASR)、NPU 上是常駐的 LLM；
    'cpu' 這場用 Whisper、改用 CPU (SUMMARY_PREMAP_WHISPER_CPU，只做 SUMMARY_DUAL_LANGS)；
    'stop_whisper'／'stop_lang'／'stop_lang_cpu' 停止 (用 Whisper 時送 Hailo 會把 LLM 載回 NPU，Whisper 開不了)。"""
    if live_engine is None:
        return "wait"
    if cpu_now or live_uses_npu(live_engine) or llm_released:
        if not SUMMARY_PREMAP_WHISPER_CPU:
            return "stop_whisper"
        return "cpu" if lang in SUMMARY_DUAL_LANGS else "stop_lang_cpu"
    return "hailo" if premap_alt_lang_ok(lang) else "stop_lang"


def _dual_map_available() -> bool:
    """Hailo 是首選且可用、CPU Ollama 也可用時才兩路同時整理 (Hailo 掛掉時 stream_map_notes 本來就退回 CPU)。"""
    import llm_backend
    return (llm_backend.PREFERRED_BACKEND == "hailo" and llm_backend.is_backend_healthy(llm_backend.HAILO_BACKEND)
            and llm_backend.is_backend_healthy(llm_backend.CPU_BACKEND))


async def stream_map_notes_cpu(prompt: str, lang: str = "zh", should_stop: Optional[Callable[[], bool]] = None,
                               cpu_only: bool = False, cpu_threads: Optional[int] = None,
                               keep_alive: int = DUAL_MAP_CPU_KEEP_ALIVE):
    """CPU Ollama 那一路的逐段抽重點。should_stop() 變真 (開始錄音) 時取消請求 (關閉連線 Ollama 就停止生成，
    CPU 預填一段約 40 s 沒有 token，所以另外每 DUAL_MAP_POLL_S 秒檢查一次)。回傳 (文字, backend, 是否被中止)。
    cpu_only／cpu_threads／keep_alive：輪流模式 Whisper 錄音中預先整理用 (不退回 Hailo、2 執行緒、runner 留著)。"""
    from contextlib import aclosing
    lim = LANG_LIMITS.get(lang, LANG_LIMITS["zh"])

    async def consume():
        acc, backend = "", None
        async with aclosing(aiter_chat_stream(prompt, system=lim["map_sys"], temperature=0.2,
                                              num_predict=160 if lang == "zh" else 220, timeout=180.0,
                                              cpu_first=True, cpu_keep_alive=keep_alive,
                                              cpu_only=cpu_only, cpu_threads=cpu_threads)) as stream:
            async for tok, _done, b in stream:
                backend = b
                if tok:
                    acc += tok
                    if map_notes_complete(acc, max_len=lim["note_len"]):
                        break
        return acc.strip(), backend

    task = asyncio.ensure_future(consume())
    while not task.done():
        await wait_or_stop(task, DUAL_MAP_POLL_S)
        if not task.done() and should_stop is not None and should_stop():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError as _exc:
                _log.debug("meeting_minutes.py:203 略過：%s", _exc)
            return "", None, True
    text, backend = task.result()
    return text, backend, False


async def stop_and_wait(task: "asyncio.Future[Any]", what: str) -> None:
    """停掉自己開的背景工作並等它收完。不直接 await 它：外面整個被取消 (按「取消」) 的 CancelledError
    會和它自己的混在一起被吃掉，錄音那條工作就接著做下去 (12-25)。"""
    task.cancel()
    await asyncio.wait({task})
    if not task.cancelled() and task.exception():
        print(f"[MeetingMinutes] {what}結束時出錯: {task.exception()}")


async def wait_or_stop(task: "asyncio.Future[Any]", timeout: float) -> None:
    """等 task 最多 timeout 秒。外面整個被取消 (按「取消」) 時一起停掉它：asyncio.wait 不會停裡面的工作，
    CPU 上的模型會一直寫到完，撞上下一場錄音 (12-25)。"""
    try:
        await asyncio.wait({task}, timeout=timeout)
    except asyncio.CancelledError:
        task.cancel()
        raise


def post_process_minutes(raw_markdown: str, transcript: str) -> str:
    """紀要 (內部格式) 的後處理：錄完整理與「重新整理紀要」共用 (原本兩處各寫一份同樣的 14 步)。"""
    raw_markdown = _safe_post(expand_en_month_abbr, raw_markdown, transcript)   # 「Mar 15」→「March 15」(逐字稿有全名才換)
    raw_markdown = _safe_post(prefer_transcript_terms, raw_markdown, transcript)   # 「質量」→「品質」(逐字稿講台灣用語才換)
    raw_markdown = _safe_post(ground_todo_table, raw_markdown, transcript)   # 待辦的負責人／時間必須出自逐字稿
    raw_markdown = _safe_post(fix_summary_weekdays, raw_markdown, transcript)   # 條目的星期照待辦表更正 (P72，預設開；PI5_SUMMARY_FIX_BULLET_WEEKDAY=0 關)
    raw_markdown = _safe_post(drop_unspoken_years, raw_markdown, transcript)  # 模型自己補的年份 (逐字稿沒說) 拿掉
    raw_markdown = _safe_post(drop_unspoken_dates, raw_markdown, transcript)  # 逐字稿沒講過的日期片語 (P92，預設開；PI5_SUMMARY_DROP_UNSPOKEN_DATES=0 關)
    raw_markdown = _safe_post(strip_unspoken_example_labels, raw_markdown, transcript, MAP_EXAMPLE_LABELS)   # 照抄提示詞範例的標籤
    raw_markdown = _safe_post(strip_topic_name_labels, raw_markdown, transcript)   # 照抄提示詞佔位字的「議題名稱：」(12-07)
    raw_markdown = _safe_post(fill_decisions_from_transcript, raw_markdown, transcript)   # 決議段空白但逐字稿有明講
    raw_markdown = _safe_post(drop_listed_todos_from_summary, raw_markdown)   # 摘要裡已列在待辦表的「待辦事項是…」半句拿掉
    raw_markdown = _safe_post(cut_glued_topic_numbers, raw_markdown)   # 條目尾巴黏著的「第N個議題」
    raw_markdown = _safe_post(drop_placeholder_items, raw_markdown)   # 已有條目的段落裡殘留的「- None」
    raw_markdown = _safe_post(drop_meeting_meta_bullets, raw_markdown)   # 英文的「- Meeting held on…」「- Attendees:」
    raw_markdown = _safe_post(drop_recap_echo_bullets, raw_markdown)   # 摘要裡重述決議／待辦的「總結：…」
    raw_markdown = _safe_post(split_glued_bullets, raw_markdown)   # 黏在同一行的「- A：x - B：y」換行 (12-20)
    # 「決議試／室／市／師」→「決議是」：放在 dedupe 前，改完和摘要重複的會一起被拿掉 (Mac P224 R1：放在後面不冪等)
    raw_markdown = _safe_post(fix_decision_shi, raw_markdown)
    raw_markdown = _safe_post(drop_duplicate_bullets, raw_markdown)   # 摘要與決議寫了同一條
    raw_markdown = _safe_post(tidy_todo_topic_items, raw_markdown)   # 待辦事項「上線測試的部分」→「上線測試」(12-20，挑完列才改字)
    return _safe_post(drop_todo_item_redundancy, raw_markdown)   # 事項格重複的負責人／時間 (「李協理週五回報交期｜李協理｜週五」)


def _safe_post(fn, md: str, *args, **kwargs) -> str:
    """紀要後處理 (補待辦、對照逐字稿…) 出錯時沿用前一步的結果，不讓整份紀要變成「處理失敗」
    (11-04 夜間 3 分鐘實錄：merge_recap_into_minutes 的 IndexError 讓已經寫好的紀要整份丟掉)。"""
    try:
        return fn(md, *args, **kwargs)
    except Exception as e:      # noqa: BLE001 — 後處理只是加分，不能拖垮主流程
        print(f"[MeetingMinutes] 後處理 {getattr(fn, '__name__', fn)} 失敗，沿用前一步: {type(e).__name__}: {e}")
        return md


def map_user_prompt(piece: str, idx: int, total: int, lang: str = "zh") -> str:
    """最後一段是結尾總結 (is_recap_chunk) 時明確告知：總結裡的決議/待辦/負責人是紀要最重要的內容。
    不是總結的最後一段用一般提示：11-16 podcast (沒有總結) 最後一段照「事項與負責人」寫成「- 新興技術應用：-」4 條。
    (有總結的會議，總結段 ≤ SUMMARY_RECAP_VERBATIM_MAX 字時直接用原句、不送 LLM)"""
    is_last_recap = idx == total and total > 1 and is_recap_chunk(piece)
    if lang == "en":
        if is_last_recap:
            return (f"Meeting transcript (part {idx}/{total}, the last part):\n{piece}\n\n"
                    "If it ends with a recap, list the actions and owners from the recap first; otherwise list this part's key points:")
        if total <= 0:
            return f"Meeting transcript (part {idx}):\n{piece}\n\nList this part's key points:"
        return f"Meeting transcript (part {idx}/{total}):\n{piece}\n\nList this part's key points:"
    if lang == "ja":
        if is_last_recap:
            return (f"会議の文字起こし（第 {idx}/{total} 部、最後の部分）：\n{piece}\n\n"
                    "最後にまとめがあれば、まとめにある事項と担当者を先に箇条書きに；なければこの部分の要点を箇条書きに：")
        if total <= 0:
            return f"会議の文字起こし（第 {idx} 部）：\n{piece}\n\nこの部分の要点を箇条書きに："
        return f"会議の文字起こし（第 {idx}/{total} 部）：\n{piece}\n\nこの部分の要点を箇条書きに："
    note = ja_to_zh_note(piece)
    if is_last_recap:
        return (f"會議逐字稿（第 {idx}/{total} 段，會議最後一段）：\n{piece}\n\n"
                f"如果最後有總結，請優先條列總結提到的事項與負責人；沒有總結就條列本段重點{note}：")
    if total <= 0:   # 錄音中預先整理：總段數還不知道
        return f"會議逐字稿（第 {idx} 段）：\n{piece}\n\n請條列本段重點{note}："
    return f"會議逐字稿（第 {idx}/{total} 段）：\n{piece}\n\n請條列本段重點{note}："


MINUTES_SYSTEM_MSG = (
    "你是會議記錄員，只用台灣繁體中文輸出精簡的 Markdown 會議紀要，依序只有三段：## 摘要、## 待辦、## 決議。"
    "規則：摘要依議題分點，每個議題一點，最多 5 點，每點 40 字以內，並寫出該議題的關鍵數字、日期、金額與人名；"
    "待辦用表格「| 事項 | 負責人 | 時間 |」每個待辦一列，最多 4 列，事項 15 字以內、不要抄摘要，沒有待辦就寫一列「| 無 | - | - |」；"
    "決議最多 3 點，每點 30 字以內，沒有就寫「- 無」。若會議最後有總結，以總結內容為準。"
    "不要開場白，不要解釋，不要重複規則，三段寫完就結束。"
)
# 逐段整理提示詞裡的範例標籤（中、英）。逐字稿沒講過卻出現在紀要條目開頭的，由 strip_unspoken_example_labels 拿掉（11-16 podcast）。
# 「Topic name」是英文提示詞裡的佔位字（「each starting with "- Topic name:"」）：外語 6 分 e2e（2026-11-18，德／西／印尼）
# 英文提示詞那段的逐段重點 16 條有 12 條寫成「- Topic name: Social Policy」，照範例標籤同樣處理（逐字稿沒講過才拿掉）。
MAP_EXAMPLE_LABELS = ("教育訓練", "客戶訂單", "預算", "Training", "Customer order", "Budget", "Topic name")
MAP_SYSTEM_MSG = (
    "你是會議記錄員，只用台灣繁體中文條列會議重點。規則：每個議題一行，最多 4 行，每行 35 字以內，"
    "每行以「- 議題名稱：」開頭（例如「- 教育訓練：」「- 客戶訂單：」「- 預算：」），"
    "一定要保留關鍵數字、日期、金額、人名與公司名，並寫出負責人與期限；不要寫會議日期、出席者等與議題無關的內容；"
    "若本段是會議結尾的總結，只列總結提到的事項。不要開場白，不要解釋，不要重複規則，只輸出條列。"
)

# 英文會議用英文紀要 (2026-11-03 使用者指定：紀要跟著逐字稿的語言，不翻譯)。格式與中文版相同，只是段落標題與表頭換成英文；
# 模型輸出後先用 to_internal_sections() 換回內部的中文標題，後處理完再由 localize_minutes() 換回英文。
MINUTES_SYSTEM_MSG_EN = (
    "You are a meeting secretary. Write concise meeting minutes in English only, in Markdown, with exactly three sections "
    "in this order: ## Summary, ## Action Items, ## Decisions. Rules: Summary has one bullet per topic, at most 5 bullets, "
    "each under 25 words, keeping the key numbers, dates, amounts and names; write dates as spoken and never add a year. "
    "Action Items is a table "
    "\"| Item | Owner | Due |\" with one row per action, at most 4 rows, each item under 10 words and not copied from the "
    "summary; if there are none, write one row \"| None | - | - |\". Decisions has at most 3 bullets, each under 20 words; "
    "if there are none, write \"- None\". If the meeting ends with a recap, follow the recap. No preamble, no explanations, "
    "do not repeat these rules, and stop after the three sections."
)
# 2026-11-19 改寫兩句 (.cc_scratch/foreign_next/exp_mapen.py，.228 Hailo 同一份逐字稿新舊各 2 次)：
# 原本「each starting with "- Topic name:" (for example "- Training:"…)」qwen3:1.7b 常照填「- Topic name: Social Policy」就停
# (只剩議題名稱的條目 de 16／16、es 8／16、id 12／16、vi 7／7)；換成「- <topic>: <…>」角括號寫法後會照抄「<topic>」「<Name>」
# (124 條有 32 條)，所以兩句都不用角括號。結果：照抄佔位字 59→0 條；只剩議題名稱 de 1.00→0、es 0.50→0、fr 0.38→0、
# id 0.75→0.25、vi 1.00→0.50、en_long 0.17→0.25；逐段重點的事實召回 en_long 0.70／0.60→0.70／0.63、en_short 0.79／0.79→0.84／0.84；
# 帶數字的 54 條有 2 條多寫年份 (drop_unspoken_years 會拿掉)。代價：外語每段多 4–20 s；泰文 (Whisper 泰文本身是亂碼) 兩版都寫不對。
MAP_SYSTEM_MSG_EN = (
    "You are a meeting secretary. List the key points of this part of the meeting in English only. Rules: one line per topic, "
    "at most 4 lines, each under 20 words, each line giving the topic name, a colon, then what was said about it. "
    "Always keep the key numbers, dates, amounts, people and company names. Write an action with the person's real name, "
    "what they will do and the deadline, and when the speakers decide or agree on something keep the word "
    "\"decided\" or \"agreed\". Leave out the meeting date, attendees and anything unrelated to a topic. If this part is the "
    "closing recap, list only what the recap mentions. No preamble, no explanations, do not repeat these rules, output only the list."
)
# 日文會議的紀要語言 (12-07 dr：等 Andrew 選，兩種都備好)。日文逐字稿 detect_language 是 zh (漢字多)，原本照中文提示詞寫，
# 4B 寫成中文夾日文 (「研修：木曜日までにメアリーさんに名前を送る」) 還照抄「議題名：」。
#   ""／不設：照舊；"zh"：中文紀要 (提示詞補「逐字稿是日文，全部用台灣繁體中文寫」)；"ja"：日文紀要 (日文提示詞、日文標題)。
# 11-03 Andrew 定過英文會議「紀要跟著逐字稿的語言，不翻譯」。PI5_SUMMARY_JA_MINUTES=zh／ja。
SUMMARY_JA_MINUTES = os.environ.get("PI5_SUMMARY_JA_MINUTES", "").strip().lower()
JA_TO_ZH_NOTE = "（逐字稿是日文：紀要全部用台灣繁體中文寫，日文的星期、職稱、說法都翻成中文，例如「木曜日」寫「週四」；人名照逐字稿）"
MINUTES_SYSTEM_MSG_JA = (
    "あなたは会議の書記です。日本語だけで簡潔な Markdown の議事録を書いてください。見出しはこの順番の三つだけ：## 要約、## ToDo、## 決定事項。"
    "規則：要約は議題ごとに一点、最大 5 点、各点 60 字以内で、その議題の重要な数字・日付・金額・人名を書く；"
    "ToDo は表「| 項目 | 担当者 | 期限 |」で一つの ToDo を一行、最大 4 行、項目は 20 字以内、要約を写さない、ToDo がなければ一行「| なし | - | - |」；"
    "決定事項は最大 3 点、各点 40 字以内、なければ「- なし」。会議の最後にまとめがあれば、まとめの内容を優先する。"
    "前置き・説明・規則の繰り返しは書かず、三つの見出しを書き終えたら終わる。"
)
MAP_SYSTEM_MSG_JA = (
    "あなたは会議の書記です。日本語だけで、この部分の会議の要点を箇条書きにしてください。規則：一つの議題を一行、最大 4 行、各行 60 字以内、"
    "各行は「- 議題の名前：内容」の形で、議題の名前には実際の議題を書く；重要な数字・日付・金額・人名・会社名を必ず残し、担当者と期限を書く；"
    "会議の日付・出席者など議題と関係ない内容は書かない；この部分が会議の最後のまとめなら、まとめにある事項だけを書く。"
    "前置き・説明・規則の繰り返しは書かず、箇条書きだけを出力する。"
)


def minutes_language(text: str) -> str:
    """紀要用的語言：detect_language (zh／en)；SUMMARY_JA_MINUTES＝ja 而且整份是日文 (is_japanese_text) 時 "ja"。"""
    lang = detect_language(text)
    if lang == "zh" and SUMMARY_JA_MINUTES == "ja" and is_japanese_text(text):
        return "ja"
    return lang


def ja_to_zh_note(text: str) -> str:
    """SUMMARY_JA_MINUTES＝zh 而且這段是日文：中文提示詞後面補一句「全部用繁體中文寫」；其他情況空字串。"""
    return JA_TO_ZH_NOTE if SUMMARY_JA_MINUTES == "zh" and is_japanese_text(text) else ""


# 英文每個字元的資訊量約為中文的 1/4：單次整理、分段大小與每條重點長度都放寬 (Hailo 單次請求上限約 1500 個中文字，
# 換成英文約 5–6 千字元)。
LANG_LIMITS = {
    "zh": {"single_max": SUMMARY_SINGLE_MAX_CHARS, "chunk": SUMMARY_CHUNK_CHARS, "long_single": SUMMARY_LONG_SINGLE_CHARS,
           "note_len": 40, "minutes_sys": MINUTES_SYSTEM_MSG, "map_sys": MAP_SYSTEM_MSG},
    "en": {"single_max": 4000, "chunk": 3200, "long_single": 2600, "note_len": 120,
           "minutes_sys": MINUTES_SYSTEM_MSG_EN, "map_sys": MAP_SYSTEM_MSG_EN},
}
# 日文：字數上限照中文 (漢字＋假名，資訊量比中文少一些 → 每條重點放寬到 60 字)
LANG_LIMITS["ja"] = dict(LANG_LIMITS["zh"], note_len=60, minutes_sys=MINUTES_SYSTEM_MSG_JA, map_sys=MAP_SYSTEM_MSG_JA)



# 即時 STT 的能量快篩 (LIVE_SKIP_PEAK／LIVE_SKIP_RMS、live_slice_is_quiet) 在 voice_pipeline：切片器也用它決定下一片要不要用短切片。


def live_slicing_label(chunk_sec: float) -> str:
    lo, hi = slice_bounds(chunk_sec)
    return (f"停頓處切片 {lo:g}–{hi:g} 秒（能量最低點下刀）＋能量快篩"
            f"（峰值 < {LIVE_SKIP_PEAK:g} 且 RMS < {LIVE_SKIP_RMS:g} 的切片不送 STT）")


TAIL_IDLE_SEC = 30.0          # 錄音結束後，這麼久沒有任何切片進展才放棄等 (單段 Hailo Whisper 實測最久 14.5 s)
TAIL_SEC_PER_CHUNK = 20.0     # 絕對上限：每個待轉切片 20 s，至少 60 s
TAIL_MIN_CAP_SEC = 60.0


async def wait_for_tail(done: "asyncio.Event", progress: Callable[[], int], pending: int,
                        on_tick: Callable[[], None], idle_sec: float = TAIL_IDLE_SEC,
                        cap_sec: Optional[float] = None, tick_sec: float = 0.5) -> bool:
    """等尾端切片轉完。有進展就繼續等：progress() 變了就重新起算 idle_sec；總時間不超過 cap_sec。回傳是否轉完。
    2026-12-01 .228：原本固定等「待轉段數×3.5+4」秒 (11 s)，7 天 11 場 Whisper 會議有 3 場逾時；單段花到 14.5 s，
    紀要少了最後兩段，遲到的切片又把整理好的逐字稿蓋回即時稿。"""
    cap = cap_sec if cap_sec is not None else max(TAIL_MIN_CAP_SEC, pending * TAIL_SEC_PER_CHUNK)
    start = last_change = time.monotonic()
    last = progress()
    while not done.is_set():
        now = time.monotonic()
        cur = progress()
        if cur != last:
            last, last_change = cur, now
        if now - last_change > idle_sec or now - start > cap:
            print(f"[MeetingMinutes] Warning: chunk queue drain timed out after {now - start:.1f}s "
                  f"({now - last_change:.1f}s without progress).")
            return False
        on_tick()
        await asyncio.sleep(tick_sec)
    return True


class SttCombo:
    """統計一場會議實際用到的 ASR 引擎／VAD／後處理 (每次 speech_to_text 的 info_out)，給網頁顯示。
    同一場有多個引擎 (例如 NPU 失敗退 CPU) 時列出各自的段數。"""

    def __init__(self, slicing: str = "") -> None:
        self.slicing = slicing
        self.engines: collections.Counter = collections.Counter()
        self.vads: Dict[str, None] = {}    # dict 保留出現順序
        self.posts: Dict[str, None] = {}
        self.boost_n, self.boost_max_db = 0, 0.0   # 小聲放大的片數與最大增益 (P67，engine.quiet_boost_gain_db)

    def add(self, info: Dict[str, str]) -> None:
        if info.get("quiet_boost_db") is not None:
            self.boost_n += 1
            self.boost_max_db = max(self.boost_max_db, float(info["quiet_boost_db"]))
        if info.get("engine"):
            self.engines[info["engine"]] += 1
        if info.get("vad"):
            self.vads[info["vad"]] = None
        if info.get("post"):
            self.posts[info["post"]] = None

    def describe(self) -> Dict[str, str]:
        if len(self.engines) > 1:
            engine = "、".join(f"{name} {n} 段" for name, n in self.engines.most_common())
        else:
            engine = next(iter(self.engines), "")
        vad = "；".join(list(self.vads) + ([self.slicing] if self.slicing else []))
        out = {"stt_engine": engine, "stt_vad": vad, "stt_post": "；".join(self.posts)}
        if self.boost_n:   # 沒有放大的場次不加欄位 (metrics 跟 254c4da 一樣)
            out.update(quiet_boost_slices=self.boost_n, quiet_boost_max_db=round(self.boost_max_db, 1))
        return out


class MeetingResult(BaseModel):
    job: str
    title: str = "會議紀要"
    started_at: str
    duration: int = 90
    summary: List[str] = Field(default_factory=list)
    todos: List[Dict[str, str]] = Field(default_factory=list)
    decisions: List[str] = Field(default_factory=list)
    transcript: str = ""      # 給紀要用的全文 (tidy_live_transcript＋fix_meeting_terms 之後)
    markdown: str = ""
    lang: str = "zh"          # 紀要語言 (跟著逐字稿)：zh／en
    # 網頁「完整逐字稿」區顯示的 ASR 原文：錄音中即時切片串接的結果，錄音後不再改 (2026-11-11 使用者指定)
    transcript_live: str = ""
    # 這場會議實際用到的 ASR 組合 (網頁顯示用；多個引擎時附段數)
    stt_engine: str = ""
    stt_vad: str = ""
    stt_post: str = ""
    # 紀要用的 LLM (例「Hailo-10H NPU qwen3:4b」，12-02 Andrew：網頁要標清是哪一種)
    llm_backend: str = ""
    empty_segs: int = 0       # 分段整理時模型沒寫出重點、改放逐字稿原文的段數 (重新整理變多時不換掉這份)


class JobStatus(BaseModel):
    state: str = "idle"  # idle / recording / processing / done / error
    phase: str = "record"  # record / transcribe / summarize
    progress: int = 0  # 0 - 100
    elapsed: float = 0.0
    total: float = 90.0
    eta: Optional[float] = None
    job: Optional[str] = None
    msg: Optional[str] = None
    transcript: Optional[str] = None
    transcript_live: Optional[str] = None   # 見 MeetingResult.transcript_live
    translation_live: Optional[str] = None   # 錄音中的即時翻譯 (live_translate)；沒開時 None
    audio_url: Optional[str] = None
    summary_stream: Optional[str] = None
    # LLM 原始輸出（未經 clean/ensure/merge 後處理），僅供 e2e 存檔比對，不影響畫面
    summary_raw: Optional[str] = None
    metrics: Dict[str, Any] = Field(default_factory=dict)


class OfflineDetector:
    """Non-blocking background watchdog to probe internet connectivity."""

    def __init__(self, check_interval: float = 10.0):
        self.check_interval = check_interval
        self._is_offline: bool = True
        self._running: bool = False
        self._task: Optional[asyncio.Task] = None

    @property
    def is_offline(self) -> bool:
        return self._is_offline

    async def start(self):
        if not self._running:
            self._running = True
            self._task = asyncio.create_task(self._loop())

    async def stop(self):
        self._running = False
        if self._task:
            self._task.cancel()

    async def _check_once(self) -> bool:
        """Ping a public DNS resolver (1.1.1.1) with 0.8s timeout."""
        try:
            # On Linux: ping -c 1 -W 1 1.1.1.1; on Windows: ping -n 1 -w 800 1.1.1.1
            cmd = ["ping", "-c", "1", "-W", "1", "1.1.1.1"] if os.name != "nt" else ["ping", "-n", "1", "-w", "800", "1.1.1.1"]
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL
            )
            ret = await proc.wait()
            return ret != 0  # returncode != 0 means offline
        except Exception:
            return True

    async def _loop(self):
        while self._running:
            try:
                self._is_offline = await self._check_once()
            except Exception:
                self._is_offline = True
            await asyncio.sleep(self.check_interval)


def localize_parsed(parsed: Dict[str, Any], lang: str) -> Dict[str, Any]:
    """英文紀要：解析結果裡的「無」佔位改成 None (畫面上顯示的是解析後的條目)。"""
    if lang != "en":
        return parsed
    fix = lambda x: "None" if x in ("無", "-") else x
    parsed["summary"] = [fix(x) for x in parsed.get("summary", [])]
    parsed["decisions"] = [fix(x) for x in parsed.get("decisions", [])]
    for t in parsed.get("todos", []):
        for k in ("item", "owner", "due"):
            if t.get(k) == "無":
                t[k] = "None"
    return parsed


# LLM 沒回應時的保底文字 (_generate_summary_llm)：不是這場會議的內容
FALLBACK_ITEMS = ("會議內容已完整保留於逐字稿", "確認逐字稿細節", "錄音與逐字稿存檔完成")
_NOT_CONTENT = frozenset(FALLBACK_ITEMS + (SECTION_MISSING_NOTE, SECTION_MISSING_NOTE_EN, SECTION_MISSING_NOTE_JA))
# 還不算內容的行：空行、空的項目符號、「1」「1.」、待辦表的表頭和分隔線 (寫到一半也算；英、日文表頭寫完整才會換成中文)
_UNWRITTEN_LINE_RE = re.compile(r"\s*(?:(?:[-*•]|\d+[.)、]?)?[\s*-]*|\|[\s|:-]*|\|\s*(?:事項|Item|項目)\s*(?:\|.*)?)")


def _has_unwritten_section(md: str) -> bool:
    """有一段只有標題 (或表頭)、一條都沒寫。明白寫「無」是模型的判斷，不算。"""
    return any(all(_UNWRITTEN_LINE_RE.fullmatch(x) for x in part.splitlines()[1:]) for part in re.split(r"^## ", md, flags=re.M)[1:])


def written_sections(summary: List[str], todos: List[Dict[str, str]], decisions: List[str]) -> List[str]:
    """紀要三段裡哪幾段真的有內容：「無」、「未產生」、LLM 沒回應時的保底文字、沒有字的 (「-」「1」) 都不算。"""
    def real(text: Optional[str]) -> bool:
        t = (text or "").strip()
        return re.search(r"[^\W\d_]", t) is not None and t not in _NOT_CONTENT and not _is_placeholder_item(t)
    parts = (("摘要", summary), ("待辦", [t.get("item", "") for t in todos]), ("決議", decisions))
    return [name for name, items in parts if any(real(x) for x in items)]


LIVE_TR_TAIL_MAX_S = 180   # 下一場開始時，上一場剩下的段落最多再翻這麼久


def _save_live_translation(job_id: str, data: Dict[str, Any]) -> str:
    """即時翻譯逐段結果 → 與 .live_asr.json 同一個 localnote_state 資料夾 (RAM 磁碟)。"""
    import json as _json
    from refine_transcript import live_asr_path
    path = live_asr_path(os.path.join(AUDIO_CACHE_DIR, f"{job_id}.ogg"), ".live_tr.json")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        _json.dump(data, f, ensure_ascii=False)
    os.replace(tmp, path)
    # RAM 磁碟只留最近幾場 (同 .live_asr.json 的 LIVE_ASR_KEEP；11-20 一天測試累積 33 個)
    from refine_transcript import LIVE_ASR_KEEP
    folder = os.path.dirname(path)
    old = sorted((os.path.join(folder, n) for n in os.listdir(folder) if n.endswith(".live_tr.json")), key=os.path.getmtime)
    for p in old[:-LIVE_ASR_KEEP]:
        os.remove(p)
    return path


def minutes_document(raw_markdown: str, transcript: str, formatted_dt: str, duration_sec: int, lang: str) -> str:
    """存檔與「複製紀要」用的完整 Markdown：標題、三段紀要、逐字稿；英文紀要用英文標題。"""
    body = localize_minutes(raw_markdown.strip(), lang)
    if lang == "en":
        return f"# Meeting Minutes · {formatted_dt} · {duration_sec} s\n\n{body}\n\n## Transcript\n{transcript}"
    if lang == "ja":
        return f"# 議事録 · {formatted_dt} · {duration_sec} 秒\n\n{body}\n\n## 文字起こし\n{transcript}"
    return f"# 會議紀要 · {formatted_dt} · {duration_sec} 秒\n\n{body}\n\n## 逐字稿\n{transcript}"


def parse_markdown_minutes(raw_text: str) -> Dict[str, Any]:
    """
    Robust regex parser for Ollama meeting minutes markdown.
    Extracts summary, todos table, and decisions with full tolerance.
    """
    summaries: List[str] = []
    todos: List[Dict[str, str]] = []
    decisions: List[str] = []

    # 1. Extract Summary (Header-based)
    summary_match = re.search(r"##\s*摘要\s*\n([\s\S]*?)(?=\n##|\Z)", raw_text, re.IGNORECASE)
    if summary_match:
        lines = [l.strip() for l in summary_match.group(1).splitlines() if l.strip()]
        for line_str in lines:
            m = re.match(r"^(?:[\*\-•]|\d+\.)\s*(.*)", line_str)
            if m:
                item = m.group(1).strip()
                if item:
                    summaries.append(item)
            elif not line_str.startswith(("#", "|")):
                summaries.append(line_str)

    # 2. Extract Todos Table (Header-based or raw markdown table scan)
    table_lines: List[str] = []
    todo_match = re.search(r"##\s*待辦\s*\n([\s\S]*?)(?=\n##|\Z)", raw_text, re.IGNORECASE)
    if todo_match:
        table_lines = [l.strip() for l in todo_match.group(1).splitlines() if l.strip()]
    else:
        # Fallback: scan whole raw_text for any markdown table
        for line in raw_text.splitlines():
            l_str = line.strip()
            if l_str.startswith("|") and not "---" in l_str:
                table_lines.append(l_str)

    for line_str in table_lines:
        if not line_str.startswith("|") or "---" in line_str:
            continue
        cols = [c.strip() for c in line_str.split("|")[1:-1]]
        if len(cols) >= 3:
            # Skip header row
            if "事項" in cols[0] or "待辦" in cols[0]:
                continue
            todos.append({
                "item": cols[0],
                "owner": cols[1] if cols[1] else "待定",
                "due": cols[2] if cols[2] else "待定"
            })

    # 3. Extract Decisions
    decision_match = re.search(r"##\s*決議\s*\n([\s\S]*?)(?=\n##|\Z)", raw_text, re.IGNORECASE)
    if decision_match:
        lines = [l.strip() for l in decision_match.group(1).splitlines() if l.strip()]
        for line_str in lines:
            m = re.match(r"^(?:[\*\-•]|\d+\.)\s*(.*)", line_str)
            if m:
                item = m.group(1).strip()
                if item:
                    decisions.append(item)
            elif not line_str.startswith(("#", "|")):
                decisions.append(line_str)

    # 4. Fallback heuristics: If summary is still empty, collect bullet/numbered items outside table
    if not summaries:
        for line in raw_text.splitlines():
            l_str = line.strip()
            if l_str.startswith(("#", "|")):
                continue
            m = re.match(r"^(?:[\*\-•]|\d+\.)\s*(.*)", l_str)
            if m:
                item = m.group(1).strip()
                if item and len(item) <= 60:
                    summaries.append(item)
            elif l_str and len(l_str) <= 50 and not l_str.startswith("http"):
                summaries.append(l_str)
        if len(summaries) > 3:
            summaries = summaries[:3]

    return {
        "summary": summaries,
        "todos": todos,
        "decisions": decisions
    }


REGEN_WAIT_OLD_S = 5.0      # 按「重新整理」時，等剛取消的工作停下最多幾秒；還沒停就回 409


class JobBusyError(ValueError):
    """盒子正在錄音或整理，不能再開一個工作 (API 回 409)。"""


def _owner_text(owner: Dict[str, Any]) -> str:
    """「iPhone·K3 在 10:32 開始」；沒有記錄是誰開始的回空字串。"""
    if not owner:
        return ""
    since = owner.get("since")
    at = time.strftime("%H:%M", time.localtime(since)) if since else ""
    return f"{owner.get('name') or '訪客'}{' 在 ' + at if at else ''} 開始"


class MeetingJobManager:
    """Singleton manager controlling the state machine and pipeline execution."""

    _empty_segs: int = 0       # 這次寫紀要時，模型沒寫出重點、改放逐字稿原文的段數 (含錄音中預先整理的)
    _premap_empty: int = 0     # 其中錄音中預先整理的
    _summary_cut: bool = False     # 這次模型有一段沒寫：寫到長度上限，或只寫了標題就結束 (一次寫完的短會議才會；.228 已存 250 場有 6 場)
    _result_metrics: Dict[str, Any] = {}      # 手上這份結果的指標：後來錄別場又取消，狀態會換掉，重新整理要用這份
    _cancel_count: int = 0     # 按了幾次取消 (重新整理等舊工作停下時，看有沒有又按)

    def __init__(self):
        self.status = JobStatus()
        self.result: Optional[MeetingResult] = None
        # 這一場是誰開始的 (12-16 多人同時連線)：{"cid", "name", "since", "action"}；狀態推播帶著 (status_payload)，
        # 其他人的網頁顯示「這場由 X 開始」，提前結束／取消別人的錄音要先確認。腳本沒帶身分＝訪客。
        self.job_owner: Dict[str, Any] = {}
        self._current_task: Optional[asyncio.Task] = None
        self._record_task: Optional[asyncio.Task] = None
        self._chunk_worker_task: Optional[asyncio.Task] = None
        self._live_tr: Optional[LiveTranslator] = None        # 錄音中的即時翻譯 (_start_live_translate)
        self._live_tr_task: Optional[asyncio.Task] = None
        self._npu_llm_released: List[bool] = [False]          # 這場錄音已為 Whisper 卸掉 LLM 沒 (npu_for_whisper)
        self._premap_task: Optional[asyncio.Task] = None
        self._peaks_task: Optional[asyncio.Task] = None   # 錄音後背景算波形峰值 (留參考，避免被回收)
        self._premap_prefix: str = ""          # 錄音中已預先整理的逐字稿前段 (tidy_live_transcript 後)
        self._premap_notes: List[str] = []     # 對應的各段重點 (compact_notes 後)
        self._premap_secs: List[float] = []    # 預先整理每段秒數 (錄完沿用時當 Hailo 每段秒數的起點，網頁剩餘時間用)
        self._premap_lang: str = ""            # 預先整理用的提示詞語言 (detect_language)；跟錄音後整份逐字稿的語言不同就不沿用
        self._hailo_pinned: bool = False   # map 階段讓 hailo-ollama 模型常駐 NPU 中
        self._map_progress_cap: int = 0        # 分段整理時進度條計時器的上限 (下一段做完時的進度減 1)
        self._map_tail_eta: Optional[Callable[[], Optional[float]]] = None   # 分段整理最後還要多久 (_hierarchical_summary_body 設)
        self._summary_est_extra: float = 0.0   # 分段整理中 CPU 交回 Hailo 的段加的預估秒數 (網頁剩餘時間)
        # 一場會議整理完成 (state=done) 後呼叫 on_meeting_done(job_id)：main.py 用來自動跑高精度逐字稿
        self.on_meeting_done: Optional[Callable[[str], None]] = None
        # 逐字稿收尾完成、紀要整理要開始而且整理不用 CPU 時呼叫 on_transcript_ready(job_id)：main.py 用來提早開始高精度逐字稿
        self.on_transcript_ready: Optional[Callable[[str], None]] = None
        self._main_loop: Optional[asyncio.AbstractEventLoop] = None
        self.offline_detector = OfflineDetector(check_interval=10.0)
        self._last_cpu_time: float = 0.0
        self._last_cpu_idle: int = 0
        self._last_cpu_total: int = 0
        self._cpu_cache: float = 0.0
        self._cancellation_token: asyncio.Event = asyncio.Event()
        self._thread_cancellation_token: threading.Event = threading.Event()
        self._finish_early_event: asyncio.Event = asyncio.Event()
        self._current_ffmpeg_proc = None
        self.bypass_summary: bool = False
        self._regen_metrics: Dict[str, Any] = {}      # 重新整理之前的指標：取消、失敗時換回來
        self._summary_error: str = ""   # 這次寫紀要時 LLM 的錯誤 (有內容＝寫出來的是保底文字)；重新整理時不拿它換掉原本的紀要
        self._restore_last_meeting()

    def _restore_last_meeting(self) -> None:
        """服務啟動時載回上一場會議 (last_meeting.py)，狀態設為 done，網頁打開就看得到。"""
        payload = load_last_meeting()
        if not payload:
            return
        try:
            self.result = MeetingResult(**payload["result"])
        except ValueError as e:          # pydantic ValidationError 是 ValueError 的子類別
            print(f"[MeetingMinutes] 最後一場會議內容不符目前格式，略過: {e}")
            return
        self._result_metrics = (payload.get("status") or {}).get("metrics") or {}
        self.status = self._result_status(f"已載入服務重啟前的最後一場會議（{payload.get('saved_at', '')} 保存）。", self._result_metrics)
        print(f"[MeetingMinutes] 已載入最後一場會議 {self.result.job}（音檔{'在' if self.status.audio_url else '已不在'} RAM 快取）")

    def _result_status(self, msg: str, metrics: Optional[Dict[str, Any]] = None) -> JobStatus:
        """手上這份結果 (self.result) 對應的 done 狀態：服務重啟載回、取消重新整理後用。"""
        r = self.result
        audio_ok = os.path.exists(os.path.join(AUDIO_CACHE_DIR, f"{r.job}.ogg"))
        return JobStatus(
            state="done", phase="done", progress=100, eta=0.0, job=r.job,
            total=float(r.duration), elapsed=float(r.duration), msg=msg,
            transcript=r.transcript,
            transcript_live=r.transcript_live or None,
            translation_live=self.status.translation_live if self.status.job == r.job else None,      # 只在狀態裡，重新整理時帶著
            audio_url=f"/audio/{r.job}.ogg" if audio_ok else None,
            metrics=metrics or {},
        )

    def _meeting_done(self, job_id: str) -> None:
        """通知 on_meeting_done；它的錯誤只記 log，不影響已完成的會議。"""
        if self.on_meeting_done is None:
            return
        try:
            self.on_meeting_done(job_id)
        except Exception as e:  # 掛勾是附加功能 (自動高精度逐字稿)，失敗不能讓會議變成 error
            print(f"[MeetingMinutes] on_meeting_done({job_id}) 失敗: {e}")

    async def _broadcast_audio_ready(self, job_id: str, raw_ogg: str, duration_sec: int) -> None:
        """算母帶波形峰值後廣播 audio_ready (網頁波形圖)；失敗只記 log (網頁會自己載入母帶畫波形)。"""
        try:
            from ws_manager import ws_manager
            from two_layer_audio import extract_waveform_peaks
            # 長會議 (最長 4 小時) 解碼整段母帶需數十秒：丟到執行緒，避免卡住 event loop
            peaks = await asyncio.to_thread(extract_waveform_peaks, raw_ogg, 200)
            await ws_manager.broadcast("audio_ready", {
                "job_id": job_id,
                "audio_url": f"/audio/{job_id}.ogg",
                "duration": duration_sec,
                "peaks": peaks
            })
        except Exception as pe:
            print(f"[MeetingMinutes] Notice precomputing peaks: {pe}")

    def _transcript_ready(self, job_id: str) -> None:
        """通知 on_transcript_ready；它的錯誤只記 log，不影響紀要整理。"""
        if self.on_transcript_ready is None:
            return
        try:
            self.on_transcript_ready(job_id)
        except Exception as e:  # 掛勾是附加功能 (提早跑高精度逐字稿)，失敗不能讓會議變成 error
            print(f"[MeetingMinutes] on_transcript_ready({job_id}) 失敗: {e}")

    def _save_last_meeting(self) -> bool:
        self._result_metrics = self.status.metrics
        return bool(self.result) and save_last_meeting(self.result.model_dump(), {"msg": self.status.msg, "metrics": self.status.metrics})

    def status_payload(self) -> Dict[str, Any]:
        """推給網頁的狀態：JobStatus＋這一場是誰開始的 (owner；沒有記錄時 None)。"""
        data = self.status.model_dump()
        data["owner"] = dict(self.job_owner) if self.job_owner else None
        # 盒子上這份紀要的版本：重新整理是同一場 (job 不變)，沒看到「整理中」的網頁 (手機休眠) 靠這個知道要重讀 (Mac P264 中2)
        data["result_rev"] = zlib.crc32(self.result.markdown.encode("utf-8")) if self.result else 0
        return data

    def busy_detail(self) -> str:
        who = _owner_text(self.job_owner)
        what = "錄音" if self.status.state == "recording" else "整理"
        return f"盒子正在{what}{'（' + who + '）' if who else ''}，請等這場結束或先取消。"

    def notify_status_update(self):
        """Notify WebSocket subscribers of status update safely across async and worker threads."""
        try:
            from ws_manager import ws_manager
            coro = ws_manager.broadcast("status", self.status_payload())
            try:
                loop = asyncio.get_running_loop()
                loop.create_task(coro)
            except RuntimeError:
                # In background worker thread (e.g. STT segment callback)
                if self._main_loop and self._main_loop.is_running():
                    asyncio.run_coroutine_threadsafe(coro, self._main_loop)
                else:
                    coro.close()
        except Exception as _exc:
            _log.debug("meeting_minutes.py:653 略過：%s", _exc)

    def get_cpu_load(self) -> float:
        """Calculate CPU percentage from /proc/stat non-blockingly."""
        now = time.time()
        if now - self._last_cpu_time < 1.0:
            return self._cpu_cache

        try:
            with open("/proc/stat", "r") as f:
                first_line = f.readline()
            fields = [int(x) for x in first_line.split()[1:]]
            idle = fields[3] + fields[4]
            total = sum(fields)
            diff_idle = idle - self._last_cpu_idle
            diff_total = total - self._last_cpu_total
            if diff_total > 0:
                self._cpu_cache = max(0.0, min(100.0, (1.0 - diff_idle / diff_total) * 100.0))
            self._last_cpu_idle = idle
            self._last_cpu_total = total
            self._last_cpu_time = now
        except Exception:
            # Fallback for dev / non-linux environments
            self._cpu_cache = 12.0
        return self._cpu_cache

    def get_temperature(self) -> float:
        """Fetch temperature from vcgencmd or Linux thermal sysfs."""
        try:
            res = subprocess.run(["vcgencmd", "measure_temp"], capture_output=True, text=True, timeout=1)
            if res.returncode == 0:
                return float(res.stdout.strip().replace("temp=", "").replace("'C", ""))
        except Exception as _exc:
            _log.debug("meeting_minutes.py:686 略過：%s", _exc)

        try:
            with open("/sys/class/thermal/thermal_zone0/temp", "r") as f:
                return float(f.read().strip()) / 1000.0
        except Exception as _exc:
            _log.debug("meeting_minutes.py:692 略過：%s", _exc)
        return 45.0

    def get_network_mode(self) -> str:
        """Determine if wlan0 is in AP mode or STA mode."""
        try:
            res = subprocess.run(["ip", "-4", "addr", "show", "wlan0"], capture_output=True, text=True, timeout=1)
            if "10.20.0.1" in res.stdout:
                return "ap"
        except Exception as _exc:
            _log.debug("meeting_minutes.py:702 略過：%s", _exc)
        return "sta"

    async def cancel_current_job(self, by: Optional[str] = None) -> Dict[str, Any]:
        """
        Instantly abort active recording or inference job and release hardware resources.
        Task 11: 異步工作佇列與取消權杖 (Job Queue & Cancellation Token)
        """
        print("[MeetingMinutes] cancel_current_job requested.")
        st0 = self.status
        # 已經取消完、剛好做完時又按一次：那場會議還在，照樣留在 done (Mac P264 低1)
        was_regen = bool(self.result) and (self.job_owner or {}).get("action") == "regenerate" and (
            st0.state == "processing" or (st0.state in ("done", "error") and st0.job == self.result.job))
        self._cancel_count += 1
        if was_regen and st0.state != "processing":
            return {"status": "ignored", "message": "重新整理已經結束"}
        self._cancellation_token.set()
        self._thread_cancellation_token.set()

        # 1. Kill active ffmpeg recording process if still alive
        if self._current_ffmpeg_proc:
            try:
                self._current_ffmpeg_proc.terminate()
                try:
                    self._current_ffmpeg_proc.kill()
                except Exception as _exc:
                    _log.debug("meeting_minutes.py:721 略過：%s", _exc)
                print("[MeetingMinutes] Active ffmpeg recording process terminated and killed.")
            except Exception as pe:
                print(f"[MeetingMinutes] Error terminating ffmpeg process: {pe}")
            self._current_ffmpeg_proc = None

        # 2. Cancel record sub-task and chunk worker if active
        if self._record_task and not self._record_task.done():
            self._record_task.cancel()
            self._record_task = None
            print("[MeetingMinutes] Active recording sub-task cancelled.")

        if self._chunk_worker_task and not self._chunk_worker_task.done():
            self._chunk_worker_task.cancel()
            self._chunk_worker_task = None
        if self._premap_task and not self._premap_task.done():
            self._premap_task.cancel()
        self._premap_task = None
        self._stop_live_translate()

        # 3. Cancel asyncio pipeline task
        if self._current_task and not self._current_task.done():
            self._current_task.cancel()
            print("[MeetingMinutes] Background pipeline task cancelled.")

        # 4. Broadcast VU reset
        try:
            from ws_manager import ws_manager
            await ws_manager.broadcast("vu", {
                "rms": 0.0,
                "peak": 0.0,
                "db": -60.0,
                "level_pct": 0,
                "status": "idle",
                "bands": [0] * 8,
                "active": False
            })
        except Exception as _exc:
            _log.debug("meeting_minutes.py:759 略過：%s", _exc)

        if self.status is not st0:      # 等推送時別人的取消先做完、下一場已經開始：不蓋掉 (Mac P264 低2)
            return {"status": "cancelled", "message": "任務已成功取消並釋放資源"}
        # 5. Reset status to idle；取消的是「重新整理紀要」時，手上那份會議還在，回到 done (網頁照舊顯示原本的紀要)
        self.status = self._result_status(f"{by or '使用者'} 取消了重新整理，紀要維持原本那份。", self._regen_metrics) if was_regen else JobStatus(
            state="idle",
            phase="record",
            progress=0,
            elapsed=0.0,
            total=0.0,
            eta=0.0,
            msg=f"任務已由 {by} 手動中斷取消。" if by else "任務已由使用者手動中斷取消。"
        )
        self.notify_status_update()
        return {"status": "cancelled", "message": "任務已成功取消並釋放資源"}

    def _warm_live_asr(self, label: str, fn: Any, *args: Any) -> None:
        """錄音一開始載入即時稿模型 (SenseVoice 幾秒、Qwen3-ASR-1.7B 約 1 分鐘)。載入期間 metrics["live_asr_loading"]＝引擎名稱，
        網頁顯示「模型載入中」(12-16 Andrew：1.7B 開錄後 63 s 載入＋第一片 45 s，網頁一直空白像壞掉)。warm_up 自己吞掉載入失敗只記 log。"""
        st = self.status      # 載入中取消又開下一場：不拿掉新那場的「載入中」(Mac P264 提醒4)
        st.metrics["live_asr_loading"] = label
        self.notify_status_update()
        try:
            fn(*args)
        finally:
            st.metrics.pop("live_asr_loading", None)
            self.notify_status_update()

    async def finish_recording_early(self, by: Optional[str] = None) -> Dict[str, Any]:
        """
        Gracefully finish recording early, preserve all captured audio and immediately proceed to STT and minutes generation.
        """
        if self.status.state != "recording":
            return {"status": "ignored", "message": f"目前狀態為 {self.status.state}，無需提前結算錄音"}

        print("[MeetingMinutes] finish_recording_early requested.")
        self._finish_early_event.set()
        self.status.msg = (f"⏹️ {by} 按了提前結束" if by else "⏹️ 收到提前結束指令") + "，正在封存已錄音訊並整理紀要..."
        self.notify_status_update()
        return {"status": "finishing_early", "message": "已成功提早結束錄音，正在結算音訊與生成會議紀要"}

    async def start_record(self, duration_sec: int, bypass_summary: Optional[bool] = None,
                           owner: Optional[Dict[str, Any]] = None) -> str:
        """Validate and spawn recording background task.
        檢查與設定狀態之間沒有 await：兩個人同時按開始，只有一個會開始，另一個拿到 JobBusyError (409)。"""
        if self.status.state in ("recording", "processing"):
            raise JobBusyError(self.busy_detail())
        self.job_owner = {**(owner or {"cid": "", "name": "訪客"}), "since": time.time(), "action": "record"}

        # 單次請求的 bypass_summary 只作用於本次錄音，不覆寫全域設定 (全域設定僅由 /api/config/bypass_summary 修改)。
        # 2026-10-22：舊行為會把一次性的 bypass=true 寫回全域，導致之後從 UI 發起的錄音都被跳過 AI 總結。
        job_bypass = self.bypass_summary if bypass_summary is None else bool(bypass_summary)

        # Capture running loop for thread-safe cross-thread calls
        try:
            self._main_loop = asyncio.get_running_loop()
        except RuntimeError as _exc:
            _log.debug("meeting_minutes.py:800 略過：%s", _exc)

        # Always instantiate brand new cancellation tokens to avoid race condition with zombie tasks
        self._cancellation_token = asyncio.Event()
        self._thread_cancellation_token = threading.Event()
        self._finish_early_event = asyncio.Event()
        self._current_ffmpeg_proc = None
        self._record_task = None

        try:
            from voice_memory import evict_audio_ring_buffer
            ev = evict_audio_ring_buffer()
            if ev.get("evicted_count"):
                print(f"[MeetingMinutes] 錄音前清理音訊快取：{ev}")
        except Exception as e:
            print(f"[MeetingMinutes] audio cache eviction skipped: {e}")

        job_id = f"m_{int(time.time())}"
        self.status = JobStatus(
            state="recording",
            phase="record",
            progress=0,
            elapsed=0.0,
            total=float(duration_sec),
            eta=float(duration_sec),
            job=job_id,
            msg="正在進行耳麥錄音..."
        )
        self._current_task = asyncio.create_task(self._pipeline_worker(job_id, duration_sec, job_bypass))
        self.notify_status_update()
        return job_id

    async def _pipeline_worker(self, job_id: str, duration_sec: int, bypass_summary: bool = False):
        """Sequential pipeline: Record (CPU exclusive) -> Transcribe (Whisper 4t) -> Summarize (Ollama)."""
        raw_ogg = os.path.join(AUDIO_CACHE_DIR, f"{job_id}.ogg")
        job_token = self._cancellation_token      # 這場的旗標 (start_record 剛換新)；下一場開錄會再換
        start_dt = datetime.now()
        job_guard = None   # 這場自己的外語比對 guard (外層 finally 只收這個，P223 #1)

        try:
            # --- PHASE 1: Recording ---
            t0 = time.time()
            first_chunk_ready_time: Optional[float] = None
            first_stt_output_time: Optional[float] = None
            first_stt_latency: Optional[float] = None
            # 即時差 (stt_audio_delay)：現在時刻 − 最後一段轉錄完成的切片「進佇列時刻」(＝該切片結尾的錄音時刻)。
            # 2026-10-30 228 喇叭 30 分鐘自測：舊算法「已錄秒數 − 已處理音訊秒數」把 ZeroSplicer 剪掉的
            # 插入靜音 (80 s) 也算成落後，顯示 101 s，但實際尾端等待只有 3.2 s、並無積壓。
            last_done_enq_t: Optional[float] = None

            self.status.metrics = {
                "job_id": job_id,
                "record_status": "running",
                "record_elapsed": 0.0,
                "record_total": float(duration_sec),
                "audio_file": f"{job_id}.ogg",
                "stt_status": "waiting",
                "stt_elapsed": 0.0,
                "stt_duration": None,
                "stt_rtf": None,
                "stt_chars": 0,
                "stt_paragraphs": 0,
                "stt_engine": "",
                "first_chunk_time": None,
                "first_stt_time": None,
                "first_stt_latency": None,
                "stt_audio_delay": None,
                "llm_status": "waiting",
                "llm_elapsed": 0.0,
                "llm_duration": None,
                "llm_tokens": 0,
                "llm_tps": 0.0,
                "total_latency": None
            }

            async def _on_vu(vu_data: Dict[str, Any]):
                try:
                    from ws_manager import ws_manager
                    await ws_manager.broadcast("vu", vu_data)
                except Exception as _exc:
                    _log.debug("meeting_minutes.py:878 略過：%s", _exc)

            def _on_proc(proc):
                self._current_ffmpeg_proc = proc

            # -------------------------------------------------------------
            # 🚀 邊錄音邊轉譯流水線 (In-Recording Realtime Streaming STT)
            # 依賴底層 PCM 滑動切片，每 8 秒即時送交 Whisper small 模型推論，
            # 確保錄音結束當下已完成 95% 以上文字轉錄，尾端延遲 < 1.5 秒！
            # -------------------------------------------------------------
            chunk_queue: asyncio.Queue = asyncio.Queue()
            stt_combo = SttCombo(slicing=live_slicing_label(8.0))
            self.status.metrics.update(stt_combo.describe())
            live_segments: List[str] = []
            live_seg_recs: List[Dict[str, Any]] = []   # 每段即時稿對應的切片紀錄 (外語會議事後補換用，見 retro_foreign_segments)
            live_gap_recs: List[Any] = []   # SenseVoice 沒出字 (底噪) 的片：(當時段數, 切片紀錄)，錄完是外語會議時插回 (insert_foreign_gaps)
            curr_preview: str = ""
            chunk_worker_done = asyncio.Event()
            # 每個切片在母帶裡的位置與 SenseVoice 原始結果：錄音後的高精度逐字稿沿用 (refine_transcript.save_live_asr)
            live_asr_slices: List[Dict[str, Any]] = []
            live_asr_pos = 0
            # SenseVoice 不支援的語言（德／西／法／印尼／越／泰…）改用 Hailo Whisper 的文字 (2026-11-18，sv_lang_guard)：每場會議一個
            from sv_lang_guard import ForeignLangGuard, insert_foreign_gaps, retro_foreign_segments
            # 語音語系 (2026-11-20，asr_language)：auto 才做外語比對；選定語系時即時稿／高精度稿固定這個語言，
            # SenseVoice 不支援的語系 (法／西) 即時稿改用 Whisper
            from asr_language import live_engine_for, load_asr_language, sv_language, sv_supported
            asr_lang = load_asr_language()
            self._asr_lang = asr_lang
            self.status.metrics["asr_language"] = asr_lang
            # 即時逐字稿引擎 (2026-11-13；12-07 起四種可選，語系不綁定)：網頁選的引擎不支援這個語系才改用 Whisper (asr_language.live_engine_for)。
            live_asr_pref = load_live_asr_preference()
            live_expected = live_engine_for(live_asr_pref, asr_lang)
            # 外語比對 (SenseVoice 不支援的語言改用 Whisper 文字) 只在語系自動＋即時稿 SenseVoice 時做；Qwen3-ASR、Whisper 自己會判斷語言
            lang_guard = ForeignLangGuard() if asr_lang == "auto" and live_expected == "sensevoice" else None
            self._lang_guard = job_guard = lang_guard   # 外層 finally 用：早退路徑也要把 stt_worker 閒置改回預設 (P221 #5)
            foreign_retro_done = [False]    # 錄音中外語會議一成立就補換一次 (切片迴圈裡)
            # 輪流 NPU 模式 (switch.sh npu alt)：這場會用到 Whisper (即時稿 Whisper，或 auto 的外語比對) 才在錄音開始卸 LLM；
            # 即時稿在 CPU 上 (SenseVoice 固定語系、Qwen3-ASR) 時常駐的 4B 留著，錄完直接寫紀要 (省約 70 s 載入)。共用模式 release 不做事。
            llm_released = self._npu_llm_released = [False]

            def _ensure_npu_for_whisper() -> Optional[threading.Thread]:
                if not llm_released[0]:
                    llm_released[0] = True
                    return _release_llm_for_recording(self.status.metrics)
                return None

            # 這台不能用選的引擎 (SenseVoice／Qwen3-ASR 沒裝) 時用 Hailo Whisper。
            # 錄音開始、知道收音來源 (rec_stats["source"]) 後決定一次，整場不變；用 SenseVoice／Qwen3-ASR 時先載入模型。
            live_engine: Optional[str] = None
            live_split: List[Optional[float]] = [None]   # 藍牙＋Medium＋外語：引擎不切兩半 (live_split_override)
            whisper_model = os.path.basename(os.environ.get("PI5_WHISPER_HEF", ""))
            sv_warm_task: Optional[asyncio.Task] = None   # 留著參照，背景工作才不會被回收
            rec_stats: Dict[str, Any] = {}

            engine_ok: Dict[str, bool] = {}   # 這台能不能用選的引擎：藍牙切片長度 (live_chunk_sec_bt) 和下面決定引擎用同一份

            def check_engine_ok() -> Dict[str, bool]:
                if not engine_ok:
                    import qwen_worker
                    import refine_transcript   # SenseVoice 的套件與模型在不在（沒有就用 Whisper）
                    engine_ok["sv"] = live_expected != "sensevoice" or refine_transcript.check_available() is None
                    engine_ok["qwen"] = not qwen_worker.is_qwen(live_expected) or qwen_worker.check_available(live_expected) is None
                return engine_ok

            def decide_live_engine() -> str:
                nonlocal live_engine, sv_warm_task
                if live_engine is None and rec_stats.get("source"):
                    import qwen_worker   # 下面選到 Qwen3-ASR 時先載入模型
                    ok = check_engine_ok()
                    # 先依語系決定要哪個引擎 (live_expected)，再看這台／收音來源能不能用它 (不能就用 Whisper)
                    live_engine = live_asr_engine(live_expected, rec_stats["source"], sv_available=ok["sv"], qwen_available=ok["qwen"])
                    self.status.metrics["live_asr"] = live_engine
                    self.status.metrics["record_source"] = source_kind(rec_stats["source"])   # 網頁進度標題 (12-03)
                    live_split[0] = live_split_override(rec_stats["source"], live_engine, whisper_model, asr_lang)
                    if live_split[0] is not None:
                        self.status.metrics["live_split_sec"] = live_split[0]
                    if rec_stats.get("chunk_sec"):   # 實際切片長度 (藍牙＋Whisper-Medium 3–7 s)
                        self.status.metrics["live_chunk_sec"] = rec_stats["chunk_sec"]
                        stt_combo.slicing = live_slicing_label(rec_stats["chunk_sec"])
                    print(f"[MeetingMinutes] 即時逐字稿引擎：{live_engine}（網頁選 {live_asr_pref}，語系 {asr_lang}，收音 {rec_stats['source']}）")
                    if live_engine == "whisper":     # 預期 SenseVoice 但這台／藍牙收音改用 Whisper：現在才卸 LLM (卸的時候切片排隊等)
                        _ensure_npu_for_whisper()
                    if live_engine == "sensevoice":
                        from sv_worker import sv_worker
                        sv_warm_task = asyncio.get_running_loop().create_task(
                            asyncio.to_thread(self._warm_live_asr, "SenseVoice", sv_worker.warm_up, sv_language(asr_lang)))
                    elif qwen_worker.is_qwen(live_engine):
                        sv_warm_task = asyncio.get_running_loop().create_task(
                            asyncio.to_thread(self._warm_live_asr, qwen_worker.NAMES[live_engine],
                                              qwen_worker.qwen_worker.warm_up, live_engine))
                return live_engine or "whisper"

            async def _chunk_stt_worker():
                """背景即時解算滑動切片 PCM 音訊"""
                nonlocal first_chunk_ready_time, first_stt_output_time, first_stt_latency, last_done_enq_t, curr_preview
                nonlocal live_asr_pos
                try:
                    while True:
                        item = await chunk_queue.get()
                        if item is None:
                            chunk_queue.task_done()
                            break
                        pcm_bytes = item[0]
                        is_final = item[1]
                        enq_t = item[2] if len(item) > 2 else time.time()
                        live_rec: Dict[str, Any] = {"s": live_asr_pos, "n": len(pcm_bytes or b"") // 2, "src": "other"}
                        live_asr_pos += live_rec["n"]
                        live_asr_slices.append(live_rec)

                        if pcm_bytes and len(pcm_bytes) >= 16000 and not self._cancellation_token.is_set():
                            try:
                                # 轉為 16kHz float32 PCM numpy 陣列
                                pcm_np = np.frombuffer(pcm_bytes, dtype=np.int16).astype(np.float32) / 32768.0

                                # VAD 靜音快篩：若切片為停頓或微弱環境音，0秒直接跳過，杜絕佇列堆疊
                                if live_slice_is_quiet(pcm_np):
                                    last_done_enq_t = enq_t
                                    self.status.metrics["stt_audio_delay"] = max(0.0, round(time.time() - enq_t, 1))
                                    chunk_queue.task_done()
                                    continue

                                # 首片「進 STT」＝第一個過了能量快篩的切片成形的時間 (2026-11-14)：開頭沒人講話時，被快篩略過的靜音片不算，
                                # 否則開頭 2 分鐘靜音會讓網頁「首片推論中」掛 2 分鐘、「推論時差」顯示 127 s (實際推論約 2 s)。
                                if first_chunk_ready_time is None:
                                    first_chunk_ready_time = round(enq_t - t0, 1)
                                    self.status.metrics["first_chunk_time"] = first_chunk_ready_time
                                    print(f"[MeetingMinutes] 🚀 首段語音切片進 STT！時間: {first_chunk_ready_time}s")
                                    self.notify_status_update()

                                stt_info: Dict[str, str] = {}
                                sv_res: Dict[str, Any] = {}
                                stt_busy[0] = True
                                try:
                                    seg_text = await asyncio.to_thread(
                                        speech_to_text_live,
                                        pcm_np,
                                        decide_live_engine(),
                                        self._thread_cancellation_token,
                                        info_out=stt_info,
                                        sv_out=sv_res,
                                        lang_guard=lang_guard,
                                        language=asr_lang,
                                        split_sec=live_split[0],
                                        source=rec_stats.get("source") or ""
                                    )
                                finally:
                                    stt_busy[0] = False
                                if sv_res.get("tokens") is not None:
                                    live_rec.update(src="sv", text=sv_res.get("raw_text", ""), lang=sv_res.get("lang", ""),
                                                    emotion=sv_res.get("emotion", ""), tokens=sv_res["tokens"],
                                                    ts=sv_res.get("timestamps") or [])
                                    if sv_res.get("wtext") is not None:   # 有用 Whisper 比對過（高精度稿用整場的判斷再決定一次）
                                        live_rec["wtext"] = sv_res["wtext"]
                                        if sv_res.get("use") == "whisper":
                                            live_rec["use"] = "whisper"
                                    elif sv_res.get("probe_deferred") or sv_res.get("overflow_kept"):
                                        # Whisper 還沒載好先跳過比對／記片名額滿後只留音訊 (錄完才補)：之後補比對時把 Whisper 文字寫回這筆
                                        sv_res["_rec"] = live_rec
                                elif sv_res.get("qtext") is not None:
                                    # 即時稿選 Qwen3-ASR：文字跟 Whisper 即時稿一樣放 wtext (高精度稿用同一套 apply_whisper_live)，
                                    # 另記引擎 eng 與模型原始輸出 qraw (高精度稿選同一個模型時整份沿用；分階段 CER 也用)
                                    live_rec.update(eng=live_engine, wtext=sv_res["qtext"], qraw=sv_res.get("qraw", ""))
                                elif live_engine == "whisper" and seg_text:
                                    # 即時稿選 Whisper：記下 Whisper 文字，高精度稿（SenseVoice）遇到不支援的語言時改用 (refine_transcript.apply_whisper_live)
                                    live_rec["wtext"] = seg_text
                                if stt_info.get("raw_text") is not None:   # Hailo Whisper 模型原始輸出：跟切片一起存，分階段 CER 用
                                    live_rec["wraw"] = stt_info["raw_text"]
                                stt_combo.add(stt_info)
                                self.status.metrics.update(stt_combo.describe())
                                last_done_enq_t = enq_t
                                now_t = time.time()
                                now_elapsed = round(now_t - t0, 1)

                                # 🚀 首塊切片 STT 完成：無論是否有識別出文字，推論耗時皆已精確計算
                                if first_stt_output_time is None:
                                    first_stt_output_time = now_elapsed
                                    c_time = first_chunk_ready_time if first_chunk_ready_time is not None else now_elapsed
                                    first_stt_latency = max(0.1, round(first_stt_output_time - c_time, 1))
                                    self.status.metrics["first_stt_time"] = first_stt_output_time
                                    self.status.metrics["first_stt_latency"] = first_stt_latency
                                    print(f"[MeetingMinutes] 🎯 首切片 STT 完成！首進STT: {c_time}s, 首算完: {first_stt_output_time}s, 推論時差: {first_stt_latency}s")

                                if tail_closed[0]:   # 已經定稿 (尾端等太久放棄)：丟掉這段，不改逐字稿
                                    chunk_queue.task_done()
                                    continue

                                if seg_text and seg_text.strip():
                                    clean_t = seg_text.strip()
                                    clean_t = clean_t.replace("\ufffd", "").replace("\uFFFD", "")
                                    clean_t = clean_live_segment(clean_t, asr_lang)

                                    if not clean_t or clean_t in ("-", ",", "，", "。", "、"):
                                        if live_rec.get("src") == "sv":
                                            live_gap_recs.append((len(live_segments), live_rec))
                                        chunk_queue.task_done()
                                        continue

                                    live_segments.append(clean_t)
                                    live_seg_recs.append(live_rec)
                                    if self._live_tr is not None:
                                        self._live_tr.add(self._prep_for_translate(clean_t), audio=pcm_np)   # 音訊給 Whisper 翻譯引擎 (12-04)
                                    # 智慧雙語拼接 (Bilingual live stream preview)
                                    if len(live_segments) == 1:
                                        curr_preview = clean_t
                                    else:
                                        curr_preview = curr_preview + live_join_sep(live_segments[-2], clean_t, asr_lang) + clean_t
                                    if lang_guard is not None and not foreign_retro_done[0] and lang_guard.foreign_mode():
                                        # 12-19：外語會議一成立 (通常是第 3 個要比對的片) 就把前面比對過、判成外語但當時還沒換的段落
                                        # (含每場前兩片先出 SenseVoice 字的那兩片) 換成 Whisper 的字；原本要錄完才換 (下面的 retro)，網頁前兩段一直是亂碼。
                                        # 錄完的 retro 照跑 (同一份文字，結果一樣)；開頭外語、後面改講中文的會議錄完時已不是外語模式，原本前兩段會一直留著。
                                        foreign_retro_done[0] = True
                                        # P223 #4：只換外語模式成立前遺忘窗 (300 s) 內的段落；更早的單片誤判不跟著換 (錄完的 retro 照原本規則)
                                        win_s = int(live_rec.get("s", 0) or 0) - int(lang_guard.window_sec() * 16000)
                                        n_early = retro_foreign_segments(lang_guard, live_segments, live_seg_recs, clean_live_segment, min_s=win_s)
                                        if n_early:
                                            curr_preview = live_segments[0]
                                            for k in range(1, len(live_segments)):
                                                curr_preview += live_join_sep(live_segments[k - 1], live_segments[k], asr_lang) + live_segments[k]
                                            print(f"[MeetingMinutes] 外語會議成立：前面 {n_early} 段改用 Whisper 的文字 (錄音中)")
                                    self.status.transcript = curr_preview
                                    self.status.transcript_live = curr_preview
                                    self.status.metrics["stt_chars"] = len(curr_preview.replace("\n", "").strip())
                                    self.status.metrics["stt_paragraphs"] = len(live_segments)
                                    if self.status.metrics.get("first_stt_text_time") is None:   # 第一次真的出字 (底噪被濾掉的切片不算)
                                        self.status.metrics["first_stt_text_time"] = now_elapsed
                                elif live_rec.get("src") == "sv":   # SenseVoice 沒出字 (底噪)：記下位置，錄完是外語會議時插回 Whisper 的字
                                    live_gap_recs.append((len(live_segments), live_rec))

                                self.status.metrics["stt_audio_delay"] = max(0.0, round(time.time() - enq_t, 1))
                                self.notify_status_update()

                                if seg_text and seg_text.strip():
                                    # 即時向前端手機推送打字機事件
                                    from ws_manager import ws_manager
                                    await ws_manager.broadcast("transcript_stream", {
                                        "job_id": job_id,
                                        "transcript": curr_preview,
                                        "segment": clean_t,
                                        "is_final": is_final
                                    })
                            except Exception as c_err:
                                print(f"[MeetingMinutes] Live chunk STT error: {c_err}")
                        chunk_queue.task_done()
                except Exception as worker_err:
                    print(f"[MeetingMinutes] chunk_stt_worker loop error: {worker_err}")
                finally:
                    chunk_worker_done.set()

            stt_busy = [False]
            tail_closed = [False]

            def _live_npu_busy() -> bool:
                """即時稿正在用 NPU (Hailo Whisper 即時稿，或外語會議的 Whisper 比對) 而且還有切片沒轉完 → 即時翻譯先等。"""
                # 正在轉或還有切片排隊時都讓路：即時稿優先 (11-20：只看佇列時法文尾端 11.8 s、德文加大批次後 21.3 s，門檻 10 s)；
                # 翻譯靠落後時加大批次 (live_translate.BATCH_MAX_CHARS) 追進度
                if live_engine == "whisper" or (lang_guard is not None and lang_guard.foreign_mode()):
                    return stt_busy[0] or chunk_queue.qsize() > 0
                return False

            def _live_npu_shared() -> bool:
                return live_engine == "whisper" or (lang_guard is not None and lang_guard.foreign_mode())

            if live_uses_npu(live_expected) or (lang_guard is not None and not LANG_GUARD_LAZY_NPU):
                _ensure_npu_for_whisper()
            if lang_guard is not None and LANG_GUARD_LAZY_NPU:
                # 12-23 提案 (svauto-lazy-npu)：第一次要比對時才停預先整理、卸 LLM、載 Whisper (lazy_npu_on_first_need)。
                # 前 DEFER_MAX 個要比對的片本來就先出 SenseVoice 的字 (ForeignLangGuard.defer)，Whisper 晚幾秒載不影響第一段字。
                # 只停輪流模式的預先整理 (premap_alt)：共用模式 LLM 和 Whisper 同時在 NPU 上，預先整理照常
                lang_guard.on_first_need = lazy_npu_on_first_need(lang_guard, asyncio.get_running_loop(), _ensure_npu_for_whisper,
                                                                  lambda: self._premap_task if premap_alt[0] else None)
            elif lang_guard is not None:
                # 12-19：SenseVoice＋語系自動只偶爾用 Whisper 比對外語；stt_worker 預設閒置 10 s 就放開 NPU → 每次比對重載 5.5 s
                # (.228 檔案直送英文 3 分：載入 4 次、第一段字 12.3 s，語系固定 0.5 s)。開錄就先載好、錄音中不閒置釋放
                # (Hailo LLM 請求前照舊先 release，不會擋到 LLM)；LANG_GUARD_HOLD_SEC 是上限，錄完改回預設。
                lang_guard_hold_task = asyncio.create_task(asyncio.to_thread(_warm_whisper_for_lang_guard, lang_guard))
            if (m := _switch_hailo_phase(True)):
                self.status.metrics["hailo_model_live"] = m
            elif (m := _hailo_live_preloaded()):   # 選項 B 閒置時已換回錄音中模型，不必再換 (12-04)
                self.status.metrics["hailo_model_live"] = m
                self.status.metrics["hailo_live_preloaded"] = True
            self._start_live_translate(job_id, npu_busy=_live_npu_busy, npu_shared=_live_npu_shared,
                                       alt_llm_resident=lambda: not llm_released[0] and lang_guard is None)
            # (語系自動的場次照舊不開錄音中翻譯：提案 svauto-lazy-npu 讓 LLM 開錄時還在 NPU 上，但第一次要比對外語就會卸掉，
            #  翻到一半停掉；12-19 以前這種場次開錄就卸 LLM、本來就不開)
            if isinstance(self._live_tr, WhisperLiveTranslator):   # Whisper 翻譯引擎錄音中用 NPU：輪流模式先卸 LLM (12-04 demo)
                _ensure_npu_for_whisper()
            chunk_worker_task = asyncio.create_task(_chunk_stt_worker())
            self._chunk_worker_task = chunk_worker_task

            self._premap_prefix, self._premap_notes, self._premap_lang = "", [], ""
            self._premap_empty = 0
            self._premap_secs = []
            premap_stop = asyncio.Event()
            premap_alt = [False]   # 輪流 NPU 模式的預先整理 (只在這場用不到 Whisper、LLM 還常駐時；見下面啟動處)
            premap_cpu = [False]   # 輪流 NPU 模式這場用 Whisper：錄音中用 CPU 預先整理 (SUMMARY_PREMAP_WHISPER_CPU)

            async def _premap_loop():
                """錄音中預先整理：逐字稿前段穩定後 (後面還有 SUMMARY_PREMAP_LAG 字) 就逐段抽重點，結果留給錄音後的長會議整理沿用。"""
                done_upto = 0
                glossed_prefix = ""
                while not premap_stop.is_set() and not self._cancellation_token.is_set():
                    try:
                        await asyncio.wait_for(premap_stop.wait(), timeout=SUMMARY_PREMAP_POLL_S)
                    except asyncio.TimeoutError as _exc:
                        _log.debug("meeting_minutes.py:1082 略過：%s", _exc)
                    live = fix_meeting_terms(tidy_live_transcript(curr_preview))
                    # 提示詞語言跟錄音後整理相同 (2026-11-18)：原本固定用中文提示詞，英文／德文等會議 (detect_language = en) 的前幾段重點
                    # 寫成中文，錄音後又照樣沿用，紀要中英混雜 (德文 6 分 e2e：「- 認定 Kaffee 有加 Milch 且無 Sugar 的版本」)。
                    # 語言以第一段為準；之後整份逐字稿的判斷變了就停止預先整理 (錄音後整理時語言不同也不沿用)。
                    lang_now = detect_language(live)
                    if self._premap_lang and lang_now != self._premap_lang:
                        print(f"[MeetingMinutes] 逐字稿語言由 {self._premap_lang} 變成 {lang_now}，停止錄音中預先整理")
                        return
                    lim = LANG_LIMITS[lang_now]
                    end = take_stable_chunk(live, done_upto, lim["chunk"], premap_lag(premap_alt[0] or premap_cpu[0], live, done_upto))
                    if end is None or premap_stop.is_set() or self._cancellation_token.is_set():
                        continue
                    if premap_alt[0] or premap_cpu[0]:
                        # 輪流模式：引擎定了 (知道收音來源) 才送；要用 Whisper (藍牙不能用 SenseVoice 等) 就停，
                        # 不然請求失敗後重試會把 LLM 又載回 NPU，Whisper 開不了 (SUMMARY_PREMAP_WHISPER_CPU 開著就改用 CPU)
                        route = premap_alt_route(live_engine, llm_released[0], lang_now, premap_cpu[0])
                        if route == "wait":
                            continue
                        if route == "stop_whisper":
                            print("[MeetingMinutes] 輪流模式這場要用 Whisper，停止錄音中預先整理")
                            return
                        if route == "stop_lang":
                            print(f"[MeetingMinutes] 輪流模式錄音中預先整理不做 {lang_now} "
                                  f"(PI5_SUMMARY_PREMAP_ALT_LANGS={','.join(sorted(SUMMARY_PREMAP_ALT_LANGS))})，停止")
                            return
                        if route == "stop_lang_cpu":
                            print(f"[MeetingMinutes] 錄音中 CPU 預先整理不做 {lang_now} "
                                  f"(PI5_SUMMARY_DUAL_LANGS={','.join(sorted(SUMMARY_DUAL_LANGS))})，停止")
                            return
                        if route == "cpu" and not premap_cpu[0]:
                            premap_cpu[0] = True
                            self.status.metrics["summary_premap_cpu"] = True
                            print("[MeetingMinutes] 輪流模式這場用 Whisper：錄音中改用 CPU 預先整理")
                        if route == "hailo":
                            import npu_share
                            if not npu_share.alternate_llm_resident():   # 開始錄音時快到 keep_alive，第一段前 hailo-ollama 已經卸了
                                print("[MeetingMinutes] 輪流模式 LLM 已不在 NPU 上，停止錄音中預先整理 (不在錄音中載入)")
                                return
                    # 會議詞彙 (與錄音後同一套整理)：只套這一段——整份 60 分鐘逐字稿要 0.3 s (11-13 Pi 實測)，不在錄音中每 10 秒重算；
                    # 詞彙不改字數 (位置照舊)，切點在標點、詞彙全是中文字，不會跨段，接起來與錄音後整份套用相同
                    seg, _ = await asyncio.to_thread(apply_meeting_glossary, live[done_upto:end])
                    piece = seg.strip()
                    idx = len(self._premap_notes) + 1
                    t_req = time.time()
                    if premap_cpu[0]:
                        text = await premap_cpu_notes(piece, idx, lang_now,
                                                      lambda: premap_stop.is_set() or self._cancellation_token.is_set())
                        if text is None:
                            return
                    else:
                        try:
                            # 用串流：錄音結束時取消串流，hailo-ollama 會立刻停止生成 (非串流請求取消後伺服器仍會跑完，
                            # 228 實測下一個請求要多等 32 s)，NPU 才能馬上回去處理最後幾段逐字稿
                            text, _backend = await stream_map_notes(map_user_prompt(piece, idx, 0, lang_now), hailo_only=True,
                                                                    lang=lang_now, source=piece)   # 錄音中不可退回 CPU
                        except LLMError as e:
                            print(f"[MeetingMinutes] 錄音中預先整理第 {idx} 段失敗，停止預先整理: {e}")
                            return
                    if self._cancellation_token.is_set():
                        return
                    text = compact_notes(text or "", max_len=lim["note_len"], source=piece)
                    if not text:   # 沒寫出重點：放逐字稿原文開頭
                        self._premap_empty += 1
                        text = compact_notes("- " + piece[:120], max_lines=1, max_len=60, keep_transcript=True)
                    self._premap_lang = lang_now
                    self._premap_notes.append(text)
                    if not premap_cpu[0]:   # 錄完沿用時當 Hailo 每段秒數 (網頁剩餘時間)；CPU 2 執行緒的秒數不是 Hailo 的，不放
                        self._premap_secs.append(time.time() - t_req)
                    glossed_prefix += seg
                    self._premap_prefix = glossed_prefix
                    done_upto = end
                    self.status.metrics["summary_premap_chunks"] = idx
                    print(f"[MeetingMinutes] 錄音中預先整理第 {idx} 段{'(CPU)' if premap_cpu[0] else ''}："
                          f"{len(piece)} → {len(text)} 字 ({time.time() - t_req:.1f}s)")

            self._premap_task = None
            # 即時翻譯開著且網頁取消「翻譯時錄音中先整理紀要」：不預先整理，NPU 全給翻譯 (錄音後紀要較慢，見 live_translate)
            skip_for_translate = self._live_tr is not None and not load_premap_with_translate()
            if skip_for_translate:
                print("[MeetingMinutes] 即時翻譯開著、設定為錄音中不預先整理紀要")
                self.status.metrics["summary_premap_skipped"] = "live_translate"
            if SUMMARY_PREMAP and not bypass_summary and not skip_for_translate:
                try:
                    from npu_share import alternate_llm_resident, shared_group
                    if shared_group():
                        self._premap_task = asyncio.create_task(_premap_loop())
                    elif SUMMARY_PREMAP_ALT and not llm_released[0] and alternate_llm_resident():
                        # 輪流 NPU 模式、但這場只用 SenseVoice (語系固定)：錄音中 NPU 上一直是常駐的 LLM，也能預先整理
                        # (原本只在共用模式做 → 30 分會議錄完才整理 7 段)。LLM 不在 NPU 上就不做 (不在錄音中載入 4B)。
                        premap_alt[0] = True
                        self.status.metrics["summary_premap_alt"] = True
                        self._premap_task = asyncio.create_task(_premap_loop())
                    elif SUMMARY_PREMAP_ALT and SUMMARY_PREMAP_WHISPER_CPU and llm_released[0] and _alt_npu_mode():
                        # 輪流 NPU 模式、這場用 Whisper：錄音中用 CPU 預先整理 (SUMMARY_PREMAP_WHISPER_CPU，預設關)
                        premap_cpu[0] = True
                        self.status.metrics["summary_premap_cpu"] = True
                        self._premap_task = asyncio.create_task(_premap_loop())
                except Exception as e:
                    print(f"[MeetingMinutes] 錄音中預先整理未啟用: {e}")

            async def _on_pcm_slice(slice_data: bytes, is_final: bool):
                """PCM 滑動切片即時投遞至隊列"""
                if self.status.metrics.get("stt_status") == "waiting" and not is_final:
                    self.status.metrics["stt_status"] = "ingesting"
                    self.notify_status_update()
                await chunk_queue.put((slice_data, is_final, time.time()))

            # 藍牙／USB 收音的切片長度看「那種收音時實際會用的引擎」(Whisper-Medium＋中文 3–7 s；12-10 P143：回退到 Whisper 也一樣；
            # USB 12-11 起)
            ok = check_engine_ok()
            chunk_sec_bt = live_chunk_sec_bt(live_expected, whisper_model, asr_lang, sv_available=ok["sv"], qwen_available=ok["qwen"])
            chunk_sec_usb = live_chunk_sec_usb(live_expected, whisper_model, asr_lang, sv_available=ok["sv"], qwen_available=ok["qwen"])
            # 數位直送／檔案直送：Whisper-Medium＋韓文 3–7 s (12-11)，其他 8 (4–9.5 s)
            chunk_sec_digital = live_chunk_sec_digital(live_expected, whisper_model, asr_lang, sv_available=ok["sv"], qwen_available=ok["qwen"])
            self._record_task = asyncio.create_task(
                record_audio_from_mic(
                    duration_sec,
                    raw_ogg,
                    vu_callback=_on_vu,
                    cancellation_event=self._cancellation_token,
                    on_proc_started=_on_proc,
                    pcm_chunk_callback=_on_pcm_slice,
                    chunk_sec=chunk_sec_digital,
                    chunk_sec_bt=chunk_sec_bt,
                    chunk_sec_usb=chunk_sec_usb,
                    finish_early_event=self._finish_early_event,
                    stats_out=rec_stats
                )
            )

            # Progress ticker during recording
            while not self._record_task.done():
                if self._cancellation_token.is_set():
                    break
                if self._finish_early_event.is_set():
                    break
                elapsed = time.time() - t0
                self.status.elapsed = round(elapsed, 1)
                self.status.progress = min(100, int((elapsed / duration_sec) * 100))
                self.status.eta = max(0.0, float(duration_sec - elapsed))
                self.status.metrics["record_elapsed"] = round(elapsed, 1)
                if last_done_enq_t is not None:
                    self.status.metrics["stt_audio_delay"] = max(0.0, round(time.time() - last_done_enq_t, 1))
                if "dropout_live" in rec_stats:
                    self.status.metrics["link_dropout_live"] = rec_stats["dropout_live"]
                    self.status.metrics["link_arrival_live"] = rec_stats.get("arrival_live")
                decide_live_engine()   # 收音來源一確定就決定引擎（SenseVoice 先載入模型，第一個切片不用等）
                self.notify_status_update()
                await asyncio.sleep(0.5)

            if self._cancellation_token.is_set():
                print("[MeetingMinutes] Recording aborted by cancellation token.")
                await chunk_queue.put(None)
                if self._record_task and not self._record_task.done():
                    self._record_task.cancel()
                return

            try:
                record_ok = await self._record_task
            except NoMicrophoneError as e:
                await chunk_queue.put(None)
                self.status.state = "error"
                self.status.msg = f"⚠️ {e}"
                self.notify_status_update()
                return
            rec_finish_time = time.time()
            if self._live_tr is not None:
                # 換模型 (重啟 hailo-ollama) 前先暫停即時翻譯：不然這中間送出的下一批會用紀要模型、撞上重啟而斷線
                # (12-04 .228 選項 B：錄音結束 1 s 後 qwen3:4b「Server disconnected」)；進行中的那批照舊中止、紀要後重翻
                self._live_tr.pause()
            if (m := _switch_hailo_phase(False)):   # 錄音一結束就開始載入紀要用的模型
                self.status.metrics["hailo_model_post"] = m
            if lang_guard is not None:
                lang_guard.tail_only = True   # 尾端切片：還不是外語會議就不再載入 Whisper 比對 (見 sv_lang_guard.ForeignLangGuard)
                from stt_worker import stt_worker as _stt
                lang_guard_hold_task = asyncio.create_task(asyncio.to_thread(_stt.hold, None))   # 錄完：閒置釋放改回預設
            actual_record_sec = max(1.0, round(rec_finish_time - t0, 1))
            duration_sec = int(round(actual_record_sec))
            self.status.total = float(duration_sec)
            self.status.elapsed = float(duration_sec)
            self.status.metrics["record_status"] = "done"
            self.status.metrics["record_elapsed"] = float(duration_sec)
            self.status.metrics["record_total"] = float(duration_sec)
            if "dropout_pct" in rec_stats:
                # 藍牙收音品質：被剪掉的插入式靜音比例 (見 audio_splice.ZeroSplicer.dropout_pct)
                self.status.metrics["link_dropout_pct"] = rec_stats["dropout_pct"]
                self.status.metrics["link_inserted_s"] = rec_stats.get("inserted_s")
                self.status.metrics["link_arrival_pct"] = rec_stats.get("arrival_pct")

            # 錄音中預先整理：錄音一結束就停掉 (取消進行中的那段，NPU 讓給最後幾段逐字稿；
            # 7669dd3 原本等它整理完，30 分鐘 e2e 尾端等待從 3 s 變 21 s)。已完成的段落交給長會議整理沿用。
            if self._premap_task:
                premap_stop.set()
                await stop_and_wait(self._premap_task, "錄音中預先整理")
                self._premap_task = None
            if self._live_tr is not None:
                self._live_tr.close()   # 不再等新段落；剩下的段落 (含尾端切片) 翻完就結束，不擋紀要
                # 錄音結束後 NPU 先給尾端切片 (Hailo Whisper 即時稿或 SenseVoice 的外語比對) 與紀要，紀要出來再翻剩下的段落
                # (11-20：Whisper 5 分尾端等待 23.6 s、德文外語比對 70.8 s；SenseVoice 10／30 分紀要多 20／26 s)
                self._live_tr.pause()

            # 等待剩餘切片隊列消化完畢 (依據隊列深度動態等待，保證全軌切片 100% 入稿)
            await chunk_queue.put(None)
            rem_chunks = chunk_queue.qsize()
            if rem_chunks > 0:
                print(f"[MeetingMinutes] ⏳ 錄音結束，等待剩餘 {rem_chunks} 個音訊切片消化完成...")
                self.status.phase = "transcribe"
                self.status.state = "processing"
                self.status.metrics["stt_status"] = "running"
                self.status.msg = f"🎧 錄音完成！正在結算最後 {rem_chunks} 段逐字稿..."
                self.notify_status_update()

            def _tail_tick() -> None:
                now_t = time.time()
                cur_tail_wait = round(now_t - rec_finish_time, 1)
                cur_total = round(now_t - t0, 1)
                cur_rem = chunk_queue.qsize()
                self.status.phase = "transcribe"
                self.status.state = "processing"
                self.status.metrics["stt_status"] = "running"
                self.status.metrics["stt_tail_wait"] = cur_tail_wait
                self.status.metrics["total_stt_time"] = cur_total
                self.status.metrics["total_elapsed"] = cur_total
                self.status.msg = f"🎧 錄音完成！正在結算最後 {cur_rem} 段逐字稿 (尾端已等 {cur_tail_wait}s)..."
                self.notify_status_update()

            # 進度＝(已取出的切片數, 已轉出的段數)：取出最後一段後佇列就空了，轉完要靠段數與 done 判斷
            await wait_for_tail(chunk_worker_done, lambda: len(live_asr_slices) * 100000 + len(live_segments),
                                rem_chunks, _tail_tick)
            tail_closed[0] = True   # 之後才轉完的切片不再改稿 (定稿會被即時稿蓋回去)
            if live_engine == "sensevoice":   # 切片都轉完了：結束 SenseVoice 子行程，記憶體留給紀要與高精度逐字稿
                from sv_worker import sv_worker
                await asyncio.to_thread(sv_worker.shutdown)
            elif live_engine in ("qwen06", "qwen17"):   # Qwen3-ASR 常駐程式也結束 (0.6B 佔 1.2 GB、1.7B 2.9 GB，不含模型檔對映)
                import qwen_worker
                await asyncio.to_thread(qwen_worker.qwen_worker.shutdown)
            # 12-21 提案 (Mac P228 請看 2)：SenseVoice 當底噪丟掉、Whisper 比對寫出外語的片插回 (切片都轉完、錄完才插，不碰錄音中翻譯的段落順序)。
            # 放在存檔 (save_live_asr) 之前：插回的片標 use=whisper 要跟著存，分階段 CER (stage_cer.sv_stages) 照存檔重組時才有那句 (Mac P232 低2)。
            # 12-22 提案：記片名額滿後只留音訊的日／韓片，錄完是外語會議才補比對 (寫 Whisper 文字給下面的插回與存檔後的補換)；
            # 不是外語會議就丟掉、不叫 Whisper。stt_worker 錄音中 hold 著，這時 Whisper 還在 NPU 上。
            if lang_guard is not None and not self._cancellation_token.is_set():   # P236 R1：取消了就不再叫 Whisper (finally 會 take_overflow)
                # P237 R6：補比對中取消 (to_thread 被取消後執行緒照跑) 時每片之前再看一次
                await asyncio.to_thread(backfill_overflow, lang_guard, self._thread_cancellation_token.is_set)
            n_gap = insert_foreign_gaps(lang_guard, live_segments, live_seg_recs, live_gap_recs, clean_live_segment)
            if n_gap:
                print(f"[MeetingMinutes] 外語會議：插回 {n_gap} 段 SenseVoice 當底噪丟掉的 Whisper 文字")
            if chunk_worker_done.is_set() and any(s.get("src") == "sv" for s in live_asr_slices):
                # 切片全部辨識完才存 (逾時沒轉完就不存，高精度逐字稿整段重新辨識)
                import refine_transcript
                saved = await asyncio.to_thread(refine_transcript.save_live_asr, raw_ogg, live_asr_slices, live_asr_pos,
                                                refine_transcript.LIVE_ASR_SUFFIX, asr_lang)
                if saved:
                    n_sv = sum(1 for s in live_asr_slices if s.get("src") == "sv")
                    print(f"[MeetingMinutes] 即時 SenseVoice 結果已存 ({n_sv}/{len(live_asr_slices)} 片，{live_asr_pos / 16000:.1f} s)：{saved}")
            elif ((chunk_worker_done.is_set() or not sv_supported(asr_lang)) and live_engine in ("whisper", "qwen06", "qwen17")
                  and any(s.get("wtext") for s in live_asr_slices)):
                # 語系選 SenseVoice 不支援的語言 (法／西) 時尾端逾時沒轉完也存：高精度稿只能靠這些 Whisper 文字
                # (11-20 法文 6 分：尾端 85 s 逾時沒存，高精度稿改用 SenseVoice 自動偵測，整份變成亂碼英文)
                # 即時稿選 Whisper／Qwen3-ASR：存每片位置與即時稿文字 (高精度稿照舊整段 SenseVoice 重新辨識，只用來換掉 SenseVoice 不支援的語言；
                # 高精度稿選跟即時稿同一個 Qwen3-ASR 模型時整份沿用)
                import refine_transcript
                saved = await asyncio.to_thread(refine_transcript.save_live_asr, raw_ogg, live_asr_slices, live_asr_pos,
                                                refine_transcript.LIVE_WHISPER_SUFFIX, asr_lang)
                if saved:
                    n_w = sum(1 for s in live_asr_slices if s.get("wtext"))
                    print(f"[MeetingMinutes] 即時 {live_engine} 文字已存 ({n_w}/{len(live_asr_slices)} 片，{live_asr_pos / 16000:.1f} s)：{saved}")

            # Broadcast reset frame upon recording completion
            try:
                from ws_manager import ws_manager
                await ws_manager.broadcast("vu", {
                    "rms": 0.0,
                    "peak": 0.0,
                    "db": -60.0,
                    "level_pct": 0,
                    "status": "idle",
                    "bands": [0] * 8,
                    "active": False
                })
            except Exception as _exc:
                _log.debug("meeting_minutes.py:1291 略過：%s", _exc)

            if not record_ok or not os.path.exists(raw_ogg) or os.path.getsize(raw_ogg) == 0:
                if self._cancellation_token.is_set():
                    return
                raise RuntimeError("麥克風收音失敗，請確認藍牙耳麥已開機並保持連線。")

            # 錄音完成向前端廣播音檔就緒事件 (波形峰值)。背景做、不等它：4 小時母帶解碼算峰值要 21.9 s
            # (2026-11-15 .228，.cc_scratch/pe/tail_bench.py)，原本整段算進逐字稿收尾，240 分 stt_tail_wait 26.2 s (門檻 15 s)。
            self._peaks_task = asyncio.create_task(self._broadcast_audio_ready(job_id, raw_ogg, duration_sec))

            # --- PHASE 2: Transcribe Finalization ---
            if self._cancellation_token.is_set():
                return

            # 外語會議事後補換 (2026-11-19)：會議開頭判定成外語之前，比對過、判成外語但還不夠多數沒換的片段 (德文 6 分 e2e 的
            # 「Kaffee-tee」「Limo and tudo」)，錄音結束時這場確定是外語會議就換成 Whisper 的文字再出紀要。
            # 11-18 外語資料模擬 (.cc_scratch/trtest/sim_retro.py)：de／es／fr／id／th／vi 每份約換 2 片；zh／en／ja／ko／yue／台語 0 片。
            n_retro = retro_foreign_segments(lang_guard, live_segments, live_seg_recs, clean_live_segment)
            if n_retro or n_gap:
                curr_preview = live_segments[0] if live_segments else ""
                for k in range(1, len(live_segments)):
                    curr_preview += live_join_sep(live_segments[k - 1], live_segments[k], asr_lang) + live_segments[k]
                print(f"[MeetingMinutes] 外語會議：開頭 {n_retro} 段改用 Whisper 的文字")

            # ⚡ [0秒尾端極速結算] 錄音期間已並行由 Hailo-10H 完成各切片解算，直接取用已組裝逐字稿
            final_preview = curr_preview or (self.status.transcript or "")
            if not final_preview and live_segments:
                final_preview = "，".join(live_segments)

            transcript_live = final_preview
            if final_preview and len(final_preview.strip()) >= 5:
                transcript = fix_meeting_terms(tidy_live_transcript(final_preview))    # 與錄音中預先整理用同一套整理
                # 會議詞彙：同音錯字先改成使用者填的人名／公司／產品再出紀要 (meeting_glossary 檔頭有量測)
                transcript, n_gloss = await asyncio.to_thread(apply_meeting_glossary, transcript)
                if n_gloss:
                    print(f"[MeetingMinutes] 會議詞彙改 {n_gloss} 處後出紀要")
                print(f"[MeetingMinutes] ⚡ 0秒尾端等待！成功取用即時切片串流 STT (字數: {len(transcript)}，段落數: {len(live_segments)})！")
            else:
                # 保底：若即時切片為空，快速執行一次母帶轉錄
                print("[MeetingMinutes] ⚠️ 即時切片為空，降級使用母帶轉錄...")
                master_info: Dict[str, str] = {}
                master_res = await asyncio.to_thread(
                    speech_to_text,
                    raw_ogg,
                    self._thread_cancellation_token,
                    info_out=master_info
                )
                stt_combo = SttCombo(slicing="整段母帶（即時切片沒有結果時的保底）")
                stt_combo.add(master_info)
                self.status.metrics.update(stt_combo.describe())
                transcript_live = (master_res or "").strip().replace("\ufffd", "")
                transcript = fix_meeting_terms((master_res or "").strip().replace("\ufffd", "").replace("\uFFFD", "")) if master_res else "（未能辨識出清晰人聲語音）"
            if asr_lang == "yue":
                # 粵語：繫詞「系」換回「係」(P172)。即時切片已經換過 (speech_to_text_live)，這裡補母帶保底那條；auto 只在切片層判斷
                transcript = yue_colloquial_fix(transcript)
            elif asr_lang == "ms":
                # 馬來文：印尼文拼法改回馬來西亞拼法 (ms_spelling，12-14)；即時切片已經換過，這裡補母帶保底那條
                transcript = ms_spelling_fix(transcript)
            elif asr_lang in ("zh", "auto", ""):
                # 中文「待辦事項市／X方面，決議試」的「是」(zh_text，12-20)；即時切片已經換過 (重做結果不變)，這裡補母帶保底那條 (Mac P224 低5)
                transcript = zh_marker_shi(transcript)
            elif asr_lang == "de":
                # 德文：拆開寫的複合數字接回去 (de_text，12-24)；即時切片已經換過，這裡補母帶保底那條
                transcript = yue_colloquial_fix_for_language(transcript, asr_lang)
            elif asr_lang in ("ja", "ko"):
                # 日文去字間空白、韓文標點後補空白 (ja_text／ko_text，12-14)；即時切片已經換過 (重做結果不變)，這裡補母帶保底那條
                transcript = yue_colloquial_fix_for_language(transcript, asr_lang)

            if self._cancellation_token.is_set():
                print("[MeetingMinutes] Transcribe aborted by cancellation token.")
                return

            if not transcript or not transcript.strip():
                transcript = "（錄音結束，未能從耳麥中辨識出清晰人聲語音）"
            # 沒有人聲 (12-01 .229 試按、耳麥沒收到聲音)：原本照樣送 LLM，模型對著「未能辨識…」編出「會議決議：財務預算案通過」，
            # 陷入重複迴圈再換 CPU 重寫，網頁卡在「整理中」好幾分鐘。沒有人聲就不出紀要，只留逐字稿與錄音。
            no_speech = transcript.strip() in NO_SPEECH_TEXTS

            # 精確計算真實尾端等待秒數與全鏈路總耗時 (從按下開始到全稿出爐)
            final_stt_time = time.time()
            stt_tail_wait = max(0.1, round(final_stt_time - rec_finish_time, 1))
            total_stt_sec = round(final_stt_time - t0, 1)
            stt_rtf = round(stt_tail_wait / max(1.0, float(duration_sec)), 2)

            paras_count = len([p for p in transcript.split("\n\n") if p.strip()])
            chars_count = len(transcript.replace("\n", "").strip())

            self.status.metrics["stt_status"] = "done"
            self.status.metrics["stt_duration"] = stt_tail_wait
            self.status.metrics["stt_tail_wait"] = stt_tail_wait
            self.status.metrics["record_duration"] = float(duration_sec)
            self.status.metrics["total_stt_time"] = total_stt_sec
            self.status.metrics["total_elapsed"] = total_stt_sec
            self.status.metrics["is_under_210s"] = bool(total_stt_sec <= (duration_sec + 30))
            self.status.metrics["stt_rtf"] = stt_rtf
            self.status.metrics["stt_chars"] = chars_count
            self.status.metrics["stt_paragraphs"] = paras_count
            self.status.metrics["stt_chars_per_sec"] = round(chars_count / max(1.0, total_stt_sec), 1)

            self.status.transcript = transcript
            self.status.transcript_live = transcript_live or transcript
            self.status.audio_url = f"/audio/{job_id}.ogg"
            stt_desc = stt_combo.describe()

            self.result = MeetingResult(
                job=job_id,
                title="會議紀要",
                started_at=start_dt.isoformat(),
                duration=duration_sec,
                transcript=transcript,
                markdown=f"# 會議紀要\n\n## 逐字稿\n{transcript}",
                transcript_live=transcript_live or transcript,
                stt_engine=stt_desc["stt_engine"],
                stt_vad=stt_desc["stt_vad"],
                stt_post=stt_desc["stt_post"],
            )
            self._result_metrics = self.status.metrics      # 結果換成這場了，指標也要一起換：整理中取消再重新整理，不能用到更早那場的 (Mac P264f 中2)

            # ⚡ [漸進式展示] 聽寫完成立即向前端推播逐字稿與音訊波形，0秒等待！
            try:
                from ws_manager import ws_manager
                await ws_manager.broadcast("transcript_ready", {
                    "job_id": job_id,
                    "transcript": transcript,
                    "transcript_live": transcript_live or transcript,
                    "duration": duration_sec,
                    "audio_url": f"/audio/{job_id}.ogg"
                })
            except Exception as b_err:
                print(f"[MeetingMinutes] Notice broadcasting transcript_ready: {b_err}")

            # ⚡ 快速調校開關：若開啟 bypass_summary，跳過最後 AI 總結，直出完整逐字稿！
            if bypass_summary or no_speech:
                if no_speech:
                    print(f"[MeetingMinutes] 沒有辨識到人聲，不產生紀要 (尾端 {stt_tail_wait}s)")
                    self.status.msg = "🔇 沒有辨識到人聲，沒有產生紀要。可按播放器試聽有沒有錄到聲音。"
                    self.status.metrics["llm_skipped_reason"] = "no_speech"
                else:
                    print(f"[MeetingMinutes] ⚡ 啟用快速調校模式 (Bypass Summary)，跳過 LLM 總結，直接完成！尾端耗時: {stt_tail_wait}s, 總耗時: {total_stt_sec}s")
                    self.status.msg = f"🎉 逐字稿產出完成！（已啟用調校模式，跳過 AI 總結，尾端整理: {stt_tail_wait}s，總時長: {total_stt_sec}s）"
                self.status.state = "done"
                self.status.phase = "done"
                self.status.progress = 100
                self.status.eta = 0.0
                self.status.metrics["llm_status"] = "skipped"
                self.status.metrics["llm_duration"] = 0.0
                self.status.metrics["total_elapsed"] = total_stt_sec
                self.notify_status_update()
                self._save_last_meeting()
                self._meeting_done(job_id)

                try:
                    from ws_manager import ws_manager
                    await ws_manager.broadcast("completed", {
                        "job_id": job_id,
                        "status": "completed",
                        "state": "done",
                        "transcript": transcript,
                        "markdown": self.result.markdown,
                        "audio_url": f"/audio/{job_id}.ogg",
                        "metrics": self.status.metrics
                    })
                except Exception as c_err:
                    print(f"[MeetingMinutes] Notice broadcasting completed: {c_err}")
                return

            # Intermediate result update: frontend can immediately inspect transcript while AI summarizes
            self.status.phase = "summarize"
            self.status.progress = 65
            self.status.eta = 20.0
            self.status.msg = "🎧 逐字稿已出爐！AI 正在即時提煉會議紀要..."
            self.notify_status_update()

            # --- PHASE 3: Summarize (Ollama Meeting Minutes LLM with Token Streaming) ---
            if self._cancellation_token.is_set():
                return
            if not _HAILO_SWAP_DONE.is_set():   # 選項 B：錄音結束時開始換的紀要模型還在載入 (重啟 hailo-ollama＋載入約 70 s)
                self.status.msg = "🔄 正在載入紀要用的模型..."
                self.notify_status_update()
                t_swap = time.time()
                swapped = await asyncio.to_thread(_HAILO_SWAP_DONE.wait, HAILO_SWAP_WAIT_SEC)
                self.status.metrics["hailo_swap_wait_s"] = round(time.time() - t_swap, 1)
                if not swapped:
                    print(f"[MeetingMinutes] 等紀要模型載入超過 {HAILO_SWAP_WAIT_SEC:.0f} s，照常開始 (失敗會退回 CPU)")

            self.status.metrics["llm_status"] = "running"
            llm_done_event = asyncio.Event()
            llm_start = time.time()

            summary_lang = minutes_language(transcript)
            summary_plan = await self._summary_plan(transcript)
            is_long_hierarchical = summary_plan[0]
            # 紀要只用 Hailo 時 CPU 閒著：高精度逐字稿 (CPU) 現在就開始，不等紀要做完 (見 main._auto_refine_early)
            if self.on_transcript_ready is not None:
                try:
                    summary_cpu = await asyncio.to_thread(summary_may_use_cpu, summary_lang, is_long_hierarchical)
                except Exception as e:  # 查不到就照舊：紀要做完才跑高精度逐字稿
                    print(f"[MeetingMinutes] 無法判斷紀要會不會用 CPU，高精度逐字稿等紀要做完再跑: {e}")
                    summary_cpu = True
                if not summary_cpu and _llm_must_load_now(self.status.metrics):
                    # 輪流 NPU 模式要重載 4B (5.6 GB HEF，.228 主機 8 GB 每次從 SD 讀)：高精度稿 (CPU＋記憶體) 同時跑會讓載入
                    # 70 → 185 s、第一個請求逾時重試 (12-02 .228 3 分紀要 245 → 365 s)。等紀要做完再跑 (_auto_refine)。
                    print("[MeetingMinutes] 輪流模式要重新載入 LLM：高精度逐字稿等紀要做完再跑")
                elif not summary_cpu:
                    self._transcript_ready(job_id)
            llm_load_first = _llm_must_load_now(self.status.metrics)   # 輪流 NPU 模式：錄完要先載入 4B (約 70 s)
            summary_model = _hailo_summary_model()
            est_total_llm_sec = estimate_summary_seconds(self._summary_est_chars(transcript, is_long_hierarchical, summary_lang),
                                                         is_long_hierarchical,
                                                         dual=SUMMARY_DUAL_MAP and summary_lang in SUMMARY_DUAL_LANGS,
                                                         big_model="4b" in summary_model.lower(), lang=summary_lang,
                                                         load_s=LLM_LOAD_EST_S if llm_load_first else 0.0)
            self.status.metrics["summary_est_s"] = round(est_total_llm_sec, 1)   # 進度條預估，e2e 記下來和 llm_duration 比
            self._map_progress_cap = 0   # 分段整理時由 _hierarchical_summary_body 設
            self._map_tail_eta = None     # 同上：每段都有人在做之後，照兩路手上那段算剩幾秒
            self._summary_est_extra = 0.0   # 分段整理中 CPU 交回 Hailo 的段：網頁剩餘時間加上 Hailo 多做的時間

            async def _llm_ticker():
                while not llm_done_event.is_set() and not job_token.is_set():      # 這場自己的旗標：下一場開錄會換新 (Mac P264 低5)
                    await asyncio.sleep(0.8)
                    if job_token.is_set():      # 睡的時候被取消：狀態可能已經是下一場的
                        return
                    elapsed_llm = time.time() - llm_start
                    est_now = est_total_llm_sec + self._summary_est_extra
                    pct = min(96, int(65 + (elapsed_llm / est_now) * 30))
                    tail = self._map_tail_eta() if is_long_hierarchical and self._map_tail_eta is not None else None
                    rem_eta = max(1.0, est_now - elapsed_llm if tail is None else tail)
                    if not is_long_hierarchical:
                        self.status.progress = pct
                        if llm_load_first and not self.status.summary_stream:   # 還沒出第一個字：在載入模型，不是在打字
                            self.status.msg = f"🔄 正在載入 {summary_model or '紀要模型'} 寫紀要（輪流使用 NPU，約 1 分鐘）{int(elapsed_llm)}s..."
                        else:
                            self.status.msg = f"🎧 逐字稿已就緒！AI 正在提煉紀要（串流打字中 {int(elapsed_llm)}s）..."
                    else:
                        # 分段整理：進度原本只在每段做完時跳 (12-05 .228 3 分輪流模式 65% 停約 105 s)；計時器照預估慢慢走，
                        # 但不超過下一段做完時的進度 (每段跳的進度仍有意義、預估偏低時不會先衝到 96%)
                        cap = getattr(self, "_map_progress_cap", 0)
                        if cap:
                            self.status.progress = max(self.status.progress, min(cap, pct))
                    self.status.eta = round(rem_eta, 1)
                    self.status.metrics["llm_elapsed"] = round(elapsed_llm, 1)
                    self.notify_status_update()

            if isinstance(self._live_tr, WhisperLiveTranslator):
                # Whisper 翻譯引擎 (12-04 demo)：Whisper 和紀要的 LLM 不能同時在 NPU，先翻完尾端再交出 NPU
                await self._live_tr.drain()
            llm_ticker_task = asyncio.create_task(_llm_ticker())
            try:
                raw_markdown = await self._generate_summary_llm(transcript, job_id=job_id, plan=summary_plan)
            finally:
                llm_done_event.set()
                llm_ticker_task.cancel()
                if self._live_tr is not None:
                    self._live_tr.resume()   # 紀要出來了：翻錄音結束時還沒翻的段落
            if job_token.is_set():      # 關連線時出錯，取消變成 LLMError 走到這裡 (Mac P264 低5)
                return
            if llm_load_first:
                # 輪流 NPU 模式剛載入 4B (5.66 GB HEF) 寫紀要，Whisper HEF 被擠出頁快取：背景讀回來，下一場錄音載入 Whisper
                # 19.6 → 6.0 s (.228 12-05)；開始錄音就停 (npu_share.prefetch_whisper_hef)
                try:
                    from npu_share import prefetch_whisper_hef
                    prefetch_whisper_hef("紀要寫完", _recording_active)
                except Exception as e:  # 只影響下一場載入速度
                    print(f"[MeetingMinutes] Whisper HEF 讀進頁快取沒啟動: {e}")
            raw_markdown = post_process_minutes(raw_markdown, transcript)
            raw_markdown = restore_glossary_tai(raw_markdown)   # 會議詞彙寫「臺」的詞照詞彙寫回 (P235 低2；不放進 post_process_minutes，replay_diff 照舊)
            minutes_lang = minutes_language(transcript)
            raw_markdown = await self._translate_foreign_minutes_lines(raw_markdown, minutes_lang)
            self.status.summary_stream = localize_minutes(raw_markdown, minutes_lang)

            llm_dur = round(time.time() - llm_start, 2)
            total_lat = round(time.time() - rec_finish_time, 2)
            self.status.metrics["llm_status"] = "done"
            self.status.metrics["llm_duration"] = llm_dur
            _tok = self.status.metrics.get("llm_tokens") or 0
            self.status.metrics["llm_tps"] = round(_tok / llm_dur, 2) if llm_dur and _tok else 0.0
            self.status.metrics["total_latency"] = max(0.0, total_lat)

            if job_token.is_set():
                return

            parsed = localize_parsed(parse_markdown_minutes(raw_markdown), minutes_lang)

            formatted_dt = start_dt.strftime("%m-%d %H:%M")
            final_markdown = minutes_document(raw_markdown, transcript, formatted_dt, duration_sec, minutes_lang)

            self.result = MeetingResult(
                job=job_id,
                title="會議紀要" if minutes_lang == "zh" else "Meeting Minutes",
                started_at=start_dt.isoformat(),
                duration=duration_sec,
                summary=parsed["summary"],
                todos=parsed["todos"],
                decisions=parsed["decisions"],
                transcript=transcript,
                markdown=final_markdown,
                lang=minutes_lang,
                transcript_live=self.result.transcript_live if self.result else transcript,
                stt_engine=self.result.stt_engine if self.result else "",
                stt_vad=self.result.stt_vad if self.result else "",
                stt_post=self.result.stt_post if self.result else "",
                llm_backend=str(self.status.metrics.get("llm_backend") or ""),
                empty_segs=self._empty_segs,
            )

            # --- PHASE 4: Done ---
            self.status.state = "done"
            self.status.progress = 100
            self.status.eta = 0.0
            self.status.msg = "會議紀要已生成完畢。"
            self.notify_status_update()
            self._save_last_meeting()
            self._meeting_done(job_id)

        except asyncio.CancelledError:
            if self.status.job == job_id:      # 晚到的取消：畫面上已經是下一場 (或 cancel_current_job 改好的) 就不動
                self.status.state = "idle"
                self.status.msg = "任務已手動中斷。"
                self.notify_status_update()
        except Exception as e:
            if job_token.is_set():      # 同上：當下的旗標可能已經是下一場的
                return
            self.status.state = "error"
            self.status.msg = f"處理失敗: {str(e)}"
            self.notify_status_update()
        finally:
            _switch_hailo_phase(False)   # 提早結束的路徑也換回錄音後的模型 (重新整理紀要才會用它)
            _schedule_idle_live_swap()   # 選項 B：閒置一段時間後先換回錄音中模型 (12-04)
            # 任何提早結束的路徑 (取消、找不到麥克風、例外) 都要停掉錄音中預先整理
            if self.status.job in (None, job_id):      # 下一場已經開錄：不停它的預先整理 (Mac P264 低5)
                if self._premap_task and not self._premap_task.done():
                    self._premap_task.cancel()
                self._premap_task = None
            if self._live_tr is not None:
                self._live_tr.resume()   # 沒走到紀要的路徑 (不出紀要、例外)：別讓即時翻譯一直停著
            # P221 #5：取消／找不到麥克風／例外這些早退路徑走不到錄完的 hold(None)，stt_worker 閒置會停在 LANG_GUARD_HOLD_SEC。
            # 這裡一律改回預設 (正常路徑多做一次無妨)；tail_only 讓還在重試的開錄預載停手 (見 _warm_whisper_for_lang_guard)。
            # P223 #1：只收這場自己的 guard (job_guard)；舊一場的 finally 晚到時，self._lang_guard 可能已經是新一場的，不能動它。
            # P223 #2：背景 hold(None) 執行時再看一次，新一場已經開錄 (self._lang_guard 有值) 就不做，免得蓋掉新一場的 hold(600)。
            if job_guard is not None:
                job_guard.tail_only = True
                # P230 R11：沒補比對的片 (含音訊) 丟掉；錄音中翻譯的閉包會抓著 guard 到下一場開錄 (最多 6 片約 3.6 MB)
                job_guard.take_pending()
                job_guard.take_overflow()   # 錄完沒補 (逾時、取消、例外) 的留音訊片也丟掉
                if getattr(self, "_lang_guard", None) is job_guard:
                    self._lang_guard = None
                    seq = _GUARD_HOLD_SEQ[0]
                    threading.Thread(target=_reset_lang_guard_hold, args=(self, seq), daemon=True, name="stt-hold-reset").start()

    async def _old_job_stopped(self) -> bool:
        """剛按過取消時，舊工作可能還在收尾 (狀態已經改回閒置)：等它真的停下，最多 REGEN_WAIT_OLD_S 秒。
        錄音那條工作讀的是當下的 _cancellation_token，還沒停就換新的話，它會以為沒被取消接著做。"""
        old = self._current_task
        if old is None or old.done():
            return True
        await asyncio.wait({old}, timeout=REGEN_WAIT_OLD_S)
        return old.done()

    def _minutes_gap(self, processed: str) -> str:
        """重新整理出來的 (後處理完) 比手上那份多缺了什麼 (空字串＝沒有)。模型寫到上限、某段沒寫出重點都不會丟例外，直接換掉會少內容；
        手上那份本來就有同樣的缺漏 (閒聊多的會議某段本來就沒重點) 時照換，不然永遠按不成功 (Mac P264 中1)。
        有一段沒寫時逐段比：原本有、新的沒有才擋；後處理從逐字稿補回來的算有。明白寫「無」是模型的判斷，照換 (0134 複審 中1、低1)。"""
        old = self.result
        had = written_sections(old.summary, old.todos, old.decisions)
        if not had:      # 原本沒有紀要、或只有 LLM 沒回應時的保底文字：有總比沒有好 (0134 複審 低2)
            return ""
        if self._summary_cut:
            now = written_sections(**parse_markdown_minutes(processed))
            lost = [s for s in had if s not in now]
            if lost:
                return f"這次沒寫到{'、'.join(lost)}"
        if self._empty_segs > old.empty_segs:
            return f"有 {self._empty_segs} 段模型沒有寫出重點"
        return ""

    async def regenerate(self, owner: Optional[Dict[str, Any]] = None) -> str:
        """Regenerate meeting summary from existing transcript without recording again.
        寫好新的才換掉原本的紀要；取消、LLM 沒回應時原本那份不動 (12-25)。"""
        if not self.result or not self.result.transcript:
            raise ValueError("目前沒有可重新整理的逐字稿紀錄，請先錄音。")
        if self.result.transcript.strip() in NO_SPEECH_TEXTS:   # 不然按「重新整理」又會讓模型對著空稿編紀要
            raise ValueError("這段錄音沒有辨識到人聲，無法整理紀要。")

        n_cancel = self._cancel_count
        stopped = self.status.state in ("recording", "processing") or await self._old_job_stopped()
        if self._cancel_count != n_cancel:      # 等舊工作停下時又按了取消：這次就不開始 (Mac P264 低4)
            raise JobBusyError("等待時已取消，沒有開始重新整理。")
        if self.status.state in ("recording", "processing"):      # 等的時候別人可能先開始了，等完再看一次
            raise JobBusyError(self.busy_detail())
        if not stopped:
            raise JobBusyError("上一個工作還在停止，請過幾秒再按一次。")
        self.job_owner = {**(owner or {"cid": "", "name": "訪客"}), "since": time.time(), "action": "regenerate"}

        job_id = self.result.job or f"m_{int(time.time())}"
        # 錄音、逐字稿的指標留著 (原本整份換新：每個網頁的錄音時間、出稿時間變回「待命」，存檔也跟著不見，Mac P264 提醒2)
        self._regen_metrics = dict(self.status.metrics if self.status.job == job_id else self._result_metrics)
        if self._regen_metrics.get("llm_status") == "running":      # 上次整理到一半就取消：換回來時不要停在「整理中」
            del self._regen_metrics["llm_status"]
        self.status = self._result_status("正在重新整理會議紀要...", {      # npu_llm_released：錄音開始時卸過 LLM，不代表現在不在 NPU 上
            k: v for k, v in self._regen_metrics.items() if not k.startswith(("llm_", "summary_", "minutes_", "npu_llm_released"))})
        self.status.state, self.status.phase, self.status.job = "processing", "summarize", job_id
        self.status.progress, self.status.eta = 50, 25.0
        self.status.metrics["llm_status"] = "running"
        t_start = time.time()
        # 取消旗標只有開始錄音時換新：上一次按過取消 (例如取消錄音) 還設著的話，模型寫第一個字就停，寫出空的紀要
        token = self._cancellation_token = asyncio.Event()     # 這次整理只認自己的旗標：下一場開錄會再換新
        self._thread_cancellation_token = threading.Event()    # 兩個一起換 (同 start_record)
        self.notify_status_update()

        async def _regen_worker():
            try:
                transcript, _ = await asyncio.to_thread(apply_meeting_glossary, self.result.transcript)   # 會後才填／改的詞彙，重新整理時也用上
                raw_markdown = await self._generate_summary_llm(transcript, job_id=job_id)
                if self._summary_error:
                    raise RuntimeError(self._summary_error)
                raw_markdown = post_process_minutes(raw_markdown, transcript)
                raw_markdown = restore_glossary_tai(raw_markdown)   # 同上 (P235 低2)
                problem = self._minutes_gap(raw_markdown)
                if problem:
                    raise RuntimeError(problem)
                minutes_lang = minutes_language(transcript)
                raw_markdown = await self._translate_foreign_minutes_lines(raw_markdown, minutes_lang)
                if token.is_set():      # 收內層工作時可能吃掉了取消、走到這裡：不寫進去，狀態 cancel_current_job 已經改好了
                    return
                self.status.summary_stream = localize_minutes(raw_markdown, minutes_lang)
                parsed = localize_parsed(parse_markdown_minutes(raw_markdown), minutes_lang)

                start_dt = datetime.fromisoformat(self.result.started_at) if self.result.started_at else datetime.now()
                formatted_dt = start_dt.strftime("%m-%d %H:%M")
                final_markdown = minutes_document(raw_markdown, transcript, formatted_dt, self.result.duration, minutes_lang)

                self.result.summary = parsed["summary"]
                self.result.todos = parsed["todos"]
                self.result.decisions = parsed["decisions"]
                self.result.markdown = final_markdown
                self.result.empty_segs = self._empty_segs
                self.result.lang = minutes_lang
                self.result.title = "會議紀要" if minutes_lang == "zh" else "Meeting Minutes"
                m = self.status.metrics
                self.result.llm_backend = str(m.get("llm_backend") or self.result.llm_backend)
                m["llm_status"], m["llm_duration"] = "done", round(time.time() - t_start, 2)
                m["llm_tps"] = round((m.get("llm_tokens") or 0) / max(0.01, m["llm_duration"]), 2)

                self.status.state = "done"
                self.status.progress = 100
                self.status.eta = 0.0
                self.status.msg = "會議紀要已重新整理完畢。"
                if self._save_last_meeting() is False:
                    self.status.msg += "（存檔失敗：服務重開後會回到原本那份，請先另存）"
            except Exception as e:
                if token.is_set():
                    return
                print(f"[MeetingMinutes] 重新整理紀要失敗，維持原本那份: {type(e).__name__}: {e}")
                self.status.state = "error"
                self.status.metrics = self._regen_metrics
                self.status.msg = f"重新整理失敗，紀要維持原本那份：{e}"
            self.notify_status_update()   # 網頁有 WebSocket 時不輪詢：沒通知的話畫面會一直停在「整理中」

        self._current_task = asyncio.create_task(_regen_worker())   # 取消時 (cancel_current_job) 一起停
        return job_id

    def _add_est_extra(self, secs: float) -> None:
        """分段整理中多出來的工作 (CPU 交回 Hailo、逐段重點重寫)：加進網頁剩餘時間 (_llm_ticker 讀 _summary_est_extra)。"""
        self._summary_est_extra = getattr(self, "_summary_est_extra", 0.0) + max(0.0, secs)

    def _summary_est_chars(self, transcript: str, hierarchical: bool, lang: str) -> int:
        """進度條預估用的字數：分段整理會沿用錄音中預先整理的段時，只算錄完還要整理的部分
        (12-05 .228 輪流模式 60 分 SV：沿用 11 段、剩 1565 字；照整份 12,487 字估 378 s，實際 72 s，網頁剩餘時間差 5 倍)。"""
        text = (transcript or "").strip()
        if hierarchical and premap_reusable(self._premap_notes, self._premap_prefix, self._premap_lang, text, lang):
            return len(text[len(self._premap_prefix):].strip())
        return len(text)

    async def _summary_plan(self, transcript: str) -> Tuple[bool, int]:
        """(要不要分段整理, 每段字數)。超過單次上限照舊分段 (LANG_LIMITS 的 chunk)；
        短會議符合 short_split_chunk (中文、4B、兩路可用) 也分段；其餘 (False, 0) 單次整理。"""
        text = (transcript or "").strip()
        lang = minutes_language(text)
        lim = LANG_LIMITS[lang]
        if len(text) > lim["single_max"]:
            return True, lim["chunk"]
        big = "4b" in _hailo_summary_model().lower()
        if SUMMARY_SHORT_SPLIT_MIN <= 0 or not (SUMMARY_DUAL_MAP and lang == "zh" and big) or _recording_active():
            return False, 0
        if SUMMARY_JA_MINUTES == "zh" and is_japanese_text(text):
            # 日文會議寫中文紀要：切兩半是照中文會議調的 (待辦／決議由規則從中文重點擷取)，日文重點擷取不到 → 單次整理
            # (12-07 .228 ja_short 4B：切兩半 64.4 s 事實 6/19、待辦「無」；單次 147.0 s 事實 8/19、待辦 4 列)
            return False, 0
        try:
            dual_ok = await asyncio.to_thread(_dual_map_available)
        except Exception as e:  # 查不到就照舊單次
            print(f"[MeetingMinutes] 無法確認兩路可用，短會議照舊單次整理: {e}")
            return False, 0
        chunk = short_split_chunk(text, lang, big, dual_ok)
        if chunk:
            print(f"[MeetingMinutes] 短會議 {len(text)} 字：分段 (每段 <= {chunk} 字) 由 4B＋CPU 兩路整理")
        return (True, chunk) if chunk else (False, 0)

    async def _generate_hierarchical_summary_llm(self, transcript: str, job_id: Optional[str] = None,
                                                 chunk_chars: Optional[int] = None) -> str:
        """
        長逐字稿 (> SUMMARY_SINGLE_MAX_CHARS；短會議見 _summary_plan)：
        1. 依句子/子句邊界平均切成 <= SUMMARY_CHUNK_CHARS 的區塊，逐段請 LLM 條列重點 (期間模型常駐 NPU，最後一段釋放)。
        2. 每段重點以 compact_notes() 收斂 (<= 4 條、每條 <= 40 字)，再以 assemble_long_minutes() 組成三段式紀要。
        中途取消或失敗時，finally 會送 keep_alive=0 釋放 NPU，讓下一次錄音的 STT 能開 VDevice。
        """
        try:
            return await self._hierarchical_summary_body(transcript, job_id, chunk_chars)
        finally:
            if self._hailo_pinned:
                await self._release_hailo()

    async def _release_hailo(self) -> None:
        """分段整理時模型常駐 NPU；若在最後一段 (keep_alive=0) 之前中止、失敗，或最後一段 (結尾總結) 不呼叫 LLM，
        補送極短請求立即釋放，讓 STT 能開 VDevice。"""
        self._hailo_pinned = False
        try:
            from llm_backend import HAILO_BACKEND, HAILO_KEEP_ALIVE, build_messages
            if HAILO_KEEP_ALIVE > 0:
                return      # 輪流模式：LLM 留著給會後翻譯／潤稿，錄音開始才卸 (npu_share.release_llm_for_recording)
            import httpx
            payload = HAILO_BACKEND.build_chat_payload(build_messages("好"), stream=False, num_predict=1, hailo_keep_alive=0)
            async with httpx.AsyncClient(timeout=60.0) as client:
                await client.post(HAILO_BACKEND.chat_url, json=payload)
            print("[MeetingMinutes] 已送 keep_alive=0 釋放 Hailo NPU (map 中止，或結尾總結直接採用原句)")
        except Exception as e:
            print(f"[MeetingMinutes] release Hailo NPU failed: {e}")

    async def _hierarchical_summary_body(self, transcript: str, job_id: Optional[str], chunk_chars: Optional[int] = None) -> str:
        from ws_manager import ws_manager

        token = self._cancellation_token      # 開始時的旗標：下一場開錄會換新的，被取消的這次要照樣認得
        t_map = time.time()
        self._summary_est_extra = 0.0
        notes: List[str] = []
        rest = transcript
        pre, prefix, pre_lang = self._premap_notes, self._premap_prefix, self._premap_lang
        pre_secs = list(getattr(self, "_premap_secs", []))
        self._premap_notes, self._premap_prefix, self._premap_lang = [], "", ""     # 只用一次 (重新整理紀要時從頭來)
        self._premap_secs = []
        lang = minutes_language(transcript)
        seed_secs: List[float] = []   # 沿用預先整理時：那幾段 Hailo 的秒數 (錄完只剩 1 段時剩餘時間不必用先驗 75 s)
        if premap_reusable(pre, prefix, pre_lang, transcript, lang):
            notes, rest = list(pre), transcript[len(prefix):].strip()
            seed_secs = pre_secs
            self._empty_segs += self._premap_empty
            print(f"[MeetingMinutes] 沿用錄音中預先整理的 {len(pre)} 段 ({len(prefix)} 字)，剩 {len(rest)} 字")
        elif pre and pre_lang != lang:
            print(f"[MeetingMinutes] 預先整理用 {pre_lang} 提示詞、逐字稿是 {lang}，不沿用，全部重新整理")
        elif pre:
            print("[MeetingMinutes] 逐字稿前段與預先整理時不同，不沿用，全部重新整理")
        lim = LANG_LIMITS[lang]
        # 正文裡明講的交辦 (請X在…前…)：長會議待辦表優先用它，各段筆記抽出的列常是議題摘要 (見 summary_utils._long_todo_rows)
        try:
            body_todos = transcript_todo_rows(transcript, max_rows=200)
        except Exception as e:      # noqa: BLE001
            print(f"[MeetingMinutes] 正文交辦擷取失敗，長會議待辦表改用各段筆記: {e}")
            body_todos = []
        chunk = chunk_chars or lim["chunk"]
        # 結尾總結自成一段；沿用預先整理時找總結的範圍照整份逐字稿的後 30% 算 (recap_tail_ratio)
        chunks = split_with_recap(rest, chunk, tail_ratio=recap_tail_ratio(len(transcript), len(rest))) if rest else []
        total = len(notes) + len(chunks)
        has_recap = bool(chunks) and is_recap_chunk(chunks[-1])
        limits = summary_limits(summary_limit_chunks(len(transcript), chunk, total, has_recap))
        if chunk_chars and len(transcript) <= lim["single_max"]:
            # 短會議切兩半 (_summary_plan)：待辦上限照長會議算是 6 列，5 分會議正文明講的交辦有 7–8 列
            # (12-05 short_dual_ab 截掉「黃專員週一前回覆客戶」；單次整理時 LLM 寫 8–10 列) → 放寬到正文交辦的列數，最多 10。
            limits["max_todos"] = max(limits["max_todos"], min(10, len(body_todos)))
        print(f"[MeetingMinutes] 📚 長逐字稿 {len(transcript)} 字 ({lang}) → {total} 段 (每段 <= {chunk} 字)，逐段整理")
        # 網頁狀態文字：短會議切兩半 (_summary_plan) 不叫「長會議」；輪流 NPU 模式第一段 Hailo 要先載入模型 (.228 約 70 s)，
        # 這段時間進度條不動，要寫出在載入哪個模型 (12-02 Andrew：網頁要標清是哪一種)
        kind = "長會議分段整理" if len(transcript) > lim["single_max"] else "分段整理"
        load_note = []
        if _llm_must_load_now(self.status.metrics):
            load_note.append(f"先載入 {_hailo_summary_model() or '紀要模型'}，輪流使用 NPU，約 1 分鐘")
        self.status.metrics["summary_chunks"] = total
        self.status.metrics["summary_premap_used"] = len(notes)
        plan = keep_alive_plan(total, SUMMARY_MAP_SEC_PER_CHUNK, SUMMARY_MAP_KEEP_ALIVE_MAX)
        base = len(notes)
        slots: List[Optional[str]] = list(notes) + [None] * len(chunks)   # 第 i 個 = 第 i+1 段的重點
        todo = list(range(base, total))                                  # 還沒整理的段 (slots 的索引)
        if todo and total > 1 and is_recap_chunk(chunks[-1]) and \
                len(chunks[-1]) <= SUMMARY_RECAP_VERBATIM_MAX * (3 if lang == "en" else 1):
            # 口頭總結直接用原句 (見 summary_utils.recap_notes)；模型仍常駐時由 finally 的 _release_hailo() 釋放 NPU
            slots[-1] = recap_notes(chunks[-1])
            todo.pop()
            print(f"[MeetingMinutes] 段 {total}/{total}: 結尾總結 {len(chunks[-1])} 字，直接採用原句")

        def progress_cap(done: int) -> int:
            """下一段做完時 finish 會設的進度減 1 (全部做完 95)：_llm_ticker 慢慢走的上限。"""
            return 95 if done >= total else int(60 + (done + 1) / max(1, total) * 35) - 1
        self._map_progress_cap = progress_cap(sum(1 for s in slots if s is not None))
        lock = asyncio.Lock()
        cpu_done: List[int] = []
        cpu_inflight: List[int] = []    # CPU 那一路正在做的段
        racing: set = set()             # Hailo 也在做的 CPU 段 (hailo_race)
        raced_once: set = set()         # Hailo 同時做過的段
        finished: set = set()           # 已經 finish 的段 (同一段兩路都在做時只收先寫完的)
        hailo_raced: List[int] = []     # Hailo 搶先寫完的 CPU 段
        durations: Dict[str, List[float]] = {"hailo": [], "cpu": []}
        hailo_started: List[Optional[float]] = [None]   # Hailo 手上這段的開始時間；None = 閒著
        cpu_rejected: set = set()       # CPU 寫壞交回 Hailo 的段 (CPU 不再拿)
        hailo_plain: List[float] = list(seed_secs)   # Hailo 每段秒數，不含要先載入模型的那段 (網頁剩餘時間用；含沿用的預先整理)
        cpu_alive = [False]             # CPU 那一路還在做
        hailo_now: Dict[str, Any] = {"t0": None, "loading": False}   # Hailo 手上那段開始寫的時間、是否還在載入 (剩餘時間用)
        cpu_started: Dict[int, float] = {}                          # CPU 手上那段 → 開始時間
        # CPU 每段秒數，不含 4B 載入期間開始的段 (載入時讀 5.6 GB HEF，CPU 那段慢一倍：12-06 Whisper 30 分 121 s vs 之後 45–62 s；
        # 網頁剩餘時間用)。load_done＝4B 載完的時間 (不必載入＝0；載入中＝None)
        cpu_plain: List[float] = []
        load_done: List[Optional[float]] = [None if load_note else 0.0]

        def tail_eta() -> Optional[float]:
            """每段都有人在做了 (todo 空)：照兩路手上那段算還要幾秒；還有段沒人拿就 None (照總預估)。"""
            if todo:
                return None
            return inflight_eta(time.time(), hailo_now["t0"], hailo_now["loading"], hailo_plain,
                                list(cpu_started.values()), cpu_plain)
        self._map_tail_eta = tail_eta

        def cancelled() -> bool:
            return bool(token and token.is_set())

        def hailo_extra(secs: float, shared: bool = True) -> None:
            """Hailo 那一路多花 secs 秒 (逐段重寫、CPU 交回的段) 加到網頁剩餘時間；CPU 那一路還在做、也還有段可拿時兩路分攤。"""
            shared = shared and cpu_alive[0] and any(s not in cpu_rejected for s in todo)
            self._add_est_extra(dual_map_extra(secs, hailo_plain, cpu_plain, shared))

        async def take(from_back: bool) -> Optional[int]:
            async with lock:
                pool = [s for s in todo if s not in cpu_rejected] if from_back else todo
                if not pool:
                    return None
                if from_back and len(todo) == 1:
                    elapsed = None if hailo_started[0] is None else time.time() - hailo_started[0]
                    if not cpu_should_take_last(durations["hailo"], durations["cpu"], elapsed):
                        return None   # 最後一段 Hailo 會比較早做完：CPU 那一路收工
                slot = pool[-1] if from_back else pool[0]
                todo.remove(slot)
                if not from_back:
                    hailo_started[0] = time.time()
                return slot

        async def finish(slot: int, text: str, label: str, secs: float) -> None:
            piece = chunks[slot - base]
            text = compact_notes(text or "", max_len=lim["note_len"], source=piece)
            if not text:   # LLM 失敗：保留原文開頭，避免這段在紀要中消失
                self._empty_segs += 1
                text = compact_notes("- " + piece[:lim["note_len"] * 3], max_lines=1, max_len=lim["note_len"] + 20, keep_transcript=True)
            slots[slot] = text
            done = sum(1 for s in slots if s is not None)
            print(f"[MeetingMinutes] 段 {slot + 1}/{total}: {len(piece)} → {len(text)} 字 ({secs:.1f}s, {label})")
            self.status.progress = max(self.status.progress, int(60 + done / max(1, total) * 35))
            self._map_progress_cap = progress_cap(done)
            self.notify_status_update()
            # 逐段把目前組出的紀要推給前端，使用者不必等全部完成
            partial = localize_minutes(assemble_long_minutes([s for s in slots if s is not None],
                                                             body_todos=body_todos, **limits), lang)
            self.status.summary_stream = partial
            if job_id:
                await ws_manager.broadcast("summary_stream", {"job_id": job_id, "token": "", "accumulated": partial})

        async def claim(slot: int) -> bool:
            """同一段兩路都在做時，先寫出重點的那一路才 finish (另一路的結果丟掉)。"""
            async with lock:
                if slot in finished:
                    return False
                finished.add(slot)
                return True

        async def hailo_race(slot: int) -> None:
            """Hailo 沒有新段可拿、CPU 還在做某一段時，Hailo 也做同一段，誰先寫出重點用誰的 (2026-11-18)。
            .228 journal 11-16～18 的 36 場兩路同時整理：錄音後通常只剩 2 段，CPU 拿最後一段要 45–116 s (中位 59 s)，
            Hailo 一段 10–53 s；用各場預先整理的 Hailo 每段秒數推估，15 場若最後一段也給 Hailo 會更早做完 (podcast 20:46 那場 CPU 55 s 沒寫出重點才交回 Hailo，紀要 72.6 s)。
            Hailo 這時本來就閒著、CPU 不多用；CPU 先做完就取消 Hailo 串流 (模型仍常駐時由 finally 的 _release_hailo 釋放)。"""
            racing.add(slot)
            raced_once.add(slot)
            try:
                await _hailo_race_body(slot)
            finally:
                async with lock:
                    racing.discard(slot)
                    # 兩路都沒寫出重點：CPU 已經放手 (不在 cpu_inflight) 時交回待辦，Hailo 用一般流程重做 (失敗時保留原文開頭)
                    if slot not in finished and slot not in cpu_inflight and slot not in todo:
                        todo.append(slot)

        async def _hailo_race_body(slot: int) -> None:
            self.status.msg = f"📝 {kind}：第 {slot + 1}/{total} 段 (Hailo 與 CPU 同時)..."
            self.notify_status_update()
            t_req = time.time()
            self._hailo_pinned = True
            task = asyncio.ensure_future(stream_map_notes(map_user_prompt(chunks[slot - base], slot + 1, total, lang),
                                                          keep_alive=plan[slot], lang=lang, source=chunks[slot - base],
                                                          on_retry=lambda t0=t_req: hailo_extra(time.time() - t0)))
            while not task.done():
                await wait_or_stop(task, DUAL_MAP_POLL_S)
                if not task.done() and (slot in finished or cancelled()):
                    task.cancel()
                    try:
                        await task
                    except asyncio.CancelledError as _exc:
                        _log.debug("meeting_minutes.py:1765 略過：%s", _exc)
                    why = "CPU 先寫完" if slot in finished else "紀要取消"
                    print(f"[MeetingMinutes] 第 {slot + 1}/{total} 段{why}，取消 Hailo 那一份 ({time.time() - t_req:.1f}s)")
                    return
            try:
                text, backend = task.result()
            except LLMError as e:
                print(f"[MeetingMinutes] 第 {slot + 1}/{total} 段 Hailo 同時整理失敗，等 CPU: {e}")
                return
            label = "-"
            if backend is not None:
                self.status.metrics["llm_backend"] = label = backend.label
                if plan[slot] is None and backend.is_hailo:
                    self._hailo_pinned = False
            if not compact_notes(text or "", max_len=lim["note_len"], source=chunks[slot - base]):
                print(f"[MeetingMinutes] 第 {slot + 1}/{total} 段 Hailo 同時整理沒有寫出重點，等 CPU")
                return
            if await claim(slot):
                durations["hailo"].append(time.time() - t_req)
                hailo_plain.append(time.time() - t_req)
                hailo_raced.append(slot)
                await finish(slot, text, label, time.time() - t_req)

        async def hailo_worker() -> None:
            while not cancelled():
                slot = await take(False)
                if slot is None:
                    async with lock:   # 每段最多同時做一次 (Hailo 也沒寫出重點就等 CPU，不重複送)
                        busy = [s for s in cpu_inflight if s not in finished and s not in raced_once]
                    if busy:
                        await hailo_race(busy[0])
                        continue
                    return
                plain_msg = f"📝 {kind}：第 {slot + 1}/{total} 段..."
                extra: Dict[str, Any] = {}
                t_req, text, label, failed = time.time(), "", "-", ""
                t_work = [t_req]          # 這段開始寫的時間；要先載入模型的那段＝第一個字出來 (載完)
                loading = bool(load_note)
                hailo_now["t0"], hailo_now["loading"] = t_req, loading
                if load_note:   # 只有第一段要載入；第一個字出來＝載完，拿掉「先載入」
                    self.status.msg = loading_msg = f"📝 {kind}：第 {slot + 1}/{total} 段 ({load_note.pop()})..."

                    def loaded(loading_msg=loading_msg, plain_msg=plain_msg, t_work=t_work) -> None:
                        t_work[0] = time.time()
                        hailo_now["t0"], hailo_now["loading"] = t_work[0], False
                        load_done[0] = t_work[0]
                        if self.status.msg == loading_msg:
                            self.status.msg = plain_msg
                            self.notify_status_update()
                    extra["on_first_token"] = loaded
                else:
                    self.status.msg = plain_msg
                self.notify_status_update()
                ka = plan[slot]   # None = 這是載入視窗的最後一段，完成即卸載
                # 這段寫壞要重寫：網頁剩餘時間加上第一次用掉的時間 (12-05 D 30 分：錄完最後一段 4B 重寫，預估 67 s、實際 125 s)；
                # 載入模型的時間不算 (預估本來就含載入)
                def retried(t_work=t_work) -> None:
                    hailo_extra(time.time() - t_work[0])
                    hailo_now["t0"] = time.time()   # 重寫＝再寫一段
                extra["on_retry"] = retried
                try:
                    self._hailo_pinned = True
                    text, backend = await stream_map_notes(map_user_prompt(chunks[slot - base], slot + 1, total, lang),
                                                           keep_alive=ka, lang=lang, source=chunks[slot - base], **extra)
                    if backend is not None:
                        self.status.metrics["llm_backend"] = label = backend.label
                    if ka is None and backend is not None and backend.is_hailo:
                        self._hailo_pinned = False   # 帶預設 keep_alive=0，完成即釋放 NPU
                except LLMError as e:
                    print(f"[MeetingMinutes] 第 {slot + 1}/{total} 段整理失敗: {e}")
                    failed = str(e) or type(e).__name__
                durations["hailo"].append(time.time() - t_req)
                if not loading:
                    hailo_plain.append(time.time() - t_req)
                hailo_started[0] = None
                hailo_now["t0"], hailo_now["loading"] = None, False
                if loading and load_done[0] is None:   # 沒出字就結束 (失敗)：之後的 CPU 段照常算
                    load_done[0] = time.time()
                if await claim(slot):
                    if failed:   # 這段沒人寫得出來，紀要裡放的是逐字稿原文
                        self._summary_error = f"第 {slot + 1}/{total} 段整理失敗：{failed}"
                    await finish(slot, text, label, time.time() - t_req)
                if ka is None and todo:
                    await asyncio.sleep(3.0)   # 視窗切換：等 hailo-ollama 卸載完成再送下一段 (避免撞上卸載)

        async def cpu_worker() -> None:
            while not cancelled() and not _recording_active():
                slot = await take(True)
                if slot is None:
                    return
                t_req = time.time()
                cpu_inflight.append(slot)
                cpu_started[slot] = t_req
                try:
                    text, backend, stopped = await stream_map_notes_cpu(
                        map_user_prompt(chunks[slot - base], slot + 1, total, lang), lang=lang,
                        should_stop=lambda: _recording_active() or slot in finished)
                except LLMError as e:
                    text, backend, stopped = "", None, True
                    print(f"[MeetingMinutes] 第 {slot + 1}/{total} 段 CPU 整理失敗，交回 Hailo: {e}")
                finally:
                    cpu_inflight.remove(slot)
                    cpu_started.pop(slot, None)
                if slot in finished:   # Hailo 同時做同一段、先寫完了 (hailo_race)：CPU 那一路收工
                    print(f"[MeetingMinutes] 第 {slot + 1}/{total} 段 Hailo 先寫完，CPU 那一路收工 ({time.time() - t_req:.1f}s)")
                    return
                if stopped:   # 開始錄音 (或 CPU 失敗)：這段交回 Hailo，CPU 那一路不再接新段
                    async with lock:
                        if slot not in racing:   # Hailo 正在做同一段就不必交回
                            todo.append(slot)
                    print(f"[MeetingMinutes] CPU 整理那一路停止，第 {slot + 1}/{total} 段交回 Hailo")
                    return
                piece = chunks[slot - base]
                cpu_kept = compact_notes(text or "", max_len=lim["note_len"], source=piece)
                too_little = lang == "zh" and len(piece) >= MAP_RETRY_SOURCE_MIN and len(cpu_kept) < MAP_RETRY_KEPT_MIN
                if not cpu_kept or too_little:
                    # CPU qwen2.5:3b 遇到跟範例議題無關的內容會只照抄範例標籤：podcast 最後一段重跑 2 次都是
                    # 「- 教育訓練：-／- 客戶訂單：-／- 預算：」(11-16，exp_last_chunk.py)，compact_notes 全部不收 → 原本退回逐字稿原句。
                    # 只剩一點點也算 (12-05 .228 30 分 SV：972 字的段整理完 8 字被採用，同段 A 那次 86 字；4B 那一路有重寫，CPU 這邊交回)。
                    # 交回 Hailo 重做（同一段 Hailo 寫得出重點），排在 Hailo 下一個；CPU 那一路繼續從後面拿別段 (cpu_rejected 不再拿這段)。
                    # 原本交回後 CPU 那一路就收工：12-05 .228 輪流模式 Whisper 60 分，CPU 第一段 42 字交回 → 4B 一個人做 12 段，錄完 1127 s。
                    async with lock:
                        cpu_rejected.add(slot)
                        if slot not in racing:   # Hailo 正在做同一段就不必交回
                            todo.insert(0, slot)
                            # Hailo 要多做這一段：網頁剩餘時間加一段 Hailo 的時間 (12-05 .228 30 分 SV：CPU 0 字交回，
                            # 4B 做完第 5 段 94.9 s 再做第 6 段 135.1 s，錄完 230 s)；CPU 還會繼續做別段時兩路分攤 (hailo_extra)
                            took = hailo_plain
                            hailo_extra(statistics.median(took) if took else float(SUMMARY_MAP_SEC_PER_CHUNK),
                                        shared=not cpu_lane_should_quit(len(cpu_rejected), len(cpu_done)))
                    print(f"[MeetingMinutes] 第 {slot + 1}/{total} 段 CPU 沒有寫出重點 (整理完 {len(cpu_kept)} 字)，交回 Hailo")
                    if cpu_lane_should_quit(len(cpu_rejected), len(cpu_done)):   # 一直寫壞 (例如內容不合 CPU 模型)：不再佔 CPU
                        print(f"[MeetingMinutes] CPU 那一路寫壞 {len(cpu_rejected)} 段，收工")
                        return
                    continue
                if await claim(slot):
                    cpu_done.append(slot)
                    durations["cpu"].append(time.time() - t_req)
                    if load_done[0] is not None and t_req >= load_done[0]:
                        cpu_plain.append(time.time() - t_req)
                    await finish(slot, text, getattr(backend, "label", "-"), time.time() - t_req)

        async def cpu_lane() -> None:
            cpu_alive[0] = True
            try:
                await cpu_worker()
            finally:
                cpu_alive[0] = False

        workers = [hailo_worker()]
        # 預設只用在中文 (SUMMARY_DUAL_LANGS)：英文長會議 1.7B 時期 CPU qwen2.5:3b 的重點寫成「- Budget:」再接幾行子項目
        # (2026-11-15，BIG_CHANGE_STATUS #36)；12-06 4B 時期格式正常、快一倍但紀要事實 −6%，預設照舊只用 Hailo。
        if SUMMARY_DUAL_MAP and lang in SUMMARY_DUAL_LANGS and len(todo) >= 2 and not _recording_active() \
                and await asyncio.to_thread(_dual_map_available):
            workers.append(cpu_lane())
        await asyncio.gather(*workers)
        if todo and not cancelled():   # CPU 那一路在 Hailo 做完之後才交回的段
            await hailo_worker()
        if cancelled():
            self._map_tail_eta = None
            return ""
        self.status.metrics["summary_cpu_chunks"] = len(cpu_done)
        self.status.metrics["summary_hailo_raced"] = len(hailo_raced)
        notes = [s for s in slots if s is not None]
        # 長會議沒有單次的 LLM 原文；存逐段重點（compact_notes 之後、組紀要之前）給 e2e／實錄存檔追查
        # (11-16 podcast 紀要出現「- AI記錄：蔣」這種條目，事後查不到是模型寫的還是後處理切的)
        self.status.summary_raw = "\n\n".join(notes)
        # 照抄提示詞範例的標籤在組紀要前就拿掉：assemble_long_minutes 以標籤分議題挑條目，
        # 一堆「教育訓練：」會被當成同一個議題 (11-16 podcast 第三次，10 段 36 條重點有 22 條是範例標籤)
        notes = [strip_unspoken_example_labels(n, transcript, MAP_EXAMPLE_LABELS) for n in notes]
        if lang == "en" and SUMMARY_EN_DENSE_FIRST and english_share(transcript) >= 0.5:
            # 英文：每段重點裡數字／專有名詞多的排前面 (摘要多取每段第 1 條)；結尾總結那段照原順序 (決議依總結的順序)。
            # 只量過英文：法／西／馬來文 (detect_language 也是 en) english_share 0.00–0.06，不套
            notes = [n if has_recap and i == len(notes) - 1 else dense_lines_first(n) for i, n in enumerate(notes)]

        self.status.metrics["summary_map_s"] = round(time.time() - t_map, 1)
        # 最後一段優先 (tail_lines) 是為了結尾總結；沒有總結的會議 (podcast) 各段平均挑，不讓最後幾分鐘佔掉一半摘要
        self._map_tail_eta = None
        full_text = assemble_long_minutes(notes, body_todos=body_todos, tail_lines=4 if has_recap else 0, **limits)
        self.status.summary_stream = localize_minutes(full_text, lang)
        print(f"[MeetingMinutes] 長會議紀要完成：{total} 段，{time.time() - t_map:.1f}s")
        return full_text

    async def _generate_summary_llm(self, transcript: str, job_id: Optional[str] = None,
                                    plan: Optional[Tuple[bool, int]] = None) -> str:
        """Call Ollama LLM to synthesize meeting minutes with real-time SSE token streaming.
        plan＝_summary_plan() 的結果 (呼叫端已算過就傳進來，進度條預估與這裡用同一個決定)。"""
        self._summary_error, self._empty_segs, self._summary_cut = "", 0, False
        cancel_flag = self._cancellation_token      # 同 _hierarchical_summary_body
        clean_transcript = transcript.strip()
        lang = minutes_language(clean_transcript)
        lim = LANG_LIMITS[lang]
        hierarchical, chunk = plan if plan is not None else await self._summary_plan(clean_transcript)
        if hierarchical:
            return await self._generate_hierarchical_summary_llm(clean_transcript, job_id=job_id, chunk_chars=chunk)

        from ws_manager import ws_manager

        # 2026-10-22 e2e 提示詞 A/B (Hailo qwen3:1.7b，同一份含辨識錯誤的逐字稿)：
        # 舊版把「（核心重點 1…）」等佔位說明寫在輸出範本內，小模型會照抄且 num_predict=220 讓待辦/決議被截斷 (事實命中 6/9)；
        # 改為規則放 system、範本不含佔位文字、摘要依議題分點並要求保留數字/日期/金額/人名 → 8/9。
        system_msg = lim["minutes_sys"]
        prompt = (f"会議の文字起こし：\n{transcript}\n\n議事録を書いてください：" if lang == "ja"
                  else f"逐字稿：\n{transcript}\n\n請輸出會議紀要{ja_to_zh_note(transcript)}：" if lang == "zh"
                  else f"Transcript:\n{transcript}\n\nWrite the meeting minutes:")

        accumulated = []
        n_tokens: Optional[int] = None    # 提早停止時記下實際生成的 token 數 (accumulated 會被截成一段)
        used_backend_label = "n/a"
        try:
            # num_predict 380 → 480 (2026-10-31 228 A/B，9 份容易截斷的 3–5 分鐘逐字稿)：「待辦／決議未產生」4/9 → 1/9，
            # 回顧事實與議題覆蓋持平，平均多 16 s (只有本來會被截斷的輸出才會變長)。
            # 逐字稿超過 SUMMARY_LONG_SINGLE_CHARS 字 (約 4–5 分鐘) 時上限再放寬到 600 (2026-11-02 228 A/B，5 份 5 分鐘逐字稿各 2 次)：
            # 480 時 10 次有 3 次「待辦未產生」，600 時 1 次；平均多 5 s、最多 131 s；回顧 0.80／0.70、議題 0.90／0.90 都在雜訊內。
            npred = 600 if len(clean_transcript) > lim["long_single"] else 480
            from contextlib import aclosing
            for attempt in range(2):
                looped = False
                # 第二次 (第一次陷入重複迴圈)：改用 CPU qwen2.5:3b 重寫 (錄音已結束，可以用 CPU)
                async with aclosing(aiter_chat_stream(prompt, system=system_msg, temperature=0.2, num_predict=npred, timeout=180.0,
                                                      hailo_retries=2, cpu_first=attempt > 0)) as stream:
                  async for token, _done, backend in stream:
                      used_backend_label = backend.label
                      if cancel_flag and cancel_flag.is_set():
                          print("[MeetingMinutes] LLM generation aborted by cancellation token.")
                          return ""
                      if token:
                          accumulated.append(token)
                          # 逐 Token 打字機串流廣播
                          curr_text = "".join(accumulated)
                          self.status.summary_stream = curr_text
                          self.status.metrics["llm_tokens"] = len(accumulated)
                          if job_id:
                              await ws_manager.broadcast("summary_stream", {
                                  "job_id": job_id,
                                  "token": token,
                                  "accumulated": curr_text
                              })
                          # 三段都寫完後模型又開新區塊 (---、**Recap** …)：後面會被丟掉，停止生成 (關閉串流 hailo-ollama 會立刻停)
                          extra_at = minutes_extra_start(curr_text)
                          if extra_at is not None:
                              n_tokens = len(accumulated)
                              accumulated = [curr_text[:extra_at]]
                              self.status.metrics["llm_early_stop"] = True
                              print(f"[MeetingMinutes] 紀要三段已寫完，模型開始多寫 ({curr_text[extra_at:extra_at + 20]!r})，停止生成")
                              break
                          # 整塊條列照抄 (11-22 W27 英文 en_long：重抄到 600 tokens、134 s)：內容第一遍已寫完，截斷停止、不重寫
                          if "\n" in token:
                              rep_at = line_repeat_start(curr_text)
                              if rep_at is not None:
                                  n_tokens = len(accumulated)
                                  accumulated = [curr_text[:rep_at]]
                                  self.status.metrics["llm_early_stop"] = True
                                  print(f"[MeetingMinutes] 紀要開始整塊重抄 ({curr_text[rep_at:rep_at + 30]!r})，停止生成")
                                  break
                          # 重複迴圈 (11-19 越南文：「Hà, Hà, Hà…」寫滿 600 tokens、138 s)：每 8 個 token 檢查一次，停止生成
                          if len(accumulated) % 8 == 0:
                              loop_at = generation_loop_start(curr_text)
                              if loop_at is not None:
                                  looped = True
                                  print(f"[MeetingMinutes] 紀要陷入重複迴圈 ({curr_text[loop_at:loop_at + 30]!r})，第 {attempt + 1} 次，停止生成")
                                  accumulated = [curr_text[:loop_at]]
                                  break
                if not looped or attempt > 0:
                    break
                accumulated = []
                self.status.metrics["llm_loop_retry"] = True

            self.status.summary_raw = "".join(accumulated)   # 原文先存一份給 e2e 存檔 (JobStatus.summary_raw)
            full_text = clean_summary_markdown(to_internal_sections("".join(accumulated)))   # 英文標題先換成內部的中文標題
            if full_text:
                unwritten = _has_unwritten_section(full_text)    # 只寫了標題的那段下一行會補成「無」，先看
                full_text = ensure_sections(full_text)   # 被 num_predict 截斷時明確標示缺段，不捏造
                self._summary_cut = unwritten or SECTION_MISSING_NOTE in full_text
                full_text = _safe_post(merge_recap_into_minutes, full_text, clean_transcript)   # 補上結尾口頭總結漏掉的待辦與決議 (逐字稿原句)
                full_text = _safe_post(merge_body_todos, full_text, clean_transcript)   # 正文裡明講的交辦 (請X在…前…) 也補進待辦表
                full_text = _safe_post(fill_missing_topics, full_text, clean_transcript)   # 摘要漏掉的後段議題用逐字稿原句補一條
                shown = localize_minutes(full_text, lang)                          # 回傳內部格式，畫面上顯示該語言
                self.status.summary_stream = shown
                self.status.metrics["llm_tokens"] = n_tokens if n_tokens is not None else len(accumulated)
                self.status.metrics["llm_backend"] = used_backend_label
                if job_id:
                    await ws_manager.broadcast("summary_stream", {
                        "job_id": job_id,
                        "token": "",
                        "accumulated": shown
                    })
                print(f"[MeetingMinutes] Summary generated by {used_backend_label} ({self.status.metrics.get('llm_tokens')} tokens)")   # 提早停止時 accumulated 被截成一段，len 會是 1 (11-25 log「(1 tokens)」)
                return full_text
        except LLMError as e:
            print(f"[MeetingMinutes] Streaming LLM error ({used_backend_label}): {e}")
            self._summary_error = str(e) or type(e).__name__

        self._summary_error = self._summary_error or "模型沒有寫出紀要"
        if accumulated:
            return merge_recap_into_minutes(ensure_sections(clean_summary_markdown(to_internal_sections("".join(accumulated)))),
                                            clean_transcript)
        return (f"## 摘要\n- {FALLBACK_ITEMS[0]}\n\n## 待辦\n| 事項 | 負責人 | 時間 |\n|---|---|---|\n| {FALLBACK_ITEMS[1]} | 全體 | 待定 |\n\n"
                f"## 決議\n- {FALLBACK_ITEMS[2]}")

    def _start_live_translate(self, job_id: Optional[str], npu_busy: Callable[[], bool] = lambda: False,
                              npu_shared: Callable[[], bool] = lambda: False,
                              alt_llm_resident: Optional[Callable[[], bool]] = None) -> None:
        """這場錄音的即時翻譯 (網頁選的目標語言；off 或 Hailo 不在時不開)。
        alt_llm_resident (12-07)：輪流 NPU 模式下這場的 LLM 還留在 NPU 嗎 (即時稿不用 NPU：SenseVoice 固定語系、Qwen3-ASR)。
        留著才翻；錄音中途被卸掉 (即時稿退回 Whisper) 就停。沒給＝輪流模式不翻 (原本的行為)。"""
        self._stop_live_translate(keep_tail=True)
        self.status.translation_live = None
        try:
            from npu_share import shared_group
            # Whisper 翻譯引擎 (PI5_LIVE_TRANSLATE_ENGINE=whisper，12-04 demo) 用 stt_worker 的 Whisper，不需要 LLM 共用群組
            alt = LIVE_TRANSLATE_ENGINE != "whisper" and not shared_group()
        except Exception as e:
            print(f"[MeetingMinutes] 即時翻譯未啟用: {e}")
            self.status.metrics["live_tr_mode"] = "unavailable"
            return
        # 輪流模式的目標語言另存一份、預設關 (live_translate.LIVE_TR_ALT_DEFAULT)
        mode = effective_live_translate_mode(load_live_translate_preference(alt=alt), getattr(self, "_asr_lang", "auto"))
        self.status.metrics["live_tr_mode"] = mode
        if mode == "off":
            return
        if not live_translate_allowed(alt, alt_llm_resident):
            print("[MeetingMinutes] 即時翻譯未啟用：輪流模式這場錄音中 NPU 給 Whisper 用，LLM 不在 (錄音中不可用 CPU 翻譯)")
            self.status.metrics["live_tr_mode"] = "unavailable"
            return
        if alt:
            self.status.metrics["live_tr_alt"] = True   # 輪流模式、LLM 常駐 NPU 時的即時翻譯 (用寫紀要的大模型)

        async def on_update(tr: LiveTranslator) -> None:
            try:   # 逐段結果存 RAM 磁碟 (localnote_state/<job>.live_tr.json，量測延遲／正確率用；零磁碟寫入)
                await asyncio.to_thread(_save_live_translation, job_id, tr.dump())
            except (OSError, TypeError, ValueError) as e:
                print(f"[MeetingMinutes] 即時翻譯結果存檔失敗：{e}")
            if self.status.job != job_id:   # 已經是下一場錄音 (上一場尾端段落在背景翻完)：只存檔，不蓋掉畫面
                return
            self.status.translation_live = tr.text()
            self.status.metrics.update(tr.stats())
            from ws_manager import ws_manager
            await ws_manager.broadcast("translation_stream", {"job_id": job_id, "text": self.status.translation_live})
            self.notify_status_update()

        def should_stop() -> bool:
            # 輪流模式：LLM 中途被卸掉 (收音來源確定後即時稿退回 Whisper) 就停，再送請求會把 LLM 載回 NPU、Whisper 開不了。
            # 看的是「現在這場」：這場已錄完、尾端在背景翻時，下一場為 Whisper 卸了 LLM 也要停 (12-24 .228：葡文會議尾端
            # 打到剛卸掉的 LLM → 「LLM not loaded」→ 背景重置載回 4B，接下來兩場外語會議 Whisper 都開不了)
            return (self._cancellation_token.is_set() or not live_translate_allowed(alt, alt_llm_resident)
                    or (alt and self.npu_for_whisper()))

        tr = make_live_translator(mode, language=getattr(self, "_asr_lang", "auto"), on_update=on_update,
                                  should_stop=should_stop, npu_busy=npu_busy, npu_shared=npu_shared)
        self.status.metrics["live_tr_engine"] = "whisper" if isinstance(tr, WhisperLiveTranslator) else "llm"
        self._live_tr = tr
        self._live_tr_task = asyncio.create_task(tr.run())
        print(f"[MeetingMinutes] 即時翻譯：{mode}（{self.status.metrics['live_tr_engine']}）")

    @staticmethod
    def _prep_for_translate(segment: str) -> str:
        """送即時翻譯前先修同音錯字：術語修正 (fix_meeting_terms) 與使用者填的會議詞彙，同紀要的做法。
        11-21 抽查：「任體更新」譯成 clamp body／replacement、「黃專元」譯成 Yellow Yuan、「工業鍘到期」譯錯產品名。
        修不了就照原文送 (翻譯照常)。"""
        try:
            text = fix_meeting_terms(segment)
            text, _n = apply_meeting_glossary(text)
            return text
        except (OSError, ValueError, re.error) as e:
            print(f"[MeetingMinutes] 即時翻譯前修正失敗，照原文翻：{e}")
            return segment

    def _stop_live_translate(self, keep_tail: bool = False) -> None:
        """keep_tail=True (下一場錄音開始)：上一場已錄完、只剩紀要後補翻的尾端段落時，讓它在背景翻完並存檔，
        但新會議有段落等著翻時不送新請求 (11-27 .228：法文剩 27 段接著開馬來文，尾端占著 Hailo 180 s，
        新會議第 2 段起延遲約 190–210 s)，
        最多 LIVE_TR_TAIL_MAX_S 秒 (11-21 W14：60 分紀要出來 24 s 後就開下一場，最後 4 段沒翻到)；
        其他情況 (取消錄音) 照舊停掉。"""
        task = getattr(self, "_live_tr_task", None)
        tr = getattr(self, "_live_tr", None)
        if task is not None and not task.done():
            if keep_tail and tr is not None and tr.closed:
                tr.yield_to(lambda: self._newer_live_tr_pending(tr))
                tr.resume()
                tails = self.__dict__.setdefault("_live_tr_tails", set())
                tails.add(task)
                task.add_done_callback(tails.discard)
                asyncio.get_running_loop().call_later(LIVE_TR_TAIL_MAX_S, task.cancel)
            else:
                task.cancel()
        self._live_tr_task = None
        self._live_tr = None

    def npu_for_whisper(self) -> bool:
        """現在 (最近) 這場錄音已為 Whisper 卸掉 LLM：輪流模式下 NPU 是 Whisper 的，別再送 LLM 請求。共用模式這個值沒有意義。"""
        released = getattr(self, "_npu_llm_released", None)
        return bool(released and released[0])

    def _newer_live_tr_pending(self, tail: "LiveTranslator") -> bool:
        cur = getattr(self, "_live_tr", None)
        return cur is not None and cur is not tail and cur.pending()

    async def _translate_foreign_minutes_lines(self, raw_markdown: str, minutes_lang: str) -> str:
        """英文紀要裡夾著的外語條目 (法文會議常見) 翻成英文 (transcript_translate.english_minutes_lines，只用 Hailo)；
        沒有這種條目時不叫模型；翻譯失敗保留原紀要。"""
        if minutes_lang != "en":
            return raw_markdown
        try:
            fixed, n = await english_minutes_lines(raw_markdown, should_stop=self._cancellation_token.is_set, use_cpu=False)
        except LLMError as e:
            print(f"[MeetingMinutes] 紀要外語條目翻英失敗，保留原文：{e}")
            return raw_markdown
        if n:
            print(f"[MeetingMinutes] 英文紀要裡 {n} 條外語條目翻成英文")
            self.status.metrics["minutes_foreign_lines"] = n
        return fixed

    async def transcribe_region(self, job_id: Optional[str], start_sec: float, end_sec: float) -> Dict[str, Any]:
        """
        Transcribe a specific time window from cached meeting audio.
        Task 12: 互動式音訊波形視覺化與剪輯 (Waveform Visualizer & Trimming - Wavesurfer.js)
        """
        target_ogg = None
        if job_id:
            cand = os.path.join(AUDIO_CACHE_DIR, f"{job_id}.ogg")
            if os.path.exists(cand):
                target_ogg = cand

        if not target_ogg and self.result and self.result.job:
            cand = os.path.join(AUDIO_CACHE_DIR, f"{self.result.job}.ogg")
            if os.path.exists(cand):
                target_ogg = cand

        if not target_ogg:
            # Find most recently modified .ogg file in audio cache
            try:
                ogg_files = [
                    os.path.join(AUDIO_CACHE_DIR, f) for f in os.listdir(AUDIO_CACHE_DIR)
                    if f.endswith(".ogg") and not f.startswith("tts_") and not f.endswith(".smooth.ogg")   # 剪輯轉錄用原始錄音
                ]
                if ogg_files:
                    ogg_files.sort(key=lambda x: os.path.getmtime(x), reverse=True)
                    target_ogg = ogg_files[0]
            except Exception as _exc:
                _log.debug("meeting_minutes.py:2103 略過：%s", _exc)

        if not target_ogg or not os.path.exists(target_ogg):
            raise ValueError("找不到可供剪輯轉錄的音訊母帶，請先進行錄音。")

        if self._thread_cancellation_token.is_set():      # 之前取消過：沒換新的話會直接回「未檢測到清晰人聲」
            self._thread_cancellation_token = threading.Event()
        print(f"[MeetingMinutes] Transcribing audio region {start_sec:.2f}s - {end_sec:.2f}s from {target_ogg}")
        transcript = await asyncio.to_thread(
            speech_to_text,
            target_ogg,
            self._thread_cancellation_token,
            start_sec,
            end_sec
        )

        clean_text = transcript.strip() if transcript else "（所選範圍內未檢測到清晰人聲語音）"
        return {
            "status": "success",
            "job_id": job_id or (self.result.job if self.result else "latest"),
            "start_sec": start_sec,
            "end_sec": end_sec,
            "transcript": clean_text
        }


# Global singleton instance
minutes_manager = MeetingJobManager()
