"""紀要裡逐字稿沒講過的大陸用語換回逐字稿的台灣用語 (12-07：60 分 wh60 B／C「質量異常」讓議題「品質」沒算到)。"""
from summary_utils import prefer_transcript_terms


def test_mainland_term_replaced_when_transcript_uses_taiwan_term():
    md = "## 摘要\n- 質量異常：上月螢幕亮點，不良率1%\n- 營銷活動：3月21日新竹展覽"
    tr = "第十個議題是品質異常，上個月……第十一個議題是行銷活動，三月二十一日在新竹有展覽"
    assert prefer_transcript_terms(md, tr) == "## 摘要\n- 品質異常：上月螢幕亮點，不良率1%\n- 行銷活動：3月21日新竹展覽"


def test_kept_when_transcript_says_it_or_has_no_taiwan_term():
    md = "## 摘要\n- 質量：樣品質量 2 公斤"
    assert prefer_transcript_terms(md, "這批樣品的質量是兩公斤，品質沒問題") == md   # 逐字稿真的講質量 (物理質量)
    assert prefer_transcript_terms(md, "這批樣品兩公斤") == md                        # 逐字稿沒有台灣寫法：不猜
    assert prefer_transcript_terms("", "品質") == "" and prefer_transcript_terms(md, "") == md
