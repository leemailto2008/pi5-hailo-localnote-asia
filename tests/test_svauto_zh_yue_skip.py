"""12-23 提案 ⑪ (svauto-zh-yue-skip)：中文會議裡 SenseVoice 把國語句子標成 <|yue|> 時不比對 (不叫 Whisper、不記片、不觸發 ⑩ 的卸 LLM)。
前 5 片至少 4 片標 zh、這片標 yue、文字沒有拉丁字母也沒有粵語專用字才跳過；英文／粵語／日韓會議、外語模式成立後、開關關掉照舊。
中日韓英輸入都測。"""
import sys
import types

import numpy as np
import pytest

sys.modules.setdefault("config", types.SimpleNamespace(WHISPER_MODEL_SIZE="small", WHISPER_DEVICE="cpu", WHISPER_COMPUTE_TYPE="int8",
                                                       DEFAULT_TTS_VOICE="zh-TW-HsiaoChenNeural", DATA_DIR="/nonexistent-zh-yue"))
import stt_worker as stw  # noqa: E402
import sv_lang_guard as g  # noqa: E402
import sv_worker as svw  # noqa: E402
import voice_pipeline as vp  # noqa: E402

AUDIO = np.zeros(16000, dtype=np.float32)
ZH = "今天的會議先討論教育訓練。"
ZH_AS_YUE = "已经加装8只警示灯，并在9月10日前完成全员复训。"     # .228 實錄：國語被標 yue
YUE = "我哋今日開會講吓培訓嘅安排。"                           # 真粵語 (有粵語專用字)
EN = "Let us start the weekly meeting now."
EN_AS_YUE = "到德."                                             # 英文會議被標 yue (沒有拉丁字母、沒有粵語字)
JA = "それでは定例会議を始めます。"
KO = "회의를 시작하겠습니다."


@pytest.mark.parametrize("text,want", [
    (ZH_AS_YUE, True), ("预算表请王经理在6月26日前送到财务部。", True),
    (YUE, False), ("台队嘅阳工光电望在五月11日前。", False), ("我谂你啱", False),   # 粵語專用字 (繁／簡)
    ("如果冇力一佢哋 country", False), ("OK我们开始", False), (EN, False),        # 拉丁字母
    (JA, False), (KO, False), (".", False), ("", False),                          # 日韓文、沒有漢字
    (EN_AS_YUE, True),                                                            # 字面看不出來 → 要靠前面大多標 zh
])
def test_mandarin_like_yue(text, want):
    assert g.mandarin_like_yue(text) is want


def _probe(guard, lang, text):
    """照 voice_pipeline 的順序：should_probe 之後 skip_mandarin_yue。回傳最後要不要比對。"""
    p = guard.should_probe(lang)
    return p and not guard.skip_mandarin_yue(lang, text)


def test_skip_needs_zh_context():
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    for _ in range(3):
        assert _probe(guard, "<|zh|>", ZH) is False
    assert _probe(guard, "<|yue|>", ZH_AS_YUE) is True          # 前面只有 3 片 zh：照比對
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    for _ in range(4):
        _probe(guard, "<|zh|>", ZH)
    assert _probe(guard, "<|yue|>", ZH_AS_YUE) is False and guard.zh_yue_skipped == 1


@pytest.mark.parametrize("head", ["<|en|>", "<|ja|>", "<|ko|>", "<|yue|>"])
def test_no_skip_in_english_japanese_korean_cantonese_meeting(head):
    """前面大多不是 zh (英文／日文／韓文／粵語會議)：國語樣的 yue 片也照比對 (英文被標 yue 的「到德.」不會漏)。"""
    text = {"<|en|>": EN, "<|ja|>": JA, "<|ko|>": KO, "<|yue|>": YUE}[head]
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    for _ in range(5):
        _probe(guard, head, text)
    assert guard.skip_mandarin_yue("<|yue|>", EN_AS_YUE) is False
    assert guard.skip_mandarin_yue("<|yue|>", ZH_AS_YUE) is False


@pytest.mark.parametrize("lang,text", [("<|yue|>", YUE), ("<|yue|>", "OK我们开始"), ("<|en|>", ZH_AS_YUE),
                                       ("<|ja|>", JA), ("<|ko|>", KO)])
def test_no_skip_for_cantonese_latin_or_other_tags(lang, text):
    """中文會議裡：真粵語 (有粵語字)、夾英文、標 en／ja／ko 的片照原本規則。"""
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    for _ in range(5):
        _probe(guard, "<|zh|>", ZH)
    guard.should_probe(lang)
    assert guard.skip_mandarin_yue(lang, text) is False


def test_no_skip_in_foreign_mode():
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    for _ in range(3):
        guard.decide("<|en|>", "Some must perky some work.", "Encik Wang akan hantar laporan jualan minggu depan.")   # 馬來文 → 判外語
    assert guard.foreign_mode()
    for _ in range(5):
        guard.should_probe("<|zh|>")
    guard.should_probe("<|yue|>")
    assert guard.skip_mandarin_yue("<|yue|>", ZH_AS_YUE) is False


def test_flag_off(monkeypatch):
    monkeypatch.setattr(g, "ZH_YUE_SKIP", False)
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    for _ in range(5):
        _probe(guard, "<|zh|>", ZH)
    assert _probe(guard, "<|yue|>", ZH_AS_YUE) is True


def _sv_seq(monkeypatch, seq):
    it = iter(seq)

    def fake(a, language=None):
        lang, text = next(it)
        return {"text": text, "raw_text": text, "lang": lang, "emotion": "<|NEUTRAL|>", "tokens": ["x"], "timestamps": [0.1]}
    monkeypatch.setattr(svw.sv_worker, "transcribe", fake)
    monkeypatch.setattr(vp, "speech_to_text", lambda *a, **k: "不該呼叫")


def _live(monkeypatch, seq, whisper_text=ZH_AS_YUE):
    _sv_seq(monkeypatch, seq)
    calls = []
    monkeypatch.setattr(stw.stt_worker, "transcribe", lambda a, language=None: calls.append(1) or {"text": whisper_text})
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    fired = []
    guard.on_first_need = lambda: fired.append(1)
    outs = []
    texts = []
    for _ in seq:
        o = {}
        texts.append(vp.speech_to_text_live(AUDIO, "sensevoice", sv_out=o, lang_guard=guard))
        outs.append(o)
    return guard, fired, calls, texts, outs


def test_live_chinese_meeting_with_mandarin_yue_never_fires(monkeypatch):
    """實際路徑：中文會議中段 3 片國語被標 yue → 不叫 Whisper、不觸發 (⑩ 不卸 LLM)、即時稿照出 SenseVoice 的字。"""
    seq = [("<|zh|>", ZH)] * 10 + [("<|yue|>", ZH_AS_YUE)] * 3 + [("<|zh|>", ZH)] * 5
    guard, fired, calls, texts, outs = _live(monkeypatch, seq)
    assert fired == [] and calls == [] and guard.zh_yue_skipped == 3
    assert texts[10:13] == [ZH_AS_YUE] * 3 and not any(o.get("probe_deferred") for o in outs)


def test_live_flag_off_fires_as_before(monkeypatch):
    monkeypatch.setattr(g, "ZH_YUE_SKIP", False)
    seq = [("<|zh|>", ZH)] * 10 + [("<|yue|>", ZH_AS_YUE)] * 3
    guard, fired, calls, texts, outs = _live(monkeypatch, seq)
    assert fired == [1] and guard.zh_yue_skipped == 0


@pytest.mark.parametrize("lang,text,wtext", [("<|en|>", EN, EN), ("<|yue|>", EN_AS_YUE, EN)])
def test_live_english_meeting_unchanged(monkeypatch, lang, text, wtext):
    """英文會議 (含被標 yue 的英文)：照舊觸發、比對 (第 1 片就觸發)。"""
    seq = [(lang, text)] * 6
    guard, fired, calls, texts, outs = _live(monkeypatch, seq, whisper_text=wtext)
    assert fired == [1] and calls and guard.zh_yue_skipped == 0


def test_live_chinese_meeting_with_english_guest_still_probes(monkeypatch):
    """中文會議中段來英文來賓 (標 en)：照舊觸發、比對；國語樣的 yue 片跳過不影響。"""
    seq = ([("<|zh|>", ZH)] * 8 + [("<|yue|>", ZH_AS_YUE)] + [("<|zh|>", ZH)] * 4 + [("<|en|>", EN)] * 4)
    guard, fired, calls, texts, outs = _live(monkeypatch, seq, whisper_text=EN)
    assert guard.zh_yue_skipped == 1 and fired == [1] and calls


def test_refine_should_probe_signature_unchanged():
    """高精度稿 (refine_transcript) 照舊只呼叫 should_probe(lang)；should_probe 記最近語系不改回傳值。"""
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    assert guard.should_probe("<|yue|>") is True and guard.should_probe("<|zh|>") is False
