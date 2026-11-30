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
