"""LocalNote e2e 評分函式 (純函式，無硬體相依，可在 CI 離線測試)。"""
import re
import unicodedata
from decimal import Decimal
import logging
_log = logging.getLogger(__name__)

try:
    import opencc
    _CC = opencc.OpenCC("s2twp")
except Exception:  # CI 環境可能沒有 OpenCC
    _CC = None

try:
    import cn2an       # 中文數字 → 阿拉伯數字（cer_num 用；沒裝就不算 cer_num）
except ImportError:
    cn2an = None

PLACEHOLDERS = ("（核心重點", "若無具體待辦", "只寫真正定案", "不要重複規則", "每點 40 字以內", "依議題分點",
                "模型輸出長度不足", "the model ran out of output length")   # ensure_sections() 的截斷標記也算失敗
SECTIONS = ("## 摘要", "## 待辦", "## 決議")
SECTIONS_EN = ("## Summary", "## Action Items", "## Decisions")   # 英文會議的紀要 (2026-11-03 起跟著逐字稿語言)


def to_tw(text: str) -> str:
    if _CC and text:
        try:
            return _CC.convert(text)
        except Exception as _exc:
            _log.debug("scoring.py:27 略過：%s", _exc)
    return text or ""


# 阿拉伯文評分前的標準化 (阿拉伯文 ASR 評分的慣例，12-02 ar_short)：alef 的 hamza 寫法 (أ إ آ ٱ) 都算 ا、ى 算 ي，
# 東阿拉伯數字算阿拉伯數字；母音符號 (tashkeel) 本來就因 unicodedata 類別 M 不計。只影響阿拉伯字母，其他語言不變。
_AR_NORM = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ى": "ي",
                          **{chr(0x0660 + i): str(i) for i in range(10)}})


def norm(text: str) -> str:
    """CER 用：轉台灣繁體，只留文字與數字 (阿拉伯文另做 _AR_NORM)。"""
    return "".join(c for c in to_tw(text).translate(_AR_NORM) if unicodedata.category(c)[0] in ("L", "N"))


def _fact_norm(text: str) -> str:
    t = to_tw(text or "").translate(_AR_NORM).lower()     # 英文事實不分大小寫；中文不受影響
    return t.replace(" ", "").replace("　", "").replace("臺", "台").replace("％", "%").replace("，", ",")


def levenshtein(a: str, b: str) -> int:
    try:
        from rapidfuzz.distance import Levenshtein
        return Levenshtein.distance(a, b)
    except Exception as _exc:
        _log.debug("scoring.py:46 略過：%s", _exc)
    if len(a) < len(b):
        a, b = b, a
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def cer(ref: str, hyp: str) -> float:
    r, h = norm(ref), norm(hyp)
    return round(levenshtein(r, h) / max(1, len(r)), 4)


_WAN_RE = re.compile(r"(\d+(?:\.\d+)?)([万亿])")
_NUM_T2S = str.maketrans("萬億兩點", "万亿两点")     # cn2an 只認簡體數字字；其他字不影響


def _wan_to_digits(m: "re.Match") -> str:
    v = Decimal(m.group(1)) * (10 ** 4 if m.group(2) == "万" else 10 ** 8)
    return str(int(v)) if v == v.to_integral_value() else format(v, "f")


def _cn_digits(s: str) -> str:
    try:
        return cn2an.transform(s, "cn2an")
    except ValueError:            # cn2an 只在少數怪輸入丟 ValueError：照原文比
        return s


_EN_ONES = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
            "seventeen eighteen nineteen").split()
_EN_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}
_EN_ORD_ONES = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "seventh": 7, "eighth": 8, "ninth": 9}
# 12-10：Qwen3-ASR 英文把日期寫成序數字 (fifteenth、twenty-eighth)，原本只認到 tenth → 「15th／fifteenth」「28／twenty-eighth」被當成錯字
_EN_ORD = dict(_EN_ORD_ONES, tenth=10, eleventh=11, twelfth=12, thirteenth=13, fourteenth=14, fifteenth=15, sixteenth=16,
               seventeenth=17, eighteenth=18, nineteenth=19, twentieth=20, thirtieth=30, fortieth=40, fiftieth=50,
               sixtieth=60, seventieth=70, eightieth=80, ninetieth=90)


def en_num_norm(text: str) -> str:
    """英文 wer_num 用 (12-04，同中文 num_norm 的用意)：數字寫法統一成阿拉伯數字再比——eight／8、15th／15、
    「92 percent」／「92%」、「800 thousand dollars」／「800,000」、twenty-two／22、fifteenth／twenty-eighth (12-10)。兩邊做同一套，只算寫法、不算對錯。
    .228 en_long Whisper-Medium：WER 5.65% 裡 36/41 個錯字是這種寫法差異，統一後 0.70%。
    不是 Whisper 論文的 EnglishTextNormalizer (拼法、縮寫不統一)；中文、其他語言的字不受影響。"""
    t = unicodedata.normalize("NFKC", text or "").lower()
    t = re.sub(r"(?<=\d),(?=\d{3}\b)", "", t)                      # 800,000 → 800000
    t = re.sub(r"(\d)\s*%", r"\1 percent", t)
    t = re.sub(r"\b(\d+)(?:st|nd|rd|th)\b", r"\1", t)              # 15th → 15
    t = re.sub(r"\b(" + "|".join(_EN_TENS) + r")[-\s](" + "|".join(_EN_ORD_ONES) + r")\b",
               lambda m: str(_EN_TENS[m.group(1)] + _EN_ORD_ONES[m.group(2)]), t)    # twenty-eighth → 28 (12-10)
    t = re.sub(r"\b(" + "|".join(_EN_TENS) + r")[-\s](" + "|".join(_EN_ONES[1:10]) + r")\b",
               lambda m: str(_EN_TENS[m.group(1)] + _EN_ONES.index(m.group(2))), t)   # twenty-two → 22
    t = re.sub(r"\b(" + "|".join(_EN_ONES + list(_EN_TENS) + list(_EN_ORD)) + r")\b",
               lambda m: str(_EN_ONES.index(m.group(1)) if m.group(1) in _EN_ONES else _EN_TENS.get(m.group(1)) or _EN_ORD[m.group(1)]), t)
    t = re.sub(r"\b(\d+)[-\s]hundred\b", lambda m: str(int(m.group(1)) * 100), t)
    t = re.sub(r"\b(\d+)[-\s]thousand\b", lambda m: str(int(m.group(1)) * 1000), t)
    t = re.sub(r"\b(\d+)[-\s]million\b", lambda m: str(int(m.group(1)) * 1000000), t)
    return re.sub(r"\b(\d+) dollars?\b", r"\1", t)



# 法文 wer_num 用 (P109，同 en_num_norm 的用意：只統一數字寫法，數字本身錯了照算)。
_FR_UNITS = {"zéro": 0, "zero": 0, "un": 1, "une": 1, "deux": 2, "trois": 3, "quatre": 4, "cinq": 5, "six": 6, "sept": 7,
             "huit": 8, "neuf": 9, "dix": 10, "onze": 11, "douze": 12, "treize": 13, "quatorze": 14, "quinze": 15, "seize": 16,
             "vingt": 20, "vingts": 20, "trente": 30, "quarante": 40, "cinquante": 50, "soixante": 60}
_FR_MULT = {"cent": 100, "cents": 100, "mille": 1000, "million": 10 ** 6, "millions": 10 ** 6, "milliard": 10 ** 9, "milliards": 10 ** 9}
_FR_NUM_WORD = r"(?:" + "|".join(sorted(list(_FR_UNITS) + list(_FR_MULT), key=len, reverse=True)) + r")"
_FR_NUM_RUN_RE = re.compile(rf"(?<![\w'’-]){_FR_NUM_WORD}(?:[\s-]+(?:et[\s-]+)?{_FR_NUM_WORD})*(?![\w-])")


def _fr_words_to_int(run: str) -> int:
    total, cur, prev = 0, 0, ""
    for w in re.split(r"[\s-]+", run):
        if w == "et":
            continue
        if w in ("cent", "cents"):
            cur = (cur or 1) * 100
        elif w in _FR_MULT:
            total += (cur or 1) * _FR_MULT[w]
            cur = 0
        elif w in ("vingt", "vingts") and prev == "quatre":
            cur += 80 - 4                      # quatre-vingt(s) = 80
        else:
            cur += _FR_UNITS[w]
        prev = w
    return total + cur


def fr_num_norm(text: str) -> str:
    """法文 wer_num 用 (P109)：數字寫法統一成阿拉伯數字——deux／2、vingt-deux／22、soixante-dix／70、quatre-vingt-dix-neuf／99、
    deux cent mille／200000、「1 000」「1 000」(千分位空白、點)／1000、1er／2e／2ème／1, 「6 %」「6%」／6 pour cent。
    兩邊做同一套，只算寫法、不算對錯；冠詞 un／une 也會變 1 (兩邊一樣，不影響比對)。小數逗號 (3,5) 不動。"""
    t = unicodedata.normalize("NFKC", text or "").lower().replace("’", "'")
    t = re.sub(r"(?<=\d)[\s.\u202f\u00a0](?=\d{3}\b)", "", t)          # 1 000 000、1.000 → 1000000、1000
    t = re.sub(r"\bpour\s*cent\b|(?<=\d)\s*%", " pourcent", t)       # 「six pour cent」「6%」「6 %」→ 6 pourcent
    t = re.sub(r"\b(\d+)(?:ers?|res?|ères?|e|es|ème|èmes|eme|nde?)\b", r"\1", t)    # 1er、2e、3ème → 數字
    t = re.sub(r"\b(\d+)(?:,(\d+))?\s+(mille|millions?|milliards?)\b",        # 「2 millions」「3,5 milliards」→ 2000000、3500000000
               lambda m: str(int(Decimal(m.group(1) + "." + (m.group(2) or "0")) * _FR_MULT[m.group(3)])), t)
    t = _FR_NUM_RUN_RE.sub(lambda m: str(_fr_words_to_int(m.group(0))), t)
    return re.sub(r" {2,}", " ", t).strip()

def num_norm(text: str) -> str:
    """cer_num 用：中文數字一律轉阿拉伯數字（十月十一日 → 10月11日、百分之十 → 10%、12萬 → 120000）後再 norm。"""
    s = (text or "").translate(_NUM_T2S)
    return norm(_WAN_RE.sub(_wan_to_digits, _cn_digits(s)))


def cer_num(ref: str, hyp: str):
    """不計數字寫法的 CER：參考稿寫「十月十一日、一千五百台」、ASR 寫「10月11日、1500台」不算錯。
    2026-11-12 量測：GS3 實錄高精度稿的 cer 約 0.17–0.21，其中約 2/3 是這種寫法差異（cer_num 約 0.05–0.07）。
    沒裝 cn2an 回傳 None。"""
    if cn2an is None:
        return None
    r, h = num_norm(ref), num_norm(hyp)
    return round(levenshtein(r, h) / max(1, len(r)), 4)


# 事實比對另加的數字寫法 (只用在 fact_hits，cer_num 不變)：cn2an 不轉單獨的「百台」，「2百台」也不轉 (12-02 日文測試會議
# SenseVoice 寫「百台で三日間」「サンプルを2百台」，事實「100台」「200」算沒抓到)。單獨的「千萬」「百萬」不換 (「千萬不要」)。
_FACT_BARE_UNIT_RE = re.compile(r"(?<![零〇一二兩两三四五六七八九十百千萬万億亿0-9])([百千])(?=[台臺人名個个件位家張张輛辆])")
_FACT_DIGIT_UNIT_RE = re.compile(r"(?<![0-9.零〇一二兩两三四五六七八九十百千萬万億亿])([0-9]{1,3})([十百千])"
                                 r"(?![零〇一二兩两三四五六七八九十百千萬万億亿0-9])")
_FACT_UNIT_MUL = {"十": 10, "百": 100, "千": 1000}


def _fact_num_variant(text: str) -> str:
    t = _FACT_BARE_UNIT_RE.sub(lambda m: "一" + m.group(1), text or "")
    t = _FACT_DIGIT_UNIT_RE.sub(lambda m: str(int(m.group(1)) * _FACT_UNIT_MUL[m.group(2)]), t)
    return _cn_digits(t)


def _in_whole_number(needle: str, hay: str) -> bool:
    """needle 出現在 hay，而且頭尾的數字不是更長一串數字的一部分 (「2000000」不算出現在「200000000」裡、「6percent」不算出現在「16percent」裡)。"""
    if not needle:
        return False
    pat = ("(?<![0-9])" if needle[0] in "0123456789" else "") + re.escape(needle) + ("(?![0-9])" if needle[-1] in "0123456789" else "")
    return re.search(pat, hay) is not None


def fact_hits(text: str, facts: dict) -> dict:
    """事實是否出現在 text。另比一份國字數字轉阿拉伯數字的版本 (12-02 日文測試會議：SenseVoice 寫「九月二日」「三十名」，
    事實是「9月2日」「30名」，原本全算沒抓到)；只會多算命中，不會少。
    英文數字也另比一份 (12-08)：兩邊都做 en_num_norm 再比——Qwen3-ASR 英文寫「thirty seats」「Twenty-two」「six percent」
    「September second」，事實是「30 seats」「22」「6%」「September 2」(.228 en_short 0.6B：19 個事實 5 個因為寫法算沒抓到)。
    這一份的數字要整串對上 (_in_whole_number)：Whisper 翻譯稿「200 million yuan」統一成 200000000，不能算有「2,000,000」。"""
    hays = [_fact_norm(text)]
    if cn2an is not None:
        try:
            hays += [_fact_norm(_cn_digits(text or "")), _fact_norm(_fact_num_variant(text))]
        except Exception as e:
            _log.debug("fact_hits 國字數字轉換略過：%s", e)
    en_hay = _fact_norm(en_num_norm(text))
    return {k: any(_fact_norm(v) in t for v in vs for t in hays) or any(_in_whole_number(_fact_norm(en_num_norm(v)), en_hay) for v in vs)
            for k, vs in facts.items()}


def recall(hits: dict) -> float:
    return round(sum(hits.values()) / len(hits), 4) if hits else 1.0


def summary_body(markdown: str) -> str:
    """去掉 app 匯出 markdown 中附帶的「## 逐字稿」段，只留 LLM 紀要本身。"""
    md = markdown or ""
    i = md.find("## 逐字稿")
    return md[:i] if i >= 0 else md


def summary_checks(summary: str, fixture: dict, transcript: str = None) -> dict:
    """transcript 有給時，另算 recap_recall_rel：只以逐字稿中確實出現的總結事實為分母 (ASR 聽錯的字 LLM 不可能寫對)。"""
    s = summary or ""
    kws = fixture.get("topic_keywords") or []
    # topic_keywords_alt：同順序的其他寫法 (外語會議的英文／中文紀要)，任一個出現就算這個議題有寫到
    alts = fixture.get("topic_keywords_alt") or []
    kw_hit = [k for i, k in enumerate(kws) if any(x.lower() in s.lower() for x in [k] + list(alts[i] if i < len(alts) else []))]
    denom = min(len(kws), 5) or 1
    lines = [l.strip() for l in s.splitlines() if l.strip() and not l.strip().startswith(("## ", "|---", "| ---"))]
    rh = fact_hits(s, fixture.get("recap_facts") or {})
    rel = {}
    if transcript is not None:
        possible = [k for k, v in fact_hits(transcript, fixture.get("recap_facts") or {}).items() if v]
        rel = {"recap_in_transcript": len(possible),
               "recap_recall_rel": round(sum(rh[k] for k in possible) / len(possible), 4) if possible else None}
    return {**rel,
        "summary_chars": len(s),
        "sections_ok": all(x in s for x in SECTIONS) or all(x in s for x in SECTIONS_EN),
        "placeholder_echo": any(p in s for p in PLACEHOLDERS),
        "duplicate_lines": len(lines) - len(set(lines)),
        "recap_recall": recall(rh),
        "recap_missing": [k for k, v in rh.items() if not v],
        "topic_coverage": round(min(1.0, len(kw_hit) / denom), 4),
        "topics_hit": kw_hit,
    }


_NO_SPACE_LANGS = ("zh", "ja", "ko", "yue")


def transcript_checks(transcript: str, fixture: dict) -> dict:
    """英文等用空白分字的語言 (12-04)：cer_num 兩邊先 en_num_norm (eight／8、15th／15、percent／%、大小寫)，
    同 stage_cer 的英文算法；cer 保留原始值 (數字寫法照算)。"""
    spaced = (fixture.get("lang") or "zh") not in _NO_SPACE_LANGS
    ref = (" " if spaced else "").join(t for _, t in fixture["lines"])
    fh = fact_hits(transcript, fixture.get("facts") or {})
    return {
        "cer": cer(ref, transcript or ""),
        "cer_num": cer_num(en_num_norm(ref), en_num_norm(transcript or "")) if spaced else cer_num(ref, transcript or ""),
        "ref_chars": len(norm(ref)),
        "hyp_chars": len(norm(transcript or "")),
        "fact_recall": recall(fh),
        "facts_missing": [k for k, v in fh.items() if not v],
    }


def evaluate(result: dict, th: dict) -> list:
    """回傳 [(check, value, limit, passed)]；result 為 e2e.run_case() 輸出。"""
    out = []

    def chk(name, value, limit, ok):
        out.append({"check": name, "value": value, "limit": limit, "passed": bool(ok)})

    t, s, r = result["transcript_eval"], result.get("summary_eval"), result.get("resources", {})
    chk("app_state_done", result.get("state"), "done", result.get("state") == "done")
    chk("transcript_cer", t["cer"], f"<= {th['transcript_cer_max']}", t["cer"] <= th["transcript_cer_max"])
    chk("transcript_fact_recall", t["fact_recall"], f">= {th['transcript_fact_recall_min']}", t["fact_recall"] >= th["transcript_fact_recall_min"])
    if th.get("summary_required", True):
        chk("summary_present", bool(s and s["summary_chars"] > 0), True, bool(s and s["summary_chars"] > 0))
        if s:
            chk("summary_sections", s["sections_ok"], True, s["sections_ok"])
            chk("summary_no_placeholder", not s["placeholder_echo"], True, not s["placeholder_echo"])
            chk("summary_no_duplicate_lines", s["duplicate_lines"], f"<= {th['summary_duplicate_lines_max']}", s["duplicate_lines"] <= th["summary_duplicate_lines_max"])
            rr = s["recap_recall_rel"] if s.get("recap_recall_rel") is not None else s["recap_recall"]
            chk("summary_recap_recall", rr, f">= {th['summary_recap_recall_min']}", rr >= th["summary_recap_recall_min"])
            chk("summary_topic_coverage", s["topic_coverage"], f">= {th['summary_topic_coverage_min']}", s["topic_coverage"] >= th["summary_topic_coverage_min"])
        lat = result.get("summary_latency_s")
        lim = th["summary_latency_base_s"] + th["summary_latency_per_min_s"] * result.get("audio_s", 0) / 60.0
        chk("summary_latency_s", lat, f"<= {lim:.0f}", lat is not None and lat <= lim)
    n_npu, n_cpu, n_sv = result.get("stt_npu_chunks", 0), result.get("stt_cpu_chunks", 0), result.get("stt_sv_chunks", 0)
    n_qwen = result.get("stt_qwen_chunks", 0)
    if n_qwen:   # 即時稿選 Qwen3-ASR (12-07)：同 SenseVoice 的算法，失敗改走 Whisper 的段數算進分母
        ratio = round(n_qwen / max(1, n_qwen + n_sv + n_npu + n_cpu), 4)
        chk("stt_qwen_ratio", ratio, f">= {th['stt_npu_ratio_min']}", ratio >= th["stt_npu_ratio_min"])
    elif n_sv:   # 即時稿選 SenseVoice (11-13)：看有多少段真的由 SenseVoice 轉 (失敗改走 Whisper 的段數算進分母)
        ratio = round(n_sv / max(1, n_sv + n_npu + n_cpu), 4)
        chk("stt_sv_ratio", ratio, f">= {th['stt_npu_ratio_min']}", ratio >= th["stt_npu_ratio_min"])
    else:
        ratio = round(n_npu / max(1, n_npu + n_cpu), 4)
        chk("stt_npu_ratio", ratio, f">= {th['stt_npu_ratio_min']}", ratio >= th["stt_npu_ratio_min"])
    chk("hailo_busy_errors", result.get("hailo_busy_errors", 0), f"<= {th['hailo_busy_errors_max']}", result.get("hailo_busy_errors", 0) <= th["hailo_busy_errors_max"])
    tail = (result.get("metrics") or {}).get("stt_tail_wait")
    chk("stt_tail_wait_s", tail, f"<= {th['stt_tail_wait_max_s']}", tail is not None and tail <= th["stt_tail_wait_max_s"])
    rec = r.get("rec_cpu_avg")
    chk("rec_cpu_avg_pct", rec, f"<= {th['rec_cpu_avg_max']}", rec is not None and rec <= th["rec_cpu_avg_max"])
    chk("cpu_temp_max_c", r.get("cpu_temp_max"), f"<= {th['cpu_temp_max']}", (r.get("cpu_temp_max") or 0) <= th["cpu_temp_max"])
    chk("ram_peak_mb", r.get("ram_peak_mb"), f"<= {th['ram_peak_mb_max']}", (r.get("ram_peak_mb") or 0) <= th["ram_peak_mb_max"])
    # 看換頁區最高總量，不看增量 (11-27 Andrew)：增量會在錄音結束那 1 分鐘、RAM 仍有 4 GB 以上可用時，因 zram 換出閒置頁而跳 70–120 MB，
    # 同環境 0211cda／430dae7 都是 93 MB → 不是記憶體不足。swap_growth_mb 仍記在 resources 供參考
    chk("swap_max_mb", r.get("swap_max_mb"), f"<= {th['swap_max_mb_max']}", (r.get("swap_max_mb") or 0) <= th["swap_max_mb_max"])
    thr_ok = r.get("throttled_start") in (None, "throttled=0x0") and r.get("throttled_end") in (None, "throttled=0x0")
    chk("not_throttled", f"{r.get('throttled_start')}/{r.get('throttled_end')}", "throttled=0x0", thr_ok)
    chk("no_app_errors", len(result.get("errors") or []), "== 0", not result.get("errors"))
    a = result.get("api")
    if a is not None and "api_max_gap_s_max" in th:
        gap = a.get("max_gap_s")
        chk("api_max_gap_s", gap, f"<= {th['api_max_gap_s_max']}", gap is not None and gap <= th["api_max_gap_s_max"])
    return out


def thresholds_for(cfg: dict, minutes: float) -> dict:
    th = dict(cfg["default"])
    th.update((cfg.get("per_minutes") or {}).get(f"{minutes:g}", {}))
    return th
