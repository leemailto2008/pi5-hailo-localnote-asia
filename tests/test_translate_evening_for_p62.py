"""P62：PC 驗證 P60 後還剩 4 段——鐘點前面是 for (「scheduled for 10 PM on January 10th」)。
P60 為了 P19 的「for 9:00 Amsterdam」(可能是時長) 讓 for 後面沒有 AM／PM 的鐘點不動，原本的 for 規則又要「HH:MM AM／PM」，
所以「for 10 PM」(沒有分) 和「for 15:00」(24 小時制) 兩邊都沒涵蓋。原文是「…日晚上，預計停機N小時」：小時是時長。"""
import pytest

import transcript_translate as tt

SRC = "正式切換定在{}晚上，預計停機{}小時。"


@pytest.mark.parametrize("date,hours,tr,want", [
    # PC 給的 4 句 (句型照真實的；後半句補時長)
    ("1月10日", 6, "The formal switch is scheduled for 10 PM on January 10th, with an expected downtime of 6 hours.",
     "The formal switch is scheduled for the evening on January 10th, with an expected downtime of 6 hours."),
    ("11月4日", 3, "The formal switch is scheduled for 4 PM on November 4th, with 3 hours of downtime.",
     "The formal switch is scheduled for the evening on November 4th, with 3 hours of downtime."),
    ("8月7日", 2, "The formal switch is scheduled for 8 PM on August 7, and downtime is expected to be 2 hours.",
     "The formal switch is scheduled for the evening on August 7, and downtime is expected to be 2 hours."),
    ("6月15日", 4, "The formal switch is scheduled for 15:00 on June 15th, with a downtime of 4 hours.",
     "The formal switch is scheduled for the evening on June 15th, with a downtime of 4 hours."),
    # 變形
    ("6月15日", 4, "The switch is set for 9:30 PM on June 15th; 4 hours of downtime.",
     "The switch is set for the evening on June 15th; 4 hours of downtime."),
    ("6月15日", 4, "Downtime runs from 9 PM to 1 AM on June 15th, about 4 hours.",
     "Downtime runs in the evening on June 15th, about 4 hours."),
    ("6月15日", 4, "Systems are down until 11 PM on June 15th (4 hours).",
     "Systems are down until the evening on June 15th (4 hours)."),
    ("6月15日", 4, "Systems are down till 23:00 on June 15th (4 hours).",
     "Systems are down until the evening on June 15th (4 hours)."),
    ("6月15日", 4, "Switch starting at 21:00 on June 15th, 4 hours.", "Switch starting in the evening on June 15th, 4 hours."),
    ("6月15日", 4, "Finish before 10 PM on June 15th; 4 hours of work.", "Finish before the evening on June 15th; 4 hours of work."),
])
def test_for_and_other_prepositions(date, hours, tr, want):
    src = SRC.format(date, hours)
    assert tt.drop_invented_time(src, tr, "en") == want
    assert tt.invented_in_translation(src, tt.postfix(src, tr, "en"), "en") == []


@pytest.mark.parametrize("src,tr", [
    ("預計停機6小時。", "Downtime is expected to last for 6 hours."),                          # 沒有晚上
    ("晚上停機，預計6小時。", "Downtime in the evening for 6 hours."),                         # 小時是時長
    ("晚上停機，預計6小時。", "Downtime in the evening for 6:00 hours."),
    ("晚上停機，預計兩小時。", "Downtime in the evening, for two hours."),
    ("晚上停機，大約90分鐘。", "Downtime in the evening for 90 minutes."),
    ("1月10日晚上10點切換。", "Switch scheduled for 10 PM on January 10th."),                  # 原文有鐘點
    ("1月10日晚上20:00切換。", "Switch scheduled for 20:00 on January 10th."),
    ("晚上切換。", "We switch for 9:00 Amsterdam."),                                          # P19：for 後面沒有 AM／PM、不像鐘點
    ("晚上切換。", "Plan for 2:30 of downtime."),
    ("晚上切換。", "Plan from 2 to 3 teams."),                                                # 不是鐘點
])
def test_not_changed(src, tr):
    assert tt.drop_invented_time(src, tr, "en") == tr


def test_tonight_variant():
    assert tt.drop_invented_time("今晚切換，預計停機2小時。", "Switch scheduled for 10 PM, 2 hours.", "en") == \
        "Switch scheduled for tonight, 2 hours."


def test_audit_clock_contexts(tmp_path, capsys):
    import json
    import os
    import sys
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
    import translate_invented_audit as au
    d = {"segments": [
        {"src": "正式切換定在1月10日晚上，預計停機6小時。", "target": "en",
         "out": "The formal switch is scheduled for 10 PM on January 10th, with 6 hours of downtime."},
        {"src": "晚上切換。", "target": "en", "out": "10 PM on January 10th."},
        {"src": "晚上9點切換。", "target": "en", "out": "Switch at 9 PM."},            # 原文有鐘點：不列
        {"src": "下午切換。", "target": "en", "out": "Switch at 3 PM."}]}             # 沒有晚上：不列
    ctx = au.clock_contexts(d)
    assert [(c[0], c[2]) for c in ctx] == [("for", "10 PM"), ("", "10 PM")]
    assert au.clock_contexts(d, repostfix=True) == []
    p = tmp_path / "m.live_tr.json"
    p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    assert au.main([str(tmp_path), "--clock-contexts"]) == 0
    out = capsys.readouterr().out
    assert "鐘點：2 個" in out and "for" in out and "(句首)" in out
