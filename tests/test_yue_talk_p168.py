"""P168（2026-12-11 localnote@mac）：第二份粵語測資 meeting_yue_talk.json (口語，書店的會議；tools/e2e/gen_lang_fixtures.py yue_talk 產生)。
給 SenseVoice 的粵語用字修正 (係／系、咗／左、返／反、俾) 當資料：口語字要夠多，也要有「系統、關係、返回、俾斯麥、左邊、反對」這些不能改的詞。
只驗文字，不合成語音。環境變數：PI5_* 清掉。
"""
import json
import os
import re

import pytest

import scoring

FIX = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "e2e", "fixtures")
# 一般名詞裡的字，不是口語用法：數口語字之前先拿掉
COUNTER = {"系統": 3, "關係": 2, "返回": 2, "俾斯麥": 2, "左邊": 1, "反對": 1, "系列": 1}
SPOKEN = {"係": 6, "咗": 6, "俾": 6, "返": 6, "嘅": 2, "唔": 2, "喺": 2, "啲": 2, "佢": 2, "冇": 2, "嚟": 2}


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for k in list(os.environ):
        if k.startswith("PI5_"):
            monkeypatch.delenv(k)


def load(name="yue_talk"):
    with open(os.path.join(FIX, f"meeting_{name}.json"), encoding="utf-8") as f:
        return json.load(f)


def ref(name="yue_talk"):
    return "".join(t for _, t in load(name)["lines"])


def test_structure_like_yue_short():
    fx, short = load(), load("yue_short")
    assert list(fx) == list(short) and fx["lang"] == "yue" and fx["schema"] == short["schema"]
    assert set(short["audio"]) - {"duration_s", "sha256"} <= set(fx["audio"]) and fx["audio"]["file"] == "meeting_yue_talk.wav"
    assert 28 <= len(fx["lines"]) <= 32 and 3 <= fx["minutes"] <= 4
    assert all(t and t.strip() == t for _, t in fx["lines"])


def test_three_speakers():
    fx = load()
    spk = [s for s, _ in fx["lines"]]
    assert set(spk) == set(fx["voices"]) == {"A", "B", "C"} and all(spk.count(s) >= 6 for s in "ABC")
    assert spk[0] == spk[-1] == "A"
    assert len(set(fx["voices"].values())) == 3 and all(v.startswith("zh-HK-") for v in fx["voices"].values())


def spoken_text():
    t = ref()
    for w in COUNTER:
        t = t.replace(w, "")
    return t


@pytest.mark.parametrize("ch", list(SPOKEN))
def test_spoken_chars(ch):
    """「系統」「俾斯麥」這些詞先拿掉再數。"""
    assert spoken_text().count(ch) >= SPOKEN[ch]


@pytest.mark.parametrize("w", list(COUNTER))
def test_counter_words(w):
    assert ref().count(w) >= COUNTER[w]


def test_no_mixed_spelling():
    """參考稿自己不能兩種寫法混用：俾／畀、口語的「係」寫成「系」、「咗」寫成「左」、「返」寫成「反」。"""
    t = spoken_text()
    assert not [c for c in "畀系左反" if c in t]
    assert "的" not in t and "是" not in t and "了" not in t and "在" not in t          # 書面語


def test_facts_found_and_specific():
    fx = load()
    lines = [t for _, t in fx["lines"]]
    for key in ("facts", "recap_facts"):
        assert [k for k, v in scoring.fact_hits(ref(), fx[key]).items() if not v] == []
    assert len(fx["facts"]) >= 15
    for k, vs in fx["facts"].items():
        hit = [t for t in lines if scoring.fact_hits(t, {k: vs})[k]]
        assert 1 <= len(hit) <= 4, (k, hit)
        assert all(isinstance(v, str) and v for v in vs)
    ev = scoring.transcript_checks(ref(), fx, lang="yue")
    assert ev["cer"] == 0 and ev["fact_recall"] == 1.0
    sv = scoring.summary_checks(ref(), fx)
    assert sv["topic_coverage"] == 1.0 and fx["n_topics"] == len(fx["topic_keywords"]) == len(fx["topic_keywords_alt"]) == 4


def test_different_from_short_series():
    """主題、人名、數字都和 short 系列不同 (同一場會議的各語言版數字相同，拿粵語版比)。"""
    t, s = ref(), ref("yue_short")
    nums = lambda x: set(re.findall(r"\d+", x.replace("三樓", "3樓")))
    assert nums(t) and not nums(t) & nums(s), nums(t) & nums(s)
    assert not [w for w in ("Mary", "David", "Kevin", "John", "Lotus", "瑪麗", "大衛", "凱文", "約翰", "培訓", "安全", "韌體", "訂單", "星期三", "星期四") if w in t]
    assert not {x for _, x in load()["lines"]} & {x for _, x in load("yue_short")["lines"]}


def test_length_for_3_to_4_minutes():
    """yue_short 503 字 134 秒 (含句間停頓)：照每秒 4.4 字、句間 0.5／0.9 秒估。"""
    lines = load()["lines"]
    chars = len(scoring.norm(ref()))
    gaps = sum(0.5 if a[0] == b[0] else 0.9 for a, b in zip(lines, lines[1:])) + 1.5
    assert 180 <= chars / 4.4 + gaps <= 240


def test_generator_matches_repo(monkeypatch, tmp_path):
    import gen_lang_fixtures as g
    monkeypatch.setattr(g, "OUT", str(tmp_path))
    g.main(["yue_talk"])
    assert os.listdir(tmp_path) == ["meeting_yue_talk.json"]
    made, repo = json.loads((tmp_path / "meeting_yue_talk.json").read_text(encoding="utf-8")), load()
    for d in (made, repo):                # 合成後 PC 會補 sha256、長度
        for k in ("sha256", "duration_s"):
            d["audio"].pop(k, None)
        d.pop("minutes")
    assert made == repo


def test_generator_short_unchanged(monkeypatch, tmp_path):
    """不給名稱時照舊只產 *_short (會蓋掉 sha256 的那些)，yue_talk 要寫名字才產。"""
    import gen_lang_fixtures as g
    monkeypatch.setattr(g, "OUT", str(tmp_path))
    g.main([])
    assert sorted(os.listdir(tmp_path)) == sorted(f"meeting_{x}_short.json" for x in g.LANGS)


def test_e2e_scores_as_cantonese():
    import e2e
    assert e2e.score_lang(load()) == "yue"
