#!/bin/bash
# PC → Pi 推 HEF (PC 已下載並核對 sha256 的檔案)：每段 32 MB 接在遠端檔尾 (斷了重跑會從遠端現有大小接著送)，
# 每段之前看盒子是否錄音中 (錄音中暫停)。送完在 Pi 上核對 sha256，LLM 放進 hailo-ollama 5.5.0 快取並寫 .version。
# 與 fetch_hefs.sh (Pi 直接下載) 同時跑，兩條路一起用 (Andrew 12-01：同時進行)。
# usage: bash push_hef.sh <本機 .hef> <Pi 上目錄>
set -u
SRC=${1:?local hef}; DST_DIR=${2:?remote dir}
KEY=${PI5_SSH_KEY:-$HOME/.ssh/id_rsa_pi5}; H=pi@192.168.50.228
NAME=$(basename "$SRC"); PART="$DST_DIR/$NAME.part"; CHUNK=$((32*1024*1024))
want=$(grep -o '[0-9a-f]\{64\}' "${SRC%.hef}.sha256" | head -1)
total=$(stat -c %s "$SRC")
sshp() { ssh -i "$KEY" -o ConnectTimeout=20 -o ServerAliveInterval=15 -o Compression=no "$H" "$@"; }
log() { echo "[push $(date +%T)] $*"; }
busy() { curl -s -m 5 http://192.168.50.228:8000/api/status | grep -q '"state":"\(recording\|processing\)"'; }

sshp "mkdir -p '$DST_DIR'"
while :; do
  have=$(sshp "stat -c %s '$PART' 2>/dev/null || echo 0") || { sleep 10; continue; }
  [ "$have" -ge "$total" ] && break
  while busy; do sleep 30; done
  t0=$(date +%s)
  tail -c +$((have + 1)) "$SRC" | head -c $CHUNK | sshp "cat >> '$PART'" || { log "chunk failed at $have, retry"; sleep 10; continue; }
  dt=$(( $(date +%s) - t0 )); [ $dt -lt 1 ] && dt=1
  log "$NAME $((have / 1048576 + CHUNK / 1048576))/$((total / 1048576)) MB ($(( CHUNK / 1024 / dt )) KB/s)"
done
got=$(sshp "sha256sum '$PART' | cut -c1-64")
if [ "$got" != "$want" ]; then log "FAIL sha256 不符 ($got)，刪掉 $PART 重來"; sshp "rm -f '$PART'"; exit 1; fi
sshp "mv '$PART' '$DST_DIR/$NAME' && case '$DST_DIR' in */hailo-ollama/*) echo 5.5.0 > '$DST_DIR/$NAME.version';; esac"
log "PUSH DONE $NAME"
