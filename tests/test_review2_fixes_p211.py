"""P211：PC subclaude 第二份交叉審 (REVIEW_localnote_e8e50d8_outro_audit_punct_audit) 9 項的重現測試。
每項照審查報告的重現例子寫 (舊版 4e130db 失敗、新版通過；第 4 項 P210 已修，只補 outro_audit 自己的 BOM 測試)。
全部用 tmp_path 的合成資料；不呼叫 git、不連網路。outro_audit 用 repo 的 hailo_whisper.engine (同 test_outro_audit.py)。
未在 Windows／Pi 驗證；未用真實結果驗證。"""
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
import engine_matrix as em  # noqa: E402
import outro_audit as oa  # noqa: E402
import punct_audit as pa  # noqa: E402
import repeat_audit as ra  # noqa: E402
from hailo_whisper import engine  # noqa: E402

OPTS = dict(ra.DEFAULTS)
JA_REP = "私の動画を見ることができる私の動画を見"


@pytest.fixture(autouse=True)
def _clear_pi5(monkeypatch):
    for k in [k for k in os.environ if k.startswith("PI5_")]:
        monkeypatch.delenv(k)


def wj(path, obj, bom=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    text = obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False)
    path.write_text(text, encoding="utf-8-sig" if bom else "utf-8")
    return path


def fixture(folder, name, lines, lang=None):
    d = {"lines": lines}
    if lang:
        d["lang"] = lang
    return wj(folder / f"{name}.json", d)


# ───────────────────────── 1. 同一片的 wraw／raw／text 只算一片 (只改 repeat_audit)
def test_1_review_example_one_slice_counted_once(tmp_path):
    """報告第 1 點：一片、wraw 和 raw 只差句尾的「。」→ 原本 texts 2、hits 2。"""
    wj(tmp_path / "r" / "a.json", {"metrics": {"asr_language": "ja"},
                                   "slices": [{"wraw": JA_REP, "raw": JA_REP + "。"}]})
    res = ra.audit([str(tmp_path / "r")], None, OPTS)
    assert res["texts"] == 1 and res["langs"]["ja"]["texts"] == 1 and res["langs"]["ja"]["hit_texts"] == 1
    assert [(h["piece"], h["slice"]) for h in res["hits"]] == [(1, 0)]
    assert res["hits"][0]["text"] == JA_REP                                # wraw 優先


def test_1_outro_still_reads_every_field(tmp_path):
    """outro_audit 計數不改：wraw 有片尾字樣、raw 是拿掉後的，兩欄都看 (texts 2)。"""
    wj(tmp_path / "r" / "a.json", {"slices": [{"wraw": "We finish. Thanks for watching!", "raw": "We finish."}]})
    res = oa.audit([str(tmp_path / "r")], None, None, engine)
    assert res["texts"] == 2 and res["groups"]["latin"]["count"] == 1


def test_1_texts_of_semantics_unchanged():
    data = {"raws": ["A", "B", "A"], "raw": "C", "slices": [{"wraw": "D", "raw": "E", "text": "B"}, {"raw": 5}, "x"]}
    assert oa.texts_of(data) == (["A", "B", "C", "D", "E"], 2)


@pytest.mark.parametrize("data,want,skipped", [
    ({"slices": [{"wraw": "w", "raw": "r", "text": "t"}]}, [("w", 0)], 0),
    ({"slices": [{"wraw": "", "raw": "r", "text": "t"}]}, [("r", 0)], 0),                 # wraw 空 → raw
    ({"slices": [{"wraw": 3, "text": "t"}]}, [("t", 0)], 1),                              # wraw 型別不對 → 跳過計數、取 text
    ({"slices": [{"text": "x"}, {"text": "x"}]}, [("x", 0), ("x", 1)], 0),                 # 不同片同文字各算一片
    ({"raws": ["r0", "w1"], "slices": [{"wraw": "w0", "raw": "r0"}, {"wraw": "w1"}]}, [("w0", 0), ("w1", 1)], 0),   # 頂層和片任一欄相同不重算
    ({"raws": ["a", "a"], "raw": "b"}, [("a", None), ("b", None)], 0),                      # 頂層照舊各算一段 (相同只算一次)
    ({"raws": "bad", "slices": 7}, [], 1),                                                  # slices 整數＝片數
    ([], [], 1),
], ids=["wraw_first", "empty_wraw", "bad_wraw", "same_text_two_slices", "top_dup_of_slice", "top_level", "bad_raws", "not_dict"])
def test_1_pieces_of_rules(data, want, skipped):
    assert ra.pieces_of(data) == (want, skipped)


# ───────────────────────── 2. texts_of 去重 O(n)
class _CountEq(str):
    calls = 0

    def __eq__(self, other):
        _CountEq.calls += 1
        return str.__eq__(self, other)

    __hash__ = str.__hash__


def test_2_texts_of_dedupe_linear():
    """報告第 2 點：list 上 `in` 是 O(n²) (6,000 片 2.8 s)。用計數的 __eq__ 量比較次數 (不靠時間)。"""
    n = 3000
    data = {"slices": [{"wraw": _CountEq(f"w{i}"), "raw": _CountEq(f"r{i}"), "text": _CountEq(f"t{i}")} for i in range(n)]}
    _CountEq.calls = 0
    out, sk = oa.texts_of(data)
    assert len(out) == 3 * n and sk == 0
    assert _CountEq.calls < 10 * n                                          # 原本約 (3n)²/2 ≈ 4,000 萬次


def test_2_texts_of_order_kept():
    data = {"raws": ["c", "a"], "slices": [{"wraw": "b", "raw": "a"}, {"text": "c"}, {"raw": "d"}]}
    assert oa.texts_of(data)[0] == ["c", "a", "b", "d"]


# ───────────────────────── 3. 略過目錄的規則統一
SKIPPED = (".cc_scratch", ".git", "__pycache__", "pt_tmp_1", "node_modules")


def _skip_tree(root):
    for d in ("",) + SKIPPED:
        wj(root / d / "e2e_x.json", {"raws": ["x"], "transcript": "x", "state": "done"})


def test_3_review_example_all_tools_skip_same_dirs(tmp_path):
    """報告第 3 點：同一個根目錄、四個子目錄各一個 e2e_x.json。"""
    _skip_tree(tmp_path)
    assert list(oa.iter_json([str(tmp_path)])) == [str(tmp_path).replace(os.sep, "/") + "/e2e_x.json"]
    assert [rel for _, rel in pa.find_files([str(tmp_path)])] == ["e2e_x.json"]
    assert [p.name for p in em.find_reports([tmp_path])] == ["e2e_x.json"] and em.find_reports([tmp_path])[0].parent == tmp_path
    assert ra.audit([str(tmp_path)], None, OPTS)["files"] == 1


def test_3_one_definition():
    assert pa.EXCLUDE_DIRS is audit_common.SKIP_DIRS and em.SKIP_DIRS is audit_common.SKIP_DIRS
    assert set(audit_common.SKIP_DIRS) == {".git", ".cc_scratch", "__pycache__", "pt_tmp*", "node_modules"}
    assert audit_common.skip_dir("pt_tmp_12141858") and not audit_common.skip_dir("pt_run") and not audit_common.skip_dir("git")


def test_3_file_patterns_unchanged(tmp_path):
    """收哪些檔維持各自原樣：outro／repeat 所有 *.json、punct e2e_*.json、engine_matrix e2e*.json。"""
    for n in ("e2e_a.json", "e2eb.json", "x.live_whisper.json", "suite.json", "notes.txt"):
        wj(tmp_path / n, {"raws": ["x"]})
    assert [p.rsplit("/", 1)[1] for p in oa.iter_json([str(tmp_path)])] == ["e2e_a.json", "e2eb.json", "suite.json", "x.live_whisper.json"]
    assert [rel for _, rel in pa.find_files([str(tmp_path)])] == ["e2e_a.json"]
    assert [p.name for p in em.find_reports([tmp_path])] == ["e2e_a.json", "e2eb.json"]


# ───────────────────────── 4. BOM (outro_audit 自己的測試；P210 已改 utf-8-sig)
def test_4_review_example_result_json_with_bom(tmp_path):
    """報告第 4 點：結果 JSON 有 BOM → 原本 files 1、texts 0、skipped 1、latin 0。"""
    wj(tmp_path / "r" / "a.json", {"raws": ["We finish. Thanks for watching!"]}, bom=True)
    res = oa.audit([str(tmp_path / "r")], None, None, engine)
    assert (res["files"], res["texts"], res["skipped"], res["groups"]["latin"]["count"]) == (1, 1, 0, 1)


def test_4_fixture_with_bom(tmp_path):
    wj(tmp_path / "fx" / "meeting_x.json", {"lines": [["A", "See you. Thanks for watching!"]]}, bom=True)
    refs, bad = oa.fixture_refs(str(tmp_path / "fx"))
    assert bad == 0 and refs == [("meeting_x.json", 1, "See you. Thanks for watching!")]


# ───────────────────────── 5. 結束碼與萬用字元
def test_5_review_example_outro_strict_missing_rc2(tmp_path, capsys):
    """報告第 5 點：根目錄、fixtures 都不存在 + --strict → 原本 rc 0。"""
    rc = oa.main([str(tmp_path / "no_root"), "--fixtures", str(tmp_path / "no_fx"), "--strict"])
    err = capsys.readouterr().err
    assert rc == 2 and "根目錄不存在" in err and "沒有一個根目錄能用" in err and "0 句參考稿" in err


def test_5_outro_without_strict_still_0_but_warns(tmp_path, capsys):
    (tmp_path / "empty").mkdir()
    fixture(tmp_path / "fx", "meeting_x", [["A", "ok"]])
    assert oa.main([str(tmp_path / "empty"), "--fixtures", str(tmp_path / "fx")]) == 0
    assert "一個 JSON 都沒有" in capsys.readouterr().err


@pytest.mark.parametrize("case", ["no_json", "no_refs"])
def test_5_outro_strict_zero_files_or_refs_rc2(tmp_path, capsys, case):
    (tmp_path / "r").mkdir()
    (tmp_path / "fx").mkdir()
    if case == "no_refs":
        wj(tmp_path / "r" / "a.json", {"raws": ["We finish."]})
    else:
        fixture(tmp_path / "fx", "meeting_x", [["A", "ok"]])
    assert oa.main([str(tmp_path / "r"), "--fixtures", str(tmp_path / "fx"), "--strict"]) == 2
    assert ("一個 JSON 都沒有" if case == "no_json" else "0 句參考稿") in capsys.readouterr().err


def test_5_outro_strict_clean_still_0(tmp_path):
    wj(tmp_path / "r" / "a.json", {"raws": ["We finish."]})
    fixture(tmp_path / "fx", "meeting_x", [["A", "ok"]])
    assert oa.main([str(tmp_path / "r"), "--fixtures", str(tmp_path / "fx"), "--strict"]) == 0


@pytest.mark.parametrize("case", ["missing", "empty", "file_root"])
def test_5_punct_strict_nothing_scanned_rc2(tmp_path, capsys, case):
    root = tmp_path / "r"
    if case == "empty":
        root.mkdir()
        wj(root / "other.json", {"transcript": "x"})                    # 不是 e2e_*.json
    elif case == "file_root":
        root = wj(tmp_path / "e2e_a.json", {"transcript": "x"})
    assert pa.main([str(root), "--strict"]) == 2
    assert pa.main([str(root)]) == 0                                     # 沒加 --strict 照舊 0
    err = capsys.readouterr().err
    assert ("根目錄不存在" if case == "missing" else "一個 e2e_*.json 都沒有" if case == "empty" else "根目錄不是目錄") in err


def test_5_wildcard_expanded_by_tools(tmp_path, capsys):
    """Windows 的 cmd／PowerShell 不展開 *：工具收到字面的 run_* 要自己展開 (共用 audit_common.expand_roots)。"""
    wj(tmp_path / "run_1" / "e2e_a.json", {"transcript": "x", "raws": ["We finish."]})
    wj(tmp_path / "run_2" / "e2e_b.json", {"transcript": "y", "raws": ["Okay."]})
    fixture(tmp_path / "fx", "meeting_x", [["A", "ok"]])
    pat = str(tmp_path / "run_*")
    out = tmp_path / "p.json"
    assert pa.main([pat, "--strict", "--json", str(out)]) == 0
    assert len(json.loads(out.read_text(encoding="utf-8"))["files"]) == 2
    oj = tmp_path / "o.json"
    assert oa.main([pat, "--fixtures", str(tmp_path / "fx"), "--strict", "--json", str(oj)]) == 0
    assert json.loads(oj.read_text(encoding="utf-8"))["files"] == 2
    assert ra.expand_roots is audit_common.expand_roots and em.expand_roots is audit_common.expand_roots


def test_5_punct_cli_subprocess_literal_wildcard(tmp_path):
    """子行程跑 CLI (Windows 規則 1：兩端 UTF-8)，參數用 list 不經 shell，* 原樣傳進去。"""
    wj(tmp_path / "run_ja" / "e2e_a.json", {"metrics": {"asr_language": "ja"}, "transcript": "はい，そうです"})
    env = {k: v for k, v in os.environ.items() if not k.startswith("PI5_")}
    env["PYTHONIOENCODING"] = "utf-8"
    p = subprocess.run([sys.executable, str(E2E / "punct_audit.py"), str(tmp_path / "run_*"), "--strict"],
                       capture_output=True, encoding="utf-8", env=env, timeout=60)
    assert p.returncode == 1 and "| ja | metrics |" in p.stdout            # a 類 1 個 → strict 1 (不是 2)


# ───────────────────────── 6. asr_language 不認得 → 往下猜，來源記原值
@pytest.mark.parametrize("raw,rel,want", [
    ("jp", "ja/e2e_1.json", ("ja", "metrics?jp>dir")),
    ("auto-detect", "e2e_1.json", ("unknown", "metrics?auto-detect>none")),
    ("JP", "e2e_ko_1.json", ("ko", "metrics?JP>filename")),
    ("zh-TW", "e2e_1.json", ("zh", "metrics")),
    ("yue-HK", "e2e_1.json", ("yue", "metrics")),
    ("auto", "e2e_1.json", ("unknown", "none")),                            # auto 照舊不記
], ids=["jp_dir", "auto_detect", "upper_jp", "zh_TW", "yue_HK", "auto"])
def test_6_review_example_asr_language_validated(raw, rel, want):
    """報告第 6 點：jp → ('jp', 'metrics')、auto-detect → ('auto', 'metrics')。"""
    assert pa.detect_lang({"metrics": {"asr_language": raw}}, rel, "runs") == want


def test_6_jp_with_fixture_counts_japanese_categories(tmp_path):
    wj(tmp_path / "e2e_a.json", {"metrics": {"asr_language": "jp"}, "fixture": "meeting_ja_short", "transcript": "はい，そう です"})
    f = pa.audit([str(tmp_path)])["files"][0]
    assert (f["lang"], f["lang_source"]) == ("ja", "metrics?jp>fixture") and f["counts"]["a"] == 1 and f["counts"]["b"] == 1


def test_6_repeat_audit_jp_counts_by_char(tmp_path):
    wj(tmp_path / "r" / "ja" / "a.json", {"metrics": {"asr_language": "jp"}, "raws": [JA_REP]})
    res = ra.audit([str(tmp_path / "r")], None, OPTS)
    assert [(h["lang"], h["lang_src"], h["unit"]) for h in res["hits"]] == [("ja", "metrics?jp>dir", "char")]
    assert res["lang_sources"] == {"dir": 1}


# ───────────────────────── 7. 從名稱猜語系：已知樣式、fixture 的 lang 欄
def test_7_review_example_latency_ms_not_malay():
    """報告第 7 點：目錄叫 latency_ms → 原本 ('ms', 'dir')。"""
    assert pa.detect_lang({}, "latency_ms/e2e_1.json", "runs") == ("unknown", "none")


@pytest.mark.parametrize("d,want", [
    ("ja", "ja"), ("CMN", "zh"), ("meeting_ko_short", "ko"), ("bt_ar_suite", "ar"), ("usb_es", "es"),
    ("qwen06_fr_meeting_fr_short", "fr"), ("sensevoice_yue_talk", "yue"), ("whisper_ms_x", "ms"), ("qwen17_en_long", "en"),
    ("20261217_meeting_ja_short", "ja"),
    ("latency_ms", None), ("ms_run", None), ("run_ja", None), ("es_test", None), ("ar-data", None), ("qwen_ja_x", None),
    ("bt_meeting_30min", None), ("meeting_10min", None),
], ids=lambda x: x if isinstance(x, str) else "none")
def test_7_dir_patterns(d, want):
    assert pa.lang_from_dir(d) == want


def test_7_root_name_uses_same_rule(tmp_path):
    for root, want in (("latency_ms", "unknown"), ("bt_ko_suite", "ko")):
        wj(tmp_path / root / "e2e_x.json", {"transcript": "x"})
        assert pa.audit([str(tmp_path / root)])["files"][0]["lang"] == want


def test_7_review_example_fixture_lang_column(tmp_path):
    """報告第 7 點：{"fixture": "podcast_tokyo"} → 原本一律 ('zh', 'fixture')；fixture 檔有 lang 欄要照它 (同 engine_matrix.fixture_lang)。"""
    fixture(tmp_path / "fx", "podcast_tokyo", [["A", "こんにちは"]], lang="ja")
    fxs = audit_common.Fixtures(tmp_path / "fx")
    assert pa.detect_lang({"fixture": "podcast_tokyo"}, "e2e_1.json", "runs", fxs) == ("ja", "fixture")
    assert pa.detect_lang({"fixture": "podcast_tokyo"}, "e2e_1.json", "runs") == ("unknown", "none")       # 沒有 fixture 檔也不判 zh
    assert pa.detect_lang({"fixture": "podcast_tokyo"}, "bt_ja_x/e2e_1.json", "runs") == ("ja", "dir")
    assert em.fixture_lang("podcast_tokyo", fxs.get("podcast_tokyo")) == "ja"


def test_7_fixture_lang_column_beats_name(tmp_path):
    fixture(tmp_path / "fx", "meeting_ja_odd", [["A", "x"]], lang="ko")
    fxs = audit_common.Fixtures(tmp_path / "fx")
    assert pa.detect_lang({"fixture": "meeting_ja_odd"}, "e2e.json", "r", fxs) == ("ko", "fixture")
    assert em.fixture_lang("meeting_ja_odd", fxs.get("meeting_ja_odd")) == "ko"


@pytest.mark.parametrize("fx", ["meeting_10min", "meeting_240min", "C:\\fx\\meeting_5min.json"])
def test_7_meeting_n_min_still_zh(fx):
    assert pa.detect_lang({"fixture": fx}, "bt_ko_suite/e2e.json", "r") == ("zh", "fixture")


def test_7_repo_fixtures_same_as_engine_matrix():
    """repo 的 24 份 fixture：punct_audit 的 fixture 層 (讀 lang 欄) 和 engine_matrix.fixture_lang 判得一樣。"""
    fxs = audit_common.Fixtures(E2E / "fixtures")
    names = sorted(p.stem for p in (E2E / "fixtures").glob("*.json"))
    assert len(names) >= 24
    for n in names:
        assert pa.detect_lang({"fixture": n}, "e2e.json", "r", fxs) == (em.fixture_lang(n, fxs.get(n)), "fixture"), n


def test_7_json_has_path_lang_source(tmp_path):
    wj(tmp_path / "runs" / "latency_ms" / "e2e_1.json", {"transcript": "x"})
    wj(tmp_path / "runs" / "bt_ja_suite" / "e2e_2.json", {"transcript": "x"})
    out = tmp_path / "o.json"
    assert pa.main([str(tmp_path / "runs"), "--json", str(out)]) == 0
    rows = json.loads(out.read_text(encoding="utf-8"))["files"]
    base = str(tmp_path / "runs").replace(os.sep, "/")
    assert [(r["path"], r["file"], r["lang"], r["lang_source"]) for r in rows] == [
        (base + "/bt_ja_suite/e2e_2.json", "runs/bt_ja_suite/e2e_2.json", "ja", "dir"),
        (base + "/latency_ms/e2e_1.json", "runs/latency_ms/e2e_1.json", "unknown", "none")]


def test_7_punct_main_reads_fixture_lang(tmp_path):
    fixture(tmp_path / "fx", "podcast_tokyo", [["A", "x"]], lang="ja")
    wj(tmp_path / "r" / "e2e_1.json", {"fixture": "podcast_tokyo", "transcript": "はい，そう"})
    out = tmp_path / "o.json"
    assert pa.main([str(tmp_path / "r"), "--fixtures", str(tmp_path / "fx"), "--json", str(out), "--strict"]) == 1
    f = json.loads(out.read_text(encoding="utf-8"))["files"][0]
    assert (f["lang"], f["lang_source"], f["counts"]["a"]) == ("ja", "fixture", 1)


# ───────────────────────── 8. fixture_refs 壞行
def test_8_review_example_string_lines_are_bad(tmp_path):
    """報告第 8 點：{"lines": ["第一句話", "第二句話"]} → 原本 refs [('s.json', 1, '一'), ('s.json', 2, '二')]、bad 0。"""
    wj(tmp_path / "fx" / "s.json", {"lines": ["第一句話", "第二句話"]})
    st = {}
    refs, bad = oa.fixture_refs(str(tmp_path / "fx"), st)
    assert refs == [] and st["bad_lines"] == 2 and bad == 0


def test_8_line_shapes(tmp_path):
    wj(tmp_path / "fx" / "a.json", {"lines": [["t", "好"], ("t", "也好", "x"), {"text": "字典"}, {"t": 1}, ["只有一個"], ["t", 5], {"text": None}, 7]})
    wj(tmp_path / "fx" / "b.json", {"lines": {"0": ["t", "x"]}})            # lines 不是 list → 壞檔
    st = {}
    refs, bad = oa.fixture_refs(str(tmp_path / "fx"), st)
    assert refs == [("a.json", 1, "好"), ("a.json", 2, "也好"), ("a.json", 3, "字典")]
    assert st["bad_lines"] == 5 and bad == 1
    assert oa.fixture_refs(str(tmp_path / "fx"))[0] == refs                 # 不給 stats 也能用 (repeat_audit 舊呼叫法)


def test_8_reports_show_bad_lines(tmp_path, capsys):
    wj(tmp_path / "r" / "a.json", {"raws": ["We finish."]})
    wj(tmp_path / "fx" / "s.json", {"lines": ["第一句話", ["A", "好的。"]]})
    res = oa.audit([str(tmp_path / "r")], str(tmp_path / "fx"), None, engine)
    assert res["refs"] == 1 and res["ref_bad_lines"] == 1 and res["skipped"] == 1
    assert "參考稿壞行 1 行" in oa.render(res).splitlines()[0]
    r2 = ra.audit([str(tmp_path / "r")], str(tmp_path / "fx"), OPTS)
    assert r2["refs"] == 1 and r2["ref_bad_lines"] == 1


def test_8_clean_fixtures_json_keys_unchanged(tmp_path):
    wj(tmp_path / "r" / "a.json", {"raws": ["We finish."]})
    fixture(tmp_path / "fx", "m", [["A", "ok"]])
    res = oa.audit([str(tmp_path / "r")], str(tmp_path / "fx"), None, engine)
    assert "ref_bad_lines" not in res and "壞行" not in oa.render(res)


# ───────────────────────── 9. 小事
def test_9_review_example_fleurs_dev_tsv_rejected(tmp_path, capsys):
    """報告第 9 點：--fleurs-tsv 給 dev.tsv 原本默默讀同資料夾的 test.tsv。"""
    d = tmp_path / "ms_my"
    d.mkdir()
    for n in ("dev.tsv", "test.tsv"):
        (d / n).write_text("1\t1.wav\tSelamat pagi.\tselamat pagi.\tx\t1000\tMALE\n", encoding="utf-8", newline="\n")
    with pytest.raises(ValueError, match="test.tsv"):
        oa.tsv_refs(str(d / "dev.tsv"))
    wj(tmp_path / "r" / "a.json", {"raws": ["x"]})
    assert oa.main([str(tmp_path / "r"), "--fleurs-tsv", str(d / "dev.tsv")]) == 2
    assert "--fleurs-tsv 要給 test.tsv" in capsys.readouterr().err
    assert len(oa.tsv_refs(str(d / "test.tsv"))) == 1 and len(oa.tsv_refs(str(d))) == 1


def test_9_one_line_replaces_cr():
    assert oa.one_line("a\r\nb|c\rd\te") == "a  b\\|c d e"

# ======== 12-18 localnote：e2e_<N>min.json (run_suite --minutes N，中文會議) 判 zh ========
# P211 限縮目錄名猜測後 .228 舊結果 7 份 (smoke2_zh、20261120_112841_zh_sv…) 變 unknown；e2e_N2b_tr_en 原本被判 en (其實是中文會議翻英文)
@pytest.mark.parametrize("rel", ["alt_m3_sv_zh/e2e_3min.json", "20261120_112841_zh_sv/e2e_5min.json", "e2e_N2b_tr_en/e2e_3min.json", "e2e_30min.json"])
def test_e2e_minutes_filename_is_zh(rel):
    assert pa.detect_lang({}, rel, "results") == ("zh", "filename")


@pytest.mark.parametrize("rel", ["x/e2e_10mins.json", "x/e2e_min.json", "x/e2e_meeting_10min.json", "latency_ms/e2e_1.json"])
def test_e2e_minutes_rule_is_narrow(rel):
    assert pa.detect_lang({}, rel, "results")[0] == "unknown"


# 12-18 subclaude 第三份審：run_suite --minutes 0.5 產生 e2e_0.5min.json
@pytest.mark.parametrize("rel", ["x/e2e_0.5min.json", "x/e2e_1.25min.json"])
def test_e2e_minutes_decimal_is_zh(rel):
    assert pa.detect_lang({}, rel, "results") == ("zh", "filename")


@pytest.mark.parametrize("rel", ["x/e2e_.5min.json", "x/e2e_5.min.json"])
def test_e2e_minutes_decimal_rule_is_narrow(rel):
    assert pa.detect_lang({}, rel, "results")[0] == "unknown"
