#!/usr/bin/env python3
"""用語系的評分規則重算 e2e 結果的 CER (P162)：印出原本和新的 CER、改對和改錯的數量。只讀檔，不重跑辨識。

新的算法 (scoring.cer_num(ref, hyp, lang))：ko／ja／zh／yue 去掉參考稿「(拉丁字)」；ko／ja／yue 再把兩邊的數字寫法統一 (scoring.lang_num_norm)。
改對／改錯：參考稿的字，原本算錯、新的算對是「改對」；原本算對、新的算錯是「改錯」。連在一起的算一處。
被統一寫法的那一段 (서른두 → 32) 整段一起看：有任何一字錯就算錯。對齊有好幾種走法時，附近的字可能一起換邊，少數幾處要看例子判斷。

用法 (要 rapidfuzz、cn2an；建議也有 opencc)：
  python3 tools/e2e/rescore_lang.py <e2e_*.json…> --lang ko --fixture <fixture.json> [--show 10] [--json 輸出.json]
e2e json 要有 "transcript"；fixture 要有 "lines" ([[說話人, 文字], …])，和 e2e.py 用的同一份。讀不了的檔會列出來，最後回傳 1。
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import scoring  # noqa: E402
from stage_cer import align  # noqa: E402

LANGS = ("ko", "ja", "zh", "yue")


def _blocks(old, new):
    """舊、新正規化參考稿的對應：[(舊起, 舊迄, 新起, 新迄, 有沒有變)]。沒變的一字一塊，變了的一段一塊。"""
    from rapidfuzz.distance import Levenshtein
    ops = [[o.tag != "equal", o.src_start, o.src_end, o.dest_start, o.dest_end] for o in Levenshtein.opcodes(old, new)]
    merged = []
    for o in ops:              # 相連的改變併成一塊 (replace 後面接 delete)
        if merged and o[0] and merged[-1][0]:
            merged[-1][2], merged[-1][4] = o[2], o[4]
        else:
            merged.append(o)
    out = []
    for changed, a0, a1, b0, b1 in merged:
        if changed:
            out.append((a0, a1, b0, b1, True))
        else:
            out += [(a0 + k, a0 + k + 1, b0 + k, b0 + k + 1, False) for k in range(a1 - a0)]
    return out


def rescore(e2e_path, fixture_path, lang):
    with open(fixture_path, encoding="utf-8") as f:
        ref = " ".join(t for _, t in json.load(f)["lines"])
    with open(e2e_path, encoding="utf-8") as f:
        res = json.load(f)
    hyp = res.get("transcript")
    if not isinstance(hyp, str):
        raise ValueError("沒有 transcript")
    f = scoring.lang_num_norm(lang) if lang in scoring.CER_NUM_LANGS else (lambda t: t)
    r0, h0 = scoring.num_norm(ref), scoring.num_norm(hyp)
    r1, h1 = scoring.num_norm(f(scoring.strip_ref_paren_latin(ref, lang))), scoring.num_norm(f(hyp))
    ok0, pos0, ins0 = align(r0, h0)
    ok1, pos1, ins1 = align(r1, h1)
    counts = {"fixed": [0, 0, []], "broken": [0, 0, []]}
    last = None
    for a0, a1, b0, b1, _ in _blocks(r0, r1):
        was, now = all(ok0[a0:a1]), all(ok1[b0:b1])
        kind = None if was == now else ("fixed" if now else "broken")
        if kind:
            c = counts[kind]
            c[1] += max(a1 - a0, b1 - b0)
            if kind != last:
                c[0] += 1
                lo, hi, nlo, nhi = max(0, a0 - 6), min(len(r0), a1 + 6), max(0, b0 - 6), min(len(r1), b1 + 6)
                c[2].append({"ref": r0[lo:hi], "hyp": h0[pos0[lo]:pos0[hi]], "new_ref": r1[nlo:nhi], "new_hyp": h1[pos1[nlo]:pos1[nhi]]})
        last = kind
    return {"file": os.path.basename(e2e_path), "label": res.get("label") or "", "ref_chars": len(r0), "new_ref_chars": len(r1),
            "cer": scoring.cer(ref, hyp), "cer_num": scoring.cer_num(ref, hyp), "new": scoring.cer_num(ref, hyp, lang),
            "errors": scoring.levenshtein(r0, h0), "new_errors": scoring.levenshtein(r1, h1), "ins": ins0, "new_ins": ins1,
            "saved_cer_num": (res.get("transcript_eval") or {}).get("cer_num"),
            **{f"{k}_{n}": v for k, c in counts.items() for n, v in zip(("places", "chars", "examples"), c)}}


def main(argv=None):
    ap = argparse.ArgumentParser(description="用語系的評分規則重算 e2e 結果的 CER")
    ap.add_argument("e2e", nargs="+", help="e2e_*.json (可以多個，同一份 fixture)")
    ap.add_argument("--lang", required=True, choices=LANGS)
    ap.add_argument("--fixture", required=True)
    ap.add_argument("--show", type=int, default=5, help="改對、改錯各印幾個例子 (預設 5)")
    ap.add_argument("--json", default=None, help="另存完整結果 (含全部例子)")
    a = ap.parse_args(argv)
    for st in (sys.stdout, sys.stderr):          # Windows 的 cp950 印不出韓文
        if hasattr(st, "reconfigure"):
            st.reconfigure(encoding="utf-8")
    if scoring.cn2an is None:
        ap.error("沒有裝 cn2an，算不了 cer_num")
    rows, bad = [], 0
    for p in a.e2e:
        try:
            rows.append(rescore(p, a.fixture, a.lang))
        except (OSError, ValueError, KeyError) as e:
            bad += 1
            print(f"讀不了 {p}：{type(e).__name__}: {e}", file=sys.stderr)
    print("| 檔案 | label | 字數 (原→新) | CER 未統一 | CER 原本 (cer_num) | CER 新 | 錯字 (原→新) | 改對 (處／字) | 改錯 (處／字) | 多插字 (原→新) |")
    print("|---|---|---|---|---|---|---|---|---|---|")
    for d in rows:
        print(f"| {d['file']} | {d['label']} | {d['ref_chars']}→{d['new_ref_chars']} | {d['cer']:.2%} | {d['cer_num']:.2%} | {d['new']:.2%} | "
              f"{d['errors']}→{d['new_errors']} | {d['fixed_places']}／{d['fixed_chars']} | {d['broken_places']}／{d['broken_chars']} | {d['ins']}→{d['new_ins']} |")
    for d in rows:
        if d["saved_cer_num"] is not None and min(abs(d["saved_cer_num"] - d[k]) for k in ("cer_num", "new")) > 0.0001:   # P165 起 yue／ko 存的是新算法
            print(f"\n注意：{d['file']} 存的 cer_num 是 {d['saved_cer_num']:.2%}，和這裡算的 {d['cer_num']:.2%} 不同 (fixture 或程式版本不同？)")
        for key, name in (("fixed", "改對"), ("broken", "改錯")):
            for e in d[f"{key}_examples"][:a.show]:
                print(f"- {d['file']} {name}：參考「{e['ref']}」辨識「{e['hyp']}」→ 新：參考「{e['new_ref']}」辨識「{e['new_hyp']}」")
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(rows, f, ensure_ascii=False, indent=1)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
