#!/bin/bash
# 4B 英文會議 e2e (en_short 2 分、en_long 6 分，數位直送)：紀要時間、recap、章節。語系暫設 auto，跑完還原。
set -u
D=/home/pi/ln_e2e/${1:?deploy dir}; O=/home/pi/hailo550/results/night/en_4b; API=http://127.0.0.1:8000
st=$(curl -s -m 5 $API/api/status | python3 -c 'import json,sys; print(json.load(sys.stdin).get("state",""))')
case "$st" in recording|processing) echo "EN ABORT: $st"; exit 75;; esac
LANG0=$(curl -s -m 10 $API/api/config/asr_language | python3 -c 'import json,sys; print(json.load(sys.stdin)["language"])')
trap 'curl -s -m 10 -H "Content-Type: application/json" -X POST -d "{\"language\": \"$LANG0\"}" $API/api/config/asr_language > /dev/null; echo "lang restored $LANG0"' EXIT
curl -s -m 10 -H "Content-Type: application/json" -X POST -d '{"language": "auto"}' $API/api/config/asr_language > /dev/null
(cd $D/tools/e2e && python3 run_suite.py --en en_short en_long --no-fail --out $O > $O.log 2>&1)
tail -4 $O.log
for f in $O/e2e_en_short.json $O/e2e_en_long.json; do
  python3 -c "
import json; e=json.load(open('$f')); m=e.get('metrics',{}); s=e.get('summary_eval',{})
print('$f'.split('/')[-1], 'summary_s', e.get('summary_latency_s'), 'recap', s.get('recap_recall'), 'topics', s.get('topic_coverage'), 'sections', s.get('sections_ok'), 'llm', m.get('llm_backend'))"
done
echo "EN DONE"
