"""P60：PC 用真實資料重跑 P59 audit --postfix，鐘點類剩 4 段——鐘點前面沒有 at／around／by (「10 PM on January 10th」)，
P59 的寫法都要求前置詞或逗號。數字剛好和日期相同不是原因 (原文只有「晚上」沒有鐘點，就該改)。
另：英翻中譯文本身寫成「下1個議題」→「下一個議題」(窄範圍)。"""
import pytest

import transcript_translate as tt


@pytest.mark.parametrize("src,tr,want", [
    # PC 給的 4 段形狀
    ("1月10日晚上切換。", "10 PM on January 10th, we switch.", "In the evening on January 10th, we switch."),
    ("11月4日晚上盤點。", "Inventory 4 PM on November 4th.", "Inventory in the evening on November 4th."),
    ("8月7日晚上切換。", "The switch is 8 PM on August 7.", "The switch is in the evening on August 7."),
    ("6月15日晚上停機。", "15:00 on June 15th, downtime.", "In the evening on June 15th, downtime."),
    # 變形
    ("6月15日晚上停機。", "Downtime is 21:30 on June 15th.", "Downtime is in the evening on June 15th."),
    ("今晚上線。", "Go live 9 PM.", "Go live tonight."),
    ("晚上切換。", "Switch. 10 p.m. is the plan.", "Switch. In the evening is the plan."),
])
def test_bare_evening_clock_replaced(src, tr, want):
    assert tt.drop_invented_time(src, tr, "en") == want
    assert tt.invented_in_translation(src, tt.postfix(src, tr, "en"), "en") == []


@pytest.mark.parametrize("src,tr", [
    ("1月10日晚上8點切換。", "8 PM on January 10th, we switch."),       # 原文有鐘點
    ("1月10日晚上八點切換。", "8 PM on January 10th."),
    ("6月15日晚上20:00停機。", "20:00 on June 15th."),
    ("1月10日下午切換。", "3 PM on January 10th."),                      # 沒有晚上
    ("晚上檢查，抓兩小時。", "Check in the evening, 2:00 hours."),       # 時長
    ("晚上檢查。", "Check in the evening, version 2.10 released."),      # 版本號不是鐘點
    ("晚上出貨。", "Ship 1,500 units in the evening."),
])
def test_bare_rule_leaves_others(src, tr):
    assert tt.drop_invented_time(src, tr, "en") == tr


def test_other_daypart_bare_only_evening_range():
    assert tt.drop_invented_time("早上和晚上各一次。", "8 AM and 9 PM checks.", "en") == "8 AM and in the evening checks."


# ---------- 英翻中「下1個」----------
@pytest.mark.parametrize("tr,want", [
    ("我們進入下1個議題。", "我們進入下一個議題。"),
    ("下1次會議再討論。", "下一次會議再討論。"),
    ("下1步是測試。", "下一步是測試。"),
    ("下1場會議在週五。", "下一場會議在週五。"),
])
def test_next_one_restored(tr, want):
    assert tt.postfix("Let's move on to the next topic.", tr, "zh") == want


@pytest.mark.parametrize("tr", [
    "請下1樓到大廳。",          # 真的是 1 樓
    "下12個議題。",             # 多位數
    "剩下1個名額。",            # 「剩下」+「1個」：原文有 one
    "下1個議題",                # 翻英文時不動 (target en 見下)
])
def test_next_one_narrow(tr):
    src = "There is one seat left." if "剩" in tr else "Go down to the 1st floor." if "樓" in tr else "Next 12 topics."
    if tr == "下1個議題":
        assert tt.postfix("下一個議題", tr, "en") == tr
    else:
        assert tt.postfix(src, tr, "zh") == tr


def test_bare_clocks_at_sentence_start_collapse():
    assert tt.drop_invented_time("晚上巡檢。", "8 AM and 9 PM checks.", "en") == "In the evening checks."


def test_fix_numerals_one_restored_in_postfix():
    """「下1個」的另一個來源：英文原文有 1 (July 1st) 時，翻中文的數字修正把譯文的「下一個」換成「下1個」(P60 重放)。"""
    src = "Please send the budget sheet to finance by July 1st."
    assert tt.postfix(src, "我們進入下一個議題。", "zh") == "我們進入下一個議題。"


def test_capitalization_only_when_original_was_sentence_start():
    assert tt.drop_invented_time("晚上切換。", "at 9 PM.", "en") == "in the evening."
    assert tt.drop_invented_time("晚上切換。", "At 9 PM we switch.", "en") == "In the evening we switch."
