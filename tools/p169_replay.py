# -*- coding: utf-8 -*-
"""P169：P149b 的修正 (整份以英文為主時全形標點換半形，從 fix_meeting_terms 的中間移到最後)，改前／改後各跑一次，列出輸出不同的段落。
只讀檔；不用 LLM、不用 NPU、不改任何東西。預設只印檔名、段號、長度，加 --show-text 才印內容。

改前的做法：拿目前的 hailo_whisper/engine.py，把換標點那兩行換回原本的位置，載成另一個模組 (不用 checkout)。
engine.py 之後又改過、換不回去時會停下來說明，改用 --old-rev <改前的 git 版本>。

資料 (檔或資料夾，資料夾遞迴；*.json／*.jsonl／*.txt／*.md)，相同的文字只算一次：
  片    STT 原始輸出 (key 是 raws／raw_text／wraw／raw，同 p148_replay)     → postprocess_transcript
  整場  *.live_asr.json／*.live_whisper.json 的 slices 接起來 (約略重建即時稿：不做底噪略過、外語換 Whisper) → 整理 → fix_meeting_terms
        --prefix N：每 N 片再看一次 (錄音中預先整理看的是這個)，很慢，要量「門檻上多常見」時才加
  段    即時翻譯的 src (送翻譯前也會跑 fix_meeting_terms)
  稿    key 是 transcript 的字串，*.txt／*.md 整份和每一行                    → fix_meeting_terms
  已經存下來的逐字稿、src 是改前的版本處理過的 (標點已經換過)，再跑一次不一定看得出差別；片、整場比較準。

「原因」：門檻＝改前換標點的判斷和 detect_language 不同 (P149b 本身)；補標點＝後面的規則補的全形逗號，改前留著、改後一起換。

用法 (repo 根目錄)：
  python3 tools/p169_replay.py <資料夾或檔…> [--show 30] [--show-text] [--prefix 20] [--json out.json]
  python3 tools/p169_replay.py --self-test
未在 Windows／Pi 驗證 (encoding 都明確指定 UTF-8、路徑輸出統一用 /)。
"""
import argparse
import collections
import json
import os
import subprocess
import sys
import tempfile
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "code_dispatcher"), ROOT, os.path.join(ROOT, "tools")]
sys.modules.setdefault("config", types.SimpleNamespace(DATA_DIR=os.path.join(ROOT, "tests", "_tmp_data"),
                                                       WHISPER_MODEL_SIZE="small", WHISPER_DEVICE="cpu",
                                                       WHISPER_COMPUTE_TYPE="int8", DEFAULT_TTS_VOICE="x"))
import summary_utils as su  # noqa: E402
from hailo_whisper import engine as new_engine  # noqa: E402
from risk_options_replay import stt_strings  # noqa: E402  (P79 的收法)
from transcript_translate import fix_mixed_numbers  # noqa: E402

ENGINE_PATH = "hailo_whisper/engine.py"
# (現在的寫法, 改前的寫法)
OLD_LINES = (
    ("    text = _fix_product_terms(_fix_hiring_and_order_terms(_fix_latin_in_cjk(text)))\n",
     "    text = _ascii_punct_if_english(_fix_product_terms(_fix_hiring_and_order_terms(_fix_latin_in_cjk(text))))\n"),
    ("    return _ascii_punct_if_english(text)\n", "    return text\n"),
)
KINDS = ("片", "整場", "段", "稿")
NEAR = 20          # 離門檻這麼近 (英文字母×英文比例 − 2×中文字) 算「門檻附近」


# ---------- 改前、改後
def old_source(rev=None):
    if rev:
        return subprocess.run(["git", "-C", ROOT, "show", f"{rev}:{ENGINE_PATH}"], check=True, capture_output=True, encoding="utf-8").stdout
    with open(os.path.join(ROOT, *ENGINE_PATH.split("/")), encoding="utf-8") as f:
        src = f.read()
    for now, old in OLD_LINES:
        if src.count(now) != 1:
            raise SystemExit(f"engine.py 和 P169 時不同，換不回改前的寫法 (找不到：{now.strip()})；請用 --old-rev <改前的 git 版本>")
        src = src.replace(now, old)
    return src


def load_old(rev=None):
    """改前的 engine.py 載成獨立的模組；mid[0] 記最近一次換標點時的判斷 (True＝英文)。"""
    mod = types.ModuleType("p169_engine_old")
    mod.__file__ = os.path.join(ROOT, *ENGINE_PATH.split("/"))
    sys.modules[mod.__name__] = mod
    exec(compile(old_source(rev), f"{ENGINE_PATH}@old", "exec"), mod.__dict__)
    real, mid = mod._ascii_punct_if_english, [False]

    def spy(text):
        mid[0] = su.detect_language(text) == "en"
        return real(text)
    mod._ascii_punct_if_english = spy
    return mod, mid


def whole_old(eng, text):
    """改前的 meeting_minutes.fix_meeting_terms。"""
    return fix_mixed_numbers(eng.fix_meeting_terms(text))


def whole_new(text):
    """現在的 meeting_minutes.fix_meeting_terms (不 import meeting_minutes：它會帶進整個 app；tests 比對兩者相同)。"""
    fixed = new_engine.fix_meeting_terms(text)
    out = fix_mixed_numbers(fixed)
    return out if out == fixed else new_engine._ascii_punct_if_english(out)


def live_text(slices, post):
    """slices → 即時稿全文 (接好、整理過)。post：Whisper 原始輸出的後處理 (改前／改後的 postprocess_transcript)。"""
    out, prev = "", None
    for s in slices:
        if not isinstance(s, dict):
            continue
        if isinstance(s.get("qraw"), str):
            t = su.to_taiwan_traditional(s["qraw"])
        elif isinstance(s.get("wraw"), str):
            t = post(s["wraw"])
        else:
            v = s.get("wtext") if s.get("use") == "whisper" else s.get("text") or s.get("wtext")
            t = su.to_taiwan_traditional(v) if isinstance(v, str) else ""
        t = su.clean_live_segment(t.strip())
        if not t or t in "-,，。、":
            continue
        out = t if prev is None else out + su.live_join_sep(prev, t) + t
        prev = t
    return su.tidy_live_transcript(out)


# ---------- 收資料
def norm(p):
    return p.replace("\\", "/")


def _strings(obj, key, need=None):
    """任何深度、key 底下的字串；need：同一個物件要有這個 key (即時翻譯的段有 src 和 out；切片的 src 是 "sv"，不是文字)。"""
    out = []

    def walk(o):
        if isinstance(o, dict):
            for k, v in o.items():
                if k == key and (need is None or need in o) and isinstance(v, str) and v.strip():
                    out.append(v)
                else:
                    walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk(obj)
    return out


def _objects(fp, text):
    if not fp.endswith(".jsonl"):
        return [json.loads(text)]
    out = []
    for line in text.splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


def collect(paths, prefix=0):
    """[(種類, 來源, 段號, 文字或 slices)]，同一種類相同的文字只留第一次。"""
    files = []
    for p in paths:
        if os.path.isdir(p):
            for d, dirs, names in os.walk(p):
                dirs.sort()
                files += [os.path.join(d, n) for n in sorted(names)]
        elif os.path.isfile(p):
            files.append(p)
        else:
            print(f"略過 {norm(p)}：沒有這個檔", file=sys.stderr)
    seen, out = set(), []

    def add(kind, src, k, v):
        key = (kind, v if isinstance(v, str) else json.dumps(v, ensure_ascii=False))
        if key not in seen:
            seen.add(key)
            out.append((kind, src, k, v))
    for fp in files:
        if not fp.endswith((".json", ".jsonl", ".txt", ".md")):
            continue
        name = norm(fp)
        try:
            with open(fp, encoding="utf-8-sig") as f:
                text = f.read()
            if fp.endswith((".txt", ".md")):
                add("稿", name, "整份", text)
                for k, line in enumerate(text.splitlines(), 1):
                    if line.strip():
                        add("稿", name, f"第 {k} 行", line)
                continue
            objs = _objects(fp, text) if text.strip() else []
        except (OSError, ValueError) as e:          # UnicodeDecodeError、JSONDecodeError 都是 ValueError
            print(f"略過 {name}：{type(e).__name__}: {e}", file=sys.stderr)
            continue
        for o in objs:
            for k, (_key, t) in enumerate(stt_strings(o)):
                add("片", name, k, t)
            for k, t in enumerate(_strings(o, "src", need="out")):
                add("段", name, k, t)
            for k, t in enumerate(_strings(o, "transcript")):
                add("稿", name, k, t)
            slices = o.get("slices") if isinstance(o, dict) else None
            if isinstance(slices, list) and slices:
                add("整場", name, "整場", slices)
                for n in range(prefix, len(slices), prefix) if prefix else ():
                    add("整場", name, f"前 {n} 片", slices[:n])
    return out


# ---------- 比較
def _margin(text):
    return len(su._LATIN_RE.findall(text)) * su.english_share(text) - 2 * len(su._CJK_RE.findall(text))


def run(paths, show=30, show_text=False, json_out=None, old_rev=None, prefix=0):
    old, mid = load_old(old_rev)
    units = collect(paths, prefix)
    stat = {k: collections.Counter() for k in KINDS}
    diffs = []
    for kind, src, k, v in units:
        if kind == "片":
            a, b = old.postprocess_transcript(v), new_engine.postprocess_transcript(v)
        elif kind == "整場":
            b = whole_new(live_text(v, new_engine.postprocess_transcript))
            a = whole_old(old, live_text(v, old.postprocess_transcript))      # 最後一次換標點是整場的：mid 是整場的判斷
        else:
            a, b = whole_old(old, v), whole_new(v)
        s = stat[kind]
        s["n"] += 1
        s["en"] += su.detect_language(b) == "en"
        latin, cjk = len(su._LATIN_RE.findall(b)), len(su._CJK_RE.findall(b))
        s["mixed"] += latin >= 20 and cjk > 0
        s["near"] += latin >= 20 and cjk > 0 and abs(_margin(b)) <= NEAR
        if a != b:
            why = "門檻" if mid[0] != (su.detect_language(a) == "en") else "補標點"
            s[why] += 1
            diffs.append({"kind": kind, "file": src, "seg": k, "why": why, "lang": su.detect_language(b), "old_len": len(a), "new_len": len(b),
                          "margin": round(_margin(b), 1), "old": a, "new": b})
    print("| 種類 | 比了幾段 | 輸出不同 | 門檻 | 補標點 | 英文為主 | 中英夾雜 | 其中在門檻附近 |\n|---|---|---|---|---|---|---|---|")
    for kind in KINDS:
        s = stat[kind]
        print(f"| {kind} | {s['n']} | {s['門檻'] + s['補標點']} | {s['門檻']} | {s['補標點']} | {s['en']} | {s['mixed']} | {s['near']} |")
    for d in diffs[:show]:
        print(f"- [{d['kind']}] {d['file']} 段 {d['seg']}：{d['why']}，{d['old_len']} → {d['new_len']} 字，判 {d['lang']}")
        if show_text:
            i = next((i for i, (x, y) in enumerate(zip(d["old"], d["new"])) if x != y), min(d["old_len"], d["new_len"]))
            print(f"    改前：…{d['old'][max(0, i - 30):i + 40]}…\n    改後：…{d['new'][max(0, i - 30):i + 40]}…".replace("\r", ""))
    if len(diffs) > show:
        print(f"- 另有 {len(diffs) - show} 段 (--show 調整)")
    if json_out:
        keep = diffs if show_text else [{k: v for k, v in d.items() if k not in ("old", "new")} for d in diffs]
        with open(json_out, "w", encoding="utf-8", newline="\n") as f:
            json.dump({"stat": {k: dict(v) for k, v in stat.items()}, "diffs": keep}, f, ensure_ascii=False, indent=1)
            f.write("\n")
        print(f"\n寫出 {norm(json_out)}" + ("" if show_text else " (不含內容；加 --show-text 才寫)"))
    return stat, diffs


SELF_TEST = {
    "same.txt": "好，我們開始今天的週會。\nOkay, let's start today's weekly meeting.\n",
    "threshold.txt": "We will review the plans，好面試由許經理主，持。",                                                      # 門檻：改前換成半形
    "glue.txt": "We will notify all of the users before the cutover in the evening. 預計停機 3 小時李協理負責通知所有使用者",      # 補標點
}


def self_test():
    with tempfile.TemporaryDirectory(prefix="p169_replay_") as d:
        for n, t in SELF_TEST.items():
            with open(os.path.join(d, n), "w", encoding="utf-8") as f:
                f.write(t)
        with open(os.path.join(d, "x.live_whisper.json"), "w", encoding="utf-8") as f:
            json.dump({"slices": [{"wraw": "We will review the plans,"}, {"wraw": "好"}, {"wraw": "面試由許經理主，持。"}]}, f, ensure_ascii=False)
        _stat, diffs = run([d], show_text=True)
    files = {os.path.basename(x["file"]): x["why"] for x in diffs}
    assert files.get("threshold.txt") == "門檻" and files.get("glue.txt") == "補標點" and "same.txt" not in files, files
    print("\nself-test OK")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("paths", nargs="*")
    ap.add_argument("--show", type=int, default=30, help="最多列幾段 (預設 30)")
    ap.add_argument("--show-text", action="store_true", help="連內容一起印 (真實會議的內容會出現在畫面上、寫進 --json)")
    ap.add_argument("--prefix", type=int, default=0, help="整場另外每 N 片看一次 (模擬錄音中預先整理；很慢)")
    ap.add_argument("--old-rev", default=None, help="改前的 engine.py 從這個 git 版本拿 (預設：從目前的 engine.py 換回原本的位置)")
    ap.add_argument("--json", default=None, help="完整結果寫成 JSON")
    ap.add_argument("--self-test", action="store_true", help="合成的小資料，證明腳本能跑")
    a = ap.parse_args(argv)
    for st in (sys.stdout, sys.stderr):          # Windows 的 cp950 印不出外語
        if hasattr(st, "reconfigure"):
            st.reconfigure(encoding="utf-8")
    if a.self_test:
        self_test()
        return 0
    if not a.paths:
        ap.error("要給資料路徑")
    run(a.paths, a.show, a.show_text, a.json, a.old_rev, max(0, a.prefix))
    return 0


if __name__ == "__main__":
    sys.exit(main())
