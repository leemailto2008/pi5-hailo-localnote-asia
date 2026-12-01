#!/bin/bash
# 12-01 夜間第四段：等 Whisper Small／Medium 比較結束 (^WAB DONE)，部署今晚的修正 (長會議重點、逐字稿 ITN 數字)，
# 4B 再跑數位 30 分，和 d30_4b (舊版) 比紀要與逐字稿。usage: night_fix.sh <新 deploy dir 名> <變動檔 tar>   完成「^NIGHTFIX DONE」
set -u
L=/home/pi/ln_e2e; H=/home/pi/hailo550; API=http://127.0.0.1:8000
NEW=${1:?deploy dir name}; TAR=${2:?變動檔 tar}
log() { echo "[nightfix $(date +%T)] $*"; }
idle() { for i in $(seq 1 120); do curl -s -m 8 $API/api/status | grep -q '"state":"\(done\|idle\|error\)"' && return 0; sleep 10; done; return 1; }
for i in $(seq 1 240); do grep -q "^WAB DONE" $H/whisper_ab.out 2>/dev/null && break; sleep 30; done
log "WAB: $(grep -c '^WAB DONE' $H/whisper_ab.out)"
sleep 30; idle || { log "FAIL busy"; echo "NIGHTFIX DONE (fail)"; exit 1; }
rm -rf $L/$NEW && cp -a $L/deploy_0ac4003 $L/$NEW && tar xf $TAR -C $L/$NEW
for i in $(seq 1 40); do
  out=$(bash $L/$NEW/tools/ci/deploy_on_pi.sh $L/$NEW 2>&1 | tail -2)
  echo "$out" | grep -q "OK →" && break
  log "部署還不行：$(echo "$out" | tail -1)"; sleep 60
done
log "deploy: $(echo "$out" | tail -1)"
grep -c "_SPLIT_DAY_RE\|fix_mixed_numbers" /home/pi/code_dispatcher/hailo_whisper/engine.py /home/pi/code_dispatcher/meeting_minutes.py 2>/dev/null
for i in $(seq 1 30); do curl -s -m 10 $API/health | grep -q healthy && break; sleep 5; done
curl -s -m 10 $API/health | python3 -c 'import json,sys; print("llm", json.load(sys.stdin).get("llm_backend"))'
idle || { log "FAIL busy"; echo "NIGHTFIX DONE (fail)"; exit 1; }
bash $H/night_run.sh $NEW 30 d30_4b_fix
echo "NIGHTFIX DONE $(date +%T)"
