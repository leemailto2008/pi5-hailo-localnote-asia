"""P184：逐字稿寫法稽核。找 e2e_*.json 裡「分數不變、但網頁上很難看」的標點與空白寫法 (日韓阿的切片接縫、逗號、空白)。

usage: python3 tools/e2e/punct_audit.py <根目錄…> [--json out.json] [--strict]
  --strict：a、b、c 任一類總數 > 0 結束碼 1；否則 0 (d、e 只計數、不影響)。

取文字：頂層 "transcript_live"，沒有 (或是 null) 就用 "transcript"。JSON 壞掉、空檔、不是物件、沒有文字、文字不是字串 → 跳過並計數。
語系 (依序，記下從哪一層來，表上「語系來源」欄)：
  1. metrics.asr_language (不是 auto 才用)；2. 頂層 "fixture" 欄 (例 meeting_ja_short；名稱沒有語系碼的 meeting_10min 等是中文，P184b)；3. 檔名；
  4. 上層目錄名 (近的先，到根目錄名為止，例 *_ja_short、ko、ar、ms)；5. 猜不到 → "unknown"。
  名稱用 [_ - . 空白] 切成字，第一個是語系碼 (zh yue ja ko ar ms es fr en；cmn 當 zh) 的就是。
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

LANGS = ("zh", "yue", "ja", "ko", "ar", "ms", "es", "fr", "en")
CHINESE = ("zh", "yue")
NON_ZH = ("ja", "ko", "ar", "ms", "es", "fr", "en")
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


def lang_from_name(name):
    """名稱 (檔名、目錄名、fixture 欄) → 語系碼或 None。"""
    for tok in re.split(r"[_\-.\s]+", name.lower()):
        tok = ALIAS.get(tok, tok)
        if tok in LANGS:
            return tok
    return None


def detect_lang(data, rel_path, root_name):
    """回傳 (語系, 來源)；來源是 metrics / fixture / filename / dir / none。"""
    m = data.get("metrics")
    v = m.get("asr_language") if isinstance(m, dict) else None
    if isinstance(v, str) and v.strip() and v.strip().lower() != "auto":
        base = re.split(r"[-_]", v.strip().lower())[0]
        base = ALIAS.get(base, base)
        return base, "metrics"
    fx = data.get("fixture")
    if isinstance(fx, str) and fx.strip():
        # P184b：有 fixture 欄就以它為準；名稱沒有語系碼 (meeting_10min、meeting_5min…) 照 repo 慣例是中文
        # (fixture json 沒有 lang 欄、stage_cer 預設 zh)，不再往下猜檔名／目錄 (bt_ko_suite/e2e_meeting_10min.json 原本被判成 ko)
        return lang_from_name(re.split(r"[/\\]", fx.strip())[-1]) or "zh", "fixture"
    parts = rel_path.split("/")
    lg = lang_from_name(parts[-1])
    if lg:
        return lg, "filename"
    for d in list(reversed(parts[:-1])) + [root_name]:
        lg = lang_from_name(d)
        if lg:
            return lg, "dir"
    return "unknown", "none"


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


EXCLUDE_DIRS = ("pt_tmp*",)   # 12-14：pytest 暫存 (--basetemp=.cc_scratch/pt_tmp_…) 裡的合成 e2e json 不算


def find_files(roots, exclude=EXCLUDE_DIRS):
    """[(根目錄, 相對路徑 (用 /))]，排序固定；目錄名符合 exclude (fnmatch) 的整個略過。"""
    import fnmatch
    out = []
    for root in roots:
        for dp, dns, fns in os.walk(root):
            dns[:] = sorted(d for d in dns if not any(fnmatch.fnmatch(d, pat) for pat in exclude))
            for fn in sorted(fns):
                if fn.startswith("e2e_") and fn.endswith(".json"):
                    rel = os.path.relpath(os.path.join(dp, fn), root).replace(os.sep, "/")
                    out.append((root, rel))
    return out


def audit(roots):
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
        lang, src = detect_lang(data, rel, root_name)
        counts, ex = audit_text(text, lang)
        rows.append({"file": f"{root_name}/{rel}", "lang": lang, "lang_source": src, "text_field": key,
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
    ap.add_argument("roots", nargs="+")
    ap.add_argument("--json", dest="json_out")
    ap.add_argument("--strict", action="store_true")
    a = ap.parse_args(argv)
    for r in a.roots:                       # P184b：路徑打錯時先警告 (同 outro_audit P183b)
        if not os.path.isdir(r):
            print(f"警告：根目錄不存在：{r}", file=sys.stderr)
    result = audit(a.roots)
    print(render(result))
    if a.json_out:
        with open(a.json_out, "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=1)
    return 1 if a.strict and strict_hit(result) else 0


if __name__ == "__main__":
    for st in (sys.stdout, sys.stderr):
        if hasattr(st, "reconfigure"):
            st.reconfigure(encoding="utf-8")
    sys.exit(main())
