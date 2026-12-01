#!/bin/bash
# 停網頁服務、每個模型前重啟 hailo-ollama (裝置記憶體歸零)，跑 bench_llm.py，最後把網頁服務開回來。錄音或整理中不跑。
# 也順便記 hailortcli monitor 的裝置記憶體 (模型載入後)。
# usage: bash run_bench.sh <repo> <cmpdata> <out.jsonl> <escape 0|1> <模型 …>
set -u
REPO=${1:?repo}; DATA=${2:?data}; OUT=${3:?out}; ESC=${4:?escape}; shift 4
CLI=$(command -v hailortcli)
st=$(curl -s -m 5 http://127.0.0.1:8000/api/status | python3 -c 'import json,sys; print(json.load(sys.stdin).get("state",""))' 2>/dev/null)
case "$st" in recording|processing) echo "BENCH ABORT: $st"; exit 75;; esac
trap 'sudo systemctl start pi5-dispatcher-api; echo "api restarted"' EXIT
sudo systemctl stop pi5-dispatcher-api
for m in "$@"; do
  sudo systemctl restart hailo-ollama
  for i in $(seq 1 30); do curl -s -m 3 http://127.0.0.1:11435/api/version >/dev/null && break; sleep 2; done
  echo "== $m $(date +%T)"
  python3 "$REPO/tools/hailo550/bench_llm.py" --model "$m" --data "$DATA" --escape "$ESC" | tee -a "$OUT.log" | grep "^BENCH" >> "$OUT" \
    || echo "BENCH FAIL $m"
  # monitor 的記憶體欄是「3200 / 7221」，沒有 MB 字樣 (12-01)
  echo "mem $m: $(timeout -s INT 3 script -q -c "$CLI monitor" /dev/null 2>/dev/null | grep -ao '[0-9]\+ */ *[0-9]\+' | tail -1)"
done
echo "BENCH DONE $(date +%T)"
