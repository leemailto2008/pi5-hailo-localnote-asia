#!/usr/bin/env python3
"""用已存的 e2e 結果比較「分大小寫 (舊)」和「不分大小寫 (新，P167、P167b)」的 CER、WER。只讀檔，不重跑辨識；新舊在同一份程式裡切換 (scoring.LATIN_LOWER)。

每場印舊、新的 cer、cer_num 和 wer (stage_cer.wer_num；中日韓粵要 jieba、opencc，沒有就 n/a)；有變的列出造成差異的字 (參考→辨識，例：Mary→mary)。
新的 CER、WER 只會變低或不變；有變高的會印出來、最後回傳 1。

來源：e2e_*.json 的 "transcript" 對 fixture 的 "lines" (和 rescore_lang.py 相同)。fixture 依序這樣找：
  1. --fixture；2. e2e json 的 fixture 欄 (P166c 起)；3. 同資料夾 suite.json 裡 job 相同的案例；4. label 就是 fixture 名稱而且 minutes 相同；
  5. 哪一份 fixture 用舊算法重算，會得到檔裡存的字數 (ref_chars 相同) 和 cer (差 0.5% 以內)，而且只有一份。找不到的列在 stderr。
stage_cer.py 的 stage.json 只有數字、沒有逐字稿，不能重算：用裡面的 job 找 e2e json，找不到的列出來。
要重算各階段 (S0～S3) 時給 --run，和 stage_cer.py 相同的三個檔 (要在 Pi 上跑，需要 jieba、opencc 等)。

用法 (要 cn2an，建議 rapidfuzz、opencc)：
  python3 tools/e2e/rescore_case.py <資料夾或檔…> [--fixtures 另一個 fixture 資料夾 …] [--json 輸出.json]
  python3 tools/e2e/rescore_case.py --run <e2e_*.json> <live_asr.json> <fixture.json> [--run …] [--lang-num-norm]
"""
import argparse
import contextlib
import json
import os
import re
import sys
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fixture_lookup  # noqa: E402
import scoring  # noqa: E402
import stage_cer  # noqa: E402

FIXTURES = os.path.join(HERE, "fixtures")
METRICS = ("cer", "cer_num", "wer")


@contextlib.contextmanager
def latin_lower(on):
    """這一段用新 (True) 或舊 (False) 的算法。"""
    before, scoring.LATIN_LOWER = scoring.LATIN_LOWER, on
    try:
        yield
    finally:
        scoring.LATIN_LOWER = before


def _wer(transcript, fixture, lang):
    """整場的 WER (同 stage_cer 的 S3 列)；沒有 jieba 等套件回傳 None。"""
    spaced = (fixture.get("lang") or "zh") not in scoring._NO_SPACE_LANGS
    ref = (" " if spaced else "").join(t for _, t in fixture["lines"])
    lang = None if spaced else lang
    try:
        return stage_cer.wer_num(scoring.strip_ref_paren_latin(ref, lang) if lang else ref, transcript, spaced, lang=lang)
    except ImportError:
        return None


def checks(transcript, fixture, lang, on):
    with latin_lower(on):
        return {**scoring.transcript_checks(transcript, fixture, lang=lang), "wer": _wer(transcript, fixture, lang)}


def _word_ids(text, normed):
    """normed (norm 之後，空白都拿掉了) 每個位置是 text 的第幾個英文單字；不是英文字母是 None。"""
    ids, n, prev = [], 0, False
    for c in text:
        lat = bool(scoring._latin(c))
        if lat:
            n += not prev
            ids.append(n)
        prev = lat
    it = iter(ids)
    return [next(it, None) if scoring._latin(c) else None for c in normed]


def case_pairs(ref, hyp):
    """只差大小寫、所以舊算法算錯的字：Counter({"Mary→mary": 2})。"""
    with latin_lower(False):
        r, h = scoring.norm(ref), scoring.norm(hyp)
    with latin_lower(True):
        r1, h1 = scoring.norm(ref), scoring.norm(hyp)
    try:
        from rapidfuzz.distance import Levenshtein
        ops = [(o.tag, o.src_start, o.src_end, o.dest_start) for o in Levenshtein.opcodes(r1, h1)]
    except ImportError:
        import difflib
        ops = [o[:4] for o in difflib.SequenceMatcher(None, r1, h1, autojunk=False).get_opcodes()]
    word, out = _word_ids(ref, r), Counter()
    for tag, a0, a1, b0 in ops:
        if tag != "equal":
            continue
        i = a0
        while i < a1:
            j = b0 + i - a0
            if r[i] == h[j]:
                i += 1
                continue
            lo, hi = i, i + 1                     # 往兩邊擴成整個英文單字
            while lo > a0 and word[lo - 1] == word[i] is not None:
                lo -= 1
            while hi < a1 and word[hi] == word[i] is not None:
                hi += 1
            out[f"{r[lo:hi]}→{h[b0 + lo - a0:b0 + hi - a0]}"] += 1
            i = hi
    return out


# ---------- 找檔

def _json(path):
    with open(path, encoding="utf-8-sig") as f:
        s = f.read()
    return json.loads(s) if s.strip() else {}


def _quiet(path):
    try:
        d = _json(path)
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def find(paths):
    """(e2e json 清單, stage json 清單)，每項 (顯示名稱, 路徑)。"""
    e2e, stage = [], []
    for p in paths:
        if os.path.isdir(p):
            found = []
            for root, dirs, files in os.walk(p):
                dirs.sort()
                found += [(os.path.relpath(os.path.join(root, n), p).replace(os.sep, "/"), os.path.join(root, n)) for n in sorted(files)]
        else:
            found = [(os.path.basename(p), p)]
        for name, full in found:
            base = os.path.basename(full)
            if re.fullmatch(r"stage.*\.json", base):
                stage.append((name, full))
            elif re.fullmatch(r"e2e_.*\.json", base) or (not os.path.isdir(p) and base.endswith(".json")):
                e2e.append((name, full))
    return e2e, stage


def load_fixtures(dirs):
    """{名稱: fixture}，只收有 lines 的。先找到的優先 (repo 的 fixtures 在最前)。"""
    out = {}
    for d in dirs:
        for n in sorted(os.listdir(d)):
            if n.endswith(".json") and n[:-5] not in out:
                fx = _quiet(os.path.join(d, n))
                if _good_fixture(fx):
                    out[n[:-5]] = fx
    return out


def _good_fixture(fx):
    ls = fx.get("lines")
    return isinstance(ls, list) and bool(ls) and all(isinstance(x, list) and len(x) == 2 and isinstance(x[1], str) for x in ls)


def pick_fixture(path, res, fixtures):
    """這份 e2e json 是哪一份 fixture：(名稱, fixture, 提示)；不知道是 (None, None, "")，知道名稱但 fixtures 裡沒有是 (名稱, None, 提示)。"""
    name, note = fixture_lookup.lookup(os.path.dirname(os.path.abspath(path)), res.get("job"), [res], fixtures.get)
    if name:
        return name, fixtures.get(name), note
    ev = res.get("transcript_eval")
    if not isinstance(ev, dict) or not isinstance(ev.get("cer"), (int, float)):
        return None, None, ""
    hits = []
    for name, fx in fixtures.items():
        with latin_lower(False):
            sep = "" if (fx.get("lang") or "zh") in scoring._NO_SPACE_LANGS else " "
            ref = sep.join(t for _, t in fx["lines"])
            if len(scoring.norm(ref)) == ev.get("ref_chars") and abs(scoring.cer(ref, res["transcript"]) - ev["cer"]) <= 0.005:
                hits.append(name)
    return (hits[0], fixtures[hits[0]], "") if len(hits) == 1 else (None, None, "")


# ---------- 比較

def compare(res, fixture, lang=None):
    """一場的新舊 CER。lang 沒給時用檔裡存的 score_lang (P165)。"""
    saved = res.get("transcript_eval") if isinstance(res.get("transcript_eval"), dict) else {}
    lang = lang or saved.get("score_lang")
    t = res["transcript"]
    old, new = checks(t, fixture, lang, False), checks(t, fixture, lang, True)
    out = {"label": res.get("label") or "", "lang": fixture.get("lang") or "zh", "saved_cer": saved.get("cer"),
           "ref_chars": (old["ref_chars"], new["ref_chars"])}
    for k in METRICS:
        out[f"{k}_old"], out[f"{k}_new"] = old[k], new[k]
    out["changed"] = any(old[k] != new[k] for k in METRICS)
    out["higher"] = any(None not in (old[k], new[k]) and new[k] > old[k] for k in METRICS)
    sep = "" if out["lang"] in scoring._NO_SPACE_LANGS else " "
    out["pairs"] = dict(case_pairs(sep.join(x for _, x in fixture["lines"]), t).most_common()) if out["changed"] else {}
    return out


def _pct(v):
    return "n/a" if v is None else f"{v:.2%}"


def _move(old, new):
    return f"{_pct(old)} | {_pct(new)} | " + ("n/a" if None in (old, new) else "0" if old == new else f"{(new - old) * 100:+.2f}")


def stage_table(runs, lang_norm):
    """--run：各階段新舊的 cer_num、cer_raw、wer_num。回傳有沒有變高。"""
    print("| label | 引擎 | 階段 | cer_num 舊→新 | cer 舊→新 | wer_num 舊→新 |\n|---|---|---|---|---|---|")
    higher = False
    for r in runs:
        with latin_lower(False):
            old = stage_cer.score_run(*r, lang_norm=lang_norm)
        with latin_lower(True):
            new = stage_cer.score_run(*r, lang_norm=lang_norm)
        for a, b in zip(old["rows"], new["rows"]):
            print(f"| {old['label']} | {old['engine']} | {a['stage']} | {_pct(a['cer_num'])}→{_pct(b['cer_num'])} | {_pct(a['cer_raw'])}→{_pct(b['cer_raw'])} | "
                  f"{_pct(a.get('wer_num'))}→{_pct(b.get('wer_num'))} |")
            higher |= any(None not in (a.get(k), b.get(k)) and b[k] > a[k] for k in ("cer_num", "cer_raw", "wer_num"))
    if higher:
        print("有 CER 或 WER 變高，不應該發生，請回報", file=sys.stderr)
    return higher


def main(argv=None):
    ap = argparse.ArgumentParser(description="比較分大小寫 (舊) 和不分大小寫 (新) 的 CER、WER")
    ap.add_argument("paths", nargs="*", help="e2e_*.json、stage.json 或資料夾 (遞迴)")
    ap.add_argument("--fixture", default=None, help="全部的 e2e json 都用這一份 fixture")
    ap.add_argument("--fixtures", action="append", default=[], help="另外的 fixture 資料夾 (可以給多次，例：FLEURS 的)")
    ap.add_argument("--lang", default=None, help="cer_num 用的語系 (預設用檔裡存的 score_lang)")
    ap.add_argument("--run", nargs=3, action="append", default=[], metavar=("E2E_JSON", "LIVE_ASR_JSON", "FIXTURE"), help="重算各階段，同 stage_cer.py")
    ap.add_argument("--lang-num-norm", action="store_true", help="--run 用，同 stage_cer.py")
    ap.add_argument("--json", default=None, help="另存結果 (含造成差異的字，不含逐字稿)")
    a = ap.parse_args(argv)
    for st in (sys.stdout, sys.stderr):          # Windows 的 cp950 印不出外語
        if hasattr(st, "reconfigure"):
            st.reconfigure(encoding="utf-8")
    if scoring.cn2an is None:
        ap.error("沒有裝 cn2an，算不了 cer_num")
    if not a.paths and not a.run:
        ap.error("請給資料夾、檔案或 --run")
    bad = int(stage_table(a.run, a.lang_num_norm)) if a.run else 0
    if not a.paths:
        return 1 if bad else 0
    e2e, stage = find(a.paths)
    if not e2e and not stage:
        print("沒有找到 e2e_*.json", file=sys.stderr)
        return 1
    fixtures = load_fixtures([FIXTURES] + a.fixtures)
    rows, jobs, empty = [], set(), 0
    print("| 檔案 | fixture | 語系 | cer 舊 | cer 新 | 差 (百分點) | cer_num 舊 | cer_num 新 | 差 (百分點) | wer 舊 | wer 新 | 差 (百分點) |")
    print("|---|---|---|---|---|---|---|---|---|---|---|---|")
    for name, p in e2e:
        try:
            res = _json(p)
            if not isinstance(res, dict) or (res and not isinstance(res.get("transcript"), str)):
                raise ValueError("沒有 transcript")
            jobs.add(res.get("job"))
            if not (res.get("transcript") or "").strip():
                empty += 1
                print(f"| {name} | 空檔 | | | | | | | | | | |")
                continue
            note = ""
            if a.fixture:
                fname, fx = os.path.splitext(os.path.basename(a.fixture))[0], _json(a.fixture)
                if not _good_fixture(fx):
                    raise ValueError("fixture 沒有 lines")
            else:
                fname, fx, note = pick_fixture(p, res, fixtures)
            if fx is None:
                bad += 1
                why = f"e2e json 記的 fixture {fname} 不在這裡，請用 --fixtures 指定它的資料夾" if fname else \
                    f"不知道是哪一份 fixture (label={res.get('label')})，請用 --fixture 或 --fixtures 指定"
                print(f"略過 {name}：{why}", file=sys.stderr)
                continue
        except (OSError, ValueError) as e:
            bad += 1
            print(f"讀不了 {name}：{type(e).__name__}: {e}", file=sys.stderr)
            continue
        r = {"file": name, "fixture": fname, "note": note, **compare(res, fx, a.lang)}
        rows.append(r)
        print(f"| {name} | {fname} | {r['lang']} | {_move(r['cer_old'], r['cer_new'])} | {_move(r['cer_num_old'], r['cer_num_new'])} | "
              f"{_move(r['wer_old'], r['wer_new'])} |")
    changed = [r for r in rows if r["changed"]]
    by_lang = Counter(r["lang"] for r in rows), Counter(r["lang"] for r in changed)
    print(f"\n比了 {len(rows)} 場，變了 {len(changed)} 場" + (f" ({'、'.join(f'{k} {by_lang[1][k]}/{n}' for k, n in sorted(by_lang[0].items()))})" if rows else "")
          + (f"；空檔 {empty} 份" if empty else ""))
    n_wer = sum(r["wer_old"] is None for r in rows)
    if n_wer:
        print(f"{n_wer} 場沒有算 WER：缺 jieba、opencc 或 rapidfuzz")
    for r in changed:
        pairs = "、".join(k + (f" ×{n}" if n > 1 else "") for k, n in r["pairs"].items())
        print(f"- {r['file']}：{pairs or '(找不到只差大小寫的字，請回報)'}")
    for r in rows:
        if r["note"]:
            print(f"- 注意 {r['file']}：{r['note']}")
        if r["saved_cer"] is not None and abs(r["saved_cer"] - r["cer_old"]) > 0.0001:
            print(f"- 注意 {r['file']}：存的 cer 是 {_pct(r['saved_cer'])}，舊算法現在算是 {_pct(r['cer_old'])} (存檔後 fixture 或其他評分規則改過)")
        if r["higher"] or r["ref_chars"][0] != r["ref_chars"][1]:
            bad += 1
            print(f"{r['file']}：CER 或 WER 變高，或字數變了，不應該發生，請回報", file=sys.stderr)
    for name, p in stage:
        try:
            d = _json(p) or []
            runs = d if isinstance(d, list) else [d]
            want = [x.get("job") for x in runs if isinstance(x, dict)]
        except (OSError, ValueError) as e:
            bad += 1
            print(f"讀不了 {name}：{type(e).__name__}: {e}", file=sys.stderr)
            continue
        miss = [str(j) for j in want if j not in jobs]
        if not want:
            print(f"- {name}：空檔")
        elif miss:
            print(f"- {name}：stage.json 沒有存逐字稿，這裡也沒有同一個 job 的 e2e json，不能重算：{'、'.join(miss)}")
    if a.json:
        with open(a.json, "w", encoding="utf-8", newline="\n") as f:
            json.dump(rows, f, ensure_ascii=False, indent=1)
            f.write("\n")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
