"""P184b (12-14)：punct_audit.py 的三個補強 (mac dr 抽查建議)：
1. fixture 欄名稱沒有語系碼 (meeting_10min) 照 repo 慣例當中文，不再往下猜檔名／目錄 (原本 bt_ko_suite 目錄被判成 ko、「，」算成 a)；
2. 根目錄不存在時警告；3. 阿拉伯標點「،،」「؟؟」算 e。"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools", "e2e"))
import punct_audit as pa  # noqa: E402


def _wj(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")


def test_fixture_without_lang_code_is_chinese(tmp_path):
    _wj(tmp_path / "bt_ko_suite" / "e2e_meeting_10min.json", {"fixture": "meeting_10min", "transcript": "好，我們開始，今天的議題"})
    res = pa.audit([str(tmp_path)])
    f = res["files"][0]
    assert f["lang"] == "zh" and f["lang_source"] == "fixture" and f["counts"]["a"] == 0
    assert pa.main([str(tmp_path), "--strict"]) == 0                       # 不再是假警報


def test_fixture_with_lang_code_still_used(tmp_path):
    _wj(tmp_path / "x" / "e2e_v.json", {"fixture": "meeting_ko_short", "transcript": "네，그럼"})
    f = pa.audit([str(tmp_path)])["files"][0]
    assert f["lang"] == "ko" and f["counts"]["a"] == 1


def test_missing_root_warns(tmp_path, capsys):
    pa.main([str(tmp_path / "no_such_dir")])
    assert "根目錄不存在" in capsys.readouterr().err


def test_arabic_repeated_punct_counted():
    assert pa.audit_text("اليوم،، لدينا", "ar")[0]["e"] == 1
    assert pa.audit_text("هل هذا صحيح؟؟", "ar")[0]["e"] == 1
    assert pa.audit_text("هل هذا صحيح؟ نعم.", "ar")[0]["e"] == 0


def test_pytest_tmp_dirs_skipped(tmp_path):
    _wj(tmp_path / "pt_tmp_12141858" / "t" / "e2e_x.json", {"fixture": "meeting_ko_short", "transcript": "네，그럼"})
    _wj(tmp_path / "real" / "e2e_y.json", {"fixture": "meeting_ko_short", "transcript": "네, 그럼"})
    res = pa.audit([str(tmp_path)])
    assert len(res["files"]) == 1 and "/real/" in res["files"][0]["file"] and "pt_tmp" not in res["files"][0]["file"]
