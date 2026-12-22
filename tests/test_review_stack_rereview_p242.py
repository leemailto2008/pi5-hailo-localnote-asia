# -*- coding: utf-8 -*-
"""P242 (agy@mac，2026-12-23)：複審疊合版 (⑦⑧⑨⑩) 的 P239／P240 修正 (PC 試併分支頭 8aecb9b＝Mac 4e04113)。只報不修。

審查對象：git diff 5e7488d 4e04113 (0032～0042)。疊合前＝846cc18 (⑦⑧⑨＝PC 353d8f0)，修正前＝5e7488d (PC 03265a4)。
報告：~/wrk_herdr_agy/mac_reports/P242-localnote-stack-rereview.md。
這個檔只在這個分支上跑：sv_lang_guard 沒有 need_triggers_npu 或 short_latin_garbage 就整檔 skip。

做法：
- 沿用 P240 的 harness (tests/test_review_stack_7_8_9_10_p240.py 的 _run_timed：真的切片迴圈＋錄完收尾原始碼、假時鐘)。只 import、不改。
  pre＝846cc18 的做法 (開錄後 delay 秒 Whisper 載好、不掛回呼)；post＝4e04113 (觸發後 delay 秒才載好；還沒觸發時 NPU 上是 LLM，
  叫 Whisper → RuntimeError、whisper_probe_npu 回 None)。報告另在 846cc18／4e04113 的 archive 複本跑同一組情境確認 pre＝846cc18。
- 新加「底噪長度」的切片種類 (SenseVoice 原文去標點後 ≤ 3 字，need_triggers_npu 為 False)：
  外語被標 ja／ko 的「ハイ。」「네.」(Whisper 寫外語原文)、中文會議標 en 的「嗯。」、英文「Yes.」、真日／韓文「はい。」「네.」。
- 中日韓英輸入：每一項都有。中＝中文會議 (標 en 的「嗯。」「OK」、中文被標 ko)；日／韓＝真的日／韓文會議，以及外語被標 ja／ko；
  英＝英文會議，以及英文被標 ko。外語會議的對照：馬來 (ms)、西 (es)、法 (fr)。
- 隨機：random.Random(SEED_FLOW＝2421)，N_FLOW＝300 場 (每場 10～30 片，延遲 0／13／60 輪流，含底噪長度的日／韓開頭、名額滿、
  名額外、尾端 tail_only、外語模式成立前後)。
- 鎖：_need_lock 換成會記「誰拿著」的鎖 (threading.Lock 的 locked() 分不出誰拿著)，_need_fired 改 property，用 threading.Event 控交錯。
- main._alt_llm_keep_warm_loop／_next_meeting_keeps_llm／_next_meeting_warm_llm 用 ast 從 main.py 取出來 exec (不 import main)，
  time.sleep 換成假的 (第 2 次就停迴圈)。
- 會失敗的 (審查判定為問題的) 寫 strict xfail；不改 code_dispatcher/、hailo_whisper/、tools/e2e/，也不改 PC 的測試檔。
- 字元：檔案是 UTF-8。日文、韓文、法／西／馬來文直接寫；這個檔沒有全形空白 (U+3000)、零寬字元 (U+200B 等)、半形片假名、
  Jamo、全形拉丁字母。
- 測試執行時不呼叫 git，不讀真的 live_asr.json、紀要、逐字稿；人名用「Encik Wang」「王經理」這類假名。時間一律是假時鐘，不 sleep
  (執行緒測試只用 threading.Event 控制交錯，等待上限 5 s)。
未在 Windows／Pi 驗證；未用真實資料驗證 (只用自己造的切片文字、合成音訊)。
"""
import ast
import random
import threading
import types

import numpy as np
import pytest

import test_review_sv_early_p228 as T

_HAS = "def need_triggers_npu(" in T.GUARD_SRC and "def short_latin_garbage(" in T.GUARD_SRC
if not _HAS:
    pytest.skip("這檔只審 ⑦⑧⑨＋⑩ 疊合、含 P239／P240 修正的分支 (need_triggers_npu＋short_latin_garbage)", allow_module_level=True)

import test_review_stack_7_8_9_10_p240 as R  # noqa: E402
from test_review_sv_early_p228 import m  # noqa: E402,F401  (module fixture)
from test_review_stack_7_8_9_10_p240 import mm  # noqa: E402,F401  (module fixture)

NEU = T.NEU
STEP, SV_COST, W_COST = R.STEP, R.SV_COST, R.W_COST
DELAYS = R.DELAYS
SEED_FLOW, N_FLOW = 2421, 300
L4 = ["zh", "ja", "ko", "en"]
FOREIGN = ["ms", "es", "fr"]
F_W = R.F_W

NOISE_SV = {"ja": ("<|ja|>", "ハイ。"), "ko": ("<|ko|>", "네.")}
NX = {
    # 外語 F 被標 ja／ko、SenseVoice 只寫出底噪長度 (≤3 字) 的假名／諺文，Whisper 寫 F 的原文
    **{f"n_{L}_{F}": NOISE_SV[L] + (F_W[F], NEU) for L in ("ja", "ko") for F in FOREIGN},
    "n_en_en": ("<|ko|>", "네.", "We will discuss the training schedule for the sales team.", NEU),   # 英文被標 ko、底噪長度
    "n_zh": ("<|en|>", "嗯。", "嗯。", NEU),           # 中文會議標 en 的「嗯。」(Whisper 寫中文 → 判支援)
    "n_en": ("<|en|>", "Yes.", "Yes.", NEU),          # 英文會議的短句
    "n_ja_ok": ("<|ja|>", "はい。", "はい。", NEU),     # 真日文短句
    "n_ko_ok": ("<|ko|>", "네.", "네.", NEU),          # 真韓文短句
}


@pytest.fixture(autouse=True)
def _noise_kinds(monkeypatch):
    for k, v in NX.items():
        monkeypatch.setitem(R.X, k, v)   # R._kinds 每場把 R.X 抄進 T.KINDS


def _nhead(L, F):
    return "n_en_en" if L == "en" else f"n_{L}_{F}"


def ovf_noise(L, F, early_call, k, n_ovf_before=2, n_mid=3, gap=0):
    """P240 的 ovf_case，但開頭 6 片 (記片名額) 的前 k 片是底噪長度 (不觸發)：k＜6 時第 k 片 (長的) 才觸發；k＝6 時
    名額內都不觸發，第一個當場比對的片才觸發 (名額外的片走 keep_overflow，不經過 defer、不觸發)。"""
    h, n = R._head(L, F), _nhead(L, F)
    return ([n] * k + [h] * (6 - k) + [h] * n_ovf_before + (["short"] if early_call else []) + [h] * n_mid
            + ["zh"] * gap + [R._trig(L, F)] * 3)


def _calls_ok(run):
    """每一次叫 Whisper 時 NPU 上都是 Whisper (post：觸發後才載)。"""
    return all(w == "Whisper" for _, w in run.fakes.npu)


def _pair(m, monkeypatch, kinds, delay, **kw):
    return R._pair(m, monkeypatch, kinds, delay, **kw)


# 中日韓英各一組「底噪長度／夠長」的 SenseVoice 原文 (標成要比對的語言送進 defer)
TXT = {
    "zh": ("<|en|>", "嗯。", "我們下週二開會。"),
    "ja": ("<|ja|>", "はい。", "はい、そうです。"),
    "ko": ("<|ko|>", "네.", "네, 그렇습니다."),
    "en": ("<|en|>", "Yes.", "Okay, let us start."),
}


# =====================================================================================================================
# 請看 1：疊合版 defer() 的新判斷 (fire／deferred) 和呼叫端真的叫 Whisper 的條件
# =====================================================================================================================

@pytest.mark.parametrize("text,want", [
    ("嗯。", False), ("好的。", False), ("好的好的", True), ("我們下週", True),          # 中
    ("はい。", False), ("はいはい", True), ("そうです", True),                          # 日
    ("네.", False), ("네 네.", False), ("감사합니다", True),                            # 韓
    ("Yes.", False), ("OK", False), ("Okay.", True), ("The.", False),                 # 英
    ("Ya.", False), ("Sí.", False), ("Oui.", False), ("Bien", True), ("Terima", True),  # 馬來／西／法
    ("", False), (None, False), ("...!?", False), ("2025", True), ("a_b_c", False),
], ids=lambda v: repr(v)[:12])
def test_i1_need_triggers_npu_table(m, text, want):
    """need_triggers_npu＝SenseVoice 原文去掉 [\\W_] 後 ≥ LAZY_NEED_MIN_CHARS (4) 字；CJK、假名、諺文、重音字母都算字，數字也算。"""
    assert m.g.LAZY_NEED_MIN_CHARS == 4
    assert m.g.need_triggers_npu(text) is want


STATES = ["fresh", "full", "fm", "tail", "tail_fm"]


def _state_guard(m, monkeypatch, state, early):
    guard = m.g.ForeignLangGuard(clock=lambda: 0.0)
    if state == "full":
        guard._deferred_total = m.g.EARLY_DEFER_MAX if early else m.g.DEFER_MAX
    if state in ("fm", "tail_fm"):
        monkeypatch.setattr(guard, "foreign_mode", lambda: True)
    if state.startswith("tail"):
        guard.tail_only = True
    return guard


@pytest.mark.parametrize("long_text", [False, True], ids=["noise", "long"])
@pytest.mark.parametrize("state", STATES)
@pytest.mark.parametrize("lang", L4)
def test_i1_fire_and_deferred_truth_table(m, monkeypatch, lang, state, long_text):
    """defer() 的 fire／deferred 對照呼叫端：回 False＝呼叫端當場叫 Whisper (voice_pipeline.py:1080-1086)。
    fire＝not tail and (full or fm or long_enough)；deferred＝not (full or tail or fm)。
    → 回 False 而且沒觸發的只有 tail (尾端競態，見請看 4)；觸發了卻回 True (記下來) 的只有「夠長的片先記下」(先載 Whisper，設計如此)。"""
    sv_lang, short, long_ = TXT[lang]
    early = sv_lang in ("<|ja|>", "<|ko|>")
    guard = _state_guard(m, monkeypatch, state, early)
    calls = []
    guard.on_first_need = lambda: calls.append(1)
    ret = guard.defer(np.zeros(4), sv_lang, long_ if long_text else short, {}, early=early)
    full, tail, fm = state == "full", state.startswith("tail"), state in ("fm", "tail_fm")
    want_deferred = not (full or tail or fm)
    want_fire = not tail and (full or fm or long_text)
    assert ret is want_deferred
    assert bool(calls) is want_fire
    if not ret and not tail:      # 呼叫端要當場叫 Whisper → 回傳前一定已觸發
        assert calls == [1]


def test_i1_caller_conditions_static(m):
    """呼叫端：probe_now (should_probe) 而且 defer 回 False 才叫 Whisper；early 那條 (wants_early_defer) 不看回傳值、不叫 Whisper；
    名額外 (keep_overflow) 不經過 defer、不叫 Whisper。backfill_overflow 要 foreign_mode() 才叫 Whisper。"""
    src = (T.CD / "voice_pipeline.py").read_text(encoding="utf-8")
    assert ("elif probe_now \\\n                    and not (defer is not None and defer(audio_np, res.get(\"lang\", \"\"), "
            "res.get(\"raw_text\", \"\"), sv_out)):") in src
    assert "                defer(audio_np, res.get(\"lang\", \"\"), res.get(\"raw_text\", \"\"), sv_out, early=True)\n" in src
    tree = ast.parse(src)
    bo = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "backfill_overflow")
    s = ast.unparse(bo)
    assert s.index("if not items or not lang_guard.foreign_mode():") < s.index("whisper_probe_npu(item['audio'])")


@pytest.mark.parametrize("L,F", [("ja", "ms"), ("ko", "es"), ("en", "fr")])
def test_i1_pc_example_noise_heads_overflow_no_trigger(m, monkeypatch, L, F):
    """PC 原文的例子：開頭 6 片標日／韓都是底噪長度 (只記下、不觸發)，之後名額外 4 片 (keep_overflow，不經過 defer、不觸發)，
    之後沒有要當場比對的片 → 整場不觸發、LLM 從沒卸、Whisper 0 次；不是外語會議 → backfill_overflow 直接丟掉、不叫 Whisper。
    和 846cc18 欄位相同 (846cc18 也是 0 次 Whisper)。「名額外的片要錄完補比對、但 LLM 從沒卸過」不會發生：
    補比對要 foreign_mode()，外語模式要 3 票，票要 Whisper 的字，Whisper 的字要觸發後才有 (請看 1 的真值表)。
    PC 12-23 修 P241 低1／P242 低1 後：第 2 片 (用掉最後一個 DEFER_MAX 名額) 就觸發 (卸 LLM)；整場沒有要當場比對的片，Whisper 照樣 0 次、欄位相同。"""
    kinds = [_nhead(L, F)] * 6 + [R._head(L, F)] * 4 + ["zh"] * 3
    for d in DELAYS:
        pre, post = _pair(m, monkeypatch, kinds, d)
        assert post.fires == [(1, 12.4)] and post.fakes.whisper_calls == [] and post.fakes.npu == []
        assert post.kept == [6, 7, 8, 9] and R._fields(post)["kept_backfilled"] == [] and not post.fm_end
        assert R._fields(post) == R._fields(pre)


@pytest.mark.parametrize("L,F", [("ja", "ms"), ("ko", "es"), ("en", "fr")])
def test_i1_pc_example_with_later_trigger(m, monkeypatch, L, F):
    """同上，但後面有標 en 的外語片 (當場比對)：那片才觸發，名額內 6 片在觸發後才補比對 (Whisper 等載好)，外語會議成立，
    名額外 4 片錄完補比對時 NPU 上是 Whisper；欄位和 846cc18 相同 (延遲 0／13 s；60 s 見 test_i3_window_shrinks_when_all_heads_noise)。
    PC 12-23 修正後：第 2 片 (用掉最後一個 DEFER_MAX 名額) 就觸發。"""
    kinds = [_nhead(L, F)] * 6 + [R._head(L, F)] * 4 + [R._trig(L, F)] * 3
    for d in (0.0, 13.0):
        pre, post = _pair(m, monkeypatch, kinds, d)
        assert len(post.fires) == 1 and post.fires[0][0] == 1
        assert _calls_ok(post) and post.fakes.whisper_calls
        assert R._fields(post)["kept_backfilled"] == [6, 7, 8, 9] and post.fm_end
        assert R._fields(post) == R._fields(pre)


@pytest.mark.parametrize("lang", L4)
def test_i1_backfill_overflow_with_llm_on_npu_returns_none_and_skips(m, monkeypatch, lang):
    """假設真的在沒觸發 (NPU 上是 LLM) 時錄完補比對：whisper_probe_npu 回 None (stt_worker RuntimeError)，那幾片略過
    (不寫 wtext、不換字、不丟例外)，backfill_overflow 回 0。中＝外語片被標 ko (中文會議裡)、日／韓／英＝外語被標 ja／ko。"""
    R._kinds(monkeypatch)
    now, ready = [0.0], [None]
    fakes = R._TimedFakes(["h_ko_ms", "h_ja_ms", "h_ko_ms", "h_en_en"], now, ready)
    T._install(monkeypatch, fakes)
    guard = m.g.ForeignLangGuard(clock=lambda: now[0])
    guard._deferred_total = m.g.EARLY_DEFER_MAX
    sv_lang = {"zh": "<|ko|>", "ja": "<|ja|>", "ko": "<|ko|>", "en": "<|ko|>"}[lang]
    outs = []
    for i in range(4):
        a = np.zeros(16000, dtype=np.float32)
        a[0] = i
        o = {}
        assert guard.keep_overflow(a, sv_lang, "아란 가미와.", o) is True
        outs.append(o)
    monkeypatch.setattr(guard, "foreign_mode", lambda: True)
    guard._foreign_on_times.append(0.0)
    assert m.vp.backfill_overflow(guard) == 0
    assert [w for _, w in fakes.npu] == ["LLM"] * 4
    assert all("wtext" not in o for o in outs)


def _rand_kinds(rnd):
    pool = ["zh", "zh", "zh", "zh_en", "zh_ko", "n_zh", "en_ok", "n_en", "ja_ok", "n_ja_ok", "ko_ok", "n_ko_ok", "short",
            "h_ja_ms", "h_ko_es", "h_en_en", "h_ko_fr", "h_ja_es", "n_ja_ms", "n_ko_es", "n_en_en", "n_ko_fr", "n_ja_fr",
            "t_fr", "t_ms", "t_es", "t_en"]
    n = rnd.randint(10, 30)
    shape = rnd.random()
    if shape < 0.35:      # 開頭幾片底噪長度的日／韓片 (名額滿、名額外)
        L, F = rnd.choice([("ja", "ms"), ("ko", "es"), ("ko", "fr"), ("ja", "fr")])
        k = rnd.randint(1, 6)
        head = [f"n_{L}_{F}"] * k + [f"h_{L}_{F}"] * rnd.randint(0, 8)
        return head + [rnd.choice(pool) for _ in range(max(0, n - len(head)))]
    return [rnd.choice(pool) for _ in range(n)]


def test_i1_random_invariants(m, monkeypatch):
    """隨機 N_FLOW 場 (SEED_FLOW)：每一次叫 Whisper 時 NPU 上都是 Whisper (回呼已觸發)、觸發最多 1 次、名額外補比對過的片一定已觸發。
    欄位和 846cc18 不同的場次：只有名額外的片補不補上 (90 s 時效被 Whisper 延遲吃掉，見請看 3)，而且 4e04113 補上的是 846cc18 的子集。"""
    rnd = random.Random(SEED_FLOW)
    n_fired = n_called = n_tail = n_diff = 0
    diffs = []
    for i in range(N_FLOW):
        kinds = _rand_kinds(rnd)
        d = DELAYS[i % 3]
        tail_from = None if rnd.random() < 0.6 else max(1, len(kinds) - rnd.randint(1, 3))
        n_tail += tail_from is not None
        pre, post = _pair(m, monkeypatch, kinds, d, tail_from=tail_from)
        assert len(post.fires) <= 1, kinds
        assert _calls_ok(post), (kinds, post.fakes.npu)
        if post.fakes.whisper_calls:
            n_called += 1
            assert post.fires, kinds
        fp, fq = R._fields(pre), R._fields(post)
        if fq["kept_backfilled"]:
            assert post.fires
        if fp != fq:
            n_diff += 1
            diffs.append((i, d))
            assert set(fq["kept_backfilled"]) < set(fp["kept_backfilled"]), (kinds, d)
            assert {k for k in fp if fp[k] != fq[k]} <= {"calls", "kept_backfilled", "final", "saved_w", "refine"}, (kinds, d)
            missing = list(fp["calls"])
            for c in fq["calls"]:
                missing.remove(c)
            assert set(missing) <= set(post.kept), (kinds, d)   # 少叫的 Whisper 只有沒補比對的名額外片
        n_fired += bool(post.fires)
    assert n_fired >= n_called > 50 and n_tail > 50
    assert all(dd > 0 for _, dd in diffs)          # 延遲 0 時逐場相同
    test_i1_random_invariants.stats = (n_fired, n_called, n_tail, n_diff, diffs)


# =====================================================================================================================
# 請看 2：鎖 (_pending_lock → 放開 → _need_lock；回呼在兩把鎖外)
# =====================================================================================================================

class _OwnerLock:
    """記得誰拿著的鎖 (threading.Lock 的 locked() 分不出是不是自己拿著)；log 記每次拿／放 (名字, 動作, 執行緒名)。"""

    def __init__(self, name, log, pause_after_release=None):
        self._l = threading.Lock()
        self.name, self.log, self.owner = name, log, None
        self.pause_after_release = pause_after_release   # (執行緒名, 放開後要等的 Event, 放開後要 set 的 Event)

    def acquire(self, *a, **k):
        ok = self._l.acquire(*a, **k)
        if ok:
            self.owner = threading.get_ident()
            self.log.append((self.name, "acq", threading.current_thread().name))
        return ok

    def release(self):
        self.owner = None
        self.log.append((self.name, "rel", threading.current_thread().name))
        self._l.release()
        p = self.pause_after_release
        if p is not None and threading.current_thread().name == p[0]:
            self.pause_after_release = None
            p[2].set()
            assert p[1].wait(5)

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, *a):
        self.release()
        return False

    def locked(self):
        return self._l.locked()

    def mine(self):
        return self.owner == threading.get_ident()


@pytest.mark.parametrize("state", ["fresh_long", "full_noise", "fm_noise"])
@pytest.mark.parametrize("lang", L4)
def test_i2_lock_order_and_callback_outside_both(m, monkeypatch, lang, state):
    """need_triggers_npu 在兩把鎖外算 (P233 R4)；foreign_mode() 在 _pending_lock 裡、而且只在「名額沒滿、不是 tail」才叫 (判斷順序同 ⑦，P231 R4)；
    _pending_lock 放開後才拿 _need_lock (不巢狀)；回呼在兩把鎖外叫。"""
    sv_lang, short, long_ = TXT[lang]
    early = sv_lang in ("<|ja|>", "<|ko|>")
    log = []
    guard = m.g.ForeignLangGuard(clock=lambda: 0.0)
    guard._pending_lock = _OwnerLock("pending", log)
    guard._need_lock = _OwnerLock("need", log)
    seen = {}
    real_ntn = m.g.need_triggers_npu
    monkeypatch.setattr(m.g, "need_triggers_npu",
                        lambda t: (seen.setdefault("ntn", (guard._pending_lock.mine(), guard._need_lock.mine())), real_ntn(t))[1])
    real_fm = guard.foreign_mode
    fm_val = state == "fm_noise"
    monkeypatch.setattr(guard, "foreign_mode",
                        lambda: (seen.setdefault("fm", []).append(guard._pending_lock.mine()), fm_val or real_fm())[1])
    if state == "full_noise":
        guard._deferred_total = m.g.EARLY_DEFER_MAX if early else m.g.DEFER_MAX
    guard.on_first_need = lambda: seen.setdefault("cb", (guard._pending_lock.mine(), guard._need_lock.mine(),
                                                          guard._pending_lock.locked(), guard._need_lock.locked()))
    guard.defer(np.zeros(4), sv_lang, long_ if state == "fresh_long" else short, {}, early=early)
    assert seen["ntn"] == (False, False)
    assert seen["cb"] == (False, False, False, False)
    if state == "full_noise":
        assert "fm" not in seen          # 名額滿就不叫 foreign_mode() (順序：名額 → tail_only → foreign_mode)
    else:
        assert seen["fm"] == [True]
    acts = [(n, a) for n, a, _ in log]
    assert acts == [("pending", "acq"), ("pending", "rel"), ("need", "acq"), ("need", "rel")]


@pytest.mark.parametrize("la,lb", [("zh", "en"), ("ja", "ko"), ("ko", "zh"), ("en", "ja")])
def test_i2_forced_interleave_fires_exactly_once(m, la, lb):
    """A 在 _need_lock 裡讀到 _need_fired＝False 後停住 (property＋Event)，B 這時進 defer → B 卡在 _need_lock，A 設完放開後 B 看到已觸發。
    回呼剛好 1 次 (不是 0 也不是 2)。A、B 用中日韓英不同組合 (都是夠長的字)。"""
    G = R._paused_guard(m.g)
    guard = G(clock=lambda: 0.0)
    calls = []
    guard.on_first_need = lambda: calls.append(threading.current_thread().name)
    sa, sb = TXT[la], TXT[lb]
    a = threading.Thread(target=lambda: guard.defer(np.zeros(4), sa[0], sa[2], {}, early=sa[0] != "<|en|>"), name="A")
    a.start()
    assert guard.read_a.wait(5)
    b = threading.Thread(target=lambda: guard.defer(np.zeros(4), sb[0], sb[2], {}, early=sb[0] != "<|en|>"), name="B")
    b.start()
    b.join(0.3)
    assert b.is_alive() and calls == []       # B 等 _need_lock (A 拿著)
    guard.go_a.set()
    a.join(5)
    b.join(5)
    assert calls == ["A"] and guard._deferred_total == 2


@pytest.mark.parametrize("lang", L4)
def test_i2_noise_then_full_never_zero(m, lang):
    """A 是底噪長度、B 名額滿要當場比對：兩條執行緒任一順序，回呼都剛好 1 次；B 回 False 時已觸發。
    PC 12-23 修 P241 低1／P242 低1 後：先跑的那片記下時用掉最後一個名額 (≥ DEFER_MAX) → 記下時就觸發。"""
    sv_lang, short, _ = TXT[lang]
    early = sv_lang in ("<|ja|>", "<|ko|>")
    for order in ("AB", "BA"):
        guard = m.g.ForeignLangGuard(clock=lambda: 0.0)
        guard._deferred_total = (m.g.EARLY_DEFER_MAX if early else m.g.DEFER_MAX) - 1
        calls, rets = [], {}
        guard.on_first_need = lambda: calls.append(1)

        def run(name):
            rets[name] = guard.defer(np.zeros(4), sv_lang, short, {}, early=early)
            rets[name + "_calls"] = len(calls)
        for name in order:
            t = threading.Thread(target=run, args=(name,), name=name)
            t.start()
            t.join(5)
        first, second = order
        assert rets[first] is True and rets[first + "_calls"] == 1      # 第一片記下、用掉最後一個名額 → 觸發
        assert rets[second] is False and rets[second + "_calls"] == 1   # 第二片名額滿 → 觸發後才回 False
        assert calls == [1]


@pytest.mark.parametrize("lang", L4)
def test_i2_second_thread_returns_before_callback_runs(m, lang):
    """只有兩條執行緒同時呼叫 defer 才會有的窗：A 設好 _need_fired、放開 _need_lock、還沒叫回呼時停住；B 名額滿 → 看到已觸發、
    不叫回呼、回 False (呼叫端這時就會叫 Whisper，回呼還沒開始卸 LLM)。產品裡 defer 只有切片 worker 一條執行緒呼叫
    (P240 test_i1_single_caller_static)，不會發生；記錄現況 (提醒，不是問題)。"""
    sv_lang, short, long_ = TXT[lang]
    early = sv_lang in ("<|ja|>", "<|ko|>")
    log = []
    paused, go = threading.Event(), threading.Event()
    guard = m.g.ForeignLangGuard(clock=lambda: 0.0)
    guard._need_lock = _OwnerLock("need", log, pause_after_release=("A", go, paused))
    calls = []
    guard.on_first_need = lambda: calls.append(threading.current_thread().name)
    a = threading.Thread(target=lambda: guard.defer(np.zeros(4), sv_lang, long_, {}, early=early), name="A")
    a.start()
    assert paused.wait(5)
    guard._deferred_total = m.g.EARLY_DEFER_MAX if early else m.g.DEFER_MAX
    out = []
    b = threading.Thread(target=lambda: out.append((guard.defer(np.zeros(4), sv_lang, short, {}, early=early), list(calls))), name="B")
    b.start()
    b.join(5)
    assert out == [(False, [])]
    go.set()
    a.join(5)
    assert calls == ["A"]


@pytest.mark.parametrize("lang", L4)
def test_i2_callback_reentry_no_deadlock(m, lang):
    """回呼裡再叫 take_pending()、keep_overflow()、_fire_first_need()、甚至 defer() (都要拿兩把鎖之一)：不會卡死 (回呼在兩把鎖外)，也不會再觸發。"""
    sv_lang, _, long_ = TXT[lang]
    early = sv_lang in ("<|ja|>", "<|ko|>")
    guard = m.g.ForeignLangGuard(clock=lambda: 0.0)
    calls = []

    def cb():
        calls.append(1)
        guard.take_pending()
        guard.keep_overflow(np.zeros(4), "<|ko|>", "아란.", {})
        guard._fire_first_need()
        guard.defer(np.zeros(4), sv_lang, long_, {}, early=early)
    guard.on_first_need = cb
    t = threading.Thread(target=lambda: guard.defer(np.zeros(4), sv_lang, long_, {}, early=early), daemon=True)
    t.start()
    t.join(5)
    assert not t.is_alive() and calls == [1]


def test_i2_defer_structure_static(m):
    """defer 的結構 (4e04113 sv_lang_guard.py:242-261)：need_triggers_npu 在 with 之前；with 裡依序 full → tail → fm (fm 有 not full and not tail 短路)；
    _fire_first_need() 在 with 之後 (不在鎖裡)；_fire_first_need 的 cb() 在 with self._need_lock 之後。"""
    tree = ast.parse(T.GUARD_SRC)
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "ForeignLangGuard")
    fn = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == "defer")
    body = [s for s in fn.body if not (isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant))]
    i_ntn = next(i for i, s in enumerate(body) if "need_triggers_npu(sv_text)" in ast.unparse(s))
    i_with = next(i for i, s in enumerate(body) if isinstance(s, ast.With))
    i_fire = next(i for i, s in enumerate(body) if "self._fire_first_need()" in ast.unparse(s))
    assert i_ntn < i_with < i_fire
    w = body[i_with]
    assert ast.unparse(w.items[0].context_expr) == "self._pending_lock"
    names = [ast.unparse(s.targets[0]) for s in w.body if isinstance(s, ast.Assign)]
    assert names[:6] == ["full", "tail", "fm", "deferred", "fills_quota", "fire"]
    assert ast.unparse(w.body[2].value) == "not full and (not tail) and self.foreign_mode()"
    assert ast.unparse(w.body[4].value) == "deferred and self._deferred_total + 1 >= DEFER_MAX"   # PC 12-23 P241 低1／P242 低1
    assert ast.unparse(w.body[5].value) == "not tail and (full or fm or long_enough or fills_quota)"
    assert "need_triggers_npu" not in ast.unparse(w) and "_fire_first_need" not in ast.unparse(w)
    ff = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == "_fire_first_need")
    fb = [s for s in ff.body if not (isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant))]
    assert isinstance(fb[0], ast.With) and ast.unparse(fb[0].items[0].context_expr) == "self._need_lock"
    assert "cb()" not in ast.unparse(fb[0]) and "cb()" in ast.unparse(fb[1])


@pytest.mark.parametrize("lang", L4)
def test_i2_p231_r4_foreign_mode_pause_then_finally(m, lang):
    """P231 R4 (判斷順序)：defer 停在鎖裡的 foreign_mode() 時，事件迴圈的 finally 設 tail_only、take_pending (要等 _pending_lock)。
    tail_only 在 foreign_mode() 之前讀 → 這片照樣記下 (回 True)、被 finally 一起取走 (不會改成當場比對)。0035 原本的順序會改成當場比對。"""
    sv_lang, _, long_ = TXT[lang]
    early = sv_lang in ("<|ja|>", "<|ko|>")
    guard = m.g.ForeignLangGuard(clock=lambda: 0.0)
    in_fm, go = threading.Event(), threading.Event()
    real = guard.foreign_mode

    def fm():
        if threading.current_thread().name == "W":
            in_fm.set()
            assert go.wait(5)
        return real()
    guard.foreign_mode = fm
    out, taken = [], []
    w = threading.Thread(target=lambda: out.append(guard.defer(np.zeros(4), sv_lang, long_, {}, early=early)), name="W")
    w.start()
    assert in_fm.wait(5)
    guard.tail_only = True
    f = threading.Thread(target=lambda: taken.extend(guard.take_pending()), name="F")
    f.start()
    f.join(0.3)
    assert f.is_alive()            # finally 的 take_pending 等記片鎖
    go.set()
    w.join(5)
    f.join(5)
    assert out == [True] and len(taken) == 1 and taken[0]["text"] == long_


# =====================================================================================================================
# 請看 3：⑧ 的 90 s 時效 (_trig_t) — P240 的 6 組＋開頭幾片是底噪長度
# =====================================================================================================================

SIX = [(d, e) for d in DELAYS for e in (False, True)]


@pytest.mark.parametrize("delay,early_call", SIX, ids=[f"d{int(d)}_{'call' if e else 'nocall'}" for d, e in SIX])
@pytest.mark.parametrize("L", ["ja", "ko", "en"])
def test_i3_six_groups_unchanged(m, monkeypatch, L, delay, early_call):
    """P240 的 6 組 (開頭 6 片都夠長＝第 1 片就觸發)：4e04113 和 846cc18 欄位相同、名額外的片都補上 (和 P240 對 5e7488d 的結論一樣)。"""
    pre, post = _pair(m, monkeypatch, R.ovf_case(L, "ms", early_call), delay)
    assert post.fires and post.fires[0][0] == 0
    assert R._timing(post)["on"] == R._timing(pre)["on"]
    assert post.kept and R._fields(post) == R._fields(pre) and R._fields(post)["kept_backfilled"] == post.kept


@pytest.mark.parametrize("k", [1, 2, 3])
@pytest.mark.parametrize("delay,early_call", SIX, ids=[f"d{int(d)}_{'call' if e else 'nocall'}" for d, e in SIX])
@pytest.mark.parametrize("L", ["ja", "ko", "en"])
def test_i3_six_groups_noise_head(m, monkeypatch, L, delay, early_call, k):
    """開頭 k (1～3) 片是底噪長度、第 k 片 (夠長) 才觸發：6 組 × 日韓英 (外語＝馬來文；英＝英文被標 ko)，欄位 (含補上的名額外片)
    都和 846cc18 相同。外語會議成立時間：只有「延遲 60 s＋觸發前有片當場比對」那組晚 (k＝1／2／3 → 晚 0／5.2／11.2 s，觸發晚 k 片)，
    其他 5 組相同；離 90 s 時效還有餘裕 (門檻見 test_i3_window_cut_thresholds)。
    PC 12-23 修 P241 低1／P242 低1 後：第 2 片 (用掉最後一個 DEFER_MAX 名額) 一定觸發 → k＝1～3 都在第 1 片觸發，
    6 組外語會議成立時間都和修正前 (5e7488d，第 1 片就觸發) 相同。"""
    pre, post = _pair(m, monkeypatch, ovf_noise(L, "ms", early_call, k), delay)
    assert post.fires and post.fires[0][0] == 1
    assert R._fields(post) == R._fields(pre) and R._fields(post)["kept_backfilled"] == post.kept
    tp, tq = R._timing(pre), R._timing(post)
    assert tq["on"] == tp["on"]


def _all_noise_cut(L, gap):
    """開頭 6 片都是底噪長度 (名額內都不觸發)＋名額外 1 片 (第 6 片)＋gap 片中文＋short (第一個當場比對的片，判看不出來；觸發、等 Whisper)
    ＋觸發片 (判外語、外語會議成立；排在 short 後面一起被拖慢)。"""
    return [_nhead(L, "ms")] * 6 + [R._head(L, "ms")] + ["zh"] * gap + ["short"] + [R._trig(L, "ms")] * 3


def _keep_overflow_fires(m):
    """候選修正 (只在報告建議，這個檔不改產品程式)：名額外的片留下時也觸發 (keep_overflow 回 True 前叫 _fire_first_need)。"""
    src = T.GUARD_SRC
    return "self._fire_first_need()" in src[src.index("def keep_overflow("):src.index("def overflow_in_window(")]


@pytest.mark.parametrize("gap", [4, 5], ids=["short_at_11", "short_at_12"])
@pytest.mark.parametrize("L", ["ja", "ko", "en"])
def test_i3_window_shrinks_when_all_heads_noise(m, monkeypatch, L, gap):
    """PC 補充的推論「⑩ 不會縮短 ⑧ 的 90 s 時效」在 P239 低1 修正後不再成立：延遲 60 s (PC 估的最壞) 時 846cc18 補上、4e04113 沒補。
    (原 strict xfail「P242 低1」；PC 12-23 修正後第 2 片 (用掉最後一個 DEFER_MAX 名額) 就觸發，延遲 60 s 照樣補上。)"""
    pre, post = _pair(m, monkeypatch, _all_noise_cut(L, gap), 60.0)
    assert pre.kept == post.kept == [6] and R._fields(pre)["kept_backfilled"] == [6]
    assert R._fields(post)["kept_backfilled"] == [6]


def _threshold(m, monkeypatch, kinds, version, hi=200):
    """名額外的片沒補上的最小延遲 (秒，整數；二分，假設單調)；都補上回 None。"""
    def cut(d):
        run = R._run_timed(m, monkeypatch, kinds, version, float(d))
        return R._fields(run)["kept_backfilled"] != run.kept
    if not cut(hi):
        return None
    lo, h = -1, hi
    while h - lo > 1:
        mid = (lo + h) // 2
        if cut(mid):
            h = mid
        else:
            lo = mid
    return h


@pytest.mark.parametrize("L", ["ja", "ko", "en"])
def test_i3_window_cut_thresholds(m, monkeypatch, L):
    """反例要的延遲 (報告的數字)：開頭 6 片都是底噪長度時，short 每晚 1 片 (6 s)，4e04113 的門檻少 6 s (81／75／69／63／57 s)；
    846cc18 一律 129 s。開頭只有前 k 片底噪 (第 k 片觸發)：k＝3 → 105 s、k＝5 → 93 s (都 > 60 s)。
    PC 12-23 修 P241 低1／P242 低1 後 (第 2 片就觸發)：一律 117 s＝846cc18 的 129 s 少第 1 片的 12.4 s，不再隨 short 的位置變短。"""
    if _keep_overflow_fires(m):
        pytest.skip("候選修正已套用 (名額外片留下就觸發)，門檻數字不適用")
    got = [_threshold(m, monkeypatch, _all_noise_cut(L, g), "post") for g in range(5)]
    assert got == [117] * 5
    assert _threshold(m, monkeypatch, _all_noise_cut(L, 4), "pre") == 129
    for k, want in ((3, 117), (5, 117)):
        kinds = [_nhead(L, "ms")] * k + [R._head(L, "ms")] * (6 - k) + [R._head(L, "ms")] + ["short"] + [R._trig(L, "ms")] * 3
        assert _threshold(m, monkeypatch, kinds, "post") == want


@pytest.mark.parametrize("lang", L4)
def test_i3_noise_head_delays_whisper_vs_5e7488d(m, monkeypatch, lang):
    """底噪長度的片不觸發的代價 (和修正前 5e7488d 比；用 P240 的 post＝觸發後 delay 秒載好)：
    中＝中文會議中段標 en 的「嗯。」＋「OK」(2 片都只記下)：整場不觸發 (5e7488d 會在第一片觸發、卸 LLM)；第 3 片底噪長度的要比對片
    名額滿要當場比對 → 照樣觸發；
    日／韓／英＝外語會議開頭 2 片底噪長度：第 2 片 (夠長) 才觸發，第一個當場比對的片等 Whisper 多 1 片的時間。欄位和 846cc18 相同。
    PC 12-23 修 P241 低1／P242 低1 後：第 2 個記下的片 (用掉最後一個 DEFER_MAX 名額) 就觸發。中文會議那 2 片 (「嗯。」「OK」) 現在
    第 16 片觸發、卸 LLM (之前整場不觸發)，Whisper 0 次、欄位相同；第 3 片要當場比對時 Whisper 已載好。日／韓／英第 1 片觸發。
    (.228 已存 139 份中文為主場次沒有一份是兩片底噪用完名額，verify/quota_noise_count.py。)"""
    if lang == "zh":
        kinds = R.zh_meeting(mid="n_zh")
        kinds[16] = "zh_en"
        pre, post = _pair(m, monkeypatch, kinds, 13.0)
        assert post.fires == [(16, 102.4)] and post.fakes.whisper_calls == [] and R._fields(post) == R._fields(pre)
        kinds[20] = "n_zh"
        pre, post = _pair(m, monkeypatch, kinds, 13.0)
        assert post.fires == [(16, 102.4)] and _calls_ok(post) and R._fields(post) == R._fields(pre)
        return
    L = lang
    kinds = [_nhead(L, "fr")] * 2 + R.foreign_meeting(L, "fr", n_head=4, first_en=False)
    pre, post = _pair(m, monkeypatch, kinds, 13.0)
    assert post.fires[0][0] == 1 and _calls_ok(post) and R._fields(post) == R._fields(pre)


# =====================================================================================================================
# 請看 4：tail_only 競態窗
# =====================================================================================================================

@pytest.mark.parametrize("lang", L4)
def test_i4_tail_blocks_fire_in_every_state(m, monkeypatch, lang):
    """tail_only 之後 defer 不論名額滿、外語模式、夠長都不觸發 (fire 有 not tail)；回 False (呼叫端照當場比對；沒觸發過時 Whisper 回 None)。"""
    sv_lang, short, long_ = TXT[lang]
    early = sv_lang in ("<|ja|>", "<|ko|>")
    for state in ("tail", "tail_fm"):
        for text in (short, long_):
            guard = _state_guard(m, monkeypatch, state, early)
            guard._deferred_total = m.g.EARLY_DEFER_MAX
            calls = []
            guard.on_first_need = lambda: calls.append(1)
            assert guard.defer(np.zeros(4), sv_lang, text, {}, early=early) is False and calls == []


@pytest.mark.parametrize("lang", L4)
def test_i4_tail_flip_race_with_noise_pending(m, monkeypatch, lang):
    """尾端競態 (should_probe 之後、defer 之前才設 tail_only；P240 提醒4) 碰上前面只記下的底噪長度片：這片不觸發、當場比對回 None，
    前面記下的片補比對也全回 None (NPU 上是 LLM)。846cc18 Whisper 開錄就載好、5e7488d 第一片就觸發，這幾片都有 Whisper 的字。
    中＝標 en 的「嗯。」×2＋「OK」：Whisper 寫的也是中文／OK，沒有票 → 即時稿、票、錄完的稿相同，只差存檔的 wtext。
    日／韓／英＝外語被標 ja／ko 的底噪長度片×2＋標 en 的外語：846cc18 這 3 片都判外語 → 外語模式成立、即時稿補換開頭 2 片；
    4e04113 不換 (P239 低1 修正後才有的差別，窗只有 should_probe 到 defer 拿鎖之間；提醒)。
    PC 12-23 修 P241 低1／P242 低1 後：第 2 個記下的底噪片 (用掉最後一個 DEFER_MAX 名額) 就觸發，尾端那片和補比對都在 Whisper 上，
    欄位 (含存檔的 wtext、票、即時稿補換) 和 846cc18 相同。"""
    if lang == "zh":
        kinds = ["zh"] * 8 + ["n_zh", "n_zh", "zh_en"]
    else:
        kinds = ["zh"] * 4 + [_nhead(lang, "fr")] * 2 + [R._trig(lang, "fr")]
    at = len(kinds) - 1
    pre, post = _pair(m, monkeypatch, kinds, 13.0, flip_tail_at=at)
    assert len(post.fires) == 1 and post.fires[0][0] == at - 1
    assert post.fakes.npu and all(w == "Whisper" for _, w in post.fakes.npu)
    assert all(w == "Whisper" for _, w in pre.fakes.npu)
    assert R._fields(post) == R._fields(pre)


@pytest.mark.parametrize("lang", L4)
def test_i4_tail_set_while_ensure_npu_running_still_releases(m, mm, monkeypatch, lang):
    """P240 低1 修正的剩餘窗：worker 看 tail_only (False) 之後、ensure_npu() (重啟 hailo-ollama，數秒) 進行中錄音才結束 → 照樣卸 LLM，
    重啟和錄完的 _switch_hailo_phase(False)／紀要第一個請求重疊。修正只擋「取消預先整理等完時已錄完」；記錄現況 (提醒)。"""
    sv_lang, _, long_ = TXT[lang]
    early = sv_lang in ("<|ja|>", "<|ko|>")
    loop, th = R._loop_thread()
    order = []
    done = threading.Event()
    guard = m.g.ForeignLangGuard(clock=lambda: 0.0)

    def ensure():
        order.append(("release_start", guard.tail_only))
        guard.tail_only = True          # 重啟中錄音結束
        order.append("release_end")
    monkeypatch.setattr(mm, "_warm_whisper_for_lang_guard", lambda gd: (order.append(("warm", gd.tail_only)), done.set()))
    guard.on_first_need = mm.lazy_npu_on_first_need(guard, loop, ensure, lambda: None)
    assert guard.defer(np.zeros(4), sv_lang, long_, {}, early=early) is True
    assert done.wait(5)
    assert order == [("release_start", False), "release_end", ("warm", True)]
    R._stop(loop, th)


@pytest.mark.parametrize("lang", L4)
def test_i4_tail_set_during_premap_cancel_skips_release(m, mm, monkeypatch, lang):
    """P240 低1 修好的那段 (中日韓英)：取消預先整理要等的期間錄音結束 → 不卸 LLM，warm 照叫 (它自己看 tail_only 不載)。"""
    import asyncio
    sv_lang, _, long_ = TXT[lang]
    early = sv_lang in ("<|ja|>", "<|ko|>")
    loop, th = R._loop_thread()
    gate, started = threading.Event(), threading.Event()

    async def premap():
        started.set()
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            await asyncio.get_running_loop().run_in_executor(None, gate.wait, 5)
            raise

    async def mk():
        return asyncio.ensure_future(premap())
    task = asyncio.run_coroutine_threadsafe(mk(), loop).result(5)
    assert started.wait(5)
    order, done = [], threading.Event()
    monkeypatch.setattr(mm, "_warm_whisper_for_lang_guard", lambda gd: (order.append("warm"), done.set()))
    guard = m.g.ForeignLangGuard(clock=lambda: 0.0)
    guard.on_first_need = mm.lazy_npu_on_first_need(guard, loop, lambda: order.append("release"), lambda: task, wait_s=5.0)
    assert guard.defer(np.zeros(4), sv_lang, long_, {}, early=early) is True
    guard.tail_only = True
    gate.set()
    assert done.wait(10)
    assert order == ["warm"]
    R._stop(loop, th)


# =====================================================================================================================
# 請看 5：開關關掉 (PI5_LANG_GUARD_LAZY_NPU=0) 和 846cc18 逐場相同
# =====================================================================================================================

def _noise_sessions(lang):
    if lang == "zh":
        k = R.zh_meeting(mid="n_zh")
        k[15] = "zh_en"
        return [k, R.zh_meeting(mid="zh_ko"), ["zh"] * 6 + ["n_zh", "n_zh", "short"] + ["zh"] * 6]
    if lang == "en":
        return [["n_en", "n_en"] + ["en_ok"] * 10, ovf_noise("en", "ms", True, 6), ovf_noise("en", "ms", False, 2)]
    return [[f"n_{lang}_ok"] * 3 + [f"{lang}_ok"] * 9, ovf_noise(lang, "es", True, 6), ovf_noise(lang, "fr", False, 3)]


@pytest.mark.parametrize("lang", L4)
def test_i5_flag_off_noise_sessions_equal(m, monkeypatch, lang):
    """開關關掉 (開錄接線用 meeting_minutes 原始碼 exec、LANG_GUARD_LAZY_NPU＝False)：含底噪長度片的場次 × 延遲 0／13／60，
    欄位、即時稿落後、等 Whisper 的時間都和 846cc18 (pre) 相同，回呼不掛。開關開著：延遲 0／13 欄位相同。"""
    for kinds in _noise_sessions(lang):
        for d in DELAYS:
            pre = R._run_timed(m, monkeypatch, kinds, "pre", d)
            off = R._run_timed(m, monkeypatch, kinds, wire=False, delay=d)
            assert off.fires == [] and off.guard.on_first_need is None
            assert R._fields(off) == R._fields(pre) and off.lag == pre.lag and off.fakes.waits == pre.fakes.waits
            if d < 60:
                on = R._run_timed(m, monkeypatch, kinds, wire=True, delay=d)
                assert R._fields(on) == R._fields(pre)


# =====================================================================================================================
# PC 補充 (P239 低2 為什麼還是 XFAIL)：錄音中續命的行為測試 — 真的跑一次 main._alt_llm_keep_warm_loop
# =====================================================================================================================

class _StopLoop(BaseException):
    """迴圈的 except Exception 接不到 (BaseException)，用來在第 2 次 sleep 時結束 while True。"""


def _keep_warm_fns():
    src = (T.CD / "main.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    want = ("_next_meeting_keeps_llm", "_next_meeting_warm_llm", "_alt_llm_keep_warm_loop")
    return "\n\n".join(ast.get_source_segment(src, n) for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in want)


@pytest.fixture
def keep_warm(m, mm, monkeypatch):
    import asr_language
    import importlib
    import npu_share
    import qwen_worker
    import refine_transcript
    st = {"lang": "auto", "pref": "sensevoice", "pause": "recording", "lazy": True}
    monkeypatch.setattr(asr_language, "load_asr_language", lambda: st["lang"])
    monkeypatch.setattr(m.vp, "load_live_asr_preference", lambda: st["pref"])
    monkeypatch.setattr(npu_share, "npu_models", lambda: {"live_translate_engine": "llm"})
    monkeypatch.setattr(refine_transcript, "check_available", lambda: None)
    monkeypatch.setattr(qwen_worker, "check_available", lambda e: None)
    rec = {"refresh": [], "warm": [], "prewarm": []}
    monkeypatch.setattr(npu_share, "alt_llm_refresh_while_recording", lambda v: rec["refresh"].append(v) or False)
    monkeypatch.setattr(npu_share, "alt_llm_warm_needed", lambda v, busy: rec["warm"].append((v, busy)) or False)
    lb = importlib.import_module("llm_backend")   # 呼叫時才 import 的那份 (test_hailo550_env 會重載它)
    monkeypatch.setattr(lb, "prewarm_hailo", lambda **k: rec["prewarm"].append(k) or True)
    sleeps = [0]

    def sleep(_s):
        sleeps[0] += 1
        if sleeps[0] > 1:
            raise _StopLoop()
    fake_time = types.SimpleNamespace(sleep=sleep, monotonic=lambda: 1000.0, time=lambda: 1000.0)

    def run():
        monkeypatch.setattr(mm, "LANG_GUARD_LAZY_NPU", st["lazy"])
        sleeps[0] = 0
        ns = {"time": fake_time, "_npu_pause_reason": lambda: st["pause"], "Optional": None}
        exec(compile(_keep_warm_fns(), "<main keep-warm>", "exec"), ns)
        with pytest.raises(_StopLoop):
            ns["_alt_llm_keep_warm_loop"]()
    return st, rec, run


@pytest.mark.parametrize("lazy", [True, False], ids=["lazy_on", "lazy_off"])
@pytest.mark.parametrize("lang", ["auto", "zh", "ja", "ko", "en"])
def test_p239l2_keep_warm_loop_refresh_arg(keep_warm, lang, lazy):
    """錄音中 (pause＝recording) 跑一圈 keep-warm 迴圈：語系自動＋SenseVoice → alt_llm_refresh_while_recording 收到 False (不續命、不送 prewarm)；
    語系固定 (中日韓英)＋SenseVoice → 收到 True (續命判斷照舊；npu_share 那層的交錯窗還在，見 test_p239l2_fixed_language_window_kept)。開關開關都一樣。"""
    st, rec, run = keep_warm
    st["lang"], st["lazy"] = lang, lazy
    run()
    assert rec["refresh"] == [lang != "auto"] and rec["warm"] == [] and rec["prewarm"] == []


@pytest.mark.parametrize("lazy", [True, False], ids=["lazy_on", "lazy_off"])
@pytest.mark.parametrize("lang", ["auto", "zh", "ja", "ko", "en"])
def test_p239l2_keep_warm_loop_idle_uses_warm_llm(keep_warm, lang, lazy):
    """閒置 (pause＝None) 跑一圈：alt_llm_warm_needed 收到 _next_meeting_warm_llm()＝語系固定 True；語系自動＝開關開著才 True。"""
    st, rec, run = keep_warm
    st["lang"], st["lazy"], st["pause"] = lang, lazy, None
    run()
    assert rec["refresh"] == [] and rec["warm"] == [(lang != "auto" or lazy, False)]


@pytest.mark.parametrize("lang", ["zh", "ja", "ko", "en"])
def test_p239l2_fixed_language_window_kept(keep_warm, lang):
    """語系固定＋SenseVoice 的場次：錄音中續命照舊 (refresh(True))；開錄後才知道收音是藍牙、即時稿退回 Whisper 時
    meeting_minutes 在錄音中卸 LLM (decide_live_engine → _ensure_npu_for_whisper)。這兩件事同時發生就是 P239 低2 的 npu_share 交錯窗。
    這條在 90d1718 就有 (報告列 90d1718 的行號；npu_share.py／llm_backend.py 在 90d1718..4e04113 沒有改)。"""
    st, rec, run = keep_warm
    st["lang"] = lang
    run()
    assert rec["refresh"] == [True]
    src = T.MM_SRC
    i = src.index('if live_engine == "whisper":     # 預期 SenseVoice 但這台／藍牙收音改用 Whisper：現在才卸 LLM')
    assert "_ensure_npu_for_whisper()" in src[i:i + 200]


def test_p239l2_keep_warm_harness_reaches_prewarm(keep_warm, monkeypatch):
    """harness 自己的對照：refresh 回 True 時迴圈真的送 prewarm (wait_ready_sec＝5.0、「錄音中續命」)，證明上面兩條不是迴圈沒跑到。"""
    import npu_share
    st, rec, run = keep_warm
    st["lang"] = "zh"
    monkeypatch.setattr(npu_share, "alt_llm_refresh_while_recording", lambda v: rec["refresh"].append(v) or True)
    run()
    assert rec["refresh"] == [True] and len(rec["prewarm"]) == 1 and rec["prewarm"][0]["wait_ready_sec"] == 5.0
