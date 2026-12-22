"""提案 ③ 台／臺 (Mac P235 低2，12-22)：台灣用字修正一律寫「台」，使用者會議詞彙寫「臺」的詞 (例「臺灣大學」) 照詞彙寫回。
詞彙在紀要前把逐字稿的「台灣大學」換成「臺灣大學」(拼音相同)，紀要 (to_taiwan_traditional) 與 LLM 潤稿 (輸出轉繁) 又改回「台」；
transcript_polish.restore_glossary_tai 在潤稿每段、meeting_glossary.restore_tai 在紀要定稿後寫回。日文／韓文／英文都要測。"""
import asyncio
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "code_dispatcher"))
import summary_utils as su  # noqa: E402
import transcript_polish as tp  # noqa: E402

TERM = "臺灣大學"


@pytest.mark.parametrize("text,terms,want", [
    ("王經理說台灣大學下週來", [TERM], "王經理說臺灣大學下週來"),                       # 中文
    ("台北的台灣大學", [TERM], "台北的臺灣大學"),                                       # 詞彙以外的「台」照舊
    ("王經理說台灣大學下週來", ["台積電", "王經理"], "王經理說台灣大學下週來"),         # 詞彙沒有「臺」：不動
    ("台風が来るので台場に集合します。", ["臺場"], "台風が来るので臺場に集合します。"),  # 日文：只換詞彙那個詞
    ("台風が来るので台場に集合します。", [], "台風が来るので台場に集合します。"),       # 日文、沒有詞彙：不動
    ("회의는 台灣大學에서 합니다.", [TERM], "회의는 臺灣大學에서 합니다."),               # 韓文夾漢字
    ("회의는 서울에서 합니다.", [TERM], "회의는 서울에서 합니다."),                       # 韓文沒有那個詞：不動
    ("Meeting at 台灣大學 tomorrow.", [TERM], "Meeting at 臺灣大學 tomorrow."),           # 英文夾中文
    ("Meeting at NTU tomorrow.", [TERM], "Meeting at NTU tomorrow."),                     # 純英文：不動
    ("", [TERM], ""),
])
def test_restore_glossary_tai(text, terms, want):
    assert tp.restore_glossary_tai(text, terms) == want


def test_fix_layer_then_restore_keeps_glossary_form():
    """修正層 (臺→台) 之後再寫回：詞彙的詞是「臺」，其他「臺」照修正層寫「台」。"""
    fixed = su._taiwan_usage_fixes("臺北的臺灣大學與臺中")
    assert fixed == "台北的台灣大學與台中"
    assert tp.restore_glossary_tai(fixed, [TERM]) == "台北的臺灣大學與台中"


def test_meeting_glossary_restore_tai(monkeypatch):
    # 假 config 要給齊其他測試會用到的欄位 (只給 DATA_DIR 會讓後面 import voice_pipeline 的測試失敗；同 test_sv_guard_early_defer)
    sys.modules.setdefault("config", __import__("types").SimpleNamespace(
        WHISPER_MODEL_SIZE="small", WHISPER_DEVICE="cpu", WHISPER_COMPUTE_TYPE="int8",
        DEFAULT_TTS_VOICE="zh-TW-HsiaoChenNeural", DATA_DIR="/nonexistent-tai"))
    import meeting_glossary as mg
    monkeypatch.setattr(mg, "terms", lambda: [TERM, "王經理"])
    assert mg.restore_tai("## 摘要\n- 王經理：台灣大學下週來訪") == "## 摘要\n- 王經理：臺灣大學下週來訪"
    monkeypatch.setattr(mg, "terms", lambda: [])
    assert mg.restore_tai("台灣大學") == "台灣大學"


@pytest.mark.parametrize("mode", ["fix", "rewrite"])
def test_polish_llm_output_keeps_glossary_tai(monkeypatch, mode):
    """LLM 潤稿 (修同音字／重新潤稿)：模型輸出轉繁後是「台灣大學」(有 OpenCC 時 to_taiwan_traditional 會這樣)，
    原本 accept_homophone_edits 收下 臺→台 (同音)；現在每段寫回詞彙的「臺灣大學」。"""
    pytest.importorskip("pypinyin")
    monkeypatch.setattr(tp, "PRE_CSC", False)

    async def fake_complete(kind, prompt, system, temperature, max_tokens, stats, should_stop):
        return "說話人1：王經理說台灣大學下週來。"
    monkeypatch.setattr(tp, "_complete", fake_complete)
    res = asyncio.run(tp.polish_transcript("說話人1：王經理說台灣大學下週來。", mode, engine="llm" if mode == "fix" else None,
                                           glossary=[TERM]))
    assert TERM in res["polished"] and "台灣大學" not in res["polished"]
