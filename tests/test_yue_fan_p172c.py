"""P172c：粵語「動詞＋返」寫成「反」的固定錯法 (剩反、傾反、總結反、講反聲) 換回「返」；只在語系 yue (或 auto 判成粵語) 時換。"""
import os
import sys
import types

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "code_dispatcher"))
sys.modules.setdefault("config", types.SimpleNamespace(WHISPER_MODEL_SIZE="small", WHISPER_DEVICE="cpu", WHISPER_COMPUTE_TYPE="int8",
                                                       DEFAULT_TTS_VOICE="zh-TW-HsiaoChenNeural", DATA_DIR="/tmp"))
import yue_colloquial as yc  # noqa: E402


def test_fixes_known_errors():
    # 例子取自 .228 SenseVoice／Qwen3-ASR 粵語輸出 (yue_short、yue_talk，數位／藍牙)
    assert yc.yue_colloquial_fix("仲剩反8個位") == "仲剩返8個位"
    assert yc.yue_colloquial_fix("我哋傾反個價錢") == "我哋傾返個價錢"
    assert yc.yue_colloquial_fix("最後總結反，下個禮拜交") == "最後總結返，下個禮拜交"
    assert yc.yue_colloquial_fix("佢哋講反聲先") == "佢哋講返聲先"


def test_keeps_real_uses_of_fan():
    for t in ("我反對呢個方案", "總結反思一下", "總結反省", "總結反饋", "你講反咗", "擺反咗個箱", "佢反而唔肯", "相反咁做"):
        assert yc.yue_colloquial_fix(t) == t, t


def test_only_for_cantonese():
    t = "我們傾反個價錢，最後剩反8個"
    assert yc.fix_for_language(t, "zh") == t
    assert yc.fix_for_language(t, "ja") == t
    assert yc.fix_for_language("我哋傾反個價錢", "yue") == "我哋傾返個價錢"
    # auto：粵語專用字夠多才換 (P172b 門檻)；書面中文不換
    assert yc.fix_for_language("我哋傾反個價錢，佢哋講反聲", "auto") == "我哋傾返個價錢，佢哋講返聲"
    assert yc.fix_for_language("我們傾反個價錢", "auto") == "我們傾反個價錢"


def test_idempotent_and_hai_still_works():
    t = "佢系我朋友，仲剩反兩個"
    once = yc.fix_for_language(t, "yue")
    assert once == "佢係我朋友，仲剩返兩個"
    assert yc.fix_for_language(once, "yue") == once
    assert yc.fix_for_language("", "yue") == "" and yc.fix_for_language("系統", "yue") == "系統"
