"""譯文的星期換成別天 (transcript_translate.fix_swapped_weekday，12-24)：原文、譯文各只講到一個星期又不是同一天時，照原文改。
實例取自 .228 已存的錄音中翻譯 (16,272 段裡 7 段)。"""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "code_dispatcher"))
import transcript_translate as tt  # noqa: E402

SWAPPED = [
    ("Além do evento de quarta-feira.", "且包含週四事件。", "zh", "且包含週三事件。"),
    ("Além do evento de quarta-feira.", "且，週四的活動。", "zh", "且，週三的活動。"),
    ("O John vai responder ao cliente até quinta feira.", "John 會在星期五前回覆客戶。", "zh", "John 會在星期四前回覆客戶。"),
    ("請王經理跟對方確認，週五回報。", "Please confirm with Wang Manager to report back by Thursday.", "en",
     "Please confirm with Wang Manager to report back by Friday."),
    ("還剩12個名額，請各部門在週日前把名單交給蔡組長。", "12 spots remaining, please submit your lists to Team Lead Cai by Monday.", "en",
     "12 spots remaining, please submit your lists to Team Lead Cai by Sunday."),
    ("請許經理跟對方確認，週三回報。", "Please make sure the manager and the other party have confirmed it. Reply on Tuesday", "en",
     "Please make sure the manager and the other party have confirmed it. Reply on Wednesday"),
    ("John risponde al cliente entro mercoledì.", "John 將在週四前回覆客戶。", "zh", "John 將在週三前回覆客戶。"),
    ("John antwortet dem Kunden bis Mittwoch.", "John 週四前回覆客戶。", "zh", "John 週三前回覆客戶。"),
    ("سيرد جون على العميل قبل الأربعاء.", "John 會在週四前回覆客戶。", "zh", "John 會在週三前回覆客戶。"),
    ("返信は水曜日までに。", "請在週四前回覆。", "zh", "請在週三前回覆。"),
    ("The names go to Mary by Thursday.", "名單在禮拜五前交給 Mary。", "zh", "名單在禮拜四前交給 Mary。"),
    ("John will reply by Sunday.", "John 會在禮拜一前回覆。", "zh", "John 會在禮拜日前回覆。"),
    # 句子裡有「天／日／Tag」但不是在推算：照改
    ("Heute beschließen wir den Plan, John antwortet bis Mittwoch.", "今天決定計畫，John 週四前回覆。", "zh", "今天決定計畫，John 週三前回覆。"),
    ("今天討論訓練，名單週四前交。", "Today we discuss training; send the list by Friday.", "en", "Today we discuss training; send the list by Thursday."),
    ("9月2日週三辦訓練。", "Training is on Thursday, September 2.", "en", "Training is on Wednesday, September 2."),
    ("Kita hantar pada hari Khamis.", "我們週五寄出。", "zh", "我們週四寄出。"),
    ("水曜日の会議で決めます。", "週四的會議決定。", "zh", "週三的會議決定。"),
    ("Herr Müller antwortet bis Mittwoch.", "Müller 先生週四前回覆。", "zh", "Müller 先生週三前回覆。"),
]

UNCHANGED = [
    # 同一天、譯文沒寫星期、原文沒講星期
    ("O John vai responder até quarta-feira.", "John 會在週三前回覆。", "zh"),
    ("O John vai responder até quarta-feira.", "John 會盡快回覆。", "zh"),
    ("Fizemos a quarta ronda de testes.", "我們週四做了測試。", "zh"),              # quarta 沒接 feira＝第四
    ("The review is weekly.", "每週一次審查。", "zh"),
    # 講到兩個星期：分不出哪個對哪個
    ("Envie até quinta-feira, resposta até quarta-feira.", "週四前寄出，週四前回覆。", "zh"),
    ("The names go to Mary by Thursday and John replies by Wednesday.", "週五前交名單。", "zh"),
    ("Send it by Thursday.", "週四或週五前寄出。", "zh"),
    # 後面接量詞，不是星期
    ("Quatre réunions par semaine, la première le mercredi.", "每週四次會議。", "zh"),
    ("On en parle le mercredi.", "一週四回討論。", "zh"),
    ("上週三樓產線發生一起小事故。", "A minor accident happened on Monday.", "en"),
    ("下週五百台要出貨。", "The units ship on Monday.", "en"),
    # 原文講的是那天的前一天／後一天
    ("Send it the day before Friday.", "週四寄出。", "zh"),
    ("La veille de vendredi, on envoie le rapport.", "週四寄出報告。", "zh"),
    ("週五前一天交初稿。", "Submit the draft on Thursday.", "en"),
    ("Entregue na véspera de sexta-feira.", "週四交。", "zh"),
    # 離那天幾天：譯文寫的是算好的那天 (Mac P258 低9)
    ("Drei Tage nach Montag liefern wir.", "我們週四交貨。", "zh"),
    ("Zwei Werktage vor Freitag ist Abgabe.", "週三交件。", "zh"),
    ("Wir installieren in der Nacht auf Montag.", "我們週日晚上安裝。", "zh"),
    ("Due giorni dopo lunedì consegniamo.", "我們週三交貨。", "zh"),
    ("Consegniamo il giorno successivo a lunedì.", "我們週二交貨。", "zh"),
    ("Entregamos dois dias úteis antes de sexta-feira.", "我們週三交貨。", "zh"),
    ("Entregamos tres días después del lunes.", "我們週四交貨。", "zh"),
    ("Deux jours avant vendredi, on envoie le rapport.", "週三寄出報告。", "zh"),
    ("Le surlendemain de lundi, on livre.", "週三交貨。", "zh"),
    ("Dua hari selepas Isnin kita hantar.", "我們週三寄出。", "zh"),
    ("Send it two days before Friday.", "週三寄出。", "zh"),
    ("Finish within three days of Monday.", "週四前完成。", "zh"),
    ("We install the night before Monday.", "我們週日晚上安裝。", "zh"),
    ("Send it 48 hours before Friday.", "週三寄出。", "zh"),
    ("金曜日の2日前に提出します。", "週三提交。", "zh"),
    ("金曜の前の日に提出します。", "週四提交。", "zh"),
    ("نسلم بعد ثلاثة أيام من الاثنين.", "我們週四交貨。", "zh"),
    ("週五前兩天要交。", "It is due on Wednesday.", "en"),
    ("週五的兩天前要交。", "It is due on Wednesday.", "en"),
    ("週一後第三天交貨。", "We deliver on Thursday.", "en"),
    ("週五前兩個工作天要交。", "It is due on Wednesday.", "en"),
    ("週五前48小時要交。", "It is due on Wednesday.", "en"),
    ("比週五提前一天交。", "It is due on Thursday.", "en"),
    ("週一過後三天內交。", "It is due by Thursday.", "en"),
    # 稱謂後面是姓
    ("Frau Sonntag hat den Plan geschickt.", "松塔格女士週一寄了計畫。", "zh"),
    ("Bitte fragen Sie Herrn Dr. Freitag.", "請週一詢問弗萊塔格博士。", "zh"),
    ("El señor Domingo envía el informe.", "多明哥先生週一寄出報告。", "zh"),
    # 人名 (西文 Domingo) 譯成人名，不是星期
    ("Domingo presentará el informe.", "多明哥會提出報告。", "zh"),
    ("Domingo presentará el informe el lunes.", "多明哥週一會提出報告。", "zh"),
]


@pytest.mark.parametrize("src,out,target,want", SWAPPED)
def test_swapped_weekday_follows_source(src, out, target, want):
    assert tt.fix_swapped_weekday(src, out, target) == want
    assert tt.fix_swapped_weekday(src, want, target) == want


@pytest.mark.parametrize("src,out,target", UNCHANGED)
def test_other_segments_untouched(src, out, target):
    assert tt.fix_swapped_weekday(src, out, target) == out


@pytest.mark.parametrize("src,out,target,want", SWAPPED)
def test_postfix_applies_it_and_is_stable(src, out, target, want):
    got = tt.postfix(src, out, target)
    day = tt._ZH_DAY_RE.findall(want) or tt._EN_DAY_RE.findall(want)
    assert (tt._ZH_DAY_RE.findall(got) or tt._EN_DAY_RE.findall(got)) == day
    assert tt.postfix(src, got, target) == got


def test_empty_and_kept_segments():
    assert tt.fix_swapped_weekday("quarta-feira", None, "zh") is None
    assert tt.fix_swapped_weekday("", "週四", "zh") == "週四"
    assert tt.fix_swapped_weekday("Reply by Thursday.", "Reply by Thursday.", "zh") == "Reply by Thursday."
