"""完整逐字稿翻譯（中 ↔ 英）背景工作（2026-11-19，同事回報「Translate to Mandarin／English 只翻紀要」）。

紀要的翻譯（/api/translate）很短、同步回應；完整逐字稿 30 分鐘約 1 萬字、4 小時約 8 萬字，一次請求翻不完，
所以比照潤稿做成背景工作（main.py 的 SingleJob「translate」），前端輪詢 GET /api/translate_transcript 逐段顯示。

做法：
- 逐字稿依行（高精度稿每行一位說話人「說話人N：…」）再依句末標點切成小單位，每個請求 ≤ UNIT_CHARS 個字、
  單位編號「N| 原文」，模型照編號輸出；對不上的單位單獨重翻一次，還是不行就保留原文（不讓內容消失）。
- 說話人標籤不送模型：翻成英文時換成「Speaker N:」，翻成中文時保留「說話人N：」。
- 已經是目標語言的單位（中英夾雜會議裡整句英文）直接照抄，不送模型。
- 兩路同時翻：Hailo（NPU）與 CPU Ollama 各拿下一段，結果依原順序組回；開始錄音時 CPU 那一路立刻停、
  整個工作在段落之間停下（state=stopped，已翻的保留），符合錄音中不跑 CPU 推論（CLAUDE.md 重點一）。
- 翻成中文的結果經 OpenCC s2twp（台灣用字）。
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import re
from decimal import Decimal
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from llm_backend import LLMError, aiter_chat_stream
from num_words import es_num_norm, fr_num_norm, ja_num_norm, ko_num_norm, ms_num_norm
from num_words_eu import de_num_norm, it_num_norm, pt_num_norm

logger = logging.getLogger(__name__)

UNIT_CHARS = 140          # 每個翻譯單位最多幾個字（太長的句子再切）
CHUNK_CHARS = 360         # 每個請求的原文字數上限：Hailo qwen3:1.7b 約 4.5 tok/s，中翻英一段約 60 s
FIRST_CHUNK_CHARS = 120   # 第一個請求的原文字數上限 (先讓網頁出現第一段)
REQUEST_TIMEOUT_SEC = 180.0
# 譯文多出原文沒有的數字 (P58 invented_in_translation)：off＝不檢查；log＝只記 log 與統計
# (_translate_flat 回傳 invented_units)；keep＝當成沒翻好 (單獨重翻，仍多編就保留原文，同數值對不上；12-04 起預設)。
# Mac 上量：真實／PC 構造的 29 對抓對 8、誤攔 0；fixture 人工譯文 260 對誤攔 0；但沒有用 PC 的真實譯文 dump 重放過，先開 log。
# 12-04 N2 真實 dump 重放 (--postfix)：.228 32,870 段標記 52、PC 21,085 段標記 24，逐段看全是真的翻錯 (編出日期／版本、
# 「二五日」讀成 5th)，誤攔 0 → 預設改 keep (寧可保留原文也不翻錯數字，CLAUDE.md 重點十)；設 off 回到舊行為。
INVENTED_NUMBERS_MODE = os.environ.get("PI5_TRANSLATE_INVENTED_NUMBERS", "keep").strip().lower()
POLL_SEC = 0.5            # 檢查「開始錄音了沒」的間隔
LOOP_CHECK_TOKENS = 8     # 每幾個 token 檢查一次重複迴圈
LOOP_TAIL_TOKENS = 64     # 只看最後幾個 token (迴圈單位最長 20 字 × 4 次)

_LABEL_RE = re.compile(r"^(說話人(\d+)[：:]|Speaker\s*(\d+)\s*[:：])\s*")
_SENT_END_RE = re.compile(r"(?<=[。！？!?；;])|(?<=[.](?=\s))")
_CJK_RE = re.compile(r"[一-鿿]")
_LATIN_RE = re.compile(r"[A-Za-z]")
_NON_EN_LATIN_RE = re.compile(r"[À-ɏḀ-ỿ]")     # 帶附加符號的拉丁字母：德、法、西、越…
_OTHER_SCRIPT_RE = re.compile(r"[฀-๿぀-ヿ가-힯Ѐ-ӿ\u0600-\u06ff]")   # 泰、假名、韓、俄、阿拉伯 (11-26 語音語系加 ar)
_ARABIC_RE = re.compile(r"[\u0600-\u06ff]")
_KANA_RE = re.compile(r"[\u3040-\u30ff\u31f0-\u31ff]")


def is_japanese(text: str) -> bool:
    """日文 (含漢字也算)：假名 ≥ 3 個且佔假名＋漢字一成五以上；中文句子裡偶爾一個「キ」不算。
    條件和 hailo_whisper.engine.text_language 的 "ja" 相同 (tests/test_translate_japanese_not_chinese.py 比對兩者)；
    這裡不 import engine (它會載入 numpy，也要另外處理 sys.path)。"""
    kana = len(_KANA_RE.findall(text or ""))
    return kana >= 3 and kana >= 0.15 * (kana + len(_CJK_RE.findall(text or "")))
def source_is_japanese(text: str) -> bool:
    """翻譯方向用：is_japanese，或出現兩種以上不同的平假名。漢字多的日文短句「2024年の全國平均家賃は 5萬3135円。」
    只有「の」「は」，原本被當成中文 (自動模式翻成英文、固定翻中文時原樣照抄；11-27 .229「把日文誤認中文」)。
    中文裡借用的「の」(鮮の味) 只有一種，不算。"""
    return is_japanese(text) or len(set(re.findall(r"[ぁ-ゟ]", text or ""))) >= 2


# 西、法、德、印尼文常見功能詞 (不收跟英文同形的 a、in、an、die、no…)
_FOREIGN_FUNCTION_WORDS = frozenset(
    "de la el los las que y del por para con una se lo su al es "            # 西
    "le les et des du est une pour dans avec sur au aux pas qui ce sont "     # 法
    "der das und ist nicht mit ein eine ich wir sie auf zu den dem von auch "  # 德
    "yang dan di ini itu dengan untuk tidak ada kami kita akan dari ke juga".split())   # 印尼
_NUM_LINE_RE = re.compile(r"^\s*(\d+)\s*[|｜.、:：)）]\s*(.*)$")
_LITERAL_N_RE = re.compile(r"^\s*N\s*[|｜]\s*(.*)$")

SYSTEM = {
    "en": ("You are a professional interpreter. Translate each numbered line of a meeting transcript into natural English. "
           "Keep the same numbers, one output line per input line, written as \"N| translation\". "
           "Keep names, company names and product names as they are. Copy every number with the same digits "
           "(write 12,500 as 12,500; never spell numbers out in words). Output only the numbered lines. "
           # 11-19 exp_cpu：CPU qwen2.5:3b 中翻英 60 句 16 句回（簡體）中文；加這句 0 句 (Hailo 那路同一句提示；
           # 原文也可能是德／西／日…文，所以不寫「輸入是中文」)
           "Every output line must be in English, never in Chinese or in the original language."),
    "zh": ("你是專業口譯員。把會議逐字稿每一行編號的句子翻成通順的台灣繁體中文。"
           "每一行輸入對應一行輸出，格式「N| 翻譯」，編號照原文。人名、公司名、產品名照原文。"
           "數字一律用阿拉伯數字、數值不可改變（12,500 可寫成 12,500 或 1.25萬，不可寫成國字）。只輸出編號的各行。"),
}


def in_target_language(text: str, target: str) -> bool:
    """這個單位已經是目標語言 (照抄，不送模型)。
    英文：沒有中文字、沒有英文以外的拉丁字母 (ä é ñ ß…)、英文功能詞比例夠 (summary_utils.english_share ≥ 0.5)。
    只看「沒有中文字」不夠：11-19 德文會議按 Translate to English，134 句德文全被當成英文照抄。太短的英文句 (「Yes.」) 會送模型，只是多花一點時間。
    中文：中文字不少於英文字母的一半，而且不是日文 (is_japanese；S14：含漢字的日文「今日の会議を始めます」原本被當成中文照抄不翻)。"""
    cjk, latin = len(_CJK_RE.findall(text)), len(_LATIN_RE.findall(text))
    if not re.search(r"[^\W\d_]", text):       # 只有標點／數字 (「...」「.」)：照抄
        return True
    if target == "en":
        from summary_utils import english_share
        if cjk or _NON_EN_LATIN_RE.search(text) or _OTHER_SCRIPT_RE.search(text):
            return False
        # 紀要條目很精簡 (「Government policies affect rental and sales prices」幾乎沒有 the／is)，只看英文功能詞會被當成外語重翻
        # (11-19 自測)；所以 4 個字以上、沒有西／法／德／印尼文常見功能詞的也算英文 (「Wunderbar.」「medio ambientales.」這種短句仍送翻)；
        # 英文功能詞夠多時夾一兩個外語功能詞也算。
        words = re.findall(r"[A-Za-z]+", text.lower())
        foreign = sum(w in _FOREIGN_FUNCTION_WORDS for w in words)
        share = english_share(text)
        return (share >= 0.5 and foreign * 5 <= len(words)) or (foreign == 0 and len(words) >= 4)
    return cjk > 0 and cjk * 2 >= latin and not source_is_japanese(text)


def untranslated_left(translation: str, target: str) -> bool:
    """譯文沒翻乾淨：翻成英文還夾著中文字 (模型把職稱、人名留成中文)；翻成中文卻一個中文字都沒有
    (11-19 自測：en_short 3 行、德文那份 8 行模型原樣回英文，原本被當成翻好了)。"""
    if target == "en":
        return bool(_CJK_RE.search(translation))
    if japanese_left(translation) or prompt_leaked(translation):
        return True     # 翻中文大半還是日文、或把翻譯提示詞抄出來 (11-27 .229 日文／阿拉伯文 Issue)
    if len(_ARABIC_RE.findall(translation)) >= 3:
        return True     # 翻中文還留著阿拉伯字母 (11-26 阿拉伯文即時翻譯結尾「…提供給使用者ما ن推ب」)
    cjk, latin = len(_CJK_RE.findall(translation)), len(_LATIN_RE.findall(translation))
    if cjk == 0:
        return latin >= 4   # 「AfD」「IBM」這種縮寫翻中文本來就保留
    # 只翻了開頭幾個字、後面還是原文 (11-20 法文即時翻譯「前年45,000 l'an dernier, donc c'est bon…」)
    return latin >= 12 and latin > 4 * cjk   # 人名多的「Ijasa Jokowi再度接受Forensik驗證」(20 對 6) 不算


# 模型把翻譯提示詞抄進譯文 (11-27 .229 阿拉伯文：「…請提供正確的句子以便翻譯。台灣繁體中文，數字照原樣保留：」)
_PROMPT_LEAK_RE = re.compile(r"數字照原樣保留|翻成繁體中文：|原文未提供正確的|請提供正確的句子")


def prompt_leaked(translation: str) -> bool:
    return bool(_PROMPT_LEAK_RE.search(translation or ""))


_HIRAGANA_RE = re.compile(r"[ぁ-ゟ]")


def japanese_left(translation: str) -> bool:
    """中文譯文裡大半還是日文：看平假名 (日文語法一定用到)，只夾片假名名稱 (「ポケモン」) 的中文譯文不算。"""
    hira = len(_HIRAGANA_RE.findall(translation or ""))
    return hira >= 3 and hira >= 0.12 * (len(_KANA_RE.findall(translation)) + len(_CJK_RE.findall(translation)))


def mostly_translated(translation: str, target: str) -> bool:
    """沒翻乾淨的譯文還能不能用：翻英文時中文字只佔少數 (「Complete全员 training」可用)；整句還是中文 (模型改寫成簡體中文、
    11-19 GS3 完整逐字稿中翻英 4 句「已经安装了8个警示灯…」) 不能用，保留原文。
    翻中文：大半還是日文、或抄出提示詞的不能用 (11-27 .229：原本一律可用，「夾中文最少」反而挑中日文最多的那個)。"""
    if target != "en":
        return not (japanese_left(translation) or prompt_leaked(translation))
    cjk = len(_CJK_RE.findall(translation))
    return cjk <= 0.3 * (cjk + len(_LATIN_RE.findall(translation)))


# 數字保護 (2026-11-19 紀要翻譯自測：中翻英「200萬」→「200,000」、「40萬」→「40,000」；法→中「11 billion」→「十億」、
# 「200 million」→「二百萬」；英→中「$800,000」→「八百萬美元」)：中翻英前先把「N萬／N億／N千」換成完整阿拉伯數字，
# 不讓模型自己換算；翻完比對數值 (萬、億、thousand、million、billion 都換算成數值)，原文的數值譯文要都有，
# 不符就單獨重翻，仍不符就保留原文 (寧可不翻，也不能翻錯數字)。月份 (9月→September) 不比。
_CN_SCALE = {"千": 10 ** 3, "萬": 10 ** 4, "万": 10 ** 4, "億": 10 ** 8, "亿": 10 ** 8}
# 英、西、法、德、印尼文的大數單位 (11-19 完整逐字稿自測：西文「6 millones」譯成「6 million」被當成數值不符)
_EN_SCALE = {"thousand": 10 ** 3, "million": 10 ** 6, "millions": 10 ** 6, "billion": 10 ** 9, "billions": 10 ** 9,
             "millón": 10 ** 6, "millon": 10 ** 6, "millones": 10 ** 6, "milliard": 10 ** 9, "milliards": 10 ** 9,
             "millionen": 10 ** 6, "milliarde": 10 ** 9, "milliarden": 10 ** 9,
             "juta": 10 ** 6, "miliar": 10 ** 9,
             # 馬來文、阿拉伯文 (11-26 語音語系加 ms／ar)：「1.2 bilion」「5 ribu」「3 مليون」
             "ribu": 10 ** 3, "bilion": 10 ** 9, "trilion": 10 ** 12,
             "ألف": 10 ** 3, "آلاف": 10 ** 3, "مليون": 10 ** 6, "ملايين": 10 ** 6, "مليار": 10 ** 9, "مليارات": 10 ** 9}
_SCALE_WORDS = "|".join(sorted(_EN_SCALE, key=len, reverse=True))
# 千分位：逗號、或空格／不換行空格 (法文「105 000 hectares」)
# 千分位後面可以接小數「1,234.5」(S18 fuzz：原本讀成 1234 與 5 兩個數)
_NUM_RE = re.compile(r"(\d{1,3}(?:[,\u00a0\u202f ]\d{3})+(?:\.\d+)?(?!\d)|\d+(?:\.\d+)?)\s*(千|萬|万|億|亿|(?:" + _SCALE_WORDS + r")\b)?(?!\d)",
                     re.I)
# 千分位「1,500萬」要整個吃進來、不從數字中間開始 (N3：原本「12,000萬」→「12,0」、「1,500萬元」→「1,5,000,000元」，紀要常這樣寫)；
# 單位後面緊接數字、或前面緊接數字／單位的不換 (「1.5萬3千」原本變成「1,500.03」：整串看不懂就原樣保留)
_CN_SCALED_RE = re.compile(r"(?<![\d.,十百千萬万億亿零〇一二兩两三四五六七八九])(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)\s*(千|萬|万|億|亿)(?![\d十百千萬万億亿零〇一二兩两三四五六七八九])(?!\s+[十百千萬万億亿])")
# 「5萬3135円」「1萬5000元」= 53,135／15,000：萬後面直接接 1–4 位數字 (11-22 full8 日文翻英「5萬3135円」被換成「50,0003135」、數值對不上保留原文)
# N2：混寫的一串先由 _CN_COMPOSITE_RE 處理 (「2萬5千」「2萬3萬」)，這裡處理「3萬52」(_composite_value 回 _DEFER)。
# 前後都不能緊接數字、小數點、千分位、國字數字、單位：混寫規則因為前後文沒換的一串 (「兩2萬5千」「2萬5千零」)，
# 這裡也不能只換「2萬5」——N9：「兩2萬5千元」原本送出「兩20005千元」＝20,005,000 (N3 把後面的單位 lookahead 當成用不到拿掉了，
# N7 讓混寫規則在前後接國字時不換之後又走得到)
_CN_WAN_COMPOSITE_RE = re.compile(r"(?<![\d.,十百千萬万億亿零〇一二兩两三四五六七八九])(\d+)\s*(萬|万)\s*(\d{1,4})(?![\d零〇一二兩两三四五六七八九十百千萬万億亿])(?![.,]\d)")


def _scaled(num: str, unit: Optional[str]) -> float:
    # Decimal 從原字串精確計算再轉 float (S18 fuzz：float 乘法「80.9億」= 8090000000.000001，
    # 中翻英送模型的原文變成「8,090,000,000.000001」，翻對的「8.09 billion」反而對不上)
    v = Decimal(re.sub(r"[,\u00a0\u202f ]", "", num))
    if unit:
        v *= _CN_SCALE.get(unit, _EN_SCALE.get(unit.lower(), 1))
    return round(float(v), 6)


_EN_NUM_WORDS = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen "
                                            "fourteen fifteen sixteen seventeen eighteen nineteen twenty".split())}
_EN_NUM_WORDS.update({"thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90})
# 序數與分數詞 (譯文那邊)：11-22 full10 日文「手取りの3分の1」→「one-third」，3 對不上保留原文；「第3個」→「the third」也一樣
_EN_NUM_WORDS.update({w: i + 1 for i, w in enumerate(
    "first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth thirteenth fourteenth fifteenth "
    "sixteenth seventeenth eighteenth nineteenth twentieth".split())})
_EN_NUM_WORDS.update({"half": 2, "halves": 2, "thirds": 3, "quarter": 4, "quarters": 4, "fifths": 5})
# P125：單獨的 thirtieth…ninetieth 也是數 (「June thirtieth」→「6月30日」原本 30 被當成多編、保留原文)
_EN_NUM_WORDS.update({"thirtieth": 30, "fortieth": 40, "fiftieth": 50, "sixtieth": 60, "seventieth": 70, "eightieth": 80,
                      "ninetieth": 90})


def number_values(text: str, words: bool = False) -> List[float]:
    """文字裡的數值 (換算萬／億／million…，去掉千分位)；「9月」的月份不算 (翻成英文會變成 September)。
    words=True 另外收英文數字詞 (one…twenty、thirty…ninety)：只用在譯文那邊 (11-19 中翻英「1輪」→「one round」被當成數字遺漏)；
    原文那邊不收，「one of the」「no one」不該要求譯文出現 1。"""
    text = (text or "").translate(_FULLWIDTH_DIGITS)
    out = []
    for m in _NUM_RE.finditer(text):
        if not m.group(2) and text[m.end():m.end() + 1] == "月":
            continue
        out.append(_scaled(m.group(1), m.group(2)))
    if words:
        out += [float(_EN_NUM_WORDS[w]) for w in re.findall(r"[a-z]+", text.lower()) if w in _EN_NUM_WORDS]
        # 英文簡寫「80K」「2M」(11-21：「預算抓8萬元」譯成「80K yuan」被當成數值不符)
        out += [float(m.group(1).replace(",", "")) * (1000 if m.group(2) in "Kk" else 10 ** 6)
                for m in _EN_KM_RE.finditer(text)]
    return out


# 千分位「1,500K」要整個吃進來 (N5：原本從逗號後面開始比對，讀成 1,500 與 500K＝500,000，翻對的「1,500K」被當成數值不符)
_EN_KM_RE = re.compile(r"(?<![\w.,])(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)([KkM])(?![A-Za-z])")


_DOT_THOUSANDS_RE = re.compile(r"(?<![\d.])\d{1,3}(?:\.\d{3})+(?![\d.])")


def numbers_ok(src: str, translation: str, alt: Optional[str] = None) -> bool:
    """原文出現過的每個數值，譯文裡至少出現一次 (重複次數不比：西文「un 74%…un 74%」譯文只寫一次也是對的)。
    句點後剛好 3 位數的「400.000」兩種讀法都可以：西／德文的千分位 (400000) 或小數 (400.0) (11-19 full2：西文「400.000 viviendas」)。
    alt (P156，外語原文才給)：譯文的另一種讀法 (「1億2千萬」整串＝120000000)，讀到的數也算譯文有。"""
    have = set(number_values(translation, words=True))
    if alt:
        have |= set(number_values(alt, words=True))
    # 千分位讀法：這一串讀出來的每個數 (「400.000」→ 400.0；「1.234.567」→ 1.234、567) 都對應到整串的千分位數值。
    # N5：原本 float("1.234.567") → ValueError，即時翻譯的背景工作整個停掉 (西／德文會議後面都不翻)
    alt = {}
    for m in _DOT_THOUSANDS_RE.finditer(src or ""):
        full = float(m.group(0).replace(".", ""))
        for v in number_values(m.group(0)):
            alt[v] = full
    return all(v in have or (v in alt and alt[v] in have) for v in number_values(src))


# 千分位「1,500 million」要整個吃進來 (S18 fuzz：原本只換「500 million」→「1,5億」，應為 15億)；不從數字中間開始比對
_EN_SCALED_RE = re.compile(r"(?<![\d.,])(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)\s*(million|billion|juta|bilion|مليون|ملايين|مليار|مليارات)\b", re.I)


# 即時稿 (SenseVoice ITN) 偶爾把阿拉伯數字和國字數字混寫：「加裝十0只警示燈」=10、「二十5」=25、「第1三個議題」=13、
# 「第一7二個」=172、「第1八十四個」=184 (11-21 W11 240 分即時翻譯 31 段保留原文有 12 段是這種，W15 剩「第1三個」：數值比對看不懂)
# 後面要接量詞或單位才換：日文「第3四半期」(第 3 季) 的「3四」不是 34
# 前面不能緊接千分位逗號／小數點 (N7 fuzz：「100,000,000〇%」的「000〇」被當成混寫)。後面可以接萬千百億 (N5：原本負向 lookahead 擋掉，量詞清單裡的萬千百億永遠用不到；「二十5萬」沒換成「25萬」，
# 送模型的原文變成「二十50,000」)
# 前面是「週／周／星期／禮拜」時國字是星期幾 (P82 fuzz：「週三1台」被當成混寫「三1」＝31 台，送模型與逐字稿都變成「週31台」)
_MIXED_NUM_RE = re.compile("(?<![0-9零〇一二三四五六七八九十百千萬億兩两万亿,.週周期拜])[0-9零〇一二三四五六七八九十]+(?![0-9零〇一二三四五六七八九十兩])"
                           "(?=[個个位台臺人輪轮只隻件條条日號号月年天週周次場场名家款項项輛辆張张支組组萬万千百億亿元%％倍])")
_CN_ONE_DIGIT = {"零": 0, "〇": 0, "一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}


def _mixed_value(run: str) -> "int | None":
    """混寫 (同時有阿拉伯數字與國字數字) 的一串換成數值；不是混寫或看不懂就 None (原樣保留)。"""
    if not (re.search("[0-9]", run) and re.search("[零〇一二三四五六七八九十]", run)) or run.count("十") > 1:
        return None
    digit = lambda c: int(c) if c.isdigit() else _CN_ONE_DIGIT[c]
    if "十" not in run:
        return int("".join(str(digit(c)) for c in run))
    left, right = run.split("十")
    if len(right) > 1:
        return None
    tens = digit(left[-1]) if left else 1
    hundreds = int("".join(str(digit(c)) for c in left[:-1])) if len(left) > 1 else 0
    return hundreds * 100 + tens * 10 + (digit(right) if right else 0)


def fix_mixed_numbers(text: str) -> str:
    def repl(m: "re.Match") -> str:
        v = _mixed_value(m.group(0))
        return m.group(0) if v is None else str(v)
    return _MIXED_NUM_RE.sub(repl, text)


# 阿拉伯數字和萬／千／百混寫的一串 (即時稿 ITN 半套轉換)：「2萬5千」「1千2百」「3百」「2百50」「3萬零5百」「5百萬」「3萬5」。
# N2（11-24）：原本「萬後接數字」把「2萬5千」讀成 2萬5＝20,005 再乘千 → 送模型的原文變成「20,005,000」(錯的數字，而且數值檢查照樣通過)；
# 「3萬5」(三萬五＝35,000) 也被讀成 30,005。後面緊接國字數字的 (「0十0〇」，N7 fuzz) 是一串更長的亂碼，不換。看不懂的 (係數不是 1 位數、單位順序不對、尾數位數對不上) 原樣保留。
_UNIT_VAL = {"十": 10, "百": 100, "千": 1000, "萬": 10 ** 4, "万": 10 ** 4, "億": 10 ** 8, "亿": 10 ** 8}
_CN_COMPOSITE_RE = re.compile(r"(?<![\d.,十百千萬万億亿零〇一二兩两三四五六七八九])\d+\s*[十百千萬万億亿](?:零?\d+\s*[十百千萬万億亿]|[萬万億亿]){0,12}(?:零?\d+)?(?![\d十百千萬万億亿零〇一二兩两三四五六七八九])(?![.,]\d)(?!\s+[十百千萬万億亿])")
_COMPOSITE_TOKEN_RE = re.compile(r"(零?)(\d*)\s*([十百千萬万億亿])")


def _fits(digits: str, zero: bool, below: int) -> bool:
    """接在單位 below 的位數裡：比 below 小，而且位數剛好 (千後面 3 位、百後面 2 位) 或前面有「零」(「3萬零5」)。"""
    return int(digits) < below and (zero or len(digits) == len(str(below)) - 1)


_DEFER: Any = object()   # _composite_value：交給原本的 _CN_WAN_COMPOSITE_RE／_CN_SCALED_RE


def _composite_value(run: str) -> Any:
    """「2萬5千3百」→ 25300、「3萬5」→ 35000、「1千200」→ 1200、「3萬零5百」→ 30500、「5百萬」→ 5000000、「1億2千萬」→ 120000000、
    「3百10萬」→ 3100000；看不懂 → None。規則：
    - 十百千前面的係數是 1 位數，同一節裡由大到小 (「5百5百」不行)；萬億由大到小 (「2萬3萬」不行)。
    - 萬億前面：這一節還沒有十百千時是 1–4 位數 (「1億5000萬」)；已經有時，數字要接得上最後的十百千 (「3百10萬」「3百零9萬」；「3百5萬」有歧義不換)。
    - 「5百萬」：萬億前面沒有數字時乘上這一節。
    - 尾數：位數剛好或前面有零就照數字加 (「5萬3135」「1千200」「3萬零5」)；只有 1 位數時是口語省略單位 (「3萬5」＝35000、「2百5」＝250)；
      其他位數 (「3萬52」) 有歧義，回 None。
    回 _DEFER：只有一個萬／千／億、後面沒有尾數 (「15萬」「2千」，交給 _CN_SCALED_RE)，或「N萬」後面 2–3 位數 (「3萬52」，照舊由
    _CN_WAN_COMPOSITE_RE 照數字加)。單獨的「8十」「3百」要換。"""
    run = run.replace(" ", "")
    tokens, pos = [], 0
    for m in _COMPOSITE_TOKEN_RE.finditer(run):
        if m.start() != pos:
            return None
        tokens.append((bool(m.group(1)), m.group(2), _UNIT_VAL[m.group(3)]))
        pos = m.end()
    rest = run[pos:]
    if len(tokens) == 1 and tokens[0][2] >= 1000 and (not rest or tokens[0][2] == 10 ** 4 and re.fullmatch(r"\d{2,3}", rest)):
        return _DEFER
    total, section = 0, 0
    last_small = last_big = None                 # 這一節最後的十百千；最後的萬億
    for zero, digits, unit in tokens:
        if unit < 10 ** 4:                       # 十百千
            if not digits or int(digits) > 9 or (last_small is not None and unit >= last_small):
                return None
            section += int(digits) * unit
            last_small = unit
            continue
        if last_big is not None and unit >= last_big:
            return None
        if digits:
            if last_small is None:
                if int(digits) > 9999:
                    return None
            elif not _fits(digits, zero, last_small):
                return None
            section += int(digits)
        elif not section:                        # 「萬萬」：萬前面什麼都沒有
            return None
        total += section * unit
        section, last_small, last_big = 0, None, unit
    if rest:
        zero, digits = rest.startswith("零"), rest.lstrip("零")
        lower = last_small if last_small is not None else last_big   # 尾數接在哪個單位後面
        if _fits(digits, zero, lower):            # 「3萬零5」「5萬3135」「1千200」：照數字加
            section += int(digits)
        elif len(digits) == 1 and lower >= 100:   # 「3萬5」「1千2」「2百5」：口語省略後面的單位 (三萬五＝35,000)
            section += int(digits) * lower // 10
        else:
            return None
    return total + section


_FULLWIDTH_DIGITS = str.maketrans("０１２３４５６７８９", "0123456789")   # N7 fuzz：「一０億」的全形 ０ 混寫規則看不到
# 阿拉伯文數字 (٠–٩、波斯 ۰–۹)、阿拉伯小數點 ٫、千分位 ٬ (11-26 語音語系加 ar：「٣٫٥」原本讀成 3 與 5 兩個數，翻對也保留原文)
_FULLWIDTH_DIGITS.update(str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٫٬", "01234567890123456789.,"))


def prepare_source(text: str, target: str) -> str:
    """送模型前的原文，數字先換成目標語言的寫法 (模型自己換算常錯)：
    中翻英「200萬」→「2,000,000」、「1.5億」→「150,000,000」；英翻中「11 billion」→「110億」、「200 million」→「2億」、
    「2.5 million」→「250萬」 (11-19 自測：法→中「11 billion」→「十億」、「200 million」→「二百萬」)。"""
    text = fix_mixed_numbers(text.translate(_FULLWIDTH_DIGITS))
    if target == "en":
        def repl(m: "re.Match") -> str:
            v = _scaled(m.group(1), m.group(2))
            return f"{int(v):,}" if v == int(v) else f"{v:,}"

        def plain(t: str) -> str:
            t = _CN_WAN_COMPOSITE_RE.sub(lambda m: str(int(m.group(1)) * 10 ** 4 + int(m.group(3))), t)
            return _CN_SCALED_RE.sub(repl, t)
        # 混寫的一串整個換；看不懂的整串原樣保留 (不讓後面的規則只換其中一段：「3百5萬」原本會變成「3百50,000」)：
        # 看不懂的先換成一個私用區字元佔位，整句一起跑原本的規則 (_DEFER 的「15萬」「3萬52」也在整句裡換，前後文才看得到；
        # N7 fuzz：「10万 億」單獨換成「100,000」後接「 億」，number_values 再乘一次億＝1e13)，最後再換回來
        # 佔位字元挑原文裡沒有的私用區字元 (原文本身有私用區字元時不會被換掉)
        out, kept, last = [], {}, 0
        free = (chr(c) for c in range(0xE000, 0xF900) if chr(c) not in text)
        for m in _CN_COMPOSITE_RE.finditer(text):
            v = _composite_value(m.group(0))
            out.append(text[last:m.start()])
            if v is _DEFER:
                out.append(m.group(0))
            elif v is None:
                ph = next(free)
                kept[ph] = m.group(0)
                out.append(ph)
            else:
                out.append(str(v))
            last = m.end()
        out.append(text[last:])
        joined = plain("".join(out))
        return "".join(kept.get(ch, ch) for ch in joined) if kept else joined

    def repl_zh(m: "re.Match") -> str:
        # 用 Decimal 從原字串算，不能用 :g (只留 6 位有效數字：「12.345678 million」會變「1234.57萬」，
        # 模型照抄這個錯的數字，numbers_ok 比的又是換過的文字，錯的數字就會通過檢查)
        v = Decimal(re.sub(r"[,   ]", "", m.group(1))) * _EN_SCALE[m.group(2).lower()]
        unit, div = ("億", 10 ** 8) if v >= 10 ** 8 else ("萬", 10 ** 4)
        return format((v / div).normalize(), "f") + unit
    if _judgeable_source(text):            # 看得出是英文 (或中文) 才換：法文「le four」、西文「ten cuidado」不是數字
        text = en_number_words_to_digits(text)
    return _EN_SCALED_RE.sub(repl_zh, text)


_CN_DIGIT = {"零": 0, "〇": 0, "一": 1, "二": 2, "兩": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
_CN_UNIT = {"十": 10, "百": 100, "千": 1000}
# 國字數字後面接量詞／日期才換 (「九月二日」「十輪」「二十二人」)；「一起」「一下」這種一般用詞不動
# 「百分之」的「百」不是 100 (N5：「百分之30」原本換成「100分之30」，fix_numerals 會把它當成修好的譯文顯示)
# 「季」：「Q1」常翻成「第一季」(P13)
_CN_NUM_RE = re.compile(r"(?<![0-9])[零〇一二兩两三四五六七八九十百千]+(?!(?<=百)分之)(?=[月日號号輪轮人位名台臺個个天週周年次場场小分秒萬万億亿%％倍款件條条家點点組组項项輛辆張张支季])")
# 逐字念的號碼 (「台北一零一」「三零二室」)：一整串國字數字 (前後不接十百千萬億)，開頭的「零」前面是中文字 (歸零)、結尾的「零」後面是中文字 (零件、零星)
# 時那個零是旁邊的詞的，先去掉；剩下 3 個字以上、中間有零才換 (P13、P18)
_CN_DIGIT_RUN_RE = re.compile(r"(?<![十百千萬万億亿])[零〇一二三四五六七八九]{3,}(?![十百千萬万億亿])")


def _digit_run(m: "re.Match") -> str:
    g, s0, e0 = m.group(0), m.start(), m.end()
    head = tail = ""
    if g[0] in "零〇" and s0 > 0 and _CJK_RE.match(m.string[s0 - 1]):
        head, g = g[0], g[1:]
    if g and g[-1] in "零〇" and e0 < len(m.string) and _CJK_RE.match(m.string[e0]):
        tail, g = g[-1], g[:-1]
    if len(g) < 3 or not any(c in "零〇" for c in g):
        return m.group(0)
    return head + "".join(str(_CN_DIGIT[c]) for c in g) + tail


def _cn_to_int(s: str) -> Optional[int]:
    total, num = 0, 0
    if all(c in _CN_DIGIT for c in s):          # 「二〇二六」這種逐字寫法
        return int("".join(str(_CN_DIGIT[c]) for c in s))
    for c in s:
        if c in _CN_DIGIT:
            num = _CN_DIGIT[c]
        elif c in _CN_UNIT:
            total += (num or 1) * _CN_UNIT[c]
            num = 0
        else:
            return None
    return total + num


_CN_PERCENT_RE = re.compile(r"百分之([零〇一二兩两三四五六七八九十百]+)")


# 阿拉伯數字＋單位國字 (「2百台」「5千人」)：整個換成數值。12-02 日文測試會議 SenseVoice 寫「2百台」，原本「百」單獨被換成 100，
# 變成「2100台」(錯的數字)。後面還接國字數字或阿拉伯數字 (「3千5百」) 的不換，_CN_NUM_RE 也不從阿拉伯數字後面開始，照原文留著。
_DIGIT_UNIT_RE = re.compile(r"(?<![0-9.零〇一二兩两三四五六七八九十百千萬万億亿])([0-9]{1,3})([十百千])(?![零〇一二兩两三四五六七八九十百千萬万億亿0-9])")
_DIGIT_UNIT_MUL = {"十": 10, "百": 100, "千": 1000}


def cn_numerals_to_digits(text: str) -> str:
    """「九月二日」→「9月2日」、「十輪」→「10輪」、「二十二人」→「22人」、「百分之六」→「6%」、「2百台」→「200台」。"""
    def repl(m: "re.Match") -> str:
        if m.group(0) in ("零", "〇"):      # 單獨一個「零」是一般用詞 (「零件」「零售」)，不是數字 0 (P13：「十家零件」→「10家0件」)
            return m.group(0)
        g, head, tail = m.group(0), "", ""
        if len(g) >= 2 and g[-1] in "零〇" and m.string[m.end():m.end() + 1] == "件":
            g, tail = g[:-1], g[-1]          # 「一零一零件」＝一零一＋零件 (P18 fuzz：原本「1010件」)
        if len(g) >= 2 and g[0] in "零〇" and m.start() > 0 and _CJK_RE.match(m.string[m.start() - 1]):
            g, head = g[1:], g[0]            # 「歸零三人」＝歸零＋三人
        if not g or g in ("零", "〇"):
            return m.group(0)
        v = _cn_to_int(g)
        return m.group(0) if v is None else head + str(v) + tail

    def repl_pct(m: "re.Match") -> str:
        v = _cn_to_int(m.group(1))
        return m.group(0) if v is None else f"{v}%"
    out = _DIGIT_UNIT_RE.sub(lambda m: str(int(m.group(1)) * _DIGIT_UNIT_MUL[m.group(2)]), text)
    out = _CN_NUM_RE.sub(repl, _CN_PERCENT_RE.sub(repl_pct, out))
    return _CN_DIGIT_RUN_RE.sub(_digit_run, out)


# 兩個字以上的國字數字，後面接什麼都可以 (fix_numerals 的第二步用)；不從國字數字或阿拉伯數字中間開始
_CN_NUM_ANY_UNIT_RE = re.compile(r"(?<![0-9零〇一二兩两三四五六七八九十百千])[零〇一二兩两三四五六七八九十百千]{2,}(?!(?<=百)分之)")


def _cn_numerals_for_missing(src_prepared: str, translation: str) -> str:
    """只把「數值正好是原文還缺的那個數」的國字數字 (兩個字以上) 換成阿拉伯數字，後面接什麼量詞都可以；其他的不動。
    cn_numerals_to_digits 只認後面接清單裡量詞的 (人台個月日…)：「二十一樓」「二十五美元」「兩百五十箱」「四十二頁」換不到。
    一個字的不放寬 (「一起」「一下」)：原文的英文數字詞要連著兩個以上才會換成阿拉伯數字，對應的國字至少兩個字。"""
    need = set(number_values(src_prepared)) - set(number_values(translation, words=True))
    if not need:
        return translation

    def repl(m: "re.Match") -> str:
        # P141a：要有十／百／千才算一個數。逐字排的「一零」「一一」不收 (hypothesis fuzz：原文 10 rounds、譯文「萬一零售」
        # 被換成「萬10售」——「萬一」的一接「零售」的零)；逐字唸的號碼 (二〇二六、一零一) cn_numerals_to_digits 已經處理
        if not any(c in _CN_UNIT for c in m.group(0)):
            return m.group(0)
        v = _cn_to_int(m.group(0))
        return str(v) if v is not None and float(v) in need else m.group(0)
    return _CN_NUM_ANY_UNIT_RE.sub(repl, translation)


# 單獨的「一」(前後不是數字)，後面不是月／日／號 (fix_numerals 用；和下面 _LONE_YI_RE 同一個前後條件)
_LONE_YI_KEEP_RE = re.compile(r"(?<![0-9零〇一二兩两三四五六七八九十百千萬万億亿.])一(?![0-9零〇一二兩两三四五六七八九十百千萬万億亿月日號号])")


def fix_numerals(src: str, translation: Optional[str], target: str) -> Optional[str]:
    """翻成中文的譯文數值對不上時，先把國字數字換成阿拉伯數字再比 (11-19 自測：模型照指示外常寫「九月二日」「十輪」，
    數值比對失敗、整行被保留成英文)。換了才對得上才用換過的；本來就對得上的不動。
    12-09 (P127 審查)：整句換完還對不上時，再換量詞不在清單裡、數值正好是原文還缺的國字數字 (_cn_numerals_for_missing)。
    9591328 把英文原文的數字詞換成阿拉伯數字後，「twenty-first floor → 二十一樓」這種對的譯文開始被擋 (23 句對的譯文只過 8 句)。"""
    if not translation or target != "zh":
        return translation
    # P156b：比對用的原文照舊是 prepare_source (外語原文也一樣)，postfix 的輸出和 P156 之前相同；外語原文的數字詞
    # 不在這裡換譯文的寫法 (原本「兩週」→「2週」「下午三點」→「下午3點」)，改由 unit_ok 用譯文的另一種讀法比 (_zh_alt_readings)
    prepared = prepare_source(src, target)

    def ok(t: str) -> bool:
        return numbers_ok(prepared, t)
    if ok(translation):
        return translation
    # P141a：原文不缺 1 時，單獨的「一」先收起來不換 (「一個客戶」「第一場」「為期一年」原本跟著變成「1個」「第1場」「1年」)；
    # 「一月」「一日」是日期，照換。原文缺 1 (寫成阿拉伯數字的 1) 時照舊整句換
    need = set(number_values(prepared)) - set(number_values(translation, words=True))
    work, shield = translation, None
    if 1.0 not in need and _LONE_YI_KEEP_RE.search(translation):
        shield = next(chr(c) for c in range(0xE000, 0xF900) if chr(c) not in translation)
        work = _LONE_YI_KEEP_RE.sub(shield, translation)

    def back(t: str) -> str:
        return t.replace(shield, "一") if shield else t
    fixed = cn_numerals_to_digits(work)
    if ok(back(fixed)):
        return back(fixed)
    wider = _cn_numerals_for_missing(prepared, fixed)
    return back(wider) if ok(back(wider)) else translation


# 中文職稱的英文：小模型把「組長」翻成 Captain（船長／隊長的意思），會議裡是 Team Lead
# (11-21 抽查中文 30 分即時翻譯：每場 4–5 次「Captain Cai」)。原文沒有隊長／船長／機長時才換。
_CAPTAIN_RE = re.compile(r"(?<![A-Za-z])Captain(?![A-Za-z])")   # 後面直接接中文字也要換 (W12「Captain蔡」：\b 在中文字前不算邊界)


def fix_titles(src: str, translation: Optional[str], target: str) -> Optional[str]:
    if not translation or target != "en" or "組長" not in src or any(t in src for t in ("隊長", "船長", "機長")):
        return translation
    return _CAPTAIN_RE.sub("Team Lead", translation)


# 英文職稱後面直接接中文人名 (11-21 W17／W20：「Team Lead蔡」每場 1–3 次，模型重翻也一樣) → 姓名轉拼音「Team Lead Cai」。
# 只轉職稱後面 1–3 個中文字、而且原文裡有這幾個字的；地名、職稱等其他夾雜的中文不轉 (「新竹」轉成 Xin Zhu 不對)。
# 職稱前面不是英文字母／數字就算開頭 (「新竹Director林」：中文字緊接在前面時 \b 不成立，P11)
_TITLED_NAME_RE = re.compile(r"(?<![A-Za-z0-9_])(Team Lead|Manager|Engineer|Director|Supervisor|Specialist|Assistant|Mr\.|Ms\.|Mrs\.)\s*"
                             r"([一-鿿]{1,3})(?![一-鿿])(?:\s*\(([A-Z][A-Za-z]*(?: [A-Z][A-Za-z]*)?)\))?")


# 當姓時讀音和常用讀音不同的字 (lazy_pinyin 取常用讀音：曾 ceng、覃 tan)。只列 _COMMON_SURNAMES 裡有的 (2026-11-23)
_SURNAME_READING = {"曾": "Zeng", "覃": "Qin"}


def _surname_pinyin(ch: str) -> str:
    """單字姓的拼音 (首字大寫)：先查姓氏讀音，沒有才用 lazy_pinyin。"""
    if ch in _SURNAME_READING:
        return _SURNAME_READING[ch]
    from pypinyin import lazy_pinyin
    return lazy_pinyin(ch)[0].capitalize()


def romanize_titled_names(src: str, translation: Optional[str], target: str) -> Optional[str]:
    if not translation or target != "en" or not _TITLED_NAME_RE.search(translation):
        return translation
    try:
        from pypinyin import lazy_pinyin
    except ImportError as e:
        print(f"[translate] 沒有 pypinyin，人名不轉拼音：{e}")
        return translation

    def repl(m: "re.Match") -> str:
        name = m.group(2)
        if name not in src:
            return m.group(0)
        if m.group(3):   # 模型自己在括號寫了拼音「Team Lead蔡 (Cai)」：用它，拿掉括號
            return f"{m.group(1)} {m.group(3)}"
        syl = [p.capitalize() for p in lazy_pinyin(name)]
        syl[0] = _surname_pinyin(name[0])   # 第一個字是姓：用姓氏讀音 (曾 Zeng 不是 Ceng)
        roman = syl[0] if len(syl) == 1 else syl[0] + " " + "".join(syl[1:]).capitalize()
        return f"{m.group(1)} {roman}"
    return _TITLED_NAME_RE.sub(repl, translation)


# 英文譯文裡留下的中文星期 (11-21 W20／W24：「on周二 last week」)
_ZH_WEEKDAY_RE = re.compile(r"\s*(?:週|周|星期|禮拜|礼拜)([一二三四五六日天])")
_EN_WEEKDAY = {"一": "Monday", "二": "Tuesday", "三": "Wednesday", "四": "Thursday", "五": "Friday", "六": "Saturday",
               "日": "Sunday", "天": "Sunday"}


def fix_weekdays(translation: Optional[str], target: str) -> Optional[str]:
    if not translation or target != "en" or not _ZH_WEEKDAY_RE.search(translation):
        return translation
    out = _ZH_WEEKDAY_RE.sub(lambda m: " " + _EN_WEEKDAY[m.group(1)], translation).lstrip()
    return re.sub(r"(Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)(?=[A-Za-z0-9])", r"\1 ", out)


# 英文姓名後面直接接 (沒有空白) 中文職稱 (11-22 W11–W34 英文譯文共 41 處：「Wang经理」15、「Lin主任」11、「Xu经理」7…) → 「Manager Wang」
_ZH_TITLE_EN = {"總經理": "General Manager", "总经理": "General Manager", "經理": "Manager", "经理": "Manager",
                "副理": "Deputy Manager", "協理": "Assistant Vice President", "协理": "Assistant Vice President",
                "副總": "Vice President", "副总": "Vice President", "主任": "Director", "課長": "Section Chief",
                "课长": "Section Chief", "組長": "Team Lead", "组长": "Team Lead", "部長": "Department Head",
                "部长": "Department Head", "處長": "Division Director", "处长": "Division Director",
                "工程師": "Engineer", "工程师": "Engineer", "專員": "Specialist", "专员": "Specialist",
                "先生": "Mr.", "小姐": "Ms.", "女士": "Ms."}
# 姓名前面不是英文字母／數字就算開頭：中文字緊接在前面 (「新竹Wang经理」「和Lin主任」) 時 \b 不成立，原本要做第二次才換 (P11)
_NAME_ZH_TITLE_RE = re.compile(r"(?<![A-Za-z0-9_])([A-Z][a-z]+)(" + "|".join(sorted(_ZH_TITLE_EN, key=len, reverse=True)) + r")")




# 常見單字姓 (繁簡)：判斷原文「X經理」的 X 是不是姓
_COMMON_SURNAMES = set(
    "王李張张劉刘陳陈楊杨黃黄趙赵吳吴周徐孫孙馬马朱胡郭何高林羅罗鄭郑梁謝谢宋唐許许韓韩馮冯鄧邓曹彭曾蕭萧肖田董袁潘"
    "于蔣蒋蔡余杜葉叶程蘇苏魏呂吕丁任沈姚盧卢姜崔鍾钟譚谭陸陆汪范金石廖賈贾夏韋韦付方白鄒邹孟熊秦邱江尹薛閻阎段雷侯龍龙"
    "史陶黎賀贺顧顾毛郝龔龚邵萬万錢钱嚴严覃武戴莫孔向湯汤柯洪游傅簡简翁")


def fix_name_zh_titles(src: str, translation: Optional[str], target: str) -> Optional[str]:
    """只換原文真的有「X經理」而且 X 的拼音就是譯文那個名字的：「Project经理」(專案經理) 不會變成「Manager Project」。"""
    # 模型把「課長」寫成同音的「校长」(11-25 重放：「劉課長」→「Liu校长」2 處)：原文有課長、沒有校長才換回課長
    if translation and target == "en" and ("課長" in (src or "") or "课长" in (src or "")) \
            and "校長" not in (src or "") and "校长" not in (src or ""):
        translation = translation.replace("校长", "课长").replace("校長", "課長")
    if not translation or target != "en" or not _NAME_ZH_TITLE_RE.search(translation):
        return translation
    try:
        from pypinyin import lazy_pinyin  # noqa: F401  只檢查有沒有裝 (拼音由 _surname_pinyin 取)
    except ImportError as e:
        print(f"[translate] 沒有 pypinyin，姓名後的中文職稱不換：{e}")
        return translation
    # 原文的「姓＋職稱」：職稱 (英文) → 這個職稱前面出現過的姓的拼音 (只收常見姓：「專案經理」的「案」不是姓)
    by_title: Dict[str, set] = {}
    for m in re.finditer(r"([一-鿿])(" + "|".join(sorted(_ZH_TITLE_EN, key=len, reverse=True)) + ")", src or ""):
        if m.group(1) in _COMMON_SURNAMES:
            by_title.setdefault(_ZH_TITLE_EN[m.group(2)], set()).add(_surname_pinyin(m.group(1)))

    def repl(m: "re.Match") -> str:
        title = _ZH_TITLE_EN[m.group(2)]
        names = by_title.get(title, set())
        if m.group(1) in names:
            return f"{title} {m.group(1)}"
        if len(names) == 1:   # 模型把姓翻錯 (原文「許經理」、譯文「Xiang经理」)：用原文唯一的那個姓
            return f"{title} {next(iter(names))}"
        return m.group(0)
    return _NAME_ZH_TITLE_RE.sub(repl, translation)


# 姓和職稱都留中文 (11-22 重放：「蔡组长」4 處)：單字姓 (前面不是中文字，原文裡有) → 「Team Lead Cai」
_CJK_NAME_TITLE_RE = re.compile(r"(?<![一-鿿])([一-鿿])(" +
                                "|".join(sorted(_ZH_TITLE_EN, key=len, reverse=True)) + r")(?![一-鿿])")


def fix_cjk_name_titles(src: str, translation: Optional[str], target: str) -> Optional[str]:
    if not translation or target != "en" or not _CJK_NAME_TITLE_RE.search(translation):
        return translation
    try:
        from pypinyin import lazy_pinyin  # noqa: F401  只檢查有沒有裝 (拼音由 _surname_pinyin 取)
    except ImportError as e:
        print(f"[translate] 沒有 pypinyin，中文姓名不轉拼音：{e}")
        return translation

    def repl(m: "re.Match") -> str:
        if m.group(1) not in src:
            return m.group(0)
        out = f"{_ZH_TITLE_EN[m.group(2)]} {_surname_pinyin(m.group(1))}"
        s, e = m.start(), m.end()
        left = " " if s > 0 and translation[s - 1].isascii() and translation[s - 1].isalnum() else ""
        right = " " if e < len(translation) and translation[e].isascii() and translation[e].isalnum() else ""
        return left + out + right
    return _CJK_NAME_TITLE_RE.sub(repl, translation)


# 英文譯文裡最常留下的一般商用詞 (11-22 W11–W34 英文譯文：「报价」17、「全员」11、「出差」6；模型寫成簡體留在句中)。
# 只收一般詞彙，不放人名、地名、產品名 (那些來自會議詞彙)。
_ZH_COMMON_EN = {"報價": "quotation", "报价": "quotation", "全員": "all staff", "全员": "all staff",
                 "出差": "business trip", "培訓": "training", "培训": "training"}
_ZH_COMMON_RE = re.compile("|".join(_ZH_COMMON_EN))


def fix_common_zh_words(translation: Optional[str], target: str) -> Optional[str]:
    if not translation or target != "en" or not _ZH_COMMON_RE.search(translation):
        return translation

    # 先在換上去的詞左右做記號，再看記號外側是不是英文字母／數字決定補不補空白 (「全员培训」→「all staff training」)
    lm, rm = "\x01", "\x02"
    out = _ZH_COMMON_RE.sub(lambda m: lm + _ZH_COMMON_EN[m.group(0)] + rm, translation)
    out = re.sub(rm + r"\s*" + lm, " ", out)
    out = re.sub(r"(?<=[A-Za-z0-9])" + lm, " ", out).replace(lm, "")
    out = re.sub(rm + r"(?=[A-Za-z0-9])", " ", out).replace(rm, "")
    return out


# 臺灣縣市名的英文 (官方英譯)：小模型把「新竹」的「新」翻成 New、留下「竹」(11-24 .228 中→英即時翻譯 276 段夾中文 2 段都是「New竹」；
# 週末 11,979 句真實譯文夾中文剩的 43 句有 37 句是它)。只在原文有這個地名、而且譯文還留著這個地名的中文 (整個或半個) 時才換。
# 地名英譯 (Hsinchu 還是 Xinzhu) 待 Andrew 決定；這裡用縣市政府與外交部的官方拼法。
_PLACE_EN = {"新竹": "Hsinchu", "台北": "Taipei", "新北": "New Taipei", "桃園": "Taoyuan", "台中": "Taichung", "台南": "Tainan",
             "高雄": "Kaohsiung", "基隆": "Keelung", "苗栗": "Miaoli", "彰化": "Changhua", "南投": "Nantou", "雲林": "Yunlin",
             "嘉義": "Chiayi", "屏東": "Pingtung", "宜蘭": "Yilan", "花蓮": "Hualien", "台東": "Taitung", "澎湖": "Penghu",
             "金門": "Kinmen", "馬祖": "Matsu"}
# 原文、譯文可能寫成臺／台、繁／簡：原文先統一成上表的寫法再找；譯文裡的中文用上表寫法與它的臺、簡體寫法比對
_PLACE_SIMP = {"園": "园", "雲": "云", "義": "义", "東": "东", "蘭": "兰", "蓮": "莲", "門": "门", "馬": "马"}
_PLACE_NORM = str.maketrans({"臺": "台", **{v: k for k, v in _PLACE_SIMP.items()}})
_PLACE_SUFFIX_EN = {"市": " City", "縣": " County", "县": " County"}


def _place_re(zh: str) -> "re.Pattern[str]":
    variants = {zh, zh.replace("台", "臺"), zh.translate(str.maketrans(_PLACE_SIMP))}
    whole = "|".join(re.escape(v) for v in sorted(variants, key=len, reverse=True))
    tail = "|".join(sorted({re.escape(v[1:]) for v in variants}))
    # 整個留中文；或只翻一半：英文字緊接剩下的中文字 (New竹)，「新」常被翻成 New，允許中間一個空白 (new 竹)。
    # 前面那個英文字是不是第一個字的翻譯／拼音，由 fix_place_names 判斷
    return re.compile(r"(?:" + whole + r"|(?<![A-Za-z])(?P<head>[A-Za-z]+ ?)(?:" + tail + r"))(?P<suffix>[市縣县])?")


_PLACE_RES = {zh: _place_re(zh) for zh in _PLACE_EN}
# 原文裡「台」前面是這些字時是別的詞 (平台中、舞台、三台中、每台)，不是地名
_NOT_PLACE_BEFORE_TAI = set("平舞後后前櫃柜講讲陽阳月電电吧站燈灯一二兩两三四五六七八九十百千幾几多每整這这那哪0123456789")


def _src_has_place(src_n: str, zh: str) -> bool:
    i = src_n.find(zh)
    while i >= 0:
        if not (zh[0] == "台" and i > 0 and src_n[i - 1] in _NOT_PLACE_BEFORE_TAI):
            return True
        i = src_n.find(zh, i + 1)
    return False


def fix_place_names(src: str, translation: Optional[str], target: str) -> Optional[str]:
    """英文譯文裡留下的臺灣縣市中文名換成英文：整個留中文 (「in 新竹」)，或只翻了一半 (「New竹」「new 竹」：「新」被翻成 New)。
    後面緊接「市／縣」一起換 (Hsinchu City)。原文沒有這個地名就不動。"""
    if not translation or target != "en" or not _CJK_RE.search(translation):
        return translation
    src_n = (src or "").translate(_PLACE_NORM)
    lm, rm = "\x01", "\x02"
    out = translation
    for zh, en in _PLACE_EN.items():
        if not _src_has_place(src_n, zh):
            continue
        py = _surname_pinyin(zh[0]).lower()

        def repl(m: "re.Match[str]", zh: str = zh, en: str = en, py: str = py) -> str:
            raw = m.group("head")
            if raw is not None:
                # 只翻了一半：前面的英文字要是第一個字的翻譯 (新 → New，可隔一個空白) 或緊接的拼音／英譯開頭
                # (Xin竹、Hsin竹、Tai中)；其他英文字 (「idea竹」「the 竹」) 不吃
                head = raw.strip().lower()
                if not ((zh[0] == "新" and head == "new") or (raw == raw.strip() and len(head) >= 2 and
                                                               (head == py or en.lower().replace(" ", "").startswith(head)))):
                    return m.group(0)
            return lm + en + _PLACE_SUFFIX_EN.get(m.group("suffix") or "", "") + rm
        out = _PLACE_RES[zh].sub(repl, out)
    if lm not in out:
        return translation
    out = re.sub(r"(?<=[A-Za-z0-9])" + lm, " ", out).replace(lm, "")
    return re.sub(rm + r"(?=[A-Za-z0-9])", " ", out).replace(rm, "")


def _place_word_re(en: str) -> "re.Pattern[str]":
    return re.compile(r"(?<![A-Za-z])" + re.escape(en) + r"(?![A-Za-z])")


def fix_wrong_place(src: str, translation: Optional[str], target: str) -> Optional[str]:
    """小模型把原文的縣市換成另一個縣市 (11-25 .228 藍牙 30 分：「新竹的聯華精密」→「Lianghua Precision in Taichung」)。
    只在原文剛好一個縣市、譯文沒有它的英文、譯文剛好出現一次別的縣市英文時，換成原文那個。"""
    if not translation or target != "en":
        return translation
    src_n = (src or "").translate(_PLACE_NORM)
    in_src = [zh for zh in _PLACE_EN if _src_has_place(src_n, zh)]
    if len(in_src) != 1:
        return translation
    want = _PLACE_EN[in_src[0]]
    if _place_word_re(want).search(translation):
        return translation
    # 長的先比、比到的位置遮掉 (New Taipei 不要再被算成 Taipei)
    masked, wrong = translation, []
    for en in sorted(set(_PLACE_EN.values()), key=len, reverse=True):
        pat = _place_word_re(en)
        wrong += [en] * len(pat.findall(masked))
        masked = pat.sub("#" * len(en), masked)
    # 原文本身就寫了這個英文地名 (中英夾雜「新竹廠和 Taipei 101」)：譯文的是對的，不換 (P1)
    if len(wrong) != 1 or re.search(r"(?<![A-Za-z])" + re.escape(wrong[0]) + r"(?![A-Za-z])", src or "", re.I):
        return translation
    return _place_word_re(wrong[0]).sub(want, translation, count=1)


# 模型重複迴圈：同一段 2–20 字 (含標點) 連續出現 4 次以上。11-26 阿拉伯文 6 分即時翻譯 52 段有 5 段：
# 「詩、與、詩、與…」「這種情況，這種情況，…」寫滿 num_predict，翻譯延遲 p50 116 s
_REPEAT_LOOP_RE = re.compile(r"(.{2,20}?)\1{3,}", re.S)


def _loop_unit(m: "re.Match") -> bool:
    return any(ch.isalpha() for ch in m.group(1))   # 「……」「----」純符號、「,000,000,000,000」數字的重複不算


def has_repeat_loop(text: str) -> bool:
    return any(_loop_unit(m) for m in _REPEAT_LOOP_RE.finditer(text or ""))


# 一長串句點 (11-27 .229 阿拉伯文即時翻譯「．．．．．．．．…」上百個)：_loop_unit 要含文字所以收不到
_DOT_RUN_RE = re.compile(r"([．.·・。])\1{5,}")


def collapse_repeats(text: Optional[str]) -> Optional[str]:
    """連續重複 4 次以上的片段只留一次 (「這種情況，這種情況，這種情況，這種情況」→「這種情況，」)。"""
    if not text:
        return text
    # 收一次之後可能又形成新的連續重複 (「OK OK OK OK OK」連印 4 次 → 「OK OKOK OKOK OKOK OK」)：收到不再變為止 (P11)
    for _ in range(8):
        out = _REPEAT_LOOP_RE.sub(lambda m: m.group(1) if _loop_unit(m) else m.group(0), text)
        if out == text:
            break
        text = out
    return _DOT_RUN_RE.sub("……", text)


# 整句來回重複 (12-01 .229 日文講座會後翻譯：「但「脖子」改善了，卻是「頭部」在改善嗎？這應該是大家所思考的問題吧？」×3，
# Qwen3-4B 與 qwen2.5:3b 都會)：一個單位超過 20 字、只重複 3 次，_REPEAT_LOOP_RE 收不到。
# 8–120 字連續出現 3 次以上留一次；被 num_predict 截斷、結尾剩半個重複單位 (至少 4 字) 也拿掉。
_SENTENCE_LOOP_RE = re.compile(r"(.{8,120}?)\1{2,}", re.S)


def collapse_sentence_loops(text: Optional[str]) -> Optional[str]:
    """postfix 最後一步才收 (收得太早會改變姓名轉拼音後的重複收法，P11 測試)。"""
    if not text:
        return text
    out, pos = [], 0
    for m in _SENTENCE_LOOP_RE.finditer(text):
        if not _loop_unit(m):
            continue
        unit, end = m.group(1), m.end()
        out.append(text[pos:m.start()] + unit)
        rest = text[end:]
        k = 0
        while k < len(rest) and k < len(unit) and rest[k] == unit[k]:
            k += 1
        pos = end + (k if k >= 4 and end + k == len(text) else 0)
    return "".join(out) + text[pos:] if out else text


# 中翻英憑空編出的鐘點與年份 (11-27 已存的 10,512 段採用譯文裡有 56 段多出原文沒有的數字，多數是這兩種)：
# 「6月15日晚上」→「15th June at 22:00」(20:00／21:00／23:00／12:13 PM)；「3月21日」→「March 21, 2023」。
# numbers_ok 只查原文的數值有沒有掉，多出來的擋不到。只在原文完全沒有鐘點／年份時改。
# 「停機2小時」的「時」不算鐘點：要數字緊接點／時，或「8:00」「8 pm」
_SRC_CLOCK_RE = re.compile(r"[0-9零一二兩两三四五六七八九十]\s*[點点時时](?![間间段])|\d[:：]\d|\d\s*[AaPp]\.?[Mm]|o'clock")
_SRC_YEAR_RE = re.compile(r"年|(?<!\d)(?:19|20)\d\d(?!\d)|[零〇一二三四五六七八九]{4}")
# 「PM.」的句點是句尾的，不吃 (P19：原本「at 9:00 PM.」→「in the evening」句點不見)；「p.m.」整個吃
_AMPM = r"(?:[AaPp]\.[Mm]\.|[AaPp][Mm])(?![A-Za-z])"
_ADDED_CLOCK_RE = re.compile(r"\bat (?:\d{1,2}:\d{2})(?:\s*" + _AMPM + ")?")
# 同樣是編造、寫成「for HH:MM AM／PM」(要有 AM／PM，才不會動到比數或時長)
_ADDED_CLOCK_FOR_RE = re.compile(r"\bfor \d{1,2}:\d{2}\s*" + _AMPM)
_MONTHS = "January|February|March|April|May|June|July|August|September|October|November|December"
_ADDED_YEAR_RE = re.compile(rf"\b((?:{_MONTHS}) \d{{1,2}}(?:st|nd|rd|th)?|\d{{1,2}}(?:st|nd|rd|th)? (?:{_MONTHS}))"
                            r",? (?:19|20)\d\d(?![\d,]*\d)")


# P59：原文只有「晚上／今晚／傍晚／晚間」沒有鐘點，模型系統性地編成「at 9 PM」「22:00」(PC 真實譯文 audit 112 段)。
_SRC_EVENING_RE = re.compile(r"晚上|今晚|傍晚|晚間|晚间")
_SRC_OTHER_DAYPART_RE = re.compile(r"早上|上午|中午|下午|凌晨|清晨|早晨|白天|明早")
_CLK = r"(?:\d{1,2}:\d{2}(?:\s*" + _AMPM + r")?|\d{1,2}\s*" + _AMPM + r")"
_NOT_DURATION = r"(?!\s*(?:hours?|hrs?|minutes?|mins?)\b)"
# P62：for／until／till／before 後面的鐘點 (真實：「scheduled for 10 PM on January 10th」)。沒有 AM／PM 的「HH:MM」要像鐘點
# (13 點以後，或後面接「on 日期」) 才換：「for 9:00 Amsterdam」「for 2:30 of downtime」可能是時長或比數 (P19)
_CLOCKY = r"(?:\d{1,2}(?::\d{2})?\s*" + _AMPM + r"|(?:1[3-9]|2[0-3]):\d{2}|\d{1,2}:\d{2}(?=\s+on\b))"
_EVENING_PATTERNS = [   # (pattern, 換成)；{E} = in the evening／tonight
    (re.compile(r"\b[Tt]onight at (" + _CLK + r")" + _NOT_DURATION), "tonight"),
    (re.compile(r"\b[Aa]t (" + _CLK + r") tonight\b"), "tonight"),
    (re.compile(r"\b[Ii]n the evening at (" + _CLK + r")" + _NOT_DURATION), "in the evening"),
    (re.compile(r"\b[Aa]t (" + _CLK + r") in the evening\b"), "in the evening"),
    # 「from 9 PM to 1 AM」整段 (P62)
    (re.compile(r"\b[Ff]rom (" + _CLK + r") (?:to|until|till|-|–) " + _CLK + _NOT_DURATION), "{E}"),
    (re.compile(r"\b(?:[Aa]t|[Aa]round|[Aa]bout) (" + _CLK + r")" + _NOT_DURATION), "{E}"),
    (re.compile(r"\b[Ff]or (" + _CLOCKY + r")" + _NOT_DURATION), "for {B}"),
    (re.compile(r"\b(?:[Uu]ntil|[Tt]ill) (" + _CLOCKY + r")" + _NOT_DURATION), "until {B}"),
    (re.compile(r"\b[Bb]efore (" + _CLOCKY + r")" + _NOT_DURATION), "before {B}"),
    (re.compile(r"\b[Bb]y (" + _CLK + r")" + _NOT_DURATION), "by {B}"),
    (re.compile(r"\bfor (\d{1,2}:\d{2}\s*" + _AMPM + r")"), "for the evening"),   # 「scheduled for 12:13 PM on December 13th」
    (re.compile(r"(?<=, )(" + _CLK + r")" + _NOT_DURATION + r"(?=[,.;]|$)"), "{E}"),   # 「June 12th, 22:00.」
    # P60：前面沒有前置詞的鐘點 (「10 PM on January 10th」「15:00 on June 15th」；PC 真實資料 --postfix 後剩的 4 段)。
    # 前面不能是數字、冒號、小數點、千分位 (「2.10」「1,500」)
    # 「for 9:00」沒有 AM／PM 可能是時長，照舊不動 (上面的 for 規則要有 AM／PM)
    (re.compile(r"(?<![\w:.,/])(?<![Ff]or )(" + _CLK + r")" + _NOT_DURATION), "{E}"),
]


def _is_evening_clock(clk: str) -> bool:
    m = re.match(r"(\d{1,2})(?::(\d{2}))?\s*([AaPp])?", clk)
    h, ap = int(m.group(1)), (m.group(3) or "").lower()
    if ap == "p":
        return 5 <= h <= 11
    if ap == "a":
        return False
    return 17 <= h <= 23


def _drop_evening_clocks(src: str, translation: str) -> str:
    """原文只有「晚上」這類時段、沒有任何鐘點，譯文的具體鐘點改回 in the evening (原文是「今晚」時 tonight)。
    原文有鐘點 (「晚上9點」「20:00」) 不動；時長 (「2:00 hours」) 不動；原文還有早上／下午等其他時段時只改晚上範圍的鐘點
    (5–11 PM、17:00–23:59)，其他的不知道對應哪個時段，不動。原文只有晚上時，句子裡的鐘點全部都改 (都是編的)。"""
    if not _SRC_EVENING_RE.search(src) or _SRC_CLOCK_RE.search(src):
        return translation
    only_evening = not _SRC_OTHER_DAYPART_RE.search(src)
    tonight = "今晚" in src
    out = translation
    for pat, repl in _EVENING_PATTERNS:
        def sub(m: "re.Match") -> str:
            if not only_evening and not _is_evening_clock(m.group(1)):
                return m.group(0)
            e = "tonight" if tonight and "tonight" not in out else "in the evening"
            new = repl.replace("{E}", e).replace("{B}", "tonight" if tonight else "the evening")
            # 「at 9:30 p.m.」在句尾：p.m. 的句點也是句號，要留著
            rest = m.string[m.end():]
            if m.group(0).endswith(".") and (not rest or rest[0] == "\n" or re.match(r"\s+[A-Z]", rest)):
                new += "."
            before = m.string[:m.start()]
            # 句首、而且原本就是句首寫法 (裸鐘點「10 PM on …」或大寫「At 9 PM」) 才大寫；「at 9:00.」照舊小寫 (P60)
            if (m.group(0)[0].isdigit() or m.group(0)[0].isupper()) and (not before.strip() or re.search(r"[.!?]\s+$", before)):
                new = new[0].upper() + new[1:]
            return new
        out = pat.sub(sub, out)
    if tonight:   # 「tonight … in the evening」重複
        out = re.sub(r"\btonight in the evening\b", "tonight", out)
    # 換完變成連續重複 (「around 8 PM in the evening」「at 8 AM and at 9 PM」)：收成一次
    out = re.sub(r"\b((?:[Ii]n|[Bb]y) the evening|[Tt]onight)(?:,? (?:and |or )?(?:in the evening|tonight))+\b", r"\1", out)
    return out


def drop_invented_time(src: str, translation: Optional[str], target: str) -> Optional[str]:
    if target != "en" or not translation or not src:
        return translation
    out = _drop_evening_clocks(src, translation)
    if re.search(r"月[^，。,]{0,4}[日號号]", src) and not _SRC_YEAR_RE.search(src):
        # 原文用國字寫的數量剛好像年份 (「出貨兩千零二十五台」→「March 21, 2025 units」)：prepare_source 後還是國字，
        # numbers_ok 看不到，拿掉就整個不見 (P18)。原文換成阿拉伯數字後有這個數就不拿
        src_vals = set(number_values(cn_numerals_to_digits(src)))
        src_vals |= {float(v) for v in map(_cn_to_int, re.findall(r"[零〇一二兩两三四五六七八九十百千]{2,}", src)) if v is not None}
        out = _ADDED_YEAR_RE.sub(lambda m: m.group(1) if float(m.group(0)[-4:]) not in src_vals else m.group(0), out)
    return out


# ---------- 譯文多出原文沒有的數字 (P58，通用偵測；預設不改輸出) ----------
def invented_in_translation(src: str, translation: Optional[str], target: str) -> List[str]:
    """invented_numbers＋invented_clocks，給 log／統計用的字串清單 (空 = 沒發現)。"""
    out = [f"{v:g}" for v in invented_numbers(src, translation, target)]
    return out + [c for c in invented_clocks(src, translation) if c not in out]



# 原文的「X點」(鐘點)：譯文可能寫 24 小時制 (晚上8點 → 20:00)、「半」= 30、「X點Y分」
_SRC_HOUR_RE = re.compile(r"(\d{1,2})\s*[點点時时](半)?")
_SRC_MONTH_RE = re.compile(r"(\d{1,2})\s*月")
# 月份名稱 (原文是英／西／法／德／馬來／印尼文，譯文寫「3/15」)
_MONTH_NAMES = {}
for _names in ("january february march april may june july august september october november december",
               "enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre",
               "janvier février mars avril mai juin juillet août septembre octobre novembre décembre",
               "januar februar märz april mai juni juli august september oktober november dezember",
               "januari februari mac april mei jun julai ogos september oktober november disember"):
    for _i, _n in enumerate(_names.split(), 1):
        _MONTH_NAMES.setdefault(_n, _i)
for _i, _n in enumerate("يناير فبراير مارس أبريل مايو يونيو يوليو أغسطس سبتمبر أكتوبر نوفمبر ديسمبر".split(), 1):
    _MONTH_NAMES.setdefault(_n, _i)
# 外文原文的數字詞與序數 (譯文寫阿拉伯數字不算多編；P58 合成資料：「El segundo tema」→「The 2nd topic」原本誤攔)
_FOREIGN_NUM_WORDS: Dict[str, int] = {}
for _words in (
        # 西：1–20、十位、序數 1–10
        "uno|una|un dos tres cuatro cinco seis siete ocho nueve diez once doce trece catorce quince dieciséis diecisiete "
        "dieciocho diecinueve veinte",
        "primero|primer|primera segundo|segunda tercero|tercer|tercera cuarto|cuarta quinto|quinta sexto|sexta "
        "séptimo|séptima octavo|octava noveno|novena décimo|décima",
        # 法
        "un|une deux trois quatre cinq six sept huit neuf dix onze douze treize quatorze quinze seize dix-sept dix-huit "
        "dix-neuf vingt",
        "premier|première deuxième|second|seconde troisième quatrième cinquième sixième septième huitième neuvième dixième",
        # 德
        "eins|ein|eine zwei drei vier fünf sechs sieben acht neun zehn elf zwölf",
        "erste|ersten|erster zweite|zweiten|zweiter dritte|dritten|dritter vierte|vierten|vierter",
        # 馬來／印尼
        "satu|se dua tiga empat lima enam tujuh lapan|delapan sembilan sepuluh",
        "pertama kedua ketiga keempat kelima keenam ketujuh kelapan|kedelapan kesembilan kesepuluh",
        # 阿拉伯 (陽性／陰性)
        "واحد|واحدة اثنان|اثنين|اثنتان ثلاثة|ثلاث أربعة|أربع خمسة|خمس ستة|ست سبعة|سبع ثمانية|ثماني|ثمان تسعة|تسع عشرة|عشر",
        "الأول|الأولى الثاني|الثانية الثالث|الثالثة الرابع|الرابعة الخامس|الخامسة"):
    for _i, _alts in enumerate(_words.split(), 1):
        for _w in _alts.split("|"):
            _FOREIGN_NUM_WORDS.setdefault(_w, _i)
for _w, _v in (("treinta", 30), ("cuarenta", 40), ("cincuenta", 50), ("cien", 100), ("ciento", 100), ("mil", 1000),
               ("trente", 30), ("quarante", 40), ("cinquante", 50), ("cent", 100), ("mille", 1000),
               ("zwanzig", 20), ("dreißig", 30), ("hundert", 100), ("tausend", 1000),
               ("puluh", 10), ("ratus", 100), ("ribu", 1000), ("عشرين", 20), ("ثلاثين", 30), ("مائة", 100), ("مئة", 100)):
    _FOREIGN_NUM_WORDS.setdefault(_w, _v)
# 原文有鐘點的寫法 (有就不判譯文的鐘點是編的)
_SRC_ANY_CLOCK_RE = re.compile(r"\d\s*[點点時时](?!間)|[零〇一二兩两三四五六七八九十]+[點点時时](?!間)|\d{1,2}:\d{2}|\b[AaPp]\.?[Mm]\b|o'clock|\bjam\b|\bheures?\b|\bUhr\b|時半|半時")
# 譯文的鐘點「12:13 PM」「22:00」「3 PM」(後面接 hours／minutes 的是時長寫法「2:00 hours」，不算)
_TR_CLOCK_RE = re.compile(r"\b(\d{1,2}:\d{2}\s*(?:[AaPp]\.?[Mm]\.?)?|\d{1,2}\s*[AaPp]\.?[Mm]\.?)(?![\w:])(?!\s*(?:hours?|hrs?|minutes?|mins?)\b)")


# 英文原文連著的數字詞合成一個數 (12-08)：Qwen3-ASR 英文把數字寫成字，「Twenty-two people have signed up」譯成「22人」時
# number_values(words=True) 只認得 twenty (20)、two (2)，22 被當成多編的數字 → 保留原文、還多一次重翻
# (.228 英→中 en_long：23 段保留 7 段)。只加到「原文允許的寫法」(_source_number_forms)，所以只會少攔、不會多攔。
# 合不成一個數的不算：one two three、two twenty (兩點二十)、年份 twenty twenty-four。
_EN_UNIT_WORDS = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen "
                                             "fourteen fifteen sixteen seventeen eighteen nineteen".split())}
_EN_TENS_WORDS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}
_EN_ORDINAL_UNITS = {w: i for i, w in enumerate("first second third fourth fifth sixth seventh eighth ninth".split(), 1)}
# P125：tenth…nineteenth、twentieth…ninetieth 只能是一串的最後一個詞 (one hundred twentieth → 120th；
# 原本不認這些詞，只換前半「the 100 twentieth anniversary」)。hundredth／thousandth 不收 (one hundredth 是分數)
_EN_ORDINAL_TENS = {w: i for i, w in enumerate("tenth eleventh twelfth thirteenth fourteenth fifteenth sixteenth seventeenth "
                                               "eighteenth nineteenth".split(), 10)}
_EN_ORDINAL_TENS.update({"twentieth": 20, "thirtieth": 30, "fortieth": 40, "fiftieth": 50, "sixtieth": 60, "seventieth": 70,
                         "eightieth": 80, "ninetieth": 90})
_EN_SCALE_WORDS = {"hundred": 100, "thousand": 1000, "million": 10 ** 6, "billion": 10 ** 9}
_EN_NUM_TOKEN = "|".join(sorted([*_EN_UNIT_WORDS, *_EN_TENS_WORDS, *_EN_ORDINAL_UNITS, *_EN_ORDINAL_TENS, *_EN_SCALE_WORDS],
                                key=len, reverse=True))
# P125：最前面的 a／an 後面是 hundred／thousand／million／billion、而且後面還有數字詞時一起收 (a hundred and fifty、a hundred thousand)；
# 單獨的「a hundred」不到兩個詞，照舊不算一串
# P141b：U+2010 (hyphen)、U+2011 (不斷行連字號) 和 "-" 一樣 (twenty‑two 原本不認，譯成 22 人被當成多編)；
# en dash (–) 常用來寫範圍 (pages twenty–thirty)，不當成 hyphen
_HY = "\\-\u2010\u2011"
_EN_NUM_RUN_RE = re.compile(rf"\b(?:an?\s+(?=(?:hundred|thousand|million|billion)\b))?(?:{_EN_NUM_TOKEN})"
                            rf"(?:(?:[\s{_HY}]+and)?[\s{_HY}]+(?:{_EN_NUM_TOKEN}))+\b", re.IGNORECASE)
_EN_SCALE_ORDINAL_AFTER_RE = re.compile(rf"[\s{_HY}]+(?:hundredth|thousandth|millionth|billionth)s?\b", re.IGNORECASE)
_EN_A_SCALE_RE = re.compile(r"\ban?\s+(hundred|thousand|million|billion)\b", re.IGNORECASE)


def en_compound_numbers(text: str) -> List[float]:
    """英文連著兩個以上的數字詞合成的數值：twenty-two → 22、on the twenty second of May → 22、two hundred → 200、
    one hundred and fifty thousand → 150000；另收「a hundred／a thousand」。合不成一個數的整串不回傳。
    P125：a hundred and fifty → 150 (另外照舊有 100)；序數詞後面切開的各段 (April first two thousand twenty six → 2026)、
    合不成一個數或看得出是範圍時 and 隔開的各段 (between two thousand and three thousand → 2000、3000) 也收。
    P141a：en_number_words_to_digits 不換的整串，這裡也不收成一個數 (_en_run_numbers)。"""
    text = text or ""
    out = [float(_EN_SCALE_WORDS[m.group(1).lower()]) for m in _EN_A_SCALE_RE.finditer(text)]
    for m in _EN_NUM_RUN_RE.finditer(text):
        out += _en_run_numbers(m.group(0), text[:m.start()], text[m.end():])
    for _a, _b, va, vb in _en_comma_pairs(text):        # P141b 補充：one thousand, two hundred and fifty 也可能是 1250
        if float(va + vb) not in out:
            out.append(float(va + vb))
    return out


_EN_SECOND_DATE_AFTER_RE = re.compile(r"\s+of\s+(?:(?:the|this|next|last)\s+month\b|(?:january|february|march|april|may|june|july|august"
                                      r"|september|october|november|december)\b)", re.IGNORECASE)


def _en_run_numbers(raw: str, before: str, after: str) -> List[float]:
    """一串英文數字詞 (前後文 before／after) 讀得出的數，同一個數只收一次。
    P141a：送模型前不換的整串 (en_number_words_to_digits)，這裡也不合成一個數，只收裡面各自成數的段——
    原本整串的數留在「原文允許的寫法」裡，錯的譯文會通過：
      a thirty second timeout → 32 (不是日期的 second；前面是月份、或後面接 of May／of this month 才是序數)；
      twenty and five → 25、between five hundred and one thousand → 501000 (範圍，見 _en_run_is_range)；
      twenty two-way radios → 22 (後面接「-字」的複合詞)；the second hundred → 200 (序數詞是一個數的結尾)。"""
    out: List[float] = []

    def add(words: Sequence[str]) -> Optional[int]:
        v = _en_run_value(words) if len(words) >= 2 else None
        if v is not None and float(v) not in out:
            out.append(float(v))
        return v
    parts = _en_run_parts(raw)
    words = [x for x in parts if x != "and"]
    ordinal = lambda w: w in _EN_ORDINAL_UNITS or w in _EN_ORDINAL_TENS   # noqa: E731
    is_range = _en_run_is_range(parts, before)
    duration = words[-1] == "second" and not (_EN_MONTH_BEFORE_RE.search(before) or _EN_SECOND_DATE_AFTER_RE.match(after))
    tail = bool(re.match(rf"[{_HY}][A-Za-z]", after)) and bool(re.search(r"\s", raw)) and words[-1] not in _EN_SCALE_WORDS
    whole = None
    if not (is_range or duration or tail or any(ordinal(w) for w in words[:-1])):
        whole = add(words)
    piece: List[str] = []
    for i, w in enumerate(words):                       # 序數詞後面切開的各段
        piece.append(w)
        if ordinal(w) or i == len(words) - 1:
            if len(piece) < len(words):
                # 序數詞後面直接接 hundred／thousand (the first hundred、the second hundred) 是「那一百個」：當成 one hundred
                add(["one"] + piece if piece[0] in _EN_SCALE_WORDS else piece)
            piece = []
    if duration or tail:                                # 最後一個詞不屬於這個數：one hundred twenty｜second、one hundred｜one-way
        add(words[:-1])
    if whole is None and _EN_MONTH_BEFORE_RE.search(before):
        for x in _en_day_and_year(words):               # P141b：April twenty eight two thousand twenty six → 28、2026
            if float(x) not in out:
                out.append(float(x))
    if "and" in parts and (whole is None or is_range):
        sides = " ".join(parts).split(" and ")
        for i in range(len(sides)):
            for j in range(i, len(sides)):              # 連續幾段接起來 (one hundred and twenty｜and｜two hundred and fifty)
                if (i, j) != (0, len(sides) - 1):       # 全部接起來就是整串：上面已經決定收不收
                    add(" ".join(sides[i:j + 1]).split())
    return out


def _en_small_value(words: Sequence[str]) -> Optional[int]:
    """一個或兩個以上的英文數字詞合成的數 (一個詞時只認基數 zero…ninety)。"""
    if len(words) == 1:
        return _EN_UNIT_WORDS.get(words[0], _EN_TENS_WORDS.get(words[0]))
    return _en_run_value(words)


def _en_year_value(words: Sequence[str]) -> Optional[int]:
    """年份：two thousand twenty six → 2026；兩段唸的 nineteen ninety nine → 1999 (前段 10–99、後段 10–99)。只收 1000–2999。"""
    v = _en_run_value(words) if len(words) >= 2 else None
    if v is None:
        for k in range(1, len(words)):
            a, b = _en_small_value(words[:k]), _en_small_value(words[k:])
            if a is not None and b is not None and 10 <= a <= 99 and 10 <= b <= 99:
                v = a * 100 + b
                break
    return v if v is not None and 1000 <= v <= 2999 else None


def _en_day_and_year(words: Sequence[str]) -> List[int]:
    """P141b：月份後面「日＋年份」連成一串、整串合不成一個數 (April twenty eight two thousand twenty six)：
    日 1–31、年份 1000–2999 的切法剛好只有一種時回傳 [日, 年]；沒有或不只一種時回傳 [] (寧可不收)。"""
    found = []
    for k in range(1, len(words)):
        day, year = _en_small_value(words[:k]), _en_year_value(words[k:])
        if day is not None and 1 <= day <= 31 and year is not None:
            found.append([day, year])
    return found[0] if len(found) == 1 else []


def _en_run_parts(raw: str) -> List[str]:
    """一串英文數字詞拆成小寫的詞 (and 留著)；最前面的 a／an (a hundred and fifty) 當成 one。"""
    parts = re.split(rf"[\s{_HY}]+", raw.lower())
    if parts[0] in ("a", "an"):
        parts[0] = "one"
    return parts


def _en_run_is_range(parts: Sequence[str], before: str) -> bool:
    """這一串的 and 不是一個數裡面的 and (P125)：前面是 between (between five hundred and one thousand 原本換成 501,000)，
    或 and 接在十位／個位後面 (between fifty and one hundred 原本換成 5,100；一個數裡面的 and 只接在 hundred／thousand／million 後面)。"""
    if "and" not in parts:
        return False
    if re.search(r"\bbetween\s+$", before, re.IGNORECASE):
        return True
    return any(p == "and" and parts[i - 1] not in _EN_SCALE_WORDS for i, p in enumerate(parts))


def _en_run_value(words: Sequence[str]) -> Optional[int]:
    """一串英文數字詞合成的數；合不成一個數回傳 None (one two three、two twenty、twenty twenty-four)。
    P125：thousand／million／billion 要由大到小 (two thousand three thousand 原本算成 5000)。"""
    total = cur = last_scale = 0
    for i, w in enumerate(words):
        low = cur % 100
        if w in _EN_SCALE_WORDS:
            if cur == 0 or (w == "hundred" and cur > 99):
                return None
            if w == "hundred":
                cur *= 100
            else:
                if last_scale and _EN_SCALE_WORDS[w] >= last_scale:
                    return None
                last_scale = _EN_SCALE_WORDS[w]
                total, cur = total + cur * _EN_SCALE_WORDS[w], 0
        elif w in _EN_TENS_WORDS:
            if low:
                return None
            cur += _EN_TENS_WORDS[w]
        elif w in _EN_ORDINAL_TENS:
            if low or i != len(words) - 1:
                return None
            cur += _EN_ORDINAL_TENS[w]
        else:
            v = _EN_UNIT_WORDS[w] if w in _EN_UNIT_WORDS else _EN_ORDINAL_UNITS[w]
            if low and not (low >= 20 and low % 10 == 0 and 1 <= v <= 9):   # 個位數只能接在 twenty…ninety 後面
                return None
            cur += v
    return total + cur


_EN_MONTH_BEFORE_RE = re.compile(r"\b(?:january|february|march|april|may|june|july|august|september|october|november|december)"
                                 r"\s+(?:the\s+)?$", re.IGNORECASE)


def en_number_words_to_digits(text: str) -> str:
    """英文連著兩個以上的數字詞改寫成阿拉伯數字 (送模型前，prepare_source 英翻中)：Twenty-two → 22、
    eight hundred thousand → 800,000、April twenty eighth → April 28th。Qwen3-ASR 英文把數字寫成字，
    .228 qwen3:4b 同 6 句各 3 次：寫成字只有 6/18 次數值譯對 (八十萬 → 八百萬、22 人 → 25 人)，寫成阿拉伯數字 18/18。
    只換合得成一個數的一串；單一個詞不換 (thirty seats 模型譯得對；換了「two-way」「two cents」這類說法會被數值檢查要求譯文有 2)。
    不換：合不成一個數的 (one two three、Seven Eleven、two twenty)、小數 (two point five)、
    前面不是月份的「… second」(thirty second timeout 是 30 秒，不是第 32)。
    P125 fuzz 另外不換 (原本會換錯)：範圍 (between five hundred and one thousand、fifty and one hundred，見 _en_run_is_range)、
    有 zero (press zero five)、後面接複合詞 (twenty two-way radios；整串都用 hyphen 連的 twenty-four-hour、最後是
    hundred／thousand 的 five hundred-unit 照換)、後面接 hundredth／thousandth (twenty five hundredths)、half a million and …。
    序數詞是一個數的結尾，後面的另外算 (the first hundred units 不換；April first two thousand twenty six → April first 2,026)。
    a hundred and fifty → 150 (單獨的 a hundred 照舊不換)；one hundred twentieth → 120th。"""
    def repl(m: "re.Match") -> str:
        raw, before, after = m.group(0), m.string[:m.start()], m.string[m.end():]
        if re.search(r"\bpoint\s*$", before, re.IGNORECASE) or re.match(r"\s*point\b", after, re.IGNORECASE):
            return raw
        return convert(raw, before, after)

    def convert(raw: str, before: str, after: str) -> str:
        found = list(re.finditer(r"[A-Za-z]+", raw))
        for wm in found[:-1]:                                   # 序數詞後面還有詞：在序數詞後面切開，兩段各自換
            if wm.group(0).lower() in _EN_ORDINAL_UNITS or wm.group(0).lower() in _EN_ORDINAL_TENS:
                head, tail = raw[:wm.end()], raw[wm.end():]
                lead = re.match(rf"[\s{_HY}]+(?:and[\s{_HY}]+)?", tail, re.IGNORECASE).group(0)
                return convert(head, before, tail + after) + lead + convert(tail[len(lead):], before + head + lead, after)
        parts = _en_run_parts(raw)
        words = [w for w in parts if w != "and"]
        if len(words) < 2:
            return raw
        if words[-1] == "second" and not _EN_MONTH_BEFORE_RE.search(before):
            return raw
        if _en_run_is_range(parts, before) or "zero" in words:
            return raw
        # 後面接「-字」：最後一個詞是 hundred／thousand／million (five hundred-unit) 或整串都用 hyphen 連 (twenty-four-hour) 才是這個數的複合詞
        if re.match(rf"[{_HY}][A-Za-z]", after) and re.search(r"\s", raw) and words[-1] not in _EN_SCALE_WORDS:
            return raw
        if _EN_SCALE_ORDINAL_AFTER_RE.match(after):
            return raw
        if re.match(r"an?\s", raw, re.IGNORECASE) and re.search(r"\bhalf\s+$", before, re.IGNORECASE):   # half a million and …
            return raw
        v = _en_run_value(words)
        if v is None:
            return raw
        suffix = ""
        if words[-1] in _EN_ORDINAL_TENS:
            suffix = "th"
        elif words[-1] in _EN_ORDINAL_UNITS:
            suffix = "th" if 10 <= v % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(v % 10, "th")
        return f"{v:,}{suffix}"
    keep = _en_comma_split_runs(text)
    return _EN_NUM_RUN_RE.sub(lambda m: m.group(0) if m.start() in keep else repl(m), text)


_EN_NUM_WORD_RE = re.compile(rf"\b(?:{_EN_NUM_TOKEN})\b", re.IGNORECASE)


def _en_comma_pairs(text: str) -> List[Tuple[int, int, int, int]]:
    """P141b：「one thousand, two hundred and fifty」這種：逗號前那一串以 thousand／million／billion 結尾、逗號後面是比它小的數。
    可能是一個數 (1,250，ASR 加了逗號)，也可能是兩個數。回傳 [(前一串的開頭, 後一串的開頭, 前一串的數, 後一串的數)]。
    逗號後面一樣大或更大的 (one thousand, two thousand) 是清單，不算。"""
    pairs = []
    for a in _EN_NUM_RUN_RE.finditer(text):
        wa = [w for w in _en_run_parts(a.group(0)) if w != "and"]
        va = _en_run_value(wa) if wa[-1] in ("thousand", "million", "billion") else None
        if va is None:
            continue
        c = re.match(r"\s*,\s*", text[a.end():])
        if not c:
            continue
        pos = a.end() + c.end()
        b = _EN_NUM_RUN_RE.match(text, pos) or _EN_NUM_WORD_RE.match(text, pos)
        if not b:
            continue
        wb = [w for w in _en_run_parts(b.group(0)) if w != "and"]
        vb = _en_run_value(wb) if len(wb) >= 2 else _EN_UNIT_WORDS.get(wb[0], _EN_TENS_WORDS.get(wb[0]))
        if vb is not None and 0 < vb < _EN_SCALE_WORDS[wa[-1]]:
            pairs.append((a.start(), b.start(), va, vb))
    return pairs


def _en_comma_split_runs(text: str) -> set:
    """P141b：_en_comma_pairs 的兩串都不換 (回傳開頭位置)：原本換成「1,000, 250」，模型看到的是兩個數；照原文送，
    不替說的人決定是一個數還是兩個。譯文要有哪些數由 _comma_numbers_present 另外檢查。"""
    return {x for a, b, _va, _vb in _en_comma_pairs(text) for x in (a, b)}


def _comma_numbers_present(src: str, translation: Optional[str], target: str) -> bool:
    """P141b 補充 (PC localnote 12-09)：_en_comma_pairs 的句子原文不換，所以數值比對不會要求譯文有這些數
    (只做不換時「1000台」「250台」「很多台」都通過)。譯文要有 {前、後兩個數} 或 {兩個相加} 其中一組；
    國字寫的 (一千兩百五十) 也算。其他句子 (沒有這種逗號、或判不出是英文、或翻成英文) 一律 True，行為不變。"""
    if not translation or target == "en" or not _judgeable_source(src):
        return True
    pairs = _en_comma_pairs(src)
    if not pairs:
        return True
    have = set(number_values(translation, words=True)) | set(number_values(cn_numerals_to_digits(translation)))
    have |= {float(v) for v in map(_cn_to_int, re.findall(r"[零〇一二兩两三四五六七八九十百千]{2,}", translation)) if v is not None}
    return all({float(va), float(vb)} <= have or float(va + vb) in have for _a, _b, va, vb in pairs)


def _source_number_forms(src: str, target: str) -> set:
    """原文裡數字的各種合法寫法 (譯文寫這些不算多編)：阿拉伯／國字／萬億換算 (number_values＋prepare_source＋
    cn_numerals_to_digits＋_cn_to_int「兩千零二十四」)、英文數字詞、月份 (number_values 不收「9月」)、鐘點的 12／24 小時制、半點。"""
    forms = set()
    texts = {src, prepare_source(src, target), cn_numerals_to_digits(src)}
    texts |= {prepare_source(cn_numerals_to_digits(src), target), cn_numerals_to_digits(prepare_source(src, target))}
    for t in texts:
        forms.update(number_values(t, words=True))     # 原文是英文時「the third floor」「eight lights」→ 3、8
        forms.update(en_compound_numbers(t))           # 「Twenty-two people」「two hundred units」→ 22、200 (12-08)
        forms.update(float(v) for v in map(_cn_to_int, re.findall(r"[零〇一二兩两三四五六七八九十百千]{2,}", t)) if v is not None)
        forms.update(float(m) for m in _SRC_MONTH_RE.findall(t))
        forms.update(float(_CN_SINGLE[m.group(0)]) for m in _LONE_CN_DIGIT_RE.finditer(t))
        for w in re.findall(r"[^\W\d_]+(?:-[^\W\d_]+)?", t.lower()):
            if w in _MONTH_NAMES:
                forms.add(float(_MONTH_NAMES[w]))
            if w in _FOREIGN_NUM_WORDS:
                forms.add(float(_FOREIGN_NUM_WORDS[w]))
        for h, half in _SRC_HOUR_RE.findall(t):
            h = int(h)
            forms.update({float(h), float(h % 12), float(h + 12) if h < 12 else float(h)})   # 20點 ↔ 8 PM、8點 ↔ 20:00
            if half:
                forms.add(30.0)
    return forms


def invented_clocks(src: str, translation: Optional[str]) -> List[str]:
    """原文完全沒有鐘點，譯文卻寫了鐘點 (「12月13日晚上」→「12:13 PM」：數字都是原文的，invented_numbers 看不到)。"""
    if not translation or not src or _SRC_ANY_CLOCK_RE.search(src) or not _judgeable_source(src):
        return []
    return list(dict.fromkeys(m.group(1).strip() for m in _TR_CLOCK_RE.finditer(translation)))


def _judgeable_source(src: str) -> bool:
    """P59：只判中文或英文原文。PC 真實譯文 audit：西文翻中文 (400000、30、1e+07) 原文的數字詞解析不到，約 11 段誤攔；
    日、阿拉伯、韓…文同理。英文：沒有帶附加符號的拉丁字母、外文功能詞不比英文功能詞多。"""
    if _OTHER_SCRIPT_RE.search(src) or source_is_japanese(src):
        return False
    if _CJK_RE.search(src):
        return True
    if _NON_EN_LATIN_RE.search(src):
        return False
    # 拉丁字母的原文要看得出是英文 (英文功能詞夠多) 才判：「Hay cuatrocientos mil viviendas」沒有重音也沒有外文功能詞；
    # 短句 (「Next topic.」) 看不出來就不判 (寧可漏，也不誤攔)
    from summary_utils import english_share
    words = re.findall(r"[a-z]+", src.lower())
    foreign = sum(w in _FOREIGN_FUNCTION_WORDS for w in words)
    # P141a：短句、或數字詞多的句子，英文功能詞的比例不夠 (數字詞不是功能詞)：「Twenty-two people have signed up.」原本不判，
    # 送模型的是寫成字的數字、譯成 25 人也不擋。連著兩個以上、合得成一個數的英文數字詞本身就是英文的證據；
    # 有外文功能詞、或整串都是英法／英西同形的詞 (six million、ten million) 時不算，照舊
    if not foreign and _en_number_evidence(src):
        return True
    return english_share(src) >= 0.5 and foreign * 5 <= len(words)


_EN_SHARED_NUM_WORDS = frozenset(("six", "four", "ten", "second", "million", "billion"))   # 法文 six／four／second、西文 ten、德法 million


def _en_number_evidence(text: str) -> bool:
    """有一串連著的英文數字詞讀得出一個數，而且裡面至少有一個只有英文才有的詞 (twenty、hundred、thousand、eighth…)。"""
    for m in _EN_NUM_RUN_RE.finditer(text):
        words = [w for w in _en_run_parts(m.group(0)) if w != "and"]
        if any(w not in _EN_SHARED_NUM_WORDS for w in words) and _en_run_numbers(m.group(0), text[:m.start()], text[m.end():]):
            return True
    return False


# 中文譯文裡單獨的「一」(前後不是數字)：「下一個」「一次」「一些」「一直」幾乎都不是數量 (P59 audit：英翻中誤攔 100 段全是 1)
_LONE_YI_RE = re.compile(r"(?<![0-9零〇一二兩两三四五六七八九十百千萬万億亿.])一(?![0-9零〇一二兩两三四五六七八九十百千萬万億亿])")
# 原文裡單獨一個國字數字也算原文有這個數 (P59：「上週三樓」的三被 cn_numerals 當成週三不換；ASR 亂碼「一提式」→「1st tier」)
_CN_SINGLE = {"一": 1, "二": 2, "兩": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
# 只收前後都不是數字的 (「週三樓」「一提式」)；「二七日」(ASR 把 27 日寫成二七日) 被翻成「7th」仍要抓 (PC audit 算真的錯)
# 前面是「週／周／星期／禮拜」時是星期幾，不是數字——除非後面接量詞 (「上週三樓」= 上週＋三樓)；
# 不然「週五回報」→「the week of the 5th」會因為原文有「五」而抓不到
_LONE_CN_DIGIT_RE = re.compile(r"(?<![0-9零〇一二兩两三四五六七八九十百千萬万億亿])"
                               r"(?:(?<![週周期拜])[一二兩两三四五六七八九十]|(?<=[週周期拜])[一二三四五六](?=[樓楼層层號号個个位人台臺次件]))"
                               r"(?![0-9零〇一二兩两三四五六七八九十百千萬万億亿])")


def invented_numbers(src: str, translation: Optional[str], target: str) -> List[float]:
    """譯文有、原文沒有的數值 (已排除換了寫法的同一個數)。只看阿拉伯數字 (含 K／M 簡寫、萬億 million 換算)，
    不看英文數字詞：「最初の議題」→「The first topic」、「首先」→「first」原文本來就沒有數字。
    翻成中文時譯文的國字數字先換成阿拉伯數字再比。"""
    if not translation or not src:
        return []
    if not _judgeable_source(src):
        # P156：外語原文 (法／西／馬來／日／韓) 翻中文，原文完全沒有數字時也查 (原本一律不查)。原文有數字時照舊不查
        # (P59：數字詞、寫法讀不全會誤攔；這時原文的數字仍要出現在譯文，numbers_ok 照樣擋譯錯的)；其他語言照舊不查
        if target != "zh" or foreign_source_lang(src) is None or _foreign_source_has_numbers(src, target):
            return []
        have = _foreign_number_forms(src, target)
        translation = _expand_sci(translation)
    else:
        have = _source_number_forms(src, target)
    t = cn_numerals_to_digits(_LONE_YI_RE.sub("", translation)) if target == "zh" else translation
    # 「80K」只算 80,000 (number_values 會另外讀出 80)：K／M 簡寫先拿出來，其餘再給 number_values
    vals = number_values(_EN_KM_RE.sub(" ", t)) + [float(m.group(1).replace(",", "")) * (1000 if m.group(2) in "Kk" else 10 ** 6)
                                                for m in _EN_KM_RE.finditer(t)]
    # 0 不算：「2:00 hours」「12:00 PM」的 00 是寫法，真的多編的鐘點靠小時那個數字抓 (P58 誤攔)
    return sorted({v for v in vals if v not in have and v != 0})


_WEEKDAY_SRC_RE = re.compile(r"(?:週|周|星期|禮拜|礼拜)([一二三四五六日天])")
_WEEKDAY_NUM = {"一": (1,), "二": (2,), "三": (3,), "四": (4,), "五": (5,), "六": (6,), "日": (7, 1), "天": (7, 1)}
_WEEKDAY_EN = {"一": "Monday", "二": "Tuesday", "三": "Wednesday", "四": "Thursday", "五": "Friday", "六": "Saturday",
               "日": "Sunday", "天": "Sunday"}
# 原文的日期 (幾日／幾號)：「週日」「星期日」的日不算
_SRC_DAY_OF_MONTH_RE = re.compile(r"(?<![週周期拜])[0-9零〇一二兩两三四五六七八九十]+\s*[日號号]")


def fix_weekday_as_date(src: str, translation: Optional[str], target: str) -> Optional[str]:
    """P59：原文是週幾、沒有任何日期，譯文卻寫成同一個數字的日期 (「週五回報」→「the week of the 5th」、
    「週日前」→「before the 1st」)：換回星期名稱。數字要對得上週幾 (週五 ↔ 5th)、譯文還沒有那個星期名稱才換。"""
    if target != "en" or not translation or not src or _SRC_DAY_OF_MONTH_RE.search(src):
        return translation
    out = translation
    for d in dict.fromkeys(_WEEKDAY_SRC_RE.findall(src)):
        name = _WEEKDAY_EN[d]
        if name.lower() in out.lower():
            continue
        nums = "|".join(str(n) for n in _WEEKDAY_NUM[d])
        out = re.sub(r"\b(?:the week of )?the (?:" + nums + r")(?:st|nd|rd|th)\b", name, out, count=1)
    return out


# 英翻中譯文寫成「下1個議題」「下1次」(P60，PC 真實資料 4 段)：改回「下一個」。前面是「剩下／留下／以下…」的不動
# (「剩下1個名額」是 1 個)，後面不是這幾個量詞的不動 (「下1樓」是一樓)
_NEXT_ONE_RE = re.compile(r"(?<![剩留以底手部鄉乡樓楼地天上之])下1(?=[個个次步場场輪轮項项題题篇段位])(?![0-9])")


def fix_next_one(translation: Optional[str], target: str) -> Optional[str]:
    if target != "zh" or not translation:
        return translation
    return _NEXT_ONE_RE.sub("下一", translation)


# 譯文的星期換成別天 (12-24 .228：葡文「quarta-feira」(週三，字面是「第四」) 4B 翻成「週四」，中翻英「週五回報」→「by Thursday」；
# 已存 16,272 段裡講到星期的 1,939 段有 7 段)。原文、譯文各只講到一個星期、又不是同一天時，照原文改譯文。
_ZH_DAY_RE = re.compile(r"(週|周|星期|禮拜|礼拜)([一二三四五六日天])")
_EN_DAY_RE = re.compile(r"\b(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)\b", re.I)
# 後面接量詞、數字單位就不是星期 (「一週四次」「上週三樓」「下週五百台」)：看不準，整段不動
_ZH_DAY_COUNTER_RE = re.compile(r"(?:週|周|星期|禮拜|礼拜)[一二三四五六日天](?=[次個个人件場场位樓楼號号台臺天日小時时百千萬万十遍輪轮項项點点成分]|回(?![報报覆复應应來来]))")
# 原文講的是「離那天幾天」(前一天、兩天後、三天內)，譯文寫別天可能是算好的 → 整段不動。寧可漏改 (維持模型原樣)，不要把對的期限改錯
# (12-25 Mac P258 低9：「Drei Tage nach Montag」譯對的週四被改成週一；原本只認「前一天／後一天」)
_NUM_CH = "[0-9〇零一二兩两三四五六七八九十]+"
_DAY_SHIFT_RE = re.compile(
    # 複數的「幾天」一律算；單數的 day／hari／يوم 平常也接在星期旁邊，要連著前／後才算
    r"\b(?:days|jours|d[ií]as|giorni|(?:werk|arbeits)?tagen?|(?:werk|arbeits)tag|أيام|يومين|يومان)\b"
    r"|\b(?:day|night|evening|morning|hours?) (?:before|after|prior|earlier|later|from|following)\b|\b(?:next|following|previous|preceding) day\b|\beve of\b"
    r"|\b(?:jour|nuit|soir|heures?) (?:avant|après|suivant|précédent|plus t)|\b(?:avant-)?veille\b|\b(?:sur)?lendemain\b"
    r"|\b(?:d[ií]a|noche|noite|horas?) (?:antes|despu[ée]s|depois|ap[óo]s|siguiente|seguinte|anterior|previo)\b|\b(?:ante)?v[ií]spera\b|\b(?:ante)?véspera\b"
    r"|\b(?:giorno|notte|or[ae]) (?:prima|dopo|successiv|seguent|precedent)|\b(?:anti)?vigilia\b|\bindomani\b"
    r"|\b(?:tag|nacht|abend|stunden?) (?:vor|nach|davor|danach|darauf|vorher|zuvor|später|früher|auf|zum)\b|\bvor(?:tag|abend)|\bfolgetag|\bübermorgen\b"
    r"|\b(?:se)?(?:hari|malam|jam) (?:kerja |bekerja )?(?:sebelum|selepas|setelah|sesudah|kemudian|berikut)"
    # 中、日文：「N 天」一律算；「N 日」也是日期，要連著前／後／內才算
    r"|" + _NUM_CH + r"\s*[個个]?\s*(?:工作)?天|" + _NUM_CH + r"\s*[個个]?\s*(?:小時|小时|時間|(?:工作|営業)?日)\s*[之以]?[前後后內内間间]"
    r"|[前後后隔過过早晚]\s*" + _NUM_CH + r"\s*[個个]?\s*(?:工作)?(?:日|小時|小时)|[前後后隔]天|隔日|翌[日朝々]|次[日の]|前日|前の[日晩]|前夜"
    r"|قبل يوم|بعد يوم", re.I)
# 「Frau Sonntag」「Señor Domingo」：稱謂後面的星期詞是姓
_TITLED_WORD_RE = re.compile(r"\b(?:mr|mrs|ms|dr|prof|herrn?|frau|monsieur|madame|mme|señora?|senhora?|sra?|signora?|sig)\.?\s+"
                             r"(?:(?:dr|prof)\.?\s+)?([^\W\d_]+)", re.I)


def fix_swapped_weekday(src: str, translation: Optional[str], target: str) -> Optional[str]:
    if not translation or not src or src == translation:
        return translation
    if not (_ZH_DAY_RE.search(translation) or _EN_DAY_RE.search(translation)):      # 多數段落沒有星期：先擋掉
        return translation
    from summary_utils import _said_weekdays          # 各語言的星期詞 (和紀要的星期對照同一份)
    said, wrote = _said_weekdays(src), _said_weekdays(translation)
    if len(said) != 1 or len(wrote) != 1 or said == wrote:
        return translation
    if _ZH_DAY_COUNTER_RE.search(src) or _ZH_DAY_COUNTER_RE.search(translation) or _DAY_SHIFT_RE.search(src) \
            or any(_said_weekdays(name) for name in _TITLED_WORD_RE.findall(src)):
        return translation
    day = said.pop()
    en = _EN_WEEKDAY["一二三四五六日"[day]]
    out = _ZH_DAY_RE.sub(lambda m: m.group(1) + "一二三四五六日"[day], translation)
    return _EN_DAY_RE.sub(lambda m: en.lower() if m.group(0).islower() else en.upper() if m.group(0).isupper() else en, out)


def postfix(src: str, translation: Optional[str], target: str) -> Optional[str]:
    """模型輸出的固定修正：重複迴圈 (collapse_repeats)、數字 (fix_numerals)、職稱 (fix_titles)、職稱後的中文人名轉拼音 (romanize_titled_names)、
    姓名後的中文職稱 (fix_name_zh_titles)、常見商用詞 (fix_common_zh_words)、中文星期 (fix_weekdays)、臺灣縣市名 (fix_place_names)、
    星期換成別天 (fix_swapped_weekday，放最後：前面幾步會補上或換掉星期)。"""
    # 中文星期、常見商用詞、縣市名先換掉：姓名前後緊接這些中文字時 (「Team Lead蔡星期五」「全员培训劉課長」「新竹劉課長」)
    # 姓名的比對 (前後不能是中文字) 不成立，原本要做第二次才換 (P10、P11)。後面原本那幾次照舊 (都是做兩次一樣)
    translation = fix_place_names(src, fix_common_zh_words(fix_weekdays(collapse_repeats(translation), target), target), target)
    out = romanize_titled_names(src, fix_titles(src, fix_numerals(src, translation, target), target), target)
    out = fix_cjk_name_titles(src, fix_name_zh_titles(src, out, target), target)
    out = fix_place_names(src, fix_weekdays(fix_common_zh_words(out, target), target), target)
    # 姓名轉成拼音後才變成連續重複 (「Team Lead蔡 Team Lead Cai …」)：最後再收一次 (P11)
    # 拿掉編出的年份後才變成連續重複 (「and March 21」×4)：收重複放在最後 (P30 慢速 fuzz)
    # 週幾被翻成日期 (P59) 在拿掉編出的時間之後換
    out = collapse_sentence_loops(collapse_repeats(fix_weekday_as_date(
        src, drop_invented_time(src, collapse_repeats(fix_wrong_place(src, out, target)), target), target)))
    # 地名重複 (「Taichung Taichung Taichung」) 要到 collapse_sentence_loops 才收成一次，fix_wrong_place 只換「剛好一次」：
    # 最後再判斷一次 (P59 慢速 fuzz；P59 之前就有，原本做第二次 postfix 才換成 Hsinchu)
    return fix_swapped_weekday(src, fix_next_one(fix_wrong_place(src, out, target), target), target)


# ---------------------------------------------------------------- P156：外語原文翻中文的數字保護
# 原本外語原文 (_judgeable_source False) 只比「原文的阿拉伯數字」：數字寫成字 (trente-deux、treinta y dos、三十二人、삼십이) 讀不到、
# 譯錯也放過；多編的數字不查。現在原文判得出是法／西／馬來／日／韓文 (12-24 加葡／義／德文)、而且翻成中文時：
#   - 原文先用 num_words 的正規化把數字詞換成阿拉伯數字 (和評分同一份程式；required=True：冠詞 un／una／satu、序數詞、neuf 不換)；
#   - 法、西文的小數逗號 (3,5 %) 讀成 3.5；韓文 만／천／억、日文 1億2千万 整串換算；韓文「3월」當月份 (同「3月」)；
#   - 譯文另外用整串讀法 (「1億2千萬」＝120000000、「350萬」) 比；
#   - 多編的數字也查 (原文的數字、數字詞、序數、月份、鐘點都算原文有)。
# 英文、中文原文 (_judgeable_source True)、翻成英文、判不出語言的外語：完全照舊 (check_source＝prepare_source)。
_HANGUL_RE = re.compile(r"[가-힯]")
_LANG_HINT_WORDS = {
    "fr": frozenset("le les des du et est une pour dans avec sur au aux pas qui ce sont nous vous avons avez il ils elle elles "
                    "on ont été cette ces mais donc beaucoup très aussi".split()),
    "es": frozenset("el los las del que y o por para con una lo su al es hay son está están tenemos hemos muy pero este esta "
                    "estos estas también muchas muchos".split()),
    "ms": frozenset("yang dan di ini itu dengan untuk tidak ada kami kita akan dari ke juga pada dalam sudah telah boleh perlu "
                    "orang saya anda mereka adalah".split()),
    # 12-24 葡、義、德文：原本被判成法／西／馬來文，葡文的「dos」(＝的) 被當成西文的 2，譯文沒有 2 就保留原文 (.229 回報 20261220_110047)
    # 和法／西／馬來文共用、而且那邊也列了的詞 (para、que、o、le、es、des) 兩邊都列：不影響誰多，平手照舊判法／西／馬來文。
    # 那邊沒列的共用詞 (no、la、un、non、ma) 不列：法、西文句子會多算葡、義文的分。
    "pt": frozenset("o os as do da dos das em na nas um uma não é são está estão mais mas também com para que por pelo pela ao aos isso isto este esta "
                    "esse essa foi foram seu sua nosso nossa temos vamos tem têm pode muito muita nós você vocês eu ele ela até já ainda então "
                    "tudo hoje agora depois quando bom boa bem obrigado obrigada".split()),
    "it": frozenset("il lo le gli i o di della dei delle degli che con una è sono uno per ho abbiamo hanno anche questo questa questi queste nel nella alla "
                    "come più molto ci dal dalla sul sulla ed io noi entro oggi bene quindi dopo ogni tutti tutto quando perché così essere stato "
                    "stata loro".split()),
    "de": frozenset("der die das des es und ist ein eine einen nicht wir ich sie mit für auf von zu den dem im auch wird werden haben hat sind aber "
                    "oder bis noch wie nach bei aus dass sich am zum zur".split()),
}
_LANG_HINT_CHARS = {"fr": set("èêëàâçùûôîïœ"), "es": set("ñáíóúü¿¡"), "pt": set("ãõáíóúâêôç"), "it": set("ìòèàù"), "de": set("äöüß")}
_FOREIGN_NORM = {"fr": fr_num_norm, "es": es_num_norm, "ms": ms_num_norm, "ja": ja_num_norm, "ko": ko_num_norm,
                 "pt": pt_num_norm, "it": it_num_norm, "de": de_num_norm}
_DEC_COMMA_RE = re.compile(r"(?<![\d.,])(\d+),(\d{1,2})(?![\d,.])")


def foreign_source_lang(src: str) -> Optional[str]:
    """原文是哪一種外語 (P156 的數字保護用)：ja (假名)、ko (諺文)、fr／es／pt／it／de／ms (拉丁字母：各語言的功能詞、附加符號字母、數字詞
    誰多就是誰，一樣多就判不出)。英文、中文 (_judgeable_source True)、其他文字、判不出的回 None。"""
    if not src or _judgeable_source(src):
        return None
    if source_is_japanese(src):
        return "ja"
    if _HANGUL_RE.search(src) and not _KANA_RE.search(src):
        return "ko"
    if _OTHER_SCRIPT_RE.search(src) or _CJK_RE.search(src):
        return None
    low = src.lower()
    words = re.findall(r"[^\W\d_]+", low)
    score = {lang: sum(w in hints for w in words) + sum(c in _LANG_HINT_CHARS.get(lang, ()) for c in low)
             for lang, hints in _LANG_HINT_WORDS.items()}
    score["fr"] += sum(w in _FR_NUM_HINTS for w in words)
    score["es"] += sum(w in _ES_NUM_HINTS for w in words)
    score["ms"] += sum(w in _MS_NUM_HINTS for w in words)
    best = max(score.values())
    winners = [lang for lang, v in score.items() if v == best]
    old = [lang for lang in winners if lang in ("fr", "es", "ms")]     # 和葡／義／德文平手：照加這三種之前的判斷
    winners = old or winners
    return winners[0] if best > 0 and len(winners) == 1 else None


_FR_NUM_HINTS = frozenset("deux trois quatre cinq sept huit dix onze douze treize quatorze quinze seize vingt trente quarante "
                          "cinquante soixante cent cents mille".split())
_ES_NUM_HINTS = frozenset("dos tres cuatro cinco seis siete ocho nueve diez once doce trece catorce quince veinte treinta "
                          "cuarenta cincuenta sesenta setenta ochenta noventa cien ciento mil".split())
_MS_NUM_HINTS = frozenset("dua tiga empat lima enam tujuh lapan delapan sembilan sepuluh sebelas belas puluh ratus ribu juta".split())


def _foreign_check(src: str, target: str, required: bool = True) -> Optional[str]:
    """外語原文翻中文時，比對數字用的原文 (數字詞換成阿拉伯數字、小數逗號 → 小數點)；不是這種情形回 None。
    不改送給模型的原文 (prepare_source 照舊)。"""
    lang = foreign_source_lang(src) if target == "zh" else None
    if lang is None:
        return None
    t = _FOREIGN_NORM[lang](src, required=required)
    return _DEC_COMMA_RE.sub(r"\1.\2", t) if lang in ("fr", "es", "pt", "it", "de") else t


def check_source(src: str, target: str) -> str:
    """數值比對 (numbers_ok) 用的原文：外語原文翻中文時是 _foreign_check，其他照舊是 prepare_source。"""
    f = _foreign_check(src, target)
    return prepare_source(src, target) if f is None else f


_SCI_RE = re.compile(r"(?<![A-Za-z0-9_.])(\d+(?:\.\d+)?)[eE]\+?(\d{1,2})(?![A-Za-z0-9_.])")   # 前後是中文字也算 (「共1e+07歐元」)


def _sci_value(m: "re.Match") -> str:
    v = Decimal(m.group(1)) * 10 ** int(m.group(2))
    return str(int(v)) if v == int(v) else format(v.normalize(), "f")


def _expand_sci(text: str) -> str:
    """科學記號「1e+07」→ 10000000 (P59：模型把 Diez millones 譯成「1e+07歐元」，number_values 讀成 1 和 7)。"""
    return _SCI_RE.sub(_sci_value, text)


_CN_APPROX_RE = re.compile(r"(?<![零〇一二兩两三四五六七八九十百千萬万億亿0-9])(一|二|兩|两|三|四|五|六|七|八)(二|兩|两|三|四|五|六|七|八|九)"
                           r"(?=[個个人位名台臺天週周年次件項项場场輪轮組组家條条張张種种類类])")
_CN_APPROX_VAL = {"一": 1, "二": 2, "兩": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
_PM_CLOCK_RE = re.compile(r"(?:下午|晚上|傍晚|晚間|晚间)\s*(\d{1,2})\s*[點点時时]")
# 譯文的國字數字，量詞範圍比 cn_numerals_to_digits 寬 (只用在外語原文的比對，不改譯文)：「三種情況」「下午三時」「二樓」
_ZH_NUM_CHARS = "零〇一二兩两三四五六七八九十百千萬万億亿"
_ZH_WIDE_COUNTER_RE = re.compile(rf"(?<![{_ZH_NUM_CHARS}0-9])([{_ZH_NUM_CHARS}]+)(?=[種种類类時时樓楼層层級级期頁页章節节歲岁堂間间所座部本份篇隻只杯瓶箱盒包套批項项點点個个人位名台臺天週周年次場场輪轮件條条張张家組组倍款萬万億亿%％])")
_ZH_RATIO_RE = re.compile(rf"([{_ZH_NUM_CHARS}0-9]+)\s*成\s*([一二三四五六七八九0-9])?(?![{_ZH_NUM_CHARS}0-9])")


def _zh_int(run: str):
    from num_words import mixed_cjk_int
    v = mixed_cjk_int(run)
    return None if v is None else v


def _zh_alt_readings(translation: str, check_src: str = "") -> str:
    """中文譯文的另一種讀法 (P156／P156b，只用在外語原文翻中文的比對；只多給讀法，不改譯文、不會讓原本對得上的變成對不上)：
    - postfix 原本會做的國字換算 (cn_numerals_to_digits、缺的數 _cn_numerals_for_missing)，但不改顯示的譯文；
    - 量詞範圍更寬的國字數字 (三種情況、下午三時、二樓)、比例「二成」「三成五」→ 20、35 (日文「二割」)；
    - 整串「1億2千萬」→ 120,000,000、「350萬」→ 3,500,000、科學記號 1e+07、概數「兩三個」→ 2 和 3、「下午3點」「下午三時」→ 15、
      「15:00」→ 3。"""
    t = translation or ""
    extra = []
    conv = cn_numerals_to_digits(t)
    extra.append(conv)
    if check_src:
        extra.append(_cn_numerals_for_missing(check_src, conv))
    for m in _ZH_WIDE_COUNTER_RE.finditer(t):
        v = _zh_int(m.group(1))
        if v is not None:
            extra.append(str(v))
    for m in _ZH_RATIO_RE.finditer(t):
        a, b = _zh_int(m.group(1)), _zh_int(m.group(2)) if m.group(2) else 0
        if a is not None and b is not None and a < 10:
            extra.append(f"{a * 10 + b}%")
    for m in _CN_APPROX_RE.finditer(t):
        a, b = _CN_APPROX_VAL[m.group(1)], _CN_APPROX_VAL[m.group(2)]
        if b == a + 1:
            extra += [str(a), str(b)]
    for src_t in (t, conv, " ".join(extra)):
        extra += [str(int(h) + 12) for h in _PM_CLOCK_RE.findall(src_t) if int(h) < 12]
    extra += [str(int(h) - 12) for h in re.findall(r"(?<!\d)(1[3-9]|2[0-3])\s*[:：]\s*\d{2}", t)]   # 15:00 ↔ 午後三時
    try:
        extra.append(prepare_source(_expand_sci(t), "en"))
    except Exception:   # 整串讀法只是多給一種讀法，失敗就不給 (照原本的讀法比)
        logger.warning("[translate] composite reading failed for %r", t[:40])
    return " ".join(extra)


def _numbers_ok_for(src: str, translation: str, target: str) -> bool:
    """unit_ok／重翻後挑譯文用的數值比對：外語原文翻中文用 _foreign_check＋譯文整串讀法，其他和原本 numbers_ok(prepare_source) 一樣。"""
    f = _foreign_check(src, target)
    if f is None:
        return numbers_ok(prepare_source(src, target), translation)
    return numbers_ok(f, translation, alt=_zh_alt_readings(translation, f))


def _foreign_source_has_numbers(src: str, target: str) -> bool:
    """外語原文有沒有數字 (阿拉伯數字、數字詞、日韓的數字；冠詞 un／una、序數詞不算)，夾在裡面的英文數字詞 (twenty two) 也算。"""
    return bool(number_values(_foreign_check(src, target, True) or "") or number_values(src) or en_compound_numbers(src))


def _foreign_number_forms(src: str, target: str) -> set:
    """外語原文裡數字的各種合法寫法 (譯文寫這些不算多編)：_source_number_forms 之外，再加數字詞 (含冠詞、序數)、
    整串換算、月份 (3月、3월)、鐘點 (15h、15시、15時 → 3、15)。"""
    have = set(_source_number_forms(src, target))
    for required in (True, False):
        t = _foreign_check(src, target, required) or ""
        have |= set(number_values(t, words=True))
        have |= {float(m) for m in re.findall(r"(\d{1,2})\s*月", t)}
        for h in re.findall(r"(\d{1,2})\s*(?:시|時|h\b|heures?\b|horas?\b|jam\b)", t):
            h = int(h)
            have |= {float(h), float(h % 12), float(h + 12) if h < 12 else float(h)}
    return have


def unit_ok(src: str, translation: Optional[str], target: str) -> bool:
    """這個單位的譯文可用：有內容、翻英文時沒夾中文字、數值都在。"""
    return bool(translation) and not untranslated_left(translation, target) \
        and _numbers_ok_for(src, translation, target) and not _invented_blocks(src, translation, target) \
        and _comma_numbers_present(src, translation, target)


def _invented_blocks(src: str, translation: Optional[str], target: str) -> bool:
    """INVENTED_NUMBERS_MODE == "keep" 且譯文多編了數字：這個譯文不能用。"""
    return INVENTED_NUMBERS_MODE == "keep" and bool(invented_in_translation(src, translation, target))


def _in_number(s: str, i: int) -> bool:
    """s[i] 夾在數字中間 (千分位「12,345」、小數「3.75」、連續數字)：切在 i 之前或把 s[i] 當切點都會拆開數字。"""
    if i <= 0 or i >= len(s):
        return False
    a, b = s[i - 1], s[i]
    if b in ",. " and i + 1 < len(s):
        return a.isdigit() and s[i + 1].isdigit()
    return (a.isdigit() or a in ",.") and b.isdigit() and (a.isdigit() or (i >= 2 and s[i - 2].isdigit()))


def _split_long(sentence: str, limit: int) -> List[str]:
    """太長的句子切成 ≤ limit 字的翻譯單位：在後半段最後一個「，,、 」後切，沒有就硬切。
    不切在數字中間 (S13：「1500萬」硬切成「1」＋「500萬」兩個單位各自通過數值比對，組回去金額錯了)：
    夾在數字中間的「,」「 」不當切點，硬切落在數字裡就退到那串數字之前 (整串都是數字才照原樣硬切)。"""
    out = []
    while len(sentence) > limit:
        cut = max((i for i in range(limit) if sentence[i] in "，,、 " and not _in_number(sentence, i)), default=-1)
        if cut >= limit // 2:
            cut += 1
        else:
            cut = limit
            while cut > 0 and _in_number(sentence, cut):
                cut -= 1
            if cut == 0:
                cut = limit
        out.append(sentence[:cut].strip())
        sentence = sentence[cut:].strip()
    if sentence:
        out.append(sentence)
    return out


def parse_lines(text: str) -> List[Tuple[str, List[str]]]:
    """逐字稿 → [(說話人編號或空字串, [單位…])]，每個元素是原文的一行。"""
    rows: List[Tuple[str, List[str]]] = []
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        m = _LABEL_RE.match(line)
        spk = (m.group(2) or m.group(3)) if m else ""
        body = line[m.end():] if m else line
        units = [u for s in _SENT_END_RE.split(body) if s.strip() for u in _split_long(s.strip(), UNIT_CHARS)]
        if units:
            rows.append((spk, units))
    return rows


def group_chunks(units: Sequence[Tuple[int, str]], limit: Optional[int] = None) -> List[List[Tuple[int, str]]]:
    """要送模型的 (單位索引, 原文) 依序合成請求，每個請求原文 ≤ limit 字 (預設 CHUNK_CHARS)；
    第一個請求較小 (FIRST_CHUNK_CHARS)，網頁比較快看到第一段譯文 (11-19 實測 GS3 30 分中翻英第一段 80 s 才出現)。"""
    limit = CHUNK_CHARS if limit is None else limit
    first = min(FIRST_CHUNK_CHARS, limit)
    chunks: List[List[Tuple[int, str]]] = []
    buf: List[Tuple[int, str]] = []
    size = 0
    for idx, u in units:
        if buf and size + len(u) > (first if not chunks else limit):
            chunks.append(buf)
            buf, size = [], 0
        buf.append((idx, u))
        size += len(u)
    if buf:
        chunks.append(buf)
    return chunks


def build_prompt(chunk: Sequence[Tuple[int, str]], target: str, retry: bool = False) -> str:
    """retry=True：單獨重翻沒過檢查的那段，提示多一句「數字照原樣保留」。
    11-24 .228 Hailo qwen3:1.7b：「我建議先簽50臺的試單…」「…11月7日的週會…」用同一個提示重翻，輸出跟第一次一字不差
    （數字漏掉／11月7日翻成 11th day），批次加重翻 2 次都白費、只能保留原文；加這句後 2 句 × 3 次全部翻對。
    批次提示不變：已經翻得好的段不受影響。"""
    lines = "\n".join(f"{n}| {prepare_source(u, target)}" for n, (_i, u) in enumerate(chunk, 1))
    if target == "en":
        head = "Translate into English. Keep every number exactly as written:" if retry else "Translate into English:"
    else:
        head = "翻成繁體中文，數字照原樣保留：" if retry else "翻成繁體中文："
    return f"{head}\n{lines}"


def parse_output(out: str, n: int) -> Dict[int, str]:
    """模型輸出 → {第幾行 (1 起算): 翻譯}；編號超出範圍、空白的行不收。"""
    got: Dict[int, str] = {}
    for line in (out or "").splitlines():
        m = _NUM_LINE_RE.match(line)
        if not m:
            continue
        k, t = int(m.group(1)), m.group(2).strip()
        if 1 <= k <= n and t and k not in got:
            got[k] = t
    if not got:
        # 模型把格式裡的「N」照抄 (11-19 exp_first2：Hailo 第一段 19 行都寫成「N| …」，整段改成逐句重翻，多花約 4 分鐘)：
        # 行數剛好等於輸入行數時依序對應
        lit = [m.group(1).strip() for m in map(_LITERAL_N_RE.match, (out or "").splitlines()) if m]
        if len(lit) == n and all(lit):
            got = {k: t for k, t in enumerate(lit, 1)}
    return got


def assemble(rows: Sequence[Tuple[str, List[str]]], done: Dict[int, str], target: str,
             upto: Optional[int] = None) -> str:
    """把翻好的單位依原本的行組回去 (upto：只組到第幾個單位，逐段顯示用；沒翻到的單位保留原文)。"""
    out, idx = [], 0
    sep = " " if target == "en" else ""
    for spk, units in rows:
        if upto is not None and idx >= upto:
            break
        parts = []
        for u in units:
            if upto is not None and idx >= upto:
                break
            parts.append(done.get(idx, u))
            idx += 1
        label = (f"Speaker {spk}: " if target == "en" else f"說話人{spk}：") if spk else ""
        out.append(label + sep.join(p.strip() for p in parts))
    return "\n".join(out)


async def _complete(prompt: str, target: str, num_predict: int, *, hailo_only: bool, cpu_first: bool,
                    should_stop: Callable[[], bool]) -> Optional[str]:
    """串流取得翻譯；should_stop() 成立就關掉串流 (Ollama 隨即停止生成) 回傳 None。
    CPU 預填一段約 40 s 沒有 token，所以另外每 POLL_SEC 秒檢查一次 (同 meeting_minutes.stream_map_notes_cpu)。"""
    async def consume() -> str:
        parts: List[str] = []
        stream = aiter_chat_stream(prompt, system=SYSTEM[target], temperature=0.1, num_predict=num_predict,
                                   timeout=REQUEST_TIMEOUT_SEC, hailo_retries=1, hailo_only=hailo_only, cpu_first=cpu_first)
        async with contextlib.aclosing(stream):
            async for token, _done, _backend in stream:
                parts.append(token)
                # 陷入重複迴圈就停 (關掉串流，模型隨即停止生成)：後面只會一直重複，postfix 會把重複收成一次
                if len(parts) % LOOP_CHECK_TOKENS == 0 and has_repeat_loop("".join(parts[-LOOP_TAIL_TOKENS:])):
                    logger.info("[Translate] 譯文陷入重複迴圈，%d token 時停止", len(parts))
                    break
        return "".join(parts)

    task = asyncio.ensure_future(consume())
    try:
        while not task.done():
            await asyncio.wait({task}, timeout=POLL_SEC)
            if not task.done() and should_stop():
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
                return None
    except asyncio.CancelledError:
        # 外層被取消 (即時翻譯停掉：取消錄音、尾端逾時)：內層串流也要取消並關掉，不然 Hailo 一直生成成孤兒 (S16)
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):   # 內層剛好丟的錯不蓋掉取消
            await task
        raise
    return task.result()


def _num_predict(chunk: Sequence[Tuple[int, str]], target: str) -> int:
    chars = sum(len(u) for _i, u in chunk)
    # 中翻英：每個中文字約 1.2 token；英翻中：每個英文字元約 0.5 token；加上編號
    est = chars * (1.3 if target == "en" else 0.7) + 6 * len(chunk)
    return int(min(900, max(120, est)))


async def _translate_flat(flat: Sequence[str], target: str,
                          on_progress: Optional[Callable[[int, int, Dict[int, str], int], None]],
                          should_stop: Callable[[], bool], use_cpu: bool, one_chunk: bool = False) -> Dict[str, Any]:
    """one_chunk：要翻的單位合成一個請求 (即時翻譯：呼叫端已控制字數)。
    逐字稿與紀要共用：flat 是依序的翻譯單位；已是目標語言的照抄，其餘依序合成請求，Hailo 與 CPU 兩路同時翻。
    on_progress(已翻段數, 總段數, done, 從頭連續翻好的單位數)。回傳 {done, chunks, translated_chunks, kept_units, units,
    fallback_units, number_fallback_units, stopped}；done 沒有的單位由呼叫端保留原文。"""
    if target not in SYSTEM:
        raise ValueError("target 必須是 en 或 zh")
    done: Dict[int, str] = {}
    todo = []
    for i, u in enumerate(flat):
        if in_target_language(u, target):
            done[i] = u
        else:
            todo.append((i, u))
    chunks = [todo] if one_chunk and todo else group_chunks(todo)
    total = len(chunks)
    finished = [False] * total
    stats = {"fallback_units": 0, "number_fallback_units": 0, "stopped": False, "llm_calls": 0}
    queue = list(range(total))
    lock = asyncio.Lock()

    def prefix_upto() -> int:
        """從頭算起連續翻好的單位數 (逐段顯示時不跳著出現)。"""
        k = 0
        for c, ok in enumerate(finished):
            if not ok:
                return chunks[c][0][0] if chunks[c] else k
            k = chunks[c][-1][0] + 1
        return len(flat)

    def report() -> None:
        if on_progress:
            on_progress(sum(finished), total, done, prefix_upto())

    async def translate_chunk(c: int, *, hailo_only: bool, cpu_first: bool) -> bool:
        chunk = chunks[c]
        stats["llm_calls"] += 1
        out = await _complete(build_prompt(chunk, target), target, _num_predict(chunk, target),
                              hailo_only=hailo_only, cpu_first=cpu_first, should_stop=should_stop)
        if out is None:
            return False
        got = parse_output(out, len(chunk))
        for n, (idx, src) in enumerate(chunk, 1):
            if n in got:
                got[n] = postfix(src, got[n], target)
            if unit_ok(src, got.get(n), target):
                done[idx] = got[n]
                continue
            # 對不上的單位、翻英文還夾中文字 (11-19 GS3 30 分 246 行有 2 行留下「组长」)、或數值對不上：單獨重翻一次
            stats["llm_calls"] += 1
            one = await _complete(build_prompt([(idx, src)], target, retry=True), target, _num_predict([(idx, src)], target),
                                  hailo_only=hailo_only, cpu_first=cpu_first, should_stop=should_stop)
            if one is None:
                return False
            single = postfix(src, parse_output(one, 1).get(1), target)
            if unit_ok(src, single, target):
                done[idx] = single
                continue
            other = None
            if (cpu_first or use_cpu) and not should_stop():
                # 同一個模型兩次都沒翻好：換另一個模型再試一次。Hailo 那路 (11-19 v4：「Complete全员 training」兩次都夾中文)
                # 換 CPU qwen2.5:3b，只在可以用 CPU 時 (沒在錄音、高精度逐字稿沒在跑)；CPU 那路換 Hailo qwen3:1.7b
                # (11-19 exp_first：CPU 那路把整段中文改寫成簡體中文、「第三個議題是…」單獨重翻仍回中文，GS3 1200 字 6 句沒翻)
                stats["llm_calls"] += 1
                alt = await _complete(build_prompt([(idx, src)], target), target, _num_predict([(idx, src)], target),
                                      hailo_only=cpu_first, cpu_first=not cpu_first, should_stop=should_stop)
                if alt is None:
                    return False
                other = postfix(src, parse_output(alt, 1).get(1), target)
                if unit_ok(src, other, target):
                    done[idx] = other
                    continue
            usable = [t for t in (got.get(n), single, other) if t and _numbers_ok_for(src, t, target) and mostly_translated(t, target)
                      and not _invented_blocks(src, t, target) and _comma_numbers_present(src, t, target)]
            if usable:                          # 數值對、只是夾少數中文字：用夾最少的那個 (比原文好；11-21 W17「New竹」「报价」)
                done[idx] = min(usable, key=lambda t: len(_CJK_RE.findall(t)))
            elif any(t and not _numbers_ok_for(src, t, target) for t in (got.get(n), single, other)) and not any(
                    t and _numbers_ok_for(src, t, target) for t in (got.get(n), single, other)):
                stats["number_fallback_units"] += 1   # 數值都不對：保留原文，不讓錯的數字出現
                # 12-13：記下被擋的譯文 (只記 journal)。要量「守門擋錯」(例：22人 → Twenty-two people，數字詞不算數值) 得看到原始譯文，
                #   *.live_tr.json 只存保留後的原文。
                logger.info("[Translate] 數值都不對，保留原文：%r → %r", src[:80],
                            [t[:120] for t in (got.get(n), single, other) if t])
            else:
                stats["fallback_units"] += 1
        return True

    async def worker(name: str, *, hailo_only: bool, cpu_first: bool) -> None:
        while True:
            if should_stop():
                stats["stopped"] = True
                return
            async with lock:
                if not queue:
                    return
                c = queue.pop(0)
            try:
                ok = await translate_chunk(c, hailo_only=hailo_only, cpu_first=cpu_first)
            except LLMError as e:
                logger.warning("[Translate] %s 第 %d/%d 段失敗：%s", name, c + 1, total, e)
                async with lock:
                    queue.insert(0, c)          # 交給另一路；兩路都失敗時下面的保底會留原文
                return
            if not ok:                          # 開始錄音：停在段落之間
                stats["stopped"] = True
                async with lock:
                    queue.insert(0, c)
                return
            finished[c] = True
            report()

    report()
    workers = [worker("Hailo", hailo_only=True, cpu_first=False)]
    if use_cpu and total >= 2:
        workers.append(worker("CPU", hailo_only=False, cpu_first=True))
    await asyncio.gather(*workers)
    if queue and not stats["stopped"]:          # 兩路都失敗：最後再用預設順序試一次 (不能用 CPU 時只試 Hailo：錄音中禁止 CPU 推論)
        for c in list(queue):
            if should_stop():                   # 開始錄音：不再送請求 (S13：原本仍逐段送 Hailo 請求，且回報 stopped=False)
                stats["stopped"] = True
                break
            try:
                if await translate_chunk(c, hailo_only=not use_cpu, cpu_first=False):
                    finished[c] = True
                    queue.remove(c)
                else:
                    stats["stopped"] = True
                    break
            except LLMError as e:
                logger.warning("[Translate] 第 %d/%d 段保底也失敗，保留原文：%s", c + 1, total, e)
    invented_units = 0
    if INVENTED_NUMBERS_MODE in ("log", "keep"):
        for idx in sorted(done):
            inv = invented_in_translation(flat[idx], done[idx], target) if done[idx] != flat[idx] else []
            if inv:
                invented_units += 1
                logger.info("[Translate] 譯文多出原文沒有的數字 %s：%r → %r", inv, flat[idx][:80], done[idx][:120])
    return {"done": done, "chunks": total, "translated_chunks": sum(finished), "kept_units": len(flat) - len(todo),
            "invented_units": invented_units,
            "units": len(flat), "fallback_units": stats["fallback_units"],
            "number_fallback_units": stats["number_fallback_units"], "stopped": stats["stopped"],
            "llm_calls": stats["llm_calls"]}   # 呼叫模型次數 (含單句重翻)；即時翻譯用來看 NPU 被翻譯占多少


def _localize(text: str, target: str) -> str:
    if target != "zh":
        return text
    from summary_utils import to_taiwan_traditional
    return to_taiwan_traditional(text)


async def translate_transcript(text: str, target: str,
                               on_progress: Optional[Callable[[int, int, str], None]] = None,
                               should_stop: Callable[[], bool] = lambda: False,
                               use_cpu: bool = True) -> Dict[str, Any]:
    """翻譯完整逐字稿。on_progress(已翻段數, 總段數, 目前連續翻好的部分)；回傳 {text, chunks, kept_units, fallback_units, stopped…}。"""
    rows = parse_lines(text)
    flat = [u for _spk, units in rows for u in units]

    def progress(d: int, t: int, done: Dict[int, str], upto: int) -> None:
        if on_progress:
            on_progress(d, t, _localize(assemble(rows, done, target, upto=upto), target))

    res = await _translate_flat(flat, target, progress, should_stop, use_cpu)
    out = _localize(assemble(rows, res.pop("done"), target), target)
    return {"text": out, **res}


_MIN_HEAD_RE = re.compile(r"^\s*【[^】\n]{1,20}】\s*$")
_MIN_BULLET_RE = re.compile(r"^(\s*[•\-*]\s*)(.*)$")
_EMPTY_ITEM = {"無", "无", "none", "無。", "-", "—", "n/a", "na"}


async def translate_minutes(text: str, target: str, should_stop: Callable[[], bool] = lambda: False,
                            use_cpu: bool = False) -> Dict[str, Any]:
    """網頁紀要翻譯 (「【摘要】\n• …」格式，段落標題網頁已給目標語言)：逐行翻，跟逐字稿同一套
    (已是目標語言的行照抄、對不上／夾中文字／數值不符的行重翻、數值仍不符就保留原文)。
    原本 /api/translate 整段送模型 (11-19 自測 11 份測資)：數字常翻錯、德文那份完全沒翻、英文會議裡夾的德文／西文行被網頁當成英文直接顯示。"""
    lines = (text or "").splitlines()
    units: List[str] = []
    slots: List[Tuple[int, str, int]] = []        # (行號, 項目符號, 單位索引)
    out_lines = list(lines)
    for i, line in enumerate(lines):
        if not line.strip() or _MIN_HEAD_RE.match(line):
            continue
        m = _MIN_BULLET_RE.match(line)
        bullet, body = (m.group(1), m.group(2)) if m else ("", line.strip())
        if body.strip().lower() in _EMPTY_ITEM:
            out_lines[i] = bullet + ("None" if target == "en" else "無")
            continue
        slots.append((i, bullet, len(units)))
        units.append(body.strip())
    res = await _translate_flat(units, target, None, should_stop, use_cpu)
    done = res.pop("done")
    for i, bullet, k in slots:
        out_lines[i] = bullet + done.get(k, units[k])
    return {"text": _localize("\n".join(out_lines), target).strip(), **res}


_MD_BULLET_RE = re.compile(r"^(\s*[-*]\s+)(.+)$")


def foreign_minutes_line(body: str) -> bool:
    """英文紀要的條目明顯是別的拉丁字母語言 (法／西／德／越…)：有英文沒有的帶符號字母，或西／法／德／印尼文功能詞 2 個以上。
    比 in_target_language 嚴：精簡的英文條目 (「7 people」) 不算，紀要後處理不為它多叫模型。"""
    if _CJK_RE.search(body) or in_target_language(body, "en"):
        return False
    words = re.findall(r"[A-Za-z]+", body.lower())
    return bool(_NON_EN_LATIN_RE.search(body)) or sum(w in _FOREIGN_FUNCTION_WORDS for w in words) >= 2


async def english_minutes_lines(md: str, should_stop: Callable[[], bool] = lambda: False,
                                use_cpu: bool = True) -> Tuple[str, int]:
    """英文紀要 (內部 Markdown) 裡夾著的外語條目翻成英文 (11-19 法文 6 分 e2e：英文紀要裡有
    「Pétrole et prix du pétrole : Prix du pétrole à 20…」等法文條目)。回傳 (新紀要, 翻了幾條)；沒有這種條目時不叫模型。"""
    lines = (md or "").splitlines()
    slots = []
    for i, line in enumerate(lines):
        m = _MD_BULLET_RE.match(line)
        if m and foreign_minutes_line(m.group(2)):
            slots.append((i, m.group(1), m.group(2).strip()))
    if not slots:
        return md, 0
    res = await _translate_flat([b for _i, _p, b in slots], "en", None, should_stop, use_cpu)
    done = res["done"]
    n = 0
    for k, (i, prefix, body) in enumerate(slots):
        if k in done and done[k] != body:
            lines[i] = prefix + done[k]
            n += 1
    return "\n".join(lines), n
