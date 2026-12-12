"""P174b：ab_table 照 PC 的實際行格式——量法照 lang=xx、略過行數、FLEURS JSON、refine 的 cont。環境變數：PI5_* 清掉。名稱和數字都是假的。"""
import json
import os

import pytest

import ab_table as ab


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for k in list(os.environ):
        if k.startswith("PI5_"):
            monkeypatch.delenv(k)


def row(name, pert, arm, lang, cer, wer, chunk=5.5):
    return (f"PS {name} {pert} {arm} RESLICE chunk={chunk} pad=0ms split=預設 片數 31 (>7s 0) lang={lang} S0 "
            f"cer_num {cer} wer {wer} 辨識 111 s")


NOISE = ["[pslice2 12:00:01] start meeting_10min orig A", "ffmpeg: Error opening input file x.wav: No such file", "PSLICE2 DONE",
         "PS ja_short orig A RESLICE STOP busy", "PS fleurs_es vol097 B RESLICE STOP busy", "", "   "]


def write(tmp_path, name, lines):
    p = tmp_path / name
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return str(p)


def test_real_format_row_parsed():
    r = ab.parse_line(row("fleurs_es", "vol097", "C", "es", 0.0504, 0.0719, 8.0))
    assert (r["name"], r["pert"], r["arm"], r["lang"], r["cer_num"], r["wer"]) == ("fleurs_es", "vol097", "C", "es", 0.0504, 0.0719)


def test_classify():
    assert ab.classify_line(row("ja_short", "orig", "A", "ja", 0.08, 0.07)) == "ps"
    assert ab.classify_line("PS ja_short orig A RESLICE STOP busy") == "stop"
    for t in NOISE[:3]:
        assert ab.classify_line(t) == "other"
    assert ab.classify_line("") == ab.classify_line("  ") == "blank"


def test_lang_zh_name_without_zh_uses_cer_num(tmp_path, capsys):
    """名稱 meeting_10min 沒有 zh，但 lang=zh → cer_num (cer_num 差 -3.00，wer 差 +9.00，看哪一欄就知道)。"""
    rows = []
    for p, a, b in (("orig", 0.05, 0.08), ("vol097", 0.04, 0.07), ("dly1", 0.06, 0.09)):
        rows += [row("meeting_10min", p, "A", "zh", a, 0.40), row("meeting_10min", p, "B", "zh", b, 0.31)]
    assert ab.main([write(tmp_path, "x.out", rows), "--pairs", "A:B"]) == 0
    out = capsys.readouterr().out
    assert "| cer_num |" in out and "-3.00" in out and "+9.00" not in out


def test_lang_non_cjk_uses_wer_even_if_name_has_zh(tmp_path, capsys):
    rows = [row("zh_like_es", p, arm, "es", 0.5, w) for p, (a, b) in (("orig", (0.10, 0.12)), ("p1", (0.11, 0.15))) for arm, w in (("A", a), ("B", b))]
    ab.main([write(tmp_path, "x.out", rows), "--pairs", "A:B"])
    assert "| wer |" in capsys.readouterr().out


@pytest.mark.parametrize("lang,want", [("zh", "cer_num"), ("ja", "cer_num"), ("ko", "cer_num"), ("yue", "cer_num"), ("cmn", "cer_num"),
                                       ("zh-TW", "cer_num"), ("zh_cn", "cer_num"), ("es", "wer"), ("fr", "wer"), ("en", "wer"), ("ar", "wer")])
def test_metric_for_lang(lang, want):
    assert ab.metric_for("whatever", "auto", lang) == want


def test_no_lang_falls_back_to_name():
    assert ab.metric_for("ko_short", "auto", None) == "cer_num" and ab.metric_for("es_short", "auto", None) == "wer"
    assert ab.metric_for("ko_short", "wer", "ko") == "wer"            # 明講的優先


def test_no_lang_in_lines_uses_name(tmp_path, capsys):
    rows = [f"PS ko_short {p} {arm} RESLICE x cer_num {c} wer 0.9" for p, a, b in (("orig", 0.1, 0.2), ("p1", 0.1, 0.3)) for arm, c in (("A", a), ("B", b))]
    ab.main([write(tmp_path, "x.out", rows), "--pairs", "A:B"])
    assert "| cer_num |" in capsys.readouterr().out


def test_inconsistent_lang_warns_and_uses_majority(tmp_path, capsys):
    rows = [row("m1", "orig", "A", "zh", 0.1, 0.9), row("m1", "orig", "B", "zh", 0.2, 0.9), row("m1", "p1", "A", "zh", 0.1, 0.9),
            row("m1", "p1", "B", "zh", 0.2, 0.9), row("m1", "p2", "A", "en", 0.1, 0.9), row("m1", "p2", "B", "zh", 0.2, 0.9)]
    ab.main([write(tmp_path, "x.out", rows), "--pairs", "A:B"])
    cap = capsys.readouterr()
    assert "不一致" in cap.err and "用多數的 zh" in cap.err and "| cer_num |" in cap.out


def test_skipped_line_counts_on_stderr(tmp_path, capsys):
    rows = [row("ja_short", "orig", "A", "ja", 0.08, 0.0769), row("ja_short", "orig", "B", "ja", 0.08, 0.1154)] + NOISE
    assert ab.main([write(tmp_path, "x.out", rows), "--pairs", "A:B"]) == 0
    err = capsys.readouterr().err
    assert "被打斷 (RESLICE STOP) 2 行" in err and "其他不是 PS 結果的行 3 行" in err and "PS 結果 2 行" in err


def test_no_skip_message_when_clean(tmp_path, capsys):
    ab.main([write(tmp_path, "x.out", [row("a", "orig", "A", "es", 0.1, 0.1), row("a", "orig", "B", "es", 0.1, 0.2)]), "--pairs", "A:B"])
    assert "略過" not in capsys.readouterr().err


def test_perturbations_not_hardcoded(tmp_path, capsys):
    rows = []
    for p in ("orig", "vol097", "vol101", "dly1", "dly3"):
        rows += [row("fleurs_es", p, "A", "es", 0.05, 0.10), row("fleurs_es", p, "C", "es", 0.05, 0.12)]
    ab.main([write(tmp_path, "x.out", rows), "--pairs", "A:C"])
    out = capsys.readouterr().out
    for p in ("orig", "vol097", "vol101", "dly1", "dly3"):
        assert f"{p}:-2.00" in out


# ---------------------------------------------------------------- FLEURS JSON
def put_json(tmp_path, rel, d):
    p = tmp_path / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(d), encoding="utf-8")
    return str(p)


def test_json_runs_merge_with_out(tmp_path, capsys):
    out = write(tmp_path, "x.out", [row("fleurs_es", "vol097", "A", "es", 0.05, 0.10), row("fleurs_es", "vol097", "C", "es", 0.05, 0.12)])
    ja = put_json(tmp_path, "fslice1211/fleurs_es_A_chunk55.json", {"cer_num": 0.04, "wer": 0.09})
    jc = put_json(tmp_path, "fslice1211/fleurs_es_C_chunk80.json", {"cer_num": 0.05, "wer": 0.13, "lang": "es"})
    assert ab.main([out, "--json-runs", ja, jc, "--pairs", "A:C"]) == 0
    text = capsys.readouterr().out
    assert "| 2 |" in text and "orig:-4.00" in text and "vol097:-2.00" in text and "-3.00" in text


def test_json_only(tmp_path, capsys):
    ja = put_json(tmp_path, "fleurs_es_A_chunk55.json", {"cer_num": 0.04, "wer": 0.09})
    jb = put_json(tmp_path, "fleurs_es_B_chunk55.json", {"cer_num": 0.05, "wer": 0.11})
    assert ab.main(["--json-runs", ja, jb, "--pairs", "A:B"]) == 0
    assert "fleurs_es" in capsys.readouterr().out


def test_json_name_arm_override_and_pert(tmp_path, capsys):
    j1 = put_json(tmp_path, "r1.json", {"wer": 0.1})
    out = write(tmp_path, "x.out", [row("fx", "dly1", "B", "es", 0.1, 0.2)])
    assert ab.main([out, "--json-runs", j1, "--json-name", "fx", "--json-arm", "A", "--json-pert", "dly1", "--pairs", "A:B"]) == 0
    assert "dly1:-10.00" in capsys.readouterr().out


def test_json_bad_name_and_bad_content(tmp_path, capsys):
    bad = put_json(tmp_path, "weird.json", {"wer": 0.1})
    assert ab.main(["--json-runs", bad]) == 1 and "--json-name" in capsys.readouterr().err
    empty = put_json(tmp_path, "x_A_chunk55.json", {"foo": 1})
    assert ab.main(["--json-runs", empty]) == 1
    broken = tmp_path / "y_A_chunk55.json"
    broken.write_text("{nope", encoding="utf-8")
    assert ab.main(["--json-runs", str(broken)]) == 1


def test_json_duplicate_last_wins_with_message(tmp_path, capsys):
    out = write(tmp_path, "x.out", [row("fleurs_es", "orig", "A", "es", 0.05, 0.50), row("fleurs_es", "orig", "B", "es", 0.05, 0.60)])
    ja = put_json(tmp_path, "fleurs_es_A_chunk55.json", {"wer": 0.30})
    ab.main([out, "--json-runs", ja, "--pairs", "A:B"])
    cap = capsys.readouterr()
    assert "重複 1 筆" in cap.err and "JSON 優先" in cap.err and "-30.00" in cap.out


# ---------------------------------------------------------------- refine 的 cont：不影響 cp_cer
def test_cont_does_not_change_cp_cer():
    pytest.importorskip("cn2an")
    import scoring
    ref = [["A", "今天開會，討論三十台機器。"], ["B", "請在十月十一日前完成。"]]
    base = [{"start": 0.0, "end": 2.0, "text": "今天開會", "speaker": 0, "cont": False},
            {"start": 2.1, "end": 4.0, "text": "討論30台機器。", "speaker": 0, "cont": True},
            {"start": 5.0, "end": 7.0, "text": "請在10月11日前完成。", "speaker": 1, "cont": False}]
    flipped = [dict(s, cont=not s["cont"]) for s in base]
    nocont = [{k: v for k, v in s.items() if k != "cont"} for s in base]
    assert scoring.cp_cer(ref, base) == scoring.cp_cer(ref, flipped) == scoring.cp_cer(ref, nocont) == 0


def test_cont_english_no_space_difference():
    pytest.importorskip("cn2an")
    import scoring
    ref = [["A", "We have thirty seats left."]]
    a = [{"speaker": 0, "text": "We have thirty", "cont": False}, {"speaker": 0, "text": "seats left.", "cont": True}]
    b = [{"speaker": 0, "text": "We have thirty", "cont": False}, {"speaker": 0, "text": "seats left.", "cont": False}]
    assert scoring.cp_cer(ref, a) == scoring.cp_cer(ref, b)


def test_refine_result_real_shape(tmp_path, capsys):
    pytest.importorskip("cn2an")
    pytest.importorskip("rapidfuzz")
    fx = {"lang": "zh", "lines": [["A", "今天開會。"], ["B", "明天出貨。"]]}
    (tmp_path / "fx.json").write_text(json.dumps(fx, ensure_ascii=False), encoding="utf-8")
    res = {"result": {"speakers": 2, "sentences": [{"start": 0.0, "end": 1.0, "text": "今天開會。", "speaker": 0, "cont": False},
                                                  {"start": 1.5, "end": 2.5, "text": "明天出貨。", "speaker": 1, "cont": False}]}}
    (tmp_path / "refine_a.json").write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")
    assert ab.main(["--refine", str(tmp_path / "refine_a.json"), "--fixture", str(tmp_path / "fx.json")]) == 0
    assert "| refine_a.json | 0.00% | 0.00% | 2 | 2 |" in capsys.readouterr().out
