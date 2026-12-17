"""P201：tools/e2e/engine_matrix.py (語系 × 即時稿引擎 CER／WER 矩陣) 的測試。

資料全部是 tmp_path 裡用 fixtures 參考稿造的假 e2e json；不讀真的 e2e 結果、不呼叫 git、不連網路。
沒有 rapidfuzz 時 (Mac venv)：拉丁語系那幾條用本檔的假 Levenshtein (fake_rapidfuzz fixture，只放 distance、自己的 DP、
只在 import rapidfuzz 失敗時放、monkeypatch 結束就拿掉)；有 rapidfuzz (PC／.228) 照用真的。opencc 不假 (要的那條 importorskip)。
"""
import hashlib
import json
import os
import random
import subprocess
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools" / "e2e"))
import engine_matrix as em  # noqa: E402
import scoring  # noqa: E402

FIXDIR = ROOT / "tools" / "e2e" / "fixtures"
CJK = ("zh", "ja", "ko", "yue")
LATIN = ("en", "fr", "es", "ms", "ar")
NUMCH = set("零〇一二兩两三四五六七八九十百千萬万億亿廿卅點点分之第半元")
KO_NUM = set("일이삼사오육칠팔구십백천만억한두세네다섯여일곱덟아홉열스물서른마흔쉰예순번째")


@pytest.fixture(autouse=True)
def _no_pi5_env(monkeypatch):
    for k in list(os.environ):
        if k.startswith("PI5_"):
            monkeypatch.delenv(k, raising=False)


def _dp(a, b):
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i]
        for j, y in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (x != y)))
        prev = cur
    return prev[-1]


@pytest.fixture
def fake_rapidfuzz(monkeypatch):
    """沒有 rapidfuzz 才放假的 (只有 distance.Levenshtein.distance，自己的 DP，不呼叫 scoring.levenshtein)。回傳是否用假的。"""
    try:
        import rapidfuzz  # noqa: F401
        return False
    except ImportError:
        pass
    lev = types.SimpleNamespace(distance=lambda a, b: _dp(list(a), list(b)))
    dist = types.ModuleType("rapidfuzz.distance")
    dist.Levenshtein = lev
    rf = types.ModuleType("rapidfuzz")
    rf.distance = dist
    monkeypatch.setitem(sys.modules, "rapidfuzz", rf)
    monkeypatch.setitem(sys.modules, "rapidfuzz.distance", dist)
    return True


def fx_of(name):
    return json.loads((FIXDIR / f"{name}.json").read_text(encoding="utf-8"))


def short(lang):
    return "meeting_10min" if lang == "zh10" else f"meeting_{lang}_short"


def write_e2e(folder, fname, fixture=None, transcript="", engine="sensevoice", source=None, mtime=None, state="done",
              old=False, extra=None):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    d = {"state": state, "transcript": transcript, "metrics": {}}
    if fixture is not None:
        d["fixture"] = fixture
    if old:
        d.update({"stt_sv_chunks": 0, "stt_qwen_chunks": 0, "stt_npu_chunks": 0})
        if engine:
            d[{"sensevoice": "stt_sv_chunks", "qwen": "stt_qwen_chunks", "whisper": "stt_npu_chunks"}[engine]] = 5
    elif engine:
        d["metrics"]["live_asr"] = engine
    if source:
        d["metrics"]["record_source"] = source
    d.update(extra or {})
    p = folder / fname
    p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    if mtime is not None:
        os.utime(p, (mtime, mtime))
    return p


def ref_of(lang_name):
    fx = fx_of(lang_name)
    lang = em.fixture_lang(lang_name, fx)
    return em.reference(fx, lang), lang


def delete_han(ref, k, seed, lang="zh"):
    """刪 k 個前後都是非數字字的字 (漢字；韓文是諺文)，不會和數字寫法統一互相影響。回傳 (辨識稿, 刪的位置)。"""
    def letter(c):
        if lang == "ko":
            return "가" <= c <= "힣" and c not in KO_NUM
        return "一" <= c <= "鿿" and c not in NUMCH

    def ok(i):
        return all(letter(ref[j]) for j in (i - 1, i, i + 1))
    cand = [i for i in range(1, len(ref) - 1) if ok(i)]
    rnd = random.Random(seed)
    picks = []
    for i in rnd.sample(cand, len(cand)):
        if all(abs(i - j) > 2 for j in picks):
            picks.append(i)
        if len(picks) == k:
            break
    assert len(picks) == k
    return "".join(c for i, c in enumerate(ref) if i not in picks), picks


# ---------- 語系、參考稿、SenseVoice 清單 ----------

def test_sv_supported_matches_asr_language_module(monkeypatch):
    monkeypatch.setitem(sys.modules, "config", types.SimpleNamespace(DATA_DIR=str(ROOT / "tests" / "_tmp_data_p201_unused")))
    monkeypatch.delitem(sys.modules, "asr_language", raising=False)
    monkeypatch.syspath_prepend(str(ROOT / "code_dispatcher"))
    import asr_language
    assert em.sv_supported() == asr_language.SV_SUPPORTED
    assert {"fr", "es", "ms", "ar"}.isdisjoint(em.sv_supported())


def test_sv_supported_reads_literal_from_given_file(tmp_path):
    p = tmp_path / "asr_language.py"
    p.write_text('X = 1\nSV_SUPPORTED = frozenset({"zh", "xx"})\n', encoding="utf-8")
    assert em.sv_supported(p) == frozenset({"zh", "xx"})
    p.write_text("Y = 2\n", encoding="utf-8")
    with pytest.raises(ValueError):
        em.sv_supported(p)


@pytest.mark.parametrize("name,lang", [(n.stem, None) for n in sorted(FIXDIR.glob("*.json"))], ids=lambda x: x if isinstance(x, str) else "")
def test_fixture_lang_all_fixtures(name, lang):
    fx = fx_of(name)
    got = em.fixture_lang(name, fx)
    want = fx.get("lang") or "zh"           # 沒有 lang 欄的是中文會議 (meeting_<N>min)
    assert got == want


def test_fixture_lang_by_name_and_language_field():
    assert em.fixture_lang("meeting_ko_short", {}) == "ko"
    assert em.fixture_lang("meeting_yue_talk", {}) == "yue"
    assert em.fixture_lang("meeting_45min", {}) == "zh"
    assert em.fixture_lang("whatever", {"language": "FR "}) == "fr"
    assert em.fixture_lang("meeting_ko_short", {"lang": "ja"}) == "ja"


@pytest.mark.parametrize("lang", CJK + LATIN)
def test_reference_joins_like_transcript_checks(lang):
    fx = fx_of(short(lang))
    sep = "" if lang in CJK else " "
    assert em.reference(fx, lang) == sep.join(t for _, t in fx["lines"])


# ---------- 評分：已知編輯 → 已知分數 ----------

@pytest.mark.parametrize("lang", CJK)
def test_cjk_known_edits(tmp_path, lang):
    ref, _ = ref_of(short(lang))
    write_e2e(tmp_path, "e2e_same.json", short(lang), ref, engine="whisper")
    k = 3
    hyp, _ = delete_han(ref, k, seed=201, lang=lang)
    write_e2e(tmp_path, "e2e_del.json", short(lang), hyp, engine="qwen06")
    runs, skipped = em.collect([tmp_path], FIXDIR)
    by = {r["engine"]: r for r in runs}
    assert not any(skipped.values())
    assert by["whisper"]["score"] == 0.0 and by["whisper"]["metric"] == "CER"
    n = len(scoring.num_norm((scoring.lang_num_norm(lang) if lang in scoring.CER_NUM_LANGS else str)(
        scoring.strip_ref_paren_latin(ref, lang))))
    if lang == "ja" and scoring._CC is not None:
        # 有 OpenCC 時 scoring.to_tw 也會對日文做 s2twp (詞級轉換)：刪一個漢字可能改到旁邊字的轉法，多算 1–2 個錯
        # (12-17 .228：ja 刪 3 字 → 4 錯)。這裡只要求 ≥ k 個錯，且和 scoring.cer_num 一致。
        assert by["qwen06"]["score"] >= round(k / n, 4)
    else:
        assert by["qwen06"]["score"] == round(k / n, 4)
    assert by["qwen06"]["score"] == scoring.cer_num(ref, hyp, lang)


def test_cjk_uses_lang_number_norm(tmp_path):
    """cer_num 要帶 lang：韓文辨識稿把「30명」寫成「서른 명」不算錯 (不帶 lang 會算錯)。"""
    ref, lang = ref_of("meeting_ko_short")
    assert ref.count("30명") == 1
    hyp = ref.replace("30명", "서른 명")
    write_e2e(tmp_path, "e2e_ko.json", "meeting_ko_short", hyp, engine="sensevoice")
    (r,) = em.collect([tmp_path], FIXDIR)[0]
    assert r["score"] == 0.0 == scoring.cer_num(ref, hyp, lang)
    assert scoring.cer_num(ref, hyp) > 0


@pytest.mark.parametrize("lang", LATIN)
def test_latin_known_edits(tmp_path, lang, fake_rapidfuzz):
    from stage_cer import words, wer_num
    ref, _ = ref_of(short(lang))
    toks = ref.split(" ")
    rnd = random.Random(2010)
    # 刪 k 個純字母、不像數字的詞 (前後也是) → 詞數少 k
    cand = [i for i in range(1, len(toks) - 1)
            if all(toks[j].isalpha() and len(words(toks[j], True, True, lang)) == 1 for j in (i - 1, i, i + 1))]
    picks = []
    for i in rnd.sample(cand, len(cand)):
        if all(abs(i - j) > 2 for j in picks):
            picks.append(i)
        if len(picks) == 2:
            break
    hyp = " ".join(t for i, t in enumerate(toks) if i not in picks)
    write_e2e(tmp_path, "e2e_same.json", short(lang), ref, engine="whisper")
    write_e2e(tmp_path, "e2e_del.json", short(lang), hyp, engine="qwen17")
    runs, skipped = em.collect([tmp_path], FIXDIR)
    by = {r["engine"]: r for r in runs}
    assert not any(skipped.values()), skipped
    assert by["whisper"]["score"] == 0.0 and by["whisper"]["metric"] == "WER"
    nref = len(words(ref, True, True, lang))
    assert len(words(hyp, True, True, lang)) == nref - 2
    assert by["qwen17"]["score"] == round(2 / nref, 4) == wer_num(ref, hyp, spaced=True, lang=lang)


def test_score_function_is_injectable(tmp_path):
    write_e2e(tmp_path, "e2e_a.json", "meeting_fr_short", "bonjour", engine="whisper")
    seen = []

    def fake(ref, hyp, lang):
        seen.append((lang, hyp))
        return 0.25
    runs, _ = em.collect([tmp_path], FIXDIR, score=fake)
    assert seen == [("fr", "bonjour")] and runs[0]["score"] == 0.25 and runs[0]["metric"] == "WER"


def test_score_none_or_importerror_counted(tmp_path):
    write_e2e(tmp_path, "e2e_a.json", "meeting_zh_short", "x")
    write_e2e(tmp_path, "e2e_b.json", "meeting_en_short", "x")

    def sc(ref, hyp, lang):
        if lang == "en":
            raise ImportError("no rapidfuzz")
        return None
    runs, skipped = em.collect([tmp_path], FIXDIR, score=sc)
    assert runs == [] and len(skipped["no_score"]) == 2


# ---------- 找檔、最新一場、統計 ----------

def _zero(ref, hyp, lang):
    return float(hyp)


def test_find_reports_recursive_and_skips_cc_scratch(tmp_path):
    a = write_e2e(tmp_path / "x" / "y", "e2e_a.json", "meeting_zh_short", "0")
    write_e2e(tmp_path / ".cc_scratch", "e2e_hidden.json", "meeting_zh_short", "0")
    write_e2e(tmp_path / "x", "result.json", "meeting_zh_short", "0")         # 不是 e2e*.json
    (tmp_path / "x" / "e2e_notes.txt").write_text("x", encoding="utf-8")
    assert em.find_reports([tmp_path]) == [a]
    assert em.find_reports([a]) == [a]                                       # 直接給檔案也行


def test_latest_by_mtime_and_stats(tmp_path):
    base = 1_765_000_000
    write_e2e(tmp_path / "d1", "e2e_1.json", "meeting_ko_short", "0.30", engine="qwen06", mtime=base + 300)
    write_e2e(tmp_path / "d2", "e2e_2.json", "meeting_ko_short", "0.10", engine="qwen06", mtime=base + 100)
    last = write_e2e(tmp_path / "d3", "e2e_3.json", "meeting_ko_short", "0.20", engine="qwen06", mtime=base + 900)
    write_e2e(tmp_path / "d4", "e2e_4.json", "meeting_ko_short", "0.50", engine="qwen06", mtime=base + 200)
    runs, _ = em.collect([tmp_path], FIXDIR, score=_zero)
    (c,) = em.cells(runs)
    assert (c["latest"], c["n"], c["min"], c["max"], c["median"]) == (0.2, 4, 0.1, 0.5, 0.25)
    assert c["latest_path"] == last.as_posix()


def test_cells_split_by_source_engine_fixture(tmp_path):
    write_e2e(tmp_path, "e2e_a.json", "meeting_yue_short", "0.1", engine="sensevoice", source="other")
    write_e2e(tmp_path, "e2e_b.json", "meeting_yue_short", "0.2", engine="sensevoice", source="bluetooth")
    write_e2e(tmp_path, "e2e_c.json", "meeting_yue_talk", "0.3", engine="sensevoice", source="other")
    write_e2e(tmp_path, "e2e_d.json", "meeting_yue_talk", "0.4", engine="whisper", source="other")
    cl = em.cells(em.collect([tmp_path], FIXDIR, score=_zero)[0])
    assert {(c["source"], c["fixture"], c["engine"]) for c in cl} == {
        ("other", "meeting_yue_short", "sensevoice"), ("bluetooth", "meeting_yue_short", "sensevoice"),
        ("other", "meeting_yue_talk", "sensevoice"), ("other", "meeting_yue_talk", "whisper")}


def test_since_filters_by_mtime(tmp_path):
    import datetime
    old = datetime.datetime(2026, 12, 1, 12).timestamp()
    new = datetime.datetime(2026, 12, 16, 12).timestamp()
    write_e2e(tmp_path, "e2e_old.json", "meeting_ja_short", "0.5", mtime=old)
    write_e2e(tmp_path, "e2e_new.json", "meeting_ja_short", "0.1", mtime=new)
    runs, skipped = em.collect([tmp_path], FIXDIR, since=datetime.date(2026, 12, 10), score=_zero)
    assert [r["score"] for r in runs] == [0.1] and len(skipped["before_since"]) == 1


# ---------- 舊格式推引擎、收音、fixture ----------

@pytest.mark.parametrize("engine", ["sensevoice", "qwen", "whisper"])
def test_old_format_engine_inferred(tmp_path, engine):
    write_e2e(tmp_path, "e2e_a.json", "meeting_zh_short", "0", engine=engine, old=True)
    (r,) = em.collect([tmp_path], FIXDIR, score=_zero)[0]
    assert r["engine"] == engine


def test_engine_priority_and_live_asr_wins():
    assert em.infer_engine({"stt_sv_chunks": 3, "stt_npu_chunks": 9}) == "sensevoice"   # NPU 片可能是某片退回
    assert em.infer_engine({"stt_qwen_chunks": 2, "stt_sv_chunks": 3}) == "qwen"
    assert em.infer_engine({"metrics": {"live_asr": "qwen17"}, "stt_npu_chunks": 9}) == "qwen17"
    assert em.infer_engine({"stt_sv_chunks": True, "stt_npu_chunks": "3"}) is None       # 型別不對不算
    assert em.infer_engine({"metrics": None}) is None


def test_no_engine_counted(tmp_path):
    write_e2e(tmp_path, "e2e_a.json", "meeting_zh_short", "0", engine=None, old=True)
    runs, skipped = em.collect([tmp_path], FIXDIR, score=_zero)
    assert runs == [] and len(skipped["no_engine"]) == 1


@pytest.mark.parametrize("fname,source,want", [
    ("e2e_bt_zh10.json", None, "bluetooth"), ("e2e_usb_zh.json", None, "usb"), ("e2e_zh_USB2.json", None, "usb"),
    ("e2e_zh.json", None, "other"), ("e2e_bt_x.json", "other", "other"), ("e2e_x.json", "usb", "usb"),
    ("e2e_btx.json", None, "other")])
def test_source_from_metrics_then_filename(tmp_path, fname, source, want):
    write_e2e(tmp_path, fname, "meeting_zh_short", "0", source=source)
    (r,) = em.collect([tmp_path], FIXDIR, score=_zero)[0]
    assert r["source"] == want


def test_old_report_fixture_from_label_and_suite(tmp_path):
    fx = fx_of("meeting_ja_short")
    write_e2e(tmp_path / "a", "e2e_ja_short.json", None, "0", extra={"label": "ja_short", "minutes": fx.get("minutes")})
    write_e2e(tmp_path / "b", "e2e_run.json", None, "0", extra={"label": "run", "job": "J1"})
    (tmp_path / "b" / "suite.json").write_text(json.dumps({"cases": [{"fixture": "/x/y/meeting_ko_short.json", "result": {"job": "J1"}}]}),
                                               encoding="utf-8")
    write_e2e(tmp_path / "c", "e2e_mine.json", None, "0", extra={"label": "mine", "minutes": 1})
    runs, skipped = em.collect([tmp_path], FIXDIR, score=_zero)
    assert sorted(r["fixture"] for r in runs) == ["meeting_ja_short", "meeting_ko_short"]
    assert [Path(p).name for p in skipped["unknown_fixture"]] == ["e2e_mine.json"]


def test_skips_counted_not_fatal(tmp_path):
    (tmp_path / "e2e_broken.json").write_text("{not json", encoding="utf-8")
    (tmp_path / "e2e_list.json").write_text("[1, 2]", encoding="utf-8")
    (tmp_path / "e2e_bin.json").write_bytes(b"\xff\xfe\x00bad")
    write_e2e(tmp_path, "e2e_err.json", "meeting_zh_short", "0", state="error")
    write_e2e(tmp_path, "e2e_empty.json", "meeting_zh_short", "   ")
    write_e2e(tmp_path, "e2e_notext.json", "meeting_zh_short", "0", extra={"transcript": None})
    write_e2e(tmp_path, "e2e_unk.json", "meeting_xx_nope", "0")
    write_e2e(tmp_path, "e2e_path.json", "../../etc/passwd", "0")
    write_e2e(tmp_path, "e2e_ok.json", "meeting_zh_short", "0.1")
    runs, skipped = em.collect([tmp_path], FIXDIR, score=_zero)
    assert len(runs) == 1
    names = {k: sorted(Path(p).name for p in v) for k, v in skipped.items() if v}
    assert names == {"unreadable": ["e2e_bin.json", "e2e_broken.json", "e2e_list.json"], "not_done": ["e2e_err.json"],
                     "no_transcript": ["e2e_empty.json", "e2e_notext.json"], "unknown_fixture": ["e2e_path.json", "e2e_unk.json"]}
    md = em.render_md(em.cells(runs), skipped)
    assert "## 沒收進表的檔：8 份" in md and "- 讀不了：3 份" in md and "- fixture 不認得：2 份" in md
    assert (tmp_path / "e2e_broken.json").as_posix() in md


# ---------- --md 表格 ----------

def _md_rows(md, section):
    part = md.split(f"## 收音：{section}")[1].split("\n## ")[0]
    rows = [ln for ln in part.splitlines() if ln.startswith("|")]
    return [[c.strip() for c in ln.strip("|").split("|")] for ln in rows]


def test_md_table_columns_unsupported_dash_and_n(tmp_path):
    for i, v in enumerate(("0.10", "0.30", "0.20")):
        write_e2e(tmp_path, f"e2e_fr{i}.json", "meeting_fr_short", v, engine="whisper", mtime=1_765_000_000 + i)
    write_e2e(tmp_path, "e2e_zh.json", "meeting_zh_short", "0.05", engine="sensevoice")
    write_e2e(tmp_path, "e2e_bt_ko.json", "meeting_ko_short", "0.0123", engine="qwen06")
    runs, skipped = em.collect([tmp_path], FIXDIR, score=_zero)
    md = em.render_md(em.cells(runs), skipped)
    rows = _md_rows(md, em.SOURCE_LABELS["other"])
    assert rows[0] == ["語系 (fixture)", "指標", "SenseVoice", "Qwen3-ASR-0.6B", "Qwen3-ASR-1.7B", "Whisper-Medium"]
    body = {r[0]: r[1:] for r in rows[2:]}
    assert body["fr (meeting_fr_short)"] == ["WER", "不支援", "—", "—", "20.00% (n=3，中位 20.00%)"]
    assert body["zh (meeting_zh_short)"] == ["CER", "5.00%", "—", "—", "—"]
    bt = {r[0]: r[1:] for r in _md_rows(md, "藍牙")[2:]}
    assert bt == {"ko (meeting_ko_short)": ["CER", "—", "1.23%", "—", "—"]}
    assert "## 收音：USB" not in md
    assert "## 沒收進表的檔：0 份" in md


def test_md_n_marker_boundary_two_runs(tmp_path):
    """場數 2 就要標 (n=2，中位)；1 場不標 (P201 mac dr 突變：門檻 >1 改 >2 原本沒測到)。"""
    for i, v in enumerate(("0.10", "0.30")):
        write_e2e(tmp_path, f"e2e_es{i}.json", "meeting_es_short", v, engine="qwen06", mtime=1_765_000_000 + i)
    write_e2e(tmp_path, "e2e_ms.json", "meeting_ms_short", "0.05", engine="qwen06")
    runs, skipped = em.collect([tmp_path], FIXDIR, score=_zero)
    body = {r[0]: r[1:] for r in _md_rows(em.render_md(em.cells(runs), skipped), em.SOURCE_LABELS["other"])[2:]}
    assert body["es (meeting_es_short)"][2] == "30.00% (n=2，中位 20.00%)"
    assert body["ms (meeting_ms_short)"][2] == "5.00%"


@pytest.mark.parametrize("lang", ["fr", "es", "ms", "ar"])
def test_md_unsupported_follows_sv_list(tmp_path, lang):
    write_e2e(tmp_path, "e2e_a.json", short(lang), "0.1", engine="qwen06")
    cl = em.cells(em.collect([tmp_path], FIXDIR, score=_zero)[0])
    row = _md_rows(em.render_md(cl, {}), em.SOURCE_LABELS["other"])[2]
    assert row[2] == "不支援"
    # 清單換掉 (例：將來 SenseVoice 支援) 就不標
    row2 = _md_rows(em.render_md(cl, {}, sv=frozenset({lang})), em.SOURCE_LABELS["other"])[2]
    assert row2[2] == "—"


def test_md_extra_engine_column_and_empty(tmp_path):
    write_e2e(tmp_path, "e2e_a.json", "meeting_zh_short", "0.1", engine="qwen", old=True)
    cl = em.cells(em.collect([tmp_path], FIXDIR, score=_zero)[0])
    rows = _md_rows(em.render_md(cl, {}), em.SOURCE_LABELS["other"])
    assert rows[0][-1] == "Qwen3-ASR (型號不明)" and rows[2][-1] == "10.00%"
    assert "(沒有可以用的結果)" in em.render_md([], {})


# ---------- 沒有 OpenCC 的警告 (第 6 點) ----------

def test_opencc_missing_warning_for_zh_yue(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(scoring, "_CC", None)
    write_e2e(tmp_path / "in", "e2e_yue.json", "meeting_yue_short", "x", engine="sensevoice")
    out_md = tmp_path / "o.md"
    assert em.main([str(tmp_path / "in"), "--md", str(out_md)]) == 0
    err = capsys.readouterr().err
    assert em.OPENCC_WARNING in err
    md = out_md.read_text(encoding="utf-8")
    assert md.splitlines()[2] == em.OPENCC_WARNING          # 表頭 (標題下一行)


def test_no_opencc_warning_without_zh_yue(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(scoring, "_CC", None)
    write_e2e(tmp_path / "in", "e2e_ko.json", "meeting_ko_short", "x", engine="qwen06")
    write_e2e(tmp_path / "in", "e2e_ja.json", "meeting_ja_short", "x", engine="qwen06")
    out_md = tmp_path / "o.md"
    em.main([str(tmp_path / "in"), "--md", str(out_md)])
    assert em.OPENCC_WARNING not in capsys.readouterr().err
    assert em.OPENCC_WARNING not in out_md.read_text(encoding="utf-8")


def test_no_opencc_warning_when_opencc_present(tmp_path, monkeypatch, capsys):
    opencc = pytest.importorskip("opencc")                    # Mac 沒有：PC／.228 補驗
    monkeypatch.setattr(scoring, "_CC", opencc.OpenCC("s2twp"))
    write_e2e(tmp_path / "in", "e2e_zh.json", "meeting_zh_short", "x", engine="sensevoice")
    out_md = tmp_path / "o.md"
    em.main([str(tmp_path / "in"), "--md", str(out_md)])
    assert em.OPENCC_WARNING not in capsys.readouterr().err
    assert em.OPENCC_WARNING not in out_md.read_text(encoding="utf-8")


# ---------- CLI (子行程)：輸出檔、輸入目錄不變 ----------

def _tree_digest(folder):
    return {p.relative_to(folder).as_posix(): (hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime)
            for p in sorted(Path(folder).rglob("*")) if p.is_file()}


def test_cli_subprocess_writes_outputs_and_leaves_input(tmp_path):
    src = tmp_path / "in"
    ref, _ = ref_of("meeting_ko_short")
    write_e2e(src / "run1", "e2e_ko.json", "meeting_ko_short", ref, engine="qwen06")
    write_e2e(src / "run1", "e2e_bt_ja.json", "meeting_ja_short", ref_of("meeting_ja_short")[0], engine="sensevoice")
    (src / "run1" / "e2e_bad.json").write_text("{", encoding="utf-8")
    before = _tree_digest(src)
    out_md, out_json = tmp_path / "out" / "m.md", tmp_path / "out" / "m.json"
    out_md.parent.mkdir()
    env = {k: v for k, v in os.environ.items() if not k.startswith("PI5_")}
    env["PYTHONIOENCODING"] = "utf-8"
    p = subprocess.run([sys.executable, str(ROOT / "tools" / "e2e" / "engine_matrix.py"), str(src), "--md", str(out_md),
                        "--json", str(out_json), "--since", "2000-01-01"],
                       capture_output=True, text=True, encoding="utf-8", env=env, cwd=str(tmp_path), timeout=120)
    assert p.returncode == 0, p.stderr
    assert _tree_digest(src) == before
    md = out_md.read_text(encoding="utf-8")
    assert p.stdout == md
    assert "| ko (meeting_ko_short) | CER | — | 0.00% | — | — |" in md
    assert "| ja (meeting_ja_short) | CER | 0.00% | — | — | — |" in md
    d = json.loads(out_json.read_text(encoding="utf-8"))
    assert len(d["cells"]) == 2 and len(d["skipped"]["unreadable"]) == 1
    assert d["opencc"] == (scoring._CC is not None)


def test_cli_bad_since():
    with pytest.raises(SystemExit):
        em.main(["x", "--since", "12/17"])
