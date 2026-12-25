"""P160b（2026-12-11 localnote@mac）：音量檢查改量每段的 RMS。P160 只量到最大聲的說話人，漏掉 fleurs_ko40 (大小聲的人混在一起)。
全部用合成音檔。"""
import io
import math
import os

import pytest

np = pytest.importorskip("numpy")
import audio_level as al  # noqa: E402

RATE = 16000


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for k in list(os.environ):
        if k.startswith("PI5_"):
            monkeypatch.delenv(k)


def sine(dbfs, seconds):
    t = np.arange(int(round(seconds * RATE))) / RATE
    return math.sqrt(2) * 10 ** (dbfs / 20) * np.sin(2 * math.pi * 400 * t)


def gap(seconds):
    return np.zeros(int(round(seconds * RATE)))


def write(path, parts):
    import wave
    x = np.concatenate(parts)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(np.clip(np.round(x * 32768), -32768, 32767).astype("<i2").tobytes())
    return str(path)


def talk(levels, seconds=1.0, pause=0.5):
    out = [gap(pause)]
    for lv in levels:
        out += [sine(lv, seconds), gap(pause)]
    return out


def p160_level(parts):
    """P160 原本的算法：(語音段 RMS, 語音占比)，語音段＝RMS ≥ 最大框 10% 的框。"""
    x = np.concatenate(parts)
    p = (x[:len(x) // 320 * 320].reshape(-1, 320) ** 2).mean(axis=1)
    sp = p[p >= p.max() * 0.01]
    return 10 * math.log10(sp.mean()), len(sp) / len(p)


def warned(path):
    return bool(al.warn_if_off([path], out=io.StringIO()))


def test_loud_speaker_hides_quiet_speakers(tmp_path):
    """重現 fleurs_ko40：大聲的人 -26.6 dBFS 只占整份 6%，其他人 -47：原本的算法只量到大聲的人 (判成正常)，新的要警告。"""
    parts = talk([-47] * 5 + [-26.6] + [-47] * 5)
    level, ratio = p160_level(parts)
    assert abs(level - -20) <= 10 and ratio == pytest.approx(0.06, abs=0.005)       # P160：正常
    assert warned(write(tmp_path / "a.wav", parts))


def test_minority_of_quiet_segments(tmp_path):
    """大部分的人正常、15% 的段特別小聲：中位數看不出來，靠最小聲 10% 抓到。"""
    path = write(tmp_path / "a.wav", talk([-22] * 17 + [-44] * 3))
    m = al.measure(path)
    assert m["seg_median_dbfs"] == pytest.approx(-22, abs=0.1) and m["seg_p10_dbfs"] == pytest.approx(-44, abs=0.1)
    assert warned(path) and al.verdict(m) == "有的段特別小聲"


# PC 12-11 在 .228 量的真實測資 (段 RMS 中位、最小聲 10%、要不要警告)；這裡照這兩個數造合成音檔
PC_TABLE = [("fleurs_ko40", -34.5, -46.2, True), ("fleurs_yue40", -31.9, -42.3, True), ("fleurs_fr40", -31.9, -40.9, True), ("fleurs_de40", -27.6, -37.7, True),
            ("ko40n", -21.6, -23.8, False), ("yue40n", -22.1, -29.0, False), ("fleurs_pt40c", -22.8, -30.0, False), ("es40", -24.6, -27.8, False), ("ja40", -22.2, -25.8, False),
            ("meeting_10min", -24.1, -25.9, False), ("ja_short", -18.5, -19.7, False), ("en_long", -22.7, -23.6, False)]
BOUNDARY = [("median-29.9", -29.9, -29.9, False), ("median-30.1", -30.1, -30.1, True), ("p10-31.9", -25, -31.9, False), ("p10-32.1", -25, -32.1, True),
            ("median-10.1", -10.1, -12, False), ("median-9.9", -9.9, -12, True)]


@pytest.mark.parametrize("median, p10, warn", [c[1:] for c in PC_TABLE + BOUNDARY], ids=[c[0] for c in PC_TABLE + BOUNDARY])
def test_pc_table_and_boundaries(tmp_path, median, p10, warn):
    """21 段：最小聲的 3 段是 p10 (第 10 百分位剛好是第 3 小)，中間 8 段是中位數，其他大聲 2 dB。"""
    levels = np.array([p10] * 3 + [median] * 8 + [median + 2] * 10)
    np.random.default_rng(7).shuffle(levels)
    path = write(tmp_path / "a.wav", talk(levels))
    m = al.measure(path)
    assert m["segments"] == 21
    assert m["seg_median_dbfs"] == pytest.approx(median, abs=0.05) and m["seg_p10_dbfs"] == pytest.approx(p10, abs=0.05)
    assert warned(path) == warn


@pytest.mark.parametrize("pause, n", [(0.28, 1), (0.30, 2)], ids=["0.28s", "0.30s"])
def test_pause_splits_segments(tmp_path, pause, n):
    assert al.measure(write(tmp_path / "a.wav", [gap(0.4), sine(-20, 1), gap(pause), sine(-20, 1), gap(0.4)]))["segments"] == n


@pytest.mark.parametrize("seconds, n", [(0.48, 1), (0.50, 2)], ids=["0.48s", "0.50s"])
def test_short_segments_are_ignored(tmp_path, seconds, n):
    """不到 0.5 秒的小段 (咳嗽、敲桌子) 不算。"""
    m = al.measure(write(tmp_path / "a.wav", [sine(-20, 2), gap(0.5), sine(-40, seconds)]))
    assert m["segments"] == n


@pytest.mark.parametrize("dbfs, n", [(-49.5, 2), (-50.5, 1)], ids=["-49.5", "-50.5"])
def test_voiced_threshold(tmp_path, dbfs, n):
    assert al.measure(write(tmp_path / "a.wav", [sine(-20, 1), gap(0.5), sine(dbfs, 1)]))["segments"] == n


def test_loud_noise_burst_does_not_matter(tmp_path):
    """P160 的限制：一聲很大的雜音讓語音全部不算。改量每段之後不受影響。"""
    parts = talk([-38] * 5 + [-22] * 2) + [sine(-5, 0.1), gap(0.5)]
    m = al.measure(write(tmp_path / "a.wav", parts))
    assert m["segments"] == 7 and m["seg_median_dbfs"] == pytest.approx(-38, abs=0.1) and "太小聲" in al.verdict(m)


def test_everything_below_voiced_threshold(tmp_path):
    path = write(tmp_path / "a.wav", [sine(-55, 2)])
    m = al.measure(path)
    assert m["segments"] == 0 and m["seg_median_dbfs"] is None and m["mean_dbfs"] == pytest.approx(-55, abs=0.1)
    assert warned(path) and "太小聲" in al.verdict(m) and al.verdict(m) != "整份靜音"


def test_short_clip_uses_what_it_has(tmp_path):
    """整份沒有一段滿 0.5 秒：用全部的段判斷，不是說沒有聲音。"""
    assert not warned(write(tmp_path / "a.wav", [sine(-20, 0.3)])) and warned(write(tmp_path / "b.wav", [sine(-35, 0.3)]))
