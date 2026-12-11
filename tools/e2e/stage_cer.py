#!/usr/bin/env python3
"""即時逐字稿各階段的 CER／WER：看每一步是改對還是改壞 (2026-11-30 Andrew 要求定時回報)。

階段 (與 meeting_minutes 即時稿同一套函式，拿錄音時存下的模型原始輸出重放；
SenseVoice 讀 *.live_asr.json，Whisper 讀 *.live_whisper.json 的 wraw，Qwen3-ASR (12-07) 讀同一個檔的 qraw)：
  S0 模型原始輸出  → S1 引擎規則 (OpenCC 轉台灣繁體、底噪略過、切片清理)
  → S2 切片接起來整理＋規則修正 (tidy_live_transcript、fix_meeting_terms)
  → S3 會議詞彙 (apply_glossary，詞彙用該場測試記下的 glossary_terms)
  → 潤稿 (--polish：MacBERT 快修，套在 S3 上；即時稿本身不跑潤稿)
S3 重放結果會和該場 e2e 存下的逐字稿逐字比對；不一致代表程式版本或詞彙和錄音當時不同。

指標：cer_num／wer_num (中文數字先轉阿拉伯數字；比對前參考稿與各階段都轉台灣繁體，所以簡轉繁本身不算改對)。
中文沒有詞界，WER 用 jieba 斷詞 (轉簡體後斷詞，參考稿與辨識稿同一套)。
英文等用空白分字的語言 (fixture lang 不是 zh／ja／ko／yue，12-04 起)：參考稿各行用空白接、WER 轉小寫照單字算 (同事量的英文 WER 是
Whisper-Medium 即時稿)、不跑 MacBERT 潤稿 (只修中文)。
改對／改壞＝和上一階段相比，參考稿裡由錯變對／由對變錯的字數；另列多插字數的增減。

用法 (在 Pi 上，需要 opencc、cn2an、jieba、rapidfuzz、pypinyin)：
  python3 stage_cer.py --run <e2e_*.json> <live_asr.json> <fixture.json> [--run ...] [--polish] [--out report]
"""
import argparse
import asyncio
import json
import os
import sys
import unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "..", "code_dispatcher"))
# hailo_whisper 套件、voice_pipeline 用的 config：放在前面 (12-02 原本 append，Pi 上會先找到部署目錄
# /home/pi/code_dispatcher/hailo_whisper，重放 Whisper 用的是已部署的引擎、不是這份 repo 的)
for _i, _p in enumerate(("..", os.path.join("..", "telegram_agent"))):
    sys.path.insert(2 + _i, os.path.join(HERE, "..", _p))

import scoring  # noqa: E402

STAGES = (("S0", "S0 模型原始輸出"), ("S1", "S1 引擎規則"), ("S2", "S2 整理與規則"), ("S3", "S3 會議詞彙"),
          ("P", "潤稿 (MacBERT)"))


def join_pieces(pieces):
    from summary_utils import live_join_sep
    out = ""
    for k, p in enumerate(pieces):
        out = p if k == 0 else out + live_join_sep(pieces[k - 1], p) + p
    return out


def sv_stages(slices, glossary):
    """錄音時存的 SenseVoice 切片原始結果 → S0–S3 全文。回傳 (stages, 沒有原始輸出的切片數)。"""
    from refine_transcript import sv_is_noise
    from summary_utils import clean_live_segment, to_taiwan_traditional

    raw, ruled, missing = [], [], 0
    for sl in slices:
        if sl.get("src") != "sv":
            missing += 1 if sl.get("wtext") else 0   # 有文字但沒有 SenseVoice 原始輸出
            continue
        original = (sl.get("text") or "").strip()
        if original:
            raw.append(original)
        if sl.get("use") == "whisper":
            text = sl.get("wtext") or ""
        else:
            text = to_taiwan_traditional(original)
            if text and sv_is_noise(text, sl.get("lang", ""), sl.get("emotion", "")):
                text = ""
        text = clean_live_segment(text.strip())
        if text and text not in ("-", ",", "，", "。", "、"):
            ruled.append(text)
    return finish_stages(join_pieces(raw), join_pieces(ruled), glossary), missing


def qwen_stages(slices, glossary):
    """錄音時存的 Qwen3-ASR 原始輸出 (qraw，12-07 起；片上的 eng＝qwen06／qwen17) → S0–S3 全文。回傳 (stages, 沒有原始輸出的切片數)。
    S1＝qwen_worker 的後處理 (轉台灣繁體；語系 ja／ko 不轉，這裡看不到語系，照轉) ＋ 切片清理。
    這片 Qwen3-ASR 失敗改走 Whisper 的 (有 wraw 沒有 qraw) 算沒有原始輸出。"""
    from summary_utils import clean_live_segment, to_taiwan_traditional

    raw, ruled, missing = [], [], 0
    for sl in slices:
        if sl.get("qraw") is None:
            missing += 1 if (sl.get("wtext") or sl.get("wraw")) else 0
            continue
        original = sl["qraw"].strip()
        if original:
            raw.append(original)
        text = clean_live_segment(to_taiwan_traditional(original).strip())
        if text and text not in ("-", ",", "，", "。", "、"):
            ruled.append(text)
    return finish_stages(join_pieces(raw), join_pieces(ruled), glossary), missing


def stage_builder(slices):
    """這場的即時稿是哪個引擎出的 → 對應的分階段函式：有 qraw 是 Qwen3-ASR，有 wraw 且沒有 SenseVoice 片是 Hailo Whisper，其餘 SenseVoice。"""
    if any(sl.get("qraw") is not None for sl in slices):
        return qwen_stages
    if any(sl.get("wraw") is not None for sl in slices) and not any(sl.get("src") == "sv" for sl in slices):
        return whisper_stages
    return sv_stages


def finish_stages(s0, s1, glossary):
    """兩種引擎共用的後兩步：接好的全文整理＋規則修正 (S2)、會議詞彙 (S3)。"""
    from hailo_whisper.engine import fix_meeting_terms
    from summary_utils import tidy_live_transcript
    from transcript_polish import apply_glossary, protected_spans
    from transcript_translate import fix_mixed_numbers   # meeting_minutes.fix_meeting_terms 的第二步 (12-02)

    s2 = fix_mixed_numbers(fix_meeting_terms(tidy_live_transcript(s1)))
    s3 = apply_glossary(s2, glossary, protected_spans(s2))[0] if glossary else s2
    return {"S0": s0, "S1": s1, "S2": s2, "S3": s3}


def whisper_stages(slices, glossary):
    """錄音時存的 Hailo Whisper 原始輸出 (wraw，2026-11-30 起才有) → S0–S3 全文。回傳 (stages, 沒有原始輸出的切片數)。
    S1＝引擎後處理 (postprocess_transcript，含 OpenCC 與 fix_meeting_terms) ＋ 解碼迴圈清理 ＋ 切片清理。"""
    from hailo_whisper.engine import postprocess_transcript
    from summary_utils import clean_live_segment
    from voice_pipeline import clean_stt_segment

    raw, ruled, missing = [], [], 0
    for sl in slices:
        if sl.get("wraw") is None:
            missing += 1 if sl.get("wtext") else 0
            continue
        original = sl["wraw"].strip()
        if original:
            raw.append(original)
        text = clean_stt_segment(postprocess_transcript(sl["wraw"]))
        text = clean_live_segment(text.strip())
        if text and text not in ("-", ",", "，", "。", "、"):
            ruled.append(text)
    return finish_stages(join_pieces(raw), join_pieces(ruled), glossary), missing


NO_SPACE_LANGS = ("zh", "ja", "ko", "yue")


def words(text, spaced=False, numnorm=True, lang=None):
    """WER 的詞序列：數字正規化 (保留標點給斷詞用) → 台灣繁體 → 簡體 → jieba，丟掉沒有文字數字的詞，英文不分大小寫 (P167b)。
    spaced (英文等)：英文數字寫法統一、NFKC、轉小寫、取單字 (含 don't 這種縮寫)，不斷詞也不轉繁簡。
    lang (P153，預設 None＝照原本一律 en_num_norm)：給語系時用那個語系的數字寫法統一 (scoring.lang_num_norm：
    fr／es／ms／ar 各自的，其他語系照 en_num_norm)。不用空白分字的語言只有 ko (P162)、ja、yue (P164) 有作用：斷詞前先 lang_num_norm。"""
    if spaced:
        import re
        # 數字寫法先統一 (scoring.en_num_norm：eight／8、15th／15、percent／%)，同中文 wer_num 用 cn2an 的用意
        f = scoring.lang_num_norm(lang) if lang else scoring.en_num_norm
        t = f(text) if numnorm else unicodedata.normalize("NFKC", text or "").lower()
        return re.findall(r"[^\W_]+(?:'[^\W_]+)*", t)
    import jieba
    import opencc
    global _T2S
    if _T2S is None:
        _T2S = opencc.OpenCC("t2s")
    if numnorm and lang in scoring.CER_NUM_LANGS:
        text = scoring.lang_num_norm(lang)(text)
    s = scoring._WAN_RE.sub(scoring._wan_to_digits, scoring._cn_digits((text or "").translate(scoring._NUM_T2S)))
    out = []
    for tok in jieba.lcut(_T2S.convert(scoring.to_tw(s))):
        kept = "".join(c for c in tok if unicodedata.category(c)[0] in ("L", "N"))
        if kept:
            out.append(scoring.latin_lower(kept))     # 斷完詞才轉小寫 (P167b)：jieba 的詞典分大小寫 (T恤)，先轉會換斷法、詞數跟著變
    return out


_T2S = None


def wer_num(ref, hyp, spaced=False, numnorm=True, lang=None):
    from rapidfuzz.distance import Levenshtein
    r, h = words(ref, spaced, numnorm, lang), words(hyp, spaced, numnorm, lang)
    return round(Levenshtein.distance(r, h) / max(1, len(r)), 4)


def align(ref, hyp):
    """回傳 (參考稿每個字對不對, 參考稿位置 → 辨識稿位置, 多插字數)。"""
    from rapidfuzz.distance import Levenshtein
    ok = [True] * len(ref)
    pos = [0] * (len(ref) + 1)
    inserted = 0
    for op in Levenshtein.opcodes(ref, hyp):
        n_ref = op.src_end - op.src_start
        n_hyp = op.dest_end - op.dest_start
        for k in range(n_ref):
            pos[op.src_start + k] = op.dest_start + min(k, n_hyp)
            if op.tag != "equal":
                ok[op.src_start + k] = False
        if op.tag == "insert":
            inserted += n_hyp
    pos[len(ref)] = len(hyp)
    return ok, pos, inserted


def compare(ref, before, after, n_examples=3, ctx=4, spaced=False, lang=None):
    """before → after 相對參考稿改對、改壞幾個字 (num_norm 後)。回傳 dict，含改壞／改對的例子。
    spaced (英文等)：先做 en_num_norm，和 CER 欄同一套正規化 (12-10：沒做時參考稿 eight、辨識稿 8 永遠對不上，
    刪掉別處一段字就讓數字附近的對齊換位置，en_long 每份都記「改壞 5」，數字統一後其實沒變差)。"""
    # lang (P153，預設 None＝照原本 en_num_norm)：給語系時用 scoring.lang_num_norm(lang)
    sp_norm = scoring.lang_num_norm(lang) if lang else scoring.en_num_norm
    n = (lambda t: scoring.num_norm(sp_norm(t))) if spaced or lang in scoring.CER_NUM_LANGS else scoring.num_norm      # ko：P162；ja、yue：P164
    r, a, b = n(ref), n(before), n(after)
    ok_a, pos_a, ins_a = align(r, a)
    ok_b, pos_b, ins_b = align(r, b)
    fixed = [i for i in range(len(r)) if not ok_a[i] and ok_b[i]]
    broken = [i for i in range(len(r)) if ok_a[i] and not ok_b[i]]

    def examples(idx):
        out, last_end = [], -1
        for i in idx:
            if i < last_end:
                continue
            lo, hi = max(0, i - ctx), min(len(r), i + ctx + 1)
            last_end = hi + ctx
            sa, sb = a[pos_a[lo]:pos_a[hi]], b[pos_b[lo]:pos_b[hi]]
            if sa != sb:
                out.append({"ref": r[lo:hi], "before": sa, "after": sb})
            if len(out) >= n_examples:
                break
        return out

    return {"fixed": len(fixed), "broken": len(broken), "ins_delta": ins_b - ins_a,
            "fixed_examples": examples(fixed), "broken_examples": examples(broken)}


def generic_text(build, slices):
    """對照組：不套 fix_meeting_terms、不給詞彙時的 S2 (剩下 OpenCC、解碼迴圈清理、切片整理這些與會議內容無關的步驟)。
    固定測試會議的詞彙全在參考稿裡、fix_meeting_terms 不少規則照它調過，這一組比較接近沒看過的會議。"""
    from hailo_whisper import engine
    original = engine.fix_meeting_terms
    engine.fix_meeting_terms = lambda t: t
    try:
        return build(slices, [])[0]["S2"]
    finally:
        engine.fix_meeting_terms = original


def score_run(result_path, asr_path, fixture_path, polish=False, lang_norm=False):
    """lang_norm (P153，預設關＝和原本逐字相同)：英文以外的空白分字語言 (fr／es／ms／ar) 改用該語系的數字寫法統一
    (scoring.lang_num_norm)；關的時候照原本一律 en_num_norm。
    開的時候 ko／ja／zh／yue 另去掉參考稿「(拉丁字)」，ko (P162)、ja、yue (P164) 再做 lang_num_norm。"""
    with open(result_path, encoding="utf-8") as f:
        result = json.load(f)
    with open(asr_path, encoding="utf-8") as f:
        asr = json.load(f)
    with open(fixture_path, encoding="utf-8") as f:
        fixture = json.load(f)
    lang = fixture.get("lang") or "zh"
    spaced = lang not in NO_SPACE_LANGS
    norm_lang = lang if (lang_norm and (spaced or lang in scoring.CER_NUM_LANGS)) else None
    sp_norm = scoring.lang_num_norm(norm_lang) if norm_lang else scoring.en_num_norm
    ref = (" " if spaced else "").join(t for _, t in fixture["lines"])
    if lang_norm:
        ref = scoring.strip_ref_paren_latin(ref, lang)
    glossary = result.get("glossary_terms") or []
    build = stage_builder(asr["slices"])
    texts, missing = build(asr["slices"], glossary)
    plain = generic_text(build, asr["slices"])
    polish_note = ""
    if polish and spaced:
        polish_note = "非中日韓語言不跑 MacBERT 潤稿"
    elif polish:
        from transcript_polish import quick_fix
        res = asyncio.run(quick_fix(texts["S3"], glossary=glossary))
        if res.get("status") == "done":
            texts["P"] = res["text"]
        else:
            polish_note = f"潤稿沒跑成：{res.get('status')} {res.get('reason', '')}"
    rows, prev = [], None
    for key, label in STAGES:
        if key not in texts:
            continue
        cer = scoring.cer_num(sp_norm(ref), sp_norm(texts[key])) if spaced else scoring.cer_num(ref, texts[key], norm_lang)
        row = {"stage": key, "label": label, "cer_num": cer,
               "wer_num": wer_num(ref, texts[key], spaced, lang=norm_lang), "cer_raw": scoring.cer(ref, texts[key])}
        if spaced:   # 英文等：原始 WER (數字寫法不統一) 也記，和同事沒做正規化的量法比 (12-04)
            row["wer_raw"] = wer_num(ref, texts[key], spaced, numnorm=False)
        if prev is not None:
            row.update(compare(ref, texts[prev], texts[key], spaced=spaced, lang=norm_lang))
        rows.append(row)
        prev = key
    from rapidfuzz.distance import Levenshtein
    saved = result.get("transcript") or ""
    return {"label": result.get("label"), "job": result.get("job"), "minutes": result.get("minutes"),
            "engine": {qwen_stages: "Qwen3-ASR", whisper_stages: "Whisper"}.get(build, "SenseVoice"), "ref_chars": len(scoring.num_norm(ref)), "glossary_terms": len(glossary),
            "asr_language": asr.get("language") or "auto", "audio_lang": fixture.get("lang") or "zh",
            "route": ("USB／藍牙實體收音" if (result.get("route") or {}).get("acoustic")
                      else "檔案直送" if (result.get("route") or {}).get("feed") == "file" else "數位直送"),
            "record_source": (result.get("route") or {}).get("record") or "",
            "slices_without_raw": missing, "replay_vs_saved_chars": Levenshtein.distance(texts["S3"], saved),
            "saved_cer_num": (result.get("transcript_eval") or {}).get("cer_num"), "polish_note": polish_note,
            "rows": rows, "generic": {"cer_num": scoring.cer_num(*((sp_norm(ref), sp_norm(plain)) if spaced else (ref, plain, norm_lang))),
                        "wer_num": wer_num(ref, plain, spaced, lang=norm_lang)},
            **({"num_norm": sp_norm.__name__} if norm_lang else {})}


def to_markdown(runs):
    out = []
    for run in runs:
        out.append(f"### {run['engine']}｜{run['label']}｜{run['minutes']:g} 分｜參考稿 {run['ref_chars']} 字｜詞彙 {run['glossary_terms']} 個")
        out.append(f"語音語系設定 {run['asr_language']}｜測試音檔語言 {run['audio_lang']}｜收音路徑 {run['route']} ({run['record_source']})")
        same = run["replay_vs_saved_chars"]
        out.append(f"重放 S3 與當場逐字稿相差 {same} 字元" + ("（一致）" if same == 0 else "")
                   + (f"；{run['slices_without_raw']} 片沒有原始輸出" if run["slices_without_raw"] else "")
                   + (f"；{run['polish_note']}" if run["polish_note"] else ""))
        out.append("")
        out.append("| 階段 | CER | WER | 改對(字) | 改壞(字) | 多插字增減 | 改壞的例子 (改前→改後) |")
        out.append("|---|---|---|---|---|---|---|")
        for row in run["rows"]:
            if "fixed" in row:
                ex = "；".join(f"{e['before']}→{e['after']}" for e in row["broken_examples"][:2])
                cells = (row["fixed"], row["broken"], f"{row['ins_delta']:+d}", ex)
            else:
                cells = ("—", "—", "—", "")
            out.append(f"| {row['label']} | {row['cer_num']:.2%} | {row['wer_num']:.2%} | " + " | ".join(str(c) for c in cells) + " |")
        g = run["generic"]
        out.append("")
        out.append(f"對照 (不套 fix_meeting_terms、不給詞彙)：CER {g['cer_num']:.2%}、WER {g['wer_num']:.2%}")
        raw = [r for r in run["rows"] if "wer_raw" in r]
        if raw:
            out.append("原始 (數字寫法不統一，同事若沒做正規化就是這個)：" + "；".join(
                f"{r['stage']} CER {r['cer_raw']:.2%}、WER {r['wer_raw']:.2%}" for r in raw if r["stage"] in ("S0", "S3")))
        out.append("")
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", nargs=3, action="append", required=True, metavar=("E2E_JSON", "LIVE_ASR_JSON", "FIXTURE"))
    ap.add_argument("--polish", action="store_true", help="另算 MacBERT 快修 (套在 S3 上；Pi 閒置時才跑)")
    ap.add_argument("--out", default=None, help="寫出 <out>.json 與 <out>.md")
    ap.add_argument("--lang-num-norm", action="store_true",
                    help="(P153) fr／es／ms／ar、(P162) ko、(P164) ja／yue 用該語系的數字寫法統一 (scoring.lang_num_norm)，ko／ja／zh／yue 去掉參考稿「(拉丁字)」；預設照原本一律 en_num_norm")
    args = ap.parse_args()
    runs = [score_run(*r, polish=args.polish, lang_norm=args.lang_num_norm) for r in args.run]
    md = to_markdown(runs)
    print(md)
    if args.out:
        with open(args.out + ".json", "w", encoding="utf-8") as f:
            json.dump(runs, f, ensure_ascii=False, indent=1)
        with open(args.out + ".md", "w", encoding="utf-8") as f:
            f.write(md + "\n")


if __name__ == "__main__":
    main()
