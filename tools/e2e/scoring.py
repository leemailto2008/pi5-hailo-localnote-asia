"""LocalNote e2e 評分函式 (純函式，無硬體相依，可在 CI 離線測試)。"""
import re
import unicodedata
from decimal import Decimal
import logging
_log = logging.getLogger(__name__)

try:
    import opencc
    _CC = opencc.OpenCC("s2twp")
except Exception:  # CI 環境可能沒有 OpenCC
    _CC = None

try:
    import cn2an       # 中文數字 → 阿拉伯數字（cer_num 用；沒裝就不算 cer_num）
except ImportError:
    cn2an = None

PLACEHOLDERS = ("（核心重點", "若無具體待辦", "只寫真正定案", "不要重複規則", "每點 40 字以內", "依議題分點",
                "模型輸出長度不足", "the model ran out of output length")   # ensure_sections() 的截斷標記也算失敗
SECTIONS = ("## 摘要", "## 待辦", "## 決議")
SECTIONS_EN = ("## Summary", "## Action Items", "## Decisions")   # 英文會議的紀要 (2026-11-03 起跟著逐字稿語言)


def to_tw(text: str) -> str:
    if _CC and text:
        try:
            return _CC.convert(text)
        except Exception as _exc:
            _log.debug("scoring.py:27 略過：%s", _exc)
    return text or ""


# 阿拉伯文評分前的標準化 (阿拉伯文 ASR 評分的慣例，12-02 ar_short)：alef 的 hamza 寫法 (أ إ آ ٱ) 都算 ا、ى 算 ي，
# 東阿拉伯數字算阿拉伯數字；母音符號 (tashkeel) 本來就因 unicodedata 類別 M 不計。只影響阿拉伯字母，其他語言不變。
_AR_NORM = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ى": "ي",
                          **{chr(0x0660 + i): str(i) for i in range(10)}})


def norm(text: str) -> str:
    """CER 用：轉台灣繁體，只留文字與數字 (阿拉伯文另做 _AR_NORM)。"""
    return "".join(c for c in to_tw(text).translate(_AR_NORM) if unicodedata.category(c)[0] in ("L", "N"))


def _fact_norm(text: str) -> str:
    t = to_tw(text or "").translate(_AR_NORM).lower()     # 英文事實不分大小寫；中文不受影響
    return t.replace(" ", "").replace("　", "").replace("臺", "台").replace("％", "%").replace("，", ",")


def levenshtein(a: str, b: str) -> int:
    try:
        from rapidfuzz.distance import Levenshtein
        return Levenshtein.distance(a, b)
    except Exception as _exc:
        _log.debug("scoring.py:46 略過：%s", _exc)
    if len(a) < len(b):
        a, b = b, a
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def cer(ref: str, hyp: str) -> float:
    r, h = norm(ref), norm(hyp)
    return round(levenshtein(r, h) / max(1, len(r)), 4)


_WAN_RE = re.compile(r"(\d+(?:\.\d+)?)([万亿])")
_NUM_T2S = str.maketrans("萬億兩點", "万亿两点")     # cn2an 只認簡體數字字；其他字不影響


def _wan_to_digits(m: "re.Match") -> str:
    v = Decimal(m.group(1)) * (10 ** 4 if m.group(2) == "万" else 10 ** 8)
    return str(int(v)) if v == v.to_integral_value() else format(v, "f")


def _cn_digits(s: str) -> str:
    try:
        return cn2an.transform(s, "cn2an")
    except ValueError:            # cn2an 只在少數怪輸入丟 ValueError：照原文比
        return s


_EN_ONES = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
            "seventeen eighteen nineteen").split()
_EN_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}
_EN_ORD_ONES = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "seventh": 7, "eighth": 8, "ninth": 9}
# 12-10：Qwen3-ASR 英文把日期寫成序數字 (fifteenth、twenty-eighth)，原本只認到 tenth → 「15th／fifteenth」「28／twenty-eighth」被當成錯字
_EN_ORD = dict(_EN_ORD_ONES, tenth=10, eleventh=11, twelfth=12, thirteenth=13, fourteenth=14, fifteenth=15, sixteenth=16,
               seventeenth=17, eighteenth=18, nineteenth=19, twentieth=20, thirtieth=30, fortieth=40, fiftieth=50,
               sixtieth=60, seventieth=70, eightieth=80, ninetieth=90)


def en_num_norm(text: str) -> str:
    """英文 wer_num 用 (12-04，同中文 num_norm 的用意)：數字寫法統一成阿拉伯數字再比——eight／8、15th／15、
    「92 percent」／「92%」、「800 thousand dollars」／「800,000」、twenty-two／22、fifteenth／twenty-eighth (12-10)。兩邊做同一套，只算寫法、不算對錯。
    .228 en_long Whisper-Medium：WER 5.65% 裡 36/41 個錯字是這種寫法差異，統一後 0.70%。
    不是 Whisper 論文的 EnglishTextNormalizer (拼法、縮寫不統一)；中文、其他語言的字不受影響。"""
    t = unicodedata.normalize("NFKC", text or "").lower()
    t = re.sub(r"(?<=\d),(?=\d{3}\b)", "", t)                      # 800,000 → 800000
    t = re.sub(r"(\d)\s*%", r"\1 percent", t)
    t = re.sub(r"\b(\d+)(?:st|nd|rd|th)\b", r"\1", t)              # 15th → 15
    t = re.sub(r"\b(" + "|".join(_EN_TENS) + r")[-\s](" + "|".join(_EN_ORD_ONES) + r")\b",
               lambda m: str(_EN_TENS[m.group(1)] + _EN_ORD_ONES[m.group(2)]), t)    # twenty-eighth → 28 (12-10)
    t = re.sub(r"\b(" + "|".join(_EN_TENS) + r")[-\s](" + "|".join(_EN_ONES[1:10]) + r")\b",
               lambda m: str(_EN_TENS[m.group(1)] + _EN_ONES.index(m.group(2))), t)   # twenty-two → 22
    t = re.sub(r"\b(" + "|".join(_EN_ONES + list(_EN_TENS) + list(_EN_ORD)) + r")\b",
               lambda m: str(_EN_ONES.index(m.group(1)) if m.group(1) in _EN_ONES else _EN_TENS.get(m.group(1)) or _EN_ORD[m.group(1)]), t)
    t = re.sub(r"\b(\d+)[-\s]hundred\b", lambda m: str(int(m.group(1)) * 100), t)
    t = re.sub(r"\b(\d+)[-\s]thousand\b", lambda m: str(int(m.group(1)) * 1000), t)
    t = re.sub(r"\b(\d+)[-\s]million\b", lambda m: str(int(m.group(1)) * 1000000), t)
    return re.sub(r"\b(\d+) dollars?\b", r"\1", t)



# 法文 wer_num 用 (P109，同 en_num_norm 的用意：只統一數字寫法，數字本身錯了照算)。
_FR_UNITS = {"zéro": 0, "zero": 0, "un": 1, "une": 1, "deux": 2, "trois": 3, "quatre": 4, "cinq": 5, "six": 6, "sept": 7,
             "huit": 8, "neuf": 9, "dix": 10, "onze": 11, "douze": 12, "treize": 13, "quatorze": 14, "quinze": 15, "seize": 16,
             "vingt": 20, "vingts": 20, "trente": 30, "quarante": 40, "cinquante": 50, "soixante": 60}
_FR_MULT = {"cent": 100, "cents": 100, "mille": 1000, "million": 10 ** 6, "millions": 10 ** 6, "milliard": 10 ** 9, "milliards": 10 ** 9}
_FR_NUM_WORD = r"(?:" + "|".join(sorted(list(_FR_UNITS) + list(_FR_MULT), key=len, reverse=True)) + r")"
_FR_NUM_RUN_RE = re.compile(rf"(?<![\w'’-]){_FR_NUM_WORD}(?:[\s-]+(?:et[\s-]+)?{_FR_NUM_WORD})*(?![\w-])")


def _fr_words_to_int(run: str) -> int:
    total, cur, prev = 0, 0, ""
    for w in re.split(r"[\s-]+", run):
        if w == "et":
            continue
        if w in ("cent", "cents"):
            cur = (cur or 1) * 100
        elif w in _FR_MULT:
            total += (cur or 1) * _FR_MULT[w]
            cur = 0
        elif w in ("vingt", "vingts") and prev == "quatre":
            cur += 80 - 4                      # quatre-vingt(s) = 80
        else:
            cur += _FR_UNITS[w]
        prev = w
    return total + cur


def fr_num_norm(text: str) -> str:
    """法文 wer_num 用 (P109)：數字寫法統一成阿拉伯數字——deux／2、vingt-deux／22、soixante-dix／70、quatre-vingt-dix-neuf／99、
    deux cent mille／200000、「1 000」「1 000」(千分位空白、點)／1000、1er／2e／2ème／1, 「6 %」「6%」／6 pour cent。
    兩邊做同一套，只算寫法、不算對錯；冠詞 un／une 也會變 1 (兩邊一樣，不影響比對)。小數逗號 (3,5) 不動。"""
    t = unicodedata.normalize("NFKC", text or "").lower().replace("’", "'")
    t = re.sub(r"(?<=\d)[\s.\u202f\u00a0](?=\d{3}\b)", "", t)          # 1 000 000、1.000 → 1000000、1000
    t = re.sub(r"\bpour\s*cent\b|(?<=\d)\s*%", " pourcent", t)       # 「six pour cent」「6%」「6 %」→ 6 pourcent
    t = re.sub(r"\b(\d+)(?:ers?|res?|ères?|e|es|ème|èmes|eme|nde?)\b", r"\1", t)    # 1er、2e、3ème → 數字
    t = re.sub(r"\b(\d+)(?:,(\d+))?\s+(mille|millions?|milliards?)\b",        # 「2 millions」「3,5 milliards」→ 2000000、3500000000
               lambda m: str(int(Decimal(m.group(1) + "." + (m.group(2) or "0")) * _FR_MULT[m.group(3)])), t)
    t = _FR_NUM_RUN_RE.sub(lambda m: str(_fr_words_to_int(m.group(0))), t)
    return re.sub(r" {2,}", " ", t).strip()


# ---------------------------------------------------------------- 西班牙文、馬來文、阿拉伯文 (P153)
# 用意同 en_num_norm／fr_num_norm：只統一數字的寫法 (數字寫成字 ↔ 阿拉伯數字、千分位、序數、百分比)，數字本身錯了照算；兩邊做同一套。
# 數字詞連成一串時照該語言的語法合成一個數 (treinta y uno → 31、dua puluh dua → 22、خمسة وعشرون → 25)；
# 不合語法的接法拆成兩個數 (dos tres → 2 3、dua tiga → 2 3、ثلاثة أربعة → 3 4)，「y」「و」只在十位數那種接法才算數字的一部分。
# 冠詞 un／una、satu 也會變 1 (兩邊一樣，不影響比對)。

def _num_runs(text: str, lex, parse) -> str:
    """text 依空白切成詞 (標點留在詞的前後)；連續、中間沒有標點的數字詞交給 parse 合成，其他詞原樣。
    lex(詞) → 數字詞的 token 或 None；parse([token]) → [輸出的詞]。"""
    pieces = re.split(r"(\s+)", text)
    out: list = []
    run: list = []
    run_lead = ""

    def flush(trail: str = "") -> None:
        nonlocal run, run_lead
        if run:
            out.append(run_lead + " ".join(parse(run)) + trail)
        run, run_lead = [], ""

    for p in pieces:
        if not p or p.isspace():
            if not run:
                out.append(p)
            continue
        m = re.match(r"^([^\w]*)(.*?)([^\w]*)$", p, re.S)
        lead, core, trail = m.group(1), m.group(2), m.group(3)
        tok = lex(core) if core else None
        if tok is not None and not (run and lead):
            if not run:
                run_lead = lead
            run.append(tok)
            if trail:
                flush(trail)
                out.append(" ")
            continue
        if run:
            flush()
            out.append(" ")
        out.append(p)
        out.append(" ")
    flush()
    return re.sub(r"\s+", " ", "".join(out)).strip()


# ---- 西班牙文
_ES_U = {"cero": 0, "un": 1, "uno": 1, "una": 1, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5, "seis": 6, "siete": 7, "ocho": 8, "nueve": 9}
_ES_TEEN = {"diez": 10, "once": 11, "doce": 12, "trece": 13, "catorce": 14, "quince": 15, "dieciséis": 16, "dieciseis": 16,
            "diecisiete": 17, "dieciocho": 18, "diecinueve": 19, "veinte": 20, "veintiuno": 21, "veintiuna": 21, "veintiún": 21,
            "veintiun": 21, "veintidós": 22, "veintidos": 22, "veintitrés": 23, "veintitres": 23, "veinticuatro": 24,
            "veinticinco": 25, "veintiséis": 26, "veintiseis": 26, "veintisiete": 27, "veintiocho": 28, "veintinueve": 29}
_ES_TENS = {"treinta": 30, "cuarenta": 40, "cincuenta": 50, "sesenta": 60, "setenta": 70, "ochenta": 80, "noventa": 90}
_ES_H = {"cien": 100, "ciento": 100, **{f"{p}ient{g}": v * 100 for p, v in (("dosc", 2), ("tresc", 3), ("cuatroc", 4), ("seisc", 6),
                                                                            ("setec", 7), ("ochoc", 8), ("novec", 9)) for g in ("os", "as")},
         "quinientos": 500, "quinientas": 500}
_ES_ORD = {**{w + e: v for w, v in (("primer", 1), ("segund", 2), ("tercer", 3), ("cuart", 4), ("quint", 5), ("sext", 6),
                                    ("séptim", 7), ("septim", 7), ("octav", 8), ("noven", 9), ("décim", 10), ("decim", 10))
              for e in ("o", "a")}, "primer": 1, "tercer": 3}


def _es_lex(w: str):
    if w in _ES_U:
        return ("z" if w == "cero" else "u", _ES_U[w])
    if w in _ES_TEEN:
        return ("teen", _ES_TEEN[w])
    if w in _ES_TENS:
        return ("tens", _ES_TENS[w])
    if w in _ES_H:
        return ("cien" if w == "cien" else "h", _ES_H[w])
    if w == "mil":
        return ("mil", 1000)
    if w in ("millón", "millon", "millones"):
        return ("mill", 10 ** 6)
    if w in _ES_ORD:
        return ("ord", _ES_ORD[w])
    if w == "y":
        return ("y", 0)
    return None


def _es_parse(toks: list) -> list:
    out: list = []
    st: dict = {}

    def val() -> int:
        return st["mill"] + st["th"] + st["h"] + st["t"] + st["u"]

    def new() -> dict:
        return dict(mill=0, th=0, h=0, t=0, u=0, hset=False, tset=False, tens=False, uset=False, y=False, cien=False,
                    thset=False, millset=False, zero=False, any=False)

    def group_empty() -> bool:
        return not (st["hset"] or st["tset"] or st["uset"] or st["cien"])

    def can(kind: str, v: int) -> bool:
        if st["zero"]:
            return False
        if kind == "z":
            return not st["any"]
        if kind == "u":
            return not st["uset"] and not st["cien"] and (not st["tset"] or (st["tens"] and st["y"]))
        if kind in ("teen", "tens"):
            return not (st["tset"] or st["uset"] or st["cien"])
        if kind in ("h", "cien"):
            return group_empty()
        if kind == "mil":
            return not st["thset"]
        if kind == "mill":
            return not st["millset"]
        return False

    def take(kind: str, v: int) -> None:
        st["any"] = True
        if kind == "z":
            st["zero"] = True
        elif kind == "u":
            st["u"], st["uset"], st["y"] = v, True, False
        elif kind in ("teen", "tens"):
            st["t"], st["tset"], st["tens"] = v, True, kind == "tens"
        elif kind in ("h", "cien"):
            st["h"], st["hset"], st["cien"] = v, True, kind == "cien"
        elif kind == "mil":
            g = st["h"] + st["t"] + st["u"]
            st["th"], st["thset"] = (g or 1) * 1000, True
            st.update(h=0, t=0, u=0, hset=False, tset=False, tens=False, uset=False, cien=False)
        elif kind == "mill":
            g = st["th"] + st["h"] + st["t"] + st["u"]
            st["mill"], st["millset"] = (g or 1) * 10 ** 6, True
            st.update(th=0, thset=False, h=0, t=0, u=0, hset=False, tset=False, tens=False, uset=False, cien=False)

    for i, (kind, v) in enumerate(toks):
        if kind == "y":
            nxt = toks[i + 1] if i + 1 < len(toks) else None
            if st and st["tens"] and not st["uset"] and nxt is not None and nxt[0] == "u":
                st["y"] = True                                   # treinta y uno
                continue
            if st:
                out.append(str(val()))
            st = {}
            out.append("y")
            continue
        if kind == "ord":
            if st:
                out.append(str(val()))
            st = {}
            out.append(str(v))
            continue
        if not st or not can(kind, v):
            carry = None
            if st and kind in ("mil", "mill") and not group_empty():
                # 「mil dos mil」：倍數詞接不上時，前面這一組 (dos) 帶到新的數 → 1000 2000 (不是 1002 1000)
                carry = {k: st[k] for k in ("h", "t", "u", "hset", "tset", "tens", "uset", "cien")}
                st.update(h=0, t=0, u=0)
            if st and st["any"]:
                if carry is None or st["mill"] + st["th"]:
                    out.append(str(val()))
            st = new()
            if carry:
                st.update(carry, any=True)
        take(kind, v)
    if st:
        out.append(str(val()))
    return out


_ES_MULT_RE = re.compile(r"\b(\d+)(?:,(\d+))?\s+(mil|millón|millon|millones)\b")


def es_num_norm(text: str) -> str:
    """西班牙文 wer_num 用 (P153)：數字寫法統一成阿拉伯數字——treinta／30、veintidós (veintidos)／22、treinta y uno／31、
    ciento veinte／120、doscientas／200、dos mil trescientos／2300、un millón／1000000、mil millones／1000000000、
    「1.000」(千分位點)／1000、「2 mil」「3,5 millones」(數字＋mil／millones)、primero／1º／1.º／1er、segunda／2.ª、
    「6 %」「6%」「seis por ciento」／6 porciento。兩邊做同一套，只算寫法、不算對錯；冠詞 un／una 也會變 1 (兩邊一樣)。
    小數逗號 (3,5) 不動；千分位只認點 (空白千分位 1 000 不認：怕把兩個數接起來)。"""
    t = unicodedata.normalize("NFKC", text or "").lower()                # º → o、ª → a
    t = re.sub(r"(?<=\d)\.(?=\d{3}\b)", "", t)                          # 1.000.000 → 1000000
    t = re.sub(r"\b(\d+)\.?(?:o|a|os|as|er|ero|era|ro|ra|do|da|to|ta|vo|va|no|na|mo|ma)\b", r"\1", t)   # 1º、1.º、2.ª、3er → 數字
    t = re.sub(r"\bpor\s*ciento\b|(?<=\d)\s*%", " porciento", t)
    t = _ES_MULT_RE.sub(lambda m: str(int(Decimal(m.group(1) + "." + (m.group(2) or "0")) * (1000 if m.group(3) == "mil" else 10 ** 6))), t)
    t = _num_runs(t, _es_lex, _es_parse)
    return re.sub(r"(?<=\d)\s*%", " porciento", t)                     # 「seis %」：字換成數字之後才看得到


# ---- 馬來文 (含 Whisper 用印尼文解時的 delapan、persen、miliar)
_MS_U = {"satu": 1, "dua": 2, "tiga": 3, "empat": 4, "lima": 5, "enam": 6, "tujuh": 7, "lapan": 8, "delapan": 8, "sembilan": 9}
_MS_SE = {"sepuluh": ("t", 10), "sebelas": ("t", 11), "seratus": ("h", 100), "seribu": ("th", 1000), "sejuta": ("mill", 10 ** 6)}
_MS_MULT = {"puluh": 10, "belas": 10, "ratus": 100, "ribu": 1000, "juta": 10 ** 6, "bilion": 10 ** 9, "miliar": 10 ** 9}


def _ms_lex(w: str):
    if w in _MS_U:
        return ("u", _MS_U[w])
    if w in ("kosong", "sifar", "nol"):
        return ("z", 0)
    if w in _MS_SE:
        return ("se",) + _MS_SE[w]
    if w in _MS_MULT:
        return ("m", w)
    return None


def _ms_parse(toks: list) -> list:
    out: list = []
    st: dict = {}

    def new() -> dict:
        return dict(bil=0, mill=0, th=0, h=0, t=0, u=0, p=None, hset=False, tset=False, tclosed=False, uset=False,
                    thset=False, millset=False, bilset=False, zero=False, any=False)

    def group() -> int:
        return st["h"] + st["t"] + st["u"] + (st["p"] or 0)

    def val() -> int:
        return st["bil"] + st["mill"] + st["th"] + group()

    def can(tok) -> bool:
        if st["zero"]:
            return False
        kind = tok[0]
        if kind == "z":
            return not st["any"]
        if kind == "u":
            return st["p"] is None and not st["uset"] and not st["tclosed"]
        if kind == "se":
            sub = tok[1]
            if sub == "t":
                return st["p"] is None and not (st["tset"] or st["uset"])
            if sub == "h":
                return st["p"] is None and group() == 0 and not st["hset"]
            if sub == "th":
                return st["p"] is None and group() == 0 and not st["thset"]
            return st["p"] is None and group() == 0 and st["th"] == 0 and not st["millset"]
        w = tok[1]
        if w in ("puluh", "belas"):
            return st["p"] is not None and not (st["tset"] or st["uset"])
        if w == "ratus":
            return st["p"] is not None and not (st["hset"] or st["tset"] or st["uset"])
        if w == "ribu":
            return group() > 0 and not st["thset"]
        if w == "juta":
            return (group() > 0 or st["th"] > 0) and not st["millset"]
        return (group() > 0 or st["th"] > 0 or st["mill"] > 0) and not st["bilset"]

    def take(tok) -> None:
        st["any"] = True
        kind = tok[0]
        if kind == "z":
            st["zero"] = True
        elif kind == "u":
            st["p"] = tok[1]
        elif kind == "se":
            sub, v = tok[1], tok[2]
            if sub == "t":
                st["t"], st["tset"], st["tclosed"] = v, True, True
            elif sub == "h":
                st["h"], st["hset"] = v, True
            elif sub == "th":
                st["th"], st["thset"] = v, True
            else:
                st["mill"], st["millset"] = v, True
        else:
            w, p = tok[1], st["p"]
            if w == "puluh":
                st["t"], st["tset"] = p * 10, True
            elif w == "belas":
                st["t"], st["tset"], st["tclosed"] = p + 10, True, True
            elif w == "ratus":
                st["h"], st["hset"] = p * 100, True
            elif w == "ribu":
                st["th"], st["thset"] = group() * 1000, True
                st.update(h=0, t=0, u=0, hset=False, tset=False, tclosed=False, uset=False)
            elif w == "juta":
                st["mill"], st["millset"] = (st["th"] + group()) * 10 ** 6, True
                st.update(th=0, thset=False, h=0, t=0, u=0, hset=False, tset=False, tclosed=False, uset=False)
            else:
                st["bil"], st["bilset"] = (st["mill"] + st["th"] + group()) * 10 ** 9, True
                st.update(mill=0, millset=False, th=0, thset=False, h=0, t=0, u=0, hset=False, tset=False, tclosed=False, uset=False)
            st["p"] = None
        if kind == "u" or kind == "z":
            return

    for tok in toks:
        carry = None
        if st and not can(tok):
            if tok[0] == "m" and tok[1] in ("ribu", "juta", "bilion", "miliar") and group() > 0:
                # 「seribu dua ribu」：倍數詞接不上時，前面這一組 (dua) 帶到新的數 → 1000 2000 (不是「1002 ribu」，第二次又變 1002000)
                carry = {k: st[k] for k in ("h", "t", "u", "p", "hset", "tset", "tclosed", "uset")}
                st.update(h=0, t=0, u=0, p=None)
                if val():
                    out.append(str(val()))
            else:
                out.append(str(val()) if st["any"] else "")
            st = {}
        if not st:
            st = new()
            if carry:
                st.update(carry, any=True)
            if not can(tok):                 # 開頭就是 puluh／ribu 這種單獨的倍數詞：不是數字，照原字
                out.append(tok[1] if tok[0] == "m" else "")
                st = {}
                continue
        take(tok)
        if tok[0] == "u" and st["tset"] and not st["tclosed"]:
            st["u"], st["uset"], st["p"] = st["p"], True, None     # dua puluh dua：個位數接在十位後面
    if st:
        out.append(str(val()))
    return [o for o in out if o != ""]


_MS_MULT_RE = re.compile(r"\b(\d+)(?:[.,](\d{1,2}))?\s+(ribu|juta|bilion|miliar)\b")


def ms_num_norm(text: str) -> str:
    """馬來文 wer_num 用 (P153)：數字寫法統一成阿拉伯數字——satu～sembilan (lapan／delapan)、sepuluh／10、sebelas／11、
    dua belas／12、dua puluh dua／22、seratus／100、dua ratus／200、seribu／1000、dua ribu tiga ratus／2300、juta、sejuta；
    「1,000」「1.000」(千分位)／1000、「2.5 juta」、「6%」「6 %」「enam persen」／6 peratus。兩邊做同一套，只算寫法；
    satu 當「一個」用時也變 1 (兩邊一樣)。"""
    t = unicodedata.normalize("NFKC", text or "").lower()
    t = re.sub(r"(?<=\d)[.,](?=\d{3}\b)", "", t)                       # 1,000、1.000 → 1000
    t = re.sub(r"\bpersen\b|(?<=\d)\s*%", " peratus", t)
    t = _MS_MULT_RE.sub(lambda m: str(int(Decimal(m.group(1) + "." + (m.group(2) or "0")) * _MS_MULT[m.group(3)])), t)
    t = _num_runs(t, _ms_lex, _ms_parse)
    return re.sub(r"(?<=\d)\s*%", " peratus", t)


# ---- 阿拉伯文 (先做 _AR_NORM：hamza 的 alef 都算 ا、ى 算 ي、東阿拉伯數字算阿拉伯數字；母音符號拿掉)
_AR_HARAKAT_RE = re.compile(r"[ً-ْٰـ]")
_AR_PERSIAN_DIGITS = str.maketrans({chr(0x06F0 + i): str(i) for i in range(10)})


def _ar_forms(word: str) -> list:
    """詞尾 ة 也接受寫成 ه (ASR 常見)。"""
    return [word, word[:-1] + "ه"] if word.endswith("ة") else [word]


_AR_WORDS: dict = {}
for _w, _k, _v in ([(w, "u", v) for v, ws in ((1, "واحد واحدة"), (2, "اثنان اثنين اثنتان اثنتين"), (3, "ثلاثة ثلاث"),
                                                (4, "اربعة اربع"), (5, "خمسة خمس"), (6, "ستة ست"), (7, "سبعة سبع"),
                                                (8, "ثمانية ثماني ثمان"), (9, "تسعة تسع")) for w in ws.split()]
                   + [(w, "ten", 10) for w in ("عشرة", "عشر")]
                   + [(w, "ahad", 11) for w in ("احد", "احدى")] + [(w, "ithna", 12) for w in ("اثنا", "اثني", "اثنتا", "اثنتي")]
                   + [(w, "tens", v * 10) for v, ws in ((2, "عشرون عشرين"), (3, "ثلاثون ثلاثين"), (4, "اربعون اربعين"),
                                                         (5, "خمسون خمسين"), (6, "ستون ستين"), (7, "سبعون سبعين"),
                                                         (8, "ثمانون ثمانين"), (9, "تسعون تسعين")) for w in ws.split()]
                   + [(w, "h", 100) for w in ("مئة", "مائة")] + [(w, "h", 200) for w in ("مئتان", "مئتين", "مئتا", "مائتان", "مائتين", "مائتا")]
                   + [(p + m, "h", v * 100) for v, ps in ((3, "ثلاث"), (4, "اربع"), (5, "خمس"), (6, "ست"), (7, "سبع"),
                                                          (8, "ثمان ثماني"), (9, "تسع")) for p in ps.split() for m in ("مئة", "مائة")]
                   + [("الف", "th", 1000), ("الاف", "th", 1000), ("الفان", "th2", 2000), ("الفين", "th2", 2000),
                      ("مليون", "mill", 10 ** 6), ("ملايين", "mill", 10 ** 6), ("مليونان", "mill2", 2 * 10 ** 6),
                      ("مليونين", "mill2", 2 * 10 ** 6)]):
    for _f in _ar_forms(_w):
        _AR_WORDS[_f] = (_k, _v)


def _ar_lex(w: str):
    if w in _AR_WORDS:
        return _AR_WORDS[w] + (False,)
    if w.startswith("و") and w[1:] in _AR_WORDS:
        return _AR_WORDS[w[1:]] + (True,)                        # و＋數字詞：「وعشرون」
    if w == "و":
        return ("and", 0, False)
    return None


def _ar_parse(toks: list) -> list:
    # 「و」單獨一個詞時併到下一個詞 (「خمسة و عشرون」)；「احد／اثنا」＋「عشر」併成 11、12，「ثلاثة عشر」併成 13
    merged: list = []
    conj_next = False
    for kind, v, conj in toks:
        if kind == "and":
            if conj_next:
                merged.append(("word", "و", False))
            conj_next = True
            continue
        merged.append((kind, v, conj or conj_next))
        conj_next = False
    if conj_next:
        merged.append(("word", "و", False))
    toks2: list = []
    i = 0
    while i < len(merged):
        kind, v, conj = merged[i]
        nxt = merged[i + 1] if i + 1 < len(merged) else None
        if kind in ("u", "ahad", "ithna") and nxt is not None and nxt[0] == "ten" and not nxt[2] and (kind != "u" or v <= 9):
            if kind == "u" and v == 1 and not conj and toks2:
                conj = True          # 「وأحد عشر」做完 alef 正規化變成「واحد عشر」：前面有數字時是「و＋احد عشر」(和十一)
            toks2.append(("teen", 10 + (v if kind == "u" else v - 10), conj))
            i += 2
            continue
        if kind in ("ahad", "ithna"):
            toks2.append(("word", {11: "احد", 12: "اثنا"}[v], conj))   # 單獨的「احد」不是數字 (星期日、某人)
            i += 1
            continue
        toks2.append((kind if kind != "ten" else "u", v, conj))
        i += 1

    out: list = []
    st: dict = {}

    def val() -> int:
        return st["mill"] + st["th"] + st["h"] + st["t"] + st["u"]

    def after_big() -> bool:            # 剛接過百位或倍數詞，後面要用「و」接
        return st["any"] and not st["uset"] and not st["tset"]

    def can(kind: str, v: int, conj: bool) -> bool:
        if not st:
            return True
        if kind == "u" or kind == "teen":
            return conj and after_big()
        if kind == "tens":
            return (conj and st["uset"] and not st["teen"] and not st["tset"]) or (conj and after_big())
        if kind == "h":
            if not conj and v == 100 and st["uset"] and 3 <= st["u"] <= 9 and not st["tset"] and not st["hset"]:
                return True                                          # 「ثلاث مئة」分開寫
            return conj and after_big() and not st["hset"]
        if kind in ("th", "th2"):
            return not conj and not st["thset"] and not st["millset2"] and (kind == "th" or not (st["uset"] or st["tset"] or st["hset"]))
        if kind in ("mill", "mill2"):
            return not conj and not st["millset"] and (kind == "mill" or not (st["uset"] or st["tset"] or st["hset"] or st["thset"]))
        return False

    def take(kind: str, v: int) -> None:
        st["any"] = True
        if kind == "u":
            st["u"], st["uset"] = v, True
        elif kind == "teen":
            st["u"], st["uset"], st["teen"] = v, True, True
        elif kind == "tens":
            st["t"], st["tset"] = v, True
        elif kind == "h":
            if st["uset"] and not st["hset"] and v == 100 and not st["tset"] and st["u"] >= 3:
                st["h"], st["u"], st["uset"] = st["u"] * 100, 0, False
            else:
                st["h"] = v
            st["hset"] = True
        elif kind in ("th", "th2"):
            g = st["h"] + st["t"] + st["u"]
            st["th"] = v if kind == "th2" else (g or 1) * 1000
            st["thset"] = True
            st.update(h=0, t=0, u=0, hset=False, tset=False, uset=False, teen=False)
        else:
            g = st["th"] + st["h"] + st["t"] + st["u"]
            st["mill"] = v if kind == "mill2" else (g or 1) * 10 ** 6
            st["millset"] = True
            st.update(th=0, thset=False, h=0, t=0, u=0, hset=False, tset=False, uset=False, teen=False)

    def flush() -> None:
        nonlocal st
        if st:
            out.append(("و" if st["conj"] else "") + str(val()))
        st = {}

    for kind, v, conj in toks2:
        if kind == "word":
            flush()
            out.append(("و" if conj else "") + v)
            continue
        carry = None
        if st and not can(kind, v, conj):
            if kind in ("th", "mill") and not conj and (st["hset"] or st["tset"] or st["uset"]):
                # 「ألف ثلاثة آلاف」：倍數詞接不上時，前面這一組帶到新的數 → 1000 3000
                carry = {k: st[k] for k in ("h", "t", "u", "hset", "tset", "uset", "teen")}
                st.update(h=0, t=0, u=0)
                if val():
                    out.append(("و" if st["conj"] else "") + str(val()))
                st = {}
            else:
                flush()
        if not st:
            st = dict(mill=0, th=0, h=0, t=0, u=0, hset=False, tset=False, uset=False, teen=False, thset=False,
                      millset=False, millset2=False, any=False, conj=conj)
            if carry:
                st.update(carry, any=True, conj=False)
        take(kind, v)
    flush()
    return out


_AR_PERCENT_RE = re.compile(r"(?:\bفي\s+|\bب)(?:ال)?(?:مئة|مائة|مئه|مائه|مية)\b|(?<=\d)\s*%")
_AR_MULT_RE = re.compile(r"(?<![\w.])(\d+)(?:\.(\d+))?\s+(الف|الاف|مليون|ملايين)(?!\w)")


def ar_num_norm(text: str) -> str:
    """阿拉伯文 wer_num 用 (P153)：數字寫法統一成阿拉伯數字——٠～٩ (和 ۰～۹)／0～9、واحد…عشرة、أحد عشر／11、ثلاثة عشر／13、
    عشرون (عشرين)…تسعون、خمسة وعشرون (و 可以分開寫)／25、مئة (مائة)、مئتان、ثلاثمئة (ثلاث مئة)、ألف、ألفان、ثلاثة آلاف／3000、
    ألف وخمسمئة／1500、مليون；「٬」千分位、「٫」小數點；「6%」「٦٪」「ستة بالمئة」「في المئة」／6 بالمئة。
    先做 _AR_NORM (hamza 的 alef 都算 ا、ى 算 ي) 並拿掉母音符號，和 CER 的 norm 一樣。兩邊做同一套，只算寫法。"""
    t = unicodedata.normalize("NFKC", text or "")
    t = _AR_HARAKAT_RE.sub("", t).translate(_AR_NORM).translate(_AR_PERSIAN_DIGITS).lower()
    t = t.replace("٪", "%").replace("٫", ".")
    t = re.sub(r"(?<=\d)[٬,](?=\d{3}\b)", "", t)
    t = _AR_PERCENT_RE.sub(" بالمئة", t)
    t = _AR_MULT_RE.sub(lambda m: str(int(Decimal(m.group(1) + "." + (m.group(2) or "0")) * (1000 if "ال" in m.group(3) else 10 ** 6))), t)
    t = _num_runs(t, _ar_lex, _ar_parse)
    return re.sub(r"(?<=\d)\s*%", " بالمئة", t)


# ---- 阿拉伯文書寫變體 (P154)：只統一寫法，不算辨識錯。逐條的理由與風險見 mac_reports/P154-localnote-ar-text-norm.md。
_AR_TASHKEEL_RE = re.compile(r"[\u0610-\u061a\u064b-\u065f\u0670\u06d6-\u06dc\u06df-\u06e8\u06ea-\u06ed]")   # 母音符號、Quran 標記
_AR_INVISIBLE_RE = re.compile(r"[\u200b-\u200f\u061c\u202a-\u202e\u2066-\u2069\ufeff]")   # RLM／LRM／ALM、ZWJ／ZWNJ、方向控制
_AR_PUNCT_RE = re.compile(r"[\u060c\u061b\u061f\u06d4]")                       # ، ؛ ؟ ۔ → 分隔
_AR_LETTERS = str.maketrans({"\u0640": None,                                        # tatweel
                             "أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا",                 # alef 變體
                             "ى": "ي",                                               # alef maqsura → yeh
                             "\u06cc": "ي", "\u06a9": "ك"})                         # 波斯字形 ی ک
_AR_TAA = str.maketrans({"ة": "ه"})
_AR_HAMZA = str.maketrans({"ؤ": "و", "ئ": "ي"})


def ar_text_norm(text: str, taa_marbuta: bool = True, hamza: bool = False) -> str:
    """阿拉伯文評分用的書寫變體統一 (P154)：NFKC (呈現形式、lam-alef 連字) → 拿掉看不見的格式字元、tashkeel、tatweel →
    alef 變體 أ إ آ ٱ → ا、ى → ي、波斯字形 ی ک → ي ك → (taa_marbuta) ة → ه → (hamza) ؤ → و、ئ → ي → 阿拉伯標點 ، ؛ ؟ ۔ 換成空白。
    taa_marbuta 預設開 (ASR 評分常見，但會把少數字合併，例 مدرسة 學校／مدرسه 他的老師)；hamza 預設關 (會合併 سئل 被問／سيل 洪水)。
    其他文字只轉小寫。兩邊做同一套，只算寫法。"""
    t = unicodedata.normalize("NFKC", text or "")
    t = _AR_INVISIBLE_RE.sub("", t)
    t = _AR_TASHKEEL_RE.sub("", t).translate(_AR_LETTERS)
    if taa_marbuta:
        t = t.translate(_AR_TAA)
    if hamza:
        t = t.translate(_AR_HAMZA)
    t = _AR_PUNCT_RE.sub(" ", t).lower()
    return re.sub(r"[ \t]{2,}", " ", t).strip()


def ar_wer_norm(text: str) -> str:
    """阿拉伯文 wer_num 用：書寫變體統一 (ar_text_norm，P154；ة → ه 開、hamza 座關) → 數字寫法統一 (ar_num_norm，P153) →
    再統一一次。前面那次：看不見的字元夾在數字和「%」之間 (「0\u200f%」) 時 ar_num_norm 認不出百分比 (hypothesis 冪等抓到)；
    後面那次：ar_num_norm 補上的「بالمئة」要再換成 ه。"""
    return ar_text_norm(ar_num_norm(ar_text_norm(text)))


_LANG_NUM_NORM = {"en": en_num_norm, "fr": fr_num_norm, "es": es_num_norm, "ms": ms_num_norm, "ar": ar_wer_norm}


def lang_num_norm(lang):
    """依語系挑 wer_num 的數字寫法統一 (P153)；不認得的語系照原本用 en_num_norm。阿拉伯文另外統一書寫變體 (ar_wer_norm，P154)。"""
    return _LANG_NUM_NORM.get((lang or "").lower(), en_num_norm)


def num_norm(text: str) -> str:
    """cer_num 用：中文數字一律轉阿拉伯數字（十月十一日 → 10月11日、百分之十 → 10%、12萬 → 120000）後再 norm。"""
    s = (text or "").translate(_NUM_T2S)
    return norm(_WAN_RE.sub(_wan_to_digits, _cn_digits(s)))


def cer_num(ref: str, hyp: str):
    """不計數字寫法的 CER：參考稿寫「十月十一日、一千五百台」、ASR 寫「10月11日、1500台」不算錯。
    2026-11-12 量測：GS3 實錄高精度稿的 cer 約 0.17–0.21，其中約 2/3 是這種寫法差異（cer_num 約 0.05–0.07）。
    沒裝 cn2an 回傳 None。"""
    if cn2an is None:
        return None
    r, h = num_norm(ref), num_norm(hyp)
    return round(levenshtein(r, h) / max(1, len(r)), 4)


# 事實比對另加的數字寫法 (只用在 fact_hits，cer_num 不變)：cn2an 不轉單獨的「百台」，「2百台」也不轉 (12-02 日文測試會議
# SenseVoice 寫「百台で三日間」「サンプルを2百台」，事實「100台」「200」算沒抓到)。單獨的「千萬」「百萬」不換 (「千萬不要」)。
_FACT_BARE_UNIT_RE = re.compile(r"(?<![零〇一二兩两三四五六七八九十百千萬万億亿0-9])([百千])(?=[台臺人名個个件位家張张輛辆])")
_FACT_DIGIT_UNIT_RE = re.compile(r"(?<![0-9.零〇一二兩两三四五六七八九十百千萬万億亿])([0-9]{1,3})([十百千])"
                                 r"(?![零〇一二兩两三四五六七八九十百千萬万億亿0-9])")
_FACT_UNIT_MUL = {"十": 10, "百": 100, "千": 1000}


def _fact_num_variant(text: str) -> str:
    t = _FACT_BARE_UNIT_RE.sub(lambda m: "一" + m.group(1), text or "")
    t = _FACT_DIGIT_UNIT_RE.sub(lambda m: str(int(m.group(1)) * _FACT_UNIT_MUL[m.group(2)]), t)
    return _cn_digits(t)


def _in_whole_number(needle: str, hay: str) -> bool:
    """needle 出現在 hay，而且頭尾的數字不是更長一串數字的一部分 (「2000000」不算出現在「200000000」裡、「6percent」不算出現在「16percent」裡)。"""
    if not needle:
        return False
    pat = ("(?<![0-9])" if needle[0] in "0123456789" else "") + re.escape(needle) + ("(?![0-9])" if needle[-1] in "0123456789" else "")
    return re.search(pat, hay) is not None


def fact_hits(text: str, facts: dict) -> dict:
    """事實是否出現在 text。另比一份國字數字轉阿拉伯數字的版本 (12-02 日文測試會議：SenseVoice 寫「九月二日」「三十名」，
    事實是「9月2日」「30名」，原本全算沒抓到)；只會多算命中，不會少。
    英文數字也另比一份 (12-08)：兩邊都做 en_num_norm 再比——Qwen3-ASR 英文寫「thirty seats」「Twenty-two」「six percent」
    「September second」，事實是「30 seats」「22」「6%」「September 2」(.228 en_short 0.6B：19 個事實 5 個因為寫法算沒抓到)。
    這一份的數字要整串對上 (_in_whole_number)：Whisper 翻譯稿「200 million yuan」統一成 200000000，不能算有「2,000,000」。"""
    hays = [_fact_norm(text)]
    if cn2an is not None:
        try:
            hays += [_fact_norm(_cn_digits(text or "")), _fact_norm(_fact_num_variant(text))]
        except Exception as e:
            _log.debug("fact_hits 國字數字轉換略過：%s", e)
    en_hay = _fact_norm(en_num_norm(text))
    return {k: any(_fact_norm(v) in t for v in vs for t in hays) or any(_in_whole_number(_fact_norm(en_num_norm(v)), en_hay) for v in vs)
            for k, vs in facts.items()}


def recall(hits: dict) -> float:
    return round(sum(hits.values()) / len(hits), 4) if hits else 1.0


def summary_body(markdown: str) -> str:
    """去掉 app 匯出 markdown 中附帶的「## 逐字稿」段，只留 LLM 紀要本身。"""
    md = markdown or ""
    i = md.find("## 逐字稿")
    return md[:i] if i >= 0 else md


def summary_checks(summary: str, fixture: dict, transcript: str = None) -> dict:
    """transcript 有給時，另算 recap_recall_rel：只以逐字稿中確實出現的總結事實為分母 (ASR 聽錯的字 LLM 不可能寫對)。"""
    s = summary or ""
    kws = fixture.get("topic_keywords") or []
    # topic_keywords_alt：同順序的其他寫法 (外語會議的英文／中文紀要)，任一個出現就算這個議題有寫到
    alts = fixture.get("topic_keywords_alt") or []
    kw_hit = [k for i, k in enumerate(kws) if any(x.lower() in s.lower() for x in [k] + list(alts[i] if i < len(alts) else []))]
    denom = min(len(kws), 5) or 1
    lines = [l.strip() for l in s.splitlines() if l.strip() and not l.strip().startswith(("## ", "|---", "| ---"))]
    rh = fact_hits(s, fixture.get("recap_facts") or {})
    rel = {}
    if transcript is not None:
        possible = [k for k, v in fact_hits(transcript, fixture.get("recap_facts") or {}).items() if v]
        rel = {"recap_in_transcript": len(possible),
               "recap_recall_rel": round(sum(rh[k] for k in possible) / len(possible), 4) if possible else None}
    return {**rel,
        "summary_chars": len(s),
        "sections_ok": all(x in s for x in SECTIONS) or all(x in s for x in SECTIONS_EN),
        "placeholder_echo": any(p in s for p in PLACEHOLDERS),
        "duplicate_lines": len(lines) - len(set(lines)),
        "recap_recall": recall(rh),
        "recap_missing": [k for k, v in rh.items() if not v],
        "topic_coverage": round(min(1.0, len(kw_hit) / denom), 4),
        "topics_hit": kw_hit,
    }


_NO_SPACE_LANGS = ("zh", "ja", "ko", "yue")


def transcript_checks(transcript: str, fixture: dict) -> dict:
    """英文等用空白分字的語言 (12-04)：cer_num 兩邊先 en_num_norm (eight／8、15th／15、percent／%、大小寫)，
    同 stage_cer 的英文算法；cer 保留原始值 (數字寫法照算)。"""
    spaced = (fixture.get("lang") or "zh") not in _NO_SPACE_LANGS
    ref = (" " if spaced else "").join(t for _, t in fixture["lines"])
    fh = fact_hits(transcript, fixture.get("facts") or {})
    return {
        "cer": cer(ref, transcript or ""),
        "cer_num": cer_num(en_num_norm(ref), en_num_norm(transcript or "")) if spaced else cer_num(ref, transcript or ""),
        "ref_chars": len(norm(ref)),
        "hyp_chars": len(norm(transcript or "")),
        "fact_recall": recall(fh),
        "facts_missing": [k for k, v in fh.items() if not v],
    }


def evaluate(result: dict, th: dict) -> list:
    """回傳 [(check, value, limit, passed)]；result 為 e2e.run_case() 輸出。"""
    out = []

    def chk(name, value, limit, ok):
        out.append({"check": name, "value": value, "limit": limit, "passed": bool(ok)})

    t, s, r = result["transcript_eval"], result.get("summary_eval"), result.get("resources", {})
    chk("app_state_done", result.get("state"), "done", result.get("state") == "done")
    chk("transcript_cer", t["cer"], f"<= {th['transcript_cer_max']}", t["cer"] <= th["transcript_cer_max"])
    chk("transcript_fact_recall", t["fact_recall"], f">= {th['transcript_fact_recall_min']}", t["fact_recall"] >= th["transcript_fact_recall_min"])
    if th.get("summary_required", True):
        chk("summary_present", bool(s and s["summary_chars"] > 0), True, bool(s and s["summary_chars"] > 0))
        if s:
            chk("summary_sections", s["sections_ok"], True, s["sections_ok"])
            chk("summary_no_placeholder", not s["placeholder_echo"], True, not s["placeholder_echo"])
            chk("summary_no_duplicate_lines", s["duplicate_lines"], f"<= {th['summary_duplicate_lines_max']}", s["duplicate_lines"] <= th["summary_duplicate_lines_max"])
            rr = s["recap_recall_rel"] if s.get("recap_recall_rel") is not None else s["recap_recall"]
            chk("summary_recap_recall", rr, f">= {th['summary_recap_recall_min']}", rr >= th["summary_recap_recall_min"])
            chk("summary_topic_coverage", s["topic_coverage"], f">= {th['summary_topic_coverage_min']}", s["topic_coverage"] >= th["summary_topic_coverage_min"])
        lat = result.get("summary_latency_s")
        lim = th["summary_latency_base_s"] + th["summary_latency_per_min_s"] * result.get("audio_s", 0) / 60.0
        chk("summary_latency_s", lat, f"<= {lim:.0f}", lat is not None and lat <= lim)
    n_npu, n_cpu, n_sv = result.get("stt_npu_chunks", 0), result.get("stt_cpu_chunks", 0), result.get("stt_sv_chunks", 0)
    n_qwen = result.get("stt_qwen_chunks", 0)
    if n_qwen:   # 即時稿選 Qwen3-ASR (12-07)：同 SenseVoice 的算法，失敗改走 Whisper 的段數算進分母
        ratio = round(n_qwen / max(1, n_qwen + n_sv + n_npu + n_cpu), 4)
        chk("stt_qwen_ratio", ratio, f">= {th['stt_npu_ratio_min']}", ratio >= th["stt_npu_ratio_min"])
    elif n_sv:   # 即時稿選 SenseVoice (11-13)：看有多少段真的由 SenseVoice 轉 (失敗改走 Whisper 的段數算進分母)
        ratio = round(n_sv / max(1, n_sv + n_npu + n_cpu), 4)
        chk("stt_sv_ratio", ratio, f">= {th['stt_npu_ratio_min']}", ratio >= th["stt_npu_ratio_min"])
    else:
        ratio = round(n_npu / max(1, n_npu + n_cpu), 4)
        chk("stt_npu_ratio", ratio, f">= {th['stt_npu_ratio_min']}", ratio >= th["stt_npu_ratio_min"])
    chk("hailo_busy_errors", result.get("hailo_busy_errors", 0), f"<= {th['hailo_busy_errors_max']}", result.get("hailo_busy_errors", 0) <= th["hailo_busy_errors_max"])
    tail = (result.get("metrics") or {}).get("stt_tail_wait")
    chk("stt_tail_wait_s", tail, f"<= {th['stt_tail_wait_max_s']}", tail is not None and tail <= th["stt_tail_wait_max_s"])
    rec = r.get("rec_cpu_avg")
    chk("rec_cpu_avg_pct", rec, f"<= {th['rec_cpu_avg_max']}", rec is not None and rec <= th["rec_cpu_avg_max"])
    chk("cpu_temp_max_c", r.get("cpu_temp_max"), f"<= {th['cpu_temp_max']}", (r.get("cpu_temp_max") or 0) <= th["cpu_temp_max"])
    chk("ram_peak_mb", r.get("ram_peak_mb"), f"<= {th['ram_peak_mb_max']}", (r.get("ram_peak_mb") or 0) <= th["ram_peak_mb_max"])
    # 看換頁區最高總量，不看增量 (11-27 Andrew)：增量會在錄音結束那 1 分鐘、RAM 仍有 4 GB 以上可用時，因 zram 換出閒置頁而跳 70–120 MB，
    # 同環境 0211cda／430dae7 都是 93 MB → 不是記憶體不足。swap_growth_mb 仍記在 resources 供參考
    chk("swap_max_mb", r.get("swap_max_mb"), f"<= {th['swap_max_mb_max']}", (r.get("swap_max_mb") or 0) <= th["swap_max_mb_max"])
    thr_ok = r.get("throttled_start") in (None, "throttled=0x0") and r.get("throttled_end") in (None, "throttled=0x0")
    chk("not_throttled", f"{r.get('throttled_start')}/{r.get('throttled_end')}", "throttled=0x0", thr_ok)
    chk("no_app_errors", len(result.get("errors") or []), "== 0", not result.get("errors"))
    a = result.get("api")
    if a is not None and "api_max_gap_s_max" in th:
        gap = a.get("max_gap_s")
        chk("api_max_gap_s", gap, f"<= {th['api_max_gap_s_max']}", gap is not None and gap <= th["api_max_gap_s_max"])
    return out


def thresholds_for(cfg: dict, minutes: float) -> dict:
    th = dict(cfg["default"])
    th.update((cfg.get("per_minutes") or {}).get(f"{minutes:g}", {}))
    return th
