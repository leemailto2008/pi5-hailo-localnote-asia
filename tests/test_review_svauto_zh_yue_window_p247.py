# -*- coding: utf-8 -*-
"""P247 (agy@mac，2026-12-23)：複審提案 ⑪ 的 P246 修正 (0051＝14b7fcd＝PC e1618d7)。只報不修。

審查對象：git diff b2b3808 14b7fcd 的 sv_lang_guard.py (+14：ZH_YUE_SKIP_WINDOW＝8、ZH_YUE_SKIP_WINDOW_MAX＝3、_recent_skips、
_ZH_YUE_EXTRA_CHARS 補「揾㖞乜啫嘥」)。PC 改的 P245／P246 測試檔另外在報告逐條判斷，這個檔不改它們。
報告：~/wrk_herdr_agy/mac_reports/P247-localnote-svauto-zh-yue-window.md。
這個檔只在這個分支上跑：sv_lang_guard 沒有 ZH_YUE_SKIP_WINDOW 就整檔 skip。

做法：
- 沿用 P245／P246 的 harness (P245 檔的 _run、X5、_patch_method、_guest_kinds、_mixed_kinds；P246 檔的 X6；底下是 P240 的
  _run_timed＋假時鐘、P244 的 _LeadFakes、P228 的 Counting guard)。只 import、不改。
- 對照版本 (_run3)：
  - new＝14b7fcd (現行)。old＝6ad0b3a (skip_mandarin_yue 換成 None)。off＝開關關掉。
  - b2b＝b2b3808 (window 關掉：ZH_YUE_SKIP_WINDOW_MAX＝10**6，字表換回「谂啰唔」)。
  - d08＝d0807d0 (上限、window 都關掉，字表「谂」，全形拉丁不算)。
  - cap／wmax／win＝k：monkeypatch.setattr 換常數 (win 在 __init__ 讀，換了之後新建的 guard 才生效)。
  - cand：候選修正 (本輪低1)，在 window 之外再加「最近 24 片 (含這片) 已跳過 4 片就照比對」，只在這個檔裡用 exec 換上。
- 每片的計數 (_yue_skip_run、_recent_skips) 用包住 should_probe／skip_mandarin_yue 的紀錄器記下 (只讀，不改值)。
- 中日韓英輸入：中＝中文會議 (國語被標 yue、新字「乜」等)；日／韓＝只有漢字被標 yue 的日／韓文片、含新字的日韓漢字片；
  英＝英文來賓 (標 yue 國語樣亂碼／標 en)；外語來賓對照：馬來 (ms)、西 (es)、法 (fr)。粵語會議另列。
- 隨機 (random.Random，種子固定)：2451 (320 場外語來賓，和 P245／P246 同一批)、2452 (P245 l4 的 320 場)、2461 (中文會議 139＋40 場)、
  2471 (320 場，開關關掉＝6ad0b3a)、2472 (60 場中文會議夾新字片)。
- 會失敗的 (審查判定為產品缺口) 寫 strict xfail；不改 code_dispatcher/、hailo_whisper/、tools/e2e/，也不改 PC 的測試檔。
- 字元：檔案是 UTF-8。漢字、假名、諺文直接寫；這個檔沒有全形拉丁、全形空白、零寬字元、半形片假名、Jamo 原文。
- 測試執行時不呼叫 git，不讀真的錄音、紀要、逐字稿；人名用「王經理」這類假名。
未在 Windows／Pi 驗證；未用真實資料驗證 (只用自己造的切片文字；PC 的 .228 已存切片數字沒有重現)。
"""
import random
import re

import pytest

import test_review_sv_early_p228 as T

if "ZH_YUE_SKIP_WINDOW" not in T.GUARD_SRC:
    pytest.skip("這檔只審 ⑪ 的 P246 修正 (sv_lang_guard 有 ZH_YUE_SKIP_WINDOW) 的分支", allow_module_level=True)

import test_review_stack_7_8_9_10_p240 as R  # noqa: E402
import test_review_stack_zerolead_p244 as P4  # noqa: E402
import test_review_svauto_zh_yue_skip_p245 as P5  # noqa: E402
import test_review_svauto_zh_yue_rereview_p246 as P6  # noqa: E402
from test_review_sv_early_p228 import m  # noqa: E402,F401  (module fixture)

NEU = T.NEU
F4 = P5.F4
BIG = 10 ** 6
NEW5 = "揾㖞乜啫嘥"

X7 = {
    # 新字在國語 (簡體) 輸出裡可能出現的情形 (姓氏、文言、方言借詞)；中／日／韓／英。Whisper 寫國語或原語言 → 判支援
    "n_mie": ("<|yue|>", "乜经理说预算下周再讨论。", "乜經理說預算下週再討論。", NEU),           # 姓「乜」
    "n_wen": ("<|yue|>", "他揾泪说这个项目很难。", "他揾淚說這個項目很難。", NEU),                 # 文言「揾泪」
    "n_ze": ("<|yue|>", "这个价格不贵啫，我们再看看。", "這個價格不貴啦，我們再看看。", NEU),       # 方言借詞
    "n_sai": ("<|yue|>", "不要嘥时间，我们开始吧。", "不要浪費時間，我們開始吧。", NEU),            # 方言借詞
    "n_wo": ("<|yue|>", "他说明天开会㖞。", "他說明天開會喔。", NEU),
    "n_ja": ("<|yue|>", "乜野様会議開始。", "乜野様、会議を始めます。", NEU),                       # 日文人名漢字 (無假名)
    "n_ko": ("<|yue|>", "乜部長會議開始。", "먀 부장님 회의를 시작하겠습니다.", NEU),              # 韓文寫漢字
    "n_en": ("<|yue|>", "乜克的预算。", "Mike's budget.", NEU),                                       # 英文人名音譯
}


@pytest.fixture(autouse=True)
def _kinds7(monkeypatch):
    for k, v in {**P5.X5, **P6.X6, **X7}.items():
        monkeypatch.setitem(R.X, k, v)


# ---- 對照版本 ----

_NEVER = re.compile(r"(?!)")
CAND_SP = [("    self._recent_skips.append(False)\n",
            "    self._recent_skips.append(False)\n"
            "    self._nsl = getattr(self, '_nsl', 0) + 1\n")]
CAND_SK = [("    if sum(self._recent_skips) >= ZH_YUE_SKIP_WINDOW_MAX:\n",
            "    if sum(self._recent_skips) >= ZH_YUE_SKIP_WINDOW_MAX or "
            "sum(1 for i in getattr(self, '_skip_hist', []) if self._nsl - i < 32) >= 4:\n"),
           ("    self._yue_skip_run += 1\n",
            "    self._yue_skip_run += 1\n"
            "    self._skip_hist = [i for i in getattr(self, '_skip_hist', []) if self._nsl - i < 32] + [self._nsl]\n")]


def _install_log(m, mp):
    """每片記 (should_probe 回傳, skip 回傳, 片尾 _yue_skip_run, 片尾 _recent_skips[-1], 片尾 sum(_recent_skips))。只讀。"""
    G = m.g.ForeignLangGuard
    sp0, sk0 = G.should_probe, G.skip_mandarin_yue

    def _close(self):
        lg = self.__dict__.get("p247_log")
        if lg and "end" not in lg[-1]:
            rs = self._recent_skips
            lg[-1]["end"] = (self._yue_skip_run, bool(rs[-1]) if rs else None, sum(rs))

    def sp(self, sv_lang):
        _close(self)
        r = sp0(self, sv_lang)
        self.__dict__.setdefault("p247_log", []).append({"sp": r, "sk": None})
        return r

    def sk(self, sv_lang, sv_text):
        r = sk0(self, sv_lang, sv_text)
        self.__dict__["p247_log"][-1]["sk"] = r
        return r
    mp.setattr(G, "should_probe", sp)
    mp.setattr(G, "skip_mandarin_yue", sk)
    return _close


def _run3(m, monkeypatch, kinds, ver="new", cap=None, wmax=None, win=None, delay=13.0):
    with monkeypatch.context() as mp:
        g = m.g
        if ver == "b2b":
            mp.setattr(g, "ZH_YUE_SKIP_WINDOW_MAX", BIG)
            mp.setattr(g, "_ZH_YUE_EXTRA_CHARS", "谂啰唔")
        if ver == "d08":
            mp.setattr(g, "ZH_YUE_SKIP_WINDOW_MAX", BIG)
            mp.setattr(g, "ZH_YUE_SKIP_MAX_RUN", BIG)
            mp.setattr(g, "_ZH_YUE_EXTRA_CHARS", "谂")
            mp.setattr(g, "_FULLWIDTH_LATIN_RE", _NEVER)
        if cap is not None:
            mp.setattr(g, "ZH_YUE_SKIP_MAX_RUN", cap)
        if wmax is not None:
            mp.setattr(g, "ZH_YUE_SKIP_WINDOW_MAX", wmax)
        if win is not None:
            mp.setattr(g, "ZH_YUE_SKIP_WINDOW", win)
        if ver == "cand":
            P5._patch_method(m, mp, "should_probe", CAND_SP, "cand")
            P5._patch_method(m, mp, "skip_mandarin_yue", CAND_SK, "cand")
        close = _install_log(m, mp) if ver != "old" else None
        r = P5._run(m, mp, kinds, "old" if ver == "old" else ("off" if ver == "off" else "new"), delay)
    if close:
        close(r.guard)
    r.log = r.guard.__dict__.get("p247_log", [])
    return r


on_idx, used_whisper = P5.on_idx, P5.used_whisper
fires, votes, p244_ok = P6.fires, P6.votes, P6.p244_ok


def _ml(t):
    return P5._mandarin_like_model(t)


def _model(kinds, cap=3, win=8, wmax=3):
    """⑪＋上限＋window 照 docstring 自己算 (不經產品程式；外語模式成立前)。回 (跳過的片, 每片片尾 run, 每片片尾 window 和)。"""
    recent, out, run, runs, sums = [], [], 0, [], []
    for i, k in enumerate(kinds):
        lang, text = R.X[k][0], R.X[k][1]
        ctx = sum(1 for x in recent[-5:] if x == "<|zh|>") >= 4
        recent.append(lang)
        if lang != "<|yue|>":
            run = 0
        elif ctx and _ml(text) and run < cap and sum(1 for j in out if i - j < win) < wmax:
            out.append(i)
            run += 1
            recent[-1] = "<|zh|>"
        runs.append(run)
        sums.append(sum(1 for j in out if 0 <= i - j < win))
    return out, runs, sums


def _gold(name, got):
    """量測的數字釘住 (報告裡的表就是這些數字)。"""
    assert got == GOLD[name], (name, got)


GOLD = {   # 量到的數字 (第一次跑印出、逐項看過、對過規則後釘住)
    's1_k1': (10, None, None, [6, 8, 10, 12, 14, 16, 18, 20], [6, 8, 10, 14, 16, 18], 'S-S-S-P-S-S-S-P-'),
    's1_k2': (9, None, 13, [6, 7, 9, 10, 12, 13, 15, 16, 18, 19, 21, 22], [6, 7, 9], 'SS-SP-PPPPPPPPPPPP'),
    's1_k3': (8, None, 12, [6, 7, 8, 10, 11, 12, 14, 15, 16, 18, 19, 20, 22, 23, 24], [6, 7, 8], 'SSS-PPPPPPPPPPPPPPPP'),
    's1_k4': (8, 19, 12, [6, 7, 8, 11, 12, 13, 16, 17, 18], [6, 7, 8], 'SSSP-PPPPPPPPPPPPPPP'),
    's1_y3e': (8, 14, 11, [6, 7, 8, 10, 11, 12], [6, 7, 8], 'SSSPPPPPPPPPPPPP'),
    's1_ylat': (8, 10, 10, [6, 8], [6, 8], 'SPSPPPPPPPPPPPPP'),
    's1_after': (8, 11, 11, [6, 7, 8], [6, 7, 8], 'SSSPPPPPPPPPPPPPP'),
    's1_zy3z': (None, None, None, [6, 7, 8, 10, 11, 12, 14, 15, 16], [6, 7, 8], 'SSS-PPP-PPP----'),
    'sp_y1z1_en': ((10, 0), (None, 16), (28, 9), (18, 4)),
    'sp_y1z1_ms': ((10, 0), (None, 16), (28, 9), (18, 4)),
    'sp_y1z1_es': ((10, 0), (None, 16), (28, 9), (18, 4)),
    'sp_y1z1_fr': ((10, 0), (None, 16), (28, 9), (18, 4)),
    'sp_y1z2_en': ((12, 0), (None, 12), (None, 12), (24, 5)),
    'sp_y1z2_ms': ((12, 0), (None, 12), (None, 12), (24, 5)),
    'sp_y1z2_es': ((12, 0), (None, 12), (None, 12), (24, 5)),
    'sp_y1z2_fr': ((12, 0), (None, 12), (None, 12), (24, 5)),
    'sp_y1z3_en': ((14, 0), (None, 12), (None, 12), (30, 8)),
    'sp_y1z3_ms': ((14, 0), (None, 12), (None, 12), (30, 8)),
    'sp_y1z3_es': ((14, 0), (None, 12), (None, 12), (30, 8)),
    'sp_y1z3_fr': ((14, 0), (None, 12), (None, 12), (30, 8)),
    'sp_y2z6_en': ((14, 0), (None, 12), (None, 12), (30, 8)),
    'sp_y2z6_ms': ((14, 0), (None, 12), (None, 12), (30, 8)),
    'sp_y2z6_es': ((14, 0), (None, 12), (None, 12), (30, 8)),
    'sp_y2z6_fr': ((14, 0), (None, 12), (None, 12), (30, 8)),
    'cand_cost': {'pc': (139, 0, 0), 'stress': (40, 15, 0), 'l4': (320, 81, 4)},
    's2_int_en': ([6, 7, 8], 12, 16, [11], [12, 14, 15, 16, 18, 19, 20, 22, 23, 24], [1, 1, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14]),
    's2_int_ms': ([6, 7, 8], 12, 16, [10], [12, 14, 15, 16, 18, 19, 20, 22, 23, 24], [2, 2, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15]),
    's2_int_es': ([6, 7, 8], 12, 16, [10], [12, 14, 15, 16, 18, 19, 20, 22, 23, 24], [2, 2, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15]),
    's2_int_fr': ([6, 7, 8], 12, 16, [11], [12, 14, 15, 16, 18, 19, 20, 22, 23, 24], [1, 1, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14]),
    's3_r2zh_sess': [(137, [8, 9, 12, 13], [8, 9, 12, 13], [8, 9, 12], [13], 0)],
    's4_rand': [41, 41, 0, 21, 0],
}


# =====================================================================================================================
# 請看 1：window 和連續上限的交互
# =====================================================================================================================

def test_s1_counter_sites_static():
    """_recent_skips、_yue_skip_run 被讀、被改的每一處 (14b7fcd)；skip_mandarin_yue 唯一的呼叫點在 should_probe 回 True 之後。"""
    src = T.GUARD_SRC
    lines = src.splitlines()
    rs = [i + 1 for i, ln in enumerate(lines) if "_recent_skips" in ln]
    yr = [i + 1 for i, ln in enumerate(lines) if "_yue_skip_run" in ln and not ln.lstrip().startswith("#")]
    assert rs == [202, 246, 271, 274, 275] and yr == [201, 248, 269, 273]
    assert lines[245].strip() == "self._recent_skips.append(False)" and lines[244].strip() == "self._recent_langs.append(sv_lang)"
    i_sp = src.index("def should_probe")
    assert src.index("self._recent_skips.append(False)", i_sp) < src.index("if not ENABLED", i_sp)
    i_sk = src.index("def skip_mandarin_yue")
    body = src[i_sk:src.index("def wants_early_defer")]
    assert body.index("ZH_YUE_SKIP_MAX_RUN") < body.index("ZH_YUE_SKIP_WINDOW_MAX") < body.index("self._yue_skip_run += 1")
    assert body.index("self._yue_skip_run += 1") < body.index("self._recent_skips[-1] = True") < body.index("return True")
    assert body.count("return True") == 1
    assert P5.VP_SRC.count("zh_yue_skip(") == 1 and "if probe_now and zh_yue_skip is not None and zh_yue_skip(" in P5.VP_SRC
    assert "skip_mandarin_yue" not in P5.REFINE_SRC and "_recent_skips" not in P5.VP_SRC + P5.REFINE_SRC


def _row(r):
    """每片：S＝跳過、P＝照比對 (should_probe True 且沒跳)、-＝不比對；加片尾 (run, window 和)。"""
    out = []
    for e in r.log:
        c = "S" if e["sk"] else ("P" if e["sp"] else "-")
        out.append((c,) + e["end"][::2])
    return out


def _check_sync(r, kinds):
    """每片同步：跳過的片兩邊都記 (_recent_skips[-1] True、run+1)，照比對／不比對的片兩邊都不記；window 和＝最近 8 片的跳過數。"""
    assert len(r.log) == len(kinds)
    sk = [i for i, e in enumerate(r.log) if e["sk"]]
    assert sk == r.skipped
    run = 0
    for i, e in enumerate(r.log):
        if R.X[kinds[i]][0] != "<|yue|>":
            run = 0
        if e["sk"]:
            run += 1
        assert e["end"] == (run, bool(e["sk"]), sum(1 for j in sk if 0 <= i - j < 8)), (i, e)


SEQ = {   # 中文會議 6 片 zh 之後 (F＝ms；k＝1～4 的「國語樣 yue×k → zh」重複、×3→en、和有拉丁 yue 交錯、外語模式成立前後)
    "k1": (["g_ms_yg"] + ["zh"]) * 8,
    "k2": (["g_ms_yg"] * 2 + ["zh"]) * 6,
    "k3": (["g_ms_yg"] * 3 + ["zh"]) * 5,
    "k4": (["g_ms_yg"] * 4 + ["zh"]) * 4,
    "y3e": (["g_ms_yg"] * 3 + ["g_ms_en"]) * 4,
    "ylat": ["g_ms_yg", "g_ms_yl"] * 8,
    "after": ["g_ms_yg"] * 12 + ["zh"] + ["g_ms_yg"] * 4,
    "zy3z": (["zy"] * 3 + ["zh"]) * 3 + ["zh"] * 3,
}


@pytest.mark.parametrize("name", list(SEQ))
def test_s1_sequences_sync(m, monkeypatch, name):
    """每片「跳／比對」、兩個計數、外語模式成立的片：6ad0b3a／b2b3808／14b7fcd 並列 (數字釘 GOLD)；14b7fcd 每片兩個計數同步、
    跳過的片＝規則模型 (外語模式成立前)。"""
    kinds = ["zh"] * 6 + SEQ[name]
    o, b, n = (_run3(m, monkeypatch, kinds, v) for v in ("old", "b2b", "new"))
    _check_sync(n, kinds)
    on = on_idx(n)
    assert n.skipped == [i for i in _model(kinds)[0] if on is None or i < on]
    assert all(p244_ok(r) for r in (o, b, n))
    _gold(f"s1_{name}", (on_idx(o), on_idx(b), on, b.skipped, n.skipped, "".join(c for c, *_ in _row(n))[6:]))


SPARSE = {   # 外語來賓國語樣 yue 片稀疏 (中間夾 zh)：任 7 片內最多 2 片時，window 判斷 (之前 7 片＋這片) 永遠不到 3
    "y1z1": (["{g}"] + ["zh"]) * 16,
    "y1z2": (["{g}"] + ["zh"] * 2) * 12,
    "y1z3": (["{g}"] + ["zh"] * 3) * 12,
    "y2z6": (["{g}"] * 2 + ["zh"] * 6) * 6,
}


def _sparse(F, shape="y1z2"):
    return ["zh"] * 6 + [k.format(g=f"g_{F}_yg") for k in SPARSE[shape]]


@pytest.mark.parametrize("F", F4)
def test_l1_sparse_never_detected(m, monkeypatch, F):
    """本輪低1 最短例子：中文會議 6 片 zh → 外語來賓國語樣亂碼 yue×1、主持人／口譯 zh×2，重複 12 次。
    6ad0b3a 來賓第 3 片 (片 12) 成立；14b7fcd 每片 yue 之前 7 片內只有 2 片跳過 (window 判斷時到不了 3)、zh 又把連續上限歸 0 →
    12 片全跳 (片尾 window 和最多 3、連續計數最多 1)、整場不比對、不觸發、外語模式不成立、亂碼留在稿上 (和 b2b3808 相同)。"""
    kinds = _sparse(F)
    o, b, n = (_run3(m, monkeypatch, kinds, v) for v in ("old", "b2b", "new"))
    guest = [i for i in range(6, len(kinds)) if kinds[i] != "zh"]
    assert on_idx(o) == 12
    assert n.skipped == b.skipped == guest and on_idx(n) is None
    assert n.n_live == 0 and fires(n) == [] and used_whisper(n) == []
    assert max(e["end"][2] for e in n.log) == 3 and max(e["end"][0] for e in n.log) == 1
    assert R._fields(n)["live"] == R._fields(b)["live"]


@pytest.mark.xfail(strict=True, reason="P247 低1：之前 7 片內最多 2 片跳過時 window 永遠到不了 3，中間夾 zh 又把連續上限歸 0；"
                                       "外語來賓的國語樣 yue 片每 3 片 1 片時全跳，外語模式不成立")
@pytest.mark.parametrize("F", F4)
def test_l1_sparse_detected_eventually(m, monkeypatch, F):
    """同上：來賓 36 片 (12 片國語樣 yue) 之內外語模式要成立。候選修正 cand (再加最近 32 片已跳過 4 片就照比對) 下片 24 成立。"""
    n = _run3(m, monkeypatch, _sparse(F))
    assert on_idx(n) is not None


@pytest.mark.parametrize("F", F4)
@pytest.mark.parametrize("shape", list(SPARSE))
def test_l1_sparse_family(m, monkeypatch, shape, F):
    """稀疏家族 (每 2／3／4 片 1 片、每 8 片 2 片)：外語模式成立的片和跳過片數 old／b2b3808／14b7fcd／cand (數字釘 GOLD)。
    y1z1 在 14b7fcd 晚 18 片 (108 s) 才成立；其他三種 14b7fcd 不成立，cand 都成立。"""
    kinds = _sparse(F, shape)
    rs = [_run3(m, monkeypatch, kinds, v) for v in ("old", "b2b", "new", "cand")]
    assert all(p244_ok(r) for r in rs)
    _check_sync(rs[2], kinds)
    assert on_idx(rs[3]) is not None
    _gold(f"sp_{shape}_{F}", tuple((on_idx(r), len(r.skipped)) for r in rs))


def test_l1_candidate_cost_zh(m, monkeypatch):
    """cand 在中文會議的代價：P246 的中文會議 (SEED 2461，PC 分布 139 場＋壓力 40 場) 和 P245 l4 的 320 場 (SEED 2452)：
    14b7fcd 和 cand 跳過的片、觸發場次不同的場數 (數字釘 GOLD)。cand 只在 32 片內已跳過 4 片時才多比對。"""
    rnd = random.Random(2461)
    groups = {"pc": [P6._zh_meeting(rnd, L) for L in [0] * 100 + [1] * 36 + [2] * 3],
              "stress": [P6._zh_meeting(rnd, rnd.randint(4, 8)) for _ in range(40)]}
    rnd = random.Random(2452)
    l4 = []
    for _ in range(320):
        r_zy, q = rnd.choice([0.05, 0.15, 0.3]), rnd.choice([0.03, 0.08, 0.15])
        l4.append([("zy" if x < r_zy else "x_en" if x < r_zy + q else "zh") for x in (rnd.random() for _ in range(rnd.randint(20, 50)))])
    groups["l4"] = l4
    got = {}
    for g, sess in groups.items():
        dsk = dfire = 0
        for kinds in sess:
            n, c = _run3(m, monkeypatch, kinds), _run3(m, monkeypatch, kinds, "cand")
            assert p244_ok(c)
            dsk += n.skipped != c.skipped
            dfire += bool(c.fires) and not n.fires
        got[g] = (len(sess), dsk, dfire)
    _gold("cand_cost", got)


# =====================================================================================================================
# 請看 2：PC 改的 never_detected、d08
# =====================================================================================================================

@pytest.mark.parametrize("F", F4)
def test_s2_interleaved_exact(m, monkeypatch, F):
    """P246 never_detected 拿掉的三個斷言 (n.n_live、fires(n)、used_whisper(n)) 在 14b7fcd 的正確值 (數字釘 GOLD)，
    加跳過的片、外語模式成立的片、提前量。zh 6 片 → (國語樣 yue×3 → zh)×5。d08 (這個檔的) ＝PC 的 _run2 d08 逐欄相同。"""
    kinds = P6._interleave(F)
    n = _run3(m, monkeypatch, kinds)
    _check_sync(n, kinds)
    assert p244_ok(n)
    d, d6 = _run3(m, monkeypatch, kinds, "d08"), P6._run2(m, monkeypatch, kinds, "d08")
    assert (d.skipped, R._fields(d), R._timing(d)) == (d6.skipped, R._fields(d6), R._timing(d6))
    _gold(f"s2_int_{F}", (n.skipped, on_idx(n), n.n_live, fires(n), used_whisper(n), P4.leads(n)))


# =====================================================================================================================
# 請看 3：GOLD 14 項重算
# =====================================================================================================================

def test_s3_gold_l1_l4_recompute(m, monkeypatch):
    """P245 檔 l1、l4 用這個檔自己的迴圈在 14b7fcd 重算，逐項等於 PC 釘的值 (P5.GOLD)。l1 每場跳過的片＝規則模型 (含 window)。"""
    rnd = random.Random(2451)
    skips, d_sl, d_s, never, earlier, same, old_on, new_on = [], [], [], 0, 0, 0, 0, 0
    per_f, never_pg = {F: [0, 0] for F in F4}, {}
    for _ in range(320):
        F, g0, kinds, g1 = P5._guest_kinds(rnd)
        pg = P5._guest_kinds.pg
        o, n = _run3(m, monkeypatch, kinds, "old"), _run3(m, monkeypatch, kinds)
        oo, nn = on_idx(o), on_idx(n)
        assert n.skipped == [i for i in _model(kinds)[0] if nn is None or i < nn]
        gs = [i for i in n.skipped if g0 <= i < g1]
        skips.append(len(gs))
        per_f[F][1] += 1
        per_f[F][0] += bool(gs)
        old_on += oo is not None
        new_on += nn is not None
        if oo is not None and nn is None:
            never += 1
            never_pg[pg] = never_pg.get(pg, 0) + 1
        elif oo is not None and nn is not None:
            if nn == oo:
                same += 1
            elif nn < oo:
                earlier += 1
            else:
                d_sl.append(nn - oo)
                d_s.append(round(P5.on_t(n) - P5.on_t(o), 1))
    got = {"guest_skip_sessions": sum(1 for x in skips if x), "guest_skips": P5._pct([x for x in skips if x]), "per_f": per_f,
           "old_on": old_on, "new_on": new_on, "never": never, "never_pg": dict(sorted(never_pg.items())), "same": same,
           "earlier": earlier, "later": P5._pct(d_sl), "later_s": P5._pct(d_s)}
    assert got == P5.GOLD["l1"]
    rnd = random.Random(2452)
    res = {}
    for _ in range(320):
        r_zy, q = rnd.choice([0.05, 0.15, 0.3]), rnd.choice([0.03, 0.08, 0.15])
        kinds = [("zy" if x < r_zy else "x_en" if x < r_zy + q else "zh") for x in (rnd.random() for _ in range(rnd.randint(20, 50)))]
        o, n = _run3(m, monkeypatch, kinds, "old"), _run3(m, monkeypatch, kinds)
        d = res.setdefault(f"r{r_zy}_q{q}", [0] * 8)
        vals = [1, on_idx(o) is not None, on_idx(n) is not None, len(used_whisper(o)), len(used_whisper(n)),
                len(o.refine or []), len(n.refine or []), on_idx(n) is not None and (on_idx(o) is None or on_idx(n) < on_idx(o))]
        for j, v in enumerate(vals):
            d[j] += v
    assert dict(sorted(res.items())) == P5.GOLD["l4"]


P6_ITEMS = [("test_r1_sequences", {"name": "y3z_x3"}), ("test_r1_sequences", {"name": "y3z_g3"})] + \
    [("test_l1_window_candidate", {"F": F}) for F in F4] + [("test_l1_other_shapes", {"name": k}) for k in ("y4z", "y3e", "y2z")] + \
    [("test_r2_cap_sweep_zh_meetings", {}), ("test_r2_cap_sweep_guest", {}), ("test_r5_never_sessions", {})]


def test_s3_gold_p246_recompute(m, monkeypatch):
    """P246 檔 12 項 (r1_y3z_x3／g3、win_*、fam_y4z／y3e／y2z、r2_zh、r2_guest、r5)：用 P246 交件時的量測迴圈 (PC 只改了 GOLD 和 d08，
    迴圈沒改) 在 14b7fcd 重算，收下量到的值 (不經 PC 的外掛)，逐項等於 PC 釘的新值。r3_um 不在內 (PC：沒變)。"""
    got = {}
    with monkeypatch.context() as mp:
        mp.setattr(P6, "_gold", lambda name, v: got.__setitem__(name, v))
        for fn, kw in P6_ITEMS:
            getattr(P6, fn)(m, monkeypatch, **kw)
    names = ["r1_y3z_x3", "r1_y3z_g3", "win_en", "win_ms", "win_es", "win_fr", "fam_y4z", "fam_y3e", "fam_y2z", "r2_zh", "r2_guest", "r5"]
    assert sorted(got) == sorted(names)
    assert all(got[k] == P6.GOLD[k] for k in names)
    assert got["r2_zh"]["pc_3"] == (1, 1, 0) and got["r2_guest"][3][0] == 17 and len(got["r5"]) == 17


def test_s3_r2_zh_window_session(m, monkeypatch):
    """r2_zh 的 pc_2～pc_inf 由 (0,0,0) 變 (1,1,0) 的那 1 場：P246 造的「最長連 2 片」中文會議兩串靠得近 (8 片內 3 片)，
    window 照比對第 3 片、不觸發 (數字釘 GOLD)。.228 的中文 139 場任 8 片內最多 2 片 (PC)，這種場次是合成分布才有。"""
    rnd = random.Random(2461)
    sess = [P6._zh_meeting(rnd, L) for L in [0] * 100 + [1] * 36 + [2] * 3]
    rows = []
    for i, kinds in enumerate(sess):
        b, n = _run3(m, monkeypatch, kinds, "b2b"), _run3(m, monkeypatch, kinds)
        if b.skipped != n.skipped:
            zy = [j for j, k in enumerate(kinds) if k in ("zy", "zy2")]
            rows.append((i, zy, b.skipped, n.skipped, fires(n), len(R._fields(n)["calls"])))
    _gold("s3_r2zh_sess", rows)


# =====================================================================================================================
# 請看 4：新字「揾㖞乜啫嘥」
# =====================================================================================================================



@pytest.mark.parametrize("kind", list(X7))
def test_s4_one_slice_fires(m, monkeypatch, kind):
    """中文會議 6 片 zh 夾 1 片 (標 yue、含新字) 再 3 片 zh：14b7fcd 照比對、觸發卸 LLM (Whisper 判支援，稿不變)；b2b3808 跳過、不觸發。
    中＝姓「乜」、文言「揾泪」、借詞「啫」「嘥」「㖞」；日＝日文人名漢字；韓＝寫漢字的韓文；英＝英文人名音譯「乜克」。"""
    t = R.X[kind][1]
    assert any(c in NEW5 for c in t)
    assert m.g.mandarin_like_yue(t) is False
    with monkeypatch.context() as mp:
        mp.setattr(m.g, "_ZH_YUE_EXTRA_CHARS", "谂啰唔")
        assert m.g.mandarin_like_yue(t) is True
    kinds = ["zh"] * 6 + [kind] + ["zh"] * 3
    n, b = _run3(m, monkeypatch, kinds), _run3(m, monkeypatch, kinds, "b2b")
    assert b.skipped == [6] and b.fires == []
    assert n.skipped == [] and fires(n) == [6] and "foreign" not in votes(n) and on_idx(n) is None
    assert R._fields(n)["live"] == R._fields(b)["live"] and p244_ok(n)


def test_s4_random_new_char_meetings(m, monkeypatch):
    """60 場中文會議 (SEED 2472，30～60 片 zh)，每片 3% 是標 yue、含新字的國語片 (中文 5 句)：14b7fcd 和 b2b3808 的
    觸發場次、叫 Whisper 的片數 (數字釘 GOLD)。外語模式都不成立。"""
    rnd = random.Random(2472)
    zk = ["n_mie", "n_wen", "n_ze", "n_sai", "n_wo"]
    got = [0, 0, 0, 0, 0]
    for _ in range(60):
        kinds = ["zh"] * 6 + [rnd.choice(zk) if rnd.random() < 0.03 else "zh" for _ in range(rnd.randint(24, 54))]
        n, b = _run3(m, monkeypatch, kinds), _run3(m, monkeypatch, kinds, "b2b")
        assert on_idx(n) is None and on_idx(b) is None and p244_ok(n)
        got[0] += any(k.startswith("n_") for k in kinds)
        got[1] += bool(n.fires)
        got[2] += bool(b.fires)
        got[3] += len(R._fields(n)["calls"])
        got[4] += len(R._fields(b)["calls"])
    _gold("s4_rand", got)


# =====================================================================================================================
# 請看 5：上限維持 3 (window 開著)
# =====================================================================================================================

def test_s5_cap_ge3_redundant(m, monkeypatch):
    """window 8／3 開著時，上限 3、4、不限逐場相同 (跳過的片、欄位、時間)：連續 3 片跳過一定落在最近 8 片內，window 先擋。
    → 上限只有 1、2 有作用；`_yue_skip_run >= 3` 那行在 14b7fcd 等於不會單獨生效 (突變 W01「拿掉上限判斷」行為等價)。
    隨機：SEED 2451 外語來賓 320 場＋SEED 2461 中文會議 179 場。"""
    rnd = random.Random(2451)
    sess = [P5._guest_kinds(rnd)[2] for _ in range(320)]
    rnd = random.Random(2461)
    sess += [P6._zh_meeting(rnd, L) for L in [0] * 100 + [1] * 36 + [2] * 3] + [P6._zh_meeting(rnd, rnd.randint(4, 8)) for _ in range(40)]
    for kinds in sess:
        a = _run3(m, monkeypatch, kinds)
        for cap in (4, BIG):
            c = _run3(m, monkeypatch, kinds, cap=cap)
            assert (a.skipped, R._fields(a), R._timing(a)) == (c.skipped, R._fields(c), R._timing(c))


# =====================================================================================================================
# 請看 6：開關關掉＝6ad0b3a；P244 不變量
# =====================================================================================================================

def test_s6_flag_off_equals_old_random(m, monkeypatch):
    """隨機 320 場 (SEED 2471，P5._mixed_kinds 加新字片／稀疏來賓)：開關關掉和 6ad0b3a 逐欄＋時間相同；14b7fcd 每場 P244 不變量成立、
    每片兩個計數同步；每 8 場另外比 ENABLED 關掉 new＝old。"""
    rnd = random.Random(2471)
    for k in range(320):
        kinds = P5._mixed_kinds(rnd)
        if rnd.random() < 0.3:
            kinds = kinds + [rnd.choice(list(X7))] + ["zh"] * 2
        if rnd.random() < 0.2:
            kinds = ["zh"] * 6 + ([f"g_{rnd.choice(F4)}_yg"] + ["zh"] * rnd.randint(1, 3)) * rnd.randint(2, 8)
        delay = (0.0, 13.0, 60.0)[k % 3]
        o, f = _run3(m, monkeypatch, kinds, "old", delay=delay), _run3(m, monkeypatch, kinds, "off", delay=delay)
        assert f.skipped == []
        assert (R._fields(o), R._timing(o)) == (R._fields(f), R._timing(f))
        n = _run3(m, monkeypatch, kinds, delay=delay)
        assert p244_ok(n)
        _check_sync(n, kinds)
        if k % 8 == 0:
            with monkeypatch.context() as mp:
                mp.setattr(m.g, "ENABLED", False)
                o2, n2 = _run3(m, mp, kinds, "old", delay=delay), _run3(m, mp, kinds, delay=delay)
            assert n2.skipped == [] and (R._fields(o2), R._timing(o2)) == (R._fields(n2), R._timing(n2))


def test_s6_env_off_fresh_module(monkeypatch):
    """PI5_LANG_GUARD_ZH_YUE_SKIP=0 另載一份模組：ZH_YUE_SKIP False、window 常數照樣 8／3；skip 一律 False，_recent_skips 照記 False。"""
    import importlib.util
    monkeypatch.setenv("PI5_LANG_GUARD_ZH_YUE_SKIP", "0")
    spec = importlib.util.spec_from_file_location("sv_lang_guard_p247_off", T.CD / "sv_lang_guard.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.ZH_YUE_SKIP is False and (mod.ZH_YUE_SKIP_WINDOW, mod.ZH_YUE_SKIP_WINDOW_MAX, mod.ZH_YUE_SKIP_MAX_RUN) == (8, 3, 3)
    assert mod._ZH_YUE_EXTRA_CHARS == "谂啰唔" + NEW5
    g = mod.ForeignLangGuard()
    for _ in range(5):
        g.should_probe("<|zh|>")
    assert g.should_probe("<|yue|>") is True and g.skip_mandarin_yue("<|yue|>", P5.ZY) is False
    assert list(g._recent_skips) == [False] * 6 and g._recent_skips.maxlen == 8
