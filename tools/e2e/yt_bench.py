#!/usr/bin/env python3
"""YouTube 影片固定測資 (P109，2026-12-04 Andrew 交代)：從 YouTube 字幕文字稿做參考稿、可疑段清單、manifest，並對 STT 結果跑 CER／WER。

音檔與文字稿只當內部測資：不進 git、不外送。本工具只處理本機檔案，不連網路。

參考稿版本
  v1：原始字幕清掉 [Musique]／[Applaudissements]／[snorts] 這類標記與「>>」換人記號，一句一行；另出正規化版 (*.norm.txt，
      英文照 en_wer 規則 scoring.en_num_norm、法文 scoring.fr_num_norm，轉小寫、只留字)。內容一個字都不改 (語助詞 uh／euh 也留著)。
  v2：v1 只改「已確認」的地方 (見 apply_decisions)：每一處都要有依據——人工聽過 (標時間點)，或兩個獨立辨識來源
      (例如 .228 的 Whisper-Medium 與 SenseVoice) 寫法一致。沒有確認的可疑段不改。每處改動寫進 v2_changelog.md。

可疑段清單 (suspects_v1.jsonl，一行一筆)：Mac 先用規則標一輪 (rule_suspects)，交叉比對 (evidence 欄) 留給 PC 在 .228 補。
  欄位：id、sent (第幾句，從 1 起)、start／end (句內字元位置)、text、category、rule、priority (high／medium／low)、note、
        status (open／confirmed／rejected)、evidence {whisper_medium, sensevoice, human}、decision、v2_text。

用法
  python yt_bench.py build --lang en --src English.txt --audio English.webm --wav English.16k.wav --info English.info.json \\
         --url https://www.youtube.com/watch?v=… --names "Lawrence Wong,Anthony Albanese,Jensen Huang" --out <目錄> [--decisions d.jsonl]
  python yt_bench.py score --bench <目錄> --hyp <辨識稿.txt> [--label …] [--out <報告>]      # 已有辨識稿
  python yt_bench.py score --bench <目錄> --stt refine [--out <報告>]                         # Pi 上跑 refine_transcript (高精度稿)
  python yt_bench.py score --bench <目錄> --stt mock                                         # Mac：不跑模型，只驗證格式
"""
import argparse
import collections
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import scoring  # noqa: E402

# ---------------------------------------------------------------- 文字稿清理與分句
MARKER_RE = re.compile(r"\[[^\]\n]{1,40}\]")          # [Musique]、[Applaudissements]、[snorts]、[Music]
SPEAKER_RE = re.compile(r"\s*>>\s*")                   # YouTube 字幕的換人記號
_MARK = "⁣"                                       # 句子裡記錄「這裡原本有標記」的隱形字元，分句後拿掉
_TITLE_ABBR = {"mr", "mrs", "ms", "dr", "st", "prof", "mme", "mlle", "m", "jr", "sr", "vs", "no", "gen", "sen", "rep", "gov"}
FILLERS = {"en": {"uh", "um", "uhm", "erm", "er", "hmm", "mm", "ah"}, "fr": {"euh", "heu", "hum", "hmm", "bah"}}
_WORD_RE = re.compile(r"[^\W_]+(?:'[^\W_]+)*")


def clean_caption_text(lines):
    """原始字幕行 → (清掉標記的整段文字, 統計)。換人記號「>>」當句界；標記位置用 _MARK 記住 (可疑段規則 R-MARKER 用)。"""
    stats = collections.Counter()
    out = []
    for line in lines:
        s = line.rstrip("\n")
        for m in MARKER_RE.findall(s):
            stats[m] += 1
        s = MARKER_RE.sub(f" {_MARK} ", s)
        if ">>" in s:
            stats[">>"] += s.count(">>")
            s = SPEAKER_RE.sub("\n", s)
        out.append(s)
    text = " ".join(out)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    return text.strip(), dict(stats)


def split_sentences(text):
    """一句一行：句點／問號／驚嘆號後面接大寫開頭才切 (縮寫 Mr.／M.／Dr. 不切)，換人記號 (\\n) 一定切。
    回傳 [(句子, 這句原本有沒有標記)]。"""
    sents = []
    for block in text.split("\n"):
        block = block.strip()
        if not block:
            continue
        start = 0
        for m in re.finditer(r"[.!?…](?:[\"»”)]*)\s+(?=[\"«“(]?[A-ZÀ-ÖØ-Þ" + _MARK + r"])", block):
            prev_word = re.search(r"([^\W\d_]+)\.?$", block[start:m.start() + 1])
            if prev_word and prev_word.group(1).lower() in _TITLE_ABBR and block[m.start()] == ".":
                continue
            sents.append(block[start:m.end()].strip())
            start = m.end()
        sents.append(block[start:].strip())
    out = []
    for s in sents:
        had = _MARK in s
        s = re.sub(r"\s+", " ", s.replace(_MARK, " ")).strip()
        if s:
            out.append((s, had))
        elif had and out:
            out[-1] = (out[-1][0], True)
    return out


# ---------------------------------------------------------------- 正規化與分數
def words(text, lang, numnorm=True, drop_fillers=False):
    """WER 的詞序列。英文和 stage_cer.words(spaced=True) 同一套 (en_wer 規則)；法文用 fr_num_norm。原始 (numnorm=False)：NFKC＋小寫。"""
    if numnorm:
        t = scoring.en_num_norm(text) if lang == "en" else scoring.fr_num_norm(text) if lang == "fr" else \
            unicodedata.normalize("NFKC", text or "").lower()
    else:
        t = unicodedata.normalize("NFKC", text or "").lower()
    w = _WORD_RE.findall(t.replace("’", "'"))
    if drop_fillers:
        w = [x for x in w if x not in FILLERS.get(lang, ())]
    return w


def _edit_distance(a, b):
    try:
        from rapidfuzz.distance import Levenshtein
        return Levenshtein.distance(a, b)
    except ImportError:
        pass
    if len(a) < len(b):
        a, b = b, a
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i]
        for j, y in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (x != y)))
        prev = cur
    return prev[-1]


def score_pair(ref, hyp, lang):
    """回傳和 stage_cer 列相同的欄位 (cer_num、wer_num、cer_raw、wer_raw)，另加不計語助詞的 WER 與字數。
    CER 以字母數字計 (空白、標點不算)：原始＝NFKC 小寫；正規化＝數字寫法統一後。"""
    row = {}
    for key, numnorm in (("raw", False), ("num", True)):
        r, h = words(ref, lang, numnorm), words(hyp, lang, numnorm)
        row[f"wer_{key}"] = round(_edit_distance(r, h) / max(1, len(r)), 4)
        rc, hc = "".join(r), "".join(h)
        row[f"cer_{key}"] = round(_edit_distance(rc, hc) / max(1, len(rc)), 4)
        row[f"ref_words_{key}"] = len(r)
    r, h = words(ref, lang, True, True), words(hyp, lang, True, True)
    row["wer_num_nofiller"] = round(_edit_distance(r, h) / max(1, len(r)), 4)
    return row


# ---------------------------------------------------------------- 核查
def audit_transcript(lines, lang, audio_s=None):
    """文字稿核查：重複行、重複片語 (8 字)、句首小寫 (可能缺段或切錯)、標記、語助詞、語速 (沒有時間碼，只能用語速估涵蓋)。"""
    text = " ".join(lines)
    w = [x.lower() for x in _WORD_RE.findall(text.replace("’", "'"))]
    consec = [i + 1 for i in range(1, len(lines)) if lines[i].strip() and lines[i] == lines[i - 1]]
    long_dup = sorted(l for l, c in collections.Counter(x.strip() for x in lines if len(x.strip()) >= 25).items() if c > 1)
    grams = collections.defaultdict(list)
    for i in range(len(w) - 7):
        grams[tuple(w[i:i + 8])].append(i)
    rep = []
    for g, pos in grams.items():
        if len(pos) > 1 and not any(set(pos) & set(p2) for _, p2 in rep):
            rep.append((" ".join(g), pos))
    # 相鄰的 8 字重複合併成一段
    merged = []
    for g, pos in sorted(rep, key=lambda x: x[1][0]):
        if merged and pos[0] - merged[-1]["word_pos"][0] <= 8 and len(pos) == len(merged[-1]["word_pos"]):
            continue
        merged.append({"phrase": g, "word_pos": pos})
    out = {"lines": len(lines), "words": len(w), "consecutive_duplicate_lines": consec, "duplicate_long_lines": long_dup,
           "repeated_8grams": merged, "fillers": sum(1 for x in w if x in FILLERS.get(lang, ())),
           "lowercase_after_period": len(re.findall(r"[.!?]\s+[a-zà-ÿ]", text)), "last_line": lines[-1] if lines else ""}
    if audio_s:
        out["words_per_min"] = round(len(w) / (audio_s / 60), 1)
    return out


def audit_audio(path, wav=None):
    """音檔核查 (要 ffprobe／ffmpeg)：格式、長度、取樣率、聲道、sha256；wav 另跑 volumedetect 與 silencedetect (-50 dB、2 s)、
    以及每 10 秒的 RMS，找「長段靜音」與「特別小聲的段落」。"""
    info = {"file": os.path.basename(path), "sha256": sha256(path), "bytes": os.path.getsize(path)}
    if not shutil.which("ffprobe"):
        info["note"] = "沒有 ffprobe，只記 sha256"
        return info
    p = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration,format_name:stream=codec_name,sample_rate,channels",
                        "-of", "json", path], capture_output=True, text=True, encoding="utf-8", check=True)
    j = json.loads(p.stdout)
    st = (j.get("streams") or [{}])[0]
    info.update(format=j["format"].get("format_name"), duration_s=round(float(j["format"]["duration"]), 3),
                codec=st.get("codec_name"), sample_rate=int(st.get("sample_rate") or 0), channels=st.get("channels"))
    if wav:
        def ff(af, src=wav, extra=()):
            r = subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", *extra, "-i", src, "-af", af, "-f", "null", "-"],
                               capture_output=True, text=True, encoding="utf-8")
            return r.stderr
        vd = ff("volumedetect")
        info["mean_volume_db"] = float(re.search(r"mean_volume: (-?[\d.]+)", vd).group(1))
        info["max_volume_db"] = float(re.search(r"max_volume: (-?[\d.]+)", vd).group(1))
        sd = ff("silencedetect=noise=-50dB:d=2")
        starts = [float(x) for x in re.findall(r"silence_start: (-?[\d.]+)", sd)]
        ends = [float(x) for x in re.findall(r"silence_end: (-?[\d.]+)", sd)]
        info["silences_-50dB_2s"] = [[round(a, 2), round(b, 2)] for a, b in zip(starts, ends + [info["duration_s"]] * (len(starts) - len(ends)))]
        rms = ff("asetnsamples=n=160000,astats=metadata=1:reset=1,ametadata=print:key=lavfi.astats.Overall.RMS_level")   # 每 10 秒
        levels = [float(x) if x not in ("-inf", "inf") else -120.0 for x in re.findall(r"RMS_level=(-?[\d.]+|-?inf)", rms)]
        info["rms_per_10s_db"] = [round(x, 1) for x in levels]
        med = sorted(levels)[len(levels) // 2] if levels else 0
        info["rms_median_db"] = med
        # 比中位數小 8 dB 以上的 10 秒窗 (講話停頓、離麥克風遠、或缺音)：要聽音確認
        info["quiet_10s_windows"] = [[i * 10, min((i + 1) * 10, int(info["duration_s"]))] for i, x in enumerate(levels) if x < med - 8]
    return info


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


# ---------------------------------------------------------------- 可疑段規則
_NUM_WORD_RE = {
    "en": re.compile(r"\b(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|"
                     r"seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand|million|"
                     r"billion|first|second|third|percent|dozen|decades?)\b", re.I),
    "fr": re.compile(r"\b(?:deux|trois|quatre|cinq|six|sept|huit|neuf|dix|onze|douze|treize|quatorze|quinze|seize|vingts?|trente|"
                     r"quarante|cinquante|soixante|cents?|mille|millions?|milliards?|premi[eè]re?|deuxi[eè]me|pour cent)\b", re.I),
}
_MIXED_NUM_RE = re.compile(r"[^\W\d_]+/\d|\d/[^\W\d_]+|\b\d+[^\W\d_]{3,}\b(?<!\d(?:st|nd|rd|th))", re.I)
_TERM_RE = re.compile(r"\b[\w-]+\.(?:gov|com|org|net|fr|au|sg|io)\b(?:\.[a-z]{2,3})?|\b[a-z]+[A-Z][A-Za-z]+\b|\b[A-Z]{2,}[a-z]*\b")
_CAP_RE = re.compile(r"(?<![.!?] )(?<!^)\b([A-ZÀ-ÖØ-Þ][\w'’-]+)")
_SENT_START_SKIP = 1     # 句首的大寫不算專有名詞
_COMMON_CAP = {"i", "i'm", "i've", "i'd", "i'll", "ok", "okay", "mr", "mrs", "ms", "dr", "prime", "minister", "president",
               "madame", "monsieur", "je", "et", "mais", "donc", "le", "la", "les", "il", "elle", "on", "c'est", "monday",
               "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday", "january", "february", "march", "april",
               "may", "june", "july", "august", "september", "october", "november", "december"}


def _near(a, b):
    """很像但不一樣：回傳編輯距離 (0＝不像)。所有格「Jensen's」先去掉「's」。"""
    a, b = re.sub(r"['’]s$", "", a.lower()), b.lower()
    if a == b or min(len(a), len(b)) < 4:
        return 0
    d = _edit_distance(a, b)
    return d if d <= max(1, len(b) // 3) else 0


def rule_suspects(sentences, lang, names=(), audit=None):
    """規則標第一輪可疑段。sentences：[(句子, 有沒有標記)]。names：已知的人名／專有名詞 (例如 "Lawrence Wong")。
    規則 (rule → 類別、優先)：
      R-NAME-PAIR   name    high    已知全名的名 (Jensen) 後面接的不是已知的姓 (Wong ≠ Huang)
      R-NAME-NEAR   name    high    和已知名字很像但不一樣 (編輯距離 ≤ 1/3)
      R-NAME-CAP    name    medium  句中大寫字、全文只出現 1 次、不在已知名單 (只出現一次的專有名詞最容易是聽錯)
      R-NUM-MIXED   number  high    字和數字混寫 (trois/4)
      R-NUM         number  medium  數字或數字字 (數字錯了影響最大；WER 正規化只統一寫法)
      R-TERM        term    medium  網址、駝峰字、全大寫縮寫 (impo.gov.fr、ASEAN)
      R-CTX-LOWER   context medium  句首小寫 (前一句可能被切斷、或中間缺段)
      R-CTX-SHORT   context high    只有 1–2 個字的句子 (「M.」：字幕被截斷)
      R-REPEAT      context medium  同一串 8 個字在全文出現兩次以上 (片頭預告重播，或字幕重複；要聽音確認)
      R-DISFL       context low     連續重複的字 (je je、vous êtes vous êtes)：真的講了，但 STT 常只寫一次
      R-MARKER      context low     這句原本有 [Musique] 之類標記：音樂段 STT 容易多出字
      R-FILLER      context low     語助詞 (uh、um、euh)：真的講了，STT 多半不寫 (wer_num_nofiller 不算它)"""
    out = []
    known = [n.strip() for n in names if n.strip()]
    known_tokens = {t.lower() for n in known for t in n.split()}
    cap_count = collections.Counter(t.lower() for s, _ in sentences for t in re.findall(r"\b[A-ZÀ-ÖØ-Þ][\w'’-]+", s))
    rep_phr = [r["phrase"] for r in (audit or {}).get("repeated_8grams", [])]

    def add(si, s, m0, m1, cat, rule, pri, note):
        out.append({"id": f"{lang}-S{si:04d}-{len([x for x in out if x['sent'] == si]) + 1:02d}", "sent": si, "start": m0, "end": m1,
                    "text": s[m0:m1], "category": cat, "rule": rule, "priority": pri, "note": note, "status": "open",
                    "evidence": {"whisper_medium": None, "sensevoice": None, "human": None}, "decision": None, "v2_text": None})

    for si, (s, had_marker) in enumerate(sentences, 1):
        low = s.lower()
        for n in known:
            parts = n.split()
            if len(parts) >= 2:
                for m in re.finditer(rf"\b{re.escape(parts[0])}\s+([A-Z][\w'-]+)", s):
                    if m.group(1).lower() != parts[-1].lower():
                        add(si, s, m.start(), m.end(), "name", "R-NAME-PAIR", "high", f"已知全名是「{n}」")
        for m in re.finditer(r"\b[A-ZÀ-ÖØ-Þ][\w'’-]+", s):
            tok = m.group(0)
            base = re.sub(r"['’]s$", "", tok)
            if base.lower() in known_tokens:
                continue
            near = sorted((_near(base, k), k) for k in known_tokens if _near(base, k))
            if near:
                d, k = near[0]
                # 差 1 個字、或差 2 個字但名字夠長 (Trogieux／Trogneux) 才是 high；Maison／Macron 這種常見字只到 medium
                add(si, s, m.start(), m.end(), "name", "R-NAME-NEAR", "high" if d <= 1 or len(k) >= 7 else "medium", f"像已知的「{k}」")
            elif m.start() > 0 and cap_count[tok.lower()] == 1 and tok.lower() not in _COMMON_CAP and not _TERM_RE.fullmatch(tok):
                add(si, s, m.start(), m.end(), "name", "R-NAME-CAP", "medium", "句中大寫、全文只出現一次")
        for m in _MIXED_NUM_RE.finditer(s):
            add(si, s, m.start(), m.end(), "number", "R-NUM-MIXED", "high", "字和數字混寫")
        nums = [m for m in re.finditer(r"\d[\d,.:/]*\d|\d", s)] + list(_NUM_WORD_RE.get(lang, re.compile("(?!)")).finditer(s))
        for m in sorted(nums, key=lambda x: x.start()):
            if not any(o["sent"] == si and o["rule"] == "R-NUM-MIXED" and o["start"] <= m.start() < o["end"] for o in out):
                add(si, s, m.start(), m.end(), "number", "R-NUM", "medium", "數字")
        for m in _TERM_RE.finditer(s):
            acr = bool(re.fullmatch(r"[A-Z]{2,}[a-z]*", m.group(0)))
            add(si, s, m.start(), m.end(), "term", "R-TERM", "low" if acr else "medium", "縮寫" if acr else "網址／駝峰字")
        for m in re.finditer(r"(?:^|[.!?]\s+)([a-zà-ÿ][\w'’]*)", s):
            add(si, s, m.start(1), min(len(s), m.start(1) + 20), "context", "R-CTX-LOWER", "medium",
                "句號後面小寫開頭：前一句可能被切斷或中間缺段")
        # 1–2 個字的短句：「Thank you.」「Merci.」是真的短句，不標；沒有句尾標點、或只有單一字母縮寫 (「M.」) 才標
        if len(_WORD_RE.findall(s)) <= 2 and (not re.search(r"[.!?…]$", s) or re.fullmatch(r"[A-ZÀ-Þ]\.", s)):
            add(si, s, 0, len(s), "context", "R-CTX-SHORT", "high", "只有 1–2 個字、像被截斷")
        for ph in rep_phr:
            first = ph.split()[0]
            m = re.search(r"\b" + r"\W+".join(re.escape(x) for x in ph.split()) + r"\b", low)
            if m and first:
                add(si, s, m.start(), m.end(), "context", "R-REPEAT", "medium", "8 字片語在全文出現兩次以上：預告重播或字幕重複，要聽音")
        for m in re.finditer(r"\b([\w'’]+(?:\s+[\w'’]+)?)\s+\1\b", s, re.I):
            if not m.group(1).isdigit():
                add(si, s, m.start(), m.end(), "context", "R-DISFL", "low", "連續重複：真的講了，STT 常只寫一次")
        if had_marker:
            add(si, s, 0, 0, "context", "R-MARKER", "low", "這句原本有標記 ([Musique] 等)：音樂段 STT 容易多出字")
        for m in re.finditer(r"\b(?:" + "|".join(FILLERS.get(lang, {"uh"})) + r")\b", s, re.I):
            add(si, s, m.start(), m.end(), "context", "R-FILLER", "low", "語助詞")
    return out


# ---------------------------------------------------------------- v2
V2_HUMAN = "human"
V2_ENGINES = {"whisper_medium", "sensevoice", "whisper_large", "other_asr"}


def check_decision(d, v1_sents):
    """v2 決定是否成立：回傳 (ok, 原因)。規則：
      1. sent、old、new 都要有；old 在 v1 第 sent 句裡剛好出現一次 (改得到、也不會改錯地方)。
      2. 依據 sources 至少一種：人工聽過且標了時間點 ({"source": "human", "t": "mm:ss", "text": new})；
         或兩個以上不同的辨識來源 (whisper_medium、sensevoice…) 的寫法都等於 new。
      3. basis 寫明依據 (一句話，進 changelog)。"""
    for k in ("sent", "old", "new", "basis"):
        if not d.get(k) and d.get(k) != "":
            return False, f"缺 {k}"
    si = d["sent"]
    if not isinstance(si, int) or not 1 <= si <= len(v1_sents):
        return False, "sent 超出範圍"
    if v1_sents[si - 1].count(d["old"]) != 1:
        return False, f"old 在第 {si} 句出現 {v1_sents[si - 1].count(d['old'])} 次 (要剛好 1 次)"
    src = d.get("sources") or []
    human = [s for s in src if s.get("source") == V2_HUMAN and s.get("t") and s.get("text") == d["new"]]
    engines = {s.get("source") for s in src if s.get("source") in V2_ENGINES and s.get("text") == d["new"]}
    if not human and len(engines) < 2:
        return False, "依據不足：要人工聽過 (標時間點) 或兩個以上辨識來源寫法一致"
    return True, "人工聽過" if human else "交叉比對：" + "、".join(sorted(engines))


def apply_decisions(v1_sents, decisions):
    """v1 句子 + 決定清單 → (v2 句子, changelog 列)。不成立的決定不改，changelog 記原因。"""
    v2 = list(v1_sents)
    log = []
    for d in decisions:
        ok, why = check_decision(d, v1_sents)
        if ok:
            i = d["sent"] - 1
            v2[i] = v2[i].replace(d["old"], d["new"], 1)
        log.append({"id": d.get("id"), "sent": d.get("sent"), "old": d.get("old"), "new": d.get("new"), "applied": ok,
                    "why": why, "basis": d.get("basis")})
    return v2, log


# ---------------------------------------------------------------- build／score
def _write(path, text):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    return {"file": os.path.basename(path), "sha256": sha256(path)}


def build(a):
    os.makedirs(a.out, exist_ok=True)
    with open(a.src, encoding="utf-8") as f:
        raw_lines = f.read().splitlines()
    text, marks = clean_caption_text(raw_lines)
    sents = split_sentences(text)
    v1 = [s for s, _ in sents]
    audio = audit_audio(a.audio, a.wav) if a.audio and not a.no_audio_audit else None
    wav = audit_audio(a.wav) if a.wav and not a.no_audio_audit else None
    dur = (audio or {}).get("duration_s")
    t_audit = audit_transcript(raw_lines, a.lang, dur)
    t_audit["markers"] = marks
    sus = rule_suspects(sents, a.lang, (a.names or "").split(","), t_audit)
    decisions = []
    if a.decisions:
        with open(a.decisions, encoding="utf-8") as f:
            decisions = [json.loads(l) for l in f if l.strip()]
    v2, log = apply_decisions(v1, decisions)
    norm = lambda ss: "".join(" ".join(words(s, a.lang)) + "\n" for s in ss)
    files = {"v1": _write(os.path.join(a.out, "ref_v1.txt"), "\n".join(v1) + "\n"),
             "v1_norm": _write(os.path.join(a.out, "ref_v1.norm.txt"), norm(v1)),
             "v2": _write(os.path.join(a.out, "ref_v2.txt"), "\n".join(v2) + "\n"),
             "v2_norm": _write(os.path.join(a.out, "ref_v2.norm.txt"), norm(v2)),
             "suspects": _write(os.path.join(a.out, "suspects_v1.jsonl"), "".join(json.dumps(x, ensure_ascii=False) + "\n" for x in sus))}
    cl = ["# 參考稿 v2 改動紀錄", "", f"套用 {sum(x['applied'] for x in log)} 處、未套用 {sum(not x['applied'] for x in log)} 處。", ""]
    cl += [f"- 第 {x['sent']} 句：「{x['old']}」→「{x['new']}」｜{'已套用' if x['applied'] else '未套用'}｜{x['why']}｜依據：{x['basis']}" for x in log]
    files["v2_changelog"] = _write(os.path.join(a.out, "v2_changelog.md"), "\n".join(cl) + "\n")
    info = {}
    if a.info and os.path.exists(a.info):
        with open(a.info, encoding="utf-8") as f:
            j = json.load(f)
        info = {"video_id": j.get("id"), "title": j.get("title"), "channel": j.get("channel"), "upload_date": j.get("upload_date"),
                "duration_s": j.get("duration"), "language": j.get("language"), "yt_format_id": j.get("format_id"),
                "manual_subtitles": sorted((j.get("subtitles") or {}).keys()),
                "automatic_captions_langs": len(j.get("automatic_captions") or {}),
                "audio_tracks": sorted({f.get("language") for f in j.get("formats") or [] if f.get("vcodec") == "none" and f.get("language")})}
    by_rule = collections.Counter(x["rule"] for x in sus)
    manifest = {"schema": "localnote-yt-bench/1", "lang": a.lang, "source_url": a.url, "youtube": info,
                "captions": {"manual": bool(info.get("manual_subtitles")), "kind": "manual" if info.get("manual_subtitles") else "automatic (YouTube ASR)"},
                "transcript_src": {"file": os.path.basename(a.src), "sha256": sha256(a.src), "lines": len(raw_lines)},
                "audio": audio, "audio_wav16k": wav, "transcript_audit": t_audit,
                "refs": {"v1": {**files["v1"], "sentences": len(v1), "words_raw": len(words(" ".join(v1), a.lang, False))},
                         "v1_norm": files["v1_norm"], "v2": {**files["v2"], "decisions_applied": sum(x["applied"] for x in log)},
                         "v2_norm": files["v2_norm"], "v2_changelog": files["v2_changelog"]},
                "suspects": {**files["suspects"], "count": len(sus), "by_rule": dict(sorted(by_rule.items())),
                             "high": sum(x["priority"] == "high" for x in sus)},
                "note": "音檔與文字稿只當內部測資：不進 git、不外送。和別人存的同一支影片比分數前，先核對音檔 sha256／長度與內容。"}
    with open(os.path.join(a.out, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=1)
    print(json.dumps({"out": a.out, "sentences": len(v1), "suspects": len(sus), "by_rule": dict(by_rule)}, ensure_ascii=False))
    return manifest


def stt_text(audio, how):
    """STT 那一步。refine：Pi 上跑 refine_transcript.refine (高精度稿，要 Hailo／sherpa)；mock：不跑模型，回 None (由呼叫端代換)。"""
    if how == "refine":
        sys.path.insert(0, os.path.join(HERE, "..", "..", "code_dispatcher"))
        import refine_transcript
        out = refine_transcript.refine(audio)
        sents = out.get("sentences") or []
        return "\n".join(s.get("text", "") for s in sents) if sents else out.get("transcript", "")
    return None


def mock_hyp(ref, lang):
    """格式驗證用的假辨識稿：拿掉語助詞、每 25 個字漏一個字、數字字改阿拉伯數字 (像 Whisper)。不是辨識結果。"""
    toks = ref.split()
    out = [t for i, t in enumerate(toks) if t.lower().strip(",.") not in FILLERS.get(lang, ()) and i % 25 != 24]
    return " ".join(out)


def score(a):
    with open(os.path.join(a.bench, "manifest.json"), encoding="utf-8") as f:
        man = json.load(f)
    lang = man["lang"]
    refs = {}
    for v in ("v1", "v2"):
        with open(os.path.join(a.bench, man["refs"][v]["file"]), encoding="utf-8") as f:
            refs[v] = f.read()
    if a.hyp:
        with open(a.hyp, encoding="utf-8") as f:
            hyp, engine = f.read(), a.label or os.path.basename(a.hyp)
    elif a.stt == "refine":
        audio = a.audio or os.path.join(os.path.dirname(a.bench.rstrip("/")), (man.get("audio_wav16k") or {}).get("file", ""))
        hyp, engine = stt_text(audio, "refine"), a.label or "refine (高精度稿)"
    else:
        hyp, engine = mock_hyp(refs["v1"], lang), "mock (不是辨識結果，只驗證格式)"
    rows = []
    for v in ("v1", "v2"):
        r = score_pair(refs[v], hyp, lang)
        rows.append({"stage": v, "label": f"參考稿 {v}", **r})
    run = {"engine": engine, "label": man.get("youtube", {}).get("title") or man["source_url"], "lang": lang,
           "minutes": round(((man.get("audio") or {}).get("duration_s") or 0) / 60, 1), "ref_words": rows[0]["ref_words_raw"],
           "audio_sha256": (man.get("audio") or {}).get("sha256"), "ref_v1_sha256": man["refs"]["v1"]["sha256"],
           "ref_v2_sha256": man["refs"]["v2"]["sha256"], "caption_kind": man["captions"]["kind"], "rows": rows}
    md = to_markdown([run])
    print(md)
    if a.out:
        with open(a.out + ".json", "w", encoding="utf-8") as f:
            json.dump([run], f, ensure_ascii=False, indent=1)
        with open(a.out + ".md", "w", encoding="utf-8") as f:
            f.write(md + "\n")
        with open(a.out + ".hyp.txt", "w", encoding="utf-8") as f:
            f.write(hyp)
    return run


def to_markdown(runs):
    """和 stage_cer.to_markdown 同樣的標題列與表格格式 (每個參考稿版本一列)。"""
    out = []
    for run in runs:
        out.append(f"### {run['engine']}｜{run['label']}｜{run['minutes']:g} 分｜參考稿 {run['ref_words']} 字｜語言 {run['lang']}")
        out.append(f"參考稿來源：YouTube 字幕 ({run['caption_kind']})｜音檔 sha256 {str(run['audio_sha256'])[:12]}…")
        out.append("")
        out.append("| 參考稿 | CER | WER | CER 原始 | WER 原始 | WER 不計語助詞 |")
        out.append("|---|---|---|---|---|---|")
        for r in run["rows"]:
            out.append(f"| {r['label']} | {r['cer_num']:.2%} | {r['wer_num']:.2%} | {r['cer_raw']:.2%} | {r['wer_raw']:.2%} | {r['wer_num_nofiller']:.2%} |")
        out.append("")
        out.append("CER／WER＝數字寫法統一後 (英文 en_num_norm、法文 fr_num_norm)；原始＝只轉小寫、去標點。參考稿是 YouTube 自動字幕時，分數含字幕本身的錯。")
        out.append("")
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description="YouTube 固定測資：參考稿、可疑段、manifest、CER／WER")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--lang", required=True, choices=["en", "fr"])
    b.add_argument("--src", required=True)
    b.add_argument("--audio")
    b.add_argument("--wav")
    b.add_argument("--info")
    b.add_argument("--url", default="")
    b.add_argument("--names", default="")
    b.add_argument("--decisions")
    b.add_argument("--out", required=True)
    b.add_argument("--no-audio-audit", action="store_true")
    s = sub.add_parser("score")
    s.add_argument("--bench", required=True)
    s.add_argument("--hyp")
    s.add_argument("--stt", choices=["refine", "mock"], default="mock")
    s.add_argument("--audio")
    s.add_argument("--label")
    s.add_argument("--out")
    a = ap.parse_args(argv)
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass
    return build(a) if a.cmd == "build" else score(a)


if __name__ == "__main__":
    main()
