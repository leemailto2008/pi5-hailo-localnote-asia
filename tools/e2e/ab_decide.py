#!/usr/bin/env python3
"""P178：A/B 切法的判定表 (採用／維持／判不了)。只用標準函式庫；讀 PS 行的函式從 ab_table import，不改 ab_table。

輸入：一或多個 PS 行的 .out 檔 (格式同 ab_table；「-」讀 stdin)：
    PS <測資> <擾動> <A|B|C> RESLICE … lang=xx S0 cer_num x wer y
--pairs A:B,C:B   左邊是候選、右邊是現行。
--group 名稱=測資1,測資2   把同一格的多份測資合成一列 (可以給多個)；沒被 group 到的測資各自一列。

名詞：
  一「場」＝同一份測資、同一個擾動的一對 (候選 vs 現行)，差＝左−右 (負＝候選誤差較低、較好)。只有一邊有的擾動不算場，數目印 stderr。
  主量法：中日韓粵 (lang= 或名稱) 用 cer_num，其他用 wer (同 ab_table.metric_for)；輔量法是另一個。
  較好／較差／平手：主量法差 < −1e-9／> +1e-9／絕對值 < 1e-9 (平手)。group 那列是全部場合起來算。
  差一律乘 100 印百分點兩位小數 (輸入已是百分比時給 --unit pct)。
判定 (順序有意義，先維持、再採用、其他判不了)：
  維持：主量法平均 >= 0，或主量法較好場數 <= 一半 (較好*2 <= 場數)。(兩條定義會重疊，先看維持較保守：不改產品。)
  (P178b) zh／ja／yue／cmn 沒有空格，輔量法 WER 沒有意義：照印數字但標「不適用」，不參加判定 (採用不看輔量法、不判方向相反／沒資料)。ko 有空格，照舊。
          group 裡混了有空格和沒空格的語系 → 錯誤、回傳 1。同一列有 >= 2 個候選都採用時，表後印一行提示 (不改判定)。
  採用：每份測資至少 5 場、主量法沒有任何一場較差、主量法平均 < 0，而且輔量法平均不 > 0 (輔量法至少要有一場有值)。
  判不了：其他；原因全部列出 (幾場變差、兩量法方向相反、場數不足、group 哪一份反向、輔量法沒有資料)。
  完全沒有場時也是判不了 (原因：沒有場)。
輔量法有幾場缺值：只用有值的場，並寫出用了幾場。
回傳 1：讀不了的檔、group 裡測資的主量法不同 (那一列不印判定)、沒讀到任何 PS 行。--group 指到不存在的測資：stderr 寫出，算 0 場。

用法：
  python3 tools/e2e/ab_decide.py pslice1213.out --pairs A:B,C:B --group usb_yue=usb_yue_short,usb_yue_talk
"""
import argparse
import itertools
import os
import re
import statistics
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import ab_table as ab  # noqa: E402

EPS = 1e-9
MIN_FIELDS = 5
NOSPACE = {"zh", "ja", "yue", "cmn"}  # 沒有空格的語系：WER 沒有意義，輔量法不參加判定 (ko 有空格，不在內)
NOSPACE_NOTE = "輔量法不適用（沒有空格的語系）"


def is_nospace(name, lang=None):
    """語系是不是 zh／ja／yue／cmn：判斷方式同 ab_table.metric_for (先看 lang= 的第一段，沒有才看名稱)。"""
    if lang:
        return re.split(r"[-_]", lang.lower())[0] in NOSPACE
    toks = [t for t in re.split(r"[_\-.\d]+", name.lower()) if t]
    if toks and toks[0] in ab.CJK_TOKENS:
        return toks[0] in NOSPACE
    hit = [t for t in toks if t in ab.CJK_TOKENS]
    return bool(hit) and hit[0] in NOSPACE


def _other(m):
    return "wer" if m == "cer_num" else "cer_num"


def collect(runs, name, left, right, metric):
    """一份測資一組對的場：回傳 (場 [{pert, p, s}], 只有一邊的擾動數)；p＝主量法差、s＝輔量法差 (沒值是 None)，都還沒乘 100。
    主量法兩邊任一邊缺值的擾動不算場 (算進第二個回傳值)。"""
    L = {p for (n, p, a) in runs if n == name and a == left}
    R = {p for (n, p, a) in runs if n == name and a == right}
    fields, skipped = [], len(L ^ R)
    sec = _other(metric)
    for p in sorted(L & R):
        a, b = runs[(name, p, left)], runs[(name, p, right)]
        if a.get(metric) is None or b.get(metric) is None:
            skipped += 1
            continue
        s = a[sec] - b[sec] if a.get(sec) is not None and b.get(sec) is not None else None
        fields.append({"pert": p, "p": a[metric] - b[metric], "s": s})
    return fields, skipped


def _mean(xs):
    return statistics.mean(xs) if xs else None


def decide(members, k=100.0, sec_applies=True):
    """sec_applies=False (沒有空格的語系)：輔量法照算照印，但不參加判定，原因欄加註。
    members：[(測資名, 場 list)]，回傳 dict(n、mean、better、worse、tie、sec_mean、sec_n、verdict、reasons)；平均已乘 k。"""
    allf = [f for _, fs in members for f in fs]
    n = len(allf)
    pd = [f["p"] for f in allf]
    sd = [f["s"] for f in allf if f["s"] is not None]
    better = sum(d < -EPS for d in pd)
    worse = sum(d > EPS for d in pd)
    tie = n - better - worse
    mean = _mean(pd)
    smean = _mean(sd)
    out = {"n": n, "mean": None if mean is None else mean * k, "better": better, "worse": worse, "tie": tie,
           "sec_mean": None if smean is None else smean * k, "sec_n": len(sd)}
    note = [] if sec_applies else [NOSPACE_NOTE]
    if n == 0:
        out.update(verdict="判不了", reasons=["沒有場"] + note)
        return out
    if mean >= 0 or better * 2 <= n:
        why = []
        if mean >= 0:
            why.append(f"主量法平均 {mean * k:+.2f}，沒有變好")
        if better * 2 <= n:
            why.append(f"主量法較好 {better}/{n} 場，沒有超過一半")
        out.update(verdict="維持", reasons=why + note)
        return out
    reasons = []
    short = [f"{nm} {len(fs)} 場" for nm, fs in members if len(fs) < MIN_FIELDS]
    if short:
        reasons.append(f"場數不足 {MIN_FIELDS} ({'、'.join(short)})")
    if worse:
        reasons.append(f"主量法 {worse} 場變差")
    if len(members) > 1:
        for nm, fs in members:
            pm = _mean([f["p"] for f in fs])
            if pm is not None and pm > EPS:
                reasons.append(f"{nm} 主量法平均 {pm * k:+.2f}，和合起來的方向相反")
    if not sec_applies:
        pass
    elif not sd:
        reasons.append("輔量法沒有資料")
    elif smean > 0:
        reasons.append(f"兩種量法方向相反 (輔量法平均 {smean * k:+.2f})")
    if reasons:
        out.update(verdict="判不了", reasons=reasons + note)
    elif not sec_applies:
        out.update(verdict="採用", reasons=[f"每份測資 >= {MIN_FIELDS} 場、主量法 {better}/{n} 場較好、無較差、平均 {mean * k:+.2f}"] + note)
    else:
        out.update(verdict="採用", reasons=[f"每份測資 >= {MIN_FIELDS} 場、主量法 {better}/{n} 場較好、無較差、平均 {mean * k:+.2f}、輔量法平均 {smean * k:+.2f}"])
    return out


def _fmt(v):
    return "n/a" if v is None else f"{v:+.2f}"


def _each(fields, key, k):
    return " ".join(f"{f['pert']}:{'n/a' if f[key] is None else format(f[key] * k, '+.2f')}" for f in fields) or "-"


def run(runs, pairs, groups, k=100.0, out=None):
    """印表；回傳 0／1 (group 量法不同 → 1)。"""
    out = out or sys.stdout
    err = 0
    langs = ab.name_langs(runs)
    names = sorted({r[0] for r in runs})
    grouped = {m for ms in groups.values() for m in ms}
    rows = [(g, ms) for g, ms in groups.items()] + [(n, [n]) for n in names if n not in grouped]
    for g, ms in groups.items():
        for m in ms:
            if m not in names:
                print(f"警告：--group {g} 指到的測資 {m} 在資料裡找不到，算 0 場", file=sys.stderr)
    print(f"成對差＝左(候選)−右(現行)，單位百分點；負＝候選較好。主量法：中日韓粵 cer_num、其他 wer，輔量法是另一個。", file=out)
    print("| 測資 | 比較 | 主量法 | 場數 | 主:平均差 | 較好/較差/平手 | 輔:平均差 (用幾場) | 判定 | 原因 |\n|---|---|---|---|---|---|---|---|---|", file=out)
    details = []
    adopted = {}
    for g, ms in rows:
        present = [m for m in ms if m in names]
        metrics = {m: ab.metric_for(m, "auto", langs.get(m)) for m in present}
        if len(set(metrics.values())) > 1:
            print(f"錯誤：group {g} 裡的測資主量法不同 ({', '.join(f'{m}={v}' for m, v in metrics.items())})，不能合成一列", file=sys.stderr)
            err = 1
            continue
        spaces = {m: is_nospace(m, langs.get(m)) for m in present}
        if len(set(spaces.values())) > 1:
            desc = ", ".join(m + ("=沒有空格" if v else "=有空格") for m, v in spaces.items())
            print(f"錯誤：group {g} 裡的測資有的有空格、有的沒有 ({desc})，輔量法適用不同，不能合成一列", file=sys.stderr)
            err = 1
            continue
        nospace = next(iter(spaces.values()), None)
        if nospace is None:
            nospace = is_nospace(ms[0], None)
        metric = next(iter(metrics.values()), None) or ab.metric_for(ms[0], "auto", None)
        for left, right in pairs:
            members, skipped = [], 0
            for m in ms:
                fs, sk = collect(runs, m, left, right, metric) if m in names else ([], 0)
                members.append((m, fs))
                skipped += sk
            if skipped:
                print(f"{g} {left}−{right}：只有一邊或主量法缺值的擾動 {skipped} 個，不算場", file=sys.stderr)
            d = decide(members, k, not nospace)
            sec = "n/a" if d["sec_mean"] is None else f"{d['sec_mean']:+.2f} ({d['sec_n']}/{d['n']} 場)"
            if nospace:
                sec += "（不適用）"
            print(f"| {g} | {left}−{right} | {metric} | {d['n']} | {_fmt(d['mean'])} | {d['better']}/{d['worse']}/{d['tie']} | {sec} | "
                  f"{d['verdict']} | {'；'.join(d['reasons'])} |", file=out)
            details.append((g, left, right, metric, members))
            if d["verdict"] == "採用":
                adopted.setdefault((g, right), []).append(left)
    for (g, right), lefts in adopted.items():
        if len(lefts) >= 2:
            cmp_ = "、".join(f"{a}:{b}" for a, b in itertools.combinations(lefts, 2))
            print(f"\n提示 {g}：{'、'.join(lefts)} 都採用 (對 {right})，請另比 {cmp_}", file=out)
    print("\n每份測資的成對差 (百分點；主量法／輔量法，n/a＝缺值)：", file=out)
    for g, left, right, metric, members in details:
        for m, fs in members:
            print(f"- {g} {left}−{right} / {m} ({len(fs)} 場)：主 {metric} {_each(fs, 'p', k)}；輔 {_other(metric)} {_each(fs, 's', k)}", file=out)
    return err


def _parse_pairs(ap, s):
    try:
        pairs = [tuple(p.split(":", 1)) for p in s.split(",") if p]
        if not pairs or any(len(p) != 2 or not p[0] or not p[1] for p in pairs):
            raise ValueError
    except ValueError:
        ap.error("--pairs 格式是 左:右[,左:右…]")
    return pairs


def main(argv=None):
    ap = argparse.ArgumentParser(description="A/B 切法的判定表 (採用／維持／判不了)")
    ap.add_argument("files", nargs="+", help="PS 行的 .out 檔 (-＝stdin)")
    ap.add_argument("--pairs", default="A:B,C:B", help="左(候選):右(現行)，逗號分開 (預設 A:B,C:B)")
    ap.add_argument("--group", action="append", default=[], metavar="名稱=測資1,測資2", help="把多份測資合成一列，可重複")
    ap.add_argument("--unit", choices=("auto", "frac", "pct"), default="auto", help="auto／frac＝輸入是比例、乘 100 (預設)；pct＝輸入已是百分比")
    a = ap.parse_args(argv)
    for st in (sys.stdout, sys.stderr):
        if hasattr(st, "reconfigure"):
            st.reconfigure(encoding="utf-8")
    pairs = _parse_pairs(ap, a.pairs)
    groups = {}
    for gs in a.group:
        nm, eq, rest = gs.partition("=")
        ms = [m for m in rest.split(",") if m]
        if not eq or not nm or not ms:
            ap.error(f"--group 格式是 名稱=測資1,測資2：{gs}")
        if nm in groups:
            ap.error(f"--group 名稱重複：{nm}")
        groups[nm] = ms
    stats = {}
    runs, bad, dup, n = ab.read_runs(a.files, stats)
    if dup:
        print(f"重複 {dup} 筆 (同名稱、擾動、切法)：取最後一行", file=sys.stderr)
    if not runs:
        print("沒有讀到任何 PS 行", file=sys.stderr)
        return 1
    rc = run(runs, pairs, groups, ab._scale(runs, a.unit))
    return 1 if (bad or rc) else 0


if __name__ == "__main__":
    sys.exit(main())
