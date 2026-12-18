"""P217（PC 編號 P216；2026-12-18 localnote@mac）：scoring 阿拉伯／馬來／法文數字正規化的性質 fuzz。

受測：tools/e2e/scoring.py 的 lang_num_norm("ar"／"ms"／"fr") (＝ar_wer_norm、num_words.ms_num_norm、fr_wer_norm)，
以及 ar_num_norm (單獨，docstring 寫了母音符號、東阿拉伯數字)；stage_cer.words(spaced=True, lang=…) 是 wer_num 實際比的詞序列。

性質 (每條都用測試自己寫的預期，不 import 產品的 _AR_WORDS、_AR_NORM、_FR_UNITS、_MS_U 等對照表)：
  1. 數值：數字詞寫法 → lang_num_norm 後剛好是 str(n)。1–999 逐一、千位以上用 random.Random(固定 seed) 抽。
  2. 等價寫法：數字詞 vs 阿拉伯數字 (1–999、十幾、序數、百分比、日期、金額) → stage_cer.words 相同 (＝wer_num 為 0)。
  3. 冪等：f(f(x)) == f(x)。
  4. 非數字詞不變：只含一般詞的句子 → 測試自己的書寫正規化 (NFKC、小寫；阿拉伯文另加 alef／ى／ة、去母音符號)；
     句中插一個數字詞時，數字以外的詞也不變。
  5. 阿拉伯文：母音符號 (U+064B–0652、U+0670)、tatweel (U+0640) 有無不影響；東阿拉伯數字 ٠–٩、波斯數字 ۰–۹ 和 0–9 相同。

數字詞表的出處 (測試自己列)：
  - 阿拉伯文：現代標準阿拉伯語數詞 (Ryding《A Reference Grammar of Modern Standard Arabic》第 15 章的基數、序數、十幾、
    「個位＋و＋十位」、百位 مئة／مائة、千位 ألف／آلاف)；陽性／陰性、主格 (ون)／受格屬格 (ين) 都列。月份用埃及／海灣的寫法。
  - 馬來文：Dewan Bahasa 標準數詞 (satu…sembilan、sepuluh、sebelas、X belas、X puluh、seratus、X ratus、seribu、X ribu、sejuta)；
    lapan／delapan (印尼文) 兩種。
  - 法文：法語標準數詞 (Grevisse《Le Bon Usage》數詞一節；vingt et un、soixante et onze、quatre-vingts、deux cents／deux cent un)、
    1990 年拼寫改革的全連字號寫法 (deux-cent-vingt-et-un)、比利時／瑞士 septante／huitante／octante／nonante，序數 -ième
    (cinq → cinquième、neuf → neuvième、un → unième)。

rapidfuzz：Mac 沒裝。照 PC 的假 Levenshtein 5 條：只在這個檔用 fake_lev fixture＋monkeypatch.setitem(sys.modules, …)，
而且只在 import 失敗時放；只假 rapidfuzz.distance.Levenshtein.distance；不呼叫 scoring.levenshtein；不假 opcodes。
用到假的只有 test_wer_num_* 開頭的測試 (報告列出)。其他性質直接比 lang_num_norm／ar_num_norm／words 的輸出，不經過 wer_num。

找到的不一致只報不修 (strict xfail，附最小例子)。環境變數：PI5_* 清掉。未在 Windows／Pi 驗證；未用真實資料驗證 (只用合成句)。
"""
import random
import re
import sys
import types
import unicodedata

import pytest

import scoring as S
import stage_cer

SEED = 217_1218


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    import os
    for k in list(os.environ):
        if k.startswith("PI5_"):
            monkeypatch.delenv(k)


def _f(lang):
    return S.lang_num_norm(lang)


def _w(text, lang):
    return stage_cer.words(text, spaced=True, lang=lang)


def _collect(cases, check, limit=8):
    """cases：[(id, …)]；check 回傳 None (通過) 或錯誤字串。回傳最多 limit 條錯誤。"""
    bad = []
    for c in cases:
        msg = check(*c)
        if msg:
            bad.append(msg)
            if len(bad) >= limit:
                break
    return bad


# ================================================================ 阿拉伯文：自己的數詞表 (出處見檔頭)

AR_U_M = {1: "واحد", 2: "اثنان", 3: "ثلاثة", 4: "أربعة", 5: "خمسة", 6: "ستة", 7: "سبعة", 8: "ثمانية", 9: "تسعة"}
AR_U_F = {1: "واحدة", 2: "اثنتان", 3: "ثلاث", 4: "أربع", 5: "خمس", 6: "ست", 7: "سبع", 8: "ثماني", 9: "تسع"}
AR_U_ACC = {2: "اثنين", 2.5: "اثنتين"}          # 2 的受格屬格 (陽、陰)
AR_TENS = {2: ("عشرون", "عشرين"), 3: ("ثلاثون", "ثلاثين"), 4: ("أربعون", "أربعين"), 5: ("خمسون", "خمسين"),
           6: ("ستون", "ستين"), 7: ("سبعون", "سبعين"), 8: ("ثمانون", "ثمانين"), 9: ("تسعون", "تسعين")}
AR_H_PREFIX = {3: ["ثلاث"], 4: ["أربع"], 5: ["خمس"], 6: ["ست"], 7: ["سبع"], 8: ["ثمان", "ثماني"], 9: ["تسع"]}
AR_MONTHS = ["يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو", "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر"]
AR_ORD = {1: "الأول", 2: "الثاني", 3: "الثالث", 4: "الرابع", 5: "الخامس", 6: "السادس", 7: "السابع", 8: "الثامن",
          9: "التاسع", 10: "العاشر"}
AR_ORD_UNIT = {1: "الحادي", **{k: v for k, v in AR_ORD.items() if 2 <= k <= 9}}   # 十幾、幾十幾的序數個位
AR_ORD_UNIT_F = {1: "الحادية", 2: "الثانية", 3: "الثالثة", 4: "الرابعة", 5: "الخامسة", 6: "السادسة", 7: "السابعة",
                 8: "الثامنة", 9: "التاسعة"}
AR_HARAKAT = [chr(c) for c in range(0x064B, 0x0653)] + ["ٰ"]
AR_TATWEEL = "ـ"
# 一般詞 (都不是數字詞、不是月份；「من」「في」單獨用)
AR_FILLER = ["اجتماع", "الشركة", "مدير", "تقرير", "سوق", "المشروع", "يوم", "العمل", "الميزانية", "الحكومة", "قال", "في",
             "من", "على", "هذا", "إلى", "مع", "بعد", "كان", "رئيس", "الوزراء", "اقتصاد", "الطلاب", "جامعة", "مستشفى",
             "أعلن", "إدارة", "آخر", "مؤتمر", "سيارة", "الأسبوع", "المدينة", "كتاب", "دولار"]
AR_FILLER_PRE = [w for w in AR_FILLER if w != "في"]     # 數詞前面不放「في」：「في مئة」會被當成百分比 (見 xfail)


def ar_teen(n, rng, allow_ihda=False):
    u = n - 10
    if u == 1:
        return "أحد عشر" if not allow_ihda or rng.random() < 0.5 else "إحدى عشرة"
    if u == 2:
        return rng.choice(["اثنا عشر", "اثني عشر", "اثنتا عشرة", "اثنتي عشرة"])
    return (AR_U_M[u] + " عشر") if rng.random() < 0.5 else (AR_U_F[u] + " عشرة")


def ar_below100(n, rng, allow_ihda=False):
    if n < 10:
        if n == 2:
            return rng.choice(["اثنان", "اثنين", "اثنتان", "اثنتين"])
        return rng.choice([AR_U_M[n], AR_U_F[n]])
    if n == 10:
        return rng.choice(["عشرة", "عشر"])
    if n < 20:
        return ar_teen(n, rng, allow_ihda)
    t, u = divmod(n, 10)
    tens = rng.choice(AR_TENS[t])
    if u == 0:
        return tens
    unit = rng.choice(["اثنان", "اثنين", "اثنتان"]) if u == 2 else rng.choice([AR_U_M[u], AR_U_F[u]])
    return unit + rng.choice([" و", " و "]) + tens


def ar_hundreds(h, rng):
    if h == 1:
        return rng.choice(["مئة", "مائة"])
    if h == 2:
        return rng.choice(["مئتان", "مئتين", "مائتان", "مائتين"])
    return rng.choice(AR_H_PREFIX[h]) + rng.choice(["", " "]) + rng.choice(["مئة", "مائة"])


def ar_words(n, rng, allow_ihda=False):
    """1–999999 → 阿拉伯文數詞 (隨機挑陽陰、格、و 黏不黏、مئة／مائة)；千位用 ألف／ألفان／آلاف。"""
    if n >= 1000:
        th, r = divmod(n, 1000)
        if th == 1:
            head = "ألف"
        elif th == 2:
            head = rng.choice(["ألفان", "ألفين"])
        elif th <= 10:
            head = (AR_U_M[th] if th < 10 else "عشرة") + " آلاف"
        else:
            head = ar_words(th, rng) + " ألف"
        return head if r == 0 else head + rng.choice([" و", " و "]) + ar_words(r, rng, allow_ihda)
    h, r = divmod(n, 100)
    parts = ([ar_hundreds(h, rng)] if h else []) + ([ar_below100(r, rng, allow_ihda)] if r else [])
    return rng.choice([" و", " و "]).join(parts)


def east(n_str):
    return "".join(chr(0x0660 + int(c)) if c.isdigit() else c for c in n_str)


def persian(n_str):
    return "".join(chr(0x06F0 + int(c)) if c.isdigit() else c for c in n_str)


def add_harakat(text, rng, p=0.5, tatweel=True):
    out = []
    for c in text:
        out.append(c)
        if "ء" <= c <= "ي":
            if tatweel and rng.random() < 0.15:
                out.append(AR_TATWEEL)
            if rng.random() < p:
                out.append(rng.choice(AR_HARAKAT))
    return "".join(out)


def ar_my_norm(text):
    """測試自己的阿拉伯文書寫正規化 (docstring 列的規則)：NFKC、去母音符號與 tatweel、alef 變體 → ا、ى → ي、ة → ه、小寫、空白收成一個。"""
    t = unicodedata.normalize("NFKC", text)
    t = "".join(c for c in t if c not in AR_HARAKAT and c != AR_TATWEEL)
    t = t.translate({ord("أ"): "ا", ord("إ"): "ا", ord("آ"): "ا", ord("ٱ"): "ا", ord("ى"): "ي", ord("ة"): "ه"})
    return re.sub(r"\s+", " ", t.lower()).strip()


# ---------------------------------------------------------------- 阿拉伯文：數值與等價寫法

def test_ar_generator_spot_check():
    """自己的產生器先對幾個寫法 (避免產生器寫錯讓整批假綠)。"""
    rng = random.Random(SEED)
    assert ar_hundreds(3, random.Random(1)) in ("ثلاثمئة", "ثلاث مئة", "ثلاثمائة", "ثلاث مائة")
    assert ar_below100(25, rng).endswith(("عشرون", "عشرين"))
    for n in (1, 12, 25, 100, 345, 999, 1500, 3000, 21000, 999999):
        assert ar_words(n, rng)
    assert east("2026") == "٢٠٢٦" and persian("19") == "۱۹"


@pytest.mark.parametrize("lo", range(1, 1000, 111), ids=lambda v: f"{v}")
def test_ar_words_value_1_999(lo):
    """1–999 每個數 3 種隨機寫法 → lang_num_norm("ar") == str(n)，ar_num_norm 也是。"""
    def check(n, k):
        rng = random.Random(SEED + n * 10 + k)
        src = ar_words(n, rng)
        got, got2 = _f("ar")(src), S.ar_num_norm(src)
        if got != str(n) or got2 != str(n):
            return f"{n}: {src!r} → {got!r} / ar_num_norm {got2!r}"
    cases = [(n, k) for n in range(lo, min(lo + 111, 1000)) for k in range(3)]
    assert _collect(cases, check) == []


def test_ar_words_value_thousands():
    """1000–999999 隨機 400 個 (固定 seed)，含 ألف／ألفان／X آلاف／XX ألف／XXX ألف 和後面的 و。"""
    rng = random.Random(SEED + 1)
    nums = [1000, 2000, 3000, 10000, 11000, 12000, 100000, 1500, 2300, 999999] + [rng.randrange(1000, 10 ** 6) for _ in range(390)]

    def check(n):
        src = ar_words(n, random.Random(SEED + n))
        got = _f("ar")(src)
        if got != str(n):
            return f"{n}: {src!r} → {got!r}"
    assert _collect([(n,) for n in nums], check) == []


def test_ar_million():
    assert _f("ar")("مليون") == "1000000"
    assert _f("ar")("مليونان") == "2000000"
    assert _f("ar")("ثلاثة ملايين") == "3000000"
    assert _f("ar")("مليون وخمسمئة ألف") == "1500000"


@pytest.mark.parametrize("form", ["ascii", "east", "persian"])
def test_ar_digits_value(form):
    """數字本身：0–9、٠–٩、۰–۹ 三種寫法 → str(n)；千分位 , ٬ 和小數點 ٫ 也統一。"""
    conv = {"ascii": str, "east": lambda n: east(str(n)), "persian": lambda n: persian(str(n))}[form]
    rng = random.Random(SEED + 2)
    nums = list(range(0, 120)) + [rng.randrange(120, 10 ** 6) for _ in range(200)]

    def check(n):
        bad = []
        for fn in (_f("ar"), S.ar_num_norm):
            if fn(conv(n)) != str(n):
                bad.append(f"{fn.__name__}({conv(n)!r}) → {fn(conv(n))!r}")
        if n >= 1000:
            s = f"{n:,}"
            sep = s.replace(",", "٬") if form != "ascii" else s
            if form == "east":
                sep = east(sep)
            elif form == "persian":
                sep = persian(sep)
            if _f("ar")(sep) != str(n):
                bad.append(f"千分位 {sep!r} → {_f('ar')(sep)!r}")
        return "; ".join(bad) or None
    assert _collect([(n,) for n in nums], check) == []
    d = {"ascii": "1.5", "east": "١٫٥", "persian": "۱٫۵"}[form]
    assert _f("ar")(d) == "1.5"


@pytest.mark.parametrize("lo", range(1, 1000, 333), ids=lambda v: f"{v}")
def test_ar_words_equal_digit_forms(lo):
    """數字詞 vs 阿拉伯數字／東阿拉伯數字，放在句子裡 → words 相同 (wer_num 看到的詞序列)。"""
    def check(n):
        rng = random.Random(SEED + 3 + n)
        pre, post = rng.choice(AR_FILLER_PRE), rng.choice(["كتاب", "اجتماع", "سيارة", "مدير"])
        a = f"{pre} {ar_words(n, rng)} {post}"
        for b in (f"{pre} {n} {post}", f"{pre} {east(str(n))} {post}"):
            if _w(a, "ar") != _w(b, "ar"):
                return f"{a!r} {_w(a, 'ar')} ≠ {b!r} {_w(b, 'ar')}"
    assert _collect([(n,) for n in range(lo, min(lo + 333, 1000))], check) == []


def test_ar_teens_all_forms():
    """十幾 (11–19) 陽性／陰性、11 的 أحد عشر、12 的四種寫法 → 數值。إحدى عشرة 另見 xfail。"""
    forms = {11: ["أحد عشر", "احد عشر"], 12: ["اثنا عشر", "اثني عشر", "اثنتا عشرة", "اثنتي عشرة"]}
    for u in range(3, 10):
        forms[10 + u] = [AR_U_M[u] + " عشر", AR_U_F[u] + " عشرة", AR_U_M[u] + " عشره"]
    bad = [(s, _f("ar")(s)) for n, ss in forms.items() for s in ss if _f("ar")(s) != str(n)]
    assert bad == []


def test_ar_ordinals_teens_and_tens():
    """序數十幾、幾十幾 (陽性、陰性) → 數字：الخامس عشر → 15、الثامن والعشرين → 28、الحادية عشرة → 11。"""
    bad = []
    for u in range(1, 10):
        for src, want in ((f"{AR_ORD_UNIT[u]} عشر", 10 + u), (f"{AR_ORD_UNIT_F[u]} عشرة", 10 + u),
                          (f"{AR_ORD_UNIT[u]} والعشرين", 20 + u), (f"{AR_ORD_UNIT[u]} و العشرين", 20 + u),
                          (f"{AR_ORD_UNIT[u]} والثلاثين", 30 + u)):
            if _f("ar")(src) != str(want):
                bad.append((src, _f("ar")(src)))
    assert bad == []


def test_ar_single_ordinal_untouched():
    """單獨的序數不是數字 (الطابق الثاني＝二樓)：照書寫正規化，不換。"""
    for u, w in AR_ORD.items():
        src = f"الطابق {w}"
        assert _f("ar")(src) == ar_my_norm(src)


def _ar_days():
    """日期的序數日 1–31：1–10 單字、11–19 十幾、21–29／31 幾十幾 (20、30 另見 xfail)。"""
    days = dict(AR_ORD)
    for u in range(1, 10):
        days[10 + u] = f"{AR_ORD_UNIT[u]} عشر"
        days[20 + u] = f"{AR_ORD_UNIT[u]} والعشرين"
    days[31] = f"{AR_ORD_UNIT[1]} والثلاثين"
    return days


def test_ar_dates_ordinal_equals_digits():
    """日期：「序數 (من) 月份」「N من 月份」「N 月份」三種 → 相同詞序列。所有日 × 所有月。"""
    bad = []
    for d, w in _ar_days().items():
        for m in AR_MONTHS:
            want = _w(f"يوم {d} {m}", "ar")
            for src in (f"يوم {w} من {m}", f"يوم {w} {m}", f"يوم {d} من {m}", f"يوم {east(str(d))} من {m}"):
                if _w(src, "ar") != want:
                    bad.append((src, _w(src, "ar"), want))
    assert bad[:5] == []


@pytest.mark.parametrize("n", [1, 6, 12, 25, 50, 99, 100, 345], ids=str)
def test_ar_percent_forms(n):
    """百分比：數詞＋بالمئة／بالمائة／في المئة、N%、N ٪、東阿拉伯數字٪ → 相同詞序列。"""
    rng = random.Random(SEED + 4 + n)
    w = ar_words(n, rng)
    forms = [f"{w} بالمئة", f"{w} بالمائة", f"{w} في المئة", f"{w} في المائة",
             f"{n}%", f"{n} %", f"{east(str(n))}٪", f"{east(str(n))} ٪", f"{n} بالمئة"]
    outs = {f: _w(f"ارتفع {f} هذا العام", "ar") for f in forms}
    want = _w(f"ارتفع {n}% هذا العام", "ar")
    assert {f: o for f, o in outs.items() if o != want} == {}


def test_ar_money_forms():
    """金額：數詞＋貨幣詞 vs 數字＋貨幣詞；「1.5 مليون」vs「مليون وخمسمئة ألف」；千分位。"""
    rng = random.Random(SEED + 5)
    pairs = [(f"{ar_words(n, rng)} {cur}", f"{n} {cur}") for n in (5, 25, 150, 999, 1500, 25000)
             for cur in ("دولار", "ريال", "جنيه")]
    pairs += [("1.5 مليون دولار", "مليون وخمسمئة ألف دولار"), ("1,500 ريال", "ألف وخمسمئة ريال"),
              ("١٬٥٠٠ ريال", "1500 ريال"), ("2 مليون", "مليونان")]
    bad = [(a, b, _w(a, "ar"), _w(b, "ar")) for a, b in pairs if _w(a, "ar") != _w(b, "ar")]
    assert bad == []


# ---------------------------------------------------------------- 阿拉伯文：母音符號、冪等、非數字詞

@pytest.mark.parametrize("which", ["lang", "ar_num_norm"])
def test_ar_harakat_invariant(which):
    """數詞、日期、百分比、一般詞加隨機母音符號 (U+064B–0652、U+0670) 和 tatweel → 輸出和不加時相同。"""
    fn = _f("ar") if which == "lang" else S.ar_num_norm
    rng = random.Random(SEED + 6)
    srcs = [ar_words(n, rng) for n in list(range(1, 200)) + [rng.randrange(200, 10 ** 6) for _ in range(150)]]
    srcs += [f"{rng.choice(AR_FILLER)} {ar_words(rng.randrange(1, 100), rng)} بالمئة" for _ in range(30)]
    srcs += [" ".join(rng.sample(AR_FILLER, 5)) for _ in range(30)]
    if which == "lang":
        srcs += [f"{w} من {m}" for w in _ar_days().values() for m in rng.sample(AR_MONTHS, 2)]

    def check(src, k):
        dec = add_harakat(src, random.Random(SEED + k))
        if fn(dec) != fn(src):
            return f"{src!r} → {fn(src)!r}；加母音 {dec!r} → {fn(dec)!r}"
    assert _collect([(s, k) for k, s in enumerate(srcs)], check) == []


def _ar_random_sentence(rng):
    parts = []
    for _ in range(rng.randrange(3, 9)):
        r = rng.random()
        if r < 0.45:
            parts.append(rng.choice(AR_FILLER))
        elif r < 0.75:
            parts.append(ar_words(rng.randrange(1, 10 ** 5), rng))
        elif r < 0.85:
            n = str(rng.randrange(0, 10 ** 4))
            parts.append(rng.choice([n, east(n), persian(n)]))
        elif r < 0.92:
            parts.append(f"{rng.randrange(1, 100)}%")
        else:
            parts.append(f"{rng.choice(list(_ar_days().values()))} من {rng.choice(AR_MONTHS)}")
    return " ".join(parts)


@pytest.mark.parametrize("which", ["lang", "ar_num_norm"])
def test_ar_idempotent(which):
    fn = _f("ar") if which == "lang" else S.ar_num_norm
    rng = random.Random(SEED + 7)

    def check(src):
        once = fn(src)
        if fn(once) != once:
            return f"{src!r} → {once!r} → {fn(once)!r}"
    assert _collect([(_ar_random_sentence(rng),) for _ in range(400)], check) == []


def test_ar_non_number_words_unchanged():
    """只含一般詞 → 和測試自己的書寫正規化相同；中間插一個數詞 → 其他詞不變、數詞變 str(n)。"""
    rng = random.Random(SEED + 8)

    def check(k):
        a, b = rng.sample(AR_FILLER_PRE, rng.randrange(1, 5)), rng.sample(AR_FILLER, rng.randrange(1, 5))
        plain = " ".join(a + b)
        if _f("ar")(plain) != ar_my_norm(plain):
            return f"一般詞 {plain!r} → {_f('ar')(plain)!r}，預期 {ar_my_norm(plain)!r}"
        n = rng.randrange(1, 1000)
        src = " ".join(a) + " " + ar_words(n, rng) + " " + " ".join(b)
        want = " ".join([ar_my_norm(" ".join(a)), str(n), ar_my_norm(" ".join(b))])
        if _f("ar")(src) != want:
            return f"{src!r} → {_f('ar')(src)!r}，預期 {want!r}"
    assert _collect([(k,) for k in range(300)], check) == []


# ================================================================ 馬來文

MS_U = {1: "satu", 2: "dua", 3: "tiga", 4: "empat", 5: "lima", 6: "enam", 7: "tujuh", 8: "lapan", 9: "sembilan"}
MS_FILLER = ["mesyuarat", "syarikat", "kerajaan", "projek", "pelajar", "hari", "ini", "itu", "dan", "yang", "untuk",
             "dengan", "dalam", "akan", "telah", "bank", "ekonomi", "rakyat", "menteri", "bandar", "sekolah", "harga",
             "minyak", "laporan", "Kuala", "Lumpur", "tahun", "orang"]
MS_MONTHS = ["Januari", "Februari", "Mac", "April", "Mei", "Jun", "Julai", "Ogos", "September", "Oktober", "November", "Disember"]


def ms_unit(u, rng):
    return "delapan" if u == 8 and rng.random() < 0.3 else MS_U[u]


def ms_words(n, rng):
    """1–999999 → 馬來文數詞。"""
    if n >= 1000:
        th, r = divmod(n, 1000)
        head = "seribu" if th == 1 else ms_words(th, rng) + " ribu"
        return head if r == 0 else head + " " + ms_words(r, rng)
    h, r = divmod(n, 100)
    parts = []
    if h:
        parts.append("seratus" if h == 1 else ms_unit(h, rng) + " ratus")
    if r:
        if r < 10:
            parts.append(ms_unit(r, rng))
        elif r == 10:
            parts.append("sepuluh")
        elif r == 11:
            parts.append("sebelas")
        elif r < 20:
            parts.append(ms_unit(r - 10, rng) + " belas")
        else:
            t, u = divmod(r, 10)
            parts.append(ms_unit(t, rng) + " puluh" + ("" if u == 0 else " " + ms_unit(u, rng)))
    return " ".join(parts)


@pytest.mark.parametrize("lo", range(1, 1000, 333), ids=lambda v: f"{v}")
def test_ms_words_value_1_999(lo):
    def check(n, k):
        src = ms_words(n, random.Random(SEED + 20 + n * 10 + k))
        got = _f("ms")(src)
        if got != str(n):
            return f"{n}: {src!r} → {got!r}"
    assert _collect([(n, k) for n in range(lo, min(lo + 333, 1000)) for k in range(2)], check) == []


def test_ms_words_value_thousands_and_juta():
    rng = random.Random(SEED + 21)
    nums = [1000, 2000, 10000, 11000, 12000, 100000, 1990, 2300, 999999] + [rng.randrange(1000, 10 ** 6) for _ in range(300)]
    bad = [(n, ms_words(n, random.Random(n)), _f("ms")(ms_words(n, random.Random(n))))
           for n in nums if _f("ms")(ms_words(n, random.Random(n))) != str(n)]
    assert bad[:5] == []
    assert _f("ms")("sejuta") == _f("ms")("satu juta") == "1000000"
    assert _f("ms")("dua juta lima ratus ribu") == _f("ms")("2.5 juta") == "2500000"


def test_ms_digit_forms():
    """千分位 1,000／1.000、2,5 juta → 同一個數。"""
    for n in (1000, 1500, 25000, 999999):
        s = f"{n:,}"
        assert _f("ms")(s) == _f("ms")(s.replace(",", ".")) == str(n)


@pytest.mark.parametrize("lo", range(1, 1000, 500), ids=lambda v: f"{v}")
def test_ms_words_equal_digit_forms(lo):
    def check(n):
        rng = random.Random(SEED + 22 + n)
        pre, post = rng.choice(MS_FILLER), rng.choice(["orang", "pelajar", "tahun"])
        a, b = f"{pre} {ms_words(n, rng)} {post}", f"{pre} {n} {post}"
        if _w(a, "ms") != _w(b, "ms"):
            return f"{a!r} {_w(a, 'ms')} ≠ {b!r} {_w(b, 'ms')}"
    assert _collect([(n,) for n in range(lo, min(lo + 500, 1000))], check) == []


def test_ms_percent_date_money():
    rng = random.Random(SEED + 23)
    pairs = []
    for n in (1, 6, 15, 25, 50, 99, 100):
        w = ms_words(n, rng)
        pairs += [(f"naik {w} peratus", f"naik {n}%"), (f"naik {w} persen", f"naik {n} %"), (f"naik {w} peratus", f"naik {n} peratus")]
    for d in range(1, 32):
        m = rng.choice(MS_MONTHS)
        pairs.append((f"pada {ms_words(d, rng)} {m}", f"pada {d} {m}"))
    for n in (5, 25, 150, 1500, 25000):
        pairs += [(f"RM {ms_words(n, rng)}", f"RM {n}"), (f"{ms_words(n, rng)} ringgit", f"{n:,} ringgit")]
    bad = [(a, b, _w(a, "ms"), _w(b, "ms")) for a, b in pairs if _w(a, "ms") != _w(b, "ms")]
    assert bad == []


def test_ms_idempotent():
    rng = random.Random(SEED + 24)

    def sent():
        parts = []
        for _ in range(rng.randrange(3, 9)):
            r = rng.random()
            parts.append(rng.choice(MS_FILLER) if r < 0.45 else ms_words(rng.randrange(1, 10 ** 6), rng) if r < 0.8
                         else f"{rng.randrange(1, 100)}%" if r < 0.9 else f"{rng.randrange(1000, 10 ** 6):,}")
        return " ".join(parts)

    def check(src):
        once = _f("ms")(src)
        if _f("ms")(once) != once:
            return f"{src!r} → {once!r} → {_f('ms')(once)!r}"
    assert _collect([(sent(),) for _ in range(400)], check) == []


def test_ms_non_number_words_unchanged():
    rng = random.Random(SEED + 25)

    def check(k):
        a, b = rng.sample(MS_FILLER, rng.randrange(1, 5)), rng.sample(MS_FILLER, rng.randrange(1, 5))
        plain = " ".join(a + b)
        if _f("ms")(plain) != plain.lower():
            return f"{plain!r} → {_f('ms')(plain)!r}"
        n = rng.randrange(1, 10 ** 5)
        src = f"{' '.join(a)} {ms_words(n, rng)} {' '.join(b)}"
        want = f"{' '.join(a).lower()} {n} {' '.join(b).lower()}"
        if _f("ms")(src) != want:
            return f"{src!r} → {_f('ms')(src)!r}，預期 {want!r}"
    assert _collect([(k,) for k in range(300)], check) == []


# ================================================================ 法文

FR_0_16 = ["zéro", "un", "deux", "trois", "quatre", "cinq", "six", "sept", "huit", "neuf", "dix", "onze", "douze", "treize",
           "quatorze", "quinze", "seize"]
FR_TENS = {2: "vingt", 3: "trente", 4: "quarante", 5: "cinquante", 6: "soixante"}
FR_BE = {7: "septante", 8: "huitante", 9: "nonante"}
FR_FILLER = ["réunion", "entreprise", "le", "la", "les", "de", "du", "gouvernement", "projet", "budget", "économie",
             "ville", "école", "prix", "rapport", "année", "semaine", "mois", "été", "très", "aujourd'hui", "élèves",
             "président", "Paris", "marché", "selon", "pour", "et"]
FR_MONTHS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre"]


def fr_below100(n, style, h90=False):
    """0–99 → 法文。style：std 傳統、be 比利時／瑞士 (septante／huitante／nonante)；h90＝1990 改革 (et 也用連字號)。"""
    et = "-et-" if h90 else " et "
    if n <= 16:
        return FR_0_16[n]
    if n < 20:
        return "dix-" + FR_0_16[n - 10]
    t, u = divmod(n, 10)
    if style == "be" and t >= 7:
        base = FR_BE[t]
    elif t == 7 or t == 9:
        base = "soixante" if t == 7 else "quatre-vingt"
        rest = 10 + u
        if t == 7 and u == 1:
            return "soixante" + et + "onze"
        return base + "-" + (FR_0_16[rest] if rest <= 16 else "dix-" + FR_0_16[rest - 10])
    elif t == 8:
        return "quatre-vingts" if u == 0 else "quatre-vingt-" + FR_0_16[u]
    else:
        base = FR_TENS[t]
    if u == 0:
        return base
    if u == 1:
        return base + et + "un"
    return base + "-" + FR_0_16[u]


def fr_words(n, rng, style=None):
    """0–999999 → 法文數詞。style 不給時隨機：std 傳統、be 比利時／瑞士、h90 1990 全連字號。"""
    style = style or rng.choice(["std", "std", "be", "h90"])
    h90 = style == "h90"
    sep = "-" if h90 else " "            # 百、千之間
    sty = "be" if style == "be" else "std"
    if n >= 1000:
        th, r = divmod(n, 1000)
        head = "mille" if th == 1 else fr_words_inner(th, sty, sep, h90) + sep + "mille"
        return head if r == 0 else head + sep + fr_words_inner(r, sty, sep, h90)
    return fr_words_inner(n, sty, sep, h90)


def fr_words_inner(n, sty, sep, h90):
    h, r = divmod(n, 100)
    parts = []
    if h:
        parts.append("cent" if h == 1 else FR_0_16[h] + sep + ("cents" if r == 0 else "cent"))
    if r or not h:
        parts.append(fr_below100(r, sty, h90))
    return sep.join(parts)


def fr_ordinal(n, rng):
    """2–999 → 序數詞：基數最後一個詞改 -ième (cinq → cinquième、neuf → neuvième、un → unième、去掉 e 與複數 s)。"""
    w = fr_words(n, rng, style=rng.choice(["std", "h90"]))
    m = re.search(r"([a-zé]+)$", w)
    last = m.group(1)
    stem = {"cinq": "cinqu", "neuf": "neuv", "cents": "cent", "vingts": "vingt"}.get(last, last)
    stem = stem[:-1] if stem.endswith("e") else stem
    return w[:m.start()] + stem + "ième"


def test_fr_generator_spot_check():
    rng = random.Random(SEED)
    assert fr_words(71, rng, "std") == "soixante et onze"
    assert fr_words(80, rng, "std") == "quatre-vingts"
    assert fr_words(81, rng, "std") == "quatre-vingt-un"
    assert fr_words(99, rng, "std") == "quatre-vingt-dix-neuf"
    assert fr_words(200, rng, "std") == "deux cents" and fr_words(201, rng, "std") == "deux cent un"
    assert fr_words(221, rng, "h90") == "deux-cent-vingt-et-un"
    assert fr_words(75, rng, "be") == "septante-cinq" and fr_words(91, rng, "be") == "nonante et un"
    assert fr_words(1999, rng, "std") == "mille neuf cent quatre-vingt-dix-neuf"
    o = fr_ordinal(5, random.Random(1))
    assert o == "cinquième"
    assert fr_ordinal(9, random.Random(1)) == "neuvième" and fr_ordinal(21, random.Random(1)).endswith("unième")
    assert fr_ordinal(80, random.Random(1)) == "quatre-vingtième" and fr_ordinal(200, random.Random(1)).endswith("centième")


@pytest.mark.parametrize("lo", range(0, 1000, 250), ids=lambda v: f"{v}")
def test_fr_words_value_0_999(lo):
    """0–999 每個數 std／be／h90 三種寫法 → lang_num_norm("fr") == str(n)。"""
    def check(n, style):
        src = fr_words(n, random.Random(SEED + n), style)
        got = _f("fr")(src)
        if got != str(n):
            return f"{n} {style}: {src!r} → {got!r}"
    assert _collect([(n, s) for n in range(lo, min(lo + 250, 1000)) for s in ("std", "be", "h90")], check) == []


def test_fr_words_value_thousands():
    rng = random.Random(SEED + 30)
    nums = [1000, 2000, 21000, 100000, 200000, 1999, 2026, 999999] + [rng.randrange(1000, 10 ** 6) for _ in range(300)]

    def check(n):
        src = fr_words(n, random.Random(SEED + n))
        if _f("fr")(src) != str(n):
            return f"{n}: {src!r} → {_f('fr')(src)!r}"
    assert _collect([(n,) for n in nums], check) == []
    assert _f("fr")("un million deux cent mille") == "1200000"
    assert _f("fr")("deux millions cinq cent mille") == _f("fr")("2,5 millions") == "2500000"


def test_fr_ordinals_equal_digits():
    """序數 2–999 的 -ième (單、複數) vs 「Ne」「Nème」「N」→ 相同；premier／première／1er／1re → 1。"""
    bad = []
    for n in range(2, 1000):
        rng = random.Random(SEED + 31 + n)
        w = fr_ordinal(n, rng)
        want = _w(f"le {n} étage", "fr")
        for src in (f"le {w} étage", f"les {w}s étages", f"le {n}e étage", f"le {n}ème étage"):
            got = _w(src, "fr")
            if got != (want if "étages" not in src else _w(f"les {n} étages", "fr")):
                bad.append((src, got))
    assert bad[:5] == []
    for src in ("le premier", "la première", "le 1er", "la 1re", "la 1ère", "les premiers"):
        assert _w(src, "fr")[-1] == "1", src


def test_fr_ordinal_does_not_merge_with_next_number():
    """序數後面接基數：分開 (vingt-deuxième cinq → 22 5，和「22e 5」一樣)，不合成 27。"""
    bad = []
    for n in (2, 5, 20, 22, 31, 80, 99):
        for m in (1, 3, 5, 9):
            rng = random.Random(n * 100 + m)
            src = f"{fr_ordinal(n, rng)} {FR_0_16[m]}"
            if _f("fr")(src) != f"{n} {m}":
                bad.append((src, _f("fr")(src)))
    assert bad == []


def test_fr_premier_ministre_untouched():
    for src in ("le premier ministre", "la première ministre", "les premiers ministres", "la seconde", "le second"):
        out = _f("fr")(src)
        assert "1" not in out, (src, out)


def test_fr_dates_percent_money():
    rng = random.Random(SEED + 32)
    pairs = []
    for d in range(2, 32):
        m = rng.choice(FR_MONTHS)
        pairs.append((f"le {fr_words(d, rng, 'std')} {m}", f"le {d} {m}"))
    pairs += [(f"le premier {m}", f"le 1er {m}") for m in FR_MONTHS]
    for n in (1, 6, 15, 25, 71, 99, 100):
        w = fr_words(n, rng, "std")
        pairs += [(f"{w} pour cent", f"{n} %"), (f"{w} pour cent", f"{n}%"), (f"{w} %", f"{n} pour cent")]
    for n in (5, 20, 80, 150, 1500, 25000):
        pairs.append((f"{fr_words(n, rng, 'std')} euros", f"{n} euros"))
    for n in (1000, 25000, 1000000):
        g = f"{n:,}"
        for sp in (" ", ".", " ", " "):
            pairs.append((f"{g.replace(',', sp)} euros", f"{n} euros"))
    pairs += [("mille euros", "1 000 euros"), ("un million d'euros", "1 000 000 d'euros")]
    bad = [(a, b, _w(a, "fr"), _w(b, "fr")) for a, b in pairs if _w(a, "fr") != _w(b, "fr")]
    assert bad == []


def test_fr_idempotent():
    rng = random.Random(SEED + 33)

    def sent():
        """兩個數之間一定隔一個一般詞 (相鄰的「數 三位數」會被千分位空白規則合併，另見 xfail)。"""
        parts = []
        for _ in range(rng.randrange(3, 9)):
            r = rng.random()
            parts.append(fr_words(rng.randrange(0, 10 ** 6), rng) if r < 0.5 else fr_ordinal(rng.randrange(2, 1000), rng)
                         if r < 0.7 else f"{rng.randrange(1, 100)} %" if r < 0.85 else f"le {rng.randrange(2, 32)}e")
            parts.append(rng.choice([w for w in FR_FILLER if w not in ("pour", "et")]))
        return " ".join(parts)

    def check(src):
        once = _f("fr")(src)
        if _f("fr")(once) != once:
            return f"{src!r} → {once!r} → {_f('fr')(once)!r}"
    assert _collect([(sent(),) for _ in range(400)], check) == []


def test_fr_non_number_words_unchanged():
    rng = random.Random(SEED + 34)

    def my(s):
        return unicodedata.normalize("NFKC", s).lower()

    def check(k):
        a, b = rng.sample(FR_FILLER, rng.randrange(1, 5)), rng.sample(FR_FILLER, rng.randrange(1, 5))
        # 「pour」後面接數字會被當成「pour cent」的一部分嗎？不接 cent 時不會；但 a 的結尾若是 pour 而數字是 cent… 避開：
        plain = " ".join(a + b)
        if _f("fr")(plain) != my(plain):
            return f"{plain!r} → {_f('fr')(plain)!r}"
        n = rng.randrange(2, 10 ** 5)
        src = f"{' '.join(a)} {fr_words(n, rng)} {' '.join(b)}"
        want = f"{my(' '.join(a))} {n} {my(' '.join(b))}"
        if _f("fr")(src) != want:
            return f"{src!r} → {_f('fr')(src)!r}，預期 {want!r}"
    assert _collect([(k,) for k in range(300)], check) == []


# ================================================================ wer_num (經 rapidfuzz；Mac 用假的)

def _fake_distance(a, b, **_kw):
    """假 rapidfuzz 用：兩列滾動 DP；不呼叫 scoring.levenshtein。"""
    a, b = list(a), list(b)
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i] + [0] * len(b)
        for j, y in enumerate(b, 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (0 if x == y else 1))
        prev = cur
    return prev[-1]


@pytest.fixture
def fake_lev(monkeypatch):
    """沒有 rapidfuzz 才放假的 (只在這個檔、這條測試期間)；只有 distance，不假 opcodes。回傳 'real' 或 'fake'。"""
    try:
        import rapidfuzz.distance  # noqa: F401
        return "real"
    except ImportError:
        pass
    root = types.ModuleType("rapidfuzz")
    dist = types.ModuleType("rapidfuzz.distance")
    lev = types.ModuleType("rapidfuzz.distance.Levenshtein")
    lev.distance = _fake_distance
    dist.Levenshtein = lev
    root.distance = dist
    for name, mod in (("rapidfuzz", root), ("rapidfuzz.distance", dist), ("rapidfuzz.distance.Levenshtein", lev)):
        monkeypatch.setitem(sys.modules, name, mod)
    return "fake"


def test_fake_distance_matches_own_check():
    assert _fake_distance("kitten", "sitting") == 3
    assert _fake_distance(["a", "b"], ["b"]) == 1 and _fake_distance([], ["x", "y"]) == 2


@pytest.mark.parametrize("lang, ref, hyp", [
    ("ar", "اشترى خمسة وعشرين كتابا في الثاني من سبتمبر", "اشترى 25 كتابا في 2 سبتمبر"),
    ("ar", "ارتفع بنسبة ستة بالمئة", "ارتفع بنسبة ٦٪"),
    ("ar", "دفع ألف وخمسمئة ريال", "دفع 1500 ريال"),
    ("ms", "dua puluh lima orang hadir pada lima belas Ogos", "25 orang hadir pada 15 Ogos"),
    ("ms", "harga naik enam peratus", "harga naik 6%"),
    ("fr", "le vingt-deuxième étage coûte quatre-vingt-dix-neuf euros", "le 22e étage coûte 99 euros"),
    ("fr", "septante-cinq pour cent", "75 %"),
], ids=["ar-date", "ar-pct", "ar-money", "ms-date", "ms-pct", "fr-ord", "fr-pct"])
def test_wer_num_spelling_only_is_zero(fake_lev, lang, ref, hyp):
    """只差寫法 → wer_num 0 (Mac 用假 Levenshtein)。受格「ألفا」見 xfail。"""
    assert stage_cer.wer_num(ref, hyp, True, lang=lang) == 0.0


@pytest.mark.parametrize("lang, ref, hyp, want", [
    ("ar", "اشترى خمسة وعشرين كتابا", "اشترى 26 كتابا", round(1 / 3, 4)),
    ("ms", "dua puluh lima orang", "26 orang", 0.5),
    ("fr", "quatre-vingt-dix-neuf euros", "98 euros", 0.5),
], ids=["ar", "ms", "fr"])
def test_wer_num_different_number_still_error(fake_lev, lang, ref, hyp, want):
    """數字本身錯了照算：一個數字詞錯 → 1／參考稿詞數。"""
    assert stage_cer.wer_num(ref, hyp, True, lang=lang) == want


# ================================================================ 找到的不一致 (只報不修)

@pytest.mark.xfail(strict=True, reason="P217 產品缺口：陰性 11「إحدى」先被 _AR_NORM 換成「احدي」(ى → ي)，_AR_WORDS 只有「احدى」，查不到 → 「احدي 10」")
@pytest.mark.parametrize("src, want", [("إحدى عشرة", "11"), ("إحدى عشرة سنة", "11 سنه"), ("مئة وإحدى عشرة", "111"),
                                       ("إحدى وعشرون", "21")], ids=["11f", "11f-noun", "111f", "21f"])
def test_xfail_ar_ihda_feminine_eleven(src, want):
    assert _f("ar")(src) == want


@pytest.mark.xfail(strict=True, reason="P217 產品缺口：千、百萬的受格「ألفًا／مليونًا」(11–99 後面的寫法) 不在詞表，"
                                       "「خمسة عشر ألفًا」→「15 الفا」對不上「15000」")
@pytest.mark.parametrize("src, want", [("خمسة عشر ألفًا", "15000"), ("عشرون ألفا", "20000"), ("خمسة وعشرين ألفا", "25000"),
                                       ("عشرون مليونا", "20000000")], ids=["15k", "20k", "25k", "20M"])
def test_xfail_ar_accusative_thousand(src, want):
    assert _f("ar")(src) == want


@pytest.mark.xfail(strict=True, reason="P217 產品缺口：200 的屬格連接形「مئتي／مائتي」(مئتي دولار) 不在詞表 (有 مئتين、مئتا)")
@pytest.mark.parametrize("src, want", [("مئتي دولار", "200 دولار"), ("مائتي ريال", "200 ريال")], ids=["mi2tay", "mia2tay"])
def test_xfail_ar_construct_two_hundred(src, want):
    assert _f("ar")(src) == want


@pytest.mark.xfail(strict=True, reason="P217 產品缺口：_AR_PERCENT_RE 的「في／ب」＋「(ال)مئة」沒有冠詞也算百分比 → "
                                       "「في مئة يوم」(在一百天)、「بمئة دولار」(用一百美元) 變成「بالمئه」，100 這個數不見")
@pytest.mark.parametrize("src, want", [("في مئة يوم", "في 100 يوم"), ("بمئة دولار", None), ("اشتراه بمائة ريال", None)],
                         ids=["fi-100-days", "bi-100-usd", "bi-100-sar"])
def test_xfail_ar_bare_hundred_not_percent(src, want):
    out = _f("ar")(src)
    if want is not None:
        assert out == want
    else:
        assert "بالمئه" not in out and "100" in out


@pytest.mark.xfail(strict=True, reason="P217 產品缺口：lang_num_norm(\"ar\") 先做 ar_text_norm (ة → ه)，_AR_PERCENT_RE 列的口語「مية」"
                                       "永遠比不到 (已變成「ميه」)；ar_num_norm 單獨用時認得")
@pytest.mark.parametrize("src", ["ستة بالمية", "خمس وعشرون بالمية", "ستة في المية"], ids=["6", "25", "fi-6"])
def test_xfail_ar_colloquial_miya_percent(src):
    n = S.ar_num_norm(src).split()[0]
    assert _w(src, "ar") == _w(f"{n}%", "ar")


@pytest.mark.xfail(strict=True, reason="P217 已知限制：fr_num_norm 的千分位空白「(?<=\\d)\\s(?=\\d{3}\\b)」在第二次正規化時"
                                       "把相鄰兩個數 (前一個是序數或數字、後一個剛好三位) 合併 → 不冪等")
@pytest.mark.parametrize("src", ["le 2e trois cents", "le vingt-quatrième neuf cent vingt-cinquième", "438 deux cents"],
                         ids=["2e-300", "ord-ord", "digits-words"])
def test_xfail_fr_adjacent_numbers_idempotent(src):
    once = _f("fr")(src)
    assert _f("fr")(once) == once


@pytest.mark.xfail(strict=True, reason="P217 缺口 (docstring 沒宣稱)：日期的序數 20、30「العشرين／الثلاثين من 月份」不換；21–29、31 有換")
@pytest.mark.parametrize("d, w", [(20, "العشرين"), (30, "الثلاثين")], ids=["20", "30"])
def test_xfail_ar_date_twentieth_thirtieth(d, w):
    assert _w(f"يوم {w} من مايو", "ar") == _w(f"يوم {d} مايو", "ar")


@pytest.mark.xfail(strict=True, reason="P217 缺口 (docstring 沒宣稱)：馬來文序數 kedua／ke-2 寫法不統一 (kedua 一個詞、ke-2 變 ke 2)")
@pytest.mark.parametrize("a, b", [("kali kedua", "kali ke-2"), ("tingkat ketiga", "tingkat ke-3")], ids=["2", "3"])
def test_xfail_ms_ordinal_ke(a, b):
    assert _w(a, "ms") == _w(b, "ms")
