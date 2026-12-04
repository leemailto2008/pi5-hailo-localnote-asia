"""P109：YouTube 固定測資工具 (tools/e2e/yt_bench.py) 與法文數字正規化 (scoring.fr_num_norm)。只用合成的短稿。"""
import json
import os

import pytest

import scoring
import yt_bench as yb

EN_CAPS = ["What's an absolute pleasure to host my", "dear friend, Prime Minister Lawrence", "Wong", "here in Canberra.",
           ">> Thank you. Thank you, Prime Minister", "Albanese. Uh we have eight", "warning lights [snorts] and", "Jensen Wong's role was",
           "discussed. Mr. Smith said so.", ">> Thank you."]
FR_CAPS = ["[Musique]", "À l'Élysée, dans le bureau de la", "première dame. Madame Macron", "porte plainte. Jean-Michel Trogieux",
           "n'existe pas. c'est impossible. Les", "trois/4 de la famille, euh, deux", "cent mille euros. Je je refais.", "M."]


# ---------- 清理與分句 ----------
def test_clean_removes_markers_and_speaker_changes():
    text, st = yb.clean_caption_text(EN_CAPS)
    assert "[snorts]" not in text and ">>" not in text
    assert st == {">>": 2, "[snorts]": 1}
    assert text.count("\n") == 2                            # 換人記號當句界


def test_split_sentences_one_per_line():
    text, _ = yb.clean_caption_text(EN_CAPS)
    sents = [s for s, _ in yb.split_sentences(text)]
    assert sents[0] == "What's an absolute pleasure to host my dear friend, Prime Minister Lawrence Wong here in Canberra."
    assert "Mr. Smith said so." in sents                     # Mr. 不切
    assert sents[-1] == "Thank you."
    marked = [s for s, m in yb.split_sentences(text) if m]
    assert marked and "warning lights" in marked[0]          # 標記的位置記在那一句


def test_split_keeps_lowercase_after_period_in_same_sentence():
    """句號後面小寫開頭不切 (字幕的句號不一定是句界)，由 R-CTX-LOWER 標出來。"""
    sents = [s for s, _ in yb.split_sentences("Il n'existe pas. c'est impossible. Les faits.")]
    assert sents == ["Il n'existe pas. c'est impossible.", "Les faits."]


def test_v1_keeps_every_word():
    """v1 只清標記：字一個都不少 (語助詞也留著)。"""
    text, _ = yb.clean_caption_text(EN_CAPS)
    v1 = " ".join(s for s, _ in yb.split_sentences(text))
    raw = " ".join(EN_CAPS).replace("[snorts]", " ").replace(">>", " ")
    assert yb.words(v1, "en", numnorm=False) == yb.words(raw, "en", numnorm=False)


# ---------- 正規化 ----------
@pytest.mark.parametrize("src,want", [
    ("Deux cent mille euros", "200000 euros"),
    ("soixante-dix-sept ans", "77 ans"),
    ("quatre-vingt-dix-neuf", "99"),
    ("vingt et un", "21"),
    ("mille neuf cent quatre-vingt-quatre", "1984"),
    ("1 000 personnes", "1000 personnes"),
    ("six pour cent", "6 pourcent"),
    ("6 %", "6 pourcent"),
    ("le 1er janvier", "le 1 janvier"),
    ("la 2ème saison", "la 2 saison"),
    ("2 millions de dollars", "2000000 de dollars"),
    ("3,5 milliards", "3500000000"),
    ("trois/4 de la famille", "3/4 de la famille"),
])
def test_fr_num_norm(src, want):
    assert scoring.fr_num_norm(src) == want


@pytest.mark.parametrize("src", ["centre-ville", "dixième", "milliers de personnes", "Septembre", "l'unité", "trentaine"])
def test_fr_num_norm_leaves_non_numbers(src):
    """不是數字的字不動 (只轉小寫)。"""
    assert scoring.fr_num_norm(src) == src.lower()


def test_words_english_same_as_stage_cer_rule():
    """英文照 en_wer 規則 (stage_cer.words spaced=True 的同一套：en_num_norm 後取字)。"""
    assert yb.words("The 11th meeting, eight lights, 92%!", "en") == ["the", "11", "meeting", "8", "lights", "92", "percent"]
    assert yb.words("The 11th meeting", "en", numnorm=False) == ["the", "11th", "meeting"]


# ---------- 分數 ----------
def test_score_pair_perfect_and_number_writing():
    s = yb.score_pair("Lotus wants two hundred units, uh, by Friday.", "Lotus wants 200 units by Friday", "en")
    assert s["wer_num_nofiller"] == 0                        # 數字寫法、語助詞都不算
    assert s["wer_num"] > 0                                   # 語助詞 uh 漏了算一個錯
    assert s["wer_raw"] > s["wer_num"]
    fr = yb.score_pair("Deux cent mille euros, euh, versés.", "200 000 euros versés", "fr")
    assert fr["wer_num_nofiller"] == 0 and fr["cer_num"] > 0


def test_score_pair_counts_real_errors():
    s = yb.score_pair("Prime Minister Lawrence Wong", "Prime Minister Lawrence Wang", "en")
    assert s["wer_num"] == 0.25 and s["wer_raw"] == 0.25
    assert 0 < s["cer_num"] < 0.1


def test_edit_distance_fallback_matches(monkeypatch):
    import builtins
    real = builtins.__import__

    def no_rf(name, *a, **k):
        if name.startswith("rapidfuzz"):
            raise ImportError
        return real(name, *a, **k)
    monkeypatch.setattr(builtins, "__import__", no_rf)
    assert yb._edit_distance(list("kitten"), list("sitting")) == 3
    assert yb._edit_distance(["a", "b"], []) == 2


# ---------- 可疑段 ----------
def _sus(caps, lang, names):
    text, _ = yb.clean_caption_text(caps)
    sents = yb.split_sentences(text)
    audit = yb.audit_transcript(caps, lang)
    return yb.rule_suspects(sents, lang, names, audit)


def test_suspects_names_numbers_context():
    en = _sus(EN_CAPS, "en", ["Lawrence Wong", "Anthony Albanese", "Jensen Huang"])
    rules = {(x["rule"], x["text"]) for x in en}
    assert ("R-NAME-PAIR", "Jensen Wong's") in rules         # 已知 Jensen Huang
    assert ("R-NUM", "eight") in rules
    assert ("R-FILLER", "Uh") in rules
    assert ("R-MARKER", "") in rules
    assert not any(r == "R-CTX-SHORT" for r, _ in rules)     # 「Thank you.」是真的短句，不標
    fr = _sus(FR_CAPS, "fr", ["Brigitte Macron", "Jean-Michel Trogneux"])
    r2 = {(x["rule"], x["text"]) for x in fr}
    assert ("R-NAME-PAIR", "Jean-Michel Trogieux") in r2 and ("R-NAME-NEAR", "Trogieux") in r2
    assert ("R-NUM-MIXED", "trois/4") in r2
    assert ("R-CTX-SHORT", "M.") in r2                       # 結尾被截斷
    assert any(r == "R-CTX-LOWER" and t.startswith("c'est") for r, t in r2)
    assert ("R-DISFL", "Je je") in r2


def test_suspect_fields_and_positions():
    for x in _sus(EN_CAPS, "en", ["Jensen Huang"]):
        assert set(x) >= {"id", "sent", "start", "end", "text", "category", "rule", "priority", "status", "evidence", "decision", "v2_text"}
        assert x["status"] == "open" and x["evidence"] == {"whisper_medium": None, "sensevoice": None, "human": None}


def test_possessive_and_common_word_not_high():
    """「Jensen's」不是像 Jensen 的另一個名字；「Maison」像「Macron」但只到 medium。"""
    sus = yb.rule_suspects([("Jensen's role. La Maison est là.", False)], "fr", ["Jensen Huang", "Emmanuel Macron"])
    assert not any(x["rule"] == "R-NAME-NEAR" and x["text"] == "Jensen's" for x in sus)
    assert all(x["priority"] != "high" for x in sus if x["text"] == "Maison")


def test_audit_transcript_duplicates_and_rate():
    lines = ["et là on touche à la généalogie de mes parents", "et puis", "et là on touche à la généalogie de mes parents",
             "fin", "fin"]
    a = yb.audit_transcript(lines, "fr", audio_s=60)
    assert a["consecutive_duplicate_lines"] == [5]
    assert a["duplicate_long_lines"] == ["et là on touche à la généalogie de mes parents"]
    assert a["repeated_8grams"] and a["words_per_min"] == a["words"]


# ---------- v2 ----------
V1 = ["Jensen Wong's role was discussed.", "Thank you."]


@pytest.mark.parametrize("d,ok", [
    ({"sent": 1, "old": "Wong's", "new": "Huang's", "basis": "人工聽 02:31",
      "sources": [{"source": "human", "t": "02:31", "text": "Huang's"}]}, True),
    ({"sent": 1, "old": "Wong's", "new": "Huang's", "basis": "兩個引擎一致",
      "sources": [{"source": "whisper_medium", "text": "Huang's"}, {"source": "sensevoice", "text": "Huang's"}]}, True),
    ({"sent": 1, "old": "Wong's", "new": "Huang's", "basis": "只有一個引擎",
      "sources": [{"source": "whisper_medium", "text": "Huang's"}]}, False),
    ({"sent": 1, "old": "Wong's", "new": "Huang's", "basis": "兩個引擎不一致",
      "sources": [{"source": "whisper_medium", "text": "Huang's"}, {"source": "sensevoice", "text": "Wang's"}]}, False),
    ({"sent": 1, "old": "Wong's", "new": "Huang's", "basis": "人工但沒時間點",
      "sources": [{"source": "human", "text": "Huang's"}]}, False),
    ({"sent": 2, "old": "Wong's", "new": "Huang's", "basis": "句子不對",
      "sources": [{"source": "human", "t": "1:00", "text": "Huang's"}]}, False),
    ({"sent": 1, "old": "Wong's", "new": "Huang's", "sources": [{"source": "human", "t": "1:00", "text": "Huang's"}]}, False),
])
def test_v2_decision_rules(d, ok):
    v2, log = yb.apply_decisions(V1, [d])
    assert log[0]["applied"] is ok
    assert (v2[0] == "Jensen Huang's role was discussed.") is ok
    assert v2[1] == V1[1]


def test_v2_without_decisions_equals_v1():
    assert yb.apply_decisions(V1, []) == (V1, [])


# ---------- build／score (端到端，合成稿) ----------
def test_build_and_score_end_to_end(tmp_path):
    src = tmp_path / "x.txt"
    src.write_text("\n".join(FR_CAPS) + "\n", encoding="utf-8")
    out = tmp_path / "bench"
    dec = tmp_path / "d.jsonl"
    dec.write_text(json.dumps({"sent": 3, "old": "Trogieux", "new": "Trogneux", "basis": "人工聽 00:12",
                               "sources": [{"source": "human", "t": "00:12", "text": "Trogneux"}]}, ensure_ascii=False) + "\n",
                   encoding="utf-8")
    man = yb.main(["build", "--lang", "fr", "--src", str(src), "--names", "Jean-Michel Trogneux", "--out", str(out),
                   "--decisions", str(dec), "--no-audio-audit"])
    assert man["captions"]["manual"] is False and man["refs"]["v2"]["decisions_applied"] == 1
    v1 = (out / "ref_v1.txt").read_text(encoding="utf-8").splitlines()
    v2 = (out / "ref_v2.txt").read_text(encoding="utf-8").splitlines()
    assert sum(a != b for a, b in zip(v1, v2)) == 1 and "Trogneux" in v2[2]
    assert man["refs"]["v1"]["sha256"] == yb.sha256(str(out / "ref_v1.txt"))
    assert "已套用" in (out / "v2_changelog.md").read_text(encoding="utf-8")
    hyp = tmp_path / "hyp.txt"
    hyp.write_text("À l'Élysée dans le bureau de la première dame", encoding="utf-8")
    run = yb.main(["score", "--bench", str(out), "--hyp", str(hyp), "--label", "合成", "--out", str(tmp_path / "rep")])
    assert [r["stage"] for r in run["rows"]] == ["v1", "v2"]
    for r in run["rows"]:                                    # 和 stage_cer 的列同名欄位
        assert {"cer_num", "wer_num", "cer_raw", "wer_raw"} <= set(r)
    md = (tmp_path / "rep.md").read_text(encoding="utf-8")
    assert md.startswith("### 合成｜") and "| 參考稿 | CER | WER |" in md
    assert json.loads((tmp_path / "rep.json").read_text(encoding="utf-8"))[0]["rows"][0]["label"] == "參考稿 v1"


def test_score_mock_is_labelled(tmp_path):
    src = tmp_path / "x.txt"
    src.write_text("\n".join(EN_CAPS) + "\n", encoding="utf-8")
    out = tmp_path / "b"
    yb.main(["build", "--lang", "en", "--src", str(src), "--out", str(out), "--no-audio-audit"])
    run = yb.main(["score", "--bench", str(out), "--stt", "mock"])
    assert run["engine"].startswith("mock") and run["rows"][0]["wer_num"] > 0


def test_no_network_imports():
    """工具本身不連網路 (下載只用 yt-dlp，手動跑)。"""
    with open(yb.__file__, encoding="utf-8") as f:
        src = f.read()
    for bad in ("import urllib", "import requests", "import socket", "http.client", "yt_dlp"):
        assert bad not in src
