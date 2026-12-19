# -*- coding: utf-8 -*-
"""P209：各語系辨識稿修正 yue_colloquial.fix_for_language 的性質測試 (隨機＋repo fixture 的參考稿)。

產品程式只讀：code_dispatcher/yue_colloquial.py、ja_text.py、ko_text.py、ms_spelling.py。
隨機一律用 random.Random(固定 seed)。合成資料＋repo fixture；未用真實辨識輸出驗證；未在 Windows／Pi 驗證 (純字串函式)。
這條路徑沒有用到 OpenCC (yue_colloquial 只在說明裡提到 s2twp)，所以沒有 importorskip。

性質與出處 (D# ＝ docstring)：
- D1 yue_colloquial 模組說明：語系 yue 一律換；ja、ko、en 等其他語系原樣回傳 (12-20 起 zh／auto 會經 zh_text 修「待辦事項市／X方面，決議試」的「是」，Mac P224 R5)；auto 看粵語專用字夠不夠多。
  「只換『系』一個字，其他字一律不動；做兩次結果相同」。例外詞 KEEP_WORDS 的「系」照留；KEEP_UNLESS_BEFORE 的詞
  前一個字是表裡的字時不算例外。P172c：剩反、傾反、總結反 (後面不是 思省饋應映對覆而)、講反聲 換回「返」；
  「擺反」和單獨的「講反」(講反咗) 不收。
- D2 auto_reason／yue_char_count：專用字連續相同只算 1 個；漢字 ≤ 60 算短段：≥ 2 個，或標 <|yue|> 時 ≥ 1 個；
  長段：≥ 3 個而且佔漢字 ≥ 1%。(門檻在這裡照說明寫死，不讀模組常數，改門檻會被抓到。)
- D3 fix_for_language：ms → ms_spelling；ko，或 auto／"" 而且有諺文 → ko_text；ja，或 auto／"" 而且看得出是日文
  (summary_utils.is_japanese_sentence) → ja_text；其他走 yue (yue_reason)；其他語系原樣回傳。
- D4 ja_text：只拿「兩邊都是日文字」或「數字和日文字之間」的空白；數字和數字、英文字旁邊的空白不動；
  句末形 (ます／です／ました／でした／ません／ください／ましょう) 後的空白換成「。」；改過再改一次不變。
- D5 ko_text：只補「諺文＋. ? ! ,」後面緊接諺文或數字的地方；「3.5」不動；補過再補不變。
- D6 ms_spelling：只在語系明確是 ms 時用，auto 不換；詞頭照原文大小寫 (Kamis → Khamis)；換過再換不變。
- D7 (P209 題目)：參考稿 (tools/e2e/fixtures 的 lines) 本來就是正確寫法，套用後應該不變。
"""
import json
import os
import random
import re
import sys
import types
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT / "code_dispatcher"))
sys.modules.setdefault("config", types.SimpleNamespace(WHISPER_MODEL_SIZE="small", WHISPER_DEVICE="cpu", WHISPER_COMPUTE_TYPE="int8",
                                                       DEFAULT_TTS_VOICE="zh-TW-HsiaoChenNeural", DATA_DIR="/tmp"))
import yue_colloquial as yc  # noqa: E402
from summary_utils import is_japanese_sentence  # noqa: E402

FIXTURES = _ROOT / "tools" / "e2e" / "fixtures"
N = 300   # 每個性質的隨機例數


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for k in list(os.environ):
        if k.startswith("PI5_"):
            monkeypatch.delenv(k, raising=False)


# ---------------------------------------------------------------- 產生器
HAN = "我們今天開會議題報告預算時間問題處理公司部門客戶產品計劃討論決定好的不是可以月份第一點同事老師上個禮拜"
YUE = yc.YUE_ONLY_CHARS
KANA = "あいうえおかきくけこさしすせそたちつてとなにのはまもやよらりるをんアイウエオカキクケコミーティング"
JA_WORDS = ("今日は", "議題が", "あります", "始めます", "研修", "です", "最初の", "ミーティング", "について", "ください")
HANGUL_WORDS = ("네", "그럼", "오늘", "회의를", "시작하겠습니다", "예산은", "다음", "주간")
LATIN_WORDS = ("Lotus", "Tech", "iPhone", "budget", "meeting", "OK", "Kevin", "mari", "kita", "mesyuarat")
MS_ID = ("kamis", "Kamis", "diskon", "percobaan", "tanda tangan", "tanggung jawab", "bertanggung jawab")
PUNCT = "，。？！、,.?!"
SPACES = (" ", "  ", "　", "\t")
FAN_TRIGGERS = ("剩反", "傾反", "總結反", "講反聲")
FAN_KEEP = ("擺反咗", "講反咗", "總結反思", "總結反省", "總結反饋", "總結反應", "總結反映", "總結反對", "總結反覆", "總結反而", "反對", "反而")


def _yue_sentence(rng, n=None):
    """粵語風格的句子：漢字、專用字、系、反、例外詞、標點。"""
    parts = []
    for _ in range(n or rng.randint(1, 12)):
        r = rng.random()
        if r < 0.35:
            parts.append("".join(rng.choice(HAN) for _ in range(rng.randint(1, 4))))
        elif r < 0.55:
            parts.append(rng.choice(YUE))
        elif r < 0.7:
            parts.append("系")
        elif r < 0.8:
            parts.append(rng.choice(yc.KEEP_WORDS + tuple(yc.KEEP_UNLESS_BEFORE)))
        elif r < 0.88:
            parts.append(rng.choice(FAN_TRIGGERS + FAN_KEEP))
        else:
            parts.append(rng.choice(PUNCT))
    return "".join(parts)


def _mixed(rng):
    """各種文字混在一起：用來測冪等和「別的語系不動」。"""
    pools = [
        lambda: _yue_sentence(rng, rng.randint(1, 4)),
        lambda: rng.choice(JA_WORDS),
        lambda: "".join(rng.choice(KANA) for _ in range(rng.randint(1, 3))),
        lambda: rng.choice(HANGUL_WORDS),
        lambda: rng.choice(LATIN_WORDS),
        lambda: rng.choice(MS_ID),
        lambda: str(rng.randint(0, 99)),
        lambda: rng.choice("０１２３"),
        lambda: rng.choice(PUNCT),
        lambda: rng.choice(SPACES),
        lambda: "3.5",
    ]
    return "".join(rng.choice(pools)() for _ in range(rng.randint(0, 14)))


def _cases(seed, gen, n=N):
    rng = random.Random(seed)
    return [gen(rng) for _ in range(n)]


ALL_LANGS = ("yue", "zh", "ja", "ko", "en", "fr", "es", "ms", "ar", "id", "auto", "")
OTHER_LANGS = ("zh", "en", "fr", "es", "ar", "id", "de", "YUE", "yue-HK", "zh-HK", None)   # D1／D3：原樣回傳


# ---------------------------------------------------------------- 獨立寫的對照規則 (照 docstring)
_HAN = re.compile(r"[㐀-鿿豈-﫿]")


def oracle_auto(text, sv=""):
    """D2：照說明寫死的門檻。"""
    if not text:
        return ""
    n, prev = 0, ""
    for c in text:
        if c in "嘅咗喺佢哋嘢冇啲嚟嗰咩睇畀啱搵攞諗㗎囉喎嘞噉咁" and c != prev:
            n += 1
        prev = c
    hanzi = len(_HAN.findall(text))
    if hanzi <= 60:
        if n >= 2:
            return "auto 密度"
        if sv == "<|yue|>" and n >= 1:
            return "auto 標記"
        return ""
    return "auto 密度" if n >= 3 and n / hanzi >= 0.01 else ""


_KEEP = ("系統", "系列", "系所", "派系", "太陽系", "銀河系", "科系", "系館", "系友", "電機系", "資工系", "新潮流系",
         "旁系", "嫡系", "根系", "系譜", "系出名門", "直系親屬", "直系血親")
_KEEP_BEFORE = {"體系": "具整身團主實總媒集肢液固氣軟硬", "語系": "粵英國華日韓外母法德俄泰越"}


def oracle_yue_fix(text):
    """D1：先換「反」(P172c 四條)，再看每個「系」是不是在例外詞裡。"""
    t = text
    t = t.replace("剩反", "剩返").replace("傾反", "傾返").replace("講反聲", "講返聲")
    t = re.sub("總結反(?![思省饋應映對覆而])", "總結返", t)
    out = list(t)
    for i, c in enumerate(t):
        if c != "系":
            continue
        kept = False
        for w in _KEEP:
            for j, wc in enumerate(w):
                if wc == "系" and t[i - j:i - j + len(w)] == w and i - j >= 0:
                    kept = True
        for w, before in _KEEP_BEFORE.items():
            j = w.index("系")
            s = i - j
            if s >= 0 and t[s:s + len(w)] == w and (s == 0 or t[s - 1] not in before):
                kept = True
        if not kept:
            out[i] = "係"
    return "".join(out)


def _no_space(s):
    return re.sub(r"[ \t　]", "", s)


# ================================================================ P1 冪等 (D1、D4、D5、D6)
@pytest.mark.parametrize("lang", ALL_LANGS, ids=lambda x: x or "empty")
def test_p1_idempotent(lang):
    for t in _cases(f"p209-idem-{lang}", _mixed) + _cases(f"p209-idem-yue-{lang}", _yue_sentence):
        for sv in ("", "<|yue|>"):
            once = yc.fix_for_language(t, lang, sv)
            assert yc.fix_for_language(once, lang, sv) == once, (lang, t, once)


# ================================================================ P2 不是該模組的語系時不動 (D1、D3、D6)
@pytest.mark.parametrize("lang", OTHER_LANGS, ids=lambda x: str(x))
def test_p2_other_languages_untouched(lang):
    for t in _cases(f"p209-other-{lang}", _mixed) + _cases(f"p209-other-yue-{lang}", _yue_sentence):
        for sv in ("", "<|yue|>"):
            assert yc.fix_for_language(t, lang, sv) == t, (lang, t)


def test_p2_each_module_only_touches_its_own_chars():
    """yue 只換 系→係、反→返 (長度不變)；ja 只拿空白或空白換「。」；ko 只補空白；ms 只動拉丁字母和詞中的空白。"""
    for t in _cases("p209-own", _mixed, 600):
        y = yc.fix_for_language(t, "yue")
        assert len(y) == len(t)
        assert all(a == b or (a, b) in (("系", "係"), ("反", "返")) for a, b in zip(t, y)), (t, y)

        j = yc.fix_for_language(t, "ja")
        assert _no_space(j).replace("。", "") == _no_space(t).replace("。", ""), (t, j)
        assert j.count("。") >= t.count("。") and len(j) <= len(t), (t, j)     # 「。」只會頂替空白

        k = yc.fix_for_language(t, "ko")
        assert k.replace(" ", "") == t.replace(" ", "") and len(k) >= len(t), (t, k)

        m = yc.fix_for_language(t, "ms")
        assert re.sub(r"[A-Za-z ]", "", m) == re.sub(r"[A-Za-z ]", "", t), (t, m)


def test_p2_ms_rules_only_for_explicit_ms():
    """D6：auto／""／id／en 都不換印尼拼法。"""
    for w in MS_ID:
        t = f"Mesyuarat pada hari {w} ini."
        assert yc.fix_for_language(t, "ms") != t
        for lang in ("auto", "", "id", "en", "yue", "ja", "ko"):
            assert yc.fix_for_language(t, lang) == t, (lang, t)


def test_p2_ko_rule_does_not_touch_japanese_or_chinese():
    """D5：只在諺文＋標點後面補；日文、中文、英文的「,」「.」即使語系給 ko 也不動。"""
    for t in ("はい,そうです.次", "好,我們.開始", "Hello,world.Next", "3.5", "１,２",
              "はい,3つ目", "はい.네", "好,3個", "議題.네", "OK,3", "ok.네"):          # 前面不是諺文：後面接諺文或數字也不補
        assert yc.fix_for_language(t, "ko") == t
    assert yc.fix_for_language("네,그럼.오늘", "ko") == "네, 그럼. 오늘"


def test_p2_ja_rule_not_for_chinese_in_auto():
    """D3／D4：auto 時中文 (沒有假名) 的空白不拿掉；明確 ja 才拿。"""
    rng = random.Random("p209-ja-zh")
    for _ in range(N):
        t = rng.choice(SPACES).join("".join(rng.choice(HAN) for _ in range(rng.randint(1, 4))) for _ in range(rng.randint(2, 5)))
        assert yc.fix_for_language(t, "auto") == t
        assert yc.fix_for_language(t, "") == t
        assert yc.fix_for_language(t, "zh") == t
        assert yc.fix_for_language(t, "yue") == t
        assert yc.fix_for_language(t, "ja") == _no_space(t)


# ================================================================ P3 例外詞保留、要換的有換 (D1)
@pytest.mark.parametrize("word", yc.KEEP_WORDS)
def test_p3_keep_words_kept_in_any_context(word):
    rng = random.Random(f"p209-keep-{word}")
    for _ in range(60):
        pre, post = _yue_sentence(rng, rng.randint(0, 3)), _yue_sentence(rng, rng.randint(0, 3))
        t = pre + word + post
        out = yc.fix_for_language(t, "yue")
        assert out[len(pre):len(pre) + len(word)] == word, (t, out)


def test_p3_keep_words_table_matches_docstring():
    assert tuple(yc.KEEP_WORDS) == _KEEP
    assert dict(yc.KEEP_UNLESS_BEFORE) == _KEEP_BEFORE


@pytest.mark.parametrize("word", sorted(_KEEP_BEFORE))
def test_p3_keep_unless_before(word):
    before = _KEEP_BEFORE[word]
    others = [c for c in HAN + "管理個印歐揀" if c not in before]
    for c in others:
        assert yc.fix_for_language(f"佢哋{c}{word}", "yue").endswith(word), c
    for c in before:
        got = yc.fix_for_language(f"{c}{word}好", "yue")
        assert got == f"{c}{word.replace('系', '係')}好", (c, got)
    assert yc.fix_for_language(word, "yue") == word          # 句首


def test_p3_named_examples():
    """題目點名的例子。"""
    for t in ("系統", "系列", "科系", "直系親屬", "擺反咗", "講反咗", "總結反思"):
        assert yc.fix_for_language(t, "yue") == t
    assert yc.fix_for_language("佢直系唔理我哋", "yue") == "佢直係唔理我哋"     # 直系 單獨不是例外


@pytest.mark.parametrize("trig", FAN_TRIGGERS)
def test_p3_fan_triggers_fixed(trig):
    assert yc.fix_for_language(f"我哋{trig}一下", "yue") == f"我哋{trig.replace('反', '返')}一下"


@pytest.mark.parametrize("word", FAN_KEEP)
def test_p3_fan_exceptions_kept(word):
    assert yc.fix_for_language(f"佢{word}", "yue") == f"佢{word}"


def test_p3_yue_fix_equals_independent_oracle():
    for t in _cases("p209-oracle", _yue_sentence, 1000) + _cases("p209-oracle-mix", _mixed, 300):
        assert yc.yue_colloquial_fix(t) == oracle_yue_fix(t), t
        assert yc.fix_for_language(t, "yue") == oracle_yue_fix(t), t


# ================================================================ P4 參考稿套用後不變 (D7)
def _fixture_lang(name, fx):
    """同 tools/e2e/engine_matrix.fixture_lang (照抄，不 import tools)。"""
    for k in ("lang", "language"):
        v = fx.get(k)
        if isinstance(v, str) and v.strip():
            return v.strip().lower()
    m = re.match(r"meeting_([a-z]{2,3})_", name)
    return m.group(1) if m else "zh"


_FX = sorted(FIXTURES.glob("*.json"))


def _load(p):
    fx = json.loads(p.read_text(encoding="utf-8"))
    return fx, _fixture_lang(p.stem, fx)


def test_p4_fixtures_found():
    assert len(_FX) >= 20


@pytest.mark.parametrize("path", _FX, ids=lambda p: p.stem.replace("meeting_", ""))
def test_p4_reference_lines_unchanged(path):
    """每行，語系給 fixture 的語系、auto、""，SenseVoice 標記給空和 <|yue|>：一律不變。"""
    fx, lang = _load(path)
    changed = []
    for i, (_spk, line) in enumerate(fx["lines"]):
        for L in dict.fromkeys((lang, "auto", "")):
            for sv in ("", "<|yue|>"):
                out = yc.fix_for_language(line, L, sv)
                if out != line:
                    changed.append((i, L, sv, line, out))
    assert changed == []


@pytest.mark.parametrize("path", _FX, ids=lambda p: p.stem.replace("meeting_", ""))
def test_p4_reference_whole_doc_unchanged(path):
    """整份接起來 (紀要母帶保底那條收到的是整份稿)：用換行接一律不變；不用空白分字的中文／粵語／日文用 "" 接，
    其他語系用空白接 (同 engine_matrix.reference)。日文用空白接、韓文用 "" 接的情形見下面兩條。"""
    fx, lang = _load(path)
    lines = [t for _, t in fx["lines"]]
    seps = ["\n"] + ([""] if lang in ("zh", "yue", "ja") else [" "] if lang != "ko" else [])
    for sep in seps:
        doc = sep.join(lines)
        for L in dict.fromkeys((lang, "auto")):
            assert yc.fix_for_language(doc, L) == doc, (sep, L)


def test_p4_ja_space_joined_doc_only_loses_junction_spaces():
    """日文參考稿用空白接時，ja_text 拿掉接縫的空白 (兩邊都是日文字)：這是接法造成的，補完等於用 "" 接。"""
    fx, lang = _load(FIXTURES / "meeting_ja_short.json")
    lines = [t for _, t in fx["lines"]]
    for L in ("ja", "auto"):
        assert yc.fix_for_language(" ".join(lines), L) == "".join(lines)


def test_p4_ko_glued_doc_only_gets_junction_spaces():
    """韓文參考稿用 "" 硬接 (評分的接法) 時，行尾「.」緊接下一行的諺文，ko_text 會在接縫補空白：
    這是接法造成的，不是參考稿的問題；補完等於用 " " 接 (接縫是標點＋諺文的那些)。"""
    fx, lang = _load(FIXTURES / "meeting_ko_short.json")
    lines = [t for _, t in fx["lines"]]
    glued = "".join(lines)
    out = yc.fix_for_language(glued, "ko")
    assert out != glued
    assert out.replace(" ", "") == glued.replace(" ", "")
    assert out == " ".join(lines)


# ================================================================ P5 auto 只改「看得出是該語系」的文字 (D2、D3)
def _auto_case(rng):
    """漢字數在 60 上下、專用字 0～4 個 (有時連續重複)，一定有「系」。"""
    hanzi = rng.choice([rng.randint(3, 20), rng.randint(55, 66), rng.randint(100, 400)])
    chars = [rng.choice(HAN) for _ in range(hanzi)]
    for _ in range(rng.randint(0, 5)):
        c = rng.choice(YUE)
        k = rng.randint(0, len(chars))
        chars[k:k] = [c] * rng.choice((1, 1, 2, 3))
    chars.insert(rng.randint(0, len(chars)), "系")
    if rng.random() < 0.3:
        chars.insert(rng.randint(0, len(chars)), rng.choice("，。"))
    return "".join(chars)


def test_p5_auto_reason_equals_docstring_thresholds():
    for t in _cases("p209-auto", _auto_case, 1500):
        for sv in ("", "<|yue|>", "<|zh|>"):
            assert yc.auto_reason(t, sv) == oracle_auto(t, sv), (t, sv)
            assert yc.looks_cantonese(t, sv) == bool(oracle_auto(t, sv))


def test_p5_auto_changes_iff_looks_cantonese():
    seen = {True: 0, False: 0}
    for t in _cases("p209-auto2", _auto_case, 1500):
        for sv in ("", "<|yue|>"):
            out = yc.fix_for_language(t, "auto", sv)
            want = oracle_yue_fix(t) if oracle_auto(t, sv) else t
            assert out == want, (t, sv)
            seen[out != t] += 1
    assert seen[True] > 100 and seen[False] > 100          # 兩邊都有夠多例子


def test_p5_auto_boundary_examples():
    """短段 60 字的邊界、標記、長段 1% 的邊界。"""
    base58 = "我" * 58                                                                   # 專用字和「系」也算漢字
    assert yc.fix_for_language(base58 + "嘅系", "auto") == base58 + "嘅系"                # 60 字、1 個 → 不算
    assert yc.fix_for_language(base58 + "嘅系", "auto", "<|yue|>") == base58 + "嘅係"     # 標記 → 1 個就算
    assert yc.fix_for_language(base58 + "嘅咗系", "auto") == base58 + "嘅咗系"            # 61 字＝長段、2 個 → 不算 (要 ≥3)
    assert yc.fix_for_language("我" * 57 + "嘅咗系", "auto") == "我" * 57 + "嘅咗係"      # 60 字＝短段、2 個 → 算
    assert yc.fix_for_language("我" * 50 + "嘅咗系", "auto") == "我" * 50 + "嘅咗係"      # 短段 2 個
    assert yc.fix_for_language("系咗咗咗", "auto") == "系咗咗咗"                          # 連續相同只算 1
    long_ = "我" * 296 + "嘅咗喺系"                                                       # 300 字、3 個＝1% → 算
    assert yc.fix_for_language(long_, "auto") == long_.replace("系", "係")
    long1 = "我" * 297 + "嘅咗喺系"                                                       # 301 字、3 個 < 1% → 不算
    assert yc.fix_for_language(long1, "auto") == long1
    long2 = "我" * 400 + "嘅咗喺系"                                                       # 404 字、3 個 < 1%
    assert yc.fix_for_language(long2, "auto") == long2


def test_p5_auto_routing_by_script():
    """D3：auto 時有諺文 → 只補韓文空白；看得出是日文 → 只去空白；其他才看粵語。"""
    rng = random.Random("p209-route")
    for _ in range(N):
        yue = _yue_sentence(rng) + "嘅咗系"
        ko = yue + rng.choice(HANGUL_WORDS) + "." + rng.choice(HANGUL_WORDS)
        out = yc.fix_for_language(ko, "auto")
        assert out.replace(" ", "") == ko.replace(" ", "") and out.count("系") == ko.count("系")   # 不做粵語換字
        assert out.endswith(". " + ko.rsplit(".", 1)[1])
        ja = "今日は 議題が あります " + yue
        out = yc.fix_for_language(ja, "auto")
        if is_japanese_sentence(ja):
            assert "系" in out or "系" not in ja                     # 日文段不做粵語換字
            assert out.replace("。", "") .count("系") == ja.count("系")
        else:
            assert out.replace("。", "").replace(" ", "") == oracle_yue_fix(ja).replace(" ", "") or out == oracle_yue_fix(ja)


def test_p5_auto_japanese_detection_matches_summary_utils():
    for t in _cases("p209-jadet", _mixed, 600):
        if re.search("[가-힣]", t):
            continue
        out = yc.fix_for_language(t, "auto")
        if is_japanese_sentence(t):
            assert out == yc.fix_for_language(t, "ja"), t
        elif not oracle_auto(t):
            assert out == t, t


# ================================================================ P6 各模組的結果性質 (D4、D5、D6)
_JA_CH = r"[ぁ-ヿ㐀-䶿一-鿿々-〇、。「-』（）！？・]"


def test_p6_ja_no_space_between_japanese_chars_latin_kept():
    for t in _cases("p209-ja", _mixed, 600):
        out = yc.fix_for_language(t, "ja")
        assert not re.search(_JA_CH + r"[ \t　]+" + _JA_CH, out), (t, out)
        for m in re.finditer(r"[A-Za-z][ \t　]+[A-Za-z]|[0-9][ \t　]+[0-9]", t):
            assert m.group(0) in out, (t, out)
        for m in re.finditer(r"[A-Za-z][ \t　]+(?=" + _JA_CH + ")|" + _JA_CH + r"[ \t　]+(?=[A-Za-z])", t):
            assert m.group(0) in out, (t, out)                       # 英文字旁邊的空白不動 (test_ja_text「Lotus Tech は」)
    assert yc.fix_for_language("Lotus Tech は 議題", "ja") == "Lotus Tech は議題"


_JA_ENDS = ("ます", "です", "ました", "でした", "ません", "ください", "ましょう")


@pytest.mark.parametrize("end", _JA_ENDS)
def test_p6_ja_sentence_end_space_becomes_maru(end):
    """D4：句末形後面的空白 (後面接日文字或數字) 換成「。」，其他日文字間的空白直接拿掉。"""
    rng = random.Random(f"p209-jaend-{end}")
    for _ in range(40):
        nxt = rng.choice(JA_WORDS + ("3つ目", "２月"))
        t = "今日は 議題を 確認し" + end + rng.choice(SPACES) + nxt
        assert yc.fix_for_language(t, "ja") == "今日は議題を確認し" + end + "。" + nxt, t
        assert yc.fix_for_language(t, "auto") == "今日は議題を確認し" + end + "。" + nxt, t


def test_p5_empty_language_same_as_auto():
    """D3：language "" 的諺文 → ko、日文 → ja 和 auto 相同；粵語換字只認 "auto" (yue_reason：yue／auto)，"" 不換。
    (P209 觀察 O1：三個模組對 "" 的處理不一致，記錄現行行為。)"""
    for t in _cases("p209-empty", _mixed, 600) + _cases("p209-empty-yue", _yue_sentence, 300):
        if re.search("[가-힣]", t) or is_japanese_sentence(t):
            assert yc.fix_for_language(t, "") == yc.fix_for_language(t, "auto"), t
        else:
            assert yc.fix_for_language(t, "") == t, t


def test_p6_ko_no_glued_punct_after_hangul():
    for t in _cases("p209-ko", _mixed, 600):
        out = yc.fix_for_language(t, "ko")
        assert not re.search(r"[가-힣][.?!,][가-힣0-9]", out), (t, out)
        assert "3.5" not in t or "3.5" in out


def test_p6_ms_no_indonesian_left_and_case_kept():
    for t in _cases("p209-ms", _mixed, 600):
        out = yc.fix_for_language(t, "ms")
        assert not re.search(r"\b(kamis|diskon|percobaan|tanda tangan)\b", out, re.I), (t, out)
        assert not re.search(r"tanggung jawab", out, re.I), (t, out)
    assert yc.fix_for_language("Kamis dan kamis", "ms") == "Khamis dan khamis"
    assert yc.fix_for_language("Tanda tangan, tanda tangan", "ms") == "Tandatangan, tandatangan"
    assert yc.fix_for_language("bertanggung jawab", "ms") == "bertanggungjawab"
    assert yc.fix_for_language("kamisnya diskonto", "ms") == "kamisnya diskonto"    # 詞尾有 \b


def test_p6_ms_all_caps_becomes_title_case_documented():
    """目前行為 (記錄用)：全大寫只保留詞頭大寫 (D6「詞頭照原文大小寫」字面成立)。KAMIS → Khamis。"""
    assert yc.fix_for_language("KAMIS", "ms") == "Khamis"
    assert yc.fix_for_language("TANDA TANGAN", "ms") == "Tandatangan"


# ================================================================ 回報的產品問題 (只回報，strict xfail)
# P209 F1：12-18 localnote 修好 (FAN_FIXES 的「剩反」加和「總結反」相同的排除)，xfail 拿掉
@pytest.mark.parametrize("lang", ["yue", "auto"])
def test_f1_guosheng_fanying_kept(lang):
    t = "呢個係過剩反應嚟㗎"
    assert yc.fix_for_language(t, lang) == t


# P209 F2：12-18 localnote 修好 (句末形後面接標點時只拿掉空白)，xfail 拿掉
@pytest.mark.parametrize("t", ["始めます 。次です", "始めます 、次です"], ids=["maru", "ten"])
def test_f2_ja_sentence_end_before_punct(t):
    out = yc.fix_for_language(t, "ja")
    assert "。。" not in out and "。、" not in out

# 12-18 subclaude 第三份審：剩反 的排除清單 (.228 全部已存輸出只有「剩反發」1 次)
@pytest.mark.parametrize("t, want", [
    ("過剩反彈", "過剩反彈"),                 # 反彈 不換
    ("呢個係過剩反應嚟㗎", "呢個係過剩反應嚟㗎"),
    ("仲剩反應該做嘅嘢", "仲剩返應該做嘅嘢"),   # 剩返＋應該 要換
    ("淨係剩反對鞋", "淨係剩反對鞋"),         # 剩反對 有兩種意思，照舊不換
    ("剩反三個", "剩返三個"),
])
def test_review3_fan_exclusions(t, want):
    assert yc.fix_for_language(t, "yue") == want
