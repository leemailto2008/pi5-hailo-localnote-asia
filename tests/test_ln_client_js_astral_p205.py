"""P205：網頁 LN_CLIENT (ui.html) 和後端 client_presence.clean_name 的名稱清理，一致性從 BMP 擴到 BMP 以外 (U+10000–U+10FFFF)。
tests/test_ln_client_js.py 只逐字元比 BMP。網頁拿字元的 regex 沒有 u 旗標、後端 _CTRL_RE 只列 BMP，兩邊對 BMP 以外的字都不擋；
但「只剩看不見的字＝訪客」(網頁 /^[\\p{M}\\p{Cf}\\p{Z}]*$/u、後端 _has_visible) 會用到 BMP 以外的分類，切 24 個 code point 也會碰到 surrogate pair。

Unicode 版本：node (ICU) 和 Python (unicodedata) 版本可能不同，不寫死；執行時讀 process.versions.unicode 和 unicodedata.unidata_version。
只有「Python 是 Cn、node 有指派」的碼位算版本差，單獨列在 test_unicode_version_gap_is_listed (有就 xfail)；其他不一致照實失敗。
沒有 node 就 skip。未在 Windows／Pi 驗證 (node 和 Python 的 Unicode 版本在那兩邊可能不同，測試是讀版本判定的)。"""
import json
import os
import random
import shutil
import subprocess
import tempfile
import unicodedata
from pathlib import Path

import pytest

import client_presence as cp

ROOT = Path(__file__).resolve().parent.parent
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="沒有 node")

ASTRAL_FIRST, ASTRAL_LAST = 0x10000, 0x10FFFF


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for k in [k for k in __import__("os").environ if k.startswith("PI5_")]:
        monkeypatch.delenv(k, raising=False)


def _ln_client_src():
    html = (ROOT / "code_dispatcher" / "ui.html").read_text(encoding="utf-8")
    start = html.index("window.LN_CLIENT = (function () {")
    end = html.index("})();", start) + len("})();")
    return html[start:end]


def _run_node(body):
    stub = (
        "globalThis.window = globalThis;"
        "const _ls = {};"
        "globalThis.localStorage = {getItem: k => (k in _ls ? _ls[k] : null), setItem: (k, v) => { _ls[k] = String(v); }, removeItem: k => { delete _ls[k]; }};"
        "globalThis.navigator = {userAgent: 'Mozilla/5.0 (Windows NT 10.0)'};"
        "if (!globalThis.crypto) globalThis.crypto = require('crypto').webcrypto;"
    )
    # 寫成暫存檔再跑：碼位清單很長時 `node -e` 的命令列會超過 Windows 的 32K 上限 (WinError 206，12-17 PC)
    with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8", delete=False) as f:
        f.write(stub + _ln_client_src() + "\n" + body)
        path = f.name
    try:
        out = subprocess.run(["node", path], capture_output=True, timeout=60)
    finally:
        os.unlink(path)
    assert out.returncode == 0, out.stderr.decode("utf-8", "replace")
    return json.loads(out.stdout.decode("utf-8"))


def _web_probe(cps):
    """一次 node 呼叫送一批碼位：每個碼位回 ('a'+ch+'b' 的結果 (碼位 list)、單獨一個字當名稱時是不是訪客)。"""
    r = _run_node(
        "const out = {};"
        "for (const c of " + json.dumps(list(cps)) + ") { const ch = String.fromCodePoint(c);"
        "  LN_CLIENT.setName('a' + ch + 'b'); const n = Array.from(LN_CLIENT.name, x => x.codePointAt(0));"
        "  LN_CLIENT.setName(ch); const g = LN_CLIENT.name === LN_CLIENT.autoName;"
        "  out[c] = [n, g]; }"
        "console.log(JSON.stringify(out));")
    return {int(k): (v[0], v[1]) for k, v in r.items()}


def _py_probe(c):
    ch = chr(c)
    return [ord(x) for x in cp.clean_name("a" + ch + "b", encoded=False)], cp.clean_name(ch, encoded=False) == cp.GUEST_NAME


def _versions():
    node = _run_node("console.log(JSON.stringify(process.versions.unicode))")
    return node, unicodedata.unidata_version


_ASSIGNED_CACHE = []


def _node_assigned(cps=None):
    """node 認為已指派 (不是 Cn) 的 BMP 以外碼位 (整個集合；一次 node 呼叫，cps 只為了和呼叫端寫法一致，不送進 node)。"""
    if not _ASSIGNED_CACHE:
        r = _run_node("const o = []; for (let c = 0x10000; c <= 0x10FFFF; c++) { if (/\\P{Cn}/u.test(String.fromCodePoint(c))) o.push(c); } console.log(JSON.stringify(o));")
        _ASSIGNED_CACHE.append(set(r))
    return _ASSIGNED_CACHE[0]


def _is_version_gap(c, node_assigned):
    """Python 是 Cn (未指派) 而 node 有指派 → 只是 Unicode 版本差，不是邏輯不一致。"""
    return unicodedata.category(chr(c)) == "Cn" and c in node_assigned


def _diff(cps):
    """回 (真的不一致的碼位說明, 版本差的碼位)。"""
    web = _web_probe(cps)
    bad = [c for c in cps if web[c] != _py_probe(c)]
    asg = _node_assigned(bad) if bad else set()
    gap = sorted(c for c in bad if _is_version_gap(c, asg))
    real = [(hex(c), web[c], _py_probe(c)) for c in bad if c not in set(gap)]
    return real, gap


# ── 抽樣：每個 plane 的已指派區段各取一批 (固定 seed)，加區段頭尾 ──
_BLOCKS = {
    "linearB": (0x10000, 0x100FF), "gothic": (0x10330, 0x1034F), "kaithi": (0x11080, 0x110CF),
    "egyptianFmt": (0x13430, 0x1345F), "shorthandFmt": (0x1BC80, 0x1BCAF), "musicSym": (0x1D100, 0x1D1FF),
    "mathAlnum": (0x1D400, 0x1D7FF), "mendeKikakui": (0x1E800, 0x1E8DF), "mahjong": (0x1F000, 0x1F02F),
    "regionalInd": (0x1F1E6, 0x1F1FF), "emojiMisc": (0x1F300, 0x1F5FF), "emojiFace": (0x1F600, 0x1F64F),
    "emojiSupp": (0x1F900, 0x1F9FF), "skinTone": (0x1F3FB, 0x1F3FF),
    "cjkB": (0x20000, 0x2A6DF), "cjkC": (0x2A700, 0x2B739), "cjkD": (0x2B740, 0x2B81D), "cjkE": (0x2B820, 0x2CEA1),
    "cjkF": (0x2CEB0, 0x2EBE0), "cjkCompat": (0x2F800, 0x2FA1D), "cjkG": (0x30000, 0x3134A),
    "unassigned3to13": (0x40000, 0xDFFFF), "tagChars": (0xE0000, 0xE007F), "varSelSupp": (0xE0100, 0xE01EF),
    "afterVS": (0xE01F0, 0xEFFFF), "pua15": (0xF0000, 0xFFFFD), "nonchar15": (0xFFFFE, 0xFFFFF),
    "pua16": (0x100000, 0x10FFFD), "nonchar16": (0x10FFFE, 0x10FFFF),
}


def _sample(lo, hi, k, rng):
    pts = {lo, hi, min(lo + 1, hi), max(hi - 1, lo)}
    while len(pts) < min(k + 4, hi - lo + 1):
        pts.add(rng.randint(lo, hi))
    return sorted(pts)


_BLOCK_IDS = list(_BLOCKS)


@pytest.mark.parametrize("block", _BLOCK_IDS, ids=_BLOCK_IDS)
def test_sampled_astral_name_and_guest_match_backend(block):
    lo, hi = _BLOCKS[block]
    cps = _sample(lo, hi, 12, random.Random(205 + lo))
    real, gap = _diff(cps)
    assert not real, real          # 版本差 (gap) 不算，另在 test_unicode_version_gap_is_listed 列出


def test_astral_invisible_probes_are_guest_on_both_sides():
    """明確的看不見的字：單獨當名稱兩邊都要是訪客；夾在字中間不被拿掉 (兩邊都不擋，只是名稱照留)。"""
    probes = [0xE0001, 0xE0020, 0xE0041, 0xE007F, 0xE0100, 0xE01EF, 0x1D173, 0x1BCA0, 0x110BD, 0x13430, 0x1D167]
    web = _web_probe(probes)
    for c in probes:
        if unicodedata.category(chr(c)) in ("Cn",):
            continue                                        # 版本差，另測
        name, guest = web[c]
        assert guest is True, hex(c)
        assert guest == _py_probe(c)[1], hex(c)
        assert name == [0x61, c, 0x62] and _py_probe(c)[0] == name, hex(c)


def test_astral_visible_probes_are_kept_on_both_sides():
    probes = [0x1F600, 0x20000, 0x2A6DF, 0xF0000, 0x10FFFD, 0x1D400, 0x10000, 0x1F1E6, 0x1F3FB]
    web = _web_probe(probes)
    for c in probes:
        assert web[c] == ([0x61, c, 0x62], False) == _py_probe(c), hex(c)


_MULTI = {
    "tags_only": [0xE0041, 0xE0042, 0xE0043],
    "tag_then_visible": [0xE0041, 0x78],
    "visible_then_tag": [0x78, 0xE0041],
    "vs_then_cjkB": [0xE0100, 0x20000],
    "fmt_run_only": [0x1D173, 0x1D174, 0x1D175, 0x1BCA0],
    "mark_then_emoji": [0x1D167, 0x1F600],
    "tag_run_then_pua": [0xE0020, 0xE0021, 0xF0000],
    "emoji_vs_only": [0xFE0F, 0xE0100],
}


@pytest.mark.parametrize("case", list(_MULTI), ids=list(_MULTI))
def test_multi_char_names_same_on_both_sides(case):
    """多個字的名稱：整串只剩看不見的字才是訪客；只要有一個看得見的字 (不論位置) 就保留。"""
    s = "".join(chr(c) for c in _MULTI[case])
    r = _run_node("LN_CLIENT.setName(" + json.dumps(s) + "); console.log(JSON.stringify([Array.from(LN_CLIENT.name, x => x.codePointAt(0)), LN_CLIENT.name === LN_CLIENT.autoName]));")
    out = cp.clean_name(s, encoded=False)
    guest = out == cp.GUEST_NAME
    assert r[1] == guest
    if not guest:                    # 訪客時網頁回的是 autoName (裝置·ID)、後端回「訪客」，名稱本身不比
        assert r[0] == [ord(x) for x in out]


# ── 整個 BMP 以外逐碼位 (node 一次呼叫，約 1 秒) ──
def test_full_astral_sweep_matches_backend():
    r = _run_node(
        "const stripped = [], guest = [];"
        "for (let c = 0x10000; c <= 0x10FFFF; c++) { const ch = String.fromCodePoint(c);"
        "  LN_CLIENT.setName('a' + ch + 'b'); if (LN_CLIENT.name !== 'a' + ch + 'b') stripped.push([c, Array.from(LN_CLIENT.name, x => x.codePointAt(0))]);"
        "  LN_CLIENT.setName(ch); if (LN_CLIENT.name === LN_CLIENT.autoName) guest.push(c); }"
        "console.log(JSON.stringify({stripped, guest}));")
    js_stripped = {c: n for c, n in r["stripped"]}
    js_guest = set(r["guest"])
    py_stripped, py_guest = {}, set()
    for c in range(ASTRAL_FIRST, ASTRAL_LAST + 1):
        n, g = _py_probe(c)
        if n != [0x61, c, 0x62]:
            py_stripped[c] = n
        if g:
            py_guest.add(c)
    assert js_stripped == py_stripped, (sorted(set(js_stripped) ^ set(py_stripped))[:20])
    diff = js_guest ^ py_guest
    asg = _node_assigned(sorted(diff)) if diff else set()
    real = sorted(c for c in diff if not _is_version_gap(c, asg))
    assert not real, [hex(c) for c in real[:20]]


# ── 切 24 個 code point ──
_A = chr(0x20000)      # CJK 擴充 B，UTF-16 2 單位
_E = chr(0x1F600)
_T = chr(0xE0041)      # tag 字元，看不見但不被拿掉


def _cut_cases():
    return {
        "astral30": _A * 30,
        "emoji30": _E * 30,
        "emoji24": _E * 24,
        "emoji25": _E * 25,
        "mix_bmp_astral": "你" * 12 + _A * 20,
        "astral_then_bmp": _A * 23 + "好壞",
        "lead_space": "  " + _E * 26,
        "trim_after_cut": _A * 23 + " " + "x" * 5,
        "tag_inside": ("a" + _T) * 15,
        "emoji_zwj": (_E + chr(0x200D)) * 20,         # ZWJ 本身不在 _CTRL_RE
        "ctrl_inside": (_A + "<" + chr(0x202E)) * 20,
    }


@pytest.mark.parametrize("case", list(_cut_cases()), ids=list(_cut_cases()))
def test_cut_24_code_points_same_on_both_sides(case):
    s = _cut_cases()[case]
    r = _run_node("LN_CLIENT.setName(" + json.dumps(s) + "); console.log(JSON.stringify(Array.from(LN_CLIENT.name, x => x.codePointAt(0))));")
    py = [ord(x) for x in cp.clean_name(s, encoded=False)]
    assert r == py
    assert len(py) <= cp.NAME_MAX


def test_cut_astral_is_by_code_point_not_utf16():
    """30 個 BMP 以外的字：兩邊都留 24 個 code point (= 48 個 UTF-16 單位)，不是 24 個 UTF-16 單位 (12 個字)。"""
    s = _A * 30
    r = _run_node("LN_CLIENT.setName(" + json.dumps(s) + "); console.log(JSON.stringify(Array.from(LN_CLIENT.name, x => x.codePointAt(0))));")
    assert r == [0x20000] * 24
    out = cp.clean_name(s, encoded=False)
    assert out == _A * 24 and len(out.encode("utf-16-le")) // 2 == 48


# ── Unicode 版本差 ──
def test_unicode_version_gap_is_listed():
    """node 的 Unicode 比 Python 新時，新指派、類別是 M／Cf／Z 的字，網頁會當看不見、後端 (Cn) 當看得見 → 單獨一個字時兩邊不一致。
    這只是版本差：有就 xfail 並寫明兩邊版本與碼位；沒有就通過。其他不一致由上面的測試負責。"""
    node_v, py_v = _versions()
    cand = [c for c in range(ASTRAL_FIRST, ASTRAL_LAST + 1) if unicodedata.category(chr(c)) == "Cn"]
    asg = _node_assigned()
    gap_cps = sorted(c for c in cand if c in asg)
    web = _web_probe(gap_cps) if gap_cps else {}
    mism = [c for c in gap_cps if web[c] != _py_probe(c)]
    if mism:
        pytest.xfail("Unicode 版本差：node %s vs Python %s；Python 未指派 (Cn)、node 已指派且名稱處理不同的碼位共 %d 個，例如 %s"
                     % (node_v, py_v, len(mism), ", ".join(hex(c) for c in mism[:8])))
