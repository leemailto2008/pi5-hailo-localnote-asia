#!/bin/bash
# 12-01 夜間第二段 (night4b.sh 之後)：部署今晚的修正 (沒有人聲不出紀要、「- - None」、Whisper 逾時下限)，
# 重新套 4B 設定 (switch.sh model 會寫 PI5_WHISPER_TIMEOUT_MIN_S=90)，即時翻譯維持 off，
# 數位 10 分 Whisper：看 4B 在 NPU 上時 Whisper 分階段 CER 是否回到 20.39 (1.7B 三次都一樣)；再 SenseVoice 一場看紀要時間。
set -u
R=/home/pi/hailo550/repo; B=/home/pi/ln_e2e/stage_cer; L=/home/pi/ln_e2e; API=http://127.0.0.1:8000
NEW=${1:?deploy dir name，例如 deploy_8241ed2}; TAR=${2:?變動檔 tar}
log() { echo "[night2 $(date +%T)] $*"; }
idle() { for i in $(seq 1 120); do curl -s -m 8 $API/api/status | grep -q '"state":"\(done\|idle\|error\)"' && return 0; sleep 10; done; return 1; }

log "等 night4b 結束"
while pgrep -f "^bash repo/tools/hailo550/night4b.sh" >/dev/null; do sleep 30; done
idle || { log "FAIL busy"; exit 1; }
rm -rf $L/$NEW && cp -a $L/deploy_4961f37 $L/$NEW && tar xf $TAR -C $L/$NEW
grep -c NO_SPEECH_TEXTS $L/$NEW/code_dispatcher/meeting_minutes.py; grep -c WHISPER_TIMEOUT_MIN_S $L/$NEW/hailo_whisper/engine.py
bash $L/$NEW/tools/ci/deploy_on_pi.sh $L/$NEW 2>&1 | tail -2
cp -a $L/$NEW/tools/hailo550/. $R/tools/hailo550/
bash $R/tools/hailo550/switch.sh model qwen3:4b 7000 | tail -3
for i in $(seq 1 30); do curl -s -m 10 $API/health | grep -q healthy && break; sleep 5; done
log "translate: $(curl -s -m 5 $API/api/config/live_translate | head -c 30)"

for E in whisper sensevoice; do
  idle || { log "FAIL busy"; exit 1; }
  log "數位 10 分 $E (4B、翻譯 off、Whisper 逾時下限 90 s)"
  bash $B/d10.sh $L/$NEW $E | tail -1
  log "NPU $(curl -s -m 5 $API/api/system/hailo | python3 -c 'import json,sys; print(json.load(sys.stdin).get("ram_usage_mb"))')"
  journalctl -u pi5-dispatcher-api --since "-13min" --no-pager -o cat | grep -cE "HAILO_TIMEOUT" | sed 's/^/HAILO_TIMEOUT count: /'
  sleep 60
done
log "NIGHT4B2 DONE"
