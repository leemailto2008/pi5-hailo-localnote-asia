"""12-19：LLM 修同音字 (_run_fix) 也套 MacBERT 那條的常用詞保護 (revert_common_word_edits) 和「百分之＋數字」不動。
BIG_CHANGE_STATUS 已知限制：「行成」被改成「形成」(同音但不合語意)。"""
import asyncio
import sys
import types

import pytest

sys.modules.setdefault("config", types.SimpleNamespace(WHISPER_MODEL_SIZE="small", WHISPER_DEVICE="cpu", WHISPER_COMPUTE_TYPE="int8",
                                                       DEFAULT_TTS_VOICE="zh-TW-HsiaoChenNeural", DATA_DIR="/nonexistent-fixprotect"))
import transcript_polish as tp  # noqa: E402

FREQ = {"進行": 50000, "成本": 30000, "形成": 40000, "分析": 30000}


def _run(monkeypatch, src, llm_out, freq=FREQ, protect="jieba"):
    async def fake_complete(*a, **k):
        return llm_out
    monkeypatch.setattr(tp, "_complete", fake_complete)
    monkeypatch.setattr(tp, "_word_freq", lambda: (lambda w: freq.get(w, 0)) if freq is not None else None)
    monkeypatch.setattr(tp, "CSC_PROTECT_WORDS", protect)
    stats = {"accepted_edits": 0, "rejected_edits": 0}
    out = asyncio.run(tp._run_fix(src, stats, None))
    return out, stats


def _is_homophone_edit_accepted(src, dst):
    new, edits = tp.accept_homophone_edits(src, dst, ())
    return new == dst and edits["accepted"] >= 1


def test_common_word_broken_by_llm_is_reverted(monkeypatch):
    src, llm = "我們進行成本分析", "我們進形成本分析"     # 行→形 同音，但「進行」改成「進形」不是詞
    if not _is_homophone_edit_accepted(src, llm):
        pytest.skip("這個環境的同音判斷 (pypinyin) 不收這個例子")
    out, stats = _run(monkeypatch, src, llm)
    assert out == src and stats["accepted_edits"] == 0 and stats["rejected_edits"] >= 1


def test_good_homophone_fix_still_accepted(monkeypatch):
    src, llm = "這次會議的心得", "這次會議的心德"         # 新詞「心德」不是詞 → 原詞「心得」不在常用表 (freq 0) → 不退回 (只退回原詞是常用詞的)
    if not _is_homophone_edit_accepted(src, llm):
        pytest.skip("這個環境的同音判斷 (pypinyin) 不收這個例子")
    out, _ = _run(monkeypatch, src, llm, freq={})
    assert out == llm


def test_protection_off_keeps_old_behavior(monkeypatch):
    src, llm = "我們進行成本分析", "我們進形成本分析"
    if not _is_homophone_edit_accepted(src, llm):
        pytest.skip("這個環境的同音判斷 (pypinyin) 不收這個例子")
    out, _ = _run(monkeypatch, src, llm, protect="off")
    assert out == llm


def test_no_jieba_keeps_old_behavior(monkeypatch):
    src, llm = "我們進行成本分析", "我們進形成本分析"
    if not _is_homophone_edit_accepted(src, llm):
        pytest.skip("這個環境的同音判斷 (pypinyin) 不收這個例子")
    out, _ = _run(monkeypatch, src, llm, freq=None)
    assert out == llm


def test_percent_digits_not_touched(monkeypatch):
    src, llm = "已經完成百分之八十五", "已經完成百分至八十五"   # 之→至 同音；百分之＋數字不動 (同 MacBERT 那條，12-07)
    out, _ = _run(monkeypatch, src, llm, freq={})
    assert out == src
