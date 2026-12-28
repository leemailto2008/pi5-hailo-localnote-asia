"""Mac P252 (agy@mac)：審候選 ⑫ sv-nospeech-garble：SenseVoice 標 <|nospeech|> 卻寫假名／諺文亂碼的片，當成 ja／ko 先記下／留音訊。
審查對象 git diff e4d8805 5eb0794＝0082 (15d8eae，v1) ＋0083 (5eb0794，v2：假名／諺文要佔去掉標點後字數一半以上，
NOSPEECH_GARBLE_MIN_RATIO＝0.5)。斷言以 v2 為準；v1 的副作用用 NOSPEECH_GARBLE_MIN_RATIO＝V1_RATIO (極小正數＝「有 1 個假名／諺文就換」) 模擬，
和 v1 只差「假名／諺文在原文上數還是去掉標點後數」(「\u30fb」這類在假名區段的標點，v1 算、v2 不算)。

切片迴圈借 P240 的 _run_timed (真的 voice_pipeline.speech_to_text_live＋ForeignLangGuard＋meeting_minutes 的切片區塊與錄完收尾，
含 backfill_overflow、insert_foreign_gaps、存檔、錄完補換；假時鐘、不 sleep；on_first_need 的觸發記在 run.fires)。
只 import、不改別人的測試檔。sv_lang_guard 沒有 guard_lang 時整檔 skip。

- 請看 1：guard_lang 的條件表 (v2)；比例門檻邊界；v1 漢字／拉丁字母為主只夾 1 個假名也換 (zh 會議會觸發 on_first_need)，v2 不換。
- 請看 2：先記下存原標記 (defer)、名額外存換過的標記 (keep)；改成都存換過的標記、或全部呼叫都換 (.228 v65 的寫法) → 結果逐項相同。
- 請看 3：名額被 nospeech 亂碼片佔掉的最壞序列；zh 會議中途一片標 en 時記下的 nospeech 片會叫 Whisper (同真 ja 片)。
- 請看 4：開關 (另載一份模組讀環境變數)；開關關掉＝guard_lang 原樣回傳 (隨機序列逐項相同)。
- 請看 5：nospeech 亂碼片＝同文字 ja／ko 片 (比 PC 多比：每次 Whisper 叫的是哪幾片、on_first_need、名額外補比對結果、票)。
隨機序列用 random.Random(SEED)。測試字串的假名／諺文／半形片假名／Jamo／全形拉丁一律用 \\u 跳脫。
"""
import importlib.util
import random
import sys

import pytest

import test_review_sv_early_p228 as T

if "def guard_lang(" not in T.GUARD_SRC:
    pytest.skip("這檔只審候選 ⑫ (sv_lang_guard.guard_lang)", allow_module_level=True)

import test_review_stack_7_8_9_10_p240 as R  # noqa: E402
from test_review_sv_early_p228 import m  # noqa: E402,F401  (module fixture)

NEU, UNK = T.NEU, T.UNK
NS = "<|nospeech|>"
SEED, N_RANDOM = 2521, 120
V1_RATIO = 1e-9   # 模擬 0082 v1：garble < 1e-9 × 字數 ⇔ garble == 0

JA_GARBLE = "\u30cd\u30e2\u30ba\u30d0\u30ea\u3092\u30c6."              # v64 那片 (片假名＋\u3092)
KO_GARBLE = "\ub098\ube44\ub974\uc190\ub610\uc758 \ub9ac\ub354."         # 諺文亂碼
JA_REAL = "\u305d\u308c\u3067\u306f今週\u306e議題\u3092始\u3081\u307e\u3059。"   # 真日文
ZH_ONE_KANA = "中文中文\u306e"                           # 漢字 4＋\u306e
EN_ONE_KANA = "hello\u306e"                                              # 拉丁 5＋\u306e
KANA5 = "\u30cd\u30e2\u30ba\u30d0\u30ea"                                 # 片假名 5 字
ES_W, MS_W, EN_W = R.ES_W, R.MS_W, "We will discuss the training schedule for the sales team."

Y = {
    "ns_es": (NS, JA_GARBLE, ES_W, UNK),        # v64：西文被標 nospeech、寫假名亂碼
    "nsk_ms": (NS, KO_GARBLE, MS_W, UNK),       # 馬來文被標 nospeech、寫諺文亂碼
    "ns_short": (NS, "\u30cd.", ES_W, UNK),     # 底噪長度 (照舊略過)
    "ns_kanji": (NS, "嗯那個就是", ES_W, UNK),   # 沒有假名／諺文 (照舊)
    "ns_zh1": (NS, ZH_ONE_KANA, None, UNK),     # 中文會議：漢字為主夾 1 個假名 (Whisper 寫中文)
    "ns_en1": (NS, EN_ONE_KANA, EN_W, UNK),     # 英文會議：拉丁字母為主夾 1 個假名 (Whisper 寫英文 → 判外語)
    "ns_ja": (NS, JA_REAL, JA_REAL, UNK),       # 日文會議裡真日文被標 nospeech
    "ns_noise": (NS, KANA5, "", UNK),           # 底噪：SenseVoice 寫 5 個假名、Whisper 寫空字串 (判看不出來)
    "ns_short_w": (NS, JA_GARBLE, "Tenemos varios", UNK),   # Whisper 只寫 2 個拉丁詞 (⑨ short_latin_garbage)
}


TWIN_LANG = {"ns_es": "<|ja|>", "nsk_ms": "<|ko|>", "ns_ja": "<|ja|>",
             "ns_noise": "<|ja|>", "ns_short_w": "<|ja|>"}   # v2 應換成的標記；ns_short／ns_kanji／ns_zh1／ns_en1 不換 (寫死，不用 guard_lang 算)


def _twin_kind(m, k):
    """nospeech 片換成同文字、標 TWIN_LANG 的標記 (ja／ko) 的片；不換的就是自己。"""
    if k not in TWIN_LANG:
        return k
    lang, text, w, emo = T.KINDS[k]
    g = TWIN_LANG[k]
    assert m.g.guard_lang(lang, text) == g, k
    tk = "tw_" + k
    T.KINDS[tk] = (g, text, w, emo)
    return tk


@pytest.fixture
def kinds(monkeypatch):
    R._kinds(monkeypatch)
    for k, v in Y.items():
        monkeypatch.setitem(T.KINDS, k, v)
    for k in list(Y):
        monkeypatch.setitem(T.KINDS, "tw_" + k, Y[k])   # 先登記 (之後 _twin_kind 改內容；monkeypatch 結束時刪掉)


def _run(m, monkeypatch, seq, on=True, delay=13.0, ratio=None, **kw):
    monkeypatch.setattr(m.g, "NOSPEECH_AS_JAKO", on)
    monkeypatch.setattr(m.g, "NOSPEECH_GARBLE_MIN_RATIO", 0.5 if ratio is None else ratio, raising=False)   # v1 沒有這個常數 (不讀)
    run = R._run_timed(m, monkeypatch, seq, "post", delay, **kw)
    return run


def _full(run):
    """比對用的全部欄位：P240 的 _fields (票、每次 Whisper 叫的片號、即時稿、錄完逐字稿、名額外留／補、存檔 wtext／use、
    高精度稿選片、錄完外語模式)＋on_first_need 觸發 (片號)＋每片 sv_out 的 wtext／use／probe_deferred／overflow_kept。"""
    d = R._fields(run)
    d["fires"] = [i for i, _t in run.fires]
    d["outs"] = [(o.get("wtext"), o.get("use"), bool(o.get("probe_deferred")), bool(o.get("overflow_kept"))) for o in run.outs]
    return d


# =====================================================================================================================
# 請看 1：guard_lang 的條件
# =====================================================================================================================

@pytest.mark.parametrize("text,want", [
    (ZH_ONE_KANA, NS),                                        # 漢字為主只夾 1 個假名：1/5 不到一半 (v1 換 ja)
    (EN_ONE_KANA, NS),                                        # 拉丁字母為主只夾 1 個假名：1/6 (v1 換 ja)
    ("\uff21\uff22\uff23\u306e", NS),                         # 全形拉丁 3＋\u306e：1/4 (v1 換 ja)
    (KANA5, "<|ja|>"),                                        # 全片假名
    ("\ub098\ube44\ub974\uc190", "<|ko|>"),                   # 全諺文
    ("\u30cd\u30e2\ub098\ube44", "<|ja|>"),                   # 假名 2、諺文 2 平手 → ja (2×2 ≥ 4)
    ("\u30cd\ub098\ube44\ub974", "<|ko|>"),                   # 假名 1、諺文 3
    ("\uff76\uff77\uff78\uff79", "<|ja|>"),                   # 半形片假名
    ("\u1100\u1161\u1102\u1161", "<|ko|>"),                   # 諺文 Jamo
    ("\u3131\u314f\u3134\u314f", "<|ko|>"),                   # 諺文相容字母
    ("\u30fb\u30fb\u30fb\u30fb", NS),                         # 只有「\u30fb」：是標點 (\W)，去掉後 0 字
    ("\u30fc\u30fc\u30fc\u30fc", "<|ja|>"),                   # 只有「\u30fc」：是字 (Lm)，4 字都是假名 → ja
    ("123\u306e", NS),                                        # 數字 3＋\u306e＝4 字、1/4 (v1 換 ja)
    ("12\u30cd\u30e2", "<|ja|>"),                            # 剛好一半 2/4 → 換 (garble < 0.5×4 不成立)
    ("abc\u30cd\u30e2", NS),                                 # 2/5 不到一半
    ("ab\u30cd\u30e2\u30ba", "<|ja|>"),                      # 3/5
    ("\u30cd\u30fb\u30fb\ub098\ube44\ub974", "<|ko|>"),     # 「\u30fb」去掉後 4 字：假名 1、諺文 3 → ko (v1 在原文上數：假名 3＝\u30cd＋2 個\u30fb、共 6 → ja)
    ("\u30cd\u30fb\u30fb\u30fb\u4e2d\u4e2d", NS),            # 去標點後 \u30cd\u4e2d\u4e2d 3 字 (底噪長度)
    ("\u30cd\u30e2\u4e2d\u4e2d\u30fb\u30fb", "<|ja|>"),       # 去標點後 2/4 剛好一半 (v1 原文上 4 個也換)
    ("\u30cd\u4e2d\u4e2d\u4e2d\u30fb\u30fb", NS),             # 去標點後 1/4 不換 (「\u30fb」不算；在原文上數會是 3 個、變成換)
    ("12\u306e", NS),                                         # 數字 2＋\u306e＝3 字 (底噪長度)
    ("\u30cd\u30e2\u30ba.", NS),                              # 去掉標點正好 3 字
    ("\u30cd\u30e2\u30ba\u30d0.", "<|ja|>"),                  # 正好 4 字
    ("\u30cd \u30e2\u3000\u30ba\u200b", NS),                  # 空白／全形空白／零寬都去掉後 3 字
    ("嗯那個就是", NS),                   # 沒有假名／諺文
    ("", NS),
])
def test_guard_lang_table(m, text, want):
    assert m.g.guard_lang(NS, text) == want


def test_ratio_boundary_exhaustive(m):
    """v2 門檻：去掉標點後 n 字 (4～12)、其中 k 個假名 → 換 ⇔ 2k ≥ n (整數比，沒有浮點邊界問題：0.5×n 是精確值)。"""
    assert m.g.NOSPEECH_GARBLE_MIN_RATIO == 0.5
    for n in range(4, 13):
        for k in range(0, n + 1):
            t = "\u30cd" * k + "\u4e2d" * (n - k)
            assert (m.g.guard_lang(NS, t) == "<|ja|>") == (2 * k >= n), (n, k)
            t2 = "\ub098" * k + "a" * (n - k)
            assert m.g.guard_lang(NS, t2) == ("<|ko|>" if 2 * k >= n else NS), (n, k)


@pytest.mark.parametrize("lang", ["<|en|>", "<|zh|>", "<|yue|>", "<|ja|>", "<|ko|>", "", "<|EMO_UNKNOWN|>"])
def test_guard_lang_other_labels_untouched(m, lang):
    assert m.g.guard_lang(lang, JA_GARBLE) == lang and m.g.guard_lang(lang, KO_GARBLE) == lang


def test_guard_lang_threshold_matches_noise_length(m):
    """guard_lang 的 4 字＝sv_is_noise 的「≤ 3 字」再加 1：標 nospeech 的片，guard_lang 換標記的一定不是底噪 (兩邊都去掉 [\\W_])。"""
    from refine_transcript import SV_NOISE_MAX_CHARS, sv_is_noise
    assert m.g.SHORT_LATIN_MIN_SV_CHARS == SV_NOISE_MAX_CHARS + 1
    rnd = random.Random(SEED)
    alphabet = ["\u30cd", "\u306e", "\ub098", "\uff76", "\u1100", "中", "a", "1", ".", " ", "\u30fb", "。", "\u30fc", "_"]
    for _ in range(400):
        t = "".join(rnd.choice(alphabet) for _ in range(rnd.randint(0, 7)))
        if m.g.guard_lang(NS, t) != NS:
            assert not sv_is_noise(t, NS, UNK), repr(t)


# =====================================================================================================================
# 請看 2：存下的標記 (defer 存原標記、keep 存換過的) 與「全部呼叫都換」(.228 v65 部署的寫法)
# =====================================================================================================================

def _rand_seq(rnd, pool):
    return [rnd.choice(pool) for _ in range(rnd.randint(4, 14))]


POOL = ["zh", "en_ok", "ja_ok", "ko_ok", "h_ko_es", "h_ja_fr", "h_ko_ms", "t_es", "t_ms", "short", "zh_en", "zh_ko",
        "ns_es", "nsk_ms", "ns_short", "ns_kanji", "ns_zh1", "ns_en1", "ns_ja", "ns_noise", "ns_short_w"]


def test_label_verdict_functions_same_for_nospeech_and_ja_ko(m):
    """存下的標記只流進 whisper_verdict (只分 en) 和 short_latin_garbage (自己先 guard_lang)：nospeech 與換過的 ja／ko 結果相同。"""
    texts = [JA_GARBLE, KO_GARBLE, JA_REAL, ZH_ONE_KANA, EN_ONE_KANA, KANA5, "\u30cd.", "嗯那個就是"]
    ws = [ES_W, MS_W, EN_W, JA_REAL, "", "Tenemos varios", "Thank you.", T.ZH, "Baikla, Sabagerumusana."]
    for t in texts:
        g = m.g.guard_lang(NS, t)
        for w in ws:
            assert m.g.whisper_verdict(NS, t, w) == m.g.whisper_verdict(g, t, w), (t, w)
            assert m.g.short_latin_garbage(NS, t, w) == m.g.short_latin_garbage(g, t, w), (t, w)
            assert m.g.replace_ok(NS, t, w) == m.g.replace_ok(g, t, w), (t, w)


@pytest.mark.parametrize("variant", ["defer_stores_guard", "all_calls_swapped"])
def test_stored_label_and_v65_variant_equivalent(m, monkeypatch, kinds, variant):
    """defer 也存 guard_lang 換過的標記／voice_pipeline 交給 guard 的每個呼叫都換 (should_probe、skip_mandarin_yue、defer、
    drop_extra_early、decide；＝.228 v65 改動縮小前的寫法) → 隨機序列每一項 (_full) 都和 0082 相同。"""
    rnd = random.Random(SEED + 1)
    seqs = [_rand_seq(rnd, POOL) for _ in range(N_RANDOM // 2)] + [["h_ko_es"] * 6 + ["ns_es", "t_es", "t_es", "t_es"]]
    base_out = [_full(_run(m, monkeypatch, s)) for s in seqs]
    G = m.g.ForeignLangGuard
    gl = m.g.guard_lang
    orig = {n: getattr(G, n) for n in ("should_probe", "skip_mandarin_yue", "defer", "drop_extra_early", "decide")}
    monkeypatch.setattr(G, "defer", lambda self, a, lang, text, *x, **k: orig["defer"](self, a, gl(lang, text), text, *x, **k))
    if variant == "all_calls_swapped":
        monkeypatch.setattr(G, "skip_mandarin_yue", lambda self, lang, text: orig["skip_mandarin_yue"](self, gl(lang, text), text))
        monkeypatch.setattr(G, "drop_extra_early", lambda self, lang, text, w: orig["drop_extra_early"](self, gl(lang, text), text, w))
        monkeypatch.setattr(G, "decide", lambda self, lang, text, w, at=None: orig["decide"](self, gl(lang, text), text, w, at))
        # should_probe 只收標記：記下假 SenseVoice 這片的文字 (每片 should_probe 只在 sv 之後呼叫一次)，收到時換成 guard_lang 的結果
        real_sv, cur = T._Fakes.sv, {}

        def sv_wrap(self, audio, language=None):
            r = real_sv(self, audio, language)
            cur["text"] = r["raw_text"]
            return r
        monkeypatch.setattr(T._Fakes, "sv", sv_wrap)
        monkeypatch.setattr(G, "should_probe", lambda self, lang: orig["should_probe"](self, gl(lang, cur.get("text", ""))))
    for s, want in zip(seqs, base_out):
        assert _full(_run(m, monkeypatch, s)) == want, s


def test_voice_pipeline_uses_guard_lang_only_for_early_and_keep():
    """0082 的寫法：guard_lang 只在 early(g_lang)、keep(…, g_lang, …) 兩處用；其他呼叫照舊傳 res.get("lang", "")。"""
    src = R.VP_SRC if hasattr(R, "VP_SRC") else (T.CD / "voice_pipeline.py").read_text(encoding="utf-8")
    # Mac P253 低1 (0086)：import 搬進 if lang_guard is not None，多一行先設原標記 → g_lang 出現 5 次 (原本 3 次)
    assert src.count("guard_lang(") == 1 and src.count("g_lang") == 5
    assert "early(g_lang)" in src and "keep(audio_np, g_lang, res.get(\"raw_text\", \"\"), sv_out)" in src
    assert "defer(audio_np, res.get(\"lang\", \"\"), res.get(\"raw_text\", \"\"), sv_out, early=True)" in src
    assert "lang_guard.should_probe(res.get(\"lang\", \"\"))" in src
    assert "sv_is_noise(text, res.get(\"lang\", \"\"), res.get(\"emotion\", \"\"))" in src


# =====================================================================================================================
# 請看 3：副作用
# =====================================================================================================================

def test_worst_case_noise_garble_takes_early_slots(m, monkeypatch, kinds):
    """最壞序列 (提醒)：外語會議開頭 2 片是 nospeech＋假名的底噪 (Whisper 寫空字串、判看不出來)，佔掉前 DEFER_MAX 個記片名額；
    之後 4 片標 ko 的馬來文亂碼變成「多記的」，補比對的片沒有判外語 (extra_backfill_allowed 不成立) → 不補、亂碼留在逐字稿。
    開關關掉 (＝e4d8805)：這 4 片是前 2＋多記 2，全部補比對、錄完換成馬來文。"""
    seq = ["ns_noise", "ns_noise", "h_ko_ms", "h_ko_ms", "h_ko_ms", "h_ko_ms", "t_ms", "t_ms", "t_ms"]
    on, off = _run(m, monkeypatch, seq, on=True), _run(m, monkeypatch, seq, on=False)
    head = [2, 3, 4, 5]
    assert all(i in off.fakes.whisper_calls for i in head)
    # 12-24 候選 ⑮：不補的多記片只留音訊、錄完是外語會議才補比對 → 開關開也換成馬來文 (原本開著的這 4 片不叫 Whisper、亂碼留著)
    assert all(i in on.fakes.whisper_calls for i in head)
    assert sum(R.MS_W in s for s in off.segs) == sum(R.MS_W in s for s in on.segs)
    assert sum(Q_KO in s for s in on.segs) == 0 and sum(Q_KO in s for s in off.segs) == 0


Q_KO = R.Q.KO_MS_JUNK


def test_zh_meeting_kanji_one_kana_first_need_v1_vs_v2(m, monkeypatch, kinds):
    """中文會議裡標 nospeech、漢字為主只夾 1 個假名的片 (「\u4e2d\u6587\u4e2d\u6587\u306e」，≥4 字)：
    v1 會先記下 → need_triggers_npu (只看字數) 成立 → 觸發 on_first_need (停預先整理、卸 LLM、載 Whisper)，之後沒有要比對的片、不叫 Whisper。
    v2 (1/5 不到一半) 不換標記 → 不記、不觸發＝開關關掉。"""
    seq = ["zh", "zh", "ns_zh1", "zh", "zh", "zh"]
    v1 = _run(m, monkeypatch, seq, ratio=V1_RATIO)
    v2, off = _run(m, monkeypatch, seq), _run(m, monkeypatch, seq, on=False)
    assert [i for i, _ in v1.fires] == [2] and v1.outs[2].get("probe_deferred")
    assert _full(v2) == _full(off) and v2.fires == [] and not v2.outs[2].get("probe_deferred")
    assert v1.fakes.whisper_calls == v2.fakes.whisper_calls == []
    assert v1.segs == v2.segs == off.segs


def test_zh_meeting_later_en_slice_backfills_nospeech(m, monkeypatch, kinds):
    """「中文會議記下的片不會叫 Whisper」的例外：中途一片標 en (zh_en) 觸發比對時，記下的 nospeech 片 (前 DEFER_MAX 個) 一起補比對
    (判支援不投票；v1 的 ns_zh1、v2 也照換的 ns_noise)。zh_en 是 2 字 (不觸發 on_first_need)，前 DEFER_MAX 片照記：開關關掉＝第 3 片 zh_en (片 8) 才叫 Whisper、3 次；
    ⑫ 的 nospeech 片佔了 1 個名額 → 第 2 片 zh_en (片 6) 就叫、整場 4 次，on_first_need 從片 6 提早到片 2。逐字稿不變。"""
    seq = ["zh", "zh", "ns_zh1", "zh", "zh_en", "zh", "zh_en", "zh", "zh_en", "zh"]
    on, off = _run(m, monkeypatch, seq, ratio=V1_RATIO), _run(m, monkeypatch, seq, on=False)
    assert on.fakes.whisper_calls == [6, 2, 4, 8] and off.fakes.whisper_calls == [8, 4, 6]
    assert [i for i, _ in on.fires] == [2] and [i for i, _ in off.fires] == [6]
    assert on.segs == off.segs and on.refine == off.refine
    assert _full(_run(m, monkeypatch, seq)) == _full(off)          # v2：這片不換＝開關關掉
    seq2 = ["zh", "zh", "ns_noise", "zh", "zh_en", "zh", "zh_en", "zh", "zh_en", "zh"]   # v2 照換的片 (5/5 假名) 同樣的例外
    on2, off2 = _run(m, monkeypatch, seq2), _run(m, monkeypatch, seq2, on=False)
    assert on2.fakes.whisper_calls == [6, 2, 4, 8] and off2.fakes.whisper_calls == [8, 4, 6]
    assert [i for i, _ in on2.fires] == [2] and [i for i, _ in off2.fires] == [6]


def test_english_meeting_latin_one_kana_backfilled(m, monkeypatch, kinds):
    """英文會議裡標 nospeech、拉丁字母為主夾 1 個假名的片：v2 不換＝開關關掉；v1 先記下、第一個 en 片觸發時補比對 (Whisper 寫英文 → 判外語，
    投一票外語)。開關關掉這片不比對。英文會議 4 片 en_ok 判支援，外語模式兩邊都不成立、逐字稿相同。"""
    seq = ["ns_en1", "en_ok", "en_ok", "en_ok", "en_ok"]
    assert _full(_run(m, monkeypatch, seq)) == _full(_run(m, monkeypatch, seq, on=False))   # v2：1/6 不換
    on, off = _run(m, monkeypatch, seq, ratio=V1_RATIO), _run(m, monkeypatch, seq, on=False)
    assert 0 in on.fakes.whisper_calls and 0 not in off.fakes.whisper_calls
    assert R._fields(on)["votes"].count("foreign") == 1 and "foreign" not in R._fields(off)["votes"]
    assert not on.fm_end and not off.fm_end and on.segs == off.segs


@pytest.mark.parametrize("seq", [
    ["ns_short", "t_es", "t_es", "t_es", "ns_short"],
    ["ns_kanji", "t_es", "ns_kanji", "t_es", "t_es"],
    ["zh", "ns_short", "zh", "ns_kanji", "zh_en"],
], ids=["short", "kanji", "zh_mix"])
def test_noise_length_and_no_kana_same_as_off(m, monkeypatch, kinds, seq):
    """底噪長度 (<4 字) 與沒有假名／諺文的 nospeech 片：每一項 (_full) 和開關關掉相同。"""
    assert _full(_run(m, monkeypatch, seq, on=True)) == _full(_run(m, monkeypatch, seq, on=False))


def test_foreign_mode_short_latin_now_replaces_probed_nospeech(m, monkeypatch, kinds):
    """外語模式成立後標 nospeech 的片本來就當場比對；Whisper 只寫 2 個拉丁詞時 (看不出來)，⑫ 的 short_latin_garbage 先換標記 → 換字
    (commit 寫的「short_latin_garbage 的 if 也先換」)；開關關掉照用 SenseVoice 的假名。"""
    seq = ["h_ko_es", "h_ko_es", "t_es", "t_es", "ns_short_w", "t_es"]
    on, off = _run(m, monkeypatch, seq, on=True), _run(m, monkeypatch, seq, on=False)
    assert on.fakes.whisper_calls == off.fakes.whisper_calls
    assert any("Tenemos varios" in s for s in on.segs) and not any("Tenemos varios" in s for s in off.segs)


def test_tail_only_nospeech_not_kept(m, monkeypatch, kinds):
    """錄音結束後 (tail_only) 的 nospeech 亂碼片：不記、不留音訊、不叫 Whisper (同標 ja 的片)。"""
    seq = ["zh", "zh", "zh", "ns_es", "ns_es"]
    on = _run(m, monkeypatch, seq, on=True, tail_from=3)
    off = _run(m, monkeypatch, seq, on=False, tail_from=3)
    assert _full(on) == _full(off)
    assert not any(o.get("probe_deferred") or o.get("overflow_kept") for o in on.outs)


# =====================================================================================================================
# 請看 4：開關
# =====================================================================================================================

def _guard_copy(monkeypatch, val):
    """另載一份 sv_lang_guard (不動 sys.modules 裡那份) 讀 PI5_SV_NOSPEECH_AS_JAKO。"""
    if val is None:
        monkeypatch.delenv("PI5_SV_NOSPEECH_AS_JAKO", raising=False)
    else:
        monkeypatch.setenv("PI5_SV_NOSPEECH_AS_JAKO", val)
    spec = importlib.util.spec_from_file_location("_p252_sv_lang_guard_copy", str(T.CD / "sv_lang_guard.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert "_p252_sv_lang_guard_copy" not in sys.modules
    return mod


@pytest.mark.parametrize("val,want", [(None, True), ("1", True), ("", True), ("yes", True),
                                      ("0", False), ("false", False), (" OFF ", False), ("No", False)])
def test_switch_env(monkeypatch, val, want):
    g = _guard_copy(monkeypatch, val)
    assert g.NOSPEECH_AS_JAKO is want
    assert (g.guard_lang(NS, JA_GARBLE) == "<|ja|>") is want


def test_switch_off_equals_identity_guard_lang(m, monkeypatch, kinds):
    """開關關掉＝guard_lang 原樣回傳 (e4d8805 沒有 guard_lang)：隨機序列每一項都相同。"""
    rnd = random.Random(SEED + 2)
    seqs = [_rand_seq(rnd, POOL) for _ in range(N_RANDOM // 2)]
    offs = [_full(_run(m, monkeypatch, s, on=False)) for s in seqs]
    monkeypatch.setattr(m.g, "guard_lang", lambda lang, text: lang)
    for s, want in zip(seqs, offs):
        assert _full(_run(m, monkeypatch, s, on=True)) == want, s


# =====================================================================================================================
# 請看 5：nospeech 亂碼片＝同文字 ja／ko 片 (比 PC 多比片號、on_first_need、名額外補比對、票)
# =====================================================================================================================

@pytest.mark.parametrize("seq", [
    ["ja_ok", "ns_ja", "ja_ok", "ja_ok", "en_ok", "ja_ok"],   # PC ja_meeting：補比對的是哪幾片 (PC 只比每片次數)
    ["zh", "zh", "ns_noise", "zh", "zh"],                       # 中文會議：v2 照換的片 (5/5 假名) 觸發 on_first_need＝同文字 ja 片
    ["h_ko_ms"] * 6 + ["nsk_ms", "t_ms", "t_ms", "t_ms"],       # 名額外：錄完補比對、換字
    ["h_ko_ms"] * 5 + ["ns_es", "nsk_ms", "t_ms", "t_ms"],      # 第 6 個名額給 nospeech 片、下一片進名額外
], ids=["ja_which_slices", "zh_first_need", "overflow_backfilled", "last_slot"])
def test_twin_full_fields(m, monkeypatch, kinds, seq):
    a = _run(m, monkeypatch, seq)
    b = _run(m, monkeypatch, [_twin_kind(m, k) for k in seq])
    assert _full(a) == _full(b)


def test_twin_overflow_slice_replaced_after_recording(m, monkeypatch, kinds):
    """名額外的 nospeech 諺文亂碼片：錄完補比對 (backfill_overflow) 拿到馬來文、錄完補換換掉諺文 (PC 的 harness 沒跑 backfill_overflow)。"""
    seq = ["h_ko_ms"] * 6 + ["nsk_ms", "t_ms", "t_ms", "t_ms"]
    on, off = _run(m, monkeypatch, seq, on=True), _run(m, monkeypatch, seq, on=False)
    assert R._fields(on)["kept_backfilled"] == [6] and R._fields(off)["kept"] == []
    assert not any("\ub098\ube44" in s for s in on.segs) and any("\ub098\ube44" in s for s in off.segs)


def test_twin_random_sequences(m, monkeypatch, kinds):
    """隨機序列：每片 nospeech 片換成同文字的 ja／ko 片，每一項 (_full) 相同 (Whisper 載入延遲 0／13／60 s 輪流)。"""
    rnd = random.Random(SEED)
    n_diff_from_off = 0
    for j in range(N_RANDOM):
        seq = _rand_seq(rnd, POOL)
        d = R.DELAYS[j % 3]
        a = _full(_run(m, monkeypatch, seq, delay=d))
        b = _full(_run(m, monkeypatch, [_twin_kind(m, k) for k in seq], delay=d))
        assert a == b, seq
        n_diff_from_off += a != _full(_run(m, monkeypatch, seq, on=False, delay=d))
    assert n_diff_from_off >= N_RANDOM // 4   # 隨機序列有一定比例真的走到 ⑫ (不是全都和開關關掉一樣)
