"""P150（2026-12-10 localnote@mac）：高精度稿的逐字時間和說話人分配，性質測試 (hypothesis)。只加測試，不改產品程式。
對象：refine_transcript.alt_tokens／spread_tokens／retime_tokens (借 SenseVoice 的逐字時間，比對前統一成簡體)／assign_tokens
(字依時間分回 VAD 句子)／token_pieces (句子在短停頓切段)，以及 sv_lang_guard.pseudo_tokens。
說話人是一句一句分的 (diarize_sentences：每個 Sentence 一個說話人)，所以「數字詞被切到兩個說話人」＝它的字被分到兩個 VAD 句子。
找到的反例標 xfail(strict=True)，見 mac_reports/P150-localnote-refine-tokens.md。
環境變數：會影響的是 PI5_VAD_MIN_SILENCE、PI5_REFINE_*，都在模組載入時讀進常數，這裡用到的函式不看它們；仍用 monkeypatch.delenv 清掉。
OpenCC 有裝時另外驗「繁體對簡體參考」；沒裝時那幾項 skip (_to_simplified 原樣回傳，Mac 預設沒裝)。
"""
import os
import re
import sys
import tempfile
import types

import pytest

hypothesis = pytest.importorskip("hypothesis")
from hypothesis import HealthCheck, given, settings, strategies as st  # noqa: E402
from hypothesis.configuration import set_hypothesis_home_dir  # noqa: E402

set_hypothesis_home_dir(os.path.join(tempfile.gettempdir(), "pi5_localnote_hypothesis"))

sys.modules.setdefault("config", types.SimpleNamespace(WHISPER_MODEL_SIZE="small", WHISPER_DEVICE="cpu", WHISPER_COMPUTE_TYPE="int8",
                                                       DEFAULT_TTS_VOICE="zh-TW-HsiaoChenNeural", DATA_DIR="/nonexistent-p150"))
import refine_transcript as rt  # noqa: E402
import sv_lang_guard as slg  # noqa: E402

SLOW = os.environ.get("PI5_FUZZ_SLOW", "").strip() == "1"
N = int(os.environ.get("PI5_FUZZ_EXAMPLES", "0") or 0) or (1000 if SLOW else 30)
CFG = settings(max_examples=N, deadline=None, derandomize=not SLOW, database=None,
               suppress_health_check=[HealthCheck.too_slow, HealthCheck.filter_too_much, HealthCheck.data_too_large,
                                      HealthCheck.function_scoped_fixture])


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for k in list(os.environ):
        if k.startswith(("PI5_REFINE_", "PI5_VAD_")):
            monkeypatch.delenv(k)


def _has_opencc():
    try:
        import opencc  # noqa: F401
        return True
    except ImportError:
        return False


# ======================= 素材 =======================
ZH_WORDS = ["我們", "要", "討論", "協理", "週四", "供應商", "報名", "名單", "交貨", "韌體", "品質", "測試", "會議", "請", "黃專員", "確認"]
NUMS = ["二十五", "十二月", "三日", "一百五十", "25", "12月", "3.5", "1,200", "百分之九十", "第十個"]
EN_WORDS = ["ERP", "release", "QA", "OK", "Kevin", "schedule", "v2"]
PUNCT = ["，", "。", "、", "？", "！", ",", ".", "：", "（", "）"]


@st.composite
def mixed_text(draw):
    parts = draw(st.lists(st.one_of(st.sampled_from(ZH_WORDS), st.sampled_from(NUMS), st.sampled_from(EN_WORDS),
                                    st.sampled_from(PUNCT)), min_size=1, max_size=30))
    sep = draw(st.sampled_from(["", " "]))
    return sep.join(parts)


@st.composite
def text_and_ref(draw):
    """(text, ref, start, end)：ref 是 SenseVoice 那份 (同一段話；可能漏字、換成同音字、數字寫法不同、少標點)，時間遞增、
    落在 [start − 0.5, end + 0.5] (retime_decoded 取切片前後 RETIME_MARGIN_S 內的字)。"""
    text = draw(mixed_text())
    start = draw(st.floats(0, 100))
    end = start + draw(st.floats(0.5, 12))
    chars = [c for c in text if not c.isspace()]
    ref_chars = []
    for c in chars:
        r = draw(st.integers(0, 9))
        if r == 0:
            continue                                            # 參考漏字
        if r == 1:
            ref_chars.append(draw(st.sampled_from("情禮力的了是")))   # 換成別的字
        else:
            ref_chars.append(c)
    n = len(ref_chars)
    lo, hi = start - 0.5, end + 0.5
    ts = sorted(draw(st.lists(st.floats(lo, hi), min_size=n, max_size=n)))
    return text, list(zip(ts, ref_chars)), start, end


# ======================= a、b：每個字都有、順序不變、時間 =======================
def _check_tokens(text, toks, times, start, end):
    assert "".join(toks).strip() == text.strip()                     # 每個字都在、順序不變、不重複
    assert toks == rt.alt_tokens(text) or not toks
    assert len(toks) == len(times)
    assert all(a <= b for a, b in zip(times, times[1:]))              # 不遞減
    assert all(start <= t <= end for t in times)                      # 落在切片範圍內


@CFG
@given(mixed_text(), st.floats(0, 100), st.floats(0, 12))
def test_spread_tokens(text, start, dur):
    toks, times = rt.spread_tokens(text, start, start + dur)
    _check_tokens(text, toks, times, start, start + dur)


@CFG
@given(text_and_ref())
def test_retime_tokens_keeps_every_token_and_times_in_range(case):
    text, ref, start, end = case
    toks, times = rt.retime_tokens(text, start, end, ref)
    _check_tokens(text, toks, times, start, end)


@CFG
@given(mixed_text(), st.floats(0, 100), st.floats(0.5, 12))
def test_retime_tokens_with_empty_ref_falls_back_to_spread(text, start, dur):
    assert rt.retime_tokens(text, start, start + dur, []) == rt.spread_tokens(text, start, start + dur)


@CFG
@given(st.text(min_size=0, max_size=60), st.floats(0, 100), st.floats(0, 12))
def test_pseudo_tokens(text, start, dur):
    toks, times = slg.pseudo_tokens(text, start, start + dur)
    if not text.strip():
        assert toks == [] and times == []
        return
    assert "".join(toks).strip() == text.strip() and len(toks) == len(times)
    assert all(a <= b for a, b in zip(times, times[1:])) and all(start <= t <= start + dur for t in times)


@CFG
@given(st.lists(st.tuples(st.floats(0, 200), st.floats(0.1, 15)), min_size=1, max_size=12),
       st.lists(st.tuples(st.sampled_from(ZH_WORDS + NUMS + EN_WORDS + PUNCT), st.floats(-5, 260)), min_size=0, max_size=80))
def test_assign_tokens_every_word_once_in_order(regs, toks):
    """非標點的字每個都分到一句、只分一次、照順序；連續標點只留一個 (設計，句末優先)。"""
    regions = sorted((a, a + d) for a, d in regs)
    toks = sorted(toks, key=lambda x: x[1])
    tokens, times = [t for t, _ in toks], [t for _, t in toks]
    out = rt.assign_tokens(regions, tokens, times)
    assert len(out) == len(regions)
    flat = [t for ts, _ in out for t in ts]
    words = [t for t in tokens if not rt._is_punct_token(t)]
    assert [t for t in flat if not rt._is_punct_token(t)] == words
    flat_times = [x for _, tms in out for x in tms]
    assert all(a <= b for a, b in zip(flat_times, flat_times[1:]))


@CFG
@given(text_and_ref(), st.lists(st.floats(0, 120), max_size=5))
def test_token_pieces_cover_all_tokens(case, cuts):
    text, ref, start, end = case
    toks, times = rt.retime_tokens(text, start, end, ref)
    pieces = rt.token_pieces(start, end, toks, times, cuts)
    idx = [(i0, i1) for _a, _b, i0, i1 in pieces]
    assert idx[0][0] == 0 and idx[-1][1] == len(toks)
    assert all(a[1] == b[0] for a, b in zip(idx, idx[1:]))           # 不漏、不重複
    bounds = [p[0] for p in pieces] + [pieces[-1][1]]
    assert all(a <= b for a, b in zip(bounds, bounds[1:]))


# ======================= c. 簡繁、標點、數字、英文混中文：retime 照樣對得上、不掉字 =======================
def _ref_from(text, start, step=0.2, convert=None):
    """SenseVoice 那份：同一段話一個字一個 token (去空白)，時間等距。"""
    chars = [c for c in text if not c.isspace()]
    if convert:
        chars = list(convert("".join(chars)))
    return [(start + i * step, c) for i, c in enumerate(chars)]


def _assert_reference_times(text, toks, times, ref, start, end):
    """每個有字的 token 拿到參考裡它第一個字的時間 (不平均分)；對得上的 token 不到 3 成 (分母含標點 token，例「，要，，」)
    照設計退回平均分。"""
    if sum(1 for t in toks if rt._align_key(t)) < rt.RETIME_MIN_ANCHOR_RATIO * len(toks):
        assert (toks, times) == rt.spread_tokens(text, start, end)
        return
    pos, ref_t = 0, [t for t, _ in ref]
    for tok, t in zip(toks, times):
        if rt._align_key(tok):
            assert t == pytest.approx(ref_t[pos]), (tok, t, ref_t[pos])
        pos += sum(1 for c in tok if not c.isspace())            # 參考是去掉空白後一個字一個 token


@CFG
@given(mixed_text())
def test_retime_same_text_gets_reference_times(text):
    """參考和文字一樣 (同一種寫法)。"""
    start = 10.0
    ref = _ref_from(text, start)
    end = start + 0.2 * len(ref) + 1
    toks, times = rt.retime_tokens(text, start, end, ref)
    _check_tokens(text, toks, times, start, end)
    _assert_reference_times(text, toks, times, ref, start, end)


@pytest.mark.skipif(not _has_opencc(), reason="沒裝 OpenCC：_to_simplified 不轉，繁體對簡體參考本來就對不上")
@CFG
@given(mixed_text())
def test_retime_traditional_text_against_simplified_reference(text):
    """參考是簡體 (SenseVoice 的原始 token)、文字是台灣繁體 (協↔协、週↔周、討論↔讨论)：比對前統一成簡體，照樣拿到參考的時間。"""
    import opencc
    t2s = opencc.OpenCC("t2s.json").convert
    chars = "".join(c for c in text if not c.isspace())
    if len(t2s(chars)) != len(chars):
        return                                                   # 轉換改了字數 (詞組轉換)：逐字位置對不起來，不驗
    start = 5.0
    ref = _ref_from(text, start, convert=t2s)
    end = start + 0.2 * len(ref) + 1
    toks, times = rt.retime_tokens(text, start, end, ref)
    _check_tokens(text, toks, times, start, end)
    _assert_reference_times(text, toks, times, ref, start, end)


# ======================= d. 數字詞不被切到兩個說話人 =======================
REGIONS = [(0.0, 1.2), (2.8, 5.0)]          # 兩個 VAD 句子，中間 1.6 s 停頓
LEFT = [(0.1, "我"), (0.3, "們"), (0.5, "要"), (0.7, "討"), (0.9, "論")]


def _sentence_of_each_char(text, toks, times):
    out = rt.assign_tokens(REGIONS, toks, times)
    owner = {}
    pos = 0
    for r, (ts, _tm) in enumerate(out):
        for tok in ts:
            for ch in tok.strip():
                owner[pos] = r
                pos += 1
    return owner


@pytest.mark.parametrize("text,right", [
    ("我們要討論十二月三日交貨", [(2.9, "十"), (3.0, "二"), (3.1, "月"), (3.2, "三"), (3.3, "日"), (3.5, "交"), (3.7, "貨")]),
    ("我們要討論十二月三日交貨", [(2.9, "12"), (3.1, "月"), (3.2, "3"), (3.3, "日"), (3.5, "交"), (3.7, "貨")]),   # 等長替換一對一
    ("我們要討論，二十五人報名", [(2.9, "25"), (3.1, "人"), (3.3, "報"), (3.5, "名")]),                         # 有標點：貼後面
    ("我們要討論二十五人報名", [(2.9, "二"), (3.0, "十"), (3.1, "五"), (3.2, "人"), (3.3, "報"), (3.5, "名")]),
])
def test_number_word_stays_in_one_sentence(text, right):
    toks, times = rt.retime_tokens(text, 0.0, 5.0, LEFT + right)
    owner = _sentence_of_each_char(text, toks, times)
    for m in re.finditer(r"[0-9０-９零〇一二三四五六七八九十百千萬兩]+[月日人]?", text):
        assert len({owner[i] for i in range(m.start(), m.end())}) == 1, (m.group(0), toks, times)


@pytest.mark.xfail(strict=True, reason="P150 反例 1：停頓後面的數字詞兩邊寫法不同、字數也不同 (Qwen3-ASR「二十五」、SenseVoice ITN「25」)，"
                                       "中間又沒有標點時，retime_tokens 把它在前後對上的字之間平均分，一半落在停頓前、分給前一句")
@pytest.mark.parametrize("text,right,simplified", [
    ("我們要討論二十五人報名", [(2.9, "25"), (3.1, "人"), (3.3, "報"), (3.5, "名")], False),
    ("我們要討論一百五十台的訂單", [(2.9, "150"), (3.1, "台"), (3.2, "的"), (3.4, "訂"), (3.5, "單")], False),
    ("我們要討論二十五人報名", [(2.9, "25"), (3.1, "人"), (3.3, "报"), (3.5, "名")], True),      # SenseVoice 原始 token 是簡體
], ids=["25", "150", "25-simplified-ref"])
def test_number_written_differently_after_pause_stays_in_one_sentence(text, right, simplified):
    left = LEFT
    if simplified:
        if not _has_opencc():
            pytest.xfail("沒裝 OpenCC：簡體參考對不上 (反例照樣成立，只是測不到)")
        left = [(t, {"們": "们", "討": "讨", "論": "论"}.get(c, c)) for t, c in LEFT]
    toks, times = rt.retime_tokens(text, 0.0, 5.0, left + right)
    owner = _sentence_of_each_char(text, toks, times)
    m = re.search(r"[零〇一二三四五六七八九十百千萬兩]+", text)
    assert len({owner[i] for i in range(m.start(), m.end())}) == 1, list(zip(toks, [round(t, 2) for t in times]))


def test_spread_tokens_documented_split():
    """文件寫的：平均分 (spread_tokens，SenseVoice 不支援的語系) 會把「十｜二月」拆開。只是記錄現況，不是要求。"""
    toks, times = rt.spread_tokens("我們要討論十二月三日交貨的事情", 0.0, 5.0)
    owner = _sentence_of_each_char("我們要討論十二月三日交貨的事情", toks, times)
    assert len(set(owner.values())) == 2
