"""run_suite 的案例清單組裝：數字長度與英文會議各自對應到正確的 fixture / WAV，英文門檻長度取 fixture 的 minutes。"""
import json
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, "tools", "e2e"))

import run_suite  # noqa: E402


def _write_fixture(folder, name, minutes):
    path = os.path.join(folder, f"meeting_{name}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"minutes": minutes}, f)
    return path


def test_numeric_minutes_map_to_suffixed_fixture_and_wav(tmp_path):
    specs = run_suite.case_specs([1, 3.5], [], str(tmp_path), "/data")
    assert [s["label"] for s in specs] == ["1min", "3.5min"]
    assert specs[0]["fixture"] == os.path.join(str(tmp_path), "meeting_1min.json")
    assert specs[1]["wav"] == os.path.join("/data", "meeting_3.5min.wav")
    assert specs[0]["title"] == "1 分"


def test_english_case_takes_threshold_minutes_from_fixture(tmp_path):
    _write_fixture(str(tmp_path), "en_short", 2.1)
    specs = run_suite.case_specs([], ["en_short"], str(tmp_path), "/data")
    assert specs == [{
        "label": "en_short",
        "title": "英文 en_short",
        "minutes": 2.1,
        "fixture": os.path.join(str(tmp_path), "meeting_en_short.json"),
        "wav": os.path.join("/data", "meeting_en_short.wav"),
    }]


def test_numeric_then_english_keep_order(tmp_path):
    _write_fixture(str(tmp_path), "en_long", 5.65)
    specs = run_suite.case_specs([1], ["en_long"], str(tmp_path), "/data")
    assert [s["label"] for s in specs] == ["1min", "en_long"]
    assert specs[1]["minutes"] == 5.65


import e2e  # noqa: E402
import pytest  # noqa: E402


def test_routing_default_is_digital_null_sink():
    assert e2e.routing() == (e2e.SINK + ".monitor", e2e.SINK, True)


def test_routing_acoustic_records_given_source_and_plays_given_sink():
    rec, play, null_sink = e2e.routing("alsa_output.usb-GS3", "alsa_input.usb-GS3")
    assert (rec, play, null_sink) == ("alsa_input.usb-GS3", "alsa_output.usb-GS3", False)


def test_routing_feed_file_reads_the_wav_directly(tmp_path):
    """檔案直送 (12-09)：來源是 file:<絕對路徑>，沒有播放端、不建 null sink；不能和聲學模式混用。"""
    wav = tmp_path / "meeting_10min.wav"
    rec, play, null_sink = e2e.routing(feed_file=str(wav))
    assert rec == "file:" + os.path.abspath(str(wav)) and play is None and null_sink is False
    assert e2e.routing(feed_file=None) == e2e.routing()
    with pytest.raises(ValueError):
        e2e.routing("alsa_output.usb-GS3", "alsa_input.usb-GS3", feed_file=str(wav))


@pytest.mark.parametrize("play_sink, source", [("alsa_output.usb-GS3", None), (None, "alsa_input.usb-GS3")])
def test_routing_rejects_half_acoustic(play_sink, source):
    with pytest.raises(ValueError):
        e2e.routing(play_sink, source)

def test_sigterm_exits_through_finally_blocks():
    """2026-11-14：pkill run_suite 後 ffmpeg 播放器還在放 → SIGTERM 改成 SystemExit，run_case 的 finally 會停掉播放器。"""
    import signal

    import pytest
    import e2e
    old = signal.getsignal(signal.SIGTERM)
    ran = []
    try:
        e2e.exit_on_sigterm()
        with pytest.raises(SystemExit) as exc:
            try:
                signal.raise_signal(signal.SIGTERM)
            finally:
                ran.append("finally")
        assert ran == ["finally"]
        assert exc.value.code == 128 + signal.SIGTERM
    finally:
        signal.signal(signal.SIGTERM, old)


def test_copy_live_translation(tmp_path, monkeypatch):
    """e2e 跑完把 RAM 磁碟的 <job>.live_tr.json 複製到報告資料夾；沒有就略過（11-24）。"""
    import e2e
    state = tmp_path / "state"; state.mkdir()
    out = tmp_path / "out"; out.mkdir()
    (state / "m_1.live_tr.json").write_text('{"segments": []}', encoding="utf-8")
    monkeypatch.setattr(e2e, "STATE_DIR", str(state))
    dst = e2e._copy_live_translation("m_1", str(out))
    assert dst and (out / "m_1.live_tr.json").read_text(encoding="utf-8") == '{"segments": []}'
    assert e2e._copy_live_translation("m_2", str(out)) is None      # 這場沒開翻譯
    assert e2e._copy_live_translation("", str(out)) is None
