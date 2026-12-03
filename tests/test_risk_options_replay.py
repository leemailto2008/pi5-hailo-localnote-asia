"""P67：tools/risk_options_replay.py 的冒煙測試 (小資料：live_asr JSON、紀要 markdown、wav)。"""
import json
import os
import sys
import wave

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import risk_options_replay as rr  # noqa: E402


def _write_inputs(tmp_path):
    (tmp_path / "m_1.live_asr.json").write_text(json.dumps({"language": "en", "slices": [
        {"s": 0, "n": 16000, "wraw": "We need the report by the end of the month. Please send it by the end of the month."},
        {"s": 16000, "n": 16000, "wraw": "The first topic is training."},
        {"s": 32000, "n": 16000}]}, ensure_ascii=False), encoding="utf-8")
    (tmp_path / "minutes.md").write_text("## 待辦\n- Clement will send the report by Friday\n"
                                         "- Kevin runs regression tests on 100 units before March 15\n"
                                         "- Kevin runs performance tests on 100 units before March 15\n", encoding="utf-8")
    (tmp_path / "notes.jsonl").write_text(json.dumps({"chunk_notes": ["- Kevin runs regression tests on 100 units before March 15",
                                                                      "- Kevin runs performance tests on 100 units before March 15"]})
                                          + "\n", encoding="utf-8")
    t = np.arange(16000 * 3) / 16000
    pcm = (0.001 * np.sin(2 * np.pi * 220 * t) * 32767).astype("<i2")
    with wave.open(str(tmp_path / "quiet.wav"), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(pcm.tobytes())


def test_load_and_report(tmp_path, capsys, monkeypatch):
    _write_inputs(tmp_path)
    data = rr.Data().load([str(tmp_path)])
    assert len(data.raws) == 2 and len(data.lines) == 3 and len(data.notes) == 1 and len(data.audio) == 1
    monkeypatch.setattr(rr.eg, "speech_seconds", lambda a: 2.0)
    res = rr.report(data, show=3)
    assert res["R1a"]["changed"] == 1 and res["R1b"]["changed"] == 1
    assert res["R3a"]["changed"] == 1 and res["R3b"]["changed"] == 1
    assert res["R4"]["changed"] >= 1
    assert res["R2a"]["changed"] == 1 and res["R2b"]["changed"] == 0      # 2 s / 3 s = 0.67 ≥ 0.3
    out = capsys.readouterr().out
    assert "== 摘要" in out and "R1a" in out


def test_e2e_report_format(tmp_path):
    """tools/e2e/e2e.py 的 e2e_*.json：summary (markdown)、summary_raw (長會議是逐段重點 list)。"""
    (tmp_path / "e2e_x.json").write_text(json.dumps({
        "summary": "## 待辦\n| a | b | c |\n- Clement will send the report by Friday",
        "summary_raw": ["- Kevin runs regression tests on 100 units before March 15",
                        "- Kevin runs performance tests on 100 units before March 15"]}, ensure_ascii=False), encoding="utf-8")
    d = rr.Data().load([str(tmp_path)])
    assert [l for _s, l in d.lines] == ["- Clement will send the report by Friday"] and len(d.notes) == 1
    assert d.notes[0][0].endswith("e2e_x.json:summary_raw")


def test_options_do_not_leak_env(tmp_path):
    _write_inputs(tmp_path)
    before = {k: os.environ.get(k) for k in rr.ALL_ENV}
    rr.report(rr.Data().load([str(tmp_path)]), show=0)
    assert {k: os.environ.get(k) for k in rr.ALL_ENV} == before


def test_main_json_and_paths_use_slash(tmp_path):
    _write_inputs(tmp_path)
    out = tmp_path / "o.json"
    assert rr.main([str(tmp_path), "--json", str(out), "--show", "0"]) == 0
    d = json.loads(out.read_text(encoding="utf-8"))
    assert set(d) == set(rr.OPTIONS) and all("\\\\" not in e["src"] for r in d.values() for e in r["examples"])
