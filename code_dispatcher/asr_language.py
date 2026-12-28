# -*- coding: utf-8 -*-
"""
asr_language.py — 語音語系設定（2026-11-20 使用者要求可選）。

選項：auto (自動偵測)、zh、yue、en、ja、ko、fr、es、pt、it、de、ms、ar (12-24 Andrew：新增義大利文、德文，葡萄牙文同批；阿拉伯文排最後)。網頁選、存在 DATA_DIR/asr_language.json，下一場錄音生效。
即時稿引擎 (2026-12-07 Andrew：四種引擎都可選，語系不再綁定引擎；取代 11-30 的 locked_engine 規則)：
  - 引擎：whisper (Hailo Whisper，NPU)、sensevoice (SenseVoiceSmall，CPU)、qwen06／qwen17 (Qwen3-ASR-0.6B／1.7B，CPU，見 qwen_worker)。
  - 每個語系都照網頁選的引擎；唯一的例外是引擎不支援那個語系 (SenseVoiceSmall 只認得中／英／粵／日／韓，選其他語系會出亂碼)
    → 那一場改用 Hailo Whisper (engine_supports／live_engine_for)，網頁會標出來。
  - Hailo Whisper 或 Qwen3-ASR 即時稿＋SenseVoice 高精度稿＋SenseVoice 不支援的語系：高精度稿整份用即時稿的文字
    (.live_whisper.json 的片；refine_transcript.apply_whisper_live，force=True)，分說話人照舊。(12-10 P145 文件 #4：Qwen 也走這條)
  - auto 且即時稿是 SenseVoice 才做外語比對 (sv_lang_guard；Qwen3-ASR、Whisper 自己會判斷語言)；選定語系時即時稿、高精度稿固定這個語言。
    ja／ko 不做簡轉繁。高精度稿的引擎照網頁「📄 高精度逐字稿」的選擇 (refine_transcript.resolve_refine_engine，12-07 起可選)，
    不再固定 SenseVoice (12-10 P145 文件 #3 更正 11-30 的說法)。
  - 翻譯：即時翻譯選「自動」時，語系 zh 翻英文、其他語系翻中文 (live_translate.target_for)。
"""

import json
import logging
import os
from typing import Optional

from config import DATA_DIR

logger = logging.getLogger(__name__)

ASR_LANG_CHOICES = ("auto", "zh", "yue", "en", "ja", "ko", "fr", "es", "pt", "it", "de", "ms", "ar")
ASR_LANG_DEFAULT = "auto"
SV_SUPPORTED = frozenset({"auto", "zh", "yue", "en", "ja", "ko"})     # SenseVoiceSmall 可固定的語言
ENGINE_FALLBACK = "whisper"                                         # 選的引擎不支援這個語系時改用它 (Hailo Whisper 各語系都能解)
ASR_LANG_PATH = os.path.join(DATA_DIR, "asr_language.json")
LABELS = {"auto": "自動偵測", "zh": "中文 (zh)", "yue": "粵語 (yue)", "en": "英文 (en)", "ja": "日文 (ja)", "ko": "韓文 (ko)", "fr": "法文 (fr)", "es": "西班牙文 (es)",
          "pt": "葡萄牙文 (pt)", "it": "義大利文 (it)", "de": "德文 (de)",
          "ms": "馬來文 (ms)", "ar": "阿拉伯文 (ar)"}   # 網頁顯示：名稱後加語言代碼 (11-20 使用者)


def load_asr_language() -> str:
    try:
        with open(ASR_LANG_PATH, encoding="utf-8") as f:
            lang = json.load(f).get("language", ASR_LANG_DEFAULT)
    except FileNotFoundError:
        return ASR_LANG_DEFAULT
    except (OSError, ValueError, AttributeError) as e:
        logger.warning("[AsrLanguage] preference unreadable (%s); using %s", e, ASR_LANG_DEFAULT)
        return ASR_LANG_DEFAULT
    return lang if lang in ASR_LANG_CHOICES else ASR_LANG_DEFAULT


def save_asr_language(lang: str) -> str:
    if lang not in ASR_LANG_CHOICES:
        raise ValueError(f"language 必須是 {'/'.join(ASR_LANG_CHOICES)}")
    os.makedirs(os.path.dirname(ASR_LANG_PATH), exist_ok=True)
    from atomic_file import write_atomic   # 寫到一半失敗不留 .tmp (2026-11-23)
    write_atomic(ASR_LANG_PATH, lambda f: json.dump({"language": lang}, f))
    return lang


def sv_supported(lang: str) -> bool:
    return lang in SV_SUPPORTED


def sv_language(lang: str) -> str:
    """SenseVoice 的 language 參數 (auto／zh／yue／en／ja／ko)；不支援的語系回 auto (呼叫端不該用 SenseVoice)。"""
    return lang if lang in ("zh", "yue", "en", "ja", "ko") else "auto"


# 馬來文用印尼文 (id) 解：Whisper-Small 的 ms 常把馬來語輸出成英文。11-26 .228 實測 7 段 (新聞、訪談、podcast 各 3 分)：
# 英文輸出 28–34% → 20–31%、馬來常用字 1–6% → 5–10%，印尼專用字 ≤ 1.7% (仍是馬來文寫法)，慢約 10% (RTF 0.37)
# 粵語固定用 SenseVoice；只有某一片 SenseVoice 失敗退到 Whisper 時用到，Whisper-Small 用中文解
WHISPER_DECODE_AS = {"ms": "id", "yue": "zh"}
# 12-14：Whisper-Medium 數位／檔案、藍牙反過來 <|ms|> 較好 (.228 ms_short 同母帶重放，兩邊都套 ms_spelling＋片尾字樣，wer_num：
# 數位 A 5 場 id 較差 4／平 1 (+0.72 點)、藍牙 C 5／5 (+1.61)、FLEURS 馬來文 80 句 24.42 vs 23.54%)；USB B 9 場 id 好 4／差 5 (平均 +0.90 點，有 4 場 ms 較差) 判不了 → 照舊 id。
# Whisper-Small (NPU 共用模式) 照舊 id。
WHISPER_DECODE_AS_MEDIUM = {"yue": "zh"}


def whisper_language(lang: str, model_name: str = "", usb: bool = False) -> Optional[str]:
    """Hailo Whisper 的 language (ISO-639-1)；auto 回 None (自動偵測)。model_name (HEF 檔名) 含 medium 且不是 USB 收音時用
    WHISPER_DECODE_AS_MEDIUM，其他 (Small、不知道型號、USB 收音) 用 WHISPER_DECODE_AS (馬來文用 id 解)。"""
    if lang == "auto":
        return None
    table = WHISPER_DECODE_AS_MEDIUM if "medium" in (model_name or "").lower() and not usb else WHISPER_DECODE_AS
    return table.get(lang, lang)


def engine_supports(engine: str, lang: str) -> bool:
    """這個即時稿／高精度稿引擎能不能辨識這個語系。只有 SenseVoice 有限制 (SV_SUPPORTED)；
    Hailo Whisper、Qwen3-ASR (30 種語言，qwen_worker.LANG_NAMES) 涵蓋全部選項。"""
    return lang in SV_SUPPORTED if engine == "sensevoice" else True


def locked_engine(lang: str) -> Optional[str]:
    """12-07 起語系不再綁定引擎，一律回 None (舊 API 欄位 choices[].engine 留著，網頁舊版照樣能用)。"""
    return None


# 依語系的即時稿預設引擎 (提案分支，等 Andrew 決定；.cc_scratch/verify/engine_default_proposal.md)：選 SenseVoice (預設) 時，
# 語系矩陣 (檔案直送 1 場＋藍牙、USB 各 3 場中位數) 量出別的即時引擎明顯較好的語系改用它。
# 韓文 Qwen3-ASR-0.6B 三種收音都比 SenseVoice 少錯 (−1.9／−1.0／−4.7 點)；Whisper 平均同分，但 Whisper 在 NPU 上，輪流模式錄音一開始就要卸 LLM、
# 錄音中翻譯不做、錄完要重載 LLM (12-22 Mac P235 中1) → 改 Qwen0.6B (CPU 2、3，錄完多等約 10 s)。
# 法西阿 SenseVoice 不支援 (原本退 Whisper)，Qwen3-ASR-0.6B 每種收音都比 Whisper 少錯 (法 −2.8／−9.8／−7.0、阿 −3.1／−11.4／−5.7、西 −0.3～−0.4)。
# 這台沒裝 Qwen3-ASR 時 voice_pipeline.live_asr_engine 會退回 Whisper (法西阿＝原本的行為；韓文原本是 SenseVoice，沒裝 Qwen 的盒子改 Whisper)。中英日粵馬來照舊。
# 注意：網頁「SenseVoice」既是預設也是手動選項，分不出來；選 SenseVoice＋韓文一樣會用 Qwen3-ASR-0.6B (網頁提示會寫)。
# 葡義德 (12-24)：SenseVoice 不支援，檔案直送真人朗讀 40 句與會議測資量的 (.cc_scratch/verify/eu_lang_decision.md)。
SV_LANG_ENGINE = {"ko": "qwen06", "fr": "qwen06", "es": "qwen06", "ar": "qwen06", "pt": "qwen06", "it": "qwen06", "de": "qwen06"}


def live_engine_for(engine: str, lang: str) -> str:
    """依語系決定要用的引擎：照使用者選的；選 SenseVoice 時 SV_LANG_ENGINE 的語系改用表上的引擎；
    其他引擎不支援這個語系時改用 ENGINE_FALLBACK。呼叫端之後還要看這台／收音來源能不能用那個引擎 (voice_pipeline.live_asr_engine)。"""
    if engine == "sensevoice" and lang in SV_LANG_ENGINE:
        return SV_LANG_ENGINE[lang]
    return engine if engine_supports(engine, lang) else ENGINE_FALLBACK
