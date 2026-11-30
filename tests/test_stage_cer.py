"""tools/e2e/stage_cer.py：改對／改壞字數的計算。需要 cn2an、rapidfuzz (沒裝就略過)。"""
import os
import sys

import pytest

pytest.importorskip("cn2an")
pytest.importorskip("rapidfuzz")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools", "e2e"))

import stage_cer  # noqa: E402


def test_compare_counts_fixed_and_broken():
    r = stage_cer.compare("請劉課長確認庫存", "請劉科長確認庫存", "請劉課長確認酷存")
    assert (r["fixed"], r["broken"], r["ins_delta"]) == (1, 1, 0)
    assert "課" in r["fixed_examples"][0]["after"]
    assert "酷" in r["broken_examples"][0]["after"]


def test_compare_counts_inserted_chars_separately():
    r = stage_cer.compare("下週一回覆客戶", "下週一回覆客戶", "下週一回覆客戶客戶")
    assert (r["fixed"], r["broken"], r["ins_delta"]) == (0, 0, 2)


def test_compare_ignores_number_writing_and_punctuation():
    r = stage_cer.compare("十月十一日，一千五百台", "10月11日1500台", "10月11日，1500台。")
    assert (r["fixed"], r["broken"], r["ins_delta"]) == (0, 0, 0)
    assert r["broken_examples"] == []


def test_net_change_matches_edit_distance():
    from rapidfuzz.distance import Levenshtein
    ref, a, b = "供應商交期延到下週三", "公應商交期嚴到下週", "供應商交其延到下週三喔"
    r = stage_cer.compare(ref, a, b)
    n = stage_cer.scoring.num_norm
    assert r["broken"] - r["fixed"] + r["ins_delta"] == Levenshtein.distance(n(ref), n(b)) - Levenshtein.distance(n(ref), n(a))
