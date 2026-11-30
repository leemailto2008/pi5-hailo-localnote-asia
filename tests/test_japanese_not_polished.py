"""修同音字不改日文 (2026-11-30)：.228 實測 MacBERT 會後快修把日文漢字改成繁體寫法。"""
import pytest

import summary_utils as s
import transcript_polish as tp

JA = "決して歓迎できるものではありません。社会保険料が差し引かれて、実際の手取りは。電気、ガス、水道といった料金。"
CHANGED = JA.replace("歓", "歡").replace("険", "險").replace("実", "實").replace("気", "氣")


@pytest.mark.parametrize("positional", [True, False])
def test_japanese_sentences_are_left_alone(positional):
    pytest.importorskip("pypinyin")
    out, stats = tp.accept_homophone_edits(JA, CHANGED, positional=positional)
    assert out == JA and stats["accepted"] == 0


def test_chinese_sentence_next_to_japanese_is_still_fixed():
    pytest.importorskip("pypinyin")
    src = "決して歓迎できるものではありません。我们请李协里确认。"
    dst = "決して歡迎できるものではありません。我们请李协理确认。"
    assert tp.accept_homophone_edits(src, dst, positional=True)[0] == "決して歓迎できるものではありません。我们请李协理确认。"


def test_kana_less_fragment_in_japanese_text_is_protected():
    text = "電気とガスの料金が上がりました。全国平均家賃。"
    assert any(text[a:b] == "全国平均家賃" for a, b in s.japanese_spans(text))


def test_chinese_text_has_no_japanese_spans():
    assert s.japanese_spans("說話人1：請李協理確認日期。他說ありがとう然後我們開會討論下季預算。") == []
