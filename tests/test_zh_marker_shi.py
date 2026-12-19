"""中文辨識稿「待辦事項市／決議試室市師／負責人事＋人名職稱」的「是」(12-20，zh_text.zh_marker_shi；接在 fix_for_language)。"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "code_dispatcher"))
import zh_text  # noqa: E402
from yue_colloquial import fix_for_language  # noqa: E402


def test_fixed():
    f = zh_text.zh_marker_shi
    assert f("待辦事項市李協理週會報告") == "待辦事項是李協理週會報告"
    assert f("供應商方面，決議試替代料持續驗證") == "供應商方面，決議是替代料持續驗證"
    assert f("決議室李協理出差新加坡，決議市下週再談，決議師韌體修正版上線") == "決議是李協理出差新加坡，決議是下週再談，決議是韌體修正版上線"
    assert f("負責人事許經理，第11個議題") == "負責人是許經理，第11個議題"
    assert f("負責人事黃專員") == "負責人是黃專員"


def test_real_words_kept():
    f = zh_text.zh_marker_shi
    for t in ("待辦事項市場調查由王經理負責", "待辦事項市政府來函", "決議試行三個月", "決議試辦新制度", "決議試用新供應商",
              "決議試驗新材料", "決議試點兩個廠", "決議事項如下", "決議事宜", "王經理負責人事部的招募", "負責人事的王經理",
              "林主任負責人事", "決議室", "今天沒有決議", ""):
        assert f(t) == t, t


def test_via_fix_for_language():
    assert fix_for_language("待辦事項市李協理安排回歸測試", "zh") == "待辦事項是李協理安排回歸測試"
    assert fix_for_language("待辦事項市李協理安排回歸測試", "auto") == "待辦事項是李協理安排回歸測試"
    assert fix_for_language("待辦事項市李協理安排回歸測試", "en") == "待辦事項市李協理安排回歸測試"   # 語系明確不是中文不動
    assert fix_for_language("決議試替代料", "ja") == "決議試替代料"
