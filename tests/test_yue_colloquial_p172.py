"""P172：粵語辨識稿的繫詞「系」換回「係」(yue_colloquial)，只在語系＝yue (auto 時有粵語專用字的段) 套用。
合成資料；未在 Pi 驗證。"""
import os
import sys
import types

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "code_dispatcher"))
sys.modules.setdefault("config", types.SimpleNamespace(WHISPER_MODEL_SIZE="small", WHISPER_DEVICE="cpu", WHISPER_COMPUTE_TYPE="int8",
                                                       DEFAULT_TTS_VOICE="zh-TW-HsiaoChenNeural", DATA_DIR="/tmp"))
import yue_colloquial as yc  # noqa: E402

LANGS_UNTOUCHED = ("zh", "en", "ja", "ko", "fr", "es", "ms", "ar", "", None)


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for k in list(os.environ):
        if k.startswith("PI5_"):
            monkeypatch.delenv(k, raising=False)


# ---------- yue_colloquial_fix
COPULA = [   # (辨識稿, 應該是)
    ("佢系我朋友。", "佢係我朋友。"),
    ("第一件事系網上訂書系統。", "第一件事係網上訂書系統。"),
    ("系咪真系咁？", "係咪真係咁？"),
    ("唔系我做嘅。", "唔係我做嘅。"),
    ("系，系我漏咗。", "係，係我漏咗。"),
    ("我都系。", "我都係。"),                          # 句尾
    ("問題系", "問題係"),                              # 句尾、沒有標點
    ("系呀", "係呀"),                                  # 句首
    ("佢直系唔理我哋。", "佢直係唔理我哋。"),          # 「直系」不是例外 (直係＝真係)
    ("嗰個明星系香港人。", "嗰個明星係香港人。"),      # 「星系」不是例外
    ("我父母系老師。", "我父母係老師。"),              # 「母系」不是例外
    ("佢系主任嚟㗎。", "佢係主任嚟㗎。"),              # 「系主任」不是例外
    ("系上個禮拜出嘅事。", "係上個禮拜出嘅事。"),      # 「系上」不是例外
    ("呢個產品系新嘅。", "呢個產品係新嘅。"),          # 「品系」不是例外
    ("佢去世系上個月嘅事。", "佢去世係上個月嘅事。"),  # 「世系」不是例外
    ("呢座山系最高嘅。", "呢座山係最高嘅。"),          # 「山系」不是例外
    ("呢種細菌系好危險。", "呢種細菌係好危險。"),      # 「菌系」不是例外
    ("呢間大學系九月開學。", "呢間大學係九月開學。"),  # 「學系」不是例外
    ("啲水系凍嘅。", "啲水係凍嘅。"),                  # 「水系」不是例外
    ("具體系點樣做？", "具體係點樣做？"),              # 「體系」前面是「具」
    ("整體系好嘅。", "整體係好嘅。"),
    ("佢母語系英文。", "佢母語係英文。"),              # 「語系」前面是「母」
    ("粵語系我哋嘅母語。", "粵語係我哋嘅母語。"),
    ("呢件事同舊系統有冇關系？", "呢件事同舊系統有冇關係？"),   # 「關系」照換成「關係」(PC 12-12)
    ("我哋會聯系佢。", "我哋會聯係佢。"),              # 「聯係」不是例外 (PC 12-12)
]
KEEP = [   # 這些「系」照留
    "個系統又壞咗。", "新系列幾時出？", "一系列嘅問題。", "研究所同系所合併。", "黨內派系好複雜。",
    "太陽系有八大行星。", "銀河系好大。", "你讀咩科系？", "系館喺山上面。", "系友會下個月搞。",
    "佢讀電機系。", "佢資工系畢業。", "新潮流系支持佢。", "旁系親屬都嚟咗。", "佢哋係嫡系部隊。",
    "植物嘅根系好深。", "呢個系譜好長。", "佢系出名門。", "直系親屬先可以簽。", "直系血親。",
    "管理體系要改。", "品質體系。", "印歐語系有好多語言。", "揀語系。",
]


@pytest.mark.parametrize("raw,want", COPULA, ids=[f"c{i}" for i in range(len(COPULA))])
def test_copula_xi_becomes_hai(raw, want):
    assert yc.yue_colloquial_fix(raw) == want


@pytest.mark.parametrize("text", KEEP, ids=[f"k{i}" for i in range(len(KEEP))])
def test_exception_words_keep_xi(text):
    assert yc.yue_colloquial_fix(text) == text


def test_exception_and_copula_in_same_sentence():
    assert yc.yue_colloquial_fix("佢系管理系統嘅負責人，系列產品都系佢跟。") == "佢係管理系統嘅負責人，系列產品都係佢跟。"
    assert yc.yue_colloquial_fix("系系統") == "係系統"
    assert yc.yue_colloquial_fix("系列系咪新嘅") == "系列係咪新嘅"


def test_only_xi_changes():
    for raw, _ in COPULA:
        out = yc.yue_colloquial_fix(raw)
        assert len(out) == len(raw)
        assert all(a == b or (a, b) == ("系", "係") for a, b in zip(raw, out))


@pytest.mark.parametrize("text", ["", "冇問題", "OK，就咁。", "係咪", "關係好"], ids=["empty", "none", "latin", "hai", "guanxi"])
def test_without_xi_unchanged(text):
    assert yc.yue_colloquial_fix(text) == text
    assert yc.fix_for_language(text, "yue") == text


def test_idempotent():
    samples = [r for r, _ in COPULA] + KEEP + ["佢系管理系統嘅負責人，系列產品都系佢跟。", "系系統系列系", "具體系管理體系"]
    for t in samples:
        once = yc.yue_colloquial_fix(t)
        assert yc.yue_colloquial_fix(once) == once, t
    joined = "".join(samples)
    once = yc.yue_colloquial_fix(joined)
    assert yc.yue_colloquial_fix(once) == once


# ---------- 只在語系＝yue 套用
ZH_TEXT = "他是電機系的學生，系上的系統今天壞了，系主任說要換。"
JA_TEXT = "この系統は理系の学生向けです。日系企業が多い。"


@pytest.mark.parametrize("lang", LANGS_UNTOUCHED, ids=[str(x) for x in LANGS_UNTOUCHED])
def test_other_languages_untouched(lang):
    for t in ["佢系我朋友。", ZH_TEXT, JA_TEXT, "系咪"]:
        assert yc.fix_for_language(t, lang) == t


def test_yue_always_fixes():
    assert yc.fix_for_language("第一件事系網上訂書系統。", "yue") == "第一件事係網上訂書系統。"


def test_auto_needs_cantonese_only_chars():
    # P172b：短段只有 1 個專用字不算 (P172 原本有就算)；2 個才算
    assert yc.fix_for_language("佢系我朋友。", "auto") == "佢系我朋友。"            # 佢 1 個
    assert yc.fix_for_language("系咪漏咗？", "auto") == "系咪漏咗？"                # 咗 1 個
    assert yc.fix_for_language("佢系我朋友嚟㗎。", "auto") == "佢係我朋友嚟㗎。"    # 佢嚟㗎 3 個
    assert yc.fix_for_language("系咪漏咗佢？", "auto") == "係咪漏咗佢？"            # 咗佢 2 個
    assert yc.fix_for_language("第一件事系網上訂書系統。", "auto") == "第一件事系網上訂書系統。"   # 沒有粵語專用字：不換 (已知會漏)
    assert yc.fix_for_language(ZH_TEXT, "auto") == ZH_TEXT                          # 判成中文／誤判成粵語的中文：沒有粵語專用字
    assert yc.fix_for_language(JA_TEXT, "auto") == JA_TEXT
    assert not yc.looks_cantonese(ZH_TEXT) and not yc.looks_cantonese(JA_TEXT) and not yc.looks_cantonese("")
    assert not yc.looks_cantonese("唔，好的。") and not yc.looks_cantonese("俾斯麥")   # 中文也會出現的字不算


def test_tables_are_consistent():
    for w in yc.KEEP_WORDS + tuple(yc.KEEP_UNLESS_BEFORE):
        assert w.count("系") == 1, w
        assert yc.yue_colloquial_fix(w) == w
    for w in ("關係", "聯係", "系數", "係數", "直系", "星系", "母系", "父系", "水系", "系主任", "系上", "品系", "學系"):
        assert w not in yc.KEEP_WORDS and w not in yc.KEEP_UNLESS_BEFORE, w
    for c in "唔俾乜":
        assert c not in yc.YUE_ONLY_CHARS


# ---------- 接上的地方：即時稿 (voice_pipeline.speech_to_text_live)
@pytest.fixture
def vp_mods(monkeypatch):
    import voice_pipeline as vp
    import sv_worker as svw
    import qwen_worker as qw
    return vp, svw, qw


def test_live_sensevoice_yue_fixed_zh_untouched(vp_mods, monkeypatch):
    vp, svw, _qw = vp_mods
    audio = np.zeros(16000, dtype=np.float32)
    seen = []

    def fake(a, language=""):
        seen.append(language)
        return {"text": "佢系我朋友，個系統壞咗。", "raw_text": "佢系我朋友，个系统坏咗。", "lang": "<|yue|>", "emotion": "<|NEUTRAL|>",
                "tokens": [], "timestamps": []}
    monkeypatch.setattr(svw.sv_worker, "transcribe", fake)
    out = {}
    assert vp.speech_to_text_live(audio, "sensevoice", sv_out=out, language="yue") == "佢係我朋友，個系統壞咗。"
    assert out["raw_text"] == "佢系我朋友，个系统坏咗。" and out["text"] == "佢系我朋友，個系統壞咗。"   # 原始結果不改
    assert vp.speech_to_text_live(audio, "sensevoice", language="zh") == "佢系我朋友，個系統壞咗。"
    assert vp.speech_to_text_live(audio, "sensevoice", language="auto") == "佢係我朋友，個系統壞咗。"   # 有「佢」「咗」
    assert seen == ["yue", "zh", ""]


def test_live_sensevoice_auto_mandarin_untouched(vp_mods, monkeypatch):
    vp, svw, _qw = vp_mods
    monkeypatch.setattr(svw.sv_worker, "transcribe",
                        lambda a, language="": {"text": ZH_TEXT, "raw_text": ZH_TEXT, "lang": "<|yue|>", "emotion": "", "tokens": [], "timestamps": []})
    assert vp.speech_to_text_live(np.zeros(16000, dtype=np.float32), "sensevoice", language="auto") == ZH_TEXT


def test_live_qwen_yue_fixed_others_untouched(vp_mods, monkeypatch):
    vp, _svw, qw = vp_mods
    monkeypatch.setattr(qw.qwen_worker, "transcribe",
                        lambda a, engine, language="auto": {"text": "系咪漏咗佢哋呀？", "raw_text": "系咪漏咗佢哋呀？", "inference_time_ms": 1, "engine": engine})
    audio = np.zeros(16000, dtype=np.float32)
    out = {}
    assert vp.speech_to_text_live(audio, "qwen06", sv_out=out, language="yue") == "係咪漏咗佢哋呀？"
    assert out == {"qtext": "系咪漏咗佢哋呀？", "qraw": "系咪漏咗佢哋呀？"}          # 原始結果不改
    for lang in ("zh", "ja", "en"):
        assert vp.speech_to_text_live(audio, "qwen17", language=lang) == "系咪漏咗佢哋呀？"


def test_live_whisper_yue_fixed(vp_mods, monkeypatch):
    vp, _svw, _qw = vp_mods
    calls = []
    monkeypatch.setattr(vp, "speech_to_text", lambda a, c=None, info_out=None, **kw: calls.append(kw.get("language")) or "佢系我朋友")
    audio = np.zeros(16000, dtype=np.float32)
    assert vp.speech_to_text_live(audio, "whisper", language="yue") == "佢係我朋友"
    assert vp.speech_to_text_live(audio, "whisper", language="zh") == "佢系我朋友"
    assert calls == ["zh", "zh"]                                                      # 粵語用 Whisper 解成 zh (WHISPER_DECODE_AS)


def test_live_empty_and_none_pass_through(vp_mods, monkeypatch):
    vp, svw, _qw = vp_mods
    monkeypatch.setattr(svw.sv_worker, "transcribe",
                        lambda a, language="": {"text": "", "raw_text": "", "lang": "<|yue|>", "emotion": "", "tokens": [], "timestamps": []})
    assert vp.speech_to_text_live(np.zeros(16000, dtype=np.float32), "sensevoice", language="yue") == ""
    monkeypatch.setattr(vp, "speech_to_text", lambda a, c=None, info_out=None, **kw: None)
    assert vp.speech_to_text_live(np.zeros(16000, dtype=np.float32), "whisper", language="yue") is None


# ---------- 接上的地方：高精度稿 (refine_transcript.refine)
def _refine_setup(monkeypatch, tmp_path, rec_lang, texts):
    import refine_transcript as rt
    monkeypatch.setattr(rt, "check_available", lambda: None)
    monkeypatch.setattr(rt, "load_audio", lambda p: np.zeros(16000 * 12, dtype=np.float32))
    monkeypatch.setattr(rt, "live_asr_language", lambda p: rec_lang)
    monkeypatch.setattr(rt, "load_live_asr", lambda path, n, suffix=rt.LIVE_ASR_SUFFIX: None)
    monkeypatch.setattr(rt, "refine_asr_path", lambda: str(tmp_path / "data" / "refine_asr.json"))
    monkeypatch.setenv(rt.REFINE_ASR_ENV, "sensevoice")
    monkeypatch.setenv(rt.REFINE_LANG_ENV, "follow")
    monkeypatch.setattr(rt, "DIARIZE_METHOD", "campp")

    def fake_transcribe(samples, should_stop=None, on_progress=None, live_slices=None, stats=None, whisper_live=None,
                        language="", engine="sensevoice"):
        return [rt.Sentence(float(i), float(i) + 1.0, t) for i, t in enumerate(texts)]

    def fake_diarize(samples, sentences, should_stop=None, on_progress=None):
        # 模擬 split_by_windows：長段切開後從 SenseVoice token (簡體) 重組文字再轉繁體，前面換過的「係」又變回「系」
        for s in sentences:
            s.speaker = 0
            s.text = s.text.replace("係", "系") if "佢" in s.text or "咪" in s.text else s.text
        return True
    monkeypatch.setattr(rt, "transcribe", fake_transcribe)
    monkeypatch.setattr(rt, "diarize_sentences", fake_diarize)
    return rt


def test_refine_yue_fixed_after_asr_and_after_diarize(monkeypatch, tmp_path):
    rt = _refine_setup(monkeypatch, tmp_path, "yue", ["佢系我朋友", "個系統壞咗", "系咪漏咗"])
    partial = []
    out = rt.refine("x.ogg", on_partial=partial.append)
    assert [s["text"] for s in out["sentences"]] == ["佢係我朋友", "個系統壞咗", "係咪漏咗"]
    assert "系咪" not in out["transcript"] and "係咪" in out["transcript"] and "系統" in out["transcript"]
    assert [s["text"] for s in partial[0]["sentences"]] == ["佢係我朋友", "個系統壞咗", "係咪漏咗"]   # 分說話人之前的部分結果也換過


def test_refine_zh_untouched(monkeypatch, tmp_path):
    rt = _refine_setup(monkeypatch, tmp_path, "zh", ["佢系我朋友", ZH_TEXT])
    out = rt.refine("x.ogg")
    assert [s["text"] for s in out["sentences"]] == ["佢系我朋友", rt.to_taiwan_traditional(ZH_TEXT)]   # s2twp 本身會把「系上」轉成「繫上」


def test_refine_auto_only_cantonese_sentences(monkeypatch, tmp_path):
    # P172b：「佢系我朋友」只有 1 個專用字，auto 不換 (P172 原本會換)；「佢系我朋友嚟㗎」3 個照換
    rt = _refine_setup(monkeypatch, tmp_path, "auto", ["佢系我朋友嚟㗎", ZH_TEXT, "第一件事系網上訂書系統", "佢系我朋友"])
    out = rt.refine("x.ogg")
    assert [s["text"] for s in out["sentences"]] == ["佢係我朋友嚟㗎", rt.to_taiwan_traditional(ZH_TEXT), "第一件事系網上訂書系統", "佢系我朋友"]


def test_refine_language_override_to_yue(monkeypatch, tmp_path):
    """錄音時 zh、高精度稿另外指定 yue：照高精度稿的語系換。"""
    rt = _refine_setup(monkeypatch, tmp_path, "zh", ["佢系我朋友"])
    monkeypatch.setenv(rt.REFINE_LANG_ENV, "yue")
    out = rt.refine("x.ogg")
    assert out["asr_language"] == "yue" and out["sentences"][0]["text"] == "佢係我朋友"


def test_yue_fix_sentences_helper():
    import refine_transcript as rt
    ss = [rt.Sentence(0, 1, "佢系我朋友"), rt.Sentence(1, 2, ZH_TEXT)]
    rt.yue_fix_sentences(ss, "ko")
    assert [s.text for s in ss] == ["佢系我朋友", ZH_TEXT]
    rt.yue_fix_sentences(ss, "yue")
    assert ss[0].text == "佢係我朋友"


# ---------- 接上的地方：紀要前的逐字稿 (meeting_minutes)
def test_minutes_transcript_fixed_only_for_yue():
    """母帶保底那條 (即時切片沒有結果) 在 asr_lang == yue 時換；即時切片那條已經在 speech_to_text_live 換過。"""
    src = open(os.path.join(os.path.dirname(__file__), "..", "code_dispatcher", "meeting_minutes.py"), encoding="utf-8").read()
    i_master = src.index('transcript = fix_meeting_terms((master_res or "")')
    i_fix = src.index('            if asr_lang == "yue":\n', i_master)
    i_cancel = src.index("Transcribe aborted by cancellation token.", i_master)
    assert i_master < i_fix < i_cancel
    assert "transcript = yue_colloquial_fix(transcript)" in src[i_fix:i_cancel]
    assert src[i_master:i_fix].count("\n") <= 2                                     # 緊接在 if／else 之後，兩條都會經過


def test_minutes_steps_keep_hai():
    """即時稿換好的「係」，送紀要前的整理 (tidy_live_transcript、fix_meeting_terms、轉繁體) 不會再變回「系」。"""
    import meeting_minutes as mm
    import summary_utils as su
    text = "第一件事係網上訂書系統。佢係我朋友，係咪？" * 3
    out = mm.fix_meeting_terms(su.tidy_live_transcript(text))
    assert out.count("係") == text.count("係") and "系統" in out
    assert su.to_taiwan_traditional(out).count("係") == text.count("係")
