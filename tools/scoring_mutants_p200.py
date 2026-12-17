#!/usr/bin/env python3
"""scoring_mutants_p200.py — 評分程式的突變測試 (P200)：在暫存複本改 scoring.py／stage_cer.py 一處，跑 tests/test_scoring_props_p200.py，
看每個突變被哪些測試抓到。不改 repo 裡的檔。

用法 (repo 根目錄)：
    python tools/scoring_mutants_p200.py [--src .] [--only 名稱,名稱] [--json out.json] [--keep]

做法：複製 code_dispatcher/、tools/、tests/conftest.py、tests/test_scoring_props_p200.py 到 tempfile.mkdtemp(prefix="p200_mut_") 的新目錄；
跑完 (含例外、Ctrl-C) 在 finally 刪掉這次建的目錄 (P200b，照 P195b 的 multi_client_mutants)，--keep 才保留 (路徑印出來)。
只刪自己建的那個：刪前確認它直接在 tempfile.gettempdir() 底下、名稱以 p200_mut_ 開頭、是目錄、不是 symlink，不符就不刪、印警告。
先跑一次不改的對照 (要全過)，再每個突變：還原檔案 → 確認要改的字串剛好出現一次 → 改 → 只跑新測試檔 → 記下失敗的測試名。
子行程：env 加 PYTHONIOENCODING=utf-8、subprocess 指定 encoding="utf-8" (PC 的 Windows 管線預設 cp950)。
結束碼：0＝每個突變都被抓到；1＝有沒抓到的；2＝對照沒全過或突變字串找不到。只用標準函式庫，不呼叫 git。
除了這次 mkdtemp 的目錄，不刪任何東西 (舊的 p200_mut_* 不動)。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

TEST = "tests/test_scoring_props_p200.py"
SC = "tools/e2e/scoring.py"
ST = "tools/e2e/stage_cer.py"
NW = "code_dispatcher/num_words.py"
TMP_PREFIX = "p200_mut_"

# (名稱, 檔, 原字串, 改成, 說明, Mac 怎麼驗)
MUTANTS = [
    ("lev_sub_cost2", SC, "prev[j - 1] + (ca != cb)", "prev[j - 1] + 2 * (ca != cb)",
     "編輯距離 (scoring.levenshtein 備用 DP) 替換成本改 2", "Mac 真的 (PC 走 rapidfuzz，看不到這個突變)"),
    ("cer_num_ignore_lang", SC, "    if lang:\n        ref = strip_ref_paren_latin(ref, lang)\n        if lang.lower() in CER_NUM_LANGS:",
     "    if False:\n        ref = strip_ref_paren_latin(ref, lang)\n        if lang.lower() in CER_NUM_LANGS:",
     "cer_num 忽略 lang", "Mac 真的"),
    ("ko_num_norm_noop", SC, '    t = unicodedata.normalize("NFKC", text or "")\n    t = re.sub(r"(?<=\\d),(?=\\d{3}(?!\\d))", "", t)\n\n    def mixed',
     '    return text or ""\n    t = unicodedata.normalize("NFKC", text or "")\n    t = re.sub(r"(?<=\\d),(?=\\d{3}(?!\\d))", "", t)\n\n    def mixed',
     "ko_num_norm 改成不做", "Mac 真的"),
    ("ar_ordinal_removed", SC, "return ar_text_norm(ar_num_norm(_ar_ordinal_num(ar_text_norm(text))))",
     "return ar_text_norm(ar_num_norm(ar_text_norm(text)))", "ar_wer_norm 的序數／日期那段 (_ar_ordinal_num) 拿掉", "Mac 真的＋假 Levenshtein"),
    ("wer_spaced_flipped", ST, "r, h = words(ref, spaced, numnorm, lang), words(hyp, spaced, numnorm, lang)",
     "r, h = words(ref, not spaced, numnorm, lang), words(hyp, not spaced, numnorm, lang)",
     "wer_num 的 spaced 反過來", "Mac 只靠 jieba ImportError 抓到 (弱)；PC 有 jieba 時看值"),
    ("paren_strip_noop", SC, '    ref = ref or ""\n    if (lang or "").lower() not in _PAREN_LANGS:\n        return ref',
     '    ref = ref or ""\n    if True:\n        return ref', "strip_ref_paren_latin 不做", "Mac 真的"),
    ("en_no_hundred", SC, '    t = re.sub(r"\\b(\\d+)[-\\s]hundred\\b", lambda m: str(int(m.group(1)) * 100), t)\n', "",
     "en_num_norm 拿掉 hundred", "Mac 真的＋假 Levenshtein"),
    ("fr_keep_articles", SC, "    if keep_articles:\n        return fr_num_norm(t, required=True)",
     "    if True:\n        return fr_num_norm(t, required=True)", "fr_wer_norm 冠詞／序數那段 (一律走 keep_articles)", "Mac 真的＋假 Levenshtein"),
    ("es_nbsp_thousands_removed", SC, 't = re.sub(r"(?<=\\d)[\\u00a0\\u202f\\u2009](?=\\d{3}\\b)", "", text or "")', 't = text or ""',
     "es_wer_norm 拿掉不換行空白千分位", "Mac 真的＋假 Levenshtein"),
    ("ja_kana_hitori_removed", SC, '    t = _JA_KANA_RI_RE.sub(lambda m: "1人" if m.group(1) == "ひとり" else "2人", t)\n', "",
     "ja_num_norm 拿掉 ひとり／ふたり", "Mac 真的"),
    ("yue_nian_removed", SC, '.replace("廿", "二十")', "", "yue 的 廿 不換", "Mac 真的"),
    ("cer_denominator_hyp", SC, "    r, h = norm(strip_ref_paren_latin(ref, lang) if lang else ref), norm(hyp)\n    return round(levenshtein(r, h) / max(1, len(r)), 4)",
     "    r, h = norm(strip_ref_paren_latin(ref, lang) if lang else ref), norm(hyp)\n    return round(levenshtein(r, h) / max(1, len(h)), 4)",
     "cer 分母改用辨識稿長度", "Mac 真的"),
    ("norm_keeps_punct", SC, 'unicodedata.category(c)[0] in ("L", "N")))', 'unicodedata.category(c)[0] in ("L", "N", "P")))',
     "norm 留下標點", "Mac 真的"),
    ("latin_lower_off", SC, "LATIN_LOWER = True ", "LATIN_LOWER = False ", "CER 分大小寫 (LATIN_LOWER 關)", "Mac 真的"),
    ("wer_denominator_hyp", ST, "return round(Levenshtein.distance(r, h) / max(1, len(r)), 4)",
     "return round(Levenshtein.distance(r, h) / max(1, len(h)), 4)", "wer_num 分母改用辨識稿詞數", "Mac 假 Levenshtein"),
    ("words_no_apostrophe", ST, "return re.findall(r\"[^\\W_]+(?:'[^\\W_]+)*\", t)", 'return re.findall(r"[^\\W_]+", t)',
     "words 不接 don't 這種縮寫", "Mac 真的 (words 直接比)＋假 Levenshtein"),
    ("yue_not_cer_num_lang", SC, 'CER_NUM_LANGS = ("ko", "ja", "yue")', 'CER_NUM_LANGS = ("ko", "ja")',
     "cer_num 不對粵語做數字統一", "Mac 真的"),
    ("ar_taa_off", SC, "def ar_text_norm(text: str, taa_marbuta: bool = True", "def ar_text_norm(text: str, taa_marbuta: bool = False",
     "ar_text_norm 預設不統一 ة／ه", "Mac 真的＋假 Levenshtein"),
    ("num_norm_no_cn2an", SC, "return norm(_WAN_RE.sub(_wan_to_digits, _cn_digits(s)))", "return norm(_WAN_RE.sub(_wan_to_digits, s))",
     "num_norm 不做 cn2an (中文數字不轉)", "Mac 真的"),
    ("en_ordinal_suffix_removed", SC, '    t = re.sub(r"\\b(\\d+)(?:st|nd|rd|th)\\b", r"\\1", t)              # 15th → 15\n', "",
     "en_num_norm 拿掉 15th → 15", "Mac 真的＋假 Levenshtein"),
    # P200b：mac dr 抽查 P200 時存活的兩個 (S2、S4)
    ("ar_hamza_above_alef_removed", SC, '_AR_NORM = str.maketrans({"أ": "ا", "إ": "ا",', '_AR_NORM = str.maketrans({"إ": "ا",',
     "_AR_NORM 不把 أ 算成 ا (mac dr S2)", "Mac 真的 (cer_num)"),
    # mac dr 的 S4 改的是 _es_lex 的 ("mil", 1000) → ("mil", 100)：那個值 _es_parse 的 can()／take() 都不讀 (take 寫死 ×1000)，
    # 是等價突變 (P200b 在突變複本實測 dos mil 仍是 2000)，任何測試都抓不到。改成真正算倍數的那一處。
    ("es_mil_is_100", NW, 'st["th"], st["thset"] = (g or 1) * 1000, True', 'st["th"], st["thset"] = (g or 1) * 100, True',
     "num_words 的 _es_parse 把 mil 當 ×100 (dos mil → 200；取代 mac dr 的 S4，原 S4 是等價突變)", "Mac 真的 (words)＋假 Levenshtein"),
]


def _run(root: Path, python: str) -> tuple[int, list[str], str]:
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    for k in list(env):
        if k.startswith("PI5_"):
            del env[k]
    p = subprocess.run([python, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=no", "-rfE", "-W", "ignore", TEST],
                       cwd=str(root), env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
    out = p.stdout or ""
    failed = sorted(set(re.findall(r"^(?:FAILED|ERROR) \S+::(\S+)", out, re.M)))
    tail = (out.strip().splitlines() or [""])[-1]
    return p.returncode, failed, tail


def safe_to_delete(path) -> bool:
    """只刪本工具自己建的暫存：直接在 tempfile.gettempdir() 底下一層、名稱以 TMP_PREFIX 開頭、是目錄、不是 symlink。"""
    path = os.fspath(path)
    real = os.path.realpath(path)
    base = os.path.realpath(tempfile.gettempdir())
    return (os.path.dirname(real) == base and os.path.basename(real).startswith(TMP_PREFIX)
            and os.path.isdir(real) and not os.path.islink(path))


def cleanup(path) -> bool:
    if not safe_to_delete(path):
        print(f"警告：{Path(path).as_posix()} 不在 {Path(tempfile.gettempdir()).as_posix()} 底下、名稱不是 {TMP_PREFIX}*、"
              "不是目錄或是 symlink，不刪", file=sys.stderr)
        return False
    shutil.rmtree(path)
    return True


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="P200 評分程式突變測試")
    ap.add_argument("--src", default=str(Path(__file__).resolve().parent.parent))
    ap.add_argument("--python", default=sys.executable)
    ap.add_argument("--only", default="")
    ap.add_argument("--json", default="")
    ap.add_argument("--keep", action="store_true", help="保留暫存複本 (除錯用)；預設跑完就刪")
    args = ap.parse_args(argv)
    src = Path(args.src)
    root = Path(tempfile.mkdtemp(prefix=TMP_PREFIX))
    try:
        return _run_all(args, src, root)
    finally:
        if args.keep or not cleanup(root):
            print(f"暫存複本留著：{root.as_posix()}")
        else:
            print(f"暫存複本已刪：{root.as_posix()}")


def _run_all(args, src: Path, root: Path) -> int:
    ign = shutil.ignore_patterns("__pycache__", "*.pyc")
    for d in ("code_dispatcher", "tools"):
        shutil.copytree(src / d, root / d, ignore=ign)
    (root / "tests").mkdir()
    for f in ("tests/conftest.py", TEST):
        shutil.copy2(src / f, root / f)
    print(f"暫存複本：{root.as_posix()}")

    rc, failed, tail = _run(root, args.python)
    print(f"對照 (不改)：{tail}")
    if rc != 0:
        print(f"對照沒全過：{failed}", file=sys.stderr)
        return 2
    only = {x for x in args.only.split(",") if x}
    results, missing = [], False
    for name, rel, old, new, desc, mac in MUTANTS:
        if only and name not in only:
            continue
        path = root / rel
        orig = (src / rel).read_text(encoding="utf-8")
        n = orig.count(old)
        if n != 1:
            print(f"{name}：要改的字串出現 {n} 次 (要剛好 1 次)", file=sys.stderr)
            missing = True
            continue
        path.write_text(orig.replace(old, new), encoding="utf-8")
        try:
            rc, failed, tail = _run(root, args.python)
        finally:
            path.write_text(orig, encoding="utf-8")
        results.append({"name": name, "file": rel, "desc": desc, "mac": mac, "caught": bool(failed), "tests": failed, "tail": tail})
        print(f"{'抓到' if failed else '沒抓到'}  {name}：{len(failed)} 條  {', '.join(failed[:6])}{' …' if len(failed) > 6 else ''}")
    if args.json:
        Path(args.json).write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    if missing:
        return 2
    return 0 if all(r["caught"] for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
