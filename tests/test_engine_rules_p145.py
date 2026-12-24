"""P145（2026-12-10 localnote@mac）：即時稿＋高精度稿的引擎選擇規則，全組合測試。只加測試，不改產品程式。
組合：即時稿引擎 4 種 × 高精度稿引擎 4 種＋off × 語音語系 10 × 高精度稿語系 follow＋10 × 收音 null／usb／bluez／file
      × SenseVoice 裝了沒 × Qwen3-ASR 裝了沒 × PI5_LIVE_SV_ON_BT 0／1。
規則的來源：
  - 即時稿：meeting_minutes.py:1450 live_engine_for → :1476 live_asr_engine (sv_available／qwen_available 只看預期的那個引擎)。
  - 高精度稿：refine_transcript.refine() (refine_transcript.py:1572–1597、1620–1622；transcribe 的 force_whisper 在 :1005–1006) 決定語系、引擎和 transcribe 拿到的即時稿文字；
    這裡照那幾行重演 (refine() 本身要 sherpa-onnx 和母帶，Mac 上跑不了)，並用原始碼檢查確認那幾行還在。
  - off：POST /api/refine 回 409 的判斷是 refine_transcript.load_refine_enabled (main._start_refine)。
找到的矛盾標 xfail(strict=True)，見 mac_reports/P145-localnote-engine-rules.md。
環境變數：PI5_LIVE_SV_ON_BT 在 voice_pipeline 載入時就讀進 LIVE_SV_ON_BT，這裡一律明確傳 sv_on_bt；
PI5_REFINE_ASR_ENGINE／PI5_REFINE_ASR_LANGUAGE 執行時讀，用 monkeypatch.delenv 清掉；設定檔一律在 tmp_path。
"""
import ast
import itertools
import json
import os
import sys
import types

import pytest

sys.modules.setdefault("config", types.SimpleNamespace(WHISPER_MODEL_SIZE="small", WHISPER_DEVICE="cpu", WHISPER_COMPUTE_TYPE="int8",
                                                       DEFAULT_TTS_VOICE="zh-TW-HsiaoChenNeural", DATA_DIR="/nonexistent-p145"))
import asr_language as al  # noqa: E402
import qwen_worker as qw  # noqa: E402
import refine_transcript as rt  # noqa: E402
import voice_pipeline as vp  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
CD = os.path.join(HERE, "..", "code_dispatcher")

LIVE_PREFS = vp.LIVE_ASR_CHOICES                                    # whisper、sensevoice、qwen06、qwen17
REFINE_PREFS = rt.REFINE_ASR_CHOICES + (rt.REFINE_ASR_OFF,)          # 再加 off
LANGS = al.ASR_LANG_CHOICES
REFINE_LANGS = rt.REFINE_LANG_CHOICES                               # follow＋各語系
SOURCES = {"null": "ln_null_sink.monitor", "usb": "alsa_input.usb-GS3_Speaker-00.mono-fallback",
           "bluez": "bluez_input.AA_BB_CC_DD_EE_FF.1", "file": "file:/nonexistent-p145/meeting.wav"}
BOOLS = (True, False)
QWEN = ("qwen06", "qwen17")
SV_LANGS = frozenset({"auto", "zh", "yue", "en", "ja", "ko"})       # SenseVoiceSmall 認得的 (文件：CLAUDE.md 重點十二、README)
WHISPER_CODES = {"zh", "en", "ja", "ko", "fr", "es", "pt", "it", "de", "id", "ar"}     # Hailo Whisper 實際收到的語言碼 (auto → None)


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch, tmp_path):
    for k in ("PI5_LIVE_SV_ON_BT", rt.REFINE_ASR_ENV, rt.REFINE_LANG_ENV):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(rt, "refine_asr_path", lambda: str(tmp_path / "data" / "refine_asr.json"))


def _src(name):
    with open(os.path.join(CD, name), encoding="utf-8") as f:
        return f.read()


# ======================= 重演：一場錄音的即時稿引擎 =======================
def live_session(pref, lang, source, sv_avail, qwen_avail, sv_on_bt):
    """meeting_minutes.py:1450、1476–1479 的順序。回 (預期的引擎, 實際用的引擎)。"""
    expected = al.live_engine_for(pref, lang)
    eng = vp.live_asr_engine(expected, source, sv_on_bt=sv_on_bt,
                             sv_available=expected != "sensevoice" or sv_avail,
                             qwen_available=not qw.is_qwen(expected) or qwen_avail)
    return expected, eng


def live_text_for(live_eng):
    """這場存下的即時稿文字檔 (.live_whisper.json)：Whisper 的片沒有 eng、Qwen3-ASR 的片有 eng；SenseVoice 存 .live_asr.json (None)。"""
    if live_eng == "sensevoice":
        return None
    s = {"s": 0, "n": 16000, "wtext": "x"}
    return [dict(s, eng=live_eng)] if live_eng in QWEN else [s]


def refine_session(live_eng, rec_lang, pref, lang_pref, qwen_avail):
    """refine_transcript.py:1572–1597、1620–1622；transcribe 的 force_whisper 在 :1005–1006 的順序 (ASR_SEGMENTATION＝pause、LIVE_ASR_REUSE 開)。
    回 dict：asr_lang、lang_changed、engine、note、text (每片文字從哪來：(來源, 語系))。"""
    live_sv = live_eng == "sensevoice"                                   # 有 .live_asr.json
    whisper_live = None if live_sv else live_text_for(live_eng)
    asr_lang = rt.refine_language(rec_lang, lang_pref)
    lang_changed = asr_lang != rec_lang
    if lang_changed:
        live_sv = False
        if asr_lang in ("auto", "zh", "yue", "en", "ja", "ko"):
            whisper_live = None
    qwen_reason = None if (pref not in QWEN or qwen_avail) else "沒裝"
    engine, note = rt.resolve_refine_engine(pref, None if lang_changed else whisper_live, qwen_reason)
    tw_live = None if lang_changed and engine != "sensevoice" else whisper_live   # transcribe(whisper_live=…)
    if engine in QWEN:
        same = rt.live_text_engine(None if lang_changed else whisper_live) == engine
        text = ("live:" + engine, rec_lang) if same else (engine, asr_lang)
    elif engine == "whisper":
        text = ("live:whisper", rec_lang)
    elif asr_lang in SV_LANGS:
        text = ("sensevoice", asr_lang)
    elif tw_live:                                                        # force_whisper：每片用即時稿文字
        text = ("live:" + rt.live_text_engine(tw_live), rec_lang)
    else:
        text = ("sensevoice", "auto")                                    # SenseVoice 照 ASR_LANGUAGE (auto) 辨識不支援的語系
    return {"asr_lang": asr_lang, "lang_changed": lang_changed, "engine": engine, "note": note, "text": text}


def all_live():
    return itertools.product(LIVE_PREFS, LANGS, SOURCES, BOOLS, BOOLS, BOOLS)


def all_refine():
    """高精度稿要看的維度：這場即時稿實際用的引擎 (由即時稿全組合得出)、語音語系、高精度稿引擎／語系、Qwen 裝了沒。"""
    seen = set()
    for pref, lang, src, sv, qwen, bt in all_live():
        live = live_session(pref, lang, SOURCES[src], sv, qwen, bt)[1]
        for rpref, rlang in itertools.product(rt.REFINE_ASR_CHOICES, REFINE_LANGS):
            key = (live, lang, rpref, rlang, qwen)
            if key not in seen:
                seen.add(key)
                yield key


# ======================= 即時稿 =======================
def test_live_combination_count():
    assert len(list(all_live())) == 4 * 13 * 4 * 8 == 1664       # 12-24 加葡、義、德


def test_live_engine_always_allowed_and_supports_language():
    bad = []
    for pref, lang, src, sv, qwen, bt in all_live():
        exp, eng = live_session(pref, lang, SOURCES[src], sv, qwen, bt)
        if eng not in LIVE_PREFS or not al.engine_supports(eng, lang) or (eng == "sensevoice" and lang not in SV_LANGS):
            bad.append((pref, lang, src, sv, qwen, bt, eng))
        if exp not in LIVE_PREFS or not al.engine_supports(exp, lang):
            bad.append(("expected", pref, lang, exp))
    assert not bad, bad[:10]


def test_live_only_fallback_is_whisper():
    """沒照依語系決定的引擎 (al.live_engine_for：網頁選的，選 SenseVoice＋韓／法西阿時是表上的) 時，一定是 Whisper
    (不會從 Qwen 換到 SenseVoice 之類)。"""
    bad = [(p, l, s, sv, q, bt, e) for p, l, s, sv, q, bt in all_live()
           for e in [live_session(p, l, SOURCES[s], sv, q, bt)[1]] if e not in (al.live_engine_for(p, l), "whisper")]
    assert not bad, bad[:10]


def test_live_not_installed_falls_back_to_whisper():
    bad = []
    for pref, lang, src, sv, qwen, bt in all_live():
        eng = live_session(pref, lang, SOURCES[src], sv, qwen, bt)[1]
        want = al.live_engine_for(pref, lang)
        if (want == "sensevoice" and not sv) or (want in QWEN and not qwen):
            if eng != "whisper":
                bad.append((pref, lang, src, sv, qwen, bt, eng))
    assert not bad, bad[:10]


def test_live_keeps_choice_when_possible():
    """依語系決定的引擎 (al.live_engine_for) 這台裝了、不是「SenseVoice＋藍牙＋PI5_LIVE_SV_ON_BT=0」→ 用它。"""
    bad = []
    for pref, lang, src, sv, qwen, bt in all_live():
        eng = live_session(pref, lang, SOURCES[src], sv, qwen, bt)[1]
        want = al.live_engine_for(pref, lang)
        ok = not (want == "sensevoice" and not sv) and not (want in QWEN and not qwen) \
            and not (want == "sensevoice" and src == "bluez" and not bt)
        if ok and eng != want:
            bad.append((pref, lang, src, sv, qwen, bt, eng))
    assert not bad, bad[:10]


def test_live_sv_on_bt_only_matters_for_sensevoice_on_bluetooth():
    bad = []
    for pref, lang, src, sv, qwen in itertools.product(LIVE_PREFS, LANGS, SOURCES, BOOLS, BOOLS):
        on = live_session(pref, lang, SOURCES[src], sv, qwen, True)[1]
        off = live_session(pref, lang, SOURCES[src], sv, qwen, False)[1]
        if on != off and not (src == "bluez" and on == "sensevoice" and off == "whisper"):
            bad.append((pref, lang, src, sv, qwen, on, off))
    assert not bad, bad[:10]


def test_live_sensevoice_on_bluetooth_with_sv_on_bt_off_is_whisper():
    """PI5_LIVE_SV_ON_BT=0：SenseVoice＋藍牙改 Whisper；其他收音、其他引擎不受影響 (上一項)。
    選 SenseVoice＋法西阿 (依語系預設是 Qwen0.6B) 不是 SenseVoice，這個開關不管：裝了 Qwen 就用 Qwen，沒裝才 Whisper。"""
    bad = []
    for lang, sv, qwen in itertools.product(LANGS, BOOLS, BOOLS):
        eng = live_session("sensevoice", lang, SOURCES["bluez"], sv, qwen, False)[1]
        want = al.live_engine_for("sensevoice", lang)
        if eng != (want if (want in QWEN and qwen) else "whisper"):
            bad.append((lang, sv, qwen, eng))
        on = live_session("sensevoice", lang, SOURCES["bluez"], sv, qwen, True)[1]
        if sv and want == "sensevoice" and on != "sensevoice":
            bad.append(("on", lang, sv, qwen, on))
    assert not bad, bad[:10]


@pytest.mark.parametrize("pref", LIVE_PREFS)
def test_live_without_source_is_whisper(pref):
    assert vp.live_asr_engine(pref, "", sv_on_bt=True) == "whisper"


@pytest.mark.parametrize("lang", LANGS)
def test_language_codes_each_engine_receives(lang):
    """Whisper 收到的語言碼都是它認得的 (auto → None；ms → id、yue → zh)；SenseVoice 拿到的就是語系本身；Qwen 拿到語言名稱。"""
    w = al.whisper_language(lang)
    assert (w is None) if lang == "auto" else (w in WHISPER_CODES and w == al.WHISPER_DECODE_AS.get(lang, lang))
    if al.sv_supported(lang):
        assert al.sv_language(lang) == lang
    assert bool(qw.language_name(lang)) == (lang != "auto")


def test_decode_as_targets_are_real_choices():
    assert set(al.WHISPER_DECODE_AS) <= set(LANGS) and set(al.WHISPER_DECODE_AS.values()) <= WHISPER_CODES


def test_sv_supported_matches_documented_set():
    """文件 (CLAUDE.md 重點十二、tools/qwen_asr/README.md:42)：SenseVoice 只認得中／英／粵／日／韓 (＋自動)。"""
    assert {l for l in LANGS if al.sv_supported(l)} == SV_LANGS
    assert {l for l in LANGS if not al.engine_supports("sensevoice", l)} == {"fr", "es", "pt", "it", "de", "ms", "ar"}
    assert all(al.engine_supports(e, l) for e in ("whisper",) + QWEN for l in LANGS)


def test_live_session_mirrors_meeting_minutes():
    src = _src("meeting_minutes.py")
    assert "live_expected = live_engine_for(live_asr_pref, asr_lang)" in src
    # 12-10 af4598c：可用性改在 check_engine_ok() 算一次，藍牙切片長度 (live_chunk_sec_bt) 和選引擎共用同一份
    assert "live_asr_engine(live_expected, rec_stats[\"source\"], sv_available=ok[\"sv\"], qwen_available=ok[\"qwen\"])" in src
    assert "engine_ok[\"sv\"] = live_expected != \"sensevoice\" or refine_transcript.check_available() is None" in src
    assert "engine_ok[\"qwen\"] = not qwen_worker.is_qwen(live_expected) or qwen_worker.check_available(live_expected) is None" in src


# ======================= 高精度稿 =======================
def test_refine_combination_count():
    n = len(list(all_refine()))
    assert 0 < n <= 4 * 13 * 4 * 14 * 2


def test_refine_engine_always_allowed():
    bad = [k for k in all_refine() if refine_session(*k)["engine"] not in rt.REFINE_ASR_CHOICES]
    assert not bad, bad[:10]


@pytest.mark.parametrize("rec", LANGS)
def test_follow_equals_recording_language(rec):
    assert rt.refine_language(rec, rt.REFINE_LANG_FOLLOW) == rec
    assert rt.refine_language(rec, "nonsense") == rec
    for l in LANGS:
        assert rt.refine_language(rec, l) == l


def test_refine_not_installed_qwen_falls_back():
    """高精度稿選的 Qwen3-ASR 沒裝：即時稿是同一個模型、語系沒另外指定 → 沿用；否則 SenseVoice (README:44，不是 Whisper：錄完不重跑 NPU)。"""
    bad = []
    for live, lang, rpref, rlang, qwen in all_refine():
        if rpref in QWEN and not qwen:
            r = refine_session(live, lang, rpref, rlang, qwen)
            want = rpref if (live == rpref and not r["lang_changed"]) else "sensevoice"
            if r["engine"] != want:
                bad.append((live, lang, rpref, rlang, r["engine"]))
    assert not bad, bad[:10]


def test_refine_whisper_only_when_live_was_whisper():
    bad = []
    for live, lang, rpref, rlang, qwen in all_refine():
        r = refine_session(live, lang, rpref, rlang, qwen)
        if (r["engine"] == "whisper") != (rpref == "whisper" and live == "whisper" and not r["lang_changed"]):
            bad.append((live, lang, rpref, rlang, r["engine"]))
    assert not bad, bad[:10]


def _text_ok(r):
    """每片文字的來源認得高精度稿的語系，而且是照這個語系辨識出來的。"""
    src, lang = r["text"]
    eng = src.split(":")[-1]
    if src.startswith("live:") and eng != "sensevoice" and lang == "auto":
        return True              # 錄音時自動偵測的 Whisper／Qwen 文字：講什麼語言就是什麼語言，不算錯
    return lang == r["asr_lang"] and al.engine_supports(eng, r["asr_lang"])


def _known_gap(r):
    """反例類 (見報告)：高精度稿語系另外指定成 SenseVoice 不支援的語系，引擎落到 SenseVoice。"""
    return r["lang_changed"] and r["asr_lang"] not in SV_LANGS and r["engine"] == "sensevoice"


def test_refine_text_source_supports_language_outside_known_gap():
    bad = []
    for k in all_refine():
        r = refine_session(*k)
        if not _known_gap(r) and not _text_ok(r):
            bad.append((k, r["engine"], r["text"]))
    assert not bad, bad[:10]


@pytest.mark.xfail(strict=True, reason="P145 矛盾 1：高精度稿語系另外指定成 fr／es／ms／ar、引擎不是可用的 Qwen 時，resolve_refine_engine (不看語系) 回 sensevoice："
                                       "即時稿是 SenseVoice → SenseVoice 用 auto 辨識不支援的語系；即時稿是 Whisper／Qwen → 沿用錄音時另一個語系的文字")
def test_refine_text_source_supports_language_in_known_gap():
    bad = []
    for k in all_refine():
        r = refine_session(*k)
        if _known_gap(r) and not _text_ok(r):
            bad.append((k, r["text"]))
    assert not bad, f"{len(bad)} 組，例 {bad[:3]}"


def test_refine_session_mirrors_refine():
    src = _src("refine_transcript.py")
    for line in ('asr_lang = refine_language(rec_lang, load_refine_asr_language() if ASR_SEGMENTATION == "pause" else REFINE_LANG_FOLLOW)',
                 "lang_changed = asr_lang != rec_lang",
                 'if asr_lang in ("auto", "zh", "yue", "en", "ja", "ko"):',
                 "engine, note = resolve_refine_engine(pref, None if lang_changed else whisper_live, qwen_reason)",
                 'whisper_live=None if lang_changed and engine != "sensevoice" else whisper_live,',
                 'force_whisper = language not in ("", "auto", "zh", "yue", "en", "ja", "ko")'):
        assert line in src, line


# ======================= off =======================
@pytest.mark.parametrize("engine", rt.REFINE_ASR_CHOICES)
@pytest.mark.parametrize("lang", REFINE_LANGS)
def test_off_means_refine_does_not_run(engine, lang, monkeypatch):
    rt.save_refine_asr_preference(engine, lang)
    assert rt.load_refine_enabled() and rt.load_refine_asr_setting() == engine
    assert rt.save_refine_asr_preference(rt.REFINE_ASR_OFF) == rt.REFINE_ASR_OFF
    assert not rt.load_refine_enabled()                                  # main._start_refine → 409
    assert rt.load_refine_asr_setting() == rt.REFINE_ASR_OFF
    assert rt.load_refine_asr_preference() == engine                    # 引擎留著上次選的
    assert rt.load_refine_asr_language() == lang                        # 語系照舊
    monkeypatch.setenv(rt.REFINE_ASR_ENV, "qwen06")                     # 子行程的環境變數不會把關閉打開
    assert not rt.load_refine_enabled() and rt.load_refine_asr_setting() == rt.REFINE_ASR_OFF
    monkeypatch.delenv(rt.REFINE_ASR_ENV)
    rt.save_refine_asr_preference(None, "fr")                           # 只改語系：開關照舊
    assert not rt.load_refine_enabled()
    rt.save_refine_asr_preference(engine)                               # 再選引擎＝打開
    assert rt.load_refine_enabled() and rt.load_refine_asr_setting() == engine


def test_no_settings_file_means_enabled_default(tmp_path):
    assert rt.load_refine_enabled() and rt.load_refine_asr_setting() == rt.REFINE_ASR_DEFAULT
    assert rt.load_refine_asr_language() == rt.REFINE_LANG_FOLLOW


def test_main_start_refine_checks_enabled_before_running():
    """main._start_refine：忙碌 409 → 正在跑 409 → 關閉 409 (load_refine_enabled) → 不可用 503；不 import main (只讀原始碼)。"""
    tree = ast.parse(_src("main.py"))
    fn = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "_start_refine")
    body = ast.get_source_segment(_src("main.py"), fn)
    i_off = body.index("if not refine_transcript.load_refine_enabled():")
    assert "status_code=409, detail=REFINE_OFF_DETAIL" in body[i_off:i_off + 160]
    assert i_off < body.index("refine_transcript.check_available()")


# ======================= 沿用即時稿、但這台的 Qwen3-ASR 不能用 =======================
def test_refine_reuse_when_qwen_unavailable_does_not_call_worker(monkeypatch):
    """P145 矛盾 2 (P148 修)：resolve_refine_engine 在 Qwen3-ASR 不能用、即時稿是同一個模型時回「整份沿用」；
    即時稿沒有文字的片 (尾端逾時沒轉完等) 留空，不叫 qwen_worker (原本 RuntimeError、整份高精度稿失敗)。"""
    import numpy as np
    monkeypatch.setattr(qw, "check_available", lambda engine: "測試：這台沒裝")      # 也保證不會真的啟動常駐程式
    engine, note = rt.resolve_refine_engine("qwen06", [{"s": 0, "n": 16000, "wtext": "x", "eng": "qwen06"}], "測試：這台沒裝")
    assert (engine, note) == ("qwen06", "")
    samples = (0.1 * np.random.default_rng(0).standard_normal(16000 * 3)).astype(np.float32)
    live = [{"s": 0, "n": 16000, "wtext": "第一片", "eng": "qwen06"}, {"s": 16000, "n": 32000, "eng": "qwen06"}]   # 第二片沒有文字
    out = rt.decode_alt_engine(samples, engine, live, "zh")
    assert [t for _a, _b, t, *_ in out] == ["第一片"]                                 # 沒文字的片留空 (同 Whisper 沿用，P148 修)
