# -*- coding: utf-8 -*-
"""hailo-ollama 上各 LLM 的速度：冷啟動 (重啟 hailo-ollama 後第一個請求到第一個字)、首字延遲、tok/s。
同一組提示 (中文會議逐字稿約 1,000 字摘要、短翻譯) 重複 3 次。串流一筆算一個 token (近似)。
停網頁服務時跑 (Whisper 不常駐，只量 LLM)；run_bench.sh 負責停／開服務與重啟 hailo-ollama。
usage: python3 bench_llm.py --model qwen3:4b --data DIR [--reps 3] [--escape 0|1]
"""
import argparse
import json
import os
import time

import requests

URL = "http://127.0.0.1:11435/api/chat"


def one(model, system, user, num_predict, escape):
    if escape:      # 5.3.0 的 hailo-ollama 要預先跳脫換行 (llm_backend._sanitize_for_hailo)
        user = user.replace("\\", "\\\\").replace("\n", "\\n")
        system = system.replace("\\", "\\\\").replace("\n", "\\n")
    payload = {"model": model, "stream": True, "think": False, "keep_alive": 600,
               "options": {"temperature": 0.2, "num_predict": num_predict},
               "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
    t0 = time.time()
    first = None
    n = 0
    text = []
    with requests.post(URL, json=payload, stream=True, timeout=600) as r:
        r.raise_for_status()
        for line in r.iter_lines():
            if not line:
                continue
            d = json.loads(line)
            if d.get("error"):
                raise RuntimeError(d["error"])
            tok = (d.get("message") or {}).get("content") or ""
            if tok:
                n += 1
                text.append(tok)
                if first is None:
                    first = time.time()
            if d.get("done"):
                break
    t1 = time.time()
    return {"ttft_s": round(first - t0, 2) if first else None, "tokens": n,
            "tps": round((n - 1) / (t1 - first), 2) if first and n > 5 and t1 > first else None,
            "total_s": round(t1 - t0, 1), "text": "".join(text)[:400]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--data", required=True)
    ap.add_argument("--reps", type=int, default=3)
    ap.add_argument("--escape", type=int, default=0)
    a = ap.parse_args()
    mins = json.load(open(os.path.join(a.data, "minutes_inputs.json"), encoding="utf-8"))
    zh = next(m for m in mins if m["name"] == "zh5")["transcript"]
    cases = [
        ("cold", "只回一個字。", "好", 4),
        ("minutes_zh5", "你是會議記錄助理。用繁體中文條列這段會議的摘要、待辦、決議，保留數字與人名。", f"逐字稿：\n{zh}\n\n請輸出會議紀要：", 256),
        ("translate", "把每一行翻成英文，格式「N| 翻譯」。", "1| 第三個議題是電源模組的韌體更新，預定3月15日發布。\n2| 林主任會在2月4日前提出改善報告。", 80),
    ]
    out = {"model": a.model, "escape": a.escape, "runs": []}
    for rep in range(a.reps):
        for name, system, user, npred in cases:
            if name == "cold" and rep > 0:
                continue
            r = one(a.model, system, user, npred, a.escape)
            r.update(case=name, rep=rep)
            out["runs"].append(r)
            print(json.dumps({k: v for k, v in r.items() if k != "text"}, ensure_ascii=False), flush=True)
    print("BENCH", json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    main()
