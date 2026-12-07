"""高精度逐字稿的辨識引擎可選 (2026-12-07 Andrew：sensevoice／qwen06／qwen17／whisper)：設定存檔、這一場實際用哪個、
不用 SenseVoice 時每片文字的來源 (沿用即時稿／Qwen3-ASR 重新辨識)、沒有逐字時間的文字怎麼分 token。"""
import os
import sys
import types

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "code_dispatcher"))
sys.modules.setdefault("config", types.SimpleNamespace(WHISPER_MODEL_SIZE="small", WHISPER_DEVICE="cpu", WHISPER_COMPUTE_TYPE="int8",
                                                       DEFAULT_TTS_VOICE="zh-TW-HsiaoChenNeural", DATA_DIR="/tmp"))
import refine_transcript as rt  # noqa: E402

SR = rt.SAMPLE_RATE


def _loud(seconds: float) -> np.ndarray:
    t = np.arange(int(seconds * SR)) / SR
    return (0.3 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)


def test_preference_round_trip_env_and_bad_values(tmp_path, monkeypatch):
    monkeypatch.setattr(rt, "refine_asr_path", lambda: str(tmp_path / "data" / "refine_asr.json"))
    monkeypatch.delenv(rt.REFINE_ASR_ENV, raising=False)
    assert rt.load_refine_asr_preference() == "sensevoice"            # 沒存過：照舊 SenseVoice
    for eng in rt.REFINE_ASR_CHOICES:
        assert rt.save_refine_asr_preference(eng) == eng and rt.load_refine_asr_preference() == eng
    with pytest.raises(ValueError):
        rt.save_refine_asr_preference("gpt")
    (tmp_path / "data" / "refine_asr.json").write_text("{not json", encoding="utf-8")
    assert rt.load_refine_asr_preference() == "sensevoice"            # 壞檔：用預設
    monkeypatch.setenv(rt.REFINE_ASR_ENV, "qwen17")
    assert rt.load_refine_asr_preference() == "qwen17"                # 環境變數優先 (子行程、測試)
    monkeypatch.setenv(rt.REFINE_ASR_ENV, "nonsense")
    assert rt.load_refine_asr_preference() == "sensevoice"


def test_live_text_engine():
    assert rt.live_text_engine(None) == "" and rt.live_text_engine([]) == ""
    assert rt.live_text_engine([{"s": 0, "n": 10, "wtext": "hola"}]) == "whisper"                       # 沒有 eng＝Hailo Whisper
    assert rt.live_text_engine([{"s": 0, "n": 10, "src": "other"}, {"s": 10, "n": 10, "wtext": "好", "eng": "qwen06"}]) == "qwen06"


@pytest.mark.parametrize("pref, live, qwen_reason, want, noted", [
    ("sensevoice", None, None, "sensevoice", False),
    ("sensevoice", [{"s": 0, "n": 1, "wtext": "x", "eng": "qwen06"}], None, "sensevoice", False),
    ("qwen06", None, None, "qwen06", False),                                             # 從母帶重新辨識
    ("qwen17", [{"s": 0, "n": 1, "wtext": "x"}], None, "qwen17", False),                  # 即時稿是 Whisper：照樣重新辨識
    ("qwen06", None, "沒有模型", "sensevoice", True),                                      # 這台沒裝：退 SenseVoice 並說明
    ("qwen06", [{"s": 0, "n": 1, "wtext": "x", "eng": "qwen06"}], "沒有模型", "qwen06", False),   # 沒裝但即時稿就是它：整份沿用
    ("whisper", [{"s": 0, "n": 1, "wtext": "x"}], None, "whisper", False),                # 用 Whisper 即時稿文字
    ("whisper", None, None, "sensevoice", True),                                          # 沒有 Whisper 即時稿：退 SenseVoice 並說明
    ("whisper", [{"s": 0, "n": 1, "wtext": "x", "eng": "qwen06"}], None, "sensevoice", True),
])
def test_resolve_refine_engine(pref, live, qwen_reason, want, noted):
    engine, note = rt.resolve_refine_engine(pref, live, qwen_reason)
    assert engine == want and bool(note) == noted


def test_spread_tokens_chinese_with_embedded_spaces_and_latin():
    text = "好，我們開始 ABC 會議，預算 1,500 元。"
    tokens, times = rt.spread_tokens(text, 0.0, 9.0)
    assert "".join(tokens).strip() == text and len(tokens) == len(times)
    assert " ABC" in tokens and " 1,500" in tokens                       # 英數整個詞一個 token，前面的空白跟著它
    assert len(tokens) >= 14 and times[0] == 0.0 and times[-1] < 9.0      # 中文一個字一個 token，平均分在切片裡
    assert times == sorted(times)
    en, en_t = rt.spread_tokens("Let's review the Q3 budget.", 2.0, 6.0)   # 沒有中日文：照空白分詞
    assert "".join(en).strip() == "Let's review the Q3 budget." and len(en) == 5 and en_t[0] == 2.0
    ko, _ = rt.spread_tokens("오늘 회의를 시작하겠습니다", 0.0, 3.0)           # 韓文有空白：照詞分，不拆字
    assert len(ko) == 3
    assert rt.spread_tokens("", 0.0, 1.0) == ([], [])


def test_decode_alt_engine_reuses_same_engine_live_text():
    samples = _loud(12.0)
    live = [{"s": 0, "n": 6 * SR, "wtext": "第一段。", "eng": "qwen06"},
            {"s": 6 * SR, "n": 6 * SR, "wtext": "第二段。", "eng": "qwen06"}]
    calls, stats = [], {}
    out = rt.decode_alt_engine(samples, "qwen06", live, "zh", stats=stats, transcribe_fn=lambda a, e, lang: calls.append(len(a)) or "不該呼叫")
    assert [d[2] for d in out] == ["第一段。", "第二段。"] and not calls
    assert [(d[0], d[1], d[3]) for d in out] == [(0, 6 * SR, rt.ALT_LANG_TAG), (6 * SR, 12 * SR, rt.ALT_LANG_TAG)]
    assert all(len(d[4]) == len(d[5]) and "".join(d[4]).strip() == d[2] for d in out)   # 字數和時間一一對應
    assert stats == {"reused_slices": 2, "decoded_slices": 0}


def test_decode_alt_engine_redecodes_other_engine_and_skips_quiet_slices():
    samples = np.concatenate([_loud(6.0), np.zeros(6 * SR, dtype=np.float32), _loud(6.0)])
    live = [{"s": 0, "n": 6 * SR, "wtext": "whisper 的字"},                 # 即時稿是 Hailo Whisper (沒有 eng)
            {"s": 6 * SR, "n": 6 * SR, "src": "other"},                     # 靜音片
            {"s": 12 * SR, "n": 6 * SR, "wtext": "whisper 的字 2"}]
    calls, stats, prog = [], {}, []
    out = rt.decode_alt_engine(samples, "qwen17", live, "zh", on_progress=prog.append, stats=stats,
                               transcribe_fn=lambda a, e, lang: calls.append((len(a), e, lang)) or f"千問 {len(calls)}")
    assert calls == [(6 * SR, "qwen17", "zh"), (6 * SR, "qwen17", "zh")]      # 靜音片不送
    assert [(d[0], d[2]) for d in out] == [(0, "千問 1"), (12 * SR, "千問 2")]
    assert stats == {"reused_slices": 0, "decoded_slices": 3} and prog[-1] == pytest.approx(1.0)


def test_decode_alt_engine_fills_missing_slices_of_same_engine():
    samples = _loud(12.0)
    live = [{"s": 0, "n": 6 * SR, "wtext": "有字", "eng": "qwen06"},
            {"s": 6 * SR, "n": 6 * SR, "src": "other"}]                      # 這片即時稿失敗沒留字：補辨識
    out = rt.decode_alt_engine(samples, "qwen06", live, "auto", transcribe_fn=lambda a, e, lang: "補上的")
    assert [d[2] for d in out] == ["有字", "補上的"]


def test_decode_alt_engine_whisper_only_uses_live_text():
    samples = _loud(12.0)
    live = [{"s": 0, "n": 6 * SR, "wtext": "hola"}, {"s": 6 * SR, "n": 6 * SR, "src": "other"}]

    def never(a, e, lang):
        raise AssertionError("Whisper 不重跑")
    out = rt.decode_alt_engine(samples, "whisper", live, "es", transcribe_fn=never)
    assert [(d[0], d[2]) for d in out] == [(0, "hola")]


def test_decode_alt_engine_stops_and_uses_pause_slices_without_live(monkeypatch):
    samples = _loud(12.0)
    monkeypatch.setattr(rt, "pause_slices", lambda s: [(0, 6 * SR), (6 * SR, 12 * SR)])
    out = rt.decode_alt_engine(samples, "qwen06", None, "zh", transcribe_fn=lambda a, e, lang: "重新辨識")
    assert [(d[0], d[1], d[2]) for d in out] == [(0, 6 * SR, "重新辨識"), (6 * SR, 12 * SR, "重新辨識")]
    assert rt.decode_alt_engine(samples, "qwen06", None, "zh", should_stop=lambda: True, transcribe_fn=lambda a, e, lang: "x") is None


def test_decode_alt_engine_splits_long_tail_slice(monkeypatch):
    samples = _loud(40.0)
    live = [{"s": 0, "n": 6 * SR, "wtext": "有字", "eng": "qwen06"},
            {"s": 6 * SR, "n": 34 * SR, "src": "tail"}]                     # 尾端逾時沒轉完：load_live_asr 補的一大片
    seen = []
    out = rt.decode_alt_engine(samples, "qwen06", live, "zh", transcribe_fn=lambda a, e, lang: seen.append(len(a)) or "尾巴")
    assert len(seen) >= 4 and max(seen) <= int(rt.ASR_SLICE_MAX_S * SR) and sum(seen) == 34 * SR   # 切成 4–9.5 s 一段一段送
    assert out[0][2] == "有字" and [d[2] for d in out[1:]] == ["尾巴"] * len(seen)
    assert out[1][0] == 6 * SR and out[-1][1] == 40 * SR and all(a[1] == b[0] for a, b in zip(out[1:], out[2:]))   # 位置接得起來


def test_preference_defaults_when_config_is_not_importable(monkeypatch):
    """高精度稿子行程的情況：import 不到 config → 只能靠環境變數 (主行程帶進去)，沒有就用預設，不能整個失敗。"""
    def no_config():
        raise ModuleNotFoundError("No module named 'config'")
    monkeypatch.setattr(rt, "refine_asr_path", no_config)
    monkeypatch.delenv(rt.REFINE_ASR_ENV, raising=False)
    assert rt.load_refine_asr_preference() == "sensevoice"
    monkeypatch.setenv(rt.REFINE_ASR_ENV, "qwen06")
    assert rt.load_refine_asr_preference() == "qwen06"


def test_refine_launch_passes_engine_to_child():
    """主行程啟動高精度稿子行程時一定要帶 PI5_REFINE_ASR_ENGINE (看原始碼：這一行拿掉，設定就不會生效)。"""
    src = open(os.path.join(os.path.dirname(__file__), "..", "code_dispatcher", "main.py"), encoding="utf-8").read()
    assert "refine_transcript.REFINE_ASR_ENV: await asyncio.to_thread(refine_transcript.load_refine_asr_preference)" in src
