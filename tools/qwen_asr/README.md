# Qwen3-ASR（0.6B／1.7B）在 Pi 5 CPU 上當語音辨識引擎

2026-12-07 Andrew：即時稿、高精度逐字稿都要能選四種引擎（Qwen3-ASR-1.7B／Qwen3-ASR-0.6B／SenseVoice／Whisper-Medium），語音語系不再綁定引擎。

## 組成

| 檔案 | 用途 |
|---|---|
| `setup_qwenasr.sh` | 在盒子上安裝：`libopenblas-dev`、antirez/qwen-asr（固定版本）、常駐程式、模型 |
| `qwen_asr_serve.c` | 常駐程式：模型載入一次，一行一個請求（協定寫在檔頭） |
| `code_dispatcher/qwen_worker.py` | 服務端代理：啟動／重啟常駐程式、綁 CPU 2、3、閒置自動結束 |

執行環境是 [antirez/qwen-asr](https://github.com/antirez/qwen-asr)（純 C、MIT、NEON＋OpenBLAS，直接 mmap 官方 safetensors）。
模型是官方的 `Qwen/Qwen3-ASR-0.6B`、`Qwen/Qwen3-ASR-1.7B`（30 種語言，網頁的每個語音語系都支援）。

## 安裝

```bash
scp tools/qwen_asr/setup_qwenasr.sh tools/qwen_asr/qwen_asr_serve.c pi@<盒子>:/home/pi/
ssh pi@<盒子> 'MODELS="small large" bash /home/pi/setup_qwenasr.sh'     # small＝0.6B (1.8 GB)、large＝1.7B (4.4 GB)
```

- 盒子在錄音／整理／跑測試時會先等，不搶 CPU；完成印 `QASR SETUP DONE`。
- 不改服務設定、不必重啟服務：網頁選單會自己出現可選的模型（沒裝的顯示「這台沒裝」）。
- 回復：`rm -rf /home/pi/qwen-asr`；`sudo apt-get remove libopenblas-dev`。
- 只改了 `qwen_asr_serve.c` 時重編那一支就好（指令在檔頭）。

## 設定

| 項目 | 位置 | 說明 |
|---|---|---|
| 即時稿引擎 | 網頁「📝 即時逐字稿」／`POST /api/config/live_asr {"engine": …}` | `whisper`／`sensevoice`／`qwen06`／`qwen17`，下一場錄音生效 |
| 高精度稿引擎 | 網頁「📄 高精度逐字稿」／`POST /api/config/refine_asr {"engine": …}` | 同四種，下一次做高精度稿生效；`PI5_REFINE_ASR_ENGINE` 可覆寫 |
| 安裝位置 | `PI5_QWEN_ASR_DIR`（預設 `/home/pi/qwen-asr`） | |
| 執行緒／CPU | `PI5_QWEN_ASR_THREADS`（預設 2）、`PI5_QWEN_ASR_CPUS`（預設 `2,3`） | 4 執行緒沒有更快，溫度多 12 °C |
| 閒置結束 | `PI5_QWEN_ASR_IDLE_EXIT_SEC`（預設 120） | 釋放模型記憶體 |

規則：

- 語系不綁定引擎。唯一的例外是引擎不支援那個語系（SenseVoice 只認得中／英／粵／日／韓）→ 那一場改用 Hailo Whisper，網頁會標出來。
- Qwen3-ASR 在 CPU 上跑、不用 NPU：輪流 NPU 模式下選它當即時稿，LLM 整場留在 NPU（錄完不必重新載入，錄音中可預先整理紀要）。
- 這台沒裝選的模型時，即時稿改用 Hailo Whisper、高精度稿改用 SenseVoice。
- 高精度稿選跟即時稿同一個 Qwen3-ASR 模型：整份沿用即時稿文字，不重新辨識。選不同引擎：錄完一片一片重新辨識。
- 高精度稿選 Whisper：只用 Hailo Whisper 即時稿的文字（錄完 NPU 要讓給 LLM，不重跑）；那一場即時稿不是 Whisper 就改用 SenseVoice。
- Qwen3-ASR、Whisper 沒有逐字時間，高精度稿把字平均分在切片裡再分句、分說話人（`refine_transcript.spread_tokens`）。

## 量測（2026-12-07，.229，2 執行緒綁 CPU 2、3，數位音檔整檔辨識）

| 測資 | 0.6B | 1.7B | 對照 |
|---|---|---|---|
| 中文 3 分 cer_num | 3.07% | 2.75% | SenseVoice 2.91%、Whisper-Medium 3.39%（.229 3 分 e2e） |
| 中文 10 分 cer_num | 2.67% | 2.01% | SenseVoice 3.4–3.6%、Whisper-Medium 5.0%（.228 分階段原始輸出，評分程式不完全相同） |
| 英文短會議 WER | 1.12% | 0.37% | Whisper-Medium 約 2.6% |
| 日文短會議 cer_num | 5.38% | 3.54% | Whisper-Medium 9.85% |
| 耗時／音檔長度 | 0.83–0.95 | 1.83–2.06 | |
| CPU 最高溫度 | 63 °C | 63 °C | 4 執行緒 73.6／75.7 °C |
| 記憶體（真正佔用＋模型檔對映） | 1.2＋1.5 GB | 2.9＋4.0 GB | 模型檔對映在記憶體不夠時可被系統回收 |

即時稿（照服務的切片 4–9.5 s，一片一片送 0.6B）：中文 3 分落後中位 7.4 s／最大 8.4 s、cer_num 2.91%；
中文 10 分落後中位 7.0 s／最大 8.8 s、不累積、cer_num 2.57%。內建 `--stream` 只有 0.17 倍即時（cer_num 8.24%），不用。

1.7B 比即時慢約 2 倍：當即時稿會越錄越落後（30 分鐘會議錄完約還要等 25 分鐘），適合當高精度稿。
