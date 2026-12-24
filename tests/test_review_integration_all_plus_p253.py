# -*- coding: utf-8 -*-
"""P253 (agy@mac，2026-12-24)：外語線整包 (⑦⑧⑨⑩⑪＋①②b③＋0071～0078)＋保溫空窗 (0079／0080／0081)＋⑫ (0082／0083／0084)
疊在一起的整合複審，只找疊在一起才出現的問題。只報不修。

審查對象：git diff 90d1718 4802617 (88 個 commit；tree 88e90af＝PC EXPECTED_TREE)。
報告：~/wrk_herdr_agy/mac_reports/P253-localnote-integration-all-plus.md。
缺任何一組 (sv_lang_guard 沒有 guard_lang／ZH_YUE_SKIP_WINDOW／keep_overflow、prewarm_hailo 沒有 should_abort、
meeting_minutes 沒有 lazy_npu_on_first_need) 就整檔 skip。

做法 (harness 只 import、不改)：
- S1 (請看 1)：P251 的時間線 (test_review_alt_warm_abort_p251._Sim：假時鐘、區間 spans) 加上錄音事件。真的
  main._alt_llm_keep_warm_loop／main._npu_pause_reason／llm_backend.prewarm_hailo／ForeignLangGuard.defer (on_first_need)／
  meeting_minutes.lazy_npu_on_first_need／meeting_minutes._release_llm_for_recording／npu_share.release_llm_for_recording 照跑，
  只換掉時鐘、執行緒 (同步跑)、重啟 hailo-ollama (_restart_hailo_ollama 記一段 reset 區間；4B 正在載入時 57 s、LLM 在 NPU 上 6.7 s、
  不在 0.2 s；正在送的 1 token 請求被重啟打斷)、stt_worker.paused 與先載 Whisper (記時間)。
- S2 (請看 2)：P240 的 _run_timed (真的切片迴圈＋錄完收尾原始碼＋假時鐘)；⑪／⑫ 用 monkeypatch.setattr 開關常數。
- S3 (請看 3)：同 S2；最壞序列 (開頭 nospeech 假名底噪佔 DEFER_MAX) 與隨機模型 (SEED、組數見常數)。
- S4 (請看 4)：開關全關的接線 (保溫判斷、guard_lang、名額常數)；跨 commit 400 場比對在 Mac 腳本做，見報告。
- S5 (請看 5)：只換一邊 (monkeypatch 拿掉 guard_lang／換成舊簽名的 prewarm_hailo)；真檔混搭在 Mac 腳本做，見報告。
- 不真的 sleep、不開背景執行緒 (meeting_minutes.threading 換成同步的假 Thread)、不叫 git、不讀真的錄音／紀要。
  隨機用 random.Random(SEED)。人名用「王經理」「Encik Wang」。
- 字元：漢字、假名、諺文音節直接寫；全形空白、零寬字元、半形片假名、Jamo、全形拉丁字母、阿拉伯文都不出現 (要用時寫 \\u 跳脫)。
未在 Windows／Pi 驗證；未用真實資料驗證。
"""
import contextlib
import importlib
import importlib.util
import inspect
import random
import re
import sys
import types

import pytest
import requests

import test_review_sv_early_p228 as T

_G_SRC = T.GUARD_SRC
_MM_SRC = (T.CD / "meeting_minutes.py").read_text(encoding="utf-8")
_LB_SRC = (T.CD / "llm_backend.py").read_text(encoding="utf-8")
_PREP = ("def guard_lang(" in _G_SRC and "ZH_YUE_SKIP_WINDOW = " in _G_SRC and "def keep_overflow(" in _G_SRC
         and "def lazy_npu_on_first_need(" in _MM_SRC and "should_abort: Optional[Callable[[], bool]] = None" in _LB_SRC)
if not _PREP:
    pytest.skip("這檔只審 外語線整包＋保溫空窗＋⑫ 疊在一起的樹", allow_module_level=True)

import test_review_alt_warm_abort_p251 as W51  # noqa: E402
import test_review_stack_7_8_9_10_p240 as R  # noqa: E402
from test_review_sv_early_p228 import m  # noqa: E402,F401  (module fixture)

main_mod = W51.main_mod
NEU, UNK = T.NEU, T.UNK
NS = "<|nospeech|>"
CHECK = W51.CHECK
LONG_RESTART, MID_RESTART, SHORT_RESTART = 57.0, 6.7, 0.2   # 重啟 hailo-ollama：4B 正在載入／LLM 在 NPU 上／不在 (12-02 .228、v46)
SEED_T, N_T = 2531, 300       # S1 隨機時間線
SEED_Z, N_Z = 2532, 150       # S2 隨機中文／粵語會議
SEED_W, N_W = 2533, 60        # S3 隨機外語會議 (p＝0.25)

AR_W = ("\u0633\u0646\u0646\u0627\u0642\u0634 \u062c\u062f\u0648\u0644 \u0627\u0644\u062a\u062f\u0631\u064a\u0628 "
        "\u0627\u0644\u0623\u0633\u0628\u0648\u0639 \u0627\u0644\u0642\u0627\u062f\u0645.")   # 阿拉伯文「下週討論培訓時程。」
W = {"ms": R.MS_W, "es": R.ES_W, "fr": R.FR_W, "ar": AR_W}
FOREIGN = ["ms", "es", "fr", "ar"]
GARBLE_JA = "ネモズバリをテ."       # .228 v64 那片的樣子 (標 nospeech、7 個假名)
GARBLE_KO = "나비르손또의 리더."
EXTRA = {
    "zy": ("<|yue|>", "已经加装8只警示灯，并在9月10日前完成全员复训。", "已經加裝8隻警示燈，並在9月10日前完成全員複訓。", NEU),  # ⑪ 會跳過
    "yue_c": ("<|yue|>", "我哋今日開會講吓培訓嘅安排。", "我們今天開會講一下培訓的安排。", NEU),
    "h_ko_ar": ("<|ko|>", R.Q.KO_MS_JUNK, AR_W, NEU),
    "h_ja_ar": ("<|ja|>", T.JA_JUNK, AR_W, NEU),
    "t_ar": ("<|en|>", T.EN_JUNK, AR_W, NEU),
    "q9_ja": ("<|ja|>", T.JA_JUNK, "Merci beaucoup.", NEU),          # ⑨：假名亂碼配短拉丁字
    "q9_ko": ("<|ko|>", R.Q.KO_MS_JUNK, "Gracias amigo.", NEU),       # ⑨：諺文亂碼配短拉丁字
    "nz_en": ("<|en|>", "Oh.", None, UNK),                             # 底噪長度 (不觸發)
    "ns_zh": (NS, GARBLE_JA, None, UNK),          # ⑫ 會換成 ja 的亂碼片，Whisper 寫中文 (中文會議裡的底噪)
    "nsk_zh": (NS, GARBLE_KO, None, UNK),         # 同上，換成 ko
    "nsn": (NS, "ネモズバリ", "", UNK),            # ⑫ 會換的 nospeech 假名底噪，Whisper 回空字串 (判看不出來)
    "nsn_ty": (NS, "ネモズバリ", "Thank you.", UNK),   # 同上，Whisper 寫短幻覺
    "ns_short": (NS, "ネ.", None, UNK),            # 底噪長度：⑫ 不換
    "ns_zh1": (NS, "中文中文の", None, UNK),       # 假名不到一半：⑫ (0083) 不換
    **{f"ns_{F}": (NS, GARBLE_JA, W[F], UNK) for F in FOREIGN},       # ⑫ 的目標：nospeech 假名亂碼，Whisper 寫外語
    **{f"nsk_{F}": (NS, GARBLE_KO, W[F], UNK) for F in FOREIGN},
    **{f"g_{F}_yg": ("<|yue|>", y, W[F], NEU) for F, y in (("ms", "沙央马他。"), ("es", "因为四门。"), ("fr", "怒啊龙。"),
                                                            ("ar", "萨那卡西。"))},
}


@pytest.fixture(autouse=True)
def _kinds53(monkeypatch):
    for k, v in EXTRA.items():
        monkeypatch.setitem(R.X, k, v)


@pytest.fixture(scope="module")
def mm(m):
    """meeting_minutes (在 m 的 sys.modules 環境裡 import)。"""
    return importlib.import_module("meeting_minutes")


# =====================================================================================================================
# S1 (請看 1)：⑩ on_first_need × 保溫空窗 (0079／0081) × 0076 — 同一條時間線
# =====================================================================================================================

class _ISim(W51._Sim):
    """P251 的 _Sim 加上錄音事件 (events：(時間, 名稱, 函式)) 與重啟 hailo-ollama 的模型。"""

    def __init__(self, events=(), **kw):
        kw.setdefault("needed", "resident")
        super().__init__(**kw)
        self.events = sorted(events, key=lambda e: e[0])
        self.inflight = None        # 正在送的 1 token 請求 (開始, 預定結束)
        self.killed_at = None
        self.restarts = []          # (開始, 長度)
        self.last_reset_end = None
        self.join_until = None
        self.warm_at = []           # 先載 Whisper (_warm_whisper_for_lang_guard) 開始的時間
        self.fires = []
        self.ensure_calls = 0

    def advance(self, to, stop_on_kill=False):
        while self.events and self.events[0][0] <= to:
            et, _name, fn = self.events.pop(0)
            self.t = max(self.t, et)
            fn(self)
            if stop_on_kill and self.killed_at is not None:
                return
        self.t = max(self.t, to)

    def resident_at(self, t):
        resets = [a for a, b in self.spans.get("reset", ()) if a <= t]
        loads = [e for e in self.ok_ends if e <= t]
        return bool(loads) and (not resets or max(loads) > max(resets))


def _sync_thread_cls(sim):
    class _SyncThread:
        def __init__(self, target=None, daemon=None, name=None, args=(), kwargs=None):
            self._target, self.name = target, name

        def start(self):
            self._target()

        def join(self, timeout=None):
            end = sim.last_reset_end
            if end is not None and end > sim.t:
                sim.join_until = min(end, sim.t + (timeout if timeout is not None else 1e9))

        def is_alive(self):
            return False
    return _SyncThread


def _install_timeline(monkeypatch, sim, m, mm, other_reset_running=False):
    """S1 的接線：P251 的狀態＋prewarm_hailo 讀的東西 (時間會跑事件)＋⑩ 的回呼與卸 LLM。回 (guard, npu_share, lb)。"""
    npu_share = W51._install_state(monkeypatch, sim)
    monkeypatch.setitem(sys.modules, "stt_worker", types.SimpleNamespace(stt_worker=types.SimpleNamespace(
        is_busy=lambda: sim.active("stt_busy"), paused=contextlib.nullcontext)))
    lb = importlib.import_module("llm_backend")

    def sleep(s):
        sim.trace.append("sleep")
        sim.advance(sim.t + s)

    def healthy(backend, force_refresh=False):
        sim.trace.append("health")
        return not sim.active("notready")

    def free():
        sim.trace.append("free")
        sim.advance(sim.t + sim.free_dur)

    def post(url, json=None, timeout=None):
        sim.trace.append("post")
        rec = {"t": sim.t, "pause": main_mod._npu_pause_reason()}
        sim.posts.append(rec)
        end = sim.t + sim.load_dur
        sim.inflight, sim.killed_at = (sim.t, end), None
        sim.advance(end, stop_on_kill=True)
        sim.inflight = None
        rec["end"] = sim.t
        if sim.killed_at is not None:
            rec["status"] = "killed"
            raise requests.ConnectionError("fake: hailo-ollama 被重啟")
        rec["status"] = 200
        sim.ok_ends.append(sim.t)
        return types.SimpleNamespace(status_code=200, text="ok")

    monkeypatch.setattr(lb, "time", types.SimpleNamespace(sleep=sleep, monotonic=lambda: sim.t, time=lambda: sim.t,
                                                          perf_counter=lambda: sim.t))
    monkeypatch.setattr(lb, "is_backend_healthy", healthy)
    monkeypatch.setattr(lb, "_free_npu_for_llm", free)
    monkeypatch.setattr(lb.requests, "post", post)
    monkeypatch.setattr(lb, "_http_error", lambda backend, code, text: sim.http_errors.append(code))
    monkeypatch.setattr(lb, "hailo_model", lambda: "qwen3:4b")
    monkeypatch.setattr(lb, "HAILO_KEEP_ALIVE", 1800)

    # 卸 LLM：真的 npu_share.release_llm_for_recording，只換重啟 hailo-ollama
    def restart():
        if sim.inflight is not None:
            dur = LONG_RESTART
            sim.killed_at = sim.t
        elif sim.resident_at(sim.t):
            dur = MID_RESTART
        else:
            dur = SHORT_RESTART
        sim.spans.setdefault("reset", []).append((sim.t, sim.t + dur))
        sim.restarts.append((sim.t, dur))
        sim.last_reset_end = sim.t + dur
    monkeypatch.setattr(npu_share, "_restart_hailo_ollama", restart)
    monkeypatch.setattr(npu_share, "shared_group", lambda force_refresh=False: None)
    monkeypatch.setitem(npu_share._reset_state, "running", bool(other_reset_running))
    monkeypatch.setattr(npu_share, "_llm_released_at", [0.0])
    monkeypatch.setattr(mm, "threading", types.SimpleNamespace(Thread=_sync_thread_cls(sim)))

    def warm(guard=None, *a, **k):
        sim.warm_at.append(sim.join_until if sim.join_until is not None and sim.join_until > sim.t else sim.t)
        guard.whisper_ready.set()
        return True
    monkeypatch.setattr(mm, "_warm_whisper_for_lang_guard", warm)

    guard = m.g.ForeignLangGuard(clock=lambda: sim.t)
    metrics = {}
    llm_released = [False]

    def ensure():   # 照 meeting_minutes 開錄的 _ensure_npu_for_whisper
        sim.ensure_calls += 1
        if not llm_released[0]:
            llm_released[0] = True
            return mm._release_llm_for_recording(metrics)
        return None
    cb = mm.lazy_npu_on_first_need(guard, None, ensure, lambda: None)

    def on_first_need():
        sim.fires.append(sim.t)
        cb()
    guard.on_first_need = on_first_need
    return guard, npu_share, lb


def _meeting_events(guard, R0, E, F=None, n_need=1):
    """錄音 [R0, E)；F：第一個要比對的片 (標 ko、亂碼 8 字) 在 F 進 defer (之後 n_need-1 片每 6 s 一片)；E 設 tail_only。"""
    ev = []
    if F is not None:
        for j in range(n_need):
            ev.append((F + 6.0 * j, "need", lambda s: guard.defer(object(), "<|ko|>", T.KO_JUNK, {}, early=True)))
    ev.append((E, "tail", lambda s: setattr(guard, "tail_only", True)))
    return ev


def _run_timeline(monkeypatch, m, mm, R0, E, F=None, stt=20.0, summ=60.0, free_dur=0.0, load_dur=70.0, until=None,
                  resident0=False, other_reset_running=False, n_need=1):
    spans = {"mm_recording": [(R0, E)], "mm_stt": [(E, E + stt)], "mm_summary": [(E + stt, E + stt + summ)]}
    s_end = E + stt + summ
    sim = _ISim(spans=spans, until=until if until is not None else s_end + 3 * CHECK, free_dur=free_dur, load_dur=load_dur)
    if resident0:
        sim.ok_ends.append(0.0)
    guard, npu_share, lb = _install_timeline(monkeypatch, sim, m, mm, other_reset_running)
    sim.events = sorted(_meeting_events(guard, R0, E, F, n_need), key=lambda e: e[0])
    real_prewarm = lb.prewarm_hailo

    def spy(*a, **k):
        t0 = sim.t
        r = real_prewarm(*a, **k)
        sim.results.append((t0, r, k.get("should_abort") is not None, sim.t))
        return r

    def main_sleep(s):
        if sim.t + s > sim.until:
            raise W51._Stop()
        sim.advance(sim.t + s)
        sim.checks.append((sim.t, main_mod._npu_pause_reason()))

    def warm_needed(want, busy):
        return bool(want) and not busy and not sim.resident_at(sim.t)

    monkeypatch.setattr(lb, "prewarm_hailo", spy)
    monkeypatch.setattr(main_mod, "time", types.SimpleNamespace(sleep=main_sleep, monotonic=lambda: sim.t, time=lambda: sim.t))
    monkeypatch.setattr(main_mod, "_next_meeting_warm_llm", lambda: True)    # ⑩：SenseVoice＋語系自動也保溫
    monkeypatch.setattr(main_mod, "_next_meeting_keeps_llm", lambda: False)  # 錄音中不續命 (語系自動)
    monkeypatch.setattr(npu_share, "alt_llm_warm_needed", warm_needed)
    monkeypatch.setattr(npu_share, "alt_llm_refresh_while_recording", lambda k: False)
    monkeypatch.setattr(npu_share, "prefetch_after_warm_load", lambda took, rec: sim.prefetch.append(sim.t))
    with pytest.raises(W51._Stop):
        main_mod._alt_llm_keep_warm_loop()
    sim.R0, sim.E, sim.F, sim.s_end = R0, E, F, s_end
    return sim


def _violations(sim):
    """三條路疊在一起的不變量；回傳違反的清單 (空＝都守住)。"""
    bad = []
    if any(p["pause"] is not None for p in sim.posts):
        bad.append("POST 在 NPU 被用時送出")
    if len(sim.restarts) > 1:
        bad.append("一場重啟 2 次以上")
    for rt, dur in sim.restarts:
        if any(p["status"] == 200 and p["t"] < rt < p["end"] for p in sim.posts):
            bad.append("卸 LLM 後 4B 照樣載完")
        if sim.warm_at and sim.warm_at[0] < rt + dur - 1e-9:
            bad.append("重啟還沒做完就先載 Whisper")
    if sim.restarts and sim.F is not None and sim.F >= sim.E:
        bad.append("錄音結束後才觸發也卸 LLM")
    # 閒下來 (錄完整理、紀要、跨過這時間的那次 prewarm_hailo 都做完) 的時間
    idle = max([sim.s_end] + [t1 for t0, _r, _ab, t1 in sim.results if t0 <= sim.s_end <= t1])
    if not sim.resident_at(idle):
        nxt = [t0 for t0, _r, _ab, _t1 in sim.results if t0 >= idle]   # 閒下來後第一次叫 prewarm_hailo 的時間
        if not nxt or nxt[0] > idle + CHECK + 1e-9:
            bad.append("錄完閒下來後沒有在一次檢查內重新保溫 (退避)")
    return bad


# 情境表：(R0, E, F, free_dur, load_dur, resident0, other_reset_running) → (重啟長度清單, POST 結果, 先載 Whisper 時間, 退避後第一個 POST)
_TL_CASES = {
    # 保溫 1 token 請求 60 s 送出 (載 4B 70 s)；65 s 開錄；75 s 第一個外語片 → 重啟打斷 4B 載入 (57 s)，Whisper 132 s 才開始載；
    # 被打斷不退避 (0076)，檢查時間從 75 s 起每 60 s，紀要 380 s 做完後 435 s 重新保溫
    "inflight_foreign": ((65.0, 300.0, 75.0, 0.0, 70.0, False, False), ([57.0], ["killed", 200], 132.0, 435.0)),
    # 同上但整場中文 (沒有要比對的片)：4B 在錄音中載完 (⑩ 要的：LLM 留在 NPU、錄音中可預先整理)，錄完不必再載
    "inflight_zh": ((65.0, 300.0, None, 0.0, 70.0, False, False), ([], [200], None, None)),
    # 放開 NPU 要等 20 s (STT 鎖)，這段時間開錄 → 0081 放開後不送 (不退避)；之後外語片重啟只要 0.2 s (LLM 不在)；380 s 閒下來再保溫 (放開 NPU 20 s 後送)
    "free_then_rec": ((70.0, 300.0, 90.0, 20.0, 70.0, False, False), ([0.2], [200], 90.2, 400.0)),
    # 開錄前 4B 已在 NPU 上：外語片重啟 6.7 s；錄完 LLM 已被卸 → 420 s 重新保溫
    "resident_foreign": ((65.0, 300.0, 75.0, 0.0, 70.0, True, False), ([6.7], [200], 81.7, 420.0)),
    # 錄完 (tail_only) 才有要比對的片：defer 不記也不觸發 (tail 時 fire 是 False)，不卸 LLM、不載 Whisper
    "fire_after_end": ((65.0, 300.0, 305.0, 0.0, 70.0, True, False), ([], [], None, None)),
    # 另一個重置正在跑 (例如 heal_not_loaded)：release_llm_for_recording 直接回 False，不重啟、也不重試 → 4B 照樣載完、Whisper 75 s 就開始載
    "other_reset": ((65.0, 300.0, 75.0, 0.0, 70.0, False, True), ([], [200], 75.0, None)),
}


@pytest.mark.parametrize("case", sorted(_TL_CASES), ids=sorted(_TL_CASES))
def test_s1_timeline_table(m, mm, monkeypatch, case):
    (R0, E, F, free_dur, load_dur, res0, other), (want_restarts, want_posts, want_warm, want_next) = _TL_CASES[case]
    sim = _run_timeline(monkeypatch, m, mm, R0, E, F, free_dur=free_dur, load_dur=load_dur, resident0=res0,
                        other_reset_running=other)
    assert [round(d, 1) for _, d in sim.restarts] == want_restarts
    assert [p["status"] for p in sim.posts] == want_posts
    assert (round(sim.warm_at[0], 1) if sim.warm_at else None) == want_warm
    after = [p["t"] for p in sim.posts if p["t"] >= sim.s_end]
    assert (after[0] if after else None) == want_next
    assert len(sim.fires) == (1 if F is not None and F < E else 0)
    assert _violations(sim) == []   # other_reset 沒有重啟，「卸 LLM 後 4B 照樣載完」量不到，見下一條


def test_s1_other_reset_running_release_skipped_no_retry(m, mm, monkeypatch):
    """另一個重置正在跑時 on_first_need 的卸 LLM 直接放棄 (release_llm_for_recording 看 _reset_state["running"])，
    llm_released 已設 True、這場不再試；4B 載入照跑，Whisper 在 4B 還在載時就開始載。90d1718 開錄就卸 LLM 時一樣會放棄 (不是疊合才有)，
    只是 ⑩ 讓卸 LLM 延到錄音中第一個外語片，撞上的時間點變了。"""
    sim = _run_timeline(monkeypatch, m, mm, 65.0, 300.0, 75.0, other_reset_running=True)
    assert sim.restarts == [] and sim.ensure_calls == 1
    p = sim.posts[0]
    assert p["status"] == 200 and p["t"] < sim.warm_at[0] < p["end"]


def test_s1_inflight_load_continues_into_recording_until_first_need(m, mm, monkeypatch):
    """保溫的 1 token 請求在開錄前送出：0079／0081 只擋「還沒送」，送出後照樣在錄音中載 4B；⑩ 開錄不卸 LLM，
    要等第一個外語片 (on_first_need) 的重啟才打斷。F 越晚，Whisper 越晚能用 (最壞＝4B 快載完時才觸發)。"""
    rows = []
    for F in (66.0, 90.0, 125.0, 129.0):
        with monkeypatch.context() as mp:
            sim = _run_timeline(mp, m, mm, 65.0, 300.0, F)
        rows.append((F, [round(d, 1) for _, d in sim.restarts], round(sim.warm_at[0] - F, 1), sim.posts[0]["status"]))
        assert _violations(sim) == []
    assert rows == [(66.0, [57.0], 57.0, "killed"), (90.0, [57.0], 57.0, "killed"), (125.0, [57.0], 57.0, "killed"),
                    (129.0, [57.0], 57.0, "killed")]


def test_s1_n_need_slices_one_restart(m, mm, monkeypatch):
    """同一場很多片要比對：on_first_need 只觸發 1 次、重啟 1 次。"""
    sim = _run_timeline(monkeypatch, m, mm, 65.0, 300.0, 75.0, n_need=8)
    assert len(sim.fires) == 1 and len(sim.restarts) == 1 and sim.ensure_calls == 1


def _random_tl(rng):
    R0 = rng.choice([1.0, 30.0, 59.0, 61.0, 65.0, 90.0, 125.0, 131.0, 200.0])
    E = R0 + rng.choice([5.0, 30.0, 120.0, 400.0])
    F = rng.choice([None, None, R0 + rng.uniform(0.0, E - R0 + 20.0)])
    return dict(R0=R0, E=E, F=F, stt=rng.choice([1.0, 20.0, 90.0]), summ=rng.choice([0.5, 60.0, 200.0]),
                free_dur=rng.choice([0.0, 0.0, 3.0, 25.0]), load_dur=rng.choice([1.6, 33.0, 70.0, 109.0]),
                resident0=rng.random() < 0.3)


def test_s1_random_timelines_invariants(m, mm, monkeypatch):
    """SEED_T、N_T 組隨機先後 (錄音開始、第一個外語片、錄完整理、紀要、放開 NPU 等多久、載 4B 多久、開頭 LLM 在不在)：
    不變量全部守住；另外數最壞的「第一個外語片 → 可以開始載 Whisper」多久。"""
    rng = random.Random(SEED_T)
    worst, killed, zh_load_in_rec = 0.0, 0, 0
    for _ in range(N_T):
        p = _random_tl(rng)
        with monkeypatch.context() as mp:
            sim = _run_timeline(mp, m, mm, **p)
        assert _violations(sim) == [], (p, sim.restarts, sim.posts, sim.warm_at)
        if sim.warm_at and p["F"] is not None and p["F"] < p["E"]:
            worst = max(worst, sim.warm_at[0] - p["F"])
        killed += sum(1 for q in sim.posts if q["status"] == "killed")
        zh_load_in_rec += sum(1 for q in sim.posts if q["status"] == 200 and q["t"] < p["R0"] < q["end"] and p["F"] is None)
    assert round(worst, 1) == LONG_RESTART
    assert killed > 0 and zh_load_in_rec > 0


# =====================================================================================================================
# S2 (請看 2)：⑫ × ⑩／⑪ — 中文／粵語會議的 on_first_need 次數與第一次的片號
# =====================================================================================================================

def _fires(m, monkeypatch, kinds, jako, skip, delay=13.0):
    with monkeypatch.context() as mp:
        mp.setattr(m.g, "NOSPEECH_AS_JAKO", jako)
        mp.setattr(m.g, "ZH_YUE_SKIP", skip)
        r = R._run_timed(m, mp, kinds, "post", delay)
    return [i for i, _ in r.fires], list(r.fakes.whisper_calls)


Z = ["zh"] * 5
# 序列 → {(⑫, ⑪): 觸發片號}；(True, True)＝疊在一起
_Z_CASES = {
    # ⑪ 跳過的 yue 片＋後面 ⑫ 換標記的亂碼片：疊起來在亂碼片觸發 (只開 ⑫ 時在 yue 片就觸發)
    "zy_then_garble": (Z + ["zy", "zh", "zh", "ns_zh", "zh", "zh"], {(1, 1): [8], (1, 0): [5], (0, 1): [], (0, 0): [5]}),
    # 開頭就是亂碼片 (中文情境還沒成立)
    "garble_first": (["ns_zh"] + Z + ["zy", "zh"], {(1, 1): [0], (1, 0): [0], (0, 1): [], (0, 0): [6]}),
    # 韓文亂碼也一樣
    "garble_ko": (Z + ["nsk_zh"] + ["zh"] * 3, {(1, 1): [5], (1, 0): [5], (0, 1): [], (0, 0): []}),
    # 底噪長度、假名不到一半的 nospeech 片：⑫ 不換，和只開 ⑪ 相同。zy 片不被 ⑪ 跳過：前 5 片有 2 片 nospeech，
    # 中文情境 (前 5 片至少 4 片標 zh) 不成立 (⑪ 單獨就這樣，should_probe 記的是原標記，不是疊合造成)
    "noise_only": (Z + ["ns_short", "ns_zh1", "zy", "nz_en", "zh"], {(1, 1): [7], (1, 0): [7], (0, 1): [7], (0, 0): [7]}),
    # 兩片亂碼：第 2 片用掉最後一個 DEFER_MAX 名額，但每場只觸發 1 次 (關掉 ⑫ 時 zy 也因前面 2 片 nospeech 不被跳過)
    "two_garbles": (Z + ["ns_zh", "zh", "nsk_zh", "zy", "zh"], {(1, 1): [5], (1, 0): [5], (0, 1): [8], (0, 0): [8]}),
    # 粵語會議：yue 片本來就比對 (⑪ 只看中文情境)，⑫ 不改第一次
    "yue_meeting": (["yue_c", "ns_zh", "yue_c", "zh", "yue_c"], {(1, 1): [0], (1, 0): [0], (0, 1): [0], (0, 0): [0]}),
    # 中文會議中段標 en 的「OK」(2 字、第 1 個名額)：記下但不觸發；只有 ⑪ 關掉時 zy 觸發
    "zh_en_mid": (Z + ["zy", "ns_zh1", "zh_en", "zh"], {(1, 1): [], (1, 0): [5], (0, 1): [], (0, 0): [5]}),
}


@pytest.mark.parametrize("case", sorted(_Z_CASES), ids=sorted(_Z_CASES))
def test_s2_first_need_table(m, monkeypatch, case):
    kinds, want = _Z_CASES[case]
    got = {k: _fires(m, monkeypatch, kinds, bool(k[0]), bool(k[1]))[0] for k in want}
    assert got == want


def _rand_zh(rng):
    t = rng.random()
    if t < 0.7:   # 中文會議
        body = ["zh"] * rng.randint(3, 12)
        for _ in range(rng.randint(0, 4)):
            body.insert(rng.randint(0, len(body)), rng.choice(["zy", "zy", "ns_zh", "nsk_zh", "ns_short", "ns_zh1", "nz_en", "zh_en",
                                                               "nsn", "nsn_ty"]))
    else:         # 粵語／混合
        body = [rng.choice(["yue_c", "zy", "zh", "zh", "ns_zh", "ns_short", "nz_en"]) for _ in range(rng.randint(4, 14))]
    return body


def test_s2_random_zh_yue_stack_never_earlier_or_more_than_parts(m, monkeypatch):
    """SEED_Z、N_Z 場隨機中文／粵語會議，比四種組合 (⑫ 開關 × ⑪ 開關) 的 on_first_need：
    - 每場最多 1 次；
    - 疊在一起 (⑫＋⑪) 的第一次觸發片號 ≥ 只開 ⑫ (⑪ 只會拿掉觸發)、≤ 只開 ⑪ (⑫ 只會加觸發)；
    - 疊在一起時會觸發 ⇔ 只開 ⑪ 會觸發，或有 ⑫ 換標記的亂碼片 (換標記的片就是多出來的那一種)。"""
    rng = random.Random(SEED_Z)
    inf = 10 ** 6
    n_extra = n_less = 0
    for _ in range(N_Z):
        kinds = _rand_zh(rng)
        f = {k: _fires(m, monkeypatch, kinds, k[0], k[1])[0] for k in ((True, True), (True, False), (False, True))}
        assert all(len(v) <= 1 for v in f.values()), (kinds, f)
        first = {k: (v[0] if v else inf) for k, v in f.items()}
        assert first[(True, False)] <= first[(True, True)] <= first[(False, True)], (kinds, f)
        garble = any(k in ("ns_zh", "nsk_zh", "nsn", "nsn_ty") for k in kinds)
        assert bool(f[(True, True)]) == (bool(f[(False, True)]) or garble), (kinds, f)
        n_extra += bool(f[(True, True)]) and not f[(False, True)]
        n_less += bool(f[(True, False)]) and not f[(True, True)]
    assert n_extra > 0 and n_less > 0


# =====================================================================================================================
# S3 (請看 3)：⑫ × ⑦⑧ 最壞序列 (P252 提醒 ②)，疊上 ⑨ 換字與 ⑪
# =====================================================================================================================

def _garble_left(m, run):
    return sum(1 for s in run.segs if m.g._KANA_HANGUL_RE.search(s or ""))


def _run_jako(m, monkeypatch, kinds, jako, delay=13.0):
    with monkeypatch.context() as mp:
        mp.setattr(m.g, "NOSPEECH_AS_JAKO", jako)
        r = R._run_timed(m, mp, kinds, "post", delay)
        return _garble_left(m, r), list(r.fakes.whisper_calls), list(r.segs)


@pytest.mark.parametrize("F", FOREIGN)
@pytest.mark.parametrize("L", ["ko", "ja"])
def test_s3_worst_sequence_leaves_extra_garble(m, monkeypatch, F, L):
    """開頭 2 片 nospeech 假名底噪 (Whisper 回空字串) 佔掉 DEFER_MAX，後面 4 片標 L 的亂碼變成多記的；
    觸發片判外語，但補比對的 2 片 (底噪) 沒判外語 → 多記的 4 片不補，錄完 4 段亂碼留著。⑫ 關掉時 4 片全補全換。"""
    kinds = ["nsn", "nsn"] + [f"h_{L}_{F}"] * 4 + [f"t_{F}"] * 3 + ["zh"]
    on, calls_on, _ = _run_jako(m, monkeypatch, kinds, True)
    off, calls_off, _ = _run_jako(m, monkeypatch, kinds, False)
    # 12-24 候選 ⑮：多記的 4 片不補時改成只留音訊、錄完是外語會議才補比對 → ⑫ 開著也換掉 (原本 (6, 2)、calls_on [0, 1, 6, 7, 8, 9])
    assert (on, off) == (2, 2)          # 2 段底噪兩邊都留
    assert sorted(calls_on) == [0, 1, 2, 3, 4, 5, 6, 7, 8, 9]
    assert sorted(calls_off) == [2, 3, 4, 5, 6, 7, 8, 9]


def test_s3_one_noise_seat_already_blocks_extras(m, monkeypatch):
    """只有 1 片 nospeech 假名底噪：第 2 個名額是標 ko 的外語片 (判外語)，佔證要 2 片判外語 (EXTRA_BACKFILL_MIN_FOREIGN) → 還是不補多記的。
    ⑫ 關掉時前 2 片都判外語 → 補。也就是 1 片底噪在最前面就會讓多記的片不補 (少 1 片佐證)。"""
    kinds = ["nsn"] + ["h_ko_ms"] * 5 + ["t_ms"] * 3
    on, _, _ = _run_jako(m, monkeypatch, kinds, True)
    off, _, _ = _run_jako(m, monkeypatch, kinds, False)
    assert (on, off) == (1, 1)          # 12-24 候選 ⑮：不補的多記片錄完補 (原本 (5, 1))


def test_s3_q9_stack_noise_hallucination_and_extras(m, monkeypatch):
    """疊上 ⑨ 與 ⑪ 的 yue 片：
    - ⑫ 開著：2 片底噪佔名額，多記的 4 片 (2 片 ⑨ 短拉丁、2 片判外語) 不補 → 4 段亂碼；
      第 2 片底噪 (Whisper 寫短幻覺「Thank you.」) 換標記成 ja 後符合 short_latin_garbage (假名 5 字、拉丁字母 8 個) → 錄完補換成「Thank you.」。
    - ⑫ 關掉：記下的是 4 片日文亂碼，補比對 1 片判外語 (⑨ 那片判看不出來) → 佐證不到 2 片，多記的 2 片也不補 → 2 段亂碼；2 片底噪照留。
    亂碼段數 5 vs 4 (⑫ 多 1)；「Thank you.」是 ⑫ 才換進去的。"""
    kinds = ["nsn", "nsn_ty"] + ["q9_ja", "h_ja_es", "q9_ja", "h_ja_es"] + ["t_es"] * 3 + ["g_es_yg", "t_es"]
    on, _, segs_on = _run_jako(m, monkeypatch, kinds, True)
    off, _, segs_off = _run_jako(m, monkeypatch, kinds, False)
    # 12-24 候選 ⑮：不補的多記片錄完補 (⑨ 那片換成「Merci beaucoup.」) → 亂碼 (5, 4) 變 (1, 2)；「Thank you.」照舊是 ⑫ 才換進去的
    assert (on, off) == (1, 2)
    assert segs_on[1] == "Thank you." and "Thank you." not in segs_off
    assert segs_off[2] == "Merci beaucoup." and "Merci beaucoup." in segs_on


def test_s3_nospeech_noise_short_hallucination_replaced(m, monkeypatch):
    """⑫ × ⑨：外語會議成立後，nospeech 假名底噪 (5 字) 配 Whisper 短幻覺「Thank you.」→ 錄完補換成「Thank you.」；⑫ 關掉時留底噪原字。
    (Mac P238 低1 用 SHORT_LATIN_MIN_SV_CHARS 擋的是 3 字以內的底噪；nospeech 片 4 字以上照換。真的標 ja 的同樣片 ⑫ 之前就會換。)"""
    kinds = ["h_ko_ms"] * 2 + ["t_ms"] * 3 + ["nsn_ty"] + ["t_ms"]
    _, _, segs_on = _run_jako(m, monkeypatch, kinds, True)
    _, _, segs_off = _run_jako(m, monkeypatch, kinds, False)
    assert segs_on[5] == "Thank you." and segs_off[5] == "ネモズバリ"


def test_s3_one_noise_seat_can_block_foreign_mode(m, monkeypatch):
    """Mac 掃描抓到的最壞情形 (阿拉伯文短會議，只有 1 片觸發片)：第 2 片是 nospeech 假名底噪 (Whisper 寫「Thank you.」)，
    ⑫ 換標記後佔第 2 個 DEFER_MAX 名額 → 補比對判外語只有 1 片，多記的 4 片不補 (佐證要 2 片)、名額外的 2 片錄完才補 →
    票只有 2 張外語 (要 3 張)，外語模式整場沒成立：錄完不補換、不插回、名額外也不補，8 段亂碼留著。⑫ 關掉時外語模式成立、只剩 1 段。"""
    kinds = ["h_ja_ar", "nsn_ty", "h_ja_ar", "q9_ja", "q9_ja", "h_ja_ar", "h_ja_ar", "h_ja_ar", "t_ar"]
    res = {}
    for on in (True, False):
        with monkeypatch.context() as mp:
            mp.setattr(m.g, "NOSPEECH_AS_JAKO", on)
            r = R._run_timed(m, mp, kinds, "post", 13.0)
            res[on] = (_garble_left(m, r), bool(r.fm_end), [lg for _, lg in r.guard._memory._items])
    assert res[True] == (8, False, ["foreign", "foreign"])   # 底噪那片判看不出來，不記票
    assert res[False][:2] == (1, True)


def _rand_foreign(rng, p_noise):
    F = rng.choice(FOREIGN)
    L = rng.choice(["ja", "ko"])
    head = [("nsn" if rng.random() < 0.5 else "nsn_ty") if rng.random() < p_noise
            else rng.choice([f"h_{L}_{F}", f"h_{L}_{F}", f"q9_{L}", f"ns_{F}"]) for _ in range(rng.randint(0, 8))]
    body = [f"t_{F}"] * rng.randint(1, 4) + [rng.choice([f"t_{F}", f"g_{F}_yg", "short", f"q9_{L}", f"ns_{F}"])
                                              for _ in range(rng.randint(0, 5))]
    return head + body


def test_s3_random_worse_only_when_noise_takes_a_seat(m, monkeypatch):
    """隨機外語會議 (SEED_W、N_W 場、開頭每片 25% 是 nospeech 假名底噪)：⑫ 開著比關掉多留亂碼的場次，
    一定是前 DEFER_MAX 個記下的片裡有 ⑫ 換標記的底噪片 (只有這條路會讓多記的片不補)。"""
    # 12-24 候選 ⑮ (Mac P256 提醒 ①)：⑮ 開／關各跑一次，逐場斷言三個性質 (只比場次數太弱)：
    # (a) 同一個 ⑫ 設定下 ⑮ 開的亂碼段數 ≤ ⑮ 關；
    # (b) ⑫ 開比 ⑫ 關多留亂碼的場次，前 N 個記下的片裡一定有 ⑫ 換標記的底噪片 (⑮ 關 N＝DEFER_MAX＝原性質；⑮ 開 N＝EARLY_DEFER_MAX)；
    # (c) 錄完多叫的 Whisper ≤ OVERFLOW_MAX；錄音中的 Whisper 呼叫與 on_first_need 和 ⑮ 關逐次相同。
    # 「⑮ 開的變差場次是 ⑮ 關的子集」不成立 (P256)，不斷言。
    g = m.g
    rng = random.Random(SEED_W)
    worse = {False: 0, True: 0}
    better = 0
    for _ in range(N_W):
        kinds = _rand_foreign(rng, 0.25)
        res = {}
        for keep in (False, True):
            for jako in (True, False):
                with monkeypatch.context() as mp:
                    mp.setattr(g, "NOSPEECH_AS_JAKO", jako)
                    mp.setattr(g, "DROPPED_EXTRA_KEEP", keep)
                    r = R._run_timed(m, mp, kinds, "post", 13.0)
                res[keep, jako] = (_garble_left(m, r), r)
                assert r.n_after_backfill - r.n_live <= g.OVERFLOW_MAX, kinds                       # (c)
        for jako in (True, False):
            (g_on, r_on), (g_off, r_off) = res[True, jako], res[False, jako]
            assert g_on <= g_off, (kinds, jako)                                                     # (a)
            assert r_on.fakes.whisper_calls[:r_on.n_live] == r_off.fakes.whisper_calls[:r_off.n_live], kinds   # (c)
            assert r_on.fires == r_off.fires, kinds                                                 # (c)
        deferred = [k for k in kinds if R.X.get(k, T.KINDS.get(k, ("",)))[0] in ("<|ja|>", "<|ko|>", NS)
                    and g.guard_lang(R.X.get(k, T.KINDS.get(k))[0], R.X.get(k, T.KINDS.get(k))[1]) in g.EARLY_DEFER_LANGS]
        for keep in (False, True):
            g_j, g_n = res[keep, True][0], res[keep, False][0]
            if g_j > g_n:
                worse[keep] += 1
                lim = g.EARLY_DEFER_MAX if keep else g.DEFER_MAX
                assert any(k in ("nsn", "nsn_ty") for k in deferred[:lim]), (keep, kinds)        # (b)
            elif g_j < g_n and not keep:
                better += 1
    assert worse[False] > 0 and better > 0


# =====================================================================================================================
# S4 (請看 4)：開關全關的接線
# =====================================================================================================================

def _auto_sv_env(monkeypatch):
    """下一場是「語系自動＋SenseVoice＋SenseVoice 裝了、即時翻譯不是 Whisper」(⑩ 開著時會保溫的那種)。"""
    monkeypatch.setitem(sys.modules, "npu_share", types.SimpleNamespace(npu_models=lambda: {"live_translate_engine": "llm"}))
    monkeypatch.setitem(sys.modules, "asr_language", types.SimpleNamespace(
        load_asr_language=lambda: "auto", live_engine_for=lambda pref, lang: pref))
    monkeypatch.setitem(sys.modules, "voice_pipeline", types.SimpleNamespace(load_live_asr_preference=lambda: "sensevoice"))
    monkeypatch.setitem(sys.modules, "refine_transcript", types.SimpleNamespace(check_available=lambda: None))


def test_s4_warm_decision_equals_keeps_when_lazy_off(monkeypatch):
    """PI5_LANG_GUARD_LAZY_NPU=0：_next_meeting_warm_llm＝_next_meeting_keeps_llm (語系自動＋SenseVoice 也不保溫＝90d1718)；
    同樣的環境開著時保溫 (對照)。"""
    _auto_sv_env(monkeypatch)
    monkeypatch.setitem(sys.modules, "meeting_minutes", types.SimpleNamespace(LANG_GUARD_LAZY_NPU=True))
    monkeypatch.setattr(main_mod, "_next_meeting_keeps_llm", lambda: False)
    assert main_mod._next_meeting_warm_llm() is True
    fake_mm = types.SimpleNamespace(LANG_GUARD_LAZY_NPU=False)
    monkeypatch.setitem(sys.modules, "meeting_minutes", fake_mm)
    for keeps in (False, True):
        monkeypatch.setattr(main_mod, "_next_meeting_keeps_llm", lambda k=keeps: k)
        assert main_mod._next_meeting_warm_llm() is keeps


def test_s4_warm_decision_lazy_on_auto_sv(monkeypatch):
    """開著時：語系自動＋SenseVoice＋SenseVoice 裝了 → 保溫；Whisper 即時翻譯、固定語系、沒裝 SenseVoice → 不保溫。"""
    monkeypatch.setitem(sys.modules, "meeting_minutes", types.SimpleNamespace(LANG_GUARD_LAZY_NPU=True))
    monkeypatch.setattr(main_mod, "_next_meeting_keeps_llm", lambda: False)
    st = {"tr": "llm", "lang": "auto", "avail": None}
    monkeypatch.setitem(sys.modules, "npu_share", types.SimpleNamespace(npu_models=lambda: {"live_translate_engine": st["tr"]}))
    monkeypatch.setitem(sys.modules, "asr_language", types.SimpleNamespace(
        load_asr_language=lambda: st["lang"], live_engine_for=lambda pref, lang: "sensevoice" if pref == "sensevoice" else pref))
    monkeypatch.setitem(sys.modules, "voice_pipeline", types.SimpleNamespace(load_live_asr_preference=lambda: "sensevoice"))
    monkeypatch.setitem(sys.modules, "refine_transcript", types.SimpleNamespace(check_available=lambda: st["avail"]))
    got = []
    for tr, lang, avail in (("llm", "auto", None), ("whisper", "auto", None), ("llm", "zh", None), ("llm", "auto", "沒裝")):
        st.update(tr=tr, lang=lang, avail=avail)
        got.append(main_mod._next_meeting_warm_llm())
    assert got == [True, False, False, False]


@pytest.mark.parametrize("env,attr,want", [
    ("PI5_LANG_GUARD_ZH_YUE_SKIP", "ZH_YUE_SKIP", False),
    ("PI5_SV_OVERFLOW_MAX", "OVERFLOW_MAX", 0),
    ("PI5_SV_EARLY_DEFER_MAX", "EARLY_DEFER_MAX", 2),
    ("PI5_SV_NOSPEECH_AS_JAKO", "NOSPEECH_AS_JAKO", False),
], ids=["zh_yue", "overflow", "early", "jako"])
def test_s4_guard_switches_off_values(monkeypatch, env, attr, want):
    """各開關設成全關的值 (派題寫的那組) 時另載一份 sv_lang_guard 讀到的常數。"""
    val = {"PI5_SV_OVERFLOW_MAX": "0", "PI5_SV_EARLY_DEFER_MAX": "2"}.get(env, "0")
    monkeypatch.setenv(env, val)
    spec = importlib.util.spec_from_file_location("_sv_lang_guard_p253_off", str(T.CD / "sv_lang_guard.py"))
    g = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(g)
    assert getattr(g, attr) == want
    if attr == "NOSPEECH_AS_JAKO":
        assert g.guard_lang(NS, GARBLE_JA) == NS and g.guard_lang(NS, GARBLE_KO) == NS


def test_s4_lazy_off_env_value(monkeypatch):
    monkeypatch.setenv("PI5_LANG_GUARD_LAZY_NPU", "0")
    assert re.search(r'^LANG_GUARD_LAZY_NPU = os\.environ\.get\("PI5_LANG_GUARD_LAZY_NPU", "1"\)\.strip\(\)\.lower\(\) not in '
                     r'\("0", "false", "off", "no"\)$', _MM_SRC, re.M)


# =====================================================================================================================
# S5 (請看 5)：部署成對 — 只換一邊
# =====================================================================================================================

def _one_slice(m, monkeypatch, kind, guard, language="auto"):
    fakes = T._Fakes([kind])
    T._install(monkeypatch, fakes)
    R._kinds(monkeypatch)
    import numpy as np
    audio = np.zeros(16000, dtype=np.float32)
    return m.vp.speech_to_text_live(audio, "sensevoice", info_out={}, sv_out={}, lang_guard=guard, language=language)


@pytest.mark.parametrize("language", ["zh", "ja"])   # P253 低1 已修 (0086：import 搬進 if lang_guard is not None)，strict xfail 拿掉
def test_s5_new_vp_old_guard_fixed_language_still_transcribes(m, monkeypatch, language):
    """新 voice_pipeline＋舊 sv_lang_guard、語系固定 (lang_guard 是 None，用不到 guard_lang)：期望照出 SenseVoice 的字。
    現況每片 ImportError、整場即時稿空白 (只換一個檔時)。"""
    monkeypatch.delattr(m.g, "guard_lang")
    out = _one_slice(m, monkeypatch, "zh", None, language=language)
    assert out


def test_s5_fixed_language_guard_lang_not_needed_when_both_new(m, monkeypatch):
    """兩檔都新時語系固定照常 (對照組)。"""
    assert _one_slice(m, monkeypatch, "zh", None, language="zh")


def test_s5_new_main_old_llm_backend_backs_off_every_time(m, mm, monkeypatch, capsys):
    """新 main＋舊 llm_backend (prewarm_hailo 沒有 should_abort)：閒置保溫每次 TypeError，被迴圈的 except 接住、退避 600 s
    → 不會壞主程式，但輪流模式閒置保溫永遠不載 4B (只印「閒置保溫失敗: TypeError」)。"""
    sim = _ISim(spans={}, until=1300.0)
    npu_share = W51._install_state(monkeypatch, sim)
    lb = importlib.import_module("llm_backend")
    calls = []

    def old_prewarm(wait_ready_sec=30.0, timeout=120.0):
        calls.append(sim.t)
        return True
    monkeypatch.setattr(lb, "prewarm_hailo", old_prewarm)

    def main_sleep(s):
        if sim.t + s > sim.until:
            raise W51._Stop()
        sim.t += s
    monkeypatch.setattr(main_mod, "time", types.SimpleNamespace(sleep=main_sleep, monotonic=lambda: sim.t, time=lambda: sim.t))
    monkeypatch.setattr(main_mod, "_next_meeting_warm_llm", lambda: True)
    monkeypatch.setattr(main_mod, "_next_meeting_keeps_llm", lambda: False)
    monkeypatch.setattr(npu_share, "alt_llm_warm_needed", lambda want, busy: want and not busy)
    with pytest.raises(W51._Stop):
        main_mod._alt_llm_keep_warm_loop()
    assert calls == []          # TypeError 在呼叫前 (參數不合) 就丟出
    out = capsys.readouterr().out
    assert out.count("閒置保溫失敗: TypeError") == 3   # 60、660、1260 s：每次失敗退避 600 s


def test_s5_old_main_new_llm_backend_same_as_before():
    """舊 main＋新 llm_backend：should_abort 是選填、預設 None，舊的呼叫 (沒給) 等於 0079 之前 (P251 已測行為)。"""
    import llm_backend as lb
    sig = inspect.signature(lb.prewarm_hailo)
    assert sig.parameters["should_abort"].default is None
    assert list(sig.parameters)[:2] == ["wait_ready_sec", "timeout"]
