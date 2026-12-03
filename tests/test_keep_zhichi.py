# -*- coding: utf-8 -*-
"""簡轉繁保留「支持」，只有「技術支持」換成「技術支援」(PC 沒有 OpenCC，用假轉換器)。"""
import summary_utils as su


class FakeCC:
    def convert(self, text):
        return text.replace("术", "術").replace("议", "議").replace("支持", "支援")


def test_support_word_is_kept(monkeypatch):
    monkeypatch.setattr(su, "_CC", FakeCC())
    assert su.to_taiwan_traditional("我支持这个提议，请支持。") == "我支持这个提議，请支持。"


def test_tech_support_is_still_converted(monkeypatch):
    monkeypatch.setattr(su, "_CC", FakeCC())
    assert su.to_taiwan_traditional("技术支持与技術支持") == "技術支援与技術支援"


def test_existing_support_word_unchanged(monkeypatch):
    monkeypatch.setattr(su, "_CC", FakeCC())
    assert su.to_taiwan_traditional("需要支援") == "需要支援"


class FakeTwpCC:
    """模擬 s2twp 的台灣用語轉換 (12-03 .228 實測：繁體輸入也會換)。"""
    def convert(self, text):
        for a, b in (("声明", "宣告"), ("聲明", "宣告"), ("项目", "專案"), ("項目", "專案"), ("通过", "透過"), ("通過", "透過"),
                     ("程序", "程式"), ("总统", "總統"), ("比赛", "比賽"), ("发表了", "發表了"), ("法律", "法律")):
            text = text.replace(a, b)
        return text


def test_taiwan_words_said_are_kept(monkeypatch):
    """12-03 FLEURS 中文：「發表了聲明→宣告」「比賽項目→專案」「通過了法案→透過」「法律程序→程式」都是改錯。"""
    monkeypatch.setattr(su, "_CC", FakeTwpCC())
    assert su.to_taiwan_traditional("总统发表了声明") == "總統發表了聲明"
    assert su.to_taiwan_traditional("比赛项目有三个") == "比賽項目有三个"
    assert su.to_taiwan_traditional("通過了法案，法律程序") == "通過了法案，法律程序"
    assert su.to_taiwan_traditional("通过") == "通過"
