"""12-16 Andrew：錄音母帶波形與剪輯要能另存音檔 (/api/audio/clip)；即時稿模型載入中要在網頁顯示 (metrics.live_asr_loading)。"""
import asyncio
import os
import shutil
import subprocess

import pytest

os.environ.setdefault("XDG_RUNTIME_DIR", "/run/user/1000")

from fastapi import HTTPException  # noqa: E402

import main as main_mod  # noqa: E402
import meeting_minutes as mm  # noqa: E402


def run(coro):
    return asyncio.run(coro)


def test_clip_filename():
    assert main_mod.audio_clip_filename("m_123.ogg", 65.4, 130.0) == "m_123_0105-0210.ogg"
    assert main_mod.audio_clip_filename("m_9.smooth.ogg", 3600, 3725.9) == "m_9.smooth_10000-10205.ogg"


@pytest.mark.parametrize("name", ["../etc/passwd.ogg", "a/b.ogg", "x.wav", "", "m 1.ogg"])
def test_clip_rejects_bad_names(name):
    with pytest.raises(HTTPException) as ei:
        run(main_mod.get_audio_clip(name, 0.0, 1.0))
    assert ei.value.status_code == 400


def test_clip_missing_file_and_bad_interval(tmp_path, monkeypatch):
    monkeypatch.setattr(mm, "AUDIO_CACHE_DIR", str(tmp_path))
    with pytest.raises(HTTPException) as ei:
        run(main_mod.get_audio_clip("nope.ogg", 0.0, 1.0))
    assert ei.value.status_code == 404
    (tmp_path / "m_1.ogg").write_bytes(b"x")
    for s, e in ((5.0, 5.0), (6.0, 2.0), (-1.0, 3.0), (0.0, main_mod.AUDIO_CLIP_MAX_SEC + 1)):
        with pytest.raises(HTTPException) as ei:
            run(main_mod.get_audio_clip("m_1.ogg", s, e))
        assert ei.value.status_code == 400


def test_clip_refused_while_recording(tmp_path, monkeypatch):
    import voice_streaming
    monkeypatch.setattr(mm, "AUDIO_CACHE_DIR", str(tmp_path))
    (tmp_path / "m_1.ogg").write_bytes(b"x")
    monkeypatch.setattr(voice_streaming, "is_any_recording_active", lambda: True)
    with pytest.raises(HTTPException) as ei:
        run(main_mod.get_audio_clip("m_1.ogg", 0.0, 1.0))
    assert ei.value.status_code == 409


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="沒有 ffmpeg")
def test_clip_cuts_real_audio(tmp_path, monkeypatch):
    import voice_streaming
    monkeypatch.setattr(mm, "AUDIO_CACHE_DIR", str(tmp_path))
    monkeypatch.setattr(voice_streaming, "is_any_recording_active", lambda: False)
    src = tmp_path / "m_2.ogg"
    subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=6",
                    "-ar", "16000", "-ac", "1", "-c:a", "libopus", str(src)], check=True)
    resp = run(main_mod.get_audio_clip("m_2.ogg", 1.0, 3.0))
    assert resp.media_type == "audio/ogg"
    assert resp.headers["content-disposition"] == 'attachment; filename="m_2_0001-0003.ogg"'
    out = tmp_path / "clip.ogg"
    out.write_bytes(resp.body)
    dur = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(out)],
                         capture_output=True, text=True, check=True).stdout.strip()
    assert abs(float(dur) - 2.0) < 0.2


def test_warm_live_asr_sets_and_clears_loading(monkeypatch):
    mgr = mm.MeetingJobManager.__new__(mm.MeetingJobManager)
    mgr.status = mm.JobStatus()
    seen = []
    monkeypatch.setattr(mgr, "notify_status_update", lambda: seen.append(dict(mgr.status.metrics)), raising=False)

    def fake_warm(engine):
        assert mgr.status.metrics.get("live_asr_loading") == "Qwen3-ASR-1.7B"   # 載入期間有標記
        assert engine == "qwen17"

    mgr._warm_live_asr("Qwen3-ASR-1.7B", fake_warm, "qwen17")
    assert "live_asr_loading" not in mgr.status.metrics                      # 載完拿掉
    assert seen[0].get("live_asr_loading") == "Qwen3-ASR-1.7B" and "live_asr_loading" not in seen[-1]

    def boom(_engine):
        raise RuntimeError("load failed")
    with pytest.raises(RuntimeError):
        mgr._warm_live_asr("Qwen3-ASR-1.7B", boom, "qwen17")
    assert "live_asr_loading" not in mgr.status.metrics                      # 失敗也要拿掉


def test_ui_has_hint_and_save_buttons():
    html = open(os.path.join(os.path.dirname(__file__), "..", "code_dispatcher", "ui.html"), encoding="utf-8").read()
    for needle in ('id="liveAsrHint"', "function liveAsrHintText", "live_asr_loading",
                   'id="btnSaveAudioAll"', 'id="btnSaveAudioRegion"', "/api/audio/clip", "function saveAudioRegion"):
        assert needle in html, needle
