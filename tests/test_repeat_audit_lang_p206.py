"""P206a：repeat_audit 語系後備推斷 (punct_audit.detect_lang 回 unknown 時：meeting_<N>min → zh、fixture_lookup → fixture_lang)。
只用 tmp_path 的假資料；不連網、不載模型、不呼叫 git。未在 Windows／Pi 驗證；未用真實輸出驗證。"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
E2E = HERE.parent / "tools" / "e2e"
sys.path.insert(0, str(E2E))
import punct_audit                                                    # noqa: E402
import repeat_audit as ra                                             # noqa: E402

ZH = "我們下週再討論這個問題，我們下週再討論這個問題。"
JA = "この動画は私のチャンネルである人にとって私の動画を見ることができるように私の動画を見"
EN = "thank you for watching thank you for watching"
OPTS = dict(ra.DEFAULTS)
AUTO = {"asr_language": "auto"}


@pytest.fixture(autouse=True)
def _clear_pi5(monkeypatch):
    for k in [k for k in os.environ if k.startswith("PI5_")]:
        monkeypatch.delenv(k)


def wj(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")


def fx(folder, name, lang=None, minutes=None):
    d = {"schema": 1, "lines": [["A", "好，我們開始。"]]}
    if lang:
        d["lang"] = lang
    if minutes is not None:
        d["minutes"] = minutes
    wj(folder / f"{name}.json", d)


def suite(folder, job, fixture):
    wj(folder / "suite.json", {"cases": [{"fixture": f"tools/e2e/fixtures/{fixture}.json", "result": {"job": job}}]})


def one(tmp_path, rel, data, fxd=None):
    """audit 一個檔，回傳 (語系, 來源, res)。"""
    root = tmp_path / "out"
    wj(root / rel, data)
    res = ra.audit([str(root)], str(fxd) if fxd else None, OPTS)
    langs = {k: v for k, v in res["langs"].items() if v["texts"]}
    assert len(langs) == 1, langs
    (lang, v), = langs.items()
    (src, n), = v["sources"].items()
    assert n == 1 and res["lang_sources"] == {src: 1}
    return lang, src, res


# ---- meeting_<N>min ----

def test_meeting_filename_auto_no_fixture_is_zh(tmp_path):
    data = {"metrics": AUTO, "raws": [ZH]}
    assert punct_audit.detect_lang(data, "e2e_meeting_10min.json", "out") == ("unknown", "none")   # punct_audit 不變
    lang, src, res = one(tmp_path, "e2e_meeting_10min.json", data)
    assert (lang, src) == ("zh", "meeting_name")
    assert res["hits"][0]["lang"] == "zh" and res["hits"][0]["lang_src"] == "meeting_name"


@pytest.mark.parametrize("rel", ["meeting_5min/e2e_run1.json", "x/meeting_30min_bt/e2e.json", "e2e_meeting_10min_r2.json"],
                         ids=["dir", "dir_suffix", "file_suffix"])
def test_meeting_in_dir_or_suffix_is_zh(tmp_path, rel):
    # P210 第 1 項：meeting_<N>min 只看檔名那一段；目錄名有 meeting_<N>min 不再判 zh (原本 dir、dir_suffix 也是 zh)
    want = ("zh", "meeting_name") if rel == "e2e_meeting_10min_r2.json" else ("unknown", "none")
    assert one(tmp_path, rel, {"raws": [ZH]})[:2] == want


def test_meeting_in_root_name_is_zh(tmp_path):
    root = tmp_path / "meeting_10min"
    wj(root / "e2e_a.json", {"raws": [ZH]})
    res = ra.audit([str(root)], None, OPTS)
    assert res["lang_sources"] == {"none": 1} and res["hits"][0]["lang"] == "unknown"     # P210 第 1 項：根目錄名不看 (原本 zh)


@pytest.mark.parametrize("rel", ["e2e_meeting_10mins.json", "e2e_xmeeting_10min.json", "e2e_meeting_min.json"],
                         ids=["mins", "xmeeting", "no_n"])
def test_meeting_pattern_needs_exact_token(tmp_path, rel):
    assert one(tmp_path, rel, {"raws": [ZH]})[:2] == ("unknown", "none")


# ---- fixture_lookup ----

def test_suite_job_lookup_uses_fixture_lang(tmp_path):
    fxd = tmp_path / "fx"
    fx(fxd, "meeting_ja_short", "ja")
    suite(tmp_path / "out" / "run", "job-7", "meeting_ja_short")
    lang, src, res = one(tmp_path, "run/e2e_run1.json", {"job": "job-7", "metrics": AUTO, "raws": [JA]}, fxd)
    assert (lang, src) == ("ja", "lookup")
    assert res["hits"][0]["phrase"] == "私の動画を見" and res["hits"][0]["lang_src"] == "lookup"


def test_suite_lookup_fixture_without_lang_uses_name(tmp_path):
    fxd = tmp_path / "fx"
    fx(fxd, "meeting_ko_x")                     # 沒有 lang 欄 → 照名稱
    fx(fxd, "meeting_3min")                     # 沒有 lang 欄、名稱沒語系碼 → zh
    suite(tmp_path / "1" / "out" / "a", "j1", "meeting_ko_x")
    suite(tmp_path / "2" / "out" / "b", "j2", "meeting_3min")
    assert one(tmp_path / "1", "a/e2e_x.json", {"job": "j1", "raws": [EN]}, fxd)[:2] == ("ko", "lookup")
    assert one(tmp_path / "2", "b/e2e_y.json", {"job": "j2", "raws": [ZH]}, fxd)[:2] == ("zh", "lookup")


def test_label_minutes_lookup(tmp_path):
    fxd = tmp_path / "fx"
    fx(fxd, "meeting_es_long", "es", minutes=20)
    assert one(tmp_path, "e2e_r.json", {"label": "es_long", "minutes": 20, "raws": [EN]}, fxd)[:2] == ("es", "lookup")


def test_label_minutes_mismatch_is_unknown(tmp_path):
    fxd = tmp_path / "fx"
    fx(fxd, "meeting_es_long", "es", minutes=20)
    assert one(tmp_path, "e2e_r.json", {"label": "es_long", "minutes": 5, "raws": [EN]}, fxd)[:2] == ("unknown", "none")


def test_wav_record_lookup(tmp_path):
    fxd = tmp_path / "fx"
    fx(fxd, "meeting_fr_a", "fr")
    data = {"route": {"record": "file:/data/wav/meeting_fr_a.wav"}, "raws": [EN]}
    assert one(tmp_path, "e2e_w.json", data, fxd)[:2] == ("fr", "lookup")


def test_suite_names_fixture_missing_from_fixtures_dir(tmp_path):
    fxd = tmp_path / "fx"
    fx(fxd, "meeting_en_a", "en")
    suite(tmp_path / "out" / "run", "j9", "meeting_ja_gone")
    assert one(tmp_path, "run/e2e.json", {"job": "j9", "raws": [EN]}, fxd)[:2] == ("unknown", "none")


def test_no_fixtures_dir_skips_lookup(tmp_path):
    suite(tmp_path / "out" / "run", "j1", "meeting_ja_short")
    assert one(tmp_path, "run/e2e.json", {"job": "j1", "raws": [JA]}, None)[:2] == ("unknown", "none")
    assert one(tmp_path / "2", "run/e2e.json", {"job": "j1", "raws": [JA]}, tmp_path / "nope")[:2] == ("unknown", "none")


# ---- 沒有線索、前面的來源不被蓋掉 ----

def test_no_clue_is_unknown(tmp_path):
    fxd = tmp_path / "fx"
    fx(fxd, "meeting_ja_short", "ja")
    assert one(tmp_path, "run/e2e_run1.json", {"job": "j0", "metrics": AUTO, "raws": [ZH]}, fxd)[:2] == ("unknown", "none")


def test_metrics_wins_over_meeting_name(tmp_path):
    assert one(tmp_path, "e2e_meeting_10min.json", {"metrics": {"asr_language": "en"}, "raws": [EN]})[:2] == ("en", "metrics")


def test_metrics_wins_over_lookup(tmp_path):
    fxd = tmp_path / "fx"
    fx(fxd, "meeting_zh_x", "zh")
    suite(tmp_path / "out" / "run", "j1", "meeting_zh_x")
    data = {"job": "j1", "metrics": {"asr_language": "ja-JP"}, "raws": [JA]}
    assert one(tmp_path, "run/e2e.json", data, fxd)[:2] == ("ja", "metrics")


def test_fixture_field_filename_dir_unchanged(tmp_path):
    fxd = tmp_path / "fx"
    fx(fxd, "meeting_ko_x", "ko")
    suite(tmp_path / "out" / "ja_run", "j1", "meeting_ko_x")
    assert one(tmp_path, "ja_run/e2e.json", {"job": "j1", "fixture": "meeting_10min", "raws": [ZH]}, fxd)[:2] == ("zh", "fixture")
    assert one(tmp_path / "2", "ja_run/e2e_meeting_10min_en.json", {"raws": [EN]}, fxd)[:2] == ("en", "filename")
    assert one(tmp_path / "3", "meeting_10min/ja_run/e2e.json", {"raws": [JA]}, fxd)[:2] == ("unknown", "none")   # P211 第 7 項：ja_run 不是已知樣式 (原本 ("ja", "dir"))


def test_infer_lang_direct():
    assert ra.infer_lang({"metrics": AUTO}, "e2e_meeting_10min.json", "out", "/x/out/e2e_meeting_10min.json") == ("zh", "meeting_name")
    assert ra.infer_lang({}, "e2e.json", "out", "/x/out/e2e.json") == ("unknown", "none")
    assert ra.infer_lang({"metrics": {"asr_language": "cmn"}}, "e2e_meeting_10min.json", "", "e2e.json") == ("zh", "metrics")


# ---- 輸出 ----

def mixed_tree(tmp_path):
    root = tmp_path / "out"
    fxd = tmp_path / "fx"
    fx(fxd, "meeting_ja_short", "ja")
    suite(root / "run", "job-7", "meeting_ja_short")
    wj(root / "run" / "e2e_run1.json", {"job": "job-7", "metrics": AUTO, "raws": [JA]})
    wj(root / "e2e_meeting_10min.json", {"metrics": AUTO, "raws": [ZH]})
    wj(root / "meeting_5min" / "e2e_b.json", {"raws": ["好，我們開始今天的週會。"]})
    wj(root / "e2e_en_a.json", {"metrics": {"asr_language": "en"}, "raws": [EN]})
    wj(root / "misc" / "e2e_c.json", {"raws": ["hello world"]})
    return root, fxd


def test_counts_and_render(tmp_path):
    root, fxd = mixed_tree(tmp_path)
    res = ra.audit([str(root)], str(fxd), OPTS)
    # P210 第 1 項：meeting_5min/e2e_b.json 的 meeting_5min 是目錄名，不再判 zh → none (原本 meeting_name 2、none 1)
    assert res["lang_sources"] == {"metrics": 1, "meeting_name": 1, "lookup": 1, "none": 2}
    assert res["langs"]["zh"]["sources"] == {"meeting_name": 1} and res["langs"]["ja"]["sources"] == {"lookup": 1}
    assert res["langs"]["unknown"]["sources"] == {"none": 2}
    txt = ra.render(res)
    assert "| 語系 | 片數 | 有重複的片數 | 參考稿句數 | 參考稿有重複的句數 | 例子 |" in txt     # P203 原表頭不變
    assert "語系來源 (檔數)：metrics 1、meeting_name 1、lookup 1、none 2" in txt
    assert "  - zh：meeting_name 1" in txt
    assert "| 檔 | 片序 | slice | 語系 | 語系來源 | 重複片語 | 次數 | 距離 | 參考稿也有 |" in txt
    assert "| ja | lookup | 私の動画を見 |" in txt and "| zh | meeting_name | 我們下週再討論這個問題 |" in txt


def test_cli_json(tmp_path):
    root, fxd = mixed_tree(tmp_path)
    out = tmp_path / "o.json"
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    p = subprocess.run([sys.executable, str(E2E / "repeat_audit.py"), str(root), "--fixtures", str(fxd), "--json", str(out)],
                       capture_output=True, encoding="utf-8", env=env, timeout=120)
    assert p.returncode == 0, p.stderr
    assert "語系來源 (檔數)：metrics 1、meeting_name 1、lookup 1、none 2" in p.stdout        # P210 第 1 項 (原本 meeting_name 2、none 1)
    d = json.loads(out.read_text(encoding="utf-8"))
    assert d["lang_sources"]["meeting_name"] == 1
    assert sorted(h["lang_src"] for h in d["hits"]) == ["lookup", "meeting_name", "metrics"]
