"""P166c（2026-12-12 localnote@mac）：e2e_<label>.json 多記一欄 fixture (檔名去掉副檔名，不記路徑)；
translate_score.py、rescore_case.py 找「是哪一份 fixture」時先看這欄 (共用 fixture_lookup.py)，沒有這欄的舊報告照原本的找法。
環境變數：PI5_* 清掉。
"""
import builtins
import json
import os
import types

import pytest

import e2e
import fixture_lookup as fl
import rescore_case as rc
import translate_score as ts

FIX = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "e2e", "fixtures")
JOB = "m_1765500001"


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for k in list(os.environ):
        if k.startswith("PI5_"):
            monkeypatch.delenv(k)


def fx(name):
    with open(os.path.join(FIX, f"meeting_{name}.json"), encoding="utf-8") as f:
        return json.load(f)


def text(name):
    return "".join(t for _, t in fx(name)["lines"])


def put(p, d):
    p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    return str(p)


def e2e_json(d, name="run", **kw):
    return put(d / f"e2e_{name}.json", {"label": name, "job": JOB, **kw})


def suite(d, path, job=JOB):
    put(d / "suite.json", {"cases": [{"fixture": path, "result": {"job": job}}]})


def live_tr(d, zh=None):
    zh = zh or [t for _, t in fx("zh_short")["lines"]]
    return put(d / f"{JOB}.live_tr.json", {"segments": [{"src": "x" * 20, "out": o, "target": "zh"} for o in zh]})


# ---------- e2e.py 寫出的欄位

@pytest.mark.parametrize("path,want", [
    ("/home/pi/x/tools/e2e/fixtures/meeting_ja_short.json", "meeting_ja_short"), ("F:\\a b\\fixtures\\meeting_3min.json", "meeting_3min"),
    ("F:\\a/b\\fleurs_ko.40.json", "fleurs_ko.40"), ("meeting_en_long.json", "meeting_en_long"), ("gs3.txt", "gs3.txt"), ("a/粵語.json", "粵語"),
])
def test_name_of(path, want):
    assert fl.name_of(path) == want


@pytest.mark.parametrize("label", ["run", "ja_fix"])
def test_run_case_writes_fixture(monkeypatch, tmp_path, label):
    """實際跑 run_case (錄音、API、mon.py 都換成假的)，看寫出的 json。"""
    real_open = builtins.open
    tmp = {"/tmp/mon.stop": tmp_path / "mon.stop"}
    monkeypatch.setattr(e2e, "open", lambda p, *a, **k: real_open(tmp.get(p, p), *a, **k), raising=False)
    monkeypatch.setattr(e2e, "FORCE", str(tmp_path / "force"))
    monkeypatch.setattr(e2e, "OWN_JOBS", str(tmp_path / "jobs"))
    monkeypatch.setattr(e2e, "STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setattr(e2e, "sh", lambda c, *a, **k: "0" if c.startswith("ffprobe") else "")
    clock = iter(range(0, 100000, 10))
    monkeypatch.setattr(e2e, "time", types.SimpleNamespace(time=lambda: next(clock), sleep=lambda s: None))
    status = {"state": "done", "transcript": text("ja_short"), "metrics": {}}
    monkeypatch.setattr(e2e, "api", lambda p, *a, **k: {"job": JOB} if p == "/api/record" else {"state": "done"})
    monkeypatch.setattr(e2e, "api_retry", lambda p, *a, **k: status)
    monkeypatch.setattr(e2e, "someone_else_using", lambda *a, **k: False)
    monkeypatch.setattr(e2e, "box_glossary", lambda *a, **k: [])
    monkeypatch.setattr(e2e, "_resources", lambda *a, **k: {})

    def popen(cmd, **k):
        with real_open(cmd[-1], "w", encoding="utf-8") as f:
            f.write('{"head": 1}\n{"t": 1}\n')
        return types.SimpleNamespace(wait=lambda timeout=None: 0)
    monkeypatch.setattr(e2e.subprocess, "Popen", popen)
    path = os.path.join(FIX, "meeting_ja_short.json")
    res = e2e.run_case(str(tmp_path / "x.wav"), path, label, bypass_summary=True, out_dir=str(tmp_path), feed_file=True)
    with real_open(tmp_path / f"e2e_{label}.json", encoding="utf-8") as f:
        saved = json.load(f)
    assert res["fixture"] == saved["fixture"] == "meeting_ja_short"
    assert os.path.dirname(path) not in json.dumps(saved, ensure_ascii=False)
    for k in ("label", "job", "state", "route", "minutes", "metrics", "transcript_eval", "glossary_terms", "transcript", "summary"):
        assert k in saved          # 既有欄位照舊


# ---------- translate_score

def test_field_first(tmp_path):
    live_tr(tmp_path)
    e2e_json(tmp_path, fixture="meeting_3min", minutes=fx("ja_short")["minutes"])
    assert ts.meeting_of(str(tmp_path / f"{JOB}.live_tr.json")) == "meeting_3min"


@pytest.mark.parametrize("name,short", [("meeting_ja_short", True), ("meeting_yue_talk", False), ("fleurs_ko_40", False), ("gs3", False)])
def test_field_not_in_repo_is_another_meeting(tmp_path, capsys, name, short):
    """這欄寫的不是 short 那一組 (也可能不在 repo 的 fixtures 裡)：知道是別場會議。"""
    live_tr(tmp_path)
    e2e_json(tmp_path, fixture=name)
    assert ts.main([str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert (f"不是 short 那場會議（fixture={name}）" in out) == (not short) and ("100.0% (19/19)" in out) == short


def test_field_over_wav_and_label(tmp_path):
    live_tr(tmp_path)
    e2e_json(tmp_path, "3min", fixture="meeting_ja_short", minutes=fx("3min")["minutes"], route={"record": "file:/d/meeting_3min.wav"})
    assert ts.meeting_of(str(tmp_path / f"{JOB}.live_tr.json")) == "meeting_ja_short"


def test_conflict_with_suite(tmp_path, capsys):
    live_tr(tmp_path)
    e2e_json(tmp_path, fixture="meeting_ja_short")
    suite(tmp_path, "/x/meeting_3min.json")
    ts.main([str(tmp_path)])
    out = capsys.readouterr().out
    note = [x for x in out.splitlines() if "suite.json" in x]
    assert len(note) == 1 and "meeting_ja_short" in note[0] and "meeting_3min" in note[0] and "100.0% (19/19)" in out


@pytest.mark.parametrize("path", ["/x/meeting_ja_short.json", "F:\\x\\meeting_ja_short.json"])
def test_same_as_suite_no_note(tmp_path, capsys, path):
    live_tr(tmp_path)
    e2e_json(tmp_path, fixture="meeting_ja_short")
    suite(tmp_path, path)
    ts.main([str(tmp_path)])
    assert "suite.json" not in capsys.readouterr().out


def test_fixture_option_no_note(tmp_path, capsys):
    live_tr(tmp_path)
    e2e_json(tmp_path, fixture="meeting_3min")
    suite(tmp_path, "/x/meeting_5min.json")
    ts.main([str(tmp_path), "--fixture", os.path.join(FIX, "meeting_zh_short.json")])
    out = capsys.readouterr().out
    assert "suite.json" not in out and "不是 short" not in out


@pytest.mark.parametrize("bad", [None, "", "  ", 5, ["meeting_3min"], {}])
def test_bad_field_is_like_old_report(tmp_path, bad):
    live_tr(tmp_path)
    e2e_json(tmp_path, fixture=bad)
    suite(tmp_path, "/x/meeting_ja_short.json")
    assert ts.meeting_of(str(tmp_path / f"{JOB}.live_tr.json")) == "meeting_ja_short"


@pytest.mark.parametrize("v", ["/home/pi/fixtures/meeting_ja_short.json", "F:\\x\\meeting_ja_short.json", "meeting_ja_short.json"])
def test_field_with_path_accepted(tmp_path, v):
    """人工補的欄位寫成路徑也認得。"""
    live_tr(tmp_path)
    e2e_json(tmp_path, fixture=v)
    assert ts.meeting_of(str(tmp_path / f"{JOB}.live_tr.json")) == "meeting_ja_short"


def test_other_job_field_not_used(tmp_path):
    live_tr(tmp_path)
    put(tmp_path / "e2e_a.json", {"job": "m_9", "fixture": "meeting_3min"})
    assert ts.meeting_of(str(tmp_path / f"{JOB}.live_tr.json")) is None


# ---------- rescore_case

def run(capsys, *args):
    pytest.importorskip("cn2an")
    code = rc.main([str(a) for a in args])
    c = capsys.readouterr()
    return code, c.out, c.err


def test_rescore_field_first(tmp_path, capsys):
    """ja_fix 這種 label 對不上、cer 也和存的不同的場次：有 fixture 欄就算得出來。"""
    e2e_json(tmp_path, "ja_fix", fixture="meeting_ja_short", transcript=text("ja_short")[:-3], transcript_eval={"cer": 0.9, "ref_chars": 1})
    code, out, err = run(capsys, tmp_path)
    assert code == 0 and "meeting_ja_short" in out and "不知道是哪一份" not in err


def test_rescore_old_report_still_skipped(tmp_path, capsys):
    e2e_json(tmp_path, "ja_fix", transcript=text("ja_short")[:-3], transcript_eval={"cer": 0.9, "ref_chars": 1})
    code, out, err = run(capsys, tmp_path)
    assert code == 1 and "不知道是哪一份 fixture" in err


def test_rescore_conflict_note(tmp_path, capsys):
    e2e_json(tmp_path, fixture="meeting_ja_short", transcript=text("ja_short"))
    suite(tmp_path, "/x/meeting_3min.json")
    code, out, _ = run(capsys, tmp_path)
    note = [x for x in out.splitlines() if "suite.json" in x]
    assert code == 0 and len(note) == 1 and "meeting_ja_short" in note[0] and "meeting_3min" in note[0]


def test_rescore_unknown_field_not_guessed(tmp_path, capsys):
    """這欄寫的 fixture 找不到：不改用 suite／label 猜，講出是哪一份、請用 --fixtures；指定資料夾之後就算得出來。"""
    d, other = tmp_path / "r", tmp_path / "fl"
    d.mkdir()
    other.mkdir()
    e2e_json(d, "ja_short", fixture="fleurs_ja_40", minutes=fx("ja_short")["minutes"], transcript=text("ja_short"))
    suite(d, "/x/meeting_ja_short.json")
    code, _, err = run(capsys, d)
    assert code == 1 and "fleurs_ja_40" in err and "--fixtures" in err
    put(other / "fleurs_ja_40.json", {"lang": "ja", "lines": fx("ja_short")["lines"], "minutes": 1})
    code, out, _ = run(capsys, d, "--fixtures", other)
    assert code == 0 and "fleurs_ja_40" in out


def test_rescore_old_report_does_not_use_wav(tmp_path, capsys):
    """舊報告照 P167 的找法 (suite → label＋minutes → 重算比對)，不多看 wav 檔名。"""
    e2e_json(tmp_path, "ja_fix", route={"record": "file:/d/meeting_ja_short.wav"}, transcript="あ", transcript_eval={"cer": 0.9, "ref_chars": 1})
    assert run(capsys, tmp_path)[0] == 1


# ---------- 沒有這欄：和 base 的兩支程式逐項相同

def _old_meeting_of(folder, job):
    """P166b 的 meeting_of (3c0583c)。"""
    cases = ts._report(os.path.join(folder, "suite.json")).get("cases")
    for c in cases if isinstance(cases, list) else []:
        if isinstance(c, dict) and isinstance(c.get("result"), dict) and c["result"].get("job") == job:
            name = _old_stem(c.get("fixture"), ".json")
            if name:
                return name
    for n in sorted(os.listdir(folder)):
        if n.startswith("e2e_") and n.endswith(".json"):
            d = ts._report(os.path.join(folder, n))
            if d.get("job") != job:
                continue
            record = (d.get("route") or {}).get("record") if isinstance(d.get("route"), dict) else None
            name = _old_stem(record, ".wav") if isinstance(record, str) and record.startswith("file:") else None
            if name:
                return name
            name = _old_stem(f"meeting_{d.get('label')}.json", ".json")
            if name and d.get("minutes") == ts._report(os.path.join(FIX, name + ".json")).get("minutes"):
                return name
    return None


def _old_stem(v, ext):
    import re
    name = re.split(r"[/\\]", v)[-1] if isinstance(v, str) else ""
    if not re.fullmatch(r"meeting_\w+" + re.escape(ext), name):
        return None
    return name[:-len(ext)] if os.path.isfile(os.path.join(FIX, name[:-len(ext)] + ".json")) else None


def test_old_reports_same_as_p166b(tmp_path):
    n = 0
    for s in (None, "/x/meeting_ja_short.json", "F:\\x\\meeting_3min.json", "/x/gs3.json", "/x/meeting_nope.json", 5):
        for rec in (None, "file:/d/meeting_5min.wav", "file:C:\\d\\meeting_5min.wav", "file:/d/gs3.wav", "file:/d/meeting_nope.wav", "usb.monitor"):
            for label, mins in (("ja_short", fx("ja_short")["minutes"]), ("ja_short", 99), ("run", 3), ("../x", 1), (None, None), (7, 1)):
                for job in (JOB, "m_2"):
                    d = tmp_path / str(n)
                    d.mkdir()
                    live_tr(d, ["好"])
                    if s is not None:
                        suite(d, s, job)
                    put(d / "e2e_a.json", {"label": label, "job": JOB, "minutes": mins, "route": {"record": rec}})
                    assert ts.meeting_of(str(d / f"{JOB}.live_tr.json")) == _old_meeting_of(str(d), JOB), (s, rec, label, job)
                    n += 1
    assert n > 400
