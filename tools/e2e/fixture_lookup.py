"""一份 e2e 報告是哪一份 fixture (哪一場會議)：translate_score.py、rescore_case.py 共用 (P166c)。

e2e_<label>.json 的 "fixture" 欄 (P166c 起，例：meeting_ja_short) 最準，先看它；舊報告沒有這欄，依序看：
  1. 同資料夾 suite.json (run_suite.py) 裡 job 相同的案例的 fixture；
  2. (wav=True) 檔案直送時 route.record 的 wav 檔名；
  3. label 就是 fixture 名稱 (run_suite 都是) 而且 minutes 和那份 fixture 相同 (手動跑的 label 是自己取的)。
"""
import json
import os
import re


def base_name(path):
    """路徑 (POSIX 或 Windows) → 檔名。"""
    return re.split(r"[/\\]", path)[-1]


def name_of(path):
    """fixture 的路徑 → 名稱 (檔名去掉 .json)。e2e.py 記這個，不記路徑：報告裡不放機器的目錄結構。"""
    name = base_name(path)
    return name[:-len(".json")] if name.endswith(".json") else name


def read_report(path):
    """報告 json；讀不了或不是物件當作沒有。"""
    try:
        with open(path, encoding="utf-8-sig") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def field(res):
    """e2e json 的 fixture 欄；沒有或格式不對回傳 None。"""
    v = res.get("fixture")
    return name_of(v.strip()) or None if isinstance(v, str) else None


def suite_names(folder, job):
    """suite.json 裡這個 job 的 fixture 名稱 (通常一個)。"""
    cases = read_report(os.path.join(folder, "suite.json")).get("cases")
    return [name_of(c["fixture"]) for c in (cases if isinstance(cases, list) else [])
            if job and isinstance(c, dict) and isinstance(c.get("result"), dict) and c["result"].get("job") == job
            and isinstance(c.get("fixture"), str) and c["fixture"].endswith(".json")]


def lookup(folder, job, reports, get, wav=False):
    """回傳 (fixture 名稱, 提示)；不知道是 (None, "")。
    reports：這個 job 的 e2e json (dict 的清單)；get(名稱) → fixture dict，不認得的回傳 None (fixture 欄不受這個限制)。"""
    suite = suite_names(folder, job)
    for res in reports:
        name = field(res)
        if name:
            other = [x for x in suite if x != name]
            return name, f"e2e json 記的 fixture 是 {name}，suite.json 記的是 {other[0]}：以 e2e json 為準" if other else ""
    for name in suite:
        if get(name) is not None:
            return name, ""
    for res in reports:
        record = res["route"].get("record") if isinstance(res.get("route"), dict) else None
        if wav and isinstance(record, str) and record.startswith("file:") and record.endswith(".wav"):
            name = base_name(record)[:-len(".wav")]
            if get(name) is not None:
                return name, ""
        name = f"meeting_{res.get('label')}"
        fx = get(name)
        if fx is not None and res.get("minutes") == fx.get("minutes"):
            return name, ""
    return None, ""
