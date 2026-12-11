"""P162（2026-12-11 localnote@mac）：韓文評分 (scoring.ko_num_norm)、CER 前去掉參考稿括號裡的拉丁字、stage_cer 的 lang、rescore_lang.py。
- 同一個數字的兩種寫法正規化後相同；同形詞 (이＝這、삼＝人蔘、일＝工作、천＝布…) 一個字都不能動；數字不同照算錯。
- 預設 (不給 lang) 和 base e61b035 逐字相同；中文給了 lang、參考稿沒有「(拉丁字)」時也相同。
例句都是自己寫的，沒有用真實資料。環境變數：PI5_* 清掉。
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


def K(t):
    return scoring.norm(scoring.ko_num_norm(t))


# ======================= 同一個數字的兩種寫法 =======================
SAME = [
    # 漢字詞
    ("삼십이 명이 등록했습니다", "32명이 등록했습니다"), ("이백 대를 원합니다", "200대를 원합니다"),
    ("삼만 오천 원입니다", "35,000원입니다"), ("만 오천 원", "15000원"), ("천만 원", "1천만 원"),
    ("일억 이천만 원", "1억 2천만 원"), ("3만 5천 명", "35000명"), ("2.5억 원", "250000000원"), ("10만", "100,000"),
    ("천이백 개", "1200개"), ("이십사 시간", "24시간"), ("삼십여 명이", "30여 명이"), ("백 명이", "100명이"),
    ("육 개월 동안", "6개월 동안"), ("이 개월", "2개월"), ("삼 년 후", "3년 후"), ("삼층에", "3층에"), ("오 조 원", "5조 원"),
    ("십 분 후에", "10분 후에"), ("오 분 동안", "5분 동안"), ("삼십 분", "30분"),
    ("천구백구십 년대", "1990년대"), ("십여 년", "10여 년"), ("백 대에서", "100대에서"), ("백 번", "100번"), ("백 회", "100회"),
    # 固有詞
    ("서른두 명", "32명"), ("여덟 개", "8개"), ("세 번 왔어요", "3번 왔어요"), ("스무 살", "20살"), ("열두 시에", "12시에"),
    ("세 시 삼십 분", "3시 30분"), ("두 번째 안건", "2번째 안건"), ("다섯명", "5명"), ("네 가지", "4가지"), ("한 시간", "1시간"),
    ("아흔아홉 마리", "99마리"), ("두 명에게", "2명에게"),
    # 日期
    ("이천이십육년 삼월 십오일", "2026년 3월 15일"), ("이천 이십육 년", "2026년"), ("이공이육년", "2026년"),
    ("삼월 이십일에", "3월 20일에"), ("십일월 십일", "11월 10일"), ("유월 육일", "6월 6일"), ("시월 삼일", "10월 3일"),
    ("3월 십오일까지", "3월 15일까지"), ("이월 이십팔일까지", "2월 28일까지"), ("삼월십오일", "3월15일"), ("팔월에", "8월에"),
    ("삼일 동안", "3일 동안"), ("십오일까지", "15일까지"),
    # 百分比、小數、分數
    ("육 퍼센트 할인", "6% 할인"), ("육퍼센트", "6 %"), ("6프로", "6%"), ("삼십 퍼센트를", "30％를"), ("삼 점 오 퍼센트", "3.5%"),
    ("영점오 퍼센트", "0.5%"), ("삼분의 일", "3분의 1"),
]


@pytest.mark.parametrize("a,b", SAME, ids=range(len(SAME)))
def test_same_number(a, b):
    assert K(a) == K(b)
    assert scoring.cer_num(b, a, "ko") == 0 if scoring.cn2an else True


# ======================= 同形詞：一個字都不能動 =======================
HOMOGRAPHS = [
    # 이 (這／主格助詞／牙齒)
    "이 사람은 제 친구입니다", "이 분은 누구세요", "이분이 오셨어요", "이 건은 다음에 이야기합시다", "이 점이 중요합니다", "이 곳에서", "이곳",
    "이 대로 갑시다", "이번 주", "이 번호", "이 달에", "이 회사", "이 장은", "이가 아파요", "사람이 많다", "이 분기에", "이 주에", "이 분의 일은",
    "이만 일어나겠습니다", "이만 가 보겠습니다", "이주 노동자", "이회", "이 층은 조용합니다", "이 년은", "이 원고", "이월된 금액", "이 명단",
    # 삼 (人蔘、麻)
    "삼을 캐다", "삼 뿌리", "삼 한 뿌리", "삼 대를 베다", "삼 가지 나물", "인삼 장사", "삼 장수", "삼계탕",
    # 일 (工作／日)
    "일이 많아요", "일을 합니다", "일 시작", "일이 시작됩니다", "할 일이 있어요", "일 명단", "일 개시", "일시", "일원", "일 원칙", "일부", "매일", "일요일",
    "이십일 월요일", "만일 그렇다면", "백일장", "백일 장", "일정", "생일", "오일", "구일 장터",
    # 천 (布／泉／千)
    "천을 샀어요", "천 장을 샀어요", "이 천 장", "천이 건조하다", "천이 장식", "천 미터를 재다", "천 조각", "천천히", "하천", "천 개조", "이천시", "이천 시내",
    # 其他
    "사 주세요", "사 주는", "사회", "사원이", "사번", "사주", "구분", "구원", "구조 대원", "구조원", "구조대", "백조", "육회", "오만 가지", "오만한", "만년필",
    "세대 차이", "세대가", "세배", "세잔", "열대", "열대 지방", "열병", "한번", "한 번", "한 가지", "한국", "한일", "한때", "두부", "네 차례", "네, 알겠습니다",
    "한두 명", "두세 명", "십분 이해합니다", "만 나이", "만 원하는", "사이", "오이", "칠판", "팔이 아파", "그것만 원해요", "나만이 명심",
    "몇 천 명", "몇천 명", "수 백 명", "이 백 명", "조사", "삼일절", "삼성", "구월동", "오전", "프로 선수", "열 사람",
]


@pytest.mark.parametrize("t", HOMOGRAPHS, ids=range(len(HOMOGRAPHS)))
def test_homographs_untouched(t):
    assert scoring.ko_num_norm(t) == t


DIFFERENT = [("서른두 명", "33명"), ("삼월 십오일", "3월 16일"), ("육 퍼센트", "7%"), ("3.5%", "35%"), ("삼만 원", "3000원"),
             ("이 분", "2분"), ("천 장", "1000장"), ("일 명", "1명"), ("삼 대", "3대"), ("세 시", "4시")]


@pytest.mark.parametrize("a,b", DIFFERENT, ids=range(len(DIFFERENT)))
def test_different_still_an_error(a, b):
    assert K(a) != K(b)


@pytest.mark.parametrize("t", [a for p in SAME for a in p] + HOMOGRAPHS, ids=range(2 * len(SAME) + len(HOMOGRAPHS)))
def test_idempotent(t):
    once = scoring.ko_num_norm(t)
    assert scoring.ko_num_norm(once) == once


# 1～99,999,999 的漢字詞、1～99 的固有詞：自己產生寫法 (不呼叫被測的函式)
def _sino(n):
    d, out = "영일이삼사오육칠팔구", ""
    def lt(m):
        s = ""
        for u, name in ((1000, "천"), (100, "백"), (10, "십")):
            q, m = divmod(m, u)
            if q:
                s += ("" if q == 1 else d[q]) + name
        return s + (d[m] if m else "")
    hi, lo = divmod(n, 10000)
    if hi:
        out = ("" if hi == 1 else lt(hi)) + "만" + (" " if lo else "")
    return out + lt(lo)


def _native(n):
    t = ["", "열", "스물", "서른", "마흔", "쉰", "예순", "일흔", "여든", "아흔"][n // 10]
    o = ["", "한", "두", "세", "네", "다섯", "여섯", "일곱", "여덟", "아홉"][n % 10]
    return "스무" if n == 20 else t + o


AMBIGUOUS_SINO = {1, 2, 3, 4, 5, 6, 7, 8, 9, 101, 102, 1001, 1002}      # 單字、백일／백이／천일／천이：同形詞，故意不換


def test_every_sino_number_to_9999():
    bad = [n for n in range(10, 10000) if n not in AMBIGUOUS_SINO and scoring.ko_num_norm(f"총 {_sino(n)} 명입니다") != f"총 {n} 명입니다"]
    assert not bad, bad[:10]


@pytest.mark.parametrize("n", [10000, 15000, 20000, 35000, 100000, 123456, 1000000, 20260000, 99999999])
def test_big_sino_numbers(n):
    assert scoring.ko_num_norm(f"총 {_sino(n)} 원입니다") == f"총 {n} 원입니다"


def test_every_native_number_to_99():
    bad = [n for n in range(1, 100) if scoring.ko_num_norm(f"총 {_native(n)} 명입니다") != f"총 {n} 명입니다"]
    assert not bad, bad


def test_every_date():
    for m in range(1, 13):
        mon = {6: "유", 10: "시"}.get(m) or _sino(m)
        for d in range(1, 32):
            assert K(f"{mon}월 {_sino(d)}일까지") == f"{m}월{d}일까지"


@pytest.mark.parametrize("t", ["", None, " ", "hello 5%", "没有韩文", "만", "천만", "일이삼", "조억만천"])
def test_odd_input(t):
    assert isinstance(scoring.ko_num_norm(t), str)


def test_lang_num_norm_has_ko():
    assert scoring.lang_num_norm("ko") is scoring.ko_num_norm


# ======================= 參考稿括號裡的拉丁字 =======================
@pytest.mark.parametrize("lang", ["ko"])   # 12-11：只對韓文 (粵語朗讀者會唸出括號裡的英文名，見 scoring._PAREN_LANGS)
@pytest.mark.parametrize("ref,want", [
    ("블루투스(Bluetooth) 연결", "블루투스 연결"), ("블루투스 （Bluetooth 5） 연결", "블루투스  연결"), ("안토니오(José Antonio) 씨", "안토니오 씨"),
    ("((Bluetooth))연결", "연결"), ("연결(ＡＢＣ)", "연결"),
])
def test_paren_latin_removed(lang, ref, want):
    assert scoring.strip_ref_paren_latin(ref, lang) == want


@pytest.mark.parametrize("ref", ["안건(5)", "안건(블루투스 Bluetooth)", "會議(藍牙 BT)", "Bluetooth 연결", "(Bluetooth 연결", "Bluetooth) 연결", "()", "", "Привет(мир)"])
def test_paren_other_kept(ref):
    assert scoring.strip_ref_paren_latin(ref, "ko") == ref


@pytest.mark.parametrize("lang", ["en", "fr", "es", "ms", "ar", None, "de", "yue", "ja", "zh"])
def test_paren_other_langs_kept(lang):
    assert scoring.strip_ref_paren_latin("a (Bluetooth) b", lang) == "a (Bluetooth) b"


def test_paren_only_in_ref():
    assert scoring.cer("블루투스(Bluetooth) 연결", "블루투스 연결", "ko") == 0
    assert scoring.cer("블루투스 연결", "블루투스(Bluetooth) 연결", "ko") > 0


# ======================= 預設和中文逐字相同 =======================
def _base_cer(ref, hyp):
    r, h = scoring.norm(ref), scoring.norm(hyp)
    return round(scoring.levenshtein(r, h) / max(1, len(r)), 4)


def _base_cer_num(ref, hyp):
    if scoring.cn2an is None:
        return None
    r, h = scoring.num_norm(ref), scoring.num_norm(hyp)
    return round(scoring.levenshtein(r, h) / max(1, len(r)), 4)


def _lines(name):
    with open(os.path.join(FIX, name), encoding="utf-8") as f:
        return [t for _, t in json.load(f)["lines"]]


def test_chinese_same_as_base():
    n = 0
    for name in ("meeting_1min.json", "meeting_3min.json", "meeting_15min.json"):
        ls = _lines(name)
        for ref, hyp in zip(ls, ls[1:] + [""]):
            for hyp2 in (hyp, ref[1:], ref.replace("十", "10")):
                for lang in (None, "zh"):      # yue 從 P164 起會統一數字寫法 (兩個／2個)，不再和中文相同
                    assert scoring.cer(ref, hyp2, lang) == _base_cer(ref, hyp2)
                    assert scoring.cer_num(ref, hyp2, lang) == _base_cer_num(ref, hyp2)
                    n += 1
    assert n > 300


def test_default_ignores_parens_and_korean():
    assert scoring.cer("블루투스(Bluetooth)", "블루투스") == _base_cer("블루투스(Bluetooth)", "블루투스") > 0
    assert scoring.cer_num("서른두 명", "32명") == _base_cer_num("서른두 명", "32명")


# ======================= stage_cer =======================
def test_stage_cer_compare_ko():
    pytest.importorskip("rapidfuzz")
    pytest.importorskip("cn2an")
    ref, a, b = "서른두 명입니다", "서른두 명입니다", "32명입니다"
    assert stage_cer.compare(ref, a, b)["broken"] > 0                    # 預設照舊
    d = stage_cer.compare(ref, a, b, lang="ko")
    assert d["fixed"] == d["broken"] == 0


def _run(tmp_path, monkeypatch, lang, ref, hyp, **kw):
    monkeypatch.setattr(stage_cer, "stage_builder", lambda s: (lambda slices, g: ({"S0": hyp, "S2": hyp, "S3": hyp}, 0)))
    monkeypatch.setattr(stage_cer, "generic_text", lambda b, s: hyp)
    monkeypatch.setattr(stage_cer, "words", lambda t, spaced=False, numnorm=True, lang=None: list(t))
    out = []
    for name, d in (("r", {"transcript": hyp}), ("a", {"slices": []}), ("f", {"lang": lang, "lines": [["A", ref]]})):
        p = tmp_path / f"{name}.json"
        p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        out.append(str(p))
    return stage_cer.score_run(*out, **kw)


def test_stage_cer_score_run_ko(tmp_path, monkeypatch):
    pytest.importorskip("rapidfuzz")
    pytest.importorskip("cn2an")
    ref, hyp = "블루투스(Bluetooth) 서른두 명", "블루투스 32명"
    off = _run(tmp_path, monkeypatch, "ko", ref, hyp)
    on = _run(tmp_path, monkeypatch, "ko", ref, hyp, lang_norm=True)
    assert off["rows"][0]["cer_num"] == _base_cer_num(ref, hyp) > 0 and "num_norm" not in off
    assert on["rows"][0]["cer_num"] == 0 and on["generic"]["cer_num"] == 0 and on["num_norm"] == "ko_num_norm"


def test_stage_cer_score_run_zh_flag_same(tmp_path, monkeypatch):
    pytest.importorskip("rapidfuzz")
    pytest.importorskip("cn2an")
    ref, hyp = "十月十一日開會，共三十二人", "10月11日開會共33人"
    assert _run(tmp_path, monkeypatch, "zh", ref, hyp) == _run(tmp_path, monkeypatch, "zh", ref, hyp, lang_norm=True)


# ======================= rescore_lang.py =======================
def _write(tmp_path, ref_lines, hyp, name="e2e_x.json"):
    fx, run = tmp_path / "fx.json", tmp_path / name
    fx.write_text(json.dumps({"lang": "ko", "lines": [["A", t] for t in ref_lines]}, ensure_ascii=False), encoding="utf-8")
    run.write_text(json.dumps({"label": "合成", "transcript": hyp}, ensure_ascii=False), encoding="utf-8")
    return str(fx), str(run)


def _cli(*args):
    return subprocess.run([sys.executable, os.path.join(ROOT, "tools", "e2e", "rescore_lang.py"), *args],
                          capture_output=True, encoding="utf-8", timeout=120)


def test_rescore_lang(tmp_path):
    pytest.importorskip("rapidfuzz")
    pytest.importorskip("cn2an")
    import rescore_lang
    fx, run = _write(tmp_path, ["블루투스(Bluetooth) 문제입니다.", "서른두 명이 등록했습니다.", "담당자는 데이비드입니다."],
                     "블루투스 문제입니다 32명이 등록했습니다 담당자는 데이빗입니다")
    d = rescore_lang.rescore(run, fx, "ko")
    assert d["new"] < d["cer_num"] and d["new_errors"] < d["errors"] and d["new_errors"] > 0       # 데이비드／데이빗 還是錯
    assert d["fixed_places"] == 2 and d["broken_places"] == 0
    p = _cli(run, "--lang", "ko", "--fixture", fx)
    assert p.returncode == 0, p.stderr
    assert "改對" in p.stdout and f"{d['new']:.2%}" in p.stdout


def test_rescore_lang_same_text_no_change(tmp_path):
    pytest.importorskip("rapidfuzz")
    pytest.importorskip("cn2an")
    import rescore_lang
    fx, run = _write(tmp_path, ["이 사람은 일이 많아요."], "이 사람은 일이 많아요.")
    d = rescore_lang.rescore(run, fx, "ko")
    assert d["cer_num"] == d["new"] == 0 and d["fixed_places"] == d["broken_places"] == 0


def test_rescore_lang_bad_json_is_reported(tmp_path):
    pytest.importorskip("rapidfuzz")
    pytest.importorskip("cn2an")
    fx, run = _write(tmp_path, ["안녕하세요."], "안녕하세요.")
    bad = tmp_path / "bad.json"
    bad.write_text("{}", encoding="utf-8")
    p = _cli(run, str(bad), "--lang", "ko", "--fixture", fx)
    assert p.returncode == 1 and "bad.json" in p.stdout + p.stderr and "合成" in p.stdout      # 好的那份照印
