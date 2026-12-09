"""P125：把整數、序數、月份日期寫成英文字的產生器 (測試共用，不是測試檔)。
寫法變體：hyphen (twenty-two／twenty two)、and (one hundred and five)、a hundred／a thousand、
twelve hundred (1100–9900 的「幾百」說法)、大小寫。另有不該換的反例：小數的 point、不是日期的 second、
逐字唸的數字、two-way 這類複合詞、鐘點、年份、範圍 (between X and Y)。"""
import random
from typing import Iterator, List, NamedTuple, Optional, Tuple

UNITS = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
         "seventeen eighteen nineteen").split()
TENS = {20: "twenty", 30: "thirty", 40: "forty", 50: "fifty", 60: "sixty", 70: "seventy", 80: "eighty", 90: "ninety"}
ORD_WORD = {"one": "first", "two": "second", "three": "third", "four": "fourth", "five": "fifth", "six": "sixth",
            "seven": "seventh", "eight": "eighth", "nine": "ninth", "ten": "tenth", "eleven": "eleventh",
            "twelve": "twelfth", "thirteen": "thirteenth", "fourteen": "fourteenth", "fifteen": "fifteenth",
            "sixteen": "sixteenth", "seventeen": "seventeenth", "eighteen": "eighteenth", "nineteen": "nineteenth",
            "twenty": "twentieth", "thirty": "thirtieth", "forty": "fortieth", "fifty": "fiftieth", "sixty": "sixtieth",
            "seventy": "seventieth", "eighty": "eightieth", "ninety": "ninetieth", "hundred": "hundredth",
            "thousand": "thousandth"}
SMALL_ORDINALS = ("first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth")
MONTHS = ("January February March April May June July August September October November December").split()
SCALES = ("hundred", "thousand", "million", "billion")


class Style(NamedTuple):
    hyphen: bool = True          # twenty-two／twenty two
    and_: bool = False           # one hundred and five、one thousand and five
    a_lead: bool = False         # a hundred、a thousand、a hundred thousand (最前面的 one 說成 a)
    hundreds: bool = False       # twelve hundred fifty (1100–9999，百位不是 0)
    case: str = "lower"          # lower／cap (句首)／title／upper


def _below_100(n: int, hyphen: bool) -> List[str]:
    if n < 20:
        return [UNITS[n]]
    tens, unit = TENS[n - n % 10], n % 10
    if not unit:
        return [tens]
    return [f"{tens}-{UNITS[unit]}"] if hyphen else [tens, UNITS[unit]]


def _below_1000(n: int, s: Style) -> List[str]:
    out: List[str] = []
    if n >= 100:
        out += [UNITS[n // 100], "hundred"]
        if n % 100 and s.and_:
            out.append("and")
    if n % 100:
        out += _below_100(n % 100, s.hyphen)
    return out


def cardinal_words(n: int, s: Style = Style()) -> List[str]:
    """1–999,999 的英文寫法 (空白分隔的詞；hyphen 的「twenty-two」算一個詞)。"""
    assert 0 < n < 10 ** 6
    if s.hundreds and 1100 <= n <= 9999 and n // 100 % 10:
        out = _below_100(n // 100, s.hyphen) + ["hundred"]
        if n % 100:
            out += (["and"] if s.and_ else []) + _below_100(n % 100, s.hyphen)
    else:
        hi, lo = divmod(n, 1000)
        out = _below_1000(hi, s) + ["thousand"] if hi else []
        if lo:
            if hi and lo < 100 and s.and_:
                out.append("and")
            out += _below_1000(lo, s)
    if s.a_lead and out[0] == "one" and len(out) > 1 and out[1] in ("hundred", "thousand"):
        out[0] = "a"
    return out


def apply_case(text: str, case: str) -> str:
    if case == "cap":
        return text[:1].upper() + text[1:]
    if case == "title":
        return "-".join(" ".join(w[:1].upper() + w[1:] if w not in ("and", "a") else w for w in part.split(" "))
                        for part in text.split("-"))
    return text.upper() if case == "upper" else text


def cardinal(n: int, s: Style = Style()) -> str:
    return apply_case(" ".join(cardinal_words(n, s)), s.case)


def tokens(phrase: str) -> List[str]:
    """數字詞 (不含 and、a)：決定「是不是連著兩個以上」。"""
    return [w for w in phrase.lower().replace("-", " ").split() if w not in ("and", "a")]


def ordinal(n: int, s: Style = Style()) -> str:
    """序數：最後一個詞換成序數詞 (twenty-first、one hundred and second、two hundredth)。"""
    words = cardinal_words(n, s)
    last = words[-1]
    if "-" in last:
        head, unit = last.rsplit("-", 1)
        words[-1] = f"{head}-{ORD_WORD[unit]}"
    else:
        words[-1] = ORD_WORD[last]
    return apply_case(" ".join(words), s.case)


def ordinal_suffix(n: int) -> str:
    return "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")


def all_styles(cases: Tuple[str, ...] = ("lower",)) -> Iterator[Style]:
    for hyphen in (True, False):
        for and_ in (False, True):
            for a_lead in (False, True):
                for hundreds in (False, True):
                    for case in cases:
                        yield Style(hyphen, and_, a_lead, hundreds, case)


def distinct_cardinals(n: int, cases: Tuple[str, ...] = ("lower",)) -> List[Tuple[Style, str]]:
    """n 的各種寫法 (同一個字串只留第一個 Style)。"""
    seen, out = set(), []
    for s in all_styles(cases):
        text = cardinal(n, s)
        if text not in seen:
            seen.add(text)
            out.append((s, text))
    return out


def sample_numbers(rng: random.Random, extra: int) -> List[int]:
    """1–1,200 全部，加上各量級的邊界與 extra 個亂數 (1–999,999)。"""
    edges = [1999, 2000, 2001, 2024, 9999, 10000, 10001, 10100, 11000, 12345, 19999, 20000, 99999, 100000, 100001,
             100100, 101000, 110000, 150000, 199999, 200000, 500000, 800000, 900001, 999000, 999999]
    out = list(range(1, 1201)) + edges
    for _ in range(extra):
        hi = 10 ** rng.randint(2, 6)
        out.append(rng.randrange(1, hi))
    return out


# ---- 不該換的反例 ----
def digit_string(rng: random.Random, length: Optional[int] = None) -> str:
    """逐字唸的數字 (電話、房號、型號)：one two three、five five five zero one two three。長度 3 以上。"""
    k = length or rng.randint(3, 11)
    return " ".join(UNITS[rng.randrange(10)] for _ in range(k))


def decimal(rng: random.Random, s: Style = Style()) -> str:
    """小數：twenty two point five、zero point two five、one hundred and five point seven five。"""
    whole = rng.choice([0, rng.randrange(1, 20), rng.randrange(20, 100), rng.randrange(100, 1000), rng.randrange(1000, 100000)])
    head = cardinal(whole, s) if whole else "zero"
    frac = " ".join(UNITS[rng.randrange(10)] for _ in range(rng.randint(1, 4)))
    return f"{head} point {frac}"


def clock(rng: random.Random, s: Style = Style()) -> str:
    """鐘點：two twenty、seven forty-five、twelve fifteen (小時 1–12，分 10–59)。"""
    return f"{UNITS[rng.randint(1, 12)]} {cardinal(rng.randint(10, 59), s)}"


def year_pair(rng: random.Random, s: Style = Style()) -> str:
    """兩段唸的年份：nineteen eighty-four、twenty twenty-four、twenty ten (後兩位 10–99)。"""
    return f"{cardinal(rng.choice([11, 12, 13, 14, 15, 16, 17, 18, 19, 20]), s)} {cardinal(rng.randint(10, 99), s)}"


COMPOUND_TAILS = ("way", "time", "step", "year", "day", "hour", "page", "sided", "fold", "person", "week", "month",
                  "minute", "point", "part", "stage", "tier", "seat", "door", "layer")


def compound(rng: random.Random) -> str:
    """two-way、three-step、one-time、first-time 這類複合詞 (數字詞只有一個)。"""
    head = rng.choice(["one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "twenty", "thirty",
                       "first", "second", "third"])
    return f"{head}-{rng.choice(COMPOUND_TAILS)}"


SECOND_NOUNS = ("timeout", "delay", "pause", "clip", "window", "countdown", "interval", "buffer", "ad", "rule")


def second_duration(rng: random.Random, s: Style = Style()) -> str:
    """不是日期的 second：a thirty second timeout、a forty-five second clip、a one hundred twenty second window。"""
    n = rng.choice([rng.randint(1, 19), rng.randrange(20, 100), rng.randrange(100, 1000)])
    return f"{cardinal(n, s)} second {rng.choice(SECOND_NOUNS)}"
