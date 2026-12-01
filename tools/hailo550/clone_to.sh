#!/bin/bash
# 從 .228 (已裝好 5.5.0) 把 5.5.0 搬到另一台 Pi (例如 .229)，在 PC 上執行。Pi 之間 nc 實測 0.78 MB/s (PC→Pi 只有 0.017)。
# 搬：/opt/hailo-550 (含韌體 staging、python)、/usr/src/hailo1x_pci-5.5.0、Whisper-Small 5.5.0 HEF、tools/hailo550、
#     已部署的程式目錄 (deploy_<sha>)；目標機自己：dkms add/build 5.5.0、把原有 5.3.0 的 1.7B HEF 登記成 qwen3:1.7b-530、
#     背景下載 4B (fetch_hefs.sh，續傳、核 sha、錄音中暫停)。不切換、不重開機 (之後照 README：switch.sh 550 → reboot → verify.sh)。
# 前提：目標機升級前的 SD 卡 image 已做好 (Andrew 12-01 要求)；目標機閒置；磁碟至少 7 GB (4B 5.66 GB＋其他)。
# usage: bash clone_to.sh <目標 IP> <deploy 目錄名，例如 deploy_4961f37>
set -euo pipefail
DST=${1:?target ip}; DEP=${2:?deploy dir name}
SRC=192.168.50.228; KEY=${PI5_SSH_KEY:-$HOME/.ssh/id_rsa_pi5}; PORT=9997
s() { ssh -i "$KEY" -o ConnectTimeout=20 "pi@$1" "${@:2}"; }

st=$(s $DST "curl -s -m 5 http://127.0.0.1:8000/api/status" | python -c 'import json,sys; print(json.load(sys.stdin).get("state",""))' || true)
case "$st" in recording|processing) echo "CLONE ABORT: $DST $st"; exit 75;; esac
free_gb=$(s $DST "df -BG --output=avail / | tail -1 | tr -dc 0-9")
[ "$free_gb" -ge 7 ] || { echo "CLONE ABORT: $DST 只剩 ${free_gb} GB"; exit 1; }

echo "[clone] 1/4 傳檔 (.228 → $DST，nc)"
s $DST "sudo mkdir -p /opt/hailo-550 && sudo chown pi:pi /opt/hailo-550 && mkdir -p /home/pi/hailo550/in && rm -f /home/pi/hailo550/in/x.tar \
  && (timeout 3600 sh -c 'nc -l $PORT > /home/pi/hailo550/in/x.tar' > /dev/null 2>&1 &) && sleep 1 && ss -ltn | grep -q :$PORT"
s $SRC "cd / && tar -cf - opt/hailo-550 usr/src/hailo1x_pci-5.5.0 home/pi/models/hailo10h-550/Whisper-Small.hef \
  home/pi/models/hailo10h-550/Whisper-Small.sha256 home/pi/hailo550/repo/tools/hailo550 home/pi/ln_e2e/$DEP | nc -N $DST $PORT"
s $DST "sleep 2; ls -la /home/pi/hailo550/in/x.tar && tar -tf /home/pi/hailo550/in/x.tar > /dev/null && echo tar-ok"

echo "[clone] 2/4 解開、驅動 dkms build (不 install)"
s $DST "set -e; cd / && sudo tar -xpf /home/pi/hailo550/in/x.tar && rm /home/pi/hailo550/in/x.tar
  sudo chown -R root:root /usr/src/hailo1x_pci-5.5.0
  sudo dkms status hailo1x_pci/5.5.0 | grep -q . || sudo dkms add -m hailo1x_pci -v 5.5.0
  sudo dkms build -m hailo1x_pci -v 5.5.0 -k \$(uname -r)
  sudo dkms status hailo1x_pci
  cd /home/pi/models/hailo10h-550 && echo \"\$(grep -o '[0-9a-f]\\{64\\}' Whisper-Small.sha256)  Whisper-Small.hef\" | sha256sum -c -"

echo "[clone] 3/4 原有 5.3.0 的 1.7B HEF 登記成 qwen3:1.7b-530"
s $DST "set -e; B=/home/pi/.local/share/hailo-ollama/models/blob; M=/opt/hailo-550/share/hailo-ollama/models/manifests/qwen3
  old=\$(ls \$B/sha256_* | head -1); [ -n \"\$old\" ]
  mkdir -p \$M/1.7b-530
  python3 -c \"import json; m=json.load(open('\$M/1.7b/manifest.json')); m['hef_filename']='Qwen3-1.7B-Instruct-530.hef'; json.dump(m, open('\$M/1.7b-530/manifest.json','w'), indent=4)\"
  ln -f \$old \$B/Qwen3-1.7B-Instruct-530.hef && echo 5.5.0 > \$B/Qwen3-1.7B-Instruct-530.hef.version && ls -la \$B"

echo "[clone] 4/4 背景下載 4B"
s $DST "cd /home/pi/hailo550 && cp repo/tools/hailo550/fetch_hefs.sh . && (setsid nohup bash ./fetch_hefs.sh Qwen3-4B-Instruct-2507 >> fetch.log 2>&1 < /dev/null &) ; sleep 3; tail -2 fetch.log"
echo "[clone] DONE：等 4B 下載完 (fetch.log 的 OK)；部署 $DEP 的程式後 switch.sh 550 qwen3:1.7b-530 → reboot → verify.sh 550"
