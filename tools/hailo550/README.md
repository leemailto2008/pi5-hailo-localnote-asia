# HailoRT 5.5.0 升級與 Qwen3-4B 評估（.228，2026-12-01 起）

Andrew 12-01：「全力做 Qwen3-4B」「早晚都是要上到最新的」。Qwen3-4B 的 Hailo HEF 要 HailoRT／驅動／韌體／hailo-ollama 都是 5.5.0。

## 現況（.228 實查）
- 5.3.0：`hailort`、`hailort-pcie-driver`（DKMS `hailo1x_pci/5.3.0`，套件內附 6.15+ 核心修補）、`hailo-gen-ai-model-zoo`（hailo-ollama 0.5.1）、
  pip `hailort 5.3.0`（/usr/local/lib/python3.13/dist-packages）。原安裝檔在 `/home/pi/hailo530_pkgs/`。
- Raspberry Pi apt 最新只到 5.1.1；5.5.0 套件只在 Developer Zone（要登入）→ 從 GitHub 原始碼編譯。

## 做法：5.5.0 裝在旁邊，切換靠設定，不覆蓋 5.3.0
| 元件 | 5.5.0 放哪 | 退回 5.3.0 |
|---|---|---|
| libhailort、hailortcli、hailo-ollama | `/opt/hailo-550`（RPATH 指自己的 lib；SONAME 帶版號，不會撞 /usr/lib 的 5.3.0） | 拿掉 drop-in |
| Python `hailo_platform` | `/opt/hailo-550/python`，網頁服務 drop-in 設 PYTHONPATH | 拿掉 drop-in |
| 韌體 | `/lib/firmware/updates/hailo/hailo10h`（核心先找 updates；5.5.0 檔名涵蓋 5.3.0 全部檔名，不會混用） | 刪這個資料夾 |
| 驅動 | DKMS `hailo1x_pci/5.5.0`（`AUTOINSTALL=no`） | `dkms install 5.3.0` |
| Whisper HEF | `/home/pi/models/hailo10h-550/Whisper-Small.hef`（`PI5_WHISPER_HEF`） | 拿掉 drop-in |
| LLM | hailo-ollama 5.5.0 自己 pull（`qwen3:1.7b`、`qwen3:4b`）；網頁服務用 `PI5_HAILO_MODEL` 選 | 拿掉 drop-in |

切換：`bash switch.sh 550 [qwen3:1.7b]` → `sudo reboot` → `bash verify.sh 550`。退回：`bash switch.sh 530` → reboot → `verify.sh 530`。

## 檔案
- `build_on_pi.sh`：編譯與準備（apt 只加 libssl-dev、dkms、ninja-build）。不切換。
- `switch.sh`、`verify.sh`：見上。
- `cmp_llm.py`、`run_cmp.sh`：Hailo 上 1.7B 對 4B，紀要與翻譯，同 PC 初篩的輸入（`.cc_scratch/hailo550/cmpdata/`）。
  跑的時候停網頁服務（只量 LLM），每個模型前重啟 hailo-ollama。
- 只換模型（已在 5.5.0，不重開機）：`bash switch.sh model <模型> [重置門檻 MB] [錄音中模型]`。4B 一定要給門檻（7000）。
  選項 B（錄音中 1.7B 跑即時翻譯、錄音後 4B 出紀要）：`switch.sh model qwen3:4b 7000 qwen3:1.7b`（`PI5_HAILO_MODEL_LIVE`，7a19018）；
  回到只用 4B：`switch.sh model qwen3:4b 7000`。
  換模型的做法 (2fda047)：錄音開始直接要 hailo-ollama 換 1.7B (失敗才重置)；錄音結束**一律先重置群組** (重啟 hailo-ollama、
  暫停 STT 子行程) 再載 4B (約 74 s)，紀要等它載完 (最多 180 s)。12-02 直接換 1.7B→4B 兩次都在載入途中
  HAILO_COMMUNICATION_CLOSED，之後 hailo-ollama 每個請求都回「LLM not loaded」(連 1.7B 也是)，重啟 hailo-ollama 才好。
- 自救 (18aee10)：Hailo 回 500「LLM not loaded」→ 背景重置群組並載回目前的模型，`PI5_NPU_HEAL_MIN_INTERVAL` (預設 300 s) 內最多一次。
- Whisper-Medium：只有獨占 NPU (`EXCLUSIVE=1 whisper_ab.sh`) 載得起來；共用群組載入 HAILO_COMMUNICATION_CLOSED。
- 輪流模式 (12-02 Andrew「先輪流用 NPU，web 上標清是哪一種」)：`bash switch.sh npu alt` → hailo-ollama 的 `10-shared-vdevice.conf` 改名 `.off`
  (不加入群組)、`PI5_WHISPER_HEF=Whisper-Medium`、拿掉 `PI5_HAILO_MODEL_LIVE`，重啟 hailo-ollama 與網頁服務 (不重開機)。網頁服務自動判成獨占模式：
  錄音中 Medium 獨占 NPU (載入約 20 s)、不即時翻譯、不預先整理；錄完送 LLM 前放開 Whisper、載入 4B (約 70 s，keep_alive 0 用完即卸)。
  網頁設定區「🧠 NPU 模型」顯示 `Whisper-Medium ↔ qwen3:4b（輪流使用 NPU）`，紀要下方顯示紀要模型。退回：`bash switch.sh npu shared`。
  e3147ff 起 LLM 用完留 30 分 (`PI5_HAILO_KEEP_ALIVE=1800`)，錄音開始才重啟 hailo-ollama 卸掉 (卸的時候擋住 STT)；f46550b 起語系固定＋SenseVoice
  的會議不卸 (錄完直接寫紀要，省約 70 s)；4ad591d 起輪流模式啟動不預熱 LLM。af3d8e5：Medium 超過 7 s 的切片切兩半辨識
  (HailoRT Speech2Text 每 10 s 窗只解一輪，長切片結尾掉字；`PI5_WHISPER_SPLIT_SEC` 可改，0 = 不切)。.228、.229 12-02 都在輪流模式。
- 夜間數位 e2e（不出聲）：`night_run.sh <deploy dir> <分鐘> <結果名>`（語系暫設 auto、跑完還原）；`night_fix.sh`／`night_b.sh`
  ＝部署＋重跑／選項 B 實測（trap 一定回復設定）。都用 `setsid nohup` 啟動、完成訊號 grep 錨定行首。
- `whisper_ab.py`／`whisper_ab.sh`：Whisper HEF 離線比較（Small vs Medium，en_short／en_long／中文 5 分，WER／cer_num／每片耗時）。
  要用 5.5.0 的 Python 綁定（`PYTHONPATH=/opt/hailo-550/python`，系統 python3 是 5.3.0）；跑時停 hailo-ollama（Medium 1.4 GB 和 4B 放不下），
  trap 一定開回來並預熱原本的模型。

## 下載來源（都已在 PC 核對 sha256）
- HEF：`https://dev-public.hailo.ai/v5.5.0/blob/<名稱>.hef`＋`.sha256`（Qwen3-4B 5,656,354,387 B、Qwen3-1.7B 2,955,754,430 B、
  Whisper-Small 408,181,074 B、Gemma4-E2B 3,340,631,699 B）。
- 韌體：`https://hailo-hailort.s3.eu-west-2.amazonaws.com/Hailo10H/5.5.0/FW/hailo10h_fw.tar.gz`（37,899,283 B）。
- 原始碼：github.com/hailo-ai/{hailort, hailort-drivers, hailo_model_zoo_genai} tag v5.5.0。

## 驗收順序
1. 5.3.0 基準：`run_cmp.sh` 只跑 1.7B（同硬體同測資，和 5.5.0 的 1.7B 比）。
2. 切 5.5.0、1.7B：verify、數位 10 分 SenseVoice／Whisper 分階段 CER、紀要時間、即時翻譯延遲 —— 不能比 5.3.0 差。
3. 4B：載入時間、首字延遲、tok/s、與 Whisper 共用 NPU、`run_cmp.sh` 品質、10 分 e2e 紀要時間與即時翻譯延遲。
4. 決定用法（例如 4B 做紀要、1.7B 做即時翻譯），寫進程式前先問 Andrew。
