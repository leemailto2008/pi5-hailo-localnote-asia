"""P218 (localnote@mac，PC 編號 P217，2026-12-18)：asr_language／voice_pipeline.live_asr_engine 的交叉審重現測試 (只報不修)。

對照 CLAUDE.md 重點十一 (Whisper-Medium 即時切片總表) 與重點十二 (四種引擎可選、不支援的語系改用 Whisper)：
- 「文件寫的」在這個檔案裡獨立寫成 DOC_* 常數與 doc_engine()，不 import 產品的 LIVE_CHUNK_LANGS_* 當預期；
- 「程式實際選到的」照 meeting_minutes.py 1495 行附近的流程算：live_engine_for → live_asr_engine → 依收音挑 chunk_sec
  (record_audio_from_mic：bluez* 用 chunk_sec_bt、is_usb_source 用 chunk_sec_usb、其他用 chunk_sec_digital) → slice_bounds
  → live_split_override → (沒覆寫時) hailo_whisper.engine.whisper_split_sec；Whisper 語言 token 照 _speech_to_text_live 的
  whisper_language(lang, basename(PI5_WHISPER_HEF), usb=is_usb_source(source))。
- 會失敗的 (產品和文件或自己的 docstring 不一致) 寫 strict xfail，reason 寫明；不改產品程式。

假 config：照 P201，fixture 裡 monkeypatch.setitem(sys.modules, "config", …) (DATA_DIR 指到 tmp 目錄)，並把 asr_language／
voice_pipeline 從 sys.modules 暫時拿掉再 import 一份，測完 monkeypatch 還原。不用 NPU、不開音訊裝置、不呼叫 git。
未在 Windows／Pi 驗證；未用真實資料驗證 (只有名稱字串與 tmp 目錄裡自己寫的設定檔)。
"""
import importlib
import json
import os
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

LANGS = ("auto", "zh", "yue", "en", "ja", "ko", "fr", "es", "pt", "it", "de", "ms", "ar")   # 重點十二／asr_language 檔頭列的選項 (獨立寫)
PREFS = ("whisper", "sensevoice", "qwen06", "qwen17")
SRC = {"null": "ln_null_sink.monitor",
       "file": "file:/nonexistent-p218/x.wav",
       "usb": "alsa_input.usb-GeneralPlus_USB_Audio_Device-00.mono-fallback",
       "bt": "bluez_input.A0_D1_2A_42_12_34.0"}
KIND = {"null": "digital", "file": "digital", "usb": "usb", "bt": "bt"}
MODEL = {"M": "Whisper-Medium.hef", "S": "Whisper-Small.hef"}

# ---- 文件寫的 (CLAUDE.md 重點十一總表，逐格抄；auto 跟 zh) ----
DOC_ROWS = (
    "| 數位／檔案直送 | 粵 韓 西 馬來 阿拉伯 | 中 (zh／auto) 日 法 葡 義 德 | 英 |",
    "| USB | 中 (zh／auto) 英 西 | 粵 日 韓 法 馬來 阿拉伯 葡 義 德 | — |",
    "| 藍牙 | 中 (zh／auto) 粵 日 韓 阿拉伯 | — | 英 法 西 馬來 葡 義 德 |",
)
DOC_TABLE = {   # 收音 → 欄位 → 語系
    "digital": {"3-7": {"yue", "ko", "es", "ms", "ar"}, "split": {"zh", "auto", "ja", "fr", "pt", "it", "de"}, "nosplit": {"en"}},
    "usb": {"3-7": {"zh", "auto", "en", "es"}, "split": {"yue", "ja", "ko", "fr", "ms", "ar", "pt", "it", "de"}, "nosplit": set()},
    "bt": {"3-7": {"zh", "auto", "yue", "ja", "ko", "ar"}, "split": set(), "nosplit": {"en", "fr", "es", "ms", "pt", "it", "de"}},
}
SV_LANGS_DOC = {"auto", "zh", "yue", "en", "ja", "ko"}   # 重點十二：SenseVoice 不支援 fr／es／pt／it／de／ms／ar (依語系預設：法西阿改 Qwen0.6B；葡義德、ms 改 Whisper)


def doc_column(kind, lang):
    for col, langs in DOC_TABLE[kind].items():
        if lang in langs:
            return col
    raise AssertionError(f"文件表格沒有 {kind}/{lang}")


def doc_engine(pref, lang, kind, sv_inst, qwen_inst, sv_on_bt):
    """重點十二＋CLAUDE.md 172 行：照選的；SenseVoice 不支援的語系 → Whisper；這台沒裝 → Whisper；
    SenseVoice＋藍牙＋PI5_LIVE_SV_ON_BT=0 → Whisper (Qwen 沒有這個開關，CLAUDE.md 110 行)。
    依語系預設 (提案分支，重點十二)：選 SenseVoice 時 韓法西阿葡義德 → Qwen3-ASR-0.6B，之後照該引擎的規則。"""
    doc_sv_lang_engine = {"ko": "qwen06", "fr": "qwen06", "es": "qwen06", "ar": "qwen06", "pt": "qwen06", "it": "qwen06", "de": "qwen06"}
    if pref == "sensevoice" and lang in doc_sv_lang_engine:
        pref = doc_sv_lang_engine[lang]
    if pref == "sensevoice":
        if lang not in SV_LANGS_DOC or not sv_inst or (kind == "bt" and not sv_on_bt):
            return "whisper"
        return "sensevoice"
    if pref in ("qwen06", "qwen17"):
        return pref if qwen_inst else "whisper"
    return "whisper"


def doc_whisper_token(lang, model, kind):
    """重點十二 143 行：Medium 的馬來文數位／藍牙用 <|ms|>、USB 與 Small 照舊 id；粵語用 zh 解 (重點十一 50 行)；auto＝自動偵測。"""
    if lang == "auto":
        return None
    if lang == "yue":
        return "zh"
    if lang == "ms":
        return "ms" if model == "M" and kind != "usb" else "id"
    return lang


def doc_slicing(engine, model, kind, lang):
    """回傳 (之後的切片範圍, 引擎切兩半門檻)；切兩半門檻 None＝不是 Whisper。"""
    if engine != "whisper":
        return (4.0, 9.5), None                 # SenseVoice、Qwen3-ASR 即時稿一律 4–9.5 s
    if model != "M":
        return (4.0, 9.5), 0.0                  # Small：不在總表 (原本 4–9.5 s、HEF 沒有 10 s 限制不切)
    col = doc_column(kind, lang)
    if col == "3-7":
        return (3.0, 7.0), "moot"               # 片 ≤7 s，切兩半門檻 7 s 永遠用不到
    return (4.0, 9.5), (7.0 if col == "split" else 0.0)


# ---- 環境與假模組 ----
@pytest.fixture(autouse=True)
def _clear_pi5_env(monkeypatch):
    for k in list(os.environ):
        if k.startswith("PI5_"):
            monkeypatch.delenv(k, raising=False)


def _fake_config(data_dir):
    return types.SimpleNamespace(WHISPER_MODEL_SIZE="small", WHISPER_DEVICE="cpu", WHISPER_COMPUTE_TYPE="int8",
                                 DEFAULT_TTS_VOICE="zh-TW-HsiaoChenNeural", DATA_DIR=str(data_dir))


def _fresh_import(mp, data_dir):
    mp.setitem(sys.modules, "config", _fake_config(data_dir))
    for name in ("asr_language", "voice_pipeline"):
        mp.delitem(sys.modules, name, raising=False)
    mp.syspath_prepend(str(ROOT / "code_dispatcher"))
    al = importlib.import_module("asr_language")
    vp = importlib.import_module("voice_pipeline")
    return al, vp


@pytest.fixture(scope="module")
def mods(tmp_path_factory):
    """整個模組共用一份 (PI5_* 全部清掉後 import)；測完還原 sys.modules。"""
    data_dir = tmp_path_factory.mktemp("p218_data")
    with pytest.MonkeyPatch.context() as mp:
        for k in list(os.environ):
            if k.startswith("PI5_"):
                mp.delenv(k, raising=False)
        al, vp = _fresh_import(mp, data_dir)
        from hailo_whisper import engine as he
        if he._WHISPER_SPLIT_ENV:
            pytest.skip("hailo_whisper.engine 載入時 PI5_WHISPER_SPLIT_SEC 有設，引擎切兩半門檻不是預設")
        yield types.SimpleNamespace(al=al, vp=vp, he=he, data_dir=data_dir)


def actual_cell(m, pref, lang, src_key, model_key, sv_inst=True, qwen_inst=True, sv_on_bt=True):
    """照 meeting_minutes 1495–1550、1843–1848 行與 record_audio_from_mic 1270–1273 行的流程算一格。"""
    al, vp, he = m.al, m.vp, m.he
    src, model = SRC[src_key], MODEL[model_key]
    expected = al.live_engine_for(pref, lang)
    # meeting_minutes.check_engine_ok：只檢查選到的那種
    sv_ok = expected != "sensevoice" or sv_inst
    qwen_ok = expected not in ("qwen06", "qwen17") or qwen_inst
    engine = vp.live_asr_engine(expected, src, sv_on_bt=sv_on_bt, sv_available=sv_ok, qwen_available=qwen_ok)
    if src.startswith("bluez"):
        chunk = vp.live_chunk_sec_bt(expected, model, lang, sv_on_bt=sv_on_bt, sv_available=sv_ok, qwen_available=qwen_ok)
    elif vp.is_usb_source(src):
        chunk = vp.live_chunk_sec_usb(expected, model, lang, sv_available=sv_ok, qwen_available=qwen_ok)
    else:
        chunk = vp.live_chunk_sec_digital(expected, model, lang, sv_available=sv_ok, qwen_available=qwen_ok)
    bounds = vp.slice_bounds(chunk)
    first = vp.slice_bounds(chunk, first=True)
    split = None
    if engine == "whisper":
        ov = vp.live_split_override(src, engine, model, lang)
        split = ov if ov is not None else he.whisper_split_sec(model, al.whisper_language(lang))
        if bounds[1] <= 7.0 and first[1] <= 7.0 and model_key == "M":
            split = "moot" if split in (7.0, 0.0) else split
    token = al.whisper_language(lang, model, usb=vp.is_usb_source(src))
    return {"engine": engine, "bounds": bounds, "first": first, "split": split, "token": token,
            "kind": vp.source_kind(src)}


# ---- 1. 文件本身：總表三列還在 CLAUDE.md (文件改了這裡會提醒同步 DOC_TABLE) ----
def test_doc_rows_still_in_claude_md():
    text = (ROOT / "CLAUDE.md").read_text(encoding="utf-8-sig")
    missing = [r for r in DOC_ROWS if r not in text]
    assert not missing, missing
    assert "SenseVoice、Qwen3-ASR 即時稿一律 4–9.5 s" in text
    assert "SenseVoice＋ms）改用 Whisper" in text   # 依語系預設 (提案分支)：韓法西阿、葡義德改 Qwen0.6B，只剩馬來是「不支援改 Whisper」(P222 B-2)


def test_doc_table_covers_every_language_once():
    for kind, cols in DOC_TABLE.items():
        seen = [lang for langs in cols.values() for lang in langs]
        assert sorted(seen) == sorted(LANGS), kind


# ---- 2. 全組合：引擎 × 語系 × 收音 × 型號 × 這台有沒有裝 × PI5_LIVE_SV_ON_BT ----
@pytest.mark.parametrize("model_key", ["M", "S"])
@pytest.mark.parametrize("src_key", list(SRC))
@pytest.mark.parametrize("pref", PREFS)
def test_matrix_matches_doc(mods, pref, src_key, model_key):
    bad = []
    for lang in LANGS:
        for sv_inst in (True, False):
            for qwen_inst in (True, False):
                for sv_on_bt in (True, False):
                    got = actual_cell(mods, pref, lang, src_key, model_key, sv_inst, qwen_inst, sv_on_bt)
                    kind = KIND[src_key]
                    eng = doc_engine(pref, lang, kind, sv_inst, qwen_inst, sv_on_bt)
                    bounds, split = doc_slicing(eng, model_key, kind, lang)
                    want = {"engine": eng, "bounds": bounds, "split": split,
                            "token": doc_whisper_token(lang, model_key, kind)}
                    have = {k: got[k] for k in want}
                    if have != want:
                        bad.append((lang, sv_inst, qwen_inst, sv_on_bt, have, want))
    assert not bad, bad[:5]


@pytest.mark.parametrize("src_key", list(SRC))
def test_first_slice_is_5_to_7_or_3_to_7(mods, src_key):
    """第一片 (FIRST_SLICE_MAX_S＝7)：4–9.5 s 的格第一片 5–7 s；3–7 s 的格第一片照 3–7 s。"""
    for pref in PREFS:
        for lang in LANGS:
            got = actual_cell(mods, pref, lang, src_key, "M")
            want = (5.0, 7.0) if got["bounds"] == (4.0, 9.5) else (3.0, 7.0)
            assert got["first"] == want, (pref, lang, got)


def test_source_kind_for_the_four_sources(mods):
    assert {k: mods.vp.source_kind(v) for k, v in SRC.items()} == {"null": "other", "file": "other", "usb": "usb", "bt": "bluetooth"}


# ---- 3. 跨模組一致 ----
def test_choices_and_labels_agree(mods):
    al = mods.al
    assert tuple(al.ASR_LANG_CHOICES) == LANGS
    assert set(al.LABELS) == set(LANGS)
    assert al.ASR_LANG_DEFAULT in LANGS


def test_sv_language_agrees_with_sv_supported(mods):
    al = mods.al
    assert set(al.SV_SUPPORTED) == SV_LANGS_DOC
    for lang in LANGS:
        assert al.sv_language(lang) == (lang if lang in SV_LANGS_DOC else "auto")
        assert al.sv_supported(lang) == (lang in SV_LANGS_DOC)


def test_qwen_language_names_cover_every_choice(mods):
    import qwen_worker
    for lang in LANGS:
        assert bool(qwen_worker.language_name(lang)) == (lang != "auto"), lang
        assert mods.al.engine_supports("qwen06", lang) and mods.al.engine_supports("qwen17", lang)


def test_live_asr_choices_agree_with_engine_supports(mods):
    vp, al = mods.vp, mods.al
    assert tuple(vp.LIVE_ASR_CHOICES) == PREFS
    assert vp.LIVE_ASR_DEFAULT in PREFS
    for pref in PREFS:
        for lang in LANGS:
            assert al.live_engine_for(pref, lang) in PREFS


def test_live_asr_engine_unknown_source_is_whisper(mods):
    for pref in PREFS:
        assert mods.vp.live_asr_engine(pref, "") == "whisper"
        assert mods.vp.live_asr_engine(pref, None) == "whisper"


def test_qwen_on_bt_ignores_sv_on_bt(mods):
    """CLAUDE.md 110 行：Qwen3-ASR 沒有像 PI5_LIVE_SV_ON_BT 的開關。"""
    for q in ("qwen06", "qwen17"):
        assert mods.vp.live_asr_engine(q, SRC["bt"], sv_on_bt=False) == q


# ---- 4. 設定檔：壞掉、不在選項內、大小寫、auto ----
def _load_lang(m, monkeypatch, content, binary=False):
    p = m.data_dir / "asr_language.json"
    if binary:
        p.write_bytes(content)
    else:
        with open(p, "w", encoding="utf-8", newline="\n") as f:
            f.write(content)
    monkeypatch.setattr(m.al, "ASR_LANG_PATH", str(p))
    return m.al.load_asr_language()


def _load_engine(m, monkeypatch, content, binary=False):
    p = m.data_dir / "live_asr.json"
    if binary:
        p.write_bytes(content)
    else:
        with open(p, "w", encoding="utf-8", newline="\n") as f:
            f.write(content)
    monkeypatch.setattr(m.vp, "LIVE_ASR_PATH", str(p))
    return m.vp.load_live_asr_preference()


def test_config_paths_use_fake_data_dir(mods):
    assert mods.al.ASR_LANG_PATH == os.path.join(str(mods.data_dir), "asr_language.json")
    assert mods.vp.LIVE_ASR_PATH == os.path.join(str(mods.data_dir), "live_asr.json")


@pytest.mark.parametrize("lang", LANGS)
def test_lang_config_valid_roundtrip(mods, monkeypatch, lang):
    assert _load_lang(mods, monkeypatch, json.dumps({"language": lang})) == lang


LANG_BAD = {   # id → (內容, 是否二進位)；現行全部回 auto
    "missing": None, "empty": ("", False), "garbage": ("{not json", False), "list": ('["zh"]', False),
    "str": ('"zh"', False), "null": ("null", False), "nokey": ("{}", False), "val_null": ('{"language": null}', False),
    "val_list": ('{"language": ["zh"]}', False), "upper": ('{"language": "ZH"}', False), "space": ('{"language": " zh"}', False),
    "region": ('{"language": "zh-TW"}', False), "unknown": ('{"language": "nl"}', False),
    "bom": (b'\xef\xbb\xbf{"language": "ja"}', True), "latin1": (b'{"language": "\xe9"}', True),
}


@pytest.mark.parametrize("case", list(LANG_BAD))
def test_lang_config_broken_falls_back_to_auto(mods, monkeypatch, case):
    """現行：讀不到、壞掉、不在選項內 (含大小寫、前後空白、zh-TW、有 BOM) 一律 auto。報告第 6、7 項 (提醒)。"""
    if LANG_BAD[case] is None:
        monkeypatch.setattr(mods.al, "ASR_LANG_PATH", str(mods.data_dir / "no-such-p218.json"))
        assert mods.al.load_asr_language() == "auto"
        return
    content, binary = LANG_BAD[case]
    assert _load_lang(mods, monkeypatch, content, binary) == "auto"


def test_lang_config_directory_falls_back(mods, monkeypatch, tmp_path):
    d = tmp_path / "asr_language.json"
    d.mkdir()
    monkeypatch.setattr(mods.al, "ASR_LANG_PATH", str(d))
    assert mods.al.load_asr_language() == "auto"


ENGINE_BAD = {
    "empty": ("", False), "garbage": ("{", False), "list": ('["whisper"]', False), "nokey": ("{}", False),
    "upper_whisper": ('{"engine": "Whisper"}', False), "upper_qwen": ('{"engine": "QWEN06"}', False),
    "space": ('{"engine": "whisper "}', False), "alias": ('{"engine": "qwen"}', False), "off": ('{"engine": "off"}', False),
    "bom": (b'\xef\xbb\xbf{"engine": "whisper"}', True),
}


@pytest.mark.parametrize("case", list(ENGINE_BAD))
def test_engine_config_broken_falls_back_to_sensevoice(mods, monkeypatch, case):
    """現行：不在選項內一律 LIVE_ASR_DEFAULT (sensevoice)。手改成 "Whisper" 會變成 SenseVoice，報告第 6 項 (提醒)。"""
    content, binary = ENGINE_BAD[case]
    assert _load_engine(mods, monkeypatch, content, binary) == "sensevoice"


@pytest.mark.parametrize("pref", PREFS)
def test_engine_config_valid_roundtrip(mods, monkeypatch, pref):
    assert _load_engine(mods, monkeypatch, json.dumps({"engine": pref})) == pref


def test_save_rejects_out_of_choice_values(mods, monkeypatch, tmp_path):
    monkeypatch.setattr(mods.al, "ASR_LANG_PATH", str(tmp_path / "a" / "asr_language.json"))
    monkeypatch.setattr(mods.vp, "LIVE_ASR_PATH", str(tmp_path / "b" / "live_asr.json"))
    for bad in ("ZH", "zh-TW", "", "nl"):
        with pytest.raises(ValueError):
            mods.al.save_asr_language(bad)
    for bad in ("Whisper", "qwen", "off", ""):
        with pytest.raises(ValueError):
            mods.vp.save_live_asr_preference(bad)
    assert not (tmp_path / "a").exists() and not (tmp_path / "b").exists()


def test_save_then_load_roundtrip(mods, monkeypatch, tmp_path):
    monkeypatch.setattr(mods.al, "ASR_LANG_PATH", str(tmp_path / "asr_language.json"))
    monkeypatch.setattr(mods.vp, "LIVE_ASR_PATH", str(tmp_path / "live_asr.json"))
    for lang in LANGS:
        mods.al.save_asr_language(lang)
        assert mods.al.load_asr_language() == lang
    for pref in PREFS:
        mods.vp.save_live_asr_preference(pref)
        assert mods.vp.load_live_asr_preference() == pref


def test_auto_whisper_token_and_sv_language(mods):
    al = mods.al
    for model in ("", "Whisper-Medium.hef", "Whisper-Small.hef"):
        for usb in (False, True):
            assert al.whisper_language("auto", model, usb) is None
    assert al.sv_language("auto") == "auto"


def test_whisper_model_name_case_and_none(mods):
    al = mods.al
    for model in ("whisper-medium.hef", "WHISPER-MEDIUM.HEF", "whisper_medium_10s.hef"):
        assert al.whisper_language("ms", model) == "ms"
    for model in ("", None, "Whisper-Small.hef", "Whisper-Base.hef"):
        assert al.whisper_language("ms", model) == "id"


# ---- 5. PI5_LIVE_SV_ON_BT 的寫法 (模組載入時讀) ----
def _vp_with_env(monkeypatch, tmp_path, value):
    if value is None:
        monkeypatch.delenv("PI5_LIVE_SV_ON_BT", raising=False)
    else:
        monkeypatch.setenv("PI5_LIVE_SV_ON_BT", value)
    _al, vp = _fresh_import(monkeypatch, tmp_path)
    return vp


@pytest.mark.parametrize("value,want", [(None, "sensevoice"), ("1", "sensevoice"), ("0", "whisper"), (" 0 ", "whisper"),
                                        ("", "sensevoice")], ids=["unset", "1", "0", "0_space", "empty"])
def test_sv_on_bt_env_current(monkeypatch, tmp_path, value, want):
    vp = _vp_with_env(monkeypatch, tmp_path, value)
    assert vp.live_asr_engine("sensevoice", SRC["bt"]) == want
    assert vp.live_asr_engine("sensevoice", SRC["usb"]) == "sensevoice"   # 只管藍牙
    # 藍牙切片長度和實際引擎用同一份開關 (P143 #2)：Whisper-Medium＋中文 → 3–7 s
    want_chunk = vp.LIVE_CHUNK_SEC_MEDIUM if want == "whisper" else vp.LIVE_CHUNK_SEC
    assert vp.live_chunk_sec_bt("sensevoice", MODEL["M"], "zh") == want_chunk


# P218 #3：12-18 localnote 修好 (voice_pipeline)，strict xfail 拿掉
@pytest.mark.parametrize("value", ["false", "off", "no", "OFF"])
def test_sv_on_bt_env_false_words(monkeypatch, tmp_path, value):
    vp = _vp_with_env(monkeypatch, tmp_path, value)
    assert vp.live_asr_engine("sensevoice", SRC["bt"]) == "whisper"


# ---- 6. 收音節點名稱的邊界 ----
EDGE_SOURCES = {   # id → (節點名稱, 現行 source_kind, 現行 is_usb_source, 現行 live_asr_engine("sensevoice", 名稱, sv_on_bt=False))
    "bt_output_monitor": ("bluez_output.A0_D1.1.monitor", "bluetooth", False, "whisper"),
    "bt_upper": ("BLUEZ_INPUT.A0_D1", "other", False, "sensevoice"),
    "bt_prefix_only": ("bluez", "bluetooth", False, "whisper"),
    "usb_plain": ("alsa_input.usb-X-00.mono-fallback", "usb", True, "sensevoice"),
    "alsa_pci": ("alsa_input.pci-0000_00_1f.3.analog-stereo", "other", False, "sensevoice"),
    "usb_prefix_only": ("alsa_input.usb", "usb", True, "sensevoice"),
    "file": ("file:/x/a.wav", "other", False, "sensevoice"),
    "file_empty": ("file:", "other", False, "sensevoice"),
    "file_bluez_path": ("file:/x/bluez_mic.wav", "other", False, "sensevoice"),
    "file_usb_path": ("file:/x/alsa_input.usb.wav", "other", False, "sensevoice"),
    "null_monitor": ("ln_null_sink.monitor", "other", False, "sensevoice"),
}


@pytest.mark.parametrize("case", list(EDGE_SOURCES))
def test_source_name_edges_current(mods, case):
    """現行行為釘住 (報告第 5、8 項)：bluez 前綴大小寫敏感、bluez_output monitor 也當藍牙、空的 file: 當數位。"""
    name, kind, usb, eng = EDGE_SOURCES[case]
    vp = mods.vp
    assert (vp.source_kind(name), vp.is_usb_source(name), vp.live_asr_engine("sensevoice", name, sv_on_bt=False)) == (kind, usb, eng)


def test_forced_file_input_edges(mods):
    vp = mods.vp
    assert vp.forced_file_input("file:/x/a.wav") == "/x/a.wav"
    assert vp.forced_file_input("file:") is None
    assert vp.forced_file_input("FILE:/x/a.wav") is None
    assert vp.forced_file_input(None) is None


@pytest.mark.xfail(strict=True, reason="P218 #2：is_usb_source (alsa_input. 開頭、任一處含 usb、不分大小寫) 和 source_kind "
                                      "(alsa_input.usb 開頭、分大小寫) 判法不同；兩者 docstring 都寫 alsa_input.usb-…。"
                                      "這種節點切片長度和 Whisper 馬來文 token 照 USB (id)，網頁／metrics.record_source 卻是 other (數位)。")
@pytest.mark.parametrize("name", ["alsa_input.platform-xhci-hcd.0-usb-0_1.1.0.mono-fallback", "alsa_input.USB-X-00.mono-fallback"],
                         ids=["platform_usb", "upper_USB"])
def test_usb_detection_agrees(mods, name):
    vp = mods.vp
    assert (vp.source_kind(name) == "usb") == vp.is_usb_source(name)


# ---- 7. SenseVoice／Qwen3-ASR 這片失敗 → Hailo Whisper (_live_npu_fallback) 的切兩半參數 ----
class _FakeStt:
    def __init__(self):
        self.calls = []

    def transcribe(self, audio, language=None, split_sec=None, **kw):
        self.calls.append({"language": language, "split_sec": split_sec})
        return {"text": "x", "model": "Whisper-Medium"}


def _fallback_call(m, monkeypatch, who_engine, lang, src_key):
    """meeting_minutes 1540 行：live_split = live_split_override(source, live_engine, …)，live_engine 是 SenseVoice／Qwen；
    1609 行把它當 split_sec 傳給 speech_to_text_live → 失敗時 _live_npu_fallback 原樣交給 stt_worker。"""
    import numpy as np
    fake = _FakeStt()
    monkeypatch.setitem(sys.modules, "stt_worker", types.SimpleNamespace(stt_worker=fake))
    monkeypatch.setenv("PI5_WHISPER_HEF", "/home/pi/models/hailo10h-550/" + MODEL["M"])
    src = SRC[src_key]
    split = m.vp.live_split_override(src, who_engine, MODEL["M"], lang)
    m.vp._live_npu_fallback(np.zeros(16000, dtype=np.float32), "SenseVoice", None, lang, split, src)
    assert len(fake.calls) == 1
    return fake.calls[0]


@pytest.mark.parametrize("lang,src_key,token", [("ms", "usb", "id"), ("ms", "bt", "ms"), ("ms", "null", "ms"),
                                                ("yue", "bt", "zh"), ("auto", "bt", None), ("zh", "file", "zh")],
                         ids=["ms_usb", "ms_bt", "ms_null", "yue_bt", "auto_bt", "zh_file"])
def test_fallback_whisper_token(mods, monkeypatch, lang, src_key, token):
    assert _fallback_call(mods, monkeypatch, "qwen06", lang, src_key)["language"] == token


# P218 #1：12-18 localnote 修好 (voice_pipeline)，strict xfail 拿掉
@pytest.mark.parametrize("who,lang,src_key", [("qwen06", "en", "null"), ("sensevoice", "en", "usb"), ("sensevoice", "en", "bt"),
                                              ("qwen06", "fr", "bt"), ("qwen06", "es", "bt"), ("qwen17", "ms", "bt")],
                         ids=["q06_en_null", "sv_en_usb", "sv_en_bt", "q06_fr_bt", "q06_es_bt", "q17_ms_bt"])
def test_fallback_whisper_split_follows_doc(mods, monkeypatch, who, lang, src_key):
    call = _fallback_call(mods, monkeypatch, who, lang, src_key)
    assert call["split_sec"] == 0.0


def test_fallback_split_is_none_today(mods, monkeypatch):
    """12-18 修好後：英文改用 Whisper 時傳 0 (不切)；中文 (重點十一照切) 照舊傳 None，引擎用 whisper_split_sec (Medium 7 s)。"""
    call = _fallback_call(mods, monkeypatch, "sensevoice", "en", "null")
    assert call["split_sec"] == 0.0
    assert _fallback_call(mods, monkeypatch, "sensevoice", "zh", "null")["split_sec"] is None
    assert mods.he.whisper_split_sec(MODEL["M"], "en") == 7.0
