"""P144（2026-12-10 localnote@mac）：hailo_whisper/engine.py 後處理和切兩半的性質測試 (hypothesis)。只加測試，不改產品程式。
對象：
  a. drop_repeated_tail：非中日韓才做；最後一句含前面出現過的連續 n (預設 5) 個字才拿掉；只從句尾拿、至少留一句；冪等。
  b. 片尾字樣 (Thanks for watching、字幕提供／製作)：只在句尾刪，句中不刪。
  c. whisper_split_sec／split_pieces：各段接起來等於原輸入；段數＝ceil(長度／門檻)；切點在 40%–60% (n＝2) 或 (i±0.2)/n。
  d. 小聲放大 quiet_boost_gain_db：RMS 在 [−70, −55) dBFS、VAD 語音佔 ≥ 30% 才放大；放大後峰值 ≤ 0.5。
找到的反例標 xfail(strict=True)，附最小重現與「哪一類真實輸入會遇到」(見 mac_reports/P144-localnote-whisper-post.md)。
- 不依賴 Hailo／NPU、faster-whisper：VAD (speech_seconds) 一律換成測試裡的假函式。
- 會影響結果的 PI5_* 環境變數：執行時才讀的用 monkeypatch.delenv 清掉；模組載入時就讀進常數的 (PI5_WHISPER_SPLIT_SEC、
  PI5_WHISPER_SPLIT_WINDOW) delenv 改不到，另外把常數設回預設值 (P143 被 PC 指出：環境有設時表格測試整片失敗)。
- 快速模式每個性質 30 例、derandomize；PI5_FUZZ_SLOW=1 → 1,000 例 (PI5_FUZZ_EXAMPLES 可指定)。沒裝 hypothesis 時整檔 skip。
"""
import json
import math
import os
import re
import tempfile

import numpy as np
import pytest

hypothesis = pytest.importorskip("hypothesis")
from hypothesis import HealthCheck, given, settings, strategies as st  # noqa: E402
from hypothesis.configuration import set_hypothesis_home_dir  # noqa: E402

set_hypothesis_home_dir(os.path.join(tempfile.gettempdir(), "pi5_localnote_hypothesis"))

from hailo_whisper import engine as eg  # noqa: E402

SLOW = os.environ.get("PI5_FUZZ_SLOW", "").strip() == "1"
N = int(os.environ.get("PI5_FUZZ_EXAMPLES", "0") or 0) or (1000 if SLOW else 30)
# function_scoped_fixture：下面的 autouse fixture 只清環境變數、設常數，每個例子都一樣，不需要每例重設
CFG = settings(max_examples=N, deadline=None, derandomize=not SLOW, database=None,
               suppress_health_check=[HealthCheck.too_slow, HealthCheck.filter_too_much, HealthCheck.data_too_large,
                                      HealthCheck.function_scoped_fixture])

SR = 16000
_RUNTIME_ENV = ("PI5_WHISPER_REPEAT_TAIL_N", "PI5_WHISPER_REPEAT_TAIL_KEEP_PUNCT", "PI5_WHISPER_QUIET_MIN_SPEECH_RATIO",
                "PI5_WHISPER_QUIET_MAX_GAIN_DB", "PI5_WHISPER_SPLIT_SEC", "PI5_WHISPER_SPLIT_WINDOW", "PI5_WHISPER_VAD")


@pytest.fixture(autouse=True)
def _default_env(monkeypatch):
    for k in _RUNTIME_ENV:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(eg, "_SPLIT_WINDOW", (0.4, 0.6))      # 預設值 (engine.py:63)，載入時讀 PI5_WHISPER_SPLIT_WINDOW
    monkeypatch.setattr(eg, "_WHISPER_SPLIT_ENV", "")          # 預設值 (engine.py:34)，載入時讀 PI5_WHISPER_SPLIT_SEC
    vad = {"ratio": 1.0}
    monkeypatch.setattr(eg, "speech_seconds", lambda audio, sr=SR: None if vad["ratio"] is None else vad["ratio"] * len(audio) / sr)
    return vad


# ======================= 素材 =======================
FX = os.path.join(os.path.dirname(__file__), "..", "tools", "e2e", "fixtures")


def _lines(name):
    with open(os.path.join(FX, f"meeting_{name}.json"), encoding="utf-8") as f:
        d = json.load(f)
    return [l[1] if isinstance(l, list) else l["text"] for l in d["lines"]]


_SPLIT = re.compile(r"(?<=[.!?])\s+")
EN_SENTS = [s for l in _lines("en_short") + _lines("en_long") + _lines("fr_short") + _lines("es_short") for s in _SPLIT.split(l) if s]
WORDS = sorted({w for s in EN_SENTS for w in s.split()})
CJK_IN = ["好", "の", "カ", "한", "會議", "です", "회의"]          # _CJK_ANY_RE 涵蓋的區段 (平假名、片假名、中日韓統一漢字、諺文音節)


def words(s):
    return [w.lower() for w in eg._TAIL_WORD_RE.findall(s)]


@st.composite
def en_text(draw):
    """1–6 句非中日韓文字；後面的句子常是前面某句的一段 (可能換大小寫、標點)，讓 drop_repeated_tail 有東西拿。"""
    sents = []
    for _ in range(draw(st.integers(1, 6))):
        kind = draw(st.sampled_from(["fixture", "words", "repeat", "repeat"] if sents else ["fixture", "words"]))
        if kind == "fixture":
            s = draw(st.sampled_from(EN_SENTS))
        elif kind == "words":
            s = " ".join(draw(st.lists(st.sampled_from(WORDS), min_size=1, max_size=12))) + draw(st.sampled_from([".", "!", "?", ""]))
        else:
            ws = draw(st.sampled_from(sents)).split()
            a = draw(st.integers(0, len(ws) - 1))
            b = draw(st.integers(a + 1, len(ws)))
            s = " ".join(ws[a:b])
            s = draw(st.sampled_from([s, s.lower(), s.upper(), s.capitalize()])).rstrip(".!?") + draw(st.sampled_from([".", "!", "?", ""]))
        sents.append(s)
    return " ".join(sents)


# ======================= a. drop_repeated_tail =======================
@CFG
@given(en_text())
def test_drop_tail_never_empty_and_keeps_leading_sentences(t):
    out = eg.drop_repeated_tail(t)
    parts = _SPLIT.split(t.strip())
    assert out.strip()                                            # 不會變空
    k = len(_SPLIT.split(out))
    assert 1 <= k <= len(parts) and out == " ".join(parts[:k])    # 結果是原文的前 k 句 (只從句尾拿)


@CFG
@given(en_text(), st.integers(2, 8))
def test_drop_tail_only_drops_sentences_with_an_earlier_n_gram(t, n):
    """拿掉的每一句都至少 n 個字，而且含有它前面出現過的連續 n 個字 (不分大小寫)。"""
    parts = _SPLIT.split(t.strip())
    k = len(_SPLIT.split(eg.drop_repeated_tail(t, n)))
    for j in range(k, len(parts)):
        last, prev = words(parts[j]), words(" ".join(parts[:j]))
        seen = {tuple(prev[i:i + n]) for i in range(len(prev) - n + 1)}
        assert len(last) >= n and any(tuple(last[i:i + n]) in seen for i in range(len(last) - n + 1)), (j, parts)


@CFG
@given(en_text(), st.integers(2, 8))
def test_drop_tail_idempotent(t, n):
    once = eg.drop_repeated_tail(t, n)
    assert eg.drop_repeated_tail(once, n) == once


@CFG
@given(en_text(), st.sampled_from(CJK_IN), st.integers(0, 3))
def test_drop_tail_leaves_cjk_text_alone(t, cjk, where):
    """含中日韓字 (_CJK_ANY_RE 的區段) 就整段不動 (只去頭尾空白)。"""
    ws = t.split()
    ws.insert(min(where, len(ws)), cjk)
    s = " ".join(ws) + " " + t                          # 後面再接一次整段：不是中日韓的話一定會被拿
    assert eg.drop_repeated_tail(s) == s.strip()


def test_drop_tail_short_last_sentence_kept():
    """最後一句不到 n 個字就不拿 (即使整句都出現過)。"""
    t = "Please send the report by Friday. Send the report."
    assert eg.drop_repeated_tail(t) == t


def test_drop_tail_example_from_docstring():
    t = "We will confirm with the supplier and report back on Friday. The next day, the supplier will confirm with the supplier and report back"
    assert eg.drop_repeated_tail(t) == "We will confirm with the supplier and report back on Friday."


@pytest.mark.parametrize("t", ["We met the team today.\nThen we left early.", "We met.\tOk then."], ids=["newline", "tab"])
def test_drop_tail_nothing_dropped_returns_input(t):
    """P144 反例 1 (12-11 修)：沒有拿任何句子就原樣回傳 (原本句子之間的換行／Tab 被換成空白)。"""
    assert eg.drop_repeated_tail(t) == t


def test_drop_tail_keeps_whitespace_of_kept_sentences():
    t = "Intro line.\nWe will ship the new build today.  We will ship the new build today."
    assert eg.drop_repeated_tail(t) == "Intro line.\nWe will ship the new build today."


@pytest.mark.parametrize("cjk", ["㐀", "豈", "ｱ", "ㅋㅋ", "ᄀ", "ㇰ", "\U00020000"],
                         ids=["extA", "compat", "halfwidth-kana", "compat-jamo", "jamo", "kana-ext", "extB"])
def test_drop_tail_other_cjk_blocks_left_alone(cjk):
    """P144 反例 2 (12-11 修)：_CJK_ANY_RE 補上擴充 A／相容／B 以後的漢字、半形片假名、諺文字母等區段。"""
    s = f"{cjk} we will ship the new build today. we will ship the new build today."
    assert eg.drop_repeated_tail(s) == s


# ======================= b. 片尾字樣 =======================
EN_OUTROS = ["Thanks for watching!", "Thank you for watching.", "Thanks so much for watching!", "Thank you very much for watching."]
ZH_OUTROS = ["字幕提供 by 沈玥", "字幕製作 by 余天宇", "字幕提供", "字幕製作"]
LOWER_NEXT = ["the demo", "our video", "this session", "it with us", "and see", "today"]
ZH_SENTS = [l for l in _lines("3min") + _lines("5min") if l]
ZH_MID_NEXT = ["的費用是三萬元。", "和配音要在週五前完成。", "要用SRT格式。", "的廠商是誰？", "這件事交給小王。"]


@CFG
@given(st.sampled_from(EN_SENTS), st.sampled_from(EN_OUTROS))
def test_en_outro_at_end_removed(a, outro):
    out = eg.postprocess_transcript(f"{a} {outro}")
    assert "for watching" not in out.lower()


@CFG
@given(st.sampled_from(EN_SENTS), st.sampled_from(["thanks", "thank you", "Thanks", "Thank you"]), st.sampled_from(LOWER_NEXT))
def test_en_outro_mid_sentence_kept(a, thanks, nxt):
    """後面接小寫開頭的字＝句中：不刪。"""
    out = eg.postprocess_transcript(f"{a} {thanks} for watching {nxt} with us")
    assert "for watching" in out.lower()


@CFG
@given(st.sampled_from(ZH_SENTS), st.sampled_from(ZH_OUTROS))
def test_zh_outro_at_end_removed(a, outro):
    out = eg.postprocess_transcript(a.rstrip("。") + outro)
    assert "字幕" not in out


@CFG
@given(st.sampled_from(ZH_SENTS), st.sampled_from(["字幕提供", "字幕製作"]), st.sampled_from(ZH_MID_NEXT))
def test_zh_outro_word_mid_sentence_kept(a, word, nxt):
    """「字幕製作的費用」「字幕提供要用SRT」：後面直接接字＝句中，不刪 (P65)。"""
    out = eg.postprocess_transcript(a + word + nxt)
    assert word in out


@pytest.mark.parametrize("t", ["I want to say thanks for watching Netflix with me last night.",
                               "We should thank you for watching Kevin's demo this morning."], ids=["netflix", "kevin"])
def test_en_outro_before_capitalized_word_mid_sentence_kept(t):
    """P144 反例 3 (P148 修)：片尾字樣要自己是一句的開頭才刪；「say thanks for watching Netflix」是句中。"""
    assert "for watching" in eg.postprocess_transcript(t).lower()


@pytest.mark.parametrize("t", ["我們負責字幕製作，配音由外包。", "這部影片的字幕提供，交給小王。"], ids=["zhizuo", "tigong"])
def test_zh_outro_before_comma_kept(t):
    """P144 反例 4 (P148 修)：逗號不是句末，「字幕製作，配音由外包」是真的講話。"""
    assert "字幕" in eg.postprocess_transcript(t)


class _FakeS2T:
    def __init__(self, replies):
        self.replies, self.calls = list(replies), []

    def generate_all_text(self, **kw):
        self.calls.append(kw)
        return self.replies.pop(0)


def _split_engine(monkeypatch, replies):
    """假的 Hailo Whisper-Medium：切兩半時每一半依序回 replies (同 test_whisper_engine 的 fake_engine)。"""
    import enum
    import sys
    import types
    genai = types.ModuleType("hailo_platform.genai")
    genai.Speech2TextTask = enum.Enum("Speech2TextTask", {"TRANSCRIBE": "transcribe", "TRANSLATE": "translate"})
    monkeypatch.setitem(sys.modules, "hailo_platform", types.ModuleType("hailo_platform"))
    monkeypatch.setitem(sys.modules, "hailo_platform.genai", genai)
    e = object.__new__(eg.HailoWhisperEngine)
    e.hef_path, e.group_id, e._vdevice, e._initialized = "Whisper-Medium.hef", None, None, True
    e._s2t = _FakeS2T(replies)
    return e


def _speech9():
    t = np.arange(SR * 9) / SR
    return (0.2 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)


@pytest.mark.parametrize("first,second,gone,kept", [
    ("韌體更新字幕提供 by 沈玥", "第二個議題是新版ERP系統上線", "字幕", "第二個議題"),          # 兩字名不吃後半的第一個字
    ("韌體更新字幕提供 by 余天宇", "第二個議題是新版ERP系統上線", "字幕", "第二個議題"),
    ("韌體更新字幕製作", "第二個議題是新版ERP系統上線", "字幕", "韌體更新第二個議題"),         # 沒有 by 也刪得到
    ("The harbor was closed. Thanks for watching!", "The next topic is the budget.", "watching", "next topic"),
], ids=["by-2", "by-3", "no-by", "en"])
def test_outro_at_end_of_first_half_removed_without_eating_second(monkeypatch, first, second, gone, kept):
    """P144 反例 5 (P148 修)：切兩半時前半結尾的片尾字樣先各自去掉再接 (中日韓直接接，原本「沈玥第」被當成三字名一起刪)。
    raw_text 照舊是模型原始輸出接起來。"""
    e = _split_engine(monkeypatch, [first, second])
    r = e.transcribe(_speech9(), language="zh" if "議題" in second else "en", repetition_penalty=1.1)
    assert len(e._s2t.calls) == 2
    assert gone not in r["text"].lower() and kept in r["text"], r["text"]
    assert first in r["raw_text"]


@pytest.mark.parametrize("t", ["We met Kevin, then left.", "Okay, let's start.", "Yes, next topic."], ids=["kevin", "okay", "yes"])
def test_short_english_comma_stays_ascii(t):
    """P144 反例 6 (P148 修)：英文短句 (英文字母 < 20) 的「, 」不變成全形「，」。"""
    assert "，" not in eg.postprocess_transcript(t)


# ======================= c. 切兩半 =======================
@st.composite
def audio_and_split(draw):
    ss = draw(st.one_of(st.sampled_from([7.0, 5.5, 3.0, 9.0, 7.3]), st.floats(0.5, 10.0)))
    n = draw(st.one_of(st.integers(1, int(ss * SR * 6)),
                       st.integers(max(1, int(ss * SR) - 2), int(ss * SR) + 2)))      # 剛好在門檻附近
    kind = draw(st.sampled_from(["noise", "zeros", "sine", "gaps", "ramp"]))
    rng = np.random.default_rng(draw(st.integers(0, 2 ** 32 - 1)))
    if kind == "zeros":
        a = np.zeros(n, np.float32)
    elif kind == "sine":
        a = (0.3 * np.sin(np.arange(n) * 2 * np.pi * 220 / SR)).astype(np.float32)
    elif kind == "ramp":
        a = np.linspace(0.0, 0.5, n, dtype=np.float32) * rng.standard_normal(n).astype(np.float32)
    else:
        a = (0.1 * rng.standard_normal(n)).astype(np.float32)
        if kind == "gaps":
            for _ in range(int(rng.integers(1, 8))):
                s = int(rng.integers(0, n))
                a[s:s + int(rng.integers(160, 8000))] = 0.0
    return a, ss


def _expected_n(length, ss):
    return max(1, math.ceil(length / (ss * SR))) if ss > 0 else 1


@CFG
@given(audio_and_split())
def test_split_pieces_concat_equals_input(case):
    a, ss = case
    pieces = eg.split_pieces(a, ss)
    assert all(len(p) > 0 for p in pieces)
    assert sum(len(p) for p in pieces) == len(a)                  # 不重疊、不漏樣本
    assert np.array_equal(np.concatenate(pieces), a)


@CFG
@given(audio_and_split())
def test_split_pieces_count_and_cut_windows(case):
    a, ss = case
    pieces = eg.split_pieces(a, ss)
    n = _expected_n(len(a), ss)
    assert len(pieces) == n
    cuts = np.cumsum([len(p) for p in pieces])[:-1]
    if n == 2:
        assert 0.4 * len(a) <= cuts[0] <= 0.6 * len(a)
    for i, c in enumerate(cuts, 1):
        assert (i - 0.2) / n * len(a) <= c <= (i + 0.2) / n * len(a), (i, c, n, len(a))


@CFG
@given(audio_and_split())
def test_split_pieces_never_longer_than_1_4_threshold(case):
    """每段 ≤ 1.4 × 門檻 (7 s → 9.8 s，HEF 一次只收 10 s)。"""
    a, ss = case
    if len(a) <= ss * SR:
        return
    assert max(len(p) for p in eg.split_pieces(a, ss)) <= 1.4 * ss * SR


@CFG
@given(audio_and_split())
def test_split_cut_is_quietest_candidate(case):
    """n＝2 的切點是 40%–60% 內 (0.1 s 窗、每 0.05 s 一個) 能量最低的窗中央。"""
    a, ss = case
    if _expected_n(len(a), ss) != 2:
        return
    win = SR // 10
    lo, hi = int(len(a) * 0.4), int(len(a) * 0.6)
    starts = list(range(lo, max(lo, hi - win), win // 2))
    if not starts:
        return
    k = len(eg.split_pieces(a, ss)[0])
    energy = {i: float(np.mean(np.square(a[i:i + win]))) for i in starts}
    assert k - win // 2 in energy and energy[k - win // 2] <= min(energy.values())


@CFG
@given(audio_and_split())
def test_split_decision_matches_call_site(case):
    """引擎呼叫端 (engine.py:1310) 用 len > split_sec×16000 決定要不要切；split_pieces 要在同一個條件下才切成 2 段以上。"""
    a, ss = case
    assert (len(a) > ss * SR) == (len(eg.split_pieces(a, ss)) > 1)


@pytest.mark.parametrize("ss", [0.0, -1.0])
def test_split_off_returns_whole(ss):
    a = np.ones(SR * 20, np.float32)
    assert len(eg.split_pieces(a, ss)) == 1


@CFG
@given(st.sampled_from(["", "whisper-medium.hef", "Whisper-Medium-v3.hef", "whisper_small.hef", "base", "MEDIUM", "tiny"]),
       st.sampled_from([None, "auto", "zh", "yue", "en", "ja", "ko", "fr", "es", "pt", "it", "de", "ms", "ar"]))
def test_whisper_split_sec_only_depends_on_model(model, lang):
    want = 7.0 if "medium" in model.lower() else 0.0
    assert eg.whisper_split_sec(model, lang) == want


def test_whisper_split_sec_env_override(monkeypatch):
    monkeypatch.setattr(eg, "_WHISPER_SPLIT_ENV", "0")
    assert eg.whisper_split_sec("whisper-medium.hef", "zh") == 0.0
    monkeypatch.setattr(eg, "_WHISPER_SPLIT_ENV", "5.5")
    assert eg.whisper_split_sec("whisper_small.hef", "en") == 5.5


# ======================= d. 小聲放大 =======================
def _signal(rng, n, rms_db, kind):
    if kind == "noise":
        a = rng.standard_normal(n)
    elif kind == "sine":
        a = np.sin(np.arange(n) * 2 * np.pi * float(rng.uniform(80, 3000)) / SR)
    else:                                          # 一段一段的語音樣：雜訊乘上開關
        a = rng.standard_normal(n) * (np.sin(np.arange(n) * 2 * np.pi * 3 / SR) > 0)
    rms = float(np.sqrt(np.mean(np.square(a))))
    if rms == 0:
        a = np.ones(n)
        rms = 1.0
    return (a * (10 ** (rms_db / 20) / rms)).astype(np.float32)


def _rms_db(a):
    return 20 * math.log10(max(float(np.sqrt(np.mean(np.square(a, dtype=np.float64)))), 1e-12))


@CFG
@given(st.integers(1600, SR * 10), st.floats(-69.5, -55.5), st.floats(0.301, 1.0), st.sampled_from(["noise", "sine", "bursts"]),
       st.integers(0, 2 ** 32 - 1))
def test_quiet_in_range_with_speech_boosted_to_peak_0_5(_default_env, n, rms_db, ratio, kind, seed):
    a = _signal(np.random.default_rng(seed), n, rms_db, kind)
    if not (-70 <= _rms_db(a) < -55):              # float32 量化後剛好跑出範圍的例子不算
        return
    _default_env["ratio"] = ratio
    g = eg.quiet_boost_gain_db(a)
    assert g is not None
    out = eg.boost_quiet_speech(a, g)
    assert float(np.max(np.abs(out))) <= 0.5


@CFG
@given(st.integers(1600, SR * 10), st.one_of(st.floats(-120, -70.5), st.floats(-54.5, 0)), st.sampled_from(["noise", "sine", "bursts"]),
       st.integers(0, 2 ** 32 - 1))
def test_quiet_out_of_range_not_boosted(_default_env, n, rms_db, kind, seed):
    a = _signal(np.random.default_rng(seed), n, rms_db, kind)
    if -70 <= _rms_db(a) < -55:
        return
    _default_env["ratio"] = 1.0
    assert eg.quiet_boost_gain_db(a) is None
    assert eg.boost_quiet_speech(a) is a


@CFG
@given(st.integers(1600, SR * 10), st.floats(-69.5, -55.5), st.one_of(st.none(), st.just(0.0), st.floats(0.0, 0.29)),
       st.integers(0, 2 ** 32 - 1))
def test_quiet_without_enough_speech_not_boosted(_default_env, n, rms_db, ratio, seed):
    """VAD 不能用 (None)、判 0、或語音佔片長不到 30% → 不放大。"""
    a = _signal(np.random.default_rng(seed), n, rms_db, "noise")
    _default_env["ratio"] = ratio
    assert eg.quiet_boost_gain_db(a) is None


def test_quiet_speech_ratio_exactly_0_3_boosted(_default_env):
    """語音佔比剛好 30% 算夠 (< 才擋)。用整數秒，避免假 VAD 的浮點誤差 (慢速 fuzz 抓到 0.3×n/16000 再除回去變 0.2999…，是測試的問題)。"""
    a = _signal(np.random.default_rng(1), SR * 10, -62.0, "noise")
    _default_env["ratio"] = 0.3                    # speech_seconds → 3.0 s，3.0／10.0＝0.3
    assert eg.quiet_boost_gain_db(a) is not None


@pytest.mark.parametrize("n", [0, 1, 1599])
def test_quiet_too_short_not_boosted(n):
    a = np.full(n, 10 ** (-60 / 20), np.float32)
    assert eg.quiet_boost_gain_db(a) is None


def test_quiet_ratio_env_off_and_cap(monkeypatch, _default_env):
    """PI5_WHISPER_QUIET_MIN_SPEECH_RATIO=0 關掉比例下限；PI5_WHISPER_QUIET_MAX_GAIN_DB 限增益，峰值仍 ≤ 0.5。"""
    a = _signal(np.random.default_rng(0), SR * 4, -62.0, "noise")
    _default_env["ratio"] = 0.1
    assert eg.quiet_boost_gain_db(a) is None
    monkeypatch.setenv("PI5_WHISPER_QUIET_MIN_SPEECH_RATIO", "0")
    g = eg.quiet_boost_gain_db(a)
    assert g is not None and float(np.max(np.abs(eg.boost_quiet_speech(a, g)))) <= 0.5
    monkeypatch.setenv("PI5_WHISPER_QUIET_MAX_GAIN_DB", "6")
    assert eg.quiet_boost_gain_db(a) == 6.0
