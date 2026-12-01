#!/bin/bash
# 在 Pi 上直接下載 5.5.0 HEF (Hailo 公開網址)，核對官方 .sha256 後放到使用位置：
#   LLM → hailo-ollama 5.5.0 的快取 (~/.local/share/hailo-ollama/models/blob/<檔名>，旁邊寫 <檔名>.version = 5.5.0，
#         hailo-ollama pull 看到就不會再下載；5.3.0 的快取檔名是 sha256_…，不會互相蓋到)
#   Whisper → /home/pi/models/hailo10h-550/
# 錄音或整理中暫停 (Wi-Fi 與藍牙共用晶片，大量下載會影響藍牙收音)，結束後續傳 (aria2c -c)。
# .228 家用 Wi-Fi 實測：單線約 0.37 MB/s、4 線約 0.6 MB/s (2026-12-01)。
# usage: bash fetch_hefs.sh [名稱 …]   預設 Whisper-Small Qwen3-4B-Instruct-2507 Qwen3-1.7B-Instruct Whisper-Medium
set -u
BASE=https://dev-public.hailo.ai/v5.5.0/blob
LLM_DIR=/home/pi/.local/share/hailo-ollama/models/blob
WH_DIR=/home/pi/models/hailo10h-550
NAMES=${*:-"Whisper-Small Qwen3-4B-Instruct-2507 Qwen3-1.7B-Instruct Whisper-Medium"}
log() { echo "[fetch $(date +%T)] $*"; }
busy() {
  local st
  st=$(curl -s -m 5 http://127.0.0.1:8000/api/status | python3 -c 'import json,sys; print(json.load(sys.stdin).get("state",""))' 2>/dev/null)
  [ "$st" = recording ] || [ "$st" = processing ]
}
command -v aria2c >/dev/null || sudo apt-get install -y --no-install-recommends aria2
mkdir -p "$LLM_DIR" "$WH_DIR"

for n in $NAMES; do
  case "$n" in Whisper-*) dir=$WH_DIR;; *) dir=$LLM_DIR;; esac
  f=$dir/$n.hef
  want=$(curl -sf -m 30 --retry 5 "$BASE/$n.sha256" | grep -o '[0-9a-f]\{64\}' | head -1)
  [ -n "$want" ] || { log "FAIL $n: 讀不到 .sha256"; continue; }
  if [ -f "$f" ] && [ ! -f "$f.aria2" ] && [ "$(sha256sum "$f" | cut -c1-64)" = "$want" ]; then
    log "skip $n (已在，sha 相符)"
  else
    log "start $n → $f"
    while :; do
      while busy; do sleep 30; done
      aria2c -q -c -x 4 -s 4 -k 20M --max-tries=0 --retry-wait=10 --timeout=60 --file-allocation=none \
        -d "$dir" -o "$n.hef" "$BASE/$n.hef" &
      pid=$!
      while kill -0 $pid 2>/dev/null; do          # 錄音一開始就停下載
        if busy; then kill $pid; log "pause $n (錄音中)"; break; fi
        sleep 15
      done
      wait $pid 2>/dev/null; rc=$?
      [ $rc = 0 ] && [ ! -f "$f.aria2" ] && break
      sleep 5
    done
    got=$(sha256sum "$f" | cut -c1-64)
    if [ "$got" != "$want" ]; then log "FAIL $n sha 不符 ($got)，刪掉重來請再跑一次"; rm -f "$f"; continue; fi
  fi
  [ "$dir" = "$LLM_DIR" ] && echo "5.5.0" > "$f.version"
  log "OK $n $(stat -c %s "$f") B"
done
log "FETCH DONE"
