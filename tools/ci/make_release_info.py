#!/usr/bin/env python3
"""部署包的版本說明 release_info.json (2026-12-04 Andrew：網頁「版本」按鍵，同事更新 .229 時記下對上的 commit 與改動說明)。
在 PC (有 git) 打包時產生，放進部署包的 code_dispatcher/release_info.json；網頁服務的 GET /api/version 讀它 (code_dispatcher/release_info.py)。

內容：
- 這版 commit (sha、日期、標題)
- prev：目標盒子更新前的 commit (deploy 腳本先讀盒子上的 build_info.py 傳進來)；和這版之間的 commit 標題，依 Conventional Commits 分類
- local_changes：--worktree 從工作目錄打包時，和 commit 不同 (還沒進 git) 的部署檔
- manifest：部署檔的 sha256 (相對安裝目錄)，網頁服務拿來比對「部署後在盒子上被改過的檔案」

usage:
  python tools/ci/make_release_info.py <sha> [--prev <sha>] [--worktree] (--append-tar deploy.tar | --out release_info.json)
"""
import argparse
import datetime
import fnmatch
import hashlib
import io
import json
import os
import socket
import subprocess
import sys
import tarfile
from typing import Dict, List, Optional

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
# 部署檔 (tools/ci/deploy_on_pi.sh 安裝的範圍) → 安裝目錄 (/home/pi/code_dispatcher) 下的相對路徑
DEPLOY_PATTERNS = [("code_dispatcher/*.py", "code_dispatcher/"), ("code_dispatcher/ui.html", "code_dispatcher/"),
                   ("hailo_whisper/*.py", "")]
MEMBER = "code_dispatcher/release_info.json"
CATEGORIES = [("feat", "新功能"), ("fix", "修正"), ("perf", "效能"), ("docs", "文件"), ("test", "測試")]
MAX_CHANGES = 300


def git(*args: str, text: bool = True):
    r = subprocess.run(["git", "-C", ROOT, *args], capture_output=True, check=False)
    if r.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)}: {r.stderr.decode('utf-8', 'replace').strip()}")
    return r.stdout.decode("utf-8", "replace") if text else r.stdout


def install_path(repo_path: str) -> Optional[str]:
    """repo 內路徑 → 安裝目錄下的相對路徑；不是部署檔回傳 None。"""
    for pat, strip in DEPLOY_PATTERNS:
        if fnmatch.fnmatch(repo_path, pat) and "/" not in repo_path[len(pat.split("*")[0]):]:
            return repo_path[len(strip):]
    return None


def category(subject: str) -> str:
    """Conventional Commits 前綴 → 分類 (feat(stt): … → 新功能)；其他都算「其他」。"""
    head = subject.split(":", 1)[0].strip().lower() if ":" in subject else ""
    head = head.split("(", 1)[0].rstrip("!")
    for key, name in CATEGORIES:
        if head == key:
            return name
    return "其他"


def commit_info(sha: str) -> Dict[str, str]:
    full, short, date, subject = git("log", "-1", "--format=%H%n%h%n%ci%n%s", sha).splitlines()[:4]
    return {"sha": full, "short": short, "date": date, "subject": subject}


def changes_between(prev: str, sha: str) -> Dict[str, object]:
    """prev..sha 的 commit 標題 (新到舊)。prev 不是這版的祖先 (退版、分支) 時照實註明，不列。"""
    try:
        prev_full = git("rev-parse", "--verify", prev + "^{commit}").strip()
    except RuntimeError:
        return {"prev": prev, "note": f"上一版 {prev} 不在這個 repo 裡，無法列出改動", "commits": []}
    r = subprocess.run(["git", "-C", ROOT, "merge-base", "--is-ancestor", prev_full, sha], capture_output=True, check=False)
    if r.returncode != 0:
        return {"prev": prev, "note": f"上一版 {prev} 不是這版的前一版 (退版或不同分支)，無法列出改動", "commits": []}
    rows = git("log", "--no-merges", "--format=%h%x1f%ci%x1f%s", f"{prev_full}..{sha}").splitlines()
    commits = []
    for line in rows[:MAX_CHANGES]:
        h, d, s = (line.split("\x1f") + ["", ""])[:3]
        commits.append({"short": h, "date": d, "subject": s, "category": category(s)})
    counts: Dict[str, int] = {}
    for c in commits:
        counts[c["category"]] = counts.get(c["category"], 0) + 1
    out = {"prev": prev, "prev_info": commit_info(prev_full), "count": len(rows), "counts": counts, "commits": commits}
    if len(rows) > MAX_CHANGES:
        out["note"] = f"只列最近 {MAX_CHANGES} 個 (共 {len(rows)} 個)"
    return out


def archive_files(sha: str) -> Dict[str, bytes]:
    """這個 commit 的部署檔內容 (git archive：build_info.py 已填入 commit，和部署出去的一樣)。"""
    data = git("archive", "--format=tar", sha, "code_dispatcher", "hailo_whisper", text=False)
    files = {}
    with tarfile.open(fileobj=io.BytesIO(data)) as tf:
        for m in tf.getmembers():
            if m.isfile() and install_path(m.name) is not None:
                files[m.name] = tf.extractfile(m).read()
    return files


def worktree_changes(sha: str) -> List[Dict[str, str]]:
    """工作目錄裡和 sha 不同的部署檔 (還沒進 git 的改動)。"""
    out = []
    for line in git("status", "--porcelain", "--", "code_dispatcher", "hailo_whisper").splitlines():
        path = line[3:].strip().strip('"')
        if install_path(path) is None:
            continue
        stat = git("diff", "--stat", "--format=", sha, "--", path).strip().splitlines()
        out.append({"path": path, "status": line[:2].strip(), "diffstat": stat[0].strip() if stat else ""})
    return out


def build(sha: str, prev: Optional[str], worktree: bool) -> Dict[str, object]:
    info: Dict[str, object] = {"schema": 1, "commit": commit_info(sha),
                               "generated_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                               "generated_on": socket.gethostname()}
    files = archive_files(sha)
    local = worktree_changes(sha) if worktree else []
    if worktree:   # 從工作目錄打包：部署出去的是工作目錄的內容
        for c in local:
            p = os.path.join(ROOT, c["path"])
            if os.path.isfile(p):
                with open(p, "rb") as f:
                    files[c["path"]] = f.read()
            else:
                files.pop(c["path"], None)
    info["local_changes"] = local
    info["manifest"] = {install_path(k): hashlib.sha256(v).hexdigest() for k, v in sorted(files.items())}
    info["changes"] = changes_between(prev, sha) if prev else {"prev": None, "note": "沒有給上一版 (--prev)，不列改動", "commits": []}
    return info


def append_to_tar(tar_path: str, info: Dict[str, object]) -> None:
    data = json.dumps(info, ensure_ascii=False, indent=1).encode("utf-8")
    with tarfile.open(tar_path, "a") as tf:
        if MEMBER in tf.getnames():
            raise RuntimeError(f"{tar_path} 已經有 {MEMBER}")
        ti = tarfile.TarInfo(MEMBER)
        ti.size, ti.mtime, ti.mode = len(data), int(datetime.datetime.now().timestamp()), 0o644
        tf.addfile(ti, io.BytesIO(data))


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("sha")
    ap.add_argument("--prev", default="", help="目標盒子更新前的 commit (讀它的 build_info.py)；空的就不列改動")
    ap.add_argument("--worktree", action="store_true", help="從工作目錄打包 (含還沒進 git 的改動)")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--append-tar", help="git archive 出來的部署 tar：加入 code_dispatcher/release_info.json")
    g.add_argument("--out", help="寫到這個檔")
    a = ap.parse_args(argv)
    info = build(a.sha, a.prev.strip() or None, a.worktree)
    if a.append_tar:
        append_to_tar(a.append_tar, info)
    else:
        with open(a.out, "w", encoding="utf-8") as f:
            json.dump(info, f, ensure_ascii=False, indent=1)
    ch = info["changes"]
    print(f"release_info: {info['commit']['short']}  上一版 {ch.get('prev') or '—'}  改動 {ch.get('count', 0)} 個 commit"
          f"  未進 git {len(info['local_changes'])} 檔  manifest {len(info['manifest'])} 檔")
    return 0


if __name__ == "__main__":
    sys.exit(main())
