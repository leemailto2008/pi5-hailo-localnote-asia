"""候選 ⑮ 的交錯測試 (Mac P256 第 6 點)：keep_dropped_extra、keep_overflow (⑬ 噪音片／⑧ 日韓片)、take_overflow 多執行緒同時呼叫。
產品裡錄音中這三個都在同一條切片執行緒 (meeting_minutes 的 to_thread(speech_to_text_live …) 一片一片做)，take_overflow 在錄完的
backfill_overflow／外層 finally；這裡用鎖壓力測：不死結、_overflow 任何時候 ≤ OVERFLOW_MAX、被擠掉的片 (只會是 ⑬／⑮ 片) overflow_kept 標回 False、
每片最後的 overflow_kept 和「有沒有被取出」一致。"""
import sys
import threading
import types

import numpy as np

sys.modules.setdefault("config", types.SimpleNamespace(WHISPER_MODEL_SIZE="small", WHISPER_DEVICE="cpu", WHISPER_COMPUTE_TYPE="int8",
                                                       DEFAULT_TTS_VOICE="zh-TW-HsiaoChenNeural", DATA_DIR="/nonexistent-dropkeep-thr"))
import sv_lang_guard as g  # noqa: E402

AUDIO = np.zeros(160, dtype=np.float32)
N = 400
JOIN = 20.0


class _WatchLock:
    """包住 _pending_lock：每次放開前記錄 _overflow 長度 (鎖內看到的最大值)。"""

    def __init__(self, guard):
        self._lk = threading.Lock()
        self._guard = guard
        self.max_len = 0

    def __enter__(self):
        self._lk.acquire()
        return self

    def __exit__(self, *exc):
        self.max_len = max(self.max_len, len(self._guard._overflow))
        self._lk.release()
        return False


def test_interleaved_keep_and_take():
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    for _ in range(g.EARLY_DEFER_MAX):       # 名額用完：之後標日／韓的片走 ⑧ 名額外
        assert guard.defer(AUDIO, "<|ko|>", "t", {}, early=True)
    watch = _WatchLock(guard)
    guard._pending_lock = watch
    outs = {"extra": [], "gap": [], "jako": []}
    taken = []
    errors = []
    start = threading.Barrier(4)

    def run(fn):
        def wrap():
            try:
                start.wait()
                fn()
            except Exception as e:   # noqa: BLE001 — 收集起來在主執行緒斷言 (不吞掉)
                errors.append(repr(e))
        return wrap

    def extra():
        for _ in range(N):
            o = {}
            outs["extra"].append(o)
            guard.keep_dropped_extra({"audio": AUDIO, "lang": "<|ja|>", "text": "モズバリオ.", "sv_out": o, "t": 0.0})

    def gap():
        for _ in range(N):
            o = {}
            outs["gap"].append(o)
            guard.keep_overflow(AUDIO, "<|nospeech|>", ".", o)

    def jako():
        for _ in range(N):
            o = {}
            outs["jako"].append(o)
            guard.keep_overflow(AUDIO, "<|ko|>", "디아시파.", o)

    def take():
        for _ in range(N // 4):
            taken.extend(guard.take_overflow())

    threads = [threading.Thread(target=run(f), daemon=True) for f in (extra, gap, jako, take)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(JOIN)
    assert not any(t.is_alive() for t in threads), "死結或卡住"
    assert errors == []
    assert watch.max_len <= g.OVERFLOW_MAX
    rest = guard.take_overflow()
    assert len(rest) <= g.OVERFLOW_MAX
    held = {id(it["sv_out"]) for it in taken + rest if it.get("sv_out") is not None}
    for kind, lst in outs.items():
        for o in lst:
            # 留下過 (overflow_kept 標過) 的片：還被取出 (taken／rest) ＝ True；被擠掉的 ＝ False；沒留的沒有這個鍵。
            # 會被擠的只有 ⑬ 片和 ⑮ 片 (0091：⑧ 的日／韓片沒有 ⑬ 片時擠最新 ⑮ 片)；⑧ 的日／韓片不會被擠。
            if id(o) in held:
                assert o.get("overflow_kept") is True, kind
            elif "overflow_kept" in o:
                assert o["overflow_kept"] is False and kind in ("gap", "extra"), kind
