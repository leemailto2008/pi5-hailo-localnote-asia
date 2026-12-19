"""12-19：SenseVoice＋語系自動，Whisper 還沒載好時先跳過比對 (ForeignLangGuard.defer)，載好後補比對前面跳過的片。
原本第一片同步等 Whisper 載入 (.228 英文 3 分第一段字約 12 s)；前兩片本來就不可能換字 (foreign_mode 要 ≥3 票)。"""
import sys
import types

import numpy as np

sys.modules.setdefault("config", types.SimpleNamespace(WHISPER_MODEL_SIZE="small", WHISPER_DEVICE="cpu", WHISPER_COMPUTE_TYPE="int8",
                                                       DEFAULT_TTS_VOICE="zh-TW-HsiaoChenNeural", DATA_DIR="/nonexistent-defer"))
import stt_worker as stw  # noqa: E402
import sv_lang_guard as g  # noqa: E402
import sv_worker as svw  # noqa: E402
import voice_pipeline as vp  # noqa: E402

DE_SV = "Then the high Schule offen to Morgen fruh"
DE_WH = "Dann ist die Schule morgen früh geöffnet."
AUDIO = np.zeros(16000, dtype=np.float32)


def _sv(monkeypatch, lang="<|en|>", text=DE_SV):
    monkeypatch.setattr(svw.sv_worker, "transcribe", lambda a: {"text": text, "raw_text": text, "lang": lang,
                                                                "emotion": "<|EMO_UNKNOWN|>", "tokens": ["x"], "timestamps": [0.1]})
    monkeypatch.setattr(vp, "speech_to_text", lambda *a, **k: "不該呼叫")


def test_defer_until_ready_and_at_most_defer_max():
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    outs = [{} for _ in range(g.DEFER_MAX + 1)]
    assert [guard.defer(AUDIO, "<|en|>", "t", o) for o in outs] == [True] * g.DEFER_MAX + [False]
    assert all(o.get("probe_deferred") for o in outs[:g.DEFER_MAX]) and "probe_deferred" not in outs[-1]
    assert len(guard.take_pending()) == g.DEFER_MAX and guard.take_pending() == []
    guard.whisper_ready.set()
    assert guard.defer(AUDIO, "<|en|>", "t", {}) is False


def test_first_slices_return_sensevoice_without_waiting_for_whisper(monkeypatch):
    _sv(monkeypatch)
    calls = []
    monkeypatch.setattr(stw.stt_worker, "transcribe", lambda a, language=None: calls.append(1) or {"text": DE_WH})
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    out = {}
    assert vp.speech_to_text_live(AUDIO, "sensevoice", sv_out=out, lang_guard=guard) == DE_SV
    assert calls == [] and out.get("probe_deferred") and "wtext" not in out


def test_backfill_after_ready_writes_wtext_to_rec_and_votes(monkeypatch):
    _sv(monkeypatch)
    calls = []
    monkeypatch.setattr(stw.stt_worker, "transcribe", lambda a, language=None: calls.append(language) or {"text": DE_WH})
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    first, rec = {}, {"src": "sv"}
    vp.speech_to_text_live(AUDIO, "sensevoice", sv_out=first, lang_guard=guard)
    first["_rec"] = rec                                    # meeting_minutes 掛上切片紀錄
    guard.whisper_ready.set()
    second, third = {}, {}
    vp.speech_to_text_live(AUDIO, "sensevoice", sv_out=second, lang_guard=guard)   # 第二片也先跳 (每場前 DEFER_MAX 片)
    assert calls == [] and second.get("probe_deferred")
    vp.speech_to_text_live(AUDIO, "sensevoice", sv_out=third, lang_guard=guard)
    assert calls == [None, None, None]                     # 第三片：先補前兩片、再比對這一片 (自動偵測語言)
    assert first["wtext"] == DE_WH and rec["wtext"] == DE_WH and second["wtext"] == DE_WH and third["wtext"] == DE_WH
    assert guard.take_pending() == []


def test_first_slice_never_waits_even_if_whisper_already_loaded(monkeypatch):
    """12-19 晚：Whisper 在第一片前就載好時，原本第一片照舊當場比對 (載好後第一次推論慢，.228 第一段字 6.0 s)；現在一樣先出 SenseVoice 的字。"""
    _sv(monkeypatch)
    calls = []
    monkeypatch.setattr(stw.stt_worker, "transcribe", lambda a, language=None: calls.append(1) or {"text": DE_WH})
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    guard.whisper_ready.set()
    out = {}
    assert vp.speech_to_text_live(AUDIO, "sensevoice", sv_out=out, lang_guard=guard) == DE_SV
    assert calls == [] and out.get("probe_deferred")


def test_foreign_meeting_still_switches_on_third_vote(monkeypatch):
    """補比對的票照算：兩片跳過、第三片 (記滿) 當場比對＋補兩片 → 3 票 → 第三片就改用 Whisper 的字 (和原本一樣)。"""
    _sv(monkeypatch)
    monkeypatch.setattr(stw.stt_worker, "transcribe", lambda a, language=None: {"text": DE_WH, "model": "Whisper-Medium"})
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    texts = [vp.speech_to_text_live(AUDIO, "sensevoice", sv_out={}, lang_guard=guard) for _ in range(3)]
    assert texts[:2] == [DE_SV, DE_SV] and texts[2] == DE_WH and guard.foreign_mode()


def test_supported_language_never_defers_or_probes(monkeypatch):
    _sv(monkeypatch, lang="<|zh|>", text="我們下週二再開會")
    monkeypatch.setattr(stw.stt_worker, "transcribe", lambda a, language=None: (_ for _ in ()).throw(AssertionError("不該比對")))
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    out = {}
    assert vp.speech_to_text_live(AUDIO, "sensevoice", sv_out=out, lang_guard=guard) == "我們下週二再開會"
    assert guard.take_pending() == [] and "probe_deferred" not in out


def test_warm_helper_sets_ready_even_when_it_gives_up(monkeypatch):
    import meeting_minutes as mm
    guard = g.ForeignLangGuard()
    monkeypatch.setattr(stw.stt_worker, "hold", lambda idle_sec, warm=False, timeout=90.0: False)
    assert mm._warm_whisper_for_lang_guard(guard, tries=2, wait_s=0) is False and guard.whisper_ready.is_set()
    guard2 = g.ForeignLangGuard()
    monkeypatch.setattr(stw.stt_worker, "hold", lambda idle_sec, warm=False, timeout=90.0: True)
    assert mm._warm_whisper_for_lang_guard(guard2, tries=2, wait_s=0) is True and guard2.whisper_ready.is_set()
