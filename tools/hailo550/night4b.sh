#!/bin/bash
# 12-01 夜間：網頁服務改用 qwen3:4b (Andrew：不換回 1.7B、1.7B 用已有結果比)，跑 e2e 看 4B 在實際流程的表現。
# 1) 等 cmp 跑完 → 2) 換 4B (NPU 重置門檻先 7000) → 3) 數位 10 分 SenseVoice、Whisper (4B＋Whisper 共用 NPU) →
# 4) 19:00 後藍牙 10 分兩場 → 5) 數位 30 分 SenseVoice (長會議紀要、錄音中預先整理)。各步驟前等閒置。
set -u
R=/home/pi/hailo550/repo; D=/home/pi/ln_e2e/deploy_4961f37; B=/home/pi/ln_e2e/stage_cer; O=/home/pi/hailo550/results/night
API=http://127.0.0.1:8000
mkdir -p $O
log() { echo "[night $(date +%T)] $*"; }
idle() { for i in $(seq 1 90); do curl -s -m 8 $API/api/status | grep -q '"state":"\(done\|idle\|error\)"' && return 0; sleep 10; done; return 1; }
snap() {   # NPU RAM 與服務錯誤
  log "NPU $(curl -s -m 5 $API/api/system/hailo | python3 -c 'import json,sys; d=json.load(sys.stdin); print(d.get("ram_usage_mb"), "paused", d.get("paused"), "reset", d.get("last_group_reset"))')"
  journalctl -u pi5-dispatcher-api --since "-20min" --no-pager -o cat | grep -E "NpuShare|群組重置|OUT_OF|Traceback|failed, trying|LLMError" | tail -5
}

while pgrep -f "^python3 tools/hailo550/cmp_llm.py" >/dev/null || ! systemctl is-active -q pi5-dispatcher-api; do sleep 30; done
log "cmp 結束，換 4B"
idle || { log "FAIL busy"; exit 1; }
bash $R/tools/hailo550/switch.sh model qwen3:4b 7000 | tail -2
for i in $(seq 1 30); do curl -s -m 10 $API/health | grep -q healthy && break; sleep 5; done
curl -s -m 10 $API/health | python3 -c 'import json,sys; print("health", json.load(sys.stdin).get("llm_backend"))'

for E in sensevoice whisper; do
  idle || { log "FAIL busy"; exit 1; }
  log "數位 10 分 $E (4B)"
  bash $B/d10.sh $D $E | tail -1
  snap
  sleep 60
done

while [ "$(date +%H)" -lt 19 ]; do sleep 60; done
idle || { log "FAIL busy"; exit 1; }
log "藍牙 10 分兩場 (4B)"
bash $B/d10_bt.sh $D 2>&1 | grep -E "LINK|DONE|FAIL"
snap

idle || { log "FAIL busy"; exit 1; }
log "數位 30 分 SenseVoice (4B)"
LANG0=$(curl -s -m 10 $API/api/config/asr_language | python3 -c 'import json,sys; print(json.load(sys.stdin)["language"])')
curl -s -m 10 -H "Content-Type: application/json" -X POST -d '{"language": "auto"}' $API/api/config/asr_language > /dev/null
(cd $D/tools/e2e && python3 run_suite.py --minutes 30 --no-fail --out $O/d30_4b > $O/d30_4b.log 2>&1)
curl -s -m 10 -H "Content-Type: application/json" -X POST -d "{\"language\": \"$LANG0\"}" $API/api/config/asr_language > /dev/null
tail -3 $O/d30_4b.log
snap
log "NIGHT4B DONE"
