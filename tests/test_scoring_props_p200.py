"""P200（2026-12-17 localnote@mac）：評分程式 (tools/e2e/scoring.py、stage_cer.py) 的獨立重算＋各語系性質測試。

1. 獨立重算：測試檔自己寫編輯距離 (_ed，整張 DP 表) 和字／詞的切法，對 random.Random(固定 seed) 造的字串比 scoring.cer、
   stage_cer.wer_num(..., numnorm=False)。兩邊對標點、空白、大小寫的處理 (讀 scoring.norm、stage_cer.words 得出)：
   - CER：先 scoring.zh_variant_norm (OpenCC s2twp＋異體字表，屬外部字表，直接用)，再逐字元只留 Unicode 類別 L／N (標點、空白、符號都丟)，
     拉丁字母逐字 NFKC 後剛好一個 LATIN 字母就轉小寫 (全形 Ｍ → m，É → é)。分母是參考稿正規化後的長度 (至少 1)。
     scoring.cer 會 round(…, 4)：這裡照同樣 round(…, 4) 後再比，差 ≤ 1e-9。
   - WER (spaced, numnorm=False)：整串 NFKC＋lower，詞＝連續的 str.isalnum() 字元 (底線不算)，中間夾單一個 ASCII ' 而兩邊都是字元時接成一個詞
     (don't、d'aujourd'hui)；’ 不接。round(…, 4) 後比，差 ≤ 1e-9。
   隨機字串的字元表避開阿拉伯字母、中文異體字和數字詞 (這些屬正規化，另外測)。
2. 每份 fixture (tools/e2e/fixtures/meeting_*.json，沒有 lang 欄的是 zh) 的性質：參考稿自己比自己是 0；各 *_num_norm 冪等；
   正規化後不是空的、L／N 字數不少於原文的一半；中日粵 cer_num 在 hyp 插入／拿掉標點空白分數不變。
3. 已知編輯：替換 k 個 (換成參考稿沒有的字／詞)、刪 k 個、插 k 個 (插參考稿沒有的字／詞) → 距離剛好 k，CER／WER＝k／參考稿正規化後長度。
   避開規則見 _cjk_protected、_word_safe。
4. 突變 (不在這個檔)：tools/scoring_mutants_p200.py 在暫存複本改 scoring.py／stage_cer.py，再跑這個檔，看每個突變被哪條測試抓到。

rapidfuzz：沒裝時 (Mac) 用 fake_lev fixture 放一個假的 rapidfuzz.distance.Levenshtein (只有 distance，自己的 DP，不呼叫 scoring.levenshtein)，
只有要 stage_cer.wer_num 的測試用；有裝 (PC／.228) 照用真的。scoring.cer／cer_num 的測試不用它，所以 Mac 走 scoring 的備用 DP。
jieba、opencc：不假，stage_cer.words(spaced=False) 要用的測試 importorskip。沒裝 opencc 時 to_tw 不轉換 (Mac)，中文／粵語的分數在 Mac 是沒轉繁體的版本。
環境變數：PI5_* 清掉。未在 Windows／Pi 驗證。
"""
import json
import random
import re
import sys
import types
import unicodedata
from pathlib import Path

import pytest

import scoring as S
import stage_cer

FIX_DIR = Path(__file__).resolve().parent.parent / "tools" / "e2e" / "fixtures"
FIXTURES = sorted(p.stem for p in FIX_DIR.glob("meeting_*.json"))
NO_SPACE = stage_cer.NO_SPACE_LANGS          # zh ja ko yue
EPS = 1e-9
WIN = 400                                    # 已知編輯、標點擾動用的參考稿片段長度 (L／N 字數)；純 Python DP 是 O(n²)


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    import os
    for k in list(os.environ):
        if k.startswith("PI5_"):
            monkeypatch.delenv(k)


# ---------------------------------------------------------------- 自己的編輯距離和切法

def _ed(a, b):
    """整張 (len(a)+1)×(len(b)+1) 的 DP 表；插、刪、換都是 1。a、b 是字串或 list。"""
    n, m = len(a), len(b)
    d = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n + 1):
        d[i][0] = i
    for j in range(m + 1):
        d[0][j] = j
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            d[i][j] = min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + (a[i - 1] != b[j - 1]))
    return d[n][m]


def _fake_distance(a, b, **_kw):
    """假 rapidfuzz 用：兩列滾動的 DP (和 _ed 寫法不同，也不呼叫 scoring.levenshtein：那邊會再 import rapidfuzz，拿到假的又叫回來)。"""
    a, b = list(a), list(b)
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i] + [0] * len(b)
        for j, y in enumerate(b, 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (0 if x == y else 1))
        prev = cur
    return prev[-1]


@pytest.fixture
def fake_lev(monkeypatch):
    """沒有 rapidfuzz 才放假的 (只在這個檔、這條測試的期間)；回傳 'real' 或 'fake'。不假 opcodes：stage_cer.align 不在這裡測。"""
    try:
        import rapidfuzz.distance  # noqa: F401
        return "real"
    except ImportError:
        pass
    root = types.ModuleType("rapidfuzz")
    dist = types.ModuleType("rapidfuzz.distance")
    lev = types.ModuleType("rapidfuzz.distance.Levenshtein")
    lev.distance = _fake_distance
    dist.Levenshtein = lev
    root.distance = dist
    for name, mod in (("rapidfuzz", root), ("rapidfuzz.distance", dist), ("rapidfuzz.distance.Levenshtein", lev)):
        monkeypatch.setitem(sys.modules, name, mod)
    return "fake"


def _my_norm(text):
    out = []
    for c in S.zh_variant_norm(text):
        if unicodedata.category(c)[0] not in "LN":
            continue
        n = c if c.isascii() else unicodedata.normalize("NFKC", c)
        if len(n) == 1 and n.isalpha() and unicodedata.name(n, "").startswith("LATIN "):
            low = n.lower()
            c = low if len(low) == 1 else c
        out.append(c)
    return "".join(out)


def _my_words(text):
    t = unicodedata.normalize("NFKC", text).lower()
    words, cur, i = [], "", 0
    while i < len(t):
        c = t[i]
        if c.isalnum():
            cur += c
        elif c == "'" and cur and i + 1 < len(t) and t[i + 1].isalnum():
            cur += c
        else:
            if cur:
                words.append(cur)
            cur = ""
        i += 1
    if cur:
        words.append(cur)
    return words


def _ratio(d, n):
    return round(d / max(1, n), 4)


# ---------------------------------------------------------------- 1. 獨立重算

ZH_CHARS = "我們今天開會討論預算時間進度客戶專案報告完成確認問題方向資料系統測試"
LAT_WORDS = ["Meeting", "budget", "OK", "Q3", "iPhone", "don't", "naïve", "ÉCOLE", "Ｍｅｅｔ", "ŒUVRE", "straße", "x_y", "it’s",
             "d'aujourd'hui", "rock'n'roll", "'quoted'", "end'", "A1B2", "ＡＢＣ", "Zoë"]
PUNCT = list("，。、！？；：,.;:!?-—()（）「」\"…/·") + [" ", "　", "\t", "  ", "\n"]
DIGITS = list("0123456789") + ["１２", "2026"]


def _rand_text(rng, kind):
    parts = []
    for _ in range(rng.randint(0, 14)):
        r = rng.random()
        if kind == "zh" or (kind == "mix" and r < 0.45):
            parts.append("".join(rng.choice(ZH_CHARS) for _ in range(rng.randint(1, 4))))
        elif kind == "en" or (kind == "mix" and r < 0.8):
            parts.append(rng.choice(LAT_WORDS) if rng.random() < 0.7 else rng.choice(DIGITS))
        else:
            parts.append(rng.choice(DIGITS))
        parts.append(rng.choice(PUNCT) if rng.random() < 0.6 else " ")
    return "".join(parts)


def _mutate(rng, text, kind):
    """從 ref 改出 hyp：隨機刪、插、換幾段，讓 ref／hyp 有共同部分 (純隨機兩串的距離幾乎都是 max 長度，抓不到 DP 細節)。"""
    s = list(text)
    for _ in range(rng.randint(0, 6)):
        op = rng.random()
        pos = rng.randint(0, len(s))
        piece = list(_rand_text(rng, kind)[:rng.randint(1, 6)]) or ["x"]
        if op < 0.33 and s:
            del s[pos:pos + rng.randint(1, 3)]
        elif op < 0.66:
            s[pos:pos] = piece
        elif s:
            s[pos:pos + len(piece)] = piece
    return "".join(s)


def _pairs(seed, n):
    rng = random.Random(seed)
    out = []
    for i in range(n):
        kind = ("zh", "en", "mix")[i % 3]
        ref = _rand_text(rng, kind)
        hyp = _mutate(rng, ref, kind) if rng.random() < 0.85 else _rand_text(rng, kind)
        out.append((ref, hyp))
    out += [("", ""), ("", "abc"), ("abc", ""), ("，。", "！"), ("ABC", "abc"), ("Ｍ", "m")]
    return out


N_CER, N_WER = 600, 600


def test_alphabet_free_of_variants_and_arabic():
    """字元表的前提：中文字不在異體字表、沒有阿拉伯字母 (否則要另外重做那兩步)。"""
    var = {chr(k) for k in S._ZH_VAR} | {chr(k) for k in S._ZH_VAR_PRE}
    assert not set(ZH_CHARS) & var
    assert not any("ARABIC" in unicodedata.name(c, "") for c in ZH_CHARS + "".join(LAT_WORDS + PUNCT + DIGITS))


def test_cer_matches_independent_dp():
    bad = []
    for ref, hyp in _pairs(20261217, N_CER):
        r, h = _my_norm(ref), _my_norm(hyp)
        want = _ratio(_ed(r, h), len(r))
        got = S.cer(ref, hyp)
        if abs(got - want) > EPS:
            bad.append((ref, hyp, got, want))
    assert not bad, bad[:3]


def test_levenshtein_matches_independent_dp():
    """scoring.levenshtein 本身 (Mac：備用 DP；PC：rapidfuzz)，含 a 比 b 短 (備用 DP 會對調) 的情況。"""
    rng = random.Random(7)
    for _ in range(N_CER):
        a = "".join(rng.choice("abcde我們") for _ in range(rng.randint(0, 12)))
        b = "".join(rng.choice("abcde我們") for _ in range(rng.randint(0, 12)))
        assert S.levenshtein(a, b) == _ed(a, b) == S.levenshtein(b, a), (a, b)


def test_my_norm_handles_case_punct_space():
    """手算的例子：重算用的 _my_norm 本身沒寫錯。"""
    assert _my_norm("Ｍeeting，OK！ 2026　年") == "meetingok2026年"
    assert _my_norm("ÉCOLE—Zoë") == "écolezoë"
    assert S.cer("ABC", "abc") == 0.0
    assert S.cer("我們，開會。", "我們開會") == 0.0
    assert S.cer("abcd", "abxd") == 0.25
    assert S.cer("ab", "abcd") == 1.0          # 分母是參考稿長度：多插 2 個
    assert S.cer("", "abc") == 3.0             # 參考稿空的時候分母當 1


def test_my_words_examples():
    assert _my_words("Don't stop—it’s OK_now, d'aujourd'hui 'q' end'") == \
        ["don't", "stop", "it", "s", "ok", "now", "d'aujourd'hui", "q", "end"]


def test_wer_matches_independent_dp(fake_lev):
    bad = []
    for ref, hyp in _pairs(1217, N_WER):
        r, h = _my_words(ref), _my_words(hyp)
        assert stage_cer.words(ref, spaced=True, numnorm=False) == r, ref
        want = _ratio(_ed(r, h), len(r))
        got = stage_cer.wer_num(ref, hyp, spaced=True, numnorm=False)
        if abs(got - want) > EPS:
            bad.append((ref, hyp, got, want))
    assert not bad, bad[:3]


def test_wer_hand_examples(fake_lev):
    assert stage_cer.wer_num("the cat sat", "the cat sat", spaced=True) == 0.0
    assert stage_cer.wer_num("the cat sat", "the bat sat", spaced=True, numnorm=False) == round(1 / 3, 4)
    assert stage_cer.wer_num("a b", "a b c d", spaced=True, numnorm=False) == 1.0
    assert stage_cer.wer_num("The CAT.", "the cat", spaced=True, numnorm=False) == 0.0


def test_wer_nospace_matches_independent_dp():
    """不用空白分字的 wer_num (jieba＋opencc)：Mac 沒有，跳過。詞序列用 stage_cer.words，只重算距離和比例。"""
    pytest.importorskip("jieba")
    pytest.importorskip("opencc")
    pytest.importorskip("rapidfuzz")
    for ref, hyp in _pairs(99, 200):
        r, h = stage_cer.words(ref, numnorm=False), stage_cer.words(hyp, numnorm=False)
        assert abs(stage_cer.wer_num(ref, hyp, numnorm=False) - _ratio(_ed(r, h), len(r))) <= EPS


# ---------------------------------------------------------------- 2. fixture 性質

def _load(name):
    d = json.loads((FIX_DIR / f"{name}.json").read_text(encoding="utf-8"))
    lang = d.get("lang") or "zh"
    lines = list(dict.fromkeys(t for _, t in d["lines"]))        # 長會議的台詞大量重複：去重
    return lang, lines


def _ref(lang, lines):
    return (" " if lang not in NO_SPACE else "").join(lines)


def _norms(lang):
    """這個語系要測冪等的函式 (名稱, 函式)。"""
    own = {"en": [S.en_num_norm], "fr": [S.fr_wer_norm, S.fr_num_norm], "es": [S.es_wer_norm, S.es_num_norm],
           "ar": [S.ar_num_norm, S.ar_wer_norm, S.ar_text_norm], "ms": [S.ms_num_norm], "ko": [S.ko_num_norm],
           "ja": [S.ja_num_norm], "yue": [S.yue_num_norm], "zh": []}[lang]
    fs = own + [S.lang_num_norm(lang), lambda t, _l=lang: S.strip_ref_paren_latin(t, _l)]
    if lang in NO_SPACE:
        fs.append(S.num_norm)
    return fs


def _ln(t):
    return sum(1 for c in t if unicodedata.category(c)[0] in "LN")


@pytest.mark.parametrize("name", FIXTURES)
def test_fixture_self_score_zero(name, fake_lev):
    """參考稿自己比自己：每一行，和整份 (L／N 字數 ≤ 1500 才整份算，太長的純 Python DP 太慢；每一行都算了)。"""
    lang, lines = _load(name)
    spaced = lang not in NO_SPACE
    units = list(lines)
    ref = _ref(lang, lines)
    if _ln(ref) <= 1500:
        units.append(ref)
    for t in units:
        assert S.cer_num(t, t, lang) == 0.0, t
        assert S.cer_num(t, t) == 0.0, t
        assert S.cer(t, t, lang) == 0.0, t
        if spaced:
            assert stage_cer.wer_num(t, t, spaced=True, lang=lang) == 0.0, t
            assert stage_cer.wer_num(t, t, spaced=True) == 0.0, t


@pytest.mark.parametrize("name", [n for n in FIXTURES if _load(n)[0] in NO_SPACE])
def test_fixture_self_wer_nospace(name):
    pytest.importorskip("jieba")
    pytest.importorskip("opencc")
    pytest.importorskip("rapidfuzz")
    lang, lines = _load(name)
    for t in lines:
        assert stage_cer.wer_num(t, t, lang=lang) == 0.0, t


@pytest.mark.parametrize("name", FIXTURES)
def test_fixture_norms_idempotent_nonempty(name):
    """每一行：f(f(x)) == f(x)；f(x) 的 L／N 字數 > 0 且 ≥ 原文的一半 (抓整段被吃掉；數字詞變阿拉伯數字最多縮一半左右)。"""
    lang, lines = _load(name)
    bad = []
    for f in _norms(lang):
        for t in lines:
            a = f(t)
            if f(a) != a:
                bad.append(("idem", getattr(f, "__name__", "?"), t, a, f(a)))
            if _ln(t) and (_ln(a) == 0 or _ln(a) * 2 < _ln(t)):
                bad.append(("len", getattr(f, "__name__", "?"), t, a))
    assert not bad, bad[:3]


@pytest.mark.parametrize("name", [n for n in FIXTURES if _load(n)[0] not in NO_SPACE])
def test_fixture_words_idempotent(name):
    """空白分字語系：words(spaced, lang) 的詞再接起來算一次，詞序列不變 (正規化不靠標點、冪等)。"""
    lang, lines = _load(name)
    for t in lines:
        w = stage_cer.words(t, spaced=True, lang=lang)
        assert w, t
        assert stage_cer.words(" ".join(w), spaced=True, lang=lang) == w, t


# ---- 中日粵：hyp 插入、拿掉標點空白，cer_num 不變

NUM_CHARS = set("0123456789０１２３４５６７８９〇零一二兩两三四五六七八九十廿卅百千萬万億亿兆")
_KANA_NUM = re.compile(r"ひと|ふた|みっ|よっ|いつつ|むっ|なな|やっ|ここの|パーセント|%|％")
PERTURB = list("，。、！？；：,.!?「」") + [" ", "　"]
NEAR = 6


def _cjk_protected(t):
    """數字附近 (數字字元、國字數字、日文假名數字、百分比 ±NEAR 個字) 的位置：數字後面接量詞、序數這些規則看左右鄰字，
    在這裡插標點或改字會改到數字正規化 (例：「三 個」不接量詞就不換)，所以避開。回傳「不能動」的位置集合 (插入點 i＝t[i] 前面)。"""
    bad = set()
    hot = [i for i, c in enumerate(t) if c in NUM_CHARS]
    for m in _KANA_NUM.finditer(t):
        hot.extend(range(m.start(), m.end()))
    for i in hot:
        bad.update(range(max(0, i - NEAR), min(len(t) + 1, i + NEAR + 2)))
    return bad


def _window_lines(lines, lang, rng):
    """從隨機一行開始連續接到 L／N 字數 ≥ WIN，回傳那幾行。"""
    start = rng.randrange(len(lines))
    out = []
    for t in lines[start:] + lines[:start]:
        out.append(t)
        if _ln(_ref(lang, out)) >= WIN:
            break
    return out


def _window(lines, lang, rng):
    return _ref(lang, _window_lines(lines, lang, rng))


def _perturb_punct(rng, t, n):
    s = list(t)
    for _ in range(n):
        bad = _cjk_protected("".join(s))
        if rng.random() < 0.5:
            cand = [i for i in range(len(s) + 1) if i not in bad]
            if cand:
                i = rng.choice(cand)
                s[i:i] = [rng.choice(PERTURB)]
        else:
            cand = [i for i, c in enumerate(s) if unicodedata.category(c)[0] in "PZ" and i not in bad and i + 1 not in bad]
            if cand:
                del s[rng.choice(cand)]
    return "".join(s)


@pytest.mark.parametrize("name", [n for n in FIXTURES if _load(n)[0] in ("zh", "ja", "yue")])
def test_cjk_cer_num_punct_space_invariant(name):
    lang, lines = _load(name)
    rng = random.Random(f"punct-{name}")
    ref = _window(lines, lang, rng)
    for base_k in (0, 3):
        hyp, _ = _edit_cjk(rng, ref, lang, "sub", base_k)
        want = S.cer_num(ref, hyp, lang)
        for _ in range(3):
            hyp2 = _perturb_punct(rng, hyp, rng.randint(3, 15))
            assert hyp2 != hyp or not hyp
            assert S.cer_num(ref, hyp2, lang) == want, (hyp, hyp2)
            if lang == "zh":
                assert S.cer_num(ref, hyp2) == S.cer_num(ref, hyp)


# ---------------------------------------------------------------- 3. 已知編輯

CJK_POOL = {"zh": "鑫曦璇瀚蕾霖琪翎", "yue": "鑫曦璇瀚蕾霖琪翎", "ja": "鑫曦璇瀚蕾霖琪翎", "ko": "흫뷁똠햏뙇꿹"}
WORD_POOL = {"ar": ["ظغضث", "ثظغذ", "ضذظغ", "غثضظ", "ذضثغ", "ظضغث"]}
WORD_POOL_LATIN = ["zorbqx", "vlimtak", "quexzor", "brimfaw", "trunzik", "plovemx"]


def _ko_line_ok(line):
    return S.ko_num_norm(line) == line


def _edit_cjk(rng, ref, lang, op, k, wlines=None):
    """回傳 (hyp, 實際做了幾個)。只動 L 類、不在 _cjk_protected 的位置；韓文另外只動 ko_num_norm 不改的行
    (韓文的數字字 이／일／삼… 也是一般字，靠鄰字判斷，用「整行正規化前後相同」來避)。換、插的字取 CJK_POOL 裡參考稿沒有的字。"""
    pool = [c for c in CJK_POOL[lang] if c not in ref]
    s = list(ref)
    ko_ok = None
    if lang == "ko":
        assert _ref(lang, wlines) == ref
        ko_ok, pos = set(), 0
        for line in wlines:
            if _ko_line_ok(line):
                ko_ok.update(range(pos, pos + len(line)))
            pos += len(line)
    done, used = 0, set()
    for _ in range(k):
        bad = _cjk_protected("".join(s))
        cand = [i for i, c in enumerate(s) if unicodedata.category(c)[0] == "L" and i not in bad and i not in used
                and (ko_ok is None or i in ko_ok) and c not in pool]
        if not cand:
            break
        i = rng.choice(cand)
        if op == "sub":
            s[i] = rng.choice(pool)
            used.add(i)
        elif op == "del":
            del s[i]
            used = {j - 1 if j > i else j for j in used}
            if ko_ok is not None:
                ko_ok = {j - 1 if j > i else j for j in ko_ok if j != i}
        else:
            s[i:i] = [rng.choice(pool)]
            used = {j + 1 if j >= i else j for j in used} | {i}
            if ko_ok is not None:
                ko_ok = {j + 1 if j >= i else j for j in ko_ok} | {i}
        done += 1
    return "".join(s), done


def _cjk_ref_len(ref, lang):
    f = S.lang_num_norm(lang) if lang in S.CER_NUM_LANGS else (lambda x: x)
    return len(S.num_norm(f(S.strip_ref_paren_latin(ref, lang))))


@pytest.mark.parametrize("op", ["sub", "del", "ins"])
@pytest.mark.parametrize("name", [n for n in FIXTURES if _load(n)[0] in NO_SPACE])
def test_known_edits_cjk(name, op):
    """k 個編輯 → cer_num＝k／參考稿正規化後長度 (分母用 scoring 自己的正規化算：數字詞會縮短，避不開)。
    換成參考稿沒有的字：每個新字都至少要一次編輯，所以距離剛好 k；刪、插：長度差就是 k。"""
    lang, lines = _load(name)
    rng = random.Random(f"edit-{name}-{op}")
    wl = _window_lines(lines, lang, rng)
    ref = _ref(lang, wl)
    n = _cjk_ref_len(ref, lang)
    for k in (1, 4, 11):
        hyp, done = _edit_cjk(rng, ref, lang, op, k, wl)
        assert done == k, (name, op, k, done)
        assert S.cer_num(ref, hyp, lang) == _ratio(k, n), (op, k)
        if lang == "zh":
            assert S.cer_num(ref, hyp) == _ratio(k, n)


def _word_safe(toks, i, lang):
    """第 i 個詞可以動：這個詞切出剛好一個詞、沒有數字；它和前後各 2 個詞單獨正規化後都沒有數字
    (數字詞、冠詞 un／une、序數、月份日期、百分比會被換成數字，跨詞的 twenty two／trente et un／خمسة وعشرون 也一起避開)。"""
    f = S.lang_num_norm(lang)
    if len(_my_words(toks[i])) != 1 or any(c.isdigit() for c in toks[i]):
        return False
    for j in range(max(0, i - 2), min(len(toks), i + 3)):
        if any(c.isdigit() for c in f(toks[j])):
            return False
    return True


def _edit_words(rng, ref, lang, op, k):
    pool = [w for w in WORD_POOL.get(lang, WORD_POOL_LATIN) if w not in ref]
    toks = ref.split()
    done, used = 0, set()
    for _ in range(k):
        cand = [i for i in range(len(toks)) if i not in used and _word_safe(toks, i, lang)]
        if not cand:
            break
        i = rng.choice(cand)
        if op == "sub":
            toks[i] = rng.choice(pool)
            used.add(i)
        elif op == "del":
            del toks[i]
            used = {j - 1 if j > i else j for j in used}
        else:
            toks.insert(i, rng.choice(pool))
            used = {j + 1 if j >= i else j for j in used} | {i}
        done += 1
    return " ".join(toks), done


@pytest.mark.parametrize("op", ["sub", "del", "ins"])
@pytest.mark.parametrize("name", [n for n in FIXTURES if _load(n)[0] not in NO_SPACE])
def test_known_edits_words(name, op, fake_lev):
    """k 個詞的編輯 → wer_num(spaced, lang)＝k／參考稿的詞數 (詞數用 stage_cer.words 算)。Mac 用假 Levenshtein。"""
    lang, lines = _load(name)
    rng = random.Random(f"wedit-{name}-{op}")
    ref = _window(lines, lang, rng)
    n = len(stage_cer.words(ref, spaced=True, lang=lang))
    for k in (1, 4, 11):
        hyp, done = _edit_words(rng, ref, lang, op, k)
        assert done == k
        assert stage_cer.wer_num(ref, hyp, spaced=True, lang=lang) == _ratio(k, n), (op, k, hyp)
        # 正規化層 (不經 wer_num，Mac 也是真的)：詞序列的距離用自己的 DP
        a = stage_cer.words(ref, spaced=True, lang=lang)
        b = stage_cer.words(hyp, spaced=True, lang=lang)
        assert _ed(a, b) == k


# ---------------------------------------------------------------- docstring 說的等價寫法 (各語系挑幾個，突變靠它抓)

EQUIV = [
    ("en", "two hundred people", "200 people"), ("en", "twenty-two items", "22 items"), ("en", "the fifteenth", "the 15th"),
    ("en", "92 percent", "92%"), ("en", "800 thousand dollars", "800,000"), ("en", "eleven billion", "11 billion"),
    ("fr", "un projet", "1 projet"), ("fr", "la vingt-deuxième", "la 22"), ("fr", "septante-cinq", "75"), ("fr", "six %", "6 pourcent"),
    ("es", "800 000 euros", "800000 euros"), ("es", "veintidós", "22"),
    ("ar", "خمسة وعشرون", "25"), ("ar", "الخامس عشر", "15"), ("ar", "الثاني من سبتمبر", "2 سبتمبر"), ("ar", "مدرسة", "مدرسه"),
    ("ar", "٦٪", "6%"), ("ms", "dua puluh", "20"),
    ("ko", "삼십이 명", "32명"), ("ko", "서른두 명", "32명"), ("ko", "육 퍼센트", "6%"),
    ("ja", "ふたりで行く", "2人で行く"), ("ja", "六パーセント", "6%"), ("ja", "ふたつ目", "2つ目"),
    ("yue", "廿五個", "25個"), ("yue", "兩個議題", "2個議題"), ("yue", "千五蚊", "1500蚊"),
    ("zh", "十月十一日", "10月11日"), ("zh", "百分之十", "10%"), ("zh", "一千五百台", "1500台"), ("zh", "12萬", "120000"),
]

# P200b (mac dr 抽查時存活的突變)：加在 EQUIV 最後面，舊 case 的 id 不變。
# ar 的 alef 變體 (أ إ آ ٱ → ا) 和 ى → ي：純書寫差異，cer_num (_AR_NORM) 和 wer_num (ar_text_norm) 都要是 0。
AR_ORTHO = [
    ("ar", "أحمد إلى آخر المدرسة", "احمد الى اخر المدرسة"), ("ar", "أنا أكتب التقرير", "انا اكتب التقرير"),
    ("ar", "إن الأمر مهم", "ان الامر مهم"), ("ar", "آمال كبيرة", "امال كبيرة"), ("ar", "ٱلكتاب", "الكتاب"),
    ("ar", "على مستوى عال", "علي مستوي عال"), ("ar", "مصطفى", "مصطفي"),
]
# es 帶 mil 的數字：wer_num 要是 0 (es_wer_norm → num_words 的 mil＝1000)。cer_num 不做 es 數字統一 (docstring：只有 ko／ja／yue)，不測。
ES_MIL = [
    ("es", "dos mil personas", "2000 personas"), ("es", "mil quinientos", "1500"), ("es", "en dos mil veintiséis", "en 2026"),
    ("es", "doce mil quinientos euros", "12500 euros"), ("es", "mil euros", "1000 euros"),
]
EQUIV += AR_ORTHO + ES_MIL


@pytest.mark.parametrize("lang,a,b", EQUIV, ids=[f"{x[0]}{i}" for i, x in enumerate(EQUIV)])
def test_equivalent_writings_normalize_same(lang, a, b):
    """正規化層 (Mac 真的)：兩種寫法正規化後切出的詞／字相同。"""
    if lang in NO_SPACE:
        f = S.lang_num_norm(lang) if lang in S.CER_NUM_LANGS else (lambda t: t)     # 和 cer_num 一樣：zh 不做 lang_num_norm
        assert S.num_norm(f(a)) == S.num_norm(f(b))
        assert S.cer_num(a, b, lang) == 0.0
        if lang in S.CER_NUM_LANGS:      # 函式本身的契約 (docstring 的例子)：不靠後面 cn2an 補 (cn2an 也認 廿，只看 cer_num 抓不到 yue 的 廿 規則壞掉)
            assert S.norm(f(a)) == S.norm(f(b))      # norm 只拿掉空白標點、不轉數字 (ko：「32 명」／「32명」)
    else:
        assert stage_cer.words(a, spaced=True, lang=lang) == stage_cer.words(b, spaced=True, lang=lang)


@pytest.mark.parametrize("lang,a,b", [x for x in EQUIV if x[0] not in NO_SPACE],
                         ids=[f"w{i}" for i, x in enumerate(EQUIV) if x[0] not in NO_SPACE])
def test_equivalent_writings_wer_zero(lang, a, b, fake_lev):
    assert stage_cer.wer_num(a, b, spaced=True, lang=lang) == 0.0
    assert stage_cer.wer_num(a, b, spaced=True, numnorm=False) > 0 or a.lower() == b.lower()


@pytest.mark.parametrize("lang,a,b", AR_ORTHO, ids=[f"aro{i}" for i in range(len(AR_ORTHO))])
def test_ar_alef_variants_cer_num_zero(lang, a, b):
    """P200b：阿拉伯文 alef 變體／ى 在 CER (norm 的 _AR_NORM) 也算同一個字；wer 那邊走 ar_text_norm，另一條路。"""
    pytest.importorskip("cn2an")
    assert S.cer_num(a, b, lang) == 0.0 and S.cer_num(b, a, lang) == 0.0
    assert S.norm(a) == S.norm(b)
    assert a != b


def test_es_mil_values():
    """P200b：mil 的倍數寫死檢查 (dos mil＝2000、不是 200)；和 EQUIV 的 ES_MIL 互相佐證。"""
    for text, want in [("dos mil", "2000"), ("mil", "1000"), ("mil quinientos", "1500"), ("dos mil veintiséis", "2026"),
                       ("doce mil quinientos", "12500"), ("cien mil", "100000")]:
        assert stage_cer.words(text, spaced=True, lang="es") == [want], text


def test_cer_num_lang_matters():
    """給不給 lang 有差 (cer_num 不能忽略 lang)：韓文數字 cn2an 不認。"""
    assert S.cer_num("삼십이 명", "32명", "ko") == 0.0
    assert S.cer_num("삼십이 명", "32명") > 0


def test_ko_ref_paren_latin_stripped():
    assert S.strip_ref_paren_latin("블루투스(Bluetooth) 연결", "ko") == "블루투스 연결"
    assert S.cer_num("블루투스(Bluetooth) 연결", "블루투스 연결", "ko") == 0.0
    assert S.cer("블루투스(Bluetooth) 연결", "블루투스 연결", "ko") == 0.0
    assert S.strip_ref_paren_latin("블루투스(Bluetooth)", "yue") == "블루투스(Bluetooth)"      # 只對 ko
    assert S.strip_ref_paren_latin("회의(회의)", "ko") == "회의(회의)"                           # 括號裡不是拉丁字不動


@pytest.mark.parametrize("name", [n for n in FIXTURES if _load(n)[0] in S.CER_NUM_LANGS])
def test_fixture_hyp_already_normalized_scores_zero(name):
    """hyp＝lang_num_norm(ref) (ASR 已經寫成阿拉伯數字)：cer_num(lang) 是 0 (f 冪等的直接結果)。"""
    lang, lines = _load(name)
    f = S.lang_num_norm(lang)
    for t in lines:
        assert S.cer_num(t, f(t), lang) == 0.0, t


# ---------------------------------------------------------------- P200 找到的評分 bug (只回報、不修；修好後 strict xfail 會變 XPASS 提醒拿掉)

@pytest.mark.xfail(strict=True, reason="P200：en_num_norm 先把「數字 %」換成 percent，才把數字詞、序數換成數字，"
                                       "所以「ten %」只變「10 %」(% 不算詞)，和參考稿「ten percent」差一個詞；也不冪等")
@pytest.mark.parametrize("hyp", ["ten %", "2nd%"], ids=["ten", "2nd"])
def test_bug_en_percent_after_number_word(hyp):
    a = S.en_num_norm(hyp)
    assert S.en_num_norm(a) == a


@pytest.mark.xfail(strict=True, reason="P200：fr_num_norm (code_dispatcher/num_words.py) 數字後面接 cent(s) 換成「15 100」"
                                       "(值錯，quinze cents＝1500)，做第二次又被千分位規則接成 15100；和參考稿 quinze cents 對不上")
def test_bug_fr_digit_then_cent():
    assert S.fr_wer_norm("15 cents euros") == S.fr_wer_norm("quinze cents euros")


@pytest.mark.xfail(strict=True, reason="P200：fr_num_norm 數字詞後面接三位數字 (trois 200) 第一次變「3 200」，第二次被千分位規則接成 3200：不冪等")
def test_bug_fr_word_then_three_digits_idempotent():
    a = S.fr_wer_norm("trois 200")
    assert S.fr_wer_norm(a) == a
