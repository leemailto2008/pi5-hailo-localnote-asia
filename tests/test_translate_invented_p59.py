"""P59：PC 用真實譯文跑 P58 audit (19,222 段標記 281 段) 的結果。
誤攔：中文譯文的「一」(下一個／一次…)、西文等原文、「上週三樓」「一提式」；
多編：「晚上」被翻成具體鐘點 (112 段)、週幾被翻成日期。例子是 PC 轉述的形狀，不是原句。"""
import pytest

import transcript_translate as tt


# ---------- 誤攔 1：中文譯文裡單獨的「一」不算數字 ----------
@pytest.mark.parametrize("src,tr", [
    ("Let's move on to the next topic.", "我們進入下一個議題。"),
    ("We meet once a week.", "我們每週開會一次。"),
    ("There is a problem with the line.", "產線有一個問題。"),
    ("We held a seminar for the team.", "我們為團隊辦了一場研討會。"),
    ("Some of the customers complained.", "有一些客戶抱怨。"),
    ("We will keep going with it.", "我們會一直做下去。"),
])
def test_zh_lone_yi_not_number(src, tr):
    assert tt._judgeable_source(src)                      # 原文判得出是英文：真的走到「一」的規則
    assert tt.invented_in_translation(src, tr, "zh") == []


def test_zh_real_numbers_still_flagged():
    assert tt.invented_in_translation("We need 30 seats.", "我們需要三十個座位，共五十人。", "zh") == ["50"]
    assert tt.invented_in_translation("This is the next topic.", "這是下一個議題，共一百人。", "zh") == ["100"]
    assert tt.invented_in_translation("This is the next topic.", "這是下一個議題，共11人。", "zh") == ["11"]
    assert tt.invented_in_translation("This is the next topic.", "這是第一個議題，共十一人。", "zh") == ["11"]


def test_short_or_unclear_latin_source_not_judged():
    assert not tt._judgeable_source("Next topic.") and not tt._judgeable_source("Hay cuatrocientos mil viviendas.")
    assert tt._judgeable_source("We need 30 seats.") and tt._judgeable_source("第三個議題")


# ---------- 誤攔 2：原文不是中文或英文時先不判 ----------
@pytest.mark.parametrize("src,tr,tgt", [
    ("Hay cuatrocientos mil viviendas.", "有400000戶住宅。", "zh"),
    ("Treinta personas vinieron.", "有30人來了。", "zh"),
    ("Diez millones de euros.", "1e+07歐元。", "zh"),
    ("Nous avons vingt clients.", "We have 20 customers.", "en"),
    ("今日は三人来ました。", "今天來了5個人。", "zh"),               # 日文原文
    ("سيرد جون على العميل", "John will reply on the 3rd.", "en"),
])
def test_other_source_languages_skipped(src, tr, tgt):
    assert tt.invented_in_translation(src, tr, tgt) == []


def test_zh_and_en_sources_still_judged():
    assert tt.invented_in_translation("3月21日的展覽。", "The exhibition on March 21, 2023.", "en") == ["2023"]
    assert tt.invented_in_translation("We need thirty seats.", "我們需要三十個座位，共五十人。", "zh") == ["50"]


# ---------- 誤攔 3：詞的邊界 ----------
@pytest.mark.parametrize("src,tr", [
    ("上週三樓出了事故。", "Last week there was an accident on the 3rd floor."),   # 「週三」不能吃掉「三樓」的三
    ("一提式的設計", "The 1st tier design"),                                     # ASR 亂碼裡單獨的「一」
])
def test_word_boundaries(src, tr):
    assert tt.invented_in_translation(src, tr, "en") == []


@pytest.mark.parametrize("src,tr,want", [
    ("二七日交貨。", "Deliver on the 7th.", ["7"]),            # ASR「二七日」= 27 日，譯文只留個位數：真的錯
    ("二五日開會。", "Meeting on the 5th.", ["5"]),
    ("行程4天。", "The trip is from February 1 to 4.", ["1"]),  # 時長被翻成日期
])
def test_real_errors_still_flagged(src, tr, want):
    assert tt.invented_in_translation(src, tr, "en") == want


# ---------- 「晚上」被翻成具體鐘點：改回 in the evening／tonight ----------
@pytest.mark.parametrize("src,tr,want", [
    ("6月12日晚上切換。", "The switch is on June 12th at 9 PM.", "The switch is on June 12th in the evening."),
    ("晚上切換。", "Switch at 9:30 p.m.", "Switch in the evening."),
    ("晚上切換。", "Switch at 21:00.", "Switch in the evening."),
    ("傍晚出貨。", "Ship at 6 PM.", "Ship in the evening."),
    ("今晚上線。", "Go live tonight at 21:00.", "Go live tonight."),
    ("今晚上線。", "Go live at 9 PM tonight.", "Go live tonight."),
    ("今晚上線。", "Go live at 9 PM.", "Go live tonight."),
    ("晚上開會。", "Meet around 8 PM.", "Meet in the evening."),
    ("晚上前回覆。", "Reply by 9 PM.", "Reply by the evening."),
    ("6月12日晚上切換。", "Switch on June 12th, 22:00.", "Switch on June 12th, in the evening."),
    ("晚上切換。", "Switch in the evening at 9 PM.", "Switch in the evening."),
])
def test_evening_clock_removed(src, tr, want):
    assert tt.drop_invented_time(src, tr, "en") == want


@pytest.mark.parametrize("src,tr", [
    ("晚上9點切換。", "Switch at 9 PM."),                     # 原文有鐘點
    ("晚上九點半切換。", "Switch at 9:30 PM."),
    ("晚上20:00切換。", "Switch at 20:00."),
    ("下午開會。", "Meet at 3 PM."),                           # 沒有晚上：不歸這條管
    ("晚上檢查，抓兩小時。", "Check in the evening, booked for 2:00 hours."),   # 時長
    ("晚上檢查。", "Check in the evening; it takes 2 hours."),
    ("晚上切換，停機3小時。", "Switch in the evening, 3 hours of downtime."),
])
def test_evening_rule_leaves_real_times(src, tr):
    assert tt.drop_invented_time(src, tr, "en") == tr


def test_evening_with_other_daypart_only_evening_clocks():
    """原文還有早上／下午：只改晚上範圍的鐘點 (5–11 PM、17:00–23:59)，其他鐘點不知道對應哪個，不動。"""
    src = "早上和晚上各巡檢一次。"
    assert tt.drop_invented_time(src, "Inspect at 8 AM and at 9 PM.", "en") == "Inspect at 8 AM and in the evening."
    assert tt.drop_invented_time(src, "Inspect at 8:00 and at 21:30.", "en") == "Inspect at 8:00 and in the evening."


@pytest.mark.parametrize("tr,want", [
    ("We meet around 8 PM in the evening.", "We meet in the evening."),
    ("Inspect at 8 AM and at 9 PM.", "Inspect in the evening."),
    ("Done by 9 PM in the evening.", "Done by the evening."),
])
def test_evening_no_repeated_phrase(tr, want):
    assert tt.drop_invented_time("晚上處理。", tr, "en") == want


def test_evening_multiple_clocks_all_replaced_when_only_evening():
    tr = "The formal switch is scheduled for 12:13 PM on December 13th at 12:13 PM, 3 hours."
    assert tt.drop_invented_time("正式切換定在12月13日晚上，預計停機3小時。", tr, "en") == \
        "The formal switch is scheduled for the evening on December 13th in the evening, 3 hours."


# ---------- 週幾被翻成日期 ----------
@pytest.mark.parametrize("src,tr,want", [
    ("週五回報。", "Report the week of the 5th.", "Report Friday."),
    ("週日前完成。", "Finish before the 1st.", "Finish before Sunday."),
    ("星期三開會。", "Meet on the 3rd.", "Meet on Wednesday."),
    ("禮拜二出貨。", "Ship on the 2nd.", "Ship on Tuesday."),
])
def test_weekday_turned_into_date(src, tr, want):
    assert tt.fix_weekday_as_date(src, tr, "en") == want


@pytest.mark.parametrize("src,tr", [
    ("週五前，也就是5日，回報。", "Report by Friday, the 5th."),     # 原文有日期
    ("週五回報。", "Report on Friday."),
    ("週五回報，5號出貨。", "Report Friday, ship on the 5th."),
    ("週五回報。", "Report on the 6th."),                             # 數字對不上：不是這個模式
    ("第三個議題。", "The 3rd topic."),                                # 沒有週幾
    ("週五回報。", "Report on Friday, the 5th."),                      # 已經有星期名稱
])
def test_weekday_rule_leaves_others(src, tr):
    assert tt.fix_weekday_as_date(src, tr, "en") == tr


def test_postfix_applies_new_rules():
    assert tt.postfix("6月12日晚上切換。", "The switch is on June 12th at 9 PM.", "en") == "The switch is on June 12th in the evening."
    assert tt.postfix("週五回報。", "Report the week of the 5th.", "en") == "Report Friday."


def test_postfix_stable_when_wrong_place_repeated():
    """P59 慢速 fuzz (P59 之前就有)：地名重複時 fix_wrong_place 不換，收重複後下一次 postfix 才換成 Hsinchu。"""
    once = tt.postfix("新竹", "Team Lead蔡 Taichung Taichung Taichung", "en")
    assert tt.postfix("新竹", once, "en") == once


@pytest.mark.parametrize("clk,want", [
    ("5 PM", True), ("4 PM", False), ("11 PM", True), ("12 PM", False), ("9 p.m.", True), ("9 AM", False), ("11 a.m.", False),
    ("17:00", True), ("16:59", False), ("23:30", True), ("0:30", False), ("12:00", False), ("21:00", True),
])
def test_is_evening_clock_bounds(clk, want):
    assert tt._is_evening_clock(clk) is want


def test_other_daypart_keeps_non_evening_clock_bounds():
    src = "下午和晚上各一次。"
    assert tt.drop_invented_time(src, "At 4 PM and at 5 PM.", "en") == "At 4 PM and in the evening."
    assert tt.drop_invented_time(src, "At 16:00 and at 17:00.", "en") == "At 16:00 and in the evening."


def test_pm_period_kept_only_at_sentence_end():
    assert tt.drop_invented_time("晚上切換。", "Switch at 9 p.m. Then rest.", "en") == "Switch in the evening. Then rest."
    assert tt.drop_invented_time("晚上切換。", "Switch at 9 p.m. tomorrow.", "en") == "Switch in the evening tomorrow."
    assert tt.drop_invented_time("晚上切換。", "Switch at 9 p.m.\nNext.", "en") == "Switch in the evening.\nNext."


@pytest.mark.parametrize("src,want", [
    ("مرحبا بكم", False), ("今日は会議です", False), ("Café con leche para todos", False),
    ("We will meet the team at the office", True), ("第三個議題", True),
    ("The plan de la semana is the one we want", True),       # 外文功能詞 1／9：英文功能詞夠多，照判
    ("de la el los the plan", False),                          # 外文功能詞太多
    ("Reunión del equipo", False), ("Team meeting", False),     # 短句看不出來
])
def test_judgeable_source_cases(src, want):
    assert tt._judgeable_source(src) is want


def test_weekday_rule_only_en_and_once():
    assert tt.fix_weekday_as_date("週五回報。", "Report the week of the 5th.", "zh") == "Report the week of the 5th."
    assert tt.fix_weekday_as_date("週五回報。", "Report the 5th, not the 5th.", "en") == "Report Friday, not the 5th."
    assert tt.fix_weekday_as_date("", "Report the 5th.", "en") == "Report the 5th."
    assert tt.fix_weekday_as_date("週五回報。", "", "en") == ""


def test_audit_repostfix_applies_new_rules():
    import os
    import sys
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
    import translate_invented_audit as au
    d = {"segments": [{"src": "6月12日晚上切換。", "out": "The switch is on June 12th at 9 PM.", "target": "en"},
                      {"src": "週五回報。", "out": "Report the week of the 5th.", "target": "en"},
                      {"src": "We meet once a week.", "out": "我們每週開會一次。", "target": "zh"},
                      {"src": "3月21日交貨。", "out": "Deliver on March 21, 2,000 units.", "target": "en"}]}
    n, hits = au.audit_dump(d)
    assert n == 4 and [h["seg"] for h in hits] == [0, 1, 3]
    n, hits = au.audit_dump(d, repostfix=True)
    assert [h["seg"] for h in hits] == [3] and hits[0]["out"] == "Deliver on March 21, 2,000 units."
