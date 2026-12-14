"""馬來文 (語音語系 ms) 辨識稿裡的印尼文拼法改回馬來西亞拼法 (12-14)。

Whisper-Small 的 ms 用 id (印尼文) 解 (asr_language.WHISPER_DECODE_AS)；Whisper-Medium 用 <|ms|> 解也常寫 kamis／diskon
(.228 ms_short 重放 40 份有 36 份)；Qwen3-ASR-0.6B 指定 Malay 也常寫印尼拼法。
只收「只有印尼文這樣寫、馬來文另有寫法」的詞，而且每條都在已存輸出量過 (.228 會議測資 ms_short 的 Whisper 重放 40 份＋
Qwen3-ASR 高精度稿 2 份，每條單獨套用都是只變好、不變差；FLEURS 馬來文 80 句真人語音沒有出現這些詞，0 改變)：
kamis→khamis、diskon→diskaun、percobaan→percubaan、tanda tangan→tandatangan、tanggung jawab→tanggungjawab。
兩邊都通的寫法 (baru／baharu、saja／sahaja) 不換；delapan／lapan 評分的數字正規化本來就當成一樣，沒量到差別，不收。
只在語系明確是 ms 時用 (yue_colloquial.fix_for_language)；auto 不換 (分不出講的是印尼文還是馬來文)。
"""
import re
from typing import List, Tuple

# (印尼文寫法, 馬來文寫法)；詞頭照原文大小寫 (Kamis → Khamis)。tanggung jawab 前面可以接詞綴 (bertanggung jawab)，不要求詞首
_PAIRS: List[Tuple[str, str, bool]] = [
    ("kamis", "khamis", True),
    ("diskon", "diskaun", True),
    ("percobaan", "percubaan", True),
    ("tanda tangan", "tandatangan", True),
    ("tanggung jawab", "tanggungjawab", False),
]
_FIXES = [(re.compile((r"\b" if word_start else "") + re.escape(src) + (r"\b" if " " not in src else ""), re.I), dst)
          for src, dst, word_start in _PAIRS]


def _keep_case(dst: str):
    def rep(m: "re.Match") -> str:
        return dst[0].upper() + dst[1:] if m.group(0)[0].isupper() else dst
    return rep


def ms_spelling_fix(text: str) -> str:
    """印尼文拼法 → 馬來西亞拼法 (_PAIRS)；沒有要換的照原樣回傳。換過再換一次結果不變。"""
    if not text:
        return text
    for rx, dst in _FIXES:
        text = rx.sub(_keep_case(dst), text)
    return text
