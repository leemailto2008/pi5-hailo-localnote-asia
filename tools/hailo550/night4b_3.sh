#!/bin/bash
# 12-01 夜間第三段：4B 在 NPU 上時，數位 10 分 Whisper 的原始輸出和 1.7B 時不同 (同切段 85/88 片文字不同；1.7B 四次逐字相同)。
# 分辨原因 (不換回 1.7B)：
#   A. 部署今晚的修正 (deploy_on_pi 遇到背景工作會拒絕 → 等它做完再試)，4B 設定 (Whisper 逾時下限 90 s)，再跑一次 → 4B 下是否可重現
#   B. 停 hailo-ollama (NPU 上只剩 Whisper)，同一段再跑 → 回到 20.39 就是 4B 在 NPU 上影響 Whisper 輸出
# 結束一定把 hailo-ollama 開回來。
set -u
R=/home/pi/hailo550/repo; B=/home/pi/ln_e2e/stage_cer; L=/home/pi/ln_e2e; API=http://127.0.0.1:8000
NEW=${1:?deploy dir name}; TAR=${2:?變動檔 tar}
log() { echo "[night3 $(date +%T)] $*"; }
idle() { for i in $(seq 1 120); do curl -s -m 8 $API/api/status | grep -q '"state":"\(done\|idle\|error\)"' && return 0; sleep 10; done; return 1; }
trap 'sudo systemctl start hailo-ollama' EXIT

while pgrep -f "^bash ./night4b_2.sh" >/dev/null; do sleep 30; done
log "night4b_2 結束"
idle || { log "FAIL busy"; exit 1; }
rm -rf $L/$NEW && cp -a $L/deploy_4961f37 $L/$NEW && tar xf $TAR -C $L/$NEW
for i in $(seq 1 40); do
  out=$(bash $L/$NEW/tools/ci/deploy_on_pi.sh $L/$NEW 2>&1 | tail -2)
  echo "$out" | grep -q "OK →" && break
  log "部署還不行：$(echo "$out" | tail -1)"; sleep 60
done
log "deploy: $(echo "$out" | tail -1)"
grep -c WHISPER_TIMEOUT_MIN_S /home/pi/hailo_whisper/engine.py /home/pi/code_dispatcher/hailo_whisper/engine.py 2>/dev/null
cp -a $L/$NEW/tools/hailo550/. $R/tools/hailo550/
bash $R/tools/hailo550/switch.sh model qwen3:4b 7000 | tail -2
for i in $(seq 1 30); do curl -s -m 10 $API/health | grep -q healthy && break; sleep 5; done

idle || { log "FAIL busy"; exit 1; }
log "A：4B＋Whisper (翻譯 off、逾時 90 s)"
bash $B/d10.sh $L/$NEW whisper | tail -1
journalctl -u pi5-dispatcher-api --since "-13min" --no-pager -o cat | grep -cE "HAILO_TIMEOUT" | sed 's/^/HAILO_TIMEOUT count: /'
sleep 60

idle || { log "FAIL busy"; exit 1; }
log "B：停 hailo-ollama，NPU 只有 Whisper"
sudo systemctl stop hailo-ollama
sudo systemctl restart pi5-dispatcher-api      # Whisper 子行程重開 (不跟已停的 hailo-ollama 共用群組)
for i in $(seq 1 30); do curl -s -m 10 $API/health | grep -q status && break; sleep 5; done
bash $B/d10.sh $L/$NEW whisper | tail -1
sudo systemctl start hailo-ollama
sudo systemctl restart pi5-dispatcher-api
log "NIGHT4B3 DONE"
