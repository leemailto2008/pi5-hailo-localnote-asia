"""逐段重點只列「- 議題名稱：X」時重寫一次 (12-05 .228 30 分 SenseVoice：4B 重跑同一段 3 次有 1–2 次這樣，
compact_notes 後只剩 10–33 字；樣本是 short_notes_replay 的真實輸出)。"""
import asyncio
import sys
import types

sys.modules.setdefault("config", types.SimpleNamespace(WHISPER_MODEL_SIZE="small", WHISPER_DEVICE="cpu", WHISPER_COMPUTE_TYPE="int8",
                                                       DEFAULT_TTS_VOICE="zh-TW-HsiaoChenNeural", DATA_DIR="/tmp"))
import meeting_minutes as mm  # noqa: E402

LABEL_ONLY = ("- 議題名稱：行銷活動  \n- 議題名稱：行銷活動  \n- 議題名稱：預算  \n- 議題名稱：招募  \n- 議題名稱：供應商  \n"
              "- 議題名稱：倉儲管理系統上線  \n- 議題名稱：品質異常  \n- 議題名稱：出差安排")
LABEL_ONLY_INDENTED = ("- 議題名稱：溫控模組韌體更新  \n  - 議題名稱：預算  \n  - 議題名稱：招募評保部  \n  - 議題名稱：供應商華新機電交期  \n"
                       "  - 譭題名稱：倉儲管理系統上線  \n  - 議題名稱：品質異常  \n  - 議題名稱：出差安排")
GOOD = ("- 教育訓練：7月22日自然課程名額30人，剩5名額，請各部門週一前交名單給劉課長。\n"
        "- 客戶訂單：高雄東元工業3月8日前要300臺智慧電錶樣品，客戶願降價8%，建議先簽50臺試單。")
MIXED = ("- 議題名稱：溫控模組韌體更新  \n- 負責人：許經理  \n- 期限：8月7日上線  \n- 測試：至少5輪迴歸測試，50臺設備試跑3天\n\n"
         "- 議題名稱：預算  \n- 金額：350萬元  \n- 人力：增加三位工程師")


def test_label_only_detection_on_real_outputs():
    assert mm.label_only_notes(LABEL_ONLY)
    assert mm.label_only_notes(LABEL_ONLY_INDENTED)          # 縮排、一行錯字「譭題名稱」也算
    assert not mm.label_only_notes(GOOD)
    assert not mm.label_only_notes(MIXED)                    # 有內容的行佔多數 (compact_notes 後 74 字) → 不重寫
    assert not mm.label_only_notes("- 議題名稱：預算")        # 只有一行不判斷
    assert not mm.label_only_notes("")


def _calls(monkeypatch, outputs):
    seen = []

    async def fake_once(prompt, keep_alive=None, hailo_only=False, lang="zh", on_first_token=None):
        seen.append((prompt, on_first_token))
        return outputs[len(seen) - 1], "backend"
    monkeypatch.setattr(mm, "_stream_map_notes_once", fake_once)
    return seen


def test_retry_once_with_content_note(monkeypatch):
    seen = _calls(monkeypatch, [LABEL_ONLY, GOOD])
    first_token = object()
    text, _ = asyncio.run(mm.stream_map_notes("P", lang="zh", on_first_token=first_token))
    assert text == GOOD and len(seen) == 2
    assert seen[0] == ("P", first_token)
    assert seen[1][0].endswith(mm.MAP_LABEL_ONLY_RETRY_NOTE) and seen[1][1] is None   # 第一個字的回呼只給第一次


def test_retry_keeps_first_when_retry_also_label_only_or_empty(monkeypatch):
    seen = _calls(monkeypatch, [LABEL_ONLY, LABEL_ONLY_INDENTED])
    assert asyncio.run(mm.stream_map_notes("P", lang="zh"))[0] == LABEL_ONLY and len(seen) == 2
    seen = _calls(monkeypatch, [LABEL_ONLY, ""])
    assert asyncio.run(mm.stream_map_notes("P", lang="zh"))[0] == LABEL_ONLY


def test_no_retry_for_good_notes_or_english(monkeypatch):
    seen = _calls(monkeypatch, [GOOD])
    assert asyncio.run(mm.stream_map_notes("P", lang="zh"))[0] == GOOD and len(seen) == 1
    seen = _calls(monkeypatch, [LABEL_ONLY])
    asyncio.run(mm.stream_map_notes("P", lang="en"))
    assert len(seen) == 1


SOURCE = "第五個議題是客戶訂單。" + "臺中的聯華精密希望在3月17日前拿到500臺車用鏡頭樣品，他們對單價有意見，希望降價10%。" * 12


def test_retry_when_too_little_is_kept(monkeypatch):
    """不是「- 議題名稱：」的寫壞形式 (12-05 B2 預先整理第 2 段 998 → 33 字)：給了這段逐字稿就看 compact_notes 後剩多少。"""
    tiny = "- 溫控模組\n- 供應商"
    seen = _calls(monkeypatch, [tiny, GOOD])
    assert asyncio.run(mm.stream_map_notes("P", lang="zh", source=SOURCE))[0] == GOOD and len(seen) == 2
    seen = _calls(monkeypatch, [tiny, "- 預算"])                            # 重寫的留下更少：用第一次的
    assert asyncio.run(mm.stream_map_notes("P", lang="zh", source=SOURCE))[0] == tiny
    seen = _calls(monkeypatch, [tiny])                                     # 這段本來就短 (< 500 字)：不重寫
    asyncio.run(mm.stream_map_notes("P", lang="zh", source=SOURCE[:200]))
    assert len(seen) == 1
    seen = _calls(monkeypatch, [GOOD])                                     # 寫得好：不重寫
    asyncio.run(mm.stream_map_notes("P", lang="zh", source=SOURCE))
    assert len(seen) == 1


def test_on_retry_called_only_when_rewriting(monkeypatch):
    """要重寫時通知呼叫端 (紀要進度條把剩餘時間加上重寫的時間)；沒重寫不通知。"""
    hits = []
    _calls(monkeypatch, [LABEL_ONLY, GOOD])
    asyncio.run(mm.stream_map_notes("P", lang="zh", on_retry=lambda: hits.append(1)))
    assert hits == [1]
    _calls(monkeypatch, [GOOD])
    asyncio.run(mm.stream_map_notes("P", lang="zh", on_retry=lambda: hits.append(2)))
    assert hits == [1]
