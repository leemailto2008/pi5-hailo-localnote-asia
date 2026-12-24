"""P214：tools/e2e/engine_audit.py、minutes_num_audit.py 照 subclaude 兩份交叉審 (e8e50d8 的 repeat_audit／engine_matrix、
outro_audit／punct_audit) 的清單自審自修。

每一項先寫舊版 (cb41f60) 會失敗的重現測試，再修 (哪些在舊版失敗寫在 P214 報告)。
- 根目錄不存在／不是目錄／0 份檔：stderr 寫原因，--strict 結束碼 2；萬用字元自己展開 (audit_common.expand_roots)。
- 讀檔 utf-8-sig (minutes_num_audit 原本 utf-8，有 BOM 的檔被當壞檔)。
- 略過目錄照 audit_common.SKIP_DIRS／walk；根目錄重疊或 symlink 同一個檔只算一次。
- 語系直接呼叫 punct_audit.detect_lang (含 P211 目錄樣式、0c4eb9a 的 e2e_<N>min.json、ecac17d 的 e2e_<小數>min.json、
  fixture 檔的 lang 欄)；--json 每份檔帶 path／lang／lang_source。
- --help 在 cp950 被重導 (子行程、stdout 接管線) 不當掉。
- 資料裡的值有 | 或換行時不撐破 Markdown 表 (engine_audit)；例子的 \\r 換掉 (minutes_num_audit)。
合成資料 (tmp_path) 和 repo fixtures；未用真實資料驗證；未在 Windows／Pi 驗證。測試執行時不呼叫 git。
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
E2E = HERE.parent / "tools" / "e2e"
sys.path.insert(0, str(E2E))
import audit_common  # noqa: E402
import engine_audit as ea  # noqa: E402
import minutes_num_audit as mna  # noqa: E402
import punct_audit  # noqa: E402

FX_REPO = E2E / "fixtures"
PC229 = ("Qwen3-ASR-0.6B（antirez/qwen-asr，CPU 2 執行緒；即時切片） 246 段、"
         "faster-whisper small int8（CPU，beam 1） 8 段")
TOOLS = {"engine": ea, "minutes": mna}


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    for k in list(os.environ):
        if k.startswith("PI5_"):
            monkeypatch.delenv(k)


def _w(path, obj, bom=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    s = obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False)
    path.write_bytes((b"\xef\xbb\xbf" if bom else b"") + s.encode("utf-8"))


def _eng(lang="ar", **kw):
    d = {"metrics": {"stt_engine": PC229, "live_asr": "qwen06", "asr_language": lang, "record_source": "bluetooth"}}
    d.update(kw)
    return d


def _min(lang=None, summary="- 預算 500萬", transcript="預算兩百萬", **kw):
    d = {"summary": summary, "transcript": transcript}
    if lang is not None:
        d["metrics"] = {"asr_language": lang}
    d.update(kw)
    return d


def _data(tool, **kw):
    return _eng(**kw) if tool == "engine" else _min(**kw)


def _rows(tool, res):
    return res["files"]


def _read_json(p):
    return json.loads(Path(p).read_text(encoding="utf-8-sig"))


# ---------------------------------------------------------------- 根目錄、0 份檔、萬用字元 (清單 RA#2、OP#5)
@pytest.mark.parametrize("tool", ["engine", "minutes"])
def test_missing_root_strict_rc2(tmp_path, capsys, tool):
    mod = TOOLS[tool]
    assert mod.main([str(tmp_path / "nope"), "--strict"]) == 2
    err = capsys.readouterr().err
    assert "根目錄不存在" in err and "結束碼 2" in err
    assert mod.main([str(tmp_path / "nope")]) == 0                   # 沒加 --strict 照舊 0
    assert "沒有一個根目錄能用" in capsys.readouterr().err


@pytest.mark.parametrize("tool", ["engine", "minutes"])
def test_empty_root_strict_rc2(tmp_path, capsys, tool):
    (tmp_path / "run").mkdir()
    _w(tmp_path / "run" / "other.json", {"x": 1})                    # 名稱不符，不收
    assert TOOLS[tool].main([str(tmp_path / "run"), "--strict"]) == 2
    assert "一個 e2e_*.json" in capsys.readouterr().err


@pytest.mark.parametrize("tool", ["engine", "minutes"])
def test_only_bad_files_is_not_empty(tmp_path, tool):
    """找到檔、只是全被跳過：不是「什麼都沒掃到」，--strict 不回 2 (和 punct_audit 一致)。"""
    _w(tmp_path / "e2e_bad.json", "{bad")
    assert TOOLS[tool].main([str(tmp_path), "--strict"]) == 0


@pytest.mark.parametrize("tool", ["engine", "minutes"])
def test_file_as_root_warns_not_dir(tmp_path, capsys, tool):
    _w(tmp_path / "e2e_a.json", _data(tool))
    assert TOOLS[tool].main([str(tmp_path / "e2e_a.json"), "--strict"]) == 2
    assert "不是目錄" in capsys.readouterr().err


@pytest.mark.parametrize("tool", ["engine", "minutes"])
def test_glob_root_expanded(tmp_path, capsys, tool):
    for i in (1, 2):
        _w(tmp_path / f"run{i}" / "e2e_a.json", _data(tool, summary=f"- 預算 {i}00萬") if tool == "minutes" else _data(tool))
    out = tmp_path / "o.json"
    rc = TOOLS[tool].main([str(tmp_path / "run*"), "--json", str(out)])
    assert rc == 0
    files = sorted(r["file"] for r in _read_json(out)["files"])
    assert files == ["run1/e2e_a.json", "run2/e2e_a.json"]
    assert "不存在" not in capsys.readouterr().err


# ---------------------------------------------------------------- 根目錄重疊、symlink (清單 RA#8)
@pytest.mark.parametrize("tool", ["engine", "minutes"])
def test_overlapping_roots_counted_once(tmp_path, tool):
    _w(tmp_path / "sub" / "e2e_a.json", _data(tool))
    res = TOOLS[tool].audit([str(tmp_path), str(tmp_path / "sub")])
    assert len(res["files"]) == 1
    if tool == "minutes":
        assert res["skipped"] == 0 and res["by_lang"]["unknown"]["files"] == 1   # 舊版：第二次算成「重複」跳過


@pytest.mark.parametrize("tool", ["engine", "minutes"])
def test_symlink_same_file_counted_once(tmp_path, tool):
    _w(tmp_path / "a" / "e2e_a.json", _data(tool))
    try:
        os.symlink(tmp_path / "a", tmp_path / "b", target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("這個環境不能建 symlink (Windows 沒開發人員模式)")
    res = TOOLS[tool].audit([str(tmp_path / "a"), str(tmp_path / "b")])
    assert len(res["files"]) == 1


# ---------------------------------------------------------------- SKIP_DIRS (清單 OP#3)
@pytest.mark.parametrize("tool", ["engine", "minutes"])
def test_skip_dirs_shared(tmp_path, tool):
    for d in (".git", ".cc_scratch", "__pycache__", "node_modules", "pt_tmp_9", "ok"):
        _w(tmp_path / d / "e2e_a.json", _data(tool, summary=f"- {d} 3 人") if tool == "minutes" else _data(tool))
    res = TOOLS[tool].audit([str(tmp_path)])
    assert [r["file"].split("/", 1)[1] for r in res["files"]] == ["ok/e2e_a.json"]


def test_engine_find_files_uses_audit_common_walk(tmp_path, monkeypatch):
    seen = []
    real = audit_common.walk

    def spy(root, patterns=audit_common.SKIP_DIRS):
        seen.append(patterns)
        return real(root, patterns)
    monkeypatch.setattr(audit_common, "walk", spy)
    _w(tmp_path / "e2e_a.json", _eng())
    assert len(ea.find_files([str(tmp_path)])) == 1
    assert seen == [audit_common.SKIP_DIRS]


# ---------------------------------------------------------------- BOM (清單 RA#3、OP#4)
@pytest.mark.parametrize("tool", ["engine", "minutes"])
def test_bom_result_json(tmp_path, tool):
    _w(tmp_path / "e2e_a.json", _data(tool), bom=True)
    res = TOOLS[tool].audit([str(tmp_path)])
    assert len(res["files"]) == 1 and res["skipped"] in (0, {})


@pytest.mark.parametrize("tool", ["engine", "minutes"])
def test_bom_fixture_lang_field(tmp_path, tool):
    fx = tmp_path / "fx"
    _w(fx / "podcast_tokyo.json", {"lang": "ja", "lines": [[0, "テスト"]]}, bom=True)
    data = _data(tool, fixture="podcast_tokyo")
    if tool == "engine":
        data["metrics"]["asr_language"] = "auto"
    _w(tmp_path / "runs" / "e2e_x.json", data)
    out = tmp_path / "o.json"
    assert TOOLS[tool].main([str(tmp_path / "runs"), "--fixtures", str(fx), "--json", str(out)]) == 0
    r = _read_json(out)["files"][0]
    assert (r["lang"], r["lang_source"]) == ("ja", "fixture")


# ---------------------------------------------------------------- 語系 = punct_audit.detect_lang (清單 RA#1、RA#6、OP#6、OP#7)
# (相對路徑, 根目錄名, metrics.asr_language (None＝不寫), fixture 欄, 預期 (lang, lang_source))
LANG_CASES = [
    ("e2e_3min.json", "smoke2_zh", None, None, ("zh", "filename")),                      # 0c4eb9a
    ("e2e_0.5min.json", "runs", None, None, ("zh", "filename")),                         # ecac17d 小數
    ("e2e_N2b_tr_en/e2e_3min.json", "runs", None, None, ("zh", "filename")),             # 檔名先於目錄
    ("latency_ms/e2e_1.json", "runs", None, None, ("unknown", "none")),                  # P211：ms 不是馬來文
    ("meeting_ja_x/e2e_1.json", "runs", None, None, ("ja", "dir")),
    ("bt_ko_suite/e2e_1.json", "runs", None, None, ("ko", "dir")),
    ("qwen06_ar_meeting_ar_short/e2e_1.json", "runs", None, None, ("ar", "dir")),
    ("ja/e2e_1.json", "runs", None, None, ("ja", "dir")),
    ("e2e_1.json", "bt_es_suite", None, None, ("es", "dir")),                            # 根目錄名
    ("e2e_en_1.json", "bt_ko_suite", None, None, ("en", "filename")),
    ("e2e_1.json", "runs", "zh-TW", None, ("zh", "metrics")),
    ("e2e_1.json", "runs", "cmn", None, ("zh", "metrics")),
    ("e2e_1.json", "runs", "auto", None, ("unknown", "none")),
    ("ja/e2e_1.json", "runs", "jp", None, ("ja", "metrics?jp>dir")),                     # P211：不認得的值往下猜
    ("e2e_1.json", "runs", "auto-detect", None, ("unknown", "metrics?auto-detect>none")),
    ("bt_ko_suite/e2e_1.json", "runs", None, "meeting_10min", ("zh", "fixture")),        # P184b
    ("bt_ko_suite/e2e_1.json", "runs", None, "meeting_en_short", ("en", "fixture")),
    ("bt_ko_suite/e2e_1.json", "runs", None, "x/meeting_ja_short.json", ("ja", "fixture")),
    ("e2e_1.json", "runs", None, "podcast_tokyo", ("unknown", "none")),                  # P211：不再一律 zh
    ("e2e_1.json", "runs", None, "fx_custom_ja", ("ja", "fixture")),                     # 讀 fixture 檔的 lang 欄
    ("e2e_1.json", "runs", None, "fx_custom_zhtw", ("zh", "fixture")),                   # lang 欄 zh-TW 正規化
    ("meeting_30min/e2e_bt_1.json", "bt_meeting_30min", "auto", "fx_custom_ja", ("ja", "fixture")),   # RA#1 那個例子
    ("e2e_1.json", "runs", None, "fx_nolang", ("unknown", "none")),
    ("e2e_1.json", "runs", None, "meeting_5min", ("zh", "fixture")),
]
LANG_IDS = [f"L{i:02d}" for i in range(len(LANG_CASES))]


def _fx_dir(tmp_path):
    fx = tmp_path / "fx"
    for p in FX_REPO.glob("*.json"):
        (fx / p.name).parent.mkdir(parents=True, exist_ok=True)
        (fx / p.name).write_bytes(p.read_bytes())
    _w(fx / "fx_custom_ja.json", {"lang": "ja", "lines": [[0, "テスト"]]})
    _w(fx / "fx_custom_zhtw.json", {"lang": "zh-TW", "lines": [[0, "測試"]]})
    _w(fx / "fx_nolang.json", {"lines": [[0, "x"]]})
    return fx


@pytest.mark.parametrize("tool", ["engine", "minutes"])
@pytest.mark.parametrize("case", LANG_CASES, ids=LANG_IDS)
def test_lang_matches_detect_lang(tmp_path, tool, case):
    rel, root_name, asr, fixture, want = case
    fx = _fx_dir(tmp_path)
    root = tmp_path / "data" / root_name
    data = _data(tool)
    if tool == "engine":
        if asr is None:
            del data["metrics"]["asr_language"]
        else:
            data["metrics"]["asr_language"] = asr
    elif asr is not None:
        data["metrics"] = {"asr_language": asr}
    if fixture is not None:
        data["fixture"] = fixture
    _w(root / rel, data)
    res = TOOLS[tool].audit([str(root)], str(fx))
    assert len(res["files"]) == 1, res
    r = res["files"][0]
    direct = punct_audit.detect_lang(data, rel, root_name, audit_common.Fixtures(fx))
    assert (r["lang"], r["lang_source"]) == direct == want
    assert r["path"] == str(root).replace(os.sep, "/") + "/" + rel
    assert r["file"] == f"{root_name}/{rel}"


def test_engine_keeps_raw_asr_language(tmp_path):
    _w(tmp_path / "ja" / "e2e_1.json", _eng(lang="jp"))
    r = ea.audit([str(tmp_path)])["files"][0]
    assert r["asr_language"] == "jp" and (r["lang"], r["lang_source"]) == ("ja", "metrics?jp>dir")


def test_lang_does_not_change_engine_verdict(tmp_path):
    for i, lang in enumerate(("ar", "jp", "auto", "zh-TW")):
        _w(tmp_path / f"e2e_{i}.json", _eng(lang=lang))
    assert [r["verdict"] for r in ea.audit([str(tmp_path)])["files"]] == ["錯"] * 4


def test_minutes_unknown_lang_still_normalized_as_zh(tmp_path):
    _w(tmp_path / "runs" / "e2e_1.json", _min())
    res = mna.audit([str(tmp_path / "runs")])
    assert res["by_lang"]["unknown"]["missing"] == 1 and res["files"][0]["missing"] == ["5000000"]


def test_minutes_default_fixtures_from_cli(tmp_path):
    """main 不給 --fixtures 時用 tools/e2e/fixtures (repo 的 meeting_ja_short 有 lang 欄)。"""
    _w(tmp_path / "runs" / "e2e_1.json", _min(summary="- 3 人", transcript="三人", fixture="meeting_ja_short"))
    out = tmp_path / "o.json"
    assert mna.main([str(tmp_path / "runs"), "--json", str(out)]) == 0
    assert _read_json(out)["files"][0]["lang"] == "ja"


# ---------------------------------------------------------------- --json 欄位、跳過原因
def test_minutes_json_fields_and_skip_reasons(tmp_path):
    _w(tmp_path / "e2e_ok.json", _min())
    _w(tmp_path / "e2e_dup.json", _min())
    _w(tmp_path / "e2e_bad.json", "not json")
    _w(tmp_path / "e2e_list.json", "[1]")
    _w(tmp_path / "e2e_nosum.json", {"transcript": "x"})
    _w(tmp_path / "e2e_nl.json", _min(lang="nl", summary="- 5 punten", transcript="vijf punten"))
    out = tmp_path / "o.json"
    assert mna.main([str(tmp_path), "--json", str(out)]) == 0
    d = _read_json(out)
    assert d["skipped"] == 5
    assert d["skipped_reasons"] == {"bad_json": 1, "duplicate": 1, "no_num_norm_lang": 1, "no_summary_or_transcript": 1,
                                    "not_object": 1}
    assert [set(r) >= {"path", "file", "lang", "lang_source"} for r in d["files"]] == [True]


@pytest.mark.parametrize("asr,want", [("nl", None), ("id", None), ("nl-NL", None), ("de", "de"), ("de-DE", "de"), ("jp", "ja"), ("auto-detect", "unknown")],
                         ids=["nl", "id", "nlNL", "de", "deDE", "jp", "autodetect"])
def test_minutes_unsupported_metrics_lang_skipped(tmp_path, asr, want):
    """12-14 原意：nl／id 等沒有數字統一的語系跳過 (12-24 起德文有數字統一，照算)。P211 起 detect_lang 回 unknown，舊版 (cb41f60) 把它當中文算。
    jp 不認得但目錄 ja/ 猜得到 → 照 ja 算 (nl 放在 ja/ 底下也一樣照 detect_lang 判 ja，見報告待決)。"""
    _w(tmp_path / ("ja" if want == "ja" else "runs") / "e2e_1.json", _min(lang=asr, summary="- 5 Punkte", transcript="fünf Punkte"))
    res = mna.audit([str(tmp_path)])
    if want is None:
        assert res["files"] == [] and res["skipped_reasons"] == {"no_num_norm_lang": 1}
    else:
        assert [r["lang"] for r in res["files"]] == [want]


def test_json_written_with_lf(tmp_path):
    for mod, data in ((ea, _eng()), (mna, _min())):
        _w(tmp_path / "e2e_a.json", data)
        out = tmp_path / f"o_{mod.__name__}.json"
        assert mod.main([str(tmp_path), "--json", str(out)]) == 0
        assert b"\r\n" not in out.read_bytes()


# ---------------------------------------------------------------- 表格、例子 (清單 OP#9 one_line)
def test_engine_markdown_cells_escaped(tmp_path, capsys):
    d = _eng()
    d["metrics"]["record_source"] = "blue|tooth\r\nx"
    d["metrics"]["asr_language"] = "a|r"
    _w(tmp_path / "e2e_a.json", d)
    assert ea.main([str(tmp_path)]) == 0
    lines = [ln for ln in capsys.readouterr().out.splitlines() if ln.startswith("| ") and "e2e_a.json" in ln]
    assert len(lines) == 1 and lines[0].count("|") == 7
    assert "blue／tooth  x" in lines[0]


def test_minutes_example_context_no_cr(tmp_path):
    _w(tmp_path / "e2e_a.json", _min(summary="摘要\r\n- 預算\t500 人\r\n結尾", transcript="預算兩百人"))
    ex = mna.audit([str(tmp_path)])["examples"]["unknown"][0]
    assert ex["missing"] == ["500"] and "\r" not in ex["context"] and "\t" not in ex["context"] and "\n" not in ex["context"]
    assert ex["file"] == f"{tmp_path.name}/e2e_a.json"


# ---------------------------------------------------------------- --help 在 cp950 被重導 (清單 RA#4)
@pytest.mark.parametrize("script", ["engine_audit.py", "minutes_num_audit.py"])
def test_help_cp950_piped(script):
    """故意用 PYTHONIOENCODING=cp950 重現 zh-TW Windows 的重導；輸出照工具自己 reconfigure 的 UTF-8 解。"""
    env = {k: v for k, v in os.environ.items() if not k.startswith("PI5_")}
    env["PYTHONIOENCODING"] = "cp950"
    p = subprocess.run([sys.executable, str(E2E / script), "--help"], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       env=env, timeout=60)
    assert p.returncode == 0, p.stderr.decode("utf-8", "replace")
    out = p.stdout.decode("utf-8")
    assert "--strict" in out and "--fixtures" in out and "usage" in out


@pytest.mark.parametrize("tool", ["engine", "minutes"])
def test_help_text_encodable_cp950(tool, capsys):
    """就算被別的程式 import 後直接呼叫 main (沒經過 __main__ 的 reconfigure)，說明文字也要 cp950 編得出來。"""
    with pytest.raises(SystemExit):
        TOOLS[tool].main(["--help"])
    out = capsys.readouterr().out
    out.encode("cp950")


# ---------------------------------------------------------------- 原有行為不變
def test_engine_strict_error_still_rc1(tmp_path):
    _w(tmp_path / "e2e_a.json", _eng())
    assert ea.main([str(tmp_path), "--strict"]) == 1


def test_minutes_strict_with_missing_numbers_rc0(tmp_path):
    _w(tmp_path / "e2e_a.json", _min())
    assert mna.main([str(tmp_path), "--strict"]) == 0                # --strict 只管「什麼都沒掃到」
