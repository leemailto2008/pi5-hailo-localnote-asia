# -*- coding: utf-8 -*-
"""Mac P256 審查：候選 ⑮ sv-dropped-extra-keep (3046b68..5680631)。
⑦ v3b 因 extra_backfill_allowed 不成立而不補的多記日／韓片，交給 ForeignLangGuard.keep_dropped_extra 只留音訊
(和 ⑧ 共用 _overflow／OVERFLOW_MAX；滿時擠掉最新一片 ⑬ 片)，錄完是外語會議才補比對 (voice_pipeline.backfill_overflow)。

- S1 (請看 1)：PC 改掉的 15 條審查測試，補上「換掉發生在錄完」與隨機場次 ⑮ 開時仍成立的性質。
- S2 (請看 2)：名額交互。⑮ 的片先佔 OVERFLOW_MAX、⑧ 的片擠不掉它 → 少數序列亂碼比 ⑮ 關多 1 段 (strict xfail，P256 低1)；
  候選：⑧ 的日／韓片名額滿、又沒有 ⑬ 片時，擠掉最新一片 ⑮ 片 (_cand_*)。
- S3 (請看 3)：drop_extra_early 丟的片不接 (現況)。
- S4 (請看 4)：⑩ 零提前量：⑮ 開關的 on_first_need 次數／片號／時間、Whisper 呼叫逐場相同 (中、粵、日、韓、英會議)。
- S5 (請看 5)：開關。PI5_SV_DROPPED_EXTRA_KEEP 解析 (另載一份模組)；DROPPED_EXTRA_KEEP=False 和「guard 沒有 keep_dropped_extra」逐場相同。
- S6 (請看 6)：鎖。_pending_lock 是不可重入的 Lock；keep_dropped_extra 呼叫時沒有人持鎖；錄音中補比對時另一片 keep_overflow、
  外層 finally 設 tail_only＋take_overflow 的交錯 (同一執行緒裡在假 Whisper 呼叫中插入，不開背景執行緒)。
- S7：⑫ 片存原標記 <|nospeech|>，錄完 replace_ok 和換成 ja／ko 等價。
假時鐘、假辨識結果、假 whisper_probe_npu，不 sleep；隨機用 random.Random(固定種子)；不呼叫 git。
keep_dropped_extra 不存在 (⑮ 之前的樹) 時整檔 skip。"""
import ast
import importlib.util
import random
import threading

import numpy as np
import pytest

import test_review_sv_early_p228 as T

_G_SRC = (T.CD / "sv_lang_guard.py").read_text(encoding="utf-8")
_VP_SRC = (T.CD / "voice_pipeline.py").read_text(encoding="utf-8")
if "def keep_dropped_extra(" not in _G_SRC:
    pytest.skip("這檔只審有 keep_dropped_extra (候選 ⑮) 的樹", allow_module_level=True)

import test_review_integration_all_plus_p253 as P  # noqa: E402
from test_review_sv_early_p228 import m  # noqa: E402,F401  (module fixture)

R = P.R
NS = P.NS
FOREIGN = P.FOREIGN


@pytest.fixture(autouse=True)
def _kinds56(monkeypatch):
    for k, v in P.EXTRA.items():
        monkeypatch.setitem(R.X, k, v)


def _run(m, monkeypatch, kinds, keep=True, jako=True, delay=13.0, omax=None, cand=False, nohook=False, tail_from=None):
    with monkeypatch.context() as mp:
        mp.setattr(m.g, "NOSPEECH_AS_JAKO", jako)
        mp.setattr(m.g, "DROPPED_EXTRA_KEEP", keep)
        if omax is not None:
            mp.setattr(m.g, "OVERFLOW_MAX", omax)
        if cand:
            _apply_cand(m.g, mp)
        if nohook:
            mp.delattr(m.g.ForeignLangGuard, "keep_dropped_extra")
        return R._run_timed(m, mp, kinds, "post", delay, tail_from=tail_from)


def _garble(m, segs):
    return sum(1 for s in segs if m.g._KANA_HANGUL_RE.search(s or ""))


def _end_calls(r):
    return r.n_after_backfill - r.n_live


# ---------------------------------------------------------------------------------------------------------------------
# 候選 (S2)：⑧ 的日／韓片名額滿時先擠最新一片 ⑬ 片，沒有 ⑬ 片再擠最新一片 ⑮ 片；⑮ 的片標 dek。
# 其餘照 5680631 原樣 (keep_overflow／keep_dropped_extra)。
# ---------------------------------------------------------------------------------------------------------------------

def _apply_cand(g, mp):
    def keep_overflow(self, audio, sv_lang, sv_text, sv_out):
        gap = g.nospeech_gap_keep(sv_lang, sv_text)
        old = None
        with self._pending_lock:
            ja_ko_full = sv_lang in g.EARLY_DEFER_LANGS and self._deferred_total >= g.EARLY_DEFER_MAX
            if not g.ENABLED or not (ja_ko_full or gap) or self.tail_only or self.foreign_mode():
                return False
            if len(self._overflow) >= g.OVERFLOW_MAX:
                gaps = [i for i, it in enumerate(self._overflow) if it.get("gap")]
                deks = [i for i, it in enumerate(self._overflow) if it.get("dek")]
                if gap or not (gaps or deks):
                    return False
                old = self._overflow.pop(gaps[-1] if gaps else deks[-1])
            self._overflow.append({"audio": audio, "lang": sv_lang, "text": sv_text, "sv_out": sv_out, "t": self._memory.clock(),
                                   "gap": gap})
        if old is not None and old.get("sv_out") is not None:
            old["sv_out"]["overflow_kept"] = False
        if sv_out is not None:
            sv_out["overflow_kept"] = True
        return True

    def keep_dropped_extra(self, item):
        if not g.ENABLED or not g.DROPPED_EXTRA_KEEP or not isinstance(item, dict):
            return False
        old = None
        with self._pending_lock:
            if self.tail_only:
                return False
            if len(self._overflow) >= g.OVERFLOW_MAX:
                gaps = [i for i, it in enumerate(self._overflow) if it.get("gap")]
                if not gaps:
                    return False
                old = self._overflow.pop(gaps[-1])
            self._overflow.append({"audio": item.get("audio"), "lang": item.get("lang", ""), "text": item.get("text", ""),
                                   "sv_out": item.get("sv_out"), "t": item.get("t"), "gap": False, "dek": True})
        if old is not None and old.get("sv_out") is not None:
            old["sv_out"]["overflow_kept"] = False
        out = item.get("sv_out")
        if out is not None:
            out["overflow_kept"] = True
        return True
    mp.setattr(g.ForeignLangGuard, "keep_overflow", keep_overflow)
    mp.setattr(g.ForeignLangGuard, "keep_dropped_extra", keep_dropped_extra)


# =====================================================================================================================
# S1 (請看 1)：PC 改掉的審查測試，補「換掉發生在錄完」與隨機場次的性質
# =====================================================================================================================

@pytest.mark.parametrize("L,F", [("ko", "ms"), ("ja", "es"), ("ko", "fr"), ("ja", "ar")])
def test_s1_worst_sequence_extras_only_after_recording(m, monkeypatch, L, F):
    """P253 S3 最壞序列 (2 片 nospeech 底噪佔 DEFER_MAX，4 片多記的亂碼)：⑮ 開時 4 片錄音中不叫 Whisper、即時稿照舊是亂碼，
    錄完 backfill_overflow 才叫 (片號 2–5 只出現在 n_live 之後)，最後稿換掉；⑮ 關時 4 片不留、不叫。"""
    kinds = ["nsn", "nsn"] + [f"h_{L}_{F}"] * 4 + [f"t_{F}"] * 3 + ["zh"]
    on = _run(m, monkeypatch, kinds, keep=True)
    off = _run(m, monkeypatch, kinds, keep=False)
    extras = [2, 3, 4, 5]
    live_calls, end_calls = on.fakes.whisper_calls[:on.n_live], on.fakes.whisper_calls[on.n_live:]
    assert not set(extras) & set(live_calls) and sorted(end_calls) == extras
    assert all(on.outs[i].get("overflow_kept") is True and on.outs[i].get("probe_deferred") for i in extras)
    assert _garble(m, on.live_segs) == _garble(m, off.live_segs) == 6      # 即時稿不改
    assert _garble(m, on.segs) == 2 and _garble(m, off.segs) == 6
    assert not any(off.outs[i].get("overflow_kept") for i in extras) and not set(extras) & set(off.fakes.whisper_calls)
    assert on.fakes.whisper_calls[:on.n_live] == off.fakes.whisper_calls       # 錄音中的 Whisper 呼叫逐次相同
    assert on.fires == off.fires


def _deferred_kinds(m, kinds):
    g = m.g
    return [k for k in kinds if R.X.get(k, T.KINDS.get(k, ("",)))[0] in ("<|ja|>", "<|ko|>", NS)
            and g.guard_lang(R.X.get(k, T.KINDS.get(k))[0], R.X.get(k, T.KINDS.get(k))[1]) in g.EARLY_DEFER_LANGS]


SEEDS_53 = (2533, 2534, 2535, 2536, 2537)


def test_s1_random53_properties_with_keep_on(m, monkeypatch):
    """P253 的隨機外語會議產生器 (5 個種子 × 60 場、開頭每片 25% nospeech 底噪)，⑫ 開／關 × ⑮ 開／關。
    PC 改寫的 P253 隨機測試在 ⑮ 開時只斷言「⑫ 變差的場次數不比 ⑮ 關多」；下面這些在 ⑮ 開時也逐場成立：
    (a) 同一個 ⑫ 設定下 ⑮ 開的亂碼段數 ≤ ⑮ 關 (逐場)；
    (b) ⑫ 開比 ⑫ 關多留亂碼的場次，前 EARLY_DEFER_MAX 個記下的片裡一定有 ⑫ 換標記的底噪片 (P253 原性質把 DEFER_MAX 換成 EARLY_DEFER_MAX)；
    (c) 錄完多叫的 Whisper ≤ OVERFLOW_MAX；錄音中的 Whisper 呼叫與 on_first_need 和 ⑮ 關逐次相同。"""
    g = m.g
    worse = {False: 0, True: 0}
    for seed in SEEDS_53:
        rng = random.Random(seed)
        for _ in range(60):
            kinds = P._rand_foreign(rng, 0.25)
            res = {}
            for keep in (False, True):
                for jako in (True, False):
                    r = _run(m, monkeypatch, kinds, keep=keep, jako=jako)
                    res[keep, jako] = r
                    assert _end_calls(r) <= g.OVERFLOW_MAX, kinds
            for jako in (True, False):
                on, off = res[True, jako], res[False, jako]
                assert _garble(m, on.segs) <= _garble(m, off.segs), (kinds, jako)
                assert on.fakes.whisper_calls[:on.n_live] == off.fakes.whisper_calls[:off.n_live] and on.fires == off.fires
            for keep in (False, True):
                if _garble(m, res[keep, True].segs) > _garble(m, res[keep, False].segs):
                    worse[keep] += 1
                    lim = g.DEFER_MAX if not keep else g.EARLY_DEFER_MAX
                    assert any(k in ("nsn", "nsn_ty") for k in _deferred_kinds(m, kinds)[:lim]), (keep, kinds)
    assert 0 < worse[True] < worse[False]


# =====================================================================================================================
# S2 (請看 2)：名額交互
# =====================================================================================================================

# Mac 名額掃描 (P256) 抓到的序列：⑮ 留了 Whisper 回空字串的底噪片 (nsn) 或之後補不到的片，佔掉 OVERFLOW_MAX，
# 後面 ⑧ 名額外、錄完會被換掉的日／韓亂碼片留不到 → 亂碼比 ⑮ 關多 1 段。
WORSE = {
    "ms_o4": (4, 13.0, ["h_ja_ms", "nsn_ty", "nsn", "q9_ja", "h_ja_ms", "h_ja_ms", "h_ja_ms", "h_ja_ms", "nsn", "t_ms", "short",
                        "q9_ja", "ns_ms", "g_ms_yg", "ns_ms"]),
    "es_o4": (4, 60.0, ["nsn", "h_ja_es", "nsn", "ns_es", "h_ja_es", "nsn", "q9_ja", "nsn", "t_es", "short", "ns_es", "ns_es",
                        "ns_es", "t_es"]),
    "fr_o3": (3, 60.0, ["nsn_ty", "ns_fr", "h_ja_fr", "nsn", "q9_ja", "ns_fr", "nsn_ty", "t_fr", "ns_fr", "q9_ja", "g_fr_yg"]),
    "es_o3": (3, 60.0, ["ns_es", "nsn", "nsn", "nsn_ty", "q9_ko", "nsn", "nsn_ty", "t_es", "q9_ko", "q9_ko", "t_es", "ns_es"]),
}


# 12-24 PC 0091 修好 (候選：⑧ 的日／韓片沒有 ⑬ 片時擠最新 ⑮ 片)，原本的 strict xfail 拿掉：P256 低1：⑮ 的片先佔 OVERFLOW_MAX，後面 ⑧ 名額外會被換掉的片留不到，亂碼比 ⑮ 關多
@pytest.mark.parametrize("name", list(WORSE))
def test_s2_low1_keep_never_more_garble_than_off(m, monkeypatch, name):
    omax, delay, kinds = WORSE[name]
    on = _run(m, monkeypatch, kinds, keep=True, delay=delay, omax=omax)
    off = _run(m, monkeypatch, kinds, keep=False, delay=delay, omax=omax)
    assert _garble(m, on.segs) <= _garble(m, off.segs)


@pytest.mark.parametrize("name", list(WORSE))
def test_s2_worse_sequences_mechanism(m, monkeypatch, name):
    """上面那幾場 (機制寫在報告：⑮ 關時留到、錄完會被換掉的 ⑧ 片，⑮ 開時名額已被 ⑮ 的片佔滿)：
    錄完多叫的 Whisper 仍 ≤ OVERFLOW_MAX、錄音中的 Whisper 呼叫和 ⑮ 關相同；這幾場候選 (⑧ 擠最新一片 ⑮ 片) 的亂碼 ≤ ⑮ 關、≤ ⑮ 現版。"""
    omax, delay, kinds = WORSE[name]
    on = _run(m, monkeypatch, kinds, keep=True, delay=delay, omax=omax)
    off = _run(m, monkeypatch, kinds, keep=False, delay=delay, omax=omax)
    cand = _run(m, monkeypatch, kinds, keep=True, delay=delay, omax=omax, cand=True)
    assert _end_calls(on) <= omax and _end_calls(cand) <= omax
    assert on.fakes.whisper_calls[:on.n_live] == off.fakes.whisper_calls[:off.n_live]
    assert _garble(m, cand.segs) <= min(_garble(m, off.segs), _garble(m, on.segs))


def _meet(rng, hmax, p):
    F = rng.choice(FOREIGN)
    L = rng.choice(["ja", "ko"])
    head = [rng.choice(["nsn", "nsn_ty"]) if rng.random() < p
            else rng.choice([f"h_{L}_{F}", f"h_{L}_{F}", f"q9_{L}", f"ns_{F}"]) for _ in range(rng.randint(2, hmax))]
    body = [f"t_{F}"] * rng.randint(1, 4) + [rng.choice([f"t_{F}", f"g_{F}_yg", "short", f"q9_{L}", f"ns_{F}"])
                                              for _ in range(rng.randint(0, 5))]
    return head + body


@pytest.mark.parametrize("omax", [2, 3, 4])
def test_s2_random_quota_candidate(m, monkeypatch, omax):
    """名額掃描縮小版 (SEED 2562、每個 OVERFLOW_MAX 90 場、開頭 2–16 片、底噪機率 0.3)：
    ⑮ 現版／候選錄完多叫的 Whisper 都 ≤ OVERFLOW_MAX，留下的片 (overflow_kept) ≤ OVERFLOW_MAX；
    候選逐場亂碼 ≤ ⑮ 關 (不比 3046b68 差)、合計 ≤ ⑮ 現版，錄完 Whisper 次數＝⑮ 現版。
    (候選對 ⑮ 現版不是逐場不輸：擠「最新一片 ⑮ 片」是盲選，Mac 混合產生器 400 場有 1 場擠到會被換掉的片、多 1 段。)"""
    rng = random.Random(f"2562-{omax}")
    tot_on = tot_cand = 0
    for i in range(90):
        kinds = _meet(rng, 16, 0.3)
        delay = (0.0, 13.0, 60.0)[i % 3]
        off = _run(m, monkeypatch, kinds, keep=False, delay=delay, omax=omax)
        on = _run(m, monkeypatch, kinds, keep=True, delay=delay, omax=omax)
        cand = _run(m, monkeypatch, kinds, keep=True, delay=delay, omax=omax, cand=True)
        for r in (on, cand):
            assert _end_calls(r) <= omax and sum(bool(o.get("overflow_kept")) for o in r.outs) <= omax, kinds
        assert _garble(m, cand.segs) <= _garble(m, off.segs), kinds
        assert _end_calls(cand) == _end_calls(on), kinds
        tot_on += _garble(m, on.segs)
        tot_cand += _garble(m, cand.segs)
    assert tot_cand <= tot_on


def test_s2_keep_dropped_extra_never_evicts_ja_ko_or_dek(m):
    """⑮ 的片只擠 ⑬ 片：名額被 ⑧ 的日／韓片或其他 ⑮ 片佔滿時不留 (不會擠掉別的有字片)。"""
    g = m.g
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    guard._deferred_total = g.EARLY_DEFER_MAX
    outs = [{} for _ in range(g.OVERFLOW_MAX)]
    assert all(guard.keep_overflow(np.zeros(4), "<|ja|>", P.GARBLE_JA, o) for o in outs)
    o2 = {}
    assert not guard.keep_dropped_extra({"audio": np.zeros(4), "lang": "<|ko|>", "text": P.GARBLE_KO, "sv_out": o2, "t": 0.0})
    assert "overflow_kept" not in o2 and all(o["overflow_kept"] is True for o in outs)
    guard2 = g.ForeignLangGuard(clock=lambda: 0.0)
    d = [{} for _ in range(g.OVERFLOW_MAX + 1)]
    got = [guard2.keep_dropped_extra({"audio": np.zeros(4), "lang": "<|ko|>", "text": P.GARBLE_KO, "sv_out": o, "t": 0.0}) for o in d]
    assert got == [True] * g.OVERFLOW_MAX + [False] and len(guard2._overflow) == g.OVERFLOW_MAX


def test_s2_keep_dropped_extra_evicts_newest_gap_only(m):
    """名額被 ⑬ 片佔滿 (t＝0、10、20、30 依序留下) 時，1 片 ⑮ 只擠掉最新 (最後留下、t＝30) 那一片 ⑬，
    其他 ⑬ 片照留 (錄完照補)；被擠的 sv_out 標回 False。"""
    g = m.g
    now = [0.0]
    guard = g.ForeignLangGuard(clock=lambda: now[0])
    gaps = [{} for _ in range(g.OVERFLOW_MAX)]
    for k, o in enumerate(gaps):
        now[0] = 10.0 * k
        assert guard.keep_overflow(np.zeros(4), NS, ".", o)
    o = {}
    assert guard.keep_dropped_extra({"audio": np.zeros(4), "lang": "<|ko|>", "text": P.GARBLE_KO, "sv_out": o, "t": 5.0})
    assert [x["overflow_kept"] for x in gaps] == [True] * (g.OVERFLOW_MAX - 1) + [False]
    assert [it["t"] for it in guard._overflow] == [10.0 * k for k in range(g.OVERFLOW_MAX - 1)] + [5.0]
    assert o["overflow_kept"] is True


# =====================================================================================================================
# S3 (請看 3)：drop_extra_early 丟的片不接 (現況)
# =====================================================================================================================

def test_s3_drop_extra_early_path_not_kept_in_foreign_meeting(m, monkeypatch):
    """外語會議裡觸發片是「short」(Whisper 寫「Thank you.」、判看不出來) → drop_extra_early 丟掉多記的 q9_ja；
    之後外語會議成立，⑮ 開關都沒留這片、亂碼留著 (PC 說明檔的已知限制：只接 extra_backfill_allowed 那條路)。"""
    kinds = ["nsn_ty", "t_fr", "t_fr", "q9_ja", "short", "ns_fr", "t_fr"]
    on = _run(m, monkeypatch, kinds, keep=True, delay=60.0)
    off = _run(m, monkeypatch, kinds, keep=False, delay=60.0)
    assert on.fm_end and off.fm_end
    assert on.outs[3].get("probe_deferred") and not on.outs[3].get("overflow_kept") and 3 not in on.fakes.whisper_calls
    assert m.g._KANA_HANGUL_RE.search(on.segs[3]) and on.segs[3] == off.segs[3]       # 丟掉的那片兩邊都留亂碼
    # 同場第 5 片 ns_fr 是之後的多記片、走 extra_backfill_allowed 那條 → ⑮ 留下、錄完換掉 (⑮ 想要的)
    assert on.outs[5].get("overflow_kept") and not off.outs[5].get("overflow_kept")
    assert _garble(m, on.segs) == _garble(m, off.segs) - 1


# =====================================================================================================================
# S4 (請看 4)：⑩ 零提前量
# =====================================================================================================================

def _rand_meeting(rng, kind):
    if kind == "zh":
        body = ["zh"] * rng.randint(4, 12)
        for _ in range(rng.randint(0, 4)):
            body[rng.randrange(len(body))] = rng.choice(["zy", "zh_en", "zh_ko", "ns_zh", "nsk_zh", "nz_en", "nsn", "ns_short"])
        return body
    if kind == "yue":
        return [rng.choice(["yue_c", "yue_c", "zy", "zh", "nz_en", "nsn", "ns_zh"]) for _ in range(rng.randint(4, 14))]
    if kind in ("ja", "ko"):
        body = [kind] * rng.randint(4, 14)
        for _ in range(rng.randint(0, 3)):
            body.insert(rng.randint(0, len(body)), rng.choice(["short", "en_short", "nsn", "nsn_ty", "ns_short", f"q9_{kind}"]))
        return body
    body = [rng.choice(["en", "en", "en_ok", "short", "en_blank", "nsn"]) for _ in range(rng.randint(4, 14))]
    return body


@pytest.mark.parametrize("kind", ["zh", "yue", "ja", "ko", "en"])
def test_s4_first_need_and_calls_same(m, monkeypatch, kind):
    """各 30 場 (SEED 2564)：⑮ 開關的 on_first_need (片號、時間)、Whisper 呼叫 (含錄完)、最後稿逐場相同 (延遲 0／13／60 輪流)。"""
    rng = random.Random(f"2564-{kind}")
    for i in range(30):
        kinds = _rand_meeting(rng, kind)
        delay = (0.0, 13.0, 60.0)[i % 3]
        on = _run(m, monkeypatch, kinds, keep=True, delay=delay)
        off = _run(m, monkeypatch, kinds, keep=False, delay=delay)
        assert on.fires == off.fires, kinds
        assert on.fakes.whisper_calls == off.fakes.whisper_calls and on.segs == off.segs, kinds


def _method_src(name):
    tree = ast.parse(_G_SRC)
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "ForeignLangGuard")
    return next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == name)


def test_s4_keep_dropped_extra_does_not_fire_static():
    """keep_dropped_extra 不呼叫 _fire_first_need、不碰 on_first_need／_need_fired。"""
    fn = _method_src("keep_dropped_extra")
    names = {n.attr for n in ast.walk(fn) if isinstance(n, ast.Attribute)} | {n.id for n in ast.walk(fn) if isinstance(n, ast.Name)}
    assert not names & {"_fire_first_need", "on_first_need", "_need_fired", "_need_lock"}


# =====================================================================================================================
# S5 (請看 5)：開關
# =====================================================================================================================

def _load_copy(monkeypatch, value):
    if value is None:
        monkeypatch.delenv("PI5_SV_DROPPED_EXTRA_KEEP", raising=False)
    else:
        monkeypatch.setenv("PI5_SV_DROPPED_EXTRA_KEEP", value)
    spec = importlib.util.spec_from_file_location("sv_lang_guard_p256_copy", T.CD / "sv_lang_guard.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)   # 另一份模組物件，不放進 sys.modules
    return mod.DROPPED_EXTRA_KEEP


@pytest.mark.parametrize("value,want", [(None, True), ("1", True), ("", True), ("yes", True), ("true", True),
                                        ("0", False), ("false", False), ("off", False), ("no", False), (" OFF ", False),
                                        ("No", False)])
def test_s5_env_parse(m, monkeypatch, value, want):
    assert _load_copy(monkeypatch, value) is want


def test_s5_off_equals_guard_without_hook(m, monkeypatch):
    """DROPPED_EXTRA_KEEP=False 和 guard 沒有 keep_dropped_extra (getattr 拿到 None＝3046b68 的流程) 逐場相同
    (120 場：外語 60、P253 隨機 30、中／日／韓 30；Whisper 呼叫、即時稿、最後稿、票、切片 sv_out、on_first_need)。"""
    rng = random.Random(2565)
    metas = [_meet(rng, 12, 0.3) for _ in range(60)] + [P._rand_foreign(rng, 0.25) for _ in range(30)] + \
            [_rand_meeting(rng, rng.choice(["zh", "ja", "ko"])) for _ in range(30)]
    for i, kinds in enumerate(metas):
        delay = (0.0, 13.0, 60.0)[i % 3]
        a = _run(m, monkeypatch, kinds, keep=False, delay=delay)
        b = _run(m, monkeypatch, kinds, keep=True, delay=delay, nohook=True)
        assert (a.fakes.whisper_calls, a.live_segs, a.segs, a.fires) == (b.fakes.whisper_calls, b.live_segs, b.segs, b.fires), kinds
        assert [lg for _, lg in a.guard._memory._items] == [lg for _, lg in b.guard._memory._items]
        strip = lambda outs: [{k: v for k, v in o.items() if k != "_rec"} for o in outs]   # noqa: E731
        assert strip(a.outs) == strip(b.outs)


# =====================================================================================================================
# S6 (請看 6)：鎖
# =====================================================================================================================

def test_s6_pending_lock_is_plain_lock(m):
    g = m.g
    lk = g.ForeignLangGuard(clock=lambda: 0.0)._pending_lock
    assert type(lk) is type(threading.Lock())   # 不可重入：持鎖時再叫 keep_dropped_extra 會死結
    assert "RLock" not in _G_SRC


def test_s6_call_site_outside_any_with_static():
    """_backfill_deferred_probes 裡叫 keep_dropped_extra 的地方不在任何 with 區塊裡，而且在 take(...) 回來之後 (take_pending 已放鎖)。"""
    tree = ast.parse(_VP_SRC)
    fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_backfill_deferred_probes")
    assert not any(isinstance(n, ast.With) for n in ast.walk(fn))
    src = ast.get_source_segment(_VP_SRC, fn)
    assert src.index("items = (take(now)") < src.index("keep_extra(item)")


class _NoWaitLock:
    """拿不到就丟例外 (不阻塞)：同一執行緒重入或別人還拿著時立刻失敗，不會卡住測試。"""

    def __init__(self):
        self._lk = threading.Lock()

    def __enter__(self):
        if not self._lk.acquire(blocking=False):
            raise AssertionError("_pending_lock 已被持有 (重入或交錯時沒放鎖)")
        return self

    def __exit__(self, *a):
        self._lk.release()

    def locked(self):
        return self._lk.locked()


def _guard_with_extras(m, n_extra=4):
    g = m.g
    guard = g.ForeignLangGuard(clock=lambda: 10.0)
    guard._pending_lock = _NoWaitLock()
    outs = []
    for k in range(g.DEFER_MAX + n_extra):
        o = {}
        a = np.zeros(4, dtype=np.float32)
        a[0] = k
        assert guard.defer(a, "<|ko|>", P.GARBLE_KO, o, early=True)
        outs.append(o)
    return guard, outs


def _probe(m, monkeypatch, on_first=None, texts=None):
    calls = []

    def fake(a):
        k = int(a[0])
        calls.append(k)
        if len(calls) == 1 and on_first is not None:
            on_first()
        return {"text": (texts or {}).get(k, "")}
    monkeypatch.setattr(m.vp, "whisper_probe_npu", fake)
    return calls


def test_s6_keep_dropped_extra_called_without_lock(m, monkeypatch):
    """補比對前 DEFER_MAX 片都判看不出來 (extra_backfill_allowed 不成立) → 多記的 4 片走 keep_dropped_extra；
    每次進去時 _pending_lock 沒人持有；4 片都留 (名額 4)。"""
    g = m.g
    guard, outs = _guard_with_extras(m)
    seen = []
    orig = g.ForeignLangGuard.keep_dropped_extra

    def spy(self, item):
        seen.append(self._pending_lock.locked())
        return orig(self, item)
    monkeypatch.setattr(g.ForeignLangGuard, "keep_dropped_extra", spy)
    calls = _probe(m, monkeypatch)
    assert m.vp._backfill_deferred_probes(guard, 10.0) == 0
    assert calls == list(range(g.DEFER_MAX)) and seen == [False] * 4
    assert [bool(o.get("overflow_kept")) for o in outs] == [False] * g.DEFER_MAX + [True] * 4


def test_s6_interleave_other_slice_keep_overflow_during_backfill(m, monkeypatch):
    """錄音中補比對 (叫第 1 片 Whisper 的期間)，另一片 (⑧ 名額外的日文亂碼) 進 keep_overflow 佔掉 OVERFLOW_MAX-1 個名額：
    不死結 (_NoWaitLock)；之後 ⑮ 只補得進 1 片，總數＝OVERFLOW_MAX；被拒的 ⑮ 片 sv_out 不標 overflow_kept。"""
    g = m.g
    guard, outs = _guard_with_extras(m)
    other = [{} for _ in range(g.OVERFLOW_MAX - 1)]

    def other_thread():
        assert all(guard.keep_overflow(np.zeros(4), "<|ja|>", P.GARBLE_JA, o) for o in other)
    _probe(m, monkeypatch, on_first=other_thread)
    m.vp._backfill_deferred_probes(guard, 10.0)
    assert len(guard._overflow) == g.OVERFLOW_MAX
    assert [bool(o.get("overflow_kept")) for o in outs[g.DEFER_MAX:]] == [True, False, False, False]
    assert all(o["overflow_kept"] is True for o in other)


def test_s6_interleave_finally_tail_only_and_take_overflow(m, monkeypatch):
    """補比對進行中，外層 finally 設 tail_only＋take_pending＋take_overflow (meeting_minutes 的順序)：⑮ 的片都不留，
    之後 guard 裡沒有留音訊的片 (不會帶到下一場)。"""
    guard, outs = _guard_with_extras(m)

    def fin():
        guard.tail_only = True
        guard.take_pending()
        guard.take_overflow()
    _probe(m, monkeypatch, on_first=fin)
    m.vp._backfill_deferred_probes(guard, 10.0)
    assert guard._overflow == [] and guard._pending == []
    assert not any(o.get("overflow_kept") for o in outs)


# =====================================================================================================================
# S7：⑫ 片存原標記
# =====================================================================================================================

@pytest.mark.parametrize("kind", ["nsn", "nsn_ty", "ns_ms", "ns_es", "ns_fr", "ns_ar", "nsk_ms", "nsk_fr", "ns_short", "ns_zh"])
def test_s7_raw_nospeech_lang_same_as_guard_lang(m, kind):
    """⑮ 的片 lang 是 SenseVoice 原標記 (⑫ 的 nospeech 片存 <|nospeech|>，⑧ 存換過的 ja／ko)；
    錄完 replace_ok 用原標記和用 guard_lang 換過的結果相同 (whisper_verdict 只分 en，short_latin_garbage 自己會換)。"""
    g = m.g
    lang, text, wtext, _ = R.X[kind]
    for w in (wtext or "", "Thank you.", "Merci beaucoup.", P.W["es"], ""):
        assert g.replace_ok(lang, text, w) == g.replace_ok(g.guard_lang(lang, text), text, w)


def test_s7_worst_sequence_raw_lang_kept(m, monkeypatch):
    """P253 S3 一片底噪佔位的序列 (第 0 片 nsn、多記的是 h_ko_ms)：⑮ 留下的片的 lang 是原標記 (不換)，錄完照樣換字。"""
    g = m.g
    seen = []
    orig = g.ForeignLangGuard.keep_dropped_extra

    def spy(self, item):
        seen.append(item.get("lang"))
        return orig(self, item)
    monkeypatch.setattr(g.ForeignLangGuard, "keep_dropped_extra", spy)
    kinds = ["nsn"] + ["h_ko_ms"] * 5 + ["t_ms"] * 3
    r = _run(m, monkeypatch, kinds, keep=True)
    assert seen == ["<|ko|>"] * 4 and _garble(m, r.segs) == 1


@pytest.mark.parametrize("on_at,want", [(85.0, 1), (95.0, 0)])
def test_s7_ttl_counts_from_defer_time(m, monkeypatch, on_at, want):
    """⑮ 的片沿用記片 (defer) 時的 t，不是留下 (觸發) 的時間：t=0 記下、t=80 觸發時留下；
    外語會議 t=85 成立 → 在 EARLY_DEFER_TTL (90 s) 內，錄完補比對；t=95 成立 → 超過，不補 (和 ⑧／⑦ 多記片同一個基準)。"""
    g = m.g
    now = [0.0]
    guard = g.ForeignLangGuard(clock=lambda: now[0])
    outs = [{} for _ in range(g.DEFER_MAX + 1)]
    for k, o in enumerate(outs):
        a = np.zeros(4, dtype=np.float32)
        a[0] = k
        assert guard.defer(a, "<|ko|>", P.GARBLE_KO, o, early=True)
    now[0] = 80.0
    calls = _probe(m, monkeypatch, texts={g.DEFER_MAX: P.W["ms"]})
    m.vp._backfill_deferred_probes(guard, 80.0)
    assert outs[g.DEFER_MAX].get("overflow_kept") is True and guard._overflow[0]["t"] == 0.0
    guard._foreign_on_times.append(on_at)
    monkeypatch.setattr(guard, "foreign_mode", lambda: True)
    n0 = len(calls)
    assert m.vp.backfill_overflow(guard) == want and len(calls) - n0 == want
