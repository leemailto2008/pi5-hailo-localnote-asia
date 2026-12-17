"""P188：即時稿引擎退路稽核。找 e2e_*.json／status*.json 的 metrics，看 stt_engine 有沒有「錄音中跑了 CPU 辨識」。

usage: python3 tools/e2e/engine_audit.py <根目錄…> [--fixtures tools/e2e/fixtures] [--json out.json] [--strict]
  --strict：有「錯」回 1，否則 0。--json：另存 JSON (stdout 照印 Markdown 表)。
  P214：根目錄全都不能用 (不存在、不是目錄)，或一個 e2e_*.json／status*.json 都沒找到時，stderr 寫原因；加 --strict 結束碼 2
    (CI 不把「什麼都沒掃到」當乾淨)，沒加照舊 0。根目錄參數含 * ? [ 而且路徑不存在時自己 glob 展開 (audit_common.expand_roots，
    Windows 的 cmd／PowerShell 不展開)。根目錄要給資料夾 (同 punct_audit.usable_roots)。

背景：12-14 .229 阿拉伯文藍牙 30 分 (即時 qwen06、輪流模式) 有 8 片 Qwen3-ASR 失敗後經 speech_to_text 退到 CPU faster-whisper small，
違反 CLAUDE.md 重點一。產品已修 (voice_pipeline._live_npu_fallback：只試 Hailo Whisper，不行就略過這片)，這支工具抓舊資料或回歸。

取欄位：頂層 "metrics" (dict) 的 stt_engine、live_asr、asr_language、record_source；metrics 裡沒有 stt_engine 時，也看頂層同名欄位。
  掃 e2e_*.json 和 status*.json；略過的目錄照 audit_common.SKIP_DIRS (.git、.cc_scratch、__pycache__、pt_tmp*、node_modules)，
  用 audit_common.walk。根目錄重疊 (runs runs/sub) 或 symlink 指到同一個檔：照 os.path.realpath 去重，同一個檔只算一次 (P214)。
  讀檔用 utf-8-sig (容許 BOM)。壞 JSON、空檔、不是物件、沒有 metrics 或沒有 stt_engine → 跳過並計數。
語系 (P214，只供新舊版逐檔比對、表上顯示，不影響判定)：直接呼叫 punct_audit.detect_lang (metrics.asr_language → fixture 檔的 lang 欄／
  fixture 名稱 → 檔名 (含 e2e_<N>min.json → zh) → 目錄已知樣式)；--json 每份檔帶 path (實際路徑，用 /)、file、lang、lang_source，
  asr_language 照舊記原值。
stt_engine 拆法：多引擎時是「名稱 N 段、名稱 N 段」(SttCombo.describe)；單一引擎沒有「N 段」，整串當一個引擎、段數記 None (表上顯示 1*，不是真實段數)。
  名稱裡有「、」(例如舊字串) 時只在「 N 段」後面的「、」切。
分類 (依序，第一個符合的)：
  略過     以「略過」開頭 (voice_pipeline.LIVE_SKIP_LABEL)
  NPU      含 Hailo 或 NPU (Hailo Whisper，包含「NPU；Qwen3-ASR 這片失敗」那種退路)
  SenseVoice／Qwen3-ASR (名稱含 SenseVoice／Qwen)
  CPU 辨識 含 faster-whisper 或 CPU (沒被前面抓走的)
  其他     都不是 (不影響判定)
判定：live_asr 是 sensevoice／qwen06／qwen17 卻有 CPU 辨識 → 錯；有略過 → 提醒；live_asr 是 whisper (或沒寫) 有 CPU 辨識 → 列出 (不算錯)；其他 → 正常。
Mac 上沒有真的 e2e json：只用合成資料測過，未用真實資料驗證；未在 Windows／Pi 驗證。
"""
import argparse
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import audit_common  # noqa: E402
import punct_audit  # noqa: E402
from punct_audit import EXCLUDE_DIRS  # noqa: E402,F401  (舊名，留著給外部 import)

CATS = ("npu", "sensevoice", "qwen", "skip", "cpu", "other")
CAT_NAMES = {"npu": "NPU Whisper", "sensevoice": "SenseVoice", "qwen": "Qwen3-ASR", "skip": "略過", "cpu": "CPU 辨識", "other": "其他"}
LIVE_CPU_ENGINES = ("sensevoice", "qwen06", "qwen17")
_SEG = re.compile(r"\s(\d+)\s*段(?:、|$)")


def split_engines(s):
    """stt_engine 字串 → [(引擎說明, 段數 or None)]。"""
    s = (s or "").strip()
    if not s:
        return []
    out, pos = [], 0
    for m in _SEG.finditer(s):
        name = s[pos:m.start()].strip()
        if name:
            out.append((name, int(m.group(1))))
        pos = m.end()
    rest = s[pos:].strip("、 ")
    if rest:
        out.append((rest, None))
    return out


def classify(name):
    if name.startswith("略過"):
        return "skip"
    if "Hailo" in name or "NPU" in name:
        return "npu"
    if "SenseVoice" in name:
        return "sensevoice"
    if "Qwen" in name:
        return "qwen"
    if "faster-whisper" in name or "CPU" in name:
        return "cpu"
    return "other"


def counts_for(engines):
    c = {k: 0 for k in CATS}
    for name, n in engines:
        c[classify(name)] += 1 if n is None else n
    return c


def judge(live, counts):
    """(判定, 說明)。"""
    live = (live or "").strip().lower()
    if counts["cpu"] and live in LIVE_CPU_ENGINES:
        return "錯", f"即時稿設定 {live} 卻有 {counts['cpu']} 段 CPU 辨識"
    if counts["skip"]:
        return "提醒", f"{counts['skip']} 段略過 (引擎失敗且 NPU 不能用)"
    if counts["cpu"]:
        return "列出", f"{counts['cpu']} 段 CPU 辨識 (Whisper 即時稿，目前不算錯)"
    return "正常", ""


def find_files(roots, exclude=audit_common.SKIP_DIRS):
    """[(根目錄, 相對路徑 (用 /))]：e2e_*.json 和 status*.json；目錄名符合 exclude 的整個略過 (audit_common.walk)。
    P214：同一個實際檔案 (realpath) 只收一次 (根目錄重疊、symlink)，留第一次遇到的。"""
    out, seen = [], set()
    for root in roots:
        for dp, fns in audit_common.walk(root, exclude):
            for fn in fns:
                if fn.endswith(".json") and (fn.startswith("e2e_") or fn.startswith("status")):
                    full = os.path.join(dp, fn)
                    real = os.path.realpath(full)
                    if real in seen:
                        continue
                    seen.add(real)
                    out.append((root, os.path.relpath(full, root).replace(os.sep, "/")))
    return out


def _field(data, m, key):
    v = m.get(key) if isinstance(m, dict) else None
    if v is None:
        v = data.get(key)
    return v


def audit(roots, fixtures=None):
    """fixtures：fixture 資料夾 (或有 .get 的物件)；給了，語系判斷先讀 fixture 檔的 lang 欄 (同 punct_audit)。"""
    fxs = audit_common.Fixtures(fixtures) if isinstance(fixtures, (str, os.PathLike)) else fixtures
    rows, skipped = [], {}

    def skip(reason):
        skipped[reason] = skipped.get(reason, 0) + 1

    for root, rel in find_files(roots):
        try:
            with open(os.path.join(root, *rel.split("/")), encoding="utf-8-sig") as f:
                data = json.load(f)
        except OSError:
            skip("unreadable")
            continue
        except ValueError:
            skip("bad_json")
            continue
        if not isinstance(data, dict):
            skip("not_object")
            continue
        m = data.get("metrics")
        if not isinstance(m, dict) and not isinstance(data.get("stt_engine"), str):
            skip("no_metrics")
            continue
        eng = _field(data, m, "stt_engine")
        if not isinstance(eng, str) or not eng.strip():
            skip("no_stt_engine")
            continue
        engines = split_engines(eng)
        counts = counts_for(engines)
        live = _field(data, m, "live_asr")
        live = live if isinstance(live, str) else ""
        verdict, why = judge(live, counts)
        root_name = os.path.basename(os.path.abspath(root))
        lang, lang_src = punct_audit.detect_lang(data, rel, root_name, fxs)
        rows.append({"file": f"{root_name}/{rel}", "path": str(root).replace(os.sep, "/").rstrip("/") + "/" + rel,
                     "lang": lang, "lang_source": lang_src, "live_asr": live,
                     "asr_language": str(_field(data, m, "asr_language") or ""),
                     "record_source": str(_field(data, m, "record_source") or ""),
                     "engines": [{"name": n, "segments": k, "category": classify(n)} for n, k in engines],
                     "counts": counts, "verdict": verdict, "why": why})
    tally = {v: sum(1 for r in rows if r["verdict"] == v) for v in ("錯", "提醒", "列出", "正常")}
    return {"files": rows, "skipped": skipped, "skipped_total": sum(skipped.values()), "tally": tally}


def strict_hit(result):
    return result["tally"]["錯"] > 0


def _cell(v):
    """P214：Markdown 表格的一格：| 換成 ／、換行和其他空白字元 (含 CR) 換成空白，資料裡的值不會撐破表格。"""
    return re.sub(r"\s", " ", str(v)).replace("|", "／")


def render(result):
    L = ["| 檔案 | 即時引擎設定 | 語系 | 收音 | 各類段數 | 判定 |", "|---|---|---|---|---|---|"]
    for r in result["files"]:
        c = r["counts"]
        cells = "、".join(f"{CAT_NAMES[k]} {c[k]}" for k in CATS if c[k]) or "無"
        v = r["verdict"] + (f"（{r['why']}）" if r["why"] else "")
        L.append(f"| {_cell(r['file'])} | {_cell(r['live_asr'] or '?')} | {_cell(r['asr_language'] or '?')} | "
                 f"{_cell(r['record_source'] or '?')} | {cells} | {_cell(v)} |")
    t = result["tally"]
    L.append(f"| **合計 ({len(result['files'])} 份)** | | | | | 錯 {t['錯']}、提醒 {t['提醒']}、列出 {t['列出']}、正常 {t['正常']} |")
    L.append("")
    L.append(f"跳過 {result['skipped_total']} 份" + (f"：{result['skipped']}" if result["skipped"] else ""))
    return "\n".join(L)


def main(argv=None):
    ap = argparse.ArgumentParser(description="即時稿引擎退路稽核 (有沒有錄音中跑 CPU 辨識)")
    ap.add_argument("roots", nargs="+", help="要遞迴找 e2e_*.json／status*.json 的資料夾 (含 * ? [ 且路徑不存在時自己 glob 展開)")
    ap.add_argument("--fixtures", default=os.path.join(HERE, "fixtures"), help="fixture 資料夾 (讀 lang 欄判語系；預設 tools/e2e/fixtures)")
    ap.add_argument("--json", dest="json_out")
    ap.add_argument("--strict", action="store_true", help="有「錯」結束碼 1；沒有可用的根目錄或 0 份檔結束碼 2")
    a = ap.parse_args(argv)
    dirs = punct_audit.usable_roots(a.roots)     # P214：展開萬用字元、不存在／不是目錄的寫 stderr
    result = audit(dirs, a.fixtures if os.path.isdir(a.fixtures) else None)
    print(render(result))
    if a.json_out:
        with open(a.json_out, "w", encoding="utf-8", newline="\n") as f:
            json.dump(result, f, ensure_ascii=False, indent=1)
    empty = punct_audit.no_files_reason(dirs, len(result["files"]) + result["skipped_total"], "e2e_*.json／status*.json")
    if empty:
        print(("錯誤：" if a.strict else "警告：") + empty + ("（--strict：結束碼 2）" if a.strict else ""), file=sys.stderr)
        if a.strict:
            return 2
    return 1 if a.strict and strict_hit(result) else 0


if __name__ == "__main__":
    for st in (sys.stdout, sys.stderr):
        if hasattr(st, "reconfigure"):
            st.reconfigure(encoding="utf-8")
    sys.exit(main())
