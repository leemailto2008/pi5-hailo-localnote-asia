"""P165（2026-12-11 localnote@mac）：run_suite.py 選得到 yue_short、ko_short；e2e.py 評分時把 yue、ko 傳給 scoring；run_suite --dry-run。
不錄音、不連 app：--dry-run 或直接呼叫評分的函式。環境變數：PI5_*、LN_E2E_* 清掉。
"""
import ast
import json
import os
import subprocess
import sys

import pytest

import e2e
import run_suite
import scoring

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
E2E = os.path.join(ROOT, "tools", "e2e")
FIX = os.path.join(E2E, "fixtures")


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for k in list(os.environ):
        if k.startswith(("PI5_", "LN_E2E_")):
            monkeypatch.delenv(k)


def fixture_of(name):
    with open(os.path.join(FIX, f"meeting_{name}.json"), encoding="utf-8") as f:
        return json.load(f)


# ======================= run_suite =======================
@pytest.fixture
def no_app(monkeypatch):
    """--dry-run 不可以碰 app：碰到就讓測試失敗。"""
    def boom(*a, **k):
        raise AssertionError("dry-run 不該執行")
    for name in ("run_case", "wait_idle", "api"):
        monkeypatch.setattr(e2e, name, boom)
    monkeypatch.setattr(e2e, "exit_on_sigterm", lambda: None)


def dry_run(monkeypatch, capsys, *args):
    monkeypatch.setattr(sys, "argv", ["run_suite.py", "--dry-run", *args])
    with pytest.raises(SystemExit) as e:
        run_suite.main()
    return e.value.code, capsys.readouterr().out


@pytest.mark.parametrize("name,title,lang", [("yue_short", "粵語", "yue"), ("ko_short", "韓文", "ko")])
def test_dry_run_selects_fixture(no_app, monkeypatch, capsys, tmp_path, name, title, lang):
    monkeypatch.chdir(tmp_path)
    code, out = dry_run(monkeypatch, capsys, "--en", name, "--data", str(tmp_path), "--feed-file")
    assert code == 0
    row = [x for x in out.splitlines() if x.startswith(name)]
    assert len(row) == 1
    assert f"{title} {name}" in row[0] and f"meeting_{name}.json" in row[0] and f"meeting_{name}.wav" in row[0]
    assert f"語系 {lang}" in row[0] and f"評分 {lang}" in row[0] and "缺音檔" in row[0]
    assert os.listdir(tmp_path) == []                            # 沒有建報告資料夾


def test_dry_run_wav_present_and_order(no_app, monkeypatch, capsys, tmp_path):
    (tmp_path / "meeting_ko_short.wav").write_bytes(b"x")
    code, out = dry_run(monkeypatch, capsys, "--minutes", "1", "--en", "yue_short", "ko_short", "ja_short", "--data", str(tmp_path))
    assert code == 0
    rows = [x for x in out.splitlines() if x.split(" ")[0] in ("1min", "yue_short", "ko_short", "ja_short")]
    assert [r.split(" ")[0] for r in rows] == ["1min", "yue_short", "ko_short", "ja_short"]
    assert ["缺音檔" in r for r in rows] == [True, True, False, True]
    assert ["評分 預設" in r for r in rows] == [True, False, False, True]      # 其他語言照舊


def test_unknown_name_is_still_rejected(no_app, monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["run_suite.py", "--dry-run", "--en", "xx_short"])
    with pytest.raises(SystemExit) as e:
        run_suite.main()
    assert e.value.code == 2


def test_dry_run_still_checks_options(no_app, monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["run_suite.py", "--dry-run", "--en", "ko_short", "--play-sink", "x"])
    with pytest.raises(SystemExit) as e:
        run_suite.main()
    assert e.value.code == 2


def test_every_short_fixture_can_be_selected(no_app, monkeypatch, capsys, tmp_path):
    names = sorted(n[len("meeting_"):-len(".json")] for n in os.listdir(FIX) if n.endswith("_short.json"))
    names.remove("zh_short")        # P166：翻譯評分的中文參考稿，沒有音檔、不給 run_suite 選
    code, out = dry_run(monkeypatch, capsys, "--en", *names, "--data", str(tmp_path))
    assert code == 0 and {"yue_short", "ko_short"} <= set(names)
    for n in names:
        lang = n.split("_")[0]
        assert any(x.startswith(n + " ") and f"語系 {lang}" in x for x in out.splitlines()), n


def test_command_line(tmp_path):
    p = subprocess.run([sys.executable, os.path.join(E2E, "run_suite.py"), "--dry-run", "--en", "yue_short", "ko_short", "--data", str(tmp_path)],
                       capture_output=True, encoding="utf-8", timeout=60, cwd=tmp_path, env=dict(os.environ, PYTHONIOENCODING="utf-8"))
    assert p.returncode == 0 and "評分 yue" in p.stdout and "評分 ko" in p.stdout, p.stderr


# ======================= e2e 評分 =======================
@pytest.mark.parametrize("lang", ["yue", "ko"])
def test_e2e_passes_lang_to_scoring(monkeypatch, lang):
    seen = []
    old = scoring.cer_num
    monkeypatch.setattr(scoring, "cer_num", lambda r, h, lang=None: seen.append(lang) or old(r, h, lang))
    fx = fixture_of(f"{lang}_short")
    ev = e2e.score_transcript("".join(t for _, t in fx["lines"]), fx)
    assert seen == [lang] and ev["score_lang"] == lang and ev["fact_recall"] == 1.0 and ev["cer"] == 0


def test_korean_number_spelling_is_not_an_error():
    pytest.importorskip("cn2an")
    fx = {"lang": "ko", "lines": [["A", "블루투스(Bluetooth) 서른두 명"]]}
    ev = e2e.score_transcript("블루투스 32명", fx)
    assert ev["cer_num"] == 0 < ev["cer"]                         # cer 保留原始值
    assert e2e.score_transcript("블루투스 33명", fx)["cer_num"] > 0


@pytest.mark.parametrize("name", ["en_short", "ja_short", "fr_short", "es_short", "ms_short", "ar_short", "1min", "3min"])
def test_other_languages_unchanged(name):
    fx = fixture_of(name)
    hyp = " ".join(t for _, t in fx["lines"][1:])
    assert e2e.score_transcript(hyp, fx) == scoring.transcript_checks(hyp, fx)
    assert "score_lang" not in scoring.transcript_checks(hyp, fx)


def test_transcript_checks_default_unchanged():
    """不給 lang (speaker_selftest 等) 照原本，韓文也一樣。"""
    fx = {"lang": "ko", "lines": [["A", "서른두 명"]]}
    ev = scoring.transcript_checks("32명", fx)
    assert "score_lang" not in ev and ev["cer_num"] == scoring.cer_num("서른두 명", "32명")


def test_run_case_uses_score_transcript():
    with open(os.path.join(E2E, "e2e.py"), encoding="utf-8") as f:
        tree = ast.parse(f.read())
    run_case = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "run_case")
    calls = [n.func.id for n in ast.walk(run_case) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)]
    assert calls.count("score_transcript") == 1


# ======================= rescore_lang：新的 e2e json 存的已經是新算法 =======================
@pytest.mark.parametrize("saved,warn", [("old", False), ("new", False), (0.99, True)])
def test_rescore_lang_saved_value(tmp_path, capsys, saved, warn):
    pytest.importorskip("rapidfuzz")
    pytest.importorskip("cn2an")
    import rescore_lang
    ref, hyp = "서른두 명이 왔습니다", "32명이 왔습니까"
    saved = {"old": scoring.cer_num(ref, hyp), "new": scoring.cer_num(ref, hyp, "ko")}.get(saved, saved)
    fx, run = tmp_path / "fx.json", tmp_path / "e2e.json"
    fx.write_text(json.dumps({"lang": "ko", "lines": [["A", ref]]}, ensure_ascii=False), encoding="utf-8")
    run.write_text(json.dumps({"transcript": hyp, "transcript_eval": {"cer_num": saved}}, ensure_ascii=False), encoding="utf-8")
    assert rescore_lang.main([str(run), "--lang", "ko", "--fixture", str(fx)]) == 0
    assert ("注意" in capsys.readouterr().out) == warn


# ======================= P169：yue_talk (P168 的第二份粵語測資) =======================
def test_yue_talk_selected(no_app, monkeypatch, capsys, tmp_path):
    code, out = dry_run(monkeypatch, capsys, "--en", "yue_talk", "--data", str(tmp_path), "--feed-file")
    assert code == 0 and len(out.splitlines()) == 1
    assert "粵語 yue_talk" in out and "meeting_yue_talk.json" in out and "meeting_yue_talk.wav" in out
    assert "語系 yue" in out and "評分 yue" in out and f"{fixture_of('yue_talk')['minutes']:g} 分" in out


def test_yue_talk_is_listed_in_help(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["run_suite.py", "--help"])
    with pytest.raises(SystemExit):
        run_suite.main()
    assert capsys.readouterr().out.count("yue_talk") >= 2          # 選項和說明都有
