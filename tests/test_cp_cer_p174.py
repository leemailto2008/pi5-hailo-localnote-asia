"""P174（2026-12-12 localnote@mac）：scoring.cp_cer——說話人分沒分對都算的 cpCER (CHiME 的 cpWER：同一人的字依時間接起來，
試所有「參考說話人↔辨識說話人」對應取總編輯距離最小的，少的那邊補空字串，分母是參考稿總字數)；數字寫法統一同 cer_num。
指派用 Hungarian (自己寫、不加套件)，這裡拿全排列對照。環境變數：PI5_* 清掉。
"""
import itertools
import os
import random

import pytest

pytest.importorskip("cn2an")
import scoring  # noqa: E402


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for k in list(os.environ):
        if k.startswith("PI5_"):
            monkeypatch.delenv(k)


def S(*pairs):
    return [{"speaker": s, "text": t} for s, t in pairs]


REF = [["A", "好，我們開始今天的週會。"], ["B", "第一個議題是韌體更新。"], ["A", "請李協理安排測試。"], ["C", "我來負責十月十一日上線。"]]


def test_perfect_is_zero():
    hyp = S((0, "好，我們開始今天的週會。"), (1, "第一個議題是韌體更新。"), (0, "請李協理安排測試。"), (2, "我來負責十月十一日上線。"))
    assert scoring.cp_cer(REF, hyp) == 0


def test_single_speaker_equals_cer_num():
    ref = [["A", "今天開會討論三十台機器。"], ["A", "請在十月十一日前完成。"]]
    hyp = S((7, "今天開會討論30台機器"), (7, "請在10月11日前完成呢"))
    want = scoring.cer_num("".join(t for _, t in ref), "".join(h["text"] for h in hyp))
    assert scoring.cp_cer(ref, hyp) == want > 0


def test_speakers_right_substitutions_equals_cer_num():
    """說話人都對、錯只在字的替換：cp_cer 等於整份的 cer_num (多人時兩者一般不同，只有這類才相等)。"""
    hyp = S((0, "好，我們開始今天的週匯。"), (1, "第一個議題是韌體更心。"), (0, "請李協理安牌測試。"), (2, "我來負責十月十一日上限。"))
    whole = scoring.cer_num("".join(t for _, t in REF), "".join(h["text"] for h in hyp))
    assert scoring.cp_cer(REF, hyp) == whole > 0


def test_label_swap_unchanged():
    base = S((0, "好，我們開始今天的週會。"), (1, "第一個議題是韌體更新。"), (0, "請李協理安排測試。"), (2, "我來負責十月十一日上限。"))
    perm = {0: 2, 1: 0, 2: 1}
    swapped = [{"speaker": perm[h["speaker"]], "text": h["text"]} for h in base]
    assert scoring.cp_cer(REF, swapped) == scoring.cp_cer(REF, base)
    named = [{"speaker": "說話人" + str(h["speaker"]), "text": h["text"]} for h in base]
    assert scoring.cp_cer(REF, named) == scoring.cp_cer(REF, base)


def test_wrong_speaker_costs_more_than_right():
    right = S((0, "好，我們開始今天的週會。"), (1, "第一個議題是韌體更新。"), (0, "請李協理安排測試。"), (2, "我來負責十月十一日上線。"))
    wrong = S((0, "好，我們開始今天的週會。"), (1, "第一個議題是韌體更新。"), (1, "請李協理安排測試。"), (2, "我來負責十月十一日上線。"))
    assert scoring.cp_cer(REF, right) == 0 < scoring.cp_cer(REF, wrong)


def test_fewer_hyp_speakers():
    """參考 3 人、辨識 2 人：少的那邊補空字串，被併掉的那個人的字全算漏。"""
    hyp = S((0, "好，我們開始今天的週會。"), (1, "第一個議題是韌體更新。"), (0, "請李協理安排測試。"), (1, "我來負責十月十一日上線。"))
    d = scoring.cp_cer_detail(REF, hyp)
    assert d["n_ref_speakers"] == 3 and d["n_hyp_speakers"] == 2
    assert d["distance"] > 0 and scoring.cp_cer(REF, hyp) == d["cer"]
    # 手算：A↔0 全對；辨識 1 是 B＋C 的字：B↔1 要刪 C 的字 (nc)、C↔空要漏 nc 字，反過來是 2*nb；取小的
    nb, nc = len(scoring.num_norm(REF[1][1])), len(scoring.num_norm(REF[3][1]))
    assert d["distance"] == 2 * min(nb, nc)


def test_more_hyp_speakers():
    """參考 2 人、辨識 3 人：多出來的辨識說話人對空參考，字都算插入。"""
    ref = [["A", "今天開會"], ["B", "明天出貨"]]
    hyp = S((0, "今天開會"), (1, "明天"), (2, "出貨"))
    d = scoring.cp_cer_detail(ref, hyp)
    assert d["n_ref_speakers"] == 2 and d["n_hyp_speakers"] == 3
    assert d["distance"] == 4 and d["cer"] == 0.5          # B 對 "明天" 漏 2 字、多出來的 "出貨" 插入 2 字


def test_number_writing_unified():
    ref = [["A", "三十台機器"], ["B", "百分之十"]]
    hyp = S((0, "30台機器"), (1, "10%"))
    assert scoring.cp_cer(ref, hyp) == 0


def test_lang_ko_ja_yue_use_lang_num_norm():
    ref = [["A", "참석자는 이십이 명입니다"], ["B", "ありがとう"]]
    hyp = S((0, "참석자는 22 명입니다"), (1, "ありがとう"))
    assert scoring.cp_cer(ref, hyp, "ko") < scoring.cp_cer(ref, hyp)


def test_no_speaker_sentences_are_one_group():
    """沒有 speaker (None 或沒有這個鍵) 的句子當成同一個說話人，依序接起來。"""
    ref = [["A", "今天開會"], ["A", "明天出貨"]]
    hyp = [{"text": "今天開會"}, {"speaker": None, "text": "明天出貨"}]
    assert scoring.cp_cer(ref, hyp) == 0
    mixed = [{"speaker": 0, "text": "今天開會"}, {"text": "明天出貨"}]
    assert scoring.cp_cer(ref, mixed) == 1.0               # 有 0 和「沒有說話人」兩組、參考只有一人：配到一組漏 4 字、另一組插入 4 字


def test_pairs_and_objects_accepted():
    hyp_pairs = [(0, "今天開會"), (1, "明天出貨")]
    assert scoring.cp_cer([["A", "今天開會"], ["B", "明天出貨"]], hyp_pairs) == 0

    class Sent:
        def __init__(self, speaker, text):
            self.speaker, self.text = speaker, text
    assert scoring.cp_cer([("A", "今天開會")], [Sent(3, "今天開會")]) == 0


def test_empty_ref_or_hyp():
    assert scoring.cp_cer([["A", "今天開會"]], []) == 1.0
    assert scoring.cp_cer([["A", "今天開會"]], S((0, ""))) == 1.0


def test_hyp_order_is_input_order():
    ref = [["A", "甲乙"], ["A", "丙丁"]]
    assert scoring.cp_cer(ref, S((0, "甲乙"), (0, "丙丁"))) == 0
    assert scoring.cp_cer(ref, S((0, "丙丁"), (0, "甲乙"))) > 0


# ---------------------------------------------------------------- 指派演算法 = 全排列
def brute(cost):
    n = len(cost)
    return min(sum(cost[i][p[i]] for i in range(n)) for p in itertools.permutations(range(n)))


@pytest.mark.parametrize("seed", range(40), ids=range(40))
def test_hungarian_matches_permutations(seed):
    rnd = random.Random(seed)
    n = rnd.randint(1, 6)
    cost = [[rnd.randint(0, 30) for _ in range(n)] for _ in range(n)]
    total, assign = scoring._assign_min(cost)
    assert total == brute(cost)
    assert sorted(assign) == list(range(n)) and sum(cost[i][assign[i]] for i in range(n)) == total


def test_hungarian_ties_and_zero():
    assert scoring._assign_min([[0, 0], [0, 0]])[0] == 0
    assert scoring._assign_min([[5]])[0] == 5
    assert scoring._assign_min([])[0] == 0


@pytest.mark.parametrize("seed", range(25), ids=range(25))
def test_cp_cer_equals_permutation_bruteforce(seed):
    """隨機句子：cp_cer 的 distance 和對所有對應試過一遍的最小值相同。"""
    rnd = random.Random(1000 + seed)
    chars = "甲乙丙丁戊己庚辛壬癸"
    nref, nhyp = rnd.randint(1, 4), rnd.randint(1, 4)

    def sent(n):
        return "".join(rnd.choice(chars) for _ in range(rnd.randint(0, 8)))
    ref = [[f"R{rnd.randrange(nref)}", sent(1)] for _ in range(rnd.randint(1, 8))]
    hyp = [{"speaker": rnd.randrange(nhyp), "text": sent(1)} for _ in range(rnd.randint(0, 8))]
    rg, hg = {}, {}
    for s, t in ref:
        rg[s] = rg.get(s, "") + scoring.num_norm(t)
    for h in hyp:
        hg[h["speaker"]] = hg.get(h["speaker"], "") + scoring.num_norm(h["text"])
    rl, hl = list(rg.values()), list(hg.values())
    n = max(len(rl), len(hl))
    rl += [""] * (n - len(rl))
    hl += [""] * (n - len(hl))
    want = min(sum(scoring.levenshtein(rl[i], hl[p[i]]) for i in range(n)) for p in itertools.permutations(range(n)))
    assert scoring.cp_cer_detail(ref, hyp)["distance"] == want


def test_many_speakers_fast():
    """說話人多時全排列會爆 (12! ≈ 4.8 億)；Hungarian 要在合理時間內算完。"""
    ref = [[f"S{i}", f"第{i}位說話人的內容{i}"] for i in range(14)]
    hyp = S(*[(13 - i, f"第{i}位說話人的內容{i}") for i in range(14)])
    assert scoring.cp_cer(ref, hyp) == 0
