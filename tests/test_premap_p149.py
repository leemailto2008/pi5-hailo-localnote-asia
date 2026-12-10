"""P149（2026-12-10 localnote@mac）：錄音中預先整理 (meeting_minutes._premap_loop) 的切段和會議詞彙，性質測試 (hypothesis)。只加測試，不改產品程式。
對象：summary_utils.take_stable_chunk、meeting_minutes.premap_lag／premap_alt_route／premap_alt_lang_ok，以及錄音中逐段套會議詞彙
(meeting_minutes.py:1680–1745；程式註解：「詞彙不改字數 (位置照舊)，切點在標點、詞彙全是中文字，不會跨段，接起來與錄音後整份套用相同」)。
重演：run_premap 照 _premap_loop 的順序 (每收到一片即時稿算一次：fix_meeting_terms(tidy_live_transcript(預覽)) → detect_language，
跟第一段不同就停 → take_stable_chunk(…, premap_lag(…)) → 這一段套會議詞彙 → glossed_prefix 接起來)，錄完照 meeting_minutes.py:1976–1978
整份 fix_meeting_terms＋會議詞彙。不呼叫 LLM。原始碼檢查確認這幾行還在。
找到的反例標 xfail(strict=True)，見 mac_reports/P149-localnote-premap.md。
環境變數：PI5_SUMMARY_* 在模組載入時讀進常數，delenv 改不到 → 清掉環境變數之外，常數一律 monkeypatch 成預設值。
會議詞彙用 monkeypatch 換掉 meeting_glossary.terms (不讀 DATA_DIR 的檔)。沒裝 hypothesis 或 pypinyin 時整檔 skip。
"""
import json
import os
import subprocess
import sys
import tempfile

import pytest

hypothesis = pytest.importorskip("hypothesis")
pytest.importorskip("pypinyin")
from hypothesis import HealthCheck, given, settings, strategies as st  # noqa: E402
from hypothesis.configuration import set_hypothesis_home_dir  # noqa: E402

set_hypothesis_home_dir(os.path.join(tempfile.gettempdir(), "pi5_localnote_hypothesis"))

import meeting_minutes as mm  # noqa: E402  (先 import：它會把 telegram_agent 的 config 放上 sys.path)
import meeting_glossary as mg  # noqa: E402
import summary_utils as su  # noqa: E402
from transcript_polish import apply_glossary  # noqa: E402

SLOW = os.environ.get("PI5_FUZZ_SLOW", "").strip() == "1"
N = int(os.environ.get("PI5_FUZZ_EXAMPLES", "0") or 0) or (1000 if SLOW else 30)
CFG = settings(max_examples=N, deadline=None, derandomize=not SLOW, database=None,
               suppress_health_check=[HealthCheck.too_slow, HealthCheck.filter_too_much, HealthCheck.data_too_large,
                                      HealthCheck.function_scoped_fixture])
# 重演整場錄音 (每片都跑一次 fix_meeting_terms，字數平方成長) 比較慢：快速模式每個性質 8 例，慢速照 N
HEAVY = settings(CFG, max_examples=N if (SLOW or os.environ.get("PI5_FUZZ_EXAMPLES")) else 8)

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
GLOSSARY = {"terms": []}


@pytest.fixture(autouse=True)
def _defaults(monkeypatch):
    for k in list(os.environ):
        if k.startswith("PI5_SUMMARY_"):
            monkeypatch.delenv(k)
    monkeypatch.setattr(mm, "SUMMARY_PREMAP_LAG", 1000)
    monkeypatch.setattr(mm, "SUMMARY_PREMAP_LAG_ALT", 300)
    monkeypatch.setattr(mm, "SUMMARY_PREMAP_ALT_LANGS", frozenset({"zh"}))
    monkeypatch.setattr(mm, "SUMMARY_DUAL_LANGS", frozenset({"zh"}))
    monkeypatch.setattr(mm, "SUMMARY_PREMAP_WHISPER_CPU", False)
    for lang in ("zh", "ja"):                                    # SUMMARY_CHUNK_CHARS (PI5_SUMMARY_CHUNK) 載入時讀進 LANG_LIMITS
        monkeypatch.setitem(mm.LANG_LIMITS[lang], "chunk", 1000)
    monkeypatch.setitem(mm.LANG_LIMITS["en"], "chunk", 3200)
    monkeypatch.setattr(mg, "terms", lambda: list(GLOSSARY["terms"]))
    GLOSSARY["terms"] = []
    yield
    GLOSSARY["terms"] = []


# ======================= 素材 =======================
def _lines(name):
    with open(os.path.join(ROOT, "tools", "e2e", "fixtures", f"meeting_{name}.json"), encoding="utf-8") as f:
        d = json.load(f)
    if "segments" in d:
        return [l["text"] for s in d["segments"] for l in s["lines"]]
    return [l[1] if isinstance(l, list) else l["text"] for l in d["lines"]]


ZH = _lines("3min") + _lines("5min") + _lines("10min")
EN = _lines("en_short") + _lines("en_long")
# 會議詞彙 (全是中文字，parse_glossary 會收) 和逐字稿裡聽錯的同音寫法 (pypinyin 確認過同音)；含互相包含的「王小明／小明」
TERMS = ["黃專員", "李協理", "汪經理", "陳工程師", "供應商", "王小明", "小明", "韌體", "品保部"]
MISHEARD = ["皇專員", "禮協理", "王經理", "晨工程師", "供應上", "汪小明", "曉明", "任體", "品寶部"]


@st.composite
def zh_slices(draw):
    """即時稿切片：fixture 中文台詞 (可能切成兩半)，有時把聽錯的詞彙塞進句首、句中或句尾 (會落在切點附近)。"""
    out = []
    for _ in range(draw(st.integers(20, 80))):
        s = draw(st.sampled_from(ZH))
        if draw(st.integers(0, 3)) == 0:
            w = draw(st.sampled_from(MISHEARD))
            k = draw(st.integers(0, len(s)))
            s = s[:k] + w + s[k:]
        if len(s) > 6 and draw(st.booleans()):
            k = draw(st.integers(1, len(s) - 1))
            out += [s[:k], s[k:]]
        else:
            out.append(s)
    return out


# ======================= 重演 _premap_loop =======================
def _lang_margin(text):
    """detect_language 的判斷離門檻多遠：英文字母×英文比例 − 2×中文字 (> 0 是英文)。"""
    return len(su._LATIN_RE.findall(text)) * su.english_share(text) - 2 * len(su._CJK_RE.findall(text))


def run_premap(slices, alt=False, chunk=None, steps_per_slice=1):
    preview, prev, done, pre_lang, stopped = "", None, 0, "", None
    segs, glossed = [], ""
    for s in slices:
        preview = s if prev is None else preview + su.live_join_sep(prev, s) + s
        prev = s
        for _ in range(steps_per_slice):
            live = mm.fix_meeting_terms(su.tidy_live_transcript(preview))
            lang = su.detect_language(live)
            if pre_lang and lang != pre_lang:
                stopped = "lang"
                break
            lim = chunk or mm.LANG_LIMITS[lang]["chunk"]
            end = su.take_stable_chunk(live, done, lim, mm.premap_lag(alt, live, done))
            if end is None:
                break
            seg, _ = mm.apply_meeting_glossary(live[done:end])
            segs.append({"start": done, "end": end, "raw": live[done:end], "glossed": seg, "live": live, "lim": lim,
                         "margin": _lang_margin(live)})
            glossed += seg
            done, pre_lang = end, lang
        if stopped:
            break
    final = mm.fix_meeting_terms(su.tidy_live_transcript(preview))
    final_glossed, _ = mm.apply_meeting_glossary(final)
    return {"segs": segs, "prefix": glossed, "done": done, "final": final, "final_glossed": final_glossed,
            "stopped": stopped, "lang": pre_lang}


def test_run_premap_mirrors_meeting_minutes():
    with open(os.path.join(ROOT, "code_dispatcher", "meeting_minutes.py"), encoding="utf-8") as f:
        src = f.read()
    for line in ("live = fix_meeting_terms(tidy_live_transcript(curr_preview))",
                 "lang_now = detect_language(live)",
                 "if self._premap_lang and lang_now != self._premap_lang:",
                 "end = take_stable_chunk(live, done_upto, lim[\"chunk\"], premap_lag(premap_alt[0] or premap_cpu[0], live, done_upto))",
                 "seg, _ = await asyncio.to_thread(apply_meeting_glossary, live[done_upto:end])",
                 "glossed_prefix += seg",
                 "done_upto = end",
                 "transcript = fix_meeting_terms(tidy_live_transcript(final_preview))",
                 "transcript, n_gloss = await asyncio.to_thread(apply_meeting_glossary, transcript)",
                 "return bool(notes and prefix and transcript.startswith(prefix) and pre_lang == lang)"):
        assert line in src, line


# ======================= a. 接起來等於原逐字稿 =======================
@HEAVY
@given(zh_slices(), st.booleans(), st.sampled_from([1, 3]))
def test_segments_concatenate_to_final_prefix(slices, alt, steps):
    r = run_premap(slices, alt=alt, steps_per_slice=steps)
    raw = "".join(s["raw"] for s in r["segs"])
    assert raw == r["final"][:r["done"]]                       # 不漏、不重複，而且錄完的逐字稿前段沒變
    for a, b in zip(r["segs"], r["segs"][1:]):
        assert a["end"] == b["start"]


@HEAVY
@given(st.lists(st.sampled_from(EN), min_size=20, max_size=90), st.booleans())
def test_english_segments_concatenate_to_final_prefix(slices, alt):
    r = run_premap(slices, alt=alt)
    assert "".join(s["raw"] for s in r["segs"]) == r["final"][:r["done"]]


# P149b (mac dr 抽查：seed 99、1000 例)：語言沒換、前段也會變的情形——在 detect_language 的門檻上 (英文字母剛好是中文字的 2 倍)，
# fix_meeting_terms 換不換標點 (_ascii_punct_if_english) 量的是整理到一半的文字，之後的規則 (例：「由許經理主，」補成「主持，」)
# 再改中文字數，兩邊落在門檻兩側。見下面的 xfail 和報告。
LANG_BAND = 20      # 離門檻這麼近 (英文字母×比例 − 2×中文字) 才可能發生；之後的規則一次改的中文字數遠小於 10


@HEAVY
@given(st.lists(st.sampled_from(EN), min_size=50, max_size=80), zh_slices(), st.booleans())
def test_language_switch_stops_before_prefix_drifts(en, zh, alt):
    """英文 (句子裡有全形逗號，Whisper 常見) 開場、後面轉中文：fix_meeting_terms 的全形→半形 (_ascii_punct_if_english) 看整份的
    英中比例，比例翻過去時前段的「，」「, 」會變 (字數也變)。
    一定成立的 (安全性質)：前段變了就不沿用 (premap_reusable 的 startswith)，紀要不會用到錯位的段。
    通常靠「語言跟第一段不同就停」避開；語言沒換卻變了，只會發生在切某一段時剛好落在 detect_language 門檻上 (P149b，xfail 見下)。"""
    en = [l.replace(", ", "，") for l in en]
    r = run_premap(en + zh, alt=alt)
    if "".join(s["raw"] for s in r["segs"]) != r["final"][:r["done"]]:
        lang = mm.minutes_language(r["final"])
        assert not mm.premap_reusable(["x"], r["prefix"], r["lang"], r["final_glossed"], lang)
        if r["stopped"] != "lang":
            assert any(abs(s["margin"]) <= LANG_BAND for s in r["segs"]), [s["margin"] for s in r["segs"]]


_P149B_EN = "We will review the plan with the team，and we will send it to the vendor. "    # 全形逗號 (Whisper 常見)
_P149B_STUB = "面試由許經理主，持。"        # fix_meeting_terms 在換標點之後把「主，」補成「主持，」：多 1 個中文字


def _p149b_text():
    """英文字母剛好是 (整理完的) 中文字的 2 倍：detect_language 判 zh；換標點的判斷量的是少 1 個中文字的文字 → 判英文、換成半形。"""
    en = _P149B_EN * 20
    target = len(su._LATIN_RE.findall(en)) // 2
    fill = target - len(su._CJK_RE.findall(mm.fix_meeting_terms(_P149B_STUB)))
    return en + "我們下週會確認名單" * (fill // 9) + "我" * (fill % 9) + _P149B_STUB


def test_p149b_minimal_case_is_on_the_threshold():
    """最小重現的前提 (不是 xfail)：整理完剛好在門檻上、判 zh，但前段的全形逗號已經被換成半形。"""
    live = mm.fix_meeting_terms(su.tidy_live_transcript(_p149b_text()))
    assert _lang_margin(live) == 0 and su.detect_language(live) == "zh"
    assert "，" not in live[:300] and ", and we will" in live[:300]
    assert su.take_stable_chunk(live, 0, mm.LANG_LIMITS["zh"]["chunk"], mm.premap_lag(False, live, 0)) == 1000


@pytest.mark.xfail(strict=True, reason="P149b：detect_language 門檻上 (英文字母＝2×中文字)，換標點的判斷看整理到一半的文字 (少 1 個中文字) 判英文、"
                                       "detect_language 看整理完的判中文；語言沒換、不會停，下一次整理時前段的逗號換回全形，已切的段錯位")
def test_prefix_stable_while_language_unchanged_on_threshold():
    t1 = _p149b_text()
    live1 = mm.fix_meeting_terms(su.tidy_live_transcript(t1))
    end = su.take_stable_chunk(live1, 0, mm.LANG_LIMITS["zh"]["chunk"], mm.premap_lag(False, live1, 0))
    live2 = mm.fix_meeting_terms(su.tidy_live_transcript(t1 + "我們再確認一次。"))
    assert su.detect_language(live1) == su.detect_language(live2) == "zh"    # 語言沒換：_premap_loop 不會停
    assert live2.startswith(live1[:end])


def test_without_language_stop_the_prefix_would_drift():
    """上一項的依據：英文 (帶全形逗號) 開場、後面轉中文的同一份逐字稿，如果不停 (把語言判斷拿掉)，已切的段就不再是錄完逐字稿的前段
    (英文為主時「，」被換成「, 」多一個字，轉中文為主後換回來，後面每一段的起點都錯位)。只是說明，不是產品行為；產品會停。"""
    slices = [l.replace(", ", "，") for l in EN] + ZH
    preview, prev, done, segs = "", None, 0, []
    for s in slices:
        preview = s if prev is None else preview + su.live_join_sep(prev, s) + s
        prev = s
        live = mm.fix_meeting_terms(su.tidy_live_transcript(preview))
        end = su.take_stable_chunk(live, done, mm.LANG_LIMITS[su.detect_language(live)]["chunk"], 300)
        if end is not None:
            segs.append(live[done:end])
            done = end
    final = mm.fix_meeting_terms(su.tidy_live_transcript(preview))
    assert len(segs) >= 2 and not final.startswith("".join(segs))
    r = run_premap(slices, alt=True)
    assert r["stopped"] == "lang" and r["lang"] == "en" and mm.minutes_language(final) == "zh"


# ======================= b. 切點 =======================
def _allowed_cut(text, start, end, lim):
    window = text[start:start + lim]
    cuts = [i for i, c in enumerate(window) if c in su._STABLE_CUT_CHARS and not su._inside_number(text, start + i)]
    if cuts and max(cuts) >= int(lim * 0.6):
        return end == start + max(cuts) + 1                     # 區塊後 40% 內最後一個標點之後
    return end - start <= lim and not (text[end - 1].isdigit() and text[end].isdigit())    # 硬切：不切斷數字


@HEAVY
@given(zh_slices(), st.booleans())
def test_cut_points_and_lengths(slices, alt):
    r = run_premap(slices, alt=alt)
    for s in r["segs"]:
        n = s["end"] - s["start"]
        assert 0 < n <= s["lim"]
        assert _allowed_cut(s["live"], s["start"], s["end"], s["lim"]), (s["start"], s["end"], s["live"][s["end"] - 20:s["end"] + 5])
        assert len(s["live"]) - s["end"] >= mm.premap_lag(alt, s["live"], s["start"])     # 後面至少留 lag 字


@CFG
@given(st.text(alphabet="一二三四五六七八九十，。、：,:0123456789 abc", min_size=0, max_size=3000),
       st.integers(0, 500), st.integers(50, 1200), st.integers(0, 1200))
def test_take_stable_chunk_contract(text, start, max_chars, lag):
    end = su.take_stable_chunk(text, start, max_chars, lag)
    if len(text) - start < max_chars + lag:
        assert end is None
        return
    assert end is not None and start < end <= start + max_chars
    assert _allowed_cut(text, start, end, max_chars)


@pytest.mark.parametrize("alt,recap,want", [(True, False, 300), (True, True, 1000), (False, False, 1000), (False, True, 1000)])
def test_premap_lag(alt, recap, want):
    body = "我們討論一下進度，" * 200 + ("最後總結一下，" if recap else "")
    assert mm.premap_lag(alt, body, 0) == want
    assert mm.premap_lag(alt, body, len(body)) == (300 if alt else 1000)     # 總結用語在已整理的部分：不算


# ======================= c. 逐段套詞彙＝整份套 =======================
@HEAVY
@given(zh_slices(), st.lists(st.sampled_from(TERMS), min_size=1, max_size=len(TERMS), unique=True), st.booleans())
def test_glossary_per_segment_equals_whole(slices, terms, alt):
    GLOSSARY["terms"] = terms
    r = run_premap(slices, alt=alt)
    assert r["final_glossed"].startswith(r["prefix"])           # premap_reusable 的前提
    assert len(r["prefix"]) == r["done"]                         # 詞彙不改字數
    if r["segs"]:
        assert mm.premap_reusable(["x"], r["prefix"], r["lang"], r["final_glossed"], r["lang"])


@pytest.mark.parametrize("text,terms", [
    ("請皇專員主持，品寶部也要派人。", ["黃專員", "品保部"]),
    ("汪小明說曉明會跟供應上確認，", ["王小明", "小明", "供應商"]),       # 互相包含：長的先
    ("李協理：禮協理。王經理、汪經理", ["李協理", "汪經理"]),               # 已經是詞彙的不動
])
def test_glossary_cut_at_any_punctuation_equals_whole(text, terms):
    """在每一個標點後面切開、逐段套再接起來＝整份套。"""
    whole = apply_glossary(text, terms)[0]
    for k, c in enumerate(text):
        if c in su._STABLE_CUT_CHARS:
            assert apply_glossary(text[:k + 1], terms)[0] + apply_glossary(text[k + 1:], terms)[0] == whole


@pytest.mark.xfail(strict=True, reason="P149 反例 1：take_stable_chunk 在區塊後 40% 找不到標點時硬切，詞彙跨過切點就兩段都改不到 (程式註解假設切點在標點)")
def test_glossary_across_hard_cut_equals_whole():
    GLOSSARY["terms"] = ["黃專員"]
    text = "一" * 998 + "皇專員" + "二" * 1500             # 600 字之後沒有標點 → 硬切在第 1000 字，「皇專員」跨過去
    end = su.take_stable_chunk(text, 0, 1000, 1000)
    assert end == 1000
    a, _ = mm.apply_meeting_glossary(text[:end])
    whole, _ = mm.apply_meeting_glossary(text)
    assert whole.startswith(a)


def test_live_transcript_always_has_a_cut_char_between_slices():
    """反例 1 在真實錄音遇不到的依據：即時稿切片接起來時，live_join_sep 在中文切片之間一定補標點 (或前一片已經以標點結尾)，
    而一片最長 9.5 s (約 60 個中文字)，所以 600 字之後不會 400 字都沒有切點。只有前一片以半形「.」結尾時補空白 (「.」不是切點)。"""
    for prev in ZH[:200]:
        for cur in ZH[:20]:
            joined = prev + su.live_join_sep(prev, cur)
            tail = joined[-2:]
            assert any(c in su._STABLE_CUT_CHARS for c in tail) or prev.endswith((".", "…")), (prev, cur)


_SEED_SCRIPT = ("import sys; sys.path[:0] = [sys.argv[1]]\n"
                "from transcript_polish import apply_glossary\n"
                "print(apply_glossary('請張瑋下週交報告，王瑋負責品保。', ['張偉', '章偉'])[0])\n")


@pytest.mark.xfail(strict=True, reason="P149 反例 2：兩個同音、同長度的詞彙 (張偉／章偉) 都能改同一處時，改成哪一個看 set 的順序 "
                                       "(transcript_polish.apply_glossary 的 sorted(term_set, key=len))，每個行程的 PYTHONHASHSEED 不同結果就不同")
def test_glossary_result_does_not_depend_on_hash_seed():
    env = {k: v for k, v in os.environ.items() if not k.startswith("PI5_")}
    outs = set()
    for seed in range(8):
        env["PYTHONHASHSEED"] = str(seed)
        p = subprocess.run([sys.executable, "-c", _SEED_SCRIPT, os.path.join(ROOT, "code_dispatcher")], env=env,
                           capture_output=True, encoding="utf-8", timeout=120, check=True)
        outs.add(p.stdout.strip())
    assert len(outs) == 1, outs


# ======================= d. premap_alt_route 全組合 =======================
ENGINES = (None, "whisper", "sensevoice", "qwen06", "qwen17")
LANGS = ("zh", "en", "ja")


def _doc_route(engine, released, lang, cpu_now, whisper_cpu, alt_langs, dual_langs):
    """docstring (meeting_minutes.py:589–591) 寫的規則。"""
    if engine is None:
        return "wait"                                            # 引擎還沒定
    if cpu_now or engine == "whisper" or released:               # 這場用 Whisper (NPU 要讓給 STT)／LLM 已經卸了
        if not whisper_cpu:
            return "stop_whisper"
        return "cpu" if lang in dual_langs else "stop_lang_cpu"  # 只做 SUMMARY_DUAL_LANGS
    return "hailo" if lang in alt_langs else "stop_lang"         # SenseVoice／Qwen3-ASR 不用 NPU、LLM 常駐


@pytest.mark.parametrize("whisper_cpu", [False, True])
@pytest.mark.parametrize("alt_langs,dual_langs", [({"zh"}, {"zh"}), ({"zh", "en"}, {"zh"}), ({"zh"}, {"zh", "en"}), (set(), set())],
                         ids=["default", "alt-en", "dual-en", "none"])
def test_premap_alt_route_all_combinations(monkeypatch, whisper_cpu, alt_langs, dual_langs):
    monkeypatch.setattr(mm, "SUMMARY_PREMAP_WHISPER_CPU", whisper_cpu)
    monkeypatch.setattr(mm, "SUMMARY_PREMAP_ALT_LANGS", frozenset(alt_langs))
    monkeypatch.setattr(mm, "SUMMARY_DUAL_LANGS", frozenset(dual_langs))
    bad = []
    for engine in ENGINES:
        for lang in LANGS:
            for cpu_now in (False, True):
                for released in (False, True):
                    got = mm.premap_alt_route(engine, released, lang, cpu_now)
                    want = _doc_route(engine, released, lang, cpu_now, whisper_cpu, alt_langs, dual_langs)
                    if got != want:
                        bad.append((engine, lang, cpu_now, released, got, want))
                    assert got in ("wait", "hailo", "cpu", "stop_whisper", "stop_lang", "stop_lang_cpu")
    assert not bad, bad
    assert all(mm.premap_alt_lang_ok(l) == (l in alt_langs) for l in LANGS)


def test_premap_alt_route_never_sends_hailo_while_whisper_needs_npu(monkeypatch):
    """輪流模式：這場用 Whisper (或 LLM 已經卸了、已經改用 CPU) 時不會回 hailo (會把 LLM 載回 NPU，Whisper 開不了)。"""
    for whisper_cpu in (False, True):
        monkeypatch.setattr(mm, "SUMMARY_PREMAP_WHISPER_CPU", whisper_cpu)
        for engine in ENGINES[1:]:
            for lang in LANGS:
                for cpu_now in (False, True):
                    for released in (False, True):
                        if engine == "whisper" or cpu_now or released:
                            assert mm.premap_alt_route(engine, released, lang, cpu_now) != "hailo"
