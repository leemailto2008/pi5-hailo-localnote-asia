"""P72：摘要／決議條目寫錯星期時，用待辦表已對照逐字稿的期限只換那個星期詞 (預設開，PI5_SUMMARY_FIX_BULLET_WEEKDAY=0 關)。"""
import pytest

import summary_utils as su

TR_ES = ("Por favor, envíen sus nombres a Mary antes del jueves. John responderá al cliente antes del miércoles. "
         "Kevin hará al menos diez rondas de pruebas.")
TR_EN = "Please send your names to Mary by Thursday. John will reply to the customer by Wednesday."


def _md(bullets, rows, decisions=()):
    return ("## 摘要\n" + "\n".join("- " + b for b in bullets) + "\n\n## 決議\n" + ("\n".join("- " + d for d in decisions) or "- None")
            + "\n\n## 待辦\n| 事項 | 負責人 | 時間 |\n|---|---|---|\n" + "\n".join(rows))


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv("PI5_SUMMARY_FIX_BULLET_WEEKDAY", "1")


def _bullets(md):
    return [l for l in md.splitlines() if l.startswith("- ")]


def test_off_returns_input_unchanged(monkeypatch):
    monkeypatch.setenv("PI5_SUMMARY_FIX_BULLET_WEEKDAY", "0")
    md = _md(["Names due by Fri."], ["| Send names | Mary | Thursday |"])
    assert su.fix_summary_weekdays(md, TR_ES) is md


def test_default_on(monkeypatch):
    """12-04 PC 實錄 (.228 1,400 份改 4 份全對、改錯 0) 後改成預設開。"""
    monkeypatch.delenv("PI5_SUMMARY_FIX_BULLET_WEEKDAY", raising=False)
    md = _md(["Names due by Fri."], ["| Send names | Mary | Thursday |"])
    assert "- Names due by Thu." in su.fix_summary_weekdays(md, TR_ES)


@pytest.mark.parametrize("bullet,want", [
    ("Names due by Fri.", "Names due by Thu."),                         # es_short 真實例子
    ("Names due by Fri", "Names due by Thu"),
    ("Names to Mary by Friday.", "Names to Mary by Thursday."),
    ("Send names to Mary by FRIDAY", "Send names to Mary by THURSDAY"),
    ("Nombres a Mary antes del viernes.", "Nombres a Mary antes del jueves."),  # 原文語言
    ("Noms à Mary avant vendredi.", "Noms à Mary avant jeudi."),
])
def test_wrong_weekday_replaced_in_place(on, bullet, want):
    md = _md([bullet, "Kevin runs ten rounds of tests."], ["| Send names | Mary | Thursday |"])
    assert _bullets(su.fix_summary_weekdays(md, TR_ES))[0] == "- " + want


def test_decision_section_too(on):
    md = _md(["Training course next month."], ["| Reply to customer | John | Wednesday |"], ["John replies to the customer by Tue."])
    assert "- John replies to the customer by Wed." in su.fix_summary_weekdays(md, TR_ES)


@pytest.mark.parametrize("bullet,rows,tr", [
    ("Review moved from Friday to Monday.", ["| Send names | Mary | Thursday |"], TR_EN),          # 兩個星期 (改期)
    ("Names due by Fri.", ["| Send names | Mary | - |"], TR_ES),                                     # 待辦表期限是 -
    ("Names due by Fri.", ["| Send names | Mary | Saturday |"], TR_ES),                              # 待辦表的星期逐字稿沒講
    ("Budget review by Fri.", ["| Send names | Mary | Thursday |"], TR_ES),                          # 對不上同一件事
    ("Names go to Domingo by viernes.", ["| Send names | Mary | Thursday |"], TR_ES + " Domingo."),   # 只換真的星期？見下
    ("Names to Mary, then lunch at the Sunday School hall.", ["| Send names | Mary | Thursday |"], TR_EN),   # Sunday School
    ("Names due by Wed.", ["| Send names | Mary | Thursday |"], TR_EN),                              # Wednesday 逐字稿講過 (別的事)
    ("Mary: names due by Fri.", ["| Send names | Mary | Thursday |", "| Collect forms | Mary | Wednesday |"], TR_EN),  # 對上兩列、星期不同
])
def test_not_changed(on, bullet, rows, tr):
    md = _md([bullet], rows)
    if "Domingo" in bullet:
        # Domingo (人名) 不能換；真的星期 viernes 可以換成 jueves
        assert _bullets(su.fix_summary_weekdays(md, tr))[0] == "- Names go to Domingo by jueves."
    else:
        assert su.fix_summary_weekdays(md, tr) == md


def test_name_domingo_only(on):
    md = _md(["Names go to Domingo."], ["| Send names | Mary | Thursday |"])
    assert su.fix_summary_weekdays(md, TR_ES + " Domingo ayuda.") == md


def test_table_rows_untouched(on):
    md = _md(["Names due by Fri."], ["| Send names by Fri | Mary | Thursday |"])
    out = su.fix_summary_weekdays(md, TR_ES)
    assert "| Send names by Fri | Mary | Thursday |" in out


@pytest.mark.parametrize("bullet,want,tr", [
    ("Nomes para a Mary até sexta-feira.", "Nomes para a Mary até quinta-feira.", "Envie os nomes para a Mary até quinta-feira."),
    ("Nomes para a Mary até sábado.", "Nomes para a Mary até quinta-feira.", "Envie os nomes para a Mary até quinta-feira."),
    ("Mary 金曜までに名前を集める", "Mary 木曜までに名前を集める", "木曜日までにメアリーさん、Mary に名前を送ってください。"),
])
def test_other_languages(on, bullet, want, tr):
    md = _md([bullet], ["| Send names | Mary | Thursday |"])
    assert _bullets(su.fix_summary_weekdays(md, tr))[0] == "- " + want
