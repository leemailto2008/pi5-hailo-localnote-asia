"""P228 (localnote@mac，PC 暫編 P225，2026-12-21)：提案 proposal/sv-early-defer-more (patch 0001～0003) 的重現測試 (C 部分，只報不修)。

審查對象：1a32f71 (c1f307c＋41672ff／eb0cfb4／1a32f71)。報告：mac_reports/P228-localnote-sv-early-defer-review.md。
  6  EARLY_DEFER_MAX (預設 6，PI5_SV_EARLY_DEFER_MAX；v3 起上限 6)、early_defer (v2 起改成 defer(early=True))、
     EARLY_DEFER_TTL 90 s (v2 起只丟多記的片；v3 用觸發片叫 Whisper 前的時間)
  (12-21 PC：這檔照 v2／v3 的行為改過；v1 的原始重現見 Mac P228 報告)
  7  (v3) drop_extra_early：觸發片先叫 Whisper，不是判外語就丟多記的；判外語時多記的還要有補比對的片判外語才補 (extra_backfill_allowed)
沒有 EARLY_DEFER_MAX (提案沒套) 就整檔 skip。
「8ddcef1 對照」＝同一份提案程式把 sv_lang_guard.EARLY_DEFER_MAX 設成 DEFER_MAX (提案註解：設 2＝8ddcef1 的行為)；
每片 Whisper 次數、即時稿、選片和 8ddcef1 相同，只有觸發片的呼叫順序不同。
切片迴圈 harness、假 sv_worker／stt_worker、假 config 共用 test_review_sv_early_p228.py (同一個 tests 資料夾)。
時間一律用注入的假時鐘 (片的時間＝guard 的 clock)，不 sleep；環境變數用 monkeypatch，載入另一份模組副本看 PI5_SV_EARLY_DEFER_MAX。
隨機測試：SEED_TTL＝2282 (200 組)。日文、韓文、英文輸入每一項都有。
未在 Windows／Pi 驗證；未用真實資料驗證。
"""
import importlib.util
import random
import sys
import types

import numpy as np
import pytest

import test_review_sv_early_p228 as T
from test_review_sv_early_p228 import m  # noqa: F401  (module fixture)

pytestmark = pytest.mark.skipif(not T._HAS_PROPOSAL, reason="提案 (EARLY_DEFER_MAX) 沒套：這檔只審 proposal/sv-early-defer-more")

SEED_TTL = 2282
AUDIO = np.zeros(16000, dtype=np.float32)
_no_pi5_env = T._no_pi5_env


def _ref(m, monkeypatch, kinds, **kw):
    """8ddcef1 對照：EARLY_DEFER_MAX＝DEFER_MAX。"""
    with monkeypatch.context() as mp:
        mp.setattr(m.g, "EARLY_DEFER_MAX", m.g.DEFER_MAX)
        return T._run_meeting(m, mp, kinds, **kw)


def _pair(m, monkeypatch, kinds, **kw):
    return T._run_meeting(m, monkeypatch, kinds, **kw), _ref(m, monkeypatch, kinds, **kw)


# =====================================================================================================================
# 請看 1／3：觸發片判 ok 時＝8ddcef1；判「看不出來」(None) 時全補
# =====================================================================================================================

@pytest.mark.parametrize("kinds", [["ja"] * 6 + ["en"] + ["ja"] * 3, ["ko"] * 6 + ["en"] + ["ko"] * 3, ["ko_en"] * 6 + ["en"] * 4],
                         ids=["ja", "ko", "en"])
def test_c1_ok_trigger_same_cost_as_8ddcef1(m, monkeypatch, kinds):
    """日／韓文會議第 7 片一句真英文、英文會議前 6 片被標 ko：觸發片判 ok → 只補前 DEFER_MAX 片，每片 Whisper 次數、
    即時稿都＝8ddcef1 (觸發片 3 次)；觸發片先叫 (呼叫順序 [6, 0, 1]，c1f307c 是 [0, 1, 6])。"""
    new, ref = _pair(m, monkeypatch, kinds)
    assert new.per_slice == ref.per_slice and new.per_slice[6] == 1 + m.g.DEFER_MAX
    assert new.final == ref.final and new.refine == ref.refine
    assert new.whisper_calls[:3] == [6, 0, 1]                          # 8ddcef1 (c1f307c) 是 [0, 1, 6]
    assert new.guard._pending == []


# P228 中1：12-21 v2 修 (觸發片不是判外語就丟多記的)，strict xfail 拿掉
@pytest.mark.parametrize("kinds", [["ja"] * 6 + ["en_short"], ["ko"] * 6 + ["en_short"], ["ja"] * 6 + ["en_blank"],
                                   ["ko"] * 6 + ["en_blank"], ["ko_en"] * 6 + ["en_short"]],
                         ids=["ja_short", "ko_short", "ja_blank", "ko_blank", "en_short"])
def test_c1_none_trigger_same_cost_as_8ddcef1(m, monkeypatch, kinds):
    new, ref = _pair(m, monkeypatch, kinds)
    assert ref.per_slice[6] == 1 + m.g.DEFER_MAX
    assert new.per_slice[6] <= ref.per_slice[6]


def test_c1_none_trigger_english_meeting_same_as_8ddcef1(m, monkeypatch):
    """英文會議前 6 片被標 ko、第 7 片「Thank you.」判 None：v2 丟多記的 (只補前 2 片、2 票外語) → 不成立外語模式，
    Whisper 次數、即時稿都＝8ddcef1 (1a32f71 這時 6 片全補、成立外語模式換成英文，但日韓會議同樣情形要多叫 4 次 Whisper)。"""
    kinds = ["ko_en"] * 6 + ["en_short"] + ["en"] * 6
    new, ref = _pair(m, monkeypatch, kinds)
    assert new.early_at is None and ref.early_at is None
    assert new.per_slice == ref.per_slice and new.final == ref.final


# P228 低4：12-21 v2 修 (前 DEFER_MAX 個記下的照這場記下的順序算，含一般 defer)，strict xfail 拿掉
@pytest.mark.parametrize("kinds", [["ja", "en", "ja", "ja", "en"], ["ko", "en", "ko", "ko", "en"], ["ko_en", "en", "ko_en", "ko_en", "en"]],
                         ids=["ja", "ko", "en"])
def test_c3_regular_defer_between_early_same_as_8ddcef1(m, monkeypatch, kinds):
    new, ref = _pair(m, monkeypatch, kinds)
    assert ref.per_slice[4] == 3
    assert new.per_slice[4] == ref.per_slice[4]


@pytest.mark.parametrize("kinds", [["ko_es"] * 6 + ["en"] + ["en_es"] * 3, ["ja_es"] * 6 + ["en"] + ["en_es"] * 3, ["ko_en"] * 6 + ["en"] * 4],
                         ids=["ko", "ja", "en"])
def test_c3_ok_trigger_dropped_slices_never_fixed(m, monkeypatch, kinds):
    """提醒：外語會議開頭一句真英文 (判 ok) → 第 3～6 片 early 丟掉、永遠沒有 Whisper 文字 (之後外語會議成立也換不掉，
    高精度稿也選不到)；結果＝8ddcef1 (8ddcef1 根本沒記這幾片)，不比 8ddcef1 差。英文會議同樣。"""
    new, ref = _pair(m, monkeypatch, kinds)
    assert new.wtext[2:6] == [None] * 4 and new.final == ref.final and new.refine == ref.refine


def test_c3_whisper_fail_on_trigger_drops_extra(m, monkeypatch):
    """R7：觸發片 NPU 不能用 (probe None) → 當成不是外語，丟多記的，只補前 DEFER_MAX 片 → 日文會議 3 次＝8ddcef1 (1a32f71 是 7 次)。"""
    new, ref = _pair(m, monkeypatch, ["ja"] * 6 + ["en_fail"])
    assert new.per_slice[6] == ref.per_slice[6] == 3


# =====================================================================================================================
# 請看 4：TTL (時鐘、t＝0.0、邊界、順序)
# =====================================================================================================================

@pytest.mark.parametrize("lang", ["<|ja|>", "<|ko|>"])
def test_c4_ttl_boundary_and_zero_time(m, lang):
    """多記的片 (第 3 個記下的) t＝0.0 照算 (不能當成「沒記時間」)；剛好 90 s 還補、超過就丟 (>)；前 2 個記下的不看時間 (v2)。"""
    g = m.g
    now = [0.0]
    for at, kept in ((g.EARLY_DEFER_TTL, True), (g.EARLY_DEFER_TTL + 1e-6, False), (g.EARLY_DEFER_TTL + 30, False)):
        now[0] = 0.0
        guard = g.ForeignLangGuard(clock=lambda: now[0])
        for k in range(g.DEFER_MAX + 1):
            assert guard.defer(AUDIO, lang, f"a{k}", {}, early=True)
        assert guard._pending[-1]["t"] == 0.0 and guard._memory.clock is not None
        now[0] = at
        assert len(guard.take_pending()) == g.DEFER_MAX + (1 if kept else 0)


def test_c4_ttl_keeps_order_and_regular_items(m):
    """一般 defer 的片、前 2 個記下的 early 片不過期；過期的多記片拿掉後，其他片照錄音順序。"""
    g = m.g
    now = [0.0]
    guard = g.ForeignLangGuard(clock=lambda: now[0])
    guard.defer(AUDIO, "<|ja|>", "ja0", {}, early=True)
    now[0] = 8.0
    guard.defer(AUDIO, "<|en|>", "en8", {})
    now[0] = 9.0
    guard.defer(AUDIO, "<|ko|>", "ko9", {}, early=True)
    now[0] = 16.0
    guard.defer(AUDIO, "<|ko|>", "ko16", {}, early=True)
    now[0] = 100.0
    assert [it["text"] for it in guard.take_pending()] == ["ja0", "en8", "ko16"]
    assert guard.take_pending() == []


def test_c4_ttl_uses_memory_clock_default_monotonic(m, monkeypatch):
    """沒注入 clock 時 early 片的時間是 LanguageMemory 的 time.monotonic (和投票同一個時鐘、單位秒)。"""
    g = m.g
    t = [1000.0]
    monkeypatch.setattr(g.LanguageMemory.__init__, "__defaults__", (8, 300.0, lambda: t[0]))
    guard = g.ForeignLangGuard()
    for k in range(g.DEFER_MAX + 1):
        guard.defer(AUDIO, "<|ko|>", f"a{k}", {}, early=True)
    assert guard._pending[-1]["t"] == 1000.0
    t[0] = 1000.0 + g.EARLY_DEFER_TTL + 1
    assert len(guard.take_pending()) == g.DEFER_MAX


# P228 低5：12-21 v2 修 (TTL 只丟多記的)，strict xfail 拿掉
@pytest.mark.parametrize("head", ["ko_es", "ja_es"], ids=["ko", "ja"])
def test_c4_ttl_keeps_first_defer_max_items(m, monkeypatch, head):
    kinds = [head, head] + ["zh_es"] * 10 + ["en_es"] * 3     # 第一片標 en 在 96 s
    new, ref = _pair(m, monkeypatch, kinds)
    assert ref.segs[0] == T.ES_WH and ref.segs[1] == T.ES_WH
    assert new.segs[0] == T.ES_WH


def test_c4_ttl_regular_defer_first_slices_unaffected(m, monkeypatch):
    """英文標記的開頭兩片 (一般 defer) 不受 TTL 影響：96 s 才補照樣補、錄完換掉 (和 8ddcef1 一樣)。"""
    kinds = ["en_es", "en_es"] + ["zh_es"] * 10 + ["en_es"] * 3
    new, ref = _pair(m, monkeypatch, kinds)
    assert new.segs[:2] == ref.segs[:2] == [T.ES_WH, T.ES_WH]


def _fresh_guard_module(monkeypatch, value):
    """另載一份 sv_lang_guard (不動 sys.modules 裡那份) 看 PI5_SV_EARLY_DEFER_MAX。"""
    if value is None:
        monkeypatch.delenv("PI5_SV_EARLY_DEFER_MAX", raising=False)
    else:
        monkeypatch.setenv("PI5_SV_EARLY_DEFER_MAX", value)
    spec = importlib.util.spec_from_file_location("sv_lang_guard_p228_env", str(T.CD / "sv_lang_guard.py"))
    mod = importlib.util.module_from_spec(spec)
    monkeypatch.syspath_prepend(str(T.CD))
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize("value,expect", [(None, 6), ("4", 4), ("1", 2), ("0", 2), ("-3", 2), ("12", 6), ("abc", 6), ("", 6), (" 5 ", 5)],
                         ids=["unset", "4", "1", "0", "neg", "12", "abc", "empty", "spaces"])
def test_c4_env_early_defer_max(monkeypatch, value, expect):
    mod = _fresh_guard_module(monkeypatch, value)
    assert mod.EARLY_DEFER_MAX == expect


# =====================================================================================================================
# 請看 5：錄音中補換的遺忘窗 (記滿 6 片)
# =====================================================================================================================

@pytest.mark.parametrize("head", ["ko_es", "ja_es"], ids=["ko", "ja"])
def test_c5_six_early_slices_replaced_during_recording(m, monkeypatch, head):
    """外語會議前 6 片標 ko／ja、第 7 片 (48 s) 標 en：補 6 片＋這片 7 票外語，外語模式當場成立，錄音中 7 段都換 (窗口 300 s)。"""
    run = T._run_meeting(m, monkeypatch, [head] * 6 + ["en_es"] * 2)
    assert run.early_at == 6 and run.previews[6].count(T.ES_WH) == 7


def test_c5_english_meeting_six_mislabeled_not_replaced(m, monkeypatch):
    """英文會議前 6 片標 ko、第 7 片真英文：判 ok 只補 2 片 (2 票外語)，不成立外語模式，開頭照用 SenseVoice 的字 (＝8ddcef1)。"""
    new, ref = _pair(m, monkeypatch, ["ko_en"] * 6 + ["en"] * 6)
    assert new.early_at is None and new.final == ref.final


def test_c5_random_backfilled_early_always_within_ttl_and_window(m, monkeypatch):
    """200 組隨機序列＋隨機片長 (6～12 s)：補比對到的 early 片在補的當下都 ≤ EARLY_DEFER_TTL 秒 (< 遺忘窗 300 s)；
    丟掉的都 > TTL；每片只叫一次 Whisper。"""
    rnd = random.Random(SEED_TTL)
    pool = ["ja", "ko", "ko_es", "ja_es", "ko_en", "zh", "zh_es", "en", "en_es", "en_short"]
    g = m.g
    for _ in range(200):
        n = rnd.randint(3, 24)
        kinds = [rnd.choice(pool) for _ in range(n)]
        times, t = [], 0.0
        for _k in range(n):
            times.append(t)
            t += rnd.uniform(6.0, 12.0)
        seen = []

        def patch(guard):
            real = guard.take_pending

            def take(now=None):   # v3：TTL 用觸發片叫 Whisper 前的時間 (P230 R3)
                before = list(guard._pending)
                if now is None:
                    now = guard._memory.clock()
                out = real(now)
                for it in before:
                    if g._is_extra(it):   # v2：只有多記的片看 TTL；前 DEFER_MAX 個記下的照補 (＝8ddcef1)
                        seen.append((now - it["t"], any(it is o for o in out)))
                    elif it.get("early"):
                        assert any(it is o for o in out), kinds
                return out
            guard.take_pending = take
        run = T._run_meeting(m, monkeypatch, kinds, times=times, patch=patch)
        assert len(run.whisper_calls) == len(set(run.whisper_calls)), kinds
        for age, kept in seen:
            assert kept == (age <= g.EARLY_DEFER_TTL), (kinds, age)
            assert not kept or age < run.guard.window_sec()


# =====================================================================================================================
# 請看 6：refine 路徑 (提案記 6 片時判支援的票更多)
# =====================================================================================================================

# P228 低1 (提案放大)：12-21 主線 aeba900 修 (開頭日韓片判支援不投票)，strict xfail 拿掉
@pytest.mark.parametrize("lang", ["ja", "ko"])
def test_c6_six_ok_votes_dilute_foreign_stretch(m, monkeypatch, lang):
    kinds = [lang] * 6 + ["en_de"] * 4 + [lang] * 2
    new, ref = _pair(m, monkeypatch, kinds)
    assert ref.refine == [6, 7, 8, 9]
    assert new.refine == ref.refine


def test_c6_english_meeting_six_mislabeled_refine_same_as_8ddcef1(m, monkeypatch):
    """英文會議前 6 片標 ko、之後一段德文：觸發片真英文判 ok 只留 2 片 → 選片＝8ddcef1。"""
    kinds = ["ko_en"] * 6 + ["en", "en"] + ["en_de"] * 3 + ["en"]
    new, ref = _pair(m, monkeypatch, kinds)
    assert new.refine == ref.refine


@pytest.mark.parametrize("lang", ["<|ja|>", "<|ko|>", "<|en|>"])
def test_c6_drop_extra_early_unit(m, lang):
    """drop_extra_early 只看觸發片：不是判外語 (ok／None／Whisper 不能用) 丟第 DEFER_MAX＋1 片起的 early；一般 defer 的片不丟；判外語不丟。
    觸發片標 ja／ko 時 (外語模式前不會觸發，這裡直接呼叫) Whisper 寫拉丁字母判外語，不丟。"""
    g = m.g
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    for k in range(5):
        guard.defer(AUDIO, "<|ko|>", f"k{k}", {}, early=True)
    sv_text = "hello there my friend how are you"
    n = guard.drop_extra_early(lang, sv_text if lang == "<|en|>" else "안녕", "Hello there my friend, how are you")
    assert n == (3 if lang == "<|en|>" else 0)
    assert len(guard.take_pending()) == (2 if lang == "<|en|>" else 5)


def test_c6_drop_extra_early_none_and_npu_fail(m):
    """v2：觸發片判 None (字重疊 0.3～0.5) 或 Whisper 不能用 (whisper_text None) 都丟多記的。"""
    g = m.g
    for wt in ("Thank you very much everyone.", None):
        guard = g.ForeignLangGuard(clock=lambda: 0.0)
        for k in range(5):
            guard.defer(AUDIO, "<|ja|>", f"j{k}", {}, early=True)
        assert guard.drop_extra_early("<|en|>", "thank you", wt) == 3
        assert [it["text"] for it in guard.take_pending()] == ["j0", "j1"]

