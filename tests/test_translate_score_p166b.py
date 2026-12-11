"""P166b（2026-12-11 localnote@mac）：translate_score.py 認得「不是 short 那場會議」的檔。
PC 在 .228 掃 184 份，8 份長度比 1.05～1.93、事實 0/19 沒有警告 (不是 en_short 那場會議)。
- 同一個資料夾的 suite.json (cases[].fixture＋result.job)、e2e_*.json (job＋route.record／label) 對得上 job 時，看是哪一份 fixture。
- 對不上時照目標語言選參考稿，事實保住率 < 20% 也警告。
環境變數：PI5_* 清掉。
"""
import json
import os
import sys

import pytest

import run_suite
import translate_score as ts

FIX = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "e2e", "fixtures")
WARN = "可能不是同一場會議"
OTHER = "不是 short 那場會議"


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for k in list(os.environ):
        if k.startswith("PI5_"):
            monkeypatch.delenv(k)


def lines(lang):
    with open(os.path.join(FIX, f"meeting_{lang}_short.json"), encoding="utf-8") as f:
        return [t for _, t in json.load(f)["lines"]]


def save(p, d):
    p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")


def live_tr(d, job="m_1765400001", out=None, target="zh", src=None):
    out = out or lines("zh")
    src = src or lines("ja")[:len(out)]
    save(d / f"{job}.live_tr.json", {"segments": [{"src": s, "out": o, "target": target} for s, o in zip(src, out)],
                                    "live_tr_lat_p50": 3.1, "live_tr_lat_p90": 7.5})
    return job


def suite(d, *cases):
    """run_suite.py 寫的 suite.json (逐案例 fixture 路徑、result.job)。"""
    save(d / "suite.json", {"meta": {}, "cases": [{"label": n, "minutes": 2.3, "fixture": f"/home/pi/x/tools/e2e/fixtures/meeting_{n}.json",
                                                   "wav": f"/d/meeting_{n}.wav", "checks": [], "result": {"job": j} if j else {}} for n, j in cases]})


def e2e(d, job, label="run", record="ln_e2e.monitor", minutes=None, name=None):
    """e2e.py 寫的 e2e_<label>.json (沒有記 fixture 路徑)。"""
    save(d / (name or f"e2e_{label}.json"), {"label": label, "job": job, "minutes": minutes, "route": {"record": record}, "transcript": ""})


def minutes(name):
    with open(os.path.join(FIX, f"meeting_{name}.json"), encoding="utf-8") as f:
        return json.load(f)["minutes"]


def run(d, capsys, *args):
    code = ts.main([str(d), *args])
    out = capsys.readouterr().out
    row = next(x for x in out.splitlines() if x.startswith("| m_"))
    return code, out, [c.strip() for c in row.strip("|").split("|")]


# 不同會議、長度正常的譯文 (PC 那 8 份的情況：長度比 1.05～1.93、事實 0/19)
OTHER_ZH = ["這一集我們聊聊台灣的氣候和農業，來賓分享自己種植水果的經驗。" for _ in range(22)]


@pytest.mark.parametrize("name", ["ja_short", "ko_short", "yue_short", "zh_short"])
def test_suite_short_scored(tmp_path, capsys, name):
    suite(tmp_path, ("3min", "m_1"), (name, live_tr(tmp_path)))
    code, out, row = run(tmp_path, capsys)
    assert code == 0 and row[4] == "100.0% (19/19)" and OTHER not in out and WARN not in out


def test_every_short_fixture_in_group():
    here = sorted(n[:-len(".json")] for n in os.listdir(FIX) if n.endswith("_short.json"))
    assert sorted(ts.SHORT_MEETINGS) == here


@pytest.mark.parametrize("name", ["3min", "10min", "en_long", "en_30min"])
def test_suite_other_meeting_not_scored(tmp_path, capsys, name):
    out_lines = lines("zh")
    out_lines[0] = lines("ja")[0]             # 保留原文照算
    suite(tmp_path, ("ja_short", "m_1"), (name, live_tr(tmp_path, out=out_lines)))
    code, out, row = run(tmp_path, capsys)
    assert code == 0 and f"{OTHER}（fixture=meeting_{name}）" in out and WARN not in out
    assert row[3] == row[4] == row[7] == "n/a" and row[5].endswith("(1/26)") and row[8] == "3.1／7.5"
    assert "沒找到的事實" not in out and "沒有參考稿" not in out


def test_windows_fixture_path(tmp_path):
    save(tmp_path / "suite.json", {"cases": [{"fixture": "F:\\x\\fixtures\\meeting_3min.json", "result": {"job": live_tr(tmp_path)}}]})
    assert ts.meeting_of(str(tmp_path / "m_1765400001.live_tr.json")) == "meeting_3min"


@pytest.mark.parametrize("record,expect", [
    ("file:/home/pi/ln_e2e/data/meeting_ja_short.wav", "meeting_ja_short"),
    ("file:/home/pi/ln_e2e/data/meeting_3min.wav", "meeting_3min"),
    ("file:/home/pi/x/gs3.wav", None),                     # 檔名不是測試會議：不猜
    ("file:/home/pi/x/meeting_ja_short_norm.wav", None),
    ("ln_e2e.monitor", None),
    ("alsa_input.usb-x", None),
    (None, None),
])
def test_e2e_json_feed_file(tmp_path, record, expect):
    e2e(tmp_path, live_tr(tmp_path), record=record)
    assert ts.meeting_of(str(tmp_path / "m_1765400001.live_tr.json")) == expect


@pytest.mark.parametrize("label,mins,expect", [
    ("ja_short", "ja_short", "meeting_ja_short"), ("3min", "3min", "meeting_3min"), ("10min", "10min", "meeting_10min"),
    ("ja_short", "10min", None),          # label 說 ja_short、長度是 10 分：自己取的名字，不採用
    ("run", "3min", None), ("../x", "3min", None), ("", "3min", None),
])
def test_e2e_json_label(tmp_path, label, mins, expect):
    e2e(tmp_path, live_tr(tmp_path), label=label, minutes=minutes(mins), name="e2e_x.json")
    assert ts.meeting_of(str(tmp_path / "m_1765400001.live_tr.json")) == expect


def test_e2e_other_meeting_end_to_end(tmp_path, capsys):
    e2e(tmp_path, live_tr(tmp_path, out=OTHER_ZH), label="3min", minutes=minutes("3min"))
    _, out, row = run(tmp_path, capsys)
    assert row[3] == row[4] == "n/a" and f"{OTHER}（fixture=meeting_3min）" in out


def test_other_job_not_used(tmp_path):
    suite(tmp_path, ("3min", "m_9"))
    e2e(tmp_path, "m_8", label="10min", minutes=minutes("10min"))
    live_tr(tmp_path)
    assert ts.meeting_of(str(tmp_path / "m_1765400001.live_tr.json")) is None


def test_suite_before_e2e(tmp_path):
    job = live_tr(tmp_path)
    suite(tmp_path, ("ja_short", job))
    e2e(tmp_path, job, label="3min", minutes=minutes("3min"))
    assert ts.meeting_of(str(tmp_path / f"{job}.live_tr.json")) == "meeting_ja_short"


def test_other_folder_not_used(tmp_path):
    (tmp_path / "sub").mkdir()
    job = live_tr(tmp_path / "sub")
    suite(tmp_path, ("3min", job))
    assert ts.meeting_of(str(tmp_path / "sub" / f"{job}.live_tr.json")) is None


@pytest.mark.parametrize("text", ["{", "", "[]", '{"cases": 3}', '{"cases": [1, {"result": null}, {"result": {"job": "m_1765400001"}}]}',
                                  '{"cases": [{"fixture": 5, "result": {"job": "m_1765400001"}}]}'])
def test_broken_report_json_ignored(tmp_path, capsys, text):
    live_tr(tmp_path)
    (tmp_path / "suite.json").write_text(text, encoding="utf-8")
    (tmp_path / "e2e_run.json").write_text(text, encoding="utf-8")
    code, out, row = run(tmp_path, capsys)
    assert code == 0 and row[4] == "100.0% (19/19)"


# ---------- 找不到 e2e json

def test_no_report_low_facts_warned(tmp_path, capsys):
    live_tr(tmp_path, out=OTHER_ZH, src=["x" * 20] * len(OTHER_ZH))
    _, out, row = run(tmp_path, capsys)
    assert row[4] == "0.0% (0/19)" and 1.0 <= float(row[7]) <= 1.9
    assert sum(WARN in x for x in out.splitlines()) == 1 and "事實保住率" in next(x for x in out.splitlines() if WARN in x)


def test_no_report_perfect_not_warned(tmp_path, capsys):
    live_tr(tmp_path)
    _, out, row = run(tmp_path, capsys)
    assert row[4] == "100.0% (19/19)" and WARN not in out and OTHER not in out


@pytest.mark.parametrize("n,warned", [(3, True), (4, False)])        # 3/19=15.8%、4/19=21.1%
def test_low_fact_boundary(tmp_path, capsys, n, warned):
    live_tr(tmp_path, out=["交給Mary。", "David負責。", "Kevin測試。", "Lotus下單。"][:n] + OTHER_ZH, src=["x" * 20] * 30)
    _, out, row = run(tmp_path, capsys)
    assert f"({n}/19)" in row[4] and (WARN in out) == warned


def test_length_and_fact_warnings_side_by_side(tmp_path, capsys):
    live_tr(tmp_path, out=OTHER_ZH * 4, src=["x" * 20] * 88)
    _, out, _ = run(tmp_path, capsys)
    assert sum(WARN in x for x in out.splitlines()) == 2


def test_short_meeting_with_low_facts_still_warned(tmp_path, capsys):
    """報告說是 ja_short，事實卻是 0：一樣要看一下 (翻壞了，或報告對錯)。"""
    suite(tmp_path, ("ja_short", live_tr(tmp_path, out=OTHER_ZH, src=["x" * 20] * 22)))
    _, out, row = run(tmp_path, capsys)
    assert row[4] == "0.0% (0/19)" and WARN in out


def test_fixture_option_wins(tmp_path, capsys):
    suite(tmp_path, ("3min", live_tr(tmp_path, out=OTHER_ZH, src=["x" * 20] * 22)))
    _, out, row = run(tmp_path, capsys, "--fixture", os.path.join(FIX, "meeting_zh_short.json"))
    assert row[4] == "0.0% (0/19)" and OTHER not in out and WARN not in out


def test_json_output_records_meeting(tmp_path, capsys):
    suite(tmp_path, ("3min", live_tr(tmp_path)))
    run(tmp_path, capsys, "--json", str(tmp_path / "o.out"))
    r = json.loads((tmp_path / "o.out").read_text(encoding="utf-8"))[0]
    assert r["meeting"] == "meeting_3min" and r["ref"] is None and r["fact_rate"] is None and r["chrf"] is None and r["kept_ratio"] == 0.0


# ---------- 格式以 run_suite.py 實際寫出的為準

@pytest.mark.skipif(not hasattr(os, "uname"), reason="run_suite.py 用 os.uname，Windows 沒有")
def test_real_suite_json(monkeypatch, tmp_path, capsys):
    data, out = tmp_path / "data", tmp_path / "rep"
    data.mkdir()
    for n in ("3min", "ja_short"):
        (data / f"meeting_{n}.wav").write_bytes(b"")

    def sha(p):
        with open(os.path.join(FIX, os.path.basename(p)[:-4] + ".json"), encoding="utf-8") as f:
            return json.load(f)["audio"].get("sha256")

    def fake_case(wav, fx, label, **k):
        job = {"3min": "m_11", "ja_short": "m_22"}[label]
        live_tr(out, job=job)
        return {"job": job, "label": label}
    monkeypatch.setattr(run_suite, "sha256", sha)
    monkeypatch.setattr(run_suite.e2e, "run_case", fake_case)
    monkeypatch.setattr(run_suite.e2e, "wait_idle", lambda *a, **k: True)
    monkeypatch.setattr(run_suite.e2e, "exit_on_sigterm", lambda: None)
    monkeypatch.setattr(sys, "argv", ["run_suite.py", "--minutes", "3", "--en", "ja_short", "--data", str(data), "--out", str(out), "--gap", "0", "--no-fail"])
    with pytest.raises(SystemExit):
        run_suite.main()
    assert ts.meeting_of(str(out / "m_11.live_tr.json")) == "meeting_3min"
    assert ts.meeting_of(str(out / "m_22.live_tr.json")) == "meeting_ja_short"
