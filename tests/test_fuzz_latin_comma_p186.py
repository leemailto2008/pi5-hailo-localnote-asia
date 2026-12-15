"""P186（2026-12-15 localnote@mac）：latin-comma／pause-accent／fallback-jako 三個寫法小修的 fuzz 與不變量測試。
對象：summary_utils.clean_live_segment (latin-comma)；hailo_whisper.engine._pause_noise／postprocess_transcript (pause-accent)；
      yue_colloquial.fix_for_language + summary_utils.tidy_live_transcript (fallback-jako)。
第一段 (base 9aed413，修正 commit 還沒進 GitLab)：產生器、舊版對照 (_old_*)、(b) 中日韓字旁邊、(c) 沒有 À–ɏ 字母時和舊版逐字相同。
(a)(d)(e)(f) 等新 base 到了才補 (見檔尾 TODO)。
舊版 = 9aed413：clean_live_segment 只有「兩邊都是 ASCII 字母數字」才保留半形；其餘 ko／ar 半形、ja「、」、其他「，」。
測試裡不呼叫 git；舊版寫成參考函式，開發時另外用 git show 9aed413 的模組在隨機輸入上比過 (結果在報告)。
主體用固定種子的 random (任何環境都跑)；hypothesis 版另加，沒裝時整段換成 1 個 skip。
未用真實資料驗證；未在 Windows／Pi 驗證 (純字串函式)。
"""
import os
import random
import re
import sys
import types

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, "..", "code_dispatcher"))
sys.path.insert(0, os.path.join(_HERE, ".."))
sys.modules.setdefault("config", types.SimpleNamespace(WHISPER_MODEL_SIZE="small", WHISPER_DEVICE="cpu", WHISPER_COMPUTE_TYPE="int8",
                                                       DEFAULT_TTS_VOICE="zh-TW-HsiaoChenNeural", DATA_DIR="/tmp"))
import summary_utils as su  # noqa: E402

N = 300       # 每項隨機例數
SEED = 20261215


@pytest.fixture(autouse=True)
def _clear_pi5_env(monkeypatch):
    for k in list(os.environ):
        if k.startswith("PI5_"):
            monkeypatch.delenv(k, raising=False)


# ---------------------------------------------------------------- 產生器
HAN = "我們今天開會討論第二個議題新版系統上線進度報告請大家確認時間地點負責人員預算金額決議事項"
ASCII_ALNUM = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
ACCENT = "àáâãäåæçèéêëìíîïñòóôõöùúûüýÿÀÉÇÑÜßœŒāēīōūąćęłńśźżğışěščřžůőű"     # À–ɏ 的字母 (ß、œ 也在範圍內)
LATIN_SYM = "¿¡×÷$%€£&@#/()'\"+=*<>°"                                       # 不是字母的符號 (× ÷ 在 À–ÿ 範圍內但不是字母)
HANGUL = "가나다라마바사아자차카타파하오늘은시작하겠습니다네그럼"
KANA = "あいうえおかきくけこさしすせそ"
ARABIC = "ابتثجحخدذرزسشصضطظعغفقكلمنهوي"
SEPS = [", ", ",", ",,", " ,", ", ,", " , ", ",  ", "- ,", ", -", " - ", "--", "  ", "-,-", ",\t", ", \t,"]


def _pick(rng, s, lo=1, hi=5):
    return "".join(rng.choice(s) for _ in range(rng.randint(lo, hi)))


def _word(rng, alpha):
    return _pick(rng, alpha, 1, 6)


def _sentence(rng, words, n_lo=2, n_hi=7):
    """words 是 [字母表...]：每個詞從其中一個字母表產生，詞之間用空白或 SEPS 接。"""
    out = ""
    for i in range(rng.randint(n_lo, n_hi)):
        if i:
            out += rng.choice(SEPS) if rng.random() < 0.6 else " "
        out += _word(rng, rng.choice(words))
    return out


# ---------------------------------------------------------------- 舊版對照 (9aed413 的 clean_live_segment)
def _old_clean_live_segment(text, language=""):
    t = (text or "").strip().replace("�", "")

    def _sep(m):
        run = m.group(0)
        before = t[m.start() - 1] if m.start() > 0 else ""
        after = t[m.end()] if m.end() < len(t) else ""
        if before.isascii() and before.isalnum() and after.isascii() and after.isalnum():
            return ", " if "," in run else (" - " if "-" in run else " ")
        lang = su.script_join_lang(t, language)
        if lang in ("ko", "ar"):
            return ", " if "," in run else " "
        if lang == "ja":
            return "、"
        return "，"

    t = re.sub(r"[,\-\s]{2,}", _sep, t)
    t = re.sub(r"^[\s\-,\.，。]+", "", t)
    return re.sub(r"[\s\-]+$", "", t)


# ---------------------------------------------------------------- (c) 沒有 À–ɏ 字母：zh、en 和舊版逐字相同
def _c_cases(salt):
    rng = random.Random(SEED + salt)
    alphabets = [ASCII_ALNUM, HAN, LATIN_SYM, HANGUL, KANA, ARABIC, ".。!?，、"]
    return [_sentence(rng, alphabets, 1, 9) for _ in range(N)]


@pytest.mark.parametrize("lang", ["zh", "en"])
@pytest.mark.parametrize("text", _c_cases(1), ids=[f"c{i}" for i in range(N)])
def test_c_no_accent_zh_en_same_as_old(lang, text):
    assert su.clean_live_segment(text, lang) == _old_clean_live_segment(text, lang)


def test_c_no_accent_fixed_cases_same_as_old():
    cases = ["Okay, let's go", "Okay,let's", "a, b", "a ,b", "3, 500", "hello - world", "好的, 我們", "好的,, 我們", "x,  y",
             "A, 中", "中, A", "foo,\tbar", "¿Qué, ¡hola", "a × , b", "price $, 5", "a ÷, b", ",,Hello, there,,", " - Hello"]
    for lang in ("zh", "en"):
        for t in cases:
            assert su.clean_live_segment(t, lang) == _old_clean_live_segment(t, lang), (lang, t)


def test_c_latin_ascii_comma_fixed_behavior():
    assert su.clean_live_segment("Okay, let's", "en") == "Okay, let's"
    assert su.clean_live_segment("Okay, let's", "zh") == "Okay, let's"
    assert su.clean_live_segment("a ×, b", "en") == _old_clean_live_segment("a ×, b", "en")      # × 不是字母，照舊
    assert su.clean_live_segment("好的, 我們", "zh") == "好的，我們"


@pytest.mark.parametrize("lang", ["zh", "en", "ja", "ko", "ar", "auto", ""])
def test_c_empty_and_none(lang):
    assert su.clean_live_segment("", lang) == ""
    assert su.clean_live_segment(None, lang) == ""
    assert su.clean_live_segment("   ", lang) == ""


# ---------------------------------------------------------------- (b) 逗號有一邊是中日韓字：zh、auto、""、fr 照舊用「，」
# 只用漢字 (不含假名、諺文、阿拉伯字母)，auto／"" 的 script_join_lang 才會是 ""。
B_LANGS = ["zh", "auto", "", "fr"]
B_RUNS = [", ", ",", ",,", " ,", ", ,", " , ", ",  ", "- ,", ", -", " - ", "--", "  ", ",\t"]


def _b_cases(salt):
    """(A, run, B)：A 的最後一字或 B 的第一字是漢字；run 一定長度 >= 2 (單獨一個逗號不會被處理)。"""
    rng = random.Random(SEED + salt)
    out = []
    while len(out) < N:
        run = rng.choice(B_RUNS)
        if len(run) < 2:
            continue
        side = rng.choice(["left", "right", "both"])
        a_pre = _pick(rng, ASCII_ALNUM + HAN, 0, 4)
        b_post = _pick(rng, ASCII_ALNUM + HAN, 0, 4)
        a_end = rng.choice(HAN) if side in ("left", "both") else rng.choice(ASCII_ALNUM + ACCENT)
        b_start = rng.choice(HAN) if side in ("right", "both") else rng.choice(ASCII_ALNUM + ACCENT)
        out.append((a_pre + a_end, run, b_start + b_post))
    return out


@pytest.mark.parametrize("lang", B_LANGS)
@pytest.mark.parametrize("case", _b_cases(2), ids=[f"b{i}" for i in range(N)])
def test_b_cjk_side_uses_fullwidth_comma(lang, case):
    a, run, b = case
    t = a + run + b
    assert su.script_join_lang(t, lang) == ""          # 前提：不是 ja／ko／ar 的寫法
    out = su.clean_live_segment(t, lang)
    assert out == a + "，" + b
    assert out == _old_clean_live_segment(t, lang)
    assert su.clean_live_segment(out, lang) == out      # 冪等


def test_b_fixed_cases():
    for lang in B_LANGS:
        assert su.clean_live_segment("好的, 我們開始", lang) == "好的，我們開始"
        assert su.clean_live_segment("Okay, 我們開始", lang) == "Okay，我們開始"
        assert su.clean_live_segment("我們開始, okay", lang) == "我們開始，okay"
        assert su.clean_live_segment("3,, 500", lang) == "3, 500"      # 兩邊 ASCII：半形
        assert su.clean_live_segment("好的 - 我們", lang) == "好的，我們"
    for lang in ("fr", "es", "de"):                      # 重音字母和漢字相鄰：漢字那邊不能被當成拉丁
        assert su.clean_live_segment("café, 我們", lang) == "café，我們"
        assert su.clean_live_segment("我們, é", lang) == "我們，é"


def test_b_single_comma_untouched():
    for lang in B_LANGS:
        assert su.clean_live_segment("好的,我們", lang) == "好的,我們"


# ---------------------------------------------------------------- hypothesis (另加；沒裝時 1 個 skip)
try:
    import hypothesis  # noqa: F401
    HAVE_HYP = True
except ImportError:
    HAVE_HYP = False

if HAVE_HYP:
    from hypothesis import HealthCheck, given, settings, strategies as st

    _HYP = dict(max_examples=60, deadline=None, derandomize=True, database=None, suppress_health_check=list(HealthCheck))
    _ALPHA = list(ASCII_ALNUM + HAN + LATIN_SYM + ",-  \t.")

    @settings(**_HYP)
    @given(st.text(alphabet=_ALPHA, max_size=40), st.sampled_from(["zh", "en"]))
    def test_hyp_c_same_as_old(text, lang):
        assert su.clean_live_segment(text, lang) == _old_clean_live_segment(text, lang)

    @settings(**_HYP)
    @given(st.text(alphabet=_ALPHA, max_size=40), st.sampled_from(["zh", "en", "auto", ""]))
    def test_hyp_clean_idempotent_no_accent(text, lang):
        once = su.clean_live_segment(text, lang)
        assert su.clean_live_segment(once, lang) == once
else:
    @pytest.mark.skip(reason="hypothesis 沒裝：隨機部分已由固定種子 random 版本涵蓋")
    def test_hypothesis_part_skipped():
        pass

# TODO (第二段，新 base 到了才補)：(a) fr／es／ms 隨機句、(d) engine.postprocess_transcript／_pause_noise、(e) fix_for_language ja／ko 冪等 + tidy_live_transcript、(f) 突變。
