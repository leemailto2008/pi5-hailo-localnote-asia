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


def test_retime_tokens_borrows_reference_times():
    """字用選定引擎 (Qwen3-ASR) 的，時間借參考辨識 (SenseVoice)：同音字、數字寫法不同的地方在前後對上的字之間平均分。"""
    # 參考：「請李協力跟對方確認」4.0 s 起每字 0.25 s，中間停頓 2 s 後「第二個議題」
    ref = [(4.0 + 0.25 * i, ch) for i, ch in enumerate("請李協力跟對方確認")] + [(8.5 + 0.25 * i, ch) for i, ch in enumerate("第2個議題")]
    text = "請理協理跟對方確認。第二個議題"
    tokens, times = rt.retime_tokens(text, 3.0, 10.0, ref)
    assert "".join(tokens) == text and len(tokens) == len(times) and times == sorted(times)
    at = dict(zip(tokens, times))
    assert at["請"] == pytest.approx(4.0) and at["跟"] == pytest.approx(5.0) and at["認"] == pytest.approx(6.0)
    assert 4.0 < times[1] < 4.5 and 4.5 < times[3] < 5.0            # 「理」(參考是李／力)：在前後對上的字之間
    assert at["第"] == pytest.approx(8.5)                             # 停頓後的字拿到停頓後的時間 (平均分會落在停頓裡)
    assert 8.5 < times[tokens.index("二")] < at["個"] == pytest.approx(9.0)   # 二／2 寫法不同：夾在第、個之間
    assert 6.0 <= at["。"] <= 8.5


def test_retime_tokens_edges_stay_next_to_speech_and_fall_back():
    ref = [(5.0 + 0.2 * i, ch) for i, ch in enumerate("我們開始今天的週會")]
    tokens, times = rt.retime_tokens("好，我們開始今天的週會。謝謝", 0.0, 9.5, ref)
    assert times[0] == pytest.approx(5.0 - 2 * rt.RETIME_EDGE_STEP_S)      # 開頭沒對上的「好，」貼在「我」前面，不散到 0 s
    assert times[-1] == pytest.approx(5.0 + 0.2 * 8 + 3 * rt.RETIME_EDGE_STEP_S)   # 結尾「。謝謝」貼在「會」後面
    assert all(0.0 <= t <= 9.5 for t in times) and times == sorted(times)
    # 對不上 (不同語言、參考是底噪)：照平均分
    assert rt.retime_tokens("好，我們開始", 0.0, 6.0, [(1.0, "the"), (2.0, "meeting")]) == rt.spread_tokens("好，我們開始", 0.0, 6.0)
    assert rt.retime_tokens("好，我們開始", 0.0, 6.0, []) == rt.spread_tokens("好，我們開始", 0.0, 6.0)
    assert rt.retime_tokens("", 0.0, 6.0, ref) == ([], [])
    # 英文：SenseVoice 的 token 是詞片 (▁the、meet、ing)，逐字比對不分大小寫
    en_ref = [(1.0, "▁the"), (1.4, "▁meet"), (1.7, "ing"), (2.5, "▁starts"), (3.2, "▁now")]
    en_tokens, en_times = rt.retime_tokens("The meeting starts now.", 0.0, 5.0, en_ref)
    assert "".join(en_tokens).strip() == "The meeting starts now." and en_times == pytest.approx([1.0, 1.4, 2.5, 3.2])


def test_retime_decoded_uses_absolute_times_across_different_slice_grids():
    # 參考 (SenseVoice) 的切片位置跟選定引擎的不同：參考 0–8 s、8–16 s；選定引擎 0–4 s、4–16 s
    ref = [(0, 8 * SR, "好我們開始第一個", "<|zh|>", list("好我們開始第一個"), [1.0, 1.3, 1.6, 1.9, 2.2, 5.0, 5.3, 5.6]),
           (8 * SR, 16 * SR, "議題是供應商", "<|zh|>", list("議題是供應商"), [0.5 + 0.3 * i for i in range(6)])]
    alt = [(0, 4 * SR, "好，我們開始。", rt.ALT_LANG_TAG, [], []), (4 * SR, 16 * SR, "第一個議題是供應商。", rt.ALT_LANG_TAG, [], [])]
    out = rt.retime_decoded(alt, ref)
    assert [d[2] for d in out] == ["好，我們開始。", "第一個議題是供應商。"]
    t0 = dict(zip(out[0][4], out[0][5]))
    assert t0["好"] == pytest.approx(1.0) and t0["始"] == pytest.approx(2.2)                  # 時間相對各自的切片開頭
    t1 = dict(zip(out[1][4], out[1][5]))
    assert t1["第"] == pytest.approx(5.0 - 4.0) and t1["議"] == pytest.approx(8.5 - 4.0)      # 參考兩片的字都用得到
    assert all(len(d[4]) == len(d[5]) and "".join(d[4]) == d[2] for d in out)


def test_retime_tokens_unmatched_run_splits_at_punctuation_across_a_pause():
    """12-07 .229 實例：參考 (SenseVoice) 把「請李協理」聽成「情禮協力」，「。請理」對不上；前一句結尾到「協」隔了 2 秒停頓。
    平均分時「請理」落在停頓前 (分給前一個說話人)；有標點＋停頓 → 「。」跟著前一句，「請理」貼在「協」前面。"""
    ref = ([(10.0 + 0.25 * i, ch) for i, ch in enumerate("良率是90%")]                      # 90% 的「%」10.0+1.25
           + [(13.5 + 0.25 * i, ch) for i, ch in enumerate("情禮協力跟對方確認")])        # 協 14.0
    tokens, times = rt.retime_tokens("良率是百分之九十。請理協理跟對方確認", 9.0, 17.0, ref)
    i_dot, i_qing, i_xie = tokens.index("。"), tokens.index("請"), tokens.index("協")
    assert times[i_xie] == pytest.approx(14.0)
    assert times[i_qing] == pytest.approx(14.0 - 2 * rt.RETIME_EDGE_STEP_S)                 # 請、理 貼在「協」前面
    assert times[i_qing + 1] == pytest.approx(14.0 - rt.RETIME_EDGE_STEP_S)
    assert times[i_dot] < 12.5 and times[i_dot] < times[i_qing] and times == sorted(times)   # 「。」留在前一句那邊
    # 沒有停頓 (前後對上的字只隔 0.5 s)：照舊平均分
    close = [(1.0, "好"), (1.5, "們")]
    _toks, tms = rt.retime_tokens("好，我們", 0.0, 3.0, close)
    assert tms == pytest.approx([1.0, 1.0 + 0.5 / 3, 1.0 + 1.0 / 3, 1.5])


def test_retime_tokens_equal_length_substitution_borrows_time_one_to_one():
    """12-07 .229 實例 (Whisper 即時稿，沒有標點)：「…良率是90請李協理…」，參考聽成「情禮協力」。
    等長的替換是同音字：請↔情、李↔禮 一對一借時間 (停頓後)；平均分時「請」會落在停頓前、分給前一個說話人。"""
    ref = ([(10.0 + 0.25 * i, ch) for i, ch in enumerate("良率是90")]                 # 0 在 11.0
           + [(13.5 + 0.25 * i, ch) for i, ch in enumerate("情禮協力跟對方確認")])   # 情 13.5、禮 13.75、協 14.0
    tokens, times = rt.retime_tokens("良率是90請李協理跟對方確認", 9.0, 17.0, ref)
    at = dict(zip(tokens, times))
    assert at["請"] == pytest.approx(13.5) and at["李"] == pytest.approx(13.75) and at["協"] == pytest.approx(14.0)
    assert at["理"] == pytest.approx(14.25) and times == sorted(times)                 # 理↔力 也是一對一
    # 只有替換、沒有任何完全相同的字：不是同一段話，照平均分
    assert rt.retime_tokens("甲乙丙丁", 0.0, 4.0, [(1.0, "子"), (2.0, "丑"), (3.0, "寅"), (3.5, "卯")]) == rt.spread_tokens("甲乙丙丁", 0.0, 4.0)


def test_retime_tokens_matches_traditional_text_against_simplified_reference():
    """12-07 .229 實例：SenseVoice 的原始 token 是簡體，Qwen3-ASR 的字已轉成台灣繁體。不統一字體時 14 個 token 只有 4 個字相同
    (不到三成) → 整片退回平均分，「請理」排在切片開頭 (停頓前)、分給前一個說話人。"""
    pytest.importorskip("opencc")
    ref = [(21.80, "。"), (22.88, "情"), (23.06, "礼"), (23.36, "协"), (23.48, "力"), (23.72, "跟"), (23.90, "对"), (24.02, "方"),
           (24.26, "确"), (24.44, "认"), (24.68, "，"), (24.98, "周"), (25.16, "五"), (25.40, "回"), (25.52, "报"), (26.30, "。")]
    tokens, times = rt.retime_tokens("請理協理跟對方確認週五回報。", 21.76, 26.68, ref)
    at = dict(zip(tokens, times))
    assert at["請"] == pytest.approx(22.88) and at["協"] == pytest.approx(23.36)      # 請↔情 (等長替換)、協↔协 (繁簡)
    assert at["對"] == pytest.approx(23.90) and at["週"] == pytest.approx(24.98) and at["報"] == pytest.approx(25.52)
    assert min(times) >= 22.8                                                          # 沒有字落在 22.9 s 之前的停頓裡
    assert rt._align_key("協理，對 ABC") == "协理对abc"
