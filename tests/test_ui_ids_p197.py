"""P197：ui.html 元素 id 稽核（tools/ui_id_audit.py）的測試。

純文字解析，不連網、不呼叫 git；路徑用 pathlib，讀寫指定 utf-8。未在 Windows／Pi 驗證。
"""
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
TOOL = ROOT / "tools" / "ui_id_audit.py"
UI = ROOT / "code_dispatcher" / "ui.html"
UI_BAK = ROOT / "code_dispatcher" / "ui_bak01.html"

sys.path.insert(0, str(ROOT / "tools"))
import ui_id_audit as aud  # noqa: E402


@pytest.fixture(autouse=True)
def _clear_pi5(monkeypatch):
    import os
    for k in [k for k in os.environ if k.startswith("PI5_")]:
        monkeypatch.delenv(k, raising=False)


def run(*args):
    # 子行程輸出固定 UTF-8：Windows 管線預設是系統編碼 (cp950)，用 utf-8 解會失敗、stdout 變 None (12-17 PC)
    return subprocess.run([sys.executable, str(TOOL), *map(str, args)], capture_output=True,
                          text=True, encoding="utf-8", timeout=60, env={**os.environ, "PYTHONIOENCODING": "utf-8"})


def page(body="", js=""):
    return f"<html><body>\n{body}\n<script>\n{js}\n</script></body></html>\n"


def write(tmp_path, text, name="t.html"):
    p = tmp_path / name
    p.write_text(text, encoding="utf-8")
    return p


# ---------- 合成 HTML ----------

def test_duplicate_id(tmp_path):
    r = aud.audit_text(page('<div id="a"></div><p id="a"></p><b id="b"></b>'))
    assert list(r["a_dup"]) == ["a"] and len(r["a_dup"]["a"]) == 2


def test_missing_ref_dollar_and_gebi():
    r = aud.audit_text(page('<i id="ok"></i>', "$('ok'); $('gone1'); document.getElementById('gone2');"))
    assert sorted(r["b_missing"]) == ["gone1", "gone2"]


@pytest.mark.parametrize("js", [
    "$('x')", '$("x")', "document.getElementById('x')", 'getElementById("x")',
    "const el = { k: $('x'), z: 1 }", "const $f = id => 1; $f('x')",
], ids=["d1", "d2", "g1", "g2", "obj", "alias"])
def test_quote_styles_and_forms_found(js):
    assert list(aud.audit_text(page("", js))["b_missing"]) == ["x"]


def test_found_ref_line_number():
    r = aud.audit_text(page("", "var a=1;\n\n$('x');"))
    assert r["b_missing"]["x"] == [6]


def test_onclick_attribute_counts():
    r = aud.audit_text(page('<button onclick="document.getElementById(\'zz\').click()">', ""))
    assert "zz" in r["b_missing"]


def test_unused_is_listed_not_error(tmp_path):
    p = write(tmp_path, page('<i id="lonely"></i>'))
    assert list(aud.audit_file(p)["c_unused"]) == ["lonely"]
    assert run("--strict", p).returncode == 0


def test_template_string_and_created_ids_excluded():
    js = ("const d = document.createElement('div'); d.id = 'made1';\n"
          "e.setAttribute('id', 'made2');\n"
          "box.innerHTML = `<span id=\"made3\"></span>`;\n"
          "$('made1'); $('made2'); $('made3'); $('real_missing');")
    r = aud.audit_text(page("", js))
    assert sorted(r["b_generated"]) == ["made1", "made2", "made3"]
    assert list(r["b_missing"]) == ["real_missing"]


def test_template_id_not_counted_as_html_dup():
    r = aud.audit_text(page('<i id="t"></i>', "x.innerHTML = '<b id=\"t\"></b>';"))
    assert r["a_dup"] == {}


def test_dynamic_ids_ignored():
    r = aud.audit_text(page("", "$('a' + n); $(`b${n}`); getElementById(v);"))
    assert r["b_missing"] == {}


def test_js_comments_ignored():
    js = "// $('c1')\n/* $('c2') */\nvar u='http://x'; $('c3');"
    assert list(aud.audit_text(page("", js))["b_missing"]) == ["c3"]


def test_allow_list_works(tmp_path):
    p = write(tmp_path, page("", "$('dyn');"))
    allow = write(tmp_path, "# 註解\n\ndyn  JS 執行時產生（t.js:1）\n", "allow.txt")
    assert run("--strict", "--allow", allow, p).returncode == 0
    r = run("--strict", "--allow", tmp_path / "none.txt", p)
    assert r.returncode == 1 and "dyn" in r.stdout


def test_strict_exit_codes(tmp_path):
    ok = write(tmp_path, page('<i id="a"></i>', "$('a')"), "ok.html")
    dup = write(tmp_path, page('<i id="a"></i><i id="a"></i>'), "dup.html")
    miss = write(tmp_path, page("", "$('nope')"), "miss.html")
    assert run("--strict", ok).returncode == 0
    assert run("--strict", dup).returncode == 1
    assert run("--strict", miss).returncode == 1
    assert run(miss).returncode == 0                      # 不加 --strict 只報告
    assert run("--strict", "--only-dup", miss).returncode == 0
    assert run("--strict", "--only-dup", dup).returncode == 1
    assert run(tmp_path / "nofile.html").returncode == 2


def test_unused_list_truncated(tmp_path):
    p = write(tmp_path, page("".join(f'<i id="u{i:02d}"></i>' for i in range(30))))
    out = run("--max-unused", "5", p).stdout
    assert "其餘 25 個略" in out


# ---------- 真的檔案 ----------

def test_ui_html_strict_clean():
    r = run("--strict", UI)
    assert r.returncode == 0, r.stdout


def test_ui_bak01_no_duplicates():
    r = aud.audit_file(UI_BAK, aud.load_allow(TOOL.with_name("ui_id_audit_allow.txt")))
    assert r["a_dup"] == {}


def test_deleting_setScope_makes_strict_fail(tmp_path):
    text = UI.read_text(encoding="utf-8")
    assert text.count('id="setScope"') == 1
    p = write(tmp_path, text.replace('id="setScope"', "", 1), "ui_copy.html")
    r = run("--strict", p)
    assert r.returncode == 1 and "setScope" in r.stdout


def test_duplicating_an_id_in_ui_makes_strict_fail(tmp_path):
    text = UI.read_text(encoding="utf-8")
    p = write(tmp_path, text.replace('id="setScope"', 'id="btnFeedback"', 1), "ui_copy.html")
    assert run("--strict", p).returncode == 1


# ---------- P197b：JS 字串字面值剛好等於 HTML id，也算引用 ----------

def test_p197b_string_arg_counts_as_reference():
    r = aud.audit_text(page('<i id="fooId"></i><i id="lonely"></i>', "setAsrNote('fooId', 'x');"))
    assert list(r["c_unused"]) == ["lonely"]
    assert list(r["c_str_only"]) == ["fooId"]


@pytest.mark.parametrize("js", ["f('fooId')", 'f("fooId")', "f(`fooId`)"], ids=["sq", "dq", "bt"])
def test_p197b_quote_styles(js):
    assert aud.audit_text(page('<i id="fooId"></i>', js))["c_unused"] == {}


def test_p197b_onclick_attribute_string_counts():
    r = aud.audit_text(page('<i id="fooId"></i><button onclick="show(\'fooId\')">', ""))
    assert r["c_unused"] == {}


def test_p197b_real_reference_not_listed_as_str_only():
    r = aud.audit_text(page('<i id="a"></i>', "$('a'); f('a');"))
    assert r["c_unused"] == {} and r["c_str_only"] == {}


def test_p197b_unknown_string_does_not_change_b_or_strict(tmp_path):
    p = write(tmp_path, page('<i id="a"></i>', "$('a'); setX('noSuchId', 1);"))
    r = aud.audit_file(p)
    assert r["b_missing"] == {} and r["a_dup"] == {}
    assert run("--strict", p).returncode == 0
    p2 = write(tmp_path, page('<i id="a"></i>', "$('a'); $('gone'); setX('noSuchId', 1);"), "m.html")
    r2 = aud.audit_text(p2.read_text(encoding="utf-8"))
    assert list(r2["b_missing"]) == ["gone"]
    assert run("--strict", p2).returncode == 1


def test_p197b_strict_unchanged_by_string_rule(tmp_path):
    dup = write(tmp_path, page('<i id="a"></i><i id="a"></i>', "f('a')"), "dup.html")
    assert run("--strict", dup).returncode == 1
    assert run("--strict", "--only-dup", dup).returncode == 1


def test_p197b_comment_strings_not_counted():
    js = "// f('c1')\n/* f('c2') */\nvar u='http://x';"
    r = aud.audit_text(page('<i id="c1"></i><i id="c2"></i>', js))
    assert sorted(r["c_unused"]) == ["c1", "c2"] and r["c_str_only"] == {}


def test_p197b_template_with_interpolation_not_counted():
    r = aud.audit_text(page('<i id="t1"></i><i id="t2"></i>', "f(`t1${n}`); f(`${t2}`);"))
    assert sorted(r["c_unused"]) == ["t1", "t2"]


def test_p197b_partial_match_not_counted():
    r = aud.audit_text(page('<i id="abc"></i>', "f('abcd'); f('xabc'); f('abc def');"))
    assert list(r["c_unused"]) == ["abc"]


def test_p197b_output_lists_str_only(tmp_path):
    p = write(tmp_path, page('<i id="fooId"></i><i id="lonely"></i>', "setX('fooId');"))
    out = run(p).stdout
    assert "只靠 JS 字串字面值引用" in out and "fooId" in out
    assert "(c) HTML 有、JS 沒用到（不算錯）：1" in out


@pytest.mark.parametrize("path", [UI, UI_BAK], ids=["ui", "bak01"])
def test_p197b_real_files_asr_notes_not_unused(path):
    r = aud.audit_file(path, aud.load_allow(TOOL.with_name("ui_id_audit_allow.txt")))
    assert "liveAsrNote" not in r["c_unused"] and "refineAsrNote" not in r["c_unused"]
    assert {"liveAsrNote", "refineAsrNote"} <= set(r["c_str_only"])
    assert r["a_dup"] == {}


def test_p197b_ui_html_strict_still_clean():
    r = aud.audit_file(UI, aud.load_allow(TOOL.with_name("ui_id_audit_allow.txt")))
    assert r["a_dup"] == {} and r["b_missing"] == {}
    assert run("--strict", UI).returncode == 0
