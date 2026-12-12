"""P172b：auto 判成粵語改看專用字的個數和密度 (yue_colloquial.auto_reason)；「體系」那行拿掉「個」。
PC 12-12 在 .228 重放 P172：中文 30 分鐘會議 (auto) 只因雜訊「固固固固囉」的 1 個「囉」整份被當粵語。合成資料；未在 Pi 驗證。"""
import json
import os
import sys
import types

import numpy as np
import pytest

HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, "..", "code_dispatcher"))
sys.modules.setdefault("config", types.SimpleNamespace(WHISPER_MODEL_SIZE="small", WHISPER_DEVICE="cpu", WHISPER_COMPUTE_TYPE="int8",
                                                       DEFAULT_TTS_VOICE="zh-TW-HsiaoChenNeural", DATA_DIR="/tmp"))
import yue_colloquial as yc  # noqa: E402


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for k in list(os.environ):
        if k.startswith("PI5_"):
            monkeypatch.delenv(k, raising=False)


def _fixture_text(name):
    with open(os.path.join(HERE, "..", "tools", "e2e", "fixtures", name), encoding="utf-8") as f:
        return "".join(x[1] for x in json.load(f)["lines"])


ZH30 = _fixture_text("meeting_30min.json")
M30_NOISE = "固固固固囉，倉儲管理系練系統，倉儲管管系 上"      # PC 在 night9_m30 看到的樣子


# ---------- 門檻
def test_thresholds_are_the_dispatched_ones():
    assert (yc.LONG_MIN_CHARS, yc.LONG_MIN_RATIO) == (3, 0.01)
    assert (yc.SHORT_MIN_CHARS, yc.SHORT_TAGGED_MIN_CHARS, yc.SV_YUE_TAG) == (2, 1, "<|yue|>")
    assert yc.SHORT_MAX_HANZI == 60


def test_char_count_collapses_repeats():
    assert yc.yue_char_count("固固固固囉") == 1
    assert yc.yue_char_count("囉囉囉囉") == 1
    assert yc.yue_char_count("佢哋") == 2
    assert yc.yue_char_count("佢佢哋佢") == 3
    assert yc.yue_char_count("") == 0 and yc.yue_char_count(None) == 0


# ---------- m30 那種情況：長的中文稿＋雜訊專用字
@pytest.mark.parametrize("noise", ["囉", "囉咁", "囉咁嘅"], ids=["1", "2", "3"])
def test_long_mandarin_with_noise_chars_not_cantonese(noise):
    assert len(ZH30) > 5000 and yc.yue_char_count(ZH30) == 0
    text = ZH30[:2000] + "固固固固" + noise + ZH30[2000:4000] + M30_NOISE + ZH30[4000:]
    assert yc.auto_reason(text) == ""
    assert yc.fix_for_language(text, "auto") == text
    assert yc.fix_for_language(text, "auto", "<|yue|>") == text                    # 長段不看標記


def test_m30_noise_slice_alone_not_cantonese():
    """雜訊那一片自己：1 個專用字，沒有標記 (Qwen、Whisper、高精度稿的句子) 不算；SenseVoice 標 zh 也不算。"""
    assert yc.fix_for_language(M30_NOISE, "auto") == M30_NOISE
    assert yc.fix_for_language(M30_NOISE, "auto", "<|zh|>") == M30_NOISE
    assert yc.fix_for_language("固固固固囉囉囉，管理系練系統", "auto") == "固固固固囉囉囉，管理系練系統"   # 重複算 1 個


def test_mandarin_short_slices_with_one_noise_char():
    for t in ["管理系練系統囉", "電機系的系主任說咁", "他系上有事嘅"]:
        assert yc.fix_for_language(t, "auto") == t


# ---------- 短段
def test_short_slice_one_char_not_enough():
    assert yc.auto_reason("佢系我朋友。") == ""
    assert yc.fix_for_language("佢系我朋友。", "auto") == "佢系我朋友。"


def test_short_slice_two_chars():
    assert yc.auto_reason("佢系我朋友嚟") == "auto 密度"
    assert yc.fix_for_language("系咪漏咗佢？", "auto") == "係咪漏咗佢？"


def test_short_slice_tagged_yue_one_char():
    assert yc.auto_reason("佢系我朋友。", "<|yue|>") == "auto 標記"
    assert yc.fix_for_language("佢系我朋友。", "auto", "<|yue|>") == "佢係我朋友。"
    assert yc.fix_for_language("第一件事系網上訂書系統。", "auto", "<|yue|>") == "第一件事系網上訂書系統。"   # 標 yue 但 0 個
    assert yc.fix_for_language("佢系我朋友。", "auto", "<|zh|>") == "佢系我朋友。"
    assert yc.fix_for_language("佢系我朋友。", "auto", "<|en|>") == "佢系我朋友。"


def test_short_long_boundary():
    filler = "今天討論訂單與交期的安排"                              # 12 個漢字，沒有專用字
    short = (filler * 5)[:57] + "佢系我"                              # 60 個漢字、1 個專用字
    assert len(yc._HAN_RE.findall(short)) == 60
    assert yc.auto_reason(short) == "" and yc.auto_reason(short, "<|yue|>") == "auto 標記"
    two = (filler * 5)[:56] + "佢系咗我"                              # 60 個漢字、2 個
    assert yc.auto_reason(two) == "auto 密度"
    long2 = (filler * 6)[:57] + "佢系咗我"                            # 61 個漢字、2 個：長段要 3 個
    assert len(yc._HAN_RE.findall(long2)) == 61 and yc.auto_reason(long2) == ""
    assert yc.auto_reason(long2, "<|yue|>") == ""                      # 長段不看標記
    long3 = (filler * 6)[:56] + "佢系咗嘅我"                          # 61 個漢字、3 個 (4.9%)
    assert yc.auto_reason(long3) == "auto 密度"


def test_long_ratio():
    filler = "今天討論訂單與交期的安排" * 40                          # 480 個漢字
    assert yc.auto_reason(filler[:297] + "佢咗嘅") == "auto 密度"      # 3／300 = 1%
    assert yc.auto_reason(filler[:397] + "佢咗嘅") == ""               # 3／400 < 1%
    assert yc.auto_reason(filler[:396] + "佢咗嘅啲") == "auto 密度"    # 4／400 = 1%


def test_kana_and_latin_not_counted_as_hanzi():
    assert len(yc._HAN_RE.findall("この系統はOKです")) == 2
    assert yc.auto_reason("佢哋 OK 嘅") == "auto 密度"


def test_yue_reason_values():
    assert yc.yue_reason("anything", "yue") == "yue"
    assert yc.yue_reason("佢系咗", "auto") == "auto 密度"
    assert yc.yue_reason("佢系", "auto", "<|yue|>") == "auto 標記"
    for lang in ("zh", "en", "ja", "ko", "fr", "es", "ms", "ar", ""):
        assert yc.yue_reason("佢系咗嘅", lang, "<|yue|>") == ""


def test_yue_language_unaffected_by_density():
    assert yc.fix_for_language("第一件事系網上訂書系統。", "yue") == "第一件事係網上訂書系統。"   # 0 個專用字照換
    assert yc.fix_for_language(ZH30 + "佢系我朋友", "yue").endswith("佢係我朋友")


def test_yue_colloquial_dataset_under_auto():
    """粵語參考稿整份 (長段) 一定判成粵語。"""
    for name in ("meeting_yue_short.json", "meeting_yue_talk.json"):
        assert yc.auto_reason(_fixture_text(name)) == "auto 密度"


# ---------- 「個」從「體系」那行拿掉
@pytest.mark.parametrize("text", ["整個體系要改。", "呢個體系好複雜。", "成個體系都唔掂。", "管理體系。"], ids=["zhengge", "nige", "chengge", "guanli"])
def test_ge_tixi_keeps_xi(text):
    assert yc.yue_colloquial_fix(text) == text


def test_ge_removed_from_tixi_only():
    assert "個" not in yc.KEEP_UNLESS_BEFORE["體系"]
    assert "個" not in yc.KEEP_UNLESS_BEFORE["語系"]
    assert yc.yue_colloquial_fix("具體系點樣做？") == "具體係點樣做？"                # 其他字照舊
    assert yc.yue_colloquial_fix("呢個個體系好嘅") == "呢個個體系好嘅"                # 已知漏判：「個體係」


# ---------- 即時稿：SenseVoice 的標記從 sv 結果拿
def _sv(monkeypatch, text, lang):
    import sv_worker as svw
    monkeypatch.setattr(svw.sv_worker, "transcribe",
                        lambda a, language="": {"text": text, "raw_text": text, "lang": lang, "emotion": "<|NEUTRAL|>",
                                                "tokens": [], "timestamps": []})


def test_live_sensevoice_auto_uses_tag(monkeypatch):
    import voice_pipeline as vp
    audio = np.zeros(16000, dtype=np.float32)
    _sv(monkeypatch, "佢系我朋友。", "<|yue|>")
    assert vp.speech_to_text_live(audio, "sensevoice", language="auto") == "佢係我朋友。"
    out = {}
    assert vp.speech_to_text_live(audio, "sensevoice", sv_out=out, language="auto") == "佢係我朋友。"
    assert out["text"] == "佢系我朋友。" and out["lang"] == "<|yue|>"                  # 原始結果不改
    _sv(monkeypatch, "佢系我朋友。", "<|zh|>")
    assert vp.speech_to_text_live(audio, "sensevoice", language="auto") == "佢系我朋友。"
    _sv(monkeypatch, M30_NOISE, "<|zh|>")
    assert vp.speech_to_text_live(audio, "sensevoice", language="auto") == M30_NOISE
    _sv(monkeypatch, "佢系我朋友。", "<|zh|>")
    assert vp.speech_to_text_live(audio, "sensevoice", language="zh") == "佢系我朋友。"


def test_live_whisper_replacement_ignores_sv_tag(monkeypatch):
    """auto 時 SenseVoice 標 yue、外語比對改用 Whisper 文字的片：標記是 SenseVoice 的，不算。"""
    import voice_pipeline as vp

    class Guard:
        def should_probe(self, lang):
            return True

        def decide(self, lang, raw, wtext):
            return "whisper"
    _sv(monkeypatch, "亂碼", "<|yue|>")
    monkeypatch.setattr(vp, "whisper_probe_npu", lambda a: {"text": "佢系我", "model": "w", "vad": ""})
    out = {}
    assert vp.speech_to_text_live(np.zeros(16000, dtype=np.float32), "sensevoice", sv_out=out, lang_guard=Guard(), language="auto") == "佢系我"
    assert out["use"] == "whisper"


def test_live_qwen_auto_count_only(monkeypatch):
    import voice_pipeline as vp
    import qwen_worker as qw
    audio = np.zeros(16000, dtype=np.float32)
    for text, want in [("系咪漏咗？", "系咪漏咗？"), ("系咪漏咗佢哋？", "係咪漏咗佢哋？")]:
        monkeypatch.setattr(qw.qwen_worker, "transcribe",
                            lambda a, engine, language="auto", t=text: {"text": t, "raw_text": t, "inference_time_ms": 1, "engine": engine})
        assert vp.speech_to_text_live(audio, "qwen06", language="auto") == want


# ---------- p172_replay：整份稿用長段門檻，和產品一樣逐片判斷
def test_replay_m30_like_result_not_changed(tmp_path, capsys):
    sys.path.insert(0, os.path.join(HERE, "..", "tools"))
    import p172_replay as rp
    text = ZH30[:3000] + M30_NOISE + ZH30[3000:]
    (tmp_path / "night9_m30.result.json").write_text(json.dumps({"asr_language": "auto", "transcript": text}, ensure_ascii=False), encoding="utf-8")
    (tmp_path / "yue.result.json").write_text(json.dumps({"asr_language": "auto", "transcript": _fixture_text("meeting_yue_talk.json").replace("係", "系")},
                                                         ensure_ascii=False), encoding="utf-8")
    stat, diffs, bad = rp.run([str(tmp_path)], show=5)
    assert bad == 0
    assert [os.path.basename(d["file"]) for d in diffs] == ["yue.result.json"] and diffs[0]["why"] == "auto 密度"
    assert stat[("稿", "auto")]["judged"] == 1
    assert "依據" in capsys.readouterr().out
