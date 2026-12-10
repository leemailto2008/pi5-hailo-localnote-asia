"""P156b（2026-12-10 localnote@mac）：PC 驗收 P156 時外語→中文變差的地方。
1. postfix 不改外語原文譯文的數字寫法 (「兩週」「下午三點」「五百萬日圓」照模型寫的)：比對時才統一 (unit_ok 用 _zh_alt_readings)。
2. 擋錯的 6 段要通過：日文「二割」↔「二成」(×3)、「午後三時」↔「下午三時」(×2)、法文「les trois cas」↔「三種情況」(×1)。
3. 擋對的 2 段維持擋下：「三分の一以上」→「一半以上」、「miles de viviendas」→「數以千萬」。
4. 待查的 1 段 (西文「…30%」，原文被截斷)：照 Mac 的判斷寫，原文沒有這個數、譯文卻有 → 維持擋下 (見報告)。
PC 驗收的原文只轉述了片段 (dispatch_P156b)，這裡照轉述補成完整的句子當 fixture；.228／PC 上的原始段落請用 tools/p156_replay.py 重放。
環境變數：PI5_* 清掉；INVENTED_NUMBERS_MODE 設回預設 keep。
"""
import json
import os
import tempfile

import pytest

import transcript_translate as tt

try:
    from hypothesis import HealthCheck, given, settings, strategies as st
    from hypothesis.configuration import set_hypothesis_home_dir
    HAVE_HYPOTHESIS = True
except ImportError:
    HAVE_HYPOTHESIS = False


@pytest.fixture(autouse=True)
def _defaults(monkeypatch):
    for k in list(os.environ):
        if k.startswith("PI5_"):
            monkeypatch.delenv(k)
    monkeypatch.setattr(tt, "INVENTED_NUMBERS_MODE", "keep")


def ok(src, tr):
    return tt.unit_ok(src, tt.postfix(src, tr, "zh"), "zh")


# ======================= PC 驗收的 9 段 =======================
WRONGLY_BLOCKED = [   # P156 擋錯的 6 段：要通過
    ("ja-wari-1", "工場の生産能力を二割増やす予定です。", "工廠的產能預計增加二成。"),
    ("ja-wari-2", "来年は工場の生産能力を二割増やします。", "明年工廠的產能將增加二成。"),
    ("ja-wari-3", "工場の生産能力を二割増やす計画について説明します。", "我來說明把工廠產能增加二成的計畫。"),
    ("ja-ji-1", "火曜日の午後三時に会議があります。", "週二下午三時有會議。"),
    ("ja-ji-2", "次の打ち合わせは火曜日の午後三時です。", "下次會議是週二下午三時。"),
    ("fr-premiere-trois", "La première question concerne les trois cas que nous avons vus.", "第一個問題涉及我們看過的三種情況。"),
]
RIGHTLY_BLOCKED = [   # P156 擋對的 2 段：維持擋下
    ("ja-third-vs-half", "三分の一以上が賛成しました。", "一半以上贊成。"),
    ("es-miles", "Hay miles de viviendas vacías en la ciudad.", "城市裡有數以千萬的空屋。"),
]
UNDECIDED = [         # 待查 1 段：原文被截斷、沒有這個數 (Mac 的判斷：維持擋下)
    ("es-truncated-30pct", "Las ventas de este trimestre aumentaron en un", "本季的銷售增加了30%。"),
]


@pytest.mark.parametrize("name,src,tr", WRONGLY_BLOCKED, ids=[c[0] for c in WRONGLY_BLOCKED])
def test_wrongly_blocked_now_pass(name, src, tr):
    assert ok(src, tr)


@pytest.mark.parametrize("name,src,tr", RIGHTLY_BLOCKED + UNDECIDED, ids=[c[0] for c in RIGHTLY_BLOCKED + UNDECIDED])
def test_rightly_blocked_stay_blocked(name, src, tr):
    assert not ok(src, tr)


@pytest.mark.parametrize("src,right,wrong", [
    ("工場の生産能力を二割増やす予定です。", "工廠的產能預計增加20%。", "工廠的產能預計增加三成。"),
    ("工場の生産能力を三割五分増やします。", "工廠的產能增加三成五。", "工廠的產能增加三成。"),
    ("火曜日の午後三時に会議があります。", "週二下午3點有會議。", "週二下午四時有會議。"),
    ("火曜日の午後三時に会議があります。", "週二下午15:00有會議。", "週二16:00有會議。"),
    ("La première question concerne les trois cas.", "第一個問題涉及3種情況。", "第一個問題涉及四種情況。"),
    ("La 1ère question est simple.", "第一個問題很簡單。", "第二個問題很簡單。"),        # 序數寫成數字：譯成「第一」也配得上
])
def test_ratio_clock_counter_variants(src, right, wrong):
    assert ok(src, right) and not ok(src, wrong)


# ======================= postfix 不改外語原文譯文的數字寫法 =======================
@pytest.mark.parametrize("src,tr", [
    ("Nous avons deux semaines pour terminer.", "我們有兩週可以完成。"),
    ("会議は午後三時からです。", "會議下午三點開始。"),
    ("予算は五百万円です。", "預算是五百萬日圓。"),
    ("Tenemos treinta y dos personas inscritas.", "我們有三十二人報名。"),
    ("火曜日の午後三時に会議があります。", "週二下午三時有會議。"),
])
def test_postfix_keeps_model_wording(src, tr):
    out = tt.postfix(src, tr, "zh")
    assert out == tr and tt.unit_ok(src, out, "zh")


def _lines(name):
    with open(os.path.join(os.path.dirname(__file__), "..", "tools", "e2e", "fixtures", f"meeting_{name}.json"),
              encoding="utf-8") as f:
        d = json.load(f)
    return [l[1] if isinstance(l, list) else l["text"] for l in d["lines"]]


FOREIGN = _lines("fr_short") + _lines("es_short") + _lines("ms_short") + _lines("ja_short") + [
    "三十二人が登録しました。", "삼십이 명이 등록했습니다.", "예산은 3만 원입니다.", "Hay treinta y dos personas inscritas."]

if not HAVE_HYPOTHESIS:
    def test_hypothesis_properties_need_hypothesis():
        pytest.skip("沒裝 hypothesis")
else:
    set_hypothesis_home_dir(os.path.join(tempfile.gettempdir(), "pi5_localnote_hypothesis"))
    SLOW = os.environ.get("PI5_FUZZ_SLOW", "").strip() == "1"
    N = int(os.environ.get("PI5_FUZZ_EXAMPLES", "0") or 0) or (1000 if SLOW else 50)
    CFG = settings(max_examples=N, deadline=None, derandomize=not SLOW, database=None,
                   suppress_health_check=[HealthCheck.too_slow, HealthCheck.filter_too_much, HealthCheck.function_scoped_fixture])

    @CFG
    @given(st.sampled_from(FOREIGN), st.text(alphabet="0123456789一二兩三四五六七八九十百千萬億，。人台月日點時週成種個下午 ", max_size=30))
    def test_postfix_same_as_without_p156(src, tr):
        """外語原文的 postfix 輸出，和把 P156 的外語判斷關掉時 (＝P156 之前的行為) 一模一樣。"""
        out = tt.postfix(src, tr, "zh")
        orig = tt.foreign_source_lang
        tt.foreign_source_lang = lambda s: None
        try:
            assert tt.postfix(src, tr, "zh") == out
        finally:
            tt.foreign_source_lang = orig
