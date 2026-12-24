"""P143 (localnote@mac, 2026-12-10)：即時切片和 VAD 參數「引擎 × 語系 × 收音」的現行行為，整張表釘住 (不改產品程式，base 13599d0 全過)。
之後依語系改切片長度、引擎切兩半的門檻或 VAD 參數時，要明確改這張表 (和 mac_reports/P143_slicing_matrix.md)。
每格 = 「實際用的引擎:第一片範圍(秒)/之後的範圍:Whisper 引擎內切兩半的門檻」；split：7＝超過 7 s 切、no＝不切 (live_split_override 給 0，或 Small)、-＝不是 Whisper。
收音四種：null＝數位直送 (null-sink monitor)、usb、bt (bluez)、file＝檔案直送 (file:)。Whisper 模型 M＝Medium、S＝Small (PI5_WHISPER_HEF 的檔名含 medium 才算 Medium)。
只用名稱字串和函式，不開檔案、不連網、不碰裝置。
"""
import os
import re
import sys
import types

import pytest

# 這張表釘的是預設值；下面這些變數在模組載入時就讀進常數 (FIRST_SLICE_MAX_S、LIVE_CHUNK_SEC_MEDIUM…)，測試裡 monkeypatch 改不到
# → 環境有設就整檔跳過並寫出是哪幾個 (12-10 PC 收件：Mac 量到設 PI5_FIRST_SLICE_MAX_S=8 時 88 項失敗)。
_PINNED_ENV = ("PI5_FIRST_SLICE_MAX_S", "PI5_LIVE_CHUNK_SEC_MEDIUM", "PI5_WHISPER_SPLIT_SEC", "PI5_WHISPER_SPLIT_WINDOW",
               "PI5_WHISPER_VAD", "PI5_LIVE_SV_ON_BT")
_ENV_SET = [k for k in _PINNED_ENV if os.environ.get(k, "").strip()]
if _ENV_SET:
    pytest.skip(f"表格釘的是預設值，環境有設 {', '.join(_ENV_SET)}", allow_module_level=True)

sys.modules.setdefault("config", types.SimpleNamespace(WHISPER_MODEL_SIZE="small", WHISPER_DEVICE="cpu", WHISPER_COMPUTE_TYPE="int8",
                                                       DEFAULT_TTS_VOICE="zh-TW-HsiaoChenNeural", DATA_DIR="/nonexistent-p143"))
import asr_language as al  # noqa: E402
import voice_pipeline as vp  # noqa: E402

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
SRC = {"null": "ln_null_sink.monitor", "usb": "alsa_input.usb-GeneralPlus_USB_Audio_Device-00.mono-fallback",
       "bt": "bluez_input.A0_D1_2A_42_12_34.0", "file": "file:/nonexistent/p143.wav"}
MODEL = {"M": "Whisper-Medium.hef", "S": "Whisper-Small.hef"}
LANGS = al.ASR_LANG_CHOICES


def _read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


def _g(x):
    return f"{x:g}"


def cell(pref, lang, src, model, sv_on_bt=True, sv_available=True, qwen_available=True):
    """meeting_minutes 的流程：live_expected → live_asr_engine → chunk_sec (bluez 用 chunk_sec_bt、USB 用 chunk_sec_usb；看那種收音時實際會用的引擎，
    live_chunk_sec_bt (12-10)／live_chunk_sec_usb (12-11)) → slice_bounds → split。"""
    from hailo_whisper import engine as he
    expected = al.live_engine_for(pref, lang)
    eng = vp.live_asr_engine(expected, src, sv_on_bt=sv_on_bt, sv_available=sv_available, qwen_available=qwen_available)
    if src.startswith("bluez"):
        chunk = vp.live_chunk_sec_bt(expected, model, lang, sv_on_bt=sv_on_bt, sv_available=sv_available, qwen_available=qwen_available)
    elif vp.is_usb_source(src):   # 12-11 起 USB 也看實際會用的引擎 (live_chunk_sec_usb；Whisper-Medium＋中文 3–7 s)
        chunk = vp.live_chunk_sec_usb(expected, model, lang, sv_available=sv_available, qwen_available=qwen_available)
    else:                         # 12-11 起數位／檔案直送也看實際會用的引擎 (live_chunk_sec_digital；Whisper-Medium＋韓文 3–7 s)
        chunk = vp.live_chunk_sec_digital(expected, model, lang, sv_available=sv_available, qwen_available=qwen_available)
    (lo, hi), (flo, fhi) = vp.slice_bounds(chunk), vp.slice_bounds(chunk, first=True)
    split = "-"
    if eng == "whisper":
        ov = vp.live_split_override(src, eng, model, lang)
        sp = ov if ov is not None else he.whisper_split_sec(model, al.whisper_language(lang))
        split = "no" if not sp else _g(sp)
    return f"{eng}:{_g(flo)}-{_g(fhi)}/{_g(lo)}-{_g(hi)}:{split}"


MATRIX = {
    ("M", "whisper", "auto"): ('whisper:5-7/4-9.5:7', 'whisper:3-7/3-7:7', 'whisper:3-7/3-7:7', 'whisper:5-7/4-9.5:7'),
    ("M", "whisper", "zh"): ('whisper:5-7/4-9.5:7', 'whisper:3-7/3-7:7', 'whisper:3-7/3-7:7', 'whisper:5-7/4-9.5:7'),
    ("M", "whisper", "yue"): ('whisper:3-7/3-7:7', 'whisper:5-7/4-9.5:7', 'whisper:3-7/3-7:7', 'whisper:3-7/3-7:7'),
    ("M", "whisper", "en"): ('whisper:5-7/4-9.5:no', 'whisper:3-7/3-7:no', 'whisper:5-7/4-9.5:no', 'whisper:5-7/4-9.5:no'),
    ("M", "whisper", "ja"): ('whisper:5-7/4-9.5:7', 'whisper:5-7/4-9.5:7', 'whisper:3-7/3-7:7', 'whisper:5-7/4-9.5:7'),
    ("M", "whisper", "ko"): ('whisper:3-7/3-7:7', 'whisper:5-7/4-9.5:7', 'whisper:3-7/3-7:7', 'whisper:3-7/3-7:7'),
    ("M", "whisper", "fr"): ('whisper:5-7/4-9.5:7', 'whisper:5-7/4-9.5:7', 'whisper:5-7/4-9.5:no', 'whisper:5-7/4-9.5:7'),
    ("M", "whisper", "es"): ('whisper:3-7/3-7:7', 'whisper:3-7/3-7:7', 'whisper:5-7/4-9.5:no', 'whisper:3-7/3-7:7'),
    ("M", "whisper", "pt"): ('whisper:5-7/4-9.5:7', 'whisper:5-7/4-9.5:7', 'whisper:5-7/4-9.5:no', 'whisper:5-7/4-9.5:7'),
    ("M", "whisper", "it"): ('whisper:5-7/4-9.5:7', 'whisper:5-7/4-9.5:7', 'whisper:5-7/4-9.5:no', 'whisper:5-7/4-9.5:7'),
    ("M", "whisper", "de"): ('whisper:5-7/4-9.5:7', 'whisper:5-7/4-9.5:7', 'whisper:5-7/4-9.5:no', 'whisper:5-7/4-9.5:7'),
    ("M", "whisper", "ms"): ('whisper:3-7/3-7:7', 'whisper:5-7/4-9.5:7', 'whisper:5-7/4-9.5:no', 'whisper:3-7/3-7:7'),
    ("M", "whisper", "ar"): ('whisper:3-7/3-7:7', 'whisper:5-7/4-9.5:7', 'whisper:3-7/3-7:7', 'whisper:3-7/3-7:7'),
    ("M", "sensevoice", "auto"): ('sensevoice:5-7/4-9.5:-', 'sensevoice:5-7/4-9.5:-', 'sensevoice:5-7/4-9.5:-', 'sensevoice:5-7/4-9.5:-'),
    ("M", "sensevoice", "zh"): ('sensevoice:5-7/4-9.5:-', 'sensevoice:5-7/4-9.5:-', 'sensevoice:5-7/4-9.5:-', 'sensevoice:5-7/4-9.5:-'),
    ("M", "sensevoice", "yue"): ('sensevoice:5-7/4-9.5:-', 'sensevoice:5-7/4-9.5:-', 'sensevoice:5-7/4-9.5:-', 'sensevoice:5-7/4-9.5:-'),
    ("M", "sensevoice", "en"): ('sensevoice:5-7/4-9.5:-', 'sensevoice:5-7/4-9.5:-', 'sensevoice:5-7/4-9.5:-', 'sensevoice:5-7/4-9.5:-'),
    ("M", "sensevoice", "ja"): ('sensevoice:5-7/4-9.5:-', 'sensevoice:5-7/4-9.5:-', 'sensevoice:5-7/4-9.5:-', 'sensevoice:5-7/4-9.5:-'),
    ("M", "sensevoice", "ko"): ('qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-'),   # 依語系預設＝選 qwen06 (12-22 P235 中1：原本 Whisper)
    ("M", "sensevoice", "fr"): ('qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-'),   # 依語系預設＝選 qwen06
    ("M", "sensevoice", "es"): ('qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-'),   # 依語系預設＝選 qwen06
    ("M", "sensevoice", "pt"): ('qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-'),   # 依語系預設＝選 qwen06 (12-24)
    ("M", "sensevoice", "it"): ('qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-'),   # 依語系預設＝選 qwen06 (12-24)
    ("M", "sensevoice", "de"): ('qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-'),   # 依語系預設＝選 qwen06 (12-24)
    ("M", "sensevoice", "ms"): ('whisper:3-7/3-7:7', 'whisper:5-7/4-9.5:7', 'whisper:5-7/4-9.5:no', 'whisper:3-7/3-7:7'),
    ("M", "sensevoice", "ar"): ('qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-'),   # 依語系預設＝選 qwen06
    ("M", "qwen06", "auto"): ('qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-'),
    ("M", "qwen06", "zh"): ('qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-'),
    ("M", "qwen06", "yue"): ('qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-'),
    ("M", "qwen06", "en"): ('qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-'),
    ("M", "qwen06", "ja"): ('qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-'),
    ("M", "qwen06", "ko"): ('qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-'),
    ("M", "qwen06", "fr"): ('qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-'),
    ("M", "qwen06", "es"): ('qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-'),
    ("M", "qwen06", "pt"): ('qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-'),
    ("M", "qwen06", "it"): ('qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-'),
    ("M", "qwen06", "de"): ('qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-'),
    ("M", "qwen06", "ms"): ('qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-'),
    ("M", "qwen06", "ar"): ('qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-'),
    ("M", "qwen17", "auto"): ('qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-'),
    ("M", "qwen17", "zh"): ('qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-'),
    ("M", "qwen17", "yue"): ('qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-'),
    ("M", "qwen17", "en"): ('qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-'),
    ("M", "qwen17", "ja"): ('qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-'),
    ("M", "qwen17", "ko"): ('qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-'),
    ("M", "qwen17", "fr"): ('qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-'),
    ("M", "qwen17", "es"): ('qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-'),
    ("M", "qwen17", "pt"): ('qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-'),
    ("M", "qwen17", "it"): ('qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-'),
    ("M", "qwen17", "de"): ('qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-'),
    ("M", "qwen17", "ms"): ('qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-'),
    ("M", "qwen17", "ar"): ('qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-'),
    ("S", "whisper", "auto"): ('whisper:5-7/4-9.5:no', 'whisper:5-7/4-9.5:no', 'whisper:5-7/4-9.5:no', 'whisper:5-7/4-9.5:no'),
    ("S", "whisper", "zh"): ('whisper:5-7/4-9.5:no', 'whisper:5-7/4-9.5:no', 'whisper:5-7/4-9.5:no', 'whisper:5-7/4-9.5:no'),
    ("S", "whisper", "yue"): ('whisper:5-7/4-9.5:no', 'whisper:5-7/4-9.5:no', 'whisper:5-7/4-9.5:no', 'whisper:5-7/4-9.5:no'),
    ("S", "whisper", "en"): ('whisper:5-7/4-9.5:no', 'whisper:5-7/4-9.5:no', 'whisper:5-7/4-9.5:no', 'whisper:5-7/4-9.5:no'),
    ("S", "whisper", "ja"): ('whisper:5-7/4-9.5:no', 'whisper:5-7/4-9.5:no', 'whisper:5-7/4-9.5:no', 'whisper:5-7/4-9.5:no'),
    ("S", "whisper", "ko"): ('whisper:5-7/4-9.5:no', 'whisper:5-7/4-9.5:no', 'whisper:5-7/4-9.5:no', 'whisper:5-7/4-9.5:no'),
    ("S", "whisper", "fr"): ('whisper:5-7/4-9.5:no', 'whisper:5-7/4-9.5:no', 'whisper:5-7/4-9.5:no', 'whisper:5-7/4-9.5:no'),
    ("S", "whisper", "es"): ('whisper:5-7/4-9.5:no', 'whisper:5-7/4-9.5:no', 'whisper:5-7/4-9.5:no', 'whisper:5-7/4-9.5:no'),
    ("S", "whisper", "pt"): ('whisper:5-7/4-9.5:no', 'whisper:5-7/4-9.5:no', 'whisper:5-7/4-9.5:no', 'whisper:5-7/4-9.5:no'),
    ("S", "whisper", "it"): ('whisper:5-7/4-9.5:no', 'whisper:5-7/4-9.5:no', 'whisper:5-7/4-9.5:no', 'whisper:5-7/4-9.5:no'),
    ("S", "whisper", "de"): ('whisper:5-7/4-9.5:no', 'whisper:5-7/4-9.5:no', 'whisper:5-7/4-9.5:no', 'whisper:5-7/4-9.5:no'),
    ("S", "whisper", "ms"): ('whisper:5-7/4-9.5:no', 'whisper:5-7/4-9.5:no', 'whisper:5-7/4-9.5:no', 'whisper:5-7/4-9.5:no'),
    ("S", "whisper", "ar"): ('whisper:5-7/4-9.5:no', 'whisper:5-7/4-9.5:no', 'whisper:5-7/4-9.5:no', 'whisper:5-7/4-9.5:no'),
    ("S", "sensevoice", "auto"): ('sensevoice:5-7/4-9.5:-', 'sensevoice:5-7/4-9.5:-', 'sensevoice:5-7/4-9.5:-', 'sensevoice:5-7/4-9.5:-'),
    ("S", "sensevoice", "zh"): ('sensevoice:5-7/4-9.5:-', 'sensevoice:5-7/4-9.5:-', 'sensevoice:5-7/4-9.5:-', 'sensevoice:5-7/4-9.5:-'),
    ("S", "sensevoice", "yue"): ('sensevoice:5-7/4-9.5:-', 'sensevoice:5-7/4-9.5:-', 'sensevoice:5-7/4-9.5:-', 'sensevoice:5-7/4-9.5:-'),
    ("S", "sensevoice", "en"): ('sensevoice:5-7/4-9.5:-', 'sensevoice:5-7/4-9.5:-', 'sensevoice:5-7/4-9.5:-', 'sensevoice:5-7/4-9.5:-'),
    ("S", "sensevoice", "ja"): ('sensevoice:5-7/4-9.5:-', 'sensevoice:5-7/4-9.5:-', 'sensevoice:5-7/4-9.5:-', 'sensevoice:5-7/4-9.5:-'),
    ("S", "sensevoice", "ko"): ('qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-'),   # 依語系預設＝選 qwen06 (12-22 P235 中1：原本 Whisper)
    ("S", "sensevoice", "fr"): ('qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-'),   # 依語系預設＝選 qwen06
    ("S", "sensevoice", "es"): ('qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-'),   # 依語系預設＝選 qwen06
    ("S", "sensevoice", "pt"): ('qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-'),   # 依語系預設＝選 qwen06 (12-24)
    ("S", "sensevoice", "it"): ('qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-'),   # 依語系預設＝選 qwen06 (12-24)
    ("S", "sensevoice", "de"): ('qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-'),   # 依語系預設＝選 qwen06 (12-24)
    ("S", "sensevoice", "ms"): ('whisper:5-7/4-9.5:no', 'whisper:5-7/4-9.5:no', 'whisper:5-7/4-9.5:no', 'whisper:5-7/4-9.5:no'),
    ("S", "sensevoice", "ar"): ('qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-'),   # 依語系預設＝選 qwen06
    ("S", "qwen06", "auto"): ('qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-'),
    ("S", "qwen06", "zh"): ('qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-'),
    ("S", "qwen06", "yue"): ('qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-'),
    ("S", "qwen06", "en"): ('qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-'),
    ("S", "qwen06", "ja"): ('qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-'),
    ("S", "qwen06", "ko"): ('qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-'),
    ("S", "qwen06", "fr"): ('qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-'),
    ("S", "qwen06", "es"): ('qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-'),
    ("S", "qwen06", "pt"): ('qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-'),
    ("S", "qwen06", "it"): ('qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-'),
    ("S", "qwen06", "de"): ('qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-'),
    ("S", "qwen06", "ms"): ('qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-'),
    ("S", "qwen06", "ar"): ('qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-', 'qwen06:5-7/4-9.5:-'),
    ("S", "qwen17", "auto"): ('qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-'),
    ("S", "qwen17", "zh"): ('qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-'),
    ("S", "qwen17", "yue"): ('qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-'),
    ("S", "qwen17", "en"): ('qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-'),
    ("S", "qwen17", "ja"): ('qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-'),
    ("S", "qwen17", "ko"): ('qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-'),
    ("S", "qwen17", "fr"): ('qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-'),
    ("S", "qwen17", "es"): ('qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-'),
    ("S", "qwen17", "pt"): ('qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-'),
    ("S", "qwen17", "it"): ('qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-'),
    ("S", "qwen17", "de"): ('qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-'),
    ("S", "qwen17", "ms"): ('qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-'),
    ("S", "qwen17", "ar"): ('qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-', 'qwen17:5-7/4-9.5:-'),
}


IDS = [f"{m}-{p}-{l}" for (m, p, l) in MATRIX]


@pytest.mark.parametrize("key", list(MATRIX), ids=IDS)
def test_matrix_row(key):
    m, pref, lang = key
    got = tuple(cell(pref, lang, SRC[k], MODEL[m]) for k in ("null", "usb", "bt", "file"))
    assert got == MATRIX[key]


def test_matrix_covers_every_engine_language_and_model():
    assert {k[1] for k in MATRIX} == {"whisper", "sensevoice", "qwen06", "qwen17"}
    assert {k[2] for k in MATRIX} == set(LANGS) and len(LANGS) == 13       # 12-24 加葡、義、德 (切法還沒量，每格同法文的預設)
    assert len(MATRIX) == 2 * 4 * 13


# ---- 回退：預期的引擎這台／這個收音用不了 → Whisper。切片長度仍看「預期的引擎」(live_expected)，不是最後用的引擎 ----
FALLBACK = {
    # (pref, lang, src, 參數) → 格
    # 12-10 (P143 #2／#12，Andrew「切法結果論、取最佳」)：回退到 Whisper-Medium＋中文＋藍牙也拿 3–7 s (同直接選 Whisper；12-03 藍牙 10 分 10.83 → 8.56%)
    ("sensevoice", "zh", "bt", "sv_on_bt=False"): "whisper:3-7/3-7:7",
    ("sensevoice", "auto", "bt", "sv_on_bt=False"): "whisper:3-7/3-7:7",
    ("sensevoice", "zh", "usb", "sv_available=False"): "whisper:3-7/3-7:7",   # 12-11：USB＋Medium＋中文 3–7 s (三份 USB 母帶重放)
    ("sensevoice", "en", "bt", "sv_on_bt=False"): "whisper:5-7/4-9.5:no",
    ("qwen06", "zh", "bt", "qwen_available=False"): "whisper:3-7/3-7:7",
    ("qwen17", "en", "null", "qwen_available=False"): "whisper:5-7/4-9.5:no",
    ("sensevoice", "fr", "bt", "sv_on_bt=True"): "qwen06:5-7/4-9.5:-",         # 依語系預設：選 SenseVoice＋法文＝Qwen0.6B
    ("sensevoice", "ms", "bt", "sv_on_bt=True"): "whisper:5-7/4-9.5:no",       # 語系不支援 (表上沒有) → 預期就是 whisper：bluez＋外語 → 不切
    ("whisper", "zh", "bt", "sv_on_bt=False"): "whisper:3-7/3-7:7",             # 對照：直接選 Whisper 才有 3–7 s
    # 12-11：藍牙＋日／韓／粵 也 3–7 s (LIVE_CHUNK_LANGS_BT；母帶重放 C 4–9.5 不切 最差)；回退到 Whisper 一樣
    ("sensevoice", "ja", "bt", "sv_on_bt=False"): "whisper:3-7/3-7:7",
    ("sensevoice", "ko", "bt", "sv_on_bt=False"): "qwen06:5-7/4-9.5:-",       # 依語系預設 Qwen0.6B：PI5_LIVE_SV_ON_BT 只管 SenseVoice
    ("sensevoice", "ko", "bt", "qwen_available=False"): "whisper:3-7/3-7:7",   # 這台沒裝 Qwen → Whisper (藍牙韓文 3–7 s)
    ("sensevoice", "yue", "usb", "sv_available=False"): "whisper:5-7/4-9.5:7",   # USB 只有中文改 3–7 s
}


@pytest.mark.parametrize("key", list(FALLBACK), ids=[":".join(k) for k in FALLBACK])
def test_fallback_cells(key):
    pref, lang, src, arg = key
    kw = {arg.split("=")[0]: arg.split("=")[1] == "True"}
    assert cell(pref, lang, SRC[src], MODEL["M"], **kw) == FALLBACK[key]


def test_unknown_source_means_whisper():
    assert vp.live_asr_engine("qwen06", "") == "whisper" and vp.live_asr_engine("sensevoice", "") == "whisper"


# ---- 常數 (改任何一個都要明確改這裡) ----
def test_slicing_constants():
    assert (vp.LIVE_CHUNK_SEC, vp.LIVE_CHUNK_SEC_MEDIUM, vp.FIRST_SLICE_MAX_S) == (8.0, 5.5, 7.0)
    assert vp.LIVE_CHUNK_LANGS == ("zh", "auto")
    assert vp.LIVE_CHUNK_LANGS_BT == ("zh", "auto", "yue", "ja", "ko", "ar")
    assert vp.LIVE_CHUNK_LANGS_USB == ("zh", "auto", "es", "en")
    assert vp.LIVE_CHUNK_LANGS_DIGITAL == ("ko", "es", "yue", "ms", "ar")
    assert vp.slice_bounds(8.0) == (4.0, 9.5) and vp.slice_bounds(8.0, first=True) == (5.0, 7.0)
    assert vp.slice_bounds(5.5) == (3.0, 7.0) and vp.slice_bounds(5.5, first=True) == (3.0, 7.0)
    assert vp.slice_window_bytes(9.5) == 304000 and vp.slice_window_bytes(7.0) == 224000
    from audio_splice import LIVE_SKIP_PEAK, LIVE_SKIP_RMS
    assert (LIVE_SKIP_PEAK, LIVE_SKIP_RMS) == (0.006, 0.0004)


def test_vad_constants():
    assert vp.CPU_VAD_PARAMS == {"threshold": 0.30, "min_silence_duration_ms": 350, "speech_pad_ms": 150}   # voice_pipeline CPU 路徑
    import refine_transcript as rt
    assert rt.VAD_MIN_SILENCE_S == 0.25 and rt.FINE_VAD_MIN_SILENCE_S == 0.1
    assert (rt.ASR_SLICE_MIN_S, rt.ASR_SLICE_MAX_S, rt.ALT_SLICE_SPLIT_S) == (4.0, 9.5, 12.0)
    assert rt.ASR_SEGMENTATION == "pause" and rt.SV_NOISE_MAX_CHARS == 3


def test_whisper_engine_constants():
    from hailo_whisper import engine as he
    assert he.whisper_split_sec("Whisper-Medium.hef") == 7.0 and he.whisper_split_sec("Whisper-Small.hef") == 0.0
    assert he.whisper_split_sec("Whisper-Medium.hef", "fr") == 7.0      # language 參數目前不影響
    assert he._SPLIT_WINDOW == (0.4, 0.6)
    assert he.QUIET_TARGET_PEAK == 0.5 and he.QUIET_MIN_SPEECH_RATIO == 0.3 and round(he.QUIET_FLOOR_RMS, 6) == round(10 ** (-70 / 20), 6)
    assert round(he.SILENCE_RMS, 6) == round(10 ** (-55 / 20), 6)


def test_drop_repeated_tail_default_n_is_5():
    from hailo_whisper import engine as he
    t = "we will report back on friday morning. the next day we report back on friday morning"
    assert he.drop_repeated_tail(t) == "we will report back on friday morning."
    assert he.drop_repeated_tail("we will report back. a b c d") == "we will report back. a b c d"
    assert he.drop_repeated_tail("我們今天討論預算。我們今天討論預算") == "我們今天討論預算。我們今天討論預算"      # 有中日韓字不處理


def test_qwen_no_speech_only_for_fixed_language():
    import qwen_worker
    src = _read("code_dispatcher/qwen_worker.py")
    assert re.search(r"if lang_name and no_speech\(audio\):\s+lang_name = \"\"", src)      # 指定語言才查 VAD；沒語音改自動偵測
    assert qwen_worker.language_name("auto") == ""


def test_whisper_decode_language_table():
    assert [al.whisper_language(l) for l in LANGS] == [None, "zh", "zh", "en", "ja", "ko", "fr", "es", "pt", "it", "de", "id", "ar"]
    assert al.SV_SUPPORTED == frozenset({"auto", "zh", "yue", "en", "ja", "ko"})
    assert [al.sv_language(l) for l in LANGS] == ["auto", "zh", "yue", "en", "ja", "ko"] + ["auto"] * 7


# ---- 原始碼裡寫死的規則 (切片迴圈在 async 的錄音函式裡，沒辦法單獨呼叫，改用原始碼檢查) ----
def test_recording_loop_rules_in_source():
    vsrc = _read("code_dispatcher/voice_pipeline.py")
    assert 'if chunk_sec_bt and str(source_node).startswith("bluez"):' in vsrc          # 藍牙用 chunk_sec_bt
    assert "elif chunk_sec_usb and is_usb_source(source_node):" in vsrc                 # USB 用 chunk_sec_usb (12-11)
    assert "first_slice_pending = pcm16_is_quiet(slice_data)" in vsrc                     # 前一片是靜音片 → 下一片也用短切片
    assert "if pcm_chunk_callback and len(chunk_buffer) >= 16000:" in vsrc                # 片尾：剩 ≥ 16000 bytes (0.5 s) 才送 (is_final)，不到丟掉
    assert "slice_min_s, slice_max_s = slice_bounds(chunk_sec)" in vsrc
    assert "first_min_s, first_max_s = slice_bounds(chunk_sec, first=True)" in vsrc
    msrc = _read("code_dispatcher/meeting_minutes.py")
    assert ("chunk_sec_bt = live_chunk_sec_bt(live_expected, whisper_model, asr_lang, sv_available=ok[\"sv\"], qwen_available=ok[\"qwen\"])"
            in msrc)   # 12-10 起看藍牙時實際會用的引擎 (P143 #2／#12)
    assert ("chunk_sec_usb = live_chunk_sec_usb(live_expected, whisper_model, asr_lang, sv_available=ok[\"sv\"], qwen_available=ok[\"qwen\"])"
            in msrc and "chunk_sec_usb=chunk_sec_usb," in msrc)   # 12-11 USB
    assert "chunk_sec=chunk_sec_digital," in msrc and 'live_split[0] = live_split_override(rec_stats["source"], live_engine, whisper_model, asr_lang)' in msrc
    assert "if live_slice_is_quiet(pcm_np):" in msrc and "len(pcm_bytes) >= 16000" in msrc
