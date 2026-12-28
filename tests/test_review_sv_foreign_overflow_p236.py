# -*- coding: utf-8 -*-
"""P236 (localnote@mac，2026-12-22)：複審 proposal/sv-foreign-overflow (記片名額外的日／韓片錄完補比對) 的重現測試，只報不修。

審查對象：76dd9f4 (＝PC a32b347，25ae59b＋PC 19 個 patch)；這次只看 0019 (86dd659..76dd9f4)。
報告：mac_reports/P236-localnote-sv-foreign-overflow-review.md。這個檔只在有 ForeignLangGuard.keep_overflow 的分支上跑 (沒有就整檔 skip)。

做法：
- 沿用 P228 harness (test_review_sv_early_p228：假 sv_worker／stt_worker、假時鐘、PI5_* 清掉) 與 P232 的切片迴圈抽段
  (test_review_sv_foreign_start_p232._slice_block：「寫 live_rec → 掛 _rec → 出字／沒出字」用 ast 從 meeting_minutes.py 取出來 exec)。只 import、不改。
- 錄完收尾另用 ast 從 meeting_minutes.py 取「backfill_overflow 那個 if → 插回 (n_gap) → 存檔的 if」(同一層，照原始碼的先後；
  backfill 搬到存檔後時範圍跟著延長)，包成 async 函式跑；錄完補換 (n_retro) 與外層 finally 的「if job_guard is not None」也從原始碼取。
  refine_transcript.save_live_asr、asyncio.to_thread、threading 換成假的；import 句拿掉，假模組放進 globals，不動 sys.modules。
- 「提案前」對照：guard 的 keep_overflow／take_overflow 設成 None (voice_pipeline 用 getattr 取，取不到就走 86dd659 的路)；
  OVERFLOW_MAX＝0 對照：monkeypatch.setenv 之後用 importlib 另載一份 sv_lang_guard (不放進 sys.modules)，guard 用那份的類別。
- 日文、韓文、英文輸入：請看 1～7 每一項都有 (報告附「請看 × 日／韓／英」對照表)；馬來文、西文當外語會議。
- 並行 (請看 2、5)：用 threading.Event 控制順序，每個 wait 都有 timeout=5；不 sleep、不靠時間。時間一律是注入的假時鐘。
- 隨機：random.Random(固定種子)。SEED_RUN＝2361 (開頭連續標日／韓片數的模型，每組 2,000 場)；
  SEED_CHECK＝2362 (每組 40 場，拿真的切片流程驗「漏掉的片數＝max(0, 連續片數−EARLY_DEFER_MAX−OVERFLOW_MAX)」)；
  SEED_CHECK+10＝2372 (120 場，驗標 ja／ko 的片 should_probe 為 True 時一定已是外語模式＝突變 V1 等價的理由)。
- 會失敗的 (審查判定為問題的) 寫 strict xfail；不改 code_dispatcher/、hailo_whisper/、tools/e2e/，也不改 PC 的測試檔。
- 字元：檔案是 UTF-8。資料字串裡的日文、韓文、中文和全形標點直接寫；這個檔沒有全形空白 (U+3000)、零寬字元 (U+200B 等)，
  要用時一律寫 \\u 跳脫。註解與 xfail 理由字串有全形標點。
- 測試執行時不呼叫 git，不讀真的 live_asr.json、紀要、逐字稿；人名用「Encik Wang」這類假名。
未在 Windows／Pi 驗證；未用真實資料驗證 (只用自己造的切片文字、合成音訊)。
"""
import ast
import asyncio
import atexit
import functools
import importlib.util
import json
import random
import textwrap
import threading
import types

import numpy as np
import pytest

import test_review_sv_early_p228 as T
import test_review_sv_foreign_start_p232 as P
from test_review_sv_early_p228 import m  # noqa: F401  (module fixture)

pytestmark = pytest.mark.skipif("def keep_overflow(" not in T.GUARD_SRC,
                                reason="這檔只審有記片名額外留音訊 (ForeignLangGuard.keep_overflow) 的分支")

WAIT = 5
SEED_RUN, N_RUN = 2361, 2000
SEED_CHECK, N_CHECK = 2362, 40
L3 = ["ja", "ko", "en"]
UNK, NEU = T.UNK, T.NEU
STEP = 6.0
KO_MS_JUNK = "디아시파 영치드아 가미와마상와반 왕부 아란."   # 馬來文被 SenseVoice 寫成諺文 (PC 測試檔同一句)
TR_EN = P.TR_EN                                              # Whisper 把日／韓文寫成英文翻譯
HALLUC = P.HALLUC
MS_W = [f"Kita bincang perkara nombor {i} untuk pasukan jualan." for i in range(16)]
EN_W = [f"We will discuss item number {i} for the sales team." for i in range(16)]
# 外語被標 ja／ko 的頭幾片 (請看 × 日／韓／英)：日＝外語被標 ja、韓＝外語被標 ko、英＝英文會議被標 ko (Whisper 寫英文 → 判外語)
HEAD_SV = {"ja": ("<|ja|>", T.JA_JUNK), "ko": ("<|ko|>", KO_MS_JUNK), "en": ("<|ko|>", T.KO_JUNK)}
HEAD_W = {"ja": MS_W, "ko": MS_W, "en": EN_W}
NOISE_SV = {"ja": ("<|ja|>", "あ。"), "ko": ("<|ko|>", "본."), "en": ("<|ko|>", "본.")}
REAL = {"ja": ("<|ja|>", T.JA), "ko": ("<|ko|>", T.KO), "en": ("<|en|>", T.EN)}

O = {
    "o_trig_ms": ("<|en|>", T.EN_JUNK, "Kita sambung dengan topik seterusnya sekarang.", NEU),   # 觸發比對：判外語
    "o_trig_en": ("<|en|>", T.EN_ACC_SV, T.EN_ACC_WH, NEU),                                   # 口音英文：判外語
    "o_ms": ("<|en|>", T.EN_JUNK, "Encik Wang akan hantar laporan minggu depan.", NEU),
    "o_zh_ko": ("<|ko|>", "我們下週", "我們下週二再開會", NEU),                                  # 中文被標 ko：Whisper 寫中文 → 判支援
    "o_de": ("<|en|>", T.DE_SV, T.DE_WH, NEU),
    "zh": T.KINDS["zh"],
}
for _L in L3:
    for _i in range(16):
        O[f"o_h{_i}_{_L}"] = HEAD_SV[_L] + (HEAD_W[_L][_i], NEU)
        O[f"o_n{_i}_{_L}"] = NOISE_SV[_L] + (HEAD_W[_L][_i], UNK)          # 名額外的底噪片 (SenseVoice 當底噪丟)，Whisper 寫一句
        O[f"o_f{_i}_{_L}"] = HEAD_SV[_L] + ("FAIL", NEU)                   # Whisper 不能用 (RuntimeError)
    O[f"o_real_{_L}"] = REAL[_L] + ((T.JA, T.KO, T.EN)[L3.index(_L)], NEU)
    O[f"o_tr_{_L}"] = REAL[_L] + (TR_EN, NEU)                              # 真的日／韓／英文，Whisper 寫英文 (翻譯)
    O[f"o_nh_{_L}"] = NOISE_SV[_L] + (HALLUC, UNK)                         # 底噪片，Whisper 幻覺


def _is_junk(s):
    return any("가" <= ch <= "힯" or "぀" <= ch <= "ヿ" for ch in s)


def _kinds(monkeypatch):
    P._kinds(monkeypatch)
    for k, v in O.items():
        monkeypatch.setitem(T.KINDS, k, v)


# ---------------------------------------------------------------------------------------------------------------------
# 從 meeting_minutes.py 取出錄完收尾、補換、外層 finally
# ---------------------------------------------------------------------------------------------------------------------

class _DropImports(ast.NodeTransformer):
    def visit_Import(self, node):
        return ast.Pass()

    visit_ImportFrom = visit_Import


def _bodies(fn):
    for parent in ast.walk(fn):
        for field in ("body", "orelse", "finalbody"):
            body = getattr(parent, field, None)
            if isinstance(body, list):
                yield body


def _is_backfill(st):
    return isinstance(st, ast.If) and "backfill_overflow" in ast.unparse(st) and not isinstance(st, ast.Try)


def _is_save_if(st):
    return isinstance(st, ast.If) and "chunk_worker_done.is_set()" in ast.unparse(st.test) and "LIVE_ASR_SUFFIX" in ast.unparse(st)


def _is_ngap(st):
    return isinstance(st, ast.Assign) and any(getattr(t, "id", "") == "n_gap" for t in st.targets)


@functools.lru_cache(maxsize=None)
def _end_block():
    """「backfill_overflow 的 if」「n_gap＝insert_foreign_gaps」「存檔的 if」所在那一層：從三者最前面一句取到最後一句。
    backfill 不在這一層 (拿掉了、搬到別層) 時只取 n_gap 到存檔。回傳 (原始碼, 這段裡各句的種類)。"""
    fn = T._pipeline_fn()
    for body in _bodies(fn):
        idx_save = [j for j, st in enumerate(body) if _is_save_if(st)]
        if not idx_save:
            continue
        j = idx_save[0]
        marks = [i for i, st in enumerate(body) if _is_backfill(st) or _is_ngap(st)]
        lo = min(marks + [j])
        hi = max(marks + [j])
        stmts = [_DropImports().visit(ast.parse(ast.unparse(s)).body[0]) for s in body[lo:hi + 1]]
        kinds = ["backfill" if _is_backfill(s) else "gap" if _is_ngap(s) else "save" if _is_save_if(s) else "other"
                 for s in body[lo:hi + 1]]
        src = "async def _end():\n" + textwrap.indent("\n".join(ast.unparse(s) for s in stmts), "    ") \
              + "\n    return dict(locals())\n"
        return src, tuple(kinds)
    raise AssertionError("找不到存檔的 if")


@functools.lru_cache(maxsize=None)
def _retro_code():
    """錄完補換：n_retro = retro_foreign_segments(...) 和下一個 if。"""
    for body in _bodies(T._pipeline_fn()):
        for i, st in enumerate(body):
            if isinstance(st, ast.Assign) and any(getattr(t, "id", "") == "n_retro" for t in st.targets):
                return compile(T._seg(st) + T._seg(body[i + 1]), "<meeting_minutes end retro>", "exec")
    raise AssertionError("找不到錄完補換")


@functools.lru_cache(maxsize=None)
def _finally_guard_code():
    """外層 finally 的「if job_guard is not None:」(tail_only、take_pending、take_overflow、放掉 self._lang_guard)。"""
    for node in ast.walk(T._pipeline_fn()):
        if isinstance(node, ast.Try):
            for st in node.finalbody:
                if isinstance(st, ast.If) and ast.unparse(st.test) == "job_guard is not None":
                    return compile(T._seg(st), "<meeting_minutes finally guard>", "exec")
    raise AssertionError("找不到外層 finally 的 job_guard")


# ---------------------------------------------------------------------------------------------------------------------
# 跑一場：切片 (真的切片迴圈原始碼) → 錄完收尾 (真的原始碼) → 補換 → 高精度稿選片
# ---------------------------------------------------------------------------------------------------------------------

@functools.lru_cache(maxsize=None)
def _g_copy(val):
    """PI5_SV_OVERFLOW_MAX＝val 時載入的 sv_lang_guard (另載一份，不放進 sys.modules)。呼叫端負責 setenv。"""
    spec = importlib.util.spec_from_file_location(f"sv_lang_guard_p236_{val}", str(T.CD / "sv_lang_guard.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _guard_class(m, monkeypatch, variant):
    """post＝76dd9f4；pre＝提案前 (沒有 keep_overflow／take_overflow)；env0＝PI5_SV_OVERFLOW_MAX=0 另載的那份。"""
    if variant == "env0":
        monkeypatch.setenv("PI5_SV_OVERFLOW_MAX", "0")
        g0 = _g_copy("0")
        assert g0.OVERFLOW_MAX == 0
        return T._guard_cls(g0, "new")
    cls = T._guard_cls(m.g, "new")
    if variant == "pre":
        class Pre(cls):
            keep_overflow = None
            take_overflow = None
        return Pre
    return cls


class _Run(types.SimpleNamespace):
    pass


def _run(m, monkeypatch, kinds, variant="post", times=None, fakes=None, done=True, cancel=False, end=True,
         to_thread=None, whisper_after_end=None):
    """一場 SenseVoice＋語系自動的錄音 (切片迴圈、錄完收尾、補換都用 meeting_minutes.py 的原始碼)。
    end=False：只跑切片 (給並行／例外測試接著做)。"""
    g, vp = m.g, m.vp
    _kinds(monkeypatch)
    fakes = fakes or T._Fakes(kinds)
    T._install(monkeypatch, fakes)
    now = [0.0]
    guard = _guard_class(m, monkeypatch, variant)(clock=lambda: now[0])
    ns = P._real_ns(m, guard)
    _, code = P._slice_block()
    slices, outs = [], []
    for i, _k in enumerate(kinds):
        now[0] = times[i] if times is not None else i * STEP
        audio = np.zeros(16000, dtype=np.float32)
        audio[0] = i
        live_rec = {"s": int(now[0] * 16000), "n": 16000, "src": "other"}
        slices.append(live_rec)
        sv_res, stt_info = {}, {}
        seg_text = vp.speech_to_text_live(audio, "sensevoice", info_out=stt_info, sv_out=sv_res, lang_guard=guard)
        outs.append(sv_res)
        ns.update(seg_text=seg_text, sv_res=sv_res, stt_info=stt_info, live_rec=live_rec)
        exec(code, ns)
    guard.tail_only = True   # 錄音結束 (meeting_minutes 1989 行)
    run = _Run(ns=ns, guard=guard, slices=slices, outs=outs, fakes=fakes, now=now, kinds=kinds,
               n_live=len(fakes.whisper_calls), live_segs=list(ns["live_segments"]),
               kept=[i for i, o in enumerate(outs) if o.get("overflow_kept")])
    if end:
        _end(m, run, done=done, cancel=cancel, to_thread=to_thread)
    return run


# P248 (Windows 全套卡住)：原本每場 asyncio.run 建一個新迴圈，Windows proactor 建 self-pipe 時用 TCP 模擬 socketpair，
# 偶爾 accept() 等不到連線就整個卡住 (P247 的隨機序列一次建上千個迴圈)。改成整個行程重用同一個迴圈；每次跑完照 asyncio.run 的做法
# 取消並收掉留下的 task，迴圈不設成目前執行緒的事件迴圈 (同 asyncio.run 跑完後的狀態)，行程結束時關掉。
_END_LOOP = []


def _close_end_loop():
    while _END_LOOP:
        _END_LOOP.pop().close()


atexit.register(_close_end_loop)


def _run_end(coro):
    if not _END_LOOP or _END_LOOP[0].is_closed():
        _END_LOOP[:] = [asyncio.new_event_loop()]
    loop = _END_LOOP[0]
    try:
        return loop.run_until_complete(coro)
    finally:
        left = [t for t in asyncio.all_tasks(loop) if not t.done()]
        for t in left:
            t.cancel()
        if left:
            loop.run_until_complete(asyncio.gather(*left, return_exceptions=True))


def _end(m, run, done=True, cancel=False, to_thread=None):
    saved, printed = [], []

    def save_live_asr(raw, slices, pos, suffix, lang):
        saved.append(json.loads(json.dumps(list(slices), ensure_ascii=False)))
        return "/fake/x" + suffix

    async def _sync(f, *a, **k):
        return f(*a, **k)
    ns = run.ns
    ev = threading.Event()
    if done:
        ev.set()
    tok = threading.Event()
    if cancel:
        tok.set()
    ns.update(chunk_worker_done=ev, live_asr_slices=run.slices, live_asr_pos=16000 * len(run.slices), raw_ogg="/fake/x.ogg",
              refine_transcript=types.SimpleNamespace(save_live_asr=save_live_asr, LIVE_ASR_SUFFIX=".live_asr.json",
                                                      LIVE_WHISPER_SUFFIX=".live_whisper.json"),
              asyncio=types.SimpleNamespace(to_thread=to_thread or _sync), sv_supported=lambda lg: True,
              backfill_overflow=getattr(m.vp, "backfill_overflow", None),   # 提案前的版本沒有 (這段原始碼也不會用到)
              print=lambda *a, **k: printed.append(" ".join(str(x) for x in a)))
    ns["self"]._cancellation_token = tok
    ns["self"]._thread_cancellation_token = tok   # 12-22 P237 R6：錄完補比對每片之前看 _thread_cancellation_token (同一個 Event 代表兩個 token)
    src, _ = _end_block()
    exec(compile(src, "<meeting_minutes end>", "exec"), ns)
    loc = _run_end(ns["_end"]())
    ns.update(loc)   # n_gap 等收尾的區域變數 (原始碼裡是同一個函式的區域變數)
    run.n_after_backfill = len(run.fakes.whisper_calls)
    exec(_retro_code(), ns)
    run.loc, run.saved, run.printed = loc, saved, printed
    run.segs, run.recs = list(ns["live_segments"]), list(ns["live_seg_recs"])
    run.fm_end = run.guard.foreign_mode()
    src_rows = saved[0] if saved else run.slices
    run.refine = m.g.refine_whisper_choices([
        {"sv_lang": s.get("lang", ""), "sv_text": s.get("text", ""), "wtext": s.get("wtext")} if s.get("src") == "sv" else {}
        for s in src_rows])
    idx = {id(s): i for i, s in enumerate(run.slices)}
    run.rec_idx = [idx[id(r)] for r in run.recs]
    return run


def _summary(run):
    """三版對照用：即時稿、存檔的 wtext／use、高精度稿選片、Whisper 次數。"""
    sv = run.saved[0] if run.saved else []
    return {"segs": run.segs, "saved_w": [(s.get("wtext"), s.get("use")) for s in sv], "refine": run.refine,
            "calls": list(run.fakes.whisper_calls), "fm_end": run.fm_end}


def _foreign_kinds(lang, n_head=7, noise_at=None):
    """外語會議：開頭 n_head 片標 ja／ko (英＝英文被標 ko)，接觸發片，再 3 片外語。noise_at：這幾片換成底噪片。"""
    noise_at = noise_at or ()
    head = [(f"o_n{i}_{lang}" if i in noise_at else f"o_h{i}_{lang}") for i in range(n_head)]
    trig = "o_trig_en" if lang == "en" else "o_trig_ms"
    return head + [trig] + ["o_ms"] * 3


# =====================================================================================================================
# 請看 1：日／韓文會議的成本；外語模式誤成立時換錯的字
# =====================================================================================================================

@pytest.mark.parametrize("lang", L3)
def test_p1_supported_meeting_zero_whisper_and_same_as_pre(m, monkeypatch, lang):
    """真的日／韓文會議 (英＝英文會議全部標 en)：錄完不是外語會議 → 名額外的片丟掉、0 次額外 Whisper；三版 (post／pre／env0) 完全相同。"""
    kinds = [f"o_real_{lang}"] * 14
    res = {v: _run(m, monkeypatch, kinds, variant=v) for v in ("post", "pre", "env0")}
    post = res["post"]
    assert not post.fm_end and post.n_after_backfill == post.n_live
    assert post.kept == ([] if lang == "en" else list(range(6, 10)))
    assert _summary(post) == _summary(res["pre"]) == _summary(res["env0"])
    assert post.guard._overflow == [] and post.guard.take_overflow() == []
    if lang != "en":
        assert post.fakes.whisper_calls == []


@pytest.mark.parametrize("lang", L3)
def test_p1_foreign_meeting_seventh_slice_fixed(m, monkeypatch, lang):
    """v36 情境 (日＝外語被標 ja、韓＝馬來文被標 ko、英＝英文被標 ko)：開頭 7 片，第 8 片觸發 → 第 7 片錄完補比對、即時稿與存檔都換；
    提案前第 7 片留亂碼。Whisper 次數只多 1 次 (在錄完)。"""
    kinds = _foreign_kinds(lang)
    post, pre = (_run(m, monkeypatch, kinds, variant=v) for v in ("post", "pre"))
    assert post.kept == [6] and post.fm_end and pre.fm_end
    assert post.n_live == pre.n_live == len(pre.fakes.whisper_calls)
    assert post.fakes.whisper_calls[post.n_live:] == [6]
    assert post.segs[6] == HEAD_W[lang][6] and _is_junk(pre.segs[6])
    assert not any(_is_junk(s) for s in post.segs)
    assert post.saved[0][6].get("wtext") == HEAD_W[lang][6] and "wtext" not in pre.saved[0][6]
    assert 6 in post.refine and 6 not in pre.refine


@pytest.mark.parametrize("lang", L3)
def test_p1_supported_meeting_whisper_writes_real_text_no_change(m, monkeypatch, lang):
    """外語模式「誤成立」但 Whisper 對名額外的片寫原文 (日／韓文) → 判支援、不寫 wtext、字不換 (whisper_verdict 判支援就不寫)。
    英文：英文會議被標 ko 的真英文 → Whisper 寫英文、sv_lang 是 ko → 判外語 (口音英文被標 ko 換成 Whisper 的英文，是想要的)。"""
    sv_lang, sv_text = HEAD_SV[lang] if lang == "en" else REAL[lang]
    head = [f"o_real_{lang}"] * 10 if lang != "en" else [f"o_h{i}_en" for i in range(10)]
    kinds = head + ["o_de"] * 6                      # 結尾一段德文 → 錄完是外語會議
    post, pre = (_run(m, monkeypatch, kinds, variant=v) for v in ("post", "pre"))
    assert post.fm_end and post.kept == [6, 7, 8, 9]
    assert post.fakes.whisper_calls[post.n_live:] == [6, 7, 8, 9]   # 錄完多 4 次 Whisper
    if lang == "en":
        assert post.segs[6:10] == EN_W[6:10] and all(_is_junk(s) for s in pre.segs[6:10])
    else:
        assert post.segs == pre.segs and all(post.slices[i].get("wtext") is None for i in range(6, 10))


@pytest.mark.parametrize("lang", L3)
# P236 低2：12-22 PC 修好，strict xfail 拿掉
def test_p1_low2_late_foreign_replaces_early_overflow_translation(m, monkeypatch, lang):
    """日／韓文會議 (英＝英文會議) 第 7～10 片 (約 36～54 s) Whisper 會寫英文翻譯；之後 20 片照常；結尾 4 片德文 → 錄完外語會議。
    76dd9f4：這 4 片在錄完 (約 3 分後) 才補比對 → 判外語 (sv_lang 是 ja／ko、Whisper 寫拉丁字母) → retro 換成英文翻譯、高精度稿也選。
    ⑦ (86dd659)：這 4 片沒有 Whisper 文字，字不換。期待 (照 ⑦ 多記片的 TTL)：留下超過 EARLY_DEFER_TTL 才成立外語會議的片不補。"""
    head = [f"o_real_{lang}"] * 6 + [f"o_tr_{lang}"] * 4
    if lang == "en":
        head = [f"o_h{i}_en" for i in range(6)] + ["o_tr_ko"] * 4   # 英文會議被標 ko；第 7～10 片是韓文招呼被 Whisper 翻成英文
    kinds = head + [f"o_real_{lang}"] * 20 + ["o_de"] * 12   # 英文會議 ok 多數時每 4 片才比對一次，外語段要夠長
    post, pre = (_run(m, monkeypatch, kinds, variant=v) for v in ("post", "pre"))
    assert post.fm_end and pre.fm_end
    assert post.segs[6:10] == pre.segs[6:10], f"換成 {post.segs[6:10]}"
    assert [i for i in post.refine if 6 <= i < 10] == []


@pytest.mark.parametrize("lang", L3)
def test_p1_low2_detail_counts(m, monkeypatch, lang):
    """低2 的數字：76dd9f4 換掉 4 段、高精度稿多選 4 片、錄完多 4 次 Whisper；⑦ 0 段。
    12-22 PC 修好 (overflow_in_window：留下後 EARLY_DEFER_TTL 內外語會議沒成立的片不補) → 和 ⑦ 一樣 0 段、0 次額外 Whisper。"""
    head = [f"o_real_{lang}"] * 6 + [f"o_tr_{lang}"] * 4
    if lang == "en":
        head = [f"o_h{i}_en" for i in range(6)] + ["o_tr_ko"] * 4
    kinds = head + [f"o_real_{lang}"] * 20 + ["o_de"] * 12   # 英文會議 ok 多數時每 4 片才比對一次，外語段要夠長
    post, pre = (_run(m, monkeypatch, kinds, variant=v) for v in ("post", "pre"))
    changed = [i for i in range(6, 10) if post.segs[i] != pre.segs[i]]
    assert changed == []
    assert [i for i in post.refine if 6 <= i < 10] == [] and [i for i in pre.refine if 6 <= i < 10] == []
    assert len(post.fakes.whisper_calls) - len(pre.fakes.whisper_calls) == 0
    # 名額外最後一片 (第 10 片) 留下到外語會議成立 (結尾德文第 3 片) 的時間 > EARLY_DEFER_TTL
    assert (len(kinds) - 2) * STEP - 9 * STEP > m.g.EARLY_DEFER_TTL


@pytest.mark.parametrize("lang", L3)
def test_p1_noise_overflow_in_supported_meeting_blocked_by_neighbours(m, monkeypatch, lang):
    """日／韓／英文會議名額外的底噪片 Whisper 幻覺 (Thank you for watching.)，結尾一段外語 → 錄完補比對寫 wtext，
    但前後段都是 SenseVoice 正常出字 → 鄰段規則 (P232 低1) 擋下、不插回。"""
    head = [f"o_real_{lang}"] * 6 if lang != "en" else [f"o_h{i}_en" for i in range(6)]
    kinds = head + [f"o_nh_{lang}", f"o_real_{lang}"] + [f"o_real_{lang}"] * 10 + ["o_de"] * 12   # 英文會議 ok 多數時每 4 片才比對一次，外語段要夠長
    post = _run(m, monkeypatch, kinds)
    assert 6 in post.kept and post.fm_end
    assert HALLUC not in post.segs and 6 not in post.rec_idx


# =====================================================================================================================
# 請看 2：時間點、NPU、逾時／取消／提前結束／例外
# =====================================================================================================================

def test_p2_static_position():
    """backfill_overflow：sv／qwen shutdown 之後、插回 (n_gap) 之前、存檔之前、PHASE 2 取消檢查之前、錄完 retro 之前；
    同一層 (不在 chunk_worker_done 的 if 裡 → 逾時沒轉完也補)；只呼叫一次；用 asyncio.to_thread (不擋事件迴圈)。"""
    src = T.MM_SRC
    i_tail = src.index("await wait_for_tail(chunk_worker_done")
    i_shut = src.index("await asyncio.to_thread(qwen_worker.qwen_worker.shutdown)")
    i_bf = src.index("await asyncio.to_thread(backfill_overflow, lang_guard")
    i_gap = src.index("n_gap = insert_foreign_gaps(")
    i_save = src.index("refine_transcript.save_live_asr, raw_ogg, live_asr_slices")
    i_cancel = src.index("# --- PHASE 2: Transcribe Finalization ---")
    i_retro = src.index("n_retro = retro_foreign_segments(lang_guard, live_segments, live_seg_recs, clean_live_segment)")
    assert i_tail < i_shut < i_bf < i_gap < i_save < i_cancel < i_retro
    assert src.count("backfill_overflow(") + src.count("backfill_overflow,") == 2   # import 一次＋呼叫一次
    _, kinds = _end_block()
    assert kinds[:2] == ("backfill", "gap") and kinds[-1] == "save"


@pytest.mark.parametrize("lang", L3)
def test_p2_timeout_still_backfills_and_inserts_without_saving(m, monkeypatch, lang):
    """尾端逾時 (chunk_worker_done 沒 set)：照樣補比對 1 次、插回照做；不存檔 (和插回一樣不看 done)。_overflow 最後是空的。"""
    run = _run(m, monkeypatch, _foreign_kinds(lang), done=False)
    assert run.saved == [] and run.fakes.whisper_calls[run.n_live:] == [6]
    assert run.segs[6] == HEAD_W[lang][6] and run.guard._overflow == []


@pytest.mark.parametrize("lang", L3)
def test_p2_cancel_token_no_backfill(m, monkeypatch, lang):
    """提醒 R1：取消 (self._cancellation_token 已 set) 走到錄完收尾時，原本 backfill 照樣叫 Whisper (每片約 3–5 s)。
    12-22 PC 修好：取消了就不補 (外層 finally 會 take_overflow)。"""
    run = _run(m, monkeypatch, _foreign_kinds(lang, n_head=10), cancel=True)
    assert run.fakes.whisper_calls[run.n_live:] == []


@pytest.mark.parametrize("lang", L3)
def test_p2_finally_drops_overflow_on_early_exit(m, monkeypatch, lang):
    """提前結束 (例外／取消在 backfill 之前)：外層 finally 的 take_overflow 丟掉留下的音訊，不叫 Whisper，不補兩次。"""
    run = _run(m, monkeypatch, _foreign_kinds(lang), end=False)
    assert len(run.guard._overflow) == 1
    ns = {"job_guard": run.guard, "self": types.SimpleNamespace(_lang_guard=None), "_GUARD_HOLD_SEQ": [0],
          "threading": types.SimpleNamespace(Thread=lambda **k: types.SimpleNamespace(start=lambda: None)),
          "_reset_lang_guard_hold": lambda *a: None}
    exec(_finally_guard_code(), ns)
    assert run.guard._overflow == [] and run.guard._pending == []
    assert m.vp.backfill_overflow(run.guard) == 0 and len(run.fakes.whisper_calls) == run.n_live


@pytest.mark.parametrize("lang", L3)
def test_p2_normal_path_then_finally_no_double(m, monkeypatch, lang):
    """正常路徑：錄完補一次，外層 finally 的 take_overflow 拿到空 list (不補兩次)。"""
    run = _run(m, monkeypatch, _foreign_kinds(lang))
    assert run.fakes.whisper_calls[run.n_live:] == [6]
    ns = {"job_guard": run.guard, "self": types.SimpleNamespace(_lang_guard=None), "_GUARD_HOLD_SEQ": [0],
          "threading": types.SimpleNamespace(Thread=lambda **k: types.SimpleNamespace(start=lambda: None)),
          "_reset_lang_guard_hold": lambda *a: None}
    exec(_finally_guard_code(), ns)
    assert run.fakes.whisper_calls[run.n_live:] == [6] and run.guard._overflow == []


@pytest.mark.parametrize("lang", L3)
def test_p2_whisper_none_keeps_junk_everywhere(m, monkeypatch, lang):
    """錄完 Whisper 不能用 (NPU 被 LLM 佔著 → RuntimeError → whisper_probe_npu 回 None)：那片即時稿留亂碼、存檔沒有 wtext、
    高精度稿不選 (＝提案前)；不出錯、不重試，下一片照補。"""
    kinds = [f"o_h{i}_{lang}" for i in range(6)] + [f"o_f6_{lang}", f"o_h7_{lang}"] \
        + ["o_trig_en" if lang == "en" else "o_trig_ms"] + ["o_ms"] * 3
    run = _run(m, monkeypatch, kinds)
    assert run.kept == [6, 7] and run.fakes.whisper_calls[run.n_live:] == [6, 7]
    assert _is_junk(run.segs[6]) and run.segs[7] == HEAD_W[lang][7]
    assert "wtext" not in run.saved[0][6] and 6 not in run.refine and 7 in run.refine


class _Boom(T._Fakes):
    def __init__(self, kinds, exc, at):
        super().__init__(kinds)
        self.exc, self.at = exc, at

    def whisper(self, audio, language=None, **kw):
        if int(audio[0]) == self.at:
            self.whisper_calls.append(int(audio[0]))
            raise self.exc
        return super().whisper(audio, language, **kw)


@pytest.mark.parametrize("lang", L3)
def test_p2_low1_detail_non_runtime_error_skipped(m, monkeypatch, lang):
    """低1 的細節：stt_worker 丟的不是 RuntimeError (例如 _ensure 的 Popen OSError 在 _call 的 try 外面；
    _read_frame 的 unpickle 錯誤) → whisper_probe_npu 只接 RuntimeError。原本 backfill 往外丟 → 收尾中斷、插回存檔都沒做。
    12-22 PC 修好：backfill_overflow 每片接住例外、略過那片 → 收尾照常 (存檔 1 次)。"""
    kinds = _foreign_kinds(lang)
    fakes = _Boom(kinds, OSError(12, "Cannot allocate memory"), at=6)
    run = _run(m, monkeypatch, kinds, fakes=fakes, end=False)
    _end(m, run)
    assert run.guard._overflow == [] and len(run.saved) == 1   # 已取出，finally 不會再補
    src = (T.CD / "stt_worker.py").read_text(encoding="utf-8")
    call = src[src.index("    def _call("):src.index("    def transcribe(")]
    assert call.index("proc = self._ensure()") < call.index("try:")   # Popen 在 try 外面


@pytest.mark.parametrize("lang", L3)
# P236 低1：12-22 PC 修好，strict xfail 拿掉
def test_p2_low1_backfill_exception_does_not_abort_meeting(m, monkeypatch, lang):
    kinds = _foreign_kinds(lang)
    fakes = _Boom(kinds, OSError(12, "Cannot allocate memory"), at=6)
    run = _run(m, monkeypatch, kinds, fakes=fakes, end=False)
    _end(m, run)
    assert len(run.saved) == 1


@pytest.mark.parametrize("lang", L3)
def test_p2_cancelled_during_backfill_thread_keeps_using_npu(m, monkeypatch, lang):
    """提醒：等 backfill 的 to_thread 時這個 task 被取消 (asyncio.CancelledError)：執行緒不會停，外層 finally 跑完後
    還會叫 Whisper (最多 OVERFLOW_MAX 次)；finally 的 take_overflow 拿到空 list → 不補兩次、_overflow 是空的。"""
    kinds = _foreign_kinds(lang, n_head=8)
    gate, entered = threading.Event(), threading.Event()

    class Gated(T._Fakes):
        armed = False   # 錄音中的比對不擋，錄完補比對才擋

        def whisper(self, audio, language=None, **kw):
            if self.armed and int(audio[0]) >= 6:
                entered.set()
                assert gate.wait(WAIT)
            return super().whisper(audio, language, **kw)
    fakes = Gated(kinds)
    run = _run(m, monkeypatch, kinds, fakes=fakes, end=False)
    fakes.armed = True
    worker = []

    async def to_thread_cancelled(f, *a, **k):
        t = threading.Thread(target=f, args=a, kwargs=k, daemon=True)
        t.start()
        worker.append(t)
        assert await asyncio.get_running_loop().run_in_executor(None, entered.wait, WAIT)
        raise asyncio.CancelledError()
    with pytest.raises(asyncio.CancelledError):
        _end(m, run, to_thread=to_thread_cancelled)
    n_at_cancel = len(fakes.whisper_calls)
    ns = {"job_guard": run.guard, "self": types.SimpleNamespace(_lang_guard=None), "_GUARD_HOLD_SEQ": [0],
          "threading": types.SimpleNamespace(Thread=lambda **k: types.SimpleNamespace(start=lambda: None)),
          "_reset_lang_guard_hold": lambda *a: None}
    exec(_finally_guard_code(), ns)                         # 外層 finally
    assert run.guard._overflow == []
    gate.set()
    worker[0].join(WAIT)
    assert not worker[0].is_alive()
    assert fakes.whisper_calls[run.n_live:] == [6, 7] and len(fakes.whisper_calls) - n_at_cancel == 2   # 兩次都在取消＋finally 之後


def test_p2_npu_hold_state_static():
    """錄完時 stt_worker 已 hold(None) (閒置改回預設 10 s，在 tail_only 那裡背景做)，backfill 在 wait_for_tail 之後：
    尾端等太久 (最後一次用 Whisper 超過閒置時間) 時 backfill 第一片要重載 Whisper。輪流模式的 LLM 在紀要才載入 (backfill 之後)；
    選項 B (PI5_HAILO_MODEL_LIVE) 錄音一結束就在背景換模型 (群組重置)，會和 backfill 同時。"""
    src = T.MM_SRC
    i_hold = src.index("lang_guard_hold_task = asyncio.create_task(asyncio.to_thread(_stt.hold, None))")
    i_phase = src.index("if (m := _switch_hailo_phase(False)):   # 錄音一結束就開始載入紀要用的模型")
    i_bf = src.index("await asyncio.to_thread(backfill_overflow, lang_guard")
    assert i_phase < i_hold < i_bf
    vp_src = (T.CD / "voice_pipeline.py").read_text(encoding="utf-8")
    probe = vp_src[vp_src.index("def whisper_probe_npu("):vp_src.index("LIVE_SKIP_LABEL =")]
    assert "except RuntimeError" in probe and "except Exception" in probe   # PC 12-22 P237 R4：也接住其他例外 (回 None)


# =====================================================================================================================
# 請看 3：foreign_mode 的判定時間 (遺忘窗 300 s)
# =====================================================================================================================

@pytest.mark.parametrize("lang", L3)
def test_p3_foreign_then_long_chinese_not_backfilled(m, monkeypatch, lang):
    """開頭外語 (名額外 1 片)、外語會議成立，之後中文 400 s (外語模式遺忘) → 錄完不是外語會議 → 不補、0 次額外 Whisper，第 7 片留亂碼
    (＝提案前)。錄音中補換 (外語會議一成立) 不含名額外的片 (那時還沒有 Whisper 文字)。"""
    kinds = _foreign_kinds(lang) + ["zh"] * 50
    times = [i * STEP for i in range(len(_foreign_kinds(lang)))]
    times += [times[-1] + 8.0 * (k + 1) for k in range(50)]
    post, pre = (_run(m, monkeypatch, kinds, variant=v, times=times) for v in ("post", "pre"))
    assert not post.fm_end and post.n_after_backfill == post.n_live
    assert _is_junk(post.segs[6]) and _summary(post) == _summary(pre)


@pytest.mark.parametrize("lang", L3)
def test_p3_chinese_then_foreign_backfills_supported_head(m, monkeypatch, lang):
    """開頭中文 (日：中文被標 ko 10 片；韓同；英：英文會議被標 ko 的真中文)，後面外語 → 錄完外語會議 → 補比對名額外 4 片，
    Whisper 寫中文判支援 → 不換字；Whisper 多 4 次。"""
    kinds = ["o_zh_ko"] * 10 + ["zh"] * 5 + [f"o_trig_{'en' if lang == 'en' else 'ms'}"] + ["o_ms"] * 4
    post, pre = (_run(m, monkeypatch, kinds, variant=v) for v in ("post", "pre"))
    assert post.fm_end and post.kept == [6, 7, 8, 9]
    assert post.fakes.whisper_calls[post.n_live:] == [6, 7, 8, 9]
    assert post.segs == pre.segs and post.refine == pre.refine


def test_p3_overflow_time_used():
    """提醒：keep_overflow 記了 t (假時鐘)，原本 backfill_overflow／take_overflow 都沒用 (⑦ 多記的片有 EARLY_DEFER_TTL)。
    12-22 PC 修好 (低2)：overflow_in_window 用 t 和外語會議成立的時間 (decide 記在 _foreign_on_times) 比 EARLY_DEFER_TTL，backfill 先篩。"""
    g_src = T.GUARD_SRC
    keep = g_src[g_src.index("    def keep_overflow("):g_src.index("    def overflow_in_window(")]
    win = g_src[g_src.index("    def overflow_in_window("):g_src.index("    def take_overflow(")]
    vp_src = (T.CD / "voice_pipeline.py").read_text(encoding="utf-8")
    bf = vp_src[vp_src.index("def backfill_overflow("):vp_src.index("def whisper_probe_npu(")]
    assert '"t": self._memory.clock()' in keep
    assert "EARLY_DEFER_TTL" in win and "_foreign_on_times" in win and "overflow_in_window" in bf


# =====================================================================================================================
# 請看 4：和 ⑦ 其他規則的交互 (插回、補換位置、存檔、高精度稿、stage_cer)
# =====================================================================================================================

@pytest.mark.parametrize("lang", L3)
def test_p4_overflow_noise_slice_inserted_at_right_place(m, monkeypatch, lang):
    """名額外的第 7、9 片是底噪片、第 8 片有字 → 錄完補比對 3 片 → 插回 (鄰段規則：旁邊就是判外語的段) 照時間順序；
    存檔裡插回的片 use＝whisper，高精度稿選這 3 片；stage_cer.sv_stages 從存檔重組也有這兩句。"""
    monkeypatch.syspath_prepend(str(T.E2E))
    import stage_cer
    kinds = _foreign_kinds(lang, n_head=9, noise_at=(6, 8))
    post, pre = (_run(m, monkeypatch, kinds, variant=v) for v in ("post", "pre"))
    assert post.kept == [6, 7, 8]
    assert post.rec_idx == list(range(len(kinds)))
    assert post.segs[6:9] == HEAD_W[lang][6:9]
    assert 6 not in pre.rec_idx and 8 not in pre.rec_idx and _is_junk(pre.segs[6])
    sv = post.saved[0]
    assert sv[6].get("use") == "whisper" and sv[8].get("use") == "whisper" and sv[7].get("use") is None
    assert {6, 7, 8} <= set(post.refine)
    s1 = stage_cer.sv_stages(sv, None)[0]["S1"]
    assert HEAD_W[lang][6].rstrip(".") in s1 and HEAD_W[lang][8].rstrip(".") in s1


@pytest.mark.parametrize("lang", L3)
def test_p4_backfill_before_insert_matters(m, monkeypatch, lang):
    """名額外的底噪片的鄰居也是名額外的有字片：backfill 要在插回之前 (先有鄰居的 wtext 才算外語段)。這裡把鄰居做成只有名額外的片。"""
    kinds = [f"o_h{i}_{lang}" for i in range(6)] + [f"o_h6_{lang}", f"o_n7_{lang}", f"o_h8_{lang}"] \
        + ["o_trig_en" if lang == "en" else "o_trig_ms"] + ["o_ms"] * 2
    post = _run(m, monkeypatch, kinds)
    assert post.kept == [6, 7, 8] and 7 in post.rec_idx and post.segs[7] == HEAD_W[lang][7]


@pytest.mark.parametrize("lang", L3)
def test_p4_saved_wtext_matches_live_and_refine(m, monkeypatch, lang):
    """存檔的 wtext 和即時稿換上的字一致；高精度稿 apply_whisper_choices 讀存檔換字 (refine_whisper_choices 選到的片) 和即時稿同一句。"""
    kinds = _foreign_kinds(lang, n_head=10)
    post = _run(m, monkeypatch, kinds)
    sv = post.saved[0]
    for i in post.kept:
        assert sv[i]["wtext"] == HEAD_W[lang][i] == post.segs[i] and i in post.refine
        assert "overflow_kept" not in sv[i] and "_rec" not in sv[i]


def test_p4_readers_static():
    """讀 wtext／use／overflow_kept 的地方 (以 76dd9f4 為準，報告列檔名:行號)：overflow_kept 只有 meeting_minutes 掛 _rec 那行讀；
    存檔的切片紀錄 (live_rec) 不會有 overflow_kept (只標在 sv_out)。"""
    import re
    hits = []
    for sub in ("code_dispatcher", "hailo_whisper", "tools"):
        for p in sorted((T.ROOT / sub).rglob("*.py")):
            for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
                if "overflow_kept" in line:
                    hits.append((str(p.relative_to(T.ROOT)).replace("\\", "/"), n))
    files = sorted({f for f, _n in hits})
    assert files == ["code_dispatcher/meeting_minutes.py", "code_dispatcher/sv_lang_guard.py"]
    mm = [n for f, n in hits if f.endswith("meeting_minutes.py")]
    assert len(mm) == 1 and re.search(r"live_rec\[.overflow_kept.\]", T.MM_SRC) is None


# =====================================================================================================================
# 請看 5：鎖與執行緒
# =====================================================================================================================

def test_p5_lock_static():
    """keep_overflow 的 append 與 take_overflow 的換 list 都在 _pending_lock 裡；sv_out 標記在鎖外 (append 之後)。"""
    tree = ast.parse(T.GUARD_SRC)
    cls = next(n for n in ast.walk(tree) if isinstance(n, ast.ClassDef) and n.name == "ForeignLangGuard")
    fns = {f.name: f for f in cls.body if isinstance(f, ast.FunctionDef)}
    for name, needle in (("keep_overflow", "self._overflow.append"), ("take_overflow", "self._overflow = ")):
        withs = [w for w in ast.walk(fns[name]) if isinstance(w, ast.With)
                 and "_pending_lock" in ast.unparse(w.items[0].context_expr)]
        assert len(withs) == 1
        inside = "\n".join(ast.unparse(s) for s in withs[0].body)
        whole = ast.unparse(fns[name])
        assert needle.split(" = ")[0] in inside and whole.count(needle.split(" = ")[0]) >= 1
    keep_with = next(w for w in ast.walk(fns["keep_overflow"]) if isinstance(w, ast.With))
    assert "overflow_kept" not in ast.unparse(keep_with)
    assert "self.tail_only" in ast.unparse(keep_with) and "self.foreign_mode()" in ast.unparse(keep_with)


def test_p5_thread_map_static():
    """keep_overflow：切片工作執行緒 (meeting_minutes 的 asyncio.to_thread(speech_to_text_live, …) → _speech_to_text_live)；
    backfill_overflow：wait_for_tail／shutdown 之後另一個 to_thread；take_overflow：backfill 裡和外層 finally (事件迴圈)。"""
    vp_src = (T.CD / "voice_pipeline.py").read_text(encoding="utf-8")
    body = vp_src[vp_src.index("def _speech_to_text_live("):vp_src.index("def pick_usb_source(")]
    assert body.count("keep_overflow") == 1 and "take_overflow" not in body
    assert '"keep_overflow"' not in vp_src[vp_src.index("def backfill_overflow("):vp_src.index("def whisper_probe_npu(")]
    mm = T.MM_SRC
    assert mm.count("take_overflow()") == 1 and "keep_overflow" not in mm
    i_stt = mm.index("seg_text = await asyncio.to_thread(\n                                        speech_to_text_live")
    assert i_stt < mm.index("await asyncio.to_thread(backfill_overflow, lang_guard")


class _PauseClock:
    """guard 的時鐘：第 n 次呼叫時停住 (keep_overflow 在鎖裡呼叫 self._memory.clock())。"""

    def __init__(self, at):
        self.n, self.at = 0, at
        self.inside, self.go = threading.Event(), threading.Event()

    def __call__(self):
        self.n += 1
        if self.n == self.at:
            self.inside.set()
            assert self.go.wait(WAIT)
        return 0.0


@pytest.mark.parametrize("lang", L3)
def test_p5_take_waits_for_keep_in_lock(m, lang):
    """切片執行緒在 keep_overflow 的鎖裡 (呼叫時鐘時停住)，另一個執行緒 take_overflow (錄完／finally)：要等 keep 記完一起取走，
    不會漏片、不會留一片到下一場。"""
    g = m.g
    clk = _PauseClock(at=1)
    guard = g.ForeignLangGuard(clock=clk)
    guard._deferred_total = g.EARLY_DEFER_MAX
    lg = HEAD_SV[lang][0]
    out_keep, out_take = [], []
    tk = threading.Thread(target=lambda: out_keep.append(guard.keep_overflow(np.zeros(4), lg, "x", {})))
    tk.start()
    assert clk.inside.wait(WAIT)
    tt = threading.Thread(target=lambda: out_take.append(guard.take_overflow()))
    tt.start()
    tt.join(0.2)
    blocked = tt.is_alive()
    clk.go.set()
    tk.join(WAIT)
    tt.join(WAIT)
    assert not tk.is_alive() and not tt.is_alive()
    assert blocked and out_keep == [True] and len(out_take[0]) == 1 and guard._overflow == []


@pytest.mark.parametrize("lang", L3)
def test_p5_tail_only_then_take_then_keep_refused(m, lang):
    """finally 的順序 (tail_only＝True → take_pending → take_overflow) 之後，晚到的切片 keep_overflow 一定拒收 → _overflow 留空。"""
    g = m.g
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    guard._deferred_total = g.EARLY_DEFER_MAX
    lg = HEAD_SV[lang][0]
    assert guard.keep_overflow(np.zeros(4), lg, "x", {})
    guard.tail_only = True
    assert len(guard.take_overflow()) == 1
    assert not guard.keep_overflow(np.zeros(4), lg, "x", {}) and guard._overflow == []


@pytest.mark.parametrize("lang", L3)
def test_p5_lock_never_reentered_whole_meeting(m, monkeypatch, lang):
    """整場 (切片＋錄完補比對) 把 _pending_lock 換成會檢查重入的鎖：keep／take／defer 沒有一次在持鎖時再拿鎖。"""
    kinds = _foreign_kinds(lang, n_head=11, noise_at=(7,))
    run = _run(m, monkeypatch, kinds, end=False)

    class Check:
        def __init__(self):
            self._l, self.held, self.n = threading.Lock(), False, 0

        def __enter__(self):
            assert not self.held, "重入"
            self._l.acquire()
            self.held = True
            self.n += 1

        def __exit__(self, *a):
            self.held = False
            self._l.release()
    run.guard._pending_lock = Check()
    _end(m, run)
    assert run.guard._pending_lock.n >= 1 and run.kept == [6, 7, 8, 9]


# =====================================================================================================================
# 請看 6：上限與記憶體 (隨機模型)
# =====================================================================================================================

# 開頭「連續標 ja／ko 的片數」(到第一片標 en／yue 觸發比對為止) 用幾何分布模型：每片繼續標 ja／ko 的機率 p。
# p 是假設 (Mac 沒有真實資料)：馬來文藍牙 0.87 (照 .228 v36 三場約 6、7、7 片的平均反推)、外語被標 ko 0.70、外語被標 ja 0.50、
# 英文會議被標 ko 0.30。日／韓文會議錄完不是外語會議，留的片一律丟，漏片不適用。
P_GROUPS = {"ms_bt_ko": 0.87, "ko_head": 0.70, "ja_head": 0.50, "en_as_ko": 0.30}


def _run_len(rng, p, cap=40):
    n = 0
    while n < cap and rng.random() < p:
        n += 1
    return n


def _leak(n, early, over):
    return max(0, n - early - over)


def test_p6_random_run_length_distribution(m, capsys):
    """SEED_RUN、每組 N_RUN 場：開頭連續標 ja／ko 片數的分布，OVERFLOW_MAX＝0／4／6 時漏幾場、漏幾片 (印出來給報告)。
    記憶體只算片數×每片 608,000 bytes (19 s × 16 kHz × float32 的一半；PC 註解的數字)，不配置陣列。"""
    g = m.g
    rng = random.Random(SEED_RUN)
    rows = {}
    for name, p in P_GROUPS.items():
        lens = [_run_len(rng, p) for _ in range(N_RUN)]
        row = {"p": p, "mean": round(sum(lens) / N_RUN, 2), "p90": sorted(lens)[int(0.9 * N_RUN)], "max": max(lens),
               "ge7": sum(n >= 7 for n in lens)}
        for over in (0, 4, 6):
            lk = [_leak(n, g.EARLY_DEFER_MAX, over) for n in lens]
            row[f"leak_meet_{over}"] = sum(x > 0 for x in lk)
            row[f"leak_slices_{over}"] = sum(lk)
        row["mem_max_bytes"] = min(max(lens) - g.EARLY_DEFER_MAX, g.OVERFLOW_MAX) * 608000 if max(lens) > g.EARLY_DEFER_MAX else 0
        rows[name] = row
    with capsys.disabled():
        print("\n[P236 r6] " + json.dumps(rows, ensure_ascii=False))
    for row in rows.values():
        assert row["leak_meet_6"] <= row["leak_meet_4"] <= row["leak_meet_0"]
        assert row["mem_max_bytes"] <= g.OVERFLOW_MAX * 608000
    assert g.OVERFLOW_MAX == 4 and g.EARLY_DEFER_MAX == 6


@pytest.mark.parametrize("lang", L3)
def test_p6_real_flow_leak_matches_formula(m, monkeypatch, lang):
    """SEED_CHECK、每組 N_CHECK 場：開頭 n 片標 ja／ko (n 照模型抽，上限 15；片長 6 s → 多記的片不會過 TTL)，接觸發片：
    錄完還留亂碼的片數＝max(0, n−EARLY_DEFER_MAX−OVERFLOW_MAX) (真的切片流程)。"""
    g = m.g
    rng = random.Random(SEED_CHECK + L3.index(lang))
    p = {"ja": P_GROUPS["ja_head"], "ko": P_GROUPS["ms_bt_ko"], "en": P_GROUPS["en_as_ko"]}[lang]
    for _ in range(N_CHECK):
        n = min(15, _run_len(rng, p))
        kinds = [f"o_h{i}_{lang}" for i in range(n)] + ["o_trig_en" if lang == "en" else "o_trig_ms", "o_ms"]
        run = _run(m, monkeypatch, kinds)
        junk = sum(_is_junk(s) for s in run.segs)
        assert junk == _leak(n, g.EARLY_DEFER_MAX, g.OVERFLOW_MAX), (n, run.segs)
        assert run.guard._overflow == []


def test_p6_overflow_max_env_parsing(monkeypatch):
    """PI5_SV_OVERFLOW_MAX：0＝不留、上限 6、負數當 0、不是數字＝4 (另載一份模組，不動 sys.modules)。"""
    want = {"0": 0, "3": 3, "9": 6, "-2": 0, "abc": 4, "4": 4}
    for raw, exp in want.items():
        monkeypatch.setenv("PI5_SV_OVERFLOW_MAX", raw)
        spec = importlib.util.spec_from_file_location(f"sv_lang_guard_p236_env_{abs(hash(raw))}", str(T.CD / "sv_lang_guard.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        assert mod.OVERFLOW_MAX == exp, raw


@pytest.mark.parametrize("lang", L3)
def test_p6_guard_released_after_meeting_holds_no_audio(m, monkeypatch, lang):
    """P230 R11：錄音中翻譯的閉包抓著 guard 到下一場；錄完 backfill 取走、finally 再取一次 → guard 上沒有音訊。"""
    kinds = _foreign_kinds(lang, n_head=12)
    run = _run(m, monkeypatch, kinds)
    ns = {"job_guard": run.guard, "self": types.SimpleNamespace(_lang_guard=None), "_GUARD_HOLD_SEQ": [0],
          "threading": types.SimpleNamespace(Thread=lambda **k: types.SimpleNamespace(start=lambda: None)),
          "_reset_lang_guard_hold": lambda *a: None}
    exec(_finally_guard_code(), ns)
    assert run.guard._overflow == [] and run.guard._pending == []
    assert all("audio" not in o for o in run.outs)


# =====================================================================================================================
# 請看 7：harness 和 OVERFLOW_MAX＝0
# =====================================================================================================================

def test_p7_p233_save_block_starts_after_backfill():
    """P233 的 _save_block 從 n_gap 開始抽 → 不含 backfill_overflow (P233 的測試抓不到拿掉／搬走 backfill)；這個檔的 _end_block 含。"""
    import test_review_sv_foreign_start_rereview_p233 as Q
    assert "backfill_overflow" not in Q._save_block()
    src, kinds = _end_block()
    assert "backfill_overflow" in src and kinds.count("backfill") == 1


@pytest.mark.parametrize("lang", L3)
@pytest.mark.parametrize("case", ["foreign7", "foreign11_noise", "supported", "late_foreign", "fail"])
def test_p7_env0_equals_pre(m, monkeypatch, lang, case):
    """PI5_SV_OVERFLOW_MAX=0 (另載的模組) 和提案前 (沒有 keep_overflow／take_overflow) 逐項相同：即時稿、存檔 wtext／use、
    高精度稿選片、Whisper 呼叫 (片號順序)、錄完外語模式。"""
    kinds = {"foreign7": _foreign_kinds(lang),
             "foreign11_noise": _foreign_kinds(lang, n_head=11, noise_at=(6, 9)),
             "supported": [f"o_real_{lang}"] * 12,
             "late_foreign": [f"o_real_{lang}"] * 6 + [f"o_tr_{lang}"] * 4 + [f"o_real_{lang}"] * 8 + ["o_de"] * 6,
             "fail": [f"o_h{i}_{lang}" for i in range(6)] + [f"o_f6_{lang}"] + ["o_trig_ms", "o_ms"]}[case]
    pre = _run(m, monkeypatch, kinds, variant="pre")
    env0 = _run(m, monkeypatch, kinds, variant="env0")
    assert _summary(env0) == _summary(pre)
    assert env0.kept == [] and env0.guard._overflow == []
    assert [o.get("probe_deferred") for o in env0.outs] == [o.get("probe_deferred") for o in pre.outs]


@pytest.mark.parametrize("lang", L3)
def test_p7_keep_overflow_contract_direct(m, lang):
    """keep_overflow 的 docstring 條件 (直接呼叫)：記片名額沒滿 → 不留 (產品流程裡名額沒滿時 wants_early_defer 先收，
    走不到 keep_overflow；這條釘住函式自己的條件)。名額滿了：ja／ko 留、en／yue／zh 不留；tail_only、外語會議、ENABLED 關都不留。"""
    g = m.g
    lg = HEAD_SV[lang][0]
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    for k in range(g.EARLY_DEFER_MAX):
        guard._deferred_total = k
        assert not guard.keep_overflow(np.zeros(4), lg, "x", {})
    guard._deferred_total = g.EARLY_DEFER_MAX
    for other in ("<|en|>", "<|yue|>", "<|zh|>"):
        assert not guard.keep_overflow(np.zeros(4), other, "x", {})
    out = {}
    assert guard.keep_overflow(np.zeros(4), lg, "x", out) and out == {"overflow_kept": True}
    assert [it["lang"] for it in guard._overflow] == [lg]


@pytest.mark.parametrize("lang", L3)
def test_p7_only_ja_ko_slices_kept_in_flow(m, monkeypatch, lang):
    """名額滿後，不叫 Whisper 的 zh 片 (外語模式前不比對) 和英文會議 ok 多數時跳過比對的 en 片都不留 (keep_overflow 只收 ja／ko)。"""
    head = [f"o_h{i}_{lang}" for i in range(6)]
    kinds = head + ["zh"] * 3 + [f"o_h6_{lang}"] + ["o_trig_en" if lang == "en" else "o_trig_ms", "o_ms"]
    run = _run(m, monkeypatch, kinds)
    assert run.kept == [9] and run.fakes.whisper_calls[run.n_live:] == [9]
    sup = _run(m, monkeypatch, ["o_real_en"] * 12 + [f"o_h{i}_{lang}" for i in range(7)])
    assert all(sup.outs[i].get("overflow_kept") is None for i in range(12))


def test_p7_probe_now_ja_ko_implies_foreign_mode(m, monkeypatch):
    """突變 V1 (probe_now 為 True 也呼叫 keep_overflow) 是等價的理由：標 ja／ko 的片 should_probe 為 True 時一定已是外語模式
    (ja／ko 不在 PROBE_LANGS)，keep_overflow 會拒收。SEED_CHECK+10、120 場隨機切片序列，每片記 should_probe 當下的狀態。"""
    g = m.g
    rng = random.Random(SEED_CHECK + 10)
    pool = ([f"o_h{i}_{L}" for i in range(4) for L in L3] + [f"o_n{i}_ko" for i in range(3)] + ["o_trig_ms", "o_trig_en", "o_ms", "o_de",
            "zh", "o_zh_ko", "o_real_ja", "o_real_ko", "o_real_en", "o_tr_ja", "o_f0_ko"])
    seen = 0
    for _ in range(120):
        kinds = [rng.choice(pool) for _ in range(rng.randint(8, 24))]
        log = []
        orig = g.ForeignLangGuard.should_probe

        def spy(self, sv_lang, _orig=orig, _log=log):
            r = _orig(self, sv_lang)
            _log.append((sv_lang, r, self.foreign_mode()))
            return r
        with monkeypatch.context() as mp:
            mp.setattr(g.ForeignLangGuard, "should_probe", spy)
            _run(m, monkeypatch, kinds)
        for lg, r, fm in log:
            if r and lg in g.EARLY_DEFER_LANGS:
                seen += 1
                assert fm
    assert seen > 0
