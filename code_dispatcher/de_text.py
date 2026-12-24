"""德文辨識稿：被拆開寫的複合數字接回去 (12-24)。

Whisper-Medium 把「zweiundzwanzig」(22) 寫成「Zwei und zwanzig Personen」或「2 und 20 Personen」；後者意思變成「2 和 20 人」，
紀要、翻譯會跟著錯。.228 德文會議測資 Whisper 的 4 場 (檔案直送 2、藍牙 2) 每場都這樣，Qwen3-ASR 沒有。
- 詞的寫法 (個位＋und＋十位，含序數 achtundzwanzigsten)：德文正字法一定連寫，分開寫只在「zwischen zwei und zwanzig」這種真的講兩個數時才對。
- 數字的寫法「2 und 20」：句中可能真的是兩個數 (「mit 5 und 20 Geräten」)，只收句首、後面接名詞 (大寫開頭)、又不是量測單位的。
pattern 本身含 und，別的語言不會出現，所以語系 auto 也用 (yue_colloquial.fix_for_language)。
"""
import re

_UNITS = ("ein", "zwei", "drei", "vier", "fünf", "sechs", "sieben", "acht", "neun")
_TENS = ("zwanzig", "dreißig", "dreissig", "vierzig", "fünfzig", "sechzig", "siebzig", "achtzig", "neunzig")
# 前一個詞是這些時真的是兩個數：zwischen 2 und 20、jeweils、Seite／Kapitel／Punkt 3 und 40 …
_TWO_NUMBERS_BEFORE = re.compile(r"\b(?:zwischen|jeweils|sowohl|entweder|seiten?|kapiteln?|punkte?n?|nummern?|nr\.|artikeln?|zeilen?|folien?|"
                                 r"räumen?|abschnitten?|positionen|gruppen|versionen|wochen|hallen|linien|tagen?)\s+$", re.I)
_WORD_RE = re.compile(r"\b(" + "|".join(_UNITS) + r")\s+und\s+((?:" + "|".join(_TENS) + r")(?:ste[nrms]?)?)\b", re.I)
_DIGIT_RE = re.compile(r"(^\s*|[.!?]\s+)([1-9]) und ([2-9])0(?=\s+"
                       r"(?!(?:Prozent|Uhr|Volt|Ampere|Watt|Kilo\w*|Milli\w*|Zenti\w*|Meter|Gramm|Liter|Grad|Euro|Dollar)\b)"
                       r"[A-ZÄÖÜ][a-zäöüß])")


def _join_words(m: "re.Match") -> str:
    if _TWO_NUMBERS_BEFORE.search(m.string[:m.start()]):
        return m.group(0)
    return f"{m.group(1)}und{m.group(2).lower()}"


def de_join_numbers(text: str) -> str:
    """「Zwei und zwanzig Personen」→「Zweiundzwanzig Personen」、「2 und 20 Personen」→「22 Personen」。沒有這種寫法時原樣回傳。"""
    if not text or " und " not in text:
        return text
    return _DIGIT_RE.sub(r"\1\3\2", _WORD_RE.sub(_join_words, text))
