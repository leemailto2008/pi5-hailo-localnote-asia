"""P148（2026-12-10 localnote@mac）：tools/p148_replay.py (給 PC 在 .228 比 engine.py 兩個以上版本的後處理) 本身能跑。
只用 tmp_path 的合成資料、目前工作目錄的 engine.py 和它改過一行的副本；不用 git、不讀 .228 的資料夾。"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "tools"))
import p148_replay as pr  # noqa: E402

ENGINE = os.path.join(ROOT, "hailo_whisper", "engine.py")


def _data(tmp_path):
    d = tmp_path / "data"
    (d / "hailo550" / "a").mkdir(parents=True)
    (d / "hailo550" / "a" / "x.live_whisper.json").write_text(
        json.dumps({"slices": [{"wraw": t} for t in pr.SELF_TEST_RAWS[:6]]}, ensure_ascii=False), encoding="utf-8")
    with open(d / "fleurs.jsonl", "w", encoding="utf-8") as f:
        for t in pr.SELF_TEST_RAWS[6:]:
            f.write(json.dumps({"raw": t}, ensure_ascii=False) + "\n")
        f.write(json.dumps({"raws": pr.SELF_TEST_RAWS[:2]}, ensure_ascii=False) + "\n")
        f.write("not json\n")
    return d


def test_collect_dedups_and_reads_json_and_jsonl(tmp_path):
    raws = pr.collect([str(_data(tmp_path))])
    assert sorted(t for _s, t in raws) == sorted(pr.SELF_TEST_RAWS)
    assert all("\\" not in s for s, _t in raws)


def test_same_engine_twice_changes_nothing(tmp_path):
    res = pr.run([("base", "file", ENGINE), ("same", "file", ENGINE)], [str(_data(tmp_path))], json_out=str(tmp_path / "o.json"))
    assert res["n_raws"] == len(pr.SELF_TEST_RAWS) and res["pairs"][0]["changed"] == 0
    assert json.loads((tmp_path / "o.json").read_text(encoding="utf-8"))["pairs"][0]["changed"] == 0


def test_modified_engine_differences_counted_and_categorised(tmp_path):
    src = open(ENGINE, encoding="utf-8").read()
    mod = src.replace('def strip_outro(text: str) -> str:\n', 'def strip_outro(text: str) -> str:\n    return text\n', 1)
    assert mod != src
    other = tmp_path / "engine_no_outro.py"
    other.write_text(mod, encoding="utf-8")
    res = pr.run([("base", "file", ENGINE), ("no_outro", "file", str(other)), ("same", "file", ENGINE)], [str(_data(tmp_path))])
    pairs = {(p["from"], p["to"]): p for p in res["pairs"]}
    assert set(pairs) == {("base", "no_outro"), ("base", "same"), ("no_outro", "same")}
    cats = pairs[("base", "no_outro")]["by_category"]
    assert pairs[("base", "no_outro")]["changed"] >= 3 and {"英文片尾字樣", "中文片尾字樣"} <= set(cats)
    assert pairs[("base", "same")]["changed"] == 0


def test_loaded_versions_do_not_replace_the_real_engine(tmp_path):
    from hailo_whisper import engine as real
    before = real.postprocess_transcript
    pr.load_engine("x", "file", ENGINE)
    assert real.postprocess_transcript is before


def test_category():
    assert pr.category("A. Thanks for watching!", "A.") == "英文片尾字樣"
    assert pr.category("我們負責，配音", "我們負責字幕製作，配音") == "中文片尾字樣"
    assert pr.category("Okay，let's", "Okay, let's") == "逗號"
    assert pr.category("a", "b") == "其他"
