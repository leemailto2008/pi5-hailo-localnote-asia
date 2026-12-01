#!/usr/bin/env python3
"""Whisper HEF 離線比較 (Small vs Medium…)：同一份測資切固定長度片段，逐片用 HailoWhisperEngine 辨識 (含引擎後處理)，
算 WER (英文，詞) 或 cer_num (中文) 與每片耗時。在 Pi 上、服務閒置時跑；NPU 和 hailo-ollama 共用群組 (與服務相同)。
usage: python3 whisper_ab.py --repo <deploy dir> --hef A.hef --case en_short:en --case 5min:zh [--chunk 8] [--out x.json]
(一次一個 HEF：引擎沒有 release，換 HEF 用另一個行程，NPU 記憶體才會放掉；whisper_ab.sh 依序跑)
case = <fixture 名 (meeting_<名>.json／.wav)>:<語言 en|zh|auto>"""
import argparse
import json
import os
import sys
import time
import wave

import numpy as np


def load_wav(path):
    with wave.open(path, "rb") as w:
        if w.getframerate() != 16000 or w.getnchannels() != 1 or w.getsampwidth() != 2:
            raise ValueError(f"{path}: 需要 16 kHz mono 16-bit")
        return np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0


def reference(fx):
    return " ".join(x[1] if isinstance(x, (list, tuple)) else x["text"] if isinstance(x, dict) else str(x) for x in fx["lines"])


def wer_en(ref, hyp):
    from rapidfuzz.distance import Levenshtein
    norm = lambda s: "".join(c.lower() if c.isalnum() or c.isspace() else " " for c in s).split()
    r, h = norm(ref), norm(hyp)
    return Levenshtein.distance(r, h) / max(1, len(r))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    ap.add_argument("--hef", required=True)
    ap.add_argument("--case", action="append", required=True)
    ap.add_argument("--chunk", type=float, default=8.0)
    ap.add_argument("--group", default=os.environ.get("HAILO_OLLAMA_VDEVICE_GROUP_ID", "HAILO_OLLAMA_SHARED"))
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    import logging
    logging.basicConfig(level=logging.WARNING, format="%(message)s")   # 引擎載入失敗的原因 (只記在 logger)
    sys.path.insert(0, a.repo)
    sys.path.insert(0, os.path.join(a.repo, "tools", "e2e"))
    import scoring
    from hailo_whisper.engine import HailoWhisperEngine
    data = os.path.join(os.path.dirname(a.repo.rstrip("/")), "data")
    results = []
    for hef in [a.hef]:
        t0 = time.time()
        eng = HailoWhisperEngine(hef_path=hef, group_id=a.group)
        load_s = round(time.time() - t0, 1)
        name = os.path.basename(hef)
        if not eng.is_hardware_accelerated():
            print(f"{name}: 載入失敗 ({load_s}s)", flush=True)
            results.append({"hef": name, "load_s": load_s, "error": "init failed"})
            continue
        print(f"{name}: 載入 {load_s}s", flush=True)
        for case in a.case:
            label, lang = case.split(":")
            fx = json.load(open(os.path.join(a.repo, "tools", "e2e", "fixtures", f"meeting_{label}.json"), encoding="utf-8"))
            audio = load_wav(os.path.join(data, f"meeting_{label}.wav"))
            n = int(a.chunk * 16000)
            texts, secs, timeouts = [], [], 0
            for i in range(0, len(audio), n):
                t = time.time()
                r = eng.transcribe(audio[i:i + n], language=lang)
                secs.append(time.time() - t)
                if r.get("error"):
                    timeouts += 1
                texts.append((r.get("text") or "").strip())
            hyp = " ".join(x for x in texts if x)
            ref = reference(fx)
            score = {"wer": round(wer_en(ref, hyp), 4)} if lang == "en" else {"cer_num": scoring.cer_num(ref, hyp)}
            row = {"hef": name, "case": label, "lang": lang, "load_s": load_s, "chunks": len(secs), "errors": timeouts,
                   "sec_p50": round(float(np.median(secs)), 2), "sec_max": round(max(secs), 2),
                   "rtf": round(sum(secs) / (len(audio) / 16000), 3), **score, "text": hyp}
            results.append(row)
            print(json.dumps({k: v for k, v in row.items() if k != "text"}, ensure_ascii=False), flush=True)
        del eng
    if a.out:
        json.dump(results, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("WHISPER AB DONE", time.strftime("%T"), flush=True)


if __name__ == "__main__":
    main()
