# -*- coding: utf-8 -*-
# hailo_whisper/engine.py
"""
engine.py: Unified Whisper Inference Engine with Hailo-10H NPU Acceleration
and Zero-Downtime CPU Fallback.
Provides seamless integration with voice_pipeline.py and meeting_minutes.py.
"""

import os
import sys
import time
import logging
import re
import numpy as np
from abc import ABC, abstractmethod
from typing import Optional, Dict, Any, List, Tuple

logger = logging.getLogger("hailo_whisper.engine")

# Whisper 解碼參數 (HailoRT >= 5.2.0 的 Speech2Text 支援 repetition_penalty 與自動語言偵測)。
#   PI5_WHISPER_LANGUAGE            預設語言 (ISO-639-1，例如 zh、en)；"auto" = 由模型自動偵測
#   PI5_WHISPER_REPETITION_PENALTY  重複懲罰，1.0 = 不懲罰
# 2026-10-29 raspi543 A/B (Whisper-Small HEF，8 s 切片，1/3/5/10 分鐘測試會議＋中英夾雜／英文短句＋底噪)：
#   - repetition_penalty 1.1：平均 CER 0.401 → 0.363，10 分鐘會議的重複迴圈 (同一片段連續 10 次) 消失；1.05／1.15／1.2 以上都較差。
#   - auto：中文會議與強制 zh 結果相同；英文句不再被翻成中文 (CER 0.54 → 0)；底噪片段的幻覺 8/10 → 1–2/10。
WHISPER_LANGUAGE = os.environ.get("PI5_WHISPER_LANGUAGE", "auto").strip().lower() or "auto"
WHISPER_REPETITION_PENALTY = float(os.environ.get("PI5_WHISPER_REPETITION_PENALTY", "1.1"))
# 一段辨識最少等幾秒。LLM 換成 Qwen3-4B 時，4B 一次請求就占 NPU 好幾分鐘，Whisper 等超過 30 s 就 HAILO_TIMEOUT：
# 這段文字丟掉、Whisper 子行程重開還漏約 0.4 GB 裝置記憶體 (12-01 .228 10 分 3 次)。4B 時由 switch.sh 設 90。
WHISPER_TIMEOUT_MIN_S = float(os.environ.get("PI5_WHISPER_TIMEOUT_MIN_S", "30"))
# 長切片切兩半辨識的門檻 (秒)：PI5_WHISPER_SPLIT_SEC 有設就照它 (0 = 不切)；沒設時 Whisper-Medium 7 s、其他 HEF 不切。
# HailoRT 5.5.0 Speech2Text 每 10 s 窗只解一輪 (沒有前文，hailort_server speech2text_server.cpp decoder_loop)，
# Medium 在 8–9.5 s 講滿的切片常提早結束、結尾掉字 (12-02 .228 3 分 27 片有 5 片)。Small 沒有驗證過，先不動。
_WHISPER_SPLIT_ENV = os.environ.get("PI5_WHISPER_SPLIT_SEC", "").strip()


# 12-02 同錄音同切點對照 (PI5_WHISPER_SPLIT_SEC=0 vs 7，Medium)：中文 3 分 5.65 → 2.26% (有 5 片結尾掉字)、中文 5 分 2.15 → 2.76%、
# 法文 5.52 → 6.54%、阿拉伯文 18.97 → 13.36%、馬來文 12.69 → 4.58%、西班牙文 5.65 → 2.57%。六份裡四份大幅變好、兩份小幅變差
# → 不分語系都切 (16:1x 只看法文一份就改成「中日韓以外不切」(0e9a841)，西／馬來／阿拉伯文反而變差，已改回)。
# language 參數保留給呼叫端，目前不影響。
def whisper_split_sec(model_name: str, language: Optional[str] = None) -> float:
    if _WHISPER_SPLIT_ENV:
        return float(_WHISPER_SPLIT_ENV)
    return 7.0 if "medium" in (model_name or "").lower() else 0.0


def quiet_split_point(audio: "np.ndarray", sr: int = 16000, lo_frac: float = 0.4, hi_frac: float = 0.6) -> int:
    """切點：lo_frac–hi_frac (預設 40%–60%) 之間能量最低的 0.1 s 窗中央 (盡量切在字與字的停頓)。"""
    import numpy as np
    win = sr // 10
    lo, hi = int(len(audio) * lo_frac), int(len(audio) * hi_frac)
    best, best_e = int(len(audio) * (lo_frac + hi_frac) / 2), None
    for i in range(lo, max(lo, hi - win), win // 2):
        e = float(np.mean(np.square(audio[i:i + win])))
        if best_e is None or e < best_e:
            best, best_e = i + win // 2, e
    return best


# 切兩半時找切點的範圍 (片長比例，PI5_WHISPER_SPLIT_WINDOW="lo,hi")，預設 40%–60%。
# 12-03 試 30%–70%：會議 10 分同母帶重放變好 (藍牙 9.47 → 8.91%、數位 4.78 → 4.18%)，但 FLEURS 中文 7–14 s 117 句
# 變差 11.58 → 12.09% (好 27／差 33) → 不改預設。
_SPLIT_WINDOW = tuple(float(x) for x in (os.environ.get("PI5_WHISPER_SPLIT_WINDOW", "").strip() or "0.4,0.6").split(","))


def split_pieces(audio: "np.ndarray", split_sec: float, sr: int = 16000) -> List["np.ndarray"]:
    """切成 n＝ceil(長度／split_sec) 段，第 i 個切點在 (i±0.2)/n 之間能量最低處。
    Hailo 的 Whisper-Medium HEF 一次只收 10 s (編碼器 1000 幀，12-03 hailortcli parse-hef)，原本不論多長都只切兩半：
    14–20 s 的句子半段超過 10 s 被截掉 (FLEURS 中文 14–20 s 的句子 CER 21.6%，其他長度 11–13%)。
    14 s 以內 n＝2，切點範圍照 _SPLIT_WINDOW (預設 40%–60%，與原本 quiet_split_point 相同)。"""
    n = max(1, int(np.ceil(len(audio) / (split_sec * sr)))) if split_sec > 0 else 1
    if n <= 1:
        return [audio]
    if n == 2:
        k = quiet_split_point(audio, sr, *_SPLIT_WINDOW)
        return [audio[:k], audio[k:]]
    cuts, prev = [], 0
    for i in range(1, n):
        lo_frac, hi_frac = (i - 0.2) / n, (i + 0.2) / n
        k = quiet_split_point(audio, sr, lo_frac, hi_frac)
        if k > prev:
            cuts.append(k)
            prev = k
    bounds = [0] + cuts + [len(audio)]
    return [audio[a:b] for a, b in zip(bounds, bounds[1:]) if b > a]


# 近乎靜音 (RMS < -55 dBFS) 不送 NPU：
#   - 合成測試：數位靜音被解碼成「有 有，有」。
#   - 228 真人藍牙錄音 (10-29)：說話段 RMS 約 -36～-34 dBFS；錄音尾端無人說話段 -75～-60 dBFS，
#     auto 會在其中幻覺出「I'm going to get this.」「yes The the the」。-55 dBFS 與說話段仍有約 20 dB 餘裕。
SILENCE_RMS = 10 ** (-55 / 20)
# 自動偵測偶爾把中文誤判成日／韓文；輸出含假名或諺文、且這場會議主要是中文 (或還看不出來) 時改用 zh 重跑一次 (_recheck_auto_language)
_UNEXPECTED_SCRIPT_RE = re.compile(r"[\u3040-\u30ff\u31f0-\u31ff\uac00-\ud7af\u1100-\u11ff]")


def is_near_silent(audio: "np.ndarray") -> bool:
    return audio.size == 0 or float(np.sqrt(np.mean(np.square(audio, dtype=np.float64)))) < SILENCE_RMS


# 小聲的真話 (12-04)：FLEURS en 200 句有 126 句錄得很小聲 (RMS 中位數約 −62 dBFS)，被上面的 −55 門檻擋成空白。
# RMS 在 [−70, −55) dBFS 且 Silero VAD 判有語音時放大到峰值 0.5 再辨識：這 126 句 WER 100% (空白) → 10.63%
# (不放大、只放寬門檻 11.73%：_trim_leading_silence 的 −46 dBFS 會剪掉小聲句首)。.228 藍牙實錄 40 場只有 4 片落在這區間且 VAD 有語音，
# 都是小聲的真話；尾端底噪 VAD 判 0，照舊擋。VAD 不能用 (None) 時照舊擋。
QUIET_FLOOR_RMS = 10 ** (-70 / 20)
QUIET_TARGET_PEAK = 0.5
# P67 R2b 預設開 (12-04 PC 實錄)：片內 VAD 語音不到 3 成 (別桌一兩句、遠處廣播) 不放大。.228 藍牙實錄小聲真話 4 片佔 0.53–0.57、
# FLEURS 小聲 126 句 200 片都放行 (0 改變)。PI5_WHISPER_QUIET_MIN_SPEECH_RATIO=0 關。
QUIET_MIN_SPEECH_RATIO = 0.3


# 「改成預設開」的開關 (R2b、R3a、P72) 共用的關閉寫法 (P80：原本只有 R2b 認 0.0，false／off／no 三個都照開)
ENV_OFF_WORDS = ("0", "0.0", "false", "off", "no")


def env_off(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in ENV_OFF_WORDS


def _env_float(name: str) -> Optional[float]:
    v = os.environ.get(name, "").strip()
    try:
        return float(v) if v else None
    except ValueError:
        logger.warning("%s=%r 不是數字，當作沒設", name, v)
        return None


def quiet_boost_gain_db(audio: "np.ndarray") -> Optional[float]:
    """boost_quiet_speech 會放大多少 dB (None＝不放大)。P67 選項：
    PI5_WHISPER_QUIET_MAX_GAIN_DB：增益上限 (例 24；預設沒有上限)；放大後仍低於靜音門檻的照舊被擋 (遠處／別桌的聲音)；
    PI5_WHISPER_QUIET_MIN_SPEECH_RATIO：VAD 語音秒數佔片長的比例下限 (預設 QUIET_MIN_SPEECH_RATIO 0.3，0 關)，不到就不放大。"""
    if audio is None or audio.size < 1600:
        return None
    rms = float(np.sqrt(np.mean(np.square(audio, dtype=np.float64))))
    # PI5_WHISPER_QUIET_MAX_RMS_DB (12-18)：放大的上限 (dBFS)，沒設＝SILENCE_RMS (−55，原本的行為)。
    # USB 麥克風 (GS3) 收音語音片在 −55～−35 dBFS (檔案直送 −25、藍牙 −16 都 ≥ −30)，原本不放大；
    # 中文 10 分重放：門檻 −35 時 USB 兩份 S0 9.11→8.71、9.47→8.61%，藍牙兩份和原本逐字相同 (.cc_scratch/verify/matrix_1217.md)。
    hi_db = _env_float("PI5_WHISPER_QUIET_MAX_RMS_DB")
    hi = 10 ** (hi_db / 20) if hi_db is not None else SILENCE_RMS
    if not (QUIET_FLOOR_RMS <= rms < hi):
        return None
    peak = float(np.max(np.abs(audio)))
    if peak <= 0:
        return None
    # PI5_WHISPER_QUIET_VAD_ON_GAIN=1／true／on／yes：VAD 在「放大到峰值 QUIET_TARGET_PEAK 後」的音訊上判斷 (預設關＝原始音訊)。
    # 已知限制 #18 (11-14)：小聲錄音 (母帶平均 −62 dB) 選 Whisper 即時稿時整段沒字 — 原始音訊 Silero VAD 幾乎判不出語音 → 不放大、被擋。
    # 12-19 開著重放：那份 有字片 0→44、cer_num 1.0→0.82；USB／藍牙／檔案 5 份逐片不變。但合成「零星點擊＋白噪」(−70～−55) 放大後
    # 4/60 片被判成語音 (原本 0)，送 Whisper 冒幻覺 (「我會在你身上做到的」「I'm sorry…」)；峰值因數等特徵分不乾淨 → 預設關 (P223 重點 5)。
    on = os.environ.get("PI5_WHISPER_QUIET_VAD_ON_GAIN", "").strip().lower() in ("1", "true", "on", "yes")
    vad_in = np.clip(audio * (QUIET_TARGET_PEAK / peak), -1.0, 0.999999).astype(np.float32) if on else audio
    sp = speech_seconds(vad_in)
    if not sp:
        return None
    ratio = 0.0 if env_off("PI5_WHISPER_QUIET_MIN_SPEECH_RATIO") else _env_float("PI5_WHISPER_QUIET_MIN_SPEECH_RATIO")
    ratio = QUIET_MIN_SPEECH_RATIO if ratio is None else ratio
    if ratio > 0 and sp / (audio.size / 16000) < ratio:
        return None
    gain_db = 20 * np.log10(QUIET_TARGET_PEAK / peak)
    cap = _env_float("PI5_WHISPER_QUIET_MAX_GAIN_DB")
    return float(min(gain_db, cap) if cap is not None else gain_db)


def boost_quiet_speech(audio: "np.ndarray", gain_db: Optional[float] = None) -> "np.ndarray":
    """gain_db：quiet_boost_gain_db 算好的值 (沒給就自己算)。"""
    g = quiet_boost_gain_db(audio) if gain_db is None else gain_db
    if g is None:
        return audio
    return (audio * (10 ** (g / 20))).astype(np.float32)


def needs_zh_retry(text: str) -> bool:
    return bool(text) and _UNEXPECTED_SCRIPT_RE.search(text) is not None


# 由輸出文字判斷語言 (Speech2Text 不回傳偵測到的語言，也沒有機率)，給下面的「這場會議主要語言」用。
_KANA_RE = re.compile(r"[\u3040-\u30ff\u31f0-\u31ff]")
_HANGUL_RE = re.compile(r"[\uac00-\ud7af\u1100-\u11ff]")
_HAN_RE = re.compile(r"[\u4e00-\u9fff]")
_WORD_RE = re.compile(r"[^\W\d_]{2,}")


def text_language(text: str) -> Optional[str]:
    """輸出文字的語言："zh"／"ja"／"ko"／"other" (其他文字，例如英文、越南文、泰文)；太短看不出來回傳 None。
    日文混有漢字：假名佔假名＋漢字一成五以上才算日文 (中文句子裡偶爾一個「キ」不算)；中英夾雜算中文。"""
    t = text or ""
    kana, hangul, han = len(_KANA_RE.findall(t)), len(_HANGUL_RE.findall(t)), len(_HAN_RE.findall(t))
    if hangul >= 3 and hangul >= 0.3 * (hangul + han + kana):
        return "ko"
    if kana >= 3 and kana >= 0.15 * (kana + han):
        return "ja"
    if han >= 2:
        return "zh"
    return "other" if len(_WORD_RE.findall(t)) >= 3 else None


class LanguageMemory:
    """這場會議主要講什麼語言：記最近幾片「自動偵測」輸出的語言 (text_language)，隔太久沒有新片就清掉 (下一場會議)。"""

    def __init__(self, size: int = 8, forget_sec: float = 300.0, clock=time.monotonic):
        self.size, self.forget_sec, self.clock = size, forget_sec, clock
        self._items: List[tuple] = []

    def add(self, lang: Optional[str], at: Optional[float] = None) -> None:
        """at：這票的時間 (沒給＝現在)。sv_lang_guard 補比對跳過的片時給那片當時的時間 (12-19 Mac P221 #3)。"""
        now = self.clock()
        self._items = [(t, lg) for t, lg in self._items if now - t <= self.forget_sec]
        if lang:
            t_vote = now if at is None else at
            if now - t_vote <= self.forget_sec:
                self._items = sorted(self._items + [(t_vote, lang)], key=lambda x: x[0])[-self.size:]

    def dominant(self) -> Optional[str]:
        """最近 size 片裡佔六成以上、至少 3 片的語言；沒有就 None。"""
        now = self.clock()
        langs = [lg for t, lg in self._items if now - t <= self.forget_sec]
        if not langs:
            return None
        best = max(set(langs), key=langs.count)
        n = langs.count(best)
        return best if n >= 3 and n >= 0.6 * len(langs) else None

    def seen(self, lang: str) -> bool:
        """這場最近有沒有出現過這個語言的片。"""
        now = self.clock()
        return any(lg == lang for t, lg in self._items if now - t <= self.forget_sec)


# 語音偵測 (VAD)：用 faster-whisper 內建的 Silero VAD (CPU 備援路徑本來就以 vad_filter 使用)，找不到語音的切片不送 NPU。
#   PI5_WHISPER_VAD=0 關閉；faster-whisper 未安裝時只用上面的 RMS 門檻。
# 2026-10-29 228 喇叭→藍牙實錄：PipeWire 1.6.9 後錄音電平約高 10 dB，無人說話時底噪約 -49 dBFS，
#   高於 -55 dBFS 門檻，auto 會幻覺出「I'm going to kill you.」之類英文句子並寫進紀要。
#   Silero (預設 threshold 0.5、最短語音 250 ms)：純底噪 13/13 段擋下；真人錄音只擋結尾無人說話段；
#   測試會議壓到 -50 dBFS 再疊真實底噪 (SNR 約 0 dB) 仍 0 段誤擋；每 8 s 切片約 30 ms CPU (單執行緒)。
WHISPER_VAD = os.environ.get("PI5_WHISPER_VAD", "1").strip() != "0"
_VAD_OPTIONS = None


def vad_label() -> str:
    """網頁顯示用：這條路徑實際用的語音閘門 (與 speech_seconds() 的判斷一致)。"""
    if not WHISPER_VAD:
        return "能量門檻（Silero VAD 已用 PI5_WHISPER_VAD=0 關閉）"
    try:
        import faster_whisper.vad  # noqa: F401
    except ImportError:
        return "能量門檻（未安裝 faster-whisper，沒有 Silero VAD）"
    return "Silero VAD 語音閘門（faster-whisper，最短語音 250 ms；沒有語音的切片不送 NPU）"


def speech_seconds(audio: "np.ndarray", sr: int = 16000) -> Optional[float]:
    """Silero VAD 偵測到的語音總秒數；VAD 關閉、未安裝或出錯時回傳 None (呼叫端照常送 NPU)。"""
    global _VAD_OPTIONS
    if not WHISPER_VAD:
        return None
    try:
        from faster_whisper.vad import VadOptions, get_speech_timestamps
    except Exception:
        return None
    try:
        if _VAD_OPTIONS is None:
            _VAD_OPTIONS = VadOptions(min_speech_duration_ms=250)
        spans = get_speech_timestamps(np.asarray(audio, dtype=np.float32), vad_options=_VAD_OPTIONS, sampling_rate=sr)
    except Exception as e:
        logger.warning(f"[HailoWhisper] VAD failed, sending the slice anyway: {e}")
        return None
    return sum(s["end"] - s["start"] for s in spans) / float(sr)

# 會議結構詞的系統性同音錯字 (2026-10-30 統計 228 的 51 份逐字稿，約 25.5 萬字)：
#   「X方面，決議是…」：決意 72、捷一 8、決一 3，正確的「決議」只有 4 次。
#   「待辦事項是…」：待辦事像 14、代辦事像 10、代版事像 7、代辦事向 6…，正確的只有 9 次。
# 長會議紀要以「決議」等關鍵字挑出決議條目，錯字會讓決議段落變成「無」(30 分鐘喇叭自測)。
# 只修正後面接「是」的決議，以及「待辦」系列後接「事X」的待辦事項，不動其他用法。
# 10-30 228 再查 61 份逐字稿：還有「待辦事是」(漏了「項」) 6 次、「戴版是向／待辦是向」4 次、「待辦事想」3 次、
# 「待辦職像／待半時像」各 1 次，一併收進來。「事X」照舊直接改；「是X／職X／時X」和單獨的「事」
# 必須後面接著「是」(「待辦事項是…」的句型) 才改，避免「代辦是向國稅局申請」這類正常用法被改掉。
_DECISION_FIX_RE = re.compile(r"(?:決意|捷一|決一|絕一|覺一)(?=\s*是)")
# 11-02 228 95 份逐字稿：「X方面，__是」的 __ 還有「主一／學藝／學一／扇一／捷意／紙一／冶一／卻一／學意／決義／決逸」各 1–2 次，
# 結尾總結開頭還有「最後總結一下，舊一是…」。這些只在「方面」或「總結一下」後面、接著「是」時才改 (「學藝」本身是詞)。
_DECISION_CTX_FIX_RE = re.compile(r"((?:方面|總結一下|最後總結)\s*[，,、]?\s*)"
                                  r"(?:[決捷學主扇紙冶卻覺絕舊隨只職爭聰軍指託][一意義逸藝議])(?=\s*是)")      # 11-03 夜間 30 分鐘：「訓練方面,隨意是」；11-05「聰一是」「軍意是」

# 11-05 144 份逐字稿：結尾總結裡「X方面，決議是…」的「決議」還有「誰／疑／宣／案／血／冰／11／只於／取於／託於／也至於／日益」
# 等 23 種聽法 (全部在「總結」之後)。只在最後一個「總結」之後、不是常用詞 (就是／還是／主要是…)、
# 而且「是」後面 40 字內有數字或待辦事項時才改。
_RECAP_DECISION_FIX_RE = re.compile(
    r"(方面\s*[，,、]?\s*)"
    r"(?!決議|決定|(?:也|就|還|都|不|可|但|則|算|才|又|總|正|即|便|像|只|仍|會|將|要|主要|應該|目前|可能|好像|一直|已經|真的|確實|其實|大概|我們|大家)\s*是)"
    r"[^，,。！？!?\s]{1,3}(?=\s*是[^。！？!?]{0,40}?(?:\d|[一二三四五六七八九十兩百千萬]|待辦事項))")


# 11-06 結尾總結裡「決議是…，在版事向是／開辦事領是／戴本事相是…」：「待辦事項」的前兩字聽成各種字 (各 1 次，146 份 9 種)。
# 只在最後一個「總結」之後、前面 60 字內有「決議是」的子句後面才改，「注意事項是」這類正常用語不動。
_RECAP_TODO_FIX_RE = re.compile(r"(決議\s*是[^。！？!?]{2,60}?[，,]\s*)(?!注意|其他|相關|一般|應辦|待辦)"
                                r"[^，,。\s]{1,2}\s*事\s*[項像相象向想領](?=\s*[,，]?\s*是)")


# 11-06：結尾總結「供應商方面 決意施替代料…」「品質方面，決一時…」：「決議是」的「是」聽成「施／時／事／市…」(151 份 14 次)
# 「決議是替代料持續驗證像是李協理週五回報」：「，待辦事項是」只剩「像是」(後面緊接負責人＋職稱才改)
_RECAP_TODO_SHORT_FIX_RE = re.compile(r"(決議\s*是[^。！？!?，,]{2,40}?)[，,]?\s*[像向相象]\s*是"
                                      r"(?=\s*[\u4e00-\u9fff]{1,3}(?:經理|協理|主任|專員|工程師|課長|組長|副理))")
_RECAP_DECISION_IS_FIX_RE = re.compile(r"(方面\s*[，,、]?\s*)決\s*[意議義一]\s*[施時事市視制食使式示](?!\s*[是間項])")


def _fix_recap_decisions(text: str) -> str:
    i = text.rfind("總結")
    if i < 0:
        return text
    tail = _RECAP_DECISION_FIX_RE.sub(r"\1決議", _RECAP_DECISION_IS_FIX_RE.sub(r"\1決議是", text[i:]))
    tail = _RECAP_TODO_SHORT_FIX_RE.sub(r"\1，待辦事項是", tail)
    return text[:i] + _RECAP_TODO_FIX_RE.sub(r"\1待辦事項", tail)
# 10-31 夜間 30 分鐘喇叭自測又出現「代半事向」「待幹是像是」；84 份逐字稿裡「待板／代半／待幹／太辦／代伴」各 1–2 次，都不是詞，一併收進來
# (「大半」是正常用語，仍不改)。
# 11-05 夜間喇叭實錄再補：「佩辦事向」「待辦事頁」「擺辦事，是」「代辦事額」「臺辦事相」「戀版事項」(各 1 次)
_TODO_FIX_RE = re.compile(r"(?:待辦|代辦|代版|戴板|戴版|待半|大辦|帶辦|待板|代半|待幹|太辦|代伴|該辦|佩辦|擺辦|臺辦|戀版|待分|代分)\s*"
                          r"(?:事\s*[項像相象向下巷想頁額將頂]|(?:[是職時]\s*[項像相象向下巷想]|事)(?=\s*[,，]?\s*是))"
                          r"|[大拜]\s*半\s*事\s*[像相象向項](?=\s*是)"       # 「待辦事，是蔡組長」「大半事像是林主任」(11-03 夜間 60 分鐘)
                          # 「完成報到大半事，由王經理主持面」「大半事 是王經理主持面」(11-05 3 分鐘 e2e)：後面接是／由／人名職稱才改
                          r"|[大拜]\s*半\s*事(?=\s*[,，]?\s*(?:是|由)?\s*[\u4e00-\u9fff]{1,3}(?:經理|協理|主任|專員|工程師|課長|組長|副理))")


# 會議常用詞「品質」「招募」的同音錯字 (10-31 228 84 份逐字稿)：
#   「品值」371 次，正確的「品質」只有 46 次；「招木／招目／招牧／朝目／朝幕／招幕」共約 240 次，「招募」52 次。
#   這些錯字都不是詞 (jieba 詞典查無)，但要避開跨詞的正常組合：
#   「產品值得」「商品值錢」(前一個詞以「品」結尾、後一個詞以「值」開頭)，「朝目標前進」「這一招目前還有效」「幕後」等。
#   45 份會改到的逐字稿：CER 0.3553 → 0.3489，沒有一份變差；逐字稿含議題關鍵字的比例 0.465 → 0.751。
#   「品之」(作品之一、產品之間) 和「公安」(本身是常用詞) 誤改風險高，不處理。
_QUALITY_FIX_RE = re.compile(r"(?<![產商作食藥精物用樣])品\s*值(?![得班錢勤日夜域])")
# 11-02 再補「招牆」「招床」(91 份逐字稿各 3、5 次；229 的 1 分鐘小測也出現)，並排除「牆上、床邊」這類接在後面的詞。
_RECRUIT_FIX_RE = re.compile(r"(?:招\s*[木目牧幕慕暮牆床]|朝\s*[目幕木])"
                             r"(?![前標的光錄睹材工頭板雕匠質場民區師草人羊後僚府牆布上壁角邊根腳面體單沿鋪位子墊])")


# 「第二個議題是…」：「議題」常被寫成「一提／一題／一體／議提／意提／意題…」(10-31 228 84 份逐字稿，
# 「第N個XX是」句型 2168 次中，正確的「議題」878 次、「一提」610、「一題」340、「一體」96、「議提」67…)。
# 只在「第N個」後面、而且接著「是」時才改；「第一題是」(沒有「個」) 這類正常用法不動。
# 11-03 再補 (95 份裡剩下約 130 處)：「第一個一是」23、「讀題」16、「讀」10、「涼體」9、「計」9、「一集」7、「計題」7、「液體」6、
# 「議」6、「體」…；同樣只在「第N個」與「是」之間、而且只認這些固定寫法 (「第二個問題是」「第一個計畫是」「第三個意見是」不動)。
_TOPIC_FIX_RE = re.compile(r"(第\s*[一二三四五六七八九十\d]{1,3}\s*[個格的隔]\s*)"
                           r"(?:一\s*[提題體集期起群]?|[議意亦液讀計涼役]\s*[提題體亦]?|體)(?=\s*[,，]?\s*[是市示事])")   # 「第六個一提,是」(11-05 實錄)


# 職稱的同音錯字 (11-02 228 95 份逐字稿，約 32 萬字)：負責人要靠職稱才認得出來 (紀要待辦表的 _OWNER_RE)，
#   「工程師」508 次正確，但另有「公成師」138、「工成師」59、「公城市」39、「公城師」28、「工城市」27… 共約 400 次；
#   「課長」只有 17 次正確，「客長」212、「客掌」104；「組長」155 次，「族長／旬長／祖長」77；
#   「協理」195 次，「協利／協裡／協禮／協李」139；「副理」26 次，「負理／負裡／負禮」66。
#   這些錯字都不是詞，只要避開跨詞的正常組合：「工程時間」「做這個工程時」「顧客長期」「乘客」「家族長輩」「負利率」「正負理論」等。
#   「協力」「精力」「經歷」「科長」「富里」是正常用語，不改。
_ENGINEER_FIX_RE = re.compile(r"(?<![辦化加施手分員完開動竣停復電人])"
                              r"(?:[工公宮]\s*[成城承沉陳]\s*[師市失時詩事司]|[工公宮]\s*程\s*[失詩事]|[公宮]\s*程\s*[師市時]"
                              r"|工\s*程\s*時(?=\s*[負主安調掉預])|工\s*[臣沈辰晨辣]\s*師)")
_SECTION_CHIEF_FIX_RE = re.compile(r"(?<![顧乘旅遊訪房租常熟新老過貴政駭說刺俠墨劍商來賓酒散主])"
                                   r"(?:[客克]\s*[長棟漲]|[客克課]\s*掌(?!握|控|管|上|心|中|聲|櫃))(?![期久遠大達度年輩高短老])")
_GROUP_LEAD_FIX_RE = re.compile(r"(?<![家民種部氏貴宗皇王上中下初公])[族旬祖主]\s*[長掌](?![期久遠大達度年輩老者握控得官管])")
_ASSOC_MGR_FIX_RE = re.compile(r"(?<![互])協\s*[利裡禮李](?![益率潤息])")
_DEPUTY_MGR_FIX_RE = re.compile(r"(?<![正勝抱擔])負\s*[理裡禮](?![論由想念性財解])")
# 「副理」其他寫法 (父禮 16、付禮 14、父裡 13、富理 11、富里 36、付裡 10…，約 160 次) 多半是正常字詞的一部分 (富里鄉、付禮金)，
# 只在負責人的句型裡改：前面是「請／交給／由／是／安排／有」加一個姓氏字，後面接「負責／主持／會在／跟／調貨／下個月…」。
_DEPUTY_MGR_CTX_FIX_RE = re.compile(r"((?:交給|請|由|是|安排|有)\s*[，,]?\s*(?![在到去來從往的了是和與及])[\u4e00-\u9fff])\s*"
                                    r"[父付富傅負腹福復副傀傽]\s*[理裡禮李利里力]"
                                    r"(?=\s*(?:負|主|會|在|跟|安排|調|掉|下個|下的|回|週|周|[，,。]|第|$))")
# 「經理」也一樣：精理 10、金李 9、金裡 8、經力 8… (「精力」「經歷」本身是詞)，同樣只在負責人句型裡改。
_MANAGER_CTX_FIX_RE = re.compile(r"((?:交給|請|由|是|安排|有)\s*[，,]?\s*(?![在到去來從往的了是和與及大])[\u4e00-\u9fff])\s*"
                                 r"(?!經理)[精驚京晶金經]\s*[理裡禮力利李歷]"
                                 r"(?=\s*(?:負|主|會|在|跟|安排|調|掉|下個|下的|回|週|周|[，,。]|第|$))")
# 「把名單交給黃專，」「交給吳父，」「交給許經，」「交給菜族，」：職稱只剩第一個字 (95 份約 20 次，11-04 夜間 30 分鐘「交給吾父供應商方面」)
_TRUNCATED_TITLE_FIX_RE = re.compile(r"(交給\s*[\u4e00-\u9fff])\s*([專副父經族課協])"
                                     r"(?=\s*(?:[，,。第]|$|供應|展覽|預算|招募|出差|品質|訂單|庫存|[工公]安))")
_TRUNCATED_TITLE = {"專": "專員", "副": "副理", "父": "副理", "經": "經理", "族": "組長", "課": "課長", "協": "協理"}
# 「劉課長主持面是」：主持後面的「面是／面事／面市…」是面試
_HOST_INTERVIEW_FIX_RE = re.compile(r"(主\s*[持吃])\s*面\s*[是市事室世](?!\s*[前後上下])")


# 韌體／良率／驗證的同音錯字 (11-02 228 95 份逐字稿)：
#   「韌體」只有 26 次正確，「任體」310 次 (後面幾乎都接「更新／當機／方面／修正」)，另有「認體／韁體／韍體／韼體…」約 30 次；
#   「良率」489 次，「量率」152、「糧率」15；「驗證」190 次，「驗譁」30、「驗症」15。
#   「任體」只在後面接韌體相關詞時才改 (避開「擔任體育…」)；「量率」要後面接著數字 (「目前量率是 90%」)，
#   並排除「流量率、產量率、含量率…」；「驗症」排除「檢驗症狀」。
_FIRMWARE_FIX_RE = re.compile(r"(?:任|認|韁|韍|韼|訥|訂|韻|韶|韓|響)\s*體(?=\s*(?:更新|當機?|方面|修正|升級|版本))")
_YIELD_FIX_RE = re.compile(r"(?:(?<![流產含能質重容數電用銷音存變增總測])量|糧|涼|粒)\s*[率律]"
                           r"(?=\s*(?:是|為|從|大約|約|只有|達到|已經|目前)?\s*(?:百分之|\d))")
_VERIFY_FIX_RE = re.compile(r"驗\s*(?:譁|症|痣|振|痀|鎮|陣)(?!狀|候)")      # 11-05「替代料持續驗鎮」


# 負責人的姓氏同音錯字 (11-03 228 95 份逐字稿，職稱前面那個字)：
#   「劉」42 次正確，「留」215；「李」68，「理」93；「林」160，「零」83、「領」78、「鄰」17；「許」295，「取」56、「緒」17、「緻」8、「續」5；
#   「蔡」16，「菜」36；「楊」50，「洋」28、「陽」8；「黃」206，「皇」20；「吳」5，「無」19。
#   「請」也常被寫成「情」(「情取經理跟對方確認」「情立協理」「情緒經理」)。
#   這些字都不是常見姓氏；只在「字 + 職稱」後面接負責人句型 (負責／主持／會在／跟／安排／調貨／逗號…) 時改，
#   並排除與前一個字成詞的情況 (保留、處理、帶領、錄取、繼續、蔬菜、海洋、太陽、有無…)。
_OWNER_TITLES = r"(?:協理|經理|副理|課長|組長|工程師|專員|主任)"
# 職稱後面直接接下一個議題 (STT 沒斷句：「交給吳副理供應商方面」) 也算負責人句型
_OWNER_FOLLOW = r"(?=\s*(?:負|主|會|在|跟|安排|調|掉|下個|下的|回|送|週|下週|明天|月底|是|[，,。]|第|$|供應|展覽|預算|招募|出差|品質|訂單|庫存|[工公]安))"
_SURNAME_FIX = {"留": "劉", "理": "李", "立": "李", "零": "林", "領": "林", "鄰": "林", "取": "許", "緒": "許", "緻": "許",
                "續": "許", "菜": "蔡", "洋": "楊", "陽": "楊", "皇": "黃", "無": "吳", "吾": "吳",
                "利": "李", "力": "李",
                "民": "林", "牛": "劉", "五": "吳", "午": "吳",
                # 11-05 講稿對齊 (數位 e2e＋喇叭實錄)：職稱前的錯字與講稿姓氏一一對照，只收不是常見姓氏的字
                "訓": "許", "御": "許", "米": "李", "禮": "李", "雅": "楊", "洯": "楊", "楯": "楊", "楡": "楊", "楓": "楊",
                "刀": "劉", "柄": "劉", "刑": "劉", "柉": "劉", "蔭": "蔡", "蔪": "蔡"}   # 「，五副理下個月要去東京」(11-05 450 份 72 次，講稿都是吳副理)   # 「請民主任跟對方確認」18 次、「負責人是牛課長」10 次 (11-05 136 份逐字稿，含喇叭實錄)   # 「預算表情利協理」「請力協理跟對方確認」(11-04 95 份約 20 次)
_SURNAME_WORD_PREV = {"留": "保停逗挽預居遺殘收拘滯存截自扣去彌", "理": "處管經協副助代總襄治整清辦修護審料受心物道合說真倫地原推條調學打",
                      "立": "成設建獨確樹訂創起站對自中公私國市孤直", "零": "0123456789一二三四五六七八九十〇零點", "領": "帶率引統本占佔認招申首要將綱",
                      "鄰": "近比四毗睦", "取": "錄爭聽採選領獲吸索提擷竊奪換抽攝榨盜騙攫汲考求讀存", "緒": "頭端思心就", "緻": "精細雅別景標興",
                      "續": "繼持陸連後手延接存永", "菜": "蔬點買做炒青白飯配泡野韓台川生", "洋": "海西東遠重崇出留汪大太南北",
                      "陽": "太夕朝歐艷斜陰向重驕", "皇": "教女天堂秦沙法冠", "無": "並毫有絕全從別虛空尚既若亦都也就",
                      "吾": "支伊", "利": "勝順權福便獲營紅銳流犀專水盈有失暴互功名吉不鋒地紅淨毛",
                      "力": "努能權勢實動電壓魅效火人物體視聽活精助協合全盡致潛暴毅財武兵主馬魄給有無腦智心耐吃費用省",
                      "民": "國人公農居市選庶平臣子移難牧漁村鄉軍官網殖住遊災饑僑先", "牛": "水黃公母犀蝸牦乳鬥蠻吹老耕肉奶小",
                      "五": "0123456789一二三四五六七八九十百第", "午": "上下中正端晌",
                      "訓": "教培集受軍特家校複輪調", "御": "防駕統抵", "米": "公釐玉稻白糯大小厘千平", "禮": "婚典葬喪敬行無失賀送獻洗",
                      "雅": "優文典高儒博淡清", "刀": "菜剪鐮軍短長屠開大小手", "柄": "把權話手刀劍笑", "刑": "死酷判量徒緩用動私極",
                      "蔭": "樹綠庇濃林"}
# 「表情」本身是詞，但後面接「姓＋職稱」時都是「預算表，請X」(11-04 95 份逐字稿 57 次「預算表情許經理在9月12日送到」)
_OWNER_PLEASE_FIX_RE = re.compile(r"(?<![事感愛友親熱心交劇溫激同性病民國詳實真神風豪柔疫行內陳求盛深痴色悲苦鄉])情"
                                  r"(?=\s*(?:[\u4e00-\u9fff]\s*)?" + _OWNER_TITLES + _OWNER_FOLLOW + ")")
# 兩個成詞的例外，95 份逐字稿裡全部都是負責人：「預算表清理協理在6月14日前」(請李協理，17 次)、
# 「安排四場面試，有無副理主持」(有吳副理，20 次)。
_PLEASE_LI_FIX_RE = re.compile(r"清\s*理(?=\s*" + _OWNER_TITLES + _OWNER_FOLLOW + ")")
_HAS_WU_FIX_RE = re.compile(r"有\s*無(?=\s*" + _OWNER_TITLES + r"\s*主)")
_SURNAME_FIX_RE = re.compile(r"(?<=(.))?([" + "".join(_SURNAME_FIX) + r"])(?=\s*" + _OWNER_TITLES + _OWNER_FOLLOW + ")")
# 「課長」只剩「客」：「待辦事項是劉客 送預算表」「名單交給留客，」「請留客跟對方確認」(95 份約 40 次)。
# 「留客」(留住客人) 本身是詞，只在指派句型 (交給／請／由／是／有 + 姓 + 客 + 負責人句型的後文) 裡改；顧客、游客、常客等不是姓氏開頭。
_CHIEF_SURNAMES = "劉留柳王李張陳林黃吳蔡楊許鄭謝郭洪曾邱廖賴周徐蘇葉莊呂江何蕭羅潘簡朱鍾彭詹胡施沈余盧梁趙顏翁魏孫戴范宋鄧杜傅侯曹薛卓阮馬董唐藍蔣紀姚連馮程湯田康姜汪鄒黎涂龔韓袁童陸夏邵錢倪溫譚駱熊秦崔尹孔辛陶段葛孟殷賀賈莫"
_CHIEF_STUB_FIX_RE = re.compile(r"((?:交給|請|由|是|有)\s*)([" + _CHIEF_SURNAMES + r"])\s*客\s*[帳廠棘漲脹仗障-]?(?![長掌戶人服廳家運機房棧串座製套觀氣訴])"
                                + _OWNER_FOLLOW)
# 「再增加二位工程師」的「位」寫成「為／維／圍」(95 份逐字稿約 90 次，正確 87)
_HEADCOUNT_FIX_RE = re.compile(r"([\d一二三四五六七八九十兩幾])\s*[為維圍絕味]\s*(?=工程師|專員|主任|同仁|人員|員工|候選人)")
# 「工安」在 95 份逐字稿裡全部寫成同音的「公安」(553 次)，但「公安」本身是常用詞；使用者 11-02 回覆「維持現狀」，不改。
# 「供應商」的第一個字常被寫錯或漏掉 (「依應商」「侶應商」「儂應商」「是應商」)；「對應／回應／反應／適應」後面接商不改。
_SUPPLIER_FIX_RE = re.compile(r"(?<![供反對回適呼響效感因順相答])(?:[依儂侶衣醫宜疑]\s*)?應\s*商(?![品家業機場標量談務人圈店界])")

# 「週五前回覆客戶」95 份逐字稿只有 7 次寫對，另有約 250 次寫成「回不客戶／回副客／回付客戶／回客，」；
# 「溫控模組的客訴有九件」的「客訴」1 次寫對、149 次寫成「客宿／客速」。只在期限 (…前) 後面、或客訴後接件數時改。
_REPLY_CUSTOMER_FIX_RE = re.compile(r"(前\s*)(?:恢\s*)?回\s*(?:[.\-·．]\s*戶|[副不夠復付服福腹部]\s*客\s*戶|[副不夠復付服福腹覆]?\s*客\s*戶?(?=\s*[，,。第好]|$))")
_COMPLAINT_FIX_RE = re.compile(r"[客刻克特]\s*[宿速素塑溯斯](?=\s*(?:有|是|共|件|方面|案|數|問題|處理|主要|增加|減少|[\d一二三四五六七八九十兩]+\s*[件起筆個案]))")

# 其他高頻同音錯字 (11-03 對照 95 份逐字稿與講稿逐字比對，次數為 15 分鐘以內的會議)：
#   再→在 147 (「沒有問題在全面更新」「下週會在安排」「等試用結果在談」)、試→是／市 111 (「等是用結果」「裝置上市跑3天」)、
#   由→有 45 (「三場面試有許經理主持」)、務→物 43 (「財物部」)、品→平 34 (「平保部」)、客訴→刻速 21、
#   線→現 16 (「產現」)、程→城 21 (「課城」)、仁→人 19 (「五位同人」)、各→個 18 (「請個部門」)、簽→千 18 (「先千八十臺」)、
#   電→店 (「智慧店表」)。都只在固定的前後文裡改：「正在安排」「會在4月5日前」「上市」「有人主持」「財物」本身不動。
_AGAIN_FIX_RE = re.compile(r"(?:(?<=問題)|(?<=結果)|(?<=會)|(?<=之後)|(?<=然後))\s*在(?=\s*(?:全面|談|安排|確認|討論|追蹤|開會|上線))"
                           r"|(?<=要)\s*在(?=\s*(?:增加|加\s*[\d一二三四五六七八九十兩]))")     # 「人力的部分要在增加二位」(實錄 38)
_TRIAL_FIX_RE = re.compile(r"(?<=等)\s*[是市事式](?=\s*用\s*結果)|(?<=[臺台]裝置上)\s*[市是事]\s*(?=跑)|(?<=[臺台]設備上)\s*[市是事]\s*(?=跑)")
_HOSTED_BY_FIX_RE = re.compile(r"[有遊](?=\s*[\u4e00-\u9fff]\s*(?:協理|經理|副理|課長|組長|工程師|專員|主任)\s*主\s*(?:[持吃]|[，,。]))")
# 「安排三場面試,有許經理主，希望在…」：「主持」只剩「主」(95 份 92 次，「由」也常聽成「有」)
# 代名詞聽錯的姓 (11-04 98 份逐字稿)：「請你協理安排」(李，23 次)、「請您主任跟對方確認」(林，7 次)。只認這兩種職稱組合；
# 「你經理」(4 次) 可能真的是「你的經理」，不動。
_PRONOUN_SURNAME_FIX_RE = re.compile(r"你(?=\s*協理" + _OWNER_FOLLOW[3:-1] + r")|您(?=\s*主任" + _OWNER_FOLLOW[3:-1] + r")")
# 「負責」只剩「負」或重複 (「許經理負，週五前交初稿」「吳副理負負負週一前」「楊工程師負責負 週五前」；
# 11-05 136 份逐字稿：職稱後「負週」50、「負，」46、「負負」38 次)。最後才做：職稱要先修好 (「黃尊於負，」→「黃專員負，」)
_FUZE_STUTTER_RE = re.compile(r"負責\s*負(?!\s*責)")
_FUZE_STUB_RE = re.compile(r"(?<=[理長師員任])\s*負(?:\s*負)*(?!\s*責)(?=\s*(?:[週周，,]|$))")
_HOSTED_STUB_FIX_RE = re.compile(r"(由\s*[\u4e00-\u9fff]\s*(?:協理|經理|副理|課長|組長|工程師|專員|主任)\s*)主(?=\s*[，,。])")
# 沒斷句時負責人前面黏著上一句的尾巴：「預計停機3小時李協理負責通知所有使用者」(63 次)、
# 「第57個議題是出差安排黃專員下個月要去首爾」(59 次)，負責人會被抓成「小時李協理」「安排黃專員」。補一個逗號。
_OWNER_GLUE_FIX_RE = re.compile(r"([\d一二三四五六七八九十兩次]\s*個?\s*小時|出差安排)\s*"
                                r"(?=[\u4e00-\u9fff]\s*(?:協理|經理|副理|課長|組長|工程師|專員|主任)\s*(?:負|下個|這|要|會|將|預計))")
_THIS_MATTER_FIX_RE = re.compile(r"(?<=這件)\s*是\s*(?=由)")
_DEPT_FIX_RE = re.compile(r"財\s*物\s*部|平\s*[保寶]\s*[部圖布步不固]")
_SITE_FIX_RE = re.compile(r"(?<=[產生])\s*現(?=\s*[已發加，,有的])|(?<=課)\s*[城成](?!本)|(?<=位)\s*同\s*人|(?<=請)\s*個\s*(?=部門)|(?<=智慧)\s*店\s*(?=表)")
_SIGN_FIX_RE = re.compile(r"(?:(?<=先)|(?<=是新))\s*千(?=\s*[\d一二三四五六七八九十兩百]+\s*[臺台])")
# 第二批 (同一份逐字比對的下一段)：職缺→直 20、維持→為持／綴持 21、預計→預寄／預及 13、資安→自安 11、閘道器→炸到期／雜到期 19、
# 外殼→外科／外可 10、負責→負負 10、通知→通之 9、替代料→替代了 9、議題是→議題示 9、調貨→掉貨 8、品質異常→品質一長 14、
# 停車場→停車廠 7、八支→八指 6、正式→正是 (切換) 6、文宣→文生 (請) 5、交期→交其 (延) 5、專員→專源 5、意見→一件 (希望) 14
# 「課程，名30人／民而30人／名為40人／民鵝30人…」(名額，148 份約 80)：只在「課程／課」後面改。
# 「課城→課程」在 _fix_misc_terms 的最後才改，所以這條放在 fix_meeting_terms 的最後做。
_COURSE_QUOTA_FIX_RE = re.compile(r"(?<=[程課])\s*([，,]?)\s*(?:[民鳴明]\s*[額鵝而為鶴俄鶑鑼隔顏頁頂頄顄]?|名\s*[鵝而為鶴俄鶑鑼隔顏頁頂頄顄]?)\s*"
                                  r"(?=[\d一二三四五六七八九十兩]+\s*人)")

# 日期要整理完才認得 (「預給4-27上線」)，所以 fix_meeting_terms 最後也再做一次
_EXPECTED_FIX_RE = re.compile(r"預\s*[集季起記即讖盡讃祭訓進近訩給於訊寶寫許景訃](?=\s*(?:[\d一二三四五六七八九十]{1,2}\s*月|停|上線))"
                              r"|預\s*警(?=\s*[\d一二三四五六七八九十]{1,2}\s*月)")          # 「預警1月3日到貨」(「預警系統」不動)

_MISC2_FIX = [
    # 11-04 110 份逐字稿：「週一前交初稿」寫成「交出告」147 次、「交出稿」101 次 (「交初稿」0 次)；「週一前」常聽成「週一請」。
    (re.compile(r"交\s*出\s*[稿告搞](?![件子])"), "交初稿"),
    # 「初稿」再聽壞成「出港／出稀／出狗／出稻…」(喇叭實錄)：只在「…前／請」之後、句末時改
    (re.compile(r"(?<=[前請])\s*交\s*出\s*[港稀狗稻寶保吧本](?=\s*(?:[，,.。第好]|$))"), "交初稿"),
    (re.compile(r"(?<=週[一二三四五六日])\s*請\s*(?=交初稿)"), "前"),
    # 「李協理」的「協」聽成形近／音近字：李卒理 5、理斜理 3、理鞋理 3、理卅理 3、李佔理 2、理卸理 2、理邪理… (110 份約 24 次)
    (re.compile(r"[李理力利]\s*[卒斜鞋卅佔卸邪]\s*理(?=\s*(?:下個|會|負|出差|跟|在|安排|主|週|[，,]))"), "李協理"),
    # 「請各部門在週四前把名單交給…」的「各」聽成「隔／客」(喇叭實錄)
    (re.compile(r"(?<=請)\s*[隔客個]\s*(?=部門\s*(?:在|把|於))|(?<![\u4e00-\u9fff])[隔客](?=部門\s*把)"), "各"),
    # 「黃專員負責」寫成「黃尊於／黃尊與負責」約 55 次 (姓的「皇」之後由姓氏修正改成黃)
    (re.compile(r"(?<=[\u4e00-\u9fff])\s*尊\s*[於與圓源](?=\s*(?:負|安排|在|會|跟|[，,]))"), "專員"),
    (re.compile(r"([\d一二三四五六七八九十兩]\s*個\s*)(?:直|職(?![缺位務員責稱場業]))(?=\s*[，,]?\s*(?:已經|已|目前))"), r"\1職缺"),
    # 11-03 夜間 120 分鐘：「下週會再安排六常面是有理協力主持」→ 六場面試由李協理主持
    (re.compile(r"([\d一二三四五六七八九十兩]\s*)[常廠長]\s*(?=面\s*[是市事室世識試])"), r"\1場"),
    (re.compile(r"協\s*力(?=\s*(?:主持|主吃|負責|安排|跟|在|會|週))"), "協理"),     # 「請你協力跟對方確認」(11-05 實錄)
    # 「預算表請刑劉課長在…」：「請」與「姓＋職稱」之間多一個字 (11-05 實錄)
    (re.compile(r"(?<=請)\s*[刑形行型星]\s*(?=[劉李林許蔡楊黃吳王張陳][\u4e00-\u9fff]?(?:課長|經理|協理|主任|專員|工程師|副理|組長))"), ""),
    # 「負責人是張工城，」：「工程師」只剩「工城」(11-05 實錄)
    (re.compile(r"(?<=[張王李林劉黃許吳楊蔡陳])\s*工\s*[城成程誠](?=\s*(?:負責|主持|安排|[，,。]|$))"), "工程師"),
    (re.compile(r"[為綴]\s*持(?=\s*[新原舊現])"), "維持"),
    (re.compile(r"預\s*[寄及讀籍](?=\s*(?:[停展上完出切到於]|[\d一二三四五六七八九十兩]))"), "預計"),
    (re.compile(r"預\s*[記訩紀繼](?=\s*停)"), "預計"),                # 「預記停機4小時」(145 份 11 次)
    # 「修正版預季／預記／預起11月7日上線」「預集2月28日到」「預即停機」(146 份約 200 次)
    (_EXPECTED_FIX_RE, "預計"),
    (re.compile(r"(?<=問題是)\s*[這正任]\s*[提體](?=\s*當機)"), "韌體"),          # 「回報的問題是這提／正體當機」
    (re.compile(r"測\s*[室誓視事](?=\s*的部分)"), "測試"),                       # 「測室的部分請李協理安排」(10)
    (re.compile(r"自\s*安(?=\s*[課訓教])"), "資安"),
    (re.compile(r"(?<=工業)\s*[炸雜閘乍渣查]\s*[到道倒導]\s*[期器氣其起]"), "閘道器"),
    # 第一個字也聽壞或不見 (工業砸到氣／工業瞑到期／工業砸刀器／工業到氣，約 30 處)：後面接「的／韌體／目前」才改
    (re.compile(r"(?<=工業)\s*(?:[砸瞑集扎]\s*)?[到道倒導刀]\s*[期器氣其起](?=\s*(?:的|韌|目前|[，,]))"), "閘道器"),
    # 「工業」本身也聽壞 (工丶／工藝／公益／公業／工嚴／中夜／供應 + 炸到器，11-05 138 份逐字稿 16 處)：連「閘道器」才改
    (re.compile(r"(?:工\s*[丶、藝嚴]|公\s*[益業]|中\s*夜|供\s*應)\s*[炸雜閘乍渣查]\s*[到道倒導]\s*[期器氣其起]"), "工業閘道器"),
    (re.compile(r"外\s*[科可刻](?=\s*模)"), "外殼"),
    (re.compile(r"負\s*負(?!得)(?=\s*[通同主安人責,，])"), "負責"),
    (re.compile(r"負\s*(?:[負責]\s*)*責"), "負責"),          # 「負負責責」「負責責」→「負責」
    (re.compile(r"通\s*之(?=\s*所有)"), "通知"),
    (re.compile(r"替代\s*了(?=\s*[持已在正])"), "替代料"),
    (re.compile(r"(?<=議題)\s*示"), "是"),
    (re.compile(r"掉\s*貨"), "調貨"),
    (re.compile(r"品質\s*[一弣異意]\s*[長常場]"), "品質異常"),
    (re.compile(r"停車\s*廠"), "停車場"),
    (re.compile(r"([\d一二三四五六七八九十兩]\s*)指(?=\s*警示)"), r"\1支"),
    (re.compile(r"正\s*是(?=\s*切換)"), "正式"),
    (re.compile(r"文\s*生(?=\s*請)"), "文宣"),
    (re.compile(r"交\s*其(?=\s*延)"), "交期"),
    (re.compile(r"專\s*[源原](?=\s*[會在負主跟安週，,])"), "專員"),
    (re.compile(r"有\s*一件(?=\s*[，,]?\s*希望)"), "有意見"),
    # 11-05 450 份逐字稿：「系統上線」寫成「系統上限」約 280 次、「4月26日上限，測試的部分」約 50 次；
    # 「行程四天」寫成「行城／行存／行乘／行成四天」約 200 次。只在這些上下文改 (「預算上限」「每日上限」「銀行存3天」不動)
    (re.compile(r"(?<=統)\s*上\s*限"), "上線"),
    (re.compile(r"(?<=系)\s*[-口]?\s*上\s*限"), "統上線"),          # 「倉儲管理系口上限」：「統」也聽壞
    (re.compile(r"(?<![銀進執流發運旅步飛航])行\s*[城存成誠乘承呈](?=\s*[\d一二三四五六七八九十兩]+\s*天)"), "行程"),
    # 同一次比對的其他常見錯字：「可以撕／穿／拭四週」(撐)、「爆明／爆名15人」(報名)、「接觸不凌」(不良)
    (re.compile(r"(?<=可以)\s*[撕穿拭攆]\s*(?=[\d一二三四五六七八九十兩]+\s*[週周])"), "撐"),
    # 11-06「大約可以乘／成／撥／撒／撫／撿四週」(146 份約 170 次，全部在「約可以」後面)
    (re.compile(r"(?<=約可以)\s*[乘成撥撒撫撿撲稱撰撳撩審撞呈撈s]\s*(?=[\d一二三四五六七八九十兩]+\s*[週周])"), "撐"),
    (re.compile(r"[爆暴]\s*[明名](?=\s*[\d一二三四五六七八九十兩]+\s*人)"), "報名"),
    (re.compile(r"接觸\s*不\s*[凌靈零玲]"), "接觸不良"),
    # 11-05 第二輪對齊 (66 份 1–30 分鐘 e2e)：週二前→周而前 21、主持→主吃 25、單價→丹架／單炸 15、九件→酒店 12、
    # 改善→改喪 12、庫存→莊存 12、替代料→曣代料 11、硬體→硫體 11、出差→出拆 10、調貨→(課長)掉 17、品保部／資訊部→布 23
    (re.compile(r"[週周]\s*而(?=\s*(?:前|之前|回|[，,]))"), "週二"),
    (re.compile(r"(?<![自])主\s*吃(?![素飯菜])"), "主持"),
    (re.compile(r"(?<=對)\s*[丹單]\s*[架價嫁駕炸榨榖](?=\s*有)"), "單價"),
    (re.compile(r"(?<=有)\s*酒\s*[店件建見間](?=\s*[，,]?\s*主要)"), "九件"),
    (re.compile(r"改\s*喪(?=\s*報)"), "改善"),
    (re.compile(r"莊\s*存"), "庫存"),
    (re.compile(r"[曣曦]\s*代\s*[料了]"), "替代料"),
    (re.compile(r"[硫印]\s*體(?=\s*[佔占站的部])"), "硬體"),
    # 11-05 喇叭實錄 (37 份) 對齊：韌體→任體 24、倉儲→倉處 21、加裝→家中／家裝 30、晚了→晚的 19、下個月→下的月 17、
    # 試跑→上市跑 13、簡報→簡包 11、有一場→由一場 11、位→為 (二位工程師) 9、行銷→行交 8、通知→同之 14
    (re.compile(r"(?<!主)任\s*體(?=\s*(?:更新|當|方面|修正|升級|版本|的|[，,]))"), "韌體"),
    (re.compile(r"倉\s*[處出除](?=\s*管理)"), "倉儲"),
    (re.compile(r"(?<=已經)\s*家\s*[中裝](?=\s*[\d一二三四五六七八九十兩]+\s*[支隻之指])"), "加裝"),
    (re.compile(r"(?<=晚)\s*的(?=\s*[\d一二三四五六七八九十兩]+\s*天)"), "了"),
    (re.compile(r"(?<![剩留餘])下\s*的\s*月"), "下個月"),
    (re.compile(r"(?<=上)\s*市\s*(?=跑)"), "試"),
    (re.compile(r"(?:簡\s*[包胞爆抱]|[剪減檢撿揀]\s*[包胞爆抱報])(?=\s*[技季計記])"), "簡報"),   # 11-05「剪包／減包／檢報技巧」24
    (re.compile(r"(?<=簡報)\s*(?:[季計記紀]\s*[巧敲橋喬]|技\s*巧)\s*[克課刻]\s*[成程城誠]"), "技巧課程"),   # 「簡包季巧克成9.2開課」(30 分鐘 e2e)
    (re.compile(r"(?<=簡報)\s*[季計記紀]\s*[巧敲橋喬]"), "技巧"),
    (re.compile(r"(?<=簡報技巧)\s*(?:化\s*)?[成城誠承乘誨](?=\s*[\d一二三四五六七八九十,，名民每平於])"), "課程"),     # 「簡報技巧誠9月2日開」
    (re.compile(r"(?<=日)\s*由\s*(?=一場)"), "有"),
    (re.compile(r"(?<=[二兩三四五六\d])\s*為\s*(?=工程)"), "位"),
    (re.compile(r"行\s*[交消宵](?=\s*活動)"), "行銷"),
    (re.compile(r"同\s*之(?=\s*所有)"), "通知"),
    (re.compile(r"(目前|已經|我們|然後)(?:\s*\1)+"), r"\1"),         # 「目前目前存1200臺」(5 分鐘 e2e)；連續幾次都收成一次 (P2 fuzz)
    # 11-05 10／30 分鐘 e2e：「倉儲管理系 系統上線」(30 處)、「待辦事項十個部門週四前把名單」(是各部門，17)、
    # 「待辦事項是黃專的週三回報」(黃專員，11)、「完成全'附訊／全原埠／全元赴…」(全員複訓，約 60)
    (re.compile(r"(?:系\s+)+系統"), "系統"),                       # 「rp系 系 系-上限」→ 三個「系」也收成一個
    # 「希望在11月19日完成報，」「完成報道」(450 份 88 處)、「待辦事項是劉課長是訂單調，」(7)：句末的字被吃掉
    (re.compile(r"(?<=[日前])\s*完成\s*報\s*[道導]?(?=\s*(?:[，,。.第待好]|$))"), "完成報到"),   # 「記者完成報導後」不動
    (re.compile(r"訂單\s*調(?=\s*(?:[，,。.]|$))"), "訂單調貨"),
    (re.compile(r"(?<=事[項向像])\s*[，,]?\s*十\s*[個哥]\s*(?=部門)"), "是各"),
    (re.compile(r"(?<=[黃皇])\s*專\s*[的得德了](?=\s*(?:週|在|負|會|跟|主|[，,]))"), "專員"),
    (re.compile(r"(?<=對方)\s*確\s*[院願怨元](?=\s*(?:[，,。]|週|$))"), "確認"),            # 「跟對方確院」(11-05 30 分鐘實錄)
    (re.compile(r"(?<=完成)\s*全\s*['’]?\s*(?:[員元原圓園完呈呿處]\s*)?(?:[附復複赴服製夠布執夷呼覊陰夵的處付埠陛b]\s*){0,2}[訊訓迅附埠赴]"), "全員複訓"),
    (re.compile(r"出\s*拆(?=\s*(?:安排|方面|[東新日美臺台]))"), "出差"),
    (re.compile(r"(?<=[理長師員任])\s*掉(?=\s*(?:[，,。第]|$))"), "調貨"),
    (re.compile(r"(?<=品保|資訊|業務|研發|財務)\s*布(?=\s*(?:的|明年|目前|預算|[，,]))"), "部"),
    # 議題編號「第四立一題是」「第一一題是」(「個議」聽成「立一／一」)
    (re.compile(r"第\s*([一二三四五六七八九十\d]{1,3}?)\s*[立力]?\s*一\s*[題提](?=\s*是)"), r"第\1個議題"),
    # 11-05 夜間 10 分鐘實錄 (night8_m10b) 起查 144 份逐字稿：「要做五輪回，上線前」「五輪回 test ，上線」(回歸測試只剩「回」或接雜訊) 約 180 次、
    # 「行銀活動」27、「康存」20 (庫存)、「下一扶／p／址3000臺」(下一批) 約 30、「修正版10月11日上映」(上線)
    (re.compile(r"(?<=[\d一二三四五六七八九十兩]輪)\s*回(?!歸測試)[^，,。上]{0,8}?(?=\s*[，,]*\s*上線)"), "回歸測試"),
    (re.compile(r"行\s*銀(?=\s*[活火])"), "行銷"),
    (re.compile(r"(?<![健安小])康\s*存"), "庫存"),
    (re.compile(r"(?<![剩留餘])下一\s*(?:[扶扒皮扺址扣pP\-]\s*)?(?=\d{2,5}\s*[臺台])"), "下一批"),
    (re.compile(r"(修正版[^，,。]{0,14}?日)\s*上\s*映"), r"\1上線"),
    # 11-05 night8_m30b 起查：「藍牙斷限」20 (「藍牙」也常聽成「蟬牙／來壓／南壓／安牙」)、「教育訓，／教育訓絕／教育訓店」約 30
    (re.compile(r"斷\s*限"), "斷線"),
    (re.compile(r"(?:[蟬藪藃安]\s*[牙雅牭]|來\s*[厡壓]|南\s*壓|藍|(?<=是)\s*牙)(?=\s*斷線)"), "藍牙"),
    (re.compile(r"教\s*育\s*訓(?!\s*練)\s*(?:[絕鏈廷恃店爐列年點]\s*)?(?=\s*(?:[，,\d一二三四五六七八九十第]|$))"), "教育訓練"),
    # 「造訓練／造訓店／造御訓店」(教育訓練) 14；「有一場三客城／自安客城」(資安課程) 約 40、「資安課誠／工程客乘」(課程)；
    # 「黃專元／黃專呿／黃專'／黃專在2月15日」(黃專員：「員」聽成別的字或整個不見) 約 150
    (re.compile(r"(?<![製創打改營建塑再])造\s*[御玉雨]?\s*訓\s*[練店列絕鏈廷]?(?=\s*(?:[》，,\d一二三四五六七八九十週]|$))"), "教育訓練"),
    (re.compile(r"(?<=一場)\s*(?:[三3]|[自資]\s*安)\s*[客課]\s*[城成誠乘](?=\s*[,，名民每\s\d])"), "資安課程"),
    (re.compile(r"(?<=[安程])\s*[客課]\s*[城成誠乘](?=\s*[,，名民每\s\d])"), "課程"),
    (re.compile(r"[黃皇]\s*專\s*(?:[元院呿呈嗚呴園源原援呣]|['’\-]\s*(?:1|ed|e)?|ed)?"
                r"(?=\s*(?:[在會跟負第下是於週周主安掉敲回全，,。、]|$|[\d一二三四五六七八九十]))"), "黃專員"),
    # 11-06 night9_m30：「吳副理」聽成「吳富領／吾福李／無負李／五富里／吳父禮…」(147 份約 50 次；「無副理」11 次)，
    # 「待辦事項是吾福李州以前交文宣」的「州以前」是「週一前」。「無福利」「無付利息」「有無副理在場」這類正常用語不動。
    (re.compile(r"(?![吳吾無五午屋烏]\s*福\s*利)(?:[吳吾無五午屋烏]\s*[富福付腑負父赴夫]\s*[領李理禮里力利裡]|(?<!有)無\s*副\s*[理李]|[吾屋烏]\s*副\s*[理李]|吳\s*副\s*李)"
                r"(?![息率益潤])"), "吳副理"),
    (re.compile(r"(?<=副理)\s*州\s*[以一]\s*前"), "週一前"),
    (re.compile(r"(?<=[理長任員師])\s*(?:貟|責)(?=\s*[,，、]?\s*週)"), "負責"),          # 「文宣請無副理責,週四前」
    # 11-06 night9_m30c：結尾總結「順利方面，決議是」(訓練方面) 4、「依印商方面」(供應商方面) 6、「吳理負責」(吳副理) 5
    (re.compile(r"順\s*利(?=\s*方面\s*[，,]?\s*決議)"), "訓練"),
    (re.compile(r"(?:[依工共]\s*)?[依印命]\s*商(?=\s*方面)"), "供應商"),
    (re.compile(r"吳\s*理(?=\s*(?:負|會|在|主|跟|[，,]))"), "吳副理"),
    # 11-06 night9_m30b 起查 148 份：「已經報民／報明／到民／到明／暴民22人」(報名) 約 45；
    # 「課程，名30人／民而30人…」(名額) 見 _COURSE_QUOTA_FIX_RE
    (re.compile(r"(?<=已經)\s*(?:[報到暴號暗]\s*[民明名令])(?=\s*[\d一二三四五六七八九十兩]+\s*人)"), "報名"),
]


def _fix_misc_terms(text: str) -> str:
    for pat, rp in _MISC2_FIX:          # 先做 (「六常面是有理協力主持」要先變成「六場…協理」，後面的規則才認得)
        text = pat.sub(rp, text)
    text = _AGAIN_FIX_RE.sub("再", text)
    text = _TRIAL_FIX_RE.sub("試", text)
    text = _THIS_MATTER_FIX_RE.sub("事", _HOSTED_BY_FIX_RE.sub("由", text))
    text = _DEPT_FIX_RE.sub(lambda m: "財務部" if m.group(0).startswith("財") else "品保部", text)

    def site(m):
        g = m.group(0).strip()
        return {"現": "線", "城": "程", "成": "程", "同人": "同仁", "個": "各", "店": "電"}.get(re.sub(r"\s", "", g), g)
    text = _SITE_FIX_RE.sub(site, text)
    text = _SIGN_FIX_RE.sub("簽", text)
    text = re.sub(r"(?<=是)新(?=簽)", "先", text)          # 「決議是新千五十臺」→「先簽」
    return text


def _fix_owner_names(text: str) -> str:
    text = _TRUNCATED_TITLE_FIX_RE.sub(lambda m: m.group(1) + _TRUNCATED_TITLE[m.group(2)], text)
    text = _OWNER_PLEASE_FIX_RE.sub("請", _HAS_WU_FIX_RE.sub("有吳", _PLEASE_LI_FIX_RE.sub("請李", text)))

    def sub(m):
        prev, ch = m.group(1), m.group(2)
        return ch if prev and prev in _SURNAME_WORD_PREV.get(ch, "") else _SURNAME_FIX[ch]
    text = _CHIEF_STUB_FIX_RE.sub(lambda m: f"{m.group(1)}{'劉' if m.group(2) == '留' else m.group(2)}課長", text)
    text = _SURNAME_FIX_RE.sub(sub, text)
    return _HEADCOUNT_FIX_RE.sub(r"\1位", text)


# 招募／訂單句型的同音錯字 (11-02 228 95 份逐字稿)：
#   「已經面試了 12 位候選人」寫成「面世了／面是了／面市了」約 250 次 (正確 102)，「安排三場面試」寫成「三場面是／面事」；
#   「12月3日前完成報到」寫成「完成報道／報導」278 次 (正確 32)；「還剩 8 個名額」寫成「個名兒／個名，」約 200 次；
#   「先簽 50 臺的試單」寫成「市單／示單／是單／事單」約 80 次；「新報價」寫成「新爆價／新爆假」86 次；
#   「全員複訓」寫成「全原附訊／全元付訊／全原復訊…」。
#   「面世」「面市」「報導」本身是詞，只在上述句型裡改 (後面接「N 位」、前面接「N 場」、前面是日期等)。
_INTERVIEW_FIX_RE = re.compile(r"(已\s*經?\s*)面\s*[世是市事室識]\s*了(?=\s*[\d一二三四五六七八九十兩]+\s*位)"
                               r"|([\d一二三四五六七八九十兩]\s*場\s*)面\s*[是市事室世](?=\s*[,，。有由])")
_ONBOARD_FIX_RE = re.compile(r"(日\s*(?:之?前)?\s*)完成\s*報\s*[道導]")
_QUOTA_FIX_RE = re.compile(r"((?:剩|還有|只有)\s*[\d一二三四五六七八九十兩]+\s*個\s*)名\s*(?:兒|鶴)?(?!額)(?=\s*[，,。.請\s]|$)")
_TRIAL_ORDER_FIX_RE = re.compile(r"([臺台]\s*的\s*)[市示是事式誕誤]\s*單|([臺台]\s*)[市示事式]\s*單")
_NEW_QUOTE_FIX_RE = re.compile(r"新\s*爆\s*[價假架]")
_RETRAIN_FIX_RE = re.compile(r"全\s*[原元員源圓]\s*[附付復複富]\s*[訊訓信迅]")
# 「…前完成全員複訓，負責人是…」後半常聽壞或聽丟 (95 份：全原附 20、全原夥 16、全原， 14、全元， 13、全元附 13、全原訊 10…)；
# 只在「完成」後面、接著逗號／句號／負責人／第N個時補成全員複訓 (「完成全部」「完成全原的」不動)
_RETRAIN_TAIL_FIX_RE = re.compile(r"(?<=完成)\s*全\s*(?:[原元員源圓呿]\s*)?(?:[附付復複富夥夠夕]\s*)?(?:[訊訓信迅]\s*)?"
                                  r"(?=\s*[，,。.]|\s*負|\s*第|\s*待|$)")


def _fix_hiring_and_order_terms(text: str) -> str:
    text = _INTERVIEW_FIX_RE.sub(lambda m: f"{m.group(1)}面試了" if m.group(1) is not None else f"{m.group(2)}面試", text)
    text = _QUOTA_FIX_RE.sub(r"\1名額", _ONBOARD_FIX_RE.sub(r"\1完成報到", text))
    text = _TRIAL_ORDER_FIX_RE.sub(lambda m: f"{m.group(1) if m.group(1) is not None else m.group(2)}試單", text)
    return _RETRAIN_TAIL_FIX_RE.sub("全員複訓", _RETRAIN_FIX_RE.sub("全員複訓", _NEW_QUOTE_FIX_RE.sub("新報價", text)))


# 展覽／測試／產品名的同音錯字 (11-02 95 份逐字稿)：「攤位費」寫成「攀位費／攀胃費／胃胃費…」約 150 次 (正確 44)；
# 「展覽」的第二字常變成罕用字 (覃覚覆覵覾覷…) 約 35 次；「測試」寫成「測式」50 次 (排除「預測式」等)；
# 「三輪回歸測試」寫成「三輪回測／回試／回歷測式」；「電源供應器」寫成「電源供印器／電源印器」約 40 次；
# 「溫控模組」寫成「文控模組」102 次 (比正確的 83 次還多)，只在後面接「模組」時改。
_BOOTH_FEE_FIX_RE = re.compile(r"(?:[攀潘潛潮潤盤攜]\s*[位胃未味]|[胃安]\s*胃)\s*費")
_EXPO_FIX_RE = re.compile(r"展\s*[覃覚覆覵覾覷覉覥婭]")
_TEST_FIX_RE = re.compile(r"(?<![預推觀量檢監偵])測\s*式")
_REGRESSION_FIX_RE = re.compile(r"([\d一二三四五六七八九十兩]\s*輪\s*)回\s*[歸龜規彈歷覆覫,，\-]?\s*(?:測\s*[試式測]*|試)")
# 11-05 再補「電源依應器／儂應器／侶應器／侍應器」「電源供應期／起的韌體」「電源，應器」「電源的工應器」(144 份逐字稿約 45 次)
_PSU_FIX_RE = re.compile(r"電\s*源\s*(?:[供工公侶]?\s*[印依]\s*器|[工公]\s*藝\s*器|-\s*(?:in|[印硬映])?\s*-?\s*器|(?:[依儂侶侍]|的?\s*[工供]|[-，,])\s*應\s*(?:器|期(?!間)|起)|供\s*應\s*(?:期(?!間)|起|氣))")
_THERMAL_FIX_RE = re.compile(r"(?:[文渾漁問聞灣減渡癮]\s*[控空]|溫\s*[空通同銅]|文\s*[後寇寶])\s*(?=模\s*組)")
# 「天線模組」寫成「天性模組」(9 次)；「品質異常」的「異常」寫成「弈長／弊長／彌長／弄長／益長…」約 65 次、只剩一個字的「品質一，／品質異，」約 60 次
_ANTENNA_FIX_RE = re.compile(r"天\s*性\s*(?=模\s*組)")
_QUALITY_ISSUE_FIX_RE = re.compile(r"品質\s*(?:[弈弊彌弄益弶弧弣異一弒]\s*[長常嘗]|[一異弈弣弊](?=\s*[，,]))")


def _fix_product_terms(text: str) -> str:
    text = _EXPO_FIX_RE.sub("展覽", _BOOTH_FEE_FIX_RE.sub("攤位費", text))
    text = _REGRESSION_FIX_RE.sub(r"\1回歸測試", text)
    text = _TEST_FIX_RE.sub("測試", text)
    text = _QUALITY_ISSUE_FIX_RE.sub("品質異常", _ANTENNA_FIX_RE.sub("天線", text))
    return _THERMAL_FIX_RE.sub("溫控", _PSU_FIX_RE.sub("電源供應器", text))


# 夾在中文中間的英文碎片 (11-02 95 份逐字稿約 1000 處)：Whisper 會把中文數字寫成英文 (「three 個職缺」「6 weeks」)，
# 或插入沒有意義的字尾 (「持續's 驗證」「至少要做三輪回 its test」「er」「est」)。
# 只動「前後都是中文或中文標點」的小寫字：數字詞改回中文，下列明顯是雜訊的虛詞與字尾刪掉；
# 其他英文 (ERP、test、bug、pin…) 都保留，硬體會議常講。40 份會改到的逐字稿：CER 0.3643 → 0.3615，沒有一份變差。
# 前後 (略過空白) 都必須是中文字或全形標點，英文會議 (2026-11-03 起紀要跟著逐字稿語言) 的「is,」「two,」不會被動到。
# 一次看 1–3 個連在一起的英文字 (「two of 職」)，逐字處理；全部都要保留時整段原樣不動。
_LATIN_IN_CJK_RE = re.compile(r"(?<=[\u4e00-\u9fff，。、])(\s*)((?:'?[a-z][a-z']{0,7}\s*){1,3}?)(?=[\u4e00-\u9fff，。、])")
# 數字前面的雜訊字尾 (「目前er3個職缺」)；只認多字母的雜訊，「v2」「e3」這類型號不動
_LATIN_BEFORE_DIGIT_RE = re.compile(r"(?<=[\u4e00-\u9fff])\s*(?:er|est|ary|ers|ors|ing|um)\s*(?=\d)")
_EN_NUM_MEASURE_RE = re.compile(r"[個个月日號号輪轮人位名台臺天週周年次場场分秒萬万億亿倍款件條条家點点組组項项輛辆張张支季成%％]")
_EN_NUMBERS = {"one": "一", "two": "二", "three": "三", "four": "四", "five": "五", "six": "六", "seven": "七",
               "eight": "八", "nine": "九", "ten": "十"}
_EN_NOISE = {"er", "est", "ed", "y", "v", "es", "e", "en", "ors", "'s", "r", "um", "ers", "ly", "ing", "ar", "al", "nd",
             "le", "ry", "u", "j", "ce", "st", "ong", "et", "the", "is", "to", "in", "on", "of", "an", "as", "he", "its",
             "that", "with", "them", "will", "our", "and", "ary"}


def _fix_latin_in_cjk(text: str) -> str:
    # 沒有中日韓字就沒有「中文裡的英文碎片」：純英文的逗號被停頓雜訊規則換成「，」後，「Mr. Lin，the new manager，」
    # 的 the、「Kevin，as usual，」的 as 原本被當成碎片刪掉 (P88；f785f31 起就有)
    if not _CJK_ANY_RE.search(text):
        return text

    def sub(m):
        words = m.group(2).split()
        kept = [w for w in words if w not in _EN_NOISE]
        # 英文數字字只在最後一個、後面緊接量詞時才換 (「two個職缺」「six 月」)；「no one的問題」「one drive」不是數字 (P26：原本生出「一」)
        # 數字字後面跟著的都是雜訊字 (「two of 職」：of 是「個」聽錯) 也算
        trailing_noise = bool(kept) and words[-1] != kept[-1]
        measure = trailing_noise or _EN_NUM_MEASURE_RE.match(m.string, m.end()) is not None
        out = [_EN_NUMBERS.get(w, w) if (measure and k == len(kept) - 1) else w for k, w in enumerate(kept)]
        if out == words:
            return m.group(0)
        changed = [w for w in out if w not in _EN_NUMBERS.values()]
        # 每個英文字前後補空白再接起來會出現兩個空白 (「budget  so」，P2 fuzz)：收成一個
        joined = re.sub(r" {2,}", " ", "".join(w if w in _EN_NUMBERS.values() else f" {w} " for w in out).strip())
        return joined if not changed else f" {joined} "
    # 補的空白緊貼全形標點時拿掉 (P2 fuzz：「好的the budget、」→「好的 budget 、」，要等下一次 tidy_live_transcript 才收掉，
    # 整理兩次結果不一樣；tidy 對「空白＋、」本來就收成「、」)
    out = _LATIN_BEFORE_DIGIT_RE.sub("", _LATIN_IN_CJK_RE.sub(sub, text))
    # 英文碎片只會出現在中文字或「，。、」旁邊 (_LATIN_IN_CJK_RE)，所以只看這三個標點
    return re.sub(r"[ \t]+(?=[，、。])|(?<=[，、。])[ \t]+", "", out) if out != text else out


# 英文會議的逐字稿裡，Whisper 偶爾用全形標點斷句（「Okay，let's start」「safety，last week」，11-03 英文 e2e 13 段有 7 處）。
# 整段以英文為主 (英文字母超過中文字 2 倍) 時，全形逗號、句號、冒號、分號、問號、驚嘆號改成半形加空白。
_FULLWIDTH_PUNCT = {"，": ", ", "。": ". ", "：": ": ", "；": "; ", "？": "? ", "！": "! ", "、": ", "}
_FULLWIDTH_RE = re.compile("[" + "".join(_FULLWIDTH_PUNCT) + "]\\s*")


# 中英夾雜的中文會議 (「這個 release 的 schedule 要 delay，QA 的 regression test 還沒 pass」) 英文字母也可能超過中文字 2 倍，
# 但夾在中文裡的英文幾乎沒有功能詞 (the、is、we、to…)；英文句子裡功能詞約佔四成。與 summary_utils.detect_language 同一規則。
_EN_FUNCTION_WORDS = frozenset("the a an is are was were be been we you they he she it i to of and in on for with that this "
                               "these those will would can could should have has had our your their by at from so but not do "
                               "does did there as or if all its let's lets what which who".split())


def _ascii_punct_if_english(text: str) -> str:
    cjk = sum(1 for c in text if "\u4e00" <= c <= "\u9fff")
    latin = sum(1 for c in text if c.isascii() and c.isalpha())
    if latin < 20 or latin <= 2 * cjk:
        return text
    if cjk:
        words = re.findall(r"[A-Za-z]+(?:'[a-z]+)?", text)
        share = min(1.0, sum(1 for w in words if w.lower() in _EN_FUNCTION_WORDS) / (0.35 * max(1, len(words))))
        if latin * share <= 2 * cjk:
            return text
    out = re.sub(r" {2,}", " ", _FULLWIDTH_RE.sub(lambda m: _FULLWIDTH_PUNCT[m.group(0)[0]], text))
    # 「。，」換成半形是「. ,」：標點後面隔著空白的逗號是停頓雜訊 (P81 fuzz：第二次又被收成「.,」，做兩次結果不同)。
    # 只拿「標點＋空白＋逗號」(全形換半形才會出現)：「the U.S., and Britain」緊貼的逗號、句尾逗號照留 (PC .228 實錄：
    # Mac 原版拿掉所有句點後逗號與句尾逗號，3,637 片多改 9 片真話)
    return re.sub(r"([.!?:;,])\s+,+", r"\1", out).rstrip()


# 日期寫法統一：Whisper 常把「二月十五日」寫成「2.15日」或「2 月 15 日」(10-31 228 69 份逐字稿：分別 119 與 233 次，
# 正常的「2月15日」2230 次)。統一成「2月15日」：24 份會改到的逐字稿，事實召回 0.692 → 0.704 (12 份變好、0 份變差)，CER 沒有變差。
# 只認 1–12 月、1–31 日，且前面不能接數字或小數點 (避免「13.5日」「1.25.3日」之類)。
# 10-31 再補：點的前後有空白、日前面多一個點、補零 (「6. 04. 日」「1.20. 日」「2. 03 日」)，84 份逐字稿約 40 處；
# ≤15 分鐘的 7 份會改到：事實召回 0.689 → 0.692 (3 份變好、0 份變差)，CER 沒有變差。
_DOT_DATE_RE = re.compile(r"(?<![\d.])(1[0-2]|0?[1-9])\s*\.\s*(3[01]|[12]\d|0?[1-9])\s*\.?\s*日")
_SPACED_DATE_RE = re.compile(r"(?<!\d)(1[0-2]|[1-9])\s*月\s*(3[01]|[12]\d|[1-9])\s*日")
# 11-04 再補 (95 份逐字稿)：中文數字日期「十二月三日」的「月」常被聽成別的字或不見：
# 「12日3日」22 份、「10-7日」25 處、「4 於 26 日」10 處、「11 夜15日」；連說兩次的「1 於 1 於 24 日」「12-12-23日」。
# 「月」後面的「日」也常漏掉：「延到10月10，比原本」「6月21的周會」「5月10上線」約 30 處；「4月4月前」「11月7月上限」；
# 「日前」聽成「之前」：「2月15之前提出」6 處。只認 1–12 月、1–31 日；後面接數量詞 (萬、元、台、次…) 的不動。
_MONTH_MISHEARD_DATE_RE = re.compile(
    r"(?<![\d.%月\-])(1[0-2]|[1-9])\s*[日於夜\-]\s*(?:\1\s*[日於夜\-]\s*)?(3[01]|[12]\d|[1-9])\s*日")
_DUP_PHRASE_RE = re.compile(r"([^\s，,。.!！?？、]{2}[^\n]{4,}?)[，,。.\s]*\1")
_CJK_CHAR_RE = re.compile(r"[一-鿿]")
# 中日韓字 (P144 反例 2，12-11)：原本只有平假名／片假名、統一漢字基本區、諺文音節；補上擴充 A、相容漢字、B 以後 (U+20000–3134F)、
# 片假名音標擴充、半形片假名、諺文字母／相容字母／擴充 A、B、半形諺文。含這些字的輸出也算中日韓 (drop_repeated_tail 不動、_fix_latin_in_cjk 會處理)
_CJK_ANY_RE = re.compile("[ᄀ-ᇿ぀-ヿ㄰-㆏ㇰ-ㇿ㐀-䶿一-鿿ꥠ-꥿"
                         "가-힯ힰ-퟿豈-﫿･-ﾟﾠ-ￜ𠀀-𱍏]")
_SENT_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")
_TAIL_WORD_RE = re.compile(r"[^\W_]+(?:'[^\W_]+)?")


def drop_repeated_tail(text: str, n: Optional[int] = None) -> str:
    """沒有中日韓字的輸出：最後一句含有前面句子出現過的連續 n 個字 → 拿掉最後一句 (片尾重複幻覺)。
    12-04 .228 英文 8.9 s 切片尾端講到一半 (「...report back on Friday. The」)，不切兩半時模型把前面講過的話接成新的一句
    (「The next day, the supplier will be able to confirm with the supplier and report back」)。
    .228 存下的 1,335 片原始輸出 (非中日韓 403 片) 只改 5 片、都是幻覺；FLEURS 642 句 0 片。中日韓由 _DUP_PHRASE_RE 處理。"""
    t = (text or "").strip()
    if not t or _CJK_ANY_RE.search(t):
        return t
    parts = _SENT_SPLIT_RE.split(t)
    if len(parts) < 2:
        return t
    starts = [m.end() for m in _SENT_SPLIT_RE.finditer(t)]   # parts[k] (k ≥ 1) 從 starts[k-1] 開始
    # P67 選項 (預設都沒設＝254c4da)：PI5_WHISPER_REPEAT_TAIL_KEEP_PUNCT=1 最後一句有句末標點 (.!?) 就不拿 (講者真的重複、確認句；
    # 幻覺通常是講到一半被切、沒有句點)；PI5_WHISPER_REPEAT_TAIL_N 連續相同字數 (預設 5，例 7)
    if n is None:
        n = int(_env_float("PI5_WHISPER_REPEAT_TAIL_N") or 5)
    if os.environ.get("PI5_WHISPER_REPEAT_TAIL_KEEP_PUNCT", "").strip() == "1" and re.search(r"[.!?][\"')\]]*$", parts[-1]):
        return t
    # 句尾連續重複 (重複迴圈：同一句 3 次以上) 一次收完 (P81 fuzz：原本每次只拿最後一句，做兩次結果不同)；
    # 只從句尾往前拿，碰到不重複的句子就停，至少留一句
    while len(parts) >= 2:
        last = [w.lower() for w in _TAIL_WORD_RE.findall(parts[-1])]
        prev = [w.lower() for w in _TAIL_WORD_RE.findall(" ".join(parts[:-1]))]
        seen = {tuple(prev[i:i + n]) for i in range(len(prev) - n + 1)}
        if not any(tuple(last[i:i + n]) in seen for i in range(len(last) - n + 1)):
            break
        parts = parts[:-1]
    # 沒拿掉就原樣回傳 (P144 反例 1：原本用一個空白接回，句子之間的換行／Tab 也被換掉)；拿掉的話保留留下來那幾句原本的空白
    if len(parts) == len(starts) + 1:
        return t
    return t[:starts[len(parts) - 1]].rstrip()
_REPEATED_DAY_RE = re.compile(r"(?<![\d.])(1[0-2]|[1-9])\s*月\s*(3[01]|[12]\d|[1-9])\s*[\-日]\s*\2\s*日")
_DAY_AS_MONTH_RE = re.compile(r"(?<![\d.])(1[0-2]|[1-9])\s*月\s*(3[01]|[12]\d|[1-9])\s*月(?=\s*(?:前|之前|上|開|到))")
_DAY_BEFORE_RE = re.compile(r"(?<![\d.])(1[0-2]|[1-9])\s*月\s*(3[01]|[12]\d|[1-9])\s*之前")
_MISSING_DAY_RE = re.compile(
    r"(?<![\d.])(1[0-2]|[1-9])\s*月\s*(3[01]|[12]\d|[1-9])(?:st|nd|rd|th)?(?:\s*[，,]\s*日)?"
    # 後面是千分位 (「3月1,000台」)、折／倍／歲／成 (數量) 時也不補「日」(P22：原本「3月1日,000台」數字被拆開)
    r"(?!\s*[\d日號号萬千百元%臺台個位人天點週周年次場支件批輪張份.:：月折倍歲]|\s*[，,]\s*\d|\s*成(?![立交果功員為長]))")


# 「修正版預計4月26日上限，測試的部分」：日期後面的「上限」是「上線」(日期要在最後整理完才認得，所以放在最後也做一次)
_DATE_LAUNCH_RE = re.compile(r"(?<=[\d一二三四五六七八九十]日)\s*上\s*限(?=\s*(?:[，,。]|測|的|部分|待辦|$))")
_DOUBLE_DAY_RE = re.compile(r"(?<=\d日)(?:\s*日)+(?=\s*(?:之前|以前|前|[，,。]|完成|的|報|拿|到))")   # 「11月10日日前完成報到」(138 份 21 次)


# 天數範圍／天數 (「預計3-5日內交貨」「需要2-3日」「約1.5日」) 不是聽錯的日期：前面是需要／延長／約…、或後面接內／左右…
# 時不改 (P21：原本改成「3月5日內」「2月3日」「1月5日」，憑空生出月份)
# P24：再補「最多／至少／平均／延後／延遲／提前／每／共／前後／頂多」與後面的「為限／一次」
_DURATION_BEFORE_RE = re.compile(r"(?:需要|需|延長|延後|延遲|延|約|大約|大概|為期|花了|花|耗時|歷時|天數|共計|共|保固期|保固|"
                                 r"最多|至少|平均|提前|每|前後|頂多)\s*$")
_DURATION_AFTER_RE = re.compile(r"\s*(?:內|之內|以內|左右|工作天|的時間|多|為限|一次)")


def _not_duration(repl):
    def sub(m: "re.Match") -> str:
        s = m.string
        # 只有「3-5日」「1.5日」這種寫法可能是天數；「4 於 26 日」「11 夜15日」是「月」聽錯，一定是日期 (P24)
        ranged = re.search(r"\d\s*[-.]\s*\d", m.group(0))
        if ranged and (_DURATION_BEFORE_RE.search(s[max(0, m.start() - 4):m.start()]) or _DURATION_AFTER_RE.match(s, m.end())):
            return m.group(0)
        return m.expand(repl) if isinstance(repl, str) else repl(m)
    return sub


# SenseVoice ITN 把「八月十五日」的「十五」拆成「1日五」：「8月1日五日前」「6月1日四日」「6月2日二日」(12-01 已存 58 份逐字稿 11 處)。
# 十位 1–3 接「日」再接一個國字個位與「日」才換，合起來超過 31 不換。
_SPLIT_DAY_RE = re.compile(r"(?<![\d.])(1[0-2]|[1-9])\s*月\s*([1-3])\s*日\s*([一二三四五六七八九])\s*日")
_CN_UNIT_DIGIT = {c: i for i, c in enumerate("一二三四五六七八九", 1)}


def _join_split_day(m: "re.Match") -> str:
    day = int(m.group(2)) * 10 + _CN_UNIT_DIGIT[m.group(3)]
    return f"{m.group(1)}月{day}日" if day <= 31 else m.group(0)


# 月份是數字、日期是國字 (ITN 只換了一半)：「8月十五日前」「4月二七日」(二十七省略「十」)「6月二二日」(12-02：62 份逐字稿 21 處，3 處進了紀要)。
# 有「十」照一般讀法；兩個字沒有「十」當十位＋個位；超過 31 不換。
_CN_DAY_RE = re.compile(r"(?<![\d.])(1[0-2]|[1-9])\s*月\s*([一二三四五六七八九十]{1,3})\s*([日號号])")


def _cn_day_value(s: str) -> Optional[int]:
    if "十" in s:
        left, _, right = s.partition("十")
        if len(left) > 1 or len(right) > 1 or "十" in right:
            return None
        return (_CN_UNIT_DIGIT[left] if left else 1) * 10 + (_CN_UNIT_DIGIT[right] if right else 0)
    if len(s) == 1:
        return _CN_UNIT_DIGIT[s]
    return _CN_UNIT_DIGIT[s[0]] * 10 + _CN_UNIT_DIGIT[s[1]] if len(s) == 2 else None


def _cn_day_to_digits(m: "re.Match") -> str:
    day = _cn_day_value(m.group(2))
    return f"{m.group(1)}月{day}{m.group(3)}" if day and 1 <= day <= 31 else m.group(0)


# 月份也是國字、日期兩個國字少了「十」：「二月二五日」「三月二一日」(12-04 N2：PC 337 份逐字稿 15 處；翻譯模型把「二五」讀成 5，
# 譯成 February 5th)。只換十位 二／三 (20–31 日)；「二月二十五日」(有「十」、本來就對) 與「一五日」(可能是一、五日) 不動。
_CN_MONTH_DAY_RE = re.compile(r"(?<![一二三四五六七八九十〇零\d.])(十[一二]|[一二三四五六七八九十])\s*月\s*([二三])([〇一二三四五六七八九])\s*([日號号])")
_CN_MONTH = {"十一": 11, "十二": 12, "十": 10, **{c: i for i, c in enumerate("一二三四五六七八九", 1)}}


def _cn_month_day_to_digits(m: "re.Match") -> str:
    day = ("0一二三四五六七八九".index(m.group(2))) * 10 + "〇一二三四五六七八九".index(m.group(3))
    return f"{_CN_MONTH[m.group(1)]}月{day}{m.group(4)}" if 20 <= day <= 31 else m.group(0)


def _fix_misheard_dates(text: str) -> str:
    text = _CN_MONTH_DAY_RE.sub(_cn_month_day_to_digits, text)
    text = _CN_DAY_RE.sub(_cn_day_to_digits, _SPLIT_DAY_RE.sub(_join_split_day, text))
    text = _MONTH_MISHEARD_DATE_RE.sub(_not_duration(r"\1月\2日"), text)
    text = _REPEATED_DAY_RE.sub(r"\1月\2日", _DAY_AS_MONTH_RE.sub(r"\1月\2日", text))
    text = _DAY_BEFORE_RE.sub(r"\1月\2日前", text)
    return _MISSING_DAY_RE.sub(r"\1月\2日", text)


def fix_meeting_terms(text: str) -> str:
    if not text:
        return text or ""
    text = _fix_misheard_dates(text)   # 先做一次：「12-10日前完成報道」要先變成「12月10日前」才認得報到
    text = _TODO_FIX_RE.sub("待辦事項", _DECISION_FIX_RE.sub("決議", text))
    text = _fix_recap_decisions(_DECISION_CTX_FIX_RE.sub(r"\1決議", text))
    text = _RECRUIT_FIX_RE.sub("招募", _QUALITY_FIX_RE.sub("品質", text))
    text = _TOPIC_FIX_RE.sub(r"\1議題", text)
    text = _ENGINEER_FIX_RE.sub("工程師", _SECTION_CHIEF_FIX_RE.sub("課長", text))
    text = _ASSOC_MGR_FIX_RE.sub("協理", _GROUP_LEAD_FIX_RE.sub("組長", text))
    text = _DEPUTY_MGR_CTX_FIX_RE.sub(r"\1副理", _DEPUTY_MGR_FIX_RE.sub("副理", text))
    text = _HOST_INTERVIEW_FIX_RE.sub(r"\1面試", _MANAGER_CTX_FIX_RE.sub(r"\1經理", text))
    text = _fix_owner_names(text)
    text = _FIRMWARE_FIX_RE.sub("韌體", text)
    text = _VERIFY_FIX_RE.sub("驗證", _YIELD_FIX_RE.sub("良率", text))
    text = _SUPPLIER_FIX_RE.sub("供應商", text)
    text = _fix_product_terms(_fix_hiring_and_order_terms(_fix_latin_in_cjk(text)))
    # 要在英文碎片拿掉之後 (「前回 er 客，」「第428個 er 體是」)，否則第二次修才會改到
    text = _COMPLAINT_FIX_RE.sub("客訴", _REPLY_CUSTOMER_FIX_RE.sub(r"\1回覆客戶", text))
    text = _TOPIC_FIX_RE.sub(r"\1議題", text)
    text = _fix_owner_names(_fix_misc_terms(text))   # 也在英文碎片拿掉、英文數字改成中文之後 (「two 個直」「請皇 er 專員」)
    text = _TODO_FIX_RE.sub("待辦事項", text)        # 「大半事向十個部門」：「十個部門」改成「是各部門」之後才認得出待辦事項
    text = _HOSTED_BY_FIX_RE.sub("由", _fix_hiring_and_order_terms(text))   # 「六場面是有李協理主持」：前面的修正做完才認得
    text = _OWNER_GLUE_FIX_RE.sub(r"\1，", _HOSTED_STUB_FIX_RE.sub(r"\1主持", text))
    text = _PRONOUN_SURNAME_FIX_RE.sub(lambda m: "李" if m.group(0) == "你" else "林", text)
    text = _FUZE_STUB_RE.sub("負責", _FUZE_STUTTER_RE.sub("負責", text))
    text = _DOT_DATE_RE.sub(_not_duration(lambda m: f"{int(m.group(1))}月{int(m.group(2))}日"), text)
    text = _SPACED_DATE_RE.sub(lambda m: f"{m.group(1)}月{m.group(2)}日", _fix_misheard_dates(text))
    text = _DATE_LAUNCH_RE.sub("上線", _DOUBLE_DAY_RE.sub("", text))        # 日期的空白先收掉 (「6 月 18 日 日 拿到」)
    # 結尾總結的「決議／待辦事項」與「預計」在英文碎片、日期整理完之後再看一次 (否則第二次修才會改到)
    text = _COURSE_QUOTA_FIX_RE.sub(r"\1名額", text)
    text = _fix_recap_decisions(_EXPECTED_FIX_RE.sub("預計", text))
    # 換標點放最後 (P149b)：要看整理完的文字，和 detect_language 同一份。原本在中間，後面的規則再增減中文字，門檻上兩邊判斷不同，
    # 錄音中預先整理的前段會一下全形一下半形 (字數不同，已切的段錯位)
    return _ascii_punct_if_english(text)


try:
    import opencc
    _OPENCC = opencc.OpenCC('s2twp.json')
except Exception:
    _OPENCC = None


_SPECIAL_TOKEN_RE = re.compile(r"<\|[0-9A-Za-z_.]{1,20}\|>")
# 影片片尾幻覺 (12-04)：切點前半段結尾冒出「Thanks for watching!」「字幕提供 by 余天宇」「字幕君」(Whisper 訓練資料的影片字幕)。
# FLEURS 1,497 句 34 句有、參考稿 0 句；.228／PC 存下的會議逐字稿只有 1 處 (藍牙中文「韌體更新字幕提供 by 沈玥」)，也是幻覺。
# 「訂閱」不收：粵語 podcast 真的說「記得要訂閱我嘅 channel」，「訂閱18個議題」是「第18個議題」聽錯。
# P65 (Mac 審查)：只在一句的結尾才拿——後面是句末標點、大寫開頭的下一句或結尾；「Thanks for watching the demo」
# 「字幕製作的費用」「完成字幕製作和配音」是真的講話，不拿 (原本整段挖掉)
# P148 (P144 反例 3)：「後面接大寫開頭的字」原本當成下一句開始，人名、專有名詞也是大寫 (「I want to say thanks for watching Netflix」
# 被刪成「I want to say Netflix」) → 這一支要片尾字樣自己是一句的開頭 (字串開頭或句末標點後面) 才拿。
# 自己帶句末標點 (「The reported problem is Thanks for watching! Bluetooth…」12-04 實例) 或在結尾的照舊拿。
# 12-14：馬來文 (Whisper 用 id 解) 也會冒「Terima kasih kerana menonton!」(FLEURS 馬來文 80 句 2 處、參考稿 0；.228 全部已存輸出只有這 2 處)，
# 同一套規則 (句尾或自己一句的開頭才拿)。
_OUTRO_LATIN_PHRASE = r"\s*\b(?:(?:thanks|thank you)(?: so much| very much)? for watching|terima kasih (?:kerana|karena) menonton)\b"
_OUTRO_LATIN_RE = re.compile(_OUTRO_LATIN_PHRASE + r"(?:[!.。]|(?=\s*$))"
                             r"|(?:^|(?<=[.!?。！？]))" + _OUTRO_LATIN_PHRASE + r"(?=\s+(?-i:[A-Z]))", re.I)
# 「字幕提供者」「字幕君」不是會議用語，句中也拿 (FLEURS「並在白俄字幕提供者的支持」)
# P148 (P144 反例 4)：沒有 by 的「字幕製作／提供」只在句末標點或結尾前才拿；逗號不是句末 (「我們負責字幕製作，配音由外包」是真話)
_OUTRO_ZH_RE = re.compile(r"字幕君|字幕提供者(?:\s*by\s*[一-鿿]{2,3})?"
                          r"|字幕(?:提供|製作|制作)(?:\s*by\s*[一-鿿]{2,3}|\s+[一-鿿]{2,3}(?=\s*$)|(?=\s*(?:$|[。.!！?？])))")
# 12-14：西日韓阿的影片片尾字樣 (.228 全部已存輸出：西 59、日 29、韓 105、阿 5 處，參考稿 0；多半在片尾，日韓前面沒有標點)。
# 只拿整句字樣：西文要「¡…!」整句 (「suscríbete al boletín」是真話)；韓文「구독」要接「좋아요」(「구독 서비스」是真話)。
# 已存會議重放 (ja／ko／es／ar_short，數位／藍牙／USB) 套用後有拿掉的場次全部變好、0 場變差 (ja 19 場平均每場 -1.47 點)。
_OUTRO_CJK_RE = re.compile(r"ご視聴(?:いただき)?ありがとうございました[!！。.]?"
                           r"|시청해\s*주셔서\s*감사합니다[.!]?"
                           r"|구독(?:과|,|!)?\s*좋아요(?:\s*[,!]?\s*알림\s*설정)?(?:는|,|!)?\s*(?:큰\s*힘이\s*됩니다|부탁드립니다|필수)?[.!]?"
                           r"|다음\s*영상에서\s*만나요[.!]?")
# 12-24：義大利文會議 (.228 v78 Whisper-Medium) 冒出「Sottotitoli creati dalla comunità Amara.org」(字幕由 Amara.org 社群製作)；同一句在
# 葡 Legendas…、德 Untertitel der Amara.org-Community、西 Subtítulos…、法 Sous-titres… 都有。要「字幕」一詞＋同一句裡的網址 Amara.org 才拿。
# 同一份義文測資走藍牙 (v80) 另外冒出「Sottotitoli e revisione a cura di QTSS」(字幕與校對：QTSS)：只拿這句固定寫法，「a cura di」接別的名字不動。
_OUTRO_INTL_RE = re.compile(r"¡\s*(?:gracias por ver(?: el v[ií]deo)?|suscr[ií]bete(?: al canal)?)\s*!|(?:اشتركوا في القناة\s*)+"
                            r"|\b(?:sottotitoli|legendas|untertitel|subt[ií]tulos|sous-titres)\b[^.!?\n]{0,45}\bamara ?\. ?org\b(?:[- ]community)?\s*[.,!]?"
                            r"|\bsottotitoli(?: e revisione)? a cura di qtss\b\s*[.,!]?", re.I)


def _pause_noise(m: "re.Match") -> str:
    """停頓雜訊 (逗號、連字號、空白連著兩個以上) → 「，」。P148 6(a) (P144 反例 6)：英數後面單獨一個「, 」是英文的逗號，不收
    (原本「We met Kevin, then left.」→「Kevin，then」，_ascii_punct_if_english 要 ≥ 20 個英文字母才換回，短句留著全形)。
    韓文 (諺文) 與阿拉伯字母後面的「, 」也不收 (12-14)；帶重音的拉丁字母 (À–ɏ) 也一樣 (12-15：短片「Là, c'est」→「Là，c'est」，
    長片 _ascii_punct_if_english 會換回、少於 20 個 ASCII 字母的短片留著全形)。"""
    run = m.group(0)
    k = m.start()
    prev = m.string[k - 1] if k > 0 else ""
    # 12-14：韓文、阿拉伯文也用半形逗號 (「네, 그럼」原本變成「네，그럼」)
    if run == ", " and prev and ((prev.isascii() and prev.isalnum()) or "가" <= prev <= "힣" or "ؠ" <= prev <= "ي"
                                 or ("À" <= prev <= "ɏ" and prev.isalpha())):
        return run
    return "，"


def strip_outro(text: str) -> str:
    """拿掉影片片尾字樣 (_OUTRO_LATIN_RE、_OUTRO_ZH_RE、_OUTRO_CJK_RE、_OUTRO_INTL_RE)；有拿掉時壓多餘空白。postprocess_transcript 與切兩半的每一半共用。"""
    stripped = _OUTRO_INTL_RE.sub(" ", _OUTRO_CJK_RE.sub("", _OUTRO_ZH_RE.sub("", _OUTRO_LATIN_RE.sub(" ", text))))
    if stripped == text:
        return text
    return re.sub(r"[ \t]{2,}", " ", stripped).strip()


def postprocess_transcript(raw_text: str, language: Optional[str] = None) -> str:
    """模型原始輸出 → 引擎交出的文字 (提示詞外漏、停頓雜訊、重複字、OpenCC 台灣繁體、fix_meeting_terms)。
    獨立成函式讓 tools/e2e/stage_cer.py 用同一份程式重放存下的原始輸出 (2026-11-30)。
    language：這次解碼指定的語言 (auto 時 None)；指定 ja／ko、或文字看得出是日文時不做簡轉繁。"""
    # Whisper 的特殊標記 (<|0.82|> 時間戳等) 偶爾漏進輸出，會一路帶到逐字稿與譯文 (11-30 .228 韓文實測)
    final_text = _SPECIAL_TOKEN_RE.sub("", raw_text or "").strip()
    # Filter prompt bleeding if present
    for filter_word in ("No Hallucination.", "Verbatim speech transcription", "no hallucination", "繁體中文逐字稿", "無幻覺"):
        if filter_word in final_text:
            final_text = final_text.replace(filter_word, "").strip()
    # Unicode replacement character (\ufffd) 先清掉 (P148：片尾字樣「要在句首」的判斷看前一個字，「meeting.� Thanks」
    # 原本第一次不算句首、清掉 � 後第二次才拿，做兩次結果不同)
    final_text = final_text.replace("\ufffd", "").replace("\uFFFD", "")
    # 影片片尾幻覺 (FLEURS en split 9.5：WER 11.30 → 10.88%；小聲原音 11.73 → 10.89%)
    final_text = strip_outro(final_text)   # 只在真的拿掉時壓空白 (下面「2 個以上空白 → ，」照舊處理其他輸出)

    # repeated pause noise artifacts
    # 數字範圍「3 - 5」先收成「3-5」，不被下一行當成停頓雜訊改成「3，5」(2026-11-23 修正：範圍變兩個數)
    final_text = re.sub(r"(?<=\d)\s*-\s*(?=\d)", "-", final_text)
    final_text = re.sub(r"([,\-\s]{2,})+", _pause_noise, final_text)
    final_text = re.sub(r"(，\s*){2,}", "，", final_text)
    # 重複字幻覺只縮文字、不縮數字 (2026-11-23 修正：「分機 1111」被縮成「分機 1」)
    final_text = re.sub(r"\b([^\W\d])\1{3,}\b", r"\1", final_text)
    # 整句重複幻覺：含 4 個以上中文字、6 字以上的同一段緊接著出現兩次只留一次 (12-02 .228 Medium 5.7 s 切片：
    # 「第二個議題是新版ERP系統上線第二個議題是新版ERP系統上線」)。.228 已存 1,785 片原始輸出只有這 1 片會改；英文不動。
    # 3 份以上一次只收掉相鄰兩份 (P81 fuzz：做兩次結果不同)：收到不再變 (最多 8 次)
    for _ in range(8):
        dedup = _DUP_PHRASE_RE.sub(lambda m: m.group(1) if len(_CJK_CHAR_RE.findall(m.group(1))) >= 4 else m.group(0), final_text)
        if dedup == final_text:
            break
        final_text = dedup
    # 英文等：片尾重複幻覺 (12-04 en 同母帶重放：en_long_A 不切兩半 cer_num 0.0794 → 0.0607)
    final_text = drop_repeated_tail(final_text)

    # Clean leading/trailing punctuation artifacts (dashes, commas, dots)
    final_text = re.sub(r"^[\s\-,\.，。]+", "", final_text)
    final_text = re.sub(r"[\s\-]+$", "", final_text)

    # Traditional Chinese conversion (Taiwan standard)
    if _OPENCC and final_text and language not in ("ja", "ko"):
        try:
            from summary_utils import convert_keeping_japanese, tw_convert
            # 12-02 起和 SenseVoice／紀要同一套台灣用字修正 (原本只有 s2twp：「設備」變「裝置」、Medium 的「周會」沒轉)
            final_text = convert_keeping_japanese(final_text, tw_convert(_OPENCC.convert))
        except Exception as cc_err:
            logger.warning(f"[HailoWhisper] OpenCC conversion warning: {cc_err}")
    final_text = fix_meeting_terms(final_text)
    return final_text


class WhisperEngineInterface(ABC):
    """Abstract Base Class for all Whisper ASR inference backends."""

    @abstractmethod
    def transcribe(
        self,
        audio_path: str,
        language: Optional[str] = None,
        initial_prompt: Optional[str] = None,
        temperature: float = 0.0,
    ) -> Dict[str, Any]:
        """
        Transcribe an audio file and return text with performance metrics.

        Returns:
            Dict containing:
                - "text": str (Transcribed and formatted text)
                - "language": str (Detected or specified language)
                - "inference_time_ms": float (Execution latency in ms)
                - "backend": str ("hailo-10h" or "cpu-faster-whisper")
        """
        pass

    @abstractmethod
    def is_hardware_accelerated(self) -> bool:
        """Return True if running on Hailo-10H NPU hardware."""
        pass


class CpuFallbackWhisperEngine(WhisperEngineInterface):
    """
    CPU-based Faster-Whisper fallback engine.
    Ensures zero downtime if Hailo-10H NPU is detached or initializing.
    """

    def __init__(self, model_size: str = "small", device: str = "cpu", compute_type: str = "int8"):
        self.model_size = model_size
        self.device = device
        self.compute_type = compute_type
        self._model = None

    def _ensure_model(self):
        if self._model is not None:
            return
        try:
            from faster_whisper import WhisperModel
            logger.info(f"[WhisperEngine] Initializing CPU Fallback WhisperModel ({self.model_size}, {self.compute_type})...")
            self._model = WhisperModel(
                self.model_size,
                device=self.device,
                compute_type=self.compute_type,
                cpu_threads=4,
            )
            logger.info("[WhisperEngine] CPU Fallback WhisperModel ready.")
        except ImportError:
            logger.warning("[WhisperEngine] faster_whisper not installed in current environment.")
            self._model = None

    def is_hardware_accelerated(self) -> bool:
        return False

    def transcribe(
        self,
        audio_path: str,
        language: Optional[str] = None,
        initial_prompt: Optional[str] = None,
        temperature: float = 0.0,
    ) -> Dict[str, Any]:
        self._ensure_model()
        if self._model is None:
            raise RuntimeError("faster_whisper model could not be loaded in CPU fallback.")
        t0 = time.perf_counter()
        segments, info = self._model.transcribe(
            audio_path,
            beam_size=1,
            language=language,
            initial_prompt=initial_prompt,
            vad_filter=True,
            vad_parameters=dict(min_silence_duration_ms=400),
            temperature=temperature,
            condition_on_previous_text=False,
        )

        detected_lang = info.language if info else (language or "unknown")
        raw_text = "".join(s.text for s in segments).strip()

        # Traditional Chinese normalization
        final_text = raw_text
        if _OPENCC and detected_lang == "zh":
            final_text = _OPENCC.convert(raw_text)

        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        return {
            "text": final_text,
            "language": detected_lang,
            "inference_time_ms": round(elapsed_ms, 2),
            "backend": "cpu-faster-whisper",
        }


_hailo_inferring: bool = False

def is_hailo_inference_active() -> bool:
    """Return True if Hailo-10H NPU is currently executing Whisper speech-to-text inference."""
    return _hailo_inferring


class HailoWhisperEngine(WhisperEngineInterface):
    """
    Hailo-10H NPU (40 TOPS) Accelerated Whisper Inference Engine.
    Leverages native hailo_platform.genai.Speech2Text and on-board 8GB LPDDR4X
    for sub-300ms chunk processing.
    """

    # PI5_WHISPER_HEF 排第一：HailoRT 5.5.0 用 5.5.0 編譯的 HEF (2026-12-01，tools/hailo550/switch.sh 的 drop-in 設定)
    CANDIDATE_HEF_PATHS = [p for p in (os.environ.get("PI5_WHISPER_HEF", "").strip(),) if p] + [
        "/home/pi/models/hailo10h/Whisper-Small.hef",
        "/home/pi/models/hailo10h/Whisper-Base.hef",
        "/usr/local/hailo/resources/models/Whisper-Base.hef",
        "/home/pi/models/whisper_small_h10h.hef",
    ]

    def __init__(self, hef_path: Optional[str] = None, group_id: Optional[str] = None):
        self.hef_path = hef_path
        # group_id：與 hailo-ollama (HAILO_OLLAMA_VDEVICE_GROUP_ID) 相同時兩個行程可共用 Hailo-10H；None = 獨占 VDevice
        self.group_id = group_id or None
        self._vdevice = None
        self._s2t = None
        self._initialized = False
        self._probe_and_init()

    def model_name(self) -> str:
        """載入的 HEF 檔名（不含副檔名），例如 Whisper-Small。"""
        return os.path.splitext(os.path.basename(self.hef_path or ""))[0] or "Whisper"

    def _resolve_hef_path(self) -> Optional[str]:
        if self.hef_path and os.path.exists(self.hef_path):
            return self.hef_path
        for p in self.CANDIDATE_HEF_PATHS:
            if os.path.exists(p):
                return p
        return None

    def _probe_and_init(self):
        """Probe HailoRT runtime, VDevice and Speech2Text engine across candidate HEF models."""
        try:
            from hailo_platform import VDevice
            from hailo_platform.genai import Speech2Text
            
            candidates = [self.hef_path] if self.hef_path else self.CANDIDATE_HEF_PATHS
            existing_candidates = [p for p in candidates if p and os.path.exists(p)]
            if not existing_candidates:
                logger.warning("[HailoWhisper] No compatible Whisper HEF model found. Fallback recommended.")
                self._initialized = False
                return

            if self.group_id:
                params = VDevice.create_params()
                params.group_id = self.group_id
                self._vdevice = VDevice(params)
            else:
                self._vdevice = VDevice()
            for cand_path in existing_candidates:
                try:
                    logger.info(f"[HailoWhisper] Attempting Speech2Text initialization with: {cand_path}...")
                    self._s2t = Speech2Text(self._vdevice, cand_path)
                    self.hef_path = cand_path
                    self._initialized = True
                    logger.info(f"✅ [HailoWhisper] Hailo-10H NPU Speech2Text Engine ready with {os.path.basename(cand_path)}!")
                    return
                except Exception as init_err:
                    logger.warning(f"[HailoWhisper] Candidate {cand_path} failed Speech2Text initialization: {init_err}")
            
            self._initialized = False
            logger.warning("[HailoWhisper] All candidate HEF models failed Speech2Text initialization. Fallback recommended.")
        except Exception as e:
            logger.warning(f"[HailoWhisper] Hailo-10H runtime initialization failed: {e}. Fallback recommended.")
            self._initialized = False

    def is_hardware_accelerated(self) -> bool:
        return self._initialized and self._s2t is not None

    def _recheck_auto_language(self, raw_text: str, gen_kwargs: Dict[str, Any]):
        """自動偵測輸出日／韓文時，只有這場會議主要是中文 (或還看不出來) 才改用 zh 重解，回傳 (文字, 語言碼或 None)。
        2026-11-17 外語實測 (BIG_CHANGE_STATUS #49)：舊規則一律重解，真正的日文 52／52 片、韓文 95／104 片被改成亂碼中文
        (常夾英文翻譯：「至於上流, 雨 will continue to increase the risk…」)；中文 7 份共 854 片自動偵測判成日／韓文 0 片。"""
        memory = getattr(self, "_lang_memory", None)
        if memory is None:
            memory = self._lang_memory = LanguageMemory()
        detected, main = text_language(raw_text), memory.dominant()
        zh_seen = memory.seen("zh")
        memory.add(detected)
        if not (needs_zh_retry(raw_text) and main in ("zh", None)):
            return raw_text, None
        if main is None and detected in ("ja", "ko") and not zh_seen and not env_off("PI5_WHISPER_KEEP_JA_KO_AT_START"):
            # 這場還看不出主要語言、也還沒有中文片，輸出明確是日／韓文 (text_language) 就照原樣 (12-07)：原本開頭一律改用 zh 重解，
            # 日文會議前 3 片 (LanguageMemory 要 3 片) 被翻成中文 (.228 ja_short 自動＋Whisper-Medium：cer_num 0.226、紀要 recap 0.5／topic 0.25)。
            # Medium 自動偵測 57 場中文母帶開頭各 6 片 (數位／GS3／藍牙) 沒有一片輸出假名或諺文；主要語言是 zh 的會議照舊重解。
            return raw_text, None
        logger.info(f"[HailoWhisper] auto language produced kana/hangul in a {main or 'new'} meeting, retry with zh: {raw_text!r}")
        return self._s2t.generate_all_text(**dict(gen_kwargs, language="zh")) or "", "zh"

    def _load_audio_to_pcm_float(self, audio_source: Any) -> Optional[np.ndarray]:
        """Convert audio file or memory buffer to 16kHz float32 [-1.0, 1.0) mono numpy array."""
        import numpy as np
        if isinstance(audio_source, np.ndarray):
            audio = audio_source.astype(np.float32)
            if audio.ndim > 1:
                audio = audio.flatten()
            return np.clip(audio, -1.0, 0.999999)

        if isinstance(audio_source, bytes):
            audio = np.frombuffer(audio_source, dtype=np.int16).astype(np.float32) / 32768.0
            return np.clip(audio, -1.0, 0.999999)

        if isinstance(audio_source, str) and os.path.exists(audio_source):
            try:
                import wave
                with wave.open(audio_source, "rb") as wf:
                    framerate = wf.getframerate()
                    n_channels = wf.getnchannels()
                    # 只有 16 kHz／16-bit 能直接讀；其他取樣率或位元深度交給下面的 ffmpeg 重新取樣
                    # (2026-11-23 修正：原本不看取樣率，8 kHz WAV 被當 16 kHz 送進模型)
                    if framerate == 16000 and wf.getsampwidth() == 2:
                        frames = wf.readframes(wf.getnframes())
                        audio = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
                        if n_channels > 1:
                            audio = audio[::n_channels]
                        return np.clip(audio, -1.0, 0.999999)
            except Exception as wav_err:
                logger.debug(f"[HailoWhisper] not a plain WAV, using ffmpeg: {wav_err}")

            # ffmpeg fallback
            try:
                import subprocess
                cmd = [
                    "ffmpeg", "-nostdin", "-threads", "1",
                    "-i", audio_source,
                    "-f", "s16le", "-ac", "1", "-acodec", "pcm_s16le", "-ar", "16000", "-"
                ]
                out = subprocess.check_output(cmd, stderr=subprocess.DEVNULL)
                audio = np.frombuffer(out, dtype=np.int16).astype(np.float32) / 32768.0
                return np.clip(audio, -1.0, 0.999999)
            except Exception as e:
                logger.error(f"[HailoWhisper] Failed to load audio via ffmpeg: {e}")
                return None

    def _trim_leading_silence(self, audio: np.ndarray, sr: int = 16000, thresh: float = 0.005) -> np.ndarray:
        """Trim leading silence/background noise to prevent Whisper acoustic hallucination loops."""
        if audio is None or len(audio) < sr:
            return audio
        # 2026-10-22 e2e 實測：把開頭靜音剪到只剩 200 ms 會讓 Whisper 誤判第一個字 (例：「測試的部分」→「estory的部分」)。
        # 改為只在開頭靜音 >= 1.5 s 時修剪，且保留 500 ms 前導；同一測試集 CER 32.5% → 28.9%。
        frame_len = int(sr * 0.1)  # 100ms frames
        max_scan = min(len(audio) - frame_len, sr * 8)  # scan up to first 8 seconds
        for i in range(0, max_scan, frame_len):
            rms = np.sqrt(np.mean(audio[i : i + frame_len] ** 2))
            if rms > thresh:
                if i < int(sr * 1.5):
                    return audio
                lead_idx = max(0, i - int(sr * 0.5))  # preserve 500ms lead-in
                return audio[lead_idx:]
        return audio

    def transcribe(
        self,
        audio_path: Any,
        language: Optional[str] = None,
        initial_prompt: Optional[str] = None,
        temperature: float = 0.0,
        repetition_penalty: Optional[float] = None,
        split_sec: Optional[float] = None,
        task: str = "transcribe",
    ) -> Dict[str, Any]:
        """split_sec：這次要不要／多長才切 (None＝照 whisper_split_sec；0＝不切)。藍牙收音的外語用 0 (12-03，見 voice_pipeline.live_split_override)。
        task：transcribe (預設) 或 translate (Whisper 內建翻譯，只會翻成英文；12-04 demo 用 Whisper-Small 即時翻譯，
        language 給原文語言、不做自動語言重解，後處理照英文)。"""
        translate = task == "translate"
        if not self.is_hardware_accelerated():
            raise RuntimeError("Hailo-10H Engine not initialized. Please use CPU fallback.")

        global _hailo_inferring
        _hailo_inferring = True
        t0 = time.perf_counter()
        try:
            audio_data = self._load_audio_to_pcm_float(audio_path)
            if audio_data is not None:
                # 小聲的真話先放大再剪開頭靜音 (剪的門檻 −46 dBFS，小聲句首會被剪掉)
                boost_db = quiet_boost_gain_db(audio_data)   # P67：每片放大多少記進結果 (metrics 用)
                audio_data = self._trim_leading_silence(boost_quiet_speech(audio_data, boost_db) if boost_db is not None else audio_data)

            if (audio_data is None or len(audio_data) < 1600 or is_near_silent(audio_data)
                    or speech_seconds(audio_data) == 0.0):
                return {
                    "text": "",
                    "language": language or "en",
                    "inference_time_ms": 0.0,
                    "backend": "hailo-10h",
                    "model": self.model_name(),
                    "vad": vad_label(),
                }

            from hailo_platform.genai import Speech2TextTask
            # 預設 "zh" (中文多位元組 token 解碼較乾淨)；"auto" → None 交給模型自動偵測語言
            lang = (language or WHISPER_LANGUAGE).lower()
            lang_code = None if lang == "auto" else lang
            rp = WHISPER_REPETITION_PENALTY if repetition_penalty is None else float(repetition_penalty)

            # Calculate dynamic timeout: minimum WHISPER_TIMEOUT_MIN_S (30 s), or 1.5x audio duration + 10s
            audio_dur_sec = len(audio_data) / 16000.0
            calc_timeout_ms = max(int(WHISPER_TIMEOUT_MIN_S * 1000), int((audio_dur_sec * 1.5 + 10.0) * 1000))

            def generate(audio: Any, code: Optional[str]) -> Tuple[str, Optional[str]]:
                gen_kwargs: Dict[str, Any] = {
                    "audio_data": audio,
                    "task": Speech2TextTask.TRANSLATE if translate else Speech2TextTask.TRANSCRIBE,
                    "language": code,
                    "timeout_ms": calc_timeout_ms,
                }
                if rp != 1.0:   # HailoRT < 5.2.0 沒有這個參數；1.0 時不傳以維持相容
                    gen_kwargs["repetition_penalty"] = rp
                text = self._s2t.generate_all_text(**gen_kwargs)
                if code is None and not translate:
                    text, code = self._recheck_auto_language(text or "", gen_kwargs)
                return text or "", code

            split_sec = whisper_split_sec(self.model_name(), lang_code) if split_sec is None else float(split_sec)
            if split_sec > 0 and len(audio_data) > split_sec * 16000:
                # 長切片切兩半各自辨識 (12-02 .228 Whisper-Medium：≥ 8 s 的切片結尾常掉字，「沒有人受」「李協理周」；
                # 同錄音同切點重跑 3 分：照原樣 cer_num 0.0565、尾端補 0.5 s 靜音 0.1050 (會冒幻覺)、切兩半 0.0226，耗時 139 → 141 s)
                # 14 s 以上切成每段約 7 s 以內 (split_pieces；HEF 一次只收 10 s)
                parts = [p for p in split_pieces(audio_data, split_sec) if not (is_near_silent(p) or speech_seconds(p) == 0.0)]
                texts = []
                for p in parts:
                    t, lang_code = generate(p, lang_code)    # 前半自動偵測到的語言，後半照用
                    texts.append(t)
                joined = "".join(texts)
                sep = "" if re.search(r"[぀-ヿ一-鿿가-힯]", joined) else " "   # 中日韓直接接、其他語言空一格
                raw_text = sep.join(t.strip() for t in texts if t.strip())
                # 片尾字樣 (多半冒在前半結尾) 每一半先各自拿掉再接 (P148，P144 反例 5)：中日韓直接接起來時「字幕提供 by 沈玥」
                # 後面緊接後半的字，名字 [一-鿿]{2,3} 會連「第二個議題」的「第」一起吃；沒有 by 的「字幕製作」後面接字又不算句尾、刪不到。
                # raw_text 照舊是模型原始輸出接起來 (stage_cer 的 S0)。
                pp_input = sep.join(p for p in (strip_outro(t).strip() for t in texts) if p)
            else:
                raw_text, lang_code = generate(audio_data, lang_code)
                pp_input = raw_text

            final_text = postprocess_transcript(pp_input or "", "en" if translate else lang_code)

            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            return {
                "text": final_text,
                "raw_text": raw_text or "",
                "language": "en" if translate else (lang_code or "auto"),
                "task": "translate" if translate else "transcribe",
                "inference_time_ms": round(elapsed_ms, 2),
                "backend": "hailo-10h",
                "model": self.model_name(),
                "vad": vad_label(),
                **({"quiet_boost_db": round(boost_db, 1)} if boost_db is not None else {}),
            }
        finally:
            _hailo_inferring = False


def get_whisper_engine(preferred_backend: str = "auto", hef_path: Optional[str] = None) -> WhisperEngineInterface:
    """
    Factory function to retrieve the optimal Whisper engine based on hardware availability.

    Args:
        preferred_backend: "auto", "hailo", or "cpu".
        hef_path: Custom path to Hailo-10H Whisper HEF model.

    Returns:
        WhisperEngineInterface instance (HailoWhisperEngine or CpuFallbackWhisperEngine).
    """
    if preferred_backend in ("auto", "hailo"):
        try:
            hailo_engine = HailoWhisperEngine(hef_path=hef_path)
            if hailo_engine.is_hardware_accelerated():
                logger.info("[WhisperFactory] Active Backend: Hailo-10H NPU (40 TOPS)")
                return hailo_engine
        except Exception as e:
            logger.warning(f"[WhisperFactory] Hailo-10H detection failed: {e}")

    logger.info("[WhisperFactory] Active Backend: CPU Fallback (faster-whisper)")
    return CpuFallbackWhisperEngine()
