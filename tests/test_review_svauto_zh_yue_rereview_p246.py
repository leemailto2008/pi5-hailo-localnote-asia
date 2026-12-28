# -*- coding: utf-8 -*-
"""P246 (agy@mac，2026-12-23)：複審提案 ⑪ 的 P245 修正 (0049＝542764d＝PC 83344f3)。只報不修。

審查對象：git diff 7da2c92 542764d 的 sv_lang_guard.py (+19：ZH_YUE_SKIP_MAX_RUN＝3、_yue_skip_run、_ZH_YUE_EXTRA_CHARS「谂啰唔」、
_FULLWIDTH_LATIN_RE)。PC 改的 P245 測試檔另外在報告逐條判斷，這個檔不改它。
報告：~/wrk_herdr_agy/mac_reports/P246-localnote-svauto-zh-yue-rereview.md。
這個檔只在這個分支上跑：sv_lang_guard 沒有 ZH_YUE_SKIP_MAX_RUN 就整檔 skip。

做法：
- 沿用 P245 的 harness (tests/test_review_svauto_zh_yue_skip_p245.py 的 _run、X5 切片種類、_patch_method；底下是 P240 的
  _run_timed＋假時鐘、P244 的 _LeadFakes、P228 的 Counting guard)。只 import、不改。
- 對照版本 (_run2)：
  - new＝542764d (現行)。old＝6ad0b3a (skip_mandarin_yue 換成 None)。off＝開關關掉。
  - cap＝k：monkeypatch.setattr(sv_lang_guard, "ZH_YUE_SKIP_MAX_RUN", k)；k＝10**6 當作不限。
  - lit0：字面判斷換回 d0807d0 (_ZH_YUE_EXTRA_CHARS＝"谂"、_FULLWIDTH_LATIN_RE 不比對任何字)。
  - d08＝cap 10**6＋lit0，等於 d0807d0 (沒有上限的版本)。
  - window：候選修正 (P246 低1)，在上限之外再加「最近 8 片 (含這片) 已跳過 3 片就照比對」，只在這個檔裡用 exec 換上。
- 中日韓英輸入：中＝中文會議 (國語被標 yue、「唔」語氣詞、全形字母)；日／韓＝只有漢字被標 yue 的日／韓文來賓、含「唔」的日韓漢字片；
  英＝英文來賓 (標 yue 國語樣亂碼／標 en)、全形 OK；外語來賓對照：馬來 (ms)、西 (es)、法 (fr)。粵語會議另列。
- 隨機 (random.Random，種子固定)：2451 (320 場，和 P245 同一批外語來賓)、2461 (中文會議 139 場＋壓力 40 場)、
  2463 (320 場，開關關掉＝6ad0b3a)、2464 (60 場中文會議夾「唔」語氣詞)。
- 會失敗的 (審查判定為產品缺口) 寫 strict xfail；不改 code_dispatcher/、hailo_whisper/、tools/e2e/，也不改 PC 的測試檔。
- 字元：檔案是 UTF-8。漢字、假名、諺文直接寫；全形拉丁字母一律寫成 \\uff21 這類跳脫 (例：\\uff2f\\uff2b＝全形 OK)；
  這個檔沒有全形空白、零寬字元、半形片假名、Jamo 原文。
- 測試執行時不呼叫 git，不讀真的錄音、紀要、逐字稿；人名用「王經理」這類假名。
未在 Windows／Pi 驗證；未用真實資料驗證 (只用自己造的切片文字；PC 的 .228 已存切片數字沒有重現，中文會議的國語 yue 連續片數分布照 PC 原文造)。
"""
import random
import re

import pytest

import test_review_sv_early_p228 as T

if "ZH_YUE_SKIP_MAX_RUN" not in T.GUARD_SRC:
    pytest.skip("這檔只審 ⑪ 的 P245 修正 (sv_lang_guard 有 ZH_YUE_SKIP_MAX_RUN) 的分支", allow_module_level=True)

import test_review_stack_7_8_9_10_p240 as R  # noqa: E402
import test_review_stack_zerolead_p244 as P4  # noqa: E402
import test_review_svauto_zh_yue_skip_p245 as P5  # noqa: E402
from test_review_sv_early_p228 import m  # noqa: E402,F401  (module fixture)

NEU = T.NEU
F4 = P5.F4
VP_SRC = P5.VP_SRC
REFINE_SRC = P5.REFINE_SRC
BIG = 10 ** 6

FW_OK = "\uff2f\uff2b"          # 全形 OK
FW_A = "\uff21"                 # 全形 A
X6 = {
    # 國語語氣詞「唔」(中／日／韓)；全形字母 (中／英)。Whisper 寫國語或原語言 → 判支援
    "zm1": ("<|yue|>", "唔，好的，我们下周再讨论。", "嗯，好的，我們下週再討論。", NEU),
    "zm2": ("<|yue|>", "唔……我想一下预算的问题。", "嗯……我想一下預算的問題。", NEU),
    "zfw1": ("<|yue|>", FW_OK + "，我们开始。", "OK，我們開始。", NEU),
    "zfw2": ("<|yue|>", FW_A + "方案的预算比较高。", "A方案的預算比較高。", NEU),
    "jm": ("<|yue|>", "唔、会議開始。", "うーん、会議を始めます。", NEU),
    "km": ("<|yue|>", "唔，會議開始。", "음, 회의를 시작하겠습니다.", NEU),
    "zfw3": ("<|yue|>", "\uff4f\uff4b，我们开始。", "ok，我們開始。", NEU),   # 全形小寫 ok (突變 K10：範圍只留大寫)
    "zlo": ("<|yue|>", "好啰，我们下周再讨论。", "好囉，我們下週再討論。", NEU),   # 簡體「啰」(國語也會寫；突變 K07)
    "efw": ("<|yue|>", FW_OK + "的，没有问题。", "OK, no problem.", NEU),
}


@pytest.fixture(autouse=True)
def _kinds6(monkeypatch):
    for k, v in {**P5.X5, **X6}.items():
        monkeypatch.setitem(R.X, k, v)


# ---- 對照版本 ----

_NEVER = re.compile(r"(?!)")
WIN_SP = [("    self._recent_langs.append(sv_lang)\n",
           "    self._recent_langs.append(sv_lang)\n"
           "    self._nsl = getattr(self, '_nsl', 0) + 1\n")]
WIN_SK = [("    if self._yue_skip_run >= ZH_YUE_SKIP_MAX_RUN:\n",
           "    if self._yue_skip_run >= ZH_YUE_SKIP_MAX_RUN or sum(1 for i in getattr(self, '_skip_hist', []) if self._nsl - i < 8) >= 3:\n"),
          ("    self._yue_skip_run += 1\n",
           "    self._yue_skip_run += 1\n"
           "    self._skip_hist = [i for i in getattr(self, '_skip_hist', []) if self._nsl - i < 8] + [self._nsl]\n")]


def _run2(m, monkeypatch, kinds, ver="new", cap=None, lit0=False, delay=13.0):
    with monkeypatch.context() as mp:
        if ver == "d08":
            ver, cap, lit0 = "new", BIG, True
        if cap is not None:
            mp.setattr(m.g, "ZH_YUE_SKIP_MAX_RUN", cap)
        if lit0:
            mp.setattr(m.g, "_ZH_YUE_EXTRA_CHARS", "谂")
            mp.setattr(m.g, "_FULLWIDTH_LATIN_RE", _NEVER)
            mp.setattr(m.g, "ZH_YUE_SKIP_WINDOW_MAX", BIG)   # PC 12-23 收 P246 低1 後：重現 d0807d0 也要關掉 window
        if ver == "window":
            P5._patch_method(m, mp, "should_probe", WIN_SP, "win")
            P5._patch_method(m, mp, "skip_mandarin_yue", WIN_SK, "win")
            ver = "new"
        return P5._run(m, mp, kinds, ver, delay)


on_idx, used_whisper = P5.on_idx, P5.used_whisper


def fires(r):
    return [i for i, _ in r.fires]


def votes(r):
    return R._fields(r)["votes"]


def p244_ok(r):
    """P244 的不變量：觸發最多 1 次、錄音中每次叫 Whisper 都在觸發的下一片以後 (提前量 ≥ 1)。"""
    return len(r.fires) <= 1 and all(x is not None and x >= 1 for x in P4.leads(r))


GOLD = {   # 量到的數字 (第一次跑印出、逐項看過、對過規則後釘住)
    'r1_y3_l_y2': ([6, 7, 8], 11, [9], [11]),
    'r1_y3_c_y2': ([6, 7, 8], None, [9], []),
    'r1_y3z_x3': ([6, 7, 8], None, [10], []),
    'r1_y3z_g3': ([6, 7, 8], 12, [10], [12, 14, 15, 16]),
    'r1_ye_alt': ([6, 8], 10, [7], [10, 11, 12, 13]),
    'win_en': (12, [12, 14, 15, 16, 18, 19, 20, 22, 23, 24], [11], [1, 1, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14], [6, 7, 8], [10], [6, 7, 8], [10]),
    'win_ms': (12, [12, 14, 15, 16, 18, 19, 20, 22, 23, 24], [10], [2, 2, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15], [6, 7, 8], [10], [6, 7, 8], [10]),
    'win_es': (12, [12, 14, 15, 16, 18, 19, 20, 22, 23, 24], [10], [2, 2, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15], [6, 7, 8], [10], [6, 7, 8], [10]),
    'win_fr': (12, [12, 14, 15, 16, 18, 19, 20, 22, 23, 24], [11], [1, 1, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14], [6, 7, 8], [10], [6, 7, 8], [10]),
    'fam_y4z': ((8, 0), (12, 3), (12, 3)),
    'fam_y3e': ((8, 0), (11, 3), (11, 3)),
    'fam_y3l': ((8, 0), (11, 3), (11, 3)),
    'fam_y2z': ((9, 0), (13, 3), (13, 3)),
    'r2_zh': {'pc_1': (3, 5, 0), 'pc_2': (1, 1, 0), 'pc_3': (1, 1, 0), 'pc_4': (1, 1, 0), 'pc_inf': (1, 1, 0), 'stress_1': (39, 258, 236), 'stress_2': (39, 205, 187), 'stress_3': (39, 153, 130), 'stress_4': (39, 153, 130), 'stress_inf': (39, 153, 130)},
    'r2_guest': {1: (4, 81, 1, 5), 2: (13, 82, 2, 5), 3: (17, 79, 2, 5), 4: (17, 79, 2, 5), 'inf': (17, 79, 2, 5)},
    'r3_um': [45, 45, 0, 43, 0],
    'r4_chain_en_4': (10, 6, [7]),
    'r4_chain_ms_4': (10, 6, [7]),
    'r4_chain_en_8': (16, 6, [7]),
    'r4_chain_ms_8': (16, 6, [7]),
    'r4_chain_en_12': (None, 4, [7]),
    'r4_chain_ms_12': (None, 4, [7]),
    'r4_chain_en_20': (None, 4, [7]),
    'r4_chain_ms_20': (None, 4, [7]),
    'r4_jk_ja_kanji_yue': (['ok', 'ok', 'ok', 'ok'], [], [8, 6, 7, 9], [], True),
    'r4_jk_ko_hanja_yue': (['ok', 'ok', 'ok', 'ok'], [], [8, 6, 7, 9], [], True),
    'x4_zh_0': ([], None, []),
    'x4_zh_13': ([], None, []),
    'x4_zh_60': ([], None, []),
    'x4_ja_0': ([], None, []),
    'x4_ja_13': ([], None, []),
    'x4_ja_60': ([], None, []),
    'x4_ko_0': ([], None, []),
    'x4_ko_13': ([], None, []),
    'x4_ko_60': ([], None, []),
    'x4_en_0': ([], None, []),
    'x4_en_13': ([], None, []),
    'x4_en_60': ([], None, []),
    'r5': [('en', 3, 1, 2, False, 0, 0, 9), ('en', 3, 3, 0, False, 0, 0, 9), ('en', 4, 2, 2, False, 0, 0, 7), ('en', 4, 3, 1, False, 0, 0, 12), ('en', 5, 3, 2, False, 0, 0, 13), ('en', 7, 3, 4, True, 2, 2, 8), ('en', 10, 3, 7, True, 4, 3, 10), ('es', 4, 2, 2, False, 2, 1, 9), ('es', 4, 3, 1, True, 0, 0, 7), ('es', 5, 3, 2, False, 0, 0, 8), ('fr', 4, 3, 1, True, 0, 0, 12), ('fr', 5, 3, 2, False, 2, 2, 12), ('ms', 3, 3, 0, False, 0, 0, 12), ('ms', 4, 2, 2, False, 0, 0, 11), ('ms', 4, 2, 2, False, 0, 0, 11), ('ms', 5, 3, 2, False, 0, 0, 10), ('ms', 5, 3, 2, False, 2, 1, 9)],
}


def _gold(name, got):
    """量測的數字釘住 (報告裡的表就是這些數字)。"""
    assert got == GOLD[name], (name, got)


# =====================================================================================================================
# 請看 1：重新計數
# =====================================================================================================================

def test_r1_counter_sites_static():
    """_yue_skip_run 只有 4 處：__init__ 設 0、should_probe 遇到非 yue 歸 0 (在 ENABLED 判斷之前)、skip_mandarin_yue 比上限、+= 1。
    skip_mandarin_yue 只在 voice_pipeline 一處、而且只在 should_probe 回 True 之後呼叫 (同一片)；高精度稿不呼叫。"""
    src = T.GUARD_SRC
    assert src.count("_yue_skip_run") == 4
    sp = src[src.index("    def should_probe("):src.index("    def skip_mandarin_yue(")]
    assert sp.index("self._yue_skip_run = 0") < sp.index("if not ENABLED")
    assert sp.index("self._recent_langs.append(sv_lang)") < sp.index("self._yue_skip_run = 0")
    sk = src[src.index("    def skip_mandarin_yue("):src.index("    def wants_early_defer(")]
    assert sk.index("self.foreign_mode()") < sk.index("ZH_YUE_SKIP_MAX_RUN") < sk.index("self._yue_skip_run += 1") < sk.index("self.zh_yue_skipped += 1")
    assert VP_SRC.count("skip_mandarin_yue") == 1 and VP_SRC.count("zh_yue_skip(") == 1
    assert 'if probe_now and zh_yue_skip is not None and zh_yue_skip(res.get("lang", ""), res.get("raw_text", "")):' in VP_SRC
    assert "skip_mandarin_yue" not in REFINE_SRC


SEQ = {   # 中文會議 6 片 zh 之後
    "y3_l_y2": ["g_ms_yg"] * 3 + ["g_ms_yl"] + ["g_ms_yg"] * 2,    # 第 4 片有拉丁 (照比對、不歸 0) → 之後國語樣照比對
    "y3_c_y2": ["zy"] * 3 + ["yue_c"] + ["zy"] * 2,               # 第 4 片粵語口語 (照比對、不歸 0)
    "y3z_x3": (["zy"] * 3 + ["zh"]) * 3,                           # 國語 yue×3 → zh 歸 0 → ×3 …：全跳
    "y3z_g3": (["g_ms_yg"] * 3 + ["zh"]) * 3,                      # 同上但是外語來賓的國語樣亂碼：全跳 (低1)
    "ye_alt": ["g_ms_yg", "g_ms_en"] * 4,                          # 來賓 en 和國語樣 yue 交錯：en 歸 0，但中文情境兩片就斷
}


@pytest.mark.parametrize("name", list(SEQ))
def test_r1_sequences(m, monkeypatch, name):
    """每片跳／比對 (跳過的片號) 和外語模式成立的片；數字釘在 GOLD。跳過的片＝照規則自己算的 (_model)。"""
    kinds = ["zh"] * 6 + SEQ[name]
    n = _run2(m, monkeypatch, kinds)
    assert n.skipped == _model(kinds)
    assert p244_ok(n)
    _gold(f"r1_{name}", (n.skipped, on_idx(n), fires(n), used_whisper(n)))


def _model(kinds, cap=3, win=8, wmax=3):
    """⑪＋上限照 docstring 自己算 (不經產品程式；外語模式成立前)。字面判斷用 542764d 的 (含「谂啰唔」、全形拉丁)。
    PC 12-23 收 P246 低1：再加「最近 win 片 (含這片) 已跳過 wmax 片就照比對」；字表再補「揾㖞乜啫嘥」。"""
    recent, out, run = [], [], 0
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
    return out


def _ml(t):
    if re.search(r"[A-Za-z\u00c0-\u024f\u1e00-\u1eff\uff21-\uff3a\uff41-\uff5a]", t):
        return False
    if re.search("[\u3040-\u30ff\u31f0-\u31ff\uff66-\uff9f\uac00-\ud7af\u1100-\u11ff\u3130-\u318f]", t):
        return False
    if not re.search("[\u3400-\u9fff]", t):
        return False
    return not any(c in "嘅咗喺佢哋嘢冇啲嚟嗰咩睇畀啱搵攞諗㗎囉喎嘞噉咁谂啰唔揾㖞乜啫嘥" for c in t)


# ---- 低1：每串跳 3 片、中間夾 zh 重新計數 ----

def _interleave(F, runs=5):
    """中文會議 6 片 zh → 外語來賓：國語樣亂碼 yue×3、主持人 zh×1，重複 runs 次 (例：逐段口譯)。"""
    return ["zh"] * 6 + ([f"g_{F}_yg"] * 3 + ["zh"]) * runs


@pytest.mark.parametrize("F", F4)
def test_l1_interleaved_never_detected(m, monkeypatch, F):
    """最短例子：6ad0b3a 來賓第 3 片 (片 8) 成立；542764d／d0807d0 來賓的國語樣 yue 片全跳過 (每串 3 片、zh 歸 0)、
    整場不比對、外語模式不成立、亂碼留在稿上。PC 12-23 收 window 後：d0807d0 (d08) 照樣不成立，產品 (new) 成立 (＝window)。"""
    kinds = _interleave(F)
    o, n, d = _run2(m, monkeypatch, kinds, "old"), _run2(m, monkeypatch, kinds), _run2(m, monkeypatch, kinds, "d08")
    guest = [i for i in range(6, len(kinds)) if kinds[i] != "zh"]
    assert on_idx(o) == 8
    assert d.skipped == guest and on_idx(d) is None
    assert n.skipped != guest and on_idx(n) is not None and p244_ok(n)


@pytest.mark.parametrize("F", F4)
def test_l1_interleaved_detected_eventually(m, monkeypatch, F):
    # 原 strict xfail「P246 低1」；PC 12-23 收 window (最近 8 片已跳過 3 片就照比對) 後翻正 → 拿掉 xfail
    """同上：來賓 20 片 (15 片國語樣 yue) 之內外語模式要成立。候選修正 window (最近 8 片已跳過 3 片就照比對) 下成立
    (test_l1_window_candidate)。"""
    n = _run2(m, monkeypatch, _interleave(F))
    assert on_idx(n) is not None


@pytest.mark.parametrize("F", F4)
def test_l1_window_candidate(m, monkeypatch, F):
    """候選修正 window 的效果和代價 (數字釘 GOLD)：
    - 低1 的例子成立；P245 低1 的例子 (來賓 8 片國語樣) 和 542764d 相同；
    - PC 的「連 3 片國語 yue」照樣全跳、不觸發；
    - 代價：國語 yue×3、zh、國語 yue×3 (8 片內跳過 3 片以上) 時第 2 串照比對、觸發卸 LLM。"""
    w = _run2(m, monkeypatch, _interleave(F), "window")
    assert on_idx(w) is not None and p244_ok(w)
    k8 = ["zh"] * 6 + [f"g_{F}_yg"] * 8
    a, b = _run2(m, monkeypatch, k8), _run2(m, monkeypatch, k8, "window")
    assert (a.skipped, on_idx(a)) == (b.skipped, on_idx(b))
    k3 = ["zh"] * 6 + ["zy"] * 3 + ["zh"] * 3
    c = _run2(m, monkeypatch, k3, "window")
    assert c.skipped == [6, 7, 8] and c.fires == []
    kc = ["zh"] * 6 + (["zy"] * 3 + ["zh"]) * 3
    nn, ww = _run2(m, monkeypatch, kc), _run2(m, monkeypatch, kc, "window")
    _gold(f"win_{F}", (on_idx(w), used_whisper(w), fires(w), P4.leads(w), nn.skipped, fires(nn), ww.skipped, fires(ww)))


FAM = {   # 外語來賓的其他形狀 (中文會議 6 片 zh 之後；F＝ms)
    "y4z": (["g_ms_yg"] * 4 + ["zh"]) * 3,            # 每串 4 片：第 4 片照比對
    "y3e": (["g_ms_yg"] * 3 + ["g_ms_en"]) * 4,       # 每串 3 片後 1 片標 en (判外語)
    "y3l": (["g_ms_yg"] * 3 + ["g_ms_yl"]) * 3,       # 每串 3 片後 1 片有拉丁 (不歸 0)
    "y2z": (["g_ms_yg"] * 2 + ["zh"]) * 5,            # 每串 2 片
}


@pytest.mark.parametrize("name", list(FAM))
def test_l1_other_shapes(m, monkeypatch, name):
    """外語模式成立的片 old／new／window (數字釘 GOLD)。"""
    kinds = ["zh"] * 6 + FAM[name]
    rs = [_run2(m, monkeypatch, kinds, v) for v in ("old", "new", "window")]
    assert all(p244_ok(r) for r in rs)
    _gold(f"fam_{name}", tuple((on_idx(r), len(r.skipped)) for r in rs))


# =====================================================================================================================
# 請看 2：上限值掃 1／2／3／4 (＋不限)
# =====================================================================================================================

CAPS = [1, 2, 3, 4, BIG]


def _zh_meeting(rnd, longest):
    """中文會議 20～60 片 zh；國語被標 yue 的連續片最長 longest 片 (一串剛好 longest，另外 0～2 串 1～longest 片，串之間至少 2 片 zh)；
    1/8 場夾 1 片標 en 的底噪 (PC：139 場裡 17 場各 1 片)。"""
    n = rnd.randint(20, 60)
    kinds = ["zh"] * n
    runs = [longest] + [rnd.randint(1, longest) for _ in range(rnd.randint(0, 2))] if longest else []
    pos = 6
    for L in runs:
        start = rnd.randint(pos, pos + 8)
        if start + L + 2 > n:
            break
        for j in range(L):
            kinds[start + j] = rnd.choice(["zy", "zy2"])
        pos = start + L + 2
    if rnd.random() < 1 / 8:
        kinds[rnd.randrange(6, n)] = "x_en"
    return kinds


def test_r2_cap_sweep_zh_meetings(m, monkeypatch):
    """中文會議：PC 的分布 (139 場最長 0 片 100 場、1 片 36 場、2 片 3 場) 和壓力組 (40 場最長 4～8 片)。
    每個上限：有觸發 (卸 LLM) 的場次、照比對的國語 yue 片數、叫 Whisper 的片數。數字釘 GOLD。"""
    rnd = random.Random(2461)
    groups = {"pc": [_zh_meeting(rnd, L) for L in [0] * 100 + [1] * 36 + [2] * 3],
              "stress": [_zh_meeting(rnd, rnd.randint(4, 8)) for _ in range(40)]}
    got = {}
    for g, sess in groups.items():
        for cap in CAPS:
            nf = nprobe = nw = 0
            for kinds in sess:
                r = _run2(m, monkeypatch, kinds, cap=cap)
                assert p244_ok(r)
                zy = [i for i, k in enumerate(kinds) if k in ("zy", "zy2")]
                nf += bool(r.fires)
                nprobe += len([i for i in zy if i not in r.skipped])
                nw += len(R._fields(r)["calls"])
            got[f"{g}_{'inf' if cap == BIG else cap}"] = (nf, nprobe, nw)
    _gold("r2_zh", got)


def test_r2_cap_sweep_guest(m, monkeypatch):
    """外語來賓：P245 同一批隨機 320 場 (SEED 2451，P5._guest_kinds)。每個上限和 6ad0b3a 比：整場不成立／晚成立 (場數、中位、最多片)。"""
    rnd = random.Random(2451)
    sess = [P5._guest_kinds(rnd)[2] for _ in range(320)]
    olds = [on_idx(_run2(m, monkeypatch, k, "old")) for k in sess]
    got = {}
    for cap in CAPS:
        never, later = 0, []
        for kinds, oo in zip(sess, olds):
            r = _run2(m, monkeypatch, kinds, cap=cap)
            nn = on_idx(r)
            if oo is not None and nn is None:
                never += 1
            elif oo is not None and nn > oo:
                later.append(nn - oo)
        got["inf" if cap == BIG else cap] = (never, len(later), sorted(later)[len(later) // 2] if later else 0, max(later or [0]))
    _gold("r2_guest", got)


# =====================================================================================================================
# 請看 3：字面判斷 (「谂啰唔」、全形拉丁)
# =====================================================================================================================

LIT = [   # (切片種類, 542764d 是不是國語樣, d0807d0 是不是國語樣)
    ("zm1", False, True), ("zm2", False, True), ("zfw1", False, True), ("zfw2", False, True),
    ("zfw3", False, True), ("zlo", False, True), ("jm", False, True), ("km", False, True), ("efw", False, True),
]


@pytest.mark.parametrize("kind,new,old", LIT, ids=[x[0] for x in LIT])
def test_r3_literal_table(m, monkeypatch, kind, new, old):
    """國語「唔」語氣詞 (中／日／韓漢字片)、全形字母 (中／英)：542764d 不當國語 (照比對)，d0807d0 當國語 (跳過)。"""
    t = R.X[kind][1]
    assert m.g.mandarin_like_yue(t) is new
    with monkeypatch.context() as mp:
        mp.setattr(m.g, "_ZH_YUE_EXTRA_CHARS", "谂")
        mp.setattr(m.g, "_FULLWIDTH_LATIN_RE", _NEVER)
        assert m.g.mandarin_like_yue(t) is old


@pytest.mark.parametrize("kind", [x[0] for x in LIT])
def test_r3_one_slice_fires(m, monkeypatch, kind):
    """中文會議 6 片 zh 夾 1 片 (標 yue) 再 3 片 zh：542764d 這片照比對、觸發卸 LLM (Whisper 寫國語／原語言判支援，稿不變)；
    d0807d0 跳過、不觸發。"""
    kinds = ["zh"] * 6 + [kind] + ["zh"] * 3
    n, d = _run2(m, monkeypatch, kinds), _run2(m, monkeypatch, kinds, lit0=True)
    assert d.skipped == [6] and d.fires == []
    assert n.skipped == [] and fires(n) == [6] and "foreign" not in votes(n) and on_idx(n) is None
    assert R._fields(n)["live"] == R._fields(d)["live"] and p244_ok(n)


def test_r3_random_um_meetings(m, monkeypatch):
    """60 場中文會議 (SEED 2464，30～60 片 zh)，每片 3% 機率是標 yue 的「唔」語氣詞片 (zm1／zm2)：542764d 和 lit0 的觸發場次、
    叫 Whisper 的片數 (數字釘 GOLD)。外語模式都不成立。"""
    rnd = random.Random(2464)
    got = [0, 0, 0, 0, 0]
    for _ in range(60):
        kinds = ["zh"] * 6 + [rnd.choice(["zm1", "zm2"]) if rnd.random() < 0.03 else "zh" for _ in range(rnd.randint(24, 54))]
        n, d = _run2(m, monkeypatch, kinds), _run2(m, monkeypatch, kinds, lit0=True)
        assert on_idx(n) is None and on_idx(d) is None and p244_ok(n)
        got[0] += any(k.startswith("zm") for k in kinds)
        got[1] += bool(n.fires)
        got[2] += bool(d.fires)
        got[3] += len(R._fields(n)["calls"])
        got[4] += len(R._fields(d)["calls"])
    _gold("r3_um", got)


# =====================================================================================================================
# 請看 4：PC 改的 P245 斷言補釘 (修正後的正確值)
# =====================================================================================================================

@pytest.mark.parametrize("F", ["en", "ms"])
@pytest.mark.parametrize("N", [4, 8, 12, 20])
def test_r4_chain_guest_wtext(m, monkeypatch, N, F):
    """P245 chain 拿掉的那行 (來賓 0 片有 wtext)：542764d 的正確值。zh×4 → 國語 yue×N → 來賓國語樣亂碼×6。
    跳過 [4,5,6]；國語 yue 第 4 片起照比對 (判支援)；來賓有 wtext 的片數和外語模式成立的片釘 GOLD。"""
    kinds = ["zh"] * 4 + ["zy"] * N + [f"g_{F}_yg"] * 6
    n = _run2(m, monkeypatch, kinds)
    assert n.skipped == [4, 5, 6] and p244_ok(n)
    gw = sum(1 for i in range(4 + N, 4 + N + 6) if n.outs[i].get("wtext"))
    _gold(f"r4_chain_{F}_{N}", (on_idx(n), gw, fires(n)))


@pytest.mark.parametrize("name", ["ja_kanji_yue", "ko_hanja_yue"])
def test_r4_jk_exact(m, monkeypatch, name):
    """P245 日韓 else 分支 (PC 改成「new 沒有 foreign 票」) 的精確值：跳過前 3 片、第 4 片 (片 9) 照比對並觸發；
    這片是這場第 1 個要比對的片 → 先記下 (DEFER_MAX)，錄音中沒有下一個要比對的片來補，票數和 Whisper 呼叫釘 GOLD。
    稿和外語模式和 6ad0b3a 相同。"""
    kinds = ["zh"] * 6 + {"ja_kanji_yue": ["g_ja_k"], "ko_hanja_yue": ["g_ko_h"]}[name] * 4
    o, n = _run2(m, monkeypatch, kinds, "old"), _run2(m, monkeypatch, kinds)
    assert n.skipped == [6, 7, 8] and fires(n) == [9] and "foreign" not in votes(n)
    assert R._fields(o)["live"] == R._fields(n)["live"] and on_idx(o) is on_idx(n) is None and p244_ok(n)
    _gold(f"r4_jk_{name}", (votes(o), votes(n), R._fields(o)["calls"], R._fields(n)["calls"], R._fields(n)["final"] == R._fields(o)["final"]))


# =====================================================================================================================
# 請看 5：隨機 320 場裡整場不成立的場次逐場分類
# =====================================================================================================================

def test_r5_never_sessions(m, monkeypatch):
    """SEED 2451 的 320 場 (同 P245 l1)：6ad0b3a 成立、542764d 整場不成立的場次逐場分類 (數字釘 GOLD)：
    來賓片數、來賓裡跳過幾片、來賓裡照比對的片數 (＝最多能有幾張外語票)、來賓中間有沒有非 yue 片讓計數歸 0。"""
    rnd = random.Random(2451)
    rows = []
    for _ in range(320):
        F, g0, kinds, g1 = P5._guest_kinds(rnd)
        o, n = _run2(m, monkeypatch, kinds, "old"), _run2(m, monkeypatch, kinds)
        if on_idx(o) is None or on_idx(n) is not None:
            continue
        guest = list(range(g0, g1))
        sk = [i for i in n.skipped if g0 <= i < g1]
        reset = any(R.X[kinds[i]][0] != "<|yue|>" for i in guest if sk and min(sk) < i < max(sk))
        rows.append((F, len(guest), len(sk), len(guest) - len(sk), reset, votes(n).count("foreign"), votes(n).count("ok"), on_idx(o)))
    _gold("r5", sorted(rows))


# =====================================================================================================================
# 請看 6：開關關掉＝6ad0b3a；⑦⑧⑨⑩／P244 不變量
# =====================================================================================================================

def test_r6_flag_off_equals_old_random(m, monkeypatch):
    """隨機 320 場 (SEED 2463，P5._mixed_kinds 加「唔」／全形片)：開關關掉和 6ad0b3a 逐欄＋時間相同；每 8 場另外比 ENABLED 關掉 new＝old。"""
    rnd = random.Random(2463)
    for k in range(320):
        kinds = P5._mixed_kinds(rnd)
        if rnd.random() < 0.3:
            kinds = kinds + [rnd.choice(list(X6))] + ["zh"] * 2
        delay = (0.0, 13.0, 60.0)[k % 3]
        o, f = _run2(m, monkeypatch, kinds, "old", delay=delay), _run2(m, monkeypatch, kinds, "off", delay=delay)
        assert f.skipped == []
        assert (R._fields(o), R._timing(o)) == (R._fields(f), R._timing(f))
        if k % 8 == 0:
            with monkeypatch.context() as mp:
                mp.setattr(m.g, "ENABLED", False)
                o2, n2 = _run2(m, mp, kinds, "old", delay=delay), _run2(m, mp, kinds, delay=delay)
            assert n2.skipped == [] and (R._fields(o2), R._timing(o2)) == (R._fields(n2), R._timing(n2))


def test_r6_env_off_fresh_module(monkeypatch):
    """PI5_LANG_GUARD_ZH_YUE_SKIP=0 另載一份模組：ZH_YUE_SKIP 是 False、ZH_YUE_SKIP_MAX_RUN 照樣 3，skip_mandarin_yue 一律 False。"""
    import importlib.util
    monkeypatch.setenv("PI5_LANG_GUARD_ZH_YUE_SKIP", "0")
    spec = importlib.util.spec_from_file_location("sv_lang_guard_p246_off", T.CD / "sv_lang_guard.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.ZH_YUE_SKIP is False and mod.ZH_YUE_SKIP_MAX_RUN == 3
    g = mod.ForeignLangGuard()
    for _ in range(5):
        g.should_probe("<|zh|>")
    assert g.should_probe("<|yue|>") is True and g.skip_mandarin_yue("<|yue|>", P5.ZY) is False


@pytest.mark.parametrize("delay", [0.0, 13.0, 60.0])
@pytest.mark.parametrize("lang", ["zh", "ja", "ko", "en"])
def test_x_fourth_slice_trigger_lead(m, monkeypatch, lang, delay):
    """國語 yue 連 5 片 (第 4 片起照比對、觸發卸 LLM)：觸發 1 次、每次叫 Whisper 都在觸發的下一片以後；提前量釘 GOLD。
    lang：中＝zy；日＝只有漢字的日文 (g_ja_k)；韓＝寫漢字的韓文 (g_ko_h)；英＝英文來賓國語樣亂碼 (g_en_yg「到德。」)。
    英的那片只有 2 個字 (< LAZY_NEED_MIN_CHARS)，第 1 個記下的片不觸發，第 2 個 (片 10，用掉 DEFER_MAX 名額) 才觸發 (P241／P242 的規則)。"""
    k = {"zh": "zy", "ja": "g_ja_k", "ko": "g_ko_h", "en": "g_en_yg"}[lang]
    kinds = ["zh"] * 6 + [k] * 5 + ["zh"] * 3
    n = _run2(m, monkeypatch, kinds, delay=delay)
    assert n.skipped == [6, 7, 8] and fires(n) == ([10] if lang == "en" else [9]) and p244_ok(n)
    _gold(f"x4_{lang}_{int(delay)}", (P4.leads(n), on_idx(n), used_whisper(n)))


def test_r4_gold_recompute_vs_pc(m, monkeypatch):
    """PC 重量的 GOLD 11 項 (l1、chain_{en,ms}_{4,8}、x_{ms,es,fr}_1_{10,16}) 用這個檔自己的迴圈和規則模型 (_model) 在 542764d 重算，
    逐項等於 PC 在 P245 檔裡釘的值 (P5.GOLD)。不經 PC 的外掛，也不呼叫 P245 檔的測試函式。"""
    # l1：SEED 2451 的 320 場
    rnd = random.Random(2451)
    skips, d_sl, d_s, never, earlier, same, old_on, new_on = [], [], [], 0, 0, 0, 0, 0
    per_f, never_pg = {F: [0, 0] for F in F4}, {}
    for _ in range(320):
        F, g0, kinds, g1 = P5._guest_kinds(rnd)
        pg = P5._guest_kinds.pg
        o, n = _run2(m, monkeypatch, kinds, "old"), _run2(m, monkeypatch, kinds)
        oo, nn = on_idx(o), on_idx(n)
        assert n.skipped == [i for i in _model(kinds) if nn is None or i < nn]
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
    # chain：zh×4 → 國語 yue×N → 來賓國語樣×6；(old, new, norewrite 外語模式片號, old／norewrite 來賓有 wtext 的片數)
    for F in ("en", "ms"):
        for N in (4, 8):
            kinds = ["zh"] * 4 + ["zy"] * N + [f"g_{F}_yg"] * 6
            o, n, nr = _run2(m, monkeypatch, kinds, "old"), _run2(m, monkeypatch, kinds), P5._run(m, monkeypatch, kinds, "norewrite")
            gw = [sum(1 for i in range(4 + N, 4 + N + 6) if r.outs[i].get("wtext")) for r in (o, nr)]
            assert (on_idx(o), on_idx(n), on_idx(nr), *gw) == P5.GOLD[f"chain_{F}_{N}"]
    # x：zh×6 → 標 ko 1 片 → 國語樣 yue×ng → 標 en 的外語×3
    for F in ("ms", "es", "fr"):
        for ng in (10, 16):
            kinds = ["zh"] * 6 + [f"h_ko_{F}"] + [f"g_{F}_yg"] * ng + [f"t_{F}"] * 3
            got = []
            for ver in ("old", "new"):
                r = _run2(m, monkeypatch, kinds, ver)
                got.append((fires(r), on_idx(r), sum(1 for i in range(6, 7) if r.outs[i].get("wtext")), min(P4.leads(r) or [None]),
                            r.guard._deferred_total))
            assert tuple(got) == P5.GOLD[f"x_{F}_1_{ng}"]
