"""P184：tools/e2e/punct_audit.py (逐字稿標點與空白寫法稽核)。全部用 tmp_path 的合成資料，未用真實資料驗證。"""
import json
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools", "e2e"))
import punct_audit as pa                                             # noqa: E402


@pytest.fixture(autouse=True)
def _clear_pi5(monkeypatch):
    for k in [k for k in os.environ if k.startswith("PI5_")]:
        monkeypatch.delenv(k)


def wj(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False), encoding="utf-8")


def one(tmp_path, text, lang="ja", **extra):
    """寫一份 e2e_x.json (metrics.asr_language=lang) 並稽核，回傳那一列。"""
    d = {"transcript": text, "metrics": {"asr_language": lang}}
    d.update(extra)
    wj(tmp_path / "e2e_x.json", d)
    r = pa.audit([str(tmp_path)])
    assert len(r["files"]) == 1, r
    return r["files"][0]


# ── a：非中文裡的「，」 ──
@pytest.mark.parametrize("lang,n", [("ja", 2), ("ko", 2), ("ar", 2), ("ms", 2), ("es", 2), ("fr", 2), ("en", 2),
                                    ("zh", 0), ("yue", 0), ("cmn", 0)])
def test_a_by_language(tmp_path, lang, n):
    assert one(tmp_path, "one，two，three", lang)["counts"]["a"] == n


def test_a_unknown_not_counted(tmp_path):
    wj(tmp_path / "e2e_x.json", {"transcript": "一，二，三"})
    r = pa.audit([str(tmp_path)])["files"][0]
    assert r["lang"] == "unknown" and r["lang_source"] == "none" and r["counts"]["a"] == 0


# ── b：日文字之間的空白 ──
def test_b_ja_spaces(tmp_path):
    c = one(tmp_path, "今日は いく つか 議題が あります。ABC def 12 34", "ja")["counts"]
    assert c["b"] == 4                      # は|いく、く|つか、か|議題、が|あります；ABC、數字旁不算


def test_b_only_ja_and_only_kana_kanji(tmp_path):
    assert one(tmp_path, "今日 は", "ja")["counts"]["b"] == 1
    assert one(tmp_path, "今日　は\t議題", "ja")["counts"]["b"] == 2          # 全形空白、tab
    assert one(tmp_path, "今日  は", "ja")["counts"]["b"] == 1                # 連續空白算 1
    assert one(tmp_path, "ABC def 12 34 今日。 次", "ja")["counts"]["b"] == 0   # 英數旁、標點旁不算
    assert one(tmp_path, "今日 は", "zh")["counts"]["b"] == 0                # 非日文不算
    assert one(tmp_path, "今日 は", "ko")["counts"]["b"] == 0


# ── c：韓文標點後缺空白 ──
def test_c_ko_missing_space(tmp_path):
    c = one(tmp_path, "시작하겠습니다.오늘은 네,그럼 정말?3개 좋아요!다음", "ko")["counts"]
    assert c["c"] == 4
    c = one(tmp_path, "네, 그럼. 오늘은 3.5 정도입니다. 끝", "ko")["counts"]
    assert c["c"] == 0                      # 有空白、數字中間的點都不算
    assert one(tmp_path, "네,그럼", "ja")["counts"]["c"] == 0


# ── d：阿拉伯文逗號 ──
def test_d_arabic_commas(tmp_path):
    c = one(tmp_path, "مرحبا، كيف حالك, جيد، شكرا,", "ar")["counts"]
    assert (c["d_latin"], c["d_arabic"]) == (2, 2)
    assert one(tmp_path, "a, b، c", "en")["counts"]["d_latin"] == 0         # 只看 ar


# ── e：連續標點 ──
@pytest.mark.parametrize("text,n", [("好，，的", 1), ("好。。的", 1), ("ok, , fine", 1), ("ok,, fine", 1), ("你好?! 嗯", 1),
                                    ("a,b. c", 0), ("3.5 and 1,000", 0), ("好，的。", 0),
                                    ("一，，二。。三", 2), ("a, , , b", 1)],
                         ids=lambda v: None)
def test_e_consecutive(tmp_path, text, n):
    assert one(tmp_path, text, "zh")["counts"]["e"] == n


def test_e_any_language_and_ellipsis(tmp_path):
    for lang in ("ja", "ko", "ar", "ms", "es", "fr", "en", "zh", "yue"):
        assert one(tmp_path, "x,, y", lang)["counts"]["e"] == 1
    # 刪節號不算：... 、…… 、…
    assert one(tmp_path, "等一下... 好 wait.... ok…… 嗯…", "en")["counts"]["e"] == 0
    # 刪節號後面接逗號：逗號單獨一個，不算
    assert one(tmp_path, "well..., ok", "en")["counts"]["e"] == 0
    # 但真的重複還是算
    assert one(tmp_path, "well...,, ok", "en")["counts"]["e"] == 1


# ── 例子與前後 20 字 ──
def test_examples_context(tmp_path):
    pre, post = "0123456789" * 3, "abcdefghij" * 3
    ex = one(tmp_path, pre + "好，，" + post, "ja")["examples"]["e"]
    assert ex == [(pre + "好")[-20:] + "，，" + post[:20]]
    short = one(tmp_path, "前，後", "ko")["examples"]["a"]
    assert short == ["前，後"]


def test_examples_limit_three_and_newline(tmp_path):
    t = "".join(f"字{i}\n，，" for i in range(5))
    r = one(tmp_path, t, "en")
    assert r["counts"]["e"] == 5 and len(r["examples"]["e"]) == 3
    assert all("\n" not in x for x in r["examples"]["e"])
    assert len(pa.audit([str(tmp_path)])["examples"]["e"]) == 3          # 合計的例子也是 3 個


# ── 文字欄 ──
def test_transcript_live_preferred(tmp_path):
    r = one(tmp_path, "a，b", "en", transcript_live="x，，y，z")
    assert r["text_field"] == "transcript_live" and r["counts"]["a"] == 3


def test_transcript_fallback_and_null_live(tmp_path):
    assert one(tmp_path, "a，b", "en")["text_field"] == "transcript"
    assert one(tmp_path, "a，b", "en", transcript_live=None)["text_field"] == "transcript"


def test_empty_string_text_is_valid(tmp_path):
    r = one(tmp_path, "", "ja")
    assert r["chars"] == 0 and sum(r["counts"].values()) == 0


# ── 語系判斷 ──
def test_lang_order_and_sources(tmp_path):
    def rows(spec):
        for i, (rel, d) in enumerate(spec.items()):
            wj(tmp_path / rel, dict({"transcript": "x"}, **d))
        r = pa.audit([str(tmp_path)])
        return {f["file"].split("/", 1)[1]: (f["lang"], f["lang_source"]) for f in r["files"]}

    got = rows({
        "e2e_a.json": {"metrics": {"asr_language": "ko"}, "fixture": "meeting_ja_short"},     # metrics 先
        "e2e_b.json": {"metrics": {"asr_language": "auto"}, "fixture": "meeting_ja_short"},   # auto → 看 fixture
        "e2e_c.json": {"fixture": "meeting_ko_long"},
        "e2e_d.json": {"metrics": {}},                                                          # 沒有可用的 → 都猜不到
        "e2e_fr_run.json": {},                                                                  # 檔名
        "sub/ms_run/e2e_z.json": {},                                                            # 上層目錄
        "ar/deep/er/e2e_q.json": {},                                                            # 較遠的上層目錄
        "e2e_e.json": {"metrics": {"asr_language": "ja-JP"}},                                   # 帶地區
        "e2e_f.json": {"metrics": {"asr_language": "cmn"}},
        "e2e_g.json": {"fixture": "C:\\fx\\meeting_es_short.json"},                             # Windows 路徑
        "e2e_h.json": {"metrics": "bad", "fixture": 5},                                         # 型別不對 → 猜不到
    })
    assert got["e2e_a.json"] == ("ko", "metrics")
    assert got["e2e_b.json"] == ("ja", "fixture")
    assert got["e2e_c.json"] == ("ko", "fixture")
    assert got["e2e_fr_run.json"] == ("fr", "filename")
    assert got["sub/ms_run/e2e_z.json"] == ("unknown", "none")     # P211 第 7 項：ms_run 不是已知樣式 (原本 ("ms", "dir"))
    assert got["ar/deep/er/e2e_q.json"] == ("ar", "dir")
    assert got["e2e_e.json"] == ("ja", "metrics")
    assert got["e2e_f.json"] == ("zh", "metrics")
    assert got["e2e_g.json"] == ("es", "fixture")
    assert got["e2e_h.json"] == ("unknown", "none")
    assert got["e2e_d.json"] == ("unknown", "none")


def test_root_dir_name_used_but_not_its_parents(tmp_path):
    root = tmp_path / "ko" / "run1"
    wj(root / "e2e_x.json", {"transcript": "x"})
    assert pa.audit([str(root)])["files"][0]["lang"] == "unknown"            # 根目錄的上層不看
    root2 = tmp_path / "ko"
    assert pa.audit([str(root2)])["files"][0]["lang"] == "ko"                # 但根目錄名本身看


def test_lang_from_name_tokens():
    assert pa.lang_from_name("meeting_ja_short") == "ja"
    assert pa.lang_from_name("e2e_ten_run") is None                          # ten 不是 en
    assert pa.lang_from_name("yue-long") == "yue"
    assert pa.lang_from_name("") is None


# ── 壞格式與跳過 ──
def test_bad_formats_skipped_not_crash(tmp_path):
    wj(tmp_path / "e2e_ok.json", {"transcript": "a，b", "metrics": {"asr_language": "en"}})
    wj(tmp_path / "e2e_badjson.json", "{not json")
    wj(tmp_path / "e2e_empty.json", "")
    wj(tmp_path / "e2e_list.json", "[1,2]")
    wj(tmp_path / "e2e_num.json", "3")
    wj(tmp_path / "e2e_notext.json", {"metrics": {}})
    wj(tmp_path / "e2e_intext.json", {"transcript": 5})
    wj(tmp_path / "e2e_livebad.json", {"transcript_live": ["x"], "transcript": "fine"})
    (tmp_path / "e2e_bin.json").write_bytes(b"\xff\xfe\x00\x80")
    wj(tmp_path / "other.json", {"transcript": "，，"})                       # 名稱不是 e2e_*.json：不看
    wj(tmp_path / "e2e_x.txt", "，，")
    r = pa.audit([str(tmp_path)])
    assert [f["file"].split("/")[-1] for f in r["files"]] == ["e2e_ok.json"]
    assert r["skipped"] == {"bad_json": 3, "not_object": 2, "no_text": 1, "bad_text": 2}
    assert r["skipped_total"] == 8


def test_bom_json_ok(tmp_path):
    (tmp_path / "e2e_bom.json").write_bytes("\ufeff".encode("utf-8") + json.dumps({"transcript": "a，b", "fixture": "m_en"}).encode())
    assert pa.audit([str(tmp_path)])["files"][0]["counts"]["a"] == 1


# ── 合計、多根目錄、路徑 ──
def test_total_multiple_roots_and_path_slash(tmp_path):
    r1, r2 = tmp_path / "r1", tmp_path / "r2"
    wj(r1 / "sub" / "e2e_a.json", {"transcript": "今日 は，，", "metrics": {"asr_language": "ja"}})
    wj(r2 / "e2e_b.json", {"transcript": "네,그럼，", "metrics": {"asr_language": "ko"}})
    wj(r2 / "e2e_c.json", {"transcript": "مرحبا، a, b", "metrics": {"asr_language": "ar"}})
    r = pa.audit([str(r1), str(r2)])
    assert [f["file"] for f in r["files"]] == ["r1/sub/e2e_a.json", "r2/e2e_b.json", "r2/e2e_c.json"]
    assert "\\" not in "".join(f["file"] for f in r["files"])
    assert r["total"] == {"a": 3, "b": 1, "c": 1, "d_latin": 1, "d_arabic": 1, "e": 0 + 1}   # a.json 的「，，」e=1
    assert r["total"]["a"] == 3                                                               # ja 2 + ko 1


def test_no_files(tmp_path):
    r = pa.audit([str(tmp_path)])
    assert r["files"] == [] and r["skipped_total"] == 0 and sum(r["total"].values()) == 0
    assert pa.main([str(tmp_path)]) == 0


# ── 表與 --json ──
def test_render_table(tmp_path):
    one(tmp_path, "今日 は，", "ja")
    out = pa.render(pa.audit([str(tmp_path)]))
    assert "語系來源" in out and "| ja | metrics | transcript |" in out and "**合計 (1 份)**" in out


def test_json_output(tmp_path, capsys):
    one(tmp_path, "a，，b", "en")
    out = tmp_path / "o.json"
    assert pa.main([str(tmp_path), "--json", str(out)]) == 0
    d = json.loads(out.read_text(encoding="utf-8"))
    assert set(d) == {"files", "skipped", "skipped_total", "total", "examples"}
    assert d["files"][0]["lang_source"] == "metrics" and d["total"]["a"] == 2
    assert "合計" in capsys.readouterr().out


# ── --strict ──
@pytest.mark.parametrize("text,lang,rc", [("a，b", "en", 1), ("今日 は", "ja", 1), ("네,그럼", "ko", 1),
                                          ("مرحبا، a, b", "ar", 0), ("好，，的", "zh", 0), ("x,, y", "en", 0),
                                          ("clean text.", "en", 0)],
                         ids=["a", "b", "c", "d_only", "e_only", "e_en", "clean"])
def test_strict_exit_code(tmp_path, text, lang, rc):
    one(tmp_path, text, lang)
    assert pa.main([str(tmp_path), "--strict"]) == rc
    assert pa.main([str(tmp_path)]) == 0                                     # 沒加 --strict 一律 0


# ── 和產品修正對照 ──
JA_SAMPLES = ["今日はいく つか 議題が あります。最初 の 議題 は 研修 です", "始めます 今日は 天気が 良い です ね",
              "会議 を 始め ます 1 2 件 目 は 3 月", "ありがとう ございました お疲れ 様 でした", "ABC 会議 は 12 時 から です"]
KO_SAMPLES = ["시작하겠습니다.오늘은 안건이 있습니다", "네,그럼 시작하죠.첫번째는 3.5 퍼센트?네,맞아요!다음은 2개입니다", "좋아요.2번 안건"]


@pytest.mark.parametrize("s", JA_SAMPLES, ids=lambda s: str(JA_SAMPLES.index(s)))
def test_ja_despace_fixes_b(tmp_path, s):
    from ja_text import ja_despace
    assert one(tmp_path, s, "ja")["counts"]["b"] > 0 or " " not in s
    assert one(tmp_path, ja_despace(s), "ja")["counts"]["b"] == 0


@pytest.mark.parametrize("s", KO_SAMPLES, ids=lambda s: str(KO_SAMPLES.index(s)))
def test_ko_punct_space_fixes_c(tmp_path, s):
    from ko_text import ko_punct_space
    assert one(tmp_path, s, "ko")["counts"]["c"] > 0
    assert one(tmp_path, ko_punct_space(s), "ko")["counts"]["c"] == 0
