# -*- coding: utf-8 -*-
"""P213：fix_for_language 第二輪：「剩反」等的例外字逐一測、日文句末形接各種標點、參考稿逐行套用不變。

P209 (tests/test_fix_for_language_props_p209.py) 已有的不重複：通用性質、例外詞清單、auto 門檻、review3 的 5 個例子。
產品程式只讀：code_dispatcher/yue_colloquial.py (FAN_FIXES)、ja_text.py (_JA_SENT_END)。
隨機一律用 random.Random(固定 seed)。合成資料＋repo fixture；未用真實辨識輸出驗證；未在 Windows／Pi 驗證 (純字串函式)。

預期值的出處 (寫死在這裡，不 import 產品的 regex)：
- C1 FAN_FIXES 註解 (12-18)：「過剩反應」「過剩反彈」不換、「仲剩反應該做」要換；「剩反對」照舊不換。
  剩反 的排除字 = 思省饋映對覆而彈轉倒，以及「應」後面不是「該」。
- C2 模組說明 P172c：「總結反思／反省／反饋…」不換 (排除字 = 思省饋應映對覆而)；「傾反」「講反聲」沒有例外；
  「擺反」和單獨的「講反」不收。
- C3 ja_text 說明＋_JA_SENT_NEXT 註解 (12-18 P209 F2)：句末形後面的空白，接日文字、數字、開引號／開括號才換「。」；
  接「。」「、」等標點只拿掉空白。其他 (英文、… — 〜、半形標點) 不是日文字，空白不動 (D4「英文字旁邊的空白不動」)。
"""
import json
import os
import random
import re
import sys
import types
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT / "code_dispatcher"))
sys.modules.setdefault("config", types.SimpleNamespace(WHISPER_MODEL_SIZE="small", WHISPER_DEVICE="cpu", WHISPER_COMPUTE_TYPE="int8",
                                                       DEFAULT_TTS_VOICE="zh-TW-HsiaoChenNeural", DATA_DIR="/tmp"))
import yue_colloquial as yc  # noqa: E402

FIXTURES = _ROOT / "tools" / "e2e" / "fixtures"


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for k in list(os.environ):
        if k.startswith("PI5_"):
            monkeypatch.delenv(k, raising=False)


# ================================================================ 1. 反 → 返 的例外字逐一測 (C1、C2)
FAN_TRIGGERS = ("剩反", "總結反", "傾反", "講反聲")
# 每個觸發詞「後面接這個字時不換」(C1、C2)；「應」對剩反另有「應該」要換。
FAN_NO_CHANGE = {
    "剩反": set("思省饋映對覆而彈轉倒應"),
    "總結反": set("思省饋應映對覆而"),
    "傾反": set(),
    "講反聲": set(),
}
FAN_FIXED = {"剩反": "剩返", "總結反": "總結返", "傾反": "傾返", "講反聲": "講返聲"}
EXC_CHARS = "思省饋映對覆而彈轉倒應"
# 接在觸發詞後面的東西：每個例外字、應該／應用、句尾、標點、英文、數字、空白、換行、其他字。
FAN_NEXT = [c for c in EXC_CHARS] + ["應該", "應用", "應 該", "該", "", "，", "。", "？", "！", "、", ",", ".", "?",
                                     "A", "OK", "3", "３", " ", "\n", "咗", "返", "三個", "反"]
FAN_NEXT_IDS = {"": "end", " ": "sp", "\n": "nl", "應 該": "ying_sp_gai"}


def expect_fan(trig, nxt):
    """觸發詞＋nxt 的預期輸出 (只看觸發詞後面的第一個字；剩反＋應該 要換)。"""
    first = nxt[:1]
    keep = first in FAN_NO_CHANGE[trig]
    if trig == "剩反" and nxt.startswith("應該"):
        keep = False
    return (trig if keep else FAN_FIXED[trig]) + nxt


@pytest.mark.parametrize("trig", FAN_TRIGGERS)
@pytest.mark.parametrize("nxt", FAN_NEXT, ids=lambda x: FAN_NEXT_IDS.get(x, x))
def test_fan_each_next_char(trig, nxt):
    """觸發詞後面接每個例外字／句尾／標點／英文／數字，前後再加幾種上下文：yue 照預期，zh 不動。"""
    for pre in ("", "過", "我哋", "仲", "A ", "3"):
        for post in ("", "，", "OK", "3", "嘅嘢"):
            t = pre + trig + nxt + post
            want = pre + expect_fan(trig, nxt) + post
            assert yc.fix_for_language(t, "yue") == want, t
            assert yc.fix_for_language(t, "zh") == t, t
            assert yc.fix_for_language(want, "yue") == want, t     # 換過再換不變


@pytest.mark.parametrize("trig", FAN_TRIGGERS)
def test_fan_auto_same_as_yue_when_cantonese(trig):
    """auto：判成粵語 (加粵語字) 時和 yue 相同；不夠粵語時不動。"""
    for nxt in FAN_NEXT:
        t = "佢哋" + trig + nxt + "嘅"
        assert yc.looks_cantonese(t)
        assert yc.fix_for_language(t, "auto") == yc.fix_for_language(t, "yue") == "佢哋" + expect_fan(trig, nxt) + "嘅", t
        plain = "我們" + trig + nxt
        if not yc.looks_cantonese(plain):
            assert yc.fix_for_language(plain, "auto") == plain, plain


def test_fan_without_full_trigger_untouched():
    """C2：「講反」單獨、「擺反」、只有「反」的詞不換。"""
    for t in ("講反咗", "講反", "講反聲", "擺反咗", "反對", "反而", "剩", "總結", "傾", "講聲", "剩 反", "傾\n反", "總結 反"):
        want = "講返聲" if t == "講反聲" else t
        assert yc.fix_for_language(t, "yue") == want, t


def test_fan_named_examples_c1():
    """C1 註解裡的例子，加上同一句換不同例外字。"""
    assert yc.fix_for_language("過剩反應", "yue") == "過剩反應"
    assert yc.fix_for_language("過剩反彈", "yue") == "過剩反彈"
    assert yc.fix_for_language("仲剩反應該做", "yue") == "仲剩返應該做"
    assert yc.fix_for_language("剩反對鞋", "yue") == "剩反對鞋"
    assert yc.fix_for_language("剩反發", "yue") == "剩返發"
    for c in "轉倒":
        assert yc.fix_for_language(f"市場過剩反{c}", "yue") == f"市場過剩反{c}"


def test_fan_several_in_one_line():
    """一句裡有多個觸發詞、有的換有的不換：各自照預期。"""
    rng = random.Random("p213-fan-multi")
    for _ in range(400):
        parts, want = [], []
        for _ in range(rng.randint(2, 5)):
            trig, nxt = rng.choice(FAN_TRIGGERS), rng.choice(FAN_NEXT[:-1])   # 不用「反」，免得和下一個觸發詞相接
            sep = rng.choice(("，", "嘅", "", " "))
            parts.append(trig + nxt + sep)
            want.append(expect_fan(trig, nxt) + sep)
        t = "".join(parts)
        # 相接時，前一段的 nxt 為空，下一段的觸發詞第一個字就是「後面接的字」
        if any(p.endswith(tr) for p in parts for tr in FAN_TRIGGERS):
            continue
        assert yc.fix_for_language(t, "yue") == "".join(want), t


def test_fan_trigger_directly_followed_by_trigger():
    """觸發詞後面直接接另一個觸發詞：後面那個的第一個字 (剩／總／傾／講) 不是例外字，前面的照換。"""
    for a in FAN_TRIGGERS:
        for b in FAN_TRIGGERS:
            assert yc.fix_for_language(a + b, "yue") == FAN_FIXED[a] + FAN_FIXED[b], a + b


# ================================================================ 2. 日文句末形 × 後面接的東西 (C3)
JA_ENDS = ("ます", "です", "ました", "でした", "ません", "ください", "ましょう")
JA_SPACES = (" ", "　", "\t", "  ", " 　")
# 後面接的東西分三類 (C3)。
NEXT_SENT = ["次", "今日", "あ", "ア", "々", "〇", "ヽ", "3", "３", "10時", "「", "『", "（"]   # 換「。」
NEXT_PUNCT = ["。", "、", "！", "？", "」", "』", "）"]                                         # 只拿掉空白
NEXT_KEEP = ["…", "—", "〜", "OK", "Lotus", "!", "?", ".", ",", '"', "(", "-"]               # 不是日文字：空白不動
NEXT_BUG = ["・"]   # 中黑：標點，照 C3 應只拿掉空白；產品換成「。・」(B1)
NEXT_ALL = NEXT_SENT + NEXT_PUNCT + NEXT_KEEP + NEXT_BUG
BAD_PAIRS = ("。。", "。、", "。」", "。』", "。）", "。！", "。？", "。・")


def expect_ja_end(end, sp, nxt):
    """「確認し」＋句末形＋空白＋nxt＋「次」的預期 (C3)。"""
    if nxt in NEXT_SENT:
        return "確認し" + end + "。" + nxt + "次"
    if nxt in NEXT_PUNCT or nxt in NEXT_BUG:
        return "確認し" + end + nxt + "次"
    return "確認し" + end + sp + nxt + "次"


@pytest.mark.parametrize("end", JA_ENDS)
@pytest.mark.parametrize("nxt", NEXT_SENT + NEXT_PUNCT + NEXT_KEEP)
def test_ja_end_followed_by(end, nxt):
    for sp in JA_SPACES:
        t = "確認し" + end + sp + nxt + "次"
        want = expect_ja_end(end, sp, nxt)
        assert yc.fix_for_language(t, "ja") == want, repr(t)
        assert yc.fix_for_language(want, "ja") == want, repr(t)
    # 沒有空白：一律不動
    t = "確認し" + end + nxt + "次"
    assert yc.fix_for_language(t, "ja") == t


@pytest.mark.parametrize("end", JA_ENDS)
@pytest.mark.parametrize("nxt", NEXT_ALL)
def test_ja_end_auto_same_as_ja(end, nxt):
    """auto (看得出是日文) 和 ja 相同。"""
    t = "今日は議題を確認し" + end + " " + nxt + "次の議題です"
    assert yc.fix_for_language(t, "auto") == yc.fix_for_language(t, "ja"), t


def test_ja_no_bad_pair_from_random_sentences():
    """隨機日文句 (句末形、空白、各種標點)：輸入沒有的「。。」「。、」「。」」等，輸出也不會出現 (中黑另見 B1)。"""
    rng = random.Random("p213-ja-pairs")
    words = ("今日は", "議題が", "確認し", "研修", "最初の", "ミーティング", "3つ目", "２月", "Lotus Tech")
    tail = NEXT_SENT + NEXT_PUNCT + NEXT_KEEP
    n = 0
    for _ in range(3000):
        t = ""
        for _ in range(rng.randint(1, 5)):
            t += rng.choice(words) + rng.choice(("",) + JA_SPACES) + rng.choice(JA_ENDS) + rng.choice(JA_SPACES) + rng.choice(tail)
        if any(p in t for p in BAD_PAIRS):
            continue
        out = yc.fix_for_language(t, "ja")
        n += 1
        for p in BAD_PAIRS:
            assert p not in out, (t, out)
        assert yc.fix_for_language(out, "ja") == out, t
    assert n > 2500


# B1 (P213)：句末形＋空白＋中黑「・」→「。・」。_JA_SENT_NEXT 的「ぁ-ヿ」(U+3041–U+30FF) 含 ・(U+30FB)，
# 但 12-18 註解說「接『。』『、』等標點只拿掉空白」。只報不修。
@pytest.mark.xfail(strict=True, reason="P213 B1：句末形＋空白＋・ 變「。・」(_JA_SENT_NEXT 的 ぁ-ヿ 含 U+30FB)")
@pytest.mark.parametrize("end", JA_ENDS)
def test_b1_ja_end_space_nakaguro(end):
    t = "確認し" + end + " ・次"
    assert yc.fix_for_language(t, "ja") == "確認し" + end + "・次"


def test_ja_choonpu_after_end_documented():
    """記錄現況：長音「ー」也在 ぁ-ヿ 裡，被當成日文字，句末形＋空白＋ー 換成「。ー」(見報告待決)。"""
    assert yc.fix_for_language("始めます ーー次", "ja") == "始めます。ーー次"


# ================================================================ 3. 參考稿逐行套用不變 (sv_lang 給空和自己的語系)
def _fixture_lang(name, fx):
    """同 tools/e2e/engine_matrix.fixture_lang (照抄，不 import tools)。"""
    for k in ("lang", "language"):
        v = fx.get(k)
        if isinstance(v, str) and v.strip():
            return v.strip().lower()
    m = re.match(r"meeting_([a-z]{2,3})_", name)
    return m.group(1) if m else "zh"


_FX = sorted(FIXTURES.glob("*.json"))


def test_fixtures_found():
    assert len(_FX) >= 20
    langs = {_fixture_lang(p.stem, json.loads(p.read_text(encoding="utf-8-sig"))) for p in _FX}
    assert {"zh", "yue", "ja"} <= langs


@pytest.mark.parametrize("path", _FX, ids=lambda p: p.stem.replace("meeting_", ""))
def test_reference_lines_unchanged_own_tag(path):
    """每行：語系給自己的語系和 auto，sv_lang 給 "" 和 <|自己的語系|>，一律不變 (PC 預期 0 句變動)。"""
    fx = json.loads(path.read_text(encoding="utf-8-sig"))
    lang = _fixture_lang(path.stem, fx)
    changed = []
    for i, (_spk, line) in enumerate(fx["lines"]):
        for L in (lang, "auto"):
            for sv in ("", f"<|{lang}|>"):
                out = yc.fix_for_language(line, L, sv)
                if out != line:
                    changed.append((i, L, sv, line, out))
    assert changed == []
