"""葡／義／德文測試會議 fixture (12-24 Andrew：新增義大利文、德文；葡萄牙文同批，.229 回報 20261220_110047)。
只驗文字：26 句和 en_short 同說話人序列；檢查點都在稿子裡、而且只在該在的句子；人名和星期在同樣的句子；repo 的 json 就是產生器產的。
P163 (粵、韓) 要求稿子全寫阿拉伯數字，這三種照原文寫法 (dez、dieci、zehn)，所以另開一份。"""
import json
import os

import pytest

import scoring

FIX = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "e2e", "fixtures")
NEW = ("pt", "it", "de")
DAYS = {"pt": ("quinta-feira", "quarta-feira"), "it": ("giovedì", "mercoledì"), "de": ("Donnerstag", "Mittwoch")}


def load(lang):
    with open(os.path.join(FIX, f"meeting_{lang}_short.json"), encoding="utf-8") as f:
        return json.load(f)


@pytest.mark.parametrize("lang", NEW)
def test_lines_and_speakers(lang):
    fx, en = load(lang), load("en")
    assert fx["lang"] == lang and len(fx["lines"]) == 26 and [s for s, _ in fx["lines"]] == [s for s, _ in en["lines"]]
    assert all(t.strip() == t and t for _, t in fx["lines"])
    assert set(fx["voices"]) == {"A", "B", "C"} and len(set(fx["voices"].values())) == 3
    assert all(v.lower().startswith(lang) for v in fx["voices"].values())


@pytest.mark.parametrize("lang", NEW)
def test_facts_found_only_in_their_lines(lang):
    fx, en = load(lang), load("en")
    lines = [t for _, t in fx["lines"]]
    ref = " ".join(lines)
    for key in ("facts", "recap_facts"):
        assert list(fx[key]) == list(en[key])
        assert [k for k, v in scoring.fact_hits(ref, fx[key]).items() if not v] == []
    assert scoring.transcript_checks(ref, fx)["fact_recall"] == 1.0
    assert scoring.summary_checks(ref, fx)["topic_coverage"] == 1.0
    for k, vs in fx["facts"].items():
        rest = " ".join(t for t in lines if not scoring.fact_hits(t, {k: vs})[k])
        assert not scoring.fact_hits(rest, {k: vs})[k], k
        assert 1 <= sum(scoring.fact_hits(t, {k: vs})[k] for t in lines) <= 4, k


@pytest.mark.parametrize("lang", NEW)
def test_names_and_days_in_the_same_lines_as_english(lang):
    thu, wed = DAYS[lang]
    pairs = [(n, n) for n in ("Mary", "David", "Kevin", "John", "Lotus Tech")] + [("Thursday", thu), ("Wednesday", wed)]
    for i, ((_, en), (_, t)) in enumerate(zip(load("en")["lines"], load(lang)["lines"])):
        for name, local in pairs:
            assert (name in en) == (local in t), (i, name, t)


def test_generator_matches_repo(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(os.path.dirname(FIX))
    import gen_lang_fixtures as g
    monkeypatch.setattr(g, "OUT", str(tmp_path))
    g.main(list(NEW))
    for lang in NEW:
        made, repo = json.loads((tmp_path / f"meeting_{lang}_short.json").read_text(encoding="utf-8")), load(lang)
        for d in (made, repo):
            for k in ("sha256", "duration_s"):
                d["audio"].pop(k, None)
            d.pop("minutes")
        assert made == repo
