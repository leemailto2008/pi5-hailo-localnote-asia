"""Mac P250 複審：PC 0074＋0076 (輪流模式閒置保溫被打斷時不退避，main._alt_llm_keep_warm_loop)。

和 PC 的 tests/test_alt_warm_interrupted_by_recording.py 的差別：PC 的測試直接把 main._npu_pause_reason 換成假函式；
這裡保留真的 _npu_pause_reason，只換掉它讀的狀態 (npu_share.is_resetting、voice_streaming.is_any_recording_active、
meeting_minutes.minutes_manager.status、stt_worker.stt_worker.is_busy)，所以「重置中」排在「錄音中」前面這種先後順序也一起測到。

時間線 (_Sim)：假時鐘從 0 開始；spans[kind] 是 [開始, 結束) 區間，kind：
  session (即時串流錄音)、mm_recording (會議錄音)、mm_stt (錄完整理逐字稿)、mm_summary (紀要)、stt_busy (stt_worker 正在轉)、reset (npu_share 重置中)。
prewarm 的假函式把時鐘往前推「這次花的秒數」，回傳成功或失敗；不真的 sleep、不開執行緒、不叫 git。
隨機比對用 random.Random(SEED)，SEED 和組數見下面常數。
PC 0074 沒套 (迴圈裡沒有「不退避」那段) 時整檔 skip。
"""
import importlib
import inspect
import random
import sys
import types

import pytest

import main as main_mod  # noqa: E402  (tests/conftest.py 把 code_dispatcher 放到 sys.path 最前面)

_LOOP_SRC = inspect.getsource(main_mod._alt_llm_keep_warm_loop)
pytestmark = pytest.mark.skipif("不退避" not in _LOOP_SRC, reason="PC 0074 沒套：_alt_llm_keep_warm_loop 沒有「被打斷不退避」那段")

SEED = 2502
N_RANDOM = 300
BACKOFF = 600.0   # 派題 (dr 原文) 寫的 ALT_WARM_FAIL_BACKOFF_S
CHECK = 60.0      # ALT_WARM_CHECK_S


class _Stop(BaseException):
    """迴圈的 except Exception 接不到，用來在假時鐘超過 until 時結束 while True。"""


class _Sim:
    def __init__(self, spans=None, script=None, until=3600.0, refresh_ok=False, needed="always"):
        self.t = 0.0
        self.spans = {k: list(v) for k, v in (spans or {}).items()}
        self.script = script
        self.until = until
        self.refresh_ok = refresh_ok
        self.needed = needed
        self.calls = []      # 每次 prewarm：{"start", "end", "ok", "wait", "pause0"}
        self.prefetch = []   # 每次 prefetch_after_warm_load：(時間, took, 當時是否在錄音)
        self.ok_ends = []

    def active(self, kind, t=None):
        t = self.t if t is None else t
        return any(a <= t < b for a, b in self.spans.get(kind, ()))

    def resident(self):
        """LLM 在 NPU 上：最近一次 prewarm 成功或紀要用過 LLM 之後沒有再重置。"""
        loads = [e for e in self.ok_ends if e <= self.t] + [b for a, b in self.spans.get("mm_summary", ()) if b <= self.t]
        resets = [a for a, b in self.spans.get("reset", ()) if a <= self.t]
        return bool(loads) and (not resets or max(loads) > max(resets))


def _mm_status(sim):
    if sim.active("mm_recording"):
        return types.SimpleNamespace(state="recording", phase="record")
    if sim.active("mm_summary"):
        return types.SimpleNamespace(state="processing", phase="summarize")
    if sim.active("mm_stt"):
        return types.SimpleNamespace(state="processing", phase="transcribe")
    return types.SimpleNamespace(state="idle", phase="")


class _FakeMM:
    def __init__(self, sim):
        self._sim = sim

    @property
    def status(self):
        return _mm_status(self._sim)


def _install(monkeypatch, sim, keeps=False):
    npu_share = importlib.import_module("npu_share")      # 迴圈裡 import 的那份 (別的測試可能重載過)
    llm_backend = importlib.import_module("llm_backend")

    def sleep(s):
        if sim.t + s > sim.until:
            raise _Stop()
        sim.t += s

    def prewarm(wait_ready_sec, timeout, should_abort=None):   # 提案 alt-warm-abort-before-send：模擬「已送出」路徑，不呼叫
        rec = {"i": len(sim.calls), "start": sim.t, "wait": wait_ready_sec, "pause0": main_mod._npu_pause_reason()}
        sim.calls.append(rec)
        dur, ok = sim.script(sim, rec["i"], sim.t)
        sim.t += dur
        rec.update(end=sim.t, ok=ok)
        if ok == "raise":
            raise RuntimeError("prewarm 例外 (測試)")
        if ok:
            sim.ok_ends.append(sim.t)
        return ok

    def warm_needed(want, busy):
        if not want or busy:
            return False
        return True if sim.needed == "always" else not sim.resident()

    fake_time = types.SimpleNamespace(sleep=sleep, monotonic=lambda: sim.t, time=lambda: sim.t)
    monkeypatch.setattr(main_mod, "time", fake_time)
    monkeypatch.setattr(main_mod, "_next_meeting_warm_llm", lambda: True)
    monkeypatch.setattr(main_mod, "_next_meeting_keeps_llm", lambda: keeps)
    monkeypatch.setattr(npu_share, "is_resetting", lambda: sim.active("reset"))
    monkeypatch.setattr(npu_share, "alt_llm_warm_needed", warm_needed)
    monkeypatch.setattr(npu_share, "alt_llm_refresh_while_recording", lambda k: sim.refresh_ok)
    monkeypatch.setattr(npu_share, "prefetch_after_warm_load", lambda took, rec: sim.prefetch.append((sim.t, took, rec())))
    monkeypatch.setattr(llm_backend, "prewarm_hailo", prewarm)
    monkeypatch.setattr(llm_backend, "hailo_model", lambda: "qwen3:4b")
    rec_active = lambda: sim.active("session") or sim.active("mm_recording")   # noqa: E731  (同 voice_streaming：串流或會議錄音)
    monkeypatch.setitem(sys.modules, "voice_streaming", types.SimpleNamespace(is_any_recording_active=rec_active))
    monkeypatch.setitem(sys.modules, "meeting_minutes", types.SimpleNamespace(minutes_manager=_FakeMM(sim), LANG_GUARD_LAZY_NPU=True))
    monkeypatch.setitem(sys.modules, "stt_worker", types.SimpleNamespace(stt_worker=types.SimpleNamespace(is_busy=lambda: sim.active("stt_busy"))))


def _run(monkeypatch, sim, keeps=False):
    _install(monkeypatch, sim, keeps)
    with pytest.raises(_Stop):
        main_mod._alt_llm_keep_warm_loop()
    return sim


def _first_fail_then_ok(fail_at):
    """第 0 次 prewarm 在 fail_at 秒失敗，之後每次 70 s 成功。"""
    def script(sim, i, t0):
        return (fail_at - t0, False) if i == 0 else (70.0, True)
    return script


def _starts(sim):
    return [c["start"] for c in sim.calls]


# ---------------------------------------------------------------------------------------------------------------------
# 0. 前提：真的 _npu_pause_reason 的先後 (重置中排在錄音中前面) — fd5e0e5 的缺口就出在這裡
# ---------------------------------------------------------------------------------------------------------------------

def test_pause_reason_reset_wins_over_recording(monkeypatch):
    """錄音開始觸發的重啟 (npu_share.release_llm_for_recording) 期間 is_resetting() 是 True：同時在錄音也回 npu_reset。"""
    sim = _Sim(spans={"reset": [(0, 10)], "mm_recording": [(0, 100)]})
    _install(monkeypatch, sim)
    assert main_mod._npu_pause_reason() == "npu_reset"
    sim.t = 20.0
    assert main_mod._npu_pause_reason() == "recording"


# ---------------------------------------------------------------------------------------------------------------------
# 1. 被打斷 → 不退避，NPU 閒下來的第一次檢查就重載 (失敗時是哪一種忙都算)
#    第 0 次保溫在 t=60 開始。表內「next」＝第 1 次重試開始的時間 (假時鐘秒)。
#    0074 (fd5e0e5) 只認失敗時「錄音中」：v60／stt／summary／stt_busy 四種在 fd5e0e5 上會退避到 fail+600。
# ---------------------------------------------------------------------------------------------------------------------

_INTERRUPTED = {
    # v60 實際的先後：保溫載 4B 中開始錄音、外語片觸發重啟 (56.5 s)，載到一半的請求在舊 hailo-ollama 結束時失敗 → 那時還在重置中
    "v60_reset_still_running": ({"mm_recording": [(90, 400)], "reset": [(95, 151.5)]}, 151.0, 451.0),
    # 重置做完才失敗：失敗時讀到「錄音中」(PC 0074 修的那種)
    "recording": ({"mm_recording": [(90, 400)], "reset": [(95, 140)]}, 141.0, 441.0),
    # 很短的錄音在失敗前結束，失敗時在整理逐字稿
    "short_rec_then_stt": ({"mm_recording": [(90, 110)], "mm_stt": [(110, 200)], "reset": [(95, 130)]}, 131.0, 251.0),
    # 失敗時紀要正在跑 (summary)
    "summary": ({"mm_recording": [(90, 110)], "mm_stt": [(110, 120)], "mm_summary": [(120, 300)], "reset": [(95, 130)]}, 131.0, 311.0),
    # 失敗時 stt_worker 正在轉 (例如上傳的檔案)
    "stt_busy": ({"stt_busy": [(100, 200)]}, 131.0, 251.0),
    # 失敗時有即時串流錄音 (不是會議)
    "streaming_session": ({"session": [(100, 300)]}, 131.0, 311.0),
}


@pytest.mark.parametrize("name", list(_INTERRUPTED))
def test_interrupted_warm_retries_when_idle(monkeypatch, name):
    spans, fail_at, nxt = _INTERRUPTED[name]
    sim = _run(monkeypatch, _Sim(spans=spans, script=_first_fail_then_ok(fail_at), until=1500.0))
    assert sim.calls[0]["start"] == 60.0 and sim.calls[0]["pause0"] is None and sim.calls[0]["ok"] is False
    assert sim.calls[1]["start"] == nxt
    assert sim.calls[1]["pause0"] is None          # 重試一定是 NPU 閒著才送
    assert sim.calls[1]["start"] - fail_at < BACKOFF


def test_v60_failure_while_reset_running_is_the_real_ordering(monkeypatch):
    """補充 v60 的先後：失敗那一刻真的 _npu_pause_reason() 回 npu_reset (不是 recording)。
    fd5e0e5 的條件 `_npu_pause_reason() == "recording"` 在這裡不成立 → 照舊退避；0076 改成 `is not None` 才接得到。"""
    spans, fail_at, _ = _INTERRUPTED["v60_reset_still_running"]
    sim = _Sim(spans=spans)
    _install(monkeypatch, sim)
    sim.t = fail_at
    assert main_mod._npu_pause_reason() == "npu_reset"


def test_interrupted_then_minutes_loads_llm_no_extra_warm(monkeypatch):
    """被打斷後錄完、紀要把 4B 載回來 (LLM 在 NPU 上)：保溫迴圈不再送，紀要期間 (summary) 也不送 (不會和紀要的載入同時送)。"""
    spans = {"mm_recording": [(90, 400)], "reset": [(95, 151.5)], "mm_stt": [(400, 430)], "mm_summary": [(430, 600)]}
    sim = _run(monkeypatch, _Sim(spans=spans, script=_first_fail_then_ok(151.0), until=3000.0, needed="until_ok"))
    assert _starts(sim) == [60.0]


def test_npu_reset_at_check_does_not_start_warm(monkeypatch):
    """檢查時正在重置 (pause＝npu_reset)：alt_llm_warm_needed 收到 busy → 不保溫；重置做完的下一次檢查才送。"""
    sim = _run(monkeypatch, _Sim(spans={"reset": [(50, 200)]}, script=lambda s, i, t0: (70.0, True), until=300.0))
    assert _starts(sim) == [240.0]


# ---------------------------------------------------------------------------------------------------------------------
# 2. 照舊退避的情形
# ---------------------------------------------------------------------------------------------------------------------

def test_backoff_constant_is_600():
    npu_share = importlib.import_module("npu_share")
    assert npu_share.ALT_WARM_FAIL_BACKOFF_S == BACKOFF and npu_share.ALT_WARM_CHECK_S == CHECK


def test_real_failure_idle_backs_off_600(monkeypatch):
    """前後都閒著 (hailo-ollama 30 s 沒就緒)：t=90 失敗 → retry_at 690，第一次 >= 690 的檢查 (690) 才再試。"""
    sim = _run(monkeypatch, _Sim(script=lambda s, i, t0: (30.0, False) if i == 0 else (70.0, True), until=1000.0))
    assert _starts(sim)[:2] == [60.0, 690.0]


def test_whole_short_meeting_inside_one_prewarm_backs_off(monkeypatch):
    """PC 列的限制：整場 (錄音＋整理＋紀要) 都在一次 prewarm 內做完、失敗時已閒著 → 當成真失敗退避。"""
    spans = {"mm_recording": [(70, 80)], "mm_stt": [(80, 85)], "mm_summary": [(85, 100)], "reset": [(72, 100)]}
    sim = _run(monkeypatch, _Sim(spans=spans, script=_first_fail_then_ok(120.0), until=1000.0))
    assert _starts(sim)[:2] == [60.0, 720.0]


def test_refresh_failure_while_recording_backs_off(monkeypatch):
    """錄音中續命 (開始時就在錄音) 失敗：不算被打斷，照舊退避。"""
    sim = _Sim(spans={"mm_recording": [(0, 1000)]}, script=lambda s, i, t0: (5.0, False) if i == 0 else (1.0, True),
               until=800.0, refresh_ok=True)
    _run(monkeypatch, sim, keeps=True)
    assert _starts(sim)[:2] == [60.0, 665.0]
    assert sim.calls[0]["pause0"] == "recording"


@pytest.mark.parametrize("rec_at_raise", [False, True], ids=["idle", "recording"])
def test_exception_path_backs_off_600(monkeypatch, rec_at_raise):
    """prewarm 丟例外：不管當時有沒有在錄音，都照舊退避 600 s (t=70 → 670)。"""
    spans = {"mm_recording": [(65, 300)]} if rec_at_raise else {}
    sim = _run(monkeypatch, _Sim(spans=spans, script=lambda s, i, t0: (10.0, "raise") if i == 0 else (70.0, True), until=800.0))
    assert _starts(sim)[:2] == [60.0, 670.0]


# ---------------------------------------------------------------------------------------------------------------------
# 3. 一直被打斷／真的壞掉又剛好有人用 NPU：有沒有上限
# ---------------------------------------------------------------------------------------------------------------------

def test_self_heal_reset_counts_as_interrupted_but_bounded(monkeypatch):
    """hailo-ollama 一直回「LLM not loaded」：prewarm 失敗時 llm_backend._http_error 同步叫 npu_share.heal_not_loaded
    (5 分鐘內最多一次，旗標在 prewarm 回來前就設好) → 失敗時讀到 npu_reset，0076 當成被打斷、不退避。
    上限：heal 被間隔擋下的那次失敗照舊退避，所以不會連續兩次不退避；一小時內的嘗試次數有上限。"""
    last_heal = [None]

    def script(sim, i, t0):
        t_end = t0 + 1.0
        if last_heal[0] is None or t_end - last_heal[0] >= 300.0:
            last_heal[0] = t_end
            sim.spans.setdefault("reset", []).append((t_end, t_end + 40.0))
        return 1.0, False

    sim = _run(monkeypatch, _Sim(script=script, until=3600.0))
    starts = _starts(sim)
    gaps = [b - a for a, b in zip(starts, starts[1:])]
    short = [g < BACKOFF for g in gaps]
    assert not any(a and b for a, b in zip(short, short[1:]))   # 不會連續兩次「不退避」
    assert len(starts) <= 12
    assert all(c["pause0"] is None for c in sim.calls)


def test_broken_hailo_with_busy_bursts_only_retries_when_idle(monkeypatch):
    """hailo-ollama 真的壞掉 (每次 30 s 沒就緒)、又一直有短暫的 stt 工作：每次失敗時剛好在忙 → 每次都不退避，
    但每次重試都是 NPU 閒著才送、間隔至少 ALT_WARM_CHECK_S；沒有絕對上限 (次數＝閒→忙的次數)。"""
    bursts = [(t + 20.0, t + 40.0) for t in range(60, 3600, 90)]   # 每 90 s 一段 20 s 的 stt 工作
    sim = _run(monkeypatch, _Sim(spans={"stt_busy": bursts}, script=lambda s, i, t0: (30.0, False), until=3600.0))
    starts = _starts(sim)
    assert all(c["pause0"] is None for c in sim.calls)
    assert all(b - a >= CHECK for a, b in zip(starts, starts[1:]))
    assert len(starts) >= 10      # 0076 之前 (每次都退避) 一小時最多 6 次；這裡記下「不退避」讓次數變多


def test_back_to_back_meetings_retry_only_when_idle(monkeypatch):
    """兩場間隔很短 (61 s)、每場開錄 5 s 觸發 56.5 s 重啟 (LLM 被卸)、沒有紀要：錄完第一次閒置檢查就重載，
    又撞上下一場 → 5 場撞 5 次 (撞了不退避；58d2819／fd5e0e5 每次撞完退避 600 s，同一條時間線撞 3 次、保溫 4 次)。每次保溫都是閒著才送、錄音中一次都不送。"""
    meetings = [(100.0 + k * 361.0, 400.0 + k * 361.0) for k in range(5)]
    resets = [(a + 5.0, a + 61.5) for a, _ in meetings]

    def script(sim, i, t0):
        for a, b in resets:
            if t0 < a < t0 + 70.0:
                return b - 0.5 - t0, False
        return 70.0, True

    sim = _run(monkeypatch, _Sim(spans={"mm_recording": meetings, "reset": resets}, script=script, until=2400.0, needed="until_ok"))
    assert all(c["pause0"] is None for c in sim.calls)
    for c in sim.calls:
        assert not any(a <= c["start"] < b for a, b in meetings)
    assert [c["ok"] for c in sim.calls] == [False] * 5 + [True]


# ---------------------------------------------------------------------------------------------------------------------
# 4. 載入後讀回 Whisper HEF (prefetch_after_warm_load) 的條件沒被 0074／0076 改掉
# ---------------------------------------------------------------------------------------------------------------------

def test_prefetch_after_idle_success_even_if_recording_started(monkeypatch):
    """閒置保溫成功 (中間開始錄音、語系固定不卸 LLM)：照舊叫 prefetch_after_warm_load(took)，由它自己看到在錄音就停。"""
    sim = _run(monkeypatch, _Sim(spans={"mm_recording": [(90, 1000)]}, script=lambda s, i, t0: (70.0, True), until=300.0))
    assert _starts(sim) == [60.0]
    assert sim.prefetch == [(130.0, 70.0, True)]


def test_no_prefetch_after_refresh_or_failure(monkeypatch):
    """錄音中續命成功、被打斷、真失敗：都不叫 prefetch_after_warm_load。"""
    sim = _Sim(spans={"mm_recording": [(0, 200)]}, script=lambda s, i, t0: (1.6, True), until=150.0, refresh_ok=True)
    _run(monkeypatch, sim, keeps=True)
    assert len(sim.calls) == 2 and sim.prefetch == []
    spans, fail_at, _ = _INTERRUPTED["recording"]
    sim2 = _run(monkeypatch, _Sim(spans=spans, script=lambda s, i, t0: (fail_at - t0, False), until=420.0))
    sim3 = _run(monkeypatch, _Sim(script=lambda s, i, t0: (30.0, False), until=600.0))
    assert sim2.prefetch == [] and sim3.prefetch == []


# ---------------------------------------------------------------------------------------------------------------------
# 5. 隨機時間線：真的迴圈 vs 照「開始時 None、失敗時不是 None 就不退避」寫的參考模型
# ---------------------------------------------------------------------------------------------------------------------

def _ref_pause(spans, t):
    def on(k):
        return any(a <= t < b for a, b in spans.get(k, ()))
    if on("reset"):
        return "npu_reset"
    if on("session") or on("mm_recording"):
        return "recording"
    if on("mm_summary"):
        return "summary"
    if on("mm_stt") or on("stt_busy"):
        return "stt"
    return None


def _ref_model(spans, results, until, refresh_ok):
    """參考模型：回傳每次 prewarm 開始的時間。results[i]＝(花的秒數, ok／False／"raise")。"""
    t, retry, starts = 0.0, 0.0, []
    while t + CHECK <= until:
        t += CHECK
        if t < retry:
            continue
        p = _ref_pause(spans, t)
        if p == "recording":
            if not refresh_ok:
                continue
        elif p is not None:
            continue
        dur, ok = results[len(starts)]
        starts.append(t)
        t += dur
        if ok == "raise":
            retry = t + BACKOFF
        elif not ok and not (p is None and _ref_pause(spans, t) is not None):
            retry = t + BACKOFF
    return starts


def _random_case(rng):
    kinds = ["session", "mm_recording", "mm_stt", "mm_summary", "stt_busy", "reset"]
    spans = {}
    for _ in range(rng.randint(0, 8)):
        a = rng.uniform(0, 3400)
        spans.setdefault(rng.choice(kinds), []).append((a, a + rng.choice([5.0, 20.0, 56.5, 90.0, 300.0])))
    results = [(rng.choice([1.0, 5.0, 30.0, 70.0, 109.0]), rng.choice([True, False, False, "raise"])) for _ in range(80)]
    return spans, results, rng.random() < 0.3


def test_random_timelines_match_reference_model(monkeypatch):
    rng = random.Random(SEED)
    bad = []
    for n in range(N_RANDOM):
        spans, results, refresh_ok = _random_case(rng)
        sim = _Sim(spans=spans, script=lambda s, i, t0, r=results: r[i], until=3600.0, refresh_ok=refresh_ok)
        _run(monkeypatch, sim, keeps=refresh_ok)
        want = _ref_model(spans, results, 3600.0, refresh_ok)
        if _starts(sim) != want:
            bad.append((n, _starts(sim)[:6], want[:6]))
        monkeypatch.undo()
    assert not bad, bad[:3]


# ---------------------------------------------------------------------------------------------------------------------
# 6. 哪些語系設定會走到閒置保溫 (_next_meeting_warm_llm)／錄音中續命 (_next_meeting_keeps_llm)
#    網頁即時稿選 SenseVoice (預設)、這台裝了 SenseVoice 和 Qwen3-ASR-0.6B、即時翻譯不是 Whisper、svauto-lazy-npu 開著。
# ---------------------------------------------------------------------------------------------------------------------

_LANG_TABLE = {
    # 語系: (_next_meeting_keeps_llm, _next_meeting_warm_llm)
    "auto": (False, True),    # ⑩：語系自動也保溫；錄音中第一次要比對外語才卸 LLM → 0074／0076 的主要情境
    "zh": (True, True), "yue": (True, True), "en": (True, True), "ja": (True, True),   # SenseVoice 固定語系：整場不卸
    "ko": (True, True), "fr": (True, True), "es": (True, True), "ar": (True, True),     # SV_LANG_ENGINE → Qwen3-ASR-0.6B (CPU)
    "ms": (False, False),     # SenseVoice 不支援、表上沒有 → Whisper：不保溫，開錄就卸
    "pt": (False, False), "it": (False, False), "de": (False, False),     # 12-24 加的語系：同 ms (表上沒有)
}


@pytest.fixture
def lang_env(monkeypatch):
    import asr_language
    import qwen_worker
    import refine_transcript
    npu_share = importlib.import_module("npu_share")
    st = {"lang": "auto", "lazy": True, "qwen": None, "tr": "llm"}
    monkeypatch.setattr(asr_language, "load_asr_language", lambda: st["lang"])
    monkeypatch.setitem(sys.modules, "voice_pipeline", types.SimpleNamespace(load_live_asr_preference=lambda: "sensevoice"))
    monkeypatch.setattr(npu_share, "npu_models", lambda: {"live_translate_engine": st["tr"]})
    monkeypatch.setattr(refine_transcript, "check_available", lambda: None)
    monkeypatch.setattr(qwen_worker, "check_available", lambda e: st["qwen"])

    def run():
        monkeypatch.setitem(sys.modules, "meeting_minutes", types.SimpleNamespace(LANG_GUARD_LAZY_NPU=st["lazy"]))
        return main_mod._next_meeting_keeps_llm(), main_mod._next_meeting_warm_llm()
    return st, run


@pytest.mark.parametrize("lang", list(_LANG_TABLE))
def test_language_reaches_warm_path(lang_env, lang):
    st, run = lang_env
    st["lang"] = lang
    assert run() == _LANG_TABLE[lang]


def test_language_auto_without_lazy_or_qwen_missing(lang_env):
    """svauto-lazy-npu 關掉：語系自動不保溫 (90d1718 的行為)；Qwen3-ASR 沒裝：韓／法／西／阿不保溫；即時翻譯用 Whisper：全部不保溫。"""
    st, run = lang_env
    st["lazy"] = False
    assert run() == (False, False)
    st["lazy"], st["lang"], st["qwen"] = True, "ko", "沒裝 (測試)"
    assert run() == (False, False)
    st["lang"], st["qwen"], st["tr"] = "zh", None, "whisper"
    assert run() == (False, False)
