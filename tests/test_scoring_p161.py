"""P161（2026-12-11 localnote@mac）：scoring.to_tw 的嚴格模式 (PI5_SCORING_STRICT_TW=1)：本來就是正體字、OpenCC 卻換成
另一個字的 (鄰里 → 鄰裡、干擾 → 幹擾) 保留原字，寫錯字才算得到。預設關，輸出和 P161 之前相同。"""
import ast
import os
import unicodedata

import pytest
import scoring

HERE = os.path.dirname(os.path.abspath(__file__))
needs_opencc = pytest.mark.skipif(scoring._CC is None, reason="沒裝 OpenCC：to_tw 不轉換")
OTHER_VALUES = ["", "0", "2", "true", "off"]


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for k in list(os.environ):
        if k.startswith("PI5_"):
            monkeypatch.delenv(k)


@pytest.fixture
def strict(monkeypatch):
    monkeypatch.setenv("PI5_SCORING_STRICT_TW", "1")


def _old_norm(text):
    """P161 之前 (e61b035) 的 norm。"""
    def cc(t):
        return scoring._CC.convert(t) if scoring._CC and t else t or ""
    t = cc((text or "").translate(scoring._ZH_VAR_PRE)).translate(scoring._ZH_VAR).translate(scoring._AR_NORM)
    return "".join(c for c in t if unicodedata.category(c)[0] in ("L", "N"))


def _strings_in_tests():
    out = set()
    for fn in sorted(os.listdir(HERE)):
        if fn.endswith(".py"):
            with open(os.path.join(HERE, fn), encoding="utf-8") as f:
                tree = ast.parse(f.read())
            out |= {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)
                    and any("一" <= c <= "鿿" for c in n.value)}
    return sorted(out)


# ======================= 預設：和 P161 之前相同 =======================
@pytest.mark.parametrize("value", [None] + OTHER_VALUES, ids=["unset", "empty", "0", "2", "true", "off"])
def test_default_is_unchanged(monkeypatch, value):
    """tests/ 裡所有含中文的字串＋每個 CJK 基本字：只有設成 1 才是嚴格模式。"""
    monkeypatch.setattr(scoring, "LATIN_LOWER", False)      # P167 起不分英文大小寫，這裡只看嚴格模式
    if value is not None:
        monkeypatch.setenv("PI5_SCORING_STRICT_TW", value)
    texts = _strings_in_tests()
    assert len(texts) > 3000
    texts += [chr(i) for i in range(0x4E00, 0xA000)]
    assert not [t for t in texts if scoring.norm(t) != _old_norm(t)]


@needs_opencc
def test_default_still_merges():
    assert scoring.cer("鄰里", "鄰裡") == 0 and scoring.cer("干擾", "幹擾") == 0
    assert scoring.cer("公里", "公裡") > 0          # 「公里」在 OpenCC 的詞彙表裡，本來就不換


# ======================= 嚴格模式 =======================
CONFUSED = [("走了三公里", "走了三公裡"), ("不要干擾我", "不要幹擾我"), ("鄰里中心", "鄰裡中心"), ("皇后來了", "皇後來了"), ("北斗星", "北鬥星"), ("范先生", "範先生"),
            ("茶几", "茶幾"), ("丑時", "醜時"), ("游先生", "遊先生"), ("郁先生", "鬱先生"), ("余先生", "餘先生"), ("復辟", "復闢"), ("涂先生", "塗先生"),
            ("一只", "一隻"), ("面包", "麵包"), ("手表", "手錶"), ("制造", "製造"), ("山谷裡", "山穀裡")]


@needs_opencc
@pytest.mark.parametrize("a, b", CONFUSED, ids=[f"c{i}" for i in range(len(CONFUSED))])
def test_strict_counts_one_error(strict, a, b):
    assert scoring.levenshtein(scoring.norm(a), scoring.norm(b)) == 1
    assert scoring.cer(a, a) == scoring.cer(b, b) == 0


@needs_opencc
def test_strict_keeps_every_listed_char(strict):
    for c, t, _ in scoring._STRICT_TW:
        assert scoring.to_tw(c) == c and scoring.norm(f"，{c}。") == c and scoring.norm(c) != scoring.norm(t)


def test_strict_still_merges_variants(strict):
    """P159 的異體字照樣算同一個字。"""
    assert not [(v, c) for v, c, _ in scoring._ZH_VARIANTS if scoring.norm(v) != scoring.norm(c)]
    assert scoring.cer("我說公里的話", "我説公里的話") == 0


@needs_opencc
def test_strict_leaves_the_rest_alone(strict, monkeypatch):
    """其他的轉換照舊：一般簡體字、詞彙、長度會變的詞，同一句裡有要保留的字也一樣。"""
    assert scoring.to_tw("这个软件有问题") == "這個軟體有問題"
    assert scoring.to_tw("界面里的线程") == "介面里的執行緒"          # 界面 → 介面、線程 → 執行緒 (長度會變)
    assert scoring.to_tw("干扰，公里；内存、后面") == "干擾，公里；記憶體、后面"
    chars = [c for c, _, _ in scoring._STRICT_TW]
    texts = [t for t in _strings_in_tests() if not any(c in t for c in chars)]
    on = [scoring.norm(t) for t in texts]
    monkeypatch.delenv("PI5_SCORING_STRICT_TW")
    assert on == [scoring.norm(t) for t in texts] and len(texts) > 1000


@needs_opencc
def test_strict_only_restores_listed_chars(strict, monkeypatch):
    """嚴格模式和預設的輸出等長，不同的位置只能是表裡的 (保留的字, 換成的字)。"""
    pairs = {(c, t) for c, t, _ in scoring._STRICT_TW}
    texts = _strings_in_tests()
    on = [scoring.to_tw(t) for t in texts]
    monkeypatch.delenv("PI5_SCORING_STRICT_TW")
    n = 0
    for t, s in zip(texts, on):
        d = scoring.to_tw(t)
        assert len(s) == len(d), t
        diff = {(x, y) for x, y in zip(s, d) if x != y}
        assert diff <= pairs, (t, diff)
        n += len(diff)
    assert n > 0


@needs_opencc
def test_known_limit_simplified_input(strict):
    """已知的限制：簡體的「里面」就是「裡面」，嚴格模式會留成「里」，和參考稿的「裡面」算一個錯字。"""
    assert scoring.norm("在里面") == "在里面" and scoring.levenshtein(scoring.norm("在裡面"), scoring.norm("在里面")) == 1


def test_strict_table_is_well_formed():
    pairs = [(c, t) for c, t, _ in scoring._STRICT_TW]
    assert len(pairs) == len(set(pairs)) > 40
    variants = {v for v, _, _ in scoring._ZH_VARIANTS}
    for c, t, why in scoring._STRICT_TW:
        assert len(c) == len(t) == 1 and c != t and why.strip() and c not in variants


@pytest.mark.parametrize("text", ["", None, "abc 123"], ids=["empty", "none", "ascii"])
def test_strict_empty(strict, text):
    assert scoring.norm(text) == (text or "").replace(" ", "")


def test_strict_without_opencc(strict, monkeypatch):
    monkeypatch.setattr(scoring, "_CC", None)
    assert scoring.to_tw("公里干扰") == "公里干扰"
