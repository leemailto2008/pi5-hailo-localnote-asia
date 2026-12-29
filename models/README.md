# 🧠 模型說明 (Models)

聽記盒用到的模型、放在哪裡、怎麼安裝。語系和引擎的對應見 [專案 README](../README.md#二模型-models)。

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

## 2. 各引擎的錯誤率

每格是「音檔直接輸入／藍牙耳麥／USB 麥克風（有線）」，單位 %，越低越好。中、日、韓、粵是錯字率 (CER)，其他是錯詞率 (WER)。粗體是選 SenseVoice（預設）時實際使用的引擎。

| 語系 | SenseVoice | Qwen3-ASR-0.6B | Qwen3-ASR-1.7B | Whisper-Medium |
|---|---|---|---|---|
| 中文 | **1.6／2.6／2.9** | 1.3／1.9／2.4 | 1.1／1.0／2.8 | 3.4／7.4／7.8 |
| 英文 | **0.4／0.2／0.8** | 0.0／0.4／0.4 | 0.0／0.0／0.0 | 0.4／1.1／1.1 |
| 日文 | **2.6／2.9／3.1** | 4.8／5.9／5.5 | 1.2／2.2／3.4 | 7.2／12.2／7.6 |
| 粵語（會議） | **8.8／9.7／10.9** | 7.2／11.5／12.0 | 4.4／6.6／9.2 | 12.3／18.3／21.6 |
| 粵語（口語） | **6.0／7.4／6.4** | 7.2／6.3／7.5 | 4.3／4.5／5.5 | 32.5／41.2／41.1 |
| 韓文 | 5.1／5.6／8.7 | **3.2／4.6／4.0** | 0.9／2.1／2.6 | 2.5／4.2／5.1 |
| 法文 | 不支援 | **5.2／4.9／5.2** | 4.5／4.9／4.2 | 8.0／14.6／12.2 |
| 西班牙文 | 不支援 | **2.1／4.8／3.1** | 2.1／2.1／2.1 | 2.4／5.2／3.5 |
| 葡萄牙文 | 不支援 | **7.7／7.0／8.0** | 3.3／8.7／7.7 | 6.4／5.7／8.4 |
| 義大利文 | 不支援 | **1.5／3.7／1.8** | 1.1／2.2／1.8 | 6.3／6.6／4.6 |
| 德文 | 不支援 | **2.3／2.6／4.9** | 0.4／1.1／2.3 | 9.8／8.3／6.0 |
| 馬來文 | 不支援 | 10.1／8.1／9.3 | 4.8／6.1／6.1 | **6.1／7.9／11.3** |
| 阿拉伯文 | 不支援 | **11.4／14.4／17.5** | 4.8／7.4／7.0 | 14.4／25.8／23.1 |

- 量法和測資見 [專案 README](../README.md#二模型-models)；Qwen3-ASR-1.7B 和音檔直接輸入每格 1 場。
- Qwen3-ASR-1.7B 多數語系最準，但太慢：2～4 分鐘的錄音，錄完還要等約 5 分鐘。所以只建議用在高精度逐字稿。
- Whisper-Medium 的粵語會寫成國語書面字（我哋→我們），錯字率因此偏高，內容大致聽對。
- 用藍牙或 USB 收音時，SenseVoice 和兩種 Qwen3-ASR 平均只比音檔直接輸入多錯約 0.7～1.7 個百分點，Whisper-Medium 多錯約 3～4 個百分點。

---

## 3. 安裝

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

## 4. Manifests

`models/manifests/` 是早期評估過的 CPU 模型（Ollama 格式）的描述檔，留作紀錄。NPU 和語音辨識的模型不在這裡。
