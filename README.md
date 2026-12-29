# 🎙️ Pi 5 Local Note：樹莓派 5 離線會議聽記盒

[![Hardware](https://img.shields.io/badge/Hardware-Raspberry%20Pi%205%208GB%20%7C%2016GB-red.svg)](https://www.raspberrypi.com/)
[![NPU](https://img.shields.io/badge/NPU-Hailo--10H%2040%20TOPS-success.svg)](https://hailo.ai/)
[![OS](https://img.shields.io/badge/OS-Debian%2013.7%20Trixie%20%7C%20kernel%206.18.50-blue.svg)](https://www.debian.org/)
[![HailoRT](https://img.shields.io/badge/HailoRT-5.5.0-orange.svg)](https://hailo.ai/developer-zone/)
[![STT](https://img.shields.io/badge/STT-SenseVoice%20%7C%20Qwen3--ASR%20%7C%20Whisper--Medium-orange.svg)](#二模型-models)
[![LLM](https://img.shields.io/badge/LLM-qwen3%3A4b%20on%20Hailo--10H-purple.svg)](#二模型-models)
[![TTS](https://img.shields.io/badge/TTS-gTTS%20%7C%20Edge--TTS-green.svg)](#二模型-models)

用藍牙耳麥或 USB 麥克風錄會議，錄音中就出逐字稿，錄完自動寫出摘要、待辦、決議。語音辨識和紀要都在盒子上跑，不送雲端；手機開網頁就能操作。

會把內容送到外面的只有兩個：朗讀（要念的文字送到 Google 或微軟）和選用的 Telegram 助理。另外服務啟動時會連 huggingface.co 查 Whisper 模型有沒有新版，不送錄音和文字，沒有網路也能照常啟動。

> 本頁內容以 2026-12-29 `raspi678` 實機查到的版本與設定為準（程式 `4e16df5`）。

---

## 一、架構 (Architecture)

```mermaid
graph TD
    MIC["🎧 藍牙耳麥 mSBC 16 kHz／USB 麥克風"] -->|PipeWire → ffmpeg 80–7600 Hz| CAP["🎙️ RAM 磁碟 /dev/shm/audio_cache<br/>母帶 Opus .ogg"]
    CAP -->|"在停頓處切片（每片約 3～9.5 秒）"| STT{"語音辨識 (STT)<br/>四種引擎可選"}
    STT -->|預設| SV["SenseVoice Small（CPU）"]
    STT --> QW["Qwen3-ASR 0.6B／1.7B（CPU）"]
    STT --> WH["Whisper-Medium（Hailo-10H NPU）"]
    SV & QW & WH --> FIX["文字整理：會議詞彙、繁體用字、標點、數字寫法"]
    FIX --> LLM["🧠 qwen3:4b（Hailo-10H NPU）<br/>紀要、翻譯、潤稿"]
    FIX --> REF["📄 高精度逐字稿（錄完再做，可關閉）<br/>重新辨識＋分說話人"]
    FIX & LLM & REF -->|WebSocket| WEB["📱 手機／電腦網頁"]
    WEB -->|按「念出來」| TTS["🔊 gTTS → Edge-TTS（要上網）"]
    KEY["🔘 GPIO 按鍵與 LED"] --> CAP
```

**NPU 輪流使用 (alternate)**：Whisper-Medium 和 qwen3:4b 不能同時載入 Hailo-10H，所以輪流使用。

- 即時稿用 SenseVoice 或 Qwen3-ASR（都在 CPU 跑）時，LLM 整場留在 NPU，中文會議錄音中就能先整理紀要。
- 即時稿選 Whisper，或語系「自動偵測」時要比對是不是外語，NPU 才讓給 Whisper；錄完要重新載入 LLM，約多 70 秒。

---

## 二、模型 (Models)

### 語音辨識 (STT)

即時逐字稿和高精度逐字稿可以各選一種引擎，也可以各選語系。

| 引擎 | 模型 | 跑在哪裡 | 支援語系 | 說明 |
|---|---|---|---|---|
| **SenseVoice（預設）** | SenseVoice Small int8（sherpa-onnx） | CPU，2 執行緒 | 中、粵、英、日、韓 | 出字最快 |
| **Qwen3-ASR-0.6B** | `Qwen/Qwen3-ASR-0.6B`（antirez/qwen-asr，純 C） | CPU，2 執行緒 | 網頁上的全部語系 | 耗時約音檔長的 0.8～0.95 倍，跟得上即時 |
| **Qwen3-ASR-1.7B** | `Qwen/Qwen3-ASR-1.7B` | CPU，2 執行緒 | 同上 | 較準；耗時約音檔長的 1.9 倍，建議只用在高精度逐字稿 |
| **Whisper-Medium** | `Whisper-Medium.hef`（10 秒視窗） | Hailo-10H NPU | 網頁上的全部語系 | 不吃 CPU；藍牙、USB 收音時錯字較多 |

選 SenseVoice 時，盒子會依語系自動換成量出來較好的引擎：

| 語系 | 指標 | 實際使用的引擎 | 音檔直接輸入 | 藍牙耳麥 | USB 麥克風（有線） |
|---|---|---|---|---|---|
| 中文 | CER | SenseVoice | 1.6% | 2.6% | 2.9% |
| 英文 | WER | SenseVoice | 0.4% | 0.2% | 0.8% |
| 日文 | CER | SenseVoice | 2.6% | 2.9% | 3.1% |
| 粵語（會議／口語） | CER | SenseVoice | 8.8%／6.0% | 9.7%／7.4% | 10.9%／6.4% |
| 韓文 | CER | Qwen3-ASR-0.6B | 3.2% | 4.6% | 4.0% |
| 法文 | WER | Qwen3-ASR-0.6B | 5.2% | 4.9% | 5.2% |
| 西班牙文 | WER | Qwen3-ASR-0.6B | 2.1% | 4.8% | 3.1% |
| 葡萄牙文 | WER | Qwen3-ASR-0.6B | 7.7% | 7.0% | 8.0% |
| 義大利文 | WER | Qwen3-ASR-0.6B | 1.5% | 3.7% | 1.8% |
| 德文 | WER | Qwen3-ASR-0.6B | 2.3% | 2.6% | 4.9% |
| 馬來文 | WER | Whisper-Medium | 6.1% | 7.9% | 11.3% |
| 阿拉伯文 | WER | Qwen3-ASR-0.6B | 11.4% | 14.4% | 17.5% |

- CER 是錯字率，WER 是錯詞率，越低越好；數字寫法已統一。
- 測資：每種語言一份 2～4 分鐘的合成語音會議，語系手動指定（2026-12-17～29）。真人會議會比較差，尤其是多人搶話、離麥克風遠的時候。
- 音檔直接輸入：程式直接讀原始音檔，不經過喇叭和麥克風，只看模型本身。每格 1 場。
- 藍牙、USB：同一份音檔用喇叭播出來再收音。取 2～3 場的中位數，葡、義、德文的藍牙各 1 場。
- 差 1 個百分點以內，不一定是真的有差別。四種引擎的完整比較見 [模型說明](models/README.md#2-各引擎的錯誤率)。
- 知道會議講什麼語言時，錄音前先選好語系會比「自動偵測」準。30 秒左右的外語短錄音用自動偵測，可能出現亂碼。

### 大語言模型 (LLM)

| 模型 | 跑在哪裡 | 用途 |
|---|---|---|
| **`qwen3:4b`**（Q4_0，5.7 GB） | Hailo-10H NPU，hailo-ollama `127.0.0.1:11435` | 紀要、翻譯、潤稿 |
| `qwen2.5:3b-opt`（Q4_K_M，1.9 GB） | CPU，Ollama `127.0.0.1:11434` | NPU 不能用時的備援；潤稿的「修同音字與漏字」 |

中文 10 分鐘的會議，錄完到紀要寫好約 75～90 秒。

### 語音合成 (TTS)

用在網頁的「在耳麥念出來」。要念的文字會送到 Google 或微軟，照順序試，前一個失敗才用下一個：

| 順序 | 引擎 | 要不要上網 | 說明 |
|---|---|---|---|
| 1 | **gTTS**（Google 翻譯語音） | 要 | 台灣中文 `zh-tw`、英文 `en` |
| 2 | **Edge-TTS**（微軟神經語音） | 要 | 預設 `zh-TW-HsiaoChenNeural` |
| 3 | espeak-ng | 不用 | 程式有支援，但 `raspi678` 沒有安裝，所以熱點離線時目前不能朗讀 |

### 其他模型

| 模型 | 用途 |
|---|---|
| Silero VAD | 判斷有沒有人講話，沒有就不送辨識 |
| pyannote segmentation 3.0＋CAM++（3D-Speaker） | 高精度逐字稿分說話人 |
| MacBERT4CSC（`shibing624/macbert4csc-base-chinese`，ONNX） | 中文同音錯字修正 |
| faster-whisper small（int8，CPU） | NPU 不能用時的備援 |

---

## 三、功能 (Features)

**錄音與逐字稿**
- 藍牙耳麥或 USB 麥克風；可設定錄音長度，也可以提前結束。
- 錄音中即時逐字稿；錄完可再做高精度逐字稿並分說話人（可關閉）。
- 會議詞彙：先填人名、公司、產品名，同音的錯字會換成正確寫法。
- 錄音母帶可播放、選一段重新轉錄、另存。

**紀要與翻譯**
- 自動產生摘要、待辦（負責人、期限）、決議；可以重新整理、另存。
- 錄音中翻譯：逐字稿出字後逐段翻成中文或英文，比講話晚十幾秒到幾分鐘。
- 錄完可把紀要和逐字稿整份翻成中文或英文。

**多人與手機**
- 多人可同時開網頁看同一場會議，會顯示是誰開始錄的。
- 盒子可自己開 Wi-Fi 熱點，沒有網路也能錄音、出紀要（見 [`hotspot.md`](hotspot.md)）。
- 網頁可直接回報問題 (Issue)，並附上那場的紀錄。

**設計上的限制**
- 錄音只寫在記憶體 (RAM disk)，不磨損記憶卡；盒子重開機後錄音不會留著，要保留請先另存。
- 錄音中不查藍牙訊號、不跑其他重工作，避免藍牙掉音。

---

## 四、版本 (Versions)

2026-12-29 在 `raspi678` 上查到的版本。

| 類別 | 元件 | 版本 |
|---|---|---|
| 硬體 | Raspberry Pi 5 | 8 GB、16 GB 各一台 |
| | Hailo-10H（PCIe Gen3 x1，8 GB 記憶體） | 韌體 5.5.0 |
| | 開機韌體 (bootloader EEPROM) | 2026-09-25（rpi-eeprom 28.34-1） |
| 作業系統 | Debian 13 Trixie | 13.7，kernel 6.18.50 |
| Hailo | HailoRT、驅動、hailo-ollama、Python 套件 | 5.5.0，裝在 `/opt/hailo-550`（原本的 5.3.0 套件還留著，可以切回） |
| 語音辨識 | sherpa-onnx | 2.0.1 |
| | antirez/qwen-asr | `9246942`（2026-09-30） |
| | faster-whisper／CTranslate2 | 1.2.1／4.8.3 |
| LLM（CPU） | Ollama | 0.40.4 |
| 語音合成 | gTTS／edge-tts | 2.5.4／7.3.1 |
| 音訊 | PipeWire／WirePlumber | 1.6.9／0.5.12 |
| | BlueZ／FFmpeg | 5.82／7.1.5 |
| Python | CPython | 3.13.5 |
| | fastapi／starlette／uvicorn | 0.115.11／0.46.2／0.32.0 |
| | websockets／httpx／requests／pydantic | 17.2／0.28.1／2.34.2／2.10.6 |
| | numpy／onnxruntime／av／tokenizers | 2.5.4／1.31.0／19.0.1／0.23.3 |
| | OpenCC／cn2an／jieba／pypinyin | 1.1.9／0.5.24／0.42.1／0.55.0 |

HailoRT、驅動、韌體、模型檔 (HEF) 要用同一個版號，請一起升級。升級與切換的做法見 [`tools/hailo550/README.md`](tools/hailo550/README.md)。

---

## 五、安裝與啟動 (Setup)

以下都在 Pi 上執行。先準備好這幾項：

- 系統套件：`ffmpeg`、`pipewire`、`wireplumber`、`bluez`、[Ollama](https://ollama.com/)。
- Python 套件：照上表的版本安裝。根目錄的 `requirements.txt` 只有基本工具，不是完整清單。
- Hailo：照 [`tools/hailo550/README.md`](tools/hailo550/README.md) 編譯 5.5.0、下載模型檔，切換後重開機。

```bash
# 1. SenseVoice、VAD、分說話人（約 275 MB）
bash tools/ci/setup_sherpa_models.sh

# 2. 中文同音錯字修正 MacBERT4CSC（約 474 MB）
bash tools/ci/setup_csc_model.sh

# 3. Qwen3-ASR：small＝0.6B（1.8 GB）、large＝1.7B（4.4 GB）。兩個檔要先放在 /home/pi
cp tools/qwen_asr/setup_qwenasr.sh tools/qwen_asr/qwen_asr_serve.c /home/pi/
MODELS="small large" bash /home/pi/setup_qwenasr.sh

# 4. CPU 備援模型（也會下載選用的 qwen2.5-coder:7b，4.4 GB）
bash models/setup_models.sh

# 5. 第一次安裝才要：建好程式目錄、設定開機自動啟動
mkdir -p /home/pi/code_dispatcher/static /home/pi/code_dispatcher/hailo_whisper
cp -r telegram_agent /home/pi/          # 網頁服務會用到裡面的設定與藍牙管理
sudo cp code_dispatcher/pi5-dispatcher-api.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable pi5-dispatcher-api.service

# 6. 部署程式並重啟服務（檢查失敗會自動退回舊版）；之後更新程式也只要這一步
bash tools/ci/deploy_on_pi.sh

# 7. NPU 改用 qwen3:4b（7000＝NPU 記憶體重置門檻 MB），並和 Whisper-Medium 輪流
bash tools/hailo550/switch.sh model qwen3:4b 7000
bash tools/hailo550/switch.sh npu alt
```

- 這份步驟是照現有兩台的設定整理的，還沒在全新的 Pi 上從頭跑過。
- 沒裝的引擎會在網頁選單顯示「這台沒裝」，選了會自動改用別的引擎。
- 服務名稱是 `pi5-dispatcher-api.service`，用 port 80。瀏覽器開 `http://<樹莓派 IP>/`，熱點模式開 `http://10.20.0.1/`。

---

## 六、目錄 (Directory)

```
├── code_dispatcher/      # 後端與網頁
│   ├── main.py           #   API 與服務入口
│   ├── ui.html           #   網頁
│   ├── voice_pipeline.py #   錄音、切片、語音辨識、TTS
│   ├── meeting_minutes.py#   會議流程與紀要
│   ├── refine_transcript.py # 高精度逐字稿、分說話人
│   ├── transcript_polish.py # 會議詞彙、同音字修正
│   ├── transcript_translate.py # 翻譯
│   ├── asr_language.py   #   語系與引擎的對應
│   ├── sv_worker.py／qwen_worker.py／stt_worker.py # 三種辨識引擎的子行程
│   └── llm_backend.py／npu_share.py # LLM 後端、NPU 輪流
├── hailo_whisper/        # Whisper 在 Hailo-10H 上的辨識引擎
├── tools/                # 安裝、部署、測試與評分工具
│   ├── ci/  e2e/  hailo550/  qwen_asr/
├── tests/                # pytest 測試
├── deploy/               # systemd、WirePlumber、Wi-Fi 自動恢復設定
├── gpio_driver/          # 5 個按鍵與 5 顆 LED
├── telegram_agent/       # Telegram 語音助理（選用）
├── models/               # CPU 備援模型的設定
└── claude_context/       # 開發紀錄與目前狀態
```

更多文件：[模型說明](models/README.md)、[Qwen3-ASR](tools/qwen_asr/README.md)、[HailoRT 5.5.0](tools/hailo550/README.md)、[端到端測試](tools/e2e/README.md)、[熱點](hotspot.md)、[按鍵與 LED](gpio_driver/README.md)。
[`ARCHITECTURE_AND_DATAPATH.md`](ARCHITECTURE_AND_DATAPATH.md) 是 2026-10-19 的早期設計文件，裡面的模型和現在不同。
