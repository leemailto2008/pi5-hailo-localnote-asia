"""輪流模式錄音中預先整理尾端保留字數 (premap_lag) 與沿用預先整理時找結尾總結的範圍 (recap_tail_ratio)。"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "code_dispatcher"))
FX = os.path.join(ROOT, "tools", "e2e", "fixtures")

import meeting_minutes as mm  # noqa: E402
import summary_utils as su  # noqa: E402


def _fixture_text(name):
    with open(os.path.join(FX, name), encoding="utf-8") as f:
        return "".join(t for _spk, t in json.load(f)["lines"])


def test_premap_lag_alt_only_without_recap_phrase(monkeypatch):
    monkeypatch.setattr(mm, "SUMMARY_PREMAP_LAG", 1000)
    monkeypatch.setattr(mm, "SUMMARY_PREMAP_LAG_ALT", 300)
    body = "第三個議題是採購進度，供應商下週到貨，請王專員追蹤交期。" * 40
    assert mm.premap_lag(True, body, 0) == 300
    assert mm.premap_lag(False, body, 0) == 1000                       # 共用模式照舊
    recap = body + "最後總結一下，王專員追蹤交期。"
    assert mm.premap_lag(True, recap, 0) == 1000                       # 還沒預先整理的部分有總結用語：總結留給錄完
    assert mm.premap_lag(True, recap, len(body) + 3) == 300            # 總結用語已經在預先整理過的前段 (會議中途說的)
    monkeypatch.setattr(mm, "SUMMARY_PREMAP_LAG_ALT", 1500)
    assert mm.premap_lag(True, body, 0) == 1000                        # 設得比共用模式大就不用


def test_premap_lag_alt_default_is_300():
    assert mm.SUMMARY_PREMAP_LAG_ALT == int(os.environ.get("PI5_SUMMARY_PREMAP_LAG_ALT", "300"))


def test_recap_tail_ratio():
    assert su.recap_tail_ratio(6000, 6000) == 0.3                      # 沒有預先整理：照舊
    assert abs(su.recap_tail_ratio(6000, 2000) - 0.9) < 1e-9           # 整份後 1800 字＝剩下 2000 字的後 90%
    assert su.recap_tail_ratio(6000, 1000) == 1.0
    assert su.recap_tail_ratio(6000, 0) == 0.3


def test_long_recap_found_after_premap():
    """總結約 480 字、預先整理後剩 1400 字：只看剩下部分的後 30% (420 字) 切不出總結；照整份的後 30% 算切得出來，
    與不預先整理時切出的總結相同。"""
    body = _fixture_text("meeting_10min.json")
    body = body[:body.find("總結")] if "總結" in body else body          # 測資自己的總結拿掉，換成長總結
    body = (body + "第五個議題是品質異常，上個月客訴六件，產線加開一站檢查，請黃專員提出改善報告。" * 120)[:5000]
    recap = "最後總結一下：" + "王專員週五前回覆客戶、黃專員十二月前提出改善報告、林主任安排面試。" * 15
    full = body + recap
    ref = su.split_with_recap(full, 1000)
    assert su.is_recap_chunk(ref[-1]) and ref[-1] == recap
    rest = full[len(full) - len(recap) - 920:]
    old = su.split_with_recap(rest, 1000)
    assert not su.is_recap_chunk(old[-1])                               # 舊做法：總結跟前面的話混成一般段
    new = su.split_with_recap(rest, 1000, tail_ratio=su.recap_tail_ratio(len(full), len(rest)))
    assert new[-1] == recap


def test_has_recap_phrase():
    assert su.has_recap_phrase("好，最後總結一下。")
    assert su.has_recap_phrase("Okay, to wrap up, Alice owns the budget.")
    assert not su.has_recap_phrase("第三個議題是採購進度。")
    assert not su.has_recap_phrase("最後總結一下。第三個議題。", 8)
    assert not su.has_recap_phrase("", 0) and not su.has_recap_phrase(None)


def test_premap_alt_langs(monkeypatch):
    """輪流模式錄音中預先整理的語言：預設只做中文 (12-06 英文離線 3 輪紀要事實 −14%、topic 1.0 → 0.8)；
    PI5_SUMMARY_PREMAP_ALT_LANGS=zh,en 英文也做。"""
    import os
    if "PI5_SUMMARY_PREMAP_ALT_LANGS" not in os.environ:
        assert mm.premap_alt_lang_ok("zh") and not mm.premap_alt_lang_ok("en")
    monkeypatch.setattr(mm, "SUMMARY_PREMAP_ALT_LANGS", frozenset({"zh", "en"}))
    assert mm.premap_alt_lang_ok("zh") and mm.premap_alt_lang_ok("en")


def test_premap_english_meeting_chunks_and_recap(monkeypatch):
    """英文 30 分測試會議 (meeting_gen_en)：判成 en、每段切在標點且不超過 3200 字；結尾總結還沒預先整理時尾端保留照共用模式。"""
    monkeypatch.setattr(mm, "SUMMARY_PREMAP_LAG", 1000)
    monkeypatch.setattr(mm, "SUMMARY_PREMAP_LAG_ALT", 300)
    with open(os.path.join(FX, "meeting_en_30min.json"), encoding="utf-8") as f:
        text = " ".join(t for _spk, t in json.load(f)["lines"])
    assert mm.detect_language(text) == "en"
    lim = mm.LANG_LIMITS["en"]
    body = text[:text.index("to wrap up")]
    end = su.take_stable_chunk(body, 0, lim["chunk"], mm.premap_lag(True, body, 0))
    assert end is not None and end <= lim["chunk"] and body[end - 1] in su._STABLE_CUT_CHARS
    assert mm.premap_lag(True, body, 0) == 300
    assert mm.premap_lag(True, text, end) == 1000                      # 總結用語還在後面：總結留給錄完
