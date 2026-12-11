"""P167b（2026-12-12 localnote@mac）：中、日、韓、粵文的 WER (stage_cer.words，jieba 斷詞) 也不分英文大小寫，規則和 scoring.norm (P167) 相同。
斷詞之後才轉小寫：jieba 的詞典分大小寫 (T恤、卡拉OK)，先轉會換斷法，沒有大小寫差異的稿子 WER 也會跟著變。
Mac 沒有 jieba：用假的 (分大小寫的小詞典)；有裝 jieba 的機器 (Pi) 另跑真的。環境變數：PI5_* 清掉。
"""
import itertools
import json
import os
import random
import re
import sys
import types

import pytest

import rescore_case as rc
import scoring
import stage_cer

FIX = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "e2e", "fixtures")
DICT = ["卡拉OK", "T恤", "LED", "警示", "灯", "名单", "安装", "我们"]


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for k in list(os.environ):
        if k.startswith("PI5_"):
            monkeypatch.delenv(k)
    pytest.importorskip("cn2an")
    pytest.importorskip("rapidfuzz")


@pytest.fixture
def jieba(monkeypatch):
    """假的 jieba：詞典分大小寫，其他英文數字連在一起算一個詞、中文一字一詞 (和真的 jieba 對英文的處理相同)。"""
    pat = re.compile("|".join(DICT) + r"|[a-zA-Z0-9]+|.", re.S)
    calls = []
    m = types.ModuleType("jieba")
    m.lcut = lambda s: calls.append(s) or pat.findall(s)
    monkeypatch.setitem(sys.modules, "jieba", m)
    if "opencc" not in sys.modules:
        monkeypatch.setitem(sys.modules, "opencc", types.ModuleType("opencc"))
    table = str.maketrans("燈單裝們", "灯单装们")
    monkeypatch.setattr(stage_cer, "_T2S", types.SimpleNamespace(convert=lambda s: s.translate(table)))
    return calls


def old(f, *a, **k):
    with rc.latin_lower(False):
        return f(*a, **k)


@pytest.mark.parametrize("lang", [None, "ja", "ko", "yue"])
@pytest.mark.parametrize("ref,hyp", [("名單交畀Mary", "名單交畀mary"), ("安裝LED警示燈", "安裝led警示燈"), ("École開會", "école開會")])
def test_case_not_counted(jieba, lang, ref, hyp):
    assert stage_cer.wer_num(ref, hyp, lang=lang) == 0 < old(stage_cer.wer_num, ref, hyp)


@pytest.mark.parametrize("t", ["安裝八支警示燈", "今日の会議", "ｶﾀｶﾅ", "①②²㈱", "한국어 회의", "العربية", "Привет", "十月十一日百分之十", "İ", "", None])
def test_no_latin_unchanged(jieba, t):
    assert stage_cer.words(t) == old(stage_cer.words, t)


def test_segmentation_is_not_changed(jieba):
    """jieba 看到的字串新舊一樣 (轉小寫在斷詞之後)，所以詞數不變。"""
    for t in ("LED燈", "led燈", "買T恤唱卡拉OK", "Mary同Lotus Tech"):
        del jieba[:]
        new, before = stage_cer.words(t), old(stage_cer.words, t)
        assert jieba[0] == jieba[1] and len(new) == len(before)
        assert new == [scoring.latin_lower(w) for w in before]
    assert stage_cer.words("LED燈") == stage_cer.words("led燈") == ["led", "灯"]


def test_known_limit_dictionary_words(jieba):
    """已知限制：詞典收的是大寫的詞 (T恤)，小寫斷法不同 (t｜恤)，還是算錯 (比舊的不會更差)。"""
    assert stage_cer.words("T恤") == ["t恤"] and stage_cer.words("t恤") == ["t", "恤"]
    assert 0 < stage_cer.wer_num("T恤", "t恤") <= old(stage_cer.wer_num, "T恤", "t恤")
    # 兩邊都寫 T恤：新舊一樣 (先轉小寫的話，分母會從 2 變 3)
    assert stage_cer.wer_num("T恤好", "T恤", ) == old(stage_cer.wer_num, "T恤好", "T恤") == 0.5


def test_known_limit_fullwidth(jieba):
    """已知限制：jieba 把全形英文一字一詞切開 (半形整串一詞)，所以全形對半形在 WER 還是錯，和舊的一樣；全形自己的大小寫照樣不分。"""
    assert stage_cer.wer_num("請Ｍａｒｙ", "請mary") == old(stage_cer.wer_num, "請Ｍａｒｙ", "請mary") > 0
    assert stage_cer.wer_num("請ＭＡＲＹ", "請ｍａｒｙ") == 0
    assert stage_cer.wer_num("請Ｍａｒｙ", "請mary", lang="yue") == 0       # 給語系時先做 NFKC，就一樣了


def test_never_higher(jieba):
    r = random.Random(167)
    bits = ["T恤", "t恤", "卡拉OK", "卡拉ok", "LED", "led", "Led", "燈", "名單", "Mary", "mary", "ＥＲＰ", "erp", "好", "三十", "30", "，"]
    diff = 0
    for _ in range(3000):
        a, b = ("".join(r.choice(bits) for _ in range(r.randint(1, 8))) for _ in range(2))
        n, o = stage_cer.wer_num(a, b), old(stage_cer.wer_num, a, b)
        assert n <= o, (a, b)
        diff += n != o
    assert diff > 100


def test_spaced_languages_unchanged():
    for a, b in itertools.permutations(["The LED lights", "the led Lights.", "Ecole École İ", "eight Units"], 2):
        for num in (True, False):
            assert stage_cer.wer_num(a, b, spaced=True, numnorm=num) == old(stage_cer.wer_num, a, b, spaced=True, numnorm=num)


def test_same_rule_as_norm():
    """和 CER 用同一個函式、同一個開關。"""
    for t in ("Ｍａｒｙ", "İ", "①㈱ｶﾅ", "École K𝐀"):
        assert scoring.norm(t) == "".join(c for c in scoring.latin_lower(old(scoring.norm, t)))
        assert old(scoring.latin_lower, t) == t


# ---------- rescore_case 的 WER 欄

def fx(name):
    with open(os.path.join(FIX, f"meeting_{name}.json"), encoding="utf-8") as f:
        return json.load(f)


def save(p, d):
    p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    return str(p)


def rows(tmp_path, capsys, name, transcript, *args):
    save(tmp_path / f"e2e_{name}.json", {"label": name, "fixture": f"meeting_{name}", "job": "m_1", "transcript": transcript})
    code = rc.main([str(tmp_path), "--json", str(tmp_path / "o.out"), *args])
    out = capsys.readouterr().out
    return code, out, json.loads((tmp_path / "o.out").read_text(encoding="utf-8"))[0]


def test_rescore_wer_columns(tmp_path, capsys, jieba):
    t = "".join(x for _, x in fx("yue_short")["lines"]).replace("Mary", "mary")
    code, out, r = rows(tmp_path, capsys, "yue_short", t)
    assert code == 0 and "| wer 舊 | wer 新 |" in out and r["wer_new"] == 0 < r["wer_old"]
    row = next(x for x in out.splitlines() if x.startswith("| e2e_yue"))
    head = next(x for x in out.splitlines() if x.startswith("| 檔案"))
    assert row.count("|") == head.count("|") == out.splitlines()[1].count("|") and "0.00% | -" in row


def test_rescore_wer_lang(tmp_path, capsys, jieba):
    """--lang 給語系時 WER 也用那個語系的數字寫法 (同 stage_cer --lang-num-norm)。"""
    t = "".join(x for _, x in fx("yue_short")["lines"]).replace("名額有30個", "名額有卅個")
    assert rows(tmp_path, capsys, "yue_short", t)[2]["wer_new"] > rows(tmp_path, capsys, "yue_short", t, "--lang", "yue")[2]["wer_new"] == 0


def test_rescore_wer_english(tmp_path, capsys):
    t = " ".join(x for _, x in fx("en_short")["lines"]).lower()
    r = rows(tmp_path, capsys, "en_short", t)[2]
    assert r["wer_old"] == r["wer_new"] == 0


def test_rescore_without_jieba(tmp_path, capsys, monkeypatch):
    monkeypatch.setitem(sys.modules, "jieba", None)           # import jieba → ImportError
    t = "".join(x for _, x in fx("yue_short")["lines"]).replace("Mary", "mary")
    code, out, r = rows(tmp_path, capsys, "yue_short", t)
    assert code == 0 and r["wer_old"] is r["wer_new"] is None and "n/a" in out and "jieba" in out and r["cer_new"] == 0


def test_rescore_wer_higher_reported(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(stage_cer, "wer_num", lambda *a, **k: 0.3 if scoring.LATIN_LOWER else 0.2)
    code, _, r = rows(tmp_path, capsys, "yue_short", "".join(x for _, x in fx("yue_short")["lines"]))
    assert code == 1 and r["higher"]


def test_stage_run_wer_column(capsys, monkeypatch):
    def fake(e, a, f, polish=False, lang_norm=False):
        v = 0.1 if scoring.LATIN_LOWER else 0.2
        return {"label": "L", "engine": "Whisper", "rows": [{"stage": "S0", "cer_num": 0.5, "cer_raw": 0.5, "wer_num": v}]}
    monkeypatch.setattr(stage_cer, "score_run", fake)
    assert rc.main(["--run", "E", "A", "F"]) == 0
    out = capsys.readouterr().out
    assert "wer_num 舊→新" in out and "| 50.00%→50.00% | 50.00%→50.00% | 20.00%→10.00% |" in out


def test_stage_run_real_score_run(tmp_path, capsys, jieba, monkeypatch):
    """score_run 本身真的跑 (只有辨識結果的重放和 jieba 是假的)：S0、S3 的 CER、WER 都只剩真的錯字。"""
    hyp = "安裝led警示燈交畀mary"
    monkeypatch.setattr(stage_cer, "stage_builder", lambda s: (lambda slices, g: ({"S0": hyp, "S3": hyp}, 0)))
    monkeypatch.setattr(stage_cer, "generic_text", lambda b, s: hyp)
    paths = [save(tmp_path / "r.json", {"transcript": hyp, "label": "L", "minutes": 1}), save(tmp_path / "a.json", {"slices": []}),
             save(tmp_path / "f.json", {"lang": "yue", "lines": [["A", "安裝LED警示燈，"], ["B", "交畀Mary。"]]})]
    assert rc.main(["--run", *paths]) == 0
    out = [x for x in capsys.readouterr().out.splitlines() if x.startswith("| L ")]
    assert len(out) == 2 and all(x.count("→0.00%") == 3 for x in out)


# ---------- 真的 jieba (Pi)

def test_real_jieba():
    pytest.importorskip("jieba")
    pytest.importorskip("opencc")
    for a, b in (("安裝LED警示燈", "安裝led警示燈"), ("名單交畀Mary", "名單交畀mary"), ("ERP系統", "erp系統")):
        assert stage_cer.wer_num(a, b) == 0 < old(stage_cer.wer_num, a, b)
    for t in ("安裝八支警示燈", "T恤同卡拉OK", "LED燈"):
        assert len(stage_cer.words(t)) == len(old(stage_cer.words, t))
