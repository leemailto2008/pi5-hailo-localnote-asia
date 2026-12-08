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
| 語音語系 | 網頁「📝 即時逐字稿」那一列左邊的選單／`POST /api/config/asr_language` | 這場錄音的語系 (指定或自動)，下一場錄音生效 |
| 高精度稿語系 | 網頁「📄 高精度逐字稿」那一列左邊的選單／`POST /api/config/refine_asr {"language": …}` | `follow` (預設，同即時稿＝照錄音時的語系) 或另外指定；`PI5_REFINE_ASR_LANGUAGE` 可覆寫 |
| 安裝位置 | `PI5_QWEN_ASR_DIR`（預設 `/home/pi/qwen-asr`） | |
| 執行緒／CPU | `PI5_QWEN_ASR_THREADS`（預設 2）、`PI5_QWEN_ASR_CPUS`（預設 `2,3`） | 4 執行緒沒有更快，溫度多 12 °C |
| 閒置結束 | `PI5_QWEN_ASR_IDLE_EXIT_SEC`（預設 120） | 釋放模型記憶體 |

規則：

- 語系不綁定引擎。唯一的例外是引擎不支援那個語系（SenseVoice 只認得中／英／粵／日／韓）→ 那一場改用 Hailo Whisper，網頁會標出來。
- Qwen3-ASR 在 CPU 上跑、不用 NPU：輪流 NPU 模式下選它當即時稿，LLM 整場留在 NPU（錄完不必重新載入，錄音中可預先整理紀要）。
- 這台沒裝選的模型時，即時稿改用 Hailo Whisper、高精度稿改用 SenseVoice。
- 高精度稿選跟即時稿同一個 Qwen3-ASR 模型：整份沿用即時稿文字，不重新辨識。選不同引擎：錄完一片一片重新辨識。
- 高精度稿選 Whisper：只用 Hailo Whisper 即時稿的文字（錄完 NPU 要讓給 LLM，不重跑）；那一場即時稿不是 Whisper 就改用 SenseVoice。
- Qwen3-ASR、Whisper 沒有逐字時間：SenseVoice 認得的語系（自動／中／粵／英／日／韓）照常用 SenseVoice 辨識一次（即時稿是 SenseVoice 就沿用），
  只借它的逐字時間（`refine_transcript.retime_tokens`：兩份文字統一成簡體後逐字比對，同音字一對一）；其他語系字平均分在切片裡（`spread_tokens`）。
  平均分時分句、分說話人會切錯（「第一個｜議題是供應商」「十｜二月三日」→ 102 月 3 日）。
- 高精度稿另外指定的語系跟錄音時不同：即時稿的辨識結果不沿用，從母帶重新辨識（選 Whisper 時改用 SenseVoice）。
- 模型檔要完整才算可用（safetensors 大小對得上檔頭、分片到齊）；下載到一半選單顯示「這台沒裝」。
- 指定語言時 Qwen3-ASR 對沒人講話的片會硬吐一句（中文「嗯。」）；Silero VAD 找不到語音的片改用自動偵測送（`qwen_worker.no_speech`）。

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

## 正式流程 e2e（2026-12-07，中文 3 分數位直送，輪流 NPU 模式）

| 盒子 | 即時稿 | 即時稿 cer_num | 首字／尾端等 | 高精度稿 | 高精度稿原稿 cer_num | 錄音中 CPU 最高 |
|---|---|---|---|---|---|---|
| .228（24 個會議詞彙） | 0.6B | 1.29% | 5.6／6.8 s | 0.6B 沿用即時稿（借時間 20 s） | 3.07%（修正後 2.75%） | 62–63 °C |
| .228 | SenseVoice | 1.62% | 0.4／0.6 s | 0.6B 重新辨識 175 s | — | 54 °C |
| .228 | Whisper-Medium | 3.39% | 9.5／3.5 s | Whisper 即時稿文字 | 4.68%（平均分時） | 52 °C |
| .229（沒有會議詞彙） | 0.6B | 1.62% | 5.3／6.6 s | 0.6B 沿用即時稿 | 2.91%（25 行全斷在句末） | 67 °C |
| .229 | SenseVoice | 2.26% | — | 1.7B 重新辨識 411 s | 2.42% | 68 °C |
| .229 | 1.7B | 1.62% | 14.1／232 s | 1.7B 沿用即時稿 | — | 68 °C |

英文 en_short（語系自動，.228）：即時稿 0.6B cer_num 0.35%；數字寫成英文字（thirty seats、six percent），當時事實比對只有 0.74。12-08 查明是評分沒認英文數字寫法（5 個沒抓到的都聽對），`scoring.fact_hits` 改成也比英文數字統一後的版本，重算 1.0（SenseVoice 寫阿拉伯數字，本來就 1.0）。
記憶體尖峰：0.6B 2.3–2.6 GB、1.7B 4.3 GB（整台，含服務）。全部場次沒有降頻、EXT5V 最低 5.02 V。
長會議、藍牙、8 GB（12-07 晚 .228，`night1207.sh`，全程沒有降頻、EXT5V 最低 4.99 V、CPU 最高 68.6 °C）：

| 場次 | 結果 |
|---|---|
| 數位 30 分，即時稿 0.6B | 即時稿 cer_num 1.19%、276／276 片、尾端等 9.3 s（沒有累積落後）；錄音中預先整理 5 段 → 紀要 133 s（Whisper-Medium 即時稿時單路 740 s、兩路 282–341 s）；高精度稿沿用＋借時間 156 s，修正後 1.82%；CPU 最高 64.5 °C |
| 藍牙 10 分（GS3 喇叭 → 耳麥，mSBC），即時稿 0.6B | 封包到達 99.9%、補靜音 0.86 s、decode failed 0（跟 SenseVoice 時一樣）；即時稿 1.46%；分階段 S0 3.68%／S3 1.46%（藍牙 SenseVoice S0 3.9%、Whisper-Medium 約 8%） |
| 即時稿 SenseVoice、高精度稿 1.7B，8 GB | 重新辨識 482 s（3 分音檔），修正後 1.78%；可用記憶體最低 4.0 GB、swap 最高 253 MB |
| 輪流模式即時翻譯（即時稿 0.6B，qwen3:4b 翻；預設關） | 兩個方向都翻得比講話慢、越錄越落後，沒翻完的錄完才補齊；紀要不受影響。12-08 英→中（en_long 5.6 分，9591328，開錄前 4B 已在 NPU 上）：逐段落後 17 s → 152 s 一路變大，錄音結束時 28 段翻完 16 段（落後 p50 83 s／p90 140 s），錄完 5 分鐘內 32 段全部翻完、保留原文 0 段，紀要 120 s。同一場在 9591328 之前（數字寫成字就送模型）：23 段保留原文 7 段，另多一次開頭 68 s 的模型重載（量測腳本造成）。4B 一段 16–21 s、3–4 段一批 51–56 s（約 43 s 的語音）。中→英（12-07，3 分）：逐段落後 12 → 77 s，16 段翻完 9 段。英文 2 分紀要 111 s（不翻 108 s）。**12-07 寫的「英→中 p50 347 s、紀要慢 52 s」作廢**：前一場紀要後續翻尾端的請求占著 LLM 210 s，那場的翻譯與紀要請求都排在後面。要跟得上用共用 NPU 模式（qwen3:1.7b，中文 30 分 p50 12–26 s）。連續兩場的限制：下一場開錄時，上一場紀要後補翻尾端的那一批不會中斷，最多占 LLM 180 s（`LIVE_TR_TAIL_MAX_S`）才取消，下一場的即時翻譯、錄音中預先整理、短會議的紀要會排在後面（4B 一批很久；1.7B 一批 22–30 s 影響小） |
