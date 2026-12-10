"""P154（2026-12-10 localnote@mac）：阿拉伯文評分的書寫變體統一 (scoring.ar_text_norm／ar_wer_norm)。只統一寫法，不算辨識錯。
規則 (逐條見 mac_reports/P154-localnote-ar-text-norm.md)：
  1. 去掉 tashkeel (U+064B–U+065F、U+0670，含 Quran 標記 U+0610–U+061A、U+06D6–U+06ED)；2. 去掉 tatweel (U+0640)；
  3. alef 變體 أ إ آ ٱ → ا；4. ى → ي；5. ة → ه (taa_marbuta=True，可以關)；6. 阿拉伯標點 ، ؛ ؟ ۔ 當成分隔；
  7. 看不見的格式字元 (RLM／LRM／ALM、ZWJ／ZWNJ、方向隔離) 拿掉；8. 波斯字形 ی ک → ي ك；
  9. hamza 座 ؤ → و、ئ → ي (hamza=True 才做，預設關：會把不同的字合併)。
lang_num_norm("ar") 改掛 ar_wer_norm＝ar_text_norm(ar_num_norm(…))；stage_cer 預設 (不給 lang) 不受影響。
- 對照表；hypothesis：冪等、只換寫法時 WER 是 0、不同的字照算錯。
- 環境變數：PI5_* 清掉 (scoring 不讀)。沒裝 hypothesis 時只有 hypothesis 那幾項 skip。
"""
import os
import random
import re
import tempfile

import pytest

import scoring

try:      # 對照表不需要 hypothesis
    from hypothesis import HealthCheck, given, settings, strategies as st
    from hypothesis.configuration import set_hypothesis_home_dir
    HAVE_HYPOTHESIS = True
except ImportError:
    HAVE_HYPOTHESIS = False


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for k in list(os.environ):
        if k.startswith("PI5_"):
            monkeypatch.delenv(k)


def W(t):
    """WER 的詞 (同 stage_cer.words(spaced=True) 的取法)。"""
    return re.findall(r"[^\W_]+(?:'[^\W_]+)*", t)


# ======================= 對照表：(變體, 標準寫法) =======================
SAME = [
    # 1. tashkeel
    ("مُحَمَّدٌ", "محمد"), ("الْمَوْضُوعُ", "الموضوع"), ("مَقْعَدًا", "مقعدا"), ("هٰذا", "هذا"),
    ("الرَّحْمٰنِ", "الرحمن"), ("قُرْآنۖ", "قران"),                 # U+06D6 Quran 停頓記號
    # 2. tatweel
    ("مـــرحبا", "مرحبا"), ("الاجتمـاع", "الاجتماع"),
    # 3. alef 變體
    ("أحمد", "احمد"), ("إصدار", "اصدار"), ("آلاف", "الاف"), ("ٱلله", "الله"), ("الأسبوعي", "الاسبوعي"),
    # 4. ى → ي
    ("على", "علي"), ("إلى", "الي"), ("حتى", "حتي"),
    # 5. ة → ه (預設開)
    ("مدرسة", "مدرسه"), ("دورة", "دوره"), ("الطاقة", "الطاقه"),
    # 6. 阿拉伯標點當分隔
    ("حسنا،لنبدأ", "حسنا لنبدا"), ("ماذا؟نعم", "ماذا نعم"), ("اولا؛ثانيا", "اولا ثانيا"),
    # 7. 看不見的格式字元
    ("مر‏حبا", "مرحبا"), ("مر‌حبا", "مرحبا"), ("؜مرحبا‎", "مرحبا"), ("⁧مرحبا⁩", "مرحبا"),
    # 8. 波斯字形
    ("کتاب", "كتاب"), ("فی", "في"),
    # 呈現形式 (NFKC)：lam-alef 連字
    ("ﻻمكان", "لامكان"),
]


@pytest.mark.parametrize("a,b", SAME, ids=[f"{i}" for i in range(len(SAME))])
def test_same_spelling_variants(a, b):
    assert W(scoring.ar_text_norm(a)) == W(scoring.ar_text_norm(b))


def test_taa_marbuta_can_be_turned_off():
    assert scoring.ar_text_norm("مدرسة", taa_marbuta=False) != scoring.ar_text_norm("مدرسه", taa_marbuta=False)
    assert scoring.ar_text_norm("مدرسة") == scoring.ar_text_norm("مدرسه") == "مدرسه"


def test_hamza_seats_only_when_asked():
    """ؤ／ئ 預設不動 (會把不同的字合併：سئل 被問 ／ سيل 洪水)；hamza=True 才統一。"""
    assert scoring.ar_text_norm("سئل") != scoring.ar_text_norm("سيل")
    assert scoring.ar_text_norm("سئل", hamza=True) == scoring.ar_text_norm("سيل", hamza=True)
    assert scoring.ar_text_norm("مؤتمر", hamza=True) == scoring.ar_text_norm("موتمر", hamza=True)


@pytest.mark.parametrize("a,b", [
    ("كتاب", "كتب"),               # 書／寫了：tashkeel 拿掉後也不同 (字母不同)
    ("قال", "قيل"), ("مدرسة", "مدرس"), ("محمد", "احمد"), ("علم", "عالم"),
])
def test_different_words_stay_different(a, b):
    assert W(scoring.ar_text_norm(a)) != W(scoring.ar_text_norm(b))


@pytest.mark.parametrize("src", ["We have 30 seats.", "Hay treinta plazas.", "會議 10 點", "Kevin، Mary"])
def test_other_scripts_untouched_except_lowercase(src):
    out = scoring.ar_text_norm(src)
    assert W(out) == W(src.lower().replace("،", " "))


def test_lang_num_norm_ar_uses_text_norm_too():
    f = scoring.lang_num_norm("ar")
    assert f is scoring.ar_wer_norm
    assert f("ثَلاثَةُ أيّامٍ في المَدْرَسَةِ") == f("3 ايام في المدرسه")
    assert scoring.ar_num_norm("في المَدْرَسَةِ") != scoring.ar_num_norm("في المدرسه")      # P153 的函式本身照舊 (不做 ة → ه)


def test_stage_cer_arabic_variants_wer_zero_only_with_lang():
    pytest.importorskip("rapidfuzz")
    import stage_cer
    ref, hyp = "قمنا بتركيب ثمانية مصابيح تحذيرية، قبل الإطلاق.", "قُمْنا بتركيب ٨ مصابيح تحذيريه؛ قبل الاطلاق"
    assert stage_cer.wer_num(ref, hyp, spaced=True, lang="ar") == 0
    assert stage_cer.wer_num(ref, hyp, spaced=True) > 0                   # 預設 (en_num_norm) 照舊


# ======================= hypothesis =======================
_FIX = os.path.join(os.path.dirname(__file__), "..", "tools", "e2e", "fixtures", "meeting_ar_short.json")


def _base_words():
    import json
    with open(_FIX, encoding="utf-8") as f:
        d = json.load(f)
    lines = [l[1] if isinstance(l, list) else l["text"] for l in d["lines"]]
    words = {scoring.ar_text_norm(w) for l in lines for w in W(scoring.ar_num_norm(l))}
    return sorted(w for w in words if re.fullmatch(r"[ء-ي]+", w) and len(w) >= 2)


BASE = _base_words()
_HARAKAT = [chr(c) for c in range(0x064B, 0x0653)] + ["ٰ"]


def _variant(word, rnd, taa=True):
    """同一個字換一種寫法：加母音符號、tatweel、alef 變體、ي→ى (詞尾)、ه→ة (詞尾，taa=True 時)、ک、看不見的字元。"""
    out = []
    for i, c in enumerate(word):
        if c == "ا" and rnd.random() < 0.5:
            c = rnd.choice("أإآٱا")
        if c == "ي" and i == len(word) - 1 and rnd.random() < 0.5:
            c = "ى"
        if taa and c == "ه" and i == len(word) - 1 and rnd.random() < 0.5:
            c = "ة"
        if c == "ك" and rnd.random() < 0.3:
            c = "ک"
        out.append(c)
        if rnd.random() < 0.3:
            out.append(rnd.choice(_HARAKAT))
        if 0 < i < len(word) - 1 and rnd.random() < 0.1:
            out.append(rnd.choice(["ـ", "‏", "‌"]))
    return "".join(out)


if not HAVE_HYPOTHESIS:
    def test_hypothesis_properties_need_hypothesis():
        pytest.skip("沒裝 hypothesis：冪等／只換寫法 WER 0／不同的字照算錯 這三項不跑 (對照表照跑)")
else:
    set_hypothesis_home_dir(os.path.join(tempfile.gettempdir(), "pi5_localnote_hypothesis"))
    SLOW = os.environ.get("PI5_FUZZ_SLOW", "").strip() == "1"
    N = int(os.environ.get("PI5_FUZZ_EXAMPLES", "0") or 0) or (1000 if SLOW else 50)
    CFG = settings(max_examples=N, deadline=None, derandomize=not SLOW, database=None,
                   suppress_health_check=[HealthCheck.too_slow, HealthCheck.filter_too_much, HealthCheck.function_scoped_fixture])
    SEPS = [" ", " ، ", "، ", " ؛ ", "؟ ", " . ", "  "]

    @CFG
    @given(st.lists(st.sampled_from(BASE), min_size=1, max_size=15), st.integers(0, 2 ** 32 - 1), st.booleans())
    def test_only_spelling_differs_wer_zero(ws, seed, taa):
        """taa=False (ة → ه 關掉) 時，變體也不做 ه → ة。"""
        rnd = random.Random(seed)
        a = " ".join(ws)
        b = "".join(_variant(w, rnd, taa) + rnd.choice(SEPS) for w in ws)
        f = (lambda t: scoring.ar_text_norm(t, taa_marbuta=taa))
        assert W(f(a)) == W(f(b)), (a, b, f(a), f(b))
        if taa:
            assert W(scoring.ar_wer_norm(a)) == W(scoring.ar_wer_norm(b))

    @CFG
    @given(st.lists(st.sampled_from(BASE), min_size=2, max_size=12), st.data())
    def test_different_word_still_an_error(ws, data):
        k = data.draw(st.integers(0, len(ws) - 1))
        other = data.draw(st.sampled_from(BASE).filter(lambda w: w != ws[k]))
        wrong = ws[:k] + [other] + ws[k + 1:]
        assert W(scoring.ar_text_norm(" ".join(ws))) != W(scoring.ar_text_norm(" ".join(wrong)))

    @CFG
    @given(st.text(alphabet="".join(BASE[:40]) + "أإآٱىةی ک ،؛؟ـ‏‌َُِّْٰؤئ 0123٤٥%abc.",
                   max_size=80), st.booleans(), st.booleans())
    def test_idempotent(t, taa, hamza):
        once = scoring.ar_text_norm(t, taa_marbuta=taa, hamza=hamza)
        assert scoring.ar_text_norm(once, taa_marbuta=taa, hamza=hamza) == once
        w1 = scoring.ar_wer_norm(t)
        assert scoring.ar_wer_norm(w1) == w1
