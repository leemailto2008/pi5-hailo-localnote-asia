"""P183：tools/e2e/outro_audit.py (片尾幻覺字樣稽核)。全部用 tmp_path 的合成資料，不碰真資料、不連網、不載模型。"""
import json
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools", "e2e"))
import outro_audit as oa                                             # noqa: E402
from hailo_whisper import engine                                     # noqa: E402

# 每組一個會被拿掉的例子 (取自 engine.py 註解列的真實片尾字樣)
LATIN = "We finish the budget. Thanks for watching!"
ZH = "今天到此結束字幕君"
CJK = "以上で終わりますご視聴ありがとうございました。"
INTL = "ثم نبدأ العمل اشتركوا في القناة"
CASES = {"latin": LATIN, "zh": ZH, "cjk": CJK, "intl": INTL}


@pytest.fixture(autouse=True)
def _clear_pi5(monkeypatch):
    for k in [k for k in os.environ if k.startswith("PI5_")]:
        monkeypatch.delenv(k)


def wj(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False), encoding="utf-8")


def audit(roots, fixtures=None, tsv=None):
    return oa.audit([str(r) for r in roots], str(fixtures) if fixtures else None, str(tsv) if tsv else None, engine)


def empty_fixtures(tmp_path):
    d = tmp_path / "nofx"
    d.mkdir(exist_ok=True)
    return d


# ---------- 各組都找得到
@pytest.mark.parametrize("group", list(CASES))
def test_each_group_detected(tmp_path, group):
    wj(tmp_path / "r" / "a.json", {"raws": [CASES[group], "沒有片尾的一句話"]})
    res = audit([tmp_path / "r"], empty_fixtures(tmp_path))
    assert {n: g["count"] for n, g in res["groups"].items()} == {n: int(n == group) for n in CASES}
    assert res["groups"][group]["files"] == 1 and res["groups"][group]["dirs"] == 1
    assert res["mismatch"] == 0
    ex = res["groups"][group]["examples"][0]
    assert ex["piece"].strip() and ex["piece"] in CASES[group]


def test_counts_files_and_dirs(tmp_path):
    wj(tmp_path / "r" / "d1" / "a.json", {"raws": [LATIN, LATIN + " More. " + LATIN]})
    wj(tmp_path / "r" / "d1" / "b.json", {"raw": LATIN})
    wj(tmp_path / "r" / "d2" / "c.json", {"raws": ["Thank you for watching"]})
    g = audit([tmp_path / "r"], empty_fixtures(tmp_path))["groups"]["latin"]
    assert (g["count"], g["files"], g["dirs"]) == (5, 3, 2)
    assert len(g["examples"]) == 3                                   # 最多 3 個例子


def test_example_context_30_chars(tmp_path):
    text = "a" * 50 + " Thanks for watching! " + "b" * 50
    wj(tmp_path / "r" / "a.json", {"raws": [text]})
    ex = audit([tmp_path / "r"], empty_fixtures(tmp_path))["groups"]["latin"]["examples"][0]
    assert ex["before"] == "a" * 30 and ex["after"].endswith("b" * 29) and len(ex["after"]) <= 30


# ---------- 三種 JSON 格式
def test_raws_and_slices_formats(tmp_path):
    wj(tmp_path / "r" / "raws.json", {"raws": [LATIN]})
    wj(tmp_path / "r" / "sl.json", {"slices": [{"wraw": ZH}, {"raw": CJK}, {"text": INTL}, {"other": LATIN}]})
    res = audit([tmp_path / "r"], empty_fixtures(tmp_path))
    assert {n: g["count"] for n, g in res["groups"].items()} == {"latin": 1, "zh": 1, "cjk": 1, "intl": 1}
    assert res["files"] == 2 and res["skipped"] == 0


def test_same_text_in_one_file_counted_once(tmp_path):
    wj(tmp_path / "r" / "a.json", {"raws": [LATIN], "slices": [{"wraw": LATIN, "raw": LATIN, "text": LATIN}]})
    assert audit([tmp_path / "r"], empty_fixtures(tmp_path))["groups"]["latin"]["count"] == 1


def test_integer_slices_is_not_skipped(tmp_path):
    wj(tmp_path / "r" / "a.json", {"slices": 34, "raws": ["ok"]})
    assert audit([tmp_path / "r"], empty_fixtures(tmp_path))["skipped"] == 0


def test_bad_formats_are_skipped_and_counted(tmp_path):
    r = tmp_path / "r"
    wj(r / "broken.json", "{not json")
    wj(r / "empty.json", "")
    wj(r / "list.json", [1, 2])
    wj(r / "types.json", {"raws": "not a list", "raw": 5, "slices": "x"})
    wj(r / "mixed.json", {"raws": [1, None, LATIN], "slices": [3, {"wraw": 7, "raw": LATIN}]})
    res = audit([r], empty_fixtures(tmp_path))
    assert res["files"] == 5
    assert res["skipped"] == 1 + 1 + 1 + 3 + 4                       # broken、empty、list、types(3)、mixed(raws 的 1 和 None＋slices 的非 dict 片 3 和 wraw 7)
    assert res["groups"]["latin"]["count"] == 1                      # mixed 裡的 LATIN 兩次相同只算一次


def test_non_json_files_ignored_and_roots_multiple(tmp_path):
    wj(tmp_path / "a" / "x.json", {"raws": [LATIN]})
    wj(tmp_path / "b" / "y.json", {"raws": [ZH]})
    (tmp_path / "a" / "note.txt").write_text(LATIN, encoding="utf-8")
    res = audit([tmp_path / "a", tmp_path / "b"], empty_fixtures(tmp_path))
    assert res["files"] == 2 and res["groups"]["latin"]["count"] == 1 and res["groups"]["zh"]["count"] == 1


# ---------- 參考稿 (fixtures)
def test_fixture_false_positive_reports_file_and_line(tmp_path):
    fx = tmp_path / "fx"
    wj(fx / "ok.json", {"lines": [["A", "正常的一句"], ["B", "另一句"]]})
    wj(fx / "bad.json", {"lines": [["A", "第一句"], ["B", "第二句"], {"text": "歡迎訂閱 Thanks for watching!"}]})
    res = audit([], fx)
    assert res["refs"] == 5
    assert [(h["file"], h["line"], h["group"]) for h in res["ref_hits"]] == [("bad.json", 3, "latin")]
    assert res["groups"]["latin"]["ref_count"] == 1
    out = oa.render(res)
    assert "警告" in out and "bad.json:3" in out and "Thanks for watching" in out


def test_clean_fixtures_zero_hits(tmp_path):
    fx = tmp_path / "fx"
    wj(fx / "ok.json", {"lines": [["A", "我們負責字幕製作，配音由外包"], ["B", "suscríbete al boletín"], ["A", "구독 서비스를 쓴다"]]})
    res = audit([], fx)
    assert res["ref_hits"] == [] and "0 處" in oa.render(res)


def test_repo_fixtures_are_clean():
    res = audit([], os.path.join(HERE, "..", "tools", "e2e", "fixtures"))
    assert res["refs"] > 0 and res["ref_hits"] == []


# ---------- FLEURS tsv
def tsv_line(i, text):
    return "\t".join([str(i), f"{i}.wav", text, text.lower(), "x", "1000", "MALE"])


@pytest.mark.parametrize("as_file", [False, True], ids=["folder", "test_tsv_path"])
def test_fleurs_tsv_false_positive(tmp_path, as_file):
    d = tmp_path / "ms_my"
    d.mkdir()
    (d / "test.tsv").write_text("\n".join([tsv_line(1, "Selamat pagi semua."), tsv_line(2, "Terima kasih kerana menonton!")]) + "\n", encoding="utf-8", newline="\n")
    res = audit([], empty_fixtures(tmp_path), (d / "test.tsv") if as_file else d)
    assert res["refs"] == 2
    assert [(h["line"], h["group"]) for h in res["ref_hits"]] == [(2, "latin")]
    assert res["ref_hits"][0]["file"] == "ms_my/test.tsv"


# ---------- 重建 ＝ strip_outro
def test_rebuild_equals_strip_outro_on_all_cases(tmp_path):
    for t in list(CASES.values()) + ["Thanks for watching! 這是下一句", "沒有片尾", "", "字幕君 字幕提供者 by 王小明 ご視聴ありがとうございました ¡Suscríbete!"]:
        _, rebuilt, same = oa.find_pieces(t, engine)
        assert same and rebuilt == engine.strip_outro(t)


def test_mismatch_warns_when_engine_changes(tmp_path, monkeypatch):
    wj(tmp_path / "r" / "a.json", {"raws": [LATIN, "plain words"]})
    monkeypatch.setattr(engine, "strip_outro", lambda t: t.upper())  # 造一個和各組結果不一致的 strip_outro
    res = audit([tmp_path / "r"], empty_fixtures(tmp_path))
    assert res["mismatch"] == 2 and res["mismatch_examples"][0]["file"].endswith("a.json")
    assert "不一致" in oa.render(res)


def test_clean_run_has_no_mismatch_warning(tmp_path):
    wj(tmp_path / "r" / "a.json", {"raws": list(CASES.values())})
    out = oa.render(audit([tmp_path / "r"], empty_fixtures(tmp_path)))
    assert "不一致" not in out and "全部相同" in out


# ---------- import 失敗
def test_import_failure_message(monkeypatch, capsys):
    monkeypatch.setitem(sys.modules, "hailo_whisper.engine", None)   # None → import 會丟 ImportError
    assert oa.main(["x"]) == 2
    err = capsys.readouterr().err
    assert "hailo_whisper.engine" in err and oa.REPO in err and "Traceback" not in err


@pytest.mark.parametrize("name", oa.NEEDED)
def test_missing_name_message(monkeypatch, capsys, name):
    live, _ = oa.load_engine()                                       # 整套跑時 sys.modules 裡的 engine 不一定是最上面 import 的那個物件
    monkeypatch.delattr(live, name)
    eng, err = oa.load_engine()
    assert eng is None and name in err and oa.REPO in err
    assert oa.main(["x"]) == 2 and name in capsys.readouterr().err


# ---------- CLI 與 --json
def test_cli_json_structure(tmp_path, capsys):
    wj(tmp_path / "r" / "a.json", {"raws": [INTL]})
    out = tmp_path / "out.json"
    assert oa.main([str(tmp_path / "r"), "--fixtures", str(empty_fixtures(tmp_path)), "--json", str(out)]) == 0
    printed = capsys.readouterr().out
    assert "| 組別 | 輸出次數 | 檔數 | 目錄數 | 參考稿次數 | 例子 |" in printed
    d = json.loads(out.read_text(encoding="utf-8"))
    assert set(d) == {"files", "texts", "skipped", "mismatch", "mismatch_examples", "ref_hits", "refs", "groups"}
    assert list(d["groups"]) == ["latin", "zh", "cjk", "intl"]
    g = d["groups"]["intl"]
    assert set(g) == {"count", "files", "dirs", "ref_count", "snippets", "examples"}
    assert g["count"] == 1 and g["snippets"] == {"اشتركوا في القناة": 1}
    assert set(g["examples"][0]) == {"before", "piece", "after"}
