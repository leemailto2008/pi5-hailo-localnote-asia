# -*- coding: utf-8 -*-
"""
refine_transcript.py — 錄音結束後的高精度逐字稿：SenseVoice 重新辨識＋CAM++ 分說話人（大改第 2、3 項，2026-11-10）。

為什麼（tools/e2e 合成會議，量測記錄見 claude_context/BIG_CHANGE_STATUS.md）：
  - 同一份 10 分鐘音檔：Hailo Whisper（錄音中串流）CER 0.3135、不計數字格式 0.234；
    SenseVoiceSmall int8 CER 0.177、不計數字格式 0.047。
  - Pi 5 CPU 4 執行緒：SenseVoice RTF 0.048（10 分鐘 30 s）；CAM++ 分說話人 RTF 0.235（147 s）。
  - 分說話人逐句歸屬正確率：5／10／15／30 分鐘合成會議 89–98%。
做法（全部用 sherpa-onnx 現成元件）：
  ffmpeg 解成 16 kHz 單聲道 → Silero VAD 切句 → SenseVoice 逐句辨識（ITN 開，數字為阿拉伯數字）
  → pyannote-3.0 分段＋CAM++ 嵌入＋FastClustering 分說話人
  → 每句取重疊最長的說話人 → 依第一次出現的順序編成「說話人1、2…」，同一人連續的句子併成一段。
限制：CPU 推論，只能在錄音結束後跑；錄音一開始就停（CLAUDE.md 重點一）。
執行方式：服務用 run_in_subprocess() 在子行程（nice 10）跑。sherpa-onnx 的分說話人整段持有 GIL，
  11-10 實測放在服務行程的執行緒裡跑時 /api/status 逾時（整個 API 卡住約 2 分鐘）；子行程也能在錄音開始時直接終止。
模型：PI5_SHERPA_MODEL_DIR（預設 /home/pi/models/sherpa），安裝見 tools/ci/setup_sherpa_models.sh。
"""

import asyncio
import bisect
import collections
import difflib
import json
import logging
import os
import re
import subprocess
import sys
import threading
import time
import types
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from summary_utils import is_japanese_sentence, to_taiwan_traditional
from yue_colloquial import fix_for_language
_log = logging.getLogger(__name__)

logger = logging.getLogger(__name__)

SAMPLE_RATE = 16000
MODEL_DIR = os.environ.get("PI5_SHERPA_MODEL_DIR", "/home/pi/models/sherpa")
NUM_THREADS = int(os.environ.get("PI5_SHERPA_THREADS", "4"))
# SenseVoice 語言：auto 每句自動判斷。2026-11-11 實測：中文合成會議 CER 與 zh 相當（5／10／15 分：auto 0.166／0.179／0.1858，zh 0.166／0.177／0.1875）；
# 英文新聞夾中文廣告，zh 把英文段辨成亂碼中文，auto 英文段正常、中文廣告也正確。見 claude_context/BIG_CHANGE_STATUS.md。
ASR_LANGUAGE = os.environ.get("PI5_SENSEVOICE_LANGUAGE", "auto")
# VAD 切句的最短靜音（秒）。2026-11-11 GS3 實錄 5／10 分：0.25 → CER 0.181／0.1915，0.4 → 0.170／0.184，0.6 → 0.169／0.1815；
# 乾淨音檔 0.163／0.164／0.162（不變）。調大會讓停頓短於它的換人併成同一句，逐句分說話人就分不開；
# 合成資料換人停頓都 ≥ 0.8 s，量不到這個風險，真人會議驗證前維持 0.25。
VAD_MIN_SILENCE_S = float(os.environ.get("PI5_VAD_MIN_SILENCE", "0.25"))
# 辨識怎麼切段（2026-11-13）：pause = 跟即時逐字稿一樣在停頓處切 4–9.5 秒（audio_splice.pause_cut_index）整段辨識，
# 再依 token 時間把字分回 VAD 句子（分說話人仍用 VAD 句子，與之前相同）；vad = 舊法，每個 VAD 句子各自辨識。
# 量測（同一份 OGG 母帶、只比辨識，.cc_scratch/pe/exp_refine_seg.py，cer_num）：調參 實錄 5 分 0.0572 → 0.0337、
# 第二次錄 0.048 → 0.0388、10 分 0.0463 → 0.0337；驗證 新錄 10 分 0.0519 → 0.0342、30 分 0.0504 → 0.0326。VAD 句子平均才 3 秒，上下文太短。
# 整條流程（.cc_scratch/pe/exp_refine_full.py，含分說話人）：同上 3 份 cer_num 0.0572／0.048／0.0463 → 0.0337／0.0388／0.0342，
# 逐句歸屬正確率都 100%、4 人、句數相同；逐段 token 接起來都等於文字（0 段例外）。代價：辨識變慢約 50%（5 分 18 → 27 s、10 分 35 → 53 s）。
# 驗證 新錄 5／10 分、即時 SenseVoice 那兩場 5／10 分：cer_num 0.0541／0.0519／0.0501／0.0524 → 0.0439／0.0347／0.0409／0.0302，逐句正確率都 100%；
# 唯一差異：即時 SenseVoice 那場 10 分多分出 1 人（只有一句 1.31 s 的「主要是外殼刮傷，」，剛好超過 CLUSTER_MIN_LONGEST_S；已由 CLUSTER_MIN_UNITS 解決）。
ASR_SEGMENTATION = os.environ.get("PI5_REFINE_ASR_SEGMENT", "pause")
ASR_SLICE_MIN_S, ASR_SLICE_MAX_S = 4.0, 9.5
# VAD 漏掉的句子（2026-11-14）：pause 模式的字要分回 VAD 句子，VAD 一句都沒抓到時整份高精度稿是空的。
# GS3 小聲實錄（測資 -25 dB、錄到平均 -62 dB）：Silero VAD 0 句（音量拉高 30 dB 也只抓到 14 句／27 s，正常約 188 句／403 s），
# SenseVoice 卻辨識出七成事實。→ 某一片辨識出字、而且那片字的時間範圍跟任何 VAD 句子都不重疊，就用那片字的範圍補一句。
# 範圍取第一個字前 MISSED_HEAD_S 到最後一個字後 MISSED_TAIL_S（字的時間是起點），不超出該片。底噪輸出（sv_is_noise）不補。
MISSED_HEAD_S, MISSED_TAIL_S = 0.1, 0.4

# SenseVoice 對底噪的輸出 (11-13 實測)：藍牙耳麥收 2 分鐘房間底噪 (CVSD 嘶聲過了能量快篩) 吐出「.」「哈。」「The.」，
# 全靜音吐「그.」；這些切片的情緒標記都是 <|EMO_UNKNOWN|> (部分語言 <|nospeech|>)。真人語音切片 (GS3 2 份＋藍牙 2 份，約 300 段)
# 全部是 NEUTRAL／HAPPY、語言 zh／yue，沒有一段 EMO_UNKNOWN。保守起見只丟「標記為底噪且只剩 ≤ 3 個字」的輸出。
# 即時逐字稿 (voice_pipeline) 與高精度稿共用這條規則。
SV_NOISE_MAX_CHARS = 3


def sv_is_noise(text: str, lang: str = "", emotion: str = "") -> bool:
    core = re.sub(r"[\W_]+", "", text or "")
    return (emotion == "<|EMO_UNKNOWN|>" or lang == "<|nospeech|>") and len(core) <= SV_NOISE_MAX_CHARS


# 單片語言判錯（2026-11-14）：藍牙 30 分實錄 254 片裡有 1 片（響度正常的人聲）被 SenseVoice 判成韓文，
# 輸出「연봉 증시에서責치소요시용증.」，原句是「楊工程師負責通知所有使用者。」；同一片指定中文重解得到「陽工程師負責通知所有使用者。」。
# 前後兩片都是主要語言、只有夾在中間的一片判成日／韓文 → 多半是語言辨識判錯，用主要語言重解；
# 連續兩片以上才是真的換語言，照原樣保留。中／粵／英是本產品會議的語言與中英夾雜，不重解。
# sherpa-onnx 2.0.1 的 stream.set_option("language") 對 SenseVoice 無效（輸出不變），ys_log_probs 是空的（沒有信心分數可比），
# 所以要另建一個指定語言的辨識器（只在真的有這種片時才建）。
LID_KEEP_LANGS = ("<|zh|>", "<|yue|>", "<|en|>")
SV_LANG_CODES = {"<|zh|>": "zh", "<|en|>": "en", "<|yue|>": "yue", "<|ja|>": "ja", "<|ko|>": "ko"}


def isolated_lang_flips(langs: Sequence[str]) -> Tuple[str, List[int]]:
    """langs：依時間排序、每個有字的片的 SenseVoice 語言標記。
    回傳 (主要語言, 要用主要語言重解的片索引)；主要語言 = 出現最多的語言。"""
    counts = collections.Counter(lg for lg in langs if lg in SV_LANG_CODES)
    if not counts:
        return "", []
    major = counts.most_common(1)[0][0]
    flips = [i for i in range(1, len(langs) - 1)
             if langs[i] in SV_LANG_CODES and langs[i] not in LID_KEEP_LANGS and langs[i] != major
             and langs[i - 1] == major and langs[i + 1] == major]
    return major, flips


# SenseVoice 不支援的語言（德／西／法／印尼／越／泰…，2026-11-18）：即時稿用 Hailo Whisper 比對過的片帶著 Whisper 文字（wtext），
# 用整場（前後各幾片）的判斷決定哪些片改用 Whisper 的文字；規則與量測見 sv_lang_guard。
WHISPER_LANG_TAG = "<|whisper|>"


def apply_whisper_choices(decoded: List[Tuple[int, int, str, str, List[str], List[float]]],
                          slices: Sequence[Tuple[int, int]],
                          live_slices: Sequence[Dict[str, Any]]) -> List[Tuple[int, int, str, str, List[str], List[float]]]:
    """decoded：(i0, i1, text, lang, tokens, timestamps)，timestamps 相對切片開頭；slices 與 live_slices 一一對應。
    要改用 Whisper 的片換成 Whisper 文字（底噪過濾掉的片也補回），字的時間平均分在 SenseVoice 字的範圍（沒有就整片）。"""
    from sv_lang_guard import pseudo_tokens, refine_whisper_choices
    choices = refine_whisper_choices([
        {"sv_lang": s.get("lang", ""), "sv_text": s.get("text", ""), "wtext": s.get("wtext")} if s.get("src") == "sv" else {}
        for s in live_slices])
    if not choices:
        return decoded
    by_start = {d[0]: d for d in decoded}
    for n in choices:
        i0, i1 = slices[n]
        live = live_slices[n]
        text = (live.get("wtext") or "").strip()
        if not text:
            continue
        dur = (i1 - i0) / SAMPLE_RATE
        ts = live.get("ts") or []
        start, end = (ts[0], min(dur, ts[-1] + MISSED_TAIL_S)) if ts else (0.0, dur)
        tokens, times = pseudo_tokens(text, start, max(end, start))
        old = by_start.get(i0)
        logger.info("[refine] %.1f-%.1fs SenseVoice unsupported language, using Whisper: %r -> %r",
                    i0 / SAMPLE_RATE, i1 / SAMPLE_RATE, old[2] if old else "", text)
        by_start[i0] = (i0, i1, text, WHISPER_LANG_TAG, tokens, times)
    return [by_start[k] for k in sorted(by_start)]


def apply_whisper_live(decoded: List[Tuple[int, int, str, str, List[str], List[float]]],
                       whisper_live: Sequence[Dict[str, Any]],
                       force: bool = False) -> List[Tuple[int, int, str, str, List[str], List[float]]]:
    """即時稿選 Whisper 的場次（2026-11-18）：decoded 是 SenseVoice 從母帶整段重新辨識的結果（切片 pause_slices，跟即時切片位置不同），
    whisper_live 是即時切片（s、n 樣本，wtext＝那片 Whisper 即時稿文字）。
    每片即時切片對到同時段的 SenseVoice 輸出（語言標記取重疊最長的片、文字取時間落在範圍內的字），照即時稿 ForeignLangGuard 的
    比對時機（SenseVoice 標 en／yue，或已判定外語）留下 Whisper 文字，再用 refine_whisper_choices 決定哪些片改用 Whisper；
    要換的片把時間落在範圍內的 SenseVoice 字換成 Whisper 文字（字的時間平均分在被換掉的字的範圍，沒有就整片）。
    沒有要換的片時原樣回傳（中文／英文等支援的語言輸出不變）。"""
    from sv_lang_guard import ForeignLangGuard, pseudo_tokens, refine_whisper_choices
    now = [0.0]
    guard = ForeignLangGuard(clock=lambda: now[0])   # 即時稿的 5 分鐘遺忘用錄音時間
    entries: List[Dict[str, Any]] = []
    j = 0
    for w in whisper_live:
        a, b = int(w["s"]), int(w["s"]) + int(w["n"])
        now[0] = b / SAMPLE_RATE
        while j < len(decoded) and decoded[j][1] <= a:
            j += 1
        best_lang, best_ov, toks = "", 0, []
        k = j
        while k < len(decoded) and decoded[k][0] < b:
            d = decoded[k]
            ov = min(b, d[1]) - max(a, d[0])
            if ov > best_ov:
                best_lang, best_ov = d[3], ov
            toks.extend(tok for tok, t in zip(d[4], d[5]) if a <= d[0] + t * SAMPLE_RATE < b)
            k += 1
        sv_text = "".join(toks).strip()
        rec: Dict[str, Any] = {}
        wtext = (w.get("wtext") or "").strip()
        if wtext and guard.should_probe(best_lang):
            rec = {"sv_lang": best_lang, "sv_text": sv_text, "wtext": wtext}
            guard.decide(best_lang, sv_text, wtext)
        entries.append(rec)
    # force：語音語系選了 SenseVoice 不支援的語言 (法／西，asr_language)，每片都用 Whisper 即時稿的文字
    choices = ([n for n, w in enumerate(whisper_live) if (w.get("wtext") or "").strip()] if force
               else refine_whisper_choices(entries))
    if not choices:
        return decoded
    ranges = [(int(whisper_live[n]["s"]), int(whisper_live[n]["s"]) + int(whisper_live[n]["n"]),
               (whisper_live[n].get("wtext") or "").strip()) for n in choices]

    def chosen(pos: float) -> Optional[int]:
        for r, (a, b, _t) in enumerate(ranges):
            if a <= pos < b:
                return r
        return None

    removed: Dict[int, List[float]] = {}
    removed_text: Dict[int, List[str]] = {}
    out: List[Tuple[int, int, str, str, List[str], List[float]]] = []
    for d in decoded:
        i0, i1, text, lang, tokens, times = d
        if len(tokens) != len(times):
            out.append(d)
            continue
        runs: List[Tuple[List[str], List[float]]] = []
        cur: Optional[Tuple[List[str], List[float]]] = None
        for tok, t in zip(tokens, times):
            r = chosen(i0 + t * SAMPLE_RATE)
            if r is None:
                if cur is None:
                    cur = ([], [])
                    runs.append(cur)
                cur[0].append(tok)
                cur[1].append(t)
            else:
                removed.setdefault(r, []).append(i0 / SAMPLE_RATE + t)
                removed_text.setdefault(r, []).append(tok)
                cur = None
        if len(runs) == 1 and len(runs[0][0]) == len(tokens):
            out.append(d)
            continue
        for toks, tms in runs:   # 被換掉的字前後各一段，時間仍相對 i0
            out.append((i0, i1, "".join(toks), lang, toks, tms))
    for r, (a, b, text) in enumerate(ranges):
        if not text:
            continue
        rem = removed.get(r)
        start, end = (min(rem), min(b / SAMPLE_RATE, max(rem) + MISSED_TAIL_S)) if rem else (a / SAMPLE_RATE, b / SAMPLE_RATE)
        tokens, times = pseudo_tokens(text, start - a / SAMPLE_RATE, max(end, start) - a / SAMPLE_RATE)
        logger.info("[refine] %.1f-%.1fs SenseVoice unsupported language (live Whisper), using Whisper: %r -> %r",
                    a / SAMPLE_RATE, b / SAMPLE_RATE, "".join(removed_text.get(r, [])), text)
        out.append((a, b, text, WHISPER_LANG_TAG, tokens, times))

    def first_time(d) -> float:
        return d[0] / SAMPLE_RATE + (d[5][0] if d[5] else 0.0)
    return sorted(out, key=first_time)


# 沿用即時逐字稿的 SenseVoice 結果 (2026-11-15)：即時稿 11-13 起也是 SenseVoice（同模型、同語言設定、同 ITN），
# 切片也是停頓處切 4–9.5 秒，錄音後再整段重新辨識是重做一次（30 分 154 s、4 小時 1,242 s，見 BIG_CHANGE_STATUS #37）。
# 錄音時每個切片的起點（樣本）、長度、tokens／timestamps 存成 <錄音>.live_asr.json；切片跟母帶 OGG 吃的是同一串 PCM
# （voice_pipeline._deliver：同一份 clean 先寫編碼器再進切片），所以起點就是母帶裡的位置。
# 能量快篩略過的靜音片、太短的尾巴、SenseVoice 失敗改走 Whisper 的片，照舊從母帶辨識；底噪、單片語言判錯的規則不變。
# 樣本總數跟母帶差超過 LIVE_ASR_MAX_DRIFT_S 就不沿用（整段重新辨識）。PI5_REFINE_REUSE_LIVE=0 關閉。
LIVE_ASR_REUSE = os.environ.get("PI5_REFINE_REUSE_LIVE", "1").strip() != "0"
LIVE_ASR_MAX_DRIFT_S = 1.0
LIVE_ASR_KEEP = 3          # localnote_state 裡只留最近幾場的 .live_asr.json
LIVE_ASR_SUFFIX = ".live_asr.json"


# 即時稿選 Whisper 的場次 (2026-11-18)：沒有 SenseVoice 結果可沿用（高精度稿照舊整段重新辨識），
# 改存每片的位置與 Whisper 文字（wtext），給 apply_whisper_live 判斷 SenseVoice 不支援的語言。
LIVE_WHISPER_SUFFIX = ".live_whisper.json"

# 高精度稿的辨識引擎 (2026-12-07 Andrew：即時稿、高精度稿都要四種可選)。存在 DATA_DIR/refine_asr.json，下一次做高精度稿生效。
#   sensevoice：SenseVoice 從母帶重新辨識 (預設；即時稿也是 SenseVoice 時沿用即時稿結果)。
#   qwen06／qwen17：Qwen3-ASR-0.6B／1.7B (CPU，qwen_worker)；即時稿是同一個模型時整份沿用即時稿文字，否則一片一片重新辨識
#     (12-07 .229：0.6B 耗時約音檔長 0.9 倍、1.7B 約 1.9–2.1 倍)。
#   whisper：Hailo Whisper 即時稿的文字 (NPU 錄完要讓給 LLM，不重跑)；這場即時稿不是 Whisper 時改用 SenseVoice。
# 選的引擎不支援這場的語系 (SenseVoice＋法／西／馬來／阿拉伯文)、或這台不能用時改用即時稿文字或 SenseVoice，結果的 asr 欄位會寫實際用的。
# 分句、分說話人一律照舊 (VAD＋CAM++)。Qwen3-ASR、Whisper 沒有逐字時間：SenseVoice 認得的語系 (自動／中／粵／英／日／韓) 照常用
# SenseVoice 辨識一次 (即時稿是 SenseVoice 就沿用，不必重跑)，只借它的逐字時間 (retime_tokens：兩份文字逐字比對後把時間轉過去)；
# 其他語系字平均分在切片裡 (spread_tokens)。12-07 .228 中文 3 分：平均分時「第一個｜議題是供應商」「請理｜協理」被切到不同說話人、
# 「十｜二月三日」拆成 102 月 3 日。
REFINE_ASR_CHOICES = ("sensevoice", "qwen06", "qwen17", "whisper")
REFINE_ASR_DEFAULT = "sensevoice"
REFINE_ASR_ENV = "PI5_REFINE_ASR_ENGINE"     # run_in_subprocess 用它把設定帶進子行程
# 高精度逐字稿可以關閉 (2026-12-08 Andrew：「選項多一個關閉，不使用高精度逐字稿，只用即時逐字稿」)。"off" 是網頁選單／API 的值，
# 不是引擎：設定檔另存 enabled (引擎欄位留著上次選的)，load_refine_asr_preference 照舊只回引擎，子行程與 resolve_refine_engine 看不到 "off"。
# 關閉時 main 不自動啟動高精度稿、POST /api/refine 回 409；少掉的是分說話人與會後自動修同音字 (會議詞彙＋MacBERT)。
REFINE_ASR_OFF = "off"
# 高精度稿的語系 (12-07 Andrew：即時稿、高精度稿的語系要能分別指定)：follow＝照這場錄音時的語音語系 (預設，原本的行為)；
# 也可以另外指定 auto／zh／yue／en／ja／ko／fr／es／pt／it／de／ms／ar。跟錄音時不同時，即時稿的辨識結果是照錄音時的語系出的，不沿用，從母帶重新辨識
# (Hailo Whisper 錄完不重跑 → 改用 SenseVoice)。同一個設定檔 refine_asr.json 的 language 欄位。
REFINE_LANG_FOLLOW = "follow"
REFINE_LANG_CHOICES = (REFINE_LANG_FOLLOW, "auto", "zh", "yue", "en", "ja", "ko", "fr", "es", "pt", "it", "de", "ms", "ar")
REFINE_LANG_ENV = "PI5_REFINE_ASR_LANGUAGE"   # 同 REFINE_ASR_ENV：主行程讀好帶進子行程
ALT_LANG_TAG = "<|alt|>"                      # 不是 SenseVoice 辨識的片 (沒有語言標記)
ALT_SLICE_SPLIT_S = 12.0                      # 比這長的片先照停頓切開再送 Qwen3-ASR (即時切片最長 9.5 s)
# 高精度稿用 Qwen3-ASR 重新辨識 (即時稿不是同一個模型) 時，相鄰的即時切片合併成最長這麼多秒一起送；0＝照即時切片一片一片送 (預設)。
# 12-11／12 離線重放：片越長 Qwen3-ASR 越準 (1.7B 中文 10 分 4–9.5／8–15／15–25 s 2.06／1.96／1.81%、en_long 1.73／1.57／0.29%)，
# 實錄 A/B (CER＋分說話人) 前先不開。
def parse_group_seconds(value: str) -> Dict[str, float]:
    """PI5_REFINE_QWEN_GROUP_S：「15」(所有語系) 或「zh=15,yue=15,en=0」(依語系；沒列的語系用 * 的值，沒有 * 就是 0)。
    格式不對的項目略過並記 log (不讓高精度稿因設定打錯而失敗)。"""
    out: Dict[str, float] = {}
    for item in (value or "").replace(" ", "").split(","):
        if not item:
            continue
        lang, _, sec = item.rpartition("=")
        try:
            out[lang or "*"] = max(0.0, float(sec))
        except ValueError:
            logger.warning("[refine] PI5_REFINE_QWEN_GROUP_S 項目看不懂，略過：%r", item)
    return out


# 12-12 .228 qgab (高精度稿 Qwen3-ASR-1.7B 從母帶重新辨識，同一份 wav，不合併／15／25 s；cer_num／cpCER／辨識秒數)：
#   中文 10 分 2.01／1.76／1.81%，cpCER 49.45／49.35／49.40，1543／1375／1273 s → 15 s (同音字靠上下文改對)
#   英文 en_long 0.07／0.07／0.07%，cpCER 30.40 都一樣，817／741／715 s；數字寫成字 85／42／36 處 → 25 s (辨識一樣、較快、較常寫阿拉伯數字)
#   西文 es_short 7.04／6.45／4.55%、法文 fr_short 6.54／3.63／2.61%：差別幾乎都是數字寫成字 (quince／trente)，真錯持平 → 25 s
#   日文 ja_short 1.23／1.85／2.92% (長片多錯「3階→産業」等) → 不合併；韓文、粵語、其他語系沒量過 → 不合併
REFINE_QWEN_GROUP_DEFAULT = "zh=15,en=25,es=25,fr=25"
REFINE_QWEN_GROUP_S = parse_group_seconds(os.environ.get("PI5_REFINE_QWEN_GROUP_S", REFINE_QWEN_GROUP_DEFAULT))


def group_seconds_for(language: str) -> float:
    """這個語系的高精度稿 Qwen3-ASR 合併切片秒數 (0＝不合併)。"""
    return REFINE_QWEN_GROUP_S.get(language or "auto", REFINE_QWEN_GROUP_S.get("*", 0.0))


def refine_asr_path() -> str:
    from config import DATA_DIR
    return os.path.join(DATA_DIR, "refine_asr.json")


def load_refine_asr_preference() -> str:
    """高精度稿引擎：環境變數 PI5_REFINE_ASR_ENGINE (子行程、測試) 優先，其次設定檔，預設 sensevoice。
    高精度稿的子行程 (python -m refine_transcript) import 不到 config，讀不到設定檔 → 主行程讀好用環境變數帶進去 (main._start_refine)；
    12-07 .228 第一場 e2e 就是少了這步，設定 qwen06 卻照舊跑 SenseVoice。"""
    env = os.environ.get(REFINE_ASR_ENV, "").strip()
    if env in REFINE_ASR_CHOICES:
        return env
    try:
        with open(refine_asr_path(), encoding="utf-8") as f:
            pref = json.load(f).get("engine", REFINE_ASR_DEFAULT)
    except FileNotFoundError:
        return REFINE_ASR_DEFAULT
    except (OSError, ValueError, AttributeError, ImportError) as e:
        logger.warning("[refine] ASR engine preference unreadable (%s); using %s", e, REFINE_ASR_DEFAULT)
        return REFINE_ASR_DEFAULT
    return pref if pref in REFINE_ASR_CHOICES else REFINE_ASR_DEFAULT


def load_refine_enabled() -> bool:
    """高精度逐字稿開不開 (REFINE_ASR_OFF)。沒存過、舊設定檔沒有這一欄、讀不到＝開 (原本的行為)。"""
    try:
        with open(refine_asr_path(), encoding="utf-8") as f:
            return json.load(f).get("enabled", True) is not False
    except FileNotFoundError:
        return True
    except (OSError, ValueError, AttributeError, ImportError) as e:
        logger.warning("[refine] enabled flag unreadable (%s); treating as enabled", e)
        return True


def load_refine_asr_setting() -> str:
    """網頁選單／API 的值：關閉時 "off"，否則是引擎 (load_refine_asr_preference)。"""
    return load_refine_asr_preference() if load_refine_enabled() else REFINE_ASR_OFF


def refine_combo_problem(engine: str, language: str) -> Optional[str]:
    """P145 方案 b (原型，等 Andrew 選)：高精度稿「另外指定」SenseVoice 不支援的語系 (fr／es／ms／ar)，而引擎會落到 SenseVoice 時，
    設定直接擋下 (POST /api/config/refine_asr 回 400)。不擋的話 SenseVoice 用 auto 辨識法西文 → 亂碼 (FLEURS 法文 WER 99%)。
    engine＝sensevoice 一定落到 SenseVoice；whisper 只沿用 Whisper 即時稿，另外指定語系時從母帶重新辨識＝也是 SenseVoice。
    Qwen3-ASR 支援這些語系 (這台不能用的已在選引擎時擋掉)。回 None＝可以。"""
    from asr_language import LABELS, sv_supported
    if language == REFINE_LANG_FOLLOW or sv_supported(language) or engine not in ("sensevoice", "whisper"):
        return None
    # 12-22 Mac P235 R8：只看引擎＋語系、不知道錄音語系；常錄這個語系的人明寫成它 (＝同錄音時的結果) 也會擋，訊息寫怎麼選
    name = LABELS.get(language, language)
    return (f"SenseVoice 不支援{name}，高精度逐字稿另外指定這個語系時會辨識成亂碼："
            f"請把引擎改成 Qwen3-ASR，或語系改回「同錄音時」(錄音本來就是{name}時選「同錄音時」即可)")


def load_refine_asr_language() -> str:
    """高精度稿的語系設定：follow (照錄音時的語系) 或指定的語系。環境變數 PI5_REFINE_ASR_LANGUAGE 優先 (子行程、測試)，其次設定檔。"""
    env = os.environ.get(REFINE_LANG_ENV, "").strip()
    if env in REFINE_LANG_CHOICES:
        return env
    try:
        with open(refine_asr_path(), encoding="utf-8") as f:
            lang = json.load(f).get("language", REFINE_LANG_FOLLOW)
    except FileNotFoundError:
        return REFINE_LANG_FOLLOW
    except (OSError, ValueError, AttributeError, ImportError) as e:
        logger.warning("[refine] ASR language preference unreadable (%s); using %s", e, REFINE_LANG_FOLLOW)
        return REFINE_LANG_FOLLOW
    return lang if lang in REFINE_LANG_CHOICES else REFINE_LANG_FOLLOW


# 存檔是「讀 → 改 → 寫」：POST /api/config/refine_asr 用 asyncio.to_thread 跑，兩個請求交錯時後寫的會把前一個改的欄位蓋回去
# (P127 審查：只改語系的請求夾到「關閉」，關閉被蓋回開)
_REFINE_PREF_LOCK = threading.Lock()


def save_refine_asr_preference(engine: Optional[str] = None, language: Optional[str] = None, check: bool = False) -> str:
    """存高精度稿的引擎／語系 (給哪個改哪個，另一個照舊)。engine 給 "off"＝關閉高精度逐字稿 (引擎留著上次選的)；
    給引擎＝打開並改用它；只改語系時開關照舊。回傳存檔後選單的值 (關閉時 "off"，否則引擎)。
    check=True (API 用)：合併後的組合會辨識成亂碼 (refine_combo_problem) 就 raise ValueError、不存。"""
    if engine is not None and engine != REFINE_ASR_OFF and engine not in REFINE_ASR_CHOICES:
        raise ValueError(f"engine 必須是 {'/'.join(REFINE_ASR_CHOICES + (REFINE_ASR_OFF,))}")
    if language is not None and language not in REFINE_LANG_CHOICES:
        raise ValueError(f"language 必須是 {'/'.join(REFINE_LANG_CHOICES)}")
    path = refine_asr_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    from atomic_file import write_atomic
    with _REFINE_PREF_LOCK:
        cur: Dict[str, Any] = {}
        try:
            with open(path, encoding="utf-8") as f:
                loaded = json.load(f)
            if isinstance(loaded, dict):
                cur = loaded
        except (OSError, ValueError):
            cur = {}   # 沒存過或壞檔：從預設開始
        saved_engine = cur.get("engine") if cur.get("engine") in REFINE_ASR_CHOICES else REFINE_ASR_DEFAULT
        data = {"engine": engine if engine in REFINE_ASR_CHOICES else saved_engine,
                "language": language if language is not None else (cur.get("language") if cur.get("language") in REFINE_LANG_CHOICES
                                                                   else REFINE_LANG_FOLLOW),
                "enabled": (engine != REFINE_ASR_OFF) if engine is not None else cur.get("enabled", True) is not False}
        # P145 b (P222 D-3)：檢查放在同一把鎖裡、對「合併後要存的組合」做 (原本在 API 鎖外檢查，兩個請求交錯會存成要擋的組合)。
        # 關閉時不檢查 (之後要開回來時才檢查)。
        if check and data["enabled"]:
            problem = refine_combo_problem(data["engine"], data["language"])
            if problem:
                raise ValueError(problem)
        write_atomic(path, lambda f: json.dump(data, f))
    return data["engine"] if data["enabled"] else REFINE_ASR_OFF


def refine_language(recorded: str, pref: str) -> str:
    """這一場高精度稿用的語系：設定是 follow (或不認得) 就照錄音時的語系 recorded，否則照設定。"""
    return recorded if pref not in REFINE_LANG_CHOICES or pref == REFINE_LANG_FOLLOW else pref


def live_text_engine(live_text: Optional[Sequence[Dict[str, Any]]]) -> str:
    """即時稿文字檔 (.live_whisper.json) 是哪個引擎出的：片上的 eng (qwen06／qwen17)；沒有 eng 的是 Hailo Whisper。沒有檔回空字串。"""
    if not live_text:
        return ""
    for s in live_text:
        if s.get("eng"):
            return str(s["eng"])
    return "whisper"


def resolve_refine_engine(pref: str, live_text: Optional[Sequence[Dict[str, Any]]],
                          qwen_reason: Optional[str] = None) -> Tuple[str, str]:
    """這一場高精度稿實際用哪個引擎。回 (引擎, 說明)；說明不是空字串＝沒照設定 (寫進結果的 asr 欄位)。
    pref：設定的引擎；live_text：即時稿文字檔的切片；qwen_reason：選的 Qwen3-ASR 這台不能用的原因。
    回傳的引擎：sensevoice (SenseVoice 重新辨識，沿用原本流程)、qwen06／qwen17、whisper (整份用 Whisper 即時稿文字)。"""
    live_eng = live_text_engine(live_text)
    if pref in ("qwen06", "qwen17"):
        if not qwen_reason:
            return pref, ""
        if live_eng == pref:      # 常駐程式現在不能用，但即時稿是同一個模型出的：整份沿用
            return pref, ""
        return "sensevoice", f"這台不能用 {pref}（{qwen_reason}），改用 SenseVoice"
    if pref == "whisper":
        if live_eng == "whisper":
            return "whisper", ""
        return "sensevoice", "這場的即時稿不是 Hailo Whisper（錄完 NPU 要讓給 LLM，不重跑 Whisper），改用 SenseVoice"
    return "sensevoice", ""


_NO_SPACE_SCRIPT_RE = re.compile(r"[\u3040-\u30ff\u3400-\u9fff]")       # 中文、日文 (字之間沒有空白；韓文有空白，照詞分)
_NO_SPACE_TOKEN_RE = re.compile(r"\s*(?:[0-9A-Za-z]+(?:[.,'%\-][0-9A-Za-z]+)*|\S)")


def alt_tokens(text: str) -> List[str]:
    """沒有逐字時間的文字切成 token，接起來 strip() 後等於 text.strip()。
    中文、日文一個字一個 token (夾在裡面的英數整個詞一個)，其他文字照 sv_lang_guard.pseudo_tokens (空白分隔的詞)。
    pseudo_tokens 只要文字裡有空白就照空白分：「好，我們開始 ABC 會議」只有 3 個 token，分句時整段歸到同一句。"""
    from sv_lang_guard import pseudo_tokens
    t = (text or "").strip()
    if not t:
        return []
    if not _NO_SPACE_SCRIPT_RE.search(t):
        return list(pseudo_tokens(t, 0.0, 0.0)[0])
    return _NO_SPACE_TOKEN_RE.findall(t)


def spread_tokens(text: str, start: float, end: float) -> Tuple[List[str], List[float]]:
    """沒有逐字時間的文字 → (tokens, times)，平均分在 [start, end)。沒有參考時間可借時用 (SenseVoice 不支援的語系)。"""
    toks = alt_tokens(text)
    if not toks:
        return [], []
    step = max(0.0, end - start) / len(toks)
    return toks, [start + i * step for i in range(len(toks))]


RETIME_MIN_ANCHOR_RATIO = 0.3    # 對得上參考的 token 不到這個比例 (不同語言、參考是底噪) 就不借時間，照平均分
RETIME_EDGE_STEP_S = 0.2         # 開頭／結尾沒對上的 token 貼著最近對上的字排，每個隔這麼久 (中文一個字約 0.2 s)
RETIME_MARGIN_S = 0.5            # 參考的字取切片前後各這麼久 (兩邊切片位置不同、時間有誤差)
RETIME_PAUSE_S = 0.6             # 前後兩個對上的字隔這麼久以上當作中間有停頓 (VAD 切句的最短靜音 0.25 s＋字本身的長度)
_ALIGN_DROP_RE = re.compile(r"[\W_]+")


_T2S: List[Any] = []   # OpenCC t2s 轉換器 (第一次用到才載入；沒裝 OpenCC 時放 None，不轉)


def _to_simplified(s: str) -> str:
    """繁體 → 簡體 (逐字比對用，不是輸出)：SenseVoice 的原始 token 是簡體，選定引擎的字已轉成台灣繁體。沒有 OpenCC 時原樣回傳。"""
    if not _T2S:
        try:
            import opencc
            _T2S.append(opencc.OpenCC("t2s.json"))
        except Exception as e:   # 沒裝或設定檔不在：不轉 (對得上的字會變少，retime_tokens 可能退回平均分)
            logger.warning("[refine] OpenCC t2s unavailable, aligning without script conversion: %s", e)
            _T2S.append(None)
    return _T2S[0].convert(s) if _T2S[0] is not None else s


def _align_key(s: str) -> str:
    """逐字比對用：去掉標點、空白 (含 SenseVoice 的 ▁)，英文不分大小寫，中文統一成簡體 (協↔协、週↔周)。"""
    key = _ALIGN_DROP_RE.sub("", s).lower()
    return _to_simplified(key) if _NO_SPACE_SCRIPT_RE.search(key) else key


def retime_tokens(text: str, start: float, end: float,
                  ref: Sequence[Tuple[float, str]]) -> Tuple[List[str], List[float]]:
    """沒有逐字時間的文字 (Qwen3-ASR、Whisper 即時稿) 借參考辨識 (SenseVoice) 的逐字時間。
    ref：[(時間, 字)]，時間跟 start／end 同一個基準、已排序。text 的字跟 ref 的字逐字比對 (difflib；去標點空白、不分大小寫)：
    對得上的字拿參考的時間；等長的替換 (同音字：請李↔情禮) 也一對一拿參考的時間；字數不同的替換 (數字寫法不同：二十五↔25)
    照比例拿那段參考字的時間 (12-11 P150 反例 1)；其他對不上的 (參考漏字) 在前後對上的字之間平均分，
    但前後隔著停頓 (≥ RETIME_PAUSE_S) 而且這串裡有標點時，停頓多半就在標點處：最後一個標點 (含) 之前的貼著前一個對上的字、
    之後的貼著下一個對上的字 (「…百分之九十。請理協理…」參考聽成「情禮協力」：平均分時「請理」落在停頓前、分給前一個說話人)；
    開頭／結尾對不上的貼著最近對上的字排 (不往切片邊緣的靜音裡散)。
    完全相同的字涵蓋的 token 不到 RETIME_MIN_ANCHOR_RATIO 就照 spread_tokens 平均分。回 (tokens, times)，times 不遞減、落在 [start, end]。"""
    toks = alt_tokens(text)
    if not toks:
        return [], []
    hyp_chars: List[str] = []
    owner: List[int] = []
    for k, tok in enumerate(toks):
        for ch in _align_key(tok):
            hyp_chars.append(ch)
            owner.append(k)
    ref_chars: List[str] = []
    ref_times: List[float] = []
    for t, piece in ref:
        for ch in _align_key(piece):
            ref_chars.append(ch)
            ref_times.append(float(t))
    anchors: Dict[int, float] = {}
    exact: set = set()               # 有完全相同的字的 token (判斷兩份文字是不是同一段話用)
    if hyp_chars and ref_chars:
        matcher = difflib.SequenceMatcher(None, hyp_chars, ref_chars, autojunk=False)
        for tag, i1, i2, j1, j2 in matcher.get_opcodes():
            if tag == "equal" or (tag == "replace" and i2 - i1 == j2 - j1):
                for d in range(i2 - i1):
                    anchors.setdefault(owner[i1 + d], ref_times[j1 + d])   # token 第一個對上的字的時間
                    if tag == "equal":
                        exact.add(owner[i1 + d])
            elif tag == "replace" and all(ref_times[j + 1] - ref_times[j] < RETIME_PAUSE_S for j in range(j1, j2 - 1)):
                # 字數不同的替換 (P150 反例 1，12-11：數字寫法不同「二十五」↔「25」、「一百五十」↔「150」)：照比例拿那段參考字的時間，
                # 不在前後對上的字之間平均分 (隔著停頓又沒有標點時，平均分會把數字詞拆到停頓兩邊、分給兩句)。
                # 參考那段本身跨過停頓的 (「百分之九十。請理」↔「90 情禮」) 不照比例：照下面「標點＋停頓」的規則分
                for d in range(i2 - i1):
                    anchors.setdefault(owner[i1 + d], ref_times[j1 + d * (j2 - j1) // (i2 - i1)])
    if len(exact) < RETIME_MIN_ANCHOR_RATIO * len(toks):
        return spread_tokens(text, start, end)
    clamp = lambda t: min(max(t, start), end)   # noqa: E731
    known = sorted(anchors)
    times = [0.0] * len(toks)
    first, last = known[0], known[-1]
    for j in range(first):                       # 開頭沒對上的：貼在第一個對上的字前面
        times[j] = clamp(anchors[first] - RETIME_EDGE_STEP_S * (first - j))
    for j in range(last + 1, len(toks)):         # 結尾沒對上的：貼在最後一個對上的字後面
        times[j] = clamp(anchors[last] + RETIME_EDGE_STEP_S * (j - last))
    prev_k, prev_t = first, clamp(anchors[first])
    times[first] = prev_t
    for k in known[1:]:
        t = max(clamp(anchors[k]), prev_t)       # 不遞減
        gap = k - prev_k
        cut = next((j for j in range(k - 1, prev_k, -1) if _is_punct_token(toks[j])), None)
        if cut is not None and t - prev_t >= RETIME_PAUSE_S:
            for j in range(prev_k + 1, cut + 1):         # 標點 (含) 之前：接在前一個對上的字後面
                times[j] = min(prev_t + RETIME_EDGE_STEP_S * (j - prev_k), t)
            for j in range(cut + 1, k):                  # 標點之後：排在下一個對上的字前面
                times[j] = max(t - RETIME_EDGE_STEP_S * (k - j), prev_t)
        else:
            for j in range(prev_k + 1, k):
                times[j] = prev_t + (t - prev_t) * (j - prev_k) / gap
        times[k] = t
        prev_k, prev_t = k, t
    for j in range(1, len(times)):               # 保證不遞減 (貼兩邊排的字多、間隔短時會交錯)
        times[j] = max(times[j], times[j - 1])
    return toks, times


def retime_decoded(alt: Sequence[Tuple[int, int, str, str, List[str], List[float]]],
                   ref_decoded: Sequence[Tuple[int, int, str, str, List[str], List[float]]]
                   ) -> List[Tuple[int, int, str, str, List[str], List[float]]]:
    """alt (decode_alt_engine 的結果，字平均分) 每片換上參考辨識 ref_decoded (SenseVoice，有逐字時間) 的時間。
    兩邊的切片位置可以不同：參考的字照絕對時間排成一條，每片取它前後 RETIME_MARGIN_S 內的字來比對 (retime_tokens)。"""
    timeline = sorted((i0 / SAMPLE_RATE + float(t), tok) for i0, _i1, _text, _lang, toks, tms in ref_decoded
                      if len(toks) == len(tms) for tok, t in zip(toks, tms))
    stamps = [t for t, _tok in timeline]
    out: List[Tuple[int, int, str, str, List[str], List[float]]] = []
    for a, b, text, tag, _toks, _tms in alt:
        s, e = a / SAMPLE_RATE, b / SAMPLE_RATE
        lo = bisect.bisect_left(stamps, s - RETIME_MARGIN_S)
        hi = bisect.bisect_right(stamps, e + RETIME_MARGIN_S)
        toks, tms = retime_tokens(text, s, e, timeline[lo:hi])
        out.append((a, b, text, tag, toks, [t - s for t in tms]))
    return out


def decode_alt_engine(samples, engine: str, live_text: Optional[Sequence[Dict[str, Any]]], language: str,
                      should_stop: "StopFn" = None, on_progress: "ProgressFn" = None,
                      stats: Optional[Dict[str, Any]] = None,
                      transcribe_fn: Optional[Callable[[Any, str, str], str]] = None
                      ) -> Optional[List[Tuple[int, int, str, str, List[str], List[float]]]]:
    """高精度稿不用 SenseVoice 辨識時每片的文字 (回傳格式同 transcribe 的 decoded；被 should_stop 中止回 None)。
    切片：有即時稿文字檔就照錄音時的切片，沒有就 pause_slices。每片的文字：
      - 即時稿是同一個引擎 (片上的 eng；沒有 eng＝whisper) → 沿用即時稿文字；
      - 引擎是 Qwen3-ASR 而這片沒有可沿用的文字 → 重新辨識 (能量快篩判定的靜音片不送，同即時稿)；
        比 ALT_SLICE_SPLIT_S 長的片 (尾端逾時沒轉完、load_live_asr 補的 tail 片可能好幾分鐘) 先照停頓切成 4–9.5 s 一段一段送；
      - 引擎是 whisper 而這片沒有文字 → 留空 (NPU 不重跑)；Qwen3-ASR 這台不能用而沿用同一個模型的即時稿 (resolve_refine_engine) 時也留空。
    transcribe_fn(音訊, 引擎, 語系) → 文字：只給測試替換 Qwen3-ASR 用。"""
    from audio_splice import live_slice_is_quiet
    slices = ([(int(s["s"]), int(s["s"]) + int(s["n"])) for s in live_text] if live_text else pause_slices(samples))
    lives: List[Optional[Dict[str, Any]]] = list(live_text) if live_text else [None] * len(slices)
    same_engine = live_text_engine(live_text) == engine
    is_qwen = engine in ("qwen06", "qwen17")
    n_slices, split_s = len(slices), ALT_SLICE_SPLIT_S
    group_s = group_seconds_for(language) if is_qwen and not same_engine else 0.0
    if group_s > 0:
        # 靜音片照舊不送，也不併進前後的組 (拿掉之後前後就不相鄰，group_slices 不會跨過去)
        slices = group_slices([(a, b) for a, b in slices if not live_slice_is_quiet(samples[a:b])], group_s)
        lives = [None] * len(slices)
        split_s = max(ALT_SLICE_SPLIT_S, group_s)
    worker = None
    if transcribe_fn is None and is_qwen:
        import qwen_worker as _qw
        unavailable = _qw.check_available(engine) if same_engine else None
        if unavailable:
            # P148 (P145 矛盾 2)：resolve_refine_engine 在這台的 Qwen3-ASR 不能用、但即時稿是同一個模型時選「整份沿用」；
            # 即時稿沒有文字的片 (尾端逾時沒轉完等) 留空，同 Whisper 沿用 (原本照樣叫 qwen_worker → RuntimeError，整份高精度稿失敗)
            logger.info("[refine] %s unavailable (%s): reuse live text only, slices without text stay empty", engine, unavailable)
            is_qwen = False
        else:
            worker = _qw.qwen_worker
            transcribe_fn = lambda audio, eng, lang: worker.transcribe(audio, eng, lang).get("text", "")   # noqa: E731
    decoded: List[Tuple[int, int, str, str, List[str], List[float]]] = []
    reused = 0
    try:
        for n, (i0, i1) in enumerate(slices):
            if should_stop is not None and should_stop():
                return None
            live = lives[n]
            pieces: List[Tuple[int, int, str]] = []
            if same_engine and live is not None and live.get("wtext") is not None:
                pieces.append((i0, i1, str(live.get("wtext") or "")))
                reused += 1
            elif is_qwen and i1 > i0:
                parts = ([(i0 + a, i0 + b) for a, b in pause_slices(samples[i0:i1])]
                         if i1 - i0 > split_s * SAMPLE_RATE else [(i0, i1)])
                for a, b in parts:
                    if should_stop is not None and should_stop():
                        return None
                    if not live_slice_is_quiet(samples[a:b]):
                        pieces.append((a, b, transcribe_fn(samples[a:b], engine, language)))
            for a, b, text in pieces:
                text = text.strip()
                if text:
                    tokens, times = spread_tokens(text, 0.0, (b - a) / SAMPLE_RATE)
                    decoded.append((a, b, text, ALT_LANG_TAG, tokens, times))
            if on_progress is not None:
                on_progress(0.1 + 0.9 * (n + 1) / max(1, len(slices)))
    finally:
        if worker is not None:
            worker.shutdown()   # 做完就放掉模型記憶體 (接著分說話人、紀要要用)
    if stats is not None:
        stats.update(reused_slices=reused, decoded_slices=n_slices - reused)
        if len(slices) != n_slices:
            stats.update(groups=len(slices))
    logger.info("[refine] %s: %d slices (%d groups), reused live text for %d", engine, n_slices, len(slices), reused)
    return decoded


def group_slices(slices: Sequence[Tuple[int, int]], max_s: float) -> List[Tuple[int, int]]:
    """相鄰 (前一片的結尾＝下一片的開頭) 的切片合併成不超過 max_s 秒的組；中間有空隙或單片已超過 max_s 的自成一組。"""
    groups: List[Tuple[int, int]] = []
    for i0, i1 in slices:
        if groups and groups[-1][1] == i0 and i1 - groups[-1][0] <= max_s * SAMPLE_RATE:
            groups[-1] = (groups[-1][0], i1)
        else:
            groups.append((i0, i1))
    return groups
_LIVE_FILE_ENV = {LIVE_ASR_SUFFIX: "PI5_REFINE_LIVE_ASR_FILE", LIVE_WHISPER_SUFFIX: "PI5_REFINE_LIVE_WHISPER_FILE"}


def live_asr_path(audio_path: str, suffix: str = LIVE_ASR_SUFFIX) -> str:
    """<錄音快取>/m_x.ogg → <錄音快取的上一層>/localnote_state/m_x.live_asr.json（suffix＝LIVE_WHISPER_SUFFIX 時 .live_whisper.json）
    (不放錄音快取資料夾：那裡的檔案數算進錄音環形緩衝的保留筆數)。PI5_REFINE_LIVE_ASR_FILE／PI5_REFINE_LIVE_WHISPER_FILE 可指定 (離線實驗用)。"""
    override = os.environ.get(_LIVE_FILE_ENV.get(suffix, ""))
    if override:
        return override
    cache_dir = os.path.dirname(os.path.abspath(audio_path))
    stem = os.path.splitext(os.path.basename(audio_path))[0]
    return os.path.join(os.path.dirname(cache_dir), "localnote_state", stem + suffix)


def save_live_asr(audio_path: str, slices: Sequence[Dict[str, Any]], total_samples: int,
                  suffix: str = LIVE_ASR_SUFFIX, language: str = "auto") -> Optional[str]:
    """錄音結束時存即時切片的辨識結果；同資料夾舊的只留最近 LIVE_ASR_KEEP 場。存不了回 None（高精度稿就整段重新辨識）。
    language：這場的語音語系設定 (asr_language)，高精度稿照用 (live_asr_language)。"""
    path = live_asr_path(audio_path, suffix)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        from atomic_file import write_atomic   # 寫到一半失敗不留 .part (2026-11-23；一場 4 小時會議可達數 MB，在 RAM 磁碟)
        write_atomic(path, lambda f: json.dump({"version": 1, "sample_rate": SAMPLE_RATE, "total_samples": int(total_samples),
                                                "language": language, "slices": list(slices)}, f, ensure_ascii=False),
                     suffix=".part")
        old = sorted((p for p in (os.path.join(os.path.dirname(path), n) for n in os.listdir(os.path.dirname(path)))
                      if p.endswith(suffix)), key=os.path.getmtime)
        for p in old[:-LIVE_ASR_KEEP]:
            os.remove(p)
    except OSError as e:
        logger.warning("[refine] live ASR results not saved (%s): %s", path, e)
        return None
    return path


def live_asr_language(audio_path: str) -> str:
    """這場錄音的語音語系設定 (存在 .live_asr.json 或 .live_whisper.json；沒有就是 auto)。"""
    for suffix in (LIVE_ASR_SUFFIX, LIVE_WHISPER_SUFFIX):
        path = live_asr_path(audio_path, suffix)
        if os.path.isfile(path):
            try:
                with open(path, encoding="utf-8") as f:
                    data = json.load(f)
                # 不是物件 (格式不對) 也當成沒設定 (2026-11-23：原本 AttributeError 讓高精度稿失敗)
                return (data.get("language") if isinstance(data, dict) else None) or "auto"
            except (OSError, ValueError) as e:
                logger.warning("[refine] live ASR language unreadable (%s): %s", path, e)
    return "auto"


def progress_weights(audio_path: str) -> Dict[str, Tuple[float, float]]:
    """網頁進度條：各階段 (起點, 佔比)。依 Pi 實測耗時（辨識、分說話人、快修＝會議詞彙＋MacBERT）：
    整段重新辨識 5 分 27.4／7.4／3.7 s、10 分 53.3／14.3／6.4 s → 約 71／20／9（11-13）；
    沿用即時切片（有 .live_asr.json）10 分 11.4／13.5／8.0 s、30 分 32.3／37.6／20.2 s → 約 36／42／22（11-15）。"""
    if LIVE_ASR_REUSE and ASR_SEGMENTATION == "pause" and os.path.isfile(live_asr_path(audio_path)):
        return {"asr": (0.0, 0.36), "diarize": (0.36, 0.42), "fix": (0.78, 0.22)}
    return {"asr": (0.0, 0.71), "diarize": (0.71, 0.20), "fix": (0.91, 0.09)}


def load_live_asr(audio_path: str, n_samples: int, suffix: str = LIVE_ASR_SUFFIX) -> Optional[List[Dict[str, Any]]]:
    """讀回即時切片；切片不連續、或樣本總數跟母帶差超過 LIVE_ASR_MAX_DRIFT_S 就回 None。
    最後一片若比母帶短，補一片「從母帶辨識」蓋到結尾。"""
    path = live_asr_path(audio_path, suffix)
    if not os.path.isfile(path):
        return None
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as e:
        logger.warning("[refine] live ASR results unreadable (%s): %s", path, e)
        return None
    # 結構不對 (最外層不是物件、切片少欄位、數字欄位不是數字…) 跟檔案壞掉一樣：整段重新辨識
    # (2026-11-23：原本只接 JSON 解不開，其他格式錯誤拋 AttributeError／KeyError，讓高精度稿整個失敗)
    try:
        slices = [s for s in data.get("slices") or [] if int(s.get("n", 0)) > 0]
        pos = 0
        for s in slices:
            if int(s["s"]) != pos:
                logger.warning("[refine] live ASR slices not contiguous at %d (expected %d); re-decode everything", s["s"], pos)
                return None
            pos += int(s["n"])
        # Whisper 即時稿文字只用來換字：錄音結束時尾端切片逾時沒轉完 (只蓋到前段) 也可以用，後段照用 SenseVoice
        short_ok = suffix == LIVE_WHISPER_SUFFIX and pos < n_samples
        if abs(pos - n_samples) > LIVE_ASR_MAX_DRIFT_S * SAMPLE_RATE and not short_ok:
            logger.warning("[refine] live ASR covers %.2f s but audio is %.2f s; re-decode everything",
                           pos / SAMPLE_RATE, n_samples / SAMPLE_RATE)
            return None
        out = []
        for s in slices:
            if s["s"] >= n_samples:
                break
            out.append({**s, "n": min(int(s["n"]), n_samples - int(s["s"]))})
        if pos < n_samples:
            out.append({"s": pos, "n": n_samples - pos, "src": "tail"})
        return out
    except (AttributeError, KeyError, TypeError, ValueError) as e:
        logger.warning("[refine] live ASR results malformed (%s): %r; re-decode everything", path, e)
        return None


# 分說話人方法（2026-11-11）：sentence = 每句（SenseVoice 的 VAD 句子）算 CAM++ 嵌入後 FastClustering；
# pyannote = 舊流程（pyannote 分段 + CAM++ + FastClustering，再把句子對到重疊最長的分段）。
# 分群後再把「群中心餘弦相似度 ≥ CENTROID_MERGE_COS」的群合併（同一人被拆成兩群時中心很近）。
# 2026-11-11 量測（CAM++ 嵌入）：不同人的群中心最高 0.70（兩個相近的 TTS 女聲），同一人被拆開的兩群 0.875。
# 逐句正確率（門檻 0.55、合併 0.8、MIN_EMBED_S 1.0）：合成會議 5／15／30／60／240 分 100%（4 人；pyannote 86／76／93／96.5／94.0%，
# 60、240 分分出 6、8 人）；GS3 喇叭→麥克風實錄 5／10 分 100%／100%（4 人；pyannote 90.0%／84.1%）。
# 不合併時門檻 0.5 實錄分太多人，0.65 起合成會議兩個相近女聲併成一人。
# Pi 上分說話人耗時：5 分鐘 5.4 s（pyannote 67 s）、60 分鐘 74 s（824 s）、240 分鐘約 284 s（3258 s）。
# 逐句法無法切開同一句內換人（VAD 停頓 < 0.25 s 的搶話），必要時用環境變數切回 pyannote。
DIARIZE_METHOD = os.environ.get("PI5_DIARIZE_METHOD", "sentence")
SENTENCE_CLUSTER_THRESHOLD = 0.55
CENTROID_MERGE_COS = 0.8
MIN_EMBED_S = 1.0   # 比這短的句子嵌入不可靠（「好。」「對。」、實錄的殘響），借時間上最近的長句的說話人
# 句內換人：辨識仍用 VAD_MIN_SILENCE_S 的長句（上下文較好），另跑一個靈敏的 VAD（最短靜音 0.1 s），
# 在它的停頓處依 token 時間把句子切成小段再分說話人。2026-11-11 量測（合成會議重新拼接，換人停頓 0.05–0.3 s／0.3–0.6 s）：
# 現行 VAD 只切開 6／79、28／79 個換人點，逐句法 frame 正確率 42%／46%；加切段後 77%／70.5%（另一份 15 分 44% → 70%）；
# 原合成會議 5／15／30 分維持 100%（4 人）。改用 token 間隔 ≥ 0.35–0.45 s 也切，換人資料更好（82–94%）但原會議掉到 88–93%、分出 9–14 人，不採用。
# 分群後再看長段（≥ WINDOW_SPLIT_MIN_S）：1.5 s 視窗、0.75 s 步進，每個視窗比對各群中心；連續 ≥ 2 個視窗屬於別人就在該處切開。
# 同一批快速換人資料：77／70／70.5% → 92／90／95%（hop 0.5／need 3：90／91／96%；hop 1.0：89／89／94%）；原合成會議 5／15／30 分仍 100%。
# 切開的片段要 ≥ PIECE_MIN_EMBED_S 才自己算嵌入，否則借同句的長片段；同句沒有長片段時整句當一個單位算嵌入（片段共用說話人）。
# 2026-11-11 GS3 實錄 5／10 分：片段也用 1.0 s 時 frame 正確率 99.49／99.79%（「週五回報。」1.02 s 片段自己分群分錯；
# 「3月8日／有一場／自安課程。」切成三段都短，後面的「名額20。」借到下一個人），改後 100／100%。
# 調參（x86，實錄 5 分＋快速換人 fast10，皆含整句單位）：1.0 → 99.49／92.29、1.1 → 100／92.29、1.25 → 100／92.04、1.5 → 100／91.06、2.0 → 100／86.71。
# 1.1 在實錄 60 分驗證失敗：99.86%、5 人（三個 1.1–1.2 s 的「週X回報。」片段字一樣，自成一群）；1.25 → 100%、4 人。
# 1.25 全部資料：實錄 5／10／30／60 分 100／100／99.74／100%（片段 1.0 s 時 99.49／99.79／99.45／99.68%；未切段的舊法 100／100／99.74／100%），
# 快速換人 fast10／fast15／mid10 92.0／90.1／96.2%（舊法 42／44／46%），乾淨合成 5／15／30 分 100%。
PIECE_MIN_EMBED_S = 1.25
# 分群後，最長單位都 < CLUSTER_MIN_LONGEST_S 的群不算一個人：它的單位不參與分群結果，改用下面的「借最近單位」。
# 約 1 s 的單位嵌入不可靠，字一樣的短句會自成一群：GS3 實錄 5 分（第二次錄，m_1794387394）兩個 1.0 s 的「週五回報。」「招募方面。」
# 自成第 5 人，frame 99.0%（未切段的舊法同樣 99.0%、5 人）→ 100%、4 人。其他資料都不變（實錄 5／10／30／60、快速換人、乾淨 5／15／30，x86）。
# 2.0 會把實錄 5 分只講一行（最長 1.5–2.0 s）的真人併掉（97.7%、3 人）；1.25 與片段門檻相同。
CLUSTER_MIN_LONGEST_S = 1.25
# 只有 1 個單位的群也不算一個人（2026-11-13，.cc_scratch/pe/exp_diar_units.py；同一次辨識，GS3 9 份＋藍牙 3 份，實際 4 人）：
# 1（原行為）→ 2：只有即時 SenseVoice 那場 10 分由 5 人變 4 人（一句 1.31 s 的「主要是外殼刮傷，」自成一群）、時間正確率 99.67 → 100%，
# 其他 11 份完全相同（藍牙 30 分仍是 5 人：多出的那群有 2 個單位，3 才併得掉）；3 會把 5 分會議裡只講 2 段的真人併掉
# （4 份變 3 人、逐句 97.8%），不用。
# 代價：整場只講一段（≥ 1.25 s）的人會併到時間上最近的人。PI5_CLUSTER_MIN_UNITS=1 切回。
CLUSTER_MIN_UNITS = int(os.environ.get("PI5_CLUSTER_MIN_UNITS", "2"))
# 群的單位總時長 < min(CLUSTER_MIN_TOTAL_S, CLUSTER_MIN_TOTAL_FRAC × 全部單位總時長) 也不算一個人 (2026-11-16)。
# podcast 真人對談 30 分 (主持人＋來賓 2 人) 分出 12 人：兩個主要群占 1,498 s，另外 10 群各 2.4–12.0 s、全是 1–3 s 的短句
# (附和、搶話、開場配樂下的主持人)；合成會議只有 4 個 TTS 聲音，量不到這種情況。
# 量測 (.cc_scratch/pe/exp_diar_minor.py，同一次辨識比 5 種設定)：有標準答案的 12 份 (GS3 9＋藍牙 3，實際 4 人)，
# min(8／15／30 s, 1%) 11 份與現行完全相同，藍牙 30 分由 5 人 99.64% 變 4 人 100%；podcast GS3 實錄 10 → 2 人、
# podcast 數位前半 3 → 2、後半 (沒看過的 33 分) 4 → 2。8／15／30 結果全同，取中間 15。
# 只用固定 15 s (不乘 1%) 會把 5 分會議只講兩句的真人併掉 (4 份變 3 人、97.7%)：短會議的門檻要跟著會議長度縮小。
# 代價：30 分以上的會議裡總共講不到 15 s 的人會併到時間上最近的人。PI5_CLUSTER_MIN_TOTAL_S=0 關閉。
CLUSTER_MIN_TOTAL_S = float(os.environ.get("PI5_CLUSTER_MIN_TOTAL_S", "15"))
CLUSTER_MIN_TOTAL_FRAC = float(os.environ.get("PI5_CLUSTER_MIN_TOTAL_FRAC", "0.01"))
WINDOW_S = 1.5
WINDOW_HOP_S = 0.75
WINDOW_SPLIT_MIN_S = 3.0
WINDOW_SPLIT_RUN = 2
FINE_VAD_MIN_SILENCE_S = 0.1
SPLIT_EDGE_S = 0.2           # 切點離句首、句尾至少這麼遠
SPLIT_MAX_TOKEN_DIST_S = 0.6  # 切點附近 0.6 s 內要有 token 起點，才對得到字
# pyannote 流程的分群門檻：sherpa 預設 0.5 在 15 分鐘合成會議切出 8–10 人（實際 4 人）；0.7 在 5／10／15／30 分鐘都找到 4–5 人。
CLUSTER_THRESHOLD = 0.7
# 句子落在分段的空隙裡（分段模型會把句中停頓切掉）時，借用 1 秒內最近的說話人。
NEAREST_TURN_MAX_GAP_S = 1.0
# 同一人相鄰兩句的停頓 ≤ 此秒數 → 前句結尾的「。」改「，」（VAD 句中切開，不是句界）。
# 調參用 10 分鐘合成會議（句中停頓 0.22–0.54 s，句界 ≥ 1.50 s）；驗證用 60 分鐘（句界最短 0.83 s）。見 claude_context/BIG_CHANGE_STATUS.md。
MERGE_GAP_S = 0.6
DECODE_TIMEOUT_S = 900
CHILD_NICE = 10
STOP_POLL_S = 1.0
STOP_GRACE_S = 5.0
CHILD_LINE_LIMIT = 32 * 1024 * 1024  # 結果是一行 JSON；4 小時會議約數 MB，asyncio 預設 64 KB 不夠
MODEL_FILES = {
    "asr": "sensevoice_small_int8.onnx",
    "tokens": "sensevoice_tokens.txt",
    "vad": "silero_vad.onnx",
    "segmentation": "pyannote_segmentation_3_0.onnx",
    "embedding": "campplus_zh_cn_common.onnx",
}
ENGINE_LABEL = "SenseVoiceSmall int8 + CAM++（sherpa-onnx，CPU）"


def pipeline_labels() -> Dict[str, str]:
    """網頁顯示用：這次高精度逐字稿實際用的 ASR／VAD／分說話人組合（數值取自本模組的設定，不另寫一份）。"""
    if DIARIZE_METHOD == "pyannote":
        diar = f"pyannote-3.0 分段＋CAM++ 嵌入＋FastClustering（門檻 {CLUSTER_THRESHOLD:g}）"
    else:
        diar = (f"CAM++ 逐句分群（門檻 {SENTENCE_CLUSTER_THRESHOLD:g}、群中心合併 {CENTROID_MERGE_COS:g}）"
                f"＋滑動視窗找句內換人（{WINDOW_S:g} s 視窗、{WINDOW_HOP_S:g} s 步進）")
    return {
        "asr": f"SenseVoiceSmall int8（sherpa-onnx，CPU {NUM_THREADS} 執行緒，語言 {ASR_LANGUAGE}，ITN）",
        "vad": (f"辨識：停頓處切 {ASR_SLICE_MIN_S:g}–{ASR_SLICE_MAX_S:g} s 整段辨識；" if ASR_SEGMENTATION == "pause" else "")
               + f"Silero VAD 切句（最短靜音 {VAD_MIN_SILENCE_S:g} s；分說話人另用 {FINE_VAD_MIN_SILENCE_S:g} s 找句內停頓）",
        "diarize": diar,
        "post": "OpenCC s2twp＋台灣用字修正",
    }
_PUNCT = "。！？!?，,、；;：:…"
_ASCII_PUNCT = ".!?,;:"
_SENT_END = "。！？!?."   # assign_tokens：連續標點只留一個時，句末標點優先於逗號


def _is_punct_token(tok: str) -> bool:
    """整個 token 都是句讀標點（不含 %、括號、引號：「85%」的 % 不能被句號取代）。"""
    s = tok.strip()
    return bool(s) and all(ch in _PUNCT or ch in _ASCII_PUNCT for ch in s)


Turn = Tuple[float, float, int]
StopFn = Optional[Callable[[], bool]]
ProgressFn = Optional[Callable[[float], None]]


class RefineError(RuntimeError):
    """可預期的失敗（缺套件、缺模型、解碼失敗），訊息直接給前端看。"""


@dataclass
class Sentence:
    start: float
    end: float
    text: str
    speaker: Optional[int] = None
    cont: bool = False   # 同一個 VAD 句子在短停頓處切開的後半段（接回時不加標點）
    # SenseVoice 的 token 與起點時間（秒），切段用；不輸出（見 _public）
    tokens: Optional[List[str]] = field(default=None, repr=False)
    times: Optional[List[float]] = field(default=None, repr=False)


def _public(s: Sentence) -> Dict[str, Any]:
    d = asdict(s)
    d.pop("tokens", None)
    d.pop("times", None)
    return d


def model_path(key: str) -> str:
    return os.path.join(MODEL_DIR, MODEL_FILES[key])


def check_available() -> Optional[str]:
    """可用回傳 None；不可用回傳原因。"""
    try:
        import sherpa_onnx  # noqa: F401
    except ImportError as e:
        return f"未安裝 sherpa-onnx（{e}）"
    missing = [name for name in MODEL_FILES.values() if not os.path.isfile(os.path.join(MODEL_DIR, name))]
    if missing:
        return f"缺少模型檔 {', '.join(missing)}（{MODEL_DIR}）"
    return None


class Pcm16:
    """16 kHz 單聲道母帶：存 int16，切片時才轉 float32（只支援切片與 len）。
    整段先轉 float32 再切跟切完才轉，值完全相同；記憶體減半。2026-11-15 .228 4 小時母帶高精度稿單獨跑：
    MemAvailable 少 1,547 MB、swap +147 MB（整段 float32 920 MB＋解碼的 int16 bytes 460 MB 同時存在）。"""

    __slots__ = ("pcm",)

    def __init__(self, pcm) -> None:
        self.pcm = pcm

    def __len__(self) -> int:
        return int(self.pcm.shape[0])

    def __getitem__(self, key):
        import numpy as np
        if not isinstance(key, slice):
            raise TypeError("Pcm16 只支援切片")
        return self.pcm[key].astype(np.float32) / 32768.0

    def to_float32(self):
        """整段 float32（只有 pyannote 分說話人流程要整段陣列）。"""
        import numpy as np
        return self.pcm.astype(np.float32) / 32768.0


def load_audio(path: str) -> Pcm16:
    """用 ffmpeg 解成 16 kHz 單聲道 int16（Pcm16，切片時才轉 float32）。"""
    import numpy as np

    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-i", path, "-f", "s16le", "-ac", "1", "-ar", str(SAMPLE_RATE), "-"]
    try:
        proc = subprocess.run(cmd, capture_output=True, check=True, timeout=DECODE_TIMEOUT_S)
    except FileNotFoundError as e:
        raise RefineError("找不到 ffmpeg") from e
    except subprocess.CalledProcessError as e:
        raise RefineError(f"音檔解碼失敗：{e.stderr.decode('utf-8', 'replace')[:200]}") from e
    except subprocess.TimeoutExpired as e:
        raise RefineError("音檔解碼逾時") from e
    pcm = np.frombuffer(proc.stdout, dtype=np.int16)
    if pcm.size == 0:
        raise RefineError("音檔沒有內容")
    return Pcm16(pcm)


def token_pieces(start: float, end: float, tokens: Sequence[str], times: Sequence[float],
                 cuts: Sequence[float]) -> List[Tuple[float, float, int, int]]:
    """依 token 起點時間把一句切在 cuts（秒）附近：切點取最近的 token 起點與前一個 token 起點的中點。
    token 與時間數量不符、切點附近 SPLIT_MAX_TOKEN_DIST_S 內沒有 token、或離句首尾太近時不切。
    只剩標點的片段併回前一段。回傳 [(start, end, token 起索引, token 迄索引)]。"""
    if len(tokens) < 2 or len(tokens) != len(times):
        return [(start, end, 0, len(tokens))]
    idx_bounds, t_bounds = [0], [start]
    for c in sorted(cuts):
        k = min(range(1, len(times)), key=lambda i: abs(times[i] - c))
        if abs(times[k] - c) > SPLIT_MAX_TOKEN_DIST_S or k <= idx_bounds[-1]:
            continue
        # 切點落在標點前：標點跟著前一段 (11-19 en_long 高精度稿「說話人2：. The next topic…」2 行)
        while k < len(tokens) and _is_punct_token(tokens[k]):
            k += 1
        if k >= len(tokens):
            continue
        b = (times[k - 1] + times[k]) / 2
        if t_bounds[-1] + SPLIT_EDGE_S < b < end - SPLIT_EDGE_S:
            idx_bounds.append(k)
            t_bounds.append(b)
    idx_bounds.append(len(tokens))
    t_bounds.append(end)
    pieces: List[Tuple[float, float, int, int]] = []
    for i in range(len(idx_bounds) - 1):
        i0, i1 = idx_bounds[i], idx_bounds[i + 1]
        if pieces and not any(ch.isalnum() for ch in "".join(tokens[i0:i1])):
            s0, _, j0, _ = pieces[-1]
            pieces[-1] = (s0, t_bounds[i + 1], j0, i1)
            continue
        pieces.append((t_bounds[i], t_bounds[i + 1], i0, i1))
    return pieces


def split_at_pauses(start: float, end: float, tokens: Sequence[str], times: Sequence[float],
                    cuts: Sequence[float]) -> List[Tuple[float, float, str]]:
    """同 token_pieces，回傳 [(start, end, text)]。"""
    return [(a, b, "".join(tokens[i0:i1]).strip()) for a, b, i0, i1 in token_pieces(start, end, tokens, times, cuts)]


def pause_slices(samples) -> List[Tuple[int, int]]:
    """跟即時逐字稿相同的切法：每段在 ASR_SLICE_MIN_S–ASR_SLICE_MAX_S 秒內能量最低處下刀。回傳 [(起樣本, 迄樣本)]。"""
    from audio_splice import pause_cut_index
    n_samples = len(samples)
    out, pos, hi = [], 0, int(ASR_SLICE_MAX_S * SAMPLE_RATE)
    while n_samples - pos > hi:
        cut = pause_cut_index(samples[pos:pos + hi + 1], SAMPLE_RATE, ASR_SLICE_MIN_S, ASR_SLICE_MAX_S)
        out.append((pos, pos + cut))
        pos += cut
    if n_samples - pos > 0:
        out.append((pos, n_samples))
    return out


_JOIN_PREV_RE = re.compile(r"[A-Za-z0-9.,!?;:'\"%)]$")
_JOIN_NEXT_RE = re.compile(r"^[A-Za-z0-9]")


def needs_join_space(prev_token: str, next_token: str) -> bool:
    """前一片最後一個字與下一片第一個字都是英文／數字（或前一片以英文標點結尾）且中間沒空白 → 要補一個空白。
    SenseVoice 每片第一個 token 不帶前置空白；2026-11-19 en_long 高精度稿出現 23 處「training.There」「seats.22」。"""
    # 數字接數字不補：一個數字被切在兩片之間 (11-20 GS3 60 分「10月2 1日」「4 5萬元」「第10 6個議題」5 處，e72929b 造成)
    return bool(prev_token and next_token and not prev_token[-1].isspace()
                and _JOIN_PREV_RE.search(prev_token) and _JOIN_NEXT_RE.match(next_token)
                and not (prev_token[-1].isdigit() and next_token[0].isdigit()))


def token_span(times: Sequence[float], start_s: float, end_s: float) -> Optional[Tuple[float, float]]:
    """一片辨識出的字（起點時間，秒）→ 句子範圍：第一個字前 MISSED_HEAD_S 到最後一個字後 MISSED_TAIL_S，不超出該片。"""
    if not times:
        return None
    return max(start_s, min(times) - MISSED_HEAD_S), min(end_s, max(times) + MISSED_TAIL_S)


def add_missed_regions(regions: Sequence[Tuple[float, float]],
                       spans: Sequence[Tuple[float, float]]) -> List[Tuple[float, float]]:
    """VAD 句子範圍補上 VAD 漏掉的句子：spans 裡跟任何 VAD 句子都不重疊的範圍加進來（見 MISSED_HEAD_S 註解）。"""
    extra = [s for s in spans if not any(s[0] < b and s[1] > a for a, b in regions)]
    return sorted([*regions, *extra])


def assign_tokens(regions: Sequence[Tuple[float, float]], tokens: Sequence[str],
                  times: Sequence[float]) -> List[Tuple[List[str], List[float]]]:
    """每個 token 依起點時間（已排序）歸到所在的 VAD 句子；落在兩句之間（VAD 沒收的停頓）就歸到較近的那句。"""
    out: List[Tuple[List[str], List[float]]] = [([], []) for _ in regions]
    if not regions:
        return out
    j = 0
    prev_k: Optional[int] = None
    for tok, t in zip(tokens, times):
        while j + 1 < len(regions) and regions[j + 1][0] <= t:
            j += 1
        k = j
        if t >= regions[j][1] and j + 1 < len(regions) and regions[j + 1][0] - t < t - regions[j][1]:
            k = j + 1
        # 標點跟著前一個字 (2026-11-14)：句尾「。」的時間常落在停頓裡、離下一句較近，被分到下一句，
        # 高精度稿出現「…要討論，。第一個議題」與「說話人2：。…」（5／10／45 分各 10／23／106 行開頭是標點）。
        if prev_k is not None and _is_punct_token(tok):
            k = prev_k
            last = out[k][0][-1] if out[k][0] else ""
            if _is_punct_token(last):
                # 連續標點只留一個、句末優先：上一片結尾「。」＋下一片開頭「，」會變成「財務部。，」（藍牙 10 分 2 處）
                if tok.strip() in _SENT_END and last.strip() not in _SENT_END:
                    out[k][0][-1], out[k][1][-1] = tok, t
                continue
        out[k][0].append(tok)
        out[k][1].append(t)
        prev_k = k
    return out


def transcribe(samples, should_stop: StopFn = None, on_progress: ProgressFn = None,
               live_slices: Optional[Sequence[Dict[str, Any]]] = None,
               stats: Optional[Dict[str, Any]] = None,
               whisper_live: Optional[Sequence[Dict[str, Any]]] = None,
               language: str = "", engine: str = "sensevoice") -> Optional[List[Sentence]]:
    """VAD 切句後逐句辨識，再依靈敏 VAD 的短停頓把句子切成小段（見 FINE_VAD_MIN_SILENCE_S；
    後段的 cont=True）。被 should_stop 中止時回傳 None。
    live_slices（load_live_asr）：pause 模式改用錄音時的切片，SenseVoice 已辨識過的片直接沿用（見 LIVE_ASR_REUSE）；
    whisper_live（即時稿選 Whisper 的場次，load_live_asr(..., LIVE_WHISPER_SUFFIX)）：沒有 live_slices 時，
    SenseVoice 不支援的語言改用 Whisper 即時稿的文字（apply_whisper_live）。
    engine：sensevoice (預設，下面的流程)；qwen06／qwen17／whisper → 每片的文字改由 decode_alt_engine 提供 (分句、分說話人照舊)；
    SenseVoice 認得的語系這時仍照下面的流程辨識一次 (有 live_slices 就沿用)，只借逐字時間 (retime_decoded)。
    stats 填入 reused_slices／decoded_slices。"""
    import sherpa_onnx

    _rec: List[Any] = []
    # 語音語系 (asr_language，存在即時切片檔)：zh／yue／en／ja／ko 時 SenseVoice 固定這個語言；SenseVoice 不支援的語系 (法／西)
    # 每片都用 Whisper 即時稿的文字 (apply_whisper_live force)
    sv_lang = language if language in ("zh", "yue", "en", "ja", "ko") else ASR_LANGUAGE
    force_whisper = language not in ("", "auto", "zh", "yue", "en", "ja", "ko")

    def recognizer_() -> Any:
        """要辨識才載入（整場沿用即時稿、又沒有要補辨識的片時，就不必載入模型）。"""
        if not _rec:
            _rec.append(sherpa_onnx.OfflineRecognizer.from_sense_voice(
                model=model_path("asr"), tokens=model_path("tokens"), num_threads=NUM_THREADS, language=sv_lang,
                use_itn=True))
        return _rec[0]

    def make_vad(min_silence: float, min_speech: float):
        cfg = sherpa_onnx.VadModelConfig()
        cfg.silero_vad.model = model_path("vad")
        cfg.silero_vad.min_silence_duration = min_silence
        cfg.silero_vad.min_speech_duration = min_speech
        cfg.silero_vad.max_speech_duration = 20
        cfg.sample_rate = SAMPLE_RATE
        cfg.num_threads = 1
        return sherpa_onnx.VoiceActivityDetector(cfg, buffer_size_in_seconds=120), cfg.silero_vad.window_size

    vad, window = make_vad(VAD_MIN_SILENCE_S, 0.25)
    fine_vad, _ = make_vad(FINE_VAD_MIN_SILENCE_S, 0.1)
    raw: List[Tuple[float, float, str, List[str], List[float]]] = []
    fine_regions: List[Tuple[float, float]] = []

    regions: List[Tuple[float, float]] = []

    def drain() -> None:
        while not vad.empty():
            seg = vad.front
            if ASR_SEGMENTATION == "pause":   # 只記句子範圍，辨識另外整段做
                start = seg.start / SAMPLE_RATE
                regions.append((start, start + len(seg.samples) / SAMPLE_RATE))
                vad.pop()
                continue
            stream = recognizer_().create_stream()
            stream.accept_waveform(SAMPLE_RATE, seg.samples)
            recognizer_().decode_stream(stream)
            res = stream.result
            text = res.text.strip()
            if text:
                start = seg.start / SAMPLE_RATE
                raw.append((start, start + len(seg.samples) / SAMPLE_RATE, text,
                            list(res.tokens), [start + t for t in res.timestamps]))
            vad.pop()

    total = len(samples)
    # 靈敏 VAD 跟切句 VAD 互不相依 → 另一條執行緒跑（sherpa-onnx 推論時放開 GIL）。2026-11-15 .228 藍牙 30 分母帶
    # （.cc_scratch/pe/vad_bench2.py）：兩個 VAD 依序 33.2 s → 19.4 s，切出的範圍完全相同。
    # 仍然每個 window 餵一次：一次餵多個 window 時 sherpa-onnx 會合併判斷，切出的範圍就不同了（vad_bench.py）。
    fine_stop = threading.Event()
    fine_error: List[BaseException] = []
    block = window * 200   # 母帶（Pcm16）一次轉 200 個 window 的 float32，再一個 window 一個 window 餵（逐 window 轉多 1–2% 時間）

    def windows():
        """依序產生 (樣本位置, 一個 window 的 float32)。"""
        for b in range(0, total, block):
            chunk = samples[b:b + block]
            for k in range(0, len(chunk), window):
                yield b + k, chunk[k:k + window]

    def drain_fine() -> None:
        while not fine_vad.empty():
            seg = fine_vad.front
            fine_regions.append((seg.start / SAMPLE_RATE, (seg.start + len(seg.samples)) / SAMPLE_RATE))
            fine_vad.pop()

    def run_fine_vad() -> None:
        try:
            for _, chunk in windows():
                if fine_stop.is_set():
                    return
                fine_vad.accept_waveform(chunk)
                drain_fine()
            fine_vad.flush()
            drain_fine()
        except Exception as e:   # 交給主執行緒重新拋出
            fine_error.append(e)

    fine_thread = threading.Thread(target=run_fine_vad, name="refine-fine-vad", daemon=True)
    fine_thread.start()

    def stop_fine_vad() -> None:
        fine_stop.set()
        fine_thread.join()

    check_every = window * 200  # 約每 6.4 秒音訊檢查一次中止與進度
    try:
        for i, chunk in windows():
            vad.accept_waveform(chunk)
            drain()
            if i % check_every == 0:
                if should_stop is not None and should_stop():
                    stop_fine_vad()
                    return None
                if on_progress is not None:   # pause 模式 VAD 只切句、很快，辨識另算（進度 10% 之後）
                    on_progress(i / total * (0.1 if ASR_SEGMENTATION == "pause" else 1.0))
        vad.flush()
        drain()
    except BaseException:
        stop_fine_vad()
        raise
    fine_thread.join()
    if fine_error:
        raise fine_error[0]

    alt_engine = engine in ("qwen06", "qwen17", "whisper") and ASR_SEGMENTATION == "pause"
    if ASR_SEGMENTATION == "pause":
        all_tokens: List[str] = []
        all_times: List[float] = []
        spans: List[Tuple[float, float]] = []
        from audio_splice import live_slice_is_quiet
        # 選定引擎沒有逐字時間：SenseVoice 認得這個語系就照常辨識一次當時間參考 (timing_ref)，不認得就不跑 SenseVoice
        timing_ref = alt_engine and not force_whisper
        if alt_engine and not timing_ref:
            slices = []
        elif live_slices:
            slices = [(int(s["s"]), int(s["s"]) + int(s["n"])) for s in live_slices]
        else:
            slices = pause_slices(samples)
        reused = 0
        # (i0, i1, text, lang, tokens, timestamps)；底噪片不列入
        decoded: List[Tuple[int, int, str, str, List[str], List[float]]] = []
        alt: Optional[List[Tuple[int, int, str, str, List[str], List[float]]]] = None
        if alt_engine:
            # 進度：選定引擎的辨識佔 10–77.5%，之後 SenseVoice 時間參考佔 77.5–100% (沒有時間參考時整段 10–100%)
            alt_progress = ((lambda f: on_progress(0.1 + (f - 0.1) * 0.75)) if on_progress is not None and timing_ref
                            else on_progress)
            alt = decode_alt_engine(samples, engine, whisper_live, language, should_stop, alt_progress, stats)
            if alt is None:
                return None
        for n, (i0, i1) in enumerate(slices):
            if should_stop is not None and should_stop():
                return None
            live = live_slices[n] if live_slices else None
            if (live is not None and live.get("src") == "sv" and live.get("tokens") is not None
                    and len(live["tokens"]) == len(live.get("ts") or [])):
                res = types.SimpleNamespace(text=live.get("text") or "", lang=live.get("lang", ""),
                                            emotion=live.get("emotion", ""), tokens=list(live["tokens"]),
                                            timestamps=list(live["ts"]))
                reused += 1
            else:
                stream = recognizer_().create_stream()
                stream.accept_waveform(SAMPLE_RATE, samples[i0:i1])
                recognizer_().decode_stream(stream)
                res = stream.result
            if sv_is_noise(res.text, getattr(res, "lang", ""), getattr(res, "emotion", "")) or (
                    live_slice_is_quiet(samples[i0:i1])
                    and len(re.sub(r"[\W_]+", "", res.text or "")) <= SV_NOISE_MAX_CHARS):
                # 底噪輸出不收字 (2026-11-14)：開頭 2 分鐘沒人講話的 13 片各吐一個「.」，原本會依時間歸到最近的句子，
                # 高精度稿第一句變成「................好，我們開始…」。
                # 靜音片（能量快篩）只吐 ≤ 3 個字也當底噪：開頭 90 s 靜音的 14 片有 1 片吐「그.」卻標 NEUTRAL，躲過 sv_is_noise。
                # 靜音片不整片跳過：說話聲小 33 dB 的那份，快篩下的片還辨識得出約 60 字（整片跳過 cer_num 0.400 → 0.415）。
                pass
            elif res.text.strip():
                decoded.append((i0, i1, res.text, getattr(res, "lang", ""), list(res.tokens), list(res.timestamps)))
            if on_progress is not None:
                frac = (n + 1) / len(slices)
                on_progress(0.775 + 0.225 * frac if alt_engine else 0.1 + 0.9 * frac)
        if stats is not None and not alt_engine:
            stats.update(reused_slices=reused, decoded_slices=len(slices) - reused)
        if live_slices and not alt_engine:
            logger.info("[refine] reused live SenseVoice results for %d of %d slices", reused, len(slices))
        if sv_lang == "auto" and not alt_engine:
            major, flips = isolated_lang_flips([d[3] for d in decoded])
            if flips:
                fixed = sherpa_onnx.OfflineRecognizer.from_sense_voice(
                    model=model_path("asr"), tokens=model_path("tokens"), num_threads=NUM_THREADS,
                    language=SV_LANG_CODES[major], use_itn=True)
                for k in flips:
                    if should_stop is not None and should_stop():
                        return None
                    i0, i1, old_text, old_lang = decoded[k][:4]
                    stream = fixed.create_stream()
                    stream.accept_waveform(SAMPLE_RATE, samples[i0:i1])
                    fixed.decode_stream(stream)
                    res = stream.result
                    if not re.sub(r"[\W_]+", "", res.text or ""):
                        continue   # 指定語言重解沒有字：保留原結果
                    logger.info("[refine] %.1f-%.1fs language %s re-decoded as %s: %r -> %r",
                                i0 / SAMPLE_RATE, i1 / SAMPLE_RATE, old_lang, major, old_text, res.text)
                    decoded[k] = (i0, i1, res.text, major, list(res.tokens), list(res.timestamps))
                del fixed
        if alt is not None:
            # 字用選定引擎的；decoded 這時是 SenseVoice 的辨識結果 (有逐字時間)，只拿來借時間
            decoded = retime_decoded(alt, decoded) if timing_ref else list(alt)
        elif live_slices:
            decoded = apply_whisper_choices(decoded, slices, live_slices)
        elif whisper_live:
            decoded = apply_whisper_live(decoded, whisper_live, force=force_whisper)
        for i0, i1, text, _lang, tokens, timestamps in decoded:
            if len(tokens) == len(timestamps):
                times = [i0 / SAMPLE_RATE + t for t in timestamps]
                tokens = list(tokens)
                if tokens and all_tokens and needs_join_space(all_tokens[-1], tokens[0]):
                    tokens[0] = " " + tokens[0]
                all_tokens.extend(tokens)
                all_times.extend(times)
                span = token_span(times, i0 / SAMPLE_RATE, i1 / SAMPLE_RATE)
                if span:
                    spans.append(span)
            else:   # 沒有逐字時間（不應發生）：整段文字放在段落中點
                all_tokens.append(text.strip())
                all_times.append((i0 + i1) / 2 / SAMPLE_RATE)
        n_vad = len(regions)
        regions = add_missed_regions(regions, spans)
        if len(regions) > n_vad:
            logger.info("[refine] VAD missed %d of %d sentence regions; filled from recognized slices",
                        len(regions) - n_vad, len(regions))
        for (start, end), (toks, tms) in zip(regions, assign_tokens(regions, all_tokens, all_times)):
            text = "".join(toks).strip()
            if text:
                raw.append((start, end, text, toks, tms))

    pauses = [(a[1] + b[0]) / 2 for a, b in zip(fine_regions, fine_regions[1:])]
    sentences: List[Sentence] = []
    for start, end, text, tokens, times in raw:
        # tokens 接起來要等於 text（ITN 後的文字）才能依 token 切，否則保留整句、不帶 token
        if "".join(tokens).strip() != text or len(tokens) != len(times):
            sentences.append(Sentence(start, end, text))
            continue
        cuts = [p for p in pauses if start < p < end]
        for j, (a, b, i0, i1) in enumerate(token_pieces(start, end, tokens, times, cuts)):
            piece = "".join(tokens[i0:i1]).strip()
            if piece:
                sentences.append(Sentence(a, b, piece, cont=j > 0, tokens=tokens[i0:i1], times=times[i0:i1]))
    return sentences


def diarize(samples, should_stop: StopFn = None, on_progress: ProgressFn = None) -> Optional[List[Turn]]:
    """回傳 [(start, end, speaker)]，依開始時間排序。被 should_stop 中止時回傳 None。"""
    import sherpa_onnx

    config = sherpa_onnx.OfflineSpeakerDiarizationConfig(
        segmentation=sherpa_onnx.OfflineSpeakerSegmentationModelConfig(
            pyannote=sherpa_onnx.OfflineSpeakerSegmentationPyannoteModelConfig(model=model_path("segmentation")),
            num_threads=NUM_THREADS,
        ),
        embedding=sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=model_path("embedding"), num_threads=NUM_THREADS),
        clustering=sherpa_onnx.FastClusteringConfig(num_clusters=-1, threshold=CLUSTER_THRESHOLD),
        min_duration_on=0.3,
        min_duration_off=0.5,
    )
    if not config.validate():
        raise RefineError("分說話人設定無效（請檢查模型檔）")
    sd = sherpa_onnx.OfflineSpeakerDiarization(config)
    stopped = False

    def callback(done: int, total: int) -> int:
        nonlocal stopped
        if on_progress is not None and total:
            on_progress(done / total)
        if should_stop is not None and should_stop():
            stopped = True
            return 1  # 非 0 = 要求 sherpa 中止
        return 0

    audio = samples.to_float32() if isinstance(samples, Pcm16) else samples
    result = sd.process(audio, callback=callback).sort_by_start_time()
    if stopped:
        return None
    return [(r.start, r.end, r.speaker) for r in result]


def merge_close_clusters(labels: Sequence[int], embeddings, min_cos: float) -> List[int]:
    """群中心（正規化嵌入的平均再正規化）兩兩餘弦相似度最高的一對若 ≥ min_cos 就合併，重複到沒有為止。"""
    import numpy as np

    lab = np.asarray(labels, dtype=int).copy()
    unit = np.asarray(embeddings, dtype=np.float64)
    unit = unit / np.maximum(np.linalg.norm(unit, axis=1, keepdims=True), 1e-12)
    while True:
        ids = sorted(set(lab.tolist()))
        if len(ids) < 2:
            break
        cen = np.stack([unit[lab == k].mean(axis=0) for k in ids])
        cen = cen / np.maximum(np.linalg.norm(cen, axis=1, keepdims=True), 1e-12)
        sim = cen @ cen.T
        np.fill_diagonal(sim, -1.0)
        a, b = np.unravel_index(int(np.argmax(sim)), sim.shape)
        if sim[a, b] < min_cos:
            break
        lab[lab == ids[b]] = ids[a]
    return lab.tolist()


def embedding_units(sentences: Sequence[Sentence]) -> Tuple[List[Tuple[float, float, List[int]]], List[int]]:
    """決定要算嵌入的單位。回傳 (units, groups)：units = [(start, end, [句子索引])]，groups = 每句所屬的 VAD 句（cont 串）編號。
    沒切開的句子 ≥ MIN_EMBED_S 自成一個單位；切開的句子裡 ≥ PIECE_MIN_EMBED_S 的片段各自一個單位；
    切開後沒有夠長的片段時，整句（≥ MIN_EMBED_S）當一個單位，所有片段共用它的說話人。"""
    groups: List[int] = []
    g = -1
    for s in sentences:
        g += 0 if s.cont else 1
        groups.append(g)
    members: Dict[int, List[int]] = {}
    for i, gi in enumerate(groups):
        members.setdefault(gi, []).append(i)
    units: List[Tuple[float, float, List[int]]] = []
    for idx in members.values():
        first, last = sentences[idx[0]], sentences[idx[-1]]
        if len(idx) == 1:
            if first.end - first.start >= MIN_EMBED_S:
                units.append((first.start, first.end, idx))
            continue
        longs = [i for i in idx if sentences[i].end - sentences[i].start >= PIECE_MIN_EMBED_S]
        units.extend((sentences[i].start, sentences[i].end, [i]) for i in longs)
        if not longs and last.end - first.start >= MIN_EMBED_S:
            units.append((first.start, last.end, idx))
    units.sort(key=lambda u: u[0])
    return units, groups


def diarize_sentences(samples, sentences: List[Sentence], should_stop: StopFn = None,
                      on_progress: ProgressFn = None) -> bool:
    """逐句分說話人：每個單位（見 embedding_units）算一個 CAM++ 嵌入，FastClustering 分群後寫入 sentence.speaker；
    不屬於任何單位的短片段先借同一 VAD 句內時間上最近的單位，同句沒有才借全場最近的單位。
    被 should_stop 中止時回傳 False（speaker 維持 None）。"""
    import numpy as np
    import sherpa_onnx

    units, groups = embedding_units(sentences)
    if not units:
        for s in sentences:
            s.speaker = 0
        return True
    config = sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=model_path("embedding"), num_threads=NUM_THREADS)
    if not config.validate():
        raise RefineError("說話人嵌入模型設定無效（請檢查模型檔）")
    extractor = sherpa_onnx.SpeakerEmbeddingExtractor(config)
    embeddings = []
    for k, (a, b, _) in enumerate(units):
        if k % 20 == 0:
            if should_stop is not None and should_stop():
                return False
            if on_progress is not None:
                on_progress(0.6 * k / len(units))
        stream = extractor.create_stream()
        stream.accept_waveform(SAMPLE_RATE, samples[int(a * SAMPLE_RATE):int(b * SAMPLE_RATE)])
        stream.input_finished()
        embeddings.append(extractor.compute(stream))
    clustering = sherpa_onnx.FastClustering(
        sherpa_onnx.FastClusteringConfig(num_clusters=-1, threshold=SENTENCE_CLUSTER_THRESHOLD))
    emb = np.ascontiguousarray(np.array(embeddings, dtype=np.float32))
    labels = merge_close_clusters(clustering(emb), emb, CENTROID_MERGE_COS)
    longest: Dict[int, float] = {}
    count: Dict[int, int] = {}
    total: Dict[int, float] = {}
    for (a, b, _), label in zip(units, labels):
        longest[label] = max(longest.get(label, 0.0), b - a)
        count[label] = count.get(label, 0) + 1
        total[label] = total.get(label, 0.0) + (b - a)
    min_total = min(CLUSTER_MIN_TOTAL_S, CLUSTER_MIN_TOTAL_FRAC * sum(total.values()))
    keep = [k for k, label in enumerate(labels)
            if longest[label] >= CLUSTER_MIN_LONGEST_S and count[label] >= CLUSTER_MIN_UNITS and total[label] >= min_total]
    if not keep:   # 每群都只有一個單位（很短的錄音）：只看最長單位
        keep = [k for k, label in enumerate(labels) if longest[label] >= CLUSTER_MIN_LONGEST_S]
    if keep and len(keep) < len(units):
        units = [units[k] for k in keep]
        labels = [labels[k] for k in keep]
        emb = np.ascontiguousarray(emb[keep])
    for (_, _, idx), label in zip(units, labels):
        for i in idx:
            sentences[i].speaker = int(label)
    units_in_group: Dict[int, List[int]] = {}
    for u, (_, _, idx) in enumerate(units):
        units_in_group.setdefault(groups[idx[0]], []).append(u)
    mids = np.array([(a + b) / 2 for a, b, _ in units])
    for n, s in enumerate(sentences):
        if s.speaker is None:
            mid = (s.start + s.end) / 2
            same = units_in_group.get(groups[n])
            if same:
                u = min(same, key=lambda v: abs(mids[v] - mid))
            else:
                u = int(np.argmin(np.abs(mids - mid)))
            s.speaker = int(labels[u])

    unit = emb / np.maximum(np.linalg.norm(emb, axis=1, keepdims=True), 1e-12)
    lab_arr = np.asarray(labels)
    centroids = {}
    for k in sorted(set(labels)):
        c = unit[lab_arr == k].mean(axis=0)
        centroids[int(k)] = c / max(float(np.linalg.norm(c)), 1e-12)
    if len(centroids) >= 2:
        refined = split_by_windows(samples, sentences, extractor, centroids, should_stop,
                                   None if on_progress is None else (lambda f: on_progress(0.6 + 0.4 * f)))
        if refined is None:
            for s in sentences:
                s.speaker = None
            return False
        sentences[:] = refined
    if on_progress is not None:
        on_progress(1.0)
    return True


def window_runs(labels: Sequence[int], current: int) -> List[Tuple[int, int]]:
    """視窗標籤序列裡「連續 ≥ WINDOW_SPLIT_RUN 個視窗不是目前說話人」的換人點。回傳 [(視窗索引, 新說話人)]。"""
    changes: List[Tuple[int, int]] = []
    cur, i = current, 0
    while i < len(labels):
        if labels[i] != cur:
            j = i
            while j < len(labels) and labels[j] == labels[i]:
                j += 1
            if j - i >= WINDOW_SPLIT_RUN:
                changes.append((i, labels[i]))
                cur = labels[i]
                i = j
                continue
        i += 1
    return changes


def split_by_windows(samples, sentences: List[Sentence], extractor, centroids: Dict[int, Any],
                     should_stop: StopFn = None, on_progress: ProgressFn = None) -> Optional[List[Sentence]]:
    """長段內用滑動視窗找換人點，依 token 時間切開並各自標上說話人。被中止時回傳 None。"""
    import numpy as np

    keys = list(centroids)
    cen = np.stack([centroids[k] for k in keys])
    out: List[Sentence] = []
    n_windows = 0
    for n, s in enumerate(sentences):
        if on_progress is not None and n % 20 == 0:
            on_progress(n / len(sentences))
        if s.end - s.start < WINDOW_SPLIT_MIN_S or not s.tokens or s.speaker is None:
            out.append(s)
            continue
        starts, labels = [], []
        t = s.start
        while t + WINDOW_S <= s.end + 1e-6:
            n_windows += 1
            if n_windows % 50 == 0 and should_stop is not None and should_stop():
                return None
            stream = extractor.create_stream()
            stream.accept_waveform(SAMPLE_RATE, samples[int(t * SAMPLE_RATE):int((t + WINDOW_S) * SAMPLE_RATE)])
            stream.input_finished()
            v = np.asarray(extractor.compute(stream), dtype=np.float64)
            v = v / max(float(np.linalg.norm(v)), 1e-12)
            starts.append(t)
            labels.append(keys[int(np.argmax(cen @ v))])
            t += WINDOW_HOP_S
        changes = window_runs(labels, s.speaker)
        if not changes:
            out.append(s)
            continue
        bounds = [(starts[i] + WINDOW_S / 2, k) for i, k in changes]
        pieces = token_pieces(s.start, s.end, s.tokens, s.times, [b for b, _ in bounds])
        for j, (a, b, i0, i1) in enumerate(pieces):
            mid = (a + b) / 2
            speaker = s.speaker
            for cut, k in bounds:
                if mid >= cut:
                    speaker = k
            piece = "".join(s.tokens[i0:i1]).strip()
            text = piece if is_japanese_sentence(s.text) else to_taiwan_traditional(piece)   # 日文句子切開後的短段不轉
            if text:
                out.append(Sentence(a, b, text, speaker=speaker, cont=s.cont if j == 0 else True,
                                    tokens=s.tokens[i0:i1], times=s.times[i0:i1]))
    return out


def yue_fix_sentences(sentences: List[Sentence], language: str) -> None:
    """粵語的繫詞「系」換回「係」(P172，yue_colloquial)：language 是 yue 時每句都換；auto 時逐句判斷 (yue_colloquial.auto_reason，
    句子沒有 SenseVoice 的語言標記，只看專用字個數)；其他語系不動。"""
    for s in sentences:
        s.text = fix_for_language(s.text, language)


def assign_speakers(sentences: List[Sentence], turns: Sequence[Turn]) -> None:
    """每句取重疊時間最長的說話人；沒有重疊就借 NEAREST_TURN_MAX_GAP_S 內最近的說話人。"""
    for s in sentences:
        overlap: Dict[int, float] = {}
        nearest: Optional[int] = None
        nearest_gap = NEAREST_TURN_MAX_GAP_S
        for start, end, speaker in turns:
            ov = min(end, s.end) - max(start, s.start)
            if ov > 0:
                overlap[speaker] = overlap.get(speaker, 0.0) + ov
            elif -ov <= nearest_gap:
                nearest, nearest_gap = speaker, -ov
        if overlap:
            s.speaker = max(overlap, key=overlap.get)
        else:
            s.speaker = nearest


def _is_ascii_word_char(ch: str) -> bool:
    return ch.isascii() and ch.isalnum()


def _space_between(last: str, first: str) -> bool:
    """接兩段時中間要不要空格：前段以半形標點結尾、或兩邊都是英數字。數字接數字不補 (一個數字被切成兩段：
    11-20 GS3 60 分高精度稿「10月2 1日」「4 5萬元」「第10 6個議題」5 處，完整逐字稿翻譯因此 3 句保留原文)。"""
    if last.isdigit() and first.isdigit():
        return False
    return last in _ASCII_PUNCT or (_is_ascii_word_char(last) and _is_ascii_word_char(first))


def _join(parts: Sequence[Sentence]) -> str:
    """同一人的連續句子接成一段。前句結尾是「。」且與下一句的停頓很短（VAD 在句中切開）→ 「。」改「，」；
    英文（前句以半形標點或英數字結尾，後句以英數字開頭）用空格接；其他沒有標點的前句補「，」。
    11-11：英文會議原本會接成「meeting.，We have」。"""
    out = ""
    prev: Optional[Sentence] = None
    for s in parts:
        if prev is not None and out:
            last = out[-1]
            first = s.text[:1]
            if s.cont:
                # 同一個 VAD 句子切開的後段：原樣接回，只補英文詞之間的空格
                if _space_between(last, first):
                    out += " "
            elif prev.text.endswith("。") and s.start - prev.end <= MERGE_GAP_S:
                out = out[:-1] + "，"
            elif _space_between(last, first):
                out += " "
            elif last not in _PUNCT:
                out += "，"
        out += s.text
        prev = s
    return out


def format_transcript(sentences: Sequence[Sentence]) -> Tuple[str, int]:
    """同一人連續的句子併成一行「說話人N：…」；N 依第一次出現的順序。回傳 (逐字稿, 說話人數)。"""
    order: Dict[int, int] = {}
    lines: List[str] = []
    cur: Any = object()
    buf: List[Sentence] = []

    def flush() -> None:
        if buf:
            label = f"說話人{order[cur]}" if cur is not None else "說話人?"
            lines.append(f"{label}：{_join(buf)}")

    if all(s.speaker is None for s in sentences):
        return _join(sentences), 0
    for s in sentences:
        if s.speaker is not None and s.speaker not in order:
            order[s.speaker] = len(order) + 1
        if s.speaker != cur:
            flush()
            buf = []
            cur = s.speaker
        buf.append(s)
    flush()
    return "\n".join(lines), len(order)


def refine(path: str, should_stop: StopFn = None,
           on_progress: Optional[Callable[[str, float], None]] = None,
           on_partial: Optional[Callable[[Dict[str, Any]], None]] = None) -> Dict[str, Any]:
    """整段流程（阻塞）。回傳 dict；stopped=True 表示中途被打斷。

    on_partial(結果)：辨識完成、開始分說話人之前呼叫一次，內容是還沒分人的逐字稿；分說話人被打斷時用得到。
    """
    reason = check_available()
    if reason:
        raise RefineError(reason)

    def report(phase: str, frac: float) -> None:
        if on_progress is not None:
            on_progress(phase, max(0.0, min(1.0, frac)))

    report("load", 0.0)
    samples = load_audio(path)
    audio_s = len(samples) / SAMPLE_RATE
    out: Dict[str, Any] = {"engine": ENGINE_LABEL, **pipeline_labels(), "audio_s": round(audio_s, 1), "stopped": False}

    t0 = time.time()
    live = load_live_asr(path, len(samples)) if LIVE_ASR_REUSE and ASR_SEGMENTATION == "pause" else None
    whisper_live = (load_live_asr(path, len(samples), LIVE_WHISPER_SUFFIX)
                    if live is None and ASR_SEGMENTATION == "pause" else None)
    asr_stats: Dict[str, Any] = {}
    rec_lang = live_asr_language(path)                       # 這場錄音時的語音語系
    asr_lang = refine_language(rec_lang, load_refine_asr_language() if ASR_SEGMENTATION == "pause" else REFINE_LANG_FOLLOW)
    lang_changed = asr_lang != rec_lang                      # 高精度稿另外指定了語系
    out["asr_language"] = asr_lang
    out["asr_language_recorded"] = rec_lang
    live_orig, whisper_live_orig = live, whisper_live   # P222 D-1／D-2：語系改回錄音時要用回來
    if lang_changed:
        # 即時稿的辨識結果是照錄音時的語系出的：SenseVoice 的不沿用 (從母帶重新辨識)；即時稿文字 (Whisper／Qwen3-ASR) 只留給
        # 「SenseVoice 不支援這個語系」時當文字來源 (apply_whisper_live force)，其他情況不用
        live = None
        if asr_lang in ("auto", "zh", "yue", "en", "ja", "ko"):
            whisper_live = None
    # 高精度稿引擎 (12-07)：照設定；不能照設定時 note 說明原因
    pref = load_refine_asr_preference() if ASR_SEGMENTATION == "pause" else REFINE_ASR_DEFAULT
    qwen_reason = None
    if pref in ("qwen06", "qwen17"):
        import qwen_worker
        qwen_reason = qwen_worker.check_available(pref)
    engine, note = resolve_refine_engine(pref, None if lang_changed else whisper_live, qwen_reason)
    if lang_changed and pref == "whisper":
        note = f"高精度稿指定的語系 ({asr_lang}) 跟錄音時 ({rec_lang}) 不同，Whisper 即時稿文字不能用，改用 SenseVoice"
    if lang_changed and engine == "sensevoice" and refine_combo_problem("sensevoice", asr_lang):
        # P145 b (P222 D-1／D-2)：設定時才擋 (POST /api/config/refine_asr) 不夠 — 部署前已存的組合、或存的是 Qwen3-ASR 但之後不能用，
        # 都會落到「SenseVoice＋它不支援的語系」→ 亂碼。這時高精度稿語系改回錄音時的 (同提案 a 沒有 Qwen 時的退路)。
        note = f"SenseVoice 不支援高精度稿指定的語系 ({asr_lang})，改回錄音時的語系 ({rec_lang})"
        asr_lang, lang_changed = rec_lang, False
        live, whisper_live = live_orig, whisper_live_orig
        engine, note2 = resolve_refine_engine(pref, whisper_live, qwen_reason)
        if note2:   # 12-22 Mac P235 R9：改回語系後重選引擎的說明 (例：Whisper 即時稿是別的語系、改用 SenseVoice) 原本被丟掉
            note = f"{note}；{note2}"
        out["asr_language"] = asr_lang
    live_eng = "" if lang_changed else live_text_engine(whisper_live)
    live_name = {"qwen06": "Qwen3-ASR-0.6B", "qwen17": "Qwen3-ASR-1.7B", "whisper": "Hailo Whisper"}.get(live_eng, "Hailo Whisper")
    out["asr_engine"] = engine
    out["asr_engine_pref"] = pref
    # 選定引擎沒有逐字時間：SenseVoice 認得的語系借它的逐字時間，其他語系字平均分在切片裡
    alt_timing = ("逐字時間借 SenseVoice" if asr_lang in ("", "auto", "zh", "yue", "en", "ja", "ko")
                  else "沒有逐字時間（SenseVoice 不支援這個語系），字平均分在切片裡")
    if engine in ("qwen06", "qwen17"):
        import qwen_worker
        reuse = "沿用即時稿文字" if live_eng == engine else "從母帶重新辨識"
        out["asr"] = f"{qwen_worker.label(engine, live=False)}，{reuse}；{alt_timing}"
        out["engine"] = f"{qwen_worker.NAMES[engine]} + CAM++（CPU）"
    elif engine == "whisper":
        out["asr"] = f"Hailo Whisper 即時稿文字；{alt_timing}"
        out["engine"] = "Hailo Whisper 即時稿 + CAM++"
    elif asr_lang in ("zh", "yue", "en", "ja", "ko"):
        out["asr"] = out["asr"].replace(f"語言 {ASR_LANGUAGE}", f"語言 {asr_lang}")
    elif asr_lang != "auto":
        out["asr"] = f"{live_name} 即時稿文字（語音語系 {asr_lang}，SenseVoice 不支援）；時間與分句用 SenseVoice"
    if note:
        out["asr"] = f"{out['asr']}（{note}）"
        out["asr_engine_note"] = note
    if lang_changed:
        out["asr"] = f"{out['asr']}（語系另外指定 {asr_lang}，錄音時 {rec_lang}：從母帶重新辨識）"
    sentences = transcribe(samples, should_stop, lambda f: report("asr", f), live_slices=live, stats=asr_stats,
                           whisper_live=None if lang_changed and engine != "sensevoice" else whisper_live,
                           language=asr_lang, engine=engine)
    out["asr_s"] = round(time.time() - t0, 1)
    out["asr_reused_slices"] = asr_stats.get("reused_slices", 0)
    out["asr_decoded_slices"] = asr_stats.get("decoded_slices")
    if sentences is None:
        out.update(stopped=True, phase="asr", transcript="", speakers=0, sentences=[])
        return out
    if asr_lang not in ("ja", "ko"):
        for s in sentences:
            s.text = to_taiwan_traditional(s.text)
    yue_fix_sentences(sentences, asr_lang)
    if on_partial is not None:
        text, _ = format_transcript(sentences)
        on_partial({**out, "phase": "diarize", "transcript": text, "speakers": 0,
                    "sentences": [_public(s) for s in sentences]})

    t1 = time.time()
    if DIARIZE_METHOD == "pyannote":
        turns = diarize(samples, should_stop, lambda f: report("diarize", f))
        done = turns is not None
        if done:
            assign_speakers(sentences, turns)
    else:
        done = diarize_sentences(samples, sentences, should_stop, lambda f: report("diarize", f))
    out["diarize_s"] = round(time.time() - t1, 1)
    yue_fix_sentences(sentences, asr_lang)   # 長段切開時從 token 重組文字 (split_by_windows)，要再換一次
    out["diarize_method"] = DIARIZE_METHOD
    if not done:
        # 分說話人被打斷：仍交出辨識結果（不分人）。
        for s in sentences:
            s.speaker = None
        text, _ = format_transcript(sentences)
        out.update(stopped=True, phase="diarize", transcript=text, speakers=0,
                   sentences=[_public(s) for s in sentences])
        return out

    text, speakers = format_transcript(sentences)
    out.update(transcript=text, speakers=speakers, sentences=[_public(s) for s in sentences])
    logger.info("[refine] %.0f s audio: asr %.1f s, diarize %.1f s, %d sentences, %d speakers",
                audio_s, out["asr_s"], out["diarize_s"], len(sentences), speakers)
    return out


async def run_in_subprocess(path: str, should_stop: StopFn = None,
                            on_progress: Optional[Callable[[str, float], None]] = None,
                            cmd: Optional[List[str]] = None,
                            env_overrides: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    """在子行程執行 refine()（見檔頭「執行方式」）。should_stop() 每秒檢查一次，成立就終止子行程，
    回傳 stopped=True 與已完成的部分（辨識完就有逐字稿，只是沒分人）。cmd 只給測試替換子行程用；
    env_overrides 加到子行程的環境變數（例如 PI5_SHERPA_THREADS）。"""
    argv = cmd or ["nice", "-n", str(CHILD_NICE), sys.executable, "-m", "refine_transcript", path]
    proc = await asyncio.create_subprocess_exec(
        *argv, cwd=os.path.dirname(os.path.abspath(__file__)),
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, limit=CHILD_LINE_LIMIT,
        env={**os.environ, **env_overrides} if env_overrides else None,
    )
    partial: Optional[Dict[str, Any]] = None
    result: Optional[Dict[str, Any]] = None
    error: Optional[str] = None
    stopped = False
    stderr_tail: "collections.deque[str]" = collections.deque(maxlen=20)

    async def read_stderr() -> None:
        async for line in proc.stderr:
            stderr_tail.append(line.decode("utf-8", "replace").rstrip())

    async def watch_stop() -> None:
        nonlocal stopped
        while proc.returncode is None:
            await asyncio.sleep(STOP_POLL_S)
            if should_stop is not None and should_stop() and proc.returncode is None:
                stopped = True
                logger.info("[refine] recording started, terminating child %d", proc.pid)
                try:
                    proc.terminate()
                    await asyncio.wait_for(proc.wait(), STOP_GRACE_S)
                except asyncio.TimeoutError:
                    proc.kill()
                except ProcessLookupError as _exc:
                    _log.debug("refine_transcript.py:1283 略過：%s", _exc)
                return

    err_task = asyncio.create_task(read_stderr())
    stop_task = asyncio.create_task(watch_stop())
    try:
        async for raw in proc.stdout:
            try:
                msg = json.loads(raw)
            except ValueError:
                logger.warning("[refine] unexpected child output: %r", raw[:200])
                continue
            if "progress" in msg and on_progress is not None:
                on_progress(*msg["progress"])
            elif "partial" in msg:
                partial = msg["partial"]
            elif "result" in msg:
                result = msg["result"]
            elif "error" in msg:
                error = msg["error"]
        await proc.wait()
    finally:
        stop_task.cancel()
        if proc.returncode is None:  # 上層被取消：不留孤兒行程
            proc.kill()
            await proc.wait()
        await asyncio.gather(stop_task, err_task, return_exceptions=True)

    if stopped and result is not None and not error:
        # 子行程已交出完整結果、還在結束 (釋放模型) 時才開始錄音：推論已做完，交出結果，不要丟掉重跑
        # (S16：原本一律回傳 partial，4 小時會議要重跑約 20 分鐘)；returncode 是被 terminate 的，不看
        return result
    if stopped:
        out = dict(partial) if partial else {"engine": ENGINE_LABEL, **pipeline_labels(), "phase": "asr", "transcript": "",
                                              "speakers": 0, "sentences": []}
        out["stopped"] = True
        return out
    if error:
        raise RefineError(error)
    if result is None or proc.returncode != 0:
        detail = " | ".join(list(stderr_tail)[-3:])
        raise RefineError(f"處理程序異常結束（exit {proc.returncode}）：{detail}")
    return result


def _cli(argv: List[str]) -> int:
    """子行程入口：python3 -m refine_transcript <錄音檔>。stdout 每行一個 JSON：progress／partial／result／error。"""
    if len(argv) != 2:
        print("usage: python3 -m refine_transcript <audio file>", file=sys.stderr)
        return 2

    def emit(obj: Dict[str, Any]) -> None:
        sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
        sys.stdout.flush()

    try:
        result = refine(argv[1], on_progress=lambda phase, frac: emit({"progress": [phase, round(frac, 3)]}),
                        on_partial=lambda part: emit({"partial": part}))
    except RefineError as e:
        emit({"error": str(e)})
        return 1
    emit({"result": result})
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, stream=sys.stderr)
    sys.exit(_cli(sys.argv))
