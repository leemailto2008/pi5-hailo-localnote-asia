#!/usr/bin/env python3
"""P174：A/B 切法的成對比較表，和 refine 結果的 cer_num／cpCER。只用標準函式庫 (沒有 scipy：標準差、t 值自己算)。

一、PS 行 (PC 量測輸出，可以給好幾個 .out；「-」讀 stdin)：
    PS <名稱> <擾動> <A|B|C> RESLICE … cer_num X wer Y
  解析很寬鬆：欄位間空白數不拘、前面可以有時間戳記等字、多出的欄位略過；cer_num／wer 後面可以是空白、= 或 : ，值可以是 0.0512 或 5.12%。
  同一個 (名稱, 擾動, 切法) 出現多次時取最後一行 (stderr 說重複幾筆)。
  對每份測資、每一組「左:右」印成對差 (左−右，負＝左邊誤差較低、較好)：平均 ± 標準差 (樣本標準差，n−1)、t 值 (平均／(標準差／√n))、左邊較好的場數、每個擾動的差。
  場數不足 (n<2) 或標準差 0 時 t 印 n/a。
  量法 (--metric auto)：先看行裡的 lang=xx (PC 的實際行有)：zh／ja／ko／yue／cmn (含 zh-TW、zh_cn 這種寫法) 用 cer_num，其他語系用 wer；
  同一份測資的各行 lang= 不一致時印警告、用多數；整份測資都沒有 lang= 才看名稱 (有 zh／ja／ko／yue／cmn 這種字，以 _ - 數字 . 分開) ；缺那一欄就用另一欄。
  略過的行：被打斷的 (PS … RESLICE STOP …) 和其他不是 PS 結果的行 (例 [pslice2 …]、ffmpeg 錯誤、PSLICE2 DONE) 各幾行，印在 stderr (空行不算)。
  FLEURS 原音那場有時不在 .out 而在 JSON (欄位 cer_num、wer，可選 lang)：--json-runs 檔…；名稱、擾動、切法從檔名取：
    <名稱>_<切法>_chunk<數字>[_任何字].json，例 fslice1211/fleurs_es_A_chunk55.json → 名稱 fleurs_es、切法 A、擾動 orig (--json-pert 改)；
    fleurs_fr_B_chunk8_split.json → 名稱 fleurs_fr、切法 B。檔名對不上時印錯誤 (含檔名)、最後回傳 1，不會悄悄略過；改用用 --json-name／--json-arm (--json-pert) 指定 (一次給的檔共用)。重複時取最後 (JSON 在 .out 之後讀)，stderr 說明。
  單位：.out、JSON 的值一律當比例 (帶 % 的在解析時已除以 100；wer 本來就可以 >1，所以不能靠「值有沒有 >1」猜)，差和標準差乘 100、印百分點兩位小數。
  輸入真的已經是百分比 (例 5.04 代表 5.04%) 時才給 --unit pct (不乘)。(P174c：auto 原本看全部資料最大值，有一場 wer >1 整張表就不乘 100。)
  --pairs 預設 A:B,C:B (PC 的用法：A＝3–7 s、B＝4–9.5 s 切兩半 (多數語系現行)、C＝不切)，例 --pairs A:C。

二、refine 結果 json (--refine 檔… --fixture fixture.json [--lang zh])：每檔印整份 cer_num 和 cpCER (scoring.cp_cer：說話人分沒分對都算)、說話人數。
  json 要有 "sentences" (每句 speaker、text)；外面再包一層 "result" 也行。

用法：
  python3 tools/e2e/ab_table.py pslice1211.out pslice1212.out [--pairs A:B,C:B] [--metric auto|cer_num|wer] [--unit auto|frac|pct]
  python3 tools/e2e/ab_table.py --refine refine_last.json … --fixture tools/e2e/fixtures/meeting_10min.json
  python3 tools/e2e/ab_table.py --self-test
"""
import argparse
import json
import math
import os
import re
import statistics
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

CJK_TOKENS = {"zh", "ja", "ko", "yue", "cmn"}
_PS_RE = re.compile(r"(?<!\S)PS\s+(\S+)\s+(\S+)\s+(\S+)(?:\s+(.*))?$")
_VAL = r"[=:\s]\s*([0-9]*\.?[0-9]+(?:[eE][-+]?\d+)?)\s*(%?)"
_CER_RE = re.compile(r"(?<![\w])cer_num" + _VAL)
_WER_RE = re.compile(r"(?<![\w])wer(?![\w])" + _VAL)
_LANG_RE = re.compile(r"(?<![\w])lang=([A-Za-z][\w-]*)")
_JSON_NAME_RE = re.compile(r"^(?P<name>.+?)_(?P<arm>[A-Za-z0-9])_chunk\d+(?:\.\d+)?(?:_.*)?$")


def _value(rx, rest):
    m = rx.search(rest)
    if not m:
        return None
    v = float(m.group(1))
    return v / 100 if m.group(2) else v


def parse_line(line):
    """一行 PS 輸出 → {"name", "pert", "arm", "cer_num", "wer"} (沒有的欄是 None)；不是 PS 行或沒有 cer_num／wer 回傳 None。"""
    m = _PS_RE.search(line.strip())
    if not m:
        return None
    rest = m.group(4) or ""
    cer, wer = _value(_CER_RE, rest), _value(_WER_RE, rest)
    if cer is None and wer is None:
        return None
    lm = _LANG_RE.search(rest)
    return {"name": m.group(1), "pert": m.group(2), "arm": m.group(3), "cer_num": cer, "wer": wer, "lang": lm.group(1).lower() if lm else None}


def classify_line(line):
    """一行是什麼：'blank'、'ps' (有結果)、'stop' (PS … RESLICE STOP …，被打斷)、'other' (其他不是 PS 結果的行)。"""
    t = line.strip()
    if not t:
        return "blank"
    if parse_line(t):
        return "ps"
    m = _PS_RE.search(t)
    if m and re.match(r"RESLICE\s+STOP\b", m.group(4) or ""):
        return "stop"
    return "other"


def pair_stats(diffs):
    """成對差的統計：n、mean、sd (樣本標準差)、t、better (差 < 0 的場數)、worse (差 > 0)、tie (差 = 0)；n<2 或 sd=0 時 sd／t 是 None。
    worse／tie：「只採用變好且不變差」要看有沒有變差的場 (P174d，12-13)。"""
    n = len(diffs)
    out = {"n": n, "mean": statistics.mean(diffs) if n else None, "sd": None, "t": None, "better": sum(d < 0 for d in diffs),
           "worse": sum(d > 0 for d in diffs), "tie": sum(d == 0 for d in diffs)}
    if n >= 2:
        sd = statistics.stdev(diffs)
        out["sd"] = sd
        if sd > 0:
            out["t"] = out["mean"] / (sd / math.sqrt(n))
    return out


def metric_for(name, metric, lang=None):
    """量法：--metric 指定的；auto 先看 lang (zh／ja／ko／yue／cmn，含 zh-TW、zh_cn)，沒有 lang 才看名稱。"""
    if metric != "auto":
        return metric
    if lang:
        return "cer_num" if re.split(r"[-_]", lang.lower())[0] in CJK_TOKENS else "wer"
    toks = [t for t in re.split(r"[_\-.\d]+", name.lower()) if t]
    return "cer_num" if toks and (toks[0] in CJK_TOKENS or CJK_TOKENS & set(toks)) else "wer"


def read_runs(paths, stats=None):
    """{(名稱, 擾動, 切法): 一行}，另回傳 (讀不了的檔數, 重複筆數, 讀到的 PS 行數)。stats (dict) 會加上 stop、other (略過的行數)。"""
    runs, bad, dup, n = {}, 0, 0, 0
    stats = stats if stats is not None else {}
    stats.setdefault("stop", 0)
    stats.setdefault("other", 0)
    for p in paths:
        try:
            if p == "-":
                text = sys.stdin.read()
            else:
                with open(p, encoding="utf-8-sig", errors="replace") as f:
                    text = f.read()
        except OSError as e:
            print(f"讀不了 {p}：{type(e).__name__}: {e}", file=sys.stderr)
            bad += 1
            continue
        for line in text.splitlines():
            kind = classify_line(line)
            if kind in ("stop", "other"):
                stats[kind] += 1
            if kind == "ps":
                r = parse_line(line)
                n += 1
                key = (r["name"], r["pert"], r["arm"])
                dup += key in runs
                r["src"] = p
                runs[key] = r
    return runs, bad, dup, n


def read_json_runs(paths, runs, name=None, pert="orig", arm=None):
    """FLEURS 原音那場的 JSON (cer_num、wer，可選 lang) 併進 runs；回傳 (讀不了的檔數, 重複筆數)。"""
    bad, dup = 0, 0
    for p in paths:
        try:
            with open(p, encoding="utf-8-sig") as f:
                d = json.load(f)
            if not isinstance(d, dict):
                raise ValueError("不是物件")
            base = os.path.splitext(os.path.basename(p))[0]
            m = _JSON_NAME_RE.match(base)
            nm = name or (m.group("name") if m else None)
            am = arm or (m.group("arm") if m else None)
            if not nm or not am:
                raise ValueError("檔名不是 <名稱>_<切法>_chunk<數字>.json，請用 --json-name 和 --json-arm 指定")
            cer, wer = d.get("cer_num"), d.get("wer")
            if not isinstance(cer, (int, float)) and not isinstance(wer, (int, float)):
                raise ValueError("沒有 cer_num 也沒有 wer")
            lang = d.get("lang")
            key = (nm, pert, am)
            if key in runs:
                dup += 1
                print(f"重複：{p} 和 {runs[key].get('src', '?')} 都是 {nm} {pert} {am}，取 {p} (最後讀的)", file=sys.stderr)
            runs[key] = {"src": p, "name": nm, "pert": pert, "arm": am, "lang": lang.lower() if isinstance(lang, str) else None,
                         "cer_num": float(cer) if isinstance(cer, (int, float)) else None,
                         "wer": float(wer) if isinstance(wer, (int, float)) else None}
        except (OSError, ValueError) as e:
            print(f"讀不了 {p}：{type(e).__name__}: {e}", file=sys.stderr)
            bad += 1
    return bad, dup


def name_langs(runs):
    """{名稱: lang}：各行 lang= 取多數；不一致印警告。沒有 lang= 的名稱不在裡面。"""
    from collections import Counter
    votes = {}
    for (name, _, _), r in runs.items():
        if r.get("lang"):
            votes.setdefault(name, Counter())[r["lang"]] += 1
    out = {}
    for name, c in votes.items():
        out[name] = c.most_common(1)[0][0]
        if len(c) > 1:
            print(f"警告：{name} 各行的 lang= 不一致 ({', '.join(f'{k}×{v}' for k, v in c.most_common())})，用多數的 {out[name]}", file=sys.stderr)
    return out


def _scale(runs, unit):
    """差乘幾倍變成百分點：值是比例 (預設，auto＝frac) 乘 100；--unit pct (輸入已經是百分比) 不乘。不看資料內容猜 (wer 可以 >1)。"""
    return 1.0 if unit == "pct" else 100.0


def _f(v, fmt):
    return "n/a" if v is None else format(v, fmt)


def table(runs, pairs, metric, unit):
    """印表；回傳列數 (有資料的組合)。"""
    k = _scale(runs, unit)
    names = sorted({r[0] for r in runs})
    langs = name_langs(runs)
    print(f"成對差＝左−右，單位：{'百分點' if k == 100.0 else '百分點 (輸入已是百分比，不乘)'}；負＝左邊誤差較低 (較好)；t＝平均／(標準差／√n)")
    print("| 測資 | 比較 | 量法 | 場數 | 平均差 | 標準差 | t | 左邊較好 | 每場 |\n|---|---|---|---|---|---|---|---|---|")
    rows = 0
    for name in names:
        for left, right in pairs:
            m = metric_for(name, metric, langs.get(name))
            perts = sorted({p for (n, p, a) in runs if n == name and a == left} & {p for (n, p, a) in runs if n == name and a == right})
            if not perts:
                print(f"| {name} | {left}−{right} | {m} | 0 | 沒有 {left}、{right} 都有的擾動 | | | | |")
                continue
            ds = []
            for p in perts:
                a, b = runs[(name, p, left)], runs[(name, p, right)]
                key = m if a.get(m) is not None and b.get(m) is not None else ("wer" if m == "cer_num" else "cer_num")
                if a.get(key) is None or b.get(key) is None:
                    continue
                ds.append((p, (a[key] - b[key]) * k))
            if not ds:
                continue
            s = pair_stats([d for _, d in ds])
            each = " ".join(f"{p}:{d:+.2f}" for p, d in ds)
            print(f"| {name} | {left}−{right} | {m} | {s['n']} | {_f(s['mean'], '+.2f')} | {_f(s['sd'], '.2f')} | {_f(s['t'], '+.2f')} | "
                  f"{s['better']}/{s['n']} (差 {s['worse']}、平 {s['tie']}) | {each} |")
            rows += 1
    return rows


def _json(path):
    with open(path, encoding="utf-8-sig") as f:
        return json.load(f)


def refine_table(files, fixture_path, lang):
    import scoring
    fx = _json(fixture_path)
    lines = fx["lines"]
    lang = lang or fx.get("lang") or None
    spaced = (fx.get("lang") or "zh") not in getattr(scoring, "_NO_SPACE_LANGS", ())
    sep = " " if spaced else ""
    ref = sep.join(t for _, t in lines)
    print("| 檔案 | cer_num | cpCER | 參考說話人 | 辨識說話人 |\n|---|---|---|---|---|")
    bad = 0
    for p in files:
        try:
            d = _json(p)
            if isinstance(d, dict) and "sentences" not in d and isinstance(d.get("result"), dict):
                d = d["result"]
            sents = d["sentences"]
            if not isinstance(sents, list):
                raise ValueError("sentences 不是清單")
            hyp = sep.join(scoring._sent_fields(s)[1] for s in sents)
            c = scoring.cer_num(ref, hyp, lang)
            cp = scoring.cp_cer_detail(lines, sents, lang)
        except (OSError, ValueError, KeyError, TypeError) as e:
            print(f"讀不了 {p}：{type(e).__name__}: {e}", file=sys.stderr)
            bad += 1
            continue
        if cp is None:
            print("沒有裝 cn2an，算不了 cer_num／cpCER", file=sys.stderr)
            return 1
        print(f"| {os.path.basename(p)} | {c:.2%} | {cp['cer']:.2%} | {cp['n_ref_speakers']} | {cp['n_hyp_speakers']} |")
    return 1 if bad else 0


def self_test():
    import io
    import contextlib
    a = [0.10, 0.12, 0.11, 0.13, 0.14]
    b = [0.12, 0.15, 0.11, 0.16, 0.20]
    rows = [f"PS es_short p{i} {arm} RESLICE x cer_num 0.5 wer {v}" for i in range(5) for arm, v in (("A", a[i]), ("B", b[i]))]
    runs = {}
    for r in map(parse_line, rows):
        runs[(r["name"], r["pert"], r["arm"])] = r
    s = pair_stats([x - y for x, y in zip(a, b)])
    ok = s["n"] == 5 and s["better"] == 4 and abs(s["mean"] + 0.028) < 1e-9 and abs(s["sd"] - 0.0216795) < 1e-6 and abs(s["t"] + 2.8882) < 1e-3
    ok &= pair_stats([0.1])["t"] is None and pair_stats([0.1, 0.1])["t"] is None
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        n = table(runs, [("A", "B")], "auto", "auto")
    ok &= n == 1 and "-2.80" in buf.getvalue() and "-2.89" in buf.getvalue() and "4/5" in buf.getvalue()
    print("self-test " + ("OK" if ok else "FAIL"))
    return 0 if ok else 1


def main(argv=None):
    ap = argparse.ArgumentParser(description="A/B 切法成對比較表 (PS 行)，或 refine json 的 cer_num／cpCER")
    ap.add_argument("files", nargs="*", help="PS 行的 .out 檔 (-＝stdin)")
    ap.add_argument("--pairs", default="A:B,C:B", help="左:右，逗號分開 (預設 A:B,C:B)")
    ap.add_argument("--metric", choices=("auto", "cer_num", "wer"), default="auto")
    ap.add_argument("--unit", choices=("auto", "frac", "pct"), default="auto",
                    help="auto／frac＝輸入是比例、差乘 100 印百分點 (預設)；pct＝輸入已經是百分比、不乘")
    ap.add_argument("--json-runs", nargs="+", default=[], metavar="JSON", help="FLEURS 原音那場的 JSON (cer_num、wer)，檔名 <名稱>_<切法>_chunk<數字>.json")
    ap.add_argument("--json-name", default=None, help="--json-runs 的名稱 (檔名不合格式時)")
    ap.add_argument("--json-arm", default=None, help="--json-runs 的切法 (檔名不合格式時)")
    ap.add_argument("--json-pert", default="orig", help="--json-runs 的擾動名 (預設 orig)")
    ap.add_argument("--refine", nargs="+", default=None, metavar="REFINE_JSON", help="refine 結果 json (要 --fixture)")
    ap.add_argument("--fixture", default=None)
    ap.add_argument("--lang", default=None, help="refine 模式的語系 (預設用 fixture 的 lang)")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args(argv)
    for st in (sys.stdout, sys.stderr):
        if hasattr(st, "reconfigure"):
            st.reconfigure(encoding="utf-8")
    if a.self_test:
        return self_test()
    if a.refine:
        if not a.fixture:
            ap.error("--refine 要給 --fixture")
        try:
            return refine_table(a.refine, a.fixture, a.lang)
        except (OSError, ValueError, KeyError) as e:
            print(f"讀不了 fixture：{type(e).__name__}: {e}", file=sys.stderr)
            return 1
    if not a.files and not a.json_runs:
        ap.error("請給 .out 檔、--json-runs 或 --refine")
    try:
        pairs = [tuple(p.split(":", 1)) for p in a.pairs.split(",") if p]
        if not pairs or any(len(p) != 2 or not p[0] or not p[1] for p in pairs):
            raise ValueError
    except ValueError:
        ap.error("--pairs 格式是 左:右[,左:右…]")
    stats = {}
    runs, bad, dup, n = read_runs(a.files, stats)
    if a.json_runs:
        jbad, jdup = read_json_runs(a.json_runs, runs, a.json_name, a.json_pert, a.json_arm)
        bad, dup = bad + jbad, dup + jdup
    if stats["stop"] or stats["other"]:
        print(f"略過的行：被打斷 (RESLICE STOP) {stats['stop']} 行、其他不是 PS 結果的行 {stats['other']} 行；讀到 PS 結果 {n} 行", file=sys.stderr)
    if dup:
        print(f"重複 {dup} 筆 (同名稱、擾動、切法)：取最後一行 (JSON 在 .out 之後讀，所以 JSON 優先)", file=sys.stderr)
    if not runs:
        print("沒有讀到任何 PS 行", file=sys.stderr)
        return 1
    table(runs, pairs, a.metric, a.unit)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
