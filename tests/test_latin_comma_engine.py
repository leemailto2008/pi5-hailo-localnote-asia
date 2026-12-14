"""12-15 pause-accent：引擎停頓雜訊規則 (_pause_noise) 對帶重音的拉丁字母後的「, 」也保留半形。
短片 (少於 20 個 ASCII 字母) 不會被 _ascii_punct_if_english 換回，原本留著「Là，c'est」。"""
import os
import sys

import pytest

_ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path[:0] = [_ROOT, os.path.join(_ROOT, "code_dispatcher")]
engine = pytest.importorskip("hailo_whisper.engine")


@pytest.mark.parametrize("raw, want", [
    ("Là, c'est bon.", "Là, c'est bon."),
    ("Sí, ¿vamos?", "Sí, ¿vamos?"),
    ("Oui, ça va.", "Oui, ça va."),
])
def test_accented_letter_keeps_halfwidth_comma(raw, want):
    assert engine.postprocess_transcript(raw, "fr") == want


@pytest.mark.parametrize("raw", ["我們, 今天開會", "好的, 我們開始"])
def test_cjk_still_fullwidth(raw):
    assert "，" in engine.postprocess_transcript(raw, None)


def test_non_letter_latin1_symbols_unchanged():
    """× ÷ 不是字母：照舊換成「，」。"""
    assert "，" in engine.postprocess_transcript("3 ×, 2 是", None)
