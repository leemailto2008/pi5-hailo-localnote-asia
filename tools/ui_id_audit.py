#!/usr/bin/env python3
"""ui_id_audit.py — 稽核 HTML（含內嵌 JS）的元素 id（P197）。

用法：
    python tools/ui_id_audit.py [--strict] [--allow tools/ui_id_audit_allow.txt] a.html [b.html ...]

三類結果（每個檔案各自報告）：
    (a) HTML 重複的 id                         → 錯
    (b) JS 用到、HTML 沒有的 id                → 錯（JS 執行時自己產生的、或在允許清單的除外）
    (c) HTML 有、JS 沒用到的 id                → 只列出，不算錯
        （P197b：JS 裡任何整串剛好等於某個 HTML id 的字串字面值也算引用，例如
        setAsrNote('liveAsrNote', …)；只靠字串才從 (c) 拿掉的 id 另外列出。
        這條只讓 (c) 變少，不影響 (a)(b) 和 --strict。）
--strict：(a) 或 (b) 非空，結束碼 1；否則 0。
--allow-only-a：只把 (a) 當錯（給舊版面檔 ui_bak01.html 用）。

JS 用到的 id 只認字面字串：$('x')、document.getElementById("x")、getElementById('x')，
也看 onclick="…" 之類的屬性。動態組字串（'a' + n、`${x}`）無法判斷，不處理。
JS 自己產生的 id（不算缺）：.id = 'x'、setAttribute('id','x')、template/innerHTML 字串裡的 id="x"。
允許清單：每行「id 原因」，# 開頭是註解；只應放 JS 執行時才產生、又認不出來的 id。

只用標準函式庫。路徑統一用 '/'，讀檔一律 encoding="utf-8"。
"""
from __future__ import annotations

import argparse
import re
import sys
from html.parser import HTMLParser
from pathlib import Path

_Q = r"""(['"`])([^'"`\\\n$]+)\1"""
# $('x') 以及區域的別名 $f('x')、$$('x')（ui.html 的 Issue 回報用 const $f = id => getElementById(id)）
RE_DOLLAR = re.compile(r"(?<![\w$.])\$\w*\(\s*" + _Q + r"\s*\)")
RE_GEBI = re.compile(r"getElementById\(\s*" + _Q + r"\s*\)")
RE_SET_ID = re.compile(r"""\.id\s*=\s*(['"`])([^'"`\\\n$]+)\1""")
RE_SET_ATTR = re.compile(r"""setAttribute\(\s*(['"`])id\1\s*,\s*(['"`])([^'"`\\\n$]+)\2""")
# template／innerHTML 字串裡的 id="x"（含跳脫的 id=\"x\"）
RE_TPL_ID = re.compile(r"""(?<![\w-])id=\\?(['"])([^'"\\\s$<>]+)\\?\1""")
# P197b：任何字串字面值（不含 $、跳脫、換行，所以有 ${} 的樣板字串不算）
RE_ANY_STR = re.compile(_Q)
RE_BLOCK_COMMENT = re.compile(r"/\*.*?\*/", re.S)
RE_LINE_COMMENT = re.compile(r"(?m)(^|[ \t;{}()])//[^\n]*")


def _blank(m: "re.Match[str]") -> str:
    return re.sub(r"[^\n]", " ", m.group(0))


def strip_js_comments(js: str) -> str:
    """把 JS 註解換成空白（保留換行，行號不變）。'//' 前面要是行首或空白／標點，避免吃到 'http://'。"""
    js = RE_BLOCK_COMMENT.sub(_blank, js)

    def line(m: "re.Match[str]") -> str:
        return m.group(1) + " " * (len(m.group(0)) - len(m.group(1)))

    return RE_LINE_COMMENT.sub(line, js)


class _Scan(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=False)
        self.html_ids: dict[str, list[int]] = {}
        self.js_refs: dict[str, list[int]] = {}
        self.js_made: dict[str, list[int]] = {}
        self.js_strs: dict[str, list[int]] = {}
        self._in_script = False
        self._in_style = False

    def _add(self, d: dict[str, list[int]], k: str, line: int) -> None:
        d.setdefault(k, []).append(line)

    def _scan_js(self, text: str, line0: int, strip: bool = True) -> None:
        if strip:
            text = strip_js_comments(text)
        for rx, gi, target in (
            (RE_DOLLAR, 2, self.js_refs),
            (RE_GEBI, 2, self.js_refs),
            (RE_SET_ID, 2, self.js_made),
            (RE_SET_ATTR, 3, self.js_made),
            (RE_TPL_ID, 2, self.js_made),
        ):
            for m in rx.finditer(text):
                self._add(target, m.group(gi), line0 + text.count("\n", 0, m.start()))
        for m in RE_ANY_STR.finditer(text):
            self._add(self.js_strs, m.group(2), line0 + text.count("\n", 0, m.start()))

    def handle_starttag(self, tag, attrs):
        line = self.getpos()[0]
        for k, v in attrs:
            if v is None:
                continue
            if k == "id" and not self._in_script:
                if v:
                    self._add(self.html_ids, v, line)
            elif k.startswith("on"):
                self._scan_js(v, line, strip=False)
        if tag == "script":
            self._in_script = True
        elif tag == "style":
            self._in_style = True

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag in ("script", "style"):
            self._in_script = self._in_style = False

    def handle_endtag(self, tag):
        if tag == "script":
            self._in_script = False
        elif tag == "style":
            self._in_style = False

    def handle_data(self, data):
        if self._in_script:
            self._scan_js(data, self.getpos()[0])


def load_allow(path: Path | None) -> dict[str, str]:
    allow: dict[str, str] = {}
    if path is None or not path.is_file():
        return allow
    for raw in path.read_text(encoding="utf-8").splitlines():
        s = raw.strip()
        if not s or s.startswith("#"):
            continue
        parts = s.split(None, 1)
        allow[parts[0]] = parts[1] if len(parts) > 1 else ""
    return allow


def audit_text(text: str, allow: dict[str, str] | None = None) -> dict:
    allow = allow or {}
    sc = _Scan()
    sc.feed(text)
    sc.close()
    dup = {k: v for k, v in sc.html_ids.items() if len(v) > 1}
    missing, generated, allowed = {}, {}, {}
    for k, v in sc.js_refs.items():
        if k in sc.html_ids:
            continue
        if k in sc.js_made:
            generated[k] = v
        elif k in allow:
            allowed[k] = v
        else:
            missing[k] = v
    unused = {k: v for k, v in sc.html_ids.items() if k not in sc.js_refs and k not in sc.js_strs}
    str_only = {k: v for k, v in sc.html_ids.items() if k not in sc.js_refs and k in sc.js_strs}
    return {
        "a_dup": dup,
        "b_missing": missing,
        "b_generated": generated,
        "b_allowed": allowed,
        "c_unused": unused,
        "c_str_only": str_only,
        "n_html_ids": len(sc.html_ids),
        "n_js_refs": len(sc.js_refs),
    }


def audit_file(path: Path, allow: dict[str, str] | None = None) -> dict:
    return audit_text(Path(path).read_text(encoding="utf-8"), allow)


def _fmt(d: dict[str, list[int]]) -> list[str]:
    return [f"    {k}  (行 {', '.join(str(n) for n in v)})" for k, v in sorted(d.items())]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="HTML 元素 id 稽核（P197）")
    ap.add_argument("files", nargs="+")
    ap.add_argument("--strict", action="store_true", help="(a)(b) 任一非空就結束碼 1")
    ap.add_argument("--only-dup", action="store_true", help="--strict 時只看 (a)")
    ap.add_argument("--allow", default=str(Path(__file__).with_name("ui_id_audit_allow.txt")))
    ap.add_argument("--max-unused", type=int, default=20, help="(c) 最多列幾個（0=全列）")
    args = ap.parse_args(argv)
    allow = load_allow(Path(args.allow))
    bad = False
    for f in args.files:
        p = Path(f)
        if not p.is_file():
            print(f"找不到檔案：{p.as_posix()}", file=sys.stderr)
            return 2
        r = audit_file(p, allow)
        print(f"== {p.as_posix()}  (HTML id {r['n_html_ids']} 個，JS 引用 {r['n_js_refs']} 個)")
        print(f"  (a) HTML 重複的 id：{len(r['a_dup'])}")
        print("\n".join(_fmt(r["a_dup"])))
        print(f"  (b) JS 用到、HTML 沒有：{len(r['b_missing'])}")
        print("\n".join(_fmt(r["b_missing"])))
        if r["b_generated"]:
            print(f"      （JS 自己產生，已排除：{len(r['b_generated'])}）")
            print("\n".join(_fmt(r["b_generated"])))
        if r["b_allowed"]:
            print(f"      （允許清單排除：{len(r['b_allowed'])}）")
            print("\n".join(_fmt(r["b_allowed"])))
        print(f"  (c) HTML 有、JS 沒用到（不算錯）：{len(r['c_unused'])}")
        items = _fmt(r["c_unused"])
        lim = args.max_unused
        print("\n".join(items if lim <= 0 else items[:lim]))
        if lim > 0 and len(items) > lim:
            print(f"    …其餘 {len(items) - lim} 個略（--max-unused 0 全列）")
        if r["c_str_only"]:
            print(f"      （只靠 JS 字串字面值引用，已從 (c) 拿掉：{len(r['c_str_only'])}）")
            print("\n".join(_fmt(r["c_str_only"])))
        if r["a_dup"] or (r["b_missing"] and not args.only_dup):
            bad = True
    return 1 if (args.strict and bad) else 0


if __name__ == "__main__":
    sys.exit(main())
