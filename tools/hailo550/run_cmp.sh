#!/bin/bash
# Hailo 上 qwen3:1.7b 對 qwen3:4b：停網頁服務 (Whisper 不常駐，只量 LLM)，每個模型前重啟 hailo-ollama 讓裝置記憶體歸零，
# 跑完一定把網頁服務開回來。錄音或整理中不跑。
# usage: bash run_cmp.sh <repo 目錄> <cmpdata 目錄> <輸出目錄> [reps 2] [arms "1.7b 4b"] [what both]
set -u
REPO=${1:?repo}; DATA=${2:?data}; OUT=${3:?out}; REPS=${4:-2}; ARMS=${5:-"1.7b 4b"}; WHAT=${6:-both}
st=$(curl -s -m 5 http://127.0.0.1:8000/api/status | python3 -c 'import json,sys; print(json.load(sys.stdin).get("state",""))' 2>/dev/null)
case "$st" in recording|processing) echo "CMP ABORT: $st"; exit 75;; esac
mkdir -p "$OUT"
trap 'sudo systemctl start pi5-dispatcher-api; echo "api restarted"' EXIT
sudo systemctl stop pi5-dispatcher-api
for arm in $ARMS; do
  sudo systemctl restart hailo-ollama
  for i in $(seq 1 30); do curl -s -m 3 http://127.0.0.1:11435/api/version >/dev/null && break; sleep 2; done
  echo "== $arm $(date +%T) ollama $(curl -s -m 3 http://127.0.0.1:11435/api/version)"
  (cd "$REPO" && PI5_LLM_BACKEND=hailo PI5_HAILO_PROMPT_ESCAPE=${PI5_HAILO_PROMPT_ESCAPE:-1} nice -n 5 python3 tools/hailo550/cmp_llm.py --arm "$arm" --what "$WHAT" --data "$DATA" --out "$OUT" --reps "$REPS") \
    || echo "CMP ARM FAIL $arm"
done
echo "CMP DONE $(date +%T)"
