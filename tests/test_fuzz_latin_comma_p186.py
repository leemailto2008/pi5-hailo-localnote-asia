"""P186（2026-12-15 localnote@mac）：latin-comma／pause-accent／fallback-jako 三個寫法小修的 fuzz 與不變量測試。
對象：summary_utils.clean_live_segment (latin-comma)；hailo_whisper.engine._pause_noise／postprocess_transcript (pause-accent)；
      yue_colloquial.fix_for_language + summary_utils.tidy_live_transcript (fallback-jako)。
第一段 (9aed413)：產生器、舊版對照 (_old_*)、(b) 中日韓字旁邊、(c) 沒有 À–ɏ 字母時和舊版逐字相同。
第二段 (base ea167e4)：(a) 拉丁文字語系隨機句、(d) engine 停頓雜訊／postprocess_transcript、(e) fallback-jako。(f) 突變在報告。
和 PC 的 tests/test_latin_comma*.py 的差別：它們是固定例子；這裡是固定種子隨機句＋獨立算出的期望值＋舊版對照＋À–ɏ 全範圍逐字元。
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
        if after == "-":                             # 負號 (12-18)：看負號後面的數字 (「price, -5」兩邊都算字母數字)
            nxt = t[m.end() + 1:m.end() + 3].lstrip(".")
            after = nxt[:1] if nxt[:1].isdecimal() else after
        if before.isascii() and before.isalnum() and after.isascii() and after.isalnum():
            return ", " if "," in run else (" - " if "-" in run else " ")
        lang = su.script_join_lang(t, language)
        if lang in ("ko", "ar"):
            return ", " if "," in run else " "
        if lang == "ja":
            return "、"
        return "，"

    t = re.sub(r"(?:[,\s]|-(?!\d|\.\d)){2,}", _sep, t)     # 12-18：負號接數字不算分隔 (對照組同步)
    # 12-18 P208 B1：產品開頭去標點的集合加了「、」(開頭的「、」在任何語系都沒有意義)；對照組跟著加，其他照 9aed413
    t = re.sub(r"^(?:[\s,，。、]|\.{2,}|-(?!\d|\.\d)|\.(?!\d))+", "", t)     # 12-18：開頭「-」「.」接數字時不去 (負數、小數)；對照組同步
    return re.sub(r"[\s\-]+$", "", t)


# ---------------------------------------------------------------- (c) 沒有 À–ɏ 字母：zh、en 和舊版逐字相同
def _c_cases(salt):
    rng = random.Random(SEED + salt)
    alphabets = [ASCII_ALNUM, HAN, LATIN_SYM, HANGUL, KANA, ARABIC, ".。!?，、"]
    return [_sentence(rng, alphabets, 1, 9) for _ in range(N)]


@pytest.mark.parametrize("lang", ["zh", "en"])
@pytest.mark.parametrize("text", _c_cases(1), ids=[f"c{i}" for i in range(N)])
def test_c_no_accent_zh_en_same_as_old(lang, text):
    # 12-18 P208 B2：en 明確時改照拉丁語系規則 (「10%, , then」原本變「10%，then」)→ en 和 fr 相同；zh 照舊和 9aed413 相同
    if lang == "en":
        assert su.clean_live_segment(text, "en") == su.clean_live_segment(text, "fr")
    else:
        assert su.clean_live_segment(text, lang) == _old_clean_live_segment(text, lang)


def test_c_no_accent_fixed_cases_same_as_old():
    cases = ["Okay, let's go", "Okay,let's", "a, b", "a ,b", "3, 500", "hello - world", "好的, 我們", "好的,, 我們", "x,  y",
             "A, 中", "中, A", "foo,\tbar", "¿Qué, ¡hola", "a × , b", "price $, 5", "a ÷, b", ",,Hello, there,,", " - Hello"]
    for t in cases:
        assert su.clean_live_segment(t, "zh") == _old_clean_live_segment(t, "zh"), t
        assert su.clean_live_segment(t, "en") == su.clean_live_segment(t, "fr"), t      # 12-18 P208 B2：en 照拉丁語系規則


def test_c_latin_ascii_comma_fixed_behavior():
    assert su.clean_live_segment("Okay, let's", "en") == "Okay, let's"
    assert su.clean_live_segment("Okay, let's", "zh") == "Okay, let's"
    assert su.clean_live_segment("a ×, b", "zh") == _old_clean_live_segment("a ×, b", "zh")      # × 不是字母，zh 照舊
    assert su.clean_live_segment("a ×, b", "en") == "a ×, b"          # 12-18 P208 B2：en 照拉丁語系規則 (一邊是字母、另一邊不是中日韓字 → 半形)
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
        if run.endswith("-") and b_start.isdecimal():      # 12-18：「-」緊接數字是負號，不是這題的分隔
            continue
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



# ---------------------------------------------------------------- (a) 拉丁文字語系 fr es ms de it pt id 的隨機句
LATIN_LANGS = ["fr", "es", "ms", "de", "it", "pt", "id", "en"]      # 12-18 P208 B2／B3：en 也照拉丁語系規則
LEAD_SYM = "¿¡$€£(\"'"
TAIL_SYM = "$%€£)\"'?!…°"


def _latin_word(rng):
    core = _pick(rng, ASCII_ALNUM + ACCENT, 1, 5)
    # 核心頭尾一定是拉丁字母數字
    core = rng.choice(ASCII_ALNUM + ACCENT) + core + rng.choice(ASCII_ALNUM + ACCENT)
    lead = rng.choice(LEAD_SYM) if rng.random() < 0.25 else ""
    tail = rng.choice(TAIL_SYM) if rng.random() < 0.25 else ""
    return lead, core, tail


def _a_case(rng):
    """回傳 (輸入, 期望輸出)：期望值由「這一段兩邊有沒有拉丁字母數字」獨立算出，不呼叫產品。
    詞和詞之間的分隔：長度 >= 2 的 [,-空白] 會被處理 (含逗號→", "，含連字號→" - "，其餘→" ")；長度 1 原樣。
    一邊是符號的接縫，另一邊一定是字母數字 (拉丁文字語系：一邊是拉丁字母、另一邊不是 CJK 就用半形)。"""
    words = [_latin_word(rng) for _ in range(rng.randint(2, 7))]
    src, want = "", ""
    for i, (lead, core, tail) in enumerate(words):
        if i:
            sep = rng.choice(SEPS + [" ", ",", "-"])
            prev_tail = words[i - 1][2]
            if prev_tail and lead:                       # 兩邊都是符號：沒有拉丁字母數字 → 會變「，」；避開
                lead = ""
                words[i] = ("", core, tail)
            src += sep
            neg = sep.endswith("-") and ((lead + core + tail)[:1].isdecimal() or ((lead + core + tail)[:1] == "." and (lead + core + tail)[1:2].isdecimal()))   # 12-18：「-」緊接數字／小數點是負號，不算分隔
            eff = sep[:-1] if neg else sep
            if len(eff) < 2:
                want += eff
            elif "," in eff:
                want += ", "
            elif "-" in eff:
                want += " - "
            else:
                want += " "
            if neg:
                want += "-"
        src += lead + core + tail
        want += lead + core + tail
    return src, want


def _a_cases(salt):
    rng = random.Random(SEED + salt)
    return [_a_case(rng) for _ in range(N)]


@pytest.mark.parametrize("lang", LATIN_LANGS)
@pytest.mark.parametrize("case", _a_cases(3), ids=[f"a{i}" for i in range(N)])
def test_a_latin_langs_halfwidth_idempotent(lang, case):
    src, want = case
    out = su.clean_live_segment(src, lang)
    assert "，" not in out
    assert out == want
    assert su.clean_live_segment(out, lang) == out


@pytest.mark.parametrize("case", _a_cases(4)[:100], ids=[f"a2_{i}" for i in range(100)])
def test_a_en_zh_auto_same_text_only_halfwidth_when_both_ascii(case):
    """en／zh／auto／"" 不在拉丁文字語系表：只有兩邊都是 (拉丁) 字母數字才半形。符號貼著逗號的接縫，用舊版寫法會變「，」。"""
    src, _ = case
    for lang in ("en", "zh", "auto", ""):
        out = su.clean_live_segment(src, lang)
        assert su.clean_live_segment(out, lang) == out


def test_a_symbol_side_depends_on_language():
    for lang in LATIN_LANGS:
        assert su.clean_live_segment("on absorbe les 10$, on ne peut pas", lang) == "on absorbe les 10$, on ne peut pas"
        assert su.clean_live_segment("Él dijo: sí, ¿vamos? También, ñandú", lang) == "Él dijo: sí, ¿vamos? También, ñandú"
        assert su.clean_live_segment("sí, ¿vamos", lang) == "sí, ¿vamos"
        assert su.clean_live_segment("$, %", lang) == "$，%"                   # 兩邊都不是字母：不論語系都「，」
    for lang in ("zh", "auto", ""):                                             # 不在表裡：符號旁邊照舊「，」(12-18 P208 B2 起 en 照拉丁語系規則，見 LATIN_LANGS 迴圈)
        assert su.clean_live_segment("on absorbe les 10$, on ne peut pas", lang) == "on absorbe les 10$，on ne peut pas"
        assert su.clean_live_segment("sí, ¿vamos", lang) == "sí，¿vamos"


def test_a_cjk_neighbours_in_latin_langs():
    """一邊是拉丁字母、另一邊是中日韓字 (含全形標點、諺文)：不算半形。"""
    for lang in LATIN_LANGS:
        for t, want in [("é, 가", "é，가"), ("가, é", "가，é"), ("é, 我", "é，我"), ("我, é", "我，é"),
                        ("é, 。", "é，。"), ("é, あ", "é，あ")]:
            if su.script_join_lang(t, lang) == "":
                assert su.clean_live_segment(t, lang) == want, (lang, t)


def test_a_latin_alnum_full_range():
    """À–ɏ (U+00C0–U+024F) 逐字元：是字母才算；× ÷ 不算。範圍外 (U+00BF ¿、U+0250 ɐ) 不算。"""
    for cp in range(0xC0, 0x250):
        c = chr(cp)
        assert su._latin_alnum(c) == c.isalpha(), hex(cp)
    assert not su._latin_alnum(chr(0xBF)) and not su._latin_alnum(chr(0x250)) and not su._latin_alnum(chr(0xAA) + "x")
    for c in ASCII_ALNUM:
        assert su._latin_alnum(c)
    for c in " ,-.$%¿¡×÷我가あ，":
        assert not su._latin_alnum(c)
    for c in ACCENT:
        assert su._latin_alnum(c)


def test_a_accent_both_sides_any_lang_random():
    """兩邊都是 (含重音) 拉丁字母數字：任何語系都半形。"""
    rng = random.Random(SEED + 5)
    for _ in range(N):
        a = _pick(rng, ASCII_ALNUM + ACCENT, 1, 5)
        b = _pick(rng, ASCII_ALNUM + ACCENT, 1, 5)
        sep = rng.choice([", ", ",,", " ,", ", ,", " , "])
        for lang in ("zh", "en", "auto", "", "fr", "es", "ms"):
            assert su.clean_live_segment(a + sep + b, lang) == a + ", " + b


def test_a_ko_ar_ja_branches_unchanged_by_latin_rule():
    """拉丁規則不能搶走 ko／ar／ja 的寫法：韓文、阿拉伯文半形、日文「、」。(P185 的範圍，這裡只確認新規則沒蓋掉)"""
    rng = random.Random(SEED + 10)
    for _ in range(N):
        a, b = _pick(rng, HANGUL, 1, 4), _pick(rng, HANGUL + ASCII_ALNUM, 1, 4)
        for lang in ("ko", "auto", ""):
            assert su.clean_live_segment(a + ", " + b, lang) == a + ", " + b
            assert su.clean_live_segment(a + ",, " + b, lang) == a + ", " + b
        c, d = _pick(rng, ARABIC, 1, 4), _pick(rng, ARABIC + ASCII_ALNUM, 1, 4)
        assert su.clean_live_segment(c + ", " + d, "ar") == c + ", " + d
        e, f = _pick(rng, KANA, 1, 4), _pick(rng, KANA, 1, 4)
        assert su.clean_live_segment(e + ", " + f, "ja") == e + "、" + f
    # 有諺文、一邊是重音字母：ko 還是半形；語系 fr 又有諺文的混合句：不是 CJK 的接縫仍半形
    assert su.clean_live_segment("네 é, 그럼", "ko") == "네 é, 그럼"
    assert su.clean_live_segment("é, ü", "ko") == "é, ü"


# ---------------------------------------------------------------- 補測試 (mac dr 抽查)：全形字 (＀-￯) 也算 CJK 那一側
FULLWIDTH = "０１２３４５６７８９ＡＢＣａｂｃ（）［］＄％＆＋"      # 全形數字、全形英文字母、全形括號與符號 (U+FF00–FFEF)
FW_LANGS = ["fr", "es", "ms", "de", "it", "pt", "id"]


@pytest.mark.parametrize("lang", FW_LANGS)
@pytest.mark.parametrize("text, want", [
    ("là, １２", "là，１２"),          # 全形數字
    ("sí, （ok）", "sí，（ok）"),       # 全形括號
    ("café, ＡＢＣ", "café，ＡＢＣ"),    # 全形英文字母
    ("ok, ａｂ", "ok，ａｂ"),
    ("１２, là", "１２，là"),           # 全形在左邊
    ("（ok）, sí", "（ok），sí"),
    ("ＡＢＣ, ñandú", "ＡＢＣ，ñandú"),
    ("de, ％", "de，％"),
], ids=["fw_digit", "fw_paren", "fw_alpha", "fw_alpha2", "fw_digit_l", "fw_paren_l", "fw_alpha_l", "fw_sym"])
def test_fullwidth_side_uses_fullwidth_comma(lang, text, want):
    assert su.clean_live_segment(text, lang) == want
    assert su.clean_live_segment(want, lang) == want


def _fw_cases(salt):
    rng = random.Random(SEED + salt)
    out = []
    for _ in range(N):
        a_pre = _pick(rng, ASCII_ALNUM + ACCENT, 0, 4)
        b_post = _pick(rng, ASCII_ALNUM + ACCENT, 0, 4)
        side = rng.choice(["left", "right", "both"])
        a_end = rng.choice(FULLWIDTH) if side in ("left", "both") else rng.choice(ASCII_ALNUM + ACCENT)
        b_start = rng.choice(FULLWIDTH) if side in ("right", "both") else rng.choice(ASCII_ALNUM + ACCENT)
        out.append((a_pre + a_end, rng.choice([", ", ",,", " ,", ", ,", " , ", "- ,", ",  "]), b_start + b_post))
    return out


@pytest.mark.parametrize("lang", ["fr", "es", "ms"])
@pytest.mark.parametrize("case", _fw_cases(11), ids=[f"fw{i}" for i in range(N)])
def test_fullwidth_random(lang, case):
    a, run, b = case
    out = su.clean_live_segment(a + run + b, lang)
    assert out == a + "，" + b
    assert su.clean_live_segment(out, lang) == out


# ---------------------------------------------------------------- (d) engine._pause_noise／postprocess_transcript
from hailo_whisper import engine  # noqa: E402

_PAUSE_RE = re.compile(r"([,\-\s]{2,})+")
HANGUL_ALPHA = "가나다라마바사아자차카타파하"


def _expected_pause(s):
    """規則 (獨立寫)：單獨一個「, 」且前一字是 ASCII 字母數字、諺文、阿拉伯字母、À–ɏ 的字母 → 原樣；其餘「，」。"""
    out, pos = [], 0
    for m in _PAUSE_RE.finditer(s):
        prev = s[m.start() - 1] if m.start() else ""
        keep = (m.group(0) == ", " and prev != "" and
                ((ord(prev) < 128 and prev.isalnum()) or "가" <= prev <= "힣" or "ؠ" <= prev <= "ي"
                 or (0xC0 <= ord(prev) <= 0x24F and prev.isalpha())))
        out.append(s[pos:m.start()])
        out.append(m.group(0) if keep else "，")
        pos = m.end()
    out.append(s[pos:])
    return "".join(out)


def _gen_pause(rng):
    parts = []
    for _ in range(rng.randint(1, 8)):
        parts.append(_pick(rng, rng.choice([ASCII_ALNUM, ACCENT, LATIN_SYM, HAN, HANGUL_ALPHA, ARABIC, "，。"]), 1, 4))
        parts.append(rng.choice([", ", ", ", ", ", ",", "  ", " , ", "- ", ",,", ", - ", " ", ""]))
    return "".join(parts)


def _pause_cases(salt):
    rng = random.Random(SEED + salt)
    return [_gen_pause(rng) for _ in range(N)]


@pytest.mark.parametrize("t", _pause_cases(6), ids=[f"d{i}" for i in range(N)])
def test_d_pause_noise_rule(t):
    assert _PAUSE_RE.sub(engine._pause_noise, t) == _expected_pause(t)


def test_d_pause_noise_every_char_in_latin_range():
    """À–ɏ 逐字元：是字母 → 保留「, 」；× ÷ 這類非字母 → 「，」。"""
    for cp in range(0xB0, 0x250):
        c = chr(cp)
        got = _PAUSE_RE.sub(engine._pause_noise, "x" + c + ", y")
        if 0xC0 <= cp <= 0x24F and c.isalpha():
            assert got == "x" + c + ", y", hex(cp)
        else:
            assert got == "x" + c + "，y", hex(cp)


def test_d_pause_noise_fixed():
    f = lambda s: _PAUSE_RE.sub(engine._pause_noise, s)       # noqa: E731
    assert f("Là, c'est") == "Là, c'est"
    assert f("3 ×, 2") == "3 ×，2"
    assert f("3 ÷, 2") == "3 ÷，2"
    assert f("¿, x") == "¿，x"
    assert f("Là,  c'est") == "Là，c'est"      # 兩個空白不是單獨的「, 」
    assert f("我們, 今天") == "我們，今天"
    assert f("네, 그럼") == "네, 그럼"


def _pp_cases(salt):
    rng = random.Random(SEED + salt)
    out = []
    for _ in range(N):
        n = rng.randint(1, 4)
        out.append("".join(_pick(rng, ASCII_ALNUM + ACCENT, 1, 4) + rng.choice([", ", ", ", "，", " "]) for _ in range(n)).strip())
    return out


@pytest.mark.parametrize("t", _pp_cases(7), ids=[f"dp{i}" for i in range(N)])
def test_d_postprocess_accent_random_short(t):
    """短句 (少於 20 個 ASCII 字母、沒有中文)：重音字母或 ASCII 後面的「, 」留半形；做兩次結果相同。"""
    out = engine.postprocess_transcript(t, "fr")
    assert out == engine.postprocess_transcript(out, "fr")
    for m in re.finditer(r"([^\s,，]), (?=\S)", t):
        if m.group(1).isascii() or (0xC0 <= ord(m.group(1)) <= 0x24F and m.group(1).isalpha()):
            assert m.group(0) in out or "，" not in out, (t, out)


def test_d_postprocess_fixed():
    for raw, lang in [("Là, c'est bon.", "fr"), ("Sí, ¿vamos?", "es"), ("Oui, ça va.", "fr"), ("Là, c'est bon.", None)]:
        out = engine.postprocess_transcript(raw, lang)
        assert out == raw and engine.postprocess_transcript(out, lang) == out
    for raw in ("3 ×, 2 是", "3 ÷, 2 是", "好的, 我們開始"):
        out = engine.postprocess_transcript(raw, None)
        assert "，" in out and engine.postprocess_transcript(out, None) == out


# ---------------------------------------------------------------- (e) fallback-jako
import ast  # noqa: E402
import yue_colloquial as yc  # noqa: E402

JA_A = "今日会議議題研修台湾工場最初新旧製品開発報告来週予定確認時間"
JA_H = "あいうえおかきくけこさしすせそたちつてとなにぬねのはひふへほまみむめも"
JA_K = "アイウエオカキクケコサシスセソタチツテト"
JA_SENT_END = ["ます", "です", "ました", "でした", "ません", "ください", "ましょう"]
KO_A = "가나다라마바사아자차카타파하오늘은시작하겠습니다네그럼주간회의를"


def _ja_text(rng):
    out = ""
    for _ in range(rng.randint(2, 10)):
        out += _pick(rng, JA_A + JA_H + JA_K, 1, 6) + rng.choice(JA_SENT_END + [""])
        out += rng.choice(["", " ", "  ", "　", "、", "。", "， ", ", ", "\n", "。 ", "、 "])
    return out


def _ko_text(rng):
    out = ""
    for _ in range(rng.randint(2, 10)):
        out += _pick(rng, KO_A, 1, 6) + rng.choice(["", " ", ",", ".", "?", "!", ", ", "...", "\n", "。", "，"])
    return out


def _e_cases(salt, gen):
    rng = random.Random(SEED + salt)
    return [gen(rng) for _ in range(N)]


@pytest.mark.parametrize("t", _e_cases(8, _ja_text), ids=[f"ja{i}" for i in range(N)])
def test_e_ja_fix_idempotent_and_tidy_stable(t):
    fixed = yc.fix_for_language(t, "ja")
    assert yc.fix_for_language(fixed, "ja") == fixed
    tidy = su.tidy_live_transcript(fixed)
    assert yc.fix_for_language(tidy, "ja") == tidy
    assert su.tidy_live_transcript(tidy) == tidy


@pytest.mark.parametrize("t", _e_cases(9, _ko_text), ids=[f"ko{i}" for i in range(N)])
def test_e_ko_fix_idempotent_and_tidy_stable(t):
    fixed = yc.fix_for_language(t, "ko")
    assert yc.fix_for_language(fixed, "ko") == fixed
    tidy = su.tidy_live_transcript(fixed)
    assert yc.fix_for_language(tidy, "ko") == tidy
    assert su.tidy_live_transcript(tidy) == tidy


def test_e_fix_for_language_ja_ko_fixed():
    assert yc.fix_for_language("今日は 会議 です", "ja") == "今日は会議です"
    assert yc.fix_for_language("네,그럼 시작하겠습니다.다음", "ko") == "네, 그럼 시작하겠습니다. 다음"
    assert yc.fix_for_language("", "ja") == "" and yc.fix_for_language("", "ko") == ""
    for lang in ("zh", "en"):
        assert yc.fix_for_language("今日は 会議 です", lang) == "今日は 会議 です"


def test_e_meeting_minutes_wires_fallback_ja_ko():
    """meeting_minutes 的母帶保底那段：asr_lang 是 ja／ko 時呼叫 yue_colloquial.fix_for_language (沒辦法在 Mac 跑整個工作，只用 ast 看接線)。"""
    path = os.path.join(_HERE, "..", "code_dispatcher", "meeting_minutes.py")
    with open(path, encoding="utf-8") as f:
        tree = ast.parse(f.read())
    imported = any(isinstance(n, ast.ImportFrom) and n.module == "yue_colloquial"
                   and any(a.name == "fix_for_language" and a.asname == "yue_colloquial_fix_for_language" for a in n.names)
                   for n in ast.walk(tree))
    assert imported
    hits = []
    for n in ast.walk(tree):
        if isinstance(n, ast.If) and isinstance(n.test, ast.Compare) and isinstance(n.test.left, ast.Name) and n.test.left.id == "asr_lang" \
                and isinstance(n.test.ops[0], ast.In) and isinstance(n.test.comparators[0], (ast.Tuple, ast.List)):
            langs = {c.value for c in n.test.comparators[0].elts if isinstance(c, ast.Constant)}
            calls = [c for b in n.body for c in ast.walk(b) if isinstance(c, ast.Call) and getattr(c.func, "id", "") == "yue_colloquial_fix_for_language"]
            if langs == {"ja", "ko"} and calls:
                hits.append(n)
    assert len(hits) == 1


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

