#!/usr/bin/env python3
"""P173：西文、法文的 wer_num 新舊比較 (舊＝直接用 fr_num_norm／es_num_norm，新＝scoring.fr_wer_norm／es_wer_norm)。只讀檔、不重跑辨識；
新舊在同一份程式裡切換 (scoring.ESFR_WER_NORM)。預設只印場次、wer、wer_num 舊值、新值、差；--show-diff 才印造成差異的字 (參考→辨識)。
新的 wer_num 只應該變低或不變；有變高的印出來，最後回傳 1。

來源：
  e2e_*.json 的 "transcript" 對 fixture 的 "lines" (找 fixture 同 rescore_case.py：--fixture、json 裡的 fixture 欄、suite.json、label)；語系用 fixture 的 lang，只比 es、fr。
  --synthetic：repo 的 meeting_es_short／meeting_fr_short 參考稿，各配幾種「只改數字寫法」和「真的改錯數字」的合成辨識稿 (不是真實辨識結果)。
用法 (要 rapidfuzz)：
  python3 tools/e2e/rescore_esfr.py --synthetic [--show-diff]
  python3 tools/e2e/rescore_esfr.py <資料夾或 e2e json…> [--fixtures 另一個資料夾 …] [--show-diff] [--json 輸出.json]
  python3 tools/e2e/rescore_esfr.py --self-test
"""
import argparse
import contextlib
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import rescore_case as rc  # noqa: E402
import scoring  # noqa: E402
import stage_cer  # noqa: E402

LANGS = ("es", "fr")


@contextlib.contextmanager
def esfr(on):
    before, scoring.ESFR_WER_NORM = scoring.ESFR_WER_NORM, on
    try:
        yield
    finally:
        scoring.ESFR_WER_NORM = before


def measure(ref, hyp, lang, on):
    """(wer 原始詞、wer_num)；沒有 rapidfuzz 時丟 ImportError。"""
    from rapidfuzz.distance import Levenshtein
    with esfr(on):
        r0, h0 = stage_cer.words(ref, True, False), stage_cer.words(hyp, True, False)
        raw = round(Levenshtein.distance(r0, h0) / max(1, len(r0)), 4)
        return raw, stage_cer.wer_num(ref, hyp, True, lang=lang)


def diff_pairs(ref, hyp, lang):
    """舊算法算錯、新算法算對的字：['premier→1er', ...] (詞層級)。"""
    from rapidfuzz.distance import Levenshtein
    with esfr(False):
        r, h = stage_cer.words(ref, True, True, lang), stage_cer.words(hyp, True, True, lang)
    with esfr(True):
        r1, h1 = stage_cer.words(ref, True, True, lang), stage_cer.words(hyp, True, True, lang)
    r0, h0 = stage_cer.words(ref, True, False), stage_cer.words(hyp, True, False)
    bad_new = {(r1[o.src_start + k]) for o in Levenshtein.opcodes(r1, h1) if o.tag != "equal" for k in range(o.src_end - o.src_start)}
    out = []
    for o in Levenshtein.opcodes(r, h):
        if o.tag == "equal":
            continue
        for k in range(o.src_end - o.src_start):
            i = o.src_start + k
            if r[i] not in bad_new:
                out.append(f"{r[i]}→{h[min(o.dest_start + k, max(o.dest_end - 1, o.dest_start))] if h else ''}")
    return out


# ---------- 合成辨識稿：參考稿的數字寫法換成另一種 (WER 該是 0 的) 和真的錯數字 (WER 該 >0 的)
SYN = {
    "es": [("寫成字", [("30 plazas", "treinta plazas"), ("22 personas", "veintidós personas"), ("15 de", "quince de"), ("100 unidades", "cien unidades"),
                       ("200 unidades", "doscientas unidades"), ("6 por ciento", "6 %")]),
           ("寫成數字", [("ocho luces", "8 luces"), ("diez rondas", "10 rondas"), ("tres días", "3 días"), ("primer tema", "1.º tema")]),
           ("數字錯", [("30 plazas", "31 plazas"), ("22 personas", "23 personas"), ("6 por ciento", "7 por ciento")])],
    "fr": [("寫成字", [("30 places", "trente places"), ("22 personnes", "vingt-deux personnes"), ("15 août", "quinze août"), ("100 unités", "cent unités"),
                       ("200 unités", "deux cents unités"), ("6 pour cent", "6 %")]),
           ("寫成數字", [("huit voyants", "8 voyants"), ("dix cycles", "10 cycles"), ("trois jours", "3 jours"), ("premier sujet", "1er sujet"),
                       ("deuxième sujet", "2e sujet"), ("troisième", "3ème")]),
           ("數字錯", [("30 places", "31 places"), ("22 personnes", "23 personnes"), ("6 pour cent", "7 pour cent")])],
}


def synthetic(fixtures):
    for lang in LANGS:
        fx = fixtures.get(f"meeting_{lang}_short")
        if not fx:
            continue
        ref = " ".join(t for _, t in fx["lines"])
        yield f"meeting_{lang}_short:原樣", lang, ref, ref
        for name, subs in SYN[lang]:
            hyp = ref
            for a, b in subs:
                hyp = hyp.replace(a, b)
            yield f"meeting_{lang}_short:{name}", lang, ref, hyp


def rows_from_files(a, fixtures):
    e2e, _ = rc.find(a.paths)
    for name, p in e2e:
        res = rc._json(p)
        if not isinstance(res, dict) or not isinstance(res.get("transcript"), str):
            raise ValueError(f"{name}：沒有 transcript")
        if a.fixture:
            fname, fx = os.path.splitext(os.path.basename(a.fixture))[0], rc._json(a.fixture)
        else:
            fname, fx, _ = rc.pick_fixture(p, res, fixtures)
        if fx is None or not rc._good_fixture(fx):
            raise ValueError(f"{name}：找不到 fixture ({fname or res.get('label')})，請用 --fixture 或 --fixtures")
        lang = fx.get("lang") or "zh"
        if lang not in LANGS:
            continue
        yield f"{name} ({fname})", lang, " ".join(t for _, t in fx["lines"]), res["transcript"]


def run(items, show_diff, out=None):
    """回傳 (rows, 有變高的數量)。"""
    out = out or sys.stdout
    rows, higher = [], 0
    print("| 場次 | 語系 | wer | wer_num 舊 | wer_num 新 | 差 (百分點) |\n|---|---|---|---|---|---|", file=out)
    for name, lang, ref, hyp in items:
        raw, old = measure(ref, hyp, lang, False)
        _, new = measure(ref, hyp, lang, True)
        d = round((new - old) * 100, 2)
        higher += new > old
        rows.append({"case": name, "lang": lang, "wer": raw, "old": old, "new": new, "diff_points": d})
        print(f"| {name} | {lang} | {raw:.2%} | {old:.2%} | {new:.2%} | {'0' if d == 0 else f'{d:+.2f}'} |", file=out)
        if show_diff and old != new:
            rows[-1]["pairs"] = diff_pairs(ref, hyp, lang)
            print("  - " + "、".join(rows[-1]["pairs"]), file=out)
    n_changed = sum(r["old"] != r["new"] for r in rows)
    print(f"\n比了 {len(rows)} 場，變了 {n_changed} 場，變高 {higher} 場", file=out)
    if higher:
        print("有 wer_num 變高，不應該發生，請回報", file=sys.stderr)
    return rows, higher


def self_test():
    items = list(synthetic(rc.load_fixtures([rc.FIXTURES])))
    import io
    rows, higher = run(items, False, io.StringIO())
    by = {r["case"]: r for r in rows}
    ok = higher == 0 and len(rows) == 8
    ok &= all(by[f"meeting_{l}_short:原樣"]["new"] == 0 for l in LANGS)
    ok &= all(by[f"meeting_{l}_short:數字錯"]["new"] > 0 for l in LANGS)
    ok &= by["meeting_fr_short:寫成數字"]["new"] == 0 and by["meeting_fr_short:寫成數字"]["old"] > 0
    print("self-test " + ("OK" if ok else "FAIL"))
    return 0 if ok else 1


def main(argv=None):
    ap = argparse.ArgumentParser(description="西、法文 wer_num 舊 (fr／es_num_norm) 對新 (fr／es_wer_norm)")
    ap.add_argument("paths", nargs="*", help="e2e_*.json 或資料夾")
    ap.add_argument("--fixture", default=None)
    ap.add_argument("--fixtures", action="append", default=[])
    ap.add_argument("--synthetic", action="store_true", help="用 repo 的 es_short／fr_short 加合成辨識稿")
    ap.add_argument("--show-diff", action="store_true", help="印造成差異的字 (參考→辨識)")
    ap.add_argument("--json", default=None)
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args(argv)
    for st in (sys.stdout, sys.stderr):
        if hasattr(st, "reconfigure"):
            st.reconfigure(encoding="utf-8")
    if a.self_test:
        return self_test()
    if not a.paths and not a.synthetic:
        ap.error("請給資料夾、檔案或 --synthetic")
    try:
        import rapidfuzz  # noqa: F401
    except ImportError:
        print("沒有裝 rapidfuzz，算不了 wer_num", file=sys.stderr)
        return 1
    fixtures = rc.load_fixtures([rc.FIXTURES] + a.fixtures)
    bad, items = 0, []
    if a.synthetic:
        items += list(synthetic(fixtures))
    if a.paths:
        try:
            items += list(rows_from_files(a, fixtures))
        except (OSError, ValueError) as e:
            print(f"讀不了：{type(e).__name__}: {e}", file=sys.stderr)
            bad = 1
    rows, higher = run(items, a.show_diff)
    if a.json:
        with open(a.json, "w", encoding="utf-8", newline="\n") as f:
            json.dump(rows, f, ensure_ascii=False, indent=1)
            f.write("\n")
    return 1 if (bad or higher) else 0


if __name__ == "__main__":
    sys.exit(main())
