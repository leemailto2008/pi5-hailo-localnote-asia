"""P71 fuzz 找到的英文待辦表問題 (不需要 hypothesis 的回歸測試)。"""
import pytest

import summary_utils as su

TR = "Please send your names to Mary by Thursday. Kevin owns the testing. Jan, Sun and Marc will join the review."


def _row(action, owner="-", due="Thursday", tr=TR):
    md = f"## 待辦\n| 事項 | 負責人 | 時間 |\n|---|---|---|\n| {action} | {owner} | {due} |"
    return su.ground_todo_table(md, tr).splitlines()[-1]


@pytest.mark.parametrize("action", [
    "Please send your names to Mary by Thursd",      # fuzz 最小反例：截斷的星期被當成負責人「Thursd」
    "Please send your names to Mary by Thurs",
    "Send the test plan by Wedn",
    "Send the test plan by Sept",
])
def test_truncated_date_word_not_owner(action):
    out = _row(action)
    owner = out.strip("|").split("|")[1].strip()
    assert owner == "-", out


@pytest.mark.parametrize("action,owner", [
    ("Confirm firmware testing by Kevin", "Kevin"),      # 原本的用意 (11-03 英文 e2e) 照樣取
    ("Review the slides by Jan", "Jan"),                  # 跟月份縮寫同形的人名照樣取
    ("Review the slides by Sun", "Sun"),
    ("Review the slides by Marc", "Marc"),                # 法文人名，同時是 march 的前綴 (PC 12-04)
])
def test_real_names_after_by_still_taken(action, owner):
    out = _row(action, due="-")
    assert out.strip("|").split("|")[1].strip() == owner, out
