"""P195：多人同時連線的 409 保護 (code_dispatcher/main.py)，突變測試。

usage: python tools/mutants/multi_client_mutants.py [--repo DIR] [--tests T ...] [--only ID ...] [--timeout SEC] [--json out.json] [--keep]
  --repo：repo 根目錄 (預設＝這支檔案往上兩層)。
  --tests：要跑的測試檔 (相對 repo，預設 tests/test_multi_client_mutants_p195.py〔存在才跑〕＋tests/test_multi_client.py)。
  --only：只跑這些突變 (例 M03 C0)。--timeout：每個突變的 pytest 上限秒數 (逾時＝測試卡住＝算抓到，表上寫明)。
  --keep：不清暫存複本 (預設也不刪，只印路徑；本工具從不刪任何東西)。

做法：
  1. 把整個 repo 複製到 tempfile.mkdtemp() (略過 .git、__pycache__、models)。tests/conftest.py 會把複本的 code_dispatcher
     插到 sys.path 最前面，所以要在複本根目錄跑，不能只用 PYTHONPATH 指到別處 (會載到 repo 的 main.py)。
  2. 每個突變：從原始 main.py 文字套一個替換 (套之前確認 old 只出現一次)，寫進複本，跑 pytest。
     PYTHONDONTWRITEBYTECODE=1：避免同一秒、同大小的突變吃到舊的 .pyc。
  3. 結果：抓到 (有測試失敗)／抓到〔逾時〕(測試卡住，例如拿掉 _region_lock.locked() 時同一個 event loop 等自己的鎖)／存活／錯誤。
  對照：C0＝不改 (要全過，否則結束碼 2)；M02＝刪掉 scan_bt_devices 的 _refuse_while_recording (PC 12-17 06:4x 指定，一定要被抓到，
  證明跑的是複本)。
結束碼：0＝全部抓到 (等價突變要在 EQUIVALENT 寫理由)；1＝有存活或錯誤；2＝對照不成立。
不呼叫 git、不改 repo、不刪檔。行號＝d46b51f 的 main.py (由原始文字算出，main.py 變了就跟著變)。
Mac 上跑過；未在 Windows／Pi 驗證。
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_REPO = os.path.dirname(os.path.dirname(HERE))
MAIN_REL = ("code_dispatcher", "main.py")
DEFAULT_TESTS = ("tests/test_multi_client_mutants_p195.py", "tests/test_multi_client.py")   # 新檔先跑：原測試遇 M20 會卡住
IGNORE = shutil.ignore_patterns(".git", "__pycache__", "*.pyc", "models", ".pytest_cache")


def _del(prefix, stmt):
    """刪掉 prefix 後面那一行 stmt (prefix 用來讓 old 唯一)。"""
    return prefix + stmt, prefix, stmt.strip()


R = "    _refuse_while_recording(%s)\n"
# (id, 說明, old, new, 用來算行號的字串)
MUTANTS = [
    ("C0", "對照：不改 (要全過)", None, None, None),
    ("M01", "刪 switch_network_mode (/api/network/switch) 的 _refuse_while_recording",
     *_del("    import hotspot_controller\n\n", R % "NET_RECORDING_DETAIL")),
    ("M02", "【對照，一定要抓到】刪 scan_bt_devices 的 _refuse_while_recording",
     *_del('    """Scan for nearby Bluetooth audio devices."""\n', R % "BT_RECORDING_DETAIL")),
    ("M03", "刪 pair_bt_device 的 _refuse_while_recording",
     *_del('    """Pair and trust a target Bluetooth headset."""\n', R % "BT_RECORDING_DETAIL")),
    ("M04", "刪 remove_bt_device 的 _refuse_while_recording",
     *_del('    """Untrust and remove a paired Bluetooth device."""\n', R % "BT_RECORDING_DETAIL")),
    ("M05", "刪 connect_bt_device 的 _refuse_while_recording",
     *_del("disconnecting any existing device first.\"\"\"\n", R % "BT_RECORDING_DETAIL")),
    ("M06", "刪 disconnect_bt_device 的 _refuse_while_recording",
     *_del('    """Disconnect active Bluetooth device."""\n', R % "BT_RECORDING_DETAIL")),
    ("M07", "刪 start_voice_stream (/api/voice/stream/start) 的 _refuse_while_recording",
     *_del("    from voice_streaming import create_streaming_session\n", R % "MIC_BUSY_DETAIL")),
    ("M08", "刪 record_only_endpoint (/api/voice/record) 的 _refuse_while_recording",
     *_del("    from voice_pipeline import record_audio_from_mic\n\n", R % "MIC_BUSY_DETAIL")),
    ("M09", "刪 record_and_transcribe 的 _refuse_while_recording",
     *_del("    from voice_pipeline import record_audio_from_mic, speech_to_text\n\n", R % "MIC_BUSY_DETAIL")),
    ("M10", "刪 post_transcribe_region 的 _refuse_while_recording",
     *_del("    from meeting_minutes import minutes_manager\n", R % "REGION_RECORDING_DETAIL")),
    ("M11", "刪 post_demo_net_switch (/api/net/switch) 的 _refuse_while_recording",
     *_del('    """Switch between standalone AP mode and home Wi-Fi."""\n', R % "NET_RECORDING_DETAIL")),
    ("M12", "_refuse_while_recording 的 409 改 400",
     "        raise HTTPException(status_code=409, detail=detail)\n",
     "        raise HTTPException(status_code=400, detail=detail)\n", "status_code=409, detail=detail"),
    ("M13", "_refuse_while_recording 條件反過來 (沒在錄才擋)",
     "    if is_any_recording_active():\n        raise HTTPException(status_code=409, detail=detail)\n",
     "    if not is_any_recording_active():\n        raise HTTPException(status_code=409, detail=detail)\n",
     "if is_any_recording_active():"),
    ("M14", "post_demo_record 拿掉 except JobBusyError (落到 except Exception → 400)",
     "owner=who.as_dict())\n    except JobBusyError as e:\n        raise HTTPException(status_code=409, detail=str(e))\n"
     "    except Exception as e:\n        raise HTTPException(status_code=400, detail=str(e))\n"
     "    client_presence.announce(\"record_start\"",
     "owner=who.as_dict())\n"
     "    except Exception as e:\n        raise HTTPException(status_code=400, detail=str(e))\n"
     "    client_presence.announce(\"record_start\"", "except JobBusyError"),
    ("M15", "post_demo_record 的 JobBusyError 409 改 400",
     "owner=who.as_dict())\n    except JobBusyError as e:\n        raise HTTPException(status_code=409, detail=str(e))\n"
     "    except Exception as e:\n        raise HTTPException(status_code=400, detail=str(e))\n"
     "    client_presence.announce(\"record_start\"",
     "owner=who.as_dict())\n    except JobBusyError as e:\n        raise HTTPException(status_code=400, detail=str(e))\n"
     "    except Exception as e:\n        raise HTTPException(status_code=400, detail=str(e))\n"
     "    client_presence.announce(\"record_start\"", "status_code=409, detail=str(e))"),
    ("M16", "post_demo_regenerate 拿掉 except JobBusyError (落到 except Exception → 400)",
     "        job_id = await minutes_manager.regenerate(owner=who.as_dict())\n"
     "    except JobBusyError as e:\n        raise HTTPException(status_code=409, detail=str(e))\n",
     "        job_id = await minutes_manager.regenerate(owner=who.as_dict())\n", "except JobBusyError"),
    ("M17", "post_demo_regenerate 的 JobBusyError 409 改 400",
     "        job_id = await minutes_manager.regenerate(owner=who.as_dict())\n"
     "    except JobBusyError as e:\n        raise HTTPException(status_code=409, detail=str(e))\n",
     "        job_id = await minutes_manager.regenerate(owner=who.as_dict())\n"
     "    except JobBusyError as e:\n        raise HTTPException(status_code=400, detail=str(e))\n",
     "status_code=409, detail=str(e))"),
    ("M18", "post_demo_record 刪掉語音串流檢查 (會議沒在錄、舊語音串流在錄 → 409)",
     "    if minutes_manager.status.state not in (\"recording\", \"processing\") and is_any_recording_active():\n"
     "        raise HTTPException(status_code=409, detail=MIC_BUSY_DETAIL)   # 舊的語音串流正在錄\n",
     "", "if minutes_manager.status.state not in"),
    ("M19", "post_demo_record 語音串流檢查拿掉「會議沒在錄／整理」條件 (會議錄音中改回 MIC_BUSY，不寫是誰開始的)",
     "    if minutes_manager.status.state not in (\"recording\", \"processing\") and is_any_recording_active():\n",
     "    if is_any_recording_active():\n", "if minutes_manager.status.state not in"),
    ("M20", "拿掉 _region_lock.locked() 檢查",
     "    if _region_lock.locked():\n        raise HTTPException(status_code=409, detail=REGION_BUSY_DETAIL)\n",
     "", "if _region_lock.locked():"),
    ("M21", "_region_lock 忙碌的 409 改 400",
     "        raise HTTPException(status_code=409, detail=REGION_BUSY_DETAIL)\n",
     "        raise HTTPException(status_code=400, detail=REGION_BUSY_DETAIL)\n", "detail=REGION_BUSY_DETAIL"),
    ("M22", "_job_busy_detail 不寫 by",
     "    return f\"{base}（{by} 按的）\" if by else base\n", "    return base\n", "return f\"{base}"),
    ("M23", "post_demo_polish：_polish_job 忙碌的 409 改 400",
     "        raise HTTPException(status_code=409, detail=_job_busy_detail(_polish_job,",
     "        raise HTTPException(status_code=400, detail=_job_busy_detail(_polish_job,", "_job_busy_detail(_polish_job,"),
    ("M24", "post_translate_transcript：_translate_job 忙碌的 409 改 400",
     "        raise HTTPException(status_code=409, detail=_job_busy_detail(_translate_job,",
     "        raise HTTPException(status_code=400, detail=_job_busy_detail(_translate_job,", "_job_busy_detail(_translate_job,"),
]
CONTROL_PASS = "C0"
CONTROL_FAIL = "M02"
# 等價突變：id → 理由 (算抓到)。目前沒有。
EQUIVALENT = {}

_FAILED_RE = re.compile(r"^(?:FAILED|ERROR) (\S+?)(?: - .*)?$", re.M)
_SUMMARY_RE = re.compile(r"=+ (.*?(?:passed|failed|error|skipped|no tests ran).*?) in [\d.]+s", re.M)
_VERBOSE_RE = re.compile(r"^(tests/\S+::\S+)", re.M)
_VFAILED_RE = re.compile(r"^(tests/\S+::\S+) (?:FAILED|ERROR)", re.M)


def line_of(src, old, focus):
    i = src.index(old) + old.index(focus)
    return src.count("\n", 0, i) + 1


def apply(src, old, new):
    n = src.count(old)
    if n != 1:
        raise ValueError(f"要改的文字出現 {n} 次 (要剛好 1 次)")
    return src.replace(old, new, 1)


def short(nodeid):
    return nodeid.split("::", 1)[-1]


def run_pytest(copy_root, tests, timeout):
    env = {k: v for k, v in os.environ.items() if not k.startswith("PI5_")}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    cmd = [sys.executable, "-m", "pytest", "-v", "-rfE", "-p", "no:cacheprovider", "-o", "addopts=", *tests]
    try:
        p = subprocess.run(cmd, cwd=copy_root, env=env, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired as e:
        out = e.stdout or ""
        if isinstance(out, bytes):
            out = out.decode("utf-8", "replace")
        started = _VERBOSE_RE.findall(out)
        hung = short(started[-1]) if started else "?"
        failed = list(dict.fromkeys(short(x) for x in _VFAILED_RE.findall(out)))
        return "timeout", failed + [f"{hung} (卡住)"], f"逾時 {timeout}s", out
    out = p.stdout + p.stderr
    failed = list(dict.fromkeys(short(x) for x in _FAILED_RE.findall(out)))
    m = _SUMMARY_RE.search(out)
    summary = m.group(1) if m else f"rc={p.returncode}"
    if p.returncode == 0:
        return "pass", [], summary, out
    if p.returncode == 1 and failed:
        return "fail", failed, summary, out
    return "error", failed, summary, out


def run_all(repo, tests, only=None, timeout=120, log=print):
    with open(os.path.join(repo, *MAIN_REL), encoding="utf-8") as f:
        src = f.read()
    tests = [t for t in tests if os.path.isfile(os.path.join(repo, *t.split("/")))]
    tmp = tempfile.mkdtemp(prefix="p195_mut_")
    copy_root = os.path.join(tmp, "repo")
    shutil.copytree(repo, copy_root, ignore=IGNORE)
    target = os.path.join(copy_root, *MAIN_REL)
    rows = []
    for mid, desc, old, new, focus in MUTANTS:
        if only and mid not in only:
            continue
        row = {"id": mid, "desc": desc, "line": None, "result": "", "tests": [], "summary": ""}
        try:
            if old is None:
                mutated = src
            else:
                row["line"] = line_of(src, old, focus)
                mutated = apply(src, old, new)
        except ValueError as e:
            row.update(result="錯誤", summary=str(e))
            rows.append(row)
            log(f"{mid} 錯誤：{e}")
            continue
        with open(target, "w", encoding="utf-8", newline="") as f:
            f.write(mutated)
        status, failed, summary, _out = run_pytest(copy_root, tests, timeout)
        row["tests"], row["summary"] = failed, summary
        if mid == CONTROL_PASS:
            row["result"] = "全過" if status == "pass" else "對照失敗"
        elif status == "fail":
            row["result"] = "抓到"
        elif status == "timeout":
            row["result"] = "抓到〔逾時〕"
        elif status == "pass":
            row["result"] = f"等價：{EQUIVALENT[mid]}" if mid in EQUIVALENT else "存活"
        else:
            row["result"] = "錯誤"
        rows.append(row)
        log(f"{mid} {row['result']} ({summary})")
    with open(target, "w", encoding="utf-8", newline="") as f:
        f.write(src)
    return {"tmp": tmp, "tests": tests, "rows": rows}


def exit_code(result):
    by = {r["id"]: r for r in result["rows"]}
    if CONTROL_PASS in by and by[CONTROL_PASS]["result"] != "全過":
        return 2
    if CONTROL_FAIL in by and not by[CONTROL_FAIL]["result"].startswith("抓到"):
        return 2
    bad = [r for r in result["rows"] if r["id"] != CONTROL_PASS
           and not (r["result"].startswith("抓到") or r["result"].startswith("等價"))]
    return 1 if bad else 0


def render(result):
    L = ["| 突變 | 說明 | 行號 | 結果 | 抓到的測試 |", "|---|---|---|---|---|"]
    for r in result["rows"]:
        t = "、".join(r["tests"]) or ("—" if r["result"] != "錯誤" else r["summary"])
        L.append(f"| {r['id']} | {r['desc']} | {r['line'] or '—'} | {r['result']} | {t} |")
    caught = sum(1 for r in result["rows"] if r["result"].startswith("抓到"))
    total = sum(1 for r in result["rows"] if r["id"] != CONTROL_PASS)
    L += ["", f"抓到 {caught}／{total}；測試檔：{', '.join(result['tests'])}；暫存複本：{result['tmp']} (未刪)"]
    return "\n".join(L)


def main(argv=None):
    ap = argparse.ArgumentParser(description="P195 多人同時連線 409 保護的突變測試")
    ap.add_argument("--repo", default=DEFAULT_REPO)
    ap.add_argument("--tests", nargs="+", default=list(DEFAULT_TESTS))
    ap.add_argument("--only", nargs="+")
    ap.add_argument("--timeout", type=int, default=120)
    ap.add_argument("--json", dest="json_out")
    ap.add_argument("--keep", action="store_true", help="相容用；本工具從不刪暫存")
    a = ap.parse_args(argv)
    result = run_all(a.repo, a.tests, a.only, a.timeout, log=lambda s: print(s, file=sys.stderr, flush=True))
    print(render(result))
    if a.json_out:
        with open(a.json_out, "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=1)
    return exit_code(result)


if __name__ == "__main__":
    for st in (sys.stdout, sys.stderr):
        if hasattr(st, "reconfigure"):
            st.reconfigure(encoding="utf-8")
    sys.exit(main())
