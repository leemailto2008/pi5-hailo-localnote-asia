"""提案 ③ 台／臺：台灣用字修正 (_taiwan_usage_fixes，_TW_FIXES 的「臺→台」) 補測日文／韓文／英文輸入 (12-22，規則：新文字規則要補測日韓英)。
直接測 _taiwan_usage_fixes (不經 OpenCC)，PC／Mac 沒裝 OpenCC 也能跑；完整路徑 (to_taiwan_traditional) 只在有 OpenCC 的 .228 才套用這一步。"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in (os.path.join(ROOT, "code_dispatcher"), os.path.join(ROOT, "telegram_agent"), ROOT):
    if p not in sys.path:
        sys.path.insert(0, p)

import summary_utils as su  # noqa: E402


def test_japanese_tai_uses_standard_shinjitai():
    # 日文常用字是「台」(臺是舊字體)：換成台是日文的標準寫法；本來就是台的不動
    assert su._taiwan_usage_fixes("台風が来るので臺の上に置きます。") == "台風が来るので台の上に置きます。"
    assert su._taiwan_usage_fixes("東京タワーは展望台があります") == "東京タワーは展望台があります"
    assert su._taiwan_usage_fixes("台湾の工場で五百台を出荷します。") == "台湾の工場で五百台を出荷します。"


def test_korean_and_english_text_untouched_except_tai():
    # 韓文、英文沒有「臺」就一字不動；夾在裡面的中文地名照換
    for s in ("다음 주 목요일까지 보고서를 제출하겠습니다.", "We will ship 500 units to Taipei next week.",
              "Total is 3.28L, deadline Friday."):
        assert su._taiwan_usage_fixes(s) == s
    assert su._taiwan_usage_fixes("타이완 臺灣 여행") == "타이완 台灣 여행"
    assert su._taiwan_usage_fixes("Taiwan 臺北 meeting at 3pm") == "Taiwan 台北 meeting at 3pm"


def test_chinese_measure_words_and_place_names():
    for src, want in (("五百臺機器", "五百台機器"), ("臺灣大學", "台灣大學"), ("先簽60臺試單", "先簽60台試單"),
                      ("臺北、臺中、臺南", "台北、台中、台南")):
        assert su._taiwan_usage_fixes(src) == want


def test_idempotent():
    s = "臺灣的工廠 500臺；台風が来る；Taipei"
    once = su._taiwan_usage_fixes(s)
    assert su._taiwan_usage_fixes(once) == once and "臺" not in once
