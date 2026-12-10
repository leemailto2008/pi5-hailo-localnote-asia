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


def test_english_compare_uses_same_number_normalization_as_cer():
    """12-10 .228 en_long：S1 刪掉句尾重複「We have installed 8 warning lights」，CER 1.01 → 0.07%，但改對／改壞用中文的
    num_norm 對齊 (eight 對不上 8)，數字附近的對齊換位置，記成改壞 5。英文要先 en_num_norm，和 CER 欄同一套。"""
    ref = "Nobody was hurt. We have installed eight warning lights. The next topic is the budget."
    before = "Nobody was hurt. We have installed 8 warning lights. We have installed 8 warning lights The next topic is the budget."
    after = "Nobody was hurt. We have installed 8 warning lights. The next topic is the budget."
    r = stage_cer.compare(ref, before, after, spaced=True)
    assert (r["fixed"], r["broken"]) == (0, 0)
    assert r["ins_delta"] < 0                                   # 刪掉的重複算在多插字數
    assert stage_cer.compare(ref, after, after, spaced=True)["broken"] == 0
    assert stage_cer.compare(ref, after, after.replace("8", "9"), spaced=True)["broken"] == 1   # 數字本身錯了照算


def test_english_words_and_wer_are_case_insensitive_word_level():
    """12-04：英文等用空白分字的語言照單字算 WER (同事量的英文 WER)，大小寫、標點不算錯，縮寫算一個字。"""
    assert stage_cer.words("Okay, let's start. The FIRST topic: 30 seats!", spaced=True) == \
        ["okay", "let's", "start", "the", "1", "topic", "30", "seats"]   # 序數也統一成數字 (en_num_norm)
    assert stage_cer.wer_num("The first topic is training.", "the first topic is training", spaced=True) == 0
    assert stage_cer.wer_num("The first topic is training.", "the first topic is the training", spaced=True) == 0.2
    assert "zh" in stage_cer.NO_SPACE_LANGS and "en" not in stage_cer.NO_SPACE_LANGS


def test_english_wer_num_ignores_number_writing():
    """12-04 .228 en_long：WER 5.65% 裡 36/41 錯字是數字寫法 (eight／8、15th／15、percent／%、800 thousand dollars／800,000)。"""
    ref = "We installed eight warning lights by August 15th, a 6 percent discount, 800 thousand dollars, twenty-two people."
    hyp = "We installed 8 warning lights by August 15, a 6% discount, $800,000, 22 people."
    assert stage_cer.wer_num(ref, hyp, spaced=True) == 0
    assert stage_cer.wer_num("He was the second speaker.", "He was the 2nd speaker.", spaced=True) == 0
    assert stage_cer.wer_num("eight lights", "nine lights", spaced=True) == 0.5      # 數字本身錯了照算


def test_english_raw_and_normalized_wer_both_reported(tmp_path):
    """12-04：英文 WER 原始與數字寫法統一後兩個都報 (stage_cer 的 wer_raw、en_wer.py)，同事的量法才可比。"""
    ref = "We installed eight lights by August 15th."
    hyp = "We installed 8 lights by August 15."
    assert stage_cer.wer_num(ref, hyp, spaced=True) == 0
    assert stage_cer.wer_num(ref, hyp, spaced=True, numnorm=False) == round(2 / 7, 4)
    import en_wer
    (tmp_path / "r.txt").write_text(ref, encoding="utf-8")
    (tmp_path / "h.txt").write_text(hyp, encoding="utf-8")
    assert en_wer.main([str(tmp_path / "r.txt"), str(tmp_path / "h.txt"), "--top", "3"]) == 0


def test_stage_builder_picks_engine_from_slices():
    """12-07：Qwen3-ASR 即時稿的片帶 qraw (模型原始輸出)；有 qraw 就用 qwen_stages，Whisper、SenseVoice 照舊。"""
    sv = [{"s": 0, "n": 10, "src": "sv", "text": "好"}]
    wh = [{"s": 0, "n": 10, "src": "other", "wtext": "好", "wraw": "好"}]
    qw = [{"s": 0, "n": 10, "src": "other", "eng": "qwen06", "wtext": "軟體", "qraw": "软件"}]
    assert stage_cer.stage_builder(sv) is stage_cer.sv_stages and stage_cer.stage_builder(wh) is stage_cer.whisper_stages and stage_cer.stage_builder(qw) is stage_cer.qwen_stages
    assert stage_cer.stage_builder(qw + wh) is stage_cer.qwen_stages          # Qwen3-ASR 場次裡有一片失敗改走 Whisper


def test_qwen_stages_s0_is_raw_and_counts_missing(monkeypatch):
    pytest.importorskip("opencc")
    slices = [{"s": 0, "n": 10, "eng": "qwen06", "wtext": "好，我們開始。", "qraw": "好，我们开始。"},
              {"s": 10, "n": 10, "src": "other"},                                   # 能量快篩略過的靜音片
              {"s": 20, "n": 10, "wtext": "退到 Whisper 的片", "wraw": "退到 Whisper 的片"},   # Qwen3-ASR 失敗的片：沒有 qraw
              {"s": 30, "n": 10, "eng": "qwen06", "wtext": "", "qraw": ""}]          # 沒人講話：空字串
    stages, missing = stage_cer.qwen_stages(slices, [])
    assert stages["S0"] == "好，我们开始。" and "我們開始" in stages["S1"] and missing == 1
