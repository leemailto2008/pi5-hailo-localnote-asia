"""中文辨識稿「待辦事項市／X方面，決議試室市師／，負責人事＋人名職稱」的「是」(12-20，zh_text.zh_marker_shi；接在 fix_for_language)。
第二版要看前後文：第一版只用排除表，「待辦事項市值評估」「決議試算成本」「決議試營運」都會改錯。"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "code_dispatcher"))
import zh_text  # noqa: E402
from yue_colloquial import fix_for_language  # noqa: E402


def test_fixed():
    f = zh_text.zh_marker_shi
    assert f("待辦事項市李協理週會報告") == "待辦事項是李協理週會報告"
    assert f("。待辦事項市各部門週三前把名單交給我") == "。待辦事項是各部門週三前把名單交給我"
    assert f("供應商方面，決議試替代料持續驗證") == "供應商方面，決議是替代料持續驗證"
    assert f("出差方面，決議室李協理出差新加坡") == "出差方面，決議是李協理出差新加坡"
    assert f("庫存方面決議市下一批月底到") == "庫存方面決議是下一批月底到"
    assert f("韌體方面，決議師韌體修正版上線") == "韌體方面，決議是韌體修正版上線"
    assert f("全員複訓，負責人事許經理，第11個議題") == "全員複訓，負責人是許經理，第11個議題"
    assert f("負責人事黃專員") == "負責人是黃專員"


def test_real_words_kept():
    f = zh_text.zh_marker_shi
    for t in ("待辦事項市場調查由王經理負責", "待辦事項市政府來函", "待辦事項市值評估", "待辦事項市價調整", "待辦事項市佔率報告",
              "待辦事項市集活動", "決議試行三個月", "決議試算成本", "決議試營運三個月", "營運方面，決議試營運三個月",
              "行銷方面，決議市場調查延後", "培訓方面，決議師資外聘", "決議試產", "決議市韌體",   # 沒有「X方面」前文的決議不改
              "決議事項如下", "王經理負責人事部的招募", "負責人事的王經理", "林主任負責人事",
              "王經理負責人事許經理負責財務", "決議室", "今天沒有決議", ""):
        assert f(t) == t, t


def test_via_fix_for_language():
    assert fix_for_language("待辦事項市李協理安排回歸測試", "zh") == "待辦事項是李協理安排回歸測試"
    assert fix_for_language("待辦事項市李協理安排回歸測試", "auto") == "待辦事項是李協理安排回歸測試"
    assert fix_for_language("待辦事項市李協理安排回歸測試", "en") == "待辦事項市李協理安排回歸測試"   # 語系明確不是中文不動
    assert fix_for_language("供應商方面，決議試替代料", "ja") == "供應商方面，決議試替代料"
