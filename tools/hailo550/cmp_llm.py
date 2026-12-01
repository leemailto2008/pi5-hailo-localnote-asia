# -*- coding: utf-8 -*-
"""Hailo 上比較兩個 LLM (qwen3:1.7b／qwen3:4b) 的紀要與翻譯：走盒子正式的提示詞、分段、後處理與評分，只換模型。
2026-12-01 PC 初篩 (.cc_scratch/qwen4b/EVAL.md) 的同一批輸入 (cmpdata/*.json)，這次在 Hailo-10H、HailoRT 5.5.0 上量。

一次只跑一個模型 (--arm)：hailo-ollama 共用模式下卸載 LLM 不一定歸還裝置記憶體 (npu_share.py)，換模型前由 run_cmp.sh 重啟 hailo-ollama。
另記每次呼叫的首字延遲與 token 數 (串流一筆算一個 token，近似值)。

usage: python3 cmp_llm.py --arm 4b --what minutes|translate --data DIR --out DIR [--reps N] [--only zh5]
"""
import argparse
import asyncio
import json
import os
import re
import sys
import time

ROOT = os.environ.get("CMP_REPO", os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path[:0] = [ROOT, os.path.join(ROOT, "code_dispatcher"), os.path.join(ROOT, "telegram_agent"), os.path.join(ROOT, "tools", "e2e")]

import opencc                       # noqa: E402
import llm_backend as lb            # noqa: E402
import meeting_glossary             # noqa: E402
import meeting_minutes as mm        # noqa: E402
import scoring                      # noqa: E402
import summary_utils as su          # noqa: E402
import transcript_translate as tt   # noqa: E402

MODELS = {"1.7b": "qwen3:1.7b", "4b": "qwen3:4b", "1.7b530": "qwen3:1.7b-530"}   # 1.7b530：5.3.0 的 HEF 在 5.5.0 上跑
S2T = opencc.OpenCC("s2t.json")
CALLS = []          # 這次紀要的每次模型呼叫：{"text", "t0", "t_first", "t_end", "chunks"}
API = "http://127.0.0.1:8000/api/status"


def recording() -> bool:
    import requests
    try:
        return requests.get(API, timeout=5).json().get("state") in ("recording", "processing")
    except (requests.RequestException, ValueError):
        return False


def use(arm: str) -> None:
    bk = lb.LLMBackend("hailo", lb.HAILO_URL, MODELS[arm], True)
    lb.backends_in_order = lambda force_refresh=False: [bk]
    lb.cpu_first_backends = lambda force_refresh=False: [bk]
    lb.HAILO_BACKEND = bk           # 翻譯走 hailo_only=True，直接讀這個全域


_orig_stream = lb.aiter_chat_stream


async def _timed_stream(*a, **kw):
    rec = {"text": [], "t0": time.time(), "t_first": None, "t_end": None, "chunks": 0}
    CALLS.append(rec)
    gen = _orig_stream(*a, **kw)
    try:
        async for tok, done, backend in gen:
            if tok:
                if rec["t_first"] is None:
                    rec["t_first"] = time.time()
                rec["chunks"] += 1
                rec["text"].append(tok)
            yield tok, done, backend
    finally:
        rec["t_end"] = time.time()
        await gen.aclose()


mm.aiter_chat_stream = _timed_stream     # 紀要、翻譯都是 import 時拿到函式物件，要換掉各自模組裡的名字
tt.aiter_chat_stream = _timed_stream


def call_stats(calls):
    ttft = [c["t_first"] - c["t0"] for c in calls if c["t_first"]]
    tps = [(c["chunks"] - 1) / (c["t_end"] - c["t_first"]) for c in calls if c["t_first"] and c["chunks"] > 5 and c["t_end"] > c["t_first"]]
    return {"calls": len(calls), "ttft_s": [round(x, 2) for x in ttft], "tps": [round(x, 2) for x in tps],
            "tokens": sum(c["chunks"] for c in calls)}


def simplified_chars(text):
    return sum(a != b and a not in su._ALSO_TRADITIONAL for a, b in zip(text, S2T.convert(text))) if text else 0


def made_up_numbers(output, transcript):
    have = set(tt.number_values(transcript))
    bad = []
    for v in tt.number_values(output):
        try:
            small = float(v) <= 10
        except (TypeError, ValueError):
            small = False
        if v not in have and not small:
            bad.append(str(v))
    return bad


async def warmup(arm):
    """第一次呼叫的時間 (含載入模型)。"""
    t0 = time.time()
    CALLS.clear()
    async for _tok, _done, _bk in _orig_stream("好", system="只回一個字。", num_predict=4, hailo_only=True):
        pass
    return round(time.time() - t0, 1)


async def run_minutes(arm, data, out, reps, only):
    fixtures = os.path.join(ROOT, "tools", "e2e", "fixtures")
    inputs = json.load(open(os.path.join(data, "minutes_inputs.json"), encoding="utf-8"))
    path = os.path.join(out, f"minutes_{arm}.json")
    rows = json.load(open(path, encoding="utf-8")) if os.path.exists(path) else []
    done = {(r["input"], r["rep"]) for r in rows}
    for rep in range(reps):
        for it in inputs:
            if (only and it["name"] != only) or (it["name"], rep) in done:
                continue
            if recording():
                raise SystemExit("ABORT: 錄音中")
            fixture = json.load(open(os.path.join(fixtures, it["fixture"] + ".json"), encoding="utf-8"))
            CALLS.clear()
            job = mm.MeetingJobManager()
            t0 = time.time()
            summary = await job._generate_summary_llm(it["transcript"])
            sec = time.time() - t0
            raw = "\n".join("".join(c["text"]) for c in CALLS)
            chk = scoring.summary_checks(summary, fixture, it["transcript"])
            raw_chk = scoring.summary_checks(su.to_taiwan_traditional(raw), fixture, it["transcript"])
            row = {"input": it["name"], "arm": arm, "rep": rep, "sec": round(sec, 1), "chars": len(it["transcript"]),
                   "raw_recap": raw_chk["recap_recall_rel"], "raw_topics": raw_chk["topic_coverage"],
                   "recap": chk["recap_recall_rel"], "topics": chk["topic_coverage"], "sections_ok": chk["sections_ok"],
                   "dup": chk["duplicate_lines"], "simplified": simplified_chars(raw),
                   "made_up": made_up_numbers(raw, it["transcript"]), **call_stats(CALLS), "raw": raw, "summary": summary}
            rows.append(row)
            json.dump(rows, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
            print({k: v for k, v in row.items() if k not in ("raw", "summary", "ttft_s", "tps")},
                  "ttft", row["ttft_s"][:3], "tps", row["tps"][:3], flush=True)
    print("MINUTES DONE", arm, len(rows), flush=True)


async def run_translate(arm, data, out, reps, only):
    inputs = json.load(open(os.path.join(data, "translate_inputs.json"), encoding="utf-8"))
    path = os.path.join(out, f"translate_{arm}.json")
    rows = []
    for rep in range(reps):
        for it in inputs:
            if only and it["name"] != only:
                continue
            items, t0 = [], time.time()
            num_fb = other_fb = 0
            for src in it["sents"]:
                if recording():
                    raise SystemExit("ABORT: 錄音中")
                CALLS.clear()
                res = await tt._translate_flat([src], it["target"], None, lambda: False, use_cpu=False, one_chunk=True)
                got = res["done"].get(0)
                num_fb += res["number_fallback_units"]
                other_fb += res["fallback_units"]
                items.append({"src": src, "out": tt._localize(got, it["target"]) if got else None, **call_stats(CALLS)})
            row = {"input": it["name"], "arm": arm, "rep": rep, "n": len(it["sents"]), "ok": sum(bool(i["out"]) for i in items),
                   "number_fallback": num_fb, "other_fallback": other_fb,
                   "residual_cjk": sum(bool(re.search(r"[一-鿿]", i["out"] or "")) for i in items) if it["target"] == "en" else None,
                   "sec": round(time.time() - t0, 1), "items": items}
            rows.append(row)
            json.dump(rows, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
            print({k: v for k, v in row.items() if k != "items"}, flush=True)
    print("TRANSLATE DONE", arm, len(rows), flush=True)


async def main(a):
    use(a.arm)
    os.makedirs(a.out, exist_ok=True)
    print("warmup", a.arm, MODELS[a.arm], f"{await warmup(a.arm)} s", flush=True)
    if a.what in ("translate", "both"):
        await run_translate(a.arm, a.data, a.out, a.reps, a.only)
    if a.what in ("minutes", "both"):
        await run_minutes(a.arm, a.data, a.out, a.reps, a.only)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--arm", choices=list(MODELS), required=True)
    ap.add_argument("--what", choices=["minutes", "translate", "both"], default="both")
    ap.add_argument("--data", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--reps", type=int, default=1)
    ap.add_argument("--only")
    args = ap.parse_args()
    meeting_glossary.GLOSSARY_PATH = os.path.join(args.out, "no_glossary.txt")   # 不給詞彙，不讀盒子上的詞彙檔
    asyncio.run(main(args))
