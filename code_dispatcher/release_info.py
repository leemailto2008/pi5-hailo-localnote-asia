# -*- coding: utf-8 -*-
"""網頁「🏷️ 版本」按鍵 (GET /api/version，2026-12-04 Andrew：同事更新 .229 時記下對上的 commit 與改動說明)。
讀部署包裡的 release_info.json (tools/ci/make_release_info.py 在 PC 打包時產生)，再即時比對 manifest，
列出部署後在盒子上被改過／不見的檔案 (還沒進 git 的改動)。只讀檔案，不跑推論、不下 HCI 指令。"""
import hashlib
import json
import logging
import os
from typing import Any, Dict, List, Optional

import build_info

logger = logging.getLogger(__name__)
APP_DIR = os.path.dirname(os.path.abspath(__file__))
RELEASE_FILE = os.path.join(APP_DIR, "release_info.json")


def load(path: str = RELEASE_FILE) -> Optional[Dict[str, Any]]:
    """部署包的版本說明；沒有這個檔 (舊的部署方式) 回傳 None，壞掉的檔也回 None 並記 log。"""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as e:
        logger.warning("[Version] 讀不到 %s：%s", path, e)
        return None
    return data if isinstance(data, dict) else None


def _sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 16), b""):
            h.update(block)
    return h.hexdigest()


def modified_on_box(manifest: Dict[str, str], app_dir: str = APP_DIR) -> List[Dict[str, str]]:
    """和部署時的 manifest 比：內容不同 (modified) 或不見了 (missing) 的檔案。"""
    out = []
    for rel, digest in sorted(manifest.items()):
        p = os.path.join(app_dir, rel)
        try:
            if _sha256(p) != digest:
                out.append({"path": rel, "state": "modified"})
        except FileNotFoundError:
            out.append({"path": rel, "state": "missing"})
        except OSError as e:
            out.append({"path": rel, "state": f"unreadable: {e}"})
    return out


def version_info(path: str = RELEASE_FILE, app_dir: str = APP_DIR) -> Dict[str, Any]:
    """GET /api/version：commit、和上一版的改動、還沒進 git 的改動 (打包時的工作目錄改動＋部署後在盒子上改過的檔)。"""
    commit = "" if build_info.COMMIT.startswith("$") else build_info.COMMIT
    rel = load(path)
    info: Dict[str, Any] = {"version": build_info.version(), "commit": commit or None,
                            "commit_date": None if build_info.COMMIT_DATE.startswith("$") else build_info.COMMIT_DATE}
    if rel is None:
        info["release"] = None
        info["note"] = "這次部署沒有附版本說明 (舊的部署方式)，只知道 commit" if commit else "不是用 git 打包的部署 (dev)，沒有版本說明"
        return info
    rc = (rel.get("commit") or {})
    info["release"] = {k: rel.get(k) for k in ("commit", "changes", "local_changes", "generated_at", "generated_on")}
    # 版本說明和 build_info 對不上 (例如只換了部分檔案、說明檔是舊的)：照實標出來，別讓同事記錯 commit
    if commit and rc.get("short") and not str(rc.get("sha", "")).startswith(commit) and rc.get("short") != commit:
        info["mismatch"] = f"版本說明是 {rc.get('short')}，程式是 {commit}"
    manifest = rel.get("manifest") or {}
    info["modified_on_box"] = modified_on_box(manifest, app_dir) if isinstance(manifest, dict) else []
    return info
