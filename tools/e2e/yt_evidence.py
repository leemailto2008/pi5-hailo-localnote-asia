#!/usr/bin/env python3
"""YouTube 固定測資 (yt_bench，P109) 的參考稿交叉比對與 v2 (PC 12-04)。

align：辨識稿 (.228 跑出來的 Whisper-Medium／SenseVoice…，json 的 "text" 或純文字) 逐字對齊參考稿 v1 (rapidfuzz)，
  把每筆可疑段 (suspects_v1.jsonl 的 sent＋start／end) 在各來源的寫法填進 evidence，並產生候選決定 decisions.jsonl：
  - 逐字出：一對一對齊的字，所有來源寫法完全一樣、又和 v1 不同；
  - 不出：只差大小寫／標點／連字號 (計分本來就統一)、含數字 (「500 000」拆字會讓對齊錯位，交給 num_norm)、old 在該句不只一次；
  - 可疑段只標到字的一部分 (「11th」只標「11」) 時延伸成完整的字 (免得 v2 變成「11thth」)。
  候選要人工逐筆看上下文：同家族模型 (Whisper-Medium／Small) 會一起錯 (P109 法文：le test ADN → ne、jésuite → Jésus)。
v2：審核過的決定照 yt_bench.check_decision 套到 v1 → ref_v2.txt／ref_v2.norm.txt／v2_changelog.md (含審核不收的清單與原因)，
  更新 manifest 的 v2 sha 與套用數。

usage:
  python yt_evidence.py align --bench <目錄> --hyp whisper_medium=whisper_en.json --hyp sensevoice=sv_en.json --out <目錄>
  python yt_evidence.py v2 --bench <目錄> --decisions reviewed.jsonl [--rejected rejected.jsonl] [--note "…"] --out <目錄>
來源名要是 yt_bench.V2_ENGINES 之一 (whisper_medium、sensevoice、whisper_large、other_asr) 才算 v2 的依據。"""
import argparse
import collections
import hashlib
import json
import os
import re
import shutil
import sys
from typing import Dict, List, Sequence, Tuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import yt_bench as yb  # noqa: E402

TOK_RE = re.compile(r"[\w'’]+(?:[.,:]\d+)*")
EDGE_PUNCT = " \t.,;:!?\"“”«»()-–—"


def toks(text: str) -> List[Tuple[int, int, str]]:
    return [(m.start(), m.end(), m.group(0)) for m in TOK_RE.finditer(text)]


def norm(w: str) -> str:
    return w.lower().replace("’", "'")


def loose(w: str) -> str:
    """只差大小寫／標點／連字號／撇號算相同 (計分的正規化本來就統一掉)。"""
    return re.sub(r"[^\w]", "", norm(w))


def ref_tokens(sents: Sequence[str]) -> List[Tuple[int, int, int, str]]:
    """(句號 1 起算, 句中起點, 句中迄點, 字)。"""
    out = []
    for si, s in enumerate(sents, 1):
        out += [(si, a, b, w) for a, b, w in toks(s)]
    return out


def ref_to_hyp(ref, hyp):
    """參考稿每個字 → 辨識稿的 [lo, hi) 範圍；回傳 (lo, hi, one_to_one)。替換區塊長度不同時整塊對整塊。"""
    from rapidfuzz.distance import Levenshtein
    lo, hi, one = [0] * len(ref), [0] * len(ref), [False] * len(ref)
    for op in Levenshtein.opcodes([norm(t[3]) for t in ref], [norm(t[2]) for t in hyp]):
        n_r, n_h = op.src_end - op.src_start, op.dest_end - op.dest_start
        for k in range(op.src_start, op.src_end):
            if op.tag == "delete":
                lo[k] = hi[k] = op.dest_start
            elif n_r == n_h:
                lo[k], hi[k], one[k] = op.dest_start + (k - op.src_start), op.dest_start + (k - op.src_start) + 1, True
            else:
                lo[k], hi[k] = op.dest_start, op.dest_end
    return lo, hi, one


def align(sents: Sequence[str], suspects: List[Dict], hyps: Dict[str, str]):
    """填 evidence (原地改 suspects) 並產生候選決定。回傳 (decisions, stats)。"""
    ref = ref_tokens(sents)
    by_sent = collections.defaultdict(list)
    for i, t in enumerate(ref):
        by_sent[t[0]].append(i)
    maps = {}
    for name, text in hyps.items():
        h = toks(text)
        maps[name] = (text, h, *ref_to_hyp(ref, h))
    decisions, stats = [], collections.Counter()
    for s in suspects:
        ri = [i for i in by_sent[s["sent"]] if ref[i][1] < s["end"] and ref[i][2] > s["start"]]
        if not ri:
            stats["no_ref_token"] += 1
            continue
        sent = sents[s["sent"] - 1]
        s["ref_span"] = sent[ref[ri[0]][1]:ref[ri[-1]][2]]
        ev = s.setdefault("evidence", {})
        same_v1 = 0
        for name, (text, h, lo, hi, one) in maps.items():
            a, b = lo[ri[0]], hi[ri[-1]]
            ev[name] = "" if b <= a else text[h[a][0]:h[b - 1][1]]
            s.setdefault("evidence_one_to_one", {})[name] = all(one[i] for i in ri)
            same_v1 += norm(ev[name].strip(EDGE_PUNCT)) == norm(s["ref_span"].strip(EDGE_PUNCT))
        stats[f"{s.get('priority', '?')}:{'all_agree_v1' if same_v1 == len(maps) else 'some_differ'}"] += 1
        if len(maps) < 2:
            continue
        for i in ri:
            new_by_src = {name: h[lo[i]][2] for name, (text, h, lo, hi, one) in maps.items() if one[i] and hi[i] - lo[i] == 1}
            if len(new_by_src) != len(maps) or len(set(new_by_src.values())) != 1:
                continue
            new, old_w = next(iter(new_by_src.values())), ref[i][3]
            if loose(new) == loose(old_w) or sent.count(old_w) != 1 or re.search(r"\d", old_w + new):
                continue
            decisions.append({"id": f"{s['id']}-t{i}", "sent": s["sent"], "old": old_w, "new": new,
                              "sources": [{"source": k, "text": new} for k in new_by_src],
                              "basis": f"{'、'.join(new_by_src)} 都寫成「{new}」(v1：「{old_w}」，{s.get('rule', '')})"})
            stats["decisions"] += 1
    return decisions, stats


def _sha(path: str) -> str:
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def make_v2(bench: str, decisions: List[Dict], out: str, rejected: Sequence[Dict] = (), note: str = ""):
    """審核過的決定套到 v1 → out/ (bench 的檔案照抄，ref_v2*、v2_changelog.md、manifest 換新)。回傳 changelog 列。"""
    os.makedirs(out, exist_ok=True)
    if os.path.abspath(bench) != os.path.abspath(out):
        for f in os.listdir(bench):
            if os.path.isfile(os.path.join(bench, f)):
                shutil.copy2(os.path.join(bench, f), out)
    with open(os.path.join(bench, "manifest.json"), encoding="utf-8") as f:
        m = json.load(f)
    lang = m.get("lang") or "en"
    with open(os.path.join(bench, "ref_v1.txt"), encoding="utf-8") as f:
        v1 = f.read().splitlines()
    v2, log = yb.apply_decisions(v1, decisions)
    with open(os.path.join(out, "ref_v2.txt"), "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(v2) + "\n")
    with open(os.path.join(out, "ref_v2.norm.txt"), "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(" ".join(yb.words(s, lang)) for s in v2) + "\n")
    with open(os.path.join(out, "v2_changelog.md"), "w", encoding="utf-8", newline="\n") as f:
        f.write(f"# 參考稿 v2 changelog ({lang})\n\n{note}\n\n| 句 | old → new | 套用 | 原因 | 依據 |\n|---|---|---|---|---|\n")
        for r in log:
            f.write(f"| {r['sent']} | {r['old']} → {r['new']} | {'是' if r['applied'] else '否'} | {r['why']} | {r['basis']} |\n")
        if rejected:
            f.write("\n## 辨識來源一致、但審核不收\n\n| 句 | 候選 | 不收的原因 |\n|---|---|---|\n")
            for r in rejected:
                f.write(f"| {r['sent']} | {r['old']} → {r['new']} | {r['reason']} |\n")
    refs = m.setdefault("refs", {})
    refs.setdefault("v2", {})["sha256"] = _sha(os.path.join(out, "ref_v2.txt"))
    refs["v2"]["decisions_applied"] = sum(r["applied"] for r in log)
    refs.setdefault("v2_norm", {})["sha256"] = _sha(os.path.join(out, "ref_v2.norm.txt"))
    refs.setdefault("v2_changelog", {})["sha256"] = _sha(os.path.join(out, "v2_changelog.md"))
    if note:
        m["v2_note"] = note
    with open(os.path.join(out, "manifest.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(m, f, ensure_ascii=False, indent=1)
    return log


def _read_jsonl(path):
    with open(path, encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]


def _hyp_text(path):
    with open(path, encoding="utf-8") as f:
        raw = f.read()
    return json.loads(raw)["text"] if path.endswith(".json") else raw


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    al = sub.add_parser("align")
    al.add_argument("--bench", required=True)
    al.add_argument("--hyp", action="append", required=True, help="來源名=辨識稿 (.json 的 text 或純文字)")
    al.add_argument("--out", required=True)
    v = sub.add_parser("v2")
    v.add_argument("--bench", required=True)
    v.add_argument("--decisions", required=True)
    v.add_argument("--rejected")
    v.add_argument("--note", default="")
    v.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    if a.cmd == "align":
        with open(os.path.join(a.bench, "ref_v1.txt"), encoding="utf-8") as f:
            sents = f.read().splitlines()
        sus = _read_jsonl(os.path.join(a.bench, "suspects_v1.jsonl"))
        hyps = {spec.split("=", 1)[0]: _hyp_text(spec.split("=", 1)[1]) for spec in a.hyp}
        decisions, stats = align(sents, sus, hyps)
        os.makedirs(a.out, exist_ok=True)
        for name, rows in (("suspects_v1.evidence.jsonl", sus), ("decisions.jsonl", decisions)):
            with open(os.path.join(a.out, name), "w", encoding="utf-8", newline="\n") as f:
                f.writelines(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
        print("EVIDENCE", dict(stats))
        for d in decisions:
            print(f"  S{d['sent']:04d} {d['old']!r} → {d['new']!r}")
    else:
        log = make_v2(a.bench, _read_jsonl(a.decisions), a.out, _read_jsonl(a.rejected) if a.rejected else (), a.note)
        print(f"v2：套用 {sum(r['applied'] for r in log)}/{len(log)}")
        for r in log:
            print(f"  S{r['sent']:04d} {r['old']!r} → {r['new']!r} {'套用' if r['applied'] else '不套用'}：{r['why']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
