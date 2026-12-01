# -*- coding: utf-8 -*-
"""沒有辨識到人聲時不出紀要 (2026-12-01 .229 試按：模型對著「未能辨識…」編出「會議決議：財務預算案通過」並陷入重複迴圈)。"""
import asyncio
import os
import re

import pytest

import meeting_minutes as mm

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_placeholders_in_source_are_all_recognised():
    src = open(os.path.join(ROOT, "code_dispatcher", "meeting_minutes.py"), encoding="utf-8").read()
    used = set(re.findall(r'"(（[^"）]*辨識出清晰人聲語音）)"', src))
    assert used and used <= mm.NO_SPEECH_TEXTS


def test_ui_regex_matches_placeholders_only():
    ui = open(os.path.join(ROOT, "code_dispatcher", "ui.html"), encoding="utf-8").read()
    pat = re.search(r"const noSpeech = /(.+?)/\.test", ui).group(1)
    for t in mm.NO_SPEECH_TEXTS:
        assert re.match(pat, t)
    assert not re.match(pat, "今天的會議（未能辨識出清晰人聲語音）之後")
    assert not re.match(pat, "好，我們開始今天的週會。")


def test_regenerate_refuses_no_speech_transcript():
    job = mm.MeetingJobManager()
    job.result = mm.MeetingResult(job="m_1", title="會議紀要", started_at="2026-12-01T18:03:46", duration=90,
                                  transcript="（未能辨識出清晰人聲語音）", markdown="# 會議紀要")
    with pytest.raises(ValueError, match="沒有辨識到人聲"):
        asyncio.run(job.regenerate())
