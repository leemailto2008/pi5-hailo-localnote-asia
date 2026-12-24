"""P184：逐字稿寫法稽核。找 e2e_*.json 裡「分數不變、但網頁上很難看」的標點與空白寫法 (日韓阿的切片接縫、逗號、空白)。

usage: python3 tools/e2e/punct_audit.py <根目錄…> [--fixtures tools/e2e/fixtures] [--json out.json] [--strict]
  --strict：a、b、c 任一類總數 > 0 結束碼 1；否則 0 (d、e 只計數、不影響)。
    P211：根目錄全都不能用 (不存在、不是目錄)，或一份 e2e_*.json 都沒掃到時，stderr 寫原因；加 --strict 時結束碼 2
    (CI 不會把「什麼都沒掃到」當成乾淨)，沒加照舊 0。根目錄參數含 * ? [ 而且路徑不存在時自己 glob 展開 (Windows 不展開)。
收哪些檔：遞迴找 e2e_*.json (e2e.py／run_suite 寫的結果檔，transcript_live／transcript 在這裡)；*.live_whisper.json 這類原始輸出
  沒有逐字稿欄位，不收。略過的目錄照 audit_common.SKIP_DIRS (.git、.cc_scratch、__pycache__、pt_tmp*、node_modules)。

取文字：頂層 "transcript_live"，沒有 (或是 null) 就用 "transcript"。JSON 壞掉、空檔、不是物件、沒有文字、文字不是字串 → 跳過並計數。
語系 (依序，記下從哪一層來，表上「語系來源」欄)：
  1. metrics.asr_language (不是 auto 才用)：依 - 或 _ 切開取第一段、套 ALIAS (zh-TW、zh_Hant → zh；cmn → zh)。
     P211：正規化後不在 LANGS (例 jp、auto-detect) 就不採用，往下一層猜；來源欄前面記原值，例 metrics?jp>filename。
  2. 頂層 "fixture" 欄 (例 meeting_ja_short)：P211：拿得到 fixture 檔 (--fixtures) 時先讀它的 lang／language 欄 (和
     engine_matrix.fixture_lang 同一條路，fixture_lang_field)；沒有才看名稱的語系碼；名稱沒有語系碼而且是 meeting_<N>min 照 repo 慣例
     是中文 (P184b)。其他沒有語系碼的名稱 (podcast_tokyo…) 不再一律判 zh，往下一層猜。
  3. 檔名：用 [_ - . 空白] 切成字，第一個是語系碼 (zh yue ja ko ar ms es fr en；cmn 當 zh) 的就是。
  4. 上層目錄名 (近的先，到根目錄名為止)。P211：只認已知樣式 (lang_from_dir)：整段就是語系碼 (…/ja/…)、
     meeting_<code>_…、bt_<code>_…、usb_<code>_…、<引擎>_<code>_<fixture> (引擎＝sensevoice／qwen06／qwen17／whisper)；
     原本任一段是語系碼都算，latency_ms 被判成馬來文。
  5. 猜不到 → "unknown"。
  --json 每個檔都有 path (實際路徑，用 /)、file (根目錄名/相對路徑)、lang、lang_source，給新舊版逐檔比對語系用。
類別 (定義就是下面的 regex，產品修正：ja_text.ja_despace、ko_text.ko_punct_space、summary_utils.live_join_sep、hailo_whisper.engine._pause_noise)：
  a  非中文 (ja ko ar ms es fr en) 的「，」(U+FF0C) 數。zh、yue、unknown 不算 a (unknown 不確定是不是中文)。
  b  ja：兩個日文字 (假名、漢字、々、〇) 之間的空白 (半形、全形、tab，連著算 1)：(?<=JA)[ \\t　]+(?=JA)。
     產品 ja_despace 還會處理日文標點、數字旁的空白，b 只數最明顯的字和字之間。
  c  ko：諺文後面接 [.?!,]，再緊接諺文或數字 (缺空白)：[가-힣][.?!,](?=[가-힣0-9])。「3.5」不算。
  d  ar：拉丁逗號 "," 與阿拉伯逗號「،」各自的數，只計數。
  e  任何語系：連續兩個以上標點 (中間可夾空白，「, ,」也算)：P(?:[ \\t]*P)+，P = [，,。.、；;：:！!？?،؟]。
     刪節號不算：連續 3 個以上的「.」(...) 先遮掉；「…」「……」本來就不在 P 內。「。。」「，，」「?!」都算 (「?!」是正常強調，雜訊可接受)。
     「etc.,」「Inc.,」這類縮寫加逗號也會算，是已知雜訊。
每類最多列 3 個例子，前後各帶 20 字 (換行改成空白)。a、b、c 是 strict 看的；d、e 只供參考。
Mac 上沒有真的 e2e_*.json：只用合成資料測過，未用真實資料驗證；未在 Windows／Pi 驗證。
"""
import argparse
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import audit_common  # noqa: E402

LANGS = ("zh", "yue", "ja", "ko", "ar", "ms", "es", "fr", "pt", "it", "de", "en")      # 12-24 加葡、義、德文
CHINESE = ("zh", "yue")
NON_ZH = ("ja", "ko", "ar", "ms", "es", "fr", "pt", "it", "de", "en")
ALIAS = {"cmn": "zh"}
CONTEXT = 20
EXAMPLES = 3
CATS = ("a", "b", "c", "d_latin", "d_arabic", "e")
EX_CATS = ("a", "b", "c", "d", "e")

_JA = "[ぁ-ヿ㐀-䶿一-鿿々〇]"
RE_A = re.compile("，")
RE_B = re.compile("(?<=" + _JA + ")[ \t　]+(?=" + _JA + ")")
RE_C = re.compile(r"[가-힣][.?!,](?=[가-힣0-9])")
RE_D_LATIN = re.compile(",")
RE_D_ARABIC = re.compile("،")
_P = "[，,。.、；;：:！!？?،؟]"   # P184b：加阿拉伯問號「؟」
RE_E = re.compile(_P + "(?:[ \t]*" + _P + ")+")
RE_ELLIPSIS = re.compile(r"\.{3,}")


RE_MEETING_N = re.compile(r"(?<![a-z0-9])meeting_\d+min(?![a-z0-9])")
RE_E2E_MINUTES = re.compile(r"e2e_\d+(?:\.\d+)?min\.json$")       # run_suite --minutes N 的中文會議報告檔名 (整個檔名；N 可以是小數，例 e2e_0.5min.json)
DIR_ENGINES = ("sensevoice", "qwen06", "qwen17", "whisper")
_CODES = "|".join(sorted(set(LANGS) | set(ALIAS), key=len, reverse=True))
RE_DIR_LANG = re.compile(r"(?:^|[_\-.\s])(?:meeting|bt|usb|" + "|".join(DIR_ENGINES) + r")_(" + _CODES + r")(?=$|[_\-.\s])")


def norm_lang(v):
    """語系字串 → 正規化的短碼 (依 - 或 _ 切開取第一段、小寫、套 ALIAS)；不是字串或空白回 None。不檢查在不在 LANGS。"""
    if not isinstance(v, str) or not v.strip():
        return None
    base = re.split(r"[-_]", v.strip().lower())[0]
    return ALIAS.get(base, base)


def fixture_lang_field(fx):
    """fixture dict 的 lang (或 language) 欄正規化後的值；沒有回 None (engine_matrix.fixture_lang 也用這個)。"""
    if not isinstance(fx, dict):
        return None
    for k in ("lang", "language"):
        v = norm_lang(fx.get(k))
        if v:
            return v
    return None


def lang_from_dir(name):
    """目錄名 → 語系碼或 None (P211：只認已知樣式，見 docstring 第 4 層)。"""
    n = name.lower().strip()
    if ALIAS.get(n, n) in LANGS:
        return ALIAS.get(n, n)
    m = RE_DIR_LANG.search(n)
    return ALIAS.get(m.group(1), m.group(1)) if m else None


def lang_from_name(name):
    """名稱 (檔名、目錄名、fixture 欄) → 語系碼或 None。"""
    for tok in re.split(r"[_\-.\s]+", name.lower()):
        tok = ALIAS.get(tok, tok)
        if tok in LANGS:
            return tok
    return None


def detect_lang(data, rel_path, root_name, fxs=None):
    """回傳 (語系, 來源)；來源是 metrics / fixture / filename / dir / none。
    fxs：有 .get(fixture 名稱) → dict 或 None 的物件 (audit_common.Fixtures)；給了才讀 fixture 檔的 lang 欄。
    metrics.asr_language 正規化後不在 LANGS 時來源前面加 "metrics?<原值>>" (例 metrics?jp>dir)。"""
    m = data.get("metrics")
    v = m.get("asr_language") if isinstance(m, dict) else None
    note = ""
    if isinstance(v, str) and v.strip() and v.strip().lower() != "auto":
        base = norm_lang(v)
        if base in LANGS:
            return base, "metrics"
        note = f"metrics?{v.strip()}>"           # P211：jp、auto-detect 等不認得的值不採用，往下猜，原值記在來源欄
    fx = data.get("fixture")
    if isinstance(fx, str) and fx.strip():
        name = re.split(r"[/\\]", fx.strip())[-1]
        stem = name[:-5] if name.lower().endswith(".json") else name
        if fxs is not None:                       # P211：拿得到 fixture 檔就先照它的 lang 欄 (同 engine_matrix.fixture_lang)
            lv = fixture_lang_field(fxs.get(stem))
            if lv in LANGS:
                return lv, note + "fixture"
        lg = lang_from_name(name)
        if lg:
            return lg, note + "fixture"
        # P184b：名稱沒有語系碼的 meeting_10min、meeting_5min… 照 repo 慣例是中文，不再往下猜檔名／目錄
        # (bt_ko_suite/e2e_meeting_10min.json 原本被判成 ko)。P211：只套 meeting_<N>min，其他名稱往下猜。
        if RE_MEETING_N.search(stem.lower()):
            return "zh", note + "fixture"
    parts = rel_path.split("/")
    lg = lang_from_name(parts[-1])
    if lg:
        return lg, note + "filename"
    # 12-18 localnote：run_suite --minutes N 的報告叫 e2e_<N>min.json (fixture meeting_<N>min，repo 慣例是中文)。
    # P211 限縮目錄名的猜測後，.228 舊結果 (目錄 smoke2_zh、20261120_112841_zh_sv、alt_m3_sv_zh…) 7 份變 unknown，改靠這條判 zh；
    # e2e_N2b_tr_en/e2e_3min.json (中文會議翻英文) 原本被目錄名判成 en，也改對。
    if RE_E2E_MINUTES.match(parts[-1].lower()):
        return "zh", note + "filename"
    for d in list(reversed(parts[:-1])) + [root_name]:
        lg = lang_from_dir(d)
        if lg:
            return lg, note + "dir"
    return "unknown", note + "none"


def pick_text(data):
    """(文字, 欄位名) ；沒有或不是字串回傳 (None, 原因)。"""
    for key in ("transcript_live", "transcript"):
        v = data.get(key)
        if v is None:
            continue
        if isinstance(v, str):
            return v, key
        return None, "bad_text"
    return None, "no_text"


def _example(text, m):
    a, b = m.start(), m.end()
    s = text[max(0, a - CONTEXT):b + CONTEXT]
    return re.sub(r"\s", " ", s)


def audit_text(text, lang):
    """一份文字 → (計數 dict, 例子 dict)。"""
    counts = {c: 0 for c in CATS}
    ex = {c: [] for c in EX_CATS}

    def add(cat, matches):
        for m in matches:
            ex[cat].append(_example(text, m))
        return len(matches)

    if lang in NON_ZH:
        counts["a"] = add("a", list(RE_A.finditer(text)))
    if lang == "ja":
        counts["b"] = add("b", list(RE_B.finditer(text)))
    if lang == "ko":
        counts["c"] = add("c", list(RE_C.finditer(text)))
    if lang == "ar":
        lat, ar = list(RE_D_LATIN.finditer(text)), list(RE_D_ARABIC.finditer(text))
        counts["d_latin"], counts["d_arabic"] = len(lat), len(ar)
        for m in sorted(lat + ar, key=lambda x: x.start()):
            ex["d"].append(_example(text, m))
    masked = RE_ELLIPSIS.sub(lambda m: "…" * len(m.group(0)), text)
    counts["e"] = add("e", list(RE_E.finditer(masked)))
    return counts, {k: v[:EXAMPLES] for k, v in ex.items()}


EXCLUDE_DIRS = audit_common.SKIP_DIRS   # 12-14 pt_tmp*；P211 統一成 audit_common 那一份


def find_files(roots, exclude=EXCLUDE_DIRS):
    """[(根目錄, 相對路徑 (用 /))]，排序固定；只收 e2e_*.json，目錄名符合 exclude (fnmatch) 的整個略過。"""
    out = []
    for root in roots:
        for dp, fns in audit_common.walk(root, exclude):
            for fn in fns:
                if fn.startswith("e2e_") and fn.endswith(".json"):
                    rel = os.path.relpath(os.path.join(dp, fn), root).replace(os.sep, "/")
                    out.append((root, rel))
    return out


def audit(roots, fixtures=None):
    """fixtures：fixture 資料夾 (或有 .get 的物件)；給了，fixture 欄的語系先讀 fixture 檔的 lang 欄 (P211)。"""
    fxs = audit_common.Fixtures(fixtures) if isinstance(fixtures, (str, os.PathLike)) else fixtures
    rows, skipped = [], {}
    total = {c: 0 for c in CATS}
    examples = {c: [] for c in EX_CATS}

    def skip(reason):
        skipped[reason] = skipped.get(reason, 0) + 1

    for root, rel in find_files(roots):
        path = os.path.join(root, *rel.split("/"))
        try:
            with open(path, encoding="utf-8-sig") as f:
                data = json.load(f)
        except OSError:
            skip("unreadable")
            continue
        except ValueError:      # 壞 JSON、空檔 (含 UnicodeDecodeError)
            skip("bad_json")
            continue
        if not isinstance(data, dict):
            skip("not_object")
            continue
        text, key = pick_text(data)
        if text is None:
            skip(key)
            continue
        root_name = os.path.basename(os.path.abspath(root))
        lang, src = detect_lang(data, rel, root_name, fxs)
        counts, ex = audit_text(text, lang)
        rows.append({"file": f"{root_name}/{rel}", "path": str(root).replace(os.sep, "/").rstrip("/") + "/" + rel, "lang": lang, "lang_source": src, "text_field": key,
                     "chars": len(text), "counts": counts, "examples": ex})
        for c in CATS:
            total[c] += counts[c]
        for c in EX_CATS:
            examples[c].extend(f"{root_name}/{rel}: {e}" for e in ex[c])
    return {"files": rows, "skipped": skipped, "skipped_total": sum(skipped.values()), "total": total,
            "examples": {c: v[:EXAMPLES] for c, v in examples.items()}}


def strict_hit(result):
    t = result["total"]
    return t["a"] > 0 or t["b"] > 0 or t["c"] > 0


def render(result):
    L = ["| 檔案 | 語系 | 語系來源 | 文字欄 | a ，| b 日文空白 | c 韓文缺空白 | d 拉丁, | d ، | e 連續標點 |",
         "|---|---|---|---|---:|---:|---:|---:|---:|---:|"]
    for r in result["files"]:
        c = r["counts"]
        L.append(f"| {r['file']} | {r['lang']} | {r['lang_source']} | {r['text_field']} | {c['a']} | {c['b']} | {c['c']} | "
                 f"{c['d_latin']} | {c['d_arabic']} | {c['e']} |")
    t = result["total"]
    L.append(f"| **合計 ({len(result['files'])} 份)** | | | | {t['a']} | {t['b']} | {t['c']} | {t['d_latin']} | {t['d_arabic']} | {t['e']} |")
    L.append("")
    L.append(f"跳過 {result['skipped_total']} 份" + (f"：{result['skipped']}" if result["skipped"] else ""))
    for c in EX_CATS:
        if result["examples"][c]:
            L.append(f"\n例子 {c}：")
            L.extend(f"- `{e}`" for e in result["examples"][c])
    return "\n".join(L)


def main(argv=None):
    ap = argparse.ArgumentParser(description="e2e 逐字稿標點與空白寫法稽核")
    ap.add_argument("roots", nargs="+", help="要遞迴找 e2e_*.json 的目錄 (含 * ? [ 且路徑不存在時自己 glob 展開)")
    ap.add_argument("--fixtures", default=os.path.join(HERE, "fixtures"), help="fixture 資料夾 (讀 lang 欄判語系；預設 tools/e2e/fixtures)")
    ap.add_argument("--json", dest="json_out")
    ap.add_argument("--strict", action="store_true", help="a、b、c > 0 結束碼 1；沒有可用的根目錄或 0 份檔結束碼 2")
    a = ap.parse_args(argv)
    dirs = usable_roots(a.roots)            # P184b：路徑打錯時先警告；P211：自己展開萬用字元
    result = audit(dirs, a.fixtures if os.path.isdir(a.fixtures) else None)
    print(render(result))
    if a.json_out:
        with open(a.json_out, "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=1)
    empty = no_files_reason(dirs, len(result["files"]) + result["skipped_total"], "e2e_*.json")
    if empty:
        print(("錯誤：" if a.strict else "警告：") + empty + ("（--strict：結束碼 2）" if a.strict else ""), file=sys.stderr)
        if a.strict:
            return 2
    return 1 if a.strict and strict_hit(result) else 0


def usable_roots(roots):
    """P211 (outro_audit 也用)：展開萬用字元 (audit_common.expand_roots)，不存在、不是目錄的在 stderr 警告；回可用的目錄清單。"""
    found, missing = audit_common.expand_roots(roots)
    for r in missing:
        print(f"警告：根目錄不存在：{r}", file=sys.stderr)
    dirs = []
    for r in found:
        if os.path.isdir(r):
            dirs.append(r)
        else:
            print(f"警告：根目錄不是目錄 (要給資料夾)：{r}", file=sys.stderr)
    return dirs


def no_files_reason(dirs, n_files, what):
    """沒有可用的根目錄或掃到 0 個檔 → 原因字串；否則 None。"""
    if not dirs:
        return "沒有一個根目錄能用，什麼都沒掃到"
    if not n_files:
        return f"根目錄裡一個 {what} 都沒有：{'、'.join(dirs)}"
    return None


if __name__ == "__main__":
    for st in (sys.stdout, sys.stderr):
        if hasattr(st, "reconfigure"):
            st.reconfigure(encoding="utf-8")
    sys.exit(main())
