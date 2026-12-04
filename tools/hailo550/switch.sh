#!/bin/bash
# 切換 .228 的 Hailo 軟體版本：5.5.0（/opt/hailo-550）或 5.3.0（原本 /usr 下的套件）。改完要重開機才會用新的驅動與韌體。
#   5.5.0：韌體放 /lib/firmware/updates/hailo/hailo10h（核心先找 updates，不動 dpkg 的 5.3.0 檔）、dkms 換成 5.5.0、
#          hailo-ollama 與 pi5-dispatcher-api 加 drop-in（5.5.0 的執行檔、Python 套件、Whisper HEF、模型名稱）。
#   5.3.0：拿掉上面全部，dkms 換回 5.3.0。
# 先跑 build_on_pi.sh。錄音或整理中不切換。
# usage: bash switch.sh 550|530|model [LLM 模型，預設 qwen3:1.7b] [閒置 NPU RAM 重置門檻 MB] [錄音中模型]   之後 sudo reboot，再跑 verify.sh
#   錄音中模型 (只有 model 模式)：選項 B，例「model qwen3:4b 7000 qwen3:1.7b」＝錄音中 1.7B (即時翻譯)、錄音後 4B (紀要)；不給＝只用一個模型
#   門檻 (npu_share.RESET_MB，預設 4500) 是照 1.7B＋Whisper 常駐約 3.7 GB 訂的；4B 的 HEF 就 5.7 GB，不改會一直被判成殘留而重置。
#   4B 一定要給，值＝實測 4B＋Whisper 常駐量＋約 600 MB。
# bash switch.sh npu alt|shared：輪流 (Whisper-Medium 錄音中獨占 NPU、錄完載 LLM) 或共用 (Whisper-Small＋LLM 同時常駐)；不重開機
# bash switch.sh tr whisper|llm：即時翻譯引擎 (12-04 demo)。whisper＝錄音中的 Whisper 兼做翻譯 (Whisper 內建翻譯，只翻成英文，
#   輪流模式也能翻)；llm＝原本的 Hailo LLM 翻譯 (預設)。只改網頁服務的 PI5_LIVE_TRANSLATE_ENGINE 後重啟服務，npu／model 切換不會蓋掉。
set -euo pipefail
TARGET=${1:?550|530}
MODEL=${2:-qwen3:1.7b}
RESET_MB=${3:-}
LIVE=${4:-}
case "$MODEL" in *4b*) [ -n "$RESET_MB" ] || { echo "SWITCH ABORT: 4B 要給 NPU RAM 重置門檻 (第 3 個參數)"; exit 2; };; esac
PREFIX=/opt/hailo-550
KVER=$(uname -r)
FWU=/lib/firmware/updates/hailo
OLL_DROP=/etc/systemd/system/hailo-ollama.service.d/20-hailo550.conf
API_DROP=/etc/systemd/system/pi5-dispatcher-api.service.d/20-hailo550.conf
WHISPER_HEF=/home/pi/models/hailo10h-550/Whisper-Small.hef

st=$(curl -s -m 5 http://127.0.0.1:8000/api/status | python3 -c 'import json,sys; print(json.load(sys.stdin).get("state",""))' 2>/dev/null || true)
case "$st" in recording|processing) echo "SWITCH ABORT: $st"; exit 75;; esac

dkms_to() {   # 只留一個版本裝在核心上
  local want=$1 other=$2
  if sudo dkms status "hailo1x_pci/$other" -k "$KVER" | grep -q installed; then
    sudo dkms uninstall -m hailo1x_pci -v "$other" -k "$KVER"
  fi
  sudo dkms install -m hailo1x_pci -v "$want" -k "$KVER" --force
  sudo dkms status hailo1x_pci
}

case "$TARGET" in
550)
  for f in $PREFIX/bin/hailo-ollama $PREFIX/bin/hailortcli $PREFIX/lib/libhailort.so.5.5.0 $PREFIX/python/hailo_platform/__init__.py $WHISPER_HEF; do
    [ -e "$f" ] || { echo "SWITCH ABORT: 缺 $f"; exit 1; }
  done
  [ "$(ls $PREFIX/firmware/hailo10h | wc -l)" -ge 20 ] || { echo "SWITCH ABORT: 韌體不完整"; exit 1; }
  sudo dkms status hailo1x_pci/5.5.0 -k "$KVER" | grep -q "built\|installed" || { echo "SWITCH ABORT: 驅動 5.5.0 沒 build"; exit 1; }
  sudo rm -rf $FWU && sudo mkdir -p $FWU && sudo cp -a $PREFIX/firmware/hailo10h $FWU/
  dkms_to 5.5.0 5.3.0
  sudo mkdir -p "$(dirname $OLL_DROP)" "$(dirname $API_DROP)"
  sudo tee $OLL_DROP >/dev/null <<EOF
# HailoRT 5.5.0（tools/hailo550/switch.sh 寫入；退回：bash switch.sh 530）
[Service]
ExecStart=
ExecStart=$PREFIX/bin/hailo-ollama
Environment=XDG_DATA_DIRS=$PREFIX/share
Environment=PATH=$PREFIX/bin:/usr/local/bin:/usr/bin:/bin
EOF
  sudo tee $API_DROP >/dev/null <<EOF
# HailoRT 5.5.0（tools/hailo550/switch.sh 寫入；退回：bash switch.sh 530）
[Service]
Environment=PYTHONPATH=$PREFIX/python
Environment=PATH=$PREFIX/bin:/usr/local/bin:/usr/bin:/bin
Environment=PI5_WHISPER_HEF=$WHISPER_HEF
Environment=PI5_HAILO_MODEL=$MODEL
Environment=PI5_HAILO_PROMPT_ESCAPE=0
${RESET_MB:+Environment=PI5_NPU_SHARED_RESET_MB=$RESET_MB}
EOF
  ;;
530)
  sudo rm -rf $FWU
  sudo rm -f $OLL_DROP $API_DROP
  dkms_to 5.3.0 5.5.0
  ;;
model)   # 已在 5.5.0：只換 LLM (與重置門檻)，改網頁服務的 drop-in 後重啟服務，不重開機
  [ -f $API_DROP ] || { echo "SWITCH ABORT: 不在 5.5.0 (沒有 $API_DROP)"; exit 1; }
  sudo sed -i -e '/^Environment=PI5_HAILO_MODEL=/d' -e '/^Environment=PI5_HAILO_MODEL_LIVE=/d' -e '/^Environment=PI5_NPU_SHARED_RESET_MB=/d' -e '/^Environment=PI5_WHISPER_TIMEOUT_MIN_S=/d' $API_DROP
  echo "Environment=PI5_HAILO_MODEL=$MODEL" | sudo tee -a $API_DROP >/dev/null
  [ -n "$RESET_MB" ] && echo "Environment=PI5_NPU_SHARED_RESET_MB=$RESET_MB" | sudo tee -a $API_DROP >/dev/null
  [ -n "$LIVE" ] && echo "Environment=PI5_HAILO_MODEL_LIVE=$LIVE" | sudo tee -a $API_DROP >/dev/null
  # 4B 一次請求占 NPU 好幾分鐘，Whisper 30 s 就逾時丟段落 (12-01)：4B 時等 90 s
  case "$MODEL" in *4b*) echo "Environment=PI5_WHISPER_TIMEOUT_MIN_S=90" | sudo tee -a $API_DROP >/dev/null;; esac
  sudo systemctl daemon-reload
  sudo systemctl restart pi5-dispatcher-api
  cat $API_DROP
  echo "SWITCH MODEL $MODEL${LIVE:+ (錄音中 $LIVE)} DONE"
  exit 0
  ;;
npu)   # 已在 5.5.0：NPU 共用 (shared：Whisper-Small＋LLM 同時常駐) 或輪流 (alt：Whisper-Medium 錄音中獨占、錄完再載 LLM)
  # 12-02 Andrew「先輪流用 NPU」：Medium 只有獨占 NPU 才載得起來 (共用群組 HAILO_COMMUNICATION_CLOSED)，和 4B 也放不下。
  # 輪流＝hailo-ollama 不帶 VDEVICE_GROUP_ID (10-shared-vdevice.conf 改名 .off) → 網頁服務判定獨占模式：LLM keep_alive 0、
  # 送 LLM 前先放開 Whisper；錄音中不預先整理、不即時翻譯。選項 B (PI5_HAILO_MODEL_LIVE) 在輪流模式拿掉。
  # 退回：bash switch.sh npu shared
  [ -f $API_DROP ] || { echo "SWITCH ABORT: 不在 5.5.0 (沒有 $API_DROP)"; exit 1; }
  SHARED_DROP=/etc/systemd/system/hailo-ollama.service.d/10-shared-vdevice.conf
  case "$MODEL" in
  alt)
    HEF=/home/pi/models/hailo10h-550/Whisper-Medium.hef
    [ -f $HEF ] || { echo "SWITCH ABORT: 缺 $HEF"; exit 1; }
    [ -f $SHARED_DROP ] && sudo mv $SHARED_DROP $SHARED_DROP.off
    # LLM 用完留 30 分 (會後翻譯／潤稿連續請求不必每次重載 4B 約 70 s)；錄音開始時 npu_share.release_llm_for_recording 重啟 hailo-ollama 卸掉
    sudo sed -i -e '/^Environment=PI5_HAILO_MODEL_LIVE=/d' -e '/^Environment=PI5_HAILO_KEEP_ALIVE=/d' $API_DROP
    echo "Environment=PI5_HAILO_KEEP_ALIVE=1800" | sudo tee -a $API_DROP >/dev/null ;;
  shared)
    HEF=$WHISPER_HEF
    [ -f $SHARED_DROP.off ] && sudo mv $SHARED_DROP.off $SHARED_DROP
    [ -f $SHARED_DROP ] || { echo "SWITCH ABORT: 沒有 $SHARED_DROP(.off)"; exit 1; }
    sudo sed -i -e '/^Environment=PI5_HAILO_KEEP_ALIVE=/d' $API_DROP ;;
  *) echo "usage: switch.sh npu alt|shared"; exit 2;;
  esac
  sudo sed -i -e '/^Environment=PI5_WHISPER_HEF=/d' $API_DROP
  echo "Environment=PI5_WHISPER_HEF=$HEF" | sudo tee -a $API_DROP >/dev/null
  sudo systemctl daemon-reload
  sudo systemctl restart hailo-ollama
  sudo systemctl restart pi5-dispatcher-api
  grep -h "GROUP" /etc/systemd/system/hailo-ollama.service.d/*.conf 2>/dev/null || echo "(hailo-ollama 沒有 VDEVICE_GROUP_ID：輪流模式)"
  cat $API_DROP
  echo "SWITCH NPU $MODEL DONE"
  exit 0
  ;;
tr)    # 即時翻譯引擎：whisper (12-04 demo 暫時方案) ｜ llm (原本的；換回只要 bash switch.sh tr llm)
  [ -f $API_DROP ] || { echo "SWITCH ABORT: 不在 5.5.0 (沒有 $API_DROP)"; exit 1; }
  case "$MODEL" in whisper|llm) ;; *) echo "usage: switch.sh tr whisper|llm"; exit 2;; esac
  sudo sed -i -e '/^Environment=PI5_LIVE_TRANSLATE_ENGINE=/d' $API_DROP
  [ "$MODEL" = whisper ] && echo "Environment=PI5_LIVE_TRANSLATE_ENGINE=whisper" | sudo tee -a $API_DROP >/dev/null
  sudo systemctl daemon-reload
  sudo systemctl restart pi5-dispatcher-api
  grep -h "PI5_LIVE_TRANSLATE_ENGINE" $API_DROP || echo "(沒設：即時翻譯用 LLM)"
  echo "SWITCH TR $MODEL DONE"
  exit 0
  ;;
*) echo "usage: switch.sh 550|530|model [model] [reset_mb] [live] ｜ switch.sh npu alt|shared ｜ switch.sh tr whisper|llm"; exit 2;;
esac
sudo systemctl daemon-reload
echo "SWITCH $TARGET READY：sudo reboot，開機後跑 verify.sh $TARGET"
