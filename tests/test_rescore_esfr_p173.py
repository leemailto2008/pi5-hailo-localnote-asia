"""P173：tools/e2e/rescore_esfr.py (西、法文 wer_num 新舊比較)。環境變數：PI5_* 清掉。"""
import json
import os

import pytest

pytest.importorskip("rapidfuzz")
import rescore_esfr as re_  # noqa: E402
import scoring  # noqa: E402


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for k in list(os.environ):
        if k.startswith("PI5_"):
            monkeypatch.delenv(k)


def test_self_test_ok(capsys):
    assert re_.main(["--self-test"]) == 0
    assert "OK" in capsys.readouterr().out


def test_synthetic_default_prints_no_words(capsys):
    assert re_.main(["--synthetic"]) == 0
    out = capsys.readouterr().out
    assert "meeting_fr_short:寫成數字" in out and "→" not in out and "變高 0 場" in out


def test_synthetic_show_diff_prints_words(capsys):
    re_.main(["--synthetic", "--show-diff"])
    assert "premier→1" in capsys.readouterr().out


def test_switch_restored():
    before = scoring.ESFR_WER_NORM
    re_.measure("a b", "a b", "fr", False)
    assert scoring.ESFR_WER_NORM is before


def test_higher_returns_1(monkeypatch, capsys):
    monkeypatch.setattr(scoring, "fr_wer_norm", lambda t, keep_articles=False: t if len(t) % 2 else "zz")
    monkeypatch.setitem(scoring._LANG_NUM_NORM, "fr", scoring.fr_wer_norm)
    monkeypatch.setattr(re_, "synthetic", lambda fx: iter([("c", "fr", "ab ab", "AB AB.")]))
    assert re_.main(["--synthetic"]) == 1
    assert "變高" in capsys.readouterr().err


def test_e2e_json_and_unreadable(tmp_path, capsys):
    fx = {"lang": "fr", "lines": [["A", "Le premier sujet."], ["B", "Il y a vingt-deux personnes."]]}
    (tmp_path / "fx.json").write_text(json.dumps(fx, ensure_ascii=False), encoding="utf-8")
    (tmp_path / "e2e_x.json").write_text(json.dumps({"transcript": "Le 1er sujet. Il y a 22 personnes.", "job": "j"}), encoding="utf-8")
    assert re_.main([str(tmp_path / "e2e_x.json"), "--fixture", str(tmp_path / "fx.json")]) == 0
    out = capsys.readouterr().out
    assert "變了 1 場" in out
    (tmp_path / "e2e_bad.json").write_text("{not json", encoding="utf-8")
    assert re_.main([str(tmp_path / "e2e_bad.json"), "--fixture", str(tmp_path / "fx.json")]) == 1


def test_other_lang_skipped(tmp_path, capsys):
    fx = {"lang": "en", "lines": [["A", "Hello."]]}
    (tmp_path / "fx.json").write_text(json.dumps(fx), encoding="utf-8")
    (tmp_path / "e2e_x.json").write_text(json.dumps({"transcript": "Hello."}), encoding="utf-8")
    assert re_.main([str(tmp_path / "e2e_x.json"), "--fixture", str(tmp_path / "fx.json")]) == 0
    assert "比了 0 場" in capsys.readouterr().out
