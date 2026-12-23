"""P249 輕量複審：PC 對 P248 低1 的修法 0071 (transcript_polish.restore_glossary_tai＋_TAI_WORDS)、0072 的測試、0073 (右邊跨詞，_TAI_RIGHT_WORDS)。

- 只審查：不改 code_dispatcher／PC 的測試檔／P248 的檔，只 import。transcript_polish 沒有 _TAI_WORDS 就整檔 skip。
- 只用自己造的短句；隨機測試用 random.Random(固定種子)，不用 hypothesis；不呼叫 git、不 sleep。
- 模型 _model 是另外寫的對照：每個含「臺」的詞彙，照由左到右、不重疊的比對位置逐處決定；
  「台」在詞彙第一個字、而且比對處前一字＋「台」在 transcript_polish._TAI_WORDS 時不寫回，其他寫回。
  0073 起再加：「台」在詞彙最後一字、詞彙最後兩字不在 _TAI_WORDS 時，比對處最後一個「台」＋下一字在 _TAI_RIGHT_WORDS 也不寫回。
  (詞表直接讀產品的 _TAI_WORDS／_TAI_RIGHT_WORDS，PC 增減詞不會讓隨機比對失敗；個別詞另外測。沒有 _TAI_RIGHT_WORDS 時右邊不看。)
- strict xfail (P249 低1)：0071 新加的「看台」會把「看＋台北／台灣／台中」(動詞「看」接地名) 擋下不寫回。
  候選修正＝_TAI_WORDS 拿掉「看台」(只在 mktemp 複本驗過：這裡 4 條翻 XPASS，PC 的 ③ 測試全過)。
- strict xfail (P249 低2)：0073 的 _TAI_RIGHT_WORDS 有「台上」「台下」，詞彙以「臺」結尾時 (電視臺、高臺)，
  「電視台下午」「高台上」這種「台」屬於詞彙本身的地方也不寫回。候選修正＝_TAI_RIGHT_WORDS 拿掉「台上」「台下」(同上，只在複本驗過)。
"""
import os
import random
import re
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "code_dispatcher"))

tp = pytest.importorskip("transcript_polish")
if not hasattr(tp, "_TAI_WORDS"):
    pytest.skip("transcript_polish 沒有 _TAI_WORDS (0071 之前的版本)", allow_module_level=True)

SEED = 2491


RIGHT = getattr(tp, "_TAI_RIGHT_WORDS", frozenset())


def _model(text, terms, words, right_words=RIGHT):
    if not text:
        return text or ""
    for term in terms:
        if "臺" not in term:
            continue
        variant = term.replace("臺", "台")
        first_is_tai = variant[0] == "台"
        look_right = variant[-1] == "台" and variant[-2:] not in words
        pieces, last = [], 0
        for mt in re.finditer(re.escape(variant), text):
            j = mt.start()
            pieces.append(text[last:j])
            blocked = first_is_tai and j > 0 and (text[j - 1] + "台") in words
            end = mt.end()
            if look_right and end < len(text) and ("台" + text[end]) in right_words:
                blocked = True
            pieces.append(variant if blocked else term)
            last = mt.end()
        pieces.append(text[last:])
        text = "".join(pieces)
    return text


# ---------------------------------------------------------------------------------------------------------------------
# 隨機比對：產品＝模型；只有「台→臺」的位置會變；同一詞彙再跑一次不再變
# ---------------------------------------------------------------------------------------------------------------------

ALPHA = list("台台台臺中北平看舞劇電視燈前站灣上下階櫃高南a 。")
TERM_POOL = ["臺中", "臺北", "臺灣", "舞臺劇", "臺北電臺", "電視臺", "臺臺", "臺中臺", "臺", "中臺", "台揚",
             "南臺", "高臺", "櫃臺", "臺灣電視臺", "臺灣臺中"]


def test_random_matches_model_and_only_tai_changes():
    rng = random.Random(SEED)
    words = tp._TAI_WORDS
    for n in range(4000):
        text = "".join(rng.choice(ALPHA) for _ in range(rng.randint(0, 14)))
        terms = rng.sample(TERM_POOL, rng.randint(1, 3))
        got = tp.restore_glossary_tai(text, terms)
        assert got == _model(text, terms, words), (n, text, terms, got)
        assert len(got) == len(text), (n, text, terms)
        for a, b in zip(text, got):
            assert a == b or (a, b) == ("台", "臺"), (n, text, terms, got)
        if len(terms) == 1:
            assert tp.restore_glossary_tai(got, terms) == got, (n, text, terms)


# ---------------------------------------------------------------------------------------------------------------------
# 每個常見「…台」詞都會擋 (「看台」另外看 P249 低1)；「台」在句首照寫回
# ---------------------------------------------------------------------------------------------------------------------

WORDS_19 = ["平台", "舞台", "櫃台", "後台", "電台", "陽台", "講台", "月台", "吧台", "前台", "擂台", "天台", "窗台", "燈台",
            "站台", "作台", "制台", "務台", "銀台"]


@pytest.mark.parametrize("w", WORDS_19, ids=[f"w{i:02d}" for i in range(len(WORDS_19))])
def test_each_listed_word_blocks(w):
    assert w in tp._TAI_WORDS
    assert tp.restore_glossary_tai("的" + w + "中間", ["臺中"]) == "的" + w + "中間"
    assert tp.restore_glossary_tai("的" + w[0] + "，台中", ["臺中"]) == "的" + w[0] + "，臺中"


def test_tai_at_text_start_and_line_start():
    assert tp.restore_glossary_tai("台中", ["臺中"]) == "臺中"
    assert tp.restore_glossary_tai("平台\n台中見", ["臺中"]) == "平台\n臺中見"


# ---------------------------------------------------------------------------------------------------------------------
# 同一句裡該寫回和不該寫回的混在一起：逐處決定 (中／日／韓／英)
# ---------------------------------------------------------------------------------------------------------------------

MIXED = [
    ("zh", "平台中有台中代表", ["臺中"], "平台中有臺中代表"),
    ("ja", "舞台中央で台中の話をします。", ["臺中"], "舞台中央で臺中の話をします。"),
    ("ko", "무대 舞台中央, 지사는 台中", ["臺中"], "무대 舞台中央, 지사는 臺中"),
    ("en", "The 平台中 page lists the 台中 office", ["臺中"], "The 平台中 page lists the 臺中 office"),
    ("zh2", "台中櫃台中午台中", ["臺中"], "臺中櫃台中午臺中"),
]


@pytest.mark.parametrize("text,terms,want", [c[1:] for c in MIXED], ids=[c[0] for c in MIXED])
def test_mixed_in_one_sentence(text, terms, want):
    assert tp.restore_glossary_tai(text, terms) == want


# ---------------------------------------------------------------------------------------------------------------------
# 詞彙有兩個「臺」、「臺」不在詞首：只看第一個「台」(index，不是 rindex)；詞首不是「台」就不擋
# ---------------------------------------------------------------------------------------------------------------------

TWO_TAI = [
    ("zh", "在平台北電台工作", ["臺北電臺"], "在平台北電台工作"),
    ("ja", "平台北電台の取材", ["臺北電臺"], "平台北電台の取材"),
    ("ko", "台北電台 인터뷰", ["臺北電臺"], "臺北電臺 인터뷰"),
    ("en", "Interview at 台北電台 today", ["臺北電臺"], "Interview at 臺北電臺 today"),
    ("zh_mid", "大家看舞台劇", ["舞臺劇"], "大家看舞臺劇"),
    ("zh_mid2", "電台的舞台劇", ["舞臺劇"], "電台的舞臺劇"),
]


@pytest.mark.parametrize("text,terms,want", [c[1:] for c in TWO_TAI], ids=[c[0] for c in TWO_TAI])
def test_two_tai_and_mid_tai(text, terms, want):
    assert tp.restore_glossary_tai(text, terms) == want


def test_overlapping_terms_order_independent_examples():
    for text, terms in [("舞台中央", ["臺中", "舞臺"]), ("台中港", ["臺中", "臺中港"]), ("平台中", ["臺中", "平臺"])]:
        a = tp.restore_glossary_tai(text, terms)
        b = tp.restore_glossary_tai(text, list(reversed(terms)))
        assert a == b, (text, terms, a, b)


def test_adjacent_matches_not_skipped():
    """i＝j＋len(variant)：相鄰的兩處都要看到 (改成 j＋1 會重複字或漏換)。"""
    assert tp.restore_glossary_tai("台中台中", ["臺中"]) == "臺中臺中"
    assert tp.restore_glossary_tai("台台台", ["臺臺"]) == "臺臺台"


def test_terms_without_tai_do_not_stop_loop():
    assert tp.restore_glossary_tai("台揚與台中", ["台揚", "臺中"]) == "台揚與臺中"


# ---------------------------------------------------------------------------------------------------------------------
# P249 低1：「看台」擋到「看＋地名」(該寫回卻被擋下)
# ---------------------------------------------------------------------------------------------------------------------

KAN = [
    ("zh", "我們下午去看台北的據點", ["臺北"], "我們下午去看臺北的據點"),
    ("zh2", "我想看台灣的資料", ["臺灣"], "我想看臺灣的資料"),
    ("ja", "来週は看台中の工場です。", ["臺中"], "来週は看臺中の工場です。"),
    ("en", "Next we 看台灣 numbers", ["臺灣"], "Next we 看臺灣 numbers"),
]


@pytest.mark.xfail(strict=True, reason="P249 低1：0071 把「看台」加進 _TAI_WORDS (transcript_polish.py:198-199)，"
                                       "「看台北／看台灣／看台中」(動詞「看」＋地名) 的「台」被當成「看台」不寫回；0071 前會寫回")
@pytest.mark.parametrize("text,terms,want", [c[1:] for c in KAN], ids=[c[0] for c in KAN])
def test_kan_plus_place_written_back(text, terms, want):
    assert tp.restore_glossary_tai(text, terms) == want


# ---------------------------------------------------------------------------------------------------------------------
# 0073 右邊：詞尾「臺」＋下一字；句尾、標點前；兩個「臺」看最後一個；左右同時成立
# ---------------------------------------------------------------------------------------------------------------------

needs_right = pytest.mark.skipif(not RIGHT, reason="transcript_polish 沒有 _TAI_RIGHT_WORDS (0073 之前)")

RIGHT_CASES = [
    ("zh", "南台灣的客戶，南台科大", ["南臺"], "南台灣的客戶，南臺科大"),
    ("zh_end", "我們在南台", ["南臺"], "我們在南臺"),
    ("zh_punct", "南台，南台。南台灣", ["南臺"], "南臺，南臺。南台灣"),
    ("ja", "南台湾の顧客と南台の先生", ["南臺"], "南台湾の顧客と南臺の先生"),
    ("ko", "남부 南台灣 고객, 南台 동문", ["南臺"], "남부 南台灣 고객, 南臺 동문"),
    ("en", "Sales in 南台灣 and 南台 grew", ["南臺"], "Sales in 南台灣 and 南臺 grew"),
    ("two_last", "台灣電視台詞和台灣電視台的記者", ["臺灣電視臺"], "台灣電視台詞和臺灣電視臺的記者"),
    ("two_first", "平台灣台中分公司和台灣台中", ["臺灣臺中"], "平台灣台中分公司和臺灣臺中"),
    ("left_right", "平台南台灣", ["臺南臺"], "平台南台灣"),
    ("own_word", "櫃台上、櫃台灣", ["櫃臺"], "櫃臺上、櫃臺灣"),
]


@needs_right
@pytest.mark.parametrize("text,terms,want", [c[1:] for c in RIGHT_CASES], ids=[c[0] for c in RIGHT_CASES])
def test_right_neighbor_shapes(text, terms, want):
    assert tp.restore_glossary_tai(text, terms) == want


# ---------------------------------------------------------------------------------------------------------------------
# P249 低2：「台上」「台下」擋到詞彙以「臺」結尾的本身用法
# ---------------------------------------------------------------------------------------------------------------------

UPDOWN = [
    ("zh", "電視台下午會播出", ["電視臺"], "電視臺下午會播出"),
    ("zh2", "王經理站在高台上發言", ["高臺"], "王經理站在高臺上發言"),
    ("ja", "電視台上層部の判断です。", ["電視臺"], "電視臺上層部の判断です。"),
    ("en", "The 電視台下午 slot is full", ["電視臺"], "The 電視臺下午 slot is full"),
]


@needs_right
@pytest.mark.xfail(strict=True, reason="P249 低2：0073 的 _TAI_RIGHT_WORDS 有「台上」「台下」(transcript_polish.py:202-203)，"
                                       "詞彙以「臺」結尾 (電視臺、高臺) 時「電視台下午」「高台上」也不寫回；0073 前會寫回")
@pytest.mark.parametrize("text,terms,want", [c[1:] for c in UPDOWN], ids=[c[0] for c in UPDOWN])
def test_updown_after_term_written_back(text, terms, want):
    assert tp.restore_glossary_tai(text, terms) == want


RIGHT_17 = ["台灣", "台湾", "台北", "台中", "台南", "台東", "台階", "台詞", "台幣", "台燈", "台面", "台柱", "台步", "台秤", "台球", "台布",
            "台風"]


@needs_right
@pytest.mark.parametrize("w", RIGHT_17, ids=[f"r{i:02d}" for i in range(len(RIGHT_17))])
def test_each_right_word_blocks(w):
    assert w in RIGHT
    assert tp.restore_glossary_tai("南" + w + "的", ["南臺"]) == "南" + w + "的"
    assert tp.restore_glossary_tai("南台，" + w[1], ["南臺"]) == "南臺，" + w[1]
