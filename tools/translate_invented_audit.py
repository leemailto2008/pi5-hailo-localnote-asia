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
    a = ap.parse_args(argv)
    total, hits, files = 0, [], 0
    for p in iter_paths(a.paths):
        try:
            with open(p, encoding="utf-8") as f:
                d = json.load(f)
        except (OSError, ValueError) as e:
            print(f"跳過 {p}：{e}")
            continue
        files += 1
        n, h = audit_dump(d, os.path.basename(p), repostfix=a.postfix)
        total += n
        hits += h
    print(f"{files} 份 dump、翻過的段 {total}，標記 {len(hits)} 段 ({len(hits) / max(total, 1):.2%})")
    for h in hits[:a.show]:
        print(f"- {h['file']}#{h['seg']} {h['invented']}\n    原文 {h['src'][:120]}\n    譯文 {h['out'][:160]}")
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump({"files": files, "segments": total, "hits": hits}, f, ensure_ascii=False, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
