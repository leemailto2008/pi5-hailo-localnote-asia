#!/bin/bash
# 選項 B 可行性：網頁服務常駐 4B＋Whisper (共用 NPU) 時，直接要 hailo-ollama 換 1.7B 再換回 4B，
# 量每次換模型到第一個字的時間、換完的裝置記憶體、有沒有錯誤 (12-01，Andrew 決定用法前的數據)。
# 不改網頁服務設定；結束時讓 4B 回到常駐 (最後一個請求是 4B)。
set -u
API=http://127.0.0.1:8000; OLL=http://127.0.0.1:11435
ram() { sleep 6; curl -s -m 5 $API/api/system/hailo | python3 -c 'import json,sys; d=json.load(sys.stdin); print(d.get("ram_usage_mb"), "paused", d.get("paused"))'; }
ask() {   # 模型、到第一個字的秒數、總秒數、回覆
  python3 - "$1" <<'EOF'
import json, sys, time, requests
m = sys.argv[1]
t0 = time.time(); first = None; text = []
with requests.post("http://127.0.0.1:11435/api/chat", stream=True, timeout=600, json={
        "model": m, "stream": True, "think": False, "keep_alive": 604800,
        "options": {"temperature": 0, "num_predict": 8},
        "messages": [{"role": "user", "content": "只回一個字：好"}]}) as r:
    for line in r.iter_lines():
        if not line: continue
        d = json.loads(line)
        if d.get("error"): print(m, "ERROR", d["error"]); sys.exit(1)
        tok = (d.get("message") or {}).get("content") or ""
        if tok and first is None: first = time.time()
        text.append(tok)
        if d.get("done"): break
print(m, "first", round((first or time.time()) - t0, 1), "s total", round(time.time() - t0, 1), "s", repr("".join(text)[:20]))
EOF
}
st=$(curl -s -m 5 $API/api/status | python3 -c 'import json,sys; print(json.load(sys.stdin).get("state",""))')
case "$st" in recording|processing) echo "SWAP ABORT: $st"; exit 75;; esac
echo "== 起始 (網頁服務 4B)"; ram
for m in qwen3:4b qwen3:1.7b-530 qwen3:4b qwen3:1.7b-530 qwen3:4b; do
  echo "== 要 $m"; ask $m; ram
done
journalctl -u hailo-ollama --since "-15min" --no-pager -o cat | grep -iE "load|unload|error|fail" | tail -12 | cut -c1-160
echo "SWAP DONE"
