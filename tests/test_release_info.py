"""網頁「🏷️ 版本」(12-04 Andrew)：code_dispatcher/release_info.py (GET /api/version) 與 tools/ci/make_release_info.py (打包時產生說明)。"""
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "code_dispatcher"))
sys.path.insert(0, os.path.join(ROOT, "tools", "ci"))
import build_info  # noqa: E402
import make_release_info as mri  # noqa: E402
import release_info  # noqa: E402


def _h(b):
    return hashlib.sha256(b).hexdigest()


def test_no_release_file_reports_commit_only(tmp_path, monkeypatch):
    monkeypatch.setattr(build_info, "COMMIT", "abc1234")
    monkeypatch.setattr(build_info, "COMMIT_DATE", "2026-12-04 10:00:00 +0800")
    v = release_info.version_info(str(tmp_path / "none.json"), str(tmp_path))
    assert v["commit"] == "abc1234" and v["release"] is None and "只知道 commit" in v["note"]
    monkeypatch.setattr(build_info, "COMMIT", "$Format:%h$")
    assert release_info.version_info(str(tmp_path / "none.json"), str(tmp_path))["commit"] is None


def test_manifest_flags_files_changed_or_missing_on_box(tmp_path, monkeypatch):
    monkeypatch.setattr(build_info, "COMMIT", "abc1234")
    (tmp_path / "a.py").write_bytes(b"A = 1\n")
    (tmp_path / "b.py").write_bytes(b"B = 2 # hot patch\n")
    (tmp_path / "hailo_whisper").mkdir()
    (tmp_path / "hailo_whisper" / "engine.py").write_bytes(b"E = 1\n")
    rel = {"commit": {"sha": "abc1234ffff", "short": "abc1234", "subject": "fix: x"},
           "manifest": {"a.py": _h(b"A = 1\n"), "b.py": _h(b"B = 2\n"), "hailo_whisper/engine.py": _h(b"E = 1\n"), "gone.py": _h(b"")},
           "changes": {"prev": "0000aaa", "count": 1, "commits": [{"short": "abc1234", "subject": "fix: x", "category": "修正"}]},
           "local_changes": []}
    f = tmp_path / "release_info.json"
    f.write_text(json.dumps(rel), encoding="utf-8")
    v = release_info.version_info(str(f), str(tmp_path))
    assert v["modified_on_box"] == [{"path": "b.py", "state": "modified"}, {"path": "gone.py", "state": "missing"}]
    assert v["release"]["changes"]["prev"] == "0000aaa" and "mismatch" not in v
    monkeypatch.setattr(build_info, "COMMIT", "9999999")          # 說明檔是舊的：照實標出
    assert "abc1234" in release_info.version_info(str(f), str(tmp_path))["mismatch"]


def test_broken_release_file_is_ignored(tmp_path):
    f = tmp_path / "release_info.json"
    f.write_text("{not json", encoding="utf-8")
    assert release_info.load(str(f)) is None


@pytest.mark.parametrize("subject, cat", [("feat(stt): 加 task 參數", "新功能"), ("fix: 日期", "修正"), ("fix(e2e)!: x", "修正"),
                                          ("docs(e2e): README", "文件"), ("perf: 快一點", "效能"), ("chore: 清理", "其他"),
                                          ("合併 Mac 審查", "其他")])
def test_category_from_conventional_commit(subject, cat):
    assert mri.category(subject) == cat


@pytest.mark.parametrize("path, inst", [("code_dispatcher/main.py", "main.py"), ("code_dispatcher/ui.html", "ui.html"),
                                        ("hailo_whisper/engine.py", "hailo_whisper/engine.py"), ("code_dispatcher/static/a.css", None),
                                        ("code_dispatcher/sub/x.py", None), ("tools/ci/x.py", None), ("tests/test_x.py", None)])
def test_install_path_matches_deploy_on_pi(path, inst):
    assert mri.install_path(path) == inst


@pytest.mark.skipif(shutil.which("git") is None or not os.path.isdir(os.path.join(ROOT, ".git")), reason="需要 git repo")
def test_build_from_real_repo_and_append_to_tar(tmp_path):
    head = subprocess.run(["git", "-C", ROOT, "rev-parse", "--short", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    prev = subprocess.run(["git", "-C", ROOT, "rev-parse", "--short", "HEAD~2"], capture_output=True, text=True, check=True).stdout.strip()
    info = mri.build("HEAD", prev, worktree=False)
    assert info["commit"]["short"] == head and info["changes"]["count"] >= 1 and info["local_changes"] == []
    assert "main.py" in info["manifest"] and "hailo_whisper/engine.py" in info["manifest"]
    assert all(len(c["short"]) >= 7 and c["category"] for c in info["changes"]["commits"])
    unknown = mri.changes_between("0123456789abcdef0123456789abcdef01234567", "HEAD")
    assert unknown["commits"] == [] and "不在這個 repo" in unknown["note"]
    tar = tmp_path / "d.tar"
    with tarfile.open(tar, "w") as tf:
        data = b"X = 1\n"
        ti = tarfile.TarInfo("code_dispatcher/x.py")
        ti.size = len(data)
        tf.addfile(ti, io.BytesIO(data))
    mri.append_to_tar(str(tar), info)
    with tarfile.open(tar) as tf:
        assert json.load(tf.extractfile(mri.MEMBER))["commit"]["short"] == head
    with pytest.raises(RuntimeError):
        mri.append_to_tar(str(tar), info)                 # 不重複加
