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


_WORD_RE = re.compile(r"[^\W\d_]+(?:['’-][^\W\d_]+)*")


def _mask_singles(text: str, is_num, singles, always=(), connectors=()):
    """翻譯用 (required=True)：單獨出現、前後都不是數字詞的 singles (冠詞 un／una、satu、和一般字同形的 neuf)，以及 always
    (序數詞) 先換成佔位字元，不讓數字詞正規化換掉；回傳 (換過的文字, 換回來的函式)。佔位字元是私用區字元，不含數字。
    connectors (et、y)：冠詞形的 1 接在它後面時是數字的一部分 (vingt et un、treinta y un)；neuf 這種不看 connectors。"""
    words = list(_WORD_RE.finditer(text))
    keep: dict = {}
    out, last = [], 0
    for k, m in enumerate(words):
        w = m.group(0)
        if w in always:
            hit = True
        elif w in singles:
            prev = words[k - 1].group(0) if k > 0 and not text[words[k - 1].end():m.start()].strip(" ") else None
            nxt = words[k + 1].group(0) if k + 1 < len(words) and not text[m.end():words[k + 1].start()].strip(" ") else None
            prev2 = (words[k - 2].group(0) if k > 1 and prev is not None
                     and not text[words[k - 2].end():words[k - 1].start()].strip(" ") else None)
            in_number = prev is not None and (is_num(prev) or (prev in connectors and w in ("un", "une", "uno", "una", "um", "uma")
                                                                and prev2 is not None and is_num(prev2)))
            hit = not (in_number or (nxt is not None and is_num(nxt)))
        else:
            hit = False
        if hit:
            ph = "\ue000" + chr(0xE100 + len(keep)) + "\ue001"
            keep[ph] = w
            out.append(text[last:m.start()] + ph)
            last = m.end()
    out.append(text[last:])

    def restore(t: str) -> str:
        for ph, w in keep.items():
            t = t.replace(ph, w)
        return t
    return "".join(out), restore


def fr_num_norm(text: str, required: bool = False) -> str:
    """法文 wer_num 用 (P109)：數字寫法統一成阿拉伯數字——deux／2、vingt-deux／22、soixante-dix／70、quatre-vingt-dix-neuf／99、
    deux cent mille／200000、「1 000」「1 000」(千分位空白、點)／1000、1er／2e／2ème／1, 「6 %」「6%」／6 pour cent。
    兩邊做同一套，只算寫法、不算對錯；冠詞 un／une 也會變 1 (兩邊一樣，不影響比對)。小數逗號 (3,5) 不動。"""
    t = unicodedata.normalize("NFKC", text or "").lower().replace("’", "'")
    restore = None
    if required:     # 翻譯用：單獨的 un／une (冠詞)、neuf (新的) 不換；客套話「mille fois merci」「mille mercis」的 mille 不算 1000
        t = re.sub(r"\bmille(?=\s+(?:fois\s+)?merci)", "\ue002", t)
        t, restore = _mask_singles(t, lambda w: w in _FR_UNITS or w in _FR_MULT, ("un", "une", "neuf"), connectors=("et",))
    t = re.sub(r"(?<=\d)[\s.\u202f\u00a0](?=\d{3}\b)", "", t)          # 1 000 000、1.000 → 1000000、1000
    t = re.sub(r"\bpour\s*cent\b|(?<=\d)\s*%", " pourcent", t)       # 「six pour cent」「6%」「6 %」→ 6 pourcent
    t = re.sub(r"\b(\d+)(?:ers?|res?|ères?|e|es|ème|èmes|eme|nde?)\b", r"\1", t)    # 1er、2e、3ème → 數字
    # 「2 millions」「3,5 milliards」→ 2000000、3500000000；「15 cents」→ 1500 (和「quinze cents」一樣；原本變「15 100」，P200)
    t = re.sub(r"\b(\d+)(?:,(\d+))?\s+(mille|millions?|milliards?|cents?)\b",
               lambda m: str(int(Decimal(m.group(1) + "." + (m.group(2) or "0")) * _FR_MULT[m.group(3)])), t)
    t = _FR_NUM_RUN_RE.sub(lambda m: str(_fr_words_to_int(m.group(0))), t)
    t = re.sub(r" {2,}", " ", t).strip()
    return (restore(t) if restore else t).replace("\ue002", "mille")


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


def es_num_norm(text: str, required: bool = False) -> str:
    """西班牙文 wer_num 用 (P153)：數字寫法統一成阿拉伯數字——treinta／30、veintidós (veintidos)／22、treinta y uno／31、
    ciento veinte／120、doscientas／200、dos mil trescientos／2300、un millón／1000000、mil millones／1000000000、
    「1.000」(千分位點)／1000、「2 mil」「3,5 millones」(數字＋mil／millones)、primero／1º／1.º／1er、segunda／2.ª、
    「6 %」「6%」「seis por ciento」／6 porciento。兩邊做同一套，只算寫法、不算對錯；冠詞 un／una 也會變 1 (兩邊一樣)。
    小數逗號 (3,5) 不動；千分位只認點 (空白千分位 1 000 不認：怕把兩個數接起來)。"""
    t = unicodedata.normalize("NFKC", text or "").lower()                # º → o、ª → a
    restore = None
    if required:     # 翻譯用：單獨的 un／una／uno (冠詞、代名詞) 和序數詞 (primero…) 不換；客套話「mil gracias」的 mil 不算 1000
        t = re.sub(r"\bmil(?=\s+gracias\b)", "\ue002", t)
        t, restore = _mask_singles(t, lambda w: _es_lex(w) is not None and _es_lex(w)[0] not in ("ord", "y"), ("un", "una", "uno"),
                                   always=tuple(_ES_ORD), connectors=("y",))
    t = re.sub(r"(?<=\d)\.(?=\d{3}\b)", "", t)                          # 1.000.000 → 1000000
    t = re.sub(r"\b(\d+)\.?(?:o|a|os|as|er|ero|era|ro|ra|do|da|to|ta|vo|va|no|na|mo|ma)\b", r"\1", t)   # 1º、1.º、2.ª、3er → 數字
    t = re.sub(r"\bpor\s*ciento\b|(?<=\d)\s*%", " porciento", t)
    t = _ES_MULT_RE.sub(lambda m: str(int(Decimal(m.group(1) + "." + (m.group(2) or "0")) * (1000 if m.group(3) == "mil" else 10 ** 6))), t)
    t = _num_runs(t, _es_lex, _es_parse)
    t = re.sub(r"(?<=\d)\s*%", " porciento", t)                        # 「seis %」：字換成數字之後才看得到
    return (restore(t) if restore else t).replace("\ue002", "mil")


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


def ms_num_norm(text: str, required: bool = False) -> str:
    """馬來文 wer_num 用 (P153)：數字寫法統一成阿拉伯數字——satu～sembilan (lapan／delapan)、sepuluh／10、sebelas／11、
    dua belas／12、dua puluh dua／22、seratus／100、dua ratus／200、seribu／1000、dua ribu tiga ratus／2300、juta、sejuta；
    「1,000」「1.000」(千分位)／1000、「2.5 juta」、「6%」「6 %」「enam persen」／6 peratus。兩邊做同一套，只算寫法；
    satu 當「一個」用時也變 1 (兩邊一樣)。"""
    t = unicodedata.normalize("NFKC", text or "").lower()
    restore = None
    if required:     # 翻譯用：單獨的 satu (「一個」) 不換 (見檔頭)
        t, restore = _mask_singles(t, lambda w: _ms_lex(w) is not None, ("satu",))
    t = re.sub(r"(?<=\d)[.,](?=\d{3}\b)", "", t)                       # 1,000、1.000 → 1000
    t = re.sub(r"\bpersen\b|(?<=\d)\s*%", " peratus", t)
    t = _MS_MULT_RE.sub(lambda m: str(int(Decimal(m.group(1) + "." + (m.group(2) or "0")) * _MS_MULT[m.group(3)])), t)
    t = _num_runs(t, _ms_lex, _ms_parse)
    t = re.sub(r"(?<=\d)\s*%", " peratus", t)
    return restore(t) if restore else t


# ---------------------------------------------------------------- 日文、韓文 (P156，翻譯的數字保護用)
# 國字／漢字數字和阿拉伯數字混寫的一串 (三十二、二〇二六、1億2千万、3万5千) → 整數。韓文的 천 백 십 만 억 조、漢字數詞
# (일 이 삼…) 先對應成漢字再算。算不出來 (格式不對) 回 None、原樣保留。
_KANJI_DIGIT = {"〇": 0, "零": 0, "一": 1, "二": 2, "兩": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
_KANJI_SMALL = {"十": 10, "百": 100, "千": 1000}
_KANJI_BIG = {"万": 10 ** 4, "萬": 10 ** 4, "億": 10 ** 8, "亿": 10 ** 8, "兆": 10 ** 12}
_FULLWIDTH = str.maketrans("０１２３４５６７８９，．", "0123456789,.")


def mixed_cjk_int(run: str):
    """「三十二」「二〇二六」「1億2千万」「3万5千」「1,000万」「2.5万」→ 數值 (int；有小數時 Decimal)；格式不對回 None。"""
    run = run.translate(_FULLWIDTH).replace(" ", "")
    total, section, cur = Decimal(0), Decimal(0), None
    i = 0
    while i < len(run):
        c = run[i]
        if c.isdigit() or c in _KANJI_DIGIT:
            j = i
            while j < len(run) and (run[j].isdigit() or run[j] in _KANJI_DIGIT or (run[j] in ",." and j + 1 < len(run)
                                                                                 and run[j + 1].isdigit())):
                j += 1
            piece = run[i:j]
            if cur is not None:
                return None
            if any(ch in _KANJI_DIGIT for ch in piece):
                if any(ch.isdigit() or ch in ",." for ch in piece):
                    return None
                cur = Decimal(int("".join(str(_KANJI_DIGIT[ch]) for ch in piece)))     # 二〇二六 → 2026 (逐字唸)
                if len(piece) > 1 and j < len(run) and run[j] in _KANJI_SMALL:
                    return None                                                          # 「二三十」這種不算
            else:
                piece = piece.replace(",", "")
                if piece.count(".") > 1:
                    return None
                cur = Decimal(piece)
            i = j
            continue
        if c in _KANJI_SMALL:
            section += (cur if cur is not None else 1) * _KANJI_SMALL[c]
            cur = None
        elif c in _KANJI_BIG:
            v = section + (cur or 0)
            total += (v if v else 1) * _KANJI_BIG[c]
            section, cur = Decimal(0), None
        else:
            return None
        i += 1
    v = total + section + (cur or 0)
    return int(v) if v == int(v) else v


# 日文：國字數字後面接量詞才算數 (一緒、一番、統一、十分 (足夠) 這些一般用詞不算)；單獨的「一」不算 (一人＝一個人／獨自)
_JA_COUNTERS = "人名台個件回円日月年時分秒割倍社本枚階週歳点位度号軒冊杯匹頭箇ヶカか%％ドル元"
_JA_RUN_RE = re.compile(r"[0-9０-９〇零一二三四五六七八九十百千万萬億兆][0-9０-９,，.．〇零一二三四五六七八九十百千万萬億兆]*")


def ja_num_norm(text: str, required: bool = False) -> str:
    """日文的數字換成阿拉伯數字 (翻譯的數字保護用)。有國字數字、或萬億的一串才換 (純阿拉伯數字照舊)：
    三十二人 → 32人、1億2千万円 → 120000000円、3万円 → 30000円、二〇二六年 → 2026年、二割 → 20%、三割五分 → 35%。
    required=True (原文一定要出現在譯文的數)：後面要接量詞；單獨的「一」、「十分」(足夠) 不換。"""
    t = unicodedata.normalize("NFKC", text or "")

    def repl(m: "re.Match") -> str:
        run = m.group(0).rstrip(",.")
        tail = m.group(0)[len(run):]
        if not re.search(r"[〇零一二三四五六七八九十百千万萬億兆]", run):
            return m.group(0)
        nxt = t[m.end():m.end() + 1]
        if required:
            if run == "一" or nxt not in _JA_COUNTERS or nxt == "":
                return m.group(0)
            if run == "十" and nxt == "分" and t[m.end() + 1:m.end() + 2] != "間":
                return m.group(0)                                     # 十分 (足夠)
        v = mixed_cjk_int(run)
        return m.group(0) if v is None else f"{v}{tail}"
    t = _JA_RUN_RE.sub(repl, t)
    # 比例 (P156b)：「2割」＝20%、「3割5分」＝35% (中文寫「二成」「三成五」或 20%、35%)
    return re.sub(r"(\d+)割(?:(\d)分)?", lambda m: f"{int(m.group(1)) * 10 + int(m.group(2) or 0)}%", t)


# 韓文：阿拉伯數字＋천 백 십 만 억 조 (3만、5천만、1억 2천만)；漢字數詞 (삼십이) 和固有數詞 (서른두) 後面接量詞才算
_KO_SINO = {"일": "一", "이": "二", "삼": "三", "사": "四", "오": "五", "육": "六", "칠": "七", "팔": "八", "구": "九",
            "십": "十", "백": "百", "천": "千", "만": "万", "억": "億", "조": "兆"}
_KO_COUNTERS = r"(?:명|개|대|원|일|월|년|시간|시|분|초|번|회|퍼센트|%|층|살|주|권|장|건|달|가지|군데|마리|잔|곳|분기|배)"
_KO_DIGIT_SCALE_RE = re.compile(r"(?<![\d.,])\d[\d,.]*(?:\s?[천백십]?\s?[만억조]?\s?\d[\d,.]*)*\s?(?:[천백십]\s?)?(?:[만억조])?(?![가-힣])")
_KO_SINO_RE = re.compile(r"(?<![가-힣])[일이삼사오육칠팔구십백천만억]{2,}(?=\s?" + _KO_COUNTERS + ")")
_KO_TENS = {"열": 10, "스물": 20, "스무": 20, "서른": 30, "마흔": 40, "쉰": 50, "예순": 60, "일흔": 70, "여든": 80, "아흔": 90}
_KO_ONES = {"하나": 1, "한": 1, "둘": 2, "두": 2, "셋": 3, "세": 3, "넷": 4, "네": 4, "다섯": 5, "여섯": 6, "일곱": 7, "여덟": 8, "아홉": 9}
_KO_NATIVE_RE = re.compile(r"(?<![가-힣])(" + "|".join(sorted(_KO_TENS, key=len, reverse=True)) + r")?("
                           + "|".join(sorted(_KO_ONES, key=len, reverse=True)) + r")?(?=\s?" + _KO_COUNTERS + ")")


def ko_num_norm(text: str, required: bool = False) -> str:
    """韓文的數字換成阿拉伯數字 (翻譯的數字保護用)：3만 → 30000、5천만 → 50000000、1억 2천만 → 120000000、
    삼십이 명 → 32 명、서른두 명 → 32 명；月份、日期 3월 15일 → 3月 15日 (和中文一樣，「N月」的 N 不算數量)。
    required=True：值是 1 的固有數詞 (한 명＝一個人) 不換。漢字數詞、固有數詞都要後面接量詞才換 (이＝這、세＝世…)。"""
    t = unicodedata.normalize("NFKC", text or "")

    def digit_scale(m: "re.Match") -> str:
        run = m.group(0)
        if not re.search(r"[천백십만억조]", run):
            return run
        v = mixed_cjk_int("".join(_KO_SINO.get(ch, ch) for ch in run.replace(" ", "")))
        return run if v is None else str(v)
    t = _KO_DIGIT_SCALE_RE.sub(digit_scale, t)

    def sino(m: "re.Match") -> str:
        run = m.group(0)
        if not re.search(r"[십백천만억]", run):
            return run
        v = mixed_cjk_int("".join(_KO_SINO[ch] for ch in run))
        return run if v is None else str(v)
    t = _KO_SINO_RE.sub(sino, t)

    def native(m: "re.Match") -> str:
        tens, ones = m.group(1), m.group(2)
        if not tens and not ones:
            return m.group(0)
        v = _KO_TENS.get(tens or "", 0) + _KO_ONES.get(ones or "", 0)
        if required and v == 1:
            return m.group(0)
        return str(v)
    t = _KO_NATIVE_RE.sub(native, t)
    t = re.sub(r"(\d+)\s?월", r"\1月", t)
    return re.sub(r"(\d+)\s?일", r"\1日", t)                  # 數字＋일 是日期 (15일에、1일까지)
