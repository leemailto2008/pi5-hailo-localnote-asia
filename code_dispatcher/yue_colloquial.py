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

P172c (12-13)：粵語「動詞＋返」(＝回、再) 被寫成「反」的固定錯法也換回 (FAN_FIXES)：剩反、傾反、總結反、講反聲。
.228 全部已存輸出 (SenseVoice、Qwen3-ASR，數位／藍牙／USB) 這 4 種共 30 多處，對照參考稿全是「返」，沒有一處是「反」的正確用法；
「總結反思／反省／反饋…」不換。「擺反」(擺反咗＝放反了) 和「講反」單獨 (講反咗＝說反了) 有正確用法，不收。

語系 (asr_language)：yue 一律換；zh、ja、ko、en 等其他語系一律原樣回傳；auto 看這一段的粵語專用字 (YUE_ONLY_CHARS) 夠不夠多
(P172b，見 yue_reason 和下面的門檻)。只有 1 個專用字不算：P172 原本「有就算」，PC 在 .228 重放時，中文 30 分鐘會議
(night9_m30，auto，5865 字) 只因辨識雜訊「固固固固囉」的 1 個「囉」，整份被當粵語，「管理系練系統」被改成「管理係練」。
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
    "體系": "具整身團主實總媒集肢液固氣軟硬",         # 具體係點、整體係好嘅、身體係本錢；管理體系、整個體系照留 (「個」P172b 拿掉)
    "語系": "粵英國華日韓外母法德俄泰越",             # 母語係、粵語係、英語係；印歐語系、揀語系照留
}
# 粵語專用字 (書面中文、日文幾乎不用)。不收「唔」(中文的語氣詞)、「俾」(俾斯麥)、「乜」(乜斜)。
YUE_ONLY_CHARS = "嘅咗喺佢哋嘢冇啲嚟嗰咩睇畀啱搵攞諗㗎囉喎嘞噉咁"
# auto 時判成粵語的門檻 (P172b)。專用字個數：連續相同的字只算 1 個 (辨識雜訊常是同一個字重複，「囉囉囉」＝1)。
# 依據 (repo fixture，連續相同只算 1；.228 的數字是 PC 12-12 量的)：
#   粵語 yue_short＋yue_talk 56 句：漢字中位數 18；專用字 0 個 13 句、1 個 10 句、≥2 個 33 句；切成 60 字一段 18 段，16 段 ≥3 個；
#   整份密度 8.6%、15.0%。PC：YouTube 粵語片 16～57 字的片常常只有 1 個。
#   中文 13 份 6991 句、日文 25 句：任何切法都是 0 個。PC：night9_m30 整份 1／5865 (0.02%)。
SHORT_MAX_HANZI = 60          # 漢字數 ≤ 這個算短段 (即時切片約 8 s，高精度稿一句的中位數 18 字)
SHORT_MIN_CHARS = 2           # 短段：≥ 2 個專用字
SHORT_TAGGED_MIN_CHARS = 1    # 短段：SenseVoice 標 <|yue|> 時 ≥ 1 個
LONG_MIN_CHARS = 3            # 長段 (整份稿、紀要)：≥ 3 個，而且
LONG_MIN_RATIO = 0.01         #   佔漢字 ≥ 1%
SV_YUE_TAG = "<|yue|>"

_KEEP_RE = re.compile("|".join(f"(?=({re.escape(w)}))" for w in sorted(KEEP_WORDS, key=len, reverse=True)))
_KEEP_BEFORE_RE = {w: re.compile(f"(?=({re.escape(w)}))") for w in KEEP_UNLESS_BEFORE}
_HAN_RE = re.compile(r"[\u3400-\u9fff\uf900-\ufaff]")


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


# P172c：「動詞＋返」寫成「反」的固定錯法 (見上面說明)；(regex, 換成)。
FAN_FIXES: Tuple[Tuple[str, str], ...] = (
    # 12-18 P209 F1：「過剩反應」不換；subclaude 審：「過剩反彈」也不換、「仲剩反應該做」要換 (應該)。
    # 「剩反對」有兩種意思 (剩返對鞋／剩反對嘅聲音)，照舊不換。.228 全部已存輸出「剩反」只出現「剩反發」1 次，這條不改變已存結果。
    ("剩反(?![思省饋映對覆而彈轉倒]|應(?!該))", "剩返"),
    ("傾反", "傾返"),
    ("總結反(?![思省饋應映對覆而])", "總結返"),
    ("講反聲", "講返聲"),
)
_FAN_RES = tuple((re.compile(p), r) for p, r in FAN_FIXES)


def yue_colloquial_fix(text: str) -> str:
    """粵語辨識稿：例外詞以外的「系」換成「係」；「剩反、傾反、總結反、講反聲」換回「返」(P172c)。都沒有時原樣回傳。"""
    if not text:
        return text
    if "反" in text:
        for rx, rep in _FAN_RES:
            text = rx.sub(rep, text)
    if "系" not in text:
        return text
    keep = _kept(text)
    return "".join("係" if c == "系" and i not in keep else c for i, c in enumerate(text))


def yue_char_count(text: str) -> int:
    """粵語專用字的個數；連續相同的字只算 1 個。"""
    n, prev = 0, ""
    for c in text or "":
        if c in YUE_ONLY_CHARS and c != prev:
            n += 1
        prev = c
    return n


def auto_reason(text: str, sv_lang: str = "") -> str:
    """auto 時這一段算不算粵語："auto 密度"／"auto 標記"／"" (不算)。
    sv_lang：SenseVoice 對這一片標的語言 (<|yue|> 等)；Qwen3-ASR、Whisper、高精度稿的句子沒有標記，傳空字串 (只看個數)。"""
    if not text:
        return ""
    n = yue_char_count(text)
    hanzi = len(_HAN_RE.findall(text))
    if hanzi <= SHORT_MAX_HANZI:
        if n >= SHORT_MIN_CHARS:
            return "auto 密度"
        if sv_lang == SV_YUE_TAG and n >= SHORT_TAGGED_MIN_CHARS:
            return "auto 標記"
        return ""
    return "auto 密度" if n >= LONG_MIN_CHARS and n / hanzi >= LONG_MIN_RATIO else ""


def looks_cantonese(text: str, sv_lang: str = "") -> bool:
    """auto 時這一段算粵語 (見 auto_reason)。"""
    return bool(auto_reason(text, sv_lang))


def yue_reason(text: str, language: str, sv_lang: str = "") -> str:
    """這一段要不要換、依據是什麼："yue"／"auto 密度"／"auto 標記"／"" (不換)。"""
    if language == "yue":
        return "yue"
    if language == "auto":
        return auto_reason(text, sv_lang)
    return ""


_HANGUL_RE = re.compile("[가-힣]")


def _looks_japanese(text: str) -> bool:
    from summary_utils import is_japanese_sentence
    return is_japanese_sentence(text)


def fix_for_language(text: str, language: str, sv_lang: str = "") -> str:
    """language＝語音語系設定 (asr_language)：yue 一律修；auto 只修判成粵語的段 (auto_reason)；
    ms 把印尼文拼法改回馬來西亞拼法 (ms_spelling，12-14)；ja (auto 時看得出是日文的段) 拿掉字之間的空白 (ja_text，12-14)；
    ko (auto 時有諺文的段) 標點後面補空白 (ko_text，12-14)；
    zh／auto (不是日韓文的段) 修「待辦事項市／X方面，決議試／，負責人事許經理」的「是」(zh_text，12-20)；
    de／auto 把拆開寫的複合數字接回去 (de_text，12-24)；其他語系原樣回傳。"""
    if language == "ms":
        from ms_spelling import ms_spelling_fix
        return ms_spelling_fix(text)
    if text and (language == "ko" or (language in ("", "auto") and _HANGUL_RE.search(text))):
        from ko_text import ko_punct_space   # 韓文：句末標點、逗號後面補空白 (ko_text，12-14)
        return ko_punct_space(text)
    if text and (language == "ja" or (language in ("", "auto") and _looks_japanese(text))):
        from ja_text import ja_despace       # 日文：字和字之間的空白拿掉 (ja_text，12-14)
        return ja_despace(text)
    if text and language in ("zh", "", "auto"):
        from zh_text import zh_marker_shi    # 中文：「待辦事項市／決議試／負責人事許經理」的「是」(zh_text，12-20)
        text = zh_marker_shi(text)
    if text and language in ("de", "", "auto") and " und " in text:
        from de_text import de_join_numbers  # 德文：「2 und 20 Personen」→「22 Personen」(de_text，12-24)
        text = de_join_numbers(text)
    if not text or ("系" not in text and "反" not in text):
        return text
    return yue_colloquial_fix(text) if yue_reason(text, language, sv_lang) else text
