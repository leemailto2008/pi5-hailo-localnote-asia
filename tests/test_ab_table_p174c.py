"""P174c：ab_table 單位一律當比例 (差乘 100 印百分點兩位小數；wer >1 不影響其他測資)、FLEURS JSON 檔名 chunk<數字> 後面可接 _任何字。PI5_* 清掉。"""
import json
import os

import pytest

import ab_table as ab


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for k in list(os.environ):
        if k.startswith("PI5_"):
            monkeypatch.delenv(k)


def row(name, pert, arm, lang, cer, wer):
    return f"PS {name} {pert} {arm} RESLICE chunk=8.0 pad=0ms split=0 片數 70 (>7s 35) lang={lang} S0 cer_num {cer} wer {wer} 辨識 313 s"


def write(tmp_path, name, lines):
    p = tmp_path / name
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return str(p)


def test_wer_over_one_elsewhere_does_not_change_units(tmp_path, capsys):
    rows = []
    for p, a, c in (("orig", 0.1004, 0.1176), ("p1", 0.1104, 0.1276), ("p2", 0.1204, 0.1376)):
        rows += [row("es_short", p, "A", "es", 0.05, a), row("es_short", p, "C", "es", 0.05, c)]
    rows += [row("noisy", "orig", "A", "en", 0.9, 1.05), row("noisy", "orig", "C", "en", 0.9, 1.20)]       # wer 1.05：插入很多
    assert ab.main([write(tmp_path, "x.out", rows), "--pairs", "A:C"]) == 0
    out = capsys.readouterr().out
    es = [l for l in out.splitlines() if l.startswith("| es_short")][0]
    assert "-1.72" in es and "0.00" in es.split("|")[6] and "orig:-1.72" in es
    assert "-0.02" not in es
    nz = [l for l in out.splitlines() if l.startswith("| noisy")][0]
    assert "-15.00" in nz and "百分點" in out.splitlines()[0]


def test_two_decimals_everywhere(tmp_path, capsys):
    rows = [row("es_short", p, arm, "es", 0.05, v) for p, a, b in (("orig", 0.1, 0.12), ("p1", 0.1, 0.1302)) for arm, v in (("A", a), ("B", b))]
    ab.main([write(tmp_path, "x.out", rows), "--pairs", "A:B"])
    line = [l for l in capsys.readouterr().out.splitlines() if l.startswith("| es_short")][0]
    cells = [c.strip() for c in line.split("|")[1:-1]]
    assert cells[4] == "-2.51" and cells[5] == "0.72" and "orig:-2.00" in cells[8] and "p1:-3.02" in cells[8]


def test_unit_pct_still_works(tmp_path, capsys):
    rows = [row("es_short", p, arm, "es", 5.0, v) for p, a, b in (("orig", 10.0, 12.0), ("p1", 11.0, 14.0)) for arm, v in (("A", a), ("B", b))]
    ab.main([write(tmp_path, "x.out", rows), "--pairs", "A:B", "--unit", "pct"])
    assert "orig:-2.00" in capsys.readouterr().out


def test_percent_sign_values_are_fractions(tmp_path, capsys):
    rows = [f"PS es_short {p} {arm} RESLICE lang=es S0 cer_num 1% wer {v}" for p, a, b in (("orig", "10%", "12%"), ("p1", "11%", "14%")) for arm, v in (("A", a), ("B", b))]
    ab.main([write(tmp_path, "x.out", rows), "--pairs", "A:B"])
    assert "orig:-2.00" in capsys.readouterr().out


# ---------------------------------------------------------------- FLEURS 檔名
def put_json(tmp_path, rel, d):
    p = tmp_path / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(d), encoding="utf-8")
    return str(p)


def test_fleurs_names_with_suffix(tmp_path, capsys):
    b = put_json(tmp_path, "fslice/fleurs_fr_B_chunk8_split.json", {"cer_num": 0.10, "wer": 0.1789})
    c = put_json(tmp_path, "fslice/fleurs_fr_C_chunk8_nosplit.json", {"cer_num": 0.09, "wer": 0.1435})
    assert ab.main(["--json-runs", b, c, "--pairs", "C:B"]) == 0
    out = capsys.readouterr().out
    assert "| fleurs_fr | C−B |" in out and "-3.54" in out


@pytest.mark.parametrize("fn,name,arm", [("fleurs_es_A_chunk55.json", "fleurs_es", "A"), ("fleurs_fr_B_chunk8_split.json", "fleurs_fr", "B"),
                                         ("fleurs_ko_C_chunk8_a_b_c.json", "fleurs_ko", "C"), ("x_A_chunk5.5.json", "x", "A"),
                                         ("fleurs_zh_tw_A_chunk3_7.json", "fleurs_zh_tw", "A")], ids=range(5))
def test_json_name_regex(fn, name, arm):
    m = ab._JSON_NAME_RE.match(os.path.splitext(fn)[0])
    assert m and (m.group("name"), m.group("arm")) == (name, arm)


@pytest.mark.parametrize("fn", ["fleurs_fr_B.json", "fleurs_fr_chunk8.json", "chunk8_B.json", "fleurs_fr_B_chunkx.json"], ids=range(4))
def test_json_name_regex_rejects(fn):
    assert ab._JSON_NAME_RE.match(os.path.splitext(fn)[0]) is None


def test_unmatched_filename_is_error_with_name_not_silent(tmp_path, capsys):
    bad = put_json(tmp_path, "fleurs_fr_B.json", {"wer": 0.1})
    good = put_json(tmp_path, "fleurs_fr_A_chunk8_x.json", {"wer": 0.2})
    assert ab.main(["--json-runs", bad, good, "--pairs", "A:B"]) == 1
    cap = capsys.readouterr()
    assert "fleurs_fr_B.json" in cap.err and "--json-name" in cap.err


def test_suffix_only_duplicates_name_both_files(tmp_path, capsys):
    j1 = put_json(tmp_path, "fleurs_fr_B_chunk8_split.json", {"wer": 0.30})
    j2 = put_json(tmp_path, "fleurs_fr_B_chunk8_x.json", {"wer": 0.40})
    a = put_json(tmp_path, "fleurs_fr_A_chunk8.json", {"wer": 0.20})
    assert ab.main(["--json-runs", j1, j2, a, "--pairs", "A:B"]) == 0
    cap = capsys.readouterr()
    assert "fleurs_fr_B_chunk8_x.json" in cap.err and "fleurs_fr_B_chunk8_split.json" in cap.err and "-20.00" in cap.out


def test_json_overrides_out_names_file(tmp_path, capsys):
    out = write(tmp_path, "x.out", [row("fleurs_fr", "orig", "B", "fr", 0.1, 0.5)])
    j = put_json(tmp_path, "fleurs_fr_B_chunk8_split.json", {"wer": 0.3})
    a = put_json(tmp_path, "fleurs_fr_A_chunk8.json", {"wer": 0.2})
    ab.main([out, "--json-runs", j, a, "--pairs", "A:B"])
    err = capsys.readouterr().err
    assert "x.out" in err and "fleurs_fr_B_chunk8_split.json" in err
