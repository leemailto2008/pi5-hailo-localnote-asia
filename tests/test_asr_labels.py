# -*- coding: utf-8 -*-
"""網頁顯示的 ASR／VAD 組合 (2026-11-11 使用者要求：每一區都要標出實際用了哪個 ASR、串了什麼 VAD)。"""
import sys
import types

import meeting_minutes as mm
import refine_transcript as rt
import voice_pipeline as vp


def test_stt_combo_single_engine_and_slicing():
    combo = mm.SttCombo(slicing=mm.live_slicing_label(8.0))
    for _ in range(3):
        combo.add({"engine": "Hailo-10H Whisper-Small（NPU）", "vad": "Silero VAD 語音閘門", "post": "OpenCC s2twp"})
    d = combo.describe()
    assert d["stt_engine"] == "Hailo-10H Whisper-Small（NPU）"
    assert d["stt_vad"].startswith("Silero VAD 語音閘門；停頓處切片 4–9.5 秒")
    assert d["stt_post"] == "OpenCC s2twp"


def test_stt_combo_lists_counts_when_engines_mixed():
    combo = mm.SttCombo()
    combo.add({"engine": "Hailo-10H Whisper-Small（NPU）"})
    combo.add({"engine": "Hailo-10H Whisper-Small（NPU）"})
    combo.add({"engine": "faster-whisper small int8（CPU，beam 1）"})
    combo.add({})
    assert combo.describe()["stt_engine"] == "Hailo-10H Whisper-Small（NPU） 2 段、faster-whisper small int8（CPU，beam 1） 1 段"


def test_slice_bounds_match_recorder_formula():
    assert vp.slice_bounds(8.0) == (4.0, 9.5)
    assert vp.slice_bounds(5.0) == (3.0, 6.5)
    assert vp.slice_bounds(8.0, first=True) == (5.0, 7.0)       # 第一片 5–7 s：首字不必等 9.5 s 緩衝
    assert vp.slice_bounds(9.0, first=True) == (5.0, 7.0)
    assert vp.slice_bounds(3.0, first=True) == (3.0, 4.5)       # 本來就比第一片上限短：不變


def test_speech_to_text_reports_hailo_engine(monkeypatch):
    class FakeWorker:
        def transcribe(self, audio, language=None, split_sec=None):
            return {"text": "大家好", "model": "Whisper-Small", "vad": "Silero VAD 語音閘門"}

    monkeypatch.setitem(sys.modules, "stt_worker", types.SimpleNamespace(stt_worker=FakeWorker()))
    info = {}
    import numpy as np
    assert vp.speech_to_text(np.zeros(16000, dtype=np.float32), info_out=info) == "大家好"
    assert info == {"engine": "Hailo-10H Whisper-Small（NPU）", "vad": "Silero VAD 語音閘門", "post": vp.HAILO_POST_LABEL}


def test_refine_labels_follow_module_settings(monkeypatch):
    labels = rt.pipeline_labels()
    assert labels["asr"].startswith("SenseVoiceSmall int8")
    assert f"最短靜音 {rt.VAD_MIN_SILENCE_S:g} s" in labels["vad"]
    assert "CAM++ 逐句分群" in labels["diarize"]
    monkeypatch.setattr(rt, "DIARIZE_METHOD", "pyannote")
    assert rt.pipeline_labels()["diarize"].startswith("pyannote-3.0")


def test_hailo_vad_label_reports_disabled_gate(monkeypatch):
    from hailo_whisper import engine
    monkeypatch.setattr(engine, "WHISPER_VAD", False)
    assert "關閉" in engine.vad_label()


def _slice(peak_db: float, rms_db: float, seconds: float = 6.0):
    """指定峰值與 RMS (dBFS) 的 6 秒切片：隨機訊號調到 RMS，再放一個峰值樣本 (快篩只看這兩個數)。"""
    import numpy as np
    x = np.random.default_rng(1).standard_normal(int(16000 * seconds))
    x *= 10 ** (rms_db / 20) / np.sqrt(np.mean(x ** 2))
    x = np.clip(x, -10 ** (peak_db / 20), 10 ** (peak_db / 20))
    x[len(x) // 2] = 10 ** (peak_db / 20)
    return x.astype(np.float32)


def test_live_gate_skips_room_noise_but_keeps_quiet_speech():
    """2026-11-14 sim_gate.py：GS3 房間底噪 (峰值 ≤ -47 dB、RMS ≤ -78 dB) 照樣擋；
    說話聲小 30 dB 的切片 (中位數峰值 -35 dB、RMS -60 dB，SenseVoice 聽得懂) 舊門檻整片丟掉，不能再擋。"""
    import numpy as np
    assert mm.live_slice_is_quiet(_slice(-47.0, -78.0))
    assert mm.live_slice_is_quiet(np.zeros(0, dtype=np.float32))
    assert not mm.live_slice_is_quiet(_slice(-35.0, -60.0))
    assert not mm.live_slice_is_quiet(_slice(-43.0, -66.0))     # 小 35 dB 的 p10 切片
    assert not mm.live_slice_is_quiet(_slice(-5.0, -30.0))      # 一般音量


def test_pcm16_gate_matches_float_gate():
    """切片器用 16-bit PCM 判斷剛切下的是不是靜音片（是 → 下一片用短切片）。"""
    import numpy as np
    for peak_db, rms_db in ((-47.0, -78.0), (-35.0, -60.0), (-5.0, -30.0)):
        x = _slice(peak_db, rms_db)
        pcm = (x * 32768).astype("<i2").tobytes()
        assert vp.pcm16_is_quiet(pcm) == mm.live_slice_is_quiet(x)
    assert vp.pcm16_is_quiet(np.zeros(16000, dtype="<i2").tobytes())


def test_live_slicing_label_shows_current_gate():
    label = mm.live_slicing_label(8.0)
    assert f"峰值 < {mm.LIVE_SKIP_PEAK:g}" in label and f"RMS < {mm.LIVE_SKIP_RMS:g}" in label


def test_capture_command_pulse_source_unchanged():
    """一般收音的 ffmpeg 指令和抽出函式以前逐項相同 (12-09 只多了測試用的 file: 分支)。"""
    assert vp.capture_command("bluez_input.A0_D1.0", 600) == [
        "taskset", "-c", "0,1", "nice", "-n", "-18", "ffmpeg", "-nostdin", "-y",
        "-thread_queue_size", "16384", "-f", "pulse", "-ar", "16000", "-ac", "1", "-i", "bluez_input.A0_D1.0",
        "-t", "600", "-f", "s16le", "-ac", "1", "-ar", "16000", "pipe:1"]
    assert vp.forced_file_input("ln_test_sink.monitor") is None and vp.forced_file_input("default") is None
    assert vp.forced_file_input("file:") is None and vp.forced_file_input(None) is None


def test_capture_command_reads_forced_file_at_real_time():
    """測試注入「file:<路徑>」：ffmpeg -re 直接讀音檔 (不經 PipeWire)，輸出格式相同。"""
    assert vp.forced_file_input("file:/home/pi/ln_e2e/data/meeting_10min.wav") == "/home/pi/ln_e2e/data/meeting_10min.wav"
    cmd = vp.capture_command("file:/home/pi/ln_e2e/data/meeting_10min.wav", 629)
    assert cmd[cmd.index("-i") - 1] == "-re" and cmd[cmd.index("-i") + 1] == "/home/pi/ln_e2e/data/meeting_10min.wav"
    assert "pulse" not in cmd and cmd[-9:] == ["-t", "629", "-f", "s16le", "-ac", "1", "-ar", "16000", "pipe:1"]


def test_forced_file_input_keeps_digital_silence():
    """檔案直送不剪零段 (12-09 en_long 的停頓是整段 0，原本被剪掉 110 s)；一般收音照舊剪。"""
    import numpy as np
    pcm = np.concatenate([np.full(1600, 500, "<i2"), np.zeros(8000, "<i2"), np.full(1600, -500, "<i2")]).tobytes()
    kept = vp.make_zero_splicer("file:/home/pi/ln_e2e/data/meeting_en_long.wav")
    out = kept.feed(pcm) + kept.flush()
    assert len(out) == len(pcm) and kept.runs == 0 and kept.removed_samples == 0
    cut = vp.make_zero_splicer("bluez_input.A0_D1.0")
    out = cut.feed(pcm) + cut.flush()
    assert cut.runs == 1 and cut.removed_samples == 8000 and len(out) <= len(pcm) - 16000   # 接縫交叉淡化另外吃掉幾十個樣本
