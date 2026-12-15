"""Qwen3-ASR (0.6B／1.7B，CPU) 當語音辨識引擎 (2026-12-07 Andrew：即時稿、高精度稿四種引擎都可選，語系不綁定)。
常駐程式用假的 Python 腳本代替 (協定同 tools/qwen_asr/qwen_asr_serve.c)。"""
import os
import sys
import textwrap
import types

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "code_dispatcher"))
sys.modules.setdefault("config", types.SimpleNamespace(WHISPER_MODEL_SIZE="small", WHISPER_DEVICE="cpu", WHISPER_COMPUTE_TYPE="int8",
                                                       DEFAULT_TTS_VOICE="zh-TW-HsiaoChenNeural", DATA_DIR="/tmp"))
import qwen_worker as qw  # noqa: E402
import voice_pipeline as vp  # noqa: E402

USB = "alsa_input.usb-GeneralPlus_USB_Audio_Device-00.mono-fallback"
BT = "bluez_input_internal.A0_D1_2A_42_12_34.0"

FAKE_SERVE = textwrap.dedent('''
    import sys, wave
    sys.stdout.reconfigure(encoding="utf-8", newline="\\n")
    print("READY\\t321", flush=True)
    for line in sys.stdin.buffer:
        line = line.decode("utf-8").rstrip("\\r\\n")
        if not line:
            break
        path, _, lang = line.partition("\\t")
        if lang == "Klingon":
            print("ERR\\tunsupported language: Klingon", flush=True)
            continue
        with wave.open(path, "rb") as w:
            n = w.getnframes()
        print(f"OK\\t42\\t{sys.argv[1]} {lang or 'auto'} {n} 軟體", flush=True)
''')


@pytest.fixture
def worker(tmp_path, monkeypatch):
    fake = tmp_path / "fake_serve.py"
    fake.write_text(FAKE_SERVE, encoding="utf-8")
    monkeypatch.setattr(qw, "check_available", lambda engine: None)
    monkeypatch.setattr(qw, "serve_command", lambda engine: [sys.executable, str(fake), engine])
    monkeypatch.setattr(qw, "QWEN_DIR", str(tmp_path))
    monkeypatch.setattr(qw, "no_speech", lambda audio: False)      # 預設當作有語音 (VAD 另外測)
    w = qw.QwenWorker()
    yield w
    w.shutdown()


def test_parse_reply():
    assert qw.parse_reply("OK\t1234\t好，我們開始。\n") == {"text": "好，我們開始。", "inference_time_ms": 1234}
    assert qw.parse_reply("OK\t7\t\n") == {"text": "", "inference_time_ms": 7}          # 沒有字 (靜音)
    assert qw.parse_reply("OK\t7\ta\tb\n")["text"] == "a\tb"                          # 只切前兩個 Tab
    for bad in ("ERR\ttranscribe failed: x\n", "OK\tabc\ttext\n", "READY\t12\n", "\n"):
        with pytest.raises(RuntimeError):
            qw.parse_reply(bad)


def test_to_pcm16_accepts_float_and_int16():
    f = np.array([0.0, 0.5, -1.0, 2.0], dtype=np.float32)        # 超出範圍的夾住
    assert np.frombuffer(qw.to_pcm16(f), dtype="<i2").tolist() == [0, 16383, -32767, 32767]
    i = np.array([0, 100, -200], dtype=np.int16)
    assert np.frombuffer(qw.to_pcm16(i), dtype="<i2").tolist() == [0, 100, -200]


def test_language_names_cover_every_language_choice():
    import asr_language as al
    assert qw.language_name("auto") == "" and qw.language_name("") == ""        # 自動偵測：不指定
    assert qw.language_name("zh") == "Chinese" and qw.language_name("yue") == "Cantonese" and qw.language_name("ms") == "Malay"
    assert set(qw.LANG_NAMES) == set(al.ASR_LANG_CHOICES) - {"auto"}             # 網頁的每個語系 Qwen3-ASR 都有對應名稱


def _write_safetensors(path, n_bytes: int, truncate_to: int = None) -> None:
    """寫一個最小的 safetensors 檔 (一個張量 n_bytes)；truncate_to＝只寫前幾個 byte (模擬下載到一半)。"""
    import json as _json
    import struct as _struct
    head = _json.dumps({"w": {"dtype": "U8", "shape": [n_bytes], "data_offsets": [0, n_bytes]}}).encode()
    blob = _struct.pack("<Q", len(head)) + head + bytes(n_bytes)
    path.write_bytes(blob if truncate_to is None else blob[:truncate_to])


def test_check_available(tmp_path, monkeypatch):
    monkeypatch.setattr(qw, "QWEN_DIR", str(tmp_path))
    assert "qwen_asr_serve" in qw.check_available("qwen06")                     # 還沒裝
    (tmp_path / qw.SERVE_BIN).write_text("x")
    assert "沒有模型" in qw.check_available("qwen06")
    mdir = tmp_path / qw.MODELS["qwen06"]
    mdir.mkdir()
    (mdir / "vocab.json").write_text("{}")
    assert "不完整" in qw.check_available("qwen06")
    _write_safetensors(mdir / "model.safetensors", 64)
    assert qw.check_available("qwen06") is None
    assert qw.check_available("qwen17") is not None                             # 另一個模型沒裝
    assert qw.check_available("whisper") is not None and not qw.is_qwen("whisper") and qw.is_qwen("qwen17")


def test_worker_transcribes_restarts_on_model_change_and_reports_errors(worker):
    audio = np.full(16000, 0.25, dtype=np.float32)
    res = worker.transcribe(audio, "qwen06", "zh")
    assert res["raw_text"] == "qwen06 Chinese 16000 軟體" and res["inference_time_ms"] == 42 and res["engine"] == "qwen06"
    pid = worker._proc.pid
    assert worker.transcribe(audio[:8000], "qwen06", "auto")["raw_text"] == "qwen06 auto 8000 軟體"
    assert worker._proc.pid == pid                                              # 同一個模型：常駐程式沿用
    assert worker.transcribe(audio, "qwen17", "en")["raw_text"].startswith("qwen17 English")
    assert worker._proc.pid != pid                                              # 換模型：重啟
    worker._proc.kill()
    worker._proc.wait()
    assert worker.transcribe(audio, "qwen17", "ja")["text"] == "qwen17 Japanese 16000 軟體"   # 掛掉後自動重啟；日文不做簡轉繁
    worker.shutdown()
    assert worker._proc is None and not os.path.exists(worker._wav)             # 暫存音檔也清掉


def test_worker_error_reply_raises(worker, monkeypatch):
    monkeypatch.setitem(qw.LANG_NAMES, "fr", "Klingon")
    with pytest.raises(RuntimeError, match="unsupported language"):
        worker.transcribe(np.zeros(1600, dtype=np.float32), "qwen06", "fr")
    assert worker.transcribe(np.zeros(1600, dtype=np.float32), "qwen06", "en")["raw_text"].startswith("qwen06 English")   # 之後照常


def test_worker_unavailable_raises(tmp_path, monkeypatch):
    monkeypatch.setattr(qw, "QWEN_DIR", str(tmp_path / "nowhere"))
    with pytest.raises(RuntimeError, match="不能用"):
        qw.QwenWorker().transcribe(np.zeros(1600, dtype=np.float32), "qwen06")


def test_worker_idle_exit(worker, monkeypatch):
    monkeypatch.setattr(qw, "IDLE_EXIT_SEC", 0.0)
    worker.transcribe(np.zeros(1600, dtype=np.float32), "qwen06")
    proc = worker._proc
    proc.wait(timeout=15)                                                       # 閒置檢查每 5 s 一次
    assert worker._proc is None


def test_live_engine_choice_with_qwen():
    assert set(vp.LIVE_ASR_CHOICES) == {"whisper", "sensevoice", "qwen06", "qwen17"}
    assert vp.live_asr_engine("qwen06", USB) == "qwen06" and vp.live_asr_engine("qwen17", BT) == "qwen17"   # 藍牙也照選的
    assert vp.live_asr_engine("qwen06", USB, qwen_available=False) == "whisper"     # 這台沒裝：用 Whisper
    assert vp.live_asr_engine("qwen06", "") == "whisper"                             # 還不知道收音來源
    assert vp.live_asr_engine("qwen06", USB, sv_available=False) == "qwen06"         # SenseVoice 能不能用跟它無關
    assert vp.live_uses_npu("whisper") and vp.live_uses_npu(None)
    assert not vp.live_uses_npu("sensevoice") and not vp.live_uses_npu("qwen06") and not vp.live_uses_npu("qwen17")


def test_speech_to_text_live_routes_qwen_and_falls_back(monkeypatch):
    audio = np.zeros(16000, dtype=np.float32)
    calls = []
    monkeypatch.setattr(vp, "speech_to_text", lambda a, c=None, info_out=None, **kw: calls.append(kw.get("language")) or "惠斯珀")
    monkeypatch.setattr(qw.qwen_worker, "transcribe",
                        lambda a, engine, language="auto": {"text": "千問", "raw_text": "千问", "inference_time_ms": 900, "engine": engine})
    info, out = {}, {}
    assert vp.speech_to_text_live(audio, "qwen06", info_out=info, sv_out=out, language="zh") == "千問"
    assert info["engine"].startswith("Qwen3-ASR-0.6B") and info["post"] == qw.LIVE_POST_LABEL and not calls
    assert out == {"qtext": "千問", "qraw": "千问"}                                   # 給高精度稿沿用、分階段 CER 用

    def boom(a, engine, language="auto"):
        raise RuntimeError("qwen worker transcribe failed: EOF")
    monkeypatch.setattr(qw.qwen_worker, "transcribe", boom)
    import stt_worker as stw
    langs = []
    monkeypatch.setattr(stw.stt_worker, "transcribe",
                        lambda a, language=None, split_sec=None: langs.append(language) or {"text": "惠斯珀"})
    out2 = {}
    assert vp.speech_to_text_live(audio, "qwen17", sv_out=out2, language="fr") == "惠斯珀"   # 這段改用 Hailo Whisper (只用 NPU)
    assert langs == ["fr"] and not calls and out2 == {}                                   # 不走 speech_to_text (會退到 CPU)

    def npu_busy(*a, **k):
        raise RuntimeError("HAILO_OUT_OF_PHYSICAL_DEVICES")
    monkeypatch.setattr(stw.stt_worker, "transcribe", npu_busy)                           # 輪流模式：LLM 占著 NPU
    info = {}
    assert vp.speech_to_text_live(audio, "qwen06", info_out=info, language="ar") == "" and not calls
    assert info["engine"] == vp.LIVE_SKIP_LABEL.format(who="Qwen3-ASR")


def test_premap_route_treats_qwen_like_sensevoice(monkeypatch):
    import meeting_minutes as mm
    monkeypatch.setattr(mm, "premap_alt_lang_ok", lambda lang: True)
    monkeypatch.setattr(mm, "SUMMARY_PREMAP_WHISPER_CPU", False)
    assert mm.premap_alt_route("qwen06", False, "zh", False) == "hailo"             # 即時稿在 CPU：LLM 常駐 NPU，錄音中可預先整理
    assert mm.premap_alt_route("qwen17", False, "zh", False) == "hailo"
    assert mm.premap_alt_route("sensevoice", False, "zh", False) == "hailo"
    assert mm.premap_alt_route("whisper", False, "zh", False) == "stop_whisper"
    assert mm.premap_alt_route("qwen06", True, "zh", False) == "stop_whisper"       # LLM 已被卸掉 (退到 Whisper)
    assert mm.premap_alt_route(None, False, "zh", False) == "wait"


def test_forced_language_falls_back_to_auto_when_vad_finds_no_speech(worker, monkeypatch):
    """指定語言時模型對沒人講話的片會硬吐一句 (中文「嗯。」)；VAD 找不到語音就改用自動偵測送，模型自己輸出空字串。"""
    audio = np.zeros(16000, dtype=np.float32)
    monkeypatch.setattr(qw, "no_speech", lambda a: True)
    res = worker.transcribe(audio, "qwen06", "zh")
    assert res["raw_text"].startswith("qwen06 auto") and res["lang_sent"] == ""        # 沒有語音：不指定語言
    monkeypatch.setattr(qw, "no_speech", lambda a: False)
    res = worker.transcribe(audio, "qwen06", "zh")
    assert res["raw_text"].startswith("qwen06 Chinese") and res["lang_sent"] == "Chinese"
    calls = []
    monkeypatch.setattr(qw, "no_speech", lambda a: calls.append(1) or True)
    assert worker.transcribe(audio, "qwen06", "auto")["lang_sent"] == "" and not calls   # 本來就自動偵測：不必跑 VAD


def test_no_speech_uses_whisper_vad(monkeypatch):
    import hailo_whisper.engine as eng
    seen = []

    def fake(audio, sr=16000):
        seen.append((audio.dtype.kind, float(np.max(np.abs(audio)))))
        return fake.out
    monkeypatch.setattr(eng, "speech_seconds", fake)
    fake.out = 0.0
    assert qw.no_speech(np.full(1600, 16384, dtype=np.int16)) is True
    assert seen[-1][0] == "f" and seen[-1][1] == pytest.approx(0.5)                     # int16 先轉成 −1～1 的浮點數再給 VAD
    fake.out = 1.2
    assert qw.no_speech(np.zeros(1600, dtype=np.float32)) is False
    fake.out = None                                                                      # VAD 不能用：照指定語言送
    assert qw.no_speech(np.zeros(1600, dtype=np.float32)) is False


def test_check_available_rejects_partial_download_and_missing_shards(tmp_path, monkeypatch):
    """12-07 .228：1.7B 還在下載 (第 1 片 1.1／4.2 GB、第 2 片還沒有) 選單就顯示可選。"""
    monkeypatch.setattr(qw, "QWEN_DIR", str(tmp_path))
    (tmp_path / qw.SERVE_BIN).write_text("x")
    mdir = tmp_path / qw.MODELS["qwen17"]
    mdir.mkdir()
    (mdir / "vocab.json").write_text("{}")
    _write_safetensors(mdir / "model-00001-of-00002.safetensors", 4096, truncate_to=1200)     # 下載到一半
    reason = qw.check_available("qwen17")
    assert reason and "model-00002-of-00002.safetensors" in reason                              # 第 2 片還沒有
    _write_safetensors(mdir / "model-00002-of-00002.safetensors", 512)
    reason = qw.check_available("qwen17")
    assert reason and "model-00001-of-00002.safetensors 不完整" in reason                       # 第 1 片大小不夠
    _write_safetensors(mdir / "model-00001-of-00002.safetensors", 4096)                         # 下載完
    assert qw.check_available("qwen17") is None
    (mdir / "model-00002-of-00002.safetensors").write_bytes(b"garbage")                         # 不是 safetensors
    assert "不是完整的 safetensors" in qw.check_available("qwen17")
