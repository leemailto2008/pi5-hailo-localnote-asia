#!/usr/bin/env python3
"""P182：阿拉伯文數字正規化 (scoring.lang_num_norm("ar") ＝ ar_wer_norm) 在 Whisper 實際輸出上的抽查。

usage: python3 tools/e2e/ar_numnorm_audit.py <runs 目錄> [--fixture meeting_ar_short.json] [--out 明細目錄] [--candidate] [--ps PS行檔]
輸入：<收音>_<測資>_<擾動>_<切法>.json，raws 用空白接起來＝辨識稿；JSON 裡的 cer_num／wer 不用，一律重算。
每份檔案三種量法 (另加一個對照)：
  cer_num   scoring.cer_num(ref, hyp, lang="ar")。注意：ar 不在 CER_NUM_LANGS，cer_num 不經 lang_num_norm，數字詞和數字寫法不同照算錯字。
  raw_wer   原始 WER＝stage_cer.wer_num(ref, hyp, spaced=True, numnorm=False, lang="ar")：NFKC＋小寫＋取單字 (正規表示式 [^\\W_]+)，
            不做任何阿拉伯文正規化；母音符號 (Mn) 不算 \\w，所以「حسنًا」會被切成「حسن」「ا」。
  wer_num   stage_cer.wer_num(ref, hyp, spaced=True, lang="ar")：先過 lang_num_norm("ar") (--candidate 時換候選修正)。
  text_wer  (對照) 只做 ar_text_norm (書寫變體)、不做數字：把「書寫變體」和「數字」兩件事拆開。
被改的片段：t1＝ar_text_norm(x)，t2＝ar_num_norm(t1)；t1、t2 逐詞 (空白分) 比對，不同處就是數字正規化改的 (ar_wer_norm 前後還各有一次
ar_text_norm，只做書寫變體)。書寫變體 (c)＝原文逐詞和 ar_text_norm 後不同的詞，只計次數。
分類：a 數字詞→數字；b 東阿拉伯／波斯數字→0-9；e 百分比寫法 (6%→6 بالمئة)；d 其他 (疑似錯換／詞形改寫)；c 書寫變體。
"""
import argparse
import collections
import difflib
import json
import os
import re
import sys
import unicodedata

LANG = "ar"
RUN_RE = re.compile(r"^(?P<name>.+)_(?P<pert>orig|vol097|vol101|dly1|dly3)_(?P<arm>[A-Z])$")
TOKEN_RE = r"[^\W_]+(?:'[^\W_]+)*"           # 同 stage_cer.words 的 spaced 路徑
DIGIT_CH = re.compile(r"[٠-٩۰-۹]")
ASCII_DIGIT = re.compile(r"[0-9]")
PUNCT = ".,:;!?\"'()،؛؟"
PREFIXES = ("وبال", "وال", "بال", "فال", "لل", "ال", "ول", "وب", "وف", "و", "ف", "ب", "ل", "ك")   # 黏著前綴，長的先試


def setup_path():
    here = os.path.dirname(os.path.abspath(__file__))
    for p in (here, os.path.join(here, "..", "..", "code_dispatcher")):
        p = os.path.abspath(p)
        if os.path.isdir(p) and p not in sys.path:
            sys.path.insert(0, p)


setup_path()
import scoring  # noqa: E402


# ---------------------------------------------------------------- 載入
def parse_name(stem):
    """'bt_ar_short_1_dly1_A' → ('bt_ar_short_1', 'dly1', 'A')；不符回 None。"""
    m = RUN_RE.match(stem)
    return (m.group("name"), m.group("pert"), m.group("arm")) if m else None


def source_of(name):
    """收音：bt_／usb_／其他＝數位原檔。"""
    return "bt" if name.startswith("bt_") else "usb" if name.startswith("usb_") else "digital"


def load_runs(path):
    """[{file, name, pert, arm, hyp, src}] (依檔名排序)；檔名不符的略過，印到 stderr。"""
    out = []
    for fn in sorted(os.listdir(path)):
        if not fn.endswith(".json"):
            continue
        p = parse_name(fn[:-5])
        if p is None:
            print(f"略過 (檔名不符): {fn}", file=sys.stderr)
            continue
        with open(os.path.join(path, fn), encoding="utf-8") as f:
            d = json.load(f)
        out.append({"file": fn, "name": p[0], "pert": p[1], "arm": p[2], "src": source_of(p[0]),
                    "hyp": " ".join(d.get("raws", []))})
    return out


def ref_text(fixture_path):
    with open(fixture_path, encoding="utf-8") as f:
        fx = json.load(f)
    return " ".join((l.get("text", "") if isinstance(l, dict) else l[1]) for l in fx["lines"])      # 有空格的語系用空格接 (同 P181)


# ---------------------------------------------------------------- 正規化
def current_norm(text):
    return scoring.lang_num_norm(LANG)(text)


def text_only_norm(text):
    return scoring.ar_text_norm(text)


def tokens(text, norm=None):
    """同 stage_cer.words 的 spaced 路徑：norm 有給就先過 norm，沒給＝NFKC＋小寫。"""
    t = norm(text) if norm else unicodedata.normalize("NFKC", text or "").lower()
    return re.findall(TOKEN_RE, t)


def wer_of(rt, ht):
    from rapidfuzz.distance import Levenshtein
    return round(Levenshtein.distance(rt, ht) / max(1, len(rt)), 4)


def metrics(ref, hyp, norm):
    """四個量；norm＝wer_num 用的正規化函式 (現行或候選)。"""
    return {"cer_num": scoring.cer_num(ref, hyp, lang=LANG),
            "raw_wer": wer_of(tokens(ref), tokens(hyp)),
            "wer_num": wer_of(tokens(ref, norm), tokens(hyp, norm)),
            "text_wer": wer_of(tokens(ref, text_only_norm), tokens(hyp, text_only_norm))}


# ---------------------------------------------------------------- 被改的片段
def lexicon():
    """數字詞表 (已過 ar_text_norm，和 t1 同寫法)。"""
    return {scoring.ar_text_norm(w) for w in scoring._AR_WORDS}


def strip_punct(w):
    return w.strip(PUNCT)


def classify(before, after):
    """被改的片段 (詞 list) 的類別：a b e d。"""
    b = " ".join(before)
    if DIGIT_CH.search(b) or "۰" in b:
        return "b"
    if "%" in b or "٪" in b or re.search(r"بال(?:مئه|مائه)", b):
        return "e"
    lex = lexicon()
    toks = [strip_punct(w) for w in before]
    ok = bool(toks) and all(t in lex or (t.startswith("و") and t[1:] in lex) or t == "و" or t in ("مئه", "مائه") for t in toks)
    if ok and ASCII_DIGIT.search(" ".join(after)):
        return "a"
    return "d"


def changed_segments(text, ctx=3):
    """[{cls, before, after, left, right}]：t1→ar_num_norm(t1) 逐詞比對不同的地方 (各帶前後 ctx 個詞)。"""
    t1 = scoring.ar_text_norm(text)
    t2 = scoring.ar_num_norm(t1)
    a, b = t1.split(), t2.split()
    out = []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if op == "equal":
            continue
        before, after = a[i1:i2], b[j1:j2]
        out.append({"cls": classify(before, after), "before": " ".join(before), "after": " ".join(after),
                    "left": " ".join(a[max(0, i1 - ctx):i1]), "right": " ".join(a[i2:i2 + ctx])})
    return out


def variant_changes(text):
    """(c) 書寫變體：原文逐詞 (NFKC 後空白分) 和 ar_text_norm 後不同的詞；回傳 Counter[(原詞, 改後)]。"""
    c = collections.Counter()
    for w in unicodedata.normalize("NFKC", text or "").split():
        n = scoring.ar_text_norm(w)
        if n != w.lower():
            c[(w, n)] += 1
    return c


# ---------------------------------------------------------------- 漏換／錯換偵測
def prefix_leaks(text, ctx=3):
    """黏著前綴＋數字詞、整個詞沒被換掉：回傳 [{word, prefix, rest, context}]。
    只看 ar_wer_norm 之後還留著的詞 (所以百分比的 بالمئه 不算)；「ال」「ب」…拆掉後剩下的是數字詞才算。"""
    lex = lexicon() - {"احد", "احدى", "اثنا", "اثني", "اثنتا", "اثنتي"}
    n = scoring.ar_wer_norm(text).split()
    out = []
    for i, w in enumerate(n):
        w0 = strip_punct(w)
        if w0 in lex or w0.endswith("بالمئه") or w0.endswith("بالمائه"):
            continue
        for p in PREFIXES:
            if w0.startswith(p) and w0[len(p):] in lex and len(w0) > len(p) + 1:
                out.append({"word": w0, "prefix": p, "rest": w0[len(p):], "context": " ".join(n[max(0, i - ctx):i + ctx + 1])})
                break
    return out


def digit_glued(text, ctx=3):
    """ar_wer_norm 後還有「字母＋數字」黏在一起的詞 (例 ال15)：數字認不得前綴。"""
    n = scoring.ar_wer_norm(text).split()
    return [{"word": strip_punct(w), "context": " ".join(n[max(0, i - ctx):i + ctx + 1])} for i, w in enumerate(n)
            if re.search(r"[^\W\d_]", strip_punct(w)) and ASCII_DIGIT.search(strip_punct(w))]


def ordinal_teens(text, ctx=3):
    """序數十幾／幾十幾 (الخامس عشر、الثامن والعشرين)：現行只把 عشر 換成 10 (或整組不換)；回傳 [{context}]。"""
    t1 = scoring.ar_text_norm(text)
    out = []
    for rx in (_ORD_TEEN, _ORD_TENS):
        for m in rx.finditer(t1):
            out.append({"context": " ".join(t1[:m.start()].split()[-ctx:] + t1[m.start():m.end()].split() + t1[m.end():].split()[:ctx])})
    return out


# ---------------------------------------------------------------- 詞對統計
def error_pairs(rt, ht):
    """Levenshtein 對齊後每個錯的 (參考詞串 → 辨識詞串)，Counter。"""
    from rapidfuzz.distance import Levenshtein
    c = collections.Counter()
    for op in Levenshtein.opcodes(rt, ht):
        if op.tag == "equal":
            continue
        c[(" ".join(rt[op.src_start:op.src_end]) or "∅", " ".join(ht[op.dest_start:op.dest_end]) or "∅")] += 1
    return c


def collapse(pair):
    """詞對的比較鍵：數字詞或阿拉伯數字都換成 #，所以「عشر→عصر」和「10→عصر」算同一個錯 (只是寫法不同，不算消掉或新增)。"""
    lex = lexicon()

    def tok(w):
        w2 = w[1:] if w.startswith("و") and len(w) > 1 else w
        return "#" if (w2.isdigit() or w2 in lex) else w
    return tuple(" ".join(tok(w) for w in side.split()) for side in pair)


def pair_diff(ref, hyp, norm, base="raw"):
    """基準 (base＝raw：原始 WER；text：只做書寫變體) 的錯 vs wer_num 的錯：回傳 (消掉的 Counter, 新增的 Counter)。
    消掉＝基準有、正規化後沒有；新增＝正規化後才有；比較用 collapse 後的鍵，顯示用正規化後那邊的詞。"""
    base_norm = None if base == "raw" else text_only_norm
    e0 = error_pairs(tokens(ref, base_norm), tokens(hyp, base_norm))
    e1 = error_pairs(tokens(ref, norm), tokens(hyp, norm))
    k0 = collections.Counter()
    k1 = collections.Counter()
    show0, show1 = {}, {}
    for pr, n in e0.items():
        k0[collapse(pr)] += n
        show0.setdefault(collapse(pr), pr)
    for pr, n in e1.items():
        k1[collapse(pr)] += n
        show1.setdefault(collapse(pr), pr)
    gone, new = k0 - k1, k1 - k0
    return (collections.Counter({show0[k]: n for k, n in gone.items()}),
            collections.Counter({show1[k]: n for k, n in new.items()}))


# ---------------------------------------------------------------- 合成 PS 行、勝負
def ps_line(name, pert, arm, cer, wer):
    return f"PS {name} {pert} {arm} RESLICE lang={LANG} S0 cer_num {cer} wer {wer}"


def wins(rows, key, left="A", right="C", names=None):
    """同一測資、同一擾動的 A vs C：回傳 (左勝, 右勝, 平手, 場數)；值小者勝。"""
    by = {(r["name"], r["pert"], r["arm"]): r["m"][key] for r in rows if names is None or r["name"] in names}
    lw = rw = tie = 0
    for (n, p, a), v in sorted(by.items()):
        if a != left or (n, p, right) not in by:
            continue
        o = by[(n, p, right)]
        if abs(v - o) < 1e-9:
            tie += 1
        elif v < o:
            lw += 1
        else:
            rw += 1
    return lw, rw, tie, lw + rw + tie


# ---------------------------------------------------------------- 候選修正
# 資料裡的明確錯：序數十幾／幾十幾 (「الخامس عشر」15 號、「الثامن والعشرين」28 號) 現行只把 عشر 換成 10 →「الخامس 10」(值錯、也對不上參考稿的「15」)。
# 候選：序數＋عشر(ة) 整組換成 11–19；序數＋و＋ال(عشرين／ثلاثين) 換成 21–29、31–39。P182b 起同一套已收進 scoring.ar_wer_norm，所以現行版和候選版對序數結果相同；--candidate 保留 (序數那一步冪等，套兩次一樣)。
_ORD_UNITS = {"حادي": 1, "ثاني": 2, "ثالث": 3, "رابع": 4, "خامس": 5, "سادس": 6, "سابع": 7, "ثامن": 8, "تاسع": 9}
_ORD_RE = "|".join(_ORD_UNITS)
_L = r"(?<![^\W\d_])"
_R = r"(?![^\W\d_])"
_ORD_TEEN = re.compile(_L + r"ال(" + _ORD_RE + r")ه?\s+عشر(?:ه)?" + _R)
_ORD_TENS = re.compile(_L + r"ال(" + _ORD_RE + r")ه?\s+و\s*ال(عشرين|ثلاثين)" + _R)


def ordinal_to_digits(t1):
    """t1＝ar_text_norm 之後的字串 (ة 已是 ه、alef 已統一)。"""
    t = _ORD_TEEN.sub(lambda m: str(10 + _ORD_UNITS[m.group(1)]), t1)
    return _ORD_TENS.sub(lambda m: str((2 if m.group(2) == "عشرين" else 3) * 10 + _ORD_UNITS[m.group(1)]), t)


def candidate_norm(text):
    """ar_wer_norm 前面多一步序數 (ordinal_to_digits)，其餘同現行。"""
    t1 = scoring.ar_text_norm(text)
    return scoring.ar_text_norm(scoring.ar_num_norm(ordinal_to_digits(t1)))


# 合成的詞形探針 (不是 Whisper 輸出)：陰陽性、格位、黏著前綴、百分比，看現行 lang_num_norm 換不換。
PROBE = [
    ("數字 陰陽性", ["ثلاث", "ثلاثة", "اربع", "اربعة", "خمس", "خمسة", "ست", "ستة", "سبع", "سبعة", "ثمان", "ثماني", "ثمانية", "تسع", "تسعة", "واحد", "واحدة", "عشر", "عشرة"]),
    ("數字 格位", ["اثنان", "اثنين", "اثنتان", "اثنتين", "اثنا", "اثني", "عشرون", "عشرين", "ثلاثون", "ثلاثين", "مئتان", "مئتين", "الفان", "الفين", "مليونان", "مليونين"]),
    ("組合", ["ثلاثة وعشرين", "ثماني وعشرين", "احد عشر", "اثنا عشر", "اثني عشر", "اثنتا عشرة", "ثلاثة عشر", "مئة وخمسة", "ثلاثمئة", "ثلاث مئة", "الف وخمسمئة", "ثلاثة آلاف"]),
    ("黏著前綴", ["بثلاثة", "لثلاثة", "فثلاثة", "الثلاثة", "بالثلاثين", "والثلاثين", "للخمسة", "وثلاثة", "وعشرين", "بالف", "بمئة"]),
    ("序數", ["الخامس عشر", "الثامن والعشرين", "الحادي عشر", "الثالث", "الاول", "الخامسة عشرة"]),
    ("百分比", ["6%", "٦٪", "ستة بالمئة", "ستة في المئة", "6 في المئة"]),
    ("非數字同形", ["الأحد", "أحد", "ألف باء", "ست الحبايب", "واحد من الناس", "ملايين"]),
]


def probe(norm=current_norm):
    """[(組, 輸入, 輸出, 有沒有被改)]。"""
    out = []
    for g, items in PROBE:
        for w in items:
            o = norm(w)
            out.append((g, w, o, o != scoring.ar_text_norm(w)))
    return out


# ---------------------------------------------------------------- 主程式
def audit(runs, ref, norm):
    rows = []
    for r in runs:
        rows.append(dict(r, m=metrics(ref, r["hyp"], norm)))
    return rows


def summarize_segments(runs, ref):
    """{範圍: {類別: Counter[(before, after)]}}；範圍 all／bt，ref 另算 (只算一次，不乘檔數)。"""
    res = {"all": collections.defaultdict(collections.Counter), "bt": collections.defaultdict(collections.Counter)}
    for r in runs:
        segs = changed_segments(r["hyp"])
        for s in segs:
            res["all"][s["cls"]][(s["before"], s["after"])] += 1
            if r["src"] == "bt":
                res["bt"][s["cls"]][(s["before"], s["after"])] += 1
    return res


def scope_rows(runs, scope):
    return [r for r in runs if scope == "all" or r["src"] == "bt"]


def scope_stats(runs, scope):
    """一個範圍 (all／bt) 的次數：被改片段 (依類別)、書寫變體、黏著前綴漏換、數字黏字母、序數十幾。"""
    cls = collections.defaultdict(collections.Counter)
    var, pre, glue, ordn = collections.Counter(), collections.Counter(), collections.Counter(), collections.Counter()
    for r in scope_rows(runs, scope):
        for s in changed_segments(r["hyp"]):
            cls[s["cls"]][(s["before"], s["after"])] += 1
        var += variant_changes(r["hyp"])
        for x in prefix_leaks(r["hyp"]):
            pre[(x["word"], x["context"])] += 1
        for x in digit_glued(r["hyp"]):
            glue[(x["word"], x["context"])] += 1
        for x in ordinal_teens(r["hyp"]):
            ordn[x["context"]] += 1
    return {"cls": cls, "var": var, "pre": pre, "glue": glue, "ord": ordn}


def print_stats(runs, ref):
    print("\n## 被改的片段 (hyp 側；ref 側另列)")
    for seg in changed_segments(ref):
        print(f"- ref [{seg['cls']}] 「{seg['left']}」[{seg['before']} → {seg['after']}]「{seg['right']}」")
    for scope in ("all", "bt"):
        st = scope_stats(runs, scope)
        n = len(scope_rows(runs, scope))
        print(f"\n### {scope} ({n} 份)")
        for c in "abed":
            v = st["cls"].get(c, collections.Counter())
            print(f"- ({c}) {sum(v.values())} 次，{len(v)} 種：" + "；".join(f"{b}→{a}×{k}" for (b, a), k in v.most_common(6)))
        var = st["var"]
        print(f"- (c) 書寫變體 {sum(var.values())} 次，{len(var)} 種：" + "；".join(f"{b}→{a}×{k}" for (b, a), k in var.most_common(5)))
        by = collections.Counter()
        for (w, _), k in st["pre"].items():
            by[w] += k
        print(f"- 黏著前綴漏換 {sum(by.values())} 次：" + "；".join(f"{w}×{k}" for w, k in by.most_common(6)))
        gl = collections.Counter()
        for (w, _), k in st["glue"].items():
            gl[w] += k
        print(f"- 字母黏數字 {sum(gl.values())} 次：" + "；".join(f"{w}×{k}" for w, k in gl.most_common(4)))
        print(f"- 序數十幾／幾十幾 {sum(st['ord'].values())} 次")


def print_pair_stats(runs, ref, norm, base="text", arms="AC"):
    """藍牙每個切法的詞對統計 (合計)：消掉的錯、新增的錯。"""
    print(f"\n## 詞對統計 (藍牙，基準 {base})")
    for arm in arms:
        g, n = collections.Counter(), collections.Counter()
        for r in runs:
            if r["src"] == "bt" and r["arm"] == arm:
                a, b = pair_diff(ref, r["hyp"], norm, base)
                g += a
                n += b
        print(f"- {arm} 消掉 {sum(g.values())}：" + "；".join(f"{x}→{y}×{k}" for (x, y), k in g.most_common(6)))
        print(f"- {arm} 新增 {sum(n.values())}：" + "；".join(f"{x}→{y}×{k}" for (x, y), k in n.most_common(6)))


def fmt(v):
    return "x" if v is None else f"{v:.4f}"


def main(argv=None):
    ap = argparse.ArgumentParser(description="阿拉伯文數字正規化抽查 (P182)")
    ap.add_argument("runs")
    ap.add_argument("--fixture", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "meeting_ar_short.json"))
    ap.add_argument("--out", help="明細輸出目錄 (rows.json、segments.jsonl、pairs.json)")
    ap.add_argument("--candidate", action="store_true", help="用 candidate_norm 取代 lang_num_norm('ar')")
    ap.add_argument("--probe", action="store_true", help="另印合成的詞形探針 (陰陽性、格位、前綴、序數、百分比)")
    ap.add_argument("--ps", help="把合成的 PS 行寫到這個檔 (給 ab_decide)")
    a = ap.parse_args(argv)
    norm = candidate_norm if a.candidate else current_norm
    runs = load_runs(a.runs)
    if not runs:
        print("沒有讀到任何 JSON", file=sys.stderr)
        return 1
    ref = ref_text(a.fixture)
    rows = audit(runs, ref, norm)
    if a.probe:
        for g, w, o, c in probe(norm):
            print(f"probe | {g} | {w} → {o}{'' if c else ' (沒換)'}")
    mode = "候選" if a.candidate else "現行"
    print(f"# P182 ar_numnorm_audit ({mode} 正規化；{len(rows)} 份)")
    print("| 檔案 | cer_num | raw_wer | wer_num | text_wer |\n|---|---|---|---|---|")
    for r in rows:
        m = r["m"]
        print(f"| {r['file'][:-5]} | {fmt(m['cer_num'])} | {fmt(m['raw_wer'])} | {fmt(m['wer_num'])} | {fmt(m['text_wer'])} |")
    bt = {r["name"] for r in rows if r["src"] == "bt"}
    print("\nA vs C (A 勝／C 勝／平手／場數)：")
    for key in ("cer_num", "raw_wer", "wer_num", "text_wer"):
        print(f"- {key}: 藍牙 {wins(rows, key, names=bt)}；全部 {wins(rows, key)}")
    print_stats(runs, ref)
    print_pair_stats(runs, ref, norm, "text")
    print_pair_stats(runs, ref, norm, "raw")
    if a.ps:
        with open(a.ps, "w", encoding="utf-8") as f:
            for r in rows:
                f.write(ps_line(r["name"], r["pert"], r["arm"], fmt(r["m"]["cer_num"]), fmt(r["m"]["wer_num"])) + "\n")
    if a.out:
        os.makedirs(a.out, exist_ok=True)
        with open(os.path.join(a.out, "rows.json"), "w", encoding="utf-8") as f:
            json.dump([{k: v for k, v in r.items() if k != "hyp"} for r in rows], f, ensure_ascii=False, indent=1)
        pairs = {}
        with open(os.path.join(a.out, "segments.jsonl"), "w", encoding="utf-8") as f:
            for r in rows:
                for s in changed_segments(r["hyp"]):
                    f.write(json.dumps(dict(s, file=r["file"], side="hyp"), ensure_ascii=False) + "\n")
                pairs[r["file"]] = {}
                for base in ("raw", "text"):
                    gone, new = pair_diff(ref, r["hyp"], norm, base)
                    pairs[r["file"]][base] = {"gone": [[list(k), v] for k, v in gone.most_common(8)], "new": [[list(k), v] for k, v in new.most_common(8)]}
            for s in changed_segments(ref):
                f.write(json.dumps(dict(s, file="(ref)", side="ref"), ensure_ascii=False) + "\n")
        with open(os.path.join(a.out, "pairs.json"), "w", encoding="utf-8") as f:
            json.dump(pairs, f, ensure_ascii=False, indent=1)
    return 0


if __name__ == "__main__":
    for st in (sys.stdout, sys.stderr):
        if hasattr(st, "reconfigure"):
            st.reconfigure(encoding="utf-8")
    sys.exit(main())
