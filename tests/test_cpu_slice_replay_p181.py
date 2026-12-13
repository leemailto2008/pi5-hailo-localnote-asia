"""P181：cpu_slice_replay (CPU 引擎即時切片重放)。假 worker、假服務狀態，不連網路、不載模型；PI5_* 清掉。
真依賴 (rapidfuzz／jieba／opencc) 沒裝的環境，用到真評分的測試會 skip；其餘測試把 score 換成假的。"""
import io
import json
import os
import wave

import numpy as np
import pytest

import ab_decide
import ab_table
import cpu_slice_replay as csr

SR = 16000


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    csr.setup_path(ROOT)        # voice_pipeline 要 import config (telegram_agent)
    for k in list(os.environ):
        if k.startswith("PI5_"):
            monkeypatch.delenv(k)


def tone_with_gaps(total_s=40.0, gap_every=6.0, gap_s=0.6, lead_silence=0.0):
    """220 Hz 正弦波；每 gap_every 秒有一段 gap_s 秒的靜音 (第一段在 gap_every 秒)；開頭 lead_silence 秒全靜音。"""
    t = np.arange(int(total_s * SR)) / SR
    x = (0.3 * np.sin(2 * np.pi * 220 * t) * 32767).astype(np.int16)
    k = 1
    while k * gap_every < total_s:
        a = int(k * gap_every * SR)
        x[a:a + int(gap_s * SR)] = 0
        k += 1
    x[:int(lead_silence * SR)] = 0
    return x


def in_silence(pcm, idx, half=0.1):
    """切點 idx 前後 half 秒內樣本全是 0。"""
    w = pcm[max(0, idx - int(half * SR)):idx + int(half * SR)]
    return bool(np.all(w == 0))


def write_wav(path, pcm):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())


class FakeWorker:
    def __init__(self, texts=None):
        self.segs = []
        self.texts = texts
        self.shut = 0
        self.fail_at = None

    def transcribe(self, seg, lang):
        if self.fail_at is not None and len(self.segs) == self.fail_at:
            raise RuntimeError("boom")
        self.segs.append(seg)
        i = len(self.segs) - 1
        t = self.texts[i % len(self.texts)] if self.texts else f"片{i}"
        return {"text": f" {t} ", "inference_time_ms": 1500}

    def shutdown(self):
        self.shut += 1


def spy_bounds():
    from voice_pipeline import slice_bounds
    calls = []

    def f(c, first=False):
        calls.append((c, first))
        return slice_bounds(c, first=first)
    return f, calls


# ---- 切法 ----

@pytest.mark.parametrize("chunk,first_b,rest_b", [(5.5, (3.0, 7.0), (3.0, 7.0)), (8, (5.0, 7.0), (4.0, 9.5))], ids=["c5.5", "c8"])
def test_cuts_in_silence_and_bounds(chunk, first_b, rest_b):
    pcm = tone_with_gaps()
    f, calls = spy_bounds()
    cuts = csr.cuts_for(pcm, chunk, slice_bounds=f)
    assert len(cuts) >= 4
    assert cuts[0][2] == first_b
    assert all(c[2] == rest_b for c in cuts[1:-1])
    assert cuts[-1][2] is None                       # 尾端剩下整段
    assert calls[0] == (chunk, True) and all(c == (chunk, False) for c in calls[1:-1])
    assert sum(n for _, n, _ in cuts) == len(pcm)    # 一個樣本不少
    pos = 0
    for a, n, _ in cuts[:-1]:
        assert a == pos
        assert in_silence(pcm, a + n)                # 切點落在靜音段
        pos += n


@pytest.mark.parametrize("chunk,first_b,rest_b", [(5.5, (3.0, 7.0), (3.0, 7.0)), (8, (5.0, 7.0), (4.0, 9.5))], ids=["c5.5", "c8"])
def test_quiet_previous_slice_uses_first_bounds(chunk, first_b, rest_b):
    pcm = tone_with_gaps(total_s=50.0, lead_silence=12.0)    # 開頭 12 s 全靜音 → 第一片靜音
    f, calls = spy_bounds()
    cuts = csr.cuts_for(pcm, chunk, slice_bounds=f)
    assert cuts[0][2] == first_b
    from audio_splice import pcm16_is_quiet
    a, n, _ = cuts[0]
    assert pcm16_is_quiet(pcm[a:a + n].tobytes())
    assert calls[1] == (chunk, True)                         # 前一片靜音 → 下一片也用 first
    # 靜音之後的有聲片：回到一般範圍
    assert any(c == (chunk, False) for c in calls[2:])


def test_default_bounds_are_product_slice_bounds():
    from voice_pipeline import slice_bounds
    pcm = tone_with_gaps()
    assert csr.cuts_for(pcm, 8) == csr.cuts_for(pcm, 8, slice_bounds=slice_bounds)
    assert slice_bounds(5.5) == (3.0, 7.0) and slice_bounds(8) == (4.0, 9.5)
    assert slice_bounds(5.5, first=True) == (3.0, 7.0) and slice_bounds(8, first=True) == (5.0, 7.0)


def test_silent_slices_not_sent_to_worker(monkeypatch):
    monkeypatch.setattr(csr, "score", lambda ref, hyp, lang: (0.1, 0.2))
    pcm = tone_with_gaps(total_s=50.0, lead_silence=12.0)
    from audio_splice import live_slice_is_quiet
    cuts = csr.cuts_for(pcm, 8)
    w = FakeWorker()
    row = csr.run_chunk(pcm, 8, "zh", w.transcribe, "x")
    assert row["slices"] == len(cuts)
    n_quiet = sum(1 for a, n, _ in cuts if live_slice_is_quiet(pcm[a:a + n].astype(np.float32) / 32768.0))
    assert n_quiet >= 1
    assert len(w.segs) == len(cuts) - n_quiet
    assert all(s.dtype == np.float32 for s in w.segs)


def test_all_silence_sends_nothing(monkeypatch):
    pcm = np.zeros(30 * SR, dtype=np.int16)
    w = FakeWorker()
    monkeypatch.setattr(csr, "score", lambda ref, hyp, lang: (1.0, 1.0))
    row = csr.run_chunk(pcm, 5.5, "en", w.transcribe, "hello")
    assert w.segs == [] and row["hyp"] == ""


# ---- 評分 ----

def test_score_args_per_language(monkeypatch):
    import scoring
    import stage_cer
    seen = {}
    monkeypatch.setattr(scoring, "cer_num", lambda r, h, lang=None: seen.setdefault("cer", []).append(lang) or 0.1)
    monkeypatch.setattr(stage_cer, "wer_num", lambda r, h, spaced=False, numnorm=True, lang=None:
                        seen.setdefault("wer", []).append((spaced, lang)) or 0.2)
    for lg in ("zh", "ja", "yue", "cmn", "ko", "en", "es", "fr", "zh-TW", "ZH_cn"):
        assert csr.score("r", "h", lg) == (0.1, 0.2)
    assert seen["wer"] == [(False, "zh"), (False, "ja"), (False, "yue"), (False, "cmn"), (True, "ko"),
                           (True, "en"), (True, "es"), (True, "fr"), (False, "zh"), (False, "zh")]
    assert seen["cer"] == ["zh", "ja", "yue", "cmn", "ko", "en", "es", "fr", "zh", "zh"]


def test_join_spaced_vs_not():
    assert csr.join_texts(["a", "", "b"], "en") == "a b"
    assert csr.join_texts(["안녕", "하세요"], "ko") == "안녕 하세요"
    for lg in ("zh", "ja", "yue", "cmn"):
        assert csr.join_texts(["你", "好"], lg) == "你好"


def test_fixture_lines_both_shapes():
    assert csr.fixture_lines({"lines": [["A", "x"], {"spk": "B", "text": "y"}]}) == ["x", "y"]


def test_real_score_en_es_number_words():
    pytest.importorskip("rapidfuzz")
    cer, wer = csr.score("tengo tres gatos", "tengo 3 gatos", "es")
    assert wer == 0.0                                   # es 數字詞統一
    cer, wer = csr.score("eight people came", "8 people came", "en")
    assert wer == 0.0 and cer is not None


@pytest.mark.parametrize("lang,ref,hyp", [("zh", "三個人來了", "3個人來了"), ("ja", "三人が来ました", "3人が来ました"),
                                         ("yue", "三個人嚟咗", "3個人嚟咗")])
def test_real_score_nospace_langs(lang, ref, hyp):
    pytest.importorskip("rapidfuzz")
    pytest.importorskip("jieba")
    pytest.importorskip("opencc")
    cer, wer = csr.score(ref, hyp, lang)
    assert cer == 0.0 and wer is not None


def test_ko_cer_same_with_space_or_not():
    """ko 的 ref、hyp 用空格接或直接接，cer_num 值相同或幾乎相同 (不同要寫進報告)。"""
    import scoring
    if scoring.cer_num("가", "가", lang="ko") is None:
        pytest.skip("沒裝 cn2an")
    ref_l = ["안녕하세요 여러분", "오늘 회의를 시작합니다"]
    hyp_l = ["안녕하세요 여러분", "오늘 회으를 시작합니다"]
    a = scoring.cer_num(" ".join(ref_l), " ".join(hyp_l), lang="ko")
    b = scoring.cer_num("".join(ref_l), "".join(hyp_l), lang="ko")
    assert abs(a - b) < 0.02, (a, b)


# ---- main：輸出、ab_table／ab_decide ----

@pytest.fixture
def env(tmp_path, monkeypatch):
    wav = tmp_path / "meet_zh.wav"
    write_wav(wav, tone_with_gaps())
    fx = tmp_path / "fx.json"
    fx.write_text(json.dumps({"lines": [["A", "你好"], ["B", "再見"]]}, ensure_ascii=False), encoding="utf-8")
    w = FakeWorker(["你好", "再見"])
    monkeypatch.setattr(csr, "make_worker", lambda engine: (w.transcribe, w.shutdown))
    monkeypatch.setattr(csr, "busy", lambda: False)
    # 兩個 chunk 給不同分數，讓 ab_decide 有東西比
    monkeypatch.setattr(csr, "score", lambda ref, hyp, lang: (0.10, 0.20))
    return tmp_path, wav, fx, w


def run_main(env_, capsys, *extra, lang="zh", engine="sensevoice", chunks=("5.5", "8")):
    tmp, wav, fx, w = env_
    rc = csr.main([str(tmp), str(wav), str(fx), lang, "--engine", engine, "--chunk", *chunks, *extra])
    return rc, capsys.readouterr().out


def test_ps_lines_parse_in_ab_table(env, capsys):
    rc, out = run_main(env, capsys)
    assert rc == 0
    lines = [l for l in out.splitlines() if l]
    assert len(lines) == 2
    assert lines[0].startswith("PS meet_zh orig c5.5 RESLICE chunk=5.5 lang=zh S0 cer_num 0.1 wer 0.2 片數 ")
    assert lines[1].startswith("PS meet_zh orig c8 RESLICE chunk=8 lang=zh S0 cer_num 0.1 wer 0.2 ")
    for l in lines:
        r = ab_table.parse_line(l)
        assert r["name"] == "meet_zh" and r["pert"] == "orig" and r["lang"] == "zh"
        assert r["cer_num"] == 0.1 and r["wer"] == 0.2
        assert ab_table.classify_line(l) == "ps"
        assert "平均" in l and "最長" in l


def test_name_pert_arms_options(env, capsys):
    rc, out = run_main(env, capsys, "--name", "usb_zh", "--pert", "bt", "--arms", "B,A")
    arms = [ab_table.parse_line(l)["arm"] for l in out.splitlines() if l]
    assert arms == ["B", "A"] and "PS usb_zh bt B RESLICE chunk=5.5" in out


def test_arms_count_mismatch_errors(env, capsys):
    with pytest.raises(SystemExit):
        run_main(env, capsys, "--arms", "A")


def test_ab_decide_reads_two_chunks(env, capsys, tmp_path, monkeypatch):
    scores = iter([(0.12, 0.30), (0.10, 0.25)])      # c5.5 較差、c8 較好
    monkeypatch.setattr(csr, "score", lambda ref, hyp, lang: next(scores))
    rc, out = run_main(env, capsys, lang="en")
    p = tmp_path / "o.out"
    p.write_text(out, encoding="utf-8")
    import io as _io
    buf = _io.StringIO()
    runs, bad, dup, n = ab_table.read_runs([str(p)], {})
    assert n == 2 and not bad
    rc = ab_decide.run(runs, [("c8", "c5.5")], {}, ab_table._scale(runs, "auto"), out=buf)
    assert rc == 0
    assert "meet_zh" in buf.getvalue() and "c8" in buf.getvalue()
    assert ab_decide.main([str(p), "--pairs", "c8:c5.5"]) == 0


def test_json_output(env, capsys, tmp_path):
    jp = tmp_path / "o.json"
    rc, _ = run_main(env, capsys, "--json", str(jp))
    d = json.loads(jp.read_text(encoding="utf-8"))
    assert [r["chunk"] for r in d] == [5.5, 8.0] and [r["arm"] for r in d] == ["c5.5", "c8"]
    for r in d:
        for k in ("bounds", "hyp", "slices", "len_mean", "len_max", "infer_mean_s", "infer_max_s", "wall_s", "cer_num", "wer"):
            assert k in r
    assert d[0]["bounds"] == [3.0, 7.0] and d[1]["bounds"] == [5.0, 7.0]
    assert d[0]["infer_mean_s"] == 1.5


# ---- 服務忙、shutdown ----

def test_busy_prints_stop_and_returns_3(env, capsys, monkeypatch):
    monkeypatch.setattr(csr, "busy", lambda: True)
    rc, out = run_main(env, capsys)
    assert rc == 3
    assert out.strip() == "PS meet_zh orig c5.5 RESLICE STOP busy"
    assert ab_table.classify_line(out.strip()) == "stop"
    assert env[3].segs == []


def test_busy_midway_keeps_first_chunk(env, capsys, monkeypatch):
    seq = iter([False, True])
    monkeypatch.setattr(csr, "busy", lambda: next(seq))
    rc, out = run_main(env, capsys)
    lines = out.strip().splitlines()
    assert rc == 3 and ab_table.classify_line(lines[0]) == "ps" and lines[1].endswith("c8 RESLICE STOP busy")


def test_busy_checks_status_url(monkeypatch):
    class R:
        def __init__(self, st): self.st = st
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self): return json.dumps({"state": self.st}).encode()
    for st, want in (("done", False), ("idle", False), ("error", False), ("recording", True), ("transcribing", True)):
        def fake(url, timeout=0, st=st):
            assert url == csr.STATUS_URL
            return R(st)
        monkeypatch.setattr(csr.urllib.request, "urlopen", fake)
        assert csr.busy() is want
    def boom(url, timeout=0):
        raise OSError("down")
    monkeypatch.setattr(csr.urllib.request, "urlopen", boom)
    assert csr.busy() is True                          # 查不到 → 當成忙
    assert csr.STATUS_URL == "http://127.0.0.1:8000/api/status"


@pytest.mark.parametrize("engine", ["qwen06", "qwen17", "sensevoice"])
def test_shutdown_always_called(env, capsys, engine):
    rc, _ = run_main(env, capsys, engine=engine)
    assert env[3].shut == 1


def test_shutdown_called_on_error(env, capsys):
    env[3].fail_at = 1
    with pytest.raises(RuntimeError):
        run_main(env, capsys)
    assert env[3].shut == 1


def test_shutdown_called_when_busy(env, capsys, monkeypatch):
    monkeypatch.setattr(csr, "busy", lambda: True)
    run_main(env, capsys)
    assert env[3].shut == 1


def test_make_worker_engines(monkeypatch):
    import sys
    import types
    calls = []

    class SV:
        def transcribe(self, seg, lang):
            calls.append(("sv", lang))
            return {"text": "a"}

        def shutdown(self):
            calls.append("sv_shut")

    class QW:
        def transcribe(self, seg, engine, lang):
            calls.append(("qw", engine, lang))
            return {"text": "b"}

        def shutdown(self):
            calls.append("qw_shut")
    monkeypatch.setitem(sys.modules, "sv_worker", types.SimpleNamespace(sv_worker=SV()))
    monkeypatch.setitem(sys.modules, "qwen_worker", types.SimpleNamespace(QwenWorker=QW))
    t, s = csr.make_worker("sensevoice")
    t(None, "zh")
    s()
    t, s = csr.make_worker("qwen17")
    t(None, "en")
    s()
    assert calls == [("sv", "zh"), "sv_shut", ("qw", "qwen17", "en"), "qw_shut"]
