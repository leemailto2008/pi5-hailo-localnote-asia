"""即時逐字稿引擎選擇 (2026-11-13「錄音中也用 SenseVoice」)：偏好存檔、依收音來源決定引擎、SenseVoice 失敗改走 Whisper。"""
import sys
import types

import numpy as np

sys.modules.setdefault("config", types.SimpleNamespace(WHISPER_MODEL_SIZE="small", WHISPER_DEVICE="cpu", WHISPER_COMPUTE_TYPE="int8",
                                                       DEFAULT_TTS_VOICE="zh-TW-HsiaoChenNeural", DATA_DIR="/tmp"))
import voice_pipeline as vp  # noqa: E402
import sv_worker as svw  # noqa: E402

USB = "alsa_input.usb-GeneralPlus_USB_Audio_Device-00.mono-fallback"
BT = "bluez_input_internal.A0_D1_2A_42_12_34.0"


def test_live_engine_uses_sensevoice_only_when_chosen_and_not_bluetooth():
    assert vp.live_asr_engine("sensevoice", USB, sv_on_bt=False) == "sensevoice"
    assert vp.live_asr_engine("sensevoice", "null_sink.monitor", sv_on_bt=False) == "sensevoice"   # e2e 數位直送
    assert vp.live_asr_engine("sensevoice", BT, sv_on_bt=False) == "whisper"     # 藍牙：錄音中不跑 CPU 推論
    assert vp.live_asr_engine("sensevoice", BT, sv_on_bt=True) == "sensevoice"   # 夜間量測用的覆寫
    assert vp.live_asr_engine("whisper", USB, sv_on_bt=True) == "whisper"
    assert vp.live_asr_engine("sensevoice", "", sv_on_bt=False) == "whisper"     # 還不知道來源
    assert vp.live_asr_engine("sensevoice", USB, sv_available=False) == "whisper"   # 這台沒裝 SenseVoice


def test_live_asr_preference_round_trip_and_bad_values(monkeypatch, tmp_path):
    path = tmp_path / "data" / "live_asr.json"
    monkeypatch.setattr(vp, "LIVE_ASR_PATH", str(path))
    assert vp.load_live_asr_preference() == "sensevoice"         # 沒存過：預設 SenseVoice（11-13 使用者決定）
    assert vp.save_live_asr_preference("sensevoice") == "sensevoice"
    assert vp.load_live_asr_preference() == "sensevoice"
    try:
        vp.save_live_asr_preference("gpt")
        raise AssertionError("bad engine accepted")
    except ValueError:
        pass
    assert vp.save_live_asr_preference("whisper") == "whisper"
    assert vp.load_live_asr_preference() == "whisper"            # 使用者選過就照他的
    path.write_text("{not json", encoding="utf-8")
    assert vp.load_live_asr_preference() == "sensevoice"         # 壞檔：用預設
    path.write_text('{"engine": "paraformer"}', encoding="utf-8")
    assert vp.load_live_asr_preference() == "sensevoice"


def test_speech_to_text_live_routes_and_falls_back(monkeypatch):
    audio = np.zeros(16000, dtype=np.float32)
    calls = []
    monkeypatch.setattr(vp, "speech_to_text", lambda a, c=None, info_out=None: calls.append("whisper") or "惠斯珀")
    monkeypatch.setattr(svw.sv_worker, "transcribe", lambda a: {"text": "森斯", "inference_time_ms": 300})
    info = {}
    assert vp.speech_to_text_live(audio, "sensevoice", info_out=info) == "森斯"
    assert info["engine"].startswith("SenseVoiceSmall") and info["post"] == svw.LIVE_POST_LABEL and not calls

    def boom(a):
        raise RuntimeError("sv worker transcribe failed: EOF")
    monkeypatch.setattr(svw.sv_worker, "transcribe", boom)
    import stt_worker as stw
    monkeypatch.setattr(stw.stt_worker, "transcribe", lambda a, language=None, split_sec=None: {"text": "惠斯珀", "model": "Whisper-Medium"})
    info = {}
    assert vp.speech_to_text_live(audio, "sensevoice", info_out=info) == "惠斯珀"   # 這段改用 Hailo Whisper (NPU)
    assert "NPU；SenseVoice 這片失敗" in info["engine"] and not calls                # 不走 speech_to_text (它會退到 CPU)
    assert vp.speech_to_text_live(audio, "whisper") == "惠斯珀"
    assert calls == ["whisper"]


def test_sensevoice_failure_never_falls_back_to_cpu(monkeypatch):
    """12-15 .229：輪流模式 NPU 被 LLM 占著，SenseVoice／Qwen3-ASR 失敗的片原本經 speech_to_text 退到 CPU faster-whisper small。"""
    audio = np.zeros(16000, dtype=np.float32)
    import stt_worker as stw
    monkeypatch.setattr(vp, "speech_to_text", lambda *a, **k: (_ for _ in ()).throw(AssertionError("不可呼叫 speech_to_text")))

    def boom(*a, **k):
        raise RuntimeError("worker failed")
    monkeypatch.setattr(svw.sv_worker, "transcribe", boom)
    monkeypatch.setattr(stw.stt_worker, "transcribe", boom)
    info = {}
    assert vp.speech_to_text_live(audio, "sensevoice", info_out=info) == ""
    assert info["engine"] == vp.LIVE_SKIP_LABEL.format(who="SenseVoice")
    monkeypatch.setattr(stw.stt_worker, "transcribe", lambda *a, **k: None)          # 回不出結果也一樣略過
    assert vp.speech_to_text_live(audio, "sensevoice") == ""


def test_sensevoice_noise_outputs_are_dropped_only_when_marked_and_short(monkeypatch):
    assert vp.sv_is_noise("The.", "<|en|>", "<|EMO_UNKNOWN|>")
    assert vp.sv_is_noise("哈。", "<|zh|>", "<|EMO_UNKNOWN|>")
    assert vp.sv_is_noise("그.", "<|ko|>", "<|EMO_UNKNOWN|>")
    assert vp.sv_is_noise("。", "<|nospeech|>", "<|NEUTRAL|>")
    assert not vp.sv_is_noise("好。", "<|zh|>", "<|NEUTRAL|>")                       # 真人短回覆
    assert not vp.sv_is_noise("第一個議題是韌體更新。", "<|zh|>", "<|EMO_UNKNOWN|>")   # 長的照收
    audio = np.zeros(16000, dtype=np.float32)
    monkeypatch.setattr(vp, "speech_to_text", lambda a, c=None, info_out=None: "不該呼叫")
    monkeypatch.setattr(svw.sv_worker, "transcribe",
                        lambda a: {"text": "The.", "lang": "<|en|>", "emotion": "<|EMO_UNKNOWN|>", "inference_time_ms": 300})
    assert vp.speech_to_text_live(audio, "sensevoice") == ""


def test_speech_to_text_live_hands_raw_sensevoice_result_to_refine(monkeypatch):
    """高精度逐字稿沿用即時結果：SenseVoice 成功時 sv_out 拿到 tokens／timestamps（底噪也照給，由高精度稿自己過濾）；失敗改走 Whisper 時 sv_out 不動。"""
    audio = np.zeros(16000, dtype=np.float32)
    res = {"text": "The.", "raw_text": "The.", "lang": "<|en|>", "emotion": "<|EMO_UNKNOWN|>",
           "tokens": ["The", "."], "timestamps": [0.2, 0.4], "inference_time_ms": 300}
    monkeypatch.setattr(svw.sv_worker, "transcribe", lambda a: res)
    out = {}
    assert vp.speech_to_text_live(audio, "sensevoice", sv_out=out) == ""
    assert out["tokens"] == ["The", "."] and out["timestamps"] == [0.2, 0.4]

    def boom(a):
        raise RuntimeError("sv worker transcribe failed: EOF")
    monkeypatch.setattr(svw.sv_worker, "transcribe", boom)
    import stt_worker as stw
    monkeypatch.setattr(stw.stt_worker, "transcribe", lambda a, language=None, split_sec=None: {"text": "惠斯珀"})
    out = {}
    assert vp.speech_to_text_live(audio, "sensevoice", sv_out=out) == "惠斯珀" and out == {}


def test_source_kind_for_progress_title():
    """網頁錄音進度標題 (12-03)：以前不分來源都寫「藍牙收音中」。"""
    assert vp.source_kind(BT) == "bluetooth"
    assert vp.source_kind(USB) == "usb"
    assert vp.source_kind("alsa_input.usb-GS3_GS3_20180508-00.analog-stereo") == "usb"
    assert vp.source_kind("null_sink.monitor") == "other"   # e2e 數位直送
    assert vp.source_kind("") == "other"
    assert vp.source_kind(None) == "other"


def test_live_chunk_sec_shorter_for_whisper_medium():
    """12-03：Whisper-Medium (HEF 一次 10 s) 錄音時就切 3–7 s，引擎不必再切兩半；SenseVoice、Small 照舊 4–9.5 s。"""
    assert vp.live_chunk_sec("whisper", "Whisper-Medium.hef") == vp.LIVE_CHUNK_SEC_MEDIUM == 5.5
    assert vp.slice_bounds(vp.LIVE_CHUNK_SEC_MEDIUM) == (3.0, 7.0)
    assert vp.live_chunk_sec("sensevoice", "Whisper-Medium.hef") == 8.0
    assert vp.live_chunk_sec("whisper", "Whisper-Small.hef") == 8.0
    assert vp.live_chunk_sec("whisper", "") == 8.0
    assert vp.slice_bounds(8.0) == (4.0, 9.5)


def test_bt_chunk_follows_engine_actually_used_on_bluetooth():
    """12-10 P143 #2／#12：藍牙切片長度看藍牙收音時實際會用的引擎。網頁選 SenseVoice／Qwen3-ASR 但這台用不了而改用
    Whisper-Medium＋中文 → 3–7 s (同直接選 Whisper)；原本照網頁選的引擎算成 4–9.5 s＋切兩半。"""
    M = "Whisper-Medium.hef"
    assert vp.live_chunk_sec_bt("sensevoice", M, "zh", sv_on_bt=False) == 5.5
    assert vp.live_chunk_sec_bt("sensevoice", M, "auto", sv_available=False) == 5.5
    assert vp.live_chunk_sec_bt("qwen06", M, "zh", qwen_available=False) == 5.5
    assert vp.live_chunk_sec_bt("sensevoice", M, "zh", sv_on_bt=True) == 8.0     # 藍牙照樣用 SenseVoice
    assert vp.live_chunk_sec_bt("qwen06", M, "zh") == 8.0
    assert vp.live_chunk_sec_bt("whisper", M, "zh") == 5.5 and vp.live_chunk_sec_bt("whisper", M, "en") == 8.0
    assert vp.live_chunk_sec_bt("sensevoice", M, "en", sv_on_bt=False) == 8.0    # 外語照舊 4–9.5
    assert vp.live_chunk_sec_bt("sensevoice", "Whisper-Small.hef", "zh", sv_on_bt=False) == 8.0


def test_usb_chunk_follows_engine_actually_used_on_usb():
    """12-11：USB 收音＋Whisper-Medium＋中文也用 3–7 s (三份 USB 母帶重放 S0 3–7 s 7.80／7.25／8.71% vs 4–9.5 s＋切兩半 8.96／10.17／11.13%)；
    外語只有西文也 3–7 s (12-13 es_short 5／5)，其他照舊 4–9.5 s；SenseVoice／Qwen3-ASR 在 USB 照常可用 (藍牙的 sv_on_bt 不影響 USB)。"""
    M = "Whisper-Medium.hef"
    assert vp.is_usb_source("alsa_input.usb-GS3_GS3_20180508-00.analog-stereo")
    assert vp.is_usb_source("alsa_input.usb-GeneralPlus_USB_Audio_Device-00.mono-fallback")
    assert not vp.is_usb_source("bluez_input.A0_D1_2A_42_12_34.0") and not vp.is_usb_source("ln_null_sink.monitor")
    assert not vp.is_usb_source("file:/tmp/usb.wav") and not vp.is_usb_source("alsa_input.platform-sound.analog-stereo")
    assert not vp.is_usb_source("") and not vp.is_usb_source(None)
    assert vp.live_chunk_sec_usb("whisper", M, "zh") == 5.5 and vp.live_chunk_sec_usb("whisper", M, "auto") == 5.5
    assert vp.live_chunk_sec_usb("whisper", M, "en") == 5.5                         # 12-13 晚 USB＋英文 (en_short 5／5)
    assert vp.live_chunk_sec_usb("whisper", M, "ja") == 8.0
    assert vp.live_chunk_sec_usb("whisper", M, "es") == 5.5                         # 12-13 USB＋西文 (es_short 5／5)
    assert vp.live_chunk_sec_usb("sensevoice", M, "zh") == 8.0                      # USB 照樣用 SenseVoice
    assert vp.live_chunk_sec_usb("sensevoice", M, "zh", sv_available=False) == 5.5  # 用不了 → Whisper-Medium＋中文
    assert vp.live_chunk_sec_usb("qwen06", M, "zh", qwen_available=False) == 5.5
    assert vp.live_chunk_sec_usb("whisper", "Whisper-Small.hef", "zh") == 8.0


def test_meeting_uses_bt_chunk_of_actual_engine():
    """meeting_minutes 的藍牙切片長度和決定引擎用同一份「這台能不能用」(check_engine_ok)，不再看網頁選的引擎。"""
    import inspect
    import meeting_minutes as mm
    src = inspect.getsource(mm)
    assert "chunk_sec_bt = live_chunk_sec_bt(live_expected, whisper_model, asr_lang, sv_available=ok[\"sv\"], qwen_available=ok[\"qwen\"])" in src
    assert "live_asr_engine(live_expected, rec_stats[\"source\"], sv_available=ok[\"sv\"], qwen_available=ok[\"qwen\"])" in src
    assert "live_chunk_sec(live_expected" not in src


def test_bt_short_slices_and_no_split_by_language():
    """12-03 同事 .229 英文／法文藍牙 WER/CER 變差：3–7 s 短切片只給中文 (zh／auto)；藍牙＋Medium＋外語引擎不切兩半。"""
    M = "Whisper-Medium.hef"
    assert vp.live_chunk_sec("whisper", M, "zh") == 5.5 and vp.live_chunk_sec("whisper", M, "auto") == 5.5
    assert vp.live_chunk_sec("whisper", M, "en") == 8.0 and vp.live_chunk_sec("whisper", M, "fr") == 8.0
    assert vp.live_split_override(BT, "whisper", M, "en") == 0.0
    assert vp.live_split_override(BT, "whisper", M, "fr") == 0.0
    assert vp.live_split_override(BT, "whisper", M, "zh") is None
    assert vp.live_split_override(BT, "whisper", M, "auto") is None
    assert vp.live_split_override(USB, "whisper", M, "en") == 0.0             # 英文數位／USB 也不切 (12-04)
    assert vp.live_split_override(USB, "whisper", M, "fr") is None            # 法文數位照切
    assert vp.live_split_override(USB, "whisper", M, "zh") is None
    assert vp.live_split_override("null_sink.monitor", "whisper", M, "en") == 0.0
    assert vp.live_split_override(USB, "sensevoice", M, "en") is None
    assert vp.live_split_override("null_sink.monitor", "whisper", M, "fr") is None
    assert vp.live_split_override(BT, "sensevoice", M, "en") is None
    assert vp.live_split_override(BT, "whisper", "Whisper-Small.hef", "en") is None


def test_bt_short_slices_for_cjk():
    """12-11：藍牙＋Whisper-Medium＋日／韓／粵也 3–7 s、引擎照常 (不再「外語一律不切」)：母帶重放 S0 4–9.5 s 不切 最差
    (日 18.31 vs 3–7 s 9.85、韓 18.21 vs 13.57、粵 21.58 vs 20.13)。USB 只有中文改 3–7 s；英法照舊。"""
    M = "Whisper-Medium.hef"
    for lang in ("ja", "ko", "yue", "ar"):                                     # ar：12-13 藍牙 ar_short 5／5
        assert vp.live_chunk_sec_bt("whisper", M, lang) == 5.5
        assert vp.live_chunk_sec_bt("sensevoice", M, lang, sv_on_bt=False) == 5.5
        assert vp.live_split_override(BT, "whisper", M, lang) is None
        assert vp.live_chunk_sec_usb("whisper", M, lang) == 8.0
    for lang in ("en", "fr", "es", "ms"):
        assert vp.live_chunk_sec_bt("whisper", M, lang) == 8.0
        assert vp.live_split_override(BT, "whisper", M, lang) == 0.0
    assert vp.live_chunk_sec("whisper", M, "ja") == 8.0                        # 預設 langs＝中文 (USB)


def test_digital_short_slices_for_korean():
    """12-11：數位直送／檔案直送＋Whisper-Medium＋韓文 3–7 s (FLEURS 韓文 原音＋4 擾動 5／5 場 3–7 s 較好，平均 -4.66 點)；其他語系照舊 4–9.5 s。"""
    M = "Whisper-Medium.hef"
    assert vp.live_chunk_sec_digital("whisper", M, "ko") == 5.5 and vp.live_chunk_sec_digital("whisper", M, "es") == 5.5
    assert vp.live_chunk_sec_digital("qwen06", M, "ko", qwen_available=False) == 5.5     # 回退到 Whisper 也一樣
    assert vp.live_chunk_sec_digital("sensevoice", M, "ko") == 8.0                       # SenseVoice 照常
    assert vp.live_chunk_sec_digital("whisper", M, "yue") == 5.5                          # 12-12 粵語 (yue_short 5／5)
    for lang in ("ms", "ar"):                                                             # 12-13 馬來、阿拉伯 (ms_short／ar_short 5／5)
        assert vp.live_chunk_sec_digital("whisper", M, lang) == 5.5, lang
    for lang in ("auto", "zh", "en", "ja", "fr"):
        assert vp.live_chunk_sec_digital("whisper", M, lang) == 8.0, lang
    assert vp.live_chunk_sec_digital("whisper", "Whisper-Small.hef", "ko") == 8.0
