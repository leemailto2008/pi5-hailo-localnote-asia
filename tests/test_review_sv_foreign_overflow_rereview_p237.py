# -*- coding: utf-8 -*-
"""P237 (localnote@mac，2026-12-22)：複審 P236 低1／低2／R1 的修正 (PC 770fdf4＝Mac 6d1a9f0) 的重現測試，只報不修。

審查對象：6d1a9f0 (25ae59b＋PC 21 個 patch)；這次只看 0021 (git diff 9c100eb 6d1a9f0)：
  sv_lang_guard 的 _foreign_on_times／overflow_in_window、decide 記外語會議成立時間、voice_pipeline.backfill_overflow 先篩再補且每片接住例外、
  meeting_minutes 取消了就不補。
報告：mac_reports/P237-localnote-sv-foreign-overflow-rereview.md。這個檔只在有 ForeignLangGuard.overflow_in_window 的分支上跑 (沒有就整檔 skip)。

做法：
- 沿用 P236 harness (test_review_sv_foreign_overflow_p236：切片迴圈、錄完收尾、補換、外層 finally 都用 meeting_minutes.py 的原始碼；
  假 sv_worker／stt_worker、假時鐘)。只 import、不改。這個檔另寫 _run2：切片處理時間＝max(上一片處理完, 這片到達) (Whisper 有延遲時
  後面的片排隊)、假 Whisper 每次呼叫把假時鐘往後推 lat 秒、可以在錄完前把時鐘推到 end_at、可以模擬 meeting_minutes 切片迴圈的
  except Exception (這片不出字)。
- 三種 guard：post＝6d1a9f0；nowin＝overflow_in_window 設成 None (backfill 用 getattr 取，取不到就不篩＝9c100eb 的行為)；
  pre＝keep_overflow／take_overflow 設成 None (＝⑦ 86dd659，沒有名額外的片)。真的 9c100eb／86dd659 程式碼的對照在 archive 複本另跑 (報告)。
- 日文、韓文、英文輸入：請看 1～5 每一項都有 (報告附「請看 × 日／韓／英」對照表)；馬來文、德文當外語會議。
  日＝外語被標 ja；韓＝馬來文被標 ko；英＝英文會議被標 ko (Whisper 寫英文 → 判外語，換掉諺文是想要的)。
- 並行／取消 (請看 4)：asyncio.Event／threading.Event 控制順序，每個 wait 都有 timeout=5；不 sleep。時間一律是注入的假時鐘
  (monotonic 那組的數值以 time.monotonic() 取一次當起點、之後凍結，只靠位移撥鐘，不真的等；真的 monotonic 只驗先後)。
- 隨機：random.Random(固定種子)。SEED_EQ＝2371 (decide 新舊寫法逐步比對，每語 300 串×12 步)；
  SEED_MODEL＝2372 (開頭連續標 ja／ko 片數的模型，每組 2,000 場；片長 6 s 固定與 4～9.5 s 均勻兩種，Whisper 延遲 0／4 s)；
  SEED_FLOW＝2373 (每語 30 場，拿真的切片流程驗模型算的亂碼片數)。
- 會失敗的 (審查判定為問題的) 寫 strict xfail；不改 code_dispatcher/、hailo_whisper/、tools/e2e/，也不改 PC 的測試檔。
- 字元：檔案是 UTF-8。資料字串裡的日文、韓文、中文和全形標點直接寫；這個檔沒有全形空白 (U+3000)、零寬字元 (U+200B 等)，
  要用時一律寫 \\u 跳脫。註解與 xfail 理由字串有全形標點。
- 測試執行時不呼叫 git，不讀真的 live_asr.json、紀要、逐字稿；人名用「Encik Wang」這類假名。
未在 Windows／Pi 驗證；未用真實資料驗證 (只用自己造的切片文字、合成音訊)。
"""
import ast
import asyncio
import functools
import json
import random
import textwrap
import threading
import time
import types

import numpy as np
import pytest

import test_review_sv_early_p228 as T

if "def overflow_in_window(" not in T.GUARD_SRC:
    pytest.skip("這檔只審有名額外片時效 (ForeignLangGuard.overflow_in_window) 的分支", allow_module_level=True)

import test_review_sv_foreign_start_p232 as P  # noqa: E402
import test_review_sv_foreign_overflow_p236 as Q  # noqa: E402
from test_review_sv_early_p228 import m  # noqa: E402,F401  (module fixture)

WAIT = 5
L3 = Q.L3
STEP = Q.STEP
SEED_EQ, N_EQ = 2371, 300
SEED_MODEL, N_MODEL = 2372, 2000
SEED_FLOW, N_FLOW = 2373, 30
LAT = 4.0          # Pi 上 Whisper 比對一片約 3–5 s (PC 註解)，取 4 s
MS_FOREIGN = ("<|en|>", T.EN_JUNK, "Kita sambung dengan topik seterusnya sekarang.")   # 判外語
EN_OK = ("<|en|>", T.EN, T.EN)                                                         # 判支援
# 開頭連續標 ja／ko 片數的模型 (P236 的 p 假設；Mac 沒有真實資料)：日＝外語被標 ja、韓＝外語被標 ko、英＝英文會議被標 ko、馬來＝藍牙馬來文
P_GROUPS = {"ja": Q.P_GROUPS["ja_head"], "ko": Q.P_GROUPS["ko_head"], "en": Q.P_GROUPS["en_as_ko"], "ms": Q.P_GROUPS["ms_bt_ko"]}


def _trig(lang):
    return "o_trig_en" if lang == "en" else "o_trig_ms"


def _head(lang, n):
    return [f"o_h{i % 16}_{lang}" for i in range(n)]


# ---------------------------------------------------------------------------------------------------------------------
# harness：_run2 (P236 的 _run 加上處理延遲、假 Whisper 延遲、錄完前推時鐘、切片例外)
# ---------------------------------------------------------------------------------------------------------------------

class _Lat(T._Fakes):
    """假 Whisper 每次呼叫把假時鐘往後推 lat 秒 (now 由 _run2 接上)。boom＝{片號: 例外}：那片叫 Whisper 時丟出。"""

    def __init__(self, kinds, boom=None):
        super().__init__(kinds)
        self.now, self.lat, self.boom = [0.0], 0.0, dict(boom or {})

    def whisper(self, audio, language=None, **kw):
        k = int(audio[0])
        self.now[0] += self.lat
        if k in self.boom:
            self.whisper_calls.append(k)
            raise self.boom[k]
        return super().whisper(audio, language, **kw)


def _guard_class(m, monkeypatch, variant):
    if variant == "nowin":
        base = Q._guard_class(m, monkeypatch, "post")

        class NoWin(base):
            overflow_in_window = None
        return NoWin
    return Q._guard_class(m, monkeypatch, variant)


def _run2(m, monkeypatch, kinds, variant="post", times=None, fakes=None, lat=0.0, end=True, end_at=None,
          done=True, cancel=False, finish_early=False, to_thread=None, live_catch=False):
    vp = m.vp
    Q._kinds(monkeypatch)
    fakes = fakes or _Lat(kinds)
    now = [0.0]
    if isinstance(fakes, _Lat):
        fakes.now, fakes.lat = now, lat
    T._install(monkeypatch, fakes)
    guard = _guard_class(m, monkeypatch, variant)(clock=lambda: now[0])
    ns = P._real_ns(m, guard)
    _, code = P._slice_block()
    slices, outs, errs, proc_t = [], [], [], []
    for i, _k in enumerate(kinds):
        arr = times[i] if times is not None else i * STEP
        now[0] = max(now[0], arr)
        proc_t.append(now[0])
        audio = np.zeros(16000, dtype=np.float32)
        audio[0] = i
        live_rec = {"s": int(arr * 16000), "n": 16000, "src": "other"}
        slices.append(live_rec)
        sv_res, stt_info = {}, {}
        try:
            seg_text = vp.speech_to_text_live(audio, "sensevoice", info_out=stt_info, sv_out=sv_res, lang_guard=guard)
        except Exception as e:   # meeting_minutes.py 切片迴圈的 except Exception as c_err：這片不出字
            if not live_catch:
                raise
            errs.append((i, e))
            outs.append(sv_res)
            continue
        outs.append(sv_res)
        ns.update(seg_text=seg_text, sv_res=sv_res, stt_info=stt_info, live_rec=live_rec)
        exec(code, ns)
    guard.tail_only = True
    run = Q._Run(ns=ns, guard=guard, slices=slices, outs=outs, fakes=fakes, now=now, kinds=kinds, errs=errs, proc_t=proc_t,
                 n_live=len(fakes.whisper_calls), live_segs=list(ns["live_segments"]),
                 kept=[i for i, o in enumerate(outs) if o.get("overflow_kept")],
                 kept_t=[it["t"] for it in guard._overflow] if guard._overflow is not None else [],
                 on_times=list(getattr(guard, "_foreign_on_times", [])))
    if end_at is not None:
        now[0] = max(now[0], end_at)
    if finish_early:
        ev = threading.Event()
        ev.set()
        ns["self"]._finish_early_event = ev
    if end:
        Q._end(m, run, done=done, cancel=cancel, to_thread=to_thread)
    return run


def _junk_idx(run):
    return [i for i, s in enumerate(run.segs) if Q._is_junk(s)]


def _foreign(g, guard, at=None):
    return guard.decide(*MS_FOREIGN, at)


def _ok(g, guard, at=None):
    return guard.decide(*EN_OK, at)


# =====================================================================================================================
# 請看 1：decide() 多兩次 foreign_mode()；成立時間記「現在」不是那片的 at
# =====================================================================================================================

def _old_decide(g):
    """9c100eb 的 decide (沒有 was／now_fm／_foreign_on_times)。"""
    def decide(self, sv_lang, sv_text, whisper_text, at=None):
        verdict = g.whisper_verdict(sv_lang, sv_text, whisper_text)
        self._memory.add(verdict, at)
        return "whisper" if verdict == "foreign" and self.foreign_mode() else None
    return decide


@pytest.mark.parametrize("lang", L3)
def test_p1_decide_same_votes_and_returns_as_before(m, lang):
    """SEED_EQ＋語別、每語 N_EQ 串×12 步：新 decide 和 9c100eb 的寫法逐步比對回傳值、票 (_memory._items)、foreign_mode；
    dominant() 連叫 3 次票不變 (沒有副作用)。時間隨機往前 0～150 s，at 隨機 (沒給／過去 0～400 s，含超過遺忘窗的)。"""
    g = m.g
    pool = [MS_FOREIGN, EN_OK, Q.HEAD_SV[lang] + (Q.HEAD_W[lang][0],), Q.REAL[lang] + ((T.JA, T.KO, T.EN)[L3.index(lang)],),
            Q.REAL[lang] + (Q.TR_EN,), ("<|en|>", T.EN, ""), ("<|yue|>", "我哋今日開會", "我們今天開會"), ("<|en|>", T.DE_SV, T.DE_WH)]
    rng = random.Random(SEED_EQ + L3.index(lang))
    old_cls = type("Old", (g.ForeignLangGuard,), {"decide": _old_decide(g)})
    n_on = 0
    for _ in range(N_EQ):
        now = [0.0]
        new, old = g.ForeignLangGuard(clock=lambda: now[0]), old_cls(clock=lambda: now[0])
        for _s in range(12):
            now[0] += rng.uniform(0, 150)
            at = None if rng.random() < 0.6 else now[0] - rng.uniform(0, 400)
            args = rng.choice(pool)
            r_new, r_old = new.decide(*args, at), old.decide(*args, at)
            assert r_new == r_old and new._memory._items == old._memory._items
            assert new.foreign_mode() == old.foreign_mode()
            before = list(new._memory._items)
            for _k in range(3):
                new._memory.dominant()
                new.foreign_mode()
            assert new._memory._items == before
        n_on += len(new._foreign_on_times)
    assert n_on > 0


@pytest.mark.parametrize("lang", L3)
def test_p1_on_time_is_clock_after_backfill_not_vote_at(m, monkeypatch, lang):
    """v36 情境 (開頭 7 片標 ja／ko，第 8 片觸發)：外語模式在補比對第 3 片記下的片時成立 (那票 at＝第 3 片 12 s)，
    記的成立時間是 clock() (觸發片處理時 42 s)，不是 12 s。名額外那片 t＝36 s ≤ 42 s → 在時效內、錄完補。
    如果記成那票的 at (12 s)，會比 t 早 → 判時效外、第 7 片又留亂碼 (突變 M3 會被這條殺)。"""
    run = _run2(m, monkeypatch, Q._foreign_kinds(lang), end=False)
    assert run.kept == [6] and run.kept_t == [6 * STEP]
    assert run.on_times == [7 * STEP]
    assert 2 * STEP < run.kept_t[0] <= run.on_times[0] <= run.kept_t[0] + m.g.EARLY_DEFER_TTL
    Q._end(m, run)
    assert _junk_idx(run) == [] and run.fakes.whisper_calls[run.n_live:] == [6]


@pytest.mark.parametrize("lang", L3)
def test_p1_whisper_latency_does_not_shrink_window(m, monkeypatch, lang):
    """P237 R1 (PC 12-22 修)：原本成立時間是 decide 時的 clock()，含觸發片和前面補比對的 Whisper 時間 (Whisper 每片 4 s 時記成 136 s，
    第 7、8 片 100／94 s > 90 → 留亂碼)。現在同一次觸發中成立記觸發片叫 Whisper 之前的時間 (take_pending(now) 的 t_trig，和 ⑦ 多記片
    的 TTL 同一個基準)：開頭 20 片標 ja／ko、片長 6 s，第 7 片到觸發片 84 s (≤ 90)，延遲 4 s 和 0 s 一樣兩片都補。"""
    kinds = _head(lang, 20) + [_trig(lang)] + ["o_ms"] * 3
    slow = _run2(m, monkeypatch, kinds, lat=LAT)
    fast = _run2(m, monkeypatch, kinds, lat=0.0)
    t7 = 6 * STEP
    assert slow.kept_t[0] == fast.kept_t[0] == t7 and 20 * STEP - t7 <= m.g.EARLY_DEFER_TTL
    assert fast.on_times == slow.on_times == [20 * STEP]
    assert [i for i in _junk_idx(slow) if 6 <= i < 10] == [] and [i for i in _junk_idx(fast) if 6 <= i < 10] == []


# =====================================================================================================================
# 請看 2：foreign_mode 變 True 的路徑、時鐘、時效邊界、遺忘再成立、開頭很慢才成立
# =====================================================================================================================

def test_p2_true_paths_static():
    """foreign_mode()＝_memory.dominant()=="foreign"。票只在 LanguageMemory.add 改 (sv_lang_guard 只有 decide 呼叫 add)；
    dominant 只看 now－t ≤ forget_sec 的票 → 另一條變 True 的路是「時間過去、舊的支援票過遺忘窗」，不經過 decide。
    _memory 只在 __init__ 建一次、沒有重設；_items 在 sv_lang_guard 只有 _memory_full_ok 讀。"""
    g_src = T.GUARD_SRC
    assert g_src.count("self._memory.add(") == 1 and g_src.count("self._memory = ") == 1
    assert "_memory._items =" not in g_src and "_memory._items.clear" not in g_src
    eng = (T.ROOT / "hailo_whisper" / "engine.py").read_text(encoding="utf-8")
    lm = eng[eng.index("class LanguageMemory"):eng.index("WHISPER_VAD = ")]
    assert lm.count("self._items = ") == 2 and lm.count("self._items: List[tuple] = []") == 1   # add 的修剪、加票；__init__
    dom = lm[lm.index("    def dominant("):lm.index("    def seen(")]
    assert "now - t <= self.forget_sec" in dom and "self._items =" not in dom
    fm_calls = [ln for ln in g_src.splitlines() if "_foreign_on_times" in ln]
    assert len(fm_calls) == 3   # __init__、overflow_in_window、decide 的 append


@pytest.mark.parametrize("lang", L3)
def test_p2_aging_transition_happens_without_record(m, lang):
    """會過 (記錄現況)：開頭 3 片支援票 (0／6／12 s)，名額外的片 220 s 留下，226 s 補比對 2 片＋觸發片 3 張外語票 → 3／6 不到六成。
    300 s 後 0 s 那張支援票過遺忘窗 → 3／5＝六成 → foreign_mode 變 True，但沒經過 decide 的 False→True，_foreign_on_times 是空的；
    之後的 decide 開頭 was 已經是 True，也不記。"""
    g = m.g
    now = [0.0]
    guard = g.ForeignLangGuard(clock=lambda: now[0])
    for t in (0.0, 6.0, 12.0):
        now[0] = t
        _ok(g, guard)
    guard._deferred_total = g.EARLY_DEFER_MAX
    now[0] = 220.0
    assert guard.keep_overflow(np.zeros(4), Q.HEAD_SV[lang][0], "x", {})
    now[0] = 226.0
    for at in (18.0, 24.0, None):
        _foreign(g, guard, at)
    assert not guard.foreign_mode()
    now[0] = 300.5
    assert guard.foreign_mode() and guard._foreign_on_times == []
    now[0] = 302.0
    _foreign(g, guard)
    assert guard.foreign_mode() and guard._foreign_on_times == []
    assert not guard.overflow_in_window(guard._overflow[0])


@pytest.mark.parametrize("lang", L3)
@pytest.mark.xfail(strict=True, reason="P237 提醒 R1：舊的支援票過遺忘窗讓 foreign_mode 由 False 變 True 時沒記成立時間 "
                                       "(只在 decide 裡比 add 前後)；_foreign_on_times 的註解寫「foreign_mode 由 False 變 True 的時間」")
def test_p2_aging_transition_should_be_recorded(m, lang):
    g = m.g
    now = [0.0]
    guard = g.ForeignLangGuard(clock=lambda: now[0])
    for t in (0.0, 6.0, 12.0):
        now[0] = t
        _ok(g, guard)
    guard._deferred_total = g.EARLY_DEFER_MAX
    now[0] = 220.0
    guard.keep_overflow(np.zeros(4), Q.HEAD_SV[lang][0], "x", {})
    now[0] = 226.0
    for at in (18.0, 24.0, None):
        _foreign(g, guard, at)
    now[0] = 302.0
    _foreign(g, guard)
    assert guard.foreign_mode()
    assert guard.overflow_in_window(guard._overflow[0]), "300 s 時成立，在 220＋90 s 內"


@pytest.mark.parametrize("lang", L3)
def test_p2_aging_transition_flow_equals_p7(m, monkeypatch, lang):
    """類似情境走真的切片流程：3 片英文 (前 2 片先記下、第 3 片補比對 → 0／6／12 s 三張支援票；記片名額用掉 2)、4 片標 ja／ko
    (記下，名額滿；都是多記的片，觸發時過 TTL 丟掉)、中文到 212 s、名額外 1 片 (220 s)、觸發片 (226 s)、2 片馬來文 (232／238 s) → 3 張外語票
    對 3 張支援票、不到六成；中文到 294 s，錄完時 (301 s) 0 s 那張支援票過遺忘窗 → 外語會議。6d1a9f0：名額外那片沒記到成立時間 → 不補、留亂碼 (＝⑦)；
    不篩 (＝9c100eb)：補。日／韓／英都一樣。"""
    head = ["o_real_en"] * 3 + _head(lang, 4)
    times = [i * STEP for i in range(7)]
    zh1 = [44.0 + 8.0 * k for k in range(22)]          # 44～212 s
    kinds = head + ["zh"] * len(zh1) + [f"o_h6_{lang}", _trig(lang), "o_ms", "o_ms"] + ["zh"] * 7
    times += zh1 + [220.0, 226.0, 232.0, 238.0] + [246.0 + 8.0 * k for k in range(7)]   # 246～294 s
    res = {v: _run2(m, monkeypatch, kinds, variant=v, times=times, end_at=301.0) for v in ("post", "nowin", "pre")}
    i_over = 7 + len(zh1)
    post = res["post"]
    assert post.kept == [i_over] and post.on_times == [] and post.fm_end
    assert i_over in _junk_idx(post) and i_over in _junk_idx(res["pre"]) and i_over not in _junk_idx(res["nowin"])
    assert res["nowin"].fakes.whisper_calls[res["nowin"].n_live:] == [i_over] and post.fakes.whisper_calls[post.n_live:] == []


@pytest.mark.parametrize("lang", L3)
def test_p2_same_clock_fake_and_monotonic(m, lang):
    """keep_overflow 的 t、decide 記的成立時間、take_pending 的 now 都是 self._memory.clock()：假時鐘差多少就是多少；
    預設 (沒給 clock) 是 time.monotonic，留下後才成立 → on ≥ t、在時效內。"""
    g = m.g
    now = [1000.0]
    guard = g.ForeignLangGuard(clock=lambda: now[0])
    guard._deferred_total = g.EARLY_DEFER_MAX
    assert guard.keep_overflow(np.zeros(4), Q.HEAD_SV[lang][0], "x", {})
    now[0] = 1037.25
    for _ in range(3):
        _foreign(g, guard)
    assert guard._overflow[0]["t"] == 1000.0 and guard._foreign_on_times == [1037.25] and guard.now() == 1037.25
    real = g.ForeignLangGuard()
    assert real._memory.clock is time.monotonic
    real._deferred_total = g.EARLY_DEFER_MAX
    assert real.keep_overflow(np.zeros(4), Q.HEAD_SV[lang][0], "x", {})
    for _ in range(3):
        _foreign(g, real)
    assert len(real._foreign_on_times) == 1 and real._overflow[0]["t"] <= real._foreign_on_times[0]
    assert real.overflow_in_window(real._overflow[0])


def _mono_clock():
    """數值像真的 monotonic (起點是 time.monotonic() 取一次，不是整數)，但凍結住、只靠位移撥：在負載下也不會走 (P237 負載重跑第一版
    用會走的 monotonic，邊界 90 s 前 10 ms 在 load 18 時 1／20 次超過)。"""
    off = [0.0]
    base = time.monotonic()
    return off, (lambda: base + off[0])


def _fake_clock():
    now = [10_000.0]
    return now, (lambda: now[0])


def _set(clock_kind, ref, value):
    """把時鐘撥到 value (假時鐘直接設；monotonic 那組是 起點＋value－10,000，數值有小數、浮點加減會有 ulp 的誤差)。"""
    if clock_kind == "fake":
        ref[0] = value
    else:
        ref[0] = value - 10_000.0


def _mk_guard(g, clock_kind):
    ref, clk = (_fake_clock() if clock_kind == "fake" else _mono_clock())
    guard = g.ForeignLangGuard(clock=clk)
    guard._deferred_total = g.EARLY_DEFER_MAX
    return guard, ref


@pytest.mark.parametrize("lang", L3)
@pytest.mark.parametrize("clock_kind", ["fake", "mono"])
def test_p2_window_boundaries(m, lang, clock_kind):
    """邊界：on＝t、on＝t＋90 都補；on＝t＋90.5 不補；外語會議中 keep 拒收 (所以 on 在 t 前面只會來自更早一次、已遺忘的成立)。"""
    g = m.g
    lg = Q.HEAD_SV[lang][0]
    ttl = g.EARLY_DEFER_TTL
    edge = ttl if clock_kind == "fake" else ttl - 1e-6   # monotonic 那組的數值有小數，t＋90 和 on 的浮點捨入可能差 1 ulp，邊界取 90 s 前 1 µs
    for delta, want in ((0.0, True), (edge, True), (ttl + 0.5, False)):
        guard, ref = _mk_guard(g, clock_kind)
        _set(clock_kind, ref, 20_000.0)
        assert guard.keep_overflow(np.zeros(4), lg, "x", {})
        t = guard._overflow[0]["t"]
        _set(clock_kind, ref, 20_000.0 + delta)   # 撥鐘用 value (monotonic 那組的 t 是 起點＋10,000)
        for _ in range(3):
            _foreign(g, guard)
        on = guard._foreign_on_times
        assert len(on) == 1
        if clock_kind == "fake":
            assert on[0] - t == delta
        assert guard.overflow_in_window(guard._overflow[0]) is want, (delta, on[0] - t)
    guard, ref = _mk_guard(g, clock_kind)
    _set(clock_kind, ref, 20_000.0)
    for _ in range(3):
        _foreign(g, guard)
    assert guard.foreign_mode() and not guard.keep_overflow(np.zeros(4), lg, "x", {}) and guard._overflow == []
    assert not guard.overflow_in_window({"t": None}) and not guard.overflow_in_window({})


@pytest.mark.parametrize("lang", L3)
@pytest.mark.parametrize("clock_kind", ["fake", "mono"])
def test_p2_forget_then_reestablish(m, lang, clock_kind):
    """T1＝10,100 s 成立 (之前 10,060 s 留的片 A 在時效內)；外語會議中 keep 拒收；票過遺忘窗 (10,401 s) 外語模式掉了，
    10,410 s 留片 B；再成立 T2：10,470 s (B＋60) → B 補；10,520 s (B＋110) → B 不補。A 兩種都補 (T1 在 A＋40)。"""
    g = m.g
    lg = Q.HEAD_SV[lang][0]
    for t2, want_b in ((10_470.0, True), (10_520.0, False)):
        guard, ref = _mk_guard(g, clock_kind)
        _set(clock_kind, ref, 10_060.0)
        assert guard.keep_overflow(np.zeros(4), lg, "A", {})
        _set(clock_kind, ref, 10_100.0)
        for _ in range(3):
            _foreign(g, guard)
        assert guard.foreign_mode() and not guard.keep_overflow(np.zeros(4), lg, "x", {})
        _set(clock_kind, ref, 10_401.0)
        assert not guard.foreign_mode()
        _set(clock_kind, ref, 10_410.0)
        assert guard.keep_overflow(np.zeros(4), lg, "B", {})
        _set(clock_kind, ref, t2)
        for _ in range(3):
            _foreign(g, guard)
        a, b = guard._overflow
        assert len(guard._foreign_on_times) == 2
        assert guard.overflow_in_window(a) and guard.overflow_in_window(b) is want_b


@pytest.mark.parametrize("lang", L3)
@pytest.mark.parametrize("n", [15, 18, 20, 21, 22, 24])
def test_p2_slow_start_flow(m, monkeypatch, lang, n):
    """開頭 n 片標 ja／ko (片長 6 s、Whisper 不計延遲)，接觸發片：名額外第 k 片 (k＝6～9，0 起算) 在觸發片時間－t ≤ 90 才補
    (和 ⑦ 多記片 TTL 同一個邊界)。⑦ 多記的片 (2～5) 也照 TTL 丟。漏掉 (第 10 片以後) 照舊。nowin (＝9c100eb) 名額外的片都補。"""
    g = m.g
    kinds = _head(lang, n) + [_trig(lang)] + ["o_ms"] * 3
    post, nowin = (_run2(m, monkeypatch, kinds, variant=v) for v in ("post", "nowin"))
    t_trig = n * STEP
    extra_drop = [j for j in range(2, 6) if t_trig - j * STEP > g.EARLY_DEFER_TTL]
    over_drop = [k for k in range(6, 10) if t_trig - k * STEP > g.EARLY_DEFER_TTL]
    leak = list(range(10, n))
    assert _junk_idx(post) == extra_drop + over_drop + leak
    assert _junk_idx(nowin) == extra_drop + leak
    assert post.fakes.whisper_calls[post.n_live:] == [k for k in range(6, 10) if k not in over_drop]


def _model(n, arr, lat, post=3, ttl=90.0, forget=300.0, early=6, over=4):
    """真的切片流程的簡化模型 (只用在全部都判外語的開頭)：回傳 (⑦ 多記片照 TTL 丟的片數, 名額外時效外的片數, 漏掉的片數, 成立時間)。
    arr：每片到達 (可處理) 的時間。處理時間＝max(上一片處理完, 到達)；每次 Whisper 把時鐘往後推 lat。"""
    c = 0.0
    t_slice = []
    for i in range(n):
        c = max(c, arr[i])
        t_slice.append(c)
    votes = []
    on = [None]

    def vote(at, now, trig):
        was = sum(1 for t in votes if now - t <= forget) >= 3
        votes[:] = [t for t in votes if now - t <= forget]
        t_v = now if at is None else at
        if now - t_v <= forget:
            votes.append(t_v)
        fm = sum(1 for t in votes if now - t <= forget) >= 3
        if fm and not was and on[0] is None:
            on[0] = trig   # PC 12-22 P237 R1 修正：同一次觸發中成立記觸發片叫 Whisper 之前的時間 (原本 now，含 Whisper 延遲)
    deferred = t_slice[:early]
    overflow = t_slice[early:early + over]
    leak = max(0, n - early - over)
    c = max(c, arr[n])
    t_trig = c
    c += lat
    keep = [j for j, t in enumerate(deferred) if j < 2 or t_trig - t <= ttl]
    for j in keep:
        c += lat
        vote(deferred[j], c, t_trig)
    vote(None, c, t_trig)
    for k in range(post):
        c = max(c, arr[n + 1 + k])
        t_k = c
        c += lat
        vote(None, c, t_k)
    extra_drop = len(deferred) - len(keep)
    out = sum(1 for t in overflow if on[0] is None or not (t <= on[0] <= t + ttl))
    return extra_drop, out, leak, on[0]


def _arrivals(rng, n_total, fixed):
    if fixed:
        return [i * STEP for i in range(n_total)]
    a, t = [], 0.0
    for _ in range(n_total):
        a.append(round(t, 3))
        t += rng.uniform(4.0, 9.5)
    return a


def test_p2_random_window_model(m, capsys):
    """SEED_MODEL、每組 N_MODEL 場：開頭連續標 ja／ko 片數 (幾何分布，上限 40) × 片長 (6 s 固定／4～9.5 s 均勻) × Whisper 延遲 (0／4 s)。
    數「名額外的片被時效擋掉」(6d1a9f0 比 9c100eb 多留亂碼) 的場次與片數，印出來給報告。"""
    g = m.g
    rows = {}
    for gi, (name, p) in enumerate(P_GROUPS.items()):
        for fixed in (True, False):
            for lat in (0.0, LAT):
                rng = random.Random(SEED_MODEL + 10 * gi)
                meet_out = slices_out = meet_kept = meet_any_lat = meet_out_no_leak = leak_in_out = 0
                for _ in range(N_MODEL):
                    n = Q._run_len(rng, p)
                    arr = _arrivals(rng, n + 4, fixed)
                    if n <= g.EARLY_DEFER_MAX:
                        continue
                    meet_kept += 1
                    _e, out, lk, _on = _model(n, arr, lat)
                    meet_out += out > 0
                    slices_out += out
                    meet_out_no_leak += out > 0 and lk == 0
                    leak_in_out += lk if out > 0 else 0
                    if lat:
                        _e0, out0, _l0, _on0 = _model(n, arr, 0.0)
                        meet_any_lat += out > out0
                rows[f"{name}|{'6s' if fixed else '4-9.5s'}|lat{int(lat)}"] = {
                    "p": p, "meet_with_overflow": meet_kept, "meet_window_drop": meet_out, "slices_window_drop": slices_out,
                    "meet_extra_drop_by_latency": meet_any_lat, "meet_window_drop_without_leak": meet_out_no_leak,
                    "leak_slices_in_window_drop_meets": leak_in_out}
    with capsys.disabled():
        print("\n[P237 window model] " + json.dumps(rows, ensure_ascii=False))
    for name in P_GROUPS:
        for d in ("6s", "4-9.5s"):
            r0, r4 = rows[f"{name}|{d}|lat0"], rows[f"{name}|{d}|lat4"]
            assert r0["meet_with_overflow"] == r4["meet_with_overflow"]
            assert r0["meet_window_drop"] <= r4["meet_window_drop"] <= r4["meet_with_overflow"]
            assert r0["meet_window_drop_without_leak"] == r4["meet_window_drop_without_leak"] == 0   # 被時效擋的場次都已經在漏片
    assert rows["en|6s|lat0"]["meet_window_drop"] == 0      # p=0.3：開頭超過 21 片標 ko 的場次幾乎沒有


# PC 實測 (派題檔「PC 補充」，.228 藍牙 SV＋auto 11 場；Mac 沒有原始資料，只抄數字)：外語會議成立前標日／韓的片數。
# v40：馬來 6／6、法 2／2、西 2／2、阿 1／1；v36／v37／v39 馬來文 3 場名額外最多 1 片 (P236 照 PC 當時說的 6、7、7 片)。
PC_MEASURED = {"ms": [6, 6, 6, 7, 7], "fr": [2, 2], "es": [2, 2], "ar": [1, 1]}


def test_p2_model_vs_pc_measured(m, capsys):
    """模型 (幾何分布) 和 PC 實測並列：馬來文 5 場的最大概似 p 和 P236 的 0.87 幾乎一樣 (6.4／7.4＝0.865)，
    差在分布形狀：幾何分布尾巴長，p＝0.87 時開頭 ≥ 8 片 (名額外 ≥ 2 片) 的機率 0.33、≥ 11 片 (漏片) 0.22，
    實測 5 場都是 0；5 場全部 ≤ 7 片的機率在模型下約 0.14 (樣本少，不能說模型錯，只能說實測比模型集中)。
    實測裡名額外的片最多 1 片、緊接觸發片 → 被時效擋的場次推算是 0 (名額外那片到成立相隔約 1 片＋幾次 Whisper，遠小於 90 s)。"""
    g = m.g
    ms = PC_MEASURED["ms"]
    mean = sum(ms) / len(ms)
    p_mle = mean / (1 + mean)
    p = P_GROUPS["ms"]
    rows = {"p_P236": p, "p_mle_ms": round(p_mle, 3),
            "model_P(n>=7)": round(p ** 7, 3), "measured_ms_n>=7": f"{sum(n >= 7 for n in ms)}/{len(ms)}",
            "model_P(n>=8)": round(p ** 8, 3), "measured_ms_n>=8": f"{sum(n >= 8 for n in ms)}/{len(ms)}",
            "model_P(n>=11)": round(p ** 11, 3), "measured_ms_n>=11": f"{sum(n >= 11 for n in ms)}/{len(ms)}",
            "model_P(all5<=7)": round((1 - p ** 8) ** len(ms), 3),
            "measured_overflow_max": max(max(0, n - g.EARLY_DEFER_MAX) for v in PC_MEASURED.values() for n in v)}
    with capsys.disabled():
        print("\n[P237 model vs PC] " + json.dumps(rows, ensure_ascii=False))
    assert abs(p_mle - p) < 0.01 and rows["measured_overflow_max"] == 1
    assert rows["model_P(all5<=7)"] < 0.2
    # 實測的開頭長度代進同一個模型 (片長 6 s、延遲 0／4 s)：名額外的片都不會被時效擋
    for n in (n for v in PC_MEASURED.values() for n in v):
        for lat in (0.0, LAT):
            arr = _arrivals(None, n + 4, fixed=True)
            e, out, lk, _on = _model(n, arr, lat)
            assert out == 0 and lk == 0 and e == 0


@pytest.mark.parametrize("lang", L3)
def test_p2_flow_matches_model(m, monkeypatch, lang):
    """SEED_FLOW＋語別、每語 N_FLOW 場：開頭 n 片標 ja／ko (n 照馬來文藍牙 p＝0.87 抽、上限 26)、片長 4～9.5 s 均勻、
    Whisper 延遲 0／4 s 輪流：真的切片流程錄完留亂碼的片數＝模型算的 (⑦ TTL 丟＋時效外＋漏掉)；nowin 少掉「時效外」那項。"""
    g = m.g
    rng = random.Random(SEED_FLOW + L3.index(lang))
    n_out = 0
    for case in range(N_FLOW):
        n = min(26, Q._run_len(rng, P_GROUPS["ms"]))
        arr = _arrivals(rng, n + 4, fixed=False)
        lat = LAT if case % 2 else 0.0
        kinds = _head(lang, n) + [_trig(lang)] + ["o_ms"] * 3
        e, out, lk, on = _model(n, arr, lat)
        post = _run2(m, monkeypatch, kinds, times=arr, lat=lat)
        assert len(_junk_idx(post)) == e + out + lk, (case, n, lat, post.on_times, on)
        if n > g.EARLY_DEFER_MAX:
            assert post.on_times[:1] == [on]
        if case < 10:
            nowin = _run2(m, monkeypatch, kinds, variant="nowin", times=arr, lat=lat)
            assert len(_junk_idx(nowin)) == e + lk
        n_out += out
    assert n_out > 0   # 這組種子裡有被時效擋掉的場次 (流程和模型都算到)


# =====================================================================================================================
# 請看 3：低1 的 except Exception 範圍；錄音中同樣的例外
# =====================================================================================================================

@pytest.mark.parametrize("lang", L3)
@pytest.mark.parametrize("exc", [OSError(12, "Cannot allocate memory"), AssertionError("mock 的檢查"), KeyError("text"),
                                 TypeError("whisper_probe_npu() 參數錯")], ids=["oserror", "assert", "keyerror", "typeerror"])
def test_p3_backfill_swallows_any_exception(m, monkeypatch, capsys, lang, exc):
    """6d1a9f0：錄完補比對每片的 except Exception 連 AssertionError／KeyError／TypeError 也吞掉，只印一行 → 收尾照常 (存檔 1 次)，
    那片留亂碼。測試用的假 worker 在這裡丟 AssertionError 不會讓測試失敗 (只看得到 print)。下一片照補。
    PC 12-22 P237 R4：改在 whisper_probe_npu 接住 (_log.exception 留 traceback)，印的字改成「Hailo Whisper 呼叫失敗」。"""
    kinds = Q._foreign_kinds(lang, n_head=8)
    fakes = _Lat(kinds, boom={6: exc})
    run = _run2(m, monkeypatch, kinds, fakes=fakes)
    assert len(run.saved) == 1 and run.fakes.whisper_calls[run.n_live:] == [6, 7]
    assert _junk_idx(run) == [6]
    out = capsys.readouterr().out
    assert f"外語比對：Hailo Whisper 呼叫失敗，這片照用 SenseVoice：{exc!r}" in out


def test_p3_backfill_swallows_bad_item(m, monkeypatch):
    """程式錯誤 (留的片少了 audio：item["audio"] 在 try 裡面) 也被吞掉，回傳 0、不丟例外。"""
    g, vp = m.g, m.vp
    T._install(monkeypatch, T._Fakes(["o_ms"]))
    printed = []
    monkeypatch.setattr(vp, "print", lambda *a, **k: printed.append(" ".join(map(str, a))), raising=False)
    guard = g.ForeignLangGuard(clock=lambda: 50.0)
    for _ in range(3):
        _foreign(g, guard)
    guard._overflow.append({"lang": "<|ko|>", "text": "본", "sv_out": {}, "t": 40.0})
    assert vp.backfill_overflow(guard) == 0
    assert any("KeyError('audio')" in p for p in printed)


@pytest.mark.parametrize("lang", L3)
def test_p3_live_trigger_probe_oserror_keeps_slice(m, monkeypatch, lang):
    """錄音中：觸發片叫 Whisper 丟 OSError。6d1a9f0：whisper_probe_npu 只接 RuntimeError → 往外丟 → 這片連 SenseVoice 的字都不出。
    PC 12-22 P237 R4：whisper_probe_npu 接住 Exception 回 None → 和 RuntimeError (Whisper 不能用) 一樣照出 SenseVoice 的字。"""
    kinds = _head(lang, 6) + [_trig(lang), _trig(lang)] + ["o_ms"] * 2
    run = _run2(m, monkeypatch, kinds, fakes=_Lat(kinds, boom={6: OSError(24, "Too many open files")}), live_catch=True)
    assert run.errs == [] and len(run.live_segs) == len(kinds)
    fail = _run2(m, monkeypatch, kinds, fakes=_Lat(kinds, boom={6: RuntimeError("NPU busy")}), live_catch=True)
    assert fail.errs == [] and len(fail.live_segs) == len(kinds)
    # 觸發片判不出 (Whisper 失敗)：照 ⑦ 丟多記的第 3～6 片、補前 2 片 (和 RuntimeError 一樣)
    assert _junk_idx(run) == _junk_idx(fail) == [2, 3, 4, 5]


@pytest.mark.parametrize("lang", L3)
def test_p3_live_backfill_probe_oserror_skips_only_that_item(m, monkeypatch, lang):
    """錄音中：補比對記下的片 (_backfill_deferred_probes) 時第 1 片丟 OSError。6d1a9f0：已取出的 6 片全丟、觸發片也不出字 → 第 1～6 片留亂碼。
    PC 12-22 P237 R4：whisper_probe_npu 回 None → 只略過那 1 片 (同錄完補比對)，其餘照補、觸發片照出字。"""
    kinds = _head(lang, 6) + [_trig(lang)] + ["o_ms"] * 3
    run = _run2(m, monkeypatch, kinds, fakes=_Lat(kinds, boom={0: OSError(24, "Too many open files")}), live_catch=True)
    assert run.errs == [] and run.guard._pending == []
    fail = _run2(m, monkeypatch, kinds, fakes=_Lat(kinds, boom={0: RuntimeError("NPU busy")}), live_catch=True)
    # 第 1 片沒有 Whisper 文字；補比對的片只有 1 片判外語，多記的第 3～6 片照 ⑦ 不補 (和 RuntimeError 一樣)
    # 12-24 候選 ⑮：不補的多記片改成只留音訊、錄完是外語會議才補 → 只剩第 1 片 (原本 [0, 2, 3, 4, 5])
    assert _junk_idx(run) == _junk_idx(fail) == [0]


def test_p3_exception_handlers_static():
    """位置：whisper_probe_npu 接 RuntimeError＋Exception (PC 12-22 P237 R4；6d1a9f0 只接 RuntimeError)；backfill_overflow 每片 except Exception
    (保險)；錄音中兩個呼叫點沒有包；meeting_minutes 切片迴圈 (to_thread speech_to_text_live) 外面是 except Exception as c_err。"""
    vp_src = (T.CD / "voice_pipeline.py").read_text(encoding="utf-8")
    probe = vp_src[vp_src.index("def whisper_probe_npu("):vp_src.index("LIVE_SKIP_LABEL = ")]
    assert "except RuntimeError as e:" in probe and "except Exception as e:" in probe and "_log.exception(" in probe
    bf = vp_src[vp_src.index("def backfill_overflow("):vp_src.index("def whisper_probe_npu(")]
    assert bf.count("except Exception as e:") == 1 and bf.index("try:") < bf.index("probe = whisper_probe_npu(item[\"audio\"])")
    dp = vp_src[vp_src.index("def _backfill_deferred_probes("):vp_src.index("def backfill_overflow(")]
    assert "try:" not in dp and "probe = whisper_probe_npu(item[\"audio\"])" in dp
    live = vp_src[vp_src.index("t_trig = getattr(lang_guard, \"now\", None)"):vp_src.index("elif not probe_now:")]
    assert "try:" not in live and "probe = whisper_probe_npu(audio_np)" in live
    fn = T._pipeline_fn()
    hit = [n for n in ast.walk(fn) if isinstance(n, ast.Try) and any(h.name == "c_err" for h in n.handlers)
           and "speech_to_text_live" in ast.unparse(n)]
    assert len(hit) == 1 and ast.unparse(hit[0].handlers[-1].type) == "Exception"


# =====================================================================================================================
# 請看 4：取消 (錄音中／等尾端／補比對中)、提前結束、下一場
# =====================================================================================================================

def _assigns(fn_name, attr):
    cls = next(n for n in ast.walk(ast.parse(T.MM_SRC)) if isinstance(n, ast.ClassDef) and n.name == "MeetingJobManager")
    out = []
    for f in cls.body:
        if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for n in ast.walk(f):
                tg = n.targets if isinstance(n, ast.Assign) else [n.target] if isinstance(n, ast.AnnAssign) else []
                if tg and n.value is not None and any(ast.unparse(t) == f"self.{attr}" for t in tg):
                    out.append((f.name, n.lineno, ast.unparse(n.value)))
                if isinstance(n, ast.Call) and ast.unparse(n.func) in (f"self.{attr}.set", f"self.{attr}.clear"):
                    out.append((f.name, n.lineno, ast.unparse(n.func).rsplit(".", 1)[1]))
    return [x for x in out if fn_name is None or x[0] == fn_name]


def test_p4_token_set_and_reset_static():
    """_cancellation_token：__init__ 和 start_record 換新的 asyncio.Event；只有 cancel_current_job 會 set (同一步也 cancel 整個
    pipeline task)；沒有 clear。start_record 在 create_task(_pipeline_worker) 之前換 → 下一場開錄一定是新的、沒 set 的。
    12-25：regenerate 也換 (取消過一次之後，旗標一直設著，重新整理寫第一個字就停)。補比對讀的是當下的旗標，所以
    一定先等舊工作停下 (_old_job_stopped)、停不下來就不開始，才換；兩個旗標一起換，等完到換好之間沒有別的 await。"""
    rows = _assigns(None, "_cancellation_token")
    assert sorted((f, v) for f, _, v in rows) == [("__init__", "asyncio.Event()"), ("cancel_current_job", "set"),
                                                  ("regenerate", "asyncio.Event()"), ("start_record", "asyncio.Event()")]
    assert sorted((f, v) for f, _, v in _assigns(None, "_thread_cancellation_token")) == [
        ("__init__", "threading.Event()"), ("cancel_current_job", "set"), ("regenerate", "threading.Event()"),
        ("start_record", "threading.Event()"), ("transcribe_region", "threading.Event()")]
    src = T.MM_SRC
    sr = src[src.index("    async def start_record("):src.index("    async def _pipeline_worker(")]
    assert sr.index("self._cancellation_token = asyncio.Event()") < sr.index("asyncio.create_task(self._pipeline_worker(")
    rg = src[src.index("    async def regenerate("):src.index("        async def _regen_worker():")]
    i_wait, i_stop, i_new = (rg.index(x) for x in ("await self._old_job_stopped()", "if not stopped:", "self._cancellation_token = asyncio.Event()"))
    assert i_wait < i_stop < i_new < rg.index("self._thread_cancellation_token = threading.Event()")
    assert "await " not in rg[i_wait + 6:]
    cc = src[src.index("    async def cancel_current_job("):src.index("    def _warm_live_asr(")]
    assert cc.index("self._cancellation_token.set()") < cc.index("self._current_task.cancel()")
    assert "await " not in cc[cc.index("self._cancellation_token.set()"):cc.index("self._current_task.cancel()")]


def test_p4_cancel_during_recording_returns_before_backfill_static():
    """錄音中取消：進度迴圈 break → 「if self._cancellation_token.is_set(): … return」在 backfill 之前；這個 return 在外層 try 裡，
    finally 的 take_overflow 會丟掉留的片 (不叫 Whisper)。"""
    fn = T._pipeline_fn()
    outer = next(n for n in ast.walk(fn) if isinstance(n, ast.Try) and any("take_overflow" in ast.unparse(s) for s in n.finalbody))
    body_src = "\n".join(ast.unparse(s) for s in outer.body)
    i_ret = body_src.index("print('[MeetingMinutes] Recording aborted by cancellation token.')")
    assert i_ret < body_src.index("backfill_overflow, lang_guard")
    assert "return" in body_src[i_ret:i_ret + 300]


@functools.lru_cache(maxsize=None)
def _tail_block():
    """「await wait_for_tail(…)」到「backfill_overflow 的 if」(同一層)：包成 async 函式。"""
    for body in Q._bodies(T._pipeline_fn()):
        i_bf = [i for i, st in enumerate(body) if Q._is_backfill(st)]
        i_w = [i for i, st in enumerate(body) if isinstance(st, ast.Expr) and "wait_for_tail(" in ast.unparse(st)]
        if i_bf and i_w:
            stmts = [Q._DropImports().visit(ast.parse(ast.unparse(s)).body[0]) for s in body[i_w[0]:i_bf[0] + 1]]
            return ("async def _tail():\n" + textwrap.indent("\n".join(ast.unparse(s) for s in stmts), "    ")
                    + "\n    return 'done'\n")
    raise AssertionError("找不到 wait_for_tail 到 backfill 那段")


def _run_tail(m, run, mode):
    """錄完：在 wait_for_tail 等的時候取消。task＝cancel_current_job (set token＋cancel task)；token＝token set 但 CancelledError
    被吞掉 (例如等 _premap_task 那個 except asyncio.CancelledError)；replaced＝同上，之後下一場 start_record 換了新 token。"""
    ns = run.ns
    tok = threading.Event()
    ns["self"]._cancellation_token = tok
    ns["self"]._thread_cancellation_token = tok   # 12-22 P237 R6 修正：錄完補比對傳 _thread_cancellation_token.is_set
    holder = {}

    async def _sync(f, *a, **k):
        return f(*a, **k)

    async def fake_wait_for_tail(done, progress, pending, on_tick):
        holder["entered"].set()
        await asyncio.wait_for(holder["gate"].wait(), WAIT)
        return True
    ns.update(wait_for_tail=fake_wait_for_tail, chunk_worker_done=threading.Event(), live_asr_slices=run.slices, rem_chunks=0,
              _tail_tick=lambda: None, sv_worker=types.SimpleNamespace(shutdown=lambda: None),
              asyncio=types.SimpleNamespace(to_thread=_sync), backfill_overflow=m.vp.backfill_overflow)
    exec(compile(_tail_block(), "<meeting_minutes tail>", "exec"), ns)

    async def main():
        holder["entered"], holder["gate"] = asyncio.Event(), asyncio.Event()
        task = asyncio.ensure_future(ns["_tail"]())
        await asyncio.wait_for(holder["entered"].wait(), WAIT)
        tok.set()
        if mode == "task":
            task.cancel()
        elif mode == "replaced":
            ns["self"]._cancellation_token = threading.Event()
            ns["self"]._thread_cancellation_token = threading.Event()   # start_record 兩個都換新的
        holder["gate"].set()
        try:
            return await asyncio.wait_for(task, WAIT)
        except asyncio.CancelledError:
            return "cancelled"
    return asyncio.run(main())


@pytest.mark.parametrize("lang", L3)
@pytest.mark.parametrize("mode", ["task", "token"])
def test_p4_cancel_during_tail_wait_no_backfill(m, monkeypatch, lang, mode):
    """等尾端時取消：cancel_current_job 會 cancel 整個 pipeline task → CancelledError 從 wait_for_tail 出來，走不到 backfill；
    token set 但 CancelledError 被吞掉時，0021 的 R1 判斷擋下 (9c100eb 這時會叫 Whisper)。兩種都 0 次額外 Whisper，留的片給 finally 丟。"""
    run = _run2(m, monkeypatch, Q._foreign_kinds(lang, n_head=9), end=False)
    assert run.kept == [6, 7, 8]
    res = _run_tail(m, run, mode)
    assert res == ("cancelled" if mode == "task" else "done")
    assert run.fakes.whisper_calls[run.n_live:] == []
    assert len(run.guard._overflow) == 3
    ns = {"job_guard": run.guard, "self": types.SimpleNamespace(_lang_guard=None), "_GUARD_HOLD_SEQ": [0],
          "threading": types.SimpleNamespace(Thread=lambda **k: types.SimpleNamespace(start=lambda: None)),
          "_reset_lang_guard_hold": lambda *a: None}
    exec(Q._finally_guard_code(), ns)
    assert run.guard._overflow == [] and run.fakes.whisper_calls[run.n_live:] == []


@pytest.mark.parametrize("lang", L3)
def test_p4_zombie_reads_new_meeting_token(m, monkeypatch, lang):
    """提醒 (不是 0021 新增的模式)：R1 判斷讀的是當下的 self._cancellation_token。取消後 CancelledError 被吞掉、舊一場還沒走到
    backfill 時下一場 start_record 換了新 token → 舊一場看到沒 set 的新 token → 照樣補比對 (叫 Whisper) 舊 guard 留的片。
    PHASE 2 的取消檢查同樣讀 self 上的。"""
    run = _run2(m, monkeypatch, Q._foreign_kinds(lang, n_head=8), end=False)
    assert _run_tail(m, run, "replaced") == "done"
    assert run.fakes.whisper_calls[run.n_live:] == [6, 7]


@pytest.mark.parametrize("lang", L3)
def test_p4_cancel_during_backfill_thread_continues(m, monkeypatch, lang):
    """補比對進行中取消 (task 在等 to_thread 時被 cancel，token 已 set)：backfill_overflow 迴圈不看 token／_thread_cancellation_token，
    取消時卡在第 7 片那次的執行緒做完後，finally 之後還接著叫第 8 片 (假 worker 在呼叫完成時才記 → 取消後記到 2 次)。
    R1 只擋「還沒開始補」的情形。"""
    kinds = Q._foreign_kinds(lang, n_head=8)
    gate, entered = threading.Event(), threading.Event()

    class Gated(_Lat):
        armed = False

        def whisper(self, audio, language=None, **kw):
            if self.armed and int(audio[0]) == 6:
                entered.set()
                assert gate.wait(WAIT)
            return super().whisper(audio, language, **kw)
    fakes = Gated(kinds)
    run = _run2(m, monkeypatch, kinds, fakes=fakes, end=False)
    fakes.armed = True
    worker = []
    tok_holder = {}

    async def to_thread_cancelled(f, *a, **k):
        t = threading.Thread(target=f, args=a, kwargs=k, daemon=True)
        t.start()
        worker.append(t)
        assert await asyncio.get_running_loop().run_in_executor(None, entered.wait, WAIT)
        tok_holder["tok"].set()                       # cancel_current_job：token set、task cancel
        raise asyncio.CancelledError()
    orig_end = Q._end

    def end_with_token():
        tok = threading.Event()
        tok_holder["tok"] = tok
        return orig_end(m, run, to_thread=to_thread_cancelled)
    with pytest.raises(asyncio.CancelledError):
        end_with_token()
    n_at_cancel = len(fakes.whisper_calls)
    ns = {"job_guard": run.guard, "self": types.SimpleNamespace(_lang_guard=None), "_GUARD_HOLD_SEQ": [0],
          "threading": types.SimpleNamespace(Thread=lambda **k: types.SimpleNamespace(start=lambda: None)),
          "_reset_lang_guard_hold": lambda *a: None}
    exec(Q._finally_guard_code(), ns)
    assert run.guard._overflow == [] and tok_holder["tok"].is_set()
    gate.set()
    worker[0].join(WAIT)
    assert not worker[0].is_alive()
    assert fakes.whisper_calls[run.n_live:] == [6, 7] and len(fakes.whisper_calls) - n_at_cancel == 2


@pytest.mark.parametrize("lang", L3)
def test_p4_finish_early_still_backfills(m, monkeypatch, lang):
    """提前結束 (_finish_early_event set、token 沒 set)：照樣補 (第 7 片換掉)；取消 (token set)：不補、留亂碼。"""
    early = _run2(m, monkeypatch, Q._foreign_kinds(lang), finish_early=True)
    assert early.fakes.whisper_calls[early.n_live:] == [6] and _junk_idx(early) == []
    cancel = _run2(m, monkeypatch, Q._foreign_kinds(lang), cancel=True)
    assert cancel.fakes.whisper_calls[cancel.n_live:] == [] and _junk_idx(cancel) == [6]


@pytest.mark.parametrize("lang", L3)
def test_p4_next_meeting_backfills_after_cancelled_one(m, monkeypatch, lang):
    """上一場取消 (token set、不補)；下一場照 start_record 的寫法換新 token (從原始碼取那 3 行 exec) → 不是 set → 照補。"""
    cancel = _run2(m, monkeypatch, Q._foreign_kinds(lang), cancel=True)
    old_tok = cancel.ns["self"]._cancellation_token
    assert old_tok.is_set()
    sr = next(n for n in ast.walk(ast.parse(T.MM_SRC)) if isinstance(n, ast.AsyncFunctionDef) and n.name == "start_record")
    lines = [ast.unparse(n) for n in sr.body if isinstance(n, ast.Assign)
             and ast.unparse(n.targets[0]) in ("self._cancellation_token", "self._thread_cancellation_token", "self._finish_early_event")]
    assert len(lines) == 3
    me = types.SimpleNamespace(_cancellation_token=old_tok)
    exec("\n".join(lines), {"self": me, "asyncio": asyncio, "threading": threading})
    assert not me._cancellation_token.is_set() and me._cancellation_token is not old_tok
    nxt = _run2(m, monkeypatch, Q._foreign_kinds(lang), end=False)
    Q._end(m, nxt, cancel=me._cancellation_token.is_set())
    assert nxt.fakes.whisper_calls[nxt.n_live:] == [6] and _junk_idx(nxt) == []


# =====================================================================================================================
# 請看 5：PC 改成看原始碼字串的那條 (t 有用到) 換成行為測試；改過的其他條補強
# =====================================================================================================================

@pytest.mark.parametrize("lang", L3)
@pytest.mark.parametrize("gap,want_fixed", [(90.0, True), (90.5, False), (30.0, True)])
def test_p5_overflow_t_used_behavior(m, monkeypatch, lang, gap, want_fixed):
    """取代 test_p3_overflow_time_used (原名 test_p3_overflow_time_recorded_but_unused) 的字串比對：v36 情境把觸發片放在名額外那片 (36 s) 之後 gap 秒。
    6d1a9f0：gap ≤ 90 補、> 90 不補；nowin (不篩＝9c100eb) 三種都補。⑦ 多記片 (2～5) 也照同一個 90 s 丟。"""
    times = [i * STEP for i in range(7)] + [6 * STEP + gap + k * STEP for k in range(4)]
    kinds = Q._foreign_kinds(lang)
    post, nowin = (_run2(m, monkeypatch, kinds, variant=v, times=times) for v in ("post", "nowin"))
    assert post.kept == [6] and post.on_times == [times[7]]
    assert (6 not in _junk_idx(post)) is want_fixed
    assert 6 not in _junk_idx(nowin)
    assert post.fakes.whisper_calls[post.n_live:] == ([6] if want_fixed else [])


@pytest.mark.parametrize("lang", L3)
def test_p5_low2_supported_meeting_overflow_still_dropped_and_in_window_fixed(m, monkeypatch, lang):
    """補 PC 改成 0 段／0 次的 test_p1_low2_detail_counts：同一場把結尾外語搬到開頭名額外片後 60 s 內 (在時效內) → 第 7～10 片照補
    (日／韓的英文翻譯照換；這是 ⑦ 多記片也有的風險，報告提醒)；結尾才外語 → 0 段。只驗 0 段的話拿掉整個 backfill 也會過。"""
    head = [f"o_real_{lang}"] * 6 + [f"o_tr_{lang}"] * 4
    if lang == "en":
        head = [f"o_h{i}_en" for i in range(6)] + ["o_tr_ko"] * 4
    late = _run2(m, monkeypatch, head + [f"o_real_{lang}"] * 20 + ["o_de"] * 12)
    soon = _run2(m, monkeypatch, head + ["o_de"] * 12)   # 外語段緊接在名額外片後 (第 3 片德文 72 s 成立，離第 7 片 36 s)
    assert late.kept == soon.kept == [6, 7, 8, 9]
    assert late.fakes.whisper_calls[late.n_live:] == [] and soon.fakes.whisper_calls[soon.n_live:] == [6, 7, 8, 9]
    assert soon.fm_end and all(soon.segs[i] == Q.TR_EN for i in range(6, 10))
