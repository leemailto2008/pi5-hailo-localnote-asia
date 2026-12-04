# -*- coding: utf-8 -*-
"""英文 (或其他用空白分字的語言) WER：同時給「原始」與「數字寫法統一後」兩個數字 (12-04)。

為什麼要兩個：.228 en_long Whisper-Medium 的 WER 5.65% 裡，41 個錯字有 36 個只是數字寫法不同
(參考稿寫 eight／15th／percent／800 thousand dollars，Whisper 寫 8／15／%／800,000)，統一後 0.70%。
同事量英文 WER 時兩個都報，才和分階段報告 (tools/e2e/stage_cer.py) 的數字可比。
斷詞與數字統一和 stage_cer 同一套 (scoring.en_num_norm：數字本身錯了照算，只是寫法不算錯；不是 Whisper 論文的
EnglishTextNormalizer，英美拼法、縮寫不統一)。

用法 (要 rapidfuzz：pip install rapidfuzz)：
  python tools/e2e/en_wer.py <參考稿.txt> <辨識稿.txt> [--top 20]
"""
import argparse
import collections
import io
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from stage_cer import words  # noqa: E402


def wer_pair(ref: str, hyp: str, numnorm: bool):
    from rapidfuzz.distance import Levenshtein
    r, h = words(ref, spaced=True, numnorm=numnorm), words(hyp, spaced=True, numnorm=numnorm)
    return Levenshtein.distance(r, h), len(r), Levenshtein.editops(r, h), r, h


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="英文 WER：原始＋數字寫法統一後")
    ap.add_argument("ref")
    ap.add_argument("hyp")
    ap.add_argument("--top", type=int, default=15, help="列出最常見的錯字組數 (數字寫法統一後)")
    a = ap.parse_args(argv)
    out = sys.stdout
    try:   # cp950 主控台印中文；不另包 TextIOWrapper (被回收時會關掉 sys.stdout.buffer，pytest 後面的測試全壞)
        out.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError, io.UnsupportedOperation):
        pass
    ref = open(a.ref, encoding="utf-8").read()
    hyp = open(a.hyp, encoding="utf-8").read()
    e0, n0, _, _, _ = wer_pair(ref, hyp, numnorm=False)
    e1, n1, ops, r, h = wer_pair(ref, hyp, numnorm=True)
    out.write(f"參考稿 {n0} 字\n")
    out.write(f"WER 原始            {e0}/{n0} = {e0 / max(1, n0):.2%}\n")
    out.write(f"WER 數字寫法統一後  {e1}/{n1} = {e1 / max(1, n1):.2%}\n")
    if a.top and ops:
        cnt = collections.Counter((op, r[i] if op != "insert" else "", h[j] if op != "delete" else "") for op, i, j in ops)
        out.write("最常見的錯字 (統一後；replace＝聽錯、delete＝漏字、insert＝多字)：\n")
        for (op, x, y), k in cnt.most_common(a.top):
            out.write(f"  {k:3d}  {op:7s}  {x!r} → {y!r}\n")
    out.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
