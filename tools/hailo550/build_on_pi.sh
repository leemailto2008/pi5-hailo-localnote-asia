#!/bin/bash
# HailoRT／hailo-ollama／PCIe 驅動 5.5.0：在 Pi 上從原始碼編譯，裝到 /opt/hailo-550（不覆蓋 /usr 下的 5.3.0）。
# 只準備，不切換：驅動只 dkms build（不 install）、韌體只放到 /opt/hailo-550/firmware、不改任何 systemd 設定。
# 切換／退回用 switch.sh。2026-12-01（Andrew：全力做 Qwen3-4B、早晚要上到最新）。
#
# 前置：PC 端把三個 repo（v5.5.0）打包成 $SRC/*.tar 放到 Pi（見 README.md）。
# 會自己下載的：CMake FetchContent 的外部套件（spdlog、protobuf 等）、pip 建 wheel 的 scikit-build-core／pybind11。
# 系統套件：libssl-dev（hailo-ollama 需要）、dkms（驅動）。
# .228 網路慢 (約 3 Mbit/s)：外部套件可先在 PC 抓好指定版本的原始碼快照 (prefetch_ext.sh) 放進 external/，
#   再用 CMAKE_EXTRA="-DFETCHCONTENT_FULLY_DISCONNECTED=ON" 跑，不在 Pi 上 git clone。
# usage: bash build_on_pi.sh            # 全部
#        STEPS="hailort python" bash build_on_pi.sh
set -euo pipefail
PREFIX=/opt/hailo-550
SRC=${SRC:-/home/pi/hailo550/src}
BLD=${BLD:-/home/pi/hailo550/build}
JOBS=${JOBS:-3}                      # 留一核給系統
STEPS=${STEPS:-"deps hailort python ollama driver firmware"}
API=http://127.0.0.1:8000
log() { echo "[build550 $(date +%T)] $*"; }

busy() {
  local st
  st=$(curl -s -m 5 $API/api/status | python3 -c 'import json,sys; print(json.load(sys.stdin).get("state",""))' 2>/dev/null || true)
  [ "$st" = recording ] || [ "$st" = processing ]
}
if busy; then echo "BUILD550 ABORT: 錄音或整理中"; exit 75; fi
mkdir -p "$BLD"
for r in hailort hailort-drivers hailo_model_zoo_genai; do
  [ -d "$SRC/$r" ] || { echo "BUILD550 ABORT: 缺 $SRC/$r"; exit 1; }
done
sudo mkdir -p $PREFIX
sudo chown pi:pi $PREFIX

has() { case " $STEPS " in *" $1 "*) return 0;; esac; return 1; }

if has deps; then
  log "deps"
  need=""
  for p in libssl-dev dkms ninja-build; do dpkg -s $p >/dev/null 2>&1 || need="$need $p"; done
  if [ -n "$need" ]; then sudo apt-get install -y --no-install-recommends $need; fi
fi

if has hailort; then
  log "hailort configure"
  cmake -S "$SRC/hailort" -B "$BLD/hailort" -G Ninja \
    -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX=$PREFIX -DCMAKE_INSTALL_LIBDIR=lib \
    -DCMAKE_INSTALL_RPATH=$PREFIX/lib -DHAILO_BUILD_EXAMPLES=OFF ${CMAKE_EXTRA:-}
  log "hailort build (-j$JOBS)"
  nice -n 10 cmake --build "$BLD/hailort" -j "$JOBS"
  cmake --install "$BLD/hailort"
  ls -la $PREFIX/lib/libhailort.so* $PREFIX/bin/hailortcli
fi

if has python; then
  log "python wheel"
  cd "$SRC/hailort/hailort/libhailort/bindings/python/platform"
  rm -rf dist build
  CMAKE_ARGS="-DLIBHAILORT_PATH=$PREFIX/lib/libhailort.so.5.5.0 -DHAILORT_INCLUDE_DIR=$PREFIX/include" \
    nice -n 10 python3 -m pip wheel . -w dist --no-deps
  rm -rf $PREFIX/python
  python3 -m pip install --no-deps --target $PREFIX/python --break-system-packages dist/hailort-5.5.0-*.whl
  # 在原始碼目錄裡 import 會拿到目錄下沒有 .so 的原始碼套件 (12-01 第一次跑就這樣失敗)，換到 /tmp 驗證
  (cd /tmp && PYTHONPATH=$PREFIX/python python3 -c "import hailo_platform; print('pyhailort', hailo_platform.__version__, hailo_platform.__file__)")
fi

if has ollama; then
  log "hailo-ollama configure"
  cmake -S "$SRC/hailo_model_zoo_genai" -B "$BLD/ollama" -G Ninja \
    -DCMAKE_BUILD_TYPE=Release -DCMAKE_PREFIX_PATH=$PREFIX -DCMAKE_INSTALL_PREFIX=$PREFIX \
    -DCMAKE_INSTALL_LIBDIR=lib -DCMAKE_INSTALL_RPATH=$PREFIX/lib ${CMAKE_EXTRA:-}
  log "hailo-ollama build"
  nice -n 10 cmake --build "$BLD/ollama" -j "$JOBS"
  cmake --install "$BLD/ollama"
  ls -la $PREFIX/bin/hailo-ollama; ls $PREFIX/share/hailo-ollama/models/manifests
  ldd $PREFIX/bin/hailo-ollama | grep -i hailort
fi

if has driver; then
  log "driver dkms add/build (不 install)"
  D=/usr/src/hailo1x_pci-5.5.0
  if ! sudo dkms status hailo1x_pci/5.5.0 2>/dev/null | grep -q .; then
    sudo rm -rf $D
    sudo mkdir -p $D
    sudo cp -a "$SRC/hailort-drivers/." $D/
    sudo rm -rf $D/.git
    sed 's/@PCIE_DRIVER_VERSION@/5.5.0/' "$SRC/hailort-drivers/linux/pcie/dkms.conf.in" | sudo tee $D/dkms.conf >/dev/null
    sudo sed -i 's/^AUTOINSTALL=yes/AUTOINSTALL=no/' $D/dkms.conf   # 兩個版本並存時核心更新不要自動裝 5.5.0；切換時才 install
    sudo dkms add -m hailo1x_pci -v 5.5.0
  fi
  sudo dkms build -m hailo1x_pci -v 5.5.0 -k "$(uname -r)"
  sudo dkms status hailo1x_pci
fi

if has firmware; then
  log "firmware staging"
  F=/home/pi/hailo550/dl/hailo10h_fw.tar.gz
  [ -f $F ] || { echo "BUILD550 ABORT: 缺 $F"; exit 1; }
  echo "4194522c75c4a7dc  (PC 端 sha256 前 16 碼)"; sha256sum $F | cut -c1-16
  rm -rf $PREFIX/firmware/hailo10h
  mkdir -p $PREFIX/firmware/hailo10h
  tar -xzf $F -C $PREFIX/firmware/hailo10h
  ls $PREFIX/firmware/hailo10h | wc -l
fi

log "BUILD550 DONE ($STEPS)"
