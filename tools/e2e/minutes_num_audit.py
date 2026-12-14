#!/usr/bin/env python3
"""紀要裡出現、逐字稿沒有的數字 (12-14；原本 .cc_scratch/verify/minutes_num_audit.py)。

usage: python3 tools/e2e/minutes_num_audit.py <根目錄…> [--json out.json]
找根目錄下的 e2e_*.json (tools/e2e/e2e.py 寫的：頂層 summary／summary_raw 與 transcript)；語系照 punct_audit.detect_lang
(metrics.asr_language → fixture 名稱 → 檔名 → 目錄；fixture 名稱沒語系碼當中文)。
兩邊做同一套數字統一：逐字稿先用 scoring.lang_num_norm(語系) 把外語數字詞換成阿拉伯數字 (de／id 等沒有的語系跳過)，
再逐段 (標點切開，num_norm 會拿掉標點、把相鄰數字黏在一起) 做 num_norm (國字、萬／億)；紀要先 en_num_norm (million／billion) 再同樣逐段 num_norm。
紀要的數字不在逐字稿數字集合裡就算一個 (四位數年份 20xx 不算，紀要常補年份)。
12-04 稽核只做中文；12-14 PC 已存 191 場：zh 3/2117、en 2/175、ms 0/36、es 0/50；fr、ja、ar 剩下的多是範圍寫法與舊版紀要。
"""
import argparse
import collections
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
for _p in (HERE, os.path.join(REPO, "code_dispatcher")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import punct_audit  # noqa: E402
import scoring  # noqa: E402

NUM = re.compile(r"(?<![\d.])\d+(?:\.\d+)?(?![\d.])")
NORM_LANGS = ("ja", "ko", "yue", "en", "fr", "es", "ms", "ar")
_SPLIT = re.compile(r"[，。、,\s/:：；;!?！？()（）\-]+")


def nums(text: str) -> set:
    return set(NUM.findall(re.sub(r"(?<=\d)[,，](?=\d{3}\b)", "", text)))


def _chunk_norm(text: str) -> str:
    return " ".join(scoring.num_norm(c) for c in _SPLIT.split(text) if c)


def missing_numbers(summary: str, transcript: str, lang: str):
    """→ (紀要數字集合, 逐字稿沒有的數字 (排序))；語系沒有數字統一時回 None。"""
    if lang not in ("zh", "unknown") and lang not in NORM_LANGS:
        return None
    t = scoring.lang_num_norm(lang)(transcript) if lang in NORM_LANGS else transcript
    # 逐字稿夾英文數字詞 (Whisper 阿拉伯文稿「تصل إلى 12 million」)：再做一次 en_num_norm，和紀要那邊一致
    tn = nums(_chunk_norm(scoring.en_num_norm(t)))
    sn = nums(_chunk_norm(scoring.en_num_norm(summary)))
    return sn, sorted(n for n in sn if n not in tn and not re.fullmatch(r"20\d\d", n))


def audit(roots):
    stat = collections.defaultdict(lambda: {"files": 0, "numbers": 0, "missing": 0})
    examples = collections.defaultdict(list)
    seen, skipped = set(), 0
    for root, rel in punct_audit.find_files(roots):
        try:
            with open(os.path.join(root, rel), encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            skipped += 1
            continue
        if not isinstance(data, dict):
            skipped += 1
            continue
        s = data.get("summary") or data.get("summary_raw") or ""
        t = data.get("transcript") or ""
        if not isinstance(s, str) or not isinstance(t, str) or not s or not t or (s[:200], t[:200]) in seen:
            skipped += 1
            continue
        seen.add((s[:200], t[:200]))
        lang, _src = punct_audit.detect_lang(data, rel, os.path.basename(os.path.abspath(root)))
        res = missing_numbers(s, t, "zh" if lang == "unknown" else lang)
        if res is None:
            skipped += 1
            continue
        sn, miss = res
        st = stat[lang]
        st["files"] += 1
        st["numbers"] += len(sn)
        st["missing"] += len(miss)
        if miss and len(examples[lang]) < 5:
            i = s.find(miss[0])
            examples[lang].append({"file": rel, "missing": miss[:5], "context": s[max(0, i - 30):i + 20].replace("\n", " ") if i >= 0 else ""})
    return {"by_lang": dict(stat), "examples": dict(examples), "skipped": skipped}


def render(res) -> str:
    out = ["| 語系 | 場數 | 紀要數字 | 逐字稿沒有的 |", "|---|---|---|---|"]
    for lang, st in sorted(res["by_lang"].items(), key=lambda x: -x[1]["files"]):
        out.append(f"| {lang} | {st['files']} | {st['numbers']} | {st['missing']} |")
    for lang, xs in res["examples"].items():
        out.append(f"== {lang}")
        out += [f"  {x['file']} {x['missing']} …{x['context']}…" for x in xs]
    out.append(f"跳過 {res['skipped']} 份 (壞檔、沒有紀要或逐字稿、重複、沒有數字統一的語系)")
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description="紀要裡出現、逐字稿沒有的數字")
    ap.add_argument("roots", nargs="+")
    ap.add_argument("--json", dest="json_out")
    a = ap.parse_args(argv)
    for r in a.roots:
        if not os.path.isdir(r):
            print(f"警告：根目錄不存在：{r}", file=sys.stderr)
    res = audit(a.roots)
    print(render(res))
    if a.json_out:
        with open(a.json_out, "w", encoding="utf-8") as f:
            json.dump(res, f, ensure_ascii=False, indent=1)
    return 0


if __name__ == "__main__":
    for st in (sys.stdout, sys.stderr):
        if hasattr(st, "reconfigure"):
            st.reconfigure(encoding="utf-8")
    sys.exit(main())
