# -*- coding: utf-8 -*-
"""P248 (agy@mac，2026-12-23)：整合複審「⑦⑧⑨⑩⑪＋① 依語系引擎＋②b P145 方案 b＋③ 台／臺」試併分支的重現測試。只報不修。

審查對象：git diff 5ba1916 177b6c1 (0053～0068；177b6c1＝77c1328＋PC 0068，tree e38619d＝PC 6bdc8b5)。
報告：~/wrk_herdr_agy/mac_reports/P248-localnote-all-1223-integration.md。
這個檔只在試併分支上跑：沒有 asr_language.SV_LANG_ENGINE、sv_lang_guard 沒有 ZH_YUE_SKIP_WINDOW、
refine_transcript 沒有 refine_combo_problem、或 transcript_polish 沒有 restore_glossary_tai 就整檔 skip。

做法：
- 沿用 P228／P232／P236／P240 的 harness (test_review_sv_early_p228 的 m fixture 與假 sv_worker／stt_worker、
  test_review_stack_7_8_9_10_p240._run_timed＝meeting_minutes 切片迴圈與錄完收尾原始碼＋假時鐘)。只 import、不改。
- 請看 1：從 meeting_minutes.py 的 _pipeline_worker 用 ast 取出開錄時決定引擎／建 guard／卸 LLM／掛 ⑩ 回呼／錄音中翻譯的運算式
  (live_expected、lang_guard、check_engine_ok、decide_live_engine、開錄的 if、alt_llm_resident)，配假的「這台裝了什麼」求值。
  「① 之前」＝monkeypatch.setattr(asr_language, "SV_LANG_ENGINE", {})。
- 請看 2：錄完收尾的先後用原始碼位置 (ast 行號) 排；資料來源用 _run_timed 跑外語會議 (名額外、底噪片、⑨ 短拉丁字)，
  看存檔 (高精度稿讀的 .live_asr.json) 裡有沒有 ⑧ 補比對與 ⑦ 插回的結果。②b 改回錄音時語系用 P222 的 _run_refine 同樣的假 transcribe。
- 請看 3：⑪／⑨ 判斷用的函式對「臺→台」不變；③ 詞彙寫回 (transcript_polish.restore_glossary_tai) 對 ⑦ 插回／⑨ 換進的外語文字不動。
  ③ 自己的新碼 (8e6c2a0) 跨詞誤換寫成 strict xfail，候選修正 (_candidate_restore) 另有正向測試。
- 請看 4：0068 合併後 P222 檔的內容 (只讀文字)；B-1 補韓文的正向斷言 (網頁 renderLiveAsr 用 node 跑，寫成 tmp_path 的 .js 檔，不用 -e)。
- 請看 5：開關全關 (EARLY_DEFER_MAX=2、OVERFLOW_MAX=0、ZH_YUE_SKIP=False、⑩ 用 pre) 的隨機場次 (SEED 2482，120 場)：
  把 ① 的表清空、③ 的「臺→台」拿掉，欄位與時序逐場相同 (①③ 不碰即時稿比對)；跨 commit 的逐場比對 (對 90d1718) 在 Mac 腳本做，見報告。
- 中日韓英：每一項都有；外語會議用馬來／西／法／阿拉伯對照。阿拉伯文用 \\u 跳脫 (AR_W)。
- 字元：檔案是 UTF-8。漢字、假名、諺文直接寫；沒有全形空白 (U+3000)、零寬字元、半形片假名、Jamo、全形拉丁字母；阿拉伯文只用 \\u 跳脫。
- 測試執行時不呼叫 git，不讀真的錄音／紀要／逐字稿；人名用「王經理」「Encik Wang」這類假名。時間一律假時鐘，不 sleep。
未在 Windows／Pi 驗證；未用真實資料驗證 (只用自己造的切片文字)；Mac 沒有 OpenCC、Qwen3-ASR (有 Qwen 的路用 monkeypatch 假裝)。
"""
import ast
import importlib
import itertools
import os
import random
import re
import shutil
import sys
import textwrap
import types

import pytest

import test_review_sv_early_p228 as T

_PREP = (re.search(r"^SV_LANG_ENGINE\s*=", (T.CD / "asr_language.py").read_text(encoding="utf-8"), re.M)
         and "ZH_YUE_SKIP_WINDOW = " in T.GUARD_SRC
         and "def refine_combo_problem(" in (T.CD / "refine_transcript.py").read_text(encoding="utf-8")
         and "def restore_glossary_tai(" in (T.CD / "transcript_polish.py").read_text(encoding="utf-8"))
if not _PREP:
    pytest.skip("這檔只審 ⑦⑧⑨⑩⑪＋①②b③ 的試併分支", allow_module_level=True)

import test_review_proposals_p222 as PB  # noqa: E402
import test_review_stack_7_8_9_10_p240 as R  # noqa: E402
from test_review_sv_early_p228 import m  # noqa: E402,F401  (module fixture)

ROOT = T.ROOT
MM_SRC = T.MM_SRC
MAIN_SRC = (T.CD / "main.py").read_text(encoding="utf-8")
VP_SRC = (T.CD / "voice_pipeline.py").read_text(encoding="utf-8")
RT_SRC = (T.CD / "refine_transcript.py").read_text(encoding="utf-8")
NEU, UNK = T.NEU, T.UNK

AR_W = ("\u0633\u0646\u0646\u0627\u0642\u0634 \u062c\u062f\u0648\u0644 \u0627\u0644\u062a\u062f\u0631\u064a\u0628 "
        "\u0627\u0644\u0623\u0633\u0628\u0648\u0639 \u0627\u0644\u0642\u0627\u062f\u0645.")   # 阿拉伯文「下週討論培訓時程。」
W = {"ms": R.MS_W, "es": R.ES_W, "fr": R.FR_W, "ar": AR_W, "en": "We will discuss the training schedule for the sales team."}
FOREIGN = ["ms", "es", "fr", "ar"]
L4 = ["zh", "ja", "ko", "en"]
EXTRA = {
    "zy": ("<|yue|>", "已经加装8只警示灯，并在9月10日前完成全员复训。", "已經加裝8隻警示燈，並在9月10日前完成全員複訓。", NEU),
    "zy_tai": ("<|yue|>", "王经理下周去台中出差。", "王經理下週去臺中出差。", NEU),       # 國語被標 yue，含台／臺
    "zh_tai": ("<|zh|>", "臺北分公司下週交報告", None, NEU),                              # 中文 (SenseVoice 輸出已轉繁的樣子)
    "yue_c": ("<|yue|>", "我哋今日開會講吓培訓嘅安排。", "我們今天開會講一下培訓的安排。", NEU),
    "h_ko_ar": ("<|ko|>", T.KO_JUNK, AR_W, NEU),
    "h_ja_ar": ("<|ja|>", T.JA_JUNK, AR_W, NEU),
    "t_ar": ("<|en|>", T.EN_JUNK, AR_W, NEU),
    "q9_ja": ("<|ja|>", T.JA_JUNK, "Merci beaucoup.", NEU),     # ⑨：假名亂碼配短拉丁字
    "q9_ko": ("<|ko|>", T.KO_JUNK, "Gracias amigo.", NEU),            # ⑨：諺文亂碼配短拉丁字
    "nz_ko": ("<|ko|>", "본.", None, UNK),
    "nz_ja": ("<|ja|>", "あ。", None, UNK),
    "nz_en": ("<|en|>", "Oh.", None, UNK),
    **{f"nz_{F}": ("<|ko|>", "본.", W[F], UNK) for F in FOREIGN},          # 底噪片，Whisper 寫外語 (⑦ 錄完插回)
}


@pytest.fixture(autouse=True)
def _kinds8(monkeypatch):
    for k, v in EXTRA.items():
        monkeypatch.setitem(R.X, k, v)


# =====================================================================================================================
# 請看 1：① × ⑩⑪ — 開錄時的決定 (meeting_minutes._pipeline_worker 原始碼取出來求值)
# =====================================================================================================================

def _al():
    return importlib.import_module("asr_language")


def _fn_nodes():
    return T._pipeline_fn()


def _expr(node):
    return ast.get_source_segment(MM_SRC, node)


def _start_exprs():
    """回 {名稱: 運算式原始碼}。找不到任何一個就失敗 (接線改了要重看)。"""
    fn = _fn_nodes()
    got = {}
    for n in ast.walk(fn):
        if isinstance(n, ast.Assign) and len(n.targets) == 1:
            t = n.targets[0]
            if isinstance(t, ast.Name) and t.id in ("live_expected", "lang_guard") and t.id not in got:
                got[t.id] = _expr(n.value)
            if (isinstance(t, ast.Subscript) and isinstance(t.value, ast.Name) and t.value.id == "engine_ok"
                    and isinstance(t.slice, ast.Constant)):
                got["ok_" + t.slice.value] = _expr(n.value)
            if isinstance(t, ast.Name) and t.id == "live_engine" and isinstance(n.value, ast.Call) \
                    and getattr(n.value.func, "id", "") == "live_asr_engine":
                got["live_engine"] = _expr(n.value)
        if isinstance(n, ast.FunctionDef) and n.name == "decide_live_engine":
            for s in ast.walk(n):
                if isinstance(s, ast.If) and "_ensure_npu_for_whisper()" in ast.unparse(s.body[0]):
                    got["rel_decide"] = _expr(s.test)
        if isinstance(n, ast.If):
            src = ast.unparse(n.test)
            if "live_uses_npu(live_expected)" in src:
                got["rel_start"] = _expr(n.test)
            if src == "lang_guard is not None and LANG_GUARD_LAZY_NPU":
                got["lazy_cb"] = _expr(n.test)
        if isinstance(n, ast.keyword) and n.arg == "alt_llm_resident" and isinstance(n.value, ast.Lambda):
            got["tr_resident"] = _expr(n.value.body)
    need = {"live_expected", "lang_guard", "ok_sv", "ok_qwen", "live_engine", "rel_decide", "rel_start", "lazy_cb", "tr_resident"}
    assert need <= set(got), need - set(got)
    return got


SRCS = {"usb": "alsa_input.usb-GS3", "bt": "bluez_input.AA_BB", "null": "null_sink.monitor"}


def _plan(m, lang, qwen, lazy, pref="sensevoice", sv_inst=True, src="usb"):
    """一場錄音開錄時的決定 (照 meeting_minutes 原始碼求值)。回 dict：
    guard 建不建、實際即時引擎、開錄就卸 LLM、引擎決定時才卸 LLM、掛 ⑩ 回呼、⑪ 會不會判斷、錄音中翻譯 (輪流模式) 開錄時／引擎決定後可不可以。"""
    ex = _start_exprs()
    al, vp = _al(), m.vp
    ns = {"live_engine_for": al.live_engine_for, "live_asr_pref": pref, "asr_lang": lang,
          "ForeignLangGuard": lambda: "G", "live_asr_engine": vp.live_asr_engine, "live_uses_npu": vp.live_uses_npu,
          "rec_stats": {"source": SRCS[src]}, "LANG_GUARD_LAZY_NPU": lazy, "llm_released": [False],
          "refine_transcript": types.SimpleNamespace(check_available=lambda: None if sv_inst else "沒裝"),
          "qwen_worker": types.SimpleNamespace(is_qwen=lambda e: e in ("qwen06", "qwen17"),
                                               check_available=lambda e: None if qwen else "沒裝 (P248 假)")}
    ns["live_expected"] = eval(ex["live_expected"], ns)
    guard = eval(ex["lang_guard"], ns)
    ns["lang_guard"] = guard
    ns["ok"] = {"sv": eval(ex["ok_sv"], ns), "qwen": eval(ex["ok_qwen"], ns)}
    rel_start = bool(eval(ex["rel_start"], ns))
    ns["llm_released"] = [rel_start]
    tr_start = bool(eval(ex["tr_resident"], ns))
    eng = eval(ex["live_engine"], ns)
    ns["live_engine"] = eng
    rel_decide = bool(eval(ex["rel_decide"], ns))
    ns["llm_released"] = [rel_start or rel_decide]
    tr_after = bool(eval(ex["tr_resident"], ns))
    return {"guard": guard is not None, "engine": eng, "rel_start": rel_start, "rel_decide": rel_decide,
            "lazy_cb": bool(eval(ex["lazy_cb"], ns)), "zh_yue": guard is not None and eng == "sensevoice",
            "tr_start": tr_start, "tr_after": tr_after, "expected": ns["live_expected"]}


def _want(lang, qwen, lazy):
    """我照 ① 的 docstring 與 ⑩⑪ 的設計自己寫的期望 (不經產品程式)。"""
    guard = lang == "auto"
    if lang in ("ko", "fr", "es", "ar"):
        eng = "qwen06" if qwen else "whisper"
    else:
        eng = "sensevoice"
    return {"guard": guard, "engine": eng, "rel_start": guard and not lazy, "rel_decide": eng == "whisper",
            "lazy_cb": guard and lazy, "zh_yue": guard}


LANG8 = ["auto", "zh", "ja", "en", "ko", "fr", "es", "ar"]


@pytest.mark.parametrize("lang", LANG8)
def test_s1_record_start_matrix(m, lang):
    """請看 1 的表：語系 × 有／沒有 Qwen × ⑩ 開／關 (選 SenseVoice、USB 收音)。auto 照舊建 guard (① 不改)；
    固定 ko／fr／es／ar 不建 guard、沒有 ⑩ 回呼、沒有 ⑪；沒裝 Qwen 退回 Whisper 時在引擎決定那一刻卸 LLM (decide_live_engine)。"""
    for qwen, lazy in itertools.product((True, False), (True, False)):
        p = _plan(m, lang, qwen, lazy)
        got = {k: p[k] for k in ("guard", "engine", "rel_start", "rel_decide", "lazy_cb", "zh_yue")}
        assert got == _want(lang, qwen, lazy), (lang, qwen, lazy, got)


@pytest.mark.parametrize("lang", ["ko", "fr", "es", "ar"])
def test_s1_no_qwen_fallback_vs_before(m, monkeypatch, lang):
    """沒裝 Qwen 退回 Whisper (輪流模式)：① 之前 fr／es／ar 是 live_expected=whisper → 開錄就卸 LLM、錄音中翻譯一開始就不開；
    ① 之後 live_expected=qwen06 → 開錄不卸，收音來源確定 (decide_live_engine，錄音迴圈每 0.5 s) 才卸，錄音中翻譯開錄時可以、
    引擎決定後不行 (會先開再停)。韓文 ① 之前是 SenseVoice (整場可翻譯、LLM 不卸)。⑩ 開或關都一樣 (不建 guard)。"""
    new = _plan(m, lang, qwen=False, lazy=True)
    with monkeypatch.context() as mp:
        mp.setattr(_al(), "SV_LANG_ENGINE", {})
        old = _plan(m, lang, qwen=False, lazy=True)
    assert (new["engine"], new["rel_start"], new["rel_decide"], new["tr_start"], new["tr_after"]) == \
        ("whisper", False, True, True, False)
    if lang == "ko":
        assert (old["engine"], old["rel_start"], old["rel_decide"], old["tr_start"], old["tr_after"]) == \
            ("sensevoice", False, False, True, True)
    else:
        assert (old["engine"], old["rel_start"], old["rel_decide"], old["tr_start"], old["tr_after"]) == \
            ("whisper", True, True, False, False)
    assert not new["guard"] and not old["guard"]


@pytest.mark.parametrize("src", ["usb", "bt", "null"])
def test_s1_auto_unchanged_by_engine_table(m, monkeypatch, src):
    """語系 auto：① 的表清空前後，每種收音、有／沒有 Qwen、有／沒有 SenseVoice、⑩ 開／關，開錄的決定逐項相同 (① 不碰 auto)。"""
    for qwen, sv, lazy in itertools.product((True, False), repeat=3):
        new = _plan(m, "auto", qwen, lazy, sv_inst=sv, src=src)
        with monkeypatch.context() as mp:
            mp.setattr(_al(), "SV_LANG_ENGINE", {})
            old = _plan(m, "auto", qwen, lazy, sv_inst=sv, src=src)
        assert new == old, (src, qwen, sv, lazy)
        assert new["guard"]


def test_s1_settings_read_once_and_guard_per_meeting():
    """錄音中途改語系／引擎：API (POST /api/config/asr_language、/live_asr) 錄音中照樣收 (沒有錄音中檢查)。
    但 _pipeline_worker 開錄時各讀一次 (load_asr_language／load_live_asr_preference)，guard 每場在 _pipeline_worker 裡新建，
    外層 finally 放掉 self._lang_guard；高精度稿自己的 guard 每次 refine 新建 → 這場的設定不變、guard 狀態不會留到下一場。"""
    fn_src = ast.get_source_segment(MM_SRC, _fn_nodes())
    assert fn_src.count("load_asr_language()") == 1 and fn_src.count("load_live_asr_preference()") == 1
    assert fn_src.count("ForeignLangGuard()") == 1
    assert "self._lang_guard = None" in fn_src
    assert MM_SRC.count("ForeignLangGuard()") == 1
    for api in ('@app.post("/api/config/asr_language"', '@app.post("/api/config/live_asr"'):
        i = MAIN_SRC.index(api)
        body = MAIN_SRC[i:MAIN_SRC.index("\n@app.", i + 10)]
        assert "recording" not in body and "409" not in body, api
    assert RT_SRC.count("ForeignLangGuard(clock=") == 1


def test_s1_guard_state_fresh_each_meeting(m):
    """第一場累積了 ⑪ 跳過、⑦ 記片的狀態，第二場新建的 guard 全部是初始值 (_recent_langs／_recent_skips／_deferred_total…)。"""
    g = m.g
    a = g.ForeignLangGuard(clock=lambda: 0.0)
    for _ in range(6):
        a.should_probe("<|zh|>")
    for _ in range(3):
        if a.should_probe("<|yue|>"):
            a.skip_mandarin_yue("<|yue|>", "已经加装8只警示灯。")
    a.defer(T.np.zeros(16000, dtype=T.np.float32), "<|ko|>", T.KO_JUNK, {}, early=True)
    assert a.zh_yue_skipped > 0 and a._deferred_total > 0 and any(a._recent_skips)
    b = g.ForeignLangGuard(clock=lambda: 0.0)
    assert (list(b._recent_langs), list(b._recent_skips), b._deferred_total, b._yue_skip_run, b.zh_yue_skipped,
            b._pending, b._overflow, b._foreign_on_times) == ([], [], 0, 0, 0, [], [], [])


def _pb_ns():
    """P222 檔 m fixture 的同一組模組 (asr_language／voice_pipeline／refine_transcript／qwen_worker／hailo_whisper.engine)：
    用 sys.modules 現有的 (P228 m fixture 已把 config 換成假的、code_dispatcher 放進 sys.path)。"""
    al = importlib.import_module("asr_language")
    vp = importlib.import_module("voice_pipeline")
    rt = importlib.import_module("refine_transcript")
    qw = importlib.import_module("qwen_worker")
    from hailo_whisper import engine as he
    return types.SimpleNamespace(al=al, vp=vp, rt=rt, qw=qw, he=he, data_dir=sys.modules["config"].DATA_DIR)


@pytest.fixture
def pb(m, monkeypatch):
    for k in list(os.environ):
        if k.startswith("PI5_"):
            monkeypatch.delenv(k, raising=False)
    return _pb_ns()


def _keeps_llm(pb, monkeypatch, lang, pref="sensevoice", qwen=True, sv=True):
    main = PB._main(monkeypatch, pb)
    with monkeypatch.context() as mp:
        mp.setattr(pb.al, "load_asr_language", lambda: lang)
        mp.setattr(pb.vp, "load_live_asr_preference", lambda: pref)
        mp.setattr(pb.qw, "check_available", lambda e: None if qwen else "沒裝")
        mp.setattr(pb.rt, "check_available", lambda: None if sv else "沒裝")
        mp.setattr(importlib.import_module("npu_share"), "npu_models", lambda: {"live_translate_engine": "llm"})
        return main._next_meeting_keeps_llm()


def test_s1_mid_recording_change_feeds_refresh(pb, monkeypatch):
    """提醒 (錄音中途改語系，⑩ P239 低2 的路)：輪流模式錄音中續命用 _next_meeting_keeps_llm()，讀的是「現在」的設定、不是這場的。
    語系自動的場次錄到一半改成固定語系 → True → 錄音中續命 (LLM 還在 NPU 才送；⑩ 還沒觸發時 LLM 還在)。
    ① 之前會變 True 的是 zh／ja／en／yue／ko (SenseVoice 固定)；① 之後裝了 Qwen 時 fr／es／ar 也會。"""
    i = MAIN_SRC.index('if pause == "recording":')
    assert "alt_llm_refresh_while_recording(_next_meeting_keeps_llm())" in MAIN_SRC[i:i + 300]
    langs = ["auto", "zh", "ja", "en", "yue", "ko", "fr", "es", "ms", "ar"]
    new = {lg: _keeps_llm(pb, monkeypatch, lg) for lg in langs}
    with monkeypatch.context() as mp:
        mp.setattr(pb.al, "SV_LANG_ENGINE", {})
        old = {lg: _keeps_llm(pb, monkeypatch, lg) for lg in langs}
    assert [lg for lg in langs if new[lg]] == ["zh", "ja", "en", "yue", "ko", "fr", "es", "ar"]
    assert [lg for lg in langs if old[lg]] == ["zh", "ja", "en", "yue", "ko"]
    noq = {lg: _keeps_llm(pb, monkeypatch, lg, qwen=False) for lg in langs}
    assert [lg for lg in langs if noq[lg]] == ["zh", "ja", "en", "yue"]   # 沒裝 Qwen：韓文退 Whisper，不續命


# =====================================================================================================================
# 請看 2：②b × ⑧⑦⑨ — 錄完的先後與高精度稿讀到的資料
# =====================================================================================================================

def _line(src, needle, start=0):
    i = src.index(needle, start)
    return src.count("\n", 0, i) + 1, i


def test_s2_end_order_static():
    """錄完 → ⑧ backfill_overflow → ⑦ insert_foreign_gaps → 存 .live_asr.json (save_live_asr) → 錄完補換 (retro，含 ⑨ 換字)
    → 逐字稿收尾 → (紀要只用 Hailo 時) on_transcript_ready 提早開始高精度稿／紀要做完 _auto_refine。高精度稿一定在 ⑧⑦ 寫回之後才讀存檔。"""
    fn = ast.get_source_segment(MM_SRC, _fn_nodes())
    off = MM_SRC.index(fn)
    seq = ["await asyncio.to_thread(backfill_overflow, lang_guard,", "n_gap = insert_foreign_gaps(lang_guard,",
           "refine_transcript.save_live_asr, raw_ogg, live_asr_slices", "n_retro = retro_foreign_segments(lang_guard,",
           "self._transcript_ready(job_id)"]
    pos = []
    for s in seq:
        _, i = _line(MM_SRC, s, off)
        pos.append(i)
    assert pos == sorted(pos), pos
    assert "minutes_manager.on_transcript_ready = _auto_refine_early" in MAIN_SRC
    # ②b 改回錄音時語系：用回的是 refine 一開始讀的存檔 (live_orig＝load_live_asr)，不是錄音中的記憶體
    i = RT_SRC.index("live_orig, whisper_live_orig = live, whisper_live")
    j = RT_SRC.index("live = load_live_asr(path, len(samples))")
    assert j < i and "live, whisper_live = live_orig, whisper_live_orig" in RT_SRC[i:i + 2500]


def test_s2_refine_never_uses_npu():
    """高精度稿不叫 Hailo Whisper (只用即時稿已存的 Whisper 文字)：⑧ 錄完補比對 (Whisper，stt_worker 還 hold 著) 和高精度稿不搶 NPU。"""
    assert "whisper_probe_npu" not in RT_SRC and "stt_worker" not in RT_SRC


@pytest.mark.parametrize("F", FOREIGN)
@pytest.mark.parametrize("L", ["ja", "ko"])
def test_s2_saved_slices_have_backfill_and_insert(m, monkeypatch, L, F):
    """外語會議 (開頭標 L 亂碼用完記片名額＋名額外 2 片＋⑨ 短拉丁字＋底噪片＋觸發)：錄完存檔時，⑧ 名額外的片已有 Whisper 文字、
    ⑦ 插回的底噪片標 use=whisper、⑨ 的片有 Whisper 文字 → 高精度稿 (refine 讀存檔) 看到的是補完的。"""
    h = f"h_{L}_{F}" if F != "ar" else f"h_{L}_ar"
    kinds = [h] * 6 + [h] * 2 + [f"q9_{L}", f"nz_{F}"] + ["t_" + F] * 4 + [f"q9_{L}", f"nz_{F}"]   # 名額外 4 片＝OVERFLOW_MAX
    run = R._run_timed(m, monkeypatch, kinds, "post", 13.0)
    saved = run.saved[0]
    assert run.fm_end
    kept = run.kept
    assert len(kept) == 4 and all(saved[i].get("wtext") == R.X[kinds[i]][2] for i in kept), [(i, kinds[i], saved[i].get("wtext")) for i in kept]
    nz = [i for i, k in enumerate(kinds) if k.startswith("nz_")]
    assert all(saved[i].get("use") == "whisper" and saved[i].get("wtext") == W[F] for i in nz), [saved[i] for i in nz]
    q9 = [i for i, k in enumerate(kinds) if k.startswith("q9_")]
    assert all(saved[i].get("wtext") in ("Merci beaucoup.", "Gracias amigo.") for i in q9), [(i, saved[i].get("wtext"), saved[i].get("use"), run.outs[i].get("wtext"), run.outs[i].get("overflow_kept"), i in run.fakes.whisper_calls) for i in q9]


@pytest.mark.parametrize("rec", ["auto", "zh", "ja", "ko", "en"])
@pytest.mark.parametrize("rlang", FOREIGN)
def test_s2_refine_reverts_and_reuses_saved(pb, monkeypatch, rec, rlang):
    """②b：高精度稿另外指定 SenseVoice 不支援的語系 (ms／es／fr／ar)、引擎 SenseVoice → 改回錄音時語系，沿用存檔的即時 SenseVoice 切片
    (live_slices 不是 None＝⑧⑦ 寫回後存的那份)。韓文錄音 (① 之後即時稿是 Qwen0.6B，沒有 SenseVoice 切片) 沿用不到，整份重新辨識。"""
    live_eng = "qwen06" if rec == "ko" else "sensevoice"
    seen = PB._run_refine(pb, monkeypatch, rec, live_eng, "sensevoice", rlang, True, True)
    out = seen["out"]
    assert seen["language"] == rec and out["asr_language"] == rec and out["asr_language_recorded"] == rec
    assert seen["engine"] == "sensevoice"
    assert (seen["live_slices"] is not None) == (rec != "ko")
    assert "改回錄音時的語系" in out.get("asr_engine_note", "")


# =====================================================================================================================
# 請看 3：③ 台／臺 × ⑪⑨⑦
# =====================================================================================================================

TAI_SENT = {
    "zh": ["王经理下周去台中出差。", "台湾大学的报告", "臺北分公司"],
    "ja": ["天王臺駅前集合。", "舞台の準備をします。"],
    "ko": ["등대 燈臺 앞에서 만나요", "台中 지점 보고서"],
    "en": ["Taipei office, 台北 branch", "We met at 臺大."],
}


def test_s3_zh_yue_reads_raw_sensevoice_text():
    """⑪ (skip_mandarin_yue) 與比對 (defer／decide／keep_overflow) 讀的是 SenseVoice 原文 (raw_text，簡體、沒經 to_taiwan_traditional)；
    ③ 的「臺→台」在 sv_worker 轉繁 (text) 那邊，碰不到。"""
    assert 'zh_yue_skip(res.get("lang", ""), res.get("raw_text", ""))' in VP_SRC
    sw = (T.CD / "sv_worker.py").read_text(encoding="utf-8")
    assert '"text": text, "raw_text": res.text' in sw


@pytest.mark.parametrize("lang", L4)
def test_s3_guard_predicates_invariant_under_tai(m, lang):
    """就算字串經過 ③ (臺→台)，⑪ 的 mandarin_like_yue、⑨ 的 short_latin_garbage／replace_ok、whisper_verdict 結果都不變
    (台、臺都算漢字；⑨ 只看拉丁字)。外語會議的 Whisper 文字 (馬來／西／法／阿) 也一起看。"""
    g = m.g
    fix = m.su._taiwan_usage_fixes
    for s in TAI_SENT[lang]:
        for t in (s, s.replace("台", "臺"), s.replace("臺", "台")):
            assert g.mandarin_like_yue(t) == g.mandarin_like_yue(fix(t)), t
            for sv_lang in ("<|zh|>", "<|yue|>", "<|ja|>", "<|ko|>", "<|en|>"):
                for w in [t, t + " " + W["fr"]] + [W[F] for F in FOREIGN] + ["Merci beaucoup."]:
                    assert g.whisper_verdict(sv_lang, t, w) == g.whisper_verdict(sv_lang, t, fix(w))
                    assert g.short_latin_garbage(sv_lang, t, w) == g.short_latin_garbage(sv_lang, fix(t), fix(w))
                    assert g.replace_ok(sv_lang, t, w) == g.replace_ok(sv_lang, fix(t), fix(w))


GLOSS = ["臺灣大學", "臺中", "臺北"]


@pytest.mark.parametrize("F", FOREIGN + ["en"])
def test_s3_restore_leaves_foreign_inserts(F):
    """③ 詞彙寫回 (紀要、LLM 潤稿) 不動 ⑦ 插回／⑨ 換進的外語文字 (詞彙只收中文字詞，外語句子裡沒有「台」)。"""
    import transcript_polish as tp
    for s in (W[F], "Merci beaucoup.", "Gracias amigo.", "Encik Wang akan ke Taichung."):
        assert tp.restore_glossary_tai(s, GLOSS) == s
    para = "王經理：台中分公司下週交報告。\n" + W[F] + "\n臺北也一樣。"
    assert tp.restore_glossary_tai(para, GLOSS) == "王經理：臺中分公司下週交報告。\n" + W[F] + "\n臺北也一樣。"


def test_s3_restore_order_after_post_process():
    """紀要：post_process_minutes → restore_tai → 外語條目翻英文 → localize (meeting_minutes 兩處)；潤稿：每段修正後寫回。"""
    for anchor in ("raw_markdown = post_process_minutes(raw_markdown, transcript)\n",
                   "raw_markdown = post_process_minutes(await self._generate_summary_llm(transcript, job_id=job_id), transcript)\n"):
        i = MM_SRC.index(anchor) + len(anchor)
        nxt = MM_SRC[i:i + 200].lstrip()
        assert nxt.startswith("raw_markdown = restore_glossary_tai(raw_markdown)"), nxt[:80]
    tp_src = (T.CD / "transcript_polish.py").read_text(encoding="utf-8")
    assert "new_chunk = restore_glossary_tai(new_chunk, terms)" in tp_src


_TAI_WORDS = ("平台", "舞台", "櫃台", "後台", "電台", "陽台", "講台", "月台", "吧台", "前台", "擂台", "天台", "窗台", "燈台")


def _candidate_restore(text, terms):
    """候選修正 (只在這個檔裡)：比對到的「台」和前一個字是常見的「…台」詞 (平台、舞台、櫃台…) 時不寫回 (跨詞誤換)。
    日文照 PC 的設計 (tests/test_tai_glossary_restore.py：日文裡也只換詞彙那個詞) 不另外跳過。"""
    if not text:
        return text or ""
    for term in terms:
        if "臺" not in term:
            continue
        variant = term.replace("臺", "台")
        out, i = [], 0
        while True:
            j = text.find(variant, i)
            if j < 0:
                out.append(text[i:])
                break
            k = variant.index("台")
            prev = text[j + k - 1:j + k + 1] if j + k > 0 else ""
            out.append(text[i:j])
            out.append(variant if prev in _TAI_WORDS else term)
            i = j + len(variant)
        text = "".join(out)
    return text


OVERMATCH = [
    ("zh", "在這個平台中可以看到報表", "在這個平台中可以看到報表"),
    ("zh2", "櫃台中午休息一小時", "櫃台中午休息一小時"),
    ("ja", "舞台中央に立ってください。", "舞台中央に立ってください。"),
]
LEGIT = [("去台中出差", "去臺中出差"), ("台灣大學的報告", "臺灣大學的報告"), ("台北和台中", "臺北和臺中"),
         ("王經理在台北。", "王經理在臺北。"), ("台中支店の会議です。我們在台中分公司開會", "臺中支店の会議です。我們在臺中分公司開會"),
         ("台風が来るので台中に集合します。", "台風が来るので臺中に集合します。")]


@pytest.mark.xfail(strict=True, reason="P248 低1：transcript_polish.restore_glossary_tai 用 str.replace 換子字串，"
                                       "詞彙「臺中」把「平台中」「櫃台中午」換成「平臺中」「櫃臺中午」，日文「舞台中央」也換成「舞臺中央」"
                                       "(PC 的設計是日文裡只換詞彙那個詞，這裡的「台中」不是那個詞)；紀要 (meeting_minutes:2430、:2536) 與 LLM 潤稿 (transcript_polish:801) 都會走到")
@pytest.mark.parametrize("text,want", [(t, w) for _, t, w in OVERMATCH], ids=[i for i, _, _ in OVERMATCH])
def test_s3_restore_overmatch(text, want):
    import transcript_polish as tp
    assert tp.restore_glossary_tai(text, GLOSS) == want


def test_s3_candidate_restore_fixes_and_keeps_legit():
    """候選修正：上面 3 句不誤換，正常要寫回的句子 (中文、中日夾雜、日文裡的詞彙本身) 照寫回；現行程式在 LEGIT 每句結果相同。"""
    import transcript_polish as tp
    for _, t, w in OVERMATCH:
        assert _candidate_restore(t, GLOSS) == w
    for t, w in LEGIT:
        assert _candidate_restore(t, GLOSS) == w, t
    for t, w in LEGIT:
        assert tp.restore_glossary_tai(t, GLOSS) == w


# =====================================================================================================================
# 請看 4：0067／0068 — P222 測試檔的合併
# =====================================================================================================================

P222_SRC = (ROOT / "tests" / "test_review_proposals_p222.py").read_text(encoding="utf-8")


def test_s4_p222_file_has_both_sides():
    """0068 之後 P222 檔同時有 ① 的 5 處 (韓→Qwen) 和 ②b 的 D 段改動；B-1 沒有 strict xfail、有「已修」註解。(0067 只有 ②b 那邊。)"""
    for s in ('"ko": "qwen06", "fr": "qwen06", "es": "qwen06", "ar": "qwen06", "ms": "whisper"}',
              "韓法西阿→Qwen0.6B (韓文 12-22 P235 中1 從 Whisper 改)", "沒裝 → Whisper。韓文同法西阿 (12-22 起)。",
              '"韓法西阿 → Qwen3-ASR-0.6B" in text', 'rec_lang="ko", live_eng="qwen06"',
              "# P222 D-1：12-19 localnote@pc 已修", 'assert code == 400 and "language 必須是" in detail',
              "def save_after_other(engine=None, language=None, check=False):"):
        assert s in P222_SRC, s
    i = P222_SRC.index("def test_b_ui_note_does_not_call_fallback_better(")
    head = P222_SRC[max(0, i - 400):i]
    assert "# P222 B-1：12-19 localnote@pc 已修" in head and "@pytest.mark.xfail" not in head.split("\n\n")[-1]
    assert "xfail(strict=True" not in P222_SRC


def _ui_cases(pb, monkeypatch, langs, q06, q17=False):
    main = PB._main(monkeypatch, pb)
    return [{"cfg": PB.make_cfg(pb, monkeypatch, main, "sensevoice", True, q06, q17, True), "lang": lang} for lang in langs]


@pytest.mark.skipif(shutil.which("node") is None, reason="沒有 node")
def test_s4_b1_positive_including_korean(pb, monkeypatch, tmp_path):
    """B-1 拿掉 strict xfail 後的正向斷言 (P222 檔只看 fr／es／ar)：選 SenseVoice、這台沒裝 Qwen0.6B → 韓法西阿的網頁提示都不寫「較準」、
    寫「建議用 Qwen…但這台不能用，錄音改用 Hailo Whisper」；裝了 → 寫「較準」、用 Qwen。中日英粵馬來沒有這種提示。"""
    langs = ["ko", "fr", "es", "ar", "zh", "ja", "en", "yue", "ms"]
    res_no = PB.run_ui(tmp_path, _ui_cases(pb, monkeypatch, langs, False))
    res_yes = PB.run_ui(tmp_path, _ui_cases(pb, monkeypatch, langs, True))
    for lang, rn, ry in zip(langs, res_no, res_yes):
        if lang in ("ko", "fr", "es", "ar"):
            assert "較準" not in rn["live"] and "但這台不能用" in rn["live"] and "Whisper" in rn["live"], (lang, rn["live"])
            assert "較準" in ry["live"] and "Qwen" in ry["live"], (lang, ry["live"])
        else:
            assert "較準" not in rn["live"] + ry["live"] and "建議用" not in rn["live"] + ry["live"], lang


def test_s4_live_config_table_has_korean(pb, monkeypatch):
    main = PB._main(monkeypatch, pb)
    cfg = PB.make_cfg(pb, monkeypatch, main, "sensevoice", True, True, True, True)
    assert cfg["sv_lang_engine"] == {"ko": "qwen06", "fr": "qwen06", "es": "qwen06", "ar": "qwen06"}


# =====================================================================================================================
# 請看 5：開關全關
# =====================================================================================================================

def test_s5_only_engine_table_changes_live_engine(m, monkeypatch):
    """① 和之前 (表清空) 的 live_engine_for 只在「選 SenseVoice × ko／fr／es／ar」不同；其他引擎、其他語系都一樣。"""
    al = _al()
    langs = list(al.ASR_LANG_CHOICES)
    new = {(p, lg): al.live_engine_for(p, lg) for p in ("sensevoice", "whisper", "qwen06", "qwen17") for lg in langs}
    with monkeypatch.context() as mp:
        mp.setattr(al, "SV_LANG_ENGINE", {})
        old = {(p, lg): al.live_engine_for(p, lg) for p in ("sensevoice", "whisper", "qwen06", "qwen17") for lg in langs}
    diff = sorted(k for k in new if new[k] != old[k])
    assert diff == [("sensevoice", "ar"), ("sensevoice", "es"), ("sensevoice", "fr"), ("sensevoice", "ko")]


def _kinds_for(rnd):
    t = rnd.random()
    head = [rnd.choice(["nz_ko", "nz_ja", "nz_en"]) for _ in range(rnd.randint(0, 2))]
    if t < 0.3:
        body = ["zh"] * rnd.randint(4, 10)
        for _ in range(rnd.randint(0, 3)):
            body[rnd.randrange(len(body))] = rnd.choice(["zy", "zy_tai", "zh_tai", "zh_en", "zh_ko"])
        if rnd.random() < 0.5:
            F = rnd.choice(FOREIGN)
            body += [rnd.choice(["t_" + F, f"nz_{F}"]) for _ in range(rnd.randint(2, 8))]
    elif t < 0.5:
        body = [rnd.choice(["ja_ok", "ko_ok", "en_ok"])] * rnd.randint(6, 16)
    else:
        F, L = rnd.choice(FOREIGN), rnd.choice(["ja", "ko"])
        h = f"h_{L}_{F}"
        body = [rnd.choice([h, h, f"q9_{L}", f"nz_{F}"]) for _ in range(rnd.randint(0, 10))]
        body += ["t_" + F] * rnd.randint(1, 4) + [rnd.choice(["t_" + F, f"nz_{F}", "short", f"q9_{L}"]) for _ in range(rnd.randint(0, 4))]
    return head + body


def _fields(run):
    sv = run.saved[0] if run.saved else []
    return {"votes": [lg for _, lg in run.guard._memory._items], "calls": list(run.fakes.whisper_calls), "live": run.live_segs,
            "final": run.segs, "kept": run.kept, "saved": [(s.get("wtext"), s.get("use")) for s in sv], "refine": run.refine,
            "fm_end": run.fm_end, "waits": run.fakes.waits, "lag": run.lag, "npu": run.fakes.npu}


def test_s5_flags_off_random_tables_do_not_leak(m, monkeypatch):
    """開關全關 (⑦ EARLY_DEFER_MAX=2、⑧ OVERFLOW_MAX=0、⑪ ZH_YUE_SKIP=False、⑩ pre) 隨機 120 場 (SEED 2482，中日韓英＋馬來西法阿，
    開頭底噪、中途外語來賓、國語被標 yue、含台／臺的句子)：① 的表清空、③ 的「臺→台」拿掉，欄位與時序逐場相同。
    開關全開 (預設值、⑩ post) 也一樣。"""
    g, su = m.g, m.su
    rnd = random.Random(2482)
    fixes_old = tuple(p for p in su._TW_FIXES if p != ("臺", "台"))
    assert fixes_old != su._TW_FIXES
    n_fm = 0
    for i in range(120):
        kinds = _kinds_for(rnd)
        delay = (0.0, 13.0, 60.0)[i % 3]
        for mode in ("off", "on"):
            res = []
            for undo in (False, True):
                with monkeypatch.context() as mp:
                    if mode == "off":
                        mp.setattr(g, "EARLY_DEFER_MAX", 2)
                        mp.setattr(g, "OVERFLOW_MAX", 0)
                        mp.setattr(g, "ZH_YUE_SKIP", False)
                    if undo:
                        mp.setattr(_al(), "SV_LANG_ENGINE", {})
                        mp.setattr(su, "_TW_FIXES", fixes_old)
                    r = R._run_timed(m, mp, kinds, "pre" if mode == "off" else "post", delay)
                res.append(_fields(r))
            assert res[0] == res[1], (i, mode, kinds)
            n_fm += res[0]["fm_end"]
    assert n_fm > 40
