"""P208（2026-12-18 localnote@mac）：即時稿切片清理 clean_live_segment 與接縫 live_join_sep 的各語系性質測試 (固定種子 fuzz)。
只讀 code_dispatcher/summary_utils.py，不改產品程式；測試不呼叫 git、不連網路。未用真實資料驗證；未在 Windows／Pi 驗證 (純字串函式)。

和既有測試的差別：test_live_join_sep.py／test_join_sep_lang.py／test_latin_comma.py 是逐例；test_fuzz_cjk_punct_p185.py、
test_fuzz_latin_comma_p186.py 是針對 12-14／12-15 那兩次修改、和當時舊版比對。這裡是 9 個語系 (zh yue ja ko en fr es ms ar)
× (明確語系／"auto") 的通用性質，加上獨立寫出的接縫規則。

規則與出處 (D1…＝docstring 或註解，T1…＝現有測試)：
  D1 clean_live_segment docstring：「去亂碼字元、連續的逗號／破折號／空白收成一個、去掉頭尾的標點。兩邊都是英文字母或數字時保留英文標點」。
  D2 summary_utils 第 1718 行起 12-15 註解：「語系明確是這些拉丁文字語系 (fr es ms de it pt id) 時，一邊是拉丁字母、另一邊不是中日韓字就用半形」。
  D3 clean_live_segment 內註解「韓文、阿拉伯文用半形逗號 (「네, 그럼」)」；script_join_lang 前的 12-14 註解：日文「、」、韓文／阿拉伯文空白。
  D4 script_join_lang docstring：明確 ja／ko／ar 就用它；auto (或沒給) 時有諺文 → ko、有阿拉伯字母 → ar、is_japanese_sentence → ja。
  D5 live_join_sep docstring：前段已有全形句末標點不再補；兩段都有英文字母沿用英文規則 (空白或「, 」)；其餘中文段落補「，」。
  D6 live_join_sep 內 11-23 註解：前段以「，、；：,;:」結尾不再補「，」。
  T1 test_live_join_sep.py (中英接縫、標點後不重複補)；T2 test_join_sep_lang.py (ja「。」「、」、ko／ar 空白、auto)；
  T3 test_latin_comma.py (fr／es／ms 半形)；T4 test_summary_utils.py 第 252 行起 (「- , 好, , , 我們 - -」→「好，我們，」)。

性質：
  P1 冪等：clean(clean(x)) == clean(x)。(D1：只收連續分隔、去頭尾；T3 test_idempotent)
  P2 文字字元不增不減：輸出的 Unicode L／N 序列 == 輸入的 L／N 序列 (D1 只動標點、空白、亂碼字元 U+FFFD)。
     沒有大小寫或全半形正規化 (程式裡沒有，所以要求逐字相同)。
  P3 不新增全形「，」：ko／ar／ja 明確或含諺文／阿拉伯字母的 auto 一律不新增 (D3、D4)；
     fr／es／ms 明確：沒有中日韓字、每段連續分隔至少一邊是拉丁字母數字時不新增 (D2)；
     en 明確：每段連續分隔兩邊都是拉丁字母數字時不新增 (D1 只說「兩邊都是」；en 不在 D2 的清單)。
     「不新增」寫成 out.count("，") <= in.count("，")：單一的全形「，」不在連續分隔的字元類裡，D1 不動它 (「네，그럼」照原樣)。
  P4 日文：明確 ja 時，日文字之間的連續分隔 (2 個以上) 收成「、」，輸出日文字之間沒有空白 (D3；T2「今日は - - 議題」→「今日は、議題」)。
     性質修正：只有一個空白 (「今日は 議題」) 不算連續分隔，D1 不動它，所以產生器只放 2 個以上的分隔。
  P5 接縫只會是該語系的寫法 (D5、D6、T1、T2)：
     中文／粵語 (兩段都沒英文字母)："" (前段以「。！？，、；：,;:」結尾)、" " (以「!?.…」結尾，T1「OK.」)、其他「，」。
     日文："" (前段以「。！？、!?」結尾)、「。」(以ます／です…句末形結尾)、其他「、」。
     韓文／阿拉伯文："" (前段以空白或換行結尾)、其他 " "。
     拉丁 (en fr es ms，兩段都有 ASCII 字母)："" (以「。！？」結尾)、" " (以「.!?…;:,」結尾)、其他「, 」；不會是「，」。
  P6 auto 和明確語系一致 (D4)：含諺文 → auto == ko；含阿拉伯字母 (無諺文) → auto == ar；日文句子 → auto == ja；
     純漢字 → auto == zh；只有 ASCII → auto == en。fr／es／ms 的重音規則只在明確語系才有 (D2)，不列 auto 一致。
  P7 開頭的連續分隔整段去掉：clean(" - " + x) == clean(x) (D1「去掉頭尾的標點」、T4)。

找到的產品 bug (xfail strict，報告附最小例子)：
  B1 日文開頭「- 」「, 」變成「、」留在開頭 (P7)：clean("- 今日は議題です", "ja") == "、今日は議題です"；
     開頭的去標點集合 [\\s\\-,\\.，。] 沒有「、」，接上前段成「始めます。、今日は」「台湾の、、今日は」。zh／ko／ar／fr 同樣輸入都去掉。
  B2 en 明確時符號旁的連續逗號換成全形 (P3 擴大到 en)：clean("10%, , then", "en") == "10%，then"，同一句 fr 是「10%, then」。
  B3 en 明確時後段沒有英文字母 (數字) 補全形「，」(P5 擴大到後段只有數字)：live_join_sep("the year is", "2024", "en") == "，"。
  B2、B3 照 docstring 字面 (D1「兩邊都是英文字母或數字」、D5「兩段都有英文字母」) 是預期行為，但 en 是明確語系、結果是全形，
  和 12-15 修 fr／es／ms 的同一類問題；是否修由 PC 決定 (修了 strict xfail 會變 XPASS 失敗，提醒更新這裡)。
"""
import os
import random
import re
import unicodedata

import pytest

import summary_utils as su

N = 300          # 每個語系的隨機例數
SEED = 20261218
LANGS = ("zh", "yue", "ja", "ko", "en", "fr", "es", "ms", "ar")


@pytest.fixture(autouse=True)
def _clear_pi5_env(monkeypatch):
    for k in list(os.environ):
        if k.startswith("PI5_"):
            monkeypatch.delenv(k, raising=False)


# ---------------------------------------------------------------- 產生器
HAN = "我們今天開會討論第二個議題新版系統上線進度報告請大家確認時間地點負責人員預算金額決議事項"
YUE = HAN + "嘅咗啲喺佢冇唔係睇嚟乜嘢"
HIRA = "あいうえおかきくけこさしすせそたちつてとなにぬねのはひふへほまみむめもやゆよらりるれろわをん"
KATA = "アイウエオカキクケコサシスセソタチツテトナニヌネノハヒフヘホマミムメモラリルレロワン"
KANJI = "今日会議議題研修台湾工場最初新製品開発報告来週予定確認時間"
JA_END = ("ます", "です", "ました", "でした", "ません", "ください", "ましょう")
HANGUL = "가나다라마바사아자차카타파하오늘은시작하겠습니다네그럼주간회의를"
ARABIC = "ابتثجحخدذرزسشصضطظعغفقكلمنهوي"
AR_DIGIT = "٠١٢٣٤٥٦٧٨٩"
ASCII_L = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"
DIGIT = "0123456789"
ACCENT = {"fr": "àâçéèêëîïôùûüÿœÀÉÇ", "es": "áéíóúñüÁÉÍÑÓÚ", "ms": "", "en": ""}
LAT_SYM = "¿¡$%€&()'\"/"
SEP1 = [" ", ",", "-", "　", "\t", " "]                                    # 單一分隔 (D1 不動)
SEPN = ["  ", ", ", ",,", " - ", "--", " ,", ", ,", "- ,", ", -", "　 ", ",\t", " -  ", " ,"]   # 連續分隔 (2 個以上)
PUNCT = list("，。、！？；：.!?;:…") + ["�"]
LEAD_TRAIL = ["", "", " ", "- ", ", ", " - ", "  ", ", , ", "-", "。", ". ", "，。", ".-"]


def _pick(rng, s, lo=1, hi=4):
    return "".join(rng.choice(s) for _ in range(rng.randint(lo, hi)))


def _word(rng, lang):
    if lang == "zh":
        return _pick(rng, HAN + DIGIT if rng.random() < 0.15 else HAN, 1, 5)
    if lang == "yue":
        return _pick(rng, YUE, 1, 5)
    if lang == "ja":
        w = _pick(rng, KANJI, 0, 2) + _pick(rng, HIRA, 1, 3) + (_pick(rng, KATA, 1, 2) if rng.random() < 0.3 else "")
        return w + (rng.choice(JA_END) if rng.random() < 0.2 else "")
    if lang == "ko":
        return _pick(rng, HANGUL + (DIGIT if rng.random() < 0.15 else ""), 1, 5)
    if lang == "ar":
        return _pick(rng, ARABIC + (AR_DIGIT if rng.random() < 0.15 else ""), 2, 6)
    # 拉丁：ASCII 字母為主，fr／es 帶重音字母，偶爾數字、¿¡、符號
    pool = ASCII_L + ACCENT[lang] * 2
    w = _pick(rng, pool, 1, 6) if rng.random() > 0.15 else _pick(rng, DIGIT, 1, 4)
    if lang == "es" and rng.random() < 0.15:
        w = rng.choice("¿¡") + w + rng.choice("?!")
    elif rng.random() < 0.1:
        w = w + rng.choice(LAT_SYM)
    return w


def _segment(rng, lang, seps=None, punct=True, edges=True):
    """一個切片：字詞之間放分隔 (單一或連續) 或標點，頭尾可能帶雜訊。"""
    seps = seps or (SEP1 + SEPN)
    parts = [_word(rng, lang)]
    for _ in range(rng.randint(0, 5)):
        r = rng.random()
        if punct and r < 0.2:
            parts.append(rng.choice(PUNCT))
        elif r < 0.85:
            parts.append(rng.choice(seps))
        parts.append(_word(rng, lang))
    s = "".join(parts)
    if edges:
        s = rng.choice(LEAD_TRAIL) + s + rng.choice(LEAD_TRAIL + ["，", "。", "、"])
    return s


def _cases(lang, n=N, salt=0, **kw):
    rng = random.Random(f"{SEED}-{lang}-{salt}")
    return [_segment(rng, lang, **kw) for _ in range(n)]


def _ln(s):
    return [c for c in s if unicodedata.category(c)[0] in "LN"]


RUN_RE = re.compile(r"(?:[,\s]|-(?!\d|\.\d)){2,}")     # D1「連續的逗號／破折號／空白」；測試自己寫，不 import 產品的 regex


def _lat_alnum(c):
    """D2：ASCII 字母數字或 À–ɏ 的字母。"""
    return bool(c) and ((c.isascii() and c.isalnum()) or ("À" <= c <= "ɏ" and c.isalpha()))


def _is_cjk(c):
    return bool(c) and ("　" <= c <= "鿿" or "가" <= c <= "힣" or "＀" <= c <= "￯")


def _runs_ctx(t):
    """clean 實際看到的字串 (strip、去 U+FFFD) 上每段連續分隔的 (前一字, 後一字)。"""
    t = t.strip().replace("�", "")
    return [(t[m.start() - 1] if m.start() else "", t[m.end()] if m.end() < len(t) else "") for m in RUN_RE.finditer(t)]


# ---------------------------------------------------------------- P1 冪等、P2 L／N 不增不減
@pytest.mark.parametrize("mode", ["explicit", "auto", "empty"])
@pytest.mark.parametrize("lang", LANGS)
def test_p1_idempotent(lang, mode):
    language = {"explicit": lang, "auto": "auto", "empty": ""}[mode]
    bad = []
    for x in _cases(lang):
        once = su.clean_live_segment(x, language)
        if su.clean_live_segment(once, language) != once:
            bad.append((x, once))
    assert not bad, bad[:5]


@pytest.mark.parametrize("mode", ["explicit", "auto"])
@pytest.mark.parametrize("lang", LANGS)
def test_p2_letters_digits_unchanged(lang, mode):
    language = lang if mode == "explicit" else "auto"
    bad = [x for x in _cases(lang, salt=2) if _ln(su.clean_live_segment(x, language)) != _ln(x)]
    assert not bad, bad[:5]


def test_p2_mixed_scripts_and_noise():
    """各語系字詞混在同一個切片、夾亂碼字元。"""
    rng = random.Random(f"{SEED}-mix")
    bad = []
    for _ in range(N * 2):
        x = "".join(_word(rng, rng.choice(LANGS)) + rng.choice(SEP1 + SEPN + PUNCT) for _ in range(rng.randint(1, 6)))
        for language in ("auto", rng.choice(LANGS)):
            out = su.clean_live_segment(x, language)
            if _ln(out) != _ln(x) or su.clean_live_segment(out, language) != out:
                bad.append((language, x, out))
    assert not bad, bad[:5]


# ---------------------------------------------------------------- P3 不新增全形「，」
@pytest.mark.parametrize("mode", ["explicit", "auto"])
@pytest.mark.parametrize("lang", ["ko", "ar", "ja"])
def test_p3_no_new_fullwidth_comma_ko_ar_ja(lang, mode):
    language = lang if mode == "explicit" else "auto"
    cases = _cases(lang, salt=3)
    if mode == "auto" and lang == "ja":
        cases = [x for x in cases if su.is_japanese_sentence(x)]      # auto 判成日文的才算 (D4)
        assert len(cases) > N // 2
    bad = [(x, o) for x in cases if (o := su.clean_live_segment(x, language)).count("，") > x.count("，")]
    assert not bad, bad[:5]


@pytest.mark.parametrize("lang", ["fr", "es", "ms"])
def test_p3_latin_one_side_letter_keeps_halfwidth(lang):
    cases = [x for x in _cases(lang, n=N * 2, salt=4)
             if not any(_is_cjk(c) for c in x) and all(_lat_alnum(a) or _lat_alnum(b) for a, b in _runs_ctx(x))]
    assert len(cases) > N // 2
    bad = [(x, o) for x in cases if (o := su.clean_live_segment(x, lang)).count("，") > x.count("，")]
    assert not bad, bad[:5]


def test_p3_en_both_sides_alnum_keeps_halfwidth():
    cases = [x for x in _cases("en", n=N * 2, salt=5) if all(_lat_alnum(a) and _lat_alnum(b) for a, b in _runs_ctx(x))]
    assert len(cases) > N // 3
    bad = [(x, o) for x in cases if (o := su.clean_live_segment(x, "en")).count("，") > x.count("，")]
    assert not bad, bad[:5]


def test_p3_single_fullwidth_comma_untouched():
    """性質修正的依據：單一「，」不是連續分隔，ko／ar／拉丁也照原樣 (D1 只收連續的)。"""
    assert su.clean_live_segment("네，그럼", "ko") == "네，그럼"
    assert su.clean_live_segment("oui，non", "fr") == "oui，non"


# P208 B2：12-18 localnote 修好 (en 照拉丁語系規則)，xfail 拿掉
def test_p3_b2_en_symbol_side_halfwidth():
    for x in ("10%, , then", "Hello?, , yes", "(yes),, then"):
        assert "，" not in su.clean_live_segment(x, "en"), x


# ---------------------------------------------------------------- P4 日文字之間沒有空白
_JA_CH = "[ぁ-ヿ一-鿿]"


@pytest.mark.parametrize("mode", ["explicit", "auto"])
def test_p4_no_space_between_japanese(mode):
    cases = _cases("ja", salt=6, seps=SEPN)
    if mode == "auto":
        cases = [x for x in cases if su.is_japanese_sentence(x)]
        assert len(cases) > N // 2
    language = "ja" if mode == "explicit" else "auto"
    pat = re.compile(f"(?<={_JA_CH})[\\s,\\-]+(?={_JA_CH})")
    bad = [(x, o) for x in cases if pat.search(o := su.clean_live_segment(x, language))]
    assert not bad, bad[:5]
    assert all("、" in su.clean_live_segment(f"今日は{s}議題", "ja") for s in SEPN)


def test_p4_single_space_untouched_is_by_design():
    """性質修正：單一空白不是「連續的」分隔，D1 不動它。"""
    assert su.clean_live_segment("今日は 議題", "ja") == "今日は 議題"
    assert su.clean_live_segment("今日は  議題", "ja") == "今日は、議題"


# ---------------------------------------------------------------- P5 接縫
def _want_sep(prev, cur, kind):
    """獨立寫出的接縫規則 (見檔頭 P5)。"""
    if kind == "koar":
        return "" if prev.endswith((" ", "\n")) else " "
    if kind == "ja":
        if prev.endswith(tuple("。！？、!?")):
            return ""
        return "。" if prev.endswith(JA_END) else "、"
    if prev.endswith(tuple("。！？")):
        return ""
    if kind == "latin":
        return " " if prev.endswith(tuple(".!?…;:,")) else ", "
    if prev.endswith(tuple("，、；：,;:")):
        return ""
    return " " if prev.endswith(tuple("!?.…")) else "，"


_ALLOWED = {"zh": {"", "，", " "}, "ja": {"", "、", "。"}, "koar": {"", " "}, "latin": {"", " ", ", "}}
_KIND = {"zh": "zh", "yue": "zh", "ja": "ja", "ko": "koar", "ar": "koar", "en": "latin", "fr": "latin", "es": "latin", "ms": "latin"}


def _chunks(lang, salt):
    """clean 過、非空的切片；拉丁要兩段都有 ASCII 字母 (D5)，中文不能有 ASCII 字母。"""
    out = []
    for x in _cases(lang, n=N * 2, salt=salt):
        y = su.clean_live_segment(x, lang)
        if not y:
            continue
        has_ascii = any(c.isascii() and c.isalpha() for c in y)
        if (_KIND[lang] == "latin") != has_ascii:
            continue
        out.append(y)
    return out


@pytest.mark.parametrize("mode", ["explicit", "auto"])
@pytest.mark.parametrize("lang", LANGS)
def test_p5_join_sep_per_language(lang, mode):
    kind = _KIND[lang]
    ch = _chunks(lang, salt=7)
    language = lang if mode == "explicit" else "auto"
    pairs = list(zip(ch[::2], ch[1::2]))
    if mode == "auto" and lang == "ja":
        pairs = [(p, c) for p, c in pairs if su.is_japanese_sentence(p + c)]
    assert len(pairs) > N // 4
    bad = []
    for p, c in pairs:
        got = su.live_join_sep(p, c, language)
        if got not in _ALLOWED[kind] or got != _want_sep(p, c, kind):
            bad.append((p, c, got, _want_sep(p, c, kind)))
    assert not bad, bad[:5]


def test_p5_join_sep_punct_endings_fixed():
    """每種結尾標點 × 每個語系一次，不靠抽樣。"""
    body = {"zh": "我們開始", "yue": "我哋開始", "ja": "台湾の", "ko": "오늘은", "ar": "اليوم",
            "en": "Okay", "fr": "Bonjour", "es": "Hola", "ms": "Baik"}
    cur = {"zh": "今天", "yue": "今日", "ja": "工場です", "ko": "회의를", "ar": "لدينا",
           "en": "let's go", "fr": "on y va", "es": "vamos", "ms": "kita mula"}
    for lang in LANGS:
        for end in ["", *"。！？，、；：,;:!?.…", " ", "ます"]:
            p = body[lang] + end
            want = _want_sep(p, cur[lang], _KIND[lang])
            assert su.live_join_sep(p, cur[lang], lang) == want, (lang, end)


# P208 B3：12-18 localnote 修好 (en／拉丁語系兩段都沒有中日韓字時一律英文規則)，xfail 拿掉
def test_p5_b3_en_digit_chunk_no_fullwidth():
    assert su.live_join_sep("the year is", "2024", "en") != "，"


# ---------------------------------------------------------------- P6 auto 和明確語系一致
def _auto_lang_of(text):
    """D4，測試自己寫：有諺文 → ko、有阿拉伯字母 → ar；日文句子用產品的 is_japanese_sentence (不是這題的對象)。"""
    if re.search("[가-힣]", text):
        return "ko"
    if re.search("[؀-ۿ]", text):
        return "ar"
    if su.is_japanese_sentence(text):
        return "ja"
    if re.fullmatch(r"[\x00-\x7f]*", text):
        return "en"
    if not re.search("[぀-ヿ]", text) and not any(c.isascii() and c.isalpha() for c in text):
        return "zh"
    return None


# 12-18 P208 B2／B3：en 明確時照拉丁語系規則 (同 fr／es／ms，D2)，auto 不要求和 en 一致 → en 拿掉
@pytest.mark.parametrize("lang", ["ko", "ar", "ja", "zh", "yue"])
def test_p6_auto_equals_explicit(lang):
    rng = random.Random(f"{SEED}-auto-{lang}")
    want = "zh" if lang == "yue" else lang
    n_checked, bad = 0, []
    for x in _cases(lang, salt=8):
        if lang == "ko" and rng.random() < 0.5:
            x = x + rng.choice(SEPN) + _word(rng, "en")        # 含諺文的混合切片也算 ko
        if _auto_lang_of(x) != want:
            continue
        n_checked += 1
        a, e = su.clean_live_segment(x, "auto"), su.clean_live_segment(x, want)
        if a != e:
            bad.append(("clean", x, a, e))
        y = su.clean_live_segment(x, want)
        if y:
            p = y[: len(y) // 2] or y
            if su.live_join_sep(p, y, "auto") != su.live_join_sep(p, y, want) and _auto_lang_of(p + y) == want:
                bad.append(("join", p, y))
    assert n_checked > N // 4
    assert not bad, bad[:5]


def test_p6_auto_fixed_examples():
    assert su.clean_live_segment("네 - - 그럼", "auto") == su.clean_live_segment("네 - - 그럼", "ko") == "네 그럼"
    assert su.clean_live_segment("اليوم - - لدينا", "auto") == "اليوم لدينا"
    assert su.clean_live_segment("今日は会議 - - 議題です", "auto") == "今日は会議、議題です"
    assert su.live_join_sep("네", "그럼", "auto") == su.live_join_sep("네", "그럼", "ko") == " "


# ---------------------------------------------------------------- P7 開頭的連續分隔整段去掉
@pytest.mark.parametrize("lang", ["zh", "yue", "ko", "ar", "en", "fr", "es", "ms"])
def test_p7_leading_separator_run_dropped(lang):
    bad = []
    for x in _cases(lang, salt=9, edges=False):
        base = su.clean_live_segment(x, lang)
        for lead in ("- ", ", ", " - ", ", - ", "--"):
            if lead.endswith("-") and (x[:1].isdecimal() or (x[:1] == "." and x[1:2].isdecimal())):     # 12-18：「-」緊接數字／小數點是負號，不是開頭分隔
                continue
            if su.clean_live_segment(lead + x, lang) != base:
                bad.append((lead, x))
    assert not bad, bad[:5]


# P208 B1：12-18 localnote 修好 (clean_live_segment 開頭去標點的集合加「、」)，xfail 拿掉
@pytest.mark.parametrize("language", ["ja", "auto"])
def test_p7_b1_japanese_leading_dash(language):
    assert su.clean_live_segment("- 今日は議題です", language) == "今日は議題です"
    assert su.clean_live_segment(", 今日は議題です", language) == "今日は議題です"


def test_p7_b1_effect_on_join_documented():
    """B1 修好後：開頭不再留「、」，接上前段不會出現「。、」「、、」。"""
    s = su.clean_live_segment("- 今日は議題です", "ja")
    assert s == "今日は議題です"
    joined = "始めます。" + su.live_join_sep("始めます。", s, "ja") + s
    assert "。、" not in joined and "、、" not in joined
    assert su.tidy_live_transcript("始めます。、今日は議題です") == "始めます。今日は議題です"


# ================================================================ 12-18 subclaude 第三份審
@pytest.mark.parametrize("lang", ["zh", "en", "fr", "ja", "auto"])
def test_review3_leading_minus_and_decimal_kept(lang):
    """開頭「-」「.」後面接數字是負數／小數，不能去 (原本「-5度很冷」→「5度很冷」)；「- 」(換人講話) 照舊去掉。"""
    assert su.clean_live_segment("-5度很冷", lang) == "-5度很冷"
    assert su.clean_live_segment(".5 percent", lang) == ".5 percent"
    assert su.clean_live_segment("-.5 x", lang) == "-.5 x"
    assert su.clean_live_segment("- Hello", lang) == "Hello"
    assert su.clean_live_segment("-, . Hello", lang) == "Hello"


def _latin_join_expect(p, c):
    """en／拉丁語系明確、兩段都沒有中日韓字時的接縫 (66e7480 新分支的獨立預期)。"""
    if c[0] in ".,!?;:…" and not (c[0] == "." and c[1:2].isdigit()):      # 「.5」是小數，照補 (subclaude 複查)
        return ""
    return " " if p.endswith((".", "!", "?", "…", ";", ":", ",")) else ", "


@pytest.mark.parametrize("lang", ["en", "fr", "es", "ms"])
def test_review3_latin_join_independent_expectation(lang):
    rng = random.Random(f"{SEED}-r3-{lang}")
    alpha = "abcXYZ0123456789éàñç.,!?;:… -$%"
    n = 0
    for _ in range(N * 2):
        p = "".join(rng.choice(alpha) for _ in range(rng.randint(1, 12)))
        c = "".join(rng.choice(alpha) for _ in range(rng.randint(1, 12)))
        if p.endswith(("。", "！", "？")):
            continue
        n += 1
        assert su.live_join_sep(p, c, lang) == _latin_join_expect(p, c), (lang, p, c)
    assert n > N


def test_review3_join_before_punct_chunk():
    assert su.live_join_sep("Hello", "?", "en") == ""
    assert su.live_join_sep("Hello", "... yes", "fr") == ""
    assert su.live_join_sep("the year is", "2024", "en") == ", "
    assert su.live_join_sep("Hello", "?", "zh") == su.live_join_sep("Hello", "?", "auto")      # zh／auto 不套這條

def test_review4_minus_decimal_boundaries():
    """subclaude 複查 ecac17d：段中間的負數、刪節號接數字、拉丁接縫接小數。"""
    assert su.clean_live_segment("溫度是 -5度", "zh") == "溫度是 -5度"
    assert su.clean_live_segment("好的, -3%", "zh") == "好的，-3%"
    assert su.clean_live_segment("the change was -5%", "en") == "the change was -5%"
    assert su.clean_live_segment("- -5 degrees", "en") == "-5 degrees"
    assert su.clean_live_segment("...5 people", "en") == "5 people"
    assert su.clean_live_segment("-€5 off", "en") == "€5 off"          # 貨幣符號前的負號照舊去 (少見；放進來會讓「--£」不收成分隔)
    assert su.clean_live_segment("a - - b", "en") == "a - b"
    assert su.live_join_sep("the rate is", ".5 percent", "en") == ", "
    assert su.live_join_sep("the rate is", ". Next", "en") == ""
