"""P174：tools/e2e/ab_table.py——A/B 切法的成對比較表 (PS 行) 和 refine 結果的 cer_num／cpCER。
範例行的格式是 PC 描述的 `PS <名稱> <擾動> <A|B|C> RESLICE … cer_num X wer Y`，解析要寬鬆。環境變數：PI5_* 清掉。"""
import json
import math
import os
import statistics

import pytest

import ab_table as ab


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for k in list(os.environ):
        if k.startswith("PI5_"):
            monkeypatch.delenv(k)


A = [0.10, 0.12, 0.11, 0.13, 0.14]
B = [0.12, 0.15, 0.11, 0.16, 0.20]
PERT = ["orig", "p1", "p2", "p3", "p4"]


def lines(name, arm, vals, key="wer", other=0.5):
    return [f"PS {name} {p} {arm} RESLICE 3-7 n=40 cer_num {other if key == 'wer' else v} wer {v if key == 'wer' else other}"
            for p, v in zip(PERT, vals)]


def put(tmp_path, name, rows):
    p = tmp_path / name
    p.write_text("\n".join(rows) + "\n", encoding="utf-8")
    return str(p)


def test_parse_basic_and_loose():
    r = ab.parse_line("PS es_short orig A RESLICE 3-7 cer_num 0.0512 wer 0.1034")
    assert r == {"name": "es_short", "pert": "orig", "arm": "A", "cer_num": 0.0512, "wer": 0.1034, "lang": None}     # P174b：多了 lang 欄
    r = ab.parse_line("   PS   es_short    p1   B   RESLICE   4-9.5   extra  fields  here cer_num   0.05   wer   0.1  tail")
    assert (r["name"], r["pert"], r["arm"], r["cer_num"], r["wer"]) == ("es_short", "p1", "B", 0.05, 0.1)
    r = ab.parse_line("12:00:01 PS ko_short p2 C RESLICE x cer_num=3.5% wer=7.25%")
    assert r["cer_num"] == pytest.approx(0.035) and r["wer"] == pytest.approx(0.0725)
    assert ab.parse_line("PS x y A RESLICE wer 0.2")["cer_num"] is None
    assert ab.parse_line("PS x y A RESLICE wer_num 0.2 cer_num 0.1")["wer"] is None


@pytest.mark.parametrize("bad", ["", "hello", "PS", "PS only two", "# PS a b A", "PS a b A RESLICE nothing here"], ids=range(6))
def test_parse_skips(bad):
    assert ab.parse_line(bad) is None


def test_pair_stats_hand_values(tmp_path, capsys):
    f = put(tmp_path, "x.out", lines("es_short", "A", A) + lines("es_short", "B", B))
    assert ab.main([f, "--pairs", "A:B"]) == 0
    out = capsys.readouterr().out
    d = [a - b for a, b in zip(A, B)]
    mean, sd = statistics.mean(d), statistics.stdev(d)
    t = mean / (sd / math.sqrt(len(d)))
    assert t == pytest.approx(-2.888, abs=0.01)
    assert f"{mean * 100:+.2f}" in out and f"{sd * 100:.2f}" in out and f"{t:+.2f}" in out
    assert "4/5" in out and "es_short" in out and "wer" in out
    for p, x in zip(PERT, d):
        assert f"{p}:{x * 100:+.2f}" in out


def test_stats_function():
    s = ab.pair_stats([-0.02, -0.03, 0.0, -0.03, -0.06])
    assert s["n"] == 5 and s["mean"] == pytest.approx(-0.028) and s["sd"] == pytest.approx(0.0216795, rel=1e-4)
    assert s["t"] == pytest.approx(-2.8882, abs=1e-3) and s["better"] == 4
    assert ab.pair_stats([0.1])["t"] is None and ab.pair_stats([0.1])["sd"] is None
    assert ab.pair_stats([0.1, 0.1, 0.1])["t"] is None            # 標準差 0
    assert ab.pair_stats([])["n"] == 0


def test_na_when_one_run(tmp_path, capsys):
    f = put(tmp_path, "x.out", ["PS ja_short orig A RESLICE x cer_num 0.1 wer 0.2", "PS ja_short orig B RESLICE x cer_num 0.2 wer 0.3"])
    assert ab.main([f, "--pairs", "A:B"]) == 0
    out = capsys.readouterr().out
    assert "n/a" in out and "1/1" in out


def test_na_sd_zero(tmp_path, capsys):
    rows = lines("zz", "A", [0.1] * 3) + lines("zz", "B", [0.2] * 3)
    assert ab.main([put(tmp_path, "x.out", rows), "--pairs", "A:B"]) == 0
    assert "n/a" in capsys.readouterr().out


def test_metric_auto_cjk_uses_cer_num(tmp_path, capsys):
    rows = [f"PS ko_short {p} {arm} RESLICE x cer_num {c} wer {w}" for p, a, b in zip(PERT, A, B) for arm, c, w in (("A", a, 0.9), ("B", b, 0.9))]
    ab.main([put(tmp_path, "x.out", rows), "--pairs", "A:B"])
    out = capsys.readouterr().out
    assert "cer_num" in out and "-2.80" in out
    ab.main([put(tmp_path, "y.out", rows), "--pairs", "A:B", "--metric", "wer"])
    out = capsys.readouterr().out
    assert "-2.80" not in out and "| wer |" in out and "-2.80" not in out.split("| wer |")[1]     # --metric wer：欄位值是 wer (0.9 全相同)


def test_several_files_and_default_pairs(tmp_path, capsys):
    f1 = put(tmp_path, "a.out", lines("es_short", "A", A) + lines("es_short", "B", B))
    f2 = put(tmp_path, "b.out", lines("es_short", "C", [0.15, 0.2, 0.12, 0.2, 0.22]) + lines("fr_short", "A", A) + lines("fr_short", "B", B))
    assert ab.main([f1, f2]) == 0                            # 預設 A:B、C:B
    out = capsys.readouterr().out
    assert out.count("es_short") >= 2 and "fr_short" in out
    assert "A−B" in out and "C−B" in out


def test_missing_arm_is_skipped_not_crash(tmp_path, capsys):
    f = put(tmp_path, "x.out", lines("es_short", "A", A))
    assert ab.main([f, "--pairs", "A:B"]) == 0
    assert "沒有" in capsys.readouterr().out


def test_unreadable_and_no_ps_lines(tmp_path, capsys):
    assert ab.main([str(tmp_path / "nope.out")]) == 1
    f = put(tmp_path, "x.out", ["nothing", "here"])
    assert ab.main([f]) == 1


def test_duplicate_runs_last_wins(tmp_path, capsys):
    rows = lines("es_short", "A", A) + lines("es_short", "B", B) + lines("es_short", "B", [0.12, 0.15, 0.11, 0.16, 0.30])
    ab.main([put(tmp_path, "x.out", rows), "--pairs", "A:B"])
    cap = capsys.readouterr()
    assert "重複 5" in cap.err or "重複 5" in cap.out


def test_percent_values_not_rescaled(tmp_path, capsys):
    rows = [f"PS es_short {p} {arm} RESLICE x cer_num 1 wer {v}" for p, a, b in zip(PERT, A, B) for arm, v in (("A", a * 100), ("B", b * 100))]
    ab.main([put(tmp_path, "x.out", rows), "--pairs", "A:B", "--unit", "pct"])      # P174c：不再靠值猜，輸入是百分比要明講 --unit pct
    assert "-2.80" in capsys.readouterr().out


def test_self_test(capsys):
    assert ab.main(["--self-test"]) == 0
    assert "OK" in capsys.readouterr().out


# ---------------------------------------------------------------- refine json：cer_num 和 cpCER
def write_fixture(tmp_path):
    fx = {"lang": "zh", "lines": [["A", "今天開會討論三十台機器。"], ["B", "請在十月十一日前完成。"], ["A", "沒有問題。"]]}
    p = tmp_path / "fx.json"
    p.write_text(json.dumps(fx, ensure_ascii=False), encoding="utf-8")
    return str(p)


def test_refine_cer_num_and_cpcer(tmp_path, capsys):
    pytest.importorskip("cn2an")
    pytest.importorskip("rapidfuzz")
    sents = [{"speaker": 0, "text": "今天開會討論30台機器。"}, {"speaker": 1, "text": "請在10月11日前完成。"}, {"speaker": 0, "text": "沒有問題。"}]
    good = tmp_path / "refine_good.json"
    good.write_text(json.dumps({"sentences": sents}, ensure_ascii=False), encoding="utf-8")
    swapped = [{"speaker": 1 - s["speaker"], "text": s["text"]} for s in sents]
    sw = tmp_path / "refine_swapped.json"
    sw.write_text(json.dumps({"result": {"sentences": swapped}}, ensure_ascii=False), encoding="utf-8")
    wrong = [dict(sents[0]), dict(sents[1], speaker=0), dict(sents[2])]
    wr = tmp_path / "refine_wrong.json"
    wr.write_text(json.dumps({"sentences": wrong}, ensure_ascii=False), encoding="utf-8")
    assert ab.main(["--refine", str(good), str(sw), str(wr), "--fixture", write_fixture(tmp_path)]) == 0
    out = capsys.readouterr().out
    rows = {l.split("|")[1].strip(): [c.strip() for c in l.split("|")[2:-1]] for l in out.splitlines() if l.startswith("| refine_")}
    assert rows["refine_good.json"][:2] == ["0.00%", "0.00%"] and rows["refine_swapped.json"][:2] == ["0.00%", "0.00%"]
    assert rows["refine_wrong.json"][0] == "0.00%" and rows["refine_wrong.json"][1] != "0.00%"


def test_refine_needs_fixture_and_bad_file(tmp_path, capsys):
    f = tmp_path / "r.json"
    f.write_text("{}", encoding="utf-8")
    with pytest.raises(SystemExit) as e:
        ab.main(["--refine", str(f)])
    assert e.value.code == 2
    bad = tmp_path / "bad.json"
    bad.write_text("{nope", encoding="utf-8")
    assert ab.main(["--refine", str(bad), "--fixture", write_fixture(tmp_path)]) == 1
