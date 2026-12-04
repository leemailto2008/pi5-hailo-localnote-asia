"""P100 fuzz 找到的問題 (不需要 hypothesis 的回歸測試)。
localize_minutes／to_internal_sections 的「\\s*$」(re.M) 連換行一起吃掉：英文紀要「- None」後面的空行、標題後面的空行不見，
換過去再換回來也回不到原樣。修法只把那幾個「\\s*$」改成只吃行內空白；每個修法 3 個以上不該動的真話。"""
import pytest

import summary_utils as su

INTERNAL = "## 摘要\n- 無\n\n## 待辦\n| 事項 | 負責人 | 時間 |\n|---|---|---|\n| 無 | - | - |\n\n## 決議\n- 無"
ENGLISH = "## Summary\n- None\n\n## Action Items\n| Item | Owner | Due |\n|---|---|---|\n| None | - | - |\n\n## Decisions\n- None"


# ---------- 要修的：空行不見 ----------
def test_localize_keeps_blank_line_after_placeholder():
    assert su.localize_minutes(INTERNAL, "en") == ENGLISH


def test_localize_keeps_blank_line_after_heading():
    md = "## 摘要\n\n- 訓練名額 30 人\n\n## 決議\n\n- 無"
    assert su.localize_minutes(md, "en") == "## Summary\n\n- 訓練名額 30 人\n\n## Decisions\n\n- None"


def test_to_internal_keeps_blank_line_after_none():
    assert su.to_internal_sections(ENGLISH) == INTERNAL


def test_to_internal_keeps_blank_lines_around_heading():
    assert su.to_internal_sections("- x\n\n## Summary\n\n- y\n\n## Decisions\n\n- None") == "- x\n\n## 摘要\n\n- y\n\n## 決議\n\n- 無"


@pytest.mark.parametrize("src,want", [                           # 標題的各種寫法照舊認
    ("  ## **Key Takeaways**:  \n- x", "## 摘要\n- x"),
    ("### Action Items\n| Task | Owner | Deadline |\n|---|---|---|", "## 待辦\n| 事項 | 負責人 | 時間 |\n|---|---|---|"),
    ("# decisions\r\n- none\r\n", "## 決議\r\n- 無\r\n"),
])
def test_to_internal_heading_forms_still(src, want):
    assert su.to_internal_sections(src) == want


def test_missing_note_roundtrip():
    md = "## 摘要\n- 無\n\n## 決議\n- " + su.SECTION_MISSING_NOTE
    assert su.to_internal_sections(su.localize_minutes(md, "en")) == md


@pytest.mark.parametrize("src", [                                 # 不是那一整句：不動
    "## Decisions\n- Not generated yet: the vendor ran out of samples.",
    "## Summary\n- (Not generated: the model ran out of output length.)",
    "## 決議\n- " + "（模型輸出長度不足）",
])
def test_missing_note_only_exact_sentence(src):
    out = su.to_internal_sections(src)
    assert out.splitlines()[1] == src.splitlines()[1]


def test_roundtrip():
    assert su.to_internal_sections(su.localize_minutes(INTERNAL, "en")) == INTERNAL


# ---------- 不該動的 (照舊換、照舊不換) ----------
@pytest.mark.parametrize("src,want", [
    ("## 摘要  \n- 無  ", "## Summary\n- None  "),                # 標題行尾空白照舊收；佔位只換字、行尾空白留著 (換回來才回得去)
    ("## 決議\r\n- 無\r\n\r\n## 待辦\r\n", "## Decisions\r\n- None\r\n\r\n## Action Items\r\n"),   # CRLF：照換、不吃行
    ("- 無論如何要在週五前完成", "- 無論如何要在週五前完成"),        # 「無」開頭的真話
    ("## 摘要重點\n- 無人受傷", "## 摘要重點\n- 無人受傷"),          # 不是段落標題、不是佔位
])
def test_localize_still(src, want):
    assert su.localize_minutes(src, "en") == want


@pytest.mark.parametrize("src,want", [
    ("## Decisions\n- none.", "## 決議\n- 無"),                    # 小寫、句點照舊收
    ("## Decisions\n- N/A  ", "## 決議\n- 無  "),
    ("## Decisions\n- None of the units failed", "## 決議\n- None of the units failed"),   # 真話不動
    ("## Summary\n- Nonetheless the price is high", "## 摘要\n- Nonetheless the price is high"),
])
def test_to_internal_still(src, want):
    assert su.to_internal_sections(src) == want


def test_chinese_unchanged():
    assert su.localize_minutes(INTERNAL, "zh") is INTERNAL


def test_placeholder_trailing_space_roundtrip():
    md = "## 決議\n- 無 \n"
    assert su.to_internal_sections(su.localize_minutes(md, "en")) == md


# ---------- 沒補任何東西時原樣回傳 (連結尾換行) ----------
TR_NO_DECISION = "第一個議題是訓練。九月二日有一場課程，名額三十人。今天就到這裡，謝謝大家。"
TR_DECISION = "好，最後總結一下。訂單方面，決議是先簽五十台試單，待辦事項是林主任週二回覆。今天就到這裡，謝謝大家。"
BASE = "## 摘要\n- 訓練\n\n## 待辦\n| 事項 | 負責人 | 時間 |\n|---|---|---|\n| 無 | - | - |\n\n## 決議"


@pytest.mark.parametrize("md", [BASE, BASE + "\n- 無", BASE + "\n- 無\n\n", BASE + "\n- 無 \n"])
def test_fill_decisions_nothing_found_returns_input(md):
    assert su.fill_decisions_from_transcript(md, TR_NO_DECISION) == md


@pytest.mark.parametrize("md,want_tail", [                         # 不該動：有逐字稿的決議照補、已有決議照舊不動
    (BASE, "## 決議\n- 先簽五十台試單"),
    (BASE + "\n- 無", "## 決議\n- 先簽五十台試單"),
    (BASE + "\n- 無\n", "## 決議\n- 先簽五十台試單"),
    (BASE + "\n- 維持新報價", "## 決議\n- 維持新報價"),
])
def test_fill_decisions_still_fills(md, want_tail):
    assert su.fill_decisions_from_transcript(md, TR_DECISION).rstrip().endswith(want_tail)


def _fixture(name):
    import json
    import os
    p = os.path.join(os.path.dirname(__file__), "..", "tools", "e2e", "fixtures", f"meeting_{name}.json")
    with open(p, encoding="utf-8") as f:
        return " ".join(x[1] for x in json.load(f)["lines"])


TR_EN = _fixture("en_short")      # 結尾總結：Training: names go to Mary by Thursday. …
FULL = ("## 摘要\n- 訓練\n\n## 待辦\n| 事項 | 負責人 | 時間 |\n|---|---|---|\n| Send names | Mary | Thursday |\n\n## 決議\n- 無")


# 總結已經全部補進去的紀要 (再補一次不會多任何東西)
DONE_MD = su.merge_recap_into_minutes(FULL, TR_EN).rstrip()


@pytest.mark.parametrize("tail", ["", "\n", "\n\n", " \n", "\n\n\n"])
def test_merge_recap_nothing_added_returns_input(tail):
    assert "Customer order" in DONE_MD
    assert su.merge_recap_into_minutes(DONE_MD + tail, TR_EN) == DONE_MD + tail


@pytest.mark.parametrize("tail,end", [("", "- 無"), ("\n", "\n"), ("\n\n", "\n")])
def test_merge_recap_still_adds_and_normalises(tail, end):
    """不該動：有補東西時照舊補、結尾照舊整理成「有換行就一個」。"""
    md = FULL.replace("| Send names | Mary | Thursday |", "| 無 | - | - |") + tail
    out = su.merge_recap_into_minutes(md, TR_EN)
    assert "| Kevin |" in out and out != md
    assert out.endswith("\n") and not out.endswith("\n\n")
