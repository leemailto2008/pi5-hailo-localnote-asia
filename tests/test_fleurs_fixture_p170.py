"""P170（2026-12-12 localnote@mac）：tools/e2e/fleurs_fixture.py (FLEURS 接成一份測資)。只用合成的 tsv 和短 wav，不下載 FLEURS。
tsv 照 PC 看過的真資料：沒有標題列，7 欄 (id、file_name、raw_transcription、transcription、字母切分、num_samples、gender)，tab 分隔。
環境變數：PI5_* 清掉。
"""
import hashlib
import json
import math
import os
import shutil
import struct
import subprocess
import sys
import wave

import pytest

np = pytest.importorskip("numpy")

import e2e  # noqa: E402
import fixture_lookup  # noqa: E402
import fleurs_fixture as ff  # noqa: E402
import rescore_case  # noqa: E402
import scoring  # noqa: E402

SR = 16000
# (id, 檔名, 原文)：101 相鄰同句、103 不相鄰同句
ROWS = [("101", "a1.wav", 'La "casa" es grande, ¿no?'), ("101", "a2.wav", 'La "casa" es grande, ¿no?'), ("103", "b1.wav", "El segundo tema."),
        ("102", "c1.wav", "Tercera frase, con 30 plazas."), ("103", "b2.wav", "El segundo tema."), ("104", "d1.wav", "Última frase.")]


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for k in list(os.environ):
        if k.startswith("PI5_"):
            monkeypatch.delenv(k)


def tone(ms, dbfs=-20.0, hz=440.0):
    """RMS 是 dbfs 的正弦波 (float)。"""
    t = np.arange(int(SR * ms / 1000)) / SR
    return math.sqrt(2) * 10 ** (dbfs / 20) * np.sin(2 * np.pi * hz * t)


def write_wav(path, x, rate=SR, ch=1):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(ch)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(np.clip(np.rint(x * 32768), -32768, 32767).astype("<i2").tobytes())


def read_wav(path):
    with wave.open(str(path), "rb") as w:
        assert (w.getframerate(), w.getnchannels(), w.getsampwidth()) == (SR, 1, 2)
        return np.frombuffer(w.readframes(w.getnframes()), "<i2").astype(np.float64) / 32768


def line(r, n=1600):
    return "\t".join([r[0], r[1], r[2], r[2].lower(), " ".join(r[2].lower()), str(n), "FEMALE"])


def fleurs(tmp_path, rows=ROWS, lang="es_419", audio=None, tsv=None):
    d = tmp_path / lang
    (d / "test").mkdir(parents=True)
    (d / "test.tsv").write_text(tsv if tsv is not None else "\n".join(map(line, rows)) + "\n", encoding="utf-8", newline="\n")
    for k, r in enumerate(rows):
        write_wav(d / "test" / r[1], (audio or {}).get(r[1], tone(100 + 10 * k)))
    return d


def run(d, out, *args):
    assert ff.main([str(d), "--out", str(out), *map(str, args)]) == 0
    name = next(n for n in os.listdir(out) if n.endswith(".json"))
    return json.loads((out / name).read_text(encoding="utf-8")), read_wav(out / (name[:-5] + ".wav"))


# ---------- 讀 tsv
def test_read_tsv(tmp_path):
    rows = ff.read_tsv(str(fleurs(tmp_path)))
    assert [(r["id"], r["file"], r["text"]) for r in rows] == [tuple(r) for r in ROWS]          # 第一行就是資料；引號照原樣
    assert rows[0]["num_samples"] == 1600 and rows[0]["gender"] == "FEMALE"


def test_tsv_odd_characters(tmp_path):
    """U+2028、單獨的引號不會切壞行；CRLF、空行可以。"""
    rows = [("1", "a.wav", 'Uno dos "tres'), ("2", "b.wav", "Cuatro")]
    d = fleurs(tmp_path, rows, tsv="\r\n".join(map(line, rows)) + "\r\n\r\n")
    assert [r["text"] for r in ff.read_tsv(str(d))] == ["Uno dos \"tres".replace(" dos", " dos"), "Cuatro"]


@pytest.mark.parametrize("bad", ["id\tfile_name\traw_transcription\ttranscription\tletters\tnum_samples\tgender", "1\ta.wav\thola\thola\t1600\tMALE",
                                 "1\ta.wav\thola", "1\ta.wav\thola\thola\th o l a\tx\tMALE"], ids=["header", "six", "three", "num"])
def test_wrong_format_stops_with_line_number(tmp_path, capsys, bad):
    d = fleurs(tmp_path, tsv=line(ROWS[0]) + "\n" + bad + "\n")
    assert ff.main([str(d), "--out", str(tmp_path / "o")]) == 1
    err = capsys.readouterr().err
    assert "第 2 行" in err and "7 欄" in err and not (tmp_path / "o").exists()


def test_missing_files(tmp_path, capsys):
    assert ff.main([str(tmp_path / "nope"), "--out", str(tmp_path / "o")]) == 1
    d = fleurs(tmp_path)
    (d / "test" / "c1.wav").rename(d / "x.wav")
    assert ff.main([str(d), "--out", str(tmp_path / "o")]) == 1
    assert "c1.wav" in capsys.readouterr().err


# ---------- 取句
def test_all_in_tsv_order(tmp_path):
    fx, _ = run(fleurs(tmp_path), tmp_path / "o")
    assert [t for _, t in fx["lines"]] == [r[2] for r in ROWS] and fx["source"]["ids"] == ["101", "101", "103", "102", "103", "104"]
    assert fx["source"]["distinct"] is False


def test_distinct_first_reader_in_tsv_order(tmp_path):
    fx, _ = run(fleurs(tmp_path), tmp_path / "o", "--distinct")
    assert fx["source"]["ids"] == ["101", "103", "102", "104"] and fx["source"]["files"] == ["a1.wav", "b1.wav", "c1.wav", "d1.wav"]
    assert [t for _, t in fx["lines"]] == [ROWS[0][2], ROWS[2][2], ROWS[3][2], ROWS[5][2]] and fx["source"]["distinct"] is True


def test_n_is_counted_after_distinct(tmp_path):
    d = fleurs(tmp_path)
    assert run(d, tmp_path / "o", "-n", 3, "--distinct")[0]["source"]["ids"] == ["101", "103", "102"]
    assert run(d, tmp_path / "p", "-n", 3)[0]["source"]["ids"] == ["101", "101", "103"]


def test_fewer_than_n_warns(tmp_path, capsys):
    fx, _ = run(fleurs(tmp_path), tmp_path / "o", "-n", 40, "--distinct")
    cap = capsys.readouterr()
    assert len(fx["lines"]) == 4 and "只有 4 句" in cap.err


def test_unused_wavs_need_not_exist(tmp_path):
    d = fleurs(tmp_path)
    (d / "test" / "d1.wav").rename(d / "x.wav")
    assert len(run(d, tmp_path / "o", "-n", 2)[0]["lines"]) == 2


def test_summary_counts_repeats(tmp_path, capsys):
    run(fleurs(tmp_path), tmp_path / "o")
    out = capsys.readouterr().out
    assert "6 句" in out and "不同的 4 句" in out and "相鄰同句 1 處" in out


@pytest.mark.parametrize("n", ["0", "-1"])
def test_bad_n(tmp_path, n):
    with pytest.raises(SystemExit):
        ff.main([str(fleurs(tmp_path)), "-n", n, "--out", str(tmp_path / "o")])


# ---------- 音訊
@pytest.mark.parametrize("gap,want", [(None, 16000), ("0.5", 8000), ("0", 0)])
def test_gap_samples(tmp_path, gap, want):
    audio = {r[1]: np.full(1600 + k, 0.1) for k, r in enumerate(ROWS)}
    fx, x = run(fleurs(tmp_path, audio=audio), tmp_path / "o", *(["--gap", gap] if gap else []))
    lens = [1600 + k for k in range(6)]
    assert len(x) == sum(lens) + 5 * want                  # 開頭、結尾不加
    p = 0
    for k, n in enumerate(lens):
        assert (np.abs(x[p:p + n]) > 0.09).all()
        p += n
        assert k == 5 or not x[p:p + want].any()
        p += want
    assert fx["source"]["gap_s"] == want / 16000 and fx["audio"]["duration_s"] == round(len(x) / SR, 2)


def rms_db(x):
    return 20 * math.log10(math.sqrt(float((x * x).mean())))


def test_no_level_change_by_default(tmp_path):
    a = tone(300, -35)
    fx, x = run(fleurs(tmp_path, ROWS[:1], audio={"a1.wav": a}), tmp_path / "o")
    assert fx["source"]["target_dbfs"] is None and np.abs(x - a).max() <= 1 / 32768


def test_level_each_sentence(tmp_path):
    """一句很小聲 (-48)、一句很大聲 (-8)：各自拉到 -20。"""
    audio = {"a1.wav": tone(400, -48), "a2.wav": tone(400, -8)}
    fx, x = run(fleurs(tmp_path, ROWS[:2], audio=audio), tmp_path / "o", "--dbfs", "-20")
    assert fx["source"]["target_dbfs"] == -20
    assert rms_db(x[:6400]) == pytest.approx(-20, abs=.1) and rms_db(x[-6400:]) == pytest.approx(-20, abs=.1)


def test_level_uses_speech_frames_only(tmp_path):
    """句子裡的靜音不算：整份 RMS 比較低，增益看語音段。"""
    a = np.concatenate([np.zeros(8000), tone(200, -40), np.zeros(8000)])
    _, x = run(fleurs(tmp_path, ROWS[:1], audio={"a1.wav": a}), tmp_path / "o", "--dbfs", "-20")
    assert rms_db(x[8000:11200]) == pytest.approx(-20, abs=.1) and not x[:8000].any()


def test_speech_threshold_is_ten_percent_of_loudest_frame():
    """RMS ≥ 最大框 10% (-20 dB) 的框才算語音：剛好在 -19 dB 的算、-21 dB 的不算。"""
    loud = tone(200, -20)
    for quiet_db, counted in ((-39, True), (-41, False)):
        got = ff.speech_rms(np.concatenate([loud, tone(200, quiet_db)]))
        want = 10 ** (-20 / 20) * (math.sqrt((1 + 10 ** ((quiet_db + 20) / 10)) / 2) if counted else 1)
        assert got == pytest.approx(want, rel=.01)


def test_peak_limited_to_minus_one(tmp_path):
    """有尖峰：整句一起壓低到峰值 -1 dBFS (不削波)，所以 RMS 到不了目標。"""
    a = tone(400, -40)
    a[3000] = 0.5
    _, x = run(fleurs(tmp_path, ROWS[:1], audio={"a1.wav": a}), tmp_path / "o", "--dbfs", "-12")
    peak = np.abs(x).max()
    assert 20 * math.log10(peak) <= -1 and 20 * math.log10(peak) == pytest.approx(-1, abs=.01)
    assert np.abs(x - a * (peak / 0.5)).max() < 2 / 32768          # 波形只差一個倍數


@pytest.mark.parametrize("target", ["-3", "-20", "-30"])
def test_peak_never_over(tmp_path, target):
    rng = np.random.default_rng(1)
    audio = {r[1]: rng.normal(0, 10 ** (-(10 + 8 * k) / 20), 4800).clip(-1, .999) for k, r in enumerate(ROWS)}
    _, x = run(fleurs(tmp_path, audio=audio), tmp_path / "o", "--dbfs", target)
    assert 20 * math.log10(np.abs(x).max()) <= -1


def test_silent_and_tiny_sentences(tmp_path, capsys):
    audio = {"a1.wav": np.zeros(3200), "a2.wav": tone(10, -30)}
    _, x = run(fleurs(tmp_path, ROWS[:2], audio=audio), tmp_path / "o", "--dbfs", "-20")
    assert not x[:3200].any() and rms_db(x[-160:]) == pytest.approx(-20, abs=.2)      # 不到一框：整句當一框
    assert "a1.wav" in capsys.readouterr().err


@pytest.mark.parametrize("v", ["0", "3", "nan", "-inf"])
def test_bad_dbfs(tmp_path, v):
    with pytest.raises(SystemExit):
        ff.main([str(fleurs(tmp_path)), "--dbfs=" + v, "--out", str(tmp_path / "o")])


def float_wav(path, x):
    data = x.astype("<f4").tobytes()
    head = struct.pack("<4sI4s4sIHHIIHH4sI", b"RIFF", 36 + len(data), b"WAVE", b"fmt ", 16, 3, 1, SR, SR * 4, 4, 32, b"data", len(data))
    path.write_bytes(head + data)


KINDS = {"8k": lambda p: write_wav(p, tone(200)[::2], rate=8000), "stereo": lambda p: write_wav(p, np.repeat(tone(200), 2), ch=2),
         "float": lambda p: float_wav(p, tone(200))}


@pytest.mark.parametrize("kind", list(KINDS))
def test_other_formats_stop_without_ffmpeg(tmp_path, capsys, monkeypatch, kind):
    d = fleurs(tmp_path)
    KINDS[kind](d / "test" / "b1.wav")
    monkeypatch.setattr(ff.shutil, "which", lambda n: None)
    assert ff.main([str(d), "--out", str(tmp_path / "o")]) == 1
    err = capsys.readouterr().err
    assert "b1.wav" in err and "16 kHz 單聲道" in err and "ffmpeg" in err and not (tmp_path / "o").exists()


@pytest.mark.parametrize("kind", list(KINDS))
@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="沒有 ffmpeg")
def test_other_formats_converted_with_ffmpeg(tmp_path, capsys, kind):
    d = fleurs(tmp_path, ROWS[:1])
    KINDS[kind](d / "test" / "a1.wav")
    _, x = run(d, tmp_path / "o")
    assert abs(len(x) - 3200) <= 32 and rms_db(x[400:2800]) == pytest.approx(-20, abs=.5)
    assert "1 個檔" in capsys.readouterr().err


def test_ffmpeg_failure_is_reported(tmp_path, capsys, monkeypatch):
    d = fleurs(tmp_path)
    (d / "test" / "b1.wav").write_bytes(b"not a wav")
    monkeypatch.setattr(ff.shutil, "which", lambda n: "/x/ffmpeg")

    def boom(*a, **k):
        raise subprocess.CalledProcessError(1, a[0], stderr="bad\n壞檔".encode())
    monkeypatch.setattr(ff.subprocess, "run", boom)
    assert ff.main([str(d), "--out", str(tmp_path / "o")]) == 1
    assert "b1.wav" in capsys.readouterr().err


# ---------- fixture
def test_fixture_fields(tmp_path):
    d = fleurs(tmp_path)
    out = tmp_path / "o"
    fx, x = run(d, out, "--distinct", "--dbfs", "-20")
    short = json.load(open(os.path.join(os.path.dirname(ff.__file__), "fixtures", "meeting_es_short.json"), encoding="utf-8"))
    assert set(short) - {"voices"} <= set(fx) and fx["schema"] == short["schema"] and fx["lang"] == "es"
    assert sorted(os.listdir(out)) == ["fleurs_es4_distinct.json", "fleurs_es4_distinct.wav"]
    assert fx["audio"]["file"] == "fleurs_es4_distinct.wav" and fx["audio"]["sr"] == SR
    assert fx["audio"]["sha256"] == hashlib.sha256((out / "fleurs_es4_distinct.wav").read_bytes()).hexdigest()
    assert fx["minutes"] == round(len(x) / SR / 60, 1)
    assert set(fx["source"]) >= {"dir", "ids", "distinct", "target_dbfs"} and fx["source"]["dir"] == "es_419"
    assert str(tmp_path) not in json.dumps(fx, ensure_ascii=False)


@pytest.mark.parametrize("trail", ["", "/", "/."])
def test_source_dir_is_last_name_only(tmp_path, trail):
    fleurs(tmp_path)
    assert run(str(tmp_path / "es_419") + trail, tmp_path / "o")[0]["source"]["dir"] == "es_419"


@pytest.mark.parametrize("d,lang", [("es_419", "es"), ("fr_fr", "fr"), ("ja_jp", "ja"), ("ko_kr", "ko"), ("yue_hant_hk", "yue"), ("cmn_hans_cn", "zh"),
                                    ("en_us", "en"), ("ms_my", "ms"), ("ar_eg", "ar"), ("de_de", "de")])
def test_lang_from_dir(d, lang):
    assert ff.lang_of(d) == lang


def test_lang_and_name_options(tmp_path):
    fx, _ = run(fleurs(tmp_path, lang="mystery"), tmp_path / "o", "--lang", "yue", "--name", "fl_x")
    assert fx["lang"] == "yue" and sorted(os.listdir(tmp_path / "o")) == ["fl_x.json", "fl_x.wav"]


@pytest.mark.parametrize("d,texts", [("es_419", ["Hay 30 plazas.", "Última frase."]), ("yue_hant_hk", ["名額有30個。", "多謝大家。"]), ("ko_kr", ["30명입니다.", "끝입니다."])])
def test_scoring_reads_it(tmp_path, d, texts):
    rows = [(str(k), f"{k}.wav", t) for k, t in enumerate(texts)]
    fx, _ = run(fleurs(tmp_path, rows, lang=d), tmp_path / "o")
    hyp = (" " if d == "es_419" else "").join(texts)
    ev = e2e.score_transcript(hyp, fx)
    assert ev["cer"] == 0 and ev["fact_recall"] == 1.0 and ev["facts_missing"] == []
    assert e2e.score_transcript(hyp[:-3], fx)["cer"] > 0
    assert scoring.summary_checks("## 摘要", fx, hyp)["recap_recall"] == 1.0
    assert e2e.score_lang(fx) == (d.split("_")[0] if d != "es_419" else None)


def test_other_tools_read_it(tmp_path):
    """rescore_case --fixtures 收得到；fixture_lookup 記的名稱就是檔名。"""
    run(fleurs(tmp_path), tmp_path / "o")
    assert list(rescore_case.load_fixtures([str(tmp_path / "o")])) == ["fleurs_es6"]
    assert fixture_lookup.name_of(str(tmp_path / "o" / "fleurs_es6.json")) == "fleurs_es6"


def test_same_input_same_output(tmp_path):
    d = fleurs(tmp_path)
    a, b = run(d, tmp_path / "o", "--dbfs", "-20")[0], run(d, tmp_path / "p", "--dbfs", "-20")[0]
    assert a == b


def test_command_line(tmp_path):
    fleurs(tmp_path)
    p = subprocess.run([sys.executable, ff.__file__, str(tmp_path / "es_419"), "--distinct", "--out", str(tmp_path / "o")], capture_output=True,
                       encoding="utf-8", timeout=60, env=dict(os.environ, PYTHONIOENCODING="utf-8"))
    assert p.returncode == 0 and "fleurs_es4_distinct.wav" in p.stdout, p.stderr
