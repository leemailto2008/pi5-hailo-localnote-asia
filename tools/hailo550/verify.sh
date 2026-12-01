#!/bin/bash
# 切換並重開機後檢查：驅動、韌體、HailoRT、hailo-ollama、網頁服務、Whisper HEF、LLM 都是預期版本且能回應。只讀，不改設定。
# usage: bash verify.sh 550|530
set -u
TARGET=${1:?550|530}
case "$TARGET" in
550) WANT=5.5.0; CLI=/opt/hailo-550/bin/hailortcli; PYP=/opt/hailo-550/python;;
530) WANT=5.3.0; CLI=/usr/bin/hailortcli; PYP=;;
*) echo "usage: verify.sh 550|530"; exit 2;;
esac
bad=0
chk() { if [ "$2" = "$3" ]; then echo "OK   $1: $2"; else echo "FAIL $1: got '$2' want '$3'"; bad=1; fi; }

chk "driver" "$(cat /sys/module/hailo1x_pci/version 2>/dev/null || sudo dkms status hailo1x_pci -k "$(uname -r)" | awk -F'[/,]' '/installed/ {print $2}')" "$WANT"
dmesg_ver=$(sudo dmesg | grep -o "driver version [0-9.]*" | tail -1 | awk '{print $3}')
chk "driver(dmesg)" "$dmesg_ver" "$WANT"
fw=$($CLI fw-control identify 2>/dev/null | awk -F': ' '/Firmware Version/ {print $2}' | awk '{print $1}')
chk "firmware" "$fw" "$WANT"
py=$(cd /tmp && PYTHONPATH=$PYP python3 -c 'import hailo_platform; print(hailo_platform.__version__)' 2>/dev/null)
chk "pyhailort" "$py" "$WANT"
oll=$(tr '\0' '\n' < /proc/$(pgrep -x hailo-ollama | head -1)/cmdline 2>/dev/null | head -1)
echo "INFO hailo-ollama: $oll ($(curl -s -m 5 http://127.0.0.1:11435/api/version))"
echo "INFO models: $(curl -s -m 10 http://127.0.0.1:11435/api/tags | python3 -c 'import json,sys; print([m["name"] for m in json.load(sys.stdin)["models"]])' 2>/dev/null)"
# 網頁服務有 CAP_NET_BIND_SERVICE，/proc/<pid>/environ 同使用者也讀不到 (12-01)，要 sudo
api_env=$(sudo cat /proc/$(systemctl show -p MainPID --value pi5-dispatcher-api)/environ 2>/dev/null | tr '\0' '\n' | grep -E "^(PYTHONPATH|PI5_WHISPER_HEF|PI5_HAILO_MODEL)=" | tr '\n' ' ')
echo "INFO api env: ${api_env:-（無 drop-in）}"
h=$(curl -s -m 10 http://127.0.0.1:8000/health)
chk "api health" "$(echo "$h" | python3 -c 'import json,sys; print(json.load(sys.stdin).get("status"))' 2>/dev/null)" "healthy"
echo "INFO llm_backend: $(echo "$h" | python3 -c 'import json,sys; print(json.load(sys.stdin).get("llm_backend"))' 2>/dev/null)"
# 換行處理：5.5.0 的 hailo-ollama 自己跳脫 JSON，原始換行要能用 (5.3.0 會 HTTP 500，所以程式預先跳脫，見 llm_backend.HAILO_PROMPT_ESCAPE)
m=$(echo "$h" | python3 -c 'import json,sys; print((json.load(sys.stdin).get("llm_backend") or "").split()[-1])' 2>/dev/null)
nl=$(curl -s -m 120 http://127.0.0.1:11435/api/chat -H "Content-Type: application/json" \
  -d "{\"model\":\"${m:-qwen3:1.7b}\",\"stream\":false,\"think\":false,\"options\":{\"temperature\":0,\"num_predict\":8},\"messages\":[{\"role\":\"user\",\"content\":\"下面的清單有幾行？只回阿拉伯數字。\nA\nB\nC\nD\"}]}" \
  | python3 -c 'import json,sys; d=json.load(sys.stdin); print(d.get("message",{}).get("content","").strip() or d)' 2>&1 | head -c 200)
echo "INFO raw-newline prompt (預期 4)：$nl"
if [ $bad = 0 ]; then echo "VERIFY $TARGET PASS"; else echo "VERIFY $TARGET FAIL"; fi
exit $bad
