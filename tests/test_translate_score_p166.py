"""P166（2026-12-11 localnote@mac）：即時翻譯的評分工具 tools/e2e/translate_score.py 和中文參考稿 meeting_zh_short.json。
- zh_short 和 en_short 句數、說話人序列、檢查點一致，每句的人名、數字相同。
- live_tr.json 的格式以產品為準：有一項直接用 LiveTranslator 產生 dump。
- 合成的 live_tr：完全對、漏事實、保留原文、空檔。sacrebleu 沒裝照樣通過 (只有 chrF 數值那一項 importorskip)。
環境變數：PI5_* 清掉。
"""
import asyncio
import builtins
import json
import os
import sys
import types

import pytest

sys.modules.setdefault("config", types.SimpleNamespace(WHISPER_MODEL_SIZE="small", WHISPER_DEVICE="cpu", WHISPER_COMPUTE_TYPE="int8",
                                                       DEFAULT_TTS_VOICE="x", DATA_DIR=os.path.join(os.path.dirname(__file__), "_tmp_data")))

import scoring  # noqa: E402
import translate_score as ts  # noqa: E402

FIX = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "e2e", "fixtures")


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for k in list(os.environ):
        if k.startswith("PI5_"):
            monkeypatch.delenv(k)


def load(lang):
    with open(os.path.join(FIX, f"meeting_{lang}_short.json"), encoding="utf-8") as f:
        return json.load(f)


def lines(lang):
    return [t for _, t in load(lang)["lines"]]


def dump(src, out, target, **extra):
    segs = [{"src": s, "out": o, "target": target} for s, o in zip(src, out)]
    return {"mode": target, "segments": segs, "latencies": [1.0] * len(segs), "live_tr_segments": len(segs), "live_tr_done": len(segs),
            "live_tr_kept": 0, "live_tr_lat_p50": 3.1, "live_tr_lat_p90": 7.5, **extra}


def write(tmp_path, d, name="job1.live_tr.json"):
    p = tmp_path / name
    p.write_text(json.dumps(d, ensure_ascii=False) if not isinstance(d, str) else d, encoding="utf-8")
    return str(p)


# ---------- zh_short

def test_zh_short_parallel_to_en_short():
    zh, en = load("zh"), load("en")
    assert zh["lang"] == "zh" and len(zh["lines"]) == len(en["lines"]) == 26
    assert [s for s, _ in zh["lines"]] == [s for s, _ in en["lines"]]
    for k in ("facts", "recap_facts"):
        assert list(zh[k]) == list(en[k])
    assert zh["n_topics"] == len(zh["topic_keywords"]) == 4
    assert all(t and t.strip() == t for _, t in zh["lines"])
    text = "".join(t for _, t in zh["lines"])
    from summary_utils import simplified_chars_to_traditional
    assert simplified_chars_to_traditional(text) == text


def test_zh_short_names_in_same_lines():
    names = dict(Mary="Mary", David="David", Kevin="Kevin", John="John", **{"Lotus Tech": "Lotus Tech"}, Thursday="週四", Wednesday="週三")
    for i, (e, z) in enumerate(zip(lines("en"), lines("zh"))):
        z = z.replace("上週三樓", "")           # 上週／三樓，不是星期三
        for a, b in names.items():
            assert (a in e) == (b in z), (i, a, z)


# 每句的數字 (國字)；「第幾個議題」「一堂」「一起」不算
ZH_NUMBERS = {3: ["九月二日", "三十個"], 4: ["二十二個", "八個"], 7: ["三樓"], 9: ["八支", "八月十五日"], 13: ["三月十五日"],
              14: ["十輪", "一百台", "三天"], 16: ["二月二十八日", "兩百台"], 17: ["百分之六"], 18: ["三十台"], 23: ["十輪", "三月十五日"], 24: ["三十台"]}


def test_zh_short_numbers():
    for i, z in enumerate(lines("zh")):
        assert all(n in z for n in ZH_NUMBERS.get(i, [])), (i, z)
        assert not any(c.isdigit() and c.isascii() for c in z), (i, z)


def test_zh_generator_matches_repo(monkeypatch, tmp_path):
    import gen_lang_fixtures as g
    monkeypatch.setattr(g, "OUT", str(tmp_path))
    g.main(["zh"])
    made, repo = json.loads((tmp_path / "meeting_zh_short.json").read_text(encoding="utf-8")), load("zh")
    for d in (made, repo):
        for k in ("sha256", "duration_s"):
            d["audio"].pop(k, None)
        d.pop("minutes")
    assert made == repo


# ---------- 事實

@pytest.mark.parametrize("lang", ["en", "zh"])
def test_reference_has_every_fact(lang):
    sep = " " if lang == "en" else ""
    hits = ts.fact_hits(sep.join(lines(lang)), load(lang)["facts"], lang)
    assert len(hits) == 19 and all(hits.values()), hits


def test_zh_facts_with_arabic_digits():
    t = ("9月2日有30個名額，22人報名，剩8個名額，交給瑪麗。裝了8盞警示燈，8月15日前，大衛負責。3月15日上線，10次測試，100台，凱文。"
         "蓮花科技2月28日前要200台，降價6%，先簽30台，約翰星期三回覆。")
    hits = ts.fact_hits(t, load("zh")["facts"], "zh")
    assert all(hits.values()), hits


@pytest.mark.parametrize("lang,text,key", [
    ("en", "Lotus wants 2000 units.", "T4訂單-數量"),            # 200 → 2000 翻錯，不能算有
    ("en", "Lotus wants 1,200 units.", "T4訂單-數量"),
    ("en", "by February 28", "T1訓練-剩餘"),                     # 28 裡的 8
    ("en", "In summary, send the names.", "T1訓練-負責人"),       # summary 裡的 mary
    ("en", "a 16 percent discount", "T4訂單-折扣"),
    ("zh", "需要2000台", "T4訂單-數量"),
    ("zh", "降價16%", "T4訂單-折扣"),
    ("zh", "降價百分之十六", "T4訂單-折扣"),
    ("zh", "簽一百三十台", "T4訂單-試單"),
    ("zh", "測試二十輪", "T3韌體-輪數"),
    ("zh", "3月1日", "T3韌體-上線"),
    ("zh", "上週三樓產線", "T4訂單-回覆"),
])
def test_fact_not_hit(lang, text, key):
    assert not ts.fact_hits(text, load(lang)["facts"], lang)[key]


@pytest.mark.parametrize("lang,text,key", [
    ("en", "on 15 March", "T3韌體-上線"),                        # 西、阿、馬來文翻過來常是日在前
    ("en", "on the 15th of March", "T3韌體-上線"),
    ("en", "by Feb 28th", "T4訂單-日期"),
    ("en", "September second", "T1訓練-日期"),
    ("en", "by August 15, 22 people", "T2工安-期限"),
    ("en", "twenty-two people", "T1訓練-已報名"),
    ("en", "two hundred units", "T4訂單-數量"),
    ("en", "a six percent discount", "T4訂單-折扣"),
    ("en", "8 WARNING lights", "T2工安-警示燈"),
    ("zh", "折扣百分之6", "T4訂單-折扣"),
    ("zh", "折扣 6 ％", "T4訂單-折扣"),
    ("zh", "在 100 臺設備", "T3韌體-台數"),
    ("zh", "John將在周三前回覆", "T4訂單-回覆"),
])
def test_fact_hit(lang, text, key):
    assert ts.fact_hits(text, load(lang)["facts"], lang)[key]


# ---------- 保留原文

@pytest.mark.parametrize("seg,reason", [
    ({"src": "今天開會。", "out": "今天開會。", "target": "en", "kept": "rejected"}, "kept:rejected"),
    ({"src": "今天開會。", "out": "今天開會。", "target": "en"}, "same"),                       # 11-24 以前的檔沒有 kept
    ({"src": "La réunion commence.", "out": "La réunion commence", "target": "en"}, "same"),     # 只差標點也算
    ({"src": "네.", "out": "네.", "target": "zh"}, "same"),
    ({"src": "全員訓練完成。", "out": "Complete 全員 training.", "target": "en"}, "residue"),
    ({"src": "Nobody was hurt.", "out": "Nobody was hurt at all.", "target": "zh"}, "residue"),
    ({"src": "l'an dernier", "out": "前年45,000 l'an dernier, donc c'est bon", "target": "zh"}, "residue"),
])
def test_kept_reason(seg, reason):
    assert ts.kept_reason(seg) == reason


@pytest.mark.parametrize("seg", [
    {"src": "Kevin bestellt heute bei Lotus Tech.", "out": "Kevin今天向Lotus Tech訂購。", "target": "zh"},      # 人名、產品名
    {"src": "IBM", "out": "IBM", "target": "zh"},                                                    # 縮寫 (產品的規則)
    {"src": "ポケモンのゲーム", "out": "「ポケモン」遊戲", "target": "zh"},
    {"src": "We have a few topics to cover.", "out": "We have a few topics to cover.", "target": "en"},   # 原文本來就是英文：照抄
    {"src": "We have a few topics.", "out": "We have a few topics.", "target": "en", "kept": "whisper_en_only"},
    {"src": "我們有幾個議題。", "out": "我們有幾個議題。", "target": "zh"},
    {"src": "30.", "out": "30.", "target": "en"},
    {"src": "今天開會。", "out": "We meet today.", "target": "en"},
    {"src": "今天開會。", "out": None, "target": None},                                                # 還沒翻
])
def test_not_kept(seg):
    assert ts.kept_reason(seg) == ""


def test_known_false_positive_name_heavy_short_line():
    """已知誤抓 (產品規則本來就這樣，寫進報告)：很短、幾乎都是人名的中文譯文。PC 的 --scan 要看的就是這種。"""
    assert ts.kept_reason({"src": "Kevin bestellt bei Lotus Tech.", "out": "Kevin向Lotus Tech訂購。", "target": "zh"}) == "residue"


def test_korean_left_in_english_listed_separately():
    """產品的判斷只看漢字：英文譯文夾韓文漏掉，另外列出、不算進比例。"""
    d = dump(lines("ko"), lines("en"), "en")
    d["segments"][5]["out"] = "Please send 이름 to Mary by Thursday."
    r = ts.score(d)
    assert r["kept"] == 0 and r["other_script"] == [5]


def test_residue_uses_product_rule(monkeypatch):
    """夾原文沿用產品的 transcript_translate.untranslated_left，不是另一套規則。"""
    seen = []
    monkeypatch.setattr(ts.tt, "untranslated_left", lambda t, tgt: seen.append((t, tgt)) or True)
    assert ts.kept_reason({"src": "abc", "out": "xyz", "target": "en"}) == "residue"
    assert seen == [("xyz", "en")]


def test_whisper_engine_kept_segments_belong_to_english():
    """WhisperLiveTranslator 沒翻成的段 target 寫 "zh"，但整場是翻英文。"""
    d = dump(lines("ja"), lines("en"), "en", live_tr_engine="whisper")
    d["segments"][0] = {"src": "はい", "out": "はい", "target": "zh", "kept": "no_audio"}
    r = ts.score(d)
    assert r["target"] == "en" and r["kept"] == 1 and not r["mixed"]


# ---------- 整份評分

@pytest.mark.parametrize("src,target", [("ja", "en"), ("ko", "zh")])
def test_perfect(src, target):
    r = ts.score(dump(lines(src), lines(target), target))
    assert r["target"] == target and r["ref"] == f"meeting_{target}_short"
    assert r["fact_rate"] == 1.0 and r["facts_missing"] == [] and r["kept_ratio"] == 0.0
    assert (r["lat_p50"], r["lat_p90"]) == (3.1, 7.5)
    assert r["segments"] == r["done"] == 26 and r["len_ratio"] == 1.0


def test_missing_facts():
    out = [t.replace("Kevin", "Calvin").replace("200 sample", "2000 sample") for t in lines("en")]
    r = ts.score(dump(lines("ja"), out, "en"))
    assert r["facts_missing"] == ["T3韌體-負責人", "T4訂單-數量"] and r["fact_rate"] == round(17 / 19, 4)
    assert r["kept_ratio"] == 0.0


def test_kept_ratio_over_translated_segments():
    src, out = lines("es"), lines("en")
    out[0] = src[0]
    d = dump(src, out, "en")
    d["segments"][3].update(out=src[3], kept="rejected")
    d["segments"][25].update(out=None, target=None)           # 還沒翻：不進分母
    r = ts.score(d)
    assert (r["kept"], r["done"], r["segments"]) == (2, 25, 26) and r["kept_ratio"] == 0.08
    assert [(i, why) for i, why, *_ in r["kept_list"]] == [(0, "same"), (3, "kept:rejected")]


@pytest.mark.parametrize("d", ["", "  \n", "{}", '{"segments": []}', '{"segments": null}', '{"mode": "en", "segments": [{"src": "a", "out": null, "target": null}]}'])
def test_empty(tmp_path, capsys, d):
    assert ts.main([write(tmp_path, d)]) == 0
    assert "空檔" in capsys.readouterr().out


@pytest.mark.parametrize("d", ["{", "[1, 2]", '{"segments": [3]}', '{"segments": "x"}', '{"segments": [{"src": 1, "out": 2}]}'])
def test_broken_file_listed_and_exit_1(tmp_path, capsys, d):
    good = write(tmp_path, dump(lines("ja"), lines("en"), "en"), "good.live_tr.json")
    assert ts.main([write(tmp_path, d, "bad.live_tr.json"), good]) == 1
    cap = capsys.readouterr()
    assert "bad.live_tr.json" in cap.err and "good.live_tr.json" in cap.out


def test_missing_path_exit_1(tmp_path, capsys):
    assert ts.main([str(tmp_path / "no.live_tr.json")]) == 1


def test_other_target_has_no_reference(tmp_path, capsys):
    p = write(tmp_path, dump(lines("en"), lines("ja"), "ja"))
    assert ts.main([p]) == 0
    out = capsys.readouterr().out
    assert "沒有參考稿" in out and "100" not in out.split("沒有參考稿")[0].split("|")[-2]
    r = ts.score(dump(lines("en"), lines("ja"), "ja"))
    assert r["fact_rate"] is None and r["chrf"] is None and r["kept_ratio"] == 0.0


def test_no_latency_prints_na(tmp_path, capsys):
    d = dump(lines("ja"), lines("en"), "en")
    del d["live_tr_lat_p50"], d["live_tr_lat_p90"]
    assert ts.main([write(tmp_path, d)]) == 0
    assert "n/a" in capsys.readouterr().out


def test_mixed_targets_flagged():
    d = dump(lines("ja"), lines("en"), "en")
    d["segments"][0].update(out="好，我們開始今天的週會。", target="zh")
    r = ts.score(d)
    assert r["target"] == "en" and r["mixed"] == {"en": 25, "zh": 1}


def test_other_meeting_length_flagged(tmp_path, capsys):
    assert ts.main([write(tmp_path, dump(["会議"] * 3, ["The meeting starts now."] * 3, "en"))]) == 0
    assert "可能不是同一場會議" in capsys.readouterr().out


def test_directory_recursive_and_json(tmp_path, capsys):
    (tmp_path / "a" / "b").mkdir(parents=True)
    write(tmp_path / "a" / "b", dump(lines("ja"), lines("en"), "en"))
    write(tmp_path / "a", {"transcript": "x"}, "e2e_run.json")
    assert ts.main([str(tmp_path), "--json", str(tmp_path / "o.json")]) == 0
    rows = json.loads((tmp_path / "o.json").read_text(encoding="utf-8"))
    assert [r["file"] for r in rows] == ["a/b/job1.live_tr.json"] and rows[0]["fact_rate"] == 1.0


def test_directory_without_files(tmp_path, capsys):
    assert ts.main([str(tmp_path)]) == 1


def test_scan_prints_numbers_not_text(tmp_path, capsys):
    src, out = lines("ko"), lines("en")
    for i in range(7):
        out[i] = src[i]
    p = write(tmp_path, dump(src, out, "en"))
    assert ts.main([p, "--scan"]) == 0
    txt = capsys.readouterr().out
    assert sum("原文 " in x and "譯文 " in x for x in txt.splitlines()) == 5 and "另有 2 段" in txt
    assert not any(s in txt for s in src)
    assert ts.main([p, "--scan", "--show-text"]) == 0
    assert src[0] in capsys.readouterr().out


def test_fixture_option_overrides_reference(tmp_path):
    fx = {"lang": "en", "lines": [["A", "Alice has 5 cats."]], "facts": {"貓": ["5 cats"]}}
    p = tmp_path / "fx.json"
    p.write_text(json.dumps(fx), encoding="utf-8")
    r = ts.score(dump(["アリス"], ["Alice has five cats."], "en"), fixture=str(p))
    assert r["fact_rate"] == 1.0 and r["ref"] == "fx"


# ---------- chrF

def test_without_sacrebleu(monkeypatch, tmp_path, capsys):
    real = builtins.__import__

    def fake(name, *a, **k):
        if name.split(".")[0] == "sacrebleu":
            raise ImportError(name)
        return real(name, *a, **k)
    monkeypatch.setattr(builtins, "__import__", fake)
    for k in [k for k in sys.modules if k.split(".")[0] == "sacrebleu"]:
        monkeypatch.delitem(sys.modules, k)
    assert ts.main([write(tmp_path, dump(lines("ja"), lines("en"), "en"))]) == 0
    assert "sacrebleu 沒裝，chrF 跳過" in capsys.readouterr().out


def test_chrf_called_with_whole_text(monkeypatch):
    """整份譯文接成一串對整份參考稿 (英文用空白接、中文直接接)；用假的 sacrebleu 看傳進去的東西，不驗分數。"""
    calls = []

    class CHRF:
        def corpus_score(self, hyps, refs):
            calls.append((hyps, refs))
            return types.SimpleNamespace(score=12.345)
    m = types.ModuleType("sacrebleu.metrics")
    m.CHRF = CHRF
    monkeypatch.setitem(sys.modules, "sacrebleu", types.ModuleType("sacrebleu"))
    monkeypatch.setitem(sys.modules, "sacrebleu.metrics", m)
    for lang, sep in (("en", " "), ("zh", "")):
        assert ts.score(dump(lines("ja"), lines(lang), lang))["chrf"] == pytest.approx(12.345, abs=0.01)
        want = ts.chrf_form(sep.join(lines(lang)), lang)
        assert calls[-1] == ([want], [[want]])


def test_chrf_zh_digits_same_as_chinese_numerals(monkeypatch):
    """PC 12-11 選 (b)：中文 chrF 前兩邊都把國字數字轉成阿拉伯數字——譯文寫「30個」、參考稿寫「三十個」不扣分。"""
    pytest.importorskip("cn2an")
    calls = []

    class CHRF:
        def corpus_score(self, hyps, refs):
            calls.append((hyps, refs))
            return types.SimpleNamespace(score=1.0)
    m = types.ModuleType("sacrebleu.metrics")
    m.CHRF = CHRF
    monkeypatch.setitem(sys.modules, "sacrebleu", types.ModuleType("sacrebleu"))
    monkeypatch.setitem(sys.modules, "sacrebleu.metrics", m)
    ref = lines("zh")
    hyp = [scoring._cn_digits(t) for t in ref]
    assert hyp != ref and any("30" in t for t in hyp) and any("三十" in t for t in ref)
    ts.score(dump(lines("ja"), hyp, "zh"))
    assert calls[-1][0] == [calls[-1][1][0][0]]
    assert ts.chrf_form("9月2日", "en") == "9月2日" and ts.chrf_form("三十個", "zh") == "30個"


def test_chrf_values():
    pytest.importorskip("sacrebleu")
    good = ts.score(dump(lines("ja"), lines("zh"), "zh"))["chrf"]
    bad = ts.score(dump(lines("ja"), [t[::-1] for t in lines("zh")], "zh"))["chrf"]
    assert good == pytest.approx(100.0) and bad < good


# ---------- 格式以產品為準

def test_real_dump_format(monkeypatch):
    import live_translate as lt
    en, ja = lines("en"), lines("ja")

    async def fake(units, tgt, *a, **k):
        return {"done": {i: en[ja.index(u)] for i, u in enumerate(units) if u != ja[2]}, "llm_calls": 1, "stopped": False}
    monkeypatch.setattr(lt.tt, "_translate_flat", fake)

    async def go():
        t = lt.LiveTranslator("en")
        for s in ja:
            t.add(s)
        t.close()
        await t.run()
        return t.dump()
    d = json.loads(json.dumps(asyncio.run(go()), ensure_ascii=False))
    r = ts.score(d)
    assert r["segments"] == 26 and r["kept"] == 1 and r["kept_list"][0][:2] == (2, "kept:rejected")
    assert r["fact_rate"] == 1.0 and r["lat_p50"] is not None and r["lat_p90"] is not None
