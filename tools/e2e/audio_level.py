#!/usr/bin/env python3
"""測試音檔的音量檢查 (P160)：用喇叭播、麥克風收 (--play-sink) 時，音檔太小聲會讓訊噪比太低，辨識變差的原因就不是模型。
12-11 韓文 FLEURS 測資整份平均 -37.7 dB (中文會議測資 -24.8 dB)：藍牙 SenseVoice CER 31.6%，統一音量後 7.68%，和檔案直送 7.73% 差不多。

量的是語音段的 RMS：20 ms 一框，只取 RMS ≥ 最大框 10% 的框，把這些框的功率平均。單位 dBFS：全幅方波是 0，全幅正弦是 -3.01。
多聲道把各聲道的功率平均 (不是先混成一軌：左右反相時混音會變成靜音)。只用 numpy 和標準函式庫的 wave，讀整數 PCM 的 WAV。

usage (列出音量表，Markdown)：
  audio_level.py /home/pi/ln_e2e/data                 # 資料夾：底下每個 .wav
  audio_level.py a.wav b.wav
e2e.py、run_suite.py 有 --play-sink 時，開跑前會自動量一次：和 -20 dBFS 差超過 10 dB 印警告 (stderr)，不擋。
"""
import argparse
import math
import os
import sys
import wave

TARGET_DBFS = -20.0
TOLERANCE_DB = 10.0
FRAME_S = 0.020
SPEECH_RATIO = 0.10          # 語音段：框的 RMS ≥ 最大框的 10% (-20 dB)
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
    """回傳 dict：duration_s、speech_dbfs (語音段 RMS)、mean_dbfs (整份 RMS)、peak_dbfs、speech_ratio (語音段占的比例)。
    整份靜音 (或沒有樣本) 時三個 dBFS 都是 None。讀不了的檔丟例外 (wave.Error、OSError、EOFError、ValueError)。"""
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
    out = {"duration_s": round(n_samples / rate, 3), "speech_dbfs": None, "mean_dbfs": None, "peak_dbfs": None, "speech_ratio": 0.0}
    p = np.concatenate(powers) if powers else np.zeros(0)
    if not len(p) or peak <= 0 or p.max() <= 0:
        return out
    speech = p[p >= p.max() * SPEECH_RATIO ** 2]     # 比的是 RMS，功率要用比例的平方
    out.update(speech_dbfs=round(_dbfs(math.sqrt(float(speech.mean()))), 2), mean_dbfs=round(_dbfs(math.sqrt(total / n_samples)), 2),
               peak_dbfs=round(_dbfs(peak), 2), speech_ratio=round(len(speech) / len(p), 4))
    return out


def verdict(m):
    """音量正常回傳空字串，不正常回傳一句說明。"""
    if m["speech_dbfs"] is None:
        return "整份靜音"
    diff = m["speech_dbfs"] - TARGET_DBFS
    if abs(diff) <= TOLERANCE_DB:
        return ""
    s = f"太{'大' if diff > 0 else '小'}聲 ({diff:+.1f} dB)"
    if m["peak_dbfs"] - diff > 0:
        s += "，調到目標會削波"
    return s


def warn_if_off(wavs, out=None):
    """開跑前檢查：音量不對或量不到的印警告，不擋 (任何錯誤都不往外丟)。回傳警告的清單。"""
    warnings = []
    for wav in dict.fromkeys(wavs):
        try:
            m = measure(wav)
            v = verdict(m)
            if v:
                lv = "" if m["speech_dbfs"] is None else f"語音段 {m['speech_dbfs']:.1f} dBFS，目標 {TARGET_DBFS:g}±{TOLERANCE_DB:g}；"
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
    rows = ["| 音檔 | 秒 | 語音段 RMS (dBFS) | 整份 RMS (dBFS) | 峰值 (dBFS) | 語音占比 | 判定 |", "|---|---|---|---|---|---|---|"]
    for p in paths:
        try:
            m = measure(p)
        except Exception as e:
            rows.append(f"| {os.path.basename(p)} | - | - | - | - | - | 量不到：{type(e).__name__}: {e} |")
            continue
        rows.append(f"| {os.path.basename(p)} | {m['duration_s']:.1f} | {num(m['speech_dbfs'])} | {num(m['mean_dbfs'])} | "
                    f"{num(m['peak_dbfs'])} | {m['speech_ratio']:.0%} | {verdict(m) or '正常'} |")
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
