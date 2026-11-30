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
