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


def _swallows_cancel(text, log):
    """兩路整理、翻譯收掉內層工作時會吃掉 CancelledError：這時舊工作只剩旗標能讓它停。"""
    async def gen(*_a, **_k):
        try:
            await asyncio.sleep(0.3)
        except asyncio.CancelledError:
            log.append("吃掉取消")
            await asyncio.sleep(0.05)
        if text is None:
            raise LLMError("NPU 沒回應")
        return text
    return gen


def test_cancelled_worker_that_swallowed_the_cancel_never_writes(job, monkeypatch):
    """取消後馬上再按一次重新整理：舊的那份 (或它的空字串) 不能寫進去，也不能把新的那次改成做完。"""
    async def go():
        log = []
        monkeypatch.setattr(job, "_generate_summary_llm", _swallows_cancel(GOOD.replace("兩百萬", "舊工作"), log))
        await job.regenerate()
        await asyncio.sleep(0.02)
        await job.cancel_current_job()
        monkeypatch.setattr(job, "_generate_summary_llm", _swallows_cancel(GOOD, log))
        await job.regenerate()
        assert log == ["吃掉取消"] and _old_kept(job) and job.status.state == "processing"
        await _wait(job)
        assert job.status.state == "done" and len(job.saved) == 1
        assert "兩百萬" in job.result.markdown and "舊工作" not in job.result.markdown
    asyncio.run(go())


@pytest.mark.parametrize("text", [GOOD, "", None])
def test_swallowed_cancel_does_not_write_into_the_next_recording(job, monkeypatch, text):
    """開始錄音不等舊工作：旗標換新之後，舊的重新整理仍要認得自己被取消。"""
    async def go():
        log = []
        monkeypatch.setattr(job, "_generate_summary_llm", _swallows_cancel(text, log))
        await job.regenerate()
        old = job._current_task
        await asyncio.sleep(0.02)
        await job.cancel_current_job()
        job._cancellation_token = asyncio.Event()      # start_record 做的事
        job.status = mm.JobStatus(state="recording", job="m_2")
        await asyncio.wait({old}, timeout=2)
        assert log == ["吃掉取消"] and _old_kept(job) and (job.status.state, job.status.job) == ("recording", "m_2")
    asyncio.run(go())


@pytest.mark.parametrize("parts", [False, True])
def test_llm_loop_keeps_the_flag_it_started_with(job, monkeypatch, parts):
    """旗標在寫到一半時換新 (下一場開錄)：單次整理和分段整理都要照自己開始時那個旗標停。"""
    async def go():
        seen = []

        async def stream(*_a, **_k):
            for i in range(0, len(GOOD), 5):
                seen.append(i)
                if i == 20:
                    job._cancellation_token.set()
                    job._cancellation_token = asyncio.Event()
                await asyncio.sleep(0)
                yield GOOD[i:i + 5], False, _Backend

        async def notes(*_a, **_k):
            seen.append(len(seen))
            if len(seen) == 2:
                job._cancellation_token.set()
                job._cancellation_token = asyncio.Event()
            return "- 預算：明年預算兩百萬元", _Backend

        monkeypatch.setattr(mm, "aiter_chat_stream", stream)
        monkeypatch.setattr(mm, "stream_map_notes", notes)
        monkeypatch.setattr(mm, "SUMMARY_DUAL_MAP", False)
        out = await job._generate_summary_llm(TALK * 12, job_id="m_1", plan=(parts, 60 if parts else 0))
        assert out == "" and len(seen) == (2 if parts else 5), seen
    asyncio.run(go())


def test_recording_job_checks_its_own_flag_after_the_minutes():
    """錄音那條工作寫完紀要後看的是這場自己的旗標：取消後馬上錄下一場，旗標已經換新。"""
    src = (Path(mm.__file__)).read_text(encoding="utf-8")
    fn = src[src.index("    async def _pipeline_worker("):]
    head = fn[:fn.index("await ")]
    assert "job_token = self._cancellation_token" in head
    i = fn.index("raw_markdown = await self._generate_summary_llm(")
    after = fn[i:fn.index("self.result = MeetingResult(", i)]
    assert re.search(r"if job_token\.is_set\(\):\s+return", after)


def test_stopping_a_background_task_does_not_swallow_our_own_cancel():
    """錄音剛結束、正在停預先整理時按取消：原本直接 await 它，取消被吃掉，錄音那條工作接著做。"""
    async def go():
        async def premap(log):
            try:
                await asyncio.sleep(5)
            except asyncio.CancelledError:
                await asyncio.sleep(0.05)      # 關串流要一點時間
                log.append("停了")
                raise

        async def boom():
            raise RuntimeError("壞了")

        async def pipeline(log):
            t = asyncio.create_task(premap(log))
            await asyncio.sleep(0)
            await mm.stop_and_wait(t, "預先整理")
            log.append("接著做")

        log = []
        await pipeline(log)
        assert log == ["停了", "接著做"]
        log = []
        p = asyncio.create_task(pipeline(log))
        await asyncio.sleep(0.02)
        p.cancel()
        with pytest.raises(asyncio.CancelledError):
            await p
        assert "接著做" not in log
        t = asyncio.create_task(boom())
        await asyncio.sleep(0)
        await mm.stop_and_wait(t, "預先整理")      # 早就停了、出過錯：印出來就好，不擋逐字稿
    asyncio.run(go())
    src = Path(mm.__file__).read_text(encoding="utf-8")
    assert "await self._premap_task\n" not in src and 'await stop_and_wait(self._premap_task, "錄音中預先整理")' in src


@pytest.mark.parametrize("now,state", [("m_1", "idle"), ("m_2", "recording")])
def test_late_cancel_of_a_recording_leaves_the_next_one_alone(job, monkeypatch, now, state):
    async def go():
        def cancelled(**_k):
            raise asyncio.CancelledError

        monkeypatch.setattr(mm, "SttCombo", cancelled)
        monkeypatch.setattr(mm, "_switch_hailo_phase", lambda _r: None)
        monkeypatch.setattr(mm, "_schedule_idle_live_swap", lambda: None)
        job.status = mm.JobStatus(state="recording", job=now, msg="原本的字")
        await job._pipeline_worker("m_1", 10)
        assert job.status.state == state and (job.status.msg == "原本的字") == (now == "m_2")
    asyncio.run(go())


def test_new_flag_waits_for_the_old_job(job, monkeypatch):
    """錄音那條工作讀的是當下的旗標：它還沒停下就換新，會以為沒被取消接著做。"""
    async def go():
        seen = []

        async def old_pipeline():
            try:
                await asyncio.sleep(5)
            except asyncio.CancelledError:
                await asyncio.sleep(0.05)
                seen.append(job._cancellation_token.is_set())

        job._current_task = asyncio.create_task(old_pipeline())
        await asyncio.sleep(0)
        await job.cancel_current_job()
        await asyncio.gather(job.regenerate(), return_exceptions=True)
        assert seen == [True] and job.status.state == "processing"
        await _wait(job)
        assert job.status.state == "done"
    asyncio.run(go())


def test_old_job_that_never_stops_is_409(job, monkeypatch):
    async def go():
        async def stuck():
            for _ in range(200):
                try:
                    await asyncio.sleep(0.01)
                except asyncio.CancelledError:
                    pass

        monkeypatch.setattr(mm, "REGEN_WAIT_OLD_S", 0.05)
        job._current_task = asyncio.create_task(stuck())
        await asyncio.sleep(0)
        await job.cancel_current_job()
        before, flag = job.status, job._cancellation_token
        with pytest.raises(mm.JobBusyError, match="還在停止"):
            await job.regenerate()
        assert job.status is before and job._cancellation_token is flag and _old_kept(job)
    asyncio.run(go())


def test_two_presses_while_waiting_start_only_one(job):
    async def go():
        job._current_task = asyncio.create_task(asyncio.sleep(0.05))
        res = await asyncio.gather(job.regenerate(), job.regenerate(), return_exceptions=True)
        assert [type(r) for r in res].count(mm.JobBusyError) == 1 and res.count("m_1") == 1
        await _wait(job)
        assert len(job.saved) == 1
    asyncio.run(go())


@pytest.mark.parametrize("regen_after", [False, True])
def test_region_transcription_works_after_a_cancel(job, monkeypatch, tmp_path, regen_after):
    """取消後 _thread_cancellation_token 原本一直設著到下一場錄音：局部轉錄一律回「未檢測到清晰人聲」。"""
    ogg = tmp_path / "m_1.ogg"
    ogg.write_bytes(b"x")
    monkeypatch.setattr(mm, "AUDIO_CACHE_DIR", str(tmp_path))
    monkeypatch.setattr(mm, "speech_to_text", lambda _f, cancel, _a, _b: None if cancel.is_set() else "這段有人講話")

    async def go():
        await job.cancel_current_job()
        if regen_after:
            await job.regenerate()
            assert not job._thread_cancellation_token.is_set()
            await _wait(job)
        res = await job.transcribe_region(None, 0.0, 2.0)
        assert res["transcript"] == "這段有人講話"
    asyncio.run(go())


# ---------- 沒寫完也不丟例外的幾種情形 (Mac P264 中1) ----------
HALF = "## 摘要\n- 預算：明年兩百萬元\n"       # 寫到上限：待辦、決議沒寫出來


def test_minutes_cut_at_the_limit_keep_the_complete_old_ones(job, monkeypatch):
    monkeypatch.setattr(mm, "aiter_chat_stream", _stream(text=HALF))

    async def go():
        await job.regenerate()
        await _wait(job)
    asyncio.run(go())
    assert job.status.state == "error" and "這次沒寫到決議" in job.status.msg and _old_kept(job)


@pytest.mark.parametrize("old", [
    {"summary": ["舊摘要"], "decisions": [mm.SECTION_MISSING_NOTE]},
    {"summary": ["old"], "decisions": [mm.SECTION_MISSING_NOTE_EN]},
    {"summary": [], "decisions": []}], ids=["old_also_cut", "old_english_also_cut", "no_old_minutes"])
def test_minutes_cut_at_the_limit_are_used_when_the_old_ones_are_no_better(job, monkeypatch, old):
    monkeypatch.setattr(mm, "aiter_chat_stream", _stream(text=HALF))
    job.result.summary, job.result.decisions = old["summary"], old["decisions"]

    async def go():
        await job.regenerate()
        await _wait(job)
    asyncio.run(go())
    assert job.status.state == "done" and len(job.saved) == 1 and "預算" in job.result.summary[0]


@pytest.mark.parametrize("old_empty,empty,expect", [(0, 0, "done"), (0, 1, "error"), (1, 1, "done"), (1, 2, "error"), (2, 1, "done")])
def test_parts_without_key_points_are_compared_with_the_old_minutes(job, monkeypatch, old_empty, empty, expect):
    """某段模型沒寫出重點 (沒有例外)：比原本多才擋；閒聊多的會議原本就有這種段，照樣能重新整理。"""
    n = []

    async def notes(_prompt, **_k):
        n.append(1)
        return ("" if len(n) <= empty else "- 預算：明年兩百萬元，劉課長 10/7 前送預算表"), _Backend

    async def long_plan(_text):
        return True, 300

    monkeypatch.setattr(mm, "stream_map_notes", notes)
    monkeypatch.setattr(mm, "_dual_map_available", lambda: False)
    monkeypatch.setattr(job, "_summary_plan", long_plan)
    job.result.empty_segs = old_empty
    job._summary_cut = True      # 上一場短會議寫到上限留下來的：長會議不看這個，沒歸零會把沒有決議的當成缺一段
    job.result.transcript = "。".join(f"第{i}個議題討論品保部明年預算與出貨安排，劉課長說明進度" for i in range(40)) + "。"

    async def go():
        await job.regenerate()
        await _wait(job, 20.0)
    asyncio.run(go())
    assert len(n) >= 3 and job.status.state == expect
    if expect == "error":
        assert f"有 {empty} 段模型沒有寫出重點" in job.status.msg and _old_kept(job) and job.result.empty_segs == old_empty
    else:
        assert job.result.empty_segs == empty and len(job.saved) == 1


@pytest.mark.parametrize("first", [_stream(0), _stream(text=HALF)], ids=["no_answer", "cut_at_the_limit"])
def test_pressing_again_after_a_failure_works(job, monkeypatch, first):
    """錯誤和沒重點的段數每次都要歸零：不然失敗一次之後，再按永遠失敗 (Mac dr 抽查 P264 的測試缺口)。"""
    async def go():
        monkeypatch.setattr(mm, "aiter_chat_stream", first)
        await job.regenerate()
        await _wait(job)
        assert job.status.state == "error" and _old_kept(job)
        monkeypatch.setattr(mm, "aiter_chat_stream", _stream())
        job._empty_segs = 5                 # 上一次分段整理留下來的
        await job.regenerate()
        await _wait(job)
        assert job.status.state == "done" and job.result.decisions == ["通過明年預算"] and job.result.empty_segs == 0
    asyncio.run(go())


def test_parts_summarised_while_recording_count_too(job):
    """錄音中預先整理的段沒寫出重點也要記：不然錄完重新整理時，同一段會被當成這次才變差。"""
    talk = "。".join(f"第{i}個議題討論品保部明年預算與出貨安排，劉課長說明進度" for i in range(20)) + "。"
    prefix = talk[:300]
    job._premap_notes, job._premap_prefix, job._premap_lang, job._premap_empty = ["- 第0個議題討論品保部"], prefix, "zh", 1
    assert mm.premap_reusable(job._premap_notes, prefix, "zh", talk, "zh")

    async def notes(_prompt, **_k):
        return "- 預算：明年兩百萬元，劉課長 10/7 前送預算表", _Backend

    async def go():
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(mm, "stream_map_notes", notes)
            mp.setattr(mm, "_dual_map_available", lambda: False)
            await job._generate_summary_llm(talk, job_id="m_2", plan=(True, 300))
    asyncio.run(go())
    assert job._empty_segs == 1
    src = Path(mm.__file__).read_text(encoding="utf-8")
    pre = src[src.index("錄音中預先整理第 {idx} 段失敗"):src.index("self._premap_notes.append(text)")]
    assert pre.index("if not text:") < pre.index("self._premap_empty += 1") < pre.index("keep_transcript=True")
    assert "empty_segs=self._empty_segs," in src       # 第一次整理也存進結果


class _Lines:
    """假的 hailo-ollama 串流：照給的行送，送完就斷。"""
    status_code = 200

    def __init__(self, lines):
        self.lines = lines

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_a):
        return False

    async def aiter_lines(self):
        for x in self.lines:
            yield x


@pytest.mark.parametrize("last_done,want", [(True, "完成"), (False, "斷")])
def test_stream_without_the_end_marker_is_an_error(monkeypatch, last_done, want):
    import json

    import llm_backend as lb
    lines = [json.dumps({"message": {"content": t}, "done": False}) for t in ("## 摘要", "\n- 預算")]
    if last_done:       # 寫到 num_predict 上限也有 done (.228 實測 done_reason=length)
        lines.append(json.dumps({"message": {"content": ""}, "done": True, "done_reason": "length"}))

    class Client:
        def __init__(self, **_k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_a):
            return False

        def stream(self, *_a, **_k):
            return _Lines(lines)

    monkeypatch.setattr(lb.httpx, "AsyncClient", Client)
    monkeypatch.setattr(lb, "backends_in_order", lambda: [lb.CPU_BACKEND])

    async def go():
        got = []
        try:
            async for tok, _done, _b in lb.aiter_chat_stream("x"):
                got.append(tok)
        except lb.LLMError as e:      # 別的測試檔會重新匯入 llm_backend，檔頭那個可能是舊的類別
            return "".join(got), "斷" if "結束記號" in str(e) else str(e)
        return "".join(got), "完成"
    assert asyncio.run(go()) == ("## 摘要\n- 預算", want)


# ---------- 取消的時機 (Mac P264 低) ----------
def test_cancel_while_waiting_for_the_old_job_stops_the_new_regenerate(job, monkeypatch):
    """重新整理 → 取消 (狀態已是 done、舊工作還在收尾) → 再按重新整理 → 等的時候又按取消：這次就不開始。"""
    async def go():
        async def slow_stop():
            try:
                await asyncio.sleep(5)
            except asyncio.CancelledError:
                await asyncio.sleep(0.15)

        job.job_owner = {"action": "regenerate", "name": "甲"}
        job.status = mm.JobStatus(state="processing", job="m_1")
        job._current_task = asyncio.create_task(slow_stop())
        await asyncio.sleep(0)
        await job.cancel_current_job()
        assert job.status.state == "done"
        again = asyncio.create_task(job.regenerate())
        await asyncio.sleep(0.03)
        await job.cancel_current_job()
        with pytest.raises(mm.JobBusyError, match="已取消"):
            await again
        await asyncio.sleep(0.05)
        assert job.status.state == "done" and _old_kept(job)
        await job.regenerate()                # 之後再按就正常
        await _wait(job)
        assert job.status.state == "done" and len(job.saved) == 1
    asyncio.run(go())


def test_cancelling_twice_keeps_the_meeting_on_screen(job):
    async def go():
        await job.regenerate()
        await asyncio.sleep(0.02)
        await job.cancel_current_job(by="乙")
        assert (await job.cancel_current_job(by="甲"))["status"] == "ignored"
        assert (job.status.state, job.status.job) == ("done", "m_1") and _old_kept(job)
    asyncio.run(go())


def test_a_slow_cancel_does_not_overwrite_the_next_recording(job, monkeypatch):
    """取消要等推送送完；等的時候別人的取消先做完、下一場已經開錄：不把那場改成閒置 (Mac P264 低2)。"""
    import ws_manager

    async def slow(kind, _payload):
        if kind == "vu":
            job.status = mm.JobStatus(state="recording", job="m_9", msg="錄音中")
    monkeypatch.setattr(ws_manager.ws_manager, "broadcast", slow)
    job.status = mm.JobStatus(state="recording", job="m_8")
    asyncio.run(job.cancel_current_job(by="甲"))
    assert (job.status.state, job.status.job, job.status.msg) == ("recording", "m_9", "錄音中")


def test_the_old_recording_job_only_looks_at_its_own_flag():
    """取消後馬上錄下一場：舊工作的進度計時器、例外收尾、預先整理的收拾都不能碰新那場 (Mac P264 低5；
    行為由 Mac 的 test_review_regen_minutes_p264 驗，這裡只看寫法)。"""
    src = Path(mm.__file__).read_text(encoding="utf-8")
    body = src[src.index("    async def _pipeline_worker("):src.index("    async def _old_job_stopped(")]
    tick = body[body.index("async def _llm_ticker"):body.index("await self._generate_summary_llm(")]
    assert "while not llm_done_event.is_set() and not job_token.is_set():" in tick
    assert tick.index("await asyncio.sleep(") < tick.index("if job_token.is_set():") < tick.index("self.status.progress = pct")
    after = body[body.index("await self._generate_summary_llm("):]
    assert after.index("if job_token.is_set():") < after.index("post_process_minutes(")
    tail = after[after.index("except asyncio.CancelledError:"):]
    assert "self._cancellation_token" not in tail and "if job_token.is_set():" in tail
    assert tail.index("if self.status.job in (None, job_id):") < tail.index("self._premap_task.cancel()")


def test_status_carries_the_version_of_the_minutes(job):
    """沒看到「整理中」的網頁 (手機休眠) 靠 result_rev 知道紀要換了。"""
    before = job.status_payload()["result_rev"]
    assert before == job.status_payload()["result_rev"] != 0
    job.result.markdown = "# 新紀要"
    assert job.status_payload()["result_rev"] != before
    job.result = None
    assert job.status_payload()["result_rev"] == 0
    body = re.search(r"async function handleStatusUpdate\(st\) \{.*?\n\}", UI, re.S).group(0)
    assert body.index("const seenRev = ") < body.index("lastStatus = st;") < body.index("if (st.result_rev !== seenRev) lastJob = null;") \
        < body.index("st.job !== lastJob")


def test_page_drops_the_translation_of_replaced_minutes():
    body = re.search(r"async function loadResult\(\) \{.*?\n\}", UI, re.S).group(0)
    assert body.index("const before = ") < body.index("result = await api(API.result)") < body.index("before !== result.markdown") < body.index("el.enBox.hidden = true")


# ---------- 重新整理時畫面上的其他東西 (Mac P264 提醒 1～4) ----------
OLD_METRICS = {"record_status": "done", "record_elapsed": 60.0, "stt_status": "done", "stt_engine": "SenseVoice", "llm_status": "done",
               "llm_duration": 88.0, "llm_backend": "舊模型", "summary_chunks": 5}


@pytest.mark.parametrize("end", ["done", "error", "cancel"])
def test_recording_numbers_stay_on_screen(job, monkeypatch, end):
    """原本按了重新整理，錄音時間、出稿時間變回「待命」，存檔裡也不見；寫紀要的指標做完換新、沒做成換回來。"""
    job.status = mm.JobStatus(state="done", job="m_1", metrics=dict(OLD_METRICS), translation_live="Next year's budget")
    job.result.llm_backend = "舊模型"
    if end == "error":
        monkeypatch.setattr(mm, "aiter_chat_stream", _stream(40))
    kept = []
    monkeypatch.setattr(job, "_save_last_meeting", lambda: kept.append(dict(job.status.metrics)) or True)

    async def go():
        await job.regenerate()
        st = job.status
        assert (st.state, st.phase, st.job, st.transcript_live) == ("processing", "summarize", "m_1", TALK)
        assert st.metrics["record_status"] == "done" and st.metrics["llm_status"] == "running" and "summary_chunks" not in st.metrics
        assert "llm_duration" not in st.metrics
        await asyncio.sleep(0.02)
        if end == "cancel":
            await job.cancel_current_job()
        await _wait(job)
    asyncio.run(go())
    assert job.status.translation_live == "Next year's budget" and job.status.transcript_live == TALK
    if end == "done":
        m = kept[0]
        assert {k: m[k] for k in ("record_status", "record_elapsed", "stt_status", "stt_engine")} == {
            k: OLD_METRICS[k] for k in ("record_status", "record_elapsed", "stt_status", "stt_engine")}
        assert m["llm_status"] == "done" and 0 < m["llm_duration"] < 5 and m["llm_tps"] > 0
        assert m["llm_backend"] == job.result.llm_backend == "假模型"
    else:
        assert job.status.metrics == OLD_METRICS and job.result.llm_backend == "舊模型" and not kept


def test_numbers_of_another_meeting_are_not_used(job):
    """上一場錄音失敗、盒子上還是更早那場的紀要：不把失敗那場的指標算到這場。"""
    job.status = mm.JobStatus(state="error", job="m_9", metrics=dict(OLD_METRICS), translation_live="other")

    async def go():
        await job.regenerate()
        assert "record_status" not in job.status.metrics and job.status.translation_live is None
        await _wait(job)
    asyncio.run(go())
    assert job.status.state == "done"


def test_failed_save_is_said_on_screen(job, monkeypatch):
    async def go():
        await job.regenerate()
        await _wait(job)
    asyncio.run(go())
    assert job.status.msg == "會議紀要已重新整理完畢。"
    monkeypatch.undo()
    monkeypatch.setattr(mm, "save_last_meeting", lambda *_a: False)
    monkeypatch.setattr(mm, "aiter_chat_stream", _stream())
    monkeypatch.setattr(mm, "apply_meeting_glossary", lambda t: (t, 0))

    async def single(_text):
        return False, 0
    job._summary_plan = single
    del job._save_last_meeting
    asyncio.run(go())
    assert job.status.state == "done" and "存檔失敗" in job.status.msg


def test_loading_note_of_the_next_recording_stays(job):
    """模型載入中取消、再錄一場：舊的載入做完，不能把新那場的「載入中」拿掉。"""
    old = job.status = mm.JobStatus(state="recording", job="m_8")

    def load():
        job.status = mm.JobStatus(state="recording", job="m_9", metrics={"live_asr_loading": "qwen17"})
    job._warm_live_asr("qwen17", load)
    assert job.status.metrics == {"live_asr_loading": "qwen17"} and "live_asr_loading" not in old.metrics


def test_refused_press_does_not_say_everything_is_done():
    body = re.search(r"(?:async function regenerateMinutes\(|el\.regenBtn\.addEventListener\('click', async).*?\n\}", UI, re.S).group(0)
    assert body.index("const doneBefore = handledDoneJob;") < body.index("setState('processing');")
    fail = body[body.index("} catch (e) {"):]
    assert fail.index("handledDoneJob = doneBefore;") < fail.index("el.progress.hidden = true;") < fail.index("poll();")


# ---------- 換不換逐段比 (Mac 複審 0134 中1、低1、低2) ----------
TODO = "## 待辦\n| 事項 | 負責人 | 時間 |\n|---|---|---|\n| 送預算表 | 劉課長 | 10/7 |\n\n"
ROW = [{"item": "送舊表", "owner": "劉課長", "due": "10/7"}]


@pytest.mark.parametrize("old_todos,old_decisions,new,lost", [
    (ROW, [mm.SECTION_MISSING_NOTE], HALF, "待辦"),                                  # 原本只缺決議，新的連待辦也沒了
    ([], ["舊決議"], HALF, "決議"),
    (ROW, ["舊決議"], HALF, "待辦、決議"),
    (ROW, ["舊決議"], HALF + "\n" + TODO + "## 決議", "決議"),                        # 剛寫完標題就到上限，會被補成「無」
    (ROW, ["舊決議"], HALF + "\n" + TODO + "## 決議\n-", "決議"),
    (ROW, ["None"], HALF + "\n## 待辦", "待辦"),
    (ROW, ["舊決議"], HALF + "\n## 待辦\n| 事項 | 負責人 | 時間 |\n|---|---|---|\n| | | |\n\n## 決議\n- 通過明年預算", "待辦"),      # 中間那段只有表頭
    (ROW, ["舊決議"], HALF + "\n## 決議\n- 通過明年預算\n\n## 待辦\n| 事項 | 負責人 |", "待辦"),
    (ROW, ["舊決議"], HALF + "\n" + TODO + "## 決議\n1.", "決議"),
    (ROW, ["舊決議"], HALF + "\n" + TODO + "## 決議\n1", "決議"),
    (ROW, ["舊決議"], HALF + "\n" + TODO + "## 決議\n1. 通過", ""),
    (ROW, ["舊決議"], HALF + "\n## 待辦\n- 無\n\n## 決議\n- 通過明年預算", ""),
    (ROW, [mm.SECTION_MISSING_NOTE], HALF + "\n" + TODO, ""),                         # 一樣只缺決議：照換
    ([{"item": "無", "owner": "-", "due": "-"}], ["無"], HALF, ""),
    (ROW, ["舊決議"], HALF + "\n" + TODO + "## 決議\n- 無", ""),                      # 沒到上限、模型判斷沒有決議：照換
], ids=["todo_lost", "decision_lost", "both_lost", "only_heading", "only_dash", "only_todo_heading", "blank_table", "half_header", "only_number", "only_digit", "numbered", "says_no_todos", "same_gap", "old_had_none", "model_says_none"])
def test_replaced_only_when_no_written_section_disappears(job, monkeypatch, old_todos, old_decisions, new, lost):
    monkeypatch.setattr(mm, "aiter_chat_stream", _stream(text=new))
    monkeypatch.setattr(mm, "post_process_minutes", lambda md, _t: md)          # 後處理補內容另外測
    job.result.todos, job.result.decisions = old_todos, old_decisions

    async def go():
        await job.regenerate()
        await _wait(job)
    asyncio.run(go())
    if lost:
        assert job.status.state == "error" and job.status.msg.endswith(f"這次沒寫到{lost}")
        assert job.result.markdown == "# 舊紀要" and job.result.decisions == old_decisions and not job.saved
    else:
        assert job.status.state == "done" and len(job.saved) == 1 and "預算" in job.result.summary[0]


@pytest.mark.parametrize("lang", ["zh", "en", "ja"])
@pytest.mark.parametrize("order", ["todo_first", "decision_first", "numbered"])
def test_cut_at_any_character_is_noticed(lang, order):
    """在每一個字截斷：少了一段的都看得出來，三段都有字的不算 (0135 只看最後一行，停在表頭、「1.」會漏；Mac P264f 低7)。"""
    dec = "## 決議\n- 通過出貨安排\n- 品保部重新分工\n\n" if order != "numbered" else "## 決議\n1. 通過出貨安排\n2. 品保部重新分工\n\n"
    text = mm.localize_minutes("## 摘要\n- 出貨：下週開始安排\n\n" + (dec + TODO if order == "decision_first" else TODO + dec), lang)
    seen = set()
    for i in range(text.index("\n") + 3, len(text) + 1):
        got = mm.clean_summary_markdown(mm.to_internal_sections(text[:i]))
        unwritten = mm._has_unwritten_section(got)
        done = mm.ensure_sections(got)
        cut = unwritten or mm.SECTION_MISSING_NOTE in done
        lost = len(mm.written_sections(**mm.parse_markdown_minutes(mm.post_process_minutes(done, "會議討論了出貨安排。")))) < 3
        assert cut is lost, (text[:i][-24:], cut, lost)
        seen.add(cut)
    assert seen == {True, False}


@pytest.mark.parametrize("when", ["was_writing", "was_done"])
def test_leftover_running_mark_is_not_restored(job, when):
    """錄完、整理中按取消，再重新整理又取消：指標是那場的，但不能停在「整理中」(Mac P264f 中2)。"""
    job._result_metrics = {**OLD_METRICS, "llm_status": "running" if when == "was_writing" else "done"}
    job.status = mm.JobStatus(state="idle")

    async def go():
        await job.regenerate()
        await asyncio.sleep(0.01)
        await job.cancel_current_job()
    asyncio.run(go())
    m = job.status.metrics
    assert job.status.state == "done" and m["record_elapsed"] == 60.0
    assert m.get("llm_status") == (None if when == "was_writing" else "done")


def test_numbers_change_together_with_the_result():
    """逐字稿出來、結果換成新那場的地方，指標也要一起換：之後整理中取消、再重新整理都看這一份。"""
    src = Path(mm.__file__).read_text(encoding="utf-8")
    body = src[src.index("    async def _pipeline_worker("):src.index("    async def _old_job_stopped(")]
    first = body.index("self.result = MeetingResult(")
    assert first < body.index("self._result_metrics = self.status.metrics", first) < body.index('broadcast("transcript_ready"')


def test_a_section_filled_in_from_the_transcript_counts(job, monkeypatch):
    """模型沒寫到決議，後處理從逐字稿補得回來：不算缺 (原本先看缺不缺才後處理，擋掉)。"""
    talk = TALK + "最後決議事項，預算方面決議是通過明年預算兩百萬元。"
    job.result.transcript = talk
    monkeypatch.setattr(mm, "aiter_chat_stream", _stream(text=HALF + "\n" + TODO))
    assert mm.SECTION_MISSING_NOTE not in mm.post_process_minutes(mm.ensure_sections(HALF + "\n" + TODO), talk)

    async def go():
        await job.regenerate()
        await _wait(job)
    asyncio.run(go())
    assert job.status.state == "done" and any("預算" in d for d in job.result.decisions)


@pytest.mark.parametrize("cut", [False, True])
def test_fallback_text_is_not_minutes(job, monkeypatch, cut):
    """第一次整理時 LLM 沒回應，手上是保底文字：重新整理寫出來的就算缺一段、有段沒重點也比它好。"""
    monkeypatch.setattr(mm, "aiter_chat_stream", _stream(0))
    fallback = asyncio.run(job._generate_summary_llm(TALK))
    p = mm.parse_markdown_minutes(fallback)
    assert len(p["summary"]) == len(p["todos"]) == len(p["decisions"]) == 1 and mm.written_sections(**p) == []
    job.result.summary, job.result.todos, job.result.decisions = p["summary"], p["todos"], p["decisions"]
    assert mm.written_sections(**mm.localize_parsed(p, "en")) == []
    monkeypatch.setattr(mm, "aiter_chat_stream", _stream(text=HALF if cut else GOOD))
    write = job._generate_summary_llm

    async def with_empty(*a, **k):
        text = await write(*a, **k)
        job._empty_segs = 1
        return text
    monkeypatch.setattr(job, "_generate_summary_llm", with_empty)

    async def go():
        await job.regenerate()
        await _wait(job)
    asyncio.run(go())
    assert job.status.state == "done" and "預算" in job.result.summary[0]


# ---------- 複審 0134 低3～6 ----------
def test_a_dropped_connection_does_not_count_as_just_used(monkeypatch):
    """hailo-ollama 中途關掉連線 (多半重開了)：記成失敗，也不能當成 LLM 剛用過、還在 NPU 上。"""
    import httpx
    import requests
    import llm_backend as lb
    seen = []
    monkeypatch.setattr(lb.request_metrics.stages, "record", lambda _k, _n, code, _ms: seen.append(code))
    monkeypatch.setattr(lb, "_hailo_inflight", 0)
    monkeypatch.setattr(lb, "_hailo_last_activity", 0.0)

    def use(err=None):
        try:
            with lb._hailo_activity(True, "hailo"):
                if err is not None:
                    raise err
        except type(err) if err is not None else ():
            pass
        return lb.hailo_idle_seconds()
    assert use() is not None and seen == [200]
    for err in (httpx.RemoteProtocolError("x"), httpx.ConnectError("x"), httpx.ReadError("x"), requests.exceptions.ConnectionError("x")):
        assert use() is not None and use(err) is None and seen[-2:] == [200, 500]
    for err in (httpx.ReadTimeout("x"), ValueError("x")):      # 太慢、回應看不懂：模型還在
        assert use() is not None and use(err) is not None
    src = Path(lb.__file__).read_text(encoding="utf-8")
    body = src[src.index("async def aiter_chat_stream("):]
    line = next(x for x in body.splitlines() if "串流沒有結束記號就斷了" in x)
    loop = next(x for x in body.splitlines() if "async for line in resp.aiter_lines():" in x)
    assert line.index("raise") == loop.index("async for")      # 在連線裡面丟，才會記成失敗


def test_numbers_come_back_after_another_recording_was_cancelled(job, monkeypatch):
    """錄了別場又取消：狀態是閒置，手上還是原本那場。重新整理要用那場存下來的指標，不是空的。"""
    monkeypatch.undo()
    monkeypatch.setattr(mm, "save_last_meeting", lambda *_a: True)
    job.__dict__.pop("_save_last_meeting", None)
    job.status = mm.JobStatus(state="done", job="m_1", metrics={**OLD_METRICS, "npu_llm_released": True})
    assert job._save_last_meeting() is True
    job.status = mm.JobStatus(state="idle", metrics={"record_status": "cancelled"})
    monkeypatch.setattr(mm, "apply_meeting_glossary", lambda t: (t, 0))
    monkeypatch.setattr(mm, "aiter_chat_stream", _stream())

    async def single(_text):
        return False, 0
    job._summary_plan = single

    async def go():
        await job.regenerate()
        m = job.status.metrics
        assert m["record_status"] == "done" and m["stt_engine"] == "SenseVoice" and "summary_chunks" not in m
        assert "npu_llm_released" not in m       # 錄音開始時卸過，不代表現在不在：不寫「先載入，約 1 分鐘」
        await _wait(job)
    asyncio.run(go())
    assert job.status.state == "done" and job.status.metrics["record_elapsed"] == 60.0


def test_numbers_are_loaded_with_the_last_meeting(monkeypatch):
    saved = {"result": mm.MeetingResult(job="m_1", started_at="2026-12-25T10:00:00", transcript=TALK).model_dump(), "status": {"metrics": dict(OLD_METRICS)}}
    monkeypatch.setattr(mm, "load_last_meeting", lambda: saved)
    m = mm.MeetingJobManager()
    assert m._result_metrics == m.status.metrics == OLD_METRICS and mm.MeetingJobManager._result_metrics == {}


def test_page_leaves_processing_and_restores_old_minutes():
    body = re.search(r"async function handleStatusUpdate\(st\) \{.*?\n\}", UI, re.S).group(0)
    assert body.index("if (st.state === 'processing') lastJob = null;") < body.index("st.job !== lastJob")
    assert "st.state === 'error' && st.job && st.job !== lastJob" in body and "await restoreMinutes(st.job)" in body
    restore = re.search(r"async function restoreMinutes\(job\) \{.*?\n\}", UI, re.S).group(0)
    assert "r.job === job" in restore                  # 錄音失敗時盒子上是別場的結果，不拿來顯示
    assert UI.count("poll();   // 沒有開始 (例如 409)") == 1
