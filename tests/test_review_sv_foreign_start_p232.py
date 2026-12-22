# -*- coding: utf-8 -*-
"""P232 (localnote@mac，2026-12-21)：交叉審 proposal/sv-foreign-start (v3b＋底噪片插回) 的重現測試，只報不修。

審查對象：15ad240 (＝25ae59b＋PC 11 個 patch；0008＝v3b 28b2d9d、0009～0011＝底噪片插回 e0439ce／6ceb06a／15ad240)。
報告：mac_reports/P232-localnote-sv-foreign-start-review.md。這個檔只在有 sv_lang_guard.insert_foreign_gaps 的分支上跑 (沒有就整檔 skip)。

做法：
- 沿用 P228 的 meeting_minutes harness (test_review_sv_early_p228：假 sv_worker／stt_worker、假時鐘、PI5_* 清掉)，只 import、不改它。
- 另外寫 _run_real：切片迴圈「SenseVoice 結果寫進 live_rec → tail_closed 檢查 → 出字／沒出字 (live_gap_recs)」這一段
  直接用 ast 從 meeting_minutes.py 取出來 exec (P228 harness 的這段是照抄重寫的；兩個 live_gap_recs.append 只有這裡測得到)。
  錄完的「插回＋補換」也從原始碼取 (T._end_retro_code)。
- 日文、韓文、英文輸入：請看 1～7 每一項都有 (報告附「請看 × 日／韓／英」對照表)；西文、馬來文當外語會議。
- 並行 (請看 2)：用 threading.Event 控制「切片 worker 的 to_thread 還在補比對、event loop 已經在插回」的順序，每個 wait 有 timeout=5；
  不 sleep、不靠時間。時間一律是注入的假時鐘。
- 隨機：random.Random(固定種子)。SEED_POS＝2321 (300 場，比對 _run_real 與 P228 harness、檢查插回位置)；
  SEED_CLEAN＝2322 (2,000 個字串，請看 6)。
- 會失敗的 (和提案自己的 docstring／註解不一致，或審查判定為問題的) 寫 strict xfail；不改 code_dispatcher/、hailo_whisper/、tools/e2e/。
- 字元：檔案是 UTF-8。資料字串裡的日文、韓文、全形標點 (「。」「、」) 直接寫；全形空白 (U+3000)、零寬空白 (U+200B) 一律用 \\u 跳脫寫，
  原文不出現。註解與 xfail 理由字串有全形標點。
- 測試執行時不呼叫 git，不讀真的 live_asr.json、紀要、逐字稿；人名用「Wang gerente」這類假名。
未在 Windows／Pi 驗證；未用真實資料驗證 (只用自己造的切片文字、合成音訊)。
"""
import ast
import functools
import random
import sys
import threading
import time
import types

import numpy as np
import pytest

import test_review_sv_early_p228 as T
from test_review_sv_early_p228 import m  # noqa: F401  (module fixture)

pytestmark = pytest.mark.skipif("def insert_foreign_gaps(" not in T.GUARD_SRC,
                                reason="這檔只審有底噪片插回 (insert_foreign_gaps) 的分支")

SEED_POS = 2321
SEED_CLEAN = 2322
L3 = ["ja", "ko", "en"]
UNK, NEU = T.UNK, T.NEU
HALLUC = "Thank you for watching."                        # Whisper 對底噪常見的片尾幻覺
TR_EN = "Let us start this week's regular meeting now."   # Whisper 把小聲的日／韓文翻成英文
ES = ["Primero revisamos el presupuesto del proyecto.", "Luego hablamos de la fecha de entrega.",
      "El equipo de ventas presenta sus cifras.", "Hay que contratar dos personas nuevas.",
      "La reunion termina a las cinco en punto.", "Wang gerente pide el informe final.",
      "Necesitamos mas pruebas antes del lanzamiento.", "Gracias a todos por venir hoy."]
MS = "Kita ada beberapa topik untuk dibincangkan. Topik pertama ialah latihan."
NOISE_SV = {"ja": ("<|ja|>", "あ。"), "ko": ("<|ko|>", "본."), "en": ("<|en|>", "Oh.")}
JUNK_SV = {"ja": ("<|ja|>", T.JA_JUNK), "ko": ("<|ko|>", T.KO_JUNK), "en": ("<|en|>", T.EN_JUNK)}
EXTRA = {"en_noise_tr": ("<|en|>", "Oh.", TR_EN, UNK), "ms_noise": ("<|ko|>", "본.", MS, UNK)}
for _L in L3:
    EXTRA[f"{_L}_noise_halluc"] = NOISE_SV[_L] + (HALLUC, UNK)
    EXTRA[f"{_L}_noise_tr"] = NOISE_SV[_L] + (TR_EN, UNK)
    EXTRA[f"{_L}_dots_es"] = (NOISE_SV[_L][0], "...", T.ES_WH, NEU)    # SenseVoice 不算底噪 (NEUTRAL)，清理後是空的
    for _i, _s in enumerate(ES):
        EXTRA[f"N{_i}_{_L}"] = NOISE_SV[_L] + (_s, UNK)                   # 底噪片 (sv_is_noise)，Whisper 寫第 i 句西文
        EXTRA[f"J{_i}_{_L}"] = JUNK_SV[_L] + (_s, NEU)                    # 西文被標 ja／ko／en (亂碼)
        EXTRA[f"D{_i}_{_L}"] = (NOISE_SV[_L][0], "...", _s, NEU)          # 清理後空的片
for _i, _s in enumerate(ES):
    EXTRA[f"T{_i}"] = ("<|en|>", T.EN_JUNK, _s, NEU)                      # 標 en 的西文 (觸發比對)
JUNK = {"ja": "ja_es", "ko": "ko_es", "en": "ko_es"}


def _kinds(monkeypatch):
    for k, v in EXTRA.items():
        monkeypatch.setitem(T.KINDS, k, v)


def _run(m, monkeypatch, kinds, **kw):
    _kinds(monkeypatch)
    return T._run_meeting(m, monkeypatch, kinds, **kw)


# ---- 從 meeting_minutes.py 取出切片迴圈「寫 live_rec → tail_closed → 出字／沒出字」那一段 ----

@functools.lru_cache(maxsize=None)
def _slice_block():
    for parent in ast.walk(T._pipeline_fn()):
        for field in ("body", "orelse", "finalbody"):
            body = getattr(parent, field, None)
            if not isinstance(body, list):
                continue
            for i, st in enumerate(body):
                if isinstance(st, ast.If) and "tokens" in ast.unparse(st.test) and "sv_res" in ast.unparse(st.test):
                    j = next(j for j in range(i, len(body)) if isinstance(body[j], ast.If)
                             and ast.unparse(body[j].test) == "seg_text and seg_text.strip()")
                    stmts = body[i:j + 1]
                    loop = ast.For(target=ast.Name("_once", ast.Store()), iter=ast.Tuple([ast.Constant(0)], ast.Load()),
                                   body=stmts, orelse=[])
                    mod = ast.fix_missing_locations(ast.Module(body=[loop], type_ignores=[]))
                    return stmts, compile(mod, "<meeting_minutes slice block>", "exec")
    raise AssertionError("找不到切片迴圈的 SenseVoice 結果處理")


class _Status:
    def __init__(self):
        self.metrics, self.transcript, self.transcript_live = {}, "", ""


def _real_ns(m, guard):
    g, su = m.g, m.su
    return {"lang_guard": guard, "foreign_retro_done": [False], "live_segments": [], "live_seg_recs": [],
            "live_gap_recs": [], "curr_preview": "", "asr_lang": "auto", "retro_foreign_segments": g.retro_foreign_segments,
            "insert_foreign_gaps": g.insert_foreign_gaps, "clean_live_segment": su.clean_live_segment,
            "live_join_sep": su.live_join_sep, "print": lambda *a, **k: None, "tail_closed": [False],
            "chunk_queue": types.SimpleNamespace(task_done=lambda: None), "live_engine": "sensevoice",
            "stt_combo": types.SimpleNamespace(add=lambda i: None, describe=lambda: {}), "enq_t": 0.0, "t0": 0.0,
            "time": time, "first_stt_output_time": 1.0, "first_chunk_ready_time": 0.0,
            "self": types.SimpleNamespace(status=_Status(), _live_tr=None, _prep_for_translate=lambda t: t,
                                          notify_status_update=lambda: None)}


class _Run(types.SimpleNamespace):
    pass


def _run_real(m, monkeypatch, kinds, step=8.0, tail_closed_from=None, fakes=None, stop_before=None):
    """一場 SenseVoice＋語系自動的錄音：STT 呼叫照 harness (假 worker)，之後的切片處理用 meeting_minutes 的原始碼。
    stop_before：只跑到這片之前 (不做錄完的插回)，回傳 (ns, 狀態) 給並行測試接著做。"""
    g, vp = m.g, m.vp
    _kinds(monkeypatch)
    fakes = fakes or T._Fakes(kinds)
    T._install(monkeypatch, fakes)
    now = [0.0]
    guard = T._guard_cls(g, "new")(clock=lambda: now[0])
    ns = _real_ns(m, guard)
    _, code = _slice_block()
    slices, per_slice = [], []
    n = len(kinds) if stop_before is None else stop_before
    for i in range(n):
        now[0] = i * step
        if tail_closed_from is not None and i >= tail_closed_from:
            ns["tail_closed"][0] = True
        audio = np.zeros(16000, dtype=np.float32)
        audio[0] = i
        live_rec = {"s": int(i * step * 16000), "n": 16000, "src": "other"}
        slices.append(live_rec)
        sv_res, stt_info = {}, {}
        n0 = len(fakes.whisper_calls)
        seg_text = vp.speech_to_text_live(audio, "sensevoice", info_out=stt_info, sv_out=sv_res, lang_guard=guard)
        per_slice.append(len(fakes.whisper_calls) - n0)
        ns.update(seg_text=seg_text, sv_res=sv_res, stt_info=stt_info, live_rec=live_rec)
        exec(code, ns)
    run = _Run(ns=ns, guard=guard, slices=slices, per_slice=per_slice, fakes=fakes, now=now,
               live_segs=list(ns["live_segments"]), live_recs=list(ns["live_seg_recs"]),
               gaps=[(p, r) for p, r in ns["live_gap_recs"]], pre_use={id(r): r.get("use") for _p, r in ns["live_gap_recs"]})
    if stop_before is None:
        _finish(m, run)
    return run


def _finish(m, run):
    ns = run.ns
    run.fm_end = run.guard.foreign_mode()
    exec(T._end_retro_code(), ns)
    run.segs, run.recs, run.final = list(ns["live_segments"]), list(ns["live_seg_recs"]), ns["curr_preview"]
    idx = {id(s): i for i, s in enumerate(run.slices)}
    run.rec_idx = [idx[id(r)] for r in run.recs]
    run.live_idx = [idx[id(r)] for r in run.live_recs]
    run.inserted = [idx[id(r)] for r in run.recs if all(r is not x for x in run.live_recs)]
    run.refine = m.g.refine_whisper_choices([
        {"sv_lang": s.get("lang", ""), "sv_text": s.get("text", ""), "wtext": s.get("wtext")} if s.get("src") == "sv" else {}
        for s in run.slices])
    return run


def _expected_inserts(m, run):
    """不看實作、照提案 docstring 算該插哪些片：錄完外語模式、src＝sv、有 Whisper 文字、判外語、清理後有字、原本沒用 Whisper。"""
    g, su = m.g, m.su
    if not run.fm_end:
        return []
    idx = {id(s): i for i, s in enumerate(run.slices)}
    gap_ids = {id(r) for _p, r in run.gaps}
    sim = [r for r in run.recs if id(r) not in gap_ids]   # 插回前的段落紀錄

    def foreignish(r):   # 12-21 PC 修 (P232 低1)：前後段要有一段是外語段 (用了 Whisper 的字或 Whisper 判外語)
        return r.get("use") == "whisper" or (bool(r.get("wtext"))
                                              and g.whisper_verdict(r.get("lang", ""), r.get("text", ""), r["wtext"]) == "foreign")
    out, n = [], 0
    for p, r in run.gaps:
        w = r.get("wtext")
        if not w or r.get("src") != "sv" or run.pre_use[id(r)] == "whisper":
            continue
        if g.whisper_verdict(r.get("lang", ""), r.get("text", ""), w) != "foreign":
            continue
        t = su.clean_live_segment(w.strip())
        if not t or t in ("-", ",", "，", "。", "、"):
            continue
        k = min(p + n, len(sim))
        near = [sim[j] for j in (k - 1, k) if 0 <= j < len(sim)]
        if near and not any(foreignish(x) for x in near):
            continue
        sim.insert(k, r)
        n += 1
        out.append(idx[id(r)])
    return out


# =====================================================================================================================
# 請看 1：插回只看錄完時的 foreign_mode()
# =====================================================================================================================

@pytest.mark.parametrize("lang", L3)
def test_p1_front_foreign_back_supported_gap_not_inserted(m, monkeypatch, lang):
    """提醒：前半西文 (第 0 片底噪、Whisper 寫西文)、後半真的日／韓／英文 10 片 → 錄完已不是外語模式，第 0 句插不回 (retro 也一樣)。
    高精度稿 refine_whisper_choices 照樣選第 0 片 → 即時稿 (紀要用) 少一句、高精度稿有。"""
    run = _run_real(m, monkeypatch, [f"{lang}_noise_es"] + ["en_es"] * 5 + [lang] * 10)
    assert not run.fm_end and run.inserted == [] and 0 not in run.rec_idx
    assert 0 in run.refine and run.slices[0].get("wtext") == T.ES_WH


# P232 低1：12-21 PC 修 (插回前看前後段)，strict xfail 拿掉
@pytest.mark.parametrize("lang", L3)
def test_p1_low1_gap_in_supported_stretch_inserted(m, monkeypatch, lang):
    trig = "en_noise_tr" if lang != "en" else "en_noise_halluc"
    kinds = [lang] * 6 + [trig] + [lang] * 3 + ["en_es"] * 8
    run = _run_real(m, monkeypatch, kinds)
    assert run.fm_end
    assert 6 not in run.inserted, f"第 6 片 ({run.slices[6].get('wtext')}) 插進了 {lang} 那一段"


@pytest.mark.parametrize("lang", L3)
def test_p1_gap_in_supported_stretch_detail(m, monkeypatch, lang):
    """低1 的細節：12-21 PC 修 (插回前看前後段) 後，日／韓／英文第 6 段後那片底噪 (Whisper 翻譯／幻覺) 前後都是 SenseVoice 正常出字的段 → 不插。
    高精度稿日／韓文照樣選這片 (25ae59b 起就這樣，refine 另有自己的視窗規則)，英文不選。"""
    trig = "en_noise_tr" if lang != "en" else "en_noise_halluc"
    run = _run_real(m, monkeypatch, [lang] * 6 + [trig] + [lang] * 3 + ["en_es"] * 8)
    assert run.inserted == [] and TR_EN not in run.segs and HALLUC not in run.segs
    assert run.rec_idx == sorted(run.rec_idx)
    assert (6 in run.refine) == (lang != "en")


# =====================================================================================================================
# 請看 2：位置與對齊、tail_closed、取消路徑、執行緒
# =====================================================================================================================

@pytest.mark.parametrize("lang", L3)
def test_p2_positions_consecutive_and_first(m, monkeypatch, lang):
    """第 0 片、第 2～3 片連續兩片底噪 (同一個位置)、中間夾錄音中補換 (外語模式第 5 片成立)：錄完 8 句照時間順序。"""
    kinds = [f"N0_{lang}", f"J1_{lang}", f"N2_{lang}", f"N3_{lang}", f"J4_{lang}", "T5", "T6", "T7"]
    run = _run_real(m, monkeypatch, kinds)
    assert run.segs == ES and run.rec_idx == list(range(8))
    assert len(run.segs) == len(run.recs)
    pos = [p for p, _r in run.gaps]
    # 日／韓：前 6 片都先記下 (外語模式第 5 片才成立) → 3 片底噪都是 gap (第 2、3 片同一個位置 1)；
    # 英：標 en 的片一般 defer 2 片後第 3 片就成立外語模式 → 第 2、3 片當場用 Whisper 的字出段，只有第 0 片是 gap
    assert pos == ([0, 1, 1] if lang != "en" else [0])
    assert all(run.slices[i].get("use") == "whisper" for i in run.inserted)


@pytest.mark.parametrize("lang", L3)
def test_p2_both_gap_paths_recorded(m, monkeypatch, lang):
    """兩個 live_gap_recs.append 都要有：底噪 (SenseVoice 回空字串，elif 那條) 和 SenseVoice 有字但清理後空的 (「...」，前一條)。"""
    if lang == "en":   # 標 en 的片只先記 2 片，第 3 片就成立外語模式 → 兩種 gap 放在前 2 片
        kinds = ["D0_en", "N1_en"] + [f"T{i}" for i in range(2, 8)]
        want = [0, 1]
    else:
        kinds = [f"D0_{lang}", f"J1_{lang}", f"N2_{lang}", f"J3_{lang}", f"J4_{lang}", "T5", "T6", "T7"]
        want = [0, 2]
    run = _run_real(m, monkeypatch, kinds)
    assert [run.slices.index(r) for _p, r in run.gaps] == want
    assert run.segs == ES and run.inserted == want


@pytest.mark.parametrize("lang", L3)
def test_p2_preview_rebuilt_when_only_gaps_inserted(m, monkeypatch, lang):
    """錄完只有插回、沒有補換 (n_retro＝0)：前 2 片都是底噪 (先記下)、第 3 片觸發就成立外語模式、之後當場用 Whisper 的字
    (use＝whisper，錄完補換跳過) → 預覽 (curr_preview＝紀要用的即時稿) 也要重建，前兩句在最前面。"""
    run = _run_real(m, monkeypatch, [f"N0_{lang}", f"N1_{lang}", "T2", "T3"])
    assert run.inserted == [0, 1] and run.segs == ES[:4]
    assert run.final.startswith(ES[0]) and ES[1] in run.final


@pytest.mark.parametrize("lang", L3)
def test_p2_tail_closed_slices_leave_no_segment_or_gap(m, monkeypatch, lang):
    """尾端放棄 (tail_closed) 後才轉完的片：不出段、也不記 gap (檢查在兩個 append 之前)。"""
    kinds = [f"J{i}_{lang}" for i in range(5)] + ["T5", f"N6_{lang}", "T7"]
    run = _run_real(m, monkeypatch, kinds, tail_closed_from=6)
    assert all(run.slices.index(r) < 6 for _p, r in run.gaps)
    assert 6 not in run.rec_idx and 7 not in run.rec_idx and len(run.segs) == len(run.recs)


def test_p2_static_thread_map_and_cancel_path():
    """執行緒 (15ad240)：live_gap_recs.append 在 _chunk_stt_worker (async，event loop)；insert_foreign_gaps 在 _pipeline_worker 本體
    (event loop)；補比對寫 rec["wtext"] 在 speech_to_text_live 裡 (asyncio.to_thread 的 worker 執行緒)。
    插回在「PHASE 2 取消就 return」之後、不在 finally／except 裡 → 取消、早退路徑不插。
    tail_closed 檢查到兩個 append 之間沒有 await → 同一個 event loop 上 worker 不會和插回交錯 append。"""
    fn = T._pipeline_fn()
    worker = next(n for n in ast.walk(fn) if isinstance(n, ast.AsyncFunctionDef) and n.name == "_chunk_stt_worker")
    appends = [n for n in ast.walk(worker) if isinstance(n, ast.Call) and ast.unparse(n.func) == "live_gap_recs.append"]
    assert len(appends) == 2
    assert any("asyncio.to_thread" in ast.unparse(n) and "speech_to_text_live" in ast.unparse(n)
               for n in ast.walk(worker) if isinstance(n, ast.Await))
    calls = [n for n in ast.walk(fn) if isinstance(n, ast.Call) and ast.unparse(n.func) == "insert_foreign_gaps"]
    assert len(calls) == 1 and all(calls[0] not in set(ast.walk(worker)) for _ in [0])
    for n in ast.walk(fn):
        if isinstance(n, ast.Try):
            for part in n.finalbody + [h for h in n.handlers]:
                assert calls[0] not in set(ast.walk(part)) if isinstance(part, ast.AST) else True
    cancel_returns = [n.lineno for n in ast.walk(fn) if isinstance(n, ast.If)
                      and ast.unparse(n.test) == "self._cancellation_token.is_set()"
                      and any(isinstance(b, ast.Return) for b in n.body)]
    assert any(ln < calls[0].lineno for ln in cancel_returns)
    stmts, _ = _slice_block()
    assert not any(isinstance(n, ast.Await) for st in stmts for n in ast.walk(st))


class _PauseFakes(T._Fakes):
    """第 pause_at 片的 Whisper 呼叫 (補比對時) 停在 Event，主執行緒先做錄完的插回。"""

    def __init__(self, kinds, pause_at):
        super().__init__(kinds)
        self.pause_at, self.started, self.release = pause_at, threading.Event(), threading.Event()

    def whisper(self, audio, language=None, **kw):
        if int(audio[0]) == self.pause_at:
            self.started.set()
            assert self.release.wait(5), "release 沒等到"
        return super().whisper(audio, language, **kw)


@pytest.mark.parametrize("lang", L3)
@pytest.mark.parametrize("order", ["thread_first", "insert_during_backfill"])
def test_p2_insert_vs_worker_thread_backfill(m, monkeypatch, lang, order):
    """提醒 (並行)：尾端等太久放棄 (tail_closed) 時最後一片的 to_thread 還在跑，裡面補比對會寫 rec["wtext"]、投票。
    event loop 這時做插回：補比對先做完 → 插 1 段；插回時補比對還卡在 Whisper → 0 段 (之後才拿到字，也不再插)。
    兩種順序都不例外、segments／recs 長度一致、位置正確；差別只在那片插不插 (看時機)。"""
    first = f"{lang}_noise_es"
    kinds = [first, "en_es" if lang == "en" else JUNK[lang], "en_es"]
    fakes = _PauseFakes(kinds, pause_at=0)
    if order == "thread_first":
        fakes.release.set()
    run = _run_real(m, monkeypatch, kinds, fakes=fakes, stop_before=2)
    g, vp = m.g, m.vp
    run.now[0] = 16.0
    audio = np.zeros(16000, dtype=np.float32)
    audio[0] = 2
    box, errs = {}, []

    def work():
        try:
            box["seg"] = vp.speech_to_text_live(audio, "sensevoice", sv_out=box.setdefault("sv", {}), lang_guard=run.guard)
        except Exception as e:   # pragma: no cover
            errs.append(e)

    th = threading.Thread(target=work, daemon=True)
    th.start()
    assert fakes.started.wait(5)
    if order == "thread_first":
        th.join(5)
        assert not th.is_alive()
    run.ns["tail_closed"][0] = True
    run.slices.append({"s": int(16.0 * 16000), "n": 16000, "src": "other"})
    _finish(m, run)
    fakes.release.set()
    th.join(5)
    assert not th.is_alive() and errs == []
    assert len(run.segs) == len(run.recs) and run.rec_idx == sorted(run.rec_idx)
    if order == "thread_first":
        assert run.inserted == [0] and run.segs[0] == T.ES_WH
    else:
        assert run.inserted == [] and run.slices[0].get("wtext") == T.ES_WH    # 字之後才寫進來，已經插不回
    # 之後這片的 coroutine 收尾：tail_closed → 不出段、不記 gap
    run.ns.update(seg_text=box.get("seg"), sv_res=box.get("sv", {}), stt_info={}, live_rec=run.slices[2])
    n_gap = len(run.ns["live_gap_recs"])
    exec(_slice_block()[1], run.ns)
    assert len(run.ns["live_gap_recs"]) == n_gap and len(run.ns["live_segments"]) == len(run.segs)


def _rand_kinds(rng, lang):
    pool = ([f"N{i}_{lang}" for i in range(8)] + [f"J{i}_{lang}" for i in range(8)] + [f"T{i}" for i in range(8)]
            + [f"D{i}_{lang}" for i in range(3)] + [lang] * 6 + ["en_blank", "en_short", f"{lang}_noise_halluc", "zh",
                                                                  "en_noise_tr", "en_fail"])
    return [rng.choice(pool) for _ in range(rng.randint(4, 18))]


def test_p2_random_positions_match_docstring_and_p228_harness(m, monkeypatch):
    """SEED_POS 300 場 (日／韓／英各 100)：(a) 插回的片＝照 docstring 獨立算的；(b) 段落照切片時間順序、segments／recs 一樣長、
    插回的段文字＝清理後的 Whisper 文字；(c) _run_real (原始碼) 和 P228 harness (照抄的切片處理) 每場結果一樣 (harness 沒有弱化)。"""
    rng = random.Random(SEED_POS)
    n_ins = n_meet_ins = 0
    for k in range(300):
        lang = L3[k % 3]
        kinds = _rand_kinds(rng, lang)
        real = _run_real(m, monkeypatch, kinds)
        assert real.inserted == _expected_inserts(m, real), (kinds, real.inserted)
        assert len(real.segs) == len(real.recs) and real.rec_idx == sorted(set(real.rec_idx))
        for i, s in zip(real.rec_idx, real.segs):
            if i in real.inserted:
                assert s == m.su.clean_live_segment(real.slices[i]["wtext"].strip())
        harness = T._run_meeting(m, monkeypatch, kinds)
        hidx = {id(s): i for i, s in enumerate(harness.slices)}
        assert harness.segs == real.segs and [hidx[id(r)] for r in harness.recs] == real.rec_idx, kinds
        assert harness.final == real.final and harness.per_slice == real.per_slice
        n_ins += len(real.inserted)
        n_meet_ins += bool(real.inserted)
    assert n_meet_ins >= 30 and n_ins >= 40   # 隨機組合裡真的有插回 (報告寫實際數字)


# =====================================================================================================================
# 請看 3：和 v3b 的交互
# =====================================================================================================================

@pytest.mark.parametrize("lang", L3)
def test_p3_noise_slice_counts_as_evidence_and_is_inserted(m, monkeypatch, lang):
    """真的西文會議：第 1 片底噪 (Whisper 寫西文)＋第 2 片亂碼 → 兩片都判外語＝佐證 2 片，多記的 4 片照補 (觸發片 7 次)；
    底噪片錄完插回第 0 段。底噪片的 Whisper 文字是真話 (PC .228 量 37／37)，算佐證合理。"""
    first = f"{lang}_noise_es"
    run = _run_real(m, monkeypatch, [first, JUNK[lang]] + [JUNK[lang]] * 4 + ["en_es"] * 3)
    assert run.guard.extra_backfill_allowed() and run.per_slice[6] == 7
    assert run.inserted == [0] and run.segs == [T.ES_WH] * 9


@pytest.mark.parametrize("lang", L3)
def test_p3_two_halluc_noise_openers_defeat_threshold(m, monkeypatch, lang):
    """提醒：開頭兩片都是底噪、Whisper 都寫「Thank you for watching.」(判外語) → 佐證 2 片成立，日／韓文會議遇到判外語的觸發片
    (口音英文) 照樣補 4 片多記的 (同步 7 次；25ae59b 3 次)。v3b 的註解自己也寫「要兩次錯才誤開」。"""
    if lang == "en":
        kinds = [f"{lang}_noise_halluc"] * 2 + ["ko_en"] * 4 + ["en_acc"] + ["en"] * 2
    else:
        kinds = [f"{lang}_noise_halluc"] * 2 + [lang] * 4 + ["en_acc"] + [lang] * 2
    run = _run_real(m, monkeypatch, kinds)
    assert run.guard.extra_backfill_allowed() and run.per_slice[6] == 7


# P232 低1 (b)：12-21 PC 修 (插回前看前後段)，strict xfail 拿掉
@pytest.mark.parametrize("lang", L3)
def test_p3_low1_two_halluc_openers_inserted(m, monkeypatch, lang):
    if lang == "en":
        kinds = [f"{lang}_noise_halluc"] * 2 + ["ko_en"] * 4 + ["en_acc"] + ["en"] * 2
    else:
        kinds = [f"{lang}_noise_halluc"] * 2 + [lang] * 4 + ["en_acc"] + [lang] * 2
    run = _run_real(m, monkeypatch, kinds)
    if lang == "en":
        # 12-21 PC：英文會議被標 ko 時，前後段是「SenseVoice 亂碼、Whisper 寫英文」(判外語) 的段，鄰段規則分不出來 → 照插 (已知限制)。
        # 產品裡這句片尾幻覺先被 hailo_whisper.engine.strip_outro 清成空字串 (沒有 wtext，不插也不算佐證)；其他沒在片尾字樣表的幻覺才會進來。
        assert HALLUC in run.segs
    else:
        assert HALLUC not in run.segs                       # 日／韓：前後段是 SenseVoice 正常出字的日／韓文 → 不插


def test_p3_halluc_phrase_stripped_by_engine():
    """上一條的補充：產品的 Whisper 後處理把「Thank you for watching.」整句拿掉，底噪片拿不到這句 wtext。"""
    import sys as _sys
    _sys.path.insert(0, str(T.ROOT))
    from hailo_whisper.engine import strip_outro
    assert strip_outro(HALLUC) == ""


@pytest.mark.parametrize("lang", L3)
def test_p3_one_halluc_opener_blocked(m, monkeypatch, lang):
    """P231 低1 的情形 (只有一片底噪幻覺) v3b 擋得住：多記的不補 (觸發片 3 次)；日／韓文會議不是外語模式，不插。"""
    if lang == "en":
        kinds = ["en_noise_halluc", "en"] + ["ko_en"] * 4 + ["en_acc"] + ["en"] * 2
    else:
        kinds = [f"{lang}_noise_halluc", lang] + [lang] * 4 + ["en_acc"] + [lang] * 2
    run = _run_real(m, monkeypatch, kinds)
    assert not run.guard.extra_backfill_allowed() and run.per_slice[6] == 3
    if lang != "en":
        assert not run.fm_end and run.inserted == []


@pytest.mark.parametrize("lang", L3)
def test_p3_threshold_cost_greeting_then_junk(m, monkeypatch, lang):
    """2 片門檻的代價：真的西文會議第 1 片是真的日／韓／英文招呼、第 2 片西文亂碼 → 只有 1 片判外語，多記的 4 片被擋：
    觸發片 Whisper 3 次 (v3＝門檻 1：7 次)、外語模式晚 1 片 (8 s) 成立、第 2～5 片的亂碼留在即時稿，高精度稿也換不掉 (沒有 Whisper 文字)。"""
    kinds = [lang, JUNK[lang]] + [JUNK[lang]] * 4 + ["en_es"] * 3
    v3b = _run_real(m, monkeypatch, kinds)
    monkeypatch.setattr(m.g, "EXTRA_BACKFILL_MIN_FOREIGN", 1)
    v3 = _run_real(m, monkeypatch, kinds)
    assert v3b.per_slice[6] == 3 and v3.per_slice[6] == 7
    assert sum(v3b.per_slice) == 5 and sum(v3.per_slice) == 9
    assert [s.get("wtext") for s in v3b.slices[2:6]] == [None] * 4
    assert all(i not in v3b.refine for i in range(2, 6)) and all(i in v3.refine for i in range(2, 6))
    assert v3b.segs[2:6] != [T.ES_WH] * 4 and v3.segs[2:6] == [T.ES_WH] * 4


# =====================================================================================================================
# 請看 4：高精度稿、紀要 (預先整理)、錄音中翻譯、存檔
# =====================================================================================================================

@pytest.mark.parametrize("lang", L3)
def test_p4_live_vs_refine_agreement_table(m, monkeypatch, lang):
    """即時稿插回 vs 高精度稿選片 (refine_whisper_choices)：真的外語會議兩邊都有第 0 片；前半外語後半日／韓／英 → 只有高精度稿有。"""
    a = _run_real(m, monkeypatch, [f"{lang}_noise_es", JUNK[lang]] + [JUNK[lang]] * 4 + ["en_es"] * 3)
    assert 0 in a.inserted and 0 in a.refine
    b = _run_real(m, monkeypatch, [f"{lang}_noise_es"] + ["en_es"] * 5 + [lang] * 10)
    assert 0 not in b.inserted and 0 in b.refine


@functools.lru_cache(maxsize=None)
def _premap_reusable():
    node = next(n for n in ast.parse(T.MM_SRC).body if isinstance(n, ast.FunctionDef) and n.name == "premap_reusable")
    ns = {"List": list}
    exec(compile(ast.Module(body=[node], type_ignores=[]), "<premap_reusable>", "exec"), ns)
    return ns["premap_reusable"]


@pytest.mark.parametrize("lang", L3)
def test_p4_insert_at_front_invalidates_premap(m, monkeypatch, lang):
    """錄音中預先整理用的是插回前的逐字稿前段：第 0 段插回 → transcript 不再以預先整理的前段開頭 → 全部重新整理；
    插在預先整理的前段之後 (例如最後一段後) 照樣沿用。日／韓／英文逐字稿各一。"""
    ok = premap = _premap_reusable()
    body = {"ja": [T.JA] * 6, "ko": [T.KO] * 6, "en": [T.EN] * 6}[lang]
    join = lambda segs: "".join(m.su.live_join_sep(segs[k - 1], s, "auto") + s if k else s for k, s in enumerate(segs))
    prefix = join(body[:4])
    assert ok(["- 重點"], prefix, "x", join(body), "x")
    assert not premap(["- 重點"], prefix, "x", join([ES[0]] + body), "x")
    assert premap(["- 重點"], prefix, "x", join(body + [ES[0]]), "x")


def test_p4_live_translation_not_fed_inserted_segments(m, monkeypatch):
    """錄音中翻譯只在切片當下 append 段落時 add (照段落順序)；錄完的插回不經過 _live_tr。網頁的譯文是一整段文字
    (ui.html renderLiveTranslation 設 innerText)，不是逐段對齊 → 不會錯位，只是插回的那句沒有譯文。"""
    stmts, _ = _slice_block()
    src = "".join(ast.unparse(s) for s in stmts)
    assert src.count("self._live_tr.add(") == 1
    end_src = T.MM_SRC[T.MM_SRC.index("n_gap = insert_foreign_gaps("):T.MM_SRC.index("final_preview = curr_preview")]
    assert "_live_tr" not in end_src
    ui = (T.ROOT / "code_dispatcher" / "ui.html").read_text(encoding="utf-8")
    fn = ui[ui.index("function renderLiveTranslation"):]
    assert "el.liveTr.innerText = text" in fn[:fn.index("\n}")]


# P232 低2：12-21 PC 修 (插回搬到 save_live_asr 之前)，strict xfail 拿掉
@pytest.mark.parametrize("lang", L3)
def test_p4_stage_cer_misses_inserted_sentence_as_saved(m, monkeypatch, lang):
    """低2 (21702a9 已修，Mac P233 R9 更新說明)：分階段 CER (tools/e2e/stage_cer.sv_stages) 從存檔重組即時稿，use＝whisper 的片才用 wtext。
    插回現在在 save_live_asr 之前，存檔的 rec 就是記憶體裡這個 (有 use) → S1 有插回的那句；只有舊版存檔 (沒有 use，這裡手動拿掉模擬) 才少一句。
    實際存檔內容另見 P233 test_p4_saved_file_has_inserted_use。"""
    monkeypatch.syspath_prepend(str(T.E2E))
    import stage_cer
    run = _run_real(m, monkeypatch, [f"{lang}_noise_es", JUNK[lang]] + [JUNK[lang]] * 4 + ["en_es"] * 3)
    assert run.inserted == [0] and run.slices[0].get("use") == "whisper"
    s1_saved = stage_cer.sv_stages(run.slices, None)[0]["S1"]
    old_saved = [dict(s) for s in run.slices]
    old_saved[0].pop("use")
    s1_old = stage_cer.sv_stages(old_saved, None)[0]["S1"]
    assert s1_saved.count(T.ES_WH) == s1_old.count(T.ES_WH) + 1 and s1_saved.count(T.ES_WH) >= 1


# =====================================================================================================================
# 請看 5：use 欄的讀者
# =====================================================================================================================

def test_p5_use_readers_treat_whisper_as_wtext(m, monkeypatch):
    """讀 use 的地方 (grep 結果在報告)：tools/e2e/stage_cer、tools/p169_replay、tools/p172_replay、sv_lang_guard、voice_pipeline。
    工具都是「use＝whisper → 這片的字是 wtext、沒有 SenseVoice 語言標記」，和插回的意思一樣 (插回的片是底噪，SenseVoice 原文本來就是雜訊)。
    日／韓／英文的片 (沒 use) 照用 SenseVoice 原文。"""
    monkeypatch.syspath_prepend(str(T.E2E))
    import stage_cer
    sl = [{"src": "sv", "text": T.JA, "lang": "<|ja|>", "emotion": NEU},
          {"src": "sv", "text": "본.", "lang": "<|ko|>", "emotion": UNK, "wtext": MS, "use": "whisper"},
          {"src": "sv", "text": T.KO, "lang": "<|ko|>", "emotion": NEU},
          {"src": "sv", "text": T.EN, "lang": "<|en|>", "emotion": NEU}]
    s1 = stage_cer.sv_stages(sl, None)[0]["S1"]
    assert MS.rstrip(".") in s1 and T.KO in s1 and "본" not in s1
    monkeypatch.syspath_prepend(str(T.ROOT / "tools"))
    import p172_replay
    assert p172_replay.slice_tag(sl[1]) == "" and p172_replay.slice_tag(sl[0]) == "<|ja|>"


# =====================================================================================================================
# 請看 6：清理 (全形空白、零寬字元、日文標點)
# =====================================================================================================================

PUNCT_ONLY = ["。", "...", "-", " ", "\u3000", "\u200b", "、", "。。。", "\u3000\u3000", "\u200b\u200b\u200b\u200b",
              "、、、、", "。、。、", "- - -", "\u200b \u3000 \u200b"]


@pytest.mark.parametrize("lang", L3)
def test_p6_punct_space_zero_width_never_inserted(m, monkeypatch, lang):
    """Whisper 寫成只有標點／空白／全形空白 (U+3000)／零寬空白 (U+200B)：字母不到 4 個，whisper_verdict 看不出來 → 不插。"""
    g = m.g
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    guard.foreign_mode = lambda: True
    for w in PUNCT_ONLY:
        segs, recs = ["A"], [{}]
        rec = {"src": "sv", "text": NOISE_SV[lang][1], "lang": NOISE_SV[lang][0], "wtext": w}
        assert g.insert_foreign_gaps(guard, segs, recs, [(0, rec)], m.su.clean_live_segment) == 0, repr(w)
        assert segs == ["A"] and "use" not in rec


@pytest.mark.parametrize("lang", L3)
def test_p6_letters_with_zero_width_and_ideographic_space(m, monkeypatch, lang):
    """有字的西文夾零寬空白、前後全形空白：會插，前後空白清掉；零寬空白留在段落裡 (和一般段落同一套清理，提醒)。
    日／韓文 Whisper 文字 (含「、」「。」) 判支援，不插。"""
    g, su = m.g, m.su
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    guard.foreign_mode = lambda: True
    w = "\u3000Hola\u200b amigos de la oficina\u3000"
    segs, recs = [], []
    rec = {"src": "sv", "text": NOISE_SV[lang][1], "lang": NOISE_SV[lang][0], "wtext": w}
    assert g.insert_foreign_gaps(guard, segs, recs, [(0, rec)], su.clean_live_segment) == 1
    assert segs == ["Hola\u200b amigos de la oficina"]
    for jw in ("それでは、今週の会議を始めます。", "이번 주, 회의를 시작하겠습니다。"):
        rec = {"src": "sv", "text": NOISE_SV[lang][1], "lang": NOISE_SV[lang][0], "wtext": jw}
        assert g.insert_foreign_gaps(guard, [], [], [(0, rec)], su.clean_live_segment) == 0


def test_p6_punct_check_unreachable_with_real_clean(m):
    """SEED_CLEAN 2,000 個隨機字串 (拉丁字母、日韓文、標點、空白、全形空白、零寬空白)：判外語的 Whisper 文字清理後一定還有字母
    → insert_foreign_gaps 的「只剩標點不插」在產品 (clean＝clean_live_segment) 走不到 (只有自訂 clean 會用到；提醒，不影響結果)。"""
    g, su = m.g, m.su
    rng = random.Random(SEED_CLEAN)
    alphabet = list("abcdeHolaxyz ") + ["\u3000", "\u200b", "。", "、", ".", ",", "-", "!", "?", "あ", "본", "...", "é", "ñ"]
    n_foreign = 0
    for _ in range(2000):
        w = "".join(rng.choice(alphabet) for _ in range(rng.randint(1, 30)))
        if g.whisper_verdict("<|ko|>", ".", w) != "foreign":
            continue
        n_foreign += 1
        t = su.clean_live_segment(w.strip())
        assert t and t not in ("-", ",", "，", "。", "、") and g._LETTER_RE.search(t), repr(w)
    assert n_foreign >= 200


def test_p6_strip_before_clean_contract(m):
    """清理前先 strip：clean 不自己去頭尾空白時 (例如原樣回傳)，插進去的段也不帶頭尾空白 (全形空白不算在 str.strip 外)。"""
    g = m.g
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    guard.foreign_mode = lambda: True
    segs = []
    rec = {"src": "sv", "text": "본.", "lang": "<|ko|>", "wtext": "  " + ES[0] + "\n"}
    assert g.insert_foreign_gaps(guard, segs, [], [(0, rec)], lambda s: s) == 1
    assert segs == [ES[0]]


# =====================================================================================================================
# 請看 7：其他 (命名、docstring、harness)
# =====================================================================================================================

@pytest.mark.parametrize("lang", L3)
def test_p7_noise_slice_used_live_in_foreign_mode_is_not_a_gap(m, monkeypatch, lang):
    """外語模式成立後的底噪片：當場比對判外語就直接用 Whisper 的字出段 (v1 起就這樣)，不是 gap、錄完不重複插。"""
    kinds = [f"J{i}_{lang}" for i in range(5)] + ["T5", "T6", f"N7_{lang}"]
    run = _run_real(m, monkeypatch, kinds)
    assert 7 in run.live_idx and run.inserted == [] and run.segs.count(ES[7]) == 1
    assert all(run.slices.index(r) != 7 for _p, r in run.gaps)


def test_p7_print_message_counts(m, monkeypatch):
    """提醒 (訊息)：只有插回時 (n_retro＝0) 也會印「外語會議：開頭 0 段改用 Whisper 的文字」(在 if n_retro or n_gap 裡)；
    錄音中已補換過的段，錄完的補換會再換一次 (同一份字) 並算進 n_retro (retro 不設 use；25ae59b 起就這樣)，訊息的段數偏多。"""
    for kinds, want in ((["N0_ko", "N1_ko", "T2", "T3"], ("插回 2 段", "開頭 0 段")),
                        (["N0_ko", "J1_ko", "J2_ko", "J3_ko", "J4_ko", "T5", "T6"], ("插回 1 段", "開頭 4 段"))):
        printed = []
        run = _run_real(m, monkeypatch, kinds, stop_before=len(kinds))
        run.ns["print"] = lambda *a, **k: printed.append(" ".join(map(str, a)))
        _finish(m, run)
        assert all(any(w in p for p in printed) for w in want), printed


def test_p7_harness_gap_condition_matches_product_source():
    """P228／P223 harness 的 gap 條件是照抄的 (不是從原始碼取)：這裡確認產品原始碼兩個 append 的條件都是 src＝sv，
    一個在「清理後空的或只有標點」的 if 裡、一個是 seg_text 空的 elif。"""
    stmts, _ = _slice_block()
    seg_if = stmts[-1]
    inner = [n for st in seg_if.body for n in ast.walk(st) if isinstance(n, ast.If) and "clean_t in" in ast.unparse(n.test)]
    assert inner and "live_gap_recs.append" in ast.unparse(inner[0]) and "'src'" in ast.unparse(inner[0])
    assert len(seg_if.orelse) == 1 and isinstance(seg_if.orelse[0], ast.If)
    assert "'src'" in ast.unparse(seg_if.orelse[0].test) and "live_gap_recs.append" in ast.unparse(seg_if.orelse[0])
