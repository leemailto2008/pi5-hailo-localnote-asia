#!/usr/bin/env python3
"""LocalNote HIL 自測套件：依序跑多個長度的測試會議，套用門檻 (thresholds.json)，輸出 JSON / Markdown / JUnit XML。

usage (在 Pi 上，app 閒置時):
  run_suite.py --minutes 1 3                      # quick (CI 每次)
  run_suite.py --minutes 1 3 5 10 15 30           # full (nightly)
  run_suite.py --minutes 5 --allow-bypass         # 只測錄音 + STT
  run_suite.py --en en_short en_long              # 英文會議（fixtures/meeting_<name>.json）
  run_suite.py --en en_30min                       # 英文長會議 (meeting_gen_en.py＋gen_test_audio.py --lang en)
  run_suite.py --en yue_short ko_short --dry-run   # 只列出會跑的案例，不錄音
  run_suite.py --minutes 5 --play-sink alsa_output.usb-X --source alsa_input.usb-X   # 聲學：實體喇叭→麥克風
exit code：任一門檻失敗 → 1 (--no-fail 時一律 0)
"""
import argparse
import datetime
import hashlib
import json
import os
import sys
import time
from xml.sax.saxutils import quoteattr

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import audio_level  # noqa: E402
import e2e      # noqa: E402
import scoring  # noqa: E402


def case_specs(minutes, en, fixtures_dir, data_dir):
    """組出要跑的案例。數字長度對應 meeting_<N>min.*；英文名稱對應 meeting_<name>.*。
    英文案例的門檻長度取 fixture 內的 minutes（例如 en_short 為 2.1，門檻查表以 f"{minutes:g}" 為鍵）。"""
    specs = []
    for m in minutes:
        specs.append({"label": f"{m:g}min", "title": f"{m:g} 分", "minutes": m,
                      "fixture": os.path.join(fixtures_dir, f"meeting_{m:g}min.json"),
                      "wav": os.path.join(data_dir, f"meeting_{m:g}min.wav")})
    for name in en:
        fx = os.path.join(fixtures_dir, f"meeting_{name}.json")
        with open(fx, encoding="utf-8") as f:
            meta = json.load(f)
        mins = float(meta["minutes"])
        lang_name = {"en": "英文", "fr": "法文", "ja": "日文", "es": "西班牙文", "ar": "阿拉伯文", "ms": "馬來文",
                     "yue": "粵語", "ko": "韓文", "pt": "葡萄牙文", "it": "義大利文", "de": "德文"}.get(meta.get("lang", "en"), meta.get("lang", ""))
        specs.append({"label": name, "title": f"{lang_name} {name}", "minutes": mins,
                      "fixture": fx, "wav": os.path.join(data_dir, f"meeting_{name}.wav")})
    return specs


def dry_run_lines(specs):
    """--dry-run 的清單：每個案例一行。「評分」是 e2e.score_transcript 傳給 scoring 的語系 (預設＝不傳)。"""
    out = []
    for sp in specs:
        with open(sp["fixture"], encoding="utf-8") as f:
            fx = json.load(f)
        out.append(f"{sp['label']} ｜{sp['title']}｜{sp['minutes']:g} 分｜語系 {fx.get('lang') or 'zh'}｜評分 {e2e.score_lang(fx) or '預設'}｜"
                   f"{sp['fixture']}｜{sp['wav']}{'' if os.path.exists(sp['wav']) else ' (缺音檔)'}".replace("\\", "/"))
    return out


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def write_junit(path, cases):
    total = sum(len(c["checks"]) for c in cases)
    fails = sum(sum(not k["passed"] for k in c["checks"]) for c in cases)
    out = ['<?xml version="1.0" encoding="UTF-8"?>', f'<testsuites name="localnote-e2e" tests="{total}" failures="{fails}">']
    for c in cases:
        nf = sum(not k["passed"] for k in c["checks"])
        out.append(f'  <testsuite name="e2e.{c["minutes"]:g}min" tests="{len(c["checks"])}" failures="{nf}" time="{c.get("total_s", 0)}">')
        for k in c["checks"]:
            out.append(f'    <testcase classname="e2e.{c["minutes"]:g}min" name={quoteattr(k["check"])}>')
            if not k["passed"]:
                msg = "value=%s limit=%s" % (k["value"], k["limit"])
                out.append(f'      <failure message={quoteattr(msg)}/>')
            out.append("    </testcase>")
        out.append("  </testsuite>")
    out.append("</testsuites>")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(out) + "\n")


def write_markdown(path, cases, meta):
    L = [f"# LocalNote e2e 報告 · {meta['started']}", "", f"- 主機：{meta['host']}　commit：{meta.get('commit') or '-'}", ""]
    L += ["| 長度 | 結果 | CER | CER（不計數字寫法） | 逐字稿事實 | 總結事實 | 議題覆蓋 | summary 延遲 | 即時稿引擎段數 | 錄音 CPU | 最高溫 | RAM 峰值 |",
          "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for c in cases:
        r = c.get("result") or {}
        t, s, res = r.get("transcript_eval") or {}, r.get("summary_eval") or {}, r.get("resources") or {}
        ok = "✅" if all(k["passed"] for k in c["checks"]) else "❌"
        n_all = r.get('stt_npu_chunks', 0) + r.get('stt_cpu_chunks', 0) + r.get('stt_sv_chunks', 0) + r.get('stt_qwen_chunks', 0)
        npu = (f"Qwen3-ASR {r['stt_qwen_chunks']}/{n_all}" if r.get('stt_qwen_chunks')
               else f"SenseVoice {r['stt_sv_chunks']}/{n_all}" if r.get('stt_sv_chunks') else f"{r.get('stt_npu_chunks', 0)}/{n_all}")
        rr = s.get('recap_recall', '-') if s.get('recap_recall_rel') is None else f"{s.get('recap_recall')} (逐字稿內 {s.get('recap_recall_rel')})"
        cn = t.get("cer_num")
        L.append(f"| {c['title']} | {ok} | {t.get('cer', '-')} | {'-' if cn is None else cn} | {t.get('fact_recall', '-')} | {rr} | "
                 f"{s.get('topic_coverage', '-')} | {r.get('summary_latency_s', '-')} s | {npu} | {res.get('rec_cpu_avg', '-')}% | "
                 f"{res.get('cpu_temp_max', '-')} °C | {res.get('ram_peak_mb', '-')} MB |")
    for c in cases:
        bad = [k for k in c["checks"] if not k["passed"]]
        if bad:
            L += ["", f"## ❌ {c['title']} 失敗項目", ""] + [f"- `{k['check']}`：{k['value']}（門檻 {k['limit']}）" for k in bad]
            errs = (c.get("result") or {}).get("errors") or []
            if errs:
                L += ["", "app log 錯誤（前 5 筆）：", ""] + [f"    {e}" for e in errs[:5]]
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", nargs="+", type=float, default=None, help="數字長度案例；只給 --en 時不預設跑 1 3")
    ap.add_argument("--en", nargs="+", default=[], choices=["en_short", "en_long", "en_10min", "en_30min", "en_60min",
                                                            "fr_short", "ja_short", "es_short", "ar_short", "ms_short", "yue_short", "ko_short",
                                                            "pt_short", "it_short", "de_short",
                                                            "yue_talk"],
                    help="外語測試會議 (英文 en_short／en_long；12-06 起英文長會議 en_<分>min (meeting_gen_en)；"
                         "12-02 起 en_short 的翻譯版：法 fr_short、日 ja_short、西 es_short、阿 ar_short、馬來 ms_short、粵 yue_short、韓 ko_short、葡 pt_short、義 it_short、德 de_short；另一場口語粵語 yue_talk)")
    ap.add_argument("--data", default=os.environ.get("LN_E2E_DATA", "/home/pi/ln_e2e/data"), help="測試 WAV 目錄")
    ap.add_argument("--fixtures", default=os.path.join(HERE, "fixtures"))
    ap.add_argument("--thresholds", default=os.path.join(HERE, "thresholds.json"))
    ap.add_argument("--out", default=None, help="報告目錄 (預設 ./e2e_reports/<timestamp>)")
    ap.add_argument("--junit", default=None)
    ap.add_argument("--allow-bypass", action="store_true")
    ap.add_argument("--no-fail", action="store_true")
    ap.add_argument("--gap", type=float, default=15.0, help="案例間等待秒數 (讓 NPU 釋放)")
    ap.add_argument("--play-sink", default=None, help="聲學模式：播放用的 PipeWire sink (與 --source 一起給)")
    ap.add_argument("--source", default=None, help="聲學模式：app 錄音用的 PipeWire source")
    ap.add_argument("--feed-file", action="store_true", help="檔案直送：app 直接讀 wav，不經 PipeWire (每場輸入逐樣本相同；見 e2e.py)")
    ap.add_argument("--dry-run", action="store_true", help="只列出會跑的案例 (fixture、音檔、語系)，不錄音、不連 app")
    a = ap.parse_args()
    e2e.exit_on_sigterm()
    try:
        e2e.routing(a.play_sink, a.source, "x.wav" if a.feed_file else None)
    except ValueError as e:
        ap.error(str(e))
    started = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    minutes = a.minutes if a.minutes is not None else ([] if a.en else [1, 3])
    specs = case_specs(minutes, a.en, a.fixtures, a.data)
    if not specs:
        ap.error("沒有案例可跑：請給 --minutes 或 --en")
    if a.dry_run:
        for line in dry_run_lines(specs):
            print(line)
        sys.exit(0)
    out = a.out or os.path.join(os.getcwd(), "e2e_reports", datetime.datetime.now().strftime("%Y%m%d_%H%M%S"))
    os.makedirs(out, exist_ok=True)
    cfg = json.load(open(a.thresholds, encoding="utf-8"))
    meta = {"started": started, "host": os.uname().nodename, "commit": os.environ.get("CI_COMMIT_SHORT_SHA") or os.environ.get("GITHUB_SHA", "")[:8]}
    cases = []
    if a.play_sink:          # 用喇叭播：音檔太小聲會讓訊噪比太低 (P160)。只印警告 (stderr)，不擋
        audio_level.warn_if_off([sp["wav"] for sp in specs])
    for i, sp in enumerate(specs):
        m, fx, wav, label = sp["minutes"], sp["fixture"], sp["wav"], sp["label"]
        case = {"label": label, "title": sp["title"], "minutes": m, "fixture": fx, "wav": wav, "checks": []}
        th = scoring.thresholds_for(cfg, m)
        if a.allow_bypass:
            th["summary_required"] = False
        try:
            meta_fx = json.load(open(fx, encoding="utf-8"))
            want = (meta_fx.get("audio") or {}).get("sha256")
            if not os.path.exists(wav):
                raise FileNotFoundError(f"missing {wav} (先執行 gen_test_audio.py)")
            if want and sha256(wav) != want:
                raise RuntimeError(f"WAV sha256 與 fixture 不符：{wav}")
            if not e2e.wait_idle():
                raise RuntimeError("app 一直處於 recording/processing")
            print(f"[suite] {label} ({meta_fx.get('audio', {}).get('duration_s')} s) ...", flush=True)
            res = e2e.run_case(wav, fx, label, bypass_summary=a.allow_bypass, out_dir=out,
                               play_sink=a.play_sink, source=a.source, feed_file=a.feed_file)
            case["result"], case["total_s"] = res, res.get("total_s", 0)
            case["checks"] = scoring.evaluate(res, th)
        except Exception as e:
            case["checks"] = [{"check": "case_executed", "value": f"{type(e).__name__}: {e}", "limit": "no exception", "passed": False}]
        nf = sum(not k["passed"] for k in case["checks"])
        print(f"[suite] {label} → {'PASS' if nf == 0 else f'FAIL ({nf})'}", flush=True)
        cases.append(case)
        if i + 1 < len(specs):
            time.sleep(a.gap)
    slim = [{k: v for k, v in c.items() if k != "result"} | {"result": {k: v for k, v in (c.get("result") or {}).items()
                                                                          if k not in ("transcript", "summary")}} for c in cases]
    with open(os.path.join(out, "suite.json"), "w", encoding="utf-8") as f:
        json.dump({"meta": meta, "cases": slim}, f, ensure_ascii=False, indent=1)
    write_markdown(os.path.join(out, "summary.md"), cases, meta)
    write_junit(a.junit or os.path.join(out, "junit.xml"), cases)
    failed = sum(any(not k["passed"] for k in c["checks"]) for c in cases)
    print(f"[suite] report: {out}  failed cases: {failed}/{len(cases)}", flush=True)
    sys.exit(0 if a.no_fail or failed == 0 else 1)


if __name__ == "__main__":
    main()
