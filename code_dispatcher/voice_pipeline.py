# f:\12_prj_raspi5\telegram_agent\voice_pipeline.py
"""
Bi-directional Voice Pipeline for Raspberry Pi 5:
- Speech-To-Text (STT): faster-whisper (ARM NEON int8) + ffmpeg audio preprocessing
- Text-To-Speech (TTS): edge-tts (Microsoft Neural Taiwan Traditional Chinese: 曉臻 / 雲哲)
"""

import os
import sys
import re
import asyncio
import subprocess
from collections import deque
from typing import Optional, Any, Callable, Dict, Union, List, Tuple
import numpy as np

from config import (
    WHISPER_MODEL_SIZE,
    WHISPER_DEVICE,
    WHISPER_COMPUTE_TYPE,
    DEFAULT_TTS_VOICE,
    DATA_DIR
)

# Global faster-whisper model cache (lazy-loaded to save RAM until first audio)
_whisper_model = None


def get_whisper_model():
    """Lazy load faster-whisper model into memory."""
    global _whisper_model
    if _whisper_model is None:
        try:
            from faster_whisper import WhisperModel
            print(f"[VoicePipeline] Initializing faster-whisper ({WHISPER_MODEL_SIZE}, {WHISPER_COMPUTE_TYPE})...")
            # 錄音結束後以全 4 核心極速轉錄，最大化發揮 Cortex-A76 效能
            _whisper_model = WhisperModel(
                WHISPER_MODEL_SIZE,
                device=WHISPER_DEVICE,
                compute_type=WHISPER_COMPUTE_TYPE,
                cpu_threads=4
            )
            print("[VoicePipeline] faster-whisper model loaded successfully (4 threads).")
        except Exception as e:
            print(f"[VoicePipeline] Error loading faster-whisper: {e}")
            _whisper_model = False
    return _whisper_model if _whisper_model is not False else None


# 網頁顯示用的 ASR 組合說明 (speech_to_text 的 info_out)。數值要跟實際呼叫一致：CPU 路徑的 VAD 參數只在這裡定義。
CPU_VAD_PARAMS = {"threshold": 0.30, "min_silence_duration_ms": 350, "speech_pad_ms": 150}
CPU_VAD_LABEL = "Silero VAD（faster-whisper vad_filter，門檻 0.30、最短靜音 350 ms）"
CPU_POST_LABEL = "OpenCC s2twp＋重複迴圈清理"
HAILO_POST_LABEL = "OpenCC s2twp＋規則修正 fix_meeting_terms（日期、職稱、人名…）＋解碼迴圈清理"


# 錄音的第一片切短 (2026-11-14)：原本要等緩衝滿 9.5 s 才切第一片，網頁「首字」約 10.5 s；第一片改在 5–7 s 內找停頓下刀。
# 3–5 s 試過不行：228 GS3 第一片只切到開場的「好。」(EMO_UNKNOWN)，被當底噪濾掉，第一段字反而到 14 s 才出來。
FIRST_SLICE_MAX_S = float(os.environ.get("PI5_FIRST_SLICE_MAX_S", "7.0"))


# 即時切片的 chunk_sec (slice_bounds 的參數)：一般 8 (片長 4–9.5 s)。
# Whisper-Medium 藍牙收音 (12-03)：Hailo HEF 一次只收 10 s，超過 7 s 的片在引擎裡再切兩半 (只在 40%–60% 找能量最低，
# 藍牙音訊常切在字中間：10 分「品質異常」重複、整句漏)。藍牙改成錄音時就切 3–7 s (record_audio_from_mic 的 chunk_sec_bt)：
# .228 實錄藍牙 10 分 S0 10.83 → 8.56%、尾端 4.6 → 2.1 s。數位直送 3–7 s 反而 5.04 → 5.39% (講得密的總結段 7 s 內找不到停頓，
# 切在話中間、片尾掉字)，所以只用在藍牙。
LIVE_CHUNK_SEC = 8.0
LIVE_CHUNK_SEC_MEDIUM = float(os.environ.get("PI5_LIVE_CHUNK_SEC_MEDIUM", "5.5"))


# 3–7 s 短切片只在中文驗證過 (12-03 實錄藍牙 10 分 10.83 → 8.56／7.96%)。同事 .229 英文、法文藍牙各 30 分
# WER/CER 比更新前差 3–5%；.228 藍牙 (GS3→耳麥) 同母帶重放：
#   英文 en_long  3–7 s CER 8.55／WER 9.37、4–9.5 s＋切兩半 8.61／8.54、4–9.5 s 不切 8.55／8.13；
#   法文 fr_short 3–7 s 8.57／13.89、4–9.5 s＋切兩半 6.39／12.50、4–9.5 s 不切 5.74／10.76。
# → 藍牙＋Whisper-Medium：中文 (zh／auto) 3–7 s；其他語系回到更新前 (0e9a841) 的 4–9.5 s、引擎不切兩半。數位／USB 不變。
LIVE_CHUNK_LANGS = ("zh", "auto")
# 12-11：藍牙＋日／韓／粵也 3–7 s。上面「其他語系 4–9.5 s 不切」只用英法驗過；.228 藍牙 (GS3→耳麥) 母帶重放 S0
#   日文 ja_short 3–7 s 9.85、4–9.5 s＋切兩半 10.62、4–9.5 s 不切 18.31；韓文 FLEURS (統一音量) 13.57／13.37／18.21；
#   粵語 FLEURS (統一音量，Whisper 用 zh 送) 20.13／23.68／21.58 (CER；pslice1211 小擾動成對比較見 tools/hailo550/README.md)。
# 12-13：藍牙＋阿拉伯文也 3–7 s (會議測資 ar_short 藍牙母帶，原音＋4 擾動：3–7 s 對 4–9.5 s 不切 WER 5／5 較好 -2.76 點、CER 5／5 -3.12 點 t≈-5.4)。
#   馬來文 ms_short 同法 WER +0.08 (較好 1、較差 2、平手 2)、CER 5／5 -0.76 → WER 沒變好，維持 4–9.5 s 不切。
LIVE_CHUNK_LANGS_BT = ("zh", "auto", "yue", "ja", "ko", "ar")


def live_chunk_sec(engine: str, whisper_model: str, language: str = "auto", langs: Tuple[str, ...] = LIVE_CHUNK_LANGS) -> float:
    """藍牙／USB 收音的切片長度 (chunk_sec_bt／chunk_sec_usb)：預期的即時引擎是 Hailo Whisper、模型是 Medium、語系在 langs
    (USB＝LIVE_CHUNK_LANGS_USB 中文、西文、英文；藍牙＝LIVE_CHUNK_LANGS_BT 中日韓粵阿) → LIVE_CHUNK_SEC_MEDIUM，其他 LIVE_CHUNK_SEC。"""
    if engine == "whisper" and "medium" in (whisper_model or "").lower() and (language or "auto") in langs:
        return LIVE_CHUNK_SEC_MEDIUM
    return LIVE_CHUNK_SEC


def live_chunk_sec_bt(expected: str, whisper_model: str, language: str = "auto", sv_on_bt: Optional[bool] = None,
                      sv_available: bool = True, qwen_available: bool = True) -> float:
    """藍牙收音的切片長度要看「藍牙收音時實際會用的引擎」(live_asr_engine 對 bluez 來源)，不是網頁選的引擎 (P143 #2／#12，12-10)：
    網頁選 SenseVoice／Qwen3-ASR 但這台用不了 (沒裝、PI5_LIVE_SV_ON_BT=0) 而改用 Whisper-Medium＋中文時，原本拿到 4–9.5 s＋切兩半
    (12-03 藍牙 10 分 S0 10.83%)，直接選 Whisper 的同一格是 3–7 s (8.56%)；切法照量測結果每格取最佳 (Andrew 12-10)。"""
    engine = live_asr_engine(expected, "bluez", sv_on_bt=LIVE_SV_ON_BT if sv_on_bt is None else sv_on_bt,
                             sv_available=sv_available, qwen_available=qwen_available)
    return live_chunk_sec(engine, whisper_model, language, LIVE_CHUNK_LANGS_BT)


# USB 收音 (12-11)：Whisper-Medium＋中文也用 3–7 s。.228 12-10 晚上 USB 麥克風 (GS3) 錄的三份 10 分中文母帶，同母帶離線重放 S0：
#   3–7 s 7.80／7.25／8.71%、4–9.5 s＋切兩半 (原本，同數位) 8.96／10.17／11.13%、4–9.5 s 不切 8.11／9.37／—。
# 只量過中文 → 一樣只給 LIVE_CHUNK_LANGS (zh／auto)；數位直送／檔案直送照舊 4–9.5 s。
# 12-13：USB＋西文也 3–7 s (GS3 麥克風錄 es_short 母帶，原音＋4 擾動：3–7 s 對 4–9.5 s＋切兩半 WER 5／5 較好 -1.51 點 t≈-4.5、
#   CER 5／5 -1.22；不切 1／5)。同一批 USB 母帶：韓 (3–7 s 平手 3／5)、日 (2／5) 維持 4–9.5 s＋切兩半；粵 4／5 但 1 場變差、補量中。
# 12-13 晚：USB＋英文也 3–7 s (GS3 麥克風錄 en_short 母帶，原音＋4 擾動：3–7 s 對 4–9.5 s 不切 (英文原本) WER 5／5 較好 -4.27 點、CER 5／5 -4.46；
#   4–9.5 s＋切兩半 +1.72)。藍牙英文不動 (12-03 en_long 不切較好)。USB 粵 (yue_short＋yue_talk 10 場 3–7 s 2 場變差) 維持。
LIVE_CHUNK_LANGS_USB = ("zh", "auto", "es", "en")
USB_SOURCE_PROBE = "alsa_input.usb"


def is_usb_source(node: Any) -> bool:
    """PipeWire 的 USB 收音節點 (alsa_input.usb-…)。"""
    s = str(node or "")
    return s.startswith("alsa_input.") and "usb" in s.lower()


def live_chunk_sec_usb(expected: str, whisper_model: str, language: str = "auto",
                       sv_available: bool = True, qwen_available: bool = True) -> float:
    """USB 收音的切片長度 (chunk_sec_usb)：和藍牙一樣看 USB 收音時實際會用的引擎 (選的引擎這台用不了會退回 Whisper)。"""
    engine = live_asr_engine(expected, USB_SOURCE_PROBE, sv_available=sv_available, qwen_available=qwen_available)
    return live_chunk_sec(engine, whisper_model, language, LIVE_CHUNK_LANGS_USB)


# 數位直送／檔案直送 (12-11)：Whisper-Medium＋韓文 3–7 s。FLEURS 韓文 40 句 (檔案)，原音＋4 種不改頻譜的小擾動 (音量 ×0.97／×1.01、
#   延遲 1／3 個樣本) 各重放一次 S0 CER：3–7 s 11.38／10.13／12.67／9.38／9.83%，4–9.5 s＋切兩半 (原本) 15.92／14.02／16.07／14.92／15.77%
#   (成對差 -4.66±1.07，5／5 場 3–7 s 較好)；差別幾乎都是長片整段漏掉。西文：FLEURS 西文 40 句 4 種擾動 3–7 s 8.13／8.97／8.76／10.53% WER
#   vs 15.64／17.21／9.91／12.83% (成對差 -4.80±3.59，4／4)，es_short 單場 4.47 vs 7.56。中文 10 分 5 場只有 2 場較好 (-0.26±0.53) → 照舊 4–9.5 s；
#   馬來／阿拉伯單場 3–7 s 較好但沒做擾動 → 照舊 (12-13 補擾動後都改 3–7 s，見下)。
# 12-12：數位／檔案＋粵語也 3–7 s (會議測資 yue_short 原音＋4 擾動 A 對 B 5／5 較好、平均 -2.81 點、t≈-11；yue_talk 見 CLAUDE.md 重點十一)
# 12-13：馬來文也 3–7 s (會議測資 ms_short 原音＋4 擾動 WER：3–7 s 對 4–9.5 s＋切兩半 5／5 較好、平均 -2.83 點、t≈-7.9；
#   4–9.5 s 不切 5／5 也比原本好 (-2.10) 但不如 3–7 s)。阿拉伯文也 3–7 s (ar_short 同樣 5 場：WER 5／5 -2.52 點、CER 5／5 -2.13 點 t≈-8.2；
#   4–9.5 s 不切 WER -1.14 但 CER 0／5 +2.73 → 不收)。
LIVE_CHUNK_LANGS_DIGITAL = ("ko", "es", "yue", "ms", "ar")
DIGITAL_SOURCE_PROBE = "ln_null_sink.monitor"


def live_chunk_sec_digital(expected: str, whisper_model: str, language: str = "auto",
                           sv_available: bool = True, qwen_available: bool = True) -> float:
    """藍牙、USB 以外 (數位直送、檔案直送) 的切片長度 (record_audio_from_mic 的 chunk_sec)：看實際會用的引擎，Whisper-Medium＋韓文／西文 3–7 s。"""
    engine = live_asr_engine(expected, DIGITAL_SOURCE_PROBE, sv_available=sv_available, qwen_available=qwen_available)
    return live_chunk_sec(engine, whisper_model, language, LIVE_CHUNK_LANGS_DIGITAL)


def live_split_override(source: str, engine: str, whisper_model: str, language: str = "auto") -> Optional[float]:
    """即時切片送 Hailo Whisper 時要不要切兩半：Medium＋藍牙收音＋不在 LIVE_CHUNK_LANGS_BT 的語系、或 Medium＋英文 (任何收音) → 0 (不切)；其他 None (引擎預設)。
    英文數位也不切 (12-04)：同母帶重放 en_long WER 6.75 → 6.20%、en_short 3.00 → 2.25% (CER 7.11／7.17、2.39／1.96)；
    FLEURS en 7–9.5 s 57 句 15.62 → 10.20%，切兩半會在切點前冒「thanks for watching」、前後半重複。
    法文數位照切 (切 3.99/9.38 vs 不切 7.33/11.81)，中文照切。"""
    if engine != "whisper" or "medium" not in (whisper_model or "").lower():
        return None
    lang = language or "auto"
    if lang == "en" or (str(source or "").startswith("bluez") and lang not in LIVE_CHUNK_LANGS_BT):
        return 0.0
    return None


def slice_window_bytes(max_s: float) -> int:
    """切片窗口的 bytes 數 (16 kHz、16-bit)：整數個樣本。P141c：原本 int(max_s * 32000)，設定值讓它是奇數時
    (PI5_FIRST_SLICE_MAX_S=7.0001 → 224003) np.frombuffer(…, "<i2") 丟 ValueError、切片迴圈停掉；原本是偶數的值結果相同。"""
    return int(max_s * 16000) * 2


def slice_bounds(chunk_sec: float, first: bool = False) -> Tuple[float, float]:
    """即時 STT 切片長度範圍 (秒)：在這個範圍內找能量最低處下刀 (Whisper 輸入窗口 10 s)。
    first=True：錄音的第一片，或前一片是靜音片 (live_slice_is_quiet)。"""
    lo, hi = max(3.0, chunk_sec - 4.0), min(chunk_sec + 1.5, 9.5)
    if first and FIRST_SLICE_MAX_S < hi:
        top = max(FIRST_SLICE_MAX_S, 3.0)
        return max(3.0, top - 2.0), top
    return lo, hi


# 能量快篩 (門檻、量測與說明見 audio_splice)：meeting_minutes 從這裡 import。
from audio_splice import LIVE_SKIP_PEAK, LIVE_SKIP_RMS, live_slice_is_quiet, pcm16_is_quiet  # noqa: E402,F401


def to_taiwan_traditional(text: str) -> str:
    """轉台灣繁體：與 summary_utils.to_taiwan_traditional 同一份實作（OpenCC s2twp＋台灣用字修正），
    即時逐字稿（Hailo Whisper）與高精度逐字稿（SenseVoice）用字一致。"""
    from summary_utils import to_taiwan_traditional as _to_tw

    return _to_tw(text) if text else ""


def is_silence_or_empty_audio(wav_path: str, rms_threshold: int = 80) -> bool:
    """
    Check if a WAV file contains only silence or background static.
    Uses struct to calculate RMS, compatible with Python 3.13 (no audioop dependency).
    """
    try:
        import wave
        import struct
        import math
        with wave.open(wav_path, "rb") as wf:
            n_frames = wf.getnframes()
            if n_frames == 0:
                return True
            frames = wf.readframes(n_frames)
            count = len(frames) // 2
            if count == 0:
                return True
            shorts = struct.unpack(f"<{count}h", frames)
            sum_sq = sum(s * s for s in shorts)
            rms = int(math.sqrt(sum_sq / count))
            if rms < rms_threshold:
                print(f"[VoicePipeline] Audio RMS too low ({rms} < {rms_threshold}), detected as silence.")
                return True
            return False
    except Exception as e:
        print(f"[VoicePipeline] Error in silence check: {e}")
        return False


def convert_oga_to_wav(input_oga_path: str, output_wav_path: str) -> bool:
    """
    Convert recorded voice to 16kHz mono PCM WAV for Whisper.
    Uses clean highpass filter to eliminate microphone DC offset and low-frequency rumble,
    avoiding harmful double-dynaudnorm distortion.
    """
    try:
        cmd = [
            "ffmpeg", "-y",
            "-i", input_oga_path,
            "-af", "highpass=f=75,lowpass=f=7600",
            "-ar", "16000",
            "-ac", "1",
            "-c:a", "pcm_s16le",
            output_wav_path
        ]
        res = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=15)
        if res.returncode == 0 and os.path.exists(output_wav_path) and os.path.getsize(output_wav_path) > 100:
            return True

        # Fallback attempt: Plain PCM conversion
        cmd_fallback = [
            "ffmpeg", "-y",
            "-i", input_oga_path,
            "-ar", "16000",
            "-ac", "1",
            "-c:a", "pcm_s16le",
            output_wav_path
        ]
        res_fb = subprocess.run(cmd_fallback, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15)
        return res_fb.returncode == 0 and os.path.exists(output_wav_path) and os.path.getsize(output_wav_path) > 100
    except Exception as e:
        print(f"[VoicePipeline] ffmpeg conversion failed: {e}")
        return False


def collapse_phrase_loops(text: str) -> str:
    """連續重複 3 次以上、長度 2~30 的片語 (可用逗號、頓號、空白分隔) 壓成一次。
    單一中文字後接逗號／頓號的連續重複 (「的，的，的，的」) 同一字 4 次以上也壓成一次。"""
    # 單字 + 逗號／頓號：只在有標點時才壓 (「好好好」「對對對」是口語疊字，不動)
    text = re.sub(r"([一-鿿])([，,、])(?:\1\2){3,}", r"\1\2", text)
    # 針對包含逗號、頓號、空白或無標點的連續重複片語進行壓縮 (短語長度 2~30)
    for _ in range(3):
        def repl(match):
            phrase = match.group(1)
            sep = match.group(2)
            return phrase + (sep if sep else "")
        text = re.sub(r'([^\s，,。！？!?]{2,30})([，,、\s]?)(?:\1\2){2,}', repl, text)
    return text


def clean_hallucination_repetitions(text: str) -> str:
    """
    抑制 Whisper 偶發之自回歸解碼重複迴圈 (Hallucination Repetition Loops)。
    例如: '在這裡,我們會在這裡,我們會在這裡,...我們' -> '在這裡,我們會在這裡'
    保留自然口語疊字 (如 '看看'、'好好')，只過濾重複 2 次以上的長度 >= 2 片語。
    """
    if not text:
        return text

    text = collapse_phrase_loops(text)

    # 清理結尾殘缺的重複片段（例如最後被 token limit 截斷剩下的殘字，如 "，我們"）
    m = re.search(r'([^\s，,。！？!?]{2,20})[，,、\s]*([^\s，,。！？!?]{1,10})$', text)
    if m:
        full_word, tail = m.group(1), m.group(2)
        if full_word.startswith(tail) and len(tail) < len(full_word):
            text = text[:-len(tail)].rstrip("，,、 ")

    return text.strip()


_WORD_LOOP_RE = re.compile(r"((?:[A-Za-z']+[\s,]+){2,6}?)\1{2,}")     # 2~6 個字的片語連續 3 次 (「yes yes yes」不算)
_LETTER_RUN_RE = re.compile(r"([A-Za-z])\1{3,}", re.IGNORECASE)
# 2~10 個詞 (任何文字，以空白分隔，可帶句號) 的片語連續 3 次以上：只留一次。collapse_phrase_loops 的片語不能含空白，
# _WORD_LOOP_RE 不認句號且只用在整段丟掉：11-26 .229 馬來文 Issue「I have a lot of questions.」×3、阿拉伯文「و فيه شي」×4 都留在逐字稿
_MULTIWORD_LOOP_RE = re.compile(r"(?<!\S)((?:\S+\s+){1,9}?\S+)(?:\s+\1(?=\s|$)){2,}")
# 夾在中文之間、全小寫、4 個詞以上的英文片語 (沒有大寫詞或數字詞以外的專有名詞)：解碼幻覺，例如
# 「…，w to stop the time for 3 hours，…」(2026-11-09 3 分鐘 digital E2E 逐字稿)。中英夾雜的正常用法多半是單詞、
# 專有名詞或大寫句首 (ERP、Friday、Q3)，不會命中。推測 (未以真人逐字稿驗證)：真人說的全小寫英文長句也會被一併拿掉。
_CJK_ISLAND_EN_RE = re.compile(r"(?<=[一-鿿，,、。！？!?\s])"
                               r"[a-z][a-z']*(?:\s+[a-z0-9][a-z0-9']*){3,}"
                               r"[\s，,、。！？!?]*(?=[一-鿿]|$)")
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")


def clean_stt_segment(text: str) -> str:
    """Hailo NPU 每個切片的輸出清理 (2026-11-02)：原本只有 CPU 路徑會經過 clean_hallucination_repetitions()，
    NPU 路徑直接回傳。228 從 10-25 起 10929 個 NPU 切片中有 23 個帶著解碼迴圈進了逐字稿，例如：
    「…全面更新ZZZZZZZZZZZZ」「第21 第21 第21 第21…」「15-se-se-se-se」，以及安靜時的
    「I'm a little bit of a little bit of a little bit of…」。
    - 同一個英文字母連續 4 次以上 (不分大小寫) 整串刪掉 (正常語音不會出現)。
    - 中文／符號片語的重複迴圈：collapse_phrase_loops() 只留一次。不用 clean_hallucination_repetitions() 的
      「結尾殘字」規則：那是給 CPU 路徑 token 用盡時用的，套在切片上會把「五輪回測」砍成「五輪回」。
    - 沒有中文、而且是 2 個字以上的英文片語重複 3 次以上：整段當成幻覺丟掉。
    - 有中文時，夾在中文之間、全小寫、4 個詞以上的英文片語：拿掉 (_CJK_ISLAND_EN_RE)。"""
    if not text:
        return text
    if not _CJK_RE.search(text) and _WORD_LOOP_RE.search(text + " "):
        return ""
    text = _LETTER_RUN_RE.sub("", text)
    text = _MULTIWORD_LOOP_RE.sub(lambda m: m.group(1) if any(c.isalpha() for c in m.group(1)) else m.group(0), text)
    if _CJK_RE.search(text):
        text = re.sub(r"\s+(?=[，,、。！？!?])", "", _CJK_ISLAND_EN_RE.sub("", text))
    return collapse_phrase_loops(text).strip()


def join_bilingual_tokens(tokens: List[str]) -> str:
    """智慧拼接中英文語音片段，若相鄰皆為拉丁字母/數字則自動保留標準空格，杜絕英文黏字"""
    res = ""
    for t in tokens:
        if not t:
            continue
        if not res:
            res = t
        elif res[-1].isalnum() and t[0].isalnum():
            res += " " + t
        else:
            res += t
    return res


import threading
_whisper_lock = threading.Lock()


def speech_to_text(
    audio_source: Union[str, np.ndarray, bytes],
    cancellation_event: Optional[Any] = None,
    start_sec: Optional[float] = None,
    end_sec: Optional[float] = None,
    on_segment_callback: Optional[Any] = None,
    language: Optional[str] = None,
    info_out: Optional[Dict[str, str]] = None,
    split_sec: Optional[float] = None
) -> Optional[str]:
    """
    Transcribe speech from an audio file, PCM bytes, or float32 PCM ndarray.
    split_sec: Hailo Whisper split override (None = engine default; 0 = never split). See live_split_override.
    info_out (optional dict) receives what this call actually used, for the web UI:
    "engine" (ASR engine/model), "vad" (speech gate), "post" (text post-processing).
    Supports 100% automatic language detection (language=None) preserving natural bilingual code-switching (Traditional Chinese & English verbatim).
    Optimized with 100% Zero-Disk I/O and RAM-based PCM streaming for Raspberry Pi 5:
    - Decodes audio directly into float32 16kHz PCM array in RAM.
    - Directly accepts in-memory numpy array for 0-latency live chunk streaming.
    - Zero temporary WAV files on physical storage (0 MicroSD wear).
    - Threading lock prevents CTranslate2 OpenMP deadlocks/spin-waits.
    - beam_size=1 (Greedy search) delivers 5x faster transcription with zero hallucination.
    - Supports cancellation_event checking and region trimming (start_sec, end_sec).
    - Supports real-time segment-by-segment streaming callback (on_segment_callback).
    """
    audio_np: Optional[np.ndarray] = None

    if isinstance(audio_source, str):
        if not os.path.exists(audio_source) or os.path.getsize(audio_source) == 0:
            print(f"[VoicePipeline] Audio file missing or empty: {audio_source}")
            return None

    # ---------------------------------------------------------
    # 🚀 Hailo-10H NPU (40 TOPS) 優先硬體加速探測 (支援 np.ndarray, bytes, str)
    # ---------------------------------------------------------
    if start_sec is None and end_sec is None:
        try:
            curr_dir = os.path.dirname(os.path.abspath(__file__))
            if curr_dir not in sys.path:
                sys.path.append(curr_dir)
            root_path = os.path.abspath(os.path.join(curr_dir, ".."))
            if root_path not in sys.path:
                sys.path.append(root_path)

            # 2026-10-27 方案 B：Hailo-10H Whisper 在獨立子行程 (stt_worker) 執行，同一次錄音共用一個引擎。
            # 舊版每段都在 uvicorn 行程內新建 VDevice + Speech2Text，HailoRT 推論期間不放 GIL → 網頁最長 18 s 無回應。
            from stt_worker import stt_worker
            h10_res = stt_worker.transcribe(audio_source, language=language, split_sec=split_sec)
            if h10_res is not None and "text" in h10_res:
                if info_out is not None:
                    info_out.update(engine=f"Hailo-10H {h10_res.get('model') or 'Whisper'}（NPU）",
                                    vad=h10_res.get("vad") or "",
                                    post=HAILO_POST_LABEL)
                    if h10_res.get("raw_text") is not None:   # 分階段 CER 用 (tools/e2e/stage_cer.py)
                        info_out["raw_text"] = h10_res["raw_text"]
                    if h10_res.get("quiet_boost_db") is not None:   # 小聲放大了幾 dB (P67：metrics 記片數與最大增益)
                        info_out["quiet_boost_db"] = h10_res["quiet_boost_db"]
                txt = h10_res.get("text", "")
                if txt:
                    print(f"[VoicePipeline] ⚡ Hailo-10H 轉錄完成: '{txt}' (耗時: {h10_res.get('inference_time_ms', 0)}ms)")
                    cleaned = clean_stt_segment(txt)
                    if cleaned != txt:
                        print(f"[VoicePipeline] 清掉解碼迴圈: '{txt}' → '{cleaned}'")
                    txt = cleaned
                return txt
        except Exception as h10_err:
            print(f"[VoicePipeline] Hailo-10H 轉錄探測異常，平滑降級: {h10_err}")

    if isinstance(audio_source, np.ndarray):
        audio_np = audio_source
    elif isinstance(audio_source, bytes):
        if len(audio_source) >= 2:
            audio_np = np.frombuffer(audio_source, dtype=np.int16).astype(np.float32) / 32768.0
    elif isinstance(audio_source, str):

        # ---------------------------------------------------------
        # 🚀 AI HAT+ (Hailo-8 NPU 26 TOPS) 硬體加速與自動探測切換
        # ---------------------------------------------------------
        if start_sec is None and end_sec is None:
            try:
                hailo_adapter_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "AI_HAT_plus"))
                if os.path.exists(hailo_adapter_path) and hailo_adapter_path not in sys.path:
                    sys.path.append(hailo_adapter_path)
                
                from hailo_engine.device_manager import is_hailo_available, HailoDeviceManager
                if is_hailo_available():
                    dev_info = HailoDeviceManager().get_info()
                    arch = str(dev_info.get("arch", "")).upper()
                    # Hailo-10H 專職負責 LLM，不載入不相容的 Hailo-8 Whisper HEF
                    if "HAILO10" not in arch:
                        from hailo_engine.whisper_adapter import get_whisper_engine
                        engine = get_whisper_engine(auto_detect=True, model_size="base")
                        if "Hailo" in engine.get_engine_type() and getattr(engine, "has_full_npu_pipeline", False):
                            print("[VoicePipeline] ⚡ 探測到 AI NPU！啟動硬體加速聽寫...")
                            res = engine.transcribe(
                                audio_source,
                                language=language or "zh",
                                cancellation_event=cancellation_event,
                                on_segment_callback=on_segment_callback
                            )
                            if res and res.get("text"):
                                if info_out is not None:
                                    info_out.update(engine="Hailo-8 Whisper-base（NPU）", vad="", post="OpenCC s2twp")
                                text = to_taiwan_traditional(res["text"])
                                print(f"[VoicePipeline] ⚡ AI NPU 轉錄完成: '{text}' (耗時: {res.get('duration_sec', 0):.2f}s, RTF: {res.get('rtf', 0):.2f})")
                                return text
            except Exception as hailo_err:
                print(f"[VoicePipeline] AI NPU 轉錄異常，自動平滑降級至 CPU: {hailo_err}")

        try:
            from voice_memory import audio_to_pcm_array
            audio_np = audio_to_pcm_array(audio_source)
        except Exception as e:
            print(f"[VoicePipeline] Failed in-memory decoding: {e}")
            audio_np = None

    if audio_np is None or len(audio_np) < 8000:
        print("[VoicePipeline] Audio PCM decode failed or too short (<0.5s)")
        return None

    # 局部區間裁切 (Audio Region Trimming)
    if start_sec is not None or end_sec is not None:
        total_sec = len(audio_np) / 16000.0
        s_sec = max(0.0, float(start_sec or 0.0))
        e_sec = min(total_sec, float(end_sec or total_sec))
        if e_sec > s_sec:
            s_idx = int(s_sec * 16000)
            e_idx = int(e_sec * 16000)
            audio_np = audio_np[s_idx:e_idx]
            print(f"[VoicePipeline] Trimming audio for region: {s_sec:.2f}s - {e_sec:.2f}s (Samples: {len(audio_np)})")

    if len(audio_np) < 4000:
        print(f"[VoicePipeline] Trimmed audio too short (<0.25s): {len(audio_np)} samples")
        return None

    try:
        # Pre-check: In-memory silence check
        peak = float(np.max(np.abs(audio_np)))
        win_size = 16000
        has_voice_activity = peak >= 0.03
        if not has_voice_activity and len(audio_np) >= win_size:
            for i in range(0, len(audio_np) - win_size, win_size):
                if float(np.sqrt(np.mean(audio_np[i:i+win_size]**2))) >= 0.002:
                    has_voice_activity = True
                    break

        if not has_voice_activity:
            rms = float(np.sqrt(np.mean(audio_np**2)))
            print(f"[VoicePipeline] In-Memory Audio is absolute silence (Peak={peak:.4f}, RMS={rms:.4f}), skipping Whisper.")
            return None

        # Check cancellation before acquiring lock
        if cancellation_event and hasattr(cancellation_event, "is_set") and cancellation_event.is_set():
            print("[VoicePipeline] Transcription aborted before lock by cancellation token.")
            return None

        paragraphs = []
        current_para = []
        last_end = 0.0

        with _whisper_lock:
            # Check cancellation right after acquiring lock
            if cancellation_event and hasattr(cancellation_event, "is_set") and cancellation_event.is_set():
                print("[VoicePipeline] Transcription aborted after acquiring lock by cancellation token.")
                return None

            model = get_whisper_model()
            if model is None:
                print("[VoicePipeline] Whisper model unavailable.")
                return None

            try:
                # 依使用者指示加入 No Hallucination，消除 Whisper 幻覺補字與語言偏置
                if language == "en":
                    prompt = "No Hallucination. Clean verbatim English speech."
                elif language == "zh":
                    prompt = "No Hallucination. 繁體中文語音對話。"
                else:
                    # 原音自動語言識別：全英文無中文前綴干擾，杜絕停頓處被誘發中文幻覺
                    prompt = "No Hallucination. Verbatim speech transcription without hallucinated words."

                segments, info = model.transcribe(
                    audio_np,
                    beam_size=1,
                    best_of=1,
                    temperature=0.0,  # 嚴格貪婪解碼，杜絕 fallback 升溫產生的隨機補字
                    language=language,
                    initial_prompt=prompt,
                    condition_on_previous_text=False,
                    repetition_penalty=1.2,
                    no_repeat_ngram_size=3,
                    compression_ratio_threshold=2.2,
                    hallucination_silence_threshold=1.5,
                    vad_filter=True,
                    vad_parameters=dict(CPU_VAD_PARAMS)
                )
                if info_out is not None:
                    info_out.update(engine=f"faster-whisper {WHISPER_MODEL_SIZE} {WHISPER_COMPUTE_TYPE}（CPU，beam 1）",
                                    vad=CPU_VAD_LABEL, post=CPU_POST_LABEL)
                for seg in segments:
                    if cancellation_event and hasattr(cancellation_event, "is_set") and cancellation_event.is_set():
                        print("[VoicePipeline] Transcription cancelled mid-stream by token.")
                        return None

                    clean_seg_text = to_taiwan_traditional(seg.text.strip())
                    clean_seg_text = clean_hallucination_repetitions(clean_seg_text)

                    # 徹底過濾 Whisper 偶發將 prompt 原文當成逐字稿抄錄的狀況
                    for hp in ("No Hallucination", "no hallucination", "Verbatim speech transcription", "without hallucinated words", "Verbatim speech", "Clean verbatim"):
                        clean_seg_text = clean_seg_text.replace(hp, "").strip(" .,;:!?，。")

                    # 容許藍牙 mSBC 語音特有的底噪，只要 logprob > -3.2 且非純靜音即完整保留，杜絕截字少句
                    if clean_seg_text and seg.avg_logprob > -3.2 and (seg.no_speech_prob < 0.95 or seg.avg_logprob > -2.0):
                        start_t = getattr(seg, "start", 0.0)
                        end_t = getattr(seg, "end", 0.0)
                        pause_gap = start_t - last_end

                        # 更加細膩的停頓斷句分段 (適合手機閱讀)
                        should_break = False
                        curr_len = sum(len(x) for x in current_para)
                        if current_para:
                            if pause_gap >= 0.45:
                                should_break = True
                            elif pause_gap >= 0.25 and (curr_len >= 45 or any(current_para[-1].endswith(p) for p in ("。", "！", "？", "，", "…", "!", "?", "."))):
                                should_break = True
                            elif curr_len >= 75:
                                should_break = True

                        if should_break and current_para:
                            paragraphs.append(join_bilingual_tokens(current_para))
                            current_para = [clean_seg_text]
                        else:
                            current_para.append(clean_seg_text)

                        last_end = end_t

                        # ⚡ 逐段即時串流回呼
                        if on_segment_callback:
                            curr_prev = "\n\n".join(paragraphs + ([join_bilingual_tokens(current_para)] if current_para else []))
                            curr_prev = clean_hallucination_repetitions(curr_prev)
                            try:
                                on_segment_callback(curr_prev, clean_seg_text, False)
                            except Exception as _exc:
                                _log.debug("voice_pipeline.py:471 略過：%s", _exc)
                    else:
                        if clean_seg_text:
                            print(f"[VoicePipeline] Filtered hallucination/noise: '{seg.text}' (no_speech_prob={seg.no_speech_prob:.2f}, logprob={seg.avg_logprob:.2f})")
            except Exception as vad_err:
                print(f"[VoicePipeline] Whisper transcribe exception: {vad_err}")

        if current_para:
            paragraphs.append(join_bilingual_tokens(current_para))

        text = "\n\n".join(paragraphs).strip()

        # Sanitize known Whisper hallucination substrings
        hallucinations = [
            "字幕by", "字幕提供", "請不吝點贊", "點贊訂閱", "謝謝大家", "轉載請註明",
            "感謝收看", "索兰娅", "點點欄目", "明鏡", "優質內容", "歡迎關注", "歡迎訂閱",
            "諾映", "詩雅桑", "MING PAO", "小靈通", "CANADA", "TORONTO",
            "No Hallucination", "no hallucination", "Verbatim speech transcription",
            "without hallucinated words", "Verbatim speech", "Clean verbatim"
        ]
        for h in hallucinations:
            text = text.replace(h, "")
        text = text.strip()

        # 杜絕自回歸重複迴圈 (Deduplicate hallucination repetition loops)
        text = clean_hallucination_repetitions(text)

        # Normalize to pure Taiwan Traditional Chinese
        if text:
            text = to_taiwan_traditional(text)
            print(f"[VoicePipeline] Zero-Disk Transcribed text: '{text}' (PCM samples: {len(audio_np)})")
            return text
        else:
            print(f"[VoicePipeline] Empty transcription. In-Memory PCM samples: {len(audio_np)}")
            return None

    except Exception as e:
        print(f"[VoicePipeline] Transcription failed: {e}")
        return None


async def text_to_speech_async(text: str, output_ogg_path: Optional[str] = None, voice: str = DEFAULT_TTS_VOICE) -> bool:
    """
    Synthesize text into natural voice with multi-tier fallback:
    Tier 1: gTTS (Google Translate Neural TTS - ultra stable, natural, zero DRM 403 blocks)
    Tier 2: edge-tts (Microsoft Neural Voice)
    Tier 3: espeak-ng (100% offline local speech synthesizer)
    Outputs audio compatible with PipeWire pw-play / web player.
    """
    if not text or not text.strip():
        return False
    if output_ogg_path is None:
        import uuid
        from voice_memory import get_in_memory_cache_dir   # RAM 磁碟 (零磁碟寫入)；原本的 TEMP_AUDIO_DIR 沒有定義
        output_ogg_path = os.path.join(get_in_memory_cache_dir(), f"tts_{uuid.uuid4().hex[:8]}.ogg")

    clean_text = text.strip()

    # Tier 1: 優先嘗試 gTTS (穩定自然，杜絕微軟 403 阻擋)
    try:
        from gtts import gTTS
        is_english = any(ord(c) < 128 and c.isalpha() for c in clean_text[:30]) and not any('\u4e00' <= c <= '\u9fff' for c in clean_text[:30])
        lang = "en" if is_english else "zh-tw"
        temp_mp3 = output_ogg_path + ".tmp.mp3"
        tts_obj = gTTS(text=clean_text, lang=lang)
        tts_obj.save(temp_mp3)

        if os.path.exists(temp_mp3) and os.path.getsize(temp_mp3) > 0:
            if output_ogg_path.endswith(".ogg") or output_ogg_path.endswith(".wav"):
                subprocess.run(
                    ["ffmpeg", "-y", "-i", temp_mp3, "-c:a", "libopus" if output_ogg_path.endswith(".ogg") else "pcm_s16le", output_ogg_path],
                    capture_output=True, timeout=10
                )
                try:
                    os.remove(temp_mp3)
                except Exception as _exc:
                    _log.debug("voice_pipeline.py:547 略過：%s", _exc)
            else:
                os.replace(temp_mp3, output_ogg_path)

            if os.path.exists(output_ogg_path) and os.path.getsize(output_ogg_path) > 0:
                print(f"[VoicePipeline] gTTS ({lang}) synthesis succeeded: {output_ogg_path}")
                return True
    except Exception as ge:
        print(f"[VoicePipeline] gTTS fallback attempt: {ge}")

    # Tier 2: 嘗試 edge-tts (微軟神經語音)
    try:
        import edge_tts
        communicate = edge_tts.Communicate(clean_text, voice)
        await communicate.save(output_ogg_path)
        if os.path.exists(output_ogg_path) and os.path.getsize(output_ogg_path) > 0:
            print(f"[VoicePipeline] edge-tts synthesis succeeded: {output_ogg_path}")
            return True
    except Exception as e:
        print(f"[VoicePipeline] edge-tts synthesis failed: {e}")

    # Tier 3: 終極本地離線保底: espeak-ng
    try:
        is_english = not any('\u4e00' <= c <= '\u9fff' for c in clean_text[:30])
        voice_opt = "en" if is_english else "cmn"
        temp_wav = output_ogg_path + ".tmp.wav"
        res = subprocess.run(
            ["espeak-ng", "-v", voice_opt, "-w", temp_wav, clean_text[:500]],
            capture_output=True, timeout=10
        )
        if res.returncode == 0 and os.path.exists(temp_wav) and os.path.getsize(temp_wav) > 0:
            if output_ogg_path.endswith(".ogg"):
                subprocess.run(
                    ["ffmpeg", "-y", "-i", temp_wav, "-c:a", "libopus", output_ogg_path],
                    capture_output=True, timeout=10
                )
                try:
                    os.remove(temp_wav)
                except Exception as _exc:
                    _log.debug("voice_pipeline.py:586 略過：%s", _exc)
            else:
                os.replace(temp_wav, output_ogg_path)

            if os.path.exists(output_ogg_path) and os.path.getsize(output_ogg_path) > 0:
                print(f"[VoicePipeline] espeak-ng offline synthesis succeeded: {output_ogg_path}")
                return True
    except Exception as ee:
        print(f"[VoicePipeline] espeak-ng synthesis failed: {ee}")

    return False


def text_to_speech(text: str, output_ogg_path: str, voice: str = DEFAULT_TTS_VOICE) -> bool:
    """Synchronous wrapper for text_to_speech_async."""
    try:
        return asyncio.run(text_to_speech_async(text, output_ogg_path, voice))
    except Exception as e:
        print(f"[VoicePipeline] Synchronous TTS failed: {e}")
        return False


def _ensure_process_affinities():
    """Background helper to renice and taskset pipewire/bluetooth processes without blocking event loop."""
    try:
        subprocess.run(
            "sudo renice -n -18 -p $(pgrep -d, -x 'bluetoothd|pipewire|wireplumber') 2>/dev/null; "
            "for p in $(pgrep -x 'bluetoothd|pipewire|wireplumber'); do sudo taskset -apc 0,1 $p 2>/dev/null; done",
            shell=True,
            timeout=2
        )
    except Exception as _exc:
        _log.debug("voice_pipeline.py:618 略過：%s", _exc)


async def _wait_for_live_audio(source_node: str, attempts: int = 4, probe_sec: float = 0.6) -> bool:
    """
    Probe the PipeWire source until it delivers non-zero PCM (SCO link established).
    Returns True when live audio was observed; False after all attempts (caller still records).
    """
    for i in range(1, attempts + 1):
        try:
            proc = await asyncio.create_subprocess_exec(
                "ffmpeg", "-nostdin", "-v", "error",
                "-f", "pulse", "-i", source_node, "-t", str(probe_sec),
                "-f", "s16le", "-ac", "1", "-ar", "16000", "pipe:1",
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL
            )
            pcm, _ = await asyncio.wait_for(proc.communicate(), timeout=probe_sec + 3.0)
        except (asyncio.TimeoutError, OSError) as e:
            print(f"[VoicePipeline] SCO probe {i}/{attempts} failed: {e}")
            pcm = b""
        if pcm and any(b != 0 for b in pcm):
            if i > 1:
                print(f"[VoicePipeline] SCO link live after {i} probes.")
            return True
        print(f"[VoicePipeline] SCO probe {i}/{attempts}: source '{source_node}' silent, retrying...")
        await asyncio.sleep(1.0)
    print(f"[VoicePipeline] ⚠️ source '{source_node}' still silent after {attempts} probes; recording anyway.")
    return False


class NoMicrophoneError(RuntimeError):
    """PipeWire 沒有任何可錄音的來源 (藍牙耳麥未連線／已關機，也沒有其他麥克風)。"""


# 錄音麥克風偏好 (2026-11-11 接 USB 音效卡 GS3)：bluetooth = 藍牙耳麥優先 (原行為)；usb = USB 麥克風優先。
# 偏好的那種不在時改用另一種；兩種都沒有才走 default／NoMicrophoneError。存檔，重啟後保留。
MIC_PREFERENCES = ("bluetooth", "usb")
MIC_PREF_PATH = os.path.join(DATA_DIR, "mic_preference.json")


def load_mic_preference() -> str:
    try:
        import json
        with open(MIC_PREF_PATH, encoding="utf-8") as f:
            pref = json.load(f).get("prefer", "bluetooth")
    except FileNotFoundError:
        return "bluetooth"
    except (OSError, ValueError, AttributeError) as e:
        print(f"[VoicePipeline] mic preference unreadable ({e}); using bluetooth")
        return "bluetooth"
    return pref if pref in MIC_PREFERENCES else "bluetooth"


def save_mic_preference(pref: str) -> str:
    if pref not in MIC_PREFERENCES:
        raise ValueError(f"prefer 必須是 {'/'.join(MIC_PREFERENCES)}")
    import json
    os.makedirs(os.path.dirname(MIC_PREF_PATH), exist_ok=True)
    tmp = MIC_PREF_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"prefer": pref}, f)
    os.replace(tmp, MIC_PREF_PATH)
    return pref


# 錄音中的即時逐字稿引擎 (2026-11-13 使用者要求「錄音中也用 SenseVoice」)：whisper = Hailo-10H Whisper (NPU，CPU 零占用，原行為)；
# sensevoice = SenseVoice (sv_worker，CPU 2 執行緒綁 CPU 2、3)。存檔，重啟後保留；下一場錄音生效。
# 藍牙收音也可用 SenseVoice (CLAUDE.md 重點一「錄音中不跑 CPU 推論」的顧慮實測不成立)：11-13 GS3 喇叭→RichChipAN 耳麥 10 分，
# 即時 Whisper／SenseVoice：封包到達 100.0／99.9%、補靜音 0.0／0.1%（0.13／0.47 s）、錄音 CPU 2.6／5.5%、cer_num 0.1531／0.0166。
# PI5_LIVE_SV_ON_BT=0 讓藍牙收音時改回 Whisper。
# 12-07 Andrew：四種引擎都可選。qwen06／qwen17＝Qwen3-ASR-0.6B／1.7B (CPU，qwen_worker)。
LIVE_ASR_CHOICES = ("whisper", "sensevoice", "qwen06", "qwen17")
LIVE_ASR_NPU_ENGINES = frozenset({"whisper"})     # 即時稿會用到 NPU 的引擎 (輪流 NPU 模式錄音開始要先卸 LLM)
# 預設 SenseVoice（11-13 15:14 使用者決定；GS3 5／10／30 分、藍牙 10 分 cer_num 0.12–0.16 → 0.016–0.031）。
# 這台沒裝 sherpa-onnx 或模型時，錄音自動改用 Whisper（live_asr_engine 的 sv_available）。
LIVE_ASR_DEFAULT = "sensevoice"
LIVE_ASR_PATH = os.path.join(DATA_DIR, "live_asr.json")
# 12-18 P218 #3：和 repo 其他開關一樣認 0／0.0／false／off／no (原本只認 "0"，設 off 時藍牙照樣用 SenseVoice)
LIVE_SV_ON_BT = os.environ.get("PI5_LIVE_SV_ON_BT", "1").strip().lower() not in ("0", "0.0", "false", "off", "no")


def load_live_asr_preference() -> str:
    try:
        import json
        with open(LIVE_ASR_PATH, encoding="utf-8") as f:
            pref = json.load(f).get("engine", LIVE_ASR_DEFAULT)
    except FileNotFoundError:
        return LIVE_ASR_DEFAULT
    except (OSError, ValueError, AttributeError) as e:
        print(f"[VoicePipeline] live ASR preference unreadable ({e}); using {LIVE_ASR_DEFAULT}")
        return LIVE_ASR_DEFAULT
    return pref if pref in LIVE_ASR_CHOICES else LIVE_ASR_DEFAULT


def save_live_asr_preference(engine: str) -> str:
    if engine not in LIVE_ASR_CHOICES:
        raise ValueError(f"engine 必須是 {'/'.join(LIVE_ASR_CHOICES)}")
    import json
    os.makedirs(os.path.dirname(LIVE_ASR_PATH), exist_ok=True)
    tmp = LIVE_ASR_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"engine": engine}, f)
    os.replace(tmp, LIVE_ASR_PATH)
    return engine


def live_asr_engine(pref: str, source: str, sv_on_bt: bool = LIVE_SV_ON_BT, sv_available: bool = True,
                    qwen_available: bool = True) -> str:
    """這場錄音實際用的即時逐字稿引擎。source = 錄音的 PipeWire 節點；還不知道來源、這台不能用選的引擎
    (SenseVoice：sv_available；Qwen3-ASR：qwen_available)，或 SenseVoice＋藍牙 (bluez*) 且 sv_on_bt 關掉時用 whisper。"""
    if not source:
        return "whisper"
    if pref in ("qwen06", "qwen17"):
        return pref if qwen_available else "whisper"
    if pref != "sensevoice" or not sv_available:
        return "whisper"
    if source.startswith("bluez") and not sv_on_bt:
        return "whisper"
    return "sensevoice"


def live_uses_npu(engine: Optional[str]) -> bool:
    """即時稿引擎用不用 NPU：Hailo Whisper 用；SenseVoice、Qwen3-ASR 在 CPU 上跑。還沒決定 (None) 當作會用。"""
    return engine is None or engine in LIVE_ASR_NPU_ENGINES


def source_kind(source: str) -> str:
    """網頁進度標題用的收音來源：bluez* 藍牙耳麥、alsa_input.usb-* USB 麥克風 (含 GS3)，其他 (數位直送 null-sink 等) other。"""
    s = source or ""
    if s.startswith("bluez"):
        return "bluetooth"
    if s.startswith("alsa_input.usb"):
        return "usb"
    return "other"


# SenseVoice 底噪輸出過濾：規則與量測見 refine_transcript.sv_is_noise（高精度稿補 VAD 漏句時也用同一條）。
from refine_transcript import SV_NOISE_MAX_CHARS, sv_is_noise  # noqa: E402,F401
import logging
_log = logging.getLogger(__name__)


def _backfill_deferred_probes(lang_guard: Any, now: Optional[float] = None) -> int:
    """Whisper 載好前先跳過比對的片 (ForeignLangGuard.defer)：現在補比對 (照錄音順序)。結果只拿來投票、記 Whisper 文字給錄完的
    retro_foreign_segments 與高精度稿 (寫回那片的 sv_out，以及 meeting_minutes 掛在 sv_out["_rec"] 的切片紀錄)；已出的即時稿不改。
    回傳補了幾片。now：觸發片叫 Whisper 之前記的時間 (多記片的 TTL 用)。
    多記的片 (sv_lang_guard._is_extra) 要 extra_backfill_allowed() (補比對的片已有判外語的) 才補，不然丟掉不叫 Whisper (Mac P230 中1)。"""
    from sv_lang_guard import _is_extra, short_latin_garbage, whisper_verdict
    n = 0
    take = getattr(lang_guard, "take_pending", None)
    allowed = getattr(lang_guard, "extra_backfill_allowed", None)
    note = getattr(lang_guard, "note_backfill_verdict", None)
    items = (take(now) if now is not None else take()) if take is not None else []
    for item in items:
        if _is_extra(item) and not (allowed is not None and allowed()):
            keep_extra = getattr(lang_guard, "keep_dropped_extra", None)   # 候選 ⑮：不補的多記片只留音訊，錄完是外語會議才補
            if keep_extra is not None:
                keep_extra(item)
            continue
        probe = whisper_probe_npu(item["audio"])
        if probe is None:
            continue
        wtext = probe["text"]
        verdict = whisper_verdict(item["lang"], item["text"], wtext)
        if note is not None:
            note(verdict)
        if item.get("early"):
            # 12-21 Mac P228 低1：開頭標日／韓先記下的片，補比對判支援 (真的日／韓文) 時不投票、不留 Whisper 文字，
            # 和 8ddcef1 以前一樣 (不然日／韓文會議的支援票會稀釋後面一段外語，高精度稿一片都不換)；只有判外語才算數。
            if verdict != "foreign":
                if short_latin_garbage(item["lang"], item["text"], wtext):
                    # 12-22 提案：假名／諺文亂碼配短拉丁字 (判看不出來)：不投票，只留 Whisper 文字 (外語會議成立時錄完補換才用)
                    out = item.get("sv_out")
                    if out is not None:
                        out["wtext"] = wtext
                        rec = out.get("_rec")
                        if isinstance(rec, dict):
                            rec["wtext"] = wtext
                continue
        out = item.get("sv_out")
        if out is not None:
            out["wtext"] = wtext
            rec = out.get("_rec")
            if isinstance(rec, dict):
                rec["wtext"] = wtext
        lang_guard.decide(item["lang"], item["text"], wtext, item.get("t"))   # 票記那片當時的時間 (P221 #3)
        n += 1
    if n:
        print(f"[VoicePipeline] 外語比對：補比對 Whisper 載好前跳過的 {n} 片")
    return n


def backfill_overflow(lang_guard: Any, should_stop: Optional[Callable[[], bool]] = None) -> int:
    """錄完 (切片都轉完、插回之前) 補比對記片名額滿後只留音訊的日／韓片 (sv_lang_guard.ForeignLangGuard.keep_overflow)。
    這場錄完是外語會議 (foreign_mode) 才叫 Whisper；判外語的片把 Whisper 文字寫回 sv_out 與 meeting_minutes 掛的切片紀錄 (_rec)，
    之後 insert_foreign_gaps (底噪片) 與 retro_foreign_segments (有字的片) 照原規則插回／換字。不投票 (外語會議已成立，錄完不再改判)。
    不是外語會議 (日／韓文會議) → 丟掉、不叫 Whisper。回傳寫了 Whisper 文字的片數。"""
    take = getattr(lang_guard, "take_overflow", None)
    if take is None:
        return 0
    items = take()
    if not items or not lang_guard.foreign_mode():
        return 0
    in_window = getattr(lang_guard, "overflow_in_window", None)
    kept = len(items)
    if in_window is not None:   # P236 低2：留下後 EARLY_DEFER_TTL 內外語會議沒成立的片不補 (日／韓文會議結尾才出現外語)
        items = [it for it in items if in_window(it)]
    from sv_lang_guard import replace_ok
    n = 0
    for item in items:
        if should_stop is not None and should_stop():   # Mac P237 R6：補比對進行中取消 (to_thread 被取消後執行緒照跑) 就不再叫 Whisper
            print("[VoicePipeline] 外語會議：錄完補比對中取消，剩下的片不補")
            break
        try:
            probe = whisper_probe_npu(item["audio"])
        except Exception as e:   # noqa: BLE001 — 保險 (whisper_probe_npu 已接住呼叫 Whisper 的例外，P237 R4)；P236 低1：stt_worker 起子行程失敗 (OSError)、回傳解不開等不是 RuntimeError 的例外：這片略過，錄完收尾不能整場失敗
            _log.exception("外語會議：錄完補比對這片失敗，略過")   # P237 R3：留 traceback (程式錯誤也被接住時看得到)
            print(f"[VoicePipeline] 外語會議：錄完補比對這片失敗，略過：{e!r}")
            continue
        if probe is None:
            continue
        wtext = probe["text"]
        if not replace_ok(item["lang"], item["text"], wtext):   # 判外語，或假名／諺文亂碼配短拉丁字 (12-22 提案)
            continue
        out = item.get("sv_out")
        if out is not None:
            out["wtext"] = wtext
            rec = out.get("_rec")
            if isinstance(rec, dict):
                rec["wtext"] = wtext
        n += 1
    print(f"[VoicePipeline] 外語會議：錄完補比對記片名額外的 {len(items)} 片 (留下 {kept} 片)，{n} 片判外語")
    return n


def whisper_probe_npu(audio_np: np.ndarray) -> Optional[Dict[str, Any]]:
    """SenseVoice 不支援的語言比對用 (sv_lang_guard)：只走 Hailo Whisper (NPU，stt_worker，自動偵測語言)。
    NPU 不能用時回 None，不退到 CPU faster-whisper (錄音中不跑 CPU 推論，CLAUDE.md 重點一)。"""
    from stt_worker import stt_worker
    try:
        res = stt_worker.transcribe(audio_np, language=None)
    except RuntimeError as e:
        print(f"[VoicePipeline] 外語比對：Hailo Whisper 不能用，這片照用 SenseVoice：{e}")
        return None
    except Exception as e:   # noqa: BLE001 — Mac P237 R4：stt_worker 起子行程失敗 (OSError)、回傳解不開等也回 None，
        # 三個呼叫點 (觸發片、補比對記下的片、錄完補比對名額外的片) 一致：原本觸發片連 SenseVoice 的字都不出、已取出的記下片全丟
        _log.exception("外語比對：Hailo Whisper 呼叫失敗，這片照用 SenseVoice")
        print(f"[VoicePipeline] 外語比對：Hailo Whisper 呼叫失敗，這片照用 SenseVoice：{e!r}")
        return None
    if not isinstance(res, dict) or "text" not in res:
        return None
    return {**res, "text": clean_stt_segment(res.get("text") or "")}


LIVE_SKIP_LABEL = "略過（{who} 這片失敗，NPU 不能用；錄音中不改用 CPU 辨識）"   # 不寫「faster-whisper」：網頁 ASR 欄看到會以為又用了 Whisper-Small


def _live_npu_fallback(audio_np: np.ndarray, who: str, info_out: Optional[Dict[str, str]], language: str,
                       split_sec: Optional[float], source: str) -> str:
    """即時稿 SenseVoice／Qwen3-ASR 這片失敗：改用 Hailo Whisper (NPU)；NPU 不能用 (輪流模式 LLM 整場占著) 就這片不出字，
    不退到 CPU faster-whisper：錄音中不跑 CPU 推論 (CLAUDE.md 重點一；SenseVoice／Qwen3-ASR 是綁 CPU 2、3 的例外)。
    12-15 .229 阿拉伯文藍牙 30 分 (即時 qwen06、輪流模式) 有 8 片 Qwen3-ASR 失敗後退到 CPU faster-whisper small，
    網頁 ASR 欄出現「faster-whisper small」、逐字稿夾德文。"""
    from asr_language import whisper_language
    from stt_worker import stt_worker
    hef = os.path.basename(os.environ.get("PI5_WHISPER_HEF", ""))
    wh_lang = whisper_language(language, hef, usb=is_usb_source(source))
    # 12-18 P218 #1：呼叫端的 split_sec 是照 SenseVoice／Qwen 算的 (live_split_override 對非 Whisper 回 None)；
    # 沒給 (None) 時這片改用 Whisper，就照 Whisper 的規則再算一次 (英文、藍牙＋英法西馬來不切兩半，重點十一)；呼叫端給了值照用。
    if split_sec is None:
        split_sec = live_split_override(source, "whisper", hef, language)
    try:
        res = stt_worker.transcribe(audio_np, language=wh_lang or None, split_sec=split_sec)
    except RuntimeError as e:
        print(f"[VoicePipeline] {who} 失敗後 Hailo Whisper 也不能用，這片略過 (不退到 CPU)：{e}")
        res = None
    if not isinstance(res, dict) or "text" not in res:
        if info_out is not None:
            info_out.update(engine=LIVE_SKIP_LABEL.format(who=who), vad="", post="")
        return ""
    if info_out is not None:
        info_out.update(engine=f"Hailo-10H {res.get('model') or 'Whisper'}（NPU；{who} 這片失敗）",
                        vad=res.get("vad") or "", post=HAILO_POST_LABEL)
    return clean_stt_segment(res.get("text") or "")


def speech_to_text_live(audio_np: np.ndarray, engine: str, cancellation_event: Optional[Any] = None,
                        info_out: Optional[Dict[str, str]] = None,
                        sv_out: Optional[Dict[str, Any]] = None,
                        lang_guard: Optional[Any] = None, language: str = "auto", split_sec: Optional[float] = None,
                        source: str = "") -> Optional[str]:
    """錄音中的即時切片 (見 _speech_to_text_live)。source＝收音節點 (Whisper-Medium 的馬來文 USB 收音照舊用 id 解，見 asr_language)。語系是粵語時 (auto 時這片判成粵語，見 yue_colloquial.auto_reason)，
    繫詞「系」換回「係」(P172)；其他語系原樣回傳。sv_out 裡的原始結果不改 (高精度稿從原始輸出重做，最後一樣會換)。
    auto 時 SenseVoice 這片的語言標記 (sv_out 的 lang) 也算依據；改用 Whisper 文字的片、Qwen3-ASR、Whisper 沒有標記。"""
    from yue_colloquial import fix_for_language
    out: Dict[str, Any] = sv_out if sv_out is not None else {}
    text = _speech_to_text_live(audio_np, engine, cancellation_event, info_out=info_out, sv_out=out,
                                lang_guard=lang_guard, language=language, split_sec=split_sec, source=source)
    sv_lang = out.get("lang", "") if out.get("use") != "whisper" else ""   # 只有 SenseVoice 的結果有 lang
    return fix_for_language(text, language, sv_lang) if text else text


def _speech_to_text_live(audio_np: np.ndarray, engine: str, cancellation_event: Optional[Any] = None,
                         info_out: Optional[Dict[str, str]] = None,
                         sv_out: Optional[Dict[str, Any]] = None,
                         lang_guard: Optional[Any] = None, language: str = "auto", split_sec: Optional[float] = None,
                         source: str = "") -> Optional[str]:
    """錄音中的即時切片。engine = whisper → speech_to_text (Hailo Whisper，失敗退 CPU)；
    sensevoice → sv_worker，這段失敗就改用 Hailo Whisper，NPU 不能用就略過這片 (_live_npu_fallback；逐字稿區的 ASR 會列出各引擎幾段)；
    qwen06／qwen17 → qwen_worker (Qwen3-ASR，CPU)，這段失敗一樣 _live_npu_fallback；成功時 sv_out 填 {"qtext": 文字, "qraw": 模型原始輸出}。
    (12-15 起 SenseVoice／Qwen3-ASR 失敗不再走 speech_to_text：它在 NPU 不能用時會退到 CPU faster-whisper。)
    sv_out：SenseVoice 這段成功時填入 sv_worker 的原始結果 (tokens／timestamps／lang／emotion，底噪也照填)，給高精度逐字稿沿用；
    有用 Whisper 比對時另填 wtext (Whisper 文字)，改用 Whisper 時 use = "whisper"。
    lang_guard (sv_lang_guard.ForeignLangGuard，每場一個)：SenseVoice 不支援的語言改用 Hailo Whisper 的文字。
    language：語音語系設定 (asr_language，auto／zh／en／ja／ko／fr／es／pt／it／de／ms／ar)；不是 auto 時 SenseVoice／Whisper 固定這個語言。"""
    from asr_language import sv_language, whisper_language
    if engine in ("qwen06", "qwen17"):
        import qwen_worker
        try:
            res = qwen_worker.qwen_worker.transcribe(audio_np, engine, language)
        except RuntimeError as e:
            print(f"[VoicePipeline] Qwen3-ASR 即時切片失敗，這段改用 Hailo Whisper (只用 NPU)：{e}")
            return _live_npu_fallback(audio_np, "Qwen3-ASR", info_out, language, split_sec, source)
        else:
            text = res.get("text", "")
            if sv_out is not None:
                sv_out.update(qtext=text, qraw=res.get("raw_text", ""))
            if info_out is not None:
                info_out.update(engine=qwen_worker.label(engine), vad="", post=qwen_worker.LIVE_POST_LABEL)
            if text:
                print(f"[VoicePipeline] {qwen_worker.NAMES[engine]} 即時切片：'{text}' (耗時 {res.get('inference_time_ms', 0)} ms)")
            return text
    if engine == "sensevoice":
        from sv_worker import LIVE_POST_LABEL, live_label, sv_worker
        try:
            sv_lang = sv_language(language)
            res = sv_worker.transcribe(audio_np, language=sv_lang) if sv_lang != "auto" else sv_worker.transcribe(audio_np)
        except RuntimeError as e:
            print(f"[VoicePipeline] SenseVoice 即時切片失敗，這段改用 Hailo Whisper (只用 NPU)：{e}")
            return _live_npu_fallback(audio_np, "SenseVoice", info_out, language, split_sec, source)
        else:
            if sv_out is not None:
                sv_out.update(res)
            # 候選 ⑫：要不要先記下 (early)、名額外留音訊 (keep) 看的語言標記 (nospeech＋假名／諺文亂碼 → ja／ko)。
            # 其他呼叫照舊用 SenseVoice 原標記：should_probe 對 nospeech 與 ja 一樣回 False，zh_yue_skip／比對分支只在標 en／yue 時走到；
            # 先記下時存原標記也等價 (存下的標記只流進 whisper_verdict (只分 en) 與 short_latin_garbage (自己會換))。
            # import 放在 lang_guard 判斷裡 (Mac P253 低1)：語系固定 (沒有 guard) 的場次用不到，只換 voice_pipeline.py、
            # sv_lang_guard.py 還是舊版時不會每片 ImportError (原本整場即時稿空白)。部署時兩個檔仍要一起換。
            g_lang = res.get("lang", "")
            if lang_guard is not None:
                from sv_lang_guard import guard_lang
                g_lang = guard_lang(g_lang, res.get("raw_text", ""))
            defer = getattr(lang_guard, "defer", None)   # 只有 ForeignLangGuard 有 (測試的簡化 guard 沒有＝照原本當場比對)
            early = getattr(lang_guard, "wants_early_defer", None)
            # should_probe 有計數的副作用 (英文會議每 OK_PROBE_EVERY 片比對一次)，每片只呼叫一次
            probe_now = lang_guard is not None and lang_guard.should_probe(res.get("lang", ""))
            zh_yue_skip = getattr(lang_guard, "skip_mandarin_yue", None)   # 提案 ⑪ (測試的簡化 guard 沒有＝照原本)
            if probe_now and zh_yue_skip is not None and zh_yue_skip(res.get("lang", ""), res.get("raw_text", "")):
                probe_now = False   # 中文會議裡看起來是國語的 <|yue|> 片不比對 (Whisper 也是寫國語、判支援)
            if not probe_now and defer is not None and early is not None and early(g_lang):
                # 12-21：開頭標日／韓的片先記下來 (不叫 Whisper)，之後有要比對的片時一起補比對 (sv_lang_guard.EARLY_DEFER_LANGS)
                defer(audio_np, res.get("lang", ""), res.get("raw_text", ""), sv_out, early=True)
            elif probe_now \
                    and not (defer is not None and defer(audio_np, res.get("lang", ""), res.get("raw_text", ""), sv_out)):
                # 12-21 提案：先比對這片；不是判外語 (支援／看不出來／Whisper 不能用) 就丟掉多記的日／韓片 (drop_extra_early)，
                # 再補比對其餘記下的片 (投票順序照舊：補的片先投、這片最後投)；多記的片還要補比對過的片有判外語才補 (extra_backfill_allowed)
                t_trig = getattr(lang_guard, "now", None)
                t_trig = t_trig() if t_trig is not None else None   # P230 R3：TTL 用觸發片叫 Whisper 之前的時間
                probe = whisper_probe_npu(audio_np)
                trim = getattr(lang_guard, "drop_extra_early", None)
                if trim is not None:
                    trim(res.get("lang", ""), res.get("raw_text", ""), probe["text"] if probe is not None else None)
                _backfill_deferred_probes(lang_guard, t_trig)
                if probe is not None:
                    wtext = probe["text"]
                    if sv_out is not None:
                        sv_out["wtext"] = wtext
                    if lang_guard.decide(res.get("lang", ""), res.get("raw_text", ""), wtext) == "whisper":
                        if sv_out is not None:
                            sv_out["use"] = "whisper"
                        if info_out is not None:
                            info_out.update(engine=f"Hailo-10H {probe.get('model') or 'Whisper'}（NPU；SenseVoice 不支援的語言）",
                                            vad=probe.get("vad") or "", post=HAILO_POST_LABEL)
                        print(f"[VoicePipeline] SenseVoice 不支援的語言，改用 Whisper：'{res.get('text', '')}' → '{wtext}'")
                        return wtext
            elif not probe_now:
                # 12-22 提案：標日／韓但記片名額已滿的片只留音訊 (不叫 Whisper)，錄完是外語會議才補比對 (backfill_overflow)
                keep = getattr(lang_guard, "keep_overflow", None)
                if keep is not None:
                    keep(audio_np, g_lang, res.get("raw_text", ""), sv_out)
            if info_out is not None:
                info_out.update(engine=live_label(), vad="", post=LIVE_POST_LABEL)
            text = res.get("text", "")
            if text and sv_is_noise(text, res.get("lang", ""), res.get("emotion", "")):
                print(f"[VoicePipeline] SenseVoice 底噪輸出略過：'{text}' ({res.get('lang')} {res.get('emotion')})")
                return ""
            if text:
                print(f"[VoicePipeline] SenseVoice 即時切片：'{text}' (耗時 {res.get('inference_time_ms', 0)} ms)")
            return text
    wh_lang = whisper_language(language, os.path.basename(os.environ.get("PI5_WHISPER_HEF", "")),
                               usb=is_usb_source(source))   # Medium 的馬來文數位／藍牙用 ms 解 (12-14)
    if wh_lang:
        return speech_to_text(audio_np, cancellation_event, info_out=info_out, language=wh_lang, split_sec=split_sec)
    return speech_to_text(audio_np, cancellation_event, info_out=info_out)


def pick_usb_source(nodes: List[Dict[str, Any]]) -> Optional[str]:
    """第一個 USB 音效卡的錄音節點 (ALSA、device.bus=usb、media.class 恰為 Audio/Source)。"""
    for n in nodes:
        props = n.get("info", {}).get("props", {}) or {}
        if (props.get("media.class") == "Audio/Source" and props.get("device.api") == "alsa"
                and props.get("device.bus") == "usb" and props.get("node.name")):
            return props["node.name"]
    return None


def list_microphones(nodes: List[Dict[str, Any]]) -> List[Dict[str, str]]:
    """給前端顯示的麥克風清單：藍牙耳麥與 USB 麥克風 (不含 monitor／內部節點)。"""
    mics = []
    for n in nodes:
        props = n.get("info", {}).get("props", {}) or {}
        if props.get("media.class") != "Audio/Source" or not props.get("node.name"):
            continue
        name = props["node.name"]
        kind = "bluetooth" if name.startswith("bluez") else ("usb" if props.get("device.bus") == "usb" else None)
        if kind:
            mics.append({"kind": kind, "node": name, "name": props.get("node.description") or name})
    return mics


def describe_bt_codec(codec: str) -> str:
    """錄音用的藍牙 codec 寫進日誌時的說明。11-16 使用者決定藍牙一律走 mSBC (16 kHz 寬頻)；
    落到 CVSD 代表耳麥或設定沒有協商出 mSBC，收音只剩 8 kHz 窄頻，要讓人從日誌一眼看出來。"""
    name = (codec or "").strip()
    if name.lower() == "msbc":
        return "msbc (16 kHz 寬頻)"
    if name.lower() == "cvsd":
        return "cvsd (⚠️ 8 kHz 窄頻，沒有走 mSBC)"
    return name or "未知"


FORCED_FILE_PREFIX = "file:"


def forced_file_input(source_node: Any) -> Optional[str]:
    """🧪 E2E：/dev/shm/ln_force_source 寫「file:<音檔路徑>」時回傳路徑 (收音改成直接讀這個音檔)；其他來源回傳 None。"""
    s = str(source_node or "")
    return s[len(FORCED_FILE_PREFIX):] if s.startswith(FORCED_FILE_PREFIX) and len(s) > len(FORCED_FILE_PREFIX) else None


def capture_command(source_node: str, duration_sec: Any) -> List[str]:
    """收音用的 ffmpeg 指令：輸出 16 kHz 單聲道 s16le 到 stdout。
    測試用的「file:<路徑>」(2026-12-09)：ffmpeg -re 照實際速度直接讀音檔，不經 PipeWire。
    數位直送 (ffmpeg 播進 null sink、收它的 monitor) 每次播放與收音開始的時間差落在幾種固定對齊之一
    (16 kHz 音檔 → PipeWire 48 kHz、一個週期 2048 樣本 → 收 16 kHz)：同一種對齊收到的聲音逐樣本相同，不同種之間差不到
    一個 16 kHz 樣本，模型輸出卻不同 (.228 Whisper-Medium 同一個 10 分音檔四種對齊四種輸出：S0 CER 4.53–5.04%、S3 1.46–1.76%；同狀態連跑三場就三種)。
    直接讀檔每場逐樣本相同，分階段報告才分得出程式改動和量測起伏。"""
    head = ["taskset", "-c", "0,1", "nice", "-n", "-18", "ffmpeg", "-nostdin", "-y"]
    tail = ["-t", str(duration_sec), "-f", "s16le", "-ac", "1", "-ar", "16000", "pipe:1"]
    path = forced_file_input(source_node)
    if path:
        return head + ["-re", "-i", path] + tail
    return head + ["-thread_queue_size", "16384", "-f", "pulse", "-ar", "16000", "-ac", "1", "-i", source_node] + tail


def make_zero_splicer(source_node: Any) -> "Any":
    """收音用的 ZeroSplicer。測試讀檔 (file:) 不剪零段 (12-09)：ZeroSplicer 剪的是藍牙／PipeWire 插入的數位零，
    測試音檔自己的停頓可能是整段 0 (en_long 394 段、共 110 s)，剪掉等於把停頓拿掉；數位直送時停頓經過重取樣不是整段 0、不會被剪。"""
    from audio_splice import ZeroSplicer
    if forced_file_input(source_node):
        return ZeroSplicer(sr=16000, min_ms=1e9)        # 門檻大到永遠達不到：一段都不剪
    return ZeroSplicer(sr=16000)


async def ensure_bluetooth_recording_ready() -> str:
    """
    Ensure PipeWire/WirePlumber and Bluetooth process affinities are isolated to CPU 0,1.
    Verify and lock active Bluetooth headset profile to 16kHz mSBC / LE Audio wideband.
    Returns the exact hardware source node to record from.
    Never interrupts an already active headset source.
    """
    # 🧪 E2E 測試注入點：若 /dev/shm/ln_force_source 存在，直接錄製其指定的 PipeWire 節點
    # (例如 null sink 的 monitor)，供已知內容的測試音檔驅動完整流程。平常此檔不存在，行為不變。
    try:
        with open("/dev/shm/ln_force_source") as _f:
            _forced = _f.read().strip()
        if _forced:
            print(f"[VoicePipeline] 🧪 TEST MODE: recording from forced source '{_forced}'")
            return _forced
    except FileNotFoundError as _exc:
        _log.debug("voice_pipeline.py:850 略過：%s", _exc)
    except Exception as _e:
        print(f"[VoicePipeline] forced-source read error: {_e}")

    # 異步非阻塞在背景執行實時優先級提升與 CPU 綁定，杜絕阻塞主事件迴圈 (0 延遲啟動錄音)
    try:
        asyncio.create_task(asyncio.to_thread(_ensure_process_affinities))
    except Exception as _exc:
        _log.debug("voice_pipeline.py:858 略過：%s", _exc)

    target_source = "default"
    try:
        import json
        proc = await asyncio.create_subprocess_exec(
            "pw-dump",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL
        )
        stdout, _ = await proc.communicate()
        nodes = json.loads(stdout.decode("utf-8", errors="ignore"))

        if load_mic_preference() == "usb":
            usb_source = pick_usb_source(nodes)
            if usb_source:
                print(f"[VoicePipeline] 🎯 偏好 USB 麥克風：{usb_source}")
                return usb_source
            print("[VoicePipeline] 偏好 USB 麥克風但沒有找到，改用藍牙耳麥")

        bt_device_id = None

        # 1. 檢驗藍牙設備節點及其設定檔 (嚴格確保鎖定 16kHz mSBC 寬頻語音或 LE Audio)
        for n in nodes:
            props = n.get("info", {}).get("props", {})
            if props.get("device.api") == "bluez5" and n.get("type") == "PipeWire:Interface:Device":
                bt_device_id = n.get("id")
                params = n.get("info", {}).get("params", {})
                active_profiles = params.get("Profile", [])
                is_voice_profile_active = any(
                    p.get("name") in ("headset-head-unit", "bap-duplex", "bap-source", "hsp-hs")
                    for p in active_profiles
                )

                msbc_profile_index = None
                for ep in params.get("EnumProfile", []):
                    if ep.get("name") == "headset-head-unit":
                        msbc_profile_index = ep.get("index")
                        break

                # 僅在未啟用任何語音設定檔且明確支援 headset-head-unit 時切換 (杜絕 LE Audio 誤切斷線)
                if bt_device_id and not is_voice_profile_active and msbc_profile_index is not None:
                    print(f"[VoicePipeline] 將藍牙設備 {bt_device_id} 切換為 16kHz mSBC 模式 (Profile {msbc_profile_index})...")
                    set_prof = await asyncio.create_subprocess_exec(
                        "wpctl", "set-profile", str(bt_device_id), str(msbc_profile_index),
                        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL
                    )
                    await set_prof.communicate()
                    await asyncio.sleep(0.3)

                    # 重新獲取拓撲資訊
                    proc2 = await asyncio.create_subprocess_exec(
                        "pw-dump", stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL
                    )
                    stdout2, _ = await proc2.communicate()
                    nodes = json.loads(stdout2.decode("utf-8", errors="ignore"))
                break

        # 2. 尋找最佳藍牙 Source 節點 (優先鎖定原生寬頻硬體節點，杜絕虛擬 Loopback 濾波降頻)
        bt_source_node = None
        bt_source_id = None

        # 第一優先：尋找原生硬體 mSBC/LC3 SCO 節點 (bluez_input_internal)
        for n in nodes:
            props = n.get("info", {}).get("props", {})
            node_name = props.get("node.name", "")
            codec = props.get("api.bluez5.codec", "")
            if "bluez_input_internal" in node_name:
                bt_source_node = node_name
                bt_source_id = n.get("id")
                print(f"[VoicePipeline] 🎯 鎖定原生藍牙麥克風節點: {node_name} (ID: {bt_source_id}, Codec: {describe_bt_codec(codec)})")
                break

        # 第二優先：若無 internal 節點，則尋找一般藍牙 Source
        if not bt_source_node:
            for n in nodes:
                props = n.get("info", {}).get("props", {})
                media_class = props.get("media.class", "")
                node_name = props.get("node.name", "")
                if "Audio/Source" in media_class and "bluez" in node_name:
                    bt_source_node = node_name
                    bt_source_id = n.get("id")
                    codec = props.get("api.bluez5.codec", "")
                    print(f"[VoicePipeline] 🎯 鎖定藍牙 Source 節點: {node_name} (ID: {bt_source_id}, Codec: {describe_bt_codec(codec)})")
                    break

        if bt_source_node and bt_source_id:
            set_def = await asyncio.create_subprocess_exec(
                "wpctl", "set-default", str(bt_source_id),
                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL
            )
            await set_def.communicate()
            # SCO 鏈路要等第一個 client 連上節點才會建立；profile 剛切換或耳麥剛重連時，
            # ffmpeg 若立刻開錄會錄到整段數位靜音 (2026-10-22 實測)。先以短探測確認有活音訊。
            await _wait_for_live_audio(bt_source_node)
            return bt_source_node

        # 完全沒有藍牙耳麥時才改用 USB 麥克風；耳麥在但節點還沒出現 (profile 剛切換) 時維持下面的舊行為。
        usb_source = pick_usb_source(nodes) if bt_device_id is None else None
        if usb_source:
            print(f"[VoicePipeline] 🎯 沒有藍牙耳麥，改用 USB 麥克風：{usb_source}")
            return usb_source

        # 沒有連線中的藍牙耳麥，也沒有其他 Audio/Source 時，pulse 的 default 會落到 Dummy Output 的 monitor：
        # 錄下整段數位靜音，畫面卻顯示「正在進行耳麥錄音」(2026-10-29 228：耳麥 20:48 自動關機，
        # 21:30 的 30 分鐘自測錄了 4.5 分鐘靜音才發現)。這種情況直接報錯，讓使用者先開耳麥。
        # 耳麥有連線但 profile 剛切換、節點還沒出現時維持舊行為 (錄 default)。
        no_mic = bt_device_id is None and not any(
            "Audio/Source" in n.get("info", {}).get("props", {}).get("media.class", "") for n in nodes)
    except Exception as e:
        print(f"[VoicePipeline] Bluetooth readiness resolution error: {e}")
        no_mic = False   # 查不到拓撲時維持舊行為 (錄 default)

    if no_mic:
        print("[VoicePipeline] ❌ 找不到任何麥克風來源 (藍牙耳麥未連線？)")
        raise NoMicrophoneError("找不到麥克風：藍牙耳麥未連線或已關機，請開啟耳麥後再錄音")
    return target_source


def _start_smooth(path: str):
    """回放用的修平順版本 (2026-11-03 使用者要求可切換「修平順／原始」)；錄音結束後才在背景做。"""
    try:
        from audio_declick import start_smooth_job
        start_smooth_job(path)
    except Exception as e:
        print(f"[VoicePipeline] smooth playback job not started: {e}")


def _stop_smooth():
    try:
        from audio_declick import stop_smooth_job
        stop_smooth_job()
    except Exception as _exc:
        _log.debug("voice_pipeline.py:991 略過：%s", _exc)


async def record_audio_from_mic(
    duration_sec: int,
    output_path: str,
    vu_callback: Optional[Callable[[Dict[str, Any]], Any]] = None,
    cancellation_event: Optional[asyncio.Event] = None,
    on_proc_started: Optional[Callable[[Any], Any]] = None,
    pcm_chunk_callback: Optional[Callable[[bytes, bool], Any]] = None,
    chunk_sec: float = 5.0,
    finish_early_event: Optional[asyncio.Event] = None,
    stats_out: Optional[Dict[str, Any]] = None,
    chunk_sec_bt: Optional[float] = None,
    chunk_sec_usb: Optional[float] = None
) -> bool:
    """
    Record audio from Bluetooth headset mic using ffmpeg with explicit hardware source routing.
    A finished recording gets a declicked playback copy (*.smooth.ogg) in a background process (audio_declick).

    Two-process pipeline (2026-10-22):
      capture ffmpeg (PipeWire pulse -> raw 16 kHz s16le) -> Python ZeroSplicer -> encoder ffmpeg
      (highpass/lowpass + libopus master OGG); the same spliced PCM feeds VU and streaming STT slices.

    PipeWire 1.4.x bluez5 has no mSBC PLC: every mSBC decode failure underruns its decode buffer and
    it re-buffers by emitting whole graph cycles of digital silence (~40 ms blocks). Ground truth
    (btsnoop + libsbc) shows these blocks are inserted, not lost audio, so removing them before
    filtering/encoding restores continuous speech (see audio_splice.py).
    Supports cancellation_event token for immediate hardware abort and finish_early_event for graceful early wrap-up.

    stats_out (optional dict) receives link-quality numbers:
      - from the ZeroSplicer: `dropout_live` (percent of inserted silence over the last ~10 s) and, at the end,
        `captured_s`, `inserted_s`, `inserted_runs`, `dropout_pct`;
      - from the kernel SCO RX counter (bt_link_stats.ArrivalMeter): `arrival_live` / `arrival_pct`, the share
        of mSBC packets that actually arrived (None when unknown).
    Both are passive reads; no HCI command is issued while recording.
    """
    _stop_smooth()      # 錄音中不做運算：上一份的修平順背景工作若還沒完成就停掉
    from audio_splice import ZeroSplicer, pause_cut_index
    from bt_link_stats import ArrivalMeter, sco_rx_packets

    source_node = await ensure_bluetooth_recording_ready()
    # chunk_sec_bt／chunk_sec_usb：藍牙、USB 收音另用的切片長度 (Whisper-Medium＋中文 3–7 s，見 live_chunk_sec)；其他收音照 chunk_sec
    if chunk_sec_bt and str(source_node).startswith("bluez"):
        chunk_sec = chunk_sec_bt
    elif chunk_sec_usb and is_usb_source(source_node):
        chunk_sec = chunk_sec_usb
    if stats_out is not None:
        stats_out["chunk_sec"] = chunk_sec   # 和 source 同時設好，meeting_minutes 看到 source 時就有
        stats_out["source"] = source_node   # 即時逐字稿引擎依收音來源決定 (live_asr_engine)

    cap_cmd = capture_command(source_node, duration_sec)
    enc_cmd = [
        "ffmpeg", "-y",
        "-f", "s16le",
        "-ar", "16000",
        "-ac", "1",
        "-i", "pipe:0",
        "-af", "highpass=f=80,lowpass=f=7600",
        "-c:a", "libopus",
        "-b:a", "64k",
        output_path
    ]

    band_slices = [
        (4, 13),    # 80-250 Hz (Sub-bass & fundamental pitch)
        (13, 25),   # 250-500 Hz (Low-mid vowels)
        (25, 50),   # 500-1000 Hz (Mid resonance)
        (50, 100),  # 1000-2000 Hz (High-mid clarity)
        (100, 175), # 2000-3500 Hz (Consonants & presence)
        (175, 250), # 3500-5000 Hz (Sibilance & fricatives)
        (250, 325), # 5000-6500 Hz (High harmonics)
        (325, 380)  # 6500-7600 Hz (Brilliance & air)
    ]
    vu_frame_bytes = 1600  # 50ms @ 16kHz mono (800 samples * 2 bytes)
    # STT 切片改為「停頓處切點」：在 [min, max] 秒內找能量最低處下刀，避免切在句中 (Whisper 輸入窗口 10 s)
    slice_min_s, slice_max_s = slice_bounds(chunk_sec)
    first_min_s, first_max_s = slice_bounds(chunk_sec, first=True)
    first_slice_pending = True
    splicer = make_zero_splicer(source_node)
    # 只有藍牙來源才量 SCO 到達率 (USB 麥克風等不會有 SCO 封包，不能顯示成掉包 100%)
    arrival = ArrivalMeter(window_s=10.0, interval_s=1.0,
                           reader=sco_rx_packets if "bluez" in str(source_node) else (lambda: None))
    link_win = deque(maxlen=100)   # (原始樣本數, 已剪樣本數) 快照；每次讀取 ≤0.1 s → 約最近 10 s

    def _live_dropout() -> float:
        if len(link_win) < 2:
            return 0.0
        (i0, r0), (i1, r1) = link_win[0], link_win[-1]
        return round(100.0 * (r1 - r0) / (i1 - i0), 1) if i1 > i0 else 0.0

    chunk_buffer = bytearray()
    vu_buffer = bytearray()
    cap = None
    enc = None

    def _stop(proc, kill: bool = False):
        if proc and proc.returncode is None:
            try:
                proc.kill() if kill else proc.terminate()
            except Exception as _exc:
                _log.debug("voice_pipeline.py:1098 略過：%s", _exc)

    async def _deliver(clean: bytes):
        nonlocal chunk_buffer, first_slice_pending
        if not clean:
            return
        # 1) master OGG encoder
        if enc and enc.stdin and not enc.stdin.is_closing():
            try:
                enc.stdin.write(clean)
                await enc.stdin.drain()
            except (BrokenPipeError, ConnectionResetError) as pipe_err:
                print(f"[VoicePipeline] encoder pipe closed: {pipe_err}")
        # 2) streaming STT slices
        if pcm_chunk_callback:
            chunk_buffer.extend(clean)
            while True:
                lo_s, hi_s = (first_min_s, first_max_s) if first_slice_pending else (slice_min_s, slice_max_s)
                max_bytes = slice_window_bytes(hi_s)
                if len(chunk_buffer) < max_bytes:
                    break
                window = np.frombuffer(bytes(chunk_buffer[:max_bytes]), dtype="<i2")
                cut = pause_cut_index(window, 16000, lo_s, hi_s) * 2
                slice_data = bytes(chunk_buffer[:cut])
                chunk_buffer = chunk_buffer[cut:]
                # 剛切下的是靜音片 (會被能量快篩略過) → 下一片也用短切片，開始說話後首字較快 (2026-11-14)：
                # 開頭 2 分鐘靜音那份離線重切 (sim_slicer.py) 第一段語音切片 131.8 → 127.8 s；一般會議沒有靜音片，切法完全不變。
                first_slice_pending = pcm16_is_quiet(slice_data)
                try:
                    if asyncio.iscoroutinefunction(pcm_chunk_callback):
                        await pcm_chunk_callback(slice_data, False)
                    else:
                        pcm_chunk_callback(slice_data, False)
                except Exception as c_err:
                    print(f"[VoicePipeline] pcm_chunk_callback error: {c_err}")
        # 3) VU meter (50 ms frames)
        if vu_callback:
            vu_buffer.extend(clean)
            while len(vu_buffer) >= vu_frame_bytes:
                frame = bytes(vu_buffer[:vu_frame_bytes])
                del vu_buffer[:vu_frame_bytes]
                samples = np.frombuffer(frame, dtype="<i2").astype(np.float32) / 32768.0
                rms = float(np.sqrt(np.mean(samples ** 2)))
                peak = float(np.max(np.abs(samples)))
                db = float(20 * np.log10(max(1e-5, rms)))
                level_pct = min(100, int(rms * 280))
                fft_mag = np.abs(np.fft.rfft(samples))
                bands = []
                for s_start, s_end in band_slices:
                    b_val = float(np.mean(fft_mag[s_start:s_end])) if s_end <= len(fft_mag) else 0.0
                    bands.append(min(100, int(b_val * 65)))
                status_label = "active" if peak >= 0.03 else ("weak" if peak >= 0.01 else "silent")
                vu_payload = {
                    "rms": round(rms, 4),
                    "peak": round(peak, 4),
                    "db": round(db, 1),
                    "level_pct": level_pct,
                    "status": status_label,
                    "bands": bands,
                    "dropout_pct": _live_dropout(),
                    "arrival_pct": arrival.live_pct(),
                    "active": True
                }
                try:
                    if asyncio.iscoroutinefunction(vu_callback):
                        await vu_callback(vu_payload)
                    else:
                        vu_callback(vu_payload)
                except Exception as v_err:
                    print(f"[VoicePipeline] vu_callback error: {v_err}")

    try:
        cap = await asyncio.create_subprocess_exec(
            *cap_cmd,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL
        )
        enc = await asyncio.create_subprocess_exec(
            *enc_cmd,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL
        )

        if on_proc_started:
            try:
                on_proc_started(cap)
            except Exception as _exc:
                _log.debug("voice_pipeline.py:1187 略過：%s", _exc)

        stopping = False
        while True:
            if not stopping and cancellation_event and cancellation_event.is_set():
                print("[VoicePipeline] Microphone recording aborting due to cancellation event.")
                _stop(cap, kill=True)
                _stop(enc, kill=True)
                return False

            if not stopping and finish_early_event and finish_early_event.is_set():
                print("[VoicePipeline] Microphone recording finishing early upon user request.")
                _stop(cap)          # ffmpeg flushes its output on SIGTERM; keep draining until EOF
                stopping = True

            try:
                chunk = await asyncio.wait_for(cap.stdout.read(3200), timeout=0.25)
            except asyncio.TimeoutError:
                continue
            if not chunk:
                break
            clean = splicer.feed(chunk)
            link_win.append((splicer.in_samples, splicer.removed_samples))
            arrival.tick()
            if stats_out is not None:
                stats_out["dropout_live"] = _live_dropout()
                stats_out["arrival_live"] = arrival.live_pct()
            await _deliver(clean)

        await _deliver(splicer.flush())

        # 錄音退出後派發尾端剩餘音訊（>=0.5 秒）
        if pcm_chunk_callback and len(chunk_buffer) >= 16000:
            tail_data = bytes(chunk_buffer)
            chunk_buffer.clear()
            try:
                if asyncio.iscoroutinefunction(pcm_chunk_callback):
                    await pcm_chunk_callback(tail_data, True)
                else:
                    pcm_chunk_callback(tail_data, True)
            except Exception as c_err:
                print(f"[VoicePipeline] pcm_chunk_callback tail error: {c_err}")

        if splicer.runs:
            print(f"[VoicePipeline] 🩹 zero-splice: removed {splicer.runs} PipeWire-inserted silence runs "
                  f"({splicer.removed_ms / 1000:.2f}s, {splicer.dropout_pct:.1f}%) before encoding/STT")
        if stats_out is not None:
            stats_out.update({
                "captured_s": round(splicer.in_samples / 16000, 1),
                "inserted_s": round(splicer.removed_ms / 1000, 2),
                "inserted_runs": splicer.runs,
                "dropout_pct": round(splicer.dropout_pct, 1),
                "arrival_pct": arrival.total_pct(),
            })
        print(f"[VoicePipeline] 📶 SCO arrival {arrival.total_pct()}% of mSBC nominal "
              f"(inserted silence {splicer.dropout_pct:.1f}%)")

        # Finalize encoder (EOF on stdin -> ffmpeg writes OGG trailer)
        if enc.stdin and not enc.stdin.is_closing():
            enc.stdin.close()
        try:
            await asyncio.wait_for(enc.wait(), timeout=30)
        except asyncio.TimeoutError:
            print("[VoicePipeline] encoder did not finish in 30s, killing")
            _stop(enc, kill=True)
        try:
            await asyncio.wait_for(cap.wait(), timeout=5)
        except asyncio.TimeoutError:
            _stop(cap, kill=True)

        if cancellation_event and cancellation_event.is_set():
            return False

        if enc.returncode == 0 and os.path.exists(output_path) and os.path.getsize(output_path) > 500:
            _start_smooth(output_path)
            return True

        # Fallback to default if explicit node failed
        if source_node != "default" and not forced_file_input(source_node):   # 測試讀檔失敗不改錄預設麥克風
            fb_cmd = [
                "ffmpeg", "-y",
                "-thread_queue_size", "4096",
                "-f", "pulse",
                "-i", "default",
                "-t", str(duration_sec),
                "-af", "aresample=16000:async=1,highpass=f=80,lowpass=f=7600",
                "-c:a", "libopus",
                "-b:a", "64k",
                output_path
            ]
            fb_proc = await asyncio.create_subprocess_exec(
                *fb_cmd,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL
            )
            await fb_proc.communicate()
            return fb_proc.returncode == 0 and os.path.exists(output_path) and os.path.getsize(output_path) > 500

        return False
    except Exception as e:
        print(f"[VoicePipeline] Microphone recording failed: {e}")
        return False
    finally:
        # Covers asyncio task cancellation (CancelledError) and any early exit
        _stop(cap, kill=True)
        _stop(enc, kill=True)


_hailo_chunk_errors_seen: set = set()
_HAILO_CHUNK_ERRORS_MAX = 64


def _report_hailo_chunk_error(err: Exception) -> None:
    """transcribe_pcm_chunk 每個切片都會呼叫：同一種 Hailo 錯誤只印第一次，之後記 debug (不洗版 journal)。"""
    # 數字（位址、時間、計數）換成 #：同一類錯誤只佔一格（11-24 Mac N6）
    key = re.sub(r"\d+", "#", f"{type(err).__name__}: {err}")[:200]
    if key in _hailo_chunk_errors_seen:
        _log.debug("[VoicePipeline] Hailo Whisper 轉錄失敗 (重複)：%s", key)
        return
    if len(_hailo_chunk_errors_seen) >= _HAILO_CHUNK_ERRORS_MAX:   # 上限（11-24 Mac N4：錯誤字串帶變動內容時集合會一直長）
        _log.debug("[VoicePipeline] Hailo Whisper 轉錄失敗（去重表已滿）：%s", key)
        return
    _hailo_chunk_errors_seen.add(key)
    print(f"[VoicePipeline] Hailo Whisper 轉錄失敗，改用 CPU faster-whisper：{err}（同一錯誤之後不再印）")


def transcribe_pcm_chunk(pcm_bytes: bytes) -> Optional[str]:
    """
    Transcribe a 16kHz 16-bit mono PCM chunk using Hailo-8 AI NPU or faster-whisper.
    Used for concurrent streaming STT while recording is in progress.
    """
    if not pcm_bytes or len(pcm_bytes) < 8000:
        return None
    try:
        samples = np.frombuffer(pcm_bytes, dtype=np.int16).astype(np.float32) / 32768.0
        peak = float(np.max(np.abs(samples)))
        rms = float(np.sqrt(np.mean(samples ** 2)))
        # VAD 靜音與呼吸聲過濾
        if peak < 0.02 and rms < 0.0015:
            return None

        # 優先調用 AI NPU 引擎
        hailo_adapter_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "AI_HAT_plus"))
        if os.path.exists(hailo_adapter_path) and hailo_adapter_path not in sys.path:
            sys.path.append(hailo_adapter_path)
        try:
            from hailo_engine.device_manager import is_hailo_available
            if is_hailo_available():
                from hailo_engine.whisper_adapter import get_whisper_engine
                engine = get_whisper_engine(auto_detect=True, model_size="base")
                res = engine.transcribe(samples, language="zh")
                if res and res.get("text"):
                    return to_taiwan_traditional(res["text"]).strip()
        except Exception as hailo_err:
            _report_hailo_chunk_error(hailo_err)

        # 回退至 CPU faster-whisper (單執行緒/2執行緒避免爭搶)
        with _whisper_lock:
            model = get_whisper_model()
            if model:
                segments, _ = model.transcribe(
                    samples,
                    beam_size=1,
                    language="zh",
                    repetition_penalty=1.2,
                    no_repeat_ngram_size=3,
                    hallucination_silence_threshold=2.0,
                    vad_filter=True,
                    initial_prompt="繁體中文"
                )
                texts = [s.text.strip() for s in segments if s.text.strip()]
                if texts:
                    clean_res = clean_hallucination_repetitions("".join(texts))
                    return to_taiwan_traditional(clean_res).strip()
    except Exception as e:
        print(f"[VoicePipeline] transcribe_pcm_chunk error: {e}")
    return None



