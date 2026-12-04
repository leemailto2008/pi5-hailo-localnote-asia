"""P81（2026-12-04 localnote@mac）：hailo_whisper.engine.postprocess_transcript 的 hypothesis fuzz (語系 None／zh／en)。
性質：
  1. 冪等：做兩次結果相同。
  2. 不產生輸入沒有的數字或英文字 (OpenCC 繁簡轉換、標點、fix_meeting_terms 的國字／日期數字修正除外：
     比對前兩邊都做國字 → 阿拉伯數字)。
  3. drop_repeated_tail 只從句尾拿整句 (結果是原文的前 k 句；P81 起句尾連續重複一次收完)。
  4. 片尾字樣 (Thanks for watching、字幕提供／製作 by 某某、字幕君) 只拿句尾那段，不挖句子中間 (P65 反例)。
  5. 中英混雜。
素材：tools/e2e/fixtures 的真實台詞 (中文 3／5 分、en_short／en_long、es／fr／ja)、P65 反例與片尾字樣，加變形
(插入片尾字樣、重複句、特殊標記、停頓雜訊、全形數字)。
- 快速模式：每個性質 30 例、derandomize、不寫 .hypothesis/。PI5_FUZZ_SLOW=1：1,000 例 (PI5_FUZZ_EXAMPLES 可指定)。
- 沒裝 hypothesis 時整檔 skip。
"""
import json
import os
import re
import tempfile

import pytest

hypothesis = pytest.importorskip("hypothesis")
from hypothesis import HealthCheck, given, settings, strategies as st  # noqa: E402
from hypothesis.configuration import set_hypothesis_home_dir  # noqa: E402

set_hypothesis_home_dir(os.path.join(tempfile.gettempdir(), "pi5_localnote_hypothesis"))

from hailo_whisper import engine as eg  # noqa: E402
import transcript_translate as tt  # noqa: E402

SLOW = os.environ.get("PI5_FUZZ_SLOW", "").strip() == "1"
N = int(os.environ.get("PI5_FUZZ_EXAMPLES", "0") or 0) or (1000 if SLOW else 30)
CFG = settings(max_examples=N, deadline=None, derandomize=not SLOW, database=None,
               suppress_health_check=[HealthCheck.too_slow, HealthCheck.filter_too_much, HealthCheck.data_too_large])

FX = os.path.join(os.path.dirname(__file__), "..", "tools", "e2e", "fixtures")


def _lines(name):
    with open(os.path.join(FX, f"meeting_{name}.json"), encoding="utf-8") as f:
        d = json.load(f)
    if "segments" in d:
        return [l["text"] for s in d["segments"] for l in s["lines"]]
    return [l[1] if isinstance(l, list) else l["text"] for l in d["lines"]]


ZH = _lines("3min") + _lines("5min")
EN = _lines("en_short") + _lines("en_long")
OTHER = _lines("es_short") + _lines("fr_short") + _lines("ja_short")
MIXED = ["Kevin 負責 10 rounds 的回歸測試", "ERP系統上線 on March 15", "預算 450,000 元 approved by Mary", "這個 bug 下週一 fix"]
P65 = ["Thanks for watching the demo, everyone. Now the next topic.", "Thank you for watching our product video. Any questions?",
       "字幕製作的費用是三萬元。", "我們這週要完成字幕製作和配音。", "字幕提供的格式要用SRT。",
       "We need the report by the end of the month. Please send it by the end of the month."]
OUTROS_EN = [" Thanks for watching!", " Thank you for watching.", " Thanks so much for watching!"]
OUTROS_ZH = ["字幕提供 by 沈玥", "字幕製作 by 余天宇", "字幕君", "字幕提供者"]
NOISE = ["", " <|0.82|>", " <|en|><|notimestamps|>", " - - ", " ... ", "�"]


@st.composite
def raw(draw):
    pool = draw(st.sampled_from([ZH, EN, OTHER, MIXED, P65]))
    k = draw(st.integers(1, 3))
    sents = [draw(st.sampled_from(pool)) for _ in range(k)]
    sep = "" if pool is ZH else " "
    text = sep.join(sents)
    if draw(st.booleans()):
        text = draw(st.sampled_from(NOISE)) + text + draw(st.sampled_from(NOISE))
    if draw(st.integers(0, 3)) == 0:
        text += draw(st.sampled_from(OUTROS_ZH if pool is ZH else OUTROS_EN))
    return text


LANG = st.sampled_from([None, "zh", "en"])

_CN_NUM = re.compile(r"[零〇一二兩两三四五六七八九十百千萬万億亿]+")


def _numbers(s):
    """數字集合：國字數字先轉阿拉伯數字 (OpenCC／fix_meeting_terms 會做的換算不算新數字)，去千分位。"""
    s = tt.cn_numerals_to_digits((s or "").translate(str.maketrans("０１２３４５６７８９", "0123456789")))
    return set(re.findall(r"\d+", s.replace(",", "")))


def _en_words(s):
    return {w.lower() for w in re.findall(r"[A-Za-z]{2,}", s or "")}


# ---------- 1. 冪等 ----------
@CFG
@given(raw(), LANG)
def test_idempotent(t, lang):
    once = eg.postprocess_transcript(t, lang)
    assert eg.postprocess_transcript(once, lang) == once, (t, lang, once)


# ---------- 2. 不產生新的數字、英文字 ----------
@CFG
@given(raw(), LANG)
def test_no_new_numbers_or_words(t, lang):
    out = eg.postprocess_transcript(t, lang)
    new_nums = _numbers(out) - _numbers(t)
    assert not new_nums, (t, lang, out, new_nums)
    new_words = _en_words(out) - _en_words(t)
    assert not new_words, (t, lang, out, new_words)


# ---------- 3. drop_repeated_tail 只拿最後一句 ----------
@CFG
@given(st.lists(st.sampled_from(EN + P65[:2] + P65[-1:]), min_size=1, max_size=4))
def test_repeated_tail_only_drops_last_sentence(sents):
    t = " ".join(sents)
    out = eg.drop_repeated_tail(t)
    assert t.startswith(out), (t, out)
    parts = re.split(r"(?<=[.!?])\s+", t.strip())
    # 只從句尾拿整句 (P81 起句尾連續重複一次收完)：結果一定是前 k 句，至少留一句
    assert out in [" ".join(parts[:k]) for k in range(1, len(parts) + 1)], (t, out)


# ---------- 4. 片尾字樣只拿句尾 ----------
@CFG
@given(st.sampled_from(EN), st.sampled_from(EN), st.sampled_from(["the demo", "our product video", "the slides carefully"]))
def test_outro_phrase_mid_sentence_kept(a, b, obj):
    t = f"{a} Thanks for watching {obj}, everyone. {b}"
    out = eg.postprocess_transcript(t, "en")
    assert "watching" in out.lower(), (t, out)


@CFG
@given(st.sampled_from(ZH), st.sampled_from(["的費用是三萬元。", "和配音要在週五前完成。", "的格式要用SRT。"]))
def test_subtitle_word_mid_sentence_kept(a, tail):
    t = a + "字幕製作" + tail
    out = eg.postprocess_transcript(t, "zh")
    assert "字幕" in out, (t, out)


@CFG
@given(st.sampled_from(EN + MIXED), st.sampled_from(OUTROS_EN))
def test_outro_at_end_removed(a, outro):
    out = eg.postprocess_transcript(a.rstrip(".") + "." + outro, "en")
    assert "watching" not in out.lower(), (a, outro, out)


@CFG
@given(st.sampled_from(ZH), st.sampled_from(OUTROS_ZH))
def test_zh_outro_at_end_removed(a, outro):
    out = eg.postprocess_transcript(a + outro, "zh")
    assert "字幕" not in out, (a, outro, out)
