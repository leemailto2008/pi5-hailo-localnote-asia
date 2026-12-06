"""英文長會議組紀要前，每段重點裡數字／專有名詞多的條目排前面 (summary_utils.dense_lines_first；12-06 英文 30 分離線重放 facts +9～11%)。"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "code_dispatcher"))

import summary_utils as su  # noqa: E402


def test_dense_lines_first_puts_fact_lines_first():
    note = ("- Grace will reply to the customer by Monday.\n"
            "- Apex Motors wants 120 samples by March 10; 50-unit trial agreed.\n"
            "- Everyone agreed.")
    out = su.dense_lines_first(note).splitlines()
    assert out[0].startswith("- Apex Motors") and out[-1] == "- Everyone agreed."


def test_dense_lines_first_keeps_order_on_ties_and_drops_blank_lines():
    note = "- Budget: $150K for Sales.\n\n- Travel: $8K for Tokyo."
    assert su.dense_lines_first(note) == "- Budget: $150K for Sales.\n- Travel: $8K for Tokyo."
    assert su.dense_lines_first("") == ""


def test_english_summary_takes_dense_line_of_each_chunk():
    chunks = ["- Tom will notify all users.\n- ERP cutover on November 1, 2 hours downtime, 90% migrated.",
              "- Mary drafts by Thursday.\n- Booth in Denver costs $45,000; 8 products; 6 helpers."]
    md = su.assemble_long_minutes([su.dense_lines_first(n) for n in chunks], max_summary=2, tail_lines=0)
    summary = md.split("## 待辦")[0]
    assert "ERP cutover" in summary and "Booth in Denver" in summary
