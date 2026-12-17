"""P210：PC subclaude 交叉審查 (REVIEW_localnote_e8e50d8_repeat_audit_engine_matrix) 的 10 項，照報告的重現例子寫。

每一項至少一條，舊版 (2c3fdac) 失敗、新版通過 (第 10 項是說明文字)。
資料全部是 tmp_path 裡自己造的；只用 repo fixtures 的 meeting_ko_short (cer_num，不要 rapidfuzz)。
不呼叫 git、不連網路、不用 node。Python 子行程 env 加 PYTHONIOENCODING=utf-8 (第 4 項的 cp950 重現除外)、subprocess 指定 encoding。
第 3、4、9 項報告是在 Windows 上驗的；這裡在 Mac 上用 BOM 檔、PYTHONIOENCODING=cp950＋管線模擬，未在 Windows／Pi 驗證。
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
E2E = ROOT / "tools" / "e2e"
sys.path.insert(0, str(E2E))
import engine_matrix as em  # noqa: E402
import outro_audit as oa  # noqa: E402
import repeat_audit as ra  # noqa: E402

FIXDIR = E2E / "fixtures"
OPTS = dict(ra.DEFAULTS)
BOM = "﻿"
JA = "この動画は私のチャンネルである人にとって私の動画を見ることができるように私の動画を見"
ZH = "我們今天討論預算的問題我們今天討論預算的問題"


@pytest.fixture(autouse=True)
def _no_pi5_env(monkeypatch):
    for k in list(os.environ):
        if k.startswith("PI5_"):
            monkeypatch.delenv(k, raising=False)


def wj(path, obj, bom=False):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text((BOM if bom else "") + json.dumps(obj, ensure_ascii=False), encoding="utf-8")
    return path


def ko_ref():
    return em.reference(em.Fixtures(FIXDIR).get("meeting_ko_short"), "ko")


def write_e2e(folder, fname, source=None, engine="qwen06", fixture="meeting_ko_short", transcript=None):
    m = {"live_asr": engine}
    if source is not None:
        m["record_source"] = source
    return wj(Path(folder) / fname, {"state": "done", "transcript": transcript or ko_ref(), "fixture": fixture, "metrics": m})


def run_py(script, *args, env_extra=None):
    env = {k: v for k, v in os.environ.items() if not k.startswith("PI5_")}
    env["PYTHONIOENCODING"] = "utf-8"
    env.update(env_extra or {})
    return subprocess.run([sys.executable, str(E2E / script), *map(str, args)], capture_output=True, env=env, timeout=120)


# ======== 1. meeting_<N>min 排在 fixture 查表後面，只看檔名 ========

def review1_tree(d, root_name="bt_meeting_30min"):
    wj(d / root_name / "suite.json", {"cases": [{"fixture": "x/meeting_ja_short.json", "result": {"job": "J1"}}]})
    wj(d / "fx" / "meeting_ja_short.json", {"lang": "ja", "lines": [[0, "テスト"]]})
    return {"job": "J1", "metrics": {"asr_language": "auto"}, "raw": "テスト"}


@pytest.mark.parametrize("root_name", ["bt_meeting_30min", "bt_suite"], ids=["meeting_root", "plain_root"])
def test_1_review_example_lookup_beats_meeting_root(tmp_path, root_name):
    """報告第 1 節：目錄名 bt_meeting_30min、suite.json 指向 meeting_ja_short → ja (原本 zh／meeting_name)。"""
    data = review1_tree(tmp_path, root_name)
    path = (tmp_path / root_name / "e2e_bt_1.json").as_posix()
    assert ra.infer_lang(data, "e2e_bt_1.json", root_name, path, em.Fixtures(tmp_path / "fx")) == ("ja", "lookup")


def test_1_audit_bt_meeting_dir_is_ja(tmp_path):
    data = review1_tree(tmp_path)
    data["raw"] = JA
    wj(tmp_path / "bt_meeting_30min" / "e2e_bt_1.json", data)
    res = ra.audit([str(tmp_path / "bt_meeting_30min")], str(tmp_path / "fx"), OPTS)
    assert res["lang_sources"] == {"lookup": 1}
    assert [h["lang"] for h in res["hits"]] == ["ja"] and "zh" not in res["langs"]


def test_1_lookup_beats_meeting_filename(tmp_path):
    """檔名本身有 meeting_10min，但 suite.json 查得到日文 fixture → 照 fixture。"""
    data = review1_tree(tmp_path, "run")
    path = (tmp_path / "run" / "e2e_meeting_10min.json").as_posix()
    assert ra.infer_lang(data, "e2e_meeting_10min.json", "run", path, em.Fixtures(tmp_path / "fx")) == ("ja", "lookup")


@pytest.mark.parametrize("rel,root,want", [
    ("e2e_meeting_10min.json", "out", ("zh", "meeting_name")),          # 檔名：最後的後備照舊
    ("meeting_30min/e2e_a.json", "out", ("unknown", "none")),          # 目錄名：不看
    ("e2e_a.json", "meeting_30min", ("unknown", "none")),              # 根目錄名：不看
    ("x/meeting_5min_bt/e2e.json", "out", ("unknown", "none")),
], ids=["file", "dir", "root", "dir_suffix"])
def test_1_meeting_name_only_from_filename(rel, root, want):
    assert ra.infer_lang({"metrics": {"asr_language": "auto"}}, rel, root, f"/x/{root}/{rel}") == want


# ======== 2. 根目錄不存在／沒有結果 → stderr 警告、結束碼 2；萬用字元自己展開 ========

def test_2_engine_matrix_missing_glob_rc2(tmp_path, capsys):
    """報告：engine_matrix.main([".../nope/e2e_*.json"]) 原本 rc 0、stderr 空。"""
    assert em.main([str(tmp_path / "nope" / "e2e_*.json"), "--fixtures", str(FIXDIR)]) == 2
    err = capsys.readouterr().err
    assert "根目錄不存在" in err and "e2e_*.json" in err


def test_2_engine_matrix_empty_dir_rc2(tmp_path, capsys):
    (tmp_path / "empty").mkdir()
    assert em.main([str(tmp_path / "empty")]) == 2
    assert "找不到任何 e2e*.json" in capsys.readouterr().err


def test_2_engine_matrix_expands_wildcard_itself(tmp_path, capsys):
    """Windows 不展開 *：程式收到字面的 e2e_*.json 要自己 glob。"""
    write_e2e(tmp_path / "res", "e2e_a.json")
    write_e2e(tmp_path / "res", "e2e_b.json", source="bluetooth")
    write_e2e(tmp_path / "res", "other.json")                       # 不符合 e2e_*.json
    out_json = tmp_path / "o.json"
    assert em.main([str(tmp_path / "res" / "e2e_*.json"), "--json", str(out_json)]) == 0
    d = json.loads(out_json.read_text(encoding="utf-8"))
    assert sorted(Path(r["path"]).name for r in d["runs"]) == ["e2e_a.json", "e2e_b.json"]
    assert "根目錄不存在" not in capsys.readouterr().err


def test_2_expand_roots_rules(tmp_path):
    (tmp_path / "a[1]").mkdir()                                    # 存在的路徑就算含 [ 也不 glob
    (tmp_path / "r1").mkdir()
    (tmp_path / "r2").mkdir()
    got, missing = em.expand_roots([str(tmp_path / "a[1]"), str(tmp_path / "r?"), str(tmp_path / "zz*"), str(tmp_path / "typo")])
    assert got == [str(tmp_path / "a[1]"), str(tmp_path / "r1"), str(tmp_path / "r2")]
    assert missing == [str(tmp_path / "zz*"), str(tmp_path / "typo")]


def test_2_engine_matrix_some_roots_missing_still_runs(tmp_path, capsys):
    write_e2e(tmp_path / "res", "e2e_a.json")
    assert em.main([str(tmp_path / "res"), str(tmp_path / "typo")]) == 0
    assert "根目錄不存在" in capsys.readouterr().err


def test_2_repeat_audit_typo_strict_rc2(tmp_path, capsys):
    """報告：repeat_audit.main([".../typo", "--fixtures", fx, "--strict"]) 原本 rc 0。"""
    fx = tmp_path / "fx"
    fx.mkdir()
    assert ra.main([str(tmp_path / "typo"), "--fixtures", str(fx), "--strict"]) == 2
    assert ra.main([str(tmp_path / "typo"), "--fixtures", str(fx)]) == 2
    assert "根目錄不存在" in capsys.readouterr().err


def test_2_repeat_audit_empty_dir_rc2(tmp_path, capsys):
    (tmp_path / "empty").mkdir()
    assert ra.main([str(tmp_path / "empty"), "--fixtures", str(tmp_path / "nofx")]) == 2
    assert "一個 JSON 都沒有" in capsys.readouterr().err


def test_2_repeat_audit_file_root_says_not_dir(tmp_path, capsys):
    f = wj(tmp_path / "e2e_a.json", {"raws": [JA]})
    assert ra.main([str(f), "--fixtures", str(tmp_path / "nofx")]) == 2
    err = capsys.readouterr().err
    assert "不是目錄" in err and "根目錄不存在" not in err


def test_2_repeat_audit_wildcard_and_cli(tmp_path):
    wj(tmp_path / "run1" / "e2e.json", {"metrics": {"asr_language": "ja"}, "raws": [JA]})
    wj(tmp_path / "run2" / "e2e.json", {"metrics": {"asr_language": "ja"}, "raws": [JA]})
    p = run_py("repeat_audit.py", tmp_path / "run*", "--fixtures", tmp_path / "nofx", "--strict")
    out = p.stdout.decode("utf-8")
    assert p.returncode == 0, p.stderr.decode("utf-8")
    assert "掃描 2 個 JSON" in out
    p = run_py("repeat_audit.py", tmp_path / "nope*", "--fixtures", tmp_path / "nofx", "--strict")
    assert p.returncode == 2 and "根目錄不存在" in p.stderr.decode("utf-8")


def test_2_engine_matrix_cli_subprocess(tmp_path):
    p = run_py("engine_matrix.py", tmp_path / "nope" / "e2e_*.json")
    assert p.returncode == 2 and "根目錄不存在" in p.stderr.decode("utf-8")


# ======== 3. UTF-8 BOM ========

def test_3_repeat_audit_result_json_with_bom(tmp_path):
    """報告：結果 JSON 有 BOM → 原本 files 1、texts 0、skipped 1、hits 0。"""
    wj(tmp_path / "r" / "e2e.json", {"metrics": {"asr_language": "ja"}, "raws": [JA]}, bom=True)
    res = ra.audit([str(tmp_path / "r")], None, OPTS)
    assert (res["files"], res["texts"], res["skipped"], len(res["hits"])) == (1, 1, 0, 1)


def test_3_engine_matrix_fixture_with_bom(tmp_path):
    """報告：fixture 有 BOM → Fixtures.get 原本 None (collect 記成「fixture 不認得」)。"""
    fx = wj(tmp_path / "fx" / "meeting_ko_bom.json", {"lang": "ko", "lines": [[0, "안녕하세요"]]}, bom=True)
    assert em.Fixtures(fx.parent).get("meeting_ko_bom")["lang"] == "ko"
    write_e2e(tmp_path / "in", "e2e_a.json", fixture="meeting_ko_bom", transcript="안녕하세요")
    runs, skipped = em.collect([tmp_path / "in"], tmp_path / "fx")
    assert [r["fixture"] for r in runs] == ["meeting_ko_bom"] and not skipped["unknown_fixture"]


def test_3_outro_fixture_refs_with_bom(tmp_path):
    """報告：outro_audit.fixture_refs 原本 bad 1、refs 0。"""
    wj(tmp_path / "fx" / "a.json", {"lines": [[0, "第一句"], [1, "第二句"]]}, bom=True)
    refs, bad = oa.fixture_refs(str(tmp_path / "fx"))
    assert bad == 0 and [t for _, _, t in refs] == ["第一句", "第二句"]


def test_3_repeat_audit_ref_segments_lang_with_bom(tmp_path):
    """ref_segments 讀 lang 欄那一處：名稱沒語系碼 (照名稱是 zh)，lang 欄是 ja。"""
    wj(tmp_path / "fx" / "talk_x.json", {"lang": "ja", "lines": [[0, "テスト"]]}, bom=True)
    segs, bad = ra.ref_segments(str(tmp_path / "fx"), 1)
    assert bad == 0 and [s[3] for s in segs] == ["ja"]


def test_3_outro_audit_result_json_with_bom(tmp_path):
    hw = pytest.importorskip("hailo_whisper.engine")
    wj(tmp_path / "r" / "a.json", {"raws": ["We finish the budget. Thanks for watching!"]}, bom=True)
    (tmp_path / "nofx").mkdir()
    res = oa.audit([str(tmp_path / "r")], str(tmp_path / "nofx"), None, hw)
    assert (res["files"], res["texts"], res["skipped"]) == (1, 1, 0)


# ======== 4. engine_matrix --help 被重導／接管線時 (cp950) ========

def test_4_help_cp950_pipe(tmp_path):
    """Mac 上模擬 zh-TW Windows 重導：PYTHONIOENCODING=cp950、stdout 接管線。原本 rc 1、UnicodeEncodeError (U+2212)。"""
    p = run_py("engine_matrix.py", "--help", env_extra={"PYTHONIOENCODING": "cp950"})
    err = p.stderr.decode("utf-8", "replace")
    assert p.returncode == 0 and "UnicodeEncodeError" not in err, err
    out = p.stdout.decode("utf-8")
    assert "B − A" in out and "--compare" in out


def test_4_error_message_cp950_pipe(tmp_path):
    """參數錯誤走 stderr：也要是 UTF-8，不是 backslashreplace 的 \\u 字樣。"""
    p = run_py("engine_matrix.py", tmp_path, "--compare", "有線", "藍牙", env_extra={"PYTHONIOENCODING": "cp950"})
    err = p.stderr.decode("utf-8")
    assert p.returncode == 2 and "不認得的收音標籤：有線" in err


# ======== 5. record_source／live_asr 正規化；--compare 認得資料裡的收音 ========

def test_5_record_source_case_and_alias(tmp_path):
    """報告：一場 Bluetooth、一場 other → cells 原本 ['Bluetooth','other']，compare 那列 B 邊看不到。"""
    write_e2e(tmp_path, "e2e_a.json", source="other")
    write_e2e(tmp_path, "e2e_b.json", source="Bluetooth")
    write_e2e(tmp_path, "e2e_c.json", source=" BT ", engine="whisper")
    runs, _ = em.collect([tmp_path], FIXDIR)
    cl = em.cells(runs)
    assert sorted({c["source"] for c in cl}) == ["bluetooth", "other"]
    cmp = em.compare(cl, "other", "bluetooth")
    (r,) = [r for r in cmp["rows"] if r["engine"] == "qwen06"]
    assert r["a"] == 0.0 and r["b"] == 0.0 and r["diff"] == 0.0
    md = em.render_md(cl, {})
    assert "Bluetooth" not in md


def test_5_live_asr_case(tmp_path):
    """Whisper 和 whisper 原本是兩欄。"""
    write_e2e(tmp_path, "e2e_a.json", engine="Whisper")
    write_e2e(tmp_path, "e2e_b.json", engine="whisper")
    runs, _ = em.collect([tmp_path], FIXDIR)
    (c,) = em.cells(runs)
    assert c["engine"] == "whisper" and c["n"] == 2


def test_5_compare_accepts_source_seen_in_data(tmp_path, capsys):
    """resolve_source 的 extra：main 原本沒傳，資料裡有的 hdmi 也被拒。"""
    write_e2e(tmp_path, "e2e_a.json", source="other")
    write_e2e(tmp_path, "e2e_b.json", source="HDMI")
    assert em.main([str(tmp_path), "--compare", "other", "hdmi"]) == 0
    assert capsys.readouterr().out.startswith("# 收音比較：數位 (null sink／檔案直送) → hdmi")
    with pytest.raises(SystemExit) as e:
        em.main([str(tmp_path), "--compare", "other", "spdif"])
    assert e.value.code == 2


# ======== 6. fixture_lang 正規化 ========

@pytest.mark.parametrize("v,want", [("zh-TW", "zh"), ("zh_Hant", "zh"), ("zh-Hant", "zh"), (" ZH-tw ", "zh"),
                                    ("cmn", "zh"), ("yue-HK", "yue"), ("ja", "ja"), ("en_US", "en")],
                         ids=["zh-TW", "zh_Hant", "zh-Hant", "upper", "cmn", "yue-HK", "ja", "en_US"])
def test_6_fixture_lang_normalized(v, want):
    assert em.fixture_lang("x", {"lang": v}) == want
    assert em.fixture_lang("x", {"language": v}) == want


def test_6_review_example_detect(tmp_path):
    """報告：detect(同一句, fixture_lang("x", {"lang": "zh-TW"})) 原本抓不到 (lang＝zh-tw → 以詞算)。"""
    assert ra.detect(ZH, "zh", OPTS) is not None
    assert ra.detect(ZH, em.fixture_lang("x", {"lang": "zh-TW"}), OPTS) is not None


def test_6_engine_matrix_zh_tw_fixture_uses_cer(tmp_path):
    wj(tmp_path / "fx" / "talk_tw.json", {"lang": "zh-TW", "lines": [[0, "我們開始開會"]]})
    write_e2e(tmp_path / "in", "e2e_a.json", fixture="talk_tw", transcript="我們開始開會")
    runs, _ = em.collect([tmp_path / "in"], tmp_path / "fx", score=lambda ref, hyp, lang: 0.0)
    assert [(r["lang"], r["metric"]) for r in runs] == [("zh", "CER")]


# ======== 7. 門檻參數檢查 ========

@pytest.mark.parametrize("args", [
    ["--min-len-char", "0"], ["--min-len-char", "-1"], ["--min-len-word", "0"], ["--max-span", "0"],
    ["--max-span", "-3"], ["--max-gap-char", "-1"], ["--max-gap-word", "-1"], ["--ref-window", "0"],
    ["--min-len-char", "x"],
], ids=["mlc0", "mlc-1", "mlw0", "span0", "span-3", "gapc-1", "gapw-1", "win0", "mlc_x"])
def test_7_bad_thresholds_rejected(tmp_path, capsys, args):
    wj(tmp_path / "r" / "e2e.json", {"metrics": {"asr_language": "zh"}, "raws": [ZH]})
    with pytest.raises(SystemExit) as e:
        ra.main([str(tmp_path / "r"), "--fixtures", str(tmp_path / "nofx"), *args])
    assert e.value.code == 2
    assert args[0] in capsys.readouterr().err


def test_7_boundary_values_ok(tmp_path, capsys):
    """邊界：min_len 1、max_span 1、max_gap 0、ref_window 1 都合法，不當掉。"""
    wj(tmp_path / "r" / "e2e.json", {"metrics": {"asr_language": "zh"}, "raws": [ZH]})
    assert ra.main([str(tmp_path / "r"), "--fixtures", str(tmp_path / "nofx"), "--min-len-char", "1", "--max-gap-char", "0",
                    "--max-span", "1", "--min-len-word", "1", "--max-gap-word", "0", "--ref-window", "1"]) == 0
    assert "max_span=1" in capsys.readouterr().out


# ======== 8. 根目錄重疊去重 ========

def test_8_overlapping_roots_counted_once(tmp_path):
    """報告：audit([r, r/sub]) 原本 files 2、hits 2。"""
    r = tmp_path / "runs"
    wj(r / "sub" / "e2e.json", {"metrics": {"asr_language": "ja"}, "raws": [JA]})
    res = ra.audit([str(r), str(r / "sub")], None, OPTS)
    assert res["files"] == 1 and len(res["hits"]) == 1
    res = ra.audit([str(r / "sub"), str(r)], None, OPTS)
    assert res["files"] == 1 and len(res["hits"]) == 1


def test_8_same_root_twice_and_trailing_slash(tmp_path):
    r = tmp_path / "runs"
    wj(r / "e2e.json", {"metrics": {"asr_language": "ja"}, "raws": [JA]})
    res = ra.audit([str(r), str(r) + "/", str(r)], None, OPTS)
    assert res["files"] == 1 and len(res["hits"]) == 1


# ======== 9. repeat_audit --md ========

def test_9_md_written_utf8(tmp_path):
    wj(tmp_path / "r" / "e2e.json", {"metrics": {"asr_language": "ja"}, "raws": [JA]})
    md = tmp_path / "report.md"
    p = run_py("repeat_audit.py", tmp_path / "r", "--fixtures", tmp_path / "nofx", "--md", md)
    assert p.returncode == 0, p.stderr.decode("utf-8")
    text = md.read_bytes().decode("utf-8")                 # 嚴格 UTF-8，沒有 BOM
    assert not text.startswith(BOM) and "私の動画を見" in text
    assert text == p.stdout.decode("utf-8").replace("\r\n", "\n")


# ======== 10. 說明：mtime 要保留 (只補說明、不改行為) ========

def test_10_help_and_docstring_mention_mtime_copy():
    assert "scp -p" in em.__doc__ and "mtime" in em.__doc__
    p = run_py("engine_matrix.py", "--help")
    out = p.stdout.decode("utf-8")
    assert p.returncode == 0 and "scp -p" in out and "「最新一場」也看 mtime" in out
