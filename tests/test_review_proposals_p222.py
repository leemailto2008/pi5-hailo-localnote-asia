"""P222 (localnote@mac，PC 編號 P220，2026-12-19)：三個等 Andrew 選的提案分支交叉審的重現測試 (只報不修)。

三案各自套在 2d6efc1 上審 (不疊)；這個檔案放在沒套 patch 的分支上時，各節 skip。判斷「有沒有套」用的符號：
- 第 B 節 (b_engdef 098f627，依語系的即時稿預設引擎)：asr_language.SV_LANG_ENGINE 存在
- 第 C 節 (c_p145a p145-a-ready4，高精度稿另外指定 fr／es／ms／ar 時改 Qwen3-ASR)：refine_transcript.resolve_unsupported_language 存在
- 第 D 節 (d_p145b f2c6bd8，設定時擋 400)：refine_transcript.refine_combo_problem 存在

「預期」都在這個檔案裡獨立寫 (提案文件 engine_default_proposal.md 的表、CLAUDE.md 重點十一總表、P145 的「亂碼」定義)，
不 import 產品的 SV_LANG_ENGINE／LIVE_CHUNK_LANGS_* 當預期。會失敗的 (產品和提案文件、自己的 docstring 或 P145 的目標不一致) 寫 strict xfail。

假 config：照 P201，module fixture 裡 monkeypatch.setitem(sys.modules, "config", …)，DATA_DIR 指到 tmp；設定檔路徑另外
monkeypatch 到 tmp_path。D 節與網頁比對要 import main (同 test_lifespan_p202)；import main 會在 code_dispatcher/ 下建 audio_cache/
(main 模組本身的行為)，所以只在 patch 套上後 (複本裡) 才 import。網頁 (ui.html renderLiveAsr) 用 node 跑：寫成 tmp_path 裡的 .js
檔再 `node 檔案`，不用 -e；沒有 node 就 skip。不用 NPU、不開音訊裝置、不呼叫 git、不連網路。
未在 Windows／Pi 驗證；未用真實資料驗證 (只有名稱字串、tmp 目錄裡自己寫的設定檔與假的即時稿切片)。
"""
import asyncio
import importlib
import itertools
import json
import os
import re
import shutil
import subprocess
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

LANGS = ("auto", "zh", "yue", "en", "ja", "ko", "fr", "es", "ms", "ar")
PREFS = ("sensevoice", "whisper", "qwen06", "qwen17")
QWEN = ("qwen06", "qwen17")
SV_LANGS = ("auto", "zh", "yue", "en", "ja", "ko")          # SenseVoice 認得的語系 (重點十二)
SRC = {"null": "ln_null_sink.monitor", "file": "file:/nonexistent-p222/x.wav",
       "usb": "alsa_input.usb-GeneralPlus_USB_Audio_Device-00.mono-fallback", "bt": "bluez_input.A0_D1_2A_42_12_34.0"}
KIND = {"null": "digital", "file": "digital", "usb": "usb", "bt": "bt"}
MODEL = {"M": "Whisper-Medium.hef", "S": "Whisper-Small.hef"}
BOOLS = (False, True)

# 提案文件 engine_default_proposal.md 的「建議」欄 (選 SenseVoice 時)；auto 不在表上＝照舊 SenseVoice
PROPOSAL = {"zh": "sensevoice", "en": "sensevoice", "ja": "sensevoice", "yue": "sensevoice",
            "ko": "whisper", "fr": "qwen06", "es": "qwen06", "ar": "qwen06", "ms": "whisper"}

# CLAUDE.md 重點十一 Whisper-Medium 即時切片總表 (逐格抄；auto 跟 zh)
DOC_TABLE = {
    "digital": {"3-7": {"yue", "ko", "es", "ms", "ar"}, "split": {"zh", "auto", "ja", "fr"}, "nosplit": {"en"}},
    "usb": {"3-7": {"zh", "auto", "en", "es"}, "split": {"yue", "ja", "ko", "fr", "ms", "ar"}, "nosplit": set()},
    "bt": {"3-7": {"zh", "auto", "yue", "ja", "ko", "ar"}, "split": set(), "nosplit": {"en", "fr", "es", "ms"}},
}

_PINNED_ENV = ("PI5_FIRST_SLICE_MAX_S", "PI5_LIVE_CHUNK_SEC_MEDIUM", "PI5_WHISPER_SPLIT_SEC", "PI5_WHISPER_SPLIT_WINDOW",
               "PI5_WHISPER_VAD", "PI5_LIVE_SV_ON_BT")
_ENV_SET = [k for k in _PINNED_ENV if os.environ.get(k, "").strip()]
if _ENV_SET:
    pytest.skip(f"切片表比的是預設值，環境有設 {', '.join(_ENV_SET)}", allow_module_level=True)


# ---- 環境與假模組 ----
@pytest.fixture(autouse=True)
def _clear_pi5_env(monkeypatch):
    for k in list(os.environ):
        if k.startswith("PI5_"):
            monkeypatch.delenv(k, raising=False)


def _fake_config(data_dir):
    return types.SimpleNamespace(WHISPER_MODEL_SIZE="small", WHISPER_DEVICE="cpu", WHISPER_COMPUTE_TYPE="int8",
                                 DEFAULT_TTS_VOICE="zh-TW-HsiaoChenNeural", DATA_DIR=str(data_dir))


@pytest.fixture(scope="module")
def m(tmp_path_factory):
    """整個模組共用：PI5_* 清掉、config 換假的 (DATA_DIR＝tmp)。模組照 sys.modules 現有的用 (main 也拿同一份，monkeypatch 才打得到)。"""
    data_dir = tmp_path_factory.mktemp("p222_data")
    with pytest.MonkeyPatch.context() as mp:
        for k in list(os.environ):
            if k.startswith("PI5_"):
                mp.delenv(k, raising=False)
        mp.setitem(sys.modules, "config", _fake_config(data_dir))
        mp.syspath_prepend(str(ROOT / "code_dispatcher"))
        al = importlib.import_module("asr_language")
        vp = importlib.import_module("voice_pipeline")
        rt = importlib.import_module("refine_transcript")
        qw = importlib.import_module("qwen_worker")
        from hailo_whisper import engine as he
        yield types.SimpleNamespace(al=al, vp=vp, rt=rt, qw=qw, he=he, data_dir=data_dir)


@pytest.fixture
def b(m):
    if not hasattr(m.al, "SV_LANG_ENGINE"):
        pytest.skip("沒套 b_engdef (098f627)：asr_language.SV_LANG_ENGINE 不存在")
    return m


@pytest.fixture
def c(m):
    if not hasattr(m.rt, "resolve_unsupported_language"):
        pytest.skip("沒套 c_p145a (p145-a-ready4)：refine_transcript.resolve_unsupported_language 不存在")
    return m


@pytest.fixture
def d(m):
    if not hasattr(m.rt, "refine_combo_problem"):
        pytest.skip("沒套 d_p145b (f2c6bd8)：refine_transcript.refine_combo_problem 不存在")
    return m


def _main(monkeypatch, m):
    """import main (只在 patch 套上後呼叫)。config 已是假的 (m fixture)。"""
    if "main" not in sys.modules:
        monkeypatch.setitem(sys.modules, "config", sys.modules.get("config") or _fake_config(m.data_dir))
    return importlib.import_module("main")


# ---- 即時稿：照 meeting_minutes 1511–1560 行的流程算一格 ----
def live_cell(m, pref, lang, src_key, model_key="M", sv_inst=True, q06=True, q17=True, sv_on_bt=True):
    al, vp, he = m.al, m.vp, m.he
    src, model = SRC[src_key], MODEL[model_key]
    expected = al.live_engine_for(pref, lang)
    sv_ok = expected != "sensevoice" or sv_inst                                    # check_engine_ok：只看選到的那種
    qwen_ok = expected not in QWEN or {"qwen06": q06, "qwen17": q17}[expected]
    eng = vp.live_asr_engine(expected, src, sv_on_bt=sv_on_bt, sv_available=sv_ok, qwen_available=qwen_ok)
    if src.startswith("bluez"):
        chunk = vp.live_chunk_sec_bt(expected, model, lang, sv_on_bt=sv_on_bt, sv_available=sv_ok, qwen_available=qwen_ok)
    elif vp.is_usb_source(src):
        chunk = vp.live_chunk_sec_usb(expected, model, lang, sv_available=sv_ok, qwen_available=qwen_ok)
    else:
        chunk = vp.live_chunk_sec_digital(expected, model, lang, sv_available=sv_ok, qwen_available=qwen_ok)
    split = None
    if eng == "whisper":
        ov = vp.live_split_override(src, eng, model, lang)
        split = ov if ov is not None else he.whisper_split_sec(model, al.whisper_language(lang))
    return {"engine": eng, "bounds": vp.slice_bounds(chunk), "first": vp.slice_bounds(chunk, first=True), "split": split}


def doc_whisper_m(kind, lang):
    """重點十一總表：回 (之後的切片範圍, 引擎切兩半門檻；3–7 s 片 ≤7 s 時門檻用不到記 'moot')。"""
    for col, langs in DOC_TABLE[kind].items():
        if lang in langs:
            return ((3.0, 7.0), "moot") if col == "3-7" else ((4.0, 9.5), 7.0 if col == "split" else 0.0)
    raise AssertionError((kind, lang))


# ============================ B：b_engdef (098f627) 依語系的即時稿預設引擎 ============================
def test_b_table_matches_proposal(b):
    """提案文件的建議欄：選 SenseVoice 時 韓→Whisper、法西阿→Qwen0.6B，中英日粵馬來 (與 auto) 照舊；其他引擎照選的。"""
    bad = []
    for lang in LANGS:
        got = b.al.live_engine_for("sensevoice", lang)
        want = PROPOSAL.get(lang, "sensevoice")
        if got != want:
            bad.append(("sensevoice", lang, got, want))
        for pref in ("whisper", "qwen06", "qwen17"):
            if b.al.live_engine_for(pref, lang) != pref:
                bad.append((pref, lang, b.al.live_engine_for(pref, lang), pref))
    assert not bad, bad


B_LANGS = ("ko", "fr", "es", "ar")


@pytest.mark.parametrize("model_key", ["M", "S"])
@pytest.mark.parametrize("src_key", list(SRC))
@pytest.mark.parametrize("lang", B_LANGS)
def test_b_new_default_cells_equal_existing_rows(b, lang, src_key, model_key):
    """韓法西阿選 SenseVoice 的每一格 (這台裝不裝 SenseVoice／Qwen0.6B／Qwen1.7B × PI5_LIVE_SV_ON_BT)＝
    直接選表上引擎那一列 (裝了) 或直接選 Whisper 那一列 (表上是 Qwen 但沒裝)：引擎、切片長度、切兩半門檻都一樣 → 不會出現沒有的格。"""
    target = PROPOSAL[lang]
    bad = []
    for sv, q06, q17, bt in itertools.product(BOOLS, BOOLS, BOOLS, BOOLS):
        got = live_cell(b, "sensevoice", lang, src_key, model_key, sv, q06, q17, bt)
        ref_pref = target if (target == "whisper" or q06) else "whisper"
        ref = live_cell(b, ref_pref, lang, src_key, model_key, sv, q06, q17, bt)
        if got != ref:
            bad.append((sv, q06, q17, bt, got, ref_pref, ref))
    assert not bad, bad[:4]


@pytest.mark.parametrize("src_key", list(SRC))
@pytest.mark.parametrize("lang", B_LANGS)
def test_b_whisper_cells_in_doc_table(b, lang, src_key):
    """改用 Whisper 的格 (韓；法西阿沒裝 Qwen) 在重點十一總表裡有量過的那一格。"""
    want_bounds, want_split = doc_whisper_m(KIND[src_key], lang)
    for q06 in BOOLS:
        cell = live_cell(b, "sensevoice", lang, src_key, "M", True, q06, True, True)
        if cell["engine"] != "whisper":
            assert cell["engine"] == "qwen06" and cell["bounds"] == (4.0, 9.5) and cell["split"] is None
            continue
        split = "moot" if cell["bounds"][1] <= 7.0 and cell["first"][1] <= 7.0 and cell["split"] in (7.0, 0.0) else cell["split"]
        assert (cell["bounds"], split) == (want_bounds, want_split), (lang, src_key, q06, cell)


def test_b_sv_on_bt_off_interplay(b):
    """PC 已知 (commit 訊息)：PI5_LIVE_SV_ON_BT=0 只管 SenseVoice。選 SenseVoice＋法西阿＋藍牙＋關掉 → 裝了 Qwen0.6B 用 Qwen (原本 Whisper)；
    沒裝 → Whisper。韓文本來就是 Whisper。中英日粵照舊 Whisper。"""
    for lang in LANGS:
        for q06 in BOOLS:
            eng = live_cell(b, "sensevoice", lang, "bt", "M", True, q06, True, sv_on_bt=False)["engine"]
            want = "qwen06" if (PROPOSAL.get(lang) == "qwen06" and q06) else "whisper"
            assert eng == want, (lang, q06, eng)


@pytest.mark.parametrize("lang,src_key", [("fr", "bt"), ("es", "bt"), ("fr", "null"), ("ar", "usb")],
                         ids=["fr_bt", "es_bt", "fr_null", "ar_usb"])
def test_b_qwen_slice_fallback_uses_whisper_rules(b, monkeypatch, lang, src_key):
    """選 SenseVoice＋法西阿 → Qwen0.6B；某片失敗改 Whisper (_live_npu_fallback) 時切兩半門檻照 Whisper 的規則
    (P218 #1 在 78c0dc6 修好；b 讓這條路變成預設會走到的，這裡確認)。藍牙＋法西＝不切 (0)；數位法文＝None (引擎 7 s)；USB 阿拉伯＝None。"""
    import numpy as np
    calls = []
    monkeypatch.setitem(sys.modules, "stt_worker", types.SimpleNamespace(stt_worker=types.SimpleNamespace(
        transcribe=lambda audio, language=None, split_sec=None, **kw: calls.append(split_sec) or {"text": "x", "model": "M"})))
    monkeypatch.setenv("PI5_WHISPER_HEF", "/nonexistent-p222/" + MODEL["M"])
    src = SRC[src_key]
    eng = b.vp.live_asr_engine(b.al.live_engine_for("sensevoice", lang), src)
    assert eng == "qwen06"
    split = b.vp.live_split_override(src, eng, MODEL["M"], lang)
    b.vp._live_npu_fallback(np.zeros(16000, dtype=np.float32), "Qwen3-ASR-0.6B", None, lang, split, src)
    want = {("fr", "bt"): 0.0, ("es", "bt"): 0.0, ("fr", "null"): None, ("ar", "usb"): None}[(lang, src_key)]
    assert calls == [want]


def test_b_claude_md_rule_text(b):
    """重點十二的規則說明跟著改了 (文件和程式同一套)。"""
    text = (ROOT / "CLAUDE.md").read_text(encoding="utf-8-sig")
    assert "SV_LANG_ENGINE" in text and "韓 → Whisper、法西阿 → Qwen3-ASR-0.6B" in text


def test_b_refine_ko_no_longer_reuses_live_sensevoice(b, monkeypatch):
    """提醒 (讀碼)：選 SenseVoice＋韓文 → 即時稿改 Whisper，沒有即時 SenseVoice 切片 (.live_asr.json)；高精度稿預設 SenseVoice
    → 整份從母帶用 SenseVoice 重新辨識韓文 (原本沿用即時 SenseVoice 的切片)。韓文較準的 Whisper 文字只在即時稿，高精度稿不用。"""
    seen = _run_refine(b, monkeypatch, rec_lang="ko", live_eng="whisper", pref="sensevoice", rlang="follow", q06=True, q17=True)
    assert seen["engine"] == "sensevoice" and seen["live_slices"] is None and seen["language"] == "ko"


# ---- 網頁 renderLiveAsr (node) ----
_NODE = shutil.which("node")
_UI_FUNCS = ("asrEngineOpt", "asrEngineName", "asrEngineSupportsLang", "renderLiveAsr")
_JS_HEAD = r"""'use strict';
const fs = require('fs');
const REFINE_OFF = 'off';
const REFINE_OFF_OPTION = [{ value: REFINE_OFF, label: '關閉（只用即時逐字稿）' }];
let liveAsr = 'whisper', refineAsr = 'sensevoice', refineLang = 'follow', liveAsrCfg = null, asrLangSetting = null;
const notes = {};
let npuLive = null;
const els = { liveAsrSel: { dataset: {} }, refineAsrSel: { dataset: {} }, refineLangSel: { dataset: {}, disabled: false, value: '' } };
function $(id) { return els[id] || null; }
function fillAsrEngineSelect() {}
function setAsrNote(id, text) { notes[id] = text; }
function renderNpuInfo(npu, live) { npuLive = live; }
const document = { activeElement: null, dispatchEvent() {} };
class CustomEvent { constructor(n) { this.n = n; } }
"""
_JS_TAIL = r"""
const cases = JSON.parse(fs.readFileSync(process.argv[2], 'utf8').replace(/^﻿/, ''));
const out = [];
for (const c of cases) {
  asrLangSetting = c.lang; liveAsrCfg = null; npuLive = null;
  for (const k of Object.keys(notes)) delete notes[k];
  renderLiveAsr(c.cfg);
  out.push({ live: notes.liveAsrNote || '', refine: notes.refineAsrNote || '', name: npuLive ? npuLive.name : null,
             cpu: npuLive ? npuLive.cpu : null, probe: npuLive ? npuLive.probe : null, langDisabled: els.refineLangSel.disabled });
}
fs.writeFileSync(process.argv[3], JSON.stringify(out), 'utf8');
"""


def _extract_js(html, name):
    mm = re.search(r"^function " + name + r"\(.*?^}\n", html, re.S | re.M)
    assert mm, name
    return mm.group(0)


def run_ui(tmp_path, cases):
    """cases：[{cfg, lang}] → 每個 case 的提示與 renderNpuInfo 收到的 live (含實際引擎名稱)。"""
    if _NODE is None:
        pytest.skip("沒有 node")
    html = (ROOT / "code_dispatcher" / "ui.html").read_text(encoding="utf-8-sig")
    js = _JS_HEAD + "\n".join(_extract_js(html, n) for n in _UI_FUNCS) + _JS_TAIL
    jsf, inf, outf = tmp_path / "ui_p222.js", tmp_path / "cases.json", tmp_path / "out.json"
    with open(jsf, "w", encoding="utf-8", newline="\n") as f:
        f.write(js)
    with open(inf, "w", encoding="utf-8", newline="\n") as f:
        json.dump(cases, f, ensure_ascii=False)
    r = subprocess.run([_NODE, str(jsf), str(inf), str(outf)], capture_output=True, encoding="utf-8", errors="replace", timeout=120)
    assert r.returncode == 0, r.stderr[-2000:]
    with open(outf, encoding="utf-8-sig") as f:
        return json.load(f)


def make_cfg(m, monkeypatch, main, pref, sv_inst, q06, q17, sv_on_bt, refine_setting="sensevoice", refine_lang="follow", cfg_fn=None):
    """照後端 main._live_asr_config 的樣子產生網頁拿到的 cfg (這台裝了哪些用 monkeypatch 換掉檢查函式)。"""
    cfg_fn = cfg_fn or main._live_asr_config
    with monkeypatch.context() as mp:
        mp.setattr(m.vp, "load_live_asr_preference", lambda: pref)
        mp.setattr(m.vp, "LIVE_SV_ON_BT", sv_on_bt)
        mp.setattr(m.rt, "check_available", lambda: None if sv_inst else "沒裝 (P222 假)")
        mp.setattr(m.qw, "check_available", lambda e: None if {"qwen06": q06, "qwen17": q17}.get(e) else "沒裝 (P222 假)")
        mp.setattr(m.rt, "load_refine_asr_setting", lambda: refine_setting)
        mp.setattr(m.rt, "load_refine_asr_language", lambda: refine_lang)
        import npu_share
        mp.setattr(npu_share, "npu_models", lambda: {"whisper": "Whisper-Medium", "llm": "LLM", "mode": "alternate"})
        return json.loads(json.dumps(cfg_fn(), ensure_ascii=False))


def _name_to_engine(cfg, name):
    for e in cfg["engines"]:
        if re.sub(r"（.*?）$", "", e["label"]) == name:
            return e["value"]
    return name


def _live_combos():
    return list(itertools.product(PREFS, LANGS, BOOLS, BOOLS, BOOLS, BOOLS))


def test_b_ui_engine_matches_backend(b, monkeypatch, tmp_path):
    """網頁提示的「錄音改用 ○○」(renderNpuInfo 收到的實際引擎) 和後端選到的一樣：數位直送照 used；
    藍牙時網頁另外用「藍牙收音時改用 Hailo Whisper」提示 (只在沒有更優先的提示時出現)。全組合 4 引擎 × 10 語系 × 裝不裝 SV／Q06／Q17 × SV_ON_BT。"""
    main = _main(monkeypatch, b)
    combos = _live_combos()
    cases = [{"cfg": make_cfg(b, monkeypatch, main, p, sv, q06, q17, bt), "lang": lang} for p, lang, sv, q06, q17, bt in combos]
    res = run_ui(tmp_path, cases)
    bad = []
    for (p, lang, sv, q06, q17, bt), case, r in zip(combos, cases, res):
        used = _name_to_engine(case["cfg"], r["name"])
        be_null = live_cell(b, p, lang, "null", "M", sv, q06, q17, bt)["engine"]
        be_bt = live_cell(b, p, lang, "bt", "M", sv, q06, q17, bt)["engine"]
        ui_bt = "whisper" if r["live"] == "藍牙收音時改用 Hailo Whisper" else used
        if used != be_null or ui_bt != be_bt:
            bad.append((p, lang, sv, q06, q17, bt, used, be_null, ui_bt, be_bt, r["live"]))
    assert not bad, f"{len(bad)} 組，例 {bad[:5]}"


def test_b_ui_npu_resident_matches_backend(b, monkeypatch, tmp_path):
    """網頁「🧠 NPU 模型」標常駐 (live.cpu && !live.probe) 和後端 main._next_meeting_keeps_llm 一致 (docstring 寫兩邊條件相同)。"""
    main = _main(monkeypatch, b)
    combos = _live_combos()
    cases = [{"cfg": make_cfg(b, monkeypatch, main, p, sv, q06, q17, bt), "lang": lang} for p, lang, sv, q06, q17, bt in combos]
    res = run_ui(tmp_path, cases)
    bad = []
    import npu_share
    for (p, lang, sv, q06, q17, bt), r in zip(combos, res):
        with monkeypatch.context() as mp:
            mp.setattr(b.al, "load_asr_language", lambda: lang)
            mp.setattr(b.vp, "load_live_asr_preference", lambda: p)
            mp.setattr(b.rt, "check_available", lambda: None if sv else "沒裝")
            mp.setattr(b.qw, "check_available", lambda e: None if {"qwen06": q06, "qwen17": q17}.get(e) else "沒裝")
            mp.setattr(npu_share, "npu_models", lambda: {"whisper": "Whisper-Medium", "llm": "LLM", "mode": "alternate"})
            keeps = main._next_meeting_keeps_llm()
        if keeps != bool(r["cpu"] and not r["probe"]):
            bad.append((p, lang, sv, q06, q17, keeps, r["cpu"], r["probe"]))
    assert not bad, f"{len(bad)} 組，例 {bad[:5]}"


@pytest.mark.xfail(strict=True, reason="P222 B-1：選 SenseVoice＋法西阿、這台沒裝 Qwen3-ASR-0.6B 時，網頁提示寫「這個語音語系用 Hailo Whisper "
                                       "辨識較準（實測），錄音改用它」；提案表上法西阿 Whisper 每種收音都比 Qwen0.6B 差，Whisper 只是退路 "
                                       "(ui.html renderLiveAsr：langPick 時一律用 usedName 套「較準」，沒分出 pickOpt.unavailable)")
def test_b_ui_note_does_not_call_fallback_better(b, monkeypatch, tmp_path):
    main = _main(monkeypatch, b)
    cases = [{"cfg": make_cfg(b, monkeypatch, main, "sensevoice", True, False, q17, True), "lang": lang}
             for lang in ("fr", "es", "ar") for q17 in BOOLS]
    res = run_ui(tmp_path, cases)
    bad = [(cs["lang"], r["live"]) for cs, r in zip(cases, res) if "較準" in r["live"] and "Whisper" in r["live"]]
    assert not bad, bad


def test_b_live_config_has_table(b, monkeypatch):
    main = _main(monkeypatch, b)
    cfg = make_cfg(b, monkeypatch, main, "sensevoice", True, True, True, True)
    assert cfg["sv_lang_engine"] == {k: v for k, v in PROPOSAL.items() if v != "sensevoice" and k != "ms"}


# ============================ 高精度稿 refine() (C、D 共用) ============================
def _live_files(live_eng, n):
    """即時稿留下的檔：SenseVoice → .live_asr.json 切片；Whisper／Qwen → .live_whisper.json 文字 (Qwen 片上有 eng)。"""
    sv = [{"s": 0, "n": n, "src": "sv", "tokens": ["好"], "ts": [0.5], "text": "好"}]
    txt = [{"s": 0, "n": n, "wtext": "texte", **({"eng": live_eng} if live_eng in QWEN else {})}]
    return (sv, None) if live_eng == "sensevoice" else (None, txt)


def _run_refine(m, monkeypatch, rec_lang, live_eng, pref, rlang, q06, q17, use_env=True):
    """refine() 走到 transcribe 為止 (假 transcribe 記下參數後回 None＝當作被中止)；回 transcribe 拿到的參數＋out。"""
    import numpy as np
    seen = {}
    n = 16000 * 12

    def fake_transcribe(samples, should_stop=None, on_progress=None, live_slices=None, stats=None, whisper_live=None,
                        language="", engine="sensevoice"):
        seen.update(live_slices=live_slices, whisper_live=whisper_live, language=language, engine=engine)
        return None

    sv_live, txt_live = _live_files(live_eng, n)
    with monkeypatch.context() as mp:
        mp.setattr(m.rt, "check_available", lambda: None)
        mp.setattr(m.rt, "load_audio", lambda p: np.zeros(n, dtype=np.float32))
        mp.setattr(m.rt, "live_asr_language", lambda p: rec_lang)
        mp.setattr(m.rt, "transcribe", fake_transcribe)
        mp.setattr(m.rt, "load_live_asr", lambda path, nn, suffix=m.rt.LIVE_ASR_SUFFIX: sv_live if suffix == m.rt.LIVE_ASR_SUFFIX else txt_live)
        mp.setattr(m.qw, "check_available", lambda e: None if {"qwen06": q06, "qwen17": q17}.get(e) else "沒裝 (P222 假)")
        if use_env:
            mp.setenv(m.rt.REFINE_ASR_ENV, pref)
            mp.setenv(m.rt.REFINE_LANG_ENV, rlang)
        out = m.rt.refine("x.ogg")
    seen["out"] = out
    return seen


def garbage(seen):
    """P145 想消掉的結果：SenseVoice 辨識它不支援的語系 (沒有文字來源＝auto 亂碼)，或沿用錄音時另一個語系的即時稿文字。"""
    out = seen["out"]
    if seen.get("engine") != "sensevoice" or seen.get("language") in SV_LANGS:
        return False
    return seen.get("whisper_live") is None or out.get("asr_language") != out.get("asr_language_recorded")


REFINE_LANGS = ("follow",) + LANGS


def _refine_combos():
    """即時稿是 SenseVoice 的場次，錄音語系一定是 SenseVoice 認得的 (live_engine_for 會把 fr／es／ms／ar 換掉)，不可能的組合不列。"""
    return [k for k in itertools.product(LANGS, REFINE_LANGS, PREFS, PREFS, BOOLS, BOOLS)
            if not (k[3] == "sensevoice" and k[0] not in SV_LANGS)]


# ============================ C：c_p145a (p145-a-ready4) 自動改 Qwen3-ASR ============================
def test_c_no_garbage_any_combo(c, monkeypatch):
    """錄音時語系 × 高精度稿語系 (follow＋10) × 高精度稿引擎 × 即時稿引擎 × 這台裝 Qwen0.6B／1.7B (分開，P145 測試是兩個一起)：
    都不會落到「SenseVoice 辨識不支援的語系」。"""
    bad = []
    for rec, rl, pref, live, q06, q17 in _refine_combos():
        s = _run_refine(c, monkeypatch, rec, live, pref, rl, q06, q17)
        if garbage(s):
            bad.append((rec, rl, pref, live, q06, q17, s["engine"], s["language"]))
    assert not bad, f"{len(bad)} 組，例 {bad[:5]}"


def test_c_rules_per_combo(c, monkeypatch):
    """a 的規則逐組核對：①選了而且這台能用的 Qwen 一定照選的 (不會被換成另一個 Qwen)；②觸發 (另外指定 fr／es／ms／ar 而會落到 SenseVoice) 時
    有 1.7B 用 1.7B、只有 0.6B 用 0.6B、都沒有 → 語系改回錄音時、引擎和「沒另外指定」時一樣；③沒觸發的組合和 base 的流程一樣 (語系照指定)。"""
    bad = []
    for rec, rl, pref, live, q06, q17 in _refine_combos():
        s = _run_refine(c, monkeypatch, rec, live, pref, rl, q06, q17)
        avail = {"qwen06": q06, "qwen17": q17}
        asked = rec if rl == "follow" else rl
        if pref in QWEN and avail[pref]:
            ok = s["engine"] == pref and s["language"] == asked
        elif asked != rec and asked not in SV_LANGS and (s["out"].get("asr_engine_note") or "").startswith("SenseVoice 不支援"):
            if q17:
                ok = s["engine"] == "qwen17" and s["language"] == asked
            elif q06:
                ok = s["engine"] == "qwen06" and s["language"] == asked
            else:
                base = _run_refine(c, monkeypatch, rec, live, pref, "follow", q06, q17)
                ok = s["language"] == rec and s["engine"] == base["engine"] and s["whisper_live"] == base["whisper_live"]
        else:
            ok = s["language"] == asked
        if not ok:
            bad.append((rec, rl, pref, live, q06, q17, s["engine"], s["language"], s["out"].get("asr_engine_note")))
    assert not bad, f"{len(bad)} 組，例 {bad[:5]}"


def test_c_trigger_set_is_exactly_unsupported_and_changed(c, monkeypatch):
    """觸發條件只看 (高精度稿語系 ≠ 錄音時、且 SenseVoice 不支援、且會落到 SenseVoice)：follow、同語系、SenseVoice 認得的語系都不觸發。"""
    bad = []
    for rec, rl, pref, live, q06, q17 in _refine_combos():
        s = _run_refine(c, monkeypatch, rec, live, pref, rl, q06, q17)
        trig = (s["out"].get("asr_engine_note") or "").startswith("SenseVoice 不支援")
        asked = rec if rl == "follow" else rl
        if trig and (asked == rec or asked in SV_LANGS):
            bad.append((rec, rl, pref, live, q06, q17))
    assert not bad, bad[:5]


def test_c_ui_note_matches_backend(c, monkeypatch, tmp_path):
    """網頁高精度稿提示 (renderLiveAsr 的 noLangNote) 和後端 resolve_unsupported_language 實際的結果一致：
    提示「改用 Qwen3-ASR-○」⇔ 後端用那個 Qwen；提示「照錄音時的語系做」⇔ 後端語系改回錄音時。網頁的錄音時語系＝目前的語音語系設定。"""
    main = _main(monkeypatch, c)
    combos = list(itertools.product(("zh", "auto", "ko", "fr", "es"), ("follow", "zh", "ko", "fr", "es", "ms", "ar"),
                                    PREFS, PREFS, BOOLS, BOOLS))
    cases, backend = [], []
    for lang, rl, rpref, lpref, q06, q17 in combos:
        cfg = make_cfg(c, monkeypatch, main, lpref, True, q06, q17, True, refine_setting=rpref, refine_lang=rl)
        cases.append({"cfg": cfg, "lang": lang})
        live = live_cell(c, lpref, lang, "null", "M", True, q06, q17, True)["engine"]
        s = _run_refine(c, monkeypatch, lang, live, rpref, rl, q06, q17)
        note = s["out"].get("asr_engine_note") or ""
        backend.append("qwen17" if "改用 Qwen3-ASR-1.7B" in note else "qwen06" if "改用 Qwen3-ASR-0.6B" in note
                       else "back" if "改回錄音時" in note else "-")
    res = run_ui(tmp_path, cases)
    bad = []
    for k, cs, r, be in zip(combos, cases, res, backend):
        rn = r["refine"]
        ui = ("qwen17" if "改用 Qwen3-ASR-1.7B" in rn else "qwen06" if "改用 Qwen3-ASR-0.6B" in rn
              else "back" if "照錄音時的語系做" in rn else "-")
        if ui != be:
            bad.append((k, ui, be, rn))
    assert not bad, f"{len(bad)} 組，例 {bad[:5]}"


def test_c_unit_note_language_name(c):
    """說明文字直接寫語系代碼 (fr) 與錄音時的代碼；網頁另外有中文提示 (提醒：結果頁的 asr_engine_note 是代碼)。"""
    e, l, n = c.rt.resolve_unsupported_language("sensevoice", "", "ms", "zh", lambda q: "沒裝")
    assert (e, l) == ("sensevoice", "zh") and "ms" in n and "zh" in n


# ============================ D：d_p145b (f2c6bd8) 設定時擋 400 ============================
@pytest.fixture
def api(d, monkeypatch, tmp_path):
    main = _main(monkeypatch, d)
    p = tmp_path / "data" / "refine_asr.json"
    monkeypatch.setattr(d.rt, "refine_asr_path", lambda: str(p))
    unavailable = {}
    real_cfg = main._live_asr_config
    monkeypatch.setattr(main, "_engine_unavailable", lambda e: unavailable.get(e))
    monkeypatch.setattr(main, "_live_asr_config", lambda: {"refine_engine": d.rt.load_refine_asr_setting(),
                                                           "refine_language": d.rt.load_refine_asr_language()})
    monkeypatch.setattr(main.client_presence, "announce", lambda *a, **k: None)

    def post(**body):
        req = main.RefineAsrRequest(**body)
        try:
            return 200, asyncio.run(main.set_refine_asr_config(req, types.SimpleNamespace(headers={})))
        except main.HTTPException as e:
            return e.status_code, e.detail

    def stored():
        return d.rt.load_refine_asr_preference(), d.rt.load_refine_asr_language(), d.rt.load_refine_enabled()

    return types.SimpleNamespace(post=post, stored=stored, unavailable=unavailable, path=p, main=main, rt=d.rt, m=d, real_cfg=real_cfg)


SEQUENCES = {   # 每步 (POST body, 預期狀態碼)
    "lang_then_engine": [({"engine": "qwen06"}, 200), ({"language": "fr"}, 200), ({"engine": "sensevoice"}, 400),
                         ({"engine": "whisper"}, 400), ({"engine": "qwen17"}, 200)],
    "engine_then_lang": [({"engine": "sensevoice"}, 200), ({"language": "fr"}, 400), ({"language": "es"}, 400),
                         ({"engine": "whisper"}, 200), ({"language": "ar"}, 400), ({"language": "ko"}, 200)],
    "off_then_on": [({"engine": "qwen06"}, 200), ({"language": "ms"}, 200), ({"engine": "off"}, 200),
                    ({"engine": "sensevoice"}, 400), ({"engine": "whisper"}, 400), ({"engine": "qwen06"}, 200)],
    "off_with_language": [({"engine": "sensevoice"}, 200), ({"engine": "off", "language": "fr"}, 200),
                          ({"engine": "sensevoice"}, 400), ({"engine": "whisper"}, 400)],
    "both_at_once": [({"engine": "sensevoice", "language": "fr"}, 400), ({"engine": "qwen17", "language": "fr"}, 200)],
    "follow_back": [({"engine": "qwen06"}, 200), ({"language": "es"}, 200), ({"language": "follow"}, 200),
                    ({"engine": "sensevoice"}, 200)],
}


@pytest.mark.parametrize("name", list(SEQUENCES))
def test_d_sequences_never_store_blocked_combo(api, name):
    """先改語系再改引擎、先改引擎再改語系、off 再開回來、一次給兩個：每一步之後存著的 (引擎, 語系) 只要是開著的就不是 b 要擋的組合。"""
    for body, code in SEQUENCES[name]:
        got, detail = api.post(**body)
        assert got == code, (body, got, detail)
        eng, lang, enabled = api.stored()
        assert not enabled or api.rt.refine_combo_problem(eng, lang) is None, (body, eng, lang)


def test_d_follow_recorded_fr_is_not_garbage(api, monkeypatch):
    """follow 時錄音語系是法文：不擋，refine 用即時稿 (Whisper／Qwen) 的法文文字 (同語系，不是亂碼)。"""
    assert api.post(engine="sensevoice")[0] == 200 and api.post(language="follow")[0] == 200
    for live in ("whisper", "qwen06"):
        s = _run_refine(api.m, monkeypatch, "fr", live, None, None, True, True, use_env=False)
        assert s["engine"] == "sensevoice" and s["language"] == "fr" and s["whisper_live"] is not None and not garbage(s)


def test_d_blocks_explicit_language_equal_to_recording(api, monkeypatch):
    """提醒：錄音語系設法文、高精度稿語系也明確選法文 (不是 follow)＋SenseVoice → 400；但 refine 時 asr_lang＝rec_lang，
    其實走即時稿文字、不會亂碼。網頁在設定時不知道下一場的錄音語系，只能用目前的語音語系猜；訊息有給「改回同錄音時」的路。"""
    assert api.post(engine="sensevoice")[0] == 200
    assert api.post(language="fr")[0] == 400
    api.path.parent.mkdir(parents=True, exist_ok=True)
    with open(api.path, "w", encoding="utf-8", newline="\n") as f:
        json.dump({"engine": "sensevoice", "language": "fr", "enabled": True}, f)
    s = _run_refine(api.m, monkeypatch, "fr", "whisper", None, None, True, True, use_env=False)
    assert not garbage(s)


def test_d_invalid_language_message(api):
    """提醒：語系打錯 (不在選項裡) 時先被 refine_combo_problem 擋，訊息是「SenseVoice 不支援xx」而不是「language 必須是 …」。"""
    assert api.post(engine="sensevoice")[0] == 200
    code, detail = api.post(language="xx")
    assert code == 400 and "SenseVoice 不支援" in detail


def _legacy(api, engine, language, enabled=True):
    api.path.parent.mkdir(parents=True, exist_ok=True)
    with open(api.path, "w", encoding="utf-8", newline="\n") as f:
        json.dump({"engine": engine, "language": language, "enabled": enabled}, f)


@pytest.mark.xfail(strict=True, reason="P222 D-1 (存檔繞過)：b 只在 POST /api/config/refine_asr 時檢查；部署前已存的 refine_asr.json "
                                       "(sensevoice／whisper＋fr／es／ms／ar) 照樣生效，refine() 沒有對應的檢查 → SenseVoice 照樣辨識不支援的語系")
@pytest.mark.parametrize("engine,language,live", [("sensevoice", "fr", "whisper"), ("whisper", "es", "whisper"), ("sensevoice", "ar", "sensevoice")],
                         ids=["sv_fr", "whisper_es", "sv_ar_livesv"])
def test_d_legacy_saved_combo_still_runs(api, monkeypatch, engine, language, live):
    _legacy(api, engine, language)
    assert api.rt.refine_combo_problem(*api.stored()[:2])          # b 自己的函式也認為這組要擋
    s = _run_refine(api.m, monkeypatch, "zh", live, None, None, True, True, use_env=False)
    assert not garbage(s), (s["engine"], s["language"])


@pytest.mark.xfail(strict=True, reason="P222 D-2 (存檔繞過)：存的是 Qwen3-ASR＋fr 時放行 (docstring：這台不能用的在選引擎時已擋)，"
                                       "之後模型不能用 (被移走、更新到一半) 時 refine() 的 resolve_refine_engine 回 sensevoice → 同 P145 亂碼；"
                                       "P145 原本的問題敘述就包含「選了 Qwen 但這台不能用」")
def test_d_qwen_saved_then_unavailable(api, monkeypatch):
    assert api.post(engine="qwen06")[0] == 200 and api.post(language="fr")[0] == 200
    s = _run_refine(api.m, monkeypatch, "zh", "whisper", None, None, False, False, use_env=False)
    assert not garbage(s), (s["engine"], s["language"])


@pytest.mark.xfail(strict=True, reason="P222 D-3：檢查在 _REFINE_PREF_LOCK 外面 (讀設定 → 檢查 → 存檔不是一體)；"
                                       "{engine: sensevoice} 檢查完、存檔前，另一個 {language: fr} 照舊設定 (qwen06) 檢查通過並存檔 → "
                                       "最後存成 sensevoice＋fr (P127 修過同一種交錯，只修了存檔本身)")
def test_d_interleaved_requests_store_blocked_combo(api, monkeypatch):
    assert api.post(engine="qwen06")[0] == 200
    real_save = api.rt.save_refine_asr_preference
    other = []

    def save_after_other(engine=None, language=None):
        if engine == "sensevoice" and not other:          # 請求 A 檢查完、還沒存：請求 B 整個跑完 (在 A 的工作執行緒裡另開 loop)
            other.append(api.post(language="fr"))
        return real_save(engine, language)

    monkeypatch.setattr(api.rt, "save_refine_asr_preference", save_after_other)
    code_a, _ = api.post(engine="sensevoice")
    assert code_a == 200 and other and other[0][0] == 200
    eng, lang, enabled = api.stored()
    assert not (enabled and api.rt.refine_combo_problem(eng, lang)), (eng, lang)


@pytest.mark.xfail(strict=True, reason="P222 D-4：Qwen3-ASR＋fr 存好後關閉，再把 Qwen 移走 → 網頁只剩 SenseVoice／Whisper 可選 (都 400)，"
                                       "而關閉時語系選單是 disabled (ui.html renderLiveAsr)，網頁上沒有任何操作能把高精度稿打開")
def test_d_off_then_qwen_gone_cannot_reenable_from_ui(api, monkeypatch, tmp_path):
    assert api.post(engine="qwen06")[0] == 200 and api.post(language="fr")[0] == 200 and api.post(engine="off")[0] == 200
    api.unavailable.update(qwen06="沒裝", qwen17="沒裝")
    ui = run_ui(tmp_path, [{"cfg": make_cfg(api.m, monkeypatch, api.main, "sensevoice", True, False, False, True,
                                            refine_setting="off", refine_lang="fr", cfg_fn=api.real_cfg), "lang": "zh"}])[0]
    ok_actions = [e for e in ("sensevoice", "whisper") if api.post(engine=e)[0] == 200]
    if not ui["langDisabled"]:
        ok_actions += [l for l in ("follow",) if api.post(language=l)[0] == 200]
    assert ok_actions, ui
