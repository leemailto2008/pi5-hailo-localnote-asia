#!/bin/bash
# Qwen3-4B 評估 (5.5.0 上)：等 4B 下載核對完 → 速度與裝置記憶體 → 紀要／翻譯品質 ×2 → 4B＋Whisper 共用 NPU 的 10 分 e2e
# → 同條件 1.7B (5.3.0 HEF) 品質 ×2 對照。結束把網頁服務的 LLM 換回 qwen3:1.7b-530 (Andrew 決定前不改預設)。
# 錄音或整理中各步驟自己會停。usage: bash phase_b.sh   (在 /home/pi/hailo550 下 setsid nohup 跑)
set -u
R=/home/pi/hailo550/repo; D=/home/pi/hailo550/cmpdata; O=/home/pi/hailo550/results/550
B=/home/pi/.local/share/hailo-ollama/models/blob
SW=$R/tools/hailo550/switch.sh
mkdir -p $O
log() { echo "[phaseB $(date +%T)] $*"; }
idle() { for i in $(seq 1 60); do curl -s -m 8 http://127.0.0.1:8000/api/status | grep -q '"state":"\(done\|idle\|error\)"' && return 0; sleep 10; done; return 1; }

log "等 4B 下載核對完 (.version)"
until [ -f $B/Qwen3-4B-Instruct-2507.hef.version ]; do sleep 60; done
log "4B ready $(stat -c %s $B/Qwen3-4B-Instruct-2507.hef) B"

idle || { log "FAIL busy"; exit 1; }
bash $R/tools/hailo550/run_bench.sh $R $D $O/bench.jsonl 0 qwen3:4b 2>&1 | grep -v "^{"
MEM=$(grep -ao "mem qwen3:4b: [0-9]*" $O/bench.jsonl.log 2>/dev/null | tail -1 | grep -o "[0-9]*$")
log "4B alone device RAM ${MEM:-?} MB"

idle || { log "FAIL busy"; exit 1; }
PI5_HAILO_PROMPT_ESCAPE=0 bash $R/tools/hailo550/run_cmp.sh $R $D $O 2 "4b" both 2>&1 | grep -E "^==|DONE|FAIL"

# 4B＋Whisper 共用：門檻 = 4B 單獨＋Whisper 約 450＋600 (量不到就用 7000，接近上限 7221，只防真的漏光)
RESET=$(( ${MEM:-6400} + 1050 )); [ $RESET -gt 7000 ] && RESET=7000
idle || { log "FAIL busy"; exit 1; }
bash $SW model qwen3:4b $RESET | tail -2
sleep 20
curl -s -m 60 http://127.0.0.1:8000/health | head -c 120; echo
bash /home/pi/ln_e2e/stage_cer/d10.sh /home/pi/ln_e2e/deploy_4961f37 whisper
log "4B+Whisper NPU RAM after e2e: $(curl -s -m 5 http://127.0.0.1:8000/api/system/hailo | python3 -c 'import json,sys; print(json.load(sys.stdin).get("ram_usage_mb"))')"
journalctl -u pi5-dispatcher-api --since "-15min" --no-pager -o cat | grep -E "NpuShare|群組重置|OUT_OF|Traceback|LLM.*failed" | tail -8

idle || { log "FAIL busy"; exit 1; }
bash $SW model qwen3:1.7b-530 | tail -1
idle || { log "FAIL busy"; exit 1; }
PI5_HAILO_PROMPT_ESCAPE=0 bash $R/tools/hailo550/run_cmp.sh $R $D $O 2 "1.7b530" both 2>&1 | grep -E "^==|DONE|FAIL"
log "PHASEB DONE"
