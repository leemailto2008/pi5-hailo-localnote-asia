"""P179：translate_score 第 4 項「數字漏網」(numbers_ok(原文, 最後譯文)＝False 的段／有翻、沒 kept、非照抄的段)。合成 live_tr；PI5_* 清掉。"""
import json
import os
import sys
import types

import pytest

sys.modules.setdefault("config", types.SimpleNamespace(WHISPER_MODEL_SIZE="small", WHISPER_DEVICE="cpu", WHISPER_COMPUTE_TYPE="int8",
                                                       DEFAULT_TTS_VOICE="x", DATA_DIR=os.path.join(os.path.dirname(__file__), "_tmp_data")))

import translate_score as ts  # noqa: E402


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for k in list(os.environ):
        if k.startswith("PI5_"):
            monkeypatch.delenv(k)


def dump(segs, **extra):
    return {"mode": "x", "segments": segs, "live_tr_lat_p50": 1.0, "live_tr_lat_p90": 2.0, **extra}


def seg(src, out, target="en", **kw):
    return {"src": src, "out": out, "target": target, **kw}


def write(folder, d, name="job1.live_tr.json"):
    p = folder / name
    p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    return str(p)


def leak(segs, **extra):
    r = ts.score(dump(segs, **extra))
    return r["num_leak"], r["num_checked"], [x[0] for x in r["num_leak_list"]]


def test_consistent_numbers_not_counted():
    assert leak([seg("我們有 22 個人", "We have 22 people"), seg("明天開會", "Meeting tomorrow")]) == (0, 2, [])


def test_changed_number_counted():
    assert leak([seg("我們有 22 個人", "We have 23 people"), seg("共 5 個", "Five items")]) == (1, 2, [0])


def test_missing_source_number_counted():
    assert leak([seg("共 22 個", "There are many")]) == (1, 1, [0])


def test_en_compound_not_counted():
    assert leak([seg("22 人", "Twenty-two people"), seg("200 台", "two hundred units"), seg("一百五十個", "one hundred and fifty items")]) == (0, 3, [])
    assert leak([seg("22 人", "Twenty-three people")]) == (1, 1, [0])


def test_en_compound_big_numbers_printed_as_integers():
    assert ts._num_str(1e6) == "1000000" and ts._num_str(22.0) == "22" and ts._num_str(2.5) == "2.5"
    assert leak([seg("共 1000000 人", "one million people")])[0] == 0
    assert leak([seg("共 150000 人", "one hundred and fifty thousand people")])[0] == 0


def test_compound_only_for_english_target():
    assert leak([seg("22 人", "Twenty-two personas", target="es")])[0] == 1


def test_kept_segment_not_counted():
    assert leak([seg("共 22 個", "共 22 個", kept="numbers"), seg("共 22 個", "Many items", kept="residue")]) == (0, 0, [])


def test_copied_segment_not_counted():
    # 原文本來就是英文：產品照抄，不算 (也不算分母)
    r = ts.score(dump([seg("There are 22 people here today", "There are 22 people here today", kept=None), seg("共 5 個", "Five items")]))
    assert r["copied"] == 1 and (r["num_leak"], r["num_checked"]) == (0, 1)


def test_empty_out_not_counted_in_denominator():
    assert leak([seg("共 22 個", ""), seg("共 22 個", "22 items")]) == (0, 1, [])


def test_whisper_engine_target_is_en():
    # Whisper 引擎：沒翻成的段 target 記 zh，score() 已改成 en，所以英文數字詞也認
    assert leak([seg("22 人", "Twenty-two people", target="zh")], live_tr_engine="whisper") == (0, 1, [])


def test_ratio_and_json_fields(tmp_path, capsys):
    p = write(tmp_path, dump([seg("22 人", "23 people"), seg("22 人", "22 people"), seg("5 個", "9 items"), seg("1 個", "1 item")]))
    out_json = tmp_path / "o.json"
    assert ts.main([p, "--json", str(out_json)]) == 0
    table = capsys.readouterr().out
    last = [l for l in table.splitlines() if l.startswith("| job1")][0].split("|")[-2].strip()
    assert last == "50.0% (2/4)"
    assert table.splitlines()[0].rstrip().endswith("數字漏網 |")
    j = json.load(open(out_json, encoding="utf-8"))[0]
    assert j["num_leak"] == 2 and j["num_checked"] == 4 and j["num_leak_ratio"] == 0.5 and j["num_leak_list"] == [0, 2]
    raw = open(out_json, encoding="utf-8").read()
    for text in ("23 people", "22 人", "9 items"):
        assert text not in raw
    assert all(not isinstance(x, (list, dict)) for x in j["num_leak_list"])


def test_empty_file_row(tmp_path, capsys):
    p = write(tmp_path, dump([seg("x", ""), seg("y", "")]))
    assert ts.main([p]) == 0
    line = [l for l in capsys.readouterr().out.splitlines() if l.startswith("| job1")][0]
    cs = [c.strip() for c in line.split("|")[1:-1]]
    assert cs[1] == "空檔" and cs[-1] == "n/a" and len(cs) == 11


def test_all_kept_ratio_na(tmp_path, capsys):
    p = write(tmp_path, dump([seg("共 22 個", "共 22 個", kept="numbers")]))
    ts.main([p])
    line = [l for l in capsys.readouterr().out.splitlines() if l.startswith("| job1")][0]
    assert line.split("|")[-2].strip() == "n/a (0/0)"


def test_scan_num_ids_and_numbers_without_text(tmp_path, capsys):
    segs = [seg("機密甲乙共 22 個", "SECRETOUT about 23 people"), seg("OK 1 個", "1 item"), seg("共 7 個", "SECRETTWO seventeen")]
    p = write(tmp_path, dump(segs))
    assert ts.main([p, "--scan-num"]) == 0
    out = capsys.readouterr().out
    assert "數字漏網 2/3 段" in out and "段 0：原文數字 ['22']、譯文數字 ['23']" in out and "段 2：原文數字 ['7']、譯文數字 ['17']" in out
    assert "機密甲乙" not in out and "SECRETOUT" not in out and "SECRETTWO" not in out


def test_scan_num_show_text(tmp_path, capsys):
    p = write(tmp_path, dump([seg("機密甲乙共 22 個", "SECRETOUT about 23 people")]))
    ts.main([p, "--scan-num", "--show-text"])
    out = capsys.readouterr().out
    assert "機密甲乙共 22 個" in out and "SECRETOUT about 23 people" in out


def test_scan_num_english_translation_shows_compound(tmp_path, capsys):
    p = write(tmp_path, dump([seg("共 22 人，5 個", "Twenty-two people, 6 items")]))
    ts.main([p, "--scan-num"])
    out = capsys.readouterr().out
    assert "原文數字 ['22', '5']" in out and "'22'" in out and "'6'" in out


def test_scan_num_limit_and_other_count(tmp_path, capsys):
    p = write(tmp_path, dump([seg(f"共 {i + 10} 個", "none") for i in range(8)]))
    ts.main([p, "--scan-num"])
    out = capsys.readouterr().out
    assert out.count("  - 段 ") == ts.SCAN_SHOW and "另有 3 段" in out


def test_scan_num_nothing_to_list(tmp_path, capsys):
    p = write(tmp_path, dump([seg("共 22 個", "22 items")]))
    ts.main([p, "--scan-num"])
    out = capsys.readouterr().out
    assert "數字漏網 " not in out.split("\n", 2)[2] and "段 " not in out


def test_no_effect_on_existing_columns(tmp_path):
    r = ts.score(dump([seg("共 22 個", "共 22 個", kept="numbers"), seg("22 人", "Twenty-two people")]))
    assert r["kept"] == 1 and r["kept_v2"] == 1 and r["num_leak"] == 0


def test_known_limits_documented():
    # numbers_ok 是單向的：譯文純多一個數字、原文的數都在 → 不算 (產品另有 invented_in_translation，待決)
    assert leak([seg("共 22 人", "22 people and 5 others")])[0] == 0
    # 產品的 _numbers_ok_for 會先 prepare_source：「1億2千萬」→「120 million」產品放過，這裡照 PC 定義直接用 numbers_ok(原文) 會算漏網 (待決)
    assert leak([seg("1億2千萬", "120 million")])[0] == 1
