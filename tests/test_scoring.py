import pytest

import scoring


def test_cer():
    assert scoring.cer("今天天氣很好", "今天天氣很好") == 0
    assert scoring.cer("今天天氣很好", "今天天汽很好") == round(1 / 6, 4)
    assert scoring.cer("好，我們開始。", "好我們開始") == 0          # 標點不計


def test_cer_num_ignores_number_format():
    pytest.importorskip("cn2an")
    ref = "修正版預計十月十一日上線，庫存一千五百台，降價百分之十，預算十二萬元，兩百萬。"
    hyp = "修正版預計10月11日上線，庫存1500台，降價10%，預算12萬元，200萬。"
    assert scoring.cer(ref, hyp) > 0.3                 # 舊 cer 把寫法差異算成錯
    assert scoring.cer_num(ref, hyp) == 0
    assert scoring.cer_num("週二前回覆", "週日前回覆") == 0.2   # 真的聽錯仍然算
    assert scoring.transcript_checks(hyp, {"lines": [["A", ref]]})["cer_num"] == 0


def test_fact_hits_aliases():
    facts = {"降價": ["8%", "百分之八"], "數量": ["200台", "兩百台"], "日期": ["11月15", "十一月十五"]}
    assert all(scoring.fact_hits("希望降價百分之8...不對是8％，拿到200臺，11月15日前", facts).values())
    assert scoring.recall(scoring.fact_hits("沒有任何事實", facts)) == 0


def test_summary_body_strips_transcript():
    md = "# 會議紀要\n## 摘要\n- a\n## 逐字稿\n全文全文"
    assert "全文" not in scoring.summary_body(md) and "## 摘要" in scoring.summary_body(md)


def test_summary_checks():
    fx = {"topic_keywords": ["訂單", "預算", "韌體"], "recap_facts": {"T1-負責人": ["王經理"], "T2-預算": ["120萬"]}}
    ok = "## 摘要\n- 訂單：王經理負責\n- 預算 120萬\n## 待辦\n| 事項 | 負責人 | 時間 |\n|---|---|---|\n| 回覆 | 王經理 | 週一 |\n## 決議\n- 無"
    c = scoring.summary_checks(ok, fx)
    assert c["sections_ok"] and not c["placeholder_echo"] and c["duplicate_lines"] == 0
    assert c["recap_recall"] == 1.0 and c["topic_coverage"] == round(2 / 3, 4)
    bad = "## 摘要\n1. （核心重點 1，每條不超過 30 字）\n- x\n- x"
    b = scoring.summary_checks(bad, fx)
    assert b["placeholder_echo"] and not b["sections_ok"] and b["duplicate_lines"] == 1


def test_topic_keywords_alt_for_foreign_minutes():
    """外語會議 (es) 的紀要是英文：原文關鍵字只有 firmware 同形，其他寫法 (topic_keywords_alt) 也算 (12-04 es_short 一直 0.25)。"""
    md = ("## Summary\n- Training: 8 spots left.\n- Safety: 8 warning lights installed.\n- Firmware: fix due March 15.\n"
          "- Client Order: 30-unit trial order agreed.")
    fx = {"topic_keywords": ["formación", "seguridad", "firmware", "pedido"]}
    assert scoring.summary_checks(md, fx)["topic_coverage"] == 0.25
    fx["topic_keywords_alt"] = [["training", "訓練"], ["safety", "security", "安全"], ["firmware", "韌體"], ["order", "訂單"]]
    c = scoring.summary_checks(md, fx)
    assert c["topic_coverage"] == 1.0 and c["topics_hit"] == ["formación", "seguridad", "firmware", "pedido"]
    assert scoring.summary_checks("## Summary\n- Firmware fix.", fx)["topic_coverage"] == 0.25     # 沒寫到的議題照樣不算


def _result(**over):
    r = {"state": "done", "audio_s": 180, "summary_latency_s": 60, "stt_npu_chunks": 20, "stt_cpu_chunks": 0, "hailo_busy_errors": 0,
         "metrics": {"stt_tail_wait": 1.0}, "errors": [],
         "transcript_eval": {"cer": 0.2, "fact_recall": 0.9},
         "summary_eval": {"summary_chars": 300, "sections_ok": True, "placeholder_echo": False, "duplicate_lines": 0,
                          "recap_recall": 0.8, "topic_coverage": 0.8},
         "resources": {"rec_cpu_avg": 3, "cpu_temp_max": 50, "ram_peak_mb": 1700, "swap_max_mb": 49, "swap_growth_mb": 0,
                       "throttled_start": "throttled=0x0", "throttled_end": "throttled=0x0"}}
    r.update(over)
    return r


TH = {"default": {"transcript_cer_max": 0.4, "transcript_fact_recall_min": 0.6, "summary_required": True, "summary_duplicate_lines_max": 0,
                  "summary_recap_recall_min": 0.5, "summary_topic_coverage_min": 0.5, "summary_latency_base_s": 120,
                  "summary_latency_per_min_s": 12, "stt_npu_ratio_min": 0.95, "hailo_busy_errors_max": 0, "stt_tail_wait_max_s": 10,
                  "rec_cpu_avg_max": 15, "cpu_temp_max": 75, "ram_peak_mb_max": 3500, "swap_max_mb_max": 512},
      "per_minutes": {"30": {"stt_tail_wait_max_s": 15}}}


def test_evaluate_pass_and_fail():
    th = scoring.thresholds_for(TH, 3)
    assert all(c["passed"] for c in scoring.evaluate(_result(), th))
    failed = {c["check"] for c in scoring.evaluate(_result(transcript_eval={"cer": 0.6, "fact_recall": 0.9}, stt_cpu_chunks=5,
                                                               summary_latency_s=None), th) if not c["passed"]}
    assert failed == {"transcript_cer", "stt_npu_ratio", "summary_latency_s"}


def test_evaluate_counts_sensevoice_live_chunks_instead_of_npu():
    th = scoring.thresholds_for(TH, 3)
    checks = {c["check"]: c for c in scoring.evaluate(_result(stt_npu_chunks=0, stt_sv_chunks=44), th)}
    assert checks["stt_sv_ratio"]["passed"] and "stt_npu_ratio" not in checks
    checks = {c["check"]: c for c in scoring.evaluate(_result(stt_npu_chunks=10, stt_sv_chunks=30), th)}
    assert not checks["stt_sv_ratio"]["passed"]          # 1/4 的段落 SenseVoice 失敗改走 Whisper
    checks = {c["check"]: c for c in scoring.evaluate(_result(stt_npu_chunks=0, stt_qwen_chunks=20), th)}
    assert checks["stt_qwen_ratio"]["passed"] and "stt_sv_ratio" not in checks and "stt_npu_ratio" not in checks   # 即時稿 Qwen3-ASR (12-07)
    checks = {c["check"]: c for c in scoring.evaluate(_result(stt_npu_chunks=5, stt_qwen_chunks=15), th)}
    assert not checks["stt_qwen_ratio"]["passed"]        # 1/4 的段落 Qwen3-ASR 失敗改走 Whisper


def test_api_gap_check():
    th = dict(scoring.thresholds_for(TH, 3), api_max_gap_s_max=8)
    names = lambda r: {c["check"]: c["passed"] for c in scoring.evaluate(r, th)}
    assert "api_max_gap_s" not in names(_result())                      # 舊結果沒有 api 欄位 → 不評
    assert names(_result(api={"max_gap_s": 2.1}))["api_max_gap_s"] is True
    assert names(_result(api={"max_gap_s": 18.4}))["api_max_gap_s"] is False
    assert names(_result(api={"max_gap_s": None}))["api_max_gap_s"] is False


def test_api_stats():
    import e2e
    st = e2e._api_stats([0.01, 0.02, 4.0], [1.0, 1.1, 18.4], 1)
    assert st["polls"] == 3 and st["timeouts"] == 1 and st["max_gap_s"] == 18.4 and st["gaps_gt3s"] == 1
    assert e2e._api_stats([], [], 0)["max_gap_s"] is None


def test_thresholds_override():
    assert scoring.thresholds_for(TH, 30)["stt_tail_wait_max_s"] == 15
    assert scoring.thresholds_for(TH, 5)["stt_tail_wait_max_s"] == 10


def test_recap_recall_relative_to_transcript():
    fx = {"topic_keywords": [], "recap_facts": {"a": ["王經理"], "b": ["新光材料"]}}
    s = scoring.summary_checks("## 摘要\n- 王經理負責", fx, transcript="王經理說星光材料")   # ASR 把新光聽成星光
    assert s["recap_recall"] == 0.5 and s["recap_in_transcript"] == 1 and s["recap_recall_rel"] == 1.0
    th = scoring.thresholds_for(TH, 3)
    r = _result(summary_eval={**_result()["summary_eval"], "recap_recall": 0.5, "recap_recall_rel": 1.0})
    assert {c["check"]: c["passed"] for c in scoring.evaluate(r, th)}["summary_recap_recall"] is True
    assert "recap_recall_rel" not in scoring.summary_checks("x", fx)                       # 沒給逐字稿 → 不算


def test_post_record_budget_scales_to_4h():
    import e2e
    assert e2e.post_record_budget_s(75) == 1500                       # 短會議維持至少 25 分鐘
    b = e2e.post_record_budget_s(14390)                               # 4 小時
    assert b > 1.5 * (120 + 12 * 14390 / 60) and b < 6000


def test_swap_gate_uses_total_not_growth():
    """11-27：增量 124 MB 但總量 325 MB（RAM 仍有 4 GB 可用，zram 換出閒置頁）不算失敗；總量超過 512 MB 才失敗。"""
    th = scoring.thresholds_for(TH, 3)
    res = dict(_result()["resources"], swap_max_mb=325, swap_growth_mb=124)
    checks = {c["check"]: c for c in scoring.evaluate(_result(resources=res), th)}
    assert checks["swap_max_mb"]["passed"] and "swap_growth_mb" not in checks
    res = dict(res, swap_max_mb=600)
    checks = {c["check"]: c for c in scoring.evaluate(_result(resources=res), th)}
    assert not checks["swap_max_mb"]["passed"]


def test_arabic_orthographic_variants_not_counted():
    """12-02 ar_short：alef 的 hamza 寫法、ى／ي、東阿拉伯數字不算錯 (阿拉伯文 ASR 評分慣例)。"""
    import scoring
    assert scoring.norm("إصدار ٢٠٠ على") == scoring.norm("اصدار 200 علي")
    assert scoring.fact_hits("قبل ١٥ مارس", {"d": ["15 مارس"]}) == {"d": True}


def test_fact_hits_bare_and_digit_unit_numerals():
    """12-02 日文測試會議：「百台で三日間」「2百台」對得到事實「100台」「200」；「千萬不要」不會變成數字。"""
    import scoring
    if scoring.cn2an is None:
        return
    tr = "全面展開の前に百台で三日間動かします。サンプルを2百台欲しいそうです。"
    assert scoring.fact_hits(tr, {"a": ["100台"], "b": ["200"]}) == {"a": True, "b": True}
    assert scoring.fact_hits("千萬不要忘記", {"c": ["1000"]}) == {"c": False}


def test_transcript_checks_english_cer_num_ignores_number_writing():
    """12-04：英文 e2e 的 cer_num 也先統一數字寫法 (同 stage_cer)；cer 保留原始值。"""
    fx = {"lang": "en", "lines": [["A", "We installed eight lights by August 15th."], ["B", "The discount is 6 percent."]]}
    c = scoring.transcript_checks("We installed 8 lights by August 15. the discount is 6%.", fx)
    assert c["cer_num"] == 0 and c["cer"] > 0
    zh = {"lines": [["A", "十月十一日上線"]]}
    assert scoring.transcript_checks("10月11日上線", zh)["cer_num"] == 0     # 中文照舊 (cn2an)


def test_fact_hits_english_number_words():
    """12-08：Qwen3-ASR 英文把數字寫成字，事實寫阿拉伯數字，原本算沒抓到 (.228 en_short 0.6B fact_recall 0.74，其實都聽對)。
    兩邊做同一套 en_num_norm 再比；數字本身不同照樣算沒抓到。"""
    tr = ("There is a course on September second with thirty seats. Twenty-two people have signed up. "
          "They asked for a six percent discount. We agreed on a thirty-unit trial order.")
    facts = {"date": ["September 2", "Sept 2"], "seats": ["30 seats"], "signed": ["22"], "discount": ["6 percent", "6%"],
             "trial": ["30-unit", "30 units"], "wrong_seats": ["40 seats"], "wrong_pct": ["8%"]}
    assert scoring.fact_hits(tr, facts) == {"date": True, "seats": True, "signed": True, "discount": True, "trial": True,
                                            "wrong_seats": False, "wrong_pct": False}
    assert scoring.fact_hits("We sold 1,500 units.", {"n": ["1500 units"]}) == {"n": True}
    # 數字要整串對上：.228 重算時「200 million yuan」(200000000) 被算成有「2,000,000」；16 percent 也不是 6%
    assert scoring.fact_hits("The budget will be 200 million yuan, a 16 percent increase.",
                             {"budget": ["2,000,000", "2000000"], "pct": ["6%"], "ok": ["200,000,000"]}) == \
        {"budget": False, "pct": False, "ok": True}
    assert scoring.fact_hits("降價百分之八", {"p": ["8%"]}) == scoring.fact_hits("降價百分之八", {"p": ["8%", "8％"]})   # 中文照舊


def test_en_num_norm_ordinal_words_beyond_tenth():
    """12-10：Qwen3-ASR 英文把日期寫成序數字 (fifteenth、twenty-eighth)；原本只認到 tenth，
    「15th／fifteenth」「28／twenty-eighth」被算成錯字 (lang1210 en_short qwen17 WER 1.87%，其實 3 個錯字都是寫法)。"""
    n = scoring.en_num_norm
    assert n("on the fifteenth") == n("on the 15th") == "on the 15"
    assert n("by the twenty-eighth") == n("by the twenty eighth") == n("by the 28th") == "by the 28"
    assert n("the thirty-first of May") == "the 31 of may"
    assert n("the twentieth") == "the 20" and n("eleventh") == "11" and n("nineteenth") == "19"
    assert n("first and second") == "1 and 2" and n("twenty-two people") == "22 people"   # 原本的照舊
    assert n(n("by the twenty-eighth")) == n("by the twenty-eighth")
