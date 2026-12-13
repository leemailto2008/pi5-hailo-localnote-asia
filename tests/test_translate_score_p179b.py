"""P179b：舊的 *.live_tr.json 保留原文的段沒有 kept 欄位、只有 out＝src，不算數字漏網 (12-13 PC 收件跑 .cc_scratch/ltr 時發現)。PI5_* 清掉。"""
import os
import sys
import types

import pytest

sys.modules.setdefault("config", types.SimpleNamespace(WHISPER_MODEL_SIZE="small", WHISPER_DEVICE="cpu", WHISPER_COMPUTE_TYPE="int8",
                                                       DEFAULT_TTS_VOICE="x", DATA_DIR=os.path.join(os.path.dirname(__file__), "_tmp_data")))

import translate_score as ts  # noqa: E402


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for k in list(os.environ):
        if k.startswith("PI5_"):
            monkeypatch.delenv(k)


def leak(segs):
    r = ts.score({"mode": "x", "segments": segs, "live_tr_lat_p50": 1.0, "live_tr_lat_p90": 2.0})
    return r["num_leak"], r["num_checked"]


def test_old_dump_kept_without_flag_not_checked():
    # 11 月的檔：「十0」原文沒翻、out＝src、沒有 kept 欄位 → 是顯示原文，不是漏網
    src = "已經加裝十0只警示燈，並在10月15日前完成全員複訓。"
    assert leak([{"src": src, "out": src, "target": "en"}]) == (0, 0)


def test_translated_wrong_number_still_counted():
    assert leak([{"src": "預算22萬", "out": "Budget 23,000", "target": "en"}]) == (1, 1)


def test_same_after_normalizing_punctuation_not_checked():
    # 只差標點／空白 (scoring.norm) 也算譯文＝原文
    assert leak([{"src": "共 3 台。", "out": "共3台", "target": "en"}]) == (0, 0)
