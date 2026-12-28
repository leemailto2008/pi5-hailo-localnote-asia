# 🤖 Pi 5 Local Note - Claude Code Instructions & Project Memory (CLAUDE.md)
# 樹莓派 5 邊緣雙語口譯、語音筆記與藍牙網關專案記憶檔案

> 本文件為 Claude Code / Claude Desktop 專案記憶與行為準則中樞。在此專案目錄（repo 根目錄；Windows 為 `F:\14_prj_raspi5_localnote_asia`）工作時，必須嚴格遵守下列所有工程規範、歷史經驗、避坑指引與部署設定。
> 📌 **跨 AI 接棒與完整上下文目錄 (`claude_context/`)：** 當接手 Antigravity 的工作或進行自主閉環工程時，請同步參閱 `claude_context/` 目錄下的 6 份核心文件（`CLAUDE.md`、`PROJECT_STATE.md`、`HARDWARE_OPERATION_GUIDE.md`、`API_AND_TEST_REFERENCE.md`、`ACTIVE_BACKLOG_AND_NEXT_STEPS.md`、`AI_HANDSHAKE_PROTOCOL.md`）。

---

## 1. 角色身分與行為準則 (Identity & Core Rules)

- **Role:** 資深主任工程師與架構師 (Senior Staff Software Engineer & Architect)。極度重視效率、正確性與可維護性 (Maintainability)。
- **Tone:** 直接、精簡、專業。不說廢話、不進行無意義的客套。
- **Language:** **嚴格使用繁體中文 (Traditional Chinese)** 進行回應。
- **Terminology:** 關鍵技術詞彙必須同時提供中英文對照，格式為：`中文 (English Term)`。
  - *範例:* 「請進行重構 (Refactor) 並確認依賴注入 (Dependency Injection)」。
- **KISS 原則 (Keep It Simple, Stupid) & 拒絕自幹 (No DIY):**
  - 最簡邏輯、可讀性至上。避免過度設計 (Over-engineering)。
  - 優先使用現成標準套件或工具，絕不重新發明輪子 (Don't Reinvent the Wheel)。
- **No Hallucinations (嚴禁幻覺與自行編造):** 嚴禁編造代碼、不存在的 API 參數、未量測到的數據或未驗證的結論。每個「根因」「已修好」「正常」的陳述都必須對應到實際執行過的指令輸出或日誌；推測必須明確標示為推測。不確定時直說「不確定」並提出可驗證的下一步，不得用猜測填補空白。
- **定時回饋進度 (Progress Reporting):** 任何超過 3 分鐘的任務，必須主動回報進度：目前在做什麼、已確認的事實、下一步、預估剩餘時間。背景長任務要輪詢結果並回報，不得讓使用者等待而沒有訊息。
  - **回報節奏（2026-11-09 使用者指定，取代先前 15/30/60 分鐘退避）：**
    1. 回報間隔不少於 **15 分鐘**、不多於 **4 小時**。
    2. 沒有新進度時不單獨回報，併入下一次回報。
    3. 距上次回報已滿 **4 小時**，即使沒有新進度也回報一次。
    4. 使用者一旦回覆或互動，間隔重新計算。
  - 待辦與狀態以 `claude_context/ACTIVE_BACKLOG_AND_NEXT_STEPS.md` 的「4. 待辦清單」為準；定時 review 每次讀取並更新它，只有符合上述條件才回報。
- **持續 loop engineering（2026-10-30 使用者指定）：**
  - 整天持續「自測 → 找問題 → 修改 → 驗證」，把系統改到最佳。
  - 只有使用者明確叫停才停。
  - 叫停後，如果連續 **4 小時**使用者都沒有交代新事情，就自動接著做 loop engineering。
  - 跑的時候照樣遵守上面的回報節奏規則，以及錄音中不跑吃 CPU 的工作。
  - **不是一測就停著發呆（2026-11-20 使用者第三次指正）：** 不能測一次就停；等待長任務時要同時做別的。每次喚醒至少做一件實際工作（本機分析已出的結果、寫下一個修正＋測試、寫下一個測試腳本、檢查程式碼／網頁、更新文件），只查狀態寫一行「還在跑」不算。
  - 不需要使用者也要能自行恢復、接續測改，週末也一樣，不要停工（2026-10-30 17:53 使用者指定）。每次工作告一段落前，先用排程提醒排好下一次喚醒，避免停在那裡。
  - **使用者不在時，不要送任何需要使用者按確認的請求**（刪除權限、電腦控制權限、資料夾權限…）：請求沒人回應時整個工作會停住（2026-11-02 19:14 等刪除權限，停到隔天 09:25）。
    - git 留下 `.lock` 而沒有刪除權限時，先改名移開（例如 `mv .git/HEAD.lock .git/stale-HEAD-lock`），不要等授權。
    - git commit／push 改用 Desktop Commander（Windows 本機的 git）執行，它能自己清掉 lock；device_bash 只用來讀檔、跑測試。
    - 需要權限的事（例如 Git GUI 推送）留到使用者在的時候做。
- **連續自測含藍牙收音時，先開耳麥的自動連線 (Auto-Connect)（2026-10-30 使用者指定）：**
  - 開跑前，在 BT 管理裡把要用的耳麥「自動連線」打開：`POST /api/bt/trusted/auto_connect`，body 為 `{"mac": "<耳麥 MAC>", "auto_connect": true}`。
  - 原因：兩輪測試之間空檔太久，耳麥會進入睡眠然後關機（10-29 20:48 RichChipAN 就這樣關掉）。一旦關機，只能請人到現場重新開機。
- **喇叭出聲、藍牙耳麥的自測只在晚上 19:00 到隔天早上 07:00 做（2026-11-02 使用者指定，取代原本的午休規則）：**
  - 白天 07:00–19:00 不跑任何「PC 喇叭放音」或「用藍牙耳麥收音」的測項（使用者白天會切換 PC 音源、使用耳麥）。
  - 白天仍可做其他工作：數位直送 e2e（null-sink，不出聲）、離線重放、分析、改程式、寫文件。
  - **例外（2026-11-13 14:08 使用者）：** 藍牙耳麥（RichChipAN）已和 Pi、GS3 喇叭一起放在小房間，**白天也可以測藍牙**——用 .228 的 GS3 喇叭播、耳麥收音（run_suite.py `--play-sink` GS3 `--source` 藍牙節點）。14:12 使用者：**不再做「PC 喇叭→藍牙耳麥」的測試**（耳麥已不在 PC 旁），藍牙一律用 GS3 喇叭測。
  - 開跑前確認 PC 音源輸出是靠近耳麥的喇叭，並看前 30 秒的即時逐字稿有沒有正常內容；只出現重複的幻覺句（例如「I'm a little bit of…」）就代表沒收到聲音，立刻取消。
  - 錄音進行中，不要在 Pi 上跑任何評估或計算。
- **累積 3～5 個 commit 就自動 push（2026-10-30 使用者指定）：**
  - 本機累積 3～5 個已驗證的 commit 時，不必再問，自己找空檔推上 GitHub (origin) 與 GitLab (gitlab)。
  - 空檔：沒有在錄音、也沒有在跑會用到電腦的測試時。
  - 2026-11-03 起用 Desktop Commander MCP 在 repo 根目錄（Windows 為 F:\14_prj_raspi5_localnote_asia）直接跑 `git push origin main`、GitLab 改走 `git push relay main`（11-24 起，見第 2 節；先設 `GIT_TERMINAL_PROMPT=0`、`GCM_INTERACTIVE=never`，出現帳密提示就停下來問）；不必再搶畫面開 Git GUI。
  - 推完回報推了哪些 commit、兩邊是否都成功。
- **No Placeholders:** 嚴禁留下 `// TODO` 或未完成區塊，程式碼產出必須完整且可執行 (Production-ready)。
- **Error Handling:** 顯式錯誤處理 (Explicit Error Handling)，嚴禁使用 bare `try: ... except: pass`。
- **Async First:** 涉及 I/O (網路請求、DB) 一律使用 `async/await`。

---

## 2. 遠端版本控制與推送規範 (Git Remotes & Push Workflow)

本專案配置有 GitHub 與 GitLab 雙遠端倉庫，任何程式碼更新必須保持雙端同步：

- **GitLab (主倉庫 / Remote: gitlab):**
  - URL: `http://andrew.lee@gitlab.mytekcentral.com:8081/andrew.lee/pi5-hailo-localnote-asia.git`
  - 授權身分: `andrew.lee`
  - 推送指令（2026-11-24 起，Andrew 同意）：**經 Mac 中繼站** `git push relay main`（remote relay＝`andrew@100.64.0.3:git/pi5-hailo-localnote-asia.git`，中繼站轉推 GitLab；`remote.gitlab.pushurl` 設成 `NO-PUSH-use-relay` 防呆）。拉照舊 `git fetch gitlab`。
- **GitHub (Remote: origin):**
  - URL: `https://alntu2@github.com/leemailto2008/pi5-hailo-localnote-asia.git`
  - 授權身分: `alntu2` (Windows Credential Manager / PAT)
  - 推送指令: `git push origin main`
- **歷史相容倉庫 (Legacy Remotes):**
  - `origin-legacy`: `https://alntu2@github.com/leemailto2008/pi5-llm-localnote.git`
  - `gitlab-legacy`: `http://andrew.lee@gitlab.mytekcentral.com:8081/andrew.lee/pi5-llm-localnote.git`
- **一鍵雙推規範：**
  - 提交訊息遵循 Conventional Commits（`feat:`, `fix:`, `docs:`, `chore:`）。
  - 驗收完成後：`git fetch gitlab` → `git push relay main` → 約 10 秒後確認 `git rev-parse gitlab/main` 等於剛推的 sha → 才 `git push origin main`（GitHub 不能比 GitLab 新；Mac 沒有 GitHub 認證，GitHub 照舊 PC 直推）。
  - relay 規則：一次推一個 branch（本機名不同寫 `本機名:GitLab名`）；不准 `-f`／`--force-with-lease`／刪 branch／`--all`／`--mirror`／`--tags`；以前不推 GitLab 的 branch 也不推 relay。
    推了 1 分鐘 GitLab 還沒收到就告訴 dr，不要自己直推 GitLab；relay 掛了要急推，先問 dr 或 Andrew，同意才暫時 `git config --unset remote.gitlab.pushurl`，推完設回去。

---

## 3. 樹莓派主機環境與 SSH 連線資訊 (Raspberry Pi 5 Environment)

- **硬體平台:** Raspberry Pi 5 (raspi543: 16GB RAM / raspi678: 8GB RAM), Debian 13 (Trixie), kernel 6.18.50 (raspi543 於 2026-10-22 升級；Hailo 驅動 `hailo1x_pci` 走 DKMS)
- **網路 IP 位址 (兩台主機):**
  - `raspi543` 家用 Wi-Fi (STA): `192.168.50.229` (Web UI: `http://192.168.50.229:8000/`，Uvicorn 實際監聽 80，由 `pi5-port8000-proxy.service` 轉發)
  - `raspi678` 家用 Wi-Fi (STA): `192.168.50.228`（常處於熱點模式供測試人員使用）
  - 獨立熱點模式 (AP Mode): `10.20.0.1` (SSID: `raspi543_AI`, Web UI: `http://10.20.0.1:8000/`)
- **SSH 遠端連線 (Paramiko / OpenSSH):**
  - 主機: `192.168.50.228` (或熱點時 `10.20.0.1`)
  - 帳號: `pi`
  - 私鑰路徑: `~/.ssh/id_rsa_pi5`（Windows 即 `C:\Users\Andrew\.ssh\id_rsa_pi5`；環境變數 `PI5_SSH_KEY` 可覆寫，tools 下 cmd／sh 都讀它）
  - 連線命令: `ssh -i ~/.ssh/id_rsa_pi5 pi@192.168.50.228`
  - 工具：Windows 用 `tools/pi_run.cmd` 等；Mac／Linux／Git Bash 用同名 `tools/pi_run.sh`、`pi_push.sh`、`pi_pull.sh`、`pi_probe.sh`、`net_probe.sh`、`pull_feedback.sh`（2026-11-21 搬到 Mac 的準備）
- **遠端專案運行目錄:**
  - 主目錄: `/home/pi/code_dispatcher/`
  - 音訊快取 (RAM-Disk): `/dev/shm/audio_cache/`
- **核心 Systemd 服務:**
  - `pi5-dispatcher-api.service`: FastAPI 後端主服務 (Uvicorn 8000 port)
  - 重啟指令: `sudo systemctl restart pi5-dispatcher-api.service`

---

## 4. 核心架構決策與重大避坑記憶 (Critical Architectural Gotchas & Decisions)

### ⚠️ [重點一] 樹莓派 5 藍牙 mSBC 16kHz 硬體 UART 總線特性與音訊零爭搶 (Zero-Contention)
- **硬體物理限制:** 樹莓派 5 的藍牙晶片共用單一實體硬體 UART 串列總線 (`/dev/ttyAMA0`)。藍牙寬頻語音 (mSBC, 16kHz) 採用 SCO 通道，嚴格每 7.5ms 傳輸一幀。
- **嚴格禁忌 1 (禁止錄音中執行推論):** 
  - 錄音進行中（`is_recording == True`），**絕對禁止**在背景啟動 faster-whisper 或 CTranslate2 等 CPU/矩陣計算密集模型。OpenMP 多核心運算會引起記憶體匯流排與 CPU 爭搶，導致 `wireplumber` 錯過 7.5ms 時間窗口，噴發大量 `spa.bluez5.source.sco: decode failed: -3` 造成嚴重視訊碎裂與斷流。
  - **解決方案:** 錄音期間將 CPU 0/1 與記憶體頻寬 100% 獨占保留給音訊守護行程；待錄音結束退出 ffmpeg 後，再釋放全 4 核心（`cpu_threads=4`）進行高精度全軌 STT。
  - **2026-11-13 例外（實測）：** 即時稿 SenseVoice（`sv_worker`，綁 CPU 2、3、nice 10、2 執行緒）錄音中跑，藍牙 CVSD 10 分封包到達 99.9%、補靜音 0.1%（Whisper 100.0%／0.0%），沒變差，所以放行。**12-07 起 Qwen3-ASR 即時稿 (qwen_worker，同樣綁 CPU 2、3、nice 10、2 執行緒) 也是錄音中的 CPU 推論**：0.6B 藍牙 10 分封包到達 99.9%、decode failed 0 (`tools/qwen_asr/README.md`)；1.7B 當即時稿在藍牙 12-17 量過一次 (中文 10 分)：封包到達 99.9%、補靜音 0.1%、cer_num 潤稿後 1.21%，1 分平均負載最高 2.7、61 °C，但錄完還要等 1000 s 才轉完即時稿 (約 1.7 倍時長) → 不傷藍牙，只是太慢；沒有像 `PI5_LIVE_SV_ON_BT` 的開關 (12-10 P145 文件 #5)。其他 CPU 推論（faster-whisper、高精度稿、MacBERT、評估）錄音中仍禁止。
  - **SenseVoice＋語系自動的外語比對 (sv_lang_guard) 不讓第一段字等 Whisper (12-19，1ac4234／319fffb／3c8430e)**：SenseVoice 標 <|en|>／<|yue|> 的片要用 Whisper 比對，
    原本同步等 → 英文會議第一段字約 12 s。現在每場前 2 個要比對的片先出 SenseVoice 的字 (前兩票本來不可能換字，foreign_mode 要 ≥3 票)，第 3 個要比對的片再補比對＋當場比對；
    已判外語、錄音尾端不跳 (Mac P221 #1)。開錄先載 Whisper、錄音中閒置不放開 NPU (`stt_worker.hold`，`PI5_LANG_GUARD_HOLD_SEC`＝600；錄完／早退改回預設 10 s)，原本一場重載 4 次。
    .228 檔案直送 SV＋auto：en_short 第一段字 12.4→0.5 s、英法中逐字稿不變 (法文錄完照樣補換開頭 2 段)。
    外語模式一成立 (通常第 3 個要比對的片) 就在即時稿補換前面判外語的段落 (baa2a14；原本錄完才換，開頭外語後面中文的會議前兩段永遠不換)；補比對的票記那片當時的時間 (7108b2a)。
    錄音中補換只換外語模式成立前遺忘窗 (300 s) 內的段落 (6779272，Mac P223 #4；原本連 30 分鐘前的單片誤判也換)；錄完的補換照原規則。
    外層 finally 只收這場自己的 guard (`job_guard`)；收尾 hold(None) 和下一場開錄預載 hold(600) 用 `_GUARD_HOLD_LOCK`＋序號排隊 (P223 #1 #2)。
    開頭 DEFER_MAX 片標 <|ja|>／<|ko|> 的也先記下來、之後一起補比對 (12-21，8ddcef1，`EARLY_DEFER_LANGS`／`wants_early_defer`)：法／西文第一片 SenseVoice 常標韓／日寫亂碼 (「본, 그 소라 해.」)，原本沒比對過、外語會議成立後換不掉；.228 檔案直送 SV＋auto fr_short cer_num 8.86→3.34%、es_short 9.31→4.77%、開頭亂碼 0，ja／ko／en 逐字稿和改前一字不差 (日韓會議記下來的片不會叫 Whisper)。
    已知沒修 (12-21)：①SenseVoice 輸出被當底噪略過 (不進 live_segments) 的片，比對／補比對拿到 Whisper 文字也沒有段落可換 → 掉一句 (藍牙西文、馬來文各一次；.228 全部已存切片：SV 判底噪又有 Whisper 比對的 42 片，判外語的 37 片都是真句子、沒有片尾幻覺，掉了 25 片) → 提案 proposal/sv-noise-gap-insert (066f437，錄完是外語會議時照位置插回，`insert_foreign_gaps`；.228 檔案直送 7 語言逐字稿不變、藍牙馬來文第 1 片插回「…Topik pertama ialah latihan.」)，還沒合併；②只記開頭 2 片，藍牙馬來文前 6 片都標 ko 時第 3～6 片亂碼留著 → 提案分支 proposal/sv-early-defer-more-v2 (v3b 8e48cc0；最多 6 片，多記的片要觸發片判外語＋前面補比對的片已有 2 片判外語才補，其他情形 Whisper 次數＝8ddcef1；Mac P228／P230／P231 三輪審過；.228 檔案直送馬來文 13.52→5.76%、藍牙馬來文韓文亂碼 0)，還沒合併。12-21 晚兩個提案合成一條 `proposal/sv-foreign-start` (e928328，產品程式＝21702a9：加記片鎖＋Mac P232 插回前看前後段、插回搬到 save_live_asr 之前；Mac 5 輪審完；.228 v35 全套與 7 語言檔案直送驗過、藍牙馬來文成對 3 輪 cer_num 平均 17.15→9.76%)，等 Andrew 決定 (`.cc_scratch/verify/sv_foreign_start_decision.md`)。開頭標日／韓的片超過記片上限 6 (底噪片也佔名額) 時第 7 片起照舊留亂碼 → 疊在上面的提案 ⑧ `proposal/sv-foreign-overflow` (2c2327b：名額外的片只留音訊、錄完是外語會議才補比對；.228 v37 藍牙馬來文韓文亂碼 0／0／0；Mac P236／P237 審過；`.cc_scratch/verify/sv_foreign_overflow_note.md`)。外語會議裡 SenseVoice 標日／韓寫亂碼、Whisper 只寫不到 3 個拉丁詞的片 (判看不出來) 照留亂碼 → 再疊提案 ⑨ `proposal/sv-foreign-shortlatin` (353d8f0：只換字不投票、SenseVoice 原文 ≤3 字 (底噪長度) 不換；Mac P238 審過；實錄頻率低；`.cc_scratch/verify/sv_foreign_shortlatin_note.md`)。整疊 ⑦＋⑧＋⑨ .228 v42 藍牙 4 語言對現行 wer_num 馬來 −13.1、法 −4.0、西 −3.1、阿 −1.5 點。
    **語系自動 (產品預設) 的中文會議紀要慢 2.5 倍** (12-23 v43：SV＋auto 225 s vs SV＋zh 89 s；輪流模式開錄就卸 LLM 讓 Whisper 比對外語，錄音中不能預先整理、錄完重載 4B)
    → 提案 ⑩ `proposal/svauto-lazy-npu` (c8b6aff)：第一次真的要比對外語才停預先整理、卸 LLM、等卸完再載 Whisper；底噪 (≤3 字) 只記下不觸發，但用掉最後一個 DEFER_MAX 名額照樣觸發 (Mac P241／P242 零提前量)。
    中文 10 分紀要 225→76 s、外語逐字稿一字不差；`PI5_LANG_GUARD_LAZY_NPU=0` 回到現行。疊在 ⑦⑧⑨ 上的試併分支 `trial/stack-7-8-9-10` (6a6fd7b＋Mac 測試 924e9dc)；
    Mac P239～P244 審過 (P244 建議採用，P243 待)；給 Andrew 的組合決定稿 `.cc_scratch/verify/decision_combo_1223.md` (⑦⑧⑨⑩⑪＋①②③)。
    數位直送 (PipeWire) 的中文會議 SenseVoice 常把幾片國語標 <|yue|> (檔案直送 0 片)，⑩ 會為它卸 LLM (.228 v55 紀要 234 s)
    → 再疊提案 ⑪ `proposal/svauto-zh-yue-skip` (e1618d7＋Mac 測試 0b364f7)：前 5 片 ≥4 片 zh、文字國語樣 (沒拉丁／假名／諺文／粵語字) 的 yue 片不比對，連續上限 3、最近 8 片最多跳 3；
    v55 紀要 76 s、7 語言逐字稿一字不差；Mac P245～P247 審過 (P247 建議採用)；`PI5_LANG_GUARD_ZH_YUE_SKIP=0` 關。**測 ⑪ 要用數位直送** (scipy 重取樣做的檔案直送測資不重現)。
    USB 實際收音 (GS3 喇叭→USB 麥克風) 30 分也常有 1～2 片 (v58 3 場都有，⑪ 全擋、紀要 58～81 s；沒有 ⑪ 那場卸 LLM 327.7 s)。
    **整包 (⑦⑧⑨⑩⑪＋①②b③) 試併分支 `trial/all-1223`** (頭 ac13af4，本機)：Mac P248～P250 整合複審建議整包採用；期間修了詞彙寫回「臺」跨詞誤換 (`transcript_polish._TAI_WORDS`／`_TAI_RIGHT_WORDS` 查表，查表法的限制在決定稿) 與 ⑩ 帶進來的閒置保溫競爭 (保溫被錄音打斷不退避 600 s；.228 v62b 同一撞法 修正前 225.4 s → 修正後 73.5 s)。
    給 Mac 的補丁 EXPECTED_TREE 一律在線性 patch 鏈上算＋附四個子樹 hash；解測試檔衝突用 `git merge-file` 三方合併。
    12-24 第一次藍牙實錄 (v63／v64，GS3→耳麥 SV＋auto)：中文 10 分紀要整包 75.6 s vs 現行 228.5 s；外語 2 場平均 wer_num 比現行馬來 −18.4、法 −4.5、西 −0.5、阿 −2.2 點。
    疊在整包上的兩個候選 (本機、沒合併，說好整包後才接；落地步驟 `.cc_scratch/verify/to_andrew_all1223_landing.md`)：
    保溫空窗 `proposal/alt-warm-abort-on-all1223` (8f92657：閒置保溫送出前開錄就不送，`prewarm_hailo(should_abort=)`；Mac P251＋0081 抽查收齊)；
    ⑫ `proposal/sv-nospeech-garble` (74f487b：SenseVoice 標 <|nospeech|> 卻寫 ≥4 字假名／諺文的片當 ja／ko 先記下／留音訊，`PI5_SV_NOSPEECH_AS_JAKO`；
    v64 藍牙西文那片蓋掉一整句，.228 187 份切片只有 1 片)。
    Mac 審過的靜態測試會斷言 voice_pipeline 的呼叫寫法與 sv_lang_guard 的行號 (P242／P245～P248)：改這兩個檔先跑它們，新函式放檔尾。
    開頭記下的日／韓片補比對判支援時不投票、不留 Whisper 文字 (aeba900，Mac P228 低1)：原本日／韓文會議的支援票稀釋後面一段外語，高精度稿一片都不換。
  - **即時稿 SenseVoice／Qwen3-ASR 某片失敗時不退到 CPU (12-15，`voice_pipeline._live_npu_fallback`)**：原本那片走 `speech_to_text`，NPU 不能用就退到 CPU faster-whisper small；
    輪流模式下即時稿是 SenseVoice／Qwen3-ASR 時 LLM 整場占著 NPU，一定退到 CPU (.229 12-14 阿拉伯文藍牙 30 分 qwen06 有 8 片，同事回報「有 whisper-small、語系混英文」)。
    現在只試 Hailo Whisper，不能用就這片不出字 (ASR 欄「略過（…錄音中不改用 CPU 辨識）」)。.228 驗證：錄音中砍 qwen_asr_serve 兩次 → Qwen 25 段、略過 2 段、沒有 CPU。
    .229 那 8 片為什麼失敗沒查到 (.229 journal 重開就沒)：.228 同設定阿拉伯文 30 分 (輪流模式 qwen06) 檔案直送／藍牙／藍牙＋即時翻譯 zh 三場都 0 失敗 (落後 38／119／32 s，.229 那場 660 s)，Qwen 每片中位 6.7–7.1 s。
    稽核已存結果用 `tools/e2e/engine_audit.py <根目錄…> --strict` (P188，Mac)：拆 metrics.stt_engine 各引擎段數，即時稿 SenseVoice／Qwen 出現 CPU 辨識判「錯」、有略過「提醒」；改引擎標籤或 `LIVE_SKIP_LABEL` (要以「略過」開頭) 時要同步這支工具。
    e2e_*.json 的 metrics 12-20 (370cc57) 起才存 stt_engine／asr_language，之前的 e2e 結果稽核會全部「no_stt_engine」跳過 (status*.json 照常)；舊結果頂層的 stt_cpu_chunks 是 speech_to_text 的 log 計數，不只即時切片，不能拿來補判。
- **嚴格禁忌 2 (禁止錄音中執行 HCI 指令):**
  - 錄音期間**絕對禁止**呼叫 `hcitool lq`、`hcitool rssi` 或高頻 `bluetoothctl info` 輪詢。HCI 控制指令會直接阻塞 UART 佇列，導致 SCO 封包丟失引發斷流與 DC 偏移跳變暴音 (Transient Click Artifact)。
  - **解決方案:** 在 `voice_streaming.py` 實裝 `is_any_recording_active()` 全域守衛；API 端點若處於錄音中直接回傳記憶體快取。

### ⚠️ [重點二] 瞬態平滑帶通濾波器 (Bandpass Filter)
- ffmpeg 錄音參數固定採用 `-af "highpass=f=80,lowpass=f=7600"`，濾除 80Hz 以下低頻共振與 7.6kHz 以上的高頻階躍毛刺，杜絕末端暴音。

### ⚠️ [重點三] 零磁碟寫入原則 (Zero-Disk I/O)
- 音訊捕捉全數掛載於 Linux POSIX 記憶體磁碟 (`/dev/shm/audio_cache/`)，不產生任何實體磁碟 WAV/MP3 寫入 (0 Flash Wear)，極致保護樹莓派 MicroSD / NVMe 壽命。

### ⚠️ [重點四] 即時串流分塊轉譯與打字機動效 (Streaming STT & Speculative LLM)
- 單路 segment 切片錄音 (6s/chunk)，錄音結束後以 ffmpeg concat demuxer copy 合併母帶。
- **LLM 後端統一走 `code_dispatcher/llm_backend.py`**（2026-10-22 起）：`hailo`（hailo-ollama `127.0.0.1:11435` / `qwen3:1.7b` on Hailo-10H，CPU 歸零）優先，健康檢查 20s 快取，失敗自動退避 `cpu`（Ollama `11434` / `qwen2.5:3b-opt` → `qwen2.5:3b`）。環境變數 `PI5_LLM_BACKEND=cpu` 可強制切回。`/health` 回傳 `llm_backend` 顯示當前後端。
- 實測效能：Hailo qwen3:1.7b TTFT ≈ 0.6s、≈ 4.5 tok/s；CPU qwen2.5:3b-opt TTFT ≈ 0.2s、≈ 6 tok/s。**Hailo 版的價值是 CPU 零占用（藍牙零爭搶），不是速度。**
- 所有 LLM 呼叫一律用 `chat_complete / iter_chat_stream / achat_complete / aiter_chat_stream`，嚴禁再直接 `requests.post("…11434/api/generate")`。

### ⚠️ [重點五] 手機端 Web 控制台最佳化 (Mobile Responsive Web UX)
- **文字捲軸 (Scrollbar):** 語音轉錄與即時英文雙語卡片設定 `max-height: 165px; overflow-y: auto;`，並在 SSE 更新時自動 `scrollTop = scrollHeight` 平滑跟隨最新文字。
- **藍牙卡片折疊 (Collapsible Hub):** 支援一鍵折疊，收合時僅留設備名稱、連線狀態與 🔋 電量膠囊，狀態由 `localStorage` 持久化。
- **受信任耳麥清單 (Trusted Devices):** 支援多耳麥環境，每支耳麥可獨立切換「自動連線 (Auto-Connect)」開關，並支援指定耳麥手動連線與設為預設。

### ⚠️ [重點六] 藍牙耳麥掃描與配對：BR/EDR 專掃 + 單一會話 + 守護行程不得碰未配對裝置 (2026-10-22 實測)
- **症狀:** Web 掃描看不到 RichChipAN（iPhone 看得到）、配對回 500、耳麥一被「連線」就退出配對模式。
- **根因 1 — `scan on` 交錯輪詢:** HFP 耳麥走傳統藍牙 (BR/EDR)，`transport auto` 在 LE/BR-EDR 間交錯，8 秒窗口經常錯過；同一支耳麥的 BLE 分身（隨機位址 `C0:…`，名稱 `Air Shutter`）卻每次都看得到，使用者點它 → `trust` 成功 `pair` 失敗 → 留下幽靈。**一律用 `scan bredr`，未配對的 `(random)` 位址不列出。**
- **根因 2 — BlueZ 暫存設備即時清除:** discovery 結束後 `info MAC` 立刻 `not available`，分開呼叫 `scan` 再 `pair` 必失敗。**`scan → pair → trust → connect` 必須在同一個 `bluetoothctl` 會話內完成**（`BluetoothctlSession`，以 pty 驅動；plain pipe 會被 readline 全緩衝）。
- **根因 3 — 自動重連守護行程搶連:** `auto_reconnect_tick()` 對 `default_mac` 無條件 `connect`，耳麥一進配對模式就被它連上又斷開，直接踢出配對模式。**只對 `devices Paired` 的裝置重連；`_bt_exclusive` 鎖住期間（掃描/配對中）一律跳過。**
- **順序原則:** `pair` 成功後才 `trust`，杜絕 trusted-but-unpaired 幽靈。
- **除錯工具:** `tools/pi_run.cmd <ip> <script.sh>`、`tools/pi_push.cmd <ip> <local> <remote> [script.sh]`，輸出在 `tools/pi_probe_out/`（已 gitignore）。

### ⚠️ [重點七] hailo-ollama (0.5.1) API 相容性陷阱 (2026-10-22 實測)
- 只有 `/api/chat` 會遵守 system message；`/api/generate` 的 `system` 欄位被忽略。
- `keep_alive` 必須是整數或省略，Ollama 風格字串 `"24h"` → HTTP 500 `Value is NOT a Primitive type`。
- 回應沒有 `eval_duration / prompt_eval_duration`，TPS 必須在客戶端計時。
- **prompt 內含原始換行 / Tab / 反斜線 → HTTP 500 `Failed to render prompt (status=8)`**（它內部組 JSON 只跳脫引號）。`llm_backend._sanitize_for_hailo()` 把 `\n`→字面`\n`、`\t`→字面`\t`、`\`→`\\`，模型端會還原成真正的換行。
- 並行請求會在 server 端排隊（不會錯），但會拉長 TTFT。
- `curl` 測試務必帶 `-H "Content-Type: application/json"`，否則 oatpp 回 `No suitable mapper`。

### ⚠️ [重點八] 藍牙耳麥錄音靜音/破碎的真正根因：mSBC (EDR 2-EV3) 位元錯誤 → 強制 CVSD (2026-10-22 實測結案)
- **症狀:** 錄音檔 20–70% 樣本為數位零值（100–500ms 整段空洞），wireplumber 大量 `spa.bluez5.source.sco: decode failed: -3`，Whisper 輸出幻覺。
- **已排除（全部實測）:** CPU 爭搶、Wi-Fi 共存（含完全關閉）、PipeWire/bluez/核心版本、Hailo HAT（拆除仍壞）、PCIe Gen1/ASPM、sniff 模式、SCO 雙向保活、AFH 頻道圖、耳麥本身（iPhone 錄音乾淨）。
- **硬證據:** btmon 顯示 SCO 封包 1333/10s **一個不少**地到達主機；但開啟 Erroneous Data Reporting (`hcitool cmd 0x03 0x005B 01`) 後控制器標記 **65% 封包 pkt_status=1（資料損壞）**；payload 的 mSBC H2 標頭有 1–3 bit 隨機錯誤、SBC CRC 失敗。即此 CYW43455 ↔ 耳麥鏈路的 **EDR π/4-DQPSK (2-EV3)** 封包位元錯誤率過高，mSBC 只能走 2-EV3，解碼失敗即補零。
- **解法:** `deploy/wireplumber.conf.d/51-bluez-cvsd.conf` → `bluez5.enable-msbc = false`，HFP 固定 **CVSD（基本速率 GFSK EV3，8kHz）**。profile 名稱仍為 `headset-head-unit`，`voice_pipeline.ensure_bluetooth_recording_ready()` 不需修改。實測零值降至 2–20%，逐字稿恢復可讀。
- **2026-11-16 使用者決定（取代上一條解法）：不用 CVSD，直接用 mSBC 做到最佳。** `51-bluez-cvsd.conf` 不安裝（.228／.229 本來就都沒裝，藍牙一直走 mSBC，11-16 錄音中 `pw-dump` 確認 `api.bluez5.codec = "msbc"`；.228 BT30 實測到達 100%、掉包 0%）。之後藍牙收音的改善一律在 mSBC 上做。
- **注意:** `hcitool rssi` 對 BR/EDR 回傳的是相對黃金接收範圍的差值，不是 dBm；此板子回報值不隨距離變化，不可作為訊號強度依據。
- **殘餘限制:** CVSD 下仍有 10–20% 封包 `pkt_status=2`（無資料）→ 零值空洞最長可達 1s。這是該射頻鏈路的物理上限；要再改善只能換射頻路徑（USB 藍牙 dongle）或換耳麥。
- **除錯工具:** `tools/pi_scostat` 系列腳本（btsnoop 解析 H2 標頭/CRC/旗標）、`/tmp/analyze.py`（零值統計）。

### ⚠️ [重點九] 逐字稿品質量測與潤稿流程 (2026-11-12 實測，細節見 `claude_context/BIG_CHANGE_STATUS.md`)
- **看 `cer_num` 不要只看 `cer`:** fixture 參考稿數字寫國字（十月十一日、一千五百台），ASR 寫阿拉伯數字，舊 `cer` 有 3/4 以上是寫法差異。`tools/e2e/scoring.cer_num` 用 cn2an 統一數字後再算（Pi 要 `pip install --user --break-system-packages cn2an==0.5.24`）。
- **潤稿流程（`transcript_polish.polish_transcript`）:** 每段依序 → 會議詞彙（`apply_glossary`，使用者在網頁填的人名／公司／產品，同音就換）→ MacBERT4CSC（`PI5_POLISH_PRE_CSC=0` 可關）→ LLM（修同音字 CPU qwen2.5:3b／重新潤稿 Hailo）→ `accept_homophone_edits` 只收同音字與 1 字補字（對齊用 `edit_opcodes`）。
- **MacBERT 常用詞保護（2026-12-04，677504a）:** MacBERT 把常用詞改成同音非詞時退回（謝謝大家→大假、可以→可已、正式→正試；jieba 詞頻 ≥1000、新詞不是詞）。**Pi 要裝 jieba**：`pip install --user --break-system-packages jieba==0.42.1`（.228 已裝；沒裝就自動不做、不報錯，部署新盒子要記得）。`PI5_CSC_PROTECT_WORDS=off` 關。.228 A/B 改對 18→18、改壞 5→2。LLM 修同音字 (`_run_fix`) 也套同一套保護 (0c1d413；收 1 字補字時照 `edit_opcodes` 逐塊檢查，6779272)：.228 中文 10 分 14 段實際 LLM 輸出 收 2 處、退回 0 處。
- **程式裡不放測試詞表:** 專有名詞只來自使用者輸入的會議詞彙；`hailo_whisper/engine.fix_meeting_terms` 保留但不再往裡加測試資料的詞。
- **實驗選法:** 先在實錄 5 分／第二次錄／10 分選，再用新錄 10／30（／60）分確認；確認不過或只是持平但更慢就不採用（例：LLM 提示詞帶詞彙，慢 30% 又沒變好）。
- **高精度逐字稿結果**存在 `/dev/shm/localnote_state/refine_last.json`（RAM 磁碟），服務重啟後還在。
- **會後自動快修（2026-11-13，f4ab061）:** 高精度逐字稿完成後自動跑會議詞彙＋MacBERT（`transcript_polish.quick_fix`，`PI5_REFINE_QUICK_FIX=0` 可關）；`/api/refine` 的 `transcript` 是修正稿、`transcript_raw` 是原稿。**量測「原稿 → 潤稿」一律從 `transcript_raw` 起算**。會議詞彙存在盒子上（`GET／POST /api/glossary`；11-30 起存硬碟 `DATA_DIR/glossary.txt`，重開機留著）。
- **會議詞彙也用在紀要（2026-11-13，33c673c）:** `meeting_glossary.apply_to_text` 在紀要前套到即時稿（錄音中預先整理只套當段，整份 60 分要 0.3 s，錄音中不可每 10 秒整份重算）。
- **即時稿可選 SenseVoice（2026-11-13，4a462bc；15:14 使用者決定預設 SenseVoice）:** 網頁開關＋`/api/config/live_asr`（沒存過設定＝SenseVoice；這台沒裝 sherpa-onnx／模型就自動用 Whisper）；`sv_worker` 子行程綁 CPU 2、3。藍牙收音也可用（11-13 GS3 喇叭→耳麥 10 分：封包到達 100.0／99.9%、補靜音 0.0／0.1%，沒變差；`PI5_LIVE_SV_ON_BT=0` 讓藍牙改回 Whisper）。GS3 實測 cer_num 0.12–0.16 → 0.016–0.031。e2e 用 `stt_sv_ratio` 取代 `stt_npu_ratio`。
- **高精度稿辨識切段（2026-11-13，e19a919）:** 辨識在停頓處切 4–9.5 s 整段做（與即時稿相同），字依時間分回 VAD 句子給分說話人；VAD 句子（約 3 s）上下文太短，cer_num 0.05 → 0.03–0.04。`PI5_REFINE_ASR_SEGMENT=vad` 切回。
- **Windows pytest:** 預設暫存資料夾壞掉時，加 `--basetemp=.cc_scratch\pt_tmp_<時間>`（11-23 起 tests/ 在 Windows 可完整收集，不用 `--ignore`）。
  **PC 記憶體排班（11-23 dr）：** 這台 PC 同時跑讀卡器 co-sim 等 agent，可用 RAM 掉到約 2.1 GB 時 Claude Code 會停掉工作；PC 上跑 pytest／重放前一律用
  `bash .cc_scratch/tmp/with_l1_lock.sh "<做什麼>" <分鐘> <指令…>`（呼叫統一鎖工具 `F:\62_prj_my6601_cosim\tools\l1_lock.py --take／--release localnote` 拿 `R:\Temp\l1_exclusive.lock`、檢查 RAM ≥ 2.3 GB，拿不到就不跑；不自己判斷或刪別人的鎖），不要手寫判斷鎖的指令（11-24 手寫沒加引號、跑進 co-sim 的時段）。
- **PC → Pi 傳大檔:** scp 原樣傳 7 MB tar 會卡住，加 `-C`（壓縮）約 1 分鐘傳完。

### ⚠️ [重點十] 即時翻譯與譯文後處理 (2026-11-20～22 實測，細節見 `claude_context/BIG_CHANGE_STATUS.md` #59、#60)
- **網頁上叫「錄音中翻譯」(12-16 Andrew，015ea51)**：原本叫「即時翻譯」，和即時逐字稿、高精度逐字稿搞混，而且它是逐字稿那段出字後才逐段翻、比講話晚十幾秒到幾分鐘，不是即時的。
  網頁上看得到的字都用「錄音中翻譯」並寫明會晚；後端 API (`/api/config/live_translate`)、程式註解照舊。高精度逐字稿設定「關閉」時，輸出區那一塊也不顯示 (b1a6ca7)。
- **只用 Hailo**（錄音中不可用 CPU）；qwen3:1.7b 約 4.5 tok/s：中翻英一般語速追得上，快速 podcast、外語翻中文一定落後（硬體上限）。
- **數值對不上就保留原文**（寧可不翻也不翻錯數字）。保留原文多半是寫法問題，不是模型錯：「十0」「第1三個」「5萬3135」「80K」都已處理（`transcript_translate.prepare_source`／`number_values`）。
- **英文譯文的固定修正都在 `transcript_translate.postfix`**（數字、組長→Team Lead、職稱後人名轉拼音、姓名後中文職稱、常見商用詞、中文星期）；改完用 `.cc_scratch/ltr/residue_audit.py` 重放已存的 `*.live_tr.json` 看夾中文段數，並看有沒有改錯。
- **改任何文字後處理（紀要後處理、postfix、切段）都先跑 `python .cc_scratch/ltr/replay_diff.py <舊版 sha>`**（11-23）：已存的 100 場紀要（summary_raw＋transcript，64 場有 fixture 算 recap／topic／sections）、17,893 段英文譯文、464 場預先整理切點，列出改變與變差的場次；不用 Pi、不用 LLM。
- **紀要時間、會後翻譯時間會跳動**（同測資 podcast 紀要 36–50 s、en_long 65–133 s、英翻中 64–97 s）：多半是模型生成長度或對齊變動，先多跑一次再判斷是不是退步。
- **demo 暫時方案：Whisper 內建翻譯（2026-12-04，6727787）**：`bash tools/hailo550/switch.sh tr whisper|llm`（`PI5_LIVE_TRANSLATE_ENGINE`，預設 llm）。Whisper 只會翻成英文；SenseVoice 不能翻譯。8 s 切片實測 Small 快（RTF 0.25–0.32）但「十二萬」→ 12,000、人名亂；Medium RTF 0.56–0.69、金額對（`.cc_scratch/hailo550/RESULTS.md`）。輪流模式錄完 `drain()` 最多 20 s 再把 NPU 交給 4B。
- **.229 部署會被 Claude Code 權限檢查擋**：備好 `.cc_scratch/tmp/b1_run.sh <sha>`，請使用者用 `!` 執行。
- **Pi 上的測試排程腳本先 scp 再 `setsid nohup` 執行**，不要在 ssh 命令列裡用 heredoc 加 `&`：留下的 `bash -c` 外殼命令列含整份腳本文字，
  會讓其他腳本的 `pgrep` 忙碌檢查與 `grep "Wxx DONE"` 誤判（11-22 W38／W40 實際發生）。完成訊號 grep 要錨定行首（`^Wxx DONE`）。

### ⚠️ [重點十一] Hailo Whisper-Medium 的切片 (2026-12-03 實測，數字見 `.cc_scratch/hailo550/RESULTS.md`)
- **HEF 是 `whisper_medium_10s`**（`hailortcli parse-hef`：編碼器 1x1000x80＝一次只收 10 s、UINT8 量化）；論文原版是 30 s／浮點。輸出沒有 64 token 上限。
  掉句尾＝超過 10 s 被截掉，或講話貼到窗口尾端時 Whisper 自己漏字；片尾補靜音、片尾多帶 150／300 ms 都試過，會冒幻覺／重複迴圈，不採用。
- **現行切法**（每種都有對照實驗，改之前先重放比對）：
  Whisper-Medium 即時切片總表 (12-14 由程式印出；細節與依據見下面各條、tests/test_slicing_matrix_p143.py)：
  | 收音 | 3–7 s | 4–9.5 s＋引擎超過 7 s 切兩半 | 4–9.5 s 不切 |
  |---|---|---|---|
  | 數位／檔案直送 | 粵 韓 西 馬來 阿拉伯 | 中 (zh／auto) 日 法 葡 義 德 | 英 |
  | USB | 中 (zh／auto) 英 西 | 粵 日 韓 法 馬來 阿拉伯 葡 義 德 | — |
  | 藍牙 | 中 (zh／auto) 粵 日 韓 阿拉伯 | — | 英 法 西 馬來 葡 義 德 |
  葡、義、德文 (12-24 加的語系) 還沒量過切法，用預設 (＝沒量過的外語)。
  SenseVoice、Qwen3-ASR 即時稿一律 4–9.5 s (12-13 量過 3–7 s，各語言都有變差的份)。
  - 數位／USB：即時切片 4–9.5 s，引擎超過 7 s 切兩半 (40%–60% 找能量最低)；14 s 以上 `split_pieces` 切成每段 7 s 以內。
    例外 (12-11)：USB＋中文、西文、英文 (12-13) 3–7 s (`LIVE_CHUNK_LANGS_USB`)；數位／檔案直送＋韓、西、粵 (12-12)、馬來、阿拉伯 (12-13) 3–7 s (`LIVE_CHUNK_LANGS_DIGITAL`)。
  - 藍牙＋中文 (zh／auto)＋日／韓／粵 (12-11)＋阿拉伯 (12-13)：即時切片 3–7 s (`LIVE_CHUNK_LANGS_BT`)，引擎不必再切 (藍牙 10 分 10.83 → 7.96–8.56%)。
  - 藍牙＋其他外語：4–9.5 s、引擎不切兩半 (`live_split_override` → split_sec 0)；3–7 s 套到英法會差 2–3 個百分點 (12-03 同事 .229 回報)。
  - 英文 (任何收音)：引擎不切兩半 (12-04 1045aa6；FLEURS en 13.11 → 11.30%，4 場數位同母帶重放都變好)。
    不切時片尾講到一半，模型會把前面的話接成新的一句 → `engine.drop_repeated_tail` 拿掉 (1acc0a2；非中日韓、最後一句含前面出現過的連續 5 字)。
  - 單場 e2e 判不了切法 (同程式兩次 en_short CER 6.98／2.64%，差一句幻覺)；切法一律用同母帶重放比。
    藍牙實錄英文 en_long (Whisper-Medium) 同程式三場 S3 CER 0.16% (12-15)／1.11%／1.08% (12-17)，差在聽寫起伏 (new hires→neil hyers 這類)，同期檔案直送固定 0.07%。
  - **Andrew 12-10：切法一律用結果論、每格 (引擎 × 語系 × 收音) 取量出來最好的**；「看起來比較一致」不能當理由，沒量過的格維持現狀。
  - **Medium 對輸入極小變動的起伏 (12-10，檔案直送 10 分同一份音檔)**：只改音量 ×0.97～1.01、延遲 1／3 個樣本 (不改頻譜) 7 場
    S0 4.83–5.99%、S3 1.11–2.22%；低通 7.6 kHz／帶通／重取樣 4 場 S0 4.48–4.88、S3 1.31–1.66 (S0 差 −0.59、t≈3.7；S3 −0.22 看不出)。
    → 單場差 0.6 (S0)／0.5 (S3) 點以內都可能是抽籤；Medium 的切法、前處理要多份音檔或同音檔多種擾動取平均 (`.cc_scratch/stage_cer/PROCEDURE.md`)。
    SenseVoice／Qwen3-ASR 檔案直送同輸入輸出逐列相同。
  - **Qwen3-ASR-0.6B 即時切片長度 (12-10 離線重放)**：4–9.5／6–12／8–15 s 中文 10 分 2.52／2.52／2.37%、en_long wer_num 0／0／0.28% (717 字錯 0／0／2)，
    沒有一致的趨勢 (差 ≤ 0.25 點)，長片每段晚 3–8 s 出字 → 維持 4–9.5 s。
    (12-12 更正：原本記的 en_long 1.70／1.47／1.70% 是 qslice 用中文 num_norm 算英文，thirty／30、eight hundred／800 這種寫法差都算錯；英文要用 en_num_norm。
    Qwen3-ASR 英文片越長越常寫阿拉伯數字，但辨識沒有差別。)
  - **Qwen3-ASR-0.6B 即時切片 3–7 s vs 4–9.5 s (12-13 qlive，離線一片一片送)**：會議 zh10 2.47／2.52、zh5 3.06／3.27、zh15 2.90／2.76、ja_short 4.77／5.23、ko_short 7.87／8.22、yue_short 8.99／8.55、yue_talk 8.91／9.20%；en／es／fr WER 完全相同、ar WER 17.90／17.03%；不重複句 FLEURS ja 9.54／8.38、ko 6.47／6.06、yue 6.38／5.40%
    → 每種語言都沒有一致的方向 (中文 3 份會議 2 好 1 差；日韓會議和 FLEURS 相反) → 全部維持 4–9.5 s。
    **Qwen 對小擾動不敏感**：ja_short 音量 ×0.97／×1.01、延遲 1 樣本 三場輸出和原音逐位相同 → Qwen 的切法不能靠擾動湊場數，要多份不同測資 (Whisper-Medium 同樣擾動差到 0.6 點)。
  - **SenseVoice 即時切片 3–7 s vs 4–9.5 s (12-13 svlive，離線一片一片送，cer_num)**：數位會議 zh10 2.97／3.02、zh5 4.29／4.39、zh15 3.57／3.13、ja 2.92／3.38、ko 4.55／5.07、yue_short 8.33／10.53、yue_talk 7.04／8.05、en 0.80／0.09；不重複句 FLEURS ja 8.29／7.78、ko 8.79／7.48、yue 9.19／7.85；
    實錄母帶 (藍牙／USB) yue_short 11.62／11.18 (藍牙)、12.94／13.82 (USB)、yue_talk 10.34／10.34 (藍牙)、ko 6.64／5.42 (藍牙)、6.29／10.66 (USB)、ja 4.46／4.15 (USB)
    → 每種語言都有 3–7 s 較差的份 (粵語數位會議兩份都好很多，但藍牙 yue_short、FLEURS 較差) → 全部維持 4–9.5 s。
    (上面兩段的 cer_num 是沒帶 lang 的舊算法；用 `tools/e2e/cpu_slice_replay.py` (P181) 同樣帶 lang 重算，日韓絕對值變 (例 Qwen ko_short 7.87→2.80%)，3–7 對 4–9.5 的差值方向全部不變。之後量 CPU 引擎切法用 P181。)
  - **12-11 切法量測 (同母帶離線重放 S0，結果論、每格取最佳)**：
    - USB (GS3 麥克風) 中文 10 分三份母帶：3–7 s 7.80／7.25／8.71%、4–9.5 s＋切兩半 (原本) 8.96／10.17／11.13% → USB＋Medium＋中文改 3–7 s (`live_chunk_sec_usb`)
      12-16 再驗 (ab_decide，B 候選 vs A 現行)：12-15 晚新錄 3 份 USB 母帶×原音＋4 擾動 B−A −0.01 點 (7 好 8 差，各份方向相反)；12-10 三份補 2 擾動 6／6 A 較好 (+1.60)；合計 21 場 +0.45、B 較好 7 → 維持 3–7 s。。
    - 藍牙中文三份母帶 A／B／C 沒有一致贏家 (平均 8.39／8.26／8.39) → 維持 3–7 s；藍牙英文 C (不切) 最好＝現行。
    - 藍牙＋日／韓／粵 原本照「外語 4–9.5 s 不切」(12-03 只用英法驗過)：日 18.31 vs 3–7 s 9.85、韓 (統一音量) 18.21 vs 13.57、粵 21.58 vs 20.13
      → `LIVE_CHUNK_LANGS_BT` 加 yue／ja／ko。
    - 數位／檔案＋韓文、西文：FLEURS 原音＋4 種小擾動，韓文 5 場 3–7 s 全勝、平均 -4.66 點 (t≈-9.7)，西文 4／4、-4.80 點；差別多是長片整段漏掉
      → `LIVE_CHUNK_LANGS_DIGITAL`＝(ko, es)。中文 10 分 5 場只有 2 場較好 (-0.26) → 維持 4–9.5 s；馬來／阿拉伯只有單場，維持現狀。
    - FLEURS 真人朗讀 40 句原音 (檔案，單場 S0，A 3–7／B 切兩半／C 不切)：西文 WER 10.95／14.18／8.97、法文 14.26／17.89／14.35、日文 CER 14.51／13.71／18.93
      → 西文 A、C 都比原本 B 好 (A 已收；C 是候選，和 es_short 的結論相反，要擾動再比)；法文 FLEURS A／C 好、fr_short B 好 → 不改；日文 B＝原本。
    - 12-12 會議測資擾動 (原音＋4 種，pslice1212；FLEURS 有相鄰同句，以會議測資為準)：
      數位西文 es_short A 對 C 5／5 較好 (平均 -1.72 點、t≈11)、對 B 5／5 (-3.09) → 維持 A，C 候選不收；
      數位韓文 ko_short A 對 B 5／5 (-1.37、t≈3.5) → 12-11 只靠 FLEURS 改的 3–7 s 有會議測資支持；
      數位法文 fr_short A 對 B 3／5 較好、1 平手 (-0.91、t≈-1.4)，C 對 B 0／5 (+2.22) → C 不收，A 還不能定 (維持 B)。
      數位粵語 (Whisper 用 zh 解) yue_short A 對 B 5／5 (-2.81、t≈-11)、yue_talk 5／5 (-2.27、t≈-3.2) → `LIVE_CHUNK_LANGS_DIGITAL` 加 yue；C 對 B 1／5、3／5 不收。
      數位日文 ja_short A 對 B 2／5 (-0.43±2.25)、C 對 B 1／5 → 維持 B。不重複句 FLEURS (P170，單場)：西 A 8.22／B 9.08／C 9.85、韓 9.55／14.65／12.28、
      粵 15.85／15.99／13.32、法 19.1／16.6／13.97 (和 fr_short 相反 → 法文維持 B)、日 A 14.91／B 16.91。
      12-13 法日補 4 種擾動 (vol099／vol103／dly2／dly5，合計 9 場，pslice1212n)：fr_short A−B -0.89 (A 較好 5／9、B 較好 3、平手 1，t≈-1.7)、ja_short -0.41 (5／9、B 較好 3、平手 1，t≈-0.6) → A 有 3 場變差、不夠一致 → 數位法日維持 B。
      12-13 數位馬來／阿拉伯 (會議測資原音＋4 擾動，pslice1213a；原本只有單場)：ms_short 3–7 s 對 B WER 5／5 (-2.83 點、t≈-7.9)，C 5／5 (-2.10) 不如 A；ar_short WER 5／5 (-2.52)、CER 5／5 (-2.13、t≈-8.2)，C 的 CER 0／5 (+2.73) → `LIVE_CHUNK_LANGS_DIGITAL` 加 ms、ar。檔案直送實機 (c196246)：ms_short cer_num 4.02%、ar_short 9.20%，切片都 ≤7 s。
      (重放腳本 reslice_replay.py 的 WER 原本只認拉丁字母，阿拉伯文字全被丟掉、ar_short 只剩 13 個「字」；12-13 改成 Unicode 字，同 tools/e2e/stage_cer。)
    - 12-12 晚藍牙＋會議測資 (GS3 喇叭→耳麥母帶，原音＋4 擾動，A 3–7 s vs C 4–9.5 不切，`tools/e2e/ab_table.py --pairs A:C`)：
      韓文 ko_short A 5／5 較好 (-4.30 點、t≈-4.8) → 藍牙韓文 3–7 s 有會議測資支持；
      粵語 yue_talk A 4／5 (-1.72) 但 yue_short C 5／5 (A +0.52) → 方向相反，10 場平均 A -0.6；改回 C 會讓 yue_talk 變差 → 藍牙粵語維持 3–7 s。
      同場藍牙 SenseVoice 即時稿 (服務 953cca6)：粵語「系→係」生效 (yue_talk 系 6 剩系統／系列、係 15)。
    - 12-13 藍牙＋馬來／阿拉伯 (GS3→耳麥母帶，到達 99.9／99.8%，A vs C)：阿拉伯 ar_short WER 5／5 (-2.76 點)、CER 5／5 (-3.12、t≈-5.4) → `LIVE_CHUNK_LANGS_BT` 加 ar；馬來 ms_short WER +0.08 (較好 1、較差 2、平手 2)、CER 5／5 -0.76 → WER 沒變好，維持 4–9.5 s 不切。藍牙實錄 (2ddd469) ar_short cer_num 14.23%、切片 ≤7 s。
      藍牙阿拉伯改 3–7 s 後的實錄 (12-13 19:0x) 14.23%，只略好於舊切法實錄 14.33：那份母帶重放 A 15.59／C 16.65% → 是那份錄音難，不是產品路徑；另錄 2 份實錄 12.20／11.91%。4 份藍牙母帶 C:A 合判：20 場改回 C 較差 17、較好 2、平手 1 (WER 平均 +1.69 點；用數字正規化的 wer_num 重算 USB 英文也一樣是 A 5／5) → 維持 3–7 s。
    - 12-13 夜 藍牙＋西文 (GS3→耳麥 es_short 2 份母帶，到達 100／99.7%，A vs C 現行) 10 場：A WER 8 好 2 差 (-2.16 點；數字正規化 wer_num 同樣 8／2、-1.93)；母帶 1 是 5／0、母帶 2 是 3 好 2 差 → 有變差，維持 4–9.5 s 不切。
    - 12-14 凌晨 藍牙＋英文／法文重驗 (12-03 用原始 WER 定不切；這次 GS3→耳麥母帶 en_short 2 份、fr_short 3 份，原音＋4 擾動，數字正規化 wer_num)：英文 10 場 3–7 s 4 好 5 差 (+1.61) → 維持不切；法文 13 場 7 好 6 差 (母帶 1 是 5／0、母帶 3 是 0／3，各份方向相反) → 維持不切。
      藍牙阿拉伯用數字正規化 wer_num 重算 4 份母帶 20 場 9 好 10 差 (cer_num(lang) 20／0、原始 WER 17／2)，三種量法不一致。P182 (Mac) 查明：Whisper 在長片 (C) 較常把數字寫成字 (藍牙 C 數字詞 110／數字 159，A 87／199)，參考稿用數字，原始 WER 和 cer_num (ar 不在 CER_NUM_LANGS、不統一數字) 都把寫法差算成錯 → **阿拉伯文以 wer_num 為準** (原始 WER 另有母音符號切碎詞的問題)；wer_num 下 3–7 s 和 4–9.5 不切沒有差別 (序數修正後 10／10) → 維持 3–7 s (出字較快)。lang_num_norm("ar") 序數十幾「الخامس عشر」誤換成「الخامس 10」，修正另開 P182b。
      P182c (12-14)：日期「الثاني من سبتمبر」(70 場有 56 場這樣寫) 統一成「2 سبتمبر」後重算，藍牙 A:C 9 好 10 差、數位 A:B 5／0、USB A:B 4 好 1 差 → 方向都不變。
    - 12-13 USB (GS3 麥克風)＋外語 (GS3 喇叭→USB 麥克風母帶，原音＋4 擾動，A／B (現行 4–9.5＋切兩半)／C 不切)：西 es_short A WER 5／5 (-1.51、t≈-4.5)、CER 5／5 → `LIVE_CHUNK_LANGS_USB` 加 es (USB 實錄 es_short cer_num 2.71%、切片 ≤7 s)；
      韓 (A 平均 ±0)、日 (A 2／5)、法 (A WER 4／5 但 CER 1／5)、馬來 (A 3／5、原音 +1.62)、阿拉伯 (A 4／5、1 場 +1.22) → 維持 B；不切 (C) 每格都有變差的場 (馬來 C 4／5、原音 +0.81)。
      粵 yue_short＋yue_talk 10 場合判 (ab_decide --group) A−B -0.75 (7／10、2 場變差) → 維持 B。判定可用 `tools/e2e/ab_decide.py` (P178；現行放右邊，例 --pairs A:B)。
      英文 en_short (12-13 晚補錄；英文現行＝C 不切) A−C WER 5／5 -4.27、CER 5／5 -4.46 (ab_decide 採用)、B−C +1.72 → `LIVE_CHUNK_LANGS_USB` 加 en；USB 實錄 en_short wer_num 0.00%、切片 ≤7 s。藍牙英文不動 (12-03 en_long 不切較好)。
    - 藍牙日／韓／粵的擾動 (pslice1211)：日 5／5 -8.12 (t≈-16)、韓 5／5 -4.59 (t≈-9)、粵 4／4 -1.86 → 都改 3–7 s。
  - **喇叭播的測資音量要統一**：FLEURS 照原音量接時韓文段 RMS 中位 -48 dBFS，藍牙 SenseVoice CER 31.6% (統一音量後 7.68%＝檔案直送)；
    e2e／run_suite 有 --play-sink 時 `tools/e2e/audio_level.py` 會先量 (段中位 < -30 或最小聲 10% < -32 印警告，P160b；12-25 由 -38 收緊：德文 FLEURS -37.7 沒警告，藍牙錯字集中在小聲那 9 句)。喇叭播 FLEURS 一律用 `*_n20.wav`。
  - **FLEURS 40 句接成的測資有大量相鄰同句，判不了長片 (12-11)**：同一句由不同人連念 2–3 次 (西文 40 句只有 16 句不同、24 處相鄰同句；日 20 句、粵 19 句、韓 28 句不同)。
    片一長，同一片裡出現重複句，模型只寫一次 → 算成漏字 (Qwen3-ASR-0.6B 西文 FLEURS 15–25 s 片 12.63% vs 4–9.5 s 1.71%，少 11 句次；換成不重複句 FLEURS 後 15–25 s 1.53% vs 4–9.5 s 1.72%)。
    比片長、切法時看會議測資 (zh10、en_long、*_short)；FLEURS 只當參考，結論和會議測資不一致時以會議測資為準 (`.cc_scratch/verify/pslice_dup.txt` 算漏掉的是重複句還是單次句)。
- **12-13 夜：用新量法重算 12-11～12-13 的切法決定** (`.cc_scratch/verify/rescore_wernum.py`：中日韓粵 cer_num 帶 lang、拉丁／阿拉伯 wer_num 數字正規化)：數位 韓／粵／西／馬來／阿拉伯 3–7 s、數位 日 維持、USB 西／英 3–7 s、USB 韓日法馬來阿拉伯粵 維持、藍牙 韓／粵 3–7 s，方向全部不變；只有藍牙阿拉伯在 wer_num 下平手 (見上)。
- **只在一種語言／收音驗證過的切法不要推到全部**：12-03 a429d1b 只用中文驗證就套到所有語言，同事英法 WER/CER 變差 3–5%。
  改切法時至少驗中文＋一個外語、數位＋藍牙；量法用同母帶重放 (`.cc_scratch/hailo550/reslice_replay.py`) 與 FLEURS (`.cc_scratch/fleurs/`)。
- **對照論文**：FLEURS 中文 200 句 CER (轉簡體) 12.49% vs 論文 Medium 12.1%；模型原始輸出繁簡混用，照論文算法 23.8%。
- **Whisper 後處理開關 (12-04 P65／P67，Mac 審查＋.228 實錄量)**：小聲放大 (RMS −70～−55 dBFS、VAD 有語音) 預設要片內語音佔 3 成
  (`PI5_WHISPER_QUIET_MIN_SPEECH_RATIO` 是比例 0–1，設 1 等於幾乎都不放大；0／false／off／no 關)；片尾字樣 (Thanks for watching／字幕提供) 只在句尾刪；`drop_repeated_tail` 維持 n=5、
  有句點也刪 (R1a／R1b 實錄會漏刪重複幻覺)。紀要：`PI5_SUMMARY_EN_OWNER_NAMES` (人名白名單＋前後文) 與
  `PI5_SUMMARY_FIX_BULLET_WEEKDAY` (摘要錯星期照待辦表更正) 預設開、設 0／false／off／no 關 (P80 三個開關同一套)；R4 近似重複核心名詞 (`PI5_SUMMARY_EN_NEAR_DUP_CORE`) 不開。
- **USB 收音很小聲、小聲放大上限 (12-18／19，742590d)**：GS3 USB 麥克風的語音片每 5 秒中位 −45 dBFS (檔案直送 −25、藍牙 −16)，Whisper 走 USB 比檔案直送差 4–5 點的主因 (整份 loudnorm 重放 USB 中文兩份少錯 1.0／1.4，藍牙沒幫助)。
  `PI5_WHISPER_QUIET_MAX_RMS_DB` 設放大上限 (沒設＝−55，原本行為)；−35 幾乎只動到 USB (外語母帶每 5 秒窗：USB 526／533 在 −55～−35，藍牙 260／262、檔案 270／271 在 −30 以上；中文 10 分藍牙重放逐字相同)。
  USB 中文 10 分兩份單場 −0.40／−0.86，但外語 9 份 × 原音＋4 擾動 (`.cc_scratch/verify/matrix_1217.md`) 粵語兩份方向相反 (yue_talk 4／5 變差)、韓法西英持平 → **預設不改**，開關留給之後實驗。
  前處理 (afftdn 降噪、帶通 300–3400、濾 1k／2k) 藍牙＋USB 4 份都沒有一致變好 (降噪平均 +3.07 點)，不用。
  **小聲放大的 VAD 看放大後的音訊 (12-19，開關 `PI5_WHISPER_QUIET_VAD_ON_GAIN=1`，預設關)**：原本 VAD 看原始音訊，小聲錄音 (母帶平均 −62 dB) 幾乎判不出語音 → 不放大 → 選 Whisper 時整段沒字；
  開著重放：那份 有字片 0→44、cer 1.00→0.82，USB／藍牙／檔案 5 份逐片不變；但合成「零星點擊＋白噪」(−70～−55) 放大後 4/60 片被判成語音 (原本 0)，Whisper 冒幻覺 (「我會在你身上做到的」「I'm sorry…」)，
  峰值因數等特徵分不乾淨 (只對合成點擊調的門檻怕過度擬合) → 先預設關 (fae64db 一度預設開，12-19 晚改回)。白噪／粉紅／棕噪／50–60 Hz 嗡聲／1 kHz、270 Hz 固定音 0/420 不受影響。
- **改 STT 後處理先掃 .228 全部原始輸出**：`tools/risk_options_replay.py` 或 `.cc_scratch/hailo550/postproc_diff.py`，根目錄
  /home/pi/hailo550、/home/pi/ln_e2e、/home/pi/fleurs (約 3,665 片；只讀 *.live_whisper.json 的 wraw 會漏掉 raws／raw 欄位的實錄片)。
  別把 pytest 暫存放在這些目錄底下 (會混進測試資料)。
- **.228 的 /tmp 是 4 GB tmpfs (RAM)**：轉大量 wav 等大檔放 /home/pi (12-04 44 場藍牙長錄音轉 wav 3.8 GB 塞滿 /tmp)。
  只帶變動檔部署用 `.cc_scratch/tmp/mk_chg.sh <sha> <檔案…>` 打包 (一定含 build_info.py，否則 Issue／版本停在基底 commit)。
  12-04 起包裡自動附 `release_info.json` (網頁「🏷️ 版本」：commit、還沒進 git 的改動、和上一版的改動；`tools/ci/make_release_info.py`)：給 `REL_HOST=<盒子 IP>` (或 `PREV=<sha>`) 才列和那台目前版本之間的改動；`.229` 的 `b1_run.sh` 自己讀。

### ⚠️ [重點十二] 語音辨識四種引擎可選＋Qwen3-ASR 在 CPU (2026-12-07，細節與數字見 `tools/qwen_asr/README.md`)
- **Andrew 12-07 決定（取代 11-30「中粵日韓固定 SenseVoice、其他外語固定 Whisper」）：** 即時稿、高精度稿各自可選
  `whisper`（Hailo Whisper-Medium，NPU）／`sensevoice`／`qwen06`／`qwen17`（Qwen3-ASR-0.6B／1.7B，CPU），語系不綁定引擎。
  唯一的例外是引擎不支援的語系（SenseVoice＋ms）改用 Whisper；**選 SenseVoice（預設）時依語系預設改用量出來較好的引擎**（`asr_language.SV_LANG_ENGINE`：韓法西阿 → Qwen3-ASR-0.6B，依據 `.cc_scratch/verify/engine_default_proposal.md` 三種收音矩陣；葡義德 (12-24) 也是，依據 `.cc_scratch/verify/eu_lang_decision.md`；這台沒裝 Qwen 退 Whisper）。規則在 `asr_language.live_engine_for`、
  `refine_transcript.resolve_refine_engine`；設定 `/api/config/live_asr`、`/api/config/refine_asr`。**測試腳本要同時設引擎和語系。**
- **語系 × 即時稿引擎矩陣 (12-17，d46b51f，檔案直送、語系固定、每格 1 場、測資 2–4 分)**：CER (中日韓粵 cer_num(lang))／WER (其他 wer_num)，SenseVoice／Qwen0.6B／Qwen1.7B／Whisper-Medium：
  中 3min 1.62／1.29／1.13／3.39、英 en_short 0.37／0／0／0.37、日 2.62／4.77／1.23／7.23、韓 5.07／3.15／0.87／2.45、粵 yue_short 8.77／7.24／4.39／12.28、yue_talk 6.03／7.18／4.31／32.47 (Whisper 用 zh 解寫成國語書面字)、
  法 —／5.23／4.53／8.01、西 —／2.07／2.07／2.41、馬來 —／10.08／4.84／6.05、阿 —／11.35／4.80／14.41%。錄完多等 (中位) 0.6／10.6／約 290／5.1 s。
  重出：`.cc_scratch/stage_cer/mx1217.sh <deploy>` (36 場約 2.7 小時) → 在 .228 用 `git archive HEAD tools/e2e code_dispatcher` 解開的樹跑 `.cc_scratch/verify/engine_lang_matrix.py <結果根目錄> --pivot`。
  **中文評分要有 OpenCC**：PC 沒裝 opencc，`scoring.to_tw` 什麼都不做，參考稿的「台」對不上產品輸出的「臺」(OpenCC 轉的)，中文／粵語 CER 會多算 0.3–1 個點 (12-17 先在 PC 算錯：中 3min 2.26／1.94／1.78／4.04)；
  .228 的 `deploy_*` 目錄是一路只換產品檔複製下來的，`tools/e2e/scoring.py` 可能是舊版 (12-17 少 P182c 阿拉伯文日期統一，ar WER 多算約 2 點)。評分用 HEAD 的 tools＋有 OpenCC 的環境。
  藍牙版 (12-17 晚，GS3 喇叭→耳麥，46bc605，到達 99.6–100.0%、補靜音 ≤0.64 s)：中 3min 2.58／1.94／0.97／8.72、英 0.37／0.37／0／1.50、日 2.92／5.54／2.15／14.62、韓 4.72／6.99／2.10／3.85、
  粵 short 9.87／12.28／6.58／19.96、talk 7.18／5.60／4.45／43.25、法 —／4.88／4.88／22.30、西 —／4.83／2.07／6.21、馬來 —／7.66／6.05／6.85、阿 —／16.59／7.42／30.13%
  → Whisper 走藍牙約差 2–3 倍 (整段聽錯／漏句，日文有一段影片式幻覺；.228 全部已存輸出只出現這 1 次，不加規則)，SV／Qwen 走藍牙只差一點。腳本 `.cc_scratch/stage_cer/mx_bt1217.sh`。
  Whisper 藍牙第二輪 (cd275dd)：中 6.14、日 9.85、法 14.63、阿 21.83、粵 talk 39.22% → 兩輪中位數 中 7.43、日 12.24、法 18.47、阿 25.98 (檔案直送 3.39／7.23／8.01／14.41)：穩定差約 1.5–2.5 倍、單場起伏大。
  SV／Qwen0.6B 也補第二輪 (12-18 00:5x) 後，藍牙比檔案直送平均差 SV +0.64、Qwen0.6B +1.30、Qwen1.7B +0.85 (1 場)、Whisper +5.26 點 (`engine_matrix.py --compare file bluetooth`)。
  USB 版 (12-18 凌晨，GS3 喇叭→GS3 USB 麥克風，SV／Qwen0.6B／Whisper 各 2 場、Qwen1.7B 1 場，`.cc_scratch/stage_cer/mx_usb1218.sh`／`mx_usb1218b.sh`)：兩輪中位數比檔案直送平均差 SV +1.30、Qwen0.6B +1.42、Qwen1.7B +1.45、Whisper +4.67 點 (粵語、阿拉伯最多 +9～10)，和藍牙同一個樣子 (USB 比藍牙 −0.6～+0.7 點)；Whisper USB 兩輪很接近，藍牙兩輪起伏大；表在 `.cc_scratch/verify/matrix_1217.md`。
- **Qwen3-ASR：** antirez/qwen-asr（純 C）＋常駐程式 `tools/qwen_asr/qwen_asr_serve.c`，服務端 `qwen_worker.py`。
  2 執行緒綁 CPU 2、3（4 執行緒沒有更快，溫度多 12 °C、會到 75 °C）。0.6B 耗時約音檔長 0.83–0.95（可當即時稿，落後約 6 s）；
  1.7B 約 1.9 倍（只適合高精度稿，當即時稿會越錄越落後）。不用 NPU：輪流模式下 LLM 整場留在 NPU。
  **新盒子要裝** `tools/qwen_asr/setup_qwenasr.sh`（沒裝時選單顯示「這台沒裝」，選了也會退回 Whisper／SenseVoice）。
- **高精度稿 Qwen3-ASR 重新辨識時合併切片 (12-12，`refine_transcript.REFINE_QWEN_GROUP_DEFAULT`)**：即時稿不是同一個模型時，相鄰切片合併成較長一段送
  (中文 15 s、英西法 25 s；日文和沒量過的語系不合併；`PI5_REFINE_QWEN_GROUP_S` 可覆寫，例 `zh=15,en=0`，設 0 全關)。靜音片照舊不送、也不併進前後的組。
  .228 qgab (1.7B，同一份 wav，不合併／15／25 s)：中文 10 分 cer_num 2.01／1.76／1.81% (要上下文的同音字改對)、英文 en_long 三組都 0.07% 但快 13%、
  數字較常寫成阿拉伯數字 (寫成字 85→36 處)；西法 short 的差別幾乎都是數字寫法 (quince、trente)；日文 1.23／1.85／2.92% 變差。分說話人 (cpCER) 不變差。
  實機重放用程式預設值：中文 1.76、英文 0.07、日文 1.23%，和上面對應格相同。
  Qwen3-ASR-0.6B 不重複句 FLEURS 片長 (12-12 qdist，4–9.5／8–15／15–25 s，cer_num)：西 1.72／1.59／1.53 (逐字 WER 4.88／4.59／4.40，錯處都不含數字)、法 5.06／4.22／3.66、日 8.38／8.66／8.15、韓 6.06／5.20／5.61、粵 5.61／6.03／5.26 → 西法長片好，和預設一致；日粵沒有趨勢；韓 8–15 最好但會議測資合併變差，維持不合併。
  cpCER 用 `scoring.cp_cer` (P174，12-12) 重算 (不合併／15／25 s)：中文 24.97／24.77／24.77、英文 7.79／6.04／5.40、日文 1.23／1.85／2.92、西文 10.04／11.36／7.33、
  法文 28.25／29.19／26.29、韓文 50.35／50.70、粵語 51.97／52.41 → 每格預設都是最好或並列最好。(PC 手寫的 qgroup_score 把說話人 0 當成空字串，當天記的 49.x／30.4% 作廢。)
  12-13 用帶 lang 的 cer_num 重算 (transcript_raw)：日 4.92／5.54／6.62、韓 4.37／4.90、粵 yue_short 10.09／11.84、yue_talk 18.25／18.25 → 日韓粵仍是不合併最好，預設不變。
- **粵語辨識稿的繫詞「系」換回「係」(12-12 P172／P172b，`code_dispatcher/yue_colloquial.py`)**：SenseVoice／Qwen3-ASR 粵語轉繁體後把「係」寫成「系」
  (OpenCC s2twp 不轉口語繫詞)。語系＝yue 一律換 (系統、系列、科系、直系親屬… 例外表除外；「關係」本來就是係，不列)；auto 只在粵語專用字夠多的片／句換
  (短段 ≥2 個或 SenseVoice 標 yue＋1 個；長段 ≥3 個且佔漢字 ≥1%；連續相同只算 1)。接在即時切片、高精度稿、母帶保底。
  .228：yue_talk SenseVoice／Qwen0.6B 各改對 11、改壞 0，yue_short 5／0；語系明確的中英日韓法西馬阿 0 改變；中文會議 auto 只有 1 個雜訊「囉」不改。
  服務實機 (c3a38e8)：yue_talk 即時稿與高精度稿 系 17→6 (剩系統／系列)、即時稿 cer_num 8.05→6.47%。
- **粵語「動詞＋返」寫成「反」(12-13 P172c，同在 `yue_colloquial`)**：剩反、傾反、總結反 (後面不是思省饋應映對覆而)、講反聲 → 返。.228 全部已存粵語輸出 (SenseVoice／Qwen3-ASR，數位／藍牙／USB) 這 4 種 30 多處全是「返」的錯；「擺反」「講反咗」(放反、說反) 有正確用法，不收。
  p172_replay 全部輸出：zh 等語系 0 段不同、多改的 2 段都改對。服務實機 (d7cbd68)：SenseVoice＋yue 檔案直送 yue_talk 即時稿／高精度稿 錯法 0、返 14 (＝參考稿 14)、即時稿 cer_num 6.47% (12-12 c3a38e8) → 6.03%；yue_short 錯法 0、返 1 (＝參考)。
- OpenCC s2twp 把「差情系統」(差勤聽錯) 轉成「差情繫統」：台灣用字修正加「繫統→系統」(`summary_utils._TW_FIXES`；.228 原始片重轉 91 片改對)。
- **中文辨識稿會議句型的「是」(12-20，`code_dispatcher/zh_text.py`)**：「待辦事項是／決議是／負責人是」的「是」常寫成 市／試／室／師／事 (.228 596 份逐字稿：待辦事項市 54、負責人事 11、決議試室市師 12，參考稿 0)。接在 `yue_colloquial.fix_for_language` 的 zh／auto＋母帶保底。**要看前後文才改** (第一版只用排除表，「待辦事項市值／決議試算／決議試營運／決議市場」都會改錯，3c9d108 改；Mac P224 再補，225f23e)：待辦事項市＋(常見姓氏開頭的人名＋職稱｜各部門｜各單位)；「X方面，」＋決議室／市／師／試＋排除常見真詞 (`_SHI_REAL`)；標點後的負責人事＋人名職稱。不查詞典 (jieba 第一次載入約 1 s，即時切片在錄音中跑)。.228 全部 JSON 14.3 萬字串改 193 處全對、已存逐字稿 cer_num 只變好。紀要層 `fix_decision_shi` 共用 `zh_text.DECISION_SHI_RE`。**改這類規則先自己補測真詞反例**，再掃全量字串。
- **日文辨識稿拿掉字之間的空白 (12-14，`code_dispatcher/ja_text.py`)**：SenseVoice 日文照 BPE 片段加空白 (ja_short 700 字 234 個)、Whisper 停頓處也留空白；只拿日文字之間、數字和日文字之間的空白，ます／です／ました／でした／ません／ください／ましょう 後面的空白換成「。」(句界)。接在 `yue_colloquial.fix_for_language` (ja，或 auto 看得出是日文)。CER 不看空白：已存日文輸出 38 檔有改、cer_num 都不變；檔案直送實機 (0ab4d28，SenseVoice) ja_short 2.62%、逐字稿空白 0。
- **日韓阿的標點寫法 (12-14)**：即時切片接縫原本一律補中文「，」(ko_short 6、ja_short Whisper 18、ar_short 24 個)；`summary_utils.live_join_sep／clean_live_segment` 加 language (語系或 auto 看文字：諺文→ko、阿拉伯字母→ar、日文→ja)：日文「、」(句末形後「。」)、韓文／阿拉伯文空白並保留半形「, 」；Whisper 後處理韓文／阿拉伯字母後的「, 」不再換成「，」；`ko_text.ko_punct_space` 在 SenseVoice／Qwen 韓文「습니다.오늘」「네,그럼」標點後補空白。中英照舊 (replay_diff 0 改變)。檔案直送實機 (a5f959a)：ja 全形逗號 18→0、ar 24→0、ko 6→0 (「네, 그럼」逗號保留、標點黏字 0，Whisper 與 SenseVoice 都驗)，分數不變。
  **改即時稿寫法規則 (標點、空白、接縫) 前後跑 `tools/e2e/punct_audit.py <根目錄…> --strict`** (P184／P184b，Mac)：e2e_*.json 的非中文全形「，」、日文字間空白、韓文標點黏字 (a／b／c 要 0)、阿拉伯逗號、連續標點；語系 metrics → fixture 名稱 (沒語系碼的 meeting_10min 等是中文) → 檔名 → 目錄。紀要裡出現、逐字稿沒有的數字用 `tools/e2e/minutes_num_audit.py <根目錄…>` (外語也算；12-20 修掉誤報：紀要標題的日期秒數、$800k／200M、1,500臺、「30 萬」空白、250–300M、e2e_vi／de 等不支援語系；.228 全部 1,227 份剩 zh 20、en 8、ja 4、fr 1，12 月 4B 的真錯 2～3 處都在 summary_raw 就錯，見 BIG_CHANGE_STATUS；12-20 晚加月份名稱對照 (逐字稿 سبتمبر／septiembre／septembre／September(ms) ＝紀要的 9，英文不收；也是一般字的 مارس／Mac／Mei／Jun／mars／mai／mayo 要緊接數字或前面是月份用語 (en mars、bulan Mac、en mayo、في مارس) 才算，Mac P228 低3)：ar 21→13，剩的是「週四前」推算成 4/9、4月1日與舊 Whisper-Small 時期編的 31/02/2023 這類真錯)。**外語 *_short 測資的議題／重點別名在 `tools/e2e/gen_lang_fixtures.py` 的 TOPIC_ANY／RECAP_ANY** (測資由它產生，`test_lang_fixtures_p163` 比對兩邊)；12-20 補了韌體「程式更新」、訓練「培訓／課程」、訂單「試單／注單／訂購」、Mary「Maria／梅麗亞」，外語會議中文紀要的 topic／recap 原本偏低 (ar_short topic 0.475→0.725)，比 12-20 以前的外語分數要用新測資重算。紀要生成迴圈寫滿同一數字 (同一數字連 20 個以上) 的條目會拿掉 (e273b0d，clean_summary_markdown 與長會議 _note_lines 兩條路)。摘要／決議黏在同一行的「- A：x - B：y」在 post_process_minutes 最後換行 (c338956，`split_glued_bullets`；只換行、不改選哪些條目：在選條目前拆會多佔名額擠掉別的議題，.228 625 場有 1 場變差，不採用)。待辦事項格「上線測試的部分／併單方面」定稿時去掉「的部分／方面」、事項格重複的負責人／時間 (「李協理週五回報交期｜李協理｜週五」→「回報交期」) 也拿掉 (1e8c07c `tidy_todo_topic_items`、4e360d9 `drop_todo_item_redundancy`；摘要／決議條目的「決議試／室／市／師」→「決議是」，1921924 `fix_decision_shi`，排除試行／試辦／試用／試驗／試點；都是挑完列才改字：抽待辦時就改寫會影響挑哪幾列，630 場有 35 場別的待辦列被換掉)。**紀要後處理的修正一律優先做成「定稿才改字」的最後一步**，改到挑條目／挑列之前的步驟要逐場比內容有沒有遺失。待辦事項去重複的負責人／時間那步，事項含假名 (日文) 整列不動 (35592bf：「木曜日までに…」原本被切成「までに…」；已存資料沒有日文待辦表，634 場比對與 Mac 都沒抓到)。**新增文字規則時，除了已存資料比對，還要自己補測日文／韓文／英文與真詞反例** (已存資料多是固定測資，量不出這類誤改)。同一段裡重複的佔位「- 無」只留一條 (38c2581；ko_short 決議段曾有三條；aeba900 起 None／N/A／なし／없음／「無。」也算佔位；b2ddfa0 起同一段不同寫法也只留一條、日韓佔位夾在真條目中間也拿掉)，跨段各自的「無」照舊保留。**改紀要後處理**：PC 跑 `.cc_scratch/ltr/replay_diff.py` (後處理鏈要和 post_process_minutes 同順序，工具啟動時自己比、不同會印 ⚠)，.228 再跑 `.cc_scratch/stage_cer/minutes_dump.py` 比全部已存紀要 (PC 只有 409 場，12-20 那場變差只在 .228 的資料裡)。
  (12-18 P211 起語系判斷：metrics → fixture 檔的 lang 欄 → fixture 名稱 → 檔名 (e2e_<N>min.json＝中文) → 已知目錄樣式 (meeting_／bt_／usb_／<引擎>_<語系碼>_、整段是語系碼)，共用 `tools/e2e/audit_common.py`。
  **改這幾支稽核工具的語系判斷，合併前在 .228 用全部已存結果比新舊版 `--json` 每檔的 lang**：P211 限縮目錄樣式時 7 份中文會議變 unknown，PC 和 Mac 的測試都看不出來。)
  即時切片清理 (`summary_utils.clean_live_segment`／`live_join_sep`) 有 P185／P186／P208／P212 性質 fuzz：改規則時「舊版對照組」要一起改並在 commit 寫明行為差異；負號只認「-數字」「-.數字」(12-18)。
- **法／西／馬來文即時稿的逗號 (12-15，`summary_utils.clean_live_segment`、`hailo_whisper/engine._pause_noise`)**：逗號旁邊是重音字母或 ¿ $ … 時原本換成全形「，」
  (「là，c'est」「sí，¿vamos」)，錄音中的即時稿 (網頁、即時翻譯原文) 看得到；定稿前 `_ascii_punct_if_english` 會換回 (短片少於 20 個 ASCII 字母不換回)。
  重音拉丁字母 (À–ɏ) 當成拉丁字母；語系 fr／es／ms／de／it／pt／id 時一邊是拉丁字母、另一邊不是中日韓字也用半形 (en 照舊)；引擎 `_pause_noise` 重音字母後也保留「, 」。
  檔案直送實機 (cc08ff5)：法西 podcast 6 分即時稿全形 0 (同一批原始片套舊版 5／6 個)；fr／es／ms_short 即時稿全形 0、分數和 12-14 相同 (8.01／2.41／6.05%)；
  .228 全部原始輸出 12,091 片引擎規則只改 1 片 (越南文，改對)。紀要的母帶保底那條 (即時切片為空) 也套 ja／ko 的 `fix_for_language`。
- **馬來文 (語系 ms) 印尼拼法改回馬來西亞拼法 (12-14，`code_dispatcher/ms_spelling.py`)**：Whisper 沒有馬來文解碼語言、ms 用 id 解，Qwen3-ASR-0.6B 也常寫印尼拼法。kamis→khamis、diskon→diskaun、percobaan→percubaan、tanda tangan→tandatangan、tanggung jawab→tanggungjawab (只收印尼文專用寫法；baru／sahaja 這種兩邊都通的不換；auto 不換)，接在 `yue_colloquial.fix_for_language` (即時切片、高精度稿) 與紀要母帶保底。.228 ms_short Whisper 重放 40 份每份 wer_num -1.61 點 (40／40)、Qwen 高精度稿 2 份 -2.22；FLEURS 馬來文 80 句真人語音沒有這些詞 (0 改變)；檔案直送實機 (f8905ea) wer_num 6.45%、印尼拼法 0。同時 Whisper 片尾幻覺加馬來文「Terima kasih kerana menonton!」(FLEURS ms80 2 處，wer_num 24.05→23.54%；規則同英文)。
- **Whisper 片尾幻覺加西日韓阿 (12-14，`hailo_whisper/engine.py` 的 `_OUTRO_CJK_RE`／`_OUTRO_INTL_RE`)**：¡Suscríbete (al canal)!／¡Gracias por ver (el vídeo)!、ご視聴ありがとうございました、시청해주셔서 감사합니다／구독과 좋아요…、اشتركوا في القناة；.228 全部已存輸出西 59、日 29、韓 105、阿 5 處，參考稿 0，多半在片尾、日韓前面沒有標點。只拿整句字樣 (西文要「¡…!」、韓文「구독」要接「좋아요」)。已存重放有拿掉的場次全部變好、0 變差 (會議 ja 19 場平均每場 -1.47 點、FLEURS ko 20 場 -1.83)；檔案直送實機 (4a38bf1) ja_short cer_num 7.23%、ko 2.45%、es wer_num 2.41%，片尾字樣 0。
  **改片尾字樣規則前後跑 `tools/e2e/outro_audit.py <根目錄…> --strict`** (P183／P183b)：依 strip_outro 四組列出已存輸出被拿掉幾次、參考稿誤刪 (要 0)、重建要等於 strip_outro。12-14 .228 全部輸出 (14,001 個 JSON)：latin 13、zh 29、cjk 160、intl 62 處，參考稿 0。
- **Whisper-Medium 的馬來文數位／藍牙改用 <|ms|> 解 (12-14，`asr_language.whisper_language(lang, model_name, usb)`)**：11-26 用 Whisper-Small 定的「ms 用 id 解」套到 Medium 較差。.228 ms_short 同母帶重放 (兩邊都套 ms_spelling＋片尾字樣，wer_num)：數位 id 較差 4／平 1 (+0.72 點)、藍牙 5／5 (+1.61)、FLEURS 馬來文 80 句 24.42 vs 23.54%；USB 9 場 id 好 4／差 5 判不了 → USB 照舊 id，Whisper-Small (NPU 共用) 照舊 id。檔案直送實機 (c362ab0) ms_short wer_num 6.05% (同場 id 6.45%)。**reslice_replay 的語系參數直接當 Whisper 語言 token** (之前的馬來文重放都是 <|ms|>)。
- **指定語言時 Qwen3-ASR 對沒人講話的片會硬吐一句**（中文「嗯。」、法文「Je suis un homme.」，長度不同吐的不同）；自動偵測時輸出空字串。
  → 指定語言而 Silero VAD 找不到語音的片改用自動偵測送（`qwen_worker.no_speech`）；不要改成直接跳過（VAD 會漏很小聲的真話）。
- **高精度稿子行程 import 不到 `config`**（在 `telegram_agent/`）：要給子行程的設定由主行程讀好、用環境變數帶進去
  （`PI5_REFINE_ASR_ENGINE`，`main._start_refine`）。12-07 第一場 e2e 就是少了這步，選 qwen06 卻照舊跑 SenseVoice。
- **Qwen3-ASR、Whisper 沒有逐字時間：** SenseVoice 認得的語系借 SenseVoice 的逐字時間（`refine_transcript.retime_tokens`，比對前兩邊統一成簡體：
  SenseVoice 的原始 token 是簡體）；其他語系才平均分（`spread_tokens`）。平均分會把句子切到別的說話人、把「十｜二月」拆開。
- **語系有兩個設定（12-07 Andrew 要能分別指定）：** 語音語系（這場錄音，`asr_language`）與高精度稿語系（`refine_asr.json` 的 `language`，
  預設 `follow`＝同錄音時）。不同時高精度稿不沿用即時稿、從母帶重新辨識。網頁上兩個語系選單各在「即時逐字稿」「高精度逐字稿」那一列的引擎左邊。
- **高精度逐字稿可以關閉（12-08 Andrew：只用即時逐字稿）：** 網頁「📄 高精度逐字稿」選單的「關閉」＝`POST /api/config/refine_asr` 的 `engine: "off"`。
  `off` 不是引擎：`refine_asr.json` 另存 `enabled`（引擎留著上次選的），`load_refine_asr_preference` 照舊只回引擎，要看開關用 `load_refine_enabled`／
  `load_refine_asr_setting`。關閉時整理完不自動做、`POST /api/refine` 回 409、`GET /api/refine` 的 `disabled` 是 true；
  少掉的是分說話人（CAM++）與會後自動修同音字（會議詞彙＋MacBERT）。**測試腳本開跑前要讀 `refine_engine`，是 `off` 就別等高精度稿。**
- **即時稿模型載入中提示 (12-16 Andrew)**：開錄後 `MeetingJobManager._warm_live_asr` 載入 SenseVoice／Qwen3-ASR 期間 `metrics.live_asr_loading`＝引擎名稱，網頁在語系標籤下顯示「載入中」，載完還沒出字顯示「等第一段」。
  Qwen3-ASR-1.7B 當即時稿：冷開機載入 63 s (檔案快取熱時約 30 s)＋第一片約 45 s 才出字，之後每片約 2 倍時長 → 只建議當高精度稿。
- **錄音母帶另存 (12-16 Andrew)**：波形卡「💾 另存全段」直接下載目前回放的 .ogg；「💾 另存選區」打 `GET /api/audio/clip?file=&start=&end=` (ffmpeg 在記憶體切、重編 Opus，檔名限 AUDIO_CACHE_DIR 的 `*.ogg`、區間 ≤4 h、錄音中 409)。
- **多人同時連線 (12-16 Andrew，a7a1ebd)**：網頁每個瀏覽器一個 id＋名稱，`/api/` 請求自動帶 `X-LN-Client`／`X-LN-Client-Name` (URL 編碼)、WebSocket 帶 `?cid=&name=` (`client_presence.py`)；腳本與舊頁面不帶＝「訪客」照常可用。
  `status.owner`＝這場是誰開始的 (`MeetingJobManager.job_owner`；推狀態一律用 `status_payload()`，不要再直接 `status.model_dump()`)；忙碌時 `/api/record`、`/api/regenerate` 回 **409** (原本 400)。
  錄音中藍牙 scan／pair／connect／disconnect／remove、網路切換、局部轉錄 (`/api/transcribe/region`，另外同時只跑一個) 回 409；
  舊的語音 API (`/api/voice/stream/start`／`record`／`record_and_transcribe`) 與會議錄音互相 409 (同一支麥克風)。開始／取消／提前結束／重新整理／改設定廣播 WebSocket `activity`、連線人數 `presence` (`GET /api/presence`；連線推播逾時被移除時只標 `presence_dirty`，由 `ws_telemetry_loop` 1.5 s 內補廣播，不在 broadcast 裡再 broadcast)。
  `/api/translate` 同一份紀要同時翻只做一次 (`single_flight`)；潤稿／逐字稿翻譯／高精度逐字稿已在跑時 409 寫是誰按的 (`SingleJob.start(..., by=)`、`_job_busy_detail`)。
  改版前的首頁留在 `/bak01` (`ui_bak01.html`，deploy_on_pi.sh 有裝)。e2e 帶 `X-LN-Client: e2e` (網頁顯示「e2e 自動測試」)。
  12-16 晚實測多人旁觀：PC 模擬 6 人 (`tools/ws_viewers.py <人數> <分鐘> [host]`，WebSocket＋錄音中每 2.5 s 打 /api/status，每人約 13 則推播/秒) 時錄藍牙 SV 中文 10 分，
  到達 99.9%、補靜音 0.1%、CER 在單場起伏內 (1.76% vs 同晚無旁觀 1.16%、前一晚 2.06%)，Pi 負載 0.2–0.5，推播／HTTP 錯誤 0；
  最吃 CPU 的 Qwen3-ASR-0.6B＋6 人旁觀也一樣 (到達 99.9%、CER 1.46% vs 同晚無旁觀 1.76%、前一晚 1.31%，1 分平均負載最高 2.9，沒降頻)。
  15 人旁觀 (SV) 也一樣：到達 99.9%、CER 1.66%，負載最高 1.45；15 人各收約 15,550 則推播、HTTP 368 次，錯誤 0、重連 0。
  30 分會議＋6 人旁觀 50 分 (12-17 凌晨)：到達 100.0%、cer_num 2.56%、紀要 83 s、錯誤 0；服務 RSS 605→688 MB (錄音中一次 +57 MB 後持平，錄完閒置不再長)；6 人各收約 43,500 則推播、HTTP 847 次，錯誤 0、重連 0。檔案直送 3 分連 5 場 RSS 715.4 MB 不動 (沒有每場累積)。
- **Qwen3-ASR 模型要完整才算可用**（`qwen_worker.safetensors_problem`）：antirez 的 `download_model.sh` 不續傳、斷線不報錯；
  .228 Wi-Fi 弱時 4.4 GB 下到一半就停，改用 `curl -C - --retry`（`.cc_scratch/qwenasr/resume_large_228.sh`）。
- **Qwen3-ASR 英文把數字寫成字（thirty seats、Twenty-two、six percent）**（12-08）：評分的事實比對要兩邊做 `en_num_norm`（`scoring.fact_hits`）；
  翻譯的「譯文多編數字」檢查要認連著的數字詞（`transcript_translate.en_compound_numbers`：twenty-two → 22、eight hundred thousand → 800000），
  不然「Twenty-two people」→「22 人」被當成多編、保留原文（.228 英→中 23 段保留 7 段；修正後其中譯對的 3 段通過，4B 把 80 萬譯成 800 萬的照樣攔）。
- **在 Pi 上離線打 LLM 的腳本要帶服務的環境變數**（12-08 兩次量錯）：`PI5_HAILO_MODEL=qwen3:4b PI5_HAILO_PROMPT_ESCAPE=0 PI5_HAILO_KEEP_ALIVE=1800`
  （`systemctl show pi5-dispatcher-api -p Environment` 看現行值）。沒帶會用預設的 qwen3:1.7b：量到的不是 4B，還會把 NPU 上的 4B 換掉，
  下一場錄音第一個 LLM 請求要重載 40–70 s。量完用 `journalctl -u hailo-ollama | grep "Got model"` 確認模型。
  連續測試之間也要等上一場的 LLM 工作做完（紀要後還會續翻尾端的即時翻譯）：12-07 一場英→中被前一場留下的請求占住 LLM 210 s，數字全部作廢。
  **改提示詞的 A/B，範例不要用測資裡真的日期／數字**（12-20）：分段筆記提示詞舉例「9月2日」剛好是測資的訓練日期，4B 會照抄 (工安事故日也寫成 9月2日)，「訓練日期 3/3 寫對」不能當證據；
  範例改「X月X日」這種佔位。量日期要同時數寫對、日月顛倒、編出來的日期、星期有沒有被推算成日期 (`.cc_scratch/stage_cer/ar_notes_audit.py`、`map_zh_cmp.py`)。
  離線腳本的輸出要 `print(..., flush=True)`：import 的模組若重設 `sys.stdout` (`.cc_scratch/ltr/replay_diff.py` 12-20 前會)，`PYTHONUNBUFFERED` 沒效，被 timeout 砍掉時結果全丟。
  在 Pi 上用 `pkill -f "<字串>"` 停自己的腳本會連 ssh 自己的 `bash -c` 命令列一起命中 (那條命令列也含這個字串)：用 `pgrep` 拿 PID 再 `kill`。
- **輪流模式量紀要時間，開錄前 LLM 要已經在 NPU 上**（12-10）：測試腳本把即時引擎從 Whisper 切成 Qwen3-ASR／SenseVoice＋固定語系後馬上開錄，
  閒置保溫（`main._alt_llm_keep_warm_loop`，60 s 看一次、載入 4B 約 70 s）來不及 → 整場 LLM 不在 NPU、錄音中不預先整理（設計上不在錄音中載入 4B）、
  錄完才載（journal「輪流模式要重新載入 LLM」）：.228 30 分 qwen06 紀要 610 s，開錄前 LLM 已在 NPU 上時 134.6 s（錄音中預先整理 5 段；12-07 133.4 s）。切完引擎先等 150 s 再開錄（`.cc_scratch/qwenasr/qwen_e2e.sh` 的 `WARM_WAIT`）。
  SenseVoice＋語系自動照設計錄音一開始就卸 LLM（要用 Whisper 比對外語），不用等。
- **數位直送同一音檔每場輸出不同，是測試的播放與收音對齊（12-09）：** e2e 的數位直送是 ffmpeg 播 16 kHz 音檔 → PipeWire 48 kHz null sink（一個週期 2048 樣本）→ 服務收 16 kHz；播放與收音開始的時間差每場落在幾種固定對齊之一。同一種對齊收到的聲音逐樣本相同、輸出逐片相同，
  不同種之間差不到一個樣本，模型輸出卻不同（.228 Whisper-Medium 10 分四種對齊 S0 4.53／4.58／5.04／5.04%、S3 1.46–1.76%；切點相同的片約 1/3 文字不同）。
  連跑 7 場母帶位移 +5／+4／+8／+5／+4／+8／+4：和重開服務、清檔案快取、模型重載、「當天第一場」都無關。
  要逐場比辨識結果（分階段報告）用**檔案直送** `run_suite.py --feed-file`（注入檔寫 `file:<wav>`，`voice_pipeline.capture_command` 用 ffmpeg -re 直接讀檔）：.228 Whisper-Medium 連跑兩場母帶逐樣本相同、93 片的切點與每片原始輸出全部相同。
  數位直送的場次用 `.cc_scratch/stage_cer/align_class.py` 分對齊類別、只和同一種比；單場差 0.5 個百分點以內不要當成程式造成。
- **改檔注意（Windows）：** Git Bash 的 `sed -i` 會把 CRLF 檔整份改成 LF、`grep $'\r$'` 的計數也不可靠；改工作區的檔一律用 Python 二進位讀寫。

---

## 5. 目錄與模組結構對照 (Module Directory Mapping)

- `code_dispatcher/`: FastAPI 後端 (`main.py`)、語音串流核心 (`voice_streaming.py`)、音訊記憶體緩衝區 (`voice_memory.py`)、LLM 後端選擇層 (`llm_backend.py`)、藍牙管理 (`bluetooth_manager.py`) 與前端儀表板 (`ui.html`)。
- `models/`: Ollama 口譯模型定義檔 (`Modelfile.qwen2.5-3b-opt`)、自動預熱腳本 (`setup_models.sh`) 與模型 Manifests 清單。
- `gpio_driver/`: 樹莓派 5 實體微動按鍵與雙色 LED 狀態指示驅動程式 (`key_led_driver.py`)。
- `telegram_agent/`: Telegram 語音助理 (`agent.py`)、無螢幕藍牙配對管理模組 (`bluetooth_manager.py`) 與自我進化引擎。
- `deploy/`: 樹莓派系統層設定檔（WirePlumber CVSD 強制、systemd 日誌 drop-in），安裝方式見各檔案開頭註解。
- `hotspot.md`: 戶外獨立熱點方案與 nftables 防火牆封包隔離設定指引。
- `todo_tasks.md` & `SPEC.md`: 系統工程規格文件與 30 項模組改良任務追蹤清單。
