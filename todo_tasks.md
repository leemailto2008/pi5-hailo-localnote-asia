# 🚀 樹莓派 5 邊緣 AI 與語音網關改良藍圖 (Pi 5 Edge AI Arena Improvement Roadmap)

> **版本 (Version):** 1.3.0  
> **系統架構 (Architecture):** Raspberry Pi 5 (8GB) | Debian 13 Bookworm/Trixie | PipeWire Bluetooth mSBC | faster-whisper (Small, int8) | Hailo-8 NPU (26 TOPS) | Ollama Qwen 3B | FastAPI  
> **最後更新 (Last Updated):** 2026-12-04（「〇、目前優先事項」加 12-04 現況；舊的 11-20～11-27 內容留在下面當歷史）  

本清單依據系統架構深度、可維護性 (Maintainability)、使用者體驗與極致效能，規劃 30 個具體、結構化且可落地的改良任務。

---

## 〇、目前優先事項（2026-11-20 14:25 更新；細節與量測見 `claude_context/BIG_CHANGE_STATUS.md` #58、#59）

### 12-04 現況（localnote@pc；細節 `.cc_scratch/hailo550/RESULTS.md`、`.cc_scratch/loop/DAILY_20261204.md`）
- **主線**（Andrew 12-02）：.228 輪流 NPU 模式——錄音中 Whisper-Medium 獨占 NPU 出即時稿、錄完載 qwen3:4b 寫紀要；網頁標明引擎。
  錄音中不做即時翻譯、不量 1.7B，之後要做也用 4B（Andrew 12-04）。
- **版本**：.228＝06faabe（tools 0df6d54＋47e0778）；.229＝06faabe（12-04 10:18 更新，Andrew 同意）。
- **量測基準**（12-04 08:36 分階段報告）：中文數位 SenseVoice S3 1.26%／Medium S3 1.56%（CER）；藍牙 SenseVoice 1.56%／Medium 4.28%。
  英文 en_long Medium：WER 原始 5.65%、數字寫法統一後 0.70%（同事量的是 Whisper-Medium 英文即時稿，兩個都報；`tools/e2e/en_wer.py`）。
  FLEURS en 10.88–11.10%（論文 Medium 4.4%；差距主要是 Hailo 10 s 窗口／UINT8／小聲錄音，不是寫法）。
- **今天收進**（Mac 審查與 fuzz，PC 用 .228 實錄驗證後才收）：P65／P67／P70–P72／P79–P82／P88／P89／P92；
  預設開的開關：小聲放大語音佔比、人名白名單、摘要錯星期更正、摘要拿掉逐字稿沒講過的日期（都可設 0 關）。
- **等 Andrew 決定**：外語中文紀要人名照原文（`.cc_scratch/hailo550/foreign_name_hint.patch`）；外語紀要 CPU 兩路（建議不開）；
  Whisper 官方 EnglishTextNormalizer 重算 FLEURS（PC pip 安裝被權限擋）。
- **已否決**：錄完先用 CPU 3B 出快速稿（3 分只早 56 s、10 分反而慢）。
- **下一步候選**（不需 Andrew）：英文藍牙分階段（`stage_cer/d10_bt_en.sh` 已備）；~~紀要條目裡沒講過的數量／金額~~（12-04 稽核：中文 0 處真的編造，外語要多語數字解析，暫不做）；
  12-14 外語也稽核了 (`.cc_scratch/verify/minutes_num_audit.py`，PC 已存 191 場紀要；逐字稿與紀要兩邊做同一套數字統一＋萬／億／billion 換算)：
  紀要數字不在逐字稿的 zh 3/2117、en 2/175、ms 0/36、es 0/50；fr 18/101、ja 6/33、ar 12/30 幾乎都是評分端單位換算缺口
  (「11 billion」對法文「11 milliards」、「19萬」對日文「19万」、「12 million」對阿拉伯文)，不是紀要編造；
  真的錯只有 11-26 舊版阿拉伯中文紀要的「15.8月」「31/02/2023」(日期寫壞) → 不加產品守門。
  Mac P100（補內容函式的 fuzz）收進。


### 11-27 晚現況（細節見 BIG_CHANGE_STATUS #61、`.cc_scratch/feedback/analysis_229_20261126.md`）
- .228 裝最新 main；.229 `4d7e54f`（缺：日文／提示詞外洩修正、上一場翻譯讓路、KEY5 退回與切回家用 Wi-Fi、國字數字、中翻英編造時間、ASR 日期／數量修正）。
- 11-27 收 localnote@mac P1–P30（P30：拿掉年份後才形成的重複迴圈，9b13652；P28 整理的 9 個 commit PC 已個別收下，patch-id 全同）：紀要重複清理、熱點／KEY5、譯文後處理、
  國字數字、ASR 日期／數量修正（天數不改成日期、「月」後數量不補「日」、英文數字字不生出「一」）與各項 fuzz／突變測試；P29 只探測無 commit。
- 等 Andrew：① 會議詞彙要不要存磁碟（現在在 /dev/shm，重開即清）② 手機連 .228 熱點做掉包對照（11-27 .229 熱點下到達 99%，熱點假說基本排除）
  ③ .229 是否更新 ④ journald／Wi-Fi 自救安裝。
- 已知限制：模型多編出的數字沒有通用攔截（P15；最常見的鐘點／年份已修，真實譯文 56 → 14 段）；上一場尾端翻譯在新會議忙時可能撞 180 s 上限；
  qwen3:1.7b 外語翻中文品質與速度（ms／ar／fr 追不上）。

兩台目前版本（11-23 13:20）：.228 = ba0f3c4（測試機；B1 建議仍是 aa31b01）、.229 = 3ea6c8e（11-20 17:51 更新；週末在熱點模式連不到，B1 更新等使用者決定，建議 9803332）。

**11-23 晚（.228 16:2x 起連不上）**：只做離線工作，本機 main 3a66726 還沒推 main（摘要見 BIG_CHANGE_STATUS #60「11-23 晚」）；.228 回來先跑回歸再推。

**週末結論（11-23 07:20）**：46 輪自測全 PASS；.229 未更新（連不到＋權限擋），建議 aa31b01；待決 4 項見 BIG_CHANGE_STATUS #60 摘要。

### 最優先、最重要的 5 項

0b. **Issue feedback 按鈕（11-20 使用者要求，進行中）** 設計：
   1) 按下自動抓：時間（台北）、主機名稱、版本 commit（git archive 自動填入 build_info.py）、設定（語音語系、即時稿引擎、即時翻譯、麥克風偏好、會議詞彙數）、
      目前 /api/status 全部（job id、state、phase、metrics）、高精度稿狀態、/health、藍牙快取狀態（不下 HCI 指令）、服務 log 前 15 分鐘（journalctl，最多 3,000 行）、
      瀏覽器端：網址、User-Agent、螢幕大小、最近 50 筆 JS 錯誤／未處理的 Promise 錯誤／toast 訊息；使用者必填問題描述、選填名字。
   2) 存 Pi 一般磁碟 DATA_DIR/feedback/<YYYYMMDD_HHMMSS>_<主機>_<4 碼>/（feedback.json、service.log、選填附件），部署與重開都不動；
      保留 90 天或最多 200 筆、總量 300 MB，超過刪最舊的。
   3) 取出：網頁「Issue 回報清單」可看、單筆下載 zip、全部打包下載；PC 端 tools/pull_feedback.ps1 一鍵拉回 .cc_scratch/feedback/。
   4) 可選附件（預設不勾，隱私）：本場逐字稿（即時稿＋高精度稿＋紀要）、本場錄音最後 N 分鐘（預設 5 分、最多 10 分，ogg 約 0.1–0.5 MB/分）；錄音中按也可以（附件取到按下當時）。
   錄音中按下時：只寫檔與讀 log，不跑 HCI、不跑推論。

0. **11-20 使用者決定的三項（進行中，.228 驗證，通過後更新 .229）**
   - 即時翻譯（SenseVoice 即時稿＋Hailo LLM 逐段翻譯）：預設 外語→中文 (zh)、中文→英文 (en)，網頁可選。中文 5／10／30 分 PASS、數字全對、
     目標語言 95–100%、延遲 p50 8–33 s；錄音結束暫停翻譯、紀要出來再翻（收尾不再變慢）。剩：Whisper 即時稿（法／西）時翻譯延遲 2 分以上，2cfed60／9698ba5 重測中。
   - 語音語系 自動／中文 (zh)／英文 (en)／法文 (fr)／西班牙文 (es)／馬來文 (ms)／阿拉伯文 (ar)（11-26 Andrew 加 ms、ar）：zh／en／auto PASS；fr／es 自動改 Whisper，高精度稿為原語言。
     - 11-26 ms／ar（.228 數位直送 6 分＋7 段 3 分測資，`.cc_scratch/foreign_audio/fetch_ar_ms.py`）：ar 自動偵測＝固定 ar、內容可讀；
       ms 固定 ms 常輸出英文 → 送 Whisper 改用 id（07c073b，英文 30→21–29%、馬來常用字 3–6→9–10%）。即時翻譯翻中文的重複迴圈修掉（b46b91c）：
       ar 翻完 29/47→40/44、延遲 p50 99→22 s；ms 19→27/48、p50 172→95 s（仍落後，Hailo 上限）。紀要條列迴圈收斂（b652886）。
       已知：紀要對 ar／ms 只有一般水準（ASR 數字錯、小模型偶有幻覺名稱）；.229 尚未更新（停在 0211cda）。
   - 即時稿引擎 Whisper／SenseVoice 切換：網頁既有，兩種都測過。/health 修好（healthy）。
   - .229：16:04 已更新到 45fcc9c（使用者指示；備份、不 FORCE、只做讀取型檢查）。
   - 週末進度（11-20 晚）：W1 Issue 回報通過；W2 3ea6c8e 數位 5／30／60／en_long 與實機 藍牙 30／GS3 30／podcast 全 PASS；
     podcast 真人快速對談的中翻英即時翻譯也超過 Hailo 上限（需 ~4.1 tok/s＋預先整理），延遲累積到 157 s → W5 量化「預先整理讓路」。W3 120 分跑中。
     11-20 17:51 依使用者指示先把 .229 更新到 3ea6c8e（同事用 Issue 回報；同事用熱點測，PC 連不到時回報留在 .229）。
   - 週末進度（11-21 清晨）：W3 120 分 PASS；W4 批次（p50 23–29 s，≤ 15 未達）；W5 預先整理讓路變差→移除；W6 候選 92c935e READY；
     W7／W8 錄音中不預先整理：一般語速翻譯 p50 26→11.6 s 但紀要 66→141 s、快速 podcast 沒幫助；W9 92c935e 藍牙 30 PASS。
     dr 指示把 0b 做成網頁選項（074a512「翻譯時錄音中先整理紀要」，預設勾＝現狀），W10 開／關實測中。
   - 週末進度（11-21 白天）：W11 240 分＋即時翻譯 PASS（RAM +37.5 MB/h 線性、swap +39、翻譯 2,251/2,251）；
     a37cdf4 送翻前修同音錯字、c7fec32 組長→Team Lead（W12 驗證中）；搬 Mac 前置（1c83d09／a9f987c／0f58827：金鑰可設定、shell 版工具、路徑一般化、喚醒提示詞 wake_prompt.md）。
   - 週末進度（11-21 下午）：即時翻譯保留原文 30 分 5 → 1（3954f4e／41a3d3b／914215b 數字混寫、80K）、上一場尾端背景翻完（6b2abe3，W18 實機重現）、
     夾中文挑最少（dc4ae4b）；W14 數位 60／en_long、W19 Whisper＋翻譯 5 分 PASS。B1 候選：今晚 914215b 實機（藍牙／GS3／podcast）不差於 92c935e 就用它。
   - 週末進度（11-21 晚）：914215b 實機藍牙 30、GS3 30、podcast ×2 通過（podcast 紀要 36–50 s 是 Hailo 生成長度變動）；dc4ae4b GS3 60 PASS、藍牙 60 進行中。
     **B1 待使用者**：21:38 自動更新 .229 被 Claude Code 權限檢查擋下（.229 也連不到）。
   - 週末進度（11-22 凌晨～早上）：dc4ae4b 藍牙 60（第一次）封包 100%、cer_num 0.0218；W23 數位 120 PASS；ef76a4e 人名轉拼音、9803332 中文星期 → 夾中文 8 → 2 段；
     9803332 藍牙 30 PASS → **B1 建議（11-23 更新）`bash .cc_scratch/tmp/b1_run.sh aa31b01`**；74ff581 紀要整塊重抄提早停止；法文、西班牙文回歸 PASS。
   - 週末進度（11-22 白天）：W34 數位 240（20df75d）PASS（RAM +39.6 MB/h、保留原文 9／W11 31）；會後翻譯 full8／9（日文「5萬3135円」→ b1ad670）；
     英文譯文後處理 79d193c（Wang经理 → Manager Wang）、d51b471（报价／全员…）、0291ce3（蔡组长）、20df75d（混寫要接量詞）→ 週末 11,979 句重放夾中文 185 → 43；
     W35 中文 30 夾中文 2 段（只剩地名新竹）。今晚 0291ce3 藍牙 30／GS3 30（W36）。
   - 週末進度（11-22 晚～11-23 凌晨）：aa31b01（a55b860＋姓名職稱看原文）實機全過——藍牙 30／60、GS3 30／60、podcast、數位 30／120、5＋en_long；
     重放 16,803 句英文譯文夾中文 208 → 50（剩地名新竹）；**B1 建議 aa31b01**。排程連鎖出錯（W38／W40）的教訓寫進 CLAUDE.md 重點十與記憶。
   - 週末（11-20 晚～11-23 08:00）：Andrew 批准 B1——W1（Issue 回報驗證）、W2（完整回歸）、W3（120 分穩定）都過後，.229 更新一次；停止條件與還原方式照週末計畫。
   - 待決：外語（法／西／德…）即時翻成中文受 Hailo 生成速度上限（約 4.5 tok/s，需要 5–7）限制一定會落後；要「外語只翻摘要句」「外語改會後翻譯」或「接受延遲」？

1. **網頁翻譯（Translate to Mandarin／English）修到可靠**〔進行中〕
   - 說明：11-19 用 11 份多國語言測資（中、英長短、德、西、法、印尼、越、日、韓、泰）× 中英 22 項自測，找到數字翻錯
     （「200萬」→「200,000」、「$800,000」→「八百萬美元」、「11 billion」→「十億」）、德文那份沒翻、外語會議按 Translate to English
     網頁直接顯示原文、中翻英夾中文字。a34d008 已改成逐行翻＋數字保護＋網頁不再捷徑；v2 自測 en_long 翻中數字全對、德→英會翻了。
   - 進度（17:45）：22600a5（翻中文要有中文字）、f8de822（國字數字、million／billion）、a998dff（英文數字詞）、b406183（多國大數單位、空格千分位）、
     77fc9bc（Hailo 兩次失敗換 CPU 模型）。紀要 22 項 v4：數字錯 0、漏翻只剩德文亂碼片；完整逐字稿 full2：中翻英 418→184 s、數值不符 2→0。
   - 〔11-19 晚上完成〕c1ccd44 第一段 120 字（第一段出現 80→28 s）、a24bf00 保底不收整句中文、27edeac／06d3180 CPU 那路回簡體中文
     （CPU qwen2.5:3b 60 句 16 句回中文 → 系統提示詞要求每行英文後 0 句，兩次重現）、a8f7996 模型照抄「N|」。
     完整逐字稿 7 項 full6：數值全對、保留原文 0、中翻英 197 s；紀要 22 項 v7：數值 0，剩 8 行都是原文本身亂碼／人名。
   - 〔11-22 週末〕完整逐字稿 full8–full11：日文「5萬3135円」→ b1ad670（萬後接數字）、「3分の1」→ a55b860（序數／分數詞）；
     剩 1 句是模型把三分之一翻成 3/4（保留原文正確）；英翻中 81–97 s 是模型把下一句填到這一行的單句重翻變動（A/B 確認不是 08dcc6b）。
   - 剩下：.229 更新（B1，建議 aa31b01，見早報）；地名英文譯名（「新竹」）要不要讓會議詞彙可填英文，等使用者決定。
2. **藍牙收音錯字率偏高的原因**
   - 說明：11-19 下午藍牙 30 分兩場 cer_num 0.0459／0.0589（之前 0.0205–0.0347），suite 仍 PASS；即時稿全是 SenseVoice（不是程式改動）、
     封包到達 100%；句間空檔 -31.6 dBFS（前一晚 -36.4），不放聲音時環境底噪 -37.8（安靜），使用者確認房間沒動。原因未明。
   - 〔結案〕11-19 晚上新房間 2 場（48c8dc5）：cer_num 0.0212／0.0276、facts 0.9693／0.9669、arrival 100 → 回到正常範圍；下午偏高記為舊房間收音環境。
   - 建議：.228 已移到新房間（環境底噪 -40.5 dBFS），晚上在新房間跑 2 場藍牙 30 分；若回到 0.02–0.035 就記成舊房間的聲學問題，
     若仍偏高再查耳麥端（電量／韌體狀態、HFP 麥克風增益）與 GS3 播放鏈。
3. **新房間回歸基準**〔11-19 晚上完成〕藍牙 30 ×2 0.0212／0.0276、GS3 30 0.0183（15c7830 後 0.0205）、podcast 30 紀要 39 s、
   en_long PASS 0.0659（高精度稿英文黏字 23→0 e72929b、「說話人2：. The」2→0 15c7830）。
   - 說明：移機後收音環境不同，之前的數字不能直接比較；GS3 30、藍牙 30、podcast 30、英文 en_long 都要在新房間各跑一次當新基準。
   - 建議：晚上照順序跑（藍牙最優先，因為第 2 項要用）；每場看 suite PASS／FAIL、cer_num、fact、recap、紀要秒數、RAM、swap。
4. **即時翻譯（使用者 11-19 詢問：Hailo 上兩個 Whisper，一個轉錄一個翻譯）**〔等使用者決定〕
   - 說明：實測 Hailo Whisper 的 TRANSLATE 只能翻成英文，GS3 中文 16 片有 3 片卡在重複迴圈、數字翻錯（80萬→$80,000），速度 RTF 0.34。
   - 建議：不用兩個 Whisper；改用「SenseVoice 即時稿＋Hailo LLM 逐句翻譯」，任意目標語言、品質同完整逐字稿翻譯，代價是晚 10–20 秒出現、
     錄音中與預先整理紀要輪流用 NPU。需要使用者決定要不要做、預設翻成哪種語言。
5. **紀要品質：亂碼片段與數字配錯事**〔亂碼片段：61faa6a 已驗證（德文紀要開頭不再有 Kaffee-tee）；11-20 d143b91：紀要陷入重複迴圈
   （越南文「Hà, Hà…」寫滿 600 tokens）時停止並改用 CPU 重寫〕
   - 說明：外語會議 SenseVoice 不支援的開頭幾片亂碼（「Kaffee-tee」「Limo and tudo」）會進紀要；中文長會議小模型偶爾把數字配錯事
     （「80臺」配到另一件事）。都是已知限制（#47、#52）。
   - 建議：亂碼片段可試「Whisper 比對判外語、但這片 SenseVoice 與 Whisper 都看不懂」時不進紀要，先離線用 11-18 外語資料量化再決定；
     數字配錯事目前沒有可靠修法，維持記錄。

### 11-19 晚上計畫結果（11-20 07:10）

1. 翻譯：完成（c1ccd44、a24bf00、27edeac、a8f7996、06d3180），完整逐字稿 7 項保留原文 0、數值全對；紀要 22 項數值 0。
2. 新房間藍牙 30 ×2：完成，回到正常（第 2 項結案）。最終版 465e700 再一場 0.0214。
3. 新房間 GS3 30／60、podcast 30、en_long：完成，全 PASS。
4. 另外修：高精度稿英文黏字（e72929b）、行首句號（15c7830）、數字被拆開（e1f7c75）、紀要重複迴圈（d143b91）、英文紀要夾外語條目（465e700）。
5. 結果寫在 `BIG_CHANGE_STATUS.md` 11-19 晚上（#58）；.229 沒動。

---

## 一、 語音管線與推論最佳化 (Voice Pipeline & Inference Optimization)

- [x] **Task 01: 串流分塊轉錄 (Streaming Chunking STT)** ✅ *(已實裝 - SPEC.md / voice_streaming.py / SSE 串流)*
  - **現狀問題：** 30 秒或 60 秒錄音必須等待整段錄音結束才開始推論，使用者面臨長達數十秒的尾端等待。
  - **改良方案：** 透過 ffmpeg 邊錄音邊進行 6 秒分塊 (Chunking)，各分塊即時送交 Whisper 轉錄，並以 SSE 即時推播進度至 Web。
  - **效益：** 縮減 >75% 體感等待時間，錄音結束時尾段僅需 2~3 秒即可完成全文。

- [x] **Task 02: 大模型串流口譯與先行推論 (Speculative LLM Streaming Translation)** ✅ *(已實裝 - SPEC.md / qwen2.5:3b-opt / SSE 打字機動效)*
  - **現狀問題：** STT 必須全文辨識完成後才一次性呼叫 Qwen，首字延遲 (Time to First Token, TTFT) 明顯。
  - **改良方案：** 在分塊產出時即時先行預熱 (Speculative Pre-warm)，並透過 SSE 逐 Token 串流輸出，TTFT 僅 0.18 秒，前端呈現實時打字機效果。
  - **效益：** 消除轉譯等待空白，首字輸出延遲縮短 95%，大幅提升口譯順暢度。

- [ ] **Task 03: 引入斷路器機制與失敗自動降級 (Circuit Breaker & Graceful Degradation)**
  - **現狀問題：** 若 Ollama 或音訊播放器因瞬時高負載無回應，前端將陷入無止境掛起 (Hang)。
  - **改良方案：** 在後端實作斷路器模式 (Circuit Breaker Pattern)。單一推論步驟超過閥值 (如 12 秒) 立即熔斷，精確回報故障階段並支援一鍵單步重試。
  - **效益：** 根絕前端卡死假死現象，提升系統自我修復能力 (Self-healing)。

- [ ] **Task 04: 純本機離線神經語音合成 (Offline Neural TTS - Piper)**
  - **現狀問題：** 目前 Edge-TTS 依賴網際網路連線 (Internet Connection)，在離線熱點模式 (AP Mode) 或離網環境無法發聲。
  - **改良方案：** 整合輕量級 Piper TTS（C++ 引擎，針對 ARM NEON 優化，即時率 RTF < 0.2），建立完全離線的中英雙語神經發音庫。
  - **效益：** 實現 100% 離網環境語音互動。

- [x] **Task 05: 記憶體環形緩衝區與零磁碟 I/O (In-Memory Ring Buffer & Zero-Disk I/O)** ✅ *(已實裝 - SPEC.md / /dev/shm / Zero-Disk PCM Streaming)*
  - **現狀問題：** 流程中歷經多次實體磁碟讀寫（錄音寫 OGG ➔ ffmpeg 轉 MP3 ➔ Whisper 轉 WAV）。
  - **改良方案：** 將音訊快取掛載至 Linux POSIX 共享記憶體 (`/dev/shm/audio_cache`)，並以 ffmpeg pipe 直解 16kHz PCM NumPy 陣列直接送入 Whisper，徹底消除暫存 WAV 檔。
  - **效益：** 達成 100% 零磁碟寫入 (0 Flash Wear)，消除磁碟 I/O 延遲，延長樹莓派 MicroSD / NVMe 壽命。

- [ ] **Task 06: 遷移至 whisper.cpp 高效推論引擎 (Engine Migration to whisper.cpp)**
  - **現狀問題：** Python faster-whisper 仍受限於 Python 全域直譯器鎖 (Global Interpreter Lock, GIL) 與 runtime 開銷。
  - **改良方案：** 評估遷移至純 C/C++ 實作的 `whisper.cpp`，搭配 Q5_K_M 量化模型與 ARM 向量指令集加速。
  - **效益：** 記憶體佔用降低 35%，CPU 推論速度提升約 30%。

- [ ] **Task 07: 動態語音靜音切除與前置降噪 (Dynamic VAD Trimming & Speex Pre-filtering)**
  - **現狀問題：** 錄音首尾常包含空白靜音或環境背景雜訊，浪費 Whisper 計算資源。
  - **改良方案：** 在音訊送交 STT 前，以輕量級 SpeexDSP / WebRTC VAD 進行硬體級前置降噪與靜音切除。
  - **效益：** 減少 20~40% 無效推論時間，提升嘈雜環境辨識率。

---

## 二、 通訊協定與前後端架構 (Protocols & Frontend/Backend Architecture)

- [x] **Task 08: WebSocket 雙向即時狀態推播 (Real-Time WebSocket Push)**
  - **現狀問題：** Web 介面依賴定時 HTTP 輪詢 (Polling) 來取得藍牙狀態、電量與管線進度，消耗網路與 CPU。
  - **改良方案：** 建立 WebSocket 雙向通道。藍牙耳麥連線/斷線、電量變化、STT 階段完成時由後端主動推播。
  - **效益：** 狀態更新 0 延遲，消除輪詢造成的無謂資源開銷。

- [x] **Task 09: 即時音量頻譜採樣 (Live VU Meter & Spectrum Visualizer)**
  - **現狀問題：** 使用者在錄音中無法確定耳麥麥克風是否有收到聲音，若靜音需等失敗後才發覺。
  - **改良方案：** 錄音進行時從 PipeWire 提取即時均方根 (RMS Amplitude) 音量，以 50ms 週期推播至前端繪製動態跳動音量條。
  - **效益：** 錄音視覺回饋即時，大幅降低無效錄音與重錄成本。

- [x] **Task 10: 漸進式 Web 應用程式離線快取 (Progressive Web App, PWA & Service Worker)**
  - **現狀問題：** 離線熱點模式下首次載入靜態資源時若快取失效可能導致頁面不完整。
  - **改良方案：** 實作標準 PWA Manifest 與 Service Worker Cache-First 策略，將 CSS、圖示與 JS 100% 本地快取，並支援加入手機主畫面。
  - **效益：** 手機端如原生 App 般瞬間開啟，離網環境穩定度達 100%。

- [x] **Task 11: 異步工作佇列與取消權杖 (Job Queue & Cancellation Token)**
  - **現狀問題：** 當使用者發起一次長時間轉錄後若想中斷或重新錄音，舊任務仍會佔滿 CPU 直至完成。
  - **改良方案：** 導入任務排程佇列 (In-process Task Queue) 與取消權杖 (Cancellation Token)，前端點擊取消時能瞬間終止背景推論。
  - **效益：** 避免無效運算霸佔 CPU，提升連續操作彈性。

- [x] **Task 12: 互動式音訊波形視覺化與剪輯 (Waveform Visualizer & Trimming - Wavesurfer.js)**
  - **現狀問題：** 錄音試聽僅能透過簡易 HTML5 audio 播放器，無法得知音訊段落分布。
  - **改良方案：** 整合 Wavesurfer.js，提供互動式音訊波形可視化，並允許使用者圈選特定秒數進行局部轉錄。
  - **效益：** 介面現代化，提升精準校對與試聽體驗。

- [ ] **Task 13: 雙語字幕時間軸對齊 (Bilingual Subtitle Sync & SRT/VTT Alignment)**
  - **現狀問題：** 轉錄與翻譯文字僅以單一純文字區塊呈現，無法得知何時說了哪句話。
  - **改良方案：** 利用 Whisper 輸出的 word-level / segment-level timestamps，生成含時間軸的 SRT/VTT 雙語字幕，並在試聽音訊時高亮當前語句。
  - **效益：** 提升長段落錄音的閱讀性與專業商務口譯價值。

- [ ] **Task 14: 指數退避網路自動重連 (Exponential Backoff Reconnect & Network Resiliency)**
  - **現狀問題：** 手機從家用 Wi-Fi 切換到樹莓派熱點時，網路瞬斷容易導致前端 JavaScript 報錯停止。
  - **改良方案：** 在前端 API 呼叫層封裝指數退避重試演算法 (Exponential Backoff)，並監聽 `navigator.onLine` 事件平滑恢復連線。
  - **效益：** 網路漫遊切換無感，大幅提升行動端體驗。

---

## 三、 硬體與邊緣運算整合 (Hardware, GPIO & Edge Infrastructure)

- [ ] **Task 15: 軟硬體狀態雙向連動 (Bidirectional GPIO & Web State Synchronization)**
  - **現狀問題：** 實體按鍵 (GPIO Key) 與 Web UI 操作各自獨立運作。
  - **改良方案：** 透過內部事件匯流排 (Event Bus) 串聯。按下實體鍵錄音時 Web 儀表板同步啟動；Web 點擊錄音時硬體雙色 LED 同步進入呼吸閃爍。
  - **效益：** 打造軟硬體一體化的多模態互動體驗。

- [ ] **Task 16: 記憶體熱度管理與防崩潰保護 (VRAM / Memory Guard & OOM Prevention)**
  - **現狀問題：** Whisper Small (約 1GB) + Qwen 3B (約 2.2GB) 同時運作易導致記憶體碎片化，極端狀況可能觸發 Linux OOM Killer。
  - **改良方案：** 建立動態釋放策略 (LRU Cache Eviction) 與 cgroups 資源限制，監控系統可用 RAM 低於 800MB 時主動卸載非核心模組。
  - **效益：** 保障系統 7x24 高度穩定運作。

- [ ] **Task 17: 實體按鍵手勢識別 (Multi-Click & Long-Press GPIO Gestures)**
  - **現狀問題：** 目前 GPIO 實體按鍵僅支援單一單擊行為。
  - **改良方案：** 在 `key_led_driver.py` 加入短按 (開始/停止錄音)、雙擊 (切換家用 Wi-Fi / AP 熱點)、長按 3 秒 (安全關機) 等多重手勢。
  - **效益：** 無需螢幕與手機即可完全操控樹莓派核心功能。

- [ ] **Task 18: 智慧溫度感知與風扇轉速聯動 (Thermal Throttling Guard & Active Cooling Curve)**
  - **現狀問題：** 連續執行 Whisper STT 與 LLM 會導致 CPU 滿載產熱，可能觸發 80°C 降頻 (Thermal Throttling)。
  - **改良方案：** 整合 CPU 溫度讀取與動態風扇 PWM 控制，並在溫度過高時動態調配 OpenMP 執行緒數。
  - **效益：** 預防硬體降頻，維持推論效能穩定於峰值。

- [x] **Task 19: 藍牙連線生命週期自動保活 (Bluetooth Link Keep-Alive & Auto-Reconnect Daemon)** ✅ *(已實裝 - Bluetooth Hub / pw-dump / D-Bus Auto-Connect)*
  - **現狀問題：** 耳麥閒置過久或短暫離身可能自動休眠斷線，重連時常需要手動操作。
  - **改良方案：** 撰寫 D-Bus 藍牙守護行程 (Bluetooth Daemon)，偵測配對耳麥廣播時自動秒級連線，並送出無聲保活封包防止耳麥自動關機。
  - **效益：** 拿起耳麥隨時可用，免去重複配對困擾。

- [ ] **Task 20: 超低功耗休眠與行動電源續航優化 (Ultra-Low Power Deep Sleep & Battery Management)**
  - **現狀問題：** 樹莓派 5 預設待機功耗約 2.5~3W，使用 10000mAh 行動電源連續運作時間有限。
  - **改良方案：** 在無網路連線且無錄音 10 分鐘後，自動關閉 HDMI、關閉未用 USB 埠與降頻 CPU，待按鍵觸發時微秒級喚醒。
  - **效益：** 延長野外行動續航力達 2~3 倍。

- [ ] **Task 21: 儲存磨損平衡與唯讀檔案系統 (Storage Wear Leveling & OverlayFS)**
  - **現狀問題：** 長期頻繁寫入日誌與音訊快取對 MicroSD / 快閃儲存顆粒造成磨損。
  - **改良方案：** 將音訊快取目錄 (`/tmp/audio_cache`) 掛載為 `tmpfs` (RAM Disk)，並提供可切換的 OverlayFS 唯讀根檔案系統選項。
  - **效益：** 徹底避免異常斷電引發的檔案損毀與儲存卡耗損。

---

## 四、 智慧邊緣 AI 功能延伸 (Edge AI Capabilities & Smart Agents)

- [ ] **Task 22: 本機端檢索增強生成向量庫 (Edge RAG Vector Store - SQLite-vec)**
  - **現狀問題：** 目前口譯僅依賴單句直譯，缺乏專有名詞、特定領域上下文與公司知識庫支援。
  - **改良方案：** 整合超輕量級 `sqlite-vec` 或 ChromaDB 本地嵌入 (Embeddings)，錄音辨識後自動檢索特定語料庫補充專用名詞翻譯。
  - **效益：** 專有名詞與專業術語口譯準確率大幅提升。

- [ ] **Task 23: 語音提示詞範本與場景切換 (Voice Prompt Templates & Scenario Presets)**
  - **現狀問題：** 翻譯提示詞 (System Prompt) 固定為通用口譯，缺乏風格彈性。
  - **改良方案：** 介面提供「商務正式」、「輕鬆口語」、「逐字速記摘要」、「中翻日/西」等多場景預設樣版切換。
  - **效益：** 拓寬邊緣 AI 適用場景與實用性。

- [ ] **Task 24: 自動多語言偵測與動態切換 (Zero-Shot Multilingual Detection & Auto-Switching)**
  - **現狀問題：** 目前 STT 固定強制指定中文 (`language="zh"`)。
  - **改良方案：** 啟用 Whisper 語言自動偵測 (`language=None`) 或輕量級 FastText 語種分類，支援自動判斷英語、日語、台語並動態雙向互譯。
  - **效益：** 實現真正跨語言隨說隨翻。

- [x] **Task 25: 對話記憶與滾動式會議摘要 (Conversation Memory & Rolling Summarization)** ✅ *(已實裝 - meeting_minutes.py / Whisper Small / Qwen 3B / 一鍵重新整理)*
  - **現狀問題：** 每次錄音獨立處理，缺乏對話脈絡記憶。
  - **改良方案：** 實作本機滾動式上下文快取 (Rolling Window Buffer)，將多次錄音組織為會議紀錄，並支援「一鍵生成重點摘要與待辦事項」。
  - **效益：** 由單純翻譯工具躍升為個人 AI 邊緣秘書。

- [ ] **Task 26: 語音意圖分流與硬體控制 (Voice Intent Dispatcher & Hardware Actions)**
  - **現狀問題：** 語音僅用於文字翻譯，未與樹莓派作業系統功能連動。
  - **改良方案：** 增加輕量級意圖分類器 (Intent Classifier)。當說出「切換熱點」、「系統關機」、「現在溫度」、「查看剩餘電量」時，自動分流執行本機指令。
  - **效益：** 實現完全用語音控制的無人邊緣主機。

---

## 五、 維運、安全與監控 (DevOps, Security & Observability)

- [x] **Task 27: 核心級封包隔離與安全防護 (Kernel-Level Packet Isolation & Captive Portal Guard)** ✅ *(已實裝 - hotspot.md / Captive Portal / nftables)*
  - **現狀問題：** 手機連上獨立熱點時，背景常有大量 App 嘗試向外連網，佔用 Wi-Fi 空口時間 (Airtime)。
  - **改良方案：** 持續完善 `nftables.hotspot_guard.nft`，針對非 10.20.0.1 請求進行快速 TCP RST / ICMP Unreachable 拒絕，不浪費 Pi 5 CPU 與頻寬。
  - **效益：** 保障熱點連線極致純淨與零頻寬浪費。

- [ ] **Task 28: 結構化日誌與推論延遲追蹤 (Structured JSON Logging & Telemetry Tracing)**
  - **11-23 進度（localnote）：** API 層先做——`code_dispatcher/request_metrics.py`：每條路由耗時 P50／P95／P99（GET /api/metrics，記憶體保留最近 500 筆、不寫磁碟）、超過 2 s 的請求寫一行 JSON log；單元測試 tests/test_request_metrics.py。同日第二步：每次 LLM 呼叫（hailo／cpu，含串流生成全程）的耗時與失敗數記到 /api/metrics 的 stages。尚未在 .228 驗證；STT 各階段耗時目前在 JobStatus.metrics。
  - **現狀問題：** 除錯需透過 `journalctl` 翻查純文字 Log，難以量化統計各階段精確耗時分佈。
  - **改良方案：** 導入結構化 JSON 日誌與輕量級指標收集中介軟體 (Prometheus / JSON Metric Middleware)，量化追蹤 P50/P95/P99 延遲。
  - **效益：** 提供客觀效能基線，快速鎖定效能退化點。

- [ ] **Task 29: 平滑熱更新與零停機守護 (Zero-Downtime Hot Reload & Health Checks)**
  - **現狀問題：** 更新程式碼重啟服務時，現有連線可能中斷。
  - **改良方案：** 設定 Uvicorn 雙 Worker 平滑轉移或使用 Systemd Socket Activation，部署新版本時無縫接軌。
  - **效益：** 系統維護零服務中斷。

- [ ] **Task 30: 一鍵災難復原與配置備份腳本 (Automated Backup & Disaster Recovery Playbook)**
  - **現狀問題：** 包含 Systemd 服務、nftables 設定、Bluetooth Profile 與 Python 虛擬環境分佈於多個路徑，缺乏一體化災難備份。
  - **改良方案：** 撰寫宣告式 (Declarative) 部署與備份腳本 (`backup_restore.sh`)，將系統狀態壓成加密封存檔並支援 3 分鐘全新機器還原。
  - **效益：** 消除單點故障隱憂，提升專案工程標準。

- [ ] **Task 31: AI HAT+ (Hailo-8 NPU 26 TOPS) 硬體加速與端到端串流推論 (Hardware NPU Acceleration & Dual-Engine Pipeline)**
  - **現狀問題：** 純 CPU 運算在錄音進行中無法雙工推論 (導致藍牙 SCO UART 總線爭搶掉包與音訊打碎)；且長音訊轉錄 CPU 耗時長達數十秒。
  - **改良方案：** 整合樹莓派官方 AI HAT+ (Hailo-8 M.2 PCIe Gen2/3)，利用純硬體 NPU (26 TOPS) 承接神經網絡推論，徹底釋放 CPU 0/1 頻寬，實現錄音當下「邊說邊出字」的真·即時雙工串流體驗。
  - **效益：** 推論延遲壓縮至 <0.3s (RTF < 0.1)，達成錄音中零掉包與即時字幕反饋。
