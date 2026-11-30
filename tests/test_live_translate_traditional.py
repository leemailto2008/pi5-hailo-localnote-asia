# -*- coding: utf-8 -*-
"""即時翻譯的中文譯文：含簡體字才逐字轉繁，已是繁體的句子不動 (PC 沒有 OpenCC，用假轉換器)。"""
import summary_utils as su


class FakeCC:
    TABLE = str.maketrans("测试结果尚出来台后干周", "測試結果尚出來臺後幹週")

    def convert(self, text):
        return text.translate(self.TABLE)


def test_simplified_sentence_is_converted(monkeypatch):
    monkeypatch.setattr(su, "_CC_CHARS", FakeCC())
    assert su.simplified_chars_to_traditional("测试的结果尚未出来。") == "測試的結果尚未出來。"


def test_traditional_sentence_with_shared_chars_is_untouched(monkeypatch):
    monkeypatch.setattr(su, "_CC_CHARS", FakeCC())
    for text in ("台灣的皇后不受干擾。", "我們支持行政程序，下周再談。"):
        assert su.simplified_chars_to_traditional(text) == text


def test_japanese_and_empty_are_untouched(monkeypatch):
    monkeypatch.setattr(su, "_CC_CHARS", FakeCC())
    assert su.simplified_chars_to_traditional("テストの結果はまだ出来ていません。") == "テストの結果はまだ出来ていません。"
    assert su.simplified_chars_to_traditional("") == ""


def test_without_opencc_returns_input(monkeypatch):
    monkeypatch.setattr(su, "_CC_CHARS", False)
    assert su.simplified_chars_to_traditional("测试") == "测试"
