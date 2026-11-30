"""錄音結束後等尾端切片：有進展就繼續等，定稿後遲到的切片不改稿 (2026-12-01)。"""
import asyncio
import inspect

import meeting_minutes as mm


def _run(finish_after, progress_every=None, **kw):
    async def go():
        done, n, ticks = asyncio.Event(), [0], [0]
        loop = asyncio.get_running_loop()
        if finish_after is not None:
            loop.call_later(finish_after, done.set)

        async def worker():
            while progress_every is not None:
                await asyncio.sleep(progress_every)
                n[0] += 1

        t = asyncio.ensure_future(worker())
        try:
            ok = await mm.wait_for_tail(done, lambda: n[0], 2, lambda: ticks.__setitem__(0, ticks[0] + 1),
                                        tick_sec=0.01, **kw)
        finally:
            t.cancel()
        return ok, ticks[0]

    return asyncio.run(go())


def test_returns_when_worker_finishes():
    assert _run(0.05, idle_sec=5.0, cap_sec=5.0)[0] is True


def test_keeps_waiting_while_slices_progress():
    # 總共 0.6 s，超過單次沒進展的 0.2 s；每 0.08 s 有進展就不能放棄
    assert _run(0.6, progress_every=0.08, idle_sec=0.2, cap_sec=5.0)[0] is True


def test_gives_up_without_progress():
    ok, ticks = _run(None, idle_sec=0.1, cap_sec=5.0)
    assert ok is False and ticks > 0


def test_cap_stops_endless_progress():
    assert _run(None, progress_every=0.02, idle_sec=1.0, cap_sec=0.3)[0] is False


def test_default_limits_cover_a_slow_whisper_slice():
    sig = inspect.signature(mm.wait_for_tail)
    assert sig.parameters["idle_sec"].default >= 30 and mm.TAIL_MIN_CAP_SEC >= 60


def test_late_slice_is_dropped_after_finalizing():
    src = inspect.getsource(mm)
    guard = src.index("if tail_closed[0]:")
    assert guard < src.index("live_segments.append(clean_t)")
    assert src.index("tail_closed[0] = True") > src.index("await wait_for_tail(")
