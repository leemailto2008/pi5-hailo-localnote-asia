# -*- coding: utf-8 -*-
"""P58：用已存的即時翻譯 dump (LiveTranslator.dump()，*.live_tr.json) 量「譯文多出原文沒有的數字」偵測會標記哪些段。
不呼叫模型、不改任何東西。PC 用 .cc_scratch/ltr 的真實譯文跑，逐筆看標記的是不是真的多編 (誤攔率) 再決定要不要開
PI5_TRANSLATE_INVENTED_NUMBERS=log／keep。

用法：python tools/translate_invented_audit.py <*.live_tr.json 或資料夾…> [--show 50] [--json out.json]
"""
import argparse
import glob
import json
import os
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "code_dispatcher"))
sys.modules.setdefault("config", types.SimpleNamespace(DATA_DIR=os.path.join(ROOT, "tests", "_tmp_data")))
import transcript_translate as tt  # noqa: E402


def audit_dump(d, name="", repostfix=False):
    """一份 dump → (翻過的段數, [(段號, 原文, 譯文, 多出的數字)])。保留原文 (kept) 與照抄的段不算。
    repostfix=True：已存的譯文先用目前版本的 postfix 再處理一次 (P59：「晚上」被編成鐘點、週幾被翻成日期會在 postfix 改掉)，
    量的是「新版上線後還會剩多少」。"""
    n, hits = 0, []
    for i, s in enumerate(d.get("segments") or []):
        src, out, tgt = s.get("src") or "", s.get("out"), s.get("target") or "en"
        if not out or s.get("kept") or out == src:
            continue
        n += 1
        if repostfix:
            out = tt.postfix(src, out, tgt) or out
        inv = tt.invented_in_translation(src, out, tgt)
        if inv:
            hits.append({"file": name, "seg": i, "target": tgt, "src": src, "out": out, "invented": inv})
    return n, hits


_ANY_CLOCK = tt.re.compile(r"(\S+\s+)?(\S+\s+)?(" + tt._CLK + r")(?!\s*(?:hours?|hrs?|minutes?|mins?)\b)")


def clock_contexts(d, repostfix=False):
    """P62：原文只有「晚上」類、沒有鐘點的段，譯文裡每個鐘點前面的一兩個字 (確認 postfix 的前置詞涵蓋了真實資料的寫法)。
    回傳 [(前一個字, 前兩個字, 鐘點, 原文, 譯文)]。"""
    out = []
    for s in d.get("segments") or []:
        src, tr, tgt = s.get("src") or "", s.get("out"), s.get("target") or "en"
        if tgt != "en" or not tr or s.get("kept") or not tt._SRC_EVENING_RE.search(src) or tt._SRC_CLOCK_RE.search(src):
            continue
        if repostfix:
            tr = tt.postfix(src, tr, tgt) or tr
        for m in _ANY_CLOCK.finditer(tr):
            w1 = (m.group(2) or m.group(1) or "").strip().lower()
            w2 = ((m.group(1) or "") + (m.group(2) or "")).strip().lower() if m.group(2) else w1
            out.append((w1, w2, m.group(3), src, tr))
    return out


def iter_paths(args):
    for a in args:
        if os.path.isdir(a):
            yield from sorted(glob.glob(os.path.join(a, "**", "*.live_tr.json"), recursive=True))
        else:
            yield from sorted(glob.glob(a))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("paths", nargs="+")
    ap.add_argument("--show", type=int, default=50)
    ap.add_argument("--json", default=None)
    ap.add_argument("--postfix", action="store_true", help="已存的譯文先用目前版本的 postfix 再處理一次再判")
    ap.add_argument("--clock-contexts", action="store_true",
                    help="列出原文只有「晚上」類的段，譯文鐘點前面的字 (各寫法出現幾次)；配 --postfix 看改完還剩哪些")
    a = ap.parse_args(argv)
    total, hits, files, ctx = 0, [], 0, []
    for p in iter_paths(a.paths):
        try:
            with open(p, encoding="utf-8") as f:
                d = json.load(f)
        except (OSError, ValueError) as e:
            print(f"跳過 {p}：{e}")
            continue
        files += 1
        n, h = audit_dump(d, os.path.basename(p), repostfix=a.postfix)
        if a.clock_contexts:
            ctx += clock_contexts(d, repostfix=a.postfix)
        total += n
        hits += h
    print(f"{files} 份 dump、翻過的段 {total}，標記 {len(hits)} 段 ({len(hits) / max(total, 1):.2%})")
    for h in hits[:a.show]:
        print(f"- {h['file']}#{h['seg']} {h['invented']}\n    原文 {h['src'][:120]}\n    譯文 {h['out'][:160]}")
    if a.clock_contexts:
        from collections import Counter
        print(f"「晚上」類原文的譯文鐘點：{len(ctx)} 個；前一個字：")
        for w, c in Counter(x[0] for x in ctx).most_common():
            print(f"  {c:5d}  {w or '(句首)'}")
        for w1, w2, clk, src, tr in ctx[:a.show]:
            print(f"- [{w2} | {clk}] 原文 {src[:60]} | 譯文 {tr[:120]}")
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump({"files": files, "segments": total, "hits": hits}, f, ensure_ascii=False, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
