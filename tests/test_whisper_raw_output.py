"""Whisper 引擎後處理抽成函式、原始輸出一路帶到切片紀錄 (分階段 CER 用，2026-11-30)。"""
from hailo_whisper import engine


def test_postprocess_transcript_cleans_like_engine_output():
    assert engine.postprocess_transcript("") == ""
    assert engine.postprocess_transcript("  -- ，。今天開會 - ") == "今天開會，"
    assert engine.postprocess_transcript("no hallucination範圍是 3 - 5 天") == "範圍是 3-5 天"


def test_postprocess_transcript_applies_meeting_term_rules():
    raw = "請劉科長確認"
    assert engine.postprocess_transcript(raw) == engine.fix_meeting_terms(engine._OPENCC.convert(raw) if engine._OPENCC else raw)


def test_special_tokens_are_removed():
    from hailo_whisper import engine
    out = engine.postprocess_transcript(" S.H.<|0.82|>. Mr <|ko|><|notimestamps|>hello")
    assert "<|" not in out and "|>" not in out and "S.H." in out and "hello" in out
    assert engine.postprocess_transcript("a < b | c > d") == "a < b | c > d"


def test_repeated_tail_hallucination_dropped_for_english():
    # 12-04 .228 en_long 不切兩半 8.9 s 切片：尾端把前面的話接成新的一句
    raw = (" which is 14 days late. Tom will confirm with the supplier and report back on Friday."
           " The next day, the supplier will be able to confirm with the supplier and report back")
    assert engine.postprocess_transcript(raw) == "which is 14 days late. Tom will confirm with the supplier and report back on Friday."
    assert engine.drop_repeated_tail("Nobody was hurt. We have installed 8 warning lights. We have installed 8 warning lights") == \
        "Nobody was hurt. We have installed 8 warning lights."


def test_repeated_tail_keeps_normal_and_cjk_text():
    keep = "The budget is $800,000. Hardware takes 500,000 of the budget. Please send it by July 1."
    assert engine.drop_repeated_tail(keep) == keep
    assert engine.drop_repeated_tail("Report back on Friday please. Report back on Monday") == "Report back on Friday please. Report back on Monday"
    assert engine.drop_repeated_tail("one sentence only and only one sentence only and only") == "one sentence only and only one sentence only and only"
    cjk = "今天開會. Tom will confirm with the supplier. Tom will confirm with the supplier"
    assert engine.drop_repeated_tail(cjk) == cjk


def test_boost_quiet_speech_only_when_vad_hears_speech(monkeypatch):
    import numpy as np
    t = np.arange(16000 * 3) / 16000.0
    quiet = (10 ** (-60 / 20) * np.sqrt(2) * np.sin(2 * np.pi * 220 * t)).astype(np.float32)   # RMS −60 dBFS
    monkeypatch.setattr(engine, "speech_seconds", lambda a, sr=16000: 2.5)
    out = engine.boost_quiet_speech(quiet)
    assert abs(float(np.max(np.abs(out))) - engine.QUIET_TARGET_PEAK) < 1e-3 and not engine.is_near_silent(out)
    loud = quiet * 100                                   # −20 dBFS：不動
    assert engine.boost_quiet_speech(loud) is loud
    floor = quiet * 10 ** (-15 / 20)                     # −75 dBFS：低於下限不動 (照舊擋)
    assert engine.boost_quiet_speech(floor) is floor
    for vad in (0.0, None):                              # VAD 判沒語音、VAD 不能用：不動 (照舊擋)
        monkeypatch.setattr(engine, "speech_seconds", lambda a, sr=16000, v=vad: v)
        assert engine.boost_quiet_speech(quiet) is quiet


def test_video_outro_hallucinations_removed():
    # 12-04：切點前半段結尾的影片片尾幻覺 (FLEURS 34 句；.228 實錄 4 片)
    assert engine.postprocess_transcript("The reported problem is Thanks for watching! Bluetooth disconnection.") == \
        "The reported problem is Bluetooth disconnection."
    assert engine.postprocess_transcript("MS affects the central nervous system. Thank you for watching.") == "MS affects the central nervous system."
    assert engine.postprocess_transcript("第一個議題是電源供應器的韌體更新字幕提供 by 沈玥") == "第一個議題是電源供應器的韌體更新"
    assert engine.postprocess_transcript("在新竹有一場展覽字幕提供 沈可") == "在新竹有一場展覽"
    assert "白俄的支持" in engine.postprocess_transcript("並在白俄字幕提供者的支持")
    # 真話不動：「訂閱」、一般的 thanks
    assert "訂閱" in engine.postprocess_transcript("記得要訂閱我嘅 channel 啦")
    assert engine.postprocess_transcript("Thanks for coming today.") == "Thanks for coming today."
