# -*- coding: utf-8 -*-
"""
transcript_polish.py — 逐字稿 LLM 潤稿 (2026-11-10，待辦 #11；2026-11-11 改版)。

兩種模式：
  fix      修同音字與漏字。模型輸出校對後的全文，程式用 difflib 對齊原文，只收同音字替換（pypinyin 拼音相同）
           與 1 字補字，其餘一律保留原文（見 accept_homophone_edits）。
  rewrite  整段重新潤稿。模型輸出整段改寫後文字，較完整，但較容易改掉原意，只能手動觸發。

2026-11-11 GS3 實錄量測（tools：.cc_scratch/pe/polish_eval.py；CER／不計數字 CER，台灣用字修正後的稿為基準）：
  - 舊 fix（模型輸出 [{"from","to"}] 修改清單）：Hailo qwen3:1.7b 與 CPU qwen2.5:3b 幾乎都回空清單，CER 不變。
  - 新 fix（輸出全文）：Hailo qwen3:1.7b 照抄原文（0 處修改）；CPU qwen2.5:3b 只收同音字與 1 字補字時
    SenseVoice 稿 實錄 5 分 0.1791／0.0757 → 0.1761／0.0721、10 分 0.1890／0.0645 → 0.1825／0.0568，事實召回不變；
    Hailo 即時稿 5 分 0.2206／0.1442 → 0.2176／0.1407。
  - rewrite（同一版程式 9b73333，SenseVoice 稿去掉說話人標籤；CER／事實召回）：
      CPU qwen2.5:3b   實錄 5 分 0.1802 → 0.1893、事實 0.896 → 0.866（把人名「李協理」改掉）；5 分第二次錄 0.1731 → 0.1751
      Hailo qwen3:1.7b 實錄 5 分 0.1802 → 0.1781、事實不變；5 分第二次錄 0.1731 → 0.1680、事實不變
    （Hailo 即時稿：CPU 0.2561 → 0.2480、Hailo → 0.2551，事實都不變；網頁預設來源是高精度稿，以它為準。）
  → fix 用 CPU Ollama 優先（llm_backend.cpu_first_backends）、Hailo 備援；rewrite 用 Hailo 優先（CPU 零占用）、CPU 備援。
    只在錄音後執行，錄音一開始就關掉串流（實測：開始錄音 1 秒內 Ollama 停止，CPU 0%），剩下的段落保留原文。

處理方式：
  - 長逐字稿切成數段 (每段約 MAX_CHUNK_CHARS 字)，依序送 LLM，避免小模型上下文過長。
  - 單段 LLM 失敗 → 保留該段原文；rewrite 輸出長度異常或數字被改 → 保留原文。
  - 只透過 llm_backend.aiter_chat_stream 呼叫模型。
"""

import asyncio
import contextlib
import difflib
import logging
import os
import re
from collections import Counter
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from llm_backend import LLMError, aiter_chat_stream
from summary_utils import japanese_spans, to_taiwan_traditional

logger = logging.getLogger(__name__)

MODES = ("fix", "rewrite")
MAX_CHUNK_CHARS = 600
# 每種模式的後端：cpu = CPU Ollama (qwen2.5:3b) 優先、Hailo 備援；hailo = Hailo 優先。量測見檔頭。
# 設了 PI5_POLISH_BACKEND 就兩種模式都用它（量測／除錯用）。
_BACKEND_DEFAULT = {"fix": "cpu", "rewrite": "hailo"}
_BACKEND_OVERRIDE = os.environ.get("PI5_POLISH_BACKEND", "").strip().lower()
POLISH_BACKENDS = {mode: _BACKEND_OVERRIDE or default for mode, default in _BACKEND_DEFAULT.items()}
# 修同音字的引擎：llm = 上面的 LLM 校對全文（預設，較準）；csc = csc_corrector 的 MacBERT4CSC（快 50～80 倍、CER 稍差，
# 量測見 csc_corrector.py 檔頭）。兩者都經過同一道 accept_homophone_edits。網頁每次可選（polish_transcript 的 engine）。
FIX_ENGINES = ("llm", "csc")
FIX_ENGINE = os.environ.get("PI5_POLISH_FIX_ENGINE", "llm").strip().lower()
# LLM 潤稿（rewrite，以及 fix 選 LLM 引擎）前先用 MacBERT 修同音字（這台有裝才做；PI5_POLISH_PRE_CSC=0 關掉）。
# 2026-11-12 量測（cer_num；先在實錄 5 分、第二次錄、10 分選，再用新錄 10／30 分確認；事實都不掉、標籤同序）：
#   rewrite（.cc_scratch/pe/csc_then_rw.py）單獨 MacBERT／單獨 rewrite／先 MacBERT 再 rewrite：三份平均 0.0463／0.0480／0.0459；
#     新錄 10 分 0.0408／0.0413／0.0403、30 分 0.0413／0.0427／0.0402。
#   fix LLM（.cc_scratch/pe/csc_then_fix.py）單獨 MacBERT／單獨 LLM／先 MacBERT 再 LLM：三份平均 0.0463／0.0480／0.0456；
#     新錄 10 分 0.0408／0.0398／0.0383、30 分 0.0413／0.0397／0.0381。
#   只多 MacBERT 的 4–16 s（LLM 本身 200–1530 s）。
PRE_CSC = os.environ.get("PI5_POLISH_PRE_CSC", "1").strip() != "0"
FIX_MAX_INSERT = 1    # fix 補字（漏字）一次最多幾個字；更多視為加內容，保留原文
REQUEST_TIMEOUT_SEC = 120.0
POLL_SEC = 0.5   # 預填中 (還沒有 token) 檢查 should_stop 的間隔
OUTPUT_MIN_TOKENS_PER_SEC = 4.0  # 估整段輸出逾時用：Hailo qwen3:1.7b 約 4.5 tok/s、CPU qwen2.5:3b 約 6 tok/s

_CUT_CHARS = "。！？!?.；;，,"
_LABEL_RE = re.compile(r"^說話人\d+：", re.M)   # 高精度逐字稿每段開頭的說話人標籤，潤稿不能動
_CJK_RE = re.compile(r"^[\u4e00-\u9fff]+$")

FIX_SYSTEM = "你是逐字稿校對工具。只輸出校對後的逐字稿全文，不輸出任何說明。"
REWRITE_SYSTEM = "你是會議逐字稿整理工具。只輸出整理後的文字，不輸出任何說明或標題。"


def _find_cut(line: str, max_chars: int) -> int:
    """超過 max_chars 的單行，優先在後半段的標點後面切開；找不到就硬切。"""
    window = line[:max_chars]
    best = max((window.rfind(c) for c in _CUT_CHARS), default=-1)
    if best >= max_chars // 2:
        return best + 1
    return max_chars


def _split_chunks_with_seps(text: str, max_chars: int = MAX_CHUNK_CHARS) -> Tuple[List[str], List[Optional[str]]]:
    """split_chunks 的本體，另回傳每塊和前一塊之間原本的分隔：None＝不同行（潤稿結果照舊空一行），
    字串＝同一行切開的後半段（切點的空白，通常是空字串），接回時原樣接上。
    2026-11-23：原本一律空一行接回，一位說話人超過 max_chars 的一行在句子中間斷成兩段、後半段沒有「說話人N：」。"""
    if max_chars <= 0:
        raise ValueError("max_chars must be positive")
    pieces: List[Tuple[str, Optional[str]]] = []    # (文字, 同一行的前一段與它之間的空白；新的一行為 None)
    for raw_line in (text or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        sep: Optional[str] = None
        while len(line) > max_chars:
            cut = _find_cut(line, max_chars)
            pieces.append((line[:cut], sep))
            rest = line[cut:]
            line = rest.lstrip()
            sep = rest[:len(rest) - len(line)]
        if line:
            pieces.append((line, sep))

    chunks: List[str] = []
    seps: List[Optional[str]] = []
    buf = ""
    for piece, sep in pieces:
        joint = "\n" if sep is None else sep
        if buf and len(buf) + len(joint) + len(piece) > max_chars:
            chunks.append(buf)
            buf = piece
            seps.append(sep)
        elif buf:
            buf = f"{buf}{joint}{piece}"
        else:
            buf = piece
            seps.append(sep)
    if buf:
        chunks.append(buf)
    return chunks, seps


def split_chunks(text: str, max_chars: int = MAX_CHUNK_CHARS) -> List[str]:
    """依換行切成段落，相鄰段落合併到不超過 max_chars；空行略過。"""
    return _split_chunks_with_seps(text, max_chars)[0]


def build_fix_prompt(chunk: str) -> str:
    return (
        "以下是語音辨識 (ASR) 的逐字稿片段，裡面有同音字誤認與漏字。\n"
        "請輸出校對後的全文：只把錯字改成正確的字、補上明顯漏掉的字；其他文字與標點一律照抄。\n"
        "不要刪減內容、不要改寫句子、不要加標題或說明。\n\n"
        f"逐字稿片段：\n{chunk}"
    )


def build_rewrite_prompt(chunk: str) -> str:
    return (
        "以下是語音辨識的逐字稿片段。請在不增加資訊的前提下，把口語贅詞與明顯錯字整理成通順的書面語。\n"
        "規則：保留所有人名、數字、日期、專有名詞與決議內容；使用原文的語言，不要翻譯；只輸出整理後的文字。\n\n"
        f"逐字稿片段：\n{chunk}"
    )


def protected_spans(text: str) -> List[Tuple[int, int]]:
    """說話人標籤（「說話人1：」）的位置；潤稿的修改碰到就不收。"""
    return [(m.start(), m.end()) for m in _LABEL_RE.finditer(text)]


def term_spans(text: str, terms: Sequence[str]) -> List[Tuple[int, int]]:
    """會議詞彙 (2 字以上) 在 text 裡每次出現的位置：MacBERT 不能改使用者給的詞 (12-04：60 分固定測試詞彙有「楊工程師」，
    會議詞彙套好之後 MacBERT 又把楊改成洋，改壞 2 處)。"""
    spans = []
    for t in terms:
        if len(t) < 2:
            continue
        k = text.find(t)
        while k >= 0:
            spans.append((k, k + len(t)))
            k = text.find(t, k + 1)
    return spans


# 「百分之＋數字」MacBERT 不能改 (12-07)：Qwen3-ASR 的數字寫國字，.228 中文 3 分「已經完成百分之八十五」被改成「百分至八十五」
# (之→至 同音，accept_homophone_edits 會收；常用詞保護只看 2 字詞，「分之」「之八」都不算)，數字因此對不上 (cer_num 2.58 → 2.91%)。
_PERCENT_RE = re.compile(r"百分之(?=[零〇一二三四五六七八九十百千萬兩\d])")


def percent_spans(text: str) -> List[Tuple[int, int]]:
    """「百分之」後面接數字時這三個字的位置：MacBERT 的修改碰到就不收。"""
    return [(m.start(), m.end()) for m in _PERCENT_RE.finditer(text)]


def _touches(i1: int, i2: int, spans: Sequence[Tuple[int, int]]) -> bool:
    """原文 [i1, i2) 的修改是否碰到 spans；i1 == i2 是插入點，落在標籤內部才算。"""
    if i2 > i1:
        return any(i1 < b and a < i2 for a, b in spans)
    return any(a < i1 < b for a, b in spans)


def sounds_alike(a: str, b: str) -> bool:
    """兩段中文字數相同、每個字的拼音（不計聲調，pypinyin）都一樣 → 同音字。"""
    from pypinyin import Style, lazy_pinyin
    return len(a) == len(b) and lazy_pinyin(a, style=Style.NORMAL) == lazy_pinyin(b, style=Style.NORMAL)


# 會議詞彙（網頁上使用者自己填的人名、公司、產品、術語）：逐字稿裡跟詞彙同音、字不同的地方改成詞彙。
# 剩下的錯字一半是專有名詞同音字（韌體→任體、課長→科長、楊工程師→羊工程師），MacBERT 與 LLM 都修不到；
# 程式裡不放任何詞表，詞彙只來自使用者這次輸入。
GLOSSARY_MAX_TERMS = 300
GLOSSARY_MAX_LEN = 12
_GLOSSARY_SPLIT_RE = re.compile(r"[\s,，、;；/|｜]+")
_HANZI_RE = re.compile(r"[一-鿿]")


# 常見的「…台」詞 (前一字＋台)：詞彙寫回時，比對到的「台」和前一字組成這些詞就不寫回 (12-23 Mac P248 低1，跨詞誤換)。
# 12-24 Mac P249：不收「看台」(「看台灣／看台北」是動詞＋地名)；右邊不收「台上／台下」(「電視台下午」「高台上」是詞彙本身的用法)。
# Mac 候選 14 個＋會議常見的 站台、工作台／操作台 (作台)、控制台 (制台)、服務台 (務台)、收銀台 (銀台)＋電視台等 8 個。
# 同一張表也決定詞尾的「台」屬不屬於詞彙本身 (詞彙「電視臺」最後兩字「視台」在表裡 → 右邊是「台上」也照寫回)。
_TAI_WORDS = frozenset(("平台", "舞台", "櫃台", "後台", "電台", "陽台", "講台", "月台", "吧台", "前台", "擂台", "天台", "窗台", "燈台",
                        "站台", "作台", "制台", "務台", "銀台",
                        # 12-24 mac dr (P249 前)：電視台／氣象台／天文台／戲台／塔台／砲台／炮台／鏡台 (詞彙「臺北」原本把「電視台北部」寫成「電視臺北部」)
                        "視台", "象台", "文台", "戲台", "塔台", "砲台", "炮台", "鏡台"))
# 常見的「台X」詞：詞彙以「臺」結尾、最後兩字本身又不是常見「…台」詞時，比對到的「台」和下一字組成這些詞就不寫回
# (例 詞彙「南臺」不把「南台灣」寫成「南臺灣」、「高臺」不把「提高台階」寫成「提高臺階」；12-23 Mac P249 前 PC 自查)。
_TAI_RIGHT_WORDS = frozenset(("台灣", "台湾", "台北", "台中", "台南", "台東", "台階", "台詞", "台幣", "台燈", "台面",
                              "台柱", "台步", "台秤", "台球", "台布", "台風"))


def restore_glossary_tai(text: str, terms: Sequence[str]) -> str:
    """台灣用字修正一律寫「台」(summary_utils._TW_FIXES 的「臺→台」)；使用者會議詞彙寫「臺」的詞 (例「臺灣大學」) 照詞彙寫回。
    只換和詞彙一模一樣、只差臺／台的字串；詞彙沒有「臺」時不動。12-22 Mac P235 低2：詞彙把逐字稿換成「臺灣大學」後，
    紀要 (clean_summary_markdown→to_taiwan_traditional) 與 LLM 潤稿 (_run_fix／_run_rewrite 的輸出轉繁) 又變回「台灣大學」。
    12-23 Mac P248 低1：原本 str.replace 換子字串會跨詞誤換 (詞彙「臺中」把「平台中」「櫃台中午」、日文「舞台中央」寫成「平臺中」…)；
    比對到的「台」和前一個字是常見的「…台」詞 (_TAI_WORDS) 時這一處不寫回。日文裡詞彙本身照樣寫回。
    詞尾的「台」和下一字組成常見「台X」詞 (_TAI_RIGHT_WORDS) 時也不寫回 (詞彙最後兩字本身是常見「…台」詞的除外)。"""
    if not text:
        return text or ""
    for term in terms:
        if "臺" not in term:
            continue
        variant = term.replace("臺", "台")
        k, last = variant.index("台"), variant.rindex("台")
        # 「台」在詞尾、詞彙最後兩字又不是常見「…台」詞 (「櫃臺」「平臺」是，台屬於詞彙本身) 時，才看右邊一字
        check_right = last == len(variant) - 1 and variant[last - 1:last + 1] not in _TAI_WORDS
        out, i = [], 0
        while True:
            j = text.find(variant, i)
            if j < 0:
                out.append(text[i:])
                break
            # 只看詞彙外面的前一字：「台」在詞首 (k＝0) 才可能和前一字組成別的詞；不在詞首時前一字就是詞彙本身 (例「舞臺劇」)，照寫回
            left = text[j - 1:j + 1] if k == 0 and j > 0 else ""
            right = text[j + last:j + last + 2] if check_right else ""
            out.append(text[i:j])
            out.append(variant if left in _TAI_WORDS or right in _TAI_RIGHT_WORDS else term)
            i = j + len(variant)
        text = "".join(out)
    return text


def parse_glossary(raw: Any) -> List[str]:
    """字串（逗號、頓號、分號、空白或換行分隔）或字串清單 → 詞彙清單。只收 2–GLOSSARY_MAX_LEN 個字、全是中文字的詞
    （夾英文或數字的詞不收：拿掉之後剩下的字容易誤改），去重保留順序，最多 GLOSSARY_MAX_TERMS 個。"""
    items = raw if isinstance(raw, (list, tuple)) else _GLOSSARY_SPLIT_RE.split(str(raw or ""))
    out: List[str] = []
    for item in items:
        term = str(item).strip()
        if 2 <= len(term) <= GLOSSARY_MAX_LEN and _CJK_RE.match(term) and term not in out:
            out.append(term)
    return out[:GLOSSARY_MAX_TERMS]


def apply_glossary(text: str, terms: Sequence[str],
                   protected: Sequence[Tuple[int, int]] = ()) -> Tuple[str, int]:
    """把逐字稿裡跟詞彙同音（每個字的拼音都相同，不計聲調；原文的字有破音也算）但字不同的地方換成詞彙。
    長詞先比、不重疊；同字數照 terms 的順序 (先填的優先)；原文已經是某個詞彙的地方不動（兩個詞彙同音時不會互換）；protected（說話人標籤）不動。
    回傳 (新文字, 改了幾處)。"""
    if not text or not terms:
        return text, 0
    from pypinyin import Style, lazy_pinyin, pinyin
    readings: Dict[str, frozenset] = {}

    def reads(ch: str) -> frozenset:
        r = readings.get(ch)
        if r is None:
            r = frozenset(pinyin(ch, style=Style.NORMAL, heteronym=True)[0]) if _HANZI_RE.match(ch) else frozenset()
            readings[ch] = r
        return r

    taken = [False] * len(text)
    for a, b in protected:
        for k in range(max(0, a), min(len(text), b)):
            taken[k] = True
    term_set = set(terms)
    out = list(text)
    changed = 0
    # 長詞先比；同字數照使用者填的順序 (sorted 穩定)。原本照 set 的順序，字串雜湊每個行程不同 → 兩個同音同字數的詞彙
    # (張偉／章偉) 都能改同一處時，服務重啟前後、會後快修子行程結果會不一樣 (12-10 Mac P149 反例 2)。
    for term in sorted(dict.fromkeys(terms), key=len, reverse=True):
        want = lazy_pinyin(term, style=Style.NORMAL)
        n = len(term)
        i = 0
        while i + n <= len(text):
            span = text[i:i + n]
            if any(taken[i:i + n]):
                i += 1
                continue
            if span in term_set:                    # 已經是詞彙：保護起來，較短的詞彙不再動它
                taken[i:i + n] = [True] * n
                i += n
                continue
            if all(want[k] in reads(span[k]) for k in range(n)):
                out[i:i + n] = list(term)
                taken[i:i + n] = [True] * n
                changed += 1
                i += n
                continue
            i += 1
    return "".join(out), changed


def edit_opcodes(src: str, dst: str) -> List[Tuple[str, int, int, int, int]]:
    """difflib 的 opcodes，加一個修正：字數相同的連續同音字替換，difflib 常對成「替換＋相同 1 字＋刪除」
    （「清理協禮」→「請李協理」對成 清→請李協、理 相同、刪 協禮；11-12 會議詞彙＋MacBERT 實測看到），
    修同音字因此整段不收、網頁標色也畫錯。相鄰的修改中間只隔 ≤ 1 個相同的字（不是空白／換行）、併起來兩邊字數相同、
    而且每一處不同的字都是同音中文字時併成一塊，再逐字切回最小的替換段（位置相同的字仍是 equal）。其他情況與 difflib 相同。"""
    ops = difflib.SequenceMatcher(None, src, dst, autojunk=False).get_opcodes()
    merged: List[Tuple[str, int, int, int, int]] = []
    i = 0
    while i < len(ops):
        tag, i1, i2, j1, j2 = ops[i]
        if tag != "equal":
            k = i
            while (k + 2 < len(ops) and ops[k + 1][0] == "equal" and ops[k + 1][2] - ops[k + 1][1] <= 1
                   and not src[ops[k + 1][1]:ops[k + 1][2]].isspace() and ops[k + 2][0] != "equal"):
                k += 2
            end = next((e for e in range(k, i, -2) if ops[e][2] - i1 == ops[e][4] - j1), None)
            # 合併後每一處不同的字都要是同音中文字 (S19：「補字＋相同 1 字＋刪字」的位移兩邊也等長，原本會併成替換，
            # 補對的字整塊被當成「不是同音」拒收，網頁也畫出假的替換)
            if end is not None and all(a == b or (_CJK_RE.match(a) and _CJK_RE.match(b) and sounds_alike(a, b))
                                       for a, b in zip(src[i1:ops[end][2]], dst[j1:ops[end][4]])):
                merged.append(("replace", i1, ops[end][2], j1, ops[end][4]))
                i = end + 1
                continue
        merged.append((tag, i1, i2, j1, j2))
        i += 1
    out: List[Tuple[str, int, int, int, int]] = []
    for tag, i1, i2, j1, j2 in merged:
        if tag != "replace" or i2 - i1 != j2 - j1:
            out.append((tag, i1, i2, j1, j2))
            continue
        k = 0
        while k < i2 - i1:
            same = src[i1 + k] == dst[j1 + k]
            s = k
            while k < i2 - i1 and (src[i1 + k] == dst[j1 + k]) == same:
                k += 1
            out.append(("equal" if same else "replace", i1 + s, i1 + k, j1 + s, j1 + k))
    return out


def _positional_opcodes(src: str, dst: str) -> List[Tuple[str, int, int, int, int]]:
    """等長的兩段逐字對齊：連續相同的字是 equal，連續不同的字是一個 replace (不產生 insert／delete)。"""
    out: List[Tuple[str, int, int, int, int]] = []
    k = 0
    while k < len(src):
        same = src[k] == dst[k]
        s = k
        while k < len(src) and (src[k] == dst[k]) == same:
            k += 1
        out.append(("equal" if same else "replace", s, k, s, k))
    return out


# MacBERT 把常用詞改成同音的非詞 (12-04 .228 分階段報告的潤稿改壞：謝謝大家→謝謝大假 ×3、可以→可已、正式→正試；
# 都是同音字，accept_homophone_edits 擋不到)：改掉的字和左或右鄰字組成的原詞是常用詞 (jieba 詞頻 ≥ PI5_CSC_COMMON_FREQ，
# 繁轉簡後查)、新的 2 字不是詞 → 這次修改不收。沒有 jieba／opencc 就不做 (Pi：pip install --user --break-system-packages jieba)。
# 12-04 18:4x .228 A/B (stage_cer --polish，固定 3 場＋13 場 10 分中文)：改對 18→18、改壞 5→2 (擋掉 可以→可已、謝謝大家→大假、正式→正試；
# 剩「楊工程師→洋工程師」靠會議詞彙)。第一版 (同一段裡原詞別處還在) 改對 18→13、改壞 5→4，不採用。PI5_CSC_PROTECT_WORDS=off 關。
CSC_PROTECT_WORDS = os.environ.get("PI5_CSC_PROTECT_WORDS", "jieba").strip().lower()
# 門檻 1000 → 500 (12-07)：Qwen3-ASR 30 分即時稿「回歸測試上線前」被改成「上現前」，「上線」的詞頻 657 沒到 1000。
# .228 重放 21 組 (12-04 那批的固定 3 場＋10 分中文 SenseVoice／Medium，加 12-07 的 SenseVoice／Medium／Qwen3-ASR 30 分／藍牙 Qwen3-ASR)：
# 1000 改對 20、改壞 1；500 改對 20、改壞 0 (300 在其中 7 組也一樣)。
CSC_COMMON_FREQ = int(os.environ.get("PI5_CSC_COMMON_FREQ", "500"))
_HAN_RE = re.compile(r"[\u4e00-\u9fff]")
_word_freq_fn: Optional[Callable[[str], int]] = None


def _word_freq() -> Optional[Callable[[str], int]]:
    """jieba 詞頻 (繁轉簡後查)；沒有 jieba 或 opencc 回傳 None。第一次呼叫載入詞典 (約 1 s)。"""
    global _word_freq_fn
    if _word_freq_fn is None:
        try:
            import jieba
            from opencc import OpenCC
        except ImportError as e:
            logger.info("[Polish] 常用詞保護沒開：%s", e)
            return None
        jieba.setLogLevel(logging.ERROR)
        jieba.initialize()
        t2s = OpenCC("t2s.json")
        _word_freq_fn = lambda w: jieba.get_FREQ(t2s.convert(w)) or 0
    return _word_freq_fn


def revert_common_word_edits(src: str, dst: str, freq: Callable[[str], int],
                             common: int = CSC_COMMON_FREQ) -> Tuple[str, int]:
    """等長換字 (MacBERT) 的結果裡，把「常用的 2 字詞改成不是詞」的字退回原字；回傳 (文字, 退回幾處)。長度不同就原樣回傳。"""
    if len(src) != len(dst) or src == dst:
        return dst, 0
    out, n = list(dst), 0
    for i, (a, b) in enumerate(zip(src, dst)):
        if a == b or not _HAN_RE.match(a):
            continue
        for lo in (i - 1, i):
            if lo < 0 or lo + 2 > len(src):
                continue
            old_w, new_w = src[lo:lo + 2], dst[lo:lo + 2]
            if not (_HAN_RE.match(old_w[0]) and _HAN_RE.match(old_w[1])):
                continue
            if freq(old_w) >= common and freq(new_w) <= 0:
                out[i], n = a, n + 1
                break
    return "".join(out), n


def revert_common_word_edits_aligned(src: str, dst: str, freq: Callable[[str], int],
                                     common: int = CSC_COMMON_FREQ) -> Tuple[str, int]:
    """revert_common_word_edits 的「長度可以不同」版 (LLM 修同音字會收 ≤1 字補字，P223 #3)：等長照原函式；不等長時照 edit_opcodes
    對齊，只看等長的替換塊，逐字用原文的鄰字組 2 字詞判斷 (原詞是常用詞、新的 2 字 (新字＋修改後的鄰字) 不是詞 → 退回這個字)。"""
    if len(src) == len(dst) or src == dst:
        return revert_common_word_edits(src, dst, freq, common)
    out, n = list(dst), 0
    for tag, i1, i2, j1, j2 in edit_opcodes(src, dst):
        if tag != "replace" or (i2 - i1) != (j2 - j1):
            continue
        for off in range(i2 - i1):
            i, j = i1 + off, j1 + off
            a, c = src[i], dst[j]
            if a == c or not _HAN_RE.match(a):
                continue
            for lo, nb_j in ((i - 1, j - 1), (i, j + 1)):
                if lo < 0 or lo + 2 > len(src) or nb_j < 0 or nb_j >= len(dst):
                    continue
                old_w = src[lo:lo + 2]
                new_w = (dst[nb_j] + c) if lo == i - 1 else (c + dst[nb_j])
                if not (_HAN_RE.match(old_w[0]) and _HAN_RE.match(old_w[1])):
                    continue
                if freq(old_w) >= common and freq(new_w) <= 0:
                    out[j], n = a, n + 1
                    break
    return "".join(out), n


def accept_homophone_edits(src: str, dst: str,
                           protected: Sequence[Tuple[int, int]] = (), positional: bool = False) -> Tuple[str, Dict[str, int]]:
    """把模型的校對全文 dst 對齊原文 src（difflib），只收「修同音字與漏字」，其餘位置保留原文：
      - 替換：兩邊都是中文、字數相同、拼音（不計聲調）相同；
      - 補字：≤ FIX_MAX_INSERT 個中文字；
      - 刪字、改數字或標點、改寫一律不收；protected 範圍（說話人標籤）不動；日文句子也不動 (11-30 實測 MacBERT
        快修把日文稿的 歓→歡、険→險、実→實、気→氣 改掉，拼音判斷擋不住)。
    positional=True (MacBERT：只做等長換字、位置一一對應)：兩邊等長時逐字對齊，不用 difflib。difflib 對齊重複字時會把
    一次換字拆成「insert＋相同的字＋delete」，補字被收、刪字被拒，字數 +1，quick_fix 的 restore_layout 就整份保留原稿
    (W-verify-bac9cfd：e2e 句子做的 MacBERT 式換字 19,984 句裡 9 句；「好好的好→好的的好」main 原本就會)。
    11-11 量測（CPU qwen2.5:3b 的校對全文；SenseVoice 稿）：只收 ≤ 4 字的小修改時，實錄 10 分事實召回 0.879 → 0.871
    （「吳副理→吳部長」「週五前→週前」這類改錯）；改成只收同音字與 1 字補字，0.879 不變、CER 0.189 → 0.1825。
    回傳 (新文字, {"accepted": 處數, "rejected": 處數})。"""
    out: List[str] = []
    stats = {"accepted": 0, "rejected": 0}
    pos = 0
    protected = list(protected) + japanese_spans(src)
    ops = _positional_opcodes(src, dst) if positional and len(src) == len(dst) else edit_opcodes(src, dst)
    for tag, i1, i2, j1, j2 in ops:
        if tag == "equal":
            continue
        out.append(src[pos:i1])
        old, new = src[i1:i2], dst[j1:j2]
        if not old.strip() and not new.strip():
            ok = False                      # 只差空白／換行：保留原文排版
        elif tag == "replace":
            ok = bool(_CJK_RE.match(old) and _CJK_RE.match(new)) and sounds_alike(old, new)
        elif tag == "insert":
            # 補字只收「同一行兩個字之間」：行尾／段尾的補字是模型往下接或把下一行的字搬上來
            # （11-11 使用者實錄 m_1794389683：「在運」行尾補「動」與下一行開頭「動激」重複，行尾補字 1 處、錯 1 處；
            #  同份的「畢竟還是老師」是行中間補字，照收。實錄 5／10 分 5 份 fix 輸出的 16 處補字都在行中間，不受影響）。
            mid_line = 0 < i1 < len(src) and src[i1 - 1] != "\n" and src[i1] != "\n"
            ok = mid_line and len(new) <= FIX_MAX_INSERT and bool(_CJK_RE.match(new))
        else:
            ok = False
        ok = ok and not _touches(i1, i2, protected)
        out.append(new if ok else old)
        if old.strip() or new.strip():
            stats["accepted" if ok else "rejected"] += 1
        pos = i2
    out.append(src[pos:])
    return "".join(out), stats


def diff_segments(src: str, dst: str) -> List[List[str]]:
    """網頁標色用的字元級差異 (difflib)。回傳 [[op, text, orig], ...]，依序接起來的 text (del 除外) 就是 dst：
    eq 相同；rep 替換 (text 新字、orig 原字，修同音字)；ins 補上的字 (修漏字)；del 刪掉的字 (text 是原字)。
    autojunk 關掉：中文常用字出現次數多，開著會被當成雜訊而對不齊。"""
    out: List[List[str]] = []
    for tag, i1, i2, j1, j2 in edit_opcodes(src, dst):
        if tag == "equal":
            out.append(["eq", dst[j1:j2], ""])
        elif tag == "replace":
            out.append(["rep", dst[j1:j2], src[i1:i2]])
        elif tag == "insert":
            out.append(["ins", dst[j1:j2], ""])
        else:
            out.append(["del", src[i1:i2], ""])
    return out


def split_labels(chunk: str) -> Tuple[List[str], List[str]]:
    """每行拆成（說話人標籤, 內容）；沒有標籤的行，標籤為空字串。"""
    labels: List[str] = []
    bodies: List[str] = []
    for line in chunk.split("\n"):
        m = _LABEL_RE.match(line)
        labels.append(m.group(0) if m else "")
        bodies.append(line[m.end():] if m else line)
    return labels, bodies


def cut_like(src_lines: Sequence[str], out: str) -> List[str]:
    """把模型輸出 out 切回和 src_lines 一樣的行數：用 difflib 對齊（原文各行接起來 ↔ 輸出去掉換行），
    在原文換行處對應的位置下刀；原文那行以標點結尾時，切點靠向 ±6 字內最近的標點後面。
    原文那行沒有標點結尾（高精度稿常在句中換人）就照對齊位置切，不靠標點：11-11 使用者實錄靠標點時
    「…公時寬，所以你會」的「所以你會」被搬到下一位說話人那行。
    小模型重寫時會自己拆開或合併行（11-11 實測 Hailo qwen3:1.7b 18 行變 20 行，在議題轉換處拆開），只照輸出的換行對不起來。"""
    src = "".join(src_lines)
    dst = "".join(part.strip() for part in out.split("\n"))
    amap = [0] * (len(src) + 1)
    for _tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, src, dst, autojunk=False).get_opcodes():
        for k in range(i1, i2 + 1):
            amap[k] = j1 + (round((k - i1) * (j2 - j1) / (i2 - i1)) if i2 > i1 else 0)
    cuts = [0]
    pos = 0
    for line in src_lines[:-1]:
        pos += len(line)
        c = max(amap[pos], cuts[-1])
        near = []
        if line and line[-1] in _CUT_CHARS:
            near = [j for j in range(max(cuts[-1] + 1, c - 6), min(len(dst), c + 6) + 1) if dst[j - 1] in _CUT_CHARS]
        cuts.append(min(near, key=lambda j: abs(j - c)) if near else c)
    cuts.append(len(dst))
    return [dst[a:b] for a, b in zip(cuts, cuts[1:])]


def revert_byte_slips(src: str, out: str) -> Tuple[str, int]:
    """把模型輸出裡「同一個 64 字 Unicode 區塊的單字替換」改回原字，回傳 (新文字, 還原字數)。
    這類替換的 UTF-8 只差最後一個位元組，是模型逐位元組輸出罕用字時出錯，不是改字：11-11 Hailo qwen3:1.7b 實錄 10 分
    「外殼」(E6 AE BC) 兩次變「外殠」(E6 AE A0)、一次變「外殔」(E6 AE 94)，事實召回因此掉 1 個。
    同一批 11 份重新潤稿輸出共 35 處單字替換，只有這 3 處同區塊，其餘 32 處（成→程、體→題、提→題…）都不同區塊。"""
    pieces: List[str] = []
    reverted = 0
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, src, out, autojunk=False).get_opcodes():
        seg = out[j1:j2]
        if tag == "replace" and i2 - i1 == j2 - j1:
            chars = list(seg)
            for k, (a, b) in enumerate(zip(src[i1:i2], seg)):
                if a != b and _CJK_RE.match(a) and _CJK_RE.match(b) and ord(a) >> 6 == ord(b) >> 6:
                    chars[k] = a
                    reverted += 1
            seg = "".join(chars)
        pieces.append(seg)
    return "".join(pieces), reverted


def _rewrite_length_ok(src: str, out: str) -> bool:
    """擋掉模型截斷或亂加內容：輸出長度須落在原文的 0.5 倍到 1.5 倍 (+20 字) 之間。"""
    return 0.5 * len(src) <= len(out) <= 1.5 * len(src) + 20


_NUMBER_RE = re.compile(r"\d+(?:[.:/]\d+)*")


def _rewrite_numbers_ok(src: str, out: str) -> bool:
    """rewrite 不得改動、刪掉或新增阿拉伯數字（日期、金額、數量、百分比）。

    STT 輸出的數字幾乎都是阿拉伯數字，數字串的多重集合必須完全相同。
    模型把「100臺」改寫成「一百臺」也算不同，該段保留原文（寧可不潤，也不改到事實）。
    中文數字不在檢查範圍內。
    """
    return Counter(_NUMBER_RE.findall(src)) == Counter(_NUMBER_RE.findall(out))


async def _complete(mode: str, prompt: str, system: str, temperature: float, num_predict: int,
                    stats: Dict[str, Any], should_stop: Optional[Callable[[], bool]]) -> Optional[str]:
    """串流取得模型輸出（後端依 POLISH_BACKENDS[mode]）。should_stop() 成立就關掉串流（Ollama 隨即停止生成）並回傳 None。
    CPU 預填一段約 40 s 沒有 token，所以另外每 POLL_SEC 秒檢查一次（同 transcript_translate._complete；S14：原本只在收到 token 時檢查，
    預填中開始錄音，CPU 推論會一直跑到第一個 token，違反 CLAUDE.md 重點一）。"""
    async def consume() -> Optional[str]:
        parts: List[str] = []
        stream = aiter_chat_stream(
            prompt, system=system, temperature=temperature, num_predict=num_predict,
            timeout=max(REQUEST_TIMEOUT_SEC, 30.0 + num_predict / OUTPUT_MIN_TOKENS_PER_SEC),
            hailo_retries=1, cpu_first=POLISH_BACKENDS[mode] == "cpu",
        )
        async with contextlib.aclosing(stream):
            async for token, _done, backend in stream:
                stats["backend"] = backend.label
                if should_stop is not None and should_stop():
                    return None
                parts.append(token)
        return "".join(parts)

    task = asyncio.ensure_future(consume())
    try:
        while not task.done():
            await asyncio.wait({task}, timeout=POLL_SEC)
            if not task.done() and should_stop is not None and should_stop():
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
                return None
    except asyncio.CancelledError:
        task.cancel()   # 外層被取消 (潤稿工作中止)：asyncio.wait 不會連帶取消 task，不收掉 CPU 推論會變孤兒繼續跑
        raise
    return task.result()


def _strip_echoed_header(out: str) -> str:
    """模型偶爾把提示裡的「逐字稿片段：」也輸出來。"""
    return re.sub(r"^\s*(逐字稿片段|校對後)[：:]\s*", "", out)


async def _run_fix(chunk: str, stats: Dict[str, Any], should_stop: Optional[Callable[[], bool]]) -> Optional[str]:
    raw = await _complete("fix", build_fix_prompt(chunk), FIX_SYSTEM, 0.0, max(128, 2 * len(chunk)), stats, should_stop)
    if raw is None:
        return None
    out = to_taiwan_traditional(_strip_echoed_header((raw or "").strip()))
    new_chunk, edits = accept_homophone_edits(chunk, out, protected_spans(chunk) + percent_spans(chunk))
    stats["accepted_edits"] += edits["accepted"]
    stats["rejected_edits"] += edits["rejected"]
    # 12-19：MacBERT 那條 (12-04) 的常用詞保護也套到 LLM 修同音字 — BIG_CHANGE_STATUS 已知限制「行成」被改成「形成」(同音但不合語意，
    # accept_homophone_edits 只看同音收)。改掉的字和鄰字組成的原詞是常用詞、新的 2 字不是詞 → 退回；「百分之＋數字」也不動。
    if CSC_PROTECT_WORDS == "jieba" and (freq := _word_freq()) is not None:
        new_chunk, reverted = revert_common_word_edits_aligned(chunk, new_chunk, freq)   # 有 1 字補字也檢查 (P223 #3)
        stats["accepted_edits"] -= reverted
        stats["rejected_edits"] += reverted
    return new_chunk


async def _run_fix_csc(chunk: str, stats: Dict[str, Any], should_stop: Optional[Callable[[], bool]],
                       corrector: Any, terms: Sequence[str] = ()) -> Optional[str]:
    """MacBERT4CSC 引擎：在背景執行緒跑（onnxruntime 是同步的，不能卡住 API 的事件迴圈）。"""
    from csc_corrector import LABEL
    stats["backend"] = getattr(corrector, "label", LABEL)
    out = await asyncio.to_thread(corrector.correct, chunk, should_stop)
    if out is None:
        return None
    # MacBERT 只做等長換字；說話人標籤、會議詞彙 (terms)、「百分之＋數字」不動
    new_chunk, edits = accept_homophone_edits(chunk, out, protected_spans(chunk) + term_spans(chunk, terms) + percent_spans(chunk),
                                              positional=True)
    stats["accepted_edits"] += edits["accepted"]
    stats["rejected_edits"] += edits["rejected"]
    if CSC_PROTECT_WORDS == "jieba" and (freq := _word_freq()) is not None:   # 常用詞改成非詞：退回 (12-04)
        new_chunk, reverted = revert_common_word_edits(chunk, new_chunk, freq)
        stats["accepted_edits"] -= reverted
        stats["rejected_edits"] += reverted
    return new_chunk


async def _run_rewrite(chunk: str, stats: Dict[str, Any], should_stop: Optional[Callable[[], bool]]) -> Optional[str]:
    labels, bodies = split_labels(chunk)
    labelled = any(labels)
    # 有說話人標籤（高精度逐字稿）：標籤不送模型。11-11 實測（實錄 5 分第二次錄，帶標籤送 Hailo qwen3:1.7b／CPU qwen2.5:3b）：
    # 3 段全被數字檢查擋下，網頁重新潤稿等於沒作用；原始輸出顯示模型拿掉標籤、整段跳過 6 行（589 → 422 字）。
    # 提示詞不另外要求「一行對一行」：那樣 Hailo 幾乎照抄（真實頁面 0 處、實錄 5 分 0.1791／0.1700），
    # 用同一個提示詞再以 cut_like 切回各行較好（離線重放 0.1781／0.1680，與不切相同，標籤同序、0 行擋下）。
    src = "\n".join(bodies) if labelled else chunk
    raw = await _complete("rewrite", build_rewrite_prompt(src), REWRITE_SYSTEM, 0.2, max(128, 2 * len(src)), stats, should_stop)
    if raw is None:
        return None
    out = to_taiwan_traditional(_strip_echoed_header((raw or "").strip()))
    out, slips = revert_byte_slips(src, out)
    stats["reverted_chars"] += slips
    if not _rewrite_length_ok(src, out):
        stats["rejected_chunks"] += 1
        return chunk
    if not labelled:
        if not _rewrite_numbers_ok(chunk, out):
            stats["fact_rejected_chunks"] += 1
            return chunk
        return out
    # 輸出切回原本各行、接回標籤；數字被改或長度異常的那一行保留原文（不拖累同段其他行）。
    lines: List[str] = []
    for label, body, new in zip(labels, bodies, cut_like(bodies, out)):
        new = new.strip()
        if not new or not _rewrite_length_ok(body, new) or not _rewrite_numbers_ok(body, new):
            stats["rejected_lines"] += 1
            new = body
        lines.append(label + new)
    return "\n".join(lines)


def _vm_rss_mb() -> Optional[int]:
    try:
        with open("/proc/self/status", encoding="ascii") as f:
            for line in f:
                if line.startswith("VmRSS:"):
                    return int(line.split()[1]) // 1024
    except OSError:
        return None
    return None


def release_freed_memory(tag: str) -> None:
    """MacBERT（CscCorrector，RSS 約 814 MB）在 API 行程裡載入、用完就丟，但 glibc 不一定把釋放的記憶體還給系統：
    11-16 .228 重啟後連跑 4 場 5 分會議（每場會後快修載一次 MacBERT），uvicorn VmRSS 440 → 929 → 970 → 973 → 1,280 MB。
    用完後 gc＋malloc_trim(0) 把空出來的 heap 還回去；日誌記前後 RSS。沒有 glibc（開發機）就略過。"""
    import ctypes
    import gc

    gc.collect()
    before = _vm_rss_mb()
    try:
        trimmed = ctypes.CDLL("libc.so.6").malloc_trim(0)
    except (OSError, AttributeError) as e:
        logger.debug("[mem] malloc_trim unavailable: %s", e)
        return
    print(f"[mem] {tag}: malloc_trim({trimmed}) RSS {before} → {_vm_rss_mb()} MB")


async def polish_transcript(
    text: str,
    mode: str,
    on_progress: Optional[Callable[[int, int], None]] = None,
    should_stop: Optional[Callable[[], bool]] = None,
    source: str = "live",
    engine: Optional[str] = None,
    glossary: Optional[Sequence[str]] = None,
    csc_threads: Optional[int] = None,
) -> Dict[str, Any]:
    """逐段潤稿（見 _polish_transcript）；結束後（含例外）把 MacBERT 用過的記憶體還給系統。
    因為錄音開始而停下時不整理（錄音中不搶 CPU），留到下一次潤稿結束。"""
    try:
        return await _polish_transcript(text, mode, on_progress=on_progress, should_stop=should_stop, source=source,
                                        engine=engine, glossary=glossary, csc_threads=csc_threads)
    finally:
        if should_stop is None or not should_stop():
            release_freed_memory(f"polish {source}/{engine or FIX_ENGINE}")


async def _polish_transcript(
    text: str,
    mode: str,
    on_progress: Optional[Callable[[int, int], None]] = None,
    should_stop: Optional[Callable[[], bool]] = None,
    source: str = "live",
    engine: Optional[str] = None,
    glossary: Optional[Sequence[str]] = None,
    csc_threads: Optional[int] = None,
) -> Dict[str, Any]:
    """逐段潤稿。單段 LLM 失敗時保留原文並計入 failed_chunks，不中斷其他段。
    engine：修同音字的引擎（llm／csc）；省略 = FIX_ENGINE（服務預設）。rewrite 不看它。
    glossary：會議詞彙（parse_glossary 的結果）；每段先用 apply_glossary 改同音的專有名詞，再跑 MacBERT／LLM。

    on_progress(done, total)：每段處理完呼叫一次。
    should_stop()：每段開始前與生成中都檢查；回傳 True 就停下（生成中的那段也保留原文），結果帶 stopped=True。
    （錄音一開始就要讓出 CPU/NPU，見 CLAUDE.md 重點一。）
    source：潤稿來源（live＝完整逐字稿、refine＝高精度逐字稿），只記在結果裡給網頁顯示。
    """
    if mode not in MODES:
        raise ValueError(f"unknown polish mode: {mode}")
    fix_engine = (engine or FIX_ENGINE) if mode == "fix" else None
    if fix_engine is not None and fix_engine not in FIX_ENGINES:
        raise ValueError(f"unknown fix engine: {fix_engine}")
    if mode == "fix" or glossary:
        try:
            import pypinyin  # noqa: F401  同音判斷（與會議詞彙比對）要用
        except ImportError as e:
            raise RuntimeError("缺少 pypinyin（python3 -m pip install --user --break-system-packages pypinyin）") from e
    chunks, seps = _split_chunks_with_seps(text)
    stats: Dict[str, Any] = {
        "chunks": len(chunks),
        "failed_chunks": 0,
        "rejected_chunks": 0,
        "fact_rejected_chunks": 0,
        "rejected_lines": 0,
        "reverted_chars": 0,
        "accepted_edits": 0,
        "rejected_edits": 0,
        "stopped": False,
        "backend": None,
    }
    parts: List[str] = []
    segments: List[List[str]] = []
    counts = {"rep": 0, "ins": 0, "del": 0}

    def joint(i: int) -> str:
        """第 i 塊（0 起）前面要接的分隔：不同行空一行；同一行切開的後半段原樣接回。"""
        return "\n\n" if seps[i] is None else seps[i]

    def add_segments(src: str, dst: str) -> None:
        if segments and joint(len(parts) - 1):
            segments.append(["eq", joint(len(parts) - 1), ""])
        for seg in diff_segments(src, dst):
            segments.append(seg)
            if seg[0] in counts:
                counts[seg[0]] += 1

    corrector = None
    # 一開始就該停（已經在錄音）：不載入 MacBERT（CPU 約 4 s、RSS 約 814 MB），下面第一段就會停下 (S16)
    stopping = should_stop is not None and should_stop()
    if fix_engine == "csc" and not stopping:
        try:
            from csc_corrector import CscCorrector
            # 載入約 4 s；這次潤稿用完就釋放。csc_threads：onnxruntime 執行緒數（省略 = csc_corrector.THREADS）
            corrector = await asyncio.to_thread(CscCorrector, **({"threads": csc_threads} if csc_threads else {}))
        except ImportError as e:
            raise RuntimeError("中文糾錯引擎缺少套件（onnxruntime、tokenizers、opencc）：" + str(e)) from e
    pre_corrector = await _load_pre_csc() if corrector is None and fix_engine != "csc" and not stopping else None   # LLM 潤稿（fix＋llm、rewrite）才先跑 MacBERT
    pre_stats: Dict[str, Any] = {"backend": None, "accepted_edits": 0, "rejected_edits": 0}

    terms = list(glossary or [])
    glossary_edits = 0

    for idx, chunk in enumerate(chunks, start=1):
        new_chunk: Optional[str] = None
        work = chunk
        base: Optional[str] = chunk
        if not (should_stop is not None and should_stop()):
            if terms:
                work, n_glossary = apply_glossary(chunk, terms, protected_spans(chunk))
                glossary_edits += n_glossary
            base = work
            try:
                if corrector is not None:
                    new_chunk = await _run_fix_csc(work, stats, should_stop, corrector, terms)
                else:
                    if pre_corrector is not None:
                        base = await _run_fix_csc(work, pre_stats, should_stop, pre_corrector, terms)
                    if base is not None:
                        run = _run_fix if mode == "fix" else _run_rewrite
                        new_chunk = await run(base, stats, should_stop)
            except LLMError as e:
                logger.warning("[polish] chunk %d/%d failed, keep original: %s", idx, len(chunks), e)
                stats["failed_chunks"] += 1
                new_chunk = base if base is not None else work   # LLM 失敗：保留詞彙／MacBERT 修過的（或原文）
        if new_chunk is None:
            logger.info("[polish] stopped at chunk %d/%d", idx, len(chunks))
            stats["stopped"] = True
            for rest in chunks[idx - 1:]:
                parts.append(rest)
                add_segments(rest, rest)
            break
        if terms:   # 修正層把詞彙裡的「臺」改成「台」時照詞彙寫回 (P235 低2)
            new_chunk = restore_glossary_tai(new_chunk, terms)
        parts.append(new_chunk)
        add_segments(chunk, new_chunk)
        if on_progress is not None:
            on_progress(idx, len(chunks))
    return {"mode": mode, "source": source, "engine": fix_engine, "polished": "".join((joint(i) if i else "") + p for i, p in enumerate(parts)), "changes": [],
            "segments": segments, "diff_counts": counts,
            "pre_fix_engine": "csc" if pre_corrector is not None else None, "pre_fix_edits": pre_stats["accepted_edits"],
            "glossary_terms": len(terms), "glossary_edits": glossary_edits,
            **stats}


async def _load_pre_csc() -> Any:
    """LLM 潤稿前用的 MacBERT（見 PRE_CSC）；關掉、這台沒裝或載入失敗就回傳 None，照舊只跑 LLM。"""
    if not PRE_CSC:
        return None
    from csc_corrector import CscCorrector, unavailable_reason
    reason = unavailable_reason()
    if reason is not None:
        logger.info("[polish] LLM polish without MacBERT pre-fix: %s", reason)
        return None
    try:
        return await asyncio.to_thread(CscCorrector)
    except (ImportError, RuntimeError, OSError) as e:
        logger.warning("[polish] MacBERT pre-fix load failed, LLM only: %s", e)
        return None


def restore_layout(src: str, fixed: str) -> Optional[str]:
    """把只換字、不增刪字的修正結果放回原稿的排版。polish_transcript 依 MAX_CHUNK_CHARS 切段、段與段之間空一行、
    長行切成好幾行；高精度逐字稿是一個說話人一行，切開的行沒有說話人標籤。
    兩邊非空白字數不同（有補字或刪字）就回傳 None。"""
    stream = [c for c in fixed if not c.isspace()]
    if len(stream) != sum(1 for c in src if not c.isspace()):
        return None
    it = iter(stream)
    return "".join(c if c.isspace() else next(it) for c in src)


# 會後自動快修（2026-11-13）：高精度逐字稿完成後自動跑會議詞彙＋MacBERT（PI5_REFINE_QUICK_FIX=0 關掉）。
# 11-12 量測（cer_num，原稿 → 會議詞彙＋MacBERT；事實召回都沒掉、說話人標籤同序）：
#   GS3 新錄 60 分 0.0472 → 0.0377（32 s）、10 分 0.0519 → 0.0453（6.4 s）、30 分（無詞彙）0.0504 → 0.0475（16 s）；
#   藍牙 10 分 0.0413 → 0.0337（6.4 s）、5 分 0.0501 → 0.0368（3.7 s）。LLM 校對較準但 60 分要 53 分鐘，留給使用者手動按。
QUICK_FIX = os.environ.get("PI5_REFINE_QUICK_FIX", "1").strip() != "0"


async def quick_fix(text: str, glossary: Optional[Sequence[str]] = None,
                    should_stop: Optional[Callable[[], bool]] = None,
                    on_progress: Optional[Callable[[int, int], None]] = None,
                    csc_threads: Optional[int] = None) -> Dict[str, Any]:
    """高精度逐字稿的快修：會議詞彙＋MacBERT（polish_transcript 的 fix／csc，與量測同一條路），排版照原稿（restore_layout）。
    csc_threads：MacBERT 的 onnxruntime 執行緒數（紀要整理中提早跑時 main.py 給 3，見 main.EARLY_REFINE_THREADS）。
    回傳 {"status": "done"|"stopped"|"skipped"|"error", ...}；done 帶 text（修正後全文）與修改處數。
    不丟例外：快修失敗只影響這一步，高精度逐字稿本身照常交出。"""
    if not QUICK_FIX:
        return {"status": "skipped", "reason": "PI5_REFINE_QUICK_FIX=0"}
    from csc_corrector import unavailable_reason
    reason = unavailable_reason()
    if reason is not None:
        return {"status": "skipped", "reason": reason}
    if not (text or "").strip():
        return {"status": "skipped", "reason": "沒有逐字稿"}
    try:
        res = await polish_transcript(text, "fix", on_progress=on_progress, should_stop=should_stop,
                                      source="refine", engine="csc", glossary=glossary, csc_threads=csc_threads)
    except (RuntimeError, ImportError, OSError, ValueError) as e:
        logger.warning("[quick_fix] failed, keep the original transcript: %s", e)
        return {"status": "error", "reason": str(e) or type(e).__name__}
    if res["stopped"]:
        return {"status": "stopped"}
    fixed = restore_layout(text, res["polished"])
    if fixed is None:   # csc 路徑只換字，不該發生；發生就不收，保留原稿
        logger.warning("[quick_fix] character count changed, keep the original transcript")
        return {"status": "error", "reason": "修正後字數不同，保留原稿"}
    return {"status": "done", "text": fixed, "engine": res["backend"],
            "csc_edits": res["accepted_edits"], "glossary_terms": res["glossary_terms"],
            "glossary_edits": res["glossary_edits"]}
