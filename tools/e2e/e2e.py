#!/usr/bin/env python3
"""LocalNote 全流程 e2e (單一案例)：錄音 → STT → Summary，量測品質、延遲與資源。在 Pi 上、app 閒置時執行。

流程：建立 PipeWire null sink → 寫入 /dev/shm/ln_force_source 讓 app 改錄 sink monitor
→ POST /api/record (預設 bypass_summary=false，只作用於本次，不改全域設定) → ffmpeg -re 即時播放測試音檔
→ 輪詢狀態至 done/error → 以 scoring.py 評分；mon.py 1 Hz 取樣資源。結束一定清除注入檔與 null sink。

聲學模式 (--play-sink + --source)：不建 null sink，從實體喇叭播、app 錄實體麥克風 (例：USB 音效卡 GS3 放在關門的小房間)。
檔案直送 (--feed-file，2026-12-09)：注入檔寫「file:<wav>」，app 用 ffmpeg -re 直接讀音檔，不建 null sink、不播放。
  null sink 那條路每場播放與收音開始的時間差落在幾種固定對齊之一，同一個音檔模型輸出不同 (voice_pipeline.capture_command)；
  要逐場比對辨識結果 (分階段報告) 用這個，每場輸入逐樣本相同。

usage:
  e2e.py <wav> <fixture.json> [label] [--allow-bypass] [--out /tmp] [--play-sink SINK --source SOURCE | --feed-file]
"""
import argparse
import datetime
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import audio_level  # noqa: E402
import fixture_lookup  # noqa: E402
import scoring  # noqa: E402
import logging
_log = logging.getLogger(__name__)

API = "http://127.0.0.1"
SINK = "ln_test_sink"
FILE_PREFIX = "file:"          # 同 voice_pipeline.FORCED_FILE_PREFIX
FORCE = "/dev/shm/ln_force_source"
NOISE_RE = re.compile(r"HailoRT|Hailo-10H runtime initialization failed|Filtered hallucination")
ERR_RE = re.compile(r"Traceback|Exception|Error|error|failed")


def sh(c, t=60):
    return subprocess.run(c, shell=True, capture_output=True, text=True, timeout=t).stdout


# 12-16 多人同時連線：服務記下這場是誰開始的 (status.owner)；e2e 帶自己的身分，網頁上顯示「e2e 自動測試」而不是「訪客」
CLIENT_HEADERS = {"X-LN-Client": "e2e", "X-LN-Client-Name": urllib.parse.quote("e2e 自動測試")}


def api(path, body=None, t=15):
    req = urllib.request.Request(API + path, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json", **CLIENT_HEADERS},
                                 method="POST" if body is not None else "GET")
    return json.loads(urllib.request.urlopen(req, timeout=t).read())


def api_retry(path, body=None, t=30, tries=4):
    """app 在 STT 期間 event loop 可能卡住數秒；最終狀態讀取改為重試，避免單次逾時讓整個案例作廢。"""
    for i in range(tries):
        try:
            return api(path, body, t)
        except Exception:
            if i == tries - 1:
                raise
            time.sleep(3)


def box_glossary():
    """這場跑的時候盒子上的會議詞彙 (會改逐字稿的專名)；讀不到回 None (舊版 app 沒有這個 API 也能跑)。
    11-27：重開機清掉盒上詞彙，同一份數位 30 的 fact_recall 0.9645 → 0.94，當時結果裡沒有任何紀錄可查。"""
    try:
        return [str(t) for t in api("/api/glossary").get("terms", [])]
    except (OSError, ValueError, AttributeError) as e:
        _log.warning("e2e: 讀不到 /api/glossary：%s", e)
        return None


def exit_on_sigterm():
    """pkill（SIGTERM）也走 try/finally 收尾：停播放器、刪強制收音設定、停監看。
    2026-11-14：砍掉 run_suite 後 ffmpeg 播放器還在放（預設 SIGTERM 直接結束、不跑 finally），下一場測試疊到兩路聲音。"""
    signal.signal(signal.SIGTERM, lambda signum, frame: sys.exit(128 + signum))


def _api_stats(lat, gaps, timeouts):
    lat = sorted(lat)
    pick = lambda q: round(lat[min(len(lat) - 1, int(q * len(lat)))], 2) if lat else None
    return {"polls": len(lat), "timeouts": timeouts, "latency_p50_s": pick(0.5), "latency_p95_s": pick(0.95),
            "latency_max_s": round(lat[-1], 2) if lat else None, "max_gap_s": round(max(gaps), 1) if gaps else None,
            "gaps_gt3s": sum(g > 3 for g in gaps)}


def post_record_budget_s(audio_s):
    """錄音結束後等待 app 完成的上限：紀要延遲門檻 (120 s + 12 s/分鐘) 的 1.5 倍再加 10 分鐘，至少 25 分鐘。
    4 小時會議約 5100 s (舊版固定 1500 s，4 小時案例會在紀要完成前就被判逾時)。"""
    return max(1500.0, 1.5 * (120 + 12 * audio_s / 60.0) + 600)


def wait_idle(timeout=4 * 3600):
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            if api("/api/status").get("state") not in ("recording", "processing"):
                return True
        except Exception as _exc:
            _log.debug("e2e.py:82 略過：%s", _exc)
        time.sleep(5)
    return False


def _resources(rows, t0, rec_end, total, head, tail):
    def sel(a, b):
        return [x for x in rows if t0 + a <= x["t"] < t0 + b]

    def stat(xs, k, f):
        v = [x[k] for x in xs if isinstance(x.get(k), (int, float))]
        return round(f(v), 1) if v else None

    rec = sel(0, rec_end) if rec_end else []
    allr = sel(0, total + 5)
    avg = lambda v: sum(v) / len(v)
    return {
        "rec_cpu_avg": stat(rec, "cpu", avg), "rec_cpu_max": stat(rec, "cpu", max),
        "rec_core_max": max((max(x.get(f"cpu{i}", 0) for i in range(4)) for x in rec), default=None),
        "cpu_avg": stat(allr, "cpu", avg), "cpu_temp_max": stat(allr, "cpu_temp", max),
        "ram_peak_mb": stat(allr, "ram_used_mb", max), "swap_max_mb": stat(allr, "swap_used_mb", max),
        "swap_start_mb": allr[0].get("swap_used_mb") if allr else None,
        "swap_growth_mb": (stat(allr, "swap_used_mb", max) or 0) - (allr[0].get("swap_used_mb") or 0) if allr else None,
        "npu_util_max": stat(allr, "npu_util", max), "npu_temp_max": stat(allr, "npu_temp", max),
        "npu_ram_max_mb": stat(allr, "npu_ram_mb", max), "uvicorn_rss_max_mb": stat(allr, "uvicorn_mb", max),
        "throttled_start": head.get("throttled_start"), "throttled_end": tail.get("throttled_end"),
    }


OWN_JOBS = "/dev/shm/ln_e2e_jobs.txt"      # e2e 自己開的錄音工作 (job id)；不在這裡的近期工作是有人在網頁上用
USER_IDLE_S = 15 * 60


def someone_else_using(st, now=None):
    """最近 15 分鐘內有不是 e2e 開的錄音工作 (11-05 使用者在 228 上親自測時，自動測試照跑、錄到現場講話又被手動取消)。"""
    job = st.get("job") or ""
    m = re.match(r"m_(\d{9,})$", job)
    if not m:
        return False
    try:
        own = set(open(OWN_JOBS).read().split())
    except OSError:
        own = set()
    return job not in own and (now or time.time()) - int(m.group(1)) < USER_IDLE_S


def routing(play_sink=None, source=None, feed_file=None):
    """回傳 (app 要錄的來源, 播放的 sink, 是否建立 null sink)。
    預設數位直送：播進 null sink、app 錄它的 monitor。給 play_sink 與 source 時是聲學模式
    (例：USB 音效卡喇叭播、同一張卡的麥克風收)，不建立 null sink。兩者必須一起給。
    feed_file 給音檔路徑＝檔案直送：app 直接讀這個檔 (來源寫成 file:<絕對路徑>)，不播放 (播放的 sink 是 None)。"""
    if feed_file:
        if play_sink is not None or source is not None:
            raise ValueError("檔案直送不能和聲學模式 (play_sink／source) 一起用")
        return FILE_PREFIX + os.path.abspath(feed_file), None, False
    if (play_sink is None) != (source is None):
        raise ValueError("聲學模式要同時指定 play_sink 與 source")
    if play_sink is None:
        return SINK + ".monitor", SINK, True
    return source, play_sink, False


SCORE_LANGS = ("yue", "ko")      # 這些語系的 fixture，cer_num 用該語系的算法 (P165)；其他語系照原本


def score_lang(fixture):
    lang = (fixture.get("lang") or "").lower()
    return lang if lang in SCORE_LANGS else None


def score_transcript(transcript, fixture):
    return scoring.transcript_checks(transcript, fixture, lang=score_lang(fixture))


def run_case(wav, fixture_path, label, bypass_summary=False, out_dir="/tmp", play_sink=None, source=None, feed_file=False):
    force_source, play_device, use_null_sink = routing(play_sink, source, wav if feed_file else None)
    fixture = json.load(open(fixture_path, encoding="utf-8"))
    dur = float(sh(f"ffprobe -v error -show_entries format=duration -of csv=p=0 '{wav}'").strip())
    st = api("/api/status")
    if st.get("state") in ("recording", "processing"):
        raise RuntimeError(f"app busy: {st.get('state')}")
    if someone_else_using(st) and not os.environ.get("LN_E2E_IGNORE_USER"):
        raise RuntimeError(f"app in use by someone else (job {st.get('job')}); set LN_E2E_IGNORE_USER=1 to run anyway")
    if use_null_sink:
        sh(f"pw-cli destroy {SINK} 2>/dev/null")
        sh("pw-cli create-node adapter '{ factory.name=support.null-audio-sink node.name=%s media.class=Audio/Sink "
           "audio.position=[MONO] audio.rate=16000 object.linger=true }'" % SINK)
        time.sleep(1)
    glossary = box_glossary()
    mon_path = os.path.join(out_dir, f"mon_{label}.jsonl")
    sh("rm -f /tmp/mon.stop")
    mon = subprocess.Popen([sys.executable, os.path.join(HERE, "mon.py"), mon_path])
    time.sleep(3)
    t0 = time.time()
    jt0 = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    job, phases, play, rec_end = None, {}, None, None
    api_lat, api_gaps, api_timeouts = [], [], 0
    try:
        with open(FORCE, "w") as f:
            f.write(force_source)
        job = api("/api/record", {"seconds": int(dur + 4), "bypass_summary": bool(bypass_summary)}).get("job")
        with open(OWN_JOBS, "a") as f:
            f.write(f"{job}\n")
        time.sleep(1.5)
        if play_device:          # 檔案直送沒有播放端：app 自己讀檔
            play = subprocess.Popen(["ffmpeg", "-nostdin", "-v", "error", "-re", "-i", wav, "-f", "pulse", "-device", play_device, "ln_e2e"])
        last, last_ok, fail_since = None, time.time(), None
        while time.time() - t0 < dur + post_record_budget_s(dur):
            q0 = time.time()
            try:
                s = api("/api/status", t=20)
            except Exception:
                api_timeouts += 1
                fail_since = fail_since or q0
                if time.time() - fail_since > 180:
                    raise RuntimeError("/api/status 連續 180 s 無回應")
                time.sleep(1)
                continue
            q1 = time.time()
            api_lat.append(q1 - q0)
            api_gaps.append(q1 - last_ok)
            last_ok, fail_since = q1, None
            ph = (s.get("state"), s.get("phase"))
            if ph != last:
                phases[f"{ph[0]}/{ph[1]}"] = round(time.time() - t0, 1)
                if last and last[0] == "recording" and ph[0] != "recording":
                    rec_end = round(time.time() - t0, 1)
                last = ph
            if s.get("state") in ("done", "error", "idle") and time.time() - t0 > 5:
                break
            time.sleep(1)
        if play:
            play.wait(timeout=60)
    finally:
        try:
            os.remove(FORCE)
        except FileNotFoundError as _exc:
            _log.debug("e2e.py:200 略過：%s", _exc)
        if use_null_sink:
            sh(f"pw-cli destroy {SINK} 2>/dev/null")
        time.sleep(3)
        open("/tmp/mon.stop", "w").close()
        mon.wait(timeout=15)
        if play and play.poll() is None:
            play.kill()
    total = round(time.time() - t0, 1)
    jt1 = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    s, r = api_retry("/api/status"), api_retry("/api/result")
    transcript = s.get("transcript") or r.get("transcript") or ""
    summary = s.get("summary_stream") or scoring.summary_body(r.get("markdown") or "")
    log = sh(f"journalctl -u pi5-dispatcher-api --since '{jt0}' --until '{jt1}' --no-pager", 60)
    errors = [l[l.find("]: ") + 3:][:200] for l in log.splitlines() if ERR_RE.search(l) and not NOISE_RE.search(l)]
    rows = [json.loads(l) for l in open(mon_path)]
    head, tail_ = rows[0], rows[-1]
    rows = [x for x in rows if "t" in x]
    m = s.get("metrics") or {}
    res = {
        "label": label, "fixture": fixture_lookup.name_of(fixture_path),   # 名稱 (meeting_ja_short)，不記路徑 (P166c)
        "job": job, "state": s.get("state"), "msg": s.get("msg"), "bypass_summary": bool(bypass_summary),
        "route": {"record": force_source, "play": play_device, "acoustic": not use_null_sink and not feed_file,
                  "feed": "file" if feed_file else "pipewire"},
        "minutes": fixture.get("minutes"), "audio_s": round(dur, 1), "total_s": total, "rec_end_s": rec_end, "phases_t": phases,
        "summary_latency_s": m.get("total_latency") if m.get("llm_status") == "done" else None,
        "metrics": {k: m.get(k) for k in ("first_chunk_time", "first_stt_latency", "stt_tail_wait", "stt_chars", "llm_status",
                                          "llm_backend", "llm_duration", "llm_tokens", "llm_tps", "total_latency", "total_elapsed",
                                          # 選項 B (PI5_HAILO_MODEL_LIVE)：錄音中／錄音後的 Hailo 模型、紀要等換模型的秒數；錄音中預先整理用了幾段
                                          "hailo_model_live", "hailo_model_post", "hailo_swap_wait_s", "npu_llm_released", "summary_premap_used",
                                          "hailo_live_preloaded",   # 選項 B 閒置時已換回錄音中模型 (12-04 d357f3e)
                                          "summary_chunks",
                                          # 分段兩路 CPU 做了幾段、逐段整理秒數、進度條預估 (12-05 短會議切兩半驗證時看不到)
                                          "summary_cpu_chunks", "summary_map_s", "summary_est_s",
                                          # 即時稿引擎／收音來源、藍牙封包到達與補靜音、輪流模式錄音中預先整理做了幾段
                                          # (12-05 輪流模式預先整理的藍牙驗證要看；原本只在 /api/status)
                                          "live_asr", "record_source", "link_arrival_pct", "link_dropout_pct", "link_inserted_s",
                                          # 輪流模式 Whisper 錄音中改用 CPU 預先整理 (12-07 e75a3cc，PI5_SUMMARY_PREMAP_WHISPER_CPU)
                                          "summary_premap_alt", "summary_premap_cpu", "summary_premap_chunks",
                                          # 即時稿實際跑了哪些引擎、各幾段＋這場語系 (12-20：engine_audit.py 讀這兩個欄位，
                                          # 原本只在 /api/status，e2e_*.json 沒存 → 稽核全部「no_stt_engine」跳過)
                                          "stt_engine", "asr_language")},
        "stt_npu_chunks": log.count("Hailo-10H 轉錄完成"), "stt_cpu_chunks": log.count("Zero-Disk Transcribed text"),
        "stt_sv_chunks": log.count("SenseVoice 即時切片："),   # 即時稿選 SenseVoice 時 (11-13)
        "stt_qwen_chunks": len(re.findall(r"Qwen3-ASR-\S+ 即時切片：", log)),   # 即時稿選 Qwen3-ASR 時 (12-07)
        "hailo_busy_errors": log.count("HailoWhisper] Hailo-10H runtime initialization failed"),
        "llm_fallbacks": log.count("trying next backend"),
        "zero_splice": [l[l.find("removed"):][:120] for l in log.splitlines() if "zero-splice" in l],
        "errors": errors[:20],
        "api": _api_stats(api_lat, api_gaps, api_timeouts),
        "resources": _resources(rows, t0, rec_end, total, head, tail_),
        "transcript_eval": score_transcript(transcript, fixture),
        "summary_eval": None if bypass_summary else scoring.summary_checks(summary, fixture, transcript),
        "glossary_terms": glossary,
        "transcript": transcript, "summary": summary,
        "summary_raw": s.get("summary_raw"),   # LLM 原文（未後處理）；長會議走分段路徑時是逐段重點（11-16 起）
    }
    with open(os.path.join(out_dir, f"e2e_{label}.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    _copy_live_translation(job, out_dir)
    return res


# app 把即時翻譯逐段結果存在 RAM 磁碟 localnote_state/<job>.live_tr.json（只留最近幾場）：e2e 跑完順手複製到報告資料夾，
# 之後用 .cc_scratch/ltr/residue_audit.py／replay_diff.py 重放（11-24：手動跑的 D30／en_long 沒有複製，事後才去 /dev/shm 撈）。
# 尾端幾段可能在紀要後才背景翻完，所以這裡複製到的可能不完整；檔案裡的 live_tr_done／live_tr_segments 看得出來。
STATE_DIR = os.environ.get("LN_E2E_STATE_DIR", "/dev/shm/localnote_state")


def _copy_live_translation(job, out_dir):
    if not job:
        return None
    src = os.path.join(STATE_DIR, f"{job}.live_tr.json")
    if not os.path.isfile(src):
        return None
    dst = os.path.join(out_dir, os.path.basename(src))
    try:
        shutil.copy2(src, dst)
    except OSError as e:
        print(f"[e2e] live_tr 複製失敗（不影響結果）：{e}", file=sys.stderr)
        return None
    return dst


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("wav"); ap.add_argument("fixture"); ap.add_argument("label", nargs="?", default="run")
    ap.add_argument("--allow-bypass", action="store_true", help="以 bypass_summary=true 執行 (只測錄音與 STT)")
    ap.add_argument("--out", default="/tmp")
    ap.add_argument("--play-sink", default=None, help="聲學模式：播放用的 PipeWire sink (例 alsa_output.usb-…)")
    ap.add_argument("--source", default=None, help="聲學模式：app 錄音用的 PipeWire source (例 alsa_input.usb-…)")
    ap.add_argument("--feed-file", action="store_true", help="檔案直送：app 直接讀 wav，不經 PipeWire (每場輸入逐樣本相同)")
    a = ap.parse_args()
    exit_on_sigterm()
    if a.play_sink:          # 用喇叭播：音檔太小聲會讓訊噪比太低 (P160)。只印警告 (stderr)，不擋
        audio_level.warn_if_off([a.wav])
    res = run_case(a.wav, a.fixture, a.label, bypass_summary=a.allow_bypass, out_dir=a.out,
                   play_sink=a.play_sink, source=a.source, feed_file=a.feed_file)
    print(json.dumps({k: v for k, v in res.items() if k not in ("transcript", "summary")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
