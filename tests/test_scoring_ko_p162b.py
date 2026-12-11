"""P162b（2026-12-11 localnote@mac）：韓文「천 구백구십 년」被換成「천 990 년」(開頭的 천 沒有和後面合併)，應該是 1990 년。
分開寫的 천／백、「1천 구백구십」這種混寫、後面沒有量詞的「천오백」。單獨的 천 (布)、백 (包) 不動。例句都是自己寫的。
"""
import os

import pytest

import scoring


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for k in list(os.environ):
        if k.startswith("PI5_"):
            monkeypatch.delenv(k)


CASES = [
    # 分開寫 (P162 做錯的)
    ("천 구백구십 년", "1990 년"), ("천 구백구십년", "1990년"), ("천 구백사십년에", "1940년에"), ("천 구백 구십 년에", "1990 년에"),
    ("약 천 구백 년 전", "약 1900 년 전"), ("천 구백구십년대에", "1990년대에"), ("천 오백 명이", "1500 명이"), ("천 이십 명", "1020 명"),
    ("백 이십 명", "120 명"), ("백 오십 년 동안", "150 년 동안"), ("천구백 구십 구년", "1999년"), ("천 구백 구십 팔 년", "1998 년"),
    ("만 천 오백 원", "11500 원"),
    # 阿拉伯數字和韓文混寫
    ("1천 구백구십년", "1990년"), ("3만 오천 원", "35000 원"), ("2천 이백 명", "2200 명"),
    # 後面沒有量詞
    ("모두 천오백입니다", "모두 1500입니다"), ("만이천", "12000"), ("만 이천", "12000"), ("천오백이 넘는", "1500이 넘는"), ("이천이십육", "2026"),
    # 년 後面接字
    ("천구백구십오년생", "1995년생"), ("천구백구십년경", "1990년경"),
    # 連在一起寫 (P162 就對，不能壞)
    ("천구백구십년", "1990년"), ("천구백사십년", "1940년"), ("천구백구십 년", "1990 년"), ("천구백 구십년", "1990년"), ("이천이십육년", "2026년"),
    ("만 이천구백 년", "12900 년"), ("만 구천 명", "19000 명"), ("이천 구백구십년", "2990년"), ("천 명", "1000 명"), ("천년", "1000년"),
]


@pytest.mark.parametrize("src,want", CASES, ids=range(len(CASES)))
def test_thousand_is_merged(src, want):
    assert scoring.ko_num_norm(src) == want
    assert scoring.ko_num_norm(want) == want


UNTOUCHED = [
    "천 가방", "천 가방을 샀어요", "천", "천 조각 이야기", "천 장", "천으로 만든", "이 천 가방", "천 이 장", "천 오 년생", "백 가방", "백", "백 하나", "천만에요", "천만 다행",
    "만약 천이", "오만한 천", "천 일", "삼 천", "천백일", "만만한", "천오백만", "구백구", "백만장자", "천이백화점", "만이천봉", "3조 백 시민",
]


@pytest.mark.parametrize("t", UNTOUCHED, ids=range(len(UNTOUCHED)))
def test_alone_untouched(t):
    assert scoring.ko_num_norm(t) == t


@pytest.mark.parametrize("src", ["이 천 이백 장", "천 이백 장", "백 이십 개", "천 오십 미터", "그 천 이백 명", "몇 천 구백 명"])
def test_cloth_is_not_merged(src):
    """前面是「這、那、幾」，或量詞是布、包也會用的 (張、個、公尺)：천／백 不和後面合併。"""
    out = scoring.ko_num_norm(src)
    assert ("천 " in out) or ("백 " in out)


def test_all_years_both_spacings():
    from test_scoring_ko_p162 import _sino
    for y in range(1100, 2100):
        w = _sino(y)
        head, tail = w[: w.index("천") + 1], w[w.index("천") + 1:]
        assert scoring.ko_num_norm(f"{w}년에") == f"{y}년에"
        if tail:
            assert scoring.ko_num_norm(f"그래서 {head} {tail} 년에") == f"그래서 {y} 년에" or not set(tail) & set("백십")


def test_cer_num():
    pytest.importorskip("cn2an")
    assert scoring.cer_num("1990년에 태어났다", "천 구백구십 년에 태어났다", "ko") == 0
    assert scoring.cer_num("1980년에 태어났다", "천 구백구십 년에 태어났다", "ko") > 0
