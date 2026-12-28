"""P223 (localnote@mac，PC 編號也是 P223，2026-12-19 夜)：交叉審 ff73bc9..09073a6 的重現測試 (只報不修)。

審查對象：09073a6 (relay main)。報告：mac_reports/P223-localnote-evening-review.md。
範圍 (PC 題單的 6 個產品改動)：
  1. 3c8430e  ForeignLangGuard._deferred_total／defer 不跳 foreign_mode・tail_only、_warm_whisper_for_lang_guard 看 tail_only、
              外層 finally 用 self._lang_guard 設 tail_only＋背景 hold(None)、子行程 hold 的 bool／inf／warm is True
  2. 319fffb  defer 不看 whisper_ready (每場前 DEFER_MAX 片一律先出 SenseVoice 字)
  3. 7108b2a  LanguageMemory.add(lang, at=None) 依時間排序、at 比遺忘窗舊不加；defer 記 clock()、補比對 decide(..., at)
  4. baa2a14  切片迴圈裡外語模式第一次成立就 retro_foreign_segments 一次、重組即時稿
  5. fae64db  quiet_boost_gain_db 的 VAD 看放大到峰值 0.5 後的音訊 (PI5_WHISPER_QUIET_VAD_ON_GAIN)
  6. 0c1d413  transcript_polish._run_fix 套 revert_common_word_edits＋percent_spans

做法：
- meeting_minutes 的切片迴圈是 2,000 行 async 方法裡的閉包，不能單獨呼叫。測試照它的寫法重寫切片處理 (P221 的做法)，
  但「錄音中補換」與「錄完補換」兩段直接從 meeting_minutes.py 原始碼用 ast 取出來 exec (產品改了，這裡跟著變)。
  外層 finally 的 guard 收尾、子行程 hold 的 idle_sec／warm 判斷也一樣從原始碼取出來 exec。
- 「原本的行為」(1ac4234 之前：每片當場比對、只有錄完補換) ＝同一個 ForeignLangGuard 但沒有 defer／take_pending
  (voice_pipeline 用 getattr 看有沒有 defer，沒有就當場比對)＋不跑錄音中補換。
- LanguageMemory.add 的舊版照 ff73bc9 的 hailo_whisper/engine.py 寫在本檔 (_OldMemory)，測試執行時不呼叫 git。
- 並行 (finally 的背景 hold(None) 與下一場開錄的 hold(600, warm=True))：假 stt_worker.hold 用 threading.Event 決定誰先做，不靠 sleep。
- 假 config (DATA_DIR 指到 tmp)、PI5_* 全部清掉、sv_worker／stt_worker 換假模組；不用 NPU、不開音訊裝置。
- 重點 5：PC 已在 .228 量過合成底噪 (0/420；零星點擊＋白噪 4/60 被判成語音)，並在 0016277 改成預設關 (Mac 還沒有這個 commit)。
  這裡只驗放大與 VAD 的接法，開關兩邊都明確 setenv "0"／"1"，不依賴預設值。
- 會失敗的 (和原本行為或自己的 docstring／註解不一致) 寫 strict xfail；不改 code_dispatcher/、hailo_whisper/。
未在 Windows／Pi 驗證；未用真實資料驗證 (只用自己造的切片文字、合成音訊與 tmp 目錄)。
"""
import ast
import asyncio
import functools
import importlib
import os
import random
import sys
import textwrap
import threading
import time
import types
from collections import Counter
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parent.parent
CD = ROOT / "code_dispatcher"
MM_SRC = (CD / "meeting_minutes.py").read_text(encoding="utf-8")
STW_SRC = (CD / "stt_worker.py").read_text(encoding="utf-8")


@pytest.fixture(autouse=True)
def _no_pi5_env(monkeypatch):
    for k in list(os.environ):
        if k.startswith("PI5_"):
            monkeypatch.delenv(k, raising=False)


# ---- 切片種類：(SenseVoice 語言標記, SenseVoice 原始文字, Whisper 文字；"FAIL"＝NPU 不能用、None＝Whisper 寫中文) ----
EN = "we will meet again next tuesday morning at nine"
DE_SV = "Then the high Schule offen to Morgen fruh"
DE_WH = "Dann ist die Schule morgen früh geöffnet."
FR_SV = "Bones war the Paris see a cafe"
FR_WH = "Bonjour à tous, nous allons commencer la réunion."
VI_WH = "Xin chào các bạn hôm nay"
ZH = "我們下週二再開會"
MIX = "這個 deadline 我們改到 Tuesday"
KINDS = {
    "ok": ("<|en|>", EN, EN),                 # 真英文：判 ok
    "de": ("<|en|>", DE_SV, DE_WH),           # 德文被 SenseVoice 標 en：判 foreign
    "fr": ("<|en|>", FR_SV, FR_WH),           # 法文被標 en：判 foreign
    "zh": ("<|zh|>", ZH, None),               # 中文：不比對 (外語模式時比對，Whisper 寫中文 → ok)
    "mix": ("<|zh|>", MIX, MIX),              # 中英夾雜：標 zh，外語模式時比對 → Whisper 拉丁字母不到八成 → ok
    "fail": ("<|en|>", DE_SV, "FAIL"),        # 要比對但 Hailo Whisper 不能用
    "vi": ("<|yue|>", "嗰個係咩嚟", VI_WH),     # 越南文被標 yue：判 foreign
}


@pytest.fixture(scope="module")
def m(tmp_path_factory):
    """假 config (DATA_DIR 指到 tmp)、PI5_* 清掉後重新 import voice_pipeline／sv_lang_guard／summary_utils；測完還原 sys.modules。"""
    data_dir = tmp_path_factory.mktemp("p223_data")
    with pytest.MonkeyPatch.context() as mp:
        for k in list(os.environ):
            if k.startswith("PI5_"):
                mp.delenv(k, raising=False)
        mp.setitem(sys.modules, "config", types.SimpleNamespace(
            WHISPER_MODEL_SIZE="small", WHISPER_DEVICE="cpu", WHISPER_COMPUTE_TYPE="int8",
            DEFAULT_TTS_VOICE="zh-TW-HsiaoChenNeural", DATA_DIR=str(data_dir)))
        for name in ("voice_pipeline", "sv_lang_guard", "stt_worker", "meeting_minutes", "transcript_polish"):
            mp.delitem(sys.modules, name, raising=False)
        mp.syspath_prepend(str(CD))
        ns = types.SimpleNamespace(vp=importlib.import_module("voice_pipeline"), g=importlib.import_module("sv_lang_guard"),
                                   su=importlib.import_module("summary_utils"), mp=mp)
        if not ns.g.ENABLED:
            pytest.skip("PI5_SV_FOREIGN_GUARD=0：外語比對關著")
        yield ns


class _Fakes:
    """sv_worker／stt_worker 換成假的：第幾片由音訊第 0 個樣本 (= 片號) 決定；記下每次 Whisper 呼叫的片號。"""

    def __init__(self, kinds):
        self.kinds, self.whisper_calls = kinds, []

    def sv(self, audio, language=None):
        lang, text = KINDS[self.kinds[int(audio[0])]][:2]
        return {"text": text, "raw_text": text, "lang": lang, "emotion": "<|NEUTRAL|>", "tokens": ["x"], "timestamps": [0.1]}

    def whisper(self, audio, language=None, **kw):
        k = int(audio[0])
        self.whisper_calls.append(k)
        w = KINDS[self.kinds[k]][2]
        if w == "FAIL":
            raise RuntimeError("fake: Hailo NPU busy")
        return {"text": w if w else ZH, "model": "Whisper-Medium"}


def _install(monkeypatch, fakes):
    monkeypatch.setitem(sys.modules, "sv_worker", types.SimpleNamespace(
        LIVE_POST_LABEL="post", live_label=lambda: "SenseVoice", sv_worker=types.SimpleNamespace(transcribe=fakes.sv)))
    monkeypatch.setitem(sys.modules, "stt_worker", types.SimpleNamespace(stt_worker=types.SimpleNamespace(transcribe=fakes.whisper)))


def _no_defer_cls(g):
    class NoDefer(g.ForeignLangGuard):
        """原本的行為 (1ac4234 之前)：沒有 defer／take_pending → voice_pipeline 照原本每片當場比對。"""
        defer = None
        take_pending = None
    return NoDefer


# ---- 從 meeting_minutes.py 取出原始碼片段 ----

@functools.lru_cache(maxsize=None)
def _pipeline_fn():
    tree = ast.parse(MM_SRC)
    return next(n for n in ast.walk(tree) if isinstance(n, ast.AsyncFunctionDef) and n.name == "_pipeline_worker")


def _seg(node):
    return textwrap.dedent(ast.get_source_segment(MM_SRC, node, padded=True)) + "\n"


@functools.lru_cache(maxsize=None)
def _early_retro_code():
    """切片迴圈裡「外語會議一成立就補換」那個 if (baa2a14)。"""
    fn = _pipeline_fn()
    node = next(n for n in ast.walk(fn) if isinstance(n, ast.If) and "foreign_retro_done" in ast.unparse(n.test))
    return compile(_seg(node), "<meeting_minutes early retro>", "exec")


@functools.lru_cache(maxsize=None)
def _end_retro_code():
    """錄完的補換：n_retro = retro_foreign_segments(...) 和下一個 if n_retro。"""
    fn = _pipeline_fn()
    for parent in ast.walk(fn):
        for field in ("body", "orelse", "finalbody"):
            body = getattr(parent, field, None)
            if not isinstance(body, list):
                continue
            for i, st in enumerate(body):
                if isinstance(st, ast.Assign) and any(getattr(t, "id", "") == "n_gap" for t in st.targets):
                    # 12-21 R4 提案：錄完先插回底噪片 (n_gap 和下一個 if，P232 低2 起放在存檔前)、再補換 (n_retro 和下一個 if)，兩段分開抽
                    k = next(j for j in range(i, len(body)) if isinstance(body[j], ast.Assign)
                             and any(getattr(t, "id", "") == "n_retro" for t in body[j].targets))
                    return compile(_seg(body[i]) + _seg(body[i + 1]) + _seg(body[k]) + _seg(body[k + 1]),
                                   "<meeting_minutes end retro>", "exec")
                if isinstance(st, ast.Assign) and any(getattr(t, "id", "") == "n_retro" for t in st.targets):
                    src = _seg(st) + _seg(body[i + 1])
                    return compile(src, "<meeting_minutes end retro>", "exec")
    raise AssertionError("找不到錄完補換")


@functools.lru_cache(maxsize=None)
def _finally_guard_code():
    """外層 finally 裡 guard 收尾那個 if (P223 修法：if job_guard is not None: …)。"""
    fn = _pipeline_fn()
    outer = next(n for n in fn.body if isinstance(n, ast.Try) and n.finalbody)
    fb = outer.finalbody
    i = next(k for k, st in enumerate(fb) if "job_guard" in ast.unparse(st))
    return compile(_seg(fb[i]), "<meeting_minutes finally guard>", "exec")


def _finally_globals(self_obj, threading_mod, job_guard):
    mm = importlib.import_module("meeting_minutes")
    g = dict(vars(mm))
    g.update({"self": self_obj, "threading": threading_mod, "getattr": getattr, "job_guard": job_guard})
    return g


def _run_meeting(m, monkeypatch, kinds, times=None, tail_from=None, original=False, step=8.0, ready_at=None):
    """一場 SenseVoice＋語系自動的錄音 (照 meeting_minutes 1611–1716 行的切片處理)。
    original＝True：原本的行為 (每片當場比對、沒有錄音中補換)。times：每片的時間 (預設 i × step)。tail_from：第幾片開始 tail_only。"""
    g, vp, su = m.g, m.vp, m.su
    fakes = _Fakes(kinds)
    _install(monkeypatch, fakes)
    times = times or [i * step for i in range(len(kinds))]
    now = [0.0]
    guard = (_no_defer_cls(g) if original else g.ForeignLangGuard)(clock=lambda: now[0])
    retro_calls = []

    def retro(*a, **k):
        n = g.retro_foreign_segments(*a, **k)
        retro_calls.append(n)
        return n

    ns = {"lang_guard": guard, "foreign_retro_done": [False], "live_segments": [], "live_seg_recs": [], "curr_preview": "",
          "asr_lang": "auto", "retro_foreign_segments": retro, "clean_live_segment": su.clean_live_segment,
          "live_join_sep": su.live_join_sep, "print": lambda *a, **k: None,
          "insert_foreign_gaps": getattr(g, "insert_foreign_gaps", lambda *a, **k: 0), "live_gap_recs": []}
    early = _early_retro_code()
    segs, recs, slices, previews = ns["live_segments"], ns["live_seg_recs"], [], []
    early_at = None
    for i in range(len(kinds)):
        now[0] = times[i]
        if ready_at is not None and i == ready_at:
            guard.whisper_ready.set()
        if tail_from is not None and i == tail_from:
            guard.tail_only = True
        audio = np.zeros(16000, dtype=np.float32)
        audio[0] = i
        live_rec = {"s": int(times[i] * 16000), "n": 16000, "src": "other"}
        ns["live_rec"] = live_rec
        slices.append(live_rec)
        sv_res = {}
        text = vp.speech_to_text_live(audio, "sensevoice", sv_out=sv_res, lang_guard=guard)
        if sv_res.get("tokens") is not None:
            live_rec.update(src="sv", text=sv_res.get("raw_text", ""), lang=sv_res.get("lang", ""),
                            emotion=sv_res.get("emotion", ""), tokens=sv_res["tokens"], ts=sv_res.get("timestamps") or [])
            if sv_res.get("wtext") is not None:
                live_rec["wtext"] = sv_res["wtext"]
                if sv_res.get("use") == "whisper":
                    live_rec["use"] = "whisper"
            elif sv_res.get("probe_deferred"):
                sv_res["_rec"] = live_rec
        clean_t = su.clean_live_segment(text.strip().replace("�", ""), "auto") if text and text.strip() else ""
        if not (clean_t and clean_t not in ("-", ",", "，", "。", "、")) and live_rec.get("src") == "sv":
            ns["live_gap_recs"].append((len(segs), live_rec))   # 12-21 R4 提案：照 meeting_minutes 記 SenseVoice 沒出字的片
        if text and text.strip():
            if clean_t and clean_t not in ("-", ",", "，", "。", "、"):
                segs.append(clean_t)
                recs.append(live_rec)
                if len(segs) == 1:
                    ns["curr_preview"] = clean_t
                else:
                    ns["curr_preview"] = ns["curr_preview"] + su.live_join_sep(segs[-2], clean_t, "auto") + clean_t
                if not original:
                    before = ns["foreign_retro_done"][0]
                    exec(early, ns)
                    if ns["foreign_retro_done"][0] and not before:
                        early_at = i
        previews.append(ns["curr_preview"])
    n_live_retro = len(retro_calls)
    exec(_end_retro_code(), ns)
    refine = g.refine_whisper_choices([
        {"sv_lang": s.get("lang", ""), "sv_text": s.get("text", ""), "wtext": s.get("wtext")} if s.get("src") == "sv" else {}
        for s in slices])
    return types.SimpleNamespace(previews=previews, final=ns["curr_preview"], segs=list(segs), refine=refine,
                                 fm=guard.foreign_mode(), guard=guard, slices=slices, early_at=early_at,
                                 retro_calls=retro_calls, n_live_retro=n_live_retro, recs=recs,
                                 wtext=[s.get("wtext") for s in slices], whisper_calls=fakes.whisper_calls)


def _both(m, monkeypatch, kinds, **kw):
    return _run_meeting(m, monkeypatch, kinds, **kw), _run_meeting(m, monkeypatch, kinds, original=True, **kw)


def _join(m, segs):
    if not segs:
        return ""
    out = segs[0]
    for k in range(1, len(segs)):
        out += m.su.live_join_sep(segs[k - 1], segs[k], "auto") + segs[k]
    return out


# =====================================================================================================================
# 重點 2＋4：每場前兩片一律跳過＋錄音中補換 vs 原本 (每片當場比對、只有錄完補換)
# =====================================================================================================================

@pytest.mark.parametrize("kinds", [
    ["de"] * 6,
    ["fr", "fr", "fr", "fr", "fr"],
    ["de", "zh", "de", "zh", "de", "de"],
    ["vi", "vi", "vi", "zh"],
    ["de", "de", "fail", "de", "de", "de"],
], ids=["de6", "fr5", "de_zh_mixed", "vi_yue", "with_fail"])
def test_foreign_meeting_final_and_refine_same_as_original(m, monkeypatch, kinds):
    """外語會議 (錄完仍是外語模式)：最終逐字稿、高精度稿選片、foreign_mode 和原本一樣；第 3 個要比對的片當場換字，
    錄音中補換在那片就把前兩片換成 Whisper 的字 (原本要錄完才換)。"""
    new, old = _both(m, monkeypatch, kinds)
    assert old.fm and new.fm
    assert (new.final, new.segs, new.refine) == (old.final, old.segs, old.refine)
    assert sorted(new.whisper_calls) == sorted(old.whisper_calls)


def test_third_probe_switches_live_and_backfills_first_two(m, monkeypatch):
    new, old = _both(m, monkeypatch, ["de"] * 4)
    assert old.previews[2] == _join(m, [DE_SV, DE_SV, DE_WH])          # 原本：前兩段一直是亂碼到錄完
    assert new.previews[2] == _join(m, [DE_WH, DE_WH, DE_WH])          # 現在：第 3 片時前兩段一起換掉
    # 12-21 (proposal/sv-early-defer-more)：觸發片先比對、再補前兩片，呼叫順序不同；只看叫了哪幾片 (P230 R8：順序是實作細節)
    assert new.early_at == 2 and sorted(new.whisper_calls) == [0, 1, 2, 3]
    assert new.final == old.final


def test_early_retro_runs_at_most_once_during_recording(m, monkeypatch):
    """foreign_retro_done 只讓錄音中補換跑一次 (外語模式中斷又成立也不再跑)；錄完那次照跑。"""
    kinds = ["de"] * 3 + ["ok"] * 8 + ["de"] * 6
    new = _run_meeting(m, monkeypatch, kinds)
    assert new.n_live_retro == 1 and len(new.retro_calls) == 2


@pytest.mark.parametrize("kinds", [["de"], ["de", "de"], ["de", "de", "zh", "zh"], ["fr", "zh"]],
                         ids=["one", "two", "two_then_zh", "fr_zh"])
def test_foreign_only_one_or_two_slices(m, monkeypatch, kinds):
    """外語只有 1～2 片就結束：待補的片永遠不補 (沒有第 3 個要比對的片)，輸出和原本一樣 (只差那幾片沒有 wtext)。"""
    new, old = _both(m, monkeypatch, kinds)
    assert (new.final, new.refine, new.fm) == (old.final, old.refine, old.fm)
    assert new.early_at is None and not new.fm


def test_foreign_start_then_chinese_differs_by_design(m, monkeypatch):
    """開頭外語、後面改講中文 (錄完時已不是外語模式)：原本前幾段一直是 SenseVoice 的亂碼；現在錄音中就換成 Whisper 的字。
    這是 baa2a14 註解寫明的改善 (不是退步)。"""
    kinds = ["de"] * 4 + ["ok"] * 8
    new, old = _both(m, monkeypatch, kinds)
    assert not old.fm and not new.fm
    assert old.segs[:2] == [DE_SV, DE_SV] and new.segs[:2] == [DE_WH, DE_WH]
    assert new.segs[2:] == old.segs[2:] and new.refine == old.refine


def test_short_foreign_stretch_retro_reaches_back_whole_meeting(m, monkeypatch):
    """提醒：錄音中補換在「外語模式第一次成立」時就換掉整場之前所有判成外語、當時沒換的段落，不限離現在多遠。
    英文會議開頭有 1 片判成外語 (單片誤判)，30 分鐘後有一小段外語 (引述) 讓外語模式短暫成立 → 開頭那片也被換掉。
    原本：錄完時已不是外語模式就不換 (只有外語模式當中的片當場換)。"""
    kinds = ["de"] + ["ok"] * 10 + ["de"] * 5 + ["ok"] * 10
    new, old = _both(m, monkeypatch, kinds, step=60.0)
    assert not old.fm and not new.fm
    assert old.segs[0] == DE_SV and new.segs[0] == DE_SV                 # P223 #4 修法：30 分鐘前那片在遺忘窗外，不換
    # 這段外語在第 14 片成立外語模式 (英文記滿 8 票後每 4 片才比對一次)；前 3 片原本一直是亂碼，現在錄音中換掉
    assert old.segs[11:14] == [DE_SV] * 3 and new.segs[11:14] == [DE_WH] * 3 and new.early_at == 14
    assert new.segs[1:11] == old.segs[1:11] and new.segs[14:] == old.segs[14:] and new.retro_calls == [3, 0]   # 遺忘窗內 3 段


def test_gap_over_forget_window_matches_original(m, monkeypatch):
    """比對片之間隔超過 300 s 遺忘窗：第 1 片的票在補比對時已經太舊 (at 比遺忘窗舊不加)，和原本當場投、之後過期一樣。"""
    kinds = ["de", "zh", "de", "de", "de", "de"]
    times = [0.0, 100.0, 400.0, 408.0, 416.0, 424.0]
    new, old = _both(m, monkeypatch, kinds, times=times)
    assert (new.final, new.refine, new.fm) == (old.final, old.refine, old.fm)
    assert [t for t, _ in new.guard._memory._items] == [t for t, _ in old.guard._memory._items]


@pytest.mark.parametrize("tail_from", [0, 1, 2, 3], ids=["t0", "t1", "t2", "t3"])
def test_tail_only_between_first_three(m, monkeypatch, tail_from):
    """tail_only 在第 1～3 片之間切換 (錄音剛開始就結束)：最終逐字稿／高精度稿／foreign_mode 和原本一樣。"""
    new, old = _both(m, monkeypatch, ["de"] * 5, tail_from=tail_from)
    assert (new.final, new.refine, new.fm) == (old.final, old.refine, old.fm)


def test_whisper_ready_no_longer_matters(m, monkeypatch):
    """319fffb：Whisper 已載好也先跳前兩片 (原本 whisper_ready 就當場比對)。"""
    g = m.g
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    guard.whisper_ready.set()
    assert guard.defer(np.zeros(4), "<|en|>", "t", {}) is True
    assert guard.defer(np.zeros(4), "<|en|>", "t", {}) is True
    assert guard.defer(np.zeros(4), "<|en|>", "t", {}) is False          # 第 3 片：已跳滿


def test_defer_rules(m):
    """defer：每場累計 DEFER_MAX 片、tail_only 不跳、外語模式不跳；記下那片的時間。"""
    g = m.g
    now = [5.0]
    guard = g.ForeignLangGuard(clock=lambda: now[0])
    guard.tail_only = True
    assert guard.defer(np.zeros(4), "<|en|>", "t", {}) is False
    guard.tail_only = False
    out = {}
    assert guard.defer(np.zeros(4), "<|en|>", "t", out) is True and out["probe_deferred"] and guard._pending[0]["t"] == 5.0
    guard.take_pending()
    now[0] = 9.0
    assert guard.defer(np.zeros(4), "<|en|>", "t", {}) is True          # 補完一批：累計 2，不是每批 2
    assert guard.defer(np.zeros(4), "<|en|>", "t", {}) is False
    fg = g.ForeignLangGuard(clock=lambda: 0.0)
    for _ in range(3):
        fg.decide("<|en|>", DE_SV, DE_WH)
    assert fg.foreign_mode() and fg.defer(np.zeros(4), "<|en|>", "t", {}) is False


SEED_DIFF = 2232


def _rand_meeting(rnd):
    n = rnd.randint(1, 16)
    pool = rnd.choice([list(KINDS), ["de", "fr", "vi", "zh"], ["de", "de", "zh", "ok"], ["ok", "zh", "mix", "de"]])
    kinds = [rnd.choice(pool) for _ in range(n)]
    gaps = [rnd.choice([8.0, 8.0, 8.0, 45.0, 120.0, 301.0]) for _ in range(n)]
    times = [sum(gaps[:i]) for i in range(n)]
    tail_from = rnd.choice([None, None] + list(range(n + 1)))
    return kinds, times, tail_from


def test_random_differential_against_original(m, monkeypatch):
    """隨機 3,000 場 (種子 SEED_DIFF；每場 1–16 片、間隔 8／45／120／301 s 混合、tail_only 隨機)：
    - 錄完仍是外語模式的場：最終逐字稿、段落、高精度稿選片、foreign_mode 和原本完全一樣。
    - 不同的場只有「錄音中補換換了原本沒換的段落」：每個不同的段落，現在＝那片 Whisper 文字、原本＝SenseVoice 文字，
      且原本錄完時不是外語模式 (原本錄完補換不會做)。
    - 高精度稿選片、foreign_mode 一律相同。"""
    rnd = random.Random(SEED_DIFF)
    cnt = Counter()
    for _ in range(3000):
        kinds, times, tail_from = _rand_meeting(rnd)
        new, old = _both(m, monkeypatch, kinds, times=times, tail_from=tail_from)
        assert (new.refine, new.fm) == (old.refine, old.fm), (kinds, times, tail_from)
        assert len(new.segs) == len(old.segs)
        if new.final == old.final:
            cnt["same"] += 1
            continue
        cnt["differs"] += 1
        assert not old.fm, (kinds, times, tail_from)
        for a, b, rec in zip(new.segs, old.segs, new.recs):
            if a != b:
                assert a == m.su.clean_live_segment(rec["wtext"].strip()) and b == m.su.clean_live_segment(rec["text"], "auto")
    assert cnt["same"] > 2000 and cnt["differs"] > 20, cnt


# ---- 重點 4 的副作用 ----

def test_incremental_preview_equals_full_rebuild(m, monkeypatch):
    """錄音中補換重組 curr_preview 之後，後面的增量組字 (live_join_sep(live_segments[-2], …)) 和整份重組一樣；
    stt_chars 用 curr_preview 算，跟著一致。隨機 500 場 (種子 SEED_DIFF+1)，每片之後都比。"""
    rnd = random.Random(SEED_DIFF + 1)
    for _ in range(500):
        kinds, times, tail_from = _rand_meeting(rnd)
        new = _run_meeting(m, monkeypatch, kinds, times=times, tail_from=tail_from)
        assert new.final == _join(m, new.segs)


def test_retro_twice_does_not_double_replace(m, monkeypatch):
    """錄音中換過的段落 rec 沒標 use (retro_foreign_segments 不寫回)：錄完那次照樣再換一次。
    文字一樣 (都從 rec 的 wtext 重算，不是在已換過的字上再換)，只是錄完的 n_retro 又把它們算進去 (log「開頭 n 段」重複計數)。"""
    new = _run_meeting(m, monkeypatch, ["de"] * 4)
    assert new.retro_calls == [2, 2]                                   # 錄音中 2 段、錄完又 2 段 (同樣兩段)
    assert all(r.get("use") is None for r in new.recs[:2])
    assert new.segs == [DE_WH] * 4


def test_premap_prefix_breaks_when_early_retro_changes_consumed_text(m, monkeypatch):
    """提醒：錄音中補換改到錄音中預先整理已經用掉的前段時 (會議中途才成立外語模式)，_premap_prefix 對不上，
    錄完 premap_reusable 為 False (預先整理白做，錄完整份重整)；之後錄音中 live[done_upto:end] 的位置也跟著偏。
    原本只有錄完仍是外語模式時才會這樣；現在錄完不是外語模式也會。"""
    mm = importlib.import_module("meeting_minutes")
    kinds = ["de"] + ["ok"] * 6 + ["de"] * 5 + ["ok"] * 8
    new = _run_meeting(m, monkeypatch, kinds, step=60.0)
    before = _join(m, [DE_SV] + new.segs[1:7])                          # 第 7 片之前預先整理看到的前段 (當時第 0 段還是亂碼)
    prefix = m.su.tidy_live_transcript(before)
    final = m.su.tidy_live_transcript(new.final)
    assert new.early_at is not None and new.early_at > 6
    # P223 #4 修法 (只換遺忘窗內)：中途才成立的外語模式不會回頭改到 7 片前 (預先整理已用掉的前段)，prefix 照樣對得上
    assert mm.premap_reusable(["- note"], prefix, "en", final, "en")


def test_live_translate_gets_sv_text_before_retro():
    """提醒：即時翻譯在補換之前就收到那段 SenseVoice 的字 (_live_tr.add 在 1693 行，錄音中補換在 1699 行)，補換後不重送；
    錄音中網頁的逐字稿前兩段改成 Whisper 的字，翻譯欄還是亂碼翻出來的 (原本兩邊都是亂碼)。"""
    fn = _pipeline_fn()
    node = next(n for n in ast.walk(fn) if isinstance(n, ast.If) and "foreign_retro_done" in ast.unparse(n.test))
    add_line = next(n.lineno for n in ast.walk(fn) if isinstance(n, ast.Attribute) and n.attr == "add"
                    and "_live_tr" in ast.unparse(n.value))
    assert add_line < node.lineno
    assert "_live_tr" not in ast.unparse(node)


# =====================================================================================================================
# 重點 3：LanguageMemory.add(lang, at=None) 對 Whisper 引擎 (at 一律 None) 行為不變
# =====================================================================================================================

def _eng():
    sys.path.insert(0, str(ROOT)) if str(ROOT) not in sys.path else None
    return importlib.import_module("hailo_whisper.engine")


def _old_memory_cls(eng):
    class _OldMemory(eng.LanguageMemory):
        """ff73bc9 的 hailo_whisper/engine.py LanguageMemory.add (原樣抄)。dominant／seen 沒改，沿用。"""

        def add(self, lang):
            now = self.clock()
            self._items = [(t, lg) for t, lg in self._items if now - t <= self.forget_sec]
            if lang:
                self._items = (self._items + [(now, lang)])[-self.size:]
    return _OldMemory


SEED_MEM = 2233


def test_language_memory_unchanged_for_whisper_engine():
    """隨機 4,000 串 (種子 SEED_MEM；每串 1–60 次 add，時鐘單調不減，步長含 0／300／301 邊界)：新版 add(lang) 和 ff73bc9 舊版
    每一步 _items、dominant()、seen() 完全一樣。Whisper 引擎用的時鐘是 time.monotonic (不會倒退)。"""
    eng = _eng()
    Old = _old_memory_cls(eng)
    assert eng.LanguageMemory().clock is time.monotonic
    rnd = random.Random(SEED_MEM)
    langs = [None, "", "zh", "ja", "ko", "other", "foreign", "ok"]
    steps = [0.0, 0.0, 0.5, 8.0, 45.0, 120.0, 299.0, 300.0, 301.0, 600.0]
    n_ops = 0
    for _ in range(4000):
        now = [rnd.uniform(0, 1e6)]
        size = rnd.choice([3, 5, 8])
        new, old = eng.LanguageMemory(size=size, clock=lambda: now[0]), Old(size=size, clock=lambda: now[0])
        for _ in range(rnd.randint(1, 60)):
            now[0] += rnd.choice(steps)
            lg = rnd.choice(langs)
            new.add(lg)
            old.add(lg)
            n_ops += 1
            assert new._items == old._items
            assert new.dominant() == old.dominant()
            assert all(new.seen(x) == old.seen(x) for x in ("zh", "foreign", "other"))
    assert n_ops > 100000


def test_language_memory_at_boundary_and_order():
    eng = _eng()
    now = [1000.0]
    mem = eng.LanguageMemory(clock=lambda: now[0])
    mem.add("foreign", at=700.0)                                       # 正好 300 s：加 (和過濾的 <= 一致)
    mem.add("foreign", at=699.9)                                       # 比遺忘窗舊：不加
    assert [t for t, _ in mem._items] == [700.0]
    mem.add("ok")                                                      # 現在
    mem.add("foreign", at=800.0)                                       # 補的票插在中間 (依時間排序)
    assert [t for t, _ in mem._items] == [700.0, 800.0, 1000.0]
    small = eng.LanguageMemory(size=2, clock=lambda: now[0])
    small.add("ok")
    small.add("foreign", at=900.0)                                     # 比現有的舊：排序後取最近 2 個
    small.add("foreign", at=950.0)
    assert [t for t, _ in small._items] == [950.0, 1000.0]


def test_backfilled_vote_uses_slice_time_through_voice_pipeline(m, monkeypatch):
    """voice_pipeline._backfill_deferred_probes 把 defer 記的時間傳給 decide (票記那片當時的時間)。"""
    g, vp = m.g, m.vp
    _install(monkeypatch, _Fakes(["de", "de", "de"]))
    now = [100.0]
    guard = g.ForeignLangGuard(clock=lambda: now[0])
    a = np.zeros(16000, dtype=np.float32)
    assert guard.defer(a, "<|en|>", DE_SV, {})
    now[0] = 350.0
    vp._backfill_deferred_probes(guard)
    assert [t for t, _ in guard._memory._items] == [100.0]


# =====================================================================================================================
# 重點 1：外層 finally 用 self._lang_guard；背景 hold(None) 與下一場 hold(600, warm=True) 的先後
# =====================================================================================================================

class _HoldRec:
    def __init__(self):
        self.calls = []

    def hold(self, idle_sec, warm=False, timeout=90.0):
        self.calls.append((idle_sec, warm))
        return bool(warm)


class _SyncThreading:
    """threading 換成同步執行 (只給 finally 那段用)。"""

    def __init__(self):
        self.started = []

    def Thread(self, target=None, args=(), daemon=None, name=None):
        outer = self

        class T:
            def start(self):
                outer.started.append(name)
                target(*args)
        return T()


def _exec_finally(self_obj, monkeypatch, threading_mod, job_guard="same"):
    rec = _HoldRec()
    monkeypatch.setitem(sys.modules, "stt_worker", types.SimpleNamespace(stt_worker=rec))
    jg = getattr(self_obj, "_lang_guard", None) if job_guard == "same" else job_guard
    exec(_finally_guard_code(), _finally_globals(self_obj, threading_mod, jg))
    return rec


def test_finally_resets_own_guard(m, monkeypatch):
    """同一場：finally 把這場的 guard 設 tail_only (還在重試的開錄預載停手)、背景 hold(None)、清掉 self._lang_guard。"""
    ga = m.g.ForeignLangGuard()
    me = types.SimpleNamespace(_lang_guard=ga)
    th = _SyncThreading()
    rec = _exec_finally(me, monkeypatch, th)
    assert ga.tail_only and me._lang_guard is None and rec.calls == [(None, False)] and th.started == ["stt-hold-reset"]


def test_finally_noop_without_guard(m, monkeypatch):
    me = types.SimpleNamespace(_lang_guard=None)
    rec = _exec_finally(me, monkeypatch, _SyncThreading())
    assert rec.calls == []


def test_window_where_next_job_starts_before_finally():
    """#1 的前提 (通過＝記錄現況)：
    (a) 調校模式／沒有人聲的路徑先設 state = "done"，再 await ws 廣播 completed，然後才 return 進 finally；
    (b) start_record 只看 state 是不是 recording／processing；
    (c) _pipeline_worker 從開頭到 self._lang_guard = lang_guard 之間沒有 await (新的一場第一步就設好)。
    所以 (a) 那個 await 期間按開始，新一場的 self._lang_guard 會在舊一場的 finally 之前設好。"""
    fn = _pipeline_fn()
    branch = next(n for n in ast.walk(fn) if isinstance(n, ast.If) and ast.unparse(n.test) == "bypass_summary or no_speech")
    s = ast.unparse(branch)
    i_done = s.index("self.status.state = 'done'")
    i_await = s.index("await ws_manager.broadcast('completed'")
    i_ret = s.rindex("return")
    assert i_done < i_await < i_ret
    assert "if self.status.state in ('recording', 'processing'):" in ast.unparse(
        next(n for n in ast.walk(ast.parse(MM_SRC)) if isinstance(n, ast.AsyncFunctionDef) and n.name == "start_record"))
    assign = next(n for n in ast.walk(fn) if isinstance(n, ast.Assign)
                  and any(ast.unparse(t) == "self._lang_guard" for t in n.targets) and ast.unparse(n.value) == "lang_guard")
    nested = [n for n in ast.walk(fn) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)) and n is not fn]
    inner = {id(x) for nd in nested for x in ast.walk(nd)}
    awaits = [n.lineno for n in ast.walk(fn) if isinstance(n, ast.Await) and id(n) not in inner and n.lineno < assign.lineno]
    assert awaits == [], awaits


# P223 #1：12-19 localnote@pc 已修，strict xfail 拿掉
def test_finally_of_old_job_does_not_touch_new_job_guard(m, monkeypatch):
    g = m.g
    ga, gb = g.ForeignLangGuard(), g.ForeignLangGuard()
    me = types.SimpleNamespace(_lang_guard=ga)                          # 舊一場 A 開錄
    ga.tail_only = True                                                 # A 錄完 (1955 行)
    me._lang_guard = gb                                                 # A 還在 await 廣播時，B 開錄 (1531 行，沒有 await)
    _exec_finally(me, monkeypatch, _SyncThreading(), job_guard=ga)      # A 的 finally
    assert not gb.tail_only and gb.should_probe("<|en|>"), "B 的 guard 被設成 tail_only：整場不再比對外語"


class _GatedStt:
    """假 stt_worker：每個執行緒呼叫 hold 時先停在自己的 Event，由測試決定誰先做 (模擬 stt_worker._lock 被別人拿著時的排隊)。"""

    def __init__(self):
        self.gates, self.arrived, self.done = {}, {}, {}
        self.idle = "default"
        self.calls = []

    def _ev(self, d, name):
        return d.setdefault(name, threading.Event())

    def hold(self, idle_sec, warm=False, timeout=90.0):
        name = threading.current_thread().name
        self._ev(self.arrived, name).set()
        assert self._ev(self.gates, name).wait(5.0)
        self.idle = idle_sec if idle_sec else "default"
        self.calls.append((name, idle_sec, warm))
        self._ev(self.done, name).set()
        return bool(warm)


def _hold_threads(m, monkeypatch, reset_first):
    """A 錄完 finally 起背景收尾 (stt-hold-reset)，B 開錄 (self._lang_guard＝gb) 起預載 (warmB)。P223 修法：兩邊都在 _GUARD_HOLD_LOCK 裡，
    預載每次加序號；收尾只在序號沒變、而且沒有新一場時才 hold(None)。reset_first：收尾先拿到鎖 (卡在 stt_worker 裡) 再開 B。"""
    mm = importlib.import_module("meeting_minutes")
    stt = _GatedStt()
    monkeypatch.setitem(sys.modules, "stt_worker", types.SimpleNamespace(stt_worker=stt))
    ga, gb = m.g.ForeignLangGuard(), m.g.ForeignLangGuard()
    me = types.SimpleNamespace(_lang_guard=ga)
    if reset_first:
        exec(_finally_guard_code(), _finally_globals(me, threading, ga))
        assert stt._ev(stt.arrived, "stt-hold-reset").wait(5.0)            # 收尾已經在鎖裡、卡在 stt_worker
        me._lang_guard = gb                                                 # B 開錄
        tb = threading.Thread(target=mm._warm_whisper_for_lang_guard, args=(gb, 1, 0.0), name="warmB", daemon=True)
        tb.start()
        assert not stt._ev(stt.arrived, "warmB").wait(0.3)                  # B 的預載排在鎖後面
        stt._ev(stt.gates, "stt-hold-reset").set()
        assert stt._ev(stt.done, "stt-hold-reset").wait(5.0)
        assert stt._ev(stt.arrived, "warmB").wait(5.0)
        stt._ev(stt.gates, "warmB").set()
        tb.join(5.0)
    else:
        class _Deferred:                                                    # finally 起的收尾執行緒先不跑 (排隊中)
            started = []

            def Thread(self, target=None, args=(), daemon=None, name=None):
                outer = self

                class T:
                    def start(self):
                        outer.started.append((target, args))
                return T()
        dt = _Deferred()
        exec(_finally_guard_code(), _finally_globals(me, dt, ga))          # A 的 finally：記下序號、收尾執行緒排隊
        me._lang_guard = gb                                                 # B 開錄、預載先做 (序號 +1、hold 600)
        stt._ev(stt.gates, "warmB").set()
        tb = threading.Thread(target=mm._warm_whisper_for_lang_guard, args=(gb, 1, 0.0), name="warmB", daemon=True)
        tb.start()
        tb.join(5.0)
        stt._ev(stt.gates, threading.current_thread().name).set()
        for target, args in dt.started:                                     # A 的收尾這時才跑
            target(*args)
    return stt, mm.LANG_GUARD_HOLD_SEC


def test_reset_holding_lock_then_next_warm_keeps_hold(m, monkeypatch):
    stt, hold_sec = _hold_threads(m, monkeypatch, reset_first=True)
    assert stt.idle == hold_sec and [c[0] for c in stt.calls] == ["stt-hold-reset", "warmB"]


def test_next_warm_before_old_reset_is_not_cancelled(m, monkeypatch):
    """P223 #2：B 的預載先做 (序號 +1)，A 的收尾晚到 → 看到序號變了不 hold(None)，B 的 600 留著。"""
    stt, hold_sec = _hold_threads(m, monkeypatch, reset_first=False)
    assert stt.idle == hold_sec and [c[0] for c in stt.calls] == ["warmB"]


def test_warm_stops_when_tail_only_and_resets_after_late_success(m, monkeypatch):
    """_warm_whisper_for_lang_guard：每次重試前看 tail_only；載好的同時錄音剛結束就補 hold(None)。"""
    mm = importlib.import_module("meeting_minutes")
    rec = _HoldRec()
    monkeypatch.setitem(sys.modules, "stt_worker", types.SimpleNamespace(stt_worker=rec))
    g1 = m.g.ForeignLangGuard()
    g1.tail_only = True
    assert mm._warm_whisper_for_lang_guard(g1, tries=3, wait_s=0) is False and rec.calls == [] and g1.whisper_ready.is_set()
    g2 = m.g.ForeignLangGuard()

    def hold(idle_sec, warm=False, timeout=90.0):
        rec.calls.append((idle_sec, warm))
        if warm:
            g2.tail_only = True                                         # 載好的同時錄完
        return bool(warm)
    monkeypatch.setitem(sys.modules, "stt_worker", types.SimpleNamespace(stt_worker=types.SimpleNamespace(hold=hold)))
    rec.calls.clear()
    assert mm._warm_whisper_for_lang_guard(g2, tries=3, wait_s=0) is True
    assert rec.calls == [(mm.LANG_GUARD_HOLD_SEC, True), (None, False)]


def _child_hold_eval():
    """stt_worker._child_main 裡 hold 指令的 idle_sec／warm 判斷 (3c8430e)，從原始碼取出來在本行程 exec (不開子行程)。"""
    tree = ast.parse(STW_SRC)
    fn = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "_child_main")
    blk = next(n for n in ast.walk(fn) if isinstance(n, ast.If) and ast.unparse(n.test) == "cmd == 'hold'")
    pick = [st for st in blk.body if isinstance(st, ast.Assign) and ast.unparse(st.targets[0]) in ("req", "sec", "ok", "idle_sec")]
    warm_if = next(st for st in blk.body if isinstance(st, ast.If) and "warm" in ast.unparse(st.test))
    code = compile(ast.Module(body=pick, type_ignores=[]), "<stt_worker hold>", "exec")
    warm_expr = compile(ast.Expression(body=warm_if.test), "<stt_worker warm>", "eval")

    def run(payload, default=7.0):
        ns = {"payload": payload, "IDLE_RELEASE_SEC": default}
        exec(code, ns)
        return ns["idle_sec"], bool(eval(warm_expr, {"req": ns["req"]}))
    return run


@pytest.mark.parametrize("payload,want", [
    ({"idle_sec": 600.0, "warm": True}, (600.0, True)),
    ({"idle_sec": True}, (7.0, False)),
    ({"idle_sec": False}, (7.0, False)),
    ({"idle_sec": float("inf")}, (86400.0, False)),
    ({"idle_sec": 1e12}, (86400.0, False)),
    ({"idle_sec": float("nan")}, (7.0, False)),
    ({"idle_sec": 5, "warm": "false"}, (5.0, False)),
    ({"idle_sec": None, "warm": 1}, (7.0, False)),
    (None, (7.0, False)),
], ids=["normal", "bool_true", "bool_false", "inf", "huge", "nan", "warm_str", "warm_int", "no_payload"])
def test_child_hold_parsing(payload, want):
    assert _child_hold_eval()(payload) == want


# =====================================================================================================================
# 重點 5：小聲放大的 VAD 接法 (以 09073a6 為準；開關兩邊都明確設 env，不依賴預設值)
# =====================================================================================================================

def _tone(rms_db, seconds=3.0, sr=16000, seed=None):
    t = np.arange(int(seconds * sr)) / sr
    a = (10 ** (rms_db / 20)) * np.sqrt(2) * np.sin(2 * np.pi * 220 * t)
    if seed is not None:
        a = a + np.random.default_rng(seed).normal(0, 10 ** (rms_db / 20) * 0.3, a.size)
    return a.astype(np.float32)


def _spy_vad(monkeypatch, eng, result=lambda a: len(a) / 16000):
    seen = []

    def vad(a):
        seen.append(np.array(a, copy=True))
        return result(a)
    monkeypatch.setattr(eng, "speech_seconds", vad)
    return seen


def test_vad_on_gain_input_is_scaled_copy(monkeypatch):
    eng = _eng()
    monkeypatch.setenv("PI5_WHISPER_QUIET_VAD_ON_GAIN", "1")
    seen = _spy_vad(monkeypatch, eng)
    a = _tone(-62, seed=2235)
    orig = a.copy()
    g = eng.quiet_boost_gain_db(a)
    peak = float(np.max(np.abs(a)))
    assert g is not None and len(seen) == 1
    assert seen[0].dtype == np.float32 and abs(float(np.max(np.abs(seen[0]))) - eng.QUIET_TARGET_PEAK) < 1e-6
    assert np.allclose(seen[0], a * (eng.QUIET_TARGET_PEAK / peak), atol=1e-7)   # 放大到峰值 0.5，clip 不會動到
    assert np.array_equal(a, orig)                                                # 原始音訊沒被改
    assert abs(g - 20 * np.log10(eng.QUIET_TARGET_PEAK / peak)) < 1e-9


@pytest.mark.parametrize("val", ["0", "0.0", "false", "off", "no", " OFF "], ids=["0", "0.0", "false", "off", "no", "OFF_sp"])
def test_vad_on_gain_off_uses_raw_audio(monkeypatch, val):
    eng = _eng()
    monkeypatch.setenv("PI5_WHISPER_QUIET_VAD_ON_GAIN", val)
    seen = _spy_vad(monkeypatch, eng)
    a = _tone(-62)
    eng.quiet_boost_gain_db(a)
    assert np.array_equal(seen[0], a)


@pytest.mark.parametrize("val", ["0", "1"])
def test_zero_peak_not_sent_to_vad(monkeypatch, val):
    eng = _eng()
    monkeypatch.setenv("PI5_WHISPER_QUIET_VAD_ON_GAIN", val)
    seen = _spy_vad(monkeypatch, eng)
    assert eng.quiet_boost_gain_db(np.zeros(48000, dtype=np.float32)) is None and seen == []


@pytest.mark.parametrize("val", ["0", "1"])
def test_ratio_gate_uses_vad_seconds(monkeypatch, val):
    eng = _eng()
    monkeypatch.setenv("PI5_WHISPER_QUIET_VAD_ON_GAIN", val)
    _spy_vad(monkeypatch, eng, result=lambda a: 0.5)                 # 3 秒裡 0.5 秒 (< 3 成)
    assert eng.quiet_boost_gain_db(_tone(-62)) is None
    _spy_vad(monkeypatch, eng, result=lambda a: 1.0)
    assert eng.quiet_boost_gain_db(_tone(-62)) is not None


def test_vad_sees_louder_audio_than_whisper_when_gain_capped(monkeypatch):
    """提醒：PI5_WHISPER_QUIET_MAX_GAIN_DB 有設時，VAD 看的是放大到峰值 0.5 的音訊，但實際送 Whisper 的只放大到上限；
    VAD 判斷的那份比 Whisper 收到的大聲 (例：−62 dB 的片峰值 0.0011，上限 24 dB 時送出峰值約 0.018，VAD 看的是 0.5)。"""
    eng = _eng()
    monkeypatch.setenv("PI5_WHISPER_QUIET_VAD_ON_GAIN", "1")
    monkeypatch.setenv("PI5_WHISPER_QUIET_MAX_GAIN_DB", "24")
    seen = _spy_vad(monkeypatch, eng)
    a = _tone(-62)
    g = eng.quiet_boost_gain_db(a)
    sent = eng.boost_quiet_speech(a, g)
    assert g == 24.0 and float(np.max(np.abs(sent))) < 0.05 < float(np.max(np.abs(seen[0])))


# =====================================================================================================================
# 重點 6：LLM 修同音字 (_run_fix) 的常用詞保護與「百分之＋數字」
# =====================================================================================================================

FREQ = {"進行": 50000, "成本": 30000, "形成": 40000, "分析": 30000, "旅行": 20000, "大家": 90000, "中絕": 600}


@pytest.fixture()
def tp(m):
    return importlib.import_module("transcript_polish")


def _fix(tp, monkeypatch, src, llm_out, freq=FREQ, protect="jieba"):
    async def fake_complete(*a, **k):
        return llm_out
    monkeypatch.setattr(tp, "_complete", fake_complete)
    monkeypatch.setattr(tp, "_word_freq", lambda: (lambda w: freq.get(w, 0)) if freq is not None else None)
    monkeypatch.setattr(tp, "CSC_PROTECT_WORDS", protect)
    stats = {"accepted_edits": 0, "rejected_edits": 0}
    out = asyncio.run(tp._run_fix(src, stats, None))
    return out, stats


def test_fix_reverts_common_word_broken(tp, monkeypatch):
    out, st = _fix(tp, monkeypatch, "我們進行成本分析", "我們進形成本分析")
    assert out == "我們進行成本分析" and st == {"accepted_edits": 0, "rejected_edits": 1}


def test_fix_off_or_no_dict_keeps_old_behavior(tp, monkeypatch):
    assert _fix(tp, monkeypatch, "我們進行成本分析", "我們進形成本分析", protect="off")[0] == "我們進形成本分析"
    assert _fix(tp, monkeypatch, "我們進行成本分析", "我們進形成本分析", freq=None)[0] == "我們進形成本分析"


def test_fix_percent_protected(tp, monkeypatch):
    out, st = _fix(tp, monkeypatch, "已經完成百分之八十五", "已經完成百分至八十五")
    assert out == "已經完成百分之八十五" and st["accepted_edits"] == 0


# P223 #3：12-19 localnote@pc 已修，strict xfail 拿掉
def test_fix_protection_survives_one_char_insert(tp, monkeypatch):
    src = "我們進行成本分析，大家好"
    llm = "我們進形成本分析，大家都好"                                   # 行→形 (同音、壞) ＋補「都」(1 字、行中間、收)
    new, edits = tp.accept_homophone_edits(src, llm, ())
    assert new == llm and edits["accepted"] == 2                       # 兩處都被 accept_homophone_edits 收
    out, _ = _fix(tp, monkeypatch, src, llm)
    assert "進行" in out, out


def test_fix_good_insert_alone_still_accepted(tp, monkeypatch):
    out, st = _fix(tp, monkeypatch, "我們進行成本分析，大家好", "我們進行成本分析，大家都好")
    assert out == "我們進行成本分析，大家都好" and st["accepted_edits"] == 1


def test_fix_can_revert_a_correct_edit_when_wrong_pair_is_common(tp, monkeypatch):
    """提醒 (機制；詞頻是假的)：STT 錯字剛好和鄰字組成常用詞、改對後的 2 字不在詞典裡時，正確的修改會被退回。
    「會議中絕議」→「會議中決議」：「中絕」假設詞頻 600 ≥ 500、「中決」0 → 退回成錯字。真實 jieba 的比例 Mac 量不到。"""
    out, _ = _fix(tp, monkeypatch, "會議中絕議通過", "會議中決議通過")
    assert out == "會議中絕議通過"


def test_fix_partial_revert_makes_hybrid(tp, monkeypatch):
    """提醒：LLM 一次換 2 字 (同音)，逐字退回時只退其中一字 → 結果是原文和 LLM 都沒有的組合。
    「旅行成本」→ LLM「旅形程本」：「旅行」常用 → 退回行；「成本」不在 (假) 詞頻表 → 程留著 → 「旅行程本」。"""
    freq = {k: v for k, v in FREQ.items() if k != "成本"}
    out, _ = _fix(tp, monkeypatch, "旅行成本很高", "旅形程本很高", freq=freq)
    assert out == "旅行程本很高"
