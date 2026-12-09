"""P127（2026-12-09 localnote@mac）：12-08 三個 commit 的獨立審查，只有測試、不改行為。
- fa929cd：高精度逐字稿可以關閉 (refine_asr.json 的 enabled)。
- 9591328：英翻中送模型前，把英文連著的數字詞換成阿拉伯數字。
- 76a668a：英文原文連著的數字詞不算譯文多編的數字。
沒問題的地方寫成一般測試 (設定檔舊格式／壞檔的各種內容)。
發現寫成 xfail(strict=True)：測試內容是「應該要有的行為」，現在會失敗；修好之後 pytest 會提醒把 xfail 拿掉。
英文數字詞本身換錯的句子見 P125 (tests/test_en_numbers_p125.py)，這裡不重複。
要 import main 才測得到的 (各條 API 路徑) 沒有放進來，實測腳本與輸出在 mac_reports/P127_eval/。
"""
import json
import os
import sys
import types

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "code_dispatcher"))
sys.modules.setdefault("config", types.SimpleNamespace(WHISPER_MODEL_SIZE="small", WHISPER_DEVICE="cpu", WHISPER_COMPUTE_TYPE="int8",
                                                       DEFAULT_TTS_VOICE="zh-TW-HsiaoChenNeural", DATA_DIR="/tmp"))
import refine_transcript as rt  # noqa: E402
import transcript_translate as tt  # noqa: E402


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    p = tmp_path / "data" / "refine_asr.json"
    p.parent.mkdir(parents=True)
    monkeypatch.setattr(rt, "refine_asr_path", lambda: str(p))
    monkeypatch.delenv(rt.REFINE_ASR_ENV, raising=False)
    monkeypatch.delenv(rt.REFINE_LANG_ENV, raising=False)
    return p


def saved(p):
    return json.loads(p.read_text(encoding="utf-8"))


# ================= fa929cd：設定檔是舊格式或壞檔 =================
SETTING_FILES = [
    # (說明, 檔案內容, 開不開, 選單的值)
    ("12-07 的舊格式，沒有 enabled", '{"engine": "qwen17", "language": "follow"}', True, "qwen17"),
    ("更舊：只有 engine", '{"engine": "whisper"}', True, "whisper"),
    ("空物件", "{}", True, "sensevoice"),
    ("壞檔", "{not json", True, "sensevoice"),
    ("空檔", "", True, "sensevoice"),
    ("寫到一半", '{"engine": "qwen06", "enab', True, "sensevoice"),
    ("不是物件：陣列", "[]", True, "sensevoice"),
    ("不是物件：null", "null", True, "sensevoice"),
    ("不是物件：字串", '"off"', True, "sensevoice"),
    ("不是物件：數字", "0", True, "sensevoice"),
    ("enabled 是 true", '{"engine": "qwen06", "enabled": true}', True, "qwen06"),
    ("enabled 是 false", '{"engine": "qwen06", "enabled": false}', False, "off"),
    ("enabled false、沒有 engine", '{"enabled": false}', False, "off"),
    ("enabled false、engine 不認得", '{"engine": "foo", "enabled": false}', False, "off"),
    ("enabled false、多一個沒看過的欄位", '{"engine": "qwen06", "enabled": false, "future": [1, 2]}', False, "off"),
    # 只有 JSON 的 false 才算關：其他值都當成開 (docstring「讀不到＝開」)
    ('enabled 是字串 "false"', '{"engine": "qwen06", "enabled": "false"}', True, "qwen06"),
    ("enabled 是 0", '{"engine": "qwen06", "enabled": 0}', True, "qwen06"),
    ("enabled 是 null", '{"engine": "qwen06", "enabled": null}', True, "qwen06"),
    ('engine 寫成 "off"、沒有 enabled', '{"engine": "off"}', True, "sensevoice"),
    ("enabled false、檔頭有 BOM (讀不到＝開)", "﻿" + '{"engine": "qwen06", "enabled": false}', True, "sensevoice"),
]


@pytest.mark.parametrize("text,enabled,setting", [c[1:] for c in SETTING_FILES], ids=[c[0] for c in SETTING_FILES])
def test_refine_setting_file_contents(cfg, text, enabled, setting):
    """讀設定檔不出錯；開關、選單的值、引擎三個讀法彼此一致；引擎永遠是四個引擎之一 (不會是 off)。"""
    cfg.write_text(text, encoding="utf-8")
    assert rt.load_refine_enabled() is enabled
    assert rt.load_refine_asr_setting() == setting
    assert rt.load_refine_asr_preference() in rt.REFINE_ASR_CHOICES
    assert rt.load_refine_asr_language() in rt.REFINE_LANG_CHOICES


@pytest.mark.parametrize("text", [c[1] for c in SETTING_FILES], ids=[c[0] for c in SETTING_FILES])
def test_refine_setting_save_over_any_file(cfg, text):
    """任何內容的舊檔上都能存：關閉 → off；只改語系 → 開關照讀到的；選引擎 → 打開。存完是完整的新格式。"""
    for engine, language in (("off", None), (None, "en"), ("whisper", None)):
        cfg.write_text(text, encoding="utf-8")
        before = rt.load_refine_enabled()
        out = rt.save_refine_asr_preference(engine, language)
        data = saved(cfg)
        assert set(data) == {"engine", "language", "enabled"}
        assert data["engine"] in rt.REFINE_ASR_CHOICES and data["language"] in rt.REFINE_LANG_CHOICES
        assert data["enabled"] is (False if engine == "off" else True if engine else before)
        assert out == ("off" if not data["enabled"] else data["engine"]) == rt.load_refine_asr_setting()
        if language:
            assert data["language"] == "en"


def test_refine_off_keeps_engine_and_env_override(cfg, monkeypatch):
    """關閉時引擎欄位留著；環境變數指定引擎時，選單的值照樣是 off (開關不看環境變數)。"""
    rt.save_refine_asr_preference("qwen17", "ja")
    assert rt.save_refine_asr_preference("off") == "off"
    assert saved(cfg) == {"engine": "qwen17", "language": "ja", "enabled": False}
    monkeypatch.setenv(rt.REFINE_ASR_ENV, "whisper")
    assert rt.load_refine_asr_preference() == "whisper" and rt.load_refine_asr_setting() == "off"
    assert rt.save_refine_asr_preference("off") == "off"                       # 再關一次：不變
    assert saved(cfg) == {"engine": "qwen17", "language": "ja", "enabled": False}


def test_refine_setting_path_is_a_directory_or_bad_bytes(cfg):
    """設定檔的位置是資料夾、或內容不是 UTF-8：讀＝開，不出錯；存檔丟 OSError (API 回 500)。"""
    cfg.write_bytes(b"\xff\xfe\x00{")
    assert rt.load_refine_enabled() and rt.load_refine_asr_setting() == "sensevoice"
    cfg.unlink()
    cfg.mkdir()
    assert rt.load_refine_enabled() and rt.load_refine_asr_setting() == "sensevoice"
    with pytest.raises(OSError):
        rt.save_refine_asr_preference("off")


@pytest.mark.parametrize("engine", ["OFF", "Off", " off", "", "none", "disabled", "0", "false"])
def test_refine_off_value_is_exact(cfg, engine):
    """只有小寫的 off 是關閉；其他寫法丟 ValueError (API 回 400)，設定檔不動。"""
    rt.save_refine_asr_preference("qwen06")
    with pytest.raises(ValueError):
        rt.save_refine_asr_preference(engine)
    assert saved(cfg) == {"engine": "qwen06", "language": "follow", "enabled": True}


def test_refine_save_drops_unknown_fields(cfg):
    """觀察 (不是錯)：存檔只留 engine／language／enabled，檔裡其他欄位會被丟掉。之後要加欄位，要一起改 save。"""
    cfg.write_text('{"engine": "qwen06", "enabled": false, "future": 1}', encoding="utf-8")
    rt.save_refine_asr_preference(language="zh")
    assert saved(cfg) == {"engine": "qwen06", "language": "zh", "enabled": False}


def test_refine_off_survives_a_concurrent_language_save(cfg, monkeypatch):
    """P127 fa929cd 發現 2 (12-09 PC 修掉：存檔加鎖)：兩個請求幾乎同時到 (POST /api/config/refine_asr 是 asyncio.to_thread)，
    A 只改語系，讀完還沒寫的時候 B 要存「關閉」。應該兩個都生效 (語系 en、關閉)；沒有鎖時 B 先寫完、A 再把「開」寫回去。
    原本的寫法是在 A 寫入前由同一條執行緒直接呼叫 B (加了鎖會卡住自己)，改成兩條執行緒。"""
    import threading
    import time
    import atomic_file
    rt.save_refine_asr_preference("qwen06")
    real = atomic_file.write_atomic
    a_reading_done, b_started = threading.Event(), threading.Event()

    def slow_first(path, write, *a, **k):
        if threading.current_thread().name == "save-A":
            a_reading_done.set()                 # A 已經讀完、準備寫
            b_started.wait(timeout=5)
            time.sleep(0.2)                      # 讓 B 有時間 (沒有鎖的話) 搶在 A 前面寫完
        return real(path, write, *a, **k)
    monkeypatch.setattr(atomic_file, "write_atomic", slow_first)

    def save_b():
        a_reading_done.wait(timeout=5)
        b_started.set()
        rt.save_refine_asr_preference("off")
    ta = threading.Thread(target=lambda: rt.save_refine_asr_preference(language="en"), name="save-A")
    tb = threading.Thread(target=save_b, name="save-B")
    ta.start(); tb.start(); ta.join(timeout=10); tb.join(timeout=10)
    assert not ta.is_alive() and not tb.is_alive()
    assert saved(cfg)["language"] == "en"
    assert not rt.load_refine_enabled()


# ================= 9591328：英文數字詞換成阿拉伯數字之後 =================
ZH_NUMERAL_OK = [
    # 譯文用國字寫數字、量詞在 cn_numerals_to_digits 的清單裡：照舊通過
    ("Twenty-two people have signed up so far.", "目前已有二十二人報名。"),
    ("The line can make one thousand two hundred units in a day.", "這條產線一天可以做一千兩百台。"),
    ("Its yield is ninety-two percent for the last batch.", "上一批的良率是百分之九十二。"),
    ("The cutover is set for April twenty eighth at night.", "切換定在四月二十八日晚上。"),
    ("Next year's production budget is eight hundred thousand dollars for the plant.", "明年工廠的生產預算是八十萬美元。"),
    ("We ran thirty-six rounds of the test for the customer.", "我們幫客戶跑了三十六輪測試。"),
    ("The delay on the line was forty-five minutes this week.", "這週產線延誤了四十五分鐘。"),
    ("There are thirty-two students in the class for the training.", "這次訓練的班上有三十二名學員。"),
]
ZH_NUMERAL_BLOCKED = [
    # 量詞不在清單裡 (樓、元、美元、箱、歲、頁、度、公斤、公里、間、片、套、份、GB)：9591328 之前通過，現在被擋 (保留原文)
    ("Our office is on the twenty-first floor of the building.", "我們的辦公室在這棟大樓的二十一樓。"),
    ("The ticket for the event is twenty-five dollars per person.", "這場活動的門票是每人二十五美元。"),
    ("The price of the part is one hundred and fifty dollars for the customer.", "這個零件給客戶的價格是一百五十美元。"),
    ("The price of the part is one hundred and fifty dollars for the customer.", "這個零件給客戶的價格是一百五十元。"),
    ("We need two hundred and fifty boxes for the shipment to the customer.", "我們出貨給客戶需要兩百五十箱。"),
    ("The new engineer on the team is twenty-eight years old.", "團隊裡新來的工程師二十八歲。"),
    ("The report for the customer is forty-two pages long.", "給客戶的報告有四十二頁。"),
    ("The room for the test is kept at twenty-five degrees.", "測試用的房間保持在二十五度。"),
    ("The sample from the vendor weighs thirty-five kilograms.", "供應商的樣品重三十五公斤。"),
    ("The plant is forty-five kilometers from the office.", "工廠離辦公室四十五公里。"),
    ("We have twenty-four rooms in the new office for the team.", "我們新辦公室有二十四間會議室給團隊用。"),
    ("The batch for the customer has three hundred and sixty pieces.", "給客戶的這批有三百六十片。"),
    ("The line can make one thousand two hundred sets in a day.", "這條產線一天可以做一千兩百套。"),
    ("We sold twenty-one copies of the report to the customer.", "我們賣了二十一份報告給客戶。"),
    ("We have sixty-four gigabytes of memory in the box for the test.", "測試用的盒子有六十四GB記憶體。"),
]


@pytest.mark.parametrize("src,tr", ZH_NUMERAL_OK, ids=[t[1][-8:] for t in ZH_NUMERAL_OK])
def test_right_translation_with_listed_measure_word_passes(src, tr):
    assert tt._judgeable_source(src)
    assert tt.unit_ok(src, tt.postfix(src, tr, "zh"), "zh")


# P127 9591328 發現 1 (12-09 PC 修掉，fix_numerals 第二步 _cn_numerals_for_missing)：原文換成阿拉伯數字後要求譯文有這個數；
# 譯文用國字、量詞不在 _CN_NUM_RE 的清單裡時換不成阿拉伯數字，對的譯文被擋 (9591328 之前通過)
@pytest.mark.parametrize("src,tr", ZH_NUMERAL_BLOCKED, ids=[t[1][-8:] for t in ZH_NUMERAL_BLOCKED])
def test_right_translation_with_other_measure_word_passes(src, tr):
    assert tt._judgeable_source(src)
    assert tt.unit_ok(src, tt.postfix(src, tr, "zh"), "zh")


@pytest.mark.parametrize("src,wrong", [
    ("Our office is on the twenty-first floor of the building.", "我們的辦公室在這棟大樓的二十五樓。"),
    ("The ticket for the event is twenty-five dollars per person.", "這場活動的門票是每人三十五美元。"),
    ("We need two hundred and fifty boxes for the shipment to the customer.", "我們出貨給客戶需要兩百箱。"),
    ("The report for the customer is forty-two pages long.", "給客戶的報告有二十四頁。"),
])
def test_wrong_cn_numeral_with_other_measure_word_still_blocked(src, wrong):
    """放寬的只有「數值正好是原文缺的數」：寫錯的國字數字不換、照樣擋。"""
    out = tt.postfix(src, wrong, "zh")
    assert out == wrong and not tt.unit_ok(src, out, "zh")


def test_cn_numerals_for_missing_only_touches_the_missing_value():
    assert tt._cn_numerals_for_missing("on the 21st floor", "在二十一樓，三十五個人，一起去") == "在21樓，三十五個人，一起去"
    assert tt._cn_numerals_for_missing("costs 150 dollars", "價格是一百五十美元") == "價格是150美元"
    assert tt._cn_numerals_for_missing("makes 1,200 sets", "一天可以做一千兩百套") == "一天可以做1200套"
    assert tt._cn_numerals_for_missing("has 64 GB", "有六十四GB") == "有64GB"
    assert tt._cn_numerals_for_missing("on the 21st floor", "在21樓") == "在21樓"                    # 不缺就不動
    assert tt._cn_numerals_for_missing("uses 100 units", "百分之百用了一百台") == "百分之百用了100台"   # 「百分之」的百不是 100


def test_arabic_digits_in_translation_pass_for_any_measure_word():
    """同樣的句子，譯文用阿拉伯數字寫就通過 (問題只在國字＋清單外的量詞)。"""
    for src, _tr in ZH_NUMERAL_BLOCKED:
        value = tt.en_compound_numbers(src)[0]
        assert tt.unit_ok(src, f"數量是{int(value)}。", "zh")


SHORT_SENTENCES = [
    # (原文, 送模型前應該換成, 錯的譯文)
    ("Twenty-two people have signed up.", "22 people have signed up.", "已有25人報名。"),
    ("Twenty-two people.", "22 people.", "25人。"),
    ("About eight hundred thousand.", "About 800,000.", "大約八百萬。"),
    ("Yes, two hundred and fifty units.", "Yes, 250 units.", "對，兩百台。"),
    ("One thousand five hundred boxes.", "1,500 boxes.", "五千箱。"),
    ("Okay, ninety-two percent.", "Okay, 92 percent.", "好，百分之九十五。"),
    ("Hardware takes five hundred thousand, software three hundred twenty thousand.",
     "Hardware takes 500,000, software 320,000.", "硬體佔五十萬，軟體三十萬。"),
    ("Revenue was two million four hundred fifty thousand six hundred dollars.", "Revenue was 2,450,600 dollars.", "營收是245萬美元。"),
]


@pytest.mark.xfail(strict=True, reason="P127 9591328 發現 2：只有 _judgeable_source 判得出是英文的句子才換、才檢查；數字詞不是功能詞，"
                                       "短句或數字詞多的句子判不出來，照舊把寫成字的數字送給模型，譯錯也不擋")
@pytest.mark.parametrize("src,want,wrong", SHORT_SENTENCES, ids=[s[0][:28] for s in SHORT_SENTENCES])
def test_short_english_sentence_is_converted_and_checked(src, want, wrong):
    assert tt.prepare_source(src, "zh") == want
    assert not tt.unit_ok(src, tt.postfix(src, wrong, "zh"), "zh")


def test_same_sentence_with_two_more_words_is_converted_and_checked():
    """對照：同一句多兩個功能詞 (so far) 就判得出是英文，有換、錯的有擋。"""
    src = "Twenty-two people have signed up so far."
    assert tt._judgeable_source(src) and not tt._judgeable_source("Twenty-two people have signed up.")
    assert tt.prepare_source(src, "zh") == "22 people have signed up so far."
    assert not tt.unit_ok(src, tt.postfix(src, "目前已有25人報名。", "zh"), "zh")


@pytest.mark.xfail(strict=True, reason="P127 9591328 發現 3：譯文數值對不上時 fix_numerals 把整句的國字數字都換掉；9591328 之後寫成字的原文也走這條，"
                                       "不相干的「一個」「第一場」跟著變成「1個」「第1場」(9591328 之前這兩句照模型寫的國字顯示)")
@pytest.mark.parametrize("src,tr", [
    ("We sold twenty-two units to one customer in the north.", "我們賣了二十二台給北部的一個客戶。"),
    ("Twenty-two people joined the first session of the training.", "二十二人參加了第一場訓練。"),
])
def test_number_fix_does_not_touch_unrelated_words(src, tr):
    out = tt.postfix(src, tr, "zh")
    assert tt.unit_ok(src, out, "zh")
    assert "一個客戶" in out or "第一場" in out


# ================= 76a668a：英文連著的數字詞不算多編 =================
@pytest.mark.xfail(strict=True, reason="P127 76a668a 發現 1：en_compound_numbers 把「thirty second」(30 秒) 合成 32，譯文寫 32 不再被當成多編 "
                                       "(76a668a 之前 invented 是 ['32'])")
@pytest.mark.parametrize("src,wrong", [
    ("We set a thirty second timeout for the call with the vendor.", "我們為和供應商的通話設了32秒的逾時。"),
    ("We keep a ninety second window for the test on the line.", "我們在產線上的測試保留92秒的時間。"),
])
def test_duration_second_is_not_an_ordinal(src, wrong):
    assert tt._judgeable_source(src)
    assert tt.invented_in_translation(src, wrong, "zh") != []
    assert not tt.unit_ok(src, tt.postfix(src, wrong, "zh"), "zh")


def test_duration_second_right_translation_passes():
    """對照：譯對的 (30 秒) 通過；en_number_words_to_digits 也不把 thirty second 換成 32nd。"""
    src = "We set a thirty second timeout for the call with the vendor."
    assert tt.prepare_source(src, "zh") == src
    assert tt.unit_ok(src, tt.postfix(src, "我們為和供應商的通話設了30秒的逾時。", "zh"), "zh")
    assert 32.0 in tt.en_compound_numbers(src)                                   # 這個 32 就是放行的來源


def test_compound_numbers_only_add_allowed_forms():
    """76a668a 說「只會少攔、不會多攔」：沒有連著的英文數字詞時，允許的寫法和不算 en_compound_numbers 時一樣。"""
    for src in ("There are 30 seats and 22 people have signed up so far.", "我們有二十二人報名，名額三十人。",
                "The budget is 800,000 dollars for the year.", "Il y a vingt-deux personnes dans la salle."):
        assert tt.en_compound_numbers(src) == []
