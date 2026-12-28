# -*- coding: utf-8 -*-
"""P240 (agy@mac，2026-12-23)：審查「⑩ svauto-lazy-npu 疊到 ⑦⑧⑨ 上」(PC trial/stack-7-8-9-10＝03265a4＝Mac 5e7488d) 的重現測試。只報不修。

審查對象：git diff 846cc18 5e7488d (⑩ cherry-pick 的 2 個 commit)。疊合前＝846cc18 (⑦⑧⑨ 的頭＝PC 353d8f0)。
報告：~/wrk_herdr_agy/mac_reports/P240-localnote-stack-7-8-9-10.md。
這個檔只在疊合後的分支上跑：ForeignLangGuard 沒有 on_first_need、sv_lang_guard 沒有 short_latin_garbage、
或 meeting_minutes 沒有 LANG_GUARD_LAZY_NPU 就整檔 skip。

做法：
- 沿用 P228／P232／P236 的 harness (tests/test_review_sv_early_p228.py 的 m fixture、假 sv_worker／stt_worker；
  test_review_sv_foreign_start_p232._slice_block＝meeting_minutes 切片迴圈原始碼；test_review_sv_foreign_overflow_p236._end＝錄完收尾原始碼)。
  只 import、不改。
- 新加「有時間的排程」(_run_timed)：切片每 STEP 秒錄好一片，單一切片 worker 依序處理 (開始＝max(錄好的時間, 上一片做完))；
  SenseVoice 每片 SV_COST 秒、Whisper 每次 W_COST 秒；guard 的時鐘＝這個假時鐘 (不 sleep)。
  Whisper 什麼時候能用：
    pre  (＝846cc18：開錄就卸 LLM、先載 Whisper)：開錄後 delay 秒載好；
    post (＝5e7488d：第一次要比對 on_first_need 才卸 LLM、載 Whisper)：觸發後 delay 秒載好；還沒觸發時 NPU 上是 LLM (輪流模式)，
         stt_worker 開不了 Whisper → RuntimeError (whisper_probe_npu 回 None)。
  Whisper 還沒載好時叫它：等到載好 (stt_worker.transcribe 和 hold(warm)／卸 LLM 的 stt_worker.paused() 是同一把鎖) 再做。
  pre 用同一份 5e7488d 的程式、on_first_need 不設 (＝_fire_first_need 什麼都不做)：voice_pipeline 在 846cc18..5e7488d 沒改，
  sv_lang_guard 只多 on_first_need 這個觸發點；報告另在 846cc18／5e7488d 的 archive 複本各跑同一組情境確認 pre＝846cc18。
- 開錄接線 (請看 5、突變)：從 meeting_minutes.py 用 ast 取出「if live_uses_npu(...) …」到「self._start_live_translate(...)」那幾句，
  配假的 _ensure_npu_for_whisper／lazy_npu_on_first_need／asyncio exec；開關關掉用 monkeypatch.setenv 後另載一份 meeting_minutes
  (不放進 sys.modules)。
- 中日韓英輸入：每一項都有。中＝中文會議 (整場 zh，中段一片標 en 或中文被標 ko)；日／韓＝真的日／韓文會議，以及外語被標 ja／ko；
  英＝英文會議，以及英文被標 ko。外語會議的對照：馬來 (ms)、西 (es)、法 (fr)。
- 隨機：random.Random(SEED_FLOW＝2401)，N_FLOW 場隨機會議 (每場 12～24 片)，驗「Whisper 一定在觸發之後才叫」等不變量。
- 會失敗的 (審查判定為問題的) 寫 strict xfail；不改 code_dispatcher/、hailo_whisper/、tools/e2e/，也不改 PC 的測試檔。
- 字元：檔案是 UTF-8。日文、韓文、法／西／馬來文直接寫；這個檔沒有全形空白 (U+3000)、零寬字元 (U+200B 等)、半形片假名、
  Jamo、全形拉丁字母。
- 測試執行時不呼叫 git，不讀真的 live_asr.json、紀要、逐字稿；人名用「Encik Wang」這類假名。時間一律是假時鐘，不 sleep
  (執行緒測試只用 threading.Event 控制交錯，等待上限 5 s)。
未在 Windows／Pi 驗證；未用真實資料驗證 (只用自己造的切片文字、合成音訊)。
"""
import ast
import asyncio
import functools
import importlib.util
import random
import threading
import types

import numpy as np
import pytest

import test_review_sv_early_p228 as T

_HAS = ("self.on_first_need" in T.GUARD_SRC and "def short_latin_garbage(" in T.GUARD_SRC
        and "LANG_GUARD_LAZY_NPU = " in T.MM_SRC)
if not _HAS:
    pytest.skip("這檔只審 ⑦⑧⑨＋⑩ 疊合的分支 (on_first_need＋short_latin_garbage＋LANG_GUARD_LAZY_NPU)", allow_module_level=True)

import test_review_sv_foreign_overflow_p236 as Q  # noqa: E402
import test_review_sv_foreign_start_p232 as P  # noqa: E402
from test_review_sv_early_p228 import m  # noqa: E402,F401  (module fixture)

NEU, UNK = T.NEU, T.UNK
STEP, SV_COST, W_COST = 6.0, 0.4, 1.2
DELAYS = (0.0, 13.0, 60.0)     # PC 補充：Whisper 載入延遲 0／13 (卸 LLM 6.7＋載入 5.7)／60 s (卸 LLM 碰上 4B 正在載入)
SEED_FLOW, N_FLOW = 2401, 60
L4 = ["zh", "ja", "ko", "en"]
FOREIGN = ["ms", "es", "fr"]

FR_W = "Nous allons discuter du calendrier de formation la semaine prochaine."
ES_W = T.ES_WH
MS_W = "Encik Wang akan hantar laporan jualan minggu depan."
F_W = {"ms": MS_W, "es": ES_W, "fr": FR_W}
HEAD_SV = {"ja": ("<|ja|>", T.JA_JUNK), "ko": ("<|ko|>", Q.KO_MS_JUNK)}
X = {
    # 外語 F 被 SenseVoice 標 ja／ko (假名／諺文亂碼)，Whisper 寫 F 的原文 → 判外語
    **{f"h_{L}_{F}": HEAD_SV[L] + (F_W[F], NEU) for L in ("ja", "ko") for F in FOREIGN},
    "h_en_en": ("<|ko|>", T.KO_JUNK, "We will discuss the training schedule for the sales team.", NEU),   # 英文被標 ko
    # 觸發片 (標 en、判外語)
    **{f"t_{F}": ("<|en|>", T.EN_JUNK, F_W[F], NEU) for F in FOREIGN},
    "t_en": ("<|en|>", T.EN_ACC_SV, T.EN_ACC_WH, NEU),
    "short": ("<|en|>", "Thank you.", "Thank you.", NEU),           # 當場比對、判看不出來 (Whisper 2 個字)
    "zh": T.KINDS["zh"],
    "en_ok": T.KINDS["en"],                                         # 真英文 (判支援)
    "ja_ok": T.KINDS["ja"], "ko_ok": T.KINDS["ko"],                 # 真日／韓文
    "zh_ko": ("<|ko|>", "我們下週", "我們下週二再開會", NEU),         # 中文被標 ko：Whisper 寫中文 → 判支援
    "zh_en": ("<|en|>", "OK", "OK.", NEU),                          # 中文會議中段一片標 en (Whisper 寫 OK)
    "sv_fail": ("<|zh|>", "", "王經理週五回報交期", NEU),              # SenseVoice 這片失敗 (RuntimeError)，Whisper 寫中文
}


def _kinds(monkeypatch):
    Q._kinds(monkeypatch)
    for k, v in X.items():
        monkeypatch.setitem(T.KINDS, k, v)


def _head(L, F):
    """外語會議開頭標 L 的片：L＝ja／ko 時是外語 F 被標 L；L＝en 是英文被標 ko (F 不用)。"""
    return "h_en_en" if L == "en" else f"h_{L}_{F}"


def _trig(L, F):
    return "t_en" if L == "en" else f"t_{F}"


# =====================================================================================================================
# 有時間的排程 (請看 2、3)
# =====================================================================================================================

class _TimedFakes(T._Fakes):
    """SenseVoice／Whisper 花假時間；Whisper 在 ready[0] 之前叫要等到 ready[0]；ready[0] is None＝NPU 上是 LLM (開不了 Whisper)。"""

    def __init__(self, kinds, now, ready):
        super().__init__(kinds)
        self.now, self.ready, self.waits, self.npu = now, ready, [], []

    def sv(self, audio, language=None):
        self.now[0] += SV_COST
        if self.kinds[int(audio[0])] == "sv_fail":
            raise RuntimeError("fake: sv_worker 子行程掛了")
        return super().sv(audio, language)

    def whisper(self, audio, language=None, **kw):
        k, r = int(audio[0]), self.ready[0]
        if r is None:
            self.whisper_calls.append(k)
            self.npu.append((k, "LLM"))
            self.waits.append((k, None))
            raise RuntimeError("fake: HAILO_OUT_OF_PHYSICAL_DEVICES (NPU 上是 LLM)")
        self.npu.append((k, "Whisper"))
        if self.now[0] < r:
            self.waits.append((k, round(r - self.now[0], 3)))
            self.now[0] = r
        self.now[0] += W_COST
        return super().whisper(audio, language, **kw)


def _run_timed(m, monkeypatch, kinds, version="post", delay=13.0, step=STEP, end=True, tail_from=None, flip_tail_at=None,
               wire=None):
    """一場 SenseVoice＋語系自動的錄音 (真的切片迴圈＋錄完收尾原始碼) 在假時鐘上跑。version：pre＝846cc18、post＝5e7488d。
    tail_from：從這片起 tail_only (錄音已結束、尾端切片)。flip_tail_at：這片 should_probe 之後、defer 之前才設 tail_only (競態)。
    wire＝True／False：不看 version，改用 meeting_minutes 的開錄接線 (_wire，LANG_GUARD_LAZY_NPU＝wire) 決定掛不掛回呼、開錄先不先載 Whisper。"""
    vp = m.vp
    _kinds(monkeypatch)
    now = [0.0]
    ready = [float(delay) if version == "pre" else None]
    fakes = _TimedFakes(kinds, now, ready)
    T._install(monkeypatch, fakes)
    base = Q._guard_class(m, monkeypatch, "post")
    cur = [None]

    class G(base):
        def should_probe(self, sv_lang):
            r = super().should_probe(sv_lang)
            if flip_tail_at is not None and cur[0] == flip_tail_at:
                self.tail_only = True
            return r
    guard = G(clock=lambda: now[0])
    fires = []

    def cb():
        fires.append((cur[0], now[0]))
        ready[0] = now[0] + float(delay)
    if wire is not None:
        res = _wire(wire, guard, False, cb=cb)
        ready[0] = float(delay) if res[2] else None    # 開錄先載 Whisper (hold task) ＝ 846cc18 的做法
        version = "wired_off" if not wire else "wired_on"
    elif version == "post":
        guard.on_first_need = cb
    ns = P._real_ns(m, guard)
    _, code = P._slice_block()
    slices, outs, arr, start, fin = [], [], [], [], []
    for i, _k in enumerate(kinds):
        cur[0] = i
        a = (i + 1) * step
        now[0] = max(now[0], a)
        if tail_from is not None and i == tail_from:
            guard.tail_only = True
        arr.append(a)
        start.append(now[0])
        audio = np.zeros(16000, dtype=np.float32)
        audio[0] = i
        live_rec = {"s": int(i * step * 16000), "n": int(step * 16000), "src": "other"}
        slices.append(live_rec)
        sv_res, stt_info = {}, {}
        seg_text = vp.speech_to_text_live(audio, "sensevoice", info_out=stt_info, sv_out=sv_res, lang_guard=guard)
        outs.append(sv_res)
        fin.append(now[0])
        ns.update(seg_text=seg_text, sv_res=sv_res, stt_info=stt_info, live_rec=live_rec)
        exec(code, ns)
    guard.tail_only = True
    run = Q._Run(ns=ns, guard=guard, slices=slices, outs=outs, fakes=fakes, now=now, kinds=kinds,
                 n_live=len(fakes.whisper_calls), live_segs=list(ns["live_segments"]),
                 kept=[i for i, o in enumerate(outs) if o.get("overflow_kept")])
    run.arr, run.start, run.fin, run.fires, run.version, run.delay = arr, start, fin, fires, version, delay
    run.lag = [round(f - a, 3) for f, a in zip(fin, arr)]
    if end:
        Q._end(m, run)
    return run


def _fields(run):
    """請看 3 的欄位 (不含時間)。"""
    sv = run.saved[0] if run.saved else []
    return {
        "votes": [lg for _, lg in run.guard._memory._items],
        "calls": list(run.fakes.whisper_calls),
        "n_on": len(run.guard._foreign_on_times),
        "live": run.live_segs,
        "final": run.segs,
        "kept": run.kept,
        "kept_backfilled": [i for i in run.kept if run.outs[i].get("wtext")],
        "saved_w": [(s.get("wtext"), s.get("use")) for s in sv],
        "refine": run.refine,
        "fm_end": run.fm_end,
    }


def _timing(run):
    return {"fires": [(i, round(t, 1)) for i, t in run.fires], "on": [round(t, 1) for t in run.guard._foreign_on_times],
            "waits": run.fakes.waits, "max_lag": max(run.lag) if run.lag else 0.0,
            "kept_t": [round(run.start[i] + SV_COST, 1) for i in run.kept]}


def _pair(m, monkeypatch, kinds, delay, **kw):
    return (_run_timed(m, monkeypatch, kinds, "pre", delay, **kw), _run_timed(m, monkeypatch, kinds, "post", delay, **kw))


# ---- 情境 ----

def foreign_meeting(L, F, n_head=7, first_en=True, n_tail=3):
    """外語會議：(第一片標 en) ＋開頭 n_head 片標 L (外語)＋觸發片＋n_tail 片外語。"""
    return (["t_en" if L == "en" else _trig(L, F)] if first_en else []) + [_head(L, F)] * n_head + [_trig(L, F)] * (1 + n_tail)


def zh_meeting(n=24, mid="zh_en", at=12):
    k = ["zh"] * n
    k[at] = mid
    return k


def real_meeting(L, n=16):
    """真的中／日／韓／英文會議 (中＝整場 zh；中文被標 ko 的見 zh_meeting(mid="zh_ko"))。"""
    return {"zh": ["zh"] * n, "ja": ["ja_ok"] * n, "ko": ["ko_ok"] * n, "en": ["en_ok"] * n}[L]


def ovf_case(L, F, early_call, n_ovf_before=2, n_mid=3, gap=0, prefix_zh=0):
    """PC 補充 2 的 6 組：開頭 6 片標 L (記片名額用完)＋名額外 n_ovf_before 片＋(early_call：一片當場比對、判看不出來的 short)
    ＋名額外 n_mid 片 (到 OVERFLOW_MAX 為止)＋gap 片中文＋觸發片 (判外語、外語會議成立)＋2 片外語。prefix_zh：前面先有幾片中文。"""
    h = _head(L, F)
    return (["zh"] * prefix_zh + [h] * 6 + [h] * n_ovf_before + (["short"] if early_call else []) + [h] * n_mid
            + ["zh"] * gap + [_trig(L, F)] * 3)


# =====================================================================================================================
# 請看 1：觸發呼叫在鎖外的競態
# =====================================================================================================================

def _paused_guard(g):
    """_need_fired 改成 property：名字是 A 的執行緒第一次讀到值之後停在 Event，等主執行緒放行 (可控交錯，不靠多跑幾次)。"""
    class Paused(g.ForeignLangGuard):
        def __init__(self, *a, **k):
            self._nf = False
            self.read_a = threading.Event()
            self.go_a = threading.Event()
            self._first_a = True
            super().__init__(*a, **k)

        @property
        def _need_fired(self):
            v = self._nf
            if threading.current_thread().name == "A" and self._first_a:
                self._first_a = False
                self.read_a.set()
                assert self.go_a.wait(5)
            return v

        @_need_fired.setter
        def _need_fired(self, v):
            self._nf = v
    return Paused


@pytest.mark.parametrize("lang_a,lang_b", [("<|en|>", "<|en|>"), ("<|ja|>", "<|en|>"), ("<|ko|>", "<|yue|>"), ("<|en|>", "<|ja|>")],
                         ids=["en_en", "ja_en", "ko_yue", "en_ja"])
def test_i1_forced_interleave_fires_once(m, lang_a, lang_b):
    """A 讀到 _need_fired＝False 後停住、B 趁這時 defer。03265a4：回呼被叫 2 次 (check-then-set 沒有鎖)。
    PC 12-23 修 (P239 R9)：看了再設在 _need_lock 裡 → B 等 A 放開鎖、看到已觸發 → 只叫 1 次。測試文字改成 ≥4 字 (底噪長度的片只先記下時不觸發)。"""
    G = _paused_guard(m.g)
    guard = G(clock=lambda: 0.0)
    calls = []
    guard.on_first_need = lambda: calls.append(threading.current_thread().name)
    a = threading.Thread(target=lambda: guard.defer(np.zeros(4), lang_a, "first slice text", {}, early=lang_a != "<|en|>"), name="A")
    a.start()
    assert guard.read_a.wait(5)
    b = threading.Thread(target=lambda: guard.defer(np.zeros(4), lang_b, "second slice text", {}, early=lang_b not in ("<|en|>", "<|yue|>")),
                         name="B")
    b.start()
    b.join(0.5)
    guard.go_a.set()
    a.join(5)
    b.join(5)
    assert calls == ["A"]
    assert guard._deferred_total == 2   # 兩片都照記 (記片在鎖裡，不受影響)


def test_i1_never_zero_calls(m):
    """反過來的交錯 (A 已設 True、還沒叫回呼時 B 進來)：B 不叫、A 叫 → 剛好 1 次，不會 0 次。
    唯一叫 0 次的情形是回呼丟例外 (只印出來、不重試；test_svauto_lazy_npu 已測)。"""
    g = m.g
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    in_cb, go = threading.Event(), threading.Event()
    calls = []

    def cb():
        calls.append(threading.current_thread().name)
        in_cb.set()
        assert go.wait(5)
    guard.on_first_need = cb
    a = threading.Thread(target=lambda: guard.defer(np.zeros(4), "<|en|>", "first slice text", {}), name="A")
    a.start()
    assert in_cb.wait(5)
    b = threading.Thread(target=lambda: guard.defer(np.zeros(4), "<|ko|>", "second slice text", {}, early=True), name="B")
    b.start()
    b.join(5)
    go.set()
    a.join(5)
    assert calls == ["A"]


def test_i1_callback_runs_outside_pending_lock(m):
    """衝突解法：觸發放在 with self._pending_lock: 之前 → 回呼執行時鎖是空的 (回呼裡碰 guard 的 take_pending 等不會卡死)。"""
    g = m.g
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    seen = []

    def cb():
        ok = guard._pending_lock.acquire(timeout=0.5)
        seen.append(ok)
        if ok:
            guard._pending_lock.release()
        guard.take_pending()   # 回呼裡取片也不會卡死
    guard.on_first_need = cb
    t = threading.Thread(target=lambda: guard.defer(np.zeros(4), "<|en|>", "first slice text", {}), daemon=True)
    t.start()
    t.join(3)
    assert not t.is_alive() and seen == [True]


def test_i1_single_caller_static():
    """defer 的呼叫點只有 voice_pipeline._speech_to_text_live；speech_to_text_live 帶 lang_guard 的只有 meeting_minutes 切片 worker
    (一場一個 _chunk_stt_worker，依序 await to_thread) → 產品裡 defer 不會被兩條執行緒同時呼叫。外層 finally 只設 tail_only、take_pending。"""
    vp_src = (T.CD / "voice_pipeline.py").read_text(encoding="utf-8")
    calls = [n for n in ast.walk(ast.parse(vp_src)) if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "defer"]
    assert len(calls) == 2   # early=True 那個、當場比對前那個 (同一個 if／elif)
    fn = T._pipeline_fn()
    users = [n for n in ast.walk(fn) if isinstance(n, ast.keyword) and n.arg == "lang_guard"]
    assert len(users) == 1
    worker = next(n for n in ast.walk(fn) if isinstance(n, ast.AsyncFunctionDef) and n.name == "_chunk_stt_worker")
    assert any(k is users[0] for k in ast.walk(worker))
    creates = [n for n in ast.walk(fn) if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "_chunk_stt_worker"]
    assert len(creates) == 1


@pytest.fixture(scope="module")
def mm(m):
    """meeting_minutes (在 m 的 sys.modules 環境裡 import；lazy_npu_on_first_need 用)。"""
    import importlib
    return importlib.import_module("meeting_minutes")


def _loop_thread():
    loop = asyncio.new_event_loop()
    th = threading.Thread(target=loop.run_forever, daemon=True)
    th.start()
    return loop, th


def _stop(loop, th):
    loop.call_soon_threadsafe(loop.stop)
    th.join(5)


def test_i1_double_fire_harmless(m, mm, monkeypatch):
    """回呼叫兩次 (假設真的發生)：開錄接線的 _ensure_npu_for_whisper 有 llm_released 擋著 → 卸 LLM 只做 1 次；
    預先整理取消兩次無害；先載 Whisper 做兩次 (stt_worker.hold 同一把鎖、第二次已開著＝不重載)。"""
    loop, th = _loop_thread()
    released, warm = [], []
    done = threading.Semaphore(0)
    llm_released = [False]

    def ensure():   # 照 meeting_minutes 開錄的 _ensure_npu_for_whisper
        if not llm_released[0]:
            llm_released[0] = True
            released.append(1)

    def fake_warm(guard):
        warm.append(1)
        done.release()
    monkeypatch.setattr(mm, "_warm_whisper_for_lang_guard", fake_warm)
    fire = mm.lazy_npu_on_first_need(m.g.ForeignLangGuard(clock=lambda: 0.0), loop, ensure, lambda: None)
    fire()
    fire()
    assert done.acquire(timeout=5) and done.acquire(timeout=5)
    assert released == [1] and warm == [1, 1]
    _stop(loop, th)


# P240 低1：PC 12-23 修 (lazy_npu_on_first_need 卸 LLM 前看 guard.tail_only)，strict xfail 拿掉
@pytest.mark.parametrize("lang", L4)
def test_i1_no_llm_release_after_recording_ended(m, mm, monkeypatch, lang):
    """中文會議最後一片 (tail_only 前) 才第一次標 en／ja／ko → 觸發；取消預先整理要等 (最多 10 s) 的期間錄音結束 (tail_only)。
    期望：錄音已結束就不卸 LLM (紀要馬上要用 LLM；卸了要重載 4B 約 70 s，重啟 hailo-ollama 也可能撞上紀要的第一個請求)。"""
    loop, th = _loop_thread()
    released = []
    warm_done = threading.Event()
    gate = threading.Event()

    async def premap():
        try:
            await asyncio.sleep(60)
        except asyncio.CancelledError:
            gate.wait(5)   # 取消要一點時間 (串流收尾)；這段時間錄音結束
            raise
    task = asyncio.run_coroutine_threadsafe(_mk(premap), loop).result(5)
    monkeypatch.setattr(mm, "_warm_whisper_for_lang_guard", lambda guard: warm_done.set())
    guard = m.g.ForeignLangGuard(clock=lambda: 0.0)
    guard.on_first_need = mm.lazy_npu_on_first_need(guard, loop, lambda: released.append(guard.tail_only), lambda: task, wait_s=5.0)
    sv_lang = {"zh": "<|en|>", "en": "<|en|>", "ja": "<|ja|>", "ko": "<|ko|>"}[lang]
    assert guard.defer(np.zeros(4), sv_lang, "first slice text", {}, early=sv_lang != "<|en|>") is True   # 最後一片：觸發
    guard.tail_only = True   # 錄音結束 (meeting_minutes 收尾設 tail_only)
    gate.set()
    assert warm_done.wait(5)
    _stop(loop, th)
    assert released == []


async def _mk(coro_fn):
    return asyncio.ensure_future(coro_fn())


@pytest.mark.parametrize("lang", L4)
def test_i1_tail_flip_race_probe_without_fire(m, monkeypatch, lang):
    """競態：這片 should_probe 時還沒 tail_only、進 defer 前外層設了 tail_only → 不觸發 (對：錄完不卸 LLM)，但 defer 回 False 照樣當場比對：
    5e7488d 這時 NPU 上是 LLM → whisper_probe_npu 回 None → 這片照用 SenseVoice 的字 (846cc18 是真的比對、只投 1 票)。
    兩版即時稿、存檔相同 (第一票不可能讓外語會議成立)。中＝中文會議最後一片標 en；日／韓＝真日／韓文會議最後一片標 en；英＝英文被標 en。"""
    head = {"zh": ["zh"] * 8, "ja": ["ja_ok"] * 8, "ko": ["ko_ok"] * 8, "en": ["zh"] * 8}[lang]
    kinds = head + [{"zh": "zh_en", "ja": "en_ok", "ko": "en_ok", "en": "en_ok"}[lang]]
    pre, post = _pair(m, monkeypatch, kinds, 13.0, flip_tail_at=len(kinds) - 1)
    if lang in ("ja", "ko"):
        # 日／韓的開頭片已經記下 (early defer) → post 第一片就觸發；最後一片當場比對時 Whisper 已載好
        assert post.fires and post.fires[0][0] == 0
        assert (len(kinds) - 1, "Whisper") in post.fakes.npu
    else:
        assert post.fires == []                                     # 沒觸發
        assert post.fakes.npu == [(len(kinds) - 1, "LLM")]          # NPU 上是 LLM，比對失敗 (None)
        assert pre.fakes.npu == [(len(kinds) - 1, "Whisper")]
    assert post.segs == pre.segs and _fields(post)["saved_w"][-1][1] is None


# =====================================================================================================================
# 請看 2：第一次要用 Whisper 的那片走哪條路
# =====================================================================================================================

def _first_need_row(run):
    """(第一次叫 Whisper 的片, 那時 NPU 上是誰, 回什麼)；沒叫過 → (None, None, None)。"""
    if not run.fakes.npu:
        return None, None, None
    k, who = run.fakes.npu[0]
    w = run.outs[k].get("wtext")
    return k, who, ("None" if who == "LLM" else ("text" if w is not None else "None"))


@pytest.mark.parametrize("lang", L4)
def test_i2_only_overflow_slices(m, monkeypatch, lang):
    """只有名額外的片 (開頭 6 片標 ja／ko 用完名額、之後 4 片名額外、不再有要比對的片)：
    名額外的片要 _deferred_total ≥ 6 才出現 → 第一片 (early defer) 就已觸發；整場沒叫 Whisper、不是外語會議、錄完不補比對。
    兩版一樣 (只差 LLM 什麼時候卸：846cc18 開錄、5e7488d 第一片)。中＝中文被標 ko 的片 (Whisper 會寫中文)。"""
    h = {"zh": "zh_ko", "ja": "h_ja_ms", "ko": "h_ko_ms", "en": "h_en_en"}[lang]
    kinds = [h] * 10 + ["zh"] * 3
    pre, post = _pair(m, monkeypatch, kinds, 13.0)
    assert post.fires and post.fires[0][0] == 0
    assert post.kept == pre.kept == [6, 7, 8, 9]
    assert post.fakes.whisper_calls == pre.fakes.whisper_calls == []
    assert _fields(post) == _fields(pre)


@pytest.mark.parametrize("lang", L4)
def test_i2_tail_first_ja_ko(m, monkeypatch, lang):
    """尾端 (tail_only) 才第一次標 ja／ko／en：wants_early_defer、should_probe、keep_overflow 都看 tail_only → 不記、不觸發、不叫 Whisper。"""
    t = {"zh": "zh_ko", "ja": "h_ja_ms", "ko": "h_ko_ms", "en": "t_en"}[lang]
    kinds = ["zh"] * 10 + [t] * 3
    pre, post = _pair(m, monkeypatch, kinds, 13.0, tail_from=10)
    assert post.fires == [] and post.fakes.whisper_calls == [] == pre.fakes.whisper_calls
    assert post.kept == [] and _fields(post) == _fields(pre)


@pytest.mark.parametrize("lang", ["ja", "ko", "en"])
@pytest.mark.parametrize("F", FOREIGN)
def test_i2_backfill_overflow_never_first_need(m, monkeypatch, lang, F):
    """⑧ 錄完補比對 (backfill_overflow) 要外語會議 (foreign_mode) 才叫 Whisper，外語會議要 decide 的票，decide 之前一定有比對
    → 錄完補比對不會是第一次要 Whisper；那時已觸發、Whisper 是回呼載的 (stt_worker 錄音中 hold 著)。"""
    run = _run_timed(m, monkeypatch, ovf_case(lang, F, early_call=False), "post", 13.0)
    first, who, _ = _first_need_row(run)
    assert run.fires[0][0] == 0 and first is not None and first < len(run.kinds)
    assert run.fakes.whisper_calls.index(first) == 0 and run.n_live >= 1
    assert all(w == "Whisper" for _, w in run.fakes.npu)
    assert run.kept and _fields(run)["kept_backfilled"] == run.kept


def _rand_kinds(rnd):
    pool = ["zh", "zh", "zh", "zh_en", "zh_ko", "en_ok", "ja_ok", "ko_ok", "short", "h_ja_ms", "h_ko_es", "h_en_en", "t_fr",
            "t_ms", "h_ko_fr", "h_ja_es"]
    return [rnd.choice(pool) for _ in range(rnd.randint(12, 24))]


def test_i2_random_whisper_only_after_fire(m, monkeypatch):
    """隨機會議 (SEED_FLOW、N_FLOW 場、延遲 0／13／60 輪流)：5e7488d 的每一次 Whisper 呼叫都在觸發之後 (NPU 上不會是 LLM)；
    有叫 Whisper 的場一定有觸發；觸發最多 1 次。tail_only 競態 (test_i1_tail_flip_race_probe_without_fire) 不在這裡產生。"""
    rnd = random.Random(SEED_FLOW)
    n_fired = n_called = 0
    for j in range(N_FLOW):
        kinds = _rand_kinds(rnd)
        run = _run_timed(m, monkeypatch, kinds, "post", DELAYS[j % 3])
        assert len(run.fires) <= 1
        if run.fakes.whisper_calls:
            n_called += 1
            assert run.fires and all(w == "Whisper" for _, w in run.fakes.npu), kinds
            # (PC 12-23 P239 低1：底噪長度的片先記下不觸發、觸發後才補比對 → 補比對的片序號可以早於觸發片；每次叫 Whisper 時 NPU 上都是 Whisper 才是不變量)
        n_fired += bool(run.fires)
    assert n_fired >= n_called > 10


# =====================================================================================================================
# 請看 3：⑦⑧⑨⑩ 疊合後的整場行為 (pre＝846cc18 vs post＝5e7488d)
# =====================================================================================================================

FM_CASES = [(L, F) for L in ("ja", "ko") for F in FOREIGN] + [("en", "ms")]


@pytest.mark.parametrize("delay", DELAYS, ids=["d0", "d13", "d60"])
@pytest.mark.parametrize("L,F", FM_CASES, ids=[f"{L}_{F}" for L, F in FM_CASES])
def test_i3_foreign_meeting_same_fields(m, monkeypatch, L, F, delay):
    """外語會議 (第一片標 en、開頭 7 片標 ko／ja、觸發片、再 3 片)：票、Whisper 次數、即時稿、錄完補換／插回／名額外補比對、存檔、高精度稿
    兩版逐項相同；只差 LLM 什麼時候卸 (觸發在第 0 片) 和 Whisper 載好前的等待。"""
    pre, post = _pair(m, monkeypatch, foreign_meeting(L, F), delay)
    assert post.fires[0][0] == 0
    assert _fields(post) == _fields(pre)
    assert post.fm_end


@pytest.mark.parametrize("delay", DELAYS, ids=["d0", "d13", "d60"])
@pytest.mark.parametrize("mid", ["zh_en", "zh_ko", "en_ok", "ja_ok", "ko_ok"])
def test_i3_chinese_meeting_same_fields(m, monkeypatch, mid, delay):
    """中文會議 (整場 zh、中段一片標 en／中文被標 ko／真英日韓)：兩版欄位相同；5e7488d 在那片才觸發 (之前 LLM 留在 NPU)。"""
    kinds = zh_meeting(mid=mid)
    pre, post = _pair(m, monkeypatch, kinds, delay)
    if m.g.need_triggers_npu(X[mid][1]):
        assert post.fires and post.fires[0][0] == 12
    else:   # PC 12-23 P239 低1：zh_en「OK」是底噪長度 → 不觸發 (LLM 整場留在 NPU)
        assert post.fires == []
    assert _fields(post) == _fields(pre)


@pytest.mark.parametrize("delay", DELAYS, ids=["d0", "d13", "d60"])
@pytest.mark.parametrize("lang", L4)
def test_i3_real_meetings_same_fields(m, monkeypatch, lang, delay):
    """真的中／日／韓／英文會議：兩版欄位相同 (日韓第一片就觸發＝和 846cc18 一樣幾乎開錄就卸 LLM；中文整場不觸發)。"""
    pre, post = _pair(m, monkeypatch, real_meeting(lang), delay)
    assert _fields(post) == _fields(pre)
    assert bool(post.fires) == (lang != "zh")


SIX = [(d, e) for d in DELAYS for e in (False, True)]


@pytest.mark.parametrize("delay,early_call", SIX, ids=[f"d{int(d)}_{'call' if e else 'nocall'}" for d, e in SIX])
@pytest.mark.parametrize("L", ["ja", "ko", "en"])
def test_i3_pc_six_groups(m, monkeypatch, L, delay, early_call):
    """PC 補充 2 的 6 組 (延遲 0／13／60 × 觸發前有／沒有別的片當場叫 Whisper)，外語＝馬來文 (英＝英文被標 ko)：
    名額外的片兩版都補上 (90 s 內)，欄位相同；即時稿落後 5e7488d 最多比 846cc18 多「第一片的時間」(STEP＋SV_COST)。"""
    pre, post = _pair(m, monkeypatch, ovf_case(L, "ms", early_call), delay)
    assert post.kept and _fields(post) == _fields(pre)
    assert _fields(post)["kept_backfilled"] == post.kept
    assert max(post.lag) <= max(pre.lag) + STEP + SV_COST + 1e-6


def _cut_kinds(L):
    """最容易被擋的形狀：開頭 6 片標 L＋名額外 1 片＋short (當場比對，等 Whisper)＋觸發片 (排在 short 後面、一起被拖慢)。"""
    h = _head(L, "ms")
    return [h] * 6 + [h] + ["short"] + [_trig(L, "ms")] * 3


def _cut_threshold(m, monkeypatch, L, version, lo=60, hi=240):
    """延遲從 lo 秒往上掃 (每 1 s)，第一個讓名額外片沒補上的延遲；都補上回 None。"""
    for d in range(lo, hi + 1):
        run = _run_timed(m, monkeypatch, _cut_kinds(L), version, float(d))
        if _fields(run)["kept_backfilled"] != run.kept:
            return d
    return None


@pytest.mark.parametrize("L", ["ja", "ko", "en"])
def test_i3_window_cut_needs_delay_far_beyond_60s(m, monkeypatch, L):
    """PC 推論「⑩ 不會縮短 90 s 時效」：0／13／60 s 三檔確認 (test_i3_pc_six_groups)。反例要延遲遠大於 60 s：
    名額外片最早在第 7 片 (≥ 42 s)，Whisper 在 5e7488d 是第一片 (6.4 s)＋延遲 才好；當場比對的 short 等到那時，緊跟的觸發片
    _trig_t 跟著晚 → 延遲 ≥ D_post 才擋 (846cc18 是開錄＋延遲，D_pre 比 D_post 大約「第一片的時間」)。只有 D_post ≤ 延遲 < D_pre 這一段
    846cc18 補、5e7488d 不補。"""
    d_post = _cut_threshold(m, monkeypatch, L, "post")
    d_pre = _cut_threshold(m, monkeypatch, L, "pre")
    assert d_post is not None and d_pre is not None
    assert 120 <= d_post < d_pre <= d_post + int(STEP + SV_COST) + 1
    pre, post = _pair(m, monkeypatch, _cut_kinds(L), float(d_post))
    assert _fields(pre)["kept_backfilled"] == [6] and _fields(post)["kept_backfilled"] == []


@pytest.mark.parametrize("L", ["ja", "ko", "en"])
def test_i3_overflow_while_whisper_loading(m, monkeypatch, L):
    """邊界 1 (mac dr)：名額外的片在 Whisper 還沒好時出現 (延遲 60 s、沒有別的片當場比對)：keep_overflow 不叫 Whisper，t 不受影響；
    觸發片 (第 7 片，48 s 錄好) 等 Whisper (846cc18 等到 60 s、5e7488d 等到 66.4 s)，_trig_t 在等之前記 → 兩版都補上。"""
    pre, post = _pair(m, monkeypatch, ovf_case(L, "ms", early_call=False, n_ovf_before=1, n_mid=0), 60.0)
    assert post.kept == pre.kept == [6]
    assert post.fakes.waits[0][0] == pre.fakes.waits[0][0] == 7       # 等的是觸發片
    assert post.fakes.waits[0][1] > pre.fakes.waits[0][1]
    assert _fields(post) == _fields(pre) and _fields(post)["kept_backfilled"] == [6]


@pytest.mark.parametrize("L", ["ja", "ko", "en"])
def test_i3_trigger_is_first_overflow_candidate(m, monkeypatch, L):
    """邊界 2 (mac dr)：名額剛用完的下一片 (第一個 keep_overflow 候選的位置) 就是觸發片 → 沒有名額外的片；兩版欄位相同 (延遲 0／13／60)。"""
    h = _head(L, "ms")
    for d in DELAYS:
        pre, post = _pair(m, monkeypatch, [h] * 6 + [_trig(L, "ms")] + [h] * 2 + [_trig(L, "ms")] * 2, d)
        assert post.kept == [] and _fields(post) == _fields(pre)


@pytest.mark.parametrize("L", ["ja", "ko", "en"])
def test_i3_mid_meeting_onset_lag(m, monkeypatch, L):
    """中文 20 片 (120 s) 之後才出現外語 (標 en 的觸發片連 3 片)：846cc18 的 Whisper 早就載好；5e7488d 到第一片才開始載 → 第 3 片
    (當場比對) 要等「延遲－2 片」，即時稿落後多這麼多 (延遲 0／13 s 幾乎不多)。欄位相同。英＝口音英文。"""
    F = {"ja": "fr", "ko": "es", "en": "ms"}[L]
    kinds = ["zh"] * 20 + [_trig(L, F)] * 6
    extras = {}
    for d in DELAYS:
        pre, post = _pair(m, monkeypatch, kinds, d)
        assert _fields(post) == _fields(pre)
        extras[d] = round(max(post.lag) - max(pre.lag), 3)
        assert 0 <= extras[d] <= d
    assert extras[0.0] == 0 and extras[60.0] > 40


@pytest.mark.parametrize("lang", L4)
def test_i2_sv_failure_fallback_before_first_need(m, monkeypatch, lang):
    """請看 2 (第一次用 Whisper 不經過 defer 的路)：SenseVoice 某片失敗 → _live_npu_fallback 改用 Hailo Whisper，不經過 defer、不觸發。
    中文會議 (還沒觸發)：846cc18 Whisper 開錄就載好 → 這片出 Whisper 的字；5e7488d NPU 上是 LLM → 這片略過 (不出字)，
    和語系固定＋SenseVoice 的場次一樣 (12-15 的設計：錄音中不退 CPU)。日／韓／英會議第一片就觸發 → 兩版都出 Whisper 的字。"""
    base = {"zh": ["zh"] * 6, "ja": ["ja_ok"] * 6, "ko": ["ko_ok"] * 6, "en": ["en_ok"] * 6}[lang]
    kinds = base[:4] + ["sv_fail"] + base[4:]
    pre, post = _pair(m, monkeypatch, kinds, 13.0)
    assert "王經理週五回報交期" in "".join(pre.live_segs)
    if lang == "zh":
        assert post.fires == [] and (4, "LLM") in post.fakes.npu
        assert "王經理週五回報交期" not in "".join(post.live_segs) and len(post.live_segs) == len(pre.live_segs) - 1
    else:
        assert post.fires[0][0] == 0 and (4, "Whisper") in post.fakes.npu
        assert post.live_segs == pre.live_segs


# =====================================================================================================================
# 請看 4：取消預先整理和錄完流程
# =====================================================================================================================

def test_i4_cancel_wait_bounded_then_release(m, mm, monkeypatch):
    """預先整理取消不了 (吞掉 CancelledError 繼續跑)：等 wait_s 後照樣卸 LLM、載 Whisper (不會卡住)。"""
    loop, th = _loop_thread()
    order = []
    done = threading.Event()

    async def stubborn():
        while True:
            try:
                await asyncio.sleep(0.05)
            except asyncio.CancelledError:
                order.append("ignored_cancel")
    task = asyncio.run_coroutine_threadsafe(_mk(stubborn), loop).result(5)
    monkeypatch.setattr(mm, "_warm_whisper_for_lang_guard", lambda guard: (order.append("warm"), done.set()))
    fire = mm.lazy_npu_on_first_need(m.g.ForeignLangGuard(clock=lambda: 0.0), loop, lambda: order.append("release"),
                                     lambda: task, wait_s=0.2)
    fire()
    assert done.wait(5)
    assert order[-2:] == ["release", "warm"] and "ignored_cancel" in order and not task.done()
    task.cancel()
    _stop(loop, th)


def test_i4_fire_returns_while_worker_blocked(m, mm, monkeypatch):
    """回呼在切片執行緒裡被叫：只開執行緒就回傳 (docstring)。卸 LLM 卡住 (重啟 hailo-ollama 約 1 分鐘) 時 defer() 照樣馬上回 True、
    即時稿不等；worker 放行後才載 Whisper。中／日／韓／英的第一片 (en、ja、ko 標記) 各一次。"""
    for sv_lang in ("<|en|>", "<|ja|>", "<|ko|>", "<|yue|>"):
        loop, th = _loop_thread()
        gate, warm = threading.Event(), threading.Event()
        monkeypatch.setattr(mm, "_warm_whisper_for_lang_guard", lambda guard: warm.set())
        guard = m.g.ForeignLangGuard(clock=lambda: 0.0)
        guard.on_first_need = mm.lazy_npu_on_first_need(guard, loop, lambda: gate.wait(5), lambda: None)
        out = []
        t = threading.Thread(target=lambda: out.append(guard.defer(np.zeros(4), sv_lang, "first slice text", {}, early=sv_lang in ("<|ja|>", "<|ko|>"))),
                             daemon=True)
        t.start()
        t.join(1.0)
        assert not t.is_alive() and out == [True] and not warm.is_set()
        gate.set()
        assert warm.wait(5)
        _stop(loop, th)


def test_i4_premap_task_lambda_error_still_releases(m, mm, monkeypatch):
    """03265a4：worker 的 premap_task() 在 try 外，丟例外時執行緒直接結束、不卸 LLM、不載 Whisper。
    PC 12-23 修 (P240 R6)：包進 try，拿不到就當沒有 → 照樣卸 LLM、載 Whisper。"""
    loop, th = _loop_thread()
    order = []

    def bad():
        raise NameError("premap_alt")
    done = threading.Event()
    monkeypatch.setattr(mm, "_warm_whisper_for_lang_guard", lambda guard: (order.append("warm"), done.set()))
    fire = mm.lazy_npu_on_first_need(m.g.ForeignLangGuard(clock=lambda: 0.0), loop, lambda: order.append("release"), bad)
    fire()
    assert done.wait(5)
    assert order == ["release", "warm"]
    _stop(loop, th)


def test_i4_retro_insert_positions_same(m, monkeypatch):
    """預先整理被取消不影響切片：插回 (insert_foreign_gaps)、錄完補換的段落位置兩版相同 (外語會議中間夾底噪片、名額外底噪片)。"""
    for L, F in (("ja", "fr"), ("ko", "es"), ("en", "ms")):
        h = _head(L, F)
        noise = {"ja": "o_n0_ja", "ko": "o_n0_ko", "en": "o_n0_en"}[L]
        kinds = [h] * 6 + [noise, h] + [_trig(L, F)] + [noise] + [_trig(L, F)] * 2
        for d in DELAYS:
            pre, post = _pair(m, monkeypatch, kinds, d)
            assert _fields(post) == _fields(pre)
            assert post.rec_idx == pre.rec_idx


# =====================================================================================================================
# 請看 5：開關關掉 (PI5_LANG_GUARD_LAZY_NPU=0)
# =====================================================================================================================

@functools.lru_cache(maxsize=None)
def _wiring_src():
    """開錄接線：從「if live_uses_npu(live_expected) or (...)」到「self._start_live_translate(...)」。"""
    fn = T._pipeline_fn()
    for body in Q._bodies(fn):
        for i, st in enumerate(body):
            if isinstance(st, ast.If) and "LANG_GUARD_LAZY_NPU" in ast.unparse(st.test) and "live_uses_npu" in ast.unparse(st.test):
                j = next(j for j in range(i, len(body)) if isinstance(body[j], ast.Expr)
                         and "_start_live_translate" in ast.unparse(body[j]))
                return "\n".join(ast.unparse(s) for s in body[i:j + 1])
    raise AssertionError("找不到開錄接線")


class _Rec:
    pass


def _wire(lazy, guard, npu, premap_alt=False, llm_released0=False, cb="FIRE"):
    """exec 開錄接線，回傳 (卸 LLM 了沒, on_first_need 有沒有掛, 開錄先載 Whisper 了沒, alt_llm_resident(), 回呼拿到的 premap_task())。"""
    r = _Rec()
    r.ensure, r.hold, r.tr = [], [], {}
    llm_released = [llm_released0]

    def ensure():
        if not llm_released[0]:
            llm_released[0] = True
            r.ensure.append(1)
    captured = {}

    def fake_lazy(gd, loop, ens, premap_task, *a, **k):
        captured["premap_task"] = premap_task
        return cb
    self_ = types.SimpleNamespace(status=types.SimpleNamespace(metrics={}), _premap_task="TASK", _live_tr=None)
    self_._start_live_translate = lambda job_id, **kw: r.tr.update(kw)
    fake_asyncio = types.SimpleNamespace(get_running_loop=lambda: "LOOP", create_task=lambda c: r.hold.append(c) or "T",
                                         to_thread=lambda f, *a: ("to_thread", f))
    ns = {"live_uses_npu": lambda e: npu, "live_expected": "whisper" if npu else "sensevoice", "lang_guard": guard,
          "LANG_GUARD_LAZY_NPU": lazy, "_ensure_npu_for_whisper": ensure, "lazy_npu_on_first_need": fake_lazy,
          "asyncio": fake_asyncio, "_warm_whisper_for_lang_guard": "WARM", "self": self_, "premap_alt": [premap_alt],
          "llm_released": llm_released, "_switch_hailo_phase": lambda b: None, "_hailo_live_preloaded": lambda: None,
          "_live_npu_busy": None, "_live_npu_shared": None, "job_id": "J", "WhisperLiveTranslator": type("W", (), {})}
    exec(compile(_wiring_src(), "<meeting_minutes wiring>", "exec"), ns)
    fired = getattr(guard, "on_first_need", None) is cb if guard is not None else False
    pt = captured["premap_task"]() if "premap_task" in captured else "n/a"
    return bool(r.ensure), fired, bool(r.hold), r.tr["alt_llm_resident"](), pt


def _old_wire(guard, npu):
    """846cc18 的開錄接線 (照 git diff 846cc18 5e7488d 的舊版：lang_guard 或 live_uses_npu 就卸 LLM；lang_guard 就先載 Whisper；
    alt_llm_resident＝not llm_released)。"""
    ensure = guard is not None or npu
    return ensure, False, guard is not None, not ensure


@pytest.mark.parametrize("npu", [False, True])
@pytest.mark.parametrize("has_guard", [False, True])
def test_i5_flag_off_wiring_equals_846cc18(m, has_guard, npu):
    guard = m.g.ForeignLangGuard(clock=lambda: 0.0) if has_guard else None
    got = _wire(False, guard, npu)
    assert got[:4] == _old_wire(guard, npu)
    if guard is not None:
        assert guard.on_first_need is None   # 開關關：guard 和 846cc18 一樣 (_fire_first_need 什麼都不做)


def test_i5_flag_on_wiring(m):
    """開關開 (預設)：語系自動＋SenseVoice 時不卸 LLM、不先載 Whisper、掛回呼；錄音中翻譯不開 (alt_llm_resident False)；
    輪流模式 (premap_alt) 時回呼取消那個預先整理，共用模式回 None (不停)。"""
    guard = m.g.ForeignLangGuard(clock=lambda: 0.0)
    assert _wire(True, guard, False, premap_alt=True) == (False, True, False, False, "TASK")
    guard2 = m.g.ForeignLangGuard(clock=lambda: 0.0)
    assert _wire(True, guard2, False, premap_alt=False) == (False, True, False, False, None)
    assert _wire(True, None, False) == (False, False, False, True, "n/a")   # 語系固定＋SenseVoice：照舊


@pytest.mark.parametrize("val,want", [("0", False), ("false", False), ("off", False), ("no", False), (" OFF ", False),
                                      ("1", True), ("yes", True), ("", True)], ids=lambda v: repr(v))
def test_i5_flag_parse(m, mm, monkeypatch, val, want):
    """開關讀法：另載一份 meeting_minutes (monkeypatch.setenv，不動 sys.modules 那份)。沒設＝開。"""
    monkeypatch.setenv("PI5_LANG_GUARD_LAZY_NPU", val)
    spec = importlib.util.spec_from_file_location("meeting_minutes_p240_flag", str(T.CD / "meeting_minutes.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.LANG_GUARD_LAZY_NPU is want
    assert mm.LANG_GUARD_LAZY_NPU is True


@pytest.mark.parametrize("lang", L4)
def test_i5_flag_off_sessions_equal(m, monkeypatch, lang):
    """開關關掉：用 meeting_minutes 的開錄接線 (wire=False) 跑整場 → 不掛回呼、開錄先載 Whisper＝846cc18 的做法；
    每種語言 3 場 (外語會議、中文為主中段出現日／韓／英、名額外片＋當場比對的短拉丁字 short)，延遲 0／13／60：
    欄位 (票、Whisper 次數、即時稿、錄完補換／插回、名額外補比對、存檔 wtext／use、高精度稿) 和 pre 逐項相同，時間 (落後、等待) 也相同。
    846cc18 的 archive 複本另跑 99 組情境和 5e7488d 的 pre (＝沒掛回呼) 逐場相同 (報告)。開關開 (wire=True) 的欄位也相同、只差時間。"""
    F = {"zh": "ms", "ja": "fr", "ko": "es", "en": "ms"}[lang]
    L = "ko" if lang == "zh" else lang
    mids = {"zh": "zh_en", "ja": "ja_ok", "ko": "ko_ok", "en": "en_ok"}
    for kinds in (foreign_meeting(L, F), zh_meeting(mid=mids[lang]), ovf_case(L, F, early_call=True)):
        for d in DELAYS:
            pre = _run_timed(m, monkeypatch, kinds, "pre", d)
            off = _run_timed(m, monkeypatch, kinds, wire=False, delay=d)
            on = _run_timed(m, monkeypatch, kinds, wire=True, delay=d)
            assert off.fires == [] and off.guard.on_first_need is None
            assert _fields(off) == _fields(pre) and off.lag == pre.lag and off.fakes.waits == pre.fakes.waits
            # PC 12-23 P239 低1：zh_meeting(mid="zh_en") 中段那片寫「OK」(底噪長度) → 不觸發，其他照樣觸發
            assert (bool(on.fires) or kinds == zh_meeting(mid="zh_en")) and _fields(on) == _fields(pre)


def test_i5_main_warm_llm_flag_off(m, mm, monkeypatch):
    """main._next_meeting_warm_llm：開關關 → 等於 _next_meeting_keeps_llm (照 846cc18 的閒置保溫／錄音中續命條件)。只看原始碼結構 (main 太重不 import)。"""
    src = (T.CD / "main.py").read_text(encoding="utf-8")
    fn = next(n for n in ast.walk(ast.parse(src)) if isinstance(n, ast.FunctionDef) and n.name == "_next_meeting_warm_llm")
    body = fn.body[1:] if isinstance(fn.body[0], ast.Expr) else fn.body
    assert ast.unparse(body[0]) == "if _next_meeting_keeps_llm():\n    return True"
    assert ast.unparse(body[2]) == "if not LANG_GUARD_LAZY_NPU:\n    return False"
    loop = next(n for n in ast.walk(ast.parse(src)) if isinstance(n, ast.FunctionDef) and n.name == "_alt_llm_keep_warm_loop")
    # PC 12-23 修 P239 低2：閒置保溫用 _next_meeting_warm_llm、錄音中續命只看 _next_meeting_keeps_llm (語系自動不續命)
    assert ast.unparse(loop).count("_next_meeting_warm_llm()") == 1
    assert "alt_llm_refresh_while_recording(_next_meeting_keeps_llm())" in ast.unparse(loop)


def test_i7_refresh_while_recording_after_first_need_static():
    """請看 7 (提醒)：開關開時，語系自動的場次錄音中續命 (alt_llm_refresh_while_recording(_next_meeting_warm_llm())) 整場都開著，
    _next_meeting_warm_llm 只看設定、不看這場已經觸發 (LLM 卸了)；送不送靠 alternate_llm_resident (卸 LLM 後 _llm_released_at 變新) 和
    /api/ps。卸 LLM (重啟 hailo-ollama 約 6 s) 進行中、_llm_released_at 還沒更新時剛好輪到續命 → 問 /api/ps 還在 → 送 1 token
    → hailo-ollama 重啟後把 4B 載回 NPU (約 70 s)，Whisper 開不了。窗口是重啟那幾秒、續命每 60 s 看一次且只在 keep_alive 到期前 300 s 內。"""
    src = (T.CD / "npu_share.py").read_text(encoding="utf-8")
    fn = next(n for n in ast.walk(ast.parse(src)) if isinstance(n, ast.FunctionDef) and n.name == "release_llm_for_recording")
    s = ast.unparse(fn)
    assert s.index("_restart_hailo_ollama()") < s.index("_llm_released_at[0] = time.monotonic()")   # 重啟完才記
