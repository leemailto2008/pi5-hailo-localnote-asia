"""P181：CPU 引擎 (SenseVoice／Qwen3-ASR) 的即時切片重放：同一份音檔離線照即時切法重切，比較不同切片範圍 (--chunk) 的 cer_num／wer。
把 PC 散在 .cc_scratch 的 qslice1210.py、svslice1213.py 收成正式工具；和舊腳本的差別見 mac_reports/P181-localnote-cpu-slice-replay.md。

usage: python3 tools/e2e/cpu_slice_replay.py <deploy dir> <wav> <fixture.json> <lang> --engine sensevoice|qwen06|qwen17
           --chunk 5.5 8 [--name N] [--pert P] [--arms A,B] [--json out.json]
範圍用產品的 chunk 給：每片範圍 voice_pipeline.slice_bounds(c)；第一片或前一片是靜音用 slice_bounds(c, first=True)。
輸出每個 chunk 一行 (ab_table／ab_decide 讀得到；切法欄 <arm> 放 chunk 標籤，預設 c5.5、c8，比較寫 --pairs c8:c5.5)：
  PS <name> <pert> <arm> RESLICE chunk=<c> lang=<lang> S0 cer_num <x> wer <y> 片數 <k> 平均 <s> s 最長 <s> s
服務忙 (127.0.0.1:8000 的 state 不是 done／idle／error，或查不到)：印 `PS <name> <pert> <arm> RESLICE STOP busy`，回傳 3。
Mac 上沒有真模型、沒有服務：測試用假 worker (tests/test_cpu_slice_replay_p181.py)；未用真模型和真音檔驗證。
"""
import argparse
import json
import os
import re
import sys
import time
import urllib.request
import wave

SR = 16000
NOSPACE = ("zh", "ja", "yue", "cmn")     # 沒有空格的語系 (ko 不在內：ko 有空格，WER 要看)
ENGINES = ("sensevoice", "qwen06", "qwen17")
STATUS_URL = "http://127.0.0.1:8000/api/status"


def base_lang(lang):
    """取 -、_ 前面那段 (同 ab_table.metric_for)。"""
    return re.split(r"[-_]", lang or "")[0].lower()


def is_spaced(lang):
    return base_lang(lang) not in NOSPACE


def setup_path(deploy):
    here = os.path.dirname(os.path.abspath(__file__))
    for p in (deploy, os.path.join(deploy, "code_dispatcher"), os.path.join(deploy, "tools", "e2e"), here):
        if os.path.isdir(p) and p not in sys.path:
            sys.path.insert(0, p)
    agent = os.path.join(deploy, "telegram_agent")      # voice_pipeline 要 import config (同 meeting_minutes：放最後，不蓋掉別的模組)
    if os.path.isdir(agent) and agent not in sys.path:
        sys.path.append(agent)


def busy():
    try:
        with urllib.request.urlopen(STATUS_URL, timeout=8) as r:
            return json.load(r).get("state") not in ("done", "idle", "error")
    except (OSError, ValueError) as e:
        print(f"查不到服務狀態，當成忙: {e}", file=sys.stderr, flush=True)
        return True


def cuts_for(pcm, chunk, slice_bounds=None):
    """照 voice_pipeline 錄音迴圈切：回傳 [(起點, 長度, 範圍 or None)]。
    範圍＝slice_bounds(chunk, first)；第一片或前一片靜音 (pcm16_is_quiet) 用 first=True。
    在範圍內用 pause_cut_index 找能量最低處下刀；尾端不足一片的剩下整段當最後一片 (範圍 None)。"""
    from audio_splice import pause_cut_index, pcm16_is_quiet
    if slice_bounds is None:
        from voice_pipeline import slice_bounds
    out, pos, first = [], 0, True
    while True:
        a, b = slice_bounds(chunk, first=first)
        if len(pcm) - pos < int(b * SR):
            break
        window = pcm[pos:pos + int(b * SR)]
        cut = pause_cut_index(window, SR, a, b)
        out.append((pos, cut, (a, b)))
        first = pcm16_is_quiet(window[:cut].tobytes())
        pos += cut
    if len(pcm) - pos > 0:
        out.append((pos, len(pcm) - pos, None))
    return out


def make_worker(engine):
    """回傳 (transcribe(seg, lang) -> dict, shutdown)。"""
    if engine == "sensevoice":
        from sv_worker import sv_worker as w
        return (lambda seg, lang: w.transcribe(seg, lang)), w.shutdown
    import qwen_worker
    w = qwen_worker.QwenWorker()
    return (lambda seg, lang: w.transcribe(seg, engine, lang)), w.shutdown


def join_texts(texts, lang):
    """有空格的語系 (含 ko) 用空格接，zh／ja／yue／cmn 直接接。"""
    return (" " if is_spaced(lang) else "").join(t for t in texts if t)


def fixture_lines(fx):
    """fixture 的每一行文字：lines 裡是 [spk, text] 或 {"text": …}。"""
    return [(l.get("text", "") if isinstance(l, dict) else l[1]) for l in fx["lines"]]


def score(ref, hyp, lang):
    """(cer_num, wer)：兩個都算；wer 用 stage_cer.wer_num(spaced=該語系是否有空格)。lang 取 -、_ 前面那段。"""
    import scoring
    import stage_cer
    lg = base_lang(lang)
    return scoring.cer_num(ref, hyp, lang=lg), stage_cer.wer_num(ref, hyp, is_spaced(lang), lang=lg)


def fmt(v):
    return "x" if v is None else str(v)


def run_chunk(pcm, chunk, lang, transcribe, ref):
    import numpy as np
    from audio_splice import live_slice_is_quiet
    cuts = cuts_for(pcm, chunk)
    texts, infer, t0 = [], [], time.time()
    for a, n, _ in cuts:
        seg = pcm[a:a + n].astype(np.float32) / 32768.0
        if live_slice_is_quiet(seg):
            continue
        r = transcribe(seg, lang)
        texts.append((r.get("text") or "").strip())
        infer.append(r.get("inference_time_ms", 0) / 1000.0)
    hyp = join_texts(texts, lang)
    cer, wer = score(ref, hyp, lang)
    lens = [n / SR for _, n, _ in cuts] or [0.0]
    first_b = cuts[0][2] if cuts else None
    return {"chunk": chunk, "bounds": list(first_b) if first_b else None, "hyp": hyp, "slices": len(cuts),
            "len_mean": round(sum(lens) / len(lens), 2), "len_max": round(max(lens), 2),
            "infer_mean_s": round(sum(infer) / max(1, len(infer)), 2), "infer_max_s": round(max(infer or [0]), 2),
            "wall_s": round(time.time() - t0, 1), "cer_num": cer, "wer": wer}


def chunk_label(c):
    return f"c{c:g}"


def main(argv=None):
    ap = argparse.ArgumentParser(description="CPU 引擎即時切片重放 (比較不同 chunk 的 cer_num／wer)")
    ap.add_argument("deploy")
    ap.add_argument("wav")
    ap.add_argument("fixture")
    ap.add_argument("lang")
    ap.add_argument("--engine", required=True, choices=ENGINES)
    ap.add_argument("--chunk", type=float, nargs="+", required=True)
    ap.add_argument("--name")
    ap.add_argument("--pert", default="orig")
    ap.add_argument("--arms", help="逗號分開，數目同 --chunk；預設 c<chunk>")
    ap.add_argument("--json", dest="json_out")
    a = ap.parse_args(argv)
    arms = a.arms.split(",") if a.arms else [chunk_label(c) for c in a.chunk]
    if len(arms) != len(a.chunk):
        ap.error(f"--arms 數目 ({len(arms)}) 要和 --chunk ({len(a.chunk)}) 相同")
    if len(set(arms)) != len(arms):
        ap.error("--arms 不能重複")
    name = a.name or os.path.splitext(os.path.basename(a.wav))[0]
    setup_path(a.deploy)
    import numpy as np
    with wave.open(a.wav) as w:
        pcm = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2")
    with open(a.fixture, encoding="utf-8") as f:
        fx = json.load(f)
    ref = join_texts(fixture_lines(fx), a.lang)
    transcribe, shutdown = make_worker(a.engine)
    results, rc = [], 0
    try:
        for c, arm in zip(a.chunk, arms):
            if busy():
                print(f"PS {name} {a.pert} {arm} RESLICE STOP busy", flush=True)
                rc = 3
                break
            row = run_chunk(pcm, c, a.lang, transcribe, ref)
            row["arm"] = arm
            results.append(row)
            print(f"PS {name} {a.pert} {arm} RESLICE chunk={c:g} lang={a.lang} S0 cer_num {fmt(row['cer_num'])} wer {fmt(row['wer'])} "
                  f"片數 {row['slices']} 平均 {row['len_mean']} s 最長 {row['len_max']} s "
                  f"辨識平均 {row['infer_mean_s']} s 最長 {row['infer_max_s']} s", flush=True)
    finally:
        shutdown()
        if a.json_out:
            with open(a.json_out, "w", encoding="utf-8") as f:
                json.dump(results, f, ensure_ascii=False, indent=1)
    return rc


if __name__ == "__main__":
    for st in (sys.stdout, sys.stderr):
        if hasattr(st, "reconfigure"):
            st.reconfigure(encoding="utf-8")
    sys.exit(main())
