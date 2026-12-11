"""P167（2026-12-11 localnote@mac）：tools/e2e/rescore_case.py 用已存的 e2e_*.json 比較「分大小寫 (舊)／不分 (新)」的 CER。
stage_cer 的 stage.json 沒有存逐字稿，算不出來：用 job 找 e2e json；找不到的列出來。環境變數：PI5_* 清掉。
"""
import json
import os

import pytest

import rescore_case as rc
import scoring

FIX = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "e2e", "fixtures")


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    pytest.importorskip("cn2an")
    for k in list(os.environ):
        if k.startswith("PI5_"):
            monkeypatch.delenv(k)


def fx(name):
    with open(os.path.join(FIX, f"meeting_{name}.json"), encoding="utf-8") as f:
        return json.load(f)


def text(name):
    return "".join(t for _, t in fx(name)["lines"])


def put(p, d):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(d if isinstance(d, str) else json.dumps(d, ensure_ascii=False), encoding="utf-8")
    return p


def e2e(d, name, transcript, job="m_1", label=None, **extra):
    """e2e.py 寫的 e2e_<label>.json；transcript_eval 用舊算法算 (PC 已存的結果)。"""
    scoring.LATIN_LOWER = False
    try:
        ev = scoring.transcript_checks(transcript, fx(name), **extra)
    finally:
        scoring.LATIN_LOWER = True
    label = label or name
    return put(d / f"e2e_{label}.json", {"label": label, "job": job, "minutes": fx(name)["minutes"], "transcript": transcript, "transcript_eval": ev})


def stage(p, *jobs):
    return put(p, [{"label": "x", "job": j, "minutes": 2, "engine": "SenseVoice", "rows": [{"stage": "S3", "cer_num": 0.1, "cer_raw": 0.1}]} for j in jobs])


def run(capsys, *args):
    code = rc.main([str(a) for a in args])
    c = capsys.readouterr()
    return code, c.out, c.err


def test_changed(tmp_path, capsys):
    e2e(tmp_path, "yue_short", text("yue_short").replace("Mary", "mary").replace("David", "DAVID"), lang="yue")
    code, out, _ = run(capsys, tmp_path)
    row = next(x for x in out.splitlines() if x.startswith("| e2e_yue_short.json"))
    assert code == 0 and "meeting_yue_short" in row and row.count("0.00%") >= 2 and "-" in row
    assert "Mary→mary ×2" in out and "David→DAVID" in out and "變了 1 場" in out
    assert scoring.LATIN_LOWER is True


def test_unchanged(tmp_path, capsys):
    e2e(tmp_path, "yue_short", text("yue_short").replace("培訓", "訓練"))
    code, out, _ = run(capsys, tmp_path)
    assert code == 0 and "變了 0 場" in out and "→mary" not in out and "e2e_yue_short.json" in out


@pytest.mark.parametrize("t", ["", "  "])
def test_empty_transcript(tmp_path, capsys, t):
    e2e(tmp_path, "yue_short", t)
    code, out, _ = run(capsys, tmp_path)
    assert code == 0 and "空檔" in out


def test_stage_json_matched_by_job(tmp_path, capsys):
    e2e(tmp_path / "e", "yue_short", text("yue_short").replace("Mary", "mary"), job="m_7")
    stage(tmp_path / "runs" / "a" / "stage.json", "m_7")
    stage(tmp_path / "runs" / "b" / "stage.json", "m_8")
    stage(tmp_path / "runs" / "c" / "stage.json")                # 沒有場次
    put(tmp_path / "runs" / "d" / "stage.json", "")               # 空檔
    code, out, err = run(capsys, tmp_path)
    miss = [x for x in (out + err).splitlines() if "stage.json" in x]
    assert any("runs/b/stage.json" in x and "m_8" in x for x in miss)
    assert not any("runs/a/" in x for x in miss) and any("runs/c/" in x and "空檔" in x for x in miss) and any("runs/d/" in x and "空檔" in x for x in miss)
    assert code == 0


@pytest.mark.parametrize("how", ["suite", "label", "fingerprint", "option"])
def test_finds_fixture(tmp_path, capsys, how):
    t = text("ja_short").replace("3月", "三月")[:-5]
    p = e2e(tmp_path, "ja_short", t, label="ja_short" if how == "label" else "run1", job="m_5")
    args = [tmp_path]
    if how == "suite":
        put(tmp_path / "suite.json", {"cases": [{"fixture": "/home/pi/x/fixtures/meeting_ja_short.json", "result": {"job": "m_5"}}]})
    if how == "option":
        args = [p, "--fixture", os.path.join(FIX, "meeting_ja_short.json")]
    code, out, _ = run(capsys, *args)
    assert code == 0 and "meeting_ja_short" in out and "不知道是哪一份 fixture" not in out


def test_unknown_fixture_listed(tmp_path, capsys):
    put(tmp_path / "e2e_gs3.json", {"label": "gs3", "job": "m_5", "transcript": "大家好", "transcript_eval": {"cer": 0.2, "ref_chars": 12345}})
    code, out, err = run(capsys, tmp_path)
    assert code == 1 and "不知道是哪一份 fixture" in err and "e2e_gs3.json" in err


def test_extra_fixture_dir(tmp_path, capsys):
    put(tmp_path / "fl" / "fleurs_yue.json", {"lang": "yue", "lines": [["A", "Tom去咗Hong Kong影相。"]], "minutes": 1})
    d = tmp_path / "r"
    ev = {"cer": round(3 / 14, 4), "ref_chars": 14}
    t = "tom去咗hong kong影相"
    scoring.LATIN_LOWER = False
    ref = "Tom去咗Hong Kong影相。"
    ev = {"cer": scoring.cer(ref, t), "ref_chars": len(scoring.norm(ref))}
    scoring.LATIN_LOWER = True
    put(d / "e2e_fl.json", {"label": "fl", "job": "m_5", "transcript": t, "transcript_eval": ev})
    code, out, _ = run(capsys, d, "--fixtures", tmp_path / "fl")
    assert code == 0 and "fleurs_yue" in out and "變了 1 場" in out


def test_broken_json_exit_1(tmp_path, capsys):
    put(tmp_path / "e2e_bad.json", "{")
    e2e(tmp_path, "yue_short", text("yue_short"))
    code, out, err = run(capsys, tmp_path)
    assert code == 1 and "e2e_bad.json" in err and "e2e_yue_short.json" in out


def test_saved_differs_noted(tmp_path, capsys):
    p = e2e(tmp_path, "yue_short", text("yue_short"))
    d = json.loads(p.read_text(encoding="utf-8"))
    d["transcript_eval"]["cer"] = 0.1234
    put(p, d)
    _, out, _ = run(capsys, tmp_path)
    assert "存的 cer 是 12.34%" in out


def test_higher_is_reported_as_error(tmp_path, capsys, monkeypatch):
    """CER 變高不應該發生：發生時要講出來、回傳 1。"""
    e2e(tmp_path, "yue_short", text("yue_short"))
    monkeypatch.setattr(scoring, "cer", lambda *a: 0.2 if scoring.LATIN_LOWER else 0.1)
    code, out, err = run(capsys, tmp_path)
    assert code == 1 and "變高" in out + err


def test_english_cer_num_does_not_move(tmp_path, capsys):
    t = " ".join(x for _, x in fx("en_short")["lines"]).lower()
    e2e(tmp_path, "en_short", t)
    o = tmp_path / "o.out"
    run(capsys, tmp_path, "--json", o)
    r = json.loads(o.read_text(encoding="utf-8"))[0]
    assert r["cer_new"] < r["cer_old"] and r["cer_num_old"] == r["cer_num_new"]


def test_no_files(tmp_path, capsys):
    assert run(capsys, tmp_path)[0] == 1


def test_flag_restored_after_exception(tmp_path, monkeypatch):
    monkeypatch.setattr(scoring, "transcript_checks", lambda *a, **k: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        rc.checks("a", {"lines": [["A", "b"]]}, None, False)
    assert scoring.LATIN_LOWER is True


def test_stage_runs_old_and_new(tmp_path, capsys, monkeypatch):
    """--run 同 stage_cer 的三個檔：各階段用 stage_cer.score_run 算兩次 (這裡用假的 score_run，Mac 沒有 jieba)。"""
    def fake(e, a, f, polish=False, lang_norm=False):
        assert (e, a, f, lang_norm) == ("E", "A", "F", True)
        v = 0.1 if scoring.LATIN_LOWER else 0.2
        return {"label": "L", "engine": "Whisper", "rows": [{"stage": "S0", "cer_num": v, "cer_raw": v}, {"stage": "S3", "cer_num": 0.05, "cer_raw": 0.05}]}
    monkeypatch.setattr(rc.stage_cer, "score_run", fake)
    code, out, _ = run(capsys, "--run", "E", "A", "F", "--lang-num-norm")
    assert code == 0 and "| L | Whisper | S0 | 20.00%→10.00% | 20.00%→10.00% |" in out


@pytest.mark.parametrize("ref,hyp,want", [
    ("The first topic. The second Topic is safety", "the first topic. the second topic is safety", {"The→the": 2, "Topic→topic": 1}),
    ("Lotus Tech想要LED燈", "lotus tech想要led燈", {"Lotus→lotus": 1, "Tech→tech": 1, "LED→led": 1}),
    ("請Ｍａｒｙ回覆", "請mary回覆", {"Ｍａｒｙ→mary": 1}),
    ("École École", "école école", {"École→école": 2}),
    ("It's OK", "it's ok", {"It→it": 1, "OK→ok": 1}),
    ("Mary", "Marie", {}),
])
def test_case_pairs_are_words(ref, hyp, want):
    """英文沒有空白會黏成一整句 (norm 拿掉空白)：以參考稿原文的單字為單位。"""
    assert rc.case_pairs(ref, hyp) == want
