"""P221 (agy@mac，PC 編號 P219，2026-12-19)：交叉審 a_firstslice (PC 1ac4234) ＋ main 的 ae2e985 的重現測試 (只報不修)。

審查對象：2d6efc1＋1ac4234 (本分支第一個 commit 7b5a8c1 原樣套 PC 的 patch)。報告：mac_reports/P221-agy-firstslice-review.md (agy 的資料夾)。
範圍：sv_lang_guard.ForeignLangGuard.defer／take_pending／whisper_ready、voice_pipeline._backfill_deferred_probes 與
_speech_to_text_live 的 SenseVoice 分支、meeting_minutes._warm_whisper_for_lang_guard／sv_res["_rec"]／錄完 hold(None)、
stt_worker 子行程 hold 指令與 open_engine。

做法：
- 「原本的行為」＝同一個 ForeignLangGuard 但沒有 defer／take_pending (NoDefer；voice_pipeline 用 getattr 看有沒有 defer，
  沒有就照原本當場比對)，同一串切片各跑一次比：每片即時稿、錄完 retro_foreign_segments 之後的逐字稿、
  高精度稿 refine_whisper_choices 選的片、錄完時 foreign_mode。
- meeting_minutes 的切片迴圈 (_chunk_stt_worker，1594–1684 行) 是 2,000 行 async 方法裡的閉包，不能單獨呼叫；
  _run_meeting 照那幾行 (live_rec 建立、sv_res→live_rec、probe_deferred 掛 _rec、出字才進 live_segments／live_seg_recs) 重寫。
  切片一片一片依序處理 (meeting_minutes 只有一個 _chunk_stt_worker)。
- 假 SenseVoice／假 Whisper 用 sys.modules 換掉 sv_worker／stt_worker；Whisper 載好的時間點 (whisper_ready.set) 與
  錄完 (tail_only) 由測試在第幾片設定；LanguageMemory 的時鐘注入 (第 i 片＝i × 間隔秒)。不用 sleep 決定先後。
- 並行 (hold／release 搶鎖)：假 _call 用 threading.Event 擋住、包一層會回報「有人在等」的鎖，先後完全由 Event 決定。
- 子行程 hold 的壞輸入：真的開 stt_worker 子行程 (_child_main)，hailo_whisper.engine／npu_share 換成假模組；
  閒置釋放那條用縮短的 PI5_STT_IDLE_RELEASE_SEC。子行程測試在 Windows skip (PC 原文：子行程用 select 的測試在 Windows skip)。
- 會失敗的 (和原本行為或自己的 docstring 不一致) 寫 strict xfail；不改 code_dispatcher/。
未在 Windows／Pi 驗證；未用真實資料驗證 (只用自己造的切片文字與 tmp 目錄)。
"""
import ast
import importlib
import math
import os
import random
import subprocess
import sys
import threading
import time
import types
from collections import Counter
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parent.parent
CD = ROOT / "code_dispatcher"

# ---- 切片種類：(SenseVoice 語言標記, SenseVoice 原始文字, Whisper 文字；"FAIL"＝NPU 不能用、None＝Whisper 寫中文) ----
EN = "we will meet again next tuesday morning at nine"
DE_SV = "Then the high Schule offen to Morgen fruh"
DE_WH = "Dann ist die Schule morgen früh geöffnet."
VI_WH = "Xin chào các bạn hôm nay"
ZH = "我們下週二再開會"
KINDS = {
    "ok": ("<|en|>", EN, EN),                 # 真英文：判 ok
    "de": ("<|en|>", DE_SV, DE_WH),           # 德文被 SenseVoice 標 en：判 foreign
    "zh": ("<|zh|>", ZH, None),               # 中文：不比對
    "fail": ("<|en|>", DE_SV, "FAIL"),        # 要比對但 Hailo Whisper 不能用
    "vi": ("<|yue|>", "嗰個係咩嚟", VI_WH),     # 越南文被標 yue：判 foreign
}


@pytest.fixture(scope="module")
def m(tmp_path_factory):
    """PI5_* 全部清掉、假 config (DATA_DIR 指到 tmp)、重新 import voice_pipeline／sv_lang_guard／stt_worker；測完還原 sys.modules。"""
    data_dir = tmp_path_factory.mktemp("p221_data")
    with pytest.MonkeyPatch.context() as mp:
        for k in list(os.environ):
            if k.startswith("PI5_"):
                mp.delenv(k, raising=False)
        mp.setitem(sys.modules, "config", types.SimpleNamespace(
            WHISPER_MODEL_SIZE="small", WHISPER_DEVICE="cpu", WHISPER_COMPUTE_TYPE="int8",
            DEFAULT_TTS_VOICE="zh-TW-HsiaoChenNeural", DATA_DIR=str(data_dir)))
        for name in ("voice_pipeline", "sv_lang_guard", "stt_worker"):
            mp.delitem(sys.modules, name, raising=False)
        mp.syspath_prepend(str(CD))
        ns = types.SimpleNamespace(vp=importlib.import_module("voice_pipeline"), g=importlib.import_module("sv_lang_guard"),
                                   stw=importlib.import_module("stt_worker"), mp=mp)
        if not ns.g.ENABLED:
            pytest.skip("PI5_SV_FOREIGN_GUARD=0：外語比對關著")
        yield ns


class _Fakes:
    """sv_worker／stt_worker 換成假的：第幾片由音訊第 0 個樣本 (= 片號) 決定；記下每次 Whisper 呼叫的片號。"""

    def __init__(self, kinds):
        self.kinds, self.whisper_calls = kinds, []

    def sv(self, audio, language=None):
        lang, text = KINDS[self.kinds[int(audio[0])]][:2]
        emo = KINDS[self.kinds[int(audio[0])]][3] if len(KINDS[self.kinds[int(audio[0])]]) > 3 else "<|NEUTRAL|>"
        return {"text": text, "raw_text": text, "lang": lang, "emotion": emo, "tokens": ["x"], "timestamps": [0.1]}

    def whisper(self, audio, language=None, **kw):
        k = int(audio[0])
        self.whisper_calls.append(k)
        w = KINDS[self.kinds[k]][2]
        if w == "FAIL":
            raise RuntimeError("fake: Hailo NPU busy")
        return {"text": w if w else ZH, "model": "Whisper-Medium"}


def _install(monkeypatch, fakes):
    monkeypatch.setitem(sys.modules, "sv_worker", types.SimpleNamespace(
        LIVE_POST_LABEL="post", live_label=lambda: "SenseVoice", sv_worker=types.SimpleNamespace(transcribe=fakes.sv)))
    monkeypatch.setitem(sys.modules, "stt_worker", types.SimpleNamespace(stt_worker=types.SimpleNamespace(transcribe=fakes.whisper)))


def _no_defer_cls(g):
    class NoDefer(g.ForeignLangGuard):
        """原本的行為：沒有 defer／take_pending → voice_pipeline 照原本當場比對 (patch 自己註明的簡化 guard 路徑)。"""
        defer = None
        take_pending = None
    return NoDefer


def _counting_cls(g):
    class Counting(g.ForeignLangGuard):
        """記下「Whisper 還沒載好時 defer 被呼叫、待補已經記滿」(capped) 與總共跳過幾片 (deferred)。"""
        def __init__(self, **kw):
            super().__init__(**kw)
            self.capped, self.deferred = False, 0

        def defer(self, *a):
            if not self.whisper_ready.is_set() and len(self._pending) >= g.DEFER_MAX:
                self.capped = True
            ok = super().defer(*a)
            self.deferred += bool(ok)
            return ok
    return Counting


def _run_meeting(m, monkeypatch, kinds, ready_at=None, tail_from=None, cls=None, step=8.0):
    """一場 SenseVoice＋語系自動的錄音：照 meeting_minutes 1594–1684 行的切片迴圈，最後 retro_foreign_segments (2059 行)。
    ready_at：第幾片開始前 Whisper 載好 (whisper_ready.set；None＝整場都沒載好)；tail_from：第幾片開始是尾端 (tail_only)。"""
    g, vp = m.g, m.vp
    fakes = _Fakes(kinds)
    _install(monkeypatch, fakes)
    now = [0.0]
    guard = (cls or g.ForeignLangGuard)(clock=lambda: now[0])
    live, segs, seg_recs, slices = [], [], [], []
    for i in range(len(kinds)):
        now[0] = i * step
        if ready_at is not None and i == ready_at:
            guard.whisper_ready.set()
        if tail_from is not None and i == tail_from:
            guard.tail_only = True
        audio = np.zeros(16000, dtype=np.float32)
        audio[0] = i
        live_rec = {"s": i * 16000, "n": 16000, "src": "other"}
        slices.append(live_rec)
        sv_res = {}
        text = vp.speech_to_text_live(audio, "sensevoice", sv_out=sv_res, lang_guard=guard)
        if sv_res.get("tokens") is not None:
            live_rec.update(src="sv", text=sv_res.get("raw_text", ""), lang=sv_res.get("lang", ""),
                            emotion=sv_res.get("emotion", ""), tokens=sv_res["tokens"], ts=sv_res.get("timestamps") or [])
            if sv_res.get("wtext") is not None:
                live_rec["wtext"] = sv_res["wtext"]
                if sv_res.get("use") == "whisper":
                    live_rec["use"] = "whisper"
            elif sv_res.get("probe_deferred"):
                sv_res["_rec"] = live_rec
        live.append(text)
        if text and text.strip():
            segs.append(text.strip())
            seg_recs.append(live_rec)
    g.retro_foreign_segments(guard, segs, seg_recs, lambda s: s)
    refine = g.refine_whisper_choices([
        {"sv_lang": s.get("lang", ""), "sv_text": s.get("text", ""), "wtext": s.get("wtext")} if s.get("src") == "sv" else {}
        for s in slices])
    return types.SimpleNamespace(live=live, final=segs, refine=refine, fm=guard.foreign_mode(), guard=guard,
                                 wtext=[s.get("wtext") for s in slices], slices=slices, whisper_calls=fakes.whisper_calls)


def _both(m, monkeypatch, kinds, ready_at=None, tail_from=None, step=8.0):
    new = _run_meeting(m, monkeypatch, kinds, ready_at, tail_from, _counting_cls(m.g), step)
    old = _run_meeting(m, monkeypatch, kinds, ready_at, tail_from, _no_defer_cls(m.g), step)
    return new, old


def _same_outputs(a, b):
    return (a.live, a.final, a.refine, a.fm) == (b.live, b.final, b.refine, b.fm)


# =====================================================================================================================
# 1. 補比對的票和原本當場比對的順序：Whisper 在記滿 DEFER_MAX 之前載好 → 輸出和原本相同 (通過)
# =====================================================================================================================

@pytest.mark.parametrize("kinds,ready_at", [
    (["de", "de", "zh", "de"], 2),               # PC 的例子：前兩片跳過、第三片中文、第四片外語 (載好後補兩片＋當場一片＝3 票)
    (["de", "de", "zh", "de"], None),            # 一直沒載好：第四片記滿 → 當場比對＋補兩片
    (["de", "de", "zh", "de", "de", "ok"], 2),
    (["ok", "de", "zh", "zh", "de", "de"], 1),
    (["vi", "zh", "vi", "vi", "zh"], 1),
], ids=["pc_example", "pc_never_ready", "longer", "mixed", "yue_tag"])
def test_backfill_votes_in_recording_order_match_original(m, monkeypatch, kinds, ready_at):
    new, old = _both(m, monkeypatch, kinds, ready_at)
    assert not new.guard.capped or ready_at is None
    assert _same_outputs(new, old), (new.live, old.live, new.final, old.final)
    assert new.wtext == old.wtext                       # 補比對把 Whisper 文字寫回同一片的切片紀錄 (_rec)
    assert sorted(new.whisper_calls) == sorted(old.whisper_calls)


def test_differential_equal_while_not_capped(m, monkeypatch):
    """隨機 1,500 場 (每場 1–14 片、每片間隔 8 s＝全在 LanguageMemory 300 s 遺忘窗內、載好時間與尾端隨機)：
    Whisper 在待補記滿之前載好 (capped＝False) 的場，即時稿／最終逐字稿／高精度稿選片／foreign_mode 都和原本一樣。
    (記滿過的場另見 #2；間隔拉長到碰到遺忘窗另見 #3。) 種子固定，結果 deterministic。"""
    rnd = random.Random(2211)
    cnt = Counter()
    for _ in range(1500):
        n = rnd.randint(1, 14)
        kinds = [rnd.choice(list(KINDS)) for _ in range(n)]
        ready_at = rnd.choice([None] + list(range(n + 1)))
        tail_from = rnd.choice([None] + list(range(n + 1)))
        new, old = _both(m, monkeypatch, kinds, ready_at, tail_from)
        if new.guard.capped:
            cnt["capped"] += 1
            continue
        cnt["nocap"] += 1
        assert _same_outputs(new, old), (kinds, ready_at, tail_from)
        cnt["wtext_differs"] += new.wtext != old.wtext
    assert cnt["nocap"] >= 900 and cnt["capped"] >= 300, cnt   # 兩類都有足夠的場


def test_deferred_noise_slice_still_gets_wtext_via_rec(m, monkeypatch):
    """跳過的片 SenseVoice 輸出是底噪 (seg_text 空，不進 live_segments)：meeting_minutes 照樣掛 _rec (tokens 有值)，
    之後補比對把 Whisper 文字寫回切片紀錄 (高精度稿看得到)，和原本當場比對一樣。"""
    noisy = dict(KINDS)
    noisy["noise"] = ("<|en|>", ".", "Guten Morgen zusammen heute hier", "<|EMO_UNKNOWN|>")   # sv_is_noise：EMO_UNKNOWN 的「.」
    monkeypatch.setattr(sys.modules[__name__], "KINDS", noisy)
    new, old = _both(m, monkeypatch, ["noise", "de", "de"], ready_at=1)
    assert new.live[0] == "" and old.live[0] == ""
    assert new.slices[0].get("wtext") == old.slices[0].get("wtext") == "Guten Morgen zusammen heute hier"
    assert _same_outputs(new, old)


def test_backfill_happens_in_one_slice(m, monkeypatch):
    """提醒：補比對集中在「載好後第一個要比對的片」同步做 (DEFER_MAX＋1 次 Whisper)；原本是分在各片。
    Whisper-Medium 一片約 0.6 倍時長 (CLAUDE.md 重點十)，9.5 s 的片三次約 17 s 都算在這一片。"""
    new, old = _both(m, monkeypatch, ["de", "de", "zh", "de"], ready_at=2)
    assert new.whisper_calls == [0, 1, 3]               # 第 0、1 片的比對都在處理第 3 片時才做
    assert old.whisper_calls == [0, 1, 3]


# =====================================================================================================================
# 2. DEFER_MAX 是「每一批」不是「每一場」：Whisper 還沒載好時，補完一批又重新開始跳過 (strict xfail)
# =====================================================================================================================

@pytest.mark.xfail(strict=True, reason="P221 #1：defer() 只看 len(_pending)，take_pending() 清空後又能跳過 → 沒載好時每 3 片只有 1 片當場比對；"
                                      "已判外語會議 (foreign_mode) 的第 4、5 片即時稿出 SenseVoice 的亂碼，原本是 Whisper 的字 (錄完 retro 才補回)")
def test_defer_cap_is_per_meeting_live_text(m, monkeypatch):
    new, old = _both(m, monkeypatch, ["de"] * 6, ready_at=None)
    assert old.live == [DE_SV, DE_SV, DE_WH, DE_WH, DE_WH, DE_WH]
    assert new.final == old.final                       # 最終逐字稿 retro 補回來了 (第 4、5 片在第 6 片時補比對)
    assert new.guard.deferred <= m.g.DEFER_MAX, new.guard.deferred   # docstring：「最多 DEFER_MAX 片」(實際 4 片)
    assert new.live == old.live                         # 實際 [DE_SV, DE_SV, DE_WH, DE_SV, DE_SV, DE_WH]


@pytest.mark.xfail(strict=True, reason="P221 #1：外語會議尾端 (tail_only) Whisper 還沒載好時，最後一片照樣 defer，之後不會再有比對 → "
                                      "永遠不補、切片紀錄沒有 wtext，retro_foreign_segments 也換不了 → 最終逐字稿留 SenseVoice 的亂碼 (原本是 Whisper 的字)")
def test_defer_cap_is_per_meeting_final_text(m, monkeypatch):
    new, old = _both(m, monkeypatch, ["de"] * 4, ready_at=None, tail_from=3)
    assert old.final[3] == DE_WH
    # 實際：第 4 片還在 guard._pending 裡 (錄音已經結束，不會再補)，new.final[3] == DE_SV、new.wtext[3] is None
    assert new.final == old.final


# =====================================================================================================================
# 3. 補比對的票記的是補比對當下的時間，不是那片的時間 (LanguageMemory 300 s 遺忘窗) (strict xfail，提醒)
# =====================================================================================================================

@pytest.mark.xfail(strict=True, reason="P221 #3：補比對的 decide() 用補的當下的時間記票 (LanguageMemory.add 用 clock())，"
                                      "跳過的片晚了 (載好時間 − 那片時間) 才過期；比對的片相隔 45 s 時第 8 片 foreign_mode 和原本不同")
def test_backfilled_vote_keeps_slice_time(m, monkeypatch):
    kinds = ["de", "ok", "ok", "ok", "de", "de", "de", "de"]
    new, old = _both(m, monkeypatch, kinds, ready_at=1, step=45.0)
    assert not new.guard.capped                         # 只跳過第 0 片，第 1 片就載好了
    assert (new.live, new.final, new.fm) == (old.live, old.final, old.fm)


# =====================================================================================================================
# 4. 待補的片沒有下一次比對就永遠不補 (通過；提醒：只差 wtext，輸出相同)
# =====================================================================================================================

def test_pending_not_flushed_without_a_later_probe(m, monkeypatch):
    """跳過 1–2 片後，Whisper 載好了但之後沒有要比對的片 (錄完 tail_only、或後面都是中文)：
    那幾片永遠沒有 wtext，guard 裡留著 (音訊陣列跟 guard 一起到這場結束)。原本這幾片有 wtext。
    沒記滿過時總票數 ≤ 2 → foreign_mode／refine (都要 ≥3 票) 不受影響，輸出和原本相同。guard 每場新建 (見 #8)。"""
    for kinds, ready_at, tail_from in ((["de", "de", "ok"], 2, 2), (["ok", "zh", "zh", "zh"], 1, None)):
        new, old = _both(m, monkeypatch, kinds, ready_at, tail_from)
        assert _same_outputs(new, old)
        assert new.guard._pending and all(p["sv_out"].get("probe_deferred") for p in new.guard._pending)
        assert new.wtext[0] is None and old.wtext[0] is not None


# =====================================================================================================================
# 5. whisper_ready 一定會 set 嗎 (通過)；錄完 hold(None) 和還在重試的預載搶先後 (strict xfail)
# =====================================================================================================================

@pytest.fixture()
def mm(m):
    return importlib.import_module("meeting_minutes")


def test_warm_sets_ready_even_on_unexpected_exception(m, mm, monkeypatch):
    def boom(idle_sec, warm=False, timeout=90.0):
        raise ValueError("fake: pickle error")
    monkeypatch.setitem(sys.modules, "stt_worker", types.SimpleNamespace(stt_worker=types.SimpleNamespace(hold=boom)))
    guard = m.g.ForeignLangGuard()
    with pytest.raises(ValueError):
        mm._warm_whisper_for_lang_guard(guard, tries=2, wait_s=0)
    assert guard.whisper_ready.is_set()
    assert mm._warm_whisper_for_lang_guard.__defaults__[:1] == (None,)   # guard 可省略 (舊呼叫法)


@pytest.mark.xfail(strict=True, reason="P221 #4：錄完的 hold(None) (meeting_minutes 1939 行) 沒等開錄預載做完；預載還在重試時 "
                                      "(短錄音、輪流模式 NPU 還被 LLM 拿著)，下一次重試的 hold(LANG_GUARD_HOLD_SEC, warm=True) 蓋掉 → 錄完閒置仍是 600 s，還可能錄完才載入 Whisper")
def test_hold_none_at_end_is_not_overtaken_by_warm_retry(m, mm, monkeypatch):
    state = {"idle": "default", "calls": []}

    def hold(idle_sec, warm=False, timeout=90.0):
        state["calls"].append((idle_sec, warm))
        state["idle"] = idle_sec if isinstance(idle_sec, (int, float)) and idle_sec > 0 else "default"
        return warm and len(state["calls"]) > 1          # 第一次預載失敗 (NPU 還被 LLM 拿著)，之後成功

    guard = m.g.ForeignLangGuard()

    def sleep_while_recording_ends(sec):
        guard.tail_only = True                          # 預載在等下一次重試時錄音結束 (1936–1939 行)
        hold(None)

    monkeypatch.setitem(sys.modules, "stt_worker", types.SimpleNamespace(stt_worker=types.SimpleNamespace(hold=hold)))
    monkeypatch.setattr(mm, "time", types.SimpleNamespace(sleep=sleep_while_recording_ends))
    mm._warm_whisper_for_lang_guard(guard, tries=3, wait_s=3.0)
    assert guard.whisper_ready.is_set()
    # 實際 calls＝[(600, True), (None, False), (600, True)]：錄完的 hold(None) 被下一次重試蓋掉，最後停在 600
    assert state["idle"] == "default", state


def _pipeline_worker_src():
    src = (CD / "meeting_minutes.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    fn = next(n for n in ast.walk(tree) if isinstance(n, ast.AsyncFunctionDef) and n.name == "_pipeline_worker")
    return src, fn


@pytest.mark.xfail(strict=True, reason="P221 #5：取消 (1914–1919 行 return)、找不到麥克風 (1923–1928 行 return)、例外這幾條早退路徑不會走到 "
                                      "1939 行的 hold(None)，外層 finally (2353 行起) 也沒有 → stt_worker 閒置停在 600 s，直到下一場 SV＋auto 錄完")
def test_early_exit_paths_restore_stt_idle(m):
    src, fn = _pipeline_worker_src()
    outer = next(n for n in fn.body if isinstance(n, ast.Try) and n.finalbody)
    final_src = "\n".join(ast.get_source_segment(src, s) or "" for s in outer.finalbody)
    assert "_switch_hailo_phase(False)" in final_src     # 找對 finally 了
    assert "hold(" in final_src, final_src


def test_guard_is_created_per_job(m):
    """下一場不會沿用舊 guard：ForeignLangGuard() 在 _pipeline_worker 裡每場新建 (1525 行)，whisper_ready／_pending 都是新的。"""
    src, fn = _pipeline_worker_src()
    assigns = [n for n in ast.walk(fn) if isinstance(n, ast.Assign) and any(getattr(t, "id", "") == "lang_guard" for t in n.targets)]
    assert assigns and "ForeignLangGuard()" in ast.get_source_segment(src, assigns[0])
    a, b = m.g.ForeignLangGuard(), m.g.ForeignLangGuard()
    a.whisper_ready.set()
    a.defer(np.zeros(4), "<|en|>", "t", {})
    assert not b.whisper_ready.is_set() and b.take_pending() == []


# =====================================================================================================================
# 6. hold／transcribe／release 搶同一把鎖 (並行；Event 決定先後)
# =====================================================================================================================

class _SpyLock:
    """threading.Lock 包一層：名叫 llm 的執行緒開始等鎖時 set waiting。"""

    def __init__(self):
        self._l = threading.Lock()
        self.waiting = threading.Event()

    def __enter__(self):
        if threading.current_thread().name == "llm":
            self.waiting.set()
        self._l.acquire()
        return self

    def __exit__(self, *exc):
        self._l.release()


def _blocked_hold_worker(m, shared_group):
    w = m.stw.SttWorker()
    w._lock = _SpyLock()
    w._proc = types.SimpleNamespace(poll=lambda: None)
    calls, gate, entered = [], threading.Event(), threading.Event()

    def fake_call(cmd, payload, timeout):
        calls.append((cmd, timeout))
        if cmd == "hold":
            entered.set()
            assert gate.wait(5.0)
            return {"ok": True, "engine_open": True, "shared_group": shared_group}
        return {"ok": True, "engine_open": False}
    w._call = fake_call
    return w, calls, gate, entered


def _start(name, fn, done):
    def run():
        try:
            fn()
        finally:
            done.set()
    t = threading.Thread(target=run, name=name, daemon=True)
    t.start()
    return t


def _wait_any(*events, limit=5.0):
    t_end = time.monotonic() + limit
    while time.monotonic() < t_end:
        if any(e.is_set() for e in events):
            return True
        events[0].wait(0.01)
    return False


def test_release_waits_for_warm_hold_beyond_its_timeout(m, monkeypatch):
    """提醒 (獨占模式)：release(timeout=…) 的逾時只管等子行程回覆，不管等鎖；預載的 hold(warm=True) 拿著鎖時 (載入 5.5 s，
    子行程卡住時最多 hold 自己的 90 s)，LLM 請求前的 release 一直等到 hold 做完才送出。transcribe (第一片當場比對) 也是同一把鎖。"""
    monkeypatch.setitem(sys.modules, "npu_share", types.SimpleNamespace(shared_group=lambda force_refresh=False: None))
    w, calls, gate, entered = _blocked_hold_worker(m, shared_group=None)
    done_a, done_b = threading.Event(), threading.Event()
    a = _start("warm", lambda: w.hold(600.0, warm=True), done_a)
    try:
        assert entered.wait(5.0)
        b = _start("llm", lambda: w.release(timeout=0.01, exclusive_only=True), done_b)
        assert w._lock.waiting.wait(5.0)
        assert not done_b.is_set() and [c for c, _ in calls] == ["hold"]   # release 在等鎖，0.01 s 早過了
    finally:
        gate.set()
        a.join(5.0)
    b.join(5.0)
    assert done_a.is_set() and done_b.is_set()
    assert [c for c, _ in calls] == ["hold", "release"]


@pytest.mark.xfail(strict=True, reason="P221 #6：共用模式下 release(exclusive_only=True) 的 docstring 說「不釋放，也不等鎖」，"
                                      "但主行程要等第一次 hold／transcribe 的回覆才知道 shared_group；開錄預載 (第一次) 還沒回來時 LLM 請求前的 release 照樣等鎖")
def test_shared_mode_llm_release_does_not_wait_for_first_warm(m, monkeypatch):
    monkeypatch.setitem(sys.modules, "npu_share", types.SimpleNamespace(shared_group=lambda force_refresh=False: "g1"))   # 共用模式
    w, calls, gate, entered = _blocked_hold_worker(m, shared_group="g1")
    done_a, done_b = threading.Event(), threading.Event()
    a = _start("warm", lambda: w.hold(600.0, warm=True), done_a)
    try:
        assert entered.wait(5.0)
        _start("llm", lambda: w.release(timeout=15.0, exclusive_only=True), done_b)
        assert _wait_any(done_b, w._lock.waiting)
        assert done_b.is_set(), "release(exclusive_only=True) 在等預載的鎖"
    finally:
        gate.set()
        a.join(5.0)
        done_b.wait(5.0)


# =====================================================================================================================
# 7. 子行程 hold 指令的壞輸入、open_engine 失敗後的狀態 (真的開子行程；Windows skip)
# =====================================================================================================================

_RUNNER = r'''
import os, sys, types
mode = os.environ.get("P221_ENGINE", "ok")
group = os.environ.get("P221_GROUP") or None


class _Rel:
    def release(self):
        pass


class HailoWhisperEngine:
    def __init__(self, group_id=None):
        if mode == "ctor_raises":
            raise RuntimeError("fake: VDevice busy")
        self._s2t, self._vdevice = _Rel(), _Rel()

    def is_hardware_accelerated(self):
        if mode == "accel_raises":
            raise RuntimeError("fake: accel check failed")
        return mode != "noaccel"

    def transcribe(self, audio, **kw):
        return {"text": "ok"}


pkg, eng = types.ModuleType("hailo_whisper"), types.ModuleType("hailo_whisper.engine")
eng.HailoWhisperEngine = HailoWhisperEngine
pkg.engine = eng
ns = types.ModuleType("npu_share")
ns.shared_group = lambda force_refresh=False: group
sys.modules.update({"hailo_whisper": pkg, "hailo_whisper.engine": eng, "npu_share": ns})
sys.path.insert(0, sys.argv[1])
import stt_worker
stt_worker._child_main()
'''

DEFAULT_IDLE = 7.0
needs_child = pytest.mark.skipif(os.name == "nt", reason="子行程用 select 收命令 (PC 原文：這類測試在 Windows skip)")


@pytest.fixture()
def child(m, tmp_path):
    runner = tmp_path / "p221_child.py"
    runner.write_text(_RUNNER, encoding="utf-8", newline="\n")
    made = []

    def make(engine="ok", group="", idle=DEFAULT_IDLE, pipes=""):
        """pipes：子行程收命令的方式；"0"＝Windows 的常駐執行緒＋queue (PI5_STT_SELECT_PIPES=0，在 Mac 上走 Windows 的程式路徑)。"""
        env = {k: v for k, v in os.environ.items() if not k.startswith("PI5_")}
        env.update(PYTHONIOENCODING="utf-8", P221_ENGINE=engine, P221_GROUP=group, PI5_STT_IDLE_RELEASE_SEC=str(idle))
        if pipes:
            env["PI5_STT_SELECT_PIPES"] = pipes

        class W(m.stw.SttWorker):
            def _ensure(self):
                if self._proc is None or self._proc.poll() is not None:
                    self._proc = subprocess.Popen([sys.executable, "-u", str(runner), str(CD)], stdin=subprocess.PIPE,
                                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env, cwd=str(tmp_path))
                return self._proc
        w = W()
        made.append(w)
        return w
    yield make
    for w in made:
        w.shutdown()


@needs_child
@pytest.mark.parametrize("payload", [{"idle_sec": "600"}, {"idle_sec": -5}, {"idle_sec": None}, {"idle_sec": 0},
                                     {"idle_sec": float("nan")}, {}, None],
                         ids=["str", "neg", "none", "zero", "nan", "missing", "no_payload"])
def test_child_hold_bad_idle_falls_back_to_default(child, payload):
    w = child()
    reply = w._call("hold", payload, 10.0)
    assert reply["ok"] and reply["idle_sec"] == DEFAULT_IDLE and reply["engine_open"] is False


@needs_child
@pytest.mark.xfail(strict=True, reason="P221 #7 (提醒)：子行程 hold 用 isinstance(sec, (int, float)) 判斷，bool 是 int → idle_sec=True 變成閒置 1 s；"
                                      "warm 用 truthy 判斷，字串 \"false\" 也會先載入 Whisper (主行程目前只送 float／None 與 bool，沒踩到)")
@pytest.mark.parametrize("payload,want_idle,want_open", [({"idle_sec": True}, DEFAULT_IDLE, False),
                                                         ({"idle_sec": None, "warm": "false"}, DEFAULT_IDLE, False)],
                         ids=["idle_bool", "warm_str_false"])
def test_child_hold_rejects_non_number_idle_and_non_bool_warm(child, payload, want_idle, want_open):
    reply = child()._call("hold", payload, 10.0)
    assert (reply["idle_sec"], reply["engine_open"]) == (want_idle, want_open), reply


@needs_child
@pytest.mark.xfail(strict=True, raises=RuntimeError,
                   reason="P221 #8 (低)：PI5_LANG_GUARD_HOLD_SEC=inf (想要「錄音中永不釋放」) → 子行程下一輪 select(timeout=inf) "
                          "(Windows 路徑是 queue.get(timeout=inf)) OverflowError 沒接 → 子行程結束，剛載好的 Whisper 跟著沒了，下一次比對 RuntimeError (之後才重啟)")
@pytest.mark.parametrize("pipes", ["", "0"], ids=["select", "thread"])
def test_child_survives_infinite_hold(child, pipes):
    w = child(pipes=pipes)
    assert w.hold(float("inf"), warm=True) is True
    assert w._call("ping", None, 5.0)["engine_open"] is True


@needs_child
@pytest.mark.parametrize("engine", ["ctor_raises", "noaccel", "accel_raises"])
def test_child_open_engine_failure_leaves_no_group(child, engine):
    """open_engine 失敗 (建構子丟例外／沒有硬體加速／檢查時丟例外)，共用模式 group 'g1'：子行程 engine、engine_group 都清掉，
    主行程 _engine_group 也是 None (之後 release(exclusive_only=True) 不會誤以為共用模式而跳過)；之後 transcribe 照樣回錯誤。"""
    w = child(engine=engine, group="g1")
    assert w.hold(600.0, warm=True) is False
    assert w.shared_group() is None
    ping = w._call("ping", None, 5.0)
    assert ping["engine_open"] is False and ping["shared_group"] is None
    with pytest.raises(RuntimeError):
        w.transcribe(b"\0" * 3200)
    assert w.shared_group() is None


@needs_child
def test_child_open_engine_ok_records_group(child):
    w = child(engine="ok", group="g1")
    assert w.hold(600.0, warm=True) is True and w.shared_group() == "g1"
    assert w.transcribe(b"\0" * 3200) == {"text": "ok"}


@needs_child
def test_child_hold_600_suppresses_idle_release_until_hold_none(child):
    """#5 的影響：hold(600) 之後子行程不做閒置釋放 (預設閒置縮成 0.2 s 來量)；hold(None) 之後才照預設釋放。
    早退路徑沒有 hold(None) 時就停在第一種狀態 (獨占模式下 Whisper 一直拿著 NPU，直到 LLM 請求前的 release)。"""
    w = child(idle=0.2)
    assert w.hold(600.0, warm=True) is True
    time.sleep(0.6)                                      # 3 倍的預設閒置 (600 s 遠大於)
    assert w._call("ping", None, 5.0)["engine_open"] is True
    assert w.hold(None) is True                          # 還開著；閒置改回 0.2 s
    t_end = time.monotonic() + 4.0
    opened = True
    while opened and time.monotonic() < t_end:
        time.sleep(0.5)                                  # 每次問的間隔要大於 0.2 s，不然 ping 會一直打斷閒置計時
        opened = w._call("ping", None, 5.0)["engine_open"]
    assert opened is False


def test_lang_guard_hold_sec_is_finite_by_default(mm):
    assert math.isfinite(mm.LANG_GUARD_HOLD_SEC) and mm.LANG_GUARD_HOLD_SEC > 0
