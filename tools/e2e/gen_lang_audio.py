"""外語測試會議 (fixture 帶 voices，例 meeting_fr_short.json)：edge-tts 三個法文聲線逐句合成 → 16 kHz 單聲道 wav (同一人句間 0.5 s、換人 0.9 s)。
usage: python3 tools/e2e/gen_lang_audio.py <fixture json> <輸出 wav>
"""
import asyncio
import json
import os
import subprocess
import sys
import tempfile

import edge_tts
import numpy as np

FIX, OUT = sys.argv[1], sys.argv[2]
SR = 16000
fx = json.load(open(FIX, encoding="utf-8"))
voices = fx["voices"]


async def synth(text, voice, path):
    for v in [voice] + [x for x in voices.values() if x != voice]:   # 限流時改用同一場的其他聲線
        for _ in range(3):
            try:
                await edge_tts.Communicate(text, v).save(path)
                if os.path.getsize(path) > 1000:
                    return v
            except Exception as e:   # 偶發限流 ("No audio was received")：重試、換聲線
                print("retry", v, type(e).__name__, e, flush=True)
                await asyncio.sleep(2)
    raise RuntimeError(f"合成失敗：{text[:40]}")


async def main():
    pieces, prev = [], None
    with tempfile.TemporaryDirectory() as td:
        for i, (spk, text) in enumerate(fx["lines"]):
            mp3 = os.path.join(td, f"{i}.mp3")
            used = await synth(text, voices[spk], mp3)
            raw = subprocess.run(["ffmpeg", "-v", "error", "-i", mp3, "-f", "s16le", "-ac", "1", "-ar", str(SR), "-"],
                                 capture_output=True, check=True).stdout
            if prev is not None:
                pieces.append(np.zeros(int(SR * (0.5 if spk == prev else 0.9)), dtype=np.int16))
            pieces.append(np.frombuffer(raw, dtype=np.int16))
            prev = spk
            print(i, spk, used, len(raw) // 2 / SR, flush=True)
    audio = np.concatenate([np.zeros(SR // 2, dtype=np.int16)] + pieces + [np.zeros(SR, dtype=np.int16)])
    import wave
    with wave.open(OUT, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(audio.tobytes())
    print(f"FRTTS DONE {OUT} {len(audio) / SR:.1f} s", flush=True)


asyncio.run(main())
