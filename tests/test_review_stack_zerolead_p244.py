# -*- coding: utf-8 -*-
"""P244 (agy@mac，2026-12-23)：複審疊合版 (⑦⑧⑨⑩) 的零提前量修正 (0044＝7d4eea1) 和「等卸 LLM 做完再載 Whisper」(0045＝2237240，PC 6a6fd7b)。只報不修。

審查對象：git diff c633b75 2237240。疊合前＝846cc18 (⑦⑧⑨)，上一版＝4e04113 (0042，P242 審的)，再前一版＝5e7488d。
報告：~/wrk_herdr_agy/mac_reports/P244-localnote-stack-zerolead.md。
這個檔只在這個分支上跑：ForeignLangGuard.defer 的原始碼裡沒有 fills_quota 或 sv_lang_guard 沒有 short_latin_garbage 就整檔 skip。

做法：
- 沿用 P240 的 harness (tests/test_review_stack_7_8_9_10_p240.py 的 _run_timed：真的切片迴圈＋錄完收尾原始碼、假時鐘) 和 P242 的
  底噪長度切片種類、門檻掃描 (tests/test_review_stack_rereview_p242.py)。只 import、不改。
  pre＝846cc18 的做法 (開錄後 delay 秒 Whisper 載好、不掛回呼)；post＝2237240 (觸發後 delay 秒才載好；還沒觸發時 NPU 上是 LLM，
  叫 Whisper → RuntimeError、whisper_probe_npu 回 None)。
- 對照版本用「換掉 defer 一行」的複本 (_variant：從 defer 的原始碼換字串、在 sv_lang_guard 命名空間的拷貝裡 exec，monkeypatch.setattr 換上，
  測試結束自動還原；不改 code_dispatcher/)：nofq＝4e04113 (沒有 fills_quota)、early＝fills_quota 改用 EARLY_DEFER_MAX、
  first＝5e7488d (記下的片都觸發，不看長度)。
- Whisper 呼叫記「在第幾片處理時叫的」(_LeadFakes 記最後一次 SenseVoice 的片號)，提前量＝叫 Whisper 的片號 − 觸發的片號。
- 中日韓英輸入：每一項都有。中＝中文會議 (標 en 的「嗯。」「OK」)；日／韓＝真的日／韓文會議，以及外語被標 ja／ko；
  英＝英文會議，以及英文被標 ko。外語會議的對照：馬來 (ms)、西 (es)、法 (fr)。
- 隨機：random.Random(SEED＝2441)，N＝320 場 (含開頭 1～6 片底噪長度的日／韓／英片、名額滿、名額外、尾端 tail_only、
  should_probe 後才設 tail_only 的競態、外語模式成立前後)。
- meeting_minutes 的回呼 (lazy_npu_on_first_need／_warm_whisper_for_lang_guard)：假 stt_worker 用 monkeypatch.setitem(sys.modules, …) 換，
  假的卸 LLM 執行緒用 threading.Thread 子類別 (記 join 的 timeout)；執行緒只用 threading.Event 控制 (等待上限 5 s)，不真的 sleep
  (mm.time.sleep 換成記錄用的假函式)。
- 會失敗的 (審查判定為問題的) 寫 strict xfail；不改 code_dispatcher/、hailo_whisper/、tools/e2e/，也不改 PC 的測試檔。
- 字元：檔案是 UTF-8。日文、韓文、法／西／馬來文直接寫；這個檔沒有全形空白 (U+3000)、零寬字元 (U+200B 等)、半形片假名、
  Jamo、全形拉丁字母。
- 測試執行時不呼叫 git，不讀真的 live_asr.json、紀要、逐字稿；人名用「王經理」這類假名。
未在 Windows／Pi 驗證；未用真實資料驗證 (只用自己造的切片文字、合成音訊)。
"""
import ast
import inspect
import random
import sys
import textwrap
import threading
import types

import pytest

import test_review_sv_early_p228 as T

_SRC_DEFER = T.GUARD_SRC[T.GUARD_SRC.find("def defer("):T.GUARD_SRC.find("def _fire_first_need(")]
_HAS = "fills_quota" in _SRC_DEFER and "def short_latin_garbage(" in T.GUARD_SRC
if not _HAS:
    pytest.skip("這檔只審 ⑦⑧⑨＋⑩ 疊合、含零提前量修正的分支 (defer 有 fills_quota＋short_latin_garbage)", allow_module_level=True)

import test_review_stack_7_8_9_10_p240 as R  # noqa: E402
import test_review_stack_rereview_p242 as P2  # noqa: E402
from test_review_sv_early_p228 import m  # noqa: E402,F401  (module fixture)
from test_review_stack_7_8_9_10_p240 import mm  # noqa: E402,F401  (module fixture)

SEED, N = 2441, 320
L4 = ["zh", "ja", "ko", "en"]
DELAYS = R.DELAYS
WARM, COLD = 5.8, 19.9   # Whisper-Medium 載入：頁快取熱 5.8 s (v46)、冷 19.2–19.9 s (npu_share 的註解，12-05 alt_warm_e2e)


@pytest.fixture(autouse=True)
def _noise_kinds(monkeypatch):
    for k, v in P2.NX.items():
        monkeypatch.setitem(R.X, k, v)


# ---- 對照版本：只換 defer 裡的一行 ----

_FQ = "fills_quota = deferred and self._deferred_total + 1 >= DEFER_MAX"
_FIRE = "fire = not tail and (full or fm or long_enough or fills_quota)"
VARIANTS = {
    "cur": [],
    "nofq": [(_FQ, "fills_quota = False")],                                                        # 4e04113
    "early": [(_FQ, "fills_quota = deferred and self._deferred_total + 1 >= EARLY_DEFER_MAX")],                 # PC 請看 2 的對照
    "early_if": [(_FQ, "fills_quota = deferred and self._deferred_total + 1 >= (EARLY_DEFER_MAX if early else DEFER_MAX)")],
    "first": [(_FIRE, "fire = not tail")],                                                         # 5e7488d (記下的片都觸發)
}


def _variant(m, monkeypatch, name):
    if not VARIANTS[name]:
        return
    src = textwrap.dedent(inspect.getsource(m.g.ForeignLangGuard.defer))
    for a, b in VARIANTS[name]:
        assert src.count(a) == 1, a
        src = src.replace(a, b)
    ns = dict(vars(m.g))
    exec(compile(src, "<defer-" + name + ">", "exec"), ns)
    monkeypatch.setattr(m.g.ForeignLangGuard, "defer", ns["defer"])


class _LeadFakes(R._TimedFakes):
    """記每次叫 Whisper 時正在處理第幾片 (最後一次 SenseVoice 的片號)、時間、NPU 上是什麼。"""

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.cur, self.at = -1, []

    def sv(self, audio, language=None):
        self.cur = int(audio[0])
        return super().sv(audio, language)

    def whisper(self, audio, language=None, **kw):
        self.at.append((self.cur, int(audio[0]), round(self.now[0], 3), "LLM" if self.ready[0] is None else "Whisper"))
        return super().whisper(audio, language, **kw)


class _FailFakes(_LeadFakes):
    """失敗模型：Whisper 還沒載好 (now < ready) 就叫 → 丟例外 (不排隊等)。"""

    def whisper(self, audio, language=None, **kw):
        r = self.ready[0]
        if r is not None and self.now[0] < r:
            self.at.append((self.cur, int(audio[0]), round(self.now[0], 3), "loading"))
            self.whisper_calls.append(int(audio[0]))
            self.npu.append((int(audio[0]), "loading"))
            raise RuntimeError("fake: Whisper 還在載入")
        return super().whisper(audio, language, **kw)


def run(m, monkeypatch, kinds, version="post", delay=13.0, variant="cur", fail=False, **kw):
    """一場 (R._run_timed)；variant＝對照版本的 defer，fail＝失敗模型。換掉的東西在這場跑完就還原 (monkeypatch.context)。"""
    with monkeypatch.context() as mp:
        mp.setattr(R, "_TimedFakes", _FailFakes if fail else _LeadFakes)
        _variant(m, mp, variant)
        return R._run_timed(m, mp, kinds, version, float(delay), **kw)


def live_calls(r):
    """錄音中 (不含錄完補比對) 的 Whisper 呼叫：(處理第幾片, 補的是第幾片, 時間, NPU 上是什麼)。"""
    return r.fakes.at[:r.n_live]


def leads(r):
    """每次錄音中叫 Whisper 的提前量 (片)：叫的片號 − 觸發的片號；沒觸發＝None。"""
    if not r.fires:
        return [None for _ in live_calls(r)]
    f = r.fires[0][0]
    return [c - f for c, _, _, _ in live_calls(r)]


def onset(r):
    on = r.guard._foreign_on_times
    return round(on[0], 1) if on else None



def _rand_kinds(rnd):
    """P242 的隨機場次 (開頭 1～6 片底噪長度的日／韓片、名額滿、名額外、外語會議前後)，另 1/4 場開頭加 1～3 片標 en 的「Yes.」。"""
    kinds = P2._rand_kinds(rnd)
    if rnd.random() < 0.25:
        kinds = ["n_en"] * rnd.randint(1, 3) + kinds
    return kinds


# =====================================================================================================================
# 請看 1：零提前量修好了沒 (每一次叫 Whisper 都在觸發的下一片以後)
# =====================================================================================================================

def test_z1_random_lead_invariant(m, monkeypatch):
    """隨機 N 場 (SEED)：觸發最多 1 次；錄音中每一次叫 Whisper 都在觸發那片的下一片以後 (提前量 ≥ 1 片)；名額外留下的片
    (keep_overflow) 一定在觸發之後。唯一的例外是 should_probe 之後、defer 拿鎖之前才設 tail_only 的競態 (沒觸發就在 LLM 上叫 Whisper，
    見 test_z1_tail_race_whisper_on_llm)：例外的場次全部是這個形狀。"""
    rnd = random.Random(SEED)
    n_fired = n_called = n_flip = 0
    lead_hist, races = {}, []
    for i in range(N):
        kinds = _rand_kinds(rnd)
        d = DELAYS[i % 3]
        tail_from = None if rnd.random() < 0.7 else max(1, len(kinds) - rnd.randint(1, 3))
        flip = rnd.randrange(len(kinds)) if tail_from is None and rnd.random() < 0.2 else None
        n_flip += flip is not None
        r = run(m, monkeypatch, kinds, "post", d, tail_from=tail_from, flip_tail_at=flip)
        assert len(r.fires) <= 1, kinds
        for (c, k, t, w), lead in zip(live_calls(r), leads(r)):
            if lead is None or lead < 1:
                assert flip == c and w == "LLM" and (not r.fires or r.fires[0][0] > c), (kinds, flip, r.fires, (c, k, w))
                races.append(i)
            else:
                assert w == "Whisper"
                lead_hist[lead] = lead_hist.get(lead, 0) + 1
        for kk in r.kept:
            assert r.fires and r.fires[0][0] < kk, (kinds, kk)
        n_fired += bool(r.fires)
        n_called += bool(live_calls(r))
    assert sorted(set(races)) == [6]          # 唯一的例外：第 6 場 (flip 在第 1 片、前面 1 片記下)
    assert n_fired == 318 and n_called == 302 and n_flip > 40
    assert min(lead_hist) == 1 and lead_hist[1] == 138


@pytest.mark.xfail(strict=True, reason="P244 提醒1 (P240 提醒4 的延伸)：should_probe 之後、defer 拿鎖之前才設 tail_only，"
                                       "這片還沒觸發 (記下的片不到 DEFER_MAX) → defer 回 False 不觸發，呼叫端在 LLM 上叫 Whisper "
                                       "(RuntimeError、e2e 留錯誤行)；846cc18 開錄就載好")
@pytest.mark.parametrize("lang", L4)
def test_z1_tail_race_whisper_on_llm(m, monkeypatch, lang):
    """最短例子：中＝中文會議第一片標 en 的「OK」；日／韓＝真日／韓文「はい。」「네.」記下 1 片後標 en 的「Yes.」；英＝第一片「Yes.」。
    這片 should_probe 之後才設 tail_only (錄音剛結束)。不變量：沒觸發就不在 LLM 上叫 Whisper。"""
    kinds = {"zh": ["zh", "zh_en"], "ja": ["n_ja_ok", "n_en"], "ko": ["n_ko_ok", "n_en"], "en": ["n_en"]}[lang]
    at = len(kinds) - 1
    r = run(m, monkeypatch, kinds, "post", 13.0, flip_tail_at=at)
    assert all(w == "Whisper" for *_, w in live_calls(r)), (r.fires, live_calls(r))


@pytest.mark.parametrize("L,F", [("ja", "ms"), ("ko", "es"), ("en", "fr")])
@pytest.mark.parametrize("nh", [0, 1, 2], ids=["noise0", "noise1", "noise2"])
def test_z1_foreign_mode_just_established(m, monkeypatch, L, F, nh):
    """外語模式剛成立 (第 3 票) 的下一片走 fm 路徑當場比對：觸發早就發生 (提前量 ≥ 1)，NPU 上一定是 Whisper；欄位和 846cc18 相同。"""
    kinds = [P2._nhead(L, F)] * nh + R.foreign_meeting(L, F)
    pre, post = run(m, monkeypatch, kinds, "pre", 13.0), run(m, monkeypatch, kinds, "post", 13.0)
    assert post.fm_end and onset(post) is not None
    assert post.fires and min(leads(post)) >= 1 and all(w == "Whisper" for *_, w in live_calls(post))
    assert R._fields(post) == R._fields(pre)


MIX = {   # 名額 6 (early) 和 DEFER_MAX 2 混著：(切片, 觸發的片號, 第一次叫 Whisper 的片號)；片號 0 起
    "zh": (["zh"] * 3 + ["n_zh", "n_zh", "zh_en"], 4, 5),           # 中文會議：標 en 的「嗯。」×2 → 第 2 片觸發、第 3 片當場比對
    "ja": (["n_ja_ms", "n_en", "t_ms"], 1, 2),                      # early 1 片＋一般 1 片 → 一般那片用掉最後一個名額
    "ko": (["n_ko_es", "n_en", "t_es"], 1, 2),
    "en": (["n_en", "n_en_en", "t_en"], 1, 2),                      # 一般 1 片＋early 1 片 (英文被標 ko)
    "ja6": (["n_ja_ms"] * 6 + ["h_ja_ms"] * 2 + ["t_ms"] * 3, 1, 8),  # early 6 片都是底噪 → 第 2 片觸發，名額外 2 片
}


@pytest.mark.parametrize("name", list(MIX))
def test_z1_early_and_defer_max_mixed(m, monkeypatch, name):
    """early 名額 6 和 DEFER_MAX 2 混著：觸發一律在第 2 個記下的片 (用掉最後一個 DEFER_MAX 名額)，第一次叫 Whisper 晚 ≥ 1 片。
    對照：nofq (4e04113) 都是零提前量 (觸發片＝第一次叫 Whisper 的片)；欄位和 846cc18 相同。"""
    kinds, f, c = MIX[name]
    r = run(m, monkeypatch, kinds, "post", 13.0)
    assert r.fires[0][0] == f and live_calls(r)[0][0] == c and min(leads(r)) >= 1
    old = run(m, monkeypatch, kinds, "post", 13.0, variant="nofq")
    assert old.fires[0][0] == live_calls(old)[0][0] == c          # 4e04113：零提前量
    assert R._fields(r) == R._fields(run(m, monkeypatch, kinds, "pre", 13.0))


@pytest.mark.parametrize("lang", L4)
def test_z1_two_threads_fill_then_full(m, lang):
    """兩條執行緒：A 是底噪長度、記下時用掉最後一個 DEFER_MAX 名額 (fills_quota → 觸發)，設好 _need_fired、放開 _need_lock、還沒叫回呼時停住；
    B 名額滿 → 看到已觸發、不叫回呼、回 False (呼叫端這時就叫 Whisper，零提前量)。P242 提醒3 照舊 (4e04113 時 A 不觸發、B 自己叫回呼)。
    產品裡 defer 只有切片 worker 一條執行緒呼叫 (P240 test_i1_single_caller_static)，不會發生；記錄現況。"""
    sv_lang, short, _ = P2.TXT[lang]
    early = sv_lang in ("<|ja|>", "<|ko|>")
    log = []
    paused, go = threading.Event(), threading.Event()
    guard = m.g.ForeignLangGuard(clock=lambda: 0.0)
    guard._deferred_total = m.g.DEFER_MAX - 1
    guard._need_lock = P2._OwnerLock("need", log, pause_after_release=("A", go, paused))
    calls = []
    guard.on_first_need = lambda: calls.append(threading.current_thread().name)
    ra = []
    a = threading.Thread(target=lambda: ra.append(guard.defer(T.np.zeros(4), sv_lang, short, {}, early=early)), name="A")
    a.start()
    assert paused.wait(5)
    out = []
    b = threading.Thread(target=lambda: out.append((guard.defer(T.np.zeros(4), "<|en|>", short, {}), list(calls))), name="B")
    b.start()
    b.join(5)
    assert out == [(False, [])]
    go.set()
    a.join(5)
    assert ra == [True] and calls == ["A"]


# =====================================================================================================================
# PC 說法 1：keep_overflow 也觸發那行是死碼
# =====================================================================================================================

def _keep_overflow_fires(m, monkeypatch):
    """P242 候選修正：keep_overflow 留下片時也觸發 (只在測試裡換上，結束還原)。"""
    src = textwrap.dedent(inspect.getsource(m.g.ForeignLangGuard.keep_overflow))
    tail = "\n    return True\n"
    assert src.endswith(tail)
    src = src[:-len(tail)] + "\n    self._fire_first_need()\n    return True\n"
    ns = dict(vars(m.g))
    exec(compile(src, "<keep_overflow-fire>", "exec"), ns)
    monkeypatch.setattr(m.g.ForeignLangGuard, "keep_overflow", ns["keep_overflow"])


def test_c1_keep_overflow_fire_is_dead_code_random(m, monkeypatch):
    """隨機 200 場 (SEED＋2，含尾端、競態)：換上「keep_overflow 也觸發」之後，觸發的片、時間、Whisper 呼叫、欄位逐場相同 → 那行永遠不多觸發。"""
    rnd = random.Random(SEED + 2)
    n_kept = 0
    for i in range(200):
        kinds = _rand_kinds(rnd)
        tail_from = None if rnd.random() < 0.7 else max(1, len(kinds) - rnd.randint(1, 3))
        flip = rnd.randrange(len(kinds)) if tail_from is None and rnd.random() < 0.2 else None
        a = run(m, monkeypatch, kinds, "post", DELAYS[i % 3], tail_from=tail_from, flip_tail_at=flip)
        with monkeypatch.context() as mp:
            _keep_overflow_fires(m, mp)
            b = run(m, mp, kinds, "post", DELAYS[i % 3], tail_from=tail_from, flip_tail_at=flip)
        assert a.fires == b.fires and a.fakes.at == b.fakes.at and R._fields(a) == R._fields(b), kinds
        n_kept += bool(a.kept)
    assert n_kept > 30
    with monkeypatch.context() as mp:   # 換上的那行真的會觸發 (沒觸發過、名額已滿時)
        _keep_overflow_fires(m, mp)
        g = m.g.ForeignLangGuard(clock=lambda: 0.0)
        fired = []
        g.on_first_need = lambda: fired.append(1)
        g._deferred_total = m.g.EARLY_DEFER_MAX
        assert g.keep_overflow(T.np.zeros(4), "<|ko|>", "네.", {}) is True and fired == [1]


@pytest.mark.parametrize("lang", ["ja", "ko", "en"])
def test_c1_keep_overflow_true_implies_fired(m, lang):
    """直接呼叫：記滿 EARLY_DEFER_MAX 片 (中間夾 take_pending、drop_extra_early) 後 keep_overflow 回 True 時 _need_fired 一定已是 True；
    _deferred_total 只會 += 1 (take_pending／drop_extra_early 不改)，tail_only 設了不回頭 (keep_overflow 也看 tail_only)。"""
    sv_lang, short, _ = P2.TXT[lang] if lang != "en" else ("<|ko|>", "네.", "")
    guard = m.g.ForeignLangGuard(clock=lambda: 0.0)
    calls = []
    guard.on_first_need = lambda: calls.append(1)
    for j in range(m.g.EARLY_DEFER_MAX):
        assert guard.defer(T.np.zeros(4), sv_lang, short, {}, early=True) is True
        if j == 2:
            guard.take_pending(0.0)
            guard.drop_extra_early(sv_lang, short, None)
        assert calls == ([] if j == 0 else [1])
    assert guard._deferred_total == m.g.EARLY_DEFER_MAX
    assert guard.keep_overflow(T.np.zeros(4), sv_lang, short, {}) is True and guard._need_fired and calls == [1]


def test_c1_deferred_total_only_increments_and_wired_first(m):
    """靜態：_deferred_total 只在 __init__ 設 0、defer 裡 += 1；開錄接線先設 on_first_need 才開切片 worker (第 2 個記下的片一定叫得到回呼)。"""
    tree = ast.parse(T.GUARD_SRC)
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "ForeignLangGuard")
    writes = []
    for fn in [n for n in cls.body if isinstance(n, ast.FunctionDef)]:
        for node in ast.walk(fn):
            if isinstance(node, (ast.Assign, ast.AugAssign)):
                tg = node.targets if isinstance(node, ast.Assign) else [node.target]
                if any(ast.unparse(t) == "self._deferred_total" for t in tg):
                    writes.append((fn.name, type(node).__name__, ast.unparse(node.value)))
    assert writes == [("__init__", "Assign", "0"), ("defer", "AugAssign", "1")]
    src = open(T.CD / "meeting_minutes.py", encoding="utf-8").read()
    i = src.index("lang_guard.on_first_need = lazy_npu_on_first_need(")
    assert i < src.index("chunk_worker_task = asyncio.create_task(_chunk_stt_worker())", i)


# =====================================================================================================================
# PC 說法 2：fills_quota 用 DEFER_MAX 而不是 EARLY_DEFER_MAX
# PC 說法 3：⑧ 的 90 s 時效回到不縮短 (846cc18 和 2237240 並列、門檻掃描)
# =====================================================================================================================

@pytest.mark.parametrize("name", ["zh", "ja", "ko", "en"])
def test_c2_early_defer_max_would_bring_back_zero_lead(m, monkeypatch, name):
    """如果 fills_quota 用 EARLY_DEFER_MAX：一般要比對的片 (標 en) 記下 2 片後就是名額滿，用掉最後一個 DEFER_MAX 名額的片不觸發 →
    第 3 個要比對的片觸發＝當場叫 Whisper (零提前量，和 4e04113 一樣)。DEFER_MAX (現行) 早 1 片觸發。"""
    kinds, f, c = MIX[name]
    cur = run(m, monkeypatch, kinds, "post", 13.0)
    alt = run(m, monkeypatch, kinds, "post", 13.0, variant="early")
    assert cur.fires[0][0] == f and live_calls(cur)[0][0] == c
    assert alt.fires[0][0] == live_calls(alt)[0][0] == c


@pytest.mark.parametrize("L,F", [("ja", "ms"), ("ko", "es"), ("en", "fr")])
def test_c2_all_early_noise_heads_fire_at_second(m, monkeypatch, L, F):
    """開頭 6 片 early 都是底噪長度 (片號 0 起)：現行片號 1 (12.4 s) 觸發；用 EARLY_DEFER_MAX 時片號 5 (36.4 s)；4e04113 第一個當場比對的片 (片號 8)。
    第一次叫 Whisper 都在片號 8 → 提前量 7／3／0 片。欄位 (名額外 2 片補上) 三版都和 846cc18 相同 (延遲 13 s)。"""
    kinds = MIX["ja6"][0] if L == "ja" else [P2._nhead(L, F)] * 6 + [R._head(L, F)] * 2 + [R._trig(L, F)] * 3
    pre = run(m, monkeypatch, kinds, "pre", 13.0)
    got = {}
    for v in ("cur", "early", "nofq"):
        r = run(m, monkeypatch, kinds, "post", 13.0, variant=v)
        got[v] = (r.fires, live_calls(r)[0][0])
        assert R._fields(r) == R._fields(pre)
    assert got == {"cur": ([(1, 12.4)], 8), "early": ([(5, 36.4)], 8), "nofq": ([(8, 54.4)], 8)}


def _thr(m, monkeypatch, kinds, version, variant="cur", hi=200):
    """名額外的片沒補上的最小延遲 (秒，整數，二分)；都補上回 None (同 P242 _threshold，多了 variant)。"""
    def cut(d):
        r = run(m, monkeypatch, kinds, version, d, variant=variant)
        return R._fields(r)["kept_backfilled"] != r.kept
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
def test_c3_window_thresholds_side_by_side(m, monkeypatch, L):
    """名額外的片 (90 s 時效) 補不上要的延遲 (s)：
    開頭 6 片都底噪 (P242 低1 的 short_at_11／12)：846cc18 129、2237240 117、4e04113 57／51、用 EARLY_DEFER_MAX 93、5e7488d 123；
    P240 的 _cut_kinds (開頭是夠長的片)：846cc18 129，其他版 123。→ 2237240 比 846cc18 少 12 s (第 2 片才觸發＝晚 1 片＋那片 0.4 s)，
    比 5e7488d 少 6 s；都遠大於 PC 估的最壞 60 s。"""
    for gap, old in ((4, 57), (5, 51)):
        k = P2._all_noise_cut(L, gap)
        assert [_thr(m, monkeypatch, k, "pre"), _thr(m, monkeypatch, k, "post"), _thr(m, monkeypatch, k, "post", "nofq"),
                _thr(m, monkeypatch, k, "post", "early"), _thr(m, monkeypatch, k, "post", "first")] == [129, 117, old, 93, 123]
    k = R._cut_kinds(L)
    assert [_thr(m, monkeypatch, k, "pre")] + [_thr(m, monkeypatch, k, "post", v) for v in ("cur", "nofq", "early", "first")] \
        == [129, 123, 123, 123, 123]


@pytest.mark.parametrize("early_call", [False, True], ids=["nocall", "call"])
@pytest.mark.parametrize("delay", DELAYS, ids=["d0", "d13", "d60"])
@pytest.mark.parametrize("L,F", [("ja", "ms"), ("ko", "es"), ("en", "fr")])
def test_c3_six_groups_and_all_noise(m, monkeypatch, L, F, delay, early_call):
    """P242 的 6 組 (延遲 0／13／60 × 觸發前有／沒有別的片當場叫 Whisper) ＋開頭 6 片都底噪 (short_at_11／12，延遲 60)：
    欄位 (含補上的名額外片) 都和 846cc18 相同，名額外的片全補上。"""
    for kinds in (R.ovf_case(L, F, early_call), P2.ovf_noise(L, F, early_call, 6)):
        pre, post = run(m, monkeypatch, kinds, "pre", delay), run(m, monkeypatch, kinds, "post", delay)
        assert R._fields(post) == R._fields(pre) and R._fields(post)["kept_backfilled"] == post.kept != []
    if delay == 60.0:
        for gap in (4, 5):
            k = P2._all_noise_cut(L, gap)
            pre, post = run(m, monkeypatch, k, "pre", 60.0), run(m, monkeypatch, k, "post", 60.0)
            assert R._fields(post)["kept_backfilled"] == R._fields(pre)["kept_backfilled"] == [6]


def test_c3_chinese_meeting_control(m, monkeypatch):
    """中文會議 (中段標 en 的「OK」、標 ko 的中文、「嗯。」×2) × 延遲 0／13／60：欄位和 846cc18 相同。"""
    for mid in ("zh_en", "zh_ko", "n_zh"):
        kinds = R.zh_meeting(mid=mid)
        for d in DELAYS:
            assert R._fields(run(m, monkeypatch, kinds, "post", d)) == R._fields(run(m, monkeypatch, kinds, "pre", d))


# =====================================================================================================================
# 請看 3：第 2 個記下的片觸發，白卸 LLM (觸發了、整場 Whisper 0 次) 有沒有增加
# =====================================================================================================================

def test_w3_wasted_release_random(m, monkeypatch):
    """隨機 N 場 (SEED＋1，延遲 13 s)：白卸的場次 2237240 12、4e04113 5、EARLY_DEFER_MAX 12、5e7488d 12。
    多出的 7 場 (4e04113 整場不觸發) 都是「記下的片全是底噪長度 (≥ 2 片)、之後沒有要當場比對的片」(開頭 6 片標 ja／ko 的底噪＋名額外)。"""
    rnd = random.Random(SEED + 1)
    cnt = {v: 0 for v in ("cur", "nofq", "early", "first")}
    extra = 0
    for _ in range(N):
        kinds = _rand_kinds(rnd)
        res = {v: run(m, monkeypatch, kinds, "post", 13.0, variant=v) for v in cnt}
        for v, r in res.items():
            cnt[v] += bool(r.fires) and not r.fakes.whisper_calls
        cur, old = res["cur"], res["nofq"]
        if cur.fires and not cur.fakes.whisper_calls and not old.fires:
            extra += 1
            dk = [i for i, o in enumerate(cur.outs) if o.get("probe_deferred")]
            assert len(dk) >= 2 and all(kinds[i].startswith("n_") for i in dk), kinds   # 底噪長度的種類都是 n_ 開頭
    assert cnt == {"cur": 12, "nofq": 5, "early": 12, "first": 12} and extra == 7


MEET = {
    "zh": lambda: (lambda k: k[:16] + ["zh_en"] + k[17:])(R.zh_meeting(mid="n_zh")),   # 中文會議「嗯。」(第 12 片)＋「OK」(第 16 片)
    "ja": lambda: ["n_ja_ok"] * 3 + ["zh"] * 10,      # 日文「はい。」×3 (之後不再標日文)
    "ko": lambda: ["n_ko_ok"] * 3 + ["zh"] * 10,      # 韓文「네.」×3
    "en": lambda: ["n_en"] * 2 + ["zh"] * 10,         # 「Yes.」×2
    "ja_real": lambda: R.real_meeting("ja"), "ko_real": lambda: R.real_meeting("ko"), "en_real": lambda: R.real_meeting("en"),
}


@pytest.mark.parametrize("name", list(MEET))
def test_w3_wasted_release_by_meeting(m, monkeypatch, name):
    """中／日／韓／英各一種「只有底噪長度的要比對片」場次：2237240 在第 2 個記下的片觸發 (卸 LLM)、Whisper 0 次；4e04113 整場不觸發
    (中＝第 16 片、日韓英＝第 1 片；5e7488d 更早)。真的日／韓文會議 (夠長的片) 三版都在第 0 片觸發 (P240 提醒1，不是這次加的)；
    英文會議 Whisper 照叫。欄位都和 846cc18 相同。"""
    kinds = MEET[name]()
    want = {"zh": ((16, 102.4), 0), "ja": ((1, 12.4), 0), "ko": ((1, 12.4), 0), "en": ((1, 12.4), 0),
            "ja_real": ((0, 6.4), 0), "ko_real": ((0, 6.4), 0), "en_real": ((0, 6.4), 10)}[name]
    cur, old = run(m, monkeypatch, kinds, "post", 13.0), run(m, monkeypatch, kinds, "post", 13.0, variant="nofq")
    assert (cur.fires[0], len(cur.fakes.whisper_calls)) == want
    if name.endswith("_real"):
        assert old.fires == cur.fires
    else:
        assert old.fires == []
    assert R._fields(cur) == R._fields(run(m, monkeypatch, kinds, "pre", 13.0))


# =====================================================================================================================
# 外語會議成立時間 (PC 的「比 bade9d5 晚約 5～8 s 可不可以接受」)：846cc18／5e7488d (第 0 片觸發＝bade9d5 的做法)／4e04113／2237240
# =====================================================================================================================

ONSET_CASES = {   # 外語開頭 2 片底噪長度 (被標 ja／ko，英文是「Yes.」)，之後標 en 的外語
    "ms": ["n_ja_ms"] * 2 + ["t_ms"] * 8, "es": ["n_ko_es"] * 2 + ["t_es"] * 8, "fr": ["n_ja_fr"] * 2 + ["t_fr"] * 8,
    "en": ["n_en"] * 2 + ["t_en"] * 8,
}
# (情形) → 各版 (846cc18, 5e7488d, 4e04113, 2237240) 的 (觸發片, 最大落後 s, 叫 Whisper 失敗片數)；外語會議成立時間另列
ONSET_WANT = {
    ("warm", "block"): [(None, 4.0, 0), (0, 4.0, 0), (2, 9.8, 0), (1, 4.0, 0)],
    ("cold", "block"): [(None, 5.5, 0), (0, 11.9, 0), (2, 23.9, 0), (1, 17.9, 0)],
    ("warm", "fail"): [(None, 4.0, 0), (0, 4.0, 0), (2, 1.6, 3), (1, 4.0, 0)],
    ("cold", "fail"): [(None, 1.6, 3), (0, 1.6, 4), (2, 1.6, 6), (1, 1.6, 5)],
}
ONSET_ON = {   # 外語會議成立時間 (s；觸發片叫 Whisper 之前的時間＝_foreign_on_times)
    ("ms", "warm", "block"): [18.4] * 4, ("ms", "cold", "block"): [18.4] * 4,
    ("ms", "warm", "fail"): [18.4, 18.4, 36.4, 18.4], ("ms", "cold", "fail"): [36.4, 42.4, 54.4, 48.4],
    ("en", "warm", "block"): [30.4] * 4, ("en", "cold", "block"): [30.4, 31.9, 43.9, 37.9],
    ("en", "warm", "fail"): [30.4, 30.4, 36.4, 30.4], ("en", "cold", "fail"): [36.4, 42.4, 54.4, 48.4],
}


@pytest.mark.parametrize("fail", [False, True], ids=["block", "fail"])
@pytest.mark.parametrize("cache", ["warm", "cold"])
@pytest.mark.parametrize("F", list(ONSET_CASES))
def test_o_foreign_onset_table(m, monkeypatch, F, cache, fail):
    """Whisper 載入 熱 5.8 s／冷 19.9 s；卡住模型 (還沒好就等)／失敗模型 (還沒好就丟例外、這片照用 SenseVoice)。
    2237240 比第 0 片觸發 (5e7488d＝bade9d5 的做法) 晚 1 片：熱快取兩種模型都和 846cc18 相同；冷快取最大落後多 6.0 s (11.9→17.9)、
    失敗模型多失敗 1 片、成立晚 6 s (42.4→48.4)；都比 4e04113 (零提前量) 好 6 s。馬來／西／法 數字相同 (切片時間一樣)。"""
    kinds = ONSET_CASES[F]
    load = WARM if cache == "warm" else COLD
    rows, ons = [], []
    for ver, v in (("pre", "cur"), ("post", "first"), ("post", "nofq"), ("post", "cur")):
        r = run(m, monkeypatch, kinds, ver, load, variant=v, fail=fail)
        rows.append((r.fires[0][0] if r.fires else None, R._timing(r)["max_lag"], sum(1 for *_, w in live_calls(r) if w != "Whisper")))
        ons.append(onset(r))
    assert rows == ONSET_WANT[(cache, "block" if not fail else "fail")]
    key = ("en" if F == "en" else "ms", cache, "fail" if fail else "block")
    assert ons == ONSET_ON[key]


# =====================================================================================================================
# 0045：觸發後等卸 LLM 做完再載 Whisper (join 在回呼的背景執行緒)
# =====================================================================================================================

class _FakeStt:
    """假 stt_worker：一把鎖 (同 SttWorker._lock)；NPU 上是 LLM 時 hold／transcribe 失敗；paused() 拿著鎖 (重啟 hailo-ollama)。"""

    def __init__(self):
        self._lock = threading.Lock()
        self.npu = ["LLM"]
        self.log = []

    def hold(self, idle_sec, warm=False, timeout=90.0):
        with self._lock:
            ok = self.npu[0] != "LLM"
            self.log.append(("hold", idle_sec, self.npu[0], threading.current_thread().name))
            if ok and warm:
                self.npu[0] = "Whisper"
            return ok

    def transcribe(self, audio, language=None, **kw):
        with self._lock:
            self.log.append(("transcribe", self.npu[0], threading.current_thread().name))
            if self.npu[0] == "LLM":
                raise RuntimeError("fake: HAILO_OUT_OF_PHYSICAL_DEVICES")
            self.npu[0] = "Whisper"
            return {"text": "x"}


class _RelThread(threading.Thread):
    """假的卸 LLM 執行緒 (同 _release_llm_for_recording 回傳的)：before＝進 paused() 前要等的 Event (shared_group 查詢等)，
    restart＝拿著 stt 鎖重啟中要等的 Event。記 join 的 timeout。"""

    def __init__(self, stt, before, restart):
        super().__init__(daemon=True, name="npu-release-llm")
        self.stt, self.before, self.restart = stt, before, restart
        self.joins, self.in_paused, self.done = [], threading.Event(), threading.Event()

    def run(self):
        assert self.before.wait(5)
        with self.stt._lock:
            self.in_paused.set()
            self.stt.npu[0] = None          # hailo-ollama 停掉，NPU 空出來
            assert self.restart.wait(5)
            self.stt.log.append(("restarted",))
        self.done.set()

    def join(self, timeout=None):
        self.joins.append(timeout)
        return super().join(timeout)


class _Clock:
    """mm.time 的替身：sleep 只記錄不睡 (其他照用 time 模組)。"""

    def __init__(self, real):
        self._real, self.sleeps = real, []

    def sleep(self, s):
        self.sleeps.append(s)

    def __getattr__(self, k):
        return getattr(self._real, k)


def _lazy(m, mm, monkeypatch, lang, release_wait_s=None, before_set=True):
    """掛上真的 lazy_npu_on_first_need＋_warm_whisper_for_lang_guard (假 stt_worker)；用 lang 的兩片底噪長度片觸發 (第 2 片用掉最後一個名額)。"""
    stt = _FakeStt()
    monkeypatch.setitem(sys.modules, "stt_worker", types.SimpleNamespace(stt_worker=stt))
    clock = _Clock(mm.time)
    monkeypatch.setattr(mm, "time", clock)
    before, restart = threading.Event(), threading.Event()
    if before_set:
        before.set()
    rel = _RelThread(stt, before, restart)
    guard = m.g.ForeignLangGuard(clock=lambda: 0.0)
    done = threading.Event()
    real_warm = mm._warm_whisper_for_lang_guard

    def warm(g):
        try:
            return real_warm(g)
        finally:
            done.set()
    monkeypatch.setattr(mm, "_warm_whisper_for_lang_guard", warm)

    def ensure():
        rel.start()
        return rel
    kw = {} if release_wait_s is None else {"release_wait_s": release_wait_s}
    guard.on_first_need = mm.lazy_npu_on_first_need(guard, None, ensure, lambda: None, **kw)
    sv_lang, short, _ = P2.TXT[lang]
    early = sv_lang in ("<|ja|>", "<|ko|>")
    assert guard.defer(T.np.zeros(4), sv_lang, short, {}, early=early) is True and not rel.is_alive()
    assert guard.defer(T.np.zeros(4), sv_lang, short, {}, early=early) is True     # 用掉最後一個名額 → 觸發 (回呼只開執行緒就回來)
    return types.SimpleNamespace(stt=stt, rel=rel, guard=guard, done=done, before=before, restart=restart, clock=clock,
                                 sv=(sv_lang, short, early))


@pytest.mark.parametrize("lang", L4)
def test_j1_join_then_warm_slice_thread_not_blocked(m, mm, monkeypatch, lang):
    """回呼 (切片執行緒裡) 只開執行緒就回來；背景執行緒 join 卸 LLM (timeout＝LANG_GUARD_RELEASE_WAIT 90 s) 做完才 hold(warm)。
    join 期間切片執行緒照常：下一片 defer 名額滿回 False、叫 Whisper 時排在 stt 鎖後面 (paused 拿著)，重啟完先拿到鎖的那個載 Whisper；
    whisper_ready 在 hold 之後才設 (defer 不看它)。不丟票：排隊的那片拿到 Whisper 的字。"""
    x = _lazy(m, mm, monkeypatch, lang)
    assert x.rel.in_paused.wait(5)
    assert not x.guard.whisper_ready.is_set() and not x.done.is_set()
    sv_lang, short, early = x.sv
    assert x.guard.defer(T.np.zeros(4), "<|en|>", short, {}) is False      # 名額滿 → 呼叫端當場叫 Whisper
    out = []
    t = threading.Thread(target=lambda: out.append(x.stt.transcribe(None)), name="slice")
    t.start()
    t.join(0.2)
    assert t.is_alive() and out == []          # 排在 paused() 後面 (卡住模型)，不是失敗
    x.restart.set()
    t.join(5)
    assert x.done.wait(5) and out == [{"text": "x"}]
    assert x.rel.joins == [mm.LANG_GUARD_RELEASE_WAIT] == [90.0]
    assert x.guard.whisper_ready.is_set()
    names = [e[0] for e in x.stt.log]
    assert names.index("restarted") < names.index("hold") and ("transcribe", None, "slice") in x.stt.log
    assert x.clock.sleeps == []


@pytest.mark.parametrize("lang", L4)
def test_j1_window_before_paused_still_fails(m, mm, monkeypatch, lang):
    """「提前一片＝排隊等」的前提是卸 LLM 的執行緒在下一片叫 Whisper 之前已拿到 stt 鎖。卸 LLM 執行緒進 paused() 之前
    (npu_share.release_llm_for_recording 先 shared_group(force_refresh=True)；回呼在 ensure_npu 之前還要先停預先整理，最多 10＋2 s)
    下一片就叫 Whisper → NPU 上還是 LLM → 失敗 (這片和補比對的片丟票)。提前量 1 片＝一個切片間隔 (約 6 s)；記錄現況 (提醒2)。"""
    x = _lazy(m, mm, monkeypatch, lang, before_set=False)
    with pytest.raises(RuntimeError):
        x.stt.transcribe(None)                  # 卸 LLM 還沒進 paused()
    x.before.set()
    assert x.rel.in_paused.wait(5)
    x.restart.set()
    assert x.done.wait(5) and x.stt.npu[0] == "Whisper"


@pytest.mark.parametrize("lang", L4)
def test_j2_cap_reached_while_paused_hold_queues(m, mm, monkeypatch, lang):
    """join 上限到了 (這裡 release_wait_s＝0) 卸 LLM 還在 paused() 裡：hold(warm) 排在 stt 鎖後面，重啟完第 1 次就載好 (不重試、不 sleep)。"""
    x = _lazy(m, mm, monkeypatch, lang, release_wait_s=0.0)
    assert x.rel.in_paused.wait(5)
    assert not x.done.wait(0.2)                 # 已經在等 stt 鎖
    x.restart.set()
    assert x.done.wait(5)
    holds = [e for e in x.stt.log if e[0] == "hold"]
    assert x.rel.joins == [0.0] and len(holds) == 1 and holds[0][2] is None and x.stt.npu[0] == "Whisper"
    assert x.clock.sleeps == [] and x.guard.whisper_ready.is_set()


@pytest.mark.parametrize("lang", L4)
def test_j2_cap_reached_before_paused_retries_then_gives_up(m, mm, monkeypatch, lang):
    """join 上限到了、卸 LLM 還沒進 paused() (NPU 上還是 4B)：hold(warm) 6 次都失敗 (每次間隔 3 s，sleep 5 次＝15 s)，
    放棄、whisper_ready 照設；之後要比對的片自己載 (stt_worker.transcribe)，卸完之前叫的照樣失敗。"""
    x = _lazy(m, mm, monkeypatch, lang, release_wait_s=0.0, before_set=False)
    assert x.done.wait(5)
    holds = [e for e in x.stt.log if e[0] == "hold"]
    assert len(holds) == 6 and all(h[2] == "LLM" for h in holds) and x.clock.sleeps == [3.0] * 5
    assert x.guard.whisper_ready.is_set() and x.stt.npu[0] == "LLM"
    x.before.set()
    x.restart.set()
    assert x.rel.done.wait(5)


@pytest.mark.parametrize("lang", L4)
def test_j3_recording_ends_during_join(m, mm, monkeypatch, lang):
    """等卸完的期間錄音結束 (tail_only)：卸 LLM 照樣做完 (執行緒不中斷，重啟 hailo-ollama 和錄完的 _switch_hailo_phase／紀要第一個請求
    可能重疊＝P242 提醒2 的窗，0045 沒有變寬也沒有變窄)；join 完 _warm_whisper_for_lang_guard 看 tail_only 不載 (不 hold)，whisper_ready 照設。
    0045 之前 warm 和卸 LLM 同時開始，hold 可能在錄音結束前就載好、又被重啟踢掉；現在錄音結束就不載。"""
    x = _lazy(m, mm, monkeypatch, lang)
    assert x.rel.in_paused.wait(5)
    x.guard.tail_only = True
    x.restart.set()
    assert x.done.wait(5) and x.rel.done.is_set()
    assert [e for e in x.stt.log if e[0] == "hold"] == [] and x.guard.whisper_ready.is_set()


def test_j4_return_value_unused_on_start_paths():
    """開錄路徑 (live_engine＝whisper、live_uses_npu／開關關、Whisper 翻譯引擎) 呼叫 _ensure_npu_for_whisper() 的回傳值沒人用；
    只有 lazy 回呼拿去 join。_release_llm_for_recording 只在 _ensure_npu_for_whisper 裡被呼叫。"""
    src = open(T.CD / "meeting_minutes.py", encoding="utf-8").read()
    tree = ast.parse(src)
    stmt_calls, other = 0, []
    for node in ast.walk(tree):
        for ch in ast.iter_child_nodes(node):
            if isinstance(ch, ast.Call) and ast.unparse(ch.func) == "_ensure_npu_for_whisper":
                if isinstance(node, ast.Expr):
                    stmt_calls += 1
                else:
                    other.append(ast.unparse(node)[:60])
    assert stmt_calls == 3 and other == []
    refs = [n for n in ast.walk(tree) if isinstance(n, ast.Name) and n.id == "_ensure_npu_for_whisper" and isinstance(n.ctx, ast.Load)]
    assert len(refs) == 4                               # 3 個呼叫＋傳給 lazy_npu_on_first_need
    assert src.count("_release_llm_for_recording(self.status.metrics)") == 1


@pytest.mark.parametrize("lang", L4)
def test_j4_flag_off_sessions_equal(m, monkeypatch, lang):
    """開關關 (LANG_GUARD_LAZY_NPU＝False，走真的開錄接線 _wire)：含底噪長度片的場次 × 延遲 0／13／60 和 846cc18 欄位、落後、等待都相同。"""
    kinds = {"zh": R.zh_meeting(mid="n_zh"), "ja": P2.ovf_noise("ja", "ms", True, 6), "ko": P2.ovf_noise("ko", "es", False, 3),
             "en": ["n_en"] * 2 + R.foreign_meeting("en", "fr")}[lang]
    for d in DELAYS:
        off, pre = run(m, monkeypatch, kinds, "post", d, wire=False), run(m, monkeypatch, kinds, "pre", d)
        assert off.fires == [] and R._fields(off) == R._fields(pre) and R._timing(off) == R._timing(pre)


@pytest.mark.parametrize("join", [0.0, 6.5, 57.0, 90.0], ids=["j0", "j6_5", "j57", "j90"])
@pytest.mark.parametrize("early_call", [False, True], ids=["nocall", "call"])
@pytest.mark.parametrize("L,F", [("ja", "ms"), ("ko", "es"), ("en", "fr")])
def test_j5_join_timeline(m, monkeypatch, L, F, early_call, join):
    """join 0／6.5／57／90 s (上限) → Whisper 在觸發後 join＋5.8 s 才能用 (卡住模型)。P240 的名額外片情境：欄位都和 846cc18
    (開錄後同樣秒數載好) 相同、名額外的片全補上；最大落後 (s) 只有 join 57／90 s 時變大 (切片執行緒排在 stt 鎖後面)。"""
    kinds = R.ovf_case(L, F, early_call)
    d = join + WARM
    pre, post = run(m, monkeypatch, kinds, "pre", d), run(m, monkeypatch, kinds, "post", d)
    assert R._fields(post) == R._fields(pre) and R._fields(post)["kept_backfilled"] == post.kept != []
    want = {(False, 0.0): (8.8, 8.8), (False, 6.5): (8.8, 8.8), (False, 57.0): (8.8, 8.8), (False, 90.0): (32.2, 38.6),
            (True, 0.0): (4.0, 4.0), (True, 6.5): (4.0, 4.0), (True, 57.0): (12.4, 18.8), (True, 90.0): (45.4, 51.8)}
    assert (R._timing(pre)["max_lag"], R._timing(post)["max_lag"]) == want[(early_call, join)]
