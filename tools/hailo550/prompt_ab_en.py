# -*- coding: utf-8 -*-
"""英文紀要提示詞 A/B (Hailo 上的目前模型)：「names」→「names of people and companies (customers, suppliers)」。
12-01 夜：Qwen3-4B 三次都把「Lotus Tech 要 200 台」寫成「Order: 200 units requested」，漏客戶名。
用 cmp_llm 的流程 (正式紀要＋後處理＋評分)，只換 MINUTES_SYSTEM_MSG_EN。
usage: python3 prompt_ab_en.py --data DIR --out FILE [--reps 3]"""
import argparse
import asyncio
import json
import os
import sys
import time

ROOT = os.environ.get("CMP_REPO", "/home/pi/hailo550/repo")
sys.path[:0] = [ROOT, os.path.join(ROOT, "code_dispatcher"), os.path.join(ROOT, "telegram_agent"), os.path.join(ROOT, "tools", "e2e")]
import meeting_glossary          # noqa: E402
import meeting_minutes as mm     # noqa: E402
import scoring                   # noqa: E402

OLD = mm.MINUTES_SYSTEM_MSG_EN
NEW = OLD.replace("keeping the key numbers, dates, amounts and names;",
                  "keeping the key numbers, dates, amounts and the names of people and companies (customers, suppliers);")
assert NEW != OLD


async def main(a):
    meeting_glossary.GLOSSARY_PATH = os.path.join(os.path.dirname(a.out), "no_glossary.txt")
    inputs = [m for m in json.load(open(os.path.join(a.data, "minutes_inputs.json"), encoding="utf-8")) if m["name"] in ("en2", "en6")]
    rows = []
    for rep in range(a.reps):
        for arm, prompt in (("old", OLD), ("new", NEW)):
            mm.LANG_LIMITS["en"]["minutes_sys"] = prompt
            for it in inputs:
                if it["name"] == "en6" and rep >= 2:
                    continue
                fx = json.load(open(os.path.join(ROOT, "tools", "e2e", "fixtures", it["fixture"] + ".json"), encoding="utf-8"))
                t0 = time.time()
                summary = await mm.MeetingJobManager()._generate_summary_llm(it["transcript"])
                chk = scoring.summary_checks(summary, fx, it["transcript"])
                row = {"arm": arm, "input": it["name"], "rep": rep, "sec": round(time.time() - t0, 1),
                       "recap": chk["recap_recall_rel"], "missing": chk["recap_missing"], "topics": chk["topic_coverage"],
                       "sections_ok": chk["sections_ok"], "summary": summary}
                rows.append(row)
                json.dump(rows, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
                print({k: v for k, v in row.items() if k != "summary"}, flush=True)
    print("PROMPT AB DONE")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--reps", type=int, default=3)
    asyncio.run(main(ap.parse_args()))
