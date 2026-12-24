#!/usr/bin/env python3
"""即時翻譯的評分 (P166)：讀 *.live_tr.json (LiveTranslator.dump())，算三個分數，分開列、不合成一個。只讀檔，不叫模型。

1. chrF：整份譯文接起來，對整份參考稿 (要 sacrebleu；沒裝就跳過)。中文兩邊先把國字數字轉成阿拉伯數字 (參考稿寫「三十個」、
   產品的提示詞要譯文寫「30個」，不轉的話翻對也扣分；12-11 PC 決定，同 cer_num 的做法)。
2. 事實保住率：參考 fixture 的 facts 在譯文裡找得到的比例。數字要整串對上 (「2000」不算有「200」)；只看有沒有出現，不看在哪一句。
3. 保留原文比例：翻過的段裡，沒翻成 (kept)、譯文和原文相同、或夾著原文的比例。夾原文沿用產品的 transcript_translate.untranslated_left；
   原文本來就是目標語言的照抄不算 (產品的 in_target_language)，另外列出段數。
   v2 (P171，kept_v2／kept_ratio_v2／kept_list_v2，表格最後一欄)：英文譯文再加夾韓文／假名／阿拉伯文 (other_script)、
   夾法／西／馬來文 (residue_latin，功能詞判斷)。舊欄位照舊。
4. 數字漏網 (P179，num_leak／num_leak_ratio／num_leak_list，表格最後一欄)：產品的原則是數值對不上就保留原文 (numbers_ok)，但守門之後還有 postfix 等後處理，
   最後輸出的譯文仍可能和原文數字對不上；這項把這種段數出來。
   檢查範圍 (分母)：有翻出來 (out 非空)、產品沒有記 kept (任何原因)、譯文不等於原文 (_same；含照抄、舊檔沒記 kept 的保留原文) 的段。
   判斷：產品實際的守門 tt._numbers_ok_for(原文, 最後的譯文, 段的 target)＝False 就算漏網 (先 prepare_source，外語原文走 _foreign_check＋譯文整串讀法)；
   取不到時退回 numbers_ok(原文, 譯文)，stderr 說明一次。這項量的是「後處理把守門會擋的段放出去」。
   注意守門只看原文的數譯文有沒有 (單向)：譯文純多一個數字不算 (產品另有 invented_in_translation)。
另印延遲 p50／p90 (秒)。參考稿依目標語言選 fixtures/meeting_<en|zh>_short.json (同一場會議)；其他目標語言沒有參考稿，只算 3 和延遲。
同一個資料夾的 suite.json／e2e_*.json 看得出是別場會議時，也只算 3 和延遲 (meeting_of)；看不出來而事實保住率 < 20% 時印警告。

用法 (要能 import code_dispatcher，Pi 上用 app 的 venv)：
  python3 tools/e2e/translate_score.py <*.live_tr.json 或資料夾…> [--fixture 參考.json] [--json 輸出.json]
  python3 tools/e2e/translate_score.py <資料夾> --scan          # 另列每份算成「保留原文」的前 5 段 (只印編號、長度)；加 --show-text 印內容
  python3 tools/e2e/translate_score.py <資料夾> --scan-v2       # 只列保留原文 v2 新算進去的段 (P171)；加 --show-text 印譯文片段
  python3 tools/e2e/translate_score.py <資料夾> --scan-num      # 列每份的數字漏網段 (編號、原文和譯文各自抽到的數字；前 5 段)；加 --show-text 另印原文、譯文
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
import fixture_lookup  # noqa: E402
import scoring  # noqa: E402
import transcript_translate as tt  # noqa: E402

REFS = {"en": "meeting_en_short", "zh": "meeting_zh_short"}
NO_SACREBLEU = "sacrebleu 沒裝，chrF 跳過"
SCAN_SHOW = 5
SCAN_V2_WINDOW = 30      # --scan-v2 --show-text：證據前後各印幾個字
V2_ONLY = ("residue_latin", "other_script")   # v2 才算的原因
SHORT_MEETINGS = tuple(f"meeting_{x}_short" for x in "en ja es fr pt it de ar ms ko yue zh".split())      # 同一場會議的各語言版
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


# ---------- 保留原文 v2 (P171)：英文譯文夾拉丁字母的原文 (法／西／馬來文)、夾韓文／假名／阿拉伯文
#
# 產品的 untranslated_left 翻英文時只看漢字。v2 另外加兩種，只看目標語言是英文的段 (翻中文的段 v2＝舊值：產品本來就判斷拉丁字母殘留)：
#   other_script：英文譯文裡有 tt._OTHER_SCRIPT_RE 的字 (泰、假名、韓、俄、阿拉伯)，和 P166 列 other_script 的條件相同。
#   residue_latin：英文譯文裡某一種語言的功能詞夠多 (residue_latin())。
# 功能詞表用 PC 給的起點，沒有增減。不共用產品的 _FOREIGN_FUNCTION_WORDS：那張表西法德印尼混成一張、收了 de／y／se／lo／al／et／du／ce／au，
# 用途是「原文是不是英文」(看不出來就送翻)；這裡是「英文譯文裡夾原文」(寧可漏、不誤抓)，所以每種語言分開數，de (de facto) 這種英文也用的不收。
# 帶附加符號的字母 (é ñ ç…) 完全不當證據：英文本來就有 café、résumé、naïve、façade、El Niño。
RESIDUE_LATIN_WORDS = {
    "fr": frozenset("le la les des est une que qui dans pour pas".split()),
    "es": frozenset("el los las del que una por para con es".split()),
    "ms": frozenset("yang dan di ini itu untuk dengan tidak".split()),
}
# 門檻 (合成資料試出來的；試過的值、抓到幾段、誤抓幾段見 P171 報告「門檻試驗」)：
#   RESIDUE_MIN_WORDS：拉丁字母的詞少於 4 個的段不判 (「Thanks, Mr. Yang.」「Merci pour tout.」：短句看不出來，寧可漏)。
#   RESIDUE_MIN_HITS：同一種語言至少 2 個功能詞 (同一個詞出現兩次算 2)。1 個就算的話 a la carte、faux pas、pour、con 都會誤抓。
#   RESIDUE_RUN：而且連續 2 個功能詞 (「dans le」「con el」「itu yang」：英文裡幾乎不會出現)，
#   RESIDUE_RATIO：或功能詞占全段拉丁字母詞的 15% 以上。
#   大寫開頭、又不在句首的詞當專有名詞，不算功能詞 (Mr. Yang、Dan、Di Maria、Los Angeles、Las Vegas、El Niño、Les Paul；全大寫的 EST 也是)。
#   試驗 (tests/test_translate_score_p171.py 的正例 28 段含已知漏抓 4 段、反例 25 段；repo 英文 fixture 1950 段)：
#     比例 0.10／0.15／0.20／0.25／0.30／不用 → 正例抓到 24／24／23／19／17／15，反例、fixture 都誤抓 0；
#     最少 1 個功能詞 → 正例一樣 24，tests 裡的字串多命中 23 段；最少 3 個 → 正例只剩 15；不做專有名詞過濾 → 反例誤抓 2 (Mr. Yang and Dan…)。
#     0.15～0.18 之間正例、反例都分不出來；0.15 會抓「a la carte…faux pas」這種 13 詞以內兩個外來詞的句子 (已知誤抓)。
RESIDUE_MIN_WORDS = 4
RESIDUE_MIN_HITS = 2
RESIDUE_RUN = 2
RESIDUE_RATIO = 0.15
# P171b (mac dr 抽查)：敬稱縮寫的句點不是句尾，後面的人名照樣當專有名詞 (Mr. Yang、Dr. Di、Sra. Las Heras、M. Le Maire)。
# 英、西、法、馬來文的敬稱；Dato' 的撇號本來就不是句尾，列進來是為了表完整。
HONORIFICS = frozenset("mr ms mrs mx dr prof st jr sr sra srta m mme mlle dato datuk".split())
# 英文的小寫縮寫，和功能詞同形：「the est. cost」(estimated)、「para. 3」(paragraph)。只收這張表：一般的「小寫詞＋句點＋小寫詞」
# 在沒有大寫的辨識稿裡是真的句尾 (「Il n'existe pas. c'est impossible.」)。
EN_ABBREVS = frozenset(("est", "para"))
# P171b：證據要對得上原文 (RESIDUE_SRC_RULE，有給 src 時才用；試驗見 P171 報告「P171b」)：
#   "script"：原文有漢字、假名、韓文 (或泰、俄、阿拉伯文：tt._CJK_RE／tt._OTHER_SCRIPT_RE) 就不判 (乙)。
#   "match"：只數原文裡也有的功能詞，逐詞、不分大小寫 (甲)：夾原文的詞是從原文抄過來的，一定對得上。
#   "both" (預設)：兩條都用。乙擋住中文原文裡夾的英文人名 (「謝謝 Dan」的 dan 會讓甲對上)；甲擋住拉丁字母原文裡沒有的詞。
RESIDUE_SRC_RULE = "both"
_LATIN_WORD_RE = re.compile(r"[A-Za-zÀ-ÖØ-öø-ɏ]+")
_SENT_END_CHARS = ".!?:;…。！？"
_OPENERS = " \t\r\n\"'“”‘’()（）「」『』[]-–—"


def _latin_words(text):
    """[(小寫的詞, 能不能當功能詞, 位置)]：「l'an」「c'est」拆成兩個詞。不能當功能詞的：
    大寫開頭、又不在句首的詞 (專有名詞)；敬稱縮寫後面的詞 (Mr. Yang)；大寫開頭、後面緊接冒號的詞 (說話人標記「Yang:」)；
    EN_ABBREVS 裡的小寫縮寫 (「the est. cost」：後面接句點再接小寫或數字)。"""
    out = []
    for m in _LATIN_WORD_RE.finditer(text):
        w = m.group()
        before = text[:m.start()].rstrip(_OPENERS)
        at_start = not before or before[-1] in _SENT_END_CHARS
        if at_start and before.endswith("."):
            prev = _LATIN_WORD_RE.findall(before[-12:])
            at_start = not (prev and before[:-1].endswith(prev[-1]) and prev[-1].lower() in HONORIFICS)
        after = text[m.end():]
        ok = at_start or not w[0].isupper()
        if w[0].isupper() and after.lstrip(" ").startswith((":", "：")):
            ok = False
        elif w in EN_ABBREVS and re.match(r"\.\s*[a-z0-9]", after):
            ok = False
        out.append((w.lower(), ok, m.start()))
    return out


def _source_words(src):
    """原文給的證據範圍：None＝不看原文 (P171 的條件)；空集合＝不判。"""
    if src is None or RESIDUE_SRC_RULE == "none":
        return None
    if RESIDUE_SRC_RULE in ("script", "both") and (tt._CJK_RE.search(src) or tt._OTHER_SCRIPT_RE.search(src)):
        return frozenset()
    if RESIDUE_SRC_RULE in ("match", "both"):
        return frozenset(w.lower() for w in _LATIN_WORD_RE.findall(src))
    return None


def residue_latin(text, src=None):
    """英文譯文裡夾著法／西／馬來文的原文：回傳 {"lang", "hits", "run", "words"} (功能詞最多的那種語言)；沒有回傳 None。
    hits＝功能詞個數、run＝最長連續幾個功能詞、words＝拉丁字母的詞數。門檻見上面。
    src＝這段的原文 (評分時一定給)：見 RESIDUE_SRC_RULE。不給 (None) 時只看譯文 (P171 的條件)。"""
    words = _latin_words(text or "")
    allowed = _source_words(src)
    if len(words) < RESIDUE_MIN_WORDS or allowed == frozenset():
        return None
    best = None
    for lang, table in RESIDUE_LATIN_WORDS.items():
        hits = run = cur = 0
        for w, ok, _ in words:
            cur = cur + 1 if ok and w in table and (allowed is None or w in allowed) else 0
            hits += cur > 0
            run = max(run, cur)
        if hits >= RESIDUE_MIN_HITS and (run >= RESIDUE_RUN or hits >= RESIDUE_RATIO * len(words)):
            if best is None or (hits, run) > (best["hits"], best["run"]):
                best = {"lang": lang, "hits": hits, "run": run, "words": len(words)}
    return best


def kept_reason_v2(seg):
    """v2 的原因：舊的 (kept_reason) 有就用舊的；沒有時，英文譯文再看 other_script、residue_latin (同一段只算一次)。照抄的段不算。"""
    why = kept_reason(seg)
    out = _text(seg, "out")
    if why or seg.get("target") != "en" or not out.strip() or _copied(seg):
        return why
    if tt._OTHER_SCRIPT_RE.search(out):
        return "other_script"
    return "residue_latin" if residue_latin(out, _text(seg, "src")) else ""


# ---------- 數字漏網 (P179)

def _num_str(v):
    """數值寫成字串：整數印 22 (不印 22.0、1e+06)，小數印 2.5。"""
    return str(int(v)) if float(v).is_integer() else format(v, "f").rstrip("0").rstrip(".")


def _out_numbers(seg):
    """譯文裡的數值 (排序、去重)：number_values(words=True)；英文譯文再加 en_compound_numbers。"""
    out = _text(seg, "out")
    vals = set(tt.number_values(out, words=True))
    if seg.get("target") == "en":
        vals |= set(tt.en_compound_numbers(out))
    return sorted(vals)


_FALLBACK_NOTED = False


def num_leaked(seg):
    """這段的數字漏網了嗎：產品實際的守門 tt._numbers_ok_for(原文, 最後譯文, 段的 target)＝False (它會先 prepare_source，外語原文走 _foreign_check)。
    en_compound_numbers 不另外處理，產品怎麼判就怎麼算。取不到 _numbers_ok_for 時退回 tt.numbers_ok(原文, 譯文)，stderr 說明一次。"""
    global _FALLBACK_NOTED
    src, out, target = _text(seg, "src"), _text(seg, "out"), seg.get("target") or ""
    fn = getattr(tt, "_numbers_ok_for", None)
    if fn is None:
        if not _FALLBACK_NOTED:
            _FALLBACK_NOTED = True
            print("[translate_score] 找不到 transcript_translate._numbers_ok_for，數字漏網改用 numbers_ok(原文, 譯文) (不含 prepare_source、外語原文處理)", file=sys.stderr)
        return not tt.numbers_ok(src, out)
    return not fn(src, out, target)


def num_checked(seg):
    """要不要檢查：有翻出來、產品沒記 kept (任何原因)、譯文不等於原文。
    P179b (12-13 PC 收件)：舊的 *.live_tr.json (11 月) 保留原文的段沒有 kept 欄位、只有 out＝src，原本會被算成漏網
    (.cc_scratch/ltr 77 份 173 段裡大半是這種)；譯文＝原文 (_same，含照抄) 就是顯示原文，不檢查。"""
    return bool(_text(seg, "out").strip()) and not seg.get("kept") and not _same(seg)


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
         "kept": 0, "copied": 0, "kept_ratio": None, "kept_list": [], "other_script": [],
         "kept_v2": 0, "kept_ratio_v2": None, "kept_list_v2": [],
         "num_leak": 0, "num_checked": 0, "num_leak_ratio": None, "num_leak_list": []}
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
        why2 = kept_reason_v2(s)
        if why2:
            r["kept_list_v2"].append((i, why2, len(_text(s, "src")), len(_text(s, "out")), _text(s, "src"), _text(s, "out")))
    for i, s in done:
        if num_checked(s):
            r["num_checked"] += 1
            if num_leaked(s):
                r["num_leak_list"].append((i, tt.number_values(_text(s, "src")), _out_numbers(s), _text(s, "src"), _text(s, "out")))
    r["num_leak"] = len(r["num_leak_list"])
    r["num_leak_ratio"] = round(r["num_leak"] / r["num_checked"], 4) if r["num_checked"] else None
    r["kept"] = len(r["kept_list"])
    r["kept_ratio"] = round(r["kept"] / len(done), 4)
    r["kept_v2"] = len(r["kept_list_v2"])
    r["kept_ratio_v2"] = round(r["kept_v2"] / len(done), 4)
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


_report = fixture_lookup.read_report


def _meeting_fixture(name):
    """repo 的 fixtures 裡的測試會議 (meeting_*)；不是回傳 None。"""
    if not re.fullmatch(r"meeting_\w+", name):
        return None
    return _report(os.path.join(HERE, "fixtures", name + ".json")) or None


def meeting_info(path):
    """這份 live_tr 是哪一份 fixture 的會議：(名稱, 提示)，例：("meeting_ja_short", "")；不知道是 (None, "")。
    檔名是 <job>.live_tr.json，用 job 對同一個資料夾裡的報告 (e2e.py 複製 live_tr 的地方)；找法見 fixture_lookup.py。"""
    folder, job = os.path.dirname(os.path.abspath(path)), os.path.basename(path)[:-len(".live_tr.json")]
    reports = [_report(os.path.join(folder, n)) for n in sorted(os.listdir(folder)) if n.startswith("e2e_") and n.endswith(".json")]
    return fixture_lookup.lookup(folder, job, [d for d in reports if d.get("job") == job], _meeting_fixture, wav=True)


def meeting_of(path):
    return meeting_info(path)[0]


def score_file(path, fixture=None):
    """score() 加上「是不是 short 那場會議」：知道是別場會議時不給 chrF、事實保住率。有 fixture 時以它為準。"""
    r = score(_read(path), fixture)
    r["meeting"], r["meeting_note"] = (None, "") if fixture or not path.endswith(".live_tr.json") else meeting_info(path)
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


def _first_evidence(why, out, src=None):
    """--show-text 的視窗中心：other_script 是第一個那種字；residue_latin 是第一個功能詞。"""
    if why == "other_script":
        m = tt._OTHER_SCRIPT_RE.search(out)
        return m.start() if m else 0
    hit = residue_latin(out, src)
    table = RESIDUE_LATIN_WORDS[hit["lang"]] if hit else ()
    allowed = _source_words(src)
    return next((pos for w, ok, pos in _latin_words(out) if ok and w in table and (allowed is None or w in allowed)), 0)


def _window(out, pos, width=SCAN_V2_WINDOW):
    a, b = max(0, pos - width), min(len(out), pos + width)
    return ("…" if a else "") + out[a:b] + ("…" if b < len(out) else "")


def scan_v2(rows, show_text=False, out=None):
    """只列 v2 新算進去、舊算法沒算的段 (residue_latin／other_script)。回傳新算進去的段數。"""
    out = out or sys.stdout
    total, by = 0, Counter()
    for name, r in rows:
        for i, why, ls, lo, src, text in r["kept_list_v2"]:
            if why not in V2_ONLY:
                continue
            total += 1
            by[why] += 1
            line = f"- {name} 段 {i} {why}：原文 {ls} 字、譯文 {lo} 字"
            if why == "residue_latin":
                h = residue_latin(text, src)
                line += f"；{h['lang']} 功能詞 {h['hits']} 個、最長連續 {h['run']} 個 (拉丁字母詞 {h['words']} 個)"
            if show_text:
                line += f"：「{_window(text, _first_evidence(why, text, src))}」"
            print(line, file=out)
    detail = "：" + "、".join(f"{w} {by[w]}" for w in V2_ONLY if by[w]) if total else ""
    print(f"\n{len(rows)} 份檔、v2 新算進去 {total} 段{detail}", file=out)
    return total


def main(argv=None):
    ap = argparse.ArgumentParser(description="即時翻譯的評分：chrF、事實保住率、保留原文比例 (分開列)")
    ap.add_argument("paths", nargs="+", help="*.live_tr.json 或資料夾")
    ap.add_argument("--fixture", default=None, help="參考 fixture (預設依目標語言選 meeting_en_short／meeting_zh_short)")
    ap.add_argument("--scan", action="store_true", help=f"另列每份算成「保留原文」的前 {SCAN_SHOW} 段 (編號、長度)")
    ap.add_argument("--show-text", action="store_true", help="--scan 時連內容一起印 (真實會議的內容會出現在畫面上)")
    ap.add_argument("--scan-v2", action="store_true", help="只列保留原文 v2 新算進去、舊算法沒算的段 (P171；不印總表)；加 --show-text 印譯文 (證據前後 30 字)")
    ap.add_argument("--scan-num", action="store_true", help=f"另列每份的數字漏網段 (前 {SCAN_SHOW} 段：編號、原文和譯文各自抽到的數字)；加 --show-text 另印原文、譯文")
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
    if a.scan_v2:
        scan_v2(rows, a.show_text)
        return 1 if bad else 0
    print("| 檔案 | 目標 | 段數 (翻過／全部) | chrF | 事實保住率 | 保留原文 | 照抄 (原文已是目標語言) | 長度比 | 延遲 p50／p90 (s) | 保留原文 v2 | 數字漏網 |")
    print("|---|---|---|---|---|---|---|---|---|---|---|")
    for name, r in rows:
        if r["empty"]:
            print(f"| {name} | 空檔 | 0／{r['segments']} | n/a | n/a | n/a | n/a | n/a | {_val(r['lat_p50'])}／{_val(r['lat_p90'])} | n/a | n/a |")
            continue
        fact = f"{_pct(r['fact_rate'])} ({r['facts_total'] - len(r['facts_missing'])}/{r['facts_total']})" if r["fact_rate"] is not None else "n/a"
        print(f"| {name} | {r['target']} | {r['done']}／{r['segments']} | {_val(r['chrf'])} | {fact} | {_pct(r['kept_ratio'])} ({r['kept']}/{r['done']}) | "
              f"{r['copied']} | {_val(r['len_ratio'])} | {_val(r['lat_p50'])}／{_val(r['lat_p90'])} | {_pct(r['kept_ratio_v2'])} ({r['kept_v2']}/{r['done']}) | "
              f"{_pct(r['num_leak_ratio'])} ({r['num_leak']}/{r['num_checked']}) |")
    scored = [r for _, r in rows if r["ref"]]
    if scored and all(r["chrf"] is None for r in scored):
        print(f"\n{NO_SACREBLEU}")
    for name, r in rows:
        if r["empty"]:
            continue
        notes = []
        if r["meeting_note"]:
            notes.append(r["meeting_note"])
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
        if a.scan_num and r["num_leak_list"]:
            print(f"- {name}：數字漏網 {r['num_leak']}/{r['num_checked']} 段 (段號從 0 起)")
            for i, sn, on, src, out in r["num_leak_list"][:SCAN_SHOW]:
                print(f"  - 段 {i}：原文數字 {[_num_str(v) for v in sn]}、譯文數字 {[_num_str(v) for v in on]}" + (f"：「{src}」→「{out}」" if a.show_text else ""))
            if r["num_leak"] > SCAN_SHOW:
                print(f"  - 另有 {r['num_leak'] - SCAN_SHOW} 段")
        if a.scan and r["kept_list"]:
            print(f"- {name}：算成保留原文 {r['kept']} 段 (段號從 0 起)：{dict(Counter(w for _, w, *_ in r['kept_list']))}")
            for i, why, ls, lo, src, out in r["kept_list"][:SCAN_SHOW]:
                print(f"  - 段 {i} {why}：原文 {ls} 字、譯文 {lo} 字" + (f"：「{src}」→「{out}」" if a.show_text else ""))
            if r["kept"] > SCAN_SHOW:
                print(f"  - 另有 {r['kept'] - SCAN_SHOW} 段")
    if a.json:
        with open(a.json, "w", encoding="utf-8", newline="\n") as f:
            json.dump([{"file": n, **r, "kept_list": [x[:4] for x in r["kept_list"]], "kept_list_v2": [x[:4] for x in r["kept_list_v2"]],
                        "num_leak_list": [x[0] for x in r["num_leak_list"]]} for n, r in rows], f, ensure_ascii=False, indent=1)
            f.write("\n")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
