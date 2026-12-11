#!/usr/bin/env python3
"""即時翻譯的評分 (P166)：讀 *.live_tr.json (LiveTranslator.dump())，算三個分數，分開列、不合成一個。只讀檔，不叫模型。

1. chrF：整份譯文接起來，對整份參考稿 (要 sacrebleu；沒裝就跳過)。中文兩邊先把國字數字轉成阿拉伯數字 (參考稿寫「三十個」、
   產品的提示詞要譯文寫「30個」，不轉的話翻對也扣分；12-11 PC 決定，同 cer_num 的做法)。
2. 事實保住率：參考 fixture 的 facts 在譯文裡找得到的比例。數字要整串對上 (「2000」不算有「200」)；只看有沒有出現，不看在哪一句。
3. 保留原文比例：翻過的段裡，沒翻成 (kept)、譯文和原文相同、或夾著原文的比例。夾原文沿用產品的 transcript_translate.untranslated_left；
   原文本來就是目標語言的照抄不算 (產品的 in_target_language)，另外列出段數。
另印延遲 p50／p90 (秒)。參考稿依目標語言選 fixtures/meeting_<en|zh>_short.json (同一場會議)；其他目標語言沒有參考稿，只算 3 和延遲。
同一個資料夾的 suite.json／e2e_*.json 看得出是別場會議時，也只算 3 和延遲 (meeting_of)；看不出來而事實保住率 < 20% 時印警告。

用法 (要能 import code_dispatcher，Pi 上用 app 的 venv)：
  python3 tools/e2e/translate_score.py <*.live_tr.json 或資料夾…> [--fixture 參考.json] [--json 輸出.json]
  python3 tools/e2e/translate_score.py <資料夾> --scan          # 另列每份算成「保留原文」的前 5 段 (只印編號、長度)；加 --show-text 印內容
空檔 (沒有翻過的段) 印「空檔」；讀不了的檔印到 stderr，最後回傳 1。
"""
import argparse
import json
import os
import re
import sys
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "..", "code_dispatcher"))
import scoring  # noqa: E402
import transcript_translate as tt  # noqa: E402

REFS = {"en": "meeting_en_short", "zh": "meeting_zh_short"}
NO_SACREBLEU = "sacrebleu 沒裝，chrF 跳過"
SCAN_SHOW = 5
SHORT_MEETINGS = tuple(f"meeting_{x}_short" for x in "en ja es fr ar ms ko yue zh".split())      # 同一場會議的各語言版
LOW_FACT_RATE = 0.2        # 事實保住率低於這個：可能不是同一場會議 (P166b)


# ---------- 事實

_MONTHS = "january february march april may june july august september october november december".split()
_MONTH_RE = "|".join(f"{m}|{m[:3]}|{m[:4]}" for m in _MONTHS)
_DAY_FIRST_RE = re.compile(rf"\b(?:the )?(\d{{1,2}}) (?:of )?({_MONTH_RE})\b\.?")
_MONTH_DAY_RE = re.compile(rf"\b({_MONTH_RE})\b\.? (?:the )?(\d{{1,2}})\b")
_CN_NUM = "零〇一二兩两三四五六七八九十百千萬万億亿"


def _en_form(text):
    """數字寫法統一 (scoring.en_num_norm)，再把「15 March」「15th of March」「Mar 15」統一成「march 15」。"""
    t = re.sub(r"\s+", " ", scoring.en_num_norm(text))
    t = _DAY_FIRST_RE.sub(r"\2 \1", t)
    return _MONTH_DAY_RE.sub(lambda m: f"{next(x for x in _MONTHS if x.startswith(m.group(1)))} {m.group(2)}", t)


def _forms(text, target):
    """同一段文字的幾種寫法：原樣；中文另做國字數字 → 阿拉伯數字 (num_norm 用的同一步；num_norm 本身會把 % 刪掉，6% 會對到任何一個 6)。"""
    text = text or ""
    if target == "en":
        out = [_en_form(text)]
    else:
        out = [text]
        if scoring.cn2an is not None:
            try:
                out += [scoring._cn_digits(text), scoring._fact_num_variant(text)]
            except Exception as e:      # cn2an 對奇怪的數字串會丟例外：只用原樣比
                print(f"[translate_score] 國字數字轉換略過：{e}", file=sys.stderr)
    return [re.sub(r"\s+", " ", scoring.to_tw(t).lower().replace("臺", "台").replace("周", "週").replace("％", "%")) for t in out]


def _needle_re(v):
    """頭尾的數字、英文字不能是更長一串的一部分 (200／2000、mary／summary、十輪／二十輪)；中間的空白可有可無。"""
    v = v.replace(" ", "")
    body = re.escape(v[0])
    for a, b in zip(v, v[1:]):
        body += ("" if a.isdigit() and b.isdigit() else r"\s*") + re.escape(b)
    pre = post = ""
    if v[0] in "0123456789":
        pre = r"(?<![0-9])(?<![0-9][.,])"
    elif v[0] in _CN_NUM:
        pre = f"(?<![{_CN_NUM}0-9])"
    elif v[0].isascii() and v[0].isalpha():
        pre = "(?<![a-z])"
    if v[-1] in "0123456789":
        post = r"(?![0-9])(?![.,][0-9])"
    elif v[-1] in _CN_NUM:
        post = f"(?![{_CN_NUM}])"
    return re.compile(pre + body + post)


def fact_hits(text, facts, target):
    """{事實: 譯文裡有沒有}。比 scoring.fact_hits 嚴：那裡「200」在「2000」裡也算，量辨識夠用，量翻錯數字不行。"""
    hays = _forms(text, target)
    if target == "zh":
        hays = [re.sub(r"(?:週|星期|禮拜)(?=[三3]樓)", "週、", h) for h in hays]        # 「上週三樓產線」不是週三
    return {k: any(_needle_re(n).search(h) for v in vs for n in _forms(v, target) for h in hays) for k, vs in facts.items()}


# ---------- 保留原文

def _text(seg, key):
    v = seg.get(key)
    if v is not None and not isinstance(v, str):
        raise ValueError(f"segments 的 {key} 不是字串")
    return v or ""


def _copied(seg):
    """原文本來就是目標語言，產品照抄 (不是沒翻成)。"""
    return seg.get("kept") in (None, "whisper_en_only") and _same(seg) and tt.in_target_language(_text(seg, "src"), seg.get("target") or "")


def _same(seg):
    src, out = _text(seg, "src"), _text(seg, "out")
    a, b = scoring.norm(src).lower(), scoring.norm(out).lower()      # 不看標點、空白、簡繁
    return a == b if a or b else src.strip() == out.strip()


def kept_reason(seg):
    """這段算不算保留原文：kept:<產品記的原因>／same (譯文＝原文)／residue (產品的 untranslated_left：夾原文)；不算回傳空字串。"""
    out, target = _text(seg, "out"), seg.get("target") or ""
    if not out.strip() or _copied(seg):
        return ""
    if seg.get("kept"):
        return f"kept:{seg['kept']}"
    if _same(seg):
        latin = len(re.findall("[A-Za-z]", out))
        only_latin = latin == sum(c.isalpha() for c in out)
        return "" if target == "zh" and only_latin and not tt.untranslated_left(out, target) else "same"    # IBM、AfD
    return "residue" if target in REFS and tt.untranslated_left(out, target) else ""


# ---------- 整份

def chrf_form(text, target):
    """chrF 前的數字寫法統一：中文國字數字 → 阿拉伯數字 (scoring._cn_digits，兩邊做同一步)；英文、沒裝 cn2an 照原樣。"""
    if target != "zh" or scoring.cn2an is None:
        return text
    return scoring._cn_digits(text)


def chrf(hyp, ref):
    """chrF (0～100)；sacrebleu 沒裝回傳 None。"""
    try:
        from sacrebleu.metrics import CHRF
    except ImportError:
        return None
    return round(CHRF().corpus_score([hyp], [[ref]]).score, 2)


def _load_ref(target, fixture):
    path = fixture or (os.path.join(HERE, "fixtures", REFS[target] + ".json") if target in REFS else None)
    if path is None:
        return None, None
    with open(path, encoding="utf-8") as f:
        return os.path.splitext(os.path.basename(path))[0], json.load(f)


def score(d, fixture=None):
    """一份 live_tr (dict) → 分數 dict。沒有翻過的段時 empty=True。格式不對丟 ValueError。"""
    if not isinstance(d, dict):
        raise ValueError("不是 JSON 物件")
    segs = d.get("segments") or []
    if not isinstance(segs, list) or not all(isinstance(s, dict) for s in segs):
        raise ValueError("segments 不是物件的清單")
    if d.get("live_tr_engine") == "whisper":          # Whisper 只翻英文；沒翻成的段 target 記成 zh
        segs = [{**s, "target": "en"} if s.get("target") else s for s in segs]
    done = [(i, s) for i, s in enumerate(segs) if _text(s, "out").strip()]
    for s in segs:
        _text(s, "src")                               # 檢查格式
    r = {"segments": len(segs), "done": len(done), "empty": not done, "lat_p50": d.get("live_tr_lat_p50"), "lat_p90": d.get("live_tr_lat_p90"),
         "target": None, "mixed": None, "ref": None, "chrf": None, "fact_rate": None, "facts_missing": [], "facts_total": 0, "len_ratio": None,
         "kept": 0, "copied": 0, "kept_ratio": None, "kept_list": [], "other_script": []}
    if not done:
        return r
    targets = Counter(s.get("target") or "?" for _, s in done)
    target = r["target"] = targets.most_common(1)[0][0]
    r["mixed"] = dict(targets) if len(targets) > 1 else None
    for i, s in done:
        why = kept_reason(s)
        if why:
            r["kept_list"].append((i, why, len(_text(s, "src")), len(_text(s, "out")), _text(s, "src"), _text(s, "out")))
        elif _copied(s):
            r["copied"] += 1
        elif s.get("target") == "en" and tt._OTHER_SCRIPT_RE.search(_text(s, "out")):
            r["other_script"].append(i)      # 產品的判斷只看漢字：夾韓文、假名、阿拉伯文的英文譯文漏掉，另外列，不算進比例
    r["kept"] = len(r["kept_list"])
    r["kept_ratio"] = round(r["kept"] / len(done), 4)
    r["ref"], fx = _load_ref(target, fixture)
    if fx:
        sep = "" if target == "zh" else " "
        hyp, ref = sep.join(_text(s, "out").strip() for _, s in done), sep.join(t for _, t in fx["lines"])
        facts = fx.get("facts") or {}
        hits = fact_hits(hyp, facts, target)
        r.update(chrf=chrf(chrf_form(hyp, target), chrf_form(ref, target)), len_ratio=round(len(hyp) / max(1, len(ref)), 2), facts_total=len(hits),
                 fact_rate=scoring.recall(hits) if hits else None, facts_missing=[k for k, v in hits.items() if not v])
    return r


def find(paths):
    """[(檔名, 路徑)]。資料夾遞迴找 *.live_tr.json。"""
    out = []
    for p in paths:
        if os.path.isdir(p):
            for root, dirs, files in os.walk(p):
                dirs.sort()
                out += [(os.path.relpath(os.path.join(root, n), p).replace(os.sep, "/"), os.path.join(root, n))
                        for n in sorted(files) if n.endswith(".live_tr.json")]
        else:
            out.append((os.path.basename(p), p))
    return out


def _report(path):
    """資料夾裡的報告 json；讀不了或不是物件當作沒有。"""
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def _stem(v, ext):
    """路徑 (POSIX 或 Windows) → 檔名去掉副檔名；不是 fixtures 裡的測試會議 (meeting_*) 回傳 None。"""
    name = re.split(r"[/\\]", v)[-1] if isinstance(v, str) else ""
    if not re.fullmatch(r"meeting_\w+" + re.escape(ext), name):
        return None
    return name[:-len(ext)] if os.path.isfile(os.path.join(HERE, "fixtures", name[:-len(ext)] + ".json")) else None


def meeting_of(path):
    """這份 live_tr 是哪一份 fixture 的會議 (例：meeting_ja_short)；不知道回傳 None。
    檔名是 <job>.live_tr.json，用 job 對同一個資料夾裡的報告 (e2e.py 複製 live_tr 的地方)：
    1. suite.json (run_suite.py)：cases[].result.job 相同的那個案例的 fixture。
    2. e2e_*.json (e2e.py)：沒有記 fixture。檔案直送看 route.record 的 wav 檔名；不然看 label (run_suite 的 label 就是 fixture 名稱)，
       而且 minutes 要和那份 fixture 相同 (手動跑的 label 是自己取的)。"""
    folder, job = os.path.dirname(os.path.abspath(path)), os.path.basename(path)[:-len(".live_tr.json")]
    cases = _report(os.path.join(folder, "suite.json")).get("cases")
    for c in cases if isinstance(cases, list) else []:
        if isinstance(c, dict) and isinstance(c.get("result"), dict) and c["result"].get("job") == job:
            name = _stem(c.get("fixture"), ".json")
            if name:
                return name
    for n in sorted(os.listdir(folder)):
        if not (n.startswith("e2e_") and n.endswith(".json")):
            continue
        d = _report(os.path.join(folder, n))
        if d.get("job") != job:
            continue
        record = (d.get("route") or {}).get("record") if isinstance(d.get("route"), dict) else None
        name = _stem(record, ".wav") if isinstance(record, str) and record.startswith("file:") else None
        if name:
            return name
        name = _stem(f"meeting_{d.get('label')}.json", ".json")
        if name and d.get("minutes") == _report(os.path.join(HERE, "fixtures", name + ".json")).get("minutes"):
            return name
    return None


def score_file(path, fixture=None):
    """score() 加上「是不是 short 那場會議」：知道是別場會議時不給 chrF、事實保住率。有 fixture 時以它為準。"""
    r = score(_read(path), fixture)
    r["meeting"] = None if fixture or not path.endswith(".live_tr.json") else meeting_of(path)
    r["not_short"] = r["meeting"] is not None and r["meeting"] not in SHORT_MEETINGS
    if r["not_short"]:
        r.update(ref=None, chrf=None, fact_rate=None, facts_missing=[], facts_total=0, len_ratio=None)
    return r


def _read(path):
    with open(path, encoding="utf-8-sig") as f:
        s = f.read()
    return json.loads(s) if s.strip() else {}


def _pct(v):
    return "n/a" if v is None else f"{v:.1%}"


def _val(v):
    return "n/a" if v is None else f"{v:g}"


def main(argv=None):
    ap = argparse.ArgumentParser(description="即時翻譯的評分：chrF、事實保住率、保留原文比例 (分開列)")
    ap.add_argument("paths", nargs="+", help="*.live_tr.json 或資料夾")
    ap.add_argument("--fixture", default=None, help="參考 fixture (預設依目標語言選 meeting_en_short／meeting_zh_short)")
    ap.add_argument("--scan", action="store_true", help=f"另列每份算成「保留原文」的前 {SCAN_SHOW} 段 (編號、長度)")
    ap.add_argument("--show-text", action="store_true", help="--scan 時連內容一起印 (真實會議的內容會出現在畫面上)")
    ap.add_argument("--json", default=None, help="另存結果 (不含段落內容)")
    a = ap.parse_args(argv)
    for st in (sys.stdout, sys.stderr):          # Windows 的 cp950 印不出外語
        if hasattr(st, "reconfigure"):
            st.reconfigure(encoding="utf-8")
    files, rows, bad = find(a.paths), [], 0
    if not files:
        print("沒有找到 *.live_tr.json", file=sys.stderr)
        return 1
    for name, p in files:
        try:
            rows.append((name, score_file(p, a.fixture)))
        except (OSError, ValueError, KeyError) as e:
            bad += 1
            print(f"讀不了 {name}：{type(e).__name__}: {e}", file=sys.stderr)
    print("| 檔案 | 目標 | 段數 (翻過／全部) | chrF | 事實保住率 | 保留原文 | 照抄 (原文已是目標語言) | 長度比 | 延遲 p50／p90 (s) |")
    print("|---|---|---|---|---|---|---|---|---|")
    for name, r in rows:
        if r["empty"]:
            print(f"| {name} | 空檔 | 0／{r['segments']} | n/a | n/a | n/a | n/a | n/a | {_val(r['lat_p50'])}／{_val(r['lat_p90'])} |")
            continue
        fact = f"{_pct(r['fact_rate'])} ({r['facts_total'] - len(r['facts_missing'])}/{r['facts_total']})" if r["fact_rate"] is not None else "n/a"
        print(f"| {name} | {r['target']} | {r['done']}／{r['segments']} | {_val(r['chrf'])} | {fact} | {_pct(r['kept_ratio'])} ({r['kept']}/{r['done']}) | "
              f"{r['copied']} | {_val(r['len_ratio'])} | {_val(r['lat_p50'])}／{_val(r['lat_p90'])} |")
    scored = [r for _, r in rows if r["ref"]]
    if scored and all(r["chrf"] is None for r in scored):
        print(f"\n{NO_SACREBLEU}")
    for name, r in rows:
        if r["empty"]:
            continue
        notes = []
        if r["not_short"]:
            notes.append(f"不是 short 那場會議（fixture={r['meeting']}），只算保留原文和延遲")
        elif r["ref"] is None:
            notes.append(f"目標語言 {r['target']} 沒有參考稿，只算保留原文和延遲")
        if r["mixed"]:
            notes.append(f"目標語言混雜 {r['mixed']}，用最多的 {r['target']} 選參考稿")
        if r["len_ratio"] is not None and not 0.5 <= r["len_ratio"] <= 2:
            notes.append(f"譯文長度是參考稿的 {r['len_ratio']:g} 倍，可能不是同一場會議 (或沒翻完)：chrF、事實保住率不能用")
        if r["fact_rate"] is not None and r["fact_rate"] < LOW_FACT_RATE and not a.fixture:
            notes.append(f"事實保住率 {r['fact_rate']:.1%}，低於 {LOW_FACT_RATE:.0%}，可能不是同一場會議：chrF、事實保住率不能用")
        if r["done"] < r["segments"]:
            notes.append(f"有 {r['segments'] - r['done']} 段沒有譯文")
        if r["facts_missing"]:
            notes.append("沒找到的事實：" + "、".join(r["facts_missing"]))
        if r["other_script"]:
            notes.append(f"英文譯文裡有韓文／假名／阿拉伯文等文字 {len(r['other_script'])} 段，沒有算進保留原文：段 {'、'.join(str(i) for i in r['other_script'][:SCAN_SHOW])}")
        for n in notes:
            print(f"- {name}：{n}")
        if a.scan and r["kept_list"]:
            print(f"- {name}：算成保留原文 {r['kept']} 段 (段號從 0 起)：{dict(Counter(w for _, w, *_ in r['kept_list']))}")
            for i, why, ls, lo, src, out in r["kept_list"][:SCAN_SHOW]:
                print(f"  - 段 {i} {why}：原文 {ls} 字、譯文 {lo} 字" + (f"：「{src}」→「{out}」" if a.show_text else ""))
            if r["kept"] > SCAN_SHOW:
                print(f"  - 另有 {r['kept'] - SCAN_SHOW} 段")
    if a.json:
        with open(a.json, "w", encoding="utf-8", newline="\n") as f:
            json.dump([{"file": n, **r, "kept_list": [x[:4] for x in r["kept_list"]]} for n, r in rows], f, ensure_ascii=False, indent=1)
            f.write("\n")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
