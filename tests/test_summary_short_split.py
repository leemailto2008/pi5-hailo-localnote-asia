"""短會議紀要也切兩半、4B＋CPU 兩路 (2026-12-05 .228 short_dual_ab)：只在中文、紀要模型 4B、兩路可用、
500 字以上、切完正好 2 段要交給 LLM 時；其他情況照舊單次整理。"""
import asyncio
import json
import math
import os
import sys
import types

sys.modules.setdefault("config", types.SimpleNamespace(WHISPER_MODEL_SIZE="small", WHISPER_DEVICE="cpu", WHISPER_COMPUTE_TYPE="int8",
                                                       DEFAULT_TTS_VOICE="zh-TW-HsiaoChenNeural", DATA_DIR="/tmp"))
import meeting_minutes as mm  # noqa: E402

FX = os.path.join(os.path.dirname(__file__), "..", "tools", "e2e", "fixtures")


import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _dual_map_on(monkeypatch):
    """切兩半只在兩路開著時做；12-07 起兩路預設關 (Andrew)，這裡測的是開著時的行為 (要關的測試自己再設 False)。"""
    monkeypatch.setattr(mm, "SUMMARY_DUAL_MAP", True)


def _fixture_text(name):
    with open(os.path.join(FX, name), encoding="utf-8") as f:
        return "".join(t for _spk, t in json.load(f)["lines"])


def test_three_and_five_minute_meetings_split_when_4b_and_dual():
    for name in ("meeting_3min.json", "meeting_5min.json"):
        text = _fixture_text(name)
        assert len(text) <= mm.LANG_LIMITS["zh"]["single_max"]
        chunk = mm.short_split_chunk(text, "zh", big_model=True, dual_ok=True)
        assert chunk == math.ceil(len(text) / 2) + 20
        pieces = mm.split_with_recap(text, chunk)
        assert len(pieces) == 3 and mm.is_recap_chunk(pieces[-1])      # 兩半＋結尾總結 (直接用原句)


def test_short_split_off_cases(monkeypatch):
    text = _fixture_text("meeting_3min.json")
    assert mm.short_split_chunk(text, "zh", big_model=False, dual_ok=True) == 0      # 1.7B 沒量過
    assert mm.short_split_chunk(text, "zh", big_model=True, dual_ok=False) == 0      # CPU 那一路不可用
    assert mm.short_split_chunk(text, "en", big_model=True, dual_ok=True) == 0       # 兩路只開中文
    assert mm.short_split_chunk(text[:450], "zh", big_model=True, dual_ok=True) == 0  # 500 字以下沒量過
    assert mm.short_split_chunk(text * 3, "zh", big_model=True, dual_ok=True) == 0   # 超過單次上限：照舊長會議分段
    monkeypatch.setattr(mm, "SUMMARY_SHORT_SPLIT_MIN", 0)
    assert mm.short_split_chunk(text, "zh", big_model=True, dual_ok=True) == 0
    monkeypatch.setattr(mm, "SUMMARY_SHORT_SPLIT_MIN", 500)
    monkeypatch.setattr(mm, "SUMMARY_DUAL_MAP", False)
    assert mm.short_split_chunk(text, "zh", big_model=True, dual_ok=True) == 0


def test_long_recap_counts_as_llm_chunk(monkeypatch):
    """結尾總結超過直接採用原句的長度就要交給 LLM → 切出 3 段 LLM，不比單次快 → 不切。"""
    text = _fixture_text("meeting_3min.json")
    monkeypatch.setattr(mm, "SUMMARY_RECAP_VERBATIM_MAX", 400)
    assert mm.short_split_chunk(text, "zh", big_model=True, dual_ok=True) > 0
    monkeypatch.setattr(mm, "SUMMARY_RECAP_VERBATIM_MAX", 10)
    assert mm.short_split_chunk(text, "zh", big_model=True, dual_ok=True) == 0


def _job():
    job = mm.MeetingJobManager.__new__(mm.MeetingJobManager)   # 跳過 __init__，避免硬體與背景任務
    job.status = mm.JobStatus()
    job._cancellation_token = None
    return job


def _plan_env(monkeypatch, model="qwen3:4b", dual=True, recording=False):
    monkeypatch.setattr(mm, "_hailo_summary_model", lambda: model)
    monkeypatch.setattr(mm, "_dual_map_available", lambda: dual)
    monkeypatch.setattr(mm, "_recording_active", lambda: recording)


def test_summary_plan(monkeypatch):
    text = _fixture_text("meeting_3min.json")
    _plan_env(monkeypatch)
    assert asyncio.run(_job()._summary_plan(text)) == (True, math.ceil(len(text) / 2) + 20)
    assert asyncio.run(_job()._summary_plan(text * 3)) == (True, mm.LANG_LIMITS["zh"]["chunk"])   # 長會議照舊
    _plan_env(monkeypatch, model="qwen3:1.7b")
    assert asyncio.run(_job()._summary_plan(text)) == (False, 0)
    _plan_env(monkeypatch, dual=False)
    assert asyncio.run(_job()._summary_plan(text)) == (False, 0)
    _plan_env(monkeypatch, recording=True)
    assert asyncio.run(_job()._summary_plan(text)) == (False, 0)


def test_generate_summary_uses_plan_chunk(monkeypatch):
    text = _fixture_text("meeting_3min.json")
    _plan_env(monkeypatch)
    seen = {}

    async def fake_hier(transcript, job_id=None, chunk_chars=None):
        seen["chunk"] = chunk_chars
        return "## 摘要\n- x"
    job = _job()
    monkeypatch.setattr(job, "_generate_hierarchical_summary_llm", fake_hier)
    assert asyncio.run(job._generate_summary_llm(text)) == "## 摘要\n- x"
    assert seen["chunk"] == math.ceil(len(text) / 2) + 20
    seen.clear()
    assert asyncio.run(job._generate_summary_llm(text, plan=(True, 333))) == "## 摘要\n- x"
    assert seen["chunk"] == 333


def _map_msgs(monkeypatch, text, chunk_chars, must_load):
    """跑分段整理，記下每次 Hailo 請求送出時網頁看到的狀態文字。"""
    job = _job()
    job._hailo_pinned = False
    job._premap_notes, job._premap_prefix, job._premap_lang = [], "", ""
    job.notify_status_update = lambda: None
    job.status.progress = 65          # 主流程進紀要階段時設的進度
    msgs, progress = [], []

    class _Backend:
        is_hailo, label = True, "Hailo fake"

    async def fake_hailo(prompt, keep_alive=None, hailo_only=False, lang="zh", on_first_token=None, source=None, on_retry=None):
        msgs.append(job.status.msg)
        progress.append((job.status.progress, job._map_progress_cap))
        if on_first_token is not None:   # 第一個字出來＝模型載完
            on_first_token()
            msgs.append(job.status.msg)
        return "- 王專員追蹤交期", _Backend()

    async def broadcast(*a, **k):
        return None
    monkeypatch.setattr(mm, "stream_map_notes", fake_hailo)
    monkeypatch.setattr(mm, "SUMMARY_DUAL_MAP", False)          # 只用 Hailo 一路：每段都經過 hailo_worker
    monkeypatch.setattr(mm, "_hailo_summary_model", lambda: "qwen3:4b")
    monkeypatch.setattr(mm, "_llm_must_load_now", lambda metrics: must_load)
    monkeypatch.setitem(sys.modules, "ws_manager", types.SimpleNamespace(ws_manager=types.SimpleNamespace(broadcast=broadcast)))
    asyncio.run(job._hierarchical_summary_body(text, None, chunk_chars))
    progress.append((job.status.progress, job._map_progress_cap))
    return msgs, progress


def test_map_status_text_short_split_and_model_load(monkeypatch):
    """短會議切兩半不叫「長會議」；輪流 NPU 模式要先載入 4B 時，只有第一段寫出在載入哪個模型。"""
    text = _fixture_text("meeting_3min.json")
    chunk = math.ceil(len(text) / 2) + 20
    msgs, _ = _map_msgs(monkeypatch, text, chunk, must_load=True)
    assert len(msgs) == 3 and all(m.startswith("📝 分段整理：第") for m in msgs)
    assert "先載入 qwen3:4b" in msgs[0]
    assert msgs[1] == "📝 分段整理：第 1/3 段..."              # 第一個字出來就拿掉「先載入」
    assert "載入" not in msgs[2]
    msgs, _ = _map_msgs(monkeypatch, text, chunk, must_load=False)
    assert msgs and not any("載入" in m for m in msgs)
    msgs, _ = _map_msgs(monkeypatch, text * 3, None, must_load=False)
    assert msgs and all(m.startswith("📝 長會議分段整理：第") for m in msgs)


def test_map_progress_cap_below_next_chunk_level(monkeypatch):
    """計時器慢慢走的上限＝下一段做完時的進度減 1：3 分切兩半＋結尾總結直接採用 (3 段，1 段已有)
    → 一開始最多 82、第 1 段做完 83 (上限 94)、全部做完 95；進度不倒退。"""
    text = _fixture_text("meeting_3min.json")
    _, progress = _map_msgs(monkeypatch, text, math.ceil(len(text) / 2) + 20, must_load=False)
    assert progress == [(65, 82), (83, 94), (95, 95)]
    _, progress = _map_msgs(monkeypatch, text * 3, None, must_load=False)
    levels = [p for p, _cap in progress]
    assert levels == sorted(levels) and levels[-1] == 95
    assert all(cap < 95 for _p, cap in progress[:-1]) and progress[-1][1] == 95


def test_estimate_short_split_with_model_load():
    """12-05 .228 輪流模式 Whisper-Medium (錄完重載 4B)：3／5／10 分紀要實際 152.5／148.9／157.6 s；
    4B 那一路＝載入＋第一段，短會議切兩半也要約 150 s (舊式 125.6／135.9 s，進度條停在 96% 半分鐘)。"""
    est, load = mm.estimate_summary_seconds, mm.LLM_LOAD_EST_S
    for chars, actual in ((665, 152.5), (1045, 148.9), (2140, 157.6)):
        assert abs(est(chars, True, dual=True, big_model=True, load_s=load) - actual) <= 15
    assert est(665, True, dual=True, big_model=True) < 80          # 4B 常駐 (SenseVoice 即時稿) 不加下限：實際 37.6–60.1 s


def test_estimate_chars_after_premap():
    """沿用錄音中預先整理的段時，進度條只算錄完還要整理的字數 (12-05 .228 輪流模式 60 分 SV：
    沿用 11 段、剩 1565 字，照整份 12,487 字估 378 s、實際 72 s)；前段不同或語言不同 (不沿用) 照整份算。"""
    text = _fixture_text("meeting_3min.json") * 6
    job = _job()
    cut = len(text) * 2 // 3
    job._premap_notes, job._premap_prefix, job._premap_lang = ["- 王專員追蹤交期"], text[:cut], "zh"
    rest = len(text[cut:].strip())
    assert job._summary_est_chars("  " + text + "\n", True, "zh") == rest
    assert job._summary_est_chars(text, False, "zh") == len(text)          # 單次整理不沿用
    assert job._summary_est_chars(text, True, "en") == len(text)           # 語言不同不沿用
    assert job._summary_est_chars("X" + text, True, "zh") == len(text) + 1  # 前段不同不沿用
    job._premap_notes = []
    assert job._summary_est_chars(text, True, "zh") == len(text)
    est = mm.estimate_summary_seconds
    assert abs(est(1565, True, dual=True, big_model=True) - 72.3) <= 15
    assert est(12487, True, dual=True, big_model=True) > 300


def test_hierarchical_uses_same_premap_reuse_rule(monkeypatch):
    """分段整理沿用預先整理的條件與進度條預估相同 (premap_reusable)：沿用時只送剩下的段。"""
    text = _fixture_text("meeting_3min.json") * 6
    seen = []
    job = _job()
    job._hailo_pinned = False
    job.notify_status_update = lambda: None
    job.status.progress = 65
    cut = len(text) // 2
    while text[cut - 1] not in "。！？":
        cut += 1
    job._premap_notes, job._premap_prefix, job._premap_lang = ["- 王專員追蹤交期"], text[:cut], "zh"
    expect_rest = job._summary_est_chars(text, True, "zh")

    class _Backend:
        is_hailo, label = True, "Hailo fake"

    async def fake_hailo(prompt, keep_alive=None, hailo_only=False, lang="zh", on_first_token=None, source=None, on_retry=None):
        seen.append(len(source or ""))
        return "- 王專員追蹤交期", _Backend()

    async def broadcast(*a, **k):
        return None
    monkeypatch.setattr(mm, "stream_map_notes", fake_hailo)
    monkeypatch.setattr(mm, "SUMMARY_DUAL_MAP", False)
    monkeypatch.setattr(mm, "_hailo_summary_model", lambda: "qwen3:4b")
    monkeypatch.setattr(mm, "_llm_must_load_now", lambda metrics: False)
    monkeypatch.setitem(sys.modules, "ws_manager", types.SimpleNamespace(ws_manager=types.SimpleNamespace(broadcast=broadcast)))
    asyncio.run(job._hierarchical_summary_body(text, None, None))
    assert job.status.metrics["summary_premap_used"] == 1
    assert 0 < sum(seen) <= expect_rest < len(text)


def test_map_retry_adds_to_remaining_time(monkeypatch):
    """逐段重點要重寫 (stream_map_notes 呼叫 on_retry)：網頁剩餘時間加上第一次用掉的時間 (12-05 D：預估 67 s、實際 125 s)。"""
    text = _fixture_text("meeting_3min.json") * 3
    job = _job()
    job._hailo_pinned = False
    job._premap_notes, job._premap_prefix, job._premap_lang = [], "", ""
    job.notify_status_update = lambda: None
    job.status.progress = 65
    retried = []

    class _Backend:
        is_hailo, label = True, "Hailo fake"

    async def fake_hailo(prompt, keep_alive=None, hailo_only=False, lang="zh", on_first_token=None, source=None, on_retry=None):
        if not retried and on_retry is not None:
            retried.append(1)
            on_retry()
        return "- 王專員追蹤交期", _Backend()

    async def broadcast(*a, **k):
        return None
    monkeypatch.setattr(mm, "stream_map_notes", fake_hailo)
    monkeypatch.setattr(mm, "SUMMARY_DUAL_MAP", False)
    monkeypatch.setattr(mm, "_hailo_summary_model", lambda: "qwen3:4b")
    monkeypatch.setattr(mm, "_llm_must_load_now", lambda metrics: False)
    added = []
    monkeypatch.setattr(job, "_add_est_extra", added.append)
    monkeypatch.setitem(sys.modules, "ws_manager", types.SimpleNamespace(ws_manager=types.SimpleNamespace(broadcast=broadcast)))
    asyncio.run(job._hierarchical_summary_body(text, None, None))
    assert retried == [1] and len(added) == 1 and added[0] >= 0
    job2 = _job()
    job2._add_est_extra(12.5)
    job2._add_est_extra(-3)                       # 負的不減
    assert job2._summary_est_extra == 12.5
