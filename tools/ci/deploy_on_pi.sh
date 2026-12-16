#!/usr/bin/env bash
# CD：把 repo checkout 部署到本機 Pi 的 /home/pi/code_dispatcher，健康檢查失敗自動回滾。
# 只部署程式碼 (code_dispatcher/*.py、ui.html、ui_bak01.html、static/、hailo_whisper/*.py)；
# 不碰 data/、audio_cache/、WirePlumber 與 systemd 設定 (系統層設定請人工審核後再套用)。
# usage: tools/ci/deploy_on_pi.sh [repo_root]     (需在 Pi 上以 pi 使用者執行，且 sudo -n systemctl 免密碼)
set -euo pipefail
SRC=${1:-$(cd "$(dirname "$0")/../.." && pwd)}
DST=${LN_APP_DIR:-/home/pi/code_dispatcher}
SVC=pi5-dispatcher-api.service

E2E_JOBS=${LN_E2E_JOBS_FILE:-/dev/shm/ln_e2e_jobs.txt}   # e2e 自己開的工作 (tools/e2e/e2e.py OWN_JOBS)；測試時可改路徑
# GET <path> 的 JSON 欄位；連不上、不是 JSON、沒有這個端點 (舊版服務回 404) 都印空字串
api_field() { curl -s -m 5 "http://127.0.0.1$1" | python3 -c 'import sys,json
d=json.load(sys.stdin); print(d.get(sys.argv[1]) or "" if isinstance(d, dict) else "")' "$2" 2>/dev/null || true; }
api_state() { curl -s -m 5 http://127.0.0.1/api/status | python3 -c 'import sys,json;print(json.load(sys.stdin).get("state",""))' 2>/dev/null || echo down; }
st=$(api_state)
case "$st" in recording|processing) echo "app 忙碌中 (${st})，停止部署"; exit 75;; esac
# 最近 15 分鐘內有人在網頁上錄音 (不是 e2e 開的工作，見 tools/e2e/e2e.py OWN_JOBS)：不要重啟服務打斷他 (11-05)
if [ -z "${LN_DEPLOY_FORCE:-}" ]; then
  job=$(api_field /api/status job)
  if [[ "$job" =~ ^m_([0-9]{9,})$ ]] && ! grep -qx "$job" "$E2E_JOBS" 2>/dev/null \
      && (( $(date +%s) - BASH_REMATCH[1] < 900 )); then
    echo "有人在用 app (job ${job}，15 分鐘內)，停止部署；確定要部署請設 LN_DEPLOY_FORCE=1"; exit 75
  fi
  # 會議結束後 (state=done) 的高精度逐字稿／潤稿／逐字稿翻譯還在背景跑：重啟服務會把它們中斷 (2026-11-23)。
  # 上面的 15 分鐘從錄音「開始」算，30 分鐘的會議結束時早就過了，擋不到這段。
  for ep in /api/refine /api/polish /api/translate_transcript; do
    if [ "$(api_field "$ep" state)" = "running" ]; then
      echo "背景工作進行中 (${ep#/api/})，停止部署；確定要部署請設 LN_DEPLOY_FORCE=1"; exit 75
    fi
  done
fi

echo "[deploy] 1/4 語法檢查"
python3 -m py_compile "$SRC"/code_dispatcher/*.py "$SRC"/hailo_whisper/*.py

echo "[deploy] 2/4 備份"
TS=$(date +%Y%m%d_%H%M%S); BK="$DST/.deploy_backup/$TS"
mkdir -p "$BK/static" "$BK/hailo_whisper"
cp -p "$DST"/*.py "$DST"/*.html "$BK/" 2>/dev/null || true
if [ -f "$DST/release_info.json" ]; then cp -p "$DST/release_info.json" "$BK/"; fi
cp -rp "$DST"/static/. "$BK/static/" 2>/dev/null || true
cp -p "$DST"/hailo_whisper/*.py "$BK/hailo_whisper/" 2>/dev/null || true

echo "[deploy] 3/4 安裝"
cp -f "$SRC"/code_dispatcher/*.py "$SRC"/code_dispatcher/ui.html "$DST"/
# 改版前的舊版面 (/bak01，12-16 對照用)；舊的包沒有這個檔就不動盒子上的
if [ -f "$SRC/code_dispatcher/ui_bak01.html" ]; then cp -f "$SRC/code_dispatcher/ui_bak01.html" "$DST"/; fi
cp -rf "$SRC"/code_dispatcher/static/. "$DST"/static/
cp -f "$SRC"/hailo_whisper/*.py "$DST"/hailo_whisper/
# 網頁「🏷️ 版本」的說明 (tools/ci/make_release_info.py 打包時產生，12-04)：這次的包沒有就刪掉舊的，免得顯示上一次的說明
if [ -f "$SRC/code_dispatcher/release_info.json" ]; then cp -f "$SRC/code_dispatcher/release_info.json" "$DST/"; else rm -f "$DST/release_info.json"; fi
for f in ui_client.html static/ui_client.html static/index.html; do cp -f "$DST/ui.html" "$DST/$f"; done   # ui.html 為唯一原始檔

echo "[deploy] 4/4 重啟與健康檢查"
T0=$(date '+%Y-%m-%d %H:%M:%S')
sudo -n systemctl restart "$SVC"
ok=0
# -f：HTTP 4xx／5xx 不算健康 (2026-11-23：原本 /health 回 500 也算 OK，不回滾)
for i in $(seq 1 60); do curl -sf -m 2 http://127.0.0.1/health >/dev/null && { ok=1; break; }; sleep 1; done
sleep 5
if [ "$ok" = 1 ] && ! journalctl -u "$SVC" --since "$T0" --no-pager | grep -q -E "Traceback|ImportError|ModuleNotFoundError|SyntaxError"; then
  echo "[deploy] OK → $DST (backup $BK)"
  # gpio_driver (實體按鍵／LED 服務) 不在部署範圍：和盒上版本不同時提醒，需要時手動更新並重啟 pi5-gpio-keyled
  # (11-27：.228 按鍵程式停在 10-14 版、按下去仍開 2.4 GHz 熱點，部署時看不出來)
  GPIO_DST=${LN_GPIO_DIR:-/home/pi/gpio_driver}/key_led_driver.py
  if [ -f "$SRC/gpio_driver/key_led_driver.py" ] && [ -f "$GPIO_DST" ]       && ! diff -q --strip-trailing-cr "$SRC/gpio_driver/key_led_driver.py" "$GPIO_DST" >/dev/null 2>&1; then
    echo "[deploy] 注意：$GPIO_DST 和這版不同（gpio_driver 不會自動部署）"
  fi
  ls -1dt "$DST"/.deploy_backup/* 2>/dev/null | tail -n +11 | xargs -r rm -rf    # 保留最近 10 份備份
  exit 0
fi
echo "[deploy] FAILED，回滾到 $BK"
journalctl -u "$SVC" --since "$T0" --no-pager | tail -20 || true
cp -f "$BK"/*.py "$BK"/*.html "$DST"/ 2>/dev/null || true
if [ -f "$BK/release_info.json" ]; then cp -f "$BK/release_info.json" "$DST/"; else rm -f "$DST/release_info.json"; fi
cp -rf "$BK"/static/. "$DST"/static/ 2>/dev/null || true
cp -f "$BK"/hailo_whisper/*.py "$DST"/hailo_whisper/ 2>/dev/null || true
sudo -n systemctl restart "$SVC"
exit 1
