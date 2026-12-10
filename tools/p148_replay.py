# -*- coding: utf-8 -*-
"""P148：同一批 Whisper 原始輸出，用不同版本的 hailo_whisper/engine.py 各跑一次 postprocess_transcript，比改變的片數和例子。
給 PC 在 .228 比 P148 的修正 (反例 3、4、6a、6b) 修前／修後，以及 6(a)、6(b) 兩個版本之間。不用 Pi 以外的東西、不用 LLM、不用 NPU。

版本 (至少兩個，第一個當基準)：
  --rev 名稱=git 版本      從 git 取那個版本的 hailo_whisper/engine.py (git show <rev>:hailo_whisper/engine.py)
  --file 名稱=路徑         直接讀某個 engine.py
  其他模組 (summary_utils、fix_meeting_terms 用到的) 用目前工作目錄的。
資料：路徑 (資料夾會遞迴找 *.json／*.jsonl)；收法同 tools/risk_options_replay.py (P79)：任何深度、key 是 raws／raw_text／wraw／raw 的字串，
去前後空白後去重；postprocess_transcript 不帶語系 (同 r1_ab.py／stage_cer)。

用法 (repo 根目錄，.228)：
  python3 tools/p148_replay.py --rev base=ce4e103 --rev a=<6a 那一版> --rev b=<6b 那一版> \\
      /home/pi/hailo550 /home/pi/ln_e2e /home/pi/fleurs --show 15 --json /home/pi/p148_replay.json
  python3 tools/p148_replay.py --self-test      # 合成的小資料 (暫存資料夾，跑完自動清掉)，證明腳本能跑 (Mac)
輸出：每個版本和基準比，改變的片數、依規則分類 (英文片尾字樣、中文片尾字樣、逗號、其他) 的片數與例子；版本兩兩之間不同的片數與例子。
注意：P148 反例 5 (切兩半每一半先去片尾字樣) 改的是切兩半的迴圈，存下的原始輸出是兩半接起來的，看不到切點，這支腳本量不到；
要用 .cc_scratch/hailo550/reslice_replay.py 那類同母帶重放。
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
sys.path[:0] = [os.path.join(ROOT, "code_dispatcher"), ROOT, os.path.join(ROOT, "tools")]
sys.modules.setdefault("config", types.SimpleNamespace(DATA_DIR=os.path.join(ROOT, "tests", "_tmp_data"),
                                                       WHISPER_MODEL_SIZE="small", WHISPER_DEVICE="cpu",
                                                       WHISPER_COMPUTE_TYPE="int8", DEFAULT_TTS_VOICE="x"))
from risk_options_replay import stt_strings  # noqa: E402  (P79 的收法，同一份程式)

ENGINE_PATH = "hailo_whisper/engine.py"


def norm(p):
    return p.replace("\\", "/")


# ---------- 版本 ----------
def engine_source(kind, value):
    if kind == "rev":
        return subprocess.run(["git", "-C", ROOT, "show", f"{value}:{ENGINE_PATH}"], check=True, capture_output=True,
                              encoding="utf-8").stdout
    with open(value, encoding="utf-8") as f:
        return f.read()


def load_engine(name, kind, value):
    """把某個版本的 engine.py 載成獨立的模組 (不影響 hailo_whisper.engine)。"""
    src = engine_source(kind, value)
    mod = types.ModuleType(f"p148_engine_{re.sub(r'[^0-9A-Za-z_]', '_', name)}")
    mod.__file__ = os.path.join(ROOT, ENGINE_PATH)
    sys.modules[mod.__name__] = mod
    exec(compile(src, f"{ENGINE_PATH}@{name}", "exec"), mod.__dict__)
    return mod


def parse_variant(s, kind):
    if "=" not in s:
        raise argparse.ArgumentTypeError(f"要寫成 名稱=值：{s}")
    name, value = s.split("=", 1)
    return name.strip(), kind, value.strip()


# ---------- 資料 ----------
def collect(paths):
    """[(來源, raw)]，去重。"""
    seen, out, files = set(), [], []
    for p in paths:
        if os.path.isdir(p):
            for d, _dirs, names in os.walk(p):
                files += [os.path.join(d, n) for n in sorted(names) if n.endswith((".json", ".jsonl"))]
        elif os.path.isfile(p):
            files.append(p)
    for fp in sorted(files):
        try:
            with open(fp, encoding="utf-8") as f:
                text = f.read()
        except (OSError, UnicodeDecodeError) as e:
            print(f"略過 {norm(fp)}：{e}", file=sys.stderr)
            continue
        objs = []
        if fp.endswith(".jsonl"):
            for line in text.splitlines():
                line = line.strip()
                if line:
                    try:
                        objs.append(json.loads(line))
                    except ValueError:
                        pass
        else:
            try:
                objs.append(json.loads(text))
            except ValueError as e:
                print(f"略過 {norm(fp)}：{e}", file=sys.stderr)
        for o in objs:
            for key, t in stt_strings(o):
                if t not in seen:
                    seen.add(t)
                    out.append((f"{norm(fp)}:{key}", t))
    return out


# ---------- 分類 ----------
def category(before, after):
    if before.lower().count("for watching") != after.lower().count("for watching"):
        return "英文片尾字樣"
    if before.count("字幕") != after.count("字幕"):
        return "中文片尾字樣"
    if before.count("，") != after.count("，") or before.count(",") != after.count(","):
        return "逗號"
    return "其他"


def compare(raws, outs, a, b):
    diffs = [(src, raw, outs[a][i], outs[b][i]) for i, (src, raw) in enumerate(raws) if outs[a][i] != outs[b][i]]
    cats = {}
    for d in diffs:
        cats.setdefault(category(d[2], d[3]), []).append(d)
    return diffs, cats


def run(variants, paths, show=10, json_out=None, raws=None):
    engines = {name: load_engine(name, kind, value) for name, kind, value in variants}
    raws = collect(paths) if raws is None else raws
    names = [v[0] for v in variants]
    outs = {}
    for n in names:
        pp = engines[n].postprocess_transcript
        outs[n] = [pp(raw) for _src, raw in raws]
    print(f"資料：Whisper 原始輸出 {len(raws)} 片 (不重複)；版本 {', '.join(f'{n}={k}:{v}' for n, k, v in variants)}")
    result = {"n_raws": len(raws), "variants": [{"name": n, "kind": k, "value": v} for n, k, v in variants], "pairs": []}
    pairs = [(names[0], n) for n in names[1:]] + [(x, y) for i, x in enumerate(names[1:], 1) for y in names[i + 1:]]
    for a, b in pairs:
        diffs, cats = compare(raws, outs, a, b)
        print(f"\n== {a} → {b}：改變 {len(diffs)} 片 ==")
        entry = {"from": a, "to": b, "changed": len(diffs), "by_category": {}}
        for c in ("英文片尾字樣", "中文片尾字樣", "逗號", "其他"):
            ds = cats.get(c, [])
            if not ds:
                continue
            print(f"  [{c}] {len(ds)} 片")
            for src, raw, x, y in ds[:show]:
                print(f"    {src}\n      原始：{raw}\n      {a}：{x}\n      {b}：{y}")
            entry["by_category"][c] = [{"src": s, "raw": r, a: x, b: y} for s, r, x, y in ds]
        result["pairs"].append(entry)
    if json_out:
        with open(json_out, "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=1)
        print(f"\n寫出 {norm(json_out)}")
    return result


# ---------- 自我測試 (Mac) ----------
SELF_TEST_RAWS = [
    "We met Kevin, then left.", "Okay, let's start.", "Yes, next topic.",
    "In 1889, when seven ships from Germany, the U.S., and Britain refused to leave the harbor.",
    "I want to say thanks for watching Netflix with me last night.",
    "The reported problem is Thanks for watching! Bluetooth disconnection.",
    "MS affects the central nervous system. Thank you for watching.",
    "我們負責字幕製作，配音由外包。", "第一個議題是電源供應器的韌體更新字幕提供 by 沈玥",
    "好，我們開始今天的週會。", "產線發生一起小事故, 沒有人受傷。",
]


def self_test(variants):
    with tempfile.TemporaryDirectory(prefix="p148_replay_") as d:
        os.makedirs(os.path.join(d, "hailo550", "a"))
        with open(os.path.join(d, "hailo550", "a", "x.live_whisper.json"), "w", encoding="utf-8") as f:
            json.dump({"slices": [{"s": 0, "n": 16000, "wraw": t} for t in SELF_TEST_RAWS[:6]]}, f, ensure_ascii=False)
        with open(os.path.join(d, "fleurs.jsonl"), "w", encoding="utf-8") as f:
            for t in SELF_TEST_RAWS[6:]:
                f.write(json.dumps({"raw": t, "ref": "x"}, ensure_ascii=False) + "\n")
            f.write(json.dumps({"raws": SELF_TEST_RAWS[:2]}, ensure_ascii=False) + "\n")   # 重複的要去掉
        res = run(variants, [d], show=3, json_out=os.path.join(d, "out.json"))
        with open(os.path.join(d, "out.json"), encoding="utf-8") as f:
            assert json.load(f)["n_raws"] == len(SELF_TEST_RAWS)
    assert res["n_raws"] == len(SELF_TEST_RAWS)
    print("\nself-test OK")
    return res


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("paths", nargs="*")
    ap.add_argument("--rev", action="append", default=[], type=lambda s: parse_variant(s, "rev"))
    ap.add_argument("--file", action="append", default=[], type=lambda s: parse_variant(s, "file"))
    ap.add_argument("--show", type=int, default=10, help="每類最多列幾個例子")
    ap.add_argument("--json", default=None, help="完整結果寫成 JSON")
    ap.add_argument("--self-test", action="store_true", help="合成的小資料，證明腳本能跑")
    args = ap.parse_args(argv)
    # 照命令列上出現的順序 (第一個是基準)
    order = {}
    raw_argv = sys.argv[1:] if argv is None else argv
    for i, a in enumerate(raw_argv):
        for flag in ("--rev", "--file"):
            if a == flag and i + 1 < len(raw_argv):
                order[raw_argv[i + 1].split("=", 1)[0].strip()] = i
            elif a.startswith(flag + "="):
                order[a[len(flag) + 1:].split("=", 1)[0].strip()] = i
    variants = sorted(args.rev + args.file, key=lambda v: order.get(v[0], 0))
    if args.self_test:
        if len(variants) < 2:
            variants = [("base", "rev", "ce4e103"), ("work", "file", os.path.join(ROOT, ENGINE_PATH))]
        self_test(variants)
        return 0
    if len(variants) < 2:
        ap.error("至少要兩個版本 (--rev／--file)，第一個當基準")
    if not args.paths:
        ap.error("要給資料路徑")
    run(variants, args.paths, args.show, args.json)
    return 0


if __name__ == "__main__":
    sys.exit(main())
