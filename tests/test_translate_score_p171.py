"""P171（2026-12-12 localnote@mac）：translate_score 的保留原文 v2。
- residue_latin：英文譯文夾法／西／馬來文 (拉丁字母)，用功能詞的個數、連續個數判斷；英文本來就有的外來詞、人名、地名不算。
- other_script：英文譯文夾韓文、假名、阿拉伯文，算進 v2 (舊欄位照舊)。
- 舊欄位 (kept、kept_ratio、kept_list、other_script) 不變；翻中文的段 v2＝舊值。
- --scan-v2：只列 v2 新算進去的段；預設不印內容。
全部是合成的 live_tr，不用實錄。環境變數：PI5_* 清掉。
"""
import json
import os
import sys
import types

import pytest

sys.modules.setdefault("config", types.SimpleNamespace(WHISPER_MODEL_SIZE="small", WHISPER_DEVICE="cpu", WHISPER_COMPUTE_TYPE="int8",
                                                       DEFAULT_TTS_VOICE="x", DATA_DIR=os.path.join(os.path.dirname(__file__), "_tmp_data")))

import translate_score as ts  # noqa: E402

FIX = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "e2e", "fixtures")


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for k in list(os.environ):
        if k.startswith("PI5_"):
            monkeypatch.delenv(k)


def lines(lang):
    with open(os.path.join(FIX, f"meeting_{lang}_short.json"), encoding="utf-8") as f:
        return [t for _, t in json.load(f)["lines"]]


def dump(src, out, target, **extra):
    segs = [{"src": s, "out": o, "target": target} for s, o in zip(src, out)]
    return {"mode": target, "segments": segs, "latencies": [1.0] * len(segs), "live_tr_segments": len(segs), "live_tr_done": len(segs),
            "live_tr_kept": 0, "live_tr_lat_p50": 3.1, "live_tr_lat_p90": 7.5, **extra}


def write(folder, d, name="job1.live_tr.json"):
    p = folder / name
    p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    return str(p)


# ---------- 合成語料 (門檻試驗也用這一份：報告「門檻試驗」)

POSITIVE = [   # (語言, 英文譯文夾原文)
    ("fr", "The rent increased by five percent, et le prix des maisons est très élevé dans la ville."),
    ("fr", "Le gouvernement a annoncé une nouvelle politique pour les jeunes."),
    ("fr", "We will discuss the budget, mais il faut que le comité valide."),
    ("fr", "Next quarter, nous allons augmenter la production dans les usines du nord."),
    ("fr", "The meeting starts at nine, mais c'est pas possible pour moi."),
    ("fr", "Kevin said that the samples qui sont dans le laboratoire are ready."),
    ("fr", "Les ventes ont baissé de dix pour cent cette année."),
    ("fr", "Il est important que tout le monde soit présent demain."),
    ("es", "Sales went up, pero el precio de las casas es muy alto para la gente."),
    ("es", "El gobierno anunció una nueva política para los jóvenes."),
    ("es", "We met the client, y hablamos con el director del banco."),
    ("es", "Thanks for coming, es un placer trabajar con ustedes."),
    ("es", "The order was delayed por el problema con los proveedores."),
    ("es", "Las ventas subieron un diez por ciento este año."),
    ("es", "Mary confirmed que el informe está listo para mañana."),
    ("es", "Es muy importante que todos lleguen a tiempo mañana."),
    ("ms", "The housing price rose, dan kerajaan akan memberi bantuan untuk rakyat."),
    ("ms", "Kerajaan mengumumkan dasar baru untuk golongan muda yang tidak bekerja."),
    ("ms", "We agree, tetapi ini tidak boleh dilakukan dengan cepat."),
    ("ms", "Please check the report itu yang saya hantar semalam."),
    ("ms", "Harga rumah di bandar ini terlalu tinggi untuk orang muda."),
    ("ms", "The supplier said barang itu tidak sampai lagi."),
    ("ms", "Kami akan berbincang dengan pihak bank minggu depan untuk pinjaman itu."),
    ("ms", "Saya rasa projek ini tidak akan siap tepat pada masanya."),
]

MISSED = [     # 已知漏抓 (寫進報告)：功能詞只有一個，或都不在表裡
    ("es", "The project is delayed porque el equipo no tiene tiempo."),
    ("ms", "The team said projek ini akan siap dalam masa dua minggu."),
    ("fr", "Merci pour tout."),                                             # 太短：不判
    ("fr", "The budget was approved, mais nous attendons toujours la réponse."),
]

NEGATIVE = [   # 英文本來就有的外來詞、人名、地名，放在一般長度的英文句子裡
    "The agreement has become a de facto standard for the whole industry.",
    "The price itself is not the problem per se, it is the timing.",
    "The hotel offers an a la carte menu for all of its guests.",
    "Please send me your resume before the interview on Friday.",
    "Mr. Yang will present the quarterly sales report this afternoon.",
    "Dan said the shipment would arrive next Tuesday morning.",
    "Di Maria scored twice in the second half of the match.",
    "Our new office in Los Angeles opens in March next year.",
    "The conference in Las Vegas was moved to the spring.",
    "El Niño may affect the harvest and the supply chain this year.",
    "Calling the client by the wrong name was a faux pas we should avoid.",
    "Let us weigh the pros and cons before we make a final decision.",
    "Please pour the water slowly so the sample does not spill.",
    "The only con of this plan is the higher upfront cost.",
    "We met at a small café near the station to go over the details.",
    "Please attach your résumé and two references to the application.",
    "It would be naïve to expect the market to recover so quickly.",
    "Thanks, Mr. Yang.",
    # 再多幾個：一句裡好幾個專有名詞、句首的專有名詞、縮寫
    "Mr. Yang and Dan flew from Los Angeles to Las Vegas on Monday.",
    "Les Paul guitars and Del Monte peaches were both on the list.",
    "Dan and Di will review the contract with the lawyers tomorrow.",
    "The call is at nine EST, so please join a few minutes early.",
    "The est. cost of the new line is about two million dollars.",
    "We need a para-athlete category for the company sports day.",
    "The yin and yang of pricing is that margins fall as volume grows.",
]


@pytest.mark.parametrize("lang,text", POSITIVE, ids=[f"{lang}{i}" for i, (lang, _) in enumerate(POSITIVE)])
def test_residue_latin_positive(lang, text):
    r = ts.residue_latin(text)
    assert r is not None and r["lang"] == lang, r


@pytest.mark.parametrize("text", NEGATIVE, ids=[f"neg{i}" for i in range(len(NEGATIVE))])
def test_residue_latin_negative(text):
    assert ts.residue_latin(text) is None


@pytest.mark.parametrize("lang,text", MISSED, ids=[f"miss{i}" for i in range(len(MISSED))])
def test_residue_latin_known_misses(lang, text):
    """已知漏抓：寧可漏、不誤抓 (報告「已知誤判」)。改門檻時這幾句會變，要一起看反例。"""
    assert ts.residue_latin(text) is None


def test_residue_latin_details():
    r = ts.residue_latin("We met the client, y hablamos con el director del banco.")
    assert r == {"lang": "es", "hits": 3, "run": 2, "words": 11}


def test_accented_letters_alone_are_not_evidence():
    assert ts.residue_latin("The café, the résumé, the façade and the naïve plan.") is None
    assert ts.residue_latin("Señor García visited the façade of the château in Provence.") is None


def test_short_segment_not_judged():
    assert ts.residue_latin("para los jóvenes") is None          # 3 個詞：不判
    assert ts.residue_latin("dans le monde entier") is not None    # 4 個詞、連續 2 個


def test_sentence_start_capital_counts():
    """句首大寫的功能詞照樣算 (整句沒翻)；句中大寫的當專有名詞。"""
    assert ts.residue_latin("Le prix est trop élevé. Les gens sont fâchés.") is not None
    assert ts.residue_latin("We saw Le Mans and La Jolla on the trip last summer.") is None


def test_known_false_positive_two_loanwords_short_sentence():
    """已知誤抓 (報告「已知誤判」)：一句 13 個詞以內同時有兩個同語言的外來詞 (2/12 ≥ 15%)。PC 的 --scan-v2 要看的就是這種。"""
    assert ts.residue_latin("The hotel offers an a la carte menu, a real faux pas.") == {"lang": "fr", "hits": 2, "run": 1, "words": 12}


def test_thresholds_read_at_call_time(monkeypatch):
    t = "The hotel offers an a la carte menu, a real faux pas."
    monkeypatch.setattr(ts, "RESIDUE_RATIO", 0.2)
    assert ts.residue_latin(t) is None
    monkeypatch.setattr(ts, "RESIDUE_MIN_HITS", 1)
    monkeypatch.setattr(ts, "RESIDUE_RATIO", 0.05)
    assert ts.residue_latin("Please pour the water slowly so the sample does not spill.") is not None


# ---------- kept_reason_v2

@pytest.mark.parametrize("seg,reason", [
    ({"src": "Le prix est élevé.", "out": "The price, le prix des maisons, est très élevé.", "target": "en"}, "residue_latin"),
    ({"src": "이름을 보내 주세요.", "out": "Please send 이름 to Mary by Thursday.", "target": "en"}, "other_script"),
    ({"src": "名前を送って", "out": "Please send the なまえ to Mary.", "target": "en"}, "other_script"),
    ({"src": "أرسل الاسم", "out": "Please send the الاسم to Mary.", "target": "en"}, "other_script"),
    ({"src": "全員訓練完成。", "out": "Complete 全員 training.", "target": "en"}, "residue"),                # 舊的優先
    ({"src": "今天開會。", "out": "今天開會。", "target": "en", "kept": "rejected"}, "kept:rejected"),
    ({"src": "今天開會。", "out": "We meet today.", "target": "en"}, ""),
    ({"src": "Hola", "out": "Mr. Yang and Dan flew from Los Angeles to Las Vegas.", "target": "en"}, ""),
])
def test_kept_reason_v2(seg, reason):
    assert ts.kept_reason_v2(seg) == reason


def test_v2_ignores_chinese_target():
    """翻中文：產品原本就判斷拉丁字母殘留，v2 不另外加。"""
    for out in ("價格 le prix des maisons est très élevé dans la ville", "請把 이름 寄給 Mary", "好的"):
        seg = {"src": "x y z", "out": out, "target": "zh"}
        assert ts.kept_reason_v2(seg) == ts.kept_reason(seg)


def test_v2_ignores_copied_english_source():
    """原文本來就是英文、照抄：不算 (舊算法也不算)。"""
    t = "The hotel offers an a la carte menu for all of its guests."
    assert ts.kept_reason_v2({"src": t, "out": t, "target": "en"}) == ""


# ---------- 整份：舊欄位不變、v2 欄位

OLD_KEYS = ("kept", "copied", "kept_ratio", "kept_list", "other_script")


def _mixed_dump():
    src, out = lines("fr"), lines("en")
    out[2] = "We will discuss the budget, mais il faut que le comité valide."     # residue_latin
    out[5] = "Please send 이름 to Mary by Thursday."                               # other_script
    out[7] = src[7]                                                              # same (舊)
    d = dump(src, out, "en")
    d["segments"][2]["src"] = "Nous allons discuter du budget, mais il faut que le comité valide."   # P171b：證據要對得上原文
    d["segments"][9].update(kept="rejected")                                     # kept (舊)
    return d


def test_score_v2_fields():
    r = ts.score(_mixed_dump())
    assert (r["kept"], r["kept_ratio"]) == (2, round(2 / 26, 4))
    assert [(i, w) for i, w, *_ in r["kept_list"]] == [(7, "same"), (9, "kept:rejected")]
    assert r["other_script"] == [5]
    assert (r["kept_v2"], r["kept_ratio_v2"]) == (4, round(4 / 26, 4))
    assert [(i, w) for i, w, *_ in r["kept_list_v2"]] == [(2, "residue_latin"), (5, "other_script"), (7, "same"), (9, "kept:rejected")]


def test_perfect_v2_equals_old():
    for src, target in (("ja", "en"), ("fr", "en"), ("es", "en"), ("ms", "en"), ("ko", "en"), ("en", "zh"), ("ko", "zh")):
        r = ts.score(dump(lines(src), lines(target), target))
        assert r["kept_v2"] == r["kept"] == 0 and r["kept_ratio_v2"] == r["kept_ratio"] == 0.0


def test_chinese_target_v2_equals_old():
    out = lines("zh")
    out[3] = "價格 le prix des maisons est très élevé dans la ville"
    out[4] = "請把 이름 寄給 Mary"
    r = ts.score(dump(lines("fr"), out, "zh"))
    assert r["kept_v2"] == r["kept"] and r["kept_ratio_v2"] == r["kept_ratio"]
    assert [x[:2] for x in r["kept_list_v2"]] == [x[:2] for x in r["kept_list"]]


def test_empty_has_v2_fields():
    r = ts.score({"segments": []})
    assert (r["kept_v2"], r["kept_ratio_v2"], r["kept_list_v2"]) == (0, None, [])


def test_old_fields_match_old_algorithm(monkeypatch):
    """舊欄位用舊算法算：把 v2 的判斷整個換成「全部算」，舊欄位也不能變。"""
    d = _mixed_dump()
    before = {k: ts.score(d)[k] for k in OLD_KEYS}
    monkeypatch.setattr(ts, "residue_latin", lambda t, src=None: {"lang": "fr", "hits": 9, "run": 9, "words": 9})
    after = ts.score(d)
    assert {k: after[k] for k in OLD_KEYS} == before
    assert after["kept_v2"] == 26


def test_json_has_v2_fields(tmp_path):
    write(tmp_path, _mixed_dump())
    assert ts.main([str(tmp_path), "--json", str(tmp_path / "o.json")]) == 0
    row = json.loads((tmp_path / "o.json").read_text(encoding="utf-8"))[0]
    assert row["kept_v2"] == 4 and row["kept_ratio_v2"] == round(4 / 26, 4)
    assert row["kept_list_v2"] == [[2, "residue_latin", 66, 62], [5, "other_script", len(lines("fr")[5]), 35],
                                   [7, "same", len(lines("fr")[7]), len(lines("fr")[7])], [9, "kept:rejected", len(lines("fr")[9]), len(lines("en")[9])]]
    assert row["kept_list"] == [[7, "same", len(lines("fr")[7]), len(lines("fr")[7])], [9, "kept:rejected", len(lines("fr")[9]), len(lines("en")[9])]]
    assert "mais il faut" not in (tmp_path / "o.json").read_text(encoding="utf-8")       # 不含段落內容


def test_markdown_new_column_last(tmp_path, capsys):
    write(tmp_path, _mixed_dump())
    write(tmp_path, {"segments": []}, "empty.live_tr.json")
    assert ts.main([str(tmp_path)]) == 0
    out = capsys.readouterr().out.splitlines()
    head = out[0].split("|")[1:-1]
    assert [h.strip() for h in head[:9]] == ["檔案", "目標", "段數 (翻過／全部)", "chrF", "事實保住率", "保留原文", "照抄 (原文已是目標語言)", "長度比",
                                             "延遲 p50／p90 (s)"]
    assert head[9].strip() == "保留原文 v2" and head[10].strip() == "數字漏網" and len(head) == 11     # P179：表格最後多一欄「數字漏網」，v2 仍在第 9 欄
    rows = {r.split("|")[1].strip(): r.split("|")[1:-1] for r in out[2:4]}
    assert rows["job1.live_tr.json"][5].strip() == "7.7% (2/26)" and rows["job1.live_tr.json"][9].strip() == "15.4% (4/26)"
    assert rows["empty.live_tr.json"][1].strip() == "空檔" and rows["empty.live_tr.json"][9].strip() == "n/a"


# ---------- --scan-v2

def test_scan_v2_lists_only_new_segments(tmp_path, capsys):
    write(tmp_path, _mixed_dump())
    write(tmp_path, dump(lines("ja"), lines("en"), "en"), "job2.live_tr.json")
    assert ts.main([str(tmp_path), "--scan-v2"]) == 0
    out = capsys.readouterr().out
    assert "段 2 residue_latin" in out and "段 5 other_script" in out
    assert "段 7" not in out and "段 9" not in out                     # 舊算法已經算的不列
    assert "fr 功能詞 2 個、最長連續 2 個" in out
    assert "mais il faut" not in out and "이름" not in out              # 預設不印內容
    assert "2 份檔、v2 新算進去 2 段：residue_latin 1、other_script 1" in out
    assert "| 檔案 |" not in out                                       # 只印掃描結果


def test_scan_v2_show_text_window(tmp_path, capsys):
    d = _mixed_dump()
    d["segments"][2]["out"] = "A" * 80 + " et le prix des maisons " + "B" * 80
    d["segments"][2]["src"] = "Et le prix des maisons a augmenté."
    write(tmp_path, d)
    assert ts.main([str(tmp_path), "--scan-v2", "--show-text"]) == 0
    out = capsys.readouterr().out
    assert "이름" in out and "le prix des" in out
    line = next(x for x in out.splitlines() if "le prix des" in x)
    assert "A" * 31 not in line and "B" * 31 not in line                # 前後 30 字以內


def test_scan_v2_nothing_new(tmp_path, capsys):
    write(tmp_path, dump(lines("ja"), lines("en"), "en"))
    assert ts.main([str(tmp_path), "--scan-v2"]) == 0
    assert "1 份檔、v2 新算進去 0 段" in capsys.readouterr().out


def test_scan_v2_bad_file_exit_1(tmp_path, capsys):
    write(tmp_path, _mixed_dump())
    (tmp_path / "bad.live_tr.json").write_text("{", encoding="utf-8")
    assert ts.main([str(tmp_path), "--scan-v2"]) == 1
    cap = capsys.readouterr()
    assert "bad.live_tr.json" in cap.err and "1 份檔" in cap.out
