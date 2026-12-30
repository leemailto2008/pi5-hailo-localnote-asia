# 🤖 Pi 5 Local Note - Claude Code Instructions & Project Memory (CLAUDE.md)
# 樹莓派 5 邊緣雙語口譯、語音筆記與藍牙網關專案記憶檔案

> 本文件為 Claude Code / Claude Desktop 專案記憶與行為準則中樞。在此專案目錄（repo 根目錄；Windows 為 `F:\14_prj_raspi5_localnote_asia`）工作時，必須嚴格遵守下列所有工程規範、歷史經驗、避坑指引與部署設定。
> 📌 **跨 AI 接棒與完整上下文目錄 (`claude_context/`)：** 當接手 Antigravity 的工作或進行自主閉環工程時，請同步參閱 `claude_context/` 目錄下的 6 份核心文件（`CLAUDE.md`、`PROJECT_STATE.md`、`HARDWARE_OPERATION_GUIDE.md`、`API_AND_TEST_REFERENCE.md`、`ACTIVE_BACKLOG_AND_NEXT_STEPS.md`、`AI_HANDSHAKE_PROTOCOL.md`）。
> 📒 **原因、數字、經過：** `claude_context/ENGINEERING_NOTES.md` (12-30 從本檔第 4 節原文搬過去)。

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

## 2. 遠端版本控制與推送規範 (Git Remotes & Push Workflow)
本專案配置有 GitHub 與 GitLab 雙遠端倉庫，任何程式碼更新必須保持雙端同步：

- **GitLab (主倉庫 / Remote: gitlab):**
  - URL: `http://<id>@gitlab:8081/<account>/pi5-hailo-localnote-asia.git`
  - 授權身分: `<id>`
  - 推送指令（2026-11-24 起，Andrew 同意）：**經 Mac 中繼站** `git push relay main`（remote relay＝`<id>@relay:git/pi5-hailo-localnote-asia.git`，中繼站轉推 GitLab；`remote.gitlab.pushurl` 設成 `NO-PUSH-use-relay` 防呆）。拉照舊 `git fetch gitlab`。
- **GitHub (Remote: origin):**
  - URL: `https://<id>@github/<account>/pi5-hailo-localnote-asia.git`
  - 授權身分: `<id>` (Windows Credential Manager / PAT)
  - 推送指令: `git push origin main`
- **歷史相容倉庫 (Legacy Remotes):**
  - `origin-legacy`: `https://<id>@github/<account>/pi5-llm-localnote.git`
  - `gitlab-legacy`: `http://<id>@gitlab:8081/<account>/pi5-llm-localnote.git`
- **一鍵雙推規範：**
  - 提交訊息遵循 Conventional Commits（`feat:`, `fix:`, `docs:`, `chore:`）。
  - 驗收完成後：`git fetch gitlab` → `git push relay main` → 約 10 秒後確認 `git rev-parse gitlab/main` 等於剛推的 sha → 才 `git push origin main`（GitHub 不能比 GitLab 新；Mac 沒有 GitHub 認證，GitHub 照舊 PC 直推）。
  - relay 規則：一次推一個 branch（本機名不同寫 `本機名:GitLab名`）；不准 `-f`／`--force-with-lease`／刪 branch／`--all`／`--mirror`／`--tags`；以前不推 GitLab 的 branch 也不推 relay。
    推了 1 分鐘 GitLab 還沒收到就告訴 dr，不要自己直推 GitLab；relay 掛了要急推，先問 dr 或 Andrew，同意才暫時 `git config --unset remote.gitlab.pushurl`，推完設回去。

## 3. 樹莓派主機環境與 SSH 連線資訊 (Raspberry Pi 5 Environment)
- **硬體平台:** Raspberry Pi 5 (raspi543: 16GB RAM / raspi678: 8GB RAM), Debian 13 (Trixie), kernel 6.18.50 (raspi543 於 2026-10-22 升級；Hailo 驅動 `hailo1x_pci` 走 DKMS)
- **網址 (兩台主機；用名稱連，換 Wi-Fi 或位址變了都不用改。連不到時到分享器查 IP):**
  - `raspi543` 家用 Wi-Fi (STA): `raspi543.local` (Web UI: `http://raspi543.local:8000/`，Uvicorn 實際監聽 80，由 `pi5-port8000-proxy.service` 轉發)
  - `raspi678` 家用 Wi-Fi (STA): `raspi678.local`（常處於熱點模式供測試人員使用）
  - 獨立熱點模式 (AP Mode): `10.20.0.1` (SSID: `raspi543_AI`, Web UI: `http://10.20.0.1:8000/`)
- **SSH 遠端連線 (Paramiko / OpenSSH):**
  - 主機: `raspi678.local` (或熱點時 `10.20.0.1`)
  - 帳號: `pi`
  - 私鑰路徑: `~/.ssh/id_rsa_pi5`（Windows 即 `C:\Users\<user>\.ssh\id_rsa_pi5`；環境變數 `PI5_SSH_KEY` 可覆寫，tools 下 cmd／sh 都讀它）
  - 連線命令: `ssh -i ~/.ssh/id_rsa_pi5 pi@raspi678.local`
  - 工具：Windows 用 `tools/pi_run.cmd` 等；Mac／Linux／Git Bash 用同名 `tools/pi_run.sh`、`pi_push.sh`、`pi_pull.sh`、`pi_probe.sh`、`net_probe.sh`、`pull_feedback.sh`（2026-11-21 搬到 Mac 的準備）
- **遠端專案運行目錄:**
  - 主目錄: `/home/pi/code_dispatcher/`
  - 音訊快取 (RAM-Disk): `/dev/shm/audio_cache/`
- **核心 Systemd 服務:**
  - `pi5-dispatcher-api.service`: FastAPI 後端主服務 (Uvicorn 8000 port)
  - 重啟指令: `sudo systemctl restart pi5-dispatcher-api.service`

## 4. 核心架構決策與避坑規則 (Critical Architectural Gotchas & Decisions)
> 這裡只留規則。原因、實測數字、日期、commit 都在 `claude_context/ENGINEERING_NOTES.md`，重點編號相同；**要改哪一塊，先讀那一段**。
> 新的量測和經過寫進 ENGINEERING_NOTES，這裡只加規則，整份保持 200 行以內。
### ⚠️ [重點一] 錄音中不搶 CPU、不碰藍牙 (Zero-Contention)
- 錄音中 (`is_recording == True`) **禁止 CPU 推論**：faster-whisper、CTranslate2、高精度稿、MacBERT、評估都不行。CPU 0/1 和記憶體頻寬留給收音；錄完、ffmpeg 退出後才用 4 核心 (`cpu_threads=4`)。
- 量過才放行的例外只有即時稿 SenseVoice (`sv_worker`) 和 Qwen3-ASR (`qwen_worker`)：綁 CPU 2、3、nice 10、2 執行緒。
- 錄音中**禁止 HCI 指令**：`hcitool lq`、`hcitool rssi`、高頻 `bluetoothctl info`。API 先用 `voice_streaming.is_any_recording_active()` 擋，錄音中只回記憶體快取。
- 即時稿 SenseVoice／Qwen3-ASR 某片失敗時不退到 CPU：只試 Hailo Whisper，不能用就這片不出字 (`voice_pipeline._live_npu_fallback`)。
- 查已存結果有沒有退到 CPU：`tools/e2e/engine_audit.py <根目錄…> --strict` (舊結果的 `stt_cpu_chunks` 不能拿來補判)。改引擎標籤或 `LIVE_SKIP_LABEL` (要以「略過」開頭) 要同步這支。
- 改 `voice_pipeline`、`sv_lang_guard` (語系自動的外語比對) 前，先跑會斷言呼叫寫法和行號的測試 (P242、P245～P248)；新函式放檔尾。錄音中補換只換外語模式成立前 300 s 內的段落，錄完照原規則。開關 `PI5_LANG_GUARD_LAZY_NPU`、`PI5_LANG_GUARD_ZH_YUE_SKIP`、`PI5_SV_NOSPEECH_AS_JAKO` 預設開 (0 關)。
- 驗「中文會議被標成粵語」要用數位直送，檔案直送不重現。
- 給 Mac 的補丁：EXPECTED_TREE 一律在線性 patch 鏈上算，附四個子樹 hash；解測試檔衝突用 `git merge-file` 三方合併。
### ⚠️ [重點二] 帶通濾波器 (Bandpass Filter)、[重點三] 零磁碟寫入 (Zero-Disk I/O)
- ffmpeg 錄音參數固定 `-af "highpass=f=80,lowpass=f=7600"`。
- 音訊只放 RAM 磁碟 `/dev/shm/audio_cache/`，不寫任何實體磁碟 WAV／MP3。
### ⚠️ [重點四] 即時串流與 LLM 後端
- 單路切片錄音，錄完用 ffmpeg concat demuxer copy 合併母帶。
- LLM 一律走 `code_dispatcher/llm_backend.py` 的 `chat_complete / iter_chat_stream / achat_complete / aiter_chat_stream`，嚴禁直接 `requests.post("…11434/api/generate")`。
- Hailo (`127.0.0.1:11435`) 優先，失敗自動退 CPU (Ollama `11434`)；`PI5_LLM_BACKEND=cpu` 強制切回，`/health` 的 `llm_backend` 看現在用哪個。Hailo 的價值是 CPU 零占用，不是速度。
### ⚠️ [重點五] 手機端網頁 (Mobile Responsive Web UX)
- 逐字稿和雙語卡片固定 `max-height: 165px; overflow-y: auto;`，更新時自動捲到最新。藍牙卡片可折疊 (`localStorage` 記住)；受信任耳麥每支各自切自動連線 (Auto-Connect)、可手動連線、設為預設。
- 保留 Andrew 12-16 要的：即時稿模型「載入中／等第一段」提示；母帶「另存全段／另存選區」(`/api/audio/clip`：只限快取裡的 `*.ogg`、區間 ≤4 h、錄音中 409)。改版前的首頁留在 `/bak01`。
### ⚠️ [重點六] 藍牙掃描與配對
- 掃描一律 `scan bredr`；未配對的 `(random)` 位址不列出。
- `scan → pair → trust → connect` 要在同一個 `bluetoothctl` 會話內做完 (`BluetoothctlSession`，用 pty)；`pair` 成功後才 `trust`。
- 自動重連只對 `devices Paired` 的裝置做；`_bt_exclusive` 鎖住時 (掃描、配對中) 一律跳過。
- 除錯：`tools/pi_run.cmd <ip> <script.sh>`、`tools/pi_push.cmd <ip> <local> <remote> [script.sh]`，輸出在 `tools/pi_probe_out/`。
### ⚠️ [重點七] hailo-ollama (0.5.1) API 陷阱
- 只用 `/api/chat` (`/api/generate` 不理 `system`)；`keep_alive` 給整數或省略；TPS 自己計時 (回應沒有 `eval_duration`)；並行請求會排隊、TTFT 變長。
- prompt 的換行、Tab、反斜線由 `llm_backend` 處理 (舊模型要跳脫：`_sanitize_for_hailo()`；現在盒子設 `PI5_HAILO_PROMPT_ESCAPE=0`)，不要自己先跳脫；`curl` 要帶 `-H "Content-Type: application/json"`。
### ⚠️ [重點八] 藍牙收音用 mSBC
- **2026-11-16 使用者決定：直接用 mSBC 做到最佳**，不安裝 `51-bluez-cvsd.conf`；藍牙收音的改善一律在 mSBC 上做。
- `hcitool rssi` 不是 dBm，不能當訊號強度。除錯用 `tools/pi_scostat` 系列腳本。
### ⚠️ [重點九] 逐字稿品質量測與潤稿
- 看 `cer_num`，不要只看 `cer` (`tools/e2e/scoring.cer_num`；Pi 要裝 `cn2an==0.5.24`)。
- 潤稿順序：會議詞彙 → MacBERT (`PI5_POLISH_PRE_CSC=0` 可關) → LLM → `accept_homophone_edits` 只收同音字與 1 字補字。
- MacBERT 和 `_run_fix` 都套常用詞保護，**新盒子要裝 `jieba==0.42.1`** (沒裝會自動不做、不報錯；Pi 上 pip 要加 `--user --break-system-packages`)；`PI5_CSC_PROTECT_WORDS=off` 可關。
- **程式裡不放測試詞表**：專有名詞只來自使用者填的會議詞彙；`fix_meeting_terms` 不再加測試資料的詞。
- 實驗選法：先在實錄 5 分／第二次錄／10 分選，再用新錄 10／30 (／60) 分確認；確認不過，或持平但更慢，就不採用。
- 高精度稿的結果在 `/dev/shm/localnote_state/refine_last.json`，做完會自動快修 (`PI5_REFINE_QUICK_FIX=0` 可關)。**量「原稿 → 潤稿」一律從 `transcript_raw` 起算**。
- 會議詞彙存 `DATA_DIR/glossary.txt` (`GET／POST /api/glossary`)，紀要也套；錄音中只套當段，不可每 10 秒整份重算。
- 即時稿預設 SenseVoice (11-13 使用者決定；沒裝就用 Whisper)；藍牙也可用，`PI5_LIVE_SV_ON_BT=0` 改回 Whisper。e2e 用 `stt_sv_ratio` 取代 `stt_npu_ratio`。
- 高精度稿在停頓處切 4–9.5 s 整段辨識，再依時間分回說話人 (`PI5_REFINE_ASR_SEGMENT=vad` 切回)。
- PC 上跑 pytest／重放一律用 `bash .cc_scratch/tmp/with_l1_lock.sh "<做什麼>" <分鐘> <指令…>` (拿不到鎖或 RAM 不到 2.3 GB 就不跑)；不手寫判斷鎖的指令，不判斷或刪別人的鎖。Windows 暫存壞掉時加 `--basetemp=.cc_scratch\pt_tmp_<時間>`。
- PC → Pi 傳大檔：`scp -C`。
### ⚠️ [重點十] 錄音中翻譯與譯文後處理
- 網頁上一律叫「錄音中翻譯」並寫明會晚 (Andrew 12-16)；後端 API (`/api/config/live_translate`) 和註解照舊。高精度逐字稿設「關閉」時，輸出區那塊不顯示。
- 錄音中翻譯只用 Hailo。**數值對不上就保留原文** (寧可不翻也不翻錯數字)。
- 英文譯文的固定修正都放 `transcript_translate.postfix`；改完用 `.cc_scratch/ltr/residue_audit.py` 重放，看夾中文段數和有沒有改錯。
- **改任何文字後處理 (紀要、postfix、切段) 都先跑 `python .cc_scratch/ltr/replay_diff.py <舊版 sha>`**。
- 紀要和會後翻譯的時間本來就會跳動，先多跑一次再判斷是不是退步。
- demo 暫時方案：`bash tools/hailo550/switch.sh tr whisper|llm` (預設 llm)；Whisper 只會翻成英文，SenseVoice 不能翻譯。
- .229 部署會被權限檢查擋：備好 `.cc_scratch/tmp/b1_run.sh <sha>`，請使用者用 `!` 執行。
- Pi 的排程腳本先 scp 再 `setsid nohup`，不在 ssh 命令列用 heredoc 加 `&`；等完成訊號的 grep 錨定行首 (`^Wxx DONE`)。
### ⚠️ [重點十一] Hailo Whisper-Medium 的切片
Whisper-Medium 即時切片總表 (`tests/test_slicing_matrix_p143.py` 釘住；葡、義、德還沒量過，用預設)：
  | 收音 | 3–7 s | 4–9.5 s＋引擎超過 7 s 切兩半 | 4–9.5 s 不切 |
  |---|---|---|---|
  | 數位／檔案直送 | 粵 韓 西 馬來 阿拉伯 | 中 (zh／auto) 日 法 葡 義 德 | 英 |
  | USB | 中 (zh／auto) 英 西 | 粵 日 韓 法 馬來 阿拉伯 葡 義 德 | — |
  | 藍牙 | 中 (zh／auto) 粵 日 韓 阿拉伯 | — | 英 法 西 馬來 葡 義 德 |

- SenseVoice、Qwen3-ASR 即時稿一律 4–9.5 s。Whisper 一次只收 10 s，超過會截掉；片尾不補靜音、不多帶 (會冒幻覺)。
- **切法一律看量測結果、每格 (引擎 × 語系 × 收音) 取最好的** (Andrew 12-10)；「比較一致」不是理由，沒量過的格維持現狀。
- 量切法、前處理用同母帶重放，多份測資或多種擾動取平均，**單場 e2e 判不了** (差 0.6 點以內可能是抽籤)。工具：`.cc_scratch/hailo550/reslice_replay.py`、CPU 引擎 `tools/e2e/cpu_slice_replay.py`、判定 `tools/e2e/ab_decide.py --pairs 候選:現行` (現行放右邊)。Qwen 對擾動不敏感，要用多份不同測資。
- 只在一種語言／收音驗過的切法不要推到全部：至少驗中文＋一個外語、數位＋藍牙。
- 評分：英文先做 `en_num_norm`；中日韓粵用帶 lang 的 `cer_num`；拉丁語系和阿拉伯文用 `wer_num`。`reslice_replay` 的語系參數就是 Whisper 的語言 token。
- FLEURS 接成的測資有很多相鄰同句，判不了長片；和會議測資不一致時以會議測資為準。喇叭播的測資音量要統一 (`*_n20.wav`，`audio_level.py` 印警告就要處理)。
- Whisper 後處理現行值：片尾字樣只在句尾刪，西日韓阿只拿整句字樣；`drop_repeated_tail` n=5、有句點也刪；小聲放大 `PI5_WHISPER_QUIET_MIN_SPEECH_RATIO` 是比例，預設 0.3 (設 1 幾乎都不放大，0 關這個檢查)、上限 `PI5_WHISPER_QUIET_MAX_RMS_DB` 沒設＝−55，預設不改；`PI5_WHISPER_QUIET_VAD_ON_GAIN`、`PI5_SUMMARY_EN_NEAR_DUP_CORE` 預設關；`PI5_SUMMARY_EN_OWNER_NAMES`、`PI5_SUMMARY_FIX_BULLET_WEEKDAY` 預設開 (0 關)。Whisper 前面不另加降噪、300–3400 帶通、濾單音 (重點二的 80–7600 照舊)。
- 改 STT 後處理先掃 .228 全部原始輸出 (`tools/risk_options_replay.py` 或 `.cc_scratch/hailo550/postproc_diff.py`；根目錄 /home/pi/hailo550、ln_e2e、fleurs，也要讀 raws／raw 欄位)；pytest 暫存不要放進這些目錄。
- .228 的 /tmp 是 4 GB RAM，大檔放 /home/pi。只帶變動檔的部署包用 `.cc_scratch/tmp/mk_chg.sh <sha> <檔案…>` 打包 (要含 build_info.py)，給 `REL_HOST=<盒子 IP>` 或 `PREV=<sha>` 才列出和上一版的差別。
### ⚠️ [重點十二] 四種辨識引擎與寫法修正
- Andrew 12-07：即時稿、高精度稿各自可選 `whisper`／`sensevoice`／`qwen06`／`qwen17`，語系不綁引擎；例外是引擎不支援的語系（SenseVoice＋ms）改用 Whisper。選 SenseVoice 時依 `asr_language.SV_LANG_ENGINE` 換成量出來較好的引擎 (韓法西阿 → Qwen3-ASR-0.6B，葡義德也是；沒裝 Qwen 退 Whisper)。**測試腳本要同時設引擎和語系。**
- 新盒子要裝 `tools/qwen_asr/setup_qwenasr.sh`；模型要完整才算可用，大檔用 `curl -C - --retry` 下載。1.7B 只建議當高精度稿 (即時會越錄越落後)。
- 高精度稿用 Qwen 重新辨識時合併切片：中文 15 s、英西法 25 s，日韓粵和沒量過的不合併 (`PI5_REFINE_QWEN_GROUP_S`)。
- 指定語言而 VAD 找不到語音的片，改用自動偵測送 Qwen，不要直接跳過。Whisper 解馬來文：數位／藍牙的 Medium 用 `ms`，USB 和 Small 用 `id`。
- Qwen、Whisper 沒有逐字時間：SenseVoice 認得的語系借它的 (`retime_tokens`)，其他語系才平均分 (`spread_tokens`)。給高精度稿子行程的設定由主行程讀好、用環境變數帶 (子行程 import 不到 `config`)。
- 語音語系 (`asr_language`) 和高精度稿語系 (`refine_asr.json` 的 `language`，預設 `follow`) 是兩個設定 (Andrew 12-07)；不同時從母帶重新辨識。高精度稿可關 (Andrew 12-08) (`engine: "off"`，不是引擎)：看開關用 `load_refine_enabled`，**測試開跑前讀 `refine_engine`，是 `off` 就別等高精度稿**。
- 辨識稿的寫法修正 (粵語系→係、反→返，日文空白，馬來拼法，會議句型的「是」) 都接在 `yue_colloquial.fix_for_language`，即時切片、高精度稿、紀要的母帶保底三處都要套；即時切片在錄音中跑，規則不可用 jieba。語系＝yue 的系→係一律換 (例外表除外)，auto 要粵語字夠多才換；馬來拼法 auto 不換；會議句型的「是」要看前後文才改。**先自己補測真詞反例，再掃全部已存字串**。
- 改即時稿寫法 (標點、空白、接縫) 前後跑 `tools/e2e/punct_audit.py <根目錄…> --strict`；改片尾字樣跑 `outro_audit.py <根目錄…> --strict` (參考稿誤刪要 0)；紀要多出的數字用 `minutes_num_audit.py`。
- 改即時切片清理規則時，fuzz 測試 (P185、P186、P208、P212) 的舊版對照組一起改，commit 寫明行為差異。改稽核工具的語系判斷 (`audit_common.py`)，合併前在 .228 比新舊版 `--json` 每檔的 lang。
- 外語 *_short 測資由 `tools/e2e/gen_lang_fixtures.py` 產生，議題別名改 `TOPIC_ANY`／`RECAP_ANY`；要和 12-20 以前的外語分數比，先用新測資重算舊的。
- **紀要後處理優先做成「定稿才改字」的最後一步**；改到挑條目、挑列之前的步驟，要逐場比內容有沒有遺失。新規則要補測日文、韓文、英文和真詞反例。改完 PC 跑 `replay_diff.py` (印 ⚠ 要處理)，.228 再跑 `.cc_scratch/stage_cer/minutes_dump.py`。
- 中文、粵語評分要在有 OpenCC 的環境 (.228 有；PC 沒裝、不會報錯，CER 會多算 0.3–1 點)，並用 HEAD 的 `tools/e2e` (`deploy_*` 裡的 `scoring.py` 可能是舊版)。英文事實比對兩邊都做 `en_num_norm`，翻譯數字檢查要認連著的數字詞。
- 多人同時連線 (Andrew 12-16)：推狀態一律用 `status_payload()`，不直接 `status.model_dump()`；忙碌時回 409；錄音中藍牙操作、網路切換、局部轉錄回 409，舊語音 API 和會議錄音互相 409；不在 broadcast 裡再 broadcast。e2e 帶 `X-LN-Client: e2e`。
- 在 Pi 離線打 LLM 要帶 `PI5_HAILO_MODEL=qwen3:4b PI5_HAILO_PROMPT_ESCAPE=0 PI5_HAILO_KEEP_ALIVE=1800` (用 `systemctl show` 看現行值)，量完用 `journalctl -u hailo-ollama | grep "Got model"` 確認；等上一場的 LLM 工作做完再測；`print(..., flush=True)`。提示詞 A/B 的範例不用測資裡真的日期、數字，改「X月X日」；量日期要同時數寫對、日月顛倒、編出來的、星期被推算成日期。
- 在 Pi 停自己的腳本用 `pgrep` 拿 PID 再 `kill`，不用 `pkill -f`。
- 輪流模式量紀要時間，切完引擎先等 150 s (`WARM_WAIT`)，LLM 已在 NPU 上才開錄 (錄音中不載入 4B)；SenseVoice＋語系自動不用等。
- 逐場比辨識結果用檔案直送 (`run_suite.py --feed-file`)。數位直送每場對齊不同，用 `.cc_scratch/stage_cer/align_class.py` 只和同一種比；單場差 0.5 點以內不要當成程式造成。
- Windows 改工作區的檔用 Python 二進位讀寫，不用 `sed -i` (CRLF 會整份變 LF)，也不靠 `grep $'\r$'` 計數。

## 5. 目錄與模組結構對照 (Module Directory Mapping)
- `code_dispatcher/`: FastAPI 後端 (`main.py`)、語音串流核心 (`voice_streaming.py`)、音訊記憶體緩衝區 (`voice_memory.py`)、LLM 後端選擇層 (`llm_backend.py`)、藍牙管理 (`bluetooth_manager.py`) 與前端儀表板 (`ui.html`)。
- `models/`: Ollama 口譯模型定義檔 (`Modelfile.qwen2.5-3b-opt`)、自動預熱腳本 (`setup_models.sh`) 與模型 Manifests 清單。
- `gpio_driver/`: 樹莓派 5 實體微動按鍵與雙色 LED 狀態指示驅動程式 (`key_led_driver.py`)。
- `telegram_agent/`: Telegram 語音助理 (`agent.py`)、無螢幕藍牙配對管理模組 (`bluetooth_manager.py`) 與自我進化引擎。
- `deploy/`: 樹莓派系統層設定檔（WirePlumber CVSD 強制、systemd 日誌 drop-in），安裝方式見各檔案開頭註解。
- `hotspot.md`: 戶外獨立熱點方案與 nftables 防火牆封包隔離設定指引。
- `todo_tasks.md` & `SPEC.md`: 系統工程規格文件與 30 項模組改良任務追蹤清單。
