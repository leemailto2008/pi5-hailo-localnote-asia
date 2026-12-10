# -*- coding: utf-8 -*-
"""num_words.py：法、西、馬來文的「數字寫成字 → 阿拉伯數字」(P156 從 tools/e2e/scoring.py 搬過來，兩邊共用同一份)。
- 評分 (tools/e2e/scoring.py 的 fr／es／ms_num_norm，P109／P153)：只統一數字的寫法，數字本身錯了照算。
- 翻譯的數字保護 (transcript_translate，P156)：外語原文的數字詞也算原文的數 (譯文要有、不算多編)。
  翻譯那邊用 required=True：冠詞 un／une／una／uno／satu (單獨的 1)、序數詞 (primero…)、和一般字同形的 neuf (新的) 不換，
  不要求譯文出現這些數 (譯對的「一個」「第一」「新」不會被擋)。
純函式，只用標準函式庫；產品程式 (code_dispatcher) 和 tools/e2e 都可以 import。
"""
import re
import unicodedata
from decimal import Decimal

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
