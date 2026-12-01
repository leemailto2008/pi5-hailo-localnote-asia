#!/bin/bash
# 數位 e2e 一場 (SenseVoice、即時翻譯照目前設定)：紀要時間與 recap。語系暫設 auto，跑完還原。usage: night_run.sh <deploy dir> <分鐘> <結果名>  完成「^RUN DONE」
set -u
D=/home/pi/ln_e2e/${1:?deploy dir}; MIN=${2:?minutes}; O=/home/pi/hailo550/results/night/${3:?tag}; API=http://127.0.0.1:8000
st=$(curl -s -m 5 $API/api/status | python3 -c 'import json,sys; print(json.load(sys.stdin).get("state",""))')
case "$st" in recording|processing) echo "RUN ABORT: $st"; exit 75;; esac
LANG0=$(curl -s -m 10 $API/api/config/asr_language | python3 -c 'import json,sys; print(json.load(sys.stdin)["language"])')
trap 'curl -s -m 10 -H "Content-Type: application/json" -X POST -d "{\"language\": \"$LANG0\"}" $API/api/config/asr_language > /dev/null; echo "lang restored $LANG0"' EXIT
curl -s -m 10 -H "Content-Type: application/json" -X POST -d '{"language": "auto"}' $API/api/config/asr_language > /dev/null
echo "start $(date +%T) translate=$(curl -s -m 5 $API/api/config/live_translate | head -c 20)"
(cd $D/tools/e2e && python3 run_suite.py --minutes $MIN --no-fail --out $O > $O.log 2>&1)
tail -3 $O.log
python3 -c "
import json; e=json.load(open('$O/e2e_${MIN}min.json')); m=e.get('metrics',{}); s=e.get('summary_eval',{}); t=e.get('transcript_eval',{})
print('summary_s', e.get('summary_latency_s'), 'tail', m.get('stt_tail_wait'), 'recap', s.get('recap_recall'), 'topics', s.get('topic_coverage'), 'sections', s.get('sections_ok'), 'premap', m.get('summary_premap_chunks'), 'cer_num', t.get('cer_num'), 'llm', m.get('llm_backend'))"
journalctl -u pi5-dispatcher-api --since "-$((MIN + 15))min" --no-pager -o cat | grep -E "預先整理第|NpuShare|群組重置|Traceback" | tail -14 | cut -c1-120
echo "RUN DONE $(date +%T)"
