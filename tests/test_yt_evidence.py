"""yt_evidence (P109 PC 12-04)：辨識稿對齊參考稿 v1、填 evidence、候選決定與 v2。只用合成短稿。"""
import hashlib
import json

import pytest

pytest.importorskip("rapidfuzz")
import yt_evidence as ye  # noqa: E402

SENTS = ["With regards to Jensen Wong's role, we are not involved.",
         "The Leaders' meeting is on the 11th of May.",
         "Alice Wang was there."]


def _sus(sent, text, rule="R-NAME-PAIR", pri="high", sid=None):
    s = SENTS[sent - 1]
    a = s.index(text)
    return {"id": sid or f"en-S{sent:04d}", "sent": sent, "start": a, "end": a + len(text), "text": text, "rule": rule,
            "priority": pri, "evidence": {"whisper_medium": None, "sensevoice": None, "human": None}}


def test_two_sources_agree_on_surname_only_gives_token_decision():
    sus = [_sus(1, "Jensen Wong's")]
    hyps = {"whisper_medium": "With regards to Jensen Huang's role, we are not involved. The Leaders' meeting is on the 11th of May. Alice Wang was there.",
            "sensevoice": "with regards to Jansen Huang's role we are not involved the leaders meeting is on the 11th of may alice huang was there"}
    dec, stats = ye.align(SENTS, sus, hyps)
    assert sus[0]["evidence"]["whisper_medium"] == "Jensen Huang's" and sus[0]["evidence"]["sensevoice"] == "Jansen Huang's"
    assert [(d["old"], d["new"]) for d in dec] == [("Wong's", "Huang's")]
    assert {s["source"] for s in dec[0]["sources"]} == {"whisper_medium", "sensevoice"} and stats["decisions"] == 1


def test_no_decision_for_single_source_disagreement_case_or_digits():
    sus = [_sus(3, "Alice Wang", sid="a"), _sus(2, "Leaders'", rule="R-NAME-CAP", pri="medium", sid="b"),
           _sus(2, "11", rule="R-NUM", pri="medium", sid="c")]
    one = {"whisper_medium": "x. the leaders meeting is on the eleventh of May. Alice Wang was there."}
    assert ye.align(SENTS, [dict(s, evidence={}) for s in sus], one)[0] == []          # 只有一個來源
    two = {"whisper_medium": "x. The leaders meeting is on the 11 of May. Alice Wang was there.",
           "sensevoice": "x. the leaders meeting is on the 11 of may. Alice Huang was there."}
    dec, _ = ye.align(SENTS, sus, two)
    assert dec == []          # Wang／Huang 不一致；Leaders'→leaders 只差大小寫；11th→11 含數字
    assert sus[2]["ref_span"] == "11th"          # 只標到字的一部分 → 延伸成完整的字


def test_suspect_without_reference_tokens_is_counted():
    bad = {"id": "z", "sent": 1, "start": 0, "end": 0, "text": "", "priority": "low", "evidence": {}}
    _, stats = ye.align(SENTS, [bad], {"whisper_medium": "x"})
    assert stats["no_ref_token"] == 1


def _bench(tmp_path):
    b = tmp_path / "bench"
    b.mkdir()
    (b / "ref_v1.txt").write_text("\n".join(SENTS) + "\n", encoding="utf-8")
    (b / "manifest.json").write_text(json.dumps({"lang": "en", "refs": {"v1": {"file": "ref_v1.txt"}, "v2": {"file": "ref_v2.txt"},
                                                                         "v2_norm": {"file": "ref_v2.norm.txt"},
                                                                         "v2_changelog": {"file": "v2_changelog.md"}}}), encoding="utf-8")
    return b


def test_make_v2_applies_reviewed_decisions_and_lists_rejected(tmp_path):
    b = _bench(tmp_path)
    ok = {"sent": 1, "old": "Wong's", "new": "Huang's", "basis": "兩來源",
          "sources": [{"source": "whisper_medium", "text": "Huang's"}, {"source": "sensevoice", "text": "Huang's"}]}
    weak = {"sent": 3, "old": "Wang", "new": "Huang", "basis": "一個來源", "sources": [{"source": "sensevoice", "text": "Huang"}]}
    out = tmp_path / "v2"
    log = ye.make_v2(str(b), [ok, weak], str(out), rejected=[{"sent": 2, "old": "ADN", "new": "ne", "reason": "原本就對"}], note="測試")
    assert [r["applied"] for r in log] == [True, False]
    v2 = (out / "ref_v2.txt").read_text(encoding="utf-8").splitlines()
    assert "Jensen Huang's role" in v2[0] and v2[2] == SENTS[2]
    cl = (out / "v2_changelog.md").read_text(encoding="utf-8")
    assert "審核不收" in cl and "原本就對" in cl and "依據不足" in cl
    m = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert m["refs"]["v2"]["decisions_applied"] == 1
    assert m["refs"]["v2"]["sha256"] == hashlib.sha256((out / "ref_v2.txt").read_bytes()).hexdigest()
    assert (b / "ref_v1.txt").read_text(encoding="utf-8").splitlines() == SENTS          # v1 不動


def test_cli_align_and_v2(tmp_path, capsys):
    b = _bench(tmp_path)
    (b / "suspects_v1.jsonl").write_text(json.dumps(_sus(1, "Jensen Wong's")) + "\n", encoding="utf-8")
    h1, h2 = tmp_path / "w.json", tmp_path / "s.txt"
    h1.write_text(json.dumps({"text": "With regards to Jensen Huang's role, we are not involved."}), encoding="utf-8")
    h2.write_text("with regards to Jensen Huang's role we are not involved", encoding="utf-8")
    ev = tmp_path / "ev"
    assert ye.main(["align", "--bench", str(b), "--hyp", f"whisper_medium={h1}", "--hyp", f"sensevoice={h2}", "--out", str(ev)]) == 0
    assert "Huang's" in (ev / "decisions.jsonl").read_text(encoding="utf-8")
    assert ye.main(["v2", "--bench", str(b), "--decisions", str(ev / "decisions.jsonl"), "--out", str(tmp_path / "v2")]) == 0
    assert "Huang's" in (tmp_path / "v2" / "ref_v2.txt").read_text(encoding="utf-8")
    assert "套用 1/1" in capsys.readouterr().out
