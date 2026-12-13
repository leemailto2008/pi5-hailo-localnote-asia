"""馬來文印尼拼法改回馬來西亞拼法 (12-14，code_dispatcher/ms_spelling.py)。
例句取自 .228 會議測資 ms_short 的 Whisper-Medium (ms 用 id 解) 與 Qwen3-ASR 輸出。"""
import os
import sys
import types

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "code_dispatcher"))
sys.modules.setdefault("config", types.SimpleNamespace(WHISPER_MODEL_SIZE="small", WHISPER_DEVICE="cpu", WHISPER_COMPUTE_TYPE="int8",
                                                       DEFAULT_TTS_VOICE="zh-TW-HsiaoChenNeural", DATA_DIR="/tmp"))

import ms_spelling as ms  # noqa: E402
import yue_colloquial as yc  # noqa: E402


@pytest.mark.parametrize("raw, want", [
    ("Mesyuarat seterusnya pada hari Kamis.", "Mesyuarat seterusnya pada hari Khamis."),
    ("kamis depan", "khamis depan"),
    ("Pelanggan meminta diskon 6 peratus.", "Pelanggan meminta diskaun 6 peratus."),
    ("Percobaan 30 hari bermula esok.", "Percubaan 30 hari bermula esok."),
    ("kontrak perlu tanda tangani minggu ini", "kontrak perlu tandatangani minggu ini"),
    ("Tanda tangan di sini.", "Tandatangan di sini."),
    ("Kevin bertanggung jawab atas pembaikan.", "Kevin bertanggungjawab atas pembaikan."),
    ("tanggung jawab kita", "tanggungjawab kita"),
])
def test_indonesian_spelling_to_malay(raw, want):
    assert ms.ms_spelling_fix(raw) == want


@pytest.mark.parametrize("text", [
    "",
    "Mesyuarat pada hari Khamis, diskaun 6 peratus, percubaan 30 hari.",   # 已經是馬來文寫法
    "Kami baru sahaja selesai.",                                          # 兩邊都通的寫法不換
    "Kadar diskonto bank naik.",                                          # 只換整個詞 (diskon 後面接字母不算)
    "Sekamis",                                                            # 詞中間的 kamis 不算
])
def test_unchanged(text):
    assert ms.ms_spelling_fix(text) == text


def test_idempotent():
    once = ms.ms_spelling_fix("Kamis: diskon, percobaan, tanda tangan, bertanggung jawab.")
    assert once == "Khamis: diskaun, percubaan, tandatangan, bertanggungjawab."
    assert ms.ms_spelling_fix(once) == once


def test_fix_for_language_only_ms():
    text = "Mesyuarat hari Kamis, minta diskon."
    assert yc.fix_for_language(text, "ms") == "Mesyuarat hari Khamis, minta diskaun."
    for lang in ("auto", "en", "fr", "es", "ar", "zh", "yue"):
        assert yc.fix_for_language(text, lang) == text


def test_yue_still_fixed():
    assert yc.fix_for_language("佢系負責人", "yue") == "佢係負責人"
