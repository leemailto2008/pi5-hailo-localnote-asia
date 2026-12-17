"""P203：tools/e2e/repeat_audit.py (片內重複片語稽核)。只用 tmp_path 的假資料和 repo fixtures；不連網、不載模型、不呼叫 git。"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
E2E = HERE.parent / "tools" / "e2e"
sys.path.insert(0, str(E2E))
import repeat_audit as ra                                             # noqa: E402

JA = "この動画は私のチャンネルである人にとって私の動画を見ることができるように私の動画を見"
EN = "thank you for watching thank you for watching"
ZH = "我們下週再討論這個問題，我們下週再討論這個問題。"
ZH_OK = "好，我們開始今天的週會，今天有幾個議題要討論，首先請業務部報告上個月的營收狀況。"
EN_OK = "Okay, let's start today's weekly meeting. We have several topics to cover before lunch."
OPTS = dict(ra.DEFAULTS)


@pytest.fixture(autouse=True)
def _clear_pi5(monkeypatch):
    for k in [k for k in os.environ if k.startswith("PI5_")]:
        monkeypatch.delenv(k)


def wj(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False), encoding="utf-8")


def fx(folder, name, lines, lang=None):
    d = {"schema": 1, "lines": [["A", t] for t in lines]}
    if lang:
        d["lang"] = lang
    wj(folder / name, d)


def run_cli(*args):
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    return subprocess.run([sys.executable, str(E2E / "repeat_audit.py"), *map(str, args)], capture_output=True,
                          encoding="utf-8", env=env, timeout=120)


# ---- 偵測 ----

def test_ja_video_hallucination():
    r = ra.detect(JA, "ja", OPTS)
    assert r["text_phrase"] == "私の動画を見" and r["count"] == 2 and r["gap"] == 10 and r["unit"] == "char"


def test_en_thank_you():
    r = ra.detect(EN, "en", OPTS)
    assert r["text_phrase"] == "thank you for watching" and r["count"] == 2 and r["gap"] == 0 and r["unit"] == "word"


def test_en_case_and_punct_ignored():
    r = ra.detect("Thank you for watching! Thank you, for watching.", "en", OPTS)
    assert r["text_phrase"] == "thank you for watching"


def test_zh_sentence_repeat():
    r = ra.detect(ZH, "zh", OPTS)
    assert r["text_phrase"] == "我們下週再討論這個問題" and r["count"] == 2


@pytest.mark.parametrize("text,lang", [(ZH_OK, "zh"), (EN_OK, "en"), ("それでは、今日の週次ミーティングを始めます。", "ja")], ids=["zh", "en", "ja"])
def test_normal_long_sentence_none(text, lang):
    assert ra.detect(text, lang, OPTS) is None


def test_cjk_counted_by_char_not_word():
    # 日文沒有空白：以詞算會變成一個詞，抓不到
    assert ra.unit_of("ja") == "char" and ra.unit_of("ko") == "char" and ra.unit_of("yue") == "char"
    assert ra.tokens("私の 動画、", "char") == ["私", "の", "動", "画"]
    assert ra.detect(JA, "ja", OPTS) is not None


def test_cjk_punct_space_not_counted():
    r = ra.detect("今天要說明，預算的部分 今天要說明預算", "zh", OPTS)
    # 標點、空白不算：「今天要說明，預算」接成「今天要說明預算」，中間「的部分」3 字
    assert r["text_phrase"] == "今天要說明預算" and r["gap"] == 3


def test_unknown_lang_by_content():
    assert ra.unit_of("unknown", JA) == "char"
    assert ra.unit_of("unknown", EN) == "word"
    assert ra.detect(JA, "unknown", OPTS)["text_phrase"] == "私の動画を見"


def test_min_len_boundary():
    four = "五十萬元的預算和五十萬元"        # 4 字重複 → 預設 L=5 不算
    assert ra.detect(four, "zh", OPTS) is None
    assert ra.detect(four, "zh", dict(OPTS, min_len_char=4))["text_phrase"] == "五十萬元"
    assert ra.detect("one two one two", "en", OPTS) is None
    assert ra.detect("one two three one two three", "en", OPTS)["count"] == 2


def test_min_len_larger_misses():
    assert ra.detect(JA, "ja", dict(OPTS, min_len_char=7)) is None


def test_gap_condition():
    far = "私の動画を見" + "あいうえおかきくけこさしすせそ" + "私の動画を見"     # 隔 15 字
    assert ra.detect(far, "ja", OPTS) is None
    assert ra.detect(far, "ja", dict(OPTS, max_gap_char=15))["gap"] == 15
    en_far = "thank you for watching " + "one two three four five six seven eight nine" + " thank you for watching"
    assert ra.detect(en_far, "en", OPTS) is None
    assert ra.detect(en_far, "en", dict(OPTS, max_gap_word=9)) is not None


def test_only_longest():
    # 先出現 5 字的重複 (起點差 5)，後面才有 8 字的重複 (起點差 11)；要報 8 字那組
    t = "一二三四五一二三四五" + "天地玄黃宇宙洪荒" + "甲乙丙" + "天地玄黃宇宙洪荒"
    r = ra.detect(t, "zh", OPTS)
    assert r["text_phrase"] == "天地玄黃宇宙洪荒" and r["len"] == 8 and r["gap"] == 3


def test_count_non_overlapping():
    r = ra.detect("私の動画を見" * 4, "ja", OPTS)
    assert r["count"] == 4 and r["gap"] == 0
    r = ra.detect(" ".join(["thank you for watching"] * 3), "en", OPTS)
    assert r["count"] == 3 and r["text_phrase"] == "thank you for watching"
    r = ra.detect("私の動画を見" * 4, "ja", OPTS)
    assert r["text_phrase"] == "私の動画を見"


def test_max_span():
    t = "私の動画を見" + "あいうえおかきくけこ" + "私の動画を見"
    assert ra.detect(t, "ja", dict(OPTS, max_span=10)) is None
    assert ra.detect(t, "ja", OPTS) is not None


# ---- 讀檔、參考稿、輸出 ----

def make_tree(tmp_path, ref_lines_zh=None):
    root = tmp_path / "out"
    wj(root / "run_ja" / "e2e_ja.json", {"metrics": {"asr_language": "ja"},
                                         "slices": [{"wraw": "それでは始めます"}, {"wraw": JA, "raw": JA}]})
    wj(root / "en" / "e2e_en.json", {"metrics": {"asr_language": "en"}, "raws": [EN_OK, EN]})
    wj(root / "zh" / "e2e_zh.json", {"fixture": "meeting_10min", "raw": ZH, "slices": [{"text": ZH_OK}]})
    wj(root / "bad.json", "{not json")
    fxd = tmp_path / "fx"
    fx(fxd, "meeting_zh_short.json", ref_lines_zh or [ZH_OK, "謝謝大家。"], "zh")
    fx(fxd, "meeting_en_short.json", [EN_OK], "en")
    return root, fxd


def test_audit_tree(tmp_path):
    root, fxd = make_tree(tmp_path)
    res = ra.audit([str(root)], str(fxd), OPTS)
    assert res["files"] == 4 and res["skipped"] == 1
    hits = {h["lang"]: h for h in res["hits"]}
    assert set(hits) == {"ja", "en", "zh"}
    assert hits["ja"]["phrase"] == "私の動画を見" and hits["ja"]["piece"] == 2 and hits["ja"]["slice"] == 1
    assert hits["en"]["piece"] == 2 and hits["en"]["slice"] is None
    assert hits["zh"]["phrase"] == "我們下週再討論這個問題"
    assert res["langs"]["ja"]["texts"] == 2 and res["langs"]["ja"]["hit_texts"] == 1
    assert res["langs"]["en"]["texts"] == 2 and res["langs"]["zh"]["texts"] == 2
    assert res["ref_hits"] == [] and not any(h["in_ref"] for h in res["hits"])


def test_same_text_once_per_file(tmp_path):
    root = tmp_path / "out"
    wj(root / "a_ja.json", {"metrics": {"asr_language": "ja"}, "raws": [JA], "slices": [{"wraw": JA, "raw": JA, "text": JA}]})
    res = ra.audit([str(root)], None, OPTS)
    assert res["texts"] == 1 and len(res["hits"]) == 1


def test_ref_also_has_column_and_strict(tmp_path):
    root, fxd = make_tree(tmp_path, ref_lines_zh=[ZH, ZH_OK])
    res = ra.audit([str(root)], str(fxd), OPTS)
    assert len(res["ref_hits"]) == 1
    rh = res["ref_hits"][0]
    assert rh["file"] == "meeting_zh_short.json" and rh["line"] == 1 and rh["lang"] == "zh"
    zh = [h for h in res["hits"] if h["lang"] == "zh"][0]
    assert zh["in_ref"] is True
    assert res["langs"]["zh"]["ref_hits"] == 1 and res["langs"]["zh"]["refs"] == 2
    assert "| 是 |" in ra.render(res) and "誤判風險" in ra.render(res)
    assert ra.main([str(root), "--fixtures", str(fxd), "--strict"]) == 1
    assert ra.main([str(root), "--fixtures", str(fxd)]) == 0


def test_strict_zero_when_clean(tmp_path, capsys):
    root, fxd = make_tree(tmp_path)
    out = tmp_path / "o.json"
    assert ra.main([str(root), "--fixtures", str(fxd), "--strict", "--json", str(out)]) == 0
    txt = capsys.readouterr().out
    assert "| 語系 | 片數 | 有重複的片數 | 參考稿句數 | 參考稿有重複的句數 | 例子 |" in txt
    assert "| ja | 2 | 1 | 0 | 0 | 私の動画を見 |" in txt
    assert "參考稿被判成重複：0 段。" in txt
    d = json.loads(out.read_text(encoding="utf-8"))
    assert len(d["hits"]) == 3 and d["ref_hits"] == []


def test_ref_window_joins_lines(tmp_path):
    fxd = tmp_path / "fx"
    fx(fxd, "meeting_zh_short.json", ["我們下週再討論", "好。", "我們下週再討論"], "zh")
    root = tmp_path / "out"
    root.mkdir()
    assert ra.audit([str(root)], str(fxd), OPTS)["ref_hits"] == []
    res = ra.audit([str(root)], str(fxd), OPTS, ref_window=3)
    assert len(res["ref_hits"]) == 1 and res["ref_hits"][0]["line_end"] == 3


def test_fixture_lang_without_field(tmp_path):
    fxd = tmp_path / "fx"
    fx(fxd, "meeting_10min.json", [ZH])            # 沒有 lang 欄、名稱沒語系碼 → 中文 (以字算)
    fx(fxd, "meeting_en_short.json", [EN])         # 照名稱 → en
    root = tmp_path / "out"
    root.mkdir()
    res = ra.audit([str(root)], str(fxd), OPTS)
    assert sorted(h["lang"] for h in res["ref_hits"]) == ["en", "zh"]


def test_cli_subprocess_utf8(tmp_path):
    root, fxd = make_tree(tmp_path)
    p = run_cli(root, "--fixtures", fxd, "--strict")
    assert p.returncode == 0, p.stderr
    assert "私の動画を見" in p.stdout and "thank you for watching" in p.stdout
    p = run_cli(tmp_path / "nope", "--fixtures", fxd)
    assert p.returncode == 2 and "根目錄不存在" in p.stderr           # P210 第 2 項：根目錄不存在 → 結束碼 2 (原本 0)


def test_repo_fixtures_strict_zero(tmp_path):
    """repo 全部 fixtures 的參考稿：預設 L、D 下逐句、每 3 句一段都是 0 誤判。"""
    empty = tmp_path / "out"
    empty.mkdir()
    folder = str(E2E / "fixtures")
    for w in (1, 3):
        res = ra.audit([str(empty)], folder, OPTS, ref_window=w)
        assert res["refs"] > 0 and res["ref_hits"] == [], res["ref_hits"][:3]
    (empty / "e2e_x.json").write_text('{"raws": ["好"]}', encoding="utf-8")   # P210 第 2 項：0 個 JSON 回 2，放一個沒重複的檔
    assert ra.main([str(empty), "--fixtures", folder, "--strict"]) == 0


def test_overlap_not_counted():
    # 6 個相同字：5 字片語只能重疊出現 → 不算重複 (重疊算的話會報一個只出現 1 次的片語)
    assert ra.detect("ああああああ", "ja", OPTS) is None
    assert ra.detect("a a a a a", "en", OPTS) is None
    r = ra.detect("哈" * 10, "zh", OPTS)
    assert r["count"] == 2 and r["gap"] == 0
