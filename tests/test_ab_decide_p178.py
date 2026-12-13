"""P178：ab_decide 判定表 (採用／維持／判不了)。合成 PS 行；PI5_* 清掉。"""
import os

import pytest

import ab_decide as ad


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for k in list(os.environ):
        if k.startswith("PI5_"):
            monkeypatch.delenv(k)


def row(name, pert, arm, lang, cer, wer):
    return f"PS {name} {pert} {arm} RESLICE chunk=8.0 pad=0ms split=0 lang={lang} S0 cer_num {cer} wer {wer} 辨識 3 s"


def mk(name, lang, diffs, sec=None, base=0.10, base_sec=0.20):
    """每個擾動一對 (A 候選、B 現行)：主量法 A−B＝diffs[i] (百分點)、輔量法差 sec[i] (None＝缺值)。"""
    prim, other = ("cer_num", "wer") if lang in ("zh", "ja", "ko", "yue") else ("wer", "cer_num")
    sec = sec if sec is not None else [d for d in diffs]
    out = []
    for i, (d, s) in enumerate(zip(diffs, sec)):
        pert = f"p{i}"
        for arm, dd, ss in (("A", d / 100, None if s is None else s / 100), ("B", 0.0, 0.0)):
            vals = {prim: base + dd, other: (base_sec + ss) if ss is not None else None}
            cer = vals["cer_num"] if vals["cer_num"] is not None else "x"
            wer = vals["wer"] if vals["wer"] is not None else "x"
            line = row(name, pert, arm, lang, repr(cer), repr(wer))
            if vals["cer_num"] is None:
                line = line.replace("cer_num x ", "")
            if vals["wer"] is None:
                line = line.replace(" wer x", "")
            out.append(line)
    return out


def go(tmp_path, capsys, lines, *args):
    p = tmp_path / "x.out"
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    rc = ad.main([str(p), "--pairs", "A:B", *args])
    o = capsys.readouterr()
    return rc, o.out, o.err


def rowof(out, name):
    return [l for l in out.splitlines() if l.startswith(f"| {name} ")][0]


def cells(line):
    return [c.strip() for c in line.split("|")[1:-1]]


def test_a_adopt(tmp_path, capsys):
    rc, out, _ = go(tmp_path, capsys, mk("es_short", "es", [-1.0, -2.0, -1.5, -0.5, -3.0]))
    c = cells(rowof(out, "es_short"))
    assert rc == 0 and c[7] == "採用" and c[3] == "5" and c[5] == "5/0/0" and c[4] == "-1.60"


def test_b_one_worse_cannot_decide(tmp_path, capsys):
    rc, out, _ = go(tmp_path, capsys, mk("es_short", "es", [-1.0, -2.0, -1.5, -0.5, 0.43]))
    c = cells(rowof(out, "es_short"))
    assert c[7] == "判不了" and "主量法 1 場變差" in c[8] and c[5] == "4/1/0" and float(c[4]) < 0


def test_c_pinyin_language_wer_worse_cer_better_is_keep(tmp_path, capsys):
    # 拼音語系 (vi)：wer 是主量法，平均 +0.08；輔量法 cer_num 5/5 較好
    lines = mk("vi_talk", "vi", [0.08] * 5, sec=[-1.0] * 5)
    rc, out, _ = go(tmp_path, capsys, lines)
    c = cells(rowof(out, "vi_talk"))
    assert c[2] == "wer" and c[7] == "維持" and "+0.08" in c[8]


def test_d_group_opposite_member(tmp_path, capsys):
    lines = mk("usb_yue_short", "yue", [-2.0, -2.0, -2.0, -2.0, -2.0, -2.0, -2.0]) + mk("usb_yue_talk", "yue", [0.3, 0.3, 0.3, 0.3, 0.3])
    rc, out, _ = go(tmp_path, capsys, lines, "--group", "usb_yue=usb_yue_short,usb_yue_talk")
    c = cells(rowof(out, "usb_yue"))
    assert c[3] == "12" and float(c[4]) < 0 and c[7] == "判不了"
    assert "usb_yue_talk 主量法平均 +0.30" in c[8] and "usb_yue_short" not in c[8]
    # 較好場數超過一半
    assert c[5] == "7/5/0"


def test_e_too_few_fields(tmp_path, capsys):
    rc, out, _ = go(tmp_path, capsys, mk("es_short", "es", [-1.0, -2.0, -1.5]))
    c = cells(rowof(out, "es_short"))
    assert c[7] == "判不了" and "場數不足 5 (es_short 3 場)" in c[8]


def test_overlap_keep_wins(tmp_path, capsys):
    rc, out, _ = go(tmp_path, capsys, mk("es_short", "es", [-1.0, -2.0, 0.0, 0.0, 0.0]))
    c = cells(rowof(out, "es_short"))
    assert c[5] == "2/0/3" and float(c[4]) < 0 and c[7] == "維持" and "沒有超過一半" in c[8]


def test_exactly_half_better_is_keep(tmp_path, capsys):
    rc, out, _ = go(tmp_path, capsys, mk("es_short", "es", [-5.0, -5.0, 0.01, 0.01]))
    assert cells(rowof(out, "es_short"))[7] == "維持"


def test_tie_tolerance(tmp_path, capsys):
    rc, out, _ = go(tmp_path, capsys, mk("es_short", "es", [-1.0, -1.0, -1.0, -1.0, -1.0, 1e-12]))
    assert cells(rowof(out, "es_short"))[5] == "5/0/1"


def test_group_prints_each_member_pairs(tmp_path, capsys):
    lines = mk("usb_yue_short", "yue", [-1.0, -2.0]) + mk("usb_yue_talk", "yue", [-3.0])
    rc, out, _ = go(tmp_path, capsys, lines, "--group", "usb_yue=usb_yue_short,usb_yue_talk")
    assert "- usb_yue A−B / usb_yue_short (2 場)：主 cer_num p0:-1.00 p1:-2.00" in out
    assert "- usb_yue A−B / usb_yue_talk (1 場)：主 cer_num p0:-3.00" in out
    assert "輔 wer p0:-1.00" in out


def test_secondary_opposite_direction(tmp_path, capsys):
    rc, out, _ = go(tmp_path, capsys, mk("es_short", "es", [-1.0] * 5, sec=[0.5] * 5))
    c = cells(rowof(out, "es_short"))
    assert c[7] == "判不了" and "兩種量法方向相反" in c[8]


def test_secondary_partly_missing_uses_available(tmp_path, capsys):
    rc, out, _ = go(tmp_path, capsys, mk("es_short", "es", [-1.0] * 5, sec=[-1.0, -1.0, None, None, -1.0]))
    c = cells(rowof(out, "es_short"))
    assert c[7] == "採用" and "(3/5 場)" in c[6]


def test_secondary_all_missing_cannot_adopt(tmp_path, capsys):
    rc, out, _ = go(tmp_path, capsys, mk("es_short", "es", [-1.0] * 5, sec=[None] * 5))
    c = cells(rowof(out, "es_short"))
    assert c[7] == "判不了" and "輔量法沒有資料" in c[8] and c[6] == "n/a"


def test_group_metric_mismatch_error(tmp_path, capsys):
    lines = mk("a_short", "es", [-1.0] * 5) + mk("b_talk", "zh", [-1.0] * 5)
    rc, out, err = go(tmp_path, capsys, lines, "--group", "g=a_short,b_talk")
    assert rc == 1 and "主量法不同" in err and "| g " not in out
    assert "| a_short " not in out  # 組員只在 group 那列


def test_group_member_missing_counts_zero(tmp_path, capsys):
    rc, out, err = go(tmp_path, capsys, mk("a_short", "yue", [-1.0] * 5), "--group", "g=a_short,gone")
    c = cells(rowof(out, "g"))
    assert "gone 在資料裡找不到" in err and c[7] == "判不了" and "場數不足 5 (gone 0 場)" in c[8]


def test_one_sided_perts_not_counted(tmp_path, capsys):
    lines = mk("es_short", "es", [-1.0] * 5) + [row("es_short", "extra", "A", "es", 0.1, 0.1)]
    rc, out, err = go(tmp_path, capsys, lines)
    assert cells(rowof(out, "es_short"))[3] == "5" and "不算場" in err


def test_unreadable_file_returns_1(tmp_path, capsys):
    good = tmp_path / "g.out"
    good.write_text("\n".join(mk("es_short", "es", [-1.0] * 5)) + "\n", encoding="utf-8")
    rc = ad.main([str(good), str(tmp_path / "nope.out"), "--pairs", "A:B"])
    o = capsys.readouterr()
    assert rc == 1 and "讀不了" in o.err and "| es_short " in o.out


def test_no_ps_lines_returns_1(tmp_path, capsys):
    rc, out, err = go(tmp_path, capsys, ["hello"])
    assert rc == 1 and "沒有讀到任何 PS 行" in err


def test_bad_group_arg(tmp_path, capsys):
    p = tmp_path / "x.out"
    p.write_text("\n".join(mk("a", "es", [-1.0])) + "\n", encoding="utf-8")
    with pytest.raises(SystemExit):
        ad.main([str(p), "--group", "nogroup"])


def test_multiple_pairs_and_ungrouped_rows(tmp_path, capsys):
    lines = mk("a", "es", [-1.0] * 5) + mk("b", "es", [1.0] * 5)
    rc, out, _ = go(tmp_path, capsys, lines)
    assert cells(rowof(out, "a"))[7] == "採用" and cells(rowof(out, "b"))[7] == "維持"


def test_wer_over_one_units(tmp_path, capsys):
    rc, out, _ = go(tmp_path, capsys, mk("noisy", "en", [-1.0] * 5, base=1.05))
    assert cells(rowof(out, "noisy"))[4] == "-1.00"
