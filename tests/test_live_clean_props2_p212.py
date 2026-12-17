"""P212（2026-12-18 localnote@mac）：即時稿清理第二輪性質 fuzz，對準 12-18 改的負號／小數、刪節號、拉丁接縫。
只讀 code_dispatcher/summary_utils.py，不改產品程式；不 import 產品的 regex，預期函式逐字元掃描、自己寫。
測試不呼叫 git、不連網路。未在 Windows／Pi 驗證 (純字串函式)；未用真實資料驗證 (Mac 上沒有 e2e 逐字稿)。

和 P208 (tests/test_live_clean_props_p208.py) 的差別：P208 是 9 個語系的通用性質 (字詞為主、數字少)，以及 review3／review4 的逐例；
這裡的產生器以數字為主：ASCII／阿拉伯－印度數字 (٠–٩)／全形數字、負數、小數、百分比、千分位、貨幣、時間 10:30、範圍 3-5、日期 2024-12-18、
刪節號，並且把 clean_live_segment、live_join_sep 整條規則寫成獨立的預期函式，逐例比對 (不只檢查「屬於某個集合」)。

規則出處 (C＝commit 說明，D＝docstring／註解，T＝現有測試)：
  C1 d09be49 第 1 點：連續分隔裡「負號後面接數字／小數點時不算分隔；分隔後面是負數時看負號後的數字決定全形／半形」
     (「price, , -5」en／zh 都是「price, -5」)；開頭「- -5」不再變「5」。
  C2 d09be49 第 2 點：開頭去標點時「連續兩個以上的點 (刪節號) 整段去」(「...5 people」→「5 people」)。
  C3 ecac17d 第 1 點：開頭去標點，「-」後面不是數字／小數點、「.」後面不是數字才去；「- 」(Whisper 換人講話)、「-今日は」照舊去。
  C4 66e7480＋ecac17d 第 2 點＋d09be49 第 3 點：live_join_sep 語系明確是 en／fr es ms de it pt id、兩段都沒有中日韓字 → 英文規則
     (" " 或 ", ")；後段開頭是標點回空字串，但「.」接數字 (小數) 照補「, 」。
  C5 d09be49：貨幣符號前的負號 (「-€5」) 照舊去 (設計，T：test_review4_minus_decimal_boundaries)。
  D1 clean_live_segment docstring：去亂碼字元 (U+FFFD)、連續的逗號／破折號／空白收成一個、去掉頭尾的標點；兩邊都是英文字母或數字保留英文標點。
  D2 summary_utils 12-15 註解：拉丁語系明確時一邊是拉丁字母、另一邊不是中日韓字就用半形；_latin_alnum＝ASCII 字母數字或 À–ɏ 的字母。
  D3 clean_live_segment 註解：韓文、阿拉伯文用半形逗號；日文「、」。D4 script_join_lang docstring：auto 時諺文→ko、阿拉伯字母→ar、日文句子→ja。
  D5 live_join_sep docstring＋11-23 註解 (P208 已逐條測，這裡只在預期函式裡照寫)。
  「數字」：Python str 的 regex「\\d」就是 Unicode Nd，等於 str.isdecimal()，所以 ٥、５ 都算數字 (預期函式用 isdecimal)。
  中日韓字的範圍 (U+3000–U+9FFF、諺文、U+FF00–U+FFEF) 照 D2 的實作說明；全形數字落在這個範圍裡 (設計，見報告)。

性質：
  Q1 clean == 獨立預期 (9 語系 × 明確／auto)。Q2 live_join_sep == 獨立預期 (同上，後段開頭常是 .5、-5、٥、５、$5)。
  Q3 冪等。Q4 Unicode L／N 序列不變 (只動標點與空白)。
  Q5 負號與小數點留在數字前：「-<數字>」「-.<數字>」的個數不變；「.<數字>」(前一字不是「.」) 的個數不變。
  Q6 不帶空白的 3-5、2024-12-18、10:30、1,000、貨幣、百分比 (含阿拉伯－印度、全形數字) 單獨或夾在字詞中間，清理前後一樣。

找到的產品 bug (strict xfail，最小例子見 test_bug1_*)：
  B1 開頭的「-」後面是「.」但不是小數 (「-...我們開始」「-. Hello」) 整段開頭都不去：clean("-...我們開始") == "-...我們開始"，
     同樣是換人講話的「- ...我們開始」會變「我們開始」。C3 說「-」後面不是數字／小數點才去；「-...」不是小數點。
     同一個原因：段中間「我們 -... 好」的「 -」也不算分隔 (只寫進報告，沒有 xfail：段中間怎樣才對 C1 沒寫清楚)。
  Q1 的 fuzz 排除「-」接「.」而後面不是數字的例子 (B1 同一類)，排除數寫在斷言訊息裡。
"""
import os
import random
import unicodedata

import pytest

import summary_utils as su

N = 300
SEED = 20261218_212
LANGS = ("zh", "yue", "ja", "ko", "ar", "en", "fr", "es", "ms")
LATIN_JOIN = ("fr", "es", "ms", "de", "it", "pt", "id", "en")      # C4 / D2


@pytest.fixture(autouse=True)
def _clear_pi5_env(monkeypatch):
    for k in list(os.environ):
        if k.startswith("PI5_"):
            monkeypatch.delenv(k, raising=False)


# ================================================================ 獨立預期函式 (逐字元，不用 regex)
def _dec(s):
    return bool(s) and s.isdecimal()


def _lat(c):
    """D2：ASCII 字母數字，或 À–ɏ 的字母。"""
    if not c:
        return False
    if c.isascii():
        return c.isalnum()
    return "À" <= c <= "ɏ" and c.isalpha()


def _cjk(c):
    return bool(c) and ("　" <= c <= "鿿" or "가" <= c <= "힣" or "＀" <= c <= "￯")


def _script(text, language):
    """D4。日文句子用產品的 is_japanese_sentence (判語系不是這題的對象)。"""
    if language in ("ja", "ko", "ar"):
        return language
    if language not in ("", "auto"):
        return ""
    if any("가" <= c <= "힣" for c in text):
        return "ko"
    if any("؀" <= c <= "ۿ" for c in text):
        return "ar"
    return "ja" if su.is_japanese_sentence(text) else ""


def _minus_before_number(t, i):
    """C1／C3：t[i] 是「-」，後面是數字，或「.」再接數字 (負號)。"""
    return t[i] == "-" and (_dec(t[i + 1:i + 2]) or (t[i + 1:i + 2] == "." and _dec(t[i + 2:i + 3])))


def _sep_char(t, i):
    """D1 連續分隔的字元：逗號、空白、不是負號的「-」。"""
    c = t[i]
    return c == "," or c.isspace() or (c == "-" and not _minus_before_number(t, i))


def _run_repl(t, s, e, language):
    run = t[s:e]
    before = t[s - 1] if s else ""
    after = t[e] if e < len(t) else ""
    if after == "-":                       # C1：分隔後面是負數，看負號後的數字
        k = e + 1 + (t[e + 1:e + 2] == ".")
        if _dec(t[k:k + 1]):
            after = t[k]
    half = ", " if "," in run else (" - " if "-" in run else " ")
    if _lat(before) and _lat(after):
        return half
    if language in LATIN_JOIN and (_lat(before) or _lat(after)) and not _cjk(before) and not _cjk(after):
        return half
    sl = _script(t, language)
    if sl in ("ko", "ar"):
        return ", " if "," in run else " "
    return "、" if sl == "ja" else "，"


def expect_clean(text, language=""):
    t = (text or "").strip().replace("�", "")
    out, i, n = [], 0, len(t)
    while i < n:
        if _sep_char(t, i):
            j = i
            while j < n and _sep_char(t, j):
                j += 1
            out.append(_run_repl(t, i, j, language) if j - i >= 2 else t[i:j])
            i = j
        else:
            out.append(t[i])
            i += 1
    t = "".join(out)
    i = 0                                   # 開頭去標點 (C2、C3、P208 B1 修正後的「、」)
    while i < len(t):
        c = t[i]
        if c.isspace() or c in ",，。、":
            i += 1
        elif c == ".":
            j = i
            while j < len(t) and t[j] == ".":
                j += 1
            if j - i >= 2:
                i = j
            elif _dec(t[i + 1:i + 2]):
                break
            else:
                i += 1
        elif c == "-" and not _minus_before_number(t, i):
            i += 1
        else:
            break
    t = t[i:]
    j = len(t)                              # 結尾去空白與「-」
    while j and (t[j - 1].isspace() or t[j - 1] == "-"):
        j -= 1
    return t[:j]


JA_END = ("ます", "です", "ました", "でした", "ません", "ください", "ましょう")


def expect_join(p, c, language=""):
    sl = _script(p + c, language)
    if sl in ("ko", "ar"):
        return "" if p.endswith((" ", "\n")) else " "
    if sl == "ja":
        if p.endswith(tuple("。！？、!?")):
            return ""
        return "。" if p.endswith(JA_END) else "、"
    if p.endswith(tuple("。！？")):
        return ""
    if language in LATIN_JOIN and p and c and not any(map(_cjk, p)) and not any(map(_cjk, c)):
        if c[0] in ".,!?;:…" and not (c[0] == "." and _dec(c[1:2])):       # C4：「.5」是小數，照補
            return ""
        return " " if p.endswith(tuple(".!?…;:,")) else ", "
    if any(x.isascii() and x.isalpha() for x in p) and any(x.isascii() and x.isalpha() for x in c):
        return " " if p.endswith(tuple(".!?…;:,")) else ", "
    if p.endswith(tuple("，、；：,;:")):
        return ""
    return " " if p.endswith(tuple("!?.…")) else "，"


def _b1_family(text):
    """B1 同一類：「-」後面是「.」但「.」後面不是數字 (含刪節號接數字「-..5」)。Q1 fuzz 排除。"""
    t = (text or "").strip().replace("�", "")
    return any(t[i] == "-" and t[i + 1:i + 2] == "." and not _dec(t[i + 2:i + 3]) for i in range(len(t)))


# ================================================================ 產生器 (數字為主)
DIGITS = {"ascii": "0123456789", "arabic": "٠١٢٣٤٥٦٧٨٩", "full": "０１２３４５６７８９"}
WORDS = {
    "zh": ["溫度", "價格", "會議", "預算", "開始", "我們", "大約", "人數", "下降", "時間"],
    "yue": ["溫度", "價錢", "我哋", "開會", "嘅", "大概", "啲人", "跌咗", "時間", "係"],
    "ja": ["今日は", "気温が", "価格は", "会議を", "始めます", "約", "人です", "下がりました", "時間です", "予算は"],
    "ko": ["오늘은", "온도는", "가격은", "회의를", "시작합니다", "약", "명입니다", "내려갔습니다", "시간은", "예산은"],
    "ar": ["اليوم", "درجة", "السعر", "الاجتماع", "نبدأ", "حوالي", "شخص", "انخفض", "الوقت", "الميزانية"],
    "en": ["the", "price", "was", "about", "people", "change", "rate", "meeting", "starts", "Okay"],
    "fr": ["le", "prix", "était", "environ", "personnes", "à", "réunion", "ça", "commence", "déjà"],
    "es": ["el", "precio", "fue", "unos", "personas", "año", "reunión", "¿vamos", "sí", "también"],
    "ms": ["harga", "ialah", "kira-kira", "orang", "mesyuarat", "bermula", "suhu", "kadar", "baik", "kita"],
}
DIGIT_SET = {"ar": ("ascii", "arabic"), "zh": ("ascii", "full"), "yue": ("ascii", "full"), "ja": ("ascii", "full"),
             "ko": ("ascii", "full")}
CUR = ["$", "€", "£", "¥", "NT$", "₩", "RM", "US$"]
SEP1 = [" ", " ", " ", ",", "-"]
SEPN = ["  ", ", ", ", , ", " , ", " - ", "- ", "-- ", " --", ",,", "\t", "　 ", " -  "]
LEAD = ["", "", "", "- ", "...", "..", ". ", "-- ", ", ", "  ", "…", "- - ", "、", "-, "]
TRAIL = ["", "", " -", "...", " ", ",", "-", "。"]


def _n(rng, ds, lo=1, hi=4):
    return "".join(rng.choice(ds) for _ in range(rng.randint(lo, hi)))


def _number(rng, lang):
    ds = DIGITS[rng.choice(DIGIT_SET.get(lang, ("ascii",)))]
    k = rng.randrange(14)
    if k == 0:
        return "-" + _n(rng, ds)
    if k == 1:
        return _n(rng, ds) + "." + _n(rng, ds, 1, 2)
    if k == 2:
        return "-" + _n(rng, ds) + "." + _n(rng, ds, 1, 2)
    if k == 3:
        return rng.choice(["", "-"]) + "." + _n(rng, ds, 1, 2)
    if k == 4:
        return rng.choice(["", "-"]) + _n(rng, ds, 1, 3) + "%"
    if k == 5:
        return _n(rng, ds, 1, 3) + "".join("," + _n(rng, ds, 3, 3) for _ in range(rng.randint(1, 2)))
    if k == 6:
        c = rng.choice(CUR)
        v = _n(rng, ds) + rng.choice(["", "." + _n(rng, ds, 2, 2)])
        return c + v if rng.random() < 0.7 else v + c
    if k == 7:
        return _n(rng, ds, 1, 2) + ":" + _n(rng, ds, 2, 2)
    if k == 8:
        return _n(rng, ds, 1, 2) + "-" + _n(rng, ds, 1, 2)
    if k == 9:
        return _n(rng, ds, 4, 4) + "-" + _n(rng, ds, 2, 2) + "-" + _n(rng, ds, 2, 2)
    if k == 10:
        return "..." + _n(rng, ds)
    if k == 11:
        return "−" + _n(rng, ds)                     # U+2212：docstring 沒寫，只要求冪等、L／N 不變
    return _n(rng, ds)


def _token(rng, lang):
    return _number(rng, lang) if rng.random() < 0.5 else rng.choice(WORDS[lang])


def _segment(rng, lang):
    parts = [_token(rng, lang)]
    for _ in range(rng.randint(1, 5)):
        r = rng.random()
        if r < 0.45:
            parts.append(rng.choice(SEP1))
        elif r < 0.9:
            parts.append(rng.choice(SEPN))
        elif r < 0.95:
            parts.append(rng.choice(["...", "…", "。", "，"]))
        else:
            parts.append("�")
        parts.append(_token(rng, lang))
    return rng.choice(LEAD) + "".join(parts) + rng.choice(TRAIL)


def _cases(lang, salt, n=N):
    rng = random.Random(f"{SEED}-{lang}-{salt}")
    return [_segment(rng, lang) for _ in range(n)]


def _language(lang, mode):
    return lang if mode == "explicit" else "auto"


MODES = ["explicit", "auto"]


# ================================================================ Q1／Q2 和獨立預期逐例相同
@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("lang", LANGS)
def test_q1_clean_matches_independent_expectation(lang, mode):
    language = _language(lang, mode)
    bad, skipped = [], 0
    for x in _cases(lang, 1):
        if _b1_family(x):
            skipped += 1
            continue
        got, want = su.clean_live_segment(x, language), expect_clean(x, language)
        if got != want:
            bad.append((x, got, want))
    assert skipped < N // 5, skipped
    assert not bad, (len(bad), skipped, bad[:5])


def _chunks(lang, salt, language):
    out = []
    for x in _cases(lang, salt, n=N * 2):
        y = su.clean_live_segment(x, language)
        if y:
            out.append(y)
    return out


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("lang", LANGS)
def test_q2_join_matches_independent_expectation(lang, mode):
    language = _language(lang, mode)
    ch = _chunks(lang, 2, language)
    pairs = list(zip(ch[::2], ch[1::2]))
    assert len(pairs) > N // 2
    starts = sum(1 for _, c in pairs if c[0] in "-.٠١٢٣٤٥٦٧٨٩０１２３４５６７８９$€£¥")
    assert starts > len(pairs) // 10, starts          # 後段開頭是負號／小數／非 ASCII 數字／貨幣的例子要夠多
    bad = [(p, c, su.live_join_sep(p, c, language), expect_join(p, c, language))
           for p, c in pairs if su.live_join_sep(p, c, language) != expect_join(p, c, language)]
    assert not bad, (len(bad), bad[:5])


# ================================================================ Q3 冪等、Q4 L／N 不變、Q5 負號／小數點留在數字前
@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("lang", LANGS)
def test_q3_idempotent(lang, mode):
    language = _language(lang, mode)
    bad = []
    for x in _cases(lang, 3):
        once = su.clean_live_segment(x, language)
        if su.clean_live_segment(once, language) != once:
            bad.append((x, once))
    assert not bad, bad[:5]


def _ln(s):
    return [c for c in s if unicodedata.category(c)[0] in "LN"]


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("lang", LANGS)
def test_q4_letters_digits_unchanged(lang, mode):
    language = _language(lang, mode)
    bad = [x for x in _cases(lang, 4) if _ln(su.clean_live_segment(x, language)) != _ln(x)]
    assert not bad, bad[:5]


def _signed(t):
    return sum(1 for i in range(len(t)) if _minus_before_number(t, i))


def _decimal_points(t):
    return sum(1 for i in range(len(t)) if t[i] == "." and _dec(t[i + 1:i + 2]) and (i == 0 or t[i - 1] != "."))


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("lang", LANGS)
def test_q5_minus_and_decimal_point_stay_before_digits(lang, mode):
    """C1／C3：負號、小數點不被當成分隔或開頭標點去掉。刪節號接數字 (「...5」「a..5」) 不算小數點 (C2)。
    計數用 strip、去 U+FFFD 之後的輸入 (「-\\ufffd5」去亂碼後才是負數)。"""
    language = _language(lang, mode)
    bad = []
    for x in _cases(lang, 5):
        t = x.strip().replace("�", "")
        y = su.clean_live_segment(x, language)
        if (_signed(y), _decimal_points(y)) != (_signed(t), _decimal_points(t)):
            bad.append((x, y))
    assert not bad, bad[:5]


# ================================================================ Q6 不帶空白的數字寫法不變
TOKENS = ["3-5", "2024-12-18", "10:30", "1,000", "12,345,678", "$5", "€5", "NT$1,000", "5€", "¥300", "£2.50",
          "5%", "-3%", "-5", "-3.5", "-.5", ".5", "3.14", "-5.0%", "US$1,000.50", "08:00-17:30", "1-2-3",
          "٣-٥", "٢٠٢٤-١٢-١٨", "١٠:٣٠", "١,٠٠٠", "٥٪", "-٥", "-٣.٥", ".٥",
          "３-５", "２０２４-１２-１８", "１０:３０", "１,０００", "５%", "-５", "-３.５", ".５", "−5"]
CTX = {"zh": ("溫度", "左右"), "yue": ("大概", "啦"), "ja": ("気温は", "です"), "ko": ("온도는", "입니다"),
       "ar": ("السعر", "اليوم"), "en": ("the price", "today"), "fr": ("le prix", "déjà"), "es": ("el precio", "sí"),
       "ms": ("harga", "kita")}
_TID = {t: f"t{i:02d}" for i, t in enumerate(TOKENS)}


@pytest.mark.parametrize("language", [*LANGS, "auto", ""])
def test_q6_tokens_unchanged(language):
    bad = []
    for tok in TOKENS:
        for ctx_lang, (a, b) in CTX.items():
            for x in (tok, f"{a} {tok}", f"{tok} {b}", f"{a} {tok} {b}"):
                if su.clean_live_segment(x, language) != x:
                    bad.append((ctx_lang, x, su.clean_live_segment(x, language)))
    assert not bad, bad[:5]


@pytest.mark.parametrize("tok", TOKENS, ids=[_TID[t] for t in TOKENS])
def test_q6_tokens_after_separator_run_keep_sign(tok):
    """連續分隔後面接數字寫法：分隔收成一個，寫法本身不變 (C1)。"""
    for language in (*LANGS, "auto"):
        for a in ("溫度", "price", "اليوم", "온도는", "気温は"):
            y = su.clean_live_segment(f"{a}, , {tok}", language)
            assert y.endswith(tok), (language, a, tok, y)
            assert y == expect_clean(f"{a}, , {tok}", language), (language, a, tok, y)


# ================================================================ 逐例：commit 說明的例子 × 各語系，Unicode 數字的全形／半形
@pytest.mark.parametrize("language", [*LANGS, "auto"])
def test_commit_examples_every_language(language):
    """C1、C2、C3 的例子換到每個語系都和獨立預期相同。"""
    for x in ["溫度是 -5度", "好的, -3%", "the change was -5%", "- -5 degrees", "...5 people", "-5度很冷",
              ".5 percent", "-.5 x", "- Hello", "price, , -5", "price, , -.5", "price, , .5", "a - - b",
              "-€5 off", "a -$5", "..5", "...", ". .5", "...-5", "- ...5", "-- -5", ", , -5%", "今日は , -5度です",
              "오늘은, , -5도", "اليوم, , -٥", "اليوم, , -5", "price, , -٥", "price, , -５", "溫度, , -５度"]:
        assert su.clean_live_segment(x, language) == expect_clean(x, language), (x, language)


def test_sign_lookahead_uses_unicode_digits():
    """C1 的「看負號後的數字」是 Unicode 數字：fr 明確時，-٥ 前面用半形 (٥ 不是中日韓字)、-５ 前面用全形 (全形數字在中日韓範圍，D2)。
    把負號後面的判斷換成只認 ASCII 數字，-５ 會被當成「-」(不是中日韓字) 而用半形。"""
    assert su.clean_live_segment("prix, , -٥", "fr") == "prix, -٥"
    assert su.clean_live_segment("prix, , -５", "fr") == "prix，-５"
    assert su.clean_live_segment("prix, , -.５", "fr") == "prix，-.５"
    assert su.clean_live_segment("prix, , -5", "fr") == "prix, -5"
    assert su.clean_live_segment("價格, , -5", "zh") == "價格，-5"


def test_minus_not_separator_with_unicode_digits():
    """C1：負號後面是 ٥／５ 也不算分隔 (「\\d」是 Unicode)。"""
    for d in ("5", "٥", "５"):
        for language in ("zh", "en", "ar", "auto"):
            assert su.clean_live_segment(f"x -{d}", language) == f"x -{d}"
            assert su.clean_live_segment(f"-{d}", language) == f"-{d}"
            assert su.clean_live_segment(f".{d}", language) == f".{d}"
            assert su.clean_live_segment(f"...{d}", language) == d


def test_trailing_minus_and_space_dropped():
    """結尾單一的「-」、空白去掉；結尾的連續分隔 (「 -」) 先收成一個分隔，留下「，」是設計 (T4：「好, , , 我們 - -」→「好，我們，」)。
    性質修正：原本寫「3-5 -」→「3-5」，和 T4 不符。"""
    for language in ("zh", "auto"):
        assert su.clean_live_segment("3-5-", language) == "3-5"
        assert su.clean_live_segment("10:30 ", language) == "10:30"
        assert su.clean_live_segment("3-5 -", language) == "3-5，"
        assert su.clean_live_segment("-5 - -", language) == "-5，"
    assert su.clean_live_segment("3-5 -", "en") == "3-5"            # en：前一字是數字，拉丁規則給「 - 」，結尾再去掉
    for x in ("3-5-", "3-5 -", "-5 - -", "10:30-"):
        for language in ("zh", "en", "ja", "ar", "auto"):
            assert su.clean_live_segment(x, language) == expect_clean(x, language), (x, language)


def test_u2212_minus_is_not_ascii_minus():
    """U+2212 docstring／commit 都沒寫：照現況記錄 (不是 ASCII「-」，前面的「 -」會被當成分隔)。見報告待決。"""
    assert su.clean_live_segment("a -5", "zh") == "a -5"
    assert su.clean_live_segment("a -−5", "zh") == "a，−5"
    assert su.clean_live_segment("−5度", "zh") == "−5度"


@pytest.mark.parametrize("language", ["en", "fr", "es", "ms"])
def test_latin_join_number_starts(language):
    """C4：後段開頭是小數 (ASCII／阿拉伯－印度數字) 照補「, 」；刪節號、句點接字母回空字串；負號、貨幣是一般字照補。"""
    p = "the rate is"
    for c in (".5 percent", ".٥", "-5", "-.5", "$5", "€5", "10:30", "3-5", "2024-12-18", "٥", "1,000"):
        assert su.live_join_sep(p, c, language) == ", ", c
        assert su.live_join_sep(p + ",", c, language) == " ", c
    for c in (". Next", "... yes", "…", ",5", "!", "?", ";", ":"):
        assert su.live_join_sep(p, c, language) == "", c


@pytest.mark.parametrize("language", ["zh", "yue", "ja", "ko", "ar", "auto", ""])
def test_non_latin_join_ignores_decimal_rule(language):
    """C4 只在 en／拉丁語系明確時；其他語系照原本規則 (預期函式)。"""
    for p, c in [("the rate is", ".5 percent"), ("溫度是", "-5度"), ("溫度是", ".5度"), ("気温は", "-5度です"),
                 ("온도는", "-5도"), ("السعر", "-٥"), ("溫度是", "５度"), ("price", "?")]:
        assert su.live_join_sep(p, c, language) == expect_join(p, c, language), (p, c, language)


def test_latin_join_cjk_digit_chunk_not_latin():
    """全形數字在中日韓範圍：en 明確時後段是「５」不走英文規則 (D2 的範圍；見報告)。"""
    assert su.live_join_sep("the year is", "２０２４", "en") == expect_join("the year is", "２０２４", "en") == "，"
    assert su.live_join_sep("the year is", "٢٠٢٤", "en") == ", "


# ================================================================ B1 (strict xfail)
@pytest.mark.xfail(strict=True, reason="B1：開頭「-」後面是不是小數的「.」(刪節號、句點) 時整段開頭標點都不去；C3 只保留負數／小數")
@pytest.mark.parametrize("x,want", [("-...我們開始", "我們開始"), ("-. Hello", "Hello"), ("-.. yes", "yes")],
                         ids=["dash_ellipsis_zh", "dash_dot_en", "dash_2dots"])
def test_bug1_leading_dash_before_non_decimal_dot(x, want):
    assert su.clean_live_segment(x, "zh" if "我" in x else "en") == want


def test_bug1_contrast_with_space():
    """B1 的對照：中間多一個空白就照 C3 去掉。"""
    assert su.clean_live_segment("- ...我們開始", "zh") == "我們開始"
    assert su.clean_live_segment("- . Hello", "en") == "Hello"
    assert expect_clean("-...我們開始", "zh") == "我們開始"
