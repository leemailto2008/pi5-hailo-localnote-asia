"""P174d：ab_table 的「左邊較好」欄附上較差、平手的場數 (「只採用變好且不變差」要看有沒有變差的場)。PI5_* 清掉。"""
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


def test_pair_stats_counts_worse_and_tie():
    s = ab.pair_stats([-1.0, -0.5, 0.0, 0.3, -2.0])
    assert (s["better"], s["worse"], s["tie"], s["n"]) == (3, 1, 1, 5)
    assert ab.pair_stats([])["worse"] == 0 and ab.pair_stats([])["tie"] == 0


def test_table_cell_shows_worse_and_tie(tmp_path, capsys):
    # A−B 每場：orig -2、p1 +1、p2 0 (同值)、p3 -1 → 較好 2、較差 1、平手 1
    vals = {"orig": (0.10, 0.12), "p1": (0.11, 0.10), "p2": (0.10, 0.10), "p3": (0.09, 0.10)}
    rows = [row("ms_short", p, arm, "ms", 0.05, v) for p, (a, b) in vals.items() for arm, v in (("A", a), ("B", b))]
    assert ab.main([write(tmp_path, "x.out", rows), "--pairs", "A:B"]) == 0
    line = [l for l in capsys.readouterr().out.splitlines() if l.startswith("| ms_short")][0]
    cells = [c.strip() for c in line.split("|")[1:-1]]
    assert cells[7] == "2/4 (差 1、平 1)"
    assert "orig:-2.00" in cells[8] and "p1:+1.00" in cells[8] and "p2:+0.00" in cells[8]     # 每場仍在第 9 欄 (P174c 測試靠欄位位置)


def test_all_better_still_reads_naturally(tmp_path, capsys):
    rows = [row("es_short", p, arm, "es", 0.05, v) for p, a, b in (("orig", 0.10, 0.12), ("p1", 0.10, 0.13)) for arm, v in (("A", a), ("B", b))]
    ab.main([write(tmp_path, "x.out", rows), "--pairs", "A:B"])
    line = [l for l in capsys.readouterr().out.splitlines() if l.startswith("| es_short")][0]
    assert "| 2/2 (差 0、平 0) |" in line
