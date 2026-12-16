"""P194：client_presence 身分清理 (clean_cid／clean_name／who_from) 的 fuzz。

隨機只用 random.Random(固定 seed)，不用 hypothesis。每個 seed 的迴圈數見 N_ITER。
未在 Windows／Pi 驗證；未用真實瀏覽器送出的標頭驗證 (只用 urllib.parse.quote 模擬 encodeURIComponent)。
"""
import os
import random
import re
import string
from urllib.parse import quote

import pytest
from starlette.datastructures import Headers

from code_dispatcher.client_presence import (
    GUEST_NAME, NAME_MAX, Who, clean_cid, clean_name, who_from,
)

SEEDS = (101, 202, 303)
N_ITER = 400          # 每個 seed、每條性質各跑這麼多筆

CTRL_BAD = re.compile(r"[\x00-\x1f\x7f<>]")
CID_OK = re.compile(r"^[A-Za-z0-9_-]{1,40}$")


@pytest.fixture(autouse=True)
def _clear_pi5_env(monkeypatch):
    for k in list(os.environ):
        if k.startswith("PI5_"):
            monkeypatch.delenv(k, raising=False)


# ---- 隨機字串產生器 ----
_CTRLS = [chr(c) for c in range(0x20)] + ["\x7f"]
_EMOJI = ["😀", "👍🏽", "🇹🇼", "👨‍👩‍👧", "🧪", "❤️"]
_CJK = list("你好世界測試中文名稱日本語ひらがなカタカナ한국어漢字")
_WS = [" ", "\t", "　", " ", " ", "\x85"]
_PCT_VALID = ["%E4%BD%A0", "%F0%9F%98%80", "%20", "%41", "%3C", "%3E", "%3c", "%00", "%0A", "%7F", "%25"]
_PCT_BAD = ["%ff", "%FF", "%c3", "%E4%BD", "%80", "%zz", "%", "%4", "%E4%BD%", "%C0%AF", "%ED%A0%80"]
_ASCII = string.ascii_letters + string.digits + "-_.~ !*'()+/?&=#@:;,$"


def _chunk(rng):
    k = rng.randrange(10)
    if k == 0:
        return rng.choice(_CTRLS)
    if k == 1:
        return rng.choice("<>")
    if k == 2:
        return rng.choice(_EMOJI)
    if k == 3:
        return "".join(rng.choice(_CJK) for _ in range(rng.randint(1, 8)))
    if k == 4:
        return rng.choice(_WS)
    if k == 5:
        return rng.choice(_PCT_VALID)
    if k == 6:
        return rng.choice(_PCT_BAD)
    if k == 7:
        return "".join(rng.choice(_ASCII) for _ in range(rng.randint(1, 40)))
    if k == 8:
        return rng.choice(_CJK + list("abc")) * rng.randint(30, 200)   # 超長
    return rng.choice(_ASCII)


def rand_raw(rng):
    return "".join(_chunk(rng) for _ in range(rng.randint(0, 8)))


def rand_roundtrip_name(rng):
    """≤24 字、無控制字元與 <>、無單獨 surrogate。"""
    pool = list(_ASCII) + _CJK + _EMOJI + _WS[:5] + ["%", "é", "ß", "ñ", "ü"]
    pool = [p for p in pool if not CTRL_BAD.search(p)]
    out, n = [], rng.randint(0, NAME_MAX)
    while len("".join(out)) < n:
        out.append(rng.choice(pool))
    s = "".join(out)
    while len(s) > NAME_MAX:
        s = s[:-1]
    return s


def enc(s):
    return quote(s, safe="-_.!~*'()")   # 模擬 encodeURIComponent


def _check_name(out):
    assert isinstance(out, str) and out
    assert len(out) <= NAME_MAX
    assert not CTRL_BAD.search(out)
    assert out == out.strip()


# ---- 1. clean_name ----
@pytest.mark.parametrize("seed", SEEDS)
def test_clean_name_random_invariants(seed):
    rng = random.Random(seed)
    for _ in range(N_ITER):
        raw = rand_raw(rng)
        _check_name(clean_name(raw))


@pytest.mark.parametrize("seed", SEEDS)
def test_clean_name_random_encoded_invariants(seed):
    """把隨機字串先 quote 再丟進去 (含 %3C 等編碼後才出現的 <>／控制字元)。"""
    rng = random.Random(seed)
    for _ in range(N_ITER):
        s = "".join(rng.choice(_CTRLS + list("<>") + _EMOJI + _CJK + _WS + list("abc %"))
                    for _ in range(rng.randint(0, 60)))
        _check_name(clean_name(enc(s)))


@pytest.mark.parametrize("raw", ["%3C", "%3c", "%3E", "%3Cb%3Ex%3C%2Fb%3E", "a%00b", "a%0Ab%7Fc", "%1F%1e"],
                         ids=["lt", "lt_lower", "gt", "tag", "nul", "lf_del", "c0"])
def test_clean_name_percent_encoded_unsafe_removed(raw):
    out = clean_name(raw)
    _check_name(out)


def test_clean_name_tag_text_kept_without_brackets():
    assert clean_name("%3Cb%3Ex%3C%2Fb%3E") == "b" "x" "/b"
    assert clean_name("a%00b%0Ac") == "abc"


@pytest.mark.parametrize("raw", [None, "", "   ", "\t\n", "%20%20", "%00", "<>", "%3C%3E", "\x00\x7f", "%ff", "%80abc", "%E4%BD", "%C0%AF", "%ED%A0%80"],
                         ids=lambda v: "none" if v is None else repr(v)[:20])
def test_clean_name_empty_or_undecodable_is_guest(raw):
    # 解不開的 UTF-8 整串丟掉 (errors="strict")，不是留下 U+FFFD
    assert clean_name(raw) == GUEST_NAME


def test_clean_name_invalid_utf8_never_replacement_char():
    for raw in ("%ff", "ab%ffcd", "%E4%BD", "%C0%AF", "%ED%A0%80", "你%80好"):
        assert clean_name(raw) == GUEST_NAME, raw


def test_clean_name_truncates_to_name_max():
    assert clean_name("x" * 500) == "x" * NAME_MAX
    assert clean_name(enc("字" * 500)) == "字" * NAME_MAX
    assert len(clean_name("😀" * 100)) == NAME_MAX


def test_clean_name_strip_before_and_after_truncate():
    # 前面的空白先 strip 再截斷：24 個字要完整保留
    assert clean_name("   " + "x" * NAME_MAX) == "x" * NAME_MAX
    # 截斷後尾端是空白要再 strip
    assert clean_name("x" * (NAME_MAX - 1) + "   y") == "x" * (NAME_MAX - 1)
    assert clean_name("x" * (NAME_MAX - 2) + "  " + "yyy") == "x" * (NAME_MAX - 2)


def test_clean_name_control_removed_before_truncate():
    # 控制字元不佔 NAME_MAX 額度
    assert clean_name("\x01" * 50 + "x" * NAME_MAX) == "x" * NAME_MAX


def test_clean_name_whitespace_only_after_cleaning_is_guest():
    assert clean_name("<  >") == GUEST_NAME
    assert clean_name("\x01 \x02　") == GUEST_NAME


# ---- 2. clean_cid ----
def _rand_cid_like(rng):
    k = rng.randrange(6)
    alpha = string.ascii_letters + string.digits + "_-"
    if k == 0:
        return "".join(rng.choice(alpha) for _ in range(rng.randint(1, 40)))       # 合法
    if k == 1:
        return "".join(rng.choice(alpha) for _ in range(rng.randint(41, 120)))     # 太長
    if k == 2:
        s = list("".join(rng.choice(alpha) for _ in range(rng.randint(1, 40))))
        s.insert(rng.randrange(len(s) + 1), rng.choice(list(" .!<>/\\%+=@:") + _CJK + _EMOJI + ["\n", "\x00"]))
        return "".join(s)
    if k == 3:
        return rand_raw(rng)
    if k == 4:
        return rng.choice(["", " ", None])
    return "".join(rng.choice(alpha + " \t\n") for _ in range(rng.randint(0, 50)))


@pytest.mark.parametrize("seed", SEEDS)
def test_clean_cid_random(seed):
    rng = random.Random(seed)
    for _ in range(N_ITER):
        raw = _rand_cid_like(rng)
        out = clean_cid(raw)
        # P194: 規格「只接受 ^[A-Za-z0-9_-]{1,40}$」，程式先 strip 再比對，所以前後有空白的合法 id 也被接受 (回傳去空白版)
        s = (raw or "").strip()
        expected = s if CID_OK.match(s) else ""
        assert out == expected
        assert out == "" or CID_OK.match(out)


def test_clean_cid_length_boundary():
    assert clean_cid("a" * 40) == "a" * 40
    assert clean_cid("a" * 41) == ""
    assert clean_cid("a" * 400) == ""
    assert clean_cid("") == "" and clean_cid(None) == ""


@pytest.mark.parametrize("raw", ["a b", "a.b", "a/b", "a\nb", "你好", "a<b", "a%20b", "ａｂｃ", "a" * 40 + "\n!"],
                         ids=["space", "dot", "slash", "nl", "cjk", "lt", "pct", "fullwidth", "tail_bang"])
def test_clean_cid_rejects(raw):
    assert clean_cid(raw) == ""


def test_clean_cid_strips_surrounding_whitespace_current_behavior():
    # P194: 規格「其他一律 ''」，程式先 strip：' abc ' 回 'abc'；尾端 '\n' 也被 strip。
    assert clean_cid(" abc ") == "abc"
    assert clean_cid("abc\n") == "abc"
    assert clean_cid("　abc") == "abc"


# ---- 3. who_from ----
def test_who_from_none():
    assert who_from(None) == Who()
    assert Who() == Who(cid="", name=GUEST_NAME)


@pytest.mark.parametrize("seed", SEEDS)
def test_who_from_headers_mixed_case(seed):
    rng = random.Random(seed)
    for _ in range(N_ITER // 2):
        cid, name = _rand_cid_like(rng), rand_raw(rng)
        # HTTP 標頭值只能是 latin-1 且不能有換行；用 quote 後的名稱 (和瀏覽器一樣)，cid 只取可當標頭的
        name_h = enc(name) if rng.random() < 0.7 else "".join(c for c in name if 0x20 <= ord(c) < 0x7f)
        cid_h = (cid or "") if all(0x20 <= ord(c) < 0x7f for c in (cid or "")) else ""
        k1 = "".join(c.upper() if rng.random() < 0.5 else c for c in "X-LN-Client")
        k2 = "".join(c.upper() if rng.random() < 0.5 else c for c in "X-LN-Client-Name")
        h = Headers({k1: cid_h, k2: name_h})
        w = who_from(h)
        assert w == Who(cid=clean_cid(cid_h), name=clean_name(name_h))
        assert w.as_dict() == {"cid": w.cid, "name": w.name}


@pytest.mark.parametrize("seed", SEEDS)
def test_who_from_dict_query(seed):
    rng = random.Random(seed)
    for _ in range(N_ITER // 2):
        cid, name = _rand_cid_like(rng), rand_raw(rng)
        w = who_from({"x-ln-client": cid, "x-ln-client-name": name})
        assert w == Who(cid=clean_cid(cid), name=clean_name(name))
        # 自訂 key (WebSocket ?cid=&name=)
        w2 = who_from({"cid": cid, "name": name}, "cid", "name")
        assert w2 == w


def test_who_from_missing_keys_and_empty_mapping():
    assert who_from({}) == Who()
    assert who_from(Headers({})) == Who()
    assert who_from({"x-ln-client": "abc"}) == Who(cid="abc", name=GUEST_NAME)
    assert who_from(Headers({"x-ln-client-name": "%E4%BD%A0"})) == Who(cid="", name="你")


def test_who_from_dict_keys_are_case_sensitive_current_behavior():
    # P194: 規格「dict (WebSocket query)」；程式對 dict 不分大小寫是做不到的，大小寫不同的 key 取不到 → 訪客。
    assert who_from({"X-LN-Client": "abc", "X-LN-Client-Name": "bob"}) == Who()
    assert who_from(Headers({"X-LN-Client": "abc", "X-LN-Client-Name": "bob"})) == Who(cid="abc", name="bob")


# ---- 4. 來回 ----
@pytest.mark.parametrize("seed", SEEDS)
def test_roundtrip_quote_then_clean_name(seed):
    rng = random.Random(seed)
    for _ in range(N_ITER):
        name = rand_roundtrip_name(rng)
        assert len(name) <= NAME_MAX and not CTRL_BAD.search(name)
        expected = name.strip() or GUEST_NAME
        assert clean_name(enc(name)) == expected
        # 也走 Headers：quote 後是純 ASCII，可直接當標頭
        assert who_from(Headers({"X-LN-Client-Name": enc(name)})).name == expected


@pytest.mark.parametrize("name", ["小明", "Alice Chen", "José", "日本語名前", "👨‍👩‍👧 家", "100%", "a+b", "x" * NAME_MAX, "你" * NAME_MAX],
                         ids=["zh", "latin", "accent", "ja", "emoji", "pct", "plus", "max_ascii", "max_cjk"])
def test_roundtrip_fixed_names(name):
    assert clean_name(enc(name)) == name
