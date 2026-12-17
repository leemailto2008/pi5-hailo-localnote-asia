"""P204：tools/e2e/engine_matrix.py 的 --compare A B (兩種收音並排比較) 與 --until。

資料全部是 tmp_path 裡自己造的假 e2e json；分數多半用「辨識稿就是分數」的假評分 (score 參數)，
真評分只用中日韓 (scoring.cer_num，不要 rapidfuzz)。不讀真的 e2e 結果、不呼叫 git、不連網路。
本檔不用 rapidfuzz／opencc／jieba，Mac 上沒有跳過的。未在 Windows／Pi 驗證。
"""
import datetime
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools" / "e2e"))
import engine_matrix as em  # noqa: E402
import scoring  # noqa: E402

FIXDIR = ROOT / "tools" / "e2e" / "fixtures"
BASE = 1_765_000_000
A, B = "other", "bluetooth"


@pytest.fixture(autouse=True)
def _no_pi5_env(monkeypatch):
    for k in list(os.environ):
        if k.startswith("PI5_"):
            monkeypatch.delenv(k, raising=False)


def write_e2e(folder, fname, fixture, transcript, engine="sensevoice", source=None, mtime=None):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    d = {"state": "done", "transcript": transcript, "fixture": fixture, "metrics": {"live_asr": engine}}
    if source:
        d["metrics"]["record_source"] = source
    p = folder / fname
    p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    if mtime is not None:
        os.utime(p, (mtime, mtime))
    return p


def _val(ref, hyp, lang):
    return float(hyp)


def cmp_of(folder, a=A, b=B, sv=None, **kw):
    runs, skipped = em.collect([folder], FIXDIR, score=_val, **kw)
    cl = em.cells(runs)
    return em.compare(cl, a, b, sv=sv), skipped, cl


def row_of(cmp, fixture, engine):
    (r,) = [r for r in cmp["rows"] if r["fixture"] == fixture and r["engine"] == engine]
    return r


def md_body(md):
    rows = [ln for ln in md.splitlines() if ln.startswith("|")]
    rows = [[c.strip() for c in ln.strip("|").split("|")] for ln in rows]
    return rows[0], {r[0]: r[1:] for r in rows[2:]}


def summary_line(md):
    (ln,) = [ln for ln in md.splitlines() if ln.startswith("摘要")]
    return ln


def ts(y, m, d, h=12):
    return datetime.datetime(y, m, d, h).timestamp()


# ---------- 標籤 ----------

@pytest.mark.parametrize("label,want", [
    ("other", "other"), ("bluetooth", "bluetooth"), ("USB", "usb"), (" Bluetooth ", "bluetooth"),
    ("數位 (null sink／檔案直送)", "other"), ("藍牙", "bluetooth"),
    ("檔案直送", "other"), ("數位", "other"), ("bt", "bluetooth"), ("BT", "bluetooth"),
    ("有線", None), ("", None), ("藍", None)], ids=lambda x: repr(x))
def test_resolve_source(label, want):
    assert em.resolve_source(label) == want


def test_resolve_source_extra_key_from_data():
    assert em.resolve_source("hdmi") is None
    assert em.resolve_source("HDMI", extra=["hdmi"]) == "hdmi"


# ---------- 並排：方向、中位數、缺格、不支援 ----------

def test_diff_is_b_minus_a_in_points(tmp_path):
    write_e2e(tmp_path, "e2e_a.json", "meeting_ja_short", "0.0262", source=A)
    write_e2e(tmp_path, "e2e_b.json", "meeting_ja_short", "0.0477", source=B)
    write_e2e(tmp_path, "e2e_c.json", "meeting_ko_short", "0.30", engine="qwen06", source=A)
    write_e2e(tmp_path, "e2e_d.json", "meeting_ko_short", "0.10", engine="qwen06", source=B)
    cmp, sk, cl = cmp_of(tmp_path)
    assert row_of(cmp, "meeting_ja_short", "sensevoice")["diff"] == 2.15
    assert row_of(cmp, "meeting_ko_short", "qwen06")["diff"] == -20.0
    _, body = md_body(em.render_compare_md(cmp, sk, cl, sv=em.sv_supported()))
    assert body["ja (meeting_ja_short)"] == ["CER", "2.62% → 4.77% (差 +2.15 點)", "—", "—", "—"]
    assert body["ko (meeting_ko_short)"][2] == "30.00% → 10.00% (差 -20.00 點)"
    # 反過來比，差值變號
    rev = em.compare(cl, B, A)
    assert row_of(rev, "meeting_ja_short", "sensevoice")["diff"] == -2.15


def test_equal_values_zero_diff_no_negative_zero(tmp_path):
    write_e2e(tmp_path, "e2e_a.json", "meeting_yue_short", "0.1", source=A)
    write_e2e(tmp_path, "e2e_b.json", "meeting_yue_short", "0.1", source=B)
    cmp, sk, cl = cmp_of(tmp_path)
    md = em.render_compare_md(cmp, sk, cl)
    assert "10.00% → 10.00% (差 +0.00 點)" in md and "-0.00" not in md


def test_median_both_sides_with_counts(tmp_path):
    # A：3 場，最新 0.50、中位 0.20；B：2 場，最新 0.10、中位 0.25
    for i, v in enumerate(("0.10", "0.20", "0.50")):
        write_e2e(tmp_path, f"e2e_a{i}.json", "meeting_ko_short", v, engine="qwen17", source=A, mtime=BASE + i)
    for i, v in enumerate(("0.40", "0.10")):
        write_e2e(tmp_path, f"e2e_b{i}.json", "meeting_ko_short", v, engine="qwen17", source=B, mtime=BASE + i)
    cmp, sk, cl = cmp_of(tmp_path)
    r = row_of(cmp, "meeting_ko_short", "qwen17")
    assert (r["a"], r["na"], r["b"], r["nb"], r["diff"]) == (0.2, 3, 0.25, 2, 5.0)
    _, body = md_body(em.render_compare_md(cmp, sk, cl))
    assert body["ko (meeting_ko_short)"][3] == "20.00% (n=3) → 25.00% (n=2) (差 +5.00 點)"


def test_single_run_has_no_n_marker(tmp_path):
    write_e2e(tmp_path, "e2e_a.json", "meeting_ko_short", "0.1", engine="qwen17", source=A)
    for i, v in enumerate(("0.2", "0.4")):
        write_e2e(tmp_path, f"e2e_b{i}.json", "meeting_ko_short", v, engine="qwen17", source=B, mtime=BASE + i)
    cmp, sk, cl = cmp_of(tmp_path)
    _, body = md_body(em.render_compare_md(cmp, sk, cl))
    assert body["ko (meeting_ko_short)"][3] == "10.00% → 30.00% (n=2) (差 +20.00 點)"


def test_one_side_missing_dash_no_diff(tmp_path):
    write_e2e(tmp_path, "e2e_a.json", "meeting_ja_short", "0.30", engine="whisper", source=A)
    write_e2e(tmp_path, "e2e_b.json", "meeting_ko_short", "0.40", engine="whisper", source=B)
    write_e2e(tmp_path, "e2e_c.json", "meeting_zh_short", "0.05", engine="whisper", source=A)
    write_e2e(tmp_path, "e2e_d.json", "meeting_zh_short", "0.07", engine="whisper", source=B)
    cmp, sk, cl = cmp_of(tmp_path)
    ja, ko = row_of(cmp, "meeting_ja_short", "whisper"), row_of(cmp, "meeting_ko_short", "whisper")
    assert (ja["b"], ja["diff"], ko["a"], ko["diff"]) == (None, None, None, None)
    md = em.render_compare_md(cmp, sk, cl)
    _, body = md_body(md)
    assert body["ja (meeting_ja_short)"] == ["CER", "—", "—", "—", "30.00% → —"]
    assert body["ko (meeting_ko_short)"] == ["CER", "—", "—", "—", "— → 40.00%"]
    assert body["zh (meeting_zh_short)"][4] == "5.00% → 7.00% (差 +2.00 點)"
    # 缺格不算進平均 (不是當 0)：平均只有 zh 那格
    assert cmp["summary"]["engines"] == {"whisper": {"mean": 2.0, "cells": 1}}
    assert "Whisper-Medium 平均 +2.00 點 (1 格)" in summary_line(md)


def test_other_sources_ignored(tmp_path):
    write_e2e(tmp_path, "e2e_a.json", "meeting_ja_short", "0.10", engine="qwen06", source=A)
    write_e2e(tmp_path, "e2e_u.json", "meeting_ja_short", "0.90", engine="qwen06", source="usb")
    cmp, _, _ = cmp_of(tmp_path)
    r = row_of(cmp, "meeting_ja_short", "qwen06")
    assert (r["a"], r["b"], r["diff"]) == (0.1, None, None)
    assert cmp["summary"] == {"engines": {}, "worst": []}


def test_unsupported_marked_and_not_in_summary(tmp_path):
    for src, v in ((A, "0.1"), (B, "0.5")):
        write_e2e(tmp_path, f"e2e_fr_{src}.json", "meeting_fr_short", v, engine="sensevoice", source=src)
        write_e2e(tmp_path, f"e2e_ms_{src}.json", "meeting_ms_short", v, engine="qwen06", source=src)
    cmp, sk, cl = cmp_of(tmp_path)
    fr = row_of(cmp, "meeting_fr_short", "sensevoice")
    assert fr["unsupported"] and fr["diff"] is None
    md = em.render_compare_md(cmp, sk, cl)
    _, body = md_body(md)
    assert body["fr (meeting_fr_short)"][1] == "不支援"
    assert body["ms (meeting_ms_short)"][1:3] == ["不支援", "10.00% → 50.00% (差 +40.00 點)"]
    assert set(cmp["summary"]["engines"]) == {"qwen06"}
    assert "SenseVoice" not in summary_line(md)
    # 清單換掉 (將來支援) 就照常算
    cmp2 = em.compare(cl, A, B, sv=frozenset({"fr"}))
    assert row_of(cmp2, "meeting_fr_short", "sensevoice")["diff"] == 40.0
    _, body2 = md_body(em.render_compare_md(cmp2, sk, cl, sv=frozenset({"fr"})))
    assert body2["fr (meeting_fr_short)"][1] == "10.00% → 50.00% (差 +40.00 點)"


def test_extra_engine_column(tmp_path):
    write_e2e(tmp_path, "e2e_a.json", "meeting_zh_short", "0.1", engine="qwen", source=A)
    write_e2e(tmp_path, "e2e_b.json", "meeting_zh_short", "0.2", engine="qwen", source=B)
    cmp, sk, cl = cmp_of(tmp_path)
    head, body = md_body(em.render_compare_md(cmp, sk, cl))
    assert head[-1] == "Qwen3-ASR (型號不明)"
    assert body["zh (meeting_zh_short)"][-1] == "10.00% → 20.00% (差 +10.00 點)"


# ---------- 摘要：平均、最差 3 格 ----------

def test_summary_mean_per_engine_and_worst3(tmp_path):
    data = [  # (fixture, engine, A, B) → 差
        ("meeting_ja_short", "qwen06", "0.10", "0.15"),   # +5
        ("meeting_ko_short", "qwen06", "0.20", "0.21"),   # +1
        ("meeting_zh_short", "qwen06", "0.30", "0.27"),   # -3
        ("meeting_yue_short", "whisper", "0.10", "0.18"),  # +8
        ("meeting_ja_short", "whisper", "0.05", "0.05"),  # 0
    ]
    for i, (fx, eng, va, vb) in enumerate(data):
        write_e2e(tmp_path, f"e2e_a{i}.json", fx, va, engine=eng, source=A)
        write_e2e(tmp_path, f"e2e_b{i}.json", fx, vb, engine=eng, source=B)
    write_e2e(tmp_path, "e2e_lone.json", "meeting_ko_short", "0.99", engine="whisper", source=B)   # 缺 A，不算
    cmp, sk, cl = cmp_of(tmp_path)
    assert cmp["summary"]["engines"] == {"qwen06": {"mean": 1.0, "cells": 3}, "whisper": {"mean": 4.0, "cells": 2}}
    assert [(w["fixture"], w["engine"], w["diff"]) for w in cmp["summary"]["worst"]] == [
        ("meeting_yue_short", "whisper", 8.0), ("meeting_ja_short", "qwen06", 5.0), ("meeting_ko_short", "qwen06", 1.0)]
    ln = summary_line(em.render_compare_md(cmp, sk, cl))
    assert ln == ("摘要 (藍牙 比 數位 (null sink／檔案直送)，只算兩邊都有的格)：Qwen3-ASR-0.6B 平均 +1.00 點 (3 格)；"
                  "Whisper-Medium 平均 +4.00 點 (2 格)。最差 3 格：yue (meeting_yue_short) Whisper-Medium +8.00 點、"
                  "ja (meeting_ja_short) Qwen3-ASR-0.6B +5.00 點、ko (meeting_ko_short) Qwen3-ASR-0.6B +1.00 點")


def test_summary_fewer_than_three_and_none(tmp_path):
    write_e2e(tmp_path, "e2e_a.json", "meeting_ja_short", "0.4", engine="qwen06", source=A)
    write_e2e(tmp_path, "e2e_b.json", "meeting_ja_short", "0.1", engine="qwen06", source=B)
    cmp, sk, cl = cmp_of(tmp_path)
    assert "最差 1 格：ja (meeting_ja_short) Qwen3-ASR-0.6B -30.00 點" in summary_line(em.render_compare_md(cmp, sk, cl))
    empty = em.compare(cl, A, "usb")
    assert summary_line(em.render_compare_md(empty, {}, cl)) == "摘要 (USB 比 數位 (null sink／檔案直送))：沒有兩邊都有的格"
    none = em.compare([], A, B)
    assert "(兩種收音都沒有可以用的結果)" in em.render_compare_md(none, {}, [])


# ---------- --since／--until：兩邊都套 ----------

def test_until_filters_by_mtime_inclusive(tmp_path):
    write_e2e(tmp_path, "e2e_1.json", "meeting_ja_short", "0.1", mtime=ts(2026, 12, 16, 23))
    write_e2e(tmp_path, "e2e_2.json", "meeting_ja_short", "0.2", mtime=ts(2026, 12, 17, 1))
    runs, skipped = em.collect([tmp_path], FIXDIR, score=_val, until=datetime.date(2026, 12, 16))
    assert [r["score"] for r in runs] == [0.1]
    assert [Path(p).name for p in skipped["after_until"]] == ["e2e_2.json"]
    md = em.render_md(em.cells(runs), skipped)
    assert "- 晚於 --until：1 份" in md


def test_since_until_window_applies_to_both_sides(tmp_path, capsys):
    night = ts(2026, 12, 16, 22)
    for src, v_old, v_new, v_late in ((A, "0.90", "0.10", "0.70"), (B, "0.80", "0.20", "0.60")):
        write_e2e(tmp_path, f"e2e_{src}_old.json", "meeting_ja_short", v_old, engine="qwen06", source=src,
                  mtime=ts(2026, 12, 10))
        write_e2e(tmp_path, f"e2e_{src}_new.json", "meeting_ja_short", v_new, engine="qwen06", source=src, mtime=night)
        write_e2e(tmp_path, f"e2e_{src}_late.json", "meeting_ja_short", v_late, engine="qwen06", source=src,
                  mtime=ts(2026, 12, 18))
    cmp, sk, _ = cmp_of(tmp_path, since=datetime.date(2026, 12, 16), until=datetime.date(2026, 12, 16))
    r = row_of(cmp, "meeting_ja_short", "qwen06")
    assert (r["a"], r["na"], r["b"], r["nb"], r["diff"]) == (0.1, 1, 0.2, 1, 10.0)
    assert len(sk["before_since"]) == 2 and len(sk["after_until"]) == 2


def test_cli_compare_with_window_and_json(tmp_path, capsys):
    # 真評分 (中日韓 cer_num)：A 是參考稿原文 (0%)，B 少一段 → B 比 A 差；舊的 B 場被 --since 濾掉
    fx = json.loads((FIXDIR / "meeting_ko_short.json").read_text(encoding="utf-8"))
    ref = em.reference(fx, "ko")
    hyp = ref[: len(ref) // 2]
    want = scoring.cer_num(ref, hyp, "ko")
    src = tmp_path / "in"
    write_e2e(src, "e2e_a.json", "meeting_ko_short", ref, engine="qwen06", source=A, mtime=ts(2026, 12, 17, 21))
    write_e2e(src, "e2e_bt_b.json", "meeting_ko_short", hyp, engine="qwen06", mtime=ts(2026, 12, 17, 22))
    write_e2e(src, "e2e_bt_old.json", "meeting_ko_short", ref, engine="qwen06", mtime=ts(2026, 12, 1))
    out_json, out_md = tmp_path / "o.json", tmp_path / "o.md"
    rc = em.main([str(src), "--compare", "檔案直送", "藍牙", "--since", "2026-12-17", "--until", "2026-12-17",
                  "--json", str(out_json), "--md", str(out_md)])
    assert rc == 0
    out = capsys.readouterr().out
    assert out == out_md.read_text(encoding="utf-8")
    assert out.startswith("# 收音比較：數位 (null sink／檔案直送) → 藍牙")
    d = json.loads(out_json.read_text(encoding="utf-8"))
    (r,) = d["compare"]["rows"]
    assert (d["compare"]["a"], d["compare"]["b"]) == (A, B)
    assert r["a"] == 0.0 and r["b"] == round(want, 4) and r["nb"] == 1
    assert r["diff"] == em._bp(want) / 100 > 0
    assert len(d["skipped"]["before_since"]) == 1


def test_cli_without_compare_unchanged_format(tmp_path, capsys):
    write_e2e(tmp_path, "e2e_a.json", "meeting_ko_short", "x", engine="qwen06")
    assert em.main([str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert out.startswith("# 語系 × 即時稿引擎 CER／WER") and "收音比較" not in out


# ---------- 參數錯誤 ----------

def test_cli_unknown_label_lists_choices(tmp_path, capsys):
    with pytest.raises(SystemExit) as e:
        em.main([str(tmp_path), "--compare", "有線", "藍牙"])
    assert e.value.code == 2
    err = capsys.readouterr().err
    assert "--compare 不認得的收音標籤：有線" in err
    for s in ("other", "bluetooth", "usb", "藍牙", "USB", "數位 (null sink／檔案直送)", "檔案直送"):
        assert s in err
    assert "藍牙；" not in err.split("可用的：")[0]           # 認得的那個不列為錯誤


def test_cli_both_labels_unknown(tmp_path, capsys):
    with pytest.raises(SystemExit) as e:
        em.main([str(tmp_path), "--compare", "x1", "x2"])
    assert e.value.code == 2 and "不認得的收音標籤：x1、x2" in capsys.readouterr().err


def test_cli_same_source_and_bad_window(tmp_path, capsys):
    with pytest.raises(SystemExit) as e:
        em.main([str(tmp_path), "--compare", "other", "檔案直送"])
    assert e.value.code == 2 and "同一種收音" in capsys.readouterr().err
    with pytest.raises(SystemExit) as e:
        em.main([str(tmp_path), "--since", "2026-12-17", "--until", "2026-12-16"])
    assert e.value.code == 2 and "早於 --since" in capsys.readouterr().err
    with pytest.raises(SystemExit) as e:
        em.main([str(tmp_path), "--until", "12/17"])
    assert e.value.code == 2 and "YYYY-MM-DD" in capsys.readouterr().err
    with pytest.raises(SystemExit) as e:
        em.main([str(tmp_path), "--compare", "other"])
    assert e.value.code == 2


# ---------- 沒有 OpenCC 的警告 ----------

def test_compare_opencc_warning(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(scoring, "_CC", None)
    write_e2e(tmp_path / "in", "e2e_a.json", "meeting_yue_short", "x", source=A)
    write_e2e(tmp_path / "in", "e2e_b.json", "meeting_yue_short", "y", source=B)
    out_md = tmp_path / "o.md"
    assert em.main([str(tmp_path / "in"), "--compare", "other", "bt", "--md", str(out_md)]) == 0
    err = capsys.readouterr().err
    assert em.OPENCC_WARNING in err and em.OPENCC_COMPARE_NOTE in err
    assert out_md.read_text(encoding="utf-8").splitlines()[2] == f"{em.OPENCC_WARNING} ({em.OPENCC_COMPARE_NOTE})"


def test_compare_no_opencc_warning_when_zh_only_in_other_source(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(scoring, "_CC", None)
    write_e2e(tmp_path / "in", "e2e_a.json", "meeting_ko_short", "x", engine="qwen06", source=A)
    write_e2e(tmp_path / "in", "e2e_b.json", "meeting_ko_short", "y", engine="qwen06", source=B)
    write_e2e(tmp_path / "in", "e2e_u.json", "meeting_zh_short", "z", source="usb")
    out_md = tmp_path / "o.md"
    em.main([str(tmp_path / "in"), "--compare", "other", "bluetooth", "--md", str(out_md)])
    assert em.OPENCC_WARNING not in capsys.readouterr().err
    assert em.OPENCC_WARNING not in out_md.read_text(encoding="utf-8")


# ---------- 子行程 (UTF-8) ----------

def test_cli_subprocess_compare_utf8(tmp_path):
    src = tmp_path / "in"
    ref = em.reference(json.loads((FIXDIR / "meeting_ja_short.json").read_text(encoding="utf-8")), "ja")
    write_e2e(src, "e2e_a.json", "meeting_ja_short", ref, source=A)
    write_e2e(src, "e2e_bt_b.json", "meeting_ja_short", ref)
    env = {k: v for k, v in os.environ.items() if not k.startswith("PI5_")}
    env["PYTHONIOENCODING"] = "utf-8"
    p = subprocess.run([sys.executable, str(ROOT / "tools" / "e2e" / "engine_matrix.py"), str(src), "--compare", "數位", "藍牙"],
                       capture_output=True, text=True, encoding="utf-8", env=env, cwd=str(tmp_path), timeout=120)
    assert p.returncode == 0, p.stderr
    assert "| ja (meeting_ja_short) | CER | 0.00% → 0.00% (差 +0.00 點) | — | — | — |" in p.stdout
    assert "SenseVoice 平均 +0.00 點 (1 格)" in p.stdout
    bad = subprocess.run([sys.executable, str(ROOT / "tools" / "e2e" / "engine_matrix.py"), str(src), "--compare", "數位", "有線"],
                         capture_output=True, text=True, encoding="utf-8", env=env, cwd=str(tmp_path), timeout=120)
    assert bad.returncode == 2 and "不認得的收音標籤：有線" in bad.stderr and "藍牙" in bad.stderr


# ---------- P206b：file 別名 ----------

@pytest.mark.parametrize("label", ["file", "File", "FILE", " file "], ids=["lower", "title", "upper", "spaced"])
def test_resolve_source_file_alias_p206(label):
    assert em.resolve_source(label) == "other"


def test_choices_list_file_alias_p206(tmp_path, capsys):
    assert "other (數位 (null sink／檔案直送)、數位、檔案直送、null sink、file)" in em.source_choices()
    with pytest.raises(SystemExit) as e:
        em.main([str(tmp_path), "--compare", "有線", "file"])
    err = capsys.readouterr().err
    assert e.value.code == 2 and "不認得的收音標籤：有線" in err and "、file)" in err
    with pytest.raises(SystemExit) as e:
        em.main([str(tmp_path), "--compare", "File", "other"])
    assert e.value.code == 2 and "同一種收音" in capsys.readouterr().err


def test_cli_subprocess_compare_file_bluetooth_p206(tmp_path):
    src = tmp_path / "in"
    ref = em.reference(json.loads((FIXDIR / "meeting_ja_short.json").read_text(encoding="utf-8")), "ja")
    write_e2e(src, "e2e_a.json", "meeting_ja_short", ref, source=A)
    write_e2e(src, "e2e_bt_b.json", "meeting_ja_short", ref)
    env = {k: v for k, v in os.environ.items() if not k.startswith("PI5_")}
    env["PYTHONIOENCODING"] = "utf-8"
    outs = []
    for a in ("file", "File"):
        p = subprocess.run([sys.executable, str(ROOT / "tools" / "e2e" / "engine_matrix.py"), str(src), "--compare", a, "bluetooth"],
                           capture_output=True, text=True, encoding="utf-8", env=env, cwd=str(tmp_path), timeout=120)
        assert p.returncode == 0, p.stderr
        assert "| ja (meeting_ja_short) | CER | 0.00% → 0.00% (差 +0.00 點) | — | — | — |" in p.stdout
        assert "SenseVoice 平均 +0.00 點 (1 格)" in p.stdout
        outs.append(p.stdout)
    q = subprocess.run([sys.executable, str(ROOT / "tools" / "e2e" / "engine_matrix.py"), str(src), "--compare", "other", "bluetooth"],
                       capture_output=True, text=True, encoding="utf-8", env=env, cwd=str(tmp_path), timeout=120)
    assert outs[0] == outs[1] == q.stdout                     # file＝File＝other，輸出逐字相同
