"""P169（2026-12-12 localnote@mac）：tools/p169_replay.py (給 PC 比 P149b 修正前後) 本身能跑。只用 tmp_path 的合成資料。"""
import json
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import meeting_minutes as mm  # noqa: E402
import p169_replay as pr  # noqa: E402

THRESHOLD = pr.SELF_TEST["threshold.txt"]
GLUE = pr.SELF_TEST["glue.txt"]


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    for k in list(os.environ):
        if k.startswith("PI5_"):
            monkeypatch.delenv(k)
    try:
        pr.old_source()
    except SystemExit as e:          # engine.py 之後又改過：這支一次性的腳本改用 --old-rev，測試不再適用
        pytest.skip(str(e))


def test_new_is_what_meeting_minutes_does():
    for t in [THRESHOLD, GLUE, "加裝十0只警示燈，第1三個議題", "We will review the plans，好好好好好加裝十0支燈，", "", "好。"]:
        assert pr.whole_new(t) == mm.fix_meeting_terms(t)


def test_old_behaviour_reproduced():
    old, mid = pr.load_old()
    assert pr.whole_old(old, THRESHOLD) == "We will review the plans, 好面試由許經理主持, 持." and mid[0] is True
    assert "小時，李協理" in pr.whole_old(old, GLUE)


def put(p, d):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(d if isinstance(d, str) else json.dumps(d, ensure_ascii=False), encoding="utf-8")


def test_all_kinds(tmp_path, capsys):
    put(tmp_path / "a" / "x.live_whisper.json", {"slices": [{"wraw": THRESHOLD}, {"wraw": "好"}]})
    put(tmp_path / "a" / "x.live_asr.json", {"slices": [{"src": "sv", "text": "We will review the plans，"}, {"src": "sv", "text": "好面試由許經理主，持"}]})
    put(tmp_path / "e2e_x.json", {"transcript": GLUE, "summary": THRESHOLD})
    put(tmp_path / "m_1.live_tr.json", {"segments": [{"src": THRESHOLD, "out": "x"}, {"src": THRESHOLD, "out": None}]})
    put(tmp_path / "bad.json", "{")
    put(tmp_path / "t.txt", "好。\n" + GLUE + "\n")
    put(tmp_path / "x.py", THRESHOLD)
    o = tmp_path / "o.out"
    assert pr.main([str(tmp_path), "--json", str(o)]) == 0
    cap = capsys.readouterr()
    d = json.loads(o.read_text(encoding="utf-8"))
    got = {(x["kind"], os.path.basename(x["file"]), x["why"]) for x in d["diffs"]}
    assert {("片", "x.live_whisper.json", "門檻"), ("稿", "e2e_x.json", "補標點"), ("段", "m_1.live_tr.json", "門檻"), ("稿", "t.txt", "補標點")} <= got
    assert d["stat"]["段"]["n"] == 1 and d["stat"]["整場"]["n"] == 2          # 相同的 src 只算一次
    assert "bad.json" in cap.err
    assert "review the plans" not in cap.out and "old" not in d["diffs"][0] and "\\" not in d["diffs"][0]["file"]


def test_show_text(tmp_path, capsys):
    put(tmp_path / "t.txt", THRESHOLD)
    pr.main([str(tmp_path), "--show-text"])
    out = capsys.readouterr().out
    assert "改前：…We will review the plans, 好" in out and "改後：…We will review the plans，好" in out


def test_prefix(tmp_path):
    slices = [{"src": "sv", "text": f"第{k}片的內容"} for k in range(10)]
    put(tmp_path / "x.live_asr.json", {"slices": slices})
    stat, diffs = pr.run([str(tmp_path)], prefix=4)
    assert stat["整場"]["n"] == 3 and diffs == []           # 整場、前 4 片、前 8 片


def test_self_test(capsys):
    assert pr.main(["--self-test"]) == 0
    assert "self-test OK" in capsys.readouterr().out
