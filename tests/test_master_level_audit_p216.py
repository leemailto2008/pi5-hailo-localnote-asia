"""P216 (PC 編號 P215)：tools/e2e/master_level_audit.py — 母帶音量／底噪／固定音／開頭靜音／削波／零值空洞。

- 量測 (measure) 直接餵 numpy 合成音，預期值在測試裡自己算 (RMS dBFS、頻譜峰值、靜音長度、削波比例、零值段)。
- 解碼：合成音寫成 wav (tmp_path) 再經 ffmpeg 給工具；沒有 ffmpeg 時這些測試 skip (Mac 驗收時把 /opt/homebrew/bin 加進 PATH 跑過)。
- 名稱解析：舊母帶檔名、master.ogg 旁的 e2e json 逐條測 (不需要 ffmpeg，用假的 decoder)。
- 只用合成音，未用真實資料驗證；未在 Windows／Pi 驗證。
"""
import json
import math
import os
import shutil
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np
import pytest

import master_level_audit as mla
import engine_matrix

TOOL = Path(__file__).resolve().parent.parent / "tools" / "e2e" / "master_level_audit.py"
FFMPEG = shutil.which("ffmpeg")
need_ffmpeg = pytest.mark.skipif(FFMPEG is None, reason="沒有 ffmpeg (PATH 裡找不到)")
R = 16000


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for k in list(os.environ):
        if k.startswith("PI5_"):
            monkeypatch.delenv(k, raising=False)


# ---------------------------------------------------------------- 合成音工具

def tone(f, amp, secs, rate=R, phase=0.0):
    t = np.arange(int(round(secs * rate))) / rate
    return amp * np.sin(2 * np.pi * f * t + phase)


def db_rms(x):
    p = float(np.mean(np.asarray(x, float) ** 2))
    return 10 * math.log10(p) if p > 0 else -120.0


def write_wav(path, x, rate=R, channels=1):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    a = np.asarray(x, float)
    pcm = np.clip(np.round(a * 32767), -32768, 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm.tobytes())
    return path


def q16(x):
    """寫進 16-bit wav 再讀回來的值 (ffmpeg f32le 是 整數/32768)。"""
    return np.clip(np.round(np.asarray(x, float) * 32767), -32768, 32767) / 32768


def fake_decoder(x=None):
    arr = np.zeros(R) if x is None else x
    return lambda p, ff: arr


def run_tool(args, env_extra=None, **kw):
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    env.pop("PI5_STATE_DIR", None)
    if env_extra:
        env.update(env_extra)
    return subprocess.run([sys.executable, str(TOOL), *map(str, args)], capture_output=True, encoding="utf-8",
                          env=env, timeout=120, **kw)


# ---------------------------------------------------------------- measure：音量

@pytest.mark.parametrize("amp", [1.0, 0.5, 0.1, 0.01, 0.0056], ids=["a1", "a05", "a01", "a001", "a0056"])
def test_overall_sine_dbfs(amp):
    x = tone(1000, amp, 3.0)
    assert mla.measure(x)["overall_dbfs"] == pytest.approx(20 * math.log10(amp / math.sqrt(2)), abs=0.01)


def test_full_scale_square_is_zero_dbfs():
    x = np.where(tone(100, 1.0, 1.0) >= 0, 1.0, -1.0)
    assert mla.measure(x)["overall_dbfs"] == pytest.approx(0.0, abs=0.01)


def test_seg5_median_and_p10():
    amps = [0.5, 0.05, 0.2, 0.01, 0.1]                       # 5 段，每段 5 秒
    x = np.concatenate([tone(500, a, 5.0) for a in amps] + [tone(500, 0.9, 2.0)])   # 結尾 2 秒不滿一段，不算
    seg_db = np.array([20 * math.log10(a / math.sqrt(2)) for a in amps])
    m = mla.measure(x)
    assert m["seg5_median_dbfs"] == pytest.approx(float(np.median(seg_db)), abs=0.01)
    assert m["seg5_p10_dbfs"] == pytest.approx(float(np.percentile(seg_db, 10)), abs=0.01)


def test_seg5_short_file_is_one_segment():
    x = tone(500, 0.3, 2.0)
    m = mla.measure(x)
    assert m["seg5_median_dbfs"] == m["seg5_p10_dbfs"] == pytest.approx(db_rms(x), abs=0.01)


def test_all_zero_uses_floor_and_no_noise_floor():
    m = mla.measure(np.zeros(R * 3))
    assert m["overall_dbfs"] == m["seg5_median_dbfs"] == -120.0
    assert m["noise_floor_dbfs"] is None and m["noise_peaks_hz"] == []
    assert m["speech_found"] is False and m["leading_silence_s"] == 3.0
    assert m["zero_gaps"] == 1 and m["zero_gap_s"] == 3.0


def test_empty_input():
    m = mla.measure(np.zeros(0))
    assert m["duration_s"] == 0 and m["overall_dbfs"] is None and m["clip_ratio"] is None


# ---------------------------------------------------------------- measure：底噪、固定音

def _speechy(secs, amp=0.3, seed=1):
    rng = np.random.default_rng(seed)
    t = np.arange(int(secs * R)) / R
    env = 0.6 + 0.4 * np.sin(2 * np.pi * 3 * t)
    return amp * env * sum(np.sin(2 * np.pi * f * t + rng.uniform(0, 6.28)) for f in (220, 340, 610)) / 3


def test_noise_floor_270hz_hum():
    """藍牙耳麥那種：一直有 270 Hz 小音，中間有語音。底噪＝最安靜 10% 0.1 秒框的平均功率。"""
    hum = tone(270, 0.02, 20.0)
    x = hum.copy()
    x[R * 3:R * 15] += _speechy(12)
    m = mla.measure(x)
    fr = x[: len(x) // 1600 * 1600].reshape(-1, 1600)
    p = np.mean(fr ** 2, axis=1)
    k = math.ceil(len(p) * 0.1)
    assert m["noise_floor_dbfs"] == pytest.approx(10 * math.log10(np.mean(np.sort(p)[:k])), abs=0.01)
    assert m["noise_floor_dbfs"] == pytest.approx(20 * math.log10(0.02 / math.sqrt(2)), abs=0.1)
    assert m["noise_peaks_hz"][0] == 270.0


def test_noise_peaks_bt_like_1k_2k():
    """已存藍牙母帶最安靜段最強 1 kHz／2 kHz：三個固定音由強到弱。"""
    rng = np.random.default_rng(7)
    n = tone(1000, 0.01, 10) + tone(2000, 0.006, 10) + tone(3500, 0.003, 10) + rng.normal(0, 0.0003, R * 10)
    m = mla.measure(n)
    assert m["noise_peaks_hz"] == [1000.0, 2000.0, 3500.0]


def test_noise_peaks_exclude_below_40hz():
    x = tone(20, 0.05, 5) + tone(30, 0.05, 5) + tone(270, 0.01, 5)
    m = mla.measure(x)
    assert all(f >= 40 for f in m["noise_peaks_hz"])
    assert 270.0 in m["noise_peaks_hz"]


def test_noise_floor_excludes_digital_zero_frames():
    x = tone(270, 0.01, 10.0)
    x[R * 2:R * 5] = 0                                       # 3 秒零值空洞：不是底噪
    m = mla.measure(x)
    assert m["noise_floor_dbfs"] == pytest.approx(20 * math.log10(0.01 / math.sqrt(2)), abs=0.05)
    assert m["zero_gaps"] == 1 and m["zero_gap_s"] == pytest.approx(3.0, abs=0.001)


def test_noise_floor_quietest_frames_sorted():
    """最安靜 10% 是照功率排序取，不是取開頭幾框。"""
    x = np.concatenate([tone(500, 0.3, 5), tone(800, 0.001, 1), tone(500, 0.3, 4)])
    m = mla.measure(x)
    assert m["noise_floor_dbfs"] == pytest.approx(20 * math.log10(0.001 / math.sqrt(2)), abs=0.05)
    assert m["noise_peaks_hz"][0] == 800.0


def test_usb_like_quiet_noise_floor():
    """USB 同樣段落 −95 dBFS 左右：很小的白雜訊。"""
    rng = np.random.default_rng(3)
    x = rng.normal(0, 10 ** (-95 / 20), R * 10)
    x[R * 2:R * 8] += _speechy(6, amp=0.01)
    m = mla.measure(x)
    assert m["noise_floor_dbfs"] == pytest.approx(-95, abs=1.0)


# ---------------------------------------------------------------- measure：開頭靜音

@pytest.mark.parametrize("lead", [0.0, 0.5, 1.5, 4.2], ids=["l0", "l05", "l15", "l42"])
def test_leading_silence_quiet_noise(lead):
    rng = np.random.default_rng(5)
    x = np.concatenate([rng.normal(0, 1e-4, int(lead * R)), _speechy(6)])
    m = mla.measure(x)
    assert m["speech_found"] is True
    assert m["leading_silence_s"] == pytest.approx(lead, abs=0.1)


def test_leading_silence_loud_bt_noise_floor():
    """藍牙底噪 −37 dBFS (比 −50 大)：門檻跟著底噪抬高，底噪本身不算語音。"""
    hum = tone(270, 10 ** (-37 / 20) * math.sqrt(2), 10)      # RMS −37 dBFS
    x = hum.copy()
    sp = _speechy(10 - 2.3, amp=0.6)
    assert db_rms(sp) == pytest.approx(-16, abs=1)            # 藍牙每 5 秒中位 −16 dBFS 左右
    x[int(2.3 * R):] += sp
    m = mla.measure(x)
    assert m["noise_floor_dbfs"] == pytest.approx(-37, abs=0.1)
    assert m["leading_silence_s"] == pytest.approx(2.3, abs=0.1)


def test_leading_silence_ignores_short_click():
    rng = np.random.default_rng(6)
    x = np.concatenate([rng.normal(0, 1e-4, 3 * R), _speechy(5)])
    x[R:R + 1600] = tone(1000, 0.5, 0.1)                      # 1 秒處一個 0.1 秒的喀聲：不到 0.3 秒不算語音
    assert mla.measure(x)["leading_silence_s"] == pytest.approx(3.0, abs=0.1)


def test_no_speech_leading_equals_duration():
    rng = np.random.default_rng(8)
    m = mla.measure(rng.normal(0, 1e-4, R * 4))
    assert m["speech_found"] is False and m["leading_silence_s"] == 4.0


def test_constant_tone_is_speech_from_start():
    m = mla.measure(tone(440, 0.2, 6))
    assert m["speech_found"] is True and m["leading_silence_s"] == 0.0


# ---------------------------------------------------------------- measure：削波、零值

def test_clip_ratio_exact():
    x = tone(300, 0.3, 4.0)
    x[1000:1800] = 1.0
    x[5000:5100] = -0.9995
    x[9000:9050] = 0.998                                      # 不到 0.999 不算
    m = mla.measure(x)
    assert m["clip_ratio"] == pytest.approx(round(900 / len(x), 6))


def test_clip_ratio_clipped_sine_section():
    x = tone(300, 0.2, 5.0)
    x[R:2 * R] = np.clip(tone(300, 1.5, 1.0), -1, 1)
    expected = np.count_nonzero(np.abs(x) >= 0.999) / len(x)
    assert mla.measure(x)["clip_ratio"] == pytest.approx(round(expected, 6))


def test_zero_gaps_threshold_100ms():
    x = tone(300, 0.2, 6.0) + 0.001                            # 加直流，正弦本身不會剛好是 0
    x[R:R + 1599] = 0                                          # 99.9 ms：不算
    x[2 * R:2 * R + 1600] = 0                                  # 100 ms：算
    x[3 * R:3 * R + 4000] = 0                                  # 250 ms
    m = mla.measure(x)
    assert m["zero_gaps"] == 2
    assert m["zero_gap_s"] == pytest.approx((1600 + 4000) / R, abs=0.001)


def test_zero_gap_at_start_and_end():
    x = tone(300, 0.2, 3.0) + 0.001
    x[:2000] = 0
    x[-3000:] = 0
    m = mla.measure(x)
    assert m["zero_gaps"] == 2 and m["zero_gap_s"] == pytest.approx(5000 / R, abs=0.001)


def test_tiny_nonzero_breaks_zero_run():
    x = np.zeros(R)
    x[800] = 1e-9
    m = mla.measure(x)
    assert m["zero_gaps"] == 1 and m["zero_gap_s"] == pytest.approx((R - 801) / R, abs=0.001)


# ---------------------------------------------------------------- 名稱解析：舊母帶檔名

LEGACY = [
    ("20261210_1530_whisper10_bt.ogg", "bluetooth", "master_filename", "whisper", "master_filename_case", "whisper10"),
    ("20261210_153012_en_long_whisper_usb.ogg", "usb", "master_filename", "whisper", "master_filename_case", "en_long_whisper"),
    ("2026-12-10_15-30_sv10_bt.ogg", "bluetooth", "master_filename", "sensevoice", "master_filename_case", "sv10"),
    ("20261210_1530_ja_qwen06_USB.ogg", "usb", "master_filename", "qwen06", "master_filename_case", "ja_qwen06"),
    ("20261210_1530_qwen17-ko_BT.OGG", "bluetooth", "master_filename", "qwen17", "master_filename_case", "qwen17-ko"),
    ("20261210_1530_qwen_bluetooth.ogg", "bluetooth", "master_filename", "qwen", "master_filename_case", "qwen"),
    ("20261210_1530_sensevoice_file.ogg", "other", "master_filename", "sensevoice", "master_filename_case", "sensevoice"),
    ("20261210_1530_whisper_other.ogg", "other", "master_filename", "whisper", "master_filename_case", "whisper"),
    ("20261210_1530_meeting10_bt.ogg", "bluetooth", "master_filename", "unknown", "none", "meeting10"),
    ("20261210_1530_whisper_sv_bt.ogg", "bluetooth", "master_filename", "unknown", "master_filename_case?ambiguous", "whisper_sv"),
    ("20261210_1530_whisper_whisper10_bt.ogg", "bluetooth", "master_filename", "whisper", "master_filename_case", "whisper_whisper10"),
    ("20261210_1530_whisper10_hdmi.ogg", "unknown", "none", "whisper", "master_filename_case", "whisper10_hdmi"),
    ("20261210_1530_whisper10.ogg", "unknown", "none", "whisper", "master_filename_case", "whisper10"),
    ("20261210_1530_bt.ogg", "unknown", "none", "unknown", "none", "bt"),
    ("20261210_1530_mywhisper_bt.ogg", "bluetooth", "master_filename", "unknown", "none", "mywhisper"),
    ("20261210_1530_svx_bt.ogg", "bluetooth", "master_filename", "unknown", "none", "svx"),
    ("whisper10_bt.ogg", "unknown", "none", "unknown", "none", None),
    ("2026121_1530_whisper10_bt.ogg", "unknown", "none", "unknown", "none", None),
    ("20261210_15_whisper10_bt.ogg", "unknown", "none", "unknown", "none", None),
    ("20261210-1530-whisper10-bt.ogg", "unknown", "none", "unknown", "none", None),
]


@pytest.mark.parametrize("name,src,src_from,eng,eng_from,case", LEGACY, ids=[f"L{i:02d}" for i in range(len(LEGACY))])
def test_parse_legacy(name, src, src_from, eng, eng_from, case):
    d = mla.parse_legacy(name)
    assert (d["source"], d["source_from"], d["engine"], d["engine_from"], d["case"]) == (src, src_from, eng, eng_from, case)
    assert d["fixture"] is None and d["fixture_from"] == "none" and d["report"] is None


# ---------------------------------------------------------------- 名稱解析：master.ogg 旁的 e2e json

def _session(tmp_path, reports, sub="run1", suite=None, bom=False):
    d = tmp_path / "res" / sub
    d.mkdir(parents=True, exist_ok=True)
    (d / "master.ogg").write_bytes(b"x")
    for name, data in reports.items():
        text = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False)
        (d / name).write_text(("\ufeff" if bom else "") + text, encoding="utf-8")
    if suite is not None:
        (d / "suite.json").write_text(json.dumps(suite), encoding="utf-8")
    return d


def _one(tmp_path, fixtures=None):
    res = mla.audit([tmp_path / "res"], fixtures=fixtures or (tmp_path / "nofx"), decoder=fake_decoder())
    assert len(res["files"]) == 1, res
    return res["files"][0]


MASTER = [
    ("rs_bluetooth", {"e2e_x.json": {"metrics": {"record_source": "bluetooth", "live_asr": "whisper"}, "fixture": "meeting_ja_short"}},
     ("bluetooth", "metrics.record_source", "whisper", "metrics.live_asr", "meeting_ja_short", "e2e_json")),
    ("rs_case_alias", {"e2e_x.json": {"metrics": {"record_source": "Bluetooth", "live_asr": "SenseVoice"}}},
     ("bluetooth", "metrics.record_source", "sensevoice", "metrics.live_asr", None, "none")),
    ("rs_bt_alias", {"e2e_x.json": {"metrics": {"record_source": "bt", "live_asr": "qwen06"}}},
     ("bluetooth", "metrics.record_source", "qwen06", "metrics.live_asr", None, "none")),
    ("rs_usb", {"e2e_x.json": {"metrics": {"record_source": "usb", "live_asr": "qwen17"}}},
     ("usb", "metrics.record_source", "qwen17", "metrics.live_asr", None, "none")),
    ("rs_other", {"e2e_x.json": {"metrics": {"record_source": "other"}}},
     ("other", "metrics.record_source", "unknown", "none", None, "none")),
    ("rs_unknown_raw", {"e2e_x.json": {"metrics": {"record_source": "HDMI"}}},
     ("hdmi", "metrics.record_source", "unknown", "none", None, "none")),
    ("fname_bt", {"e2e_bt_ja.json": {"metrics": {"live_asr": "whisper"}}},
     ("bluetooth", "e2e_filename", "whisper", "metrics.live_asr", None, "none")),
    ("fname_usb", {"e2e_ja_usb.json": {"metrics": {}}},
     ("usb", "e2e_filename", "unknown", "none", None, "none")),
    ("fname_default", {"e2e_ja.json": {"metrics": {}}},
     ("other", "e2e_filename?default", "unknown", "none", None, "none")),
    ("rs_blank", {"e2e_bt_x.json": {"metrics": {"record_source": "  "}}},
     ("bluetooth", "e2e_filename", "unknown", "none", None, "none")),
    ("chunks_qwen", {"e2e_x.json": {"stt_qwen_chunks": 3, "stt_sv_chunks": 5}},
     ("other", "e2e_filename?default", "qwen", "chunk_counts", None, "none")),
    ("chunks_sv", {"e2e_x.json": {"stt_sv_chunks": 5}},
     ("other", "e2e_filename?default", "sensevoice", "chunk_counts", None, "none")),
    ("chunks_npu", {"e2e_x.json": {"stt_npu_chunks": 2}},
     ("other", "e2e_filename?default", "whisper", "chunk_counts", None, "none")),
    ("fixture_path", {"e2e_x.json": {"fixture": "F:\\fx\\meeting_10min.json"}},
     ("other", "e2e_filename?default", "unknown", "none", "meeting_10min", "e2e_json")),
    ("e2e_plain_name", {"e2e.json": {"metrics": {"record_source": "usb"}}},
     ("usb", "metrics.record_source", "unknown", "none", None, "none")),
    ("no_json", {},
     ("unknown", "none", "unknown", "none", None, "none")),
    ("bad_json", {"e2e_x.json": "{not json"},
     ("unknown", "none", "unknown", "none", None, "none")),
    ("not_object", {"e2e_x.json": "[1, 2]"},
     ("unknown", "none", "unknown", "none", None, "none")),
    ("bad_then_good", {"e2e_a.json": "{", "e2e_b.json": {"metrics": {"record_source": "usb"}}},
     ("usb", "metrics.record_source", "unknown", "none", None, "none")),
    ("other_json_ignored", {"status.json": {"metrics": {"record_source": "usb"}}, "x_e2e.json": {"metrics": {"record_source": "usb"}}},
     ("unknown", "none", "unknown", "none", None, "none")),
    ("conflict", {"e2e_a.json": {"metrics": {"record_source": "usb", "live_asr": "whisper"}, "fixture": "a"},
                  "e2e_b.json": {"metrics": {"record_source": "bluetooth", "live_asr": "whisper"}, "fixture": "b"}},
     ("usb", "metrics.record_source?conflict", "whisper", "metrics.live_asr", "a", "e2e_json?conflict")),
    ("agree", {"e2e_a.json": {"metrics": {"record_source": "usb", "live_asr": "whisper"}},
               "e2e_b.json": {"metrics": {"record_source": "usb", "live_asr": "whisper"}}},
     ("usb", "metrics.record_source", "whisper", "metrics.live_asr", None, "none")),
]


@pytest.mark.parametrize("reports,expect", [m[1:] for m in MASTER], ids=[m[0] for m in MASTER])
def test_parse_master_values(tmp_path, reports, expect):
    _session(tmp_path, reports)
    r = _one(tmp_path)
    got = (r["source"], r["source_from"], r["engine"], r["engine_from"], r["fixture"], r["fixture_from"])
    assert got == expect
    assert r["case"] is None
    assert r["path"].endswith("res/run1/master.ogg") and "\\" not in r["path"]
    assert r["file"] == "res/run1/master.ogg"
    if expect[1] != "none":
        assert r["report"].startswith(r["path"][: -len("master.ogg")]) and r["report"].endswith(".json")


def test_parse_master_bom(tmp_path):
    _session(tmp_path, {"e2e_x.json": {"metrics": {"record_source": "usb", "live_asr": "whisper"}}}, bom=True)
    r = _one(tmp_path)
    assert (r["source"], r["engine"]) == ("usb", "whisper")


def test_parse_master_fixture_via_suite_json(tmp_path):
    fx = tmp_path / "fx"
    fx.mkdir()
    (fx / "meeting_ko_short.json").write_text(json.dumps({"lines": ["안녕"], "lang": "ko"}), encoding="utf-8")
    _session(tmp_path, {"e2e_x.json": {"job": "j1", "metrics": {"record_source": "usb"}}},
             suite={"cases": [{"fixture": "meeting_ko_short.json", "result": {"job": "j1"}}]})
    r = _one(tmp_path, fixtures=fx)
    assert (r["fixture"], r["fixture_from"]) == ("meeting_ko_short", "fixture_lookup")


@pytest.mark.parametrize("reports", [m[1] for m in MASTER if m[1] and m[0] not in ("bad_json", "not_object", "bad_then_good",
                                                                                   "other_json_ignored", "conflict")],
                         ids=[m[0] for m in MASTER if m[1] and m[0] not in ("bad_json", "not_object", "bad_then_good",
                                                                            "other_json_ignored", "conflict")])
def test_master_agrees_with_engine_matrix(tmp_path, reports):
    """收音、引擎和 engine_matrix 判的一樣 (同一份 e2e json)。"""
    d = _session(tmp_path, reports)
    r = _one(tmp_path)
    first = sorted(reports)[0]
    res = json.loads((d / first).read_text(encoding="utf-8"))
    assert r["source"] == engine_matrix.infer_source(res, d / first)
    assert r["engine"] == (engine_matrix.infer_engine(res) or "unknown")


# ---------------------------------------------------------------- 找檔

def _touch(p):
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"x")
    return p


def _files(roots):
    out, skipped, missing, usable = mla.find_files([str(r) for r in roots])
    return sorted(s for _, s in out), skipped, missing, usable


def test_find_files_kinds(tmp_path):
    root = tmp_path / "root"
    _touch(root / "a" / "master.ogg")
    _touch(root / "b" / "MASTER.OGG")
    _touch(root / "c" / "master.wav")
    _touch(root / "c" / "master.mp3")                            # 不收
    _touch(root / "masters" / "20261210_1530_whisper10_bt.ogg")
    _touch(root / "masters_1217" / "x.wav")
    _touch(root / "Masters-old" / "y.ogg")
    _touch(root / "masters" / "sub" / "z.ogg")                   # 不是直接放在 masters* 裡：不收
    _touch(root / "other" / "chunk_001.ogg")                     # 不收
    _touch(root / "mastersx.txt")
    got, _, missing, usable = _files([root])
    assert got == ["root/Masters-old/y.ogg", "root/a/master.ogg", "root/b/MASTER.OGG", "root/c/master.wav",
                   "root/masters/20261210_1530_whisper10_bt.ogg", "root/masters_1217/x.wav"]
    assert missing == [] and usable == 1


@pytest.mark.parametrize("skip", [".git", ".cc_scratch", "__pycache__", "pt_tmp_123", "node_modules"],
                         ids=["git", "cc", "pyc", "pt", "nm"])
def test_find_files_skip_dirs(tmp_path, skip):
    _touch(tmp_path / "r" / skip / "run" / "master.ogg")
    _touch(tmp_path / "r" / skip / "masters" / "a.ogg")
    _touch(tmp_path / "r" / "ok" / "master.ogg")
    got, *_ = _files([tmp_path / "r"])
    assert got == ["r/ok/master.ogg"]


def test_find_files_dedupe_overlap_and_symlink(tmp_path):
    _touch(tmp_path / "r" / "sub" / "master.ogg")
    (tmp_path / "r" / "run2").mkdir()
    try:
        os.symlink(tmp_path / "r" / "sub" / "master.ogg", tmp_path / "r" / "run2" / "master.ogg")
    except (OSError, NotImplementedError):
        pytest.skip("不能建 symlink (Windows 沒權限)")
    got, skipped, *_ = _files([tmp_path / "r", tmp_path / "r" / "sub"])
    assert len(got) == 1
    assert len(skipped["duplicate"]) == 2


def test_find_files_glob_and_missing(tmp_path):
    _touch(tmp_path / "run_a" / "master.ogg")
    _touch(tmp_path / "run_b" / "master.ogg")
    got, _, missing, usable = _files([tmp_path / "run_*", tmp_path / "nope", tmp_path / "zz*"])
    assert got == ["run_a/master.ogg", "run_b/master.ogg"]
    assert missing == [str(tmp_path / "nope"), str(tmp_path / "zz*")] and usable == 2


def test_find_files_direct_file_roots(tmp_path):
    a = _touch(tmp_path / "anything.wav")
    b = _touch(tmp_path / "notes.txt")
    got, _, missing, usable = _files([a, b])
    assert got == ["anything.wav"] and missing == [str(b)] and usable == 1


def test_direct_file_names_parsed(tmp_path):
    a = _touch(tmp_path / "masters" / "20261210_1530_whisper10_usb.ogg")
    b = _touch(tmp_path / "x" / "anything.wav")
    res = mla.audit([a, b], fixtures=tmp_path, decoder=fake_decoder())
    by = {Path(r["path"]).name: r for r in res["files"]}
    assert (by[a.name]["source"], by[a.name]["engine"]) == ("usb", "whisper")
    assert (by[b.name]["source"], by[b.name]["source_from"], by[b.name]["engine"]) == ("unknown", "none", "unknown")


def test_audit_requires_ffmpeg_only_with_files(tmp_path):
    (tmp_path / "empty").mkdir()
    assert mla.audit([tmp_path / "empty"], ffmpeg=None)["files"] == []
    _touch(tmp_path / "r" / "master.ogg")
    with pytest.raises(FileNotFoundError):
        mla.audit([tmp_path / "r"], ffmpeg=None)


def test_audit_sort_order(tmp_path):
    _touch(tmp_path / "r" / "masters" / "20261210_1530_whisper_usb.ogg")
    _touch(tmp_path / "r" / "masters" / "20261210_1530_sv_bt.ogg")
    _touch(tmp_path / "r" / "masters" / "20261210_1531_whisper_bt.ogg")
    res = mla.audit([tmp_path / "r"], decoder=fake_decoder())
    assert [(r["source"], r["engine"]) for r in res["files"]] == [("bluetooth", "sensevoice"), ("bluetooth", "whisper"),
                                                                  ("usb", "whisper")]


# ---------------------------------------------------------------- Markdown

def test_render_escapes_cells(tmp_path):
    row = {"path": "p", "file": "a|b\nc", "source": "bt|x", "engine": "e\r\n", "fixture": None, "case": "c|d",
           **mla.measure(tone(300, 0.2, 1.0))}
    md = mla.render({"files": [row], "skipped": {"decode_failed": [{"path": "q", "file": "z|z", "error": "boom\nx"}]}})
    (line,) = [x for x in md.splitlines() if "a／b c" in x]
    assert line.count("|") == 14
    assert "a／b c" in md and "(c／d)" in md and "z／z：boom x" in md


def test_render_no_speech_and_dashes():
    row = {"path": "p", "file": "f", "source": "usb", "engine": "unknown", "fixture": "meeting_x", "case": None,
           **mla.measure(np.zeros(R))}
    md = mla.render({"files": [row], "skipped": {}})
    assert "(沒有語音)" in md and "| meeting_x |" in md


# ---------------------------------------------------------------- 經 ffmpeg (沒有 ffmpeg 就 skip)

def _synthetic_master():
    """正弦語音段＋靜音＋固定 270 Hz 小音＋削波段＋零值段。"""
    x = tone(270, 0.003, 14.0)
    x[int(1.2 * R):6 * R] += _speechy(6 - 1.2)
    x[7 * R:int(7.5 * R)] = 0                                 # 0.5 秒零值
    x[8 * R:9 * R] = np.clip(tone(300, 1.6, 1.0), -1, 1)      # 削波段
    x[10 * R:int(10.25 * R)] = 0                              # 0.25 秒零值
    return x


@need_ffmpeg
def test_decode_wav_matches_samples(tmp_path):
    x = _synthetic_master()
    p = write_wav(tmp_path / "masters" / "20261218_0900_whisper10_bt.wav", x)
    y = mla.decode(str(p), FFMPEG)
    assert len(y) == len(x)
    assert np.max(np.abs(y - q16(x))) < 1e-6


@need_ffmpeg
def test_end_to_end_synthetic_master_json(tmp_path):
    x = _synthetic_master()
    xq = q16(x)
    write_wav(tmp_path / "res" / "masters" / "20261218_0900_whisper10_bt.wav", x)
    out = tmp_path / "o.json"
    r = run_tool([tmp_path / "res", "--json", out, "--strict"], env_extra={"PATH": os.path.dirname(FFMPEG) + os.pathsep + os.environ.get("PATH", "")})
    assert r.returncode == 0, r.stderr
    data = json.loads(out.read_text(encoding="utf-8-sig"))
    (f,) = data["files"]
    assert (f["source"], f["source_from"], f["engine"], f["engine_from"], f["case"]) == (
        "bluetooth", "master_filename", "whisper", "master_filename_case", "whisper10")
    assert f["overall_dbfs"] == pytest.approx(db_rms(xq), abs=0.01)
    assert f["noise_floor_dbfs"] == pytest.approx(20 * math.log10(0.003 / math.sqrt(2)), abs=0.3)
    assert f["noise_peaks_hz"][0] == 270.0
    assert f["leading_silence_s"] == pytest.approx(1.2, abs=0.1)
    assert f["clip_ratio"] == pytest.approx(np.count_nonzero(np.abs(xq) >= 0.999) / len(xq), abs=1e-6)
    assert f["zero_gaps"] == 2 and f["zero_gap_s"] == pytest.approx(0.75, abs=0.002)
    assert f["duration_s"] == 14.0


@need_ffmpeg
def test_end_to_end_master_ogg_with_e2e_json(tmp_path):
    """master.ogg (ffmpeg 編成 Opus) ＋ 同資料夾 e2e json：名稱照 json，音量照解出來的音。"""
    x = _synthetic_master()
    d = tmp_path / "res" / "run1"
    w = write_wav(tmp_path / "src.wav", x)
    d.mkdir(parents=True)
    enc = subprocess.run([FFMPEG, "-nostdin", "-hide_banner", "-loglevel", "error", "-i", str(w), "-c:a", "libopus", "-b:a", "64k",
                          str(d / "master.ogg")], capture_output=True)
    if enc.returncode != 0:
        pytest.skip("這個 ffmpeg 不能編 libopus")
    (d / "e2e_bt_x.json").write_text(json.dumps({"metrics": {"record_source": "bluetooth", "live_asr": "whisper"},
                                                 "fixture": "meeting_ja_short"}), encoding="utf-8")
    res = mla.audit([tmp_path / "res"], fixtures=tmp_path, ffmpeg=FFMPEG)
    (f,) = res["files"]
    assert (f["source"], f["engine"], f["fixture"]) == ("bluetooth", "whisper", "meeting_ja_short")
    assert f["overall_dbfs"] == pytest.approx(db_rms(x), abs=0.5)
    assert f["noise_peaks_hz"][0] == 270.0
    assert f["leading_silence_s"] == pytest.approx(1.2, abs=0.2)
    assert f["duration_s"] == pytest.approx(14.0, abs=0.05)


@need_ffmpeg
def test_decode_stereo_44k_resampled(tmp_path):
    rate = 44100
    t = np.arange(rate * 3) / rate
    left = 0.4 * np.sin(2 * np.pi * 440 * t)
    st = np.stack([left, left], axis=1).reshape(-1)
    p = write_wav(tmp_path / "master.wav", st, rate=rate, channels=2)
    y = mla.decode(str(p), FFMPEG)
    assert len(y) == pytest.approx(R * 3, abs=40)
    # ffmpeg 預設的立體聲→單聲道是 (L+R)×0.707：左右相同時高 3.01 dB (docstring 有寫；產品母帶是 16 kHz mono，不受影響)
    assert mla.measure(y)["overall_dbfs"] == pytest.approx(20 * math.log10(0.4 / math.sqrt(2)) + 3.01, abs=0.1)


@need_ffmpeg
def test_decode_mono_44k_resampled(tmp_path):
    rate = 44100
    p = write_wav(tmp_path / "master.wav", tone(440, 0.4, 3.0, rate=rate), rate=rate)
    y = mla.decode(str(p), FFMPEG)
    assert len(y) == pytest.approx(R * 3, abs=40)
    assert mla.measure(y)["overall_dbfs"] == pytest.approx(20 * math.log10(0.4 / math.sqrt(2)), abs=0.1)


@need_ffmpeg
def test_decode_failure_reported(tmp_path):
    p = _touch(tmp_path / "r" / "run" / "master.ogg")
    p.write_bytes(b"not an ogg at all")
    res = mla.audit([tmp_path / "r"], ffmpeg=FFMPEG)
    assert res["files"] == [] and len(res["skipped"]["decode_failed"]) == 1
    assert res["skipped"]["decode_failed"][0]["error"].startswith("ffmpeg 結束碼")
    r = run_tool([tmp_path / "r", "--strict", "--ffmpeg", FFMPEG])
    assert r.returncode == 2 and "解不開" in r.stderr
    r = run_tool([tmp_path / "r", "--ffmpeg", FFMPEG])
    assert r.returncode == 0 and "ffmpeg 解不開" in r.stdout


@need_ffmpeg
def test_cli_json_md_newlines(tmp_path):
    write_wav(tmp_path / "r" / "run" / "master.wav", tone(300, 0.2, 2.0))
    j, m = tmp_path / "o.json", tmp_path / "o.md"
    r = run_tool([tmp_path / "r", "--json", j, "--md", m, "--ffmpeg", FFMPEG])
    assert r.returncode == 0, r.stderr
    assert b"\r" not in j.read_bytes() and b"\r" not in m.read_bytes()
    assert m.read_text(encoding="utf-8") == r.stdout
    f = json.loads(j.read_text(encoding="utf-8-sig"))["files"][0]
    for k in ("path", "file", "source", "source_from", "engine", "engine_from", "fixture", "fixture_from", "case", "report"):
        assert k in f
    assert f["path"] == (tmp_path / "r" / "run" / "master.wav").as_posix()


# ---------------------------------------------------------------- CLI：結束碼、編碼 (不需要 ffmpeg)

def test_cli_missing_ffmpeg(tmp_path):
    _touch(tmp_path / "r" / "run" / "master.ogg")
    r = run_tool([tmp_path / "r", "--ffmpeg", tmp_path / "no_such_ffmpeg"])
    assert r.returncode == 2 and "找不到 ffmpeg" in r.stderr


def test_cli_no_ffmpeg_on_path(tmp_path):
    _touch(tmp_path / "r" / "run" / "master.ogg")
    r = run_tool([tmp_path / "r"], env_extra={"PATH": str(tmp_path / "emptybin")})
    assert r.returncode == 2 and "找不到 ffmpeg" in r.stderr


@pytest.mark.parametrize("strict,code", [(False, 0), (True, 2)], ids=["loose", "strict"])
def test_cli_missing_root(tmp_path, strict, code):
    r = run_tool([tmp_path / "nope"] + (["--strict"] if strict else []))
    assert r.returncode == code and "根目錄不存在" in r.stderr and "沒有一個根目錄能用" in r.stderr


@pytest.mark.parametrize("strict,code", [(False, 0), (True, 2)], ids=["loose", "strict"])
def test_cli_zero_files(tmp_path, strict, code):
    _touch(tmp_path / "r" / "x.ogg")                            # 不是 master、不在 masters* 裡
    r = run_tool([tmp_path / "r"] + (["--strict"] if strict else []))
    assert r.returncode == code and "一份母帶都沒有" in r.stderr


def test_cli_partly_missing_root_strict(tmp_path):
    (tmp_path / "r").mkdir()
    r = run_tool([tmp_path / "r", tmp_path / "nope", "--strict"])
    assert r.returncode == 2


def test_cli_glob_root_expanded_by_tool(tmp_path):
    (tmp_path / "run_a").mkdir()
    r = run_tool([str(tmp_path / "run_*")])
    assert "根目錄不存在" not in r.stderr and "一份母帶都沒有" in r.stderr


def test_help_under_cp950_redirect(tmp_path):
    """Windows cp950 被重導：stdout 在 parse_args 前換成 UTF-8，--help 不會 UnicodeEncodeError。"""
    env = dict(os.environ, PYTHONIOENCODING="cp950")
    r = subprocess.run([sys.executable, str(TOOL), "--help"], capture_output=True, env=env, timeout=60)
    assert r.returncode == 0, r.stderr.decode("utf-8", "replace")
    assert "母帶" in r.stdout.decode("utf-8")


def test_module_docstring_mentions_unverified():
    assert "未用真實資料驗證" in mla.__doc__ and "未在 Windows／Pi 驗證" in mla.__doc__


def test_main_reconfigures_before_parse_args(monkeypatch):
    """main() 自己 (不只 __main__) 在 parse_args 前把 stdout 換成 UTF-8：被別的程式 import 呼叫時 --help 也不會在 cp950 當掉。"""
    import io
    buf = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(buf, encoding="cp950"))
    monkeypatch.setattr(sys, "stderr", io.TextIOWrapper(io.BytesIO(), encoding="cp950"))
    with pytest.raises(SystemExit) as e:
        mla.main(["--help"])
    assert e.value.code == 0
    sys.stdout.flush()
    assert "母帶" in buf.getvalue().decode("utf-8")
