#!/usr/bin/env python3
"""「語系 × 即時稿引擎」CER／WER 矩陣 (P201)：彙總很多份 e2e 結果 (e2e*.json)，用現行評分重算逐字稿，出每格的最新一場與統計。
只讀檔，不重跑辨識；不呼叫 git、不連網路；輸入目錄只讀，--json／--md 寫到指定的路徑。

用法：
  python3 tools/e2e/engine_matrix.py <根目錄…> [--since YYYY-MM-DD] [--json out.json] [--md out.md] [--fixtures 目錄]

做法：
  - 遞迴找 e2e*.json (略過 .cc_scratch/)，只收 state 是 done 的。
  - fixture：e2e json 的 fixture 欄；舊報告沒有就照 fixture_lookup.lookup (suite.json、檔案直送的 wav 名、label)。
  - 語系：fixture 的 lang 欄 (也接受 language)；沒有才照名稱 (meeting_<語系>_…；meeting_<N>min 等其他是中文)。
  - 評分 (現行)：中日韓粵 scoring.cer_num(ref, hyp, lang)，參考稿 lines 直接接起來；
    其他 stage_cer.wer_num(ref, hyp, spaced=True, lang=lang)，參考稿 lines 用空白接 (同 scoring.transcript_checks)。
  - 引擎：metrics.live_asr (12-07 起)；舊格式照 stt_qwen_chunks → qwen (型號不明)、stt_sv_chunks → sensevoice、
    stt_npu_chunks → whisper 的順序推。
  - 收音：metrics.record_source (bluetooth／usb／other)；沒有就看檔名 (e2e_bt_* 是藍牙、含 usb 是 USB，其他是數位)。
  - 每格 (收音、語系、fixture、引擎)：最新一場 (檔案 mtime)、場數、中位數、最小／最大、最新那場的路徑。
  - SenseVoice 不支援的語系照 code_dispatcher/asr_language.py 的 SV_SUPPORTED (從原始碼讀，不 import：它要 Pi 上的 config)。
  - 沒有 OpenCC (scoring._CC is None) 又有中文／粵語格：stderr 警告、--md 表頭加一行 (參考稿「台」對不上產品輸出的「臺」，CER 偏高)。

和 rescore_lang.py 的差別：rescore_lang 是同一份 fixture 的幾份 e2e 做新舊算法對照 (改對／改錯)；這支是很多份、
各語系各引擎彙總成一張表，只用現行算法。
"""
from __future__ import annotations

import argparse
import ast
import datetime
import json
import os
import re
import statistics
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
import fixture_lookup  # noqa: E402
import scoring  # noqa: E402

CER_LANGS = ("zh", "ja", "ko", "yue")
OPENCC_LANGS = ("zh", "yue")
ENGINES = ("sensevoice", "qwen06", "qwen17", "whisper")
ENGINE_LABELS = {"sensevoice": "SenseVoice", "qwen06": "Qwen3-ASR-0.6B", "qwen17": "Qwen3-ASR-1.7B", "whisper": "Whisper-Medium",
                 "qwen": "Qwen3-ASR (型號不明)"}
SOURCES = ("other", "bluetooth", "usb")
SOURCE_LABELS = {"other": "數位 (null sink／檔案直送)", "bluetooth": "藍牙", "usb": "USB"}
SKIP_DIRS = {".cc_scratch", ".git", "__pycache__"}
OPENCC_WARNING = "⚠ 無 OpenCC，中文／粵語 CER 偏高"
SKIP_LABELS = {"unreadable": "讀不了", "not_done": "state 不是 done", "no_transcript": "沒有 transcript",
               "unknown_fixture": "fixture 不認得", "no_engine": "推不出引擎", "no_score": "算不出分數 (缺 cn2an／rapidfuzz？)",
               "before_since": "早於 --since"}
ASR_LANGUAGE_PY = REPO / "code_dispatcher" / "asr_language.py"


def sv_supported(path: Path = ASR_LANGUAGE_PY) -> frozenset:
    """asr_language.SV_SUPPORTED (SenseVoice 支援的語系)；從原始碼讀字面值，不 import (它 import 的 config 只在 Pi 上)。"""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "SV_SUPPORTED" for t in node.targets):
            v = node.value
            if isinstance(v, ast.Call) and v.args:      # frozenset({...})
                v = v.args[0]
            return frozenset(ast.literal_eval(v))
    raise ValueError(f"{path} 裡找不到 SV_SUPPORTED")


def find_reports(roots) -> list:
    """遞迴找 e2e*.json，略過 .cc_scratch 等；回傳排序過的 Path 清單。"""
    out = set()
    for root in roots:
        root = Path(root)
        if root.is_file():
            if root.name.startswith("e2e") and root.suffix == ".json":
                out.add(root)
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
            for fn in filenames:
                if fn.startswith("e2e") and fn.endswith(".json"):
                    out.add(Path(dirpath) / fn)
    return sorted(out, key=lambda p: p.as_posix())


class Fixtures:
    """fixture 名稱 → dict (讀過就記住)；不認得回 None。"""

    def __init__(self, folder: Path):
        self.folder = Path(folder)
        self._cache = {}

    def get(self, name):
        if not isinstance(name, str) or not re.fullmatch(r"[\w.-]+", name):
            return None
        if name not in self._cache:
            p = self.folder / f"{name}.json"
            try:
                d = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                d = None
            self._cache[name] = d if isinstance(d, dict) and isinstance(d.get("lines"), list) else None
        return self._cache[name]


def fixture_lang(name: str, fx: dict) -> str:
    """fixture 的 lang (或 language) 欄；沒有才照名稱：meeting_<語系>_…，其他 (meeting_<N>min 等) 是中文。"""
    for k in ("lang", "language"):
        v = fx.get(k)
        if isinstance(v, str) and v.strip():
            return v.strip().lower()
    m = re.match(r"meeting_([a-z]{2,3})_", name or "")
    return m.group(1) if m else "zh"


def reference(fx: dict, lang: str) -> str:
    """參考稿：照 scoring.transcript_checks (e2e.py) 接 lines：不用空白分字的語系直接接，其他用空白接。"""
    return ("" if lang in CER_LANGS else " ").join(t for _, t in fx["lines"])


def infer_engine(res: dict):
    """即時稿引擎：metrics.live_asr；舊格式 (12-07 前) 照切片計數推。推不出來回 None。"""
    m = res.get("metrics") if isinstance(res.get("metrics"), dict) else {}
    v = m.get("live_asr")
    if isinstance(v, str) and v.strip():
        return v.strip()

    def n(k):
        x = res.get(k)
        return x if isinstance(x, (int, float)) and not isinstance(x, bool) else 0
    if n("stt_qwen_chunks") > 0:
        return "qwen"
    if n("stt_sv_chunks") > 0:
        return "sensevoice"
    if n("stt_npu_chunks") > 0:
        return "whisper"
    return None


def infer_source(res: dict, path: Path) -> str:
    """收音：metrics.record_source；沒有就看檔名 (e2e_bt_* 藍牙、含 usb 是 USB、其他數位)。"""
    m = res.get("metrics") if isinstance(res.get("metrics"), dict) else {}
    v = m.get("record_source")
    if isinstance(v, str) and v.strip():
        return v.strip()
    name = path.name.lower()
    if name.startswith("e2e_bt_"):
        return "bluetooth"
    if "usb" in name:
        return "usb"
    return "other"


def default_score(ref: str, hyp: str, lang: str):
    """現行評分：中日韓粵 cer_num，其他 wer_num (要 rapidfuzz)。"""
    if lang in CER_LANGS:
        return scoring.cer_num(ref, hyp, lang)
    from stage_cer import wer_num
    return wer_num(ref, hyp, spaced=True, lang=lang)


def _date(s):
    try:
        return datetime.date.fromisoformat(s)
    except ValueError:
        raise argparse.ArgumentTypeError(f"--since 要 YYYY-MM-DD：{s!r}")


def collect(roots, fixtures_dir: Path = HERE / "fixtures", since=None, score=default_score):
    """回傳 (runs, skipped)。runs：每場一個 dict；skipped：{原因: [路徑…]}。"""
    fxs = Fixtures(fixtures_dir)
    runs, skipped = [], {k: [] for k in SKIP_LABELS}
    for p in find_reports(roots):
        pp = p.as_posix()
        try:
            mtime = p.stat().st_mtime
            res = json.loads(p.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            skipped["unreadable"].append(pp)
            continue
        if not isinstance(res, dict):
            skipped["unreadable"].append(pp)
            continue
        if since and datetime.date.fromtimestamp(mtime) < since:
            skipped["before_since"].append(pp)
            continue
        if res.get("state") != "done":
            skipped["not_done"].append(pp)
            continue
        hyp = res.get("transcript")
        if not isinstance(hyp, str) or not hyp.strip():
            skipped["no_transcript"].append(pp)
            continue
        name, _ = fixture_lookup.lookup(str(p.parent), res.get("job"), [res], fxs.get, wav=True)
        fx = fxs.get(name)
        if fx is None:
            skipped["unknown_fixture"].append(pp)
            continue
        engine = infer_engine(res)
        if engine is None:
            skipped["no_engine"].append(pp)
            continue
        lang = fixture_lang(name, fx)
        try:
            val = score(reference(fx, lang), hyp, lang)
        except ImportError:
            val = None
        if val is None:
            skipped["no_score"].append(pp)
            continue
        runs.append({"path": pp, "mtime": mtime, "fixture": name, "lang": lang, "engine": engine,
                     "source": infer_source(res, p), "metric": "CER" if lang in CER_LANGS else "WER", "score": float(val)})
    return runs, skipped


def cells(runs) -> list:
    """每格 (收音、語系、fixture、引擎)：最新一場 (mtime，同 mtime 取路徑排後面的)、場數、中位數、最小／最大。"""
    groups = {}
    for r in runs:
        groups.setdefault((r["source"], r["lang"], r["fixture"], r["engine"]), []).append(r)
    out = []
    for (src, lang, fx, eng), rs in sorted(groups.items()):
        rs = sorted(rs, key=lambda r: (r["mtime"], r["path"]))
        vals = [r["score"] for r in rs]
        out.append({"source": src, "lang": lang, "fixture": fx, "engine": eng, "metric": rs[-1]["metric"],
                    "latest": rs[-1]["score"], "latest_path": rs[-1]["path"], "n": len(rs),
                    "median": round(statistics.median(vals), 4), "min": min(vals), "max": max(vals)})
    return out


def opencc_missing(cell_list) -> bool:
    return scoring._CC is None and any(c["lang"] in OPENCC_LANGS for c in cell_list)


def _pct(v):
    return f"{v * 100:.2f}%"


def render_md(cell_list, skipped, sv=None) -> str:
    sv = sv_supported() if sv is None else sv
    lines = ["# 語系 × 即時稿引擎 CER／WER", ""]
    if opencc_missing(cell_list):
        lines += [OPENCC_WARNING, ""]
    lines += ["格子是最新一場的分數；場數 >1 時加 (n=場數，中位數)。「不支援」＝SenseVoice 不支援這個語系；「—」＝沒資料。", ""]
    extra = sorted({c["engine"] for c in cell_list} - set(ENGINES))
    engines = list(ENGINES) + extra
    srcs = [s for s in SOURCES if any(c["source"] == s for c in cell_list)]
    srcs += sorted({c["source"] for c in cell_list} - set(SOURCES))
    if not srcs:
        lines += ["(沒有可以用的結果)", ""]
    for src in srcs:
        cs = [c for c in cell_list if c["source"] == src]
        lines += [f"## 收音：{SOURCE_LABELS.get(src, src)}", "",
                  "| 語系 (fixture) | 指標 | " + " | ".join(ENGINE_LABELS.get(e, e) for e in engines) + " |",
                  "|---|---|" + "---|" * len(engines)]
        for lang, fx in sorted({(c["lang"], c["fixture"]) for c in cs}):
            row = {c["engine"]: c for c in cs if c["lang"] == lang and c["fixture"] == fx}
            metric = next(iter(row.values()))["metric"]
            vals = []
            for e in engines:
                if e == "sensevoice" and lang not in sv:
                    vals.append("不支援")
                elif e not in row:
                    vals.append("—")
                else:
                    c = row[e]
                    vals.append(_pct(c["latest"]) + (f" (n={c['n']}，中位 {_pct(c['median'])})" if c["n"] > 1 else ""))
            lines.append(f"| {lang} ({fx}) | {metric} | " + " | ".join(vals) + " |")
        lines.append("")
    total = sum(len(v) for v in skipped.values())
    lines += [f"## 沒收進表的檔：{total} 份", ""]
    for k, label in SKIP_LABELS.items():
        if skipped.get(k):
            lines.append(f"- {label}：{len(skipped[k])} 份")
            lines += [f"  - {p}" for p in skipped[k]]
    return "\n".join(lines).rstrip() + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="語系 × 即時稿引擎 CER／WER 矩陣 (彙總多份 e2e json)")
    ap.add_argument("roots", nargs="+", help="要遞迴找 e2e*.json 的目錄 (或檔案)")
    ap.add_argument("--since", type=_date, default=None, help="只收這天 (檔案 mtime，本地時間) 以後的")
    ap.add_argument("--json", default=None, help="另存每格與每場的結果")
    ap.add_argument("--md", default=None, help="另存 Markdown 表")
    ap.add_argument("--fixtures", default=str(HERE / "fixtures"), help="fixture 目錄 (預設 tools/e2e/fixtures)")
    a = ap.parse_args(argv)
    for st in (sys.stdout, sys.stderr):          # Windows 的 cp950 印不出韓文
        if hasattr(st, "reconfigure"):
            st.reconfigure(encoding="utf-8")
    runs, skipped = collect(a.roots, Path(a.fixtures), a.since)
    cl = cells(runs)
    if opencc_missing(cl):
        print(f"警告：{OPENCC_WARNING} (scoring._CC is None：to_tw 不轉換，參考稿「台」對不上產品輸出的「臺」)", file=sys.stderr)
    md = render_md(cl, skipped)
    print(md, end="")
    if a.md:
        Path(a.md).write_text(md, encoding="utf-8")
    if a.json:
        Path(a.json).write_text(json.dumps({"cells": cl, "runs": runs, "skipped": skipped, "opencc": scoring._CC is not None},
                                           ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
