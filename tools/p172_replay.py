# -*- coding: utf-8 -*-
"""P172：粵語的繫詞「系」換回「係」(code_dispatcher/yue_colloquial)，改前／改後各跑一次，列出輸出不同的段落。
只讀檔；不用 LLM、不用 NPU、不改任何東西。預設只印檔名、段號、語系、長度、改了幾個字，加 --show-text 才印內容 (前後 30 字)。

改前＝原本的後處理 (OpenCC s2twp＋台灣用字修正)；改後＝同一段再過 yue_colloquial.fix_for_language。這一步是加在最後的，
所以改前就是「不做這一步」，同一個樹裡就能跑，不用 checkout。

語系 (每個檔各自判斷，--lang 可以整批指定)：
  *.live_asr.json／*.live_whisper.json 的 "language"；高精度稿結果、e2e 報告的 "asr_language" (最上層或 metrics 裡)；
  都沒有就當 auto。
  yue 一律換；zh、ja、ko、en 等其他語系一律不換 (應該 0 段不同)；
  auto 照產品的 yue_colloquial.auto_reason 判斷 (P172b)：每一段各自看，≤ 60 個漢字的短段要 2 個粵語專用字
  (SenseVoice 標 <|yue|> 的片 1 個)，長段要 3 個而且佔漢字 1%。「依據」欄：yue／auto 密度／auto 標記。
  產品在 auto 時只逐片 (即時稿)、逐句 (高精度稿) 判斷，不會拿整份稿判斷；這裡的「稿」「紀要」是整份當一段，
  用長段門檻，只是估計 (P172 時這裡用「有 1 個就算」，中文 night9_m30 因雜訊的 1 個「囉」整份被改，產品其實不會)。

資料 (檔或資料夾，資料夾遞迴；*.json／*.jsonl／*.txt／*.md)，同一種類相同的文字只算一次：
  片    即時切片：SenseVoice 原始輸出 (src＝sv 的 text)、Qwen3-ASR 原始輸出 (qraw) → s2twp；Whisper 的 wtext 照用
  句    高精度稿的 sentences[].text
  稿    key 是 transcript／transcript_live／text 的字串 (不含切片)；*.txt 整份
  段    即時翻譯的 src (送翻譯前的即時稿段落)
  紀要  key 是 minutes／summary 的字串、*.md 整份。產品不改紀要本身；這裡數的是「紀要照抄了幾個系」，
        真的效果要用改後的逐字稿重出紀要才知道。
  已經存下來的逐字稿、句子是改前的版本出的，再跑一次就是改後會變的地方。

用法 (repo 根目錄，用 app 的 venv：要能 import code_dispatcher 和 opencc)：
  python3 tools/p172_replay.py <資料夾或檔…> [--lang yue] [--show 30] [--show-text] [--json out.json]
  python3 tools/p172_replay.py --self-test
讀不了的檔列在 stderr，最後回傳 1。未在 Windows／Pi 驗證 (encoding 都明確指定 UTF-8、路徑輸出統一用 /)。
"""
import argparse
import collections
import json
import os
import sys
import tempfile
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "code_dispatcher"), ROOT]
sys.modules.setdefault("config", types.SimpleNamespace(DATA_DIR=os.path.join(ROOT, "tests", "_tmp_data"),
                                                       WHISPER_MODEL_SIZE="small", WHISPER_DEVICE="cpu",
                                                       WHISPER_COMPUTE_TYPE="int8", DEFAULT_TTS_VOICE="x"))
import summary_utils as su  # noqa: E402
import yue_colloquial as yc  # noqa: E402

KINDS = ("片", "句", "稿", "段", "紀要")
TEXT_KEYS = {"transcript": "稿", "transcript_live": "稿", "text": "稿", "minutes": "紀要", "summary": "紀要"}
LANG_KEYS = ("language", "asr_language")


# ---------- 收資料
def norm(p):
    return p.replace("\\", "/")


def file_language(obj):
    """檔裡記的語音語系：最上層或 metrics 裡的 language／asr_language；沒有回 None。"""
    if not isinstance(obj, dict):
        return None
    for d in (obj, obj.get("metrics") if isinstance(obj.get("metrics"), dict) else {}):
        for k in LANG_KEYS:
            v = d.get(k)
            if isinstance(v, str) and v.strip():
                return v.strip()
    return None


def slice_text(s):
    """一個即時切片在即時稿裡的文字 (改前)。"""
    if not isinstance(s, dict):
        return ""
    if isinstance(s.get("qraw"), str) and s["qraw"].strip():
        return su.to_taiwan_traditional(s["qraw"])
    if s.get("src") == "sv" and isinstance(s.get("text"), str) and s.get("use") != "whisper":
        return su.to_taiwan_traditional(s["text"])
    v = s.get("wtext")
    return v if isinstance(v, str) else ""


def slice_tag(s):
    """SenseVoice 對這一片標的語言 (同產品：改用 Whisper 文字的片、Qwen3-ASR、Whisper 沒有標記)。"""
    if not isinstance(s, dict) or s.get("src") != "sv" or s.get("use") == "whisper" or (isinstance(s.get("qraw"), str) and s["qraw"].strip()):
        return ""
    return s.get("lang") if isinstance(s.get("lang"), str) else ""


def _walk(obj, out):
    """(種類, 段號, 文字)：slices 不在這裡收。"""
    def walk(o, path):
        if isinstance(o, dict):
            for k, v in o.items():
                if k == "slices":
                    continue
                if k == "sentences" and isinstance(v, list):
                    for i, s in enumerate(v):
                        if isinstance(s, dict) and isinstance(s.get("text"), str) and s["text"].strip():
                            out.append(("句", f"{path}sentences[{i}]", s["text"]))
                    continue
                if k == "src" and "out" in o and isinstance(v, str) and v.strip():
                    out.append(("段", f"{path}src", v))
                elif k in TEXT_KEYS and isinstance(v, str) and v.strip():
                    out.append((TEXT_KEYS[k], f"{path}{k}", v))
                else:
                    walk(v, f"{path}{k}.")
        elif isinstance(o, list):
            for i, v in enumerate(o):
                walk(v, f"{path}{i}.")
    walk(obj, "")


def collect(paths, lang_override=None):
    """[(種類, 檔名, 段號, 語系, 文字)] 與讀不了的檔數；同一種類、同一語系相同的文字只留第一次。"""
    files = []
    for p in paths:
        if os.path.isdir(p):
            for d, dirs, names in os.walk(p):
                dirs.sort()
                files += [os.path.join(d, n) for n in sorted(names)]
        elif os.path.isfile(p):
            files.append(p)
        else:
            print(f"略過 {norm(p)}：沒有這個檔", file=sys.stderr)
    seen, out, bad = set(), [], 0

    def add(kind, name, k, lang, text, sv_lang=""):
        key = (kind, lang, text, sv_lang)
        if key not in seen:
            seen.add(key)
            out.append((kind, name, k, lang, text, sv_lang))
    for fp in files:
        if not fp.endswith((".json", ".jsonl", ".txt", ".md")):
            continue
        name = norm(fp)
        try:
            with open(fp, encoding="utf-8-sig") as f:
                text = f.read()
            if fp.endswith((".txt", ".md")):
                if text.strip():
                    add("紀要" if fp.endswith(".md") else "稿", name, "整份", lang_override or "auto", text)
                continue
            if not text.strip():
                continue
            if fp.endswith(".jsonl"):
                objs = []
                for line in text.splitlines():
                    if line.strip():
                        objs.append(json.loads(line))
            else:
                objs = [json.loads(text)]
        except (OSError, ValueError) as e:          # UnicodeDecodeError、JSONDecodeError 都是 ValueError
            print(f"讀不了 {name}：{type(e).__name__}: {e}", file=sys.stderr)
            bad += 1
            continue
        for o in objs:
            lang = lang_override or file_language(o) or "auto"
            slices = o.get("slices") if isinstance(o, dict) else None
            if isinstance(slices, list):
                for i, s in enumerate(slices):
                    t = slice_text(s)
                    if t.strip():
                        add("片", name, i, lang, t, slice_tag(s))
            units = []
            _walk(o, units)
            for kind, k, t in units:
                add(kind, name, k, lang, t)
    return out, bad


# ---------- 比較
def run(paths, lang=None, show=30, show_text=False, json_out=None):
    units, bad = collect(paths, lang)
    stat = collections.defaultdict(collections.Counter)      # (種類, 語系) → n／diff／chars
    diffs = []
    for kind, name, k, lg, old, sv_lang in units:
        why = yc.yue_reason(old, lg, sv_lang)
        new = yc.fix_for_language(old, lg, sv_lang)
        s = stat[(kind, lg)]
        s["n"] += 1
        s["xi"] += old.count("系")
        s["judged"] += bool(why)
        if new != old:
            n = sum(a != b for a, b in zip(old, new))
            s["diff"] += 1
            s["chars"] += n
            diffs.append({"kind": kind, "file": name, "seg": k, "lang": lg, "why": why, "len": len(old), "changed": n, "old": old, "new": new})
    print("| 種類 | 語系 | 比了幾段 | 判成粵語 | 有「系」的字數 | 輸出不同 | 改了幾個字 |\n|---|---|---|---|---|---|---|")
    for (kind, lg) in sorted(stat, key=lambda x: (KINDS.index(x[0]), x[1])):
        s = stat[(kind, lg)]
        print(f"| {kind} | {lg} | {s['n']} | {s['judged']} | {s['xi']} | {s['diff']} | {s['chars']} |")
    by_lang = collections.Counter()
    for (kind, lg), s in stat.items():
        by_lang[lg] += s["diff"]
    print("\n語系合計：" + "、".join(f"{lg} {by_lang[lg]} 段不同" for lg in sorted(by_lang)) if by_lang else "\n沒有可比的段落")
    for d in diffs[:show]:
        print(f"- [{d['kind']}] {d['file']} 段 {d['seg']}：{d['lang']}，依據 {d['why']}，{d['len']} 字，改 {d['changed']} 個字")
        if show_text:
            i = next(i for i, (x, y) in enumerate(zip(d["old"], d["new"])) if x != y)
            print(f"    改前：…{d['old'][max(0, i - 30):i + 31]}…\n    改後：…{d['new'][max(0, i - 30):i + 31]}…".replace("\r", "").replace("\n", " "))
    if len(diffs) > show:
        print(f"- 另有 {len(diffs) - show} 段 (--show 調整)")
    if bad:
        print(f"\n讀不了 {bad} 個檔 (見 stderr)")
    if json_out:
        keep = diffs if show_text else [{k: v for k, v in d.items() if k not in ("old", "new")} for d in diffs]
        with open(json_out, "w", encoding="utf-8", newline="\n") as f:
            json.dump({"stat": {f"{k}|{lg}": dict(v) for (k, lg), v in stat.items()}, "diffs": keep}, f, ensure_ascii=False, indent=1)
            f.write("\n")
        print(f"\n寫出 {norm(json_out)}" + ("" if show_text else " (不含內容；加 --show-text 才寫)"))
    return stat, diffs, bad


_ZH_LONG = "今天討論訂單與交期的安排，倉庫下週盤點，品保部負責追蹤。" * 20          # 長的中文稿 (500 多個漢字，沒有專用字)
SELF_TEST = {
    "yue.live_asr.json": {"language": "yue", "slices": [
        {"src": "sv", "text": "第一件事系网上订书系统", "lang": "<|yue|>"},
        {"src": "sv", "text": "个系统停咗九十分钟", "lang": "<|yue|>"},
        {"eng": "qwen06", "qraw": "系咪漏咗佢哋呀", "wtext": "系咪漏咗佢哋呀"}]},
    "zh.live_asr.json": {"language": "zh", "slices": [{"src": "sv", "text": "他系我朋友，电机系的系主任", "lang": "<|zh|>"}]},
    "auto.live_asr.json": {"language": "auto", "slices": [
        {"src": "sv", "text": "佢系我朋友", "lang": "<|yue|>"},                       # 1 個專用字＋標 yue：換 (auto 標記)
        {"src": "sv", "text": "固固固固啰，管理系练系统", "lang": "<|zh|>"},            # 雜訊 1 個「囉」：不換
        {"eng": "qwen06", "qraw": "系咪漏咗", "wtext": "系咪漏咗"}]},                    # Qwen 沒有標記、1 個：不換
    "auto_refine.json": {"asr_language": "auto", "transcript": _ZH_LONG + "固固固固囉，管理系練系統" + _ZH_LONG,   # m30 那種：整份不換
                         "sentences": [{"text": "佢系我朋友嚟㗎。"}, {"text": "佢系我朋友。"}, {"text": "他是電機系的學生。"}]},
    "ja_report.json": {"metrics": {"asr_language": "ja"}, "transcript": "この系統は理系向けです。"},
    "minutes.md": "## 決議\n- 系統要換，佢系負責人，佢哋嚟跟。\n",                  # 短的整份：2 個以上才算
}


def self_test():
    with tempfile.TemporaryDirectory(prefix="p172_replay_") as d:
        for n, v in SELF_TEST.items():
            with open(os.path.join(d, n), "w", encoding="utf-8") as f:
                f.write(v if isinstance(v, str) else json.dumps(v, ensure_ascii=False))
        with open(os.path.join(d, "broken.json"), "w", encoding="utf-8") as f:
            f.write("{not json")
        stat, diffs, bad = run([d], show_text=True)
        got = {(os.path.basename(x["file"]), x["kind"], x["seg"], x["why"]) for x in diffs}
        want = {("yue.live_asr.json", "片", 0, "yue"), ("yue.live_asr.json", "片", 2, "yue"),
                ("auto.live_asr.json", "片", 0, "auto 標記"),
                ("auto_refine.json", "句", "sentences[0]", "auto 密度"),
                ("minutes.md", "紀要", "整份", "auto 密度")}
        assert got == want, got
        assert not any(x["lang"] in ("zh", "ja") for x in diffs) and bad == 1
        assert stat[("片", "zh")]["n"] == 1 and stat[("片", "zh")]["diff"] == 0
        assert stat[("稿", "auto")]["judged"] == 0                                          # m30 那種整份稿不判成粵語
        # 改後的做法和產品的即時稿一致 (voice_pipeline.speech_to_text_live 包的那一層)
        new = {x["seg"]: x["new"] for x in diffs if x["file"].endswith("yue.live_asr.json")}
        assert new == {0: "第一件事係網上訂書系統", 2: "係咪漏咗佢哋呀"}, new
        assert new[0] == product_live("第一件事系网上订书系统", "yue")
        assert product_live("佢系我朋友", "auto", "<|yue|>") == "佢係我朋友"
        assert product_live("固固固固啰，管理系练系统", "auto", "<|zh|>") == su.to_taiwan_traditional("固固固固啰，管理系练系统")
        assert product_live("他系我朋友，电机系的系主任", "zh") == su.to_taiwan_traditional("他系我朋友，电机系的系主任")
        _, diffs2, _ = run([os.path.join(d, "zh.live_asr.json")], lang="yue", show=0)       # --lang 整批指定
        assert len(diffs2) == 1
    print("\nself-test OK")


def product_live(raw, language, sv_lang="<|yue|>"):
    """產品的即時稿 (voice_pipeline.speech_to_text_live，SenseVoice 換成假的、照 sv_worker 轉繁體)：確認改後的做法和產品一致。"""
    import numpy as np
    import sv_worker as svw
    import voice_pipeline as vp
    real = svw.sv_worker.transcribe
    svw.sv_worker.transcribe = lambda a, language="": {"text": su.to_taiwan_traditional(raw), "raw_text": raw, "lang": sv_lang,
                                                       "emotion": "", "tokens": [], "timestamps": []}
    try:
        return vp.speech_to_text_live(np.zeros(16000, dtype=np.float32), "sensevoice", language=language)
    finally:
        svw.sv_worker.transcribe = real


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("paths", nargs="*")
    ap.add_argument("--lang", default=None, help="整批當成這個語系 (預設：每個檔用自己記的語系，沒記的當 auto)")
    ap.add_argument("--show", type=int, default=30, help="最多列幾段 (預設 30)")
    ap.add_argument("--show-text", action="store_true", help="連內容一起印 (真實會議的內容會出現在畫面上、寫進 --json)")
    ap.add_argument("--json", default=None, help="完整結果寫成 JSON")
    ap.add_argument("--self-test", action="store_true", help="合成的小資料，證明腳本能跑")
    a = ap.parse_args(argv)
    for st in (sys.stdout, sys.stderr):          # Windows 的 cp950 印不出外語
        if hasattr(st, "reconfigure"):
            st.reconfigure(encoding="utf-8")
    if a.self_test:
        self_test()
        return 0
    if not a.paths:
        ap.error("要給資料路徑")
    _stat, _diffs, bad = run(a.paths, a.lang, a.show, a.show_text, a.json)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
