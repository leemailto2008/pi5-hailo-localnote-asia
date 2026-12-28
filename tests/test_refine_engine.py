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


def test_decode_alt_engine_redecodes_other_engine_and_skips_quiet_slices(monkeypatch):
    monkeypatch.setattr(rt, "REFINE_QWEN_GROUP_S", {})             # 不合併時的行為 (合併＋靜音片另外測)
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
    monkeypatch.setattr(rt, "REFINE_QWEN_GROUP_S", {})             # 這裡只看 pause_slices (合併另外測)
    monkeypatch.setattr(rt, "pause_slices", lambda s: [(0, 6 * SR), (6 * SR, 12 * SR)])
    out = rt.decode_alt_engine(samples, "qwen06", None, "zh", transcribe_fn=lambda a, e, lang: "重新辨識")
    assert [(d[0], d[1], d[2]) for d in out] == [(0, 6 * SR, "重新辨識"), (6 * SR, 12 * SR, "重新辨識")]
    assert rt.decode_alt_engine(samples, "qwen06", None, "zh", should_stop=lambda: True, transcribe_fn=lambda a, e, lang: "x") is None


def test_group_slices_merges_adjacent_up_to_limit():
    s = [(0, 5 * SR), (5 * SR, 10 * SR), (10 * SR, 15 * SR), (15 * SR, 20 * SR), (20 * SR, 25 * SR), (25 * SR, 30 * SR)]
    assert rt.group_slices(s, 25) == [(0, 25 * SR), (25 * SR, 30 * SR)]
    assert rt.group_slices(s, 12) == [(0, 10 * SR), (10 * SR, 20 * SR), (20 * SR, 30 * SR)]
    assert rt.group_slices([(0, 5 * SR), (6 * SR, 9 * SR)], 25) == [(0, 5 * SR), (6 * SR, 9 * SR)]          # 中間有空隙不合併
    assert rt.group_slices([(0, 30 * SR), (30 * SR, 35 * SR)], 25) == [(0, 30 * SR), (30 * SR, 35 * SR)]    # 單片已超過自成一組
    assert rt.group_slices([], 25) == []


def test_decode_alt_engine_groups_slices_only_when_redecoding(monkeypatch):
    """PI5_REFINE_QWEN_GROUP_S (預設 0＝不合併)：Qwen3-ASR 重新辨識時相鄰即時切片合併送；沿用同一個模型的即時稿時不合併。"""
    samples = _loud(30.0)
    live = [{"s": i * 5 * SR, "n": 5 * SR, "wtext": f"w{i}"} for i in range(6)]          # 即時稿是 Hailo Whisper
    seen = []
    fn = lambda a, e, lang: seen.append(len(a) // SR) or "字"   # noqa: E731
    stats = {}
    monkeypatch.setattr(rt, "REFINE_QWEN_GROUP_S", {})
    rt.decode_alt_engine(samples, "qwen17", live, "zh", stats=stats, transcribe_fn=fn)
    assert seen == [5] * 6 and stats == {"reused_slices": 0, "decoded_slices": 6}         # 預設照舊
    monkeypatch.setattr(rt, "REFINE_QWEN_GROUP_S", {"*": 25.0})
    seen.clear(); stats.clear()
    out = rt.decode_alt_engine(samples, "qwen17", live, "zh", stats=stats, transcribe_fn=fn)
    assert seen == [25, 5] and [(d[0], d[1]) for d in out] == [(0, 25 * SR), (25 * SR, 30 * SR)]
    assert stats == {"reused_slices": 0, "decoded_slices": 6, "groups": 2}
    same = [dict(x, eng="qwen17") for x in live]
    seen.clear()
    out = rt.decode_alt_engine(samples, "qwen17", same, "zh", transcribe_fn=fn)
    assert not seen and [d[2] for d in out] == [f"w{i}" for i in range(6)]                 # 沿用：不合併、不重跑
    monkeypatch.setattr(rt, "REFINE_QWEN_GROUP_S", {"*": 15.0})
    seen.clear()
    rt.decode_alt_engine(_loud(60.0), "qwen06", [{"s": 0, "n": 60 * SR, "src": "tail"}], "zh", transcribe_fn=fn)
    assert len(seen) > 1 and max(seen) <= 15                                                  # 一大片照舊照停頓切開


def test_grouping_keeps_quiet_slices_out(monkeypatch):
    """合併時靜音片照舊不送，也不把前後的片接起來。"""
    monkeypatch.setattr(rt, "REFINE_QWEN_GROUP_S", {"zh": 25.0})
    samples = np.concatenate([_loud(6.0), _loud(6.0), np.zeros(6 * SR, dtype=np.float32), _loud(6.0)])
    live = [{"s": i * 6 * SR, "n": 6 * SR, "wtext": "x"} for i in range(4)]
    seen = []
    rt.decode_alt_engine(samples, "qwen17", live, "zh", transcribe_fn=lambda a, e, lang: seen.append(len(a) // SR) or "字")
    assert seen == [12, 6]


def test_group_seconds_default_per_language():
    """12-12 qgab 量出來的預設：中文 15 s、英西法 25 s、日文和沒量過的語系不合併；環境變數設 0 可全部關掉。"""
    d = rt.parse_group_seconds(rt.REFINE_QWEN_GROUP_DEFAULT)
    assert d == {"zh": 15.0, "en": 25.0, "es": 25.0, "fr": 25.0}
    assert all(d.get(x, d.get("*", 0.0)) == 0.0 for x in ("ja", "ko", "yue", "ms", "ar", "auto"))
    assert rt.parse_group_seconds("0") == {"*": 0.0}


def test_group_seconds_setting_per_language(monkeypatch):
    assert rt.parse_group_seconds("") == {} and rt.parse_group_seconds("15") == {"*": 15.0}
    assert rt.parse_group_seconds("zh=15, yue=15,en=0") == {"zh": 15.0, "yue": 15.0, "en": 0.0}
    assert rt.parse_group_seconds("zh=15,ja=abc,*=8") == {"zh": 15.0, "*": 8.0}          # 看不懂的略過
    monkeypatch.setattr(rt, "REFINE_QWEN_GROUP_S", {"zh": 15.0, "*": 0.0})
    assert rt.group_seconds_for("zh") == 15.0 and rt.group_seconds_for("en") == 0.0
    monkeypatch.setattr(rt, "REFINE_QWEN_GROUP_S", {})
    assert rt.group_seconds_for("zh") == 0.0                                                 # 預設不合併
    samples = _loud(30.0)
    live = [{"s": i * 5 * SR, "n": 5 * SR, "wtext": f"w{i}"} for i in range(6)]
    seen = []
    fn = lambda a, e, lang: seen.append(len(a) // SR) or "字"   # noqa: E731
    monkeypatch.setattr(rt, "REFINE_QWEN_GROUP_S", {"zh": 15.0})
    rt.decode_alt_engine(samples, "qwen17", live, "zh", transcribe_fn=fn)
    assert seen == [15, 15]
    seen.clear()
    rt.decode_alt_engine(samples, "qwen17", live, "en", transcribe_fn=fn)
    assert seen == [5] * 6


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


def test_refine_language_preference_and_follow(tmp_path, monkeypatch):
    """12-07 Andrew：即時稿、高精度稿的語系要能分別指定。預設 follow＝照這場錄音時的語系；引擎和語系存同一個檔、各改各的。"""
    monkeypatch.setattr(rt, "refine_asr_path", lambda: str(tmp_path / "data" / "refine_asr.json"))
    monkeypatch.delenv(rt.REFINE_ASR_ENV, raising=False)
    monkeypatch.delenv(rt.REFINE_LANG_ENV, raising=False)
    assert rt.load_refine_asr_language() == "follow"                       # 沒存過：照錄音時的語系 (原本的行為)
    rt.save_refine_asr_preference(language="zh")
    assert rt.load_refine_asr_language() == "zh" and rt.load_refine_asr_preference() == "sensevoice"   # 只改語系，引擎照舊
    rt.save_refine_asr_preference("qwen17")
    assert rt.load_refine_asr_preference() == "qwen17" and rt.load_refine_asr_language() == "zh"       # 只改引擎，語系照舊
    rt.save_refine_asr_preference(engine="qwen06", language="follow")
    assert (rt.load_refine_asr_preference(), rt.load_refine_asr_language()) == ("qwen06", "follow")
    with pytest.raises(ValueError):
        rt.save_refine_asr_preference(language="klingon")
    monkeypatch.setenv(rt.REFINE_LANG_ENV, "ja")                           # 主行程帶給子行程的值優先
    assert rt.load_refine_asr_language() == "ja"
    monkeypatch.setenv(rt.REFINE_LANG_ENV, "nonsense")
    assert rt.load_refine_asr_language() == "follow"
    # 這一場實際用的語系
    assert rt.refine_language("es", "follow") == "es" and rt.refine_language("auto", "zh") == "zh"
    assert rt.refine_language("en", "bogus") == "en" and rt.refine_language("zh", "auto") == "auto"
    assert set(rt.REFINE_LANG_CHOICES) == {"follow", "auto", "zh", "yue", "en", "ja", "ko", "fr", "es", "pt", "it", "de", "ms", "ar"}


def test_refine_launch_passes_language_to_child_and_api_accepts_either_field():
    """子行程讀不到設定檔：語系也要由主行程用環境變數帶進去；API 的 engine／language 各自可省略。"""
    src = open(os.path.join(os.path.dirname(__file__), "..", "code_dispatcher", "main.py"), encoding="utf-8").read()
    assert "refine_transcript.REFINE_LANG_ENV: await asyncio.to_thread(refine_transcript.load_refine_asr_language)" in src
    assert "refine_transcript.save_refine_asr_preference, req.engine, req.language" in src


def test_refine_uses_own_language_and_drops_live_results(tmp_path, monkeypatch):
    """高精度稿另外指定語系時：即時稿的辨識結果 (照錄音時的語系出的) 不沿用，從母帶重新辨識；結果記下兩個語系。"""
    import numpy as np
    seen = {}

    def fake_transcribe(samples, should_stop=None, on_progress=None, live_slices=None, stats=None, whisper_live=None,
                        language="", engine="sensevoice"):
        seen.update(live_slices=live_slices, whisper_live=whisper_live, language=language, engine=engine)
        return None   # 當作被中止：refine 直接交出 stopped 結果，不必跑分說話人

    monkeypatch.setattr(rt, "check_available", lambda: None)
    monkeypatch.setattr(rt, "load_audio", lambda p: np.zeros(16000 * 12, dtype=np.float32))
    monkeypatch.setattr(rt, "live_asr_language", lambda p: "auto")
    monkeypatch.setattr(rt, "transcribe", fake_transcribe)
    live_sv = [{"s": 0, "n": 16000 * 12, "src": "sv", "tokens": ["好"], "ts": [0.5], "text": "好"}]
    live_txt = [{"s": 0, "n": 16000 * 12, "wtext": "好", "eng": "qwen06"}]
    monkeypatch.setattr(rt, "load_live_asr", lambda path, n, suffix=rt.LIVE_ASR_SUFFIX: live_sv if suffix == rt.LIVE_ASR_SUFFIX else live_txt)
    import qwen_worker
    monkeypatch.setattr(qwen_worker, "check_available", lambda engine: None)

    # 1. follow：照錄音時的語系，沿用即時 SenseVoice 結果 (原本的行為)
    monkeypatch.setenv(rt.REFINE_ASR_ENV, "sensevoice")
    monkeypatch.setenv(rt.REFINE_LANG_ENV, "follow")
    out = rt.refine("x.ogg")
    assert out["asr_language"] == "auto" and out["asr_language_recorded"] == "auto" and seen["live_slices"] is live_sv and seen["language"] == "auto"
    # 2. 另外指定中文：不沿用即時 SenseVoice 結果，用 zh 重新辨識
    monkeypatch.setenv(rt.REFINE_LANG_ENV, "zh")
    out = rt.refine("x.ogg")
    assert out["asr_language"] == "zh" and out["asr_language_recorded"] == "auto"
    assert seen["live_slices"] is None and seen["whisper_live"] is None and seen["language"] == "zh" and seen["engine"] == "sensevoice"
    assert "語系另外指定 zh" in out["asr"]
    # 3. 另外指定＋Qwen3-ASR (即時稿也是同一個模型)：語系不同就不沿用即時稿文字，重新辨識
    monkeypatch.setattr(rt, "load_live_asr", lambda path, n, suffix=rt.LIVE_ASR_SUFFIX: None if suffix == rt.LIVE_ASR_SUFFIX else live_txt)
    monkeypatch.setenv(rt.REFINE_ASR_ENV, "qwen06")
    monkeypatch.setenv(rt.REFINE_LANG_ENV, "en")
    out = rt.refine("x.ogg")
    assert seen["engine"] == "qwen06" and seen["whisper_live"] is None and seen["language"] == "en" and "從母帶重新辨識" in out["asr"]
    monkeypatch.setenv(rt.REFINE_LANG_ENV, "follow")                       # 對照：同語系就沿用
    out = rt.refine("x.ogg")
    assert seen["engine"] == "qwen06" and seen["whisper_live"] is live_txt and "沿用即時稿文字" in out["asr"]
    # 4. 另外指定＋Whisper：即時稿文字不能用，改用 SenseVoice 並說明
    monkeypatch.setattr(rt, "load_live_asr", lambda path, n, suffix=rt.LIVE_ASR_SUFFIX: None if suffix == rt.LIVE_ASR_SUFFIX else [{"s": 0, "n": 16000 * 12, "wtext": "hola"}])
    monkeypatch.setenv(rt.REFINE_ASR_ENV, "whisper")
    monkeypatch.setenv(rt.REFINE_LANG_ENV, "zh")
    out = rt.refine("x.ogg")
    assert seen["engine"] == "sensevoice" and "不同" in out["asr_engine_note"]
    # 5. 另外指定 SenseVoice 不支援的語系 (fr)＋SenseVoice：P145 方案 b (P222 D-1) 高精度稿語系改回錄音時的 (auto)，即時稿文字照用
    monkeypatch.setenv(rt.REFINE_ASR_ENV, "sensevoice")
    monkeypatch.setenv(rt.REFINE_LANG_ENV, "fr")
    out = rt.refine("x.ogg")
    assert seen["engine"] == "sensevoice" and seen["language"] == "auto" and seen["whisper_live"] is not None
    assert out["asr_language"] == "auto" and "改回錄音時的語系" in out["asr_engine_note"]


def test_refine_can_be_switched_off(monkeypatch, tmp_path):
    """12-08 Andrew：高精度逐字稿的選項多一個「關閉」(只用即時逐字稿)。off 不是引擎：另存 enabled，引擎留著上次選的。"""
    monkeypatch.setattr(rt, "refine_asr_path", lambda: str(tmp_path / "data" / "refine_asr.json"))
    monkeypatch.delenv(rt.REFINE_ASR_ENV, raising=False)
    monkeypatch.delenv(rt.REFINE_LANG_ENV, raising=False)
    assert rt.load_refine_enabled() and rt.load_refine_asr_setting() == "sensevoice"          # 沒存過＝開
    assert rt.save_refine_asr_preference("qwen06") == "qwen06"
    assert rt.save_refine_asr_preference(rt.REFINE_ASR_OFF) == "off"
    assert not rt.load_refine_enabled() and rt.load_refine_asr_setting() == "off"
    assert rt.load_refine_asr_preference() == "qwen06"                                        # 引擎還是引擎，子行程看不到 off
    assert rt.save_refine_asr_preference(language="en") == "off"                              # 只改語系：照舊關著
    assert not rt.load_refine_enabled() and rt.load_refine_asr_language() == "en"
    assert rt.save_refine_asr_preference("sensevoice") == "sensevoice"                        # 選引擎＝打開
    assert rt.load_refine_enabled() and rt.load_refine_asr_setting() == "sensevoice" and rt.load_refine_asr_language() == "en"
    with pytest.raises(ValueError):
        rt.save_refine_asr_preference("nope")


def test_refine_enabled_defaults_on_for_old_or_broken_settings(monkeypatch, tmp_path):
    """舊設定檔 (沒有 enabled)、壞檔、子行程 import 不到 config：都當成開 (原本的行為)。"""
    p = tmp_path / "data" / "refine_asr.json"
    p.parent.mkdir(parents=True)
    monkeypatch.setattr(rt, "refine_asr_path", lambda: str(p))
    monkeypatch.delenv(rt.REFINE_ASR_ENV, raising=False)
    p.write_text('{"engine": "qwen17", "language": "follow"}', encoding="utf-8")
    assert rt.load_refine_enabled() and rt.load_refine_asr_setting() == "qwen17"
    p.write_text("{not json", encoding="utf-8")
    assert rt.load_refine_enabled()

    def no_config():
        raise ModuleNotFoundError("No module named 'config'")
    monkeypatch.setattr(rt, "refine_asr_path", no_config)
    assert rt.load_refine_enabled()


def test_main_and_ui_honour_refine_off():
    """看原始碼：關閉時不自動啟動、手動啟動回 409、狀態帶 disabled；網頁只有高精度逐字稿那個選單有「關閉」。"""
    root = os.path.join(os.path.dirname(__file__), "..", "code_dispatcher")
    main_src = open(os.path.join(root, "main.py"), encoding="utf-8").read()
    assert main_src.count("if not AUTO_REFINE or _refine_off():") == 1                        # 紀要整理中提早開始
    flat = " ".join(main_src.split())                                                         # 會議整理完
    assert 'if _refine_off(): print(f"[AutoRefine] 略過 {job_id}：高精度逐字稿已關閉' in flat
    assert "raise HTTPException(status_code=409, detail=REFINE_OFF_DETAIL)" in main_src       # POST /api/refine
    assert 'snap["disabled"] = not await asyncio.to_thread(refine_transcript.load_refine_enabled)' in main_src
    assert '"refine_engine": refine_transcript.load_refine_asr_setting()' in main_src
    ui = open(os.path.join(root, "ui.html"), encoding="utf-8").read()
    assert "fillAsrEngineSelect(rsel, cfg, refineAsr, REFINE_OFF_OPTION)" in ui
    assert "fillAsrEngineSelect(sel, cfg, liveAsr);" in ui                                    # 即時逐字稿選單沒有「關閉」
    assert "關閉（只用即時逐字稿）" in ui and "|| refineOff;" in ui


def test_feedback_attaches_refined_transcript_only_for_this_job():
    """P127 審查：高精度逐字稿關閉後 _refine_job 留著上一場的結果，Issue 回報「# job m_BBB」底下附了 m_AAA 的高精度稿。
    main 不能在測試裡 import (會建資料夾)，看原始碼：要比對 job 才附。"""
    import os
    src = open(os.path.join(os.path.dirname(__file__), "..", "code_dispatcher", "main.py"), encoding="utf-8").read()
    body = src[src.index("def _feedback_transcript()"):src.index("@app.post(\"/api/feedback\"")]
    flat = " ".join(body.split())
    assert 'if ref.get("result") and ref.get("job") == job_now:' in flat
    assert 'job_now = st.job or (res.job if res else "")' in flat
