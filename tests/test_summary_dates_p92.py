"""P92：摘要／決議條目裡逐字稿沒講過的數字日期 (ar_short 中文紀要的「31/02/2023」「04/02/2023」) 只拿掉那個日期片語。
12-04 起預設開 (PI5_SUMMARY_DROP_UNSPOKEN_DATES=0 關)；關閉時原樣回傳。
品質事件 6：每個規則都配 3 個以上「不該動的真話」——講過只是寫法不同、相對日期、版本號、分數、比例、時間、年份、範圍。"""
import pytest

import summary_utils as su

ENV = "PI5_SUMMARY_DROP_UNSPOKEN_DATES"

TR_AR = ("الموضوع الأول هو التدريب. هناك دورة في مهارات العرض يوم 2 سبتمبر، وعدد المقاعد 30 مقعدًا. "
         "يجب على الجميع إنهاء دورة تجديد السلامة قبل 15 أغسطس. من المقرر إصدار النسخة المصححة في 15 مارس. "
         "تريد شركة لوتس تك 200 وحدة عينة من مزوّد الطاقة قبل 28 فبراير.")
TR_ES = ("Hay un curso el 2 de septiembre, con 30 plazas. Todos deben terminar el curso antes del 15 de agosto. "
         "La versión corregida está prevista para el 15 de marzo. Lotus Tech quiere 200 unidades antes del 28 de febrero. "
         "John responderá al cliente antes del miércoles.")
TR_EN = ("There is a presentation skills course on September 2nd with 30 seats. Everyone must finish the safety refresher "
         "by August 15th. The fixed version is planned for March 15th. Lotus Tech wants 200 sample units by February 28th.")
TR_ZH = "訓練課程在九月二日，名額三十人。全員在八月十五日前完成複訓。修正版預計三月十五日上線。客戶希望二月二十八日前拿到樣品。"
TR_JA = "9月2日にプレゼンテーションスキルの研修があり、定員は30名です。修正版は3月15日にリリースする予定です。"


def _md(summary, decisions=("無",)):
    return ("## 摘要\n" + "\n".join("- " + b for b in summary) + "\n\n## 待辦\n| 事項 | 負責人 | 時間 |\n|---|---|---|\n"
            "| 交名單 | Mary | 2/31 |\n\n## 決議\n" + "\n".join("- " + d for d in decisions))


def _bul(md, sec="摘要"):
    part = md.split(f"## {sec}")[1].split("\n## ")[0]
    return [l[2:] for l in part.splitlines() if l.startswith("- ")]


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv(ENV, "1")


def run(bullets, tr, decisions=("無",)):
    out = su.drop_unspoken_dates(_md(bullets, decisions), tr)
    assert su.drop_unspoken_dates(out, tr) == out            # 做兩次結果相同
    return out


# ---------- 開關 ----------
def test_default_on(monkeypatch):
    """12-04 PC 實錄後改預設開；沒拿掉任何日期時原樣回傳 (空紀要的結尾換行不動)。"""
    monkeypatch.delenv(ENV, raising=False)
    md = _md(["訓練課程於 31/02/2023 舉行"])
    assert "31/02/2023" not in su.drop_unspoken_dates(md, TR_AR)
    empty = "# 會議紀要\n\n"
    assert su.drop_unspoken_dates(empty, TR_AR) == empty


@pytest.mark.parametrize("v", ["0", "false", "off", "no"])
def test_off_values(monkeypatch, v):
    monkeypatch.setenv(ENV, v)
    md = _md(["訓練課程於 31/02/2023 舉行"])
    assert su.drop_unspoken_dates(md, TR_AR) is md


# ---------- 要拿掉的 (ar_short 原例與同型) ----------
@pytest.mark.parametrize("bullet,want", [
    ("訓練課程於 31/02/2023 舉行，名額 30 人", "訓練課程舉行，名額 30 人"),
    ("韌體修正版在 30/02/2023 前上線", "韌體修正版上線"),
    ("客戶訂單：04/02/2023 前交付 200 台樣品", "客戶訂單：交付 200 台樣品"),
    ("訓練日期：31/02/2023，名額 30 人", "名額 30 人"),
    ("31/02/2023 完成安全複訓", "完成安全複訓"),
    ("安全複訓（31/02/2023）由 David 負責", "安全複訓由 David 負責"),
    ("The fix is released on 31/02/2023.", "The fix is released."),
    ("Training course on February 30, 2023 with 30 seats", "Training course with 30 seats"),
    ("On Feb 30, Lotus Tech wants 200 units", "Lotus Tech wants 200 units"),
    ("Samples due by 4 February 2023.", "Samples due."),
    ("客戶要在 2023年2月4日前拿到樣品", "客戶要拿到樣品"),
    ("Mary, by Feb 30, sends the names", "Mary sends the names"),          # 英文插入語：兩個逗號一起拿掉
    ("Samples (Feb 30) ready", "Samples ready"),
    ("二月三十日前完成複訓", "完成複訓"),                                   # 國字月日
    ("現在 31/02/2023 的狀況良好", "現在的狀況良好"),                       # 「現在」的「在」不是介系詞
    ("正式切換訂在 2月30日晚上，預計停機 2 小時", "正式切換訂在晚上，預計停機 2 小時"),   # 時段留著 (重放找到)
    ("回來後在 2月30日的週會上報告", "回來後在週會上報告"),                            # 「在…的週會上」(重放找到)
    ("訓練課程 2023-02-31 舉行", "訓練課程舉行"),
])
def test_unspoken_date_phrase_removed(on, bullet, want):
    assert _bul(run([bullet], TR_AR)) == [want]


def test_only_bullet_content_was_the_date_is_dropped(on):
    """條目只有「標籤：沒講過的日期」：拿掉日期後沒有內容，整條拿掉 (唯一會刪整條的情況)。"""
    out = run(["會議日期：31/02/2023", "訓練名額 30 人"], TR_AR)
    assert _bul(out) == ["訓練名額 30 人"]


def test_decisions_section_too_and_todo_table_untouched(on):
    out = run(["訓練名額 30 人"], TR_AR, decisions=["韌體於 30/02/2023 上線"])
    assert _bul(out, "決議") == ["韌體上線"]
    assert "| 交名單 | Mary | 2/31 |" in out            # 待辦表由 ground_todo_table 處理，這裡不動


# ---------- 不該動：講過，只是寫法不同 (任何語言) ----------
@pytest.mark.parametrize("bullet,tr", [
    ("訓練課程在 02/09/2023 舉行", TR_AR),          # d/m/y ↔ 2 سبتمبر
    ("修正版 3月15日 上線", TR_AR),                   # 月日 ↔ 15 مارس
    ("Samples by Feb 28", TR_AR),                     # 英文縮寫 ↔ 28 فبراير
    ("Samples by 28 February", TR_ES),                # ↔ 28 de febrero
    ("修正版於 15/03 上線", TR_ES),                   # d/m ↔ 15 de marzo
    ("Training on 9/2", TR_EN),                       # m/d ↔ September 2nd
    ("訓練課程二月二十八日前", TR_EN),                 # 國字月日 ↔ February 28th
    ("Refresher by Aug 15th", TR_ZH),                 # ↔ 八月十五日
    ("課程 9月2日", TR_JA),                            # ↔ 9月2日
    ("Course on 2 de septiembre", TR_ES),             # 紀要照抄外語月份名
    ("課程於 02/09/2023 舉行", "الدورة يوم ٢ سبتمبر"),  # 阿拉伯－印度數字
    ("Release on March 15", "الإصدار في 15 آذار"),     # 黎凡特月份名 (آذار＝三月)
    ("Release on March 15", "Die Version kommt am 15. März."),
    ("Release on 4 Feb", "Le lancement est prévu le 4 février."),
])
def test_spoken_in_other_form_kept(on, bullet, tr):
    assert _bul(run([bullet], tr)) == [bullet]


@pytest.mark.parametrize("bullet,tr", [
    ("Course on March 15", "The course is in mid-March, around the fifteenth."),   # 月份講了、日子用字寫：判斷不了就不動
    ("課程於 3月15日 舉行", "課程在三月中舉行，十五號報到。"),
    ("Release on 15/03/2023", "Le correctif sort le 15, comme prévu."),             # 只講了日子 (le 15)
])
def test_cannot_tell_kept(on, bullet, tr):
    assert _bul(run([bullet], tr)) == [bullet]


# ---------- 不該動：不是日期 ----------
@pytest.mark.parametrize("bullet", [
    "下週三前回覆客戶",                     # 相對日期
    "John replies next Friday",
    "明天完成報告",
    "版本 1.2.3 已上線",                    # 版本號
    "Firmware v2.3/4 released",
    "Version 1.4.2023 build is ready",      # 版本號帶「年份」
    "完成 3/4 的測試",                      # 分數
    "2/3 of the units passed",
    "良率提升 1/2",
    "比例 3:1",                             # 比例
    "會議 10:30 開始",                      # 時間
    "Meeting at 14:30 on site",
    "Ticket #12/03 closed",                 # 編號
    "24/7 support for Lotus Tech",
    "Support on 24/7 basis",                # 有日期語境也不是日期
    "在 50/50 的比例下分攤",
    "於 1/2 的時間內完成",                  # 分數後接「的」
    "Release 2.30.2023 is ready",           # 「release」直接接數字：版本號
    "Course in May 2023",                   # 只有月份和年份，沒有日子
    "We may 5x the volume",
    "3月份目標",
    "良率是百分之九十1月13日前",            # 月份前面緊接數字：不知道哪幾個字是月份，不動 (fuzz 找到)
    "折扣 6%，30 台試單",
    "2023年度預算",                         # 年份 (drop_unspoken_years 的事)
    "March 3-5 訓練",                       # 範圍：不動 (拿掉一半會留下殘句)
    "3月3日至5日訓練",
    "5 March to 7 March workshop",
])
def test_not_a_date_untouched(on, bullet):
    assert _bul(run([bullet], TR_AR)) == [bullet]


def test_year_only_change_left_to_drop_unspoken_years(on):
    """日子講過、年份沒講：日期留著，年份照舊由 drop_unspoken_years 處理 (這裡不重複判斷年份)。"""
    assert _bul(run(["Samples by February 28, 2023"], TR_EN)) == ["Samples by February 28, 2023"]
    assert _bul(run(["客戶 2023年2月28日前拿到樣品"], TR_ZH)) == ["客戶 2023年2月28日前拿到樣品"]


def test_unknown_script_transcript_skipped(on):
    """月份名不認得的文字 (泰文、俄文…)：對照不了，整份不動。"""
    md = _md(["Release on 31/02/2023"])
    assert su.drop_unspoken_dates(md, "Выпуск запланирован на 15 марта.") == md
    assert su.drop_unspoken_dates(md, "กำหนดออกวันที่ 15 มีนาคม") == md


def test_empty_inputs(on):
    assert su.drop_unspoken_dates("", TR_AR) == ""
    md = _md(["Release on 31/02/2023"])
    assert su.drop_unspoken_dates(md, "") == md
