"""紀要摘要／決議條目「X方面，決議試／室／市／師」(STT 把「是」聽成同音字、抄進紀要) 定稿時改回「決議是」
(12-20，summary_utils.fix_decision_shi，和逐字稿共用 zh_text.DECISION_SHI_RE；第二版要看「X方面」前文、排除常見真詞)。"""
import importlib
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "code_dispatcher"))
import summary_utils as su  # noqa: E402


def test_fixed():
    md = ("## 摘要\n- 供應商方面，決議試替代料持續驗證\n\n## 決議\n- 出差方面，決議室李協理出差新加坡\n- 庫存方面，決議市下一批月底到\n"
          "- 韌體方面，決議師韌體修正版上線")
    out = su.fix_decision_shi(md)
    assert "決議是替代料" in out and "決議是李協理" in out and "決議是下一批" in out and "決議是韌體修正版" in out


def test_real_words_kept():
    md = ("## 摘要\n- 決議試行三個月\n- 營運方面，決議試營運三個月\n- 行銷方面，決議市場調查延後\n- 培訓方面，決議師資外聘\n"
          "- 成本方面，決議試算後再談\n- 決議事項：無\n- 決議實體代表持續驗證\n- 決議市韌體\n\n"
          "## 待辦\n| 出差方面，決議室李協理 | 李協理 | 週五 |\n\n## 決議\n- 無")
    assert su.fix_decision_shi(md) == md      # 真詞、沒有「X方面」前文、表格都不動


def test_runs_in_post_process():
    mm = importlib.import_module("meeting_minutes")
    md = "## 摘要\n- 供應商：替代料驗證\n\n## 待辦\n| 事項 | 負責人 | 時間 |\n|---|---|---|\n\n## 決議\n- 供應商方面，決議試替代料持續驗證"
    out = mm.post_process_minutes(md, "供應商方面，決議試替代料持續驗證。")
    assert "決議是替代料持續驗證" in out
