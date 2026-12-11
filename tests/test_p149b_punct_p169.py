"""P169（2026-12-12 localnote@mac）：P149b 的修正——整份以英文為主時把全形標點換成半形 (hailo_whisper.engine._ascii_punct_if_english)，
和紀要語言 (summary_utils.detect_language) 要看同一份文字。原本換標點看的是 fix_meeting_terms 整理到一半的文字，後面的規則再增減中文字，
比例落在門檻 (英文字母×英文比例＝2×中文字) 兩側時，會判中文卻換成半形，或判英文卻留著全形。
修法：換標點移到所有規則 (含 meeting_minutes.fix_meeting_terms 的 fix_mixed_numbers) 做完之後。
環境變數：PI5_* 清掉。
"""
import glob
import json
import os
import random
import re

import pytest

import meeting_minutes as mm
import summary_utils as su
from hailo_whisper import engine as eg

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for k in list(os.environ):
        if k.startswith("PI5_"):
            monkeypatch.delenv(k)


def _lines(name):
    with open(os.path.join(ROOT, "tools", "e2e", "fixtures", f"meeting_{name}.json"), encoding="utf-8") as f:
        return [x[1] if isinstance(x, list) else x["text"] for x in json.load(f)["lines"]]


FULL = re.compile("[，。：；？！、]")


# ---------- 最小重現：一句話
def test_minimal_zh_keeps_fullwidth():
    """英文字母 20、整理完的中文字 10：判中文。整理到一半只有 9 個中文字 (「主，」還沒補成「主持，」)，原本因此換成半形。"""
    t = "We will review the plans，好面試由許經理主，持。"
    out = mm.fix_meeting_terms(t)
    assert su.detect_language(out) == "zh"
    assert out == "We will review the plans，好面試由許經理主持，持。"


def test_minimal_mixed_number_becomes_english():
    """反方向：「十0支」換成「10支」少一個中文字，整理完判英文 → 標點要是半形 (原本留著全形)。"""
    t = "We will review the plans，好好好好好加裝十0支燈，"
    out = mm.fix_meeting_terms(t)
    assert len(su._CJK_RE.findall(t)) == 10 and su.detect_language(t) == "zh"
    assert su.detect_language(out) == "en" and out == "We will review the plans, 好好好好好加裝10支燈,"


def test_comma_added_by_a_later_rule_is_ascii_too():
    """後面的規則補的逗號 (「小時李協理」→「小時，李協理」) 在英文為主的文字裡也是半形；做兩次結果相同 (原本第二次才換)。"""
    t = "We will notify all of the users before the cutover in the evening. 預計停機 3 小時李協理負責通知所有使用者"
    out = eg.fix_meeting_terms(t)
    assert "小時, 李協理" in out and eg.fix_meeting_terms(out) == out


# ---------- 性質：判斷一致
SEEDS = ["面試由許經理主，持。", "預計停機 3 小時李協理負責通知所有使用者", "加裝十0只警示燈，第1三個議題是預算", "預計2.15日上線，",
         "大半事向十個部門，", "有一場資安課程，名額40人，", "請皇專員主持。", "六場面是有李協理主持", "下週會再安排三場，請吳副理負，", "11月10日日前完成報到"]


def near_threshold(r):
    """英文句 (一部分是全形標點) ＋會被規則改到的中文句，再補中文字到門檻 ±2 字。"""
    en = _lines("en_short") + _lines("en_long")
    ps = [x.replace(", ", "，") if r.random() < .7 else x for x in r.sample(en, r.randint(2, 4))] + [r.choice(SEEDS) for _ in range(r.randint(1, 3))]
    r.shuffle(ps)
    t = ps[0]
    for a, b in zip(ps, ps[1:]):
        t += su.live_join_sep(a, b) + b
    f = mm.fix_meeting_terms(t)
    pad = round(len(su._LATIN_RE.findall(f)) * su.english_share(f) / 2 - len(su._CJK_RE.findall(f))) + r.randint(-2, 2)
    return su.tidy_live_transcript(t + su.live_join_sep(t, "我") + "我" + "們下週會確認名單" * (max(0, pad) // 8) + "好" * (max(0, pad) % 8))


def test_punctuation_agrees_with_detected_language(monkeypatch):
    """整理完判英文 → 沒有全形標點；判中文 → 一個標點都沒有因為「英文為主」被換。兩種都要真的出現。"""
    r = random.Random(169)
    texts = [near_threshold(r) for _ in range(600)]
    outs = [mm.fix_meeting_terms(t) for t in texts]
    real = eg._ascii_punct_if_english
    monkeypatch.setattr(eg, "_ascii_punct_if_english", lambda t: t)
    monkeypatch.setattr(mm, "_ascii_punct_if_english", lambda t: t)
    plain = [mm.fix_meeting_terms(t) for t in texts]
    langs = [su.detect_language(o) for o in outs]
    assert langs.count("en") > 100 and langs.count("zh") > 100
    bad = [(t, o) for t, o, p, lang in zip(texts, outs, plain, langs) if (FULL.search(o) if lang == "en" else o != p)]
    assert bad == []
    assert all(real(o) == o for o in outs)


def test_stable_when_repeated():
    r = random.Random(1690)
    for _ in range(300):
        out = mm.fix_meeting_terms(near_threshold(r))
        assert mm.fix_meeting_terms(out) == out


def test_same_threshold_as_detect_language():
    """兩邊的規則本身一致 (功能詞表、門檻)：同一份文字，換標點的判斷＝detect_language。"""
    assert eg._EN_FUNCTION_WORDS == su._EN_FUNCTION_WORDS
    r = random.Random(3)
    for _ in range(300):
        t = near_threshold(r) + "，"
        assert (eg._ascii_punct_if_english(t) != t) == (su.detect_language(t) == "en")


# ---------- 不會變的：fixture 重放
@pytest.mark.parametrize("path", sorted(glob.glob(os.path.join(ROOT, "tools", "e2e", "fixtures", "meeting_*.json"))),
                         ids=lambda p: os.path.basename(p)[8:-5])
def test_fixture_punctuation_unchanged(path):
    """固定測試會議 (整份和逐句)：中文的標點一個都沒被換，英文的沒有全形標點，做兩次相同。"""
    ls = _lines(os.path.basename(path)[8:-5])[:120]
    whole = ls[0]
    for a, b in zip(ls, ls[1:]):
        whole += su.live_join_sep(a, b) + b
    for t in [whole, *ls]:
        out = mm.fix_meeting_terms(t)
        assert mm.fix_meeting_terms(out) == out
        if su.detect_language(out) == "en":
            assert not FULL.search(out)


def test_engine_missing_fallback_still_works():
    """開發環境沒有 hailo_whisper 時的替身：mm 的備用函式也要有換標點那一個。"""
    with open(os.path.join(ROOT, "code_dispatcher", "meeting_minutes.py"), encoding="utf-8") as f:
        src = f.read()
    block = src[src.index("except Exception as _fix_err"):src.index("\ndef fix_meeting_terms")]
    assert "def _engine_fix_terms" in block and "def _ascii_punct_if_english" in block
