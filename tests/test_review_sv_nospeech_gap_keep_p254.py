# -*- coding: utf-8 -*-
"""P254 (agy@mac，2026-12-24)：審候選 ⑬ sv-nospeech-gap-keep (git diff 9def7d7 02515f0) 的重現測試。只報不修。

審查對象：0087 (2324e64，產品＋PC 測試) 與 0088 (02515f0，nospeech_gap_keep 搬到 _pending_lock 外)。修正前＝9def7d7。
報告：~/wrk_herdr_agy/mac_reports/P254-localnote-sv-nospeech-gap-keep.md。
sv_lang_guard 沒有 nospeech_gap_keep 就整檔 skip。

做法：
- 沿用 P228／P232／P236／P240 的 harness (test_review_sv_early_p228 的 m fixture、假 sv_worker／stt_worker；
  test_review_stack_7_8_9_10_p240._run_timed＝真的 speech_to_text_live＋meeting_minutes 切片迴圈與錄完收尾的原始碼，假時鐘)。只 import、不改。
- 「9def7d7 的 keep_overflow」：把 9def7d7 那兩行條件原樣寫在 _OLD_KEEP_SRC，對 m.g 的全域 exec 出函式，monkeypatch 換上 (自動還原)。
  只換這個方法就等於 9def7d7：9def7d7..02515f0 只改了 keep_overflow 和檔尾新增的 NOSPEECH_GAP_KEEP／nospeech_gap_keep。
- 候選修正 (只在測試裡換上)：_cand_keep_evict＝名額滿時日／韓片可以擠掉最新的一片 ⑬ 片 (總數仍 ≤ OVERFLOW_MAX)。
- Whisper 輸出都是假的 (未用真實 Whisper 驗證)。片尾字樣用 hailo_whisper.engine.strip_outro 先清過 (模擬引擎交出的文字)。
- 隨機：random.Random(固定種子)，SEED_S1＝2541、SEED_S3＝2543、SEED_S4＝2544。
- 會失敗的 (審查判定為問題的) 寫 strict xfail；不改 code_dispatcher/、hailo_whisper/、tools/e2e/，也不改 PC 的測試檔。
- 字元：檔案是 UTF-8。日文、韓文、法／西／馬來文直接寫；阿拉伯文、半形片假名、Jamo、全形拉丁、全形空白、零寬字元一律用 \\u 跳脫。
- 測試執行時不呼叫 git，不讀真的錄音、live_asr.json、紀要；人名用「Encik Wang」這類假名。時間一律是假時鐘，不 sleep。
未在 Windows／Pi 驗證；未用真實資料驗證。
"""
import ast
import importlib.util
import random
import re
import textwrap

import pytest

import test_review_sv_early_p228 as T

if "def nospeech_gap_keep(" not in T.GUARD_SRC:
    pytest.skip("這檔只審候選 ⑬ (sv_lang_guard.nospeech_gap_keep)", allow_module_level=True)

import test_review_stack_7_8_9_10_p240 as R  # noqa: E402
from test_review_sv_early_p228 import m  # noqa: E402,F401  (module fixture)

NEU, UNK = T.NEU, T.UNK
NS = "<|nospeech|>"
SEED_S1, SEED_S3, SEED_S4 = 2541, 2543, 2544
AR_W = "\u0633\u0646\u0646\u0627\u0642\u0634 \u062c\u062f\u0648\u0644 \u0627\u0644\u062a\u062f\u0631\u064a\u0628."
W = {"ms": R.MS_W, "es": R.ES_W, "fr": R.FR_W, "ar": AR_W, "en": "We will discuss the training schedule for the sales team."}
FL = {"ms": "Terima kasih semua.", "es": "Vamos a empezar.", "fr": "Merci à tous.",
      "ar": "\u0634\u0643\u0631\u0627 \u0644\u0643\u0645 \u062c\u0645\u064a\u0639\u0627.", "en": "Thank you all."}
FOREIGN = ["ms", "es", "fr", "ar"]
REAL = set(W.values())
EXTRA = {
    "h_ko_ar": ("<|ko|>", T.KO_JUNK, AR_W, NEU),
    "h_ja_ar": ("<|ja|>", T.JA_JUNK, AR_W, NEU),
    "t_ar": ("<|en|>", T.EN_JUNK, AR_W, NEU),
    "zy": ("<|yue|>", "已经加装8只警示灯，并在9月10日前完成全员复训。", "已經加裝8隻警示燈，並在9月10日前完成全員複訓。", NEU),
    "yue_c": ("<|yue|>", "我哋今日開會講吓培訓嘅安排。", "我們今天開會講一下培訓的安排。", NEU),
    "nz_es": ("<|ko|>", "본.", W["es"], UNK),
    "ns_ko_ms": (NS, "나비르손또의 리더.", W["ms"], UNK),        # ⑫：nospeech＋諺文亂碼 (≥4 字) → 當 ko
    # ⑬ nospeech 底噪長度的片
    **{f"gz_{F}": (NS, ".", W[F], UNK) for F in FOREIGN + ["en"]},          # 真的有人講話、SenseVoice 只寫「.」
    **{f"gze_{F}": (NS, "", W[F], UNK) for F in FOREIGN},                   # SenseVoice 空字串
    **{f"gfl_{F}": (NS, "Ah.", FL[F], UNK) for F in FOREIGN + ["en"]},      # 噪音片：Whisper 幻覺成 3 詞通順短句
    "gn_blank": (NS, ".", "", UNK),                                          # 噪音片：Whisper 空字串
    "gn_ty": (NS, ".", "Thank you.", UNK),                                   # 噪音片：Whisper 2 詞短幻覺
    "gn_zh": (NS, ".", None, UNK),                                           # 噪音片：Whisper 寫中文
}
GAP_KINDS = {k for k in EXTRA if k.startswith(("gz_", "gze_", "gfl_", "gn_"))}

_OLD_KEEP_SRC = '''
def keep_overflow(self, audio, sv_lang, sv_text, sv_out):
    with self._pending_lock:
        if (not ENABLED or sv_lang not in EARLY_DEFER_LANGS or self.tail_only or self.foreign_mode()
                or self._deferred_total < EARLY_DEFER_MAX or len(self._overflow) >= OVERFLOW_MAX):
            return False
        self._overflow.append({"audio": audio, "lang": sv_lang, "text": sv_text, "sv_out": sv_out, "t": self._memory.clock()})
    if sv_out is not None:
        sv_out["overflow_kept"] = True
    return True
'''


def _old_keep(g):
    """9def7d7 的 keep_overflow (條件原樣)，用目前這份 sv_lang_guard 的全域 (ENABLED／EARLY_DEFER_MAX／OVERFLOW_MAX…)。"""
    ns = dict(vars(g))
    exec(compile(_OLD_KEEP_SRC, "<keep_overflow 9def7d7>", "exec"), ns)
    return ns["keep_overflow"]


def _cand_keep_evict(g):
    """候選修正 (報告的低1 建議)：⑬ 片照收，但名額滿時標日／韓的名額外片擠掉最新的一片 ⑬ 片 (總數仍 ≤ OVERFLOW_MAX，錄完 Whisper 次數不多)。"""
    def keep_overflow(self, audio, sv_lang, sv_text, sv_out):
        gap = g.nospeech_gap_keep(sv_lang, sv_text)
        with self._pending_lock:
            jk_full = sv_lang in g.EARLY_DEFER_LANGS and self._deferred_total >= g.EARLY_DEFER_MAX
            if not g.ENABLED or not (jk_full or gap) or self.tail_only or self.foreign_mode():
                return False
            if len(self._overflow) >= g.OVERFLOW_MAX:
                gaps = [i for i, it in enumerate(self._overflow) if it.get("gap")]
                if gap or not gaps:
                    return False
                old = self._overflow.pop(gaps[-1])
                if old.get("sv_out") is not None:
                    old["sv_out"]["overflow_kept"] = False
            self._overflow.append({"audio": audio, "lang": sv_lang, "text": sv_text, "sv_out": sv_out,
                                   "t": self._memory.clock(), "gap": gap})
        if sv_out is not None:
            sv_out["overflow_kept"] = True
        return True
    return keep_overflow


@pytest.fixture
def kx(monkeypatch):
    for k, v in EXTRA.items():
        monkeypatch.setitem(R.X, k, v)


def _run(m, monkeypatch, kinds, variant="on", delay=13.0, **kw):
    """variant：on＝02515f0；off＝NOSPEECH_GAP_KEEP False；old＝9def7d7 的 keep_overflow；evict＝候選修正。"""
    with monkeypatch.context() as mp:
        if variant == "off":
            mp.setattr(m.g, "NOSPEECH_GAP_KEEP", False)
        elif variant == "old":
            mp.setattr(m.g.ForeignLangGuard, "keep_overflow", _old_keep(m.g))
        elif variant == "evict":
            mp.setattr(m.g.ForeignLangGuard, "keep_overflow", _cand_keep_evict(m.g))
        return R._run_timed(m, mp, kinds, "post", delay, **kw)


def _garble(run):
    """最後的即時稿裡不是 Whisper 真句子、也不是假幻覺句的段落 (SenseVoice 亂碼／中文等)。"""
    hall = set(FL.values()) | {"Thank you."}
    return sum(1 for s in run.segs if s not in REAL and s not in hall)


def _all(run):
    """逐場比對用：欄位＋時間＋每片的輸出。"""
    return (R._fields(run), [(i, round(t, 3)) for i, t in run.fires], run.fakes.waits, run.lag,
            [{k: o.get(k) for k in ("use", "wtext", "early", "overflow_kept", "probe_deferred")} for o in run.outs])


# =====================================================================================================================
# S0：那種片真的會走到 keep (Mac 補充第一點；PC 自查說法的獨立重現)
# =====================================================================================================================

@pytest.mark.parametrize("F", ["es", "ms", "ar"])
@pytest.mark.parametrize("L", ["ja", "ko"])
def test_s0_v66_shape_reaches_keep_and_inserts(m, monkeypatch, kx, L, F):
    """外語會議開頭 (標 L 的亂碼、nospeech「.」、觸發片×3)：⑬ 開時第 1 片 overflow_kept、錄完補比對叫一次 Whisper、⑦ 插回第 2 段；
    ⑬ 關／9def7d7 時插不回、少一次 Whisper。切片紀錄 (_rec) 掛上，wtext 寫回同一筆。"""
    kinds = [f"h_{L}_{F}", f"gz_{F}", f"t_{F}", f"t_{F}", f"t_{F}"]
    on = _run(m, monkeypatch, kinds, "on")
    assert on.kept == [1] and on.outs[1].get("overflow_kept") and on.outs[1]["_rec"] is on.slices[1]
    assert on.fakes.whisper_calls[on.n_live:] == [1] and on.slices[1]["wtext"] == W[F]
    assert on.loc["n_gap"] == 1 and on.segs[1] == W[F] and on.rec_idx == [0, 1, 2, 3, 4]
    assert on.live_segs == [W[F]] * 4   # 錄音中那片不出字 (sv_is_noise)，錄完才插回
    for v in ("off", "old"):
        r = _run(m, monkeypatch, kinds, v)
        assert r.kept == [] and r.loc["n_gap"] == 0 and r.rec_idx == [0, 2, 3, 4] and "wtext" not in r.slices[1]
        assert len(r.fakes.whisper_calls) == len(on.fakes.whisper_calls) - 1


def test_s0_empty_text_and_branch_order_static():
    """SenseVoice 空字串的 nospeech 片一樣走到 keep：probe_now False → early(g_lang) 只收 ja／ko → elif not probe_now → keep；
    底噪過濾 (sv_is_noise) 在 keep 之後。meeting_minutes：seg_text 空的片走 `elif live_rec.get("src") == "sv"` 那支記 gap。"""
    vp = (T.CD / "voice_pipeline.py").read_text(encoding="utf-8")
    body = vp[vp.index("def _speech_to_text_live("):vp.index("def pick_usb_source(")]
    i_keep = body.index("keep(audio_np, g_lang,")
    assert body.index("elif not probe_now:") < i_keep < body.index("sv_is_noise(text,")
    assert body.index("if not probe_now and defer is not None and early is not None and early(g_lang):") < i_keep
    mm = T.MM_SRC
    i_tok = mm.index('if sv_res.get("tokens") is not None:')
    assert i_tok < mm.index('elif sv_res.get("probe_deferred") or sv_res.get("overflow_kept"):', i_tok)
    i_if = mm.index("if seg_text and seg_text.strip():", i_tok)
    i_else = mm.index('elif live_rec.get("src") == "sv":', i_if)
    assert "live_gap_recs.append((len(live_segments), live_rec))" in mm[i_else:i_else + 200]


def test_s0_empty_text_kept(m, monkeypatch, kx):
    kinds = ["h_ko_es", "gze_es", "t_es", "t_es", "t_es"]
    r = _run(m, monkeypatch, kinds, "on")
    assert r.kept == [1] and r.segs[1] == W["es"] and r.loc["n_gap"] == 1


# =====================================================================================================================
# S1：和 ⑧ 共用 OVERFLOW_MAX (請看 1)
# =====================================================================================================================

def _crowd(L, F, n_noise=1, n_head=10):
    """開場 n_noise 片 nospeech 噪音 (Whisper 空字串)＋開頭 n_head 片標 L 的外語亂碼 (第 7 片起名額外)＋觸發片×4。"""
    return ["gn_blank"] * n_noise + [R._head(L, F)] * n_head + [R._trig(L, F)] * 4


@pytest.mark.parametrize("L,F", [("ja", "es"), ("ko", "ms"), ("en", "fr")])
# 12-24 PC 0089 修好 (候選 D：名額滿時日／韓片擠掉最新一片 ⑬ 片)，原本的 strict xfail 拿掉：P254 低1：⑬ 的噪音片先佔 OVERFLOW_MAX，⑧ 名額外的外語亂碼片留不到，亂碼留在逐字稿 (比 9def7d7 差)
def test_s1_low1_noise_gap_does_not_cost_jako_overflow(m, monkeypatch, kx, L, F):
    """開場 1 片 nospeech 噪音 (錄完 Whisper 空字串、插不回)＋開頭 10 片亂碼：9def7d7 名額外第 7～10 片都留、錄完換掉；
    02515f0 噪音片佔掉 1 個名額，第 10 片的亂碼留著。噪音片不該讓結果比 9def7d7 差。"""
    kinds = _crowd(L, F)
    old = _run(m, monkeypatch, kinds, "old")
    on = _run(m, monkeypatch, kinds, "on")
    assert _garble(on) <= _garble(old)


@pytest.mark.parametrize("L,F", [("ja", "es"), ("ko", "ms"), ("en", "fr")])
def test_s1_low1_mechanism_and_candidate(m, monkeypatch, kx, L, F):
    """低1 的機制 (02515f0 上：噪音片第 0 片就留下 (kept [0, 7, 8, 9])，第 10 片的亂碼留著；錄完 Whisper 次數一樣 4 次，換到的是空字串；
    報告照實列，這裡不斷言錯誤狀態)。候選修正 (日／韓片可以擠掉 ⑬ 片)：亂碼和 9def7d7 一樣、Whisper 次數不多。"""
    kinds = _crowd(L, F)
    old, on, ev = (_run(m, monkeypatch, kinds, v) for v in ("old", "on", "evict"))
    assert old.kept == [7, 8, 9, 10] and old.segs[old.rec_idx.index(10)] in REAL
    assert on.n_after_backfill - on.n_live == old.n_after_backfill - old.n_live == 4
    assert ev.kept == [7, 8, 9, 10] and _garble(ev) == _garble(old) and ev.segs == old.segs
    assert ev.n_after_backfill - ev.n_live == 4


def _s1_meeting(rnd, p, q):
    """請看 1 的隨機模型 (報告「機率怎麼設」)：外語 F 會議、開頭 3～11 片標 ja／ko 的亂碼 (第 7 片起名額外，⑧)、觸發片 4 片、外語 2～8 片。
    外語會議成立前每片以機率 p 變成 nospeech 底噪長度的片：其中比例 q 是真的有人講話 (取代那片，Whisper 寫真句子)，
    其餘是噪音 (插在那片前面；Whisper 空字串 2、「Thank you.」1、3 詞通順幻覺 1 的比例)。沒有開場底噪 (另見 _crowd)。"""
    F = rnd.choice(FOREIGN)
    L = rnd.choice(["ja", "ko"])
    body = [f"h_{L}_{F}"] * rnd.randint(3, 11) + [f"t_{F}"] * 4 + [f"t_{F}"] * rnd.randint(2, 8)
    out = []
    for k in body:
        if not k.startswith("t_") and rnd.random() < p:
            if rnd.random() < q:
                out.append(f"gz_{F}")
                continue
            out.append(rnd.choice(["gn_blank", "gn_blank", "gn_ty", f"gfl_{F}"]))
        out.append(k)
    return out


def test_s1_random_sharing_rates(m, monkeypatch, kx):
    """p＝0.1、q＝0.7 的 60 場 (報告另有 12 組 × 200 場的掃描)：
    - ⑬ 對 9def7d7：多回來的真句子、多出的亂碼都只發生在有 ⑬ 片的場次；亂碼變多的場次一定是 ⑧ 的片少留 (名額被 ⑬ 片佔走)。
    - 候選修正：每場亂碼都不比 9def7d7 多、真句子不比 ⑬ 少，錄完 Whisper 次數和 ⑬ 相同。"""
    rnd = random.Random(SEED_S1)
    n_more_garble = n_more_real = 0
    for i in range(60):
        kinds = _s1_meeting(rnd, 0.1, 0.7)
        d = (0.0, 13.0, 60.0)[i % 3]
        old, on, ev = (_run(m, monkeypatch, kinds, v, d) for v in ("old", "on", "evict"))
        real = [sum(s in REAL for s in r.segs) for r in (old, on, ev)]
        garb = [_garble(r) for r in (old, on, ev)]
        has_gap = any(k in GAP_KINDS for k in kinds)
        if not has_gap:
            assert _all(on) == _all(old) == _all(ev)
            continue
        assert on.fires == old.fires and R._fields(on)["votes"] == R._fields(old)["votes"]
        if garb[1] > garb[0]:
            n_more_garble += 1
            assert set(old.kept) - set(on.kept), kinds    # ⑧ 的片少留
        n_more_real += real[1] > real[0]
        assert garb[2] <= garb[0] and real[2] >= real[1], kinds
        assert ev.n_after_backfill - ev.n_live <= on.n_after_backfill - on.n_live
    assert n_more_real >= 5   # 亂碼變多的場次數 (02515f0 上 60 場有幾場) 寫在報告，不斷言


# 12-24 PC 0089 修好 (候選 D：名額滿時日／韓片擠掉最新一片 ⑬ 片)，原本的 strict xfail 拿掉：P254 低1 (過期的情形)：TTL 已過、錄完不會補的 ⑬ 片錄音中一直佔著 OVERFLOW_MAX，之後的 ⑧ 名額外片一片也留不到
def test_s1_low1_expired_gap_still_holds_slot(m, monkeypatch, kx):
    """開場 4 片噪音 (t＝6～24 s)、很久以後 (> 90 s) 才開始的外語會議：02515f0 kept [0, 1, 2, 3] (4 片都過期、錄完不叫 Whisper)，
    名額外的亂碼片 (第 26、27 片) 留不到、亂碼多 2 段；9def7d7 照留、換掉。"""
    kinds = ["gn_blank"] * 4 + ["zh"] * 16 + ["h_ko_es"] * 8 + ["t_es"] * 4
    old, on = _run(m, monkeypatch, kinds, "old"), _run(m, monkeypatch, kinds, "on")
    assert old.kept == [26, 27]
    assert _garble(on) <= _garble(old)


def test_s1_expired_candidate(m, monkeypatch, kx):
    """同上的序列，候選修正：日／韓片擠掉過期的 ⑬ 片，結果和 9def7d7 一樣。"""
    kinds = ["gn_blank"] * 4 + ["zh"] * 16 + ["h_ko_es"] * 8 + ["t_es"] * 4
    old, ev = _run(m, monkeypatch, kinds, "old"), _run(m, monkeypatch, kinds, "evict")
    assert ev.segs == old.segs and ev.kept == [0, 1, 26, 27]


# =====================================================================================================================
# S2：噪音片的幻覺 (請看 2；假的 Whisper 輸出，未用真實 Whisper 驗證)
# =====================================================================================================================

H = {
    "blank": "",
    "ty": "Thank you.",
    "tfw": "Thanks for watching!",
    "tyfw": "Thank you so much for watching.",
    "tfw_lower": "thank you for watching everyone",
    "es_outro": "¡Gracias por ver el video!",
    "ja_outro": "ご視聴ありがとうございました",
    "ms_outro": "Terima kasih kerana menonton!",
    "ar_outro": "\u0627\u0634\u062a\u0631\u0643\u0648\u0627 \u0641\u064a \u0627\u0644\u0642\u0646\u0627\u0629",
    "gracias": "Gracias.",
    "short2": "Muchas gracias.",
    "zh": "謝謝大家。",
    "tyvm": "Thank you very much.",
    "amara_en": "Subtitles by the Amara.org community",
    "amara_es": "Subtítulos realizados por la comunidad de Amara.org",
    "fluent_es": "Vamos a empezar.",
}
# 三關 (replace_ok／片尾字樣／insert_foreign_gaps 看前後段) 都擋不住的：≥3 個拉丁詞、不在片尾字樣表裡
H_PASS = {"tfw_lower", "tyvm", "amara_en", "fluent_es"}   # amara_es：12-24 起 strip_outro 會拿掉 (_OUTRO_INTL_RE)，不再插回
CTX = {
    "mid": lambda g: ["h_ko_es", "h_ko_es", g, "t_es", "t_es", "t_es", "t_es"],      # 外語會議開頭兩片亂碼之後
    "pre": lambda g: [g, "h_ko_es", "h_ko_es", "t_es", "t_es", "t_es", "t_es"],      # 開場 (外語還沒開口)
    "zh_host": lambda g: ["zh", g, "zh", "t_es", "t_es", "t_es", "t_es", "t_es"],    # 中文主持人兩段之間 (前後段不是外語)
}


@pytest.mark.parametrize("ctx", list(CTX))
@pytest.mark.parametrize("h", list(H))
def test_s2_hallucination_gates(m, monkeypatch, kx, h, ctx):
    """nospeech 噪音片 (SenseVoice「.」) 錄完送 Whisper，假的輸出先過 strip_outro (引擎交出的文字)：
    插回的只有 H_PASS (≥3 個拉丁詞、不是片尾字樣)，而且只在前後段有外語段時 (mid／pre)；中文段之間 (zh_host) 第三關擋下。"""
    from hailo_whisper.engine import strip_outro
    monkeypatch.setitem(R.X, "g_h", (NS, ".", strip_outro(H[h]), UNK))
    kinds = CTX[ctx]("g_h")
    r = _run(m, monkeypatch, kinds, "on")
    gi = kinds.index("g_h")
    assert r.kept == [gi] and r.guard.foreign_mode()
    inserted = gi in r.rec_idx
    assert inserted == (h in H_PASS and ctx != "zh_host")
    if inserted:
        assert r.segs[r.rec_idx.index(gi)] == H[h]


H_AR = {
    "one_word": ("\u0634\u0643\u0631\u0627.", True),                       # 1 個詞、4 個字母
    "two_words": ("\u0634\u0643\u0631\u0627 \u062c\u0632\u064a\u0644\u0627", True),
    "three_letters": ("\u0646\u0639\u0645.", False),                       # 3 個字母 (whisper_verdict 要 ≥4)
    "outro": ("\u0627\u0634\u062a\u0631\u0643\u0648\u0627 \u0641\u064a \u0627\u0644\u0642\u0646\u0627\u0629", False),   # 片尾字樣，strip_outro 清掉
}


@pytest.mark.parametrize("h", list(H_AR))
def test_s2_arabic_short_hallucination_passes(m, monkeypatch, kx, h):
    """提醒：阿拉伯文 (其他文字) 走 whisper_verdict「其他文字過半」那支，不看詞數，≥4 個字母就判外語。
    阿拉伯文會議裡噪音片幻覺成 1～2 個詞也三關全過、插回 (拉丁字母要 ≥3 個詞)。"""
    from hailo_whisper.engine import strip_outro
    text, want = H_AR[h]
    monkeypatch.setitem(R.X, "g_ar_h", (NS, ".", strip_outro(text), UNK))
    kinds = ["h_ko_ar", "h_ko_ar", "g_ar_h", "t_ar", "t_ar", "t_ar", "t_ar"]
    r = _run(m, monkeypatch, kinds, "on")
    assert r.kept == [2] and r.guard.foreign_mode()
    assert (2 in r.rec_idx) is want


def test_s2_same_exposure_after_foreign_mode_preexisting(m, monkeypatch, kx):
    """提醒 (不是 ⑬ 新增的)：外語會議成立之後，nospeech 噪音片 should_probe 就是 True、當場比對；Whisper 寫 3 詞通順幻覺時錄音中就換進即時稿。
    ⑬ 只多了「成立前」的噪音片，每場最多 OVERFLOW_MAX 片。9def7d7 一樣。"""
    kinds = ["h_ko_es", "h_ko_es", "t_es", "t_es", "t_es", "gfl_es", "t_es"]
    for v in ("old", "on"):
        r = _run(m, monkeypatch, kinds, v)
        assert r.kept == [] and r.live_segs[5] == FL["es"] and r.outs[5].get("use") == "whisper"


# =====================================================================================================================
# S3：⑩ 零提前量 (請看 3)：中文／粵語會議的卸 LLM 次數與時機、日／韓／英文會議的 Whisper 次數
# =====================================================================================================================

def _s3_kinds(rnd, lang):
    noise = ["gn_blank", "gn_zh", "gn_ty", "gz_en", "gfl_en"]
    if lang == "zh":
        body = [rnd.choice(["zh", "zh", "zh", "zy", "zh_en", "zh_ko"]) for _ in range(rnd.randint(8, 20))]
    elif lang == "yue":
        body = [rnd.choice(["yue_c", "yue_c", "zy", "zh"]) for _ in range(rnd.randint(8, 20))]
    else:
        body = [{"ja": "ja_ok", "ko": "ko_ok", "en": "en_ok"}[lang]] * rnd.randint(8, 20)
        if rnd.random() < 0.4:
            body[rnd.randrange(len(body))] = rnd.choice(["short", "zh_en"])
    for _ in range(rnd.randint(1, 5)):
        body.insert(rnd.randint(0, len(body)), rnd.choice(noise))
    return body


@pytest.mark.parametrize("lang", ["zh", "yue", "ja", "ko", "en"])
def test_s3_non_foreign_identical_to_9def7d7(m, monkeypatch, kx, lang):
    """每種語言 30 場、每場 1～5 片 nospeech 底噪片：on_first_need 次數、第一次的片號和時間、Whisper 呼叫 (片號、順序)、
    最後的即時稿與存檔，和 9def7d7 逐場相同 (留下的片錄完丟掉)。只多了 overflow_kept 標記。"""
    rnd = random.Random(f"{SEED_S3}-{lang}")
    n_kept = 0
    for i in range(30):
        kinds = _s3_kinds(rnd, lang)
        d = (0.0, 13.0, 60.0)[i % 3]
        old, on = _run(m, monkeypatch, kinds, "old", d), _run(m, monkeypatch, kinds, "on", d)
        assert on.fires == old.fires and on.fakes.whisper_calls == old.fakes.whisper_calls, kinds
        fo, fn = R._fields(old), R._fields(on)
        fo.pop("kept"), fn.pop("kept")
        assert fo == fn and not on.fm_end
        assert all(kinds[i] in GAP_KINDS for i in set(on.kept) - set(old.kept))   # 日／韓會議開頭 > 6 片時 ⑧ 本來就留
        n_kept += bool(on.kept)
    assert n_kept >= 25


def test_s3_keep_never_fires_even_first(m, monkeypatch, kx):
    """整場只有 ⑬ 片 (中文會議開場的底噪)：一直不觸發、不叫 Whisper；P244 test_c1 的前提 (keep_overflow 只在名額滿後才走到，
    所以「keep 也觸發」是死碼) 對 ⑬ 片不成立：換上 P244 的候選修正就會在第 0 片觸發。那條測試的隨機片種沒有 ⑬ 片，所以照過。"""
    import test_review_stack_zerolead_p244 as Z
    kinds = ["gn_blank", "gn_zh", "zh", "zh", "zh", "zh"]
    on = _run(m, monkeypatch, kinds, "on")
    assert on.fires == [] and on.fakes.whisper_calls == [] and on.kept == [0, 1]
    with monkeypatch.context() as mp:
        Z._keep_overflow_fires(m, mp)
        hyp = R._run_timed(m, mp, kinds, "post", 13.0)
    assert [i for i, _ in hyp.fires] == [0]
    assert "_fire_first_need" not in T.GUARD_SRC[T.GUARD_SRC.index("def keep_overflow("):T.GUARD_SRC.index("def overflow_in_window(")]


# =====================================================================================================================
# S4：開關關閉＝9def7d7 (請看 4)
# =====================================================================================================================

@pytest.mark.parametrize("val,want", [("0", False), ("false", False), (" OFF ", False), ("no", False), ("1", True), ("", True),
                                      ("yes", True)])
def test_s4_env_reload(monkeypatch, val, want):
    """PI5_SV_NOSPEECH_GAP_KEEP 另載一份模組 (不放進 sys.modules)：0／false／off／no (不分大小寫、去空白) 關，其他開。"""
    monkeypatch.setenv("PI5_SV_NOSPEECH_GAP_KEEP", val)
    spec = importlib.util.spec_from_file_location(f"sv_lang_guard_p254_{abs(hash(val))}", str(T.CD / "sv_lang_guard.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.NOSPEECH_GAP_KEEP is want and mod.nospeech_gap_keep(NS, ".") is want


def _s4_kinds(rnd):
    t = rnd.random()
    F = rnd.choice(FOREIGN)
    if t < 0.3:
        body = [rnd.choice(["zh", "zh", "zy", "zh_en", "zh_ko"]) for _ in range(rnd.randint(5, 14))]
    elif t < 0.5:
        body = [rnd.choice(["ja_ok", "ko_ok", "en_ok"])] * rnd.randint(5, 14)
    else:
        L = rnd.choice(["ja", "ko"])
        body = ([rnd.choice([f"h_{L}_{F}", f"h_{L}_{F}", "ns_ko_ms", "nz_es"]) for _ in range(rnd.randint(0, 11))]
                + [f"t_{F}"] * rnd.randint(1, 5) + [rnd.choice([f"t_{F}", "short", f"gz_{F}"]) for _ in range(rnd.randint(0, 5))])
    for _ in range(rnd.choice([0, 1, 2, 3, 5])):
        body.insert(rnd.randint(0, len(body)), rnd.choice(["gn_blank", "gn_ty", "gn_zh", f"gz_{F}", f"gze_{F}", f"gfl_{F}"]))
    return body


def test_s4_switch_off_equals_9def7d7_and_on_diffs_only_gap_slices(m, monkeypatch, kx):
    """隨機 120 場 (報告另有 400 場在兩個 archive 複本上逐位元比)：
    - 開關關 (NOSPEECH_GAP_KEEP False) 和 9def7d7 的 keep_overflow：欄位、觸發、等待、每片輸出逐場相同。
    - 開關開：每片輸出不同的只有 ⑬ 的片，或因名額被 ⑬ 片佔走而沒留的日／韓片；票、即時稿、觸發、外語模式都不變。"""
    rnd = random.Random(SEED_S4)
    n_diff = 0
    for i in range(120):
        kinds = _s4_kinds(rnd)
        d = (0.0, 13.0, 60.0)[i % 3]
        tail = (len(kinds) - 1) if i % 5 == 0 else None
        old, off, on = (_run(m, monkeypatch, kinds, v, d, tail_from=tail) for v in ("old", "off", "on"))
        assert _all(off) == _all(old), kinds
        if _all(on) == _all(old):
            continue
        n_diff += 1
        fo, fn = R._fields(old), R._fields(on)
        assert fo["votes"] == fn["votes"] and fo["live"] == fn["live"] and fo["fm_end"] == fn["fm_end"] and on.fires == old.fires
        for j, (a, b) in enumerate(zip(old.outs, on.outs)):
            if {k: a.get(k) for k in ("wtext", "overflow_kept", "use")} != {k: b.get(k) for k in ("wtext", "overflow_kept", "use")}:
                assert kinds[j] in GAP_KINDS or (a.get("overflow_kept") and not b.get("overflow_kept")), (kinds, j)
    assert n_diff >= 20


# =====================================================================================================================
# S5：⑫／⑬／底噪判斷的 4 字邊界 (請看 5)
# =====================================================================================================================

# (原文, ⑫ guard_lang, ⑬ nospeech_gap_keep, sv_is_noise)
EDGE = [
    ("あ、う。", NS, True, True), ("あいう。", NS, True, True), ("あいうえ", "<|ja|>", False, False), ("あいうえ。", "<|ja|>", False, False),
    ("\uff71\uff72\uff73", NS, True, True), ("\uff71\uff72\uff73\uff74", "<|ja|>", False, False),
    ("아이우", NS, True, True), ("아이우에", "<|ko|>", False, False),
    ("\u1100\u1161\u1100", NS, True, True), ("\u1100\u1161\u1100\u1161", "<|ko|>", False, False),
    ("Aha.", NS, True, True), ("Ah ha.", NS, False, False), ("OK.", NS, True, True), ("Okay.", NS, False, False),
    ("123", NS, True, True), ("1234", NS, False, False), ("1あいう", "<|ja|>", False, False), ("あいab", "<|ja|>", False, False),
    ("아이ab", "<|ko|>", False, False), ("中文の", NS, True, True), ("中文中の", NS, False, False),
    ("嗯嗯嗯", NS, True, True), ("嗯嗯嗯嗯", NS, False, False),
    ("\uff21\uff22\uff23", NS, True, True), ("\uff21\uff22\uff23\uff24", NS, False, False),
    ("...", NS, True, True), ("", NS, True, True), ("\u3000", NS, True, True), ("\u200b", NS, True, True), ("_a_b_c_d", NS, False, False),
]


@pytest.mark.parametrize("text,gl,gk,nz", EDGE, ids=[f"e{i:02d}" for i in range(len(EDGE))])
def test_s5_edge_table(m, text, gl, gk, nz):
    """沒有「⑫ 和 ⑬ 都收」；⑬ 收的＝nospeech 的底噪 (sv_is_noise)，一定記 gap。
    「都不收、也不是底噪」的 (≥4 字、假名／諺文不到一半：Ah ha.、Okay.、1234、全形 ABCD、嗯嗯嗯嗯、中文中の) 是 9def7d7 就有的洞：
    外語會議成立前直接出字、不比對 (提醒)。"""
    from refine_transcript import sv_is_noise
    g = m.g
    assert g.guard_lang(NS, text) == gl and g.nospeech_gap_keep(NS, text) is gk
    assert sv_is_noise(text, NS, UNK) is nz and sv_is_noise(text, NS, NEU) is nz
    assert not (gl != NS and gk)


def test_s5_noise_bound_matches_gap_bound(m):
    """⑬ 的「< SHORT_LATIN_MIN_SV_CHARS」和 sv_is_noise 的「≤ SV_NOISE_MAX_CHARS」同一個界線 (4／3)。"""
    from refine_transcript import SV_NOISE_MAX_CHARS
    assert m.g.SHORT_LATIN_MIN_SV_CHARS == SV_NOISE_MAX_CHARS + 1


@pytest.mark.parametrize("text", ["Ah ha.", "Okay.", "\uff21\uff22\uff23\uff24"])
def test_s5_four_latin_nospeech_hole_preexisting(m, monkeypatch, kx, text):
    """提醒：nospeech、≥4 字、不是假名／諺文的片在外語會議成立前出字、不比對、不留音訊，錄完也換不掉 (9def7d7 和 02515f0 一樣)。"""
    monkeypatch.setitem(R.X, "g_4", (NS, text, W["es"], UNK))
    kinds = ["h_ko_es", "g_4", "h_ko_es", "t_es", "t_es", "t_es"]
    for v in ("old", "on"):
        r = _run(m, monkeypatch, kinds, v)
        assert r.kept == [] and r.segs[1] == text and "wtext" not in r.slices[1]


# =====================================================================================================================
# S6：靜態與其他 (請看 6、Mac 補充「其他」)
# =====================================================================================================================

def test_s6_0088_pure_function_outside_lock():
    """0088：nospeech_gap_keep 在 with 之前呼叫一次；函式本體只讀參數與模組常數 (NOSPEECH_GAP_KEEP、SHORT_LATIN_MIN_SV_CHARS) 和 re，
    沒有 self、沒有鎖、沒有寫入 → 搬出鎖外行為不變 (報告另有 2324e64／02515f0 的 400 場逐位元相同)。"""
    tree = ast.parse(T.GUARD_SRC)
    fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "nospeech_gap_keep")
    names = {n.id for n in ast.walk(fn) if isinstance(n, ast.Name)}
    assert names == {"NOSPEECH_GAP_KEEP", "sv_lang", "re", "len", "sv_text", "SHORT_LATIN_MIN_SV_CHARS", "str", "bool"}   # str／bool 是註記
    assert not any(isinstance(n, (ast.Assign, ast.AugAssign, ast.Global, ast.With)) for n in ast.walk(fn))
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "ForeignLangGuard")
    keep = next(f for f in cls.body if isinstance(f, ast.FunctionDef) and f.name == "keep_overflow")
    i_with = next(i for i, st in enumerate(keep.body) if isinstance(st, ast.With))
    calls = lambda st: {ast.unparse(c.func) for c in ast.walk(st) if isinstance(c, ast.Call)}
    before = [st for st in keep.body[:i_with] if isinstance(st, ast.Assign) and "nospeech_gap_keep" in calls(st)]
    assert len(before) == 1 and [ast.unparse(t) for t in before[0].targets] == ["gap"]
    assert "nospeech_gap_keep" not in calls(keep.body[i_with])


def test_s6_gap_after_tail_only_not_kept(m, monkeypatch, kx):
    """錄音結束 (tail_only) 之後的尾端 ⑬ 片不留 (外語會議還沒成立)；之前的照留。外語會議成立後也不留
    (切片流程裡成立後 should_probe 就是 True、走不到 keep；這裡另外直接呼叫 keep_overflow 確認)。"""
    r = _run(m, monkeypatch, ["zh", "gz_es", "zh", "gz_es", "gn_blank"], "on", tail_from=3)
    assert r.kept == [1] and not r.guard.foreign_mode()
    g = m.g
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    guard.tail_only = True
    assert not guard.keep_overflow(None, NS, ".", {})
    guard = g.ForeignLangGuard(clock=lambda: 0.0)
    for _ in range(3):
        guard.decide("<|en|>", "x", W["es"])
    assert guard.foreign_mode() and not guard.keep_overflow(None, NS, ".", {}) and guard._overflow == []


def test_s6_ttl_counts_from_keep_time(m, monkeypatch, kx):
    """⑬ 片的時效和 ⑧ 一樣：留下時的時間 t 起 EARLY_DEFER_TTL (90 s) 內外語會議成立才補。
    STEP 6 s：留下在第 0 片 (t≈6.4)，外語會議在第 k 片成立；k 大到超過 90 s 就不補。
    (近的那場有補比對、寫回 wtext，但前後段是中文，insert_foreign_gaps 的第三關不插回。)"""
    near = ["gz_es"] + ["zh"] * 8 + ["h_ko_es", "h_ko_es", "t_es", "t_es", "t_es"]
    far = ["gz_es"] + ["zh"] * 14 + ["h_ko_es", "h_ko_es", "t_es", "t_es", "t_es"]
    a, b = _run(m, monkeypatch, near, "on", 0.0), _run(m, monkeypatch, far, "on", 0.0)
    assert a.kept == [0] == b.kept
    assert a.guard._foreign_on_times[0] - 6.4 <= m.g.EARLY_DEFER_TTL < b.guard._foreign_on_times[0] - 6.4
    assert a.slices[0].get("wtext") == W["es"] and "wtext" not in b.slices[0] and 0 not in a.rec_idx
    assert a.n_after_backfill - a.n_live == 1 and b.n_after_backfill == b.n_live


def test_s6_backfill_mixed_with_jako_overflow_positions(m, monkeypatch, kx):
    """錄完補比對時 ⑬ 片和 ⑧ 名額外的片混在一起 (照留下順序)：⑬ 片 (沒出字) 照記下的位置插回，⑧ 片 (有亂碼) 原地換字；
    最後的段落照錄音順序 (rec_idx 遞增)、每段都是外語真句子。"""
    kinds = ["h_ko_es"] * 6 + ["h_ko_es", "gz_es", "h_ko_es", "gze_es"] + ["t_es"] * 3
    r = _run(m, monkeypatch, kinds, "on")
    assert r.kept == [6, 7, 8, 9] and r.fakes.whisper_calls[r.n_live:] == [6, 7, 8, 9]
    assert r.rec_idx == list(range(len(kinds))) and r.segs == [W["es"]] * len(kinds)
