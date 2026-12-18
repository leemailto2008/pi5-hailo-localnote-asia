#!/usr/bin/env python3
"""錄音母帶的音量／底噪／固定音／開頭靜音／削波／零值空洞 (P216；PC 編號 P215)。

usage: python3 tools/e2e/master_level_audit.py <根目錄或檔案…> [--json out.json] [--md out.md] [--strict]
                                              [--ffmpeg 路徑] [--fixtures tools/e2e/fixtures]

背景 (12-18 實測)：Whisper 走 USB 多錯是因為 USB 收音很小聲 (每 5 秒中位 −45 dBFS；檔案 −25、藍牙 −16)；藍牙底噪大、有固定頻率的音
(不播聲音時藍牙耳麥 −37 dBFS＋270 Hz)。這支工具把每份母帶的這些量一次算出來，每晚的測試可以直接看。

找哪些檔 (遞迴，略過 audit_common.SKIP_DIRS：.git、.cc_scratch、__pycache__、pt_tmp*、node_modules)：
  - 新母帶：檔名是 master.ogg (矩陣腳本 12-18 起每場存在結果資料夾)；也收 master.wav。
  - 舊母帶：目錄名符合 masters* (不分大小寫) 的目錄裡、直接放的 *.ogg (也收 *.wav)。
  - 根目錄參數直接給檔案時，副檔名是 .ogg／.wav／.mp3／.flac 就收 (名稱照下面同樣規則解析)。
  - 根目錄重疊或 symlink 指到同一個檔：照 os.path.realpath 去重。
  - 根目錄參數含 * ? [ 而且路徑不存在時自己 glob 展開 (audit_common.expand_roots，Windows 的 cmd／PowerShell 不展開)。

名稱解析 (--json 每份檔都帶 path、source／source_from、engine／engine_from、fixture／fixture_from、case、report)：
  新母帶 (master.*)：看同資料夾的 e2e*.json (和 engine_matrix 一樣的樣式；utf-8-sig 讀)，排序後第一份「讀得了、是物件」的那份 (report)。
    - 收音 = metrics.record_source (先轉小寫，再照 engine_matrix.resolve_source：bt→bluetooth、file→other…；不認得照原值小寫)
             → source_from "metrics.record_source"；
      沒有這欄時照 engine_matrix.infer_source 看 e2e json 的檔名：e2e_bt_* → bluetooth、含 usb → usb (source_from "e2e_filename")，
      其他 → other (source_from "e2e_filename?default"，和 engine_matrix 一樣預設數位)。
    - 引擎 = engine_matrix.infer_engine：metrics.live_asr (轉小寫) → engine_from "metrics.live_asr"；
      舊格式照 stt_qwen_chunks／stt_sv_chunks／stt_npu_chunks 推 → "chunk_counts"。
    - fixture = fixture_lookup.lookup (e2e json 的 fixture 欄 → fixture_from "e2e_json"；沒有就看 suite.json、檔案直送 wav 名、label
      → "fixture_lookup")。
    - 同資料夾有好幾份 e2e json 而且收音／引擎／fixture 判出來不一樣：照第一份，該欄的 *_from 後面加 "?conflict"。
    - 沒有 e2e json (或都讀不了)：source／engine 是 "unknown"，*_from 是 "none"，fixture 是 null。
  舊母帶 (masters*/ 裡的檔)：檔名 <日期>_<時間>_<case>_<收音>.<副檔名>
    (日期 YYYYMMDD 或 YYYY-MM-DD；時間 HHMM、HHMMSS，可用 - 或 : 分隔；不分大小寫)。
    - 收音 = 最後一段照 engine_matrix.resolve_source (bt、usb、bluetooth、other、file…) → source_from "master_filename"；
      最後一段不認得 → source "unknown"、source_from "none"，那一段算進 case。
    - case = 時間後面到收音前面的部分 (例 whisper10、en_long_whisper)。fixture 不從 case 猜 (null，fixture_from "none")。
    - 引擎 = case 用 _ 或 - 切開，逐段比 whisper／sensevoice／sv／qwen06／qwen17／qwen (後面可接數字，例 whisper10)：
      只有一種 → engine_from "master_filename_case"；有兩種以上 → "unknown"、"master_filename_case?ambiguous"；沒有 → "unknown"、"none"。
    - 檔名不符合樣式：source／engine 都是 "unknown"、"none"，case 是 null。
  直接給的其他檔名：都是 "unknown"／"none"。

解碼：ffmpeg (shutil.which("ffmpeg") 或 --ffmpeg) 解成 16 kHz mono float32 (-f f32le，stdout 用 bytes 收，list 參數、不經 shell)。
  多聲道由 ffmpeg 混成一軌 (-ac 1，ffmpeg 預設是 (L+R)×0.707：左右相同的立體聲會比單聲道高 3.01 dB；
  產品錄的母帶是 16 kHz mono，不受影響)。整份放進記憶體：1 小時約 230 MB。
  有要量的檔但找不到 ffmpeg：stderr 寫原因，結束碼 2。單一檔解不開：列進「沒收進表」(decode_failed)，--strict 時結束碼 2。

量 (全部在 16 kHz mono 上算；功率 0 的段 dBFS 記 −120.0)：
  - overall_dbfs：整份 RMS。全幅正弦 −3.01，全幅方波 0。
  - seg5_median_dbfs／seg5_p10_dbfs：每 5 秒一段 (只算滿 5 秒的段；整份不到 5 秒就整份當一段) 的 RMS dBFS，取中位數與第 10 百分位
    (numpy.percentile 線性內插，對 dB 值算)。
  - noise_floor_dbfs：每 0.1 秒一框 (結尾不滿一框的不算，除非整份不到一框)，排除整框都是數位零值的框 (零值空洞另外算，不是底噪)，
    取 RMS 最小的 10% 框 (至少 1 框，ceil) 的平均功率 → dBFS。全部框都是零值時為 null。
  - noise_peaks_hz：上面那些最安靜的框各自加 Hann 窗做 FFT (0.1 秒 → 10 Hz 解析度)，功率平均後，排除 < 40 Hz，
    取局部最大值裡最強的 3 個頻率 (由強到弱；功率是 0 的不算)。
  - leading_silence_s：第一段語音前的秒數。門檻 = max(−50 dBFS, min(底噪 + 12 dB, 整體 − 15 dB))；
    從頭找第一個「連續 3 框 (0.3 秒) RMS 都 ≥ 門檻」的位置，它的開頭時間就是靜音秒數。找不到語音 → 等於整份長度，speech_found false。
    「整體 − 15 dB」是整份都在講話 (最安靜 10% 也是語音) 時的上限；限制：整份只有比 −50 dBFS 大的穩定雜訊 (例 藍牙不播聲音)
    時，雜訊也會被當成語音 (開頭靜音 0)，只靠能量分不出來。
  - clip_ratio：|x| ≥ 0.999 的樣本比例。
  - zero_gaps／zero_gap_s：連續數位零值 (x == 0) ≥ 100 ms 的段數與總秒數。
  - duration_s：秒數。
  四捨五入：dB 兩位、秒三位、clip_ratio 六位。

輸出：stdout 印 Markdown (收音 × 引擎 摘要表＋每份檔一列，照 收音、引擎、fixture／case、檔名 排序)；--md 另存同內容，--json 另存逐檔結果
  (寫檔一律 utf-8、newline="\n")。根目錄全都不能用、或一份母帶都沒找到：stderr 寫原因，--strict 結束碼 2 (沒加 0)。
  stdout／stderr 在 parse_args 之前換成 UTF-8 (Windows cp950 重導或接管線時 --help 不會當)。

只用合成音測過，未用真實資料驗證 (Mac 上沒有母帶)；未在 Windows／Pi 驗證。
"""
import argparse
import fnmatch
import json
import math
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import audit_common  # noqa: E402
import engine_matrix  # noqa: E402
import fixture_lookup  # noqa: E402

RATE = 16000
SEG_S = 5.0
FRAME_S = 0.1
QUIET_FRAC = 0.10
PEAK_MIN_HZ = 40.0
N_PEAKS = 3
SPEECH_ABS_DBFS = -50.0
SPEECH_OVER_NOISE_DB = 12.0
SPEECH_UNDER_OVERALL_DB = 15.0
SPEECH_RUN_FRAMES = 3
CLIP_LEVEL = 0.999
ZERO_GAP_S = 0.1
FLOOR_DBFS = -120.0
DECODE_TIMEOUT_S = 1800

MASTER_NAMES = ("master.ogg", "master.wav")
LEGACY_EXTS = (".ogg", ".wav")
DIRECT_EXTS = (".ogg", ".wav", ".mp3", ".flac")
LEGACY_DIR = "masters*"
_LEGACY_RE = re.compile(r"(\d{4}-?\d{2}-?\d{2})_(\d{2}[-:]?\d{2}(?:[-:]?\d{2})?)_(.+)\.[A-Za-z0-9]+", re.I)
_ENGINE_TOKEN = re.compile(r"(whisper|sensevoice|sv|qwen17|qwen06|qwen)\d*", re.I)
ENGINE_TOKENS = {"whisper": "whisper", "sensevoice": "sensevoice", "sv": "sensevoice",
                 "qwen17": "qwen17", "qwen06": "qwen06", "qwen": "qwen"}
SKIP_LABELS = {"decode_failed": "ffmpeg 解不開", "duplicate": "同一個檔 (realpath 重複)"}
UNKNOWN = "unknown"


# ---------------------------------------------------------------- 找檔、名稱解析

def _posix(p):
    return str(p).replace("\\", "/")


def _is_legacy_dir(name):
    return fnmatch.fnmatch(name.lower(), LEGACY_DIR)


def kind_of(path):
    """檔案路徑 → "master"、"legacy" 或 None (不收)。"""
    name = os.path.basename(path)
    if name.lower() in MASTER_NAMES:
        return "master"
    if name.lower().endswith(LEGACY_EXTS) and _is_legacy_dir(os.path.basename(os.path.dirname(os.path.abspath(path)))):
        return "legacy"
    return None


def find_files(roots):
    """根目錄 (或檔案) 清單 → ([(實際路徑, 顯示名稱)], {"duplicate": [...]}, [不能用的參數])。"""
    found, missing = audit_common.expand_roots(roots)
    out, seen, dup = [], set(), []

    def add(p, shown):
        rp = os.path.realpath(p)
        if rp in seen:
            dup.append(_posix(p))
            return
        seen.add(rp)
        out.append((p, shown))

    usable = 0
    for r in found:
        if os.path.isfile(r):
            if r.lower().endswith(DIRECT_EXTS):
                usable += 1
                add(r, _posix(os.path.basename(r)))
            else:
                missing.append(r)
            continue
        if not os.path.isdir(r):
            missing.append(r)
            continue
        usable += 1
        top = os.path.basename(os.path.normpath(os.path.abspath(r)))
        for d, files in audit_common.walk(r):
            for f in files:
                p = os.path.join(d, f)
                if kind_of(p) and os.path.isfile(p):
                    add(p, _posix(os.path.join(top, os.path.relpath(p, r))))
    return out, {"duplicate": dup}, missing, usable


def _read_json(p):
    try:
        d = json.loads(Path(p).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) else None


def _source_of_report(res, report_path):
    m = res.get("metrics") if isinstance(res.get("metrics"), dict) else {}
    v = m.get("record_source")
    if isinstance(v, str) and v.strip():
        return engine_matrix.infer_source(res, Path(report_path)), "metrics.record_source"
    src = engine_matrix.infer_source(res, Path(report_path))
    return src, ("e2e_filename?default" if src == "other" else "e2e_filename")


def parse_master(path, fxs):
    """新母帶：同資料夾的 e2e*.json → 名稱欄位 dict。"""
    folder = os.path.dirname(os.path.abspath(path))
    try:
        names = sorted(n for n in os.listdir(folder) if n.startswith("e2e") and n.endswith(".json"))
    except OSError:
        names = []
    picks = []
    for n in names:
        p = os.path.join(folder, n)
        res = _read_json(p) if os.path.isfile(p) else None
        if res is None:
            continue
        src, src_from = _source_of_report(res, p)
        eng = engine_matrix.infer_engine(res)
        m = res.get("metrics") if isinstance(res.get("metrics"), dict) else {}
        live = m.get("live_asr")
        eng_from = "none" if not eng else ("metrics.live_asr" if isinstance(live, str) and live.strip() else "chunk_counts")
        fx, _ = fixture_lookup.lookup(folder, res.get("job"), [res], fxs.get, wav=True)
        fx_from = ("e2e_json" if fixture_lookup.field(res) else "fixture_lookup") if fx else "none"
        picks.append({"report": _posix(p), "source": src, "source_from": src_from, "engine": eng or UNKNOWN,
                      "engine_from": eng_from, "fixture": fx, "fixture_from": fx_from})
    if not picks:
        return {"report": None, "source": UNKNOWN, "source_from": "none", "engine": UNKNOWN, "engine_from": "none",
                "fixture": None, "fixture_from": "none", "case": None}
    first = dict(picks[0], case=None)
    for k in ("source", "engine", "fixture"):
        if any(p[k] != first[k] for p in picks[1:]):
            first[f"{k}_from"] += "?conflict"
    return first


def engine_from_case(case):
    """舊母帶的 case → (引擎, 來源)。"""
    hits = []
    for tok in re.split(r"[_-]", case or ""):
        m = _ENGINE_TOKEN.fullmatch(tok)
        if m:
            e = ENGINE_TOKENS[m.group(1).lower()]
            if e not in hits:
                hits.append(e)
    if len(hits) == 1:
        return hits[0], "master_filename_case"
    if len(hits) > 1:
        return UNKNOWN, "master_filename_case?ambiguous"
    return UNKNOWN, "none"


def parse_legacy(name):
    """舊母帶檔名 → 名稱欄位 dict。"""
    out = {"report": None, "source": UNKNOWN, "source_from": "none", "engine": UNKNOWN, "engine_from": "none",
           "fixture": None, "fixture_from": "none", "case": None}
    m = _LEGACY_RE.fullmatch(name)
    if not m:
        return out
    rest = m.group(3)
    case = rest
    if "_" in rest:
        head, last = rest.rsplit("_", 1)
        src = engine_matrix.resolve_source(last)
        if src and head:
            out.update(source=src, source_from="master_filename")
            case = head
    out["case"] = case
    out["engine"], out["engine_from"] = engine_from_case(case)
    return out


def parse_names(path, fxs):
    k = kind_of(path)
    if k == "master":
        return parse_master(path, fxs)
    if k == "legacy":
        return parse_legacy(os.path.basename(path))
    return parse_legacy("")


# ---------------------------------------------------------------- 解碼、量測

def find_ffmpeg(explicit=None):
    if explicit:
        return explicit if os.path.isfile(explicit) else shutil.which(explicit)
    return shutil.which("ffmpeg")


def decode(path, ffmpeg, rate=RATE, timeout=DECODE_TIMEOUT_S):
    """ffmpeg → 16 kHz mono float32 numpy 陣列。失敗丟 RuntimeError (訊息是 ffmpeg stderr 最後一行)。"""
    import numpy as np
    cmd = [ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-i", os.path.abspath(path),
           "-vn", "-ac", "1", "-ar", str(rate), "-f", "f32le", "-"]
    try:
        p = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise RuntimeError(f"{type(e).__name__}: {e}") from e
    if p.returncode != 0:
        err = p.stderr.decode("utf-8", errors="replace").strip().splitlines()
        raise RuntimeError(f"ffmpeg 結束碼 {p.returncode}：{err[-1] if err else ''}")
    raw = p.stdout[:len(p.stdout) // 4 * 4]
    return np.frombuffer(raw, "<f4").astype(np.float64)


def _db(power):
    return round(10 * math.log10(power), 2) if power > 0 else FLOOR_DBFS


def _frames(x, n):
    """切成長度 n 的框 (結尾不滿的丟掉；整份不到一框時整份當一框)。"""
    full = len(x) // n
    if full == 0:
        return [x] if len(x) else []
    return list(x[:full * n].reshape(full, n))


def measure(x, rate=RATE):
    """樣本 (−1～1 的 float 陣列) → 量測 dict (欄位見模組 docstring)。"""
    import numpy as np
    x = np.asarray(x, dtype=np.float64)
    n = len(x)
    out = {"duration_s": round(n / rate, 3), "overall_dbfs": None, "seg5_median_dbfs": None, "seg5_p10_dbfs": None,
           "noise_floor_dbfs": None, "noise_peaks_hz": [], "leading_silence_s": None, "speech_found": False,
           "clip_ratio": None, "zero_gaps": 0, "zero_gap_s": 0.0}
    if n == 0:
        return out
    overall = float(np.mean(x * x))
    out["overall_dbfs"] = _db(overall)
    seg = [float(np.mean(s * s)) for s in _frames(x, int(round(SEG_S * rate)))]
    seg_db = np.array([_db(p) for p in seg])
    out["seg5_median_dbfs"] = round(float(np.median(seg_db)), 2)
    out["seg5_p10_dbfs"] = round(float(np.percentile(seg_db, 10)), 2)

    fl = int(round(FRAME_S * rate))
    frames = _frames(x, fl)
    fpow = np.array([float(np.mean(f * f)) for f in frames])
    nonzero = [i for i, f in enumerate(frames) if np.any(f != 0)]
    nf_db = None
    if nonzero:
        k = max(1, math.ceil(len(nonzero) * QUIET_FRAC))
        quiet = sorted(nonzero, key=lambda i: (fpow[i], i))[:k]
        nf_db = _db(float(np.mean(fpow[quiet])))
        out["noise_floor_dbfs"] = nf_db
        out["noise_peaks_hz"] = _peaks([frames[i] for i in quiet], rate)

    thr = max(SPEECH_ABS_DBFS, min((nf_db if nf_db is not None else FLOOR_DBFS) + SPEECH_OVER_NOISE_DB,
                                   out["overall_dbfs"] - SPEECH_UNDER_OVERALL_DB))
    loud = [_db(p) >= thr for p in fpow]
    run = min(SPEECH_RUN_FRAMES, len(loud))
    out["leading_silence_s"] = out["duration_s"]
    for i in range(len(loud) - run + 1):
        if all(loud[i:i + run]):
            out["leading_silence_s"] = round(i * FRAME_S, 3)
            out["speech_found"] = True
            break

    out["clip_ratio"] = round(float(np.count_nonzero(np.abs(x) >= CLIP_LEVEL)) / n, 6)
    gaps, gap_n = _zero_runs(x, int(round(ZERO_GAP_S * rate)))
    out["zero_gaps"], out["zero_gap_s"] = gaps, round(gap_n / rate, 3)
    return out


def _peaks(frames, rate):
    import numpy as np
    n = len(frames[0])
    if any(len(f) != n for f in frames):
        frames = [f for f in frames if len(f) == n]
    win = np.hanning(n)
    spec = np.mean([np.abs(np.fft.rfft(f * win)) ** 2 for f in frames], axis=0)
    freqs = np.fft.rfftfreq(n, 1.0 / rate)
    idx = [i for i in range(len(spec)) if freqs[i] >= PEAK_MIN_HZ and spec[i] > 0
           and (i == 0 or spec[i] > spec[i - 1]) and (i == len(spec) - 1 or spec[i] >= spec[i + 1])]
    idx.sort(key=lambda i: (-spec[i], i))
    return [round(float(freqs[i]), 1) for i in idx[:N_PEAKS]]


def _zero_runs(x, min_len):
    """連續 x == 0 的段：(長度 ≥ min_len 的段數, 這些段的總樣本數)。"""
    import numpy as np
    z = np.concatenate(([0], (x == 0).astype(np.int8), [0]))
    d = np.diff(z)
    starts, ends = np.flatnonzero(d == 1), np.flatnonzero(d == -1)
    lens = ends - starts
    big = lens[lens >= min_len]
    return int(len(big)), int(big.sum())


# ---------------------------------------------------------------- 彙總、輸出

def audit(roots, fixtures=None, ffmpeg=None, decoder=decode):
    """→ {"files": [...], "skipped": {原因: [路徑]}, "missing": [...], "usable_roots": n}。ffmpeg 是 None 而且有檔時丟 FileNotFoundError。"""
    fxs = audit_common.Fixtures(fixtures or os.path.join(HERE, "fixtures"))
    files, skipped, missing, usable = find_files(roots)
    skipped = {"decode_failed": [], **skipped}
    rows = []
    if files and ffmpeg is None and decoder is decode:
        raise FileNotFoundError("找不到 ffmpeg")
    for p, shown in files:
        names = parse_names(p, fxs)
        try:
            x = decoder(p, ffmpeg)
        except RuntimeError as e:
            skipped["decode_failed"].append({"path": _posix(p), "file": shown, "error": str(e)})
            continue
        rows.append({"path": _posix(p), "file": shown, **names, **measure(x)})
    rows.sort(key=lambda r: (r["source"], r["engine"], r["fixture"] or "", r["case"] or "", r["file"]))
    return {"files": rows, "skipped": skipped, "missing": missing, "usable_roots": usable}


def _cell(v):
    return re.sub(r"\s", " ", str(v)).replace("|", "／")


def _f(v, nd=1):
    return "—" if v is None else f"{v:.{nd}f}"


def _median(vals):
    vals = sorted(v for v in vals if v is not None)
    if not vals:
        return None
    m = len(vals) // 2
    return vals[m] if len(vals) % 2 else (vals[m - 1] + vals[m]) / 2


def render(result):
    rows = result["files"]
    L = ["# 母帶音量稽核", "", f"共 {len(rows)} 份母帶。dBFS：全幅正弦 −3.01；功率 0 記 {FLOOR_DBFS:.0f}。", ""]
    L += ["## 收音 × 引擎 摘要", "", "| 收音 | 引擎 | 份數 | 整體 dBFS 中位 | 5 秒中位的中位 | 底噪中位 | 有削波 | 有零值空洞 |",
          "|---|---|---|---|---|---|---|---|"]
    groups = {}
    for r in rows:
        groups.setdefault((r["source"], r["engine"]), []).append(r)
    for (s, e), g in sorted(groups.items()):
        L.append(f"| {_cell(s)} | {_cell(e)} | {len(g)} | {_f(_median(r['overall_dbfs'] for r in g))} | "
                 f"{_f(_median(r['seg5_median_dbfs'] for r in g))} | {_f(_median(r['noise_floor_dbfs'] for r in g))} | "
                 f"{sum(1 for r in g if r['clip_ratio'])} | {sum(1 for r in g if r['zero_gaps'])} |")
    L += ["", "## 每份母帶", "",
          "| 收音 | 引擎 | fixture／case | 檔 | 長度 s | 整體 dBFS | 5 秒中位 | 5 秒最小 10% | 底噪 dBFS | 底噪最強頻率 Hz | 開頭靜音 s | 削波 % | 零值空洞 (段／秒) |",
          "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        fx = r["fixture"] or (f"({r['case']})" if r["case"] else "?")
        lead = _f(r["leading_silence_s"]) + ("" if r["speech_found"] else " (沒有語音)")
        peaks = "、".join(f"{p:g}" for p in r["noise_peaks_hz"]) or "—"
        clip = "—" if r["clip_ratio"] is None else f"{r['clip_ratio'] * 100:.3f}"
        L.append(f"| {_cell(r['source'])} | {_cell(r['engine'])} | {_cell(fx)} | {_cell(r['file'])} | {_f(r['duration_s'])} | "
                 f"{_f(r['overall_dbfs'])} | {_f(r['seg5_median_dbfs'])} | {_f(r['seg5_p10_dbfs'])} | {_f(r['noise_floor_dbfs'])} | "
                 f"{peaks} | {lead} | {clip} | {r['zero_gaps']}／{_f(r['zero_gap_s'], 2)} |")
    sk = result["skipped"]
    if any(sk.values()):
        L += ["", "## 沒收進表", ""]
        for k, v in sk.items():
            for it in v:
                if isinstance(it, dict):
                    L.append(f"- {SKIP_LABELS.get(k, k)}：{_cell(it['file'])}：{_cell(it['error'])}")
                else:
                    L.append(f"- {SKIP_LABELS.get(k, k)}：{_cell(it)}")
    L += ["", "名稱來源 (source_from／engine_from) 見 --json；只用合成音測過，未用真實資料驗證。"]
    return "\n".join(L) + "\n"


def _write(path, text):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def main(argv=None):
    for st in (sys.stdout, sys.stderr):          # Windows cp950：要在 parse_args 之前 (--help 也要印得出來)
        if hasattr(st, "reconfigure"):
            st.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="錄音母帶的音量／底噪／固定音／開頭靜音／削波／零值空洞 (master.ogg、masters*/*.ogg)")
    ap.add_argument("roots", nargs="+", help="要遞迴找母帶的目錄 (或直接給音檔)；含 * ? [ 時自己展開")
    ap.add_argument("--json", default=None, help="另存逐檔結果 (path、source／source_from、engine／engine_from、fixture…)")
    ap.add_argument("--md", default=None, help="另存 Markdown (stdout 照印)")
    ap.add_argument("--strict", action="store_true", help="根目錄不能用、0 份母帶或有檔解不開時結束碼 2")
    ap.add_argument("--ffmpeg", default=None, help="ffmpeg 的路徑 (預設在 PATH 找)")
    ap.add_argument("--fixtures", default=os.path.join(HERE, "fixtures"), help="fixture 目錄 (預設 tools/e2e/fixtures)")
    a = ap.parse_args(argv)
    ff = find_ffmpeg(a.ffmpeg)
    try:
        res = audit(a.roots, a.fixtures, ff)
    except FileNotFoundError:
        print(f"錯誤：找不到 ffmpeg ({a.ffmpeg or 'PATH 裡沒有 ffmpeg'})；請安裝 ffmpeg 或用 --ffmpeg 指定路徑", file=sys.stderr)
        return 2
    for r in res["missing"]:
        print(f"警告：根目錄不存在或不能用 (萬用字元也展開不到、或不是目錄／音檔)：{r}", file=sys.stderr)
    bad = False
    if not res["usable_roots"]:
        print("警告：沒有一個根目錄能用，什麼都沒掃到", file=sys.stderr)
        bad = True
    elif not res["files"] and not res["skipped"]["decode_failed"]:
        print(f"警告：根目錄裡一份母帶都沒有 (master.ogg／master.wav、masters*/ 裡的 .ogg／.wav)：{'、'.join(a.roots)}", file=sys.stderr)
        bad = True
    for it in res["skipped"]["decode_failed"]:
        print(f"警告：解不開：{it['file']}：{it['error']}", file=sys.stderr)
        bad = True
    if res["missing"]:
        bad = True
    md = render(res)
    sys.stdout.write(md)
    if a.md:
        _write(a.md, md)
    if a.json:
        _write(a.json, json.dumps({"version": 1, "files": res["files"], "skipped": res["skipped"], "missing": res["missing"]},
                                  ensure_ascii=False, indent=1) + "\n")
    return 2 if (a.strict and bad) else 0


if __name__ == "__main__":
    for st in (sys.stdout, sys.stderr):
        if hasattr(st, "reconfigure"):
            st.reconfigure(encoding="utf-8")
    sys.exit(main())
