# -*- coding: utf-8 -*-
"""P67：P65 的 4 個風險選項，用已存的實錄資料量「開了會改變哪些輸出」(預設＝全部關＝254c4da 行為)。不用 Pi、不用 LLM。

選項 (環境變數，見 hailo_whisper/engine.py、code_dispatcher/summary_utils.py)：
  R1a PI5_WHISPER_REPEAT_TAIL_KEEP_PUNCT=1   片尾重複：最後一句有句末標點就不拿
  R1b PI5_WHISPER_REPEAT_TAIL_N=7            片尾重複：連續相同字數 5 → 7
  R2a PI5_WHISPER_QUIET_MAX_GAIN_DB=24       小聲放大：增益上限 (量的是增益分佈，不跑 Whisper)
  R2b PI5_WHISPER_QUIET_MIN_SPEECH_RATIO=0.3 小聲放大：VAD 語音佔比下限
  R3a PI5_SUMMARY_EN_OWNER_NAMES=            英文待辦負責人：人名白名單＋前後文
  R3b PI5_SUMMARY_EN_NOUN_SUFFIX_MINLEN=8    英文待辦負責人：名詞字尾規則只用在 8 字以上
  R4  PI5_SUMMARY_EN_NEAR_DUP_CORE=1         長會議英文摘要：核心名詞不同不算重複

輸入 (可混用，資料夾會遞迴找)：
  *.json／*.jsonl (R1，P79 起同 PC 的 r1_ab.py)  任何深度、key 是 raws／raw_text／wraw／raw 底下的字串 (或字串 list)，
                                          去前後空白後去重 → postprocess_transcript(s) 不帶語系。涵蓋 *.live_asr.json／
                                          *.live_whisper.json 的 slices[].wraw、切片重放結果的 raws、FLEURS 評估 jsonl 的 raw
  e2e_*.json (tools/e2e/e2e.py 的報告)    summary／summary_raw → R3、R4；summary_raw 是 list (長會議逐段重點) → R4
  *.json／*.jsonl                         帶 summary_raw／minutes／markdown → R3；
                                          帶 chunk_notes (list) → R4 (assemble_long_minutes)
  *.md／*.txt                             紀要 markdown：每個「- 」條目 → R3；整份的條目兩兩 → R4
  *.wav (16-bit PCM)                      每 8 s 一片量 R2 的增益 (VAD 用 engine.speech_seconds；沒有 Silero 時照引擎 None＝不放大)

用法 (repo 根目錄)：
  python tools/risk_options_replay.py <路徑…> [--show 10] [--json out.json]
  python tools/risk_options_replay.py --dry-run        # 用 tools/e2e/fixtures 與內建反例，證明腳本能跑 (Mac)
未在 Windows 驗證 (encoding 都明確指定 UTF-8、路徑輸出統一用 /)。
"""
import argparse
import contextlib
import glob
import json
import os
import re
import sys
import types
import wave

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "code_dispatcher"), ROOT]
sys.modules.setdefault("config", types.SimpleNamespace(DATA_DIR=os.path.join(ROOT, "tests", "_tmp_data"),
                                                       WHISPER_MODEL_SIZE="small", WHISPER_DEVICE="cpu",
                                                       WHISPER_COMPUTE_TYPE="int8", DEFAULT_TTS_VOICE="x"))
import summary_utils as su  # noqa: E402
from hailo_whisper import engine as eg  # noqa: E402

OPTIONS = {
    "R1a": ("片尾重複：句末標點不拿", {"PI5_WHISPER_REPEAT_TAIL_KEEP_PUNCT": "1"}),
    "R1b": ("片尾重複：n=7", {"PI5_WHISPER_REPEAT_TAIL_N": "7"}),
    "R2a": ("小聲放大：增益上限 24 dB", {"PI5_WHISPER_QUIET_MAX_GAIN_DB": "24"}),
    "R2b": ("小聲放大：語音佔比 ≥ 0.3", {"PI5_WHISPER_QUIET_MIN_SPEECH_RATIO": "0.3"}),
    "R3a": ("負責人：人名白名單＋前後文", {"PI5_SUMMARY_EN_OWNER_NAMES": ""}),
    "R3b": ("負責人：名詞字尾 ≥ 8 字", {"PI5_SUMMARY_EN_NOUN_SUFFIX_MINLEN": "8"}),
    "R4": ("摘要：核心名詞不同不算重複", {"PI5_SUMMARY_EN_NEAR_DUP_CORE": "1"}),
}
ALL_ENV = sorted({k for _d, env in OPTIONS.values() for k in env})
# 12-04 PC 實錄量完後 R2b、R3a 改成預設開：基準要明確關掉它們，每個選項才仍是「和全關比」
ALL_OFF = {"PI5_WHISPER_QUIET_MIN_SPEECH_RATIO": "0", "PI5_SUMMARY_EN_OWNER_NAMES": "0"}


@contextlib.contextmanager
def option_env(env):
    saved = {k: os.environ.get(k) for k in ALL_ENV}
    for k in ALL_ENV:
        os.environ.pop(k, None)
    os.environ.update(ALL_OFF)
    os.environ.update(env)
    try:
        yield
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def norm(p):
    return p.replace("\\", "/")


# ---------- 讀資料 ----------
# STT 原始輸出的掃法 (P79)：同 PC 的 r1_ab.py／.cc_scratch/hailo550/postproc_diff.py 的 strings()：
# 遞迴走訪整個 JSON，只收 key 是這幾個底下的字串 (值可以是字串或字串 list，任何深度)；去前後空白後去重。
# 12-04 PC 實錄：R1a 誤傷的片不在 *.live_whisper.json 的 wraw，而在切片重放結果的 raws、FLEURS 評估 jsonl 的 raw
STT_KEYS = ("raws", "raw_text", "wraw", "raw")


def stt_strings(obj):
    """obj 底下所有 STT_KEYS 欄位的字串 → [(key, 字串)] (未去重)。"""
    out = []
    def walk(o, key=None):
        if isinstance(o, dict):      # dict 裡看自己的 key (外層的 raws 不往 dict 裡延伸：「raw: {meta: …}」的 meta 不收)
            for k, v in o.items():
                walk(v, k if k in STT_KEYS else None)
        elif isinstance(o, list):
            for v in o:
                walk(v, key)
        elif isinstance(o, str) and key in STT_KEYS and o.strip():
            out.append((key, o.strip()))
    walk(obj)
    return out


class Data:
    def __init__(self):
        self.raws = []        # (來源, raw, lang)：STT 原始輸出，去重後
        self._raw_seen = set()
        self.raw_by_key = {}  # 每種欄位掃到幾片 (去重後第一次出現的那個欄位)
        self.raw_dups = 0     # 重複出現 (同一片在不同檔或同檔多處) 略過的次數
        self.lines = []       # (來源, 紀要條目)
        self.notes = []       # (來源, [chunk_notes])
        self.bullets = []     # (來源, [條目])：整份兩兩比 R4
        self.audio = []       # (來源, float32 ndarray 8 s 一片)

    def add_json_obj(self, o, src):
        for key, t in stt_strings(o):     # P79：任何深度的 raws／raw_text／wraw／raw (同 r1_ab.py)
            if t in self._raw_seen:
                self.raw_dups += 1
                continue
            self._raw_seen.add(t)
            self.raw_by_key[key] = self.raw_by_key.get(key, 0) + 1
            self.raws.append((f"{src}:{key}", t, None))   # 同 r1_ab.py／stage_cer：postprocess_transcript 不帶語系
        if not isinstance(o, dict):
            return
        # tools/e2e/e2e.py 的 e2e_*.json (replay_diff 用的紀要)：summary＝後處理後的紀要；summary_raw＝LLM 原文，
        # 長會議走分段路徑時是逐段重點 (list → assemble_long_minutes 重組，R4)
        for k in ("summary", "summary_raw", "minutes", "markdown"):
            if isinstance(o.get(k), str):
                self.add_markdown(o[k], f"{src}:{k}")
        if isinstance(o.get("summary_raw"), list):
            self.notes.append((f"{src}:summary_raw", [str(x) for x in o["summary_raw"]]))
        if isinstance(o.get("chunk_notes"), list):
            self.notes.append((src, [str(x) for x in o["chunk_notes"]]))

    def add_raw(self, src, text, key="raw"):
        """直接加一片 STT 原始輸出 (dry-run 用)；同樣去重、計數。"""
        t = (text or "").strip()
        if not t:
            return
        if t in self._raw_seen:
            self.raw_dups += 1
            return
        self._raw_seen.add(t)
        self.raw_by_key[key] = self.raw_by_key.get(key, 0) + 1
        self.raws.append((src, t, None))

    def add_markdown(self, md, src):
        items = [l.strip() for l in md.splitlines() if l.strip().startswith(("-", "*", "•"))]
        self.lines += [(src, l) for l in items]
        if len(items) >= 2:
            self.bullets.append((src, [re.sub(r"^[-*•]\s*", "", l) for l in items]))

    def add_wav(self, path, src):
        import numpy as np
        with wave.open(path, "rb") as w:
            if w.getsampwidth() != 2:
                print(f"跳過 {src}：不是 16-bit PCM")
                return
            sr, ch = w.getframerate(), w.getnchannels()
            pcm = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(np.float32) / 32768.0
        if ch > 1:
            pcm = pcm.reshape(-1, ch).mean(axis=1)
        if sr != 16000:
            idx = np.round(np.arange(0, len(pcm), sr / 16000)).astype(int)
            pcm = pcm[idx[idx < len(pcm)]]
        for k in range(0, len(pcm), 8 * 16000):
            piece = pcm[k:k + 8 * 16000]
            if len(piece) >= 1600:
                self.audio.append((f"{src}@{k // 16000}s", piece))

    def load(self, paths):
        files = []
        for p in paths:
            files += sorted(glob.glob(os.path.join(p, "**", "*"), recursive=True)) if os.path.isdir(p) else sorted(glob.glob(p))
        for f in files:
            if not os.path.isfile(f):
                continue
            src = norm(os.path.relpath(f))
            low = f.lower()
            try:
                if low.endswith(".jsonl"):
                    with open(f, encoding="utf-8") as fh:
                        for n, line in enumerate(fh):
                            if line.strip():
                                self.add_json_obj(json.loads(line), f"{src}:{n + 1}")
                elif low.endswith(".json"):
                    with open(f, encoding="utf-8") as fh:
                        d = json.load(fh)
                    for i, o in enumerate(d if isinstance(d, list) else [d]):
                        self.add_json_obj(o, f"{src}[{i}]" if isinstance(d, list) else src)
                elif low.endswith((".md", ".txt")):
                    with open(f, encoding="utf-8") as fh:
                        self.add_markdown(fh.read(), src)
                elif low.endswith(".wav"):
                    self.add_wav(f, src)
            except (OSError, ValueError, UnicodeDecodeError, wave.Error) as e:   # 同 r1_ab.py：壞檔整個跳過
                print(f"跳過 {src}：{type(e).__name__}: {e}")
        return self


# ---------- 各選項的比對 ----------
def run_r1(data, env):
    out = []
    for src, raw, lang in data.raws:
        with option_env({}):
            a = eg.postprocess_transcript(raw, lang)
        with option_env(env):
            b = eg.postprocess_transcript(raw, lang)
        if a != b:
            out.append({"src": src, "input": raw, "default": a, "option": b})
    return out, len(data.raws)


def run_r2(data, env):
    out = []
    for src, a in data.audio:
        with option_env({}):
            g0 = eg.quiet_boost_gain_db(a)
        with option_env(env):
            g1 = eg.quiet_boost_gain_db(a)
        if g0 != g1:
            after = None if g1 is None else bool(eg.is_near_silent(eg.boost_quiet_speech(a, g1)))
            out.append({"src": src, "input": f"rms {20 * __import__('math').log10(max(1e-9, float((a ** 2).mean()) ** 0.5)):.1f} dBFS",
                        "default": "不放大" if g0 is None else f"+{g0:.1f} dB",
                        "option": ("不放大" if g1 is None else f"+{g1:.1f} dB") + ("（放大後仍當靜音擋）" if after else "")})
    return out, len(data.audio)


def run_r3(data, env):
    out = []
    for src, line in data.lines:
        with option_env({}):
            a = su._todo_parts_en(line)
        with option_env(env):
            b = su._todo_parts_en(line)
        if a != b:
            out.append({"src": src, "input": line, "default": str(a), "option": str(b)})
    return out, len(data.lines)


def run_r4(data, env):
    out, n = [], 0
    for src, notes in data.notes:
        n += 1
        with option_env({}):
            a = su.assemble_long_minutes(notes)
        with option_env(env):
            b = su.assemble_long_minutes(notes)
        if a != b:
            al, bl = a.splitlines(), b.splitlines()
            out.append({"src": src, "input": f"{len(notes)} 段重點",
                        "default": " / ".join(l for l in al if l not in bl)[:400],
                        "option": " / ".join(l for l in bl if l not in al)[:400]})
    for src, items in data.bullets:
        for i, line in enumerate(items):
            for k in items[:i]:
                n += 1
                with option_env({}):
                    a = su._en_near_dup(line, [k])
                with option_env(env):
                    b = su._en_near_dup(line, [k])
                if a != b:
                    out.append({"src": src, "input": f"{k}  ||  {line}", "default": "重複" if a else "不同",
                                "option": "重複" if b else "不同"})
    return out, n


RUNNERS = {"R1": run_r1, "R2": run_r2, "R3": run_r3, "R4": run_r4}


def report(data, show):
    res = {}
    print(f"資料：Whisper 原始輸出 {len(data.raws)} 片 (不重複；各欄位 {data.raw_by_key}、重複略過 {data.raw_dups})、"
          f"紀要條目 {len(data.lines)} 行、長會議重點 {len(data.notes)} 場、整份條目 {len(data.bullets)} 份、音訊 {len(data.audio)} 片 (8 s)")
    for key, (desc, env) in OPTIONS.items():
        diffs, total = RUNNERS[key[:2]](data, env)
        res[key] = {"desc": desc, "env": env, "units": total, "changed": len(diffs), "examples": diffs}
        print(f"\n== {key} {desc} {env}：{total} 個單位，改變 {len(diffs)}")
        for d in diffs[:show]:
            print(f"- [{d['src']}]\n    輸入   {d['input'][:200]}\n    預設   {d['default'][:200]}\n    選項   {d['option'][:200]}")
    print("\n== 摘要")
    for key, r in res.items():
        print(f"{key:4s} {r['desc']}：{r['units']} 個單位改變 {r['changed']}")
    return res


def dry_run_data():
    """Mac dry-run：fixture 台詞 (1–3 行一片當 Whisper 輸出、英文台詞當紀要條目)＋內建反例＋合成小聲音訊。"""
    import numpy as np
    d = Data()
    fx = os.path.join(ROOT, "tools", "e2e", "fixtures")
    for p in sorted(glob.glob(os.path.join(fx, "meeting_*.json"))):
        with open(p, encoding="utf-8") as fh:
            j = json.load(fh)
        lines = [l["text"] for s in j["segments"] for l in s["lines"]] if "segments" in j else \
            [l[1] if isinstance(l, list) else l["text"] for l in j["lines"]]
        name = norm(os.path.relpath(p))
        cjk = bool(re.search(r"[一-鿿぀-ヿ]", "".join(lines)))
        for w in (1, 2, 3):
            for i in range(len(lines) - w + 1):
                d.add_raw(f"{name}:{i}+{w}", ("" if cjk else " ").join(lines[i:i + w]), "fixture")
        if not cjk:
            d.add_markdown("\n".join("- " + l for l in lines), name)
            d.notes.append((name, ["\n".join("- " + l for l in lines[i:i + 3]) for i in range(0, len(lines), 3)]))
    for src, t in (("反例:重複", "We need the report by the end of the month. Please send it by the end of the month."),
                   ("反例:確認", "John will reply to the customer by Wednesday. Yes, John will reply to the customer by Wednesday."),
                   ("真實:1acc0a2", "which is 14 days late. Tom will confirm with the supplier and report back on Friday. "
                                   "The next day, the supplier will be able to confirm with the supplier and report back")):
        d.add_raw(src, t, "反例")
    d.add_markdown("- Clement will send the report by Friday\n- Ness will book the room by Monday\n"
                   "- Payment will be made by Friday\n- Kevin runs regression tests on 100 units before March 15\n"
                   "- Kevin runs performance tests on 100 units before March 15", "反例:紀要")
    t = np.arange(8 * 16000) / 16000
    for amp in (0.0005, 0.001, 0.002, 0.05):
        d.audio.append((f"合成:{amp}", (amp * np.sin(2 * np.pi * 220 * t)).astype(np.float32)))
    return d


def main(argv=None):
    with contextlib.suppress(AttributeError, ValueError):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")   # Windows cp950 主控台
    ap = argparse.ArgumentParser(description="P65 風險選項的實錄重放")
    ap.add_argument("paths", nargs="*")
    ap.add_argument("--show", type=int, default=10)
    ap.add_argument("--json", default=None)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--fake-vad", type=float, default=None,
                    help="只給 dry-run：Mac 沒有 Silero VAD，假設每片有這麼多秒語音，看 R2 的輸出格式")
    a = ap.parse_args(argv)
    if not a.paths and not a.dry_run:
        ap.error("要給資料路徑，或用 --dry-run")
    data = dry_run_data() if a.dry_run else Data().load(a.paths)
    if a.fake_vad is not None:
        if not a.dry_run:
            ap.error("--fake-vad 只能配 --dry-run")
        eg.speech_seconds = lambda audio, _s=a.fake_vad: _s
    res = report(data, a.show)
    if a.json:
        with open(a.json, "w", encoding="utf-8") as fh:
            json.dump(res, fh, ensure_ascii=False, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
