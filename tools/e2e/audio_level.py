#!/usr/bin/env python3
"""測試音檔的音量檢查 (P160)：用喇叭播、麥克風收 (--play-sink) 時，音檔太小聲會讓訊噪比太低，辨識變差的原因就不是模型。
12-11 韓文 FLEURS 測資整份平均 -37.7 dB (中文會議測資 -24.8 dB)：藍牙 SenseVoice CER 31.6%，統一音量後 7.68%，和檔案直送 7.73% 差不多。

量的是「每段」的 RMS (P160b)：20 ms 一框，> -50 dBFS 算有聲；停頓 ≥ 0.3 s 切段；≥ 0.5 s 的段才算。看段 RMS 的中位數和最小聲的 10% (第 10 百分位)。
P160 原本取 ≥ 最大框 10% 的框，只量到最大聲的說話人：fleurs_ko40 大小聲的人混在一起，小聲的全被排除，被判成正常。
單位 dBFS：全幅方波是 0，全幅正弦是 -3.01。
多聲道把各聲道的功率平均 (不是先混成一軌：左右反相時混音會變成靜音)。只用 numpy 和標準函式庫的 wave，讀整數 PCM 的 WAV。

usage (列出音量表，Markdown)：
  audio_level.py /home/pi/ln_e2e/data                 # 資料夾：底下每個 .wav
  audio_level.py a.wav b.wav
e2e.py、run_suite.py 有 --play-sink 時，開跑前會自動量一次：段 RMS 中位不在 -30～-10 dBFS，
或最小聲 10% 低於 -32 dBFS，印警告 (stderr)，不擋。
12-25 門檻 -38 → -32：德文 FLEURS 40 句最小聲 10% 是 -37.7，沒警告就拿去錄藍牙；那場低於 -30 dBFS 的 9 句錯 70.8%、
正常音量 (> -22) 的 14 句 13.5% (`.cc_scratch/verify/err_by_level.py`)。會議測資 26 份都在 -26.1 以上。
"""
import argparse
import math
import os
import sys
import wave

TARGET_DBFS = -20.0
TOLERANCE_DB = 10.0          # 段 RMS 中位要在 -30～-10 dBFS
QUIET_P10_DBFS = -32.0       # 最小聲 10% 的段要 ≥ 這個值 (有人特別小聲)
FRAME_S = 0.020
VOICED_DBFS = -50.0          # 框的 RMS 超過這個值算有聲
PAUSE_FRAMES = 15            # 0.3 秒：停頓這麼久就切段
MIN_SEG_FRAMES = 25          # 0.5 秒：段 (頭一個到最後一個有聲框) 要這麼長才算
_CHUNK_FRAMES = 3000         # 一次讀 3000 框 (60 秒)：長音檔不會一次全部進記憶體


def _dbfs(rms):
    return 20 * math.log10(rms) if rms > 0 else None


def _decode(raw, width):
    """整數 PCM → -1.0～1.0。"""
    import numpy as np
    if width == 1:                                   # 8 bit WAV 是無號的
        return (np.frombuffer(raw, np.uint8).astype(np.float64) - 128) / 128
    if width == 2:
        return np.frombuffer(raw, "<i2").astype(np.float64) / 32768
    if width == 3:
        b = np.frombuffer(raw, np.uint8).reshape(-1, 3).astype(np.int32)
        v = b[:, 0] | (b[:, 1] << 8) | (b[:, 2] << 16)
        return np.where(v >= 1 << 23, v - (1 << 24), v).astype(np.float64) / (1 << 23)
    if width == 4:
        return np.frombuffer(raw, "<i4").astype(np.float64) / (1 << 31)
    raise ValueError(f"不支援的取樣寬度：{width} bytes")


def measure(path):
    """回傳 dict：duration_s、segments (段數)、seg_median_dbfs、seg_p10_dbfs (最小聲的 10%)、mean_dbfs (整份 RMS)、peak_dbfs。
    整份靜音 (或沒有樣本) 時 dBFS 都是 None；有聲音但沒有一框 > -50 dBFS 時只有 seg_ 開頭的是 None。
    讀不了的檔丟例外 (wave.Error、OSError、EOFError、ValueError)。"""
    import numpy as np
    powers, total, n_samples, peak, n_frames = [], 0.0, 0, 0.0, 0
    with wave.open(path, "rb") as w:
        rate, ch, width = w.getframerate(), w.getnchannels(), w.getsampwidth()
        n = max(1, int(round(rate * FRAME_S)))
        while True:
            raw = w.readframes(n * _CHUNK_FRAMES)
            raw = raw[:len(raw) // (ch * width) * (ch * width)]        # 檔案被截斷時，最後半個取樣不要
            if not raw:
                break
            x = _decode(raw, width)
            peak = max(peak, float(np.abs(x).max()))
            sq = (x * x).reshape(-1, ch).mean(axis=1)
            total, n_samples = total + float(sq.sum()), n_samples + len(sq)
            full = len(sq) // n
            if full:
                powers.append(sq[:full * n].reshape(full, n).mean(axis=1))
            elif n_frames == 0:                      # 整份不到 20 ms：當作一框
                powers.append(np.array([sq.mean()]))
            n_frames += max(1, full)                 # 結尾不滿一框的不算 (除非整份只有它)
    out = {"duration_s": round(n_samples / rate, 3), "segments": 0, "seg_median_dbfs": None, "seg_p10_dbfs": None,
           "mean_dbfs": None, "peak_dbfs": None}
    if not n_samples or peak <= 0:
        return out
    out.update(mean_dbfs=round(_dbfs(math.sqrt(total / n_samples)), 2), peak_dbfs=round(_dbfs(peak), 2))
    seg = _segment_levels(np.concatenate(powers))
    if len(seg):
        out.update(segments=len(seg), seg_median_dbfs=round(float(np.median(seg)), 2), seg_p10_dbfs=round(float(np.percentile(seg, 10)), 2))
    return out


def _segment_levels(p):
    """每框的功率 → 每段的 RMS (dBFS)。段內不到 0.3 秒的停頓算在段裡。整份沒有一段滿 0.5 秒時 (短檔)，改用全部的段。"""
    import numpy as np
    idx = np.flatnonzero(p > 10 ** (VOICED_DBFS / 10))
    if not len(idx):
        return []
    runs = np.split(idx, np.flatnonzero(np.diff(idx) > PAUSE_FRAMES) + 1)
    spans = [(r[0], r[-1] + 1) for r in runs]
    spans = [s for s in spans if s[1] - s[0] >= MIN_SEG_FRAMES] or spans
    return [10 * math.log10(p[a:b].mean()) for a, b in spans]


def verdict(m):
    """音量正常回傳空字串，不正常回傳一句說明。"""
    if m["peak_dbfs"] is None:
        return "整份靜音"
    if m["seg_median_dbfs"] is None:
        return f"太小聲 (沒有超過 {VOICED_DBFS:g} dBFS 的聲音)"
    med, p10, out = m["seg_median_dbfs"], m["seg_p10_dbfs"], []
    if abs(med - TARGET_DBFS) > TOLERANCE_DB:
        out.append("太大聲" if med > TARGET_DBFS else "太小聲")
    if p10 < QUIET_P10_DBFS:
        out.append("有的段特別小聲")
    if out and m["peak_dbfs"] + TARGET_DBFS - med > 0 and med < TARGET_DBFS:
        out.append("整份調到目標會削波")
    return "，".join(out)


def warn_if_off(wavs, out=None):
    """開跑前檢查：音量不對或量不到的印警告，不擋 (任何錯誤都不往外丟)。回傳警告的清單。"""
    warnings = []
    for wav in dict.fromkeys(wavs):
        try:
            m = measure(wav)
            v = verdict(m)
            if v:
                lv = "" if m["seg_median_dbfs"] is None else (
                    f"段 RMS 中位 {m['seg_median_dbfs']:.1f} dBFS (要 {TARGET_DBFS:g}±{TOLERANCE_DB:g})、"
                    f"最小聲 10% {m['seg_p10_dbfs']:.1f} dBFS (要 ≥ {QUIET_P10_DBFS:g})；")
                warnings.append(f"[音量警告] {wav}：{lv}{v}。用喇叭播時訊噪比會不對，辨識結果不能和其他測資比")
        except FileNotFoundError:
            continue                                 # 檔案不在：後面跑的時候自己會報
        except Exception as e:
            warnings.append(f"[音量警告] {wav}：量不到音量 ({type(e).__name__}: {e})")
    for msg in warnings:
        try:
            print(msg, file=out or sys.stderr, flush=True)
        except Exception:                            # 例如 Windows 的 cp950 印不出檔名：不能因為印警告擋住測試
            pass
    return warnings


def find_wavs(paths):
    out = []
    for p in paths:
        if os.path.isdir(p):
            for d, dirs, files in os.walk(p):
                dirs.sort()
                out += [os.path.join(d, f) for f in sorted(files) if f.lower().endswith(".wav")]
        else:
            out.append(p)
    return [p.replace(os.sep, "/") for p in out]


def table(paths):
    """Markdown 音量表。"""
    def num(v):
        return "-" if v is None else f"{v:.1f}"
    rows = ["| 音檔 | 秒 | 段數 | 段 RMS 中位 (dBFS) | 最小聲 10% (dBFS) | 整份 RMS (dBFS) | 峰值 (dBFS) | 判定 |", "|---|---|---|---|---|---|---|---|"]
    for p in paths:
        try:
            m = measure(p)
        except Exception as e:
            rows.append(f"| {os.path.basename(p)} | - | - | - | - | - | - | 量不到：{type(e).__name__}: {e} |")
            continue
        rows.append(f"| {os.path.basename(p)} | {m['duration_s']:.1f} | {m['segments']} | {num(m['seg_median_dbfs'])} | {num(m['seg_p10_dbfs'])} | {num(m['mean_dbfs'])} | "
                    f"{num(m['peak_dbfs'])} | {verdict(m) or '正常'} |")
    return "\n".join(rows)


def main(argv=None):
    ap = argparse.ArgumentParser(description="列出測試音檔的音量 (Markdown 表)")
    ap.add_argument("paths", nargs="+", help="WAV 檔或資料夾")
    a = ap.parse_args(argv)
    wavs = find_wavs(a.paths)
    if not wavs:
        ap.error("沒有找到 .wav")
    print(table(wavs))
    return 0


if __name__ == "__main__":
    sys.exit(main())
