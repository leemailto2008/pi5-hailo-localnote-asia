"""P159（2026-12-11 localnote@mac）：CER 的中文異體字統一 (scoring._ZH_VARIANTS)。
同一個字的兩種寫法 (説／說) 不算錯字；意思不同的字 (煙／菸、乾／幹、回／迴、裡／里) 不能因為這張表變成一樣。
沒裝 OpenCC 時 to_tw 不轉換，也要成立。"""
import json
import os

import pytest
import scoring

HERE = os.path.dirname(os.path.abspath(__file__))
FIXTURES = os.path.join(HERE, "..", "tools", "e2e", "fixtures")


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for k in list(os.environ):
        if k.startswith("PI5_"):
            monkeypatch.delenv(k)


def _old_norm(text):
    """P159 之前的 norm。"""
    import unicodedata
    return "".join(c for c in scoring.to_tw(text).translate(scoring._AR_NORM) if unicodedata.category(c)[0] in ("L", "N"))


# 派工單列的 8 對 (不從表裡取：表漏收時要失敗)
@pytest.mark.parametrize("variant, std", ["説說", "衞衛", "綫線", "啓啟", "爲為", "衆眾", "羣群", "牀床"],
                         ids=["shuo", "wei4", "xian", "qi", "wei2", "zhong", "qun", "chuang"])
def test_dispatch_pairs(variant, std):
    assert scoring.norm(variant) == scoring.norm(std)
    assert scoring.cer(f"我{std}的話", f"我{variant}的話") == 0


def test_cantonese_sentence_variants_are_not_errors():
    ref, hyp = "佢說呢條線嘅衛生設備好舊", "佢説呢條綫嘅衞生設備好舊"
    assert scoring.cer(ref, hyp) == 0
    assert scoring.cer_num(ref, hyp) in (0, None)          # 沒裝 cn2an 是 None
    assert scoring.cer(ref, "佢説呢條綫嘅衞生設備好久") > 0    # 真的錯字照算


@pytest.mark.parametrize("no_opencc", [False, True], ids=["opencc", "no-opencc"])
def test_every_pair_becomes_the_same_char(monkeypatch, no_opencc):
    if no_opencc:
        monkeypatch.setattr(scoring, "_CC", None)
    bad = [(v, c) for v, c, _ in scoring._ZH_VARIANTS
           if scoring.norm(v) != scoring.norm(c) or len(scoring.norm(v)) != 1
           or scoring.norm(f"的{v}了") != scoring.norm(f"的{c}了")]
    assert not bad


def test_table_is_well_formed():
    """每對一個字、有理由、異體不重複；統一成的字不會再被換 (沒有連環)。"""
    variants = [v for v, _, _ in scoring._ZH_VARIANTS]
    assert len(variants) == len(set(variants))
    for v, c, why in scoring._ZH_VARIANTS:
        assert len(v) == len(c) == 1 and v != c and why.strip()
        assert c not in variants


def test_table_agrees_with_opencc():
    """統一成的字要是 OpenCC s2twp 的寫法，不然轉完又被換回另一個字。"""
    if scoring._CC is None:
        pytest.skip("沒裝 OpenCC")
    assert not [(v, c) for v, c, _ in scoring._ZH_VARIANTS if scoring.to_tw(c) != c]


# 意思不同的字：不能因為這張表變成一樣
DIFFERENT = ("煙菸 乾幹 乾干 幹干 回迴 裡里 裏里 台檯 臺檯 台枱 拐枴 拐柺 面麵 面麪 只隻 只衹 着着著 才纔 週周 彙匯 彙滙 歷曆 複復 "
             "鍾鐘 鉆鑽 志誌 布佈 嘆歎 舖鋪 葯藥 征徵 發髮 后後 余餘 谷穀 沈瀋 升昇 蹟跡 併並 讚贊 飢饑 閑閒 盃杯 姦奸 證征 説悅 "
             "税脱 鋭閲 温搵 喺係 俾畀 嗰個 黎嚟 冇無").split()


@pytest.mark.parametrize("pair", DIFFERENT, ids=[f"d{i}" for i in range(len(DIFFERENT))])
def test_different_characters_are_not_merged_by_the_table(pair):
    a, b = pair[0], pair[-1]
    assert a.translate(scoring._ZH_VAR) != b.translate(scoring._ZH_VAR)
    assert a.translate(scoring._ZH_VAR_PRE) != b.translate(scoring._ZH_VAR_PRE)


def test_different_characters_still_count_as_errors():
    for ref, hyp in [("他在抽菸", "他在抽煙"), ("他很能幹", "他很能乾"), ("他往回走", "他往迴走"), ("在公里處", "在公裡處"), ("在公里處", "在公裏處")]:
        assert scoring.cer(ref, hyp) > 0, (ref, hyp)


@pytest.mark.parametrize("no_opencc", [False, True], ids=["opencc", "no-opencc"])
def test_only_listed_chars_are_newly_merged(monkeypatch, no_opencc):
    """全部 CJK 基本字 (2 萬多字) 逐字比：norm 的結果和 P159 之前不同的，只能是表裡的異體 (或 OpenCC 轉成那個異體的字)。"""
    if no_opencc:
        monkeypatch.setattr(scoring, "_CC", None)
    table = {v: c for v, c, _ in scoring._ZH_VARIANTS}
    changed = set()
    for i in range(0x4E00, 0xA000):
        ch = chr(i)
        old, new = _old_norm(ch), scoring.norm(ch)
        if old != new:
            changed.add(ch)
            assert table.get(old) == new, ch
    assert changed - set(table) <= {"湿"}      # 簡體「湿」：OpenCC 轉成「溼」，再統一成「濕」


def test_text_without_variants_is_unchanged(monkeypatch):
    """固定測試會議的參考稿沒有異體字：norm 和 P159 之前逐字相同 (各語言都比)。"""
    monkeypatch.setattr(scoring, "LATIN_LOWER", False)      # P167 起不分英文大小寫，這裡只看異體字
    variants = {v for v, _, _ in scoring._ZH_VARIANTS}
    n = 0
    for fn in sorted(os.listdir(FIXTURES)):
        if not fn.endswith(".json"):
            continue
        with open(os.path.join(FIXTURES, fn), encoding="utf-8") as f:
            d = json.load(f)
        for line in d.get("lines") or []:
            t = line[1] if isinstance(line, list) else line["text"]
            if not variants & set(t):
                assert scoring.norm(t) == _old_norm(t)
                n += 1
    assert n > 100


def test_variant_inside_opencc_phrase():
    """OpenCC 的詞彙表只認標準寫法 (線程 → 執行緒)：異體寫法也要得到一樣的結果。"""
    for v, c in [("綫程", "線程"), ("在綫上説明", "在線上說明")]:
        assert scoring.norm(v) == scoring.norm(c)


@pytest.mark.parametrize("text", ["", None], ids=["empty", "none"])
def test_empty(text):
    assert scoring.norm(text) == ""
