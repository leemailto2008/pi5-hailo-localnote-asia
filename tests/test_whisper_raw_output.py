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
