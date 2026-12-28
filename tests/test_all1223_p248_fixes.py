"""試併 trial/all-1223：Mac P248 的低1 修正與兩個沒被殺的突變 (PX3、PX1) 補測試 (PC 12-23)。

- 低1：transcript_polish.restore_glossary_tai 跨詞誤換 (「平台中」→「平臺中」)。修法：「台」在詞首、前一字和它是常見「…台」詞時不寫回；
  「台」不在詞首時前一字就是詞彙本身 (例「舞臺劇」)，照寫回 (Mac 候選版在這種詞會永遠不寫回)。中日韓英都測。
- PX3：refine_transcript ②b 把語系改回錄音時之後 lang_changed 要設回 False (不然 out["asr"] 誤寫「語系另外指定…」、Whisper 即時稿不沿用)。
- PX1：meeting_minutes 只在「語系自動＋即時稿 SenseVoice」建 guard；語系自動但即時稿 Whisper／Qwen3-ASR 不建。
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "code_dispatcher"))

import test_review_all_1223_integration_p248 as P8  # noqa: E402
import test_review_proposals_p222 as PB  # noqa: E402
from test_review_all_1223_integration_p248 import pb  # noqa: E402,F401  (fixture)
from test_review_sv_early_p228 import m  # noqa: E402,F401  (module fixture)

import transcript_polish as tp  # noqa: E402


# ---------------------------------------------------------------------------------------------------------------------
# 低1：詞彙寫回不跨詞誤換
# ---------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("text,terms,want", [
    ("在這個平台中可以看到報表", ["臺中"], "在這個平台中可以看到報表"),
    ("櫃台中午休息一小時", ["臺中"], "櫃台中午休息一小時"),
    ("舞台中央に立ってください。", ["臺中"], "舞台中央に立ってください。"),
    ("請到服務台北側集合", ["臺北"], "請到服務台北側集合"),
    ("控制台南邊的燈", ["臺南"], "控制台南邊的燈"),
    ("工作台中間放電源供應器", ["臺中"], "工作台中間放電源供應器"),
    ("收銀台北面", ["臺北"], "收銀台北面"),
    ("月台北端", ["臺北"], "月台北端"),
    ("The platform 平台中 test", ["臺中"], "The platform 平台中 test"),
    # 12-24 mac dr：電視台／氣象台／天文台 + 詞彙「臺北／臺南」
    ("電視台北部特派員報導", ["臺北"], "電視台北部特派員報導"),
    ("氣象台南部預報", ["臺南"], "氣象台南部預報"),
    ("天文台北邊的步道", ["臺北"], "天文台北邊的步道"),
    ("テレビ電視台北部支局", ["臺北"], "テレビ電視台北部支局"),
])
def test_restore_does_not_cross_words(text, terms, want):
    assert tp.restore_glossary_tai(text, terms) == want


@pytest.mark.parametrize("text,terms,want", [
    ("去台中出差", ["臺中"], "去臺中出差"),
    ("台北和台中", ["臺北", "臺中"], "臺北和臺中"),
    ("台灣大學的報告", ["臺灣大學"], "臺灣大學的報告"),
    ("國立台灣大學的報告", ["國立臺灣大學"], "國立臺灣大學的報告"),
    ("下週看舞台劇", ["舞臺劇"], "下週看舞臺劇"),
    ("舞台劇團來訪，平台中斷", ["舞臺劇", "臺中"], "舞臺劇團來訪，平台中斷"),
    ("台中支店の会議です。我們在台中分公司開會", ["臺中"], "臺中支店の会議です。我們在臺中分公司開會"),
    ("台風が来るので台中に集合します。", ["臺中"], "台風が来るので臺中に集合します。"),
    ("대만 台中 지사 회의", ["臺中"], "대만 臺中 지사 회의"),
    ("Meeting in 台北 tomorrow", ["臺北"], "Meeting in 臺北 tomorrow"),
    ("台中", ["臺中"], "臺中"),
])
def test_restore_keeps_legit(text, terms, want):
    assert tp.restore_glossary_tai(text, terms) == want


@pytest.mark.parametrize("text,terms,want", [
    # 詞尾「臺」、右邊和下一字組成常見「台X」詞 → 不寫回 (12-23 P249 前 PC 自查)
    ("南台灣的客戶很多", ["南臺"], "南台灣的客戶很多"),
    ("提高台階的高度", ["高臺"], "提高台階的高度"),
    ("南台湾の顧客が多い。", ["南臺"], "南台湾の顧客が多い。"),
    ("Sales in 南台灣 grew", ["南臺"], "Sales in 南台灣 grew"),
    # 詞彙最後兩字本身就是常見「…台」詞：台屬於詞彙，右邊是什麼都照寫回
    ("櫃台上放著樣品", ["櫃臺"], "櫃臺上放著樣品"),
    ("這個平台幣別要統一", ["平臺"], "這個平臺幣別要統一"),
    # 詞尾「臺」、右邊不是常見「台X」詞或在句尾 → 照寫回
    ("南台科大的老師", ["南臺"], "南臺科大的老師"),
    ("上了高台", ["高臺"], "上了高臺"),
    ("華視電視台的記者", ["電視臺"], "華視電視臺的記者"),
    # 詞彙「電視臺」最後兩字「視台」是常見詞 → 台屬於詞彙本身，右邊是「台上／台下／台詞」也照寫回 (12-24 mac dr)
    ("電視台上週播出", ["電視臺"], "電視臺上週播出"),
    ("電視台下午有記者會", ["電視臺"], "電視臺下午有記者會"),
    ("電視台詞的版權", ["電視臺"], "電視臺詞的版權"),
])
def test_restore_right_neighbor(text, terms, want):
    assert tp.restore_glossary_tai(text, terms) == want


@pytest.mark.parametrize("text,terms,want", [
    # 詞彙有兩個「臺」：整個詞一起寫回；左邊只看第一個「台」在詞首時
    ("台灣台中分公司", ["臺灣臺中"], "臺灣臺中分公司"),
    ("台北台中台南", ["臺北臺中"], "臺北臺中台南"),
    ("在平台灣台中分公司", ["臺灣臺中"], "在平台灣台中分公司"),
    ("台中支店と台灣台中分公司", ["臺灣臺中", "臺中"], "臺中支店と臺灣臺中分公司"),
    # 兩個「臺」又以「臺」結尾：右邊看最後一個「台」
    ("台灣電視台詞的版權", ["臺灣電視臺"], "臺灣電視臺詞的版權"),   # 最後兩字「視台」是常見詞 → 照寫回
    ("台南高台階梯", ["臺南高臺"], "台南高台階梯"),   # 兩個「臺」、詞尾「高台」不是常見詞 → 右邊「台階」擋下 (整個詞一起不換)
    ("台灣電視台的記者", ["臺灣電視臺"], "臺灣電視臺的記者"),
])
def test_restore_two_tai_in_term(text, terms, want):
    assert tp.restore_glossary_tai(text, terms) == want


def test_restore_no_tai_term_or_empty():
    assert tp.restore_glossary_tai("平台中", ["台揚通訊"]) == "平台中"
    assert tp.restore_glossary_tai("", ["臺中"]) == ""
    assert tp.restore_glossary_tai(None, ["臺中"]) == ""


def test_p248_candidate_agrees_on_mac_cases():
    """Mac 的 OVERMATCH／LEGIT 句子：產品修正和 Mac 候選版結果一樣 (差別只在「台」不在詞首的詞，上面另測)。"""
    for _, text, want in P8.OVERMATCH:
        assert tp.restore_glossary_tai(text, P8.GLOSS) == want
    for text, want in P8.LEGIT:
        assert tp.restore_glossary_tai(text, P8.GLOSS) == want == P8._candidate_restore(text, P8.GLOSS)


# ---------------------------------------------------------------------------------------------------------------------
# PX3：②b 改回錄音語系後 lang_changed 設回 False
# ---------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("rec", ["zh", "ja", "ko", "en"])
@pytest.mark.parametrize("rlang", ["fr", "es", "ms", "ar"])
def test_px3_revert_reuses_whisper_live(pb, monkeypatch, rec, rlang):
    """錄音 zh／ja／ko／en、即時稿 Whisper、高精度稿 Whisper＋另外指定 SenseVoice 不支援的語系 (部署前存的組合)：
    改回錄音時的語系後要沿用 Whisper 即時稿 (whisper_live 不是 None)、引擎 whisper、out 不寫「語系另外指定」。"""
    seen = PB._run_refine(pb, monkeypatch, rec, "whisper", "whisper", rlang, False, False)
    out = seen["out"]
    assert seen["language"] == rec and out.get("asr_language") == rec
    assert seen["engine"] == "whisper" and seen["whisper_live"] is not None
    assert "語系另外指定" not in out.get("asr", "")


@pytest.mark.parametrize("rec", ["zh", "ja", "ko", "en"])
def test_px3_revert_sensevoice_reuses_live_slices(pb, monkeypatch, rec):
    """即時稿 SenseVoice、高精度稿 SenseVoice＋另外指定 fr：改回錄音語系後沿用即時 SenseVoice 切片、不寫「語系另外指定」。"""
    seen = PB._run_refine(pb, monkeypatch, rec, "sensevoice", "sensevoice", "fr", False, False)
    out = seen["out"]
    assert seen["language"] == rec and seen["engine"] == "sensevoice"
    assert seen["live_slices"] is not None
    assert "語系另外指定" not in out.get("asr", "")


# ---------------------------------------------------------------------------------------------------------------------
# PX1：語系自動只在即時稿 SenseVoice 時建 guard
# ---------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("pref", ["whisper", "qwen06", "qwen17"])
@pytest.mark.parametrize("lazy", [True, False])
@pytest.mark.parametrize("qwen", [True, False])
def test_px1_auto_non_sensevoice_no_guard(m, monkeypatch, pref, lazy, qwen):
    plan = P8._plan(m, "auto", qwen, lazy, pref=pref)
    assert plan["expected"] == pref and plan["guard"] is False
    assert plan["lazy_cb"] is False and plan["zh_yue"] is False


@pytest.mark.parametrize("lazy", [True, False])
def test_px1_auto_sensevoice_has_guard(m, monkeypatch, lazy):
    plan = P8._plan(m, "auto", True, lazy, pref="sensevoice")
    assert plan["expected"] == "sensevoice" and plan["guard"] is True


@pytest.mark.parametrize("pref", ["sensevoice", "whisper", "qwen06", "qwen17"])
@pytest.mark.parametrize("lang", ["zh", "ja", "ko", "en", "fr", "es", "ms", "ar", "yue"])
def test_px1_fixed_language_never_guard(m, monkeypatch, pref, lang):
    assert P8._plan(m, lang, True, True, pref=pref)["guard"] is False
