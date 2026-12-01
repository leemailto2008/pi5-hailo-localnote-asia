#!/bin/bash
# 選項 B 實測 (7a19018 PI5_HAILO_MODEL_LIVE)：錄音中 1.7B＋即時翻譯 auto、錄音結束換 4B 出紀要。數位 10 分、30 分各一場，
# 量即時翻譯延遲 (live_tr_lat_p50/p90)、紀要時間、換模型 log。等 Whisper 比較結束 (^WAB DONE) 才開始。
# 回復 (trap 一定做)：switch.sh model qwen3:4b 7000 (只用 4B)、即時翻譯與語系還原成跑之前的設定。完成「^NIGHTB DONE」
# usage: night_b.sh <新 deploy dir 名> <變動檔 tar> <基底 deploy dir 名>
set -u
L=/home/pi/ln_e2e; H=/home/pi/hailo550; API=http://127.0.0.1:8000; O=$H/results/night
NEW=${1:?deploy dir}; TAR=${2:?tar}; BASE=${3:?base deploy dir}
log() { echo "[nightb $(date +%T)] $*"; }
idle() { for i in $(seq 1 180); do curl -s -m 8 $API/api/status | grep -q '"state":"\(done\|idle\|error\)"' && \
         ! curl -s -m 5 $API/api/refine | grep -q '"state":"running"' && return 0; sleep 10; done; return 1; }
# NO_WAIT=1：不等 Whisper 比較 (12-02 Medium 載入失敗後 NPU 狀態壞掉，重開機後單獨重跑選項 B)
[ "${NO_WAIT:-0}" = 1 ] || for i in $(seq 1 240); do grep -q "^WAB DONE" $H/whisper_ab.out 2>/dev/null && break; sleep 30; done
log "WAB: $(grep -c '^WAB DONE' $H/whisper_ab.out 2>/dev/null) NO_WAIT=${NO_WAIT:-0}"
idle || { log "FAIL busy"; echo "NIGHTB DONE (fail)"; exit 1; }
rm -rf $L/$NEW && cp -a $L/$BASE $L/$NEW && tar xf $TAR -C $L/$NEW
for i in $(seq 1 40); do
  out=$(bash $L/$NEW/tools/ci/deploy_on_pi.sh $L/$NEW 2>&1 | tail -2)
  echo "$out" | grep -q "OK →" && break
  log "部署還不行：$(echo "$out" | tail -1)"; sleep 60
done
log "deploy: $(echo "$out" | tail -1)"
TR0=$(curl -s -m 10 $API/api/config/live_translate | python3 -c 'import json,sys; print(json.load(sys.stdin)["target"])')
LANG0=$(curl -s -m 10 $API/api/config/asr_language | python3 -c 'import json,sys; print(json.load(sys.stdin)["language"])')
# ASR=whisper：即時稿改用 Whisper (NPU 最忙；錄音結束重置群組會暫停 Whisper 子行程)，跑完還原
ASR0=$(curl -s -m 10 $API/api/config/live_asr | python3 -c 'import json,sys; print(json.load(sys.stdin).get("engine") or "")')
restore() {
  bash $L/$NEW/tools/hailo550/switch.sh model qwen3:4b 7000 | tail -1
  for i in $(seq 1 30); do curl -s -m 10 $API/health | grep -q healthy && break; sleep 5; done
  curl -s -m 10 -H "Content-Type: application/json" -X POST -d "{\"target\": \"$TR0\"}" $API/api/config/live_translate > /dev/null
  curl -s -m 10 -H "Content-Type: application/json" -X POST -d "{\"language\": \"$LANG0\"}" $API/api/config/asr_language > /dev/null
  [ -n "${ASR:-}" ] && [ -n "$ASR0" ] && curl -s -m 10 -H "Content-Type: application/json" -X POST -d "{\"engine\": \"$ASR0\"}" $API/api/config/live_asr > /dev/null
  log "restored: 4B only, translate=$TR0 lang=$LANG0"; echo "NIGHTB DONE $(date +%T)"
}
trap restore EXIT
bash $L/$NEW/tools/hailo550/switch.sh model qwen3:4b 7000 qwen3:1.7b | tail -1
for i in $(seq 1 30); do curl -s -m 10 $API/health | grep -q healthy && break; sleep 5; done
curl -s -m 10 -H "Content-Type: application/json" -X POST -d '{"target": "auto"}' $API/api/config/live_translate > /dev/null
curl -s -m 10 -H "Content-Type: application/json" -X POST -d '{"language": "auto"}' $API/api/config/asr_language > /dev/null
[ -n "${ASR:-}" ] && curl -s -m 10 -H "Content-Type: application/json" -X POST -d "{\"engine\": \"$ASR\"}" $API/api/config/live_asr > /dev/null
log "B 設定：$(sudo cat /proc/$(systemctl show -p MainPID --value pi5-dispatcher-api)/environ | tr '\0' '\n' | grep PI5_HAILO_MODEL | tr '\n' ' ') translate=$(curl -s -m 5 $API/api/config/live_translate | head -c 30) asr=$(curl -s -m 5 $API/api/config/live_asr | head -c 40)"
# MINS="60"：只跑 60 分；EN="en_long"：英文測試會議 (給了 EN 就不跑分鐘數)
for M in ${EN:-${MINS:-10 30}}; do
  case $M in en_*) ARGS="--en $M"; F=e2e_$M.json;; *) ARGS="--minutes $M"; F=e2e_${M}min.json;; esac
  idle || { log "FAIL busy"; exit 1; }
  R=$O/b_${M}${ASR:+_$ASR}; mkdir -p $R; T0=$(date +%T)
  (cd $L/$NEW/tools/e2e && python3 run_suite.py $ARGS --no-fail --out $R > $R.log 2>&1)
  J=$(python3 -c "import json;print(json.load(open('$R/$F')).get('job') or '')")
  cp /dev/shm/localnote_state/$J.live_tr.json $R/ 2>/dev/null
  python3 - <<PY
import json
e=json.load(open('$R/$F')); m=e.get('metrics',{}); s=e.get('summary_eval',{})
try: t=json.load(open('$R/$J.live_tr.json'))
except OSError: t={}
print('B$M', 'summary_s', e.get('summary_latency_s'), 'recap', s.get('recap_recall'), 'topics', s.get('topic_coverage'),
      'live', m.get('hailo_model_live'), 'post', m.get('hailo_model_post'), 'llm', m.get('llm_backend'),
      'tr_p50', t.get('live_tr_lat_p50'), 'tr_p90', t.get('live_tr_lat_p90'), 'tr_done', t.get('live_tr_done'), '/', t.get('live_tr_segments'),
      'cer_num', e.get('transcript_eval',{}).get('cer_num'), 'tail', m.get('stt_tail_wait'), 'swap_wait', m.get('hailo_swap_wait_s'),
      'npu_chunks', e.get('stt_npu_chunks'), 'sv_chunks', e.get('stt_sv_chunks'))
PY
  journalctl -u pi5-dispatcher-api --since "$T0" --no-pager -o cat | grep -E "Hailo prewarm|預先整理第|段 [0-9]+/|HAILO_TIMEOUT|HTTP 500|Traceback" | tail -10 | cut -c1-140
  journalctl -u hailo-ollama --since "$T0" --no-pager -o cat | grep -E "loading model|\[error\]" | head -6 | cut -c1-140
  echo "dmesg channel errors: $(sudo dmesg | grep -c 'already enabled')"
  sleep 60
done
