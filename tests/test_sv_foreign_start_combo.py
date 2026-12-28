# -*- coding: utf-8 -*-
"""proposal/sv-foreign-start (v3b＋底噪片插回) 兩個一起的整合測試：用 P228 的 meeting_minutes harness 跑整場。
外語 (西文) 會議第 1 片 SenseVoice 輸出被當底噪、之後 5 片被標 ja／ko (亂碼)、再標 en 的西文 (觸發)：
- 前 2 個記下的片 (底噪片＋第 1 片亂碼) 補比對都判外語 → 佐證 2 片 → 多記的 4 片也補 (v3b)；
- 外語模式成立，亂碼段換成 Whisper 的字 (錄音中＋錄完)；
- 底噪片錄完插回第 0 段 (插回提案)。
日／韓文會議 (真日／韓文、開頭一片底噪) 遇到判外語的觸發片：佐證不夠，多記的不補、不插 (＝8ddcef1 的 Whisper 次數)。"""
import pytest

import test_review_sv_early_p228 as T
from test_review_sv_early_p228 import m  # noqa: F401  (module fixture)

pytestmark = pytest.mark.skipif(
    "def insert_foreign_gaps(" not in T.GUARD_SRC or "def extra_backfill_allowed(" not in T.GUARD_SRC,
    reason="這檔只審 v3b＋底噪片插回合在一起的分支")


@pytest.mark.parametrize("lang", ["ja", "ko"])
def test_spanish_meeting_noise_first_then_junk_all_fixed(m, monkeypatch, lang):
    junk = f"{lang}_es"
    kinds = [f"{lang}_noise_es"] + [junk] * 5 + ["en_es"] * 2
    run = T._run_meeting(m, monkeypatch, kinds)
    assert run.per_slice[6] == 1 + 6                                   # 觸發片：補 6 個記下的片＋自己
    assert run.guard.extra_backfill_allowed()
    assert run.segs == [T.ES_WH] * 8                                   # 第 0 片插回、亂碼全換、後面照用 Whisper
    assert run.recs[0] is run.slices[0] and run.slices[0].get("use") == "whisper"
    assert len(run.live_segs) == 7                                     # 錄音中 (錄完補換前) 第 0 片還沒有


def test_english_meeting_mislabeled_ko_real_english_trigger(m, monkeypatch):
    """英文輸入：英文會議前 6 片被標 ko、第 7 片真英文 (判支援) → 觸發片不是判外語，多記的不補 (＝8ddcef1 的 3 次)；
    前 2 片判外語只有 2 票、加上觸發片支援票，外語模式不成立；沒有底噪片，不插。"""
    kinds = ["ko_en"] * 6 + ["en"] * 2
    run = T._run_meeting(m, monkeypatch, kinds)
    assert run.per_slice[6] == 1 + 2
    assert not run.guard.foreign_mode()
    assert len(run.segs) == len(run.live_segs) == 8


@pytest.mark.parametrize("lang", ["ja", "ko"])
def test_ja_ko_meeting_noise_first_foreign_trigger_no_extra_no_insert(m, monkeypatch, lang):
    """日／韓文會議：第 1 片底噪 (Whisper 寫西文，判外語＝1 片佐證)、之後真日／韓文，觸發片判外語 →
    只有 1 片佐證，多記的不補 (觸發片 3 次)；不是外語會議，底噪片不插。"""
    kinds = [f"{lang}_noise_es"] + [lang] * 5 + ["en_es"]
    run = T._run_meeting(m, monkeypatch, kinds)
    assert not run.guard.extra_backfill_allowed()
    assert run.per_slice[6] == 1 + 2
    assert not run.guard.foreign_mode()
    assert run.slices[0] not in run.recs and len(run.segs) == len(run.live_segs)
