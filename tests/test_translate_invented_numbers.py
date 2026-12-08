"""P58：譯文多出原文沒有的數字 (通用偵測)。原文有的數字換了寫法不能算；設定 PI5_TRANSLATE_INVENTED_NUMBERS 預設 keep (12-04 N2 起；原本 off)。"""
import asyncio

import pytest

import transcript_translate as tt


@pytest.mark.parametrize("src,tr,want", [
    # 11-27 真實譯文 (test_translate_invented_time 的來源)
    ("正式切換定在6月15日晚上，預計停機2小時。", "The formal switch is scheduled for 15th June at 22:00, with an expected downtime of 2 hours.", ["22", "22:00"]),
    ("3月21日，在新竹有一場展覽，攤位費45萬元。", "March 21, 2023, there was an exhibition in Hsinchu with a booth fee of 450,000 yuan.", ["2023"]),
    ("正式切換定在12月13日晚上，預計停機3小時。", "The formal switch is scheduled for 12:13 PM on December 13th at 12:13 PM, 3 hours.", ["12:13 PM"]),
    ("上午的會議改到下午。", "The meeting moved to the afternoon at 15:00.", ["15", "15:00"]),
    ("預算八十萬。", "Budget 800,000, about 50 people.", ["50"]),
])
def test_flags_invented(src, tr, want):
    assert tt.invented_in_translation(src, tr, "en") == want


@pytest.mark.parametrize("src,tr", [
    ("會議定在晚上8點開始。", "The meeting starts at 20:00."),               # 12→24 小時制
    ("晚上十點半截止。", "Closes at 22:30."),                                   # 國字＋半點
    ("2023年3月21日的展覽。", "The exhibition on March 21, 2023."),
    ("3月21日要出貨兩千零二十四箱。", "Ship on March 21, 2024 boxes."),        # _cn_to_int
    ("晚上檢查，抓兩小時。", "Check in the evening, booked for 2:00 hours."),  # 時長寫法，不是鐘點
    ("名額3百人", "300 people"), ("攤位費2萬5千元", "booth fee 25,000 yuan"), ("預算3萬5", "budget 35,000"),
    ("百分之九十的良率", "90% yield"), ("預算抓8萬元", "budget 80K yuan"), ("5百萬", "5 million"),
    ("九月二日有課", "Class on 9/2"), ("第三個議題", "The 3rd topic"),
    ("El segundo tema es la seguridad.", "The 2nd topic is safety."),
    ("Hemos instalado ocho luces.", "We installed 8 lights."),
    ("من المقرر إصدار النسخة المصححة في 15 مارس.", "The fixed version is planned for 3/15."),
    ("The third topic is the firmware update.", "3つ目の議題はファームウェアの更新です。"),
    ("第一個議題", "The first topic"),                                          # 譯文的英文數字詞不算
    ("最初の議題は研修です。", "The first topic is training."),
    ("20點開會", "Meeting at 8 PM."), ("12點開會", "Meeting at 12 PM."), ("下午3點開會", "Meeting at 3 PM."),
    ("預算200萬", "budget 2M"), ("預算1.5億", "budget 150M"),
    ("Kami pasang lapan lampu", "We installed 8 lights."), ("Le troisième sujet", "The 3rd topic"),
])
def test_rewrites_not_flagged(src, tr):
    assert tt.invented_in_translation(src, tr, "en") == []


def test_wrong_scale_is_flagged():
    assert tt.invented_numbers("預算200萬", "budget 2K", "en") == [2000.0]
    assert tt.invented_numbers("預算8萬元", "budget 8M yuan", "en") == [8000000.0]


def test_zh_target_converts_cn_numerals_in_translation():
    assert tt.invented_in_translation("We need 30 seats.", "我們需要三十個座位。", "zh") == []
    assert tt.invented_in_translation("We need 30 seats.", "我們需要三十個座位，共五十人。", "zh") == ["50"]


def test_default_off_and_modes(monkeypatch):
    src, bad = "3月21日的展覽。", "The exhibition on March 21, 2023."
    monkeypatch.setattr(tt, "INVENTED_NUMBERS_MODE", "off")
    assert tt.unit_ok(src, bad, "en")
    monkeypatch.setattr(tt, "INVENTED_NUMBERS_MODE", "log")
    assert tt.unit_ok(src, bad, "en")                       # log 只記錄，不改輸出
    monkeypatch.setattr(tt, "INVENTED_NUMBERS_MODE", "keep")
    assert not tt.unit_ok(src, bad, "en")                   # keep：當成沒翻好 (單獨重翻，仍有就保留原文)
    assert tt.unit_ok(src, "The exhibition on March 21.", "en")


def test_flat_log_reports_invented_units(monkeypatch):
    # drop_invented_time 會拿掉日期後的年份；換成它不處理的數量 (多編「50 people」)
    monkeypatch.setattr(tt, "INVENTED_NUMBERS_MODE", "log")

    async def fake_complete(prompt, target, num_predict, **kw):
        return "1| The exhibition on March 21 for 50 people."
    monkeypatch.setattr(tt, "_complete", fake_complete)
    res = asyncio.run(tt._translate_flat(["3月21日的展覽。"], "en", None, lambda: False, use_cpu=False))
    assert res["done"][0] == "The exhibition on March 21 for 50 people." and res["invented_units"] == 1


def test_flat_keep_retries_then_keeps_source(monkeypatch):
    monkeypatch.setattr(tt, "INVENTED_NUMBERS_MODE", "keep")
    n = []

    async def fake_complete(prompt, target, num_predict, **kw):
        n.append(1)
        return "1| The exhibition on March 21 for 50 people."
    monkeypatch.setattr(tt, "_complete", fake_complete)
    res = asyncio.run(tt._translate_flat(["3月21日的展覽。"], "en", None, lambda: False, use_cpu=False))
    assert 0 not in res["done"] and len(n) == 2               # 批次＋單獨重翻都多編 → 保留原文
    assert res["invented_units"] == 0


def test_flat_off_has_zero_counter(monkeypatch):
    monkeypatch.setattr(tt, "INVENTED_NUMBERS_MODE", "off")

    async def fake_complete(prompt, target, num_predict, **kw):
        return "1| The exhibition on March 21 for 50 people."
    monkeypatch.setattr(tt, "_complete", fake_complete)
    res = asyncio.run(tt._translate_flat(["3月21日的展覽。"], "en", None, lambda: False, use_cpu=False))
    assert res["done"][0].endswith("50 people.") and res["invented_units"] == 0


def test_audit_tool_on_dump(tmp_path, capsys):
    import json
    import os
    import sys
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
    import translate_invented_audit as au
    d = {"segments": [{"src": "3月21日的展覽。", "out": "The exhibition on March 21, 2023.", "target": "en"},
                      {"src": "預算八十萬。", "out": "Budget 800,000.", "target": "en"},
                      {"src": "名額3百人", "out": "名額3百人", "target": "en", "kept": "rejected"},
                      {"src": "We need 30 seats.", "out": "我們需要三十個座位，共五十人。", "target": "zh"}]}
    p = tmp_path / "m_1.live_tr.json"
    p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    n, hits = au.audit_dump(d, "m")
    assert n == 3 and [(h["seg"], h["invented"]) for h in hits] == [(0, ["2023"]), (3, ["50"])]
    assert au.main([str(tmp_path), "--json", str(tmp_path / "o.json")]) == 0
    assert "標記 2 段" in capsys.readouterr().out


def test_default_mode_is_keep(monkeypatch):
    """12-04 N2：真實 dump 53,955 段標記 76 段全是真的翻錯、誤攔 0 → 預設 keep；設 off 回到舊行為。"""
    import importlib
    monkeypatch.delenv("PI5_TRANSLATE_INVENTED_NUMBERS", raising=False)
    assert importlib.reload(tt).INVENTED_NUMBERS_MODE == "keep"
    monkeypatch.setenv("PI5_TRANSLATE_INVENTED_NUMBERS", "off")
    assert importlib.reload(tt).INVENTED_NUMBERS_MODE == "off"
    monkeypatch.delenv("PI5_TRANSLATE_INVENTED_NUMBERS", raising=False)
    importlib.reload(tt)


@pytest.mark.parametrize("text,want", [
    ("Twenty-two people have signed up so far.", [22.0]),
    ("on the twenty second of May", [22.0]),
    ("We need two hundred sample units and one hundred and fifty thousand dollars.", [200.0, 150000.0]),
    ("about a hundred units, maybe a thousand", [100.0, 1000.0]),
    ("thirty seats", []),                                  # 單一個詞 number_values(words=True) 已經收
    ("items one two three", []), ("at two twenty", []),    # 合不成一個數
    ("in twenty twenty-four", []),                         # 年份不處理
    ("會議有二十二人", []),
])
def test_en_compound_numbers(text, want):
    assert tt.en_compound_numbers(text) == want


@pytest.mark.parametrize("src,tr", [
    # 12-08 .228：Qwen3-ASR 英文把數字寫成字，英→中譯文寫阿拉伯數字被當成多編 (保留原文)
    ("There is a presentation skills course on September second with thirty seats. Twenty-two people have signed up so far.",
     "9月2日有一場簡報技巧課程，共30個名額。目前已有22人報名。"),
    ("There is a presentation skills course on September second with thirty seats. Twenty-two people have signed up so far.",
     "有於九月二日舉辦的演講技巧課程，共設有三十個座位。目前已有二十二人報名。"),
    ("The customer wants two hundred sample units by Friday.", "客戶希望在週五前拿到200台樣品。"),
])
def test_english_compound_number_words_are_not_invented(src, tr):
    assert tt.invented_in_translation(src, tr, "zh") == []
    assert tt.unit_ok(src, tt.postfix(src, tr, "zh"), "zh")


def test_english_compound_does_not_hide_a_wrong_number():
    """原文是 twenty-two，譯文寫 32／23 照樣攔。"""
    src = "Twenty-two people have signed up so far."
    assert tt.invented_in_translation(src, "目前已有32人報名。", "zh") == ["32"]
    assert tt.invented_in_translation(src, "目前已有23人報名。", "zh") == ["23"]


@pytest.mark.parametrize("src,want", [
    # 12-08 .228 qwen3:4b：數字寫成字 6/18 次譯對、寫成阿拉伯數字 18/18 → 英翻中送模型前先換
    ("Twenty-two people have signed up so far.", "22 people have signed up so far."),
    ("Next year's production budget is eight hundred thousand dollars, of which hardware takes five hundred thousand.",
     "Next year's production budget is 800,000 dollars, of which hardware takes 500,000."),
    ("its yield is ninety-two percent", "its yield is 92 percent"),
    ("the cutover is set for April twenty eighth at night", "the cutover is set for April 28th at night"),
    ("We need two hundred and fifty units and one thousand five hundred boxes.", "We need 250 units and 1,500 boxes."),
    ("on the twenty-first floor", "on the 21st floor"), ("May the twenty second", "May the 22nd"),
    # 不換：單一個詞、合不成一個數、小數、不是日期的 second
    ("There is a course on September second with thirty seats.", "There is a course on September second with thirty seats."),
    ("We keep a two-way channel and my two cents.", "We keep a two-way channel and my two cents."),
    ("items one two three", "items one two three"), ("the Seven Eleven store", "the Seven Eleven store"),
    ("at two twenty", "at two twenty"), ("in twenty twenty-four", "in twenty twenty-four"),
    ("about twenty two point five percent", "about twenty two point five percent"),
    ("a thirty second timeout", "a thirty second timeout"),
    ("between ten and twenty people", "between ten and twenty people"),
    ("a hundred units", "a hundred units"),
])
def test_en_number_words_to_digits(src, want):
    assert tt.en_number_words_to_digits(src) == want
    assert tt.prepare_source(src, "zh") == want


def test_prepare_source_en_compound_only_for_english_to_chinese():
    """只在英翻中、看得出是英文時換；翻成英文、法文原文不動。"""
    assert tt.prepare_source("Twenty-two people", "en") == "Twenty-two people"
    fr = "Il y a vingt-deux personnes et le four est à quatre-vingt-dix degrés, twenty-two."
    assert tt.prepare_source(fr, "zh") == fr


def test_compound_digits_make_the_number_check_strict():
    """原文換成 22 之後，譯文寫錯 (25) 連 numbers_ok 也擋，寫對的通過。"""
    src = "Twenty-two people have signed up so far."
    assert tt.unit_ok(src, "目前已有22人報名。", "zh")
    assert tt.unit_ok(src, tt.postfix(src, "目前已有二十二人報名。", "zh"), "zh")
    assert not tt.unit_ok(src, tt.postfix(src, "目前已有二十五人報名。", "zh"), "zh")
    assert not tt.numbers_ok(tt.prepare_source(src, "zh"), "目前已有25人報名。")
