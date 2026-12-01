#!/bin/bash
# Whisper-Small vs Whisper-Medium 離線比較 (英文 en_short／en_long、中文 5 分)：服務閒置時跑，每個 HEF 一個行程。
# Whisper 輸出會隨 NPU 上同時載入的模型而變 (RESULTS.md)，兩個 HEF 要在同一個狀態比：先停 hailo-ollama (放掉 LLM，
# Medium 1.4 GB 和 4B 放不下)，兩個都跑完再啟動 hailo-ollama、送一個請求把 LLM 載回來。
# EXCLUSIVE=1：網頁服務也停 (它的 Whisper 也在共用群組裡)，NPU 只給這支程式獨占 (12-02 Medium 在共用群組載入 18 s 後
#   HAILO_COMMUNICATION_CLOSED，原因不確定，獨占再試)；結果檔名加 _excl。
# 回復：sudo systemctl start hailo-ollama.service (＋pi5-dispatcher-api)，腳本結束時 trap 一定會做。
# usage: [EXCLUSIVE=1] bash whisper_ab.sh <deploy dir 名>    結果 /home/pi/hailo550/results/night/whisper_ab_<HEF>[_excl].json，最後一行「^WAB DONE」
set -u
D=/home/pi/ln_e2e/${1:?deploy dir}; O=/home/pi/hailo550/results/night; API=http://127.0.0.1:8000
mkdir -p $O
# 服務用 drop-in 的 5.5.0 Python 綁定 (系統 python3 是 /usr/local 的 5.3.0，12-01 第一次跑兩個 HEF 都 0.1 s 載入失敗)
export PYTHONPATH=/opt/hailo-550/python PATH=/opt/hailo-550/bin:$PATH
st=$(curl -s -m 5 $API/api/status | python3 -c 'import json,sys; print(json.load(sys.stdin).get("state",""))')
case "$st" in recording|processing) echo "WAB ABORT: $st"; exit 75;; esac
# 會後高精度稿 (refine) 還在跑時不停 hailo-ollama：最多等 60 分
for i in $(seq 1 120); do curl -s -m 5 $API/api/refine | grep -q '"state":"running"' || break; sleep 30; done
MODEL=$(sudo cat /proc/$(systemctl show -p MainPID --value pi5-dispatcher-api)/environ | tr '\0' '\n' | sed -n 's/^PI5_HAILO_MODEL=//p')
GROUP=HAILO_OLLAMA_SHARED; SUF=""
[ "${EXCLUSIVE:-0}" = 1 ] && { GROUP=""; SUF=_excl; }
restore() {
  sudo systemctl start hailo-ollama.service
  [ "${EXCLUSIVE:-0}" = 1 ] && sudo systemctl start pi5-dispatcher-api
  for i in $(seq 1 30); do curl -s -m 3 http://127.0.0.1:11435/api/version > /dev/null && break; sleep 2; done
  curl -s -m 300 -H "Content-Type: application/json" -X POST http://127.0.0.1:11435/api/chat \
    -d "{\"model\": \"${MODEL:-qwen3:1.7b}\", \"messages\": [{\"role\": \"user\", \"content\": \"Hello\"}], \"stream\": false, \"options\": {\"num_predict\": 1}}" \
    | head -c 80; echo
  echo "restored hailo-ollama ($MODEL) $(date +%T)"; echo "WAB DONE $(date +%T)"
}
trap restore EXIT
sudo systemctl stop hailo-ollama.service && echo "hailo-ollama stopped $(date +%T)"
[ "${EXCLUSIVE:-0}" = 1 ] && sudo systemctl stop pi5-dispatcher-api && echo "pi5-dispatcher-api stopped (exclusive) $(date +%T)"
for H in /home/pi/models/hailo10h-550/Whisper-Small.hef /home/pi/models/hailo10h-550/Whisper-Medium.hef; do
  N=$(basename $H .hef)
  echo "== $N $(date +%T)"
  timeout 3600 python3 /home/pi/hailo550/whisper_ab.py --repo $D --hef $H --case en_short:en --case en_long:en --case 5min:zh \
    --group "$GROUP" --out $O/whisper_ab_$N$SUF.json 2>&1 | grep -E '^\{|載入|Traceback|Error|failed|WHISPER AB' | tail -8
done
