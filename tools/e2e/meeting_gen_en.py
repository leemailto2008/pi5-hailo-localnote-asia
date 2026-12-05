#!/usr/bin/env python3
"""英文測試會議腳本產生器 (deterministic；meeting_gen.py 的英文版，介面相同：build_meeting(minutes, seed, target_s))。

12-06：輪流 NPU 模式「英文會議錄音中預先整理」沒有長英文測資可量 (en_long 只有 5.6 分)。議題模板與中文版同一套
(訂單／韌體／預算／招募…)，每個議題有可核對事實 (數字同時接受阿拉伯數字與英文寫法)，結尾總結重述決議與待辦。
fixture／音檔名 meeting_en_<分>min (gen_test_audio.py --lang en)，run_suite.py --en en_<分>min。

usage:
  meeting_gen_en.py --minutes 10 30 60 --out tools/e2e/fixtures
"""
import argparse
import json
import os
import random

WORDS_PER_SEC = 2.6      # edge-tts en-US 預設語速約 155 字/分 (不含句間停頓)；實際長度由 gen_test_audio 合成後校正
LINE_GAP_S = 0.6
TOPIC_GAP_S = 1.2
LEAD_S, TAIL_S = 1.0, 1.5
MAX_AUDIO_S = 14390
SHORT_MINUTES = (10, 30)
LONG_MINUTES = (45, 60, 90, 120)
LONG_SERIES_SEED = 46007
MAX_TOPICS = 1000

SPEAKERS = {"A": "en-US-GuyNeural", "B": "en-US-JennyNeural", "C": "en-US-AriaNeural"}

_ONES = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve",
         "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"]
_TENS = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December"]
MONTH_ABBR = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def en_words(n: int) -> str:
    """0..999,999 的英文寫法 (twenty-two、one hundred fifty、twelve hundred 不用)。"""
    if n < 20:
        return _ONES[n]
    if n < 100:
        t, o = divmod(n, 10)
        return _TENS[t] + (f"-{_ONES[o]}" if o else "")
    if n < 1000:
        h, rest = divmod(n, 100)
        return f"{_ONES[h]} hundred" + (f" {en_words(rest)}" if rest else "")
    th, rest = divmod(n, 1000)
    return f"{en_words(th)} thousand" + (f" {en_words(rest)}" if rest else "")


def ordinal(d: int) -> str:
    suf = "th" if 11 <= d % 100 <= 13 else {1: "st", 2: "nd", 3: "rd"}.get(d % 10, "th")
    return f"{d}{suf}"


def num_aliases(n: int, unit: str = "") -> list:
    """數字＋單位的寫法：30 units／30-unit／thirty units (ASR 小數字常寫成英文字)。"""
    if not unit:
        return sorted({f"{n:,}", str(n), en_words(n)})
    sing = unit[:-1] if unit.endswith("s") else unit
    al = {f"{n} {unit}", f"{n:,} {unit}", f"{en_words(n)} {unit}", f"{n}-{sing}", f"{en_words(n)}-{sing}"}
    return sorted(al)


def pct_aliases(n: int) -> list:
    return [f"{n}%", f"{n} percent", f"{en_words(n)} percent"]


def date_text(m: int, d: int) -> str:
    return f"{MONTHS[m - 1]} {ordinal(d)}"


def date_aliases(m: int, d: int) -> list:
    return [f"{MONTHS[m - 1]} {d}", f"{MONTH_ABBR[m - 1]} {d}", f"{MONTH_ABBR[m - 1]}. {d}", f"{m}/{d}", f"{d} {MONTHS[m - 1]}"]


def money_text(k: int) -> str:
    return f"{k} thousand dollars"


def money_aliases(k: int) -> list:
    """k 千美元：120 thousand／120,000／120000／120K。"""
    return [f"{k} thousand", f"{k * 1000:,}", f"{k * 1000}", f"{k}K", f"{k}k", f"{en_words(k)} thousand"]


POOL = {
    "company": ["Lotus Tech", "Bright Optics", "Nova Systems", "Apex Motors", "Blue Harbor", "Summit Labs", "Redwood Power", "Silver Lake"],
    "person": ["Mary", "David", "Kevin", "John", "Susan", "Linda", "Tom", "Grace", "Peter", "Emily"],
    "product": ["smart meter", "Bluetooth headset", "industrial gateway", "thermostat module", "car camera", "power supply"],
    "city": ["Chicago", "Austin", "Boston", "Denver", "Seattle", "Phoenix"],
    "dept": ["R&D", "sales", "manufacturing", "quality", "IT"],
    "weekday": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"],
    "part": ["power chip", "housing mold", "antenna module", "battery cell"],
    "issue": ["Bluetooth disconnects", "slow boot", "firmware crashes", "high power drain"],
    "defect": ["stuck buttons", "scratched housings", "loose connectors", "dead pixels"],
    "course": ["security", "project management", "quality engineering", "presentation skills"],
    "system": ["new ERP", "warehouse management", "customer ticketing", "HR attendance"],
    "location": ["warehouse two", "the third-floor line", "the parking garage", "the assembly area"],
}


def topic_library():
    """每個模板回傳 (keyword, lines[(spk, text)], facts{label: aliases}, recap{decision, todo, facts})."""
    def order(k, r, s):
        m, d = r.randint(1, 12), r.randint(1, 28); qty = r.choice([120, 150, 200, 300, 500]); pct = r.choice([5, 6, 8, 10, 12])
        trial = r.choice([30, 50, 60, 80]); wd = r.choice(POOL["weekday"])
        lines = [("A", f"Topic {k} is a customer order. {s['company']} in {s['city']} wants {qty} {s['product']} samples by {date_text(m, d)}."),
                 ("B", f"They think the unit price is too high and want a {pct} percent discount."),
                 ("C", f"I suggest we sign a {trial}-unit trial order first, keep the new quote, and talk again after the trial."),
                 ("A", f"Agreed. {s['person']} owns this and will reply to the customer by {wd}.")]
        facts = {"samples": num_aliases(qty), "due": date_aliases(m, d), "discount": pct_aliases(pct),
                 "trial": num_aliases(trial, "units"), "owner": [s["person"]], "customer": [s["company"]]}
        return "order", lines, facts, {"decision": f"we sign a {trial}-unit trial order", "todo": f"{s['person']} replies to {s['company']} by {wd}",
                                       "facts": {"trial": facts["trial"], "owner": [s["person"]]}}

    def firmware(k, r, s):
        m, d = r.randint(1, 12), r.randint(1, 28); n = r.choice([3, 5, 10]); n2 = r.choice([20, 30, 50, 100])
        lines = [("B", f"Topic {k} is the firmware update for the {s['product']}. The reported problem is {s['issue']}, and the fix should ship on {date_text(m, d)}."),
                 ("A", f"{s['person']}, please plan the testing. We need at least {n} rounds of regression tests."),
                 ("C", f"Before the rollout we run it on {n2} devices for three days, and update everything if there are no problems.")]
        facts = {"ship": date_aliases(m, d), "rounds": num_aliases(n, "rounds"), "devices": num_aliases(n2, "devices"),
                 "owner": [s["person"]], "issue": [s["issue"]]}
        return "firmware", lines, facts, {"decision": f"the firmware fix ships on {date_text(m, d)}", "todo": f"{s['person']} plans the regression tests",
                                          "facts": {"ship": facts["ship"], "owner": [s["person"]]}}

    def budget(k, r, s):
        m, d = r.randint(1, 12), r.randint(1, 28); money = r.choice([80, 120, 150, 200, 350]); hw = r.choice([20, 30, 40, 50]); hc = r.choice([2, 3, 4])
        lines = [("A", f"Topic {k} is the budget. Next year the {s['dept']} budget is {money_text(money)}, and hardware takes {money_text(hw)} of that."),
                 ("B", f"For headcount we need {hc} more engineers."),
                 ("A", f"{s['person']} will send the budget sheet to finance by {date_text(m, d)}.")]
        facts = {"total": money_aliases(money), "hardware": money_aliases(hw), "headcount": num_aliases(hc, "more engineers"),
                 "due": date_aliases(m, d), "owner": [s["person"]]}
        return "budget", lines, facts, {"decision": f"the {s['dept']} budget is {money_text(money)}", "todo": f"{s['person']} sends the budget sheet",
                                        "facts": {"total": facts["total"], "owner": [s["person"]]}}

    def hiring(k, r, s):
        m, d = r.randint(1, 12), r.randint(1, 28); hc = r.choice([2, 3, 5]); n = r.choice([8, 12, 15]); n2 = r.choice([3, 4, 6])
        lines = [("C", f"Topic {k} is hiring. {s['dept']} has {hc} open positions, and we have interviewed {n} candidates so far."),
                 ("A", f"Next week there will be {n2} more interviews, led by {s['person']}."),
                 ("B", f"We hope the new people can start by {date_text(m, d)}.")]
        facts = {"openings": num_aliases(hc, "open positions"), "interviewed": num_aliases(n, "candidates"),
                 "interviews": num_aliases(n2, "more interviews"), "start": date_aliases(m, d), "owner": [s["person"]]}
        return "hiring", lines, facts, {"decision": f"new hires start by {date_text(m, d)}", "todo": f"{s['person']} leads the interviews",
                                        "facts": {"start": facts["start"], "owner": [s["person"]]}}

    def supplier(k, r, s):
        m, d = r.randint(1, 12), r.randint(1, 28); days = r.choice([7, 10, 14, 21]); pct = r.choice([85, 90, 92, 95]); wd = r.choice(POOL["weekday"])
        lines = [("B", f"Topic {k} is a supplier issue. The {s['part']} from {s['company']} is delayed to {date_text(m, d)}, {days} days later than planned."),
                 ("C", f"We are qualifying an alternative part, and its yield is {pct} percent right now."),
                 ("A", f"{s['person']}, please confirm with them and report back on {wd}.")]
        facts = {"new_date": date_aliases(m, d), "delay": num_aliases(days, "days"), "yield": pct_aliases(pct),
                 "supplier": [s["company"]], "owner": [s["person"]]}
        return "supplier", lines, facts, {"decision": "we keep qualifying the alternative part", "todo": f"{s['person']} reports on the {s['company']} delivery on {wd}",
                                          "facts": {"owner": [s["person"]], "supplier": [s["company"]]}}

    def quality(k, r, s):
        m, d = r.randint(1, 12), r.randint(1, 28); n = r.choice([6, 9, 12, 18]); p1 = r.choice([3, 4, 5]); p2 = 1
        lines = [("A", f"Topic {k} is a quality problem. Last month we had {n} customer complaints about the {s['product']}, mostly {s['defect']}."),
                 ("B", f"The line added one more inspection station, and the defect rate went from {p1} percent down to {p2} percent."),
                 ("C", f"{s['person']} will bring an improvement report by {date_text(m, d)}.")]
        facts = {"complaints": num_aliases(n, "customer complaints"), "old_rate": pct_aliases(p1), "new_rate": pct_aliases(p2),
                 "report": date_aliases(m, d), "owner": [s["person"]], "defect": [s["defect"]]}
        return "quality", lines, facts, {"decision": "the line adds one more inspection station", "todo": f"{s['person']} brings an improvement report by {date_text(m, d)}",
                                         "facts": {"owner": [s["person"]], "report": facts["report"]}}

    def expo(k, r, s):
        m, d = r.randint(1, 12), r.randint(1, 28); money = r.choice([15, 25, 30, 45]); n = r.choice([4, 6, 8]); hc = r.choice([3, 5, 6]); wd = r.choice(POOL["weekday"])
        lines = [("C", f"Topic {k} is marketing. There is a trade show in {s['city']} on {date_text(m, d)}, and the booth costs {money_text(money)}."),
                 ("A", f"We plan to show {n} products and need {hc} people to help."),
                 ("B", f"{s['person']} owns the brochure and will deliver the first draft by {wd}.")]
        facts = {"show_date": date_aliases(m, d), "booth": money_aliases(money), "products": num_aliases(n, "products"),
                 "staff": num_aliases(hc, "people"), "owner": [s["person"]], "city": [s["city"]]}
        return "trade show", lines, facts, {"decision": f"we join the {s['city']} trade show", "todo": f"{s['person']} delivers the brochure draft by {wd}",
                                            "facts": {"owner": [s["person"]], "city": [s["city"]]}}

    def travel(k, r, s):
        m, d = r.randint(1, 12), r.randint(1, 28); days = r.choice([3, 4, 5]); money = r.choice([8, 12, 15])
        city2 = r.choice(["Tokyo", "Singapore", "Shanghai", "Seoul", "Bangkok"])
        lines = [("A", f"Topic {k} is travel. Next month {s['person']} will visit {s['company']} in {city2} for {days} days."),
                 ("B", f"The budget is {money_text(money)}, and the flights are already booked."),
                 ("C", f"After the trip, please report at the weekly meeting on {date_text(m, d)}.")]
        facts = {"days": num_aliases(days, "days"), "trip_budget": money_aliases(money), "report": date_aliases(m, d),
                 "traveler": [s["person"]], "destination": [city2]}
        return "travel", lines, facts, {"decision": f"{s['person']} travels to {city2}", "todo": f"{s['person']} reports at the weekly meeting",
                                        "facts": {"traveler": [s["person"]], "destination": [city2]}}

    def training(k, r, s):
        m, d = r.randint(1, 12), r.randint(1, 28); n = r.choice([20, 30, 40]); n2 = n - r.choice([5, 8, 12]); wd = r.choice(POOL["weekday"])
        lines = [("B", f"Topic {k} is training. There is a {s['course']} course on {date_text(m, d)} with {n} seats."),
                 ("C", f"{n2} people have signed up so far, so {n - n2} seats are left."),
                 ("A", f"Every department, please send your names to {s['person']} by {wd}.")]
        facts = {"course_date": date_aliases(m, d), "seats": num_aliases(n, "seats"), "signed": num_aliases(n2),
                 "left": num_aliases(n - n2, "seats"), "owner": [s["person"]], "course": [s["course"]]}
        return "training", lines, facts, {"decision": f"the {s['course']} course runs on {date_text(m, d)}", "todo": f"every department sends names to {s['person']} by {wd}",
                                          "facts": {"course": [s["course"]], "owner": [s["person"]]}}

    def golive(k, r, s):
        m, d = r.randint(1, 12), r.randint(1, 28); pct = r.choice([80, 85, 90, 95]); hours = r.choice([2, 3, 4, 6])
        lines = [("C", f"Topic {k} is the {s['system']} system go-live. Data migration is {pct} percent done."),
                 ("A", f"The cutover is set for the night of {date_text(m, d)}, with about {hours} hours of downtime."),
                 ("B", f"{s['person']} will notify all users.")]
        facts = {"migration": pct_aliases(pct), "cutover": date_aliases(m, d), "downtime": num_aliases(hours, "hours"),
                 "owner": [s["person"]]}
        return "go-live", lines, facts, {"decision": f"the system cutover is on {date_text(m, d)}", "todo": f"{s['person']} notifies the users",
                                         "facts": {"cutover": facts["cutover"], "owner": [s["person"]]}}

    def stock(k, r, s):
        m, d = r.randint(1, 12), r.randint(1, 28); qty = r.choice([800, 1200, 1500, 2000]); weeks = r.choice([3, 4, 6]); qty2 = r.choice([500, 1000, 3000])
        lines = [("A", f"Topic {k} is inventory. We have {qty:,} {s['product']} units in stock, enough for about {weeks} weeks."),
                 ("B", f"The next batch of {qty2:,} units should arrive on {date_text(m, d)}."),
                 ("C", f"If the {s['city']} order comes early, {s['person']} will move stock.")]
        facts = {"stock": num_aliases(qty), "weeks": num_aliases(weeks, "weeks"), "batch": num_aliases(qty2, "units"),
                 "arrival": date_aliases(m, d), "owner": [s["person"]]}
        return "inventory", lines, facts, {"decision": f"the next {qty2:,} units arrive on {date_text(m, d)}", "todo": f"{s['person']} moves stock if needed",
                                           "facts": {"batch": facts["batch"], "owner": [s["person"]]}}

    def safety(k, r, s):
        m, d = r.randint(1, 12), r.randint(1, 28); n = r.choice([4, 6, 8, 10])
        lines = [("B", f"Topic {k} is safety. Last week there was a small accident at {s['location']}. Nobody was hurt."),
                 ("A", f"We installed {n} warning lights, and everyone must finish safety retraining by {date_text(m, d)}."),
                 ("C", f"{s['person']} is responsible.")]
        facts = {"lights": num_aliases(n, "warning lights"), "retraining": date_aliases(m, d), "location": [s["location"]], "owner": [s["person"]]}
        return "safety", lines, facts, {"decision": f"everyone finishes safety retraining by {date_text(m, d)}", "todo": f"{s['person']} runs the safety retraining",
                                        "facts": {"retraining": facts["retraining"], "owner": [s["person"]]}}

    return [order, firmware, budget, hiring, supplier, quality, expo, travel, training, golive, stock, safety]


def est_seconds(lines) -> float:
    words = sum(len(t.split()) for _, t in lines)
    return words / WORDS_PER_SEC + LINE_GAP_S * len(lines)


def build_meeting(minutes: float, seed: int = None, target_s: float = None) -> dict:
    """target_s：覆寫目標秒數 (gen_test_audio.py 依實際合成長度校正時使用)。"""
    target = min(target_s if target_s else minutes * 60.0, MAX_AUDIO_S)
    if seed is None:
        seed = LONG_SERIES_SEED if minutes >= min(LONG_MINUTES) else int(minutes * 1000) + 11
    r = random.Random(seed)
    lib = topic_library()
    order = list(range(len(lib)))
    r.shuffle(order)
    opening = [("A", "Okay, let's start today's weekly meeting. We have several topics to cover.")]
    topics, budget_s = [], target - LEAD_S - TAIL_S - est_seconds(opening)
    k = 0
    while True:
        k += 1
        fn = lib[order[(k - 1) % len(lib)]]
        slots = {key: r.choice(vals) for key, vals in POOL.items()}
        kw, lines, facts, recap = fn(k, r, slots)
        n_recap = min(3, k)
        recap_est = est_seconds([("A", "Okay, to wrap up.")] + [("A", f"{t['recap']['decision']}, and {t['recap']['todo']}.")
                                                               for t in (topics + [{"recap": recap}])[:n_recap]] + [("A", "That's all for today, thank you everyone.")])
        used = sum(t["est_s"] for t in topics) + TOPIC_GAP_S * len(topics)
        if topics and used + est_seconds(lines) + TOPIC_GAP_S + recap_est > budget_s + 0.5 * est_seconds(lines):
            break
        topics.append({"index": k, "keyword": kw, "lines": [{"spk": a, "text": b} for a, b in lines],
                       "facts": {f"T{k}{kw}-{lab}": al for lab, al in facts.items()}, "recap": recap, "est_s": round(est_seconds(lines), 1)})
        if len(topics) >= MAX_TOPICS:
            break
    recap_topics = topics[:3] if len(topics) <= 3 else [topics[0], topics[len(topics) // 2], topics[-1]]
    closing = [{"spk": "A", "text": "Okay, to wrap up."}]
    recap_facts = {}
    for i, t in enumerate(recap_topics):
        rc = t["recap"]
        closing.append({"spk": "BC"[i % 2], "text": f"On {t['keyword']}, we decided that {rc['decision']}, and the action item is that {rc['todo']}."})
        for lab, al in rc["facts"].items():
            recap_facts[f"T{t['index']}{t['keyword']}-{lab}"] = al
    closing.append({"spk": "A", "text": "That's all for today, thank you everyone."})
    segments = [{"name": "opening", "lines": [{"spk": a, "text": b} for a, b in opening]}] + \
               [{"name": f"T{t['index']}{t['keyword']}", "lines": t["lines"]} for t in topics] + [{"name": "closing", "lines": closing}]
    facts = {}
    for t in topics:
        facts.update(t["facts"])
    est = LEAD_S + TAIL_S + sum(est_seconds([(l["spk"], l["text"]) for l in s["lines"]]) for s in segments) + TOPIC_GAP_S * (len(segments) - 1)
    return {"schema": 1, "title": f"English test meeting {minutes:g} min (en_{minutes:g}min)", "minutes": minutes, "lang": "en",
            "target_s": round(target, 1), "est_s": round(est, 1),
            "speakers": SPEAKERS, "gaps": {"lead_s": LEAD_S, "tail_s": TAIL_S, "line_s": LINE_GAP_S, "segment_s": TOPIC_GAP_S},
            "segments": segments, "facts": facts, "recap_facts": recap_facts,
            "topic_keywords": sorted({t["keyword"] for t in topics}), "n_topics": len(topics),
            "lines": [[l["spk"], l["text"]] for s in segments for l in s["lines"]]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", nargs="+", type=float, default=list(SHORT_MINUTES))
    ap.add_argument("--out", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures"))
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    for m in a.minutes:
        mt = build_meeting(m)
        p = os.path.join(a.out, f"meeting_en_{m:g}min.json")
        with open(p, "w", encoding="utf-8") as f:
            json.dump(mt, f, ensure_ascii=False, indent=1)
        print(f"{p}: topics={mt['n_topics']:2d} lines={len(mt['lines']):3d} facts={len(mt['facts']):3d} "
              f"recap_facts={len(mt['recap_facts'])} est={mt['est_s']:.0f}s target={mt['target_s']:.0f}s")


if __name__ == "__main__":
    main()
