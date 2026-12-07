#!/bin/bash
# Qwen3-ASR (0.6B／1.7B) 在 Pi 5 的 CPU 上跑：安裝腳本 (2026-12-07，Andrew 要求即時稿／高精度稿可選 Qwen3-ASR)。
#   執行環境：antirez/qwen-asr (純 C、MIT、NEON＋OpenBLAS，直接 mmap 官方 safetensors)，固定在下面 SHA 的版本；
#   常駐程式：本專案的 qwen_asr_serve.c (同目錄；放在 /home/pi/ 或這支腳本旁邊時一併編)。程式端見 code_dispatcher/qwen_worker.py。
# 系統層改動與回復：apt 裝 libopenblas-dev (回復：sudo apt-get remove libopenblas-dev)；
#   程式與模型在 /home/pi/qwen-asr (0.6B 1.8 GB、1.7B 4.4 GB；回復：rm -rf /home/pi/qwen-asr)。不改服務設定、不必重啟服務。
# 盒子在錄音／整理／跑測試時先等 (最多 90 分)，不搶 CPU。完成印「QASR SETUP DONE」。
# usage (Pi 上)：MODELS="small large" bash setup_qwenasr.sh        small＝0.6B、large＝1.7B；只要一個就只寫一個
set -u
Q=/home/pi/qwen-asr
SHA=924694251d9e0f18e5d86bbd06aa3ab5f870002d     # 12-07 .229 測過的版本
for i in $(seq 1 180); do
  st=$(curl -s -m 5 localhost:8000/api/status | grep -o '"state":"[a-z]*"' | cut -d'"' -f4)
  if [ "$st" != "recording" ] && [ "$st" != "processing" ] && ! pgrep -f "stage1207|run_suite|e2e[.]py|repro228|dualoff" >/dev/null; then break; fi
  [ $((i % 10)) -eq 1 ] && echo "[setup $(date +%T)] 盒子在忙 (state=$st)，等它做完"
  sleep 30
done
echo "[setup $(date +%T)] apt libopenblas-dev"
dpkg -s libopenblas-dev >/dev/null 2>&1 || sudo -n apt-get install -y libopenblas-dev 2>&1 | tail -2
if [ ! -d $Q/.git ]; then
  mkdir -p $Q && cd $Q && git init -q && git remote add origin https://github.com/antirez/qwen-asr.git
  git fetch -q --depth 1 origin $SHA && git checkout -q FETCH_HEAD
fi
cd $Q && git log --oneline -1
echo "[setup $(date +%T)] make blas"
make blas 2>&1 | tail -3
ls -la qwen_asr 2>/dev/null | awk '{print $5, $9}'
SERVE_C=/home/pi/qwen_asr_serve.c
[ -f "$SERVE_C" ] || SERVE_C="$(cd "$(dirname "$0")" && pwd)/qwen_asr_serve.c"
if [ -f "$SERVE_C" ]; then
  cp "$SERVE_C" $Q/ && cd $Q && gcc -O3 -march=native -ffast-math -DUSE_BLAS -DUSE_OPENBLAS -I/usr/include/openblas -o qwen_asr_serve \
    qwen_asr_serve.c qwen_asr.o qwen_asr_kernels.o qwen_asr_kernels_generic.o qwen_asr_kernels_neon.o qwen_asr_kernels_avx.o \
    qwen_asr_audio.o qwen_asr_encoder.o qwen_asr_decoder.o qwen_asr_tokenizer.o qwen_asr_safetensors.o -lm -lpthread -lopenblas \
    && ls -la qwen_asr_serve | awk '{print $5, $9}'
fi
for m in ${MODELS:-small large}; do
  echo "[setup $(date +%T)] download $m"
  bash download_model.sh --model $m 2>&1 | grep -v "^#\|%" | tail -4
done
du -sh $Q/qwen3-asr-* 2>/dev/null
echo "QASR SETUP DONE $(date +%T)"
