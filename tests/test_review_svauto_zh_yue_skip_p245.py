# -*- coding: utf-8 -*-
"""P245 (agy@mac，2026-12-23)：審提案 ⑪「中文會議裡看起來是國語的 <|yue|> 片不比對」(0047＝d0807d0＝PC 3663af7，疊在疊合版 924e9dc 上)。只報不修。

審查對象：git diff 6ad0b3a d0807d0 (sv_lang_guard.py +35、voice_pipeline.py +3)。修正前＝6ad0b3a (＝924e9dc)。
報告：~/wrk_herdr_agy/mac_reports/P245-localnote-svauto-zh-yue-skip.md。
這個檔只在這個分支上跑：sv_lang_guard 沒有 mandarin_like_yue 或 ForeignLangGuard 沒有 skip_mandarin_yue 就整檔 skip。

做法：
- 沿用 P240 的 harness (tests/test_review_stack_7_8_9_10_p240.py 的 _run_timed：真的切片迴圈＋錄完收尾原始碼、假時鐘) 和 P244 的
  _LeadFakes (記每次叫 Whisper 時在處理第幾片)。只 import、不改。版本一律用 post (⑩：觸發後 delay 秒 Whisper 才載好)。
- 對照版本 (_run 的 ver)：
  - new＝d0807d0 (現行)。
  - old＝6ad0b3a：ForeignLangGuard.skip_mandarin_yue 換成 None (voice_pipeline 用 getattr，None＝走原本的路)。
    guard 其他的差別只有 should_probe 前兩行記最近語系 (不影響回傳值，test_s5_should_probe_return_unchanged_random)。
  - off＝開關關掉 (monkeypatch.setattr(sv_lang_guard, "ZH_YUE_SKIP", False))。
  - norewrite／bounded：skip_mandarin_yue 的原始碼換一行 (在 sv_lang_guard 命名空間的拷貝裡 exec，monkeypatch.setattr 換上，測完還原)。
- 跳過的片號：包一層 skip_mandarin_yue，回 True 時記 should_probe 已呼叫的次數 − 1 (should_probe 每片呼叫一次＝片號)。
- 外語模式成立的片號：guard._foreign_on_times 的時間對回片的開始時間。
- 中日韓英輸入：每一項都有。中＝中文會議 (國語被標 yue、零星標 en 的片)；日／韓＝日／韓文來賓 (只有漢字、被標 yue；或標 ja／ko)；
  英＝英文來賓 (被標 yue：有拉丁字母／國語樣亂碼兩種；或標 en)。外語來賓的對照：馬來 (ms)、西 (es)、法 (fr)。粵語會議另列。
- 隨機：random.Random(2451) 320 場 (中文會議中途來外語來賓)、random.Random(2452) 320 場 (中文會議零星外語誤判)、
  random.Random(2453) 320 場 (開關關掉＝6ad0b3a、ENABLED 關掉)。
- 會失敗的 (審查判定為問題的) 寫 strict xfail；不改 code_dispatcher/、hailo_whisper/、tools/e2e/，也不改 PC 的測試檔。
- 字元：檔案是 UTF-8。漢字、假名、諺文直接寫；這個檔沒有全形空白 (U+3000)、零寬字元 (U+200B 等)、半形片假名、Jamo、
  全形拉丁字母 (要用時以 \\u 跳脫寫在字串裡，並在旁邊註明)。
- 測試執行時不呼叫 git，不讀真的 live_asr.json、紀要、逐字稿；人名用「王經理」這類假名。
未在 Windows／Pi 驗證；未用真實資料驗證 (只用自己造的切片文字、合成音訊；PC 的 .228 已存切片表沒有重現)。
"""
import ast
import inspect
import random
import statistics
import textwrap

import pytest

import test_review_sv_early_p228 as T

_HAS = "def mandarin_like_yue(" in T.GUARD_SRC and "def skip_mandarin_yue(" in T.GUARD_SRC
if not _HAS:
    pytest.skip("這檔只審提案 ⑪ (sv_lang_guard 有 mandarin_like_yue＋skip_mandarin_yue) 的分支", allow_module_level=True)

import test_review_stack_7_8_9_10_p240 as R  # noqa: E402
import test_review_stack_zerolead_p244 as P4  # noqa: E402
from test_review_sv_early_p228 import m  # noqa: E402,F401  (module fixture)

NEU = T.NEU
VP_SRC = (T.CD / "voice_pipeline.py").read_text(encoding="utf-8")
REFINE_SRC = (T.CD / "refine_transcript.py").read_text(encoding="utf-8")
L4 = ["zh", "ja", "ko", "en"]
F4 = ["en", "ms", "es", "fr"]   # 外語來賓：英文＋對照的馬來／西／法

ZY = "已经加装8只警示灯，并在9月10日前完成全员复训。"          # 國語被標 yue (PC 題目裡的句子)
ZY_W = "已經加裝8隻警示燈，並在9月10日前完成全員複訓。"
YUE_C = "我哋今日開會講吓培訓嘅安排。"                          # 粵語口語 (有粵語專用字)
YUE_W = "今日會議討論培訓安排，請各位準時出席。"                 # 粵語書面語 (沒有口語字；字面和國語一樣)
W_TEXT = {"en": "We will discuss the training schedule for the sales team.", "ms": R.MS_W, "es": R.ES_W, "fr": R.FR_W}
YL = {"en": "我们 schedule 的 team", "ms": "恩切 Wang 阿Khan", "es": "OK 那个 semana", "fr": "nous 阿龙 formation"}   # 有拉丁字母
YG = {"en": "到德。", "ms": "沙央马他。", "es": "因为四门。", "fr": "怒啊龙。"}                                   # 國語樣亂碼
X5 = {
    "zy": ("<|yue|>", ZY, ZY_W, NEU),
    "zy2": ("<|yue|>", "预算表请王经理在6月26日前送到财务部。", "預算表請王經理在6月26日前送到財務部。", NEU),
    "yue_c": ("<|yue|>", YUE_C, "我們今天開會講一下培訓的安排。", NEU),
    "yue_w": ("<|yue|>", YUE_W, "今天會議討論培訓安排，請各位準時出席。", NEU),
    # 外語來賓 F：標 yue 有拉丁字母 (yl)、標 yue 國語樣亂碼 (yg)、標 en (en；英文來賓 SenseVoice 寫對 → 判支援)
    **{f"g_{F}_yl": ("<|yue|>", YL[F], W_TEXT[F], NEU) for F in F4},
    **{f"g_{F}_yg": ("<|yue|>", YG[F], W_TEXT[F], NEU) for F in F4},
    **{f"g_{F}_en": ("<|en|>", W_TEXT["en"] if F == "en" else T.EN_JUNK, W_TEXT[F], NEU) for F in F4},
    # 日文來賓：只有漢字被標 yue (Whisper 寫日文 → 判支援)、有假名被標 yue、標 ja
    "g_ja_k": ("<|yue|>", "会議開始。", "会議を始めます。", NEU),
    "g_ja_kana": ("<|yue|>", "それでは会議", "それでは会議を始めます。", NEU),
    "g_ja_ja": T.KINDS["ja"],
    # 韓文來賓：寫成漢字被標 yue (Whisper 寫韓文 → 判支援)、標 ko
    "g_ko_h": ("<|yue|>", "會議開始。", "회의를 시작하겠습니다.", NEU),
    "g_ko_ko": T.KINDS["ko"],
    # 中文會議裡的零星外語誤判：標 en 的底噪，Whisper 幻覺出英文句子 (和 SenseVoice 沒有共同單字 → 判外語)
    "x_en": ("<|en|>", "The.", "Thank you for watching the video.", NEU),
}


@pytest.fixture(autouse=True)
def _kinds5(monkeypatch):
    for k, v in X5.items():
        monkeypatch.setitem(R.X, k, v)


# ---- 對照版本 ----

_REWRITE = 'self._recent_langs[-1] = "<|zh|>"'
SKIP_VARIANTS = {   # 原始碼 (textwrap.dedent 之後，方法本身縮排 0、內文 4 格) 裡換一段
    "norewrite": [(_REWRITE, "pass")],
    # 候選修正：連續標 yue 的片最多跳過 3 片 (PC 的測試是連 3 片)；第 4 片起這一串都照比對，直到出現不是 yue 的片
    "bounded": [("    self.zh_yue_skipped += 1\n",
                 "    if getattr(self, '_skip_run', 0) >= 3:\n"
                 "        return False\n"
                 "    self._skip_run = getattr(self, '_skip_run', 0) + 1\n"
                 "    self.zh_yue_skipped += 1\n")],
}
SP_VARIANTS = {"bounded": [("    self._recent_langs.append(sv_lang)\n",
                            "    self._recent_langs.append(sv_lang)\n"
                            "    if sv_lang != '<|yue|>':\n"
                            "        self._skip_run = 0\n")]}


def _patch_method(m, mp, meth, pairs, tag):
    src = textwrap.dedent(inspect.getsource(getattr(m.g.ForeignLangGuard, meth)))
    for a, b in pairs:
        assert src.count(a) == 1, a
        src = src.replace(a, b)
    ns = dict(vars(m.g))
    exec(compile(src, f"<{meth}-{tag}>", "exec"), ns)
    mp.setattr(m.g.ForeignLangGuard, meth, ns[meth])


def _apply(m, mp, ver):
    g = m.g
    if ver == "old":
        mp.setattr(g.ForeignLangGuard, "skip_mandarin_yue", None)
        return
    if ver == "off":
        mp.setattr(g, "ZH_YUE_SKIP", False)
    if ver in SKIP_VARIANTS:
        _patch_method(m, mp, "skip_mandarin_yue", SKIP_VARIANTS[ver], ver)
    if ver in SP_VARIANTS:
        _patch_method(m, mp, "should_probe", SP_VARIANTS[ver], ver)
    orig = g.ForeignLangGuard.skip_mandarin_yue

    def rec(self, sv_lang, sv_text):
        r = orig(self, sv_lang, sv_text)
        if r:
            self.__dict__.setdefault("skipped_at", []).append(len(self.probe_calls) - 1)
        return r
    mp.setattr(g.ForeignLangGuard, "skip_mandarin_yue", rec)


def _run(m, monkeypatch, kinds, ver="new", delay=13.0, **kw):
    """一場 (R._run_timed，post＝⑩ 觸發後 delay 秒 Whisper 才載好)；ver 見檔頭。換掉的東西這場跑完就還原。"""
    with monkeypatch.context() as mp:
        mp.setattr(R, "_TimedFakes", P4._LeadFakes)
        _apply(m, mp, ver)
        r = R._run_timed(m, mp, kinds, "post", float(delay), **kw)
    r.skipped = list(r.guard.__dict__.get("skipped_at", []))
    return r


def on_idx(r):
    """外語模式第一次成立在第幾片 (觸發片叫 Whisper 之前的時間對回片號)；沒成立＝None。"""
    on = r.guard._foreign_on_times
    if not on:
        return None
    return max(i for i, s in enumerate(r.start) if s <= on[0] + 1e-9)


def on_t(r):
    on = r.guard._foreign_on_times
    return round(on[0], 1) if on else None


def used_whisper(r):
    return [i for i, o in enumerate(r.outs) if o.get("use") == "whisper"]


def summary(r):
    return {"skipped": r.skipped, "on": on_idx(r), "fires": [i for i, _ in r.fires], "calls": r.n_live,
            "use_w": used_whisper(r), "fm_end": r.fm_end}


def model_skips(kinds, rewrite=True, smin=4, nslice=5, maxrun=3, win=8, wmax=3):
    """⑪ 的規則照 docstring 自己算一次 (不經產品程式)：這片之前 nslice 片至少 smin 片標 zh、這片標 yue、文字國語樣 → 跳過，
    跳過的片改記成 zh。只用在外語模式沒成立、沒有 tail_only 的序列。
    PC 12-23 收 P245 低1 的候選修正：連續標 yue 的片最多跳 maxrun 片，遇到不是 yue 的片才重新計數 (maxrun=None＝不限，d0807d0)。
    PC 12-23 收 P246 低1：再加「最近 win 片 (含這片) 已跳過 wmax 片就照比對」(wmax=None＝不限)。"""
    recent, out, run = [], [], 0
    for i, k in enumerate(kinds):
        lang, text = R.X[k][0], R.X[k][1]
        ctx = sum(1 for x in recent[-nslice:] if x == "<|zh|>") >= smin
        recent.append(lang)
        if lang != "<|yue|>":
            run = 0
        if (lang == "<|yue|>" and ctx and _mandarin_like_model(text) and (maxrun is None or run < maxrun)
                and (wmax is None or sum(1 for j in out if i - j < win) < wmax)):
            out.append(i)
            run += 1
            if rewrite:
                recent[-1] = "<|zh|>"
    return out


def _mandarin_like_model(t):
    import re
    if re.search(r"[A-Za-z\u00c0-\u024f\u1e00-\u1eff\uff21-\uff3a\uff41-\uff5a]", t) or re.search("[\u3040-\u30ff\u31f0-\u31ff\uff66-\uff9f\uac00-\ud7af"
                                                                           "\u1100-\u11ff\u3130-\u318f]", t):
        return False
    if not re.search("[㐀-鿿]", t):
        return False
    return not any(c in "嘅咗喺佢哋嘢冇啲嚟嗰咩睇畀啱搵攞諗㗎囉喎嘞噉咁谂啰唔揾㖞乜啫嘥" for c in t)   # PC 12-23 收提醒3 補「啰」「唔」、P246 提醒2 補「揾㖞乜啫嘥」


def _pct(xs):
    xs = sorted(x for x in xs if x is not None)
    if not xs:
        return None
    return {"n": len(xs), "med": statistics.median(xs), "max": xs[-1]}



GOLD = {   # 量到的數字 (第一次跑印出、人工看過後釘住；PC 12-23 收 P245 低1 候選修正與提醒3 後重量 l1、chain_*_4／8、x_*_1_10／16)
    'l1': {'guest_skip_sessions': 121, 'guest_skips': {'n': 121, 'med': 2, 'max': 3}, 'per_f': {'en': [43, 83], 'ms': [22, 86], 'es': [26, 76], 'fr': [30, 75]}, 'old_on': 271, 'new_on': 256, 'never': 17, 'never_pg': {0.2: 1, 0.5: 6, 1.0: 10}, 'same': 162, 'earlier': 13, 'later': {'n': 79, 'med': 2, 'max': 5}, 'later_s': {'n': 79, 'med': 12.0, 'max': 30.0}},
    'mix_en': (8, 54.4, 10, 66.4, [6, 8]),
    'mix_ms': (8, 54.4, 11, 72.4, [6, 8, 9]),
    'mix_es': (8, 54.4, 11, 72.4, [6, 7, 9]),
    'mix_fr': (8, 54.4, 10, 66.4, [7, 8]),
    'l2_votes': (['ok', 'ok', 'ok', 'ok'], [], 4, 0),
    'chain_en_4': (12, 10, 10, 6, 6),
    'chain_en_8': (None, 16, 16, 3, 6),
    'chain_en_12': (None, None, 21, 3, 5),
    'chain_en_20': (None, None, 29, 3, 5),
    'chain_ms_4': (12, 10, 10, 6, 6),
    'chain_ms_8': (None, 16, 16, 3, 6),
    'chain_ms_12': (None, None, 21, 3, 5),
    'chain_ms_20': (None, None, 29, 3, 5),
    'l4': {'r0.05_q0.03': [45, 5, 5, 5, 5, 4, 5, 0], 'r0.05_q0.08': [37, 15, 17, 21, 24, 23, 29, 2], 'r0.05_q0.15': [29, 24, 26, 57, 64, 55, 61, 2], 'r0.15_q0.03': [34, 0, 3, 0, 3, 1, 3, 3], 'r0.15_q0.08': [31, 10, 12, 14, 17, 12, 16, 3], 'r0.15_q0.15': [42, 30, 36, 54, 82, 50, 66, 9], 'r0.3_q0.03': [31, 0, 0, 0, 0, 0, 1, 0], 'r0.3_q0.08': [38, 5, 12, 7, 17, 3, 17, 8], 'r0.3_q0.15': [33, 13, 21, 22, 46, 17, 41, 11]},
    's6_new_differs': 97,
    'x_ms_1_0': (([6], 8, 1, 2, 2), ([6], 8, 1, 2, 2)),
    'x_es_1_0': (([6], 8, 1, 2, 2), ([6], 8, 1, 2, 2)),
    'x_fr_1_0': (([6], 8, 1, 2, 2), ([6], 8, 1, 2, 2)),
    'x_ms_4_0': (([6], 10, 4, 4, 4), ([6], 10, 4, 4, 4)),
    'x_es_4_0': (([6], 10, 4, 4, 4), ([6], 10, 4, 4, 4)),
    'x_fr_4_0': (([6], 10, 4, 4, 4), ([6], 10, 4, 4, 4)),
    'x_ms_1_2': (([6], 8, 1, 2, 2), ([6], 10, 1, 4, 2)),
    'x_es_1_2': (([6], 8, 1, 2, 2), ([6], 10, 1, 4, 2)),
    'x_fr_1_2': (([6], 8, 1, 2, 2), ([6], 10, 1, 4, 2)),
    'x_ms_4_2': (([6], 10, 4, 4, 4), ([6], 10, 4, 4, 4)),
    'x_es_4_2': (([6], 10, 4, 4, 4), ([6], 10, 4, 4, 4)),
    'x_fr_4_2': (([6], 10, 4, 4, 4), ([6], 10, 4, 4, 4)),
    'x_ms_1_10': (([6], 8, 1, 2, 2), ([6], 11, 1, 5, 2)),
    'x_es_1_10': (([6], 8, 1, 2, 2), ([6], 11, 1, 5, 2)),
    'x_fr_1_10': (([6], 8, 1, 2, 2), ([6], 11, 1, 5, 2)),
    'x_ms_4_10': (([6], 10, 4, 4, 4), ([6], 10, 4, 4, 4)),
    'x_es_4_10': (([6], 10, 4, 4, 4), ([6], 10, 4, 4, 4)),
    'x_fr_4_10': (([6], 10, 4, 4, 4), ([6], 10, 4, 4, 4)),
    'x_ms_1_16': (([6], 8, 1, 2, 2), ([6], 11, 1, 5, 2)),
    'x_es_1_16': (([6], 8, 1, 2, 2), ([6], 11, 1, 5, 2)),
    'x_fr_1_16': (([6], 8, 1, 2, 2), ([6], 11, 1, 5, 2)),
    'x_ms_4_16': (([6], 10, 4, 4, 4), ([6], 10, 4, 4, 4)),
    'x_es_4_16': (([6], 10, 4, 4, 4), ([6], 10, 4, 4, 4)),
    'x_fr_4_16': (([6], 10, 4, 4, 4), ([6], 10, 4, 4, 4)),
    'x_move': ([6], [11], 13, 13, 5, 4),
}


def _gold(name, got):
    """量測的數字釘住 (報告裡的表就是這些數字)。"""
    assert got == GOLD[name], (name, got)


def _guest_kinds(rnd):
    """中文會議 (開頭 4～10 片 zh，夾 0～2 片國語被標 yue) → 外語來賓 2～12 片 → 0～4 片 zh。
    來賓每片：標 en 的比例 pe、標 yue 時國語樣亂碼的比例 pg (其餘有拉丁字母) 每場掃；1/5 場來賓開頭先有 1～2 片標 ko (韓文亂碼)。"""
    F = rnd.choice(F4)
    head = ["zh"] * rnd.randint(4, 10)
    for _ in range(rnd.randint(0, 2)):
        head[rnd.randrange(len(head))] = rnd.choice(["zy", "zy2"])
    pe = rnd.choice([0.0, 0.2, 0.5])
    pg = rnd.choice([0.2, 0.5, 1.0])
    guest = []
    if F != "en" and rnd.random() < 0.2:
        guest += [f"h_ko_{F}"] * rnd.randint(1, 2)
    for _ in range(rnd.randint(2, 12)):
        if rnd.random() < pe:
            guest.append(f"g_{F}_en")
        else:
            guest.append(f"g_{F}_yg" if rnd.random() < pg else f"g_{F}_yl")
    _guest_kinds.pg = pg
    return F, len(head), head + guest + ["zh"] * rnd.randint(0, 4), len(head) + len(guest)


# =====================================================================================================================
# 請看 1：中文會議中途來外語來賓 — 來賓的片被跳過幾片、外語模式晚幾片／幾秒
# =====================================================================================================================

def test_l1_random_guest_old_vs_new(m, monkeypatch):
    """隨機 320 場 (SEED 2451)，6ad0b3a (old) 和 d0807d0 (new) 並列。
    不變量：new 跳過的片＝照 docstring 自己算的 (model_skips；外語模式成立後的片不算)；跳過的片都是標 yue、沒有拉丁字母；
    P244 的不變量 (觸發最多 1 次、錄音中每次叫 Whisper 都在觸發的下一片以後) 在 new 照樣成立。數字 (分布) 釘在 GOLD。"""
    rnd = random.Random(2451)
    skips, d_slices, d_sec, never, earlier, same = [], [], [], 0, 0, 0
    old_on_n = new_on_n = 0
    per_f = {F: [0, 0] for F in F4}   # 來賓片被跳過的場次／場次
    never_pg = {}
    for _ in range(320):
        F, g0, kinds, g1 = _guest_kinds(rnd)
        o, n = _run(m, monkeypatch, kinds, "old"), _run(m, monkeypatch, kinds, "new")
        assert o.skipped == []
        assert len(n.guard.probe_calls) == len(kinds)   # 每片只呼叫一次 should_probe (錄完收尾、補比對都不再呼叫)
        ms = model_skips(kinds)
        on = on_idx(n)
        assert n.skipped == [i for i in ms if on is None or i < on]
        for i in n.skipped:
            assert R.X[kinds[i]][0] == "<|yue|>" and kinds[i] in ("zy", "zy2") or kinds[i].endswith("_yg")
        for r in (o, n):
            assert len(r.fires) <= 1
            assert all(x is not None and x >= 1 for x in P4.leads(r))
        gs = [i for i in n.skipped if g0 <= i < g1]
        skips.append(len(gs))
        per_f[F][1] += 1
        per_f[F][0] += bool(gs)
        oo, nn = on_idx(o), on_idx(n)
        old_on_n += oo is not None
        new_on_n += nn is not None
        if oo is not None and nn is None:
            never += 1
            never_pg[_guest_kinds.pg] = never_pg.get(_guest_kinds.pg, 0) + 1
        elif oo is not None and nn is not None:
            if nn == oo:
                same += 1
            elif nn < oo:
                earlier += 1
            else:
                d_slices.append(nn - oo)
                d_sec.append(round(on_t(n) - on_t(o), 1))
    _gold("l1", {"guest_skip_sessions": sum(1 for x in skips if x), "guest_skips": _pct([x for x in skips if x]),
                 "per_f": per_f, "old_on": old_on_n, "new_on": new_on_n, "never": never, "never_pg": dict(sorted(never_pg.items())), "same": same, "earlier": earlier,
                 "later": _pct(d_slices), "later_s": _pct(d_sec)})


@pytest.mark.parametrize("F", F4)
def test_l1_guest_all_mandarin_like_yue_never_detected(m, monkeypatch, F):
    """最短例子 (請看 1、3)：中文會議 6 片 zh 之後，外語來賓 8 片都被標 yue、寫成國語樣亂碼 (沒有拉丁字母)。
    6ad0b3a：來賓第 3 片外語模式成立、6 片換成 Whisper 的字。d0807d0：8 片全跳過 (跳過的片改記成 zh，中文情境一直成立)，
    整場不比對、外語模式不成立、亂碼留著。PC 12-23 收候選修正 (連續最多跳 3 片) 後：只跳來賓前 3 片、第 11 片成立 (＝bounded)。"""
    kinds = ["zh"] * 6 + [f"g_{F}_yg"] * 8
    o, n = _run(m, monkeypatch, kinds, "old"), _run(m, monkeypatch, kinds, "new")
    assert on_idx(o) == 8 and used_whisper(o) == list(range(8, 14))
    assert n.skipped == [6, 7, 8] and on_idx(n) == 11


@pytest.mark.parametrize("F", F4)
def test_l1_guest_all_mandarin_like_yue_detected_eventually(m, monkeypatch, F):
    # 原 strict xfail「P245 低1」；PC 12-23 收候選修正 (連續標 yue 最多跳 3 片，ZH_YUE_SKIP_MAX_RUN) 後翻正 → 拿掉 xfail
    """同上的序列：來賓 8 片之內外語模式要成立 (晚幾片可以，PC 補充 5 說的「晚幾片成立」)。
    候選修正 (bounded：連續標 yue 的片最多跳過 3 片，之後這一串照比對) 下來賓第 6 片成立 (test_l1_bounded_candidate_flips)。"""
    n = _run(m, monkeypatch, ["zh"] * 6 + [f"g_{F}_yg"] * 8, "new")
    assert on_idx(n) is not None


@pytest.mark.parametrize("F", F4)
def test_l1_bounded_candidate_flips(m, monkeypatch, F):
    """候選修正 bounded 的效果 (只在測試裡換)：上面的序列外語模式在第 11 片 (來賓第 6 片) 成立，比 6ad0b3a 晚 3 片；
    PC 的「中文會議連 3 片國語被標 yue」照樣全跳過、不觸發。代價：連 4 片以上國語被標 yue 時第 4 片起照比對 (.228 有幾場要 PC 算)。"""
    b = _run(m, monkeypatch, ["zh"] * 6 + [f"g_{F}_yg"] * 8, "bounded")
    assert on_idx(b) == 11 and b.skipped == [6, 7, 8]
    b2 = _run(m, monkeypatch, ["zh"] * 10 + ["zy"] * 3 + ["zh"] * 5, "bounded")
    assert b2.skipped == [10, 11, 12] and b2.fires == [] and b2.n_live == 0
    b3 = _run(m, monkeypatch, ["zh"] * 10 + ["zy"] * 5 + ["zh"] * 5, "bounded")
    assert b3.skipped == [10, 11, 12] and [i for i, _ in b3.fires] == [13]


GUEST_MIX = {   # 中英／中馬／中西／中法混合 (來賓有標 en、有拉丁字母的 yue、國語樣的 yue 交錯)
    "en": ["zh"] * 6 + ["g_en_yg", "g_en_yl", "g_en_yg", "g_en_yl", "g_en_yg", "g_en_yl"],
    "ms": ["zh"] * 6 + ["g_ms_yg", "g_ms_en", "g_ms_yg", "g_ms_yg", "g_ms_en", "g_ms_yl"],
    "es": ["zh"] * 6 + ["g_es_yg", "g_es_yg", "g_es_yl", "g_es_yg", "g_es_yl", "g_es_yg"],
    "fr": ["zh"] * 6 + ["g_fr_en", "g_fr_yg", "g_fr_yg", "g_fr_en", "g_fr_yg", "g_fr_yl"],
}


@pytest.mark.parametrize("F", F4)
def test_l1_guest_mixed_delay(m, monkeypatch, F):
    """中英／中馬／中西／中法混合：國語樣的 yue 片在中文情境還成立時被跳過；標 en 或有拉丁字母的片照比對，兩片之後中文情境斷掉。
    外語模式成立的片號、秒數 old／new 釘在 GOLD。"""
    kinds = GUEST_MIX[F]
    o, n = _run(m, monkeypatch, kinds, "old"), _run(m, monkeypatch, kinds, "new")
    assert n.skipped == model_skips(kinds)
    _gold(f"mix_{F}", (on_idx(o), on_t(o), on_idx(n), on_t(n), n.skipped))


JK = {   # 日／韓文來賓 (中文會議 6 片 zh 之後 4 片)
    "ja_kanji_yue": (["g_ja_k"] * 4, [6, 7, 8]),     # 只有漢字被標 yue → 被當國語跳過 (Whisper 本來就寫日文、判支援)；PC 12-23 連續最多跳 3 片
    "ja_kana_yue": (["g_ja_kana"] * 4, []),             # 有假名 → 不跳過
    "ja_label": (["g_ja_ja"] * 4, []),                  # 標 ja → early defer 那條路，⑪ 不管
    "ko_hanja_yue": (["g_ko_h"] * 4, [6, 7, 8]),     # 韓文寫成漢字被標 yue → 跳過 (Whisper 寫韓文、判支援)；PC 12-23 連續最多跳 3 片
    "ko_label": (["g_ko_ko"] * 4, []),
}


@pytest.mark.parametrize("name", list(JK))
def test_l1_japanese_korean_guest(m, monkeypatch, name):
    """日／韓文來賓：只有漢字的片被標 yue 會被當成國語跳過；這些片在 6ad0b3a 比對也是判支援 (不投外語票)，
    所以外語模式、即時稿和 6ad0b3a 相同，差別只有少了支援票、少叫 Whisper。標 ja／ko 的片走 early defer (wants_early_defer)，⑪ 不碰。"""
    guest, want = JK[name]
    kinds = ["zh"] * 6 + guest
    o, n = _run(m, monkeypatch, kinds, "old"), _run(m, monkeypatch, kinds, "new")
    assert n.skipped == want
    assert on_idx(o) is None and on_idx(n) is None and o.live_segs == n.live_segs and o.segs == n.segs
    if not want:
        assert R._fields(o) == R._fields(n) and o.fires == n.fires
    else:
        # PC 12-23 收候選修正後第 4 片照比對 (記下、觸發)，Whisper 寫日／韓文判支援，不投外語票
        assert all(v == "ok" for v in R._fields(o)["votes"]) and "foreign" not in R._fields(n)["votes"]


# =====================================================================================================================
# 請看 2：粵語會議、中粵混合
# =====================================================================================================================

def test_l2_cantonese_meeting_no_skip(m, monkeypatch):
    """粵語會議 (大多標 yue，口語／書面語交錯)：中文情境不成立，一片都不跳；和 6ad0b3a 逐欄相同。
    粵語會議裡來外語來賓 (國語樣亂碼) 也照比對、外語模式和 6ad0b3a 同一片成立。"""
    yue = ["yue_c", "yue_w", "yue_c", "yue_c", "yue_w", "yue_w", "yue_c", "yue_w"] * 2
    for kinds in (yue, yue + ["g_ms_yg"] * 6, ["zh"] * 2 + yue + ["g_es_yg"] * 6):
        o, n = _run(m, monkeypatch, kinds, "old"), _run(m, monkeypatch, kinds, "new")
        assert n.skipped == [] and R._fields(o) == R._fields(n) and on_idx(o) == on_idx(n)


def test_l2_mandarin_meeting_with_cantonese(m, monkeypatch):
    """國語為主夾粵語：書面語 (沒有口語字) 的 yue 片在中文情境成立時跳過；口語片照比對判支援。
    即時稿、錄完的稿、外語模式都和 6ad0b3a 相同。觸發從第 5 片 (書面語) 移到第 13 片 (口語)；new 觸發後沒有下一個要比對的片，
    口語片留在記下的片裡沒補比對 (票 0 張、Whisper 0 次＝P244 提醒3 的白卸)，old 4 張支援票、Whisper 4 次。"""
    kinds = ["zh"] * 5 + ["yue_w"] + ["zh"] * 3 + ["yue_w", "yue_w"] + ["zh"] * 2 + ["yue_c"] + ["zh"] * 4
    o, n = _run(m, monkeypatch, kinds, "old"), _run(m, monkeypatch, kinds, "new")
    assert n.skipped == [5, 9, 10]
    assert o.live_segs == n.live_segs and o.segs == n.segs and on_idx(o) is None and on_idx(n) is None
    assert [i for i, _ in o.fires] == [5] and [i for i, _ in n.fires] == [13]
    _gold("l2_votes", (R._fields(o)["votes"], R._fields(n)["votes"], o.n_live, n.n_live))


# =====================================================================================================================
# 請看 3：跳過的片改記成 zh 的連鎖
# =====================================================================================================================

@pytest.mark.parametrize("N", [4, 8, 12, 20])
@pytest.mark.parametrize("F", ["en", "ms"])
def test_l3_chain_after_n_mandarin_yue(m, monkeypatch, N, F):
    """中文會議 4 片 zh → N 片國語被標 yue → 外語來賓 6 片國語樣亂碼 (標 yue)。
    new：N 片和來賓 6 片全跳過 (N 多長都一樣)；拿掉「改記成 zh」(norewrite) 時只跳前 2 片、來賓全部照比對。
    6ad0b3a 的 N 張支援票稀釋：N＝4 時外語模式在第 12 片 (來賓第 4 片) 成立，N≥8 不成立 (來賓 3 片有 Whisper 文字)。
    new 不論 N 都不成立、來賓 0 片有 Whisper 文字；norewrite 每個 N 都成立 (片號見 GOLD)。"""
    kinds = ["zh"] * 4 + ["zy"] * N + [f"g_{F}_yg"] * 6
    n = _run(m, monkeypatch, kinds, "new")
    nr = _run(m, monkeypatch, kinds, "norewrite")
    o = _run(m, monkeypatch, kinds, "old")
    assert n.skipped == [4, 5, 6]   # PC 12-23 收候選修正：連續最多跳 3 片 (原本 N 片＋來賓 6 片全跳)
    assert nr.skipped == [4, 5]
    _gold(f"chain_{F}_{N}", (on_idx(o), on_idx(n), on_idx(nr),
                             sum(1 for i in range(4 + N, 4 + N + 6) if o.outs[i].get("wtext")),
                             sum(1 for i in range(4 + N, 4 + N + 6) if nr.outs[i].get("wtext"))))


# =====================================================================================================================
# 請看 4：少了支援票 — 中文會議零星外語誤判
# =====================================================================================================================

def test_l4_sporadic_misjudge_random(m, monkeypatch):
    """隨機 320 場 (SEED 2452)：中文會議 20～50 片，每片國語被標 yue 的比例 r、標 en 的底噪被 Whisper 幻覺成英文 (判外語) 的比例 q 每場掃。
    外語模式在 old／new 成立的場次、第一次成立的片號、即時稿換成 Whisper 幻覺的片數、高精度稿 (refine) 換的片數釘在 GOLD。"""
    rnd = random.Random(2452)
    res = {}
    for _ in range(320):
        r_zy = rnd.choice([0.05, 0.15, 0.3])
        q = rnd.choice([0.03, 0.08, 0.15])
        kinds = []
        for _ in range(rnd.randint(20, 50)):
            x = rnd.random()
            kinds.append("zy" if x < r_zy else "x_en" if x < r_zy + q else "zh")
        o, n = _run(m, monkeypatch, kinds, "old"), _run(m, monkeypatch, kinds, "new")
        key = f"r{r_zy}_q{q}"
        d = res.setdefault(key, [0, 0, 0, 0, 0, 0, 0, 0])
        d[0] += 1
        d[1] += on_idx(o) is not None
        d[2] += on_idx(n) is not None
        d[3] += len(used_whisper(o))
        d[4] += len(used_whisper(n))
        d[5] += len(o.refine or [])
        d[6] += len(n.refine or [])
        d[7] += (on_idx(n) is not None and (on_idx(o) is None or on_idx(n) < on_idx(o)))
    _gold("l4", dict(sorted(res.items())))


# =====================================================================================================================
# 請看 5：呼叫路徑、should_probe 每片記語系、先算再 append
# =====================================================================================================================

def _calls_in(src, name):
    tree = ast.parse(src)
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == name:
            out.append(node.lineno)
        if isinstance(node, ast.Constant) and node.value == name:
            out.append(node.lineno)
    return sorted(out)


def test_s5_call_sites_static():
    """code_dispatcher/ 裡呼叫 should_probe 的只有 voice_pipeline (即時切片，每片 1 次) 和 refine_transcript (高精度稿，自己 new 的 guard)；
    skip_mandarin_yue 只有 voice_pipeline 用 getattr 取，緊接在 should_probe 之後、而且 probe_now 為 True 才呼叫。"""
    hits = {}
    for f in sorted(T.CD.glob("*.py")):
        src = f.read_text(encoding="utf-8")
        for name in ("should_probe", "skip_mandarin_yue"):
            ls = _calls_in(src, name)
            if f.name == "sv_lang_guard.py":
                continue
            if ls:
                hits.setdefault(name, {})[f.name] = len(ls)
    assert hits == {"should_probe": {"voice_pipeline.py": 1, "refine_transcript.py": 1},
                    "skip_mandarin_yue": {"voice_pipeline.py": 1}}
    i_sp = VP_SRC.index("lang_guard.should_probe(res.get(")
    i_get = VP_SRC.index('getattr(lang_guard, "skip_mandarin_yue", None)')
    i_if = VP_SRC.index("if probe_now and zh_yue_skip is not None and zh_yue_skip(")
    assert i_sp < i_get < i_if and VP_SRC.count("zh_yue_skip(") == 1
    fn = REFINE_SRC[REFINE_SRC.index("guard = ForeignLangGuard(clock="):]
    assert "skip_mandarin_yue" not in REFINE_SRC and fn.index("guard.should_probe(best_lang)") > 0


def test_s5_context_computed_before_append(m):
    """_zh_context 看「這片之前」的 5 片：4 片 zh＋1 片 en 之後的國語樣 yue 片 → 跳過 (先算再 append)。
    如果改成 append 之後才算，最舊的 zh 被擠掉、窗內只剩 3 片 zh → 不跳 (突變 C03 會被這條殺掉)。"""
    g = m.g
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    for lang in ["<|zh|>"] * 4 + ["<|en|>"]:
        guard.should_probe(lang)
    assert guard.should_probe("<|yue|>") is True and guard._zh_context is True
    assert guard.skip_mandarin_yue("<|yue|>", ZY) is True and list(guard._recent_langs)[-1] == "<|zh|>"
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    for lang in ["<|zh|>"] * 3 + ["<|en|>", "<|zh|>"]:
        guard.should_probe(lang)
    guard.should_probe("<|yue|>")
    assert guard.skip_mandarin_yue("<|yue|>", ZY) is True
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    for lang in ["<|zh|>"] * 3 + ["<|en|>", "<|en|>"]:
        guard.should_probe(lang)
    guard.should_probe("<|yue|>")
    assert guard.skip_mandarin_yue("<|yue|>", ZY) is False


def _sp_old(m, mp):
    """6ad0b3a 的 should_probe：拿掉前兩行 (記最近語系)。"""
    _patch_method(m, mp, "should_probe", [
        ('    self._zh_context = sum(1 for x in self._recent_langs if x == "<|zh|>") >= ZH_CONTEXT_MIN\n', ""),
        ("    self._recent_langs.append(sv_lang)\n", "")], "old")


def test_s5_should_probe_return_unchanged_random(m, monkeypatch):
    """should_probe 的回傳值和 6ad0b3a 的寫法逐片相同：隨機 300 串語系 (SEED 2454)，含 ENABLED 關掉、外語模式成立後、tail_only。"""
    g = m.g
    rnd = random.Random(2454)
    langs = ["<|zh|>", "<|yue|>", "<|en|>", "<|ja|>", "<|ko|>", ""]
    for k in range(300):
        seq = [rnd.choice(langs) for _ in range(rnd.randint(5, 40))]
        votes = [rnd.choice(["ok", "foreign", None]) for _ in seq]
        tail_at = rnd.randrange(len(seq) + 5)
        enabled = k % 5 != 0
        outs = []
        for ver in ("new", "old"):
            with monkeypatch.context() as mp:
                mp.setattr(g, "ENABLED", enabled)
                if ver == "old":
                    _sp_old(m, mp)
                guard = g.ForeignLangGuard(clock=lambda: 0.0)
                out = []
                for i, (lang, v) in enumerate(zip(seq, votes)):
                    guard.tail_only = i >= tail_at
                    out.append(guard.should_probe(lang))
                    guard._memory.add(v)
                outs.append(out)
        assert outs[0] == outs[1]


def test_s5_refine_uses_own_guard_and_loses_wtext(m):
    """高精度稿 (refine_transcript) 自己 new 一個 ForeignLangGuard，不呼叫 skip_mandarin_yue；但它的輸入是即時切片的 wtext，
    即時稿跳過的片沒有 wtext → 高精度稿那片也不比對、不投票 (請看 4 的 refine 欄就是這個效果)。"""
    assert REFINE_SRC.count("ForeignLangGuard(clock=") == 1
    assert 'wtext = (w.get("wtext") or "").strip()' in REFINE_SRC and "if wtext and guard.should_probe(best_lang):" in REFINE_SRC


# =====================================================================================================================
# 請看 6：開關關掉、ENABLED 關掉＝6ad0b3a
# =====================================================================================================================

def _mixed_kinds(rnd):
    t = rnd.random()
    if t < 0.4:
        return _guest_kinds(rnd)[2]
    if t < 0.6:
        return [rnd.choice(["yue_c", "yue_w", "zy", "zh"]) for _ in range(rnd.randint(6, 20))]
    if t < 0.8:
        return [rnd.choice(["zh", "zh", "zh", "zy", "x_en", "yue_w", "g_ja_k", "g_ko_h"]) for _ in range(rnd.randint(10, 30))]
    F = rnd.choice(["ms", "es", "fr"])
    return ["zh"] * rnd.randint(4, 8) + [f"h_ko_{F}"] * rnd.randint(1, 7) + [f"g_{F}_yg"] * rnd.randint(0, 4) + [f"t_{F}"] * 3


def test_s6_flag_off_equals_old_random(m, monkeypatch):
    """隨機 320 場 (SEED 2453；中文會議夾來賓、粵語、零星誤判、日韓來賓、開頭標 ko 的外語)：開關關掉 (off) 和 6ad0b3a (old)
    逐欄 (票、Whisper 呼叫、即時稿、錄完的稿、名額外、高精度稿) 和時間 (觸發、外語模式成立、等待) 都相同；ENABLED 關掉時 new 和 old 也相同。"""
    rnd = random.Random(2453)
    n_diff_new = 0
    for k in range(320):
        kinds = _mixed_kinds(rnd)
        delay = DELAYS5[k % 3]
        o, f = _run(m, monkeypatch, kinds, "old", delay), _run(m, monkeypatch, kinds, "off", delay)
        assert f.skipped == []
        assert (R._fields(o), R._timing(o)) == (R._fields(f), R._timing(f))
        n = _run(m, monkeypatch, kinds, "new", delay)
        n_diff_new += R._fields(o) != R._fields(n)
        if k % 8 == 0:
            with monkeypatch.context() as mp:
                mp.setattr(m.g, "ENABLED", False)
                o2, n2 = _run(m, mp, kinds, "old", delay), _run(m, mp, kinds, "new", delay)
            assert (R._fields(o2), R._timing(o2)) == (R._fields(n2), R._timing(n2)) and n2.skipped == []
    _gold("s6_new_differs", n_diff_new)


DELAYS5 = (0.0, 13.0, 60.0)


@pytest.mark.parametrize("val,want", [("0", False), ("false", False), ("off", False), ("no", False), (" OFF ", False),
                                      ("FALSE", False), ("1", True), ("", True), ("yes", True), ("2", True)],
                         ids=["0", "false", "off", "no", "OFF_sp", "FALSE", "1", "empty", "yes", "2"])
def test_s6_env_parse(monkeypatch, val, want):
    """PI5_LANG_GUARD_ZH_YUE_SKIP 是載入時讀的常數：另載一份模組 (不放進 sys.modules) 看 ZH_YUE_SKIP。"""
    import importlib.util
    monkeypatch.setenv("PI5_LANG_GUARD_ZH_YUE_SKIP", val)
    spec = importlib.util.spec_from_file_location("sv_lang_guard_p245_env", str(T.CD / "sv_lang_guard.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.ZH_YUE_SKIP is want


# =====================================================================================================================
# ⑦⑧⑨⑩ 和 P244 修正的交互
# =====================================================================================================================

@pytest.mark.parametrize("F", ["ms", "es", "fr"])
@pytest.mark.parametrize("nko", [1, 4])
@pytest.mark.parametrize("ng", [0, 2, 10, 16])
def test_x_early_defer_then_skipped_guest(m, monkeypatch, F, nko, ng):
    """中文會議 6 片 zh → 外語開頭 nko 片標 ko (early defer；4 片時第 3、4 片是多記的) → ng 片國語樣亂碼 (標 yue) → 3 片標 en 的外語。
    - nko＝4：標 ko 的片也進最近語系，2 片之後中文情境就斷了 → ⑪ 一片都不跳，old／new 逐欄相同。
    - nko＝1：中文情境還成立 → ng 片全跳 (改記成 zh 連鎖)；跳過的片不記片、不 defer、不觸發 (_deferred_total 只算 ko 片和標 en 的片)，
      觸發和第一個要比對的片移到標 en 的片；記下的 ko 片等到那時才補比對。
    old／new 的 (觸發片號、外語模式片號、有 Whisper 文字的 ko 片數、P244 最小提前量、_deferred_total) 釘在 GOLD；P244 的不變量兩版都成立。"""
    kinds = ["zh"] * 6 + [f"h_ko_{F}"] * nko + [f"g_{F}_yg"] * ng + [f"t_{F}"] * 3
    got, runs = [], {}
    for ver in ("old", "new"):
        r = runs[ver] = _run(m, monkeypatch, kinds, ver)
        assert len(r.fires) == 1 and all(x >= 1 for x in P4.leads(r))
        got.append(([i for i, _ in r.fires], on_idx(r), sum(1 for i in range(6, 6 + nko) if r.outs[i].get("wtext")),
                    min(P4.leads(r) or [None]), r.guard._deferred_total))
    if nko == 4:
        assert runs["new"].skipped == [] and R._fields(runs["old"]) == R._fields(runs["new"])
    else:
        assert runs["new"].skipped == list(range(7, 7 + min(ng, 3)))   # PC 12-23 收候選修正：連續最多跳 3 片
    _gold(f"x_{F}_{nko}_{ng}", tuple(got))


def test_x_trigger_moves_when_mandarin_yue_skipped(m, monkeypatch):
    """原本由國語樣 yue 片觸發 (卸 LLM) 的中文會議：new 不觸發；後面接外語來賓時觸發移到來賓第一個要比對的片，P244 的提前量照樣 ≥ 1。"""
    kinds = ["zh"] * 6 + ["zy"] + ["zh"] * 4 + ["g_ms_en", "g_ms_yl", "g_ms_en", "g_ms_en"]
    o, n = _run(m, monkeypatch, kinds, "old"), _run(m, monkeypatch, kinds, "new")
    assert [i for i, _ in o.fires] == [6] and n.skipped == [6]
    assert len(n.fires) == 1 and all(x >= 1 for x in P4.leads(n))
    _gold("x_move", ([i for i, _ in o.fires], [i for i, _ in n.fires], on_idx(o), on_idx(n), o.n_live, n.n_live))


# =====================================================================================================================
# 字面判斷 (mandarin_like_yue) 的邊界
# =====================================================================================================================

ML = [   # (文字, 期望, 說明)
    ("会議開始。", True, "日文只有漢字 (沒有假名) → 當國語"),
    ("會議開始。", True, "韓文寫成漢字 → 當國語"),
    ("好啰，我们开始。", False, "簡體「啰」(PC 12-23 收提醒3 補進 _ZH_YUE_EXTRA_CHARS；原本 True)"),
    ("好囉，我們開始。", False, "繁體「囉」在 YUE_ONLY_CHARS"),
    ("佢话唔得。", False, "佢"),
    ("我谂一下先。", False, "只有簡體「谂」(PC 的「我谂你啱」另有「啱」，拿掉「谂」那條抓不到；突變 L04)"),
    ("唔该你。", False, "「唔」(PC 12-23 收提醒3 補進 _ZH_YUE_EXTRA_CHARS；原本 True)"),
    ("今日我哋傾下。", False, "哋"),
    ("预算3×4。", False, "乘號 × 在 _LATIN_RE 的 À-ɏ 範圍 (P238 R7 記過)"),
    ("\uff2f\uff2b我们开始。", False, "全形拉丁 (PC 12-23 收提醒3 加 _FULLWIDTH_LATIN_RE；原本 True)"),
    ("䶮䶮。", True, "擴充 A 的漢字 (U+4DAE) 在 \\u3400-\\u9fff 裡，算漢字"),
    ("𠮷野家。", False, "擴充 B 的漢字 (U+20BB7) 不在 \\u3400-\\u9fff；這串只有它和「野家」→ 有漢字 → True? 見下"),
]


@pytest.mark.parametrize("i", range(len(ML)), ids=[f"m{i}" for i in range(len(ML))])
def test_m_mandarin_like_edges(m, i):
    """mandarin_like_yue 的邊界 (照現況記，不判定是問題；報告列成提醒)。"""
    text, want, _ = ML[i]
    if text.startswith("𠮷"):
        assert m.g.mandarin_like_yue(text) is True   # 「野家」是 㐀-鿿 裡的漢字
        assert m.g.mandarin_like_yue("𠮷") is False
        return
    assert m.g.mandarin_like_yue(text) is want
