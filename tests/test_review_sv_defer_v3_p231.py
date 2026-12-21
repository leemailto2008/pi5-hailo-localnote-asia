"""P231 (localnote@mac，2026-12-21)：複審提案 sv-early-defer-more v3 (f6bf072＝d84215a＋PC patch 0001～0005，0005＝v3) 的重現測試 (只報不修)。

審查對象 (v3 本身＝git diff fdebe7a f6bf072)：
- sv_lang_guard.py：note_backfill_verdict／extra_backfill_allowed (多記的片要有補比對的片判外語才補)、now()、take_pending(now)、
  EARLY_DEFER_MAX 上限 6 (min(6, max(DEFER_MAX, …)))。
- voice_pipeline.py：_backfill_deferred_probes(lang_guard, now) 每補一片先看 allowed()、每片補完 note(verdict)；觸發片叫 Whisper 前記 t_trig。
- meeting_minutes.py：外層 finally 在 job_guard.tail_only = True 之後 job_guard.take_pending()。
報告：mac_reports/P231-localnote-sv-early-defer-v3-review.md。沒有 extra_backfill_allowed (v3 沒套) 就整檔 skip。

做法：
- 切片迴圈 harness、假 sv_worker／stt_worker 沿用 test_review_sv_early_p228.py (P228)；EXTRA_KINDS、_drive、_rand_meeting、_tracker
  沿用 test_review_sv_defer_v2_p230.py (P230，現在 PC 維護；這裡只 import、不改)。這檔另加幾種切片 (V3_KINDS，只在測試期間加進 T.KINDS)。
- 三個對照 (同一份 v3 程式)：
  ref＝8ddcef1 行為 (EARLY_DEFER_MAX 設成 DEFER_MAX，PC 原文的做法)；
  v2e＝v2 行為 (guard.extra_backfill_allowed 換成永遠 True；觸發片 TTL 的時間在這個 harness 裡同一片內不變，和 v2 一樣)。
  d84215a／b231519 archive 複本的逐場比對在報告 (Mac 上另跑，測試執行時不呼叫 git)。
- 時間一律用注入的假時鐘 (guard 的 clock)，不 sleep。並行用 threading.Event 控制順序，每個 wait 都有 timeout=5；
  另有在單一執行緒裡依序呼叫來模擬交錯的 (finally 兩行之間)。
- 環境變數用 monkeypatch.setenv／delenv；看 PI5_SV_EARLY_DEFER_MAX 時另載一份模組 (不動 sys.modules 裡那份)。
- 隨機：SEED_V3＝2311 (N_V3＝400 場)、SEED_ENV3＝2312 (150 場)。日文、韓文、英文輸入每一項都有 (ids 的 ja／ko／en)。
- 會失敗的 (中／低) 寫 strict xfail；不改 code_dispatcher/、hailo_whisper/、tools/e2e/ 和 PC 的測試檔。
- 字串：日文、韓文沿用 P228 harness 的常數 (UTF-8 原文)；全形數字用 chr(0xFF1x) 產生，這個檔案裡沒有全形字元或阿拉伯文原文。
未在 Windows／Pi 驗證；未用真實資料驗證 (只用自己造的切片文字、假音訊)。
"""
import ast
import importlib.util
import random
import re
import sys
import threading
import types

import numpy as np
import pytest

import test_review_sv_early_p228 as T
import test_review_sv_defer_v2_p230 as V
from test_review_sv_early_p228 import m  # noqa: F401  (module fixture)

_HAS_V3 = re.search(r"^\s*def extra_backfill_allowed\(", T.GUARD_SRC, re.M) is not None
pytestmark = pytest.mark.skipif(not _HAS_V3, reason="v3 (extra_backfill_allowed) 沒套：這檔只審 proposal/sv-early-defer-more v3")

SEED_V3, N_V3 = 2311, 400
SEED_ENV3, N_ENV3 = 2312, 150
WAIT = 5.0
LANGS = ["ja", "ko", "en"]
REAL, JUNK = V.REAL, V.JUNK          # REAL：真日／韓文會議 (英文＝英文會議被標 ko)；JUNK：西文會議被標 ja／ko (英文＝英文會議被標 ko)

V3_KINDS = {
    "ja_fail": ("<|ja|>", T.JA_JUNK, "FAIL", T.NEU),        # 西文被標 ja、這片 NPU 不能用 (whisper_probe_npu 回 None)
    "ko_fail": ("<|ko|>", T.KO_JUNK, "FAIL", T.NEU),
    "ja_blank": ("<|ja|>", "あ。", "", T.UNK),               # 底噪片標 ja：Whisper 空字串 → None
    "ko_blank": ("<|ko|>", "본.", "", T.UNK),
    "ja_halluc": ("<|ja|>", "あ。", "Thank you for watching.", T.UNK),   # 底噪片標 ja：Whisper 幻覺短句 → foreign
    "ko_halluc": ("<|ko|>", "본.", "Thank you for watching.", T.UNK),
}
# 每種語言「西文會議被標 ja／ko」的片 (英文輸入＝英文招呼的西文會議，西文被標 ko)
ES_JK = {"ja": "ja_es", "ko": "ko_es", "en": "ko_es"}
# 每種語言的「真的招呼」(日／韓＝early 判支援；英文＝一般 defer 判支援)
GREET = {"ja": "ja", "ko": "ko", "en": "en"}


@pytest.fixture(autouse=True)
def _kinds(monkeypatch):
    for k, v in {**V.EXTRA_KINDS, **V3_KINDS}.items():
        monkeypatch.setitem(T.KINDS, k, v)


def _v2patch(chain=None):
    def patch(guard):
        guard.extra_backfill_allowed = lambda: True      # v2：多記的片只看觸發片 (drop_extra_early)
        if chain:
            chain(guard)
    return patch


def _three(m, monkeypatch, kinds, **kw):
    """v3、ref (8ddcef1)、v2e (v2) 各跑一次同一場。"""
    new = T._run_meeting(m, monkeypatch, kinds, **kw)
    ref = V._ref(m, monkeypatch, kinds, **kw)
    v2e = T._run_meeting(m, monkeypatch, kinds, patch=_v2patch(kw.pop("patch", None)), **kw)
    return new, ref, v2e


_same = V._same


def _notes(chain=None):
    """記下每次 note_backfill_verdict 收到的判斷 (照呼叫順序) 和當時 extra_backfill_allowed 的值。"""
    log = []

    def patch(guard):
        real = guard.note_backfill_verdict

        def note(v):
            real(v)
            log.append((v, guard.extra_backfill_allowed()))
        guard.note_backfill_verdict = note
        if chain:
            chain(guard)
    return log, patch


# =====================================================================================================================
# 請看 1：雙條件的正確性 (佐證旗標＝這場累計、不會清；每補一片先看 allowed())
# =====================================================================================================================

@pytest.mark.parametrize("lang", LANGS)
def test_p1_basic_two_conditions(m, monkeypatch, lang):
    """西文／英文會議開頭 6 片被標 ja／ko (前 2 片補比對就判外語) → 多記的 4 片照補 (7 次＝v2)；
    日／韓文會議記滿 6 片後觸發片判外語 (底噪幻覺短句) → 前 2 片判支援、沒有佐證 → 多記的不補 (3 次＝8ddcef1，P230 中1 修好)。"""
    kinds = [JUNK[lang]] * 6 + ["en_es"]
    new, ref, v2e = _three(m, monkeypatch, kinds)
    assert new.per_slice[6] == v2e.per_slice[6] == 7 and ref.per_slice[6] == 3
    assert _same(new, v2e)
    log, patch = _notes()
    kinds = [REAL[lang]] * 6 + ["en_halluc"]
    new = T._run_meeting(m, monkeypatch, kinds, patch=patch)
    ref = V._ref(m, monkeypatch, kinds)
    if lang == "en":       # 英文會議被標 ko：前 2 片判外語 → 多記的照補、開頭 6 段換成英文
        assert new.per_slice[6] == 7 and [v for v, _ in log] == ["foreign"] * 6 and new.live_segs[:6] == [T.EN] * 6
    else:
        assert new.per_slice[6] == 3 and log == [("ok", False), ("ok", False)] and _same(new, ref)


@pytest.mark.parametrize("lang", LANGS)
def test_p1_regular_defer_en_first_two_whisper_spanish_opens(m, monkeypatch, lang):
    """前 2 片是一般 defer 的 en 片、Whisper 寫西文 (判外語) → 2 片判外語旗標打開 (12-21 低1 修法：1 片不夠)，多記的 4 片照補 (＝v2)。"""
    kinds = ["en_es"] * 2 + [ES_JK[lang]] * 4 + ["en_es"]
    log, patch = _notes()
    new = T._run_meeting(m, monkeypatch, kinds, patch=patch)
    v2e = T._run_meeting(m, monkeypatch, kinds, patch=_v2patch())
    assert new.per_slice[6] == 7 and _same(new, v2e)
    assert log[:2] == [("foreign", False), ("foreign", True)] and len(log) == 6
    assert new.early_at == 6 and new.live_segs[2:6] == [T.ES_WH] * 4


@pytest.mark.parametrize("lang", LANGS)
def test_p1_first_two_npu_unavailable_blocks_extras(m, monkeypatch, lang):
    """提醒：前 2 片補比對時 NPU 不能用 (沒有判斷，note 沒被呼叫) → 沒有佐證，多記的片丟掉不叫 Whisper＝8ddcef1 (v2 會補 4 片)。
    外語模式成立晚 (v2 在觸發片當場成立)。"""
    fail = {"ja": "ja_fail", "ko": "ko_fail", "en": "ko_fail"}[lang]
    body = JUNK[lang]
    kinds = [fail] * 2 + [body] * 4 + ["en_es"] * 3
    log, patch = _notes()
    new = T._run_meeting(m, monkeypatch, kinds, patch=patch)
    ref = V._ref(m, monkeypatch, kinds)
    v2e = T._run_meeting(m, monkeypatch, kinds, patch=_v2patch())
    assert log == [] and new.per_slice[6] == 3 and v2e.per_slice[6] == 7
    assert _same(new, ref)
    assert v2e.early_at == 6 and (new.early_at is None or new.early_at > 6)


@pytest.mark.parametrize("lang", LANGS)
def test_p1_prior_trigger_foreign_vote_is_not_evidence(m, monkeypatch, lang):
    """提醒 (b 該成立沒成立)：西文會議開頭是真的招呼 (日／韓 early 判支援；英文＝一般 defer 判支援)，第 3 片標 en 的西文是觸發片、
    判外語 (投 1 票外語)；之後 4 片西文被標 ja／ko (多記的)，再來一片觸發片判外語。觸發片的票不是「補比對」，不算佐證
    → 第二個觸發片的多記片照樣丟 (1 次＝8ddcef1；v2 5 次、外語模式在這片成立)。"""
    kinds = [GREET[lang]] * 2 + ["en_es"] + [ES_JK[lang]] * 4 + ["en_es"] * 3
    new, ref, v2e = _three(m, monkeypatch, kinds)
    assert new.per_slice[2] == 3 and new.per_slice[7] == 1 and v2e.per_slice[7] == 5
    assert _same(new, ref)
    assert v2e.early_at == 7 and new.early_at is not None and new.early_at > 7
    assert any(lg == "foreign" for _t, lg in new.guard._memory._items) and not new.guard.extra_backfill_allowed()


# P231 低1：12-21 PC 修 (佐證要 EXTRA_BACKFILL_MIN_FOREIGN＝2 片判外語)，strict xfail 拿掉
@pytest.mark.parametrize("opener", ["en_halluc", "jk_halluc", "jk_tr"])
@pytest.mark.parametrize("lang", ["ja", "ko"])
def test_p1_low1_one_foreign_opener_reopens_mid1(m, monkeypatch, lang, opener):
    """日／韓文會議：開頭第 1 片是底噪 (標 en 一般 defer，或標 ja／ko early) Whisper 寫「Thank you for watching.」，或真日／韓文被 Whisper
    寫成英文翻譯 → 補比對判外語 → 旗標打開 (這場累計不清)。之後記滿 6 片、觸發片判外語 (口音英文) → 多記的 4 片照補。"""
    first = {"en_halluc": "en_halluc", "jk_halluc": f"{lang}_halluc", "jk_tr": f"{lang}_tr"}[opener]
    kinds = [first] + [lang] * 5 + ["en_acc"]
    new, ref = T._run_meeting(m, monkeypatch, kinds), V._ref(m, monkeypatch, kinds)
    assert new.refine == ref.refine and new.final == ref.final        # 結果一樣 (多補的片都判支援、不投票)
    assert new.per_slice[6] == ref.per_slice[6] == 3                  # 期望：佐證不該只靠開頭一片 (實際 7 次)


@pytest.mark.parametrize("opener", ["en_halluc", "en_acc"])
def test_p1_low1_english_meeting_same_opener_is_useful(m, monkeypatch, opener):
    """對照 (英文輸入)：英文會議被標 ko 時，同樣的開頭 (底噪幻覺、口音英文) 打開旗標也沒差：前 2 片本來就判外語，多記的照補 (＝v2)。"""
    kinds = [opener] + ["ko_en"] * 5 + ["en_acc"]
    new, _ref, v2e = _three(m, monkeypatch, kinds)
    assert new.per_slice[6] == 7 and _same(new, v2e)


@pytest.mark.parametrize("lang", LANGS)
def test_p1_order_of_first_two_does_not_matter(m, monkeypatch, lang):
    """同一波裡前 DEFER_MAX 片 (一片判支援、一片判外語) 的順序對調：pending 照記下順序，前 2 片一定排在多記的前面。
    12-21 低1 修法 (佐證要 2 片)：只有 1 片判外語 → 兩種順序都不補多記的 (觸發片 3 次＝8ddcef1)，結果相同。"""
    ok = GREET[lang]
    bad = {"ja": "ja_es", "ko": "ko_es", "en": "ko_en"}[lang]
    body = [ES_JK[lang] if lang != "en" else "ko_en"] * 4 + ["en_es"]
    a = T._run_meeting(m, monkeypatch, [ok, bad] + body)
    b = T._run_meeting(m, monkeypatch, [bad, ok] + body)
    assert a.per_slice[6] == b.per_slice[6] == 3
    assert a.early_at == b.early_at and a.wtext[2:6] == b.wtext[2:6] == [None] * 4
    assert [i for i in a.refine if i >= 2] == [i for i in b.refine if i >= 2]   # 前 2 片換位置，選片跟著那片走


@pytest.mark.parametrize("lang", LANGS)
def test_p1_allowed_rechecked_per_item_within_wave(m, monkeypatch, lang):
    """每補一片前才看 allowed()：第一波開始時旗標還是 False，前 2 片判外語後同一波的多記片就補 (改成整波開始前看一次的話一片都不補)。
    12-21 低1 修法：第 1 片判外語後還不夠 (False)，第 2 片後 True。"""
    log, patch = _notes()
    kinds = [JUNK[lang]] * 6 + ["en_es"]
    new = T._run_meeting(m, monkeypatch, kinds, patch=patch)
    assert [a for _v, a in log] == [False] + [True] * 5 and new.per_slice[6] == 7


@pytest.mark.parametrize("lang", LANGS)
def test_p1_aeba900_ok_early_noted_but_no_vote(m, monkeypatch, lang):
    """和 aeba900 (開頭日韓片判支援不投票) 的交互：判支援的 early 片照樣 note("ok") (不影響旗標)，不投票、不留 Whisper 文字；
    判外語的才投票。英文輸入 (英文會議被標 ko)：判外語、投票。"""
    log, patch = _notes()
    kinds = [REAL[lang]] * 2 + ["en"]
    new = T._run_meeting(m, monkeypatch, kinds, patch=patch)
    votes = [lg for _t, lg in new.guard._memory._items]
    if lang == "en":
        assert [v for v, _ in log] == ["foreign", "foreign"] and votes.count("foreign") == 2 and new.wtext[:2] == [T.EN] * 2
    else:
        assert log == [("ok", False), ("ok", False)] and votes == ["ok"] and new.wtext[:2] == [None, None]


@pytest.mark.parametrize("lang", LANGS)
def test_p1_second_wave_uses_first_wave_evidence(m, monkeypatch, lang):
    """旗標這場累計：第一波 (觸發片是真英文、判支援) 的前 2 片判外語 (英文會議被標 ko) → 旗標打開，第二波 (全部是多記的)
    遇到判外語的觸發片時一開始就 allowed；日／韓文會議第一波判支援 → 旗標沒開，第二波多記的不補 (只有觸發片 1 次)。"""
    early = REAL[lang]
    kinds = [early, early, "en"] + [early] * 4 + ["en_halluc"] + ["en"] * 2
    log, patch = _notes()
    new = T._run_meeting(m, monkeypatch, kinds, patch=patch)
    if lang == "en":
        assert log[:2] == [("foreign", False), ("foreign", True)] and len(log) == 6 and all(a for _v, a in log[1:])
        assert new.per_slice[7] == 5
    else:
        assert log == [("ok", False), ("ok", False)] and new.per_slice[7] == 1


# =====================================================================================================================
# 請看 2：「最差＝8ddcef1」：隨機逐場比 (v3 vs ref、v2e)
# =====================================================================================================================

HEAD3 = ["ja", "ko", "ko_es", "ja_es", "ko_en", "ja_en", "ko_ms", "ja_tr", "ko_tr", "en", "en_es", "en_halluc", "en_short",
         "ja_fail", "ko_fail", "ja_blank", "ko_blank", "ja_halluc", "ko_halluc"]
BODY3 = ["en", "ja", "ko", "zh", "ko_es", "ja_es", "en_es", "en_short", "en_blank", "en_half", "en_cjk", "en_fail", "en_halluc",
         "en_acc", "zh_es", "yue_en", "en_ms", "en_ar", "ko_en", "ko_ms", "ja_tr", "ko_fail", "ko_blank"]


def _rand3(rnd):
    """隨機一場：開頭 0～8 片 (HEAD3：真日／韓文、被標 ja／ko 的西文／英文／馬來文、底噪、NPU 不能用、英文招呼…)，之後 1～14 片 (BODY3)；
    片長 6～12 s、一成二的機會空 30～70 s (讓多記的片過 TTL)；兩成場次後段 tail_only。"""
    kinds = [rnd.choice(HEAD3) for _ in range(rnd.randint(0, 8))] + [rnd.choice(BODY3) for _ in range(rnd.randint(1, 14))]
    times, t = [], 0.0
    for _ in kinds:
        times.append(round(t, 3))
        t += rnd.uniform(30.0, 70.0) if rnd.random() < 0.12 else rnd.uniform(6.0, 12.0)
    tail_from = rnd.randrange(len(kinds)) if rnd.random() < 0.2 else None
    return kinds, times, tail_from


def _later(a, b):
    """外語模式成立的片 a 比 b 晚 (None＝沒成立＝最晚)。"""
    return (a if a is not None else 10 ** 6) > (b if b is not None else 10 ** 6)


def test_p2_random_worst_is_8ddcef1(m, monkeypatch):
    """400 場隨機 (SEED_V3)，每場 v3／ref／v2e 各跑一次：
    - 每片 Whisper 次數 ≤ max(ref, v2e)；
    - v3 交出多記的片 (有補) 時觸發片一定判外語、補之前已有佐證；
    - 觸發片判外語時沒有多記的片待補 (或根本沒有判外語的觸發片) 的場次：v3＝ref＝v2e 每片完全相同；
    - 沒有一場 v3 的外語模式比 ref 和 v2e 都晚，即時稿／高精度稿選片／Whisper 文字一定等於 ref 或 v2e 其中之一。"""
    g = m.g
    rnd = random.Random(SEED_V3)
    stats = {"same_all": 0, "eq_v2": 0, "eq_ref": 0, "both": 0}
    for _ in range(N_V3):
        kinds, times, tail_from = _rand3(rnd)
        nlog, npatch = _notes()
        tlog, tpatch = V._tracker(g, chain=npatch)
        new = T._run_meeting(m, monkeypatch, kinds, times=times, tail_from=tail_from, patch=tpatch)
        ref = V._ref(m, monkeypatch, kinds, times=times, tail_from=tail_from)
        v2e = T._run_meeting(m, monkeypatch, kinds, times=times, tail_from=tail_from, patch=_v2patch())
        for i, c in enumerate(new.per_slice):
            assert c <= max(ref.per_slice[i], v2e.per_slice[i]), (kinds, i)
        foreign_with_extra = [i for i, v, n in tlog["drop"] if v == "foreign" and n]
        if not foreign_with_extra:
            stats["same_all"] += 1
            assert _same(new, ref) and _same(new, v2e), kinds
            continue
        assert not (_later(new.early_at, ref.early_at) and _later(new.early_at, v2e.early_at)), kinds
        eq_v2, eq_ref = _same(new, v2e), _same(new, ref)
        stats["eq_v2"] += eq_v2 and not eq_ref
        stats["eq_ref"] += eq_ref and not eq_v2
        stats["both"] += eq_v2 and eq_ref
        for f in ("live_segs", "refine", "final"):
            assert getattr(new, f) in (getattr(ref, f), getattr(v2e, f)), (kinds, f)
    assert stats["same_all"] >= 150 and stats["eq_v2"] >= 20 and stats["eq_ref"] >= 20, stats


# =====================================================================================================================
# 請看 3：取捨那格 (西文會議開頭是真的招呼) 和其他會被 (b) 擋的常見開頭
# =====================================================================================================================

OPENINGS = {
    # 被擋 (前 2 片沒有判外語的)：
    "greet2": lambda L: [GREET[L]] * 2,                                          # 取捨那格：真日／韓文招呼；英文＝一般 defer 判支援
    "blank_en": lambda L: [{"ja": "ja_blank", "ko": "ko_blank", "en": "ko_blank"}[L], "en"],   # 底噪 (Whisper 空字串) ＋一句英文
    "short_en": lambda L: ["en_short", GREET[L]],                               # 一兩個英文字 (看不出來) ＋招呼
    "fail2": lambda L: [{"ja": "ja_fail", "ko": "ko_fail", "en": "ko_fail"}[L]] * 2,   # NPU 不能用
    # 不擋 (前 2 片有判外語的)：
    "greet_junk": lambda L: [GREET[L], ES_JK[L]],                              # 第 1 片真的招呼、第 2 片西文亂碼
    "halluc_en": lambda L: ["en_halluc", GREET[L]],                            # 底噪 Whisper 幻覺 (判外語，碰巧打開)
}
BLOCKED = {"greet2", "blank_en", "short_en", "fail2", "greet_junk", "halluc_en"}   # 12-21 低1 修法：只有 1 片判外語也擋 (＝8ddcef1)


@pytest.mark.parametrize("opening", list(OPENINGS))
@pytest.mark.parametrize("lang", LANGS)
def test_p3_openings_blocked_fall_back_to_8ddcef1_only(m, monkeypatch, lang, opening):
    """西文會議：開頭 2 片 (OPENINGS) 之後 4 片西文被標 ja／ko (多記的)、1 片標 en 的西文 (觸發片)、再 3 片被標 ja／ko 的西文。
    被擋的開頭：v3＝ref 逐片相同 (只退回 8ddcef1、不更差)，觸發片 3 次 (v2 7 次)；不擋的：v3＝v2e。"""
    kinds = OPENINGS[opening](lang) + [ES_JK[lang]] * 4 + ["en_es"] + [ES_JK[lang]] * 3
    new, ref, v2e = _three(m, monkeypatch, kinds)
    assert v2e.per_slice[6] == 7
    if opening in BLOCKED:
        assert _same(new, ref) and new.per_slice[6] == 3
        assert not _later(v2e.early_at, ref.early_at)
    else:
        assert _same(new, v2e) and new.per_slice[6] == 7


# =====================================================================================================================
# 請看 4：R3 (TTL 用觸發片叫 Whisper 之前的時間)
# =====================================================================================================================

def _drive0(m, monkeypatch, kinds, arrive, whisper_sec=2.7, load_sec=0.0, start=0.0, guard_cls=None, patch=None):
    """同 P230 的 _drive (處理時間＝guard 的時鐘)，另外可以從負的時間開始 (start)、換 guard 類別。"""
    g = m.g
    fakes = T._Fakes(kinds)
    clock, loaded = [start], [False]
    real = fakes.whisper

    def wh(audio, language=None, **kw):
        if not loaded[0]:
            clock[0] += load_sec
            loaded[0] = True
        clock[0] += whisper_sec
        return real(audio, language, **kw)
    fakes.whisper = wh
    with monkeypatch.context() as mp:
        T._install(mp, fakes)
        guard = (guard_cls or T._guard_cls(g, "new"))(clock=lambda: clock[0])
        if patch:
            patch(guard)
        per = []
        for i in range(len(kinds)):
            clock[0] = max(clock[0], arrive[i])
            n0 = len(fakes.whisper_calls)
            V._feed(m, guard, fakes, i)
            per.append(len(fakes.whisper_calls) - n0)
    return types.SimpleNamespace(per=per, guard=guard, calls=fakes.whisper_calls)


@pytest.mark.parametrize("lang", LANGS)
def test_p4_boundary_exactly_90s_with_reload(m, monkeypatch, lang):
    """觸發片要重載 Whisper (5.5 s)：第 3 個記下的片 (多記的) 在觸發片叫 Whisper 之前剛好 90.0 s 記下 → 照補 (v3 用叫之前的時間，
    v2 會看到 93.7 s 而丟)；90.5 s → 丟。這片 7 次／6 次。"""
    kinds = [JUNK[lang]] * 6 + ["zh_es"] * 3 + ["en_es"]
    base = [(i + 1) * 9.5 for i in range(9)]
    for gap, kept in ((90.0, True), (90.5, False)):
        arrive = base + [base[2] + gap]
        run = _drive0(m, monkeypatch, kinds, arrive, whisper_sec=2.7, load_sec=5.5)
        assert (2 in run.calls) is kept and run.per[9] == (7 if kept else 6), gap


@pytest.mark.parametrize("lang", LANGS)
def test_p4_trigger_time_zero_is_used_not_treated_as_missing(m, monkeypatch, lang):
    """t_trig＝0.0 (時鐘從負的開始，觸發片叫 Whisper 前剛好 0.0)：0.0 要照傳進 take_pending (不是「沒給」)。多記的片在 -89.0 記下：
    用 0.0 算 89 s → 照補；如果 0.0 被當成沒給、改看 Whisper 之後的時鐘 (5.5＋2.7) → 97.2 s 會丟。"""
    kinds = [JUNK[lang]] * 3 + ["en_es"]
    arrive = [-100.0, -95.0, -89.0, 0.0]
    run = _drive0(m, monkeypatch, kinds, arrive, whisper_sec=2.7, load_sec=5.5, start=-100.0)
    assert run.per[3] == 4 and 2 in run.calls


@pytest.mark.parametrize("how", ["none", "absent"])
@pytest.mark.parametrize("lang", LANGS)
def test_p4_guard_without_now_falls_back_to_clock_after_whisper(m, monkeypatch, lang, how):
    """guard 沒有 now (例如舊的或簡化的 guard；none＝屬性是 None，absent＝根本沒有這個屬性)：t_trig＝None →
    _backfill_deferred_probes(lang_guard, None) → take_pending() 看現在的時鐘 (觸發片 Whisper 之後)＝v2 的行為，不丟例外。
    90.0 s 邊界 + 重載 5.5 s → 丟。"""
    base = T._guard_cls(m.g, "new")
    if how == "none":
        class NoNow(base):
            now = None
    else:
        class NoNow(base):
            def __getattribute__(self, name):
                if name == "now":
                    raise AttributeError(name)
                return super().__getattribute__(name)
    kinds = [JUNK[lang]] * 6 + ["zh_es"] * 3 + ["en_es"]
    base = [(i + 1) * 9.5 for i in range(9)]
    arrive = base + [base[2] + 90.0]
    run = _drive0(m, monkeypatch, kinds, arrive, whisper_sec=2.7, load_sec=5.5, guard_cls=NoNow)
    assert 2 not in run.calls and run.per[9] == 6


@pytest.mark.parametrize("lang", LANGS)
def test_p4_take_wrappers_receive_trigger_time(m, monkeypatch, lang):
    """測試裡包 take_pending 的函式要接參數：P230 _tracker 的 take(*a) 收到的就是觸發片叫 Whisper 前的時間 (不是 Whisper 之後的)。"""
    seen = []

    def spy(guard):
        real = guard.take_pending

        def take(*a):
            seen.append(a)
            return real(*a)
        guard.take_pending = take
    log, tpatch = V._tracker(m.g, chain=spy)
    kinds = [JUNK[lang]] * 6 + ["en_es"]
    arrive = [(i + 1) * 9.5 for i in range(7)]
    run = _drive0(m, monkeypatch, kinds, arrive, whisper_sec=2.7, load_sec=5.5, patch=tpatch)
    assert seen == [(arrive[6],)] and log["take"] == [(6, 4)] and run.per[6] == 7


# =====================================================================================================================
# 請看 5：R6 上限
# =====================================================================================================================

def _guard_module(monkeypatch, value):
    """另載一份 sv_lang_guard (不動 sys.modules 裡那份) 看 PI5_SV_EARLY_DEFER_MAX。"""
    if value is None:
        monkeypatch.delenv("PI5_SV_EARLY_DEFER_MAX", raising=False)
    else:
        monkeypatch.setenv("PI5_SV_EARLY_DEFER_MAX", value)
    spec = importlib.util.spec_from_file_location("sv_lang_guard_p231_env", str(T.CD / "sv_lang_guard.py"))
    mod = importlib.util.module_from_spec(spec)
    monkeypatch.syspath_prepend(str(T.CD))
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize("value,expect", [
    (None, 6), ("0", 2), ("1", 2), ("2", 2), ("5", 5), ("6", 6), ("7", 6), ("100", 6), ("abc", 6), ("", 6),
    (chr(0xFF12), 2), (chr(0xFF15), 5), (chr(0xFF17), 6), (chr(0xFF11) + chr(0xFF10) + chr(0xFF10), 6)],
    ids=["unset", "0", "1", "2", "5", "6", "7", "100", "abc", "empty", "fw2", "fw5", "fw7", "fw100"])
def test_p5_env_values_with_cap(monkeypatch, value, expect):
    """0／1／2 → 2；5 → 5；6／7／100 → 6 (上限)；abc／空字串 → 6；全形數字 (chr(0xFF1x)) int() 也收：全形 2→2、全形 5→5、全形 7→6、全形 100→6。"""
    assert _guard_module(monkeypatch, value).EARLY_DEFER_MAX == expect


@pytest.mark.parametrize("value", ["7", "100", chr(0xFF17)], ids=["7", "100", "fw7"])
@pytest.mark.parametrize("lang", LANGS)
def test_p5_cap_bounds_trigger_calls(m, monkeypatch, lang, value):
    """設 7／100／全形 7 時 (實際 6)：外語會議開頭 10 片被標 ja／ko，觸發片判外語最多同步 7 次 Whisper (v2 設 100 時 11 次)。"""
    mod = _guard_module(monkeypatch, value)
    m2 = types.SimpleNamespace(vp=m.vp, g=mod, su=m.su)
    kinds = [JUNK[lang]] * 10 + ["en_es"]
    run = T._run_meeting(m2, monkeypatch, kinds, step=3.0)
    assert run.per_slice[10] == 7 and 7 * 2.7 < 30.0


@pytest.mark.parametrize("lang", LANGS)
def test_p5_env_2_flag_is_inert(m, monkeypatch, lang):
    """設 2：沒有多記的片，旗標 (b) 不起作用 → 旗標強制 True／False 和預設逐片相同，也和 ref 相同 (日／韓／英各一場判外語的觸發片)。"""
    mod = _guard_module(monkeypatch, "2")
    m2 = types.SimpleNamespace(vp=m.vp, g=mod, su=m.su)
    for kinds in ([JUNK[lang]] * 6 + ["en_es"] * 2, [REAL[lang]] * 6 + ["en_halluc", "en"], ["en_halluc"] + [REAL[lang]] * 5 + ["en_acc"]):
        a = T._run_meeting(m2, monkeypatch, kinds)
        b = T._run_meeting(m2, monkeypatch, kinds, patch=_v2patch())
        c = T._run_meeting(m2, monkeypatch, kinds, patch=lambda gd: setattr(gd, "extra_backfill_allowed", lambda: False))
        r = V._ref(m, monkeypatch, kinds)
        assert _same(a, b) and _same(a, c) and _same(a, r), kinds


def test_p5_env_2_random_same_as_ref(m, monkeypatch):
    """設 2 (另載的模組，走環境變數那條) 和 ref 逐場相同 (SEED_ENV3，150 場，_rand3：含底噪、NPU 不能用、英文招呼的開頭)。"""
    mod = _guard_module(monkeypatch, "2")
    m2 = types.SimpleNamespace(vp=m.vp, g=mod, su=m.su)
    rnd = random.Random(SEED_ENV3)
    for _ in range(N_ENV3):
        kinds, times, tail_from = _rand3(rnd)
        a = T._run_meeting(m2, monkeypatch, kinds, times=times, tail_from=tail_from)
        b = V._ref(m, monkeypatch, kinds, times=times, tail_from=tail_from)
        assert _same(a, b), kinds


# =====================================================================================================================
# 請看 6：R11 外層 finally 的 take_pending() 和切片 worker 的交錯
# =====================================================================================================================

def _finally_code():
    """meeting_minutes._pipeline_worker 外層 finally 裡的 `if job_guard is not None:` (設 tail_only、take_pending、清 self._lang_guard)。"""
    fn = T._pipeline_fn()
    for node in ast.walk(fn):
        if isinstance(node, ast.If) and ast.unparse(node.test) == "job_guard is not None" \
                and any("tail_only" in ast.unparse(s) for s in node.body):
            return compile(T._seg(node), "<meeting_minutes outer finally>", "exec")
    raise AssertionError("找不到外層 finally 的 job_guard 區塊")


def _run_finally(guard):
    """照原始碼執行 finally 那段 (self._lang_guard 已是別的 guard → 不起 stt-hold-reset 執行緒)。"""
    exec(_finally_code(), {"job_guard": guard, "self": types.SimpleNamespace(_lang_guard=object()), "threading": threading})


def test_p6_thread_map_static():
    """以 f6bf072 為準 (靜態檢查)：
    - 切片 worker：_chunk_stt_worker (協程) 用 asyncio.to_thread(speech_to_text_live, …, lang_guard=lang_guard) 在 worker 執行緒跑一片
      (defer／drop_extra_early／_backfill_deferred_probes／decide 都在這裡)；一次一片。
    - 外層 finally：_pipeline_worker (協程，事件迴圈執行緒) 的 finally，設 job_guard.tail_only = True 之後 job_guard.take_pending()。
    - 正常路徑：finally 之前已經 await wait_for_tail (等切片 worker 做完，或 TAIL_IDLE_SEC 30 s 沒進展才放棄)。
    - 取消路徑：cancel_current_job 取消 _chunk_worker_task 和 _current_task，不等 to_thread 的執行緒 → finally 可能在 worker 還在
      speech_to_text_live 裡 (尾端在途的片、補比對到一半) 時執行。"""
    src = T.MM_SRC
    fn_src = T._seg(T._pipeline_fn())
    assert re.search(r"async def _chunk_stt_worker\(\):.*?await asyncio\.to_thread\(\s*speech_to_text_live", fn_src, re.S)
    fin = fn_src[fn_src.index("if job_guard is not None:"):][:700]
    assert fin.index("job_guard.tail_only = True") < fin.index("job_guard.take_pending()")
    assert "await wait_for_tail(chunk_worker_done" in fn_src
    cancel = src[src.index("def cancel_current_job"):][:3500]
    assert "self._chunk_worker_task.cancel()" in cancel and "self._current_task.cancel()" in cancel


def _setup_meeting(m, monkeypatch, kinds, n_before, clock=None):
    fakes = T._Fakes(kinds)
    T._install(monkeypatch, fakes)
    guard = m.g.ForeignLangGuard(clock=clock or (lambda: 0.0))
    outs = [V._feed(m, guard, fakes, i) for i in range(n_before)]
    return fakes, guard, outs


def _pause_whisper_at(monkeypatch, fakes, idx):
    """切片 worker 執行緒叫到第 idx 片的 Whisper 時停下 (Event)，等主執行緒放行。"""
    at, go = threading.Event(), threading.Event()
    real = fakes.whisper

    def wh(audio, language=None, **kw):
        if int(audio[0]) == idx and threading.current_thread().name == "p230-slice":
            at.set()
            assert go.wait(WAIT)
        return real(audio, language, **kw)
    fakes.whisper = wh
    T._install(monkeypatch, fakes)          # _install 綁的是當時的 fakes.whisper，換過要重裝
    return at, go


@pytest.mark.parametrize("pause_at", [0, 3], ids=["first_slot", "extra"])
@pytest.mark.parametrize("lang", LANGS)
def test_p6_finally_while_worker_mid_backfill(m, monkeypatch, lang, pause_at):
    """真的會發生 (取消路徑)：worker 已 take_pending、正在補第 pause_at 片的 Whisper 時，finally 設 tail_only＋take_pending()。
    finally 拿到空的 (worker 手上的那批不受影響)：補完的片和沒 finally 時一樣 (每片一次、不掉片、不補兩次、沒有例外)，最後 _pending 空。"""
    kinds = [JUNK[lang]] * 6 + ["en_es"]
    fakes, guard, _ = _setup_meeting(m, monkeypatch, kinds, 6)
    at, go = _pause_whisper_at(monkeypatch, fakes, pause_at)
    th, box = V._start(lambda: V._feed(m, guard, fakes, 6))
    assert at.wait(WAIT)
    _run_finally(guard)
    assert guard.tail_only and guard._pending == []
    go.set()
    out = V._join(th, box)
    assert sorted(fakes.whisper_calls) == list(range(7)) and len(set(fakes.whisper_calls)) == 7
    assert guard._pending == [] and out.get("use") == "whisper" and guard.foreign_mode()


@pytest.mark.parametrize("lang", LANGS)
def test_p6_finally_during_trigger_whisper_discards_pending(m, monkeypatch, lang):
    """真的會發生 (取消路徑)：worker 在觸發片自己的 Whisper 裡時 finally 先把記下的 6 片丟掉 → worker 回來 drop_extra_early／take_pending
    都是空的，只投觸發片 1 票；丟掉的片 sv_out 留著 probe_deferred、沒有 Whisper 文字。沒有例外、沒有片留在 _pending。"""
    kinds = [JUNK[lang]] * 6 + ["en_es"]
    fakes, guard, outs = _setup_meeting(m, monkeypatch, kinds, 6)
    at, go = _pause_whisper_at(monkeypatch, fakes, 6)
    th, box = V._start(lambda: V._feed(m, guard, fakes, 6))
    assert at.wait(WAIT)
    _run_finally(guard)
    go.set()
    V._join(th, box)
    assert fakes.whisper_calls == [6] and guard._pending == []
    assert all(o.get("probe_deferred") and "wtext" not in o for o in outs)
    assert [lg for _t, lg in guard._memory._items] == ["foreign"]


@pytest.mark.parametrize("prior", [0, 3], ids=["first", "extra"])
@pytest.mark.parametrize("lang", LANGS)
def test_p6_defer_past_tail_check_appends_after_finally(m, monkeypatch, lang, prior):
    """原本 (提醒 R4)：worker 的 defer 已過 tail_only 檢查 (停在同一行後面的 foreign_mode())，finally 這時設 tail_only＋take_pending
    → worker 回來 append 到 finally 換上的新 list，這片 (含音訊) 留在 _pending 到下一場。
    12-21 PC 修 (_pending_lock)：defer 整段在鎖裡，finally 的 take_pending 要等它記完才拿得到鎖 → 一起取走，_pending 清乾淨。"""
    kinds = [REAL[lang]] * (prior + 1)
    fakes, guard, _ = _setup_meeting(m, monkeypatch, kinds, prior)
    in_fm, go = threading.Event(), threading.Event()
    real_fm = guard.foreign_mode

    def fm():
        if threading.current_thread().name == "p230-slice" and sys._getframe(1).f_code.co_name == "defer":
            in_fm.set()
            assert go.wait(WAIT)
        return real_fm()
    guard.foreign_mode = fm
    th, box = V._start(lambda: V._feed(m, guard, fakes, prior))
    assert in_fm.wait(WAIT)
    fin_done = threading.Event()
    fin = threading.Thread(target=lambda: (_run_finally(guard), fin_done.set()), daemon=True)
    fin.start()
    assert not fin_done.wait(0.3)                     # defer 拿著鎖：finally 的 take_pending 等著
    go.set()
    out = V._join(th, box)
    assert fin_done.wait(WAIT)
    assert out.get("probe_deferred") is True and guard._pending == []   # 記下的那片被 finally 一起取走，沒留到下一場
    assert fakes.whisper_calls == []


@pytest.mark.parametrize("lang", LANGS)
def test_p6_defer_between_finally_lines_sequential(m, monkeypatch, lang):
    """單一執行緒依序模擬：worker 的 defer 剛好落在 finally 的 take_pending() 之後 (tail_only 已設) → defer 回 False，沒有片留下。
    (finally 兩行對調的話：take 之後 tail_only 還是 False，defer 成功，音訊留到下一場。)"""
    fakes, guard, _ = _setup_meeting(m, monkeypatch, [REAL[lang]] * 3, 2)
    lab = T.KINDS[REAL[lang]][0]
    real_take = guard.take_pending
    res = {}

    def take(*a):
        out = real_take(*a)
        res["defer"] = guard.defer(V.AUDIO, lab, "late", {}, early=True)     # worker 剛好在這時 defer
        return out
    guard.take_pending = take
    _run_finally(guard)
    assert res["defer"] is False and guard._pending == []


@pytest.mark.parametrize("lang", LANGS)
def test_p6_finally_inside_drop_extra_early_theoretical(m, monkeypatch, lang):
    """原本只在理論上：worker 的 drop_extra_early 正在算 keep 時 finally take_pending() → 回傳負數、finally 的丟棄被蓋掉。
    12-21 PC 修 (_pending_lock)：drop_extra_early 整段在鎖裡，finally 的 take_pending 等它做完 (回傳 4＝丟掉 4 片多記的)。
    之後 finally 的 take 和 worker 補比對的 take 誰先拿到鎖都可以：前 2 片只會被補一次或被 finally 丟掉，不掉、不重複、沒有例外，最後 _pending 空。"""
    g = m.g
    kinds = [JUNK[lang]] * 6 + ["en"]
    fakes, guard, _ = _setup_meeting(m, monkeypatch, kinds, 6)
    last = guard._pending[-1]
    in_drop, go = threading.Event(), threading.Event()
    real_is_extra = g._is_extra

    def is_extra(it):
        if it is last and threading.current_thread().name == "p230-slice" and sys._getframe(1).f_code.co_name == "drop_extra_early":
            in_drop.set()
            assert go.wait(WAIT)
        return real_is_extra(it)
    monkeypatch.setattr(g, "_is_extra", is_extra)
    ret = []
    real_drop = guard.drop_extra_early
    guard.drop_extra_early = lambda *a: ret.append(real_drop(*a)) or ret[-1]
    th, box = V._start(lambda: V._feed(m, guard, fakes, 6))
    assert in_drop.wait(WAIT)
    fin_done = threading.Event()
    threading.Thread(target=lambda: (_run_finally(guard), fin_done.set()), daemon=True).start()
    assert not fin_done.wait(0.3)                                         # drop 拿著鎖：finally 等著
    go.set()
    V._join(th, box)
    assert fin_done.wait(WAIT)
    assert ret == [4] and guard._pending == []
    assert sorted(fakes.whisper_calls) in ([6], [0, 1, 6])               # finally 先拿到＝丟掉前 2 片；worker 先拿到＝補一次


# =====================================================================================================================
# 請看 7：PC 改過的斷言放掉的意圖 (原版 3e62cb6／6c26e45 在 mktemp 複本跑的結果在報告)
# =====================================================================================================================

@pytest.mark.parametrize("lang", LANGS)
def test_p7_r3_intent_trigger_whisper_time_no_longer_shrinks_ttl(m, monkeypatch, lang):
    """P230 test_p3_ttl_includes_trigger_whisper_time 被 PC 改成 cold 也 7 次之後，原本的意圖 (TTL 有沒有被觸發片的 Whisper 時間吃掉)
    改成這裡直接量：觸發片重載 0／5.5／30 s，85.5 s 和 90.0 s 的片照補、90.5 s 的照丟 (TTL 和觸發片 Whisper 時間無關)。"""
    kinds = [JUNK[lang]] * 6 + ["zh_es"] * 3 + ["en_es"]
    base = [(i + 1) * 9.5 for i in range(9)]
    for load in (0.0, 5.5, 30.0):
        for gap, kept in ((85.5, True), (90.0, True), (90.5, False)):
            run = _drive0(m, monkeypatch, kinds, base + [base[2] + gap], whisper_sec=2.7, load_sec=load)
            assert (2 in run.calls) is kept, (load, gap)


@pytest.mark.parametrize("lang", LANGS)
def test_p7_second_wave_foreign_trigger_exact_counts(m, monkeypatch, lang):
    """P230 test_p4_second_wave_foreign_trigger 被 PC 改成日／韓只比 _same＋1 次；這裡補英文那格以外的精確值：
    第二波 v3 日／韓 1 次 (＝ref)、英文 5 次 (＝v2e)；外語模式成立的片也比。"""
    early = REAL[lang]
    kinds = [early, early, "en"] + [early] * 4 + ["en_halluc"] + ["en"] * 4
    new, ref, v2e = _three(m, monkeypatch, kinds)
    assert ref.per_slice[7] == 1 and v2e.per_slice[7] == 5
    assert new.per_slice[7] == (5 if lang == "en" else 1)
    assert new.early_at == (v2e.early_at if lang == "en" else ref.early_at)


# =====================================================================================================================
# 請看 8：其他 (duck typing、docstring 和行為)
# =====================================================================================================================

@pytest.mark.parametrize("missing", ["allowed", "note"])
@pytest.mark.parametrize("lang", LANGS)
def test_p8_duck_typed_guard_without_v3_methods_fails_closed(m, monkeypatch, lang, missing):
    """guard 沒有 extra_backfill_allowed → 多記的片一律丟 (fail closed)；有 allowed 但沒有 note_backfill_verdict → 旗標永遠不開，一樣一律丟。
    兩種都＝8ddcef1 的 Whisper 次數 (3 次)，不丟例外。"""
    attr = {"allowed": "extra_backfill_allowed", "note": "note_backfill_verdict"}[missing]
    kinds = [JUNK[lang]] * 6 + ["en_es"]
    run = T._run_meeting(m, monkeypatch, kinds, patch=lambda gd: setattr(gd, attr, None))
    assert run.per_slice[6] == 3


@pytest.mark.parametrize("lang", LANGS)
def test_p8_trigger_foreign_verdict_not_noted(m, monkeypatch, lang):
    """命名／docstring：note_backfill_verdict 只收補比對的片 (觸發片自己的判斷不記)；drop_extra_early 的 docstring 寫「判外語 (外語會議)
    才全部補」，v3 起還要 extra_backfill_allowed (見報告請看 8)。觸發片判外語、補比對的片都判支援 → 旗標沒開。"""
    log, patch = _notes()
    kinds = [REAL[lang]] * 2 + ["en_halluc"]
    run = T._run_meeting(m, monkeypatch, kinds, patch=patch)
    assert len(log) == 2 and run.guard._memory._items[-1][1] == "foreign"
    assert run.guard.extra_backfill_allowed() is (lang == "en")
