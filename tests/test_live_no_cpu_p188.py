"""P188：即時稿 SenseVoice／Qwen3-ASR 這片失敗時不退到 CPU (voice_pipeline._live_npu_fallback，12-15 修正 3ce6750、5c21bcf)。
只測現有產品程式；stt_worker、sv_worker、qwen_worker、speech_to_text 全換成假的，不載模型、不連 NPU、不連網路。
未用真實資料驗證；未在 Windows／Pi 驗證。"""
import os
import sys
import types

import numpy as np
import pytest

sys.modules.setdefault("config", types.SimpleNamespace(WHISPER_MODEL_SIZE="small", WHISPER_DEVICE="cpu", WHISPER_COMPUTE_TYPE="int8",
                                                       DEFAULT_TTS_VOICE="zh-TW-HsiaoChenNeural", DATA_DIR="/tmp"))
import voice_pipeline as vp  # noqa: E402
import qwen_worker  # noqa: E402
import sv_worker  # noqa: E402
import stt_worker as stt_mod  # noqa: E402
from asr_language import whisper_language  # noqa: E402

AUDIO = np.zeros(1600, dtype=np.float32)
USB = "alsa_input.usb-GeneralPlus_USB_Audio_Device-00.mono-fallback"
BT = "bluez_input_internal.A0_D1_2A_42_12_34.0"
RAW = "  你好  "
WHO = {"qwen06": "Qwen3-ASR", "qwen17": "Qwen3-ASR", "sensevoice": "SenseVoice"}

FAIL_MSGS = ["", "boom", "worker died (exit -9)", "timeout 60s", "模型沒載入", "Qwen3-ASR 子行程沒回應"]
STT_RESULTS = ["ok", "raise", "none", "no_text"]
# (語系, HEF 檔名, 收音來源, 期望傳給 stt_worker 的 language, id)
LANGS = [("ms", "medium_whisper.hef", BT, "ms", "ms_med_bt"), ("ms", "medium_whisper.hef", USB, "id", "ms_med_usb"),
         ("ms", "small_whisper.hef", BT, "id", "ms_small_bt"), ("auto", "medium_whisper.hef", BT, None, "auto"),
         ("zh", "", "", "zh", "zh_nohef"), ("ar", "small_whisper.hef", USB, "ar", "ar_usb")]


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for k in list(os.environ):
        if k.startswith("PI5_"):
            monkeypatch.delenv(k)


class Calls:
    def __init__(self):
        self.stt = []
        self.speech = []


@pytest.fixture
def calls(monkeypatch):
    c = Calls()

    def speech(*a, **k):
        c.speech.append((a, k))
        return "CPU-TEXT"
    monkeypatch.setattr(vp, "speech_to_text", speech)
    return c


def _install(monkeypatch, calls, engine, fail_msg, stt_result):
    def boom(*a, **k):
        raise RuntimeError(fail_msg)
    monkeypatch.setattr(qwen_worker.qwen_worker, "transcribe", boom)
    monkeypatch.setattr(sv_worker.sv_worker, "transcribe", boom)

    def stt(audio, language=None, split_sec=None, **k):
        calls.stt.append({"language": language, "split_sec": split_sec})
        if stt_result == "raise":
            raise RuntimeError("NPU busy")
        if stt_result == "none":
            return None
        if stt_result == "no_text":
            return {"model": "Whisper-Small", "vad": "v"}
        return {"text": RAW, "model": "Whisper-Small", "vad": "VAD-X"}
    monkeypatch.setattr(stt_mod.stt_worker, "transcribe", stt)


@pytest.mark.parametrize("engine", ["sensevoice", "qwen06", "qwen17"])
@pytest.mark.parametrize("stt_result", STT_RESULTS)
@pytest.mark.parametrize("fail_msg", FAIL_MSGS, ids=[f"m{i}" for i in range(len(FAIL_MSGS))])
@pytest.mark.parametrize("lang,hef,src,want,lid", LANGS, ids=[x[4] for x in LANGS])
def test_live_failure_never_uses_cpu(monkeypatch, calls, engine, stt_result, fail_msg, lang, hef, src, want, lid):
    _install(monkeypatch, calls, engine, fail_msg, stt_result)
    monkeypatch.setenv("PI5_WHISPER_HEF", "/models/" + hef if hef else "")
    info = {}
    out = vp._speech_to_text_live(AUDIO, engine, info_out=info, language=lang, split_sec=4.5, source=src)
    assert calls.speech == []                                          # speech_to_text 一次都不能被呼叫
    assert len(calls.stt) == 1 and calls.stt[0]["language"] == want and calls.stt[0]["split_sec"] == 4.5
    assert want == whisper_language(lang, os.path.basename(os.environ.get("PI5_WHISPER_HEF", "")), usb=vp.is_usb_source(src)) or want is None
    who = WHO[engine]
    if stt_result == "ok":
        assert out == vp.clean_stt_segment(RAW) == "你好"
        assert f"NPU；{who} 這片失敗" in info["engine"] and info["vad"] == "VAD-X"
    else:
        assert out == ""
        assert info["engine"] == vp.LIVE_SKIP_LABEL.format(who=who)
        assert "CPU" in info["engine"] and "faster-whisper" not in info["engine"] and who in info["engine"]


@pytest.mark.parametrize("engine", ["sensevoice", "qwen06", "qwen17"])
@pytest.mark.parametrize("stt_result", ["ok", "raise"])
def test_public_wrapper_no_cpu_and_info_none(monkeypatch, calls, engine, stt_result):
    _install(monkeypatch, calls, engine, "x", stt_result)
    out = vp.speech_to_text_live(AUDIO, engine, info_out=None, language="zh")   # info_out=None 不能炸
    assert out == ("你好" if stt_result == "ok" else "")
    assert calls.speech == []


def test_skip_label_has_who_placeholder():
    assert "{who}" in vp.LIVE_SKIP_LABEL and "faster-whisper" not in vp.LIVE_SKIP_LABEL
    assert vp.LIVE_SKIP_LABEL.format(who="Qwen3-ASR").startswith("略過（Qwen3-ASR")


def test_fallback_hailo_post_label_on_success(monkeypatch, calls):
    _install(monkeypatch, calls, "qwen06", "x", "ok")
    info = {}
    vp._speech_to_text_live(AUDIO, "qwen06", info_out=info, language="zh")
    assert info["post"] == vp.HAILO_POST_LABEL and info["engine"].startswith("Hailo-10H Whisper-Small")


@pytest.mark.parametrize("lang,hef,src,want,lid", LANGS, ids=[x[4] for x in LANGS])
def test_whisper_engine_still_uses_speech_to_text(monkeypatch, calls, lang, hef, src, want, lid):
    """engine=whisper 不在這次修正範圍：照舊走 speech_to_text，沒被改到。"""
    _install(monkeypatch, calls, "whisper", "x", "ok")
    monkeypatch.setenv("PI5_WHISPER_HEF", hef)
    out = vp._speech_to_text_live(AUDIO, "whisper", language=lang, source=src, split_sec=3.0)
    assert out == "CPU-TEXT" and len(calls.speech) == 1 and calls.stt == []
    a, k = calls.speech[0]
    if want:
        assert k["language"] == want and k["split_sec"] == 3.0
    else:
        assert "language" not in k


def test_success_paths_do_not_touch_fallback(monkeypatch, calls):
    """Qwen／SenseVoice 成功時不碰 stt_worker 和 speech_to_text。"""
    _install(monkeypatch, calls, "qwen06", "x", "ok")
    monkeypatch.setattr(qwen_worker.qwen_worker, "transcribe", lambda a, e, l: {"text": "好", "raw_text": "好", "inference_time_ms": 1})
    monkeypatch.setattr(sv_worker.sv_worker, "transcribe", lambda a, **k: {"text": "好", "raw_text": "好", "lang": "zh", "emotion": "", "inference_time_ms": 1})
    assert vp._speech_to_text_live(AUDIO, "qwen06", language="zh") == "好"
    assert vp._speech_to_text_live(AUDIO, "sensevoice", language="zh") == "好"
    assert calls.stt == [] and calls.speech == []
