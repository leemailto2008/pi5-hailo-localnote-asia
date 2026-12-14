"""P183b (12-14)：outro_audit.py 的 --strict 結束碼與路徑不存在警告 (dr 抽查 P183 的建議)。合成資料。"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools", "e2e"))
import outro_audit as oa  # noqa: E402


def _wj(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")


def _fixture(tmp_path, line):
    d = tmp_path / "fx"
    _wj(d / "meeting_x.json", {"lines": [["A", line]]})
    return d


def test_strict_exit_1_on_reference_hit(tmp_path, capsys):
    _wj(tmp_path / "r" / "a.json", {"raws": ["We finish. Thanks for watching!"]})
    fx = _fixture(tmp_path, "See you next week. Thanks for watching!")       # 參考稿會被拿掉 → 誤刪風險
    assert oa.main([str(tmp_path / "r"), "--fixtures", str(fx)]) == 0         # 沒給 --strict 照舊 0
    assert oa.main([str(tmp_path / "r"), "--fixtures", str(fx), "--strict"]) == 1


def test_strict_exit_0_when_clean(tmp_path):
    _wj(tmp_path / "r" / "a.json", {"raws": ["We finish. Thanks for watching!"]})
    fx = _fixture(tmp_path, "We finish the budget today.")
    assert oa.main([str(tmp_path / "r"), "--fixtures", str(fx), "--strict"]) == 0


def test_warns_on_missing_paths(tmp_path, capsys):
    fx = _fixture(tmp_path, "ok")
    oa.main([str(tmp_path / "no_such_root"), "--fixtures", str(tmp_path / "no_fx")])
    err = capsys.readouterr().err
    assert "根目錄不存在" in err and "fixtures 目錄不存在" in err
    oa.main([str(tmp_path), "--fixtures", str(fx)])
    assert "不存在" not in capsys.readouterr().err
