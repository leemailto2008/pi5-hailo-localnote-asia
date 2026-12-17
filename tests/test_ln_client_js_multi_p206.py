"""P206c：BMP 多字名稱「看不見的字中間夾空白」，網頁 LN_CLIENT.setName 和後端 client_presence.clean_name 比對 (node 實跑，沒有 node 就 skip)。

背景 (mac dr 抽查 P205)：後端 _has_visible 把 Z 類當看得見 (`not in "MZ"` → `not in "M"`) 沒有測試抓到。
單字和 'a'+ch+'b' 抓不到：.strip() 只去頭尾，夾在中間的空白留著，「́　́」原碼兩邊都是訪客、突變後後端保留。
- 看不見的字：BMP 的 M*、Cf 裡 _CTRL_RE 沒拿掉的 (ZWJ、ZWNJ、阿拉伯數字符號…)、Z* 裡沒被拿掉的；中間空白用
  U+0020、U+00A0、U+3000、U+2000–200A、U+202F、U+205F。用 random.Random(固定 seed) 組名稱，另加三個固定例子。
- 網頁「訪客」時 name 回 autoName (後端回「訪客」)，所以先比「是不是訪客」，不是訪客才比字串。
- node：script 寫進 tmp_path 的 .js 檔再跑 `node 檔案` (不用 node -e：Windows 命令列 32K 上限，P205 WinError 206)，
  名稱清單從 stdin 送 (一次送一批)，跑完刪掉 .js 檔。
- 版本差照 P205：Python 是 Cn、node /\\P{Cn}/u 已指派才算；名稱只用 Python 已指派的字，另一條列出 BMP 的版本差。
不呼叫 git、不連網路。未在 Windows／Pi 驗證。
"""
import json
import os
import random
import shutil
import subprocess
import sys
import unicodedata
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "code_dispatcher"))
import client_presence as cp  # noqa: E402

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="沒有 node")

SEED = 206
SPACES = [0x20, 0xA0, 0x3000, *range(0x2000, 0x200B), 0x202F, 0x205F]
FIXED = ["́　́", "́ ́", "‍　‍"]


@pytest.fixture(autouse=True)
def _no_pi5_env(monkeypatch):
    for k in list(os.environ):
        if k.startswith("PI5_"):
            monkeypatch.delenv(k, raising=False)


def _ln_client_src():
    html = (ROOT / "code_dispatcher" / "ui.html").read_text(encoding="utf-8")
    start = html.index("window.LN_CLIENT = (function () {")
    end = html.index("})();", start) + len("})();")
    return html[start:end]


STUB = (
    "globalThis.window = globalThis;\n"
    "const _ls = {};\n"
    "globalThis.localStorage = {getItem: k => (k in _ls ? _ls[k] : null), setItem: (k, v) => { _ls[k] = String(v); }, removeItem: k => { delete _ls[k]; }};\n"
    "globalThis.navigator = {userAgent: 'Mozilla/5.0 (Windows NT 10.0)'};\n"
    "if (!globalThis.crypto) globalThis.crypto = require('crypto').webcrypto;\n"
)


def _run_node(tmp_dir, body, payload=None):
    """script 寫進 tmp_dir 的 .js 檔跑 `node 檔案`；payload (JSON) 從 stdin 送；跑完刪掉 .js 檔。回傳 stdout 的 JSON。"""
    js = Path(tmp_dir) / "ln_client_p206.js"
    js.write_text(STUB + _ln_client_src() + "\n" + body, encoding="utf-8")
    try:
        out = subprocess.run(["node", str(js)], input=json.dumps(payload if payload is not None else None),
                             capture_output=True, encoding="utf-8", timeout=120)
    finally:
        js.unlink()
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


WEB_BATCH = (
    "const names = JSON.parse(require('fs').readFileSync(0, 'utf8'));\n"
    "const res = names.map(x => { LN_CLIENT.setName(x); const n = LN_CLIENT.name; const g = n === LN_CLIENT.autoName;"
    " return [g, g ? '' : n]; });\n"
    "console.log(JSON.stringify(res));\n"
)


def _web(tmp_dir, names):
    return [tuple(r) for r in _run_node(tmp_dir, WEB_BATCH, names)]


def _py(name):
    n = cp.clean_name(name, encoded=False)
    g = n == cp.GUEST_NAME
    return (g, "" if g else n)


def _cat(c):
    return unicodedata.category(chr(c))


def _bmp():
    return [c for c in range(0x10000) if not 0xD800 <= c <= 0xDFFF]


def _pools():
    inv, vis = [], []
    for c in _bmp():
        ch, cat = chr(c), _cat(c)
        if cat == "Cn" or cp._CTRL_RE.search(ch):
            continue
        if cat[0] in "MZ" or cat == "Cf":
            inv.append(c)
        elif cat not in ("Cc", "Cs"):
            vis.append(c)
    return inv, vis


INV, VIS = _pools()


def _invisible_name(rng, n_min=2, n_max=7):
    """看不見的字和中間空白交錯 (至少一個空白夾在兩個看不見的字中間)；有時頭尾也帶空白。"""
    k = rng.randint(n_min, n_max)
    parts = [chr(rng.choice(INV))]
    for _ in range(k - 1):
        parts.append(chr(rng.choice(SPACES)) * rng.randint(1, 2))
        parts.append(chr(rng.choice(INV)))
    if rng.random() < 0.3:
        parts.insert(0, chr(rng.choice(SPACES)))
    if rng.random() < 0.3:
        parts.append(chr(rng.choice(SPACES)))
    return "".join(parts)


def _ids(prefix, names):
    return [f"{prefix}{i}" for i in range(len(names))]


def _check(tmp_path, names):
    web = _web(tmp_path, names)
    assert len(web) == len(names)
    bad = [(" ".join(f"{ord(c):04X}" for c in x), w, p) for x, w, p in zip(names, web, map(_py, names)) if w != p]
    return web, bad


# ---- 池子 ----

def test_pools_cover_m_cf_z():
    cats = {_cat(c)[:1] if _cat(c) != "Cf" else "Cf" for c in INV}
    assert {"M", "Cf", "Z"} <= cats
    assert 0x200D in INV and 0x200C in INV and 0x3000 in INV and 0x0301 in INV
    assert 0x200B not in INV and 0x2060 not in INV      # 這些 _CTRL_RE 會先拿掉，不算「看不見但留著」
    assert all(c in INV for c in SPACES) and len(VIS) > 40000


# ---- 固定例子 ----

@pytest.mark.parametrize("name", FIXED, ids=["acute_ideosp", "acute_sp", "zwj_ideosp"])
def test_fixed_invisible_with_inner_space_is_guest(tmp_path, name):
    (w,) = _web(tmp_path, [name])
    assert w == (True, "") and _py(name) == (True, "")
    assert cp._CTRL_RE.sub("", name).strip() == name          # 中間空白在 strip 後還在 (所以要看 Z)


# ---- 只有看不見的字＋中間空白 → 兩邊都是訪客 ----

def test_invisible_only_with_inner_spaces_match(tmp_path):
    rng = random.Random(SEED)
    names = FIXED + [_invisible_name(rng) for _ in range(800)]
    web, bad = _check(tmp_path, names)
    assert not bad, bad[:10]
    assert all(w == (True, "") for w in web)


def test_invisible_only_each_space_kind(tmp_path):
    """每種中間空白 × 幾個代表性看不見的字 (M、Cf、Z)，逐一不抽樣。"""
    reps = [0x0301, 0x0E31, 0x20DD, 0x200C, 0x200D, 0x0600, 0xFE0F, 0x3000, 0x1680]
    names = [chr(a) + chr(s) + chr(b) for s in SPACES for a in reps for b in reps]
    web, bad = _check(tmp_path, names)
    assert not bad, bad[:10]
    assert all(w == (True, "") for w in web)


# ---- 看不見的字＋空白＋一個看得見的字 → 兩邊都保留，結果相同 ----

def _with_visible(rng):
    base = _invisible_name(rng, 1, 5)
    pos = rng.choice([0, len(base), rng.randint(0, len(base))])
    return base[:pos] + chr(rng.choice(VIS)) + base[pos:]


def test_one_visible_anywhere_is_kept_and_matches(tmp_path):
    rng = random.Random(SEED + 1)
    names = [_with_visible(rng) for _ in range(800)]
    names += [chr(0x0301) + "　" + chr(0x0301) + "A", "A" + "　́", " ‍　x　‍ "]
    names = [x for x in names if len(x) <= cp.NAME_MAX]
    assert len(names) > 700
    web, bad = _check(tmp_path, names)
    assert not bad, bad[:10]
    assert all(not w[0] and w[1] for w in web)


def test_edge_spaces_are_trimmed_both_sides(tmp_path):
    """頭尾空白兩邊都去掉 (後端 .strip()、網頁 .trim())，中間的留著。"""
    names = [chr(s) + "́　x" + chr(s) for s in SPACES] + [chr(s) * 3 + "名" + chr(t) + "字" for s in SPACES for t in SPACES[:3]]
    web, bad = _check(tmp_path, names)
    assert not bad, bad[:10]
    assert web[0] == (False, "́　x")


def test_long_mixed_names_match(tmp_path):
    """超過 24 個 code point：切完才判 (看得見的字被切掉就是訪客)，兩邊一致。"""
    rng = random.Random(SEED + 2)
    names = []
    for _ in range(300):
        x = _invisible_name(rng, 6, 14)
        if rng.random() < 0.7:
            pos = rng.randint(0, len(x))
            x = x[:pos] + chr(rng.choice(VIS)) + x[pos:]
        names.append(x)
    names += ["́　" * 12 + "A", "A" + "́　" * 12, " " * 30 + "A"]
    web, bad = _check(tmp_path, names)
    assert not bad, bad[:10]
    assert web[-3] == (True, "") and web[-2] == (False, cp.clean_name(names[-2], encoded=False))
    assert any(w[0] for w in web[:300]) and any(not w[0] for w in web[:300])


# ---- 版本差 (照 P205)：Python 是 Cn、node 已指派 ----

def test_bmp_version_gap_is_listed(tmp_path):
    body = (
        "const out = []; for (let c = 0; c < 0x10000; c++) { if (c >= 0xD800 && c <= 0xDFFF) continue;"
        " if (/\\P{Cn}/u.test(String.fromCharCode(c))) out.push(c); }\n"
        "console.log(JSON.stringify({u: process.versions.unicode, a: out}));\n"
    )
    r = _run_node(tmp_path, body)
    gap = [c for c in r["a"] if _cat(c) == "Cn"]
    differ = []
    if gap:
        names = [chr(c) for c in gap] + ["́　" + chr(c) for c in gap]
        web = _web(tmp_path, names)
        differ = sorted({f"{ord(x[-1]):04X}" for x, w in zip(names, web) if w != _py(x)})   # 單字、夾空白兩種名稱，以碼位計
    if differ:
        pytest.xfail(f"node Unicode {r['u']} vs Python {unicodedata.unidata_version}：BMP 版本差 {len(gap)} 個碼位、"
                     f"名稱結果不同 {len(differ)} 個碼位：{' '.join(differ)}")
    assert not differ
