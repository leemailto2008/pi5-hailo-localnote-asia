"""P141b（2026-12-09 localnote@mac）：P125 待決的 6 項裡 Mac 上能定的 3 項 (3、4、5)。規則 (PC localnote)：寧可不換、不放行；
先有失敗的測試；不改已經通過的行為。1、2 要在 .228 上量模型；6 會動到 P125 已經通過的掃描測試 (見報告)。
3. one thousand, two hundred and fifty：逗號把一個數拆成「1,000, 250」→ 兩串都不換 (照原文送)，允許的寫法不變。
4. April twenty eight two thousand twenty six：整串合不成一個數，對的譯文 (2026年4月28日) 被擋 → 月份後面「日＋年份」
   只有一種切法時，兩個數都算原文的數；送模型前照舊不換。
5. twenty‑two (U+2011 不斷行連字號)、twenty‐two (U+2010)：當成 hyphen。en dash (–) 常用來寫範圍，不當成 hyphen。
"""
import pytest

import transcript_translate as tt


def ok(src, tr):
    return tt.unit_ok(src, tt.postfix(src, tr, "zh"), "zh")


# ================= 3. 逗號 =================
@pytest.mark.parametrize("src", [
    "We have one thousand, two hundred and fifty units in the plant for the team.",
    "The budget is two million, five hundred thousand dollars for the year.",
    "We need three thousand, forty units for the line this month.",
    "One thousand, two hundred fifty units were shipped to the customer.",
])
def test_comma_inside_a_number_is_not_split_into_two(src):
    """「1,000, 250」：模型看到的是兩個數。兩串都照原文送，不替說的人決定是一個數還是兩個。"""
    assert tt.prepare_source(src, "zh") == src
    assert tt.en_number_words_to_digits(src) == src


def test_comma_case_checks():
    src = "We have one thousand, two hundred and fifty units in the plant for the team."
    assert ok(src, "我們廠裡有1000台、250台給團隊。")                 # 照舊：兩個數都是原文的數
    assert not ok(src, "我們廠裡有1350台給團隊。")                    # 照舊擋
    assert set(tt.en_compound_numbers(src)) == {1000.0, 250.0, 1250.0}   # P141b 補充 (PC 定)：1250 也算原文允許的寫法


@pytest.mark.parametrize("src,want", [
    # 不該動的：逗號後面不是比前面小的數 (清單)、前面不是 thousand／million／billion
    ("We had one thousand, two thousand and then three thousand units.", "We had 1,000, 2,000 and then 3,000 units."),
    ("We need twenty two, thirty three and forty four units.", "We need 22, thirty three and forty four units."),   # and 接在個位後面 (P125)
    ("We have two hundred, fifty of them broken.", "We have 200, fifty of them broken."),
    ("Rooms twenty one, twenty two and twenty three are free.", "Rooms 21, twenty two and twenty three are free."),
    ("We need one thousand two hundred and fifty units.", "We need 1,250 units."),
    ("We have one thousand, and that is enough for the team.", "We have 1,000, and that is enough for the team."),
])
def test_comma_rule_leaves_lists(src, want):
    assert tt.en_number_words_to_digits(src) == want


# ================= 4. 月份＋日＋年份，日用基數 =================
@pytest.mark.parametrize("src,right,wrongs", [
    ("The launch is set for April twenty eight two thousand twenty six at the main office.", "上市定在2026年4月28日，地點在總公司。",
     ["上市定在2026年4月18日，地點在總公司。", "上市定在2028年4月26日，地點在總公司。"]),   # 4月8日 照舊會過：見報告 (單一個詞 eight＝8)
    ("The audit is on March thirty one two thousand twenty five at the plant.", "稽核在2025年3月31日，在工廠。",
     ["稽核在2025年3月13日，在工廠。", "稽核在2015年3月31日，在工廠。"]),
    ("We met on May twenty nineteen ninety nine in the old office.", "我們在1999年5月20日在舊辦公室見面。",
     ["我們在1999年5月29日在舊辦公室見面。"]),
])
def test_cardinal_day_then_year(src, right, wrongs):
    assert tt._judgeable_source(src)
    assert ok(src, right)
    for w in wrongs:
        assert not ok(src, w), w
    assert tt.prepare_source(src, "zh") == src                      # 送模型前照舊不換 (寧可不換)


@pytest.mark.parametrize("text,values", [
    ("April twenty eight two thousand twenty six", {28.0, 2026.0}), ("on March thirty one two thousand twenty five", {31.0, 2025.0}),
])
def test_cardinal_day_then_year_values(text, values):
    assert values <= set(tt.en_compound_numbers(text))


@pytest.mark.parametrize("text,gone", [
    # 不該動的：前面不是月份、切法不只一種、日不在 1–31、年份不到 1000 的，照舊不收
    ("we need twenty eight two thousand twenty six units", 28.0),
    ("April twenty twenty six", 20.0), ("April twenty twenty six", 26.0),
    ("April forty two two thousand", 42.0), ("May twenty eight two hundred", 28.0),
])
def test_cardinal_day_then_year_only_after_a_month(text, gone):
    assert gone not in tt.en_compound_numbers(text)


# ================= 5. U+2010／U+2011 連字號 =================
@pytest.mark.parametrize("src,want", [
    ("There are twenty‑two people on the list for the training.", "There are 22 people on the list for the training."),
    ("There are twenty‐two people on the list for the training.", "There are 22 people on the list for the training."),
    ("We need one hundred and twenty‑five units for the team.", "We need 125 units for the team."),
    ("The cutover is on April twenty‑eighth for the team.", "The cutover is on April 28th for the team."),
])
def test_unicode_hyphens(src, want):
    assert tt.prepare_source(src, "zh") == want
    assert tt.en_number_words_to_digits(src) == want


def test_unicode_hyphen_checks():
    src = "There are twenty‑two people on the list for the training."
    assert ok(src, "訓練名單上有22人。") and not ok(src, "訓練名單上有25人。")
    assert 22.0 in tt.en_compound_numbers(src)


@pytest.mark.parametrize("src", [
    "Pages twenty–thirty are for the team.",                     # en dash：範圍，不換
    "Pages twenty—two are for the team.",                        # em dash
    "We keep a two‑way channel for the team.",                   # 單一個數字詞＋複合詞：照舊不換
    "We need twenty two‑way radios for the team.",               # P125：數量後面接複合詞不換，U+2011 也一樣
])
def test_dashes_that_stay(src):
    assert tt.en_number_words_to_digits(src) == src


# ================= P141b 補充 (PC localnote 12-09 定的)：逗號那類不換，但譯文要有兩組其中一組 =================
# 原文照舊不換；譯文要有 {1000 和 250} 或 {1250}；1250 也算原文允許的寫法 (不然「一千兩百五十台」「1,250台」被多編檢查擋)。
# mac dr 抽查：只做第 3 項時「1000台」「250台」「很多台」都通過 (數值比對不再要求原文的數)，和「寧可不放行」相反。
COMMA = "We shipped one thousand, two hundred and fifty units to the customer last month."


@pytest.mark.parametrize("tr", ["上個月我們出貨了1250台給客戶。", "上個月我們出貨了一千兩百五十台給客戶。", "上個月我們出貨了1000、250台給客戶。",
                                "上個月我們出貨了1,250台給客戶。", "上個月我們出貨了一千、兩百五十台給客戶。"])
def test_comma_pair_right_translations_pass(tr):
    assert ok(COMMA, tr)


@pytest.mark.parametrize("tr", ["上個月我們出貨了1000台給客戶。", "上個月我們出貨了250台給客戶。", "上個月我們出貨了很多台給客戶。",
                                "上個月我們出貨了1350台給客戶。", "上個月我們出貨了1000、350台給客戶。"])
def test_comma_pair_wrong_translations_blocked(tr):
    assert not ok(COMMA, tr)


@pytest.mark.parametrize("src,rights,wrongs", [
    ("The budget is two million, five hundred thousand dollars for the year.", ["今年的預算是250萬美元。", "今年的預算是200萬和50萬美元。"],
     ["今年的預算是200萬美元。", "今年的預算是50萬美元。", "今年的預算很多。"]),
    ("We need three thousand, forty units for the line this month.", ["這個月產線需要3040台。", "這個月產線需要3000台和40台。"],
     ["這個月產線需要3000台。", "這個月產線需要40台。"]),
])
def test_comma_pair_other_scales(src, rights, wrongs):
    for tr in rights:
        assert ok(src, tr), tr
    for tr in wrongs:
        assert not ok(src, tr), tr


def test_comma_pair_source_still_not_converted():
    assert tt.prepare_source(COMMA, "zh") == COMMA
    assert {1000.0, 250.0, 1250.0} <= set(tt.en_compound_numbers(COMMA))


@pytest.mark.parametrize("src,tr,want", [
    # 不該動的：其他沒換的句子照舊
    ("The launch is set for the twenty second of May at the main office.", "上市定在5月22日，地點在總公司。", True),
    ("The launch is set for the twenty second of May at the main office.", "上市定在5月2日，地點在總公司。", True),   # 第 6 項，照舊 (見報告)
    ("We need twenty two-way radios for the team in the plant.", "我們廠裡的團隊需要20台雙向無線電。", True),
    ("We expect between fifty and one hundred units from the vendor this year.", "我們預計今年從供應商拿到50到100台。", True),
    ("We expect between fifty and one hundred units from the vendor this year.", "我們預計今年從供應商拿到很多台。", True),
    ("We had one thousand, two thousand and then three thousand units for the team.", "我們給團隊的有1000、2000、3000台。", True),
    ("We have two hundred, fifty of them broken in the plant for the team.", "廠裡給團隊的有200台，其中50台壞了。", True),
    ("There are thirty seats for the training of the team this month.", "這個月團隊的訓練有三十個座位。", True),
])
def test_other_unconverted_sentences_unchanged(src, tr, want):
    assert ok(src, tr) is want
