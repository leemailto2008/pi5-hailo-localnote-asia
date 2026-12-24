"""tools/e2e/minutes_num_audit.py (12-14)：紀要裡出現、逐字稿沒有的數字。合成資料。"""
import json
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools", "e2e"))
import minutes_num_audit as mna  # noqa: E402


def _wj(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")


def test_missing_numbers_zh_units_and_dates():
    sn, miss = mna.missing_numbers("## 摘要\n- 預算 200萬，10/1 前交，30 人", "預算兩百萬，十月一日前交，三十人參加", "zh")
    assert miss == []                                      # 萬換算、日期不黏在一起
    _sn, miss = mna.missing_numbers("- 預算 500萬", "預算兩百萬", "zh")
    assert miss == ["5000000"]


def test_foreign_number_words():
    assert mna.missing_numbers("- 11 billion profit", "11 milliards de bénéfices", "fr")[1] == []
    assert mna.missing_numbers("- 12 million dollars", "12 مليون دولار", "ar")[1] == []
    assert mna.missing_numbers("- 30 seats", "thirty seats", "en")[1] == []


def test_year_ignored_and_unsupported_lang():
    assert mna.missing_numbers("- 2026 年計畫", "今年的計畫", "zh")[1] == []
    assert mna.missing_numbers("- 5 punten", "vijf punten", "nl") is None
    assert mna.missing_numbers("- 5 Punkte", "fünf Punkte", "de")[1] == []      # 12-24 起有德文數字統一


def test_generated_header_numbers_ignored():
    """紀要第一行是程式產生的標題 (日期、時間、秒數)，不算紀要數字 (12-19 .228 en_long 列出 07／08／40／629)。"""
    for head in ("# 會議紀要 · 12-07 08:40 · 629 秒", "# Meeting Minutes · 12-07 08:40 · 629 s", "# 議事録 · 12-07 08:40 · 629 秒"):
        sn, miss = mna.missing_numbers(head + "\n\n## 摘要\n- 30 人參加", "三十人參加", "zh")
        assert miss == [] and sn == {"30"}
    _sn, miss = mna.missing_numbers("# 會議紀要 · 12-07 08:40 · 629 秒\n- 預算 500萬", "預算兩百萬", "zh")
    assert miss == ["5000000"]                             # 標題下面的內容照樣檢查
    _sn, miss = mna.missing_numbers("## 摘要\n# 會議紀要 · 629 秒", "", "zh")
    assert miss == ["629"]                                 # 只拿開頭那一行


def test_k_suffix_expanded_both_sides():
    """「$800k」＝逐字稿的「$800,000」(12-20 .228 英文紀要 9 場因此列出 800、500)；1.5k、80K 也換，兩邊一致。"""
    assert mna.missing_numbers("- Budget: $800k, hardware $500K", "budget is $800,000, of which $500,000", "en")[1] == []
    assert mna.missing_numbers("- 1.5k units", "fifteen hundred units", "en")[1] == []
    assert mna.missing_numbers("- 預算 8萬", "預算 80K", "zh")[1] == []
    assert mna.missing_numbers("- Budget: $900k", "budget is $800,000", "en")[1] == ["900000"]   # 真的不一樣照樣列
    assert mna.expand_k("4K 螢幕、10 kg、1,500k、3km") == "4000 螢幕、10 kg、1,500k、3km"     # 單位 kg／km、千分位後面不換


def test_thousands_before_cjk_and_unit_gap():
    """12-20 .228：「1,500臺」(千分位後接中文字) 原本切成 1、500；逐字稿「30 萬」(中間有空白) 對不上紀要「30萬」。"""
    assert mna.missing_numbers("- 庫存：1,500臺，下批3,000臺", "庫存一千五百臺，下一批三千臺", "zh")[1] == []
    assert mna.missing_numbers("- 預算200萬元，硬體30萬元", "預算是 200 萬元,其中硬體佔 30 萬元", "zh")[1] == []
    assert mna.missing_numbers("- 硬體40萬元", "其中硬體佔 30 萬元", "zh")[1] == ["400000"]     # 真的不一樣照樣列
    assert mna.prenorm("6，4 日前、3 人、1,5000") == "6，4 日前、3 人、1,5000"                    # 不是千分位、不是萬千百不動


def test_range_dash_splits_numbers():
    """「250–300M」(en dash) 原本黏成 250300M (12-20 .228 法文 7 場)；~、〜、— 同樣是範圍。"""
    tr = "200 millions en juin, maintenant 250 à 300 millions en juillet"
    assert mna.missing_numbers("- 200M in June, now 250–300M in July", tr, "fr")[1] == []
    assert mna.missing_numbers("- 預算 30~40 萬", "預算三十到四十萬", "zh")[1] == []
    assert mna.expand_k("200M、5 MB、3m") == "200000000、5 MB、3m"          # 大寫 M＝百萬；MB、小寫 m 不換


def test_wan_followed_by_digits():
    """「5萬3135」＝53135 (12-20 .228 日文會議的中文紀要原本算成 500003135)。"""
    assert mna.missing_numbers("- 家賃平均5萬3135日圓", "家賃の平均は5万3135円です", "ja")[1] == []
    assert mna.missing_numbers("- 月薪 53,133日圓", "平均は5万3133円", "ja")[1] == []
    assert mna.prenorm("5萬300、5萬3千、2萬 人") == "50300、5萬3千、2萬 人"          # 後面接千／萬不換


def test_audit_and_language_from_fixture(tmp_path):
    _wj(tmp_path / "bt_ko_suite" / "e2e_a.json", {"fixture": "meeting_10min", "summary": "- 預算 500萬", "transcript": "預算兩百萬"})
    _wj(tmp_path / "x" / "e2e_b.json", {"fixture": "meeting_en_short", "summary": "- 30 seats", "transcript": "thirty seats"})
    (tmp_path / "x" / "e2e_bad.json").write_text("not json", encoding="utf-8")
    res = mna.audit([str(tmp_path)])
    assert res["by_lang"]["zh"]["missing"] == 1 and res["by_lang"]["en"]["missing"] == 0
    assert res["skipped"] == 1
    assert mna.main([str(tmp_path)]) == 0


def test_unsupported_language_filename_skipped(tmp_path):
    """e2e_vi.json／e2e_nl.json：檔名寫明是沒有數字統一的語系，不照中文算 (12-20 .228 越南文「1.000」被列成多編)；
    e2e_mix9.json 這類不是語系碼的照舊當中文。"""
    _wj(tmp_path / "foreign" / "vi" / "e2e_vi.json", {"summary": "- Ngân sách 1.000 triệu", "transcript": "ngân sách một nghìn triệu"})
    _wj(tmp_path / "foreign" / "nl" / "e2e_nl.json", {"summary": "- 1000 euro", "transcript": "duizend euro"})
    _wj(tmp_path / "acoustic" / "e2e_mix9.json", {"summary": "- 預算 500萬", "transcript": "預算兩百萬"})
    res = mna.audit([str(tmp_path)])
    assert res["skipped_reasons"].get("no_num_norm_lang") == 2
    assert res["by_lang"]["unknown"]["missing"] == 1


def test_english_number_words_inside_foreign_transcript():
    # Whisper 阿拉伯文稿夾英文：「تصل إلى 12 million」對紀要「12 million」
    assert mna.missing_numbers("- Goal: 12 million dollars", "قد تصل إلى 12 million دولار", "ar")[1] == []


def test_month_names_in_foreign_transcript():
    # 12-20：阿拉伯文會議的中文紀要寫「9月2日」，逐字稿是「الثاني من سبتمبر」→ 9 不該列成多編
    tr = "هناك دورة في الثاني من سبتمبر، يرجى إرسال الأسماء قبل يوم الخميس. التحديث في 15 مارس"
    assert mna.missing_numbers("- 教育訓練：9月2日開課\n- 韌體：3月15日上線", tr, "ar")[1] == []
    # 「週四前」被推算成「4月1日前」：4、1 逐字稿沒有，照樣列出
    assert mna.missing_numbers("- 名單 4月1日前寄", tr, "ar")[1] == ["1", "4"]
    assert mna.missing_numbers("- 培訓 9月2日", "curso el 2 de septiembre", "es")[1] == []
    assert mna.missing_numbers("- 培訓 9月2日", "formation le 2 septembre", "fr")[1] == []
    assert mna.missing_numbers("- latihan 2/9", "latihan pada 2 September", "ms")[1] == []


def test_month_names_whole_word_only():
    assert mna.month_numbers("le 15 mars", "fr") == {"3"}
    assert mna.month_numbers("Il est à mars", "fr") == set()       # mars 也是一般字 (火星)：要緊接數字才算 (P228 低3)
    assert mna.month_numbers("marsupial", "fr") == set()          # 字的一部分不算
    assert mna.month_numbers("komputer Macbook", "ms") == set()
    assert mna.month_numbers("in May we meet", "en") == set()     # 英文不收 (May／March 是一般字)
    assert mna.month_numbers("سبتمبر", "zh") == set()             # 沒有對照表的語系


@pytest.mark.parametrize("lang,text,expect", [
    ("fr", "on lance en mars", {"3"}), ("fr", "fin mai au plus tard", {"5"}), ("fr", "à la mi-mars", {"3"}),
    ("fr", "le robot Mars est arrivé", set()), ("fr", "mais il est là", set()),
    ("ms", "pada bulan Mac", {"3"}), ("ms", "awal Jun", {"6"}), ("ms", "semak alamat MAC peranti", set()),
    ("ms", "Encik Jun akan hantar", set()),
    ("es", "empezamos en mayo", {"5"}), ("es", "pan con salsa mayo", set()),
    ("ar", "في مارس", {"3"}), ("ar", "مارس الرياضة كل يوم", set()),
], ids=["fr_en", "fr_fin", "fr_mi", "fr_robot", "fr_mais", "ms_bulan", "ms_awal", "ms_mac_addr", "ms_name",
        "es_en", "es_salsa", "ar_fi", "ar_verb"])
def test_ambiguous_month_names_need_number_or_month_word(lang, text, expect):
    """12-21 P228 低3：也是一般字的月份名稱 (mars／mai／Mac／Jun／mayo／مارس) 要緊接數字或前面是月份用語才算。"""
    assert mna.month_numbers(text, lang) == expect

