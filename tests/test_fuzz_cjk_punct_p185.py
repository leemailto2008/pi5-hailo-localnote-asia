"""P185（2026-12-14 localnote@mac）：日韓阿寫法修正 (ad0f262) 的 fuzz 與不變量測試。
對象：ja_text.ja_despace、ko_text.ko_punct_space、yue_colloquial.fix_for_language、
      summary_utils.script_join_lang／live_join_sep／clean_live_segment、hailo_whisper.engine._pause_noise。
主體用固定種子的 random (任何環境都跑)；hypothesis 版本另加，沒裝時 skip。
「修正前」基準 = bdef894 (0ab4d28 的 parent)：測試裡不呼叫 git，把當時的規則寫成參考函式 (_old_*)：
  live_join_sep(prev, cur) 只有中英規則、clean_live_segment(text) 一律「，」、fix_for_language 對 zh／en 原樣回傳。
性質：
  1. 冪等  2. 不變量 (只刪空白／只插空白；zh、en 和修正前相同)  3. 數字安全  5. auto 的語系判斷
  4. 突變 (mutant) 在報告：mutant 只在 mktemp -d 的樹複本跑這個檔。
未用真實資料驗證；未在 Windows／Pi 驗證 (純字串函式)。
"""
import functools
import os
import random
import re
import sys
import types

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, "..", "code_dispatcher"))
sys.path.insert(0, os.path.join(_HERE, ".."))
sys.modules.setdefault("config", types.SimpleNamespace(WHISPER_MODEL_SIZE="small", WHISPER_DEVICE="cpu", WHISPER_COMPUTE_TYPE="int8",
                                                       DEFAULT_TTS_VOICE="zh-TW-HsiaoChenNeural", DATA_DIR="/tmp"))
import summary_utils as su  # noqa: E402
import yue_colloquial as yc  # noqa: E402
from ja_text import ja_despace  # noqa: E402
from ko_text import ko_punct_space  # noqa: E402
from ms_spelling import ms_spelling_fix  # noqa: E402

N = 300       # 每項隨機例數
SEED = 20261214


@pytest.fixture(autouse=True)
def _clear_pi5_env(monkeypatch):
    for k in list(os.environ):
        if k.startswith("PI5_"):
            monkeypatch.delenv(k, raising=False)


# ---------------------------------------------------------------- 產生器
HIRA = "あいうえおかきくけこさしすせそたちつてとなにぬねのはひふへほまみむめもやゆよらりるれろわをんがぎぐげござじずぜぞだでどばびぶべぼぱぴぷぺぽっゃゅょ"
KATA = "アイウエオカキクケコサシスセソタチツテトナニヌネノハヒフヘホマミムメモヤユヨラリルレロワヲンー"
KANJI = "今日会議議題研修台湾工場最初新旧製品開発報告来週予定確認時間"      # 日文也用得到的漢字 (沒有「们吗这」之類中文才用的字)
JA_PUNCT = "、。「」！？・"
SPACES = [" ", " ", " ", "  ", "\t", "　"]
ENDINGS = ["ます", "です", "ました", "でした", "ません", "ください", "ましょう"]
HAN = "我們今天開會討論第二個議題新版系統上線進度報告請大家確認時間地點負責人員預算金額決議事項"
HAN_SYS = HAN + "系反"
HANGUL = "가나다라마바사아자차카타파하오늘은시작하겠습니다네그럼주간회의를"
ARABIC = "ابتثجحخدذرزسشصضطظعغفقكلمنهوي"
ASCII_ALNUM = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
PUNCT = list("，。、；：！？,.;:!?-… ")


def _pick(rng, s, lo=1, hi=4):
    return "".join(rng.choice(s) for _ in range(rng.randint(lo, hi)))


def gen_ja(rng):
    """日文句子：假名、漢字、日文標點、數字、英文詞，詞和詞之間隨機空白 (含全形空白、tab、句末形後空白)。"""
    parts = []
    for _ in range(rng.randint(1, 10)):
        r = rng.random()
        if r < 0.3:
            parts.append(_pick(rng, HIRA))
        elif r < 0.45:
            parts.append(_pick(rng, KATA))
        elif r < 0.6:
            parts.append(_pick(rng, KANJI))
        elif r < 0.7:
            parts.append(rng.choice(ENDINGS))
        elif r < 0.78:
            parts.append(rng.choice(JA_PUNCT))
        elif r < 0.86:
            parts.append(_pick(rng, "0123456789０１２３"))
        elif r < 0.9:
            parts.append(rng.choice(["3.5", "1,000", "Python", "ERP", "v2", "3,5"]))
        else:
            parts.append(_pick(rng, ASCII_ALNUM))
        if rng.random() < 0.55:
            parts.append(rng.choice(SPACES))
    return "".join(parts)


def gen_ko(rng):
    """韓文句子：諺文詞、標點緊接或隔空白、「3.5」「1,000」、英文詞。"""
    parts = []
    for _ in range(rng.randint(1, 10)):
        r = rng.random()
        if r < 0.45:
            parts.append(_pick(rng, HANGUL, 1, 5))
        elif r < 0.7:
            parts.append(rng.choice([".", "?", "!", ",", ".", ",", ";", ":", "…", "~", "、", "·"]))
        elif r < 0.8:
            parts.append(_pick(rng, "0123456789"))
        elif r < 0.9:
            parts.append(rng.choice(["3.5", "1,000", "2026.12", "10,5", "a,b", "OK"]))
        else:
            parts.append(_pick(rng, ASCII_ALNUM))
        if rng.random() < 0.3:
            parts.append(" ")
    return "".join(parts)


def gen_zh(rng, han=HAN, spaces=True):
    """中文句子 (沒有假名、諺文、阿拉伯字母)：漢字、全／半形標點、數字、英文詞，常有空白。"""
    parts = []
    for _ in range(rng.randint(1, 12)):
        r = rng.random()
        if r < 0.5:
            parts.append(_pick(rng, han, 1, 6))
        elif r < 0.7:
            parts.append(rng.choice(PUNCT))
        elif r < 0.8:
            parts.append(_pick(rng, "0123456789"))
        elif r < 0.9:
            parts.append(rng.choice(["3.5", "1,000", "ERP", "Okay, let's", "Python 3", "ok."]))
        else:
            parts.append(_pick(rng, ASCII_ALNUM))
        if spaces and rng.random() < 0.4:
            parts.append(rng.choice(SPACES))
    return "".join(parts)


def gen_mixed(rng):
    """隨便混：中、日、韓、阿、英文、標點、空白 (給 zh／en 路徑和修正前比；這些路徑不該看內容)。"""
    pools = [HAN_SYS, HIRA, KATA, HANGUL, ARABIC, ASCII_ALNUM, "，。、,.-  \t　!?;:…", "0123456789"]
    out = []
    for _ in range(rng.randint(0, 14)):
        out.append(_pick(rng, rng.choice(pools), 1, 4))
    return "".join(out)


def cases(gen, n=N, salt=0):
    rng = random.Random(SEED + salt)
    return [gen(rng) for _ in range(n)]


def _ids(xs):
    return [f"c{i}" for i in range(len(xs))]


# ---------------------------------------------------------------- 對齊用
def _ws(c):
    return c in " \t　"


def ja_aligned(src, out):
    """out 是不是 src 只做「整段空白刪掉」或「整段空白換成一個『。』」、其他字元不變。回傳 (是否, 換成「。」的位置清單)。"""
    @functools.lru_cache(maxsize=None)
    def go(i, j):
        if i == len(src) and j == len(out):
            return ()
        if i < len(src) and j < len(out) and src[i] == out[j]:
            r = go(i + 1, j + 1)
            if r is not None:
                return r
        if i < len(src) and _ws(src[i]) and (i == 0 or not _ws(src[i - 1])):
            k = i
            while k < len(src) and _ws(src[k]):
                k += 1
            r = go(k, j)                                    # 整段刪掉
            if r is not None:
                return r
            if j < len(out) and out[j] == "。":
                r = go(k, j + 1)                            # 整段換成「。」
                if r is not None:
                    return ((i, j),) + r
        return None
    r = go(0, 0)
    return (r is not None), (r or ())


def ko_aligned(src, out):
    """out 去掉新插的空白後等於 src；回傳 (是否, 插入位置在 out 的索引清單)。"""
    i, ins = 0, []
    for j, c in enumerate(out):
        if i < len(src) and src[i] == c:
            i += 1
        elif c == " ":
            ins.append(j)
        else:
            return False, ins
    return i == len(src), ins


# ================================================================ 1. 冪等
@pytest.mark.parametrize("t", cases(gen_ja, salt=1), ids=_ids(cases(gen_ja, salt=1)))
def test_idem_ja_despace(t):
    once = ja_despace(t)
    assert ja_despace(once) == once


@pytest.mark.parametrize("t", cases(gen_ko, salt=2), ids=_ids(cases(gen_ko, salt=2)))
def test_idem_ko_punct_space(t):
    once = ko_punct_space(t)
    assert ko_punct_space(once) == once


@pytest.mark.parametrize("lang", ["ja", "ko", "ms", "auto", "", "zh", "en"])
def test_idem_fix_for_language(lang):
    gens = [gen_ja, gen_ko, gen_zh, gen_mixed]
    for g in gens:
        for t in cases(g, 120, salt=3):
            once = yc.fix_for_language(t, lang)
            assert yc.fix_for_language(once, lang) == once, (lang, t, once)


def test_idem_fix_for_language_ms_words():
    rng = random.Random(SEED + 4)
    words = ["kamis", "Kamis", "diskon", "percobaan", "tanda tangan", "tanggung jawab", "bertanggung jawab", "saya", "baru", "KAMIS"]
    for _ in range(N):
        t = " ".join(rng.choice(words) for _ in range(rng.randint(1, 6)))
        once = yc.fix_for_language(t, "ms")
        assert once == ms_spelling_fix(t)
        assert yc.fix_for_language(once, "ms") == once


# ================================================================ 2. 不變量
@pytest.mark.parametrize("t", cases(gen_ja, salt=5), ids=_ids(cases(gen_ja, salt=5)))
def test_ja_despace_only_removes_or_replaces_whitespace(t):
    out = ja_despace(t)
    ok, repl = ja_aligned(t, out)
    assert ok, (t, out)
    for _, j in repl:           # 換成「。」只在句末形後面
        assert out[:j].endswith(tuple(ENDINGS)), (t, out)
    assert len(out) <= len(t)


@pytest.mark.parametrize("t", cases(gen_ko, salt=6), ids=_ids(cases(gen_ko, salt=6)))
def test_ko_punct_space_only_inserts_spaces(t):
    out = ko_punct_space(t)
    ok, ins = ko_aligned(t, out)
    assert ok, (t, out)
    for j in ins:               # 新插的空白：前面是諺文＋標點，後面是諺文或數字
        assert re.fullmatch(r"[가-힣][.?!,]", out[j - 2:j]), (t, out)
        assert re.match(r"[가-힣0-9]", out[j + 1:j + 2]), (t, out)
    assert len(out) - len(t) == len(ins)


def test_ko_unchanged_when_nothing_to_fix():
    assert ko_punct_space("") == "" and ko_punct_space(None) is None
    assert ja_despace("") == "" and ja_despace(None) is None
    for t in ["네, 그럼 시작하겠습니다. 오늘은", "3.5 and 1,000", "한국어 문장"]:
        assert ko_punct_space(t) is t or ko_punct_space(t) == t


# ---- 修正前 (bdef894) 的參考函式：規則照當時的 summary_utils／yue_colloquial 寫
def _old_live_join_sep(prev_chunk, cur_chunk):
    if prev_chunk.endswith(("。", "！", "？")):
        return ""
    is_eng_prev = any(c.isascii() and c.isalpha() for c in prev_chunk)
    is_eng_curr = any(c.isascii() and c.isalpha() for c in cur_chunk)
    if is_eng_prev and is_eng_curr:
        return " " if prev_chunk.endswith((".", "!", "?", "…", ";", ":", ",")) else ", "
    if prev_chunk.endswith(("，", "、", "；", "：", ",", ";", ":")):
        return ""
    return " " if prev_chunk.endswith(("!", "?", ".", "…")) else "，"


def _old_clean_live_segment(text):
    t = (text or "").strip().replace("�", "")

    def _sep(m):
        run = m.group(0)
        before = t[m.start() - 1] if m.start() > 0 else ""
        after = t[m.end()] if m.end() < len(t) else ""
        if after == "-":                             # 負號 (12-18)：看負號後面的數字 (「price, -5」兩邊都算字母數字)
            nxt = t[m.end() + 1:m.end() + 3].lstrip(".")
            after = nxt[:1] if nxt[:1].isdecimal() else after
        if before.isascii() and before.isalnum() and after.isascii() and after.isalnum():
            return ", " if "," in run else (" - " if "-" in run else " ")
        return "，"

    t = re.sub(r"(?:[,\s]|-(?!\d|\.\d)){2,}", _sep, t)     # 12-18：負號接數字不算分隔 (對照組同步)
    # 12-18 P208 B1：產品開頭去標點的集合加了「、」；對照組跟著加 (開頭的「、」在任何語系都沒有意義)
    t = re.sub(r"^(?:[\s,，。、]|\.{2,}|-(?!\d|\.\d)|\.(?!\d))+", "", t)     # 12-18：開頭「-」「.」接數字時不去 (負數、小數)；對照組同步
    return re.sub(r"[\s\-]+$", "", t)


def _chunk_pairs(n, salt):
    rng = random.Random(SEED + salt)
    def one():
        end = rng.choice(["", "", "。", "！", "？", "，", "、", ",", ";", ":", ".", "!", "?", "…", " ", "\n", "ます", "です"])
        return (gen_mixed(rng) if rng.random() < 0.5 else gen_zh(rng)) + end
    return [(one(), one()) for _ in range(n)]


@pytest.mark.parametrize("lang", ["zh", "en"])
def test_live_join_sep_zh_en_same_as_before(lang):
    # 12-18 P208 B3／subclaude 審：en 明確時照拉丁語系規則 (兩段沒有中日韓字 → 英文規則、後段開頭是標點不補) → en 和 fr 相同；zh 照舊
    if lang == "en":
        diff = [(p, c) for p, c in _chunk_pairs(N * 2, 7) if su.live_join_sep(p, c, "en") != su.live_join_sep(p, c, "fr")]
    else:
        diff = [(p, c) for p, c in _chunk_pairs(N * 2, 7) if su.live_join_sep(p, c, lang) != _old_live_join_sep(p, c)]
    assert not diff, diff[:3]


@pytest.mark.parametrize("lang", ["zh", "en"])
def test_clean_live_segment_zh_en_same_as_before(lang):
    # 12-18 P208 B2：en 明確時改照拉丁語系規則 → en 和 fr 相同；zh 照舊和修正前相同
    if lang == "en":
        diff = [t for t in cases(gen_mixed, N * 2, salt=8) + cases(gen_zh, N, salt=9)
                if su.clean_live_segment(t, "en") != su.clean_live_segment(t, "fr")]
    else:
        diff = [t for t in cases(gen_mixed, N * 2, salt=8) + cases(gen_zh, N, salt=9)
                if su.clean_live_segment(t, lang) != _old_clean_live_segment(t)]
    assert not diff, diff[:3]


def test_live_join_sep_auto_without_kana_hangul_arabic_same_as_before():
    diff = [(p, c) for p, c in _chunk_pairs(N, 10)
            if not su.script_join_lang(p + c, "auto") and su.live_join_sep(p, c, "auto") != _old_live_join_sep(p, c)]
    assert not diff, diff[:3]
    rng = random.Random(SEED + 11)       # 純中文 (漢字、標點、英文、數字) auto 一定走舊規則
    for _ in range(N):
        p, c = gen_zh(rng, HAN_SYS), gen_zh(rng, HAN_SYS)
        assert su.script_join_lang(p + c, "auto") == ""
        for lang in ("auto", ""):
            assert su.live_join_sep(p, c, lang) == _old_live_join_sep(p, c)
            assert su.clean_live_segment(p, lang) == _old_clean_live_segment(p)


def test_fix_for_language_zh_en_same_as_before():
    """修正前：zh／en 不在 yue／auto／ms 裡，原樣回傳 (連含「系」「反」的字也不動)。"""
    for t in cases(gen_mixed, N, salt=12) + cases(gen_zh, N, salt=13) + cases(gen_ja, 100, salt=14) + cases(gen_ko, 100, salt=15):
        for lang in ("zh", "en", "fr", "de"):
            assert yc.fix_for_language(t, lang) == t, (lang, t)
            assert yc.fix_for_language(t, lang, "yue") == t


def test_ja_ko_ar_new_paths_differ_from_zh():
    """新規則確實生效 (對照組)：同一個切片接縫，ja／ko／ar 不是「，」。"""
    assert su.live_join_sep("台湾の", "工場", "zh") == "，"
    assert su.live_join_sep("台湾の", "工場", "ja") == "、"
    assert su.live_join_sep("네", "그럼", "ko") == " "
    assert su.live_join_sep("حسنا", "لنبدأ", "ar") == " "


# ---- ko／ar：clean_live_segment 保留半形「, 」
def test_clean_live_segment_ko_ar_keeps_halfwidth_comma():
    rng = random.Random(SEED + 16)
    for _ in range(N):
        a, b = _pick(rng, HANGUL, 1, 4), _pick(rng, HANGUL, 1, 4)
        assert su.clean_live_segment(f"{a}, {b}", "ko") == f"{a}, {b}"
        assert su.clean_live_segment(f"{a}  {b}", "ko") == f"{a} {b}"
        x, y = _pick(rng, ARABIC, 1, 4), _pick(rng, ARABIC, 1, 4)
        assert su.clean_live_segment(f"{x}, {y}", "ar") == f"{x}, {y}"
        assert su.clean_live_segment(f"{x}  {y}", "ar") == f"{x} {y}"
        j1, j2 = _pick(rng, KANJI, 1, 3), _pick(rng, KANJI, 1, 3)
        assert su.clean_live_segment(f"{j1}, {j2}", "ja") == f"{j1}、{j2}"
        assert su.clean_live_segment(f"{j1}, {j2}", "zh") == f"{j1}，{j2}"
    assert "，" not in "".join(su.clean_live_segment(t, "ko") for t in cases(gen_ko, N, salt=17))


def test_live_join_sep_ko_ar_ja_rules_random():
    rng = random.Random(SEED + 18)
    for _ in range(N):
        a, b = _pick(rng, HANGUL, 1, 4), _pick(rng, HANGUL, 1, 4)
        assert su.live_join_sep(a, b, "ko") == " " and su.live_join_sep(a + " ", b, "ko") == ""
        assert su.live_join_sep(a + "\n", b, "ko") == ""
        x = _pick(rng, ARABIC, 1, 4)
        assert su.live_join_sep(x, x, "ar") == " " and su.live_join_sep(x + " ", x, "ar") == ""
        j = _pick(rng, KANJI, 1, 4)
        assert su.live_join_sep(j, j, "ja") == "、"
        assert su.live_join_sep(j + rng.choice(ENDINGS), j, "ja") == "。"
        assert su.live_join_sep(j + rng.choice("。！？、!?"), j, "ja") == ""


# ================================================================ 3. 數字安全
_NUMPUNCT = re.compile(r"\d[.,]\d")
_ALNUM_GAP = re.compile(r"(?<=[A-Za-z0-9])[ \t　]+(?=[A-Za-z0-9])")


@pytest.mark.parametrize("t", cases(gen_ja, salt=19), ids=_ids(cases(gen_ja, salt=19)))
def test_ja_numbers_and_ascii_gaps_kept(t):
    out = ja_despace(t)
    assert _NUMPUNCT.findall(out) == _NUMPUNCT.findall(t)
    assert [m.group(0) for m in re.finditer(r"[A-Za-z0-9][ \t　]+[A-Za-z0-9]", out)] == \
           [m.group(0) for m in re.finditer(r"[A-Za-z0-9][ \t　]+[A-Za-z0-9]", t)]


def test_ja_despace_tab_and_fullwidth_space():
    assert ja_despace("今日\tは") == "今日は"
    assert ja_despace("今日　は") == "今日は"
    assert ja_despace("今日 \t　は") == "今日は"
    assert ja_despace("始めます\t今日は") == "始めます。今日は"
    assert ja_despace("始めます　今日は") == "始めます。今日は"


@pytest.mark.parametrize("end", ENDINGS, ids=["masu", "desu", "mashita", "deshita", "masen", "kudasai", "mashou"])
def test_ja_each_sentence_end_form_gets_period(end):
    assert ja_despace(f"今日は始め{end} 次の議題") == f"今日は始め{end}。次の議題"
    assert ja_despace(f"{end}　最初") == f"{end}。最初"
    assert ja_despace(f"{end} 3回") == f"{end}。3回"
    assert ja_despace(f"{end} Python") == f"{end} Python"        # 後面是英文：不動


def test_ja_fullwidth_digits():
    assert ja_despace("第１ 回") == "第１回"
    assert ja_despace("第 １回") == "第１回"
    assert ja_despace("１ ２") == "１ ２"
    assert ja_despace("３ apples") == "３ apples"
    assert ja_despace("１ ２ 回") == "１ ２回"
    assert ja_despace("会議 １２ 件") == "会議１２件"
    assert ja_despace("始めます １回") == "始めます。１回"


@pytest.mark.parametrize("lang", ["", "auto"])
def test_fix_for_language_empty_or_auto_routes_by_content(lang):
    for t in cases(gen_ko, N, salt=30):
        if re.search("[가-힣]", t):
            assert yc.fix_for_language(t, lang) == ko_punct_space(t)
    for t in cases(gen_ja, N, salt=31):
        if su.is_japanese_sentence(t) and not re.search("[가-힣]", t):
            assert yc.fix_for_language(t, lang) == ja_despace(t)
    assert yc.fix_for_language("네,그럼 시작.오늘", lang) == "네, 그럼 시작. 오늘"
    t = "今日 は いく つか 議題 が あります 最初 の 議題 は 研修 です"
    assert yc.fix_for_language(t, lang) == ja_despace(t) != t
    assert yc.fix_for_language("我們 今天 開會", lang) == "我們 今天 開會"


def test_ko_other_punct_not_spaced():
    for ch in ";:…~、·-/)(\"'":
        assert ko_punct_space(f"가{ch}나") == f"가{ch}나", ch
        assert ko_punct_space(f"가{ch}3") == f"가{ch}3", ch
    assert ko_punct_space("가...나") == "가...나"       # 三個點：只有最後一個點前面不是諺文


def test_ja_numbers_fixed_cases():
    assert ja_despace("Python 3 です") == "Python 3です"
    assert ja_despace("Python 3 です 今日") == "Python 3です。今日"
    assert ja_despace("3 5 7") == "3 5 7"
    assert ja_despace("3.5 と 4,000") == "3.5と4,000"
    assert ja_despace("ERP 2 版") == "ERP 2版"
    assert ja_despace("A B C") == "A B C"
    assert ja_despace("会議 3 回") == "会議3回"


@pytest.mark.parametrize("t", cases(gen_ko, salt=20), ids=_ids(cases(gen_ko, salt=20)))
def test_ko_numbers_kept(t):
    out = ko_punct_space(t)
    assert _NUMPUNCT.findall(out) == _NUMPUNCT.findall(t)       # 數字.數字、數字,數字 沒被拆開
    assert "3.5" not in t or "3.5" in out
    assert "1,000" not in t or "1,000" in out


def test_ko_numbers_fixed_cases():
    assert ko_punct_space("3.5") == "3.5"
    assert ko_punct_space("1,000") == "1,000"
    assert ko_punct_space("합계 3.5 입니다.오늘") == "합계 3.5 입니다. 오늘"
    assert ko_punct_space("네,3개") == "네, 3개"                  # 韓文接數字：照規格補空白
    assert ko_punct_space("가.3.5") == "가. 3.5"
    assert ko_punct_space("가,1,000") == "가, 1,000"
    assert ko_punct_space("OK.3") == "OK.3"                      # 英文後面不動
    assert ko_punct_space("3,가") == "3,가"                      # 數字後面不動


# ================================================================ 5. auto
def test_auto_chinese_never_treated_as_ja_ko_ar():
    """fix_for_language 的 auto 段：有諺文才走 ko、_looks_japanese (is_japanese_sentence，要有平假名) 才走 ja；
    其餘只剩 yue_reason。沒有假名／諺文／阿拉伯字母的中文，輸出必須等於輸入 (zh 路徑原樣回傳)。"""
    for t in cases(lambda r: gen_zh(r, HAN), N * 2, salt=21):        # 不含「系」「反」→ 不會走粵語修
        assert su.script_join_lang(t, "auto") == ""
        assert yc.fix_for_language(t, "auto") == t == yc.fix_for_language(t, "zh")
        assert yc.fix_for_language(t, "") == t


def test_auto_chinese_with_xi_fan_only_yue_path():
    """含「系」「反」的中文：輸出只能是原樣或 yue_colloquial_fix 的結果；不會是 ja_despace／ko 的樣子 (字間空白保留)。"""
    for t in cases(lambda r: gen_zh(r, HAN_SYS), N * 2, salt=22):
        out = yc.fix_for_language(t, "auto")
        assert out in (t, yc.yue_colloquial_fix(t)), (t, out)
        assert re.sub(r"\s", "", out) != "" or t.strip() == ""
        # 漢字之間的空白不會被拿掉 (ja_despace 會拿)
        assert len(re.findall(r"[一-鿿][ \t　]+[一-鿿]", out)) >= len(re.findall(r"[一-鿿][ \t　]+[一-鿿]", t)) - len(t)


def test_auto_arabic_not_handled_as_cjk():
    rng = random.Random(SEED + 23)
    for _ in range(N):
        t = " ".join(_pick(rng, ARABIC, 1, 5) for _ in range(rng.randint(1, 6))) + rng.choice(["", ",", "،", ". "])
        assert yc.fix_for_language(t, "auto") == t
        assert su.script_join_lang(t, "auto") == "ar"


def test_auto_japanese_goes_ja_path():
    for t in cases(gen_ja, N * 2, salt=24):
        if not su.is_japanese_sentence(t):
            continue
        if re.search("[가-힣]", t):
            continue
        assert yc.fix_for_language(t, "auto") == ja_despace(t)
        assert su.script_join_lang(t, "auto") == "ja"
    t = "今日 は いく つか 議題 が あります 最初 の 議題 は 研修 です"
    assert su.is_japanese_sentence(t)
    assert yc.fix_for_language(t, "auto") == ja_despace(t) != t


def test_auto_korean_goes_ko_path_even_with_kana_or_han():
    rng = random.Random(SEED + 25)
    for _ in range(N):
        t = gen_ko(rng)
        if rng.random() < 0.5:
            t += rng.choice(["今日は", "議題", "あいう", "会議 です"])
        if not re.search("[가-힣]", t):
            continue
        assert yc.fix_for_language(t, "auto") == ko_punct_space(t)      # 諺文先於日文判斷
        assert su.script_join_lang(t, "auto") == "ko"


def test_explicit_language_ignores_content():
    """語系明確時不看文字：zh 的文字有諺文、假名也不改；ko 的中文文字走 ko 路徑 (只補標點空白)。"""
    for t in cases(gen_mixed, N, salt=26):
        assert yc.fix_for_language(t, "zh") == t
        assert su.script_join_lang(t, "zh") == "" and su.script_join_lang(t, "en") == ""
        assert yc.fix_for_language(t, "ko") == ko_punct_space(t)
        assert yc.fix_for_language(t, "ja") == ja_despace(t)


# ================================================================ _pause_noise
from hailo_whisper.engine import _pause_noise  # noqa: E402

_PAUSE_RE = re.compile(r"([,\-\s]{2,})+")
_KEEP_PREV = ASCII_ALNUM + HANGUL + ARABIC


def _expected_pause(s):
    """規則：這一段是單獨一個「, 」，而且前一個字元是英數、諺文或阿拉伯字母 → 原樣；其餘 → 「，」。"""
    out, pos = [], 0
    for m in _PAUSE_RE.finditer(s):
        prev = s[m.start() - 1] if m.start() else ""
        out.append(s[pos:m.start()])
        out.append(m.group(0) if (m.group(0) == ", " and prev and prev in _KEEP_PREV) else "，")
        pos = m.end()
    out.append(s[pos:])
    return "".join(out)


def gen_pause(rng):
    parts = []
    for _ in range(rng.randint(1, 8)):
        parts.append(_pick(rng, rng.choice([ASCII_ALNUM, HANGUL, ARABIC, HAN, "，。"]), 1, 4))
        parts.append(rng.choice([", ", ", ", ",", "  ", " , ", "- ", ",,", ", - ", " ", ""]))
    s = "".join(parts)
    return (rng.choice([", ", "  ", ""]) + s) if rng.random() < 0.2 else s


@pytest.mark.parametrize("t", cases(gen_pause, salt=27), ids=_ids(cases(gen_pause, salt=27)))
def test_pause_noise_rule(t):
    assert _PAUSE_RE.sub(_pause_noise, t) == _expected_pause(t)


def test_pause_noise_fixed_cases():
    f = lambda s: _PAUSE_RE.sub(_pause_noise, s)       # noqa: E731
    assert f("네, 그럼") == "네, 그럼"
    assert f("حسنا, لنبدأ") == "حسنا, لنبدأ"
    assert f("Kevin, then") == "Kevin, then"
    assert f("我們, 今天") == "我們，今天"
    assert f("네,  그럼") == "네，그럼"                  # 兩個空白不是單獨的「, 」
    assert f("네 , 그럼") == "네，그럼"
    assert f(", x") == "，x"                             # 開頭沒有前一個字元
    assert f("네,그") == "네,그"                         # 沒有空白的單一逗號不是「停頓雜訊」，不在這個正規式裡


def test_pause_noise_postprocess_path():
    from hailo_whisper.engine import postprocess_transcript as pp
    assert pp(" 네, 그럼 오늘", "ko") == "네, 그럼 오늘"
    assert pp("حسنا, لنبدأ", "ar") == "حسنا, لنبدأ"
    assert pp("我們, 今天", "zh") == "我們，今天"


# ================================================================ hypothesis 版 (沒裝就 skip；固定、例數小)
try:
    from hypothesis import HealthCheck, given, settings, strategies as st
    _HYP = True
except ImportError:      # pragma: no cover
    _HYP = False

if _HYP:
    _CFG = settings(max_examples=60, deadline=None, derandomize=True, database=None, suppress_health_check=list(HealthCheck))
    _JA_ALPHA = st.sampled_from(list(HIRA[:12] + KATA[:8] + KANJI[:8] + JA_PUNCT + "0123456789３ABab., ")) | st.sampled_from([" ", "\t", "\u3000"])
    _KO_ALPHA = st.sampled_from(list(HANGUL[:12] + ".?!,0123456789 ab"))

    @_CFG
    @given(st.text(_JA_ALPHA, max_size=40))
    def test_hyp_ja_idempotent_and_aligned(t):
        out = ja_despace(t)
        assert ja_despace(out) == out
        assert ja_aligned(t, out)[0]

    @_CFG
    @given(st.text(_KO_ALPHA, max_size=40))
    def test_hyp_ko_idempotent_and_aligned(t):
        out = ko_punct_space(t)
        assert ko_punct_space(out) == out
        assert ko_aligned(t, out)[0]
        assert _NUMPUNCT.findall(out) == _NUMPUNCT.findall(t)

    @_CFG
    @given(st.text(st.sampled_from(list(HAN + "，。,.;: -0aZ")), max_size=40), st.text(st.sampled_from(list(HAN + "，。,.;: -0aZ")), max_size=40))
    def test_hyp_zh_en_same_as_before(p, c):
        assert su.live_join_sep(p, c, "zh") == _old_live_join_sep(p, c)
        assert su.clean_live_segment(p, "zh") == _old_clean_live_segment(p)
        # 12-18 P208 B2／B3：en 明確時照拉丁語系規則 → 和 fr 相同
        assert su.live_join_sep(p, c, "en") == su.live_join_sep(p, c, "fr")
        assert su.clean_live_segment(p, "en") == su.clean_live_segment(p, "fr")
        for lang in ("zh", "en"):
            assert yc.fix_for_language(p, lang) == p
else:
    @pytest.mark.skip(reason="沒裝 hypothesis：只跑固定種子的 random 版本")
    def test_hypothesis_not_installed():
        pass
