# -*- coding: utf-8 -*-
"""P233 (localnote@mac，2026-12-22)：複審 proposal/sv-foreign-start 的 P232 低1／低2 修正＋記片鎖，只報不修。

審查對象：421f87d (＝25ae59b＋PC 16 個 patch)。重點 5deefab (0012 記片鎖)、1c77bf2 (0015 鄰段規則＋插回搬到存檔前)、
421f87d (0016 PC 補測)。報告：mac_reports/P233-localnote-sv-foreign-start-rereview.md。
這個檔只在有 sv_lang_guard._foreignish 的分支上跑 (沒有就整檔 skip)。

做法：
- 沿用 P228 harness (test_review_sv_early_p228：假 sv_worker／stt_worker、假時鐘、PI5_* 清掉) 和 P232 的 _run_real
  (切片迴圈的「寫 live_rec → tail_closed → 出字／沒出字」用 ast 從 meeting_minutes.py 取出來 exec)。兩個都只 import、不改。
- 錄完收尾 (插回 → 存檔) 另用 ast 從 meeting_minutes.py 取「n_gap＝… 到 chunk_worker_done 存檔那個 if」，包成 async 函式跑
  (refine_transcript.save_live_asr、asyncio.to_thread 換成假的；import 句拿掉，假模組放進 globals，不動 sys.modules)。
- 日文、韓文、英文輸入：請看 1～8 每一項都有 (報告附「請看 × 日／韓／英」對照表)；西文、馬來文當外語會議。
- 並行 (請看 5)：用 threading.Event 控制順序 (包一層鎖，在「要拿鎖之前」停住；或 sv_out 換成在寫 probe_deferred 時停住的 dict)，
  每個 wait 都有 timeout=5；不 sleep、不靠時間。時間一律是注入的假時鐘。
- 隨機：random.Random(固定種子)。SEED_RATE＝2331 (外語會議 300 場＋日／韓／英會議 300 場，估鄰段規則擋掉／放進的頻率)；
  SEED_POS＝2333 (300 場，插回位置和照時間排序的真鄰居比對)；SEED_PROP＝2334 (300 場，use 欄和判外語的關係)。
- 會失敗的 (審查判定為問題的) 寫 strict xfail；不改 code_dispatcher/、hailo_whisper/、tools/e2e/，也不改 PC 的測試檔。
- 字元：檔案是 UTF-8。資料字串裡的日文、韓文、中文、帶重音的西文字母 (á、í) 和全形標點直接寫；這個檔沒有全形空白 (U+3000)、
  零寬字元 (U+200B 等)，要用時一律寫 \\u 跳脫。註解與 xfail 理由字串有全形標點。
- 測試執行時不呼叫 git，不讀真的 live_asr.json、紀要、逐字稿；人名用「Wang gerente」「Encik Wang」這類假名。
未在 Windows／Pi 驗證；未用真實資料驗證 (只用自己造的切片文字、合成音訊)。
"""
import ast
import asyncio
import functools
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

pytestmark = pytest.mark.skipif("def _foreignish(" not in T.GUARD_SRC,
                                reason="這檔只審有鄰段規則 (sv_lang_guard._foreignish) 的分支")

WAIT = 5
SEED_RATE = 2331
SEED_POS = 2333
SEED_PROP = 2334
L3 = ["ja", "ko", "en"]
UNK, NEU = T.UNK, T.NEU
HALL2 = "Subtitles by the Amara.org community"   # Whisper 對底噪的幻覺，不在 strip_outro 的片尾字樣表裡 (會留下來)
MSS = ["Kita ada beberapa topik untuk dibincangkan hari ini.", "Topik pertama ialah latihan untuk pasukan jualan.",
       "Selepas itu kita bincang tentang belanjawan projek.", "Encik Wang akan hantar laporan minggu depan."]
X = {"es_short": ("<|en|>", "See, color.", "Sí, claro.", NEU),          # 西文短句：Whisper 只有 2 個字 → 看不出來 (None)
     "ms_short": ("<|en|>", "Yeah, but you.", "Ya, betul.", NEU),       # 馬來文短句 → None
     "yue_en": ("<|yue|>", "我哋 will present 呢個", T.EN, NEU),          # 英文被標 yue：Whisper 寫拉丁字母、sv_lang 不是 en → 判外語
     "en_word": ("<|en|>", "OK.", "OK.", NEU)}                          # 一兩個英文字 → None
for _L in L3:
    X[f"{_L}_noise_h2"] = P.NOISE_SV[_L] + (HALL2, UNK)
    for _i, _s in enumerate(MSS):
        X[f"M{_i}_{_L}"] = P.JUNK_SV[_L] + (_s, NEU)                     # 馬來文被標 ja／ko／en (亂碼) → 判外語
        X[f"NM{_i}_{_L}"] = P.NOISE_SV[_L] + (_s, UNK)                   # 底噪片，Whisper 寫第 i 句馬來文


def _kinds(monkeypatch):
    P._kinds(monkeypatch)
    for k, v in X.items():
        monkeypatch.setitem(T.KINDS, k, v)


def _run(m, monkeypatch, kinds, **kw):
    _kinds(monkeypatch)
    return P._run_real(m, monkeypatch, kinds, **kw)


def _run_old_rule(m, monkeypatch, kinds):
    """e95ef6b 的插回 (沒有鄰段規則)：_foreignish 一律 True ＝ near 永遠有外語段。只換這個模組屬性，測完還原。"""
    with monkeypatch.context() as mp:
        mp.setattr(m.g, "_foreignish", lambda r: True)
        return _run(m, monkeypatch, kinds)


def _clean(m, s):
    return m.su.clean_live_segment(s.strip())


# =====================================================================================================================
# 請看 1：鄰段規則會不會擋掉該插的
# =====================================================================================================================

@pytest.mark.parametrize("lang", L3)
def test_p1_foreign_meeting_supported_stretch_gap_blocked(m, monkeypatch, lang):
    """提醒 (設計取捨)：西文會議中間夾一段日／韓／英文 (Whisper 判支援)，夾在兩段日／韓／英文中間的底噪片、Whisper 寫的是真的西文句子
    → 現在不插 (e95ef6b 會插)。鄰段規則本來就分不出「日／韓／英文段裡的翻譯／幻覺」和「真的西文句子」。"""
    kinds = [lang, f"N0_{lang}", lang, "T1", "T2", "T3"]
    new, old = _run(m, monkeypatch, kinds), _run_old_rule(m, monkeypatch, kinds)
    assert new.fm_end and old.inserted == [1] and new.inserted == []
    assert _clean(m, P.ES[0]) in old.segs and _clean(m, P.ES[0]) not in new.segs


# 底噪片要在外語模式成立前出現才會變成「待插回」：成立後每片都比對，底噪片 decide 判外語就直接用 Whisper 的字 (錄音中進即時稿)。
NO_EVIDENCE = {
    # 前後段是「SenseVoice 亂碼、但沒有判外語的 Whisper 文字」的外語段：
    "short": ["es_short", "{gap}", "es_short"],      # 西文短句 (Whisper 2 個字 → 看不出來)
    "whisper_fail": ["en_fail", "{gap}", "en_fail"],  # 那兩片 Whisper 失敗 (NPU 不能用) → 沒有 wtext
    "zh_unprobed": ["zh_es", "{gap}", "zh_es"],       # 外語模式前標 zh 的西文片不比對 → 沒有 wtext
}


@pytest.mark.xfail(strict=True, reason="P233 低1：純外語會議裡，插回位置前後段剛好是短句 (Whisper 字少、判看不出來) 或 Whisper 沒比對成功的段 "
                                       "(沒有 wtext)，鄰段規則把它們當成「SenseVoice 支援的段」→ 真的西文句子插不回 (e95ef6b 會插)")
@pytest.mark.parametrize("case", sorted(NO_EVIDENCE))
@pytest.mark.parametrize("lang", L3)
def test_p1_low1_no_evidence_neighbors_block_real_sentence(m, monkeypatch, lang, case):
    gap = f"N1_{lang}"
    kinds = [k.format(gap=gap) for k in NO_EVIDENCE[case]] + ["T2", "T3", "T4"]
    run = _run(m, monkeypatch, kinds)
    assert run.fm_end
    assert 1 in run.inserted and _clean(m, P.ES[1]) in run.segs


@pytest.mark.parametrize("lang", L3)
def test_p1_low1_detail_neighbors_and_old_behaviour(m, monkeypatch, lang):
    """低1 的細節 (會過)：e95ef6b 三種都插；421f87d 三種都不插。鄰段的狀態：短句＝有 wtext、判 None；Whisper 失敗＝沒有 wtext；
    標 zh＝外語模式前沒比對、沒有 wtext。zh 那種錄完 retro 也換不掉 (即時稿留中文亂碼)。"""
    g = m.g
    for case, why in (("short", "None"), ("whisper_fail", "nowtext"), ("zh_unprobed", "nowtext")):
        kinds, gi = [k.format(gap=f"N1_{lang}") for k in NO_EVIDENCE[case]] + ["T2", "T3", "T4"], 1
        new, old = _run(m, monkeypatch, kinds), _run_old_rule(m, monkeypatch, kinds)
        assert gi in old.inserted and gi not in new.inserted, kinds
        nb = [new.slices[gi - 1], new.slices[gi + 1]]
        for r in nb:
            assert not g._foreignish(r)
            if why == "None":
                assert r.get("wtext") and g.whisper_verdict(r["lang"], r["text"], r["wtext"]) is None
            else:
                assert not r.get("wtext")
        if kinds[0] == "zh_es":
            assert "嗯那個就是" in new.segs                     # 標 zh 的西文片 retro 換不掉


def _rand_foreign(rng, lang):
    pool = ([f"J{i}_{lang}" for i in range(8)] + [f"M{i}_{lang}" for i in range(4)] + [f"T{i}" for i in range(8)]
            + [f"N{i}_{lang}" for i in range(8)] + [f"NM{i}_{lang}" for i in range(4)]
            + ["es_short", "ms_short", "en_fail", "zh_es", "en_word"] + [lang] * 3)
    return [rng.choice(pool) for _ in range(rng.randint(6, 20))]


def _rand_supported(rng, lang):
    pool = [lang] * 14 + ["en_acc", "yue_en", "en_word", f"{lang}_noise_h2", f"{lang}_noise_tr", "en_noise_tr", "zh"]
    if lang == "en":
        pool += ["ko_en", "ja_en"]
    return [rng.choice(pool) for _ in range(rng.randint(6, 20))]


def _why(g, r):
    w = r.get("wtext")
    if not w:
        return "no_wtext"
    return "verdict_" + str(g.whisper_verdict(r.get("lang", ""), r.get("text", ""), w))


def test_p1_p2_random_rates(m, monkeypatch, capsys):
    """SEED_RATE：外語會議模型 300 場 (日／韓／英各 100；西／馬來文為主，夾日／韓／英文、短句、Whisper 失敗、標 zh、底噪片)、
    日／韓／英會議模型 300 場 (夾口音英文、標 yue 的英文、一兩個英文字、底噪幻覺／翻譯)。每場跑 421f87d 和「沒有鄰段規則」(e95ef6b 的插回)。
    印出統計 (報告的數字)，斷言只放寬鬆的上下限。"""
    g = m.g
    rng = random.Random(SEED_RATE)
    st = {"foreign": {}, "supported": {}}
    for n in range(300):
        lang = L3[n % 3]
        for model, fn in (("foreign", _rand_foreign), ("supported", _rand_supported)):
            kinds = fn(rng, lang)
            new, old = _run(m, monkeypatch, kinds), _run_old_rule(m, monkeypatch, kinds)
            assert set(new.inserted) <= set(old.inserted)                 # 鄰段規則只會擋，不會多插
            s = st[model].setdefault(lang, {"n": 0, "fm": 0, "old": 0, "new": 0, "mt_old": 0, "mt_new": 0, "allowed": 0,
                                            "mt_new_not_allowed": 0, "why": {}})
            s["n"] += 1
            s["fm"] += new.fm_end
            s["old"] += len(old.inserted)
            s["new"] += len(new.inserted)
            s["mt_old"] += bool(old.inserted)
            s["mt_new"] += bool(new.inserted)
            s["allowed"] += new.guard.extra_backfill_allowed()
            s["mt_new_not_allowed"] += bool(new.inserted) and not new.guard.extra_backfill_allowed()
            for i in old.inserted:
                if i in new.inserted:
                    continue
                p = next(p for p, r in new.gaps if r is new.slices[i])
                key = "+".join(sorted(_why(g, new.live_recs[j]) for j in (p - 1, p) if 0 <= j < len(new.live_recs)))
                s["why"][key] = s["why"].get(key, 0) + 1
    with capsys.disabled():
        print("\n[P233 rates]", json.dumps(st, ensure_ascii=False, sort_keys=True))
    fo = {k: sum(v[k] for v in st["foreign"].values()) for k in ("old", "new", "mt_old", "mt_new")}
    su = {k: sum(v[k] for v in st["supported"].values()) for k in ("old", "new", "mt_old", "mt_new", "mt_new_not_allowed")}
    assert fo["old"] - fo["new"] >= 10                 # 外語會議：真的句子被擋掉 (低1)
    assert su["new"] >= 5 and su["mt_new_not_allowed"] >= 3   # 日／韓／英會議：還是有誤插，而且不用過 2 片門檻 (低2)
    assert su["new"] < su["old"]                      # 鄰段規則確實擋掉一部分 (P232 低1 部分修好)


# =====================================================================================================================
# 請看 2：鄰段規則會不會放進不該插的 (日／韓／英文會議、外語模式誤成立)
# =====================================================================================================================

@pytest.mark.xfail(strict=True, reason="P233 低2：日／韓／英文會議外語模式誤成立時，底噪幻覺 (不在片尾字樣表的「Subtitles by the Amara.org "
                                       "community」) 緊鄰一片判外語的段 (標 yue 的英文) → 照插到即時稿；PC 只把「英文被標 ko」記成已知限制")
@pytest.mark.parametrize("lang", L3)
def test_p2_low2_halluc_next_to_foreign_verdict_segment_inserted(m, monkeypatch, lang):
    kinds = ["yue_en", f"{lang}_noise_h2", lang, "en_acc", "yue_en", lang, "en_acc", lang]
    run = _run(m, monkeypatch, kinds)
    assert HALL2 not in run.segs


@pytest.mark.parametrize("lang", L3)
def test_p2_low2_detail(m, monkeypatch, lang):
    """低2 的細節 (會過)：同一場錄完是外語模式 (標 yue 的英文、口音英文投外語票)；幻覺片在第 0 段 (標 yue 的英文) 後面 → 插；
    HALL2 不在 strip_outro 的表裡 (產品不會先清掉)。插回不看 P231 的 2 片門檻 (extra_backfill_allowed)；隨機模型裡沒過門檻也插的場次見 test_p1_p2_random_rates。"""
    import sys
    sys.path.insert(0, str(T.ROOT))
    from hailo_whisper.engine import strip_outro
    assert strip_outro(HALL2) == HALL2 and strip_outro(P.HALLUC) == ""
    kinds = ["yue_en", f"{lang}_noise_h2", lang, "en_acc", "yue_en", lang, "en_acc", lang]
    run = _run(m, monkeypatch, kinds)
    assert run.fm_end and run.inserted == [1] and run.segs[1] == HALL2
    assert m.g._foreignish(run.slices[0]) and run.slices[0].get("use") is None   # 第 0 段沒換字 (外語模式還沒成立)，靠 wtext 判外語


@pytest.mark.parametrize("lang", L3)
def test_p2_translation_next_to_accented_english_inserted(m, monkeypatch, lang):
    """低2 的另一種 (會過)：Whisper 把小聲的日／韓／英文翻成英文的底噪片 (標 en)，緊鄰口音英文 (判外語) → 插。"""
    kinds = ["en_acc", "en_noise_tr", lang, "yue_en", lang, "en_acc", lang]
    run = _run(m, monkeypatch, kinds)
    if lang != "en":
        assert run.fm_end and run.inserted == [1] and run.segs[1] == P.TR_EN
    else:   # 英文會議：真英文投「支援」票，這場錄完不是外語模式 → 不插 (英文會議的情形見 test_p8_known_limit_wider_than_english_ko)
        assert not run.fm_end and run.inserted == []


# =====================================================================================================================
# 請看 3：位置計算 (k = min(pos + n, len(segments)))
# =====================================================================================================================

@pytest.mark.parametrize("lang", L3)
def test_p3_blocked_gap_then_later_gap_position(m, monkeypatch, lang):
    """前面一片被鄰段規則擋掉 (夾在兩段日／韓／英文中間，不算進 n)，後面另一個位置的片 (第 7 片，夾在 T6 和第 8 片中間)
    照記下的位置插；被擋的片也算進 n 的話會插到第 8 片後面。真英文 (en) 投支援票，讓外語模式晚一點才成立 (第 7 片還是待插回)。"""
    kinds = [lang, f"N1_{lang}", lang, "en", "en", "en", "T6", "N7_en", "T0", "T1", "T2", "T3"]
    new, old = _run(m, monkeypatch, kinds), _run_old_rule(m, monkeypatch, kinds)
    assert new.fm_end and old.inserted == [1, 7] and new.inserted == [7]
    assert new.rec_idx == sorted(new.rec_idx) and new.rec_idx.index(7) == new.rec_idx.index(6) + 1


@pytest.mark.parametrize("lang", L3)
def test_p3_same_position_blocked_run_and_inserted_run(m, monkeypatch, lang):
    """同位置的幾片共用同一組前後段：夾在兩段日／韓／英文中間的兩片一起擋 (e95ef6b 兩片都插)；
    開頭兩片接在判外語的段前面 → 一起插 (照時間順序，見 test_p8_known_limit_wider_than_english_ko)。"""
    kinds = [lang, lang, "N0_en", "N1_en", lang, "T5", "T6", "T7"]
    new, old = _run(m, monkeypatch, kinds), _run_old_rule(m, monkeypatch, kinds)
    assert new.fm_end and old.inserted == [2, 3] and new.inserted == []
    assert old.rec_idx == sorted(old.rec_idx)


def _oracle_time_neighbors(m, run):
    """不看 pos 的算法：照切片時間 (片號) 找插回當下的前一個輸出段 (原本的段或已插回的片) 和後一個原本的段。"""
    g, su = m.g, m.su
    orig = [i for i in run.live_idx]
    idx = {id(s): i for i, s in enumerate(run.slices)}
    pre = {id(r): r.get("use") for r in run.slices}
    pre.update(run.pre_use)
    ins = []

    def fish(i):
        r = run.slices[i]
        if i in ins:
            return True
        return (r.get("use") == "whisper" and i not in [idx[id(x)] for _p, x in run.gaps]) or (
            bool(r.get("wtext")) and g.whisper_verdict(r.get("lang", ""), r.get("text", ""), r["wtext"]) == "foreign")
    for _p, r in run.gaps:
        gi = idx[id(r)]
        w = r.get("wtext")
        if not w or r.get("src") != "sv" or run.pre_use[id(r)] == "whisper":
            continue
        if g.whisper_verdict(r.get("lang", ""), r.get("text", ""), w) != "foreign":
            continue
        t = su.clean_live_segment(w.strip())
        if not t or t in ("-", ",", "，", "。", "、"):
            continue
        out = sorted(orig + ins)
        before = [i for i in out if i < gi]
        after = [i for i in out if i > gi]
        near = ([before[-1]] if before else []) + ([after[0]] if after else [])
        if near and not any(fish(i) for i in near):
            continue
        ins.append(gi)
    return ins


def test_p3_random_positions_match_time_neighbors(m, monkeypatch):
    """SEED_POS 300 場 (日／韓／英各 100，兩種模型輪流)：插回的片＝照時間找真鄰居算的；段落照時間排序；
    最後每片插回的段，前一段一定是時間上的前一個輸出段。"""
    rng = random.Random(SEED_POS)
    n_ins = n_blk = 0
    for n in range(300):
        lang = L3[n % 3]
        kinds = (_rand_foreign if n % 2 == 0 else _rand_supported)(rng, lang)
        run = _run(m, monkeypatch, kinds)
        exp = _oracle_time_neighbors(m, run) if run.fm_end else []
        assert run.inserted == exp, kinds
        assert run.rec_idx == sorted(set(run.rec_idx)) and len(run.segs) == len(run.recs)
        n_ins += len(run.inserted)
        if run.fm_end:
            n_blk += len(_run_old_rule(m, monkeypatch, kinds).inserted) - len(run.inserted)
    assert n_ins >= 40 and n_blk >= 10


def test_p3_live_segments_only_append_during_recording():
    """請看 3 的前提：錄音中 live_segments／live_seg_recs 只會 append (錄音中補換只改字)；增減段只有錄完的 insert_foreign_gaps。
    (錄音中有別的地方插／刪段的話，記下的 pos 就不是插回位置。)"""
    fn = T._pipeline_fn()
    ops = []
    for node in ast.walk(fn):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name) \
                and node.func.value.id in ("live_segments", "live_seg_recs"):
            ops.append((node.func.value.id, node.func.attr))
        targets = (node.targets if isinstance(node, ast.Delete) else [node.target] if isinstance(node, ast.AugAssign)
                   else [t for t in node.targets if isinstance(t, ast.Subscript) and isinstance(t.slice, ast.Slice)]
                   if isinstance(node, ast.Assign) else [])
        for t in targets:
            src = ast.unparse(t)
            assert not src.startswith(("live_segments", "live_seg_recs")), src
    assert sorted(set(ops)) == [("live_seg_recs", "append"), ("live_segments", "append")]
    g_src = T.GUARD_SRC[T.GUARD_SRC.index("def retro_foreign_segments("):T.GUARD_SRC.index("def _foreignish(")]
    assert ".insert(" not in g_src and ".pop(" not in g_src and "del " not in g_src


# =====================================================================================================================
# 請看 4：低2 搬家 (插回在 save_live_asr 之前)
# =====================================================================================================================

class _DropImports(ast.NodeTransformer):
    def visit_Import(self, node):
        return ast.Pass()

    visit_ImportFrom = visit_Import


@functools.lru_cache(maxsize=None)
def _save_block():
    """從 meeting_minutes.py 取「含 n_gap＝insert_foreign_gaps(…) 的那一句」到「chunk_worker_done 存檔那個 if」(同一層)。
    存檔的 if 用 save_live_asr＋LIVE_ASR_SUFFIX 找；n_gap 不在同一層 (例如被包進存檔的 if) 時只取存檔的 if。"""
    fn = T._pipeline_fn()
    for parent in ast.walk(fn):
        for field in ("body", "orelse", "finalbody"):
            body = getattr(parent, field, None)
            if not isinstance(body, list):
                continue
            for j, st in enumerate(body):
                if isinstance(st, ast.If) and "chunk_worker_done.is_set()" in ast.unparse(st.test) \
                        and "LIVE_ASR_SUFFIX" in ast.unparse(st):
                    i = next((i for i in range(j) if isinstance(body[i], ast.Assign)
                              and any(getattr(t, "id", "") == "n_gap" for t in body[i].targets)), j)
                    stmts = [_DropImports().visit(ast.parse(ast.unparse(s)).body[0]) for s in body[i:j + 1]]
                    src = "async def _end():\n" + textwrap.indent("\n".join(ast.unparse(s) for s in stmts), "    ") \
                          + "\n    return dict(locals())\n"
                    return src
    raise AssertionError("找不到存檔的 if")


def _run_save_block(m, run, done, insert=None):
    """接著 _run_real(stop_before=全部) 的 ns 跑錄完收尾的「插回 → 存檔」。回傳 (locals, 存的 slices (JSON 來回一次), print)。"""
    saved, printed = [], []

    def save_live_asr(raw, slices, pos, suffix, lang):
        saved.append(json.loads(json.dumps(list(slices), ensure_ascii=False)))
        return "/fake/x" + suffix

    async def to_thread(f, *a, **k):
        return f(*a, **k)
    ns = dict(run.ns)
    ev = threading.Event()
    if done:
        ev.set()
    ns.update(chunk_worker_done=ev, live_asr_slices=run.slices, live_asr_pos=16000 * len(run.slices), raw_ogg="/fake/x.ogg",
              refine_transcript=types.SimpleNamespace(save_live_asr=save_live_asr, LIVE_ASR_SUFFIX=".live_asr.json",
                                                      LIVE_WHISPER_SUFFIX=".live_whisper.json"),
              asyncio=types.SimpleNamespace(to_thread=to_thread), sv_supported=lambda lg: True,
              print=lambda *a, **k: printed.append(" ".join(str(x) for x in a)))
    if insert is not None:
        ns["insert_foreign_gaps"] = insert
    exec(compile(_save_block(), "<meeting_minutes end save>", "exec"), ns)
    loc = asyncio.run(ns["_end"]())
    return loc, saved, printed


def _kinds_p4(lang):
    return [f"{lang}_noise_es", P.JUNK[lang]] + [P.JUNK[lang]] * 4 + ["en_es"] * 3


@pytest.mark.parametrize("lang", L3)
def test_p4_saved_file_has_inserted_use(m, monkeypatch, lang):
    """低2 修好 (會過)：切片都轉完時，插回在存檔前 → 存檔裡第 0 片 use＝whisper；分階段 CER (stage_cer.sv_stages) 從存檔重組就有那句。"""
    monkeypatch.syspath_prepend(str(T.E2E))
    import stage_cer
    kinds = _kinds_p4(lang)
    run = _run(m, monkeypatch, kinds, stop_before=len(kinds))
    loc, saved, _ = _run_save_block(m, run, done=True)
    assert loc["n_gap"] == 1 and len(saved) == 1
    assert saved[0][0].get("use") == "whisper" and saved[0][0]["wtext"] == T.ES_WH
    s1 = stage_cer.sv_stages(saved[0], None)[0]["S1"]
    n_use = sum(1 for x in saved[0] if x.get("use") == "whisper")
    assert n_use >= 2 and s1.count(T.ES_WH.rstrip(".")) == n_use   # 錄音中換字的段＋插回那片用 wtext (錄完 retro 的段存檔沒有 use，見請看 9)


@pytest.mark.parametrize("lang", L3)
def test_p4_timeout_still_inserts_without_saving(m, monkeypatch, lang):
    """尾端逾時沒轉完 (chunk_worker_done 沒 set)：不存檔，但插回照做 (即時稿／紀要有那句)；和 e95ef6b 一樣 (插回本來就不看 done)。"""
    kinds = _kinds_p4(lang)
    run = _run(m, monkeypatch, kinds, stop_before=len(kinds))
    loc, saved, printed = _run_save_block(m, run, done=False)
    assert loc["n_gap"] == 1 and saved == [] and run.ns["live_segments"][0] == T.ES_WH
    assert any("插回 1 段" in p for p in printed)


@pytest.mark.parametrize("lang", L3)
def test_p4_insert_exception_skips_save(m, monkeypatch, lang):
    """提醒：insert_foreign_gaps 拋例外時，現在連存檔也跳過 (例外往外丟到外層 except)；e95ef6b 插回在存檔後，存檔照存。"""
    kinds = _kinds_p4(lang)
    run = _run(m, monkeypatch, kinds, stop_before=len(kinds))

    def boom(*a, **k):
        raise KeyError("wtext")
    with pytest.raises(KeyError):
        _run_save_block(m, run, done=True, insert=boom)


def test_p4_static_order_and_paths():
    """插回 (n_gap) 的位置：sv／qwen shutdown 之後、存檔 if 之前、同一層 (不在 chunk_worker_done 的 if 裡)、錄完 retro 之前；
    外層 finally 不插回 (不會插兩次)。提醒：插回現在在「if self._cancellation_token.is_set(): return」(PHASE 2) 之前 → 取消的場次也會插、
    印「插回 n 段」(不影響輸出，e95ef6b 取消時不插)。"""
    src = T.MM_SRC
    i_gap = src.index("n_gap = insert_foreign_gaps(")
    i_shut = src.index("await asyncio.to_thread(qwen_worker.qwen_worker.shutdown)")
    i_save = src.index("refine_transcript.save_live_asr, raw_ogg, live_asr_slices")
    i_cancel = src.index("# --- PHASE 2: Transcribe Finalization ---")
    i_retro = src.index("n_retro = retro_foreign_segments(lang_guard, live_segments, live_seg_recs, clean_live_segment)")
    assert i_shut < i_gap < i_save < i_cancel < i_retro
    assert "n_gap = insert_foreign_gaps(" in _save_block().split("\n")[1]
    fn = T._pipeline_fn()
    for node in ast.walk(fn):
        if isinstance(node, ast.Try):
            for st in node.finalbody:
                assert "insert_foreign_gaps" not in ast.unparse(st)
    assert src.count("insert_foreign_gaps(") == 1


@pytest.mark.parametrize("lang", L3)
def test_p4_insert_idempotent(m, monkeypatch, lang):
    """插回再跑一次＝0 (插過的片 use＝whisper 會跳過)：就算有路徑重跑也不會插兩次。"""
    kinds = _kinds_p4(lang)
    run = _run(m, monkeypatch, kinds)
    segs = list(run.ns["live_segments"])
    assert run.inserted == [0]
    assert m.g.insert_foreign_gaps(run.guard, run.ns["live_segments"], run.ns["live_seg_recs"], run.ns["live_gap_recs"],
                                   m.su.clean_live_segment) == 0
    assert run.ns["live_segments"] == segs


@pytest.mark.parametrize("lang", L3)
def test_p4_refine_uses_saved_slice_once(m, monkeypatch, lang):
    """高精度稿 (refine_transcript.apply_whisper_choices) 不讀 use，自己用 refine_whisper_choices 決定：存檔裡插回的片
    (SenseVoice 是底噪、沒有 decoded 段) 補一段 Whisper 文字，只出現一次 (不會因為 use＝whisper 再補一次)。"""
    import refine_transcript
    kinds = _kinds_p4(lang)
    run = _run(m, monkeypatch, kinds, stop_before=len(kinds))
    _loc, saved, _ = _run_save_block(m, run, done=True)
    sl = saved[0]
    slices = [(int(s["s"]), int(s["s"]) + int(s["n"])) for s in sl]
    decoded = [(a, b, "x", "<|ko|>", ["x"], [0.1]) for k, (a, b) in enumerate(slices) if k != 0]   # 第 0 片是底噪：沒有 decoded
    out = refine_transcript.apply_whisper_choices(decoded, slices, sl)
    texts = [d[2] for d in out]
    assert texts.count(T.ES_WH) == len([k for k in m.g.refine_whisper_choices([
        {"sv_lang": s.get("lang", ""), "sv_text": s.get("text", ""), "wtext": s.get("wtext")} for s in sl])])
    assert out[0][0] == slices[0][0] and out[0][2] == T.ES_WH and texts.count(T.ES_WH) >= 1
    assert len(out) == len(slices)


def test_p4_use_readers_static():
    """use 欄的讀者 (grep 結果在報告；這裡釘住只有這幾處，refine_transcript 不讀 use)。"""
    import pathlib
    hits = []
    for d in ("code_dispatcher", "hailo_whisper", "tools"):
        for p in sorted((T.ROOT / d).rglob("*.py")):
            for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
                if '"use"' in line or "'use'" in line:
                    hits.append(f"{p.relative_to(T.ROOT).as_posix()}")
    assert sorted(set(hits)) == ["code_dispatcher/meeting_minutes.py", "code_dispatcher/sv_lang_guard.py",
                                 "code_dispatcher/voice_pipeline.py", "tools/e2e/stage_cer.py", "tools/p169_replay.py",
                                 "tools/p172_replay.py"]
    assert isinstance(pathlib.Path, type)


# =====================================================================================================================
# 請看 5：記片鎖 (0012)
# =====================================================================================================================

class _CheckLock:
    """包住 threading.Lock：同一個執行緒還拿著又來拿 (重入) 時記下來、不死結 (真的 Lock 會卡住)；拿鎖等超過 WAIT 秒也記下來。
    pause_first：某個執行緒第一次「要拿鎖之前」先停在 Event (給並行測試控制順序)。"""

    def __init__(self):
        self._lk = threading.Lock()
        self.owner = None
        self.reentry, self.timeouts, self.n = [], [], 0
        self.pause_thread, self.paused, self.go = None, threading.Event(), threading.Event()

    def __enter__(self):
        me = threading.get_ident()
        if self.owner == me:
            self.reentry.append(me)
            return self
        if self.pause_thread == me:
            self.pause_thread = None
            self.paused.set()
            assert self.go.wait(WAIT)
        if not self._lk.acquire(timeout=WAIT):
            self.timeouts.append(me)
            raise RuntimeError("lock timeout")
        self.owner, self.n = me, self.n + 1
        return self

    def __exit__(self, *exc):
        self.owner = None
        self._lk.release()
        return False

    def locked(self):
        return self._lk.locked()


@pytest.mark.parametrize("lang", L3)
def test_p5_lock_never_reentered_whole_meeting(m, monkeypatch, lang):
    """整場 (記片、丟多記的、補比對、外語模式、錄完插回＋外層 finally 的 take_pending) 跑在一個執行緒裡，鎖換成 _CheckLock：
    沒有重入、沒有等鎖逾時；鎖內呼叫鏈 (foreign_mode → LanguageMemory.dominant → clock、_memory.clock) 有被叫到、而且當時鎖在自己手上。"""
    _kinds(monkeypatch)
    inside = []
    orig = T._guard_cls

    def guard_cls(g, mode):
        base = orig(g, mode)

        class G(base):
            def __init__(self, *a, **k):
                super().__init__(*a, **k)
                self._pending_lock = _CheckLock()
                clk = self._memory.clock

                def clock():
                    inside.append(self._pending_lock.owner == threading.get_ident())
                    return clk()
                self._memory.clock = clock
        return G
    monkeypatch.setattr(T, "_guard_cls", guard_cls)
    kinds = [f"{lang}_noise_es", P.JUNK[lang]] + [P.JUNK[lang]] * 5 + ["en_es", "es_short", f"N1_{lang}", "en_es"]
    box = {}

    def body():
        run = P._run_real(m, monkeypatch, kinds)
        run.guard.tail_only = True
        run.guard.take_pending()
        box["run"] = run
    th = threading.Thread(target=body, daemon=True)
    th.start()
    th.join(WAIT)
    assert not th.is_alive(), "死結"
    run = box["run"]
    lk = run.guard._pending_lock
    assert lk.reentry == [] and lk.timeouts == [] and lk.n >= 8
    assert any(inside) and not lk.locked()


def test_p5_lock_body_calls_static():
    """鎖內只呼叫這幾個：defer＝foreign_mode()、_memory.clock()、list.append、dict；drop＝_is_extra；take＝無。
    這些都不會再拿 _pending_lock (foreign_mode → LanguageMemory.dominant 只讀 _items；clock 是 time.monotonic 或注入的假時鐘)。"""
    tree = ast.parse(T.GUARD_SRC)
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "ForeignLangGuard")
    calls = {}
    for fn in cls.body:
        if not isinstance(fn, ast.FunctionDef):
            continue
        for w in ast.walk(fn):
            if isinstance(w, ast.With) and "_pending_lock" in ast.unparse(w.items[0].context_expr):
                calls[fn.name] = sorted({ast.unparse(c.func) for b in w.body for c in ast.walk(b) if isinstance(c, ast.Call)})
    # 12-22 提案 (sv-foreign-overflow)：keep_overflow／take_overflow 也在同一把鎖裡，呼叫的同樣不會再拿鎖
    assert calls == {"defer": ["bool", "self._memory.clock", "self._pending.append", "self.foreign_mode"],
                     "drop_extra_early": ["_is_extra", "len"], "take_pending": [],
                     # 12-24 ⑬ (Mac P254 低1，候選 D)：名額滿時日／韓片擠掉最新一片 ⑬ 片 (enumerate／it.get／pop 都不會再拿鎖)
                     "keep_overflow": ["enumerate", "it.get", "len", "self._memory.clock", "self._overflow.append", "self._overflow.pop",
                                       "self.foreign_mode"], "take_overflow": [],
                     # 12-24 候選 ⑮：⑦ 不補的多記片只留音訊 (item.get 是 dict 讀值，都不會再拿鎖)
                     "keep_dropped_extra": ["enumerate", "it.get", "item.get", "len", "self._overflow.append", "self._overflow.pop"]}
    eng = (T.ROOT / "hailo_whisper" / "engine.py").read_text(encoding="utf-8")
    lm = eng[eng.index("class LanguageMemory"):eng.index("def seen(")]
    assert "Lock(" not in lm and "_lock" not in lm and "_pending" not in lm


def _guard(m, now):
    return m.g.ForeignLangGuard(clock=lambda: now[0])


@pytest.mark.parametrize("lang", L3)
def test_p5_finally_between_tail_check_and_lock(m, lang):
    """worker 的 defer 正要拿鎖 (還沒檢查 tail_only) 時，事件迴圈的 finally 先設 tail_only＋take_pending → worker 拿到鎖時看到
    tail_only＝True → 不記 (回 False)，_pending 空、這片沒標 probe_deferred。(tail_only 移到鎖外檢查時，這片會留在 _pending 到下一場。)"""
    lab = {"ja": "<|ja|>", "ko": "<|ko|>", "en": "<|en|>"}[lang]
    now = [0.0]
    guard = _guard(m, now)
    lk = guard._pending_lock = _CheckLock()
    assert guard.defer(np.zeros(4), lab, "a0", {}, early=lang != "en")
    res, sv = {}, {}

    def worker():
        lk.pause_thread = threading.get_ident()
        res["ok"] = guard.defer(np.zeros(4), lab, "late", sv, early=lang != "en")
    th = threading.Thread(target=worker, daemon=True)
    th.start()
    assert lk.paused.wait(WAIT)
    guard.tail_only = True
    taken = guard.take_pending()                    # finally (事件迴圈執行緒)
    lk.go.set()
    th.join(WAIT)
    assert not th.is_alive()
    assert [it["text"] for it in taken] == ["a0"] and res["ok"] is False
    assert guard._pending == [] and "probe_deferred" not in sv and guard._deferred_total == 1


class _PauseDict(dict):
    """寫 probe_deferred 時先停住 (defer 已放掉鎖、還沒標 sv_out)。"""

    def __init__(self):
        super().__init__()
        self.at, self.go = threading.Event(), threading.Event()

    def __setitem__(self, k, v):
        if k == "probe_deferred":
            self.at.set()
            assert self.go.wait(WAIT)
        super().__setitem__(k, v)


@pytest.mark.parametrize("lang", L3)
def test_p5_finally_after_lock_release_before_mark(m, lang):
    """defer 放掉鎖、還沒標 probe_deferred 時 finally take_pending：這片被 finally 取走 (只取一次、不留在 _pending)，
    之後 sv_out 照標 probe_deferred (meeting_minutes 掛 _rec，沒有人再補，無害)。"""
    lab = {"ja": "<|ja|>", "ko": "<|ko|>", "en": "<|en|>"}[lang]
    now = [0.0]
    guard = _guard(m, now)
    sv = _PauseDict()
    res = {}
    th = threading.Thread(target=lambda: res.update(ok=guard.defer(np.zeros(4), lab, "x", sv, early=lang != "en")), daemon=True)
    th.start()
    assert sv.at.wait(WAIT)
    assert not guard._pending_lock.locked()
    guard.tail_only = True
    taken = guard.take_pending()
    sv.go.set()
    th.join(WAIT)
    assert not th.is_alive() and res["ok"] is True
    assert [it["text"] for it in taken] == ["x"] and guard._pending == [] and sv.get("probe_deferred") is True


@pytest.mark.parametrize("lang", L3)
def test_p5_finally_during_backfill_no_double(m, monkeypatch, lang):
    """補比對 (_backfill_deferred_probes) 已取走待補片、正在叫 Whisper 時 finally take_pending：finally 拿到空的；
    worker 照補完 (每片 Whisper 一次，不重複、不掉)。補比對和 note_backfill_verdict 都在 worker 的 to_thread 執行緒。"""
    _kinds(monkeypatch)
    kinds = [P.JUNK[lang], P.JUNK[lang], "en_es"]
    fakes = T._Fakes(kinds)
    T._install(monkeypatch, fakes)
    at, go = threading.Event(), threading.Event()
    real_w = fakes.whisper
    tids = []

    def whisper(audio, language=None, **kw):
        tids.append(threading.get_ident())
        if int(audio[0]) == 0:
            at.set()
            assert go.wait(WAIT)
        return real_w(audio, language, **kw)
    fakes.whisper = whisper
    monkeypatch.setitem(T.sys.modules, "stt_worker", types.SimpleNamespace(stt_worker=types.SimpleNamespace(transcribe=whisper)))
    now = [0.0]
    guard = _guard(m, now)
    notes = []
    real_note = guard.note_backfill_verdict
    guard.note_backfill_verdict = lambda v: (notes.append(threading.get_ident()), real_note(v))[1]

    def feed():
        for i in range(3):
            now[0] = i * 8.0
            a = np.zeros(16000, dtype=np.float32)
            a[0] = i
            m.vp.speech_to_text_live(a, "sensevoice", sv_out={}, lang_guard=guard)
    th = threading.Thread(target=feed, daemon=True)
    th.start()
    assert at.wait(WAIT)
    guard.tail_only = True
    assert guard.take_pending() == []
    go.set()
    th.join(WAIT)
    assert not th.is_alive()
    assert sorted(fakes.whisper_calls) == [0, 1, 2] and guard._backfill_foreign == 2
    assert set(notes) == {th.ident} and set(tids) == {th.ident}


def test_p5_backfill_single_thread_static():
    """note_backfill_verdict 只在 voice_pipeline._backfill_deferred_probes 叫；它只在 speech_to_text_live (SenseVoice 路徑) 叫；
    speech_to_text_live 在 meeting_minutes 只有切片 worker 的 await asyncio.to_thread 一處；worker 每場只 create_task 一次 (一次一片)。
    外層 finally 的 take_pending 在事件迴圈執行緒；insert_foreign_gaps 也在事件迴圈執行緒 (錄完收尾、沒有 to_thread)。"""
    vp = (T.CD / "voice_pipeline.py").read_text(encoding="utf-8")
    assert vp.count("note_backfill_verdict") == 1 and vp.count("_backfill_deferred_probes(") == 2   # 定義＋一處呼叫
    mm = T.MM_SRC
    assert mm.count("speech_to_text_live,") == 1 and mm.count("create_task(_chunk_stt_worker())") == 1
    assert "to_thread(insert_foreign_gaps" not in mm and "to_thread(\n" not in mm[mm.index("n_gap = "):mm.index("n_gap = ") + 80]
    for name in ("code_dispatcher", "hailo_whisper", "tools"):
        for p in (T.ROOT / name).rglob("*.py"):
            if p.name in ("voice_pipeline.py", "sv_lang_guard.py"):
                continue
            assert "note_backfill_verdict" not in p.read_text(encoding="utf-8"), p


# =====================================================================================================================
# 請看 7：0016 的測試與 use 欄 (連鎖其實不靠 use)
# =====================================================================================================================

def test_p7_use_whisper_implies_foreign_verdict(m, monkeypatch):
    """SEED_PROP 300 場：錄音中被標 use＝whisper 的段，用同一份 lang／text／wtext 算 whisper_verdict 一定是 foreign；
    插回的片本身也一定判外語 (插回前先檢查過)。→ _foreignish 的「use＝whisper」那條和插回設 use 對鄰段規則都是多餘的
    (連鎖插回靠的是插回片自己的 wtext 判外語，不是 use)；use 只對存檔 (stage_cer) 和 retro 跳過有意義。"""
    g = m.g
    rng = random.Random(SEED_PROP)
    n_use = n_ins = 0
    for n in range(300):
        lang = L3[n % 3]
        kinds = (_rand_foreign if n % 2 == 0 else _rand_supported)(rng, lang)
        run = _run(m, monkeypatch, kinds)
        gap_ids = {id(r) for _p, r in run.gaps}
        for r in run.slices:
            if r.get("use") == "whisper":
                assert g.whisper_verdict(r.get("lang", ""), r.get("text", ""), r["wtext"]) == "foreign"
                if id(r) in gap_ids:
                    n_ins += 1
                    without = {k: v for k, v in r.items() if k != "use"}
                    assert g._foreignish(without)
                else:
                    n_use += 1
    assert n_use >= 100 and n_ins >= 40


@pytest.mark.parametrize("lang", L3)
def test_p7_long_noise_run_all_inserted(m, monkeypatch, lang):
    """請看 7 (會過)：連鎖插回沒有上限，但「待插回」只會在外語模式成立前 (或中途掉回非外語模式) 出現：成立後底噪片當場比對、
    decide 判外語就直接用 Whisper 的字 (25ae59b 起就這樣，不經過插回)。這裡支援票先佔多數，外語片和底噪片 (標 en、Whisper 寫西文)
    一片片投外語票，第 4 片底噪才讓外語模式成立 → 前 3 片同一個位置連鎖插回、第 4 片錄音中就是 Whisper 的字。"""
    kinds = [lang, lang] + ["en"] * 5 + ["T5", "N0_en", "N1_en", "N2_en", "N3_en", "T1", "T2"]
    run = _run(m, monkeypatch, kinds)
    assert run.fm_end and run.inserted == [8, 9, 10]
    assert run.slices[11].get("use") == "whisper" and 11 in run.live_idx


# =====================================================================================================================
# 請看 8：已知限制 (英文會議被標 ko＋開頭底噪幻覺) 和 journal 文字
# =====================================================================================================================

@pytest.mark.parametrize("lang", L3)
def test_p8_insert_only_prints_retro_zero(m, monkeypatch, lang):
    """只有插回、沒有補換時，journal 印「外語會議：開頭 0 段改用 Whisper 的文字」(PC 已知)；前面另有一行「插回 n 段」。"""
    kinds = ([f"{lang}_noise_h2"] * 2 + ["ko_en"] * 4 + ["en_acc"] + [lang] * 2 if lang == "en"
             else [f"{lang}_noise_h2"] * 2 + ["yue_en"] + [lang] * 2)
    run = _run(m, monkeypatch, kinds, stop_before=len(kinds))
    printed = []
    run.ns["print"] = lambda *a, **k: printed.append(" ".join(str(x) for x in a))
    exec(T._end_retro_code(), run.ns)
    assert any("插回 2 段" in p for p in printed)
    if lang != "en":   # 第 2 段錄音中已換字 (use＝whisper)，retro 沒得換 → 「開頭 0 段」
        assert any("開頭 0 段改用 Whisper 的文字" in p for p in printed)
    else:              # 英文被標 ko 的 4 段 retro 換字 → 這行的數字只算 retro，不含插回的 2 段
        assert any("開頭 4 段改用 Whisper 的文字" in p for p in printed)


@pytest.mark.parametrize("lang", L3)
def test_p8_known_limit_wider_than_english_ko(m, monkeypatch, lang):
    """請看 8 (會過)：PC 記的已知限制是「英文會議被標 ko＋開頭兩片底噪幻覺」。日／韓文會議也一樣：開頭兩片底噪幻覺 (不在片尾字樣表)
    後面接一片判外語的段 (標 yue 的英文) → 兩片都插到最前面；英文會議被標 ko 時同樣。"""
    kinds = ([f"{lang}_noise_h2"] * 2 + ["ko_en"] * 4 + ["en_acc"] + [lang] * 2 if lang == "en"
             else [f"{lang}_noise_h2"] * 2 + ["yue_en"] + [lang] * 2)
    run = _run(m, monkeypatch, kinds)
    assert run.fm_end and run.inserted == [0, 1] and run.segs[:2] == [HALL2, HALL2]


# =====================================================================================================================
# 請看 9：其他
# =====================================================================================================================

@pytest.mark.parametrize("lang", L3)
def test_p9_retro_segments_not_marked_in_saved_file(m, monkeypatch, lang):
    """提醒 (25ae59b 起就這樣，不是這次改的)：錄完補換 (n_retro) 在存檔之後、也不設 use；錄音中補換 (n_early) 也不設 use
    → 分階段 CER 從存檔重組時，這些段是 SenseVoice 亂碼，即時稿是 Whisper 的字。插回的片現在對了，補換的還是不一致。"""
    monkeypatch.syspath_prepend(str(T.E2E))
    import stage_cer
    kinds = _kinds_p4(lang)
    run = _run(m, monkeypatch, kinds, stop_before=len(kinds))
    _loc, saved, _ = _run_save_block(m, run, done=True)
    exec(compile(textwrap.dedent(T._seg(next(
        n for n in ast.walk(T._pipeline_fn()) if isinstance(n, ast.Assign)
        and any(getattr(t, "id", "") == "n_retro" for t in n.targets)))), "<retro>", "exec"), run.ns)
    live = run.ns["live_segments"]
    n_wh_live = sum(1 for s in live if s == T.ES_WH)
    s1 = stage_cer.sv_stages(saved[0], None)[0]["S1"]
    n_saved = s1.count(T.ES_WH.rstrip("."))
    assert n_wh_live >= n_saved + 3 and T.KINDS[P.JUNK[lang]][1] not in live   # 即時稿 (紀要用) 全是西文；存檔重組多 3 段以上還是亂碼


def test_p9_chain_comment_vs_reason():
    """提醒：插回那行註解 (和 PC 題目單) 說「剛插回的片設 use＝whisper，所以同位置連續幾片會連鎖插回」；
    實際上插回的片一定判外語 (wtext)，_foreignish 不看 use 也成立 (見 test_p7_use_whisper_implies_foreign_verdict)。這裡只釘住註解現況。"""
    src = T.GUARD_SRC
    body = src[src.index("def insert_foreign_gaps("):src.index("def refine_whisper_choices(")]
    assert 'rec["use"] = "whisper"' in body and "if rec.get(\"use\") == \"whisper\":" in src
