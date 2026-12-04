"""MacBERT 常用詞保護 (12-04)：常用的 2 字詞被改成不是詞的同音字 → 退回 (謝謝大家→大假、可以→可已、正式→正試)。
用假的詞頻，不需要 jieba／opencc／MacBERT。"""
import asyncio

import transcript_polish as tp

FREQ = {"大家": 19177, "可以": 70958, "正式": 9212, "事由": 107, "加開": 0}


def freq(w):
    return FREQ.get(w, 0)


def test_common_word_turned_into_non_word_is_reverted():
    assert tp.revert_common_word_edits("今天謝謝大家", "今天謝謝大假", freq) == ("今天謝謝大家", 1)
    assert tp.revert_common_word_edits("大約可以撐", "大約可已撐", freq) == ("大約可以撐", 1)
    assert tp.revert_common_word_edits("正式切換", "正試切換", freq) == ("正式切換", 1)


def test_real_fixes_are_kept():
    for src, dst in [("目前任體當機", "目前韌體當機"), ("這件事有李協理", "這件事由李協理"),
                     ("殼模具較其延到", "殼模具較期延到"), ("產線已經家開", "產線已經加開"), ("對單價有1見", "對單價有意見")]:
        assert tp.revert_common_word_edits(src, dst, freq) == (dst, 0)


def test_new_word_that_is_a_word_is_kept_and_length_change_untouched():
    f = lambda w: {"大家": 19177, "大夥": 300}.get(w, 0)
    assert tp.revert_common_word_edits("謝謝大家", "謝謝大夥", f) == ("謝謝大夥", 0)    # 新的也是詞：不擋
    assert tp.revert_common_word_edits("謝謝大家", "謝謝大假了", freq) == ("謝謝大假了", 0)
    assert tp.revert_common_word_edits("謝謝大家", "謝謝大假", freq, common=20000) == ("謝謝大假", 0)


def test_run_fix_csc_applies_guard_and_counts_rejected(monkeypatch):
    class FakeCorrector:
        label = "fake"

        def correct(self, text, should_stop=None):
            return text.replace("大家", "大假").replace("任體", "韌體")
    monkeypatch.setattr(tp, "CSC_PROTECT_WORDS", "jieba")
    monkeypatch.setattr(tp, "_word_freq", lambda: freq)
    stats = {"accepted_edits": 0, "rejected_edits": 0}
    out = asyncio.run(tp._run_fix_csc("任體更新，謝謝大家", stats, None, FakeCorrector()))
    assert out == "韌體更新，謝謝大家" and stats["rejected_edits"] >= 1
    monkeypatch.setattr(tp, "CSC_PROTECT_WORDS", "off")
    stats = {"accepted_edits": 0, "rejected_edits": 0}
    assert asyncio.run(tp._run_fix_csc("任體更新，謝謝大家", stats, None, FakeCorrector())) == "韌體更新，謝謝大假"


def test_no_jieba_means_no_guard(monkeypatch):
    monkeypatch.setattr(tp, "_word_freq_fn", None)
    import builtins
    real_import = builtins.__import__

    def fake_import(name, *a, **k):
        if name in ("jieba", "opencc"):
            raise ImportError(f"No module named {name}")
        return real_import(name, *a, **k)
    monkeypatch.setattr(builtins, "__import__", fake_import)
    assert tp._word_freq() is None


def test_glossary_terms_are_not_changed_by_macbert(monkeypatch):
    """會議詞彙 (使用者給的人名) 套好之後 MacBERT 不能再改 (12-04：60 分固定測試「楊工程師」被改成「洋工程師」×2)。"""
    class FakeCorrector:
        label = "fake"

        def correct(self, text, should_stop=None):
            return text.replace("楊", "洋").replace("任體", "韌體")
    monkeypatch.setattr(tp, "CSC_PROTECT_WORDS", "off")
    stats = {"accepted_edits": 0, "rejected_edits": 0}
    out = asyncio.run(tp._run_fix_csc("請楊工程師更新任體", stats, None, FakeCorrector(), terms=["楊工程師"]))
    assert out == "請楊工程師更新韌體" and stats["rejected_edits"] >= 1
    stats = {"accepted_edits": 0, "rejected_edits": 0}
    assert asyncio.run(tp._run_fix_csc("請楊工程師更新任體", stats, None, FakeCorrector())) == "請洋工程師更新韌體"   # 沒給詞彙：照舊
    assert tp.term_spans("楊工程師找楊工程師", ["楊工程師", "楊"]) == [(0, 4), (5, 9)]   # 1 字的詞不保護
