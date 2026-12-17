#!/usr/bin/env python3
"""「語系 × 即時稿引擎」CER／WER 矩陣 (P201)：彙總很多份 e2e 結果 (e2e*.json)，用現行評分重算逐字稿，出每格的最新一場與統計。
只讀檔，不重跑辨識；不呼叫 git、不連網路；輸入目錄只讀，--json／--md 寫到指定的路徑。

用法：
  python3 tools/e2e/engine_matrix.py <根目錄…> [--since YYYY-MM-DD] [--until YYYY-MM-DD] [--json out.json] [--md out.md]
                                      [--fixtures 目錄] [--compare A B] [--metric {score,tail_wait,first_latency}]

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
  - --since／--until (P204)：都看檔案 mtime 的本地日期，兩端都含；--compare 時 A、B 兩邊都套 (在 collect 裡一起濾)。
  - mtime 注意 (P210)：--since／--until 和每格「最新一場」都看檔案 mtime。從 .228 複製結果回來時要保留時間
    (`scp -p`、`rsync -t`／`-a`、tar 解開時保留 mtime)；沒保留的話 (scp 沒加 -p、某些解壓縮、git checkout)，整批日期都會變成複製那天。
  - 根目錄 (P210)：參數含 * ? [ 而且路徑不存在時，程式自己用 glob 展開 (Windows 的 cmd／PowerShell 不展開)；
    展開不到就當不存在。所有根目錄都不存在、或一份 e2e*.json 都沒找到：stderr 警告，結束碼 2。
  - 收音、引擎 (P210)：metrics.record_source 先轉小寫再套別名 (Bluetooth→bluetooth、bt→bluetooth)，metrics.live_asr 轉小寫；
    fixture 的 lang 欄照 punct_audit.detect_lang 正規化 (zh-TW、zh_Hant → zh)。結果 JSON 和 fixture 都用 utf-8-sig 讀 (容許 BOM)。

--compare A B (P204)：兩種收音並排，例 `--compare 檔案直送 藍牙`。A、B 可以是 SOURCE_LABELS 的 key、顯示名稱或
SOURCE_ALIASES 的別名 (P206b 加 file＝other，.228 打 `--compare file bluetooth` 原本被拒；英文別名不分大小寫)；不認得就 argparse error (結束碼 2)，訊息列出可用的標籤。
  - 每格 (語系、fixture、引擎) 兩邊都用中位數 (只有一場就是那一場)；場數 >1 時標 n。
  - 格子「A 值 → B 值 (差 ±x.xx 點)」：差＝B − A，單位是百分點 (2.62% → 4.77% 是 +2.15 點)；
    用顯示到 0.01% 的值相減，和表上看到的兩個數字一致。只有一邊有資料時那邊標「—」、不算差；兩邊都沒有就是「—」；
    SenseVoice 不支援的語系照舊標「不支援」(不算進摘要)。
  - 表尾一行摘要：每個引擎 B 比 A 平均差幾點 (只算兩邊都有的格)、差值最大 (B 最差) 的 3 格。
  - 沒有 OpenCC 時照上面警告，並註明中文／粵語的差值也不準。

--metric (P207)：score (預設，上面的 CER／WER，輸出和 P206 以前逐字相同)、tail_wait (metrics.stt_tail_wait：錄完到逐字稿收完的等待秒數)、
first_latency (metrics.first_stt_latency：第一片推論耗時秒數)；兩個欄位單位都是秒 (meeting_minutes.py 寫入、e2e.py 原樣收進 metrics)。
  - 後兩者：每格是最新一場的秒數 (一位小數，例 5.1 秒)，場數 >1 時加 (n=場數，中位 x.x 秒)；指標欄寫「秒」。分群、收音、語系、引擎、
    --since／--until、「不支援」都和 score 一樣。不評分，所以不要 transcript、不看 OpenCC、不用 rapidfuzz。
  - 表尾 (每個收音一張表)：「中位數 (全語系)」「最大值 (全語系)」兩列，每個引擎一欄；對象是該收音下該引擎所有格「表上顯示的值 (最新一場)」，
    SenseVoice 不支援的語系不算，沒有任何格的引擎標「—」。
  - 欄位缺 (舊 e2e 沒有、是 null、不是數字或是負數／NaN)：那一場不進表 (表上該格沒有它，整格都缺就是「—」)，
    計入「沒收進表的檔」的 no_metric 項：「缺 metrics.<欄位>」。
  - --compare：兩邊都用中位數，差＝B − A，單位秒 (一位小數，用顯示到 0.1 的值相減)，格子寫「A 秒 → B 秒 (差 ±x.x 秒)」，摘要平均差也是秒。
  - --json：多 "metric" 欄；latency 時 "stats" 是 {收音: {引擎: {median, max, cells}}}；score 時 json 不變。

和 rescore_lang.py 的差別：rescore_lang 是同一份 fixture 的幾份 e2e 做新舊算法對照 (改對／改錯)；這支是很多份、
各語系各引擎彙總成一張表，只用現行算法。
"""
from __future__ import annotations

import argparse
import ast
import datetime
import glob
import json
import math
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
import punct_audit  # noqa: E402
import scoring  # noqa: E402

CER_LANGS = ("zh", "ja", "ko", "yue")
OPENCC_LANGS = ("zh", "yue")
ENGINES = ("sensevoice", "qwen06", "qwen17", "whisper")
ENGINE_LABELS = {"sensevoice": "SenseVoice", "qwen06": "Qwen3-ASR-0.6B", "qwen17": "Qwen3-ASR-1.7B", "whisper": "Whisper-Medium",
                 "qwen": "Qwen3-ASR (型號不明)"}
SOURCES = ("other", "bluetooth", "usb")
SOURCE_LABELS = {"other": "數位 (null sink／檔案直送)", "bluetooth": "藍牙", "usb": "USB"}
SOURCE_ALIASES = {"數位": "other", "檔案直送": "other", "null sink": "other", "file": "other", "bt": "bluetooth"}
METRICS = ("score", "tail_wait", "first_latency")
LATENCY_FIELDS = {"tail_wait": "stt_tail_wait", "first_latency": "first_stt_latency"}
LATENCY_TITLES = {"tail_wait": "錄完等待 (metrics.stt_tail_wait)", "first_latency": "第一片推論耗時 (metrics.first_stt_latency)"}
SKIP_DIRS = {".cc_scratch", ".git", "__pycache__"}
OPENCC_WARNING = "⚠ 無 OpenCC，中文／粵語 CER 偏高"
OPENCC_COMPARE_NOTE = "中文／粵語的差值也不準"
SKIP_LABELS = {"unreadable": "讀不了", "not_done": "state 不是 done", "no_transcript": "沒有 transcript",
               "unknown_fixture": "fixture 不認得", "no_engine": "推不出引擎", "no_score": "算不出分數 (缺 cn2an／rapidfuzz？)",
               "before_since": "早於 --since", "after_until": "晚於 --until"}
LATENCY_SKIP_LABEL = "缺 metrics.{field} (沒有、null、不是數字或負數)"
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


def expand_roots(roots):
    """P210：根目錄參數 → (存在的路徑清單, 不存在的參數清單)。參數含 * ? [ 而且路徑本身不存在時，用 glob.glob 展開
    (Windows 的 cmd／PowerShell 不展開萬用字元)；展開不到就算不存在。順序照參數，同一個路徑只留一次。"""
    out, missing = [], []
    for r in roots:
        r = str(r)
        if os.path.exists(r):
            hits = [r]
        elif any(c in r for c in "*?["):
            hits = sorted(glob.glob(r))
        else:
            hits = []
        if not hits:
            missing.append(r)
        for h in hits:
            if h not in out:
                out.append(h)
    return out, missing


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
                d = json.loads(p.read_text(encoding="utf-8-sig"))      # P210：容許 BOM
            except (OSError, ValueError):
                d = None
            self._cache[name] = d if isinstance(d, dict) and isinstance(d.get("lines"), list) else None
        return self._cache[name]


def fixture_lang(name: str, fx: dict) -> str:
    """fixture 的 lang (或 language) 欄；沒有才照名稱：meeting_<語系>_…，其他 (meeting_<N>min 等) 是中文。
    lang 欄照 punct_audit.detect_lang 正規化 (P210)：依 - 或 _ 切開取第一段、套 punct_audit.ALIAS (zh-TW、zh_Hant → zh；cmn → zh)。"""
    for k in ("lang", "language"):
        v = fx.get(k)
        if isinstance(v, str) and v.strip():
            base = re.split(r"[-_]", v.strip().lower())[0]
            return punct_audit.ALIAS.get(base, base)
    m = re.match(r"meeting_([a-z]{2,3})_", name or "")
    return m.group(1) if m else "zh"


def reference(fx: dict, lang: str) -> str:
    """參考稿：照 scoring.transcript_checks (e2e.py) 接 lines：不用空白分字的語系直接接，其他用空白接。"""
    return ("" if lang in CER_LANGS else " ").join(t for _, t in fx["lines"])


def infer_engine(res: dict):
    """即時稿引擎：metrics.live_asr (轉小寫，P210)；舊格式 (12-07 前) 照切片計數推。推不出來回 None。"""
    m = res.get("metrics") if isinstance(res.get("metrics"), dict) else {}
    v = m.get("live_asr")
    if isinstance(v, str) and v.strip():
        return v.strip().lower()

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
    """收音：metrics.record_source (先轉小寫再套別名，P210：Bluetooth→bluetooth)；沒有就看檔名 (e2e_bt_* 藍牙、含 usb 是 USB、其他數位)。"""
    m = res.get("metrics") if isinstance(res.get("metrics"), dict) else {}
    v = m.get("record_source")
    if isinstance(v, str) and v.strip():
        return resolve_source(v.strip().lower()) or v.strip().lower()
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
        raise argparse.ArgumentTypeError(f"--since／--until 要 YYYY-MM-DD：{s!r}")


def latency_value(res: dict, field: str):
    """metrics.<field> (秒)；沒有、null、bool、不是有限數字、負數都回 None。"""
    m = res.get("metrics") if isinstance(res.get("metrics"), dict) else {}
    v = m.get(field)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0:
        return None
    return float(v)


def collect(roots, fixtures_dir: Path = HERE / "fixtures", since=None, score=default_score, until=None, metric="score"):
    """回傳 (runs, skipped)。runs：每場一個 dict；skipped：{原因: [路徑…]}。since／until 看 mtime 的本地日期，兩端都含。
    metric 是 tail_wait／first_latency (P207) 時：score 欄放秒數、metric 欄是「秒」，不看 transcript、不評分；欄位缺的記在 skipped["no_metric"]。"""
    fxs = Fixtures(fixtures_dir)
    lat = LATENCY_FIELDS.get(metric)
    runs, skipped = [], {k: [] for k in SKIP_LABELS}
    if lat:
        skipped["no_metric"] = []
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
        if until and datetime.date.fromtimestamp(mtime) > until:
            skipped["after_until"].append(pp)
            continue
        if res.get("state") != "done":
            skipped["not_done"].append(pp)
            continue
        hyp = res.get("transcript")
        if not lat and (not isinstance(hyp, str) or not hyp.strip()):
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
        if lat:
            sec = latency_value(res, lat)
            if sec is None:
                skipped["no_metric"].append(pp)
                continue
            runs.append({"path": pp, "mtime": mtime, "fixture": name, "lang": lang, "engine": engine,
                         "source": infer_source(res, p), "metric": "秒", "score": sec})
            continue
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


def _secs(v):
    return f"{v:.1f} 秒"


def _fmt(metric):
    return _pct if metric == "score" else _secs


def _tenths(v):
    """秒 → 0.1 秒為單位的整數 (--compare 的差用顯示值相減)。"""
    return int(round(v * 10))


def _sstats(v):
    return f"{v:+.1f} 秒"


def latency_stats(cell_list, sv=None) -> dict:
    """{收音: {引擎: {"median", "max", "cells"}}}：每個收音下每個引擎所有格的最新一場 (表上顯示的值) 的中位數、最大值；SenseVoice 不支援的語系不算。"""
    sv = sv_supported() if sv is None else sv
    vals = {}
    for c in cell_list:
        if c["engine"] == "sensevoice" and c["lang"] not in sv:
            continue
        vals.setdefault(c["source"], {}).setdefault(c["engine"], []).append(c["latest"])
    return {s: {e: {"median": round(statistics.median(v), 4), "max": max(v), "cells": len(v)} for e, v in sorted(d.items())}
            for s, d in sorted(vals.items())}


def _skip_labels(skipped, metric="score"):
    labels = dict(SKIP_LABELS)
    if metric in LATENCY_FIELDS:
        labels["no_metric"] = LATENCY_SKIP_LABEL.format(field=LATENCY_FIELDS[metric])
    return labels


def render_md(cell_list, skipped, sv=None, metric="score") -> str:
    sv = sv_supported() if sv is None else sv
    lat = metric in LATENCY_FIELDS
    f = _fmt(metric)
    stats = latency_stats(cell_list, sv) if lat else {}
    lines = ["# 語系 × 即時稿引擎 " + (LATENCY_TITLES[metric] + "，單位：秒" if lat else "CER／WER"), ""]
    if opencc_missing(cell_list) and not lat:
        lines += [OPENCC_WARNING, ""]
    if lat:
        lines += ["格子是最新一場的秒數；場數 >1 時加 (n=場數，中位數)。「不支援」＝SenseVoice 不支援這個語系；「—」＝沒資料 (或該場沒有這個欄位，見表尾「沒收進表的檔」)。"
                  "表尾是每個引擎在這個收音下所有格 (表上的值) 的中位數與最大值。", ""]
    else:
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
            cell_metric = next(iter(row.values()))["metric"]
            vals = []
            for e in engines:
                if e == "sensevoice" and lang not in sv:
                    vals.append("不支援")
                elif e not in row:
                    vals.append("—")
                else:
                    c = row[e]
                    vals.append(f(c["latest"]) + (f" (n={c['n']}，中位 {f(c['median'])})" if c["n"] > 1 else ""))
            lines.append(f"| {lang} ({fx}) | {cell_metric} | " + " | ".join(vals) + " |")
        if lat:
            st = stats.get(src, {})
            for key, label in (("median", "中位數 (全語系)"), ("max", "最大值 (全語系)")):
                lines.append(f"| {label} | 秒 | " + " | ".join(f(st[e][key]) if e in st else "—" for e in engines) + " |")
        lines.append("")
    total = sum(len(v) for v in skipped.values())
    lines += [f"## 沒收進表的檔：{total} 份", ""]
    for k, label in _skip_labels(skipped, metric).items():
        if skipped.get(k):
            lines.append(f"- {label}：{len(skipped[k])} 份")
            lines += [f"  - {p}" for p in skipped[k]]
    return "\n".join(lines).rstrip() + "\n"


# ---------- --compare A B (P204) ----------

def resolve_source(label: str, extra=()):
    """收音標籤 → key：key (不分大小寫)、SOURCE_LABELS 的顯示名稱、SOURCE_ALIASES；extra 是資料裡另外出現的 key。認不得回 None。"""
    s = (label or "").strip()
    keys = list(SOURCES) + [k for k in extra if k not in SOURCES]
    for k in keys:
        if s.lower() == k.lower():
            return k
    for k, v in SOURCE_LABELS.items():
        if s == v:
            return k
    return SOURCE_ALIASES.get(s) or SOURCE_ALIASES.get(s.lower())


def source_choices() -> str:
    """錯誤訊息用：可用的標籤清單。"""
    alias = {}
    for a, k in SOURCE_ALIASES.items():
        alias.setdefault(k, []).append(a)
    return "；".join(f"{k} ({'、'.join([SOURCE_LABELS[k]] + alias.get(k, []))})" for k in SOURCES)


def _bp(v):
    """分數 → 0.01% 為單位的整數 (基點)。"""
    return int(round(v * 10000))


def compare(cell_list, a: str, b: str, sv=None, metric="score") -> dict:
    """A、B 兩種收音並排。回傳 {"a", "b", "rows": [...], "summary": {...}}。
    rows 每格：lang、fixture、engine、metric、a／b (中位數或 None)、na／nb (場數)、diff (百分點；tail_wait／first_latency 時是秒，兩邊都有才有)、unsupported。"""
    lat = metric in LATENCY_FIELDS
    sv = sv_supported() if sv is None else sv
    side = {a: {}, b: {}}
    for c in cell_list:
        if c["source"] in side:
            side[c["source"]][(c["lang"], c["fixture"], c["engine"])] = c
    keys = sorted(set(side[a]) | set(side[b]))
    rows = []
    for k in keys:
        lang, fx, eng = k
        ca, cb = side[a].get(k), side[b].get(k)
        unsup = eng == "sensevoice" and lang not in sv
        va = ca["median"] if ca else None
        vb = cb["median"] if cb else None
        diff = None
        if va is not None and vb is not None and not unsup:
            diff = (_tenths(vb) - _tenths(va)) / 10 if lat else (_bp(vb) - _bp(va)) / 100
        rows.append({"lang": lang, "fixture": fx, "engine": eng, "metric": (ca or cb)["metric"], "a": va, "b": vb,
                     "na": ca["n"] if ca else 0, "nb": cb["n"] if cb else 0, "diff": diff, "unsupported": unsup})
    paired = [r for r in rows if r["diff"] is not None]
    per_engine = {}
    for r in paired:
        per_engine.setdefault(r["engine"], []).append(r["diff"])
    means = {e: {"mean": round(sum(v) / len(v), 2), "cells": len(v)} for e, v in per_engine.items()}
    worst = sorted(paired, key=lambda r: (-r["diff"], r["lang"], r["fixture"], r["engine"]))[:3]
    return {"a": a, "b": b, "rows": rows, **({"metric": metric, "unit": "秒"} if lat else {}),
            "summary": {"engines": means,
                        "worst": [{"lang": r["lang"], "fixture": r["fixture"], "engine": r["engine"], "diff": r["diff"]}
                                  for r in worst]}}


def _side(v, n, f=_pct):
    if v is None:
        return "—"
    return f(v) + (f" (n={n})" if n > 1 else "")


def _pts(d):
    return f"{d:+.2f} 點"


def render_compare_md(cmp: dict, skipped, cell_list=(), sv=None, metric="score") -> str:
    """--compare 的 Markdown：表頭說明、並排表、表尾摘要、沒收進表的檔。"""
    sv = sv_supported() if sv is None else sv
    a, b = cmp["a"], cmp["b"]
    la, lb = SOURCE_LABELS.get(a, a), SOURCE_LABELS.get(b, b)
    lat = metric in LATENCY_FIELDS
    f, pts = (_secs, _sstats) if lat else (_pct, _pts)
    lines = [f"# 收音比較：{la} → {lb}" + (f"　{LATENCY_TITLES[metric]}，單位：秒" if lat else ""), ""]
    if opencc_missing([c for c in cell_list if c["source"] in (a, b)]) and not lat:
        lines += [f"{OPENCC_WARNING} ({OPENCC_COMPARE_NOTE})", ""]
    if lat:
        lines += [f"格子是「A 秒 → B 秒 (差 ±x.x 秒)」，A＝{la}、B＝{lb}；兩邊都用中位數，場數 >1 時加 (n=場數)。"
                  "差＝B − A，單位是秒 (例：5.1 秒 → 7.4 秒 是 +2.3 秒)；正值是 B 比 A 慢 (等越久越差)。"
                  "只有一邊有資料時那邊標「—」、不算差；「不支援」＝SenseVoice 不支援這個語系。", ""]
    else:
        lines += [f"格子是「A 值 → B 值 (差 ±x.xx 點)」，A＝{la}、B＝{lb}；兩邊都用中位數，場數 >1 時加 (n=場數)。"
                  "差＝B − A，單位是百分點 (例：2.62% → 4.77% 是 +2.15 點)；正值是 B 比 A 高 (CER／WER 越高越差)。"
                  "只有一邊有資料時那邊標「—」、不算差；「不支援」＝SenseVoice 不支援這個語系。", ""]
    rows = cmp["rows"]
    extra = sorted({r["engine"] for r in rows} - set(ENGINES))
    engines = list(ENGINES) + extra
    if not rows:
        lines += ["(兩種收音都沒有可以用的結果)", ""]
    else:
        lines += ["| 語系 (fixture) | 指標 | " + " | ".join(ENGINE_LABELS.get(e, e) for e in engines) + " |",
                  "|---|---|" + "---|" * len(engines)]
        for lang, fx in sorted({(r["lang"], r["fixture"]) for r in rows}):
            row = {r["engine"]: r for r in rows if r["lang"] == lang and r["fixture"] == fx}
            cell_metric = next(iter(row.values()))["metric"]
            vals = []
            for e in engines:
                if e == "sensevoice" and lang not in sv:
                    vals.append("不支援")
                elif e not in row:
                    vals.append("—")
                else:
                    r = row[e]
                    s = f"{_side(r['a'], r['na'], f)} → {_side(r['b'], r['nb'], f)}"
                    if r["diff"] is not None:
                        s += f" (差 {pts(r['diff'])})"
                    vals.append(s)
            lines.append(f"| {lang} ({fx}) | {cell_metric} | " + " | ".join(vals) + " |")
        lines.append("")
    summ = cmp["summary"]
    if summ["engines"]:
        parts = [f"{ENGINE_LABELS.get(e, e)} 平均 {pts(summ['engines'][e]['mean'])} ({summ['engines'][e]['cells']} 格)"
                 for e in engines if e in summ["engines"]]
        worst = "、".join(f"{w['lang']} ({w['fixture']}) {ENGINE_LABELS.get(w['engine'], w['engine'])} {pts(w['diff'])}"
                         for w in summ["worst"])
        lines += [f"摘要 ({lb} 比 {la}，只算兩邊都有的格)：" + "；".join(parts) + f"。最差 {len(summ['worst'])} 格：{worst}", ""]
    else:
        lines += [f"摘要 ({lb} 比 {la})：沒有兩邊都有的格", ""]
    total = sum(len(v) for v in skipped.values())
    lines += [f"## 沒收進表的檔：{total} 份", ""]
    for k, label in _skip_labels(skipped, metric).items():
        if skipped.get(k):
            lines.append(f"- {label}：{len(skipped[k])} 份")
            lines += [f"  - {p}" for p in skipped[k]]
    return "\n".join(lines).rstrip() + "\n"


def main(argv=None) -> int:
    for st in (sys.stdout, sys.stderr):          # Windows 的 cp950 印不出韓文；P210：要在 parse_args 之前 (--help 的「−」cp950 也編不出來)
        if hasattr(st, "reconfigure"):
            st.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="語系 × 即時稿引擎 CER／WER 矩陣 (彙總多份 e2e json)")
    ap.add_argument("roots", nargs="+", help="要遞迴找 e2e*.json 的目錄 (或檔案)")
    ap.add_argument("--since", type=_date, default=None,
                    help="只收這天 (檔案 mtime，本地時間) 以後的；複製結果時要保留 mtime (scp -p、rsync -t、tar 保留時間)")
    ap.add_argument("--until", type=_date, default=None,
                    help="只收這天 (檔案 mtime，本地時間，含當天) 以前的；「最新一場」也看 mtime")
    ap.add_argument("--compare", nargs=2, metavar=("A", "B"), default=None,
                    help="兩種收音並排比較 (key、顯示名稱或別名，例：檔案直送 藍牙)；差＝B − A，單位百分點")
    ap.add_argument("--metric", choices=METRICS, default="score",
                    help="score＝CER／WER (預設)；tail_wait＝錄完等待秒數 (metrics.stt_tail_wait)；first_latency＝第一片推論耗時秒數 (metrics.first_stt_latency)")
    ap.add_argument("--json", default=None, help="另存每格與每場的結果")
    ap.add_argument("--md", default=None, help="另存 Markdown 表")
    ap.add_argument("--fixtures", default=str(HERE / "fixtures"), help="fixture 目錄 (預設 tools/e2e/fixtures)")
    a = ap.parse_args(argv)
    if a.since and a.until and a.until < a.since:
        ap.error(f"--until ({a.until}) 早於 --since ({a.since})")
    roots, missing = expand_roots(a.roots)       # P210：自己展開萬用字元 (Windows 不展開)
    for r in missing:
        print(f"警告：根目錄不存在 (萬用字元也展開不到)：{r}", file=sys.stderr)
    lat = a.metric in LATENCY_FIELDS
    runs, skipped = collect(roots, Path(a.fixtures), a.since, until=a.until, metric=a.metric)
    pair = None
    if a.compare:
        extra = sorted({r["source"] for r in runs} - set(SOURCES))     # P210：資料裡出現的其他收音也認得
        pair = [resolve_source(x, extra) for x in a.compare]
        bad = [x for x, k in zip(a.compare, pair) if k is None]
        if bad:
            ap.error(f"--compare 不認得的收音標籤：{'、'.join(bad)}；可用的：{source_choices()}")
        if pair[0] == pair[1]:
            ap.error(f"--compare 的 A、B 是同一種收音：{pair[0]}")
    if not roots:
        print("錯誤：沒有一個根目錄存在，沒有結果可以彙總", file=sys.stderr)
        return 2
    if not find_reports(roots):
        print(f"錯誤：根目錄裡找不到任何 e2e*.json：{'、'.join(roots)}", file=sys.stderr)
        return 2
    cl = cells(runs)
    cmp = None
    if pair:
        cmp = compare(cl, pair[0], pair[1], metric=a.metric)
        if opencc_missing([c for c in cl if c["source"] in pair]) and not lat:
            print(f"警告：{OPENCC_WARNING}，{OPENCC_COMPARE_NOTE} (scoring._CC is None：to_tw 不轉換，參考稿「台」對不上產品輸出的「臺」)",
                  file=sys.stderr)
        md = render_compare_md(cmp, skipped, cl, metric=a.metric)
    else:
        if opencc_missing(cl) and not lat:
            print(f"警告：{OPENCC_WARNING} (scoring._CC is None：to_tw 不轉換，參考稿「台」對不上產品輸出的「臺」)", file=sys.stderr)
        md = render_md(cl, skipped, metric=a.metric)
    print(md, end="")
    if a.md:
        Path(a.md).write_text(md, encoding="utf-8")
    if a.json:
        out = {"cells": cl, "runs": runs, "skipped": skipped, "opencc": scoring._CC is not None}
        if lat:
            out["metric"] = a.metric
            out["stats"] = latency_stats(cl)
        if cmp is not None:
            out["compare"] = cmp
        Path(a.json).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
