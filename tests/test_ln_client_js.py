"""網頁 LN_CLIENT (ui.html 頁首 script) 用 node 實際跑 (沒有 node 就 skip)。12-17 P194 Mac 回報：
- setName 以 UTF-16 切會留半個 emoji → encodeURIComponent 丟 URIError、請求標頭都不帶 → 改成以 code point 切、丟落單 surrogate；
- localStorage 讀回來的名稱也要過同一套清理；
- 網頁的字元類和後端 client_presence._CTRL_RE 要一樣 (整個 BMP 逐字元比，P194 突變網頁 5 抓 3)。"""
import json
import os
import re
import shutil
import subprocess

import pytest

import client_presence as cp

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="沒有 node")


def _html():
    return open(os.path.join(ROOT, "code_dispatcher", "ui.html"), encoding="utf-8").read()


def _ln_client_src():
    html = _html()
    start = html.index("window.LN_CLIENT = (function () {")
    end = html.index("})();", start) + len("})();")
    return html[start:end]


def _run_node(body, stored_name=None):
    stub = (
        "globalThis.window = globalThis;"
        "const _ls = {}; " + ("_ls.ln_client_name = " + json.dumps(stored_name) + ";" if stored_name is not None else "") +
        "globalThis.localStorage = {getItem: k => (k in _ls ? _ls[k] : null), setItem: (k, v) => { _ls[k] = String(v); }, removeItem: k => { delete _ls[k]; }};"
        "globalThis.navigator = {userAgent: 'Mozilla/5.0 (Windows NT 10.0)'};"
        "if (!globalThis.crypto) globalThis.crypto = require('crypto').webcrypto;"
    )
    js = stub + _ln_client_src() + "\n" + body
    out = subprocess.run(["node", "-e", js], capture_output=True, timeout=60)
    assert out.returncode == 0, out.stderr.decode("utf-8", "replace")
    return json.loads(out.stdout.decode("utf-8"))


def _cps(s):
    return [ord(c) for c in s]


def test_set_name_cuts_by_code_point_and_stays_encodable():
    emoji = chr(0x1F600)
    r = _run_node(
        "const out = {};"
        "LN_CLIENT.setName('你'.repeat(23) + " + json.dumps(emoji) + " + '好');"
        "out.a = LN_CLIENT.name; out.aenc = encodeURIComponent(LN_CLIENT.name).length > 0;"
        "LN_CLIENT.setName(" + json.dumps(emoji * 20) + "); out.b = LN_CLIENT.name;"
        "LN_CLIENT.setName(" + json.dumps(emoji * 30) + "); out.c = LN_CLIENT.name;"
        "LN_CLIENT.setName('  ' + 'x'.repeat(24)); out.d = LN_CLIENT.name;"
        "console.log(JSON.stringify(out));")
    assert r["a"] == "你" * 23 + emoji and r["aenc"]          # 24 個 code point，emoji 完整
    assert r["b"] == emoji * 20                                # 20 個 emoji 全留 (原本只留 12)
    assert r["c"] == emoji * 24                                # 和後端 NAME_MAX 同樣以 code point 算
    assert len(r["c"]) == cp.NAME_MAX
    # 前面的空白先去掉再切 (和後端 clean_name 一樣)：留 24 個字，不是 22 (P194 Mac 網頁突變「拿掉切前 .trim()」存活)
    assert r["d"] == "x" * 24 and cp.clean_name("  " + "x" * 24) == "x" * 24


def test_stored_name_is_cleaned_on_load():
    lone_high = chr(0xD83D)                                    # 落單的 surrogate (舊版存下的半個 emoji)
    rlo = chr(0x202E)
    r = _run_node("console.log(JSON.stringify({n: LN_CLIENT.name, ok: encodeURIComponent(LN_CLIENT.name).length > 0}));",
                  stored_name="會議室" + lone_high + rlo + "<b>")
    assert r["n"] == "會議室b" and r["ok"]


def test_browser_and_backend_strip_the_same_characters():
    """整個 BMP (不含 surrogate) 逐字元：網頁 clean() 拿掉的字元＝後端 _CTRL_RE 拿掉的字元。"""
    r = _run_node(
        "const gone = [];"
        "for (let c = 0; c < 0x10000; c++) { if (c >= 0xD800 && c <= 0xDFFF) continue;"
        "  const ch = String.fromCharCode(c); LN_CLIENT.setName('a' + ch + 'b'); if (LN_CLIENT.name === 'ab') gone.push(c); }"
        "console.log(JSON.stringify(gone));")
    js_gone = set(r)
    py_gone = {c for c in range(0x10000) if not (0xD800 <= c <= 0xDFFF) and cp._CTRL_RE.fullmatch(chr(c))}
    # 空白類在兩邊都只是 trim 前後、不在中間被拿掉 → 'a' + ' ' + 'b' 不會變 'ab'，兩邊一致不必特別處理
    assert js_gone == py_gone, (sorted(js_gone - py_gone)[:20], sorted(py_gone - js_gone)[:20])


def _fetch_wrapper_src():
    html = _html()
    start = html.index("(function () {\n  const orig = window.fetch.bind(window);".replace("\n", "\r\n" if "\r\n" in html else "\n"))
    end = html.index("})();", start) + len("})();")
    return html[start:end]


def _run_node_fetch(pre, body, stored_name):
    stub = (
        "globalThis.window = globalThis;"
        "const _ls = {}; " + ("_ls.ln_client_name = " + json.dumps(stored_name) + ";" if stored_name is not None else "") +
        "globalThis.localStorage = {getItem: k => (k in _ls ? _ls[k] : null), setItem: (k, v) => { _ls[k] = String(v); }, removeItem: k => { delete _ls[k]; }};"
        "globalThis.navigator = {userAgent: 'Mozilla/5.0 (Windows NT 10.0)'};"
        "if (!globalThis.crypto) globalThis.crypto = require('crypto').webcrypto;"
    )
    js = stub + pre + _ln_client_src() + "\n" + _fetch_wrapper_src() + "\n" + body
    out = subprocess.run(["node", "-e", js], capture_output=True, timeout=60)
    assert out.returncode == 0, out.stderr.decode("utf-8", "replace")
    return json.loads(out.stdout.decode("utf-8"))


def test_fetch_wrapper_adds_identity_headers_only_to_api():
    """頁首 fetch 包裝：/api/ 請求 (相對路徑或同源完整網址) 帶 X-LN-Client／X-LN-Client-Name (URL 編碼)、保留原本的標頭；其他網址不帶。"""
    r = _run_node_fetch(
        "const _calls = []; globalThis.location = {origin: 'http://box'};"
        "globalThis.fetch = (input, init) => { const h = new Headers((init && init.headers) || undefined);"
        "  _calls.push({url: typeof input === 'string' ? input : input.url, cid: h.get('X-LN-Client'),"
        "              name: h.get('X-LN-Client-Name'), ct: h.get('Content-Type')}); return Promise.resolve('ok'); };",
        "LN_CLIENT.setName('會議室 A');"
        "(async () => {"
        "  await fetch('/api/status');"
        "  await fetch('http://box/api/record', {method: 'POST', headers: {'Content-Type': 'application/json'}});"
        "  await fetch('/static/x.js');"
        "  await fetch('http://other/api/status');"
        "  console.log(JSON.stringify({id: LN_CLIENT.id, calls: _calls}));"
        "})();",
        None)
    c = r["calls"]
    assert c[0]["cid"] == r["id"] and c[0]["name"] == "%E6%9C%83%E8%AD%B0%E5%AE%A4%20A"
    assert c[1]["cid"] == r["id"] and c[1]["ct"] == "application/json"       # 原本的標頭留著
    assert c[2]["cid"] is None and c[3]["cid"] is None                         # 非 /api/、別的網站不帶
    assert cp.clean_name(c[0]["name"]) == "會議室 A"                           # 後端解得回同一個名稱


def test_only_invisible_name_falls_back_to_auto_name():
    """只剩看不見的字 (tag 字元、異體字選擇符、CGJ、組合記號) 的名稱當空的 → autoName；和後端 _has_visible 對 BMP＋常用星號外字元一致。"""
    probes = [[0xE0020, 0xE0041], [0xFE0F], [0xE0100], [0x034F], [0x180B], [0x17B4], [0x0301], [0x61, 0x0301], [0x2764, 0xFE0F]]
    r = _run_node(
        "const out = [];"
        "for (const cps of " + json.dumps(probes) + ") { LN_CLIENT.setName(String.fromCodePoint(...cps));"
        "  out.push(LN_CLIENT.name === LN_CLIENT.autoName ? null : Array.from(LN_CLIENT.name).map(c => c.codePointAt(0))); }"
        "console.log(JSON.stringify(out));")
    for cps, got in zip(probes, r):
        py = cp.clean_name("".join(chr(c) for c in cps))
        assert (got is None) == (py == cp.GUEST_NAME), (cps, got, py)
        if got is not None:
            assert got == [ord(c) for c in py]
