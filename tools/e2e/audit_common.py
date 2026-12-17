"""P211：tools/e2e 稽核工具共用的小函式 (outro_audit、punct_audit、repeat_audit、engine_matrix 都用這一份)。

- SKIP_DIRS／skip_dir：遞迴找結果檔時要整個略過的目錄 (fnmatch 樣式，比對目錄名本身，不比對根目錄)：
    .git、.cc_scratch、__pycache__、node_modules：版本庫、agent 暫存、Python 快取、node 套件，不會有 e2e 結果；
    pt_tmp*：pytest 暫存 (--basetemp=.cc_scratch/pt_tmp_…)，裡面是測試造的合成 json，混進來會汙染統計 (0350156)。
  各工具收哪些檔名維持各自原樣 (寫在各自的 docstring)，這裡只管略過哪些目錄。
- expand_roots：根目錄參數含 * ? [ 而且路徑本身不存在時自己 glob 展開 (P210，Windows 的 cmd／PowerShell 不展開萬用字元)。
- Fixtures：fixture 名稱 → dict (讀過就記住；utf-8-sig 讀，容許 BOM)。
本模組只用標準函式庫，不 import 其他稽核工具 (避免循環 import)。
"""
import fnmatch
import glob
import json
import os
import re
from pathlib import Path

SKIP_DIRS = (".git", ".cc_scratch", "__pycache__", "pt_tmp*", "node_modules")


def skip_dir(name, patterns=SKIP_DIRS):
    """目錄名 (單一段) 符合任一個略過樣式就回 True。"""
    return any(fnmatch.fnmatch(name, p) for p in patterns)


def walk(root, patterns=SKIP_DIRS):
    """os.walk，但略過 SKIP_DIRS 的目錄，子目錄、檔名都排序 (輸出順序固定)。產生 (目錄, 排序過的檔名清單)。"""
    for d, dirs, files in os.walk(root):
        dirs[:] = sorted(x for x in dirs if not skip_dir(x, patterns))
        yield d, sorted(files)


def expand_roots(roots):
    """P210：根目錄參數 → (存在的路徑清單, 不存在的參數清單)。參數含 * ? [ 而且路徑本身不存在時，用 glob.glob 展開
    (Windows 的 cmd／PowerShell 不展開萬用字元)；展開不到就算不存在。順序照參數，同一個路徑只留一次。"""
    out, missing = [], []
    for r in roots:
        r = str(r)
        if os.path.exists(r):
            hits = [r]
        elif any(c in r for c in "*?["):
            hits = sorted(glob.glob(r))
        else:
            hits = []
        if not hits:
            missing.append(r)
        for h in hits:
            if h not in out:
                out.append(h)
    return out, missing


class Fixtures:
    """fixture 名稱 → dict (讀過就記住)；不認得回 None。"""

    def __init__(self, folder):
        self.folder = Path(folder)
        self._cache = {}

    def get(self, name):
        if not isinstance(name, str) or not re.fullmatch(r"[\w.-]+", name):
            return None
        if name not in self._cache:
            p = self.folder / f"{name}.json"
            try:
                d = json.loads(p.read_text(encoding="utf-8-sig"))      # P210：容許 BOM
            except (OSError, ValueError):
                d = None
            self._cache[name] = d if isinstance(d, dict) and isinstance(d.get("lines"), list) else None
        return self._cache[name]
