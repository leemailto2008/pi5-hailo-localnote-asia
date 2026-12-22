"""P239 (localnote@mac，2026-12-23)：審查提案 ⑩ svauto-lazy-npu (cb069dd＋bade9d5，從 main 90d1718 開) 的重現測試，只報不修。

報告：mac_reports/P239-localnote-svauto-lazy-npu.md。
範圍：sv_lang_guard.ForeignLangGuard.on_first_need／_fire_first_need、meeting_minutes.LANG_GUARD_LAZY_NPU／lazy_npu_on_first_need
與開錄接線、main._next_meeting_warm_llm (閒置保溫／錄音中續命)。
做法：
- 切片層：真的 ForeignLangGuard＋voice_pipeline.speech_to_text_live，sv_worker／stt_worker 換假的；假 NPU 記 LLM 在不在，
  LLM 在 NPU 上時假 Whisper 丟 RuntimeError (同 stt_worker 開不了 NPU)。每片的音訊第 0 個值是切片序號 (補比對時認得是哪片)。
- 預先整理：meeting_minutes 的 _premap_loop 用 ast 從原始碼取出來 exec (產品改了這裡跟著變)，裡面的 stream_map_notes／
  llm_backend.aiter_chat_stream 都是真的，只換 httpx (假 hailo-ollama：記 NPU 上是 4B 還是 Whisper、重啟、載入次數)。
  觸發時機用 threading.Event／asyncio.Event 控制，不 sleep 等；llm_backend 的 5 s 重試等待換成閘門。
- 錄音中續命：npu_share.alt_llm_refresh_while_recording、npu_share.release_llm_for_recording、llm_backend.prewarm_hailo 都是真的，
  只換 requests／systemctl／stt_worker.paused。
- 開錄接線：從 meeting_minutes.py 切出開錄那段 (if live_uses_npu(live_expected) ... 到 chunk_worker_task 前) exec，
  和內嵌的 90d1718 同一段 (_OLD_BLOCK，從 90d1718 原樣複製) 逐組合比對。
- main._next_meeting_warm_llm／_next_meeting_keeps_llm 用 ast 從 main.py 取出來 exec (不 import main)。
- 時間 (請看 3)：真的 guard 決定每片「先記下／當場比對／補比對幾片」，時間用注入的參數算 (不 sleep)。
- 隨機：random.Random(SEED_SEQ＝2391)，300 場切片序列。
- 中文、日文、韓文、英文輸入每項都有；外語會議用馬來文／西班牙文／法文 (SenseVoice 標 en 或 ko 的亂碼)。
- 會失敗的重現寫 strict xfail；不改 code_dispatcher/、hailo_whisper/、tools/e2e/，也不改 PC 的測試檔。
- 檔案 UTF-8；日文、韓文直接寫，沒有全形空白、零寬字元、半形片假名、Jamo、全形拉丁字母。
沒有 LANG_GUARD_LAZY_NPU 或 on_first_need 的分支整檔 skip。未在 Windows／Pi 驗證；未用真實資料驗證 (只用自己造的切片文字)。
"""
import ast
import asyncio
import importlib
import json
import os
import random
import re
import sys
import textwrap
import threading
import types
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parent.parent
CD = ROOT / "code_dispatcher"
MM_SRC = (CD / "meeting_minutes.py").read_text(encoding="utf-8")
GUARD_SRC = (CD / "sv_lang_guard.py").read_text(encoding="utf-8")
MAIN_SRC = (CD / "main.py").read_text(encoding="utf-8")
if not re.search(r"^LANG_GUARD_LAZY_NPU\s*=", MM_SRC, re.M) or "self.on_first_need" not in GUARD_SRC:
    pytest.skip("這個分支沒有提案 ⑩ svauto-lazy-npu (LANG_GUARD_LAZY_NPU／on_first_need)", allow_module_level=True)

sys.modules.setdefault("config", types.SimpleNamespace(WHISPER_MODEL_SIZE="small", WHISPER_DEVICE="cpu", WHISPER_COMPUTE_TYPE="int8",
                                                       DEFAULT_TTS_VOICE="zh-TW-HsiaoChenNeural", DATA_DIR="/nonexistent-p239"))
import httpx  # noqa: E402
import llm_backend  # noqa: E402
import meeting_minutes as mm  # noqa: E402
import npu_share  # noqa: E402
import stt_worker as stw  # noqa: E402
import sv_lang_guard as g  # noqa: E402
import sv_worker as svw  # noqa: E402
import voice_pipeline as vp  # noqa: E402

SEED_SEQ = 2391

# ---------------------------------------------------------------- 切片種類 (SenseVoice 標記, SenseVoice 文字, Whisper 文字, 情緒)
NEU, UNK = "<|NEUTRAL|>", "<|EMO_UNKNOWN|>"
K = {
    "zh": ("<|zh|>", "今天的會議先討論教育訓練。", "今天的會議先討論教育訓練。", NEU),
    "en": ("<|en|>", "Let us start the weekly meeting now.", "Let us start the weekly meeting now.", NEU),
    "ja": ("<|ja|>", "それでは定例会議を始めます。", "それでは定例会議を始めます。", NEU),
    "ko": ("<|ko|>", "회의를 시작하겠습니다.", "회의를 시작하겠습니다.", NEU),
    "yue": ("<|yue|>", "我哋而家開始開會。", "我哋而家開始開會。", NEU),
    # 外語會議：SenseVoice 標 en 寫出近似英文的亂碼，Whisper 寫原語言
    "ms": ("<|en|>", "Some must perky some work, he time look cut.", "Selamat pagi semua, kita mulakan mesyuarat sekarang.", NEU),
    "es": ("<|en|>", "When was the US of those, and peso sauna on.", "Buenos días a todos, empezamos la reunión ahora.", NEU),
    "fr": ("<|en|>", "Bone sure a tool, new come on song the room.", "Bonjour à tous, nous commençons la réunion maintenant.", NEU),
    "fr_ko": ("<|ko|>", "본, 그 소라 해.", "Bonjour à tous, nous commençons la réunion maintenant.", NEU),   # 法文第一片標 ko (12-21 例)
    # 底噪 (sv_is_noise：EMO_UNKNOWN 且去標點後 ≤ 3 字)：標 en／ja／ko
    "noise_en": ("<|en|>", ".", "Thank you.", UNK),
    "noise_ja": ("<|ja|>", "あ。", "Thank you.", UNK),
    "noise_ko": ("<|ko|>", "아.", "Thank you.", UNK),
}


@pytest.fixture(autouse=True)
def _no_pi5_env(monkeypatch):
    for k in list(os.environ):
        if k.startswith("PI5_"):
            monkeypatch.delenv(k, raising=False)


def _audio(i):
    a = np.zeros(1600, dtype=np.float32)
    a[0] = float(i)
    return a


class _Npu:
    """假 NPU：llm＝4B 還在 NPU 上 (Whisper 開不了)。"""

    def __init__(self, llm=True):
        self.llm = llm
        self.whisper_calls = []        # (切片序號, 那時 LLM 在不在)
        self.fallback_calls = []


def _install(monkeypatch, seq, npu, sv_fail=()):
    """seq：切片種類名稱的序列。sv_fail：SenseVoice 丟例外的切片序號 (走 _live_npu_fallback)。"""
    def sv(a, language=None):
        i = int(a[0])
        if i in sv_fail:
            raise RuntimeError("fake sv failure")
        lang, text, _w, emo = K[seq[i]]
        return {"text": text, "raw_text": text, "lang": lang, "emotion": emo, "tokens": ["x"], "timestamps": [0.1]}

    def stt(a, language=None, split_sec=None, task=None):
        i = int(a[0])
        npu.whisper_calls.append((i, npu.llm))
        if npu.llm:
            raise RuntimeError("HAILO_OUT_OF_PHYSICAL_DEVICES (fake：4B 還在 NPU 上)")
        return {"text": K[seq[i]][2], "model": "Whisper-Fake"}
    monkeypatch.setattr(svw.sv_worker, "transcribe", sv)
    monkeypatch.setattr(stw.stt_worker, "transcribe", stt)
    monkeypatch.setattr(vp, "speech_to_text", lambda *a, **k: pytest.fail("錄音中不該走 speech_to_text"))


def _meeting(monkeypatch, seq, *, lazy=True, llm_at_start=None, language="auto", tail_from=None, sv_fail=()):
    """跑一場：lazy＝掛 on_first_need (回呼同步卸 LLM、載好 Whisper)；lazy=False＝90d1718 (開錄就卸 LLM、先載 Whisper)。
    回傳每片的即時稿、sv_out、外語模式、觸發位置、Whisper 呼叫。"""
    npu = _Npu(llm=lazy if llm_at_start is None else llm_at_start)
    _install(monkeypatch, seq, npu, sv_fail)
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    fired, cur = [], [None]
    if lazy:
        def cb():
            fired.append(cur[0])
            npu.llm = False
        guard.on_first_need = cb
    texts, outs, fm, infos = [], [], [], []
    for i in range(len(seq)):
        cur[0] = i
        if tail_from is not None and i >= tail_from:
            guard.tail_only = True
        out, info = {}, {}
        texts.append(vp.speech_to_text_live(_audio(i), "sensevoice", sv_out=out, info_out=info, lang_guard=guard, language=language))
        outs.append({k: out.get(k) for k in ("wtext", "use", "probe_deferred")})
        fm.append(guard.foreign_mode())
        infos.append(info.get("engine", ""))
    return {"texts": texts, "outs": outs, "fm": fm, "fired": fired, "npu": npu, "guard": guard, "infos": infos}


def _seq(*parts):
    out = []
    for kind, n in parts:
        out += [kind] * n
    return out


# ============================================================ 請看 1：觸發點
MEETINGS = {
    # 名稱: (切片序列, 預期觸發的切片序號 (None＝不觸發), 預期 Whisper 次數)
    "zh_all": (_seq(("zh", 20)), None, 0),
    "zh_1en": (_seq(("zh", 10), ("en", 1), ("zh", 9)), 10, 0),
    "zh_2en": (_seq(("zh", 10), ("en", 2), ("zh", 8)), 10, 0),
    "zh_3en": (_seq(("zh", 10), ("en", 3), ("zh", 7)), 10, 3),
    "zh_1ja": (_seq(("zh", 10), ("ja", 1), ("zh", 9)), 10, 0),
    "zh_1ko": (_seq(("zh", 10), ("ko", 1), ("zh", 9)), 10, 0),
    # PC 12-23 修 P239 低1：底噪長度 (SenseVoice 原文去標點 ≤3 字) 的片照舊先記下、但不觸發
    "zh_noise_en": (_seq(("zh", 10), ("noise_en", 1), ("zh", 9)), None, 0),
    "zh_noise_ja": (_seq(("zh", 10), ("noise_ja", 1), ("zh", 9)), None, 0),
    "zh_noise_ko": (_seq(("zh", 10), ("noise_ko", 1), ("zh", 9)), None, 0),
    "ja_all": (_seq(("ja", 20)), 0, 0),
    "ko_all": (_seq(("ko", 20)), 0, 0),
    "en_all": (_seq(("en", 20)), 0, None),
    "yue_all": (_seq(("yue", 12)), 0, None),
    "ms_all": (_seq(("ms", 12)), 0, None),
    "es_all": (_seq(("es", 12)), 0, None),
    "fr_ko_first": (_seq(("fr_ko", 1), ("fr", 11)), 0, None),
}


@pytest.mark.parametrize("name", list(MEETINGS))
def test_p1_no_whisper_call_while_llm_on_npu(monkeypatch, name):
    """不變量：Whisper (比對、補比對) 一定在回呼之後才被叫；LLM 還在 NPU 上時一次都不叫。觸發位置＝第一個要比對或開頭記下的片。"""
    seq, fire_at, n_whisper = MEETINGS[name]
    r = _meeting(monkeypatch, seq)
    assert [c for c in r["npu"].whisper_calls if c[1]] == []
    assert r["fired"] == ([] if fire_at is None else [fire_at])
    if n_whisper is not None:
        assert len(r["npu"].whisper_calls) == n_whisper


@pytest.mark.parametrize("name", ["zh_1en", "zh_2en", "zh_1ja", "zh_1ko", "ja_all", "ko_all"])
def test_p1_fires_but_whisper_never_used(monkeypatch, name):
    """低1 的重現：觸發了 (輪流模式會停預先整理、卸 4B、載 Whisper)，但整場一次都沒用到 Whisper。
    第一、二個要比對的片只先記下 (defer)，要到第 3 個要比對的片才補比對；中文會議只有 1～2 片標 en／ja／ko (含底噪) 時，
    卸 LLM 換不到任何東西，錄完照樣要重載 4B。日／韓文會議和 90d1718 一樣 (現行開錄就卸)。"""
    seq = MEETINGS[name][0]
    r = _meeting(monkeypatch, seq)
    assert len(r["fired"]) == 1 and r["npu"].whisper_calls == []
    assert all(o["wtext"] is None for o in r["outs"])


@pytest.mark.parametrize("name", ["zh_noise_en", "zh_noise_ja", "zh_noise_ko"])
def test_p1_noise_length_slice_does_not_fire(monkeypatch, name):
    """PC 12-23 修 P239 低1：中文會議裡標 en／ja／ko 的底噪 (「.」等 ≤3 字) 不觸發 → LLM 留在 NPU、錄完不必重載。"""
    r = _meeting(monkeypatch, MEETINGS[name][0])
    assert r["fired"] == [] and r["npu"].whisper_calls == []


def test_p1_early_defer_ja_ko_anywhere_not_only_at_start(monkeypatch):
    """「開頭標日／韓先記下」其實不限開頭：wants_early_defer 只看名額 (_deferred_total < DEFER_MAX)，
    中文會議第 60 片才第一次出現標 ja 的片也會觸發 (底噪長度的片 PC 12-23 起不觸發，這裡用真的日文句子)。"""
    seq = _seq(("zh", 60), ("ja", 1), ("zh", 5))
    r = _meeting(monkeypatch, seq)
    assert r["fired"] == [60]


@pytest.mark.parametrize("kind", ["zh", "en", "ja", "ko"])
def test_p1_live_npu_fallback_bypasses_defer_and_skips_like_fixed_zh(monkeypatch, kind):
    """_live_npu_fallback (SenseVoice 這片失敗改用 Hailo Whisper) 不經 defer()：不觸發；LLM 還在 NPU 上時這片不出字，
    和語系固定 zh (LLM 整場留在 NPU) 一樣。90d1718 的語系自動開錄就卸 LLM、先載 Whisper，同一片會出 Whisper 的字。"""
    seq = _seq(("zh", 3), (kind, 1), ("zh", 3))
    lazy = _meeting(monkeypatch, seq, sv_fail={3})
    fixed = _meeting(monkeypatch, seq, sv_fail={3}, lazy=False, llm_at_start=True, language="zh")
    old = _meeting(monkeypatch, seq, sv_fail={3}, lazy=False)
    assert lazy["fired"] == [] and lazy["texts"][3] == "" and "略過" in lazy["infos"][3]
    assert fixed["texts"][3] == "" and "略過" in fixed["infos"][3]
    assert old["texts"][3] == K[kind][2]
    assert lazy["npu"].whisper_calls == [(3, True)]   # 有叫 Whisper (開不了)，不是沒叫


def test_p1_fallback_after_trigger_uses_whisper(monkeypatch):
    """觸發後 (Whisper 已載) SenseVoice 失敗的片照 90d1718 出 Whisper 的字。"""
    seq = _seq(("zh", 2), ("en", 1), ("zh", 2), ("zh", 1))
    r = _meeting(monkeypatch, seq, sv_fail={5})
    assert r["fired"] == [2] and r["texts"][5] == K["zh"][2]


@pytest.mark.parametrize("kind", ["en", "noise_en", "yue"])
def test_p1_tail_only_never_fires_nor_calls_whisper(monkeypatch, kind):
    """錄完 (tail_only) 才出現的要比對片：不觸發、不叫 Whisper (中文會議尾端標 en 的底噪 = 11-18 podcast 例)。"""
    seq = _seq(("zh", 8), (kind, 2))
    r = _meeting(monkeypatch, seq, tail_from=8)
    assert r["fired"] == [] and r["npu"].whisper_calls == []


def test_p1_tail_ja_ko_not_early_deferred(monkeypatch):
    seq = _seq(("zh", 8), ("ja", 1), ("ko", 1))
    r = _meeting(monkeypatch, seq, tail_from=8)
    assert r["fired"] == [] and r["npu"].whisper_calls == []


def test_p1_foreign_mode_implies_fired(monkeypatch):
    """尾端在外語模式下照樣當場比對 (should_probe 先看 foreign_mode)，但外語模式一定是觸發之後才有的票。"""
    seq = _seq(("ms", 8), ("ms", 3))
    r = _meeting(monkeypatch, seq, tail_from=8)
    assert r["fired"] == [0] and r["fm"][-1]
    assert [c for c in r["npu"].whisper_calls if c[1]] == []


def test_p1_first_need_is_always_deferred_not_probed(monkeypatch):
    """觸發的那片一定是先記下 (defer 回 True)：_deferred_total 在觸發前一定是 0。"""
    for kind in ("en", "ja", "ko", "ms", "fr_ko", "noise_en"):
        r = _meeting(monkeypatch, _seq(("zh", 2), (kind, 1)))
        assert r["outs"][2]["probe_deferred"] is True, kind


_KINDS_RAND = ["zh"] * 10 + ["en", "ja", "ko", "yue", "ms", "es", "fr", "noise_en", "noise_ja", "noise_ko"]


def test_p1_random_invariants_and_equivalence_with_eager(monkeypatch):
    """300 場隨機 (SEED_SEQ)：① LLM 在 NPU 上時從不叫 Whisper；② 最多觸發一次；③ 觸發位置＝第一個標 en／yue／ja／ko 的片 (不在尾端)；
    ④ 即時稿、wtext／use、每片外語模式和 90d1718 (開錄就卸) 完全相同 (回呼同步載好 Whisper 的前提下)。"""
    rng = random.Random(SEED_SEQ)
    n_fired = n_never = 0
    for _ in range(300):
        n = rng.randint(4, 30)
        p_main = rng.random()
        seq = [("zh" if rng.random() < p_main else rng.choice(_KINDS_RAND)) for _ in range(n)]
        tail = rng.choice([None, max(1, n - 2)])
        lazy = _meeting(monkeypatch, seq, tail_from=tail)
        eager = _meeting(monkeypatch, seq, lazy=False, tail_from=tail)
        assert [c for c in lazy["npu"].whisper_calls if c[1]] == []
        assert len(lazy["fired"]) <= 1
        first = _expected_first_fire(seq, tail)
        assert lazy["fired"] == ([] if first is None else [first])
        assert lazy["texts"] == eager["texts"] and lazy["outs"] == eager["outs"] and lazy["fm"] == eager["fm"]
        n_fired += bool(lazy["fired"])
        n_never += bool(lazy["fired"]) and not lazy["npu"].whisper_calls
    assert n_fired > 50 and n_never > 0


def _expected_first_fire(seq, tail):
    """PC 12-23 修 P239 低1 後的觸發位置：要比對 (en／yue) 或開頭標日／韓先記下 (名額內) 的片經過 defer()；
    底噪長度的片只先記下時不觸發，名額滿 (這片要當場叫 Whisper) 時照樣觸發；名額滿後標日／韓的片不經過 defer()。
    Mac P241 低1／P242 低1 (PC 12-23)：用掉最後一個 DEFER_MAX 名額的片 (第 DEFER_MAX 個記下的) 不管長度都觸發。"""
    total = 0
    for i, k in enumerate(seq):
        if tail is not None and i >= tail:
            return None
        lang, text = K[k][0], K[k][1]
        early_max = getattr(g, "EARLY_DEFER_MAX", g.DEFER_MAX)   # 疊在 ⑦ 上時開頭標日／韓的名額是 EARLY_DEFER_MAX
        if lang in ("<|en|>", "<|yue|>"):
            if total + 1 >= g.DEFER_MAX or g.need_triggers_npu(text):
                return i
            total += 1
        elif lang in ("<|ja|>", "<|ko|>") and total < early_max:
            if total + 1 >= g.DEFER_MAX or g.need_triggers_npu(text):
                return i
            total += 1
    return None


def test_p1_whisper_probe_with_llm_on_npu_returns_none(monkeypatch):
    """不經 defer() 就叫 whisper_probe_npu (或 4B 被載回後) 時：stt_worker 開不了 NPU → RuntimeError → None，這片照用 SenseVoice、不投票。"""
    npu = _Npu(llm=True)
    _install(monkeypatch, ["ms"], npu)
    assert vp.whisper_probe_npu(_audio(0)) is None and npu.whisper_calls == [(0, True)]


def test_p1_callback_none_same_decisions(monkeypatch):
    """on_first_need 沒掛 (開關關掉) 時 guard 的決定和掛了 no-op 回呼完全相同。"""
    seq = _seq(("ja", 1), ("ms", 6), ("zh", 3), ("en", 4))
    a = _meeting(monkeypatch, seq, lazy=False)
    npu = _Npu(llm=False)
    _install(monkeypatch, seq, npu)
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    guard.on_first_need = lambda: None
    texts = [vp.speech_to_text_live(_audio(i), "sensevoice", sv_out={}, lang_guard=guard) for i in range(len(seq))]
    assert texts == a["texts"] and guard.foreign_mode() == a["guard"].foreign_mode()


class _LockCheckedGuard(g.ForeignLangGuard):
    """_need_fired 換成 property：init 之後的讀寫都要在 _need_lock 裡 (拿掉鎖的突變一定失敗，不靠時間)；
    名字是 A 的執行緒第一次讀時停在 Event (可控交錯)。"""

    def __init__(self, *a, **k):
        self._nf, self._ready = False, False
        self.read_a, self.go_a, self._first_a = threading.Event(), threading.Event(), True
        super().__init__(*a, **k)
        self._ready = True

    @property
    def _need_fired(self):
        if self._ready:
            assert self._need_lock.locked(), "_need_fired 要在 _need_lock 裡讀"
            if threading.current_thread().name == "A" and self._first_a:
                self._first_a = False
                self.read_a.set()
                assert self.go_a.wait(5)
        return self._nf

    @_need_fired.setter
    def _need_fired(self, v):
        if self._ready:
            assert self._need_lock.locked(), "_need_fired 要在 _need_lock 裡寫"
        self._nf = v


def test_p1_fire_callback_outside_need_lock():
    """P239 R9：回呼在 _need_lock 外叫 (單一執行緒：回呼裡鎖是開的)；_need_fired 的讀寫在鎖裡 (property 斷言)。"""
    guard = _LockCheckedGuard(clock=lambda: 0.0)
    seen = []
    guard.on_first_need = lambda: seen.append(guard._need_lock.locked())
    assert guard.defer(_audio(0), "<|en|>", "first slice text", {}) is True
    assert seen == [False]


def test_p1_fire_check_then_set_atomic():
    """P239 R9 (PC 12-23 修)：原本 _fire_first_need 的「看 _need_fired、再設 True」沒有鎖，兩條執行緒同時呼叫會觸發兩次。
    現在：① _need_fired 的讀寫都在 _need_lock 裡 (property 斷言)，回呼在鎖外叫 (回呼裡斷言鎖是開的)；
    ② A 在讀 _need_fired 時停住 (拿著鎖)，B 的 defer 卡在鎖上；放開 A 後 B 看到已觸發 → 回呼只叫 1 次。不靠 sleep。"""
    guard = _LockCheckedGuard(clock=lambda: 0.0)
    calls, errors = [], []
    # (回呼在鎖外叫另見 test_p1_fire_callback_outside_need_lock：這裡 A 放開鎖後 B 會馬上拿到，locked() 不分是誰拿著)
    guard.on_first_need = lambda: calls.append(threading.current_thread().name)
    a = threading.Thread(target=lambda: guard.defer(_audio(0), "<|en|>", "first slice text", {}), name="A", daemon=True)
    a.start()
    assert guard.read_a.wait(5)
    b = threading.Thread(target=lambda: guard.defer(_audio(1), "<|en|>", "second slice text", {}), name="B", daemon=True)
    b.start()
    b.join(0.2)
    assert b.is_alive()            # B 卡在 _need_lock (A 拿著)
    guard.go_a.set()
    a.join(5)
    b.join(5)
    assert not a.is_alive() and not b.is_alive()
    assert calls == ["A"] and errors == [] and guard._deferred_total == 2


# ============================================================ 請看 2：競態 (預先整理 × 觸發時機)
class FakeHailo:
    """假 hailo-ollama＋NPU (輪流模式)：model＝NPU 上的 LLM (4B 或 None)；whisper＝Whisper 開著；重啟會殺掉進行中的串流。"""

    def __init__(self):
        self.model, self.alive, self.whisper = "4B", True, False
        self.gen, self.restarts, self.loads_after_restart = 0, 0, 0
        self.posts = []      # (誰, 第幾代 hailo-ollama, 成功與否)
        self.lock = threading.Lock()

    def request(self, who):
        with self.lock:
            if not self.alive:
                self.posts.append((who, self.gen, False))
                raise httpx.ConnectError("fake hailo-ollama 重啟中")
            if self.model != "4B":
                self.model, self.whisper = "4B", False      # 送 LLM 請求前 _free_npu_for_llm 放開 Whisper，4B 載回 NPU
                if self.restarts:
                    self.loads_after_restart += 1
            self.posts.append((who, self.gen, True))
            return self.gen

    def restart(self):
        with self.lock:
            self.alive, self.model = False, None
            self.gen += 1
            self.restarts += 1
            self.alive = True

    def warm_whisper(self):
        with self.lock:
            if self.model is None:
                self.whisper = True
            return self.whisper

    def npu(self):
        return "whisper" if self.whisper else (self.model or "empty")


class _Gates:
    """在 event loop 裡停住的點：parked[name] (threading.Event) 告訴測試停到了，open(name) 放行。"""

    def __init__(self, loop):
        self.loop = loop
        self.parked = {}
        self._gates = {}

    def _gate(self, name):
        if name not in self._gates:
            self._gates[name] = asyncio.Event()
        return self._gates[name]

    def ev(self, name):
        return self.parked.setdefault(name, threading.Event())

    async def park(self, name):
        gate = self._gate(name)
        self.ev(name).set()
        await gate.wait()

    def open(self, name):
        self.loop.call_soon_threadsafe(self._gate(name).set)


ZH_LINE = "王經理說明教育訓練的預算與報名期限，請李專員下週一前把名單送到人資部，費用由各部門分攤。"
NOTES = ["- 教育訓練：預算與報名期限由王經理說明。\n", "- 名單：李專員下週一前送人資部。\n",
         "- 費用：各部門分攤。\n", "- 報名：人資部統一處理。\n"]


def _premap_factory():
    """從 meeting_minutes.py 取出 _premap_loop (巢狀 async def) 的原始碼，包進工廠函式 exec；curr_preview 改讀 _preview[0]。"""
    tree = ast.parse(MM_SRC)
    node = next(n for n in ast.walk(tree) if isinstance(n, ast.AsyncFunctionDef) and n.name == "_premap_loop")
    src = textwrap.dedent(ast.get_source_segment(MM_SRC, node))
    assert src.count("curr_preview") == 1
    src = src.replace("curr_preview", "_preview[0]")
    body = ("def _factory(self, premap_stop, premap_alt, premap_cpu, llm_released, live_engine, _preview):\n"
            + textwrap.indent(src, "    ") + "\n    return _premap_loop\n")
    ns = dict(mm.__dict__)
    exec(compile(body, "<p239 _premap_loop>", "exec"), ns)
    return ns


class _Self:
    def __init__(self):
        self._premap_prefix, self._premap_notes, self._premap_lang, self._premap_secs = "", [], "", []
        self._cancellation_token = threading.Event()
        self.status = types.SimpleNamespace(metrics={})
        self._premap_task = None


class _Race:
    """一場輪流模式錄音的預先整理＋觸發回呼。stage：預先整理停在哪裡時觸發。"""

    def __init__(self, monkeypatch, stage, fail_first=False):
        self.loop = asyncio.new_event_loop()
        self.th = threading.Thread(target=self.loop.run_forever, daemon=True)
        self.th.start()
        self.hailo = FakeHailo()
        self.gates = _Gates(self.loop)
        self.stage, self.fail_first = stage, fail_first
        self.attempts = 0
        self.free_gate = threading.Event()
        hailo, gates, race = self.hailo, self.gates, self

        class Resp:
            status_code = 200

            def __init__(self, gen):
                self.gen = gen

            async def aread(self):
                return b""

            async def aiter_lines(self):
                if race.stage == "before_first_token":
                    await gates.park("before_first_token")
                for i, line in enumerate(NOTES):
                    if hailo.gen != self.gen:
                        raise httpx.ReadError("fake：hailo-ollama 重啟，串流斷了")
                    yield json.dumps({"message": {"content": line}, "done": False})
                    if i == 1 and race.stage == "streaming":
                        await gates.park("streaming")
                yield json.dumps({"message": {"content": ""}, "done": True})

        class Stream:
            async def __aenter__(self):
                race.attempts += 1
                if race.fail_first and race.attempts == 1:
                    hailo.posts.append(("premap", hailo.gen, False))
                    raise httpx.ConnectError("fake：第一次在第一個字前失敗")
                return Resp(hailo.request("premap"))

            async def __aexit__(self, *a):
                return False

        class Client:
            def __init__(self, *a, **k):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *a):
                return False

            def stream(self, method, url, json=None):
                return Stream()

        fake_httpx = types.SimpleNamespace(AsyncClient=Client, HTTPError=httpx.HTTPError)

        async def fake_sleep(d, *a, **k):
            if d >= 1.0:   # llm_backend 的重試等待 (5 s)
                await gates.park("retry_sleep")
            else:
                await asyncio.sleep(d)
        fake_asyncio = types.SimpleNamespace(**{k: getattr(asyncio, k) for k in dir(asyncio) if not k.startswith("__")})
        fake_asyncio.sleep = fake_sleep

        def free_npu():
            if race.stage == "before_send" and not race.free_gate.is_set():
                gates.ev("before_send").set()
                race.free_gate.wait(10)
        # meeting_minutes 用的 aiter_chat_stream 所在的那份 llm_backend (別的測試會重載 sys.modules 裡的 llm_backend)
        lbg = mm.aiter_chat_stream.__globals__
        monkeypatch.setitem(lbg, "httpx", fake_httpx)
        monkeypatch.setitem(lbg, "asyncio", fake_asyncio)
        monkeypatch.setitem(lbg, "_free_npu_for_llm", free_npu)
        monkeypatch.setattr(npu_share, "alternate_llm_resident", lambda *a, **k: hailo.model == "4B")
        ns = _premap_factory()
        ns["apply_meeting_glossary"] = lambda s: (s, [])
        ns["SUMMARY_PREMAP_POLL_S"] = 0.002
        self.ns = ns
        self.self_ = _Self()
        self.premap_stop = None
        self.llm_released = [False]
        self.preview = [ZH_LINE * 40]   # 約 1,800 字：第一段 1000 字可整理
        self.done = threading.Event()
        self.order = []

    def start_premap(self):
        async def mk():
            self.premap_stop = asyncio.Event()
            loop_fn = self.ns["_factory"](self.self_, self.premap_stop, [True], [False], self.llm_released, "sensevoice", self.preview)
            self.self_._premap_task = asyncio.ensure_future(loop_fn())
            return self.self_._premap_task
        self.task = asyncio.run_coroutine_threadsafe(mk(), self.loop).result(5)

    def fire(self, monkeypatch, cancel=True, release_first=False):
        def ensure():
            self.order.append("release")
            self.done_at_release = self.task.done()
            self.llm_released[0] = True
            self.hailo.restart()

        def warm(guard):
            self.order.append("warm")
            self.hailo.warm_whisper()
            self.done.set()
        monkeypatch.setattr(mm, "_warm_whisper_for_lang_guard", warm)
        guard = g.ForeignLangGuard(clock=lambda: 0.0)
        task_fn = (lambda: self.self_._premap_task) if cancel else (lambda: None)
        if release_first:   # 突變對照：先卸 LLM 再取消
            def ensure2():
                ensure()
            fire = mm.lazy_npu_on_first_need(guard, self.loop, ensure2, task_fn, wait_s=5.0)
        else:
            fire = mm.lazy_npu_on_first_need(guard, self.loop, ensure, task_fn, wait_s=5.0)
        guard.on_first_need = fire
        guard._fire_first_need()
        assert self.done.wait(10)

    def settle(self):
        """放行所有閘門 (沒取消的請求繼續跑：重試、斷線)，等預先整理結束。"""
        self.free_gate.set()
        for name in ("before_first_token", "streaming", "retry_sleep"):
            self.gates.open(name)
        self.preview[0] += ZH_LINE * 40   # 之後還有新的一段可整理

        async def wait():
            await asyncio.wait({self.task}, timeout=5)
        asyncio.run_coroutine_threadsafe(wait(), self.loop).result(10)
        # 重試閘門開了之後可能又停在下一次重試
        for _ in range(3):
            self.gates.open("retry_sleep")
            asyncio.run_coroutine_threadsafe(wait(), self.loop).result(10)

    def close(self):
        self.free_gate.set()
        if not self.task.done():
            self.loop.call_soon_threadsafe(self.task.cancel)
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.th.join(5)


def _run_race(monkeypatch, stage, cancel=True, fail_first=False):
    r = _Race(monkeypatch, stage, fail_first=fail_first)
    try:
        r.start_premap()
        if stage == "after_complete":
            for _ in range(2000):
                if r.self_._premap_notes:
                    break
                threading.Event().wait(0.002)
            assert r.self_._premap_notes
        else:
            assert r.gates.ev(stage).wait(10), stage
        r.fire(monkeypatch, cancel=cancel)
        r.settle()
        return {"npu": r.hailo.npu(), "loads_after_restart": r.hailo.loads_after_restart,
                "posts_after_restart": [p for p in r.hailo.posts if p[1] >= 1],
                "notes": list(r.self_._premap_notes), "prefix": r.self_._premap_prefix,
                "task_done": r.task.done(), "cancelled": r.task.cancelled(), "order": list(r.order),
                "done_at_release": getattr(r, "done_at_release", None)}
    finally:
        r.close()


STAGES = ["before_send", "before_first_token", "retry_sleep", "streaming", "after_complete"]


@pytest.mark.parametrize("stage", STAGES)
def test_p2_trigger_at_each_premap_stage_whisper_wins(monkeypatch, stage):
    """觸發時預先整理在各階段 (送出前、第一個字前、第一次失敗後等重試、串流中、這段寫完等下一段)：
    取消後沒有任何請求送到重啟後的 hailo-ollama，NPU 最後是 Whisper；寫完的段落和前段逐字稿一致。"""
    res = _run_race(monkeypatch, stage, fail_first=(stage == "retry_sleep"))
    assert res["npu"] == "whisper" and res["loads_after_restart"] == 0 and res["posts_after_restart"] == []
    assert res["task_done"] and res["order"] == ["release", "warm"]
    assert res["done_at_release"] is True      # 卸 LLM 時預先整理已經真的結束 (不只是送了 cancel)
    if stage == "after_complete":
        assert len(res["notes"]) == 1 and len(res["prefix"]) > 0
    else:
        assert res["notes"] == [] and res["prefix"] == ""


@pytest.mark.parametrize("stage,reloads", [("before_send", True), ("before_first_token", True), ("retry_sleep", True),
                                           ("streaming", False), ("after_complete", False)])
def test_p2_without_cancel_retry_reloads_4b(monkeypatch, stage, reloads):
    """對照 (證明第 ① 步必要)：回呼不取消預先整理時，送出前／第一個字前／等重試這三個階段的請求會在 hailo-ollama 重啟後
    重試成功 → 4B 載回 NPU、Whisper 被擠掉；串流中 (已出字 → stream interrupted 不重試) 和寫完後 (llm_released 已 True，
    premap_alt_route 回 stop_whisper) 不會。"""
    res = _run_race(monkeypatch, stage, cancel=False, fail_first=(stage == "retry_sleep"))
    assert (res["npu"] == "4B") is reloads
    assert (res["loads_after_restart"] == 1) is reloads


def test_p2_premap_task_cannot_exist_before_callback_wired():
    """「premap task 建立之前就觸發」不會發生：開錄這段在掛 on_first_need 到建 premap task 之間沒有 await (只有巢狀函式裡的)，
    即時切片 (會叫 defer) 要等之後第一個 await 才開始跑；premap_alt 也在那之前設好。"""
    i = MM_SRC.index("lang_guard.on_first_need = lazy_npu_on_first_need(")
    j = MM_SRC.index("self._premap_task = asyncio.create_task(_premap_loop())", i)
    j = MM_SRC.index("self._premap_task = asyncio.create_task(_premap_loop())", j + 1)   # 輪流模式那個
    seg = MM_SRC[i:j]
    li, lj = MM_SRC.count("\n", 0, i) + 1, MM_SRC.count("\n", 0, j) + 1
    tree = ast.parse(MM_SRC)
    outer = min((n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                 and n.lineno <= li and n.end_lineno >= lj), key=lambda n: n.end_lineno - n.lineno)
    awaits = []

    def visit(node):
        for ch in ast.iter_child_nodes(node):
            if isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                continue        # 巢狀函式裡的 await 不在開錄這條路上
            if isinstance(ch, ast.Await) and li <= ch.lineno <= lj:
                awaits.append(ch.lineno)
            visit(ch)
    visit(outer)
    nested = re.findall(r"^\s*async def (\w+)", seg, re.M)
    assert awaits == [] and "_premap_loop" in nested
    assert seg.index("premap_alt = [False]") < seg.index("premap_alt[0] = True")


def test_p2_premap_route_after_release(monkeypatch):
    """llm_released 從背景執行緒改成 True 之後，預先整理下一段的路線不再是 hailo (stop_whisper；PI5_SUMMARY_PREMAP_WHISPER_CPU 預設關)。"""
    assert mm.premap_alt_route("sensevoice", False, "zh", False) == "hailo"
    assert mm.premap_alt_route("sensevoice", True, "zh", False) == "stop_whisper"


def test_p2_callback_returns_immediately_and_runs_in_thread(monkeypatch):
    """回呼本身只開執行緒就回傳：即時切片執行緒不等卸 LLM／載 Whisper。"""
    loop = asyncio.new_event_loop()
    th = threading.Thread(target=loop.run_forever, daemon=True)
    th.start()
    gate, names, done = threading.Event(), [], threading.Event()

    def ensure():
        names.append(threading.current_thread().name)
        gate.wait(10)
    monkeypatch.setattr(mm, "_warm_whisper_for_lang_guard", lambda guard: done.set())
    fire = mm.lazy_npu_on_first_need(g.ForeignLangGuard(clock=lambda: 0.0), loop, ensure, lambda: None)
    fire()
    for _ in range(1000):
        if names:
            break
        threading.Event().wait(0.002)
    assert names == ["lang-guard-npu"] and not done.is_set()
    gate.set()
    assert done.wait(10)
    loop.call_soon_threadsafe(loop.stop)
    th.join(5)


@pytest.mark.filterwarnings("ignore:coroutine .* was never awaited:RuntimeWarning")
def test_p2_cancel_failure_still_releases(monkeypatch, capsys):
    """取消逾時 (event loop 卡住) 也照樣卸 LLM、載 Whisper (比對比預先整理重要)，只印訊息。"""
    loop = asyncio.new_event_loop()   # 沒有在跑的 loop：run_coroutine_threadsafe 的結果等不到

    class T:
        def done(self):
            return False

        def cancel(self):
            pass
    order, done = [], threading.Event()
    monkeypatch.setattr(mm, "_warm_whisper_for_lang_guard", lambda guard: (order.append("warm"), done.set()))
    fire = mm.lazy_npu_on_first_need(g.ForeignLangGuard(clock=lambda: 0.0), loop, lambda: order.append("release"), lambda: T(),
                                     wait_s=0.01)
    fire()
    assert done.wait(10) and order == ["release", "warm"]
    assert "停錄音中預先整理失敗" in capsys.readouterr().out
    loop.close()


# ---------------------------------------------------------------- 錄音中續命 × 觸發的重啟
def _refresh_env(monkeypatch, hailo, restart_hold):
    """真的 npu_share.alt_llm_refresh_while_recording／release_llm_for_recording、llm_backend.prewarm_hailo；
    換掉 requests、systemctl 與 stt_worker.paused (paused 拿著 stt 的鎖，期間 _free_npu_for_llm 要等)。"""
    stt_lock = threading.Lock()
    # npu_share 的函式在呼叫時才 import llm_backend：別的測試 (test_hailo550_env) 會把它從 sys.modules 拿掉重載，
    # 所以要 patch 測試當下 sys.modules 裡的那份
    lb = importlib.import_module("llm_backend")
    monkeypatch.setattr(npu_share, "_reset_state", {"running": False, "last_time": 0.0, "last": None})
    monkeypatch.setattr(lb, "HAILO_KEEP_ALIVE", 1800)
    monkeypatch.setattr(npu_share, "ALT_KEEP_LLM_WARM", True)
    monkeypatch.setattr(npu_share, "shared_group", lambda *a, **k: None)
    monkeypatch.setattr(npu_share, "_llm_released_at", [0.0])
    idle = [1600.0]   # 距 keep_alive 到期 200 s (在 ALT_WARM_MARGIN_S 300 s 內、ALT_WARM_CHECK_S 60 s 外)
    monkeypatch.setattr(lb, "hailo_idle_seconds", lambda: idle[0] if hailo.restarts == 0 else idle[0])
    monkeypatch.setattr(lb, "hailo_model_loaded", lambda *a, **k: hailo.model == "4B")
    monkeypatch.setattr(lb, "is_backend_healthy", lambda *a, **k: hailo.alive)

    def free_npu():
        with stt_lock:          # stt_worker.release 要拿 stt 的鎖 (重啟中 paused 拿著)
            pass
    monkeypatch.setattr(lb, "_free_npu_for_llm", free_npu)

    class R:
        status_code = 200
        text = ""

    def post(url, json=None, timeout=None):
        hailo.request("keep-warm")
        return R()
    monkeypatch.setattr(lb.requests, "post", post)

    def restart():
        restart_hold.wait(10)   # 測試控制重啟什麼時候做完
        hailo.restart()
    monkeypatch.setattr(npu_share, "_restart_hailo_ollama", restart)

    class Paused:
        def __enter__(self):
            stt_lock.acquire()

        def __exit__(self, *a):
            stt_lock.release()
            return False
    monkeypatch.setattr(stw.stt_worker, "paused", lambda: Paused())
    return stt_lock, lb


@pytest.mark.xfail(strict=True, reason="低2：錄音中續命已通過 /api/ps 檢查、送出前觸發的重啟拿著 stt 鎖 → prewarm 等重啟完才送 → 4B 載回 NPU。"
                                       "PC 12-23 在 main 修 (錄音中續命只看 _next_meeting_keeps_llm，語系自動不續命，這條路不會發生)；npu_share 這層的交錯照舊")
def test_p2_keep_warm_refresh_races_trigger_restart(monkeypatch):
    """錄音中續命 (0003 起 SenseVoice＋語系自動也做) 和觸發的重啟交錯：
    ① 續命執行緒：alt_llm_refresh_while_recording 回 True (LLM 還在、快到期、/api/ps 有) → prewarm_hailo 健康檢查通過；
    ② 同時第一個要比對的片觸發 → release_llm_for_recording 進 stt_worker.paused() (拿 stt 鎖) 重啟 hailo-ollama；
    ③ prewarm 的 _free_npu_for_llm 等 stt 鎖 → 重啟完才拿到 → 1 token 請求送到新的 hailo-ollama → 4B 載回 NPU (約 70 s、keep_alive 1800 s)；
    ④ 之後載 Whisper 開不了 NPU，整場外語比對都回 None (外語會議換不了字)。期待：最後 NPU 是 Whisper。"""
    hailo = FakeHailo()
    restart_hold = threading.Event()
    stt_lock, lb = _refresh_env(monkeypatch, hailo, restart_hold)
    rel_done = threading.Event()

    def releaser():
        npu_share.release_llm_for_recording()
        rel_done.set()
    t_rel = threading.Thread(target=releaser, daemon=True)
    # ① 續命判斷通過
    assert npu_share.alt_llm_refresh_while_recording(True) is True
    # ② 觸發：重啟開始 (paused 拿到 stt 鎖)
    t_rel.start()
    for _ in range(1000):
        if stt_lock.locked():
            break
        threading.Event().wait(0.002)
    assert stt_lock.locked()
    # ③ prewarm 在另一條執行緒送 (會卡在 _free_npu_for_llm 等 stt 鎖)
    res = []
    t_pw = threading.Thread(target=lambda: res.append(lb.prewarm_hailo(wait_ready_sec=5.0, timeout=240.0)), daemon=True)
    t_pw.start()
    restart_hold.set()
    assert rel_done.wait(10)
    t_pw.join(10)
    # ④ 回呼接著載 Whisper
    hailo.warm_whisper()
    assert hailo.npu() == "whisper"


def test_p2_keep_warm_after_release_does_not_send(monkeypatch):
    """重啟做完 (_llm_released_at 更新) 之後的續命判斷：LLM 已卸 → 不送 (錄音中不載入)。"""
    hailo = FakeHailo()
    restart_hold = threading.Event()
    restart_hold.set()
    _, lb = _refresh_env(monkeypatch, hailo, restart_hold)
    assert npu_share.release_llm_for_recording() is True
    assert npu_share.alt_llm_refresh_while_recording(True) is False


def test_p2_keep_warm_gap_window_counts(monkeypatch):
    """續命請求在重啟前送達舊的 hailo-ollama (續命 1.6 s 內做完) 不會載回：只有「判斷通過 → 送出」之間被重啟插進來才會。"""
    hailo = FakeHailo()
    restart_hold = threading.Event()
    restart_hold.set()
    _, lb = _refresh_env(monkeypatch, hailo, restart_hold)
    assert npu_share.alt_llm_refresh_while_recording(True) is True
    assert lb.prewarm_hailo(wait_ready_sec=5.0) is True     # 先送完 (舊的 hailo-ollama，4B 本來就在)
    assert npu_share.release_llm_for_recording() is True             # 再觸發
    hailo.warm_whisper()
    assert hailo.npu() == "whisper" and hailo.loads_after_restart == 0


# ============================================================ 開錄接線：從原始碼切出來跑，和 90d1718 的同一段比
_OLD_BLOCK = '''
if lang_guard is not None or live_uses_npu(live_expected):
    _ensure_npu_for_whisper()
if lang_guard is not None:
    lang_guard_hold_task = asyncio.create_task(asyncio.to_thread(_warm_whisper_for_lang_guard, lang_guard))
if (m := _switch_hailo_phase(True)):
    self.status.metrics["hailo_model_live"] = m
elif (m := _hailo_live_preloaded()):
    self.status.metrics["hailo_model_live"] = m
    self.status.metrics["hailo_live_preloaded"] = True
self._start_live_translate(job_id, npu_busy=_live_npu_busy, npu_shared=_live_npu_shared,
                           alt_llm_resident=lambda: not llm_released[0])
if isinstance(self._live_tr, WhisperLiveTranslator):
    _ensure_npu_for_whisper()
'''


def _new_block():
    i = MM_SRC.index("            if live_uses_npu(live_expected) or (lang_guard is not None and not LANG_GUARD_LAZY_NPU):")
    j = MM_SRC.index("            chunk_worker_task = asyncio.create_task(_chunk_stt_worker())", i)
    return textwrap.dedent(MM_SRC[i:j])


class _WLT:
    pass


def _warm_whisper_for_lang_guard(*a):
    return None


def _run_block(block, *, lazy, guard, live_npu, whisper_tr, alt):
    """exec 開錄那段；回傳事件序列與錄音中翻譯的 alt_llm_resident 在「觸發前／後」的值。"""
    ev = []
    llm_released = [False]
    self_ = types.SimpleNamespace(status=types.SimpleNamespace(metrics={}), _premap_task="PREMAP", _live_tr=None)

    def ensure():
        ev.append("ensure")
        if not llm_released[0]:
            llm_released[0] = True
            ev.append("release" if alt else "release(共用不做事)")

    def start_tr(job_id, npu_busy=None, npu_shared=None, alt_llm_resident=None):
        ev.append("start_tr")
        self_._live_tr = _WLT() if whisper_tr else object()
        self_.res = alt_llm_resident
    self_._start_live_translate = start_tr
    self_.res = None

    class _A:
        get_running_loop = staticmethod(asyncio.get_running_loop)

        @staticmethod
        def to_thread(fn, *a):
            return ("to_thread", fn.__name__)

        @staticmethod
        def create_task(x):
            ev.append(("task", x[1]))
            return x

    def lazy_cb(gd, loop, ens, ptask, wait_s=None):
        ev.append("wire_lazy")
        return ("CB", ens, ptask)
    ns = {"live_uses_npu": lambda e: live_npu, "live_expected": "x", "lang_guard": guard, "LANG_GUARD_LAZY_NPU": lazy,
          "_ensure_npu_for_whisper": ensure, "lazy_npu_on_first_need": lazy_cb, "asyncio": _A,
          "_warm_whisper_for_lang_guard": _warm_whisper_for_lang_guard, "_switch_hailo_phase": lambda on: None,
          "_hailo_live_preloaded": lambda: None, "self": self_, "job_id": "J", "_live_npu_busy": None,
          "_live_npu_shared": None, "llm_released": llm_released, "WhisperLiveTranslator": _WLT, "premap_alt": [alt]}
    src = "async def _blk():\n" + textwrap.indent(block, "    ")
    exec(compile(src, "<p239 block>", "exec"), ns)
    asyncio.run(ns["_blk"]())
    res_before = self_.res() if self_.res else None
    cb = getattr(guard, "on_first_need", None)
    ptask = None
    if isinstance(cb, tuple):
        ptask = cb[2]()
        cb[1]()           # 觸發：ensure
    res_after = self_.res() if self_.res else None
    return {"ev": ev, "res_before": res_before, "res_after": res_after, "ptask": ptask, "released": llm_released[0]}


_COMBOS = [(gd, npu_, wtr, alt) for gd in (True, False) for npu_ in (True, False) for wtr in (True, False) for alt in (True, False)]


@pytest.mark.parametrize("gd,live_npu,whisper_tr,alt", _COMBOS)
def test_p6_flag_off_block_equals_90d1718(gd, live_npu, whisper_tr, alt):
    """請看 6：開關關掉時開錄這段和 90d1718 逐組合相同 (卸 LLM、先載 Whisper、錄音中翻譯的 alt_llm_resident)。"""
    new = _run_block(_new_block(), lazy=False, guard=types.SimpleNamespace() if gd else None, live_npu=live_npu,
                     whisper_tr=whisper_tr, alt=alt)
    old = _run_block(_OLD_BLOCK, lazy=False, guard=types.SimpleNamespace() if gd else None, live_npu=live_npu,
                     whisper_tr=whisper_tr, alt=alt)
    assert new == old


@pytest.mark.parametrize("live_npu,whisper_tr", [(False, False), (True, False), (False, True)])
@pytest.mark.parametrize("alt", [True, False])
def test_p5_flag_on_block(live_npu, whisper_tr, alt):
    """開關開著＋語系自動：開錄不卸 LLM、不先載 Whisper (除非即時稿用 NPU 或 Whisper 翻譯)，掛回呼；
    回呼要停的 premap task 只在輪流模式 (premap_alt) 給，共用模式回 None；錄音中翻譯 alt_llm_resident 一律 False。"""
    r = _run_block(_new_block(), lazy=True, guard=types.SimpleNamespace(), live_npu=live_npu, whisper_tr=whisper_tr, alt=alt)
    assert ("task", "_warm_whisper_for_lang_guard") not in r["ev"] and "wire_lazy" in r["ev"]
    assert (r["ev"][0] == "ensure") is live_npu
    assert r["ptask"] == ("PREMAP" if alt else None)
    assert r["res_before"] is False and r["res_after"] is False


def test_p5_flag_on_no_guard_unchanged():
    """沒有 lang_guard (語系固定／Qwen3-ASR)：開關開關都和 90d1718 一樣，錄音中翻譯照 llm_released 判斷。"""
    for lazy in (True, False):
        new = _run_block(_new_block(), lazy=lazy, guard=None, live_npu=False, whisper_tr=False, alt=True)
        old = _run_block(_OLD_BLOCK, lazy=False, guard=None, live_npu=False, whisper_tr=False, alt=True)
        assert new == old and new["res_before"] is True


def test_p5_shared_mode_whisper_warm_moves_to_first_need():
    """共用模式的差別：90d1718 開錄就 hold(600)＋先載 Whisper；開關開著改成第一次要比對才載 (中文會議整場不載)。
    預先整理照常 (回呼拿到的 premap task 是 None)。"""
    old = _run_block(_OLD_BLOCK, lazy=False, guard=types.SimpleNamespace(), live_npu=False, whisper_tr=False, alt=False)
    new = _run_block(_new_block(), lazy=True, guard=types.SimpleNamespace(), live_npu=False, whisper_tr=False, alt=False)
    assert ("task", "_warm_whisper_for_lang_guard") in old["ev"]
    assert ("task", "_warm_whisper_for_lang_guard") not in new["ev"] and new["ptask"] is None


@pytest.mark.parametrize("raw,expect", [(None, True), ("1", True), ("0", False), ("false", False), (" OFF ", False),
                                        ("No", False), ("", True), ("yes", True), ("2", True)])
def test_p6_flag_parsing(monkeypatch, raw, expect):
    """PI5_LANG_GUARD_LAZY_NPU 的讀法 (從原始碼取那一行 eval；不重載模組)：0／false／off／no (不分大小寫、去空白) 關，其餘開；空字串＝開。"""
    line = next(ln for ln in MM_SRC.splitlines() if ln.startswith("LANG_GUARD_LAZY_NPU ="))
    if raw is None:
        monkeypatch.delenv("PI5_LANG_GUARD_LAZY_NPU", raising=False)
    else:
        monkeypatch.setenv("PI5_LANG_GUARD_LAZY_NPU", raw)
    ns = {"os": os}
    exec(line, ns)
    assert ns["LANG_GUARD_LAZY_NPU"] is expect


# ============================================================ main._next_meeting_warm_llm
def _main_fns():
    tree = ast.parse(MAIN_SRC)
    src = "\n\n".join(ast.get_source_segment(MAIN_SRC, n) for n in tree.body
                      if isinstance(n, ast.FunctionDef) and n.name in ("_next_meeting_keeps_llm", "_next_meeting_warm_llm"))
    ns = {}
    exec(compile(src, "<p239 main>", "exec"), ns)
    return ns


@pytest.fixture
def warm_env(monkeypatch):
    import asr_language
    import qwen_worker
    import refine_transcript
    st = {"lang": "auto", "pref": "sensevoice", "tr": "llm", "sv_ok": True, "lazy": True}
    monkeypatch.setattr(asr_language, "load_asr_language", lambda: st["lang"])
    monkeypatch.setattr(vp, "load_live_asr_preference", lambda: st["pref"])
    monkeypatch.setattr(npu_share, "npu_models", lambda: {"live_translate_engine": st["tr"]})
    monkeypatch.setattr(refine_transcript, "check_available", lambda: None if st["sv_ok"] else "沒裝")
    monkeypatch.setattr(qwen_worker, "check_available", lambda e: None)

    def set_lazy(v):
        monkeypatch.setattr(mm, "LANG_GUARD_LAZY_NPU", v)
    set_lazy(True)
    return st, set_lazy


@pytest.mark.parametrize("lang", ["auto", "zh", "ja", "ko", "en", "fr", "ms"])
@pytest.mark.parametrize("pref", ["sensevoice", "whisper", "qwen06"])
def test_main_warm_llm_table(warm_env, lang, pref):
    """_next_meeting_warm_llm＝keeps_llm，或 (開關開著＋語系 auto＋即時稿 SenseVoice＋裝了 SenseVoice＋翻譯不是 Whisper)。開關關掉＝keeps_llm。"""
    import asr_language
    st, set_lazy = warm_env
    st["lang"], st["pref"] = lang, pref
    f = _main_fns()
    keeps = f["_next_meeting_keeps_llm"]()
    eng = asr_language.live_engine_for(pref, lang)
    assert f["_next_meeting_warm_llm"]() is (keeps or (lang == "auto" and eng == "sensevoice"))
    set_lazy(False)
    assert f["_next_meeting_warm_llm"]() is keeps


@pytest.mark.parametrize("what", ["tr_whisper", "sv_missing"])
def test_main_warm_llm_exclusions(warm_env, what):
    st, _ = warm_env
    if what == "tr_whisper":
        st["tr"] = "whisper"
    else:
        st["sv_ok"] = False
    f = _main_fns()
    assert f["_next_meeting_warm_llm"]() is False


def test_main_keep_warm_loop_uses_warm_llm():
    """閒置保溫用 _next_meeting_warm_llm；錄音中續命照舊只看 _next_meeting_keeps_llm (PC 12-23 修 P239 低2：語系自動錄音中不續命，
    續命判斷通過後被觸發的重啟插進來就會把 4B 載回 NPU)。"""
    tree = ast.parse(MAIN_SRC)
    node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_alt_llm_keep_warm_loop")
    src = ast.get_source_segment(MAIN_SRC, node)
    assert src.count("_next_meeting_warm_llm()") == 1
    assert "alt_llm_refresh_while_recording(_next_meeting_keeps_llm())" in src
    assert "alt_llm_warm_needed(_next_meeting_warm_llm()" in src


# ============================================================ 請看 3：外語會議開頭的時間 (假時鐘模型)
SLICE_S = 8.0       # SenseVoice 即時切片長度 (voice_pipeline.LIVE_CHUNK_SEC)
SV_S = 0.3          # SenseVoice 推論 (假設)
WH_S = 0.7          # Whisper 推論一片 (假設)
RESTART_S = 6.5     # 卸 LLM＝重啟 hailo-ollama (PC：6.3–6.8 s)
LOAD_S = 6.0        # 載入 Whisper (PC)
HEF_COLD, HEF_WARM = 15.0, 1.0


def _actions(monkeypatch, seq):
    """真的 guard 跑一次：每片叫了幾次 Whisper (補比對＋當場)、跑完後外語模式、觸發位置。"""
    r = _meeting(monkeypatch, seq)
    per = [0] * len(seq)
    calls = r["npu"].whisper_calls
    # 每片處理時叫了幾次 Whisper：Whisper 一開始就可用、同一個序列再跑一次逐片數 (guard 的決定和上面那次相同)
    npu = _Npu(llm=False)
    _install(monkeypatch, seq, npu)
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    guard.on_first_need = lambda: None
    for i in range(len(seq)):
        before = len(npu.whisper_calls)
        vp.speech_to_text_live(_audio(i), "sensevoice", sv_out={}, lang_guard=guard)
        per[i] = len(npu.whisper_calls) - before
    assert sum(per) == len(calls)
    return per, r["fm"], (r["fired"][0] if r["fired"] else None), r["texts"]


def _timeline(per, fm, fire_at, *, lazy, hef, restart=RESTART_S, extra_restart=0.0):
    """回傳 (第一段字時間, 外語模式成立時間, 最大落後, 落後最大的切片, 追上的切片)。錄音 t=0 開始。
    現行 (lazy=False)：t=0 開始重啟 → 載 Whisper；這次：觸發那片處理完的時間開始。"""
    n = len(per)
    t_ready = None
    if not lazy:
        t_ready = restart + extra_restart + hef + LOAD_S
    prev = 0.0
    first_text = fm_t = None
    lags = []
    for i in range(n):
        end = SLICE_S * (i + 1)
        start = max(end, prev)
        done = start + SV_S
        if lazy and fire_at is not None and i == fire_at:
            t_ready = done + restart + extra_restart + hef + LOAD_S
        if per[i]:
            done = max(done, t_ready) + per[i] * WH_S
        if first_text is None:
            first_text = done
        if fm_t is None and fm[i]:
            fm_t = done
        lags.append(done - end)
        prev = done
    worst = max(range(n), key=lambda k: lags[k])
    caught = next((k for k in range(worst, n) if lags[k] <= SV_S + WH_S + 1e-9), None)
    return {"first": round(first_text, 1), "fm": None if fm_t is None else round(fm_t, 1),
            "lag": round(lags[worst], 1), "worst": worst, "caught": caught}


@pytest.mark.parametrize("kind", ["ms", "es", "fr", "en", "fr_ko_first", "ja", "ko", "zh_mid_en"])
@pytest.mark.parametrize("hef", ["cold", "warm"])
def test_p3_foreign_start_timing_model(monkeypatch, kind, hef):
    """第一段字兩邊相同 (前兩個要比對的片先出 SenseVoice 的字)；外語模式成立、第 3 個要比對的片的落後，這次比現行多
    「觸發那片處理完的時間」(第一片＝8.3 s)。中文會議中段才出現英文：現行早就載好，這次在第 3 片英文時等。"""
    if kind == "fr_ko_first":
        seq = _seq(("fr_ko", 1), ("fr", 11))
    elif kind == "zh_mid_en":
        seq = _seq(("zh", 30), ("en", 8))
    elif kind in ("ja", "ko"):
        seq = _seq((kind, 12))
    else:
        seq = _seq((kind, 12))
    per, fm, fire_at, _texts = _actions(monkeypatch, seq)
    h = HEF_COLD if hef == "cold" else HEF_WARM
    old = _timeline(per, fm, fire_at, lazy=False, hef=h)
    new = _timeline(per, fm, fire_at, lazy=True, hef=h)
    assert new["first"] == old["first"] == SLICE_S + SV_S
    if kind in ("ja", "ko"):
        assert sum(per) == 0 and new == old        # 日／韓文會議不比對：兩邊相同
        return
    assert fire_at is not None and new["lag"] >= old["lag"]
    if kind != "zh_mid_en":
        assert fire_at == 0
        assert new["lag"] - old["lag"] <= SLICE_S + SV_S + 1e-6      # 最多多等「第一片處理完的時間」
    else:
        assert fire_at == 30 and old["lag"] <= SV_S + 3 * WH_S + 1e-6
        assert (new["lag"] > old["lag"]) is (hef == "cold")    # 熱頁快取：第 3 片英文 (第 33 片) 前已載好


def test_p3_numbers_for_report(monkeypatch):
    """報告表用的數字 (馬來文 12 片、冷／熱頁快取)：現行 vs 這次。"""
    seq = _seq(("ms", 12))
    per, fm, fire_at, _ = _actions(monkeypatch, seq)
    assert per[:3] == [0, 0, 3] and fm.index(True) == 2 and fire_at == 0
    cold_old = _timeline(per, fm, fire_at, lazy=False, hef=HEF_COLD)
    cold_new = _timeline(per, fm, fire_at, lazy=True, hef=HEF_COLD)
    warm_old = _timeline(per, fm, fire_at, lazy=False, hef=HEF_WARM)
    warm_new = _timeline(per, fm, fire_at, lazy=True, hef=HEF_WARM)
    # 冷：現行 Whisper 27.5 s 好；第 3 片 (24 s 錄完) 等到 27.5 → 29.6；這次 8.3+27.5=35.8 → 37.9
    assert (cold_old["fm"], cold_new["fm"]) == (29.6, 37.9)
    assert (cold_old["lag"], cold_new["lag"]) == (5.6, 13.9)
    # 熱：現行 13.5 s 好、第 3 片不必等 (24.3+2.1=26.4)；這次 21.8 → 第 3 片 26.4 (不必等)
    assert (warm_old["fm"], warm_new["fm"]) == (26.4, 26.4)
    # 閒置保溫正在載 4B 時開錄 (重啟要約 57 s，12-02 .228 56.8 s)：這次觸發後第 3 片要等到 8.3+57+15+6
    load_new = _timeline(per, fm, fire_at, lazy=True, hef=HEF_COLD, restart=56.8)
    assert load_new["fm"] == pytest.approx(8.3 + 56.8 + 15 + 6 + 2.1, abs=0.05)


# ============================================================ 請看 4：中文會議中段觸發 × 錄音中已預先整理的段
@pytest.mark.parametrize("k_done", [0, 1, 3])
@pytest.mark.parametrize("trigger", ["en", "ja", "ko", "noise_en"])
def test_p4_mid_trigger_premap_reuse(monkeypatch, k_done, trigger):
    """觸發時預先整理已做完 k 段：取消後留下的 k 段和前段逐字稿一致；觸發之後才出現的片 (含錄完補換的外語段) 都在前段之後，
    錄完的逐字稿前段不變 → premap_reusable 為真、沿用 k 段；k=0 不沿用 (全部重做)。錄完要先載 4B (_llm_must_load_now)。"""
    piece = ZH_LINE * 23    # 約 1,000 字一段
    done = [piece] * k_done
    prefix = "".join(done)
    tail_zh = ZH_LINE * 10
    trig_text = {"en": K["en"][1], "ja": K["ja"][1], "ko": K["ko"][1], "noise_en": ""}[trigger]
    # 錄完：觸發片之後如果成了外語模式，retro 換的是有 wtext 的片 (都在觸發之後)
    after = trig_text + "Selamat pagi semua, kita mulakan mesyuarat sekarang." * 3
    transcript = prefix + tail_zh + after
    notes = [f"- 第{i + 1}段重點。" for i in range(k_done)]
    assert mm.premap_reusable(notes, prefix, "zh" if k_done else "", transcript, "zh") is (k_done > 0)
    monkeypatch.setattr(npu_share, "shared_group", lambda *a, **k: None)
    monkeypatch.setattr(npu_share, "alternate_llm_resident", lambda margin_s=120.0: False)
    assert mm._llm_must_load_now({"npu_llm_released": True}) is True


def test_p4_llm_must_load_now_before_release_thread_finishes(monkeypatch):
    """提醒：觸發在錄音最後幾秒 (重啟 6.5 s 還沒做完) 時，錄完算 _llm_must_load_now 的當下 npu_llm_released 還沒設、
    _llm_released_at 也還沒更新 → 若 hailo_idle_seconds 很小 (預先整理剛用過) 會回 False (網頁不寫「先載入」、進度估少約 70 s)。"""
    import time as _t
    lb = importlib.import_module("llm_backend")   # alternate_llm_resident 呼叫時才 import (見 _refresh_env)
    monkeypatch.setattr(npu_share, "shared_group", lambda *a, **k: None)
    monkeypatch.setattr(npu_share, "_llm_released_at", [0.0])
    monkeypatch.setattr(lb, "HAILO_KEEP_ALIVE", 1800)
    monkeypatch.setattr(lb, "hailo_idle_seconds", lambda: 30.0)
    assert mm._llm_must_load_now({}) is False                    # 重啟還沒做完
    monkeypatch.setattr(npu_share, "_llm_released_at", [_t.monotonic()])
    assert mm._llm_must_load_now({}) is True                     # 做完之後


# ============================================================ sv_lang_guard：回呼本身
@pytest.mark.parametrize("kind", ["en", "ja", "ko", "ms"])   # noise_ko (底噪長度) PC 12-23 起不觸發，見 test_p1_noise_length_slice_does_not_fire
def test_guard_fire_once_and_error_swallowed(monkeypatch, capsys, kind):
    lang, text, _w, _e = K[kind]
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    n = []

    def boom():
        n.append(1)
        raise ValueError("fake")
    guard.on_first_need = boom
    assert guard.defer(_audio(0), lang, text, {}, early=lang in g.EARLY_DEFER_LANGS) is True
    assert guard.defer(_audio(1), lang, text, {}) is True
    assert guard.defer(_audio(2), lang, text, {}) is False
    assert n == [1] and "回呼失敗" in capsys.readouterr().out


def test_guard_fire_when_defer_quota_full_still_once():
    """名額滿 (_deferred_total ≥ DEFER_MAX) 之後才掛回呼：第一次 defer (回 False) 照樣觸發一次。"""
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    guard.defer(_audio(0), "<|en|>", "x", {})
    guard.defer(_audio(1), "<|en|>", "x", {})
    n = []
    guard.on_first_need = lambda: n.append(1)
    # 「x」是底噪長度：只先記下時不觸發，但名額滿 (這片要當場叫 Whisper) 時照樣觸發 (PC 12-23 P239 低1 的邊界；mac dr 建議用「x」測)
    assert guard.defer(_audio(2), "<|en|>", "x", {}) is False and n == [1]


def test_guard_disabled_never_fires(monkeypatch):
    """PI5_SV_FOREIGN_GUARD=0 (ENABLED False)：should_probe／wants_early_defer 都不成立 → 不觸發，LLM 整場留著。"""
    monkeypatch.setattr(g, "ENABLED", False)
    seq = _seq(("ms", 5), ("ja", 2))
    r = _meeting(monkeypatch, seq)
    assert r["fired"] == [] and r["npu"].whisper_calls == []


def test_r_tail_hold_none_spawns_stt_child_when_never_fired(monkeypatch):
    """提醒：沒觸發的場次 (中文會議) 整場沒起過 stt_worker 子行程；錄完的 hold(None) (meeting_minutes 錄完／finally) 會先 _ensure()
    起一個子行程 (Popen) 只為了把閒置改回預設。90d1718 開錄就 hold(600, warm) 起好了；語系固定 zh 沒有 guard、不叫 hold。"""
    w = stw.SttWorker()
    spawned = []

    class _Pipe:
        def write(self, b):
            raise BrokenPipeError("fake：不真的起子行程")

        def flush(self):
            pass

    class P:
        stdin = _Pipe()
        stdout = None

        def poll(self):
            return None
    monkeypatch.setattr(w, "_ensure", lambda: spawned.append(1) or P())   # 真的 _call 會先叫 _ensure (Popen)
    assert w._proc is None
    assert w.hold(None) is False
    assert spawned == [1]
    assert "lang_guard_hold_task = asyncio.create_task(asyncio.to_thread(_stt.hold, None))" in MM_SRC


@pytest.mark.parametrize("lang,early", [("<|en|>", False), ("<|ja|>", True), ("<|ko|>", True), ("<|yue|>", False)])
def test_guard_tail_only_direct_defer_no_fire(lang, early):
    """直接叫 defer() (tail_only)：不觸發。錄音流程裡 tail_only 時只有外語模式才會叫 defer，而外語模式一定已觸發過，
    所以「tail_only 也觸發」在 bade9d5 的流程上看不出差別；疊上 ⑦⑧ 有別條路叫 defer 時才會有差 (見報告)。"""
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    n = []
    guard.on_first_need = lambda: n.append(1)
    guard.tail_only = True
    assert guard.defer(_audio(0), lang, "x", {}, early=early) is False and n == []
