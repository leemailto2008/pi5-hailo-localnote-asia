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


# ---------- P79：STT 原始輸出照 PC 的 r1_ab.py 掃 (raws／raw_text／wraw／raw，任何深度，去重) ----------
def test_stt_scan_all_keys_and_depths(tmp_path):
    (tmp_path / "results" / "reslice").mkdir(parents=True)
    # 切片重放結果：raws 是 list、放在很深的巢狀裡 (只出現在這裡的片)
    (tmp_path / "results" / "reslice" / "split_replay.json").write_text(json.dumps(
        {"runs": [{"meta": {"arm": "a"}, "out": {"slices": [{"raws": ["only in raws A.", "only in raws B."]}]}}]}),
        encoding="utf-8")
    # FLEURS 評估 jsonl：每行的 raw
    (tmp_path / "fleurs_eval.jsonl").write_text(
        json.dumps({"id": 1, "raw": "only in jsonl raw."}) + "\n\n" + json.dumps({"id": 2, "raw": ["list raw 1", "  list raw 2  "]}) + "\n",
        encoding="utf-8")
    # live_whisper：slices[].wraw；同一片也出現在別的檔 (去重)
    (tmp_path / "m_1.live_whisper.json").write_text(json.dumps({"slices": [{"s": 0, "n": 1, "wraw": "only in raws A."},
                                                                          {"s": 1, "n": 1, "wraw": "wraw piece."}]}), encoding="utf-8")
    # engine 結果：raw_text；不在這 4 個 key 底下的字串不收
    (tmp_path / "engine_dump.json").write_text(json.dumps({"result": {"raw_text": "raw_text piece.", "text": "not raw"},
                                                           "note": "not raw either"}), encoding="utf-8")
    d = rr.Data().load([str(tmp_path)])
    got = sorted(t for _s, t, _l in d.raws)
    assert got == sorted(["only in raws A.", "only in raws B.", "only in jsonl raw.", "list raw 1", "list raw 2", "wraw piece.",
                          "raw_text piece."])
    # 重複的那片算給先讀到的檔 (依檔名排序：m_1.live_whisper.json 的 wraw 比 results/ 的 raws 先)
    assert d.raw_dups == 1 and d.raw_by_key == {"raws": 1, "raw": 3, "wraw": 2, "raw_text": 1}


def test_stt_scan_skips_broken_files(tmp_path, capsys):
    (tmp_path / "bad.json").write_text("{not json", encoding="utf-8")
    (tmp_path / "bad.jsonl").write_bytes(b'{"raw": "ok line"}\n\xff\xfe broken \n')
    (tmp_path / "latin1.json").write_bytes('{"raw": "caf\xe9"}'.encode("latin-1"))
    (tmp_path / "good.json").write_text(json.dumps({"raw": "good piece."}), encoding="utf-8")
    d = rr.Data().load([str(tmp_path)])
    assert "good piece." in [t for _s, t, _l in d.raws]
    assert "café" not in [t for _s, t, _l in d.raws]
    out = capsys.readouterr().out
    assert "bad.json" in out and "latin1.json" in out


def test_stt_strings_matches_postproc_diff_rule():
    """postproc_diff.py 的 strings()：只收 KEYS 底下的字串；KEYS 底下的 dict 裡別的 key 不算。"""
    obj = {"raws": [{"text": "x"}, "a"], "raw": {"raw": "b", "meta": "c"}, "other": {"wraw": ["d", ["e"]]}, "text": "f"}
    assert sorted(t for _k, t in rr.stt_strings(obj)) == ["a", "b", "d", "e"]


def test_r1_counts_hidden_pieces_and_baseline_all_off(tmp_path, monkeypatch):
    """只出現在 raws 的片也進 R1；基準明確關掉 R2b、R3a (PC 8632c8b)。"""
    (tmp_path / "x.json").write_text(json.dumps({"deep": {"raws": [
        "We need the report by the end of the month. Please send it by the end of the month."]}}), encoding="utf-8")
    monkeypatch.setenv("PI5_WHISPER_QUIET_MIN_SPEECH_RATIO", "0.9")
    res = rr.report(rr.Data().load([str(tmp_path)]), show=0)
    assert res["R1a"]["units"] == 1 and res["R1a"]["changed"] == 1
    with rr.option_env({}):
        assert os.environ["PI5_WHISPER_QUIET_MIN_SPEECH_RATIO"] == "0" and os.environ["PI5_SUMMARY_EN_OWNER_NAMES"] == "0"
    assert os.environ["PI5_WHISPER_QUIET_MIN_SPEECH_RATIO"] == "0.9"
