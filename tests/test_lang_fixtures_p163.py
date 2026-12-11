"""P163（2026-12-11 localnote@mac）：粵語、韓文測試會議 fixture (tools/e2e/gen_lang_fixtures.py → meeting_yue_short.json、meeting_ko_short.json)。
- 26 句、說話人序列和 en_short 相同；每句的數字和 en_short 相同；人名、檢查點都在稿子裡 (fact_hits 全中)。
- repo 裡的 json 就是產生器產的；import 產生器不會寫檔；只產指定的語言時不動別的語言 (別的 json 有合成後填的 sha256)。
只驗文字，不合成語音。環境變數：PI5_* 清掉。
"""
import json
import os
import re

import pytest

import scoring

FIX = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "e2e", "fixtures")
NEW = ("yue", "ko")


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for k in list(os.environ):
        if k.startswith("PI5_"):
            monkeypatch.delenv(k)


def load(lang):
    with open(os.path.join(FIX, f"meeting_{lang}_short.json"), encoding="utf-8") as f:
        return json.load(f)


@pytest.mark.parametrize("lang", NEW)
def test_26_lines_and_speakers(lang):
    fx, en = load(lang), load("en")
    assert fx["lang"] == lang and len(fx["lines"]) == 26
    assert [s for s, _ in fx["lines"]] == [s for s, _ in en["lines"]]
    assert all(t.strip() == t and t for _, t in fx["lines"])


@pytest.mark.parametrize("lang", NEW)
def test_facts_found_in_reference(lang):
    fx, en = load(lang), load("en")
    ref = "".join(t for _, t in fx["lines"])
    for key in ("facts", "recap_facts"):
        assert list(fx[key]) == list(en[key])
        assert [k for k, v in scoring.fact_hits(ref, fx[key]).items() if not v] == []
    ev = scoring.transcript_checks(ref, fx)
    assert ev["cer"] == 0 and ev["fact_recall"] == 1.0
    sv = scoring.summary_checks(ref, fx)
    assert sv["topic_coverage"] == 1.0 and fx["n_topics"] == len(fx["topic_keywords"]) == 4


@pytest.mark.parametrize("lang", NEW)
def test_each_fact_needs_its_line(lang):
    """檢查點不能太寬：拿掉寫到它的句子就要找不到 (短的寫法可能碰巧在別句裡)。"""
    fx = load(lang)
    lines = [t for _, t in fx["lines"]]
    for k, vs in fx["facts"].items():
        rest = " ".join(t for t in lines if not scoring.fact_hits(t, {k: vs})[k])
        assert not scoring.fact_hits(rest, {k: vs})[k], k
        assert 1 <= sum(scoring.fact_hits(t, {k: vs})[k] for t in lines) <= 4, k


# 每句的數字 (en_short 的原文：September 2nd → 9、2；the third-floor → 3；議題的「第幾個」不算)
NUMBERS = {3: "9 2 30", 4: "22 8", 7: "3", 9: "8 8 15", 13: "3 15", 14: "10 100 3", 16: "2 28 200", 17: "6", 18: "30", 23: "10 3 15", 24: "30"}


@pytest.mark.parametrize("lang", NEW)
def test_numbers_same_as_english(lang):
    for i, (_, t) in enumerate(load(lang)["lines"]):
        t = t.replace("三樓", "3樓")
        assert sorted(re.findall(r"\d+", t)) == sorted(NUMBERS.get(i, "").split()), (i, t)


NAMES = {"yue": dict(Mary="Mary", David="David", Kevin="Kevin", John="John", **{"Lotus Tech": "Lotus Tech"}, Thursday="星期四", Wednesday="星期三"),
         "ko": dict(Mary="메리 씨", David="데이비드 씨", Kevin="케빈 씨", John="존 씨", **{"Lotus Tech": "로터스 테크"}, Thursday="목요일", Wednesday="수요일")}


@pytest.mark.parametrize("lang", NEW)
def test_names_in_the_same_lines_as_english(lang):
    for i, ((_, en), (_, t)) in enumerate(zip(load("en")["lines"], load(lang)["lines"])):
        for name, local in NAMES[lang].items():
            assert (name in en) == (local in t), (i, name, t)


@pytest.mark.parametrize("lang,voices", [("yue", {"zh-HK-HiuMaanNeural", "zh-HK-WanLungNeural"}), ("ko", {"ko-KR-InJoonNeural", "ko-KR-SunHiNeural"})])
def test_voices(lang, voices):
    v = load(lang)["voices"]
    assert set(v) == {"A", "B", "C"} and set(v.values()) == voices


def _snapshot():
    out = {}
    for n in sorted(os.listdir(FIX)):
        with open(os.path.join(FIX, n), "rb") as f:
            out[n] = f.read()
    return out


def test_generator_matches_repo_and_import_does_not_write(monkeypatch, tmp_path):
    before = _snapshot()
    monkeypatch.syspath_prepend(os.path.dirname(FIX))
    import gen_lang_fixtures as g
    assert _snapshot() == before
    monkeypatch.setattr(g, "OUT", str(tmp_path))
    g.main(["yue", "ko"])
    assert sorted(os.listdir(tmp_path)) == ["meeting_ko_short.json", "meeting_yue_short.json"]
    for n in os.listdir(tmp_path):
        made, repo = json.loads((tmp_path / n).read_text(encoding="utf-8")), json.loads(before[n].decode("utf-8"))
        for d in (made, repo):                # wav 合成後 PC 會在 repo 的 json 補 sha256、長度
            for k in ("sha256", "duration_s"):
                d["audio"].pop(k, None)
            d.pop("minutes")
        assert made == repo
    g.main([])
    assert sorted(os.listdir(tmp_path)) == sorted(f"meeting_{x}_short.json" for x in g.LANGS)
    with pytest.raises(SystemExit):
        g.main(["xx"])
