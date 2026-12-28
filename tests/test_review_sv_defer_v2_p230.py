"""P230 (localnote@mac，PC 暫編 P229，2026-12-21)：交叉審提案 sv-early-defer-more v2 (1f1d211＝7f03c40＋v2 patch) 的重現測試 (只報不修)。

審查對象：sv_lang_guard.py (EARLY_DEFER_MAX、_is_extra／seq、drop_extra_early、take_pending 的 TTL 只丟多記的片)、
voice_pipeline.py 觸發路徑 (先比對這片 → drop_extra_early → _backfill_deferred_probes → 這片 decide)。
報告：mac_reports/P230-localnote-sv-early-defer-v2-review.md。沒有 drop_extra_early (v2 沒套) 就整檔 skip。

做法：
- 切片迴圈 harness、假 sv_worker／stt_worker、假 config 沿用 test_review_sv_early_p228.py (P228，meeting_minutes 的
  錄音中／錄完補換用 ast 從原始碼取出 exec)。這裡另加幾種切片 (EXTRA_KINDS，只在測試期間加進 T.KINDS)。
- 「8ddcef1 對照」＝同一份 v2 程式把 sv_lang_guard.EARLY_DEFER_MAX 設成 DEFER_MAX (PC 原文的做法)；7f03c40 archive 複本的
  逐場比對在報告 (Mac 上另跑一次，測試執行時不呼叫 git)。
- 時間一律用注入的假時鐘 (guard 的 clock)，不 sleep。並行用 threading.Event 控制順序，每個 wait 都有 timeout=5。
- 環境變數用 monkeypatch.setenv／delenv；看 PI5_SV_EARLY_DEFER_MAX 時另載一份模組 (不動 sys.modules 裡那份)。
- 隨機：SEED_V2＝2301 (N_RAND＝300 場)、SEED_ENV＝2302 (100 場)。日文、韓文、英文輸入每一項都有 (ids 的 ja／ko／en)。
- 會失敗的 (中／低) 寫 strict xfail；不改 code_dispatcher/、hailo_whisper/、tools/e2e/ 和 PC 的測試檔。
- 字串：日文、韓文 (含全形標點「、」「。」) 直接寫 UTF-8 原文；阿拉伯文、全形數字、阿拉伯－印度數字用 \\u 跳脫。
未在 Windows／Pi 驗證；未用真實資料驗證 (只用自己造的切片文字、假音訊)。
"""
import ast
import gc
import importlib.util
import itertools
import random
import re
import sys
import threading
import types
import weakref

import numpy as np
import pytest

import test_review_sv_early_p228 as T
from test_review_sv_early_p228 import m  # noqa: F401  (module fixture)

_HAS_V2 = re.search(r"^\s*def drop_extra_early\(", T.GUARD_SRC, re.M) is not None
pytestmark = pytest.mark.skipif(not _HAS_V2, reason="v2 (drop_extra_early) 沒套：這檔只審 proposal/sv-early-defer-more v2")

SEED_V2, N_RAND = 2301, 300
SEED_ENV, N_ENV = 2302, 100
WAIT = 5.0
AUDIO = np.zeros(16000, dtype=np.float32)
_no_pi5_env = T._no_pi5_env

MS_WH = "Baiklah, mari kita mulakan mesyuarat mingguan hari ini."
# 阿拉伯文「現在開始開會」(\u 跳脫，原文不直接寫進檔案)
AR_WH = "\u0633\u0646\u0628\u062f\u0623 \u0627\u0644\u0627\u062c\u062a\u0645\u0627\u0639 \u0627\u0644\u0622\u0646"
EXTRA_KINDS = {
    # 觸發片 (標 en／yue) 的各種「不是判外語」：
    "en_half": ("<|en|>", "thank you very much", "Thank you so much for coming everyone", T.NEU),   # 字重疊 3/7＝0.43 → None
    "en_cjk": ("<|en|>", "OK", "わかりました、それでは始めましょう", T.NEU),                          # Whisper 寫日文 → ok
    # 觸發片判外語：
    "en_halluc": ("<|en|>", "Oh.", "Thank you for watching.", T.UNK),   # 底噪片 (SenseVoice 當底噪略過)，Whisper 寫幻覺短句 → foreign
    "yue_en": ("<|yue|>", "嗯好", T.EN, T.NEU),                          # 標 yue、Whisper 寫拉丁字母 → foreign
    "en_ms": ("<|en|>", T.EN_JUNK, MS_WH, T.NEU),                       # 馬來文被標 en
    "en_ar": ("<|en|>", "Al salam", AR_WH, T.NEU),                      # 阿拉伯文被標 en (Whisper 寫阿拉伯字母 → foreign)
    # 記下的 (early) 片：
    "ko_ms": ("<|ko|>", T.KO_JUNK, MS_WH, T.NEU),                       # 藍牙馬來文被標 ko (ms_short)
    "ja_tr": ("<|ja|>", T.JA, "Let's start this week's regular meeting now.", T.NEU),   # 真日文、Whisper 寫成英文翻譯 → foreign (誤判)
    "ko_tr": ("<|ko|>", T.KO, "Let's start this week's regular meeting now.", T.NEU),   # 真韓文、同上
}
# 每種語言的「開頭記下的片」：真日文／真韓文會議 (Whisper 判支援)，以及英文會議被標 ko 的英文 (Whisper 判外語)
REAL = {"ja": "ja", "ko": "ko", "en": "ko_en"}
JUNK = {"ja": "ja_es", "ko": "ko_es", "en": "ko_en"}          # 外語會議 (西文) 被標 ja／ko；英文會議被標 ko
LANGS = ["ja", "ko", "en"]


@pytest.fixture(autouse=True)
def _extra_kinds(monkeypatch):
    for k, v in EXTRA_KINDS.items():
        monkeypatch.setitem(T.KINDS, k, v)


def _ref(m, monkeypatch, kinds, **kw):
    """8ddcef1 對照：EARLY_DEFER_MAX＝DEFER_MAX。"""
    with monkeypatch.context() as mp:
        mp.setattr(m.g, "EARLY_DEFER_MAX", m.g.DEFER_MAX)
        return T._run_meeting(m, mp, kinds, **kw)


def _pair(m, monkeypatch, kinds, **kw):
    return T._run_meeting(m, monkeypatch, kinds, **kw), _ref(m, monkeypatch, kinds, **kw)


def _same(a, b):
    """即時稿 (每片處理完的預覽、錄完)、高精度稿選片、Whisper 文字、每片 Whisper 次數、外語模式成立的片都一樣。"""
    return (a.per_slice == b.per_slice and a.previews == b.previews and a.final == b.final and a.live_segs == b.live_segs
            and a.refine == b.refine and a.wtext == b.wtext and a.early_at == b.early_at and a.fm == b.fm)


def _tracker(g, chain=None):
    """記下每片：觸發片判斷 (drop_extra_early 收到的)、這時有幾片多記的、take_pending 交出幾片多記的。"""
    log = {"drop": [], "take": []}

    def patch(guard):
        real_take, real_drop = guard.take_pending, guard.drop_extra_early

        def take(*a):   # v3：_backfill_deferred_probes 會傳觸發片叫 Whisper 前的時間
            out = real_take(*a)
            log["take"].append((len(guard.probe_calls) - 1, sum(1 for it in out if g._is_extra(it))))
            return out

        def drop(sv_lang, sv_text, wt):
            v = "npu_fail" if wt is None else g.whisper_verdict(sv_lang, sv_text, wt)
            log["drop"].append((len(guard.probe_calls) - 1, v, sum(1 for it in guard._pending if g._is_extra(it))))
            return real_drop(sv_lang, sv_text, wt)
        guard.take_pending, guard.drop_extra_early = take, drop
        if chain:
            chain(guard)
    return log, patch


# =====================================================================================================================
# 請看 1：P228 中1／低4／低5／R7 的原版重現 (3e62cb6 的 kinds 照抄) 在 v2 上；觸發片判 None 的各種形式；排列；隨機逐場比
# =====================================================================================================================

P228_ORIG = {
    # 3e62cb6 test_c1_none_trigger_backfills_all_early (中1)
    "mid1_ja_short": ["ja"] * 6 + ["en_short"], "mid1_ko_short": ["ko"] * 6 + ["en_short"],
    "mid1_ja_blank": ["ja"] * 6 + ["en_blank"], "mid1_ko_blank": ["ko"] * 6 + ["en_blank"],
    "mid1_en_short": ["ko_en"] * 6 + ["en_short"],
    # 3e62cb6 test_c3_regular_defer_between_early_backfills_more (低4)
    "low4_ja": ["ja", "en", "ja", "ja", "en"], "low4_ko": ["ko", "en", "ko", "ko", "en"],
    "low4_en": ["ko_en", "en", "ko_en", "ko_en", "en"],
    # 3e62cb6 test_c3_whisper_fail_on_trigger_backfills_all (R7)；ko／en 是這次加的
    "r7_ja": ["ja"] * 6 + ["en_fail"], "r7_ko": ["ko"] * 6 + ["en_fail"], "r7_en": ["ko_en"] * 6 + ["en_fail"],
}


@pytest.mark.parametrize("name", list(P228_ORIG))
def test_p1_p228_original_repros_now_same_as_8ddcef1(m, monkeypatch, name):
    """P228 的原版場景 (3e62cb6) 在 v2 上：觸發片 Whisper 次數＝8ddcef1 (中1：1a32f71 是 7 次；低4：4 次；R7：7 次)，
    即時稿、高精度稿選片、Whisper 文字也和 8ddcef1 完全一樣。"""
    kinds = P228_ORIG[name]
    new, ref = _pair(m, monkeypatch, kinds)
    trig = len(kinds) - 1
    assert ref.per_slice[trig] == 1 + m.g.DEFER_MAX
    assert _same(new, ref), (new.per_slice, ref.per_slice)
    assert new.guard._pending == []


@pytest.mark.parametrize("lang", LANGS)
def test_p1_p228_low5_original_late_first_trigger(m, monkeypatch, lang):
    """3e62cb6 test_c4_ttl_drops_first_defer_max_items (低5)：第一片標 en 的片在 96 s 才出現，前 2 片照補、錄完換掉 (＝8ddcef1)。
    日／韓：西文被標 ja／ko；英文：英文會議開頭兩片被標 ko (補比對判外語 2 票，不換)。"""
    head = JUNK[lang]
    kinds = [head, head] + ["zh_es"] * 10 + ["en_es"] * 3
    new, ref = _pair(m, monkeypatch, kinds)
    assert _same(new, ref)
    assert new.wtext[:2] == [T.KINDS[head][2]] * 2


NONE_TRIGGERS = ["en_short", "en_blank", "en_half", "en_cjk", "en_fail"]


@pytest.mark.parametrize("trig", NONE_TRIGGERS)
@pytest.mark.parametrize("lang", LANGS)
def test_p1_not_foreign_trigger_forms_same_as_8ddcef1(m, monkeypatch, lang, trig):
    """觸發片不是判外語的各種形式 (1～2 個英文字、底噪片 Whisper 寫空字串、字重疊 0.43、Whisper 寫日文、NPU 不能用)：
    記下 6 片的會議，觸發片 Whisper 次數 1＋DEFER_MAX、多記的 4 片丟掉，之後整場和 8ddcef1 一樣。"""
    g = m.g
    early = REAL[lang]
    kinds = [early] * 6 + [trig] + [early, "en", early]
    log, patch = _tracker(g)
    new = T._run_meeting(m, monkeypatch, kinds, patch=patch)
    ref = _ref(m, monkeypatch, kinds)
    assert log["drop"][0][0] == 6 and log["drop"][0][1] != "foreign" and log["drop"][0][2] == 4
    assert new.per_slice[6] <= 1 + g.DEFER_MAX
    assert _same(new, ref)


def test_p1_none_trigger_verdicts_are_what_the_test_assumes(m):
    g = m.g
    for trig in NONE_TRIGGERS[:-1]:
        lang, sv, wh, _e = T.KINDS[trig]
        assert g.whisper_verdict(lang, sv, wh) in (None, "ok"), trig
    for trig in ("en_halluc", "yue_en", "en_ms", "en_ar", "en_es", "en_acc"):
        lang, sv, wh, _e = T.KINDS[trig]
        assert g.whisper_verdict(lang, sv, wh) == "foreign", trig


@pytest.mark.parametrize("lang", LANGS)
def test_p1_regular_defer_permutations_same_as_8ddcef1(m, monkeypatch, lang):
    """一般 defer (標 en 的片) 夾在 early 片中間的所有排列 (長度 1～6 的 {early, en})，最後一片觸發 (判支援／看不出來／NPU 不能用)：
    每場每片的 Whisper 次數、即時稿、選片都＝8ddcef1；每片 ≤ 1＋DEFER_MAX。"""
    g = m.g
    early = REAL[lang]
    n = 0
    for L in range(1, 7):
        for word in itertools.product((early, "en"), repeat=L):
            for trig in ("en", "en_short", "en_fail"):
                kinds = list(word) + [trig]
                new, ref = _pair(m, monkeypatch, kinds)
                assert max(new.per_slice) <= 1 + g.DEFER_MAX, kinds
                assert _same(new, ref), kinds
                n += 1
    assert n == 126 * 3


@pytest.mark.parametrize("lang", LANGS)
def test_p1_foreign_trigger_bound_and_extras_all_backfilled(m, monkeypatch, lang):
    """判外語時每片 ≤ 1＋EARLY_DEFER_MAX；記下的 6 片全補 (外語會議：藍牙西文／馬來文開頭被標 ja／ko，英文會議被標 ko)。"""
    g = m.g
    for head, trig in ((JUNK[lang], "en_es"), ("ko_ms" if lang != "en" else "ko_en", "en_ms")):
        kinds = [head] * 6 + [trig] * 2
        new, ref = _pair(m, monkeypatch, kinds)
        assert new.per_slice[6] == 1 + g.EARLY_DEFER_MAX and ref.per_slice[6] == 1 + g.DEFER_MAX
        assert new.early_at == 6 and all(w is not None for w in new.wtext[:6])
        assert new.live_segs[:6] == [T.KINDS[head][2]] * 6        # 開頭 6 段都換成那片自己的 Whisper 文字


def _rand_meeting(rnd):
    """隨機一場：開頭 0～7 片 (ja／ko／被標 ja／ko 的西文、馬來文、英文)，之後 1～14 片；片長 6～12 s，偶爾空 30～70 s
    (讓多記的片過 TTL)；兩成場次錄音後段 tail_only。"""
    head_pool = ["ja", "ko", "ko_es", "ja_es", "ko_en", "ja_en", "ko_ms", "ja_tr", "ko_tr"]
    body_pool = ["en", "ja", "ko", "zh", "ko_es", "en_es", "en_short", "en_blank", "en_half", "en_cjk", "en_fail", "en_halluc",
                 "en_acc", "zh_es", "yue_en", "en_ms", "en_ar", "ko_en", "ja_es"]
    kinds = [rnd.choice(head_pool) for _ in range(rnd.randint(0, 7))] + [rnd.choice(body_pool) for _ in range(rnd.randint(1, 14))]
    times, t = [], 0.0
    for _ in kinds:
        times.append(round(t, 3))
        t += rnd.uniform(30.0, 70.0) if rnd.random() < 0.12 else rnd.uniform(6.0, 12.0)
    tail_from = rnd.randrange(len(kinds)) if rnd.random() < 0.2 else None
    return kinds, times, tail_from


def test_p1_random_meetings_vs_8ddcef1(m, monkeypatch):
    """300 場隨機 (SEED_V2)：
    - 每片 Whisper 次數：交出多記的片的那片 ≤ 1＋EARLY_DEFER_MAX，其他片 ≤ 1＋DEFER_MAX；交出多記的片時觸發片一定判外語。
    - 沒交出任何多記的片的場次 (觸發片不是判外語，或多記的片已過 TTL／沒有多記的片)：和 8ddcef1 每片完全相同。
    - 有交出的場次：外語模式成立不比 8ddcef1 晚。"""
    g = m.g
    rnd = random.Random(SEED_V2)
    n_same = n_extra = 0
    for _ in range(N_RAND):
        kinds, times, tail_from = _rand_meeting(rnd)
        log, patch = _tracker(g)
        new = T._run_meeting(m, monkeypatch, kinds, times=times, tail_from=tail_from, patch=patch)
        ref = _ref(m, monkeypatch, kinds, times=times, tail_from=tail_from)
        extra_at = {i: n for i, n in log["take"] if n}
        verdict_at = {i: v for i, v, _n in log["drop"]}
        for i, calls in enumerate(new.per_slice):
            assert calls <= 1 + g.DEFER_MAX + extra_at.get(i, 0) <= 1 + g.EARLY_DEFER_MAX, (kinds, i)
        for i in extra_at:
            assert verdict_at[i] == "foreign", (kinds, i)
        if not extra_at:
            n_same += 1
            assert _same(new, ref), kinds
        else:
            n_extra += 1
            if ref.early_at is not None:
                assert new.early_at is not None and new.early_at <= ref.early_at, kinds
    assert n_same >= 100 and n_extra >= 30, (n_same, n_extra)


@pytest.mark.parametrize("lang", LANGS)
def test_p1_trigger_whisper_raises_non_runtime_error(m, monkeypatch, lang):
    """提醒：觸發片的 stt_worker.transcribe 丟 RuntimeError 以外的例外 (stt_worker 本身把 Timeout／EOF／OSError 包成 RuntimeError，
    只有 _ensure 這類漏網的才會)。原本 whisper_probe_npu 只接 RuntimeError：例外往外丟，drop_extra_early 和補比對都沒做。
    PC 12-22 Mac P237 R4：whisper_probe_npu 也接住其他例外回 None → 和 Whisper 不能用一樣 (這片判不出、丟多記的片、補前 2 片)。"""
    g, vp = m.g, m.vp
    early = REAL[lang]
    fakes = T._Fakes([early] * 6 + ["en"] * 2)
    real = fakes.whisper

    def wh(audio, language=None, **kw):
        if int(audio[0]) == 6:
            raise OSError("fake: worker spawn failed")
        return real(audio, language, **kw)
    fakes.whisper = wh
    T._install(monkeypatch, fakes)
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    for i in range(8):
        a = AUDIO.copy()
        a[0] = i
        if i == 6:
            vp.speech_to_text_live(a, "sensevoice", sv_out={}, lang_guard=guard)   # 不往外丟
            assert guard._pending == [] and sorted(fakes.whisper_calls) == [0, 1]
        else:
            vp.speech_to_text_live(a, "sensevoice", sv_out={}, lang_guard=guard)
    assert sorted(fakes.whisper_calls) == [0, 1, 7] and guard._pending == []   # 第 8 片判支援：丟多記的、補前 2 片


# ---- 中1 (v2)：日／韓文會議裡觸發片「判外語」(底噪幻覺短句、口音英文、標 yue 的英文) → 6 片全補，記下的片都判支援、什麼都沒換 ----

# P230 中1：12-21 v3 修 (多記的片要有補比對的片判外語才補)，strict xfail 拿掉
@pytest.mark.parametrize("trig", ["en_halluc", "en_acc", "yue_en"])
@pytest.mark.parametrize("lang", ["ja", "ko"])
def test_p1_mid1_foreign_trigger_in_ja_ko_meeting_backfills_six_for_nothing(m, monkeypatch, lang, trig):
    kinds = [lang] * 6 + [trig] + [lang] * 2
    new, ref = _pair(m, monkeypatch, kinds)
    assert new.final == ref.final and new.refine == ref.refine and new.early_at is None   # 結果一樣 (這幾行會過)
    assert new.per_slice[6] == ref.per_slice[6] == 1 + m.g.DEFER_MAX                      # v3：前 2 片判支援 → 多記的不補，＝8ddcef1 的 3 次 (v2 是 7)


@pytest.mark.parametrize("trig", ["en_halluc", "en_acc"])
def test_p1_mid1_english_meeting_same_trigger_is_useful(m, monkeypatch, trig):
    """中1 的對照 (英文)：英文會議開頭 6 片被標 ko，觸發片判外語 → 6 片全補都判外語 → 外語模式成立、開頭 6 片換成 Whisper 的英文
    (比 SenseVoice 的亂碼好；8ddcef1 只補 2 片、3 票也成立但只換 2 片)。建議改法要保住這種情形 (先補前 DEFER_MAX 片，有判外語才補多記的)。"""
    kinds = ["ko_en"] * 6 + [trig] + ["en"] * 3
    new, ref = _pair(m, monkeypatch, kinds)
    assert new.per_slice[6] == 7 and ref.per_slice[6] == 3
    assert new.live_segs[:6] == [T.EN] * 6 and ref.live_segs[:2] == [T.EN] * 2 and ref.live_segs[2] != T.EN


# =====================================================================================================================
# 請看 2：並行 (threading.Event 控制順序；每個 wait 都有 timeout)
# =====================================================================================================================

def _start(fn):
    box = {}

    def run():
        try:
            box["ret"] = fn()
        except BaseException as e:  # noqa: BLE001  (thread 裡的例外帶回主執行緒斷言)
            box["exc"] = e
    th = threading.Thread(target=run, daemon=True, name="p230-slice")
    th.start()
    return th, box


def _join(th, box):
    th.join(WAIT)
    assert not th.is_alive(), "執行緒卡住 (Event 沒放行)"
    if "exc" in box:
        raise box["exc"]
    return box.get("ret")


def _feed(m, guard, fakes, idx):
    a = AUDIO.copy()
    a[0] = idx
    out = {}
    m.vp.speech_to_text_live(a, "sensevoice", sv_out=out, lang_guard=guard)
    return out


def test_p2_single_slice_worker_assumption():
    """請看 2 的前提 (以 1f1d211 為準)：meeting_minutes 只有一個地方把 guard 交給 speech_to_text_live (切片 worker 一次處理一片，
    await asyncio.to_thread)，所以 defer／drop_extra_early／take_pending／decide 不會同時跑；tail_only 由事件迴圈在錄音結束
    (1983 行) 和外層 finally (2416 行) 設，是唯一真的跨執行緒寫的欄位。這條改了，請看 2 的「理論上」要重看。"""
    src = T.MM_SRC
    assert src.count("lang_guard=lang_guard") == 1
    assert len(re.findall(r"\.tail_only\s*=\s*True", src)) == 2
    assert "asyncio.to_thread(\n                                        speech_to_text_live" in src


@pytest.mark.parametrize("lang", LANGS)
@pytest.mark.parametrize("prior", [0, 3], ids=["first", "extra"])
def test_p2_tail_only_between_wants_early_defer_and_defer(m, monkeypatch, lang, prior):
    """真的會發生 (窗口很小)：切片 worker 的 wants_early_defer 判 True 之後、defer 之前，事件迴圈設 tail_only (錄音結束)。
    defer 再看一次 tail_only → 回 False：這片不記、不比對、不叫 Whisper；_pending／_deferred_total 不變。
    和 tail_only 先設好 (wants_early_defer 直接判 False) 的結果一樣，沒有片卡住或補兩次。"""
    g = m.g
    early = REAL[lang]
    fakes = T._Fakes([early] * (prior + 1))
    T._install(monkeypatch, fakes)
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    for i in range(prior):
        _feed(m, guard, fakes, i)
    checked, go = threading.Event(), threading.Event()
    real = guard.wants_early_defer

    def paused(sv_lang):
        r = real(sv_lang)
        checked.set()
        assert go.wait(WAIT)
        return r
    guard.wants_early_defer = paused
    th, box = _start(lambda: _feed(m, guard, fakes, prior))
    assert checked.wait(WAIT)
    guard.tail_only = True
    go.set()
    out = _join(th, box)
    assert fakes.whisper_calls == [] and not out.get("probe_deferred")
    assert len(guard._pending) == prior and guard._deferred_total == prior


@pytest.mark.parametrize("lang", LANGS)
def test_p2_tail_only_after_should_probe_trigger_still_backfills(m, monkeypatch, lang):
    """真的會發生 (窗口很小)：標 en 的片 should_probe 判 True 之後才設 tail_only → defer 因 tail_only 回 False → 照觸發路徑比對＋補比對。
    外語會議 (判外語)：v2 這片同步 7 次 Whisper、8ddcef1 3 次。尾端最多再多 4 次 (每次約 2.7 s)；TAIL_IDLE_SEC 30 s 內，不會逾時。"""
    g = m.g
    head = JUNK[lang]
    kinds = [head] * 6 + ["en_es"]

    def run(early_max):
        with monkeypatch.context() as mp:
            mp.setattr(g, "EARLY_DEFER_MAX", early_max)
            fakes = T._Fakes(kinds)
            T._install(mp, fakes)
            guard = g.ForeignLangGuard(clock=lambda: 0.0)
            for i in range(6):
                _feed(m, guard, fakes, i)
            probed, go = threading.Event(), threading.Event()
            real = guard.should_probe

            def paused(sv_lang):
                r = real(sv_lang)
                probed.set()
                assert go.wait(WAIT)
                return r
            guard.should_probe = paused
            th, box = _start(lambda: _feed(m, guard, fakes, 6))
            assert probed.wait(WAIT)
            guard.tail_only = True
            go.set()
            _join(th, box)
            return len(fakes.whisper_calls)
    assert run(g.EARLY_DEFER_MAX) == 1 + g.EARLY_DEFER_MAX
    assert run(g.DEFER_MAX) == 1 + g.DEFER_MAX
    tail_idle = float(re.search(r"^TAIL_IDLE_SEC\s*=\s*([\d.]+)", T.MM_SRC, re.M).group(1))
    assert (1 + g.EARLY_DEFER_MAX) * 2.7 < tail_idle                 # 7 次約 18.9 s < 30 s (Whisper 要重載時再加 5～8 s)


@pytest.mark.parametrize("lang", LANGS)
@pytest.mark.parametrize("op", ["take_pending", "drop_extra_early"])
def test_p2_defer_racing_take_or_drop_loses_item_theoretical(m, lang, op):
    """原本只在理論上 (提醒 R2)：defer 已經取到 self._pending 的 append、還在算 t (clock) 時，另一個執行緒 take_pending 或
    drop_extra_early 把 self._pending 換成新的 list → 這片 append 到舊 list，永遠不補。
    12-21 PC 修 (_pending_lock)：defer 整段在鎖裡，另一個執行緒的 take_pending／drop_extra_early 等它記完 → 不掉片。"""
    g = m.g
    lab = "<|ko|>" if lang != "ja" else "<|ja|>"
    in_clock, go = threading.Event(), threading.Event()

    def clock():
        if threading.current_thread().name == "p230-slice" and sys._getframe(1).f_code.co_name == "defer":
            in_clock.set()
            assert go.wait(WAIT)
        return 0.0
    guard = g.ForeignLangGuard(clock=clock)
    assert guard.defer(AUDIO, lab, "a0", {}, early=True)                  # seq 0
    sv = {}
    th, box = _start(lambda: guard.defer(AUDIO, lab, "late", sv, early=True))   # seq 1 (前 DEFER_MAX 個：該補)
    assert in_clock.wait(WAIT)
    res, done = {}, threading.Event()

    def other():
        if op == "take_pending":
            res["out"] = guard.take_pending()
        else:
            res["drop"] = guard.drop_extra_early("<|en|>", T.EN, T.EN)
            res["out"] = []
        done.set()
    threading.Thread(target=other, daemon=True).start()
    assert not done.wait(0.3)                                             # defer 拿著鎖：另一邊等著
    go.set()
    assert _join(th, box) is True
    assert done.wait(WAIT)
    rest = guard.take_pending()
    texts = [it["text"] for it in res["out"] + rest]
    assert texts == ["a0", "late"]                                        # 沒有掉片
    assert guard._deferred_total == 2 and sv.get("probe_deferred") is True
    if op == "drop_extra_early":
        assert res["drop"] == 0


# =====================================================================================================================
# 請看 3：時序 (TTL 的時鐘、票的時間、判外語時觸發片的字晚多少)
# =====================================================================================================================

def _drive(m, monkeypatch, kinds, arrive, whisper_sec=2.7, load_sec=0.0, early_max=None):
    """切片 worker 的時間：這片能處理的時間＝max(錄到的時間, 上一片處理完)；每次 Whisper whisper_sec 秒、第一次另加 load_sec。
    guard 的時鐘就是這個處理時間 (產品的 time.monotonic)。回傳每片 Whisper 次數、每片「錄到 → 字出來」的延遲、guard。"""
    g = m.g
    fakes = T._Fakes(kinds)
    clock, loaded = [0.0], [False]
    real = fakes.whisper

    def wh(audio, language=None, **kw):
        if not loaded[0]:
            clock[0] += load_sec
            loaded[0] = True
        clock[0] += whisper_sec
        return real(audio, language, **kw)
    fakes.whisper = wh
    with monkeypatch.context() as mp:
        if early_max is not None:
            mp.setattr(g, "EARLY_DEFER_MAX", early_max)
        T._install(mp, fakes)
        guard = g.ForeignLangGuard(clock=lambda: clock[0])
        per, delay = [], []
        for i in range(len(kinds)):
            clock[0] = max(clock[0], arrive[i])
            n0 = len(fakes.whisper_calls)
            _feed(m, guard, fakes, i)
            per.append(len(fakes.whisper_calls) - n0)
            delay.append(round(clock[0] - arrive[i], 3))
    return types.SimpleNamespace(per=per, delay=delay, guard=guard, calls=fakes.whisper_calls)


@pytest.mark.parametrize("lang", LANGS)
def test_p3_ttl_includes_trigger_whisper_time(m, monkeypatch, lang):
    """R3 (12-21 v3 修)：v2 的 take_pending 在觸發片自己的 Whisper 之後才看時鐘，觸發片要重載 Whisper (5.5 s) 時錄音上 85.5 s 的片
    也被丟。v3 用觸發片叫 Whisper 之前的時間 → 重載與否都照補 (7 次)。"""
    head = JUNK[lang]
    kinds = [head] * 6 + ["zh_es"] * 5 + ["en_es"]
    arrive = [(i + 1) * 9.5 for i in range(len(kinds))]
    assert arrive[11] - arrive[2] == 85.5
    warm = _drive(m, monkeypatch, kinds, arrive, load_sec=0.0)
    cold = _drive(m, monkeypatch, kinds, arrive, load_sec=5.5)
    assert warm.per[11] == 7 and 2 in warm.calls
    assert cold.per[11] == 7 and 2 in cold.calls


@pytest.mark.parametrize("lang", LANGS)
def test_p3_ttl_boundary_exactly_90s_in_pipeline(m, monkeypatch, lang):
    """切片管線上的 TTL 邊界 (Whisper 時間設 0，只看 TTL)：第 3 個記下的片剛好 90 s 前記下 → 照補 (>，不是 >=)；多 0.5 s 就丟。"""
    head = JUNK[lang]
    kinds = [head] * 6 + ["zh_es"] * 3 + ["en_es"]
    base = [(i + 1) * 9.5 for i in range(9)]
    for gap, kept in ((90.0, True), (90.5, False)):
        arrive = base + [base[2] + gap]
        run = _drive(m, monkeypatch, kinds, arrive, whisper_sec=0.0)
        assert (2 in run.calls) is kept and run.per[9] == (7 if kept else 6), gap


@pytest.mark.parametrize("lang", LANGS)
def test_p3_processing_lag_growth_drops_extra_within_90s_of_audio(m, monkeypatch, lang):
    """提醒：TTL 用處理時間，不是音訊時間。多記的片記下後切片處理越來越落後 (這裡模擬 CPU 被搶、SenseVoice 每片慢 2 s)，
    錄音上只差 76 s 的片在處理時間上已超過 90 s → 丟掉；音訊時間 (live_rec 的 s) 算就不會丟。落後在記下之前就有、之後追回來時方向相反 (多留)。"""
    head = JUNK[lang]
    kinds = [head] * 6 + ["zh_es"] * 4 + ["en_es"]
    arrive = [(i + 1) * 9.5 for i in range(len(kinds))]
    lag = [0.0] * 3 + [2.0 * (i - 2) for i in range(3, len(kinds))]          # 第 3 片起每片多落後 2 s
    proc = [a + d for a, d in zip(arrive, lag)]
    assert arrive[10] - arrive[2] == 76.0 and proc[10] - proc[2] > 90.0
    run = _drive(m, monkeypatch, kinds, proc, whisper_sec=2.7)
    assert 2 not in run.calls and run.per[10] == 6


@pytest.mark.parametrize("lang", LANGS)
def test_p3_vote_time_and_forget_window_share_the_clock(m, monkeypatch, lang):
    """decide(at=t) 的 t 是 defer 當時的 guard 時鐘，遺忘窗 (300 s) 也用同一個 clock (LanguageMemory.clock is guard 的 clock)。
    前 DEFER_MAX 個記下的片不看 TTL：記下 > 300 s 才補時照樣叫 Whisper、寫 Whisper 文字，但票已在遺忘窗外不算 (＝8ddcef1)。"""
    head = JUNK[lang]
    near = _drive(m, monkeypatch, [head] * 2 + ["zh_es"] * 5 + ["en_es"], [i * 8.0 for i in range(8)])
    assert [t for t, _ in near.guard._memory._items] == pytest.approx([0.0, 8.0, 56.0 + 3 * 2.7])   # 票＝記下的時間 (同一個 clock)；觸發片＝3 次 Whisper 之後決定的當下
    kinds = [head] * 2 + ["zh_es"] * 40 + ["en_es"]
    arrive = [i * 8.0 for i in range(len(kinds))]
    run = _drive(m, monkeypatch, kinds, arrive)
    guard = run.guard
    assert run.per[-1] == 3                                                             # 兩片照補 (Whisper 有叫)
    assert all(t >= arrive[-1] for t, _ in guard._memory._items)                       # 那兩票在遺忘窗外，只剩觸發片的票
    ref = _drive(m, monkeypatch, kinds, arrive, early_max=m.g.DEFER_MAX)
    assert ref.per == run.per and len(ref.guard._memory._items) == len(guard._memory._items)


@pytest.mark.parametrize("lang", LANGS)
def test_p3_foreign_trigger_text_delay_vs_8ddcef1(m, monkeypatch, lang):
    """判外語時觸發片的字比 8ddcef1 晚 (EARLY_DEFER_MAX－DEFER_MAX)×2.7＝10.8 s (v2 7 次 18.9 s、8ddcef1 3 次 8.1 s)；
    後面兩片排隊也跟著晚，之後追回來 (外語模式每片 1 次 Whisper 2.7 s < 片長 9.5 s)。"""
    head = JUNK[lang]
    kinds = [head] * 6 + ["en_es"] * 6
    arrive = [(i + 1) * 9.5 for i in range(len(kinds))]
    new = _drive(m, monkeypatch, kinds, arrive)
    ref = _drive(m, monkeypatch, kinds, arrive, early_max=m.g.DEFER_MAX)
    assert new.delay[6] == pytest.approx(7 * 2.7) and ref.delay[6] == pytest.approx(3 * 2.7)
    assert new.delay[6] - ref.delay[6] == pytest.approx(10.8)
    assert new.delay[7] > ref.delay[7] and new.delay[-1] == ref.delay[-1] == pytest.approx(2.7)


# =====================================================================================================================
# 請看 4：第二波 (補過一次之後再記的片 seq 都 ≥ DEFER_MAX)
# =====================================================================================================================

@pytest.mark.parametrize("lang", LANGS)
def test_p4_second_wave_not_foreign_zero_backfill(m, monkeypatch, lang):
    """日／韓文會議：開頭 2 片＋一句英文 (補 2 片)，又 4 片、又一句英文 → 第二次 0 片補 (8ddcef1 也是 0)；英文會議 (被標 ko) 同樣。"""
    early = REAL[lang]
    kinds = [early, early, "en"] + [early] * 4 + ["en"] + [early] * 2
    log, patch = _tracker(m.g)
    new = T._run_meeting(m, monkeypatch, kinds, patch=patch)
    ref = _ref(m, monkeypatch, kinds)
    assert new.per_slice[7] == ref.per_slice[7] == 1
    assert log["drop"][1] == (7, "ok", 4) and _same(new, ref)


@pytest.mark.parametrize("lang", LANGS)
def test_p4_second_wave_foreign_trigger(m, monkeypatch, lang):
    """第二波遇到判外語的觸發片 (底噪幻覺短句)。v2：第二波 4 片全補 (這片 5 次，8ddcef1 1 次)。
    v3：日／韓的前 2 片補比對判支援 (沒有佐證) → 第二波多記的不補＝8ddcef1 (1 次)；英文 (被標 ko) 前 2 片就判外語 → 4 片照補，高精度稿多換。"""
    early = REAL[lang]
    kinds = [early, early, "en"] + [early] * 4 + ["en_halluc"] + ["en"] * 4
    new, ref = _pair(m, monkeypatch, kinds)
    if lang == "en":
        assert new.per_slice[7] == 5 and ref.per_slice[7] == 1
        assert len(new.refine) > len(ref.refine)
    else:
        assert _same(new, ref) and new.per_slice[7] == 1


@pytest.mark.parametrize("lang", LANGS)
def test_p4_foreign_meeting_greeting_then_second_wave(m, monkeypatch, lang):
    """外語會議 (日／韓：西文被標 ja／ko；英文：馬來文被標 ko，英文問候)：開頭 4 片＋一句真英文問候 (判支援，丟第 3、4 片)，
    再 4 片 (名額剩 2：記第 5、6 個，另 2 片不記)，第二次觸發判外語 → 補第 5、6 個記下的片 (這片 3 次，8ddcef1 1 次)。
    外語模式成立在同一片 (不早不晚)；高精度稿多選這 2 片 (變好)。開頭 6 片時名額用完，沒有第二波 (＝8ddcef1)。"""
    head = JUNK[lang] if lang != "en" else "ko_ms"
    trig = "en_es" if lang != "en" else "en_ms"
    kinds = [head] * 4 + ["en"] + [head] * 4 + [trig] * 3
    new, ref = _pair(m, monkeypatch, kinds)
    assert new.per_slice[9] == 3 and ref.per_slice[9] == 1
    assert new.early_at == ref.early_at == 9
    assert set(new.refine) - set(ref.refine) == {5, 6}
    kinds6 = [head] * 6 + ["en"] + [head] * 4 + [trig] * 3
    new6, ref6 = _pair(m, monkeypatch, kinds6)
    assert _same(new6, ref6)


# =====================================================================================================================
# 請看 5：和 aeba900 (開頭日韓片判支援不投票) 的交互：多語會議
# =====================================================================================================================

@pytest.mark.parametrize("lang", LANGS)
def test_p5_foreign_meeting_opening_with_real_ja_ko_greeting(m, monkeypatch, lang):
    """變好：西文會議開頭兩片是真的日／韓文招呼 (英文：標 en 的真英文招呼，一般 defer)，後面西文被標 ko。8ddcef1 只補前 2 片
    (日韓判支援不投票；英文 2 票支援)，觸發片 1 票 → 外語模式永遠不成立 (之後標 ko 的西文片不比對)；v2 補到 4 片西文 → 外語模式當場成立，之後每片換成 Whisper。"""
    # 12-21 v3 取捨：前 2 片 (真日／韓文、真英文) 補比對判支援、沒有佐證 → 多記的西文片不補＝8ddcef1 (v2 這格變好)。
    # 換到的是：日／韓文會議遇到判外語的觸發片 (幻覺／口音英文) 不再白補 6 片 (中1)、Whisper 把真日／韓文翻成英文時不會被換掉 (R5)。
    opening = {"ja": "ja", "ko": "ko", "en": "en"}[lang]
    kinds = [opening] * 2 + ["ko_es"] * 4 + ["en_es"] + ["ko_es"] * 3
    new, ref = _pair(m, monkeypatch, kinds)
    assert _same(new, ref)


@pytest.mark.parametrize("lang", LANGS)
def test_p5_whisper_translates_real_ja_ko_extras(m, monkeypatch, lang):
    """提醒 (方向看真相)：真日／韓文會議，Whisper 把多記的 4 片寫成英文翻譯 (sv 標 ja／ko＋拉丁字母 → 判外語)，觸發片判外語 →
    v2 4＋1 票外語，外語模式成立，錄音中把 4 片日／韓文換成英文翻譯 (變差)；8ddcef1 只補前 2 片 (真日／韓文判支援) → 1 票，不換。
    英文會議被標 ko 的同樣情形是真英文 → 換成 Whisper 的英文 (變好)。"""
    early, tr = {"ja": ("ja", "ja_tr"), "ko": ("ko", "ko_tr"), "en": ("ko_en", "ko_en")}[lang]
    kinds = [early] * 2 + [tr] * 4 + ["en_halluc"] + [early] * 2
    new, ref = _pair(m, monkeypatch, kinds)
    if lang == "en":       # 英文：前 2 片判外語 (有佐證) → 多記的照補、換成英文；8ddcef1 也成立外語模式，但只換前 2 片
        assert new.early_at == 6 and new.live_segs[2:6] == [T.KINDS[tr][2]] * 4 and ref.live_segs[2:6] == [T.KINDS[tr][1]] * 4
        assert ref.early_at == 6 and ref.live_segs[:2] == [T.EN] * 2
    else:                  # 12-21 v3：前 2 片真日／韓文判支援、沒有佐證 → 多記的不補，不會被換成翻譯＝8ddcef1 (v2 會換 4 片)
        assert _same(new, ref) and ref.early_at is None


@pytest.mark.parametrize("lang", ["ja", "ko"])
def test_p5_ja_ko_meeting_foreign_stretch_refine_same(m, monkeypatch, lang):
    """aeba900 之後：日／韓文會議開頭 6 片 (判支援) 不投票、不留字，後面一段 4 片德文 (被標 en) 高精度稿 4 片都選、外語模式成立
    (P228 低1 修好)；v2 觸發片判外語補了 6 片也一樣 (只多叫 4 次 Whisper)。"""
    kinds = [lang] * 6 + ["en_de"] * 4 + [lang] * 2
    new, ref = _pair(m, monkeypatch, kinds)
    assert new.refine == ref.refine == [6, 7, 8, 9] and new.early_at == ref.early_at
    assert new.per_slice[6] == ref.per_slice[6] == 3   # 12-21 v3：前 2 片判支援、沒有佐證 → 不補多記的 (v2 是 7 次)


def test_p5_english_meeting_foreign_stretch_refine_same(m, monkeypatch):
    """英文 (請看 5 的英文)：英文會議中間一段 4 片德文，沒有記下的片 → v2＝8ddcef1。"""
    kinds = ["en"] * 6 + ["en_de"] * 4 + ["en"] * 2
    new, ref = _pair(m, monkeypatch, kinds)
    assert _same(new, ref)


# =====================================================================================================================
# 請看 6：記憶體／狀態 (音訊只留在 guard._pending)
# =====================================================================================================================

def _audio_refs_in(obj, seen=None, depth=0):
    if seen is None:
        seen = set()
    if id(obj) in seen or depth > 6:
        return 0
    seen.add(id(obj))
    if isinstance(obj, np.ndarray):
        return 1 if obj.size >= 16000 else 0
    if isinstance(obj, dict):
        return sum(_audio_refs_in(v, seen, depth + 1) for v in obj.values())
    if isinstance(obj, (list, tuple)):
        return sum(_audio_refs_in(v, seen, depth + 1) for v in obj)
    return 0


@pytest.mark.parametrize("lang", LANGS)
def test_p6_audio_only_held_by_pending(m, monkeypatch, lang):
    """一直沒有觸發片：最多 EARLY_DEFER_MAX 片音訊留在 guard._pending (每片 9.5 s float32 約 608 KB，6 片約 3.6 MB；8ddcef1 2 片)，
    名額外的再最多 OVERFLOW_MAX 片留在 guard._overflow (12-22 提案 sv-foreign-overflow，錄完 backfill_overflow／finally take_overflow 才放；P236 R9)；
    sv_out (含 meeting_minutes 掛的 _rec＝live_asr_slices 那筆) 不抓音訊。guard 放掉 (外層 finally 清 self._lang_guard、協程結束) 音訊就釋放。
    有觸發片 (判支援)：丟掉的多記片和補完的片音訊都立刻釋放。"""
    g, vp = m.g, m.vp
    early = REAL[lang]
    for trigger in (False, True):
        kinds = [early] * 8 + (["en"] if trigger else [])
        fakes = T._Fakes(kinds)
        T._install(monkeypatch, fakes)
        guard = g.ForeignLangGuard(clock=lambda: 0.0)
        refs, outs, recs = [], [], []
        for i in range(len(kinds)):
            a = np.zeros(int(9.5 * 16000), dtype=np.float32)
            a[0] = i
            refs.append(weakref.ref(a))
            out = {}
            vp.speech_to_text_live(a, "sensevoice", sv_out=out, lang_guard=guard)
            rec = {"s": i, "src": "sv"}
            if out.get("probe_deferred"):
                out["_rec"] = rec
            outs.append(out)
            recs.append(rec)
            del a
        gc.collect()
        alive = [r() is not None for r in refs]
        assert _audio_refs_in(outs) == 0 and _audio_refs_in(recs) == 0
        # 12-22 提案 (sv-foreign-overflow)：名額外的片 (第 EARLY_DEFER_MAX+1 片起，最多 OVERFLOW_MAX 片) 只留音訊在 guard._overflow，
        # 錄完 backfill_overflow／外層 finally take_overflow 才放；有觸發片時記下的片照舊立刻放。
        n_over = min(len(kinds) - (1 if trigger else 0) - g.EARLY_DEFER_MAX, g.OVERFLOW_MAX)
        assert len(guard._overflow) == n_over
        if trigger:
            assert sum(alive) == n_over and guard._pending == []
        else:
            assert sum(alive) == g.EARLY_DEFER_MAX + n_over and len(guard._pending) == g.EARLY_DEFER_MAX
            assert sum(it["audio"].nbytes for it in guard._pending) == g.EARLY_DEFER_MAX * 608000
        guard.take_overflow()
        gc.collect()
        assert sum(r() is not None for r in refs) == (0 if trigger else g.EARLY_DEFER_MAX)
        del guard
        gc.collect()
        assert not any(r() is not None for r in refs)


def test_p6_guard_outlives_meeting_via_live_translator_closures():
    """提醒 (以 1f1d211 的 meeting_minutes 為準，靜態檢查)：錄音中翻譯的 npu_busy／npu_shared 是 _pipeline_worker 裡的閉包，
    抓著 lang_guard；_start_live_translate 把它們交給翻譯器、存在 self._live_tr，下一場開錄 (或取消) 才 _stop_live_translate 清掉。
    外層 finally 只設 job_guard.tail_only、清 self._lang_guard，不清 _pending → 有開錄音中翻譯時，上一場沒補的片音訊
    (v2 最多 6 片約 3.6 MB，8ddcef1 2 片) 留到下一場開錄。"""
    fn = T._pipeline_fn()
    defs = {n.name: n for n in ast.walk(fn) if isinstance(n, ast.FunctionDef)}
    for name in ("_live_npu_busy", "_live_npu_shared"):
        assert name in defs and "lang_guard" in T._seg(defs[name])
    src = T._seg(fn)
    assert re.search(r"self\._start_live_translate\([^)]*npu_busy=_live_npu_busy", src)
    fin = src[src.index("if job_guard is not None:"):][:600]
    assert "job_guard.tail_only = True" in fin and "job_guard.take_pending()" in fin   # 12-21 v3：finally 丟掉沒補的片 (R11)


# =====================================================================================================================
# 請看 7：PI5_SV_EARLY_DEFER_MAX
# =====================================================================================================================

def _guard_module(monkeypatch, value):
    """另載一份 sv_lang_guard (不動 sys.modules 裡那份) 看 PI5_SV_EARLY_DEFER_MAX。"""
    if value is None:
        monkeypatch.delenv("PI5_SV_EARLY_DEFER_MAX", raising=False)
    else:
        monkeypatch.setenv("PI5_SV_EARLY_DEFER_MAX", value)
    spec = importlib.util.spec_from_file_location("sv_lang_guard_p230_env", str(T.CD / "sv_lang_guard.py"))
    mod = importlib.util.module_from_spec(spec)
    monkeypatch.syspath_prepend(str(T.CD))
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize("value,expect", [
    (None, 6), ("0", 2), ("1", 2), ("2", 2), ("-3", 2), ("abc", 6), (" 6 ", 6), ("", 6), ("6.0", 6), ("100", 6),
    ("\uff13", 3), ("\u0663", 3)],
    ids=["unset", "0", "1", "2", "neg3", "abc", "spaces6", "empty", "6.0", "100", "fullwidth3", "arabic_indic3"])
def test_p7_env_values(monkeypatch, value, expect):
    """0／1／2／-3 → 2 (max(DEFER_MAX, …))；不是整數 (abc、空字串、6.0) → 6；前後空白照收；全形數字 3 (U+FF13)、阿拉伯－印度數字 3 (U+0663) int() 也收 → 3；
    12-21 v3 起上限 6 (100 → 6；P230 R6)。"""
    assert _guard_module(monkeypatch, value).EARLY_DEFER_MAX == expect


@pytest.mark.parametrize("lang", LANGS)
def test_p7_env_2_never_has_extra_items_and_ttl_never_applies(monkeypatch, lang):
    """設 2：early 的上限＝DEFER_MAX，seq 永遠 < DEFER_MAX 時才記得進去 → 沒有多記的片，drop_extra_early 永遠 0、TTL 永遠不作用。"""
    mod = _guard_module(monkeypatch, "2")
    lab = "<|ja|>" if lang == "ja" else "<|ko|>"
    now = [0.0]
    guard = mod.ForeignLangGuard(clock=lambda: now[0])
    assert guard.defer(AUDIO, lab, "a", {}, early=True) and guard.defer(AUDIO, lab, "b", {}, early=True)
    assert not guard.wants_early_defer(lab) and not guard.defer(AUDIO, lab, "c", {}, early=True)
    assert not any(mod._is_extra(it) for it in guard._pending)
    assert guard.drop_extra_early("<|en|>", "hi", None) == 0
    now[0] = 10_000.0
    assert [it["text"] for it in guard.take_pending()] == ["a", "b"]


def test_p7_env_2_random_meetings_same_as_ref(m, monkeypatch):
    """設 2 (另載的模組，走環境變數那條) 和「EARLY_DEFER_MAX 設成 DEFER_MAX」的對照逐場相同 (SEED_ENV，100 場)。"""
    mod = _guard_module(monkeypatch, "2")
    m2 = types.SimpleNamespace(vp=m.vp, g=mod, su=m.su)
    rnd = random.Random(SEED_ENV)
    for _ in range(N_ENV):
        kinds, times, tail_from = _rand_meeting(rnd)
        a = T._run_meeting(m2, monkeypatch, kinds, times=times, tail_from=tail_from)
        b = _ref(m, monkeypatch, kinds, times=times, tail_from=tail_from)
        assert _same(a, b), kinds


@pytest.mark.parametrize("lang", LANGS)
def test_p7_large_value_no_upper_bound(m, monkeypatch, lang):
    """(環境變數 12-21 v3 起上限 6；這裡直接改模組常數看機制) 設 20 時外語會議開頭 20 片都記、觸發片判外語同步 21 次 Whisper (約 57 s)：
    超過錄音收尾的 TAIL_IDLE_SEC 30 s (這片剛好是尾端在途的片時會逾時)；音訊 20×608 KB。"""
    head = JUNK[lang]
    kinds = [head] * 20 + ["en_es"]
    with monkeypatch.context() as mp:
        mp.setattr(m.g, "EARLY_DEFER_MAX", 20)
        run = T._run_meeting(m, mp, kinds, step=3.0)      # 20 片在 TTL 內 (片長 3 s 只為了不被 TTL 丟)
    assert run.per_slice[20] == 21 and 21 * 2.7 > 30.0


# =====================================================================================================================
# 請看 8：其他 (docstring 和行為)
# =====================================================================================================================

@pytest.mark.parametrize("lang", LANGS)
def test_p8_early_defer_not_limited_to_meeting_start(m, monkeypatch, lang):
    """提醒 (docstring)：wants_early_defer 寫「還在這場開頭 (DEFER_MAX 個跳過名額還沒用完)」，實際只看名額 (EARLY_DEFER_MAX)。
    中文會議前 20 片 (160 s) 沒有標 en／ja／ko 的片，名額沒動 → 第 21 片起標 ja／ko 的片照樣記 (v2 最多 6 片，8ddcef1 2 片)。"""
    early = REAL[lang]
    kinds = ["zh"] * 20 + [early] * 4
    new, ref = _pair(m, monkeypatch, kinds)
    assert [bool(o.get("probe_deferred")) for o in new.outs[20:]] == [True] * 4
    assert [bool(o.get("probe_deferred")) for o in ref.outs[20:]] == [True, True, False, False]
