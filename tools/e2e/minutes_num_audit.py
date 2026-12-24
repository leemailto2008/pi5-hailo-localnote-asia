#!/usr/bin/env python3
"""紀要裡出現、逐字稿沒有的數字 (12-14；原本 .cc_scratch/verify/minutes_num_audit.py)。

usage: python3 tools/e2e/minutes_num_audit.py <根目錄…> [--fixtures tools/e2e/fixtures] [--json out.json] [--strict]
找根目錄下的 e2e_*.json (tools/e2e/e2e.py 寫的：頂層 summary／summary_raw 與 transcript)；找檔用 punct_audit.find_files
(略過 audit_common.SKIP_DIRS 的目錄)。語系直接呼叫 punct_audit.detect_lang，規則全照它 (metrics.asr_language → fixture 檔的 lang 欄
(P214：傳 --fixtures 的 audit_common.Fixtures) ／fixture 名稱 (meeting_<N>min → zh) → 檔名 (含 e2e_<N>min.json → zh) → 目錄已知樣式)；
猜不到 (unknown) 照中文統一數字，但表上記 unknown；metrics.asr_language 明寫了不認得的語系 (de、id…，來源 metrics?<值>>none)
又猜不到時跳過 (auto-detect 這類正規化後是 auto 的不算；P214：P211 後這種檔原本會被當中文算)。
P214 (照 subclaude 兩份交叉審的清單自審)：
  讀檔 utf-8-sig (容許 BOM)；根目錄參數含 * ? [ 而且不存在時自己 glob 展開，不存在／不是目錄寫 stderr (punct_audit.usable_roots)；
  沒有可用的根目錄或 0 份 e2e_*.json 時 stderr 寫原因，加 --strict 結束碼 2 (沒加照舊 0；--strict 不看「逐字稿沒有的數字」，
  真實資料本來就有少數，見最後一行)。根目錄重疊或 symlink 指到同一個檔照 realpath 只算一次 (不再算成「重複」跳過)。
  --json 多 files (每份計入的檔：path、file、lang、lang_source、numbers、missing) 和 skipped_reasons；skipped 仍是總數。
兩邊做同一套數字統一：逐字稿先用 scoring.lang_num_norm(語系) 把外語數字詞換成阿拉伯數字 (de／id 等沒有的語系跳過)，
再逐段 (標點切開，num_norm 會拿掉標點、把相鄰數字黏在一起) 做 num_norm (國字、萬／億)；紀要先 en_num_norm (million／billion) 再同樣逐段 num_norm。
紀要的數字不在逐字稿數字集合裡就算一個 (四位數年份 20xx 不算，紀要常補年份)。
12-04 稽核只做中文；12-14 PC 已存 191 場：zh 3/2117、en 2/175、ms 0/36、es 0/50；fr、ja、ar 剩下的多是範圍寫法與舊版紀要。
"""
import argparse
import collections
import json
import os
import re
import sys
from decimal import Decimal

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
for _p in (HERE, os.path.join(REPO, "code_dispatcher")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import audit_common  # noqa: E402
import punct_audit  # noqa: E402
import scoring  # noqa: E402

NUM = re.compile(r"(?<![\d.])\d+(?:\.\d+)?(?![\d.])")
NORM_LANGS = ("ja", "ko", "yue", "en", "fr", "es", "ms", "ar", "pt", "it", "de")      # 12-24 加葡、義、德文
# 範圍符號 –—~〜～ 也切 (12-20：英文紀要「250–300M」原本黏成 250300M＝250300000000，.228 法文 7 場這樣列出)
_SPLIT = re.compile(r"[，。、,\s/:：；;!?！？()（）\-–—~〜～]+")
# 紀要 markdown 第一行是程式產生的標題 (meeting_minutes 組的「# 會議紀要 · 12-07 08:40 · 629 秒」)：日期、時間、秒數不是紀要內容，比對前拿掉
# (12-19 .228 en_long 那場因此列出 07／08／40／629)
_HEADER = re.compile(r"\A\s*#\s*(?:會議紀要|議事録|Meeting Minutes)\s*·[^\n]*(?:\n|\Z)")
# 「$800k」「80K」換成千 (12-20：英文紀要常寫 $800k、逐字稿是 $800,000 → 原本列出 800、500；兩邊都換，寫法一致)
# 「200M」(大寫 M＝百萬) 也換 (12-20：法文會議的英文紀要「200M in June」，逐字稿「200 millions」)
_K = re.compile(r"(?<![\d.,])(\d+(?:\.\d+)?)\s?([kKM])(?![A-Za-z])")


def expand_k(text: str) -> str:
    def rep(m: "re.Match") -> str:
        v = Decimal(m.group(1)) * (1000000 if m.group(2) == "M" else 1000)
        return str(int(v)) if v == v.to_integral_value() else format(v.normalize(), "f")
    return _K.sub(rep, text)


# 12-20：(1) 千分位逗號後面接中文字 (「1,500臺」) 時 scoring 的 \b 不成立 (臺 也算字)，逗號沒拿掉、切成 1 和 500；
# (2) 逐字稿常寫「200 萬元」「30 萬」(數字和萬中間有空白)，_SPLIT 依空白切開後只剩 200、30，紀要寫「30萬」(300000) 就被列出。
# 兩邊都先統一 (只在稽核裡做，不改 scoring 的評分)。
_THOUSANDS = re.compile(r"(?<=\d)[,，](?=\d{3}(?!\d))")
_UNIT_GAP = re.compile(r"(?<=\d)[ \t\u00a0\u3000]+(?=[萬万億亿千百])")


# (3)「5萬3135」(萬後面直接接阿拉伯數字) scoring 換成 500003135；先算成 53135 (12-20 .228 日文會議的中文紀要 2 場)
_WAN_DIGITS = re.compile(r"(?<![\d.])(\d+)[萬万](\d{1,4})(?![\d.萬万億亿千百])")


def prenorm(text: str) -> str:
    t = _UNIT_GAP.sub("", _THOUSANDS.sub("", text))
    return _WAN_DIGITS.sub(lambda m: str(int(m.group(1)) * 10000 + int(m.group(2))), t)


# (4) 逐字稿寫月份名稱、紀要寫數字 (12-20：阿拉伯文會議的中文紀要「9月2日」，逐字稿是「الثاني من سبتمبر」→ 9 被列成多編；
# .228 ar 36 場 21 個裡大多是月份)。逐字稿出現的月份名稱，把月份數字算進逐字稿那邊。只收整個字的月份名稱；
# 英文不收 (May／March 也是一般字，會把真的多編的 5、3 蓋掉；英文會議出英文紀要，月份照寫名稱)。
_MONTHS = {
    "ar": ["يناير", "فبراير", "مارس", "أبريل|ابريل|إبريل", "مايو", "يونيو|يونيه", "يوليو|يوليه", "أغسطس|اغسطس",
           "سبتمبر", "أكتوبر|اكتوبر", "نوفمبر", "ديسمبر"],
    "es": ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre|setiembre", "octubre",
           "noviembre", "diciembre"],
    "fr": ["janvier", "février|fevrier", "mars", "avril", "mai", "juin", "juillet", "août|aout", "septembre", "octobre",
           "novembre", "décembre|decembre"],
    "ms": ["januari", "februari", "mac", "april", "mei", "jun", "julai", "ogos", "september", "oktober", "november",
           "disember"],
    "pt": ["janeiro", "fevereiro", "março|marco", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro", "novembro", "dezembro"],
    "it": ["gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno", "luglio", "agosto", "settembre", "ottobre", "novembre", "dicembre"],
    "de": ["januar|jänner", "februar", "märz", "april", "mai", "juni", "juli", "august", "september", "oktober", "november", "dezember"],
}
_MONTH_RE = {lg: [re.compile(r"(?<![^\W\d_])(?:" + alts + r")(?![^\W\d_])", re.I) for alts in names]
             for lg, names in _MONTHS.items()}


# 月份名稱也是一般字的 (12-21 Mac P228 低3)：阿拉伯文 مارس (動詞「練習」)、馬來文 Jun (人名)／Mac (MAC 位址)／Mei、法文 Mars (火星)／mai、
# 西文 mayo (美乃滋)。這些要前後緊接數字 (「15 مارس」「15 Mac」「3 de mayo」，阿拉伯文序數先經 lang_num_norm 變數字)，
# 或前面是月份用語 (「en mars」「bulan Mac」「en mayo」「في مارس」，會議常這樣講) 才算月份；其他月份名稱照舊整字就算。
_AMBIGUOUS_MONTHS = {"ar": {3}, "ms": {3, 5, 6}, "fr": {3, 5}, "es": {5}, "pt": {3}}      # 葡 marco (里程碑)：ASR 漏寫 ç 才會是三月
_NUM_NEAR = r"\d+\s*(?:de\s+|من\s+)?"
_MONTH_CTX = {
    "ar": r"(?:شهر|في)\s+",
    "es": r"(?<![^\W\d_])(?:en|de|mes\s+de|mediados\s+de|finales\s+de|principios\s+de)\s+",
    "fr": r"(?:(?<![^\W\d_])(?:en|début|fin|courant|depuis|mois\s+de)\s+|(?<![^\W\d_])mi-)",
    "ms": r"(?<![^\W\d_])(?:bulan|awal|akhir|pertengahan)\s+",
    "pt": r"(?<![^\W\d_])(?:em|de|mês\s+de|meados\s+de|início\s+de|fim\s+de)\s+",
}


def month_numbers(transcript: str, lang: str) -> set:
    """逐字稿裡出現的月份名稱 → 月份數字字串集合 (沒有對照表的語系回空集合)。也是一般字的月份名稱要緊接數字才算。"""
    out = set()
    for i, rx in enumerate(_MONTH_RE.get(lang, ())):
        if (i + 1) in _AMBIGUOUS_MONTHS.get(lang, ()):
            name = rx.pattern
            near = re.compile(_NUM_NEAR + name + "|" + name + r"\s*\d+" + "|" + _MONTH_CTX[lang] + name, re.I)
            if near.search(transcript):
                out.add(str(i + 1))
        elif rx.search(transcript):
            out.add(str(i + 1))
    return out


def nums(text: str) -> set:
    return set(NUM.findall(re.sub(r"(?<=\d)[,，](?=\d{3}\b)", "", text)))


def _chunk_norm(text: str) -> str:
    return " ".join(scoring.num_norm(c) for c in _SPLIT.split(text) if c)


def missing_numbers(summary: str, transcript: str, lang: str):
    """→ (紀要數字集合, 逐字稿沒有的數字 (排序))；語系沒有數字統一時回 None。"""
    if lang not in ("zh", "unknown") and lang not in NORM_LANGS:
        return None
    t = expand_k(prenorm(transcript))
    t = scoring.lang_num_norm(lang)(t) if lang in NORM_LANGS else t
    # 逐字稿夾英文數字詞 (Whisper 阿拉伯文稿「تصل إلى 12 million」)：再做一次 en_num_norm，和紀要那邊一致
    tn = nums(_chunk_norm(scoring.en_num_norm(t))) | month_numbers(transcript, lang) | month_numbers(t, lang)   # t＝數字正規化後 (序數變數字)
    sn = nums(_chunk_norm(scoring.en_num_norm(expand_k(prenorm(_HEADER.sub("", summary, count=1))))))
    return sn, sorted(n for n in sn if n not in tn and not re.fullmatch(r"20\d\d", n))


def audit(roots, fixtures=None):
    """fixtures：fixture 資料夾 (或有 .get 的物件)；給了，語系判斷先讀 fixture 檔的 lang 欄 (P214，同 punct_audit)。"""
    fxs = audit_common.Fixtures(fixtures) if isinstance(fixtures, (str, os.PathLike)) else fixtures
    stat = collections.defaultdict(lambda: {"files": 0, "numbers": 0, "missing": 0})
    examples = collections.defaultdict(list)
    rows, reasons = [], collections.Counter()
    seen, seen_real = set(), set()
    for root, rel in punct_audit.find_files(roots):
        path = os.path.join(root, *rel.split("/"))
        real = os.path.realpath(path)
        if real in seen_real:                      # P214：根目錄重疊／symlink：同一個檔只算一次，不算跳過
            continue
        seen_real.add(real)
        try:
            with open(path, encoding="utf-8-sig") as f:     # P214：容許 BOM
                data = json.load(f)
        except OSError:
            reasons["unreadable"] += 1
            continue
        except ValueError:
            reasons["bad_json"] += 1
            continue
        if not isinstance(data, dict):
            reasons["not_object"] += 1
            continue
        s = data.get("summary") or data.get("summary_raw") or ""
        t = data.get("transcript") or ""
        if not isinstance(s, str) or not isinstance(t, str) or not s or not t:
            reasons["no_summary_or_transcript"] += 1
            continue
        if (s[:200], t[:200]) in seen:
            reasons["duplicate"] += 1
            continue
        seen.add((s[:200], t[:200]))
        root_name = os.path.basename(os.path.abspath(root))
        lang, src = punct_audit.detect_lang(data, rel, root_name, fxs)
        # P214：P211 起 detect_lang 對不認得的 asr_language (de、id…) 回 unknown，來源記 "metrics?de>none"；
        # unknown 照中文統一會把德文稿當中文算，所以 metrics 明寫了別的語系、又猜不到時，照 12-14 原意當「沒有數字統一的語系」跳過。
        m = data.get("metrics")
        raw = punct_audit.norm_lang(m.get("asr_language")) if isinstance(m, dict) else None
        fcode = re.fullmatch(r"e2e_([a-z]{2})\.json", os.path.basename(rel))
        if lang == "unknown" and src.startswith("metrics?") and raw != "auto":     # auto-detect 等同 auto，照舊當中文
            res = None
        elif lang == "unknown" and fcode and fcode.group(1) not in ("zh",) + NORM_LANGS:
            # 12-20：檔名寫明是別的語系 (e2e_vi／de／th／id.json，detect_lang 不認得 → unknown) 原本照中文統一，
            # 越南文「1.000」等被列成多編 (.228 vi 2 場 8 個、de 1 場 2 個)；當成沒有數字統一的語系跳過
            res = None
        else:
            res = missing_numbers(s, t, "zh" if lang == "unknown" else lang)
        if res is None:
            reasons["no_num_norm_lang"] += 1
            continue
        sn, miss = res
        st = stat[lang]
        st["files"] += 1
        st["numbers"] += len(sn)
        st["missing"] += len(miss)
        rows.append({"file": f"{root_name}/{rel}", "path": str(root).replace(os.sep, "/").rstrip("/") + "/" + rel,
                     "lang": lang, "lang_source": src, "numbers": len(sn), "missing": miss})
        if miss and len(examples[lang]) < 5:
            i = s.find(miss[0])
            ctx = re.sub(r"\s", " ", s[max(0, i - 30):i + 20]) if i >= 0 else ""     # P214：\r、tab 也換 (原本只換 \n)
            examples[lang].append({"file": f"{root_name}/{rel}", "missing": miss[:5], "context": ctx})
    return {"by_lang": dict(stat), "examples": dict(examples), "files": rows,
            "skipped": sum(reasons.values()), "skipped_reasons": dict(sorted(reasons.items()))}


def render(res) -> str:
    out = ["| 語系 | 場數 | 紀要數字 | 逐字稿沒有的 |", "|---|---|---|---|"]
    for lang, st in sorted(res["by_lang"].items(), key=lambda x: -x[1]["files"]):
        out.append(f"| {lang} | {st['files']} | {st['numbers']} | {st['missing']} |")
    for lang, xs in res["examples"].items():
        out.append(f"== {lang}")
        out += [f"  {x['file']} {x['missing']} …{x['context']}…" for x in xs]
    out.append(f"跳過 {res['skipped']} 份 (壞檔、沒有紀要或逐字稿、重複、沒有數字統一的語系)"
               + (f"：{res['skipped_reasons']}" if res.get("skipped_reasons") else ""))
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description="紀要裡出現、逐字稿沒有的數字")
    ap.add_argument("roots", nargs="+", help="要遞迴找 e2e_*.json 的資料夾 (含 * ? [ 且路徑不存在時自己 glob 展開)")
    ap.add_argument("--fixtures", default=os.path.join(HERE, "fixtures"), help="fixture 資料夾 (讀 lang 欄判語系；預設 tools/e2e/fixtures)")
    ap.add_argument("--json", dest="json_out")
    ap.add_argument("--strict", action="store_true", help="沒有可用的根目錄或 0 份 e2e_*.json 結束碼 2 (其他情形 0)")
    a = ap.parse_args(argv)
    dirs = punct_audit.usable_roots(a.roots)
    res = audit(dirs, a.fixtures if os.path.isdir(a.fixtures) else None)
    print(render(res))
    if a.json_out:
        with open(a.json_out, "w", encoding="utf-8", newline="\n") as f:
            json.dump(res, f, ensure_ascii=False, indent=1)
    empty = punct_audit.no_files_reason(dirs, len(res["files"]) + res["skipped"], "e2e_*.json")
    if empty:
        print(("錯誤：" if a.strict else "警告：") + empty + ("（--strict：結束碼 2）" if a.strict else ""), file=sys.stderr)
        if a.strict:
            return 2
    return 0


if __name__ == "__main__":
    for st in (sys.stdout, sys.stderr):
        if hasattr(st, "reconfigure"):
            st.reconfigure(encoding="utf-8")
    sys.exit(main())
