"""P224 交叉審 0265687..b24db98：紀要「定稿才改字」幾步＋中文逐字稿「是」的同音字 (localnote@mac，只報不修)。

審的 6 個產品改動：
- e273b0d  _DIGIT_LOOP_RE (同一數字連 20 個以上的條目／表格列拿掉；長會議 _note_lines 也拿掉)
- c338956  split_glued_bullets (摘要／決議「- A：x - B：y」換行，只有標籤的片段拿掉)
- 1e8c07c  tidy_todo_topic_items (待辦事項格結尾「的部分／這部分／方面」去掉)
- 4e360d9  drop_todo_item_redundancy (待辦事項格開頭的負責人、和時間欄相同的日期去掉)
- 1921924  fix_decision_shi (紀要「決議試／室／市／師」→「決議是」)
- bd47f5a  zh_text.zh_marker_shi 接在 yue_colloquial.fix_for_language (zh／""／auto)

寫法：
- 產品 bug 寫成 strict xfail (修好之後 XPASS 會變失敗，提醒把 xfail 拿掉)；其他是邊界與接線的守門測試 (突變用)。
- 紀要範例全部自己造 (人名用「王經理」這類假名)；不讀真的紀要、逐字稿、母帶。
- meeting_minutes 用假 config (DATA_DIR 指到 tmp)、PI5_* 清掉後 import；母帶保底那段從原始碼用 ast 取出來執行。
- 隨機性質測試用 random.Random(固定種子)：SEED_ZH=2241 (3,000 句)、SEED_SPLIT=2242 (2,000 份)、SEED_TODO=2243 (2,000 份)。
- 檔案是 UTF-8；全形空白一律寫成 \\u3000，全形冒號「：」、全形直線「｜」直接寫 (註明在用到的地方)。
- 測試執行時不呼叫 git、不連網路、不寫 tmp_path 以外的地方。
"""
import ast
import importlib
import os
import random
import re
import sys
import textwrap
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
CD = ROOT / "code_dispatcher"
if str(CD) not in sys.path:
    sys.path.insert(0, str(CD))

import summary_utils as su  # noqa: E402
import yue_colloquial as yc  # noqa: E402
import zh_text  # noqa: E402

MM_SRC = (CD / "meeting_minutes.py").read_text(encoding="utf-8")

SEED_ZH, SEED_SPLIT, SEED_TODO = 2241, 2242, 2243

HEAD = "## 待辦\n| 事項 | 負責人 | 時間 |\n|---|---|---|\n"


@pytest.fixture(autouse=True)
def _no_pi5_env(monkeypatch):
    for k in list(os.environ):
        if k.startswith("PI5_"):
            monkeypatch.delenv(k, raising=False)


@pytest.fixture(scope="module")
def mm(tmp_path_factory):
    """假 config (DATA_DIR 指到 tmp)、PI5_* 清掉後重新 import meeting_minutes；測完還原 sys.modules。"""
    data_dir = tmp_path_factory.mktemp("p224_data")
    with pytest.MonkeyPatch.context() as mp:
        for k in list(os.environ):
            if k.startswith("PI5_"):
                mp.delenv(k, raising=False)
        mp.setitem(sys.modules, "config", types.SimpleNamespace(
            WHISPER_MODEL_SIZE="small", WHISPER_DEVICE="cpu", WHISPER_COMPUTE_TYPE="int8",
            DEFAULT_TTS_VOICE="zh-TW-HsiaoChenNeural", DATA_DIR=str(data_dir)))
        mp.delitem(sys.modules, "meeting_minutes", raising=False)
        mp.syspath_prepend(str(CD))
        yield importlib.import_module("meeting_minutes")
        mp.delitem(sys.modules, "meeting_minutes", raising=False)


def _todo_rows(md):
    return [l for l in md.splitlines() if l.startswith("|")][2:]


def _todo(row):
    """單列待辦表跑 drop_todo_item_redundancy，回傳那一列。"""
    return _todo_rows(su.drop_todo_item_redundancy(HEAD + row))[0]


def _tidy(row):
    return _todo_rows(su.tidy_todo_topic_items(HEAD + row))[0]


def _split_summary(bullet):
    """把一條放進摘要跑 split_glued_bullets，回傳摘要段的條目。"""
    md = "## 摘要\n" + bullet + "\n\n## 決議\n- 無"
    out = su.split_glued_bullets(md)
    return [l for l in out.split("\n\n## 決議")[0].splitlines()[1:] if l.strip()]


# ============================================================ 1. e273b0d 數字迴圈
def _clean(md):
    return su.clean_summary_markdown(md)


@pytest.mark.parametrize("n,dropped", [(19, False), (20, True), (21, True)], ids=["19", "20", "21"])
def test_digit_loop_item_threshold(n, dropped):
    """同一數字連 20 個以上才拿掉 (19 個留著)：條目。"""
    md = "## 摘要\n- 預算 50 萬\n- 序號 9" + "0" * n + "\n## 決議\n- 無"
    out = _clean(md)
    assert ("序號" not in out) is dropped and "預算 50 萬" in out


@pytest.mark.parametrize("n,dropped", [(19, False), (20, True)], ids=["19", "20"])
def test_digit_loop_table_row_threshold(n, dropped):
    md = HEAD + "| 試跑 | 王經理 | 1" + "0" * n + " |\n| 回覆客戶 | 林主任 | 週三 |"
    out = _clean(md)
    assert ("試跑" not in out) is dropped and "回覆客戶" in out and "| 事項 | 負責人 | 時間 |" in out


def test_digit_loop_paragraph_line_kept():
    """段落正文 (不是條目／表格列) 不判斷：照 PC 設計 (只拿掉條目)。"""
    md = "## 摘要\n說明 1" + "0" * 30 + " 這行是正文\n- 預算 50 萬\n## 決議\n- 無"
    assert "0" * 30 in _clean(md)


def test_digit_loop_real_numbers_kept():
    """真的大數字：23 位序號、10^19 (1 後 19 個 0＝20 位數)、電話連寫、信用卡測試號都留著。"""
    keep = ("12345678901234567890123", "1" + "0" * 19, "0912345678 0223456789", "4111111111111111")
    md = "## 摘要\n" + "\n".join(f"- 號碼 {k}" for k in keep) + "\n## 決議\n- 無"
    out = _clean(md)
    for k in keep:
        assert k in out, k


def test_digit_loop_pinned_side_effects():
    """提醒 R6 (釘住現況)：10^20 以上沒有逗號的數字、20 個 0 的序號整條拿掉；全形數字也算 (\\d 是 Unicode)。"""
    md = "## 摘要\n- 金額 1" + "0" * 20 + " 元\n- 料號 SN" + "0" * 20 + "1\n- 全形 " + "０" * 20 + "\n- 預算 50 萬\n## 決議\n- 無"
    out = _clean(md)
    assert "金額" not in out and "料號" not in out and "全形" not in out and "預算 50 萬" in out


@pytest.mark.parametrize("n,dropped", [(19, False), (20, True)], ids=["19", "20"])
def test_digit_loop_note_lines(n, dropped):
    """長會議逐段重點 (_note_lines) 同一門檻。"""
    lines = su._note_lines("- 甲 1" + "0" * n + "\n- 乙 正常")
    assert lines[-1] == "乙 正常" and (len(lines) == 1) is dropped


# ============================================================ 2. c338956 split_glued_bullets
def test_split_pc_examples():
    assert _split_summary("- 萬市活動：45 萬 - 客戶訂單：200 臺 - 教育訓練：20 人 - 公安：") == [
        "- 萬市活動：45 萬", "- 客戶訂單：200 臺", "- 教育訓練：20 人"]
    assert _split_summary("- Budget: $800k - Owner: Mary") == ["- Budget: $800k", "- Owner: Mary"]


def test_split_decisions_section_too():
    md = "## 摘要\n- 無\n\n## 決議\n- 設備試單：30臺 - 吳副理：週一前回覆"
    assert "- 設備試單：30臺\n- 吳副理：週一前回覆" in su.split_glued_bullets(md)


@pytest.mark.parametrize("label_len,split", [(12, True), (13, False), (11, True)], ids=["12", "13", "11"])
def test_split_label_length_boundary(label_len, split):
    label = "甲" * label_len
    out = _split_summary(f"- 預算：200萬 - {label}：週四")
    assert (len(out) == 2) is split


def test_split_not_after_digit():
    """「10 - 20 人：」前面是數字不拆 (守門 (?<!\\d))。"""
    assert _split_summary("- 名額 10 - 20人：週四前報名") == ["- 名額 10 - 20人：週四前報名"]


def test_split_empty_label_dropped_and_all_empty_kept():
    assert _split_summary("- 預算：200萬 - 公安：") == ["- 預算：200萬"]
    assert _split_summary("- 公安： - 消防：") == ["- 公安： - 消防："]       # 全部只有標籤：原行留著


def test_split_fullwidth_space_label_not_split():
    """標籤含全形空白 (\\u3000) 時 lookahead 的 [^\\s] 擋下，不拆。"""
    b = "- 預算：200萬 - 教育　訓練：20 人"
    assert _split_summary(b) == [b]


def test_split_other_sections_and_tables_untouched():
    md = ("## 摘要\n| 項目 | 數量 |\n|---|---|\n| A - B：1 | 2 |\n\n" + HEAD + "| 試跑 - 王經理：週三 | 王經理 | 週三 |\n\n"
          "## 其他\n- 預算：1 - 人力：2\n\n## 決議\n- 無")
    assert su.split_glued_bullets(md) == md


# 12-20 localnote@pc 已修 (原 strict xfail：低3：時間／比分／網址的冒號被當成標籤，一條拆成兩條 (summary_utils.py:3220))
@pytest.mark.parametrize("bullet", [
    "- 會議 - 14：30 開始",                 # 全形冒號的時間
    "- 10:30 AM - 11:00 AM: Kickoff",       # 英文時間區間 (前一個字是 M，不是數字)
    "- 比分 - 3:2",
    "- Docs - https://example.invalid/a",
], ids=["zh_time", "en_range", "score", "url"])
def test_split_time_like_label_not_split(bullet):
    assert _split_summary(bullet) == [bullet]


def test_split_pinned_dash_explanation_and_q3():
    """提醒 R7 (釘住現況)：破折號說明「- 預算 - 硬體：30 萬」拆成兩條；「Q3 - Note:」因為 3 是數字不拆、「Phase A - Note:」拆；子條目縮排不見。"""
    assert _split_summary("- 預算 - 硬體：30 萬") == ["- 預算", "- 硬體：30 萬"]
    assert _split_summary("- Q3 - Note: hold") == ["- Q3 - Note: hold"]
    assert _split_summary("- Phase A - Note: hold") == ["- Phase A", "- Note: hold"]
    assert _split_summary("  - 子項 A：x - B：y") == ["- 子項 A：x", "- B：y"]


def _rand_bullet(rng):
    pieces = []
    for _ in range(rng.randint(1, 5)):
        r = rng.random()
        label = "".join(rng.choice("預算客戶訂單交期人力設備Owner") for _ in range(rng.randint(1, 14)))
        if r < 0.5:
            pieces.append(f"{label}{rng.choice('：:')}{rng.choice(['', ' 45 萬', '200 臺', ' $800k', '週四'])}")
        elif r < 0.7:
            pieces.append(str(rng.randint(0, 99)))
        else:
            pieces.append(label)
    return "- " + rng.choice([" - ", "  -  ", " -", "- "]).join(pieces)


def test_split_random_properties():
    """2,000 份隨機摘要 (種子 2242)：冪等；拆出來的每條都是原行的子字串；其他段原樣；不新增字元 (只拿掉分隔與空標籤)。"""
    rng = random.Random(SEED_SPLIT)
    n_split = 0
    for _ in range(2000):
        bullets = [_rand_bullet(rng) for _ in range(rng.randint(1, 4))]
        md = "## 摘要\n" + "\n".join(bullets) + "\n\n" + HEAD + "| 甲 - 乙：丙 | 王經理 | 週五 |\n\n## 決議\n- 無"
        out = su.split_glued_bullets(md)
        assert su.split_glued_bullets(out) == out, md
        assert out.split("## 待辦")[1] == md.split("## 待辦")[1]
        new = [l for l in out.split("\n\n## 待辦")[0].splitlines()[1:]]
        n_split += len(new) > len(bullets)
        src = "\n".join(bullets)
        for l in new:
            assert l[2:].strip() in src, (md, l)
        assert len(re.sub(r"\s", "", "".join(new))) <= len(re.sub(r"\s", "", src)) + len(new)
    assert n_split > 300


# ============================================================ 3. 1e8c07c tidy_todo_topic_items
@pytest.mark.parametrize("item,want", [("上線測試的部分", "上線測試"), ("併單這部分", "併單這部分"), ("安全方面", "安全")],   # 「這部分」不去 (低4：確認這部分)
                         ids=["de_bufen", "zhe_bufen", "fangmian"])
def test_tidy_each_tail(item, want):
    assert _tidy(f"| {item} | 楊工程師 | 4月26日 |") == f"| {want} | 楊工程師 | 4月26日 |"


@pytest.mark.parametrize("item", ["部分", "A的部分", "的部分", "這部分", "方面"], ids=["bufen", "one_char", "de", "zhe", "fm"])
def test_tidy_needs_two_chars(item):
    row = f"| {item} | 王經理 | 週一 |"
    assert _tidy(row) == row


def test_tidy_header_alignment_fullwidth_and_other_sections():
    """表頭、對齊列 |:---|、事項格含全形「｜」(不是欄分隔)、其他段都照規則處理。"""
    md = ("## 摘要\n- 韌體更新：上線的部分\n\n## 待辦\n| 事項 | 負責人 | 時間 |\n|:---|:---:|---:|\n"
          "| 報價｜交期的部分 | 王經理 | 週五 |\n|  | 林主任 | 週三 |\n\n## 決議\n- 決議方面")
    out = su.tidy_todo_topic_items(md)
    assert "| 報價｜交期 | 王經理 | 週五 |" in out and "|:---|:---:|---:|" in out
    assert "- 韌體更新：上線的部分" in out and "- 決議方面" in out and "|  | 林主任 | 週三 |" in out
    assert su.tidy_todo_topic_items("## 摘要\n- 無") == "## 摘要\n- 無"


# 12-20 localnote@pc 已修 (原 strict xfail：低4：「的部分／這部分」本身是受詞時也被去掉，事項變成不通的句子 (summary_utils.py:3249))
@pytest.mark.parametrize("item", ["補齊缺少的部分", "修改報告不足的部分", "確認這部分", "刪除重複的部分"],
                         ids=["queshao", "buzu", "queren", "chongfu"])
def test_tidy_object_noun_kept(item):
    row = f"| {item} | 王經理 | 週五 |"
    assert _tidy(row) == row


def test_tidy_pinned_not_idempotent():
    """提醒 (釘住現況)：「品質方面的部分」第一次→「品質方面」，第二次→「品質」。"""
    once = _tidy("| 品質方面的部分 | 王經理 | 週五 |")
    assert once == "| 品質方面 | 王經理 | 週五 |" and _tidy(once) == "| 品質 | 王經理 | 週五 |"


# ============================================================ 4. 4e360d9 drop_todo_item_redundancy
def test_redundancy_pc_examples():
    assert _todo("| 李協理週五回報交期 | 李協理 | 週五 |") == "| 回報交期 | 李協理 | 週五 |"
    assert _todo("| 劉課長送預算表 | 劉課長 | 10/7前 |") == "| 送預算表 | 劉課長 | 10/7前 |"
    assert _todo("| 希望在3月17日前拿到樣品 | 王經理 | 3月17日前 |") == "| 希望拿到樣品 | 王經理 | 3月17日前 |"


@pytest.mark.parametrize("row,want", [
    ("| 週五前回 | 王經理 | 週五 |", "| 週五前回 | 王經理 | 週五 |"),         # 拿掉日期剩 1 字：不動
    ("| 週五前回覆 | 王經理 | 週五 |", "| 回覆 | 王經理 | 週五 |"),           # 剩 2 字：拿
    ("| 王經理回 | 王經理 | - |", "| 王經理回 | 王經理 | - |"),               # 拿掉負責人剩 1 字：不動
    ("| 王經理回覆 | 王經理 | - |", "| 回覆 | 王經理 | - |"),
], ids=["date_1", "date_2", "owner_1", "owner_2"])
def test_redundancy_two_char_floor(row, want):
    assert _todo(row) == want


@pytest.mark.parametrize("row", [
    "| 確認時程 | - | - |", "| 王經理確認規格 | 王經理、林主任 | 無 |",
    "| Send names by Thursday | Mary | Thursday |", "| Mary to reply | Mary | Thursday |", "| 王經理 | 王經理 | 週五 |",
], ids=["dash", "multi_owner", "en_time", "en_owner", "only_owner"])
def test_redundancy_kept(row):
    """負責人「-」、時間「無」、多人負責但事項只寫其中一人、英文列 (沒有中文)、只剩負責人：不動。"""
    assert _todo(row) == row


def test_redundancy_pinned_daiding_owner():
    """釘住現況 (提醒，無害)：負責人「待定」是中文，事項以「待定」開頭時也被當人名拿掉。"""
    assert _todo("| 待定事項確認 | 待定 | 待定 |") == "| 事項確認 | 待定 | 待定 |"


def test_redundancy_multi_owner_and_special_chars():
    assert _todo("| 王經理、林主任確認規格 | 王經理、林主任 | 10/7–10/9 |") == "| 確認規格 | 王經理、林主任 | 10/7–10/9 |"
    assert _todo("| 送樣品10/7–10/9 | 王經理 | 10/7–10/9 |") == "| 送樣品 | 王經理 | 10/7–10/9 |"     # 區間
    assert _todo("| 在Q1(+2週)前交付 | 王經理 | Q1(+2週) |") == "| 交付 | 王經理 | Q1(+2週) |"         # 正規式特殊字元有 escape


def test_redundancy_mixed_english_item_with_cjk_time():
    """時間那步看的是事項有沒有中文 (不是負責人)：英文事項夾中文日期也會拿。"""
    assert _todo("| Mary 週四回覆 | Mary | 週四 |") == "| Mary回覆 | Mary | 週四 |"


def test_redundancy_header_and_other_sections_untouched():
    md = "## 摘要\n- 李協理週五回報交期\n\n" + HEAD + "| 李協理週五回報交期 | 李協理 | 週五 |\n\n## 決議\n- 無"
    out = su.drop_todo_item_redundancy(md)
    assert "- 李協理週五回報交期" in out and "| 回報交期 | 李協理 | 週五 |" in out and "| 事項 | 負責人 | 時間 |" in out


# 12-20 localnote@pc 已修 (原 strict xfail：低2：時間欄比對沒有邊界，切掉更長日期的前半 (summary_utils.py:3291))
@pytest.mark.parametrize("row", [
    "| 下週一前回覆客戶 | 王經理 | 下週 |",        # →「一前回覆客戶」
    "| 準備12月份出貨計畫 | 王經理 | 12月 |",      # →「準備份出貨計畫」
    "| 10/15前回覆 | 王經理 | 10/1 |",             # →「5前回覆」
], ids=["xiazhou", "month", "slash"])
def test_redundancy_partial_date_not_cut(row):
    assert _todo(row) == row


# 12-20 localnote@pc 已修 (原 strict xfail：低2：負責人前綴沒有詞邊界，剩下的字以「的／門」開頭 (summary_utils.py:3287))
@pytest.mark.parametrize("row", ["| 王經理的簡報修改 | 王經理 | 週五 |", "| 工程部門會議安排 | 工程部 | 週五 |"],
                         ids=["de", "bumen"])
def test_redundancy_owner_prefix_boundary(row):
    new = _todo(row).split("|")[1].strip()
    assert not new.startswith(("的", "門")), new


# 12-20 localnote@pc 已修 (原 strict xfail：低2：docstring「剩不到 2 字就不動」：負責人後面接冒號時先量長度再去冒號，剩 1 字 (summary_utils.py:3287-3288))
def test_redundancy_owner_colon_leaves_one_char():
    assert _todo("| 王經理：簽 | 王經理 | 週五 |") == "| 王經理：簽 | 王經理 | 週五 |"


# 12-20 localnote@pc 已修 (原 strict xfail：提醒 R3：同一個日期出現兩次只拿第一個，再跑一次會拿第二個 (不冪等))
def test_redundancy_idempotent_when_date_twice():
    once = _todo("| 週五前回覆客戶並週五前送樣品 | 王經理 | 週五 |")
    assert _todo(once) == once


def test_redundancy_random_properties():
    """2,000 份隨機待辦表 (種子 2243)：列數、表頭、負責人與時間欄、其他段都不變；事項只會變短，而且是刪掉字 (子序列)。"""
    rng = random.Random(SEED_TODO)
    owners = ["王經理", "林主任", "李協理", "王經理、林主任", "-", "待定", "Mary", "工程部"]
    whens = ["週五", "週五前", "10/7", "10/7前", "3月17日", "下週", "12月", "-", "無", "待定", "Q1(+2週)", "Thursday"]
    verbs = ["回覆客戶", "送樣品", "確認規格", "的簡報", "門會議", "：", "，", "在", "於", "前", "之前", "Send", " ", "測試"]
    changed = 0

    def subseq(a, b):
        it = iter(b)
        return all(c in it for c in a)

    for _ in range(2000):
        rows = []
        for _ in range(rng.randint(1, 4)):
            o, w = rng.choice(owners), rng.choice(whens)
            parts = [rng.choice([o, w, rng.choice(verbs)]) for _ in range(rng.randint(1, 5))]
            item = "".join(parts).replace("|", "") or "空"
            rows.append(f"| {item} | {o} | {w} |")
        md = "## 摘要\n- 王經理週五回覆客戶\n\n" + HEAD + "\n".join(rows) + "\n\n## 決議\n- 無"
        out = su.drop_todo_item_redundancy(md)
        got = _todo_rows(out.split("\n\n## 決議")[0])
        assert len(got) == len(rows) and out.startswith("## 摘要\n- 王經理週五回覆客戶\n\n" + HEAD) and out.endswith("## 決議\n- 無")
        for a, b in zip(rows, got):
            ca, cb = [c.strip() for c in a.strip("|").split("|")], [c.strip() for c in b.strip("|").split("|")]
            assert ca[1:] == cb[1:]
            assert subseq(cb[0], ca[0]) and len(cb[0]) <= len(ca[0]), (a, b)
            changed += a != b
    assert changed > 500


# ============================================================ 5. 1921924 fix_decision_shi
def _ds(bullet, sec="決議"):
    md = f"## 摘要\n- 無\n\n## {sec}\n{bullet}" if sec == "決議" else f"## 摘要\n{bullet}\n\n## 決議\n- 無"
    return su.fix_decision_shi(md)


@pytest.mark.parametrize("ch", list("室市師試"))
def test_decision_shi_fixed(ch):
    assert f"- 決議{ch}替代料持續驗證" in _ds(f"- 決議{ch}替代料持續驗證")      # 第二版：沒有「X方面」前文不改 (中1)
    assert "- 供應商方面，決議是替代料" in _ds(f"- 供應商方面，決議{ch}替代料", sec="摘要")


@pytest.mark.parametrize("nxt", list("行辦用驗點"))
def test_decision_shi_exclusions_kept(nxt):
    b = f"- 決議試{nxt}三個月"
    assert b in _ds(b)


def test_decision_shi_only_bullets_in_summary_and_decisions():
    md = ("## 摘要\n決議室李協理 (正文)\n- 決議室\n\n" + HEAD + "| 決議室李協理 | 李協理 | 週五 |\n\n## 其他\n- 決議試替代料\n\n"
          "## 決議\n- 決議事項：無\n- 決議實體代表")
    assert su.fix_decision_shi(md) == md


# 12-20 localnote@pc 已修 (原 strict xfail：中1：排除表不夠，「決議」後面的真詞被改成「是」(summary_utils.py:3303))
@pytest.mark.parametrize("word", ["決議市場推廣預算增加", "決議室內裝修延後", "決議室外活動改期", "決議師資培訓延後",
                                  "決議試產五百臺", "決議試跑三天", "決議試算三個方案", "決議試營運兩週", "決議試單三十臺"],
                         ids=["shichang", "shinei", "shiwai", "shizi", "shichan", "shipao", "shisuan", "shiyingyun", "shidan"])
def test_decision_shi_real_words_kept(word):
    assert f"- {word}" in _ds(f"- {word}")


# ============================================================ 6. bd47f5a zh_marker_shi／fix_for_language
@pytest.mark.parametrize("nxt", list("場政區長民"))
def test_zh_todo_shi_exclusions(nxt):
    t = f"待辦事項市{nxt}的事情"
    assert zh_text.zh_marker_shi(t) == t


@pytest.mark.parametrize("title", ["經理", "副理", "協理", "主任", "專員", "工程師", "處長", "課長", "組長", "主管", "總監"])
def test_zh_owner_shi_each_title(title):
    assert zh_text.zh_marker_shi(f"負責人事許{title}，下一題") == f"負責人是許{title}，下一題"


@pytest.mark.parametrize("name,fixed", [("許", True), ("歐陽", True), ("歐陽明", True), ("歐陽明德", False)], ids=["1", "2", "3", "4"])
def test_zh_owner_shi_name_length(name, fixed):
    t = f"負責人事{name}經理"
    assert (zh_text.zh_marker_shi(t) != t) is fixed


@pytest.mark.parametrize("ch", list("室市師試"))
def test_zh_decision_shi_each_char(ch):
    assert zh_text.zh_marker_shi(f"供應商方面，決議{ch}替代料") == "供應商方面，決議是替代料"
    assert zh_text.zh_marker_shi(f"決議{ch}替代料") == f"決議{ch}替代料"          # 第二版：沒有「X方面」前文不改
    assert zh_text.zh_marker_shi(f"今天的決議{ch}") == f"今天的決議{ch}"          # 句尾 (後面沒有字) 不動


# 12-20 localnote@pc 已修 (原 strict xfail：中1：排除表不夠，逐字稿的真詞被改成「是」(zh_text.py:16-17；每個中文切片都經過))
@pytest.mark.parametrize("word", ["決議市場推廣預算增加", "決議室內裝修延後", "決議室外活動改期", "決議師資培訓延後",
                                  "決議試產五百臺", "決議試跑三天", "決議試算三個方案", "決議試營運兩週", "決議試單三十臺",
                                  "待辦事項市府公文回覆", "待辦事項市調報告", "待辦事項市值評估"],
                         ids=["shichang", "shinei", "shiwai", "shizi", "shichan", "shipao", "shisuan", "shiyingyun", "shidan",
                              "shifu", "shidiao", "shizhi"])
def test_zh_real_words_kept(word):
    assert zh_text.zh_marker_shi(word) == word


# 12-20 localnote@pc 已修 (原 strict xfail：低1：「負責人事」後面接「招募／行政／專案／資深」＋職稱，被當成人名＋職稱 (zh_text.py:13-18))
@pytest.mark.parametrize("text", ["林主任負責人事招募專員的面試", "王經理負責人事行政主管的考核", "陳協理負責人事專案經理的人選",
                                  "負責人事資深工程師的面談"], ids=["zhaomu", "xingzheng", "zhuanan", "zishen"])
def test_zh_owner_hr_phrase_kept(text):
    assert zh_text.zh_marker_shi(text) == text


@pytest.mark.parametrize("lang", ["zh", "", "auto"], ids=["zh", "empty", "auto"])
def test_fix_for_language_wired(lang):
    assert yc.fix_for_language("待辦事項市李協理安排回歸測試", lang) == "待辦事項是李協理安排回歸測試"


@pytest.mark.parametrize("lang", ["en", "fr", "es", "ms", "ar", "yue", "ja", "ko", "zh-TW", "cmn", "zh-tw", "ZH"])
def test_fix_for_language_other_langs_untouched(lang):
    """明確的其他語系不改；zh-TW／cmn／zh-tw／ZH 也走不到 (但 asr_language.load_asr_language 只會給 ASR_LANG_CHOICES，見報告)。"""
    t = "待辦事項市李協理安排回歸測試，決議試替代料"
    assert yc.fix_for_language(t, lang) == t


def test_asr_language_choices_have_no_zh_variant(monkeypatch, tmp_path):
    """設定只會是 ASR_LANG_CHOICES 裡的值 (zh-TW／cmn 寫不進去)：所以 fix_for_language 只認 zh 夠用。"""
    monkeypatch.setitem(sys.modules, "config", types.SimpleNamespace(DATA_DIR=str(tmp_path)))
    monkeypatch.delitem(sys.modules, "asr_language", raising=False)
    asr_language = importlib.import_module("asr_language")
    monkeypatch.delitem(sys.modules, "asr_language", raising=False)
    assert "zh" in asr_language.ASR_LANG_CHOICES
    assert not [c for c in asr_language.ASR_LANG_CHOICES if c.lower().startswith(("zh-", "cmn"))]


def test_auto_japanese_korean_return_first():
    """auto 判成日文／韓文的段先 return：夾在裡面的中文不修 (釘住現況，提醒 R5)。"""
    ja = "今日は 議題が あります 決議室李協理"
    ko = "네, 그럼 결정 決議室李協理"
    assert "決議室" in yc.fix_for_language(ja, "auto") and "決議室" in yc.fix_for_language(ko, "auto")


def test_p209_d1_counterexample_zh_not_identity():
    """P209 D1／fix_for_language docstring 寫「zh…其他語系原樣回傳」：bd47f5a 之後 zh 會改字 (反例；P209 的生成器剛好沒有觸發字所以沒抓到)。"""
    t = "出差方面，決議室李協理出差新加坡"
    assert yc.fix_for_language(t, "zh") != t
    assert "zh_text" in (yc.fix_for_language.__doc__ or "")          # R5 修好：docstring 寫明 zh／auto 經 zh_text


def test_p213_counterexample_auto_differs_from_yue_on_cantonese():
    """P213 的「粵語段 auto 與 yue 結果相同」：粵語段夾「決議試」時 auto 改成「是」、yue 不改 (反例，提醒 R5)。"""
    t = "供應商方面，決議試替代料，佢哋嘅系咁講"
    assert yc.looks_cantonese(t)
    assert yc.fix_for_language(t, "yue") == "供應商方面，決議試替代料，佢哋嘅係咁講"
    assert yc.fix_for_language(t, "auto") == "供應商方面，決議是替代料，佢哋嘅係咁講"


# 12-20 localnote@pc 已修 (原 strict xfail：提醒 R4：即時切片逐片修：「待辦事項市｜場調查」在切點分開時誤改，結果和整句修不同)
def test_slice_boundary_same_as_whole():
    a, b = "今天的待辦事項市", "場調查由王經理負責"
    per_slice = yc.fix_for_language(a, "zh") + yc.fix_for_language(b, "zh")
    assert per_slice == yc.fix_for_language(a + b, "zh")


# ---- 獨立寫的對照規則 (照 zh_text 檔頭 docstring) ----
_NAME_BAD = set("部的處室組課需請由與和是位名個人一二三四五六七八九十兩")
_TITLES = ("經理", "副理", "協理", "主任", "專員", "工程師", "處長", "課長", "組長", "主管", "總監")


def _cjk(c):
    return "一" <= c <= "鿿"


def _oracle_zh(text):
    """照 zh_text 第二版 docstring 獨立寫 (姓氏表、真詞表借 zh_text 的資料)。"""
    if not text:
        return text
    s = text
    sur = set(zh_text._SURNAME)

    def person_title(j):
        if j >= len(s) or s[j] not in sur:
            return False
        for k in (0, 1, 2):
            name = s[j + 1:j + 1 + k]
            if len(name) == k and all(_cjk(c) and c not in _NAME_BAD for c in name) and s[j + 1 + k:].startswith(_TITLES):
                return True
        return False

    # 1. 待辦事項市＋(各部門／各單位／姓氏開頭人名＋職稱)
    i = 0
    while True:
        i = s.find("待辦事項市", i)
        if i < 0:
            break
        j = i + 5
        if s[j:].startswith(("各部門", "各單位")) or person_title(j):
            s = s[:i + 4] + "是" + s[i + 5:]
        i += 5
    # 2. 「X方面(，)」＋決議＋室市師試＋(下一個字存在、不是真詞)
    i = 0
    while True:
        i = s.find("決議", i)
        if i < 0:
            break
        if s[:i].endswith(("方面，", "方面,", "方面")) and i + 3 < len(s):
            c, nxt = s[i + 2], s[i + 3]
            if c in zh_text._SHI_REAL and (_cjk(nxt) or nxt.isalnum() or nxt == "_") and nxt not in zh_text._SHI_REAL[c]:
                s = s[:i + 2] + "是" + s[i + 3:]
        i += 2
    # 3. (開頭／標點／空白)＋負責人事＋姓氏開頭人名＋職稱
    i = 0
    while True:
        i = s.find("負責人事", i)
        if i < 0:
            break
        if (i == 0 or s[i - 1] in "。，、；：,;:" or s[i - 1].isspace()) and person_title(i + 4):
            s = s[:i + 3] + "是" + s[i + 4:]
        i += 4
    return s


def _rand_zh(rng):
    pool = ["待辦事項市", "待辦事項", "決議", "決議室", "決議市", "決議師", "決議試", "決議事", "負責人事", "負責人", "市", "試", "室", "師", "事",
            "方面", "方面，", "供應商方面，決議", "，負責人事", "各部門", "各單位", "陳", "林", "許經理", "招募",
            "場", "政", "區", "長", "民", "行", "辦", "用", "驗", "點", "部", "的", "處", "是", "一", "兩", "許", "歐陽", "王", "李協",
            "經理", "主任", "工程師", "總監", "主管", "替代料", "驗證", "，", "。", " ", "　", "A", "3", "_", "Q1", "の"]
    return "".join(rng.choice(pool) for _ in range(rng.randint(0, 12)))


def test_zh_marker_shi_matches_oracle_random():
    """3,000 句隨機中文 (種子 2241)：zh_marker_shi 等於照 docstring 獨立寫的對照規則；冪等；只把「市試室師事」換成「是」、長度不變。"""
    rng = random.Random(SEED_ZH)
    n_changed = 0
    for _ in range(3000):
        t = _rand_zh(rng)
        got = zh_text.zh_marker_shi(t)
        assert got == _oracle_zh(t), (t, got, _oracle_zh(t))
        assert zh_text.zh_marker_shi(got) == got, t
        assert len(got) == len(t) and all(a == b or (a in "市試室師事" and b == "是") for a, b in zip(t, got)), t
        for lang in ("zh", "auto", ""):
            once = yc.fix_for_language(t, lang)
            assert yc.fix_for_language(once, lang) == once, (lang, t)
        n_changed += got != t
    assert n_changed > 50       # 第二版要前後文，改到的比第一版少 (種子 2241：71 句)


# ============================================================ 母帶保底 (meeting_minutes 錄完收尾)
def _master_fallback_block():
    """meeting_minutes 收尾「if asr_lang == 'yue': … elif asr_lang in ('ja', 'ko'): …」那段 (母帶保底也經過)。"""
    tree = ast.parse(MM_SRC)
    hits = [n for n in ast.walk(tree) if isinstance(n, ast.If) and ast.unparse(n.test) == "asr_lang == 'yue'"
            and "yue_colloquial_fix_for_language" in (ast.get_source_segment(MM_SRC, n) or "")]
    assert len(hits) == 1
    return textwrap.dedent(" " * hits[0].col_offset + ast.get_source_segment(MM_SRC, hits[0])) + "\n"


def _run_block(asr_lang, transcript):
    ns = {"asr_lang": asr_lang, "transcript": transcript, "yue_colloquial_fix": yc.yue_colloquial_fix,
          "ms_spelling_fix": importlib.import_module("ms_spelling").ms_spelling_fix,
          "yue_colloquial_fix_for_language": yc.fix_for_language, "zh_marker_shi": zh_text.zh_marker_shi}
    exec(compile(_master_fallback_block(), "<mm-master-fallback>", "exec"), ns)
    return ns["transcript"]


def test_master_fallback_block_runs_yue_and_ja():
    """守門：這段取得到、粵語與日文會經過 (確定 exec 的是產品那段)。"""
    assert _run_block("yue", "佢系咁講") == "佢係咁講"
    assert _run_block("ja", "今日は 議題が あります") != "今日は 議題が あります"


# 12-20 localnote@pc 已修 (原 strict xfail：低5：母帶保底 (即時切片沒有結果) 的中文稿 zh／auto 沒有經過 zh_marker_shi (meeting_minutes.py:2138-2146))
@pytest.mark.parametrize("lang", ["zh", "auto"])
def test_master_fallback_zh_gets_marker_shi(lang):
    assert _run_block(lang, "待辦事項市李協理安排回歸測試") == "待辦事項是李協理安排回歸測試"


# ============================================================ post_process_minutes 的順序
def test_post_process_order_wired(mm):
    """2–5 都接在最後，順序 split → dedupe → tidy → redundancy → decision_shi。"""
    src = ast.get_source_segment(MM_SRC, next(n for n in ast.walk(ast.parse(MM_SRC))
                                              if isinstance(n, ast.FunctionDef) and n.name == "post_process_minutes"))
    order = [m for m in re.findall(r"_safe_post\((\w+)", src)]
    assert order[-5:] == ["split_glued_bullets", "fix_decision_shi", "drop_duplicate_bullets", "tidy_todo_topic_items",
                          "drop_todo_item_redundancy"]       # R1 修好：decision_shi 移到 dedupe 前


def test_post_process_split_then_dedupe(mm):
    md = ("## 摘要\n- 客戶訂單：60臺試單\n- 萬市活動：45 萬 - 客戶訂單：60臺試單\n\n" + HEAD + "| 回覆客戶 | 王經理 | 週五 |\n\n## 決議\n- 無")
    out = mm.post_process_minutes(md, "客戶訂單六十臺試單，萬市活動四十五萬，請王經理週五回覆客戶。")
    assert out.count("客戶訂單：60臺試單") == 1 and "- 萬市活動：45 萬" in out


def test_post_process_todo_rows_merged_before_tidy(mm):
    """先拿掉負責人／日期後兩列變成同一事項：前面的 ground_todo_table 已經合併 (查過不是問題)。"""
    md = ("## 摘要\n- 交期\n\n" + HEAD + "| 週五前回報交期 | 李協理 | 週五 |\n| 回報交期 | 李協理 | 週五 |\n\n## 決議\n- 無")
    out = mm.post_process_minutes(md, "請李協理週五前回報交期。")
    assert _todo_rows(out.split("\n\n## 決議")[0]) == ["| 回報交期 | 李協理 | 週五 |"]


# 12-20 localnote@pc 已修 (原 strict xfail：提醒 R1：fix_decision_shi 在 dedupe 之後，改完和摘要重複的條目留著；再跑一次才拿掉 (meeting_minutes.py:717-721))
def test_post_process_decision_shi_then_no_duplicate(mm):
    md = ("## 摘要\n- 決議是替代料持續驗證\n\n" + HEAD + "| 回覆客戶 | 王經理 | 週五 |\n\n## 決議\n- 決議試替代料持續驗證\n- 價格下週再議")
    tr = "決議是替代料持續驗證，價格下週再議，請王經理週五回覆客戶。"
    out = mm.post_process_minutes(md, tr)
    assert out.count("決議是替代料持續驗證") == 1, out


# 12-20 localnote@pc 已修 (原 strict xfail：提醒 R2：拆出來的「工時：1.5 小時」和摘要的「工時：15 小時」dedupe key 相同 (key 去掉「.」)，被當重複拿掉)
def test_post_process_split_dedupe_keeps_decimal(mm):
    md = ("## 摘要\n- 工時：15 小時\n\n" + HEAD + "| 回覆客戶 | 王經理 | 週五 |\n\n## 決議\n- 排程定案 - 工時：1.5 小時\n- 價格下週再議")
    out = mm.post_process_minutes(md, "工時十五小時，排程定案工時一點五小時，價格下週再議，請王經理週五回覆客戶。")
    assert "工時：1.5 小時" in out, out


def test_redundancy_tbd_when_kept():
    """(mac dr A) 時間欄「待定」：「| 時程待定再議 | 王經理 | 待定 |」不切成「時程再議」。"""
    assert _todo("| 時程待定再議 | 王經理 | 待定 |") == "| 時程待定再議 | 王經理 | 待定 |"


def test_split_drops_trailing_empty_label():
    """(mac dr C) 「- 預算：30 萬 - 教育訓練：」拆開後只有標籤的「教育訓練：」拿掉。"""
    assert _split_summary("- 預算：30 萬 - 教育訓練：") == ["- 預算：30 萬"]
