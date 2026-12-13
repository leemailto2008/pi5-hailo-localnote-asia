"""P178b：ab_decide 在沒有空格的語系 (zh／ja／yue／cmn) 輔量法不參加判定。合成 PS 行；PI5_* 清掉。"""
import os
import re

import pytest

import ab_decide as ad


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for k in list(os.environ):
        if k.startswith("PI5_"):
            monkeypatch.delenv(k)


CJK = ("zh", "ja", "ko", "yue", "cmn")


def mk(name, lang, diffs, sec, arms=("A",), lang_field=True):
    """每個擾動：arm 候選主量法差 diffs[i]、輔量法差 sec[i] (百分點)；B 是現行 (差 0)。lang_field=False 不寫 lang=。"""
    base = re.split(r"[-_]", lang)[0] if lang else [t for t in name.split("_") if t in CJK][0]
    prim, other = ("cer_num", "wer") if base in CJK else ("wer", "cer_num")
    out = []
    for i, (d, s) in enumerate(zip(diffs, sec)):
        for arm, dd, ss in [("B", 0.0, 0.0)] + [(a, d / 100, s / 100) for a in arms]:
            lg = f" lang={lang}" if lang_field else ""
            vals = {prim: 0.10 + dd, other: 0.20 + ss}
            out.append(f"PS {name} p{i} {arm} RESLICE chunk=8.0 pad=0ms split=0{lg} S0 cer_num {vals['cer_num']!r} wer {vals['wer']!r} 辨識 3 s")
    return out


def go(tmp_path, capsys, lines, *args, pairs="A:B"):
    p = tmp_path / "x.out"
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    rc = ad.main([str(p), "--pairs", pairs, *args])
    o = capsys.readouterr()
    return rc, o.out, o.err


def cells(out, name):
    line = [l for l in out.splitlines() if l.startswith(f"| {name} ")][0]
    return [c.strip() for c in line.split("|")[1:-1]]


D = [-1.0, -2.0, -1.5, -0.5, -3.0]
S = [5.11] * 5


@pytest.mark.parametrize("name,lang", [("usb_yue", "yue"), ("t_zh", "zh-TW"), ("t_zh2", "zh_cn"), ("t_ja", "ja"), ("t_cmn", "cmn")],
                         ids=["yue", "zh-TW", "zh_cn", "ja", "cmn"])
def test_nospace_adopt_ignoring_secondary(tmp_path, capsys, name, lang):
    rc, out, _ = go(tmp_path, capsys, mk(name, lang, D, S))
    c = cells(out, name)
    assert rc == 0 and c[7] == "採用"
    assert c[6].startswith("+5.11") and "（不適用）" in c[6]
    assert "輔量法不適用（沒有空格的語系）" in c[8]
    assert "方向相反" not in c[8]


def test_ko_unchanged_opposite_directions(tmp_path, capsys):
    rc, out, _ = go(tmp_path, capsys, mk("t_ko", "ko", D, S))
    c = cells(out, "t_ko")
    assert c[2] == "cer_num" and c[7] == "判不了" and "兩種量法方向相反" in c[8]
    assert "不適用" not in c[6] and "不適用" not in c[8]


def test_spaced_language_unchanged(tmp_path, capsys):
    rc, out, _ = go(tmp_path, capsys, mk("es_short", "es", D, [-1.0] * 5))
    assert cells(out, "es_short")[7] == "採用"
    rc, out, _ = go(tmp_path, capsys, mk("es_short", "es", D, S))
    c = cells(out, "es_short")
    assert c[7] == "判不了" and "方向相反" in c[8] and "不適用" not in c[6]


def test_name_based_nospace(tmp_path, capsys):
    rc, out, _ = go(tmp_path, capsys, mk("usb_yue_short", None, D, S, lang_field=False))
    c = cells(out, "usb_yue_short")
    assert c[2] == "cer_num" and c[7] == "採用" and "（不適用）" in c[6]


def test_name_based_ko_still_checked(tmp_path, capsys):
    rc, out, _ = go(tmp_path, capsys, mk("usb_ko_short", None, D, S, lang_field=False))
    c = cells(out, "usb_ko_short")
    assert c[7] == "判不了" and "方向相反" in c[8]


def test_nospace_missing_secondary_still_adopts(tmp_path, capsys):
    lines = [l.replace(" wer ", " wer_x ") for l in mk("t_ja", "ja", D, S)]  # 輔量法 wer 讀不到
    rc, out, _ = go(tmp_path, capsys, lines)
    c = cells(out, "t_ja")
    assert c[7] == "採用" and "沒有資料" not in c[8]


def test_nospace_keep_and_unknown_notes(tmp_path, capsys):
    rc, out, _ = go(tmp_path, capsys, mk("t_zh", "zh", [1.0] * 5, S))
    c = cells(out, "t_zh")
    assert c[7] == "維持" and "輔量法不適用" in c[8]


def test_nospace_still_needs_5_fields_and_no_worse(tmp_path, capsys):
    rc, out, _ = go(tmp_path, capsys, mk("t_zh", "zh", D[:4], S[:4]))
    assert cells(out, "t_zh")[7] == "判不了" and "場數不足" in cells(out, "t_zh")[8]
    rc, out, _ = go(tmp_path, capsys, mk("t_zh", "zh", [-1.0, -2.0, -1.5, -0.5, 0.2], S))
    assert cells(out, "t_zh")[7] == "判不了" and "變差" in cells(out, "t_zh")[8]


def test_group_ko_and_zh_mixed_is_error(tmp_path, capsys):
    lines = mk("a_ko", "ko", D, S) + mk("b_zh", "zh", D, S)
    rc, out, err = go(tmp_path, capsys, lines, "--group", "g=a_ko,b_zh")
    assert rc == 1 and "group g" in err and "有空格" in err
    assert "| g " not in out


def test_group_all_nospace_ok(tmp_path, capsys):
    lines = mk("a_yue", "yue", D, S) + mk("b_zh", "zh", D, S)
    rc, out, _ = go(tmp_path, capsys, lines, "--group", "g=a_yue,b_zh")
    c = cells(out, "g")
    assert rc == 0 and c[7] == "採用" and "（不適用）" in c[6]


def test_hint_two_adopted(tmp_path, capsys):
    lines = mk("usb_ms", "ms", D, [-1.0] * 5, arms=("A", "C"))
    rc, out, _ = go(tmp_path, capsys, lines, pairs="A:B,C:B")
    assert "usb_ms：A、C 都採用" in out and "請另比 A:C" in out
    assert [cells(out, "usb_ms")]  # 判定列不變
    assert out.count("| usb_ms ") == 2 and out.count("採用 |") == 2


def test_no_hint_when_one_adopted(tmp_path, capsys):
    lines = mk("usb_ms", "ms", D, [-1.0] * 5, arms=("A",))
    lines += [l.replace(" A ", " C ").replace("p", "p", 1) for l in mk("usb_ms", "ms", [1.0] * 5, [1.0] * 5) if " A " in l]
    rc, out, _ = go(tmp_path, capsys, lines, pairs="A:B,C:B")
    assert out.count("採用 |") == 1 and "請另比" not in out
    rc, out, _ = go(tmp_path, capsys, mk("es_x", "es", D, [-1.0] * 5), pairs="A:B")
    assert "請另比" not in out
