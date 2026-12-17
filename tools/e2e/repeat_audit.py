#!/usr/bin/env python3
"""P203：Whisper「片內重複片語」幻覺稽核。

usage: python3 tools/e2e/repeat_audit.py <根目錄…> [--fixtures tools/e2e/fixtures] [--min-len-char L] [--min-len-word L]
         [--max-gap-char D] [--max-gap-word D] [--max-span N] [--ref-window K] [--json 輸出檔] [--md 輸出檔] [--strict]

和 outro_audit.py (P183) 的差別：
  outro_audit 只認 hailo_whisper.engine.strip_outro 那四組「固定的片尾字樣」(ご視聴ありがとうございました、Thanks for watching…)，
  字樣沒列在 regex 裡就抓不到。本工具不看字樣，找「同一片裡任意子字串重複出現」：
  例如 12-17 藍牙實錄的「この動画は私のチャンネルである人にとって私の動画を見ることができるように私の動画を見」
  (「私の動画を見」隔 10 字又出現一次)，或 "thank you for watching thank you for watching"。
  本工具只稽核、不改文字，不 import hailo_whisper。

輸入 (照 outro_audit 的讀法，直接 import 它的 iter_json／fixture_refs，不另寫一份)：
  根目錄 (一個以上)：遞迴找所有 *.json (同 outro_audit：*.live_whisper.json 這類原始輸出才有 wraw)，略過 audit_common.SKIP_DIRS 的目錄。
  P211：以「片」為單位 (pieces_of；outro_audit.texts_of 各欄位都收，語意不變)：slices 每片只取一欄 (wraw 優先，沒有 (或不是非空字串)
  才 raw、text)，同一片的 wraw／raw／text 不再算成 2～3 片；頂層 "raws" 每個元素、"raw" 照舊各算一段，但和某片任一欄完全相同、
  或和前面的頂層文字相同時不重算 (raws 常是 slices 的同一段文字)。不同片的文字相同時各算一片。
  壞掉的 JSON、型別不對的欄位：跳過並計數，不中斷。結果 JSON 和 fixture 都用 utf-8-sig 讀 (P210：容許 BOM)。
  根目錄重疊 (runs runs/sub) 或經 symlink 指到同一個檔：照 os.path.realpath 去重，同一個檔只算一次 (P210)。
  根目錄參數含 * ? [ 而且路徑不存在時自己用 glob 展開 (P210，Windows 的 cmd／PowerShell 不展開)。不存在的、不是目錄的根目錄
  在 stderr 警告；沒有一個根目錄能用、或一個 JSON 都沒掃到時結束碼 2 (不管有沒有 --strict)。
  「片序」＝pieces_of 的順序 (從 1 起；頂層 raws、raw 在前，slices 依序在後)；來自 slices[i] 的片記 slice＝i (從 0 起)，
  頂層文字剛好等於 slices[i] 的某個欄位時也記 i (P211 起頂層和片相同時不重算，所以這種情況只剩「沒有對應的片」＝None)。
  語系：照 punct_audit.detect_lang (metrics.asr_language → fixture 欄 (P211：先讀 fixture 檔的 lang 欄) → 檔名 → 目錄名 (只認已知樣式))；它回 unknown 時 (P206a，中文會議多半是
  asr_language=auto、沒有 fixture 欄、路徑也沒有語系碼) 再加兩層後備 (punct_audit 本身不改，它自己的結果不變)：
    1. 照 engine_matrix.collect：fixture_lookup.lookup (同資料夾 suite.json 的 job、檔案直送的 wav 名、label＋minutes) 在
       --fixtures 找到 fixture，用 engine_matrix.fixture_lang 取語系 (查得到 fixture 就照 fixture)；
    2. 最後的後備：檔名那一段有 meeting_<N>min → zh (repo 慣例：沒有語系碼的會議稿是中文)。只看檔名，不看目錄名、根目錄名
       (P210：放 BT 套件的資料夾叫 bt_meeting_30min 時，裡面的日文場次原本被判成 zh)。
  都推不出來才是 unknown。來源記成 metrics／fixture／filename／dir／meeting_name／lookup／none：
  明細表多一欄「語系來源」，總表下面多一行各來源的檔數 (只算有輸出文字的檔；--json 的 lang_sources，各語系另有 sources)。
  參考稿：--fixtures 資料夾裡每個 fixture 的 lines (outro_audit.fixture_refs)；語系照 engine_matrix.fixture_lang
  (fixture 的 lang 欄，沒有就照檔名，meeting_<N>min 這類是中文)。--ref-window K：把連續 K 句接起來當一段再偵測
  (模擬一片涵蓋好幾句；預設 1＝逐句)。報表上的「參考稿有重複的句數」是 K 句一段時「有重複的段數」。

切法 (不用 jieba)：
  - 以字算 (zh、yue、ja、ko)：每個字一個單位；空白和標點 (Unicode 類別 P*、Z*、S*、C*) 先拿掉，不算長度也不算距離。
  - 以詞算 (其他語系)：小寫後用 regex \\w+(?:['’]\\w+)* 取詞，空白和標點都是分隔。
  - unknown：看內容，中日韓字 (漢字、假名、諺文) 比拉丁／其他字母多就以字算，否則以詞算。

偵測 (一段文字裡)：找最長的片語 p，使得 p 長度 ≥ L、p 至少出現兩次 (兩次不重疊)，且某兩次相鄰出現之間的距離 (前一次結尾到
  後一次開頭隔幾個單位) ≤ D。只報最長的那組 (同長取最早出現的)；次數＝p 在整段裡不重疊出現的次數 (由左往右數)。
  找到的片語本身是一個長度 ≥ L 的單元連續重複時 (「私の動画を見」×4 會先找到 ×2 那串)，改報那個單元，次數照單元數。
  兩次出現的起點最多相隔 --max-span 個單位 (預設 400；比這更遠的重複不算「片內鬼打牆」，也讓長文字不會變成 O(n²))。
  預設 L、D 是拿 repo 全部 fixtures 的參考稿 (24 檔 7,577 句) 實測選的 (P203 報告有表)：以字算 L=5、D=12；以詞算 L=3、D=8。
  逐句、每 3 句一段都是 0 句誤判；字 L=4 開始誤判 (「五十萬元」「一百二十」這種金額)，詞 L=2 會抓到 "thousand dollars"。

輸出：Markdown 表 (語系｜片數｜有重複的片數｜參考稿句數｜參考稿有重複的句數｜例子)，接著列每個重複 (檔、片序、片語、次數、
  「參考稿也有」＝同語系參考稿也偵測到同一片語)；參考稿的重複另列 (誤判風險)。--json 輸出明細。
  --strict：參考稿誤判 (參考稿有重複的段數) > 0 時結束碼 1。
本工具不建暫存檔 (不需要 --keep)。Mac 上只用合成資料和 repo fixtures 驗證，未用真實輸出驗證；未在 Windows／Pi 驗證。
"""
import argparse
import collections
import json
import os
import re
import sys
import unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import outro_audit  # noqa: E402
import punct_audit  # noqa: E402
import fixture_lookup  # noqa: E402
from audit_common import Fixtures, expand_roots  # noqa: E402
from engine_matrix import fixture_lang  # noqa: E402

CHAR_LANGS = ("zh", "yue", "ja", "ko")
DEFAULTS = {"min_len_char": 5, "max_gap_char": 12, "min_len_word": 3, "max_gap_word": 8, "max_span": 400}
EXAMPLES = 3
RE_WORD = re.compile(r"\w+(?:['’]\w+)*")
RE_CJK = re.compile("[぀-ヿ㐀-䶿一-鿿가-힯豈-﫿]")
RE_ALPHA = re.compile(r"[^\W\d_]")
RE_MEETING_N = punct_audit.RE_MEETING_N
LANG_SOURCES = ("metrics", "fixture", "filename", "dir", "meeting_name", "lookup", "none")


def unit_of(lang, text=""):
    """語系 → "char" 或 "word"；unknown 看內容。"""
    if lang in CHAR_LANGS:
        return "char"
    if lang == "unknown":
        cjk = len(RE_CJK.findall(text))
        return "char" if cjk * 2 > len(RE_ALPHA.findall(text)) else "word"
    return "word"


def tokens(text, unit):
    if unit == "char":
        return [c for c in text if not unicodedata.category(c)[0] in "PZSC"]
    return [w.lower() for w in RE_WORD.findall(text)]


def count_occ(toks, phrase):
    n, k, i, c = len(toks), len(phrase), 0, 0
    while i + k <= n:
        if toks[i:i + k] == phrase:
            c += 1
            i += k
        else:
            i += 1
    return c


def find_repeat(toks, min_len, max_gap, max_span=DEFAULTS["max_span"]):
    """→ None 或 {"phrase": list, "len", "first", "second", "gap", "count"}；只回最長那組。

    沿每條對角線 d (兩次出現的起點差) 找連續相同的區段：區段從 i 起長 r，片語長 l=min(r, d) (不重疊)，
    距離 gap=d-l；l ≥ min_len 且 gap ≤ max_gap 才算。"""
    n = len(toks)
    best = None
    for d in range(1, min(n, max_span + 1)):
        run, start = 0, 0
        for k in range(n - d + 1):
            if k < n - d and toks[k] == toks[k + d]:
                if run == 0:
                    start = k
                run += 1
                continue
            if run:
                l = min(run, d)
                gap = d - l
                if l >= min_len and gap <= max_gap and (best is None or l > best[0] or (l == best[0] and start < best[1])):
                    best = (l, start, d)
                run = 0
    if best is None:
        return None
    l, i, d = best
    phrase = toks[i:i + l]
    unit = primitive(phrase, min_len)
    if len(unit) < l:                       # 片語本身是 unit 連續重複 (鬼打牆 ×4 會先找到「×2」那串)：報 unit
        return {"phrase": unit, "len": len(unit), "first": i, "second": i + len(unit), "gap": 0, "count": count_occ(toks, unit)}
    return {"phrase": phrase, "len": l, "first": i, "second": i + d, "gap": d - l, "count": count_occ(toks, phrase)}


def primitive(phrase, min_len):
    """phrase 是某個長度 ≥ min_len 的 unit 連續重複 k 次 (k ≥ 2) 時回 unit，否則回 phrase。"""
    n = len(phrase)
    for p in range(min_len, n // 2 + 1):
        if n % p == 0 and phrase[:p] * (n // p) == phrase:
            return phrase[:p]
    return phrase


def detect(text, lang, opts):
    unit = unit_of(lang, text)
    toks = tokens(text, unit)
    if unit == "char":
        r = find_repeat(toks, opts["min_len_char"], opts["max_gap_char"], opts["max_span"])
    else:
        r = find_repeat(toks, opts["min_len_word"], opts["max_gap_word"], opts["max_span"])
    if r is None:
        return None
    r["unit"] = unit
    r["text_phrase"] = ("" if unit == "char" else " ").join(r["phrase"])
    return r


PIECE_KEYS = ("wraw", "raw", "text")     # 每片取第一個是非空字串的欄位 (P211)


def pieces_of(data):
    """P211：JSON 物件 → ([(文字, slice 索引或 None)], 跳過的欄位數)，以片為單位 (見 docstring)。
    跳過的欄位數和 outro_audit.texts_of 算法相同 (有這個鍵但型別不對的才算)。"""
    if not isinstance(data, dict):
        return [], 1
    skipped = 0
    top = []
    if "raws" in data:
        if isinstance(data["raws"], list):
            top.extend(data["raws"])
        else:
            skipped += 1
    if "raw" in data:
        top.append(data["raw"])
    sl_pieces, sl_texts = [], set()
    sl = data.get("slices")
    if "slices" in data:
        if isinstance(sl, list):
            for i, s in enumerate(sl):
                if not isinstance(s, dict):
                    skipped += 1
                    continue
                pick = None
                for k in PIECE_KEYS:
                    if k in s:
                        v = s[k]
                        if not isinstance(v, str):
                            skipped += 1
                        elif v:
                            sl_texts.add(v)
                            if pick is None:
                                pick = v
                if pick is not None:
                    sl_pieces.append((pick, i))
        elif not (isinstance(sl, int) and not isinstance(sl, bool)):     # 整數＝片數，不算壞欄位 (同 texts_of)
            skipped += 1
    out, seen_top = [], set()
    for v in top:
        if not isinstance(v, str):
            skipped += 1
        elif v and v not in sl_texts and v not in seen_top:
            seen_top.add(v)
            out.append((v, slice_index(data, v)))
    return out + sl_pieces, skipped


def slice_index(data, text):
    sl = data.get("slices") if isinstance(data, dict) else None
    if isinstance(sl, list):
        for i, s in enumerate(sl):
            if isinstance(s, dict) and any(s.get(k) == text for k in outro_audit.TEXT_KEYS):
                return i
    return None


def ref_segments(folder, window, stats=None):
    """→ ([(來源, 起行, 迄行, 語系, 文字)], 壞檔數)；壞行數累加到 stats["bad_lines"] (outro_audit.fixture_refs)。"""
    refs, bad = outro_audit.fixture_refs(folder, stats) if folder else ([], 0)
    by_file = collections.OrderedDict()
    for src, ln, t in refs:
        by_file.setdefault(src, []).append((ln, t))
    out = []
    for src, rows in by_file.items():
        try:
            with open(os.path.join(folder, src), encoding="utf-8-sig") as fh:
                lang = fixture_lang(src[:-5], json.load(fh))
        except (OSError, ValueError, AttributeError):
            lang = "unknown"
        sep = "" if unit_of(lang) == "char" else " "
        w = max(1, window)
        for a in range(0, len(rows), w):
            chunk = rows[a:a + w]
            out.append((src, chunk[0][0], chunk[-1][0], lang, sep.join(t for _, t in chunk)))
    return out, bad


def infer_lang(data, rel_path, root_name, path, fxs=None):
    """(語系, 來源)：先照 punct_audit.detect_lang；unknown 時後備 fixture_lookup → fixture_lang，
    最後才看檔名那一段的 meeting_<N>min → zh (P210：不看目錄名、根目錄名)。"""
    lang, src = punct_audit.detect_lang(data, rel_path, root_name, fxs)
    if lang != "unknown":
        return lang, src
    note = src[:-len("none")]                   # P211：metrics?<原值>> 前綴 (asr_language 不認得) 照樣帶著
    if fxs is not None:
        name, _ = fixture_lookup.lookup(os.path.dirname(path), data.get("job"), [data], fxs.get, wav=True)
        fx = fxs.get(name) if name else None
        if fx is not None:
            return fixture_lang(name, fx), note + "lookup"
    if RE_MEETING_N.search(rel_path.split("/")[-1].lower()):
        return "zh", note + "meeting_name"
    return "unknown", note + "none"


def audit(roots, fixtures, opts, ref_window=1):
    langs = collections.OrderedDict()

    def g(lang):
        return langs.setdefault(lang, {"texts": 0, "hit_texts": 0, "refs": 0, "ref_hits": 0, "examples": [], "sources": {}})
    fxs = Fixtures(fixtures) if fixtures and os.path.isdir(fixtures) else None
    lang_sources = collections.Counter()
    res = {"files": 0, "texts": 0, "skipped": 0, "refs": 0, "hits": [], "ref_hits": [], "opts": dict(opts), "ref_window": ref_window}
    stats = {"bad_lines": 0}
    segs, bad = ref_segments(fixtures, ref_window, stats)
    res["skipped"] += bad + stats["bad_lines"]
    if stats["bad_lines"]:                      # P211：只在有壞行時多這個鍵
        res["ref_bad_lines"] = stats["bad_lines"]
    ref_phr = collections.defaultdict(set)
    for src, a, b, lang, t in segs:
        res["refs"] += 1
        g(lang)["refs"] += 1
        r = detect(t, lang, opts)
        if r:
            g(lang)["ref_hits"] += 1
            ref_phr[lang].add(r["text_phrase"])
            res["ref_hits"].append({"file": src, "line": a, "line_end": b, "lang": lang, "phrase": r["text_phrase"],
                                    "count": r["count"], "gap": r["gap"], "len": r["len"], "unit": r["unit"]})
    seen = set()
    for path in outro_audit.iter_json(roots):
        real = os.path.realpath(path)          # P210：根目錄重疊 (runs runs/sub) 時同一個檔只算一次
        if real in seen:
            continue
        seen.add(real)
        res["files"] += 1
        try:
            with open(path, encoding="utf-8-sig") as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            res["skipped"] += 1
            continue
        pieces, sk = pieces_of(data)
        res["skipped"] += sk
        if not isinstance(data, dict):
            continue
        root = next((r for r in roots if path.startswith(str(r).replace(os.sep, "/").rstrip("/") + "/")), "")
        rel = path[len(str(root).replace(os.sep, "/").rstrip("/")) + 1:] if root else path
        lang, lsrc = infer_lang(data, rel, os.path.basename(str(root).rstrip("/\\")), path, fxs)
        if pieces:   # 只算有輸出文字的檔 (suite.json 這類沒有文字的 json 不算，也不在總表多開一列)
            key = lsrc.rsplit(">", 1)[-1]       # P211：metrics?jp>dir 記在 dir (原值在每個 hit 的 lang_src)
            lang_sources[key] += 1
            sc = g(lang)["sources"]
            sc[key] = sc.get(key, 0) + 1
        for idx, (t, sl_i) in enumerate(pieces, 1):
            res["texts"] += 1
            g(lang)["texts"] += 1
            r = detect(t, lang, opts)
            if not r:
                continue
            gg = g(lang)
            gg["hit_texts"] += 1
            h = {"file": path, "piece": idx, "slice": sl_i, "lang": lang, "lang_src": lsrc, "phrase": r["text_phrase"],
                 "count": r["count"], "gap": r["gap"], "len": r["len"], "unit": r["unit"],
                 "in_ref": r["text_phrase"] in ref_phr.get(lang, ()), "text": t}
            res["hits"].append(h)
            if len(gg["examples"]) < EXAMPLES:
                gg["examples"].append(r["text_phrase"])
    res["langs"] = langs
    res["lang_sources"] = {k: lang_sources[k] for k in LANG_SOURCES if lang_sources[k]}
    return res


def sources_text(sources):
    return "、".join(f"{k} {sources[k]}" for k in LANG_SOURCES if sources.get(k)) or "-"


def one_line(s):
    return str(s).replace("\n", " ").replace("|", "\\|")


def render(res):
    o = res["opts"]
    L = [f"掃描 {res['files']} 個 JSON、{res['texts']} 段輸出文字、{res['refs']} 段參考稿 (每段 {res['ref_window']} 句)；跳過 {res['skipped']} 個檔或欄位。",
         f"門檻：以字算 L={o['min_len_char']} D={o['max_gap_char']}；以詞算 L={o['min_len_word']} D={o['max_gap_word']}；max_span={o['max_span']}。", "",
         "| 語系 | 片數 | 有重複的片數 | 參考稿句數 | 參考稿有重複的句數 | 例子 |", "|---|---|---|---|---|---|"]
    for lang, v in res["langs"].items():
        ex = "<br>".join(one_line(e) for e in v["examples"]) or "-"
        L.append(f"| {lang} | {v['texts']} | {v['hit_texts']} | {v['refs']} | {v['ref_hits']} | {ex} |")
    L.append("")
    L.append(f"語系來源 (檔數)：{sources_text(res.get('lang_sources', {}))}")
    for lang, v in res["langs"].items():
        if v.get("sources"):
            L.append(f"  - {lang}：{sources_text(v['sources'])}")
    L.append("")
    if res["hits"]:
        L += ["| 檔 | 片序 | slice | 語系 | 語系來源 | 重複片語 | 次數 | 距離 | 參考稿也有 |", "|---|---|---|---|---|---|---|---|---|"]
        for h in res["hits"]:
            sl = "-" if h["slice"] is None else h["slice"]
            L.append(f"| {one_line(h['file'])} | {h['piece']} | {sl} | {h['lang']} | {h.get('lang_src', '-')} | {one_line(h['phrase'])} | {h['count']} | {h['gap']} | {'是' if h['in_ref'] else '-'} |")
    else:
        L.append("輸出裡有重複片語的片：0。")
    L.append("")
    if res["ref_hits"]:
        L.append(f"!!! 警告：參考稿裡有 {len(res['ref_hits'])} 段被判成重複 (誤判風險) !!!")
        for h in res["ref_hits"]:
            L.append(f"  - {h['file']}:{h['line']}-{h['line_end']} [{h['lang']}] 「{one_line(h['phrase'])}」×{h['count']} 距離 {h['gap']}")
    else:
        L.append("參考稿被判成重複：0 段。")
    return "\n".join(L)


def _int_at_least(lo):
    """argparse type：整數且 ≥ lo (P210：0 或負數原本會 ZeroDivisionError，或悄悄什麼都抓不到)。"""
    def conv(s):
        try:
            v = int(s)
        except ValueError:
            raise argparse.ArgumentTypeError(f"要整數：{s!r}")
        if v < lo:
            raise argparse.ArgumentTypeError(f"要 ≥ {lo}：{v}")
        return v
    return conv


def main(argv=None):
    ap = argparse.ArgumentParser(description="片內重複片語稽核")
    ap.add_argument("roots", nargs="+", help="要遞迴找 *.json 的目錄 (含 * ? [ 且路徑不存在時自己 glob 展開)")
    ap.add_argument("--fixtures", default=os.path.join(HERE, "fixtures"))
    for k, v in DEFAULTS.items():               # min_len、max_span ≥ 1；max_gap ≥ 0
        ap.add_argument("--" + k.replace("_", "-"), type=_int_at_least(0 if k.startswith("max_gap") else 1), default=v)
    ap.add_argument("--ref-window", type=_int_at_least(1), default=1, help="參考稿連續幾句接成一段再偵測 (預設 1＝逐句；要 ≥ 1)")
    ap.add_argument("--json", dest="json_out")
    ap.add_argument("--md", dest="md_out", help="Markdown 報表另存成這個檔 (UTF-8；Windows PowerShell 5.1 用 > 重導會亂碼)")
    ap.add_argument("--strict", action="store_true", help="參考稿誤判 > 0 時結束碼 1")
    a = ap.parse_args(argv)
    roots, missing = expand_roots(a.roots)
    for r in missing:
        print(f"警告：根目錄不存在：{r}", file=sys.stderr)
    dirs = []
    for r in roots:
        if os.path.isdir(r):
            dirs.append(r)
        else:
            print(f"警告：根目錄不是目錄 (要給資料夾)：{r}", file=sys.stderr)
    if not os.path.isdir(a.fixtures):
        print(f"警告：fixtures 目錄不存在：{a.fixtures}", file=sys.stderr)
    opts = {k: getattr(a, k) for k in DEFAULTS}
    res = audit(dirs, a.fixtures, opts, a.ref_window)
    md = render(res)
    print(md)
    if a.md_out:
        with open(a.md_out, "w", encoding="utf-8", newline="\n") as f:     # Windows 也寫 LF (和 stdout 一致)
            f.write(md + "\n")
    if a.json_out:
        with open(a.json_out, "w", encoding="utf-8") as f:
            json.dump(res, f, ensure_ascii=False, indent=1)
    if not dirs:
        print("錯誤：沒有一個根目錄能用，沒有結果可以稽核", file=sys.stderr)
        return 2
    if not res["files"]:
        print(f"錯誤：根目錄裡一個 JSON 都沒有：{'、'.join(dirs)}", file=sys.stderr)
        return 2
    return 1 if a.strict and res["ref_hits"] else 0


if __name__ == "__main__":
    for st in (sys.stdout, sys.stderr):
        if hasattr(st, "reconfigure"):
            st.reconfigure(encoding="utf-8")
    sys.exit(main())
