#!/bin/bash
# 切換 .228 的 Hailo 軟體版本：5.5.0（/opt/hailo-550）或 5.3.0（原本 /usr 下的套件）。改完要重開機才會用新的驅動與韌體。
#   5.5.0：韌體放 /lib/firmware/updates/hailo/hailo10h（核心先找 updates，不動 dpkg 的 5.3.0 檔）、dkms 換成 5.5.0、
#          hailo-ollama 與 pi5-dispatcher-api 加 drop-in（5.5.0 的執行檔、Python 套件、Whisper HEF、模型名稱）。
#   5.3.0：拿掉上面全部，dkms 換回 5.3.0。
# 先跑 build_on_pi.sh。錄音或整理中不切換。
# usage: bash switch.sh 550|530 [LLM 模型，預設 qwen3:1.7b]   之後 sudo reboot，再跑 verify.sh
set -euo pipefail
TARGET=${1:?550|530}
MODEL=${2:-qwen3:1.7b}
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
EOF
  ;;
530)
  sudo rm -rf $FWU
  sudo rm -f $OLL_DROP $API_DROP
  dkms_to 5.3.0 5.5.0
  ;;
*) echo "usage: switch.sh 550|530 [model]"; exit 2;;
esac
sudo systemctl daemon-reload
echo "SWITCH $TARGET READY：sudo reboot，開機後跑 verify.sh $TARGET"
