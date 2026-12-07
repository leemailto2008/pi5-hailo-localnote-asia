"""長會議逐段整理同時用 Hailo 與 CPU Ollama (2026-11-15)：Hailo 從前面、CPU 從後面，每段只整理一次、順序不亂；
開始錄音時 CPU 那一路停下、把那段交回 Hailo；關掉或 CPU 不可用時跟以前一樣全部給 Hailo。"""
import asyncio
import os
import re
import sys
import types

sys.modules.setdefault("config", types.SimpleNamespace(WHISPER_MODEL_SIZE="small", WHISPER_DEVICE="cpu", WHISPER_COMPUTE_TYPE="int8",
                                                       DEFAULT_TTS_VOICE="zh-TW-HsiaoChenNeural", DATA_DIR="/tmp"))
import meeting_minutes as mm  # noqa: E402


class _Backend:
    def __init__(self, hailo):
        self.is_hailo = hailo
        self.label = "Hailo-10H NPU fake" if hailo else "CPU Ollama fake"


def _transcript():
    topics = []
    for i in range(1, 19):
        topics.append(f"第{i}個議題是採購進度。" + f"供應商第{i}批零件預計下週到貨，請王專員追蹤交期並回報主管，" * 12)
    return "".join(topics)


NOTE = ("- 第{idx}段重點：王專員追蹤交期並在週五前回報主管\n- 採購：供應商第{idx}批零件預計下週到貨\n"
        "- 預算：本季採購預算三百萬元由劉課長控管")   # 整理後 >= 50 字 (真實輸出 70–150 字)


def _setup(monkeypatch, dual=True, recording=lambda: False, cpu_stop_after=None, cpu_template_only=False,
           transcript=None, premap=None, cpu_delay=0.025, hailo_delay=0.01, hailo_empty_for=(), cpu_tiny=False,
           load_delay=0.0, retry_on=(), on_hailo=None, premap_secs=()):
    calls = {"hailo": [], "cpu": [], "cpu_stopped": [], "hailo_cancelled": []}
    monkeypatch.setattr(mm, "map_user_prompt", lambda piece, idx, total, lang="zh": f"IDX={idx}")
    monkeypatch.setattr(mm, "DUAL_MAP_POLL_S", 0.005)

    async def fake_hailo(prompt, keep_alive=None, hailo_only=False, lang="zh", source=None, on_retry=None, on_first_token=None):
        idx = int(re.search(r"IDX=(\d+)", prompt).group(1))
        calls["hailo"].append(idx)
        try:
            if on_first_token is not None:   # 輪流模式錄完第一段：先載入模型，第一個字出來＝載完
                await asyncio.sleep(load_delay)
                on_first_token()
            await asyncio.sleep(hailo_delay(idx) if callable(hailo_delay) else hailo_delay)
            if idx in retry_on and on_retry is not None:   # 寫壞要重寫 (stream_map_notes 重寫前呼叫 on_retry)
                on_retry()
            if on_hailo is not None:
                on_hailo(idx, job)
        except asyncio.CancelledError:
            calls["hailo_cancelled"].append(idx)
            raise
        if idx in hailo_empty_for:
            return "", _Backend(True)
        return NOTE.format(idx=idx), _Backend(True)

    async def fake_cpu(prompt, lang="zh", should_stop=None):
        idx = int(re.search(r"IDX=(\d+)", prompt).group(1))
        calls["cpu"].append(idx)
        t_end = asyncio.get_running_loop().time() + (cpu_delay(idx) if callable(cpu_delay) else cpu_delay)
        while asyncio.get_running_loop().time() < t_end:   # 跟真的 stream_map_notes_cpu 一樣輪詢 should_stop
            await asyncio.sleep(0.005)
            if should_stop is not None and should_stop():
                calls["cpu_stopped"].append(idx)
                return "", None, True
        if cpu_stop_after is not None and len(calls["cpu"]) > cpu_stop_after:
            return "", None, True
        if cpu_tiny is True or (cpu_tiny and idx in cpu_tiny):   # 12-05 .228 30 分 SV：972 字的段 CPU 整理完只剩 8 字
            return "- 品質異常", _Backend(False), False
        if cpu_template_only:   # 11-16 podcast：CPU 只照抄範例標籤
            return "- 教育訓練：-\n- 客戶訂單：-\n- 預算：", _Backend(False), False
        return NOTE.format(idx=idx), _Backend(False), False

    monkeypatch.setattr(mm, "stream_map_notes", fake_hailo)
    monkeypatch.setattr(mm, "stream_map_notes_cpu", fake_cpu)
    # 不必先載入 LLM (共用模式／常駐)：不然單獨跑這個檔時 llm_backend 沒用過 → 當成輪流模式要載入 (第一段多帶 on_first_token)
    monkeypatch.setattr(mm, "_llm_must_load_now", lambda metrics: load_delay > 0)
    monkeypatch.setattr(mm, "_hailo_summary_model", lambda: "qwen3:4b")
    monkeypatch.setattr(mm, "_recording_active", recording)
    monkeypatch.setattr(mm, "_dual_map_available", lambda: True)
    monkeypatch.setattr(mm, "SUMMARY_DUAL_MAP", dual)

    async def broadcast(*a, **k):
        return None
    monkeypatch.setitem(sys.modules, "ws_manager", types.SimpleNamespace(ws_manager=types.SimpleNamespace(broadcast=broadcast)))
    job = mm.MeetingJobManager.__new__(mm.MeetingJobManager)   # 跳過 __init__，避免硬體與背景任務
    job.status = mm.JobStatus()
    job._cancellation_token = None
    job._hailo_pinned = False
    job._premap_notes, job._premap_prefix, job._premap_lang = premap or ([], "", "")
    job._premap_secs = list(premap_secs)
    job.notify_status_update = lambda: None
    out = asyncio.run(job._hierarchical_summary_body(transcript or _transcript(), None))
    return job, calls, out


def test_dual_map_hailo_front_cpu_back_each_chunk_once(monkeypatch):
    job, calls, out = _setup(monkeypatch)
    total = job.status.metrics["summary_chunks"]
    assert total >= 4
    assert sorted(set(calls["hailo"] + calls["cpu"])) == list(range(1, total + 1))   # 每段都做到
    both = set(calls["hailo"]) & set(calls["cpu"])
    assert len(both) <= 1                                        # 只有最後碰頭時 CPU 手上那段可能兩路同時做 (hailo_race)
    assert len(calls["hailo"]) == len(set(calls["hailo"])) and len(calls["cpu"]) == len(set(calls["cpu"]))
    assert calls["hailo"][0] == 1 and calls["cpu"][0] == total   # Hailo 從第一段、CPU 從最後一段
    assert max(set(calls["hailo"]) - both) < min(calls["cpu"])   # 碰頭為止，不交錯
    raced = job.status.metrics["summary_hailo_raced"]
    assert job.status.metrics["summary_cpu_chunks"] + raced == len(calls["cpu"]) and len(calls["cpu"]) >= 1
    found = [int(n) for n in re.findall(r"第(\d+)段重點", out)]
    assert found == sorted(found) and len(found) == len(set(found))   # 紀要裡順序跟逐字稿一樣、同一段不重複
    assert job._summary_est_extra == 0    # 沒有交回的段：預估不加


def test_dual_map_cpu_stops_when_recording_starts_and_hailo_takes_the_chunk(monkeypatch):
    job, calls, out = _setup(monkeypatch, cpu_stop_after=0)    # CPU 第一段就被錄音打斷
    total = job.status.metrics["summary_chunks"]
    assert calls["cpu"] == [total]
    assert sorted(calls["hailo"]) == list(range(1, total + 1))   # 交回的那段也由 Hailo 做完
    assert job.status.metrics["summary_cpu_chunks"] == 0
    assert f"第{total}段重點" in out


def test_cpu_notes_with_too_little_left_go_back_to_hailo(monkeypatch):
    """CPU 寫出一點點 (整理完 < 50 字、段 >= 500 字) 也交回 Hailo，不採用 (12-05 B3：972 字 → 8 字被採用)。"""
    job, calls, out = _setup(monkeypatch, cpu_tiny=True)
    total = job.status.metrics["summary_chunks"]
    assert calls["cpu"][0] == total and len(calls["cpu"]) <= mm.CPU_MAP_REJECT_MAX   # 寫壞 CPU_MAP_REJECT_MAX 段就收工
    assert sorted(calls["hailo"]) == list(range(1, total + 1))
    assert job.status.metrics["summary_cpu_chunks"] == 0
    assert f"第{total}段重點" in out and "品質異常" not in out
    assert job._summary_est_extra > 0     # Hailo 多做一段：網頁剩餘時間加上去 (12-05 B4 錄完 230 s、預估只算 94 s)


def test_cpu_notes_with_only_template_labels_go_back_to_hailo(monkeypatch):
    job, calls, out = _setup(monkeypatch, cpu_template_only=True)
    total = job.status.metrics["summary_chunks"]
    assert calls["cpu"][0] == total and len(calls["cpu"]) <= mm.CPU_MAP_REJECT_MAX   # 只寫範例標籤：寫壞 CPU_MAP_REJECT_MAX 段就收工
    assert sorted(calls["hailo"]) == list(range(1, total + 1))      # 那段由 Hailo 重做
    assert job.status.metrics["summary_cpu_chunks"] == 0
    assert f"第{total}段重點" in out and "教育訓練" not in out


def _two_chunks():
    """錄音後只剩 2 段 (錄音中預先整理過前段) 的常見情況：Hailo 拿第 1 段、CPU 拿第 2 段。"""
    return "".join(f"第{i}個議題是採購進度。" + f"供應商第{i}批零件預計下週到貨，請王專員追蹤交期並回報主管，" * 28 for i in (1, 2))


def test_hailo_races_slow_cpu_chunk_and_wins(monkeypatch):
    # podcast 11-18 20:46：CPU 做最後一段 55 s 沒寫出重點才交回 Hailo；Hailo 閒著時應同時做那段，先寫完就用它的
    job, calls, out = _setup(monkeypatch, transcript=_two_chunks(), cpu_delay=1.0)
    total = job.status.metrics["summary_chunks"]
    assert total == 2
    assert calls["cpu"] == [2] and calls["cpu_stopped"] == [2]   # CPU 那一份被收掉
    assert calls["hailo"] == [1, 2]
    assert job.status.metrics["summary_hailo_raced"] == 1 and job.status.metrics["summary_cpu_chunks"] == 0
    assert "第1段重點" in out and "第2段重點" in out


def test_cpu_finishing_first_cancels_hailo_race(monkeypatch):
    job, calls, out = _setup(monkeypatch, transcript=_two_chunks(), cpu_delay=0.05,
                             hailo_delay=lambda idx: 0.01 if idx == 1 else 1.0)
    assert calls["hailo"] == [1, 2] and calls["hailo_cancelled"] == [2]   # Hailo 那一份被取消
    assert job.status.metrics["summary_cpu_chunks"] == 1 and job.status.metrics["summary_hailo_raced"] == 0
    assert out.count("第2段重點") == 1


def test_race_where_neither_writes_notes_still_keeps_the_chunk(monkeypatch):
    # CPU 只照抄範例標籤、Hailo 同時做也沒寫出重點：那段交回待辦，Hailo 一般流程再做一次 (失敗就保留原文開頭)
    job, calls, out = _setup(monkeypatch, transcript=_two_chunks(), cpu_delay=0.2, cpu_template_only=True,
                             hailo_empty_for=(2,))
    assert calls["cpu"] == [2]
    assert calls["hailo"].count(2) == 2          # 同時做一次＋交回後再一次
    assert "教育訓練" not in out and "第1段重點" in out
    assert "供應商第2批" in out                  # 第 2 段沒有在紀要中消失 (保留原文開頭)


def test_dual_map_off_or_recording_uses_hailo_only(monkeypatch):
    job, calls, _ = _setup(monkeypatch, dual=False)
    assert calls["cpu"] == [] and calls["hailo"] == list(range(1, job.status.metrics["summary_chunks"] + 1))
    job, calls, _ = _setup(monkeypatch, recording=lambda: True)
    assert calls["cpu"] == [] and calls["hailo"] == list(range(1, job.status.metrics["summary_chunks"] + 1))


def test_stream_map_notes_cpu_cancels_request_when_recording_starts(monkeypatch):
    """CPU 預填沒有 token 的時候開始錄音，也要在 DUAL_MAP_POLL_S 內關掉請求。"""
    state = {"closed": False, "recording": False}

    async def slow_stream(prompt, **kwargs):
        try:
            await asyncio.sleep(5)
            yield "- 不該出現", False, _Backend(False)
        finally:
            state["closed"] = True

    monkeypatch.setattr(mm, "aiter_chat_stream", slow_stream)
    monkeypatch.setattr(mm, "DUAL_MAP_POLL_S", 0.02)

    async def run():
        async def start_recording():
            await asyncio.sleep(0.1)
            state["recording"] = True
        asyncio.ensure_future(start_recording())
        return await mm.stream_map_notes_cpu("IDX=1", should_stop=lambda: state["recording"])

    text, backend, stopped = asyncio.run(run())
    assert stopped and text == "" and backend is None
    assert state["closed"]


def test_cpu_takes_last_chunk_only_if_it_finishes_earlier_than_hailo():
    """2026-11-15 服務內 GS3 30 分：Hailo 做完第 3 段的同一秒 CPU 搶到最後一段，CPU 做 58 s、Hailo 閒著。"""
    assert not mm.cpu_should_take_last([], [], None)              # 預設 Hailo 36 s、CPU 60 s，Hailo 閒著 → 給 Hailo
    assert mm.cpu_should_take_last([], [], 0.0)                   # Hailo 才剛開始一段：36 + 36 > 60 → CPU 接
    assert not mm.cpu_should_take_last([40.0], [58.0], 35.0)      # Hailo 快做完手上那段：5 + 40 < 58 → 給 Hailo
    assert mm.cpu_should_take_last([40.0], [20.0], None)          # CPU 比較快就給 CPU
    assert not mm.cpu_should_take_last([40.0], [58.0], 90.0)      # Hailo 已經超時：剩 0 s 估，40 < 58 → 給 Hailo


def test_summary_estimate_matches_measured_durations():
    """進度條的紀要預估：5 分（約 1,055 字）單次整理實測 74–126 s，舊估計 25 s；逐段＋兩路同時 30 分 146 s、120 分 561 s。"""
    assert 80 <= mm.estimate_summary_seconds(1055, False) <= 110
    assert mm.estimate_summary_seconds(100, False) == 25.0
    assert 130 <= mm.estimate_summary_seconds(6000, True, dual=True) <= 180
    assert 500 <= mm.estimate_summary_seconds(25000, True, dual=True) <= 620
    # 只用 Hailo（預設）：11-14 實測 30 分約 6,050 字 185–196 s、120 分約 24,940 字 826–868 s、240 分 48,627 字 1,660 s
    assert 180 <= mm.estimate_summary_seconds(6050, True) <= 220
    assert 800 <= mm.estimate_summary_seconds(24940, True) <= 880
    assert 1600 <= mm.estimate_summary_seconds(48627, True) <= 1720


def test_summary_estimate_for_4b_and_model_load():
    """qwen3:4b＋輪流 NPU 模式 (12-01／02 .228 llm_duration)：舊式 3 分約 57 s 就到 96%、實際 170–210 s。"""
    est = mm.estimate_summary_seconds
    load = mm.LLM_LOAD_EST_S
    # 10 分約 2,140 字、3 段＋CPU 兩路：4B 常駐 88–108 s；輪流模式含載入 148–193 s
    assert 85 <= est(2140, True, dual=True, big_model=True) <= 110
    assert 145 <= est(2140, True, dual=True, big_model=True, load_s=load) <= 195
    # 單次整理：日文 742 字 (中文紀要) 140–144 s；法／西／馬來文 (英文紀要) 含載入 141–171 s
    assert 130 <= est(742, False, big_model=True, lang="zh") <= 160
    assert 140 <= est(1677, False, big_model=True, lang="en", load_s=load) <= 175
    # 中文 3 分 Whisper (含載入) 207 s、5 分 Medium (含載入) 202 s
    assert 195 <= est(630, False, big_model=True, lang="zh", load_s=load) <= 225
    # 阿拉伯文 1,264 字被當中文分 2 段＋CPU 兩路，含載入 146 s
    assert 125 <= est(1264, True, dual=True, big_model=True, load_s=load) <= 165
    # 1.7B 不變
    assert est(1055, False) == est(1055, False, big_model=False, lang="en")
    assert est(21388, True, lang="en") == est(21388, True)
    # 英文 4B 逐段 (只有 Hailo)：12-06 英文 30 分 21,388 字、7 段送 LLM，扣掉載入 370 s、含載入 440 s (原本估 979 s)
    assert 330 <= est(21388, True, big_model=True, lang="en") <= 420
    assert 400 <= est(21388, True, big_model=True, lang="en", load_s=load) <= 490
    assert est(500, True, big_model=True, lang="en") == 25.0
    # 英文 4B＋CPU 兩路 (PI5_SUMMARY_DUAL_LANGS 有 en 時)：12-06 dual_en_ab2 約 21,400 字 4 次 195–213 s；中文兩路式子會估 768 s
    assert 185 <= est(21400, True, dual=True, big_model=True, lang="en") <= 215
    assert est(21400, True, dual=True, big_model=True, lang="zh") > 700   # 中文兩路照舊
    # 中文 4B 逐段只有 Hailo 一路 (12-07 起兩路預設關)：.228 Whisper 30 分約 6,000 字含載入 739.6 s (2 段重寫)；原本估 327 s
    assert 560 <= est(6000, True, big_model=True, lang="zh") <= 600
    assert 620 <= est(6000, True, big_model=True, lang="zh", load_s=load) <= 680
    assert est(6000, True, big_model=True, lang="ja") == est(6000, True, big_model=True, lang="zh")   # 日文紀要照中文


def test_dual_map_off_premap_on_by_default():
    """2026-11-16 使用者決定兩路同時與錄音中預先整理預設開；2026-12-07 Andrew 決定兩路改預設關 (CPU 4 核全速、很燙)，
    PI5_SUMMARY_DUAL_MAP=1 開；預先整理照舊預設開。"""
    import os

    import pytest
    if "PI5_SUMMARY_DUAL_MAP" in os.environ or "PI5_SUMMARY_PREMAP" in os.environ:
        pytest.skip("環境變數已指定 PI5_SUMMARY_DUAL_MAP／PI5_SUMMARY_PREMAP")
    assert mm.SUMMARY_DUAL_MAP is False
    assert mm.SUMMARY_PREMAP is True


def test_english_meeting_uses_hailo_only(monkeypatch):
    """英文長會議不開 CPU 那一路（CPU 模型的英文重點會寫成子項目，見 meeting_minutes 註解）。"""
    monkeypatch.setattr(mm, "detect_language", lambda text: "en")
    job, calls, _ = _setup(monkeypatch)
    assert calls["cpu"] == [] and len(calls["hailo"]) == job.status.metrics["summary_chunks"]


def test_last_part_prompt_only_for_recap_chunk():
    # 11-16 podcast：沒有總結的最後一段照「事項與負責人」寫成「- 新興技術應用：-」→ 只有真的是結尾總結才用總結提示
    plain = mm.map_user_prompt("當我從例行工作釋放出時間，可以做更有價值的事。", 10, 10)
    assert "會議最後一段" not in plain and plain.endswith("請條列本段重點：")
    recap = mm.map_user_prompt("最後總結一下。訓練方面，決議是九月二日開課。", 7, 7)
    assert "會議最後一段" in recap and "事項與負責人" in recap
    en = mm.map_user_prompt("So that is it, thanks everyone.", 5, 5, lang="en")
    assert "the last part" not in en
    assert "the last part" in mm.map_user_prompt("To wrap up, John will send the report by Friday.", 5, 5, lang="en")


def test_premap_notes_reused_only_when_language_matches(monkeypatch):
    """錄音中預先整理的提示詞語言跟錄音後整份逐字稿不同就不沿用 (2026-11-18：德文會議前段重點被寫成中文)。"""
    zh = _transcript()
    prefix = zh[:1000]
    job, calls, out = _setup(monkeypatch, dual=False, transcript=zh, premap=(["- 預先整理的重點：王專員"], prefix, "zh"))
    assert job.status.metrics["summary_premap_used"] == 1 and 1 not in calls["hailo"] and "預先整理的重點" in out
    en = ("We reviewed the supplier schedule and the parts will arrive next week, so Wang will track the delivery dates. " * 60)
    job, calls, out = _setup(monkeypatch, dual=False, transcript=en, premap=(["- 中文重點：不該沿用"], en[:1000], "zh"))
    assert job.status.metrics["summary_premap_used"] == 0 and calls["hailo"][0] == 1 and "不該沿用" not in out


def test_summary_estimate_4b_dual_fits_30min():
    """12-05 .228：4B＋CPU 兩路 30 分 (6,047 字) 不載入 221–246 s、含載入 331.6–336.5 s (舊式 202／272 s)。"""
    est = mm.estimate_summary_seconds
    assert 215 <= est(6047, True, dual=True, big_model=True) <= 250
    assert 290 <= est(6047, True, dual=True, big_model=True, load_s=mm.LLM_LOAD_EST_S) <= 345


def test_cpu_keeps_working_after_one_bad_chunk(monkeypatch):
    """CPU 只有一段寫壞：那段交回 Hailo (排在 Hailo 下一個)，CPU 那一路繼續做別段 (12-05 .228 Whisper 60 分：
    CPU 第一段 42 字交回後整路收工，4B 一個人做 12 段，錄完 1127 s)。每段只採用一次、順序不亂。"""
    probe = _transcript()
    job, calls, out = _setup(monkeypatch, cpu_tiny={0}, cpu_delay=0.02, hailo_delay=0.03)   # 先量總段數
    total = job.status.metrics["summary_chunks"]
    job, calls, out = _setup(monkeypatch, cpu_tiny={total}, cpu_delay=0.02, hailo_delay=0.03, transcript=probe)
    assert calls["cpu"][0] == total and len(calls["cpu"]) >= 2       # 交回後還繼續拿別段
    assert calls["cpu"].count(total) == 1                             # 寫壞的那段 CPU 不再拿
    assert total in calls["hailo"]                                    # 由 Hailo 重做
    assert job.status.metrics["summary_cpu_chunks"] >= 1
    found = [int(n) for n in re.findall(r"第(\d+)段重點", out)]
    assert found == sorted(found) and len(found) == len(set(found)) and total in found


def test_dual_map_extra_shared_with_cpu_lane():
    """Hailo 多花的時間 (重寫、CPU 交回的段)：CPU 那一路還在做、也還有段可拿時兩路分攤，整體只晚 secs×c/(h+c)。"""
    f = mm.dual_map_extra
    assert f(50.0, [80.0], [100.0], False) == 50.0
    assert abs(f(90.0, [80.0], [100.0], True) - 50.0) < 1e-9
    prior = mm.SUMMARY_MAP_SEC_PER_CHUNK
    assert abs(f(prior, [], [], True) - prior * mm.DUAL_MAP_CPU_PRIOR_S / (prior + mm.DUAL_MAP_CPU_PRIOR_S)) < 1e-9
    # 12-05 .228 Whisper 60 分 (aecadcb)：預估 528.1 s；CPU 交回 1 段 (當時 Hailo 只做完含載入的第一段、CPU 一段 132.7 s)、
    # Hailo 第 11 段第一次寫 48 s 重寫；實際 586.2 s (原本的加法約 754 s)
    est = 528.1 + f(prior, [], [132.7], True) + f(48.0, [81.4], [132.7, 68.4], True)
    assert abs(est - 586.2) / 586.2 < 0.05


def test_model_load_not_counted_when_first_chunk_retries(monkeypatch):
    """輪流模式錄完第一段要先載入 4B：那段重寫時只加第一個字出來之後的時間 (預估本來就含載入)。"""
    added = []
    monkeypatch.setattr(mm.MeetingJobManager, "_add_est_extra", lambda self, secs: added.append(secs))
    _setup(monkeypatch, dual=False, load_delay=0.3, hailo_delay=0.02, retry_on={1})
    assert len(added) == 1 and 0 <= added[0] < 0.15


def test_cpu_handback_extra_uses_hailo_chunks_without_model_load(monkeypatch):
    """CPU 交回的段：剩餘時間照 Hailo 不含載入模型的每段秒數加 (12-05 Whisper 60 分：照含載入的第一段加了 177.8 s)。"""
    added = []
    monkeypatch.setattr(mm.MeetingJobManager, "_add_est_extra", lambda self, secs: added.append(secs))
    probe = _transcript()
    job, calls, out = _setup(monkeypatch, cpu_tiny={0}, transcript=probe)   # 先量總段數
    total = job.status.metrics["summary_chunks"]
    added.clear()
    job, calls, out = _setup(monkeypatch, cpu_tiny={total}, transcript=probe, load_delay=0.3, hailo_delay=0.05, cpu_delay=0.5)
    assert calls["cpu"][0] == total and total in calls["hailo"]
    assert len(added) == 1 and 0 < added[0] < 0.1          # 含載入的第一段約 0.35 s 不算進去


def test_cpu_lane_keeps_model_between_chunks(monkeypatch):
    """CPU 那一路每段請求帶 keep_alive (DUAL_MAP_CPU_KEEP_ALIVE)：下一段不必重開 llama-server (12-06 .228 每段約 5.3 s)。"""
    seen = {}

    async def fake_stream(prompt, **kwargs):
        seen.update(kwargs)
        yield "- 採購：供應商下週到貨，王專員追蹤", True, _Backend(False)

    monkeypatch.setattr(mm, "aiter_chat_stream", fake_stream)
    text, backend, stopped = asyncio.run(mm.stream_map_notes_cpu("IDX=1"))
    assert not stopped and text and seen["cpu_first"] is True
    assert seen["cpu_keep_alive"] == mm.DUAL_MAP_CPU_KEEP_ALIVE == int(os.environ.get("PI5_DUAL_MAP_CPU_KEEP_ALIVE", "20"))


def test_cpu_lane_quits_only_when_bad_chunks_dominate():
    q = mm.cpu_lane_should_quit
    assert not q(1, 0)                          # 寫壞 1 段：繼續
    assert not q(2, 0) and not q(2, 1)          # 12-07 .228 藍牙 30 分：先拿的 2 段剛好都照抄標籤 → 原本收工、4B 一個人做 6 段
    assert q(3, 0) and q(3, 1) and q(3, 3)      # 寫壞 3 段、不比寫好的少：收工 (podcast 每段照抄範例標籤)
    assert not q(2, 4) and not q(3, 4)          # 12-06 regenerate：寫好 4 段、寫壞 2 段原本就收工
    assert q(4, 4)


def test_cpu_keeps_going_after_two_bad_chunks_when_most_are_good(monkeypatch):
    """CPU 前面幾段寫好、之後寫壞 2 段：不收工，繼續拿別段 (每段只採用一次、順序不亂)。"""
    probe = _transcript() * 2                   # 約 14 段 (寫壞 2 段之後還有段可拿)
    job, calls, out = _setup(monkeypatch, transcript=probe)   # 先量總段數
    total = job.status.metrics["summary_chunks"]
    bad = {total - 3, total - 4}               # CPU 從後面拿：第 4、5 個拿到的段寫壞
    job, calls, out = _setup(monkeypatch, cpu_tiny=bad, cpu_delay=0.02, hailo_delay=0.08, transcript=probe)
    assert calls["cpu"][:3] == [total, total - 1, total - 2]
    assert len(calls["cpu"]) > 5                # 寫壞 2 段後還繼續
    assert all(b in calls["hailo"] for b in bad)
    found = [int(n) for n in re.findall(r"第(\d+)段重點", out)]
    assert found == sorted(found) and len(found) == len(set(found))


def test_inflight_eta():
    """每段都有人在做之後：照兩路手上那段算剩幾秒 (12-06 .228 Whisper 30 分：預估 303、實際 327 s，94%「剩 1 秒」約 30 s)。"""
    f = mm.inflight_eta
    assert abs(f(100.0, 39.0, False, [79.4], [], []) - 18.4) < 1e-9       # 最後一段 4B 剛做 61 s、平均 79.4 s
    prior = mm.SUMMARY_MAP_SEC_PER_CHUNK
    assert abs(f(100.0, 90.0, True, [], [], []) - (prior + mm.LLM_LOAD_EST_S - 10)) < 1e-9   # 還在載入 4B
    assert abs(f(100.0, None, False, [80.0], [80.0], [60.0]) - 40.0) < 1e-9   # 只剩 CPU 那段
    assert f(100.0, 0.0, False, [80.0], [10.0], [60.0]) == 0.0               # 都超過平均：0 (網頁顯示至少 1 秒)


def test_tail_eta_only_when_every_chunk_is_taken(monkeypatch):
    seen = {}
    job, calls, out = _setup(monkeypatch, dual=False, on_hailo=lambda idx, j: seen.setdefault(idx, j._map_tail_eta()))
    total = job.status.metrics["summary_chunks"]
    assert all(seen[i] is None for i in range(1, total))                    # 還有段沒人拿：照總預估
    assert seen[total] is not None and 0 <= seen[total] < 1                 # 最後一段：照 Hailo 平均每段秒數算
    assert job._map_tail_eta is None                                        # 做完清掉


def test_cpu_chunks_during_model_load_not_used_for_remaining_time(monkeypatch):
    """4B 載入期間開始的 CPU 段 (讀 5.6 GB HEF，慢一倍) 不算進 CPU 每段平均秒數 (網頁剩餘時間用)：
    12-06 .228 Whisper 30 分 CPU 121 s vs 之後 45–62 s，結尾剩餘時間多估 20 s。"""
    added = []
    monkeypatch.setattr(mm.MeetingJobManager, "_add_est_extra", lambda self, secs: added.append(secs))
    probe = _transcript()
    job, calls, out = _setup(monkeypatch, transcript=probe)   # 先量總段數
    total = job.status.metrics["summary_chunks"]
    added.clear()
    job, calls, out = _setup(monkeypatch, transcript=probe, load_delay=0.5, hailo_delay=0.3, cpu_tiny={total - 3},
                             cpu_delay=lambda idx: 0.6 if idx == total else 0.02)
    assert calls["cpu"][:4] == [total, total - 1, total - 2, total - 3]
    # 交回時 Hailo 還在做含載入的第一段 (h＝先驗 75 s)；CPU 平均只算載完之後的 0.02 s 段 → 約 0.02 (算進 0.6 s 那段會是約 0.21)
    assert len(added) == 1 and 0 < added[0] < 0.1


def test_tail_eta_uses_premap_chunk_seconds(monkeypatch):
    """錄完只剩 1 段 (SenseVoice 路徑錄音中預先整理過)：剩餘時間照預先整理那幾段 Hailo 秒數的中位數
    (12-06 .228 SV 30 分：預先整理 78.7–91.4 s＋1 段重寫 174.4 s，錄完那段 91.4 s；原本用先驗 75 s → 最後「剩 1 秒」約 20 s)。"""
    text = _transcript()
    cut = len(text) - 800
    while text[cut - 1] != "。":
        cut += 1
    seen = {}
    job, calls, out = _setup(monkeypatch, dual=False, transcript=text, premap=(["- 採購：王專員追蹤交期"], text[:cut], "zh"),
                             premap_secs=(90.5, 91.4, 174.4), on_hailo=lambda idx, j: seen.setdefault(idx, j._map_tail_eta()))
    assert job.status.metrics["summary_premap_used"] == 1 and len(calls["hailo"]) == 1
    assert 85 < seen[calls["hailo"][0]] < 91.4                  # 中位數 91.4 減掉這段已經做的時間 (原本先驗 75)
    assert abs(mm.inflight_eta(100.0, 100.0, False, [78.7, 90.5, 91.4, 174.4], [], []) - 90.95) < 1e-9   # 重寫那段不把平均拉高
