#!/usr/bin/env python3
"""FLEURS 的句子接成一份測資：16 kHz 單聲道 wav＋e2e fixture json (P170)。只讀本機已經有的 FLEURS，不下載。

FLEURS 同一句會由 2～3 個人連著念 (西文 test 前 40 句只有 16 句不同)；片一長，模型把重複的句子只寫一次，被算成漏字。
比片長、切法時要加 --distinct：同一句 (id 相同) 只取 test.tsv 裡第一次出現的那個人，再照 tsv 順序取前 N 句。

語言目錄 (HF google/fleurs)：test.tsv、test/*.wav。test.tsv 沒有標題列，tab 分隔 7 欄：
  id、file_name、raw_transcription、transcription、字母切分、num_samples、gender
wav 不是 16 kHz 單聲道整數 PCM 時用 ffmpeg 轉 (同 gen_lang_audio.py)；沒有 ffmpeg 就停下來。

usage:
  fleurs_fixture.py <語言目錄，例 es_419> --out <輸出資料夾> [-n 40] [--distinct] [--gap 1.0] [--dbfs -20] [--name 名稱] [--lang es]
輸出 <名稱>.wav、<名稱>.json；名稱預設 fleurs_<語系><句數>[_distinct]。
"""
import argparse
import hashlib
import json
import math
import os
import shutil
import subprocess
import sys
import wave

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from audio_level import FRAME_S, _dbfs, _decode  # noqa: E402

SR = 16000
PEAK_DBFS = -1.0
PEAK = int(32768 * 10 ** (PEAK_DBFS / 20))        # 16 bit 的峰值上限 (往下取整：不超過 -1 dBFS)
SPEECH_RATIO = 0.10                               # 框的 RMS ≥ 最大框的 10% 算語音段
LANGS = {"cmn": "zh"}                             # FLEURS 目錄名稱的開頭和這裡的語系不同的


# ---------- 讀
def read_tsv(folder):
    """test.tsv → [{id, file, text, num_samples, gender}]，照檔案順序。格式不對丟 ValueError (含行號)。"""
    with open(os.path.join(folder, "test.tsv"), encoding="utf-8", newline="") as f:
        text = f.read()
    rows = []
    for k, line in enumerate(text.split("\n"), 1):          # 不用 splitlines (原文可能有 U+2028)、不用 csv (引號照原樣)
        line = line.rstrip("\r")
        if not line.strip():
            continue
        c = line.split("\t")
        if len(c) != 7 or not c[0].strip() or not c[5].strip().isdigit():
            raise ValueError(f"test.tsv 第 {k} 行不是 FLEURS 的 7 欄 (id、file_name、raw_transcription、transcription、字母切分、num_samples、gender)：{len(c)} 欄")
        rows.append({"id": c[0].strip(), "file": c[1].strip(), "text": c[2].strip(), "num_samples": int(c[5]), "gender": c[6].strip()})
    return rows


def pick(rows, n, distinct):
    """照 tsv 順序取前 n 句；distinct：同一個 id 只留第一次出現的 (先去重，再取前 n 句)。"""
    if distinct:
        seen = set()
        rows = [r for r in rows if not (r["id"] in seen or seen.add(r["id"]))]
    return rows[:n]


def read_audio(path):
    """→ (16 kHz 單聲道 float 取樣, 有沒有用 ffmpeg 轉)。"""
    try:
        with wave.open(path, "rb") as w:
            if (w.getframerate(), w.getnchannels()) == (SR, 1):
                raw, width = w.readframes(w.getnframes()), w.getsampwidth()
                return _decode(raw[:len(raw) // width * width], width), False
            why = f"{w.getframerate()} Hz、{w.getnchannels()} 聲道"
    except (wave.Error, EOFError) as e:              # 浮點數的 wav 也在這裡 (標準函式庫的 wave 不支援)
        why = str(e) or type(e).__name__
    name = os.path.basename(path)
    if not shutil.which("ffmpeg"):
        raise ValueError(f"{name} 不是 16 kHz 單聲道整數 PCM ({why})，這台也沒有 ffmpeg 可以轉")
    try:
        raw = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", path, "-f", "s16le", "-ac", "1", "-ar", str(SR), "-"],
                             capture_output=True, check=True).stdout
    except (subprocess.CalledProcessError, OSError) as e:
        raise ValueError(f"{name} ({why}) 用 ffmpeg 轉不了：{(getattr(e, 'stderr', b'') or b'').decode('utf-8', 'replace').strip() or e}") from e
    return _decode(raw[:len(raw) // 2 * 2], 2), True          # 16 bit：浮點輸出混成單聲道會大 3 dB


# ---------- 音量
def speech_rms(x):
    """語音段的 RMS：20 ms 一框，RMS ≥ 最大框 10% 的框。結尾不滿一框的不算 (除非整句只有它)；靜音回傳 0。"""
    n = int(round(SR * FRAME_S))
    full = len(x) // n
    sq = x * x
    p = sq[:full * n].reshape(full, n).mean(axis=1) if full else sq.mean(keepdims=True) if len(sq) else np.zeros(1)
    top = p.max()
    return math.sqrt(p[p >= top * SPEECH_RATIO ** 2].mean()) if top > 0 else 0.0


def normalize(x, target_dbfs):
    """語音段 RMS 拉到 target_dbfs；拉完峰值超過 -1 dBFS 就整句一起壓回 -1 (不削波)。靜音原樣回傳。"""
    level = _dbfs(speech_rms(x))
    if level is None:
        return x
    gain = 10 ** ((target_dbfs - level) / 20)
    return x * min(gain, PEAK / 32768 / float(np.abs(x).max()))


def build(folder, rows, gap_s, target_dbfs):
    """→ (int16 取樣, 用 ffmpeg 轉的檔數, 靜音的檔名)。"""
    gap, pieces, converted, silent = np.zeros(int(round(SR * gap_s)), dtype="<i2"), [], 0, []
    for r in rows:
        x, conv = read_audio(os.path.join(folder, "test", r["file"]))
        converted += conv
        if not x.any():
            silent.append(r["file"])
        limit = (-32768, 32767)
        if target_dbfs is not None:
            x, limit = normalize(x, target_dbfs), (-PEAK, PEAK)
        if pieces:
            pieces.append(gap)
        pieces.append(np.clip(np.rint(x * 32768), *limit).astype("<i2"))
    return np.concatenate(pieces), converted, silent


# ---------- 輸出
def lang_of(dirname):
    """FLEURS 的目錄名稱 → fixture 的 lang (es_419 → es、yue_hant_hk → yue、cmn_hans_cn → zh)。"""
    head = dirname.split("_")[0].lower()
    return LANGS.get(head, head)


def fixture(name, dirname, lang, rows, duration_s, sha256, gap_s, distinct, target_dbfs):
    """和 meeting_*_short 相同的欄位；FLEURS 沒有會議的檢查點，facts 那些是空的。lines 的說話人一律 "A" (FLEURS 只有性別，不知道是誰)。"""
    return {"schema": 1, "title": f"FLEURS {dirname} test，{len(rows)} 句" + ("（不重複）" if distinct else ""), "minutes": round(duration_s / 60, 1), "lang": lang,
            "facts": {}, "recap_facts": {}, "topic_keywords": [], "topic_keywords_alt": [], "n_topics": 0,
            "lines": [["A", r["text"]] for r in rows],
            "audio": {"file": f"{name}.wav", "sr": SR, "duration_s": round(duration_s, 2), "sha256": sha256, "gen": "tools/e2e/fleurs_fixture.py"},
            "source": {"dir": dirname, "split": "test", "ids": [r["id"] for r in rows], "files": [r["file"] for r in rows],
                       "distinct": distinct, "target_dbfs": target_dbfs, "gap_s": gap_s}}


def _target(v):
    x = float(v)
    if not (math.isfinite(x) and x < 0):
        raise argparse.ArgumentTypeError("要小於 0 (dBFS)")
    return x


def _gap(v):
    x = float(v)
    if not (math.isfinite(x) and x >= 0):
        raise argparse.ArgumentTypeError("不能是負的")
    return x


def _count(v):
    n = int(v)
    if n < 1:
        raise argparse.ArgumentTypeError("至少 1 句")
    return n


def main(argv=None):
    ap = argparse.ArgumentParser(description="FLEURS 的句子接成一份測資 (wav＋e2e fixture)")
    ap.add_argument("folder", help="FLEURS 的語言目錄 (裡面有 test.tsv、test/*.wav)，例：…/es_419")
    ap.add_argument("--out", required=True, help="輸出資料夾")
    ap.add_argument("-n", type=_count, default=40, help="取幾句 (預設 40；--distinct 時是去重之後)")
    ap.add_argument("--distinct", action="store_true", help="同一句 (id 相同) 只取 tsv 裡第一個人念的")
    ap.add_argument("--gap", type=_gap, default=1.0, help="句和句之間的靜音秒數 (預設 1.0)")
    ap.add_argument("--dbfs", type=_target, default=None, help="每句語音段的 RMS 拉到這個 dBFS，峰值 ≤ -1 (例 -20；預設不動)")
    ap.add_argument("--name", default=None, help="輸出的檔名 (不含副檔名)")
    ap.add_argument("--lang", default=None, help="fixture 的 lang (預設從目錄名稱看)")
    a = ap.parse_args(argv)
    for st in (sys.stdout, sys.stderr):          # Windows 的 cp950 印不出外語
        if hasattr(st, "reconfigure"):
            st.reconfigure(encoding="utf-8")
    folder = os.path.normpath(a.folder)
    dirname = os.path.basename(os.path.abspath(folder))         # 只記最後一層：fixture 裡不放機器的目錄結構
    try:
        rows = pick(read_tsv(folder), a.n, a.distinct)
        if not rows:
            raise ValueError("test.tsv 裡沒有句子")
        pcm, converted, silent = build(folder, rows, a.gap, a.dbfs)
    except (OSError, ValueError) as e:
        print(f"讀不了 {dirname}：{e}", file=sys.stderr)
        return 1
    lang = a.lang or lang_of(dirname)
    name = a.name or f"fleurs_{lang}{len(rows)}{'_distinct' if a.distinct else ''}"
    os.makedirs(a.out, exist_ok=True)
    wav = os.path.join(a.out, f"{name}.wav")
    with wave.open(wav, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())
    with open(wav, "rb") as f:
        sha = hashlib.sha256(f.read()).hexdigest()
    with open(os.path.join(a.out, f"{name}.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(fixture(name, dirname, lang, rows, len(pcm) / SR, sha, a.gap, a.distinct, a.dbfs), f, ensure_ascii=False, indent=1)
        f.write("\n")
    if len(rows) < a.n:
        print(f"注意：{dirname} {'去重之後' if a.distinct else ''}只有 {len(rows)} 句，不到 {a.n} 句", file=sys.stderr)
    if converted:
        print(f"注意：{converted} 個檔不是 16 kHz 單聲道整數 PCM，用 ffmpeg 轉過", file=sys.stderr)
    if silent:
        print(f"注意：整句都是靜音：{'、'.join(silent)}", file=sys.stderr)
    ids = [r["id"] for r in rows]
    print(f"{wav}：{len(rows)} 句 (不同的 {len(set(ids))} 句，相鄰同句 {sum(x == y for x, y in zip(ids, ids[1:]))} 處)，{len(pcm) / SR:.1f} 秒")
    return 0


if __name__ == "__main__":
    sys.exit(main())
