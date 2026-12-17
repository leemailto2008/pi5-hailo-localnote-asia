#!/usr/bin/env python3
"""P183：片尾幻覺字樣稽核 (hailo_whisper.engine.strip_outro 拿掉的片段)。

usage: python3 tools/e2e/outro_audit.py <根目錄…> [--fixtures tools/e2e/fixtures] [--fleurs-tsv <test.tsv 或其資料夾>] [--json 輸出檔] [--strict]
輸入：
  根目錄 (一個以上)：遞迴找所有 *.json (不只 e2e_*.json：*.live_whisper.json 這類引擎原始輸出才有 wraw／raws，片尾字樣在這裡)，
    略過 audit_common.SKIP_DIRS 的目錄 (.git、.cc_scratch、__pycache__、pt_tmp*、node_modules；P211，pytest 暫存的合成 json 不算)。
    參數含 * ? [ 而且路徑不存在時自己 glob 展開 (P211，Windows 不展開)。取文字：頂層 "raws" (list[str])、"raw"；"slices" 裡每片的 "wraw"、"raw"、"text"。
    「slices」是整數 (片數) 時略過、不計跳過。同一個檔裡完全相同的字串只算一次 (raws 和 slices 常是同一段文字)。型別不對的欄位、壞掉或空的 JSON：跳過並計數，不 crash。
    各欄位都看 (wraw 有片尾字樣、raw 是拿掉後的，兩欄都看才知道拿掉幾次)，所以「輸出次數」的單位是「不同的文字段」，不是片；
    repeat_audit 要以片為單位，用它自己的 pieces_of (P211)，texts_of 的語意不變。結果 JSON 和 fixture 都用 utf-8-sig 讀 (容許 BOM)。
  --fixtures：每個 fixture 的 lines 當參考稿：每行要是長度 ≥ 2 的 list／tuple (取 [1]) 或有 "text" 的 dict，文字要是字串；
    其他算壞行、計數 (P211：字串清單原本取 l[1] 變成單字)，報表第一行顯示壞行數；預設 tools/e2e/fixtures。
  --fleurs-tsv：用 fleurs_fixture.read_tsv 讀 raw_transcription 當參考稿 (給 test.tsv 或它所在的資料夾；給的是別的檔名，例 dev.tsv，報錯、結束碼 2)。
結束碼：引擎匯入失敗 2；--strict 時參考稿有會被拿掉的片段或重建不一致 1。P211：根目錄全都不能用、掃到 0 個 JSON、或 0 句參考稿時
  stderr 寫原因；加 --strict 時結束碼 2 (CI 不會把「什麼都沒掃到」當成乾淨)，沒加照舊 0。
找片段：照 strip_outro 的順序 (LATIN → ZH → CJK → INTL)，每一組對「前面幾組套完後的文字」做 finditer，所以和實際拿掉的一致。
  驗證：依各組結果重建的文字 (含 strip_outro 的壓空白) 要等於 strip_outro(text)；不等就印警告並計數 (engine.py 以後改了會發現)。
輸出：Markdown 表 (組別｜輸出次數｜檔數｜參考稿次數｜例子)；參考稿裡被拿掉的片段 (應為 0＝誤刪風險) 醒目列出檔名、行號、片段。--json 輸出同樣內容。
引擎匯入失敗或缺名字：印清楚的錯誤 (缺哪個、repo 根目錄在哪)，結束碼 2。
"""
import argparse
import collections
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import audit_common  # noqa: E402
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
NEEDED = ("strip_outro", "_OUTRO_LATIN_RE", "_OUTRO_ZH_RE", "_OUTRO_CJK_RE", "_OUTRO_INTL_RE")
# 組別 (strip_outro 的套用順序) → (名字, 取代成什麼)
STAGES = (("latin", "_OUTRO_LATIN_RE", " "), ("zh", "_OUTRO_ZH_RE", ""), ("cjk", "_OUTRO_CJK_RE", ""), ("intl", "_OUTRO_INTL_RE", " "))
CTX = 30
TEXT_KEYS = ("wraw", "raw", "text")


def load_engine():
    """→ (模組, None) 或 (None, 錯誤訊息)。"""
    if REPO not in sys.path:
        sys.path.insert(0, REPO)
    try:
        import hailo_whisper.engine as eng
    except Exception as e:                      # noqa: BLE001  (什麼原因都要給清楚訊息)
        return None, f"無法匯入 hailo_whisper.engine：{type(e).__name__}: {e} (repo 根目錄：{REPO})"
    missing = [n for n in NEEDED if not hasattr(eng, n)]
    if missing:
        return None, f"hailo_whisper.engine 缺少：{', '.join(missing)} (repo 根目錄：{REPO})"
    return eng, None


def find_pieces(text, eng):
    """→ (片段 list[(組別, 起, 終, 片段)] (起終是該組輸入文字上的位置), 重建文字, 是否和 strip_outro 一致)。"""
    pieces, cur = [], text
    for name, attr, repl in STAGES:
        rx = getattr(eng, attr)
        out, last = [], 0
        for m in rx.finditer(cur):
            pieces.append((name, m.start(), m.end(), m.group(0), cur))
            out.append(cur[last:m.start()])
            out.append(repl)
            last = m.end()
        out.append(cur[last:])
        cur = "".join(out)
    rebuilt = cur if cur == text else re.sub(r"[ \t]{2,}", " ", cur).strip()
    return pieces, rebuilt, rebuilt == eng.strip_outro(text)


def example(piece):
    name, a, b, frag, src = piece
    return {"before": src[max(0, a - CTX):a], "piece": frag, "after": src[b:b + CTX]}


def texts_of(data):
    """JSON 物件 → (文字 list (檔內去重)，跳過的欄位數)。"""
    out, seen, skipped = [], set(), 0

    def add(v):
        nonlocal skipped
        if isinstance(v, str):
            if v and v not in seen:             # P211：set 判斷見過沒 (O(n))，list 保留順序
                seen.add(v)
                out.append(v)
        else:
            skipped += 1
    if not isinstance(data, dict):
        return out, 1
    if "raws" in data:
        if isinstance(data["raws"], list):
            for v in data["raws"]:
                add(v)
        else:
            skipped += 1
    if "raw" in data:
        add(data["raw"])
    if "slices" in data:
        if isinstance(data["slices"], list):
            for s in data["slices"]:
                if isinstance(s, dict):
                    for k in TEXT_KEYS:
                        if k in s:
                            add(s[k])
                else:
                    skipped += 1
        elif not (isinstance(data["slices"], int) and not isinstance(data["slices"], bool)):     # 整數＝片數 (P182 的 runs 就是)，不算壞欄位
            skipped += 1
    return out, skipped


def iter_json(roots):
    """遞迴找所有 *.json (用 / 的路徑，順序固定)；略過 audit_common.SKIP_DIRS 的目錄 (P211)。"""
    for root in roots:
        for d, files in audit_common.walk(root):
            for f in files:
                if f.endswith(".json"):
                    yield os.path.join(d, f).replace(os.sep, "/")


def fixture_refs(folder, stats=None):
    """→ [(來源名, 行號, 文字)]；來源名＝fixture 檔名。壞檔會被略過，數目放在第二個回傳值。
    P211：每行只收長度 ≥ 2 的 list／tuple (取 [1]) 或有 "text" 的 dict，文字要是字串；其他算壞行，給了 stats (dict) 就累加到 stats["bad_lines"]。
    lines 不是 list 算壞檔。"""
    refs, bad = [], 0
    if stats is not None:
        stats.setdefault("bad_lines", 0)
    if not os.path.isdir(folder):
        return refs, 1
    for f in sorted(os.listdir(folder)):
        if not f.endswith(".json"):
            continue
        try:
            with open(os.path.join(folder, f), encoding="utf-8-sig") as fh:    # P210：容許 BOM
                fx = json.load(fh)
            lines = fx["lines"]
            if not isinstance(lines, list):
                raise TypeError("lines 不是 list")
            good = []
            for k, l in enumerate(lines, 1):
                if isinstance(l, (list, tuple)) and len(l) >= 2:
                    t = l[1]
                elif isinstance(l, dict) and "text" in l:
                    t = l["text"]
                else:
                    t = None
                if isinstance(t, str):
                    good.append((f, k, t))
                elif stats is not None:
                    stats["bad_lines"] += 1
            refs.extend(good)
        except (OSError, ValueError, KeyError, TypeError, IndexError):
            bad += 1
    return refs, bad


def tsv_refs(path):
    import fleurs_fixture
    if not os.path.isdir(path) and os.path.basename(path) != "test.tsv":     # P211：給 dev.tsv 原本默默讀同資料夾的 test.tsv
        raise ValueError(f"--fleurs-tsv 要給 test.tsv 或它所在的資料夾：{path}")
    folder = path if os.path.isdir(path) else os.path.dirname(os.path.abspath(path))
    return [(os.path.basename(folder.rstrip("/\\")) + "/test.tsv", k, r["text"]) for k, r in enumerate(fleurs_fixture.read_tsv(folder), 1)]


def audit(roots, fixtures, fleurs_tsv, eng):
    groups = {n: {"count": 0, "files": set(), "dirs": set(), "ref_count": 0, "examples": [], "snippets": collections.Counter()} for n, _, _ in STAGES}
    res = {"files": 0, "texts": 0, "skipped": 0, "mismatch": 0, "mismatch_examples": [], "ref_hits": [], "refs": 0}
    for path in iter_json(roots):
        res["files"] += 1
        try:
            with open(path, encoding="utf-8-sig") as fh:    # P210：容許 BOM
                data = json.load(fh)
        except (OSError, ValueError):
            res["skipped"] += 1
            continue
        texts, sk = texts_of(data)
        res["skipped"] += sk
        for t in texts:
            res["texts"] += 1
            pieces, rebuilt, same = find_pieces(t, eng)
            if not same:
                res["mismatch"] += 1
                if len(res["mismatch_examples"]) < 3:
                    res["mismatch_examples"].append({"file": path, "text": t[:120]})
            for p in pieces:
                g = groups[p[0]]
                g["count"] += 1
                g["files"].add(path)
                g["dirs"].add(os.path.dirname(path))
                g["snippets"][p[3].strip()] += 1
                if len(g["examples"]) < 3:
                    g["examples"].append(example(p))
    stats = {"bad_lines": 0}
    refs, bad_fx = fixture_refs(fixtures, stats) if fixtures else ([], 0)
    res["skipped"] += bad_fx + stats["bad_lines"]
    if stats["bad_lines"]:                      # P211：只在有壞行時多這個鍵 (原有 --json 的鍵不變)
        res["ref_bad_lines"] = stats["bad_lines"]
    if fleurs_tsv:
        refs += tsv_refs(fleurs_tsv)
    for src, ln, t in refs:
        res["refs"] += 1
        pieces, _, same = find_pieces(t, eng)
        if not same:
            res["mismatch"] += 1
        for p in pieces:
            groups[p[0]]["ref_count"] += 1
            res["ref_hits"].append({"file": src, "line": ln, "group": p[0], "piece": p[3].strip(), "context": example(p)})
    res["groups"] = {n: {"count": g["count"], "files": len(g["files"]), "dirs": len(g["dirs"]), "ref_count": g["ref_count"],
                         "snippets": dict(g["snippets"].most_common()), "examples": g["examples"]} for n, g in groups.items()}
    return res


def one_line(s):
    return re.sub(r"\s", " ", s).replace("|", "\\|")     # P211：\r 也換 (同 punct_audit._example)，CRLF 不會蓋掉主控台那一行


def render(res):
    L = [f"掃描 {res['files']} 個 JSON、{res['texts']} 段輸出文字、{res['refs']} 句參考稿；跳過 {res['skipped']} 個檔或欄位"
         + (f" (其中參考稿壞行 {res['ref_bad_lines']} 行)" if res.get("ref_bad_lines") else "") + "。", "",
         "| 組別 | 輸出次數 | 檔數 | 目錄數 | 參考稿次數 | 例子 |", "|---|---|---|---|---|---|"]
    for n, g in res["groups"].items():
        ex = "<br>".join(one_line(f"…{e['before']}【{e['piece']}】{e['after']}…") for e in g["examples"]) or "-"
        L.append(f"| {n} | {g['count']} | {g['files']} | {g['dirs']} | {g['ref_count']} | {ex} |")
    L.append("")
    if res["ref_hits"]:
        L.append(f"!!! 警告：參考稿裡有 {len(res['ref_hits'])} 處會被 strip_outro 拿掉 (誤刪風險) !!!")
        for h in res["ref_hits"]:
            L.append(f"  - {h['file']}:{h['line']} [{h['group']}] 「{one_line(h['piece'])}」 … {one_line(h['context']['before'])}【{one_line(h['piece'])}】{one_line(h['context']['after'])}")
    else:
        L.append("參考稿裡被拿掉的片段：0 處。")
    if res["mismatch"]:
        L.append(f"!!! 警告：{res['mismatch']} 段文字依各組重建的結果和 strip_outro 不一致 (engine.py 的拿法可能改了) !!!")
    else:
        L.append("重建結果和 strip_outro 一致：全部相同。")
    return "\n".join(L)


def main(argv=None):
    ap = argparse.ArgumentParser(description="片尾幻覺字樣稽核")
    ap.add_argument("roots", nargs="+")
    ap.add_argument("--fixtures", default=os.path.join(HERE, "fixtures"))
    ap.add_argument("--fleurs-tsv")
    ap.add_argument("--json", dest="json_out")
    ap.add_argument("--strict", action="store_true", help="參考稿有會被拿掉的片段、或重建和 strip_outro 不一致時結束碼 1 (給 CI 用)")
    a = ap.parse_args(argv)
    # P183b：路徑打錯時原本只會看到「0 個 JSON／0 句參考稿」，這裡先警告；P211：萬用字元自己展開
    import punct_audit
    dirs = punct_audit.usable_roots(a.roots)
    if not os.path.isdir(a.fixtures):
        print(f"警告：fixtures 目錄不存在：{a.fixtures}", file=sys.stderr)
    eng, err = load_engine()
    if err:
        print(f"錯誤：{err}", file=sys.stderr)
        return 2
    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    try:
        res = audit(dirs, a.fixtures, a.fleurs_tsv, eng)
    except (OSError, ValueError) as e:
        print(f"錯誤：{e}", file=sys.stderr)
        return 2
    print(render(res))
    if a.json_out:
        with open(a.json_out, "w", encoding="utf-8") as f:
            json.dump(res, f, ensure_ascii=False, indent=1)
    reasons = [r for r in (punct_audit.no_files_reason(dirs, res["files"], "JSON"),
                           None if res["refs"] else "0 句參考稿 (fixtures 目錄不存在、沒有 fixture，或全是壞檔)") if r]
    for r in reasons:
        print(("錯誤：" if a.strict else "警告：") + r + ("（--strict：結束碼 2）" if a.strict else ""), file=sys.stderr)
    if a.strict and reasons:
        return 2
    if a.strict and (res["ref_hits"] or res["mismatch"]):
        return 1
    return 0


if __name__ == "__main__":
    for st in (sys.stdout, sys.stderr):
        if hasattr(st, "reconfigure"):
            st.reconfigure(encoding="utf-8")
    sys.exit(main())
