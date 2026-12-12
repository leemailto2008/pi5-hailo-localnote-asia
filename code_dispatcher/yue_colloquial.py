# -*- coding: utf-8 -*-
"""粵語口語字修正 (P172，PC localnote W51-11)：辨識稿的繫詞「系」換回「係」。

為什麼要改：SenseVoice、Qwen3-ASR 的粵語輸出是簡體，簡體的「系」同時代表 系／係／繫。OpenCC s2twp 只會換掉詞典裡有的詞
(关系→關係、系数→係數、就系→就係、我系→我係)，其餘口語的繫詞照留「系」(他系我朋友、系咪、系呀、但系)。
PC 在 .228 量 (12-12)：yue_talk SenseVoice 改對 11、改壞 0 (CER 15.23 → 13.65%)；Qwen3-ASR-0.6B 11／0；yue_short SenseVoice 5／0；
FLEURS 粵語 (書面語) 0／0。反例「系統」5、「系列」1 都沒動。

做法：語系是粵語時，「系」不在下面的例外詞裡就換成「係」。
- 例外詞只收「在粵語會議裡，系的意思比繫詞常見」的詞。一個詞的另一個字在「系」前面時 (X系)，會擋到「X＋係」的繫詞句
  (名詞結尾＋係)，例如「直系」擋到「直係」(粵語常用，＝真係)、「星系」擋到「明星係」、「母系」擋到「父母係」，這些不收。
  「系X」的詞同理，「系主任」擋到「佢係主任」、「系上」擋到「係上個禮拜」，不收。
- 「體系」「語系」：前一個字是下面列的字時不算例外 (具體係、整體係、母語係、粵語係…是繫詞)。
- 「關係」「聯係」本來就是「係」，不用列；s2twp 也不會產生「系數」(系数→係數)，不用列 (PC 12-12 在 .228 試過)。
- 每個詞為什麼收、為什麼不收，見 mac_reports/P172-localnote-yue-hai.md。
只換「系」一個字，其他字一律不動；做兩次結果相同。

語系 (asr_language)：yue 才換；auto 只在這一段有粵語專用字 (YUE_ONLY_CHARS) 時換 (誤判成粵語的中文沒有這些字，不會被改)；
zh、ja、ko、en 等其他語系一律原樣回傳。
"""
import re
from typing import Dict, Tuple

# 例外詞：這些詞裡的「系」照留。
KEEP_WORDS: Tuple[str, ...] = (
    # PC .228 的候選表 (12-12)
    "系統", "系列", "系所", "派系", "太陽系", "銀河系",
    # mac dr 補的反例裡收的 (12-12)
    "科系", "系館", "系友", "電機系", "資工系", "新潮流系",
    "旁系", "嫡系", "根系", "系譜", "系出名門",
    # 「直系」不收 (擋到「直係」)，只收連後面的詞
    "直系親屬", "直系血親",
)
# 例外詞，但前一個字是這些字時是「X＋係」的繫詞句，不算例外
KEEP_UNLESS_BEFORE: Dict[str, str] = {
    "體系": "具整身團主實總個媒集肢液固氣軟硬",       # 具體係點、整體係好嘅、身體係本錢；管理體系、品質體系照留
    "語系": "粵英國華日韓外母法德俄泰越",             # 母語係、粵語係、英語係；印歐語系、揀語系照留
}
# 粵語專用字 (書面中文、日文幾乎不用)：auto 時一段裡要有其中一個字才當粵語。
# 不收「唔」(中文的語氣詞)、「俾」(俾斯麥)、「乜」(乜斜)。
YUE_ONLY_CHARS = "嘅咗喺佢哋嘢冇啲嚟嗰咩睇畀啱搵攞諗㗎囉喎嘞噉咁"

_KEEP_RE = re.compile("|".join(f"(?=({re.escape(w)}))" for w in sorted(KEEP_WORDS, key=len, reverse=True)))
_KEEP_BEFORE_RE = {w: re.compile(f"(?=({re.escape(w)}))") for w in KEEP_UNLESS_BEFORE}
_YUE_RE = re.compile(f"[{YUE_ONLY_CHARS}]")


def _kept(text: str) -> set:
    """例外詞裡「系」的位置。"""
    keep = set()
    for m in _KEEP_RE.finditer(text):
        w = next(g for g in m.groups() if g)
        keep.add(m.start() + w.index("系"))
    for w, before in KEEP_UNLESS_BEFORE.items():
        for m in _KEEP_BEFORE_RE[w].finditer(text):
            i = m.start()
            if i == 0 or text[i - 1] not in before:
                keep.add(i + w.index("系"))
    return keep


def yue_colloquial_fix(text: str) -> str:
    """粵語辨識稿：例外詞以外的「系」換成「係」。沒有「系」時原樣回傳。"""
    if not text or "系" not in text:
        return text
    keep = _kept(text)
    return "".join("係" if c == "系" and i not in keep else c for i, c in enumerate(text))


def looks_cantonese(text: str) -> bool:
    """有粵語專用字 (YUE_ONLY_CHARS)。"""
    return bool(text) and _YUE_RE.search(text) is not None


def fix_for_language(text: str, language: str) -> str:
    """language＝語音語系設定 (asr_language)：yue 一律修；auto 只修有粵語專用字的段；其他語系原樣回傳。"""
    if not text or "系" not in text:
        return text
    if language == "yue" or (language == "auto" and looks_cantonese(text)):
        return yue_colloquial_fix(text)
    return text
