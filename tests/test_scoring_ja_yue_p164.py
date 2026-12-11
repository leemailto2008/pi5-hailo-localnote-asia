"""P164（2026-12-11 localnote@mac）：日文、粵語評分的數字寫法 (scoring.ja_num_norm、yue_num_norm)，接 lang_num_norm、cer_num、stage_cer、rescore_lang。
- 同一個數的兩種寫法正規化後相同；同形詞 (一番、一緒、一人前、兩邊、人名裡的廿…) 一個字都不動；數字不同照算錯。
- 中文 (不給 lang、lang="zh") 和 base 逐字相同。例句都是自己寫的，沒有用真實資料。環境變數：PI5_* 清掉。
"""
import json
import os
import subprocess
import sys

import pytest

import scoring
import stage_cer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIX = os.path.join(ROOT, "tools", "e2e", "fixtures")


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for k in list(os.environ):
        if k.startswith("PI5_"):
            monkeypatch.delenv(k)


JA = [
    ("定員は三十人です", "定員は30人です"), ("二千二十六年", "2026年"), ("二〇二六年", "2026年"), ("十二月三日", "12月3日"), ("八月十五日まで", "8月15日まで"),
    ("百台で三日間", "100台で3日間"), ("千円", "1000円"), ("三万五千円", "35000円"), ("3万5千円", "35000円"), ("1億2千万円", "120000000円"), ("三万五千円", "3万5千円"),
    ("1.5億円", "150000000円"), ("第三回", "第3回"), ("三階", "3階"), ("二十回", "20回"), ("一名", "1名"), ("一年", "1年"), ("一時間", "1時間"), ("三時半", "3時半"),
    ("二時十分", "2時10分"), ("十分間", "10分間"), ("十分後", "10分後"), ("三ヶ月", "3ヶ月"), ("六か月", "6か月"), ("五番目", "5番目"), ("三分の一", "3分の1"),
    ("六パーセント", "6%"), ("六％", "6パーセント"), ("二割", "2割"), ("二つ目", "2つ目"), ("ふたつ目の議題", "2つ目の議題"), ("ひとつ目", "1つ目"),
    ("ふたりで行く", "2人で行く"), ("ひとりの担当者", "1人の担当者"), ("もうひとりが", "もう1人が"), ("二人が", "2人が"), ("ひとりずつ", "1人ずつ"), ("ふたり目", "2人目"),
    ("昭和五十年", "昭和50年"), ("百二十三個", "123個"), ("三〇人", "30人"), ("三人，五台", "3人、5台"), ("1,500万円", "15000000円"), ("二百五十六ページ", "256ページ"),
]
YUE = [
    ("廿五號", "25號"), ("廿五", "25"), ("卅日", "30日"), ("卅", "30"), ("卅五個", "35個"), ("廿個人", "20個人"), ("四月廿八", "四月28"),
    ("兩個議題", "2個議題"), ("兩部機", "2部機"), ("兩日", "2日"), ("兩點半", "2點半"), ("兩位", "2位"), ("兩百部", "200部"), ("兩萬蚊", "20000蚊"), ("兩千", "兩千"),
    ("三萬五千蚊", "35000蚊"), ("3萬5千蚊", "35000蚊"), ("三萬五千蚊", "3萬5千蚊"), ("1.5億", "150000000"), ("三億蚊", "300000000蚊"), ("兩千五百萬", "25000000"),
    ("五千萬", "50000000"), ("3萬", "30000"), ("千五蚊", "1500蚊"), ("三千五蚊", "3500蚊"), ("三千零五蚊", "3005蚊"), ("一萬零五百蚊", "10500蚊"),
    ("九月二號", "9月2號"), ("三十個名額", "30個名額"), ("廿二個人", "22個人"), ("八盞燈", "8盞燈"), ("十輪測試", "10輪測試"), ("二零二六年", "2026年"),
    ("一張卅部嘅訂單", "一張30部嘅訂單"), ("廿五，三十個，兩個", "25、30個、2個"), ("22，八個", "22、8個"), ("1,500蚊", "1500蚊"), ("百分之六", "6%"), ("百分之廿五", "25%"), ("十分鐘", "10分鐘"), ("三樓", "3樓"), ("两个", "2个"),
]


@pytest.mark.parametrize("a,b", JA, ids=range(len(JA)))
def test_ja_same(a, b):
    f = scoring.ja_num_norm
    assert scoring.norm(f(a)) == scoring.norm(f(b))
    assert f(f(a)) == f(a) and f(f(b)) == f(b)


@pytest.mark.parametrize("a,b", YUE, ids=range(len(YUE)))
def test_yue_same(a, b):
    f = scoring.yue_num_norm
    if a != "四月廿八":
        assert scoring.norm(f(a)) == scoring.norm(f(b)) or scoring.num_norm(f(a)) == scoring.num_norm(f(b))
    assert "廿" not in f(a) and "卅" not in f(a)
    assert f(f(a)) == f(a) and f(f(b)) == f(b)


JA_KEEP = [
    "一番", "一番大事", "一緒に", "一緒", "一人前", "一人前の仕事", "一人称", "一人一人", "一人ひとり", "一部", "一部の人", "一度", "一方", "一般", "一時的", "一時保存", "一定",
    "一切", "一体", "一生", "一歩", "一杯", "一点張り", "一本化", "一気に", "一日中", "一年中", "統一", "唯一", "万一", "万年筆", "万歳", "十分です", "十分に", "千葉", "八百屋",
    "三日月", "二日酔い", "三日坊主", "四日市", "六本木", "二階堂さん", "五十嵐さん", "三宅さん", "一ノ瀬さん", "百人一首", "十人十色", "二人三脚", "二度と", "二、三", "二三人",
    "四五日", "数十人", "何百人", "数万円", "七五三", "三角", "四国", "九州", "八百万の神", "三者", "二重", "五分五分", "九分九厘", "統一年度", "二枚目俳優",
    "ひとつの考え", "ひとつ", "いつつ", "と思いつつ", "ひとりごと", "ひとりでに", "ひとりぼっち", "ひとりひとり", "ひとりよがり", "ふたりしずか", "ひとつひとつ", "みっともない",
    "千代田区", "五月雨", "二本松市", "百合", "万博", "一、二", "もう一つ",
]
YUE_KEEP = [
    "兩邊", "兩邊都得", "兩樣", "兩岸", "兩家", "兩面", "兩頭", "兩夫妻", "兩公婆", "兩手準備", "斤兩", "八兩", "半斤八兩", "一兩個", "兩三個", "十兩", "兩人世界", "一兩百人",
    "陳廿先生", "李廿三", "林廿四先生", "黃廿", "王卅", "張廿五小姐", "廿", "廿四史", "廿四味", "廿四孝",
    "一齊", "一樣", "一定", "一陣", "一啲", "一直", "一般", "一部分", "一份子", "一點都唔", "一度", "統一", "萬一", "千萬唔好", "億萬富翁", "十分好", "十足", "十萬火急",
    "星期三個會", "禮拜一日", "星期一", "幾十個", "幾百蚊", "十幾個", "百貨", "千祈", "萬事", "三四個", "五六日", "三位一體", "百年", "一次性",
]


@pytest.mark.parametrize("t", JA_KEEP, ids=range(len(JA_KEEP)))
def test_ja_untouched(t):
    assert scoring.ja_num_norm(t) == t


@pytest.mark.parametrize("t", YUE_KEEP, ids=range(len(YUE_KEEP)))
def test_yue_untouched(t):
    assert scoring.yue_num_norm(t) == t


@pytest.mark.parametrize("f,a,b", [("ja", "三十人", "31人"), ("ja", "十二月三日", "12月4日"), ("ja", "ふたり", "3人"), ("ja", "三万円", "3000円"), ("ja", "3万5千円", "30005円"),
                                   ("yue", "廿五", "26"), ("yue", "兩個", "3個"), ("yue", "千五蚊", "1005蚊"), ("yue", "三千零五蚊", "3500蚊"), ("yue", "兩萬蚊", "2000蚊")])
def test_different_number_still_an_error(f, a, b):
    f = scoring.lang_num_norm(f)
    assert scoring.num_norm(f(a)) != scoring.num_norm(f(b))


def _cn(n):
    d, out = "零一二三四五六七八九", ""
    zero = False
    for u, name in ((1000, "千"), (100, "百"), (10, "十"), (1, "")):
        q, n = divmod(n, u)
        if q:
            out += ("零" if zero else "") + d[q] + name
            zero = False
        elif out and n:
            zero = True
    return out[1:] if out.startswith("一十") else out


def _ja(n):
    d, out = " 一二三四五六七八九", ""
    for u, name in ((1000, "千"), (100, "百"), (10, "十"), (1, "")):
        q, n = divmod(n, u)
        if q:
            out += ("" if q == 1 and name else d[q]) + name
    return out


def test_every_number_to_9999():
    bad = [n for n in range(1, 10000) if scoring.ja_num_norm(f"全部で{_ja(n)}個です") != f"全部で{n}個です"]
    assert not bad, bad[:10]
    bad = [n for n in range(1, 10000) if scoring.yue_num_norm(f"總共{_cn(n)}個") != f"總共{n}個"]
    assert not bad, bad[:10]


def test_every_date():
    for m in range(1, 13):
        for d in range(1, 32):
            assert scoring.ja_num_norm(f"{_ja(m)}月{_ja(d)}日まで") == f"{m}月{d}日まで"
            assert scoring.yue_num_norm(f"{_cn(m)}月{_cn(d)}號之前") == f"{m}月{d}號之前"


@pytest.mark.parametrize("f", ["ja", "yue"])
@pytest.mark.parametrize("t", ["", None, " ", "hello 5%", "万", "萬", "億億", "十百千", "零零", "廿廿卅", "兩兩", "9" * 60 + "萬", "1,2,3萬", "１２３人"], ids=range(14))
def test_odd_input(f, t):
    assert isinstance(scoring.lang_num_norm(f)(t), str)


def test_lang_num_norm():
    assert scoring.lang_num_norm("ja") is scoring.ja_num_norm and scoring.lang_num_norm("yue") is scoring.yue_num_norm
    assert scoring.lang_num_norm("zh") is scoring.en_num_norm                # 中文沒有接


# ======================= 中文逐字相同；cer_num 的 lang =======================
def _base_cer_num(ref, hyp):
    if scoring.cn2an is None:
        return None
    r, h = scoring.num_norm(ref), scoring.num_norm(hyp)
    return round(scoring.levenshtein(r, h) / max(1, len(r)), 4)


def test_chinese_same_as_base():
    for name in ("meeting_1min.json", "meeting_3min.json"):
        with open(os.path.join(FIX, name), encoding="utf-8") as f:
            ls = [t for _, t in json.load(f)["lines"]]
        for ref, hyp in zip(ls, ls[1:] + [""]):
            for hyp2 in (hyp, ref[1:], ref.replace("兩", "2")):
                for lang in (None, "zh"):
                    assert scoring.cer_num(ref, hyp2, lang) == _base_cer_num(ref, hyp2)


@pytest.mark.parametrize("lang,ref,hyp", [("ja", "3万5千円、ふたりで、六パーセント", "三万五千円、2人で、6%"), ("yue", "兩個人，廿五號，3萬5千蚊，卅日", "2個人，25號，35000蚊，30日")])
def test_cer_num_lang(lang, ref, hyp):
    pytest.importorskip("cn2an")
    assert scoring.cer_num(ref, hyp, lang) == 0 < scoring.cer_num(ref, hyp)
    assert scoring.cer_num(ref, hyp) == _base_cer_num(ref, hyp)                # 預設照舊


@pytest.mark.parametrize("lang,ref,hyp", [("ja", "ふたりで行く", "2人で行く"), ("yue", "兩個人卅日", "2個人30日")])
def test_stage_cer_compare(lang, ref, hyp):
    pytest.importorskip("rapidfuzz")
    pytest.importorskip("cn2an")
    assert stage_cer.compare(ref, ref, hyp)["broken"] > 0
    d = stage_cer.compare(ref, ref, hyp, lang=lang)
    assert d["fixed"] == d["broken"] == 0


@pytest.mark.parametrize("lang,ref,hyp", [("ja", "ふたりで行く", "2人で行く"), ("yue", "兩個人卅日", "2個人30日"), ("zh", "兩個人卅日", "2個人30日")])
def test_stage_cer_score_run(tmp_path, monkeypatch, lang, ref, hyp):
    pytest.importorskip("rapidfuzz")
    pytest.importorskip("cn2an")
    monkeypatch.setattr(stage_cer, "stage_builder", lambda s: (lambda slices, g: ({"S0": hyp, "S3": hyp}, 0)))
    monkeypatch.setattr(stage_cer, "generic_text", lambda b, s: hyp)
    monkeypatch.setattr(stage_cer, "words", lambda t, spaced=False, numnorm=True, lang=None: list(t))
    paths = []
    for name, d in (("r", {"transcript": hyp}), ("a", {"slices": []}), ("f", {"lang": lang, "lines": [["A", ref]]})):
        p = tmp_path / f"{name}.json"
        p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        paths.append(str(p))
    off, on = stage_cer.score_run(*paths), stage_cer.score_run(*paths, lang_norm=True)
    assert off["rows"][0]["cer_num"] == _base_cer_num(ref, hyp) > 0
    if lang == "zh":
        assert on == off
    else:
        assert on["rows"][0]["cer_num"] == 0 and on["num_norm"] == f"{lang}_num_norm"


@pytest.mark.parametrize("lang,ref,hyp", [("ja", "担当はふたりです。予算は3万5千円です。", "担当は2人です予算は三万五千円です"),
                                          ("yue", "有兩個議題。交畀Mary(Mary Chan)，卅日之前。", "有2個議題交畀Mary30日之前")])
def test_rescore_lang(tmp_path, lang, ref, hyp):
    pytest.importorskip("rapidfuzz")
    pytest.importorskip("cn2an")
    fx, run = tmp_path / "fx.json", tmp_path / "e2e.json"
    fx.write_text(json.dumps({"lang": lang, "lines": [["A", ref]]}, ensure_ascii=False), encoding="utf-8")
    run.write_text(json.dumps({"label": "合成", "transcript": hyp}, ensure_ascii=False), encoding="utf-8")
    import rescore_lang
    d = rescore_lang.rescore(str(run), str(fx), lang)
    assert d["new"] == d["new_errors"] == 0 < d["cer_num"] and d["fixed_places"] >= 1 and d["broken_places"] == 0
    p = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "e2e", "rescore_lang.py"), str(run), "--lang", lang, "--fixture", str(fx)],
                       capture_output=True, encoding="utf-8", timeout=120)
    assert p.returncode == 0 and "0.00%" in p.stdout, p.stderr
