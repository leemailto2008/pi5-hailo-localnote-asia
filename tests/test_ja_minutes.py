"""日文會議的紀要語言開關 (PI5_SUMMARY_JA_MINUTES：""／zh／ja，12-07) 與照抄的「議題名稱：」標籤。"""
import meeting_minutes as mm
from summary_utils import is_japanese_text, localize_minutes, strip_topic_name_labels, to_internal_sections

JA = ("それでは今日の週次ミーティングを始めます。今日はいくつか議題があります。最初の議題は研修です。9月2日にプレゼンテーションスキルの"
      "研修があり、定員は30名です。これまでに22名が申し込んだので、残りは8名です。木曜日までにメアリーさんに名前を送ってください。")
ZH = "好，我們開始今天的週會。第一個議題是教育訓練，九月二日有一場簡報技巧課程，名額三十人，請各部門在週四前把名單交給吳副理。"


def test_is_japanese_text():
    assert is_japanese_text(JA)
    assert not is_japanese_text(ZH)
    assert not is_japanese_text(ZH + "ありがとう")        # 中文會議裡一句日文不算
    assert not is_japanese_text("")


def test_minutes_language_switch(monkeypatch):
    for val, want_ja in (("", "zh"), ("zh", "zh"), ("ja", "ja")):
        monkeypatch.setattr(mm, "SUMMARY_JA_MINUTES", val)
        assert mm.minutes_language(JA) == want_ja
        assert mm.minutes_language(ZH) == "zh"            # 中文會議不受影響
    monkeypatch.setattr(mm, "SUMMARY_JA_MINUTES", "ja")
    assert mm.minutes_language("We will start the weekly meeting now and discuss the budget for next year in detail.") == "en"


def test_ja_to_zh_note_only_for_japanese_with_zh_option(monkeypatch):
    monkeypatch.setattr(mm, "SUMMARY_JA_MINUTES", "zh")
    assert mm.ja_to_zh_note(JA) == mm.JA_TO_ZH_NOTE and mm.ja_to_zh_note(ZH) == ""
    assert mm.JA_TO_ZH_NOTE in mm.map_user_prompt(JA, 1, 2, "zh")
    monkeypatch.setattr(mm, "SUMMARY_JA_MINUTES", "")
    assert mm.ja_to_zh_note(JA) == "" and mm.JA_TO_ZH_NOTE not in mm.map_user_prompt(JA, 1, 2, "zh")


def test_japanese_prompts_and_limits():
    assert mm.LANG_LIMITS["ja"]["map_sys"] == mm.MAP_SYSTEM_MSG_JA and mm.LANG_LIMITS["ja"]["minutes_sys"] == mm.MINUTES_SYSTEM_MSG_JA
    assert mm.LANG_LIMITS["ja"]["chunk"] == mm.LANG_LIMITS["zh"]["chunk"]
    assert mm.map_user_prompt(JA, 2, 3, "ja").startswith("会議の文字起こし（第 2/3 部）")
    assert "議題名" not in mm.MAP_SYSTEM_MSG_JA               # 不給佔位字，免得照抄


def test_japanese_headings_round_trip():
    raw = "## 要約\n- 研修：9月2日、定員30名\n\n## ToDo\n| 項目 | 担当者 | 期限 |\n|---|---|---|\n| 名簿提出 | メアリー | 木曜日 |\n\n## 決定事項\n- なし"
    internal = to_internal_sections(raw)
    assert "## 摘要" in internal and "## 待辦" in internal and "## 決議" in internal
    assert "| 事項 | 負責人 | 時間 |" in internal and "- 無" in internal
    shown = localize_minutes(internal, "ja")
    assert "## 要約" in shown and "## ToDo" in shown and "## 決定事項" in shown and "| 項目 | 担当者 | 期限 |" in shown
    assert shown.rstrip().endswith("- なし")
    assert localize_minutes(internal, "zh") == internal      # 中文紀要原樣


def test_strip_topic_name_labels():
    md = "## 摘要\n- 議題名：研修參與人數 - 議題名：安全再教育期限 - 議題名：電源裝置更新版本\n- 議題名稱：招募\n- 預算：八十萬元"
    out = strip_topic_name_labels(md, "今天討論研修、安全、電源與招募")
    assert "議題名" not in out
    assert out.splitlines()[1:] == ["- 研修參與人數", "- 安全再教育期限", "- 電源裝置更新版本", "- 招募", "- 預算：八十萬元"]
    assert strip_topic_name_labels(md, "這次的議題名稱是招募") == md   # 逐字稿真的講了就不動
    assert strip_topic_name_labels("- 預算：八十萬元", "預算") == "- 預算：八十萬元"


def test_post_process_minutes_strips_topic_name_label():
    md = "## 摘要\n- 議題名稱：招募業務部三個職缺\n\n## 待辦\n| 事項 | 負責人 | 時間 |\n|---|---|---|\n| 無 | - | - |\n\n## 決議\n- 無"
    out = mm.post_process_minutes(md, "業務部有三個職缺要招募")
    assert "議題名稱" not in out and "- 招募業務部三個職缺" in out


def test_zh_option_uses_single_pass_for_japanese(monkeypatch):
    import asyncio
    long_ja = JA * 6   # 約 770 字：超過切兩半的門檻 (SUMMARY_SHORT_SPLIT_MIN 500)，沒超過單次上限
    monkeypatch.setattr(mm, "_hailo_summary_model", lambda: "qwen3:4b")
    monkeypatch.setattr(mm, "_dual_map_available", lambda: True)
    monkeypatch.setattr(mm, "_recording_active", lambda: False)
    monkeypatch.setattr(mm, "SUMMARY_DUAL_MAP", True)
    job = mm.MeetingJobManager.__new__(mm.MeetingJobManager)
    monkeypatch.setattr(mm, "SUMMARY_JA_MINUTES", "zh")
    assert asyncio.run(job._summary_plan(long_ja)) == (False, 0)
    monkeypatch.setattr(mm, "SUMMARY_JA_MINUTES", "")
    assert asyncio.run(job._summary_plan(long_ja))[0] is True   # 照舊：日文也切兩半
