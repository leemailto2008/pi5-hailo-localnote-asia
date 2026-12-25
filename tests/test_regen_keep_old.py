"""重新整理紀要 (12-25，本機真的後端＋真的網頁、假 LLM 重現)：
- 途中按取消，或之前取消過任何一場 (旗標沒換新)：原本的紀要被空的蓋掉；取消後馬上錄下一場，狀態被改成 done。
- LLM 沒回應：原本的紀要被保底文字蓋掉，狀態還寫「已重新整理完畢」。
- 做完沒有通知網頁：有 WebSocket 時網頁不輪詢，畫面停在「整理中」、按鈕不能按、「複製紀要」複製到舊的。"""
import asyncio
import os
import re
from pathlib import Path

import pytest

os.environ.setdefault("XDG_RUNTIME_DIR", "/run/user/1000")

import meeting_minutes as mm  # noqa: E402
from llm_backend import LLMError  # noqa: E402

UI = (Path(__file__).resolve().parent.parent / "code_dispatcher" / "ui.html").read_text(encoding="utf-8")
GOOD = ("## 摘要\n- 預算：明年兩百萬元\n\n## 待辦\n| 事項 | 負責人 | 時間 |\n|---|---|---|\n| 送預算表 | 劉課長 | 10/7 |\n\n"
        "## 決議\n- 通過明年預算")
TALK = "品保部明年預算兩百萬元，待辦事項是劉課長十月七日前送預算表。"


class _Backend:
    label = "假模型"
    is_hailo = False


def _stream(fail_at=None, text=GOOD):
    async def gen(*_a, **_k):
        for i in range(0, len(text), 5):
            if fail_at is not None and i >= fail_at:
                raise LLMError("NPU 沒回應")
            await asyncio.sleep(0.002)
            yield text[i:i + 5], False, _Backend
    return gen


@pytest.fixture
def job(monkeypatch):
    monkeypatch.setattr(mm, "load_last_meeting", lambda: None)
    monkeypatch.setattr(mm, "apply_meeting_glossary", lambda t: (t, 0))
    monkeypatch.setattr(mm, "aiter_chat_stream", _stream())
    m = mm.MeetingJobManager()

    async def single(_text):
        return False, 0

    async def no_release():      # 分段整理收尾會連本機的 hailo-ollama；盒子上跑測試時不要動到 NPU 上的模型
        return None

    monkeypatch.setattr(m, "_summary_plan", single)
    monkeypatch.setattr(m, "_release_hailo", no_release)
    m.saved, m.pushed = [], []
    monkeypatch.setattr(m, "_save_last_meeting", lambda: m.saved.append(m.result.markdown))
    monkeypatch.setattr(m, "notify_status_update", lambda: m.pushed.append(m.status.state))
    m.result = mm.MeetingResult(job="m_1", started_at="2026-12-25T10:00:00", duration=60, transcript=TALK, transcript_live=TALK,
                                summary=["舊摘要"], decisions=["舊決議"], markdown="# 舊紀要")
    m.status = mm.JobStatus(state="done", job="m_1")
    return m


async def _wait(m, secs=3.0):
    for _ in range(int(secs / 0.01)):
        if m.status.state != "processing":
            return
        await asyncio.sleep(0.01)
    raise AssertionError("沒有做完")


def _old_kept(m):
    return m.result.markdown == "# 舊紀要" and m.result.summary == ["舊摘要"] and m.result.decisions == ["舊決議"] and not m.saved


def test_done_is_pushed_to_pages(job):
    async def go():
        await job.regenerate()
        await _wait(job)
    asyncio.run(go())
    assert job.pushed[0] == "processing" and job.pushed[-1] == "done"
    assert job.result.decisions == ["通過明年預算"] and job.saved == [job.result.markdown]


def test_cancel_keeps_old_minutes_and_shows_the_meeting(job):
    async def go():
        await job.regenerate(owner={"cid": "a", "name": "甲"})
        await asyncio.sleep(0.02)
        await job.cancel_current_job(by="乙")
        assert (job.status.state, job.status.job) == ("done", "m_1")
        await asyncio.sleep(0.4)
    asyncio.run(go())
    assert job.status.state == "done" and "乙 取消了重新整理" in job.status.msg and job.status.transcript_live == TALK
    assert _old_kept(job)


def test_cancelled_regenerate_does_not_touch_the_next_recording(job):
    async def go():
        await job.regenerate()
        await asyncio.sleep(0.02)
        await job.cancel_current_job()
        job._cancellation_token = asyncio.Event()      # start_record 做的事
        job.status = mm.JobStatus(state="recording", job="m_2")
        await asyncio.sleep(0.4)
    asyncio.run(go())
    assert (job.status.state, job.status.job) == ("recording", "m_2")
    assert _old_kept(job)


def test_earlier_cancel_does_not_empty_the_minutes(job):
    """取消過別場錄音之後再按重新整理：旗標還設著，原本模型寫第一個字就停。"""
    async def go():
        await job.cancel_current_job()
        assert job.status.state == "idle"              # 取消的不是重新整理：照舊回 idle
        await job.regenerate()
        await _wait(job)
    asyncio.run(go())
    assert job.status.state == "done" and job.result.decisions == ["通過明年預算"]


@pytest.mark.parametrize("stream,why", [(_stream(0), "NPU 沒回應"), (_stream(40), "NPU 沒回應"), (_stream(text=""), "模型沒有寫出紀要")])
def test_llm_failure_keeps_old_minutes(job, monkeypatch, stream, why):
    monkeypatch.setattr(mm, "aiter_chat_stream", stream)

    async def go():
        await job.regenerate()
        await _wait(job)
    asyncio.run(go())
    assert job.status.state == "error" and "維持原本那份" in job.status.msg and why in job.status.msg
    assert job.status.job == "m_1" and job.pushed[-1] == "error"
    assert _old_kept(job)


@pytest.mark.parametrize("bad,expect", [(None, "done"), (1, "error")])
def test_long_meeting_with_a_failed_part_keeps_old_minutes(job, monkeypatch, bad, expect):
    """分段整理：有一段沒人寫得出來時，那段放的是逐字稿原文，不拿來換掉原本的紀要。"""
    n = []

    async def notes(prompt, **_k):
        n.append(prompt)
        if bad is not None and len(n) == bad + 1:
            raise LLMError("NPU 沒回應")
        return "- 預算：明年兩百萬元，劉課長 10/7 前送預算表", _Backend

    async def long_plan(_text):
        return True, 300

    monkeypatch.setattr(mm, "stream_map_notes", notes)
    monkeypatch.setattr(mm, "_dual_map_available", lambda: False)
    monkeypatch.setattr(job, "_summary_plan", long_plan)
    job.result.transcript = "。".join(f"第{i}個議題討論品保部明年預算與出貨安排，劉課長說明進度" for i in range(40)) + "。"

    async def go():
        await job.regenerate()
        await _wait(job, 20.0)
    asyncio.run(go())
    assert len(n) >= 3 and job.status.state == expect
    assert _old_kept(job) is (expect == "error")


def test_cancel_also_stops_the_cpu_lane(monkeypatch):
    """CPU 那一路用 asyncio.wait 等裡面的串流：外面被取消時串流也要關，不然 CPU 會一直寫，撞上下一場錄音。"""
    n, closed = [], []

    async def endless(*_a, **_k):
        try:
            while True:
                await asyncio.sleep(0.005)
                n.append(1)
                yield "字", False, _Backend
        finally:
            closed.append(1)

    monkeypatch.setattr(mm, "aiter_chat_stream", endless)
    monkeypatch.setattr(mm, "map_notes_complete", lambda *_a, **_k: False)

    async def go():
        t = asyncio.create_task(mm.stream_map_notes_cpu("p", lang="zh", should_stop=lambda: False))
        await asyncio.sleep(0.1)
        t.cancel()
        with pytest.raises(asyncio.CancelledError):
            await t
        await asyncio.sleep(0.05)
        seen = len(n)
        await asyncio.sleep(0.1)
        assert seen and len(n) == seen and closed
    asyncio.run(go())


def test_page_leaves_processing_and_restores_old_minutes():
    body = re.search(r"async function handleStatusUpdate\(st\) \{.*?\n\}", UI, re.S).group(0)
    assert body.index("if (st.state === 'processing') lastJob = null;") < body.index("st.job !== lastJob")
    assert "st.state === 'error' && st.job && st.job !== lastJob" in body and "await restoreMinutes(st.job)" in body
    restore = re.search(r"async function restoreMinutes\(job\) \{.*?\n\}", UI, re.S).group(0)
    assert "r.job === job" in restore                  # 錄音失敗時盒子上是別場的結果，不拿來顯示
    assert UI.count("poll();   // 沒有開始 (例如 409)") == 1
