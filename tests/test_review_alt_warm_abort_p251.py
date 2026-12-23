"""Mac P251 複審：PC 0079 (llm_backend.prewarm_hailo 加選填 should_abort；main._alt_llm_keep_warm_loop 閒置保溫才傳，拿到 None 不退避)。

和 PC 的 tests/test_alt_warm_abort_before_send.py 的差別：PC 把 main._npu_pause_reason 換成「只看錄音」的假函式；這裡保留
真的 _npu_pause_reason 和真的 prewarm_hailo，只換掉它們讀的狀態：
  - _npu_pause_reason 讀的 npu_share.is_resetting、voice_streaming.is_any_recording_active、meeting_minutes.minutes_manager.status、
    stt_worker.stt_worker.is_busy；
  - prewarm_hailo 讀的 llm_backend.time、is_backend_healthy、_free_npu_for_llm、requests.post、_http_error。
所以「重置中」「錄完整理中」「stt 忙」開始時也會放棄，以及 should_abort 在等就緒／放開 NPU／送出之間的先後都一起測到。

時間線 (_Sim)：假時鐘從 0 開始，main 和 llm_backend 共用；spans[kind] 是 [開始, 結束) 區間，kind：
  session (即時串流錄音)、mm_recording (會議錄音)、mm_stt (錄完整理逐字稿)、mm_summary (紀要)、stt_busy (stt_worker 正在轉)、
  reset (npu_share 重置中)、notready (hailo-ollama 健康檢查不過)。
_free_npu_for_llm 把時鐘往前推 free_dur 秒 (等 STT 鎖)；requests.post 把時鐘往前推 load_dur 秒 (載 4B)，回 200 或 500。
不真的 sleep、不開執行緒、不叫 git。隨機比對用 random.Random(SEED)，SEED 和組數見下面常數。
prewarm_hailo 沒有 should_abort 參數 (0079 沒套) 時整檔 skip。
"""
import importlib
import inspect
import os
import random
import re
import sys
import types

import pytest
import requests

import main as main_mod  # noqa: E402  (tests/conftest.py 把 code_dispatcher 放到 sys.path 最前面)
import llm_backend as _lb0  # noqa: E402

pytestmark = pytest.mark.skipif("should_abort" not in inspect.signature(_lb0.prewarm_hailo).parameters,
                                reason="PC 0079 沒套：prewarm_hailo 沒有 should_abort 參數")

SEED = 2511
N_RANDOM = 300
CHECK = 60.0      # ALT_WARM_CHECK_S
BACKOFF = 600.0   # ALT_WARM_FAIL_BACKOFF_S
BUSY_KINDS = ["reset", "session", "mm_recording", "mm_stt", "mm_summary", "stt_busy"]


class _Stop(BaseException):
    """迴圈的 except Exception 接不到，用來在假時鐘超過 until 時結束 while True。"""


class _Sim:
    def __init__(self, spans=None, until=1200.0, free_dur=0.0, load_dur=70.0, post_status=200, post_raise=None,
                 refresh_ok=False, needed="always"):
        self.t = 0.0
        self.spans = {k: list(v) for k, v in (spans or {}).items()}
        self.until = until
        self.free_dur = free_dur
        self.load_dur = load_dur
        self.post_status = post_status      # int 或 callable(i) -> int
        self.post_raise = post_raise        # None 或 callable(i) -> 例外 (或 None)
        self.refresh_ok = refresh_ok
        self.needed = needed
        self.trace = []       # prewarm_hailo 內部事件：health／abort／sleep／free／post
        self.posts = []       # {"t", "pause", "status"}
        self.checks = []      # 迴圈每次醒來：(t, pause)
        self.results = []     # 迴圈裡每次 prewarm_hailo：(開始, 回傳值, should_abort 有沒有給)
        self.prefetch = []
        self.http_errors = []
        self.ok_ends = []

    def active(self, kind, t=None):
        t = self.t if t is None else t
        return any(a <= t < b for a, b in self.spans.get(kind, ()))

    def resident(self):
        resets = [a for a, b in self.spans.get("reset", ()) if a <= self.t]
        loads = [e for e in self.ok_ends if e <= self.t]
        return bool(loads) and (not resets or max(loads) > max(resets))

    def pause_at(self, t):
        """和 main._npu_pause_reason 同順序的參考值 (只給隨機比對核對用)。"""
        if self.active("reset", t):
            return "npu_reset"
        if self.active("session", t) or self.active("mm_recording", t):
            return "recording"
        if self.active("mm_summary", t):
            return "summary"
        if self.active("mm_stt", t):
            return "stt"
        if self.active("stt_busy", t):
            return "stt"
        return None


class _FakeMM:
    def __init__(self, sim):
        self._sim = sim

    @property
    def status(self):
        s = self._sim
        if s.active("mm_recording"):
            return types.SimpleNamespace(state="recording", phase="record")
        if s.active("mm_summary"):
            return types.SimpleNamespace(state="processing", phase="summarize")
        if s.active("mm_stt"):
            return types.SimpleNamespace(state="processing", phase="transcribe")
        return types.SimpleNamespace(state="idle", phase="")


def _install_state(monkeypatch, sim):
    """_npu_pause_reason 讀的狀態。"""
    npu_share = importlib.import_module("npu_share")
    monkeypatch.setattr(npu_share, "is_resetting", lambda: sim.active("reset"))
    rec_active = lambda: sim.active("session") or sim.active("mm_recording")   # noqa: E731
    monkeypatch.setitem(sys.modules, "voice_streaming", types.SimpleNamespace(is_any_recording_active=rec_active))
    monkeypatch.setitem(sys.modules, "meeting_minutes", types.SimpleNamespace(minutes_manager=_FakeMM(sim), LANG_GUARD_LAZY_NPU=True))
    monkeypatch.setitem(sys.modules, "stt_worker",
                        types.SimpleNamespace(stt_worker=types.SimpleNamespace(is_busy=lambda: sim.active("stt_busy"))))
    return npu_share


def _install_llm(monkeypatch, sim):
    """prewarm_hailo 讀的東西 (真的 prewarm_hailo 照跑)。"""
    lb = importlib.import_module("llm_backend")   # 迴圈裡 import 的那份

    def sleep(s):
        sim.trace.append("sleep")
        sim.t += s

    def healthy(backend, force_refresh=False):
        sim.trace.append("health")
        return not sim.active("notready")

    def free():
        sim.trace.append("free")
        sim.t += sim.free_dur

    def post(url, json=None, timeout=None):
        i = len(sim.posts)
        sim.trace.append("post")
        rec = {"t": sim.t, "pause": main_mod._npu_pause_reason()}
        sim.posts.append(rec)
        if sim.post_raise is not None:
            e = sim.post_raise(i)
            if e is not None:
                raise e
        sim.t += sim.load_dur
        st = sim.post_status(i) if callable(sim.post_status) else sim.post_status
        rec["status"] = st
        if st == 200:
            sim.ok_ends.append(sim.t)
        return types.SimpleNamespace(status_code=st, text="LLM not loaded" if st != 200 else "ok")

    monkeypatch.setattr(lb, "time", types.SimpleNamespace(sleep=sleep, monotonic=lambda: sim.t, time=lambda: sim.t,
                                                          perf_counter=lambda: sim.t))
    monkeypatch.setattr(lb, "is_backend_healthy", healthy)
    monkeypatch.setattr(lb, "_free_npu_for_llm", free)
    monkeypatch.setattr(lb.requests, "post", post)
    monkeypatch.setattr(lb, "_http_error", lambda backend, code, text: sim.http_errors.append(code))
    monkeypatch.setattr(lb, "hailo_model", lambda: "qwen3:4b")
    return lb


def _traced_abort(sim, fn):
    def abort():
        sim.trace.append("abort")
        return fn()
    return abort


def _run_loop(monkeypatch, sim, keeps=False):
    npu_share = _install_state(monkeypatch, sim)
    lb = _install_llm(monkeypatch, sim)
    real_prewarm = lb.prewarm_hailo

    def spy(*a, **k):
        t0 = sim.t
        ab = k.get("should_abort")
        r = real_prewarm(*a, **k)
        sim.results.append((t0, r, ab is not None))
        return r

    def main_sleep(s):
        if sim.t + s > sim.until:
            raise _Stop()
        sim.t += s
        sim.checks.append((sim.t, main_mod._npu_pause_reason()))

    def warm_needed(want, busy):
        if not want or busy:
            return False
        return True if sim.needed == "always" else not sim.resident()

    monkeypatch.setattr(lb, "prewarm_hailo", spy)
    monkeypatch.setattr(main_mod, "time", types.SimpleNamespace(sleep=main_sleep, monotonic=lambda: sim.t, time=lambda: sim.t))
    monkeypatch.setattr(main_mod, "_next_meeting_warm_llm", lambda: True)
    monkeypatch.setattr(main_mod, "_next_meeting_keeps_llm", lambda: keeps)
    monkeypatch.setattr(npu_share, "alt_llm_warm_needed", warm_needed)
    monkeypatch.setattr(npu_share, "alt_llm_refresh_while_recording", lambda k: sim.refresh_ok)
    monkeypatch.setattr(npu_share, "prefetch_after_warm_load", lambda took, rec: sim.prefetch.append(sim.t))
    with pytest.raises(_Stop):
        main_mod._alt_llm_keep_warm_loop()
    return sim


def _post_times(sim):
    return [p["t"] for p in sim.posts]


# ---------------------------------------------------------------------------------------------------------------------
# 1. prewarm_hailo 本身：should_abort 在哪幾處看、和等就緒／放開 NPU／送出的先後
# ---------------------------------------------------------------------------------------------------------------------

def test_abort_checked_each_wait_round_and_after_free_right_before_post(monkeypatch):
    """hailo-ollama 第 3 次健康檢查才過：每次健康檢查失敗後看一次 (在逾時判斷、sleep 之前)，放開 NPU 之前、之後各看一次 (0081)，接著就送。"""
    sim = _Sim(spans={"notready": [(0.0, 2.0)]})
    lb = _install_llm(monkeypatch, sim)
    assert lb.prewarm_hailo(wait_ready_sec=30.0, timeout=240.0, should_abort=_traced_abort(sim, lambda: False)) is True
    assert sim.trace == ["health", "abort", "sleep", "health", "abort", "sleep", "health", "abort", "free", "abort", "post"]


def test_ready_immediately_checks_before_and_after_free(monkeypatch):
    """一開始就就緒：等就緒迴圈一輪都不跑，放開 NPU 之前、之後各看一次 (0081 加了之前那次；原本只有之後那一次)。"""
    sim = _Sim()
    lb = _install_llm(monkeypatch, sim)
    assert lb.prewarm_hailo(wait_ready_sec=30.0, timeout=240.0, should_abort=_traced_abort(sim, lambda: False)) is True
    assert sim.trace == ["health", "abort", "free", "abort", "post"]


def test_abort_after_free_returns_none_but_stt_already_released(monkeypatch):
    """放開 NPU 之後才放棄 (放開前還沒、放開時等 STT 鎖那段才開錄)：不送、回 None；但 _free_npu_for_llm 已經做了
    (STT 子行程放開 NPU，和 6b863d4 送出前一樣)。0081 起放開前也看一次，所以這裡讓 should_abort 在放開之後才變 True。"""
    sim = _Sim()
    lb = _install_llm(monkeypatch, sim)
    assert lb.prewarm_hailo(wait_ready_sec=30.0, timeout=240.0,
                            should_abort=_traced_abort(sim, lambda: "free" in sim.trace)) is None
    assert sim.trace == ["health", "abort", "free", "abort"] and sim.posts == []


def test_abort_before_free_skips_free(monkeypatch):
    """一開始就就緒、放開 NPU 之前就要放棄 (0081)：不放開 NPU (剛開錄時別先把獨占的 Whisper 放掉)、不送、回 None。"""
    sim = _Sim()
    lb = _install_llm(monkeypatch, sim)
    assert lb.prewarm_hailo(wait_ready_sec=30.0, timeout=240.0, should_abort=_traced_abort(sim, lambda: True)) is None
    assert sim.trace == ["health", "abort"] and sim.posts == []


def test_abort_wins_over_deadline(monkeypatch):
    """已過逾時 (t=6 > deadline 5) 的那一輪同時要放棄：先看 should_abort → 回 None (沒送)，不是 False。
    (保溫迴圈裡 False＋失敗時忙碌也會被 0076 接住不退避，所以這條只在 prewarm_hailo 這層看得出差別；見報告突變 M09。)"""
    sim = _Sim(spans={"notready": [(0.0, 1e9)]})
    lb = _install_llm(monkeypatch, sim)
    flag = lambda: sim.t >= 6.0   # noqa: E731
    assert lb.prewarm_hailo(wait_ready_sec=5.0, timeout=240.0, should_abort=flag) is None
    assert sim.t == 6.0 and sim.posts == []


def test_abort_exception_propagates(monkeypatch):
    """should_abort 自己丟例外：prewarm_hailo 不接，往上丟 (保溫迴圈的 except → 退避 600 s)。真的 _npu_pause_reason 每段都有 try，不會丟。"""
    sim = _Sim()
    lb = _install_llm(monkeypatch, sim)

    def boom():
        raise RuntimeError("abort 例外 (測試)")
    with pytest.raises(RuntimeError):
        lb.prewarm_hailo(wait_ready_sec=30.0, timeout=240.0, should_abort=boom)
    assert sim.posts == []


# 不傳 should_abort：和 6b863d4 逐條相同 (這組在 6b863d4 的 llm_backend.py 上也跑過，結果相同，見報告)。
_NO_ABORT_CASES = {
    "ready": (dict(), 30.0, True, ["health", "free", "post"], []),
    "ready_after_2": (dict(spans={"notready": [(0.0, 2.0)]}), 30.0, True,
                      ["health", "sleep", "health", "sleep", "health", "free", "post"], []),
    "never_ready_5s": (dict(spans={"notready": [(0.0, 1e9)]}), 5.0, False, ["health", "sleep"] * 6 + ["health"], []),
    "http_500": (dict(post_status=500), 30.0, False, ["health", "free", "post"], [500]),
    "request_exception": (dict(post_raise=lambda i: requests.ConnectionError("down")), 30.0, False, ["health", "free", "post"], []),
    "busy_ignored": (dict(spans={"session": [(0.0, 1e9)], "reset": [(0.0, 1e9)]}), 30.0, True, ["health", "free", "post"], []),
}


@pytest.mark.parametrize("case", list(_NO_ABORT_CASES), ids=list(_NO_ABORT_CASES))
def test_no_abort_same_as_before(monkeypatch, case):
    kw, wait, expect, trace, http = _NO_ABORT_CASES[case]
    sim = _Sim(**kw)
    _install_state(monkeypatch, sim)
    lb = _install_llm(monkeypatch, sim)
    assert lb.prewarm_hailo(wait_ready_sec=wait, timeout=240.0) is expect
    assert sim.trace == trace and sim.http_errors == http


def test_only_idle_warm_passes_should_abort():
    """產品碼裡只有 llm_backend.prewarm_hailo 本身和 main._alt_llm_keep_warm_loop 提到 should_abort；
    開機預熱 (main.py lifespan)、紀要重載 (meeting_minutes)、npu_share 重置／heal 都不傳。"""
    here = os.path.dirname(os.path.abspath(main_mod.__file__))
    hits = {}
    for name in sorted(os.listdir(here)):
        if name.endswith(".py"):
            with open(os.path.join(here, name), encoding="utf-8") as f:
                n = f.read().count("should_abort")
            if n:
                hits[name] = n
    assert set(hits) == {"llm_backend.py", "main.py"}, hits
    with open(os.path.join(here, "main.py"), encoding="utf-8") as f:
        main_src = f.read()
    loop_src = inspect.getsource(main_mod._alt_llm_keep_warm_loop)
    assert main_src.count("should_abort") == loop_src.count("should_abort")
    calls = re.findall(r"prewarm_hailo\([^)]*\)", main_src)
    assert sum("should_abort" in c for c in calls) == 1


# ---------------------------------------------------------------------------------------------------------------------
# 2. 保溫迴圈：真的 _npu_pause_reason → 等就緒／放開 NPU 期間 NPU 開始被用 (不只錄音) 就不送、不退避
# ---------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("kind", BUSY_KINDS)
def test_busy_starts_during_wait_ready_no_send_no_backoff(monkeypatch, kind):
    """t=60 檢查閒置、hailo-ollama 到 t=70 才就緒；t=62 起 NPU 被用 (kind) 到 t=200。
    0079：t=62 放棄、不送；之後 t=122／182 忙、t=242 第一次閒置檢查照送 (沒退避 600 s)。6b863d4：t=70 在忙的時候送出。"""
    sim = _Sim(spans={"notready": [(0.0, 70.0)], kind: [(62.0, 200.0)]}, until=400.0)
    _run_loop(monkeypatch, sim)
    assert _post_times(sim) == [242.0, 372.0]
    assert all(p["pause"] is None for p in sim.posts)
    assert sim.results[0] == (60.0, None, True)


@pytest.mark.parametrize("kind", ["reset", "session", "mm_recording", "stt_busy"])
def test_busy_starts_during_free_npu_no_send(monkeypatch, kind):
    """已就緒；放開 NPU 等 STT 鎖 10 s (t=60→70)，t=65 起 NPU 被用 → t=70 放開之後那一次檢查放棄。
    之後 130／190 忙、250 閒 → 再放開 10 s，t=260 送。"""
    sim = _Sim(spans={kind: [(65.0, 200.0)]}, free_dur=10.0, until=300.0)
    _run_loop(monkeypatch, sim)
    assert _post_times(sim) == [260.0]
    assert sim.results[0] == (60.0, None, True)


def test_busy_ends_before_post_still_sends(monkeypatch):
    """等就緒期間只忙一下又閒 (t=61～62 stt 忙)：61 那輪看到忙就放棄 (不等它結束)；下一次檢查 t=121 送。"""
    sim = _Sim(spans={"notready": [(0.0, 65.0)], "stt_busy": [(61.0, 62.0)]}, until=200.0)
    _run_loop(monkeypatch, sim)
    assert sim.results[0][1] is None and _post_times(sim) == [121.0]


def test_recording_after_post_sent_not_aborted_then_0076(monkeypatch):
    """送出之後 (載 4B 的 70 s 內) 才開錄：已經送了，should_abort 管不到 (剩下的空窗就是請求本身)。
    失敗時交給 0076：開始時閒、失敗時錄音中 → 不退避。"""
    sim = _Sim(spans={"session": [(61.0, 200.0)]}, post_status=lambda i: 500 if i == 0 else 200, until=400.0)
    _run_loop(monkeypatch, sim)
    assert sim.posts[0]["t"] == 60.0 and sim.posts[0]["pause"] is None
    assert sim.results[0] == (60.0, False, True)
    assert _post_times(sim)[1] == 250.0           # 130 (忙) → 190 (忙) → 250 閒：沒退避


# 三種結果 × 失敗時的 pause：下一次送出的時間、有沒有 prefetch
_RESULT_TABLE = {
    #  名稱: (_Sim 參數, 第 0 次回傳, 第 1 次送出時間, prefetch 次數)
    "none_abort": (dict(spans={"notready": [(0.0, 70.0)], "session": [(62.0, 200.0)]}), None, 242.0, 1),
    "true_ok": (dict(), True, 190.0, 2),
    "false_idle_backoff": (dict(post_status=lambda i: 500 if i == 0 else 200), False, 730.0, 1),   # 60 送、130 失敗 → 730
    "false_busy_no_backoff": (dict(post_status=lambda i: 500 if i == 0 else 200, spans={"mm_stt": [(100.0, 200.0)]}), False, 250.0, 1),
}


@pytest.mark.parametrize("case", list(_RESULT_TABLE), ids=list(_RESULT_TABLE))
def test_result_table(monkeypatch, case):
    kw, r0, next_post, n_prefetch = _RESULT_TABLE[case]
    sim = _Sim(until=900.0, **kw)
    _run_loop(monkeypatch, sim)
    assert sim.results[0][1] is r0
    sent = _post_times(sim)
    assert sent[1 if r0 is not None else 0] == next_post
    assert len([t for t in sim.prefetch if t < next_post + 70.0 + 1]) == n_prefetch


def test_exception_in_post_backs_off(monkeypatch):
    """送出時丟的不是 RequestException：prewarm_hailo 不接 → 迴圈 except → 退避 600 s (和 6b863d4 相同)。
    t=60 丟 → 660 才再送 (載 70 s 到 730) → 790。"""
    sim = _Sim(post_raise=lambda i: ValueError("x") if i == 0 else None, until=900.0)
    _run_loop(monkeypatch, sim)
    assert _post_times(sim) == [60.0, 660.0, 790.0]


def test_refresh_while_recording_no_abort_sends(monkeypatch):
    """錄音中續命：不傳 should_abort，錄音中照送 (原本行為)。"""
    sim = _Sim(spans={"session": [(0.0, 1e9)]}, refresh_ok=True, until=130.0)
    _run_loop(monkeypatch, sim)
    assert [r[2] for r in sim.results] == [False] and len(sim.posts) == 1 and sim.posts[0]["pause"] == "recording"


def test_reset_starts_during_wait_v60_order(monkeypatch):
    """P250 的 v60 先後：保溫等 hailo-ollama 就緒時 (heal 重啟還沒起來)，錄音觸發的重置開始 → should_abort 看到 npu_reset (不只錄音)。t=63 放棄；123／183／243 錄音中，303 送。"""
    sim = _Sim(spans={"notready": [(0.0, 120.0)], "reset": [(63.0, 110.0)], "session": [(63.0, 300.0)]}, until=500.0)
    _run_loop(monkeypatch, sim)
    assert sim.results[0][1] is None and sim.posts and sim.posts[0]["t"] == 303.0


# ---------------------------------------------------------------------------------------------------------------------
# 3. 隨機時間線：送出時 NPU 一定閒著；放棄之後下一次送是下一次閒置檢查 (沒退避)
# ---------------------------------------------------------------------------------------------------------------------

def _random_sim(rng):
    spans = {}
    t = rng.uniform(0, 200)
    while t < 3000:
        kind = rng.choice(BUSY_KINDS)
        dur = rng.uniform(1, 400)
        spans.setdefault(kind, []).append((t, t + dur))
        t += dur + rng.uniform(1, 300)
    nr = []
    t = rng.uniform(0, 100)
    while t < 3000:
        d = rng.uniform(1, 60)
        nr.append((t, t + d))
        t += d + rng.uniform(20, 400)
    spans["notready"] = nr
    status = [rng.choice([200, 200, 200, 500]) for _ in range(200)]
    return _Sim(spans=spans, until=3600.0, free_dur=rng.choice([0.0, 0.5, 3.0, 12.0]),
                load_dur=rng.uniform(20, 80), post_status=lambda i: status[i % len(status)], needed="until_ok")


def test_random_timelines_invariants(monkeypatch):
    rng = random.Random(SEED)
    aborts = sent = 0
    for _ in range(N_RANDOM):
        sim = _random_sim(rng)
        with monkeypatch.context() as m:
            _run_loop(m, sim)
        # (a) 每次送出時 NPU 閒著 (_npu_pause_reason 是 None)，且和參考順序一致
        for p in sim.posts:
            assert p["pause"] is None and sim.pause_at(p["t"]) is None, (p, sim.spans)
        # (b) 放棄之後，下一次呼叫 prewarm 是第一個「閒置」的檢查 (沒有被 600 s 退避擋掉)
        starts = [r[0] for r in sim.results]
        for k, (t0, r, has_abort) in enumerate(sim.results):
            assert has_abort   # 沒開 refresh_ok：只有閒置保溫
            if r is None:
                aborts += 1
                idle_after = [c for c, pz in sim.checks if c > t0 and pz is None]
                if idle_after and k + 1 < len(starts):
                    assert starts[k + 1] == idle_after[0]
        sent += len(sim.posts)
    assert aborts >= 20 and sent > 300   # 時間線真的有碰到放棄和送出
