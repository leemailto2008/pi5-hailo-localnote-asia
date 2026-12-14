"""Whisper 馬來文片尾幻覺「Terima kasih kerana menonton!」(12-14，FLEURS 馬來文 80 句 2 處、參考稿 0)：
同英文片尾字樣的規則，只在句尾或自己一句的開頭才拿 (hailo_whisper.engine.strip_outro)。"""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from hailo_whisper.engine import strip_outro  # noqa: E402


@pytest.mark.parametrize("raw, want", [
    # .228 FLEURS 馬來文 Whisper-Medium (ms 用 id 解) 實例
    ("pernah menonton film National Treasure, Terima kasih kerana menonton!", "pernah menonton film National Treasure,"),
    ("ra berkesan merentas sedang diperlukan, Terima kasih kerana menonton!", "ra berkesan merentas sedang diperlukan,"),
    ("Terima kasih kerana menonton. Kita sambung minggu depan.", "Kita sambung minggu depan."),
    ("Terima kasih karena menonton!", ""),
])
def test_strips_malay_outro(raw, want):
    assert strip_outro(raw) == want


@pytest.mark.parametrize("text", [
    "Terima kasih kerana menonton video ini, semua.",          # 後面還有話 (不是句尾)
    "Saya kata terima kasih kerana menonton Netflix bersama.",  # 句中，後面接大寫專有名詞
    "Terima kasih kerana hadir.",
    "Terima kasih semua.",
])
def test_keeps_real_speech(text):
    assert strip_outro(text) == text


def test_english_unchanged():
    assert strip_outro("We will meet again next week. Thanks for watching!") == "We will meet again next week."
    assert strip_outro("Thanks for watching the demo, everyone.") == "Thanks for watching the demo, everyone."
