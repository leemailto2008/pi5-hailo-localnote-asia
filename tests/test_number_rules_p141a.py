"""P141a（2026-12-09 localnote@mac）：P127 審查沒做的 4 類。規則 (PC localnote)：寧可不換、不放行；先有失敗的測試；不改已經通過的行為。
1. 短句判不出是英文時不換也不檢查 → 連著兩個以上、合得成一個數的英文數字詞本身算「看得出是英文」。
2. 數值補救時不相干的「一個」「第一場」跟著變成「1個」「第1場」→ 原文不缺 1 時，單獨的「一」不換。
3. 「a thirty second timeout」被合成 32、譯文寫 32 秒被放行 → 不是日期的「… second」不合成。
4. twenty and five、twenty two-way、the second hundred 在「原文允許的寫法」還留著 25、22、200 → 和送模型前不換的規則一致，不放行。
1–3 原本的失敗測試在 tests/test_review_1208_p127.py (xfail)，修好後拿掉 xfail；這裡是 4 的失敗測試和每一類「不該動的」。
"""
import pytest

import transcript_translate as tt


def ok(src, tr):
    return tt.unit_ok(src, tt.postfix(src, tr, "zh"), "zh")


# ================= 1. 短句：有連著的英文數字詞就看得出是英文 =================
@pytest.mark.parametrize("src,want,right,wrong", [
    ("Twenty-two people.", "22 people.", "22人。", "25人。"),
    ("Twenty-two people have signed up.", "22 people have signed up.", "已有二十二人報名。", "已有二十五人報名。"),
    ("About eight hundred thousand.", "About 800,000.", "大約八十萬。", "大約八百萬。"),
    ("Yes, two hundred and fifty units.", "Yes, 250 units.", "對，250台。", "對，兩百台。"),
    ("One thousand five hundred boxes.", "1,500 boxes.", "一千五百箱。", "五千箱。"),
    ("Okay, ninety-two percent.", "Okay, 92 percent.", "好，百分之九十二。", "好，百分之九十五。"),
    ("April twenty eighth, right?", "April 28th, right?", "4月28日，對嗎？", "4月18日，對嗎？"),
    ("Budget: a hundred and fifty thousand.", "Budget: 150,000.", "預算：15萬。", "預算：150萬。"),
])
def test_short_sentence_with_a_compound_number(src, want, right, wrong):
    assert tt._judgeable_source(src)
    assert tt.prepare_source(src, "zh") == want
    assert ok(src, right)
    assert not ok(src, wrong)


@pytest.mark.parametrize("src", [
    "Next topic.", "About thirty seats.", "Okay, thanks everyone.",            # 沒有連著的數字詞：照舊看不出來、不判
    "Items one two three.", "Two twenty sharp.", "Twenty twenty-four budget.",   # 連著但合不成一個數：不算證據
    "Six million euros.", "Six million.", "Le second million.",                # 只有英法同形的詞 (six、million、second)：不算證據
    "Ten million pesos.",                                                      # ten 也是西文的字
    "Dan sold twenty-two units.",                                              # 有外文功能詞 (dan 是印尼文的「和」)：照舊
])
def test_short_sentences_that_stay_unjudged(src):
    assert not tt._judgeable_source(src)
    assert tt.prepare_source(src, "zh") == src


@pytest.mark.parametrize("src", [
    "Il reste six million dans le budget de cette année.",
    "Le second million est pour le four et les machines.",
    "Hay once personas y ten cuidado con el presupuesto.",
    "Wir haben eine Million Euro und der zweite Second Level Support ist neu.",
    "Il y a vingt-deux personnes et le four est à quatre-vingt-dix degrés, twenty-two.",
    "Ada twenty two orang dan kami akan datang.",                              # 馬來文夾英文數字詞，有馬來文功能詞
    "予算は twenty two 万円です。",
])
def test_foreign_sentences_stay_untouched(src):
    assert tt.prepare_source(src, "zh") == src
    assert tt.invented_numbers(src, "這裡有 99 個。", "zh") == [] or tt._CJK_RE.search(src)


def test_long_english_sentences_judged_as_before():
    for src in ("Twenty-two people have signed up so far.", "The customer wants two hundred sample units by Friday.",
                "There is a presentation skills course on September second with thirty seats."):
        assert tt._judgeable_source(src)
    assert tt._judgeable_source("我們有二十二人") and not tt._judgeable_source("こんにちは、twenty two です")


# ================= 2. 原文不缺 1 時，單獨的「一」不換 =================
@pytest.mark.parametrize("src,tr,want", [
    ("We sold twenty-two units to one customer in the north.", "我們賣了二十二台給北部的一個客戶。", "我們賣了22台給北部的一個客戶。"),
    ("Twenty-two people joined the first session of the training.", "二十二人參加了第一場訓練。", "22人參加了第一場訓練。"),
    ("Twenty-two people will join the next step of the plan for one year.", "二十二人會參加下一步的計畫，為期一年。",
     "22人會參加下一步的計畫，為期一年。"),
    ("The rate is one percent for twenty-two units in the plant.", "廠裡二十二台的比率是百分之一。", "廠裡22台的比率是百分之一。"),
    ("We need twenty-two units, one at a time, for the test.", "我們測試需要二十二台，一次一台。", "我們測試需要22台，一次一台。"),
])
def test_lone_yi_is_left_when_one_is_not_missing(src, tr, want):
    assert tt.postfix(src, tr, "zh") == want
    assert ok(src, tr)


@pytest.mark.parametrize("src,tr,want", [
    # 不該動的：原文缺 1 (寫成阿拉伯數字) 時照換
    ("We sold 22 units to 1 customer in the north.", "我們賣了二十二台給北部的一個客戶。", "我們賣了22台給北部的1個客戶。"),
    # 日期的「一月」照換
    ("The launch is set for January 5 with twenty-two people on the team.", "上市定在一月五日，團隊有二十二人。", "上市定在1月5日，團隊有22人。"),
    # 其他國字數字照舊整句換
    ("There are 10 rounds on September 2 for the team.", "九月二日有十輪。", "9月2日有10輪。"),
    ("We have twenty-two units and thirty seats for the team.", "我們有二十二台和三十個座位給團隊。", "我們有22台和30個座位給團隊。"),
    ("Its yield is ninety-two percent for the last batch.", "上一批的良率是百分之九十二。", "上一批的良率是92%。"),
    ("We have one hundred and eleven units for the team.", "我們有一百一十一台給團隊。", "我們有111台給團隊。"),
    # 本來就對得上的不動
    ("Twenty-two people have signed up so far.", "目前已有22人報名，一個都沒少。", "目前已有22人報名，一個都沒少。"),
    ("We keep one copy for the team.", "我們留一份給團隊。", "我們留一份給團隊。"),
])
def test_number_fix_unchanged_cases(src, tr, want):
    assert tt.postfix(src, tr, "zh") == want


def test_fix_numerals_returns_the_same_object_when_nothing_changes():
    tr = "目前已有22人報名，一個都沒少。"
    assert tt.fix_numerals("Twenty-two people have signed up so far.", tr, "zh") is tr
    wrong = "目前已有二十五人報名，一個都沒少。"                      # 換了也對不上：原樣回傳
    assert tt.fix_numerals("Twenty-two people have signed up so far.", wrong, "zh") is wrong


# ================= 3. 不是日期的「… second」不合成 =================
@pytest.mark.parametrize("src,right,wrong", [
    ("We set a thirty second timeout for the call with the vendor.", "我們為和供應商的通話設了30秒的逾時。", "我們為和供應商的通話設了32秒的逾時。"),
    ("We keep a ninety second window for the test on the line.", "我們在產線上的測試保留90秒的時間。", "我們在產線上的測試保留92秒的時間。"),
    ("There is a one hundred twenty second delay on the line for the team.", "團隊的產線有120秒的延遲。", "團隊的產線有122秒的延遲。"),
    ("We made a forty-five second clip for the team on the line.", "我們幫產線的團隊做了45秒的短片。", "我們幫產線的團隊做了47秒的短片。"),
])
def test_duration_second(src, right, wrong):
    assert tt._judgeable_source(src)
    assert ok(src, right)
    assert not ok(src, wrong)
    assert tt.prepare_source(src, "zh") == src                      # 送模型前照舊不換


@pytest.mark.parametrize("text,value", [
    ("on the twenty second of May", 22.0), ("May twenty second", 22.0), ("May the twenty second", 22.0),
    ("We meet on the twenty second of this month.", 22.0), ("the thirty second of the month", 32.0),
    ("on the twenty first of May", 21.0), ("the twenty third item", 23.0), ("on the one hundred and first day", 101.0),
])
def test_ordinals_that_stay_allowed(text, value):
    assert value in tt.en_compound_numbers(text)


def test_date_second_translation_still_passes():
    src = "The launch is set for the twenty second of May at the main office."
    assert ok(src, "上市定在5月22日，地點在總公司。")
    src = "The launch is set for May twenty second at the main office."
    assert tt.prepare_source(src, "zh") == "The launch is set for May 22nd at the main office."
    assert ok(src, "上市定在5月22日，地點在總公司。") and not ok(src, "上市定在5月23日，地點在總公司。")


# ================= 4. 「原文允許的寫法」和送模型前不換的規則一致 =================
@pytest.mark.parametrize("src,right,wrong", [
    ("We ordered twenty and five of them were broken in the box.", "我們訂了20個，其中5個在箱子裡壞了。", "我們訂了25個，在箱子裡都壞了。"),
    ("We need twenty two-way radios for the team in the plant.", "我們廠裡的團隊需要20台雙向無線電。", "我們廠裡的團隊需要22台雙向無線電。"),
    ("We shipped the second hundred units to the customer this week.", "這週我們把第二批100台出貨給客戶。", "這週我們出貨了200台給客戶。"),
    ("We sold one hundred one-way tickets to the team this week.", "這週我們賣了100張單程票給團隊。", "這週我們賣了101張單程票給團隊。"),
    ("We expect between fifty and one hundred units from the vendor this year.", "我們預計今年從供應商拿到50到100台。", "我們預計今年從供應商拿到5100台。"),
    ("We expect between five hundred and one thousand units from the vendor this year.", "我們預計今年從供應商拿到500到1000台。",
     "我們預計今年從供應商拿到501000台。"),
    ("We passed the third million last week with the team.", "上週我們和團隊突破了第三個一百萬。", "上週我們和團隊突破了300萬。"),
])
def test_values_refused_for_the_model_are_not_allowed_forms_either(src, right, wrong):
    assert tt._judgeable_source(src)
    assert tt.prepare_source(src, "zh") == src                      # 送模型前本來就不換 (P125)
    assert not ok(src, wrong), tt.en_compound_numbers(src)
    assert ok(src, right)


@pytest.mark.parametrize("text,values", [
    # 不該動的：這些照舊是原文允許的寫法
    ("the first hundred units", {100.0}), ("the first hundred and fifty units", {150.0}), ("the first two hundred units", {200.0}),
    ("It costs five hundred and one thousand dollars.", {501000.0}), ("one hundred and five units", {105.0}),
    ("between two thousand and three thousand units", {2000.0, 3000.0}), ("between five hundred and one thousand units", {500.0, 1000.0}),
    ("twenty-four-hour shifts", {24.0}), ("the five hundred-unit order", {500.0}), ("a two-hundred-page report", {200.0}),
    ("Twenty-two people have signed up so far.", {22.0}), ("about a hundred units, maybe a thousand", {100.0, 1000.0}),
    ("We need two hundred sample units and one hundred and fifty thousand dollars.", {200.0, 150000.0}),
    ("April first two thousand twenty six", {2026.0}), ("on the twenty first and two hundred more", {21.0, 200.0}),
])
def test_allowed_forms_that_stay(text, values):
    assert values <= set(tt.en_compound_numbers(text))


@pytest.mark.parametrize("text,gone", [
    ("We ordered twenty and five of them were broken", 25.0), ("We need twenty two-way radios", 22.0),
    ("the second hundred units", 200.0), ("one hundred one-way tickets", 101.0), ("between fifty and one hundred units", 5100.0),
    ("between five hundred and one thousand units", 501000.0), ("a thirty second timeout", 32.0),
    ("a one hundred twenty second window", 122.0), ("twenty first-time buyers", 21.0),
])
def test_merged_values_are_gone(text, gone):
    assert gone not in tt.en_compound_numbers(text)
