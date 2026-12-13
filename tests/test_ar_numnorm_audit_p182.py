"""P182：tools/e2e/ar_numnorm_audit.py 的測試。測資全是自己寫的短阿拉伯文字串 (不用 Whisper 實測資料、不碰真路徑)。
Mac 上沒有跑真資料以外的環境；rapidfuzz／cn2an 沒裝的測項 skip。"""
import json
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools", "e2e"))
import ar_numnorm_audit as aud  # noqa: E402
import scoring  # noqa: E402


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for k in list(os.environ):
        if k.startswith("PI5_"):
            monkeypatch.delenv(k)


def _rapidfuzz():
    return pytest.importorskip("rapidfuzz")


# ---- 載入
@pytest.mark.parametrize("stem,exp", [
    ("bt_ar_short_1_dly1_A", ("bt_ar_short_1", "dly1", "A")),
    ("usb_ar_short_orig_B", ("usb_ar_short", "orig", "B")),
    ("ar_short_vol097_C", ("ar_short", "vol097", "C")),
    ("ar_short_orig", None), ("ar_short_orig_AB", None), ("readme", None)])
def test_parse_name(stem, exp):
    assert aud.parse_name(stem) == exp


def test_source_of():
    assert [aud.source_of(n) for n in ("bt_ar_short_2", "usb_ar_short", "ar_short")] == ["bt", "usb", "digital"]


def test_load_runs_joins_raws_with_space_and_skips_bad_names(tmp_path, capsys):
    (tmp_path / "bt_x_orig_A.json").write_text(json.dumps({"raws": ["ثلاثة", "", "ايام"], "cer_num": 9, "wer": 9}), encoding="utf-8")
    (tmp_path / "bad.json").write_text("{}", encoding="utf-8")
    (tmp_path / "note.txt").write_text("x", encoding="utf-8")
    runs = aud.load_runs(str(tmp_path))
    assert len(runs) == 1 and runs[0]["hyp"] == "ثلاثة  ايام" and runs[0]["src"] == "bt" and runs[0]["arm"] == "A"
    assert "bad.json" in capsys.readouterr().err


def test_ref_text_both_line_shapes(tmp_path):
    p = tmp_path / "f.json"
    p.write_text(json.dumps({"lines": [["A", "اول"], {"text": "ثان"}]}), encoding="utf-8")
    assert aud.ref_text(str(p)) == "اول ثان"


# ---- 量法
def test_tokens_match_stage_cer_words_for_current_and_raw():
    import stage_cer
    t = "حسنًا، قبل ثلاثة ايام 6% وفي الخامس عشر"
    assert aud.tokens(t, aud.current_norm) == stage_cer.words(t, True, True, "ar")
    assert aud.tokens(t) == stage_cer.words(t, True, False, "ar")


def test_raw_tokens_split_on_harakat_but_text_norm_does_not():
    assert aud.tokens("حسنًا") == ["حسن", "ا"]
    assert aud.tokens("حسنًا", aud.text_only_norm) == ["حسنا"]


def test_wer_of():
    _rapidfuzz()
    assert aud.wer_of(["a", "b", "c", "d"], ["a", "x", "c", "d"]) == 0.25
    assert aud.wer_of([], ["a"]) == 1.0


def test_wer_num_equals_stage_cer_wer_num():
    _rapidfuzz()
    import stage_cer
    ref, hyp = "قبل 3 ايام في 15 مارس", "قبل ثلاثة ايام في الخامس عشر مارس"
    m = aud.metrics(ref, hyp, aud.current_norm)
    assert m["wer_num"] == stage_cer.wer_num(ref, hyp, True, True, "ar")
    assert m["raw_wer"] == stage_cer.wer_num(ref, hyp, True, False, "ar")


def test_metrics_digit_vs_word_differs_raw_not_normalised():
    _rapidfuzz()
    m = aud.metrics("قبل 3 ايام", "قبل ثلاثة ايام", aud.current_norm)
    assert m["raw_wer"] > 0 and m["wer_num"] == 0 and m["text_wer"] == m["raw_wer"]


def test_cer_num_ignores_lang_num_norm_for_ar():
    """ar 不在 CER_NUM_LANGS：cer_num 不經 lang_num_norm，數字詞和數字寫法不同照算錯字。"""
    pytest.importorskip("cn2an")
    assert "ar" not in scoring.CER_NUM_LANGS
    assert scoring.cer_num("قبل 3 ايام", "قبل ثلاثة ايام", lang="ar") > 0


# ---- 被改的片段與分類
def test_changed_segments_word_to_digit_has_context():
    segs = aud.changed_segments("قررنا ان نجتمع قبل ثلاثة ايام من اليوم")
    assert len(segs) == 1
    s = segs[0]
    assert (s["cls"], s["before"], s["after"]) == ("a", "ثلاثه", "3")
    assert s["left"] == "ان نجتمع قبل" and s["right"] == "ايام من اليوم"


def test_changed_segments_eastern_and_persian_digits_are_b():
    assert aud.changed_segments("قبل ٣ ايام")[0]["cls"] == "b"
    assert aud.changed_segments("قبل ۳ ايام")[0]["cls"] == "b"


def test_changed_segments_percent_is_e():
    c = [s["cls"] for s in aud.changed_segments("خصم 6% اليوم")]
    assert c == ["e"]
    assert [s["cls"] for s in aud.changed_segments("خصم بنسبة 6 بالمئة")] == ["e"]


def test_changed_segments_none_for_plain_text():
    assert aud.changed_segments("لنبدأ اجتماعنا اليوم") == []


def test_standalone_ithna_is_d_form_rewrite():
    segs = aud.changed_segments("يوم اثني من سبتمبر")
    assert [(s["cls"], s["before"], s["after"]) for s in segs] == [("d", "اثني", "اثنا")]


def test_variant_changes_counts_only_writing_variants():
    c = aud.variant_changes("المدرسة الأولى ثلاثة")
    assert c[("المدرسة", "المدرسه")] == 1 and c[("الأولى", "الاولي")] == 1 and c[("ثلاثة", "ثلاثه")] == 1
    assert aud.variant_changes("لنبدا") == {}


# ---- 漏換偵測
def test_prefix_leaks_flags_attached_prefix_only():
    out = aud.prefix_leaks("قبل بثلاثة ايام")
    assert [(x["word"], x["prefix"], x["rest"]) for x in out] == [("بثلاثه", "ب", "ثلاثه")]
    assert aud.prefix_leaks("قبل ثلاثة ايام") == []
    assert aud.prefix_leaks("بنسبة 6 بالمئة وبالمئة") == []          # 百分比用字不算漏換


def test_digit_glued():
    assert [x["word"] for x in aud.digit_glued("في ال15 من مارس")] == ["ال15"]
    assert aud.digit_glued("في 15 من مارس") == []


def test_ordinal_teens_detects_teen_and_tens():
    assert len(aud.ordinal_teens("في الخامس عشر من مارس")) == 1
    assert len(aud.ordinal_teens("قبل الثامن والعشرين من فبراير")) == 1
    assert aud.ordinal_teens("في الموضوع الثالث") == []


# ---- 詞對
def test_error_pairs():
    _rapidfuzz()
    c = aud.error_pairs(["a", "b", "c"], ["a", "x", "c", "d"])
    assert c[("b", "x")] == 1 and c[("∅", "d")] == 1


def test_collapse_numeric_forms_share_a_key():
    assert aud.collapse(("عشر", "عصر")) == aud.collapse(("10", "عصر")) == ("#", "عصر")
    assert aud.collapse(("وثلاثه", "x")) == ("#", "x")


def test_pair_diff_gone_when_digit_vs_word():
    _rapidfuzz()
    gone, new = aud.pair_diff("قبل 3 ايام", "قبل ثلاثة ايام", aud.current_norm, "text")
    assert sum(gone.values()) == 1 and sum(new.values()) == 0
    assert list(gone) == [("3", "ثلاثه")]


def test_pair_diff_same_error_in_other_spelling_is_not_gone():
    _rapidfuzz()
    gone, new = aud.pair_diff("قبل عشر ايام", "قبل عصر ايام", aud.current_norm, "text")
    assert not gone and not new


def test_pair_diff_new_error_created_by_normalisation():
    """正規化後才有的錯：參考稿「6%」被統一成「6 بالمئه」，辨識稿只有「6」→ 多一個漏字；只做書寫變體時兩邊都是 6，沒有錯。"""
    _rapidfuzz()
    gone, new = aud.pair_diff("خصم 6% اليوم", "خصم 6 اليوم", aud.current_norm, "text")
    assert not gone
    assert dict(new) == {("بالمئه", "∅"): 1}
    gone, new = aud.pair_diff("خصم 6% اليوم", "خصم 6 اليوم", aud.current_norm, "raw")
    assert not gone and dict(new) == {("بالمئه", "∅"): 1}


# ---- 勝負、PS 行
def _row(name, pert, arm, v):
    return {"name": name, "pert": pert, "arm": arm, "m": {"k": v}}


def test_wins_counts_a_c_tie_and_ignores_unpaired():
    rows = [_row("n", "orig", "A", 0.1), _row("n", "orig", "C", 0.2), _row("n", "dly1", "A", 0.3), _row("n", "dly1", "C", 0.2),
            _row("n", "dly3", "A", 0.2), _row("n", "dly3", "C", 0.2), _row("n", "vol097", "A", 0.1), _row("z", "orig", "A", 0.0),
            _row("z", "orig", "C", 0.5)]
    assert aud.wins(rows, "k", names={"n"}) == (1, 1, 1, 3)
    assert aud.wins(rows, "k") == (2, 1, 1, 4)


def test_ps_line_is_read_by_ab_table_with_lang_ar():
    import ab_table
    d = ab_table.parse_line(aud.ps_line("bt_ar_short_1", "dly1", "A", "0.1075", "0.3130"))
    assert (d["name"], d["pert"], d["arm"], d["lang"], d["cer_num"], d["wer"]) == ("bt_ar_short_1", "dly1", "A", "ar", 0.1075, 0.313)
    assert ab_table.metric_for(d["name"], "auto", d["lang"]) == "wer"


# ---- 候選修正：每一點一個例子，原本對的不能被改壞
@pytest.mark.parametrize("text,exp", [
    ("الخامس عشر", "15"), ("الحادي عشر", "11"), ("الثالث عشر", "13"), ("التاسع عشر", "19"),
    ("الخامسة عشرة", "15"),                          # 陰性
    ("الثامن والعشرين", "28"), ("الحادي والثلاثين", "31"), ("الثاني والعشرين", "22"),
    ("في الخامس عشر من مارس", "في 15 من مارس")], ids=lambda x: x[:12])
def test_candidate_fixes_ordinal_teens_and_tens(text, exp):
    assert aud.candidate_norm(text) == exp


def test_current_gets_ordinal_right_after_p182b():
    """P182b 把序數修正收進 scoring.py 之後：現行版也換對 (修正前是「الخامس 10」，值錯)。"""
    assert scoring.ar_wer_norm("الخامس عشر") == "15"
    assert scoring.ar_wer_norm("الثامن والعشرين") == "28"


@pytest.mark.parametrize("text", [
    "الموضوع الثالث", "الطابق الاول", "الموضوع الرابع هو طلب العميل",       # 單獨序數不動
    "خمسة عشر", "ثلاثة وعشرين", "ثلاثين", "ثمانية", "عشر جولات", "احد عشر", "اثنا عشر",   # 基數原本就對
    "خصما بنسبة 6 بالمئة", "6%", "100 وحدة", "الف وخمسمئة", "ثلاثة آلاف", "٣ ايام",
    "حسنا لنبدأ اجتماعنا الأسبوعي اليوم", ""])
def test_candidate_does_not_change_what_was_right(text):
    assert aud.candidate_norm(text) == scoring.ar_wer_norm(text)


def test_candidate_idempotent():
    for t in ("في الخامس عشر من مارس", "الثامن والعشرين", "خمسة عشر 6%"):
        once = aud.candidate_norm(t)
        assert aud.candidate_norm(once) == once


def test_candidate_same_as_current_on_repo_fixture():
    fx = os.path.join(ROOT, "tools", "e2e", "fixtures", "meeting_ar_short.json")
    ref = aud.ref_text(fx)
    assert aud.candidate_norm(ref) == scoring.ar_wer_norm(ref)


def test_current_and_candidate_both_make_ordinal_hyp_match_digit_ref():
    """P182b 之後現行版和候選版都對上；--candidate 保留，序數那一步冪等，套兩次結果相同。"""
    _rapidfuzz()
    ref, hyp = "قررنا في 15 مارس", "قررنا في الخامس عشر مارس"
    assert aud.metrics(ref, hyp, aud.current_norm)["wer_num"] == 0
    assert aud.metrics(ref, hyp, aud.candidate_norm)["wer_num"] == 0
    assert aud.candidate_norm(hyp) == scoring.ar_wer_norm(hyp)


# ---- 探針與主程式
def test_probe_documents_current_gaps_and_conversions():
    p = {w: (o, c) for _, w, o, c in aud.probe()}
    assert p["ثلاثة"][0] == "3" and p["اثنين"][0] == "2" and p["عشرين"][0] == "20"       # 陰陽性、格位都換
    assert p["بثلاثة"][1] is False and p["الثلاثة"][1] is False                          # 黏著前綴不換 (現行行為)
    assert p["واحد من الناس"][0] == "1 من الناس"                                         # 不是數字的「واحد」也被換 (兩邊同一套)


def _write_runs(d, hyps):
    for (name, pert, arm), raws in hyps.items():
        (d / f"{name}_{pert}_{arm}.json").write_text(json.dumps({"raws": raws}), encoding="utf-8")


def test_main_end_to_end(tmp_path, capsys):
    _rapidfuzz()
    pytest.importorskip("cn2an")
    runs = tmp_path / "runs"
    runs.mkdir()
    _write_runs(runs, {("bt_t", "orig", "A"): ["قررنا في الخامس عشر", "قبل ثلاثة ايام"], ("bt_t", "orig", "C"): ["قررنا في 15", "قبل 3 ايام"]})
    fx = tmp_path / "fx.json"
    fx.write_text(json.dumps({"lines": [["A", "قررنا في 15 قبل 3 ايام"]]}), encoding="utf-8")
    out, ps = tmp_path / "out", tmp_path / "x.ps"
    assert aud.main([str(runs), "--fixture", str(fx), "--out", str(out), "--ps", str(ps), "--probe"]) == 0
    txt = capsys.readouterr().out
    assert "| bt_t_orig_A |" in txt and "A vs C" in txt and "probe |" in txt and "現行" in txt
    assert len(ps.read_text(encoding="utf-8").splitlines()) == 2
    assert {"rows.json", "segments.jsonl", "pairs.json"} <= set(os.listdir(out))
    capsys.readouterr()
    assert aud.main([str(runs), "--fixture", str(fx), "--candidate"]) == 0
    assert "候選" in capsys.readouterr().out


def test_main_no_runs_returns_1(tmp_path, capsys):
    assert aud.main([str(tmp_path)]) == 1
