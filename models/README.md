# 🧠 模型說明 (Models)

聽記盒用到的模型、放在哪裡、怎麼安裝。各引擎的錯誤率與語系對應見 [專案 README](../README.md#二模型-models)。

> 2026-12-29 在 `raspi678` 實機查到的檔案與版本。

---

## 1. 模型清單

| 類型 | 模型 | 執行方式 | 大小 | 用途 |
|---|---|---|---|---|
| **語音辨識（預設）** | SenseVoice Small int8 | sherpa-onnx 2.0.1，CPU | 239 MB | 中、粵、英、日、韓 |
| **語音辨識** | `Qwen/Qwen3-ASR-0.6B` | antirez/qwen-asr `9246942`，CPU | 1.9 GB | 韓、法、西、葡、義、德、阿拉伯文的預設；其他語系可選 |
| **語音辨識** | `Qwen/Qwen3-ASR-1.7B` | 同上 | 4.7 GB | 較準、較慢，建議只用在高精度逐字稿 |
| **語音辨識** | Whisper-Medium HEF（10 秒視窗） | HailoRT 5.5.0，Hailo-10H NPU | 1.4 GB | 馬來文的預設；其他語系可選 |
| **語言模型** | `qwen3:4b`（Q4_0） | hailo-ollama，Hailo-10H NPU | 5.7 GB | 紀要、翻譯、潤稿 |
| 語言模型（備援） | `qwen2.5:3b-opt`（Q4_K_M） | Ollama 0.40.4，CPU | 1.9 GB | NPU 不能用時；潤稿的「修同音字與漏字」 |
| 語音辨識（備援） | faster-whisper small（int8） | CTranslate2 4.8.3，CPU | 約 460 MB | NPU 不能用時 |
| 語音偵測 | Silero VAD | sherpa-onnx，CPU | 0.6 MB | 判斷有沒有人講話 |
| 分說話人 | pyannote segmentation 3.0＋CAM++ | sherpa-onnx，CPU | 34 MB | 高精度逐字稿 |
| 錯字修正 | MacBERT4CSC（ONNX） | onnxruntime，CPU | 474 MB | 中文同音錯字 |

`qwen3:1.7b` 和 Whisper-Small HEF 是之前的預設，仍留在盒子上可以切回。

### 語音合成 (TTS)

盒子上沒有語音合成模型，朗讀用線上服務：先試 **gTTS**（Google），失敗再試 **Edge-TTS**（微軟，`zh-TW-HsiaoChenNeural`）。
程式最後還會試離線的 espeak-ng，但 `raspi678` 沒有安裝。要在熱點離線時也能朗讀，可以裝 `espeak-ng`（還沒在盒子上試過，聲音會比較機械）。

---

## 2. 安裝

| 模型 | 安裝腳本 | 放在哪裡 |
|---|---|---|
| SenseVoice、VAD、分說話人 | `tools/ci/setup_sherpa_models.sh` | `/home/pi/models/sherpa/` |
| MacBERT4CSC | `tools/ci/setup_csc_model.sh` | `/home/pi/models/macbert4csc/` |
| Qwen3-ASR | `tools/qwen_asr/setup_qwenasr.sh` | `/home/pi/qwen-asr/` |
| Whisper-Medium、`qwen3:4b` | `tools/hailo550/fetch_hefs.sh` | Whisper 在 `/home/pi/models/hailo10h-550/`；`qwen3:4b` 由 hailo-ollama 管理 |
| faster-whisper、`qwen2.5:3b-opt` | `models/setup_models.sh` | 各自的預設快取目錄 |

HEF 模型檔、HailoRT、驅動、韌體要用同一個版號（現在是 5.5.0）。

### 修改 CPU 備援模型的設定

改 `models/Modelfile.qwen2.5-3b-opt` 裡的溫度或提示詞，再重建：

```bash
ollama create qwen2.5:3b-opt -f models/Modelfile.qwen2.5-3b-opt
```

---

## 3. Manifests

`models/manifests/` 是早期評估過的 CPU 模型（Ollama 格式）的描述檔，留作紀錄。NPU 和語音辨識的模型不在這裡。
