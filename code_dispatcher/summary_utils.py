# code_dispatcher/summary_utils.py
"""會議紀要 (LLM 輸出) 後處理，純函式，供 meeting_minutes 使用並可離線單元測試。"""
import difflib
import os
import re
import unicodedata
from typing import Dict, List, Optional, Sequence, Tuple

# 小模型 (qwen3:1.7b) 的紀要偶爾混出簡體字：2026-10-29 檢查 228 的 29 份 e2e／實錄紀要，11 份含簡體 (应、许、条、温…)，
# 例如「应商」讓議題關鍵字比對落空。逐字稿已由 Whisper 引擎轉成台灣繁體 (OpenCC s2twp)，紀要也走同一套轉換；沒有 OpenCC 時原樣輸出。
_CC = None
# OpenCC s2twp 之後的台灣用字修正（2026-11-11 SenseVoice 逐字稿錯誤分析，不是詞表）：
# - 阿拉伯數字後的「周」：s2twp 會把「六周」轉成「六週」，SenseVoice ITN 輸出的「6周」卻不轉 →「6週」。
# - s2twp 把「荧幕」轉成「熒幕」（「屏幕」才轉成「螢幕」），台灣用「螢幕」。
# 不收單一詞句的修正（例如測試語料裡的「十輪迴歸」）：那是測試詞彙，不是通用規則（2026-11-11 審查後移除）。
# 量測（tools/e2e/scoring.py，離線重放 GS3 實錄 5／10／30／60 分的 SenseVoice 逐字稿）：
# 無修正 CER 0.1812／0.1915／0.2061／0.2214 → 只留「週」與「螢幕」0.1802／0.1905／0.2051／0.2199；事實召回兩者相同（0.895／0.879／0.908／0.943）。
_TW_DIGIT_WEEK_RE = re.compile(r"(?<=[0-9])周")
# - s2twp 把「情系」當成「情繫」(繫念)：辨識稿把「差勤系統」聽成「差情系統」時變成「差情繫統」。「繫統」不是詞，一律換回「系統」
#   (12-12：.228 已存的逐字稿「差情繫統」「插情繫統」等出現 450 次以上，都是人資差勤系統)。
_TW_FIXES = (("熒幕", "螢幕"), ("繫統", "系統"), ("臺", "台"))


# s2twp 把「支持」一律換成「支援」，「我支持這個提案」意思就變了 (.228 存的 345 份紀要有 2 份、譯文 8 句)。
# 「支持」保留原詞；「技術支持」照樣換成「技術支援」。
# s2twp 也把「設備／设备」換成「裝置」(12-02 .228 10 分 SenseVoice、Whisper-Medium 各 3 處；會議講的多半是機台器材，參考稿是「設備」)：
# 「設備」保留，簡體「设备」只做字轉換。
# 12-03 FLEURS 中文 200 句 (Whisper 論文同一份測試集)：服務後處理讓 34 句變差、0 句變好，s2twp 把台灣也用的詞換掉：
# 「發表了聲明→宣告」「比賽項目→專案」「通過了法案→透過」「法律程序→程式」(繁體輸入也會換)。台灣人講「通過」「透過」、
# 「程序」「程式」、「項目」「專案」發音不同，辨識出前者就是講前者，一律保留原詞 (簡體只做字轉換)。
_KEEP_WORDS = {"支持": "支持", "設備": "設備", "设备": "設備", "聲明": "聲明", "声明": "聲明", "項目": "項目", "项目": "項目",
               "通過": "通過", "通过": "通過", "程序": "程序"}
_KEEP_ZHICHI_RE = re.compile(r"(?<!技术)(?<!技術)(" + "|".join(_KEEP_WORDS) + ")")


def _convert_keeping_zhichi(text: str, convert) -> str:
    return "".join(_KEEP_WORDS.get(p, p) if p in _KEEP_WORDS or not p else convert(p)
                   for p in _KEEP_ZHICHI_RE.split(text))


# 表示星期的「周」→「週」(Whisper-Medium 寫「周會」「周五」「上周」，台灣用「週」；SenseVoice 經 s2twp 已是「週」)。
# 「四周」可能是四週也可能是周圍，不動；「周邊、周圍、周到」不在這些搭配裡。
_TW_WEEK_RE = re.compile(r"周(?=[會報末休一二三四五六日])|(?<=[上下本每這])周"
                         # 「可以撐四周」「三周後」「兩周內」：國字數字＋周，前面是「撐」或後面接「後／內／左右」才是幾週
                         r"|(?<=撐[一二兩三四五六七八九十])周|(?<=撐[一二兩三四五六七八九十]{2})周"
                         r"|(?<=[一二兩三四五六七八九十])周(?=後|內|左右)")


def _taiwan_usage_fixes(text: str) -> str:
    text = _TW_DIGIT_WEEK_RE.sub("週", text)
    text = _TW_WEEK_RE.sub("週", text)
    for wrong, right in _TW_FIXES:
        text = text.replace(wrong, right)
    return text


# 日文不能做簡轉繁 (2026-11-30)：OpenCC s2twp 把日文新字體改掉 (各国→各國、将来→將來、喫煙→吃煙、台風→臺風，
# 同事 11-27 的日文逐字稿裡就有「吃煙者」)。中文裡不會有平假名；引用一小段日文的中文句子 (假名占比低) 照樣轉換。
_HIRAGANA_RE = re.compile(r"[\u3041-\u3096]")
_KANA_CHAR_RE = re.compile(r"[\u3041-\u30ff]")
_HAN_CHAR_RE = re.compile(r"[\u4e00-\u9fff]")
_CHINESE_ONLY_RE = re.compile("[们們吗嗎这這么麼说让呢啊你她]")   # 日文不用的中文字
_SENTENCE_END_RE = re.compile(r"([。！？!?\n]+)")


def is_japanese_sentence(text: str) -> bool:
    """有平假名、假名占 (假名＋漢字) 一成五以上，而且假名至少 3 個或平假名有兩種以上。
    有中文才用的字 (们、吗、这…) 而且假名沒過半的是引用日文的中文句子。"""
    hira = _HIRAGANA_RE.findall(text or "")
    if not hira:
        return False
    kana = len(_KANA_CHAR_RE.findall(text))
    total = kana + len(_HAN_CHAR_RE.findall(text))
    if _CHINESE_ONLY_RE.search(text) and kana * 2 < total:
        return False
    return kana >= 0.15 * total and (kana >= 3 or len(set(hira)) >= 2)


def japanese_spans(text: str) -> list:
    """日文句子在 text 裡的位置 [(起, 迄)]，修同音字時整句不改 (中文糾錯模型與拼音判斷都不適用日文)。
    整段是日文時，沒有假名、也沒有中文才用的字的短句 (「2024年全国平均」) 一起算。沒有平假名回傳空串列。"""
    if not _HIRAGANA_RE.search(text or ""):
        return []
    whole = is_japanese_sentence(text)
    spans, pos = [], 0
    for p in _SENTENCE_END_RE.split(text):
        if p and (is_japanese_sentence(p) or (whole and not _CHINESE_ONLY_RE.search(p))):
            spans.append((pos, pos + len(p)))
        pos += len(p)
    return spans


def tw_convert(convert):
    """OpenCC s2twp 的 convert 加上台灣用字修正 (保留「支持」「設備」、星期的「周」→「週」、螢幕)。
    to_taiwan_traditional 與 Whisper 引擎 (hailo_whisper.engine.postprocess_transcript) 共用，兩條路結果一致。"""
    return lambda t: _taiwan_usage_fixes(_convert_keeping_zhichi(t, convert))


def convert_keeping_japanese(text: str, convert) -> str:
    """用 convert 做簡轉繁，日文保持原字：整段是日文就整段不動，否則逐句判斷。沒有平假名的文字整段交給 convert (和原本一樣)。"""
    if not _HIRAGANA_RE.search(text or ""):
        return convert(text)
    if is_japanese_sentence(text):
        return text
    return "".join(p if not p or is_japanese_sentence(p) else convert(p) for p in _SENTENCE_END_RE.split(text))


def to_taiwan_traditional(text: str) -> str:
    global _CC
    if not text:
        return text or ""
    if _CC is None:
        try:
            import opencc
            _CC = opencc.OpenCC("s2twp.json")
        except Exception:
            _CC = False
    if not _CC:
        return text
    try:
        return convert_keeping_japanese(text, tw_convert(_CC.convert))
    except Exception:
        return text


# 即時翻譯的中文譯文偶爾整句是簡體 (2026-12-01「测试的结果尚未出来」；網頁批次翻譯有轉、即時翻譯原本沒轉)。
# 不用 s2twp：它連詞一起換，已是繁體的「支持」「行政程序」「法律文件」會變「支援」「程式」「檔案」(.228 存的 847 句譯文實測)。
# s2tw 只轉字，但對繁體句子仍會改「台→臺」「皇后→皇後」「干擾→幹擾」，所以句子裡有確定是簡體的字才轉；
# 下面這些字繁體文章也會用，單靠它們不算簡體。
_ALSO_TRADITIONAL = frozenset("台周了里后干只才托游于系制松谷斗几云面征丑范")
_CC_CHARS = None


def simplified_chars_to_traditional(text: str) -> str:
    """譯文含簡體字時逐字轉成台灣繁體 (不換詞)；沒有簡體字、日文、沒有 OpenCC 時原樣回傳。"""
    global _CC_CHARS
    if not text:
        return text or ""
    if _CC_CHARS is None:
        try:
            import opencc
            _CC_CHARS = opencc.OpenCC("s2tw.json")
        except (ImportError, OSError, ValueError):
            _CC_CHARS = False
    if not _CC_CHARS:
        return text

    def convert(part: str) -> str:
        new = _CC_CHARS.convert(part)
        simplified = len(new) != len(part) or any(a != b and a not in _ALSO_TRADITIONAL for a, b in zip(part, new))
        return _taiwan_usage_fixes(new) if simplified else part

    return convert_keeping_japanese(text, convert)


# 紀要用逐字稿本身的語言 (2026-11-03 使用者指定：英文會議就出英文紀要，不翻譯)。
# 逐字稿裡中文字與英文字母的比例：英文一個字約 4–5 個字母，中文一個詞 1–2 個字；字母數超過中文字數 2 倍才算英文會議。
# 中文會議夾雜的英文術語 (ERP、test、bug) 遠低於這個比例。
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_LATIN_RE = re.compile(r"[A-Za-z]")


# 英文句子裡的功能詞 (the、is、we、to…) 約佔單字的 38–40% (11-03 英文 e2e 逐字稿 0.398／0.384)；
# 夾在中文裡的英文 (「這個 release 的 schedule 要 delay，QA 的 regression test 還沒 pass」) 幾乎都是名詞、動詞。
# 英文字母數只按「看起來是英文句子」的比例計算，台灣工程會議常見的中英夾雜才不會被當成英文會議。
_EN_FUNCTION_WORDS = frozenset("the a an is are was were be been we you they he she it i to of and in on for with that this "
                               "these those will would can could should have has had our your their by at from so but not do "
                               "does did there as or if all its let's lets what which who".split())


def english_share(text: str) -> float:
    """英文字母裡屬於英文句子的比例 (0–1)：功能詞比例 ÷ 0.35，上限 1。"""
    words = re.findall(r"[A-Za-z]+(?:'[a-z]+)?", text or "")
    if not words:
        return 0.0
    return min(1.0, sum(1 for w in words if w.lower() in _EN_FUNCTION_WORDS) / (0.35 * len(words)))


def detect_language(text: str) -> str:
    """回傳 "en" 或 "zh"。英文字母 (按英文句子比例折算) 超過中文字 2 倍才算英文 (約等於英文講話時間超過四成五)。"""
    cjk = len(_CJK_RE.findall(text or ""))
    latin = len(_LATIN_RE.findall(text or ""))
    if latin < 20:
        return "zh"
    if cjk == 0:
        return "en"
    return "en" if latin * english_share(text) > 2 * cjk else "zh"


_TRANSLATE_HEAD_RE = re.compile(r"^\s*【[^】\n]{1,20}】\s*$")


def split_translation_sections(text: str) -> List[tuple]:
    """網頁送來翻譯的紀要「【摘要】\n• …\n\n【待辦】\n• …」→ [(標題或 None, 內容), …]。
    小模型一次翻整份時常把段落標題漏掉或不翻 (11-03 測試)，所以分段翻、標題由網頁直接給目標語言。"""
    blocks: List[list] = []
    for line in (text or "").splitlines():
        if _TRANSLATE_HEAD_RE.match(line):
            blocks.append([line.strip(), []])
        else:
            if not blocks:
                blocks.append([None, []])
            blocks[-1][1].append(line)
    return [(h, "\n".join(b).strip()) for h, b in blocks if h or "\n".join(b).strip()]


# 程式內部一律用中文段落標題處理 (ensure_sections、待辦表對照逐字稿…都以「## 摘要／待辦／決議」為鍵)，
# 英文紀要在模型輸出後先換成內部標題，處理完再換回英文。
SECTION_MISSING_NOTE_EN = "(Not generated: the model ran out of output length. Please refer to the transcript.)"
_EN_HEADINGS = {"摘要": "Summary", "待辦": "Action Items", "決議": "Decisions"}
# 日文紀要 (meeting_minutes.SUMMARY_JA_MINUTES＝ja，12-07)：模型寫日文標題，to_internal_sections 換回內部中文標題、後處理完 localize_minutes 換回日文
_JA_HEADINGS = {"摘要": "要約", "待辦": "ToDo", "決議": "決定事項"}
_JA_HEADING_RE = re.compile(r"^[ \t]*#{1,4}[ \t]*\**[ \t]*(要約|概要|ToDo|TODO|To-?do|宿題|やること|アクションアイテム|決定事項|決定)[ \t]*\**[ \t]*[:：]?[ \t]*(?=\r?$)",
                            re.M)
_JA_TODO_HEADER_RE = re.compile(r"^\|\s*(?:項目|事項|タスク)\s*\|\s*(?:担当者?|責任者)\s*\|\s*(?:期限|期日|日時|時間)\s*\|[ \t]*(?=\r?$)", re.M)
SECTION_MISSING_NOTE_JA = "（モデルの出力長が足りず、この項目は生成されませんでした。文字起こしを参照してください）"
_KANA_ANY_RE = re.compile(r"[\u3041-\u3096\u30a1-\u30fa]")


def is_japanese_text(text: str) -> bool:
    """整份逐字稿是日文：假名至少 20 個、而且佔假名＋漢字一成五以上 (中文會議裡偶爾一個「キ」、一句日文不算)。"""
    t = text or ""
    kana = len(_KANA_ANY_RE.findall(t))
    return kana >= 20 and kana >= 0.15 * (kana + len(_CJK_RE.findall(t)))
_EN_HEADING_RE = re.compile(r"^[ \t]*#{1,4}[ \t]*\**[ \t]*(summary|key points|recap|overview|highlights|key takeaways|action items?|to-?dos?|tasks"
                            r"|decisions?)[ \t]*\**[ \t]*:?[ \t]*(?=\r?$)", re.I | re.M)   # 只吃行內空白：「^\s*」「\s*$」會吃掉前後的空行 (P100)      # 「## Recap」(11-05 a6da144 en_long 多寫一段) 併進摘要
_EN_TODO_HEADER_RE = re.compile(r"^\|\s*(?:item|task|action(?: item)?)\s*\|\s*(?:owner|assignee|responsible)\s*\|\s*(?:due|deadline|time|date|when)\s*\|[ \t]*(?=\r?$)", re.I | re.M)


# 摘要標題的同義寫法：模型偶爾寫「## 要」「## 重點」等 (11-06 3 分鐘 e2e)
_SUMMARY_ALIAS_HEAD_RE = re.compile(r"^[ \t]*#{1,4}[ \t]*\**[ \t]*(?:要|摘|重點|要點|會議摘要|會議重點|摘要重點)[ \t]*\**[ \t]*[:：]?[ \t]*$", re.M)
# 只有標題、沒有內容 (或只寫「- 無」、單獨一個「-」) 的「## 摘要」，後面緊接另一個標題或文末
_EMPTY_SUMMARY_RE = re.compile(r"^## 摘要[ \t]*\n+(?:-[ \t]*(?:無[ \t]*)?\n+)?(?=## |\Z)", re.M)


def to_internal_sections(md: str) -> str:
    """英文紀要 → 內部格式：段落標題、待辦表頭、「None」佔位換成中文。內容文字不動。"""
    if not md:
        return md or ""
    # 串流解碼時，多位元組字若被 token 邊界切斷，會留下 U+FFFD (11-10 08:25 3 分鐘 E2E：標題「## 摘要」變成「## U+FFFD要」，
    # 摘要段認不出、補上「模型輸出長度不足」佔位)。U+FFFD 不是紀要內容，判斷標題前先去掉。
    md = md.replace("\ufffd", "")
    # 「## ## Summary」(11-05：最近 40 份 en_long 有 4 份)：標題認不出來，ensure_sections 又補一段「Summary：未產生」，畫面上兩個 Summary
    md = re.sub(r"^[ \t]*#{1,4}(?:[ \t]*#{1,4})+[ \t]*", "## ", md, flags=re.M)
    md = re.sub(r"^[ \t]*#{1,4}[ \t]*\**[ \t]*(摘要|待辦|決議)(?:事項)?[ \t]*\**[ \t]*[:：]?[ \t]*$", r"## \1", md, flags=re.M)
    # 11-06 3 分鐘 e2e：模型把標題寫成「## 要」，摘要段被當成沒寫、補上「未產生」佔位，真正的條目留在認不得的段落裡。
    # 沒有「## 摘要」時，把只剩一個字或常見同義的標題 (要、摘、重點、要點、會議摘要、會議重點) 當成摘要。
    # 空的「## 摘要」(只有標題，或只寫「- 無」「-」) 而條目留在「## 要」底下 (11-09 3 分鐘數位 E2E 的 summary_no_placeholder 失敗)：
    # 空段拿掉，「## 要」才會被當成摘要；「## 摘要」已有內容時兩者都不動。
    if _SUMMARY_ALIAS_HEAD_RE.search(md):
        md = _EMPTY_SUMMARY_RE.sub("", md, count=1)
    if not re.search(r"^## 摘要[ \t]*$", md, flags=re.M):
        md = _SUMMARY_ALIAS_HEAD_RE.sub("## 摘要", md, count=1)

    def head(m):
        k = m.group(1).lower()
        name = "摘要" if k in ("summary", "key points", "recap", "overview", "highlights", "key takeaways") \
            else ("決議" if k.startswith("decision") else "待辦")
        return f"## {name}"
    md = _EN_HEADING_RE.sub(head, md)
    md = _JA_HEADING_RE.sub(lambda m: "## " + ("摘要" if m.group(1) in ("要約", "概要") else ("決議" if m.group(1).startswith("決定") else "待辦")), md)
    md = _EN_TODO_HEADER_RE.sub("| 事項 | 負責人 | 時間 |", md)
    md = _JA_TODO_HEADER_RE.sub("| 事項 | 負責人 | 時間 |", md)
    md = md.replace(SECTION_MISSING_NOTE_JA, SECTION_MISSING_NOTE)
    md = re.sub(r"^\|\s*なし\s*\|", "| 無 |", md, flags=re.M)
    md = re.sub(r"^([ \t]*[-*•][ \t]*)なし。?(?=[ \t]*\r?$)", r"\1無", md, flags=re.M)
    md = md.replace(SECTION_MISSING_NOTE_EN, SECTION_MISSING_NOTE)     # localize_minutes 換出去的整句換回來 (P100：換回內部格式要回到原樣)
    md = re.sub(r"^\|\s*(?:none|n/a)\s*\|", "| 無 |", md, flags=re.I | re.M)
    # 「- - None」「- - 某事」：雙重項目符號收成一個 (12-01 Qwen3-4B 紀要 12 份有 3 份，1.7B 0 份)；
    # 不收的話「None」佔位認不得，畫面上留一行「- - None」。「- - -」(分隔線) 不動。
    md = re.sub(r"^([ \t]*)[-*•][ \t]+(?:[-*•][ \t]+)+(?=[^-*•\s])", r"\1- ", md, flags=re.M)
    return re.sub(r"^([ \t]*[-*•][ \t]*)(?:none|n/a)\.?(?=[ \t]*\r?$)", r"\1無", md, flags=re.I | re.M)   # 只吃行內空白 (P100：「\s*$」吃掉後面的空行)


def localize_minutes(md: str, lang: str) -> str:
    """內部格式 → 顯示用：英文紀要把段落標題、待辦表頭、「無」與「未產生」說明換回英文；日文紀要換日文；中文紀要原樣。"""
    if lang == "ja" and md:
        for zh, ja in _JA_HEADINGS.items():
            md = re.sub(rf"^## {zh}[ \t]*(?=\r?$)", f"## {ja}", md, flags=re.M)
        md = md.replace("| 事項 | 負責人 | 時間 |", "| 項目 | 担当者 | 期限 |").replace(SECTION_MISSING_NOTE, SECTION_MISSING_NOTE_JA)
        md = re.sub(r"^\|\s*無\s*\|", "| なし |", md, flags=re.M)
        return re.sub(r"^([ \t]*-[ \t]*)無(?=[ \t]*\r?$)", r"\1なし", md, flags=re.M)
    if lang != "en" or not md:
        return md or ""
    for zh, en in _EN_HEADINGS.items():
        md = re.sub(rf"^## {zh}[ \t]*(?=\r?$)", f"## {en}", md, flags=re.M)   # 「\s*$」會連後面的空行一起吃掉 (P100)
    md = md.replace("| 事項 | 負責人 | 時間 |", "| Item | Owner | Due |").replace(SECTION_MISSING_NOTE, SECTION_MISSING_NOTE_EN)
    md = re.sub(r"^\|\s*無\s*\|", "| None |", md, flags=re.M)
    return re.sub(r"^([ \t]*-[ \t]*)無(?=[ \t]*\r?$)", r"\1None", md, flags=re.M)


# 紀要裡的日期也去掉空白：小模型常把逐字稿的「6月14日」寫成「6月14 日」或「6 月 14 日」(10-31 10 分鐘 e2e)
_SPACED_DATE_RE = re.compile(r"(?<!\d)(1[0-2]|[1-9])\s*月\s*(3[01]|[12]\d|[1-9])\s*日")


def tidy_dates(text: str) -> str:
    return _SPACED_DATE_RE.sub(r"\1月\2日", text or "")


_EMPTY_CELL = {"", "-", "—", "無", "N/A", "n/a"}


def _summary_table_to_bullets(lines: List[str]) -> List[str]:
    """「待辦」以外的段落寫成表格時改回條列。
    - 10-31 228 307 份紀要中 12 份把「## 摘要」畫成表：小模型把系統提示的「議題、關鍵數字、日期、金額、人名」當成欄位，
      常有整欄「-」和重複的日期。
    - 10 份「## 決議」有表格列或單獨一條分隔線 (待辦表寫到一半延伸過來)。
    表頭與分隔線丟掉，每列寫成「- 議題：值，值」，空白與重複的格子略過；段落裡已有其他條目時，模型自己寫的「- 無」也拿掉。"""
    out: List[str] = []
    section, converted = None, False
    seen = set()          # 已有的條目：表格轉出來的條目若重複就略過 (11-02 229 1 分鐘 e2e：兩列都只剩「產線加開檢查」)
    for i, line in enumerate(lines):
        s = line.strip()
        if s.startswith("## "):
            section, converted = s[3:].strip(), False
        if s.startswith("- "):
            seen.add(s)
        if section and section != "待辦" and s.startswith("|"):
            nxt = lines[i + 1].strip() if i + 1 < len(lines) else ""
            if _is_sep(s) or _is_sep(nxt):          # 分隔線、表頭
                continue
            vals: List[str] = []
            for c in s.strip("|").split("|"):
                c = re.sub(r"^\d+[\.、)](?!\d)\s*", "", c.strip())     # 「1. 供應商」去編號，「3.28L」不動
                if c not in _EMPTY_CELL and c not in vals:
                    vals.append(c)
            if vals:
                bullet = f"- {vals[0]}：{'，'.join(vals[1:])}" if len(vals) > 1 else f"- {vals[0]}"
                if bullet not in seen:
                    seen.add(bullet)
                    out.append(bullet)
                converted = True
            continue
        if converted and s in ("- 無", "-無"):
            continue
        out.append(line)
    return out


# 系統提示要求「寫出該議題的關鍵數字、日期、金額與人名」，小模型偶爾把這幾個字當欄位名附在條目後面：
# 「…交期延至10月10日，關鍵數字：10月10日，金額：無，人名：曦代料」(11-04 3 分鐘 e2e；最近 26 份紀要 1 份、舊的 104 份 3 份)。
# 值是「無」、前面已經寫過、或「人名」後面不是「姓＋職稱」時整段拿掉；「負責人：X」是正常寫法，不動。
_LABEL_ECHO_RE = re.compile(r"\s*[，,；;]\s*(關鍵數字|數字|金額|人名|日期|預計時間|時間|公司名?|預算)\s*[：:]\s*([^，,；;。]*)")
_TODO_HEADER_ECHO = {"事項", "待辦", "待辦事項", "Item", "item"}
_DECISION_LABEL_RE = re.compile(r"^[-*•]\s*(?:決議|決定|結論)\s*[：:]\s*(?=\S)")
_EMPTY_VALUES = {"", "-", "無", "不明", "未提及", "未知", "無提及", "待定", "未定", "n/a", "N/A"}


def _drop_label_echo(item: str) -> str:
    """摘要條目照抄提示詞欄位 (「…，關鍵數字：10月10日，金額：無，人名：李協理」)：空值或前面已說過的整段拿掉，
    其餘只留值 (「，李協理」)。「預算」只在空值時拿掉 (「預算：200萬元」本身就是內容)。"""
    def rep(m):
        val = m.group(2).strip()
        said = re.sub(r"\s", "", item[:m.start()])
        if val in _EMPTY_VALUES or re.sub(r"\s", "", val) in said or (m.group(1) == "人名" and not _OWNER_RE.fullmatch(val)):
            return ""
        if m.group(1) == "預算":
            return m.group(0)
        return "，" + val
    return _LABEL_ECHO_RE.sub(rep, item)


# P65 (Mac 審查)：拿掉 on／in／that／is／are／will／be——完整句子也會停在這些字 (「David is responsible for that」
# en_short 結尾總結、「must be turned on」「will log in」)，4B 的英文條目又常沒有句點，原本整條決議被刪掉
_EN_DANGLING_END_RE = re.compile(r"[A-Za-z]\s+(?:to|the|a|an|and|or|of|for|with|by|at|from)$", re.I)
_EN_SENT_END_RE = re.compile(r"[.;!?](?=\s)")


def _trim_dangling_en_bullet(line: str) -> Optional[str]:
    """英文條目寫到一半 (尾端是虛詞、沒有句末標點)：回傳拿掉最後半句的條目；整條只有半句回傳 None。不是這種情形回傳原行。"""
    s = line.rstrip()
    if _CJK_RE.search(s) or not _EN_DANGLING_END_RE.search(s):
        return line
    cut = max((m.end() for m in _EN_SENT_END_RE.finditer(s)), default=-1)
    head = s[:cut] if cut > 0 else ""
    return head if len(_BULLET_RE.sub("", head).strip()) >= 3 else None


def _drop_cut_off_final_bullet(text: str) -> str:
    """小模型重複迴圈撞上 num_predict 時，最後一行常被截成前面某條的前綴（「- 產線加一」←「- 產線加一傭一站查」）：不是完整條目，拿掉。只看最後一行。
    英文最後一條寫到一半撞上 num_predict (12-04 西文 30 分 4B 紀要「…30-unit trial order agreed. John responds to」)：拿掉最後半句。"""
    lines = text.rstrip().splitlines()
    if not lines or not lines[-1].lstrip().startswith(("-", "*", "•")):
        return text
    trimmed = _trim_dangling_en_bullet(lines[-1])
    if trimmed != lines[-1]:
        return "\n".join(lines[:-1] + ([trimmed] if trimmed else []))
    tail = _BULLET_RE.sub("", lines[-1]).strip()
    if len(tail) < 3:
        return text
    # 只跟同一段的條目比 (N10 fuzz：決議最後一條「工安：許經理1」剛好是摘要「工安：許經理1完成」的前綴，被當成截斷拿掉；
    # 重複迴圈截斷的是同一段裡前面那條)
    start = max((i for i, l in enumerate(lines[:-1]) if l.strip().startswith("## ")), default=-1) + 1
    earlier = [_BULLET_RE.sub("", l).strip() for l in lines[start:-1] if l.lstrip().startswith(("-", "*", "•"))]
    return "\n".join(lines[:-1]) if any(len(b) > len(tail) and b.startswith(tail) for b in earlier) else text


# 條列裡的短迴圈：同一段 2–40 字 (須含文字) 連續 4 次以上只留一次。generation_loop_start 要 10 次才停止生成，
# 11-26 馬來文 6 分紀要「Decision made: 2024-2025, 30-35 years, 27th, 30 years, 30 years, …」重複 7 次沒擋到
_ITEM_LOOP_RE = re.compile(r"(.{2,40}?)\1{3,}")


# 逗號分隔的片段交替重複 (11-27 法文 6 分紀要「22% norm, 22% gain, 25% tax, 22% norm, 22% gain, 22% norm, …」)：
# 不是連續同一段，_ITEM_LOOP_RE 抓不到。千分位的「,」後面沒有空白，不會被當分隔
_ITEM_SEG_RE = re.compile(r"(, |，|、)")


_FIRST_SEG_PREFIX_RE = re.compile(r"^\s*(?:(?:[-*•]|\d{1,3}[.)])\s+)?(?:[^，,、：:]{0,24}(?:：|:\s)\s*)?")


def _dedupe_segments(s: str) -> str:
    """同一行裡某個片段 (含文字、4 字以上) 出現 3 次以上：那些片段只留第一次，其他片段照舊。"""
    parts = _ITEM_SEG_RE.split(s)
    # 開頭的條列符號／編號 (「- 」「1. 」「2) 」) 與標籤 (「決議：」「Owner: 」) 不算進 key：整行傳進來時第一段帶著它，
    # 原本比不到後面同樣的片段 (P5、P7)。半形冒號後面要有空白才算標籤 (「22:30」不算)
    keys = [re.sub(r"[\s.。|]+$", "", _FIRST_SEG_PREFIX_RE.sub("", p) if i == 0 else p).strip().lower()
            for i, p in enumerate(parts[0::2])]
    looped = {k for k in keys if len(k) >= 4 and any(ch.isalpha() for ch in k) and keys.count(k) >= 3}
    if not looped:
        return s
    out, seen = [parts[0]], {keys[0]}
    for i, k in enumerate(keys[1:], 1):
        if k in looped and k in seen:
            continue
        seen.add(k)
        out += [parts[2 * i - 1], parts[2 * i]]
    res = "".join(out)
    end = re.search(r"[。.]\s*$", s)
    if end and not re.search(r"[。.]\s*$", res):     # 被收掉的最後一段帶著整行的句號：留給整行 (P7)
        res = res.rstrip() + end.group(0).strip()
    return res


# 生成迴圈寫滿同一個數字 (11-19 qwen3:1.7b 法文紀要「- : 1. 1000…0」，0 連 114 個)：同一數字連 20 個以上不是真的數字
# (20 位數＝10^19；千分位寫法有逗號不會連起來)，整條拿掉。.228 已存全部紀要只有這 1 處 (12-20)。
_DIGIT_LOOP_RE = re.compile(r"(\d)\1{19,}")


def collapse_item_loops(s: str) -> str:
    s = _ITEM_LOOP_RE.sub(lambda m: m.group(1) if any(ch.isalpha() for ch in m.group(1)) else m.group(0), s)
    return _dedupe_segments(s)


def clean_summary_markdown(md: str, max_items: Optional[Dict[str, int]] = None) -> str:
    """LLM 紀要後處理：轉台灣繁體、移除重複行 (小模型偶發重複迴圈直到 num_predict 用盡)，並限制摘要/決議點數。"""
    limits = max_items or {"摘要": 5, "決議": 3}
    out, seen, section, count = [], set(), None, 0
    limited: set = set()
    seen_header: Dict[str, bool] = {}
    for line in _drop_cut_off_final_bullet(tidy_dates(to_taiwan_traditional(md or "")).replace("\ufffd", "")).splitlines():   # 模型偶爾吐出半個字元 (「�品保部」)
        s = line.strip()
        if s.startswith("|") and set(s) <= set("| "):   # 整列空白的表格列 (小模型偶爾連印 20 多列「| | | |」)
            continue
        if s.startswith("## "):
            section, count = s[3:].strip(), 0
            out.append(s)
            continue
        if not s:
            out.append("")
            continue
        is_item = s.startswith(("-", "*", "•")) or re.match(r"^\d+[\.、)]", s) is not None
        is_row = s.startswith("|") and not set(s) <= set("|-: ")
        if is_item or is_row:
            # 表格列一格一格收 (P1：整列收時「| 待確認 | 待確認 | 待確認 | 待確認 |」變成「| 待確認 |」，欄位消失)
            collapsed = "|".join(collapse_item_loops(c) for c in s.split("|")) if is_row else collapse_item_loops(s)
            if collapsed != s:
                s = line = collapsed
        if is_item and re.match(r"^[-*•]\s*no (?:additional|other|further|specific|more)\b", s, re.I):
            continue            # 「- No additional decisions made」：英文紀要的填充句
        if (is_item or is_row) and _DIGIT_LOOP_RE.search(s):
            continue            # 生成迴圈寫滿同一個數字的條目／表格列 (_DIGIT_LOOP_RE)
        if is_item and _CLOSING_FILLER_RE.search(s):     # 「…主持面試，今天就到這裡」：結尾客套話不是內容
            s = _CLOSING_FILLER_RE.sub("", s).rstrip("，,、 ")
            line = s
            if len(re.sub(r"[\W_]", "", _BULLET_RE.sub("", s))) < 2:     # 只剩標點 (「-，謝謝」拿掉後的「-，」)
                continue
        if is_row and section == "待辦" and not s.strip("|").split("|")[0].strip():
            continue        # 事項欄空白的列 (「|  | 許經理 | 11月28日 |」)：先拿掉，結尾總結／正文交辦會補上完整的列
        if is_row and section == "待辦" and s.strip("|").split("|")[0].strip() in _TODO_HEADER_ECHO and seen_header.get("待辦"):
            # 模型把表頭「事項」當內容 (11-04 夜間 3 分鐘實錄：「| 事項 | 李協理 | 週五回報 |」)：時間欄裡的動作拿來當事項
            cells = [c.strip() for c in s.strip("|").split("|")]
            mt = _TIME_RE.search(cells[2]) if len(cells) >= 3 else None
            rest = (cells[2][:mt.start()] + cells[2][mt.end():]).strip(" 前") if mt else ""
            if not mt or len(rest) < 2:
                continue
            when = mt.group(1) + ("前" if cells[2][mt.end():].startswith("前") else "")
            s = line = f"| {rest.lstrip('前')} | {cells[1]} | {when} |"
        if is_row and section == "待辦":
            seen_header["待辦"] = True
        if is_row and _CLOSING_FILLER_RE.search(s):      # 「| 王經理主持面試，今天就到這裡 | 王經理 | - |」(541cd0c 3 分鐘 e2e)
            cells = s.strip().strip("|").split("|")
            cells[0] = " " + (_CLOSING_FILLER_RE.sub("", cells[0]).strip(" ，,、") or cells[0].strip()) + " "
            s = line = "|" + "|".join(cells) + "|"
        if is_item and section == "決議" and _DECISION_LABEL_RE.match(s):
            s = line = _DECISION_LABEL_RE.sub("- ", s)       # 「- 決議：8月26日前完成報到」：段名已是決議 (138 份紀要 11 份)
        if is_item and section in ("摘要", "決議") and _LABEL_ECHO_RE.search(s):
            s = line = _drop_label_echo(s)
        # 跨段去重 (重複迴圈)；但「無」「此段未產生」是每段自己的佔位，不是重複 (N10 fuzz：三段都沒產生時只留第一段的說明)
        if (is_item or is_row) and s not in _SECTION_PLACEHOLDERS:
            if s in seen:
                continue
            seen.add(s)
        if is_item:
            count += 1
            lim = limits.get(section or "")
            if lim and count > lim:
                limited.add(section)
                continue
        out.append(line.rstrip())
    # 摘要表格在點數限制之後才改成條列：表格常有 6–13 列，先轉再限 5 點會丟掉後面議題的日期與負責人
    lines = _drop_placeholder_bullets(_strip_table_cells_from_bullets(
        _fix_table_separators(_join_split_tables(_summary_table_to_bullets(out)))))
    text = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
    # 點數上限截掉了最後那段後面的條目時，露出來的新最後一條也要做同一個截斷檢查，否則第二次整理才拿掉 (P89 fuzz：
    # 決議「22% norm，22% norm」排第 3、後面的第 4 條被截，第二次被當成「22% norm，22% norm。」的截斷前綴拿掉)
    last_sec = next((l.strip()[3:].strip() for l in reversed(text.splitlines()) if l.strip().startswith("## ")), None)
    if last_sec in limited:
        text = _drop_cut_off_final_bullet(text)
    return text


def _strip_table_cells_from_bullets(lines: List[str]) -> List[str]:
    """待辦表的列被寫進摘要／決議的條目 (11-03 使用者測試：決議「- 確認是否需要重新整理紀錄 | - | - |」)：
    條目只留第一格，其餘有內容的格子放進括號 (「加開一站檢查（黃專員，2月15日）」)；和待辦表事項完全相同的決議拿掉
    (待辦表已有)。段落因此變空時補「- 無」。"""
    todo_items = {c.strip() for l in lines if l.strip().startswith("|") and not _is_sep(l)
                  for c in [l.strip().strip("|").split("|")[0]]}
    out: List[str] = []
    section, kept = None, None
    for line in lines:
        s = line.strip()
        if s.startswith("## "):
            if kept == 0:
                out.append("- 無")
            section, kept = s[3:].strip(), None
        if section in ("摘要", "決議") and s.startswith("- ") and "|" in s:
            cells = [c.strip() for c in s[2:].split("|")]
            first, extra = cells[0], [c for c in cells[1:] if c and c not in _TODO_SKIP]
            kept = kept or 0
            if len(first) < 2 or (section == "決議" and first in todo_items):
                continue
            line = f"- {first}（{'，'.join(extra)}）" if extra else f"- {first}"
        if section in ("摘要", "決議") and s.startswith("- "):
            kept = (kept or 0) + 1
        out.append(line)
    if kept == 0:
        out.append("- 無")
    return out


def _drop_placeholder_bullets(lines: List[str]) -> List[str]:
    """段落已有內容時，模型多寫的「- 無」(英文紀要是「- None」，已換成內部的「- 無」) 拿掉 (11-03 英文 60 秒以上 e2e 的決議段)。"""
    blocks: List[List[str]] = [[]]
    for line in lines:
        if line.strip().startswith("## "):
            blocks.append([])
        blocks[-1].append(line)
    out: List[str] = []
    for b in blocks:
        bullets = [l for l in b if l.strip().startswith("- ")]
        if any(l.strip() not in ("- 無", "-無") for l in bullets):
            b = [l for l in b if l.strip() not in ("- 無", "-無")]
        out.extend(b)
    return out


# 11-04 ad981d9 5 分鐘 e2e 的決議出現「- 今日就到這裡」：模型把「今天」寫成「今日」；也有「- 今日會議結束，謝謝」
_CLOSING_FILLER_RE = re.compile(r"[，,。\s]*(?:好\s*[，,]?\s*)?(?:今[天日](?:就|先|做)?(?:到|開到)(?:這裡|這邊)|今[天日](?:的)?會議(?:到此)?結束"
                                r"|謝謝(?:大家|各位)|謝謝(?=[\s!！。.]*$))[^，。\n]*")


def _join_split_tables(lines: List[str]) -> List[str]:
    """表格中間夾了空行或多一條分隔線 (11-02 3 分鐘 e2e：「| 劉客送預算表 |…」、空行、「|---|---|---|」、再接兩列)，
    後半段會變成沒有表頭的另一張表。把表格列之間的空行去掉，只保留表頭下面那一條分隔線。"""
    joined: List[str] = []
    for i, line in enumerate(lines):
        if not line.strip():
            prev = next((l.strip() for l in reversed(joined) if l.strip()), "")
            nxt = next((l.strip() for l in lines[i + 1:] if l.strip()), "")
            if prev.startswith("|") and nxt.startswith("|"):
                continue
        joined.append(line)
    out: List[str] = []
    run = 0                      # 目前這張表已有幾列 (不含被丟掉的分隔線)
    for line in joined:
        s = line.strip()
        if s.startswith("|"):
            if _is_sep(s) and run != 1:
                continue
            run += 1
        else:
            run = 0
        out.append(line)
    return out



# 待辦表的負責人／時間必須出自逐字稿 (2026-10-29 228／229 提示詞 A/B：9 份逐字稿 × 2 次，現行提示詞的 94 個待辦欄位中
# 18 個是逐字稿與講稿都沒有的，例如「工程師A」「記錄員」「陳經理」「今日」)；改提示詞會連帶少寫 70% 的正確欄位，所以改在後處理擋。
_TODO_SKIP = {"", "-", "無", "待定", "未定", "未指定", "全體", "n/a", "N/A"}


def _ground_norm(text: str) -> str:
    return to_taiwan_traditional(text or "").replace(" ", "").replace("　", "").replace("臺", "台").lower()


# 模型常自己替日期補上年份 (11-03 英文 e2e：「September 2, 2023」「Feb 28, 2024」，逐字稿只說 September 2)。
# 日期後面的四位數年份若逐字稿裡沒有出現，就拿掉；中文「2023年9月2日」同理。
_EN_DATE_YEAR_RE = re.compile(r"\b((?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+\d{1,2}(?:st|nd|rd|th)?),?\s+((?:19|20)\d{2})\b", re.I)
_ZH_DATE_YEAR_RE = re.compile(r"((?:19|20)\d{2})\s*年\s*(?=\d{1,2}\s*月)")


def drop_unspoken_years(md: str, transcript: str) -> str:
    if not md:
        return md or ""
    tr = transcript or ""
    md = _EN_DATE_YEAR_RE.sub(lambda m: m.group(0) if m.group(2) in tr else m.group(1), md)
    return _ZH_DATE_YEAR_RE.sub(lambda m: m.group(0) if m.group(1) in tr else "", md)


def strip_unspoken_example_labels(md: str, transcript: str, labels: Sequence[str]) -> str:
    """條目開頭的「- 教育訓練：」若是逐段整理提示詞裡的範例標籤、逐字稿又沒講過，就是模型照抄範例：拿掉標籤、留內容。
    2026-11-16 podcast（談 AI 與工作，沒有教育訓練、預算、客戶訂單）：現行提示詞 3 次紀要都有 2 個這種標籤
    (「教育訓練：AI可取代SOP流程」)。提示詞拿掉範例 (.cc_scratch/pe/exp_map_prompt.py) 雖然不會抄，但 60 分測資 3 次
    topic 都掉到 0.8、recap 2 次 0.833 (現行 3 次都 1.0)，所以留著範例、改在這裡把沒講過的拿掉。
    離線套用到現行提示詞的 12 份紀要：podcast 3 份的 6 個抄來的標籤都拿掉；GS3 30／藍牙 30／GS3 60 分 9 份一字不變。"""
    if not md or not labels:
        return md or ""
    tr = (transcript or "").lower()
    unspoken = [x for x in labels if x and x.lower() not in tr]
    if not unspoken:
        return md
    pat = re.compile(r"^(\s*[-*]\s*)(?:" + "|".join(re.escape(x) for x in unspoken) + r")\s*[：:]\s*", re.IGNORECASE | re.MULTILINE)
    md = pat.sub(r"\1", md)
    # 拿掉標籤後內容還提到沒講過的範例詞 → 整條是照範例編出來的（11-17 podcast 第八次 CPU 那段：
    # 「- 教育訓練：教育訓練的重要性」「- 客戶訂單：客戶訂單的價值」「- 預算：預算分配的必要性」，第一條被挑進摘要）：整條拿掉。
    # 今天 6 份 podcast＋4 份測資的逐段重點只有這 3 條被拿掉；測資紀要一字不變。
    echo = re.compile("|".join(re.escape(x) for x in unspoken), re.IGNORECASE)
    # 拿掉標籤後只剩提示詞裡的關鍵字「decided／agreed」（英文提示詞要模型保留 "decided"／"agreed"；
    # 11-18 外語 e2e「- Topic name: Decided」→「- Decided」，被放進決議段）：沒有內容，整條拿掉。
    return "\n".join(l for l in md.split("\n")
                     if not (re.match(r"\s*[-*]\s", l) and (echo.search(l) or _BARE_KEYWORD_RE.match(l))))


_BARE_KEYWORD_RE = re.compile(r"^\s*[-*]\s*(?:decided|agreed)\s*[.:：]?\s*$", re.IGNORECASE)


_EN_BY_NAME_RE = re.compile(r"\bby\s+([A-Z][a-z]+(?:\s[A-Z][a-z]+)?)\b")
_EN_NOT_NAMES = {"monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday", "january", "february",
                 "march", "april", "may", "june", "july", "august", "september", "october", "november", "december",
                 "next", "the", "end", "tomorrow", "today"}


# 星期／月份名稱的截斷或縮寫 (3 字母以上的前綴：Thursd、Thurs、Wedn、Sept) 也不是人名 (P71 fuzz：「…to Mary by Thursd」
# 的 Thursd 被搬進負責人欄，ground 用字串包含對照逐字稿的 Thursday 又留住)。Sun／Jan／Jun／May 也是人名，照舊算人名；
# Marc (法文人名，同事測法文會議) 也是 march 的前綴，照舊算人名 (PC 12-04)
_EN_DATE_PREFIX_NAMES = {"sun", "jan", "jun", "may", "marc"}


def _en_date_fragment(word: str) -> bool:
    w = word.lower().rstrip(".")
    if w in _EN_NOT_NAMES:
        return True
    return len(w) >= 3 and w not in _EN_DATE_PREFIX_NAMES and any(
        full.startswith(w) for full in _EN_NOT_NAMES if full not in ("next", "the", "end", "tomorrow", "today"))


def _fill_todo_cells(md: str) -> str:
    """模型常把負責人、期限寫在「事項」欄，另外兩欄留「-」(11-03 英文 e2e：「| Reply to Lotus Tech by Wednesday | John | - |」、
    「| Confirm firmware testing by Kevin | - | - |」)。空欄時從事項欄取出來，事項只留動作；之後仍經 ground_todo_table 對照逐字稿。"""
    out, section = [], None
    for line in md.splitlines():
        s = line.strip()
        if s.startswith("## "):
            section = s[3:].strip()
        if section == "待辦" and s.startswith("|") and not _is_sep(s):
            cols = [c.strip() for c in s.strip("|").split("|")]
            if len(cols) >= 3 and cols[0] not in ("事項", "無") and (cols[1] in _TODO_SKIP or cols[2] in _TODO_SKIP):
                item = cols[0]
                if not _CJK_RE.search(item) and _LATIN_RE.search(item):      # 短的英文事項不到 detect_language 的 20 個字母
                    if cols[2] in _TODO_SKIP and (mt := _EN_TIME_RE.search(item)):
                        cols[2], item = mt.group(1), (item[:mt.start()] + item[mt.end():]).strip(" ,;")
                    if cols[1] in _TODO_SKIP:
                        mo = next((m for m in _EN_BY_NAME_RE.finditer(item) if not _en_date_fragment(m.group(1).split()[0])), None)
                        if mo:
                            cols[1], item = mo.group(1), (item[:mo.start()] + item[mo.end():]).strip(" ,;")
                else:
                    if cols[2] in _TODO_SKIP and (mt := _TIME_RE.search(item)):
                        cols[2] = mt.group(1).replace(" ", "")
                    if cols[1] in _TODO_SKIP and (mo := _OWNER_RE.search(item)):
                        cols[1] = mo.group(1)
                if len(item) >= 2:
                    cols[0] = item
                line = "| " + " | ".join(cols) + " |"
        out.append(line)
    return "\n".join(out)


_EN_PRONOUNS = ("we", "they", "i", "you", "it", "this", "that", "the", "all", "everyone", "team")


def _fill_en_owner_from_transcript(md: str, transcript: str) -> str:
    """英文待辦表負責人仍空著、事項欄只提到一個人名，而逐字稿裡這個人正是負責人 (「Kevin owns the testing」「Susan will handle it」)
    時補上。11-03 en_long：「| Confirm firmware testing with Kevin | - | March 15 |」。收件人 (「send your names to Mary」) 不算負責人。"""
    owners = set()
    for m in _EN_OWNER_RE.finditer(transcript or ""):
        o = m.group(1) or m.group(4)
        if o and o.split()[0].lower() not in _EN_PRONOUNS and o.split()[0].lower() not in _EN_NOT_NAMES:
            owners.add(o.split()[0])
    if not owners:
        return md
    out, section = [], None
    for line in md.splitlines():
        s = line.strip()
        if s.startswith("## "):
            section = s[3:].strip()
        if section == "待辦" and s.startswith("|") and not _is_sep(s):
            cols = [c.strip() for c in s.strip("|").split("|")]
            if len(cols) >= 3 and cols[1] in _TODO_SKIP and not _CJK_RE.search(cols[0]):
                names = {w for w in re.findall(r"\b[A-Z][a-z]+\b", cols[0]) if w in owners}
                if len(names) == 1:
                    cols[1] = names.pop()
                    line = "| " + " | ".join(cols) + " |"
        out.append(line)
    return "\n".join(out)


# 待辦事項只寫通稱 (customer／supplier…)，逐字稿裡同一個負責人做同一件事的那句講了對方的名字：換成名字。
# 12-01 Qwen3-4B en_short 三次都寫「| Reply to customer | John | Wednesday |」，總結是「John will reply to Lotus Tech by Wednesday」。
_EN_GENERIC_PARTY_RE = re.compile(r"\b(?:the\s+)?(?:customer|client|supplier|vendor|partner)s?\b", re.I)
_EN_NAMED_PARTY_RE = re.compile(r"\b(?:to|with|from|for)\s+([A-Z][A-Za-z0-9&\-]*(?:\s+[A-Z][A-Za-z0-9&\-]*){0,2})")
_EN_DATE_WORDS = {"monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday", "january", "february", "march",
                  "april", "may", "june", "july", "august", "september", "october", "november", "december", "i", "the", "our"}


def _name_en_todo_party(md: str, transcript: str) -> str:
    sents = re.split(r"(?<=[.!?])\s+", transcript or "")
    out, section = [], None
    for line in md.splitlines():
        s = line.strip()
        if s.startswith("## "):
            section = s[3:].strip()
        if section == "待辦" and s.startswith("|") and not _is_sep(s):
            cols = [c.strip() for c in s.strip("|").split("|")]
            # 動作字：事項裡除了通稱以外 ≥ 4 個字母的字 (12-02 選項 B en_short 4B 寫「Customer reply」，動詞不在第一個字)
            acts = [w.lower()[:4] for w in re.findall(r"[A-Za-z]+", cols[0])
                    if len(w) >= 4 and not _EN_GENERIC_PARTY_RE.fullmatch(w)] if cols else []
            if (len(cols) >= 3 and acts and not _CJK_RE.search(cols[0]) and _EN_GENERIC_PARTY_RE.search(cols[0])
                    and re.fullmatch(r"[A-Z][a-z]+", cols[1])):
                names = set()
                for sent in sents:
                    if not (re.search(rf"\b{cols[1]}\b", sent) and any(re.search(rf"\b{a}", sent, re.I) for a in acts)):
                        continue
                    for m in _EN_NAMED_PARTY_RE.finditer(sent):
                        words = m.group(1).split()
                        while words and words[-1].lower() in _EN_DATE_WORDS:
                            words.pop()
                        if words and words[0].lower() not in _EN_DATE_WORDS and words[0] != cols[1]:
                            names.add(" ".join(words))
                if len(names) == 1:
                    cols[0] = _EN_GENERIC_PARTY_RE.sub(names.pop(), cols[0], count=1)
                    line = "| " + " | ".join(cols) + " |"
        out.append(line)
    return "\n".join(out)


# 英文紀要的月份縮寫 (「Mar 15」「Aug 15」) 換成全名：逐字稿講「March 15」，待辦表對照逐字稿時找不到縮寫會把期限改成「-」
# (12-02 選項 B en_short Qwen3-4B：期限 Aug 15／Mar 15 → -，結尾重點「March 15」也比對不到)。逐字稿有全名才換。
# 4B (qwen3) 寫中文紀要偶爾用大陸用語，逐字稿講的是台灣用語 (12-07 .228 存的 815 份紀要：「營銷」4 份、「質量」2 份，逐字稿都是行銷／品質；
# 60 分 wh60 B／C 都把「品質異常」寫成「質量異常」，議題「品質」沒算到 → topic 0.8 (ALT_MODE_REPORT 已知限制「60 分常漏 1 個議題」的兩場))。
# 只在紀要有、逐字稿沒有大陸寫法，而且逐字稿有台灣寫法時換：台灣「質量」也指物理的質量，逐字稿真的講了就不動。只放實際看到的詞。
_TW_TERM_PAIRS = (("營銷", "行銷"), ("質量", "品質"))


# 照抄提示詞佔位字的「議題名稱：」「議題名：」(12-07 日文會議 ja_short 4B 紀要「- 議題名：研修參與人數 - 議題名：安全再教育期限 - 議題名：…」
# 三條擠在一行；.228 存的 817 份紀要另有 1 份中文 240 分「- 議題名稱：招募」)。逐字稿沒講過「議題名」才處理：
# 行首的標籤拿掉、行中「 - 議題名：」拆成新的一條。
_TOPIC_NAME_MID_RE = re.compile(r"[ \t]+[-–・][ \t]*議題名稱?[ \t]*[：:][ \t]*")
_TOPIC_NAME_HEAD_RE = re.compile(r"^([ \t]*[-*•][ \t]*)議題名稱?[ \t]*[：:][ \t]*", re.M)


def strip_topic_name_labels(md: str, transcript: str) -> str:
    """紀要裡照抄的「議題名稱：」佔位標籤拿掉 (逐字稿沒講過「議題名」才動)。"""
    if not md or "議題名" not in md or "議題名" in (transcript or ""):
        return md or ""
    md = _TOPIC_NAME_MID_RE.sub("\n- ", md)
    md = _TOPIC_NAME_HEAD_RE.sub(r"\1", md)
    return re.sub(r"^([ \t]*[-*•][ \t]*)[ \t]*(?=\r?$)\n?", "", md, flags=re.M)   # 拿掉標籤後空掉的條目


def prefer_transcript_terms(md: str, transcript: str) -> str:
    """紀要裡逐字稿沒講過的大陸用語換回逐字稿的台灣用語 (_TW_TERM_PAIRS)。"""
    if not md or not transcript:
        return md or ""
    for cn, tw in _TW_TERM_PAIRS:
        if cn in md and cn not in transcript and tw in transcript:
            md = md.replace(cn, tw)
    return md


_EN_MONTH_ABBR = {"jan": "January", "feb": "February", "mar": "March", "apr": "April", "jun": "June", "jul": "July",
                  "aug": "August", "sep": "September", "sept": "September", "oct": "October", "nov": "November", "dec": "December"}
_EN_MONTH_ABBR_RE = re.compile(r"\b(Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sept?|Oct|Nov|Dec)\.?(?=\s+\d{1,2}(?:st|nd|rd|th)?\b)")


# 星期縮寫只認後面接標點、表格線或行尾的 (「by Thu.」「replies Wed」)，「Sun Microsystems」這類不動
_EN_WEEKDAY_ABBR_RE = re.compile(r"\b(Mon|Tues?|Wed|Thu(?:rs?)?|Fri|Sat|Sun)\b(?=\.?[ \t]*(?:[,;:)|]|$))", re.M)


def expand_en_month_abbr(md: str, transcript: str) -> str:
    """4B 英文紀要愛寫縮寫 (「Mar 15」「by Thu」)：逐字稿有全名才換成全名 (12-02 en_short 的「Mar 15」讓 recap 對不到日期)。"""
    low = (transcript or "").lower()

    def sub(m: "re.Match") -> str:
        full = _EN_MONTH_ABBR[m.group(1).lower()]
        return full if full.lower() in low else m.group(0)

    def sub_day(m: "re.Match") -> str:
        full = _EN_WEEKDAY_ABBR[m.group(1).lower()]
        return full if full.lower() in low else m.group(0)
    return _EN_WEEKDAY_ABBR_RE.sub(sub_day, _EN_MONTH_ABBR_RE.sub(sub, md or ""))


_EN_WEEKDAY_ABBR = {"mon": "Monday", "tue": "Tuesday", "tues": "Tuesday", "wed": "Wednesday", "thu": "Thursday",
                    "thur": "Thursday", "thurs": "Thursday", "fri": "Friday", "sat": "Saturday", "sun": "Sunday"}


def _edit1(a: str, b: str) -> bool:
    """a、b 相差至多一個字元 (替換、插入或刪除)。"""
    if abs(len(a) - len(b)) > 1:
        return False
    if len(a) > len(b):
        a, b = b, a
    i = j = diff = 0
    while i < len(a) and j < len(b):
        if a[i] != b[j]:
            diff += 1
            if diff > 1:
                return False
            if len(a) == len(b):
                i += 1
            j += 1
        else:
            i += 1
            j += 1
    return diff + (len(b) - j) <= 1


def _snap_en_todo_cells(md: str, transcript: str) -> str:
    """英文待辦表：模型把人名拼錯 (11-04 en e2e「Kevn」「Kedin」，逐字稿是 Kevin) 時換成逐字稿裡只差一個字母、
    開頭相同的那個名字；期限寫成縮寫 (「Wed」) 而逐字稿有全名時寫全名。"""
    names = set(re.findall(r"\b[A-Z][a-z]{2,}\b", transcript or ""))
    low = (transcript or "").lower()
    out, section = [], None
    for line in md.splitlines():
        s = line.strip()
        if s.startswith("## "):
            section = s[3:].strip()
        if section == "待辦" and s.startswith("|") and not _is_sep(s):
            cols = [c.strip() for c in s.strip("|").split("|")]
            if len(cols) >= 3 and not _CJK_RE.search(cols[0] + cols[1] + cols[2]):
                words = cols[1].split()
                w = unicodedata.normalize("NFKD", words[0]).encode("ascii", "ignore").decode() if words else ""   # Kévin → Kevin
                if re.fullmatch(r"[A-Z][a-z]{2,}", w):
                    near = {n for n in names if n != w and n[0] == w[0] and _edit1(n, w)}
                    if w in names:      # STT 自己也拼錯過一次 (「Kevn will arrange…」「Kevin owns the testing」)：取出現較多、較長的那個
                        cnt = lambda x: len(re.findall(rf"\b{x}\b", transcript))
                        near = {n for n in near if len(n) > len(w) and cnt(n) >= cnt(w)}
                    if len(near) == 1:
                        cols[1] = " ".join([near.pop()] + words[1:])
                    elif w != words[0] and w in names:
                        cols[1] = " ".join([w] + words[1:])
                full = _EN_WEEKDAY_ABBR.get(cols[2].lower().rstrip("."))
                if full and full.lower() in low:
                    cols[2] = full
                line = "| " + " | ".join(cols) + " |"
        out.append(line)
    return "\n".join(out)


def _fill_en_due_from_transcript(md: str, transcript: str) -> str:
    """英文待辦表有負責人、期限卻空著，而逐字稿裡「這個人 + 這件事的動詞 + by <時間>」只有一句時補上期限
    (11-04 英文 e2e：「| Reply to Lotus Tech | John | - |」，逐字稿「John will reply to the customer by Wednesday」；
    25 份英文輸出 184 列中 49 列期限空著)。動詞取事項的第一個字，對不上就不補 (「Sign trial order」不拿 reply 的期限)。"""
    sents = [x for x in re.split(r"(?<=[.!?])\s+", transcript or "") if _EN_TIME_RE.search(x)]
    if not sents:
        return md
    out, section = [], None
    for line in md.splitlines():
        s = line.strip()
        if s.startswith("## "):
            section = s[3:].strip()
        if section == "待辦" and s.startswith("|") and not _is_sep(s):
            cols = [c.strip() for c in s.strip("|").split("|")]
            if (len(cols) >= 3 and cols[2] in _TODO_SKIP and cols[1] not in _TODO_SKIP
                    and not _CJK_RE.search(cols[0] + cols[1]) and cols[0].split()):
                owner, verb = cols[1].split()[0], cols[0].split()[0].lower()
                verb = re.sub(r"(?:e?s|ed|ing)$", "", verb) if len(verb) > 4 else verb
                hits = {_EN_TIME_RE.search(x).group(1) for x in sents
                        if re.search(rf"\b{re.escape(owner)}\b", x) and re.search(rf"\b{re.escape(verb)}", x, re.I)}
                if len(hits) == 1:
                    cols[2] = hits.pop()
                    line = "| " + " | ".join(cols) + " |"
        out.append(line)
    return "\n".join(out)


_EN_DAY_FULL = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
_EN_DUE_DAY_ONLY_RE = re.compile(r"(?:(?:by|before|on|due)\s+)?(mon|tues?|wed|thu(?:rs?)?|fri|sat|sun)[a-z]*\.?", re.I)


# 期限用語 (P70)：負責人那句的星期要接在這些字後面 (日文、中文在後面) 才當期限——
# 「Mary is out of office on Monday」「John will call Mary on Tuesday」「to Domingo」「Sunday School」不是期限
_DEADLINE_BEFORE_RE = re.compile(
    r"(?:\bby|\bbefore|\buntil|\btill|\bdue|no later than|\bantes del?|\bpara el|\bhasta el|\bavant|d'ici|\bbis|\bvor|\bspätestens"
    r"|\baté|\bantes de|\bentro|\bprima di|\bsebelum|قبل)"
    r"\s+(?:(?:the|el|le|la|o|a|hari|next|this|coming|próximo|prochain|nächsten|al)\s+){0,2}$", re.I)
_DEADLINE_AFTER_RE = re.compile(r"^日?\s*(?:までに|まで|前|之前|以前)")
_WEAK_DEADLINE_RE = re.compile(r"\bon\s+(?:(?:the|next|this|coming)\s+)?$")


def _deadline_weekdays(text: str, skip_word: str = "") -> set:
    """text 裡當期限講的星期 (0＝週一)：_said_weekdays 的同一套星期詞，前面接 by／before／antes del…或後面接 までに／前。
    skip_word：負責人自己的名字 (Domingo) 不算星期。"""
    found = set()
    low = (text or "").lower()
    # 弱期限用語「on Friday」：負責人是主詞、後面接 will／to… 才算 (「Tom will … report back on Friday」)；
    # 「Mary is out of office on Monday」「John will call Mary on Tuesday」不算
    owner_acts = bool(skip_word) and re.search(rf"\b{re.escape(skip_word)}\s+(?:will|'ll|is going to|needs to|has to|must|should|shall|to)\b",
                                               text or "") is not None
    for wi in range(7):
        words = [_EN_DAY_FULL[wi].lower()] + [v.split()[wi] for k, v in _WEEKDAY_I18N.items() if not (k == "id" and wi == 6)]
        for w in words:
            pat = re.escape(w) + ("[- ]feira" if w in ("segunda", "terça", "quarta", "quinta", "sexta") else "")
            for m in re.finditer(pat if _CJK_RE.search(w) else rf"(?<![^\W\d_]){pat}(?![^\W\d_])", low):
                if skip_word and text[m.start():m.end()].lower() == skip_word.lower():
                    continue
                if _DEADLINE_BEFORE_RE.search(low[:m.start()]) or _DEADLINE_AFTER_RE.match(text[m.end():]) \
                        or (owner_acts and _WEAK_DEADLINE_RE.search(low[:m.start()])):
                    found.add(wi)
    for m in re.finditer(r"(?:週|周|星期|禮拜|礼拜)([一二三四五六日天])", text or ""):
        if _DEADLINE_AFTER_RE.match(text[m.end():]) or _DEADLINE_BEFORE_RE.search(low[:m.start()]):
            found.add("一二三四五六日天".index(m.group(1)) if m.group(1) != "天" else 6)
    return found


def _said_weekdays(text: str) -> set:
    """text 裡講到的星期 (0＝週一)：英文全名、_WEEKDAY_I18N 各語言、中文週X／星期X。
    葡文 segunda～sexta 要接 feira (單獨是「第二…第六」)、印尼文 minggu 也是「週」，都不單獨算。"""
    low, found = (text or "").lower(), set()
    for wi in range(7):
        words = [_EN_DAY_FULL[wi].lower()] + [v.split()[wi] for k, v in _WEEKDAY_I18N.items()
                                               if not (k == "id" and wi == 6)]
        for w in words:
            pat = re.escape(w) + ("[- ]feira" if w in ("segunda", "terça", "quarta", "quinta", "sexta") else "")
            if re.search(pat if _CJK_RE.search(w) else rf"(?<![^\W\d_]){pat}(?![^\W\d_])", low):   # 月曜 前後常接假名，不設字界
                found.add(wi)
                break
    for m in re.finditer(r"(?:週|周|星期|禮拜|礼拜)([一二三四五六日天])", text or ""):
        found.add("一二三四五六日天".index(m.group(1)) if m.group(1) != "天" else 6)
    return found


def _fix_en_weekday_due(md: str, transcript: str) -> str:
    """英文待辦表期限寫的星期逐字稿沒講過，而負責人出現的句子只講過另一個星期 (任何語言) 時換成那天
    (12-04 es_short：逐字稿「Los nombres van a Mary antes del jueves」，4B 寫「| Send names | Mary | Fri |」，原本被改成「-」)。
    同一人另一列已經寫了那天就不換：那天是另一件事的期限，這列的星期是模型編的，照舊交給對照逐字稿改成「-」。"""
    if not md or not transcript or "|" not in md:
        return md
    said_any = _said_weekdays(transcript)
    sents = [x for x in re.split(r"(?<=[.!?。！？])\s*|\n", transcript) if x.strip()]
    rows, section = [], None
    lines = md.splitlines()
    for idx, line in enumerate(lines):
        s = line.strip()
        if s.startswith("## "):
            section = s[3:].strip()
        if section == "待辦" and s.startswith("|") and not _is_sep(s):
            cols = [c.strip() for c in s.strip("|").split("|")]
            if len(cols) >= 3:
                m = _EN_DUE_DAY_ONLY_RE.fullmatch(cols[2])
                rows.append((idx, cols, _EN_WEEKDAYS.index(m.group(1).lower()[:3]) if m else None))
    for idx, cols, wi in rows:
        owner = cols[1]
        if wi is None or wi in said_any or not re.fullmatch(r"[A-Z][a-z]{2,}", owner):
            continue
        # P70：只算當期限講的星期 (原本負責人句子裡的任何星期都算：「out of office on Monday」「to Domingo」被當成期限)
        days = set().union(*[_deadline_weekdays(x, owner) for x in sents if re.search(rf"\b{owner}\b", x)] or [set()])
        if len(days) != 1:
            continue
        day = days.pop()
        if any(c[1] == owner and w == day for i, c, w in rows if i != idx):
            continue
        cols[2] = _EN_DAY_FULL[day]
        lines[idx] = "| " + " | ".join(cols) + " |"
    return "\n".join(lines)


# ---------- P72：摘要／決議條目的星期寫錯時，用待辦表對照過逐字稿的期限更正 (預設關) ----------
_EN_DAY_ABBR_RE = re.compile(r"\b(mon|tues?|wed|thu(?:rs?)?|fri|sat|sun)(\.)?(?![a-z])", re.I)
_EN_DAY_FULL_RE = re.compile(r"\b(monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b", re.I)
_ROMANCE_WEEKDAY_LANGS = ("es", "pt", "it", "fr")
_P72_GENERIC_STEMS = {"send", "make", "take", "give", "have", "will", "with", "from", "that", "this", "your", "their", "need",
                      "plea", "must", "shou", "afte", "befo", "unti", "next", "week"}


def _case_like(src: str, word: str) -> str:
    if src.isupper() and len(src) > 1:
        return word.upper()
    return word[:1].upper() + word[1:] if src[:1].isupper() else word.lower()


def _lang_weekday_hits(transcript: str) -> Dict[str, int]:
    """各語言的星期詞在逐字稿出現幾次 (同一個字兩種語言都有時——sábado／domingo 西葡、selasa／rabu／sabtu 馬來印尼——挑出現多的)。"""
    low = (transcript or "").lower()
    return {lang: sum(len(re.findall(rf"(?<![^\W\d_]){re.escape(w)}", low)) for w in names.split())
            for lang, names in _WEEKDAY_I18N.items()}


def _bullet_weekday_tokens(text: str, transcript: str = "") -> List[Tuple[int, int, int, str]]:
    """條目裡的星期詞 (start, end, 星期 0＝週一, 換成某天的寫法函式用的語言 key)。看起來是人名／專有名詞的不算：
    西葡義法的星期在句中大寫 (「Domingo」)、英文星期後面接大寫字 (「Sunday School」)。"""
    out = []
    def proper_en(m):
        return bool(re.match(r"\s+[A-Z][a-z]", text[m.end():]))
    for m in _EN_DAY_FULL_RE.finditer(text):
        if not proper_en(m):
            out.append((m.start(), m.end(), _EN_DAY_FULL.index(m.group(1).capitalize()), "en"))
    for m in _EN_DAY_ABBR_RE.finditer(text):
        if any(a <= m.start() < b for a, b, _w, _l in out) or proper_en(m):
            continue
        out.append((m.start(), m.end(), _EN_WEEKDAYS.index(m.group(1).lower()[:3]), "en_abbr"))
    low = text.lower()
    hits = _lang_weekday_hits(transcript)
    for lang, names in sorted(_WEEKDAY_I18N.items(), key=lambda kv: -hits.get(kv[0], 0)):
        for wi, w in enumerate(names.split()):
            if (lang == "id" and wi == 6) or w in ("segunda", "terça", "quarta", "quinta", "sexta"):
                pat = re.escape(w) + "[- ]feira" if lang == "pt" and wi < 5 else None
                if pat is None:
                    continue
            else:
                pat = re.escape(w)
            for m in re.finditer(pat if _CJK_RE.search(w) else rf"(?<![^\W\d_]){pat}(?![^\W\d_])", low):
                if any(a <= m.start() < b for a, b, _w, _l in out):
                    continue
                tok = text[m.start():m.end()]
                if lang in _ROMANCE_WEEKDAY_LANGS and tok[:1].isupper() and not re.search(r"(^|[.!?:]\s*)$", text[:m.start()]):
                    continue                                         # 句中大寫：人名 (Domingo)
                out.append((m.start(), m.end(), wi, lang))
    return sorted(out)


def _weekday_word(src: str, wi: int, lang: str) -> str:
    if lang == "en":
        return _case_like(src, _EN_DAY_FULL[wi])
    if lang == "en_abbr":
        return _case_like(src, _EN_DAY_FULL[wi][:3]) + ("." if src.endswith(".") else "")
    w = _WEEKDAY_I18N[lang].split()[wi]
    if lang == "pt" and wi < 5:
        w += src[-6:] if src.lower().endswith("feira") else "-feira"   # 照原本的「-feira」／「 feira」
    return _case_like(src, w)


def fix_summary_weekdays(md: str, transcript: str) -> str:
    """預設開 (12-04 PC：.228 1,400 份紀要改 4 份、全是 Fri → Thu 改回逐字稿的 jueves，改錯 0)；PI5_SUMMARY_FIX_BULLET_WEEKDAY=0 關
    (關＝原樣回傳)。摘要／決議條目寫錯星期時 (es_short「Names due by Fri.」，
    逐字稿是 jueves)，用待辦表對照過逐字稿的期限 (ground_todo_table 之後、逐字稿講過的星期) 只換那個星期詞，保留語言與縮寫
    (Fri. → Thu.、viernes → jueves)，不刪片語。條件：條目只講一個星期、那天逐字稿沒講過、對得上待辦表的列 (負責人出現在條目，
    或事項的實義字根都在條目裡)、對上的列只有一種星期。人名／專有名詞的星期詞 (Domingo、Sunday School) 不算。"""
    if _env_off("PI5_SUMMARY_FIX_BULLET_WEEKDAY") or not md or not transcript or "## 待辦" not in md:
        return md
    said = _said_weekdays(transcript)
    rows, section = [], None
    for line in md.splitlines():
        s = line.strip()
        if s.startswith("## "):
            section = s[3:].strip()
        elif section == "待辦" and s.startswith("|") and not _is_sep(s):
            cols = [c.strip() for c in s.strip("|").split("|")]
            if len(cols) >= 3 and (m := _EN_DUE_DAY_ONLY_RE.fullmatch(cols[2])):
                wi = _EN_WEEKDAYS.index(m.group(1).lower()[:3])
                if wi in said:
                    stems = {w[:4].lower() for w in re.findall(r"[^\W\d_]{4,}", cols[0])} - _P72_GENERIC_STEMS
                    rows.append((cols[1], stems, wi))
    if not rows:
        return md
    out, section = [], None
    for line in md.splitlines():
        s = line.strip()
        if s.startswith("## "):
            section = s[3:].strip()
        if section in ("摘要", "決議") and s.startswith(("- ", "* ", "• ")):
            toks = _bullet_weekday_tokens(line, transcript)
            days = {t[2] for t in toks}
            if len(days) == 1 and next(iter(days)) not in said:
                bstems = {w[:4].lower() for w in re.findall(r"[^\W\d_]{4,}", line)}
                cand = {wi for owner, stems, wi in rows
                        if (re.fullmatch(r"[A-Z][a-z]{2,}", owner) and re.search(rf"\b{owner}\b", line))
                        or (stems and stems <= bstems)}
                if len(cand) == 1:
                    day = cand.pop()
                    for a, b, _wi, lang in reversed(toks):
                        line = line[:a] + _weekday_word(line[a:b], day, lang) + line[b:]
        out.append(line)
    return "\n".join(out)


_OWNER_LIKE_RE = re.compile(r"經理|副理|協理|主任|專員|工程師|處長|課長|組長|主管|老師|董事|總監|執行長|助理|同仁|大家|全體|各部門|人資|財務"
                            r"|[部組課處室線司廠]$|團隊|中心|[A-Za-z]")


_TITLE_STUB = {"專": "專員", "協": "協理", "經": "經理", "課": "課長", "組": "組長", "主": "主任", "副": "副理", "工": "工程師"}
_STUB_SURNAME = {"理": "李", "立": "李", "留": "劉", "皇": "黃", "零": "林", "陽": "楊", "無": "吳", "五": "吳"}


_DUE_BEFORE_RE = re.compile(r"(?:之前|以前|前)$")
# 日期：數字、月日號、週幾，或相對的期限 (N4：ed1e372 只認前三種，「下週前」「年底前」「本週前」「明天前」原本對得上
# 逐字稿的「下週之前」，之後變成對不上、被改成「-」)。單獨的「週」不算 (「週前」是模型把「週五前」寫壞)
_DUE_HAS_DATE_RE = re.compile(r"\d|[月日號]|(?:週|星期|禮拜)[一二三四五六日天]"
                              r"|(?:下|本|這|这)(?:個|个)?(?:週|周|星期|禮拜|礼拜)|週末|周末|[年月](?:底|初)|明天|後天|后天|下(?:個|个)?月")


def _grounded(cell: str, tr_norm: str, due: bool = False) -> bool:
    """cell 在 (已標準化的) 逐字稿裡出現。期限欄「前／之前／以前」視為同義：模型常把逐字稿的「10月7日之前」寫成
    「10月7日前」，原本對不上就把有講過的期限改成「-」(2026-11-23)；去掉後要還有日期才比。"""
    norm = _ground_norm(cell)
    if due and _ZH_WEEKDAY_ONLY_RE.match(_DUE_BEFORE_RE.sub("", norm)):
        return _zh_weekday_said(_DUE_BEFORE_RE.sub("", norm), norm, tr_norm)
    if norm in tr_norm:
        return True
    core = _DUE_BEFORE_RE.sub("", norm) if due else ""
    # 去掉「前」後要還有日期 (數字、月日號、週幾)：「週前」(模型把「週五前」寫壞) 去掉後剩「週」，到處都有，不算講過
    return bool(core) and core != norm and bool(_DUE_HAS_DATE_RE.search(core)) and core in tr_norm


# 期限欄只有「週X(前)」：逐字稿的「週X」後面緊接樓／號／位／個…時是「上週＋三樓」「上週＋二號倉庫」，不是星期X
# (P89：fixture「上週二號倉庫發生一起小事故」讓模型寫的「週二」被當成講過)
_ZH_WEEKDAY_ONLY_RE = re.compile(r"^(?:週|周|星期|禮拜|礼拜)[一二三四五六日天]$")
# 台／人後面接地名、人資時是星期 (「週五台北的客戶」「週三人資部面試」)
# 不收「層」：.228 實錄「請各部門在週一層把名單交給於助理」是「週一前」聽錯 (PC 12-04，5 處)，期限照算講過
_ZH_WEEKDAY_NOT_DAY_RE = re.compile(r"[樓楼號号個个位件]|[台臺](?![北中南東灣湾])|人(?![資资事力])")


def _zh_weekday_said(day: str, norm: str, tr_norm: str) -> bool:
    for cand in dict.fromkeys((norm, day)):
        for m in re.finditer(re.escape(cand), tr_norm):
            if cand != day or not _ZH_WEEKDAY_NOT_DAY_RE.match(tr_norm, m.end()):
                return True
    return False


# 英文紀要的星期／月份在其他語言逐字稿裡的寫法 (12-02 外語測試會議：法／西／馬來文會議的紀要是英文，期限「Thursday」「15 Aug」
# 在逐字稿是「jeudi」「15 août」，對照不到就被改成「-」)。順序：週一～週日、1～12 月。
_WEEKDAY_I18N = {
    "fr": "lundi mardi mercredi jeudi vendredi samedi dimanche", "es": "lunes martes miércoles jueves viernes sábado domingo",
    "ms": "isnin selasa rabu khamis jumaat sabtu ahad", "id": "senin selasa rabu kamis jumat sabtu minggu",
    "de": "montag dienstag mittwoch donnerstag freitag samstag sonntag", "pt": "segunda terça quarta quinta sexta sábado domingo",
    "it": "lunedì martedì mercoledì giovedì venerdì sabato domenica",
    "ar": "الاثنين الثلاثاء الأربعاء الخميس الجمعة السبت الأحد", "ja": "月曜 火曜 水曜 木曜 金曜 土曜 日曜",
}
_MONTH_I18N = {
    "fr": "janvier février mars avril mai juin juillet août septembre octobre novembre décembre",
    "es": "enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre",
    "ms": "januari februari mac april mei jun julai ogos september oktober november disember",
    "id": "januari februari maret april mei juni juli agustus september oktober november desember",
    "de": "januar februar märz april mai juni juli august september oktober november dezember",
    "pt": "janeiro fevereiro março abril maio junho julho agosto setembro outubro novembro dezembro",
    "it": "gennaio febbraio marzo aprile maggio giugno luglio agosto settembre ottobre novembre dicembre",
    "ar": "يناير فبراير مارس أبريل مايو يونيو يوليو أغسطس سبتمبر أكتوبر نوفمبر ديسمبر",
}
_EN_WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
_EN_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_EN_DUE_DAY_RE = re.compile(r"\b(mon|tues?|wed|thu(?:rs?)?|fri|sat|sun)[a-z]*\b", re.I)
_EN_DUE_DATE_RE = re.compile(r"\b(?:(\d{1,2})\s+([a-z]{3})[a-z]*\.?|([a-z]{3})[a-z]*\.?\s+(\d{1,2}))\b", re.I)
# ---------- P92：摘要／決議條目裡逐字稿沒講過的數字日期 (原型，預設關) ----------
# ar_short 中文紀要寫了「31/02/2023」「04/02/2023」，逐字稿只講過 2 سبتمبر、15 أغسطس、15 مارس、28 فبراير。
# 只拿掉日期片語 (含前面的「於／在／on／by…」、後面的「前」、括號、只剩標籤的「日期：」)，不刪整條；年份交給 drop_unspoken_years。
_DATE_ENV = "PI5_SUMMARY_DROP_UNSPOKEN_DATES"
_EN_MONTH_FULL = "january february march april may june july august september october november december"
_DATE_MONTH_EXTRA = {   # 逐字稿那邊多認的月份名 (只用來「認得講過」，認多不會刪錯)
    "ar_levant": "كانون الثاني|شباط|آذار|نيسان|أيار|حزيران|تموز|آب|أيلول|تشرين الأول|تشرين الثاني|كانون الأول",
    "nl": "januari februari maart april mei juni juli augustus september oktober november december",
    "tr": "ocak şubat mart nisan mayıs haziran temmuz ağustos eylül ekim kasım aralık",
    "pl": "stycznia lutego marca kwietnia maja czerwca lipca sierpnia września października listopada grudnia",
    "sv": "januari februari mars april maj juni juli augusti september oktober november december",
}


def _month_name_table(transcript_side: bool) -> List[Tuple[str, int]]:
    pairs = [(w, i) for i, w in enumerate(_EN_MONTH_FULL.split())]
    pairs += [(a, i) for i, a in enumerate(_EN_MONTHS) if a != "may"] + [("sept", 8)]
    for v in _MONTH_I18N.values():
        pairs += [(w, i) for i, w in enumerate(v.split())]
    if transcript_side:
        for k, v in _DATE_MONTH_EXTRA.items():
            pairs += [(w, i) for i, w in enumerate(v.split("|") if "|" in v else v.split())]
    return sorted(set(pairs), key=lambda p: -len(p[0]))


def _month_alt(transcript_side: bool) -> str:
    return "|".join(re.escape(w) for w, _ in _month_name_table(transcript_side))


_MONTH_INDEX = {w: i for w, i in _month_name_table(True)}
_MD_MONTH = _month_alt(False)
_TR_MONTH_NAME_RE = re.compile(rf"(?<![^\W\d_])(?:[وبلف])?({_month_alt(True)})(?![^\W\d_])", re.I)   # 逐字稿：阿拉伯文前面可黏 و／ب／ل／ف
_ORD = r"(?:st|nd|rd|th)?"
# 紀要裡的日期：(種類, regex)。名字邊界用「前後不是字母」，阿拉伯文前面可黏 و／ب／ل／ف。
_DATE_CAND_RES = [
    ("ymd", re.compile(r"(?<![A-Za-z0-9/.:#-])(\d{4})([/.-])(\d{1,2})\2(\d{1,2})(?![A-Za-z0-9/:-]|\.\d)")),
    ("dmy", re.compile(r"(?<![A-Za-z0-9/.:#-])(\d{1,2})/(\d{1,2})/(\d{4}|\d{2})(?![A-Za-z0-9/:-]|\.\d)")),
    ("dmy", re.compile(r"(?<![A-Za-z0-9/.:#-])(\d{1,2})([.-])(\d{1,2})\2(\d{4})(?![A-Za-z0-9/:-]|\.\d)")),
    # 月、日各自全是數字或全是國字；前面緊接數字／國字數字時不算 (「百分之九十1月13日」「九十九月二日」：月份會吞掉前面的數)
    ("cjk", re.compile(r"(?<![\d一二三四五六七八九十百千萬万兩两〇零.])(?:(\d{4})\s*年\s*)?(\d{1,2}|十[一二]?|[一二三四五六七八九])\s*月\s*"
                       r"(\d{1,2}|[一二三]?十[一二三四五六七八九]?|[一二三四五六七八九])\s*[日號号]")),
    ("name", re.compile(rf"(?<![A-Za-z0-9.,/:])(\d{{1,2}}){_ORD}\s+(?:de\s+|of\s+)?({_MD_MONTH})\.?(?:,?\s+(?:de\s+)?(\d{{4}}))?(?![A-Za-z\u00c0-\u024f])", re.I)),
    ("name_md", re.compile(rf"(?<![A-Za-z\u00c0-\u024f])({_MD_MONTH})\.?\s+(\d{{1,2}}){_ORD}(?![\d:/.]\d|[A-Za-z\u00c0-\u024f]|\d)(?:,?\s+(\d{{4}}))?", re.I)),
    ("md", re.compile(r"(?<![A-Za-z0-9/.:#,-])(\d{1,2})/(\d{1,2})(?![A-Za-z0-9/:%-]|\.\d|\s*(?:of\b|的|以上|左右|%))")),
]
# 兩段的 m/d (3/4) 和分數長一樣：只有前後是日期語境才算日期
_MD_CONTEXT_BEFORE_RE = re.compile(r"(?:\b(?:on|before|until|till|due|dated|since)|於|在|訂於|定於|預計於?|截止|截至)\s*$", re.I)
_MD_CONTEXT_AFTER_RE = re.compile(r"^\s*(?:前|之前|以前|截止|當天|上線|出貨|交貨|到期)")
_DATE_VERSION_BEFORE_RE = re.compile(r"(?:\b(?:version|ver\.?|v|rev\.?|build|release|firmware|fw|no\.?)|版本|版號|編號|型號|#)\s*$", re.I)
_DATE_RANGE_AFTER_RE = re.compile(r"^\s*(?:[-–—~～至到]|to\b|through\b|thru\b)", re.I)
_DATE_RANGE_BEFORE_RE = re.compile(r"(?:[-–—~～至到]|\bto|\bthrough|\bthru)\s*$", re.I)
_DATE_PREP_BEFORE_RE = re.compile(r"(?:(?:預計|將|訂|定)?(?<![現存實正所])[於在]|截止日?期?(?:為|是)?|截至|日期(?:為|是)?|\b(?:scheduled\s+)?(?:on|by|before|until|till|from|dated|since|as\s+of|effective|for)(?:\s+the)?)\s*$", re.I)
_DATE_PREP_AFTER_RE = re.compile(r"^\s*(?:之前|以前|前|當天|当天|起)")
_DATE_LABEL_BEFORE_RE = re.compile(r"(?:^|(?<=[，,；;。]))\s*[^\s，,。；;：:]{1,12}\s*[：:]\s*$")


def _date_on() -> bool:
    # 12-04 PC 實錄 (.228 1,408 份：拿掉的全是逐字稿沒講過的錯日期，10月1日／10月11日、31/02/2023…，誤刪 0) 後改預設開；
    # 關閉寫法同 P80 (0／false／off／no)
    return not _env_off(_DATE_ENV)


def _date_norm_digits(text: str) -> str:
    return (text or "").translate(str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹０１２３４５６７８９", "0123456789" * 3))


def _date_known_scripts(text: str) -> bool:
    """逐字稿只用拉丁、中日韓、阿拉伯文字 (月份名認得的文字)；泰文、俄文…對照不了。"""
    for ch in text:
        if ch.isalpha():
            o = ord(ch)
            if not (o < 0x250 or 0x1E00 <= o <= 0x1EFF or 0x0600 <= o <= 0x06FF or 0x0750 <= o <= 0x077F
                    or 0xFB50 <= o <= 0xFEFF or 0x3040 <= o <= 0x30FF or 0x3400 <= o <= 0x9FFF
                    or 0xAC00 <= o <= 0xD7AF or 0x1100 <= o <= 0x11FF or 0x3130 <= o <= 0x318F or 0xFF00 <= o <= 0xFFEF):
                return False
    return True


def _valid_md(m: int, d: int) -> bool:
    return 1 <= m <= 12 and 1 <= d <= (29 if m == 2 else 30 if m in (4, 6, 9, 11) else 31)


def _spoken_dates(transcript: str):
    """逐字稿講過的日期：(月, 日) 集合、講了月份但日子對不出來的月份、只講了日子的日子。認多不認少 (認多只會少刪)。"""
    import transcript_translate as tt     # 延後載入：transcript_translate 也會載入本模組
    t = tt.cn_numerals_to_digits(_date_norm_digits(transcript)).lower()
    pairs, month_only, day_only = set(), set(), set()
    mask = list(t)
    for m in _TR_MONTH_NAME_RE.finditer(t):
        mi = _MONTH_INDEX[m.group(1).lower()] + 1
        before = re.search(r"(\d{1,2})(?:st|nd|rd|th|er|e|º|°|ª)?\.?\s*(?:de\s+|of\s+(?:the\s+)?|du\s+)?$", t[max(0, m.start() - 16):m.start()])
        after = re.match(r"\.?\s*(?:the\s+)?(\d{1,2})(?!\d)", t[m.end():])
        days = [int(x.group(1)) for x in (before, after) if x]
        for d in days:
            pairs.add((mi, d))
        if not days:
            month_only.add(mi)
        lo = m.start() - (len(before.group(0)) if before else 0)
        hi = m.end() + (len(after.group(0)) if after else 0)
        mask[lo:hi] = " " * (hi - lo)
    for m in re.finditer(r"(\d{1,2})\s*月\s*(\d{1,2})\s*[日號号]|(\d{1,2})\s*월\s*(\d{1,2})\s*일|ngày\s*(\d{1,2})\s*tháng\s*(\d{1,2})", t):
        g = [int(x) for x in m.groups() if x]
        pairs.add((g[1], g[0]) if m.group(5) else (g[0], g[1]))
        mask[m.start():m.end()] = " " * (m.end() - m.start())
    for m in re.finditer(r"(?<![\d.])(\d{1,2})\s*(?:月|월)(?!\s*\d)|tháng\s*(\d{1,2})(?!\d)", t):
        month_only.add(int(m.group(1) or m.group(2)))
    for m in re.finditer(r"(?<![\d.])(\d{4})[/.-](\d{1,2})[/.-](\d{1,2})(?!\d)", t):
        pairs.add((int(m.group(2)), int(m.group(3))))
        mask[m.start():m.end()] = " " * (m.end() - m.start())
    for m in re.finditer(r"(?<![\d.])(\d{1,2})[/.-](\d{1,2})(?:[/.-]\d{2,4})?(?!\d)", t):
        a, b = int(m.group(1)), int(m.group(2))
        pairs.update({(a, b), (b, a)})
    rest = "".join(mask)
    for m in re.finditer(r"(?<![\d.月월])(\d{1,2})\s*[日號号일](?!本|間|间|内|以)|\bthe\s+(\d{1,2})(?:st|nd|rd|th)\b|\b(?:le|el|am|il|on the)\s+(\d{1,2})(?:er|e|\.)?(?![\d%.,]\d|\d|\s*(?:%|por|pour|per))|يوم\s+(\d{1,2})(?!\d)", rest):
        day_only.add(int(next(x for x in m.groups() if x)))
    return pairs, month_only, day_only


def _date_candidates(text: str):
    """條目裡的日期：[(start, end, {(月, 日)…})]。日期語境、版本號、範圍的判斷都在這裡。"""
    import transcript_translate as tt
    out, taken = [], []
    for kind, rx in _DATE_CAND_RES:
        for m in rx.finditer(text):
            s, e = m.span()
            if any(s < te and ts < e for ts, te in taken):
                continue
            before, after = text[max(0, s - 16):s], text[e:e + 12]
            if _DATE_VERSION_BEFORE_RE.search(before) or _DATE_RANGE_AFTER_RE.match(after) or _DATE_RANGE_BEFORE_RE.search(before):
                continue
            g = m.groups()
            if kind == "ymd":
                interp = {(int(g[2]), int(g[3]))}
            elif kind == "dmy":
                a, b = (int(g[0]), int(g[1])) if len(g) == 3 else (int(g[0]), int(g[2]))
                interp = {(b, a), (a, b)}
            elif kind == "md":
                if not (_MD_CONTEXT_BEFORE_RE.search(before) or _MD_CONTEXT_AFTER_RE.match(after)):
                    continue
                a, b = int(g[0]), int(g[1])
                interp = {(a, b), (b, a)}
                if (a, b) == (24, 7) or not any(1 <= x <= 12 and 1 <= y <= 31 for x, y in interp):
                    continue          # 「24/7」「50/50」不是日期 (「30/2」看起來是日期、只是不存在：照樣對照)
            elif kind == "cjk":
                md_ = re.search(r"(\d+)\s*月\s*(\d+)", tt.cn_numerals_to_digits(m.group(0)))
                interp = {(int(md_.group(1)), int(md_.group(2)))} if md_ else {(0, 0)}
            elif kind == "name":
                interp = {(_MONTH_INDEX[g[1].lower()] + 1, int(g[0]))}
            else:
                interp = {(_MONTH_INDEX[g[0].lower()] + 1, int(g[1]))}
            taken.append((s, e))
            out.append((s, e, interp))
    return sorted(out)


def _date_said(interp, pairs, month_only, day_only) -> bool:
    for mo, d in interp:
        if not _valid_md(mo, d):
            continue
        if (mo, d) in pairs or mo in month_only or d in day_only:
            return True
    return False


def _cut_date_phrase(body: str, s: int, e: int) -> str:
    """拿掉 body[s:e] 的日期，連同前面的介系詞／「於」、後面的「前」、包住它的括號；後面緊接標點或結尾時，前面只剩「X日期：」的標籤也拿掉。
    只整理接縫處 (不動條目其他地方的標點)。"""
    left, right = body[:s], body[e:]
    if left.rstrip().endswith(("(", "（")) and right.lstrip().startswith((")", "）")):
        left, right = left.rstrip()[:-1], right.lstrip()[1:]
    mp = _DATE_PREP_BEFORE_RE.search(left)
    if re.match(r"^\s*的", right) and mp and re.search(r"[於在]\s*$", left):
        right, mp = right.lstrip()[1:], None          # 「在 7月19日的週會上」→「在週會上」
    elif re.match(r"^\s*(?:晚上|上午|下午|早上|中午|凌晨|傍晚)", right):
        mp = None                                      # 「訂在 9月4日晚上」→「訂在晚上」
    if mp:
        left = left[:mp.start()]
    ma = _DATE_PREP_AFTER_RE.match(right)
    if ma:
        right = right[ma.end():]
    if re.match(r"^\s*(?:[，,；;。.]|$)", right):
        ml = _DATE_LABEL_BEFORE_RE.search(left)
        if ml:
            left = left[:ml.start()]
    left, right = left.rstrip(), right.lstrip()
    if left.endswith(",") and right.startswith(","):      # 英文插入語「Mary, by Feb 30, sends」：兩個逗號一起拿掉
        left, right = left[:-1].rstrip(), right[1:].lstrip()
    if not left:
        right = right.lstrip("，,；;：: ")
    elif left[-1] in "，,；;：:、" and (not right or right[0] in "。.，,；;)）"):
        left = left[:-1].rstrip()
    sep = " " if left and right and re.match(r"[^\W_]", left[-1]) and re.match(r"[^\W_]", right[0]) \
        and not (_CJK_RE.match(left[-1]) or _CJK_RE.match(right[0])) else ""
    return left + sep + right


def drop_unspoken_dates(md: str, transcript: str) -> str:
    """P92 (12-04 起預設開；PI5_SUMMARY_DROP_UNSPOKEN_DATES=0 關，關＝原樣回傳)：摘要／決議條目裡的數字日期
    (d/m/y、y-m-d、m/d (要有日期語境)、月日、英文和各語言月份名加日) 拿去對照逐字稿 (任何語言的寫法：月份名、月日、數字、
    阿拉伯－印度數字、國字)；講過 (任一種讀法對得上)、只講了月份或只講了日子 (判斷不了) 都不動，沒講過的只拿掉日期片語。
    不動：待辦表 (ground_todo_table 管)、年份 (drop_unspoken_years 管)、版本號、範圍、時間、比例、沒有日期語境的分數。
    逐字稿有認不得月份名的文字 (泰文、俄文…) 整份不動。條目只剩標籤時 (「會議日期：31/02/2023」) 整條拿掉。"""
    if not _date_on() or not md or not transcript or not _date_known_scripts(transcript):
        return md
    pairs, month_only, day_only = _spoken_dates(transcript)
    out, section = [], None
    for line in md.splitlines():
        s = line.strip()
        if s.startswith("## "):
            section = s[3:].strip()
        mk = re.match(r"^\s*(?:[-*•]|\d+[.)、])\s+", line)
        if section not in ("摘要", "決議") or not mk:
            out.append(line)
            continue
        head, body = line[:mk.end()], line[mk.end():]
        new = body
        for st, en, interp in reversed(_date_candidates(body)):
            if not _date_said(interp, pairs, month_only, day_only):
                new = _cut_date_phrase(new, st, en)
        if new != body:
            if len(re.sub(r"[\W_]", "", new)) < 2:
                continue                      # 只剩標籤：整條沒有內容
            if body[:1].isupper() and new[:1].islower():
                new = new[0].upper() + new[1:]
        out.append(head + new)
    res = "\n".join(out)
    # 沒拿掉任何日期就原樣回傳 (PC 12-04：「# 會議紀要」後面的空行這種空紀要，原本被吃掉結尾換行)
    return md if res == "\n".join(md.splitlines()) else res



def _due_said_in_other_language(cell: str, transcript: str) -> bool:
    """英文期限 (「Thursday」「15 Aug」「Mar 15」) 在非英文逐字稿裡用當地語言講過 (jeudi、15 août、3月15日…)。"""
    if not cell or not re.search(r"[A-Za-z]", cell):
        return False
    low = (transcript or "").lower()
    md = _EN_DUE_DATE_RE.search(cell)
    if md:
        day, mon = (md.group(1), md.group(2)) if md.group(1) else (md.group(4), md.group(3))
        if mon.lower()[:3] not in _EN_MONTHS:
            return False
        mi = _EN_MONTHS.index(mon.lower()[:3])
        names = [v.split()[mi] for v in _MONTH_I18N.values()]
        pats = [rf"(?<!\d){int(day)}\s*(?:de\s+)?{re.escape(n)}" for n in names] + \
               [rf"{re.escape(n)}\s*{int(day)}(?!\d)" for n in names] + [rf"(?<!\d){mi + 1}\s*月\s*{int(day)}\s*日"]
        return any(re.search(p, low) for p in pats)
    mw = _EN_DUE_DAY_RE.search(cell)
    if mw:
        wi = _EN_WEEKDAYS.index(mw.group(1).lower()[:3])
        return any(v.split()[wi] in low for v in _WEEKDAY_I18N.values())
    return False


_MD_DUE_RE = re.compile(r"^\s*(\d{1,2})\s*/\s*(\d{1,2})\s*(?:前|之前|以前)?\s*$")


def _md_due_said(cell: str, transcript: str) -> bool:
    """期限寫成「8/15」、逐字稿是「8月15日」或「八月十五日」(12-02 日文會議中文紀要：4B 寫 8/15、3/15，被改成「-」)。"""
    m = _MD_DUE_RE.match(cell or "")
    if not m:
        return False
    import transcript_translate as tt
    tr = tt.cn_numerals_to_digits(transcript or "")
    return re.search(rf"(?<!\d){int(m.group(1))}\s*月\s*{int(m.group(2))}\s*[日號号]", tr) is not None


def ground_todo_table(md: str, transcript: str) -> str:
    """待辦表每列的負責人、時間欄若在逐字稿中找不到，改成「-」 (多人時只留找得到的人)；事項欄與其他段落不動。
    空的負責人／時間欄先從事項欄補 (_fill_todo_cells)，補上的也一樣要在逐字稿裡找得到。
    只補模型本來就留空的欄：模型寫了、但逐字稿沒講過而改成「-」的不補 (N10：所以再呼叫一次可能會補上，
    兩次結果不一定相同，第二次之後就不再變)。"""
    if not md or not transcript or "## 待辦" not in md:
        return md
    md = _fill_en_due_from_transcript(_fill_en_owner_from_transcript(
        _fix_en_weekday_due(_snap_en_todo_cells(_fill_todo_cells(md), transcript), transcript), transcript), transcript)
    md = _name_en_todo_party(md, transcript)
    tr = _ground_norm(transcript)
    out, section = [], None
    for line in md.splitlines():
        s = line.strip()
        if s.startswith("## "):
            section = s[3:].strip()
        if section == "待辦" and s.startswith("|") and not _is_sep(s):
            cols = [c.strip() for c in s.strip("|").split("|")]
            if len(cols) >= 3 and cols[0] != "事項":
                # 中文負責人要像個人或單位 (姓＋職稱、X部／X組…)；「品明」(品質方面聽壞，11-05 1 分鐘 e2e)、「周會報告」不是人。
                # 職稱只剩一個字的 (「黃專」「理協」) 先補成逐字稿裡有的完整寫法 (黃專員、李協理)
                if _CJK_RE.search(cols[1]) and cols[1] not in _TODO_SKIP and not _OWNER_LIKE_RE.search(cols[1]):
                    mt = re.fullmatch(r"([\u4e00-\u9fff])\s*([專協經課組主副工])", cols[1])
                    full = [f"{x}{_TITLE_STUB[mt.group(2)]}" for x in dict.fromkeys((mt.group(1), _STUB_SURNAME.get(mt.group(1), mt.group(1))))] \
                        if mt else []
                    cols[1] = next((f for f in full if f in transcript), "-")
                for i in (1, 2):
                    if cols[i] in _TODO_SKIP or _grounded(cols[i], tr, due=i == 2) \
                            or (i == 2 and (_due_said_in_other_language(cols[i], transcript) or _md_due_said(cols[i], transcript))):
                        continue
                    # 「/」只拆負責人 (吳副理/李協理)：期限欄的「3/15」是日期，拆開會留下逐字稿裡碰巧有的「3」「15」(S19)
                    parts = [x for x in re.split(r"[、,，/]|與|和" if i == 1 else r"[、,，]|與|和", cols[i]) if x.strip()]
                    kept = [x.strip() for x in parts if _grounded(x, tr, due=i == 2)]
                    cols[i] = "、".join(kept) if kept and len(parts) > 1 else "-"
                line = "| " + " | ".join(cols) + " |"
        out.append(line)
    return _drop_exact_duplicate_rows(_drop_same_task_rows(_drop_ownerless_duplicate_rows(_drop_empty_item_rows("\n".join(out)))))


def _drop_exact_duplicate_rows(md: str) -> str:
    """對照逐字稿後變成一模一樣的待辦列 (兩列負責人、期限都被改成「-」) 只留第一列 (N10 fuzz：原本要再整理一次才去掉，
    做兩次結果不一樣)。"""
    out, seen, section = [], set(), None
    for line in md.splitlines():
        s = line.strip()
        if s.startswith("## "):
            section = s[3:].strip()
        if section == "待辦" and s.startswith("|") and not _is_sep(s):
            key = tuple(c.strip() for c in s.strip("|").split("|"))
            if key in seen:
                continue
            seen.add(key)
        out.append(line)
    return "\n".join(out)


# 事項只有議題名稱或段落名稱、不是動作 (11-05 3 分鐘 e2e：「| 招募方面 | 王經理 | - |」「| 決議 | - | - |」)
_LABEL_ONLY_ITEM_RE = re.compile(r"^(?:決議|待辦(?:事項)?|摘要|總結|[\u4e00-\u9fff]{0,6}方面)$")


def _said_elsewhere(when: str, md: str, row: str) -> bool:
    """期限 (去掉「前／之前」) 在這一列以外的紀要裡也寫到了 (例如決議「下一批3000臺11月5日到貨」)。"""
    w = re.sub(r"(?:之前|以前|前)$", "", re.sub(r"\s", "", when))
    return bool(w) and w in re.sub(r"\s", "", md.replace(row, "", 1))


def _drop_empty_item_rows(md: str) -> str:
    """事項欄是空的、或只有「X方面／決議」這類標籤沒有期限的列拿掉，多出來的空白格去掉
    (11-04 夜間 3 分鐘實錄：「|  | 王經理 | - |  |」)。整張表都拿光時留一列「無」。
    標籤列有期限、但同一負責人另有一列真正的事項、而且這個期限紀要別處也寫了時也拿掉：那個期限是總結裡決議的日期
    (11-05 night8_m10b：「| 康存方面 | 劉課長 | 11月5日 |」，劉課長另有「提出改善報告」、決議寫了「11月5日到貨」；69 份紀要 5 列)。
    期限只出現在這一列時保留，不讓日期從紀要裡消失。"""
    out, section, dropped, kept, last_row = [], None, 0, 0, None
    real_owners, sec = set(), None
    for line in md.splitlines():
        s = line.strip()
        if s.startswith("## "):
            sec = s[3:].strip()
        if sec == "待辦" and s.startswith("|") and not _is_gfm_sep(s):
            c = [x.strip() for x in s.strip("|").split("|")]
            if (len(c) >= 3 and c[0] and c[0] not in _TODO_HEADER_ECHO and not _LABEL_ONLY_ITEM_RE.match(c[0])
                    and c[1] not in _TODO_SKIP):
                real_owners.add(c[1])
    for line in md.splitlines():
        s = line.strip()
        if s.startswith("## "):
            section = s[3:].strip()
        if section == "待辦" and s.startswith("|") and not _is_gfm_sep(s):
            cells = [c.strip() for c in s.strip("|").split("|")]
            if not cells[0] or (len(cells) >= 3 and _LABEL_ONLY_ITEM_RE.match(cells[0])
                                and (cells[2] in _TODO_SKIP or (cells[1] in real_owners and _said_elsewhere(cells[2], md, s)))):
                dropped += 1
                continue
            kept += cells[0] not in _TODO_HEADER_ECHO
            while len(cells) > 3 and not cells[-1]:
                cells.pop()
            line = "| " + " | ".join(cells) + " |"
        if section == "待辦" and s.startswith("|"):
            last_row = len(out)
        out.append(line)
    if dropped and not kept and last_row is not None:
        out.insert(last_row + 1, "| 無 | - | - |")
    return "\n".join(out)


def _drop_ownerless_duplicate_rows(md: str) -> str:
    """同一事項 (去空白後相同) 已有一列寫了負責人時，負責人是「-」的那列拿掉。
    例：模型寫「| 回報星光材料的交期 | 理協理 | 週五 |」，結尾總結補上「李協理」那列，對照逐字稿後前一列的負責人變成「-」。"""
    rows = [l.strip() for l in md.splitlines() if l.strip().startswith("|") and not _is_sep(l)]
    cells = [[c.strip() for c in r.strip("|").split("|")] for r in rows]
    owned = {re.sub(r"\s", "", c[0]) for c in cells if len(c) >= 3 and c[0] != "事項" and c[1] not in _TODO_SKIP}
    drop = {r for r, c in zip(rows, cells) if len(c) >= 3 and c[0] != "事項" and c[1] in _TODO_SKIP
            and re.sub(r"\s", "", c[0]) in owned}
    if not drop:
        return md
    return "\n".join(l for l in md.splitlines() if l.strip() not in drop)

def _drop_same_task_rows(md: str) -> str:
    """同一負責人、同一件事寫了兩列時只留一列 (11-05 離線 3／5 分鐘紀要：每份平均 0.6／0.7 列是重複的)：
    - 一列沒有期限 (結尾總結「待辦事項是劉課長送預算表」)，另一列有期限且事項有兩個以上相連的字相同 → 拿掉沒期限的
      (「| 送預算表 | 劉課長 | - |」與「| 劉課長送預算表 | 劉課長 | 10月7日前 |」)；
    - 期限相同 (不計「前」) 且事項有兩個以上相連的字相同 → 留第一列 (「| 主持面試 | 劉課長 | 8月26日 |」與「| 面試：劉課長主持 | 劉課長 | 8月26日前 |」)。
    比對時事項去掉負責人與常見字。"""
    rows = [l.strip() for l in md.splitlines() if l.strip().startswith("|") and not _is_sep(l)]
    cells = [[c.strip() for c in r.strip("|").split("|")] for r in rows]
    data = [(r, c) for r, c in zip(rows, cells) if len(c) >= 3 and c[0] not in _TODO_HEADER_ECHO and c[0] not in _EMPTY_CELL
            and c[1] not in _TODO_SKIP and _CJK_RE.search(c[0])]      # 英文事項逐字比對沒有意義 (「Test firmware」「Test 100 units」)
    # 英文：同一人一列沒有期限、另一列有期限，且事項有相同字根 (前 4 個字母) 時拿掉沒期限那列
    # (c8cf7b6 en_short：「| owns the testing | Kevin | - |」與「| Run firmware tests on 100 units for 3 days | Kevin | March 15 |」)
    stems = lambda x: {w[:4].lower() for w in re.findall(r"[A-Za-z]{4,}", x)} - {"owns", "will", "with", "from", "that", "this", "send"}
    latin = [(r, c) for r, c in zip(rows, cells) if len(c) >= 3 and c[1] not in _TODO_SKIP and not _CJK_RE.search(c[0])
             and _LATIN_RE.search(c[0]) and c[0] not in _TODO_HEADER_ECHO]
    # 沒期限那列有另一列沒有的數字 (「…trial order of 30 un」與「The fourth topic is the customer order」只共用 orde)：
    # 是不同的事，不刪 (P88 fuzz：數字 30 整列不見)
    nums = lambda x: set(re.findall(r"\d+", x))
    drop_en = {r for r, c in latin if c[2] in _TODO_SKIP
               and any(c2[1] == c[1] and c2[2] not in _TODO_SKIP and stems(c[0]) & stems(c2[0]) and nums(c[0]) <= nums(c2[0])
                       for r2, c2 in latin if r2 != r)}
    # 英文：同一人、同一期限 (「Mar 15」＝「March 15」)、事項字根重疊達較少那列的 3/4 (至少 2 個) → 只留事項最長的一列
    # (12-04 es30 4B：「conduct 10 regression tests o」「conduct 10 regression tests on 100 units」「conduct 10 regression rounds and test」)
    due = lambda x: re.sub(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?", r"\1", x.lower()).replace(" ", "")
    for r, c in latin:
        if r in drop_en or c[2] in _TODO_SKIP:
            continue
        for r2, c2 in latin:
            if r2 == r or r2 in drop_en or c2[1] != c[1] or c2[2] in _TODO_SKIP or due(c2[2]) != due(c[2]):
                continue
            a, b = stems(c[0]), stems(c2[0])
            small = min(len(a), len(b))
            # 數字不同就是不同的兩件事 (P65：「warning lights on line 3」與「… line 5」原本合併成一列)
            na, nb = set(re.findall(r"\d+", c[0])), set(re.findall(r"\d+", c2[0]))
            if na and nb and not (na <= nb or nb <= na):
                continue
            # 只有一個字根、且整個包含在另一列裡也算同一件事 (12-04 es120 30 分：「| respond | John | Wednesday |」與「| respond to Lotus Tech | John | Wednesday |」)
            same = small >= 2 and len(a & b) >= 0.75 * small or len(a) == 1 and a < b
            if same and (len(c[0]), -rows.index(r)) < (len(c2[0]), -rows.index(r2)):
                drop_en.add(r)
                break
    core = lambda c: "".join(ch for ch in re.sub(r"[\s，,。、：:|\-]", "", c[0].replace(c[1], "")) if ch not in _TODO_COMMON_CHARS)
    when = lambda c: re.sub(r"[\s前]", "", c[2])
    from transcript_translate import cn_numerals_to_digits
    # 要刪的那列事項裡有另一列沒有的數字 (國字也算)：是不同的事，不刪 (P89 fuzz：「| 人力的部分要再增加3 | 位工程師 | - |」
    # 被「| 人力的部 | 位工程師 | 週二 |」擠掉、數字 3 不見；「交貨120台樣品」與「交貨3,000台」同期限只因「0台」相連就合併)
    # 「第312個議題」的議題序號不是事實數字，不算
    item_nums = lambda c: set(re.findall(r"\d+", re.sub(r"第\d+個議題", "", cn_numerals_to_digits(c[0]).replace(",", ""))))
    drop = set(drop_en)
    for i, (ri, ci) in enumerate(data):
        for j, (rj, cj) in enumerate(data):
            if i == j or ri in drop or rj in drop or ci[1] != cj[1] or _longest_common_run(core(ci), core(cj)) < 2:
                continue
            if not item_nums(ci) <= item_nums(cj):
                continue
            if ci[2] in _TODO_SKIP and cj[2] not in _TODO_SKIP:
                drop.add(ri)
            elif ci[2] not in _TODO_SKIP and when(ci) == when(cj) and i > j:
                drop.add(ri)
    if not drop:
        return md
    return "\n".join(l for l in md.splitlines() if l.strip() not in drop)


def _is_sep(line: str) -> bool:
    return line.strip().startswith("|") and set(line.strip()) <= set("|-: ")


def _is_gfm_sep(line: str) -> bool:
    """嚴格的表格分隔線 (GFM)：每一格都至少有一個「-」。_is_sep 只看字元集合，「|  | - | - |」(事項空、
    其他欄被清成 -) 也算分隔線；_drop_empty_item_rows 用這個才拿得掉這種列 (S19)。其他地方照舊用 _is_sep。"""
    return _is_sep(line) and all("-" in c for c in line.strip().strip("|").split("|"))


def _fix_table_separators(lines: List[str]) -> List[str]:
    """表頭下一列不是分隔線時補上 (2026-10-29 228 e2e：小模型偶爾漏掉 |---|，待辦表就無法以表格顯示)。"""
    out: List[str] = []
    for i, line in enumerate(lines):
        out.append(line)
        s = line.strip()
        starts_table = s.startswith("|") and not _is_sep(s) and (i == 0 or not lines[i - 1].strip().startswith("|"))
        nxt = lines[i + 1].strip() if i + 1 < len(lines) else ""
        if starts_table and nxt.startswith("|") and not _is_sep(nxt):
            out.append("|" + "---|" * max(1, s.count("|") - 1))
    return out


# 長逐字稿分段 (2026-10-27)：Hailo qwen3:1.7b 單次請求約 1500 字就 "Conversation context is full" (HTTP 500)。
# 即時逐字稿是以「，」串接的單一長段，沒有換行，舊版按 \n\n 切段 → 4328 / 5995 字都只切成 1 段。
# 改為先依句末標點、再依逗號切句，貪婪打包成 <= max_chars 的區塊；單句過長則硬切。
_SENT_END_RE = re.compile(r"(?<=[。！？!?；;\n])")
# 半形「,」「:」夾在兩個數字中間 (6,280、10:30) 不是子句邊界 (2026-11-23：段落邊界切成「…6,」｜「280萬…」，模型兩段各看到半個數字)
_CLAUSE_RE = re.compile(r"(?<=[，、：])|(?<=(?<!\d)[,:])|(?<=[,:])(?!\d)")


def _pieces(text: str, max_chars: int) -> List[str]:
    out: List[str] = []
    for sent in _SENT_END_RE.split(text):
        if not sent.strip():
            continue
        if len(sent) <= max_chars:
            out.append(sent)
            continue
        for clause in _CLAUSE_RE.split(sent):
            while len(clause) > max_chars:
                cut = len(_cut_keep_number(clause, max_chars))   # 硬切不切斷數字
                out.append(clause[:cut])
                clause = clause[cut:]
            if clause.strip():
                out.append(clause)
    return out


# 每段可超出 max_chars 10% (2026-11-13)：段數也以 1.1 × max_chars 計算 (Hailo 約 1500 字才滿，單次紀要本來就收到 1200 字)。
# 舊版以 max_chars 算段數，10 分會議正文 2000–2200 字切成 3 段 × 約 680 字，比 1900 字的多一次 LLM 呼叫。
# 228 A/B (同一份即時稿、各 2–3 次)：10 分 3 份 95–114 s → 76–81 s；30 分 2 份 249–266 s → 206–229 s；召回沒有一次變差。
CHUNK_SLACK = 1.1


def split_transcript(text: str, max_chars: int = 1000) -> List[str]:
    """把逐字稿切成每段 <= max_chars × CHUNK_SLACK 的區塊，盡量切在句子或子句邊界，內容不增不減 (只去頭尾空白)。"""
    text = (text or "").strip()
    if not text:
        return []
    if len(text) <= max_chars:
        return [text]
    limit = int(max_chars * CHUNK_SLACK)
    # 平均分段：先算出需要幾段，再以平均長度為目標切，避免最後剩一小段 (多一次 LLM 呼叫)
    target = len(text) / -(-len(text) // limit)
    pieces = _pieces(text, max_chars)
    chunks: List[str] = []
    cur, i = "", 0
    while i < len(pieces):
        piece = pieces[i]
        # 整句放不下、這段又還沒到平均長度：拆成子句再放 (SenseVoice 稿以句號斷句、句子較長，整句放不下會提早切而多出一段)
        if cur and len(cur) + len(piece) > limit and len(cur) < target:
            sub = [c for c in _CLAUSE_RE.split(piece) if c]
            if len(sub) > 1:
                pieces[i:i + 1] = sub
                continue
        if cur and (len(cur) + len(piece) > limit or len(cur) >= target):
            chunks.append(cur.strip())
            cur = ""
        cur += piece
        i += 1
    if cur.strip():
        chunks.append(cur.strip())
    # 尾段過短 (< 15%) 時併入前一段 (不超過 limit)
    if len(chunks) >= 2 and len(chunks[-1]) < 0.15 * max_chars and len(chunks[-2]) + len(chunks[-1]) <= limit:
        chunks[-2:] = [chunks[-2] + chunks[-1]]
    return [c for c in chunks if c]


def _merge_punct_run(m: "re.Match") -> str:
    # 句末標點優先，其次第一個非空白標點，全是空白才留空白。
    # 舊版留最後一個：SenseVoice 切片以「。」結尾、切片之間補空白，「。 」→「 」，句號全被吃掉 (2026-11-13)
    run = m.group(0)
    for c in run:
        if c in "。！？":
            return c
    for c in run:
        if not c.isspace():
            return c
    return run[-1]


# 12-18 subclaude 複查：負號後面接數字／小數點時不算分隔 (「溫度是 -5度」原本變「溫度是，5度」、「好的, -3%」變「好的，3%」)
_LIVE_SEP_RUN_RE = re.compile(r"(?:[,\s]|-(?!\d|\.\d)){2,}")
# 12-15：法／西／馬來文的逗號旁邊是重音字母或非字母 (「là, c'est」「mondial, ça」「sí, ¿vamos」「10$, on」「ancaman, ...」) 時，
# 原本只認 ASCII 字母數字，被換成全形「，」：錄音中的即時稿 (網頁、即時翻譯的原文) 出現「là，c'est」。
# PC 已存 fr／es／ms e2e 逐字稿模擬：半形逗號 803／593／448 個有 55／38／6 個會被換。紀要前的整理 (_ascii_punct_if_english) 會換回來，
# 定稿本來就是半形。重音字母 (Latin-1／Latin Extended-A/B) 當成拉丁字母；語系明確是這些拉丁文字語系時，一邊是拉丁字母、另一邊不是中日韓字就用半形。
_LATIN_SCRIPT_LANGS = ("fr", "es", "ms", "de", "it", "pt", "id")
# 12-18 P208 B2／B3：英文明確時也照拉丁語系規則 (原本「10%, , then」→「10%，then」、「the year is」＋「2024」補「，」，錄音中預覽看得到)
_LATIN_JOIN_LANGS = _LATIN_SCRIPT_LANGS + ("en",)
_CJK_CHAR_RE = re.compile(r"[　-鿿가-힣＀-￯]")


def _latin_alnum(c: str) -> bool:
    """ASCII 字母數字，或帶重音的拉丁字母 (À–ɏ，不含 × ÷)。"""
    return bool(c) and ((c.isascii() and c.isalnum()) or ("À" <= c <= "ɏ" and c.isalpha()))


def clean_live_segment(text: str, language: str = "") -> str:
    """一個即時切片的辨識結果 → 要接到逐字稿的文字：去亂碼字元、連續的逗號／破折號／空白收成一個、去掉頭尾的標點。
    兩邊都是英文字母或數字時保留英文標點 (「Okay, let's」)；舊版一律換成「，」，英文會議每個逗號都變成「Okay，let's」(2026-11-14)。"""
    t = (text or "").strip().replace("�", "")

    def _sep(m: "re.Match") -> str:
        run = m.group(0)
        before = t[m.start() - 1] if m.start() > 0 else ""
        after = t[m.end()] if m.end() < len(t) else ""
        if after == "-":                             # 負號 (12-18)：看負號後面的數字 (「price, -5」兩邊都算字母數字)
            nxt = t[m.end() + 1:m.end() + 3].lstrip(".")
            after = nxt[:1] if nxt[:1].isdecimal() else after
        if _latin_alnum(before) and _latin_alnum(after):
            return ", " if "," in run else (" - " if "-" in run else " ")
        if language in _LATIN_JOIN_LANGS and (_latin_alnum(before) or _latin_alnum(after)) \
                and not _CJK_CHAR_RE.match(before or "a") and not _CJK_CHAR_RE.match(after or "a"):
            return ", " if "," in run else (" - " if "-" in run else " ")
        lang = script_join_lang(t, language)
        if lang in ("ko", "ar"):
            return ", " if "," in run else " "         # 韓文、阿拉伯文用半形逗號 (「네, 그럼」)
        if lang == "ja":
            return "、"
        return "，"

    t = _LIVE_SEP_RUN_RE.sub(_sep, t)
    # 開頭的標點去掉：日文的連續分隔已換成「、」，也要算 (12-18 P208：「- 今日は」原本留下「、今日は」，接起來變「。、」)
    # 「-」「.」後面接數字時不去 (12-18 subclaude 審：「-5度很冷」原本變「5度很冷」、「.5 percent」變「5 percent」)
    t = re.sub(r"^(?:[\s,，。、]|\.{2,}|-(?!\d|\.\d)|\.(?!\d))+", "", t)      # 連續兩個以上的點 (刪節號) 整段去，「...5 people」不會留下「.5」
    return re.sub(r"[\s\-]+$", "", t)


# 12-14：日文／韓文／阿拉伯文的切片之間原本也補中文的「，」(ko_short 758 字 6 個、ja_short Whisper 674 字 18 個「議題があります，最初の」、
# ar_short 1302 字 24 個「اليوم，لدينا」)。這三種改用自己的寫法：日文「、」(句末形後面「。」)、韓文與阿拉伯文空白。
_JA_SENT_END_TAIL = ("ます", "です", "ました", "でした", "ません", "ください", "ましょう")
_HANGUL_RE = re.compile(r"[가-힣]")
_ARABIC_RE = re.compile(r"[؀-ۿ]")


def script_join_lang(text: str, language: str = "") -> str:
    """切片接縫要用哪一種語言的寫法："ja"／"ko"／"ar"，其他回 "" (照原本的中英規則)。
    語系明確是 ja／ko／ar 就用它；auto (或沒給) 時看文字：有諺文 → ko、有阿拉伯字母 → ar、is_japanese_sentence → ja。"""
    if language in ("ja", "ko", "ar"):
        return language
    if language not in ("", "auto"):
        return ""
    if _HANGUL_RE.search(text or ""):
        return "ko"
    if _ARABIC_RE.search(text or ""):
        return "ar"
    return "ja" if is_japanese_sentence(text or "") else ""


def live_join_sep(prev_chunk: str, cur_chunk: str, language: str = "") -> str:
    """即時切片串接時兩段之間的分隔。前段已有全形句末標點就不再補 (SenseVoice 切片以「。」結尾，舊版補空白，錄音中預覽一路「。 」)；
    兩段都有英文字母時沿用英文規則 (空白或「, 」)；其餘中文段落補「，」。"""
    lang = script_join_lang(prev_chunk + cur_chunk, language)
    if lang in ("ko", "ar"):
        return "" if prev_chunk.endswith((" ", "\n")) else " "
    if lang == "ja":
        if prev_chunk.endswith(("。", "！", "？", "、", "!", "?")):
            return ""
        return "。" if prev_chunk.endswith(_JA_SENT_END_TAIL) else "、"
    if prev_chunk.endswith(("。", "！", "？")):
        return ""
    if language in _LATIN_JOIN_LANGS and prev_chunk and cur_chunk \
            and not _CJK_CHAR_RE.search(prev_chunk) and not _CJK_CHAR_RE.search(cur_chunk):
        # 語系明確是英文／拉丁文字語系、兩段都沒有中日韓字：一律英文規則 (後段只有數字、或開頭是重音字母也用半形)；
        # 後段開頭已經是標點 (「Hello」＋「?」) 不補 (12-18 subclaude 審：原本變「Hello, ?」)
        if cur_chunk[0] in ".,!?;:…" and not (cur_chunk[0] == "." and cur_chunk[1:2].isdigit()):   # 「.5 percent」是小數，照補
            return ""
        return " " if prev_chunk.endswith((".", "!", "?", "…", ";", ":", ",")) else ", "
    is_eng_prev = any(c.isascii() and c.isalpha() for c in prev_chunk)
    is_eng_curr = any(c.isascii() and c.isalpha() for c in cur_chunk)
    if is_eng_prev and is_eng_curr:
        return " " if prev_chunk.endswith((".", "!", "?", "…", ";", ":", ",")) else ", "
    # 前段已經以逗號／頓號／分號／冒號結尾：不再補「，」(2026-11-23：「好的,，」「第一點：，」「3,，500 萬」；
    # 中文「，，」tidy_live_transcript 會合併，半形與「：，」不會，留在紀要用的全文裡)
    if prev_chunk.endswith(("，", "、", "；", "：", ",", ";", ":")):
        return ""
    return " " if prev_chunk.endswith(("!", "?", ".", "…")) else "，"


def tidy_live_transcript(text: str) -> str:
    """即時切片串接成的逐字稿 → 紀要用的全文：去掉亂碼字元、合併連續標點。錄音中預先整理與錄音結束後用同一套，前段才會逐字相同。"""
    t = (text or "").strip().replace("\ufffd", "")
    return re.sub(r"[，、。！？\s]{2,}", _merge_punct_run, t)


_STABLE_CUT_CHARS = "。！？!?；;\n，,、：:"


def take_stable_chunk(text: str, start: int, max_chars: int = 1000, lag: int = 1000) -> Optional[int]:
    """錄音中預先整理 (PI5_SUMMARY_PREMAP)：從 text[start:] 取一段 <= max_chars 的區塊，回傳結束位置。
    後面至少還要有 lag 字才取：最後一段可能是結尾總結 (split_with_recap 要另外切)，標點也可能還會被合併。
    盡量切在句子／子句邊界 (區塊後 40% 內最後一個標點之後)；找不到就硬切。"""
    if len(text) - start < max_chars + lag:
        return None
    window = text[start:start + max_chars]
    # 千分位／時間的「,」「:」不是切點；硬切不切斷數字 (2026-11-23)
    cut = max((i for i, c in enumerate(window) if c in _STABLE_CUT_CHARS and not _inside_number(text, start + i)), default=-1)
    if cut >= int(max_chars * 0.6):
        return start + cut + 1
    return start + len(_cut_keep_number(text[start:], max_chars))


_RECAP_RE = re.compile(r"(最後總結|總結一下|做個總結|做一下總結|總結來說|最後來總結|以下總結"
                       r"|(?i:to wrap up|to sum up|to summari[sz]e|let me summari[sz]e|let'?s recap|to recap|in summary))")


def has_recap_phrase(text: str, start: int = 0) -> bool:
    """text[start:] 有總結用語 (split_with_recap 認的那些)。"""
    return _RECAP_RE.search(text or "", start) is not None


def recap_tail_ratio(full_len: int, rest_len: int, tail_ratio: float = 0.3) -> float:
    """錄音中預先整理過前段、只剩 rest_len 字時，split_with_recap 找總結用語的範圍換算成「整份逐字稿的後 tail_ratio」：
    只看剩下部分的後 30% 時，總結比剩下部分的 30% 長就切不出來 (12-05 離線模擬：總結拉長到約 470–500 字，
    8 場有 5 場沒切出總結；不預先整理時整份的後 30% 都切得出來)。沒有預先整理 (rest_len＝full_len) 照舊。"""
    if rest_len <= 0:
        return tail_ratio
    return min(1.0, tail_ratio * max(full_len, rest_len) / rest_len)


def split_with_recap(text: str, max_chars: int = 1000, tail_ratio: float = 0.3, min_recap: int = 30) -> List[str]:
    """會議常以總結收尾，但總結只是最後一段的一小部分，小模型整理該段時常略過。
    在逐字稿最後 tail_ratio 範圍內找總結用語，找到就把總結切成獨立的最後一段 (長度需在 min_recap..max_chars)。"""
    text = (text or "").strip()
    start = int(len(text) * (1 - tail_ratio))
    m = _RECAP_RE.search(text, start)   # 尾段中第一個總結用語
    if m is not None:
        head, recap = text[:m.start()].strip(), text[m.start():].strip()
        if min_recap <= len(recap) <= max_chars and head:
            return split_transcript(head, max_chars) + [recap]
    return split_transcript(text, max_chars)


def is_recap_chunk(piece: str) -> bool:
    """split_with_recap() 切出的結尾總結段 (以總結用語開頭)。"""
    return bool(_RECAP_RE.match((piece or "").strip()))


# 結尾總結裡的客套話：從子句中「去掉」而不是整句丟掉 (STT 常把「…出稿今天就到這裡」黏成一句，整句丟會連待辦一起丟)
_RECAP_FILLER_SUB = re.compile(r"今天(?:就|先|做)*(?:到|開到)(?:這裡|這邊)?|謝謝(?:大家|各位)?|^(?:好|那|嗯|ok|OK)(?=\s|$)")
_RECAP_INTRO_RE = re.compile(r"(?:我們)?(?:最後)?(?:來)?(?:總結|整理|結論)(?:一下)?")


# 「so」要接逗號或收尾語才是開場填充詞：「So far we have…」「So many customers…」原本被切成「far…」「many…」(P70，P70 之前就有)
_EN_RECAP_FILLER_RE = re.compile(r"^(?:okay|ok|alright|right|so(?=\s*(?:,|$|to\s+(?:wrap|sum|recap)|let|in\s+summary)))?[,\s]*(?:to wrap up|to sum up|to recap|let'?s recap|in summary"
                                 r"|let me summari[sz]e|to summari[sz]e)?[,.:\s]*|(?:that'?s all for today|thank you,? everyone"
                                 r"|thanks,? everyone|thank you all|see you next week)[.!]?", re.I)


def _recap_notes_en(recap: str, max_lines: int = 6, max_len: int = 160, topics=()) -> str:
    """英文的結尾總結：一句一行 (句子本身就是「Topic: we decided…, and John will…」)，去掉開場與道謝。
    topics：正文的議題名稱。STT 沒斷句時 (「training names go to mary by thursday, firmware we decided…, and Kevin owns
    the testing customer order」，78 份英文 e2e 有 6 份) 在「, 議題名稱」前再切開；太長時截在字與字之間，不留半個字。"""
    out = []
    # 多字的議題名稱也認第一個字 (正文「the firmware update for…」，總結只說「firmware」)；要接在逗號後面才切
    names = sorted({x.lower() for t in topics for x in (t, t.split()[0]) if len(x) >= 5}, key=len, reverse=True)
    split_re = re.compile(r",\s+(?=(?:" + "|".join(re.escape(n) for n in names) + r")\b)", re.I) if names else None
    # 句尾黏著下一個議題 (「Kevin owns the testing customer order」)：多字議題名稱、前面不是冠詞或介系詞時切掉
    multi = [n for n in names if " " in n]
    tail_re = re.compile(r"\b(\w+)[\s,]+(?:" + "|".join(re.escape(n) for n in multi) + r")\s*$", re.I) if multi else None
    keep_words = {"the", "a", "an", "on", "for", "to", "of", "with", "about", "our", "this", "that", "new"}
    # 12-02 Whisper-Medium en_short 連逗號都沒有：「Kevin owns the testing customer order we agreed on a 30 unit trial order
    # at the new price, and John will reply to Lotus Tech by Wednesday」→ 多字議題名稱後面接 we／I 的新句子前切開，
    # 一句裡第二個人的交辦 (「, and John will …」) 也切開，不然待辦只抓到 Kevin＋John 的期限，John 那列不見
    topic_we_re = re.compile(r"\s+(?=(?:" + "|".join(re.escape(n) for n in multi) + r")\s+(?:we|i)\b)", re.I) if multi else None
    and_owner_re = re.compile(r",\s+and\s+(?=[A-Z][a-z]+\s+will\b)")   # 只認 will：「…March 15th, and Kevin owns…」維持原本一行
    # 句首是議題名稱、後面接逗號或 we／I：寫成「Firmware: We decided…」(12-04 .228 en_short 決議段補的是「firmware, We decided…」
    # 「customer order we agreed on…」)；句首多出的連接詞 (STT 在「and」前斷句：「and Kevin owns the testing」) 拿掉
    label_re = re.compile(r"^(" + "|".join(re.escape(n) for n in names) + r")(?:\s*,\s*|\s+(?=(?:we|i)\b))", re.I) if names else None
    for sent in re.split(r"(?<=[.!?;])\s+", recap or ""):
        pieces = split_re.split(sent) if split_re and len(sent) > 60 else [sent]
        if topic_we_re:
            pieces = [q for p in pieces for q in topic_we_re.split(p)]
        pieces = [q for p in pieces for q in and_owner_re.split(p)]
        for piece in pieces:
            t = _EN_RECAP_FILLER_RE.sub("", piece.strip()).strip(" .,")
            if tail_re:
                t = tail_re.sub(lambda m: m.group(0) if m.group(1).lower() in keep_words else m.group(1), t).strip(" ,")
            # so／then 只在是連接詞時拿 (後面接逗號、大寫字或 we／I)：「So far we have…」「So many…」「Then the budget…」照留 (P70)
            t = re.sub(r"^(?:and|but)\s+|^(?:so|then)(?:\s*,\s*|\s+(?=(?-i:[A-Z])|(?:we|i)\b))", "", t, flags=re.I)
            if label_re and (lm := label_re.match(t)) and len(t) > lm.end() + 8:
                t = lm.group(1)[:1].upper() + lm.group(1)[1:] + ": " + t[lm.end():]
            if len(t) > max_len:
                t = t[:max_len].rsplit(" ", 1)[0].rstrip(" ,")
            if len(t) >= 8:
                out.append("- " + t)
    return "\n".join(out[:max_lines])


# 結尾總結常見的議題名稱 (講稿與真實會議的週會常用語)；STT 漏了逗號時用來找出下一個議題從哪裡開始
_RECAP_TOPICS = ("教育訓練", "行銷活動", "倉儲管理", "客戶訂單", "品質異常", "供應商", "新系統", "訓練", "工安", "公安", "展覽",
                 "預算", "招募", "品質", "訂單", "庫存", "出差", "韌體", "上線", "倉儲", "行銷", "採購", "客訴", "研發", "人事")


def _split_topic_start(clause: str) -> List[str]:
    """「待辦事項是黃專員週三回報宏宇科技的交期展覽方面」：STT 沒在下一個議題前斷句，「X方面」黏在上一句後面。
    從「方面」往前找議題名稱 (已知議題名或前一個英文碎片的邊界)，拆成兩句；「方面」在句首附近時不動。"""
    i = clause.find("方面")
    if i <= 6:
        return [clause]
    head = clause[:i]
    for t in _RECAP_TOPICS:
        if head.endswith(t):
            cut = i - len(t)
            break
    else:
        m = re.search(r"[A-Za-z\s\-]+([\u4e00-\u9fff]{2,4})$", head)
        if not m:
            return [clause]
        cut = i - len(m.group(1))
    before, after = clause[:cut].rstrip(" ,，-"), clause[cut:]
    return [before, after] if len(before) >= 3 else [clause]


def _move_trailing_topic(clauses: List[str]) -> List[str]:
    """「待辦事項是李協理安排回歸測試庫存」＋下一句「決議是下一批…」：STT 漏了「方面」(12-02 Whisper-Medium 10 分)，
    下一個議題名稱黏在上一句尾巴、待辦變成「安排回歸測試庫存」。上一句以已知議題名稱結尾、下一句以「決議」開頭時，
    把議題名稱移到下一句前面 (補成「庫存方面」)。"""
    out = list(clauses)
    for i in range(len(out) - 1):
        if not re.match(r"決議\s*(?:是|為)", out[i + 1]):
            continue
        for t in _RECAP_TOPICS:
            if out[i].endswith(t) and len(out[i]) > len(t) + 2:
                out[i] = out[i][:-len(t)].rstrip(" ,，")
                out[i + 1] = f"{t}方面，{out[i + 1]}"
                break
    return out


def recap_notes(recap: str, max_lines: int = 6, max_len: int = 50) -> str:
    """長會議的結尾總結改用逐字稿原句：依逗號／句號切成子句，去掉客套話；遇到「X方面」就換行 (一行一個議題)，
    同一議題內再依序打包成 <= max_len 字的條列。

    2026-10-30 228 離線 A/B (13 份 10／15／30 分鐘長逐字稿，`stage/exp_recap.py`、`recap_label_eval.py`)：口頭總結本身已是
    「X 方面，決議是…，待辦事項是某人在某日前…」，交給 qwen3:1.7b 再改寫、每行又截在 40 字時，負責人與期限常被丟掉；
    改用原句後回顧事實 (逐字稿內) 0.61 → 0.81、事實保留 0.176 → 0.230，且少一次 LLM 呼叫。
    依「方面」分行比單純依長度打包，議題覆蓋 0.815 → 0.831、事實保留 0.223 → 0.230。
    英文總結 (2026-11-03 起紀要跟著逐字稿語言) 改由 _recap_notes_en() 一句一行。
    """
    if detect_language(recap) == "en":
        return _recap_notes_en(recap, max_lines)
    clauses = [c.strip() for c in _ZH_RECAP_SPLIT_RE.split(recap or "") if c.strip()]
    if clauses:   # 「最後總結一下任體方面」：去掉黏在第一個子句前面的總結用語
        clauses[0] = re.sub(r"^.*?(?:最後總結一下|總結一下|最後總結|做個總結|做一下總結)", "", clauses[0]).strip() or clauses[0]
    clauses = [_RECAP_FILLER_SUB.sub("", c).strip() for c in clauses]
    clauses = [c for c in clauses if len(c) >= 3 and not _RECAP_INTRO_RE.fullmatch(c)]
    clauses = [x for c in clauses for x in _split_topic_start(c)]
    clauses = _move_trailing_topic(clauses)
    groups: List[List[str]] = []
    for c in clauses:
        # 「X方面」開新的一行；議題名稱被 STT 聽丟時，同一行出現第二個「決議是」也另起一行
        # (11-03 夜間 120 分鐘：「決議是七月四日…待辦事項，是蔡組長…，決議是3月19日完成報到」)
        second_decision = groups and re.match(r"決議\s*(?:是|為)", c) and any("決議" in x for x in groups[-1])
        if "方面" in c or not groups or second_decision:
            groups.append([c])
        else:
            groups[-1].append(c)
    lines: List[str] = []
    for g in groups:
        if len(g) == 1 and re.fullmatch(r".{0,6}方面", g[0]):
            continue        # 只剩「依應商方面」：後面的內容 STT 沒聽出來，單獨一行沒有資訊 (11-02 喇叭 30 分鐘)
        cur = ""
        for c in g:
            if cur and len(cur) + 1 + len(c) > max_len:
                lines.append(cur)
                cur = c
            else:
                cur = f"{cur}，{c}" if cur else c
        if cur:
            lines.append(cur)
    return "\n".join("- " + _cut_keep_number(l, max_len) for l in lines[:max_lines])


_BULLET_RE = re.compile(r"^\s*(?:[-*•]|\d+[\.、)])\s*")
# 小模型常自行加上與議題無關的行 (「會議日期：7.25」「出席：…」)，會佔掉每段的條數名額
_META_RE = re.compile(r"^(?:會議)?(?:日期|時間|地點|出席|與會|主持|記錄|主題)\s*[：:]")
_CUT_AT = "，。；、,;）)"


# 只有標籤、內容空白的重點（「- 新興技術應用：-」「- 中小企業AI轉型：」）：11-16 podcast 最後一段 4 條全是這樣
# （提示詞要「事項與負責人」，模型寫成「事項：負責人」，沒有負責人就寫 -），又因為最後一段優先，擠掉前面各段的重點。
# 11-17 podcast 第五、七次 CPU 那段還有「- 預算：未提及具体预算」「- 客戶訂單：無相關議題。」：內容只是「沒有」的也算空白。
# 「無」「不明」只在單獨出現時算（「- 決議：無異議通過」「- 預算：無人機採購」是內容）。
# 11-17 podcast 第九次：「- 客戶訂單：沒有具體訂單內容」「- 客戶回饋：沒有具體客戶回饋内容」同理。
_EMPTY_NOTE_RE = re.compile(r"[：:]\s*(?:-|—|N/?A|None|(?:無相關|沒有相關|未提及|無提及|沒有具體|無具體|沒有提到)[^，,。；;]{0,8}[。.]?"
                            r"|(?:無|不明)[。.]?)?\s*$", re.IGNORECASE)
# 照抄逐字稿的口語殘句（「- 教育訓練：溫度啊、關管啊啊這些部分。」11-17 podcast 第七次 CPU 那段，被挑進摘要）：模型寫的重點不會有兩個以上語助詞。
# 11-16～17 的 9 份逐段重點（測資 4＋podcast 5，共 468 條）只有這 1 條有 ≥ 2 個。LLM 失敗時的原文備援 (keep_transcript=True) 不檢查。
_FILLER_RE = re.compile(r"[啊呃嗯哎欸喔哦]")
# 12-01 Qwen3-4B 30 分長會議：提示詞「每行以『- 議題名稱：』開頭」被照字面寫成「- 議題名稱：客訴處理」×4 (只有議題、沒有內容)。
# 拿掉字面的「議題名稱：」後只剩議題名稱 (< 6 字) 就照舊不收。
# 12-02 B 30 分 4B 寫成「- 譭題名稱：行銷活動」(錯一個字)：「?題名稱」都算
_LITERAL_TOPIC_RE = re.compile(r"^(?:議題|[一-鿿]?題名稱)\s*[：:]\s*")
# 重點寫「億」、這段逐字稿卻沒有「億」也沒有上億的數字：編出來的金額 (12-01 CPU qwen2.5:3b 30 分「萬市活動：45 萬 - 客戶訂單：200 億 -
# 教育訓練：20 人 - 公安：」，逐字稿講的是「兩百台」；11-20 另有兩場同一句)。只查「億」：逐字稿的國字數字讀不全
# (「三千五」→3005、「一千兩百」「九成五」讀不到)，逐一比數值會把模型換寫法的正確重點刪掉。
# (試過把「 - 」接起來的多條拆開各自檢查：71 場回歸分數不變，但拆出的「萬展覽：45 萬」擠掉別段有用的條目，不採用)
_YI_RE = re.compile(r"[億亿]")


def _ungrounded(t: str, source: Optional[str]) -> bool:
    if not source or not _YI_RE.search(t) or _YI_RE.search(source):
        return False
    import transcript_translate as tt     # 延後載入：transcript_translate 也會載入本模組
    return not any(isinstance(v, (int, float)) and v >= 1e8 for v in tt.number_values(tt.prepare_source(source, "en")))


# 12-02 Qwen3-4B 30 分：提示詞「寫出負責人與期限」被寫成獨立的屬性行「- 良率：95%／- 負責人：黃專員／- 期限：週三前回報」，
# 沒有議題名稱；組紀要時每段先挑第一條，摘要就出現「- 良率：95%」。屬性行併進同段前一條；前面沒有條目就連續幾行併成一條。
# (已存 74 份長會議逐段重點：1.7B 只有 4 份共 5 行，4B 這一場 7 行)
_ATTR_NOTE_RE = re.compile(r"^(負責人|期限|時間|日期|金額|良率|數量|人數)\s*[：:]\s*(\S.*)$")


def _merge_attribute_notes(lines: List[str]) -> List[str]:
    out: List[str] = []
    attr_last = False     # out[-1] 是屬性行併成的：後面的屬性行一律接上
    for line in lines:
        m = _ATTR_NOTE_RE.match(_BULLET_RE.sub("", line).strip())
        if not m:
            out.append(line)
            attr_last = False
            continue
        value = m.group(2).strip().rstrip("。.")
        piece = value if m.group(1) in ("期限", "時間", "日期") else m.group(1) + value
        prev = _BULLET_RE.sub("", out[-1]).strip() if out else ""
        # 模型寫的前一條太短會被 compact_notes 丟掉 (< 6 字，12-02 B 30 分「萬：8」併進後變「萬：8，3月19日，負責人報告」留下來)：不併進去
        if (attr_last or len(prev) >= 6) and prev and not prev.startswith(("#", "|")):
            out[-1] = out[-1].rstrip().rstrip("。.") + "，" + piece
        else:
            out.append("- " + piece)
            attr_last = True
    return out


_ECHO_SPLIT_RE = re.compile(r"\s*[:：]\s*")


def _drop_echoed_topic(t: str) -> str:
    """「議題：內容」的內容跟議題一字不差 (不計大小寫、空白、標點) 時只留一份。
    2026-11-19 外語 6 分 e2e (德文，英文逐段提示詞改成「topic name, a colon, then what was said」)：
    SenseVoice 亂碼那幾片寫成「- Kaffee-tee: Kaffee-tee.」「- Limo and tudo: Limo and tudo.」。"""
    parts = _ECHO_SPLIT_RE.split(t, maxsplit=1)
    if len(parts) == 2:
        key = lambda x: re.sub(r"[\W_]+", "", x).lower()
        if key(parts[0]) and key(parts[0]) == key(parts[1]):
            return parts[0].strip()
    return t


# 子句分隔：「,」「.」「:」夾在兩個數字中間 (3,500、1.5、10:30) 是數字的一部分，不切 (2026-11-23：「order 3,500 units」→「order 3」)
_EN_CLAUSE_SPLIT_RE = re.compile(r";|(?<!\d)[,.]|[,.](?!\d)")
_EN_CLAUSE_SPLIT_COLON_RE = re.compile(r";|(?<!\d)[:,.]|[:,.](?!\d)")
_ZH_RECAP_SPLIT_RE = re.compile(r"[，。；;！!？?\n]|(?<!\d),|,(?!\d)")


def _inside_number(t: str, i: int) -> bool:
    """t[i] 是夾在兩個數字中間的「,」「.」「:」（千分位、小數點、時間 10:30）。"""
    return t[i] in ",.:" and 0 < i < len(t) - 1 and t[i - 1].isdigit() and t[i + 1].isdigit()


def _cut_keep_number(t: str, n: int) -> str:
    """截到 n 字，但不切斷數字 (含小數點、千分位)：截點在數字中間就退到那串數字之前；整條都是數字時照舊硬切。
    同 _cut_item 的做法 (待辦事項「…拿到5」)。"""
    if len(t) <= n:
        return t
    left_in = t[n - 1].isdigit() or _inside_number(t, n - 1)
    right_in = t[n].isdigit() or _inside_number(t, n)
    if not (left_in and right_in):
        return t[:n]
    return re.sub(r"\d[\d,.:]*$", "", t[:n]) or t[:n]


def _is_note_cut(t: str, i: int) -> bool:
    """compact_notes 可以切的位置：_CUT_AT 標點，或英文句點 (後面接空白；12-03 外語紀要「…by 15 Aug. David responsibl」
    英文重點沒有全形標點可切，硬切在單字中間)。數字中間的「,」「.」不算。"""
    return (t[i] in _CUT_AT or (t[i] == "." and t[i + 1:i + 2] == " " and not _en_abbr_dot(t, i))) and not _inside_number(t, i)


# 縮寫後的句點不是句子結尾 (P65：「for Mr. Lin and Ms. Wu at 450,000」切成「…Mr. Lin and Ms」、「ships Aug. 15」切掉日期)。
# 稱謂、e.g.／i.e. 一律不切；月份、No.、vs. 後面接數字才不切 (「…refresher by 15 Aug. David responsible.」的 Aug. 是句尾)
_EN_TITLE_ABBR_RE = re.compile(r"(?<![A-Za-z])(?:Mr|Mrs|Ms|Dr|Prof|St|e\.g|i\.e)$", re.I)
_EN_NUM_ABBR_RE = re.compile(r"(?<![A-Za-z])(?:No|vs|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)$", re.I)


def _en_abbr_dot(t: str, i: int) -> bool:
    head = t[:i]
    return bool(_EN_TITLE_ABBR_RE.search(head) or (_EN_NUM_ABBR_RE.search(head) and t[i + 2:i + 3].isdigit()))


def _cut_keep_word(t: str, n: int) -> str:
    """同 _cut_keep_number；截點在英文單字中間 (前後都是英文字母) 時退到前一個空白 (空白要在後半段，不然照舊硬切)。"""
    s = _cut_keep_number(t, n)
    if len(s) < len(t) and s[-1:].isascii() and s[-1:].isalpha() and t[len(s)].isascii() and t[len(s)].isalpha():
        k = s.rfind(" ")
        if k >= n // 2:
            return s[:k]
    return s


def compact_notes(text: str, max_lines: int = 4, max_len: int = 40, keep_transcript: bool = False,
                  source: Optional[str] = None) -> str:
    """map 階段輸出的確定性收斂：小模型常不守行數/字數規則，且 num_predict 用盡時會留下半句。
    保留前 max_lines 條、每條 <= max_len 字 (盡量切在標點)，去掉亂碼殘句與重複，統一為「- 」條列。
    這讓 reduce 的輸入與 (照抄時的) 輸出長度都有上限，紀要不會在待辦表中途被截斷。
    source：這段逐字稿；給了就拿掉逐字稿沒講到的「億」(_ungrounded)。"""
    out, seen = [], set()
    for line in _merge_attribute_notes((text or "").splitlines()):
        t = _LITERAL_TOPIC_RE.sub("", _BULLET_RE.sub("", line).strip().replace("\ufffd", ""))
        if t.startswith("#") or t.startswith("|") or len(t) < 6 or _META_RE.match(t) or _EN_META_RE.match(t) or _EMPTY_NOTE_RE.search(t):
            continue
        if not keep_transcript and _ungrounded(t, source):
            continue
        if not keep_transcript and len(_FILLER_RE.findall(t)) >= 2:
            continue
        t = _drop_echoed_topic(t)
        if len(t) > max_len:
            # 千分位「3,500」的逗號不是切點；硬切不切斷數字 (2026-11-23：「…1500萬元」截成「…15」、「3,500台」截成「3」)
            cut = max((i for i in range(min(max_len, len(t))) if _is_note_cut(t, i)), default=-1)
            t = t[:cut] if cut >= max_len // 2 else _cut_keep_word(t, max_len)
            t = t.rstrip("，、,;； ")
        if t in seen:
            continue
        seen.add(t)
        out.append("- " + t)
        if len(out) >= max_lines:
            break
    return "\n".join(out)


def map_notes_complete(text: str, max_lines: int = 4, max_len: int = 40) -> bool:
    """串流 map 的提早停止條件：compact_notes() 會留下的 max_lines 條都已經寫完 (後面再生成也不會改變結果)。
    第 max_lines 條要嘛已換行，要嘛已超過 max_len 字 (之後會被截在前 max_len 字內)。
    2026-11-01 228 15 段 A/B：每段 40.1 → 32.2 s，保留事實 31.8 → 34.2 (非串流自己重跑一次是 32.3)。"""
    text = text or ""
    head = text[:text.rfind("\n") + 1]
    if len(compact_notes(head, max_lines, max_len).splitlines()) >= max_lines:
        return True
    tail = _BULLET_RE.sub("", text[len(head):]).strip()
    return len(tail) > max_len and len(compact_notes(text, max_lines, max_len).splitlines()) >= max_lines


_MIN_HEAD_DEC_RE = re.compile(r"^[ \t]*#{1,3}[ \t]*(決議|Decisions?)", re.M | re.I)
_MIN_HEAD_SUM_RE = re.compile(r"^[ \t]*#{1,3}[ \t]*(摘要|Summary)", re.M | re.I)
_MIN_HEAD_TODO_RE = re.compile(r"^[ \t]*#{1,3}[ \t]*(待辦|Action)", re.M | re.I)
_MIN_EXTRA_RE = re.compile(r"^[ \t]*(-{3,}|\*\*|#{1,3}[ \t])", re.M)
_MIN_BULLET_RE = re.compile(r"^[ \t]*[-*][ \t]+\S", re.M)


def minutes_extra_start(text: str) -> Optional[int]:
    """單次紀要串流：摘要、待辦、決議三段都寫了 (依序)、決議至少一條之後，模型又開新的區塊 (---、**粗體標題**、## 標題)
    時回傳該區塊的起點，否則 None。這些多寫的內容 (例如「---\\n**Recap:**」把前面再抄一遍) 會被 clean_summary_markdown 丟掉，
    可以停止生成。2026-11-14 228：21 份單次紀要原文有 2 份 (都是英文) 這樣多寫，en_long 一份寫滿 600 tokens、130 s。"""
    text = text or ""
    m = _MIN_HEAD_DEC_RE.search(text)
    if not m or not _MIN_HEAD_SUM_RE.search(text, 0, m.start()) or not _MIN_HEAD_TODO_RE.search(text, 0, m.start()):
        return None
    b = _MIN_BULLET_RE.search(text, m.end())
    if not b:
        return None
    e = _MIN_EXTRA_RE.search(text, b.end())
    return e.start() if e else None


_GEN_LOOP_RE = re.compile(r"(.{2,40}?)\1{9,}", re.S)


def generation_loop_start(text: str, tail: int = 600) -> Optional[int]:
    """模型陷入重複迴圈 (同一段 2–40 字連續 10 次以上) 時回傳迴圈的起點 (保留第一次)，否則 None。只看最後 tail 字。
    2026-11-19 越南文 6 分紀要：「Key Participants: Hà, Hà, Hà…」寫滿 600 tokens、138 s，待辦與決議都沒產生。"""
    text = text or ""
    off = max(0, len(text) - tail)
    for m in _GEN_LOOP_RE.finditer(text, off):
        if any(ch.isalnum() for ch in m.group(1)):   # 「------」「| - |」這種純符號重複不算
            return m.start() + len(m.group(1))
    return None


LINE_REPEAT_MIN_CHARS = 20   # 短行 (「- 無」「| 確認 | - | - |」) 重複是正常的
LINE_REPEAT_RUN = 3          # 連續幾行都是前面寫過的一模一樣的行，才算整塊照抄


def line_repeat_start(text: str) -> Optional[int]:
    """模型把前面寫過的條列整塊再抄一遍：連續 LINE_REPEAT_RUN 行 (每行至少 LINE_REPEAT_MIN_CHARS 字) 都和前面某行一模一樣時，
    回傳這串的行首。11-22 W27 英文 en_long：「## Decisions」底下把摘要條列整份重抄、再重複，寫到 600 tokens、紀要 134 s
    (同份逐字稿平常 68 s)。偶爾一行重複 (摘要與決議寫同一件事) 不算。內容第一遍已寫完，呼叫端直接截斷停止，不用重寫。"""
    seen: set = set()
    pos, run_start, run = 0, 0, 0
    for line in (text or "").split("\n")[:-1]:   # 最後一行可能還沒寫完
        key = re.sub(r"\s+", " ", line).strip()
        if len(key) >= LINE_REPEAT_MIN_CHARS and key in seen:
            if run == 0:
                run_start = pos
            run += 1
            if run >= LINE_REPEAT_RUN:
                return run_start
        elif key:
            run = 0
        if len(key) >= LINE_REPEAT_MIN_CHARS:
            seen.add(key)
        pos += len(line) + 1
    return None


SECTION_MISSING_NOTE = "（模型輸出長度不足，此段未產生，請參考逐字稿）"
_SECTION_PLACEHOLDERS = frozenset({"- 無", "- None", "- 无", f"- {SECTION_MISSING_NOTE}"})

# 逐字稿中明講的「決議是…」(STT 端 fix_meeting_terms 已把 決意/捷一… 改回「決議」)。
# 只取到下一個標點或「待辦」為止，30 字內沒有斷點的長串不取 (多半是 STT 連成一片的錯字)。
_SPOKEN_DECISION_RE = re.compile(r"決議(?:是|為|：|:)\s*([^，,。；;！!？?\n]{2,30}?)\s*(?=待辦|[，,。；;！!？?\n]|$)")


def fill_decisions_from_transcript(md: str, transcript: str, max_items: int = 3) -> str:
    """紀要的「決議」段是空的 (無／未產生) 但逐字稿明講了「決議是…」時，直接用逐字稿原句補上。

    2026-10-30 228：60 份實錄與 e2e 紀要有 24 份決議段是空的，其中 21 份逐字稿裡就有「決議是…」。
    qwen3:1.7b 常把決議寫進摘要或漏掉；原句出自逐字稿，不會捏造。決議段已有內容時不動。
    """
    if not md or not transcript:
        return md
    orig = md
    if re.search(r"^## 決議[ \t]*\Z", md, re.M):
        md += "\n"                     # 2026-10-31 e2e：模型輸出以「## 決議」結尾、後面沒有換行也沒有條目
    m = re.search(r"(^## 決議[ \t]*\n)(.*?)(?=^## |\Z)", md, re.S | re.M)
    if not m:
        return orig
    items = [l.strip()[2:].strip() for l in m.group(2).splitlines() if l.strip().startswith("- ")]
    if any(x and x not in ("無", SECTION_MISSING_NOTE) for x in items):
        return orig
    # 已經以同一句條列在其他段落的不再重複 (e2e 門檻 duplicate_lines = 0)
    existing = {re.sub(r"\s+", "", l.strip()[2:]) for l in md.splitlines() if l.strip().startswith("- ")}
    found: List[str] = []
    for d in _SPOKEN_DECISION_RE.findall(transcript):
        d = d.strip()
        if d and d not in found and re.sub(r"\s+", "", d) not in existing:
            found.append(d)
    if not found:
        return orig                    # 沒補任何東西：原樣回傳 (P100：上面為了比對補的換行不留)
    body = "\n".join(f"- {d}" for d in found[:max_items])
    rest = md[m.end():]
    return md[:m.start(2)] + body + ("\n\n" + rest if rest else "")


_SECTION_ORDER = ("摘要", "待辦", "決議")


def _reorder_sections(lines: List[str]) -> List[str]:
    """三段順序固定為摘要、待辦、決議 (10-31 228 322 份紀要中 21 份把「## 決議」寫在「## 待辦」前面)。
    只在三段各出現一次時才調整，其他段落位置不動。"""
    blocks: List[List[str]] = [[]]
    for line in lines:
        if line.startswith("## "):
            blocks.append([])
        blocks[-1].append(line)
    titles = [b[0][3:].strip() if b and b[0].startswith("## ") else None for b in blocks]
    slots = [i for i, t in enumerate(titles) if t in _SECTION_ORDER]
    if sorted(titles[i] for i in slots) != sorted(_SECTION_ORDER):
        return lines
    by_title = {titles[i]: blocks[i] for i in slots}
    for i, t in zip(slots, _SECTION_ORDER):
        blk = by_title[t]
        blocks[i] = blk if blk[-1].strip() == "" or i == slots[-1] else blk + [""]
    return [l for b in blocks for l in b]


def _pad_todo_rows(lines: List[str], empty_row: str = "| 無 | - | - |") -> List[str]:
    """待辦表格列的格數少於表頭時補「-」(例：模型寫到「| 出差報告 |」就停，10-31 5 分鐘 e2e)。
    表格只有表頭沒有資料列時補一列「| 無 | - | - |」(11-01 5 分鐘 e2e：模型只印了 20 多列空白列，清掉後表格是空的)。
    分隔線被截斷 (「| 事項 | 負責人 | 時間 |」後面只有「|---」，11-04 夜間 3 分鐘實錄) 時連分隔線一起補，
    否則後面補進來的列不會顯示成表格。"""
    out, section, width, rows, sep_at, head_at = [], None, 0, 0, None, None

    def close_table():
        if section == "待辦" and width and not rows:
            if sep_at is not None:
                out.insert(sep_at + 1, empty_row)
            elif head_at is not None and out[head_at].strip().strip("|").split("|")[0].strip() not in ("無", SECTION_MISSING_NOTE):
                out[head_at + 1:head_at + 1] = ["|" + "---|" * width, empty_row]

    for line in lines:
        s = line.strip()
        if s.startswith("## "):
            close_table()
            section, width, rows, sep_at, head_at = s[3:].strip(), 0, 0, None, None
        if section == "待辦" and s.startswith("|") and s.endswith("|"):
            if _is_sep(s):
                sep_at = len(out)
            else:
                cells = s.count("|") - 1
                if not width:
                    width, head_at = cells, len(out)
                else:
                    rows += 1
                    if cells < width:
                        line = s + " - |" * (width - cells)
        out.append(line)
    close_table()
    return out


def _merge_duplicate_sections(lines: List[str]) -> List[str]:
    """同一個段落標題出現兩次時 (11-02 5 分鐘 e2e：「## 決議」寫了兩次、沒有「## 待辦」)，第二段的內容併到第一段後面。"""
    blocks: List[List[str]] = [[]]
    for line in lines:
        if line.strip().startswith("## "):
            blocks.append([])
        blocks[-1].append(line)
    out_blocks: List[List[str]] = []
    first: Dict[str, List[str]] = {}
    for b in blocks:
        title = b[0].strip()[3:].strip() if b and b[0].strip().startswith("## ") else None
        if title in _SECTION_ORDER and title in first:
            body = [l for l in b[1:] if l.strip()]
            dst = first[title]
            while dst and not dst[-1].strip():
                dst.pop()
            dst.extend(body + [""])
            continue
        if title in _SECTION_ORDER:
            first[title] = b
        out_blocks.append(b)
    return [l for b in out_blocks for l in b]


def _todo_table_from_bullets(lines: List[str]) -> List[str]:
    """模型沒寫「## 待辦」，但別段的條目裡有負責人與期限 (「- 待辦：劉課長主持面試，週一前回報」) 時，
    用這些條目組出待辦表，而不是標示「未產生」；以「待辦」開頭的條目移進表格後就不再留在原段。
    負責人與時間之後仍會由 ground_todo_table() 對照逐字稿。"""
    rows, keep = [], []
    for line in lines:
        t = line.strip()
        got = _todo_parts(t[2:].strip()) if t.startswith("- ") else None
        if got:
            row = f"| {got[0]} | {got[1]} | {got[2].replace(' ', '')} |"
            if row not in rows:
                rows.append(row)
            if _TODO_LEAD_RE.match(t[2:].strip()):
                continue
        keep.append(line)
    if not rows:
        return lines
    while keep and not keep[-1].strip():
        keep.pop()
    return keep + ["", "## 待辦", "| 事項 | 負責人 | 時間 |", "|---|---|---|"] + rows[:6]


_TODO_LEAD_RE = re.compile(r"^待辦(?:事項)?\s*(?:是|為|：|:)")


def ensure_sections(md: str) -> str:
    """紀要被 num_predict 截斷時，補上缺少的段落標題並明確標示未產生 (不捏造內容)；
    最後一列若是被截斷的半行表格也一併移除。三段順序調成摘要、待辦、決議，待辦表格太短的列補「-」。"""
    lines = (md or "").rstrip().splitlines()
    todo_cut = False      # 待辦表寫到半行就被截斷：表格若因此變空，標示「未產生」而不是「無」
    if lines and lines[-1].lstrip().startswith("|") and not lines[-1].rstrip().endswith("|"):
        lines.pop()
        heads = [l.strip()[3:].strip() for l in lines if l.strip().startswith("## ")]
        todo_cut = bool(heads) and heads[-1] == "待辦"
    if lines and lines[-1].strip() in ("##", "#"):
        lines.pop()
    lines = _merge_duplicate_sections(lines)
    if not any(l.strip() == "## 待辦" for l in lines):
        lines = _todo_table_from_bullets(lines)
    text = "\n".join(lines).rstrip()
    for sec in ("## 摘要", "## 待辦", "## 決議"):
        if sec not in text:
            text += f"\n\n{sec}\n- {SECTION_MISSING_NOTE}"
    # 補上的缺段也要排回原位 (10-31 3 分鐘 e2e：模型先寫決議、待辦被截斷，補上的「## 待辦」原本會落在最後)
    empty_row = f"| {SECTION_MISSING_NOTE} | - | - |" if todo_cut else "| 無 | - | - |"
    return "\n".join(_fill_empty_sections(_pad_todo_rows(_reorder_sections(text.strip().splitlines()), empty_row), empty_row)).strip()


def _fill_empty_sections(lines: List[str], empty_row: str) -> List[str]:
    """段落標題在、內容卻是空的 (11-04 3 分鐘 e2e：模型寫了「## 待辦」就直接接「## 決議」)：待辦補一個只有「無」的表格，
    其他段補「- 無」。待辦表在才能讓後面 merge_recap_into_minutes() 把結尾總結的待辦補進去。"""
    out: List[str] = []
    i = 0
    while i < len(lines):
        out.append(lines[i])
        s = lines[i].strip()
        if s.startswith("## "):
            j = i + 1
            while j < len(lines) and not lines[j].strip():
                j += 1
            if j >= len(lines) or lines[j].strip().startswith("## "):
                out += (["| 事項 | 負責人 | 時間 |", "|---|---|---|", empty_row] if s == "## 待辦" else ["- 無"])
        i += 1
    return out


# 長會議紀要組裝 (2026-10-27)：qwen3:1.7b 無法跨 20+ 條重點做歸納 (實測會照抄、待辦表留空、決議擠掉)，
# 因此 map 之後不再交給 LLM reduce，而是以程式從各段重點組出三段式紀要：內容全部來自 LLM 的分段重點，不捏造。
# 姓名部分排除數量詞與動詞 (避免「增加三位工程師」「需楊工程師」被當成負責人)
# 「是」也排除：結尾總結「待辦事項是林主任…」的「項是林主任」不能整串當成負責人 (10-31 10 分鐘 e2e)
# 負責人名字的字：排除常接在名字前面的字。「市／示／事／像／象」是 STT 把「事項是」聽壞的殘渣
# (11-03 夜間 10 分鐘實錄：「待會兒時向市李協理安排」→ 負責人寫成「向市李協理」)，不會是名字的第一個字。
_NAME_CHAR = r"(?:(?![需請加由交給與和的位名個人是一二三四五六七八九十兩市示事像象])[\u4e00-\u9fff])"
_OWNER_RE = re.compile(r"(?:負責人(?:是|為)?\s*)?(" + _NAME_CHAR + r"{1,3}(?:經理|副理|協理|主任|專員|工程師|公程師|處長|課長|組長|主管|老師))")
# 「今天」只有當期限用才算 (今天下班前、今天內)；「今天的週會」「今天有幾個議題」「今天這到 (今天就到這裡)」不是期限
# (11-03 夜間 3 分鐘實錄：「待辦事項是王經理主持面試今天這到」的時間被填成「今天」)。
# 「上週三樓產線發生事故」的「週三」是過去，不是期限 (11-04：129 份紀要的待辦表 341 列中 8 列「公安：上週三事故 | 許經理 | 週三」)
# STT 偶爾把日期寫成國字 (「七月一日前送到財務部」，110 份逐字稿 38 份共 204 次；阿拉伯數字 3999 次)，一樣算期限
# 「3/15」「3.15」「10-7」：月 1–12、日 1–31，前後不接數字、後面不接數量單位；前面不接「第」「V」「版本」(N4：「V3.5」「版本3.12」是版本號) (S18 fuzz：「訂購2.5萬個零件」的期限被填成「2.5」、
# 「預算追加1.5億」→「1.5」、「招募3-5人」→「3-5」)
_TIME_RE = re.compile(r"((?:1[0-2]|0?[1-9])\s*月\s*(?:3[01]|[12]\d|0?[1-9])\s*日|"
                      r"(?:十[一二]?|[一二三四五六七八九]|1[0-2]|0?[1-9])\s*月\s*(?:三十一?|二?十[一二三四五六七八九]?|[一二三四五六七八九])\s*[日號]|(?<![\d.第Vv])(?<!版本)(?<!版本\s)(?:1[0-2]|0?[1-9])[./-](?:3[01]|[12]\d|0?[1-9])(?!\.?\d|\s*(?:萬|万|億|亿|千|百|%|％|個|个|噸|吨|元|台|臺|人|公斤|件|倍|部|支|套|名|位|家|項|条|條|成|版|天|年|週|周|小時|小时|分|秒|次|季|個月|个月|million|billion|thousand))(?:日)?|\d{1,2}\s*日前|(?<!上)(?<!上\s)下?週[一二三四五六日]|月底|下週|明天|今天(?![就先到開這說講的有是])|年底)")
_DECISION_RE = re.compile(r"決定|決議|定案|確定|通過|同意|維持|改為|改成|暫停|取消"
                          r"|\b(?:decided|decision|agreed|approved|confirmed|keep the|go with|postponed?|cancel(?:l?ed)?|switch(?:ed)? to"
                          r"|sign a|signed an?|trial order|release (?:the )?fix|released)\b",
                          re.I)
# 英文紀要的待辦：「John will send the quote by Friday」「Owner: Mary, due Nov 5」
# 負責人：「John will reply…」，或第三人稱動詞「John replies／Kevin owns／Susan handles…」(map 階段的英文重點常這樣寫)。
# 「Lotus Tech wants…」「Mary says…」這類不是待辦的動詞排除。
_EN_STATE_VERBS = r"(?:is|was|has|does|wants|needs|asks|says|thinks|expects|hopes|requests|likes|gets|seems|looks|feels|agrees|knows)"
_EN_OWNER_RE = re.compile(r"\b(?!(?:And|But|So|Then|Also|Or|Okay|Ok)\b)([A-Z][a-z]+(?:\s[A-Z][a-z]+)?)\s+"
                          r"(?:(?:will|to|should|needs to|is to|must|is responsible for)\s+(.+)"
                          r"|((?!" + _EN_STATE_VERBS + r"\b)[a-z]+(?<!s)s(?<!ss)\s+.+))"
                          r"|(?i:owner|assigned to)\s*:?\s*([A-Z][a-z]+(?:\s[A-Z][a-z]+)?)")
_EN_TIME_RE = re.compile(r"\b(?:by|before|on|due|until)\s+((?:next\s+)?(?:mon|tues|wednes|thurs|fri|satur|sun)day"
                         r"|(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+\d{1,2}(?:st|nd|rd|th)?"
                         r"|\d{1,2}/\d{1,2}|tomorrow|today|next week|(?:the )?end of (?:the )?(?:week|month))\b", re.I)


def _en_base_verb(action: str) -> str:
    """「owns the testing」→「own the testing」：總結裡第三人稱的動作 (_EN_OWNER_RE 第 3 組) 改原形，和模型寫的待辦 (「Send training names」) 一致。"""
    m = re.match(r"([a-z]+)(.*)$", action, re.S)
    if not m:
        return action
    w = m.group(1)
    if re.search(r"[^aeiou]ies$", w):
        w = w[:-3] + "y"
    elif re.search(r"(?:ss|sh|ch|x|z|o)es$", w):
        w = w[:-2]
    elif w.endswith("s") and not w.endswith("ss"):
        w = w[:-1]
    return w + m.group(2)


# 句首的祈使動詞、名詞不是負責人 (12-04 es30 4B 紀要：「Submit names to Mary by Thursday」→ 負責人 Submit、事項「name to Mary」；
# 「Presentation skills course on September 2」→ 負責人 Presentation；「Names to Mary by Thursday」→ 負責人 Names)。
# 跟人名同形的 (Will、Mark、Bill、Grant、Chase…) 不放。
_EN_IMPERATIVES = {
    "submit", "send", "complete", "conduct", "prepare", "review", "confirm", "provide", "update", "schedule", "contact", "check",
    "finish", "install", "register", "deliver", "share", "respond", "reply", "follow", "organize", "organise", "test", "present",
    "propose", "arrange", "book", "collect", "ensure", "finalize", "finalise", "make", "hold", "run", "plan", "draft", "ask",
    "inform", "notify", "email", "call", "order", "buy", "fix", "repair", "replace", "return", "sign", "approve", "upload", "print",
    "bring", "attend", "verify", "train", "hire", "interview", "discuss", "decide", "report", "write", "visit", "start",
    "continue", "keep", "give", "get", "take", "add", "remove", "create", "design", "build", "launch", "release", "publish",
    "announce", "remind", "track", "monitor", "evaluate", "assess", "analyze", "analyse", "negotiate", "purchase", "pay", "ship",
    "please", "names", "name", "spots", "units", "tests"}
_EN_NOUN_SUFFIX_RE = re.compile(r"(?:tion|sion|ment|ness|ship)$")


# P67 風險 3 選項：名詞字尾 (-tion／-ment／-ness…) 會擋掉 Clement、Ness 這類人名
# PI5_SUMMARY_EN_OWNER_NAMES：逗號分隔的人名白名單 (加上內建幾個)；沒設＝只用內建 (預設開)、設 0 關；
# 「X will／to 小寫動作」而且不是常見名詞的也算人名
# PI5_SUMMARY_EN_NOUN_SUFFIX_MINLEN：名詞字尾規則只用在這麼長 (含) 以上的字 (例 8：Clement 7 字放行、Management 擋)
_EN_SUFFIX_NAMES = {"clement", "ness", "inness", "guinness", "fairness"}
# 「改成預設開」的開關 (R3a、P72；R2b 在 hailo_whisper/engine.py) 共用的關閉寫法 (P80)
_ENV_OFF_WORDS = ("0", "0.0", "false", "off", "no")


def _env_off(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in _ENV_OFF_WORDS
_EN_SUFFIX_COMMON_NOUNS = {
    "payment", "shipment", "management", "agreement", "department", "equipment", "development", "investment", "government",
    "statement", "requirement", "settlement", "adjustment", "assessment", "deployment", "document", "comment", "moment",
    "presentation", "decision", "discussion", "solution", "question", "production", "session", "version", "mission",
    "business", "process", "partnership", "relationship", "ownership", "sponsorship", "station", "section", "action",
    "position", "promotion", "operation", "installation", "registration", "translation", "information", "application"}


def _en_suffix_noun(w: str, mo: "re.Match", owner: str) -> bool:
    """w 有名詞字尾時是不是真的名詞 (預設：是)。"""
    if not _EN_NOUN_SUFFIX_RE.search(w):
        return False
    minlen = os.environ.get("PI5_SUMMARY_EN_NOUN_SUFFIX_MINLEN", "").strip()
    if minlen.isdigit() and len(w) < int(minlen):
        return False
    # R3a 預設開 (12-04 PC 實錄：.228 紀要條目 25,763 行 0 改變；救回 Clement／Ness)；PI5_SUMMARY_EN_OWNER_NAMES=0 關
    names = os.environ.get("PI5_SUMMARY_EN_OWNER_NAMES", "")
    if not _env_off("PI5_SUMMARY_EN_OWNER_NAMES"):
        allow = _EN_SUFFIX_NAMES | {x.strip().lower() for x in names.split(",") if x.strip()}
        if w in allow:
            return False
        # 前後文：「Clement will send …」(大寫開頭＋will／to＋小寫動作) 而且不是常見名詞 → 人名
        if owner[:1].isupper() and mo.group(2) and mo.group(2)[:1].islower() and w not in _EN_SUFFIX_COMMON_NOUNS:
            return False
    return True


def _en_owner_ok(owner: str, mo: "re.Match") -> bool:
    """_EN_OWNER_RE 抓到的負責人像不像人：代名詞、日期字、句首祈使動詞／常見名詞 (_EN_IMPERATIVES)、-tion／-ment 這類名詞字尾都不是；
    「X will／to …」後面的動作要是小寫開頭的動詞 (「Names to Mary by Thursday」的「Mary」不是動作)。"""
    w = owner.split()[0].lower()
    if w in ("we", "they", "i", "you", "it", "this", "that", "the", "all", "everyone", "team") or w in _EN_NOT_NAMES \
            or w in _EN_IMPERATIVES or _en_base_verb(w) in _EN_IMPERATIVES or _en_suffix_noun(w, mo, owner):
        return False   # 第三人稱也算 (12-04 es120 30 分：「Ion: Responds to client before Wednesday」→ 負責人 Responds、事項 client)
    return not (mo.group(2) and not mo.group(2)[:1].islower())


def _todo_parts_en(line: str):
    """英文條目 → (事項, 負責人, 時間) 或 None：要同時有人名 (大寫開頭) 與期限。"""
    mt = _EN_TIME_RE.search(line)
    mo = _EN_OWNER_RE.search(line)
    if not (mo and mt):
        return None
    owner = mo.group(1) or mo.group(4)
    if not _en_owner_ok(owner, mo):
        return None
    action = (mo.group(2) or _en_base_verb(mo.group(3) or "")).replace(mt.group(0), "")
    action = _EN_CLAUSE_SPLIT_RE.split(action)[0].strip()
    if len(action) < 3:      # 「Owner: Mary Chen, due Nov 5, confirm sample capacity」：取沒有負責人與期限的那個子句
        rest = [c.strip() for c in _EN_CLAUSE_SPLIT_COLON_RE.split(line)
                if c.strip() and owner not in c and mt.group(0) not in c and c.strip().lower() not in ("owner", "assigned to")]
        action = rest[-1] if rest else _EN_CLAUSE_SPLIT_COLON_RE.split(line)[0].strip()
    return _cut_keep_word(action, 40), owner, mt.group(1)


_DENSE_NUM_RE = re.compile(r"\d+")
_DENSE_NAME_RE = re.compile(r"\b[A-Z][a-z]+")


def dense_lines_first(note: str) -> str:
    """英文逐段重點：數字、大寫開頭的字 (人名、公司、月份) 多的條目排前面，同樣多的照原順序。assemble_long_minutes 的摘要
    多取每段第 1 條，英文 4B 第 1 條常是「Grace will reply to the customer by Monday.」這種待辦句 (進待辦表後摘要那條又被拿掉)。
    12-06 .228 英文 30 分同一批 4B 輸出離線重放：紀要 facts 不預先整理 128 → 139、預先整理 114 → 127 (topic 0.8 → 1.0)。"""
    lines = [l for l in (note or "").splitlines() if l.strip()]
    return "\n".join(sorted(lines, key=lambda l: -(len(_DENSE_NUM_RE.findall(l)) + len(_DENSE_NAME_RE.findall(l)))))


def _note_lines(notes: str) -> List[str]:
    # 長會議逐段重點不經過 clean_summary_markdown：生成迴圈寫滿同一個數字的條目在這裡拿掉 (_DIGIT_LOOP_RE，11-19 法文「- : 1. 1000…0」)
    return [l[2:].strip() for l in (notes or "").splitlines()
            if l.startswith("- ") and l[2:].strip() and not _DIGIT_LOOP_RE.search(l)]


# 「待辦事項十個部門週四前…」：STT 常漏掉「是」，有「事項」兩字時「是」可省略 (11-02 30 分鐘 e2e)
# STT 常在「待辦事項」與負責人之間多打標點 (「待辦事項,是蔡組長,負責工安複訓」，95 份裡 11 次)，標點一起吃掉
# 「待辦事項市李協理…」：SenseVoice 把「是」聽成「市」(12-02 .228 10 分)；「市場部／市政／市區」不算
_TODO_MARK_RE = re.compile(r"待辦事項\s*[,，、.]?\s*(?:是|為|市(?![場政區])|：|:)?\s*[,，、.]?\s*|待辦\s*(?:是|為|：|:)\s*[,，、.]?\s*")
_CLAUSE_SPLIT_RE = re.compile(r"[，；;。]|,(?!\d)")          # 不切「1,200」這類數字
_ACTION_LEAD_RE = re.compile(r"^(?:在|於|要|會|將|請|負責|之前|以前|前|是)+")   # 「劉課長是訂單調貨」


def _clean_action(item: str) -> str:
    """事項去掉 STT 插進來的書名號／引號 (「李協理《市安排回測是》」) 與殘留的「前」。"""
    item = re.sub(r"[《》〈〉「」『』]", "", item or "").strip()
    return _ACTION_LEAD_RE.sub("", re.sub(r"(?<=.{2})前$", "", item)).strip() or item


def _drop_cjk_spaces(text: str) -> str:
    """去掉中文之間的空白；兩邊都是英文字母／數字的空白留著 (N10 fuzz：原本全部拿掉，「0 0」變成憑空的「00」、「3 5人」變「35人」)。"""
    return re.sub(r"\s+", lambda m: " " if re.match(r"[A-Za-z0-9]", m.string[m.end():m.end() + 1] or "")
                  and re.match(r"[A-Za-z0-9]", m.string[m.start() - 1:m.start()] or "") else "", text)


def _cut_item(text: str, n: int = 20) -> str:
    """事項截到 n 字，但不切斷數字：「…拿到500臺」截在「5」會留下殘缺的數字 (11-09 3 分鐘 e2e)，
    改退到那串數字之前；截點不在數字中間時照舊。"""
    if len(text) <= n or not (text[n - 1].isdigit() and text[n].isdigit()):
        return text[:n]
    return re.sub(r"\d+$", "", text[:n]) or text[:n]


def _todo_parts(line: str):
    """回傳 (事項, 負責人, 時間) 或 None。
    有「待辦事項是…」時只看它後面那一句：負責人從這句取，時間先找這句、沒有才用整行的 (決議的期限)，
    事項寫成去掉負責人與時間後剩下的動作。
    例：「訂單方面，決議是先簽50臺，待辦事項是林主任週三前回覆華新」→ (回覆華新, 林主任, 週三)。
    原本會取第一個子句「訂單方面」當事項，時間也可能抓到決議裡的日期。"""
    parts = _TODO_MARK_RE.split(line)
    if len(parts) > 1:
        clauses = _CLAUSE_SPLIT_RE.split(parts[-1])
        seg = clauses[0].strip()
        if len(clauses) > 1 and _OWNER_RE.fullmatch(seg):      # 「蔡組長,負責工安複訓」：負責人自成一句時接上下一句
            seg = seg + clauses[1].strip()
        mo = _OWNER_RE.search(seg)
        if mo:
            mt = _TIME_RE.search(seg)
            if mt:
                action = _strip_time(seg.replace(mo.group(0), "", 1), mt.group(0))
            else:
                mt = _TIME_RE.search(line)
                action = seg.replace(mo.group(0), "", 1)
            if mt:
                action = _ACTION_LEAD_RE.sub("", action.strip()).strip()
                topic = _CLAUSE_SPLIT_RE.split(parts[0])[0].strip()
                topic = re.sub(r"\s*待辦(?:事項)?\s*$", "", topic).strip()
                item = action if len(action) >= 2 else (topic or _CLAUSE_SPLIT_RE.split(line)[0].strip() or line)
                return _cut_item(_clean_action(item)), mo.group(1), mt.group(1)
    mo, mt = _OWNER_RE.search(line), _TIME_RE.search(line)
    if not (mo and mt):
        return _todo_parts_en(line) if detect_language(line) == "en" else None
    first = _CLAUSE_SPLIT_RE.split(line)[0].strip()
    if mo.end() <= len(first):
        # 負責人就在第一個子句裡 (STT 把「待辦事項是」聽成別的字時，整段總結常沒有標點)：事項取負責人後面的動作
        rest = _strip_time(first[mo.end():], mt.group(0))
        rest = _ACTION_LEAD_RE.sub("", rest.strip()).strip()
        if len(rest) >= 4:
            return _cut_item(_clean_action(rest)), mo.group(1), mt.group(1)
    if re.fullmatch(r".{0,6}方面", first):
        # 「招募方面，決議是12月3日前完成報到，拜半事像是王經理主持面試」：事項取負責人那一句的動作，不取議題名
        owner_clause = next((c for c in _CLAUSE_SPLIT_RE.split(line) if mo.group(0) in c), "")
        act = _strip_time(owner_clause[owner_clause.find(mo.group(0)) + len(mo.group(0)):], mt.group(0))
        act = _ACTION_LEAD_RE.sub("", act.strip()).strip()
        if len(act) >= 2:
            return _cut_item(_clean_action(act)), mo.group(1), mt.group(1)
    return _cut_item(first or line), mo.group(1), mt.group(1)


def _strip_time(text: str, when: str) -> str:
    """事項拿掉期限時，連後面的「前／之前／以前」一起拿掉 (「各部門週四前把名單交給」→「各部門把名單交給」，11-05 30 分鐘 e2e)。"""
    return re.sub(re.escape(when) + r"\s*(?:之前|以前|前)?", "", text, count=1)


def extract_todos(lines: List[str], max_rows: int = 6, by_owner: bool = False) -> List[str]:
    """同時出現負責人與期限的重點 → 待辦表格列「| 事項 | 負責人 | 時間 |」。
    by_owner：同一件事不同人負責算兩列 (結尾總結用：原句「楊工程師主持面試」「林主任主持面試」是兩件待辦，
    2026-11-19 GS3 60 分只留下第一列，recap 漏「林主任」)。各段筆記仍只依事項去重 (負責人可能被聽錯，避免同一件事出現兩列)。"""
    rows, seen = [], set()
    for line in lines:
        got = _todo_parts(line)
        if not got:
            continue
        item, owner, when = got
        key = (item, owner) if by_owner else item
        if key in seen:
            continue
        seen.add(key)
        rows.append(f"| {item} | {owner} | {when.replace(' ', '') if _CJK_RE.search(when) else when} |")   # 英文日期保留空白
        if len(rows) >= max_rows:
            break
    return rows


_LISTED_TODO_TAIL_RE = re.compile(r"[，,、；;]?\s*待辦(?:事項)?(?:是|為|：|:)\s*(.+?)(?=[，,、；;]?\s*(?:決議|決定|結論|待辦)|$)")


def _drop_todo_clause_listed_by_text(line: str, items: set) -> Optional[str]:
    """待辦子句的文字 (去掉標點) 與待辦表某列事項互相包含 → 回傳拿掉該子句的條目；否則 None。
    負責人被 STT 聽錯時 (「王經理」聽成「王金」) 認不出負責人，_clause_in_table 會漏，改以事項文字比對。
    (11-09 3 分鐘 e2e：「招募方面，決議是12月3日前完成報到待辦事項是王金，主持面試」，待辦表已有「王金主持面試」)"""
    m = _LISTED_TODO_TAIL_RE.search(line)
    if not m:
        return None
    tail = re.sub(r"[\s，,、。：:；;]", "", m.group(1))
    if len(tail) < 3 or not any(len(r) >= 3 and (r in tail or tail in r) for r in items):
        return None
    head = line[:m.start()].rstrip()
    rest = line[m.end():].lstrip("，,、；; ")
    return f"{head}，{rest}" if rest else head


def _drop_listed_todo_clause(decisions: List[str], todo_rows: List[str], known=None) -> List[str]:
    """結尾總結的決議條目常是「X方面，決議是…，待辦事項是某人某日前…」。待辦那半句已經寫進待辦表
    (認得出負責人與時間) 時，決議只留前半句，不在兩段重複；待辦表沒收到的照舊整句保留，負責人不會不見。
    known((事項, 負責人, 時間)) 另外判斷這件事是否已在表上 (merge_recap_into_minutes 用，見 _todo_known)。"""
    listed = {r.split("|")[1].strip() for r in todo_rows if r.count("|") >= 4}
    table = [(r.split("|")[1].strip(), r.split("|")[2].strip()) for r in todo_rows if r.count("|") >= 4]
    items = {re.sub(r"[\s，,、。：:；;]", "", r.split("|")[1]) for r in todo_rows if r.count("|") >= 4}
    out = []
    for line in decisions:
        cut = _drop_todo_clause_listed_by_text(line, items)
        if cut is not None:
            if re.sub(r"[\W_]", "", cut):          # 只剩「-」的條目整條拿掉
                out.append(cut)
            continue
        parts = _TODO_MARK_RE.split(line, 1)
        got = (_todo_parts(line) or _recap_timeless_todo(line)) if len(parts) == 2 else None
        if got and known is not None and known(got):
            got = ("", "", "")
        elif len(parts) == 2 and not (got and got[0] in listed) and _clause_in_table(_CLAUSE_SPLIT_RE.split(parts[1], 1)[0], table):
            got = ("", "", "")       # 待辦子句沒有期限 (「待辦事項是劉課長送預算表」)，但同一負責人、同一件事已在待辦表
        elif got and got[0] not in listed:
            got = None
        if not got:
            out.append(line)
            continue
        if not parts[0].strip(" -，,：:") and known is not None:
            continue            # 整條就是待辦 (模型寫的「- 待辦：劉課長主持面試」)，表上已有：整條拿掉
        # 只拿掉待辦那一個子句；後面若還接著別的議題 (STT 漏了「方面」時常黏成一行) 照樣保留。
        # 負責人自成一句時 (「待辦事項是李協理，周會報告」) 連下一句一起拿掉
        pieces = _CLAUSE_SPLIT_RE.split(parts[1], 2)
        seg = pieces[0]
        if len(pieces) > 1 and _OWNER_RE.fullmatch(seg.strip()):
            m2 = re.match(re.escape(seg) + r"[，；;。,]\s*" + re.escape(pieces[1]), parts[1])
            seg = m2.group(0) if m2 else seg
        head = re.sub(r"[，,；;、\s]*待辦(?:事項)?\s*$", "", parts[0]).rstrip("，,；;、 ")
        rest = parts[1][len(seg):].lstrip("，,；;。、 ")
        trimmed = f"{head}，{rest}" if head and rest else (head or rest)
        out.append(trimmed if len(head) >= 4 else line)
    return out


def _clause_in_table(seg: str, table: List[tuple]) -> bool:
    """「劉課長送預算表」是否已在待辦表：負責人相同，且去掉負責人後的動作出現在該列事項裡 (或用字重疊六成以上)。"""
    mo = _OWNER_RE.search(seg or "")
    if not mo:
        return False
    action = re.sub(r"[\s，,。]", "", seg.replace(mo.group(0), "", 1))
    if len(action) < 2:
        return False
    for item, owner in table:
        if mo.group(1) not in owner and mo.group(1) not in item:
            continue
        it = re.sub(r"\s", "", item)
        if action in it or len(set(action) & set(it)) >= 0.6 * len(set(action)):
            return True
    return False


def _topic_key(line: str) -> str:
    head = re.split(r"[：:]", line, maxsplit=1)
    return head[0].strip() if len(head) == 2 and 1 <= len(head[0].strip()) <= 8 else line[:4]


_EN_STEM_STOP = {"will", "with", "from", "that", "this", "have", "been", "they", "thei", "ther", "were", "also", "abou", "into",
                 "afte", "befo", "shou", "must", "need", "agre", "deci", "pour", "dans", "avec", "para", "como"}


def _en_stems(line: str) -> set:
    return {w[:4].lower() for w in re.findall(r"[^\W\d_]{4,}", line)} - _EN_STEM_STOP | set(re.findall(r"\d+", line))


_EN_NEG_RE = re.compile(r"\b(?:not|no|never|cannot|won't|isn't|aren't|wasn't|weren't|didn't|doesn't|don't|postponed?|cancell?ed|delayed|rejected)\b|n't\b", re.I)


def _en_near_dup(line: str, kept: List[str]) -> bool:
    """拉丁字母條目和已選的某條字根 (前 4 個字母＋數字) 重疊達較少那條的 7 成、且至少 2 個是字母字根：同一件事換句話說，不再佔摘要名額。
    12-04 es120 西文 30 分：各段重點把「names to Mary by Thursday」寫了 4 種說法，摘要 11 條只有 4 個議題。
    只共用數字 (「CDU-Wellen: 1.000,000」與「…: 1.000 ml」) 或決議動詞＋年份 (「Agreed to … 2000-2001 year」) 不算。"""
    if _CJK_RE.search(line):
        return False
    a = _en_stems(line)
    neg = bool(_EN_NEG_RE.search(line))
    for k in kept:
        b = set() if _CJK_RE.search(k) else _en_stems(k)
        common = a & b
        # P65：數字不同 (Q3 500,000／Q4 300,000、200 台 6%／500 台 8%) 或只有一邊有否定 (完成／沒完成、延期) → 不同的事
        da, db = {x for x in a if x.isdigit()}, {x for x in b if x.isdigit()}
        if (da and db and not (da <= db or db <= da)) or neg != bool(_EN_NEG_RE.search(k)):
            continue
        if min(len(a), len(b)) >= 3 and len(common) >= 0.7 * min(len(a), len(b)) and sum(1 for x in common if not x.isdigit()) >= 2:
            if _en_core_differs(line, k, a, b):
                continue
            return True
    return False


def _en_core_differs(x: str, y: str, a: set, b: set) -> bool:
    """P67 風險 4 選項 PI5_SUMMARY_EN_NEAR_DUP_CORE=1 (預設關＝254c4da)：同一個共同字根前面緊接的字 (同一句、中間沒有標點)
    兩邊不同、而且各自是對方沒有的字根 → 核心名詞不同 (「regression tests」與「performance tests」)，不算重複。"""
    if os.environ.get("PI5_SUMMARY_EN_NEAR_DUP_CORE", "").strip() != "1":
        return False
    def prev_map(s: str) -> Dict[str, str]:
        out = {}
        for m in re.finditer(r"([^\W\d_]{4,})\s+([^\W\d_]{4,})", s):
            out.setdefault(m.group(2)[:4].lower(), m.group(1)[:4].lower())
        return out
    px, py = prev_map(x), prev_map(y)
    for stem in (a & b) & px.keys() & py.keys():
        u, v = px[stem], py[stem]
        if u != v and u in a - b and v in b - a and u not in _EN_STEM_STOP and v not in _EN_STEM_STOP:
            return True
    return False


# 結尾總結的「X方面，__是…」：__ 是「決議」被 STT 聽壞 (爭一、旬一式、隨意、只一…，每次都不一樣)；
# 只用在最後一段 (總結原句)，把這種句子當決議，不讓它佔摘要名額
_RECAP_STATEMENT_RE = re.compile(r"^[\u4e00-\u9fff]{1,6}方面\s*[，,、]?\s*[\u4e00-\u9fff]{1,3}\s*是")


def _recap_statement(line: str) -> bool:
    """結尾總結的決議句：「X方面，__是…」，或「__是先簽五十臺試單待辦事項是林主任…」(「方面」與「決議」都聽壞，
    但後面接著待辦事項：總結的句型是「決議是…，待辦事項是…」，前半句就是決議)。11-05 60 份喇叭實錄：11 句，
    原本被選進摘要、而且帶著待辦那半句 (night7_m10「隨時韌體修正版10月11日上線待辦事項《市李協理安排回測是》」)。"""
    if _RECAP_STATEMENT_RE.match(line):
        return True
    parts = _TODO_MARK_RE.split(line, 1)
    return len(parts) == 2 and len(re.sub(r"[\s，,、：:]", "", parts[0])) >= 6


def _long_todo_rows(per_all: List[List[str]], body_todos: List[str], max_todos: int) -> List[str]:
    """長會議待辦表：結尾總結的待辦 > 逐字稿正文明講的交辦 > 各段筆記抽出的列。
    11-04 離線 35 份 10–60 分鐘 e2e：各段筆記抽出的列常是議題摘要 (「公安：上週二事故未受傷 | 許經理 | 週二」)，
    負責人與期限對得上講稿同一議題的只有 65%；正文交辦 86%，而且每份約 25 列 (表只有 6–12 列)。
    名額不夠時正文交辦平均取自整場會議 (不只取前面)；顯示順序：正文交辦、筆記、結尾總結。"""
    cells = lambda l: [x.strip() for x in l.strip().strip("|").split("|")]
    tail = per_all[-1] if len(per_all) > 1 else []
    tail_rows = extract_todos(tail, max_rows=max_todos, by_owner=True) if tail else []
    note_rows = extract_todos([l for p in (per_all[:-1] if tail else per_all) for l in p], max_rows=max_todos * 2)
    chosen = list(tail_rows[:max_todos])
    body = []
    for r in body_todos:
        if not _todo_known(cells(r), [cells(x) for x in chosen + body]):
            body.append(r)
    room = max_todos - len(chosen)
    if len(body) > room > 0:
        body = [body[round(i * (len(body) - 1) / max(1, room - 1))] for i in range(room)] if room > 1 else body[:1]
    body = body[:max(0, room)]
    notes = []
    for r in note_rows:
        if len(chosen) + len(body) + len(notes) >= max_todos:
            break
        if not _todo_known(cells(r), [cells(x) for x in chosen + body + notes]):
            notes.append(r)
    return body + notes + chosen


def _spread_order(n: int) -> List[int]:
    """0..n-1 的走訪順序：先頭尾、再中間、再四分點…。名額不夠每段一條時，挑到的段平均分布在整場會議。
    11-16 podcast（10 段、摘要 8 條、沒有總結）：依序挑永遠是第 1–8 段，最後 6 分鐘沒進摘要；改後涵蓋到第 10 段。
    GS3 30 分（7 段、有總結）挑到的段不變；GS3 240 分 50 段由前 37 段散到前 46 段；4 份測資 recap／topic／重複行一字不差。"""
    order, seen, step = [], set(), n
    for i in (0, n - 1):
        if 0 <= i < n and i not in seen:
            order.append(i)
            seen.add(i)
    while len(order) < n and step > 1:
        step = max(1, step // 2)
        for i in range(0, n, step):
            if i not in seen:
                order.append(i)
                seen.add(i)
    return order + [i for i in range(n) if i not in seen]


def assemble_long_minutes(chunk_notes: List[str], max_summary: int = 8, max_decisions: int = 3, tail_lines: int = 4,
                          max_todos: int = 6, body_todos: Optional[List[str]] = None) -> str:
    """chunk_notes：每段的 compact_notes() 輸出 (依時間順序)。
    摘要：最後一段 (會議結尾常有總結) 先保留 tail_lines 條，其餘名額每段先取第 1 條、有剩再取第 2 條…，維持時間順序；
    待辦/決議由規則從全部重點擷取。body_todos：逐字稿正文裡明講的交辦 (transcript_todo_rows)，見 _long_todo_rows。"""
    per_all = [_note_lines(tidy_dates(to_taiwan_traditional(n))) for n in chunk_notes]
    all_lines = [l for p in per_all for l in p]
    # 決議先取最後一段 (結尾總結的原句，會議最後拍板的內容)，名額有剩再依時間順序補前面各段的 (11-03 夜間 60 分鐘實錄：
    # 前段先佔滿 3 個名額，總結裡的兩條決議被擠到摘要，摘要因此出現「公安方面決議是…待辦事…」原句)
    tail = per_all[-1] if per_all else []
    ordered = [l for l in tail if _DECISION_RE.search(l)] + \
              [l for l in tail if len(per_all) > 1 and not _DECISION_RE.search(l) and _recap_statement(l)] + \
              [l for p in per_all[:-1] for l in p if _DECISION_RE.search(l)]
    decisions: List[str] = []
    dup_of_decision = set()
    for l in ordered:          # 同一件事在總結與前段各寫一次 (「總結：決議先簽60臺試單」「訂單：決議先簽60臺試單」) 只留一條
        body = set(re.sub(r"[\s，,。、：:]", "", re.split(r"[：:]|方面", l, maxsplit=1)[-1]))
        if any(len(body & set(re.sub(r"[\s，,。、：:]", "", re.split(r"[：:]|方面", d, maxsplit=1)[-1]))) >= 0.8 * max(1, len(body))
               for d in decisions):
            dup_of_decision.add(l)
            continue
        decisions.append(l)
        if len(decisions) >= max_decisions:
            break
    # 選進「決議」的條目不再放進「摘要」(2026-10-29 228 30 分鐘 e2e：同一條同時出現在兩段，duplicate_lines 不過門檻)；
    # 名額留給其他議題。全部條目都是決議時才退回原本的選法。
    per = [[l for l in p if l not in decisions and l not in dup_of_decision] for p in per_all]
    if not any(per):
        per = per_all
    picked = []
    if len(per) > 1 and per[-1]:
        picked = [(len(per) - 1, r, l) for r, l in enumerate(per[-1][:tail_lines])]
    body = per[:-1] if picked else per
    # 第一輪只收「議題還沒出現過」的條目 (以「議題名稱：」或前 4 字為鍵)，避免摘要被同一類議題洗版；名額有剩再補
    used = {_topic_key(l) for _, _, l in picked}
    for diverse in (True, False):
        rank = 0
        while len(picked) < max_summary and any(len(p) > rank for p in body):
            for seg in _spread_order(len(body)):
                lines = body[seg]
                if len(lines) > rank and len(picked) < max_summary:
                    item = (seg, rank, lines[rank])
                    if item in picked or (diverse and _topic_key(lines[rank]) in used) \
                            or _en_near_dup(lines[rank], [l for _, _, l in picked]):
                        continue
                    picked.append(item)
                    used.add(_topic_key(lines[rank]))
            rank += 1
    picked.sort()
    todos = None
    if body_todos:
        try:
            todos = _long_todo_rows(per_all, body_todos, max_todos)
        except Exception:       # noqa: BLE001 — 正文交辦只是加分，出錯時退回各段筆記
            todos = None
    if todos is None:
        todos, body_todos = extract_todos(all_lines, max_rows=max_todos), None
    cells = lambda l: [x.strip() for x in l.strip().strip("|").split("|")]
    decisions = _drop_listed_todo_clause(decisions, todos,
                                         known=(lambda t: _todo_known(t, [cells(r) for r in todos])) if body_todos else None)
    out = ["## 摘要"] + [f"- {l}" for _, _, l in picked] if picked else ["## 摘要", "- 無"]
    out += ["", "## 待辦", "| 事項 | 負責人 | 時間 |", "|---|---|---|"] + (todos or ["| 無 | - | - |"])
    out += ["", "## 決議"] + ([f"- {l}" for l in decisions] or ["- 無"])
    return "\n".join(out)



def _minutes_section(md: str, title: str):
    return re.search(rf"(^## {title}[ \t]*\n)(.*?)(?=^## |\Z)", md, re.S | re.M)


_DATE_TOKEN_RE = re.compile(r"\d{1,2}月\d{1,2}日")


_EN_STOP = {"the", "and", "for", "with", "after", "at", "on", "of", "to", "by", "a", "an", "in", "we", "is", "was", "be", "new"}


def _en_words(text: str) -> set:
    out = set()
    for w in re.findall(r"[a-z0-9]+", text.lower()):
        if w in _EN_STOP:
            continue
        for suf in ("ed", "es", "s", "th", "st", "nd", "rd", "e"):
            if len(w) > len(suf) + 2 and w.endswith(suf):
                w = w[: -len(suf)]
                break
        out.add(w)
    return out


def _already_said(core: str, md_norm: str, decisions: List[str]) -> bool:
    """結尾總結的決議是否已經寫在紀要裡：原句出現過、同一個日期已在決議段，或與某條決議的用字重疊七成以上。"""
    norm = lambda x: re.sub(r"[\s，,。、：:]", "", x)
    c = norm(core)
    if not c or c in md_norm:
        return True
    if not _CJK_RE.search(core):         # 英文：字母集合沒有意義，改看單字重疊 (粗略詞幹：released／release、15th／15)
        cw = _en_words(core)
        return bool(cw) and any(len(cw & _en_words(x)) >= 0.6 * len(cw) for x in decisions)
    dates = _DATE_TOKEN_RE.findall(c)
    if dates and any(d in norm(x) for d in dates for x in decisions):
        return True
    return any(len(set(c) & set(norm(x))) >= 0.7 * len(set(c)) for x in decisions)


_TODO_COMMON_CHARS = set("的前日月週周在是和與及會要將把再並完成")


_EN_TOPIC_RE = re.compile(r"\b(?:first|second|third|fourth|fifth|sixth|seventh|eighth|next|last|final)\s+topic\s+is\s+(?:the\s+)?"
                          r"([a-z][a-z \-]{2,30}?)\s*(?=[.,;]|\s+(?:for|of|on|from)\b)", re.I)


def _recap_timeless_todo_en(line: str, topics=()):
    """英文總結「and Kevin owns the testing, customer order」：有人名＋動作、沒有期限 → (事項, 負責人, "-")。
    11-05 228 en_short：模型漏了 Kevin 那列 (回顧事實 0.83)，總結原句裡有、但沒期限所以 extract_todos 不收。
    topics：正文的議題名稱 (「The fourth topic is the customer order」)；STT 沒斷句時黏在動作後面的下一個議題從那裡切掉。"""
    if _EN_TIME_RE.search(line):
        return None
    mo = _EN_OWNER_RE.search(line)
    owner = mo.group(1) if mo else None
    if not owner or not _en_owner_ok(owner, mo):
        return None
    action = _EN_CLAUSE_SPLIT_RE.split(mo.group(2) or _en_base_verb(mo.group(3) or ""))[0].strip()
    for t in topics:
        action = re.split(r"\s+" + re.escape(t) + r"\b", action, maxsplit=1, flags=re.I)[0].strip()
    return (_cut_keep_word(action, 40), owner, "-") if len(action) >= 3 else None


def _recap_timeless_todo(line: str):
    """「待辦事項是李協理，周會報告」：有負責人、沒有期限的總結待辦 → (事項, 負責人, "-")；其他回傳 None。"""
    if not _CJK_RE.search(line or ""):
        return _recap_timeless_todo_en(line or "")
    parts = _TODO_MARK_RE.split(line, 1)
    if len(parts) != 2:
        return None
    clauses = _CLAUSE_SPLIT_RE.split(parts[1])
    seg = clauses[0].strip()
    if len(clauses) > 1 and _OWNER_RE.fullmatch(seg):
        seg = seg + clauses[1].strip()
    mo = _OWNER_RE.search(seg)
    if not mo or _TIME_RE.search(line):
        return None
    action = _ACTION_LEAD_RE.sub("", seg.replace(mo.group(0), "", 1).strip()).strip()
    return (_cut_item(action), mo.group(1), "-") if len(action) >= 2 else None


def _todo_known(row, table) -> bool:
    """(事項, 負責人, 時間) 是否已在待辦表 (table 為各列的格子)：同一負責人 (負責人欄或寫在事項欄)，
    且期限相同、或事項有一個以上相同的字 (不算「的、前、完成」這類常見字)。
    例：「主持面 | 王經理 | 12日前」與「招募業務部面試 | 王經理 | 12月3日前」是同一件事；「回覆客戶 | 王經理」不是。"""
    item, owner, when = row[:3]
    core = lambda x: set(re.sub(r"[\s，,。、：:|\-]", "", x)) - _TODO_COMMON_CHARS
    for c in table:
        if len(c) < 3 or not owner or (owner not in c[1] and owner not in c[0]):
            continue
        if when not in _TODO_SKIP and re.sub(r"[\s前]", "", when) == re.sub(r"[\s前]", "", c[2]):
            return True
        if core(item) & (core(c[0].replace(owner, "")) or core(c[0])):
            return True
    return False


def _open_todo_table(md: str) -> str:
    """「## 待辦」段沒有表格、只有「無」或「未產生」說明時 (模型輸出長度用完，11-05 離線 107 份 1–5 分鐘紀要有 5 份)，
    換成空的待辦表，讓結尾總結與正文的交辦補得進去。呼叫端只在確定會補上列時才用。"""
    m = _minutes_section(md or "", "待辦")
    if not m:
        return md
    lines = [l.strip() for l in m.group(2).splitlines() if l.strip()]
    if any(l.startswith("|") for l in lines) or any(l[2:].strip() not in ("無", SECTION_MISSING_NOTE) for l in lines if l.startswith("- ")) \
            or any(not l.startswith("- ") for l in lines):
        return md
    rest = md[m.end():]
    return md[:m.start(2)] + "| 事項 | 負責人 | 時間 |\n|---|---|---|\n| 無 | - | - |" + ("\n\n" + rest.lstrip("\n") if rest.strip() else "\n")


def merge_recap_into_minutes(md: str, transcript: str, max_rows: int = 6, max_decisions: int = 5) -> str:
    """單次紀要 (短會議) 補上結尾口頭總結：qwen3:1.7b 常只寫前面幾個議題，把最後「X方面，決議是…，待辦事項是…」漏掉。
    與長會議相同，總結用逐字稿原句 (recap_notes)；待辦表補上負責人還沒出現的列，決議段補上還沒寫到的決議。
    內容全部出自逐字稿，負責人與時間仍會再經 ground_todo_table() 對照。

    2026-11-02 離線重放 59 份 1–5 分鐘 e2e 紀要：回顧事實 (逐字稿內) 0.825 → 0.90x，10 份變好、0 份變差，沒有重複條目。
    """
    if not md or not transcript:
        return md
    orig = md
    parts = split_with_recap(transcript)
    if len(parts) < 2 or not is_recap_chunk(parts[-1]):
        return md
    topics = [m.group(1).strip() for m in _EN_TOPIC_RE.finditer(" ".join(parts[:-1]))] if not _CJK_RE.search(parts[-1]) else []
    lines = _note_lines(_recap_notes_en(parts[-1], topics=topics) if topics else recap_notes(parts[-1]))
    if not lines:
        return md
    rows = extract_todos(lines, max_rows=max_rows)
    timeless = [_recap_timeless_todo_en(l, topics) if topics else _recap_timeless_todo(l) for l in lines]
    rows += [f"| {t[0]} | {t[1]} | {t[2]} |" for t in timeless if t][:max(0, max_rows - len(rows))]
    # 英文總結句首常是議題名稱：「Training names go to Mary by Thursday」的「Training names」被當成「人名＋第三人稱動詞」
    # (12-02 4B en_long 多出「names go to Mary | Training」)。負責人是議題名稱裡的字就不收。
    topic_words = {w for t in topics for w in t.lower().split()}
    rows = [r for r in rows if r.split("|")[2].strip().lower() not in topic_words]
    if rows:
        md = _open_todo_table(md)
    m = _minutes_section(md, "待辦")
    cells = lambda l: [x.strip() for x in l.strip().strip("|").split("|")]
    if m and rows:
        body = m.group(2).rstrip("\n").splitlines()
        table = [l for l in body if l.strip().startswith("|") and not _is_sep(l.strip())]
        data = table[1:] if table else []
        placeholder = [l for l in data if l.count("|") >= 2 and l.split("|")[1].strip() in ("無", SECTION_MISSING_NOTE)]
        real = [l for l in data if l not in placeholder]
        add = []
        for r in rows:      # 同一負責人已有同一件事才不加 (原本是負責人出現過就不加，另一件事會被丟掉)
            if not _todo_known(cells(r), [cells(l) for l in real + add]):
                add.append(r)
        add = add[:max(0, max_rows - len(real))]
        if add and table:
            new_body = [l for l in body if l not in placeholder] + add
            rest = md[m.end():]
            md = md[:m.start(2)] + "\n".join(new_body) + ("\n\n" + rest.lstrip("\n") if rest.strip() else "\n")
    m = _minutes_section(md, "決議")
    if m:
        items = [l.strip() for l in m.group(2).splitlines() if l.strip().startswith("- ")]
        real = [l for l in items if l[2:].strip() not in ("無", SECTION_MISSING_NOTE)]
        tm = _minutes_section(md, "待辦")
        todo_rows = [l.strip() for l in (tm.group(2).splitlines() if tm else []) if l.strip().startswith("|")]
        known = lambda t: _todo_known(t, [cells(r) for r in todo_rows if not _is_sep(r)][1:])
        # 模型 (或照抄總結) 寫的決議也一樣：待辦那半句已在表上就拿掉
        trimmed_real = ["- " + x for x in _drop_listed_todo_clause([l[2:] for l in real], todo_rows, known=known)]
        changed_real = trimmed_real != real
        real = trimmed_real
        md_norm = re.sub(r"[\s，,。、：:]", "", md)
        add = []
        for line in lines:
            if "決議" in line:
                kept = _drop_listed_todo_clause([line], todo_rows, known=known)
                if not kept:        # 整條就是表上已有的待辦 (「待辦事項是王經理主持面試」)：不當決議
                    continue
                d = kept[0]
                # 「是」可省：STT 把「決議是替代料」聽成「決議實體代表」時，舊式整句不切、core 變成「供應商方面」，
                # 已寫在決議段的同一件事又被補一條 (12-03 .228 3 分 4B)
                core = _CLAUSE_SPLIT_RE.split(re.split(r"決議\s*(?:是|為|：|:)?", d, maxsplit=1)[-1])[0].strip()
                # 「決議是12日前完成報到待辦事項是王經理主持面」：STT 沒斷句時待辦黏在決議後面，比對只看決議本身
                core = _TODO_MARK_RE.split(core, 1)[0].strip()
            elif not _CJK_RE.search(line) and (md_ := _DECISION_RE.search(line)):     # 英文總結：「we agreed on …」
                d = line
                core = re.split(r"[,;]", line[md_.start():])[0].strip()
            else:
                continue
            if len(core) >= 4 and not _already_said(core, md_norm, [x[2:] for x in real] + add):
                add.append(d)
        add = add[:max(0, max_decisions - len(real))]
        if add or changed_real:
            rest = md[m.end():]
            body = "\n".join((real or ["- 無"] if not add else real) + [f"- {x}" for x in add])
            md = md[:m.start(2)] + body + ("\n\n" + rest.lstrip("\n") if rest.strip() else "\n")
    out = md.rstrip() + "\n" if md.endswith("\n") else md.rstrip()
    # 沒補任何東西 (只有結尾空白不同) 時原樣回傳 (P100：結尾的「\n\n」「 \n」被收成一個「\n」，第二次整理才穩定)
    return orig if out.rstrip() == orig.rstrip() else out



def drop_listed_todos_from_summary(md: str) -> str:
    """摘要條目裡的「…待辦事項是某人某日前…」：多半是結尾總結的原句 (「決議」被 STT 聽壞，認不出是決議，就被選進摘要)。
    待辦表已有那件事時只留前半句；整條就是待辦時整條拿掉，摘要至少留一條。表上沒有的照舊整句保留。
    11-05 60 份喇叭實錄紀要：22 份摘要有這種條目 (「隨時韌體修正版10月11日上線待辦事項《市李協理安排回測是》」)。"""
    sm, tm = _minutes_section(md or "", "摘要"), _minutes_section(md or "", "待辦")
    if not sm or not tm or not _TODO_MARK_RE.search(sm.group(2)):
        return md
    cells = lambda l: [x.strip() for x in l.strip().strip("|").split("|")]
    todo_rows = [l.strip() for l in tm.group(2).splitlines() if l.strip().startswith("|") and not _is_sep(l.strip())][1:]
    todo_rows = [r for r in todo_rows if r.count("|") >= 4 and cells(r)[0] not in ("無", SECTION_MISSING_NOTE)]
    if not todo_rows:
        return md
    known = lambda t: _todo_known(t, [cells(r) for r in todo_rows])
    body = sm.group(2).rstrip()
    out, changed = [], False
    for line in body.splitlines():
        s = line.strip()
        if s.startswith("- ") and _TODO_MARK_RE.search(s):
            kept = _drop_listed_todo_clause([s[2:]], todo_rows, known=known)
            if kept != [s[2:]]:
                changed = True
                if kept and kept[0].strip(" -，,：:"):
                    out.append(line[:len(line) - len(line.lstrip())] + "- " + kept[0].strip())
                continue
        out.append(line)
    if not changed or not any(l.strip().startswith("- ") for l in out):
        return md
    return md[:sm.start(2)] + "\n".join(out) + sm.group(2)[len(body):] + md[sm.end(2):]


# STT 沒在下一個議題前斷句時，「…請劉課長調貨第十五個議題是客戶訂單」的議題編號 (還常聽錯、編號亂跳) 黏在條目尾巴
_GLUED_TOPIC_TAIL_RE = re.compile(r"[，,、\s]*第\s*[\d一二三四五六七八九十百]{1,4}\s*個?\s*[議意]題(?:\s*[是為]?\s*[\u4e00-\u9fff]{0,4})?\s*[。.]?\s*$")


def cut_glued_topic_numbers(md: str) -> str:
    """摘要／決議條目尾巴黏著的「第N個議題(是X)」拿掉 (前面至少留 6 個字)；條目開頭的「第28議題品質異常：」是議題名稱，不動。"""
    if not md or not re.search(r"[議意]題", md):
        return md
    for sec in ("摘要", "決議"):
        m = _minutes_section(md, sec)
        if not m:
            continue
        lines = m.group(2).split("\n")
        for i, line in enumerate(lines):
            if line.lstrip().startswith("- "):
                cut = _GLUED_TOPIC_TAIL_RE.sub("", line)
                if cut != line and len(re.sub(r"[\s\-，,：:]", "", cut)) >= 6:
                    lines[i] = cut
        md = md[:m.start(2)] + "\n".join(lines) + md[m.end(2):]
    return md


_RECAP_BULLET_RE = re.compile(r"^(?:今日|本次|今天)?(?:會議)?(?:總結|結論|小結)\s*[：:]\s*")


def drop_recap_echo_bullets(md: str) -> str:
    """摘要裡模型自己寫的「- 今日總結：決議11月28日完成報到，決議產線加開一站檢查，待辦黃專員2月15日前提出改善報告」：
    每一個子句都已經寫在決議或待辦裡時整條拿掉 (摘要至少留一條)。11-05 260 份紀要有 23 條，多半是 1 分鐘會議。"""
    sm = _minutes_section(md or "", "摘要")
    if not sm:
        return md
    rest = "".join((_minutes_section(md, t) or sm).group(2) for t in ("待辦", "決議") if _minutes_section(md, t))
    rest_t = _fact_text(rest)
    if not rest_t:
        return md
    body = sm.group(2).rstrip()
    lines = body.splitlines()
    items = [l for l in lines if l.strip().startswith("- ")]
    drop = []
    for l in items:
        text = l.strip()[2:]
        m = _RECAP_BULLET_RE.match(text)
        if not m:
            continue
        clauses = [re.sub(r"^(?:決議|待辦(?:事項)?)\s*(?:是|為|：|:)?", "", c.strip()) for c in _CLAUSE_SPLIT_RE.split(text[m.end():])]
        clauses = [_fact_text(c) for c in clauses if len(c.strip()) >= 2]
        if clauses and all(_longest_common_run(c, rest_t) >= min(4, len(c)) for c in clauses):
            drop.append(l)
    if not drop or len(drop) == len(items):
        return md
    kept = [l for l in lines if l not in drop]
    return md[:sm.start(2)] + "\n".join(kept) + sm.group(2)[len(body):] + md[sm.end(2):]


# 一條裡塞了好幾條「標籤：內容」(「- 萬市活動：45 萬 - 客戶訂單：200 臺 - 教育訓練：20 人」，模型沒換行)：最後定稿時在「 - 標籤：」前換行。
# 只是換行，不改選哪些條目 (12-20 試過在選條目前拆：拆出來的片段多佔名額、擠掉別的議題，.228 625 場有 1 場變差 → 改成定稿才拆)。
# 前面是數字的「10 - 20」不拆；只有標籤沒內容的片段 (「- 公安：」) 拿掉。.228 已存紀要 625 場有 14 場這樣。
_GLUED_ITEM_RE = re.compile(r"(?<!\d)\s+-\s+(?=(?![\d０-９])[^\s|：:\-]{1,12}[：:](?!//))")   # 標籤不是時間／比分 (數字開頭)、不是網址 (Mac P224 低3)
_EMPTY_LABEL_RE = re.compile(r"^[^：:]{1,12}[：:]\s*$")


def split_glued_bullets(md: str) -> str:
    """摘要／決議段裡黏在同一行的「- A：x - B：y」拆成兩條 (接在 drop_duplicate_bullets 前，拆出來和別條重複的會被拿掉)。"""
    out = md or ""
    for sec in ("摘要", "決議"):
        m = _minutes_section(out, sec)
        if not m:
            continue
        new_lines, changed = [], False
        for l in m.group(2).split("\n"):
            body = l.strip()
            parts = [x.strip() for x in _GLUED_ITEM_RE.split(body[2:])] if body.startswith("- ") else []
            if len(parts) < 2:
                new_lines.append(l)
                continue
            keep = [x for x in parts if x and not _EMPTY_LABEL_RE.match(x)]
            new_lines += [f"- {x}" for x in keep] or [l]
            changed = True
        if changed:
            out = out[:m.start(2)] + "\n".join(new_lines) + out[m.end(2):]
    return out


# 待辦事項欄只寫到話題的「上線測試的部分」(逐字稿「…上線測試的部分請楊工程師安排」，事項取了前半句)：定稿時去掉「的部分／這部分／方面」。
# 只改最後的字，不改挑哪幾列 (12-20 試過在抽待辦時就改寫，事項文字影響後面挑列，630 場有 35 場別的待辦列被換掉 → 改成定稿才改)。
# .228 已存紀要 630 場有 34 場 39 格 (37 格「上線測試的部分」)。
_TODO_TOPIC_TAIL_RE = re.compile(r"^(.{2,}?)(?:的部分|方面)$")
# 「補齊缺少的部分」「修改報告不足的部分」「刪除重複的部分」：「的部分」是受詞，不去 (Mac P224 低4；「確認這部分」也是，所以「這部分」不去)
_TODO_OBJECT_TAIL = "少足複下餘漏誤改增他出缺完好錯多夠到"


def tidy_todo_topic_items(md: str) -> str:
    """待辦表的事項格「X的部分／X方面」→「X」(X 至少 2 字)；表頭、分隔列、其他段不動。"""
    m = _minutes_section(md or "", "待辦")
    if not m:
        return md
    out, changed = [], False
    for l in m.group(2).split("\n"):
        st = l.strip()
        if st.startswith("|") and not set(st) <= set("|-: "):
            cells = st.strip("|").split("|")
            mt = _TODO_TOPIC_TAIL_RE.match(cells[0].strip()) if cells else None
            if mt and cells[0].strip().endswith("的部分") and mt.group(1)[-1] in _TODO_OBJECT_TAIL:
                mt = None
            if mt and cells[0].strip() not in _TODO_HEADER_ECHO:
                cells[0] = f" {mt.group(1)} "
                l, changed = "|" + "|".join(cells) + "|", True
        out.append(l)
    return md if not changed else md[:m.start(2)] + "\n".join(out) + md[m.end(2):]


_CJK_ANY_RE = re.compile(r"[\u4e00-\u9fff]")
# 日文 (含假名) 的事項不動：「木曜日までに…」「金曜日に報告」拿掉日期會剩「までに…」「に報告」(12-20，助詞接在日期後面，不像中文的「前／之前」)
_KANA_RE = re.compile(r"[\u3040-\u30ff]")


def drop_todo_item_redundancy(md: str) -> str:
    """待辦表 (中文列) 的事項格重複寫了負責人或時間 (「| 李協理週五回報交期 | 李協理 | 週五 |」，模型寫的)：定稿時
    去掉開頭的負責人、和時間欄相同的日期 (連同前面的「在／於」、後面的「前」)；剩不到 2 字就不動。
    .228 已存紀要 630 場 3,546 列：開頭重複負責人 36 列 (17 場)、夾著同樣時間 49 列 (30 場)。只改字、不改挑哪幾列 (12-20)。"""
    m = _minutes_section(md or "", "待辦")
    if not m:
        return md
    out, changed = [], False
    for l in m.group(2).split("\n"):
        st = l.strip()
        cells = st.strip("|").split("|") if st.startswith("|") and not set(st) <= set("|-: ") else []
        if len(cells) >= 3 and cells[0].strip() not in _TODO_HEADER_ECHO and not _KANA_RE.search(cells[0]):
            item, owner, when = cells[0].strip(), cells[1].strip(), cells[2].strip()
            new = item
            rest = new[len(owner):] if owner else ""
            # 負責人後面接「的／門／之／們」是詞的一部分 (王經理的簡報、工程部門)；剩幾個字在去掉冒號之後才算 (Mac P224 低2)
            if _CJK_ANY_RE.search(owner) and new.startswith(owner) and rest[:1] not in ("的", "門", "之", "們") \
                    and len(rest.lstrip("：:，, ")) >= 2:
                new = rest.lstrip("：:，, ")
            if len(new.lstrip("：:，, ")) >= 2:      # 事項開頭的標點 (「：是訂單調貨」) 去掉
                new = new.lstrip("：:，, ")
            base = re.sub(r"(?:之前|以前|前)$", "", when)
            # 時間要有邊界：前面不是數字／斜線，後面不是日期的延續 (下週「一」、12月「份」、10/1「5」)；出現兩次以上不動 (不冪等，P224 R3)
            when_rx = re.compile(r"(?:在|於)?\s*(?<![\d/])" + re.escape(base)
                                 + r"(?![\d０-９一二三四五六日天月號份底初中旬年/\-~～.])\s*(?:之前|以前|前)?")
            if _CJK_ANY_RE.search(new) and len(base) >= 2 and base not in ("-", "—", "無", "待定") \
                    and len(when_rx.findall(new)) == 1:
                cut = when_rx.sub("", new, count=1).strip("：:，, ")
                if len(cut) >= 2:
                    new = cut
            if new != item:
                cells[0] = f" {new} "
                l, changed = "|" + "|".join(cells) + "|", True
        out.append(l)
    return md if not changed else md[:m.start(2)] + "\n".join(out) + md[m.end(2):]


# 「決議是」的「是」被聽成同音字 (「決議試替代料持續驗證」「決議室李協理出差新加坡」「決議市…」「決議師…」)，抄進紀要。
# 「決議室／市／師」不成詞；「決議試」排除「試行／試辦／試用／試驗／試點」(決議試行三個月是對的)。.228 已存紀要 630 場 13 處 (12-20)。
# 12-20 第二版：和逐字稿共用 zh_text.DECISION_SHI_RE (前面要是「X方面，」、後面排除常見真詞；第一版會把「決議試算／試營運／市場」改錯)
from zh_text import DECISION_SHI_RE as _DECISION_SHI_RE  # noqa: E402


def fix_decision_shi(md: str) -> str:
    """摘要／決議段的條目裡「決議試／室／市／師X」→「決議是X」(定稿才改字)。"""
    out = md or ""
    for sec in ("摘要", "決議"):
        m = _minutes_section(out, sec)
        if not m:
            continue
        body = m.group(2)
        new = "\n".join(_DECISION_SHI_RE.sub("決議是", l) if l.strip().startswith("- ") else l for l in body.split("\n"))
        if new != body:
            out = out[:m.start(2)] + new + out[m.end(2):]
    return out


def drop_duplicate_bullets(md: str) -> str:
    """摘要與決議寫了同一條 (去掉標點空白後相同) 時拿掉後面那條；該段因此變空時保留。
    (c8cf7b6 en_short：「- Safety refresher by August 15, David responsible」摘要、決議各一條，e2e 重複條目 1)"""
    seen, out_md = set(), md
    for sec in ("摘要", "決議"):
        m = _minutes_section(out_md or "", sec)
        if not m:
            continue
        lines = m.group(2).split("\n")
        items = [l for l in lines if l.strip().startswith("- ")]
        # 數字之間的「.」留著 (Mac P224 R2：「工時：1.5 小時」和「工時：15 小時」原本 key 相同、被當重複拿掉)
        key = lambda l: re.sub(r"[\s，,。、：:；;]|(?<!\d)\.|\.(?!\d)", "", l.strip()[2:]).lower()
        # 依位置判斷：同一個 key 第一次出現的留下，後面的 (含前面段落已經寫過的) 拿掉。
        # S18 fuzz：原本記「已刪過的行文字」，同一條重複 3 次只刪 1 次，而且刪的是第一條
        drop, local = set(), set()
        for i, l in enumerate(lines):
            if not l.strip().startswith("- "):
                continue
            ph = _is_placeholder_item(l.strip()[2:])   # 12-21 Mac P228 低2：None／なし／없음／「無。」也算佔位 (原本只認「無」)
            k = "\0placeholder" if ph else key(l)   # R6：同一段裡不同寫法的佔位 (None／N/A、なし／特になし、無／（無）) 也只留第一條
            # 佔位「無」每段留一條 (跨段不算重複)；同一段裡重複的「無」也拿掉 (12-20 ko_short 決議段「- 無」三條)
            if (not ph and (k in seen or k in local)) or (ph and k in local):
                drop.add(i)
            local.add(k)
        seen |= local
        if drop and len(drop) < len(items):
            kept = [l for i, l in enumerate(lines) if i not in drop]
            out_md = out_md[:m.start(2)] + "\n".join(kept) + out_md[m.end(2):]
    return out_md

_PLACEHOLDER_ITEM_RE = re.compile(r"^(?:[-*•]\s*)*\**\s*(?:無|none|n/?a|nothing|（無）|\(none\))\s*[.。]?\s*\**$", re.I)
_PLACEHOLDER_ITEM_CJK_RE = re.compile(r"^\s*(?:なし|特になし|없음|해당\s*없음)\s*[.。]?\s*$")


def _is_placeholder_item(text: str) -> bool:
    """條目文字是不是佔位：無／None／N/A／（無）… (_PLACEHOLDER_ITEM_RE)、日文なし／特になし、韓文없음、SECTION_MISSING_NOTE。"""
    t = (text or "").strip()
    return t == SECTION_MISSING_NOTE or bool(_PLACEHOLDER_ITEM_RE.match(t)) or bool(_PLACEHOLDER_ITEM_CJK_RE.match(t))


# 英文紀要／逐段重點裡的會議資訊行（提示詞明講不要寫會議日期、出席者）：外語會議（越南語 6 分 e2e 2 次、離線 2 次，11-18）
# 英文提示詞看不懂逐字稿時整份照範本編，「- Meeting held on 2023-05-15」「- Attendees: A, B, C」「- Duration: 30 minutes」
# 「- Key Participants: Dr. Nguyen…」全是逐字稿沒有的。.228 存檔 640 份中文／英文紀要沒有一行符合（中文的 _META_RE 另外處理）。
_EN_META_RE = re.compile(r"^(?:\*\*)?(?:meeting\s+(?:held|date|time)\b|(?:meeting\s+)?(?:date|time|attendees?|participants?|key\s+participants"
                         r"|duration|location|venue)\s*(?:\*\*)?\s*[:：])", re.IGNORECASE)


def drop_meeting_meta_bullets(md: str) -> str:
    """摘要／決議段拿掉英文的會議資訊行 (_EN_META_RE)；整段只剩這種行時不動 (避免整段空白)。"""
    for sec in ("摘要", "決議"):
        m = _minutes_section(md or "", sec)
        if not m:
            continue
        lines = m.group(2).split("\n")
        items = [l for l in lines if l.strip().startswith("- ")]
        meta = [l for l in items if _EN_META_RE.match(l.strip()[2:].strip())]
        if not meta or len(meta) == len(items):
            continue
        md = md[:m.start(2)] + "\n".join(l for l in lines if l not in meta) + md[m.end(2):]
    return md


_GLUED_PLACEHOLDER_RE = re.compile(r"^(\s*- .*[^\s\-].*?)\s+-\s*(?:無|None)\s*$")


def drop_placeholder_items(md: str) -> str:
    """摘要／決議段已有實際條目時，拿掉佔位的「- 無」「- None」「- - None」(結尾總結補進決議後，模型原本寫的 None 還留著)。
    11-05 228：60 份英文 e2e 紀要有 7 份決議段夾著 None，其中 2 份因此有重複條目 (en_long「- None」兩次)。
    黏在實際條目行尾的「- 12月3日前完成報到，王經理主持面試 - 無」(12-03 4B，換行被吃掉) 只剪掉行尾那段。"""
    for sec in ("摘要", "決議"):
        m = _minutes_section(md or "", sec)
        if not m:
            continue
        lines = m.group(2).split("\n")
        unglued = [_GLUED_PLACEHOLDER_RE.sub(r"\1", l) for l in lines]
        if unglued != lines:
            md = md[:m.start(2)] + "\n".join(unglued) + md[m.end(2):]
            m, lines = _minutes_section(md, sec), unglued
        items = [l for l in lines if l.strip().startswith("- ")]
        holders = [l for l in items if _PLACEHOLDER_ITEM_RE.match(l.strip()[2:].strip())
                   or _PLACEHOLDER_ITEM_CJK_RE.match(l.strip()[2:].strip())]   # 12-21 Mac P228 R6：日文なし、韓文없음 夾在真條目中間也拿掉
        if not holders or len(holders) == len(items):
            continue
        md = md[:m.start(2)] + "\n".join(l for l in lines if l not in holders) + md[m.end(2):]
    return md

# 逐字稿正文 (結尾總結之前) 裡明講的交辦 → 待辦表列。qwen3:1.7b 單次紀要的待辦表常只寫 1–2 列：
# 11-04 離線 37 份 1–15 分鐘 e2e 逐字稿，劇本有負責人的議題 3 分鐘 7 個、5 分鐘 13 個，紀要待辦表平均只有 1.4–1.5 列。
# 只認有明確交辦用語的負責人 (「請X」「由X」「交給X」「負責人是X」、子句開頭的「X負責／會／要」) 且同一子句或相鄰子句有期限
# (「上週三」這類過去的不算)；事項取負責人後面的動作，只有「負責／主持」時改取相鄰子句或前半句。
# 劇本核對：115 列中 104 列的負責人與期限都對得上同一個議題，其餘 11 列是 STT 聽錯的名字或日期 (刀課長、週一→週日)。
_BODY_OWNER = _NAME_CHAR + r"{1,3}?(?:經理|副理|協理|主任|專員|工程師|處長|課長|組長|主管)"
_BODY_CUE_RE = re.compile(r"(?:請|由|交給|交由)\s*(" + _BODY_OWNER + r")|負責人\s*(?:是|為)?\s*(" + _BODY_OWNER + r")"
                          r"|^(?:這件事|並|再)?\s*(" + _BODY_OWNER + r")\s*(?=負責|會|要|將|主持|安排|在)")
_BODY_TOPIC_CUT_RE = re.compile(r"第\s*\S{1,3}\s*個?\s*[議意]題")     # STT 沒斷句時，下一個議題的開頭不算進這句
_BODY_JUNK_RE = re.compile(r"[A-Za-z\-]*(?=[A-Za-z\-]*\d)(?=[\dA-Za-z\-]*[A-Za-z])[\dA-Za-z\-]{4,}")   # 字母數字混雜的碎片
_BODY_BARE_RE = re.compile(r"^(?:負責|主持|主吃|處理|安排|跟進|追蹤)?$")      # 「主吃」：STT 把主持聽壞
_BODY_LEAD_RE = re.compile(r"^(?:這件事|並且?|再|然後|在|於|要|會|將|請|由|負責|之前|以前|前|希望|把|先)+")


def _body_due(clause: str):
    """子句裡的期限。有「…前」的優先 (「下週會再安排四場面試由王經理主持希望在12月3日前完成報到」取 12月3日前，
    不取「下週」，11-04 夜間 3 分鐘實錄)；「上週三樓產線發生…」這類過去的不算。"""
    found = [m for m in _TIME_RE.finditer(clause) if clause[max(0, m.start() - 1):m.start()] not in ("上", "昨")]
    return next((m for m in found if re.match(r"\s*(?:之前|以前|前)", clause[m.end():])), found[0] if found else None)


def _body_action(text: str) -> str:
    """去掉期限 (連同「在…前」)、開頭的虛詞與結尾標點，只留動作。"""
    m = _body_due(text)
    if m:
        text = re.sub(r"(?:在|於)?\s*\0\s*(?:之前|以前|前)?", "", text[:m.start()] + "\0" + text[m.end():])
    text = re.sub(r"^(?:負責|主持|主吃)(?=希望|並|然後|在|於)", "", _drop_cjk_spaces(text))
    text = re.sub(r"^(?:負)+(?!責)", "", text)        # 「負責」聽壞成「負負請交初稿」「負回覆客戶」
    # 下一個議題沒斷句、編號也聽壞 (「送到財務部第11個已提是公啊」「交初稿第11」)；句尾語氣詞 (「完成報到好」)
    # 「第」也漏掉、或編號多唸一個字時 (「回覆客戶七個一提是招募」「第六十一一個議題」，5 分鐘 e2e)
    text = re.split(r"第\s*[\d一二三四五六七八九十]{1,4}(?:\s*個?.{0,2}?[題提體]|\s*$)"
                    r"|(?<![\d一二三四五六七八九十])[\d一二三四五六七八九十]{1,3}\s*個\s*[一議意已][提題體]", text, maxsplit=1)[0]
    text = re.sub(r"(?<=.{3})[好吧啊]$", "", text)
    return re.sub(r"[.。，,、]+$", "", _BODY_LEAD_RE.sub("", text))


def transcript_todo_rows(transcript: str, max_rows: int = 8) -> List[str]:
    """逐字稿正文中「有交辦用語的負責人＋期限」→「| 事項 | 負責人 | 時間 |」列 (中文逐字稿；結尾總結另由 merge_recap_into_minutes 處理)。"""
    return [f"| {item} | {owner} | {when} |" for item, owner, when, _ in _transcript_todos(transcript, max_rows)]


def _transcript_todos(transcript: str, max_rows: int = 12) -> List[tuple]:
    """(事項, 負責人, 時間, 出處子句) 的清單；出處用來比對模型寫的同一件事。"""
    text = (transcript or "").strip()
    if not text or detect_language(text) == "en":
        return []
    parts = split_with_recap(text)
    if len(parts) >= 2 and is_recap_chunk(parts[-1]):
        cut = text.rfind(parts[-1][:30])
        text = text[:cut] if cut > 0 else text
    clauses = [c.strip() for x in _CLAUSE_SPLIT_RE.split(text) for c in _BODY_TOPIC_CUT_RE.split(x) if c and c.strip()]
    rows, seen = [], set()
    for i, c in enumerate(clauses):
        mo = _BODY_CUE_RE.search(c)
        if not mo:
            continue
        owner = next(g for g in mo.groups() if g)
        before, after = c[:mo.start()], c[mo.end():]
        nxt = clauses[i + 1] if i + 1 < len(clauses) else ""
        prv = clauses[i - 1] if i > 0 else ""
        mt, item, src = _body_due(c), "", c
        if mt is None and nxt and _body_due(nxt) and not _BODY_CUE_RE.search(nxt) and len(nxt) <= 16:
            # 「這件事由王經理負責，週五前回覆客戶」「請李協理跟對方確認，週五回報」
            mt, a, src = _body_due(nxt), _body_action(after), nxt
            item = a if not _BODY_BARE_RE.match(a) else _body_action(nxt)
        elif mt is None and mo.group(2) and prv and _body_due(prv):
            # 「…並在6月14日前完成全員複訓，負責人是張工程師」
            mt, src = _body_due(prv), prv
            segs = [x for x in re.split(r"並|然後", prv) if _body_due(x)] or [prv]
            item = _body_action(segs[-1])
        elif mt is not None:
            a = _body_action(after) if mt.start() >= mo.end() else _body_action(_drop_cjk_spaces(after))
            if _BODY_BARE_RE.match(a) and before:   # 「下週會再安排四場面試由王經理主持」
                m0 = _body_due(before)       # 「面試了12位候選人下週會再安排六場面試」：從時間後面取，前一句的尾巴不要
                lead = before[m0.end():] if m0 is not None and len(before[m0.end():].strip()) >= 2 else before
                segs = [x for x in re.split(r"並|然後", lead) if x.strip()] or [lead]
                a = _body_action(segs[-1])[-12:]
            item = a
            nd = _body_due(nxt) if nxt and len(nxt) <= 16 and not _BODY_CUE_RE.search(nxt) else None
            if nd is not None and not re.match(r"\s*(?:之前|以前|前)", src[mt.end():]) \
                    and re.match(r"\s*(?:之前|以前|前)", nxt[nd.end():]):
                mt, src = nd, nxt      # 「下週會再安排四場面試由王經理主持，希望在12月3日前完成報到」：期限取後一句帶「前」的
        item = _BODY_JUNK_RE.split(item, 1)[0]     # 「回覆客戶PLOG1T-E是工業…」：下一個議題聽壞、沒斷句
        if mt is None or len(item) < 2:
            continue
        if "把" in before and re.search(r"交[給由]\s*$", c[:mo.start(1) if mo.group(1) else mo.start()]):
            # 「請各部門在週一前把名單交給李協理」：李協理是收件的窗口，事項寫成整句才不會像是他要交名單
            item = _body_action(re.split(r"請|[.。]", before)[-1]) + "交給" + owner   # 「還剩8個名額請各部門把名單…」只留請後面
        key = (re.sub(r"\s", "", item), owner)
        if key in seen:
            continue
        seen.add(key)
        when = mt.group(1).replace(" ", "")
        if re.match(r"\s*(?:之前|以前|前)", src[mt.end():]) and not when.endswith("前"):
            when += "前"          # 與模型寫的「10月7日前」「週五前」一致
        # 格子裡的「|」會讓待辦表欄位錯開 (N10 fuzz)：換成全形「｜」
        rows.append((_cut_item(item).replace("|", "｜"), owner.replace("|", "｜"), when.replace("|", "｜"), f"{prv}{c}{nxt}"))
        if len(rows) >= max_rows:
            break
    return rows


def _longest_common_run(a: str, b: str) -> int:
    if not a or not b:
        return 0
    return difflib.SequenceMatcher(None, a, b, autojunk=False).find_longest_match(0, len(a), 0, len(b)).size



# 單次紀要 (短會議) 漏掉的議題：qwen3:1.7b 依議題順序寫摘要，名額 (輸出長度) 用完就停，後面的議題整個不見。
# 11-05 離線 3／5 分鐘 e2e 紀要各 33 份 (劇本 7／13 個議題)：3 分鐘第 6 個議題 (韌體) 29 份完全沒寫到；
# 5 分鐘第 8、10 個議題 (庫存、上線) 33／32 份沒寫到。逐字稿裡「第N個議題是…」的段落在紀要裡找不到時，用該段開頭的原句補一條摘要。
_TOPIC_MARK_RE = re.compile(r"第\s*[\d一二三四五六七八九十]{1,3}\s*個?\s*[議意]題\s*[，,]?\s*[是為：:]?\s*")
_TOPIC_FACT_RE = re.compile(r"\d{1,2}月\d{1,2}日|\d+(?:\.\d+)?(?:%|萬元?|億|臺|人|件|位|天|小時|輪|場|款|支|個)")
_ZH_DIGIT = {"一": 1, "二": 2, "兩": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
_ZH_NUM_RE = re.compile(r"(?<![一二三四五六七八九十兩百千萬])([一二三四五六七八九兩]?十[一二三四五六七八九]?|[一二三四五六七八九兩])"
                        r"(?=(?:月|日|號|%|萬|臺|人|件|位|天|小時|輪|場|款|支|個))")


def _zh_small_num(t: str) -> int:
    if "十" not in t:
        return _ZH_DIGIT[t]
    a, b = t.split("十", 1)
    return (_ZH_DIGIT[a] if a else 1) * 10 + (_ZH_DIGIT[b] if b else 0)


_MD_SLASH_RE = re.compile(r"(?<![\d/.])(1[0-2]|0?[1-9])/(3[01]|[12]\d|0?[1-9])(?![\d/.])")


def _slash_dates_to_cn(text: str) -> str:
    """「10/7」→「10月7日」：模型 (4B) 常把日期寫成 M/D，逐字稿是「10月7日」；比對前統一 (12-03 .228 3 分 4B：
    「| 劉課長送預算表 | 劉課長 | 10/7前 |」又被補一列「| 送到財務部 | 劉課長 | 10月7日前 |」，摘要「交期延至10/10」的議題又補一條)。"""
    return _MD_SLASH_RE.sub(lambda m: f"{int(m.group(1))}月{int(m.group(2))}日", text or "")


def _fact_text(text: str) -> str:
    """比對用：去掉空白與標點、臺／台統一、「10/7」改「10月7日」、「十二月三日／百分之九十／十五位」改成阿拉伯數字。"""
    t = re.sub(r"[\s，,。、：:；;|\-]", "", _slash_dates_to_cn(text)).replace("台", "臺").replace("％", "%")
    t = re.sub(r"(?<=[萬億千])元", "", t)        # 「200萬元」與「200萬」算同一個數量 (11-05 3 分鐘 e2e：預算那段被重複補了一條)
    t = re.sub(r"百分之([一二三四五六七八九]?十[一二三四五六七八九]?|[一二三四五六七八九]|\d+)",
               lambda m: f"{m.group(1) if m.group(1).isdigit() else _zh_small_num(m.group(1))}%", t)
    return _ZH_NUM_RE.sub(lambda m: str(_zh_small_num(m.group(1))), t)


# 段落也在「第九個是…」(STT 漏了「議題」) 結束，否則下一個議題的日期會被當成這一段的 (5 分鐘 e2e：庫存那段吃到教育訓練的 5月25日)
_TOPIC_CUT_RE = re.compile(r"第\s*[\d一二三四五六七八九十]{1,3}\s*個?\s*(?:[議意]題|是)")


def _topic_segments(body: str) -> List[str]:
    marks = list(_TOPIC_MARK_RE.finditer(body))
    segs = []
    for i, m in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(body)
        cut = _TOPIC_CUT_RE.search(body, m.end(), end)
        segs.append(body[m.end():cut.start() if cut else end].strip(" ，,。"))
    return [x for x in segs if len(x) >= 8]


def _topic_said(seg: str, md_facts: str, bullets: List[str], window: int = 90) -> bool:
    """這個議題紀要裡已經寫到了嗎：開頭 30 字與某條摘要／決議有 5 字以上相同，或段落開頭 window 字內的日期出現在紀要，
    或兩個以上的數量 (85%、12萬元、3天…) 出現在紀要。只看開頭：STT 漏掉下一個議題的編號時，後面會黏著別的議題。"""
    t = _fact_text(seg)
    if any(_longest_common_run(t[:30], _fact_text(b)) >= 5 for b in bullets):
        return True
    facts = {m.group(0) for m in _TOPIC_FACT_RE.finditer(t[:window])}
    if any("月" in f and f in md_facts for f in facts):
        return True
    return sum(f in md_facts for f in facts) >= 2


def _topic_bullet(seg: str, min_len: int = 28, max_len: int = 46) -> str:
    out = ""
    for c in _CLAUSE_SPLIT_RE.split(re.sub(r"\s+", " ", seg)):
        c = c.strip()
        if not c:
            continue
        nxt = f"{out}，{c}" if out else c
        if out and len(nxt) > max_len:
            break
        if len(nxt) > max_len:      # 第一個子句就太長 (STT 沒斷句)：截斷，但不留半個數字或日期 (「修正版預計 6」)
            nxt = re.sub(r"[\s\d.]*(?:\d\s*月\s*\d*)?$", "", nxt[:max_len]).rstrip(" ，,") or nxt[:max_len]
        out = nxt
        if len(out) >= min_len:
            break
    return out


def fill_missing_topics(md: str, transcript: str, max_bullets: int = 10) -> str:
    """單次紀要的摘要補上漏掉的議題 (見 _TOPIC_MARK_RE 上的說明)。只認中文逐字稿裡「第N個議題」的段落 (結尾總結不算)，
    已經寫到的議題 (_topic_said) 不補；補的條目是該段開頭的原句 (約 28–46 字)，接在摘要最後，摘要最多 max_bullets 條。
    11-05 離線重放 (3 分鐘 33 份／5 分鐘 33 份)：議題事實出現在紀要 197/231 → 227/231、293/429 → 394/429；
    摘要平均 4.8 → 6.2／8.5 條，回顧事實與重複條目不變；1 分鐘 41 份不變。"""
    sm = _minutes_section(md or "", "摘要")
    if not sm or not transcript or not _CJK_RE.search(transcript):
        return md
    parts = split_with_recap(transcript)
    body = transcript[:len(transcript) - len(parts[-1])] if len(parts) > 1 and is_recap_chunk(parts[-1]) else transcript
    segs = _topic_segments(body)
    if len(segs) < 2:
        return md
    text = sm.group(2).rstrip()
    lines = text.splitlines()
    real = [l.strip()[2:].strip() for l in lines if l.strip().startswith("- ") and l.strip()[2:].strip() not in ("無", SECTION_MISSING_NOTE)]
    dm = _minutes_section(md, "決議")
    decisions = [l.strip()[2:] for l in (dm.group(2).splitlines() if dm else []) if l.strip().startswith("- ")]
    md_facts = _fact_text(md)
    add: List[str] = []
    for seg in segs:
        if len(real) + len(add) >= max_bullets:
            break
        if _topic_said(seg, md_facts, real + add + decisions):
            continue
        b = _topic_bullet(seg)
        if len(b) >= 8:
            add.append(b)
            md_facts += _fact_text(b)
    if not add:
        return md
    if not real:        # 摘要只有「- 無」或缺段說明：換掉
        lines = [l for l in lines if not l.strip().startswith("- ")]
    body_lines = lines + [f"- {b}" for b in add]
    return md[:sm.start(2)] + "\n".join(body_lines) + sm.group(2)[len(text):] + md[sm.end(2):]

_VAGUE_WHEN = {"下週", "本週", "這週", "明天", "今天", "月底", "年底", "近期", "盡快", "儘快"}


def merge_body_todos(md: str, transcript: str, max_rows: int = 10) -> str:
    """單次紀要 (短會議)：待辦表補上逐字稿正文裡明講、表上還沒有的交辦 (_transcript_todos)。
    - 同一負責人已有一列，且期限相同或事項有兩個以上相同的字：視為已列。
    - 模型寫的列負責人對不上逐字稿 (「-」)，且事項裡有連續三個字出現在交辦那句：補上負責人 (與期限)，不另加一列。
      (只看同一天期限或零散的相同字會補錯：「出差報告」與「許經理會在5月25日前提出改善報告」只有「報告」相同。)
      例：「| 送交預算表 | - | 10月7日前 |」+「預算表請劉課長在10月7日前送到財務部」→「| 送交預算表 | 劉課長 | 10月7日前 |」。
    - 表上的「無」佔位列換掉。"""
    if not md or not transcript:
        return md
    orig, md = md, ground_todo_table(md, transcript)        # 先知道模型寫的負責人哪些對不上逐字稿
    if _open_todo_table(md) != md and _transcript_todos(transcript, max_rows=max_rows):
        md = _open_todo_table(md)
    m = _minutes_section(md, "待辦")
    if not m:
        return orig
    body = m.group(2).rstrip("\n").splitlines()
    table = [l for l in body if l.strip().startswith("|") and not _is_sep(l.strip())]
    if not table:
        return orig
    cells = lambda l: [x.strip() for x in l.strip().strip("|").split("|")]
    norm = lambda x: re.sub(r"[\s，,。、：:前]", "", x)
    placeholder = [l for l in table[1:] if cells(l)[0] in ("無", SECTION_MISSING_NOTE)]
    real = [l for l in table[1:] if l not in placeholder and len(cells(l)) >= 3]
    rows = [cells(l) for l in real]
    table_text = norm(" ".join(" ".join(c) for c in rows))
    add, filled = [], {}
    for item, owner, when, ctx in _transcript_todos(transcript, max_rows=max_rows):
        if norm(item) in table_text:
            continue
        known = rows + [[a, b, c] for a, b, c, _ in add]
        ctx_n = norm(ctx).replace(norm(owner), "")         # 比對交辦那句時不算負責人的名字本身
        run = lambda x: _longest_common_run(norm(x).replace(norm(owner), ""), ctx_n)
        k = next((k for k, c in enumerate(rows) if c[1] in _TODO_SKIP and k not in filled
                  and _longest_common_run(norm(c[0]), norm(ctx)) >= 3), None)    # 負責人欄空著：名字聽壞的「王精理主持面」也算
        if k is not None:
            c = rows[k]
            filled[k] = [c[0], owner, c[2] if c[2] not in _TODO_SKIP else when] + c[3:]
            continue
        same = [c for c in known if c[1] not in _TODO_SKIP and (owner in c[1] or c[1] in owner)
                and (_slash_dates_to_cn(norm(c[2])) == _slash_dates_to_cn(norm(when))   # 「10/7前」與「10月7日前」同一天
                     or len(set(norm(item)) & set(norm(c[0]))) >= 2
                     # 「| 送預算表 | 劉課長 | - |」與「預算表請劉課長在10月7日前送到財務部」：沒寫期限的列與交辦那句有三個字相連
                     or (c[2] in _TODO_SKIP and run(c[0]) >= 3))]
        if same:
            # 同一件事、模型那列沒寫期限 (「| 王經理主持面試 | 王經理 | - |」)，或只寫了「下週」這類模糊的時間、交辦那句有明確日期
            # (11-05 3 分鐘 e2e「| 面試 | 王經理 | 下週 |」，講稿是「下週會再安排四場面試…希望在12月3日前完成報到」)：補上交辦那句的期限
            dated = bool(re.search(r"月\s*\S{1,3}\s*[日號]", when))
            k = next((k for k, c in enumerate(rows) if c in same and k not in filled
                      and (c[2] in _TODO_SKIP or (dated and norm(c[2]) in _VAGUE_WHEN))), None)
            if k is not None:
                filled[k] = rows[k][:2] + [when] + rows[k][3:]
            continue
        add.append((item, owner, when, ctx))
    add = add[:max(0, max_rows - len(real))]
    if not add and not filled:
        return orig
    swap = {real[k]: "| " + " | ".join(v) + " |" for k, v in filled.items()}
    new_body = [swap.get(l, l) for l in body if l not in placeholder] + [f"| {a} | {b} | {c} |" for a, b, c, _ in add]
    rest = md[m.end():]
    out = md[:m.start(2)] + "\n".join(new_body) + ("\n\n" + rest.lstrip("\n") if rest.strip() else "\n")
    return out.rstrip() + "\n" if orig.endswith("\n") else out.rstrip()


def keep_alive_plan(n_chunks: int, sec_per_chunk: int = 75, cap: int = 1800, margin: int = 120) -> List[Optional[int]]:
    """分段整理時每一段請求要帶的 hailo-ollama keep_alive (秒)；None = 用預設 0 (請求完成即卸載)。

    hailo-ollama 0.5.1 的 keep_alive 從模型載入開始計時、後續請求不會延長；到期若撞上下一段請求會 HTTP 500。
    因此把各段分成「載入視窗」：每個視窗最多 (cap - margin) // sec_per_chunk 段，視窗最後一段帶 0 主動卸載，
    下一段重新載入並重新計時。4 小時會議約 55 段 → 3 個視窗、多 2 次載入 (每次約 8–15 s)。"""
    window = max(1, (cap - margin) // sec_per_chunk)
    plan: List[Optional[int]] = []
    for i in range(n_chunks):
        pos = i % window
        size = min(window, n_chunks - (i - pos))
        remaining = size - pos
        plan.append(None if remaining == 1 else margin + sec_per_chunk * remaining)
    return plan


def summary_limit_chunks(n_chars: int, chunk_chars: int, n_chunks: int, recap: bool) -> int:
    """summary_limits() 用的段數：照舊分段 (每段 chunk_chars 字) 估算段數 (有結尾總結再加一段)，且不少於實際段數。
    分段放寬到 1100 字 (CHUNK_SLACK) 後段數變少，條目上限不能跟著變少 (60 分會議 14→13 段，摘要上限會從 9 條變 8 條；
    228 同一份 60 分稿各 2 次：8 條時議題覆蓋 0.8／0.8，9 條時 1.0／1.0)。"""
    return max(n_chunks, -(-max(0, n_chars) // max(1, chunk_chars)) + (1 if recap else 0))


def summary_limits(n_chunks: int) -> Dict[str, int]:
    """長會議紀要的條目上限隨長度增加 (30 分鐘約 7 段 → 摘要 8／待辦 6／決議 3；4 小時約 55 段 → 15／11／6)。"""
    return {"max_summary": min(16, 8 + max(0, n_chunks - 8) // 6),
            "max_todos": min(12, 6 + n_chunks // 10),
            "max_decisions": min(6, 3 + n_chunks // 15)}
