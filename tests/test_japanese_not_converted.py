"""日文不做簡轉繁 (2026-11-30)。需要 OpenCC 的測試沒裝就略過。"""
import pytest

import summary_utils as s

JAPANESE = ["各国に対して同じようにロシアの事業を接収する。", "親会社の所有者に帰属する部分で直近で。",
            "将来的に営業利益が25%ぐらい減ってしまう可能性があります。", "喫煙者が減ると同時に値上げができる。",
            "台風の影響で都内の会社は休みになりました。", "2024年の全國平均家賃は 5萬3135円。"]
CHINESE = ["这个软件的内存问题下周解决。", "台风来了，会议改期。", "他说ありがとう然后我们开会讨论下个季度的预算问题。", "我们喜欢ポケモン这个游戏。"]


def _mark(text):
    return "<" + text + ">"


@pytest.mark.parametrize("text", JAPANESE)
def test_japanese_is_passed_through(text):
    assert s.convert_keeping_japanese(text, _mark) == text


@pytest.mark.parametrize("text", CHINESE)
def test_chinese_is_still_converted(text):
    assert s.convert_keeping_japanese(text, _mark).startswith("<")


def test_text_without_hiragana_is_converted_in_one_call():
    seen = []
    s.convert_keeping_japanese("第一个议题。第二个议题！", lambda t: seen.append(t) or t)
    assert seen == ["第一个议题。第二个议题！"]


def test_mixed_text_converts_only_chinese_sentences():
    text = "好的我们先讨论这个供应商的交货时间问题和预算。将来的な話をします。接下来是下一个议题的内容和负责人安排。"
    out = s.convert_keeping_japanese(text, _mark)
    assert "将来的な話をします" in out and "<将来的な話をします" not in out
    assert out.count("<") >= 2


def test_to_taiwan_traditional_keeps_japanese_forms():
    pytest.importorskip("opencc")
    for text in JAPANESE:
        assert s.to_taiwan_traditional(text) == text
    assert s.to_taiwan_traditional("软件") == "軟體"


def test_whisper_postprocess_keeps_japanese():
    from hailo_whisper import engine
    assert "喫煙者" in engine.postprocess_transcript("喫煙者が減ると同時に値上げができる。")
    assert engine.postprocess_transcript("将来会社", "ja") == "将来会社"
