"""P70：審 5cc86de／b7df890 找到的改錯 (Mac，未用真實資料驗證)。每項附原 commit 的真實例子，確認照樣修。"""
import pytest

import summary_utils as su

MD = "## 待辦\n| 事項 | 負責人 | 時間 |\n|---|---|---|\n{}"


def _rows(rows, tr):
    out = su._fix_en_weekday_due(MD.format("\n".join(rows)), tr)
    return [l for l in out.splitlines() if l.startswith("| ") and "事項" not in l]


# ---------- b7df890：負責人那句的星期要是期限 (前後有 by／before／antes del／までに…) 才換 ----------
@pytest.mark.parametrize("rows,tr", [
    (["| Send the report | Mary | Fri |"], "Mary is out of office on Monday. Mary will send the report to the client."),
    (["| Send the report | Mary | Fri |"], "John will call Mary on Tuesday about the order."),         # 別人的事
    (["| Send the report | Mary | Fri |"], "Mary will send the report to Domingo."),                  # 人名 Domingo
    (["| Send the report | Domingo | Fri |"], "Domingo will send the report next week."),
    (["| Book the hall | Mary | Fri |"], "Mary will book the hall at the Sunday School building."),
])
def test_weekday_not_a_deadline_not_used(rows, tr):
    assert _rows(rows, tr) == rows


@pytest.mark.parametrize("tr,want", [
    ("Los nombres van a Mary antes del jueves.", "Thursday"),                    # b7df890 真實例子
    ("Mary will send the report by Monday.", "Monday"),
    ("Mary envoie le rapport avant mardi.", "Tuesday"),
    ("Mary schickt den Bericht bis Mittwoch.", "Wednesday"),
    ("A Mary envia o relatório até segunda-feira.", "Monday"),
    ("Mary akan mengirim laporan sebelum hari Senin.", "Monday"),
    ("Mary は木曜日までに報告を送ります。", "Thursday"),
    ("Mary 週三前交報告。", "Wednesday"),
    ("Mary will send the report before next Tuesday.", "Tuesday"),
    # 弱期限用語 on：負責人是主詞＋will／to 才算 (fixture en_long「Tom will … report back on Friday」重放抓到)
    ("Mary will confirm with the supplier and report back on Thursday.", "Thursday"),
    ("Mary needs to send the report on Wednesday.", "Wednesday"),
])
def test_deadline_weekday_still_fixed(tr, want):
    assert _rows(["| Send the report | Mary | Sat |"], tr) == [f"| Send the report | Mary | {want} |"]


# ---------- 5cc86de：句首的 so／then 只在是連接詞時拿 ----------
@pytest.mark.parametrize("recap,want", [
    ("So far we have hired three engineers for the firmware team.", "- So far we have hired three engineers for the firmware team"),
    ("So many customers asked for the discount this week.", "- So many customers asked for the discount this week"),
    ("Then the training budget stays at 450,000.", "- Then the training budget stays at 450,000"),
])
def test_adverb_so_then_kept(recap, want):
    assert su._recap_notes_en(recap, topics=("Firmware update", "Customer order", "Training")) == want


@pytest.mark.parametrize("recap,want", [
    ("And Kevin owns the testing.", "- Kevin owns the testing"),                          # 5cc86de 真實例子
    ("So, Kevin will run the tests by Friday.", "- Kevin will run the tests by Friday"),
    ("Then we decided to release the fix on March 15th.", "- we decided to release the fix on March 15th"),
    ("But the budget was not approved this time.", "- the budget was not approved this time"),
])
def test_conjunction_still_removed(recap, want):
    assert su._recap_notes_en(recap, topics=("Firmware update",)) == want


@pytest.mark.parametrize("recap", ["So, to wrap up. Firmware: we decided to release the fix on March 15th.",
                                   "So to sum up, Firmware: we decided to release the fix on March 15th."])
def test_recap_filler_so_still_removed(recap):
    assert su._recap_notes_en(recap, topics=("Firmware update",)) == "- Firmware: we decided to release the fix on March 15th"
