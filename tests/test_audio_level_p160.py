"""P160（2026-12-11 localnote@mac）：測試音檔的音量檢查 (tools/e2e/audio_level.py)。全部用合成音檔。"""
import io
import json
import math
import os
import sys
import wave

import pytest

np = pytest.importorskip("numpy")
import audio_level as al  # noqa: E402
import e2e                # noqa: E402
import run_suite          # noqa: E402

RATE = 16000


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for k in list(os.environ):
        if k.startswith("PI5_"):
            monkeypatch.delenv(k)


def sine(dbfs, seconds=1.0, rate=RATE, freq=400):
    """RMS 是 dbfs 的正弦波 (400 Hz：20 ms 一框剛好 8 個週期)。"""
    t = np.arange(int(round(seconds * rate))) / rate
    return math.sqrt(2) * 10 ** (dbfs / 20) * np.sin(2 * math.pi * freq * t)


def silence(seconds=1.0):
    return np.zeros(int(round(seconds * RATE)))


def write(path, x, rate=RATE, width=2):
    """x：(n,) 或 (n, 聲道)。"""
    x = np.asarray(x, dtype=np.float64)
    if width == 1:
        raw = np.clip(np.round(x * 128) + 128, 0, 255).astype(np.uint8).tobytes()
    elif width == 2:
        raw = np.clip(np.round(x * 32768), -32768, 32767).astype("<i2").tobytes()
    elif width == 3:
        v = np.clip(np.round(x * (1 << 23)), -(1 << 23), (1 << 23) - 1).astype("<i4").reshape(-1)
        raw = v.view(np.uint8).reshape(-1, 4)[:, :3].tobytes()
    else:
        raw = np.clip(np.round(x * (1 << 31)), -(1 << 31), (1 << 31) - 1).astype("<i4").tobytes()
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1 if x.ndim == 1 else x.shape[1])
        w.setsampwidth(width)
        w.setframerate(rate)
        w.writeframes(raw)
    return str(path)


# ======================= 量得對不對 =======================
@pytest.mark.parametrize("dbfs", [-3.01, -10, -20, -37.7, -55])
def test_sine_level(tmp_path, dbfs):
    m = al.measure(write(tmp_path / "a.wav", sine(dbfs)))
    assert m["speech_dbfs"] == pytest.approx(dbfs, abs=0.1) and m["mean_dbfs"] == pytest.approx(dbfs, abs=0.1)
    assert m["peak_dbfs"] == pytest.approx(dbfs + 3.01, abs=0.1)
    assert m["speech_ratio"] == 1 and m["duration_s"] == 1


@pytest.mark.parametrize("width", [1, 2, 3, 4])
def test_sample_widths(tmp_path, width):
    assert al.measure(write(tmp_path / "a.wav", sine(-20), width=width))["speech_dbfs"] == pytest.approx(-20, abs=0.1)


@pytest.mark.parametrize("rate", [8000, 22050, 44100, 48000])
def test_sample_rates(tmp_path, rate):
    m = al.measure(write(tmp_path / "a.wav", sine(-20, rate=rate), rate=rate))
    assert m["speech_dbfs"] == pytest.approx(-20, abs=0.1) and m["duration_s"] == 1


def test_silence_between_speech_is_not_counted(tmp_path):
    """1 秒語音＋9 秒靜音：語音段還是 -20，整份平均被靜音拉低 10 dB。"""
    m = al.measure(write(tmp_path / "a.wav", np.concatenate([silence(5), sine(-20), silence(4)])))
    assert m["speech_dbfs"] == pytest.approx(-20, abs=0.1) and m["mean_dbfs"] == pytest.approx(-30, abs=0.1)
    assert m["speech_ratio"] == pytest.approx(0.1, abs=0.005) and al.verdict(m) == ""


def test_ten_percent_threshold(tmp_path):
    """門檻是 RMS 的 10% (-20 dB)：低 19 dB 的框算語音，低 21 dB 的不算。"""
    near = al.measure(write(tmp_path / "a.wav", np.concatenate([sine(-20), sine(-39)])))
    far = al.measure(write(tmp_path / "b.wav", np.concatenate([sine(-20), sine(-41)])))
    assert near["speech_ratio"] == 1 and far["speech_ratio"] == pytest.approx(0.5)
    assert far["speech_dbfs"] == pytest.approx(-20, abs=0.1)


def test_all_silence(tmp_path):
    m = al.measure(write(tmp_path / "a.wav", silence(2)))
    assert m["speech_dbfs"] is m["mean_dbfs"] is m["peak_dbfs"] is None and m["duration_s"] == 2
    assert al.verdict(m) == "整份靜音"


def test_no_samples(tmp_path):
    m = al.measure(write(tmp_path / "a.wav", np.zeros(0)))
    assert m["speech_dbfs"] is None and m["duration_s"] == 0


@pytest.mark.parametrize("ms", [5, 19, 20, 21, 39])
def test_short_file(tmp_path, ms):
    """不到一框 (20 ms) 的檔整份當一框；結尾不滿一框的不算。"""
    m = al.measure(write(tmp_path / "a.wav", sine(-20, ms / 1000)))
    assert m["speech_dbfs"] == pytest.approx(-20, abs=0.5)


def test_single_sample(tmp_path):
    assert al.measure(write(tmp_path / "a.wav", np.array([0.1])))["speech_dbfs"] == pytest.approx(-20, abs=0.1)


@pytest.mark.parametrize("right, want", [(1, -20), (-1, -20), (0, -23.01)], ids=["same", "inverted", "left-only"])
def test_stereo(tmp_path, right, want):
    """雙聲道：兩邊相同＝單聲道；反相不會互相抵銷成靜音；只有一邊有聲音時少 3 dB。"""
    x = sine(-20)
    m = al.measure(write(tmp_path / "a.wav", np.stack([x, x * right], axis=1)))
    assert m["speech_dbfs"] == pytest.approx(want, abs=0.1) and m["duration_s"] == 1


def test_long_file_is_read_in_chunks(tmp_path, monkeypatch):
    path = write(tmp_path / "a.wav", np.concatenate([sine(-30, 1.23), silence(0.5), sine(-20, 0.777)]))
    whole = al.measure(path)
    monkeypatch.setattr(al, "_CHUNK_FRAMES", 7)
    assert al.measure(path) == whole


def test_truncated_file(tmp_path):
    path = write(tmp_path / "a.wav", np.stack([sine(-20), sine(-20)], axis=1))
    with open(path, "rb") as f:
        data = f.read()
    with open(path, "wb") as f:
        f.write(data[:-3])
    assert al.measure(path)["speech_dbfs"] == pytest.approx(-20, abs=0.1)


# ======================= 判定與警告 =======================
@pytest.mark.parametrize("dbfs, warn", [(-20, False), (-24.8, False), (-29.9, False), (-10.1, False), (-30.3, True), (-37.7, True), (-9.5, True), (-3.01, True)])
def test_warning_limits(tmp_path, dbfs, warn):
    out = io.StringIO()
    got = al.warn_if_off([write(tmp_path / "a.wav", sine(dbfs))], out=out)
    assert bool(got) == warn and bool(out.getvalue()) == warn
    if warn:
        assert f"{dbfs:.1f} dBFS" in out.getvalue() and ("太大聲" if dbfs > -20 else "太小聲") in out.getvalue()


def test_verdict_mentions_clipping():
    """平均小聲但峰值已經很高：直接調到 -20 會削波。"""
    m = {"speech_dbfs": -35.0, "peak_dbfs": -6.0}
    assert "削波" in al.verdict(m) and "削波" not in al.verdict(dict(m, peak_dbfs=-25.0))


def test_warn_never_raises(tmp_path):
    bad = tmp_path / "bad.wav"
    bad.write_bytes(b"not a wav")
    empty = tmp_path / "empty.wav"
    empty.write_bytes(b"")

    class Broken:
        def write(self, s):
            raise UnicodeEncodeError("cp950", "x", 0, 1, "x")

        def flush(self):
            pass

    got = al.warn_if_off([str(bad), str(empty), str(tmp_path / "missing.wav"), write(tmp_path / "s.wav", silence())], out=Broken())
    assert len(got) == 3 and sum("量不到" in g for g in got) == 2 and "整份靜音" in got[2]


def test_same_file_is_warned_once(tmp_path):
    p = write(tmp_path / "a.wav", sine(-40))
    assert len(al.warn_if_off([p, p], out=io.StringIO())) == 1


# ======================= 音量表 =======================
def test_table_cli(tmp_path, capsys):
    (tmp_path / "sub").mkdir()
    write(tmp_path / "ok.wav", sine(-20))
    write(tmp_path / "sub" / "quiet.WAV", sine(-37.7))
    write(tmp_path / "zero.wav", silence())
    (tmp_path / "bad.wav").write_bytes(b"x")
    (tmp_path / "note.txt").write_text("x", encoding="utf-8")
    assert al.main([str(tmp_path)]) == 0
    lines = capsys.readouterr().out.strip().splitlines()
    assert len(lines) == 6 and "note.txt" not in "\n".join(lines)
    by = {ln.split("|")[1].strip(): ln for ln in lines[2:]}
    assert "| -20.0 |" in by["ok.wav"] and "正常" in by["ok.wav"]
    assert "太小聲 (-17.7 dB)" in by["quiet.WAV"] and "整份靜音" in by["zero.wav"] and "量不到" in by["bad.wav"]
    assert len({ln.count("|") for ln in lines}) == 1


# ======================= e2e.py／run_suite.py 開跑前檢查 =======================
@pytest.fixture
def quiet_case(tmp_path, monkeypatch):
    """一個太小聲的案例；run_case 換成記錄用的假函式 (不碰 app、不播放)。"""
    data, fx = tmp_path / "data", tmp_path / "fx"
    data.mkdir()
    fx.mkdir()
    wav = write(data / "meeting_1min.wav", sine(-40))
    fixture = fx / "meeting_1min.json"
    fixture.write_text(json.dumps({"lines": [], "minutes": 1}), encoding="utf-8")
    calls = []

    def fake(w, f, label, **kw):
        calls.append(kw)
        raise RuntimeError("假的 run_case")
    monkeypatch.setattr(e2e, "run_case", fake)
    monkeypatch.setattr(e2e, "wait_idle", lambda *a, **k: True)
    monkeypatch.setattr(e2e, "exit_on_sigterm", lambda: None)
    return {"wav": wav, "fixture": str(fixture), "data": str(data), "fx": str(fx), "out": str(tmp_path / "out"), "calls": calls}


ACOUSTIC = ["--play-sink", "fake_sink", "--source", "fake_source"]


@pytest.mark.parametrize("args, warn", [(ACOUSTIC, True), ([], False), (["--feed-file"], False)], ids=["acoustic", "digital", "feed-file"])
def test_e2e_warns_only_when_played_by_speaker(quiet_case, monkeypatch, capsys, args, warn):
    monkeypatch.setattr(sys, "argv", ["e2e.py", quiet_case["wav"], quiet_case["fixture"]] + args)
    with pytest.raises(RuntimeError, match="假的 run_case"):
        e2e.main()
    cap = capsys.readouterr()
    assert ("音量警告" in cap.err) == warn and "音量警告" not in cap.out       # stdout 是 JSON，不能混進去
    assert len(quiet_case["calls"]) == 1                                  # 不擋


@pytest.mark.parametrize("args, warn", [(ACOUSTIC, True), ([], False), (["--feed-file"], False)], ids=["acoustic", "digital", "feed-file"])
def test_run_suite_warns_only_when_played_by_speaker(quiet_case, monkeypatch, capsys, args, warn):
    if not hasattr(os, "uname"):
        pytest.skip("run_suite 用 os.uname，Windows 沒有")
    monkeypatch.setattr(sys, "argv", ["run_suite.py", "--minutes", "1", "--data", quiet_case["data"], "--fixtures", quiet_case["fx"],
                                      "--out", quiet_case["out"], "--no-fail"] + args)
    with pytest.raises(SystemExit) as exc:
        run_suite.main()
    assert exc.value.code == 0
    assert capsys.readouterr().err.count("音量警告") == (1 if warn else 0)
    assert len(quiet_case["calls"]) == 1


def test_broken_check_does_not_block(quiet_case, monkeypatch, capsys):
    monkeypatch.setattr(al, "measure", lambda p: (_ for _ in ()).throw(ImportError("no numpy")))
    monkeypatch.setattr(sys, "argv", ["e2e.py", quiet_case["wav"], quiet_case["fixture"]] + ACOUSTIC)
    with pytest.raises(RuntimeError, match="假的 run_case"):
        e2e.main()
    assert "量不到音量" in capsys.readouterr().err
