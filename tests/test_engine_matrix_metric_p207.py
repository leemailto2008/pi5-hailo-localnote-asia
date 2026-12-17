"""P207：tools/e2e/engine_matrix.py 的 --metric {score,tail_wait,first_latency} (等待時間表)。

做法與分工：
- 資料全是 tmp_path 裡自己造的假 e2e json (秒數用 PC 給的量級：SenseVoice 0.6、Whisper 5.1、Qwen0.6B 10.6、Qwen1.7B 290)，不讀真的輸出、不呼叫 git、不連網路。
- latency 不評分，所以多半不碰 rapidfuzz／opencc；score 回歸用日文／韓文 (scoring.cer_num，不要 rapidfuzz／opencc)。本檔 Mac 上沒有跳過的。
- score 回歸 (「和改之前逐字相同」)：GOLDEN_* 是用 e8e50d8 (P207 前) 的 engine_matrix.py 跑同一份假資料得到的 md／json／compare md，
  寫死在這個檔裡；新版不給 --metric 和給 --metric score 都要和它一字不差 (路徑換成 <T>)。
- 秒數格式一位小數 (「5.1 秒」)；「沒收進表」的新項目是 no_metric，標籤「缺 metrics.<欄位> (沒有、null、不是數字或負數)」。
未在 Windows／Pi 驗證。
"""
import json
import math
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools" / "e2e"))
import engine_matrix as em  # noqa: E402

FIXDIR = ROOT / "tools" / "e2e" / "fixtures"
SCRIPT = ROOT / "tools" / "e2e" / "engine_matrix.py"
BASE = 1_765_000_000
SV = frozenset({"ja", "ko"})


@pytest.fixture(autouse=True)
def _no_pi5_env(monkeypatch):
    for k in list(os.environ):
        if k.startswith("PI5_"):
            monkeypatch.delenv(k, raising=False)


def lat(folder, fname, fixture, engine, tail=None, first=None, source=None, mtime=BASE, transcript="x", raw=None, state="done"):
    """假 e2e：tail／first 是 None 就不寫那個欄位；raw 是 {欄位: 值} 直接覆寫 (寫 null、字串、負數等)。"""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    m = {"live_asr": engine}
    if source:
        m["record_source"] = source
    if tail is not None:
        m["stt_tail_wait"] = tail
    if first is not None:
        m["first_stt_latency"] = first
    m.update(raw or {})
    d = {"state": state, "fixture": fixture, "metrics": m}
    if transcript is not None:
        d["transcript"] = transcript
    p = folder / fname
    p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    os.utime(p, (mtime, mtime))
    return p


def tables(md):
    """{收音標題: [[欄…]…]} (含表頭，不含分隔列)。"""
    out, cur = {}, None
    for ln in md.splitlines():
        if ln.startswith("## 收音："):
            cur = ln[len("## 收音："):]
            out[cur] = []
        elif ln.startswith("|") and cur is not None and not ln.startswith("|---"):
            out[cur].append([c.strip() for c in ln.strip("|").split("|")])
    return out


def build(root):
    """other 收音：ja／ko／en 各引擎；ko SenseVoice 兩場；ko Qwen1.7B 缺欄位 (舊 e2e)；en 的 SenseVoice 不支援。"""
    r = Path(root)
    lat(r, "e2e_ja_sv.json", "meeting_ja_short", "sensevoice", 0.6, 0.3)
    lat(r, "e2e_ja_wh.json", "meeting_ja_short", "whisper", 5.1, 4.0)
    lat(r, "e2e_ja_q06.json", "meeting_ja_short", "qwen06", 10.6, 9.0)
    lat(r, "e2e_ja_q17.json", "meeting_ja_short", "qwen17", 290.0, 250.0)
    lat(r, "e2e_ko_sv_old.json", "meeting_ko_short", "sensevoice", 1.0, 0.6, mtime=BASE - 100)
    lat(r, "e2e_ko_sv_new.json", "meeting_ko_short", "sensevoice", 0.8, 0.4, mtime=BASE)
    lat(r, "e2e_ko_wh.json", "meeting_ko_short", "whisper", 6.3, 5.0)
    lat(r, "e2e_ko_q06.json", "meeting_ko_short", "qwen06", 11.0, 9.5)
    lat(r, "e2e_ko_q17_old.json", "meeting_ko_short", "qwen17")          # 兩個欄位都沒有
    lat(r, "e2e_en_sv.json", "meeting_en_short", "sensevoice", 99.0, 99.0)
    lat(r, "e2e_en_wh.json", "meeting_en_short", "whisper", 4.8, 3.9)
    lat(r, "e2e_en_q06.json", "meeting_en_short", "qwen06", 9.9, 8.0)
    return r


def md_of(root, metric="tail_wait", **kw):
    runs, sk = em.collect([root], FIXDIR, metric=metric, **kw)
    return em.render_md(em.cells(runs), sk, sv=SV, metric=metric), runs, sk


# ---------- 表頭、格子 ----------

def test_tail_wait_header_and_cells(tmp_path):
    md, runs, sk = md_of(build(tmp_path))
    assert md.splitlines()[0] == "# 語系 × 即時稿引擎 錄完等待 (metrics.stt_tail_wait)，單位：秒"
    t = tables(md)
    (title,) = t
    assert title == em.SOURCE_LABELS["other"]
    head, *rows = t[title]
    assert head == ["語系 (fixture)", "指標"] + [em.ENGINE_LABELS[e] for e in em.ENGINES]
    body = {r[0]: r[1:] for r in rows}
    assert body["ja (meeting_ja_short)"] == ["秒", "0.6 秒", "10.6 秒", "290.0 秒", "5.1 秒"]
    assert body["ko (meeting_ko_short)"] == ["秒", "0.8 秒 (n=2，中位 0.9 秒)", "11.0 秒", "—", "6.3 秒"]
    assert body["en (meeting_en_short)"] == ["秒", "不支援", "9.9 秒", "—", "4.8 秒"]


def test_first_latency_uses_other_field(tmp_path):
    md, runs, sk = md_of(build(tmp_path), "first_latency")
    assert md.splitlines()[0] == "# 語系 × 即時稿引擎 第一片推論耗時 (metrics.first_stt_latency)，單位：秒"
    body = {r[0]: r[1:] for r in tables(md)[em.SOURCE_LABELS["other"]][1:]}
    assert body["ja (meeting_ja_short)"] == ["秒", "0.3 秒", "9.0 秒", "250.0 秒", "4.0 秒"]
    assert body["ko (meeting_ko_short)"][1] == "0.4 秒 (n=2，中位 0.5 秒)"


def test_latest_run_is_by_mtime_not_by_name(tmp_path):
    """檔名排序較後的 (z) 是舊的：表上要顯示 mtime 最新的那一場。"""
    lat(tmp_path, "e2e_a.json", "meeting_ja_short", "whisper", 4.0, mtime=BASE + 50)
    lat(tmp_path, "e2e_z.json", "meeting_ja_short", "whisper", 9.0, mtime=BASE)
    md, runs, sk = md_of(tmp_path)
    (row,) = [r for r in tables(md)[em.SOURCE_LABELS["other"]][1:] if r[0].startswith("ja")]
    assert row[-1] == "4.0 秒 (n=2，中位 6.5 秒)"
    (c,) = em.cells(runs)
    assert c["latest"] == 4.0 and c["median"] == 6.5 and c["metric"] == "秒" and c["latest_path"].endswith("e2e_a.json")


def test_latency_does_not_score_or_need_transcript(tmp_path):
    lat(tmp_path, "e2e_a.json", "meeting_ja_short", "whisper", 5.1, transcript=None)
    lat(tmp_path, "e2e_b.json", "meeting_ko_short", "whisper", 5.2, transcript="")

    def boom(*a):
        raise AssertionError("latency 不該評分")
    runs, sk = em.collect([tmp_path], FIXDIR, score=boom, metric="tail_wait")
    assert len(runs) == 2 and not sk["no_transcript"] and not sk["no_score"]


def test_zh_latency_has_no_opencc_warning(tmp_path):
    lat(tmp_path, "e2e_a.json", "meeting_zh_short", "whisper", 5.1)
    p = subprocess.run([sys.executable, str(SCRIPT), str(tmp_path), "--metric", "tail_wait"], capture_output=True,
                       encoding="utf-8", env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    assert p.returncode == 0, p.stderr
    assert "OpenCC" not in p.stdout and "警告" not in p.stderr
    assert "5.1 秒" in p.stdout


def test_other_filters_still_apply(tmp_path):
    lat(tmp_path, "e2e_old.json", "meeting_ja_short", "whisper", 1.0, mtime=BASE - 40 * 86400)
    lat(tmp_path, "e2e_new.json", "meeting_ja_short", "whisper", 2.0, mtime=BASE)
    lat(tmp_path, "e2e_run.json", "meeting_ja_short", "qwen06", 3.0, state="running")
    md, runs, sk = md_of(tmp_path, since=em._date("2025-12-01"))
    assert [r["score"] for r in runs] == [2.0]
    assert len(sk["before_since"]) == 1 and len(sk["not_done"]) == 1


# ---------- 表尾：每個引擎的中位數與最大值 ----------

def test_footer_median_and_max_per_engine(tmp_path):
    md, runs, sk = md_of(build(tmp_path))
    rows = tables(md)[em.SOURCE_LABELS["other"]]
    med, mx = rows[-2], rows[-1]
    # 引擎順序：SenseVoice、Qwen0.6B、Qwen1.7B、Whisper；SenseVoice 只算 ja 0.6、ko 0.8 (en 不支援的 99 不算)
    assert med == ["中位數 (全語系)", "秒", "0.7 秒", "10.6 秒", "290.0 秒", "5.1 秒"]
    assert mx == ["最大值 (全語系)", "秒", "0.8 秒", "11.0 秒", "290.0 秒", "6.3 秒"]


def test_footer_is_per_source_and_dash_for_missing_engine(tmp_path):
    lat(tmp_path, "e2e_a.json", "meeting_ja_short", "whisper", 5.0)
    lat(tmp_path, "e2e_b.json", "meeting_ko_short", "whisper", 7.0)
    lat(tmp_path, "e2e_bt_a.json", "meeting_ja_short", "whisper", 20.0)
    md, runs, sk = md_of(tmp_path)
    t = tables(md)
    other, bt = t[em.SOURCE_LABELS["other"]], t[em.SOURCE_LABELS["bluetooth"]]
    assert other[-2] == ["中位數 (全語系)", "秒", "—", "—", "—", "6.0 秒"] and other[-1][-1] == "7.0 秒"
    assert bt[-2][-1] == "20.0 秒" and bt[-1][-1] == "20.0 秒"       # 藍牙的 20 秒不混進數位的統計


def test_stats_json_matches_footer(tmp_path):
    runs, sk = em.collect([build(tmp_path)], FIXDIR, metric="tail_wait")
    st = em.latency_stats(em.cells(runs), sv=SV)
    assert st["other"]["whisper"] == {"median": 5.1, "max": 6.3, "cells": 3}
    assert st["other"]["sensevoice"] == {"median": 0.7, "max": 0.8, "cells": 2}
    assert st["other"]["qwen17"] == {"median": 290.0, "max": 290.0, "cells": 1}


def test_score_mode_has_no_footer(tmp_path):
    build(tmp_path)
    runs, sk = em.collect([tmp_path], FIXDIR)
    assert "中位數 (全語系)" not in em.render_md(em.cells(runs), sk, sv=SV)


# ---------- 欄位缺 ----------

def test_missing_field_shows_dash_and_is_listed(tmp_path):
    md, runs, sk = md_of(build(tmp_path))
    assert [Path(p).name for p in sk["no_metric"]] == ["e2e_ko_q17_old.json"]
    assert "- 缺 metrics.stt_tail_wait (沒有、null、不是數字或負數)：1 份" in md
    assert "## 沒收進表的檔：1 份" in md
    assert any(ln.strip().endswith("e2e_ko_q17_old.json") for ln in md.splitlines())
    md2, _, sk2 = md_of(tmp_path, "first_latency")
    assert "- 缺 metrics.first_stt_latency (沒有、null、不是數字或負數)：1 份" in md2


@pytest.mark.parametrize("bad", [None, "5.1", True, False, -1, -0.5, [1], {"a": 1}, float("nan"), float("inf")],
                         ids=["null", "str", "true", "false", "neg", "neg_f", "list", "dict", "nan", "inf"])
def test_bad_values_count_as_missing(tmp_path, bad):
    lat(tmp_path, "e2e_a.json", "meeting_ja_short", "whisper", raw={"stt_tail_wait": bad})
    runs, sk = em.collect([tmp_path], FIXDIR, metric="tail_wait")
    assert runs == [] and len(sk["no_metric"]) == 1


def test_zero_and_int_are_valid(tmp_path):
    lat(tmp_path, "e2e_a.json", "meeting_ja_short", "whisper", 0)
    lat(tmp_path, "e2e_b.json", "meeting_ko_short", "whisper", 12)
    runs, sk = em.collect([tmp_path], FIXDIR, metric="tail_wait")
    assert sorted(r["score"] for r in runs) == [0.0, 12.0] and not sk["no_metric"]


def test_partial_missing_in_one_cell_uses_valid_runs_only(tmp_path):
    lat(tmp_path, "e2e_a.json", "meeting_ja_short", "whisper", 4.0, mtime=BASE - 10)
    lat(tmp_path, "e2e_b.json", "meeting_ja_short", "whisper", mtime=BASE)             # 最新一場缺欄位
    lat(tmp_path, "e2e_c.json", "meeting_ja_short", "whisper", 6.0, mtime=BASE - 20)
    md, runs, sk = md_of(tmp_path)
    (row,) = [r for r in tables(md)[em.SOURCE_LABELS["other"]][1:] if r[0].startswith("ja")]
    assert row[-1] == "4.0 秒 (n=2，中位 5.0 秒)"                                    # 缺的那場不算最新、不算場數
    assert [Path(p).name for p in sk["no_metric"]] == ["e2e_b.json"]


def test_whole_cell_missing_row_dash(tmp_path):
    lat(tmp_path, "e2e_a.json", "meeting_ja_short", "whisper", 5.0)
    lat(tmp_path, "e2e_b.json", "meeting_ja_short", "qwen06")                         # 只有 qwen06 缺
    md, runs, sk = md_of(tmp_path)
    (row,) = [r for r in tables(md)[em.SOURCE_LABELS["other"]][1:] if r[0].startswith("ja")]
    assert row[1:] == ["秒", "—", "—", "—", "5.0 秒"]
    assert len(sk["no_metric"]) == 1


def test_missing_ranks_after_other_skips(tmp_path):
    """fixture 不認得的優先記 unknown_fixture，不重複記 no_metric；也不是 done 的記 not_done。"""
    lat(tmp_path, "e2e_a.json", "no_such_fixture_zz", "whisper")
    lat(tmp_path, "e2e_b.json", "meeting_ja_short", "whisper", state="running")
    runs, sk = em.collect([tmp_path], FIXDIR, metric="tail_wait")
    assert len(sk["unknown_fixture"]) == 1 and len(sk["not_done"]) == 1 and sk["no_metric"] == []


# ---------- --compare 的秒數差 ----------

def build_cmp(root):
    r = Path(root)
    lat(r, "e2e_ja_wh.json", "meeting_ja_short", "whisper", 5.1)
    lat(r, "e2e_ja_q06.json", "meeting_ja_short", "qwen06", 10.6)
    lat(r, "e2e_ko_wh.json", "meeting_ko_short", "whisper", 6.3)
    lat(r, "e2e_ja_sv.json", "meeting_ja_short", "sensevoice", 0.6)
    lat(r, "e2e_bt_ja_wh.json", "meeting_ja_short", "whisper", 7.4, source="bluetooth")
    lat(r, "e2e_bt_ja_q06.json", "meeting_ja_short", "qwen06", 10.0, source="bluetooth")
    lat(r, "e2e_bt_ko_wh1.json", "meeting_ko_short", "whisper", 8.0, source="bluetooth", mtime=BASE - 5)
    lat(r, "e2e_bt_ko_wh2.json", "meeting_ko_short", "whisper", 9.2, source="bluetooth", mtime=BASE)
    lat(r, "e2e_bt_ko_q06.json", "meeting_ko_short", "qwen06", 12.0, source="bluetooth")      # 數位那邊沒有
    lat(r, "e2e_bt_en_wh.json", "meeting_en_short", "whisper", first=4.0, source="bluetooth")   # 缺欄位
    return r


def cmp_md(root, metric="tail_wait"):
    runs, sk = em.collect([root], FIXDIR, metric=metric)
    cl = em.cells(runs)
    cmp = em.compare(cl, "other", "bluetooth", sv=SV, metric=metric)
    return cmp, em.render_compare_md(cmp, sk, cl, sv=SV, metric=metric)


def test_compare_seconds_diff(tmp_path):
    cmp, md = cmp_md(build_cmp(tmp_path))
    r = {(x["fixture"], x["engine"]): x for x in cmp["rows"]}
    assert r[("meeting_ja_short", "whisper")]["diff"] == 2.3        # 7.4 − 5.1
    assert r[("meeting_ja_short", "qwen06")]["diff"] == -0.6
    assert r[("meeting_ko_short", "whisper")]["diff"] == 2.3        # 藍牙兩場 (8.0、9.2) 中位 8.6；8.6 − 6.3
    assert cmp["unit"] == "秒" and cmp["metric"] == "tail_wait"


def test_compare_md_text(tmp_path):
    cmp, md = cmp_md(build_cmp(tmp_path))
    assert md.splitlines()[0] == "# 收音比較：數位 (null sink／檔案直送) → 藍牙　錄完等待 (metrics.stt_tail_wait)，單位：秒"
    body = {r[0]: r[1:] for r in tables_cmp(md)}
    row = body["ja (meeting_ja_short)"]
    assert "10.6 秒 → 10.0 秒 (差 -0.6 秒)" in row and "5.1 秒 → 7.4 秒 (差 +2.3 秒)" in row
    assert "0.6 秒 → —" in row                                        # SenseVoice：藍牙沒有
    ko = body["ko (meeting_ko_short)"]
    assert "6.3 秒 → 8.6 秒 (n=2) (差 +2.3 秒)" in ko and "— → 12.0 秒" in ko
    assert "點" not in md.replace("差＝B − A，單位是秒", "")       # 沒有百分點的字樣


def tables_cmp(md):
    return [[c.strip() for c in ln.strip("|").split("|")] for ln in md.splitlines() if ln.startswith("|") and not ln.startswith("|---")][1:]


def test_compare_summary_and_missing(tmp_path):
    cmp, md = cmp_md(build_cmp(tmp_path))
    (s,) = [ln for ln in md.splitlines() if ln.startswith("摘要")]
    assert "Qwen3-ASR-0.6B 平均 -0.6 秒 (1 格)" in s and "Whisper-Medium 平均 +2.3 秒 (2 格)" in s
    assert s.endswith("最差 3 格：ja (meeting_ja_short) Whisper-Medium +2.3 秒、ko (meeting_ko_short) Whisper-Medium +2.3 秒、"
                      "ja (meeting_ja_short) Qwen3-ASR-0.6B -0.6 秒")          # 同差值：語系排序；SenseVoice 只有一邊，不算
    assert "- 缺 metrics.stt_tail_wait (沒有、null、不是數字或負數)：1 份" in md
    assert "OpenCC" not in md


def test_compare_first_latency(tmp_path):
    r = Path(tmp_path)
    lat(r, "e2e_a.json", "meeting_ja_short", "whisper", 1.0, 4.0)
    lat(r, "e2e_bt_a.json", "meeting_ja_short", "whisper", 1.0, 2.5, source="bluetooth")
    cmp, md = cmp_md(r, "first_latency")
    (x,) = cmp["rows"]
    assert x["a"] == 4.0 and x["b"] == 2.5 and x["diff"] == -1.5
    assert "4.0 秒 → 2.5 秒 (差 -1.5 秒)" in md and "first_stt_latency" in md.splitlines()[0]


def test_compare_one_side_only_has_no_diff(tmp_path):
    lat(tmp_path, "e2e_a.json", "meeting_ja_short", "whisper", 5.0)
    cmp, md = cmp_md(tmp_path)
    (x,) = cmp["rows"]
    assert x["diff"] is None and x["b"] is None and "5.0 秒 → —" in md and "差" not in "".join(tables_cmp(md)[0])


# ---------- CLI ----------

def run_cli(*args):
    return subprocess.run([sys.executable, str(SCRIPT), *map(str, args)], capture_output=True, encoding="utf-8",
                          env={**os.environ, "PYTHONIOENCODING": "utf-8"})


def test_cli_md_json_and_default_metric(tmp_path):
    root = build(tmp_path / "d")
    out = tmp_path / "o"
    out.mkdir()
    p = run_cli(root, "--metric", "tail_wait", "--md", out / "m.md", "--json", out / "m.json")
    assert p.returncode == 0, p.stderr
    assert (out / "m.md").read_text(encoding="utf-8") == p.stdout
    j = json.loads((out / "m.json").read_text(encoding="utf-8"))
    assert j["metric"] == "tail_wait" and j["stats"]["other"]["whisper"]["max"] == 6.3 and len(j["skipped"]["no_metric"]) == 1
    assert {r["metric"] for r in j["runs"]} == {"秒"}


def test_cli_compare_latency_and_bad_metric(tmp_path):
    root = build_cmp(tmp_path / "d")
    p = run_cli(root, "--metric", "first_latency", "--compare", "file", "bt")
    assert p.returncode == 0, p.stderr
    assert "差" in p.stdout and "秒" in p.stdout.splitlines()[0]
    q = run_cli(root, "--metric", "bogus")
    assert q.returncode == 2 and "--metric" in q.stderr


# ---------- score 回歸：和 P207 以前 (e8e50d8) 逐字相同 ----------

def build_score(root):
    """ja／ko 用 CER (cer_num，不要 rapidfuzz／opencc)；辨識稿是參考稿掉幾個字。metrics 裡塞了 stt_tail_wait，score 模式不該受影響。"""
    r = Path(root)
    r.mkdir(parents=True, exist_ok=True)
    fxs = em.Fixtures(FIXDIR)
    for fname, fx, eng, src, cut, mt in [
        ("e2e_ja_sv.json", "meeting_ja_short", "sensevoice", None, 3, BASE),
        ("e2e_ja_wh.json", "meeting_ja_short", "whisper", None, 9, BASE),
        ("e2e_ko_wh1.json", "meeting_ko_short", "whisper", None, 5, BASE - 50),
        ("e2e_ko_wh2.json", "meeting_ko_short", "whisper", None, 12, BASE),
        ("e2e_bt_ja_wh.json", "meeting_ja_short", "whisper", "bluetooth", 20, BASE),
        ("e2e_bt_ja_q06.json", "meeting_ja_short", "qwen06", "bluetooth", 1, BASE),
        ("e2e_bt_ko_wh.json", "meeting_ko_short", "whisper", "bluetooth", 30, BASE),
    ]:
        ref = em.reference(fxs.get(fx), em.fixture_lang(fx, fxs.get(fx)))
        d = {"state": "done", "fixture": fx, "transcript": ref[:-cut],
             "metrics": {"live_asr": eng, "stt_tail_wait": 5.1, "first_stt_latency": 0.5}}
        if src:
            d["metrics"]["record_source"] = src
        p = r / fname
        p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        os.utime(p, (mt, mt))
    (r / "e2e_run.json").write_text(json.dumps({"state": "running"}), encoding="utf-8")
    os.utime(r / "e2e_run.json", (BASE, BASE))
    (r / "e2e_bad.json").write_text("{", encoding="utf-8")
    os.utime(r / "e2e_bad.json", (BASE, BASE))
    return r


def norm(text, root):
    return text.replace(Path(root).as_posix(), "<T>")


GOLDEN_MD = '# 語系 × 即時稿引擎 CER／WER\n\n格子是最新一場的分數；場數 >1 時加 (n=場數，中位數)。「不支援」＝SenseVoice 不支援這個語系；「—」＝沒資料。\n\n## 收音：數位 (null sink／檔案直送)\n\n| 語系 (fixture) | 指標 | SenseVoice | Qwen3-ASR-0.6B | Qwen3-ASR-1.7B | Whisper-Medium |\n|---|---|---|---|---|---|\n| ja (meeting_ja_short) | CER | 0.31% | — | — | 1.23% |\n| ko (meeting_ko_short) | CER | — | — | — | 1.40% (n=2，中位 1.05%) |\n\n## 收音：藍牙\n\n| 語系 (fixture) | 指標 | SenseVoice | Qwen3-ASR-0.6B | Qwen3-ASR-1.7B | Whisper-Medium |\n|---|---|---|---|---|---|\n| ja (meeting_ja_short) | CER | — | 0.00% | — | 2.62% |\n| ko (meeting_ko_short) | CER | — | — | — | 4.02% |\n\n## 沒收進表的檔：2 份\n\n- 讀不了：1 份\n  - <T>/e2e_bad.json\n- state 不是 done：1 份\n  - <T>/e2e_run.json\n'
GOLDEN_JSON = '{\n "cells": [\n  {\n   "source": "bluetooth",\n   "lang": "ja",\n   "fixture": "meeting_ja_short",\n   "engine": "qwen06",\n   "metric": "CER",\n   "latest": 0.0,\n   "latest_path": "<T>/e2e_bt_ja_q06.json",\n   "n": 1,\n   "median": 0.0,\n   "min": 0.0,\n   "max": 0.0\n  },\n  {\n   "source": "bluetooth",\n   "lang": "ja",\n   "fixture": "meeting_ja_short",\n   "engine": "whisper",\n   "metric": "CER",\n   "latest": 0.0262,\n   "latest_path": "<T>/e2e_bt_ja_wh.json",\n   "n": 1,\n   "median": 0.0262,\n   "min": 0.0262,\n   "max": 0.0262\n  },\n  {\n   "source": "bluetooth",\n   "lang": "ko",\n   "fixture": "meeting_ko_short",\n   "engine": "whisper",\n   "metric": "CER",\n   "latest": 0.0402,\n   "latest_path": "<T>/e2e_bt_ko_wh.json",\n   "n": 1,\n   "median": 0.0402,\n   "min": 0.0402,\n   "max": 0.0402\n  },\n  {\n   "source": "other",\n   "lang": "ja",\n   "fixture": "meeting_ja_short",\n   "engine": "sensevoice",\n   "metric": "CER",\n   "latest": 0.0031,\n   "latest_path": "<T>/e2e_ja_sv.json",\n   "n": 1,\n   "median": 0.0031,\n   "min": 0.0031,\n   "max": 0.0031\n  },\n  {\n   "source": "other",\n   "lang": "ja",\n   "fixture": "meeting_ja_short",\n   "engine": "whisper",\n   "metric": "CER",\n   "latest": 0.0123,\n   "latest_path": "<T>/e2e_ja_wh.json",\n   "n": 1,\n   "median": 0.0123,\n   "min": 0.0123,\n   "max": 0.0123\n  },\n  {\n   "source": "other",\n   "lang": "ko",\n   "fixture": "meeting_ko_short",\n   "engine": "whisper",\n   "metric": "CER",\n   "latest": 0.014,\n   "latest_path": "<T>/e2e_ko_wh2.json",\n   "n": 2,\n   "median": 0.0105,\n   "min": 0.007,\n   "max": 0.014\n  }\n ],\n "runs": [\n  {\n   "path": "<T>/e2e_bt_ja_q06.json",\n   "mtime": 1765000000.0,\n   "fixture": "meeting_ja_short",\n   "lang": "ja",\n   "engine": "qwen06",\n   "source": "bluetooth",\n   "metric": "CER",\n   "score": 0.0\n  },\n  {\n   "path": "<T>/e2e_bt_ja_wh.json",\n   "mtime": 1765000000.0,\n   "fixture": "meeting_ja_short",\n   "lang": "ja",\n   "engine": "whisper",\n   "source": "bluetooth",\n   "metric": "CER",\n   "score": 0.0262\n  },\n  {\n   "path": "<T>/e2e_bt_ko_wh.json",\n   "mtime": 1765000000.0,\n   "fixture": "meeting_ko_short",\n   "lang": "ko",\n   "engine": "whisper",\n   "source": "bluetooth",\n   "metric": "CER",\n   "score": 0.0402\n  },\n  {\n   "path": "<T>/e2e_ja_sv.json",\n   "mtime": 1765000000.0,\n   "fixture": "meeting_ja_short",\n   "lang": "ja",\n   "engine": "sensevoice",\n   "source": "other",\n   "metric": "CER",\n   "score": 0.0031\n  },\n  {\n   "path": "<T>/e2e_ja_wh.json",\n   "mtime": 1765000000.0,\n   "fixture": "meeting_ja_short",\n   "lang": "ja",\n   "engine": "whisper",\n   "source": "other",\n   "metric": "CER",\n   "score": 0.0123\n  },\n  {\n   "path": "<T>/e2e_ko_wh1.json",\n   "mtime": 1764999950.0,\n   "fixture": "meeting_ko_short",\n   "lang": "ko",\n   "engine": "whisper",\n   "source": "other",\n   "metric": "CER",\n   "score": 0.007\n  },\n  {\n   "path": "<T>/e2e_ko_wh2.json",\n   "mtime": 1765000000.0,\n   "fixture": "meeting_ko_short",\n   "lang": "ko",\n   "engine": "whisper",\n   "source": "other",\n   "metric": "CER",\n   "score": 0.014\n  }\n ],\n "skipped": {\n  "unreadable": [\n   "<T>/e2e_bad.json"\n  ],\n  "not_done": [\n   "<T>/e2e_run.json"\n  ],\n  "no_transcript": [],\n  "unknown_fixture": [],\n  "no_engine": [],\n  "no_score": [],\n  "before_since": [],\n  "after_until": []\n },\n "opencc": false\n}'
GOLDEN_CMP_MD = '# 收音比較：數位 (null sink／檔案直送) → 藍牙\n\n格子是「A 值 → B 值 (差 ±x.xx 點)」，A＝數位 (null sink／檔案直送)、B＝藍牙；兩邊都用中位數，場數 >1 時加 (n=場數)。差＝B − A，單位是百分點 (例：2.62% → 4.77% 是 +2.15 點)；正值是 B 比 A 高 (CER／WER 越高越差)。只有一邊有資料時那邊標「—」、不算差；「不支援」＝SenseVoice 不支援這個語系。\n\n| 語系 (fixture) | 指標 | SenseVoice | Qwen3-ASR-0.6B | Qwen3-ASR-1.7B | Whisper-Medium |\n|---|---|---|---|---|---|\n| ja (meeting_ja_short) | CER | 0.31% → — | — → 0.00% | — | 1.23% → 2.62% (差 +1.39 點) |\n| ko (meeting_ko_short) | CER | — | — | — | 1.05% (n=2) → 4.02% (差 +2.97 點) |\n\n摘要 (藍牙 比 數位 (null sink／檔案直送)，只算兩邊都有的格)：Whisper-Medium 平均 +2.18 點 (2 格)。最差 2 格：ko (meeting_ko_short) Whisper-Medium +2.97 點、ja (meeting_ja_short) Whisper-Medium +1.39 點\n\n## 沒收進表的檔：2 份\n\n- 讀不了：1 份\n  - <T>/e2e_bad.json\n- state 不是 done：1 份\n  - <T>/e2e_run.json\n'


@pytest.mark.parametrize("extra", [[], ["--metric", "score"]], ids=["default", "score"])
def test_score_mode_md_json_compare_identical_to_before(tmp_path, extra):
    root = build_score(tmp_path / "d")
    out = tmp_path / "o"
    out.mkdir()
    p = run_cli(root, *extra, "--json", out / "a.json", "--md", out / "a.md", "--fixtures", FIXDIR)
    assert p.returncode == 0, p.stderr
    assert norm(p.stdout, root) == GOLDEN_MD
    assert norm((out / "a.md").read_text(encoding="utf-8"), root) == GOLDEN_MD
    # "opencc" 欄看這台有沒有裝 OpenCC (golden 在沒裝的 Mac 產生；.228 有裝)：照這台的值比 (12-18 localnote)
    want_json = GOLDEN_JSON.replace('"opencc": false', '"opencc": ' + json.dumps(em.scoring._CC is not None))
    assert norm((out / "a.json").read_text(encoding="utf-8"), root) == want_json
    q = run_cli(root, *extra, "--compare", "other", "bluetooth")
    assert q.returncode == 0, q.stderr
    assert norm(q.stdout, root) == GOLDEN_CMP_MD


def test_score_mode_keys_unchanged(tmp_path):
    root = build_score(tmp_path / "d")
    runs, sk = em.collect([root], FIXDIR)
    assert list(sk) == list(em.SKIP_LABELS) and "no_metric" not in sk
    assert all(r["metric"] in ("CER", "WER") for r in runs)
    assert "metric" not in json.loads(json.dumps(em.compare(em.cells(runs), "other", "bluetooth", sv=SV)))
