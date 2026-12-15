"""P188：tools/e2e/engine_audit.py 的測試 (合成資料；未用真實資料驗證；未在 Windows／Pi 驗證)。"""
import json
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools", "e2e"))
import engine_audit as ea  # noqa: E402

PC229 = ("Qwen3-ASR-0.6B（antirez/qwen-asr，CPU 2 執行緒；即時切片） 246 段、"
         "faster-whisper small int8（CPU，beam 1） 8 段")
QWEN = "Qwen3-ASR-0.6B（antirez/qwen-asr，CPU 2 執行緒；即時切片）"
SKIP = "略過（Qwen3-ASR 這片失敗，NPU 不能用；錄音中不改用 CPU 辨識）"
HAILO = "Hailo-10H Whisper-Small（NPU；Qwen3-ASR 這片失敗）"


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    for k in list(os.environ):
        if k.startswith("PI5_"):
            monkeypatch.delenv(k)


def _w(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False), encoding="utf-8")


def _m(engine, live="qwen06", lang="ar", src="bluetooth"):
    return {"metrics": {"stt_engine": engine, "live_asr": live, "asr_language": lang, "record_source": src}}


def _one(tmp_path, data, name="e2e_a.json"):
    _w(tmp_path / name, data)
    res = ea.audit([str(tmp_path)])
    assert len(res["files"]) == 1
    return res["files"][0]


def test_split_incident_string():
    assert ea.split_engines(PC229) == [(QWEN.replace("）", "）"), 246), ("faster-whisper small int8（CPU，beam 1）", 8)]


def test_incident_is_error(tmp_path):
    r = _one(tmp_path, _m(PC229))
    assert r["counts"]["qwen"] == 246 and r["counts"]["cpu"] == 8
    assert r["verdict"] == "錯"


def test_qwen_only_ok(tmp_path):
    r = _one(tmp_path, _m(QWEN))
    assert r["verdict"] == "正常" and r["counts"]["qwen"] == 1 and r["counts"]["cpu"] == 0   # 單一引擎沒寫段數 → 記 1


def test_qwen_plus_skip_is_warning(tmp_path):
    r = _one(tmp_path, _m(f"{QWEN} 240 段、{SKIP} 6 段"))
    assert r["verdict"] == "提醒" and r["counts"]["skip"] == 6 and r["counts"]["cpu"] == 0


def test_npu_fallback_label_not_counted_as_qwen_or_cpu(tmp_path):
    r = _one(tmp_path, _m(f"{QWEN} 240 段、{HAILO} 3 段"))
    assert r["counts"]["npu"] == 3 and r["counts"]["qwen"] == 240 and r["verdict"] == "正常"


def test_whisper_live_with_cpu_is_listed_not_error(tmp_path):
    r = _one(tmp_path, _m("Hailo-10H Whisper-Small（NPU） 20 段、faster-whisper small int8（CPU，beam 1） 2 段", live="whisper"))
    assert r["verdict"] == "列出" and r["counts"]["cpu"] == 2
    assert ea.main([str(tmp_path), "--strict"]) == 0


def test_old_string_without_skip(tmp_path):
    r = _one(tmp_path, _m("SenseVoiceSmall int8（sherpa-onnx，CPU 2 執行緒，語言 auto，ITN；即時切片） 100 段、faster-whisper small int8（CPU，beam 1） 1 段", live="sensevoice"))
    assert r["counts"]["sensevoice"] == 100 and r["counts"]["cpu"] == 1 and r["verdict"] == "錯"


def test_single_cpu_engine_whisper_no_count(tmp_path):
    r = _one(tmp_path, _m("faster-whisper small int8（CPU，beam 1）", live="whisper"))
    assert r["counts"]["cpu"] == 1 and r["verdict"] == "列出"


def test_status_json_scanned_and_top_level_field(tmp_path):
    _w(tmp_path / "status_x.json", {"stt_engine": PC229, "live_asr": "qwen17"})
    res = ea.audit([str(tmp_path)])
    assert res["files"][0]["verdict"] == "錯"


@pytest.mark.parametrize("content,reason", [("{bad", "bad_json"), ("", "bad_json"), ("[1]", "not_object"),
                                            ('{"transcript": "x"}', "no_metrics"), ('{"metrics": {}}', "no_stt_engine"),
                                            ('{"metrics": {"stt_engine": 5}}', "no_stt_engine"),
                                            ('{"metrics": {"stt_engine": "  "}}', "no_stt_engine")],
                         ids=["bad", "empty", "list", "nometrics", "empty_metrics", "int", "blank"])
def test_skipped_files(tmp_path, content, reason):
    _w(tmp_path / "e2e_b.json", content)
    res = ea.audit([str(tmp_path)])
    assert res["files"] == [] and res["skipped"] == {reason: 1}
    assert ea.main([str(tmp_path), "--strict"]) == 0


def test_pt_tmp_excluded(tmp_path):
    _w(tmp_path / "pt_tmp_run" / "e2e_c.json", _m(PC229))
    _w(tmp_path / "ok" / "e2e_c.json", _m(QWEN))
    res = ea.audit([str(tmp_path)])
    assert [r["file"].split("/", 1)[1] for r in res["files"]] == ["ok/e2e_c.json"]


def test_missing_root(tmp_path, capsys):
    assert ea.main([str(tmp_path / "nope")]) == 0
    cap = capsys.readouterr()
    assert "根目錄不存在" in cap.err and "合計 (0 份)" in cap.out


def test_json_output(tmp_path, capsys):
    _w(tmp_path / "e2e_d.json", _m(PC229))
    out = tmp_path / "o.json"
    assert ea.main([str(tmp_path), "--json", str(out)]) == 0
    d = json.loads(out.read_text(encoding="utf-8"))
    assert d["tally"]["錯"] == 1 and d["files"][0]["engines"][1]["category"] == "cpu"
    assert "| 檔案 | 即時引擎設定 | 語系 | 收音 | 各類段數 | 判定 |" in capsys.readouterr().out


@pytest.mark.parametrize("engine,live,rc", [(PC229, "qwen06", 1), (PC229, "qwen17", 1), (PC229, "whisper", 0),
                                            (f"{QWEN} 5 段、{SKIP} 1 段", "qwen06", 0), (QWEN, "qwen06", 0)],
                         ids=["qwen06", "qwen17", "whisper", "skip", "clean"])
def test_strict_exit_code(tmp_path, engine, live, rc, capsys):
    _w(tmp_path / "e2e_e.json", _m(engine, live=live))
    assert ea.main([str(tmp_path)]) == 0
    assert ea.main([str(tmp_path), "--strict"]) == rc


# ---- P188 補測試 (mac dr 抽查：3 個漏掉的 mutant) ----
@pytest.mark.parametrize("live", ["qwen06", "sensevoice"], ids=["qwen06", "sensevoice"])
def test_cpu_and_skip_together_is_error(tmp_path, live):
    """CPU 辨識和略過同時出現：錯優先於提醒。"""
    r = _one(tmp_path, _m(f"{QWEN} 200 段、{SKIP} 6 段、faster-whisper small int8（CPU，beam 1） 3 段", live=live))
    assert r["counts"]["skip"] == 6 and r["counts"]["cpu"] == 3
    assert r["verdict"] == "錯"
    assert ea.main([str(tmp_path), "--strict"]) == 1


def test_bom_json_parsed(tmp_path):
    p = tmp_path / "e2e_bom.json"
    p.write_bytes(b"\xef\xbb\xbf" + json.dumps(_m(PC229), ensure_ascii=False).encode("utf-8"))
    res = ea.audit([str(tmp_path)])
    assert res["skipped"] == {} and len(res["files"]) == 1 and res["files"][0]["verdict"] == "錯"


@pytest.mark.parametrize("live", [" Qwen06 ", "QWEN17", "\tSenseVoice\n"], ids=["qwen06", "qwen17", "sensevoice"])
def test_live_asr_case_and_space_normalized(tmp_path, live):
    assert _one(tmp_path, _m(PC229, live=live))["verdict"] == "錯"
    assert ea.judge(live, {"cpu": 1, "skip": 0})[0] == "錯"
