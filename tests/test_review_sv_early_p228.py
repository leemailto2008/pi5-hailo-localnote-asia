"""P228 (localnote@mac，PC 暫編 P225，2026-12-21)：交叉審 35592bf..c1f307c 的重現測試 (A、B 部分，只報不修)。

審查對象：c1f307c (relay main)。報告：mac_reports/P228-localnote-sv-early-defer-review.md。
範圍：
  A1  8ddcef1  sv_lang_guard.EARLY_DEFER_LANGS＋ForeignLangGuard.wants_early_defer；voice_pipeline 的 SenseVoice 分支
               (開頭 DEFER_MAX 片標 ja／ko 也 defer、之後一起補比對；每片只呼叫一次 should_probe)
  A2  38c2581  summary_utils.drop_duplicate_bullets：同一段重複的佔位「- 無」只留一條
  B3  370cc57  e2e.py 的 metrics 存 stt_engine／asr_language (engine_audit 稽核得到)
  B4  20e6ad8  minutes_num_audit.month_numbers：逐字稿的月份名稱算進逐字稿的數字
以 c1f307c 的行為為準。提案 (sv-early-defer-more，patch 0001～0003) 上結果會變的幾條用 _HAS_PROPOSAL 標 skip，
提案本身的測試在 test_review_sv_defer_more_p228.py。

做法：
- meeting_minutes 的切片迴圈是 2,000 行 async 方法裡的閉包，照 P223 的 harness 重寫切片處理，「錄音中補換」與「錄完補換」
  兩段直接從 meeting_minutes.py 原始碼用 ast 取出來 exec (產品改了，這裡跟著變)。
- 「8ddcef1 以前」＝同一個 ForeignLangGuard 但沒有 wants_early_defer (voice_pipeline 用 getattr 看有沒有，沒有就照原本)。
- 假 config (DATA_DIR 指到 tmp)、PI5_* 全部清掉、sv_worker／stt_worker 換假模組；不用 NPU、不開音訊裝置、不 sleep。
- tools/e2e 只 import 純函式 (month_numbers／missing_numbers／split_engines／counts_for／judge／detect_lang)，餵自己造的字串；
  engine_audit.audit 只掃 tmp_path 裡自己寫的假 e2e_*.json，不跑任何工具的主程式、不讀資料目錄。
- 日文、韓文、英文輸入：請看 1～9 每一項都有 (報告附「項目 × 日／韓／英」對照表)。
- 隨機測試用 random.Random(固定種子)：SEED_SEQ＝2281 (300 組切片序列)。
- 會失敗的 (和自己的 docstring／commit 說明不一致) 寫 strict xfail；不改 code_dispatcher/、hailo_whisper/、tools/e2e/。
- 檔案是 UTF-8；日文、韓文直接寫，阿拉伯文用 \\u 跳脫 (Windows 上讀檔不受 cp950 影響)。
未在 Windows／Pi 驗證；未用真實資料驗證 (只用自己造的切片文字、合成音訊與 tmp 目錄)。
"""
import ast
import functools
import importlib
import json
import os
import random
import re
import sys
import textwrap
import types
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parent.parent
CD = ROOT / "code_dispatcher"
E2E = ROOT / "tools" / "e2e"
MM_SRC = (CD / "meeting_minutes.py").read_text(encoding="utf-8")
GUARD_SRC = (CD / "sv_lang_guard.py").read_text(encoding="utf-8")
E2E_SRC = (E2E / "e2e.py").read_text(encoding="utf-8")
# 提案 (sv-early-defer-more) 套上了沒：等同 hasattr(sv_lang_guard, "EARLY_DEFER_MAX")，但收集測試時還不 import 模組
_HAS_PROPOSAL = re.search(r"^\s*EARLY_DEFER_MAX\s*=", GUARD_SRC, re.M) is not None
_ON_PROPOSAL = pytest.mark.skipif(_HAS_PROPOSAL, reason="提案 (EARLY_DEFER_MAX／TTL) 上行為不同，見 test_review_sv_defer_more_p228.py")

SEED_SEQ = 2281


@pytest.fixture(autouse=True)
def _no_pi5_env(monkeypatch):
    for k in list(os.environ):
        if k.startswith("PI5_"):
            monkeypatch.delenv(k, raising=False)


# ---- 切片種類：(SenseVoice 語言標記, SenseVoice 原始文字, Whisper 文字, emotion)；Whisper 文字 None＝寫中文、"FAIL"＝NPU 不能用 ----
NEU, UNK = "<|NEUTRAL|>", "<|EMO_UNKNOWN|>"
EN = "we will meet again next tuesday morning at nine"
JA = "それでは今週の定例会議を始めます。"
KO = "이번 주 정기 회의를 시작하겠습니다."
ZH = "我們下週二再開會"
KO_JUNK = "본, 그 소라 해."                       # 8ddcef1 的 fr_short 開頭亂碼
JA_JUNK = "上の エペセモスラル を見て"              # 8ddcef1 的藍牙 es_short 開頭亂碼 (改短)
EN_JUNK = "Iju could show the technique as the presenttaion andem containedtrainos personas."
ES_WH = "Hay un curso de técnicas de presentación el 2 de septiembre con 30 plazas."
DE_SV = "Then the high Schule offen to Morgen fruh"
DE_WH = "Dann ist die Schule morgen früh geöffnet."
EN_ACC_SV = "Wishy pressing a nu trainee shed you nexed wick"   # 口音很重的英文：SenseVoice 寫歪，和 Whisper 沒有共同單字 → 判外語
EN_ACC_WH = "We should present the new training schedule next week"
KINDS = {
    "en": ("<|en|>", EN, EN, NEU),                 # 真英文 → ok
    "ja": ("<|ja|>", JA, JA, NEU),                 # 真日文 (Whisper 寫日文) → ok
    "ko": ("<|ko|>", KO, KO, NEU),                 # 真韓文 → ok
    "zh": ("<|zh|>", ZH, None, NEU),               # 中文：不比對 (外語模式時比對 → ok)
    "ko_es": ("<|ko|>", KO_JUNK, ES_WH, NEU),      # 西文被標 ko (亂碼) → foreign
    "ja_es": ("<|ja|>", JA_JUNK, ES_WH, NEU),      # 西文被標 ja → foreign
    "en_es": ("<|en|>", EN_JUNK, ES_WH, NEU),      # 西文被標 en → foreign
    "zh_es": ("<|zh|>", "嗯那個就是", ES_WH, NEU),  # 西文被標 zh：外語模式前不比對
    "ko_en": ("<|ko|>", KO_JUNK, EN, NEU),         # 英文被標 ko (亂碼)：sv_lang 不是 en、Whisper 寫拉丁字母 → foreign
    "ja_en": ("<|ja|>", JA_JUNK, EN, NEU),         # 英文被標 ja → foreign
    "en_acc": ("<|en|>", EN_ACC_SV, EN_ACC_WH, NEU),
    "en_de": ("<|en|>", DE_SV, DE_WH, NEU),        # 德文被標 en → foreign
    "en_short": ("<|en|>", "Thank you.", "Thank you.", NEU),   # Whisper 只有 2 個字 → None (看不出來)
    "en_blank": ("<|en|>", "Oh.", "", UNK),        # 底噪片標 en：SenseVoice 當底噪略過、Whisper 寫空字串 → None
    "ko_noise_es": ("<|ko|>", "본.", ES_WH, UNK),   # SenseVoice 輸出被當底噪略過 (sv_is_noise)，Whisper 寫西文
    "ja_noise_es": ("<|ja|>", "あ。", ES_WH, UNK),
    "en_noise_es": ("<|en|>", "Oh.", ES_WH, UNK),
    "en_fail": ("<|en|>", DE_SV, "FAIL", NEU),
}


@pytest.fixture(scope="module")
def m(tmp_path_factory):
    """假 config (DATA_DIR 指到 tmp)、PI5_* 清掉後重新 import voice_pipeline／sv_lang_guard／summary_utils；測完還原 sys.modules。"""
    data_dir = tmp_path_factory.mktemp("p228_data")
    with pytest.MonkeyPatch.context() as mp:
        for k in list(os.environ):
            if k.startswith("PI5_"):
                mp.delenv(k, raising=False)
        mp.setitem(sys.modules, "config", types.SimpleNamespace(
            WHISPER_MODEL_SIZE="small", WHISPER_DEVICE="cpu", WHISPER_COMPUTE_TYPE="int8",
            DEFAULT_TTS_VOICE="zh-TW-HsiaoChenNeural", DATA_DIR=str(data_dir)))
        for name in ("voice_pipeline", "sv_lang_guard", "stt_worker", "meeting_minutes"):
            mp.delitem(sys.modules, name, raising=False)
        mp.syspath_prepend(str(CD))
        ns = types.SimpleNamespace(vp=importlib.import_module("voice_pipeline"), g=importlib.import_module("sv_lang_guard"),
                                   su=importlib.import_module("summary_utils"))
        if not ns.g.ENABLED:
            pytest.skip("PI5_SV_FOREIGN_GUARD=0：外語比對關著")
        yield ns


class _Fakes:
    """sv_worker／stt_worker 換成假的：第幾片由音訊第 0 個樣本 (= 片號) 決定；記下每次 Whisper 呼叫的片號。"""

    def __init__(self, kinds):
        self.kinds, self.whisper_calls = kinds, []

    def sv(self, audio, language=None):
        lang, text, _w, emo = KINDS[self.kinds[int(audio[0])]]
        return {"text": text, "raw_text": text, "lang": lang, "emotion": emo, "tokens": ["x"], "timestamps": [0.1]}

    def whisper(self, audio, language=None, **kw):
        k = int(audio[0])
        self.whisper_calls.append(k)
        w = KINDS[self.kinds[k]][2]
        if w == "FAIL":
            raise RuntimeError("fake: Hailo NPU busy")
        return {"text": ZH if w is None else w, "model": "Whisper-Medium"}


def _install(monkeypatch, fakes):
    monkeypatch.setitem(sys.modules, "sv_worker", types.SimpleNamespace(
        LIVE_POST_LABEL="post", live_label=lambda: "SenseVoice", sv_worker=types.SimpleNamespace(transcribe=fakes.sv)))
    monkeypatch.setitem(sys.modules, "stt_worker", types.SimpleNamespace(stt_worker=types.SimpleNamespace(transcribe=fakes.whisper)))


def _guard_cls(g, mode):
    """new＝現行 (c1f307c)；pre＝8ddcef1 以前 (沒有 wants_early_defer／early_defer → voice_pipeline 照原本)。
    每個 guard 都數 should_probe 每片呼叫幾次。"""
    class Counting(g.ForeignLangGuard):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self.probe_calls = []

        def should_probe(self, sv_lang):
            self.probe_calls.append(sv_lang)
            return super().should_probe(sv_lang)

    if mode == "new":
        return Counting

    class Pre(Counting):
        wants_early_defer = None
        early_defer = None
        drop_early_if_ok = None
    return Pre


# ---- 從 meeting_minutes.py 取出原始碼片段 ----

@functools.lru_cache(maxsize=None)
def _pipeline_fn():
    tree = ast.parse(MM_SRC)
    return next(n for n in ast.walk(tree) if isinstance(n, ast.AsyncFunctionDef) and n.name == "_pipeline_worker")


def _seg(node):
    return textwrap.dedent(ast.get_source_segment(MM_SRC, node, padded=True)) + "\n"


@functools.lru_cache(maxsize=None)
def _early_retro_code():
    """切片迴圈裡「外語會議一成立就補換」那個 if (baa2a14＋P223 #4 的遺忘窗)。"""
    node = next(n for n in ast.walk(_pipeline_fn()) if isinstance(n, ast.If) and "foreign_retro_done" in ast.unparse(n.test))
    return compile(_seg(node), "<meeting_minutes early retro>", "exec")


@functools.lru_cache(maxsize=None)
def _end_retro_code():
    """錄完的補換：n_retro = retro_foreign_segments(...) 和下一個 if n_retro。"""
    for parent in ast.walk(_pipeline_fn()):
        for field in ("body", "orelse", "finalbody"):
            body = getattr(parent, field, None)
            if not isinstance(body, list):
                continue
            for i, st in enumerate(body):
                if isinstance(st, ast.Assign) and any(getattr(t, "id", "") == "n_gap" for t in st.targets):
                    # 12-21 R4 提案：錄完先插回底噪片 (n_gap 和下一個 if，P232 低2 起放在存檔前)、再補換 (n_retro 和下一個 if)，兩段分開抽
                    k = next(j for j in range(i, len(body)) if isinstance(body[j], ast.Assign)
                             and any(getattr(t, "id", "") == "n_retro" for t in body[j].targets))
                    return compile(_seg(body[i]) + _seg(body[i + 1]) + _seg(body[k]) + _seg(body[k + 1]),
                                   "<meeting_minutes end retro>", "exec")
                if isinstance(st, ast.Assign) and any(getattr(t, "id", "") == "n_retro" for t in st.targets):
                    return compile(_seg(st) + _seg(body[i + 1]), "<meeting_minutes end retro>", "exec")
    raise AssertionError("找不到錄完補換")


def _run_meeting(m, monkeypatch, kinds, times=None, step=8.0, mode="new", tail_from=None, patch=None):
    """一場 SenseVoice＋語系自動的錄音 (照 meeting_minutes 1650–1735 行的切片處理)。
    mode：new＝現行、pre＝8ddcef1 以前。times：每片的時間 (預設 i × step)，guard 的時鐘＝這片的時間 (假時鐘，不 sleep)。
    回傳每片的 Whisper 呼叫次數 (per_slice)、即時稿段落、每片處理完的即時稿 (previews)、高精度稿選片 (refine) 等。"""
    g, vp, su = m.g, m.vp, m.su
    fakes = _Fakes(kinds)
    _install(monkeypatch, fakes)
    times = times or [i * step for i in range(len(kinds))]
    now = [0.0]
    guard = _guard_cls(g, mode)(clock=lambda: now[0])
    if patch:
        patch(guard)
    retro_calls = []

    def retro(*a, **k):
        n = g.retro_foreign_segments(*a, **k)
        retro_calls.append(n)
        return n

    ns = {"lang_guard": guard, "foreign_retro_done": [False], "live_segments": [], "live_seg_recs": [], "curr_preview": "",
          "asr_lang": "auto", "retro_foreign_segments": retro, "clean_live_segment": su.clean_live_segment,
          "live_join_sep": su.live_join_sep, "print": lambda *a, **k: None,
          "insert_foreign_gaps": getattr(g, "insert_foreign_gaps", lambda *a, **k: 0), "live_gap_recs": []}
    early = _early_retro_code()
    segs, recs, slices, previews, per_slice, outs = ns["live_segments"], ns["live_seg_recs"], [], [], [], []
    early_at = None
    for i in range(len(kinds)):
        now[0] = times[i]
        if tail_from is not None and i == tail_from:
            guard.tail_only = True
        audio = np.zeros(16000, dtype=np.float32)
        audio[0] = i
        live_rec = {"s": int(times[i] * 16000), "n": 16000, "src": "other"}
        ns["live_rec"] = live_rec
        slices.append(live_rec)
        sv_res = {}
        n0, p0 = len(fakes.whisper_calls), len(guard.probe_calls)
        text = vp.speech_to_text_live(audio, "sensevoice", sv_out=sv_res, lang_guard=guard)
        assert len(guard.probe_calls) - p0 == 1          # 8ddcef1：每片只呼叫一次 should_probe
        per_slice.append(len(fakes.whisper_calls) - n0)
        outs.append(sv_res)
        if sv_res.get("tokens") is not None:
            live_rec.update(src="sv", text=sv_res.get("raw_text", ""), lang=sv_res.get("lang", ""),
                            emotion=sv_res.get("emotion", ""), tokens=sv_res["tokens"], ts=sv_res.get("timestamps") or [])
            if sv_res.get("wtext") is not None:
                live_rec["wtext"] = sv_res["wtext"]
                if sv_res.get("use") == "whisper":
                    live_rec["use"] = "whisper"
            elif sv_res.get("probe_deferred"):
                sv_res["_rec"] = live_rec
        clean_t = su.clean_live_segment(text.strip().replace("�", ""), "auto") if text and text.strip() else ""
        if not (clean_t and clean_t not in ("-", ",", "，", "。", "、")) and live_rec.get("src") == "sv":
            ns["live_gap_recs"].append((len(segs), live_rec))   # 12-21 R4 提案：照 meeting_minutes 記 SenseVoice 沒出字的片
        if text and text.strip():
            if clean_t and clean_t not in ("-", ",", "，", "。", "、"):
                segs.append(clean_t)
                recs.append(live_rec)
                if len(segs) == 1:
                    ns["curr_preview"] = clean_t
                else:
                    ns["curr_preview"] = ns["curr_preview"] + su.live_join_sep(segs[-2], clean_t, "auto") + clean_t
                before = ns["foreign_retro_done"][0]
                exec(early, ns)
                if ns["foreign_retro_done"][0] and not before:
                    early_at = i
        previews.append(ns["curr_preview"])
    live_segs = list(segs)
    exec(_end_retro_code(), ns)
    refine = g.refine_whisper_choices([
        {"sv_lang": s.get("lang", ""), "sv_text": s.get("text", ""), "wtext": s.get("wtext")} if s.get("src") == "sv" else {}
        for s in slices])
    return types.SimpleNamespace(previews=previews, final=ns["curr_preview"], segs=list(segs), live_segs=live_segs,
                                 refine=refine, fm=guard.foreign_mode(), guard=guard, slices=slices, early_at=early_at,
                                 retro_calls=retro_calls, recs=recs, outs=outs, per_slice=per_slice,
                                 wtext=[s.get("wtext") for s in slices], whisper_calls=fakes.whisper_calls)


def _both(m, monkeypatch, kinds, **kw):
    return _run_meeting(m, monkeypatch, kinds, **kw), _run_meeting(m, monkeypatch, kinds, mode="pre", **kw)


# =====================================================================================================================
# 請看 1：名額共用 (開頭標 ja／ko 的片用掉 DEFER_MAX) 與真的日／韓文會議記下的片
# =====================================================================================================================

@pytest.mark.parametrize("head", [["ja_en", "ja_en"], ["ko_en", "ko_en"], ["ko_en", "ja_en"]], ids=["ja", "ko", "ko_ja"])
def test_i1_english_meeting_first_two_mislabeled_backfill_moves_one_slice_earlier(m, monkeypatch, head):
    """提醒：英文會議開頭兩片被標 ja／ko (亂碼)。第一段字不變慢 (前兩片都不叫 Whisper)；名額用完，第一片標 en 的片 (第 3 片)
    當場比對＋補前兩片＝同一片同步 3 次 Whisper。8ddcef1 以前：ja／ko 片不比對、標 en 的前兩片先跳，第 5 片才同步 3 次 (補 en 兩片＋這片)。
    同步 3 次提早兩片 (約 16 s) 發生；開錄預載 Whisper 還沒好時這 3 次要等載入。"""
    new, pre = _both(m, monkeypatch, head + ["en"] * 6)
    assert new.per_slice[:2] == [0, 0] and pre.per_slice[:2] == [0, 0]
    assert new.per_slice[2] == 3 and pre.per_slice[2:5] == [0, 0, 3]
    assert new.segs[:2] == pre.segs[:2] and EN not in new.segs[:2]               # 補比對判外語 (2 票) 但不換
    assert new.wtext[:2] == [EN, EN]
    assert not new.fm and new.final == pre.final


def test_i1_english_meeting_one_mislabeled_slice(m, monkeypatch):
    """英文會議只有第一片被標 ko：第 2 片 (en) 照樣先跳 (名額剩 1)，第 3 片同步 3 次；8ddcef1 以前第 4 片才 3 次。"""
    new, pre = _both(m, monkeypatch, ["ko_en"] + ["en"] * 6)
    assert new.per_slice[:3] == [0, 0, 3] and pre.per_slice[:4] == [0, 0, 0, 3]


def test_i1_plain_english_meeting_unchanged(m, monkeypatch):
    """全部標 en 的英文會議：8ddcef1 不影響 (沒有 ja／ko 片)。"""
    new, pre = _both(m, monkeypatch, ["en"] * 12)
    assert new.per_slice == pre.per_slice and new.final == pre.final and new.whisper_calls == pre.whisper_calls


@pytest.mark.parametrize("lang", ["ja", "ko"])
def test_i1_ja_ko_meeting_first_english_slice_costs_three_whisper_calls(m, monkeypatch, lang):
    """提醒：真的日／韓文會議，第 3 片出現一片標 en (真英文)：8ddcef1 在這片同步叫 3 次 Whisper (補前兩片＋這片，
    結果全判支援、字一個都不換)；8ddcef1 以前這片先跳 (0 次)。之後沒有別的標 en 的片時，8ddcef1 以前整場 0 次。"""
    new, pre = _both(m, monkeypatch, [lang, lang, "en"] + [lang] * 5)
    assert new.per_slice[2] == 3 and sum(new.per_slice) == 3
    assert pre.per_slice[2] == 0 and sum(pre.per_slice) == 0
    assert new.final == pre.final and not new.fm


@pytest.mark.parametrize("lang", ["ja", "ko", "en"])
def test_i1_pending_is_per_meeting_and_never_backfilled(m, monkeypatch, lang):
    """真的日／韓文會議：記下的片 (音訊陣列) 留在 guard._pending 直到這場結束，永遠不補比對、不叫 Whisper；
    guard 每場新建 (下一場 pending 是空的)。英文會議：記下的兩片在第 3 片補完，pending 清空。"""
    run = _run_meeting(m, monkeypatch, [lang] * 10, tail_from=8)
    early_max = getattr(m.g, "EARLY_DEFER_MAX", m.g.DEFER_MAX)
    if lang == "en":
        assert run.guard._pending == [] and run.per_slice[2] == 3
    else:
        assert run.whisper_calls == [] and len(run.guard._pending) == min(early_max, 8)
        assert all(it["audio"] is not None and it["sv_out"] is run.outs[k] for k, it in enumerate(run.guard._pending))
        assert not run.guard.wants_early_defer(f"<|{lang}|>")      # 錄音結束 (tail_only) 後不再記
    nxt = m.g.ForeignLangGuard(clock=lambda: 0.0)
    assert nxt._pending == [] and nxt._deferred_total == 0


@pytest.mark.parametrize("lang", ["<|ja|>", "<|ko|>", "<|en|>"])
def test_i1_wants_early_defer_contract(m, lang):
    """wants_early_defer 的 docstring 條件 (直接呼叫)：只收 ja／ko；錄音尾端 (tail_only) 不收；已是外語會議不收。
    管線裡外語模式時 should_probe 一定 True、不會走到這裡 (突變 A10 在管線等價)，這條釘住函式本身。"""
    g = m.g
    fresh = g.ForeignLangGuard(clock=lambda: 0.0)
    assert fresh.wants_early_defer(lang) is (lang != "<|en|>")
    tail = g.ForeignLangGuard(clock=lambda: 0.0)
    tail.tail_only = True
    assert not tail.wants_early_defer(lang)
    foreign = g.ForeignLangGuard(clock=lambda: 0.0)
    for _ in range(3):
        foreign.decide("<|en|>", EN_JUNK, ES_WH)
    assert foreign.foreign_mode() and foreign._deferred_total == 0
    assert not foreign.wants_early_defer(lang)


def test_i1_guard_created_per_job_and_released_in_finally():
    """guard 在 _pipeline_worker 裡每場新建；外層 finally 把 self._lang_guard 放掉 (pending 的音訊跟著 guard 釋放)。"""
    fn = _pipeline_fn()
    src = ast.unparse(fn)
    assert "lang_guard = ForeignLangGuard() if" in src
    outer = next(n for n in fn.body if isinstance(n, ast.Try) and n.finalbody)
    fin = "\n".join(ast.unparse(st) for st in outer.finalbody)
    assert "self._lang_guard = None" in fin


@pytest.mark.parametrize("head", [["ko_en", "ko_en"], ["ja_en", "ja_en"]], ids=["ko", "ja"])
def test_i1_mislabeled_english_votes_foreign_and_lowers_bar(m, monkeypatch, head):
    """提醒：英文被標 ja／ko 的片補比對後判「外語」(whisper_verdict：sv_lang 不是 en、Whisper 寫拉丁字母)。
    英文會議開頭兩片這樣、之後一片口音重的英文也判外語 → 3 票成立外語模式 (8ddcef1 以前要 3 片標 en 的都判外語)。
    結果：開頭亂碼換成 Whisper 的英文 (變好)，口音片也換 (仍是英文)，但外語模式期間每片都叫 Whisper。"""
    kinds = head + ["en", "en_acc"] + ["en"] * 6
    new, pre = _both(m, monkeypatch, kinds)
    assert new.early_at == 3 and pre.early_at is None
    assert new.live_segs[:2] == [EN, EN] and new.live_segs[3] == EN_ACC_WH
    assert sum(new.per_slice) > sum(pre.per_slice)
    # 英文 (日文、韓文) 本身照用 SenseVoice 的字
    assert all(s == EN for k, s in enumerate(new.live_segs) if kinds[k] == "en")


# =====================================================================================================================
# 請看 2：底噪片 (已知沒修)：先記下的片 SenseVoice 輸出被當底噪略過 → 補比對拿到 Whisper 文字也沒段落可換
# =====================================================================================================================

@pytest.mark.parametrize("first", ["ko_noise_es", "ja_noise_es", "en_noise_es"], ids=["ko", "ja", "en"])
def test_i2_noise_slice_backfilled_but_dropped_from_live(m, monkeypatch, first):
    """西文會議第一片 SenseVoice 標 ko／ja／en 但輸出被當底噪 (sv_is_noise) → 錄音中不進 live_segments／live_seg_recs。
    之後補比對時這片拿到 Whisper 文字 (寫回 live_asr_slices 那筆)。12-21 R4 提案 (insert_foreign_gaps)：錄完是外語會議 →
    照記下的位置 (第 0 段) 插回 Whisper 的字 (原本即時稿掉這一句)；錄音中的預覽照舊沒有 (錄音中不插)。
    高精度稿 refine_whisper_choices 照樣選到這片。"""
    run = _run_meeting(m, monkeypatch, [first] + ["en_es"] * 4)
    assert run.slices[0].get("wtext") == ES_WH                  # 補比對有做
    assert run.slices[0] in run.recs and run.recs[0] is run.slices[0]
    assert len(run.segs) == 5 and run.segs == [ES_WH] * 5        # 錄完插回第一句
    assert run.slices[0].get("use") == "whisper"
    assert run.live_segs == [ES_WH] * 4                          # 錄音中 (錄完補換前) 還沒有那句：錄完才插
    assert 0 in run.refine                                       # 高精度稿也補得回來


# =====================================================================================================================
# 請看 5：錄音中補換的遺忘窗 (8ddcef1：記下的兩片在 300 s 窗外時錄音中不換、錄完換)
# =====================================================================================================================

@pytest.mark.parametrize("head", [
    pytest.param("ko_es", marks=_ON_PROPOSAL), pytest.param("ja_es", marks=_ON_PROPOSAL), "en_es"], ids=["ko", "ja", "en"])
def test_i5_late_foreign_mode_early_slices_outside_window(m, monkeypatch, head):
    """西文會議開頭兩片 (ko／ja／en 標記) 先記下，之後 40 片都標 zh (外語模式前不比對)，第一片標 en 的片在 336 s。
    補比對時那兩片的票已經超過 300 s (LanguageMemory 不收)，外語模式在 352 s 成立 → 錄音中補換的窗口從 52 s 起，
    開頭兩片不換 (P223 #4 的設計)；錄完時仍是外語會議 → 錄完的補換照換。提案上 ko／ja 的片放超過 90 s 會被丟 (另檔)。"""
    kinds = [head, head] + ["zh_es"] * 40 + ["en_es"] * 3
    run = _run_meeting(m, monkeypatch, kinds)
    assert run.early_at == 44 and run.fm
    assert run.wtext[0] == ES_WH and run.wtext[1] == ES_WH
    assert run.live_segs[0] != ES_WH and run.live_segs[1] != ES_WH   # 錄音中沒換
    assert run.segs[0] == ES_WH and run.segs[1] == ES_WH             # 錄完換了


@pytest.mark.parametrize("head", ["ko_es", "ja_es", "en_es"], ids=["ko", "ja", "en"])
def test_i5_normal_foreign_meeting_replaced_during_recording(m, monkeypatch, head):
    """一般的西文會議 (第 3 片就標 en)：開頭兩片在窗口內，外語模式一成立 (第 3 片) 錄音中就換掉。"""
    run = _run_meeting(m, monkeypatch, [head, head] + ["en_es"] * 4)
    assert run.early_at == 2 and run.previews[2].count(ES_WH) == 3


# =====================================================================================================================
# 請看 6：refine 路徑 (高精度稿視窗投票)
# =====================================================================================================================

# P228 低1：12-21 localnote@pc 已修，strict xfail 拿掉
@pytest.mark.parametrize("kinds", [["ja"] * 4 + ["en_de"] * 3 + ["ja"] * 2, ["ja"] * 2 + ["en_de"] * 3 + ["ja"] * 2,
                                   ["ko"] * 4 + ["en_de"] * 3 + ["ko"] * 2, ["ko"] * 2 + ["en_de"] * 3 + ["ko"] * 2],
                         ids=["ja4", "ja2", "ko4", "ko2"])
def test_i6_ja_ko_meeting_with_foreign_stretch_refine_same_as_before(m, monkeypatch, kinds):
    """日／韓文會議中間一段德文 (3 片被標 en)。8ddcef1 以前：德文 3 片判外語 → 高精度稿 3 片都換、錄完時仍是外語模式。
    8ddcef1：第一片德文觸發補比對開頭兩片日／韓文 (判支援) → 票 [ok, ok, f, f, f]，之後的日／韓文片在外語模式中也比對 (ok)，
    refine 視窗只剩 3/6 → 一片都不選。"""
    new, pre = _both(m, monkeypatch, kinds)
    k = kinds.index("en_de")
    assert pre.refine == [k, k + 1, k + 2]
    assert new.refine == pre.refine


@pytest.mark.parametrize("kinds", [["en"] * 4 + ["en_de"] * 3 + ["en"] * 2], ids=["en"])
def test_i6_english_meeting_with_foreign_stretch_unchanged(m, monkeypatch, kinds):
    """英文會議同樣一段德文：英文片本來就投支援票，8ddcef1 沒有 ja／ko 片 → 選片、即時稿和以前一樣。"""
    new, pre = _both(m, monkeypatch, kinds)
    assert new.refine == pre.refine and new.final == pre.final


def test_i6_english_meeting_mislabeled_start_refine_now_replaces(m, monkeypatch):
    """英文會議開頭兩片標 ko (亂碼)、中間一段德文：8ddcef1 讓開頭兩片有 Whisper 文字 (判外語)，高精度稿把它們換成
    Whisper 的英文，德文 3 片裡第 1 片也因多兩票外語被選 (以前一片都不選；第 2、3 片視窗 4/7、3/6 不到六成)。
    是改善 (亂碼→英文、德文→德文)，記下差異。"""
    kinds = ["ko_en", "ko_en", "en", "en", "en_de", "en_de", "en_de", "en"]
    new, pre = _both(m, monkeypatch, kinds)
    assert pre.refine == []
    assert new.refine == [0, 1, 4]


@pytest.mark.parametrize("lang", ["ja", "ko"])
def test_i6_ja_ko_meeting_with_english_word_refine_empty(m, monkeypatch, lang):
    """日／韓文會議夾一片真英文：補比對的兩片判支援，高精度稿一片都不選 (和以前一樣)。"""
    new, pre = _both(m, monkeypatch, [lang, lang, "en"] + [lang] * 6)
    assert new.refine == pre.refine == []
    # 12-21 P228 低1 修法：開頭記下的片判支援時不留 Whisper 文字、不投票 (＝8ddcef1 以前)
    assert new.wtext[0] is None and pre.wtext[0] is None


# =====================================================================================================================
# 隨機序列 (種子 SEED_SEQ)：8ddcef1 對 8ddcef1 以前的性質
# =====================================================================================================================

def _rand_kinds(rnd):
    pool = ["en", "ja", "ko", "zh", "ko_es", "ja_es", "en_es", "ko_en", "ja_en", "en_short", "en_de", "zh_es", "en_fail"]
    head = [rnd.choice(["ja", "ko", "ko_es", "ja_es", "ko_en", "ja_en", "en", "en_es"]) for _ in range(rnd.randint(0, 3))]
    return head + [rnd.choice(pool) for _ in range(rnd.randint(1, 14))]


def test_random_sequences_invariants(m, monkeypatch):
    """300 組隨機切片序列：每片只呼叫一次 should_probe (harness 裡斷言)、同一片最多叫一次 Whisper、段落數和以前一樣
    (補比對只換字、不加不減)、沒有 en／yue 標記的會議 0 次 Whisper、判支援 (ok) 的片永遠不換成 Whisper 的字。"""
    rnd = random.Random(SEED_SEQ)
    for _ in range(300):
        kinds = _rand_kinds(rnd)
        new, pre = _both(m, monkeypatch, kinds)
        assert len(new.whisper_calls) == len(set(new.whisper_calls)), kinds
        assert len(new.segs) == len(pre.segs), kinds
        if not any(KINDS[k][0] in ("<|en|>", "<|yue|>") for k in kinds):
            assert new.whisper_calls == [] and pre.whisper_calls == [], kinds
        for k, rec in enumerate(new.recs):
            kind = kinds[new.slices.index(rec)]
            if kind in ("en", "ja", "ko", "zh"):            # 真的支援語言：判 ok，永遠照用 SenseVoice 的字
                assert new.segs[k] == KINDS[kind][1], (kinds, k)


# =====================================================================================================================
# 請看 7：38c2581 佔位去重 (日文「なし」、韓文「없음」、英文「None／N/A」)
# =====================================================================================================================

def _md(summary, decisions, head=("摘要", "決議")):
    return f"## {head[0]}\n" + "".join(f"- {x}\n" for x in summary) + f"\n## {head[1]}\n" + "".join(f"- {x}\n" for x in decisions)


def _sec(su, md, title):
    mm = su._minutes_section(md, title)
    return [l.strip()[2:] for l in mm.group(2).split("\n") if l.strip().startswith("- ")] if mm else None


def test_i7_zh_placeholder_same_section_once_cross_section_kept(m):
    su = m.su
    out = su.drop_duplicate_bullets(_md(["無"], ["無", "無", "無"]))
    assert _sec(su, out, "摘要") == ["無"] and _sec(su, out, "決議") == ["無"]
    note = su.SECTION_MISSING_NOTE
    out = su.drop_duplicate_bullets(_md([note], [note, note]))
    assert _sec(su, out, "決議") == [note]


# P228 低2：12-21 localnote@pc 已修，strict xfail 拿掉
@pytest.mark.parametrize("ph", ["None", "なし", "없음", "無。"], ids=["en", "ja", "ko", "zh_period"])
def test_i7_other_placeholders_repeated_in_same_section(m, ph):
    su = m.su
    out = su.drop_duplicate_bullets(_md([ph], [ph, ph, ph]))
    assert _sec(su, out, "決議") == [ph]


@pytest.mark.parametrize("ph", ["None", "なし", "없음"], ids=["en", "ja", "ko"])
def test_i7_other_placeholders_repeated_without_earlier_section(m, ph):
    """前一段有實際條目時，同一段重複的 None／なし／없음 照一般條目去重，只留一條 (沒問題)。"""
    su = m.su
    out = su.drop_duplicate_bullets(_md(["王經理負責報價"], [ph, ph]))
    assert _sec(su, out, "決議") == [ph]


@pytest.mark.parametrize("pair", [("None", "N/A"), ("None", "None."), ("なし", "特になし"), ("無", "（無）"), ("없음", "없음.")],
                         ids=["en_na", "en_period", "ja_toku", "zh_paren", "ko_period"])
def test_i7_mixed_placeholder_spellings_same_section(m, pair):
    """R6 (12-21 PC 修)：同一段兩種佔位寫法也只留第一條 (原本 key 不同兩條都留)。"""
    su = m.su
    out = su.drop_duplicate_bullets(_md(["王經理負責報價"], list(pair)))
    assert _sec(su, out, "決議") == [pair[0]]


@pytest.mark.parametrize("ph,removed", [("None", True), ("N/A", True), ("無", True), ("なし", True), ("없음", True)],
                         ids=["en", "en_na", "zh", "ja", "ko"])
def test_i7_placeholder_between_real_items_pipeline_order(m, ph, removed):
    """紀要後處理順序 drop_placeholder_items → drop_duplicate_bullets：真條目中間的佔位，英文／中文先被 drop_placeholder_items
    拿掉；日文なし、韓文없음 12-21 R6 起也拿掉 (原本留在真條目中間)。"""
    su = m.su
    md = _md(["王經理負責報價"], ["李課長負責交期", ph, "張主任負責驗收"])
    out = su.drop_duplicate_bullets(su.drop_placeholder_items(md))
    assert (ph not in _sec(su, out, "決議")) is removed


@pytest.mark.parametrize("head", [("Summary", "Decisions"), ("要約", "決定事項"), ("요약", "결정")], ids=["en", "ja", "ko"])
def test_i7_non_chinese_headings_untouched(m, head):
    """段落標題不是「摘要／決議」時 drop_duplicate_bullets 不動 (內部格式固定中文標題；這裡記下行為)。"""
    su = m.su
    md = _md(["None"], ["None", "None"], head=head)
    assert su.drop_duplicate_bullets(md) == md


# =====================================================================================================================
# 請看 8：20e6ad8 月份名稱 (tools/e2e/minutes_num_audit，只 import 純函式)
# =====================================================================================================================

@pytest.fixture(scope="module")
def mna():
    with pytest.MonkeyPatch.context() as mp:
        mp.syspath_prepend(str(CD))
        mp.syspath_prepend(str(E2E))
        mp.delitem(sys.modules, "minutes_num_audit", raising=False)
        yield importlib.import_module("minutes_num_audit")


AR_SEP_FI = "في سبتمبر"                  # في سبتمبر (九月，分開寫)
AR_SEP_WA = "وسبتمبر القادم"   # وسبتمبر القادم (و 黏在前面)
AR_SEP_BI = "بسبتمبر"                          # بسبتمبر (ب 黏在前面)
AR_MARS_VERB = "مارس الرياضة كل يوم"   # مارس الرياضة كل يوم (動詞「練習」)
AR_THREE = "- 3 أشخاص"                                    # - 3 أشخاص


@pytest.mark.parametrize("lang,text", [("ja", "九月二日に研修"), ("ja", "9月2日に研修"), ("ko", "구월 이일 교육"), ("ko", "9월 2일 교육"),
                                       ("en", "training on September 2nd"), ("en", "May I ask a question")],
                         ids=["ja_kanji", "ja_digit", "ko_hangul", "ko_digit", "en_sep", "en_may"])
def test_i8_ja_ko_en_have_no_month_table(mna, lang, text):
    """日、韓、英沒有月份對照表 (英文刻意不收)：month_numbers 回空集合；日韓的月份本來就由數字正規化處理。"""
    assert mna.month_numbers(text, lang) == set()


@pytest.mark.parametrize("lang,tr,summ", [("ja", "九月二日に研修", "- 研修は9月2日"), ("ko", "구월 이일 교육", "- 9월 2일 교육")],
                         ids=["ja", "ko"])
def test_i8_ja_ko_month_numbers_not_flagged(mna, lang, tr, summ):
    assert mna.missing_numbers(summ, tr, lang)[1] == []


def test_i8_english_month_name_vs_digit_listed_by_design(mna):
    """提醒：英文會議逐字稿「September 2nd」、紀要寫「9/2」→ 9 列成多編 (英文刻意不收，CLAUDE.md 有寫)；紀要寫月份名稱就不會。"""
    assert mna.missing_numbers("- Training on 9/2", "training on September 2nd", "en")[1] == ["9"]
    assert mna.missing_numbers("- Training on September 2", "training on September 2nd", "en")[1] == []


def test_i8_arabic_separate_word_counts(mna):
    assert mna.month_numbers(AR_SEP_FI, "ar") == {"9"}
    assert mna.missing_numbers("- 9", AR_SEP_FI, "ar")[1] == []


@pytest.mark.parametrize("text", [AR_SEP_WA, AR_SEP_BI], ids=["wa", "bi"])
def test_i8_arabic_attached_prefix_not_recognised(mna, text):
    """提醒：阿拉伯文連接詞／介系詞黏在月份前 (و／ب＋سبتمبر) 時整字比對認不到 → 9 照舊列成多編 (往保守方向錯)。"""
    assert mna.month_numbers(text, "ar") == set()
    assert mna.missing_numbers("- 9", text, "ar")[1] == ["9"]


# P228 低3：12-21 localnote@pc 已修，strict xfail 拿掉
@pytest.mark.parametrize("lang,tr,summ,num", [
    ("ar", AR_MARS_VERB, AR_THREE, "3"),
    ("ms", "Encik Jun akan hantar laporan", "- 6 unit", "6"),
    ("ms", "semak alamat MAC peranti", "- 3 unit", "3"),
    ("fr", "le robot Mars est arrivé", "- 3 personnes", "3"),
    ("es", "pan con salsa mayo", "- 5 cajas", "5"),
], ids=["ar_verb", "ms_name_jun", "ms_mac", "fr_mars", "es_mayo"])
def test_i8_month_word_used_as_common_word_masks_real_extra(mna, lang, tr, summ, num):
    assert num in mna.missing_numbers(summ, tr, lang)[1]


def test_i8_whole_word_not_substring(mna):
    """整字比對：「Mac」在「Macbook」、「mei」在「meikap」、「jun」在「junior」裡不算。"""
    assert mna.month_numbers("Macbook baharu dan meikap junior", "ms") == set()


# =====================================================================================================================
# 請看 9：370cc57 e2e metrics 存 stt_engine／asr_language；engine_audit 拆法
# =====================================================================================================================

@pytest.fixture(scope="module")
def ea():
    with pytest.MonkeyPatch.context() as mp:
        mp.syspath_prepend(str(CD))
        mp.syspath_prepend(str(E2E))
        mp.delitem(sys.modules, "engine_audit", raising=False)
        yield importlib.import_module("engine_audit")


def test_i9_e2e_metrics_keys_include_engine_and_language():
    """e2e.run_case 存進 metrics 的欄位 (取原始碼裡那個 tuple) 有 stt_engine、asr_language。"""
    tree = ast.parse(E2E_SRC)
    fn = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "run_case")
    keys = set()
    for node in ast.walk(fn):
        if isinstance(node, ast.DictComp) and isinstance(node.generators[0].iter, ast.Tuple):
            keys |= {e.value for e in node.generators[0].iter.elts if isinstance(e, ast.Constant)}
    assert {"stt_engine", "asr_language", "live_asr"} <= keys


@functools.lru_cache(maxsize=None)
def _stt_combo_cls():
    tree = ast.parse(MM_SRC)
    node = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "SttCombo")
    ns = {"collections": __import__("collections"), "Dict": dict}
    exec(compile(ast.get_source_segment(MM_SRC, node), "<SttCombo>", "exec"), ns)
    return ns["SttCombo"]


@pytest.mark.parametrize("lang", ["ja", "ko", "en"])
def test_i9_split_matches_stt_combo_strings(ea, lang):
    """SttCombo.describe 的字串 (取 meeting_minutes 原始碼) 給 engine_audit.split_engines 拆：多引擎各自段數、
    單一引擎整串一個 (段數 None)；引擎名稱裡有「、」「，」「；」也不會被切開。"""
    sv = f"SenseVoiceSmall int8（sherpa-onnx，CPU 2 執行緒，語言 {lang}，ITN；即時切片）"
    hw = "Hailo-10H Whisper-Medium（NPU；SenseVoice 不支援的語言）"
    skip = "略過（SenseVoice 這片失敗，NPU 不能用；錄音中不改用 CPU 辨識）"
    c = _stt_combo_cls()()
    for name, n in ((sv, 12), (hw, 3), (skip, 1)):
        for _ in range(n):
            c.add({"engine": name})
    eng = c.describe()["stt_engine"]
    assert ea.split_engines(eng) == [(sv, 12), (hw, 3), (skip, 1)]
    counts = ea.counts_for(ea.split_engines(eng))
    assert (counts["sensevoice"], counts["npu"], counts["skip"], counts["cpu"]) == (12, 3, 1, 0)
    assert ea.judge("sensevoice", counts)[0] == "提醒"
    one = _stt_combo_cls()()
    one.add({"engine": "舊、名稱、SenseVoice"})
    assert ea.split_engines(one.describe()["stt_engine"]) == [("舊、名稱、SenseVoice", None)]


@pytest.mark.parametrize("lang", ["ja", "ko", "en"])
def test_i9_audit_old_results_skipped_new_results_judged(ea, tmp_path, lang):
    """只掃 tmp_path 裡自己寫的假 e2e_*.json：舊結果 (metrics 沒有 stt_engine) 照舊 no_stt_engine 跳過；
    370cc57 以後的結果 (有 stt_engine／asr_language) 稽核得到，語系取 metrics.asr_language。"""
    run = tmp_path / "runs"
    run.mkdir()
    old = {"fixture": f"meeting_{lang}_short", "metrics": {"live_asr": "sensevoice", "stt_chars": 100}}
    new = {"fixture": f"meeting_{lang}_short",
           "metrics": {"live_asr": "sensevoice", "asr_language": lang,
                       "stt_engine": "SenseVoiceSmall int8（CPU 2 執行緒） 9 段、faster-whisper small（CPU） 2 段"}}
    (run / "e2e_old.json").write_text(json.dumps(old, ensure_ascii=False), encoding="utf-8", newline="\n")
    (run / "e2e_new.json").write_text(json.dumps(new, ensure_ascii=False), encoding="utf-8", newline="\n")
    res = ea.audit([str(run)])
    assert res["skipped"] == {"no_stt_engine": 1}
    (row,) = res["files"]
    assert row["lang"] == lang and row["lang_source"] == "metrics" and row["asr_language"] == lang
    assert row["verdict"] == "錯" and row["counts"]["cpu"] == 2
