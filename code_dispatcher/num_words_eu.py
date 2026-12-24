# -*- coding: utf-8 -*-
"""num_words_eu.py：葡、義、德文的「數字寫成字 → 阿拉伯數字」(2026-12-24 Andrew 新增義大利文、德文，葡萄牙文同批)。
用法和 num_words.py 的 es_num_norm 相同，評分 (tools/e2e/scoring.py) 與翻譯的數字保護 (transcript_translate) 共用：
- required=False (評分)：冠詞 um／un／ein、序數詞 (primeiro、terzo、dritte) 也換成數字，兩邊做同一套，只統一寫法、不判對錯。
- required=True (翻譯)：單獨的冠詞與序數詞不換，不要求譯文出現這些數。
葡文是一個詞一個數、中間用 e 連接 (vinte e dois、cento e vinte)，重用西文的解析器；義、德文整個數黏成一個詞
(ventidue、zweiundzwanzig)，查表。純函式，只用標準函式庫。
"""
import re
import unicodedata
from decimal import Decimal
from typing import Callable, Dict, List, Optional, Tuple

from num_words import _es_parse, _mask_singles, _num_runs

Token = Tuple[str, int]


def _split(w: str) -> str:
    """詞中間插佔位字元，不讓它被當成數字詞 (最後再拿掉)。"""
    return w[:1] + "\ue004" + w[1:]


def _digits(t: str, mult: Dict[str, int], percent: str, percent_out: str) -> str:
    """阿拉伯數字的寫法：千分位點 (1.000)、「2,5 milhões」、百分比。"""
    t = re.sub(r"(?<=\d)[.   ](?=\d{3}\b)", "", t)
    words = "|".join(sorted(mult, key=len, reverse=True))
    t = re.sub(rf"\b(\d+)(?:,(\d+))?\s+({words})\b",
               lambda m: str(int(Decimal(m.group(1) + "." + (m.group(2) or "0")) * mult[m.group(3)])), t)
    return re.sub(rf"(?<=\d)\s*%|\b(?:{percent})\b", " " + percent_out, t)


def _norm(text: str, required: bool, lex: Callable[[str], Optional[Token]], parse: Callable[[List[Token]], List[str]], mult: Dict[str, int],
          percent: str, percent_out: str, articles: Tuple[str, ...], ordinals: Tuple[str, ...], connectors: Tuple[str, ...] = ()) -> str:
    t = unicodedata.normalize("NFKC", text or "").lower().replace("’", "'")
    restore = None
    if required:
        t, restore = _mask_singles(t, lambda w: (lex(w) or ("ord", 0))[0] not in ("ord", "y"), articles, always=ordinals, connectors=connectors)
    t = _digits(t, mult, percent, percent_out)
    t = _num_runs(t, lex, parse)
    t = _digits(t, mult, percent, percent_out)      # 「dois bilhões」「seis %」：字換成數字之後才看得到
    t = re.sub(r"\s+", " ", t).strip()
    return restore(t) if restore else t


# ---------------------------------------------------------------- 葡萄牙文 (葡、巴兩種拼法)
_PT_U = {"zero": 0, "um": 1, "uma": 1, "dois": 2, "duas": 2, "três": 3, "tres": 3, "quatro": 4, "cinco": 5, "seis": 6, "sete": 7, "oito": 8, "nove": 9}
_PT_TEEN = {"dez": 10, "onze": 11, "doze": 12, "treze": 13, "catorze": 14, "quatorze": 14, "quinze": 15, "dezasseis": 16, "dezesseis": 16,
            "dezassete": 17, "dezessete": 17, "dezoito": 18, "dezanove": 19, "dezenove": 19}
_PT_TENS = {"vinte": 20, "trinta": 30, "quarenta": 40, "cinquenta": 50, "sessenta": 60, "setenta": 70, "oitenta": 80, "noventa": 90}
_PT_H = {"cem": 100, "cento": 100, **{p + g: v * 100 for p, v in (("duzent", 2), ("trezent", 3), ("quatrocent", 4), ("quinhent", 5), ("seiscent", 6),
                                                                  ("setecent", 7), ("oitocent", 8), ("novecent", 9)) for g in ("os", "as")}}
_PT_ORD = {w + e: v for w, v in (("primeir", 1), ("segund", 2), ("terceir", 3), ("quart", 4), ("quint", 5), ("sext", 6), ("sétim", 7),
                                 ("oitav", 8), ("non", 9), ("décim", 10)) for e in ("o", "a", "os", "as")}
_PT_MULT = {"mil milhões": 10 ** 9, "mil": 1000, "milhão": 10 ** 6, "milhões": 10 ** 6, "bilhão": 10 ** 9, "bilhões": 10 ** 9}
_PT_WEEKDAY_RE = re.compile(r"\b(segunda|quarta|quinta|sexta)(?=[\s-]feiras?\b)")     # 星期幾不是序數


def _pt_lex(w: str) -> Optional[Token]:
    if w in _PT_U:
        return ("z" if w == "zero" else "u", _PT_U[w])
    if w in _PT_TEEN:
        return ("teen", _PT_TEEN[w])
    if w in _PT_TENS:
        return ("tens", _PT_TENS[w])
    if w in _PT_H:
        return ("cien" if w == "cem" else "h", _PT_H[w])
    if w == "mil":
        return ("mil", 1000)
    if w in ("milhão", "milhões"):
        return ("mill", 10 ** 6)
    if w in _PT_ORD:
        return ("ord", _PT_ORD[w])
    return ("y", 0) if w == "e" else None


def _pt_parse(toks: List[Token]) -> List[str]:
    """西文解析器只認「十位 y 個位」；葡文百位、千、百萬後面也用 e (cento e vinte、mil e quinhentos) → 那些 e 先拿掉。"""
    keep: List[Token] = []
    for i, tok in enumerate(toks):
        nxt = toks[i + 1][0] if i + 1 < len(toks) else ""
        if tok[0] == "y" and keep and nxt in ("u", "teen", "tens", "h", "cien") and (
                keep[-1][0] in ("mil", "mill") or (keep[-1][0] == "h" and nxt in ("u", "teen", "tens"))):
            continue
        keep.append(tok)
    return ["e" if w == "y" else w for w in _es_parse(keep)]


def pt_num_norm(text: str, required: bool = False) -> str:
    """vinte e dois／22、cento e vinte／120、dois mil e quinhentos／2500、2,5 milhões／2500000、6 %／seis por cento → 6 porcento。"""
    t = _PT_WEEKDAY_RE.sub(lambda m: _split(m.group(1)), unicodedata.normalize("NFKC", text or "").lower())
    t = re.sub(r"\b(\d+)\.?(?:o|a|os|as)\b", r"\1", t)                 # 1º、2.ª (NFKC 後是 1o、2.a)
    return _norm(t, required, _pt_lex, _pt_parse, _PT_MULT, r"por\s*cento", "porcento", ("um", "uma"), tuple(_PT_ORD), ("e",)).replace("\ue004", "")


# ---------------------------------------------------------------- 義、德文：0～999999 黏成一個詞，查表 (0～999)＋千位拆開
def _it_table() -> Dict[str, int]:
    u = ["", "uno", "due", "tre", "quattro", "cinque", "sei", "sette", "otto", "nove", "dieci", "undici", "dodici", "tredici", "quattordici",
         "quindici", "sedici", "diciassette", "diciotto", "diciannove"]
    tens = {2: "venti", 3: "trenta", 4: "quaranta", 5: "cinquanta", 6: "sessanta", 7: "settanta", 8: "ottanta", 9: "novanta"}
    low = {w: i for i, w in enumerate(u) if w}
    for d, w in tens.items():
        low[w] = d * 10
        for i in range(1, 10):
            low[(w[:-1] if i in (1, 8) else w) + u[i]] = d * 10 + i         # ventuno、ventotto 省母音
        low[w + "tré"] = d * 10 + 3
        low[w[:-1] + "un"] = d * 10 + 1                                    # ventun giorni
    out = dict(low)
    for h in range(1, 10):
        base = ("" if h == 1 else u[h]) + "cento"
        out[base] = h * 100
        for w, v in low.items():
            out[base + w] = h * 100 + v
            if w.startswith(("ott", "uno", "un")):
                out[base[:-1] + w] = h * 100 + v                           # centottanta、centuno
    return out


def _de_table() -> Dict[str, int]:
    u = ["", "ein", "zwei", "drei", "vier", "fünf", "sechs", "sieben", "acht", "neun", "zehn", "elf", "zwölf", "dreizehn", "vierzehn", "fünfzehn",
         "sechzehn", "siebzehn", "achtzehn", "neunzehn"]
    tens = {2: "zwanzig", 3: "dreißig", 4: "vierzig", 5: "fünfzig", 6: "sechzig", 7: "siebzig", 8: "achtzig", 9: "neunzig"}
    low = {w: i for i, w in enumerate(u) if w}
    low["eins"] = 1
    low["zwo"] = 2
    for d, w in tens.items():
        low[w] = d * 10
        for i in range(1, 10):
            low[u[i] + "und" + w] = d * 10 + i
    out = dict(low)
    for h in list(range(1, 10)) + list(range(11, 20)):                     # neunzehnhundertachtzig＝1980
        for base in ([u[h] + "hundert"] + (["hundert"] if h == 1 else [])):
            out[base] = h * 100
            for w, v in low.items():
                out[base + w] = out[base + "und" + w] = h * 100 + v
    return {**out, **{w.replace("ß", "ss"): v for w, v in out.items()}}


_IT, _DE = _it_table(), _de_table()
_IT_ORD = {w + e: v for w, v in (("prim", 1), ("second", 2), ("terz", 3), ("quart", 4), ("quint", 5), ("sest", 6), ("settim", 7), ("ottav", 8),
                                 ("non", 9), ("decim", 10)) for e in ("o", "a", "i", "e")}
_IT_ORD.pop("none", None)
_DE_ORD_STEM = {1: "erst", 3: "dritt", 7: "siebt", 8: "acht"}
_DE_ORD = {stem + e: v for w, v in _DE.items() if 0 < v <= 100 and w not in ("eins", "zwo")
           for stem in [_DE_ORD_STEM.get(v, w + ("t" if v < 20 else "st"))] for e in ("e", "en", "er", "es", "em")}
_IT_MULT = {"mila": 1000, "milione": 10 ** 6, "milioni": 10 ** 6, "miliardo": 10 ** 9, "miliardi": 10 ** 9}
_DE_MULT = {"tausend": 1000, "million": 10 ** 6, "millionen": 10 ** 6, "milliarde": 10 ** 9, "milliarden": 10 ** 9}
_DE_ARTICLES = ("ein", "eine", "einen", "einem", "einer", "eines")
# 「Acht geben」(注意)、「außer Acht lassen」(忽略) 的 acht 不是 8；後面接名詞 (geben Sie acht Personen…) 才是數字
_DE_ACHT_RE = re.compile(r"\b((?:au(?:ß|ss)er|gib|gibt|gebt|geben\s+sie)\s+)(acht)\b(?!\s+(?!auf\b|dass\b|gelassen\b|lassen\b|zu\b)\w)", re.I)


def _thousands(w: str, table: Dict[str, int], seps: Tuple[str, ...], bare: str, link: str = "") -> Optional[int]:
    """整個詞的值：table 裡的、或「<0～999>mila／tausend<0～999>」；bare 是單獨的一千 (mille、tausend)。"""
    if w in table:
        return table[w]
    for sep in seps:
        a, hit, b = w.partition(sep)
        if not hit or (not a and sep != bare) or (a and sep == "mille"):
            continue
        b = b[len(link):] if link and b.startswith(link) and b[len(link):] in table else b
        hi, lo = (table.get(a) if a else 1), (table.get(b) if b else 0)
        if hi is not None and lo is not None and hi < 1000:
            return hi * 1000 + lo
    return None


def _it_lex(w: str) -> Optional[Token]:
    if w in ("zero", "un", "una"):
        return ("num", 0 if w == "zero" else 1)
    if w in _IT_ORD:
        return ("ord", _IT_ORD[w])
    if w in _IT_MULT and w != "mila":
        return ("mult", _IT_MULT[w])
    v = _thousands(w, _IT, ("mila", "mille"), "mille")
    return None if v is None else ("num", v)


def _de_lex(w: str) -> Optional[Token]:
    if w == "null" or w in _DE_ARTICLES:
        return ("num", 0 if w == "null" else 1)
    if w in _DE_ORD:
        return ("ord", _DE_ORD[w])
    if w in _DE_MULT and w != "tausend":
        return ("mult", _DE_MULT[w])
    v = _thousands(w, _DE, ("tausend",), "tausend", "und")
    return None if v is None else ("num", v)


def _compound_parse(toks: List[Token]) -> List[str]:
    """「due milioni trecentomila」→ 2300000；「duemila trecento」分開寫也接起來 (後一個數補得進前一個數的零)。沒有數字的 mult 詞當 1 倍。"""
    out: List[int] = []
    i = 0
    open_unit = 0            # 前一個數可以再接多小的數 (0＝不能接)
    while i < len(toks):
        kind, v = toks[i]
        if kind == "num" and i + 1 < len(toks) and toks[i + 1][0] == "mult":
            kind, v, i = "big", v * toks[i + 1][1], i + 1
        if kind in ("num", "mult", "big") and out and 0 < v < open_unit:
            out[-1] += v
        else:
            out.append(v)
        size = 10 ** 6 if kind in ("mult", "big") else 1000 if v and v % 1000 == 0 else 100 if v and v % 100 == 0 else 0
        open_unit = 0 if kind == "ord" else size
        i += 1
    return [str(v) for v in out]


def it_num_norm(text: str, required: bool = False) -> str:
    """ventidue／22、centoventi／120、duemilacinquecento／2500、due milioni／2000000、6 %／sei per cento／percento → 6 percento。"""
    t = re.sub(r"\b(\d+)\.?(?:o|a)\b", r"\1", unicodedata.normalize("NFKC", text or ""))      # 1º、2ª
    if required:      # sei 也是「你是」(Tu sei pronto?)：單獨出現不要求譯文有 6 (同法文 neuf)，後面接百分比才算
        t = re.sub(r"\bsei(?=\s+per\s*cento\b|\s*%)", "6", t, flags=re.I)
    return _norm(t, required, _it_lex, _compound_parse, _IT_MULT, r"per\s*cento", "percento", ("un", "uno", "una", "sei"), tuple(_IT_ORD))


def de_num_norm(text: str, required: bool = False) -> str:
    """zweiundzwanzig／22、einhundertzwanzig／120、zweitausendfünfhundert／2500、zwei Millionen／2000000、zweiten／2.、6 %／sechs Prozent → 6 prozent。"""
    t = _DE_ACHT_RE.sub(lambda m: m.group(1) + _split(m.group(2)), unicodedata.normalize("NFKC", text or ""))
    return _norm(t, required, _de_lex, _compound_parse, _DE_MULT, r"prozent", "prozent", _DE_ARTICLES, tuple(_DE_ORD)).replace("\ue004", "")
