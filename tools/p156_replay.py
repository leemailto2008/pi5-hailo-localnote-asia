# -*- coding: utf-8 -*-
"""P156：已存的即時翻譯 (原文, 譯文)，用兩個版本的 code_dispatcher/transcript_translate.py 各跑一次 postfix＋unit_ok＋多編檢查，比改變的段數。
給 PC 在 .228／PC 上確認：翻成英文 (中→英) 和英文原文翻中文 0 改變；外語原文翻中文的改變都是預期的 (數字詞、多編、韓日換算)。

版本 (兩個，第一個是基準)：
  --rev 名稱=git 版本      從 git 取那個版本的 transcript_translate.py (git show <rev>:code_dispatcher/transcript_translate.py)
  --file 名稱=路徑         直接讀某個 transcript_translate.py
  其他模組 (num_words、llm_backend、summary_utils…) 用目前工作目錄的 (新版要有 num_words.py)。
資料：路徑 (資料夾會遞迴找 *.json／*.jsonl)：任何深度、同時有 "src" 和 "out" (字串) 的物件都算一段，"target" 沒寫時照 live_translate.target_for
(auto) 判斷；out 等於 src (保留原文) 的段跳過 (沒有譯文可比)。去重。
用法 (repo 根目錄)：
  python3 tools/p156_replay.py --rev base=ce4e103 --file new=code_dispatcher/transcript_translate.py /dev/shm/localnote_state <其他資料夾…> \\
      --show 10 --json /home/pi/p156_replay.json
  python3 tools/p156_replay.py --self-test       # 合成的小資料，證明腳本能跑 (Mac)
英文譯文 (17,893 段) 也可以照舊用 .cc_scratch/ltr/replay_diff.py <base sha>；這支多看外語原文翻中文。
未在 Windows 驗證 (encoding 都明確指定 UTF-8、路徑輸出統一用 /)。
"""
import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "code_dispatcher"), ROOT]
sys.modules.setdefault("config", types.SimpleNamespace(DATA_DIR=os.path.join(ROOT, "tests", "_tmp_data"),
                                                       WHISPER_MODEL_SIZE="small", WHISPER_DEVICE="cpu",
                                                       WHISPER_COMPUTE_TYPE="int8", DEFAULT_TTS_VOICE="x"))
PATH = "code_dispatcher/transcript_translate.py"


def norm(p):
    return p.replace("\\", "/")


def load(name, kind, value):
    if kind == "rev":
        src = subprocess.run(["git", "-C", ROOT, "show", f"{value}:{PATH}"], check=True, capture_output=True,
                             encoding="utf-8").stdout
    else:
        with open(value, encoding="utf-8") as f:
            src = f.read()
    mod = types.ModuleType(f"p156_tt_{re.sub(r'[^0-9A-Za-z_]', '_', name)}")
    mod.__file__ = os.path.join(ROOT, PATH)
    sys.modules[mod.__name__] = mod
    exec(compile(src, f"{PATH}@{name}", "exec"), mod.__dict__)
    return mod


def segments(paths):
    files = []
    for p in paths:
        if os.path.isdir(p):
            for d, _ds, names in os.walk(p):
                files += [os.path.join(d, n) for n in sorted(names) if n.endswith((".json", ".jsonl"))]
        elif os.path.isfile(p):
            files.append(p)
    seen, out = set(), []

    def walk(o, src):
        if isinstance(o, dict):
            if isinstance(o.get("src"), str) and isinstance(o.get("out"), str):
                key = (o["src"].strip(), o["out"].strip(), o.get("target"))
                if key[0] and key[1] and key[0] != key[1] and key not in seen:
                    seen.add(key)
                    out.append((src, key[0], key[1], o.get("target")))
            for v in o.values():
                walk(v, src)
        elif isinstance(o, list):
            for v in o:
                walk(v, src)
    for fp in sorted(files):
        try:
            with open(fp, encoding="utf-8") as f:
                text = f.read()
        except (OSError, UnicodeDecodeError) as e:
            print(f"略過 {norm(fp)}：{e}", file=sys.stderr)
            continue
        docs = []
        if fp.endswith(".jsonl"):
            for line in text.splitlines():
                try:
                    docs.append(json.loads(line))
                except ValueError:
                    pass
        else:
            try:
                docs.append(json.loads(text))
            except ValueError as e:
                print(f"略過 {norm(fp)}：{e}", file=sys.stderr)
        for d in docs:
            walk(d, norm(fp))
    return out


def judge(mod, src, out, target):
    fixed = mod.postfix(src, out, target)
    return {"postfix": fixed, "ok": bool(mod.unit_ok(src, fixed, target)),
            "invented": mod.invented_in_translation(src, fixed, target)}


def category(new_mod, src, target):
    if target == "en":
        return "翻成英文"
    lang = new_mod.foreign_source_lang(src) if hasattr(new_mod, "foreign_source_lang") else None
    return f"外語原文翻中文 ({lang})" if lang else "英文／中文／其他原文翻中文"


def run(variants, paths, show=10, json_out=None, segs=None):
    (na, ka, va), (nb, kb, vb) = variants
    a, b = load(na, ka, va), load(nb, kb, vb)
    segs = segments(paths) if segs is None else segs
    import live_translate
    result = {"n": len(segs), "base": na, "new": nb, "by_category": {}}
    for src_file, src, out, target in segs:
        tgt = target or live_translate.target_for(src, "auto")
        ra, rb = judge(a, src, out, tgt), judge(b, src, out, tgt)
        cat = category(b, src, tgt)
        c = result["by_category"].setdefault(cat, {"n": 0, "ok_to_blocked": [], "blocked_to_ok": [], "postfix_changed": [],
                                                   "invented_changed": []})
        c["n"] += 1
        ex = {"file": src_file, "src": src, "out": out, "target": tgt, na: ra, nb: rb}
        if ra["ok"] and not rb["ok"]:
            c["ok_to_blocked"].append(ex)
        if rb["ok"] and not ra["ok"]:
            c["blocked_to_ok"].append(ex)
        if ra["postfix"] != rb["postfix"]:
            c["postfix_changed"].append(ex)
        if ra["invented"] != rb["invented"]:
            c["invented_changed"].append(ex)
    print(f"資料：{len(segs)} 段 (原文, 譯文)；{na}={ka}:{va} → {nb}={kb}:{vb}")
    for cat, c in sorted(result["by_category"].items()):
        print(f"\n== {cat}：{c['n']} 段 ==")
        for k, label in (("ok_to_blocked", "通過 → 擋下"), ("blocked_to_ok", "擋下 → 通過"), ("postfix_changed", "postfix 輸出不同"),
                         ("invented_changed", "多編清單不同")):
            print(f"  {label}：{len(c[k])}")
            for ex in c[k][:show]:
                print(f"    {ex['file']}\n      原文：{ex['src']}\n      譯文：{ex['out']}\n      {na}：{ex[na]}\n      {nb}：{ex[nb]}")
    if json_out:
        with open(json_out, "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=1)
        print(f"\n寫出 {norm(json_out)}")
    return result


SELF_TEST = [
    ("我們需要三十個座位。", "We need 30 seats.", "en"),
    ("第三個議題是招募，請黃專員負責。", "The third topic is hiring, and Specialist Huang is in charge.", "en"),
    ("We need thirty seats for the training.", "我們培訓需要三十個座位。", "zh"),
    ("Nous avons trente-deux personnes inscrites.", "我們有23人報名。", "zh"),
    ("Hay muchas personas inscritas en la lista.", "名單上有50人報名。", "zh"),
    ("예산은 3만 원입니다.", "預算是3萬韓元。", "zh"),
    ("3월 15일에 출시합니다.", "3月15日發布。", "zh"),
    ("三十二人が登録しました。", "有32人報名。", "zh"),
]


def self_test(variants):
    with tempfile.TemporaryDirectory(prefix="p156_replay_") as d:
        with open(os.path.join(d, "x.live_tr.json"), "w", encoding="utf-8") as f:
            json.dump({"segs": [{"src": s, "out": o, "target": t} for s, o, t in SELF_TEST]}, f, ensure_ascii=False)
        res = run(variants, [d], show=3, json_out=os.path.join(d, "out.json"))
    assert res["n"] == len(SELF_TEST)
    print("\nself-test OK")
    return res


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("paths", nargs="*")
    ap.add_argument("--rev", action="append", default=[])
    ap.add_argument("--file", action="append", default=[])
    ap.add_argument("--show", type=int, default=10)
    ap.add_argument("--json", default=None)
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args(argv)
    variants = [(v.split("=", 1)[0], "rev", v.split("=", 1)[1]) for v in args.rev] + \
               [(v.split("=", 1)[0], "file", v.split("=", 1)[1]) for v in args.file]
    if args.self_test:
        if len(variants) != 2:
            variants = [("base", "rev", "ce4e103"), ("new", "file", os.path.join(ROOT, PATH))]
        self_test(variants)
        return 0
    if len(variants) != 2 or not args.paths:
        ap.error("要兩個版本 (--rev／--file，第一個是基準) 和資料路徑")
    run(variants, args.paths, args.show, args.json)
    return 0


if __name__ == "__main__":
    sys.exit(main())
