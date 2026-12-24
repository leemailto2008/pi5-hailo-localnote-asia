# BIG_CHANGE_STATUS.md — 大改三項循環狀態（2026-11-10 起）
（互動鎖已停用：claude.ai 雲端每小時排程 trig_01XfezGs1zV3uroLZy1NZm4D 於 2026-11-20 經使用者同意由 dr 停用，.228 只剩 CLI localnote 使用，不需再錯開。舊內容：互動 session 進行中，至 2026-11-21 09:00（台北；11-20 03:1x CLI 續期（夜間 loop 中）；11-19 15:0x CLI 續期；11-18 09:05 CLI 續期；11-17 09:45 使用者改用 Claude CLI 在本機工作，交接文件 to_claude_cli.md；CLI 工作時每輪續期這行；過期代表沒人在做，每小時排程接手））

## 12-24（週四）凌晨：保溫提案 (Mac P250 提醒 3) 與 P251、整包試併頭第一次藍牙實錄 v63、落地步驟稿 (main 6f3477d，.228 服務 eeee8f5)
- **保溫提案 `proposal/alt-warm-abort-before-send`** (d91268a，從 main 開，沒併進試併分支)：
  - 問題：閒置保溫在迴圈開頭判斷「閒置」之後，`prewarm_hailo` 還要等 hailo-ollama 就緒 (最多 30 s) 和 `_free_npu_for_llm`；這段期間開錄的話照樣送，4B 就在錄音中載入。12-06 起就有。
  - 修法：`prewarm_hailo` 加選填 `should_abort` (等就緒的每一輪、放開 NPU 之後各看一次，回 None＝沒送)。只有閒置保溫會傳，拿到 None 時不退避。
  - 驗證：
    - 重現測試在現行版會在錄音中送出 (t＝63)，修正後不送。
    - PC 相關 6 檔 84 passed，突變 5/5。
    - .228 提案全套 19853 passed／0 failed。
  - 併進試併分支要多一個測試配合 commit f3e74dc：兩個舊測試檔的假 `prewarm_hailo` 要收 `should_abort=None`，沒加會 25 failed。分支 `proposal/alt-warm-abort-on-all1223`。
  - journal 17 h：錄音開始 75 次、閒置保溫 41 次；重疊 3 次全是送出後才開錄 (v60／v62b)，送出前空窗 0 次。
  - **Mac P251 (B 組 0079＋0080)：0 中／0 低／5 提醒，建議採用 (低優先、併下一批)**。
    - 新測試 32 case (92cab5c)；非等價突變 11/11；Mac 全套 0 failed。
    - 已知限制 (提醒 1)：語系固定那場剛好在空窗開錄時，錄完紀要要先載 4B (約 70 s)，舊版會在錄音中就載好；符合「錄音中不載入 4B」的設計。
  - **0081 (prefree)**：hailo-ollama 第一次就就緒時，迴圈開頭到放開 NPU 之間沒檢查，free 會先放掉獨占 Whisper。放開前多看一次 (+2 行)。
    - Mac dr 同意收，不另開複審。B 分支 **8f92657**。
    - 第一版 164a72b 在 .228 有 3 條 P251 測試失敗：它們精確斷言 should_abort 的呼叫順序。0081 照新順序改這 3 條 (意圖不變)，並新增「一開始就放棄 → 不放開 NPU」。
    - EXPECTED_TREE c1c66c3 (第一版的 c87542f 作廢)。
    - .228 驗證：相關 12 檔 694 passed；突變 W1～W6 6/6 抓到、對照組漏網；全套 22061 passed／0 failed (＝ac13af4 22018＋新測試 43)。
    - PC Windows 全套沒跑：L1 鎖被 co-sim 占 (背景每 10 分試一次)。
    - **Mac dr 抽查 0081 可以收**：tree 和四子樹對上；P251 檔的修改是跟著修正改、不算改弱；Mac 全套 0 failed／21977 passed；
      拿掉放開前的檢查 5 條失敗、拿掉放開後的 9 條失敗。保溫空窗提案 (0079／0080／P251／0081) 複審收齊。
  - 說明 `.cc_scratch/verify/alt_warm_abort_before_send.md`。
- **整包試併頭 ac13af4 第一次藍牙實錄 (v63，GS3→耳麥，SV＋auto)**：
  - A zh10：紀要 75.6 s、錄音中預先整理 1 段＋沿用、cer_num 1.26%、到達 100.0%、errors 0；切片 zh 92／en 1，沒卸 LLM、0 片 yue。
  - B (現行 eeee8f5) zh10：紀要 228.5 s、cer_num 1.21%、到達 100.0%；開錄就卸 LLM (重啟 5.8 s)，錄完重載。
  - 外語 (A，各 1 場)：
    - ms：cer_num 6.38%，外語會議成立 (補換 5 段)、插回 1 段。
    - fr：4.72%，成立 (2 段)。
    - es：4.33%，成立 (1 段)、插回 1。
    - ar：13.36%，成立 (1 段)、插回 1。
    - 4 場諺文／假名都是 0，到達 99.7～100%。
    - wer_num (整包／現行 v40／整疊 v42，都取第 1 場)：馬來 15.32／39.52／25.40、法 11.15／16.03／9.41、西 5.86／5.52／2.76、阿 27.07／33.62／25.33%。
    - 西／法比 v42 多的錯逐詞比過，分散全文、有好有壞、沒掉段，判斷是 Whisper 藍牙單場起伏。
- **v64 (04:15～04:30)：整包外語第 2 輪** (藍牙，各 1 場；和 v63 合成每語言 2 場)：
  - 2 場平均 wer_num 整包／現行 v40／整疊 v42：馬來 19.15／37.50／24.39、法 9.23／13.76／9.75、西 6.38／6.90／3.79、阿 27.94／30.13／28.61%。比現行四種都變好。
  - 西文第 2 場留 7 個假名「ネモズバリをテ」、蓋掉一整句：SenseVoice 標 `<|nospeech|>` 卻寫假名亂碼，不當場比對也不先記下、又超過底噪長度 3 字。
    現行就有的漏洞；.228 187 份切片紀錄只有這 1 片 (`.cc_scratch/verify/nospeech_text_scan.py`)。其他差異分散全文、有好有壞 (藍牙單場起伏)。
  - 阿拉伯第 2 場撞上閒置保溫 (P239 R2：兩場只隔 30 s，重啟 hailo-ollama 63.9 s，外語會議 +93 s 才成立)，那場不乾淨；保溫失敗那行被 e2e 記成 1 筆 error。
- **候選 ⑫ `proposal/sv-nospeech-garble`** (74f487b，疊在 ac13af4，沒併進去)：
  - 修法：`sv_lang_guard.guard_lang` 把 nospeech＋≥4 字假名／諺文換成 ja／ko；voice_pipeline 只在「要不要先記下」「名額外留音訊」兩處用，
    short_latin_garbage 的條件也先換。開關 `PI5_SV_NOSPEECH_AS_JAKO`。
  - 第一版把所有呼叫都換，Mac P242／P245～P248 的 5 條靜態測試失敗 (斷言呼叫寫法與行號)。
    縮小後只動那兩處 (其他呼叫對 nospeech 與 ja 結果相同)；guard_lang 放檔尾，class 行號不動。
  - 驗證 (.228)：
    - 新測試 29 條：v64 重現，以及 9 組「＝同文字 ja／ko 片」等價。
    - 突變 N1～N6 全抓到。
    - 全套 22047 passed／0 failed。
    - v65 檔案直送 SV＋auto 7 語言逐字稿＝v60 一字不差。
  - Mac 補丁 0082 (鏈 c1c66c3 → f83715e)。說明 `.cc_scratch/verify/sv_nospeech_garble_note.md`。
  - Mac dr 審前提點：條件比描述寬 (1 個假名就換) → 收緊成假名／諺文佔去掉標點後字數一半以上 (ccf260e＝0083)。
  - **Mac P252：0082＋0083 建議一起收，低優先** (0 中 0 低 6 提醒)。agy 測試 63 條 (a7c6e6f)。
    08fcd31 (0084) 改正註解、把提醒 ①②⑤ 列成已知限制、補邊界測試。.228 全套 22121 passed／0 failed，突變 10/10。
    Mac dr 抽查 0084 可以收。
  - 半形片假名改成跳脫寫法 (5b71b39＝0085，鏈 88e90af → c0d911b)，下一版一起交。
- **v66 (06:00～06:30)：藍牙西文交錯 A／B** (S W W S)：整疊 ⑦⑧⑨ 7.41%、整包＋⑫ 5.52% (2 場平均 wer_num)。
  → 整包西文不比整疊差，v63／v64 和 v42 的差距是單場起伏，不是 ⑩。
  - 兩邊各掉一次第 2 句：那片 SenseVoice 標 nospeech 只寫「.」(底噪長度)，被當底噪丟掉，而且**根本沒送 Whisper** (切片紀錄沒有 wtext；之前寫「Whisper 回空字串」是 PC 把 None 印成空字串的誤讀，12-24 07:5x 更正)。⑦ 插回要有 Whisper 文字，所以插不回來。離線把那段送 Whisper (v68 兩份母帶 × 3 種切點 × 4 次) 24 次全部寫對 → 是比對路徑沒涵蓋，不是 Whisper 聽不懂。
  - 三份母帶那段都是 −13～−16 dBFS。現行 eeee8f5 (v68) 兩場也掉。候選修法 ⑬ (這種片只留音訊、錄完是外語會議才補比對)。
- **整合分支 `trial/all-1223-plus`** (wt_plus，頭 1ad6d11＝ac13af4＋保溫空窗 B＋⑫＋0085；Mac 鏈 88e90af 的子樹＝27a5780)：
  - **Mac P253 整合複審** 06:53 派 agy (Opus high，期限 10:30；題目 `.cc_scratch/mac_tasks_1224a.md`)。
  - .228 v67 (27a5780) 整合樹全套 22162 passed／2 failed。2 條是讀 CLAUDE.md 的測試：部署包沒帶 CLAUDE.md，測試樹用到舊版。
    換上 27a5780 的 CLAUDE.md 後，這兩個檔 195 passed。
  - v67 實機 (部署 27a5780)：檔案直送 SV＋auto 7 語言逐字稿全部＝v60。中文 10 分紀要 74.7 s、cer_num 1.16%，錄音中預先整理 1 段。
  - Windows 全套 (07:45 拿到 L1 鎖)：整合分支 1ad6d11 22296 passed／0 failed、保溫 B 分支 8f92657 22193 passed／0 failed，都沒卡。
- **Mac P253＋0086 收齊** (07:30～08:0x)：整包採用 (0 中、1 低、7 提醒)。低1 (voice_pipeline 每片先 import guard_lang) 修成 0086＝be871c3，
  .228 全套 22209 passed／0 failed、突變 3/3；Mac 抽查 0086 可以收 (全套 22125 passed、突變 V1～V3 都殺)。整合分支頭 be871c3。
- **候選 ⑬ `proposal/sv-nospeech-gap-keep`** (wt_gapkeep，ae8fd79＋ffce52f，疊在 be871c3，沒合併)：修上面的第 2 句。
  - 外語會議成立前，nospeech＋底噪長度 (去標點 <4 字) 的片交給 ⑧ 的 keep_overflow 只留音訊 (不佔記片名額、不觸發 ⑩ 的 on_first_need)。
    錄完是外語會議才補比對 (判外語才寫字)，⑦ 照位置插回。非外語會議丟掉、不叫 Whisper。`PI5_SV_NOSPEECH_GAP_KEEP=0` 關。
  - 頻率 (.228 已存 193 份切片紀錄)：外語會議成立前 3 片 (西 2、阿 1)；成立後 0 片 (35 場 689 片)；非外語會議 7 片 (只留音訊)。
  - 第一版被 Mac P233 的靜態測試 (鎖內呼叫集合) 抓到 → 純函式搬到 `_pending_lock` 外 (ffce52f)。
  - 驗證：PC 相關 42 檔 2945 passed、Windows 全套 22364 passed／0 failed；.228 相關 2946 passed、突變 G1～G7 7/7 (對照漏網)。
  - Mac **P254** (agy，Opus high，期限 11:00；補丁 `mac_patches_0087` 0087＋0088 → b43d01b)。說明 `.cc_scratch/verify/sv_nospeech_gap_keep_note.md`。
  - **P254 有條件採用 → 0089＝e53b33e**：低1＝⑬ 片名額沒滿就收、開場噪音片先佔滿 OVERFLOW_MAX，⑧ 的日／韓亂碼片留不到 (Mac 隨機 200 場 95／154 場變差)。
    修法＝候選 D：名額滿時日／韓片擠掉最新一片 ⑬ 片。.228 相關 43 檔 3071 passed、突變 11/11、全套 22357 passed；Mac 抽查 0089 可以收 (22273 passed)。
  - **更正範圍**：之前說「現行 v68 第 2 句掉也是這種片」不對。逐場看切片：現行 3 場 (v40、v68×2) 那片有 Whisper 文字、現行沒有插回 → ⑦ 能修；
    整包 v63 一場是 ⑫ 的；⑬ 的只有 v66 S1／W2 (已含 ⑦ 的藍牙西文 8 場裡 2 場) 和阿拉伯文 v63 第 5 句。掉句用新工具 `.cc_scratch/verify/dropped_lines.py` 逐句看。
  - 實機：v69 (部署 e53b33e) 檔案直送 7 語言＝v67、藍牙西 ×2 掉句 0，但 3 場都沒碰到 ⑬ 的片。
    v70 檔案直送 A／B：v68 es2 母帶 A 8.21% → B 4.40% (⑦ 插回)；插 6 s 白／粉紅噪音的片標 en、真 Whisper 回空字串 (沒有幻覺)，
    但 A、B 都留「モズバリオ.」亂碼——⑦ v3b 的多記片規則 (噪音片不算外語票)，含 ⑦ 的實錄 0 場 → 已知限制。
    **v71 剪檔重現**：v70 es1 從 27.6 s 剪，nospeech「.」變第 2 片 → B 的 journal「錄完補比對記片名額外的 1 片…1 片判外語」→ 插回真句子 (A 掉)。⑬ 路徑實機走通。
- **候選 ⑮ `proposal/sv-dropped-extra-keep`** (wt_dropkeep，a6d8846，疊在 ⑬ e53b33e，沒合併)：修 v70 找到的 ⑦ v3b 多記片限制 (＝P252 提醒 ②、P253 提醒 ③)。
  - `_backfill_deferred_probes` 裡 `extra_backfill_allowed` 不成立而跳過的多記日／韓片，交給 `keep_dropped_extra` 只留音訊 (和 ⑧ 共用名額、滿時擠 ⑬ 片)，錄完是外語會議才補比對。
    `drop_extra_early` 丟的片不接 (第一版兩條都接，審查測試壞 42 條，其中 27 條是時效門檻／只留音訊的斷言)。`PI5_SV_DROPPED_EXTRA_KEEP=0` 關。
  - 隨機外語會議 360 場 (Mac P253 產生器)：⑮ 開對關變差 0、變好 92，每場平均多叫 Whisper 0.6 次。審查測試改 15 條＋P233 鎖內集合 (都是寫死這條限制的)。
  - 驗證：PC 相關 44 檔 3077 passed、Windows 全套 22504 passed；.228 相關 3086 passed、突變 7/7、全套 22372 passed；
    v72 (部署 a6d8846)：v70 插噪音兩場 6.74% → 2.93% (第 2、3 句回來)、檔案直送 7 語言＝v67。
  - 雙向交叉 (Mac P256 第 1 點)：舊產品＋新測試、新產品＋舊測試都只壞同樣 16 條審查測試，對稱。Mac **P256** (agy，期限 14:30) 審查中。
  - v72 有 5 場 errors＝「Hailo prewarm failed」：兩場只隔 5 秒的保溫碰撞 (P239 R2／P253 提醒 ①)，和 ⑮ 無關。
  - **P256 有條件採用 → 0092＝f5f7a97**：低1＝⑮ 的片佔名額後 ⑧ 的日／韓片擠不掉 ⑮ 片 (5400 場 MAX 4 有 2 場亂碼 +1)。修法＝Mac 候選：
    ⑮ 的片標 dek，⑧ 名額滿時先擠最新 ⑬ 片、沒有再擠最新 ⑮ 片。同時 P253 隨機那條改成逐場三性質、刪死變數、take_overflow 說明改。
    Mac 抽查可以收 (全套 22344 passed)；Mac 指出擠人順序沒被測試釘住 (突變 H1／H2 沒殺) → 0093＝e4786fc 補 2 條測試 (H1／H2 都殺)，收。
- **外語線到 ⑮ 為止 Mac 審查收齊**：本機分支 `trial/all-1223-final`＝e4786fc (ac13af4 → be871c3 → ⑬ e53b33e → ⑮ e4786fc)，
  `git merge-tree` 對 main 無衝突。決定稿最上面「12-24 下午最終建議」、落地稿第 0／1 節 (三種收法、成對部署、6 個開關) 已更新，等 Andrew 決定。
- **v73 最終頭 e4786fc 藍牙實錄 (12-24 13:45，各 1 場)**：中文 10 分紀要 88.2 s／cer_num 1.01% (現行 228.5 s／1.21%)；
  wer_num 馬來 12.10／法 8.36／西 4.48／阿 27.51% (現行 39.52／16.03／5.52／33.62)；日韓亂碼 0、punct_audit 0；⑬⑮ 的路徑沒走到。
- **⑥ 開場底噪讓外語會議整場不成立 (P253 提醒 ③、P256 提醒 ⑥)**：.228 已存外語會議 154 場 0 次 (都是 2～4 分鐘)。照藍牙實錄標記比例模擬，
  5～8 片 (約 30～60 s) 300 場有 62 場認不出、其中底噪造成 10 場；15 片以上 0。問題不是底噪，是**很短的外語錄音**湊不到 3 張外語票。
- **v74 找到整包比現行差的情形**：v73 藍牙母帶剪前 30／45 s，檔案直送。
  - 45 s 馬來文、阿拉伯文現行認得出是外語 (馬來文 178 字裡仍有 70 個亂碼字)、e4786fc 整份亂碼：⑩ 讓語系自動也會閒置保溫，開錄撞上正在載 4B 時 hailo-ollama 重啟要 55～65 s，錄完 Whisper 還沒好；
    阿拉伯文還少後面的片 (即時切片執行緒卡在 stt_worker 的鎖，尾端 30 s 沒進展就放棄等)。之前寫「已知限制都不比現行差」不對，決定稿已更正。
  - 30 s 馬來文、阿拉伯文現行就整份亂碼：開頭標日／韓的片只先記下，等不到觸發片，錄完直接丟掉。
  - v75：`PI5_ALT_KEEP_LLM_WARM=0` 時 45 s 阿拉伯文恢復、馬來文 389 字裡還剩 40 個亂碼字 (原因見下一條；現行是 178 字、70 個)；但它是全域開關 (語系固定中文／Qwen 原本的保溫也關)，LLM 不在 NPU 時中文 10 分紀要 225.3 s、已常駐 90.5 s → 不建議。
    只關 ⑩ 的 `PI5_LANG_GUARD_LAZY_NPU=0` 較合適，還沒實測。
- **⑦ 的尾端等待漏洞 (12-24 v75／v76 找到，修在 ⑯ 分支的第二個 commit 35eb0ac，驗證中)**：開頭記下 6 片、觸發片剛好是錄音最後一片時，補比對 6 片＋自己約 34 s (Whisper-Medium 一片約 5 s)，`wait_for_tail` 只看段數、30 s 沒進展就放棄 → 最後一句沒進稿、前面一段亂碼沒換。和閒置保溫無關，整包有、現行沒有 (現行只記 2 片)。修法：補比對的片數也算進度，等待上限算進待補的片。
- **候選 ⑯ `proposal/sv-end-recheck`** (wt_endre，疊在 e4786fc，沒合併，**驗證中**)：NPU 交接中要比對的片先排隊、不卡即時稿；尾端片留音訊；
  錄完外語會議沒成立、但有外語線索 (假名諺文混寫、標記和文字不合、拉丁字 ≥5 成、交接中沒比對到、窗內有外語票) 就等 Whisper 好了補比對、重算票，先問 2 片都不是就停。
  這場沒有要用 Whisper 的片 (多數中文會議) 不留尾端片、也不再判。
  v76 (1cfd7bb，檔案直送 SV＋auto)：亂碼字數 馬來 30 s 25→0、45 s 71→40、阿 30 s 2→0、45 s 2→0 (全文 31→323 字)；西法 4 段沒有亂碼、字數和整包相同；7 語言逐字稿＝v67，日韓英沒有觸發再判。馬來 45 s 剩的 40 個是上一條的漏洞。
  線索在 .228 已存輸出：真日文 896 段、真韓文 518 段 0 誤中 (門檻 3 成時量的)；門檻 3→5 成是因為自己補的真句子「Bluetoothの切断が報告されています。」會誤中。`PI5_SV_END_RECHECK=0` 關。說明 `.cc_scratch/verify/sv_end_recheck_note.md`。
- **⑯ 模擬抓到前一版會變差 (12-24 下午，8bca9d0 修)**：隨機 200 場裡 46 場長會議的亂碼比整包多，改成 8bca9d0 後 0 場變差；.228 模擬／突變／全套與 v76c／v76d／v77 排在 12-24 晚 (`eve3_chain.out`)。
- **.229 更新到 eeee8f5 (12-24 16:34，Andrew 說「更新」)**：服務正常、設定沒動。17:03 起連不到 (ping／HTTP 都不通)，原因不明 (關機或切熱點)。
- **新增葡萄牙文、義大利文、德文語系 (12-24 16:40 Andrew：加義、德文，阿拉伯文排最後；葡文是 .229 回報 20261220_110047)**：分支 `proposal/lang-pt` (d03c872，wt_pt，沒合併)。
  - 即時稿、高精度稿的語系選單都加，阿拉伯文移到最後。引擎：Whisper 和 Qwen3-ASR 都認得；選 SenseVoice 時改用 Whisper (同法西馬)。切片長度沒量過，用預設。
  - 錄音中翻譯原本把葡文判成西文，「dos」(＝的) 讀成 2，譯文沒有 2 就保留原文 → `num_words_eu.py` (葡義德數字詞) 與 `foreign_source_lang` 加三種語言。
    FLEURS 真人整句判對：葡 344／349、義 334／346、德 345／347；法西馬 2,190 句新舊比 0 句由對變錯。和法西馬共用的詞兩邊都列、平手算法西馬。
  - .228 第一次全套 73 失敗：40 個是寫死 10 種語系的對照測試；33 個是真的 → 下一條。修完 7233159 剩 1 個文件原句，d03c872 已改、還沒重跑。
  - 量測 (今晚)：v78 檔案直送 3 語言 × qwen06 自動／固定、whisper、qwen17；v79 SV＋自動與葡→中翻譯新舊比；v80 藍牙；pslice1224eu Whisper 切片長度。第一場葡文會議 qwen06 自動＝固定 wer_num 7.69%、非拉丁字 0。
  - 同事那場 (藍牙葡文 30 分、qwen06 自動) 有 2% 的字寫成俄／丹麥／瑞典文：`.cc_scratch/qwenasr/build_qlang.sh` 在 .228 `/home/pi/qwen-asr-lang` 另外編一份會回傳「模型自己判的語言」的常駐程式 (不動現用的)，`qlang_eval.py` 逐片看語言跳掉幾片、改用多數語言重做有沒有變好。
  - 和整包合併的版本 `proposal/lang-pt-on-final` (00e689e，wt_ptfinal)：產品改動和 lang-pt 逐行相同，只有文件與測試檔要手解。整包的 `SV_LANG_ENGINE` (韓法西阿改用 Qwen0.6B) 要不要加葡義德，看 v78。
- **.228 用命令列評分以前拿到的是「已安裝版」的數字規則 (12-24)**：系統 Python 路徑尾端掛著 /home/pi/code_dispatcher，`tools/e2e/scoring.py` 原本 import 得到 num_words 就用。改成先放自己那棵樹 (7233159)，有測試。
  num_words.py 上次改是 12-17 (只動法文「數字＋cent(s)」)，以前的報告幾乎不受影響。
- **停測試腳本時 bash 的 EXIT 收尾不一定會跑 (12-24 17:38)**：錄音中對 v78 的行程送 TERM，25 s 後行程不見、收尾沒印、設定與部署沒還原 (為什麼沒查)。停之後一定要自己查引擎／語系／COMMIT，沒還原就補做 (`recover1224.sh` 的寫法)。
- **落地步驟稿** `.cc_scratch/verify/to_andrew_all1223_landing.md` (只寫沒做)：
  - `--no-ff` 合併、不壓 commit；merge-tree 無衝突 (tree 782564e)。
  - 推之前跑全套＋部署＋實機檢查表；推送照 relay → GitLab → GitHub。
  - 退回條件、drop-in 開關、.229 不動；保溫提案整包合併後用 B 組。

## 12-22（週二）：合併分支 proposal/sv-foreign-start 在 .228 實測通過、Mac P233 複審 (main ee950bf，.228 服務 eeee8f5)
- **PC Wi-Fi 斷線 12-21 16:59～12-22 14:18 (約 21 小時，15:14～15:44 又斷一次)**：Realtek RTL8821CE 卡連鄰居網路都掃不到、17:38 後沒有重連嘗試；乙太網路 (172.16.50.x) 與 Tailscale 一直正常 (推送、轉 Mac 不受影響)。
  .228 只在 192.168.50.x 那個 Wi-Fi 上，整段連不到；.228 本身沒重開、溫度正常。08:33／12:33 兩份分階段延到 14:20 補跑 (每格和 12-21 15:29 相同)。
- **Mac P233 (複審 P232 修正＋記片鎖) 中 0／低 2／提醒 9**：記片鎖確認無重入、交錯不掉不重，突變 18 個全殺。兩個低是取捨，不改：
  低1 純外語會議插回位置前後段「沒有證據」(短句判不出、Whisper 失敗、外語模式前標 zh 沒比對) 時真句子被擋；低2 日韓英會議外語模式誤成立時，幻覺緊鄰判外語段 (標 yue 的英文、口音英文) 照插、會連鎖。
  用 Mac 隨機模型量 5 種改法 (外語插回／日韓英誤插；沒有鄰段規則＝247／45)：現行 211／18、往外看 2 段 225／29、3 段 232／31、沒證據也插 239／39、同位置限 1 片 161／16 → 沒有只變好的 (`.cc_scratch/verify/exp_p233_rules.py`)。
  R9 (P232 一條測試說明過時) 修 (e928328)。分支頭 e928328 (產品＝21702a9)，PC 完整 20441 passed。
- **.228 實測 21702a9 (v35，16:13)**：全套 20313 passed；檔案直送 7 語言逐字稿和舊版一字不差 (ms 5.76%／es 4.77／fr 3.34／ja 3.23／ko 4.20／en 0.09／ar 11.13%)；
  藍牙馬來文 6.24%、韓文 0、到達 100%、補比對 6 片、錄音中補換 5 段、插回 1 段 (「Topik pertama…」)；punct_audit --strict、engine_audit 都過；跑完部署回 eeee8f5。
  一頁說明 `.cc_scratch/verify/sv_foreign_start_decision.md`，等 Andrew 決定 (⑦，建議採用)。其他待決定 (①～⑥) 的一頁說明與一起採用的衝突解法都在 `.cc_scratch/loop/DAILY_20261222.md`。

- **藍牙馬來文成對 3 輪 (v36，現行 eeee8f5 vs ⑦ 21702a9 交錯)**：cer_num 平均 17.15 → 9.76% (⑦ 3／3 較好)、wer_num 27.55 → 22.31% (2／3 較好)、
  「Topik pertama」那句 ⑦ 3／3 插回；⑦ 還有 2 場剩韓文亂碼：開頭標 ko 的片 (含底噪片) 7 片 > 記片上限 6，第 7 片沒記 (journal 逐片確認)。
- **新提案 ⑧ proposal/sv-foreign-overflow＝a32b347** (疊在 ⑦ 上，沒合併)：名額外的日／韓片只留音訊 (最多 4 片，PI5_SV_OVERFLOW_MAX)，錄完是外語會議才補比對
  (voice_pipeline.backfill_overflow，插回之前)，日韓會議丟掉不叫 Whisper。.228 v37：全套 20324 passed；檔案直送 7 語言＝⑦ 一字不差；藍牙馬來文 3 場韓文 0／0／0、
  cer_num 6.31／5.13／6.31%、尾端多約 4 s、沒有錄完重載 Whisper。說明 `.cc_scratch/verify/sv_foreign_overflow_note.md`；Mac 題 P236 已備 (`.cc_scratch/mac_tasks_1222c.md`)。
- **Mac P235 交叉審 ①②③ (第二份意見) 中1／低2／提醒10，都處理**：
  - 中1 ① 韓文改 Whisper 會占 NPU (輪流模式錄音一開始卸 LLM、錄音中翻譯不做) → 韓文改 Qwen3-ASR-0.6B (20b6652；和 Whisper 同分、三種收音都比 SV 好)。
  - ② Mac 建議 b → PC 也改建議 b；b 修 R8 (擋下的訊息)、R9 (改回語系的第二段說明) (98eb8f5)；a 修低1 (自動改用的 Qwen 壞掉照同錄音時重跑，f46a758)。
  - 低2 ③ 會議詞彙寫「臺」的詞在紀要／LLM 潤稿被改成台 → 定稿後照詞彙寫回 (d2ab493；transcript_polish.restore_glossary_tai、meeting_glossary.restore_tai)。
  - Mac 測試收進 review/p234-a (114 passed)、review/p234-b (45 passed)；修好的 2 條 strict xfail 拿掉。
- **.228 實測 ①＋②b＋③ 組合 (v38，measure/rec-1222 48f99a4)**：全套 20026 passed；Mac 要的 test_r6 實際路徑 (OpenCC) passed；
  10 語系檔案直送 (SV＋語系固定，現行 vs 組合)：韓 CER 5.07→3.15、法 WER 8.01→5.23、西 2.41→2.07、阿 14.41→11.35 (改 Qwen0.6B，＝12-17 矩陣)；
  中英日粵×2 馬來逐字稿相同 (中文只差 4 處臺→台、CER 不變)；尾端 韓 +25 s (冷載入)、法西阿 +4～9 s；稽核都過；跑完部署回 eeee8f5。
  (法西阿的 cer_num 會把 Qwen 寫成字的數字算錯、看起來變差，要看 wer_num(lang)。)

- **Mac P236 複審 ⑧ (中0／低2／提醒10，有條件採用) → 分支頭 770fdf4**：低1 錄完補比對每片接住例外 (原本 OSError 等會讓整場「處理失敗」)；
  低2 名額外的片只補「留下後 90 s (EARLY_DEFER_TTL) 內外語會議成立」的 (decide 記成立時間；日／韓文會議結尾才出現外語時開頭幾片不再被換成英文翻譯)；
  R1 取消不補 (提前結束用 _finish_early_event，照補)。.228 v39：全套 20427 passed、檔案直送 7 語言和 a32b347 一字不差、藍牙馬來文 3 場諺文 1／0／0
  (第 3 場名額外 1 片在 90 s 內成立、照補；第 1 場那個字是名額內的片補比對判不出外語，⑦ 原規則)。P237 (複審這次修正) 已派 Mac。
- **OVERFLOW_MAX 4 夠不夠 (P236 R5，v40)**：現行藍牙 SV＋auto 馬來／法／西／阿各 2 場保留切片檔，外語會議成立前標日／韓的片 6／6、2／2、2／2、1／1；
  連同 v36／v37／v39 藍牙馬來文 11 場，名額外最多 1 片 → 4 片夠用。現行版這 2 場馬來文 cer_num 30.58／26.91%、諺文 48／48 (⑦ 要修的)。
- **Mac P237 複審 ⑧ 的 P236 修正 (中0／低0／提醒10，建議採用) → 分支頭 2c2327b**：Mac 測試 2 個 patch 收進分支 (b315685、33ca602)。PC 修：
  R1 外語會議成立時間改記觸發片叫 Whisper 之前的時間 (`take_pending(now)` 存 `_trig_t`；原本含 Whisper 時間，Pi 上名額外片時效少 12–16 s)、R2 註解、
  R3／R4 `whisper_probe_npu` 也接住 RuntimeError 以外的例外回 None＋`_log.exception` (原本錄音中 OSError 讓觸發片連 SenseVoice 的字都不出、已取出的記下片全丟)、
  R6 錄完補比對中取消就停 (傳 `_thread_cancellation_token.is_set`)、R10 測試改名。R7 (舊一場讀新 token，PHASE 2 同樣讀 self) 不改；R8 (日韓會議 90 s 內出現外語時名額外片照補) 寫已知限制。
  Mac 的 meeting_minutes harness 從原始碼切段執行：抓不到 `_pipeline_worker` 開頭存的區域變數、假 manager 要補新用到的屬性。PC 全套 20663 passed。
- **新提案 ⑨ proposal/sv-foreign-shortlatin＝01968f7** (疊在 ⑧ 2c2327b 上，沒合併)：外語會議已成立時，SenseVoice 標日／韓寫假名／諺文亂碼、Whisper 寫短拉丁字
  (不到 3 個詞，`whisper_verdict` 判看不出來；例 v40 藍牙馬來文「バイクはスバゲルムさん。」→「Baikla, Sabagerumusana.」) 也換 Whisper，只換字不投票 (`short_latin_garbage`／`replace_ok`)。
  .228 已存 148 份 SenseVoice 切片只命中那 1 片、日韓會議 0 誤中；v41 (71f0f2b) 全套 20449 passed、檔案直送 7 語言＝770fdf4 一字不差、藍牙馬來文 3 場 cer_num 7.49／7.00／7.14%、
  諺文／假名 0／0／0，但 3 場沒有一片符合新規則 (實錄頻率低)。`.cc_scratch/verify/sv_foreign_shortlatin_note.md`；Mac P238 題目已備 (`.cc_scratch/mac_tasks_1222e.md`)。
- **Mac P238 審 ⑨ (中0／低1／提醒9，有條件採用) → 分支頭 353d8f0** (12-23 00:5x)：
  低1 SenseVoice 判底噪的日／韓標記片 (「あ。」) Whisper 寫「Thank you.」時，外語會議成立後即時稿會插進這句、高精度稿也選，
  → `short_latin_garbage` 要 SenseVoice 原文去標點後 ≥4 個字 (3 個字以內＝`sv_is_noise` 的底噪長度)，三條路一致；
  R6 半形片假名／諺文 Jamo／相容字母也算；R7 拉丁字母只數真的字母 (乘號、除號不算)。Mac 測試收進分支，PC 全套 20804 passed。
- **.228 v42 整疊 ⑦＋⑧＋⑨ (01968f7)**：全套 20557 passed、檔案直送 7 語言＝v41 一字不差；藍牙 SV＋auto 各 2 場 wer_num 對 v40 現行：
  馬來 37.50→24.39% (諺文 48→0)、法 13.76→9.75、西 6.90→3.79、阿 30.13→28.61 (第 2 場 +5.24 是整場 Whisper 聽寫起伏，整疊只動開頭插回 1 段且改對)。
- **「SV＋auto 紀要慢」(v43，現行 eeee8f5，檔案直送中文 10 分含紀要)**：SV＋zh 84.31／93.61 s (錄音中預先整理 1 段)、SV＋auto 220.75／229.25 s
  (開錄重啟 hailo-ollama 卸 LLM 給 Whisper 比對外語，錄音中不能預先整理、錄完重載 4B) → 慢 136 s。語系的產品預設就是 auto。
  .228 已存 139 份中文為主場次 84 份整場沒有要比對的片、22 份第一個在後半場、只有 3 份在 60 s 內 (`.cc_scratch/verify/zh_probe_need.py`)。
- **新提案 ⑩ proposal/svauto-lazy-npu＝bade9d5** (從 main，沒合併)：語系自動時第一次要比對外語 (`ForeignLangGuard.on_first_need`，defer 第一次、非尾端)
  才停輪流模式的錄音中預先整理 (請求第一個字前失敗會重試、把 4B 載回 NPU) → 卸 LLM → 載 Whisper；共用模式不停預先整理；錄音中翻譯照舊不開；
  閒置保溫 `main._next_meeting_warm_llm` 讓 SV＋auto 也保溫；開關 `PI5_LANG_GUARD_LAZY_NPU`。.228 v44 (A＝現行、B＝bade9d5)：全套 19855 passed；
  檔案直送 SV＋auto en／fr／es／ja／ko 逐字稿 A＝B 一字不差、第一段字 0.4–0.5 s 不變、尾端 B 多 0～0.6 s；中文 10 分 SV＋auto 紀要 **225.0 → 75.8 s**
  (兩場都沒觸發、LLM 沒卸、預先整理 1 段沿用)。已知限制：語系自動中文會議 SenseVoice 某片失敗時 Whisper 退路開不了 NPU (＝語系固定 zh 的現況)。
  `.cc_scratch/verify/svauto_summary_note.md`；Mac P239 題目已備 (`.cc_scratch/mac_tasks_1223a.md`)。
- **⑩ 再驗與 Mac 審查 (12-23 03:5x–05:3x)**：
  - v45 中文會議中途夾英文 (12.5 分)：紀要 355.8→340.8 s，逐字稿一字不差；觸發後先停預先整理→卸 LLM→Whisper，錄音中 hailo-ollama 沒再載模型 (競態正確)。
    這情境只快 15 s：第 1 段預先整理剛開始就被取消。
  - v47 中文最後 45 s 才出英文：觸發在結束前約 40 s，紀要 221 s (卸了要重載，省不到)，重啟和紀要第一個 LLM 請求沒撞上。
  - v46 試併分支 trial/stack-7-8-9-10 (⑦⑧⑨＋⑩，本機不推)：7 語言逐字稿＝⑦⑧⑨ 一字不差，中文紀要 75.4 s。
  - Mac P239 (⑩ 單獨，中0／低2／提醒11) 與 P240 (疊合，中0／低1／提醒6) 都是有條件採用。PC 修：
    - P239 低2 錄音中續命只看 `_next_meeting_keeps_llm` (語系自動不續命；原本續命判斷通過後被觸發的重啟插進來會把 4B 載回 NPU)。
    - P239 R9 觸發加鎖。
    - P239 低1 底噪長度 (≤3 字) 的片只先記下時不觸發、要當場叫 Whisper 時照樣觸發 (139 份中文場次卸 LLM 55→40 場)。
    - P240 低1 錄音已結束才觸發時不卸 LLM。
    - P240 R6 `premap_task()` 進 try。
    - ⑩＝c6b4716；疊合 92ac400 (defer() 判斷順序同 ⑦、`need_triggers_npu` 在鎖外)。
  - 已知限制 (沒改)：觸發前 SenseVoice 失敗的片略過 (P239 R1)；閒置保溫在載 4B 時開錄外語會議，外語成立約 88 s (現行約 30 s，P239 R2)；
    觸發後第一次載 Whisper 失敗一次，會在 e2e errors 留一行 (卸 LLM 同時進行；候選優化：同步卸完再載)。
  - Mac 複審 P241 (⑩ c6b4716)／P242 (疊合 92ac400) 進行中。
- **⑩ 零提前量與 Whisper 重載 (12-23 05:3x–07:4x)**：
  - .228 v48 疊合 92ac400 全套 15 failed＝PC 改 P240 測試時切片表 X 寫成 K (NameError)，8d12d86 修；PC 全套 8aecb9b 21113 passed。
  - Mac P241 (⑩，中0／低1／提醒9) 與 P242 (疊合，中0／低1／提醒4) 各自找到同一個根因「零提前量」：
    - 底噪片只記下、不觸發，卻佔 DEFER_MAX 名額；前兩個要比對的片都是底噪時，觸發延到「同一片就要叫 Whisper」，那時 4B 還在 NPU 上 → 補比對丟票或卡住。
    - 疊合版另外讓 ⑧ 名額外片的 90 s 時效被吃掉 (延遲 60 s 就沒補上)。
    - .228 已存 139 份中文場次：底噪用完名額沒觸發 0 份、會觸發的 40 份零提前量 0 份 (`.cc_scratch/verify/quota_noise_count.py`、`zero_lead_count.py`)。
  - 修法 (Mac 提的 A／B／C 選 C)：用掉最後一個 DEFER_MAX 名額的片不管長度都觸發 (⑩ 9a77894、疊合 ec71602)。
    - `stt_worker.paused()` 整段拿著 stt 鎖，所以提前一片時叫 Whisper 是排隊等，不丟票。
    - 卡住模型 (馬來文開頭兩片底噪) 外語模式成立／最大落後：熱 31.9／7.9 s、冷 45.9／21.9 s (bade9d5 26.4／2.4、37.9／13.9；c6b4716 39.9／15.9、53.9／29.9) → 比 bade9d5 晚約 5.5～8 s。
    - Mac 建議的 keep_overflow 也觸發沒加：名額外的片要先記滿 6 片，記第 2 片時已觸發，那行是死碼。
    - Mac 的零提前量 strict xfail (P241 4 條、P242 6 條) 翻正；描述修正前行為的 Mac 測試改驗新值 (commit 逐條寫)。
  - .228 journal 找到觸發時 Whisper 載兩次：回呼裡卸 LLM (另一條執行緒) 和載 Whisper 同時開始。
    - LLM 本來就不在 NPU 上時，Whisper 先載好又被重啟 hailo-ollama 踢掉重載，約 18 s 才能用 (v46 7 場有 5 場)。
    - LLM 在 NPU 上時，第一次載入必失敗 (hold warm failed)。
    - 現行開錄路徑沒有這問題 (16 場都只載一次)。
    - 修：`_release_llm_for_recording` 回傳執行緒，回呼等它做完 (≤90 s) 再載 (e4571a2)。.228 v51 拿掉 join 的突變被抓到；v52 疊合＋這個修正 .228 全套 20989 passed。
  - 現在：⑩＝c8b6aff (PC 全套 20244 passed)、疊合＝6a6fd7b (21356 passed)，都 0 failed。Mac P243 (⑩)／P244 (疊合) 複審中。
  - .228 實測 v54 (疊合 6a6fd7b：全套、7 語言、馬來文開頭兩片底噪新測資 `v1223/ms_noisehead.wav`、zh10 紀要、中途／最後才英文) 與 v53 (等卸完再載的時間) 排在 08:33 分階段後。
  - 給 Andrew 的組合決定稿 `.cc_scratch/verify/decision_combo_1223.md` (⑦⑧⑨⑩＋①②③)。
- **⑩ 疊合版實測與 ⑪ 新提案 (12-23 08:33～12:1x)**：
  - 08:33 分階段四組各階段全部＝上一份 (reports/20261223_0833_report.md)。
  - Mac P244 (疊合 6a6fd7b)：中0／低0／提醒3，建議採用；測試收進 924e9dc。
    - 提醒1：tail_only 競態最後一片少一票；3 行候選修正不收，列已知限制。
  - .228 v54 (疊合 6a6fd7b)：
    - 全套 21354 passed。
    - 7 語言逐字稿＝v46，errors 0 (修正前每場一行 hold warm failed)。
    - 觸發→Whisper 能用：LLM 在 NPU 上 12.1–14.6 s、不在 6.4–9.3 s，每場只載一次。
    - 馬來文開頭兩片底噪 (新測資 `v1223/ms_noisehead.wav`)：第 2 片觸發。
    - zh10 紀要 75.9 s；中途夾英文 352.7 s；最後才英文 207.7 s。三場逐字稿＝對照。
  - .228 v53 (等卸完 LLM 再載 Whisper 的 A／B，各兩輪)：
    - LLM 在：c6b4716 13.2／12.5 s (各一行 hold warm failed) vs e4571a2 11.9／12.0 s。
    - LLM 不在：6.1／5.7 vs 7.0／6.2 s。
    - 修正前「載兩次」是競態 (v46 5／7 場、這次 0／2)。修正去掉最壞約 18 s，平常不見得更快。
  - 接力腳本競態：`Vxx DONE` 在 trap 收尾前印，下一支看到就開始，兩邊同時部署 (v54→v53)。v55 起 DONE 改在收尾後印。
  - **提案 ⑪ proposal/svauto-zh-yue-skip＝e1618d7** (疊在疊合 924e9dc 上)：中文會議裡 SenseVoice 把國語標成 <|yue|> 的片不比對。
    - 依據：已存中文 139 場 ⑩ 會卸 LLM 的 40 場，觸發片全是國語被標 yue；英文短詞／4 字填充詞 0 場。
    - 規則：前 5 片至少 4 片標 zh、文字沒拉丁／假名／諺文／粵語專用字 → 不比對。
      - 跳過的片當 zh 算。
      - 一串連續標 yue 最多跳 3 片 (Mac P245 低1)。
      - 最近 8 片已跳過 3 片就照比對 (P246 低1：逐段口譯每 3 片夾 zh 會讓連續上限歸 0)。
      - 字表補簡體「谂啰唔揾㖞乜啫嘥」、全形拉丁也排除 (P245 提醒3、P246 提醒2)。
    - 已存資料模擬：中文觸發 40→4、比對 82→0；英文、韓文不變。中文任 8 片內國語樣 yue 最多 2 片，所以上限不會多比對。
    - 粵語會議大多標 yue，中文情境不成立，照舊比對 (粵語本來就判支援、不成立外語模式)。
    - 隨機 320 場外語來賓整場不成立：44 (最初) → 20 → 17。
    - .228 lang_guard 相關全部 2669 passed。
    - 寫測試時抓到自己兩個錯：日文漢字＋假名被判國語；新定義的 `_LATIN_RE`／`_KANA_HANGUL_RE` 蓋掉模組原有同名正規式。
    - Mac P247：中0／低1／提醒2，**建議採用、判斷已收斂**。
      - 低1：外語來賓國語樣 yue 片很稀疏時全跳，同家族殘留，列已知限制。
      - 已知限制 11 條在 `.cc_scratch/verify/decision_combo_1223.md`。
      - e1618d7 commit 訊息裡「白卸 205 vs 153」是片數不是場數 (觸發場次都是 39)。
    - **.228 實測 v55 (13:45～15:48)**：
      - ⑪ 全套 (含 P247 測試) 21588 passed。
      - 數位直送中文 10 分重現國語被標 yue (A 3 片、B 4 片)：
        - A 疊合 6a6fd7b 第一片就觸發卸 LLM，紀要 233.79 s。
        - B ⑪ e1618d7 不觸發、錄音中預先整理第 1 段，紀要 **76.48 s**。
        - cer_num 1.21／1.11%；A 觸發後沒有誤成立外語會議。
      - PC 照位置切那 4 片做的檔案直送測資 (原音、scipy 16k→48k→16k) 49 片全標 zh：只有 PipeWire 數位直送會重現。
      - 國語夾馬來文來賓 (zh_guest)：A／B 都觸發後 23 s 成立外語會議，來賓標 ko／en、沒有 yue，⑪ 不介入。
      - ⑪ 7 語言逐字稿和 v54 一字不差；punct a／b／c 0、engine 錯 0。
      - Mac P247 已知限制 #3～#6 的確認數字寫進決定稿。
      - ⑪ 突變 20 個全被測試抓到 (PC 的 L1 鎖兩次被收回，剩的 11 個改在 .228 跑：`verify/mut_on_tree.py`，不用 git、直接改樹再還原)。
    - **⑪ 對真實收音也有用**：已存實錄照疊合＋⑪ 重放 (`verify/v55_eval.py`)。
      - GS3 喇叭→USB 麥克風中文 38 場：卸 LLM 13→0。
      - 藍牙 25 場：2→1，剩的那片 SenseVoice 寫了粵語字「嘅」，照設計比對。
      - BT／USB 中文場次標 <|en|> 的片全是底噪 (「.」「The.」)，⑩ 本來就不觸發。
      - 放寬「1 個粵語字就照比對」只救 1 片，又沒有語系自動的粵語會議當反例，不改。
  - 16:33 分階段四組各階段＝12:33、改壞 0。
  - **⑩／疊合版突變 (mut_p243，.228)**：
    - ⑩ c8b6aff 10 個抓 9 個：F4「fills_quota 不看 tail_only (錄完還卸 LLM)」漏網。疊合版靠 P242 的結構測試抓到。
    - ⑩ 補行為測試 b6ca690：記下 1 片後錄音結束，用掉最後名額的片也不觸發。.228 原版 273 passed、F4 抓到。
    - 給 Mac P243 的補件在 `.cc_scratch/mac_patches_1223e_add/`。
    - 疊合 924e9dc (含 P244 測試) 10 個全抓到。
    - 對照組 J6 第一版多讀一次 tail_only，被 P241 會記每次讀取的測試抓到；改成不碰 guard 後漏網。對照組也要對「會記錄讀取的測試」保持中性。
  - **晚上真實收音 (GS3 喇叭→USB 麥克風)**：
    - v57 中文 10 分 A／B 4 場：都 92～93 片全標 zh、0 片 yue (已存 USB 10 分也只有 1/6 會出現)，看不出差別。
      腳本兩個錯：`idle()` 用全域 `k` 蓋掉場次編號 (結果目錄互相覆蓋)、照抄 `--allow-bypass` (不做紀要)。數字取自 log。
    - **v58 ⑪ e1618d7 中文 30 分 3 場**：每場 1／2／1 片國語被標 yue，⑪ 全部跳過，journal「第一次要比對外語」0 次。
      - 紀要 80.4／57.7／81.2 s，都沿用錄音中預先整理 5 段；cer_num 2.31／2.76／2.24%。
      - topic／recap 1.0，和 11-20～23 已存 USB 30 分相同。
      - 用切片紀錄重放：沒有 ⑪ 時三場各會在第 26／21／5 分鐘卸 LLM。
    - v59 疊合 6a6fd7b (沒有 ⑪) 中文 30 分 2 場：第 1 場 1 片國語被標 yue (第 22 分) → 觸發卸 LLM (重啟 hailo-ollama 6.8 s)、停預先整理 → **紀要 327.7 s** (⑪ 版 58～81 s，約 4 倍)。
  - **Mac P248 (整包複審) 準備**：
    - 試併分支 `trial/all-1223`＝d7c2f59＝⑪ 0b364f7＋①＋②b＋③＋解 ①②b 測試衝突的 commit。
    - patch 0001～0067 對 90d1718，EXPECTED_TREE 53418a8 (PC 要 `git am --keep-cr`)。
    - .228 Linux 全套排在 v59 後。
    - Mac 基準跑出 12 failed：0067 整份取 ②b 版的 `tests/test_review_proposals_p222.py`，蓋掉 ① 20b6652 對同檔的韓→Qwen 修改。
      改用 `git merge-file` 三方合併 (base＝兩邊加入時的版本) 無衝突 → 6bdc8b5，補丁 0068 (EXPECTED_TREE e38619d)。**解測試檔衝突要三方合併，不能整份取一邊。**
    - **Mac P248 (23:28)：0 中／1 低／4 提醒，沒有只在組合時才出現的中／低項，建議整包採用。** 四個開關全關 400 場和 90d1718 不同的 315 場全歸 ⑦ 或 ⑨。
      - 低1 (③ 自己的新碼)：詞彙寫回「臺」用 str.replace 跨詞誤換。PC 修三輪：
        - bb5992c：「台」在詞首、前一字和它是常見「…台」詞就不寫回 (Mac 候選版讓「舞臺劇」永遠不寫回，一併修)。
        - 9cdbc46：詞尾的「台」和下一字組成常見「台X」詞也不寫回 (南臺→南臺灣、高臺→提高臺階)，詞彙最後兩字本身是常見詞除外。
        - b20e619：常見詞補 電視台／氣象台／天文台… (臺北把電視台北部寫成電視臺北部；電視臺+台上不寫回)。
        - Mac P249 (0 中／2 低／3 提醒，有條件採用) → 24b1ddf：拿掉「看台」(看台灣＝動詞＋地名)、右邊的「台上」「台下」(電視台下午、高台上是詞彙本身)。
        - 查表法的已知限制：表外的詞照樣誤換 (機台中斷、提高台積電)；表上的詞兩種讀法時一定一邊錯 (前台北市長、電視台詞)。只在詞彙有「臺」時發生，結果是用字不一致。
      - Mac 自己 2 個沒殺的突變補測試 (30426a6)：PX3 ②b 改回錄音語系要設回 lang_changed、PX1 語系自動只在 SenseVoice 建 guard。
      - Windows 全套偶爾卡死：P236 harness 每次 asyncio.run 建新迴圈，Windows proactor 用 TCP 模擬 socketpair，accept 等不到。Mac 0002 改成重用迴圈後整套跑完不卡。
    - **⑩ 和閒置保溫的競爭 (v60 發現，⑩ 帶進來，90d1718 沒有)**：⑩ 讓 SV＋auto 也保溫；保溫載 4B 時下一場觸發卸 LLM → 重啟 56.5 s、保溫失敗，
      失敗後 600 s 退避讓再下一場開錄時 LLM 不在 (zh10 紀要 226 s)。修 b5cff9b／ba15aac：開始時閒置、失敗時 NPU 被用 (錄音／整理／重置) 就不退避。
      - Mac P250 (0074＋0076)：0 中／0 低／5 提醒，建議一起收 (v60 失敗時是重置中 npu_reset，0074 只認錄音中接不到)。
        撞上的 v60 場次是不寫紀要的測試場次；實際使用時外語會議錄完用 Hailo 寫紀要會自己把 4B 載回，退避本來不影響 → 修正在前一場沒用 Hailo 寫紀要時才有感。
        提醒：重試沒有絕對上限 (PC 判斷可接受、不加)；間隔很短時每場撞一次重啟 (＝P239 R2)；「開始時閒置」到真送請求之間的窗 (另開題)。
      - **.228 實機 v62b**：盯 hailo-ollama「loading model qwen3:4b」一出現就開英文會議 (確定撞上)，同流程兩版：
        修正版 24b1ddf 印「被打斷 (npu_reset)：不退避」、英文後保溫重載、中文 10 分紀要 **73.5 s**；修正前 9cdbc46 照舊退避、紀要 **225.4 s**。
        v61 碰時機沒撞上 (場間只隔十幾秒、保溫 60 s 檢查一次)，zh10 74.5 s 當對照。
    - **v60 (試併產品，.228 檔案直送；Mac 沒有 OpenCC／Qwen)**：②b 400 ✓；SV＋ko／fr 固定→真 Qwen3-ASR-0.6B ✓；auto 7 語言逐字稿＝v55 ✓；
      ③ 真 OpenCC 逐字稿／紀要 臺 0、台 22／8，加詞彙「臺南」後紀要照寫回「臺南」✓ (紀要 88 s)。
    - 全套：.228 Linux 6bdc8b5 21726／9cdbc46 21901／b5cff9b 21904／ba15aac 21915 passed，Windows 30426a6 22017／ba15aac 22047 passed，都 0 failed；
      .228 突變 (PX3／PX1／詞彙寫回左右與詞表／保溫三個) 12 個全抓、對照組漏網。試併分支頭 24b1ddf。
    - Mac 補丁 EXPECTED_TREE 一律在線性 patch 鏈上算＋附四個子樹 hash (add2 一度取了分支整棵樹 6d5779b，Mac 套完是 823c75b)。

## 12-21（週一）：Mac P228 交叉審修正、閒置保溫失敗的根因 (main eeee8f5，.228 服務 eeee8f5)
- **Mac P228 (35592bf..c1f307c＋提案 v1) 中 1／低 5／提醒 8**，主線收 低1／低2／低3＋R6 (aeba900／b2ddfa0／7f03c40)，Mac 兩個測試檔 (ca289d8／ffe1482)：
  - 低1 (8ddcef1)：開頭記下的日／韓片補比對判支援時不投票、不留 Whisper 文字 (＝8ddcef1 以前)。原本日／韓文會議的支援票稀釋後面一段外語，高精度稿一片都不換。
  - 低2＋R6 (38c2581)：紀要佔位 None／N/A／なし／特になし／없음／「無。」都認得；同一段重複或寫法不同只留一條；日韓佔位夾在真條目中間也拿掉 (真條目「なしで進める」「None of…」不動)。
  - 低3 (20e6ad8)：稽核工具的月份名稱，也是一般字的 مارس／Mac／Mei／Jun／mars／mai／mayo 要緊接數字或前面是月份用語 (en mars、bulan Mac、en mayo、في مارس) 才算。
  - 驗證：.228 全套 19841 passed；SV＋auto 檔案直送 ja／ko／fr／es／en_short＋日英合成檔逐字稿和 8ddcef1 一字不差；全部 669 場已存紀要 0 改變；稽核 1,253 份結果新舊版 0 改變。
  - 不做：R4 底噪片插回 (SenseVoice 判底噪的片 Whisper 常寫幻覺短句，照外語判斷會被插進逐字稿；要先量幻覺比例)。
- **提案 v1 → v2 → v3 → v3b** (proposal/sv-early-defer-more-v2＝8e48cc0，沒合併；Mac P228／P230／P231 三輪審完都處理)：
  外語會議成立前標日／韓的片最多記 6 片；前 DEFER_MAX 個記下的照 8ddcef1 補，之後的「多記的」要 (a) 觸發片判外語 (drop_extra_early) 且
  (b) 這場補比對已有 2 片判外語 (extra_backfill_allowed，EXTRA_BACKFILL_MIN_FOREIGN；P231 低1：1 片時開頭一片誤判就整場打開) 才補；
  TTL 90 s 只丟多記的、用觸發片叫 Whisper 之前的時間 (P230 R3)；上限 6；外層 finally take_pending (P230 R11)。
  Mac P231：400 場隨機每場都等於主線或 v2、沒有比兩者都差的場。取捨：西文會議開頭真日／韓文招呼、只有 1 片判外語的開頭＝8ddcef1。
  .228 (v32)：全套 20153 passed；檔案直送 ms_short cer_num 13.52% (現行) → 5.76% (開頭 5 段換 Whisper)、es／fr 逐字稿不變；藍牙 ms 韓文亂碼 0。
- **底噪片掉一句 → 提案 proposal/sv-noise-gap-insert＝066f437** (沒合併)：原本怕插進 Whisper 幻覺；量 .228 全部 *.live_asr.json (147 場、3.5 萬 SV 片)：
  SenseVoice 判底噪又有 Whisper 比對的 42 片，判外語的 37 片都是真句子 (法／西／馬來測資整句)、0 幻覺，5 片空字串；從即時稿掉了 25 片。
  做法：切片迴圈記 SV 沒出字的片 (live_gap_recs)，錄完補換前 insert_foreign_gaps 在外語會議把判外語的 Whisper 文字照位置插回 (錄音中不插)。
  .228 (v30)：檔案直送 7 語言逐字稿不變；藍牙 ms 插回「…Topik pertama ialah latihan.」(離線估算同場 cer_num 14.98→11.37%)。
  Mac harness (P223／P228 測試從 meeting_minutes 用 AST 抽碼) 要跟著抽 n_gap..n_retro。
- **兩個一起** (量測用合併 e205b0f＝v3＋插回)：藍牙 ms 13.59%、韓文 0、插回 1 段 (單獨插回 25.17%、單獨 v3 14.77%、現行 26.3%)；檔案直送 ja／es 逐字稿不變。建議一起採用。
- **閒置保溫偶爾失敗的根因** (4edcb83 讓 prewarm_hailo 記下回應碼後抓到)：錄完 Whisper 還 hold NPU (閒置 10 s 才放) 時閒置保溫就送了 →
  hailo-ollama 載入 qwen3:4b 失敗 (HTTP 500 status=74 HAILO_OUT_OF_PHYSICAL_DEVICES) → 之後每個請求都「Got model」就回 500「LLM not loaded」，
  直到下一場開錄重啟 hailo-ollama 才好 (12-21 11:28 → 11:49)。一般 LLM 請求都會先 _free_npu_for_llm、遇到 LLM not loaded 會 heal_not_loaded，只有 prewarm_hailo 沒有。
  eeee8f5：prewarm_hailo 也先放開 NPU、LLM not loaded 走背景重置。.228 驗證 (`.cc_scratch/stage_cer/v27b_heal.sh`)：服務停掉、hailo-ollama 重啟成空的，
  `npu_hold_load.py` 外部開 VDevice 時叫載入 → 500 status=74，放開後 → 500 LLM not loaded (＝原本卡住的樣子)；啟動服務，第一次閒置保溫 (60 s 後)
  碰到 LLM not loaded → 背景重置 (重啟 hailo-ollama＋載 4B) 84.5 s 完成，/api/ps 有 qwen3:4b。全套 19844 passed；中文 3 分 cer_num 1.62%、紀要 181.5 s (＝v23)。
  外部 VDevice 要在服務停掉時開：服務在跑時 NPU 可能被 stt 子行程或 hailo-ollama 佔著 (v27 第一次就是這樣沒做出卡住狀態)。

- **12-21 晚上：一起採用的分支 `proposal/sv-foreign-start`＝21702a9** (沒合併；main 25ae59b＋v3b 系列＋底噪插回，cherry-pick 沒衝突)：
  記片／丟片／取出待補片包在同一把鎖 (232645f，Mac P231 R4／P230 R2)。Mac P232 交叉審 (中 0／低 2／提醒 9) 收兩個測試 commit 並修：
  低1 插回只看錄完時的 foreign_mode()，前半日韓英、後半外語的會議會把前半底噪片的 Whisper 翻譯／幻覺插進去 → `insert_foreign_gaps` 插之前看那個位置的前後段
  (`_foreignish`：用了 Whisper 的字、或有 Whisper 文字且判外語)，都不是外語段就不插 (藍牙馬來文第 1 片、西文亂碼開頭照插)；
  低2 save_live_asr 在插回之前、存檔少了 use=whisper → 插回搬到存檔之前，P223／P228 harness 改成插回兩句＋補換兩句分開抽。
  已知限制：英文會議被標 ko、開頭又有兩片底噪幻覺時鄰段規則分不出來 (最常見的「Thank you for watching.」strip_outro 先清掉)。
  PC 完整 20371 passed；隨機測試換 12 組種子 (P232 插回位置 3600 場、P228 切片序列 3600 組) 48 passed；PC 本機 19 場切片紀錄補量：英文為主的多語場次判外語的底噪片 24 片也都是真句子。
  .228 還沒驗 (PC Wi-Fi 16:59 起斷線)；驗證腳本 `.cc_scratch/stage_cer/v35_fstart3.sh` (全套→暫時部署→檔案直送 7 語言比舊版＋藍牙 ms＋punct／engine 稽核)。
- **等 Andrew 決定的提案一起採用 (PC 檢查)**：①依語系預設引擎 0630a07、②P145 a c636445／b a091a0e、③台／臺、⑦ 21702a9 各自併進 main 都沒衝突，各自再加 ⑦ 也沒衝突；
  ①＋② 同時選只有 tests/test_review_proposals_p222.py 衝突 (兩邊都新增、差在各自修好的 strict xfail)。量測分支 main＋①＋②a＋⑦ 20441 passed、①＋②b (取 ②b 版、拿掉 B-1 xfail) 20094 passed。
  ③ 加進去在 PC 多 6 個失敗＝PC 沒 OpenCC (台灣用字修正只在有 OpenCC 時套用)，③ 單獨套 main 也一樣 → tai-proposal2 加 d14e61b (測試期望改看有沒有 OpenCC)。
  ①② 動的檔案從分支點 aaaf8fc 到 25ae59b main 都沒改過；③ 改的 _TW_FIXES，稽核／評分工具都把臺統一成台，不會誤報。

## 12-20（週末夜間）：紀要「定稿才改字」＋中文逐字稿「是」的同音字 (main 7701094，.228 服務 8e50c23)
- 紀要後處理新增的最後幾步，都只改字、不改挑哪幾條／哪幾列：生成迴圈寫滿同一數字的條目拿掉 (e273b0d)、摘要／決議黏在同一行的「- A：x - B：y」換行 (c338956)、
  待辦「上線測試的部分」→「上線測試」(1e8c07c)、待辦事項重複的負責人／時間拿掉 (4e360d9)、「X方面，決議試／室／市／師」→「決議是」(1921924)。
  驗法：PC `.cc_scratch/ltr/replay_diff.py` (後處理鏈和 post_process_minutes 同順序，check_chain 自動比) ＋ .228 `.cc_scratch/stage_cer/minutes_dump.py` 全部已存紀要 (約 634 場) 逐場比。
  兩個「在挑條目之前就改」的版本 (一行多條先拆、待辦先改寫成「安排X」) 各有場次把別的議題／待辦擠掉 → 不採用。
- 中文逐字稿「待辦事項是／決議是／負責人是」的「是」被聽成 市／試／室／師／事 (596 份逐字稿 77 處、參考稿 0)：`zh_text.zh_marker_shi` 接在 fix_for_language zh／auto＋母帶保底。
  第一版 (bd47f5a) 只靠排除表，自己補測真詞發現「待辦事項市值／決議試算／決議試營運／決議市場」會改錯 → 3c9d108 改成看前後文，Mac P224 再補 (225f23e：人名要常見姓氏開頭等)。
  .228 全部 JSON 14.3 萬字串改 193 處全是目標錯字；已存逐字稿 cer_num 只變好 (62 份，平均 −0.08 點)；部署後中文 3 分 2.26→2.10%。
- 紀要數字稽核 `tools/e2e/minutes_num_audit.py` 修掉一串誤報 (標題日期、$800k／200M、1,500臺、「30 萬」空白、250–300M、5萬3135、e2e_vi／de 跳過)；
  12 月 4B 紀要「逐字稿沒有的數字」真錯只剩 2～3 處 (LLM 原始輸出就錯)。
- 已知限制 (不改)：剩下的常見錯字 (工安→公安、再→在、回歸→迴歸、訂→定、支→只) 是兩邊都是真詞、參考稿寫法慣例、或測資專有詞 (應體／任體／財物部)，不寫死規則 (程式裡不放測試詞表)，留給會議詞彙／MacBERT。
- **外語 *_short 測資的議題別名補齊 (ee20264／e3a83d3)**：韌體補「程式更新／軟體更新／固件」、訓練補「培訓／課程」、訂單補「試單／注單／訂購」(「教育」不加，安全議題有「安全再教育」)。外語會議的中文紀要原本 topic_coverage 偏低 (ar_short 已存 10 份平均 0.475 → 0.725、ja_short 0.4 → 0.5)；**拿 12-20 以前的外語 topic 數字比較時要用新測資重算**。阿拉伯文「單次 vs 分段」A/B 重算後分段 topic 0.95、單次 0.56；**但再查紀要日期：分段 5 場訓練日期全寫錯成「9/9」(逐字稿「الثاني من سبتمبر」＝9 月 2 日)、單次 4/4 對** —— 錯在 LLM 的分段筆記原始輸出 (summary_raw 就是 9/9，混用 日/月 與 月/日)，不是後處理。有取捨 (議題 vs 日期正確)，維持現行分段，交 Andrew 決定 (DAILY_20261221「候選」)。
- **阿拉伯文紀要日期：改分段筆記提示詞這條路量完不採用 (12-20 晚，分支 proposal/map-date-as-spoken＝52c590d 留紀錄)**。
  掃 .228 全部外語 *_short 紀要 (`.cc_scratch/stage_cer/date_scan.py`)：系統性寫錯只有阿拉伯文 (訓練 9/9 ×5、工安 15/8 ×3 與韌體 15/3 ×6 寫成日／月順序)，英文 85／85 對。
  第一版提示詞範例「9月2日」剛好是測資日期、4B 照抄 (工安事故日也寫 9月2日)，結果作廢；第四版用佔位「X月X日」＋「說星期幾就照寫星期幾、不要推算日期」：
  阿拉伯文各 3 次真日期寫對 1/12→9/12、日月顛倒 5→0，但「週四前」被推算成「4月1日前」(編的日期 6→10)；中文 30 分各 2 次 recap／topic 不變、筆記保留的日期 45→40、數字 191→175、期限 32→28 → 中文變差，不採用。
  阿拉伯文日期維持已知限制 (或改一次整理，見上一條取捨)。
- 藍牙健康檢查 (12-20 03:00，c338956)：中文 10 分到達 100%、cer_num 1.11%、紀要重點／議題 1.0；英文 en_short 99.7%、0.53%、1.0。
- 藍牙健康檢查 (12-20 晚，38c2581＝12-20 全部產品改動，GS3→耳麥，有紀要)：SenseVoice 中文 10 分 到達 99.9%、cer_num 1.31%、紀要 73 s；en_short 0.18%、96 s；Qwen3-ASR-0.6B 中文 10 分 2.82% (前 5 場 1.31–1.81%：逐字比對全是聽錯、和「是」無關；離線把 SV 場與 Qwen 場母帶都餵 Qwen 重放 S0 3.12 vs 4.38% → 是那次錄音較難)、紀要 100 s，en_short 0.00%；Whisper-Medium 中文 10 分 5.09% (藍牙 Whisper 本來就差)、紀要 224 s (錄完重載 4B)，en_short 0.00%。六場重點／議題全 1.0、紀要多編數字 0、engine_audit 4 份正常 (370cc57 起 e2e 結果才有 stt_engine)。
- **SV＋語系自動：法／西文會議第一段亂碼換不掉 (12-21 凌晨，8ddcef1，已部署 .228)**：藍牙 SV＋auto 日韓粵西檢查時發現 es_short 開頭「上の エペセモスラル を…」，查已存結果 fr_short 9 場開頭都是「본, 그 소라 해.」——第一片 SenseVoice 標 <|ko|>／<|ja|>，外語比對只看標 en／yue 的片，這片沒有 Whisper 文字，外語會議成立後也換不掉。改成開頭 DEFER_MAX 片標日／韓的也先記下來、之後一起補比對 (sv_lang_guard.wants_early_defer)。.228 檔案直送 (同機改前／改後)：fr_short cer_num 8.86→3.34%、es_short 9.31→4.77%、開頭亂碼 0；ja／ko／en 逐字稿一字不差；全套 19,734 passed；punct／engine audit 全正常。藍牙 (GS3→耳麥，同晚)：es_short cer_num 9.82→7.26%、fr_short 5.08%，開頭都是正常的西／法文；中文 10 分 SV＋auto 1.26%、紀要 1.0／1.0 (中文不受影響)。高精度稿也受益 (12-21 06:5x .228 暫時打開高精度稿、檔案直送 SV＋auto fr_short：高精度稿開頭「說話人1：Bon, commençons la réunion…」、韓文／假名 0；量完設回關閉)。後續 (沒合併)：藍牙馬來文前 6 片都標 ko 時只補到第 1 片 → 提案分支 proposal/sv-early-defer-more＝a12a362 (外語會議成立前最多記 6 片、觸發片判支援就不補)，見 DAILY_20261221「候選」。

## 11-26（#61）：語音語系加馬來文 (ms)、阿拉伯文 (ar)（Andrew demo 後要求；.228 數位直送，不出聲）
- 測資：YouTube 新聞／訪談／podcast 各取 3 分，`.cc_scratch/foreign_audio/fetch_ar_ms.py`、`fetch_ms2.py` → `wav16k/ar__*`（4 段）、`ms__*`（7 段），來源在 `sources.jsonl`。
- 選單（fa9b8ee）：跟 fr／es 一樣 SenseVoice 不支援 → 即時稿、高精度稿用 Hailo Whisper-Small 固定語言。
- ar：固定 ar 與自動偵測結果相同，內容可讀，RTF 0.32–0.46。**ms：Whisper 的 ms 常輸出英文 → 送 Whisper 時改用 id（07c073b）**：
  7 段英文輸出 28–34% → 20–31%、馬來常用字 1–6% → 5–10%，印尼專用字 ≤ 1.7%。存的語系仍是 ms。
- 量測工具陷阱：`tools/whisper_lang_survey.py --force native` 原本沒有 ar／ms 對照 → 預設 zh，輸出中英亂碼像產品壞掉（5210343 修）。
- 即時翻譯翻中文的重複迴圈（b46b91c）：ar 52 段有 5 段「這種情況，這種情況…」寫滿 num_predict。串流每 8 token 檢查、偵測到就停；postfix 收成一次。
  ar 翻完 29/47→40/44、延遲 p50 99→22 s、max 143→54 s；ms 19→27/48、p50 172→95 s（仍落後：馬來文夾英文字多，Hailo 上限）。
- 紀要條列迴圈（b652886）：「30 years, 30 years…」7 次（generation_loop_start 要 10 次）。replay 107 場改 2（含 11-19 越南文 Hà×N），變差 0。
- 數值比對（bec6b88）：阿拉伯數字 ٠–٩、小數點 ٫、千分位 ٬；ribu／bilion／trilion、ألف／مليون／مليار。阿拉伯字母算外語（430dae7）。
- 已知限制：ar／ms 紀要一般水準（ASR 把 12 trillion 寫成 million、小模型幻覺「P.A.TNAA」）；紀要語言照舊依 detect_language（ar／ms 出英文紀要）。
  12-20 更正 (.228 實機 ar_short 檔案直送)：detect_language 只分 zh／en，阿拉伯字母不算拉丁字母 (拉丁字母 < 20 → zh)，**阿拉伯文會議現在出中文紀要**；馬來文／法文 (拉丁字母) 出英文紀要。行為沒改，只更正上一句。
- 12-20 紀要多編數字量化 (`tools/e2e/minutes_num_audit.py`，先修掉稽核誤報：標題日期秒數、$800k／200M、1,500臺、「30 萬」空白、「250–300M」範圍；15eb829／7a027ea／7b19dae＋範圍與 M)：.228 全部已存 1,227 份，中文 835 場紀要裡有、逐字稿沒有的數字 20 個、英文 146 場 8 個、日文 29 場 4 個、法文 38 場 1 個。4B 時期 (12 月) 的真錯只有 2～3 處，都在 LLM 原始輸出 (summary_raw) 就錯：30 分測資尾段「客戶訂單：200 億」(逐字稿 200臺，同一份測資 11-22／12-01 各一次)、60 分「預算 450 萬」(逐字稿 350 萬，數字混到別的議題)；英文紀要「hardware 300M yuan」照的是 Whisper 英文逐字稿「300 million yuan」(錯在辨識，不是紀要)；11 月舊模型另有英文「$500,00」少一位 4 場。太少又集中在同一份測資，不加後處理規則 (怕只對這份測資有效)。
- .229：14:18 更新到 14c5178（Andrew 開口）。
- swap_growth 超標（數位 30 78／68、藍牙 30 124）：**同環境 A/B，0211cda 與 430dae7 都是 93 MB，其他指標相同** → 不是今天修改造成。
  監控檔（`.cc_scratch/swapab/swap_timing.py`）：增量全在錄音結束那 1 分鐘，RAM avail 仍 ≥ 4.1 GB，uvicorn RSS 同時下降（自己的冷頁換到 zram0，swappiness 60）。
  .228 當時已開機 2 天（11-24 起），前幾天同測項 0–58 MB。門檻 64 要不要改（例如看結束總量）等 Andrew 決定。
- 11-27 swap 判定改看總量 swap_max_mb ≤ 512（0ecbfca）；重開 .228 後數位 30 swap 0/0。
- 11-27 **數位 30 基準變了（不是程式退步）**：重開後 6f9ad9a facts 0.9385／cer_num 0.0214、430dae7 同環境 0.9433／0.0219；之前 0.9645／0.018。
  差異都是同音專名（台揚→臺陽、課長→科長、閘道器→鍘到期）。把「台揚通訊、工業閘道器、課長、劉課長、東元工業」當會議詞彙套回新逐字稿，
  差異 16 → 1（剩 張／章工程師）→ 之前盒子上很可能有一份會議詞彙（`/dev/shm`，重開清掉；原內容已無紀錄）。
  之後比數位 30 要註明盒上詞彙；無詞彙基準約 facts 0.94／cer_num 0.022。
- 11-27 熱點對照（.228、熱點無手機連線）：家用 5G／熱點 2.4G／熱點 5G 藍牙到達 100.0／99.9／99.9%，.229 掉包未重現；熱點改 5G（6f9ad9a）。
  `tools/ci/deploy_on_pi.sh` 不部署 `gpio_driver/`（.228 11-27 手動更新；.229 未查）。
- 11-27 16:12 .228 實機走網頁熱點切換：確實開在 5 GHz ch36。看門狗沒切回是因為有一台裝置（22:9c:5c:d1:10:87，沒有任何網頁請求）一直連著熱點
  （設計：有人連著就暫停倒數；記得熱點的裝置自動連上也算）。另查到 bug：切回家用 Wi-Fi 後路由器被當成熱點客戶端、看門狗永不結束
  → f90a494 修好，.228 實機驗證行程 2 → 0。看門狗原本 journal 沒有任何訊息（stdout 緩衝），一併修好。部署腳本加 gpio_driver 不一致提醒。
- 11-27 法文回歸 → 紀要交替重複 08a761c。收 localnote@mac P1–P3（128d518…47b5ab2）：表格列被收成一格、**「Taipei 101」被換成「Hsinchu 101」**
  （0211cda 引進；譯文漏掉原文縣市時觸發，PC 重現後確認修好）、5 GHz 熱點 nmcli 逾時不退回 2.4 GHz、fix_meeting_terms 整理兩次不一致。
  Windows 全套 2385 passed／90 skipped、.228 2468 passed／7 skipped；replay_diff 08a761c 全部 0 改變。
- 11-27 上一場尾端翻譯和新會議搶 Hailo（1574009）：法文接馬來文，馬來文 11/50、p50 205 s（單獨跑 27/47、83 s）；修後背靠背
  24/48、p50 116 s（第 2–4 段 40／58／54 s，修前約 190 s；仍比單獨跑慢一些，上一版單獨跑 p50 95 s，一場差異在跳動範圍內與否未驗證）。
  另收 P5（紀要交替重複第一段比不到）；KEY5 按鍵路徑補 5 GHz 逾時退回 2.4 GHz。
- 11-27 .229 新 Issue 2 筆（熱點 2.4 GHz、手機連著，藍牙到達 99.3／99.5% → 熱點掉包假說基本排除）：日文假名原樣留在中文譯文卻算翻好、
  漢字多的日文短句被當中文、譯文抄出翻譯提示詞、一長串「．」（dffce74、8954fd4）。.228 日文實機：誤翻成英文 1→0 段；保留原文 5/14、內容錯誤屬模型限制。
  收 Mac P7–P11（紀要去重漏網、KEY5 兩頻段都失敗立即回家用 Wi-Fi、譯文後處理一次穩定）。全套 2426 passed／.228 2509 passed、replay 全 0 改變。
- 11-27 晚：中翻英拿掉編造鐘點／年份（01afbbd；真實 10,829 段改 57）。Mac P18 抓到它把「兩千零二十五台」的 2025 當年份刪掉
  （PC 重現確認）＋P13 逐字號碼吃「零件／歸零」的零；P19 句尾句點被吃。收 2cbe00b、a650a89、7bd5c4e：2613 passed、replay 0 改變。
- 11-27 20:10 數位 30（01afbbd）PASS：facts 0.9645／cer_num 0.018／紀要 59 s；結果 glossary_terms 記到盒上 24 個詞彙（16:53 由 PC 192.168.50.3
  POST /api/glossary）→ 確認「重開後 0.94」是詞彙被清掉造成。比數位 30 要看 glossary_terms。

## 11-20 晚～週末（#60）：週末計畫 W1–W6（Andrew 11-23 回來 review；早報草稿 .cc_scratch/loop/monday_report_draft.md）
**週末定稿摘要（11-23 07:20）**
- 週末在 .228 跑 46 輪（W1–W46）都 PASS：數位 5／30／60／120／240、英文、法、西、藍牙 30／60、GS3 30／60、podcast、Whisper 即時稿、會後翻譯 7 語言。
- 即時翻譯：送翻前修同音錯字、組長 → Team Lead、數字混寫／80K／萬後接數字／序數分數、人名拼音、姓名職稱、常見商用詞、中文星期；中文 30 分保留原文 5 → 0–1、英文譯文夾中文 8 → 2（只剩地名新竹）；重放 16,803 句：208 → 50。錯字率、紀要不變。
- 錄音中 RAM +38–42 MB/h 線性（60／120／240 同速），swap 在上限內；上一場尾端背景翻完（6b2abe3）、紀要整塊重抄提早停（74ff581）。
- **.229 沒有更新**（週末熱點模式連不到；11-21 21:38 自動執行被權限檢查擋下）。建議 aa31b01（實機全過）：`! bash .cc_scratch/tmp/b1_run.sh aa31b01`。
- 11-23 上午（.228，不影響 B1 建議）：a8fc4bf 「李先生」→ Mr. Li；pyflakes 清未用 import（e1eb556、2438d16）；f016bbe TTS 沒給路徑時 TEMP_AUDIO_DIR 未定義（潛在 NameError）；
  97bf10a／ba0f3c4 兩處 except: pass 改成印原因。下午（dr 指示）全 repo except-pass 清完：c532f0e、207a07d、ebd02a4、2a34e05、cd5e8e6（共約 100 處 → _log.debug，行為不變；
  telegram_agent 的 TTS 也有同樣 TEMP_AUDIO_DIR bug 已修）；未用 import 清理（e1eb556、2438d16、fdee7e1、d7bc9dd）；requirements-dev 補 fastapi／httpx／pydantic／requests／pypinyin（435bef5，乾淨 venv 驗證）；
  test_api_endpoints 離線化（26d7859，mock Hailo／BT，Mac 6 passed、tests/ 833 passed）。W52–W54 在 .228 過；16:2x 起 .228 連不上，ebd02a4 之後的 commit 只在 gitlab 分支 wip/offline-api-20261123。W47–W51（數位 5／30／60）、Issue 回報 API 冒煙、W52 GS3 30（ba0f3c4：cer_num 0.0235、fact 0.965）都過。舊程式還有 99 處 except: pass，要不要整理待決定。
- 11-23 晚（.228 仍連不上，只做離線；本機 main 3a66726，還沒推 main，wip/offline-api-20261123 同步）：Windows 上 tests 完整收集（bt_link_stats 匯入不需 fcntl、stt_worker／sv_worker 的 pipe 測試在 Windows skip）；
  pyflakes 全 repo 收尾（刪掉重複的 /manifest.json 等）；Task 28 第一、二步 /api/metrics（API 路由與每次 LLM 呼叫的 P50／P95／P99、慢請求 JSON log）；
  收 Mac 分身 S1–S7：約 300 項離線測試、bt_hub 只送訂閱的分頁、tools/*.sh 支援 macOS、姓氏讀音 曾 Zeng／覃 Qin、故障降級 4 項（暫存檔、LLM 串流錯誤、壞切片檔、壞回報）；
  S6 審查找到的 metrics method、telegram TTS 路徑、Hailo 切片錯誤洗版已修。Windows 1071 passed。
  要 Pi 才收：8369672 hailo_engine 偵測、114f509＋1e8b550＋c29e1e4 熱點名稱含「ap」、2a1acb6 Whisper 數字範圍／重複數字／非 16k WAV → 本機 verify/mac-held，
  .228 回來先跑 `.cc_scratch/tmp/after_recover.sh`（main 打包＋scp＋Pi 上 recover_regress），過了推 main，再 verify_mac_held.sh（A/B）與 num_guard_eval.py。
  21:00 後再收 S9–S14（潤稿長行、紀要不切數字、期限「前」同義〔重放找到誤留「週前」已補〕、其他文字判外語、SCO 計數歸零、英翻中萬／億精度、
  翻譯單位不切數字、保底迴圈守 should_stop、日文含漢字不當中文）；S8 部署閘門與 S14 潤稿預填停止進 verify/mac-held。
  36 個 mac commit 對帳：main 28、verify 7、不收 1（bd23da2）。本機回歸工具 .cc_scratch/ltr/replay_diff.py（CLAUDE.md 重點十）。
  自己的候選 verify/num-guard：修同音字不能改中文數字的數值（MacBERT 快修每場都走這條），要 Pi 上 GS3 實錄量過才收。
  23:00 後：自己審 async 路徑修 get_bt_status／TTS 卡 event loop（8fe11dc）；S16–S19：錄音剛開始不丟高精度稿、錄音中不載 MacBERT、翻譯取消關 Hailo 串流、
  LLM 健康檢查不卡 loop（verify）；1,500 million、萬億 Decimal、紀要重複條目、期限不把金額／版本號當日期、「3/15」不拆（main）；
  bac9cfd 我推測會讓 MacBERT 快修字數 +1 整份丟掉 → Mac 窮舉／e2e 模擬證實（main 本身也偶發）→ 連同 973e6a7（MacBERT 路徑逐字對齊）進 verify，
  Pi 上 quickfix_ab.py 用真 MacBERT A/B。.228 回來的完整流程：after_recover.sh → verify_mac_held.sh（8 關，失敗即停）。
- 11-24（.228 Andrew 09:1x 強制 power cycle 後回來）：斷線＝Wi-Fi 斷 17 h、系統一直活著（hailort log 07:18／09:02 有寫），非熱點看門狗；journal 只在 RAM、根因查不到
  （待 Andrew 決定：persistent journal、Wi-Fi 自救）。回歸 1d52a5b PASS → main 雙推 435bef5..1d52a5b。verify_mac_held 8 關：mac-held 18 commit 全過 → d795868 雙推；
  第 4 關一度 FAIL＝腳本緊接上一場、NPU 被會後工作佔（單獨重跑兩版都 0.0981），腳本加 quiet() 等待。num-guard v1／v2 不收（實錄沒擋到真錯，e2e 測資擋掉
  「式二月→十二月」「已百→一百」等對的修正）。c73d24c：metrics 取消不算 LLM 失敗、3 個環境相依測試修正（Windows platform.ver 撞假 Popen、子行程啟動慢、
  Pi OpenCC 臺／台）。.228 c73d24c：數位 30 分 PASS（cer_num 0.018、fact 0.967）、en_long PASS（cer 0.0779）；中→英即時翻譯 276 段夾中文 2＝都是「新竹→New竹」
  （待 Andrew 決定地名）。94e0181：保留原文的段記 kept 原因。BT30（GS3→RichChipAN、c73d24c）跑中。
- 待 Andrew 決定：翻譯時錄音中先整理紀要（預設勾）、外語即時翻譯上限、.229 版本、地名英文譯名。同事 Issue 回報：.229 連不到，未拉回（.228 只有自測）。

- W1 Issue 回報（3ea6c8e）通過：閒置回報 4 檔（audio 3 分 1.68 MB、feedback.json 12 KB、service.log 1,681 行、transcript）、zip、壞 id 404、重啟後仍在、
  錄音中回報不影響（1 分 PASS）；錄音中附錄音讀到半截檔 → 45cb670。使用說明 claude_context/ISSUE_FEEDBACK.md。.229 17:51 依使用者指示更新到 3ea6c8e。
- W2（3ea6c8e＋即時翻譯 auto）全 PASS：數位 5／30／60／en_long cer_num 0.0153／0.018／0.0179／0.0779、swap 0；藍牙 30 0.0183、封包 100%；
  GS3 30 0.0221、紀要 56.7 s；podcast 30 紀要 43 s、tail 1.4 s。
- 即時翻譯延遲的來源：30 分前 10% 段落 p50 ~7 s，之後錄音中預先整理紀要（每段 ~35–40 s）插入時升到 30–75 s；
  podcast 真人快速對談（5.3 中文字/s → 中翻英 ~4.1 tok/s，Hailo ~4.5）加預先整理超過上限，延遲 27→157 s 一路累積。W5 量「預先整理讓路 45 s」。
- 5 分紀要秒數與輸出 token 成正比（約 0.25 s/token），開翻譯時較慢是輸出長度波動，不是翻譯。
- W3 120 分（3ea6c8e＋即時翻譯）PASS：cer_num 0.0183、fact 0.986、紀要 83 s、RAM 峰值 4,184、swap +6；翻譯 1,148/1,148、p50 38 s；
  錄音中 RAM +40.8 MB/小時（60 分同速、線性，非洩漏；4 小時會議約 +160 MB）；服務沒重啟。W1–W3 全過。
- W4（0f76515，SenseVoice 480 字批次）：30 分 ×2 PASS、翻譯 p50 23.3／28.6 s（目標 ≤ 15 未達）；fr Whisper 尾端 8.2 s；錄音中回報 audio_note 正確。
- 推算：fixture 中翻英需 ~3.0 tok/s＝Hailo 67%，加錄音中預先整理（每段 ~35–47 s）接近飽和；延遲前 10% ~6 s、預先整理開始後 30–70 s。
- W5「預先整理讓翻譯 45 s」：p50 34.8 vs 26.0、紀要 69.7 vs 65.8 → 不採用，已移除（64d54a3）。
- W6（92c935e，.229 候選）：5／30 PASS、Issue 回報閒置＋錄音中正確 → READY。
- W7「錄音中不預先整理」（PI5_SUMMARY_PREMAP=0）中文 30 分 ×2：翻譯 p50 11.6 s、p90 29.3（有預先整理 26.0／64.9），紀要 140.7 s（65.8）。
- W8 podcast 真人快速對談不預先整理：翻譯 p50 57 s（有 65）、紀要 156 s（有 43）→ 語速快時沒幫助。即時翻譯 vs 紀要速度列使用者待決。
- W9 92c935e 藍牙 30 PASS（cer_num 0.0194、封包 100%）。
- 074a512（dr 11-21 指示）：網頁「翻譯時錄音中先整理紀要」選項（預設勾＝現狀）。W10 同版同測資開／關：
  中文 30 分 開 翻譯 p50 32.5／p90 72.7 s、紀要 74 s；關 10.1／37.7 s、紀要 134 s；cer_num 0.0176、fact 0.969 兩邊相同。
  podcast 30 開 翻譯 p50 144 s、紀要 36 s；關 41 s、紀要 189 s。結束時設定還原為開（預設）。
- W11 240 分（最長會議）＋即時翻譯（074a512）PASS：cer_num 0.0184、fact 0.996、紀要 49 s、RAM 峰值 4,139、swap +39；翻譯 2,251/2,251、p50 40 s；
  錄音中 RAM +37.5 MB/小時（60／120／240 分同速、線性）。
- 即時翻譯品質：a37cdf4 送翻前套術語修正＋會議詞彙（W12：送翻原文「任體／黃專元／工業鍘」10 → 0、譯文 Yellow Yuan／clamp 0，cer／fact 不變）；
  c7fec32＋b7b08a7「組長」Captain → Team Lead（每場 4–5 次 → 0，W13 驗證中）。
- W14（b7b08a7）數位：中文 60 分 cer_num 0.0189、fact 0.982、紀要 69 s、RAM 4,286、swap +35、翻譯 p50 21.5 s；en_long cer 0.0785、翻譯 32/32。
- 即時翻譯「保留原文」減少：3954f4e＋41a3d3b（即時稿「十0」、譯文「80K」數值比對誤判）W15 30 分 5 → 2 段、cer／fact 不變；
  914215b 擴大到「第1三個」「第一7二個」「一20臺」（W11／W12／W14／W15 原文 23 種混寫逐一核對都換對；W17 30 分保留原文 1、cer／fact 不變）。
- 6b2abe3：紀要出來後馬上開下一場時，上一場剩下的譯文在背景翻完再存（W14 60 分 562/566 的原因）；單元測試＋W18 實機重現（紀要出來那一刻 273/274 → 立刻開下一場 → 上一場 276/276）。
- 914215b 實機（B1 候選，11-21 晚）：藍牙 30 封包 100%、掉包 0、cer_num 0.0199（92c935e 0.0194）、facts 0.960（0.962）、紀要 65 s（76）、
  即時翻譯 261/261 p50 14 s；GS3 30 cer_num 0.0212（前 0.0221）、fact 0.967（0.962）、紀要 79 s（近 7 次 57–79）、tail 0.7 s；W19 Whisper＋翻譯 5 分 tail 4.1 s。
- podcast 30（勾預先整理）紀要：074a512 36 s、914215b 50／50 s、dc4ae4b 38 s。50 s 那兩次是最後一段 Hailo 生成超過 33 s 沒寫完、由 CPU 備援 48 s 收尾
  （hailo-ollama log 請求順序正常、沒有翻譯插隊；紀要程式沒改）→ 模型生成長度變動，CPU 備援把上限壓在約 50 s。翻譯 p50 85 s（074a512 144 s）。
- dc4ae4b（翻英文夾中文時挑最少）W20 30 分 PASS（cer 0.0176、fact 0.969、紀要 66 s）；夾中文段數每場 3–8 段變動大，看不出差異（邏輯上不會變多）。
- dc4ae4b 夜間實機：GS3 60 cer_num 0.0221、fact 0.981、紀要 70 s（沒翻譯時 57 s）；藍牙 60（第一次）封包 100%、掉包 0、cer_num 0.0218、facts 0.978、
  紀要 55 s、錄音 CPU 6.3%、即時翻譯 528/528 p50 20 s。
- dc4ae4b 數位 120 分＋翻譯（W23）：cer_num 0.0183、fact 0.986（同 W3）、紀要 81 s、RAM 4,302、swap +49、翻譯 1,148/1,148 p50 29 s、錄音中 RAM +38 MB/h。
- ef76a4e：英文職稱後的中文人名轉拼音（「Team Lead蔡」→「Team Lead Cai」，W11–W20 真實譯文 7 處全對）；9803332：中文星期換英文（「on周二」→「on Tuesday」）。
  中文 30 分夾中文段數 W20 8 → W24 3 → W26 2（只剩地名「新竹」），cer 0.018／fact 0.9669 不變；W25 GS3 30（ef76a4e）cer_num 0.0235、fact 0.957（聲學變動內）。
- B1：914215b 通過 11-21 晚實機，但 21:38 自動執行被 Claude Code 權限檢查擋下（.229 也連不到），等使用者決定。
  之後的 9803332 也補齊實機（W28 藍牙 30 封包 100%、cer_num 0.021、facts 0.969；GS3 30＝ef76a4e；數位 30／5／en_long）→ 建議 `b1_run.sh 9803332`。
- aa31b01：姓名後中文職稱改看原文「常見姓＋職稱」（「Project经理」不再變 Manager Project；原文許經理、譯文 Xiang经理 → Manager Xu）；45 處核對全對，重放 15,337 句夾中文 206 → 48。
- W39 數位 30（a55b860）PASS；W36 藍牙 30（a55b860）封包 100%、cer_num 0.0253、facts 0.960（在 B1 標準內，聲學變動）；GS3 30 cer_num 0.024、fact 0.960；
  W38 podcast 紀要 40 s。W40（aa31b01）數位 30 PASS、藍牙 30 封包 100%、cer_num 0.0203、facts 0.962；W41 藍牙 60（aa31b01）封包 100%、cer_num 0.0203、facts 0.970、紀要 76 s；W42 podcast 紀要 40 s、翻譯 266/266 p50 60 s；GS3 30 cer_num 0.0228、fact 0.957 → **aa31b01 實機全過，B1 建議改 `b1_run.sh aa31b01`**。
- W43 數位 120 分＋翻譯（aa31b01）PASS：cer_num 0.0183、fact 0.986（同 W23）、RAM 峰值 4,148、swap +0、翻譯 1,148/1,148 p50 26 s、目標語言 99.6%、數字 942/942；W44 GS3 60 cer_num 0.0247（dc4ae4b 0.0221）、fact 0.974（0.981），在標準內。
- W45（aa31b01）5 分＋en_long PASS（en_long 紀要 71 s；5 分紀要 118 s 是生成較長 473 tokens）；W46 藍牙 30 再一次 cer_num 0.024（W40 0.0203）→ 同版藍牙每場差約 0.004。
  重放 16,803 句英文譯文：夾中文 208 → 50（剩地名新竹）。
- W37 數位 60（0291ce3）PASS：cer_num 0.0179、fact 0.982、翻譯 567/567 p50 17 s、保留原文 3、英文譯文夾中文 0／564。
- 會後翻譯 full10（0291ce3）／full11（a55b860）：6 項同 full9；日文「3分の1」譯成 one-third 對不上 → a55b860 譯文認得序數／分數詞（third、quarter、half）。
  full11 那句仍保留原文：模型前兩次翻成 3/4（擋下正確）、第三次「a third」少了 1 → 不再放寬（會讓 3/4 通過）。
- W34 數位 240 分＋翻譯（20df75d）PASS：cer_num 0.0185、fact 0.992、RAM +39.6 MB/h、峰值 4,114、swap +46、翻譯 2,253/2,253 p50 38 s、保留原文 9（W11 31）；
  紀要 78 s（W11 49 s：同樣剩 2 段，這次 Hailo 生成較長，35＋39 s）。
- 英文譯文夾中文再處理（11-22，週末 11,979 句真實譯文核對）：79d193c 姓名後中文職稱（「Wang经理」→「Manager Wang」，41 處）、
  d51b471 常見商用詞（报价／全员／出差／培训，35 處，沒有新增雙空白）、0291ce3 中文姓＋職稱（蔡组长 4 處）；重放全部 11,979 句：夾中文 185 → 43（剩地名新竹 37）；20df75d 混寫數字要接量詞（日文「第3四半期」不再變 34）。W35 驗證中。
- 會後完整逐字稿翻譯（tr_full 7 項）full8（74ff581）／full9（b1ad670）vs full6（06d3180）：保留原文、數值、夾中文 6 項相同；
  ja→en full8 有 2 單位因「5萬3135円」被換成「50,0003135」保留原文 → b1ad670 萬後接數字合併，full9 0。en_long→zh 81–97 s（full6 64 s）是模型把下一句
  譯文填到這一行、單句重翻 1–3 次的變動（A/B 關掉 08dcc6b 一樣），不是退步。
- 74ff581：紀要整塊逐字重抄時提早停止（歷史 79 份只中 2 份真重抄）。英文 en_long 紀要偶爾 133 s（8 份有 3 份寫滿 600 tokens，11-19 就有）是「決議」段換句話重述摘要，
  74ff581 抓不到、也沒有安全的條數上限（正常決議 2–9 條），不再追。
- 搬到 Mac 的前置（dr 11-21 指示）：tools/*.cmd 金鑰讀 PI5_SSH_KEY、新增 shell 版 6 支＋pi_common.sh（.228 實測輸出與 cmd 相同）、*.sh 固定 LF、
  CLAUDE.md 路徑一般化、check_feedback.sh 相對路徑、喚醒提示詞 .cc_scratch/loop/wake_prompt.md、tests/test_tools_shell.py。

## 11-20 白天（#59）：即時翻譯、語音語系、即時稿引擎切換、/health（給使用者看；量測在 .228，數位直送不出聲）
- 即時翻譯（9551f92 起）：SenseVoice 即時稿每段送 Hailo LLM 翻譯（網頁翻譯同一套；錄音中只用 Hailo）；網頁「🌐 即時翻譯」選 自動（外語→中文 (zh)、中文→英文 (en)，使用者確認的預設）／一律英文／一律中文／關閉。
  A/B（SenseVoice，開／關翻譯，同測資）：5／10／30 分、en_long 全 PASS，cer_num、fact 開關相同；延遲 p50 8.2／8.5／33.3／11.4 s、p90 13.7／22.7／59.0／17.7 s；
  翻成目標語言 95.7–100%、數字 32/32、73/73、212/212、27/27；RAM 峰值差 −25～+312 MB。30 分延遲較長是錄音中預先整理紀要同時用 Hailo。
  發現並修：Whisper 即時稿＋翻譯尾端等待 23.6 s（門檻 10 s）、德文外語比對＋翻譯尾端 70.8 s／紀要 261 s、紀要比關翻譯慢 7–26 s →
  錄音結束暫停翻譯並中止進行中的請求、紀要出來再翻（6d28bdc／7522968／feabc78／de8dd47）。
  Whisper 即時稿（法／西語系或手動選 Whisper）＋即時翻譯：Whisper 與 LLM 同用 Hailo NPU，翻譯一跑即時稿就落後。量過的讓路方式（法文 6 分）：
    正在轉或排隊都讓路（de8dd47）尾端 4.7 s、翻譯 p50 130 s；只看佇列（2cfed60）尾端 11.8 s、p50 287 s；只看佇列＋480 字批次（0345357）尾端 19.8 s、p50 245 s。
    中文 Whisper 5 分：de8dd47 類 p50 32.5 s／只看佇列 13.9–17.1 s（尾端 4.7–5.6 s）。→ 即時稿優先；45fcc9c（全讓路＋240 字批次）量測中。
  .229 於 14:40 更新到 de8dd47（使用者指示先更新；備份 20261120_143953；health／設定 API／網頁正常）。
  45fcc9c（全讓路＋240 字批次）：法文尾端 5.8 s、高精度稿 fr；SenseVoice 30 分批次版翻譯 p50 20.3 s（前 33–40）、紀要 58.7 s（前 69–81，關 52）。
  .229 於 16:04 更新到 45fcc9c（備份 20261120_160413；health／設定 API／網頁正常，即時稿設定仍是 Whisper）。
  **硬體上限（量測推算）**：外語即時翻成中文要生成 法 7.1／德 5.3 中文字/秒（原文 19／12 字/秒 × 譯文比 0.37／0.44），Hailo qwen3:1.7b 約 4.5 tok/s，
  NPU 全給翻譯也追不上 → 外語即時翻譯會越落越後（6 分會議約一半段落要等紀要後才翻完）。中→英約 3 tok/s，追得上。
  可行方向（要使用者決定）：外語只翻每段摘要句、或外語會議改成會後完整逐字稿翻譯（已有）、或接受延遲。
- 語音語系（1d9968f）：網頁「🗣️ 語音語系」自動偵測／中文 (zh)／英文 (en)／法文 (fr)／西班牙文 (es)（印地語、阿拉伯文使用者決定先不做）。
  zh／en：SenseVoice 或 Whisper 固定語言；fr／es：SenseVoice 不支援，即時稿自動改 Whisper、高精度稿整份用 Whisper 文字；即時翻譯跟著語系。
  驗證：zh（SV）5 分 PASS cer_num 0.0163、en（SV）en_short PASS 0.0451、auto 5 分 PASS 0.0153；fr／es（de8dd47）尾端 4.7／6.2 s、紀要 49／28 s、
  高精度稿為法／西原文（之前 fr 尾端逾時沒存 Whisper 檔→亂碼英文，5fd3d31 修）；zh＋Whisper cer_num 0.12（Whisper 本身，SV 0.016）。
- 即時稿引擎切換：網頁「📝 即時逐字稿」本來就有（/api/config/live_asr，下一場生效、不用部署）；兩種在 .228 都測過（Whisper 不翻譯 5 分 PASS tail 1.0 s）。
- /health：不再因 redis（舊佇列）顯示 degraded（7bf19bb），.228 healthy。雲端每小時排程 dr 已停用，互動鎖註明停用（1af865a）。
- 選單補語言代碼（4045a21），.228 網頁截圖確認。

## 11-19 晚上～11-20 早上摘要（給使用者看；細節在 11-19 晚上 #58 條）
- 修改（全部 .228 實測、已推）：網頁翻譯第一段 80→28 s（c1ccd44）；CPU 小模型中翻英回簡體中文 16/60→0（06d3180＋27edeac＋a24bf00＋a8f7996）；
  高精度稿英文黏字 23→0（e72929b）、行首句號 2→0（15c7830）、數字被拆開「10月2 1日」5→0（e1f7c75）；紀要重複迴圈停止改 CPU 重寫（d143b91）；
  英文紀要夾的外語條目翻英（465e700，這幾次模型本來就寫英文、尚未實機觸發）。
- 回歸（新房間）：藍牙 30 三場 cer_num 0.0212／0.0276／0.0214（回到 0.02–0.035，下午偏高結案為舊房間）；GS3 30 三場 0.0183／0.0205／0.0224 PASS；
  GS3 60 PASS 0.0219、紀要 57 s、RAM 3,850、swap +0；podcast 30 紀要 39 s；en_long PASS。60 分稿完整翻英 34.6 分、第一段 25 s。
- 待決：.229 是否更新到 e1f7c75；即時翻譯做不做與目標語言；雲端每小時排程要不要停；.229 即時稿設定（Whisper）要不要切回 SenseVoice；/health degraded（redis 遺留）。
- .228 = e1f7c75；.229 = 48c8dc5（沒動）。

## 11-18 摘要（給使用者看；細節在 #50）
- SenseVoice（預設即時稿與高精度稿）遇到德／西／法／印尼／越／泰語會輸出近似英文的亂碼（例：法「à la forme négative」→「Allaform negative Lu」）。
  模型只支援中／英／粵／日／韓，語言標記本身分不出來 → c4bddc3：SenseVoice 標英文／粵語的片另外用 Hailo Whisper（NPU）比對，
  這場最近 8 片多數是外語時改用 Whisper 的文字；高精度稿用整場前後片判斷。
- 結果：GS3 喇叭外語實測，即時稿改成原語言 舊 0 → 新 48／53 片（德 11／13、西 8／8、法 8／8、泰 7／7、越 7／8、印尼 7／9）；
  中文、英文、粵語、日、韓、台語、中英夾雜在 2,202 片離線模擬與重放中 0 片被換、高精度稿一字不差。GS3 30 分（SenseVoice）與英文 en_long 回歸 PASS。
- 限制：每場第一次比對要載入 Whisper，首片會晚約 8 s (12-19 ae2e985：錄音中 Whisper 不再閒置 10 s 就放開、開錄先載 → 一場英文 3 分載入 4 次 → 1 次、逐字稿不變；但輪流模式開錄要先卸 LLM，首片仍約 12 s；12-19 1ac4234：Whisper 還沒載好時先出 SenseVoice 的字、載好後補比對 → 英文第一段字 12.4 → 0.6 s、英法中逐字稿不變，**此限制已解**)；印尼語 Whisper 有時直接寫成英文翻譯；網頁選 Whisper 即時稿時高精度稿外語仍是亂碼。
- .228 部署 c4bddc3（11-18 09:56）。
- 11-18 中午（#51）：網頁選 Whisper 即時稿時外語高精度稿仍是亂碼 → 9edff6c：Whisper 即時稿每片的文字存起來，高精度稿照舊整段 SenseVoice，
  對到時間後同樣規則換成 Whisper 文字。GS3 喇叭實測外語段變原語言；中文／英文／粵／韓／台語離線重放一字不差；GS3 30 分（SenseVoice）PASS。.228 部署 9edff6c。
- 11-18 下午（#52）：外語會議紀要第一次量測（德／西／法／印尼／越／泰／日／韓 6 分 ×8）。修好的：錄音中預先整理固定用中文提示詞 →
  英文與外語長會議的紀要中英混雜（英文 5,361 字會議實測：中文字 80 → 0，預先整理 121 s → 30 s，recap／topic 不變）（93f7377）；
  照抄英文提示詞的「Topic name:」、只剩「Decided」、編出來的「Meeting held on…／Attendees:」行（e1a1809、864f8e9；640 份中文／英文存檔紀要一字不差）。
  沒修（有數據、沒有一邊全好）：小模型看不懂越南／泰／韓文時會照範本編會議；改用中文提示詞內容較多但慢 5–7 倍、會編人名。外語要不要一律出中文紀要等你決定。
  GS3 30 分與英文 en_long 回歸都 PASS。.228 部署 864f8e9、即時稿 sensevoice。
- 11-18 14:03 使用者要求更新 .229 給別人測：主 session 把 b2994ba（含 9edff6c、c4bddc3、731876e）部署到 .229（raspi543，沒用 LN_DEPLOY_FORCE，部署前 state=idle；
  備份 .deploy_backup/20261118_140323；/health 正常，degraded 只是 redis 沒連上，部署前就這樣；.229 即時稿設定原本就是 whisper，沒改）。.229 之後仍不碰。
- 11-18 晚上（#53）：即時稿 Whisper 模式 GS3 30 分 swap 超標，在 864f8e9 上重測 2 場（含服務重啟後立刻跑）都 PASS（swap +0／+10 MB），重現不了 → 不改；
  11-17 超標的場次都緊接在 hailo-ollama 壞掉或重新載入之後，記為觀察（swap 是 zram，不寫 SD）。
- 11-18 夜（#54）：紀要兩路同時改成「Hailo 閒著時也做 CPU 手上那段，先寫完的用」（1c0ac78）；錄音結束後的尾端切片不再為外語比對載入 Whisper（aae60ea）。
  podcast 紀要 74.1 → 46.6 s、藍牙 30 分 80.2 → 50.4 s（各 1 場）；GS3 30 分、藍牙 30 分 suite 都 PASS 20/20。
- 11-19 凌晨（#55）：結尾總結「同一件事交給不同人」的待辦兩列都收（0133af4，GS3 60 分 recap 0.8333 → 1.0）；GS3 240 分除 swap 增量外全過
  （swap 推測是 zram 被清空後的第一場長會議才增量，未直接驗證；之後兩場 60 分 +0／+2）；外語混合沒變差。.228 目前 0133af4。
- 11-19 上午（#56）：網頁翻譯「連同完整逐字稿一起翻」（7e24f0c、224eac6；30 分會議中翻英約 14 分，翻好的先顯示）；
  英文／外語會議逐段重點不再只剩議題名稱（b29a174）、「議題：議題」重複清掉（82791e4）。.228 目前 459bd6b。
- 11-19 13:43 使用者收回 .229、要求更新：.229 部署 5a69da9（備份 .deploy_backup/20261119_134310，未設 FORCE、部署前閒置；/health 正常、網頁翻譯勾選框與 /api/translate_transcript 都在、journal 無錯誤）。
  兩台現在都是 5a69da9；.229 即時稿設定 sensevoice。
- 11-19 下午（#57）：網頁翻譯多國語言自測修正——數字翻錯 0（原本「200萬」→「200,000」等 5 處）、外語行會翻、翻中文的漏翻解決；
  外語會議開頭亂碼片段改用 Whisper 文字（61faa6a，今晚驗證）。.228 移到新房間。.228 目前 77fc9bc（今晚換 61faa6a）。
- 11-19 18:00 使用者要求 .229 update 到最新：.229 部署 48c8dc5（備份 .deploy_backup/20261119_180040，未設 FORCE、部署前閒置；/health 正常、翻譯／外語補換程式碼都在）。
  .229 即時稿設定原本是 whisper（使用者設定，沒改）。61faa6a 外語開頭補換今晚在 .228 驗證。
- 11-19 晚上（#58）：新房間回歸（48c8dc5）藍牙 30 ×2 cer_num 0.0212／0.0276（下午舊房間 0.0459／0.0589 → 結案為舊房間收音環境）、
  GS3 30 PASS 0.0183、podcast 30 紀要 39 s、en_long PASS。修：高精度稿英文跨片黏字 23→0（e72929b）、句內換人切點落在標點「說話人2：. The…」2→0（15c7830）、
  完整逐字稿翻譯第一段出現 80→28 s（c1ccd44）、翻英保底不收整句中文（a24bf00）、CPU 那路第三次換 Hailo 模型（27edeac）、
  模型照抄「N|」時依序對應（a8f7996）、翻英系統提示詞要求每行英文（06d3180：CPU qwen2.5:3b 60 句回中文 16→0，兩次重現）。
  GS3 30 分 1200 字中翻英：c1ccd44 後一度 6 句留中文、288 s → 06d3180 後 0 句、206 s（第一段 120 字；360 字 182 s 但第一段 80 s 才出現，採 120）。
  11-20 00:xx d143b91：單次紀要陷入重複迴圈（越南文「Key Participants: Hà, Hà…」寫滿 600 tokens、138 s、待辦決議沒產生）時停止、改用 CPU 重寫；
  用那次的原始輸出模擬串流在第 160／1250 字觸發；部署後 vi／de／es 外語、數位 run_suite 1／3／5 分＋en_short 全 PASS、沒有誤判。
  外語 06d3180：泰文即時稿已是泰文但 Whisper-Small 原始輸出就是亂碼（已知限制）；fr／id 紀要與 b29a174 同水準。
  11-20 02:3x 465e700：英文紀要裡夾的外語條目（法 3、德 2，離線檢查）翻成英文；部署後 fr／de／es 與數位 3 分＋en_short＋en_long 全 PASS（這幾次模型本來就寫英文，未觸發）。
  GS3 60（d143b91）PASS cer_num 0.0219、紀要 57 s、RAM 3,850；60 分高精度稿 14,511 字完整翻英 34.6 分、第一段 25 s、保留原文 5 句（原稿數字錯字）。
  最終版 465e700 實機：藍牙 30 cer_num 0.0214、facts 0.957、封包 100%；GS3 30 PASS 0.0224、fact 0.960、紀要 76 s。
  完整逐字稿 7 項 full6：數值全對、保留原文 0、中翻英 197 s、其他 52–88 s；紀要 22 項 v7 與 v6 相同（沒翻成目標語言 8 行、數值 0），沒變差。

## 11-16 白天～11-17 早上摘要（給使用者看；細節在 #46、#47）
- 11-17 下午～晚上（#49）：Whisper 即時稿「不是英語卻輸出英文／亂碼」用 YouTube 真實外語實測（12 種、44 段＋中英文對照，約 2,200 片）。
  真正修得到的根因是「輸出含假名／諺文就一律改用中文重解」把真正的日／韓文變成亂碼中文（常夾英文翻譯）→ 731876e 改成只有這場會議主要是中文時才重解：
  日文正確 6 → 49／52 片、韓文 0 → 92／104 片，中／英／粵／台語輸出一字不差；已部署 .228，GS3 喇叭外語實測與 GS3 30 分（SenseVoice PASS；Whisper 只差 swap 一項，舊碼同樣 FAIL）確認。
  印尼／韓／德偶爾整片寫成英文是 Whisper-Small 模型本身（指定正確語言也一樣），HailoRT 沒有可調參數，沒修。
- .228 目前 9c5b338（11-17 04:51 部署）；.229 還是 11-16 09:10 的 821a88a（交給別人用，沒動；**11-18 14:03 已更新到 b2994ba**，見 11-18 摘要）。GitHub／GitLab 都推到最新（9c5b338 之後只有文件）。
- 使用者決定照做：紀要兩路同時＋錄音中預先整理預設開、RAM 門檻 4,800；藍牙不用 CVSD、直接 mSBC（pw-dump 確認 codec = msbc）。
- 修好的問題（每項都先離線重放比對、測資不變才部署，再實錄驗證）：
  - 真人對談（podcast 2 人）分成 12 人 → 2 人：說話總時長 < min(15 s, 1%) 的群不算一個人（36ed8a6）。測資 12 份 11 份不變、1 份變好。
  - uvicorn 記憶體一場比一場大（4 場 440 → 1,280 MB）→ 潤稿／快修用完 MacBERT 後 malloc_trim（f430683）：4 場穩定 544 MB；
    podcast RAM 峰值 5,011 → 約 3,650 MB。
  - 紀要照抄提示詞範例：「教育訓練：…」標籤、「X：-」空條目、「X：蔣」、只寫範例標籤、「無相關議題」「沒有具體…內容」、照抄逐字稿口語、
    「教育訓練的重要性」這種照範例編的整條 → 6 個 commit（0b64981、215bc24、52fd2f5、6531be7、9bd170e、9c5b338），全部只在「逐字稿沒講過」或「沒有結尾總結」時作用。
  - 沒有總結的長會議摘要只涵蓋前段 → 平均挑各段（a860000）。長會議的逐段重點存進 summary_raw，之後可追查（40a14d0）。
- 驗證（全部 PASS）：GS3 240 分 ×1（紀要 94 s，早上 premap 關 1,583 s；RAM 4,121 MB；66.7 °C）、GS3 60 分 ×1（紀要 72.2 s、RAM 3,845 MB）、
  GS3 30 分 ×5、藍牙 30 分 ×4（arrival 100%、dropout 0%）、podcast 30 分 ×10（第 1 次是修正前：12 人、RAM 5,011 MB；
  第 2 次起說話人 2、RAM 3,617–4,007 MB、紀要 47–62 s）。
- 沒改、記著：
  - 分說話人：藍牙收音時 HsiaoChen／HsiaoYu 兩個相近女聲，7 場有 2 場被合成一人（群中心 cos 0.803／0.832；GS3 收音 ≤ 0.725）。
    podcast 真人的碎群要靠 0.80–0.84 的合併才收回 2 人 → 沒有單一門檻兩邊都對，不改。11-16 17:36 那場記的「4 人」其實也是合錯＋一個雜群，已更正。
  - 沒有總結的會議裡「取消」等字在列舉中被當決議（只見 1 次，沒有標準答案不敢收緊）。
  - 小模型對真人對談的數字常寫錯（例：日薪 600／2600 塊、「一年出 1800 款」寫成 1800 塊）；偶有殘句（「AI 進步與」）。
- 等你決定：.229 何時更新到最新版（11-18 14:03 已更新到 b2994ba）。

## 三天自測迴圈摘要（給使用者回來看；細節在下面各項）
- 11-14 改進並部署 .228（.229 沒動，仍是 907b74b）：
  - 說話小聲／離麥克風遠：即時稿能量快篩降到 -44／-68 dBFS（d128c39）→ 小 33 dB 的實錄即時稿從幾乎全空變成事實召回 0.70；
    高精度稿 VAD 漏句補回（c2baebc）→ 同一份從整份空白變 0.56。一般音量所有數字不變。
  - 開頭長時間沒人講話：網頁「推論時差 127 s」指標修正（997d045）；靜音後下一片用短切片，首字快約 4 s（c320f73）。
  - 高精度稿格式：開頭「................」、「討論，。」、行首「說話人2：。」、靜音片「그.」全部消失（0024aa6／c42dd09／6e07388／02120eb），
    6 份母帶 CER／事實召回／說話人數與修正前完全相同（c42dd09 把 % 當標點的退步由 A/B 抓到，6e07388 已修）。
  - 測試工具：pkill run_suite 會留下播放器，改成會收尾（be0dea2）。
  - 高精度稿偶爾一片人聲被判成韓文（藍牙 30 分出現「연봉 증시에서…」）：夾在中文中間的單片日／韓文改用主要語言重解（158a729），
    找回「陽工程師負責通知所有使用者」，其他 6 份母帶輸出不變。
  - 長會議紀要兩路同時整理（中文；28c0c52＋ce62a31）：Hailo 從前面、CPU Ollama 從後面同時做，30 分 約 195 → 146–148 s、
    120 分 約 840 → 561 s，recap／議題覆蓋不變；但 CPU 模型多吃約 2 GB，整理階段 RAM 峰值 3.4–4.3 GB、e2e 門檻 3500 MB 11 場沒過 10 場
    → 11-15 10:47 改回預設只用 Hailo（40dd84b，PI5_SUMMARY_DUAL_MAP=1 才開；#43）。之前這幾場寫的「PASS」是我沒看 suite 判定，已更正。
  - 高精度稿（分說話人）出得更快：沿用錄音中 SenseVoice 已辨識的切片，不再整段重新辨識（eecaf88）；
    30 分 212 → 90 s、10 分 75 → 33 s、60 分 429 → 187 s、藍牙 30 分辨識 152 → 34 s；一般音量準確度不變（五份 A/B 三好兩壞），
    小聲錄音明顯變好（cer_num 0.43 → 0.31：即時稿用的是壓縮前的 PCM）。
    再把兩個 VAD 分兩條執行緒同時跑（4cc35b7）：藍牙 30 分辨識 33.8 → 19.3 s、60 分 66.3 → 36.7 s，輸出完全相同（#42）。
    紀要只用 Hailo 時 CPU 閒著 → 高精度稿在紀要整理的同時就跑（316c089）：藍牙 30 分錄音結束後 125 s 就有高精度稿（之前約 288 s），
    比紀要還早 61 s；紀要秒數沒有量到變慢、RAM 多約 330 MB（#44）。
  - 4 小時會議錄完到逐字稿就緒 26 s（門檻 15 s）：原因是同步等波形峰值（解碼 4 小時母帶 21.9 s）→ 改背景算（307feef），30 分 1.1 s（#45）。
  - 連續 8 場會議沒有記憶體／檔案／行程累積（#29）。
  - 4 小時會議：錄音中記憶體平穩、紀要召回 1.0；但錄音結束時回放檔修平把整段載入記憶體（RAM 峰值 6.75 GB、swap +1 GB）
    → 改成串流（6aaaf15），4 小時那份峰值 44 MB、輸出一模一樣。
- 驗證過、不需要改：SenseVoice 前拉高音量沒用；一人小聲時流程沒丟字（是收音極限）；持續背景噪音不會冒幻覺字；英文 en_long PASS；
  藍牙 10／30 分 PASS（30 分紀要 195.6 s；漏的那項是結尾總結把「新竹」聽成「青竹」）；GS3 30 分 PASS（紀要 193 s）。
- 已知限制（沒改）：網頁改選 Whisper 即時稿時，小聲的人會被 Whisper 的 -55 dBFS／Silero 閘門擋掉；會議 1 的自動高精度稿跑到一半
  就開始錄會議 2 → 會議 1 的高精度稿不會補跑；合成測資相近聲音偶爾多分／少分一人；中文會議裡只講一句的日／韓文會被改用中文重解。
  12-20 現況：Whisper 小聲閘門那條 12-19 做了開關 `PI5_WHISPER_QUIET_VAD_ON_GAIN=1` (預設關，合成點擊雜訊會被放大；見下面 #18)；日／韓單句被改用中文重解那條 12-19 量化：已存 97 場只有 4 片會觸發、全是本來就亂碼的片 (見 #28)，兩條都維持現狀。
- 需要使用者決定：錄音中預先整理（premap）維持關閉；真人會議驗證（#7）；
  紀要兩路同時要不要開（快 25–33%，代價整理時多 2 GB 記憶體、超過 e2e 門檻 3500 MB；#43）。

## 三天自測迴圈待辦（2026-11-13 18:40 起；做完一項就標 ✅ 與數字）
1. ✅ 紀要分段 1100 字（split_transcript CHUNK_SLACK，commit 501a81a）。exp_chunk_sum.py，同一份即時稿 old／new：
   10 分 g10sv 108–114→76–81 s、g10w 95–98→81 s、b10sv 108–110→76–81 s；30 分 g30sv 249／263→206／207 s、b30sv 266／262→227／229 s；
   召回全部 1.0，只有 g10w「T14 庫存負責人」old 3/3 漏、new 2/3 漏（沒有變差）。out_chunk/results.jsonl。
2. ✅ 即時稿保留切片結尾句號（tidy_live_transcript 句末標點優先＋live_join_sep 全形句末不補空白）。
   第二、三輪（舊稿空白補回「。」＝newp vs 原稿＝new）：耗時持平或略快（10 分 65–81 s、30 分 194–219 vs 206–238 s）；
   召回只差同一項「T14 庫存負責人」：逐字稿本身是「劉科長」，要模型自己改成「劉課長」才算對；g10sv newp 漏 2/7、new 0/7，g10w newp 0/2、new 2/2 → 一好一壞，視為雜訊。
   這是顯示錯誤（網頁逐字稿 10 分稿 86 處句號不見），採用。out_chunk/results2.jsonl、results3.jsonl。commit b77ed83。
   20:22 部署 b77ed83 到 .228（備份 20261113_202232；health 回 degraded 是 redis 沒連，ollama／Hailo 正常；live_asr=sensevoice）。
3. ✅ 部署後新錄音驗證：GS3 10 分＋藍牙 10 分（SenseVoice），看紀要耗時、召回、逐字稿句號。
   GS3 10 分（acoustic_gs3/20261113_202305_10min，b77ed83）：紀要 67.3 s（同條件 11-13 中午 SenseVoice 場 104–108 s）、recap 1.0、topic 1.0、
   cer_num 0.0131、fact_recall 0.986；逐字稿 2142 字、句號 105 個、空白 0 個（修正前同類稿句號 15、空白 86）。
   藍牙 10 分（bt_ab/20261113_2042_10min_b77，run10_b77.log）：PASS；紀要 66.5 s、3 段（11-13 下午同條件 104–110 s）；cer_num 0.0146、fact_recall 0.986；
   到達 100%、掉包 0%、錄音中 CPU 5.6%；句號 108、空白 0。recap 0.833：漏「T1 韌體上線日期」——逐字稿總結本身就辨識成「10月1日」（實際 10月11日），是 ASR 錯，不是紀要。
   21:16–22:52 remote-devices 連不上（503／timeout，PC 端），期間 Pi 上的測試照常跑完；22:53 恢復。
4. ✅ fix_meeting_terms 對 SenseVoice 稿：18 份高精度稿（.cc_scratch/pe/fmt/fmt_eval.py）套用前後 cer_num 全部變好，約 0.06→0.045（快修後 0.036→0.028）。
   但改的地方大多是測試講稿的人名／術語（你→李（協理）、洋／陽→楊、人→仁、炸到期→閘道器、富里州以→副理週一；edits.txt），
   是 Whisper 時代照測試稿寫的規則 → 測試分數因此偏好看約 1.5 個百分點，真實會議靠「會議詞彙」。
   決定：即時稿照舊套用（11-12 已決定保留，一般中文誤改率 0.25%）；不加到高精度稿快修（會把測試專屬規則擴散出去）。
5. ✅ 60 分 GS3 長錄音（即時 SenseVoice）：記憶體、sv_worker、紀要耗時、穩定性。
   22:53 開跑（acoustic_gs3/20261113_225343_60min，b77ed83，v60_b77.log）。錄音中 3 分→38 分：uvicorn RSS 1034→1036 MB、sv_worker 387→388 MB、
   可用記憶體 6.0 GB 持平；即時稿 38 分 7734 字、持續增加。
   結果 PASS、errors 0：紀要 436.8 s（之前 3 場 Whisper 即時稿 443／485／477 s）、recap 1.0（之前 0.67／1.0／0.67）、topic 0.8（之前 1.0，5 個議題關鍵字漏 1）、
   cer_num 0.0178（之前 0.1507）、fact_recall 0.975；SenseVoice 520 片、NPU 0；錄音中 CPU 平均 5.6%、RAM 峰值 2790 MB、swap 不增加。
   錄音結束後 refine 期間 uvicorn RSS 一度 1535 MB，refine 完回到 1040 MB（不是累積洩漏）。
8. ✅ 即時稿首字延遲：網頁「首字 10.5 s」（第一片要等緩衝滿 9.5 s）。b207c03 第一片改 3–5 s 找停頓下刀。
   基準（first_chunk_time）：GS3 10 分 9.9 s ×3、藍牙 10.0 s；推論 0.4–0.6 s。00:10 部署 b207c03（LN_DEPLOY_FORCE=1，前一個使用者是我自己的 60 分測試；備份 20261114_001027），
   00:10 開跑 GS3 10 分（v10_b207.log，acoustic_gs3/20261114_001045_10min）：first_chunk 5.3 s、cer_num 0.0126、recap 1.0、topic 1.0、紀要 81.7 s，
   但第一片只切到開場的「好。」（<|zh|> EMO_UNKNOWN）→ 被底噪過濾略過，第一段字 00:11:03 才出來（約 14 s，比原本 10.5 s 還慢），開頭少了「好」。
   → 8156e90 改成第一片 5–7 s；first_stt_text_time 改成只記第一次真的出字（原本每段都覆寫）。待條目上限 A/B 跑完再部署、再跑 GS3 10 分。
   00:57 部署 1692d59（含 8156e90），GS3 10 分（acoustic_gs3/20261114_005711_10min，v10_1692.log）：第一片 7.3 s 進 STT、7.7 s 出字「好，我們開始今天的週會。」（原本約 10.5 s），開頭完整。
   整場：cer_num 0.0146（GS3 10 分 SenseVoice 場次 0.0126–0.0161 之間）、fact_recall 0.971、recap 1.0、topic 1.0、紀要 80.6 s（10 分場次 66–110 s）。採用。
9. ✅ 長會議條目上限：60 分會議分段 14→13，summary_limits 摘要上限 9→8 條。改成照字數估段數（summary_limit_chunks，commit 1692d59）。
   A/B（exp_limits.py，同一份 60 分稿 g60sv 各 2 次，out_lim/results.jsonl）：cur 8 條、議題覆蓋 0.8／0.8；fix 9 條、1.0／1.0；召回都 1.0；耗時 399–420 vs 424–427 s。採用。
10. ✅ 英文會議（即時 SenseVoice auto 語言）GS3 聲學：01:14 開跑 en_short＋en_long（acoustic_gs3/20261114_011436_en，en_1692.log，1692d59）。
   前 40 s 即時稿正常（7.8 s 出第一句英文），但發現英文的「, 」被即時切片清理換成全形「，」（「Okay，let's start…」）。
   → ecdf19d：clean_live_segment，兩邊是英文字母／數字時保留英文標點；單元測試加 5 例。待本輪英文跑完當基準，部署後再跑一次比較。
   基準（1692d59）PASS 2/2：en_short cer 0.035、fact 1.0、recap 1.0、topic 1.0、紀要 71.4 s；en_long cer 0.070、fact 0.967（漏 T7 供應商名稱）、recap 1.0、topic 1.0、紀要 82.0 s。
   最後逐字稿與紀要本來就沒有全形逗號（「，」只出現在錄音中的即時預覽），所以這個 bug 只影響錄音中的顯示。
   01:30 部署 ecdf19d，再跑英文（acoustic_gs3/20261114_013046_en，en_ecdf.log）：錄音中預覽已是「Okay, let's start…」。
   PASS 2/2：en_short cer 0.0315、fact 1.0、recap 1.0、topic 1.0、紀要 50.8 s；en_long cer 0.0674、fact 1.0、recap 1.0、topic 1.0、紀要 131.9 s。
   en_long 紀要慢是模型寫完三段後又寫「---\n**Recap:**」把內容再抄一遍，寫滿 600 tokens（原文 2113 字、清理後 905 字）→ 第 11 項。
11. ✅ 單次紀要提早停止：summary_utils.minutes_extra_start（摘要／待辦／決議依序寫完、決議至少一條後又開 ---／**／## 新區塊 → 停止生成）。
   ln_e2e 下 21 份單次紀要原文有 2 份這樣多寫（都是英文，多寫 246／633 字）。
   A/B（early_repo、exp_early.py、out_early/results.jsonl，同一份稿 new／old）：英文 enl×3、ens×3 觸發 2 次，召回／議題全部 1.0；
   en_long new 69／113／84 s vs old 131／94／68 s（平均 89 vs 98）、en_short 42／48／53 vs 57／42／55；中文 a5／a5b 8 次都沒觸發（同一條路徑，
   a5 一次 recap 0.67 是 LLM 雜訊）。commit bf59bce，02:26 部署 .228。
   中文 5 分單次紀要 455–580 tokens 的原因另看了一次原文（exp_raw5.py，a5）：這次 298 tokens、74.8 s、沒有多寫區塊；長短是模型每次輸出不同，不改。
12. ✅ 藍牙 30 分回歸（bf59bce，即時 SenseVoice）：02:27 開跑（bt_ab/20261114_0227_30min_bf59，run30_bf59.log）；60 s 檢查到達 100%、掉包 0%、即時稿正常有句號。
   PASS、errors 0：紀要 185.1 s、7 段（11-13 下午同條件約 250 s、8 段）、recap 1.0、topic 1.0；cer_num 0.0242（之前 0.0205）、fact 0.965；
   到達 100%、掉包 0%、補零 0.26 s；錄音中 CPU 5.5%；句號 313、空白 0。自動高精度稿：說話人 5（實際 4，同一句 TTS 重複 3 次的已知假象）、ASR 152 s＋分說話人 77 s。
13. 網頁檢查（Playwright，03:08，藍牙 30 分那場）：逐字稿區刻意顯示 ASR 原文 transcript_live（ui.html 1431 行註解；「任體」7 處，
   給紀要用的 transcript 已修成「韌體」），不是 bug；沒有「。 」；英文字母間的全形逗號只出現在引擎說明文字。
14. ✅ 120 分 GS3 長錄音（bf59bce，即時 SenseVoice）：03:09 開跑（acoustic_gs3/2026111​4_0309*_120min，v120_bf59.log）；看 2 小時錄音的記憶體、
   sv_worker、紀要（約 24 段、跨 2 個 Hailo 載入視窗）耗時與召回。實際目錄 acoustic_gs3/20261114_030908_120min。
   42 分：uvicorn RSS 922 MB、sv_worker 403 MB、可用 6.0 GB；即時稿 8518 字持續增加。
   84 分：uvicorn 922 MB、sv_worker 403 MB、可用 6.0 GB（都沒有增加）；即時稿 16949 字。
   結果 PASS、errors 0：紀要 825.8 s、24 段（每段 29–41 s；跨 Hailo 載入視窗沒有出錯），recap 1.0、topic 1.0；cer_num 0.0177、fact 0.973；
   逐字稿 24951 字、句號 1264、空白 0；SenseVoice 1056 片、NPU 0；錄音中 CPU 5.7%；RAM 峰值 3913 MB、swap 只多 4 MB。
   自動高精度稿：說話人 4（正確）、ASR 621 s＋分說話人 156 s。
   對照之前 2 場 120 分（數位直送、即時 Whisper）：紀要 1087／1049 s、recap 0.67／0.5、RAM 峰值 1472／1740 MB（那時還沒有自動高精度稿）。
15. 現行版（bf59bce）GS3 聲學回歸 5／15／45 分（即時 SenseVoice）：05:46 開跑（vmulti.sh，log acoustic_gs3/vmulti_bf59.log），預計 07:15 跑完。
   5 分（20261114_054646_5min）PASS：紀要 131.8 s（單次紀要）、recap 1.0、topic 1.0、cer_num 0.0215、fact 0.970、首片 7.3 s、句號 54；高精度稿 4 人。
   15 分（20261114_055524_15min）PASS：紀要 114.0 s、recap 1.0、topic 1.0、cer_num 0.0222、fact 0.959、句號 162；高精度稿 5 人（實際 4，待查是不是同句 TTS 假象）。
   45 分（20261114_061525_45min）PASS：紀要 326.1 s、recap 0.833（漏「T128 韌體負責人 黃專員」——逐字稿總結裡辨識成「黃專宇」，ASR 錯）、topic 1.0、
   cer_num 0.0178、fact 0.976、句號 474；高精度稿 4 人、ASR 237 s＋分說話人 59 s。VMULTI DONE 07:13。
16. 5 分會議單次紀要比 10 分分段還慢（單次 108–132 s、num_predict 600 常寫到 450–580 tokens；10 分分段 66–81 s）。
   A/B（exp_single.py，out_single/results.jsonl）：a5／a5b 調、n5／v5 驗，single vs hier 各 2 次，07:13 開始。
   前 5 筆：hier 38–41 s vs single 85–101 s，但紀要裡的事實 hier 25–26／67 vs single 33–42／67，a5、n5 的 hier 還漏總結人名（recap 0.83）、n5 議題 0.8。
   → 分段在 5 分會議會丟掉約三成內容，不改（單次紀要寫得長是因為內容多）。07:20 提早停掉 A/B（結論已明確，5 筆）。
   15 分高精度稿多一人（diar_inspect.py，fixture_shifted 平移 1.65 s）：多出的群是 3 句同一個 TTS 範本「主要是按键失灵／接触不良／外壳刮伤」
   （HsiaoChen，各約 1.3 s、韻律相同）→ 又是合成測資假象，不為它調參數（同 11-13 藍牙 30 分的結論）。
17. ✅ 高精度稿記憶體上限：120 分自動 refine 時整機 RAM 峰值 3.9 GB；4 小時會議在 8 GB 的 .228 會不會不夠？
   07:22 起直接跑 refine 子行程（python3 -m refine_transcript）：120 分錄音、再用同一份接成 240 分，每 5 s 記 RSS 與可用記憶體（/home/pi/ln_e2e/refine_mem/）。
   120 分：子行程 RSS 峰值約 1.04 GB、整機最少可用 5.3 GB、ASR 621 s＋分說話人 156 s、4 人。
   240 分：RSS 峰值約 1.53 GB、整機最少可用 4.86 GB、ASR 1242 s＋分說話人 310 s（共 26 分）、4 人、rc 0。
   → 記憶體隨長度只增加約 0.5 GB／2 小時，8 GB 機器跑 4 小時會議還有近 5 GB 可用，不需要改。
18. 小聲說話者（離麥克風遠）：即時稿能量快篩會不會把真的語音丟掉？
   08:05 第一次試：wpctl 把 GS3 喇叭調 0.6 → 即時稿 55 s 沒字。量母帶：最大 -46 dB、平均 -80 dB＝根本沒聲音。
   原因是 GS3 硬體混音器：wpctl 音量只要 < 1.0，ALSA PCM 就變 0（0 %）（amixer 實測 1.0／0.8／0.6 → 錄到 -31／-75／-75 dB）。
   → 這台不能用 wpctl 調小聲；改用「測資 WAV 數位衰減、喇叭維持 1.0」。另：砍 run_suite 會留下 ffmpeg 播放器，要另外 pkill。
   離線模擬（polish_eval/sim_gate.py）：GS3 10 分實錄衰減 G dB、再疊回 GS3 實錄房間底噪（不衰減），照 refine 停頓切片、每片跑 SenseVoice：
   | 衰減 | 舊門檻 0.035／0.0025 留下片數、事實 | 新門檻 0.006／0.0004 | 不擋 |
   | 0／-15 dB | 94／94、92／92（0.914／0.90） | 同 | 同 |
   | -20 dB | 84／89、0.879 | 89／89、0.90 | 0.90 |
   | -25 dB | 31／89、0.386 | 89／89、0.90 | 0.90 |
   | -30 dB | 0／89、0 | 89／89、0.914 | 0.914 |
   | -35 dB | 0／89、0 | 87／89、0.871 | 0.886 |
   房間底噪 63 s（峰值 ≤ -47 dB、RMS ≤ -78 dB）：三種門檻都全擋；就算不擋，SenseVoice 9 片全被 sv_is_noise 濾掉（「.」「그.」）。
   → d128c39：門檻降到 0.006／0.0004（-44／-68 dBFS），抽成 live_slice_is_quiet()＋重現測試（舊門檻會失敗）；pytest 644 passed；08:28 部署 .228。
   驗證（vq_d128.log／vq2_d128.log）：08:28 一般 10 分回歸 → 小聲 -25 dB 10 分（fixture 複本換 sha256，run_acoustic_fx.sh），兩份實錄再跑 sim 看新舊門檻各丟幾片。
   一般 10 分（20261114_082850_10min）：cer_num 0.0146、fact 0.9714、recap 1.0、topic 1.0、紀要 81.7 s、SenseVoice 89 片、首片 7.3 s
   ＝跟 bf59bce 那場（005711：0.0146／0.9714／1.0／1.0／80.6 s／88 片）一樣 → 一般音量沒有變差。
   小聲 10 分（20261114_084321_10min，母帶平均 -62.4 dB、最大 -28.2 dB，比一般小 33 dB）：即時稿 fact 0.70、cer 0.43；紀要 recap 0.33、topic 1.0、67.7 s。
   同一份母帶用舊門檻模擬：86 片只留 2 片（即時稿幾乎全空）；新門檻留 80 片。
   新問題：高精度稿（refine）整份空白（cer 1.0、0 人）。原因：Silero VAD 在這份抓到 0 句（拉高 30 dB 也只有 14 句／27 s，一般約 188 句／403 s），
   pause 模式辨識出的字分不回句子就全丟（vad_check.py）。→ c2baebc：某片辨識出字（不是底噪）且字的範圍不跟任何 VAD 句子重疊，就用字的範圍補一句；
   sv_is_noise 搬到 refine_transcript 共用。重現測試（舊版會失敗）；pytest 647 passed。09:09 A/B（refine_ab.log）：小聲 1 份＋一般 2 份，新舊各跑一次。
   | 母帶 | d128c39（舊） | c2baebc（新） |
   | 小聲 m_1794617006 | 0 句、0 人、fact 0 | 125 句、2 人、fact 0.557、cer_num 0.40（VAD 漏 80／80 句全由辨識片補） |
   | 一般 m_1794616135 | 212 句、4 人、cer_num 0.0302、fact 0.9143 | 完全相同（補 0 句） |
   | 一般 m_1794572589 | 208 句、4 人、cer_num 0.0307、fact 0.9214 | 完全相同（補 0 句） |
   → 採用；09:16 部署 c2baebc 到 .228，09:17 GS3 一般 5 分冒煙（v5_c2ba.log）。小聲那份分說話人只分出 2 人（實際 4）：句子範圍是 4–9.5 s 的片、
   音量又小，CAM++ 分不開；比整份空白好，不再為合成測資調。
   冒煙 5 分（20261114_091708_5min）PASS：cer_num 0.0133、fact 0.970、recap 1.0、topic 1.0、紀要 85.9 s、SenseVoice 44 片、errors 0；
   高精度稿 4 人、ASR 27.4 s＋分說話人 7.1 s（之前 5 分：cer_num 0.0215、fact 0.970、紀要 99.7／131.8 s）。✅ #18 完成。
   補充：SenseVoice 前先拉高音量沒用（sv_gain.py）：小聲那份 raw／整份 +29.9 dB／每片拉到峰值 -3 dB → fact 0.571／0.593／0.571、cer_num 0.398／0.395／0.400；
   一般那份 0.9143／0.9214／0.9214 → SenseVoice 對絕對音量不敏感，小聲時的極限是訊噪比與 GS3 收音，不加音量正規化。
   藍牙母帶 A/B（refine_ab_bt.log，d128c39 vs c2baebc）：10 分 ×2、30 分 ×1 全部完全相同（補 0 句；cer_num 0.0408／0.0368／0.0374、4／4／5 人）。
   已知限制：網頁改選 Whisper 即時稿時，hailo_whisper 有 -55 dBFS RMS 門檻＋Silero VAD 閘門（防 Whisper 對底噪幻覺），這份小聲錄音會整段被擋；
   預設 SenseVoice 不受影響，不改 Whisper 閘門。
   12-19 fae64db：小聲放大的 VAD 改看放大後的音訊 → 這份母帶 Whisper 有字片 0→44、cer_num 1.00→0.82 (仍比 SenseVoice 0.40 差)；USB／藍牙／檔案 5 份逐片不變。
   但同晚查到合成點擊雜訊放大後會被判成語音、Whisper 冒幻覺 → 改成開關 `PI5_WHISPER_QUIET_VAD_ON_GAIN=1` 預設關；此限制預設下仍在。
19. 一位與會者離麥克風遠（其他人正常）：測資裡講話第二多的 C 每句 -25 dB（mix_quiet_spk.py，fixtures_mix／data_mix），GS3 聲學 10 分（c2baebc），
   09:47 開跑（vmix_c2ba.log）。看：即時稿與高精度稿有沒有漏 C 的話、C 的話會不會被算到隔壁大聲的人（VAD 漏句補回後的歸屬）。
   結果（20261114_094721_10min）：即時稿 fact 0.907（一般 0.971）、紀要 recap 0.833、topic 1.0、68.6 s；高精度稿 fact 0.921、4 人。
   逐句歸屬（attr_mix.py，平移 2.5 s）：0.961（一般那場 0.967）；C 的 36 句 32 句對（錯的 4 句跟一般那場是同樣幾句短句），沒有被算到大聲的人。
   C 的內容少了：逐說話人 CER（seg_check.py，每句台詞單獨切出來跑 SenseVoice vs 高精度稿）A 0.298／0.192、B 0.377／0.246、C 0.646／0.644
   （一般那場 C 0.300／0.195；C 句子 RMS -47.8 dB vs -28.8 dB）→ 單句切出來 SenseVoice 一樣聽不懂，流程沒有丟字，是收音極限，不改。
   已知限制：會議 1 的自動高精度稿在跑時開始錄會議 2 → 會議 1 的高精度稿停掉、之後不會補跑（網頁只顯示目前這場，沒有歷史會議可補），維持現狀。
20. 開頭長時間沒人講話（等人到齊）：5 分測資前面加 2 分鐘測資底噪（-55 dBFS），GS3 聲學（c2baebc）。看首字、SenseVoice 子行程閒置結束後重載、
   靜音期間有沒有冒出幻覺字、紀要與高精度稿是否正常。
   結果（20261114_100631_5min）：即時稿 fact 0.985、紀要 recap 1.0、topic 1.0、131.9 s、errors 0；靜音 2 分鐘沒有幻覺字；
   SenseVoice 子行程閒置 60 s 結束、說話後重載 1.8 s；高精度稿 fact 0.970、4 人、靜音期間 0 句。首字 134.7 s（說話約 123.5 s 開始）。
   發現 3 個問題：
   (a) 網頁顯示錯：first_chunk_time 是第一片（靜音、被快篩略過）7.3 s → 網頁「首片推論中」掛 2 分鐘、「推論時差 127.4 s」（實際推論約 2 s）。
       → 997d045：首片「進 STT」改成第一個過快篩的切片；等待文字「首片 8s 入隊」（早就不是 8 s）改「等第一段說話」（ui.html、ui_client.html、static/index.html）。
   (b) 高精度稿第一句「................好，我們開始」：靜音 13 片 SenseVoice 各吐「.」（EMO_UNKNOWN），依時間全歸到第一句。
   (c) 高精度稿標點錯位（一般音量也有）：句尾「。」的時間落在停頓、離下一句近 → 分到下一句，出現「討論，。第一個」與行首「說話人2：。」
       （5／15／45／10 分 GS3 各 10／32／106／23 行開頭是標點、「，。」6／16／59／10 處）。
   → 0024aa6：pause 模式底噪輸出不收字（同即時稿 sv_is_noise）；標點跟著前一個字。重現測試 2 個（舊版會失敗）；pytest 649 passed。
   10:21 A/B（refine_ab2.log，c2baebc vs 0024aa6）：開頭靜音 5 分、一般 5／10／15 分、一人小聲 10 分、藍牙 10 分。
   結果：6 份 cer／cer_num／fact／人數／句數全部相同；「，。」連續標點 8／4／10／6／4／17 → 0／0／0／0／2／0，行首標點 12／11／23／29／13／32 → 0。
   藍牙那份剩 2 處「財務部。，」（上一片結尾「。」＋下一片開頭「，」）→ c42dd09：同一句裡連續標點只留一個、句末優先。
   c42dd09 A/B 抓到退步：fact 0.925→0.866（5 分）、0.921→0.864（藍牙 10 分）、0.927→0.885（15 分），CER 不變 → 原因是把「%」也當標點，
   「良率是85%。」被句號取代成「85。」。→ 6e07388：標點只認句讀（。！？，、；：… 與 .!?,;:），加測試。
   6e07388 再跑 6 份（refine_ab4.log）：cer／fact／人數／句數跟 c2baebc 完全相同（fact 0.9254／0.9254／0.9143／0.8429／0.9214／0.9266），連續標點與行首標點全部 0。
   10:52 部署 6e07388，開頭靜音 5 分重跑（20261114_105231_5min，vlead_6e07.log）：錄音 61 s 時 first_chunk_time 還是 None（網頁「等第一段說話」）；
   首段語音切片 132.4 s 進 STT、134.8 s 出字、時差 2.4 s（含 SenseVoice 重載 1.8 s）；即時稿 fact 0.985、紀要 recap 1.0、topic 1.0、96.3 s、errors 0；
   高精度稿 fact 0.970、4 人、第一句 124.0 s「好，我們開始…」（沒有點點點）。✅ #20 完成。
21. 靜音後首字：開頭靜音那份第一段語音切片 132.4 s 才成形（說話約 123.5 s 開始）：短切片（5–7 s）只用在錄音第一片，之後都是 4–9.5 s。
   離線重切母帶（sim_slicer.py，照 _deliver 的切法）：「剛切下的是靜音片 → 下一片也用短切片」→ 開頭靜音 2 份 131.8 → 127.8 s、129.2 → 129.2 s；
   一般 5／10 分 GS3、藍牙 10 分沒有靜音片，切法完全相同。→ c320f73（快篩搬到 voice_pipeline 給切片器用；pcm16_is_quiet＋測試；pytest 650 passed）。
   11:07 部署 .228，GS3 聲學：開頭靜音 5 分 → 一般 10 分（vrearm_c320.log）。
   開頭靜音 5 分（20261114_110745_5min）：首段語音切片 128.0 s（前兩場 132.4／129.2 s）、出字約 130.5 s、時差 2.5 s；fact 0.985、recap 1.0、101.9 s、errors 0。
   一般 10 分（20261114_111759_10min）：首片 7.3 s、時差 0.4 s、cer_num 0.0136、fact 0.9857、recap 1.0、topic 1.0、紀要 82.0 s、高精度稿 4 人、errors 0
   （之前 082850：0.0146／0.9714／1.0／81.7 s）→ 沒有變差。✅ #21 完成。11:33 藍牙 10 分回歸（bt_ab/bt10_c320.log，今天所有改動合起來）。
   藍牙 10 分（20261114_1133_10min_c320）：到達 100%、補靜音 0.22 s、cer_num 0.0161、fact 0.9714、recap 1.0、紀要 80.1 s（3 段）、SenseVoice 87 片、
   錄音 CPU 5.6%、句號 105、空白 0；高精度稿 4 人、連續標點 0、行首標點 0。
22. 英文會議（en_long，GS3 聲學，c320f73，20261114_114844_en_c320）PASS：即時稿 cer 0.0665、fact 1.0；紀要 recap 1.0、topic 1.0、85.2 s、errors 0；
   高精度稿 cer 0.0656、fact 1.0、連續標點 0、標點前空白 0。說話人 2（測資 A／B／C 三人）：同一份母帶用 d128c39（今天高精度稿改動之前）也是 2 人、
   95 句、3998 字完全相同 → 不是今天造成的；合成英文聲音相近，不為合成測資調。
   格式掃描（live_fmt.sh／refine_fmt.sh）：今天 21 份即時稿、10:52 之後 4 份高精度稿：連續標點、中文夾半形逗號／句點、中文字間空白、行首標點、
   亂碼字、三連重複全部 0。✅ #22 完成。
23. 會議室持續背景噪音（空調／風扇）：降低後的快篩（-68 dB RMS）會不會讓底噪進 SenseVoice 吐幻覺字？
   GS3 聲學（20261114_120313_5min）：90 s 粉紅噪音 -55 dBFS＋5 分會議疊同一噪音 → 錄到的開頭平均 -81.9 dB、最大 -48 dB（跟房間靜音一樣；
   GS3 自己會壓穩態噪音），即時稿開頭沒有字、首段語音切片 96.3 s、時差 2.5 s。
   沒有降噪的麥克風（noise_sv.py，數位噪音直接切片）：粉紅／棕／白噪音 RMS -50／-56／-62／-66 dBFS，過新快篩的片（大多 7／7）
   SenseVoice 輸出全部被 sv_is_noise 濾掉（留字 0 片）→ 即時稿不會因為降門檻冒幻覺字。
   但高精度稿第一句是 66.4 s 的「그.」：開頭 14 片靜音有 1 片吐「그.」卻標 NEUTRAL（不是 EMO_UNKNOWN），躲過 sv_is_noise（lead_sv.py）。
   a45cdaa：高精度稿靜音片（同即時快篩）整片不辨識 → A/B（refine_ab5.log，5 份）：「그.」沒了、一般／藍牙／開頭靜音不變，
   但說話小 33 dB 那份少約 60 字（cer_num 0.400 → 0.415）→ 不採用整片跳過。
   02120eb：靜音片照樣辨識，只有輸出 ≤ 3 字才當底噪。A/B（refine_ab6.log）：背景噪音那份「그.」沒了、第一句 93.4 s、cer_num 0.0378 → 0.0368；
   小聲那份 0.3998／1646 字（跟 c320f73 相同）；開頭靜音、一般 10 分、藍牙 10 分完全相同。快篩門檻搬到 audio_splice（即時、切片器、高精度稿共用）。
   pytest 651 passed；12:34 部署 02120eb，12:35 GS3 一般 5 分冒煙（v5_0212.log，20261114_123508_5min）PASS：cer_num 0.0112、fact 0.985、
   recap 1.0、topic 1.0、紀要 100.0 s、高精度稿 4 人、errors 0。✅ #23 完成。
24. 02120eb（今天所有改動）GS3 聲學 30 分長錄音回歸：13:24 開跑（v30_0212.log）。網頁靜態檢查：/ 與 /dbg02 都已是「等第一段說話」、沒有「首片 8s 入隊」。
   （Playwright 讀 console log 會跳核准視窗，使用者不在時不用。）
   結果（20261114_132432_30min）PASS：cer_num 0.0182、fact 0.9598、recap 1.0、topic 1.0、紀要 193.2 s、SenseVoice 260 片、錄音 CPU 6.0%、
   RAM 峰值 2341 MB、errors 0；高精度稿 4 人、ASR 153.8 s＋分說話人 38.0 s、連續標點／行首標點／韓文 0。
   對照 11-13 那場 30 分（133358）：0.0162／0.9622／1.0／1.0／249.2 s／CPU 5.6%／2189 MB → 紀要快 56 s（11-13 的分段 1100 字），其餘同水準。✅ #24 完成。
25. 4 小時會議 GS3 聲學（02120eb，即時 SenseVoice＋自動高精度稿）：之前只做過 120 分 e2e 與 240 分 refine CLI；看 4 小時的 sv_worker／uvicorn 記憶體、
   即時稿長度、紀要（約 48 段）耗時與召回、高精度稿。14:0x 開跑（v240_0212.log），預計 19:00 前後跑完。
   結果（20261114_140223_240min）：即時稿 cer_num 0.0177、fact 0.980；紀要 recap 1.0、topic 1.0、1659.9 s；SenseVoice 2047／2047 片；錄音 CPU 6.4%、
   最高 62.2 °C；API 15919 次 p95 0.04 s、最大 0.51 s、逾時 0；errors 0；高精度稿 fact 0.973、4 人、ASR 1241.6 s＋分說話人 320.3 s、標點／韓文問題 0。
   錄音 4 小時記憶體完全平穩（v240_mem.log 每 10 分：uvicorn 907→911 MB、sv_worker 391→393 MB、可用 5.95→5.85 GB）。
   門檻沒過 3 項：ram_peak 6753 MB（≤ 3500）、swap_growth 980 MB（≤ 64）、stt_tail_wait 25.3 s（≤ 15）。
   mon 每分鐘紀錄：錄音中 RAM 用量 2.1–2.2 GB、swap 244 MB 不動；錄音一結束 RAM 暴增、swap 到 1224 MB，uvicorn 被換出 570 MB（RSS 911→337 MB）。
   原因：錄音結束後背景產生回放用 *.smooth.ogg（audio_declick.make_smooth_ogg）把整段 4 小時解成 int16→float32，再算差分、
   400 樣本卷積、遮罩，好幾份 920 MB 陣列同時存在（約 5 GB）；同時間 STT 收尾也在跑 → 尾端等待拉長。
   → 6aaaf15：解碼→修平→編碼改成串流，每 30 s 一段、前後各多看 1 s。測試：跳變放在分段邊界、各種段長與零碎讀取，輸出與整段完全相同；
   真實母帶（藍牙 10 分 7 處跳變、GS3 10 分）新舊輸出 0 個樣本不同。4 小時那份新版：峰值 RSS 44 MB、107 s，輸出檔大小與長度跟舊版一模一樣
   （132,559,873 bytes、14385.35 s）。pytest 654 passed；19:08 部署 6aaaf15（含 be0dea2 測試工具）。
26. 6aaaf15 GS3 120 分驗證記憶體（之前 120 分 03:09 那場 RAM 峰值 3913 MB）：19:08 開跑（v120_6aaa.log、v120_mem.log），約 21:40 完成。
   結果（20261114_190830_120min）PASS：RAM 峰值 1827 MB（03:09 那場 3913 MB）、swap 增加 0（4 MB）、uvicorn 最高 546 MB（928）；
   cer_num 0.018、fact 0.9726、recap 1.0、topic 1.0、紀要 868.4 s（825.8）、尾端等待 14.2 s（13.0）、錄音 CPU 6.0%、errors 0 → 只有記憶體變好。✅ #26 完成。
27. 串流修平的副作用檢查：新錄音開始時 stop_smooth_job() 只殺 python 子行程 → 實測（smooth_stop.sh，4 小時檔做 4 s 就停）
   ffmpeg 編碼讀到 EOF，把半成品收尾成 4.5 MB 的 *.smooth.ogg.part 留在 /dev/shm。
   → ee80651：修平工作自成行程群組，停的時候整組 SIGKILL 並刪 .part；測試（假 Popen／killpg）；pytest 655 passed。21:42 部署，重測：沒有 .part、沒有殘留 ffmpeg。
   21:42 GS3 5 分冒煙（v5_ee80.log）PASS：fact 0.985、recap 1.0、紀要 100.4 s、高精度稿 4 人、errors 0；*.smooth.ogg 照常產生（2.93 MB）、
   沒有 .part、沒有殘留修平行程。✅ #27 完成。
28. ee80651 藍牙 30 分回歸（今天全部改動＋藍牙錄音的回放修平）：21:51 開跑（bt_ab/bt30_ee80.log），對照 11-13 那場藍牙 30 分（20261113_1450）。
   結果（bt_ab/20261114_2151_30min_ee80）PASS：到達 100%、cer_num 0.0292（11-13 那場 bf59bce 0.0242）、fact 0.967、recap 0.833、紀要 195.6 s、
   高精度稿 5 人、行首標點 0。recap 漏「T82 展覽-城市（新竹）」：即時稿前面議題講到「在新竹有一場展覽」（新竹 4 次），
   但結尾總結那句辨識成「決議是參加青竹展覽」，紀要照抄「青竹」→ 是藍牙收音的 ASR 錯字，不是紀要漏掉。
   高精度稿有一句「說話人2：연봉 증시에서責치소요시용증.」：ko_dig.py 量那一片（144.0–148.1 s）峰值 -1.1 dB、RMS -17.7 dB、<|ko|>、NEUTRAL、Speech
   → 是正常音量的人聲、只是語言判錯（254 片中唯一一片非中文），原句「楊工程師負責通知所有使用者。」；指定中文重解得到「陽工程師負責通知所有使用者。」。
   lang_survey.py：另外 6 份母帶（GS3 5／10／30 分、藍牙 10 分、開頭靜音、背景噪音）沒有其他人聲片判成日／韓文（只有背景噪音那份開頭靜音 11 片「그.」，已由底噪規則丟掉）。
   sherpa-onnx 2.0.1：stream.set_option("language","zh") 對 SenseVoice 無效（輸出完全一樣）、ys_log_probs 是空的 → 只能另建指定語言的辨識器。
   → 158a729：前後兩片都是主要語言、只有夾在中間的一片判成日／韓文 → 用主要語言重解（連續兩片以上視為真的換語言；中／粵／英不動；只有這種片才建第二個辨識器）。
   22:47 A/B（refine_ab7.sh，polish_eval/refine_ab7.log）：5 份母帶（背景噪音、小聲、開頭靜音、GS3 10、藍牙 10）逐字稿與 02120eb 一字不差；
   藍牙 30：cer_num 0.0468 → 0.0447、fact 0.9362 不變、5 人、368 句、韓文字 12 → 0，log 只重解 144.0–148.1 s 那一片，辨識 +1.6 s（多建一個辨識器）；
   GS3 30：cer_num 0.0338、fact 0.9338、4 人、575 句兩版相同（沒有這種片，不建第二個辨識器）。pytest 681 passed（電腦端 VM）。
   23:08 部署 158a729 到 .228（備份 20261114_230839；live_asr=sensevoice）。✅ #28 完成。
   已知限制：中文會議裡若有人只講一句日文／韓文（前後都是中文），會被改用中文重解。
   12-19 量化 (.cc_scratch/stage_cer/lid_flip_scan.py)：.228 已存 97 場不同的即時 SenseVoice 切片，會被重解的只有 4 片，全是外語測試裡本來就亂碼的片 (「강 Kingdom.」「.」「シシ this.」)，沒有一片是真的日／韓文句子 → 目前資料看不到這條限制造成的錯，不改；要判斷得另做「中文會議夾一句日／韓文」的測資。
29. 158a729 部署後 GS3 5 分冒煙（20261114_230947_5min，v5_158a.log）PASS：cer_num 0.0215、fact 0.9851、recap 1.0、topic 1.0、紀要 98.15 s、errors 0；
   自動高精度稿 done、4 人、fact 0.9701、辨識 28.4 s、分說話人 7.4 s。
   23:18 開跑連續 8 場 GS3 5 分（soak8.sh → acoustic_gs3/soak8.log、soak8_mon.csv 每 30 s）：看跨場次 uvicorn RSS／fd／執行緒、sv_worker RSS、
   ffmpeg 數、MemAvailable、swap、/dev/shm 用量與錄音快取檔數有沒有逐場累積（之前只測過單場長錄音）。
   結果（00:21 完成，8/8 errors 0）：cer_num 0.0123–0.0194、fact 0.9701–0.9851、recap 1.0、topic 1.0、紀要 78–122 s（Hailo 單次差異）、高精度稿 8 場都 done。
   uvicorn RSS 1023 → 1099 → 1344 → 1281 → 1219 MB（處理中最高 1623），沒有逐場往上；fd 15–27、執行緒 14–18、sv_worker 352–391 MB 都持平；
   每場結束 ffmpeg 0 個、沒有殘留 refine／修平行程；swap 329 → 312 MB；/dev/shm 514 → 90 MB（錄音快取照規則淘汰，檔數 15–17）。→ 連續會議沒有洩漏。✅ #29 完成。
30. 長會議紀要耗時（120 分 868 s 是使用者等最久的地方）：逐段整理只用 Hailo、一段接一段；錄音結束後的整理階段不能開始新錄音，CPU 是空的。
   → 試「Hailo 從第一段往後、CPU Ollama（qwen2.5:3b-opt）從最後一段往前同時整理，碰頭為止」。
   實驗（.cc_scratch/pe/exp_dual_map.py、tmp/dual_map.sh → polish_eval/dual_map.log、dual_mon.log；同一份即時稿、同一套後處理，交錯跑）：
   | 錄音 | 段數 | 現行 Hailo | dual | recap／議題 |
   |---|---|---|---|---|
   | GS3 30 分 | 7 | 194.9／194.5 s | 145.8／142.1 s | 1.0／1.0 兩邊都是 |
   | 藍牙 30 分 | 7 | 176.9／180.6 s | 157.9／124.0 s | 0.833／1.0 兩邊都是（同一項「新竹→青竹」ASR 錯字） |
   | GS3 120 分 | 24 | 829.4／851.7 s | 566.1／591.3 s | 1.0／1.0 兩邊都是 |
   Hailo 每段 24–41 s（單跑約 36 s）、CPU 每段 49–74 s；最高 74.7 °C、throttled 一直 0x0、可用記憶體最低 3.8 GB（CPU 模型每段用完即卸載）。
   紀要內容抽看 GS3 30 分：兩版的待辦表、決議一樣；dual 的摘要多了韌體、品質兩個議題，Hailo 版有一個亂碼字「廀展覽」。
   → 28c0c52：meeting_minutes 兩路同時整理（每段只整理一次、紀要順序不變）；另一條錄音路徑一開始，CPU 那一路立刻取消請求
   （預填沒有 token 時也每 0.5 s 檢查）並把那段交回 Hailo；Hailo 不是首選／不可用、CPU 不可用、正在錄音或 PI5_SUMMARY_DUAL_MAP=0 時照舊。
   測試 4 個（前後分工、每段一次、順序；錄音打斷交回 Hailo；關閉／錄音中只用 Hailo；預填中也能取消）；pytest 685 passed（電腦端 VM）。
   01:39 部署 28c0c52（備份 20261115_013938）→ GS3 30 分實錄（20261115_013959_30min，v30_28c0.log）〔更正 11-15 10:45：junit 有 1 項沒過 ram_peak_mb 3502／≤ 3500，當時誤記 PASS，見 #43〕其他項目通過：cer_num 0.0173、fact 0.9574、
   recap 1.0、topic 1.0、errors 0；紀要 176.68 s（同條件 11-14 13:24 那場 193.2 s、11-13 249.2 s）。服務 log：Hailo 做 1／2／3 段、CPU 做 6／5／4 段，
   整理 172.0 s — Hailo 做完第 3 段（02:11:53）的同一秒 CPU 搶到第 4 段，CPU 做了 58.1 s，Hailo 閒著。
   → 修正：只剩一段時，CPU 只在「CPU 做一段 < Hailo 做完手上那段再做一段」時才接（每段秒數用這次量到的平均，還沒量到用 36／60 s）。
   測試 +1；pytest 686 passed。→ ce62a31。
   正式流程離線驗證（tmp/prod_map.sh → polish_eval/prod_map.log，exp_dual_map.py COND=prod，直接跑 ce62a31 的 meeting_minutes）：
   GS3 30 分 148.6／146.0 s（Hailo 1–4 段、CPU 6／5 段，最後的第 4 段給了 Hailo）、藍牙 30 分 131.2 s、GS3 120 分 560.7 s；recap／議題覆蓋與只用 Hailo 時相同。
   02:41 部署 ce62a31（備份 20261115_024127）。錄音打斷實測（tmp/interrupt10.sh → acoustic_gs3/interrupt10.log）：GS3 10 分會議整理到第 1 段時，
   02:52:41 開一個 10 s 即時口譯串流（藍牙耳麥）→ 服務 log「CPU 整理那一路停止，第 2/3 段交回 Hailo」，Hailo 接著做完第 2 段；
   紀要 70.9 s、recap 1.0、topic 1.0、errors 0；高精度稿照常 done、4 人。✅ #30 完成。
31. ce62a31 正式紀要流程跑 4 小時那份即時稿（48,627 字、46 段；tmp/g240_map.sh → polish_eval/g240_map.log、g240_mon.log）：
   1138.5 s（11-14 那場只用 Hailo 1659.9 s）、recap 1.0、topic 1.0；連續 19 分鐘兩路同時跑，最高 74.7 °C、throttled 一直 0x0、可用記憶體最低約 3.9 GB。
   第 20 段 Hailo 中途斷線（fallback 成原文開頭）：服務 03:09:19 自己 `systemctl restart hailo-ollama`（npu_share 閒置時 NPU RAM ≥ 4500 MB 的群組重置；
   02:52 的即時口譯串流用過 Hailo Whisper → 共用模式）。服務只看得到自己行程內的 Hailo 請求（_hailo_inflight），
   實驗是另一個行程 → 服務以為 Hailo 閒著。正式紀要在服務行程裡跑，有這個計數保護 → 判定是實驗方式造成的，不是正式流程的問題（沒有改）。
   重置後第 21 段 Hailo 重試兩次再退回 CPU（104.6 s，跟 CPU 那一路搶），第 22 段起 Hailo 恢復。
32. 短會議紀要反而慢：5 分（約 1,050 字 ≤ 單次門檻 1,200）走單次整理，一次生成 600 token，78–126 s；10 分走逐段＋兩路同時只要 70.9 s。
   exp_dual_map.py（tmp/short_hier*.sh、short_ab.sh → polish_eval/short_hier*.log、short_ab.log；GS3 5 分即時稿）：
   - 單次整理（現行）8 次：91.1／97.0／108.8／76.7／126.0／93.8／93.7／83.2 s，recap、topic 全 1.0（前兩輪實驗設門檻的方式錯了，「hier」其實還是單次）。
   - 逐段 1 段（每段 1,000 字）：37–39 s，recap 全 1.0，topic 1.0／1.0／1.0／0.8；但摘要只剩 4 條（每段最多 4 條重點），
     紀要裡的逐字稿事實（fixture facts，sum_facts.py）30–32／67，單次 40–46／67 → 不採用。
   - 逐段 2 段（每段 550 字，Hailo＋CPU 各一段）：51.0–54.7 s，recap、topic 全 1.0，摘要 8 條、事實 43–45／67（同 4 份單次 40–46）；
     待辦表 6 列（取自逐字稿明講的交辦）對單次 10 列（含「市週會報告｜李協理｜-」這類）。
   03:43 再跑 7 份兩種各一次（short_ab.log）確認。11 份合計（sum_facts.py）：
   | | 耗時 | recap／topic | 紀要裡的事實（/67） | 摘要條數 | 待辦列數 |
   |---|---|---|---|---|---|
   | 單次（現行） | 74–126 s（平均約 92） | 全 1.0 | 平均 43.4（40–46） | 7–9 | 9–10 |
   | 分兩段同時 | 51–55 s | 全 1.0 | 平均 42.0（39–45），11 份中 5 份 ≥ 單次 | 8 | 6 |
   → 快約 40%，但事實少 1.4 條、待辦表少 3–4 列 →「有變好也有變差」，照「沒有變差才採用」不改（短會議維持單次整理）。
33. ce62a31 藍牙 30 分回歸（bt_ab/20261115_0402_30min_ce62，bt30_ce62.log；auto_connect 開、前 60 s 即時稿正常）〔更正：ram_peak_mb 4113 沒過，見 #43〕其他項目通過：
   到達 100%、掉包 0%、cer_num 0.0347（ee80651 那場 0.0292、11-14 02:27 那場 0.0242；即時稿程式沒變 → 藍牙收音的場次差異）、fact 0.9598、
   recap 1.0（ee80651 那場 0.833）、紀要 153.5 s（ee80651 那場 195.6 s）、錄音中 CPU 5.9%、句號 302、空白 0。
34. 「高精度稿」還比即時稿準嗎？（即時稿 11-13 起也是 SenseVoice；11-11 那句「CER 比即時稿低 4–8 個百分點」是對 Whisper 即時稿量的）
   live_vs_refine.py（polish_eval/lvr.log，32 場 GS3／藍牙，排除小聲那兩場的舊結果）：即時稿 cer_num 0.009–0.035，高精度稿（含快修）0.016–0.043，
   32 場裡即時稿全部比較低；事實召回即時稿 ≥ 高精度稿（多數 0.985 vs 0.970）。
   拆開看（qf_ab.py → qf_ab.log，平均 n=32）：高精度原稿 0.0379／0.919 → 只套會議詞彙 0.0301／0.964 → 正式快修（詞彙＋MacBERT）0.0274／0.964；
   MacBERT 32 場全部讓 cer_num 再降（沒有變差的場次）→ 快修不用改。原稿＋即時稿那套 fix_meeting_terms 跟即時稿只差約 0.000–0.004（lvr_diff.py：
   一份 5 分兩邊只有 9 處不同，多半兩邊都錯）。差距主要來自即時稿有 fix_meeting_terms（照測試講稿寫的規則，11-13 #4 決定不放進高精度稿）。
   → 結論：SenseVoice 即時稿之後，高精度稿的價值是「分說話人」，文字準確度跟即時稿相當（測試分數略差是測試專屬規則造成），不改程式；
   .228 的會議詞彙目前是測試講稿的 24 個人名／公司名（11-13 冒煙測試時填的），所以兩邊的分數都比真實會議樂觀。
35. 紀要進度條：舊估計 max(25, 字數/1400×16) → 5 分會議估 25 s、實際 74–126 s，進度條 25 s 就到 96% 再停一分多鐘。
   → e584935：estimate_summary_seconds()，單次 0.09 s／字、逐段 30 s＋每 1,100 字 24 s（都是這兩天 .228 實測）；測試 +1，pytest 687 passed。
   04:59 部署（備份 20261115_045915）→ GS3 5 分冒煙（20261115_045942_5min，v5_e584.log、v5_e584_prog.log）PASS：cer_num 0.0143、fact 0.9851、
   recap 1.0、topic 1.0、紀要 96.4 s、errors 0、高精度稿 4 人；紀要階段進度 66 → 71 → 75 → 80 → 85 → 90%（每 15 s），剩餘秒數 91 → 16，跟實際結束時間一致。✅
36. 英文會議與兩路同時整理（tmp/en_dual.sh、en_hier.sh → polish_eval/en_dual.log、en_hier.log；GS3 en_long 實錄即時稿 3,921 字）：
   - en_long 只有 3,921 字，在英文單次門檻 4,000 字以內 → 走單次整理，兩路同時根本沒用到；只用 Hailo／正式各 2 次：132.4／69.3／132.3／132.3 s，
     recap、topic 全 1.0（132 s 那幾次是生成到 600 token 上限）。
   - 把門檻設 0 強迫切段（3,200 字一段，Hailo 第 1 段、CPU 第 2 段）：29 s、recap／topic 1.0，但 CPU 那段寫成「- Budget:」再接
     「- Hardware: $500,000」「- Engineers: …」幾行子項目 → 摘要變成沒頭沒尾的條目、待辦負責人變「Training」，比單次整理差很多。
   → 英文長會議（> 4,000 字）的 CPU 重點格式沒驗證過、這一段就有問題 → 兩路同時只用在中文，英文照舊只用 Hailo（測試 +1；pytest 688 passed）。
   → 4e32a01，05:23 部署（備份 20261115_052342）→ GS3 10 分冒煙（20261115_052402_10min，v10_4e32.log）〔更正：ram_peak_mb 3527 沒過，見 #43〕其他項目通過：cer_num 0.0106、fact 0.9786、
   recap 1.0、topic 1.0、紀要 62.96 s、errors 0、高精度稿 4 人；服務 log 第 1 段 Hailo 40.1 s、第 2 段 CPU 60.3 s、第 3 段結尾總結直接用原句 → 中文照常兩路同時。✅ #36 完成。
37. 高精度稿等很久：錄音後整段重新辨識 30 分 154 s、120 分 627 s、4 小時 1,242 s（refine.json 的 asr_s；分說話人只要 38／160／320 s），
   但即時稿 11-13 起也是 SenseVoice、同樣停頓處切片，等於辨識兩次（#34：兩邊文字準確度相當）。
   → eecaf88：錄音時每片的母帶位置（樣本）、長度、sv_worker 原始 tokens／timestamps 存成 /dev/shm/localnote_state/<job>.live_asr.json
   （只留最近 3 場）；高精度稿沿用 SenseVoice 辨識過的片，靜音片／短尾巴／改走 Whisper 的片照舊從母帶辨識；
   切片不連續或總長差 > 1 s 就整段重新辨識；PI5_REFINE_REUSE_LIVE=0 關閉。測試 +3；pytest 691 passed。05:44 部署（備份 20261115_054403）。
   GS3 10 分實錄（20261115_054429_10min，v10_eeca.log）〔更正：ram_peak_mb 3522 沒過，見 #43〕其他項目通過：cer_num／fact／recap／topic 同往常、紀要 61.4 s、errors 0；
   服務 log「即時 SenseVoice 結果已存 (93/93 片，629.0 s)」；自動高精度稿沿用 93／93 片，辨識 11.4 s（同長度以前約 54 s）、整份 32.9 s（以前約 75 s）、4 人。
   對齊檢查（align_check.py，polish_eval/reuse_ab10.log）：母帶 10,063,320 樣本＝即時切片總和（差 0）；用記下的起點從母帶切同一段重新辨識，
   93 片 80 片文字一模一樣、平均相似度 0.996，不同處都是單字（「？／。」「當基／當機」「吳副理／吳理」）→ 起點是對的，差異是 OGG 有損壓縮／執行緒數造成的辨識小差異。
   同一份母帶 A/B（refine CLI，不含快修）：整段重新辨識 cer_num 0.0332、fact 0.9071、4 人、211 句、辨識 54.4 s；
   沿用即時切片 cer_num 0.0322、fact 0.9214、4 人、211 句、辨識 11.6 s。
   藍牙 10 分（bt_ab/20261115_0602_10min_eeca，bt10_eeca.log）〔更正：ram_peak_mb 3925 沒過，見 #43〕其他項目通過：到達 100%、cer_num 0.0161、facts 0.9857、recap 1.0、紀要 62.7 s；
   自動高精度稿沿用 85／85 片、辨識 11.9 s、整份 47.5 s、4 人。GS3 30 分（20261115_062143_30min，v30_eeca.log）〔更正：ram_peak_mb 4010 沒過，見 #43〕其他項目通過：recap／topic 1.0、紀要 146.2 s、
   errors 0；自動高精度稿沿用 256／256 片、辨識 32.3 s（以前 154 s）、整份 90.1 s（以前 212 s）、4 人。
   | 同一份母帶 | 對齊（母帶−切片總和） | 片文字一樣 | 整段重新辨識 cer_num／fact／辨識秒數 | 沿用即時切片 |
   |---|---|---|---|---|
   | GS3 10 分 | 0 樣本 | 80／93（相似度 0.996） | 0.0332／0.9071／54.4 s | 0.0322／0.9214／11.6 s |
   | 藍牙 10 分 | 0 樣本 | 73／85（0.996） | 0.0317／0.9286／54.0 s | 0.0327／0.9214／11.7 s |
   | GS3 30 分 | 0 樣本 | 222／256（0.995） | 0.0335／0.9267／151.9 s | 0.0317／0.9291／31.9 s |
   三份平均 cer_num 0.0328 → 0.0322、fact 0.9208 → 0.9240（兩好一壞、差距在單場辨識差異內），說話人數與句數一樣；辨識時間約 1/5。採用 eecaf88。✅ #37 完成。
   （沿用後辨識時間剩下的主要是整段 Silero VAD 切句，30 分約 30 s。）
38. eecaf88 GS3 60 分（20261115_070716_60min，v60_eeca.log）〔更正：ram_peak_mb 4296 沒過，見 #43〕其他項目通過：cer_num 0.0183、fact 0.9726、recap 1.0、topic 1.0、errors 0；
   紀要 296.1 s（同條件 11-13 那場只用 Hailo 436.8 s）；自動高精度稿沿用 521／521 片、辨識 67.0 s（11-13 那場 311.3 s）、整份 187.2 s（429.4 s）。
   對齊：母帶 59,117,252 樣本＝切片總和（差 0），455／521 片文字一樣（相似度 0.995）。同一份母帶 A/B（reuse_ab60.log）：
   整段重新辨識 0.0324／0.9464／5 人／1,188 句／312.0 s，沿用 0.0330／0.9430／5 人／1,188 句／65.3 s。
   兩種都分出 5 人，跟沿用無關。60 分測資的 timeline 有 4 個 TTS 聲音（3 個角色，B 有兩種聲音：YunJhe 796 s＋Yunxi 123 s）；
   這場 5 群 = 443／366／313 句＋ 59 句 75 s（Yunxi）＋ 7 句 6.4 s；11-13 那場 4 群 = 同樣四群（Yunxi 那群 68 句 83 s）。
   → 這場多出一個只有 7 句、6.4 s 的小群，屬已知限制「相近聲音偶爾多分一人」，沒有改門檻。
   四份合計：cer_num 0.0327 → 0.0324、fact 0.9272 → 0.9287（兩好兩壞，都在單場差異內）、辨識時間約 1/5。
   → 69263cd：沿用時高精度稿進度條權重改 36／42／22（辨識／分說話人／快修；舊 71／20／9 會 30 s 衝到 71%）；測試 +1，pytest 692 passed。
   08:32 部署（備份 20261115_083208）→ GS3 5 分冒煙（20261115_083232_5min，v5_6926.log、v5_6926_refine.log）PASS：cer_num 0.0163、fact 0.9851、
   recap 1.0、topic 1.0、errors 0；紀要 133.1 s（單次整理，這次偏長；這條路沒改過）；高精度稿沿用 44 片、辨識 5.7 s、整份 17.9 s、4 人；
   進度 0 → 2 → 36 → 47 → 71 → 78% → 完成（每 3 s 取樣），不再一下衝到 71%。✅ #38 完成。
39. 網頁改選 Whisper 即時稿那條路（不會有 .live_asr.json）照舊可用：tmp/v5_whisper.sh（先切 Whisper、跑完 trap 一定切回 SenseVoice）
   GS3 5 分（20261115_084407_5min）PASS：即時引擎 whisper、即時稿 cer_num 0.1512（Whisper 一向如此）、recap 1.0、topic 1.0、errors 0；
   高精度稿沿用 0 片、整段辨識 43 片、28.0 s、4 人；結束後設定已切回 sensevoice。✅
40. 小聲錄音（-25 dB 測資，tmp/v10_q25.sh；20261115_085450_10min）：即時稿 cer_num 0.3212、fact 0.6214、errors 0；
   即時切片 84 片 SenseVoice＋4 片被能量快篩略過（other）→ 高精度稿沿用 84、自己辨識 4、辨識 13.8 s、2 人。
   同一份母帶 A/B（reuse_ab_q25.log）：從母帶切同一段重新辨識只有 9／84 片文字一樣（相似度 0.80；小聲時 OGG 有損壓縮影響很大）；
   整段重新辨識 cer_num 0.4295／fact 0.5214／1,592 字，沿用即時切片 0.3122／0.55／1,872 字 → 小聲時沿用明顯比較好（即時稿是直接用壓縮前的 PCM 辨識）。✅
41. 69263cd 藍牙 30 分回歸（bt_ab/20261115_0913_30min_6926，bt30_6926.log；auto_connect 開、前 60 s 即時稿正常）〔更正：ram_peak_mb 4312 沒過，見 #43〕其他項目通過：
   到達 100%、掉包 0%、cer_num 0.0207（ce62a31 那場 0.0347）、fact 0.9645、recap 1.0、紀要 156.2 s（Hailo 4 段 34.9–41.0 s、CPU 2 段 66.3／73.3 s）、
   錄音中 CPU 5.9%、句號 303、空白 0；自動高精度稿沿用 245／245 片、辨識 33.5 s、分說話人 78.3 s、整份 131.9 s、5 人。
   對齊：母帶 28,623,628 樣本＝切片總和（差 0），208／245 片文字一樣（相似度 0.993）。同一份母帶 A/B（reuse_ab_bt30.log）：
   整段重新辨識 0.0374／0.9314／5 人／357 句／152.4 s，沿用 0.0367／0.9314／5 人／357 句／34.0 s。
   五份合計：cer_num 0.0336 → 0.0333、fact 0.9280 → 0.9293（三好兩壞，都在單場差異內）。✅
   → 沿用之後高精度稿最慢的一步變成分說話人：藍牙 10／30 分 27.6／78.3 s，同長度 GS3 13.5／37.6 s（GS3 句數反而比較多：211／578 對 123／357），
   小聲 10 分 37.5 s → #42 查。
42. 高精度稿沿用之後剩下的時間（藍牙 30 分母帶，.228 上量，沒有錄音時）：
   - 分說話人：357 句要算 1,438 個 CAM++ 嵌入、共 2,977 s 音訊（長句的整句嵌入＋1.5 s／0.75 s 滑動視窗；藍牙句子比 GS3 長，
     同一份講稿 GS3 578 句、嵌入少很多）。emb_bench.py（polish_eval/emb_bench.log）：1 個 extractor 4 執行緒 77.3 s、1 執行緒 153.0 s、
     4 個 extractor 各 1 執行緒平行 70.0 s、2×2 67.6 s，嵌入完全相同（min cos 1.000000）→ 最多快 1.14 倍，為了 10 s 改寫視窗流程不划算，不改。
   - 辨識（沿用時其實是兩個 Silero VAD 依序掃整段）：vad_bench.py／vad_bench2.py：現行 33.2 s；兩個 VAD 各 15.7／15.9 s；
     一次餵 0.512／6.4／30 s 大塊時 sherpa-onnx 會把多個 window 合併判斷，切出的範圍不同（不能用）；
     兩個 VAD 各一條執行緒、仍每個 window 餵一次：19.4 s，範圍完全相同（341／364 段）。
   → 4cc35b7：靈敏 VAD 另開執行緒（中止時先停執行緒、執行緒的例外交回主執行緒重新拋出）；測試 +2，pytest 694 passed。
   同一份母帶、同樣沿用即時切片，新舊版 refine CLI（vad_ab.sh → polish_eval/vad_ab.log）：
   | 母帶 | 辨識 舊 → 新 | 分說話人 | 整份（CLI，不含快修） | 輸出（逐字稿、句子、說話人，計時欄以外） |
   |---|---|---|---|---|
   | 藍牙 30 分 | 33.8 → 19.3 s | 76.9／77.5 s | 114.0 → 100.0 s | 完全相同（5 人、357 句） |
   | GS3 60 分 | 66.3 → 36.7 s | 79.5／81.3 s | 152.3 → 124.3 s | 完全相同（5 人、1,188 句） |
   10:26 部署（備份 20261115_102634）→ GS3 10 分冒煙（20261115_102656_10min，v10_4cc3.log）：cer_num 0.0101、fact 0.9857、recap 1.0、topic 1.0、
   紀要 62.2 s、errors 0；自動高精度稿沿用 88／88 片、辨識 6.4 s（eecaf88 那場 11.4 s）、整份 28.0 s（32.9 s）、4 人。✅ #42 完成。
   但 suite 判 FAIL（1）：ram_peak_mb 3611 ＞ 3500 → 查出是兩路同時整理造成，見 #43。
43. 記憶體峰值（RAM peak）退步：兩路同時整理（28c0c52，11-15 01:39 起）之後，10 分以上的場次 junit 都有 ram_peak_mb 沒過，
   之前各項寫的「PASS」是我只看了 cer／recap 那幾行、沒看 suite 判定（已在 #30／#33／#36／#37／#38／#41 加更正）。
   junit_all.sh（11-14 起 50 場）：兩路同時之前 10 分以上全部 PASS（ram_peak 1,769–2,371 MB；只有 11-14 03:09 的 120 分 3,913 MB，回放修平 6aaaf15 已修）；
   之後 11 場 10 分以上有 10 場超過（40dd84b 的程式註解與 commit 訊息寫成「12 場」，是我數錯）：3,502／3,527／3,522／3,925／4,010／4,113／4,167／4,296／4,312／3,611 MB（剩 3,455 那場剛好在門檻內）。
   mon_10min.jsonl（v10_4cc3）：錄音中 RAM 約 1,570 MB，紀要階段 CPU 四核 100% 時 3,611 MB，整理完回到 1,349 MB。
   mmap_probe.sh（沒有錄音時直接叫 CPU Ollama qwen2.5:3b-opt，ollama 0.40.4）：MemAvailable 少 2,246 MB；options.use_mmap=true 也少 2,008 MB → 省不下來。
   | | 紀要 30 分／120 分 | 紀要階段 RAM 峰值 | e2e ram_peak_mb（≤ 3500） |
   |---|---|---|---|
   | 只用 Hailo | 185–196 s／826–868 s | 1.8–2.4 GB | 過 |
   | 兩路同時 | 146–156 s／561 s | 3.4–4.3 GB | 11 場 10 場沒過 |
   → 變快但記憶體變差 → 依「沒有變差才採用」改回預設只用 Hailo（40dd84b：PI5_SUMMARY_DUAL_MAP 預設 0，程式保留，=1 才開）；
   進度條預估加上只用 Hailo 的逐段整理（11-14 的 14 場最小平方 0.034 s／字，誤差 −24～＋22 s）；測試 +1，pytest 695 passed。
   10:47 部署（備份 20261115_104719）→ GS3 10 分冒煙（20261115_104737_10min，v10_40dd.log）suite PASS（0／1 失敗）：
   ram_peak 1,608 MB（v10_4cc3 那場 3,611）、swap 增加 0、cer_num 0.0166、fact 0.9714、recap 1.0、topic 1.0、errors 0；
   紀要 62.0 s（Hailo 第 1 段 37.3 s、第 2 段 21.3 s、第 3 段用原句；這個長度兩路同時也是 62.2 s）；高精度稿沿用 88 片、整份 28.1 s、4 人。
   11:03 開跑 GS3 240 分（v240_40dd.log）：11-14 那場 240 分沒過 ram_peak／swap_growth／stt_tail_wait 25.3 s（≤ 15），6aaaf15 之後還沒整場重跑過。
   uvicorn 記憶體（8 份 mon 複製到電腦端分析）：重啟後約 430 MB；網頁切過 Whisper 即時稿那場（084407）之後常駐 1,025 MB（Whisper 模型留在行程裡，切回 SenseVoice 也不釋放）；
   兩路同時的 30／60 分、q25 10 分在紀要階段 uvicorn 會暫時多 0.9–1.2 GB（913 → 1,805、1,153 → 2,334、1,020 → 2,052、1,053 → 2,084 MB），
   只用 Hailo 的 v10_40dd 沒有（498 → 512 MB）；原因沒查清楚（推測跟 CPU 那一路的串流有關，未驗證），兩路同時關掉後先看 240 分那場紀要階段。
   ⚠ 需要使用者決定：要不要用 2 GB 記憶體換紀要快 25–33%（.228 8 GB、.229 16 GB；門檻 3500 是 10-27 依基準結果訂的）。
44. 紀要只用 Hailo 之後，整理階段 CPU 閒著（v10_40dd mon_phase.sh：紀要階段 58 筆 CPU 平均 5.9%、最高 59.6%；錄音中平均 5.9%），高精度逐字稿卻要等紀要做完才開始
   （30 分會議紀要約 185–196 s → 之後才跑高精度稿：eecaf88 GS3 30 分整份 90.1 s、藍牙 30 分 131.9 s）。
   → 316c089：逐字稿收尾、紀要整理開始時就啟動高精度逐字稿（on_transcript_ready → main._auto_refine_early，只擋錄音中）；
   兩路同時（中文）或 Hailo 不能用（紀要退回 CPU）時照舊等 done；done 時同一場已在跑／已完成就不再跑，被中止／出錯的再跑一次；
   網頁 done 時已完成就直接顯示。測試 +3，pytest 698 passed。還沒部署（240 分在跑）。
   驗證（early_ab.sh → polish_eval/early_ab.log，15:53–16:07；GS3 30 分即時稿 6,042 字、7 段，只用 Hailo；GS3 30 分母帶，refine CLI 沿用即時切片）：
   | | 紀要秒數 | recap／topic | MemAvailable 最低 | refine |
   |---|---|---|---|---|
   | 紀要單獨跑 | 191.5／214.3 s（平均 202.9） | 全 1.0 | 6,122／6,125 MB | — |
   | 紀要＋同時 refine | 213.8／194.4 s（平均 204.1） | 全 1.0 | 5,810／5,771 MB | 59.6／59.4 s 跑完 |
   → 紀要秒數差 +1.2 s，在兩次單獨跑本身 23 s 的起伏內，沒有量到變慢；RAM 多約 330 MB（最高用量約 2.3 GB，門檻 3.5 GB）；
   高精度稿在紀要做完前 2 分多鐘就好。採用：16:10 部署 307feef（含 316c089；備份 20261115_161020）→ GS3 30 分 e2e（v30_307f.log）。
   GS3 30 分（20261115_161038_30min）suite PASS（0／1 失敗）：cer_num 0.018、fact 0.9622、recap 1.0、topic 1.0、errors 0、紀要 203.8 s、
   stt_tail_wait 1.1 s（波形峰值改背景後）、ram_peak 2,233 MB、swap 增加 0；服務 log 16:40:35「紀要整理中提早開始高精度逐字稿」
   （錄音結束後約 2 s，紀要剛開始）、16:43:58 紀要完成時「已在紀要整理時開始」→ 沒有重跑。
   但測試腳本 run_acoustic.sh 在 done 之後一律 POST /api/refine（16:44:02），又整份重跑一次（76.4 s、4 人），蓋掉了提早那次的結果與時間
   （服務沒記完成時間，refine_last.json 已被覆蓋 → 提早那次實際幾點完成這場量不到；依 early_ab 約 60 s＋快修）。
   → 改 run_acoustic.sh（Pi 上的測試腳本，備份 .bak_20261115）：這場已在跑／已完成就不 POST。下一場驗證提早那次的完成時間。
   藍牙 30 分（bt_ab/20261115_1652_30min_307f，bt30_307f.log；auto_connect 開、前 4 分即時稿正常；這個腳本只等不 POST）suite PASS（0／1 失敗）：
   到達 100%、掉包 0%、cer_num 0.0215、fact 0.9669、recap 1.0、紀要 185.8 s（7 段只用 Hailo）、stt_tail_wait 0.7 s、ram_peak 2,256 MB、swap 增加 0、
   錄音中 CPU 5.9%、句號 310、空白 0。高精度稿（early_check.sh，對錄音結束時間）：+0.7 s 開始、+125.1 s 完成（沿用 252 片、辨識 25.8 s、
   分說話人 76.5 s、5 人），紀要 +186.2 s 才完成 → 高精度稿比紀要早 61 s 好。
   對照 69263cd 那場藍牙 30 分（#41）：紀要 156.2 s 之後才開始、131.9 s → 錄音結束後約 288 s 才有高精度稿；這場 125 s（早約 163 s）。✅ #44 完成。
   17:33 開跑 GS3 240 分（v240_307f.log）：驗證波形峰值改背景後 stt_tail_wait，以及 4 小時高精度稿在紀要整理中跑完。
45. 40dd84b GS3 240 分整場（20261115_110300_240min，v240_40dd.log；11:03–15:39）suite FAIL（1）：只剩 stt_tail_wait 26.2 s（≤ 15）。
   | | 11-14 那場（02120eb） | 這場（40dd84b） |
   |---|---|---|
   | ram_peak_mb（≤ 3500） | 6,753 ✗ | 2,129 ✓（uvicorn 最高 902 MB，紀要階段沒有 #43 那種暴增） |
   | swap_growth_mb（≤ 64） | 980 ✗ | 0 ✓ |
   | stt_tail_wait_s（≤ 15） | 25.3 ✗ | 26.2 ✗ |
   | 即時稿 cer_num／fact | 0.0177／0.980 | 0.0180／0.9845 |
   | 紀要 recap／topic／秒數 | 1.0／1.0／1,659.9 s | 1.0／1.0／1,580.1 s（46 段，只用 Hailo） |
   | 高精度稿 | 辨識 1,241.6 s＋分說話人 320.3 s、4 人 | 沿用 2,061／2,061 片、辨識 147.8 s＋分說話人 315.1 s、整份 614.6 s、4 人、fact 0.9702 |
   錄音中記憶體平穩（12:00 used 2,054 MB、14:16 2,130 MB，swap 241 MB 不動）。
   尾端等待：服務 log 15:02:57.4 存完即時切片（2061／2061 片）→ 15:03:23.0 逐字稿就緒，中間 25.5 s。
   tail_bench.py（沒有錄音時）：extract_waveform_peaks 解碼 4 小時母帶算峰值 21.9 s、tidy＋fix_meeting_terms 0.2 s、會議詞彙 1.4 s
   → 主因是波形峰值（只給網頁波形圖用）在逐字稿收尾路徑上同步等。11-14 #25 寫的「回放修平同時在跑 → 尾端等待拉長」是推測，這次記憶體正常仍 26.2 s，不成立。
   → 307feef：波形峰值改 asyncio 背景工作（_broadcast_audio_ready），失敗照舊只記 log；測試 +1，pytest 699 passed。
   307feef GS3 240 分第二場（20261115_173310_240min，v240_307f.log；17:33–22:00）suite FAIL（3）：
   stt_tail_wait 2.2 s ✓（26.2 → 2.2）；但 ram_peak 4,101 MB、swap_growth 294 MB、cpu_temp_max 75.5 °C（≤ 75）沒過。
   即時稿 cer_num 0.0175、fact 0.9798；紀要 1,623.2 s、topic 1.0、recap 0.833（漏「T332 韌體-上線日期」，這項有在逐字稿裡 → 紀要本身的起伏）；
   高精度稿錄音結束 +2.0 s 開始、+694.1 s 完成（紀要 +1,622.6 s 才完成；沿用 2,050 片、辨識 185.8 s、分說話人 320.0 s、4 人），run_acoustic.sh 沒有重跑。
   mon_after.sh：+57 s RAM 4,101 MB（高精度稿解碼 4 小時母帶），之後 +88～+544 s 約 3,370 MB、swap 533 MB；+575～+666 s 快修 MacBERT（uvicorn 100%）最高 73.8 °C。
   對照：上一場（40dd84b）的 mon 在 done 後 4 s 就停了，高精度稿是 done 之後才跑 → 它的 RAM／溫度根本沒被量到，2,129 MB 不能拿來比。
   → 量高精度稿本身（refine240_alone.sh，同一份 4 小時母帶、沒有紀要／錄音，refine CLI，不含快修）：MemAvailable 少 1,547 MB、swap +147 MB、
   最高 70.5 °C、483.1 s。所以 RAM／swap 主要是高精度稿本身（整段 float32 920 MB＋解碼時 int16 bytes 460 MB），提早跑只是讓它落在量測範圍內；
   溫度：單獨跑 70.5 °C 對服務內 75.5 °C，差的 5 °C 包含快修多跑約 90 s（100%）與紀要（Hailo）同時，各佔多少沒有分開量。
   → cca7967：母帶改存 int16（Pcm16，只支援切片與 len，切片時才轉 float32，值完全相同）；測試 +2，pytest 701 passed。
   4 小時母帶單獨跑（refine240_pcm_run.sh）：MemAvailable 少 1,547 → 1,039 MB（穩定時約 1,300 → 900 MB）、swap +147 → +0、最高 70.5 °C 不變、483 → 490 s。
   同一份母帶新舊輸出（pcm_ab.sh → pcm_ab2.log）：藍牙 30 分、GS3 60 分計時欄以外完全相同，但辨識 19.3 → 20.2 s、37.0 → 39.4 s
   （兩個 VAD 每個 window 各轉一次 float32）→ 80eb696：每 200 個 window 轉一次再逐 window 餵 → pcm_ab3.log：19.0／19.1 s、37.2／37.3 s，輸出完全相同。
   sherpa 執行緒 4 vs 3（refine240_thr.sh，80eb696，4 小時母帶單獨跑，每次先等降到 52 °C 以下）：
   4 執行緒 483.5 s、最高 70.5 °C、RAM +1,039 MB；3 執行緒 483.9 s、最高 68.3 °C、+1,053 MB；逐字稿、句子、說話人完全相同（只有說明字串「CPU 4／3 執行緒」不同）。
   → 4 小時沿用即時切片時，第 4 條執行緒沒有加速、只多 2.2 °C。再量短的與整段重新辨識（thr_ab.sh → thr_ab.log）：
   藍牙 30 分沿用 4 執行緒 99.6／99.7 s、3 執行緒 99.6／100.1 s；GS3 10 分整段重新辨識 65.0 → 66.6 s（辨識 50.1 → 51.7 s）；輸出都相同。
   → 7c1420b：只有紀要整理中提早跑的那次用 3 條（main.EARLY_REFINE_THREADS，env_overrides 傳 PI5_SHERPA_THREADS），done 之後或手動按的照舊 4；
   測試 +1，pytest 702 passed。23:24 部署（備份 20261115_232443）→ GS3 5 分冒煙（20261115_232506_5min）suite PASS：cer／fact 照常、recap 1.0、topic 1.0、
   紀要 107.8 s、errors 0；高精度稿提早跑、沿用 44 片、整份 18.0 s、4 人、說明欄位「CPU 3 執行緒」；run_acoustic.sh 沒有重跑。
   23:33 開跑 GS3 240 分第三場（v240_7c14.log），看 ram_peak／swap_growth／cpu_temp。
   第三場（20261115_233338_240min，23:33–04:00）suite FAIL（1）：只剩 cpu_temp_max 75.5 °C（≤ 75）。
   | | 40dd84b（11:03） | 307feef（17:33） | 7c1420b（23:33） |
   |---|---|---|---|
   | stt_tail_wait（≤ 15 s） | 26.2 ✗ | 2.2 ✓ | 2.3 ✓ |
   | ram_peak（≤ 3,500 MB） | 2,129 ✓（高精度稿沒量到） | 4,101 ✗ | 3,285 ✓ |
   | swap_growth（≤ 64 MB） | 0 ✓ | 294 ✗ | 0 ✓ |
   | cpu_temp_max（≤ 75 °C） | 60.6 ✓（高精度稿沒量到） | 75.5 ✗ | 75.5 ✗ |
   | 紀要 recap／秒數 | 1.0／1,580.1 s | 0.833／1,623.2 s | 0.833／1,621.1 s |
   | 高精度稿（錄音結束後完成） | 約 +2,200 s（推算） | +694.1 s | +690.7 s（4 人） |
   即時稿 cer_num 0.018、fact 0.9798；errors 0。mon_after_c.sh：高精度稿 3 執行緒那段 CPU 約 77%、最高 67.2 °C；
   +580～+672 s 快修 MacBERT（uvicorn，CPU 99–100%）70.0 → 73.8 °C（mon 每秒取樣的最高 75.5 °C 在這段）→ 熱點是快修，不是高精度稿。
   recap 0.833 兩場都漏同一項「T332 韌體-上線日期」（這項在逐字稿裡；40dd84b 那場有抓到）。紀要流程（Hailo、prompt）三場一樣，
   兩次漏同一項不像單純起伏，但目前沒有證據指向哪一步 → 先記下，之後用同一份逐字稿重跑紀要 3 次看（不在這輪）。
   temp_peak.sh：最高 75.5 °C 在錄音結束後 +642 s，當時 uvicorn CPU 386%（快修）。
   快修執行緒 4 vs 3（csc_bench.py → polish_eval/csc_bench.log，4 小時高精度稿 59,535 字，每次先等降到 52 °C 以下）：
   4 執行緒 119.0／119.6 s、最高 73.8／74.9 °C；3 執行緒 131.9／132.1 s、最高 71.0／70.5 °C；4 次輸出完全相同。
   → 058d669：紀要整理中提早跑時快修也用 3 條（quick_fix／polish_transcript 加 csc_threads）；done 之後或手動按的照舊 4；測試 +1，pytest 703 passed。
   04:26 部署（備份 20261116_042653）→ GS3 5 分冒煙（20261116_042705_5min）suite PASS：recap 1.0、topic 1.0、紀要 124.5 s；高精度稿提早跑、17.3 s、4 人、快修 done。
   但 refine.json 的快修引擎說明仍寫「CPU 4 執行緒」（固定字串）→ d2664d5：說明依實際執行緒數；測試 +1，pytest 704 passed（還沒部署，240 分在跑）。
   04:35 開跑 GS3 240 分第四場（v240_058d.log），看 cpu_temp。
   T332 漏項查證（11-16，3 場 e2e_240min.json 的逐字稿與紀要對照）：不是紀要漏掉。三場結尾總結都直接用原句（SUMMARY_RECAP_VERBATIM_MAX），
   差在即時稿本身：11:03 那場聽成「韌體修正版11月28日上線」→ recap 1.0；17:33／23:33 兩場聽成「任題方面，決議是韌體修正版時1月28日上線」
   （「十一月」→「時1月」）→ 紀要照抄、日期對不上 → 0.833。同一段 TTS 經喇叭→麥克風，三次辨識有兩次錯在同一處 → 是辨識起伏，不改程式
   （為這句加規則就是針對測資）。✅
46. 使用者 11-16 08:42 決定：
   - 紀要兩路同時「開，門檻跟著調」→ SUMMARY_DUAL_MAP 預設 1；tools/e2e/thresholds.json ram_peak_mb_max 3500 → 4800
     （11-15 兩路同時 10 分以上 11 場最高 4,312 MB，取約 +10%）；API_AND_TEST_REFERENCE.md 同步。
     兩路同時時中文長會議紀要會用 CPU → 高精度稿照舊等紀要做完；短會議（單次整理）不開 CPU 那一路 → 照樣提早跑（summary_may_use_cpu 加 hierarchical）。
   - 錄音中預先整理「開」→ SUMMARY_PREMAP 預設 1（錄音中只用 Hailo，hailo_only=True，不會退回 CPU）。
   - 真人會議驗證：用 podcast／YouTube 播音 → T客播 TechPodcast 2025-12-25「AI 時代的職場生存戰 ft. 詹文男」（公開 RSS mp3，62:50，
     主持人＋來賓），下載到 .228 /home/pi/ln_e2e/real/audio/（60 MB），切前 30 分當第一場；沒有標準答案，人工抽查。
   - .229 別人還在測，不動。
   GS3 240 分第四場（058d669，20261116_043529_240min，04:35–09:01）suite PASS（0／1 失敗）：stt_tail_wait 2.2 s、ram_peak 3,464 MB、swap 增加 0、
   最高 72.2 °C（快修 3 執行緒時 uvicorn CPU 約 300%，上一場 4 執行緒 386%、75.5 °C）、即時稿 cer_num 0.0178、fact 0.9798、
   紀要 1,583.2 s、recap 1.0、topic 1.0；高精度稿 +2.0 s 開始、+712.4 s 完成（沿用 2,035 片、4 人）。✅ #45 完成（4 小時全部門檻通過）。
   09:04 部署 821a88a（備份 20261116_090427；兩路同時＋premap 預設開、門檻 4800）→ GS3 30 分回歸（acoustic_gs3/v30_821a.log）。
   09:08 使用者把 .229 拿來更新：09:10 部署 821a88a（備份 20261116_091036；原本 907b74b）。數位 5 分煙霧測試第一次因 fixture
   meeting_5min.wav sha256 不符中止 → 從 .228 複製正確檔（9,987,244 bytes，舊檔改名 meeting_5min.wav.old_20261116）→ 09:17 重跑 PASS：
   cer_num 0.0255、fact 0.9403、summary 0.8333（逐字稿內 1.0）、topic 1.0、紀要 86.3 s、錄音 CPU 6.2%、62.8 °C、RAM 2,132 MB。
   09:26 機器閒置，通知使用者 .229 可交給別人；之後不動 .229（SD 卡 91%、剩 5.1 GB；.229 藍牙麥克風沒實測）。
   使用者 09:21 決定藍牙「mSBC 的 spec 比 CVSD 好，不用 CVSD，直接 mSBC 做到最佳」：51-bluez-cvsd.conf 不安裝
   （兩台 /etc/wireplumber/wireplumber.conf.d/ 本來就空的，一直是 mSBC；bt_link_stats 只在 mSBC 標稱 133.3 pkt/s 下回報 arrival_pct，
   BT30 回報 100.0 → 推定 mSBC，未抓封包直接確認）。CLAUDE.md 重點八加註；meeting_minutes.py 錯誤的「10-22 起 HFP 固定 CVSD」註解改正。
   GS3 30 分：09:1x 起 premap 正常出現（第 1 段 999 → 159 字 38.1 s、第 2 段 994 → 149 字 36.9 s）。
   GS3 30 分回歸（821a88a，20261116_090447_30min）suite PASS：錄音中預先整理 4 段（3,965 字）、錄音後只剩 2,089 字 → 長會議紀要 7 段 57.6 s
   （suite summary_latency 59.1 s）；cer_num 0.018、fact 0.9645、recap 1.0、topic 1.0、stt_tail 0.8 s、錄音 CPU 6.1%、65.5 °C、
   RAM 峰值 4,123 MB（門檻 4,800）、swap +26 MB；高精度稿 78.8 s 完成（沿用 259 片、4 人）。
   09:37 藍牙 30 分回歸（bt_ab/20261116_0937_30min_821a，GS3 喇叭 → RichChipAN，auto_connect 已開）：前 60 秒即時稿正常（議題一～四內容）。
   09:41 pw-dump 直接確認藍牙節點 api.bluez5.codec = "msbc"、profile headset-head-unit（不再只是推定）。
   藍牙 30 分結果（premap 開）：arrival 100.0、dropout 0.0、PipeWire 補靜音 0.35 s、cer_num 0.0199、facts 0.9764、recap 1.0、
   紀要 81.0 s（7 段，預先整理 4 段 3,952 字）、錄音 CPU 6.1%；高精度稿 119.1 s（沿用 250 片、4 人）。
   對照 11-13～11-15 六場藍牙 30 分（premap 關；bt30_307f／6926／ce62／ee80、run30_bf59、run30）：補靜音 0.26–0.64 s、
   cer_num 0.0205–0.0347、facts 0.9598–0.9669、紀要 153.5–260.6 s
   → premap 開後藍牙收音沒有變差（補靜音在原範圍內，cer_num／facts 是 7 場最好），紀要快約 2–3 倍（那六場兩路同時設定不一，紀要時間不是純 premap 的差）。11-01 量到的「LLM 時窗內壞幀變多」
   這次沒有反映在補靜音或辨識上（那時即時稿是 Hailo Whisper，NPU 負載不同）。✅ premap 藍牙回歸通過。
   10:12 podcast 真人對談 30 分開跑（real/tpod30.log，GS3 喇叭→麥克風）。
   podcast 結果（real/20261116_1012_tpod30，T客播 2025-12-25 前 30 分，主持人＋來賓）：即時稿 10,083 字、預先整理 8 段、紀要 64.2 s、
   stt_tail 1.4 s、溫度 67.8 °C；高精度稿 805 句。人工抽查：
   - 逐字稿可讀，錯在專有名詞（資策會→資深會／社會、詹文男→詹文蘭／張文南、ChatGPT→cheGPT、老師傅→老塞乎）→ 會議詞彙能修，不改程式。
   - 說話人 12 人（實際 2）：spk5 來賓 1,000 s、spk0 主持人 499 s 分對；另外 10 群各 2.4–12.0 s，全是 1–3 s 短句（附和、搶話、
     開場配樂下的主持人）。→ 實驗 CLUSTER_MIN_TOTAL_S（polish_eval/exp_diar_minor.py，進行中）。
   - 紀要第 3 點「教育訓練：AI可取代SOP流程」：podcast 沒講教育訓練，標籤來自 MAP_SYSTEM_MSG 的範例「- 教育訓練：」「- 客戶訂單：」「- 預算：」
     （剛好也是測資議題）。→ A/B 不帶範例的提示詞（polish_eval/exp_map_prompt.py，排在分說話人實驗後）。
   - RAM 峰值 5,011 MB > 門檻 4,800：紀要時 CPU qwen2.5:3b 載入 +2.0 GB，加上 uvicorn RSS 一場比一場大
     （09:04 重啟後 1.0 GB → 第三場開始 1.4 GB）；swap 沒增加、峰值時 available 3.0 GB。門檻不改，查 uvicorn 成長（rss_seq.sh，部署後跑）。
   分說話人實驗進度：9 份 GS3＋2 份藍牙 10 分，min(8／15／30 s, 1%) 全部與現行相同（4 人、100%）；固定 15 s（不乘 1%）把 5 分會議
   只講兩句的真人併掉（4 份 3 人、97.7%）→ 不用固定值。
   分說話人實驗結果（15 份全跑完）：有標準答案 12 份中 11 份 min(8／15／30 s, 1%) 與現行完全相同；藍牙 30 分（20261113_1450）
   5 人 99.64% → 4 人 100%。podcast GS3 實錄 10 → 2 人（1,013／562 s）、數位前半 3 → 2、數位後半（30–63 分，沒看過）4 → 2。
   8／15／30 全同 → 取 15。36ed8a6（CLUSTER_MIN_TOTAL_S=15、FRAC=0.01；同時帶藍牙 codec 日誌 describe_bt_codec）。
   測試：.228 沒裝 pytest → 在雲端工作區跑 git archive：706 passed、1 skipped、1 failed（test_assemble_prefers_topic_diversity
   「200臺」≠「200台」，工作區 opencc 版本差異，summary_utils 本次沒改）。git archive 要加 -c core.autocrlf=false（第一次 tar 帶 CRLF，
   deploy_on_pi.sh 「set: pipefail\r」失敗、服務沒動）。12:03 部署 .228（備份 20261116_120333）。
   紀要 MAP 提示詞 A/B（exp_map_prompt.py，cur／neutral × 4 份 × 3 次）第 1 輪：podcast cur 標籤「教育訓練」「預算」逐字稿裡沒有
   （= 範例），neutral 沒有範例詞；GS3 30 分兩者 recap／topic 都 1.0。
   A/B 3 次全部結果：podcast cur 3 次各 2 個範例標籤（教育訓練＋預算／客戶訂單）、neutral 0；GS3 30／藍牙 30 兩者 6 次都 1.0／1.0；
   GS3 60 分 cur 3 次 recap 1.0／topic 1.0，neutral topic 3 次 0.8、recap 2 次 0.833（沒寫出真的有講的「教育訓練」議題名）。
   → 不換提示詞（60 分變差）。改加後處理 strip_unspoken_example_labels：條目開頭是範例標籤、逐字稿又沒講過才拿掉標籤留內容。
   離線套到 cur 的 12 份紀要：podcast 6 個抄來的標籤全拿掉；GS3 30／藍牙 30／GS3 60 分 9 份一字不變（scoring 相同）。
   13:05 rss_seq 開跑（12:03 重啟後第一場前 uvicorn VmRSS 440 MB）。
   rss_seq 結果（36ed8a6，數位 5 分 ×4，每場 PASS，refine 完成後 15 s 量）：VmRSS 440 → 929 → 970 → 973 → 1,280 MB
   （RssAnon 396 → 858 → 900 → 902 → 1,209）。不是每場固定漲，第 4 場突然 +307 MB。原因推定：會後快修每場在 API 行程裡載入
   MacBERT（CscCorrector，約 814 MB）用完就丟，glibc 沒把空出的 heap 還給系統（推測，下一步用 malloc_trim 驗證）。
   → transcript_polish.release_freed_memory：polish_transcript 結束（含例外）後 gc＋malloc_trim(0)，日誌記前後 RSS；
   因錄音開始而停下時不做。部署後再跑一次 rss_seq 比較。
   13:41 部署 f430683（含 0b64981 範例標籤；備份 20261116_134154）→ rss_seq 第二輪（rss_seq.log；第一輪改名 rss_seq_36ed.log）：
   4 場都 PASS；VmRSS 440 → 620 → 560 → 560 → 544 MB（第一輪 440 → 929 → 970 → 973 → 1,280）。日誌每場
   「[mem] polish refine/csc: malloc_trim(1) RSS 828 → 591／938 → 546／957 → 546／934 → 530 MB」→ 證實是 MacBERT 用完沒還給系統，已解決。
   14:12 podcast 重跑（f430683，real/20261116_1412_tpod30）：說話人 2（主持人 548 s、來賓 1,016 s；開場配樂下的主持人句子歸主持人）、
   RAM 峰值 3,637 MB（上次 5,011；門檻 4,800）、紀要 46.7 s（預先整理 8 段）、[mem] 857 → 526 MB。
   紀要品質仍差（小模型＋真人對談）：「設計師費用由1800塊增至3600塊」（原話 1800 款 × 2 萬 = 3,600 萬）、「中小企業AI轉型：」空內容、
   「植物可能消失」（ASR「職務」→「職物」）、3 條「- AI記錄：蔣」（逐字稿只有一處「講蔣年前」）。長會議走逐段整理時 summary_raw 是 None，
   查不到是模型寫的還是後處理切的 → 改成存逐段重點（meeting_minutes._hierarchical_summary_body），下次實錄可追。
   14:58 部署 40a14d0（備份 20261116_145815）→ GS3 30 分回歸（acoustic_gs3/20261116_145843_30min，v30_40a1.log）suite PASS：
   cer_num 0.0183、fact 0.9551、summary 1.0（逐字稿內 1.0）、topic 1.0、紀要 50.4 s（預先整理 4 段）、RAM 峰值 3,610 MB（09:04 那場 4,123）、
   swap +0、65.5 °C；高精度稿 83.7 s、4 人；e2e_30min.json 的 summary_raw 有逐段重點（848 字）。
   15:39 podcast 第三次（real/tpod30.log，要看 summary_raw 追「- AI記錄：蔣」）。下午 Wi-Fi 很慢（ping .228 平均 142 ms、最高 460 ms，ssh 偶爾逾時）。
   podcast 第三次（real/20261116_1539_tpod30）：說話人 2、RAM 3,617 MB、紀要 49.1 s。summary_raw 找到原因：
   - 最後一段（沒有總結）用了「如果最後有總結，請優先條列總結提到的事項與負責人」提示 → 模型寫成「事項：負責人」，4 條全是「- 新興技術應用：-」；
     上次的「- AI記錄：蔣」同理（負責人欄填了逐字稿裡唯一的「蔣」）。assemble_long_minutes 又讓最後一段先佔 4 條（tail_lines），擠掉前面各段。
   - 36 條逐段重點有 22 條以範例標籤開頭（教育訓練／客戶訂單／預算），assemble 以標籤分議題 → 多樣性挑選失效。
   修法（全部只影響「沒有總結」或「標籤沒講過」的情況）：map_user_prompt 只有最後一段真的是結尾總結（is_recap_chunk）才用總結提示；
   沒有總結時 tail_lines=0；組紀要前先 strip_unspoken_example_labels；compact_notes 不收只有標籤的重點（「X：」「X：-」「X：無」）。
   離線用這次的逐段重點重組：舊法輸出與實際紀要一字不差（模擬正確）；新法 8 條分布到各段、沒有空條目。GS3 30（40a14d0 的逐段重點）新舊一字不差。
   三份測資的最後一段都是 ≤ 400 字的總結原句（不送 LLM），所以提示詞改動對測資沒有影響。雲端工作區 711 passed（1 個 opencc 環境差異）。
   16:22 部署 215bc24（備份 20261116_162242）→ 16:23 podcast 第四次（real/20261116_1623_tpod30）：說話人 2、RAM 3,620 MB、紀要 52.6 s。
   摘要 8 條分別來自第 1–8 段、沒有空條目、沒有範例標籤（舊版：4 條「X：-」或「X：蔣」）。最後一段（一般提示）模型沒寫出能用的重點，
   退回逐字稿原句（沒被挑進摘要）。逐段重點另有「人名：」「金額：」開頭的條目（照抄系統提示的欄位名），這次沒進摘要，先記著。
   內容仍有錯（「研究助理日薪600塊，每日6人，需定深層CI」），小模型＋真人對談的限制。
   16:58 GS3 30 分回歸（v30_215b.log）開跑。
   GS3 30 分（215bc24，acoustic_gs3/20261116_165825_30min）suite PASS：cer_num 0.0175、fact 0.9598、summary 1.0（逐字稿內 1.0）、topic 1.0、
   紀要 58.2 s、RAM 峰值 3,687 MB、swap +0、65.5 °C；高精度稿 81.6 s、4 人 → 測資沒有退步。
   17:36 藍牙 30 分（215bc24，bt_ab/20261116_1736_30min_215b，GS3 喇叭 → RichChipAN，pw-dump codec = msbc）：arrival 100.0、dropout 0.0、
   補靜音 0.39 s、cer_num 0.0251、facts 0.9645、recap 1.0、紀要 63.7 s、錄音 CPU 6.0%；高精度稿 122.9 s、4 人
   （11-17 更正：人數對但分錯——HsiaoChen 和 HsiaoYu 合成一群＋一個 18 s 雜群，見 #47）。
   cer_num 比早上 0.0199 高，但在 11-13～15 六場 0.0205–0.0347 範圍內；即時稿不受今天的修改影響（都是錄音後的步驟）→ 視為辨識起伏。
   測試工具用 /dev/shm/ln_force_source 指定藍牙節點，ensure_bluetooth_recording_ready 提早回傳 → describe_bt_codec 的日誌只有真人錄音才會出現。
47. 使用者 11-16 18:14 去運動、明早回來：不要問、自設定時器、自測改到最佳 DONE。本 session 用 send_later 自我喚醒；
   每小時排程（trig_01XfezGs1zV3uroLZy1NZm4D）的提示詞 18:13 更新：premap／兩路同時預設開（使用者決定）、藍牙 mSBC、215bc24 起的工具用法
   （原本還寫「PI5_SUMMARY_PREMAP 維持關閉」「耳麥 CVSD」，鎖過期後接手的 session 可能改回去）。
   podcast 第四次最後一段退回原句的原因（polish_eval/exp_last_chunk.py，同一段同提示重跑）：CPU qwen2.5:3b 2 次都只寫
   「- 教育訓練：-／- 客戶訂單：-／- 預算：」（照抄範例、內容空白），compact_notes 全部不收；Hailo 同段寫得出重點（仍以「教育訓練：」開頭，
   組紀要前會拿掉）。→ 52fd2f5：cpu_worker compact 之後沒有重點就交回 Hailo、CPU 那一路收工。雲端工作區 712 passed。
   18:22 部署 52fd2f5（備份 20261116_182254）→ 18:28 podcast 第五次；之後 GS3 240 分（v240_52fd.sh）過夜。
   podcast 第五次（real/20261116_1828_tpod30）：說話人 2、RAM 3,671 MB、紀要 52.6 s；這次 CPU 那段有寫出重點（沒觸發交回）。
   摘要 8 條分布在各段、沒有空條目／範例標籤。新看到：決議段出現「AI代理功能：可處理電話、約會、取消、門診等」——
   _DECISION_RE 的「取消」在列舉裡也算決議。只在沒有總結的會議才可能收緊（測資都有總結、決議先取總結原句），
   但沒有「沒有總結的真實會議」標準答案，收緊可能漏掉「價格維持」這類沒說「決議」的真決議 → 先不改，記著。
   19:04 GS3 240 分開跑（acoustic_gs3/v240_52fd.log；錄音約到 23:05）。
   21:01 中途（只讀）：recording 7,029／14,386 s、即時稿 23,784 字、錄音中預先整理已 22 段（每段約 36 s）、RAM 1,894 MB（目前也是最高）、
   swap 283 MB、最高 52.9 °C、uvicorn 563 MB、整機 CPU 7.4%。
   GS3 240 分結果（52fd2f5，acoustic_gs3/20261116_190409_240min）suite ✅：cer_num 0.0176、fact 0.983、recap 0.8333（逐字稿內也 0.8333，
   漏 T332 → 即時稿本身就聽錯，同 #45 的辨識起伏）、topic 1.0、紀要 94.3 s（沿用錄音中預先整理 47 段 46,734 字，剩 1,909 字；
   早上 058d669 premap 關是 1,583 s）、RAM 峰值 4,121 MB（門檻 4,800）、swap +0、最高 66.7 °C（早上 72.2）、stt_tail 2.2 s；
   高精度稿 664.9 s（沿用 2,069 片、4 人）；[mem] 1,061 → 552 MB。✅ 4 小時在今天全部修改下通過。
   23:52 藍牙 30 分（52fd2f5，bt_ab/20261116_2352_30min_52fd）：arrival 100.0、dropout 0.0、補靜音 0.22 s、cer_num 0.0205、facts 0.9598、
   recap 1.0、紀要 53.1 s、錄音 CPU 6.1%；高精度稿 122.1 s、4 人。✅
   00:36 podcast 第六次（real/tpod30.log；上一場的 log 改名 tpod30_52fd_1828.log）。
   podcast 第六次（real/20261117_0036_tpod30）：說話人 2、RAM 3,980 MB、紀要 62.3 s、決議「無」；CPU 那段有寫出重點（沒觸發交回）。
   離線檢查 1：「人名：／金額：」這類照抄系統提示欄位名的標籤（podcast 第四次 3 條、其他 0 條），加進 strip 清單後 8 份紀要（測資 4＋podcast 4）
   一字不差 → 沒有可量測的好處，不改。
   離線檢查 2：摘要名額不夠每段一條時，assemble_long_minutes 依序挑 → podcast 4 份裡 3 份只涵蓋第 1–8 段（最後 6 分鐘沒進摘要）。
   改成 _spread_order（頭、尾、中間、四分點…）走訪：podcast 4 份都涵蓋到第 9／10 段；GS3 30 兩份、藍牙 30 挑到的段不變，
   GS3 240 由前 37 段散到前 46 段；4 份測資 recap／topic／duplicate_lines 一字不差。雲端工作區 713 passed。
   01:19 部署 a860000（備份 20261117_011858）→ GS3 30 分回歸（acoustic_gs3/20261117_011918_30min）suite PASS：cer_num 0.0169、
   fact 0.9622、summary 1.0（逐字稿內 1.0）、topic 1.0、紀要 53.0 s、RAM 峰值 4,022 MB、swap +0、66.1 °C；高精度稿 82.8 s、4 人。
   01:59 podcast 第七次（real/tpod30.log；上一場 log 改名 tpod30_52fd_0036.log）。
   podcast 第七次（a860000，real/20261117_0159_tpod30）：說話人 2、RAM 3,974 MB、紀要 54.9 s、決議「無」；摘要涵蓋到第 9、10 段（_spread_order 生效），
   但第 10 段被挑到的是 CPU 照抄逐字稿的「- 溫度啊、關管啊啊這些部分。」（原本「教育訓練：」開頭，標籤拿掉後剩口語殘句）；
   同段另有「- 客戶訂單：無相關議題。」「- 預算：無相關議題。」；第五次也有「- 預算：未提及具体预算」。
   → compact_notes：內容只是「無相關…／未提及…／無提及…／無／不明」算空白；≥ 2 個語助詞（啊呃嗯哎欸喔哦）算照抄逐字稿；
   LLM 失敗時的原文備援（finish、錄音中預先整理）加 keep_transcript=True 不檢查。
   9 份逐段重點（468 條）：被拿掉的只有 podcast 這 4 條；4 份測資的逐段重點經新版 compact_notes 一字不變。離線重組第七次：
   第 10 段改挑「總結：新的機器推拿師AI推拿師有可能普及到家家戶戶」。雲端工作區 714 passed。
   推送 6d82fbb..6531be7（gitlab、origin）。02:42 部署 6531be7（備份 20261117_024202）→ 02:45 podcast 第八次（上一場 log 改名 tpod30_a860_0159.log）。
   podcast 第八次（6531be7，real/20261117_0245_tpod30）：說話人 2、RAM 3,941 MB、紀要 49.3 s、決議「無」；摘要沒有口語殘句／「無相關議題」、
   涵蓋到第 9、10 段。但第 10 段（CPU）整段照範例編：「- 教育訓練：教育訓練的重要性／客戶訂單：客戶訂單的價值／預算：預算分配的必要性」，
   摘要第 8 條就是「教育訓練的重要性」。→ strip_unspoken_example_labels：拿掉標籤後內容還提到沒講過的範例詞，整條拿掉。
   離線：6 份 podcast 只有第八次這 3 條被拿掉（摘要第 8 條改成「經濟發展：經濟發展與技術取代」）；4 份測資紀要一字不變。
   舊測試「We reviewed the budget: fine」原本要保留，改成整條拿掉（budget 沒講過，同一個理由）。雲端工作區 715 passed。
   03:27 部署 9bd170e（備份 20261117_032723）→ GS3 30 分回歸（acoustic_gs3/v30_9bd1.log）開跑。
   GS3 30 分（9bd170e，acoustic_gs3/20261117_032737_30min）suite PASS：cer_num 0.0151、fact 0.9645、summary 1.0（逐字稿內 1.0）、topic 1.0、
   紀要 53.1 s、RAM 峰值 3,982 MB、swap +0、66.7 °C；高精度稿 80.8 s、4 人。04:08 podcast 第九次（上一場 log 改名 tpod30_6531_0245.log）。
   podcast 第九次（9bd170e，real/20261117_0408_tpod30）：說話人 2、RAM 4,007 MB、紀要 51.5 s、決議「無」；沒有範例編造的整條。
   摘要有一條殘句「AI 進步與」（錄音中預先整理第 4 段整段只寫出這 5 個字）；CPU 那段「沒有具體訂單內容／沒有具體客戶回饋内容」沒進摘要。
   → _EMPTY_NOTE_RE 加「沒有具體／無具體／沒有提到」。殘句：想用「結尾是與／的」判斷，但「參與」「普及」等真詞會誤殺（podcast 3 條裡 2 條是真詞），
   用「少於 8 字」會殺掉測資的「預算：8萬元」「機票：已經訂好」→ 都不做，記著。11 份逐段重點只多拿掉第九次這 3 條；測資 4 份不變。雲端 716 passed。
   推送 6531be7..9c5b338（gitlab、origin）。04:51 部署 9c5b338（備份 20261117_045154）→ 04:52 藍牙 30 分（bt_ab/bt30_9c5b.log）。
   藍牙 30 分（9c5b338，bt_ab/20261117_0452_30min_9c5b）suite PASS：arrival 100.0、dropout 0.0、補靜音 0.43 s、cer_num 0.0518、facts 0.948、
   recap 1.0、紀要 54.9 s、錄音 CPU 6.0%；但高精度稿 128.1 s、**3 人**（之前 52fd2f5／215bc24 都是 4 人）。
   cer_num 比 11-13～16 各場（0.0199–0.0347）高：即時稿開頭就是「今天有幾個一起來討論」（52fd 那場是「幾個議題要討論」）→ 這場辨識較差，
   9c5b338 只改錄音後的紀要步驟，跟即時稿無關。
   3 人的原因（polish_eval/diar_merge_diag.py，用 refine.json 的句子重算嵌入）：FastClustering 正確分出 4 群（各群都純），
   之後「群中心 cos ≥ 0.8 就合併」把主持人（557 s）和另一個聲音（485 s）合成一群，cos 0.803；52fd 那場同一對是 0.772（沒合併）。
   11-11 定 0.8 時只有 GS3 資料：同一人被拆開 0.875、不同人最高 0.700。藍牙收音讓不同人的嵌入更像（0.77–0.80）→ 0.8 已在邊緣。
   05:37 量所有錄音的群中心 cos（diar_merge_dist.py：16 份有標準答案＋6 場藍牙 30＋9 場 podcast），看同一人／不同人有沒有分得開的區間。
   藍牙 30 那 6 場用 shift_fixture.py 補上標準時間軸（offset 1.32–1.58 s）。結果（merge_dist.log、merge_dist_bt.log）：
   - 被合併的是 HsiaoChen（主持人）和 HsiaoYu 兩個女聲：GS3 上 ≤ 0.725；藍牙 7 場 0.770–0.832，其中 9c5b 0.803、215b 0.832 被合併。
     215b 那場「4 人」其實是這兩人合成一群（純度 0.847）＋一個 18.2 s 的雜群湊成 4，之前記的 4 人要更正。
   - GS3 同一人被拆成兩大群 0.89–0.93；藍牙同一人（Yunxi）0.923；4–6 s 的小碎群 0.75–0.84（之後被「總時長 < 15 s」規則拿掉）。
   - podcast 真人 2 人：FastClustering 先分成 33–41 群，靠 0.80–0.85 的合併收回 2 人。
   換門檻模擬（merge_thr_sim.py，0.80 的合併順序在高門檻下是前綴；再套總時長規則）：
   0.82 只修好 9c5b、其他不變，但 215b 的 0.832 照樣合併 → 只是剛好跨過這一次；0.84 起 podcast 9 場有 1–2 場變 3 人、215b 變 5 人。
   → 沒有單一門檻能讓藍牙的相近女聲分開、又讓真人碎群合回去，不改；記成已知限制（藍牙收音、兩個音色相近的人可能被合成一人）。
   06:01 GS3 60 分（9c5b338，acoustic_gs3/v60_9c5b.log）開跑。
   GS3 60 分（9c5b338，acoustic_gs3/20261117_060105_60min）suite PASS：cer_num 0.019、fact 0.9783、recap 1.0（逐字稿內 1.0）、topic 1.0、
   紀要 72.2 s（沿用錄音中預先整理 11 段 10,947 字，剩 1,557 字）、RAM 峰值 3,845 MB、swap +0、65.5 °C、stt_tail 1.0 s；
   高精度稿 168.1 s（沿用 532 片）、4 人；[mem] 1,168 → 571 MB。紀要沒有範例標籤、空條目、口語殘句。
   07:22 podcast 第十次（real/tpod30.log；上一場 log 改名 tpod30_9bd1_0408.log）。
   podcast 第十次（9c5b338，real/20261117_0722_tpod30）：說話人 2、RAM 3,865 MB、紀要 49.5 s（錄音中預先整理 8 段、CPU 1 段）、決議「無」、
   最高 71.0 °C；摘要 8 條沒有範例標籤、空條目、「沒有具體…」。逐段重點有一條「人名：未提及，但可推測為…」（「未提及」後面還有字，
   不算空白），沒進摘要。數字仍有錯（「一年出 1800 款」→「1800 塊」）；「記載醫生的狀況」語意不清（沒追查是哪一段來的）。
   09:01 臆測條目掃描（polish_eval/spec_notes_scan.py，所有存有 summary_raw 的實錄：GS3 35 場、藍牙 3 場、podcast 8 場，共 1,128 條逐段重點）：
   含「推測／可能是／未提及／未明確…」的只有 2 條（「預算：未提及具体预算」已被 6531be7 當空白拿掉；「人名：未提及，但可推測為…」），
   進到紀要的 0 條 → 沒有可量測的好處，不改。
   09:04 英文 en_long GS3 回歸（9c5b338；英文範例標籤 Training／Customer order／Budget 也在 strip 清單裡，11-14 c320f73 之後還沒驗過英文）。
   結果（acoustic_gs3/20261117_090432_en_9c5b）suite PASS：即時稿 cer 0.0616（c320 0.0665）、fact 1.0、recap 1.0、topic 1.0、紀要 133.1 s
   （c320 85.2 s；這次即時稿 3,933 字 < 英文單次門檻 4,000，走單次整理，#36 記過同一份只用 Hailo 69–132 s 兩種長度）、errors 0；高精度稿 cer 0.0616、2 人、
   標點檢查 0／0／0。紀要裡待辦多一列「names go to Mary｜Training｜Thursday」、決議重複兩條摘要句——單次整理的後處理只會刪不會加，
   這些是模型這次的輸出（逐字稿講過 training，英文標籤 strip 不會動它）→ 不是 11-16 以來的修改造成的。
   09:15 GS3 10 分（9c5b338，acoustic_gs3/20261117_091509_10min）suite PASS：cer_num 0.0096、fact 0.9786、recap 1.0（逐字稿內 1.0）、topic 1.0、
   紀要 60.3 s、RAM 峰值 3,861 MB、swap +0、65.5 °C、stt_tail 0.6 s；高精度稿 29.0 s、4 人；[mem] 693 → 597 MB。
   紀要沒有空條目；「客戶訂單：」開頭的 2 條保留（逐字稿講過「客戶訂單」，strip 不動）。內容仍有小模型的數字矛盾
   （摘要「建議先簽 80 臺試單」、決議「先簽 50 臺試單」）。
   09:40 數字有沒有憑空出現（polish_eval/num_ground_scan.py；95 場有逐字稿的實錄，數字含 cn2an 轉換後比對）：帶數字的逐段重點 862 條裡
   6 條有逐字稿沒出現的數字，紀要 1,245 行帶數字的只有 1 行（podcast「每人工資 2600 元」）。GS3 10 分的 80 臺／50 臺兩個數字逐字稿都有
   → 錯的是數字和事情的對應，不是捏造數字；加「逐字稿沒有的數字就拿掉」只會影響 1 行，不做。
48. 11-17 11:25 Claude CLI 接手（交接文件 to_claude_cli.md）；使用者指示「先跑 en_short 回歸，.229 先不動」。
   英文 en_short GS3 回歸（9c5b338，acoustic_gs3/20261117_112526_ens_9c5b，ens_9c5b.log）suite PASS 0/1 failed：即時稿 cer 0.0366（cer_num 同；
   11-14 兩場 0.0349／0.0315）、fact 1.0、recap 1.0、topic 1.0、紀要 47.2 s（11-14 71.4／50.8 s）、errors 0、RAM 峰值 2,140 MB、swap +0、56.8 °C；
   高精度稿 cer 0.0366、asr 1.4 s（沿用 18 片）、diarize 3.8 s、標點檢查 0／0／0。
   說話人：fixture 3 人（A 6 句、B 10 句、C 10 句），高精度稿只分出 2 人——A 和 C 合成一群（句子對回 fixture：A→0 16.1 s、C→0 32.2 s、B→1 27.7 s）。
   同一份 9c5b338 離線重跑（python3 -m refine_transcript）：原始 TTS 檔 data/meeting_en_short.wav → 3 人、各自對應正確；
   這次 GS3 實錄 /dev/shm/audio_cache/m_1794885929.ogg → 2 人、A＋C 合併 → 是經過喇叭／麥克風收音後兩個聲音變近，不是程式退化。
   和 #47 藍牙相近女聲同一類（群中心合併門檻 0.8），沒有單一門檻兩邊都對 → 不改，列入已知限制。11-14 以前的 en_short 跑次沒存 refine.json，無法比人數歷史。
49. 11-17 14:10 使用者交辦：「用 Whisper 做 ASR 時，講的明顯不是英語，輸出卻突然變成英文」——用 YouTube／podcast 真實外語自測改到最佳。
   測資（.cc_scratch/foreign_audio/sources.md）：日、韓、粵、台語、越、泰、印尼、西、法、德各 2 支＋中英夾雜真人 podcast 2 支（股癌、矽谷夫妻）＋外國口音中文 2 支，
   每支 3 分（長片多取中段 3 分）；對照組：meeting_5min（中文 TTS）、en_short／en_long、GS3 30 分實錄、真人 podcast、藍牙 30 分。
   量測工具 tools/whisper_lang_survey.py（70cbe6e）：照即時稿 4–9.5 s 停頓切片，逐片記錄 Hailo Whisper 每次 generate_all_text 的語言參數與原始輸出。
   - 基準（9c5b338，res_base9c5b.jsonl＋res_base2_9c5b.jsonl，共 2,200 片）——「非英語卻輸出英文」：印尼 33.0%、外國口音中文 30.0%、台語 10.9%、德 6.8%、韓 6.8%、越 6.2%、日 5.9%；
     西／法／泰／粵／中文 0%；中英夾雜真人 podcast 107 片 0 片；英文 196 片全部仍是英文。另外**日文 52／52 片、韓文 95／104 片被 needs_zh_retry 改用 zh 重解**。
   - 根因（都有輸出證據；HailoRT Speech2Text 不回傳偵測語言、沒有機率、沒有 prompt／溫度可調）：
     (1) needs_zh_retry：自動偵測輸出含假名／諺文就一律改用 zh 重解 → 真正的日／韓文變成亂碼中文，常夾英文翻譯
         （ja「…上流で雨が降り続いていると…」→「至於上流, 雨 will continue to increase the risk of the rebellion.」；ko「호주로 대행사를…」→「從 Australia, 用 the Australian travel agency…」）。
         中文 7 份共 854 片，自動偵測判成日／韓文 0 片（這條規則在中文從沒觸發過）。
     (2) 印尼／韓／德的英文：指定正確語言重解（res_fnative.jsonl）與自動偵測**一字不差**（印尼 95／101、德 103／103；韓那 3 片英文指定 ko 仍是同一句英文）
         → 自動偵測其實判對了，是 Whisper-Small（Hailo HEF）在正確語言 token 下自己寫成英文。換 repetition_penalty 1.0／1.3 只救回 6／5 片、切兩半 8／48 片（drift.jsonl）→ 沒有可靠修法。
         德文那支（DLF Nova）指定 de 仍輸出英文，推測音檔本身有英文對話。外國口音中文的英文 SenseVoice 判為英文語音 29／30 片 → 是真的英文。
     (3) 台語的英文是偵測錯（指定 zh 重解 4／4 變中文），但「英文輸出 → 用主要語言 zh 重解」會傷真英文：外國口音中文裡 12 片真英文被改成中文翻譯／亂碼
         （「Excuse me, do you guys speak English?」→「对不起请问问…」）；英文語音指定 zh 有 48／196 片變中文、en_short 一片變「2020 人」 → **不做**。
   - 731876e fix(whisper)：記住這場會議主要語言（hailo_whisper/engine.py text_language()＋LanguageMemory：最近 8 片自動偵測輸出，六成以上且至少 3 片；5 分鐘沒新片就忘記），
     輸出日／韓文時只有主要語言是中文（或還看不出來）才改用 zh 重解。英文輸出一律不重解（照舊）。
     離線新舊碼實跑 A/B（res_new.jsonl，同一份音檔）：日文 52 片 zh 重解 52 → 3、輸出是日文 6 → 49；韓文 104 片重解 95 → 2、輸出是韓文 0 → 92、英文 7 → 4；
     中文 171、英文 85、粵語 79、台語 106 片**一字不差**。pytest（Windows）722 passed、3 failed（stt_worker／npu_share 的 Windows socket，改前也失敗）。
   - 18:23 部署 70cbe6e 到 .228（備份 .deploy_backup/20261117_182256）。
   - GS3 喇叭外語聲學（即時稿 Whisper，8 分：ja／ko／id／nan／vi／de／yue／ja 各 1 分；foreign/acoustic/）：
     舊碼（20261117_181309_old9c5b）第 1 段日文 9 片、韓文 5 片全部變亂碼中文（「地，地，地…」「前日日日日…」）；
     新碼（20261117_182324_new70cb）日文 7／9 片、韓文 4／5 片是原語言；其他段兩版相同類型。
   - 已知限制（沒改）：
     - 印尼／韓／德等語言偶爾整片寫成英文：Whisper-Small 模型本身（正確語言下也一樣），Hailo API 沒有可調的地方。
     - 日／韓文會議開頭約 3 片（主要語言還看不出來）仍照舊改用 zh；會議中途從中文換成日／韓文約 5–6 片（約 40 s）才跟上。
     - 中文會議裡只講一兩句的日／韓文仍會被改用中文重解（和 158a729 SenseVoice 同一取捨）。
     - SenseVoice（預設即時稿與高精度稿）只支援中／英／日／韓／粵；德／西／法／印尼／越／泰語音 SenseVoice 輸出近似英文的亂碼（語言判 en 或 yue）——模型不支援，另外處理。
   - 測試時我造成的環境問題（已復原、已記教訓）：14:48 服務 NpuShare 群組重置時我在服務外的量測行程正開著 Speech2Text → hailo-ollama
     「Failed to create LLM … HAILO_SHUTDOWN_EVENT_SIGNALED」後一直「LLM not loaded」；19:13 我又在 stt_worker 開著時單獨 restart hailo-ollama → 「Failed to create VDevice」。
     第 1、2 次 Whisper 30 分（18:32、19:13）因此紀要退到 CPU、errors 13 → 作廢。19:28 依 reset_group 的順序（先停 pi5-dispatcher-api → restart hailo-ollama → 起服務）復原。
     之後離線 NPU 量測只在服務閒置時跑、量完立即結束；不要單獨手動重啟 hailo-ollama。
   - GS3 30 分回歸（70cbe6e）：
     - 即時稿 Whisper（20261117_192905_30min）suite FAIL 1 項 swap_growth 500 MB（≤ 64）；其餘全過：cer_num 0.1366、fact 0.9551、recap 0.6667（漏 T1／T82 負責人）、
       topic 1.0、紀要 64.3 s、errors 0、RAM 3,557 MB、66.1 °C；逐字稿 0 個假名／諺文（新規則沒有作用到任何一片）。swap 在錄音結束那一刻 392 → 789 MB（RAM 可用仍 4.5 GB），
       當時高精度稿整段重新辨識 242 片＋紀要兩路同時。
     - 預設 SenseVoice（20261117_200449_30min）suite PASS：cer_num 0.0183、fact 0.9645、recap 1.0、topic 1.0、紀要 57.6 s、errors 0、RAM 3,594 MB、swap +28、67.2 °C。
     - swap 那一項的對照：暫時回滾舊碼 9c5b338 跑同一測試（即時稿 Whisper，20261117_203750_30min）**也 FAIL 同一項** swap_growth 97 MB，其餘全過
       （cer_num 0.135、fact 0.9362、recap 1.0、紀要 57.1 s、errors 0、RAM 3,726 MB）；部署回 70cbe6e 再跑一次（20261117_211244_30min）swap_growth 174 MB、其餘全過
       （cer_num 0.1437、fact 0.9409、recap 1.0、紀要 59.8 s、errors 0、RAM 3,692 MB）。三場 swap 都是錄音結束那一刻增加（RAM 可用仍 4.5–5.2 GB）、增量 97／174／500 MB 波動大
       → 是「即時稿選 Whisper」本來就有的（高精度稿沒有即時 SenseVoice 可沿用，要整段重新辨識約 245 片，和紀要兩路同時擠在一起），不是這次修改造成；
       70cbe6e 在中文會議裡沒有作用到任何一片（三場逐字稿都沒有假名／諺文）。swap 這項沒改，列入待辦（即時稿 Whisper 時可考慮高精度稿等紀要做完再跑）。
   - 21:47 .228 停在 70cbe6e、即時稿設定已切回 sensevoice。
50. 11-18 交辦：預設即時稿／高精度稿 SenseVoice 遇到不支援的語言（德／西／法／印尼／越／泰）輸出近似英文亂碼——用真實外語自測改到最佳。
   測資同 #49（.cc_scratch/foreign_audio，44 段×3 分）＋對照（meeting_5min、en_short／en_long、英文 YouTube 4 段、真人中英 podcast 4 段、GS3 30 分／podcast／藍牙 30 分 中文 683 片），
   同一份切片的 SenseVoice（sv_all.jsonl，2,202 片，tools/sv_lang_survey.py）與 #49 的 Hailo Whisper 輸出（res_base9c5b／res_base2／res_new）。
   - 現況（9c5b338／70cbe6e）：SenseVoice 語言標記 de 102／103、es 93／105、fr 96／102、id 78／101 標 en；th yue 62、en 26、zh 17；vi yue 65、en 12。
     輸出是近似英文的亂碼（德「Then I' here, Limo on Alice Muley here.」、法「Allaform negative Lu.」）或亂碼粵語字。
     對照：中文 854 片標 zh（en 2 片）、真人中英 podcast 107 片全 zh、英文 196 片全 en、粵 79 全 yue、日／韓全 ja／ko → **語言標記本身分不出來**；
     情緒 EMO_UNKNOWN 在真英文也 84／85 → 也不能用。sherpa-onnx 沒有信心分數（refine_transcript 11-14 註記：ys_log_probs 是空的）。
   - 根因：SenseVoiceSmall 只訓練了中／英／粵／日／韓，其他語言被硬套成最接近的語言 token（模型本身，不是設定）。
   - 能用的訊號（有數據）：Hailo Whisper 同一片會寫原語言（de／es／fr 拉丁字母 96–105 片、th 泰文 104／107、vi 帶聲調拉丁 74／83）。
     SenseVoice 標 en 時，Whisper 的英文單字有幾成出現在 SenseVoice 輸出裡：英文 196 片 q10 0.90、中位 1.0；外國口音中文 q10 0.62；德／西／法／印尼 q90 ≤ 0.12（中位 0）。
     但單片會誤傷：台語 nan 有 5／106 片 Whisper 冒泰文、韓文 3 片拉丁亂碼 → 要會議層級多數決。
   - c4bddc3 feat(asr)：code_dispatcher/sv_lang_guard.py
     - 比對時機：SenseVoice 標 en／yue 的片，或這場已判定外語時的每一片；最近 8 片都判「支援」時每 4 片才比對一次。Whisper 只走 NPU（stt_worker），NPU 不能用就照用 SenseVoice，不退 CPU。
     - 判外語：Whisper 寫泰文；或寫拉丁字母而 SenseVoice 寫中文字；或 SenseVoice 標 en 但 Whisper 單字不到三成出現在 SenseVoice 輸出（五成以上判支援）。
     - 即時稿：最近 8 片六成以上、至少 3 片判外語（沿用 hailo_whisper.engine.LanguageMemory）時，判外語的片顯示 Whisper 文字；live_asr.json 存 wtext。
     - 高精度稿（refine_transcript.apply_whisper_choices）：前後各 4 片有判斷的片六成以上、至少 3 片判外語才換；SenseVoice 輸出被當底噪丟掉的片也補回；字的時間平均分在 SenseVoice 字的範圍。
     - PI5_SV_FOREIGN_GUARD=0 關閉。pytest（Windows）731 passed、3 failed（stt_worker／npu_share Windows socket，改前也失敗）；新增 tests/test_sv_lang_guard.py 9 項。
   - 離線模擬（tools/sv_lang_survey.py sim，同一份資料）：即時稿改用 Whisper 的片 de 94／103、es 93／105、fr 90／102、id 80／101、th 96／107、vi 70／83；
     高精度稿 de 102、es 101、fr 98、id 88、th 104、vi 76。對照組 zh 854、zh_en 107、en 85＋英文 YouTube 111、yue 79、ja 52、ko 104、nan 106、外國口音中文 103 **0 片被換**；
     中文 854 片只需比對 2 片。
   - .228 高精度稿離線重放（.cc_scratch/sv_lang/replay_refine.py，同一份音檔新舊碼跑 refine_transcript.transcribe）：en_long、meeting_5min、粵、韓、台語、外國口音中文**輸出一字不差**；
     德／西／法／印尼／泰／越由亂碼變原語言（法「Allaform | negative | Lu.」→「à la forme négative, on utilise ne pas」；印尼「Pugian forensic Pla lakuan…」→「…sehingga tidak perlu pengujian forensik baru…」）。
   - 09:56 部署 c4bddc3 到 .228（備份 .deploy_backup/20261118_095612）。
   - GS3 喇叭聲學新舊對比（sv_mix9：de 90 s＋es／fr／th／vi／id／中文 meeting_5min／英文 en_short／粵各 60 s，即時稿 SenseVoice；foreign/acoustic_sv/）：
     即時稿改用 Whisper 的片 舊（20261118_094451_old70cb）0 → 新（20261118_095636_newc4bd）de 11／13、es 8／8、fr 8／8、th 7／7、vi 7／8、id 7／9；
     中文 7、英文 8、粵 8 片 0 片被換。高精度稿德文段由「If you have take a up click on some request…」變成「Also, wir wollen eine vernünftige soziale Versorgung…」。
   - GS3 30 分回歸（預設 SenseVoice，acoustic_gs3/20261118_101259_30min）suite **PASS**（20 項全過）：cer_num 0.0167、fact 0.9622、recap 1.0、topic 1.0、紀要 63.3 s、errors 0、
     RAM 峰值 3,750 MB、swap +0、65.5 °C、stt_sv_ratio 1.0、首片推論時差 0.4 s；247 片只比對 1 片（標 yue 的中文句，Whisper 寫中文 → 照用 SenseVoice）。
     對照 70cbe6e（11-17 20:04）0.0183／0.9645／1.0／1.0／57.6 s／3,594 MB／+28。
   - 英文 en_long 回歸（20261118_104838_en_c4bd）suite PASS：cer 0.0684、fact 1.0、recap 1.0、topic 1.0、紀要 80.3 s、errors 0；45 片比對 17 片、0 片被換（逐字稿就是 SenseVoice 原輸出；
     9c5b338 那次 cer 0.0616 是聲學錄音的差異）。
   - 已知限制（沒改）：
     - 每場第一次比對要在 stt_worker 載入 Whisper：外語聲學那場首片推論時差 0.4 → 8.0 s（之後跟得上，stt_audio_delay 0.6 s）；中文會議很少比對（30 分 1 片）。
     - 即時稿每場外語開頭約 2 片（多數決還不夠）仍是 SenseVoice 亂碼；高精度稿會補回。
     - Whisper-Small 本身的品質：印尼語常寫成英文翻譯（聲學那場 id 2／9 片）、泰文錯字多；仍比 SenseVoice 亂碼好。
     - 網頁選「即時稿 Whisper」時，高精度稿仍整段用 SenseVoice 重新辨識（沒有 SenseVoice 即時結果可比對）→ 外語高精度稿仍是亂碼。
     - 紀要整理（qwen3:1.7b）對德／西／法等外語逐字稿的品質沒有量測。
51. 11-18 交辦（任務 1）：網頁選「即時稿 Whisper」時，外語（德／西／法／印尼／越／泰）的高精度稿仍是 SenseVoice 亂碼。
   - 根因（讀碼＋實測）：meeting_minutes 只在有 src=sv 切片時才存 live_asr.json；即時稿 Whisper 的場次沒有 SenseVoice 切片 → 不存 →
     refine 整段 SenseVoice 重新辨識（live_slices=None）→ apply_whisper_choices 不會執行。
     舊碼實測（c4bddc3、即時稿 Whisper、GS3 喇叭 sv_mix9，foreign/acoustic_sv/20261118_113952_oldc4bd_wh）：refine 沿用 0／重解 79 片，
     德／西／法／泰／越／印尼段全是亂碼（「Also. On some made up house under before…」）。
   - 9edff6c fix(refine)：Whisper 即時稿每片記 wtext，錄音結束存 <stem>.live_whisper.json（位置＋Whisper 文字；PI5_REFINE_LIVE_WHISPER_FILE 可指定）。
     refine_transcript.apply_whisper_live：高精度稿照舊用 pause_slices 整段 SenseVoice 辨識（**中文等輸出路徑完全不動**），
     每片即時切片依時間對到同時段的 SenseVoice 輸出（語言標記取重疊最長的片、文字取時間落在範圍內的字），照即時稿 ForeignLangGuard 的比對時機
     （標 en／yue 或已判外語；遺忘時間用錄音時間）留下 Whisper 文字，再用 refine_whisper_choices（前後各 4 片、六成以上、至少 3 片）決定換哪些片；
     要換的片把範圍內的 SenseVoice 字換成 Whisper 文字（字的時間平均分在被換掉的字的範圍）。沒有要換的片原樣回傳。
     pytest（Windows）733 passed、3 failed（stt_worker／npu_share Windows socket，改前也失敗）；新增 2 項。
   - 離線模擬（同一份 2,202 片，.cc_scratch/foreign_next/sim_wlive.py）：改用 Whisper de 102／103、es 96／105、fr 95／102、id 81／101、th 103／107、vi 76／83；
     zh 854、zh_en 107、en 85、yue 79、ja 52、ko 104、nan 106、外國口音中文 103 片 **0 片被換**（SenseVoice 模式 #50 是 de 102、es 101、fr 98、id 88、th 104、vi 76）。
   - .228 離線重放（replay_wlive.json，同一份音檔 refine_transcript.transcribe，舊＝沒有 Whisper 文字／新 aligned＝即時切點同高精度稿／新 shift＝即時切點後移 1.5 s）：
     en_long、zh meeting_5min、yue、外國口音中文、台語、韓 6 份**一字不差**（aligned、shift 都是）；德 ×2、西、法、印尼、泰、越由亂碼變原語言
     （法「Allaform | negative | Lu」→「…à la forme…」；越「冇合講咧嗯…」→「Đừng bỏ học con á…」）。
   - 12:08 部署 9edff6c 到 .228（備份 .deploy_backup/20261118_120802）。
     新碼實測（即時稿 Whisper、GS3 sv_mix9，acoustic_sv/20261118_120831_new9edf_wh）：存 live_whisper.json 79／80 片；高精度稿德／西／法／泰／越／印尼段是原語言
     （德「Must rechnen, sie kriegen mich bald Neuwahlen…」、西「…en lo que se hace en España…」）。同一份錄音離線重放有／沒有 Whisper 文字：
     中文／英文／粵語段（393 s 起）53 句一字不差，外語段 67 → 105 句。
   - GS3 30 分回歸（預設 SenseVoice，acoustic_gs3/20261118_123214_30min）suite **PASS 20／20**：cer_num 0.0176、fact 0.9645、recap 1.0、topic 1.0、紀要 65.8 s、
     errors 0、RAM 峰值 3,612 MB、swap +7、63.9 °C、stt_sv 253／253、高精度稿沿用 253 片、4 人（c4bddc3：0.0167／0.9622／1.0／1.0／63.3 s／3,750 MB／+0）。
   - #49 的 swap 待辦查證：Whisper 30 分（20261117_192905）swap 392 → 789 MB 發生在 1797–1803 s（錄音結束、紀要剛開始），高精度稿 1855.7 s 才開始
     （紀要 1855.3 s 做完之後；紀要兩路同時會用 CPU 時本來就等紀要做完）→「等紀要做完再跑高精度稿」已經是現況，swap 不是高精度稿造成，這條建議不適用。
     成因推測是紀要開始時 CPU Ollama 那一路載入模型（未驗證），沒改。
   - 限制：Whisper 即時稿被 -55 dBFS／Silero 擋掉的片沒有 Whisper 文字，照用 SenseVoice；外語段說話人數偏多（sv_mix9 19 人，混合測資本來就不準）。
   - .229：使用者 11-18 要求更新給別人測，主 session 14:03 把 b2994ba（含本項 9edff6c）部署到 .229（沒用 LN_DEPLOY_FORCE、部署前 state=idle、備份 .deploy_backup/20261118_140323；
     /health 正常，degraded 只是 redis 沒連上，部署前就這樣；即時稿設定原本是 whisper，沒改）。我這邊仍只用 .228。
52. 11-18 交辦（任務 2）：外語會議的紀要品質（從沒量過）。
   - 量測：數位直送（null sink，不出聲）外語 6 分 e2e ×8（de／es／fr／id／vi／th／ja／ko，各取同一支 YouTube 的 _0＋_1 兩段，即時稿 SenseVoice＋c4bddc3 外語改 Whisper；
     foreign/minutes/20261118_130630_base9edf，本機 .cc_scratch/foreign_next/mins_base/），掃描工具 .cc_scratch/foreign_next/mins_scan.py（文字組成、detect_language、條目、照抄範例、數字／大寫專有名詞是否出自逐字稿）。
   - 基準（9edff6c）：
     - detect_language：de／es／fr／id／vi → en（拉丁字母、沒有中文字）；th（95% 泰文）也判 en（泰文不算中文字、拉丁字母 ≥ 20）；ja（有漢字）、ko（諺文、拉丁 < 20）→ zh。
     - de／es／fr／id（en、超過 4,000 字走分段）：**錄音中預先整理固定用中文提示詞**（map_user_prompt(piece, idx, 0) 沒帶 lang、stream_map_notes 預設 zh、中文 1,000 字切段），
       錄音後 en 照樣沿用 → 摘要中英混雜（中文字比例 0.23／0.32／0.42／0.25）。英文提示詞那段 16 條有 12 條照抄佔位字「- Topic name: Social Policy」。
       更正：我在 PROGRESS 與 93f7377 commit 訊息寫「法文中文重點捏造 105,000／45,000 公頃」是錯的——逐字稿有「105 000 hectares… 45 000」（掃描沒把空白千分位當同一數字），
       錯的是對應的事（寫成「水壩面積」）；德文「藍色毛衣、黃色星星」也出自逐字稿。中文提示詞的預先整理重點其實有內容，問題是語言跟紀要不同。
     - vi（en、單次）：整份照範本編（「Meeting held on 2023-05-15」「Attendees: A, B, C, D, E」「Key numbers: 3000 units…」，7 條數字逐字稿沒有）。
     - th：Whisper 泰文本身多為亂碼，紀要也是亂碼＋重複（原文 30 次「3 2 000 บาท」，後處理去重）。
     - ja（zh、單次）：中文紀要內容出自逐字稿（初任給 19–27 萬円），待辦／決議是編的（「日本生活成本高，需改善」）。ko（zh、分段）：「韓國語程」重複、照抄範例殘留「：，不涉及」、編人名。
   - 93f7377 fix(minutes)：錄音中預先整理依 detect_language(目前逐字稿) 決定提示詞、切段（en 3,200 字）與每條長度，語言以第一段為準、之後變了就停；錄音後只在語言相同時沿用。
     中文會議的參數與原本完全相同。「Topic name」加進 MAP_EXAMPLE_LABELS（逐字稿沒講過就拿掉標籤；「Topic name: Training」這種照範例的整條拿掉）。
   - e1a1809：拿掉只剩「Decided／Agreed」的條目（「- Topic name: Decided」→「- Decided」被放進決議段；93f7377 實測 de、id 各 1 次）。
   - 864f8e9：拿掉英文紀要／逐段重點裡編的會議資訊行（Meeting held on／Attendees／Duration／Key Participants／Date: …；提示詞本來就要求不寫）。
   - 不變差的證據：.228 存檔 640 份中文／英文紀要（非外語）＋471 段逐段重點，e1a1809／864f8e9／Topic name 套用前後**一字不差**；pytest（Windows）736 passed、3 failed（既有 Windows socket）。
   - 英文長會議（真正會受 93f7377 影響的情境；en_long 3,900 字以下走單次、以前的英文 e2e 都沒走到分段）：離線 A/B（exp_enpremap.py，en_short＋en_long GS3 實錄逐字稿接起來 5,361 字，
     重現舊／新兩種預先整理後跑錄音後整理，各 2 次，Hailo）：舊 premap 4 段 121–131 s、紀要中文字 79–80（「- S課程 9月2日 30席 22人報名」「安全培訓：- 8 個警示燈」）→
     新 1 段 30–31 s、0 個中文字，條目完整（Training／Safety／Firmware／Supplier／Data migration），en_long fixture recap 1.0／topic 1.0 兩邊相同。外語 de／es／fr／id 中文字 33–79 → 1–2（「無」佔位）。
   - 修正後外語 e2e（93f7377，foreign/minutes/20261118_140553_new93f7，mins_new/）：de／es／fr／id 摘要中文字比例 → 0；但英文分段提示詞對外語多半只寫議題名稱（「- Social policy」），
     細節比中文提示詞少（取捨：語言一致、英文長會議明確變好）。vi 仍整份編（864f8e9 拿掉其中會議資訊行 2–3 行，其餘編的條目仍在）。ko 仍是亂碼。
   - 試過、不採用（都有數據）：
     - 單次紀要英文提示詞加「逐字稿可能不是英文、不准編日期數字人名」（exp_fsum.py，6 語 ×3 次）：泰文 3／3 次 Hailo 直接斷線沒有紀要（prompt 變長，推測超過 context）、法文 3／3 次寫到 token 上限（110 vs 64 s）、
       越南仍編日期（數字不在逐字稿 10 → 6 行）。
     - 外語一律用中文整套流程（exp_flang.py，6 語 ×2 次）：內容條目較多、越／泰編日期較少，但慢 5–7 倍（6 分 150–180 s vs 25–33 s）、夾逐字稿原句備援、越南抄範例「訂單處理與客戶需求分析」、
       泰文編人名「張志宏」「李明」→ 沒有一邊「變好且不變差」，detect_language 不改。外語要不要一律出中文紀要是產品決定，留給使用者。
   - 限制：qwen3:1.7b 看不懂越南／泰／韓文逐字稿時會照範本編；泰文即時稿本身品質差；外語紀要細節少。沒有標準答案，不再收緊規則。
   - 部署與回歸：16:53 部署 864f8e9 到 .228（備份 .deploy_backup/20261118_165329）。GS3 30 分（SenseVoice，acoustic_gs3/20261118_165400_30min）suite **PASS 20／20**：
     cer_num 0.0171、fact 0.9598、recap 1.0、topic 1.0、紀要 80.8 s、errors 0、RAM 峰值 3,658 MB、swap +47、65.0 °C；中文預先整理 4 段切點與 9edff6c 那場相同（3,972／3,975 字）。
     英文 en_long（GS3，acoustic_gs3/20261118_172939_en_864f）suite **PASS 20／20**：cer 0.0662、fact 0.9667、recap 1.0、topic 1.0、紀要 82.1 s、errors 0（c4bddc3：0.0684／1.0／1.0／1.0／80.3 s）。
     外語 e2e（864f8e9，foreign/minutes/20261118_173939_new864f，mins_864f/）：vi 紀要不再有編的日期／出席者／時長（數字不在逐字稿 7 → 0 行；剩「Topic: Personal Reflection and Academic Journey」
     與逐字稿主題相符、待辦負責人「A」仍是編的）；de 決議不再有「- Decided」（剩 3 條議題名稱）；id 摘要 3 條出自逐字稿（Forensik test、Jokowi）。
   - 18:03 .228 停在 864f8e9、即時稿設定 sensevoice、state done。
53. 11-18 傍晚～晚上（使用者去運動、明早回來；不要問、自測改到 DONE）：即時稿 Whisper 模式 GS3 30 分 swap_growth 超標（#49、#51 新舊碼都出現）。
   背景 agent 查了 4 輪都被執行環境強制交回（它會自己恢復，18:47 還自行重啟 api 開 r2）→ 18:50 停掉 agent，改由主 session 直接做。
   已確認：suite 的 swap_growth = 整場 mon 取樣 swap 用量最大值減第一筆（tools/e2e/e2e.py:105，SwapTotal−SwapFree）；.228 的 swap 是 zram（/dev/zram0 2 GB、zstd），不寫 SD；
   swappiness 60、MGLRU 開、核心沒有 PSI。CPU Ollama 0.40.4 載入不用 mmap（journal「disabling mmap … reason=cpu」、CPU_REPACK 1,834 MiB）→ 每次紀要 CPU 那一路（keep_alive 0）複製約 1.9 GB 匿名記憶體。
   864f8e9 重測（被動記錄 memrec，每 2 s 讀 /proc）：
   - r1（acoustic_gs3/20261118_181039_30min，api 重啟後 77 分開跑）suite PASS 20/20：swap_growth 0、cer_num 0.1398、fact 0.9291、recap 0.8333、紀要 73.5 s；載入約 20 s、pgscan_anon 0、pswpout 0。
   - r2（20261118_184817_30min，18:47 重啟 api 後立刻開跑）suite PASS 20/20：swap_growth 10（zram 實存 3 MB）、cer_num 0.1348、fact 0.9362、recap 0.6667（≥ 門檻）、紀要 60.6 s、RAM 峰值 4,042 MB、67.8 °C；
     錄音結束 t≈1799–1811 s 匿名 +1.75 GB、只有 t=1811 一筆 pswpout 604 頁。
   - 離線 loadtest（閒置、swappiness 60、清空 swap、模型檔先進 page cache）：載入 7.4 s、swap 0→0 →「載入太快來不及回收」單獨不會造成換出，原假設不成立。
   結論：864f8e9 上 2 場（含「重啟後立刻跑」）都沒重現，不改程式、不改 swappiness（沒有可驗證的好處）。11-17 超標的 4 場（65／500／97／174）當時都有異常操作：
   65 那場 Hailo LLM 壞掉、紀要全走 CPU；500 那場緊接在手動停 api → restart hailo-ollama → 起 api 之後；97 那場緊接在回滾 9c5b338 之後（20:37 回滾、20:38 開跑），174 那場依 agent 對歷史場次的整理也在服務重啟後 10 分內開跑（與 r2 同樣是重啟後立刻跑卻沒重現 → 差別推測是 hailo-ollama 也重新載入，未驗證）。
   → 記為觀察：「hailo-ollama／服務剛重新載入後馬上開會，即時稿 Whisper 時可能多吃 zram swap（數十～數百 MB，zram 不傷 SD）」。工具在 .cc_scratch/wh_swap/（memrec.py、an3.py、loadtest.sh）。
54. 11-18 晚上（loop，使用者去運動）：864f8e9 回歸補跑＋兩個修改。
   864f8e9 回歸：藍牙 30 分（bt_ab/20261118_1938_30min_864f）suite FAIL 1/20 swap_growth 79（開跑時 swap 只有 10 MB，前 4 場 285–321 MB 開跑、增量 0–26；
   推測是傍晚 loadtest 清空 zram 後冷頁重新換出，未驗證），其餘 arrival 100、dropout 0、cer_num 0.0326、facts 0.9598、recap 1.0、紀要 80.2 s、5 人
   （9c5b 3 人＝兩人合成一大群；864f 5 人＝那兩人分開＋52 s 小群；分說話人程式沒改 → 同 #47 已知限制）。
   podcast 30 分（real/20261118_2016_tpod30）2 人、RAM 4,058、swap +0，stt_tail 1.4 s，但紀要 74.1 s（前 10 場 46.7–64.2 s）。en_short（ens_864f）PASS：cer 0.0332、紀要 48.6 s。
   (1) 紀要慢的原因（journal）：錄音後剩 2 段，Hailo 段 9 18.7 s，CPU 拿段 10 做 55 s 沒寫出重點 → 交回 Hailo 再 18 s。
       journal 11-16～18 的 36 場兩路整理：CPU 一段 45–116 s（中位 59）、Hailo 10–53 s（中位 35）；只給 Hailo 的推估 21 場較慢、15 場較快 → 不能直接不給 CPU。
       → 1c0ac78：Hailo 沒有新段可拿、CPU 還在做某段時，Hailo 也做同一段（每段最多一次），先寫出重點的用、另一路取消；兩路都沒寫出就交回待辦。
   (2) 下面 1c0ac78 那場 podcast stt_tail 6.4 s（前 12 場 0.9–1.6 s）的原因（journal 21:56:27–34）：最後一片底噪「.」標 <|en|> → sv_lang_guard 送 Whisper 比對 → stt_worker 這時才載入 Whisper 5.2 s。
       11-18 外語資料（sv_all 2,202 片）底噪片有 36 片（只有標點）Whisper 判外語 → 不能一律跳過底噪片。
       → aae60ea：錄音結束後的尾端切片、這場還不是外語會議時不比對（外語會議照舊；高精度稿用前後各 4 片）。
   pytest（Windows）740 passed（3 個既有 Windows socket 失敗）。驗證：
   - podcast 30 分（1c0ac78，real/20261118_2126_tpod30）：段 10 Hailo 21.9 s 先寫完、CPU 收工 → 整理 40.2 s、紀要 46.6 s、RAM 3,981、swap max 37、2 人
     這場 stt_tail 6.4 s → 見 (2)，aae60ea 之後的尾端看下面藍牙那場。
   - GS3 30 分（1c0ac78，acoustic_gs3/20261118_221539_30min）suite PASS 20/20：cer_num 0.0164、fact 0.9669、recap 1.0、topic 1.0、紀要 68.0 s（歷次 59–79）、
     stt_tail 0.7、RAM 3,999、swap +0；這場 CPU 65.9 s 先寫完、Hailo 那份 25.9 s 時取消（跟原本一樣）。
   - 藍牙 30 分（aae60ea，bt_ab/20261118_2256_30min_aae6）suite PASS 20/20：arrival 100、dropout 0、cer_num 0.0276、facts 0.9645、recap 1.0、
     紀要 50.4 s（段 6 Hailo 25.5 s 先寫完、CPU 收工；864f 那場 80.2 s）、stt_tail 1.2、RAM 4,059、swap 34→+0、65.5 °C、4 人。
55. 11-19 凌晨（loop）：長會議回歸＋結尾總結待辦修正。
   外語混合 sv_mix9（aae60ea，foreign/acoustic_sv/20261118_233657_newaae6）vs c4bd（ana_acou.py 重算）：外語改 Whisper 49/54 vs 48/53；zh／en／yue 0 被換；尾端 0.8 vs 1.0 s → 沒變差。
   GS3 240 分（aae60ea，acoustic_gs3/20261118_235709_240min）suite FAIL 1/20：swap_growth 177（≤64）；cer_num 0.018、fact 0.9798、recap 1.0、topic 1.0、紀要 76.1 s（52fd 94.3 s；
   最後一段 Hailo 先寫完）、stt_tail 2.7、RAM 4,319、66.7 °C；高精度稿 670.8 s、4 人。swap 在錄音結束 CPU Ollama 載入時 33→168（可用 3.8 GB）。
   歷次 240 分 swap 開跑 241–482 MB 的 5 場 4 場增量 0；這次開跑 30 MB（11-18 傍晚 loadtest 清空 zram）。
   GS3 60 分（aae60ea，20261119_041606_60min）suite PASS 20/20：swap 開跑 156 MB、增量 0（支持「zram 被清空後第一次長會議才增量」的推測，未直接驗證）；
   cer_num 0.018、fact 0.9726、topic 1.0、紀要 73.3 s，但 recap 0.8333：漏 T170 林主任。
   原因：結尾總結「招募…待辦事項是楊工程師主持面試」「招募…待辦事項是林主任主持面試」，extract_todos 只依事項去重 → 林主任那列丟掉。
   → 0133af4：結尾總結（_long_todo_rows 最後一段）依（事項, 負責人）去重，各段筆記照舊只依事項。
     .228 存檔 117 份有逐段重點的 e2e 新舊重組（.cc_scratch/loop/todo_ab/ab.py）：2 份輸出不同（recap 0.8333→1.0、1.0→1.0），沒有變差、列數不變。pytest 741 passed。
   GS3 60 分（0133af4，20261119_054049_60min）suite PASS 20/20：recap 1.0（兩列主持面試都在）、cer_num 0.0199、fact 0.9749、topic 1.0、紀要 65.9 s、stt_tail 1.0、RAM 4,342、swap 101→+2。
   （待辦表另有「公安複訓｜太組長」——ASR 把蔡組長聽成太組長，跟「完成全員複訓｜蔡組長」事項不同沒去重；修改前就會這樣，沒動。）
   偵查但不改：錄音中每 10 s detect_language 整份即時稿（PC 240 分 7.9 萬字 13.7 ms）；分說話人已 4 執行緒。
56. 11-19 上午（loop＋使用者新需求）。
   (1) 英文逐段整理提示詞（b29a174）：外語／英文會議逐段重點常只剩議題名稱——原提示詞「each starting with "- Topic name:" (for example "- Training:"…)」
       被照填成「- Topic name: Social Policy」。.228 Hailo 離線 A/B（.cc_scratch/foreign_next/exp_mapen.py，de es fr id vi th 6 分＋en_long／en_short 實錄，各 2 次）：
       var（範例「30 seats on Sept 2, 22 signed up」）作廢——正好是 en_short 測資內容；var2「- <topic>: <…>」照抄佔位字 32／124 條；
       var3 只改格式句時另一句「"<Name> will <action> by <deadline>"」被照抄、en_long 負責人不見；採用 var4（兩句都不用角括號）：
       照抄佔位字 59→0；只剩議題名稱 de 1.00→0、es 0.50→0、fr 0.38→0、id 0.75→0.25、vi 1.00→0.50、en_long 0.17→0.25；
       事實 en_long 0.70/0.60→0.70/0.63、en_short 0.79→0.84；帶數字 54 條 2 條多寫年份（drop_unspoken_years 會拿掉）；泰文兩版都錯。
       e2e：en_long PASS（3,933 字走單次整理，沒用到逐段提示詞）；外語 6 分 de es fr id vi 最終紀要由議題名稱變成有內容的條目
       （de 8 條、es 8 條其中 4 條西文、fr 8 條、id 7 條；vi 編造數字 3→0，仍照範本寫 Topic／Discussion／Outcome）。
   (2) 82791e4：德文那份 4 條「- Kaffee-tee: Kaffee-tee.」（SenseVoice 亂碼片）→ compact_notes 冒號前後一樣只留一份；存檔 3,897 條只改這 4 條。
       GS3 30 分（82791e4，acoustic_gs3/20261119_104027_30min）PASS 20/20：cer_num 0.0171、fact 0.9622、recap 1.0、topic 1.0、紀要 71.2 s、swap +0；
       德文 e2e 重跑：「Kaffee-tee」不再重複（內容仍是亂碼片）。
   (3) 使用者 11:2x：同事反應網頁「Translate to Mandarin／English」只翻紀要 → 7e24f0c＋224eac6：完整逐字稿翻譯背景工作
       （transcript_translate.py、POST／GET /api/translate_transcript、網頁「連同完整逐字稿一起翻」預設勾選，紀要翻完接著翻逐字稿、逐段顯示）。
       逐行（高精度稿一行一位說話人）再依句末切 ≤140 字單位、每請求 ≤360 字編號「N| 原文」；對不上或翻英文還夾中文的單位單獨重翻；
       說話人標籤不送模型；已是目標語言的單位照抄；Hailo 與 CPU 兩路同時、依原順序組回；錄音開始兩路在段落之間停（CPU 預填期間每 0.5 s 檢查）。
       .228 實測（/home/pi/ln_e2e/tr_test）：GS3 30 分高精度稿 7,569 字 → 英文 18 段 831.7 s（第一段 80 s 出現）、246 行說話人全對、
       0 句保留原文、2 行夾簡體「组长」（→ 224eac6 重翻）；en_long 3,987 字 → 中文 13 段 180.6 s、13 行全對、沒有英文殘留，
       1 行把下一行開頭也翻進來（資訊重複、沒遺失，不處理）。速度受 Hailo 約 4.5 tok/s 限制：30 分會議中翻英約 14 分。
   網頁實測（Playwright，.228）：最後一場是德文 6 分，按 Translate to English → 「134 句原本就是 English 照抄」——in_target_language 只看「沒有中文字」。
   → 459bd6b：沒有中文字、沒有 ä é ñ ß 這類字母、英文功能詞比例 ≥ 0.5 才照抄（外語 6 分照抄單位 de 113→21、es 99→2、fr 86→6、vi 61→1、id 64→26；en_long 54/56 仍照抄）。
   重測：德文逐字稿翻成英文、逐段顯示（99 s 完成 7/16 段）。
   pytest（Windows）751 passed（3 個既有 Windows socket 失敗）。
57. 11-19 下午～晚上：網頁翻譯多國語言自測修正（使用者：「translate to english/chinese 有很多 bug，用多國語音測資自測改」）。
   測資：.cc_scratch/trtest/in（zh_gs3、en_long、en_short、de es fr id vi ja ko th 外語 6 分）；tr_suite.py 照網頁流程測紀要翻譯 22 項，
   tr_full.py 測完整逐字稿翻譯 7 項（各前 1,200 字）。
   base（5a69da9）：數字翻錯（中→英「200萬」→「200,000」、「40萬」→「40,000」；法→中「11 billion」→「十億」、「200 million」→「二百萬」；
   英→中「$800,000」→「八百萬美元」）、德文那份翻中文完全沒翻、外語會議（判成 en）按 Translate to English 網頁直接顯示原文、
   中→英夾中文字（「Complete全员」「Liu经理」）、人名丟（許經理→Executive Manager）。
   修正（commit 依序）：
   - a34d008：紀要翻譯改逐行（與逐字稿共用 _translate_flat）；數字保護（中→英先把 N萬／N億 換成阿拉伯數字、翻完比數值，不符重翻、仍不符保留原文）；
     英文判斷改良（精簡條目、外語功能詞、只有標點照抄、泰／假名／韓／俄不算英文）；網頁拿掉「語言相同直接顯示」捷徑、逾時 300 s。
   - 22600a5：翻成中文的譯文沒有中文字（≥4 個英文字母）就重翻。
   - f8de822：中文譯文的國字數字（「九月二日」「十輪」）換成阿拉伯數字再比；英→中「11 billion」→「110億」先換好再送模型。
   - a998dff：譯文的英文數字詞（one…ninety）也算數值。
   - b406183：西／法／德／印尼文大數單位、空格千分位、數值至少出現一次即可。
   - 77fc9bc：Hailo 兩次都沒翻好的句子，可以用 CPU 時換 CPU Ollama qwen2.5:3b 再試一次（v4「Complete全员 training」）。
   實測：base → v4（a998dff）紀要 22 項：數字錯 0（base 5 處）、en_short／fr／de 翻中文的漏翻都解決（de 剩 3 行是 SenseVoice 亂碼片，翻不出意思）、
   外語會議按 Translate to English 會翻夾雜的外語行；剩 zh_gs3 翻英 1 行夾「全员」→ 77fc9bc。
   完整逐字稿 full1（22600a5）：zh_gs3→en 418 s、en_long→zh 80 s、de→en 52 s、de→zh 56 s、es→en 60 s、ja→en 80 s、fr→zh 100 s（各 1,200 字），
   數值不符保留原文的單位 2／3／0／0／3／1／1 → 原因是國字數字、英文數字詞、西文 millones、法文空格千分位 → f8de822、a998dff、b406183。
   pytest（Windows）759 passed（3 個既有 Windows socket 失敗）。
   full2（77fc9bc）：zh_gs3→en 184.5 s、數值不符保留原文 0（full1 418 s／2）；en_long→zh 68.6 s、殘留英文 0、數值不符 1（full1 2／3）；de→en 48 s。
   - 61faa6a：外語會議錄音結束時，開頭判定成外語之前、比對過判外語但沒換的片段補換成 Whisper 文字再出紀要（sv_lang_guard.retro_foreign_segments；
     11-18 外語資料模擬每份約換 2 片、中文等 0 片）。今晚 night 步驟先部署並跑德文 6 分 e2e 驗證。
   - 48c8dc5：「百分之N」→「N%」、句點千分位「400.000」兩種讀法都收（full2 剩下的 en「6%」、es「400.000」）。
   紀要 22 項（檢查工具改成短英文行不誤判後重算，.cc_scratch/trtest/rescore.py）：沒翻成目標語言的行 base 25 → v2 19 → v3 14 → v4 11 → v5 7、
   數值不符的行 23 → 0（v2 起）；v5 剩 th 亂碼 4、vi 人名「Hà」1、zh→en 2（實際是正確英文）。完整逐字稿 full1 → full2：數值不符保留原文 10 → 3、zh→en 418 → 184 s。
   驗證 61faa6a：pre_seq 部署 48c8dc5 後德文 6 分 e2e log「外語會議：開頭 2 段改用 Whisper 的文字」，紀要開頭從「Kaffee-tee／Llaer of doesn't」
   變成「Limo and coffee ordered…」。18:00 使用者要求 .229 update → .229 部署 48c8dc5（備份 20261119_180040）。
   其他：.228 15:12 移機換房間、15:5x 上線（GS3／耳麥／Hailo 正常；新房間耳麥環境底噪 -40.5 dBFS、舊房間 -37.8）。
6. ✅ 錄音中預先整理（premap）：11-16 08:42 使用者確認開啟（#46）。
7. ✅ 即時預覽：中文句末全形標點後不補空白（併入第 2 項的 live_join_sep）。

   (4) 5a69da9：高精度逐字稿在跑時翻譯只用 Hailo（CPU 那一路 Ollama 實測約 360%）；實測翻譯中開始錄音 2 s 內 stopped、Ollama CPU 0%。
       GS3 30 中翻英重跑 821.6 s、夾中文仍 2/246 行（人名「蔡組長」）；提示詞加「人名寫拼音」A/B（exp_cjk）讓人名整個不見 → 不採用。
   (5) 藍牙 30 分（5a69da9）兩場 PASS 20/20 但 cer_num 0.0459／0.0589（前 0.0205–0.0347）：即時稿全 SenseVoice、arrival 100；錄音句間空檔 -31.6 vs 昨天 -36.4 dBFS，
       不放聲音的環境底噪 -37.8（安靜），使用者確認房間沒動 → 原因未明，晚上同條件重跑。
   (6) 使用者問 Hailo 兩個 Whisper（轉錄＋翻譯）即時：Speech2TextTask.TRANSLATE 只能出英文、RTF 0.34（同轉錄），GS3 16 片 3 片重複迴圈、數字錯（80萬→$80,000）→ 不建議；
       替代：SenseVoice 即時稿＋Hailo LLM 逐句翻譯（任意語言、慢 10–20 s），等使用者決定。
## 狀態：三項 DONE（2026-11-10 19:40）。後續改善：#2–#4 已完成；#1 改用 GS3（.228 USB 喇叭＋麥克風，白天可測）完成聲學實測 5／10 分（見「2026-11-11 GS3 接進系統…」）；#5 前半（會議完成後自動跑高精度逐字稿）11-11 夜依使用者「不要問、做到最佳」實作並部署（0d4202a）；後半（紀要改用高精度稿）11-11 21:33 實測紀要召回沒有變好（2 組變差），不採用。
## 2026-11-13 白天
- 10:20 使用者「你協助 update 最新的到 .229」：.229 回線（uptime 4 天 20 小時，不是關機，是 11-12 10:24 起網路連不上）。
  10:23 force 部署 226d4c2（程式同 192caec；LN_DEPLOY_FORCE=1，部署前 state=done、沒有錄音；備份 20261113_102353）；裝 cn2an 0.5.24；
  pypinyin／onnxruntime／tokenizers／opencc 都在、MacBERT 模型在；/health 正常、fix_engines default=llm、MacBERT 可用。
  冒煙測試（POST /api/polish fix MacBERT＋詞彙「韌體、楊工程師、劉課長」）：1.4 s，詞彙改 3 處（任體→韌體、羊→楊、科長→課長），標籤不變。
- 10:28 使用者要最新待辦、前 5 重要（依序）：
  1. 紀要品質：召回 0.67–1.0 不穩，漏人名與決議 → 會議詞彙錄音前就能填、紀要前先套到即時稿；每份重複 3 次比召回。
  2. 會後自動快修：高精度稿完成後自動跑 MacBERT＋詞彙（30 秒，60 分 LLM 要 53 分），網頁直接顯示；LLM 留手動。
  3. 真實會議驗證：目前數字都來自合成會議（偏樂觀），用真實錄音人工校對一段量實際改善與誤改。
  4. 查 .229 斷網 24 小時原因（沒關機），必要時加 Wi-Fi 自動重連。
  5. 藍牙即時稿錯字多（cer_num 0.18–0.20 vs USB 0.11–0.12）：會後預設看高精度稿；長期評估 USB 藍牙 dongle。
- 10:30–10:50 待辦 #2「會後自動快修」完成（f4ab061）：
  - 高精度逐字稿完成後自動跑 transcript_polish.quick_fix（polish_transcript 的 fix／csc＋會議詞彙，與 11-12 量測同一條路），
    transcript 換成修正稿、原稿在 transcript_raw；restore_layout 讓排版與原稿相同（一個說話人一行；polish_transcript 會把長行切開、段間空行）。
    沒裝 MacBERT／錄音開始／失敗：保留原稿，高精度逐字稿照常交出。PI5_REFINE_QUICK_FIX=0 關掉。
  - 會議詞彙存在盒子上：GET／POST /api/glossary（/dev/shm/localnote_state/glossary.txt，零磁碟寫入；>5000 字回 422）。
    網頁把詞彙欄移到「錄一段會議」卡片（會前就能填），輸入後 0.8 s 自動存到盒子；盒子是空的就把瀏覽器記的那份送上去。
  - 網頁高精度逐字稿逐字比對原稿，標出自動改過的字（滑過看原字）；進度多一段「修同音字」（權重 63／25／12）。
  - pytest：潤稿 51 passed；全部 643 passed（3 個既有 Windows 限定失敗；test_bt_link_stats 要 fcntl，Windows 收不進來）。
  - .228 部署（備份 20261113_104134）。實測：同一份藍牙 10 分錄音（m_1794503591）重跑高精度逐字稿＋詞彙 24 個：
    總 57.9 s（辨識 34.7、分說話人 15.1、快修約 6 s）；cer_num 0.0413 → 0.0337、事實 0.8786 → 0.9429、沒有新漏的事實，
    與 11-12 經 /api/polish 量的 MacBERT＋詞彙完全相同；75 行、標籤同序、原稿與 01:25 那次逐字相同。
    Playwright：詞彙欄在錄音卡片、顯示「已存到盒子，24 個詞」；高精度稿 14 處標色，狀態「已自動修同音字 14 處（…依會議詞彙 13 處）」。
  - 量測腳本（.cc_scratch/pe/pdc_gloss*.sh）改從 transcript_raw 起算。
  - .229：10:47 要部署 f4ab061 時又連不上（ping、22、8000 都不通，.228 的 ARP 也是 INCOMPLETE；10:23 還正常）。
- 11:21 使用者：「.229 已拿給別人測了」→ .229 在別人手上測試，**不部署、不碰**，等使用者說可以再更新（斷線不是故障，待辦 #4 取消）。
  使用者問 .228 上「換 SenseVoice／Whisper 的開關」：程式與文件都沒有即時稿 ASR 開關（錄音中固定 Hailo Whisper；錄音後自動跑 SenseVoice 高精度稿）；
  網頁上不用重開機就能換的是「修同音字」引擎（LLM／MacBERT，0fd0396）。已回覆並問要不要做即時稿 SenseVoice 選項（錄音中跑 CPU，與重點一衝突，只適合 USB 麥克風）。
- 11:31 使用者：「要做『錄音中也用 SenseVoice』」→ 4a462bc（細節見 commit）：網頁「📝 即時逐字稿：Hailo Whisper／SenseVoice」開關，
  /api/config/live_asr；sv_worker 子行程（CPU 2、3、nice 10、2 執行緒）；藍牙收音仍用 Whisper（PI5_LIVE_SV_ON_BT=1 才放行）。
  pytest 646 passed（新增 test_live_asr 3 項）。11:43 部署 .228（備份 20261113_114341；scp 原樣卡住，改 scp -C 55 s 傳完）。
  Pi 上直接測子行程：載入 1.8 s、RSS 364 MB、affinity 2,3、nice 10；8 秒切片 485–550 ms（RTF 約 0.065）。
  11:44 開跑 GS3 聲學 5 分 e2e（即時稿用 SenseVoice，live_sv_5min.log）。
  GS3 聲學 e2e（USB 收音，即時稿 SenseVoice；同一份測試會議，Whisper 是之前在同一房間錄的）：
  | 長度 | 即時稿引擎 | cer_num（紀要輸入，含 fix_meeting_terms） | 逐字稿事實 | 紀要召回 | 首段延遲／尾端等待 |
  |---|---|---|---|---|---|
  | 5 分 | Whisper（a5／a5b／11-12 11:10） | 0.1226／0.1634／0.1216 | 0.8955／0.8806／0.8507 | 1.0／1.0／1.0 | — |
  | 5 分 | **SenseVoice**（20261113_114440，m_1794541485） | **0.0306** | 0.9403 | 0.8333 | 0.5 s／1.2 s |
  | 10 分 | Whisper（a10／n10） | 0.1339／0.1093 | 0.871／0.8714 | 0.833／— | — |
  | 10 分 | **SenseVoice**（20261113_115525，m_1794542129） | **0.0161** | 0.9857 | 1.0 | 0.4 s／1.7 s |
  - 10 分即時稿原文（transcript_live，不含 tidy／fix_meeting_terms）cer_num 0.0307、事實 0.9214；fix_meeting_terms（測試會議用語規則）再降到 0.0161。
    即時 SenseVoice 原文比錄音後高精度稿原文還準（高精度稿 0.0524，快修後 0.0458）：推測是高精度稿依 VAD 切成短句再辨識，即時稿是 4–9.5 秒整段（未驗證）。
  - SenseVoice 切片：5 分 44 段、10 分 91 段，平均 417–435 ms、最長 613 ms，沒有失敗退回 Whisper；錄音 CPU 平均 5.9%（Whisper 約 3%）。
  - 5 分唯一失敗項 stt_npu_ratio 0.0（本來就不走 NPU）→ 384b578：e2e 另數 SenseVoice 段數（stt_sv_ratio）。10 分全部通過。
  - .228 的即時稿引擎目前留在 SenseVoice（給使用者測）。
- 待辦 #1 紀要實驗（exp_summary_gloss.py／run_sg.sh，紀要產生＋同一串後處理，獨立行程；詞彙 = POOL 人名／公司／產品 24 個）調參結果
  （紀要 recap_recall，每格 3 次）：
  | 資料 | 即時稿 | 即時稿＋詞彙（詞彙改幾處） | 快修後高精度稿 |
  |---|---|---|---|
  | 實錄 5 分 a5 | 1.0／1.0／1.0 | 1.0×3（2） | 1.0×3 |
  | 第二次錄 a5b | 1.0×3 | 1.0×3（3） | 0.833／1.0／1.0（漏 T13 目的地） |
  | 實錄 10 分 a10 | 0.833×3（每次漏 T1 韌體負責人） | **1.0×3**（7） | 1.0×3 |
  平均 0.944 → 1.0（即時稿＋詞彙）、0.981（高精度稿；要等高精度稿跑完才能出紀要，延遲大，不往下做）。
  依事先定的規則（調參平均變好、沒有一份變差）→ 即時稿＋詞彙進驗證：n10、n30 各 3 次（run_sg2.sh，sg2.log，11:44 開跑）。
  驗證（12:40 讀）：n10 即時稿 1.0×3 → ＋詞彙 1.0×3（詞彙改 5 處）；n30 0.833×3（每次漏 T42 供應商）→ **1.0×3**（改 17 處）；
  紀要耗時 77–80 s／195–218 s → 80 s／200–214 s，持平 → **採用**（33c673c）：
  - 新模組 meeting_glossary（存放、讀取、apply_to_text）；main.py 改用它。
  - meeting_minutes：錄音後整份套（fix_meeting_terms 之後，在執行緒跑）；錄音中預先整理只套當段（Pi 實測整份 60 分 12159 字要 317 ms、10 分 68 ms，
    不在錄音中每 10 秒重算；詞彙不改字數、切點在標點，分段套用與整份相同，單元測試涵蓋）；重新整理紀要也套（會後才填的詞彙用得上）。
  - pytest 649 passed（新增 test_meeting_glossary 2 項）。12:43 部署 .228（備份 20261113_124318），開跑 GS3 5 分 e2e（即時稿 SenseVoice＋紀要套詞彙，gl_sv_5min.log）。
  - 結果（20261113_124328_5min）：**全部通過**；紀要前「會議詞彙改 5 處」；cer_num 0.0215、逐字稿事實 0.9701、**紀要召回 1.0**（11:44 只用 SenseVoice 那次 0.8333）、
    紀要延遲 99.7 s（持平）、SenseVoice 43/43 段、錄音 CPU 5.7%。
- 下一步候選（自行做）：即時 SenseVoice 原文（cer_num 0.031）比錄音後高精度稿原文（0.052）準 → 查高精度稿的切句方式，看能不能用較長的段落辨識、再分說話人。
- 12:53–13:33 查完並改好（e19a919）：
  - 原因：切段，不是 Opus 壓縮。同一份 OGG 母帶只比辨識（exp_refine_seg.py）：VAD 句子（平均約 3 s）vs 跟即時稿一樣停頓處切 4–9.5 s，
    cer_num s10 0.0524 → 0.0302（＝即時稿原文 0.0307）、s5 0.0501 → 0.0409、a5 0.0572 → 0.0337、a5b 0.048 → 0.0388、a10 0.0463 → 0.0337、
    n10 0.0519 → 0.0342、n30 0.0504 → 0.0326。
  - 改法：VAD 只切句（分說話人照舊用 VAD 句子），辨識停頓處切 4–9.5 s 整段做，token 依起點時間分回所在句子（落在兩句之間歸較近的）。
    PI5_REFINE_ASR_SEGMENT=vad 切回舊法。單元測試 pause_slices、assign_tokens；pytest 651 passed。
  - 整條流程（含分說話人，exp_refine_full.py，fixture_shifted 用 shift_fixture.py 算，offset 約 1.6 s）：
    | 資料 | cer_num 舊 → 新 | 逐句歸屬正確率 | 說話人數 |
    |---|---|---|---|
    | a5／a5b／a10（調參） | 0.0572／0.048／0.0463 → 0.0337／0.0388／0.0342 | 100%（舊新都是） | 4 |
    | n5／n10（新錄） | 0.0541／0.0519 → 0.0439／0.0347 | 100% | 4 |
    | s5／s10（即時 SenseVoice 那兩場） | 0.0501／0.0524 → 0.0409／0.0302 | 100% | 4／**5**（s10 一句 1.31 s「主要是外殼刮傷，」自成一群） |
    逐段 token 接起來都等於文字（0 例外）。代價：辨識慢約 50%（5 分 18 → 28 s、10 分 35 → 53 s）。refine 進度權重改 71／20／9。
  - 13:32 部署 .228（備份 20261113_133211）。API 重跑 12:43 那份 5 分：40.2 s（辨識 27.9、分說話人 7.4），4 人，
    原稿 cer_num 0.0378 → 快修後 0.0266、事實 0.9701。
  - 已知小問題：s10 多出的單句說話人（剛好過 CLUSTER_MIN_LONGEST_S 1.25 s）。要改需重調分說話人參數，先記錄。
- 13:34–14:11 GS3 30 分 e2e（e19a919：即時稿 SenseVoice＋紀要套詞彙＋新高精度稿切段；20261113_133358_30min）：**全部通過**。
  | 30 分 GS3 | 即時稿 cer_num | 逐字稿事實 | 紀要召回 | 紀要延遲 | 錄音 CPU | RAM 峰值 |
  |---|---|---|---|---|---|---|
  | Whisper（11-11／11-11 夜／11-12 15:29） | —／—／0.1574 | 0.922／0.9267／0.9031 | 0.833／0.667／0.833 | 213／200／212 s | 2.5–2.8% | 1782–2021 MB |
  | **SenseVoice＋詞彙** | **0.0162** | **0.9622** | **1.0** | 249 s | 5.6% | 2189 MB |
  SenseVoice 251/251 段、尾端等待 4.5 s；紀要前會議詞彙改 21 處。紀要慢約 40 s（推測逐字稿字數較多：6027 字、8 段；未驗證）。
  錄音中預先整理（PI5_SUMMARY_PREMAP）預設是關的，這次本來就沒用到。
  高精度稿（新切段）：原稿 cer_num 0.0326（11-12 舊法同長度 0.0504）→ 快修後 0.0256、事實 0.9622；辨識 153.5 s、分說話人 38.5 s、4 人。
- 14:08 使用者：藍牙耳麥放到小房間，和 GS3 喇叭一起，白天也可以測藍牙；14:12：不再做「PC 喇叭→藍牙」的測試 → 刪掉 19:05 夜間排程，
  CLAUDE.md 規則已更新。14:09 開跑 bt_ab.sh（/home/pi/ln_e2e/bt_ab/20261113_1409）：GS3 喇叭播 10 分、耳麥收音，A＝即時 Whisper（新擺位基準），
  B＝即時 SenseVoice（暫時加 systemd drop-in PI5_LIVE_SV_ON_BT=1，測完移除）。
  結果（兩場前 60 秒逐字稿都正常、沒取消；14:39 結束，drop-in 已移除、服務正常）：
  | 藍牙 10 分（同擺位） | 封包到達 | 補靜音 | cer_num | 逐字稿事實 | 紀要召回 | 紀要延遲 | 錄音 CPU |
  |---|---|---|---|---|---|---|---|
  | A 即時 Whisper | 100.0% | 0.0%（0.13 s） | 0.1531 | 0.8857 | 0.833 | 72 s | 2.6% |
  | B 即時 SenseVoice | 99.9% | 0.1%（0.47 s） | **0.0166** | **0.9714** | **1.0** | 107 s | 5.5% |
  依事先定的規則（到達／補靜音差距在 0.5 個百分點內）→ **藍牙也放行 SenseVoice**：PI5_LIVE_SV_ON_BT 預設改 1（設 0 改回 Whisper），
  CLAUDE.md 重點一加實測例外。只有一場 → 部署後再跑藍牙 30 分確認。
  14:50 部署 84c2eb0（備份 20261113_145043），/api/config/live_asr 回 sensevoice_on_bluetooth=true；開跑藍牙 30 分 SenseVoice（bt_ab/run30.log）。
- 15:14 使用者：「要把程式預設改成 SenseVoice」→ LIVE_ASR_DEFAULT = sensevoice（沒存過設定、設定檔壞掉都用它）；
  這台沒裝 sherpa-onnx／模型時錄音自動用 Whisper（live_asr_engine 的 sv_available，meeting_minutes 用 refine_transcript.check_available 判斷），
  網頁註記「這台不能用 SenseVoice，錄音用 Whisper」。pytest 651 passed。等藍牙 30 分跑完再部署。
- 藍牙 30 分 SenseVoice 確認（84c2eb0 預設放行、不靠環境變數；bt_ab/20261113_1450_30min，15:25 結束）：
  封包到達 100.0%、補靜音 0.0%（0.26 s）、cer_num 0.0205、事實 0.9645、紀要召回 1.0、紀要延遲 261 s、SenseVoice 246 段、錄音 CPU 5.6% → **維持 84c2eb0**。
- 15:29 部署 5eac24c（備份 20261113_152934）。設定檔在 /home/pi/telegram_agent/data/live_asr.json；暫時改名後 API 回 engine=sensevoice（預設），改回後照舊。
- 15:34 使用者「把 .229 也 update」→ 15:35 .229 回線（uptime 5 天，state=done、沒有錄音）→ force 部署 c4eb06e（LN_DEPLOY_FORCE=1，備份 20261113_153557）。
  /api/config/live_asr：engine=sensevoice（沒存過設定＝預設）、sensevoice_on_bluetooth=true、SenseVoice 可用；sherpa-onnx 2.0.1 與模型都在；
  高精度稿可用；MacBERT 可用；會議詞彙空的（別人測時自己填）。SenseVoice 即時子行程：載入 1.8 s；送 3 秒全靜音切片回「그.」（韓文幻覺）。
  實際錄音靜音切片會先被能量快篩擋掉（LIVE_SKIP_PEAK／RMS）；.228 今天 7 場 SenseVoice 即時稿都沒有韓文／日文假名，只有一段「啊。」。
  待辦：錄 1 分鐘只有房間底噪的會議，看 SenseVoice 會不會吐出這類字。
- 15:37–15:41 底噪測試（.228，不播音、各錄 2 分、跳過紀要；noise_test/20261113_1537）：
  GS3 麥克風：底噪很小，所有切片都被能量快篩擋掉，沒有送 SenseVoice（即時稿空，母帶保底轉錄回「未能辨識出清晰人聲語音」）。
  藍牙耳麥：CVSD 嘶聲（RMS 約 0.02）過了快篩，SenseVoice 吐出「。」「.」「哈。」「The.」，即時稿留下「The. 哈。」。
  分析（sv_event.py／sv_event_stats.py）：底噪切片的情緒標記全是 <|EMO_UNKNOWN|>（部分語言 <|nospeech|>）；真人語音切片
  （GS3 2 份＋藍牙 2 份，約 300 段）全是 NEUTRAL／HAPPY、語言 zh／yue，沒有 EMO_UNKNOWN。
  → 過濾：SenseVoice 輸出標記為底噪（EMO_UNKNOWN 或 nospeech）且只剩 ≤ 3 個字就丟掉（真人短回覆「好。」是 NEUTRAL，不受影響）。pytest 652 passed。
  907b74b：15:49 部署 .228（LN_DEPLOY_FORCE=1：部署守衛擋下是因為 15 分鐘內有自己的底噪測試；備份 20261113_154920）。
  藍牙底噪 2 分重測：即時稿空的（雜字都被濾掉；改版前同樣測試留下「The. The.」）。15:52 部署 .229（備份 20261113_155218），
  全靜音切片回 {'text': '그.', 'lang': '<|ko|>', 'emotion': '<|EMO_UNKNOWN|>'} → 會被濾掉。
- 15:59 使用者：「.229 給別人測囉！你續自測改到最佳」→ **.229 不碰**（停在 907b74b），自測改只在 .228。
- 16:00 開跑待辦 #12「單句自成一人」：exp_diar_units.py（同一次辨識，分說話人 CLUSTER_MIN_UNITS 1／2／3），
  GS3 9 份（5／10／30 分）＋藍牙 3 份（10 分 Whisper 場、10 分 SenseVoice 場、30 分），fixture_shifted 用 shift_fixture.py 補算；diar.log。
  結果（實際 4 人；說話人數／逐句 line_acc／時間 time_acc）：
  | 錄音 | 1（原行為） | 2 | 3 |
  |---|---|---|---|
  | GS3 a5／a5b／n5／s5 | 4／100%／100% | 同左 | **3 人**、97.8%（只講 2 段的真人被併掉） |
  | GS3 a10／n10、30 分×2、藍牙 10 分×2 | 4（11-11 30 分 99.2%／99.7%，其餘 100%） | 同左 | 同左 |
  | GS3 s10（即時 SenseVoice 那場 10 分） | **5**／100%／99.67% | **4／100%／100%** | 4／100%／100% |
  | 藍牙 30 分（SenseVoice 場） | **5**／98.8%／99.6% | **5**／98.8%／99.6% | 4／100%／100% |
  → 採用 2（只有變好、沒有變差）；3 會傷 5 分會議，不用。藍牙 30 分多出的群有 2 個單位，另外查。
  兩個單元測試：單一單位的群不算一人；原「短尾巴借同句」測試甲只有一個單位，改用 CLUSTER_MIN_UNITS=1 測它本來的目的。
  每群都只有一個單位時（很短的錄音）退回只看最長單位。pytest 653 passed。commit 8fb557f，16:30 部署 .228。
  藍牙 30 分多出的那一群（diar_inspect.py）：3 句都是同一句 TTS「機票已經訂好了」（YunxiNeural 同一段合成音重複 3 次），
  聲紋完全相同才自成一群——是合成測資的假象，真人每次講話聲紋都不同，不再為它調參數。
- 17:20 查「改用 SenseVoice 後紀要慢約 40 秒」：不是 SenseVoice 本身，是分段數多一段。
  split_transcript 先算段數 ceil(字數／1000)：10 分會議正文（扣掉結尾總結）2024 字 → 3 段 × 675 字；1930 字 → 2 段 × 965 字。
  SenseVoice 稿多約 100 字（有句號、空格）剛好跨過 2000 字；舊 Whisper 稿 2120–2155 字的 10 分會議也都是 4 段（不是 SenseVoice 才有）。
  30 分 SenseVoice 稿以句號斷句、句子較長，貪婪打包時常放不下下一句而提早切（885／880／851 字），多出一段 355 字。
  候選：段數改用 1100 字算、每段上限 1100（單次紀要本來就收到 1200 字，Hailo 約 1500 字才滿）、放不下的句子拆成子句再放。
  純計算（exp_chunk_count.py，ln_e2e 下 70 份逐字稿）：10 分 4→3 段、15 分 5→4、30 分 SenseVoice 8→7、60 分 14→13、240 分 51→46；最大段 1100 字。
  17:35 背景跑 A/B（exp_chunk_sum.py，同一份即時稿 old／new 各 2–3 次，比召回與耗時）：10 分 g10sv／g10w／b10sv 調，30 分 g30sv／b30sv 驗。

## 晨間彙整（2026-11-13 07:25，11-12 白天＋夜間自測改迴圈）
- 正式版本：.228 程式 192caec（11-12 17:59 部署），之後只有文件；GitHub／GitLab 已同步。.229 從 11-12 10:24 起 ping 不到（停在 0fd0396，沒有今天的改善），回來就 force 更新。
- 今天上線的改善（都先在調參資料選、再用新錄資料確認，數字見下方各段）：
  1. MacBERT 改跨行 120 字視窗、門檻 0.5（af225ec）：較準也快約 1/3。
  2. 評分加 cer_num（5c964d0）：舊 CER 3/4 以上是數字寫法差異；真實錯字率約 4–6%。
  3. 「重新潤稿」與「修同音字（LLM）」都先跑 MacBERT（466566a、e166792）。
  4. 高精度逐字稿存在 RAM 磁碟，重啟服務後還在（41c3c66）。
  5. **會議詞彙**（94866ea）：網頁填人名／公司／產品，同音錯字改成這些詞；效果最大。
  6. 連續同音字對齊修正（192caec）：「清理協禮→請李協理」不再被畫成刪字。
- 自行決定（使用者 16:16 說不要問）：fix_meeting_terms 保留（一般中文誤改率 0.25%）、預設引擎維持 LLM、做會議詞彙。
- 驗證：GS3 新錄 5／10／30／60 分 e2e 全 PASS；藍牙耳麥 5／10 分聲學自測連線穩定（到達 99.7–99.8%、掉訊 0%）。
  高精度稿 cer_num（原稿 → LLM＋詞彙）：60 分 0.0472 → 0.0353（事實 0.941 → 0.966）、新錄 10 分 0.0519 → 0.0408（0.893 → 0.943）、
  藍牙 10 分 0.0413 → 0.0332（0.879 → 0.950）。MacBERT＋詞彙只要 6–32 s，效果接近 LLM＋詞彙。
- 不採用：MacBERT 同音限制解碼（沒變好）；LLM 提示詞帶詞彙（30 分較差、慢 30%）。
- 已知限制：藍牙即時稿錯字比 USB 麥克風多（cer_num 0.18–0.20 vs 0.11–0.12），高精度稿不受影響；紀要召回每次在 0.67–1.0 間跳（LLM 輸出差異）；
  12-20 補 (現況，這條是 11 月 Whisper 即時稿時的數字)：即時稿改 SenseVoice 後藍牙已不比 USB 差——12-18 語系×引擎矩陣 SenseVoice 藍牙比檔案直送平均只差 +0.64 點、USB +1.30 點 (`.cc_scratch/verify/matrix_1217.md`)；12-20 藍牙中文 10 分 cer_num 1.11%。Whisper 走藍牙仍約差 2–3 倍 (見 CLAUDE.md 重點十二)。
  API 行程閒置約 1.28 GB（MacBERT 用過後留著重用，量過不會累積）。

## 晨間彙整（2026-11-12 04:10，11-11 夜間自測改迴圈）
- .228 正式程式：25d946a（含今晚全部修改），GitHub／GitLab 已同步。
- 修正（都有實測，細節見「潤稿改善（11-11 夜）」）：卡片收合時潤稿來源一直退回即時稿（9b73333）；重新潤稿改回 Hailo（d8cba86，CPU 會改人名）；
  帶說話人標籤的高精度稿重新潤稿 3/3 段被擋、等於沒作用 → 標籤不送模型、輸出對齊切回各行（a8ab173、0484940、53154ab）；
  Hailo 罕用字位元組錯字還原（0cde038）；修同音字不收行尾補字（fb5d577）。
- 驗證：GS3 新錄 5／10／30／60 分 e2e 全 PASS；高精度稿 → 修同音字（CPU LLM）／重新潤稿（Hailo）在 5、10、30、60 分都降 CER、事實不掉、標籤同序。
  修同音字耗時：5 分約 280 s、10 分 587 s、30 分 1587 s、60 分 3238 s。
- 不採用：紀要改用高精度稿（3 次重複，2 組變差、1 組持平）；修同音字先 LLM 再 CSC 疊加（一次掉事實）。
- 待使用者決定：(1) hailo_whisper/engine.py 的 fix_meeting_terms 是依 e2e 測試逐字稿統計的規則（約讓 CER 低 1.5～2 個百分點），與「不用測試專用詞表」衝突；
  (2) 修同音字引擎：LLM（較準 0.1～0.3 個百分點，60 分要 54 分鐘）或 MacBERT4CSC（60 分 49 s；已部署、預設關，PI5_POLISH_FIX_ENGINE=csc）。

## 2026-11-11 互動 session：GS3 接進系統（6ba1c9d）、逐句分說話人（3fcf849→b4c9140，已部署 .228）、SenseVoice 語言 auto（5fb7473）。GS3 聲學 30 分 e2e 12:31 起在 .228 背景跑。

## 目標與順序（使用者指定）
1. 潤稿區（待辦 #11）→ 2. SenseVoice 比較（ASR 品質與效能）→ 3. CAM++ 分說話人

## 完成定義（DONE）
三項都要符合：
- 已實作；或已有結論（採用／不採用）與理由。
- 以 tools/e2e/fixtures 合成資料量測，數值寫入下方「量測紀錄」。
- 若改變 app 行為：已 commit、依 tools/ci/deploy_on_pi.sh 部署、健康檢查通過、功能在 raspi678 上實測。

## 結論

### 1 潤稿區 — DONE
- commit：c00999d → 1b532e9 → c7981b6 → 0ee3ba5 → 098beda；部署 raspi678（最後一次備份 .deploy_backup/20261110_191846）。
- 架構：POST /api/polish 啟動背景工作、GET 查進度（single_job.SingleJob）；錄音中 409；錄音一開始在段落之間停下。
  Pi 實測：idle → running(0/1) → 第二次 POST 409 → 錯誤 mode／空字串 400 → done。
- fix（修同音字與漏字）結論：小模型在真實 ASR 文字上幾乎沒有修正能力，保留功能但不再投入。
  實錄 60 分鐘會議 22 段：Hailo 正式 prompt 套用 9 筆（有益 2、有害 3），CER 0.2826 → 0.2820；
  通用 prompt 在 Hailo 15 筆（有益 1、有害 4）CER 0.2829、在 CPU 48 筆（有益 6、有害 8）CER 0.2831。
  已擋下的有害類型：繁轉簡（OpenCC s2twp）、刪字、相似度過低的改寫、補字重複補。
- rewrite（整段重新潤稿）：輸出先轉台灣繁體；阿拉伯數字（日期、金額、數量）與原文不同就整段保留原文；
  逾時依輸出長度放寬。Pi 實測單段 11.8 s，數字保留（10月11日、100臺）。
  限制：中文數字不檢查；改寫品質普通（例：「市跑」改成「上架跑」而非「試跑」）。

### 2 SenseVoice — DONE（採用為「錄音後高精度逐字稿」，錄音中的即時逐字稿仍用 Hailo Whisper）
- 品質（同一套 tools/e2e/scoring.py CER；「不計數字」= 去掉阿拉伯數字與中文數字後的 CER，排除 ITN 格式差異）：
  | 音訊 | 引擎 | CER | 不計數字 | 事實召回 |
  |---|---|---|---|---|
  | 10 分鐘，e2e 數位錄音（m_1794307922） | Hailo Whisper 即時（目前版本） | 0.2265 | 0.127 | 0.871 |
  | 同一錄音檔 | SenseVoice＋CAM++（/api/refine） | 0.184 | 0.057 | 0.879 |
  | 10 分鐘 WAV | SenseVoice（x86） | 0.177 | 0.047 | 0.893 |
  | 10 分鐘 WAV | SenseVoice（ITN 關） | 0.0295 | 0.035 | 0.879 |
  5／15／30 分鐘 WAV：CER 0.166／0.188／0.193，事實召回 0.866／0.899／0.922。
- 效能（Pi 5 CPU）：RTF 0.048（4 執行緒）／0.056（2 執行緒），10 分鐘 30 s；RSS 約 620 MB。
- 為什麼不取代即時逐字稿：錄音中不能跑 CPU 推論（CLAUDE.md 重點一）；Hailo 版是 CPU 零占用。

### 3 CAM++ 分說話人 — DONE
- sherpa-onnx：pyannote-3.0 分段＋3D-Speaker CAM++ zh-cn common 嵌入，FastClustering threshold 0.7。
- 逐句歸屬正確率（fixture timeline 的 voice 為真值，4 人）：10 分 97.8%、15 分 91.9%（調參用）；5 分 89.1%、30 分 90.7%（未調參驗證）。
  Pi 上 e2e 數位錄音 10 分鐘：找到 5 人，逐句 86.7%。錯誤集中在兩個相近的女聲 TTS。
- 效能（Pi 5 CPU 4 執行緒）：RTF 0.235（10 分鐘 140 s）。60 分鐘：見量測紀錄。
- 上線：code_dispatcher/refine_transcript.py、POST/GET /api/refine、前端「高精度逐字稿＋分說話人」面板（按鈕觸發）。
  子行程執行（nice 10）：處理中 /api/status 延遲最大 10 ms（執行緒版會卡住 API 約 2 分鐘）；
  開始錄音後 2 秒內（量測的輪詢間隔）子行程就已結束（Pi 實測，e2e 1 分鐘錄音）。
- Pi 安裝：tools/ci/setup_sherpa_models.sh（sherpa-onnx 2.0.1 裝在 pi 使用者 site-packages；模型 /home/pi/models/sherpa，5 檔 md5 已驗）。

## 後續改善（排程循環接著做，一次做一項，照常 commit／部署／實測）【11-12 10:30：6–8 全部 DONE；5、9 等使用者決定；排程已依步驟 9 停用（11-13 08:24 排程再喚醒確認 6–8 仍成立，見「2026-11-13 排程輪次」）】
1. 夜間聲學實測（19:00–07:00，依 CLAUDE.md 流程：開耳麥自動連線、確認 PC 喇叭、看前 30 秒逐字稿）：
   用 tools/e2e/speaker_selftest.py 播 10 分鐘會議 → 藍牙耳麥錄音 → /api/refine，比較 Hailo 即時與 SenseVoice 的 CER、分說話人正確率。
   這是 SenseVoice 在真實藍牙音訊（CVSD 8 kHz、有掉包）上的表現，目前只有數位音訊的數據。
2. 長會議：Pi 上用 python3 -m refine_transcript 跑 120／240 分鐘 WAV（.cc_scratch/sv/run_with_rss.py 量峰值記憶體），確認不會 OOM。
3. 句子合併：VAD 切在句中，SenseVoice 每段加「。」（例：「不良率從5%。降到1%。」）。同一人、間隔很短的相鄰句，前句的「。」改「，」。先寫單測。
4. rewrite 實測（已完成 22:14，見量測紀錄）：實錄逐字稿 22 段跑 rewrite，記錄 fact_rejected_chunks、耗時。
5. 待使用者決定（不要自行實作）：錄音結束自動跑高精度逐字稿；紀要改用高精度逐字稿。
6. （11-11 新增）GS3 聲學長會議：.228 上 /home/pi/ln_e2e/acoustic_gs3/run_acoustic.sh 30 與 60 分，記錄 Hailo 即時、SenseVoice、逐句分說話人、紀要數值。白天可做。【11-12 08:30：完成，見下方排程輪次】
7. （11-11 新增）GS3 實錄上 SenseVoice 的「不計數字」錯誤（實錄 5 分 7.8%、乾淨 5.6%）逐字分類（同音字、漏字、斷句），只有通用、不針對測試詞彙的改善才實作。【11-12 08:30：完成（補齊漏字、斷句），見下方排程輪次】
8. （11-11 新增；11-12 09:45 使用者改規則）.229 更新到最新版：使用者 11-12 09:45「.229 目前就是拿來要你協助 update 到最新（force）」→
   .229 有新版就部署，可加 LN_DEPLOY_FORCE（不必等閒置）；可選模型也照裝（MacBERT4CSC 等，靠開關切換）。【11-12 08:30：阻塞，.229 SSH 與 HTTP 皆無回應，見下方排程輪次】【11-12 09:41 完成：使用者要求，互動 session 部署 c2f81a7（程式同 25d946a），見下方】
9. 待使用者決定（不要自行實作）：SenseVoice VAD 最短靜音 0.25 → 0.4（PI5_VAD_MIN_SILENCE；見 VAD 掃描）。

## 2026-11-13 排程輪次（台北 08:24–08:40，白天窗；排程 trig_01XfezGs1zV3uroLZy1NZm4D）
- 互動鎖：標頭「互動 session 進行中，至 2026-11-13 08:05」已過期，忽略（本輪 08:24 開工）。
- Pi .228：pgrep（refine_transcript、run_suite.py、run_acoustic、compare_asr、merge_pi、vad_sweep）無程序；/api/status state=done（job m_1794503591，無錄音、無處理）；load 0.03。/health 回 status=degraded、redis_connected=false、ollama_running=true、RAM 可用 5886／8062 MB、CPU 48.8 °C（redis 離線的原因未查證，與本輪改動無關）。
- 版本：.228 執行 /home/pi/ln_e2e/deploy_192caec（refine_transcript.py md5 與 /home/pi/code_dispatcher 相同）。git HEAD 3e85ecc（192caec 之後只有文件 commit），origin／gitlab 同。工作區另有他人未提交的 claude_context/ACTIVE_BACKLOG_AND_NEXT_STEPS.md 修改，未併入。
- .229（192.168.50.229）：ping 失敗、HTTP :8000 無回應，自 11-12 10:24 起持續離線。.229 停在 0fd0396，沒有 192caec 以後的程式改善（MacBERT 前處理、會議詞彙、對齊修正等）。未部署、未加 LN_DEPLOY_FORCE。連得上且閒置時，依本循環規則部署 HEAD（不加 FORCE）。
- 判定：第 6、7 項完成（量測見 11-11、11-12 紀錄）；第 8 項於 11-12 09:41 完成（c2f81a7 部署 .229，實測 /api/refine、/api/polish），10:15 另以強制部署 0fd0396（fix_engines 實測）。之後 .229 離線，「有新版就部署」目前受阻，列為待辦。第 5、9 項仍等使用者決定，不實作。依步驟 9，本輪結束前以 update_trigger 把排程 trig_01XfezGs1zV3uroLZy1NZm4D 設為 enabled=false。
- 注意：另有排程「白天巡檢 08:45」（trig_01E9y2PrKjy4S83EMv5RCmac）的提示寫「.229 回來就 force 部署」，與本循環「絕不加 LN_DEPLOY_FORCE」的規則衝突。本輪未修改該排程，待使用者決定以哪一條為準。
- 本輪未改程式、未部署、未重啟、未跑 pytest、未在 Pi 上跑評估、未錄音；未發送刪除、資料夾、電腦控制或內建瀏覽器授權請求。device_bash 仍回報「未連接資料夾」，改用 Desktop Commander 的 PowerShell 執行 SSH。

## 2026-11-12 排程輪次（台北 08:23–08:30，白天窗）
- 互動鎖：無（標頭無該行）。Pi .228 /api/status：state=done（job m_1794416006，無錄音／處理）；ps 比對 refine_transcript、run_suite、run_acoustic、compare_asr、merge_pi、vad_sweep 無評估程序。
- 版本：.228 程式 25d946a；git HEAD 972f0ee（25d946a 之後皆為文件 commit）；origin 與 gitlab 同為 972f0ee。工作區另有他人未提交的 claude_context/ACTIVE_BACKLOG_AND_NEXT_STEPS.md 修改，未併入。
- 後續 #6：完成（已有量測，見 11-11 13:07、13:35 與 11-11 23:23 30 分、11-12 00:53 60 分的紀錄）。
- 後續 #7：完成。補齊原本缺的「漏字」「斷句」分類。腳本 Pi /home/pi/ln_e2e/sec_test/err7.py，輸出 /home/pi/ln_e2e/sec_test/err7_out.txt；樣本 /home/pi/ln_e2e/acoustic_gs3/20261111_232341_30min/refine.json（53154ab 產生，SenseVoice 逐字稿）；標準答案 deploy_25d946a 的 tools/e2e/fixtures/meeting_30min.json；正規化用 deploy_25d946a 的 scoring.norm（含 OpenCC s2twp）。字元對齊為 difflib 近似值，不是 Levenshtein：
  - 替換 213 字（175 段）：1:1 同音／近音 143 段，其餘 32 段。主要是人名、職稱、專有名詞（韌→任、工→公、支→只、課→科、楊→羊…）。
  - 漏字 90 字：其中「百分之X」→「X%」ITN 格式造成的「分之」70 字（評分假象，不是聽錯，但會把 不計數字 CER 抬高約 1.5 個百分點，本樣本 70／4756 字；未改評分，留給使用者決定是否修）。真的漏字 20 字（了 5、議 4、好 2、協理 2、資安 1…），佔 0.4%。
  - 多字 6 字：6 次「週一前」辨成「週日前」。
  - 斷句：339 個句界，對到 338，漏切 1、多切 2（約 99%）。
  - 結論：斷句與漏字都不是主要來源，主要是同音／近音替換。要降低它需要熱詞功能或使用者決定的修同音字引擎（LLM 或 MacBERT4CSC，皆已可選，預設 LLM）；依規定不加測試專用規則。
  - 未實作（產品用字決定）：OpenCC s2twp 把「设备」轉成「裝置」（例：設備→裝置）、「台」單位字轉成「臺」（一台→一臺）。
- 後續 #8：阻塞。.229（192.168.50.229）SSH port 22 連線逾時（ConnectTimeout 12 s、25 s 皆逾時）；HTTP :8000 無回應（http=000）。本輪未部署，未加 LN_DEPLOY_FORCE。待 .229 連得上且 /api/status 閒置後，部署 HEAD（972f0ee，程式同 25d946a）。
- 步驟 9 條件未達（#8 未完成），排程仍啟用；#5、#9 等使用者決定。
- 本輪未部署、未重啟、未改程式、未跑 pytest（無程式變更）。Pi 上只跑約 40 行統計腳本（CPU 數秒）。未發送任何刪除、資料夾、電腦控制或內建瀏覽器授權請求。device_bash 仍回報「未連接資料夾」，改用 Desktop Commander 的 PowerShell、scp 與 ssh。
- 無新進度需使用者行動，本輪未推送通知。

## 2026-11-12 排程輪次（續，台北 09:23–09:27，白天窗）
- 互動鎖：無（標頭無該行）。.228 /api/status：state=done（job m_1794416006，無錄音／處理）；ssh pgrep refine_transcript、run_suite、run_acoustic、compare_asr、merge_pi、vad_sweep 無評估程序。
- 版本：git HEAD c2f81a7（程式仍為 25d946a，之後只有文件 commit）；工作區另有他人未提交的 claude_context/ACTIVE_BACKLOG_AND_NEXT_STEPS.md 修改，未併入。
- 後續 #8：仍阻塞。.229（192.168.50.229）ping 無回應、SSH port 22 連線逾時、HTTP :8000 無回應（http=000）；ARP 快取只有 .228 無 .229，DNS 無 raspi543 紀錄。未部署、未加 LN_DEPLOY_FORCE。
- 本輪未改程式、未部署、未重啟、未跑 pytest、未在 Pi 上跑評估；未發送刪除、資料夾、電腦控制或內建瀏覽器授權請求。device_bash 仍回報「未連接資料夾」，改用 Desktop Commander 的 PowerShell 執行 SSH 與 HTTP。
- 無新進度，本輪未推送通知。排程仍啟用（#8 未完成，步驟 9 條件未達）。.229 連得上且閒置後，下一輪部署 HEAD（程式同 25d946a）。

## 2026-11-12 互動 session（台北 09:38–09:45，使用者「update 最新的到 .229」）— 後續 #8 完成
- 部署前檢查 .229（raspi543）：SSH 已恢復；/api/status state=done（最後一場 m_1794368411，11-11 11:55），15 分鐘內沒有 API 操作 → 閒置；
  上次部署備份 20261111_094601。sherpa-onnx 2.0.1 與 /home/pi/models/sherpa 5 個模型已有；pypinyin 缺（修同音字會報錯）；
  CPU Ollama qwen2.5:3b-opt 已有；磁碟 59 G 用 90%（剩 5.7 G）。
- 部署 c2f81a7（程式同 25d946a；只比 972f0ee 多 08:29 每小時排程的文件 commit），tools/ci/deploy_on_pi.sh，未加 LN_DEPLOY_FORCE：
  DEPLOY_RC=0，備份 20261112_094105，健康檢查通過。tools/ci/setup_sherpa_models.sh：裝 pypinyin 0.55.0，5 個模型 md5 相符。
- 驗證：服務檔案與 deploy_c2f81a7 相同（transcript_polish.py、ui.html 含 plainText）；/api/refine unavailable=None；
  /api/polish fix 短句實測 done（CPU Ollama qwen2.5:3b-opt，80 s 含模型冷啟）：「行成」被改成「形成」（同音但不合語意，同音過濾的已知限制）、「議體」未改。
- 09:45 使用者：「.229 目前就是拿來要你協助 update 到最新（force）；模型的話，不是有開關可以切」→ 09:52 裝 MacBERT4CSC
  （tools/ci/setup_csc_model.sh：model.onnx 474 MB、tokenizer.json，sha256 相符；磁碟剩 5.2 G）。
  實測（/home/pi/code_dispatcher，PI5_POLISH_FIX_ENGINE=csc）：1.7 s，「行成→行程」（LLM 同句改成「形成」），「議體」未改，標籤不變。
  服務預設仍是 llm（systemd 未設 PI5_POLISH_FIX_ENGINE）；要切到 csc：服務加 Environment=PI5_POLISH_FIX_ENGINE=csc 後重啟。
- 10:07 使用者要網頁上就能選 → 0fd0396：「① 修同音字與漏字」區加「引擎：LLM（較準、較慢）／MacBERT（很快、稍不準）」，
  每次按之前自己選（記在瀏覽器）；POST /api/polish 加 engine，GET /api/polish 回 fix_engines（預設、MacBERT 不能用的原因）。
  pytest：潤稿 38 passed、全部 627 passed（3 個既有 Windows 限定失敗）。本機 mock 檢查 5 種情境（預設、選 MacBERT、這台沒裝時停用＋原因、記住選擇、沒記錄用預設）。
  10:13 部署 .228（備份 20261112_101322）、10:15 部署 .229（LN_DEPLOY_FORCE=1，備份 20261112_101550）；兩台 fix_engines 都是 default=llm、MacBERT 可用。
  .228 真實頁面（Playwright）：選 MacBERT → 60 分鐘即時逐字稿 12256 字、21 段 32 s 完成，同音字 27 處，資訊列「模型：MacBERT4CSC」。
- 10:24 每小時排程觀察 .229 :8000 連不上；10:30 互動 session 從 PC 查：ping 逾時、SSH 22 失敗、ARP 表沒有 .229（10:17 時還正常、MacBERT 可選）。
  今天 08:29、09:23 也連不上過、09:38 恢復；推測是被關機、帶走或切到熱點模式，未查證。
- 10:29 使用者「你續自測改」→ MacBERT 上下文實驗（csc_ctx.py：每行各自送＝現行 vs 跨行接起來 120／250／500 字視窗，門檻 0.5／0.7／0.9）。
  選法（在看到新錄 10／30／60 分結果前先定）：以實錄 5 分、第二次錄、10 分三份的平均 CER 選版本，再用新錄 10／30／60 分確認，確認不過不採用。
  三份平均 CER：現行 0.1782；跨行 120 字＠0.5 0.1774（最佳）；跨行 250＠0.5、500＠0.5、120＠0.7 皆 0.1782；事實召回都不變（500＠0.5 在 5 分多 1 個事實）。
  確認（跨行 120＠0.5 vs 現行）：新錄 10 分 0.1835 vs 0.1835、30 分 0.1984 vs 0.1987、60 分 0.2131 vs 0.2137，事實召回都不變；
  耗時 5.4／15.3／31.6 s vs 8.5／24.6／47.7 s → **採用**。
  af225ec：csc_corrector.correct() 拿掉標籤、各行內容接起來跨行 120 字視窗、MIN_PROB 0.5，切回原換行接回標籤；簡繁長度不同退回逐行。
  pytest：潤稿 39 passed、全部 628 passed（同樣 3 個既有 Windows 限定失敗）。
  10:50 部署 .228（備份 20261112_105054）；csc_integ.py（app 路徑，PI5_POLISH_FIX_ENGINE=csc）：實錄 5 分 0.1802→0.1771、第二次錄 0.1731→0.1680、
  10 分 0.1905→0.1870，與實驗數字一致，事實召回不變、標籤不變，含載入 4.1／3.6／6.4 s。.229 10:51 仍 ping 不到，回來後再 force 部署。
- 10:55 錯誤分類（.cc_scratch/pe/errcat.py、errcat2.py）：參考稿數字寫國字（十月十一日、一千五百台、百分之十），ASR 寫阿拉伯數字，
  舊 cer 全算錯 → 5c964d0 加 scoring.cer_num（cn2an 把兩邊中文數字轉阿拉伯數字、萬／億展開；舊 cer 與門檻不變；run_suite 報告加一欄）。
  cer_num（raw → MacBERT）：實錄 5 分 0.0572→0.0541、第二次錄 0.0470→0.0419、10 分 0.0463→0.0428、新錄 10／30／60 分 0.0418／0.0436／0.0423
  → 0.0408／0.0413／0.0401；同資料存檔的 CPU LLM fix 0.0398／0.0397／0.0387、Hailo rewrite 0.0413／0.0424／0.0402（事實召回 LLM fix 新錄 10 分 0.8929→0.9，其餘不變）。
  即 cer 0.17–0.21 裡 3/4 以上是數字寫法；實際聽錯約 4–6%。剩下的錯：同音詞約一半（韌體→任體、議題→議體／1提、待辦→代辦、課長→科長、
  同仁→同人、初稿→出稿、交期→較齊、工安→公安），其次漏字（「好」「了」「如果」）與人名（楊→羊、吳副理→無護理）；這些兩個引擎多半都修不到。
- 11:05 MacBERT 同音限制解碼實驗（csc_hc.py：同拼音候選中取機率最高者，比原字高 D 就換；D＝0／0.1／0.3／0.5，也試「現行優先再同音」）：
  三份（實錄 5 分、第二次錄、10 分）沒有任何版本比現行好（最好是持平，多收 1–2 處但 CER 不變）→ 不採用，現行不動。
- 11:10 部署 5c964d0 到 .228（備份 20261112_110948）；開跑 GS3 新錄 5 分 e2e → 自動高精度稿 → fix（llm）／fix（csc）／rewrite（pdc_engines.sh）。
  結果（acoustic_gs3/20261112_111019_5min，m_1794453024）：e2e PASS；即時（Hailo Whisper）cer 0.2257／cer_num 0.1216、事實 0.8507；
  高精度（SenseVoice）0.1781／0.0541、事實 0.8955；紀要召回 1.0、議題 1.0、延遲 120.6 s；報告表新欄位正常。
  潤稿（來源＝高精度稿，透過 /api/polish）：fix llm 279.6 s → cer_num 0.0521；fix csc 3.8 s → 0.0511；rewrite（Hailo）193.1 s → 0.0490；
  三者事實都不掉、標籤同序。
- 11:35 疊加實驗（csc_then_rw.py：先 MacBERT 再 Hailo rewrite，對照單獨 MacBERT、單獨 rewrite；選法先定：三份平均 cer_num 疊加比兩者都低、事實不掉才驗證）。
  調參三份 cer_num：MacBERT 0.0541／0.0419／0.0428（平均 0.0463）；rewrite 0.0562／0.0429／0.0448（0.0480）；疊加 0.0541／0.0409／0.0428（0.0459），
  事實都不掉、標籤同序；耗時 rewrite 197／198／408 s，疊加只多 MacBERT 4–6 s。疊加只在第二次錄多對 1 字（差距在 rewrite 溫度 0.2 的隨機範圍內）。
  照選法進驗證：12:05 開跑新錄 10／30 分（crw2.log）。
  確認（MacBERT／rewrite／疊加）：新錄 10 分 0.0408／0.0413／0.0403、30 分 0.0413／0.0427／0.0402，事實都不掉、標籤同序 → **採用**。
  466566a：rewrite 每段先跑 MacBERT（有裝才做、PI5_POLISH_REWRITE_PRE_CSC=0 可關；rewrite 失敗保留 MacBERT 修過的）；結果加 pre_fix_engine／pre_fix_edits，
  網頁狀態列加「先用 MacBERT 修同音字 N 處」。pytest：潤稿 43 passed、全套 633 passed（3 個既有 Windows 限定失敗）。
  13:05 部署 .228（備份 20261112_130521）；真實 API（POST /api/polish rewrite，來源高精度稿，實錄 5 分）：200.6 s、pre_fix csc 3 處、
  cer_num 0.0572→0.0541、事實 0.8955 不變、標籤同序（與實驗一致）。
  .228 真實頁面（Playwright headless，部署重啟後高精度稿不在記憶體，來源用即時稿 5 分）：按「整段重新潤稿」→ 189 s 完成，狀態列
  「改寫 24 處、刪除 7 處；先用 MacBERT 修同音字 3 處，再重新潤稿（標色含這些修改）；1 段改到數字，已保留原文」，資訊列模型 Hailo-10H NPU qwen3:1.7b。
- 13:14 疊加實驗二（csc_then_fix.py：先 MacBERT 再 CPU LLM fix，對照單獨 LLM fix、單獨 MacBERT；選法同上）。
  調參三份 cer_num：MacBERT 0.0541／0.0419／0.0428（平均 0.0463）；LLM fix 0.0572／0.0439／0.0428（0.0480）；疊加 0.0541／0.0419／0.0408（0.0456），
  事實都不掉、標籤同序；耗時 LLM fix 273／276／529 s。注意：這次 LLM fix 在實錄 5 分收 0 處（11-11 同資料收到改善），LLM 輸出每次不同。
  照選法進驗證：13:56 開跑新錄 10／30 分（cfx2.log，CPU 約 70 分）。
  確認（MacBERT／LLM fix／疊加）：新錄 10 分 0.0408／0.0398／0.0383（事實 0.8929／0.9／0.9）、30 分 0.0413／0.0397／0.0381（事實都 0.9078），
  標籤同序 → **採用**。e166792：fix＋llm 也先跑 MacBERT（選 MacBERT 引擎不重複跑）；開關改名 PI5_POLISH_PRE_CSC（兩種 LLM 潤稿一起關）；
  網頁狀態列依模式顯示「再用 LLM 校對／再重新潤稿」。pytest：潤稿 44 passed、全套 634 passed（3 個既有 Windows 限定失敗）。
  15:12 部署 .228（備份 20261112_151217）；真實 API（POST /api/polish fix＋llm，來源高精度稿，實錄 5 分）：266.2 s、pre_fix csc 3 處、
  LLM 再收 1 處（另 11 處較大改動不收）、cer_num 0.0572→0.0541、事實 0.8955 不變、標籤同序。
- 15:20 修正：部署／重啟服務後高精度逐字稿不見（只放記憶體），網頁潤稿來源只剩即時稿（13:05 部署後實測發現）。
  41c3c66：SingleJob 加 persist_path，done／stopped 結果寫到 /dev/shm/localnote_state/refine_last.json（RAM 磁碟；不放 audio_cache，
  免得算進錄音環形緩衝筆數），重啟讀回；壞檔／未完成狀態不讀、失敗不蓋掉上一次。pytest：single_job 7 passed、全套 636 passed。
  15:24 部署 .228（備份 20261112_152357）；實測：POST /api/refine（m_1794453024）→ done、檔案 15.5 KB → sudo systemctl restart →
  GET /api/refine 仍是 done、同一場、1304 字、4 位說話人；Playwright 開頁：高精度逐字稿區顯示「完成：4 位說話人，錄音 316 秒…」、潤稿來源可選且預設選高精度稿。
- 15:27 參考量測（live_csc.py，不改程式）：MacBERT 修「即時稿」（Hailo Whisper）cer_num：實錄 5 分 0.1226→0.1216、第二次錄 0.1634→0.1614、
  10 分 0.1329→0.1314、新錄 5／10／30／60 分 0.1205／0.1415／0.1510／0.1371 → 0.1175／0.1390／0.1487／0.1342；事實不掉（10 分、30 分各多 1 項），
  60 分 29 s。即時稿錯字約是高精度稿的 3 倍，潤稿仍以高精度稿為主。
- 15:29 開跑 GS3 新錄 30 分完整驗證（目前程式 41c3c66：e2e → 自動高精度稿 → /api/polish fix llm（含 MacBERT 前處理）／fix csc／rewrite（含 MacBERT 前處理）），
  pdce30.log；錄音到約 16:01，期間 .228 不跑其他計算。
  e2e（acoustic_gs3/20261112_152921_30min，m_1794468566）：PASS；即時 cer 0.2745／cer_num 0.1574、事實 0.9031；高精度 cer 0.207／cer_num 0.0504、
  事實 0.9291（4 位說話人，辨識 95.2 s、分說話人 39.1 s）；紀要召回 0.8333（逐字稿內 1.0）、議題 1.0、紀要延遲 211.5 s；STT NPU 242/242、
  錄音 CPU 2.6%、最高 55.1 °C、RAM 峰值 1905 MB。16:05 起潤稿（fix llm 13 段）進行中。
- 16:16 使用者「不要一直問，你自設定時器做到最佳 DONE」→ 三個待決事項自己定（理由都有量測）：
  1. fix_meeting_terms（hailo_whisper/engine.py，即時稿後處理的規則集）：**保留**。它針對的詞（韌體、良率、供應商、客訴、試單、職稱＋姓氏…）
     就是使用者電子製造業會議的用語；誤改率：拿 repo 裡 32 份中文文件 1590 行一般中文跑一次，只改 4 行（0.25%），且 3 行是文件本身在引用這些誤認例子、
     1 行是英文為主的半形標點（.cc_scratch/pe/fmt_fp.py）。之後不再往裡面加測試資料的詞；新的專有名詞改走下面的「會議詞彙」（使用者自己填）。
     高精度稿與潤稿不經過這套規則，cer_num 等主要量測不受它影響。
  2. 修同音字預設引擎：**維持 LLM**（現在是 MacBERT＋LLM）。新錄 10／30 分 cer_num 0.0383／0.0381，比 MacBERT 單獨 0.0408／0.0413 好約 7%；
     要快的人網頁可選 MacBERT（約 15 秒），選擇會記在瀏覽器。
  3. 會議詞彙：**做**（94866ea）。網頁潤稿區加「會議詞彙」欄；每段先把同音的錯字改成詞彙，再 MacBERT／LLM（細節與量測見 commit）。
     離線（只跑詞彙，與會者＋公司＋產品）：8 份 cer_num 都降 10–22%、事實召回都升 3–6 個百分點（例：60 分 0.0529→0.0458、事實 0.943→0.9681）。
     注意：測試會議只出現名單內的人與公司，真實會議效果會較小。
- 16:51 新錄 30 分潤稿結果（真實 API，來源高精度稿 cer_num 0.0504、事實 0.9291）：fix llm（含 MacBERT）1551.5 s → 0.0458；
  fix csc 16.1 s → 0.0475；rewrite（含 MacBERT）1169.1 s → 0.0474；三者事實不掉、標籤同序。預設引擎維持 LLM 的依據再多一份。
- 16:57 部署 94866ea 到 .228（備份 20261112_165728）。真實 API（fix MacBERT，同一份 30 分高精度稿）：不給詞彙 0.0504→0.0475；
  給詞彙（與會者＋公司＋產品 24 個，改 33 處）0.0504→**0.0402**、事實 0.9291→**0.9574**、標籤同序，16.4 s。
  Playwright 真實頁面：填 10 個與會者、選 MacBERT、來源高精度稿 → 16 s 完成，狀態列「依會議詞彙（10 個）改 19 處」，詞彙記在瀏覽器。
  看到一個顯示小問題（非新增）：「清理協禮」→「請李協理」文字正確，但字元對齊把它畫成「請李協」替換＋「協禮」刪除。
- 17:00 修正上一行（192caec）：edit_opcodes——相鄰修改中間只隔 ≤1 個相同字、併起來字數相同就併成一塊再逐字切；accept 與標色都用它。
  配對量測（llm_accept.py，同一批 LLM 輸出新舊對齊各收一次）：實錄 5 分、第二次錄、10 分、新錄 10／30 分共 29 段結果完全相同
  （cer_num 0.0541／0.0419／0.0408／0.0383／0.0381，與 13:14 疊加實驗二同數字，fix 溫度 0 可重現）→ 採用。17:59 部署 .228（備份 20261112_175928）。
  pytest 注意：Windows 預設暫存資料夾（pytest-of-Andrew）17:58 起 tmp_path 建不起來，18 個用 tmp_path 的測試 setup 報 OSError；
  改用 --basetemp=.cc_scratch\pt_tmp_<時間> 全部通過（640 passed，3 個既有 Windows 限定失敗）。是環境問題，不是程式。
- 17:10 使用者「我要去運動，明天早上回來看結果，不要一直問，自設定時器做到最佳 DONE」→ 夜間迴圈；07:20 排好晨間彙整（trig_0154qSrHbpEibyoaWiRdcM4U）。
- 18:01 開跑 GS3 新錄 10 分完整驗證（192caec）：e2e → 自動高精度稿 → fix llm（無詞彙）／fix llm＋詞彙／fix csc＋詞彙（pdc_gloss.sh，pdcg10.log）。
  結果（acoustic_gs3/20261112_180130_10min，m_1794477695）：e2e PASS；即時 cer 0.2255／cer_num 0.1093、事實 0.8714；高精度 cer 0.1965／cer_num 0.0519、
  事實 0.8929；紀要召回 1.0、議題覆蓋 0.8（其餘幾次多為 1.0）、紀要延遲 81.4 s；STT NPU 86/86。
  潤稿（真實 API，詞彙＝與會者＋公司＋產品 24 個）：fix llm 無詞彙 547 s → cer_num 0.0458、事實 0.9；
  fix llm＋詞彙 553 s → **0.0408**、事實 **0.9429**（詞彙改 9 處）；fix MacBERT＋詞彙 6.4 s → 0.0453、事實 0.9357；標籤都同序、事實沒有掉的。
  → 會議詞彙在新資料、完整流程也成立；LLM＋詞彙最好。
- 19:04 夜間藍牙耳麥聲學自測 5 分（PC 喇叭 → RichChipAN（電量 100%、auto_connect 已開）→ .228，192caec；speaker_selftest.py，
  結果 .cc_scratch/tmp/speaker_5min_20261112.json，job m_1794481488）：40 秒時即時逐字稿是正常會議內容（非重複幻覺）。
  link 到達 99.7%、掉訊 0%、插入 0.01 s；即時稿（Hailo Whisper）cer 0.2804／cer_num 0.1971、事實 0.8358；紀要召回 1.0、議題覆蓋 1.0。
  對照：同一份 5 分講稿走 GS3（USB 麥克風）即時稿 cer 0.2257／cer_num 0.1216、事實 0.85；11-10 藍牙 1 分 cer 0.2669。
  藍牙（CVSD 8 kHz）即時稿錯字仍明顯較多，紀要不受影響。19:15 起對這場的高精度稿跑 fix llm／llm＋詞彙／MacBERT＋詞彙（btg5.log）。
  高精度稿（SenseVoice，同一份藍牙錄音）cer 0.1741／cer_num 0.0501、事實 0.9104、4 位說話人——與 GS3 路徑的高精度稿相當，藍牙只拖累即時稿。
  潤稿（真實 API，詞彙 24 個）：fix llm 無詞彙 274 s → cer_num 0.049、事實不變；fix llm＋詞彙 275 s → **0.0368**、事實 **0.9701**（詞彙改 12 處）；
  MacBERT＋詞彙 3.7 s → 0.0368、事實 0.9701。藍牙路徑上會議詞彙同樣有效。
- 19:30 實驗：LLM 修同音字的提示詞多一行列出會議詞彙（gloss_prompt.py；兩邊都先跑詞彙替換＋MacBERT，只差提示詞）。
  選法先定：調參 a5／a5b／a10 平均 cer_num 較低、事實不掉才進驗證 n10／n30（每份都不能較差）；否則不採用。gp.log。
  調參（詞彙＋MacBERT＋LLM，提示詞不帶／帶詞彙）：實錄 5 分 0.0429／0.0429、第二次錄 0.0306／0.0286、10 分 0.0358／0.0352
  （平均 0.0364／0.0356），事實都相同（0.9552／0.9701／0.9429）；耗時 273／285／544 s → 377／346／705 s（慢 21–38%）。
  照選法進驗證：20:24 開跑新錄 10／30 分（gp2.log，約 90 分）。
  新錄 10 分：不帶／帶 0.0322／0.0322（持平）、事實 0.9429／0.9429；耗時 546 → 724 s（慢 33%）。
  新錄 30 分：不帶／帶 0.0304／0.0310（**較差**）、事實 0.9574／0.9574；耗時 1557 → 2020 s（慢 30%）。→ **不採用**（驗證一份持平、一份較差，又慢 30%）。
  附帶確認：詞彙＋MacBERT＋LLM（現行）在新錄 10／30 分 cer_num 0.0322／0.0304，比不給詞彙的 0.0383／0.0381 低約 16–20%，事實 0.9→0.9429、0.9078→0.9574。
- 21:53 網頁回歸（Playwright headless，新瀏覽器）：潤稿區顯示、會議詞彙欄在、引擎預設 LLM、MacBERT 可選、來源預設高精度稿、高精度稿區「完成：4 位說話人…」、兩個按鈕可按。
- 21:54 開跑 GS3 新錄 60 分完整驗證（192caec，pdc_gloss.sh 60，pdcg60.log）：e2e → 自動高精度稿 → fix llm／fix llm＋詞彙／MacBERT＋詞彙；預計約 01:00 完成。
  e2e（acoustic_gs3/20261112_215416_60min，m_1794491662）：PASS；即時 cer 0.287／cer_num 0.1507、事實 0.9236；高精度 cer 0.2194／cer_num 0.0472、事實 0.9407
  （辨識 199 s、分說話人 82.9 s）；紀要召回 0.6667（逐字稿內 0.6667）、議題 1.0、紀要延遲 477 s；STT NPU 499/499、錄音 CPU 2.6%、最高 56.2 °C、RAM 峰值 3336 MB。
  紀要召回各次在 0.6667–1.0 間跳（11-11 30 分舊版也是 0.6667、11-12 00:53 60 分 1.0），看起來是 LLM 每次輸出不同，不是今天的改動（今天沒動紀要）。
  腳本問題：pdc_gloss.sh 等潤稿最多 3000 s，60 分 fix llm 要 3172 s → 第一個結果記成 running、第二個請求被 409 擋掉、讀到的其實是第一個的結果。
  已把等待上限改成 7500 s；正確對應：fix llm 無詞彙 3172 s → cer_num 0.0423、事實 0.9407（不變）；MacBERT＋詞彙 32 s → **0.0377**、事實 **0.9658**（詞彙改 71 處）。
  00:11 補跑 fix llm＋詞彙（g60b.log，約 55 分）。另：API 行程 RSS 1.51 GB（高水位 1.81 GB，執行中含 MacBERT）；跑完後量閒置 RSS，看 MacBERT 的記憶體有沒有放掉。
  fix llm＋詞彙 3172.6 s → cer_num **0.0353**、事實 **0.9658**（詞彙改 71、MacBERT 39、LLM 23 處）、標籤同序。60 分總表（cer_num／事實）：
  原稿 0.0472／0.9407 → LLM 0.0423／0.9407 → MacBERT＋詞彙 0.0377／0.9658 → **LLM＋詞彙 0.0353／0.9658**。
  記憶體（01:11）：API 閒置 RSS 1.277 GB；連跑 3 次 MacBERT 潤稿後 1.2777／1.2777／1.2777 GB，**沒有累積**（記憶體留著重用，不是洩漏）；高水位 1.81 GB。
  紀要召回 0.6667 的原因（不是程式問題）：缺「蔡組長」（即時稿聽錯成「協」）與第 3 個決議（3 月 19 日報到，被併到前一條）。
- 01:20 夜間藍牙耳麥聲學自測 10 分（PC 喇叭 → RichChipAN，連線中、電量 100%）：45 秒時即時稿正常、到達 100%、掉訊 0%（speaker_10min_20261113.json）。
  結果（m_1794503591）：link 到達 99.8%、掉訊 0%、插入 0 s；即時稿 cer 0.298／cer_num 0.1843、事實 0.8571；紀要召回 0.8333、議題 1.0。
  對照 GS3 10 分（18:01）即時稿 0.2255／0.1093、事實 0.8714；藍牙 5 分 0.2804／0.1971、0.8358。藍牙 6 小時待機後仍連線、10 分鐘全程穩定。
  01:37 起對這場高精度稿跑 fix llm／llm＋詞彙／MacBERT＋詞彙（btg10.log）。
  高精度稿（藍牙錄音）cer 0.185／cer_num 0.0413、事實 0.8786。潤稿（真實 API）：LLM 544 s → 0.0403、事實 0.8857；
  LLM＋詞彙 552 s → **0.0332**、事實 **0.95**（詞彙改 13 處）；MacBERT＋詞彙 6.4 s → 0.0337、事實 0.9429；標籤都同序。

## 量測紀錄
- 2026-11-10 16:43 fix 3min（Pi）：chunks=2，elapsed 16.6 s，changes=0，err 0.0133 → 0.0133。
- 2026-11-10 16:52 rewrite 單段 585 字（Pi）：98.8 s，out 623 字。
- 2026-11-10 17:25 fix 3min 合成（Pi，Hailo qwen3:1.7b，.cc_scratch/exp_fix.py 同 noisy3 文本，5 組注入錯字）：baseline prompt 16.5 s，提出 0 筆，hits 0/5，err 0.0133 → 0.0133。
- 同上 v2 prompt（逐句檢查＋同音例）：196.9 s，提出 0 筆，hits 0/5，parse_fail 2（num_predict=300 內輸出大量 from==to 無效項，陣列被截斷），err 0.0133 → 0.0133。（此時互動 session 的實驗也在用 NPU，耗時受排隊影響。）
- 2026-11-10 17:16 1b532e9 部署（備份 .deploy_backup/20261110_171718）。POST /api/polish 冒煙測試 200，Hailo：1 筆修改（涼率→良率，正確），漏掉 李協里。
- 2026-11-10 17:22 CPU qwen2.5:3b-opt（含安全檢查），noisy3：baseline 39.3 s、0 筆；v2 109.6 s、7 筆（李協里→李協理 ×2 正確；誤改 4 筆），err 0.0133 → 0.0148。v2 prompt 含「協理、課長」等領域提示，貼近測試資料，不可用於正式版。
- 2026-11-10 17:26–18:47 實錄逐字稿實驗（Pi /tmp/real_exp.py；資料 .cc_scratch/real_asr.txt、.cc_scratch/sv/real_raw.jsonl；評估 .cc_scratch/sv/eval_real.py）：m_1794284740（meeting_60min 經藍牙錄音），ASR 12554 字、22 段，CER 0.2826。
  - prod_hailo：1542 s（每段約 67 s）；未過濾 17 筆有 12 筆是繁轉簡，CER 0.2854；加 s2twp 過濾 9 筆，CER 0.2820。
  - generic_cpu：1821 s；48 筆，有益 6、有害 8，CER 0.2831。
  - generic_hailo：1447 s；15 筆，有益 1、有害 4，CER 0.2829。
- 2026-11-10 17:55 SenseVoiceSmall int8（x86 2 核，.cc_scratch/sv/sv_eval.py）：10 分 CER 0.177、事實召回 0.893、RTF 0.057。ITN 關：CER 0.0295。5／15／30 分：0.166／0.188／0.193。
- 2026-11-10 18:10 CAM++（x86，.cc_scratch/sv/diar_eval.py）：zh-cn common、threshold 0.7：10 分 97.8%／15 分 91.9%／5 分 89.1%／30 分 90.7%；DER 0.20／0.28／0.29／0.24（DER 的漏判約 18%，多為句中停頓）。zh_en advanced 15 分 77.9%，不採用。
- 2026-11-10 18:47 Pi 5 CPU：SenseVoice 10 分 RTF 0.048（4 執行緒）／0.056（2 執行緒），RSS 620 MB；CAM++ 10 分 147 s（RTF 0.235），RSS 308 MB。
- 2026-11-10 18:53 Pi e2e 10 分鐘（目前版本 Hailo Whisper，數位注入，PASS）：CER 0.2265、不計數字 0.127、事實召回 0.871（10/31 舊版為 0.3135／0.234／0.786）。
- 2026-11-10 18:50 c7981b6..098beda 部署（備份 20261110_185011）；/api/polish 背景工作 Pi 實測通過。
- 2026-11-10 19:04 5755688 部署（備份 20261110_190436）；/api/refine 對 m_1794307922：170 s（辨識 28.8、分說話人 140.1），CER 0.184、不計數字 0.057，5 人、逐句 86.7%。執行緒版處理中 GET 逾時 30 s → 改子行程。
- 2026-11-10 19:10 327f47d 部署（備份 20261110_190959）：子行程版 169.9 s，處理中 /api/status 延遲最大 0.010 s（n=86）。
- 2026-11-10 19:14 中止測試：refine 辨識中開始 e2e 1 分鐘錄音 → 2 秒內 state=stopped、子行程結束；e2e 1 分 PASS。
- 2026-11-10 19:17 無頭瀏覽器（PC Playwright）測前端：按鈕觸發 1 分鐘會議 → 「完成：3 位說話人，錄音 75 秒，辨識 5.1 秒，分說話人 16.1 秒」；發現開頁顯示上一場結果 → 8161b38 修正（備份 20261110_191846）。
- 2026-11-10 19:20 推送 gitlab、origin：7a2661e..8161b38（9 個 commit）。
- 2026-11-10 19:20– Pi 60 分鐘 refine CLI（/home/pi/ln_e2e/data/meeting_60min.wav → /tmp/refine_60min.jsonl）：音訊 3691 s，辨識 168.6 s、分說話人 824.4 s（RTF 0.223），wall 995.1 s，峰值 RSS 1024 MB（未 OOM），692 句，分出 6 個說話人（真值 4 人，多出的 2 群在 timeline 上無對應句）。逐句歸屬正確率：timeline 行級 0.9547（530 行）、句子級 0.9653（692 句）；計算：.cc_scratch/sv/acc_refine.py（句子標籤版，與上方 diar_eval 的 turn 級口徑不完全相同）。

- 2026-11-10 21:33 240 分鐘 refine CLI（Pi，run_240.sh，meeting_240min.wav，音訊 14383 s，rc=0）：ASR 652.9 s、分說話人 3258.0 s，wall 3919.6 s（RTF 0.272），峰值 RSS 4644 MB（8 GB 機器，未 OOM），2647 句，hyp 8 人（真值 4 人）。逐行歸屬 0.9228（2047 行，未歸屬 0）、句子級 0.9403（2647 句），計算 .cc_scratch/sv/acc_refine.py + tools/e2e/fixtures/meeting_240min.json。8 群中 4 群對應真值，其餘 4 群未對應（過度分群）；60 分鐘為 6 群、0.9547／0.9653。未調參，僅記錄。
- 2026-11-10 21:33 句子合併離線重放（240 分鐘，.cc_scratch/sv/replay_merge_240.py）：句號 2683 → 2130（改 553 處），去標點後文字與舊版相同。
- 2026-11-10 21:35 122051e 部署（備份 .deploy_backup/20261110_213534；py_compile、健康檢查通過）。POST /api/refine 冒煙（最後一場 m_1794309254，音訊 75.3 s）：完成，22.5 s，3 位說話人；同一說話人短停頓已見逗號（例：「好，我們開始今天的週會，今天有幾個議題要討論。」）。/health 回 status=degraded、redis_connected=false（觀察）。本次部署只改 refine_transcript.py，與 redis 判定無關（推論，非已查證）；是否為既有狀態尚未查證。
- 2026-11-10 21:37 #4 rewrite 實測啟動（Pi，/tmp/rewrite_real_check.py，實錄 22 段 12554 字，/api/polish mode=rewrite）：結果（22:14 完成）：state=done，wall 2291.4 s（服務內 elapsed 2290.8 s，約每段 104 s），fact_rejected_chunks 5、rejected_chunks 0、failed_chunks 0，backend Hailo-10H NPU qwen3:1.7b，輸入 12554 字、輸出 12578 字。原始結果 Pi 上 /tmp/rewrite_real.json、日誌 /tmp/rewrite_real.log；只記錄上述數值，未與人工參考文字比對品質。

- 2026-11-11 09:03 使用者手動測試（耳麥已重新連線，5 分鐘 Podcast 內容，m_1794358697）：紀要 09:03:23 開始用 NPU，09:03:54 按「修同音字與漏字」→ 潤稿請求在 hailo-ollama 排在紀要後面，120 s 逾時；hailo-ollama 不取消已送出的請求，重試又排在被放棄的請求後面，2 段共 300 s。日誌只印「failed (attempt 1):」。
  - 修正 bedd4e3（部署 09:11，備份 .deploy_backup/20261111_091108，LN_DEPLOY_FORCE=1：使用者的會議在 15 分鐘內，部署腳本預設擋下）：錄音中或 processing 時 POST /api/polish、/api/refine 回 409；前端停用按鈕並顯示原因；LLM 失敗日誌印例外類型。
  - Pi 實測（09:16 e2e 1 分鐘，數位注入，PASS）：processing 期間 POST /api/polish、/api/refine 皆 409「會議紀要還在生成，完成後再試」；PC Playwright 看到 recording／processing 時按鈕停用、狀態列顯示原因，done 後恢復。
  - 同一次潤稿結果（Podcast，無真值）：7 筆修改，至少 3 筆明顯有害（「節目開始前讓我們」→「節目前讓讓我們」、「主客觀條」→「主客觀」、「我們就組成了」→「我們就這樣」）。離線比較「只允許同長度換字與補字」的過濾（.cc_scratch/eval_real.py s2t+struct）：60 分鐘實錄三組有害 15 → 7 筆，但有益 10 → 4 筆、淨編輯距離 +2 → +7，沒有比現行好，未採用。fix 模式維持「效果接近零」的結論。

- 2026-11-11 英文會議：14473f1 高精度逐字稿英文句子改用空格接（原本接成「meeting.，We have」），中英混排仍用「，」；新增 2 個單測。
- 2026-11-11 SenseVoice 語言設定（.cc_scratch/sv/sv_eval.py --language，x86）：
  | 音訊 | zh | en | auto |
  |---|---|---|---|
  | 中文合成會議 5／10／15 分 CER | 0.166／0.177／0.1875 | — | 0.166／0.179／0.1858 |
  | 英文 TTS en_short CER | 0.028 | 0.032 | 0.030 |
  | 英文 TTS en_long CER | 0.073 | 0.074 | 0.075 |
  .229 真實英文新聞（夾一段中文廣告，無真值）輸出的 CJK 字數：zh 1125、en 3、auto 1102。zh 把英文段辨成中文亂碼；en 把中文廣告辨成英文亂碼；auto 英文段正常、中文廣告正確。
  → 5fb7473：refine_transcript.ASR_LANGUAGE 預設 auto（環境變數 PI5_SENSEVOICE_LANGUAGE 可覆寫），新增單測；Windows pytest 563 passed。
  部署 raspi678（10:18，備份 .deploy_backup/20261111_101830，健康檢查通過）。Pi 實測 python3 -m refine_transcript meeting_en_short.wav（127 s 英文 TTS）：asr 7.2 s、diarize 26.1 s，3 位說話人，逐字稿 CJK 字 0（不含說話人標籤）、英文詞 257。
  部署注意：Windows 上 git archive 要加 -c core.autocrlf=false，否則 deploy_on_pi.sh 變 CRLF，在 set -euo pipefail 就失敗（rc=2，未安裝任何檔案）。
- 2026-11-11 raspi543（.229）更新到 14473f1，tools/ci/setup_sherpa_models.sh 直接從 HF／GitHub 下載模型（scp 239 MB 太慢，約 0.1 MB/s，已放棄）；/api/refine 回 unavailable=null（可用）。.229 給其他人測試，之後部署不加 LN_DEPLOY_FORCE。
- 2026-11-11 .228 接 USB 音訊 Plextone GS3（ALSA card 2；sink alsa_output.usb-GS3_GS3_20180508-00.analog-stereo，source alsa_input.usb-GS3_GS3_20180508-00.analog-stereo）：硬體 PCM 音量原本 0%，PipeWire sink 音量設 1.0 後 PCM 100%。GS3 喇叭播放、同時錄音的電平：藍牙耳麥 −39.7 dBFS、GS3 麥克風 −53 dBFS；示範錄音逐字稿只出現「×.」，已取消。
  - 10:06–10:26 多次播放（ffmpeg→pulse、pw-play、aplay plughw:2,0 44.1 kHz 直送），使用者現場都聽不到。數位端正常：pcm0p status RUNNING、hw_ptr 前進；sink monitor mean −26.4 dB／max −10.6 dB，與原檔相同。
  - ALSA 只有 PCM Playback Switch／Volume、Mic Capture Switch／Volume。USB ID 8888:1234（非正式廠商 ID）；核心警告「Unlikely big volume range (=999), cval->res is probably wrong」，PCM 原始值 0–999、Mic 0–3996。插上時預設 PCM 0、Mic 3932/3780，WirePlumber 隨即設為 999／3996。
  - 喇叭→GS3 麥克風自測：PCM {0,250,500,750,999} × Mic {0,1000,2000,3000,3996}，1 kHz 測試音全部偵測不到（1 kHz 相對鄰頻 −2.2～+1.1 dB）。Mic 0 為數位靜音；Mic 1000–3000 底噪都是 −76.7 dBFS（不隨增益變）。使用者敲麥克風、講話時峰值只到 −39／−45 dBFS。結論：類比輸入幾乎沒有訊號；喇叭端無法用麥克風自測。
  - 推測（未驗證）：兩支 3.5 mm 插頭插反，或插在 4 極孔；或 GS3 機身的喇叭／麥克風靜音鍵、音量轉盤（產品資料有，Pi 看不到）。已請使用者現場檢查。10:25:44 起循環播放語音最多 30 分鐘，麥克風每秒記錄於 Pi /tmp/gs3_meter_cont.log；停止：touch /dev/shm/gs3_stop 後 pkill -x pw-play。
  - 10:37 解決：使用者把 Pi 移到關門的小房間、調大 GS3 硬體音量、Pi 重開機。之後 1 kHz 相對鄰頻 +21.3 dB，麥克風 −23～−30 dBFS，15 秒錄音的 SenseVoice 逐字稿與正在播的會議內容一致。三個動作中是哪一個修好的未確定（推測硬體音量）。
  - 換 USB 口時 PipeWire 會把播放／錄音串流改接到預設裝置（藍牙耳麥）；自測腳本改用 pw-play／pw-record 加 node.dont-fallback／node.dont-reconnect。

### 2026-11-11 GS3 接進系統、聲學實測、ASR 比較、逐句分說話人（使用者 10:43 指示：GS3 白天也可整天測；SenseVoice／CAM++ 深入改良並與 Whisper 比較）
- 系統整合（6ba1c9d，部署 .228 10:58，備份 20261111_105806）：沒有藍牙耳麥時錄 USB 麥克風；偏好 bluetooth／usb 存 data/mic_preference.json；
  GET/POST /api/config/mic；前端「🎙️ 錄音麥克風」切換鈕（Playwright 實點來回切換正常）。
  正式路徑實測（不用 ln_force_source，偏好 usb）：log「偏好 USB 麥克風：alsa_input.usb-GS3…」，1 分鐘會議 CER 0.2458、事實召回 0.818；測完改回 bluetooth。
- e2e 聲學模式（a5a727e）：--play-sink／--source。GS3 聲學 e2e 全部門檻 PASS：
  | 會議 | Hailo 即時 CER／事實 | SenseVoice CER／事實 | 紀要回顧召回／議題覆蓋 | 紀要延遲 |
  |---|---|---|---|---|
  | 5 分（m_1794365242） | 0.2206／0.896 | 0.1812／0.881 | 1.0／1.0 | 129 s |
  | 10 分（m_1794367149） | 0.2555／0.807 | 0.1915／0.864 | 0.833／1.0 | 80 s |
  錄音相對原檔延遲 1.62–1.64 s（互相關估計，/home/pi/ln_e2e/acoustic_gs3/shift_fixture.py），說話人評分用平移後的 fixture。
- ASR 比較（5 分會議，Pi 5，compare_asr.py；faster-whisper 參數同 voice_pipeline 的 CPU 路徑，beam 5 另加）：
  | 引擎 | 乾淨 CER（不計數字） | GS3 聲學 CER（不計數字） | RTF |
  |---|---|---|---|
  | SenseVoice small int8 | 0.163（0.056） | 0.181（0.078） | 0.05 |
  | faster-whisper small int8 beam 5 | 0.178（0.083） | 0.182（0.083） | 0.65 |
  | faster-whisper small int8 beam 1 | 0.266（0.181） | 0.212（0.119） | 0.44 |
  | Hailo Whisper-Small 即時（NPU） | 0.2277（0.145）* | 0.221（0.144） | CPU 0 |
  *12:22 數位 e2e 5 分（/home/pi/ln_e2e/digital_1111/5min，PASS，紀要延遲 91.7 s）。「不計數字」去掉阿拉伯與中文數字，排除 ITN 格式差異
  （/home/pi/ln_e2e/acoustic_gs3/cer_table.py）。
  結論：SenseVoice 準確度最好（不計數字：乾淨 5.6% vs Whisper beam 5 8.3%、Hailo 即時 14.5%），速度快 9–13 倍；維持「錄音中 Hailo Whisper、錄音後 SenseVoice」。
- 分說話人改為逐句法（DIARIZE_METHOD=sentence）：每句（SenseVoice VAD 句子，≥ 1.0 s）算 CAM++ 嵌入、sherpa FastClustering 門檻 0.6；短句借時間上最近的長句。
  句子級正確率（一對一對應，.cc_scratch 外的 /home/pi/ln_e2e/sec_test、acoustic_gs3 腳本）：
  | 音訊 | pyannote（舊） | 逐句法 0.6／1.0 s |
  |---|---|---|
  | 合成 5／15／30 分（x86） | 86.4／76.4／92.9% | 100／100／100%（4 人） |
  | 合成 60 分（Pi） | 96.5%，6 人 | 100%，4 人（門檻 0.5 那輪；最終參數見下） |
  | GS3 實錄 5 分 | 90.0%，4 人 | 100%，4 人 |
  | GS3 實錄 10 分 | 84.1%，5 人 | 96.6%，5 人 |
  耗時（Pi）：5 分 5.4 s（pyannote 67 s）、10 分 10.6 s（139 s）、60 分 74 s（824 s）。
  門檻掃描：合成會議 0.65 起兩個相近女聲（HsiaoChen／HsiaoYu）併成一人；實錄 0.5 分成 8–12 人。0.6 是兩者都 ≥ 96% 的唯一值，邊界窄。
  其他嵌入模型（逐句法，同資料）：ERes2Net base 合成 ≤ 0.7 正確、實錄 10 分需 ≥ 0.75，沒有共同區間；ERes2NetV2、ERes2Net large、CAM++ zh_en advanced 合成區間不比 CAM++ 寬；
  WeSpeaker ResNet34-LM 實錄 74–77%。嵌入先減會議平均再分群：實錄大幅變差，不採用。小群併入大群（< 5% 時長）：會把只講一行的第 4 人併掉，不採用。
  限制：逐句法切不開同一句內換人（VAD 停頓 < 0.25 s）；合成資料沒有搶話，真人會議未驗證。PI5_DIARIZE_METHOD=pyannote 可切回。
  - 3fcf849（門檻 0.6、無合併）部署 .228 11:38（備份 20261111_113813）；/api/refine 對 m_1794367149：done、diarize_method=sentence、96.6%、5 人。推送 gitlab／origin 9fa2ef8..a643cf0。
  - 實錄 10 分多出的第 5 群：HsiaoChen 的 6 句（全是同一人，群都純）。群中心餘弦（CAM++）：同一人被拆開 0.875；不同人最高 0.700（HsiaoChen~HsiaoYu，兩段實錄），乾淨 0.641。
    → 加「群中心 cos ≥ 0.8 就合併」並把門檻改 0.55：實錄 5／10 分 100%／100%（4 人），合成 5／15／30（x86）、60（Pi）全 100%（4 人）。
    合併的掃描（門檻 0.5／0.55／0.6 × 合併 0.75／0.8／0.85）：實錄 10 分只有門檻 0.5 為 99.4%（5 人），其餘 100%；合成全部 100%。
  - 240 分（Pi，meeting_240min.wav，2647 句）：門檻 0.6 無合併（3fcf849 的完整 CLI）100%、4 人，分說話人 283.7 s（pyannote 3258 s、94.0%、8 人）；
    同一批句子用門檻 0.55＋合併 0.8 也是 100%、4 人（門檻 0.5 為 99.96%、多 1 個 1 句的群）。此輪 ASR 1547.7 s 是與其他測試同時跑的值（單獨跑約 653 s）。
  - b4c9140（門檻 0.55＋合併 0.8＋PI5_VAD_MIN_SILENCE）部署 .228 12:21（備份 20261111_122107）；/api/refine 對 m_1794367149：100%、4 人，asr 28.6 s、diarize 10.6 s。
- 2026-11-11 13:07 GS3 聲學 30 分（m_1794371487，b4c9140，PASS）：Hailo 即時 CER 0.2615（不計數字 0.163）、事實 0.922；SenseVoice CER 0.2061（不計數字 0.0709）、事實 0.894；
  逐句分說話人 4 人、句子級 99.2%（495 句）、行級 99.2%；asr 78.1 s、diarize 28.5 s；紀要回顧召回 0.833、議題覆蓋 1.0、延遲 213 s。延遲 1.63 s。
- 2026-11-11 13:35 GS3 聲學 60 分（m_1794375319，b4c9140，PASS；/home/pi/ln_e2e/acoustic_gs3/20261111_133515_60min）：
  Hailo 即時 CER 0.2835（不計數字 0.1781）、事實 0.9213；SenseVoice CER 0.2214（不計數字 0.0703）、事實 0.9282；
  逐句分說話人 4 人、句子級 100%（1004 句）；asr 158.5 s、diarize 59.8 s；紀要回顧召回 0.667、議題覆蓋 1.0、延遲 443 s；錄音中 CPU 2.6%、最高 54.0 °C。
- GS3 怪音（11-11 15:14 使用者在小房間聽到「怪音、不是正常的話」）：當時沒有任何播放行程、PipeWire 沒有播放串流（背景只跑離線分說話人重驗）。
  GS3 麥克風量到約 1.6–2.0 kHz、音高飄移的聲音（RMS 約 600，int16）；暫停計算 3 s 後 RMS 11.6，恢復後又出現 → 跟 Pi CPU 滿載同步。
  把 GS3 的 PCM Playback Switch 關掉前後一樣（RMS 593／603）。來源未定：Pi／電源線圈聲、USB 雜訊進 GS3 麥克風、或 GS3 類比功放（PCM 靜音擋不到）。
  錄音中 CPU 只有 2.6%（上面 60 分），所以對錄音本身影響小；錄音後的 SenseVoice／分說話人滿載時才會出現。待使用者現場分辨聲音從哪裡出來
  （/home/pi/ln_e2e/acoustic_gs3/load_ab.sh：滿載／閒置每 10 s 切換；gs3_demo.sh：播 30 s 原會議同時錄、立刻轉文字）。
  16:17 跑過 load_ab.sh 與 gs3_demo.sh（30 s 播放錄音轉文字正常）；使用者 17:29：來源先不管，下次再注意。
- 後續 #7 錯誤分類（30 分 GS3 實錄的 SenseVoice 逐字稿 vs fixture，去數字後 difflib 對齊，.cc_scratch/gs3/errs.py；Windows 沒有 OpenCC，所以這裡沒做 s2twp 正規化）：
  - 不是辨識錯：「台→臺」35、「台設備→臺裝置」7 —— 來自 to_taiwan_traditional 的 OpenCC s2twp（實測 s2twp：一台设备→一臺裝置；s2tw：一臺設備）。
    Pi 上 scoring.norm 兩邊都做 s2twp，所以表內 CER 不含這類差異；但使用者看到的逐字稿會把「設備」寫成「裝置」、「台」寫成「臺」。另「荧幕」三種設定都轉成「熒幕」（台灣用「螢幕」）。
  - 指標假象：「分之」刪除 29 次（參考「百分之五」去數字後剩「分之」，SenseVoice ITN 輸出「5%」去數字後為空）。
  - 真的辨識錯（同音／近音）：資安→自然 4、韌（體）→任 7、課（長）→科 7、副（理）→護／富／部 5、楊→羊／洋 7、工→公 7、支→只 7、仁→人 7、初→出 7、再→在 6、到→道 6、宣→軒 3。
    多為人名與職稱、專有名詞；SenseVoice 不支援熱詞（hotwords）。改善需要「使用者自訂詞表」類功能或換支援熱詞的模型，屬產品決定，未實作。
- 逐句分說話人的弱點：快速換人（x86 雲端工作區 /home/claude/fastturn；make_fast.py 把合成會議逐行剪掉 TTS 前後靜音後重新拼接，
  同一人兩行停 0.35 s，換人停 gap）。fast10／fast15：gap 0.05–0.3 s（seed 1／2，79／117 次換人）；mid10：gap 0.3–0.6 s。指標：frame 級（10 ms）正確率。
  - Silero VAD 對短停頓很鈍：min_silence 0.25 只切開 fast10 6／79、mid10 28／79 個換人點；0.1 為 32／79、42／79。
  - 現行（每個 VAD 句一個嵌入）：fast10 41.9%（3 人，56 句中 38 句跨人）、fast15 44.2%、mid10 45.8%。VAD 0.4：fast10 38.0%、fast15 38.8%。
  - 舊 pyannote：turn 本身 78.2%，但句子對到 turn 後 53.8%（fast10）。
  - 切句候選（frame 正確率 fast10／fast15／mid10；原合成 5／15／30 分）：
    | 做法 | 快速換人 | 原合成會議 |
    |---|---|---|
    | 長句內 1.5 s 視窗比對群中心再切 | 61.8／62.4／— | — |
    | pyannote 換人點切句＋pyannote 標籤（V1） | 77.5／—／— | 需跑 pyannote（慢 10 倍） |
    | pyannote 換人點切句＋逐句分群（V2） | 81.8／—／— | 同上 |
    | 靈敏 VAD（0.1 s）停頓切句＋逐句分群（V3） | 76.7／70.4／70.5 | 100／100／100（4 人） |
    | V3＋token 間隔 ≥ 0.35 s 也切（V4） | 86.1／84.7／94.3 | 90.9／87.9／89.5（9–14 人） |
    | V3＋token 間隔 ≥ 0.45 s 也切 | 82.0／78.0／91.5 | 93.3／91.9／92.8（9–14 人） |
    | V3＋長段（≥ 3 s）滑動視窗比對群中心再切（V5；視窗 1.5 s、步進 0.75 s、連續 2 窗） | 91.8／89.7／95.3 | 100／100／100（4 人） |
    V5 其他參數：步進 0.5＋連續 3 窗 90.4／90.9／96.1；步進 1.0＋連續 2 窗 88.8／88.5／94.2。視窗成本（x86 2 核）：30 分 1199 窗 22.1 s。
    → 採用 V3（ff783f3）＋V5（2d52f47）。Pi 驗證（/home/pi/ln_e2e/sec_test/v3/v3_run.sh、v3b_run.sh；frame 正確率，舊法＝b4c9140 不切段）：
    | 音訊 | 舊法 | V5 | V5＋同句借（4301405） | V6（6f7e98b，x86） |
    |---|---|---|---|---|
    | GS3 實錄 5／10／30／60 分 | 100／100／99.74／100（60 分取 e2e 的 refine.json） | 99.49／99.79／99.45／99.68 | 同 V5 | 100／100／99.74／100（4 人） |
    | 快速換人 fast10／fast15／mid10 | 41.9／44.2／45.8（x86） | 91.3／90.5／97.0 | 91.3／90.3／97.0 | 92.0／90.1／96.2（x86；V5 在 x86 為 92.3／90.6／96.2） |
    | 乾淨合成 5／60 分 | 100／100（60 分為句子級） | 100／— | 100／100（4 人） | 5／15／30 分 100（x86） |
    V5 代價（Pi，乾淨 5 分）：asr 15.8 → 19.2 s、diarize 6.5 → 14.2 s；乾淨 60 分 diarize 168 s（舊法約 60 s）。
    V5 實錄退步的原因：切出的 1.0–1.2 s 片段自己算嵌入，分錯群（實錄 5 分「週五回報。」），或同字片段自成一群（60 分三個「週X回報。」→ 第 5 人）；
    一句切成三段都 < 1.0 s 時整句沒有嵌入，後面的短句「名額20。」借到下一個人（實錄 10 分）。4301405（短片段先借同句）沒解決，因為這兩種都不是它處理的情況。
    V6：embedding_units()——未切開的句子 ≥ 1.0 s、切開的片段 ≥ PIECE_MIN_EMBED_S 各自一個單位，切開後沒有夠長片段時整句當一個單位。
    PIECE_MIN 掃描（調參集：實錄 5 分＋fast10）：1.0 → 99.49／92.29、1.1 → 100／92.29、1.25 → 100／92.04、1.5 → 100／91.06、2.0 → 100／86.71。
    1.1 驗證：實錄 10／30 分 100／99.74、fast15 90.62、mid10 96.21，但實錄 60 分 99.86%、5 人（Pi 同值）→ 改 1.25（60 分 100%、4 人；fast15 90.11）。
    剩下的錯（實錄 30 分 0.26%，舊法相同）：Yunxi 一行 4 s 的話，VAD 只抓到兩個 < 1 s 的短句，附近沒有他的長句可借。
    想省視窗時間（乾淨 60 分 diarize 168 s vs 舊法約 60 s）：用「長段整段嵌入對自己群中心的 cos」當門檻跳過視窗 → 不可行，
    fast10 真的被視窗切開的 22 段 cos 最高 0.921，cos ≥ 0.8 跳過會漏掉 18 段（win_gate.py）。
    （x86 調參工具：.cc_scratch/v6/{cache_asr.py,eval_var.py,wrong_v.py,refine_transcript_flags.py}，同一份 transcribe 結果快取後換參數重跑分說話人；
    原本在雲端工作區 /home/claude/v6，session 結束會消失。）
    Pi 驗證 6f7e98b（v7_run.sh，16:35–16:54）：實錄 5／10／30／60 分 100／100／99.74／100%（4 人，與舊法相同），
    fast10／mid10／fast15 91.0／97.0／89.8%（舊法 42／46／44%），乾淨 5／60 分 100／100%（4 人）；乾淨 60 分 asr 211.7 s、diarize 172.5 s。
  - VAD 0.4 在快速換人上更差 → 後續 #9 建議維持 0.25。
- 台灣用字修正（ab9e882，summary_utils.to_taiwan_traditional，voice_pipeline 改用同一份）：數字後「周」→「週」、「熒幕」→「螢幕」、「輪迴歸」→「輪回歸」。
  SenseVoice 實錄 10／30／60 分 CER 0.1915／0.2061／0.2214 → 0.1890／0.2038／0.2188，事實 0.864／0.894／0.928 → 0.879／0.908／0.943；
  Hailo 即時（實錄 10／30／60）與乾淨合成 5／15／30 同方向，沒有變差。來源：SenseVoice 漏的 45 個事實裡 6 週×4、螢幕亮點×2 等是轉換問題不是聽錯。
- Whisper 比較補實錄 10／30 分（x86 跑 faster-whisper small int8，參數同 compare_asr.py；.cc_scratch/fw，CER 用 tools/e2e/scoring.py）：
  | 引擎 | 實錄 10 分 CER（不計數字） | 實錄 30 分 CER（不計數字） | 30 分事實 |
  |---|---|---|---|
  | SenseVoice | 0.1915（0.0674） | 0.2061（0.0709） | 0.894 |
  | faster-whisper small beam 5 | 0.1905（0.0846） | 0.1980（0.0755） | 0.939 |
  | faster-whisper small beam 1 | 0.2450（0.1402） | 0.2353（0.1106） | 0.953 |
  | Hailo 即時 | 0.2555（0.1579） | 0.2615（0.1630） | 0.922 |
  30 分時 Whisper beam 5 總 CER 與事實較好，「不計數字」仍是 SenseVoice 最低；Pi RTF SenseVoice 0.05 vs Whisper beam 5 0.65（60 分約 3 分 vs 39 分）。
- 使用者 11-11 16:30 三項要求（443d8c9，未部署）：
  1. 每一區標出實際用的 ASR／VAD：speech_to_text(info_out=) 依實際路徑回報（Hailo 結果帶 HEF 名稱與 VAD 說明），meeting_minutes.SttCombo 統計（混用列段數），
     存 metrics 與 MeetingResult.stt_engine／stt_vad／stt_post；高精度回 asr／vad／diarize／post（refine_transcript.pipeline_labels）；潤稿顯示 LLM 後端與模型。
  2. 完整逐字稿區只放 ASR 原文：MeetingResult／JobStatus.transcript_live（即時切片串接），錄音後不再換成「tidy＋fix_meeting_terms」版；transcript 照舊給紀要。
     注意：Hailo 引擎在每個切片內已經做 OpenCC＋fix_meeting_terms（hailo_whisper/engine.py），所以「原文」是切片後處理後的文字；資訊列的「後處理」有寫出來。
  3. 潤稿分兩區（① 修同音字與漏字、② 整段重新潤稿）各自保留；後端 difflib 字元級 segments，網頁標色：同音字（替換）橘、漏字（補上）綠、改寫藍、刪掉的字刪除線，滑過看原文。
  驗證：Windows pytest 615 passed（另 3 個 Windows 專屬 socket 失敗、test_bt_link_stats 需要 fcntl，與本次無關）；Playwright 430 px mock 模式實點兩區與資訊列。
- SenseVoice VAD 掃描（/home/pi/ln_e2e/sec_test/vad_sweep.py，min_silence × max_speech × 門檻）：
  | min_silence | 實錄 5 分 CER（句數） | 實錄 10 分 CER（句數） | 乾淨 5 分 CER（句數） |
  |---|---|---|---|
  | 0.25（現行） | 0.181（90） | 0.1915（176） | 0.163（59） |
  | 0.4 | 0.170（64） | 0.184（126） | 0.164（55） |
  | 0.6 | 0.169（59） | 0.1815（118） | 0.162（49） |
  max_speech 12 與 20 結果相同；VAD 門檻 0.35 乾淨音檔句數掉到 37／28（-55 dBFS 底噪讓 VAD 不斷開，跨人風險），不採用。
  min_silence 調大會把停頓短於它的換人併成同一句（逐句分說話人分不開），合成資料換人停頓 ≥ 0.8 s 量不到 → 維持 0.25，加 PI5_VAD_MIN_SILENCE 供真人會議 A/B；已請使用者決定。

## 潤稿改善（11-11 夜，使用者 17:56「效果很不好」、18:24「不要問，自測改到最佳 DONE」）
- 使用者那份 5 分鐘真人錄音（m_1794389683）：rewrite（Hailo qwen3:1.7b）12 處改動裡 8 處只是「,」→「，」；fix（JSON 清單）0 處。
  根因：完整逐字稿區的 Hailo 即時稿錯太多（「魚傘我只用魚脖子」，同段高精度稿為「雨傘…鋁箔紙」），1.7B 小模型猜不回原意。
- 量測工具：Pi /home/pi/ln_e2e/polish_eval/polish_eval.py（.cc_scratch/pe/），GS3 實錄 a5（調）、a10／a5b（驗），tools/e2e/scoring.py。
  數字為 CER／不計數字 CER／事實召回，基準是台灣用字修正後的稿。
  | 來源／做法／模型 | 實錄 5 分 | 實錄 10 分 |
  |---|---|---|
  | Hailo 即時稿（不潤） | 0.2206／0.1442／0.896 | 0.2545／0.1567／0.821 |
  | SenseVoice 稿（不潤） | 0.1791／0.0757／0.896 | 0.1890／0.0645／0.879 |
  | 即時稿 fix-JSON，Hailo／CPU | 0.2196／0.1430／0.896；不變 | — |
  | SV 稿 fix-JSON，Hailo／CPU | 幾乎不變；不變 | — |
  | 即時稿 fix-全文，Hailo qwen3:1.7b | 不變（0 處，照抄） | — |
  | 即時稿 fix-全文≤4 字，CPU qwen2.5:3b | 0.2146／0.1371／0.910 | — |
  | SV 稿 fix-全文≤4 字，CPU | 0.1781／0.0721／0.896 | 0.1880／0.0609／0.871（事實掉 1 個） |
  | SV 稿 dual（SV 為主＋即時稿對照），CPU | 0.1771／0.0721／0.896（兩倍時間） | — |
  | 即時稿 rewrite，Hailo | 0.2206（不變，只改標點） | — |
  | SV 稿 rewrite，Hailo | 0.1771／0.0733／0.896 | — |
  | **SV 稿 fix-全文＋只收同音字與 1 字補字，CPU** | **0.1761／0.0721／0.896** | **0.1825／0.0568／0.879** |
  | 即時稿 fix-全文＋同音字，CPU | 0.2176／0.1407／0.896 | — |
  （「同音字」兩列是同一批模型輸出離線重算：.cc_scratch/pe/out、.cc_scratch/pe/pinyin_eval.py；拼音近音（zh/z、ing/in…）放寬會在 10 分掉 1 個事實，不採用。）
  CPU qwen2.5:3b 的「≤ 4 字小修改」約一半改錯：吳副理→吳部長、週五前→週前、客訴→客單、任體更心→修理更正；同音限制把這些都擋掉，
  留下行成→行程、當肌→當機、一提示→議題是、詩丹→試單、議提→議題 這類。
- 實作（已 commit）：0fa3331（fix 改輸出全文＋對齊、CPU qwen2.5:3b 優先 Hailo 備援、串流可在錄音開始時中斷、潤稿來源可選高精度稿且預設用它）、
  0d4202a（會議整理完成後自動跑高精度逐字稿，PI5_AUTO_REFINE=0 可關；#5 前半）、e3d351e（只收同音字與 1 字補字；pypinyin，.228 已裝 0.55.0）。
  Pi 驗證正式程式（run_pe4.sh，deploy_e3d351e，/api/polish 同一條路徑，18:58–19:25；基準不含已拿掉的「輪迴歸」修正）：
  | 資料 | SenseVoice 稿 → fix | Hailo 即時稿 → fix |
  |---|---|---|
  | 實錄 5 分（調參） | 0.1802／0.0768／0.896 → 0.1771／0.0733／0.896（2 處） | — |
  | 實錄 10 分（驗） | 0.1905／0.0662／0.879 → 0.1845／0.0591／0.879（9 處） | 0.2545／0.1567／0.821 → 0.2520／0.1538／0.836 |
  | 實錄 5 分第二次錄 a5b（驗，未參與調參） | 0.1731／0.0662／0.910 → 0.1670／0.0591／0.910（5 處） | 0.2561／0.1856／0.881 → 0.2530／0.1832／0.896 |
  全部 CER 下降、事實召回不降。耗時（CPU qwen2.5:3b）：5 分約 218 s、10 分約 470 s。
  另試提示詞直接要求「改同音錯字」並給通用例子（因該→應該、再接再勵→再接再厲；例子都不在測試語料，fixhp，run_pe5.sh）：
  CPU 實錄 5 分 SV 稿 0.1802 → 0.1791、事實 0.896 → 0.866（改錯人名等），比現行 fix 差 → 不採用；Hailo qwen3:1.7b 仍 0 處。
  部署 b739668（含 0fa3331、0d4202a、e3d351e）到 .228 19:17（備份 20261111_191708）。
- 速度：CPU qwen2.5:3b fix 全文輸出，實錄 5 分約 220 s、10 分約 570 s（60 分鐘會議約 1 小時，只在錄音後跑，錄音一開始就停）。
- 迴圈與排程：互動 session 每 25 分 send_later 自我喚醒並續期互動鎖；每小時排程（trig_01XfezGs1zV3uroLZy1NZm4D）在鎖有效時只讀。
  18:23 那輪每小時排程在鎖續期前已開跑：commit e9462b7（拿掉「輪迴歸」修正，理由是只為測試語料）並在 18:35 部署 .228。
  想更新每小時排程的提示詞（update_trigger）會要求使用者確認，使用者不在，未送出。
- 19:32 部署後驗證（post_deploy_check.sh，deploy_b739668，GS3 5 分 e2e m_1794396758）：e2e 20 項 0 失敗；Hailo 即時 CER 0.2662、
  SenseVoice 0.1751、事實 0.8806；會議整理完成後自動高精度逐字稿有跑（19:39:46 log「[AutoRefine] 開始」），分說話人逐幀 1.0、4 人；
  /api/polish fix（來源 refine）282 s：CER 0.1751 → 0.1731、事實 0.8806 不變、說話人標籤 41／41 保留。19:47 推送 origin、gitlab（227747e..b739668）。
- 19:50 Playwright 真實頁面（.228）發現：<details> 卡片收合時 innerText 是空字串（逐字稿卡收合 closedLen 0；高精度卡預設收合，
  refineText innerText 0、textContent 1308）。結果：潤稿來源「高精度逐字稿」一直被停用、實際永遠用即時稿；逐字稿卡收合時高精度結果會被清掉。
  修正 9b73333（plainText() 不依賴版面、高精度稿用 textContent、高精度結果更新後同步潤稿來源），19:55 部署 .228（備份 20261111_195519）。
  驗證：本機 mock 4 種情境（收合時取字含換行、來源預設 refine、ln-state 不清結果、逐字稿真的清空才清）；
  真實頁面按「高精度逐字稿」後（卡片仍收合）來源 = refine、未停用。
- 19:57 錄音中斷潤稿實測（cancel_test.sh，/proc 每秒 CPU 差）：潤稿生成中 CPU Ollama 約 400%（4 核全滿）；開始錄音後 1 秒內 Ollama 行程結束，
  錄音 +2～+8 s 皆 0%；/api/polish state=stopped、0/3、stopped=True。錄音不會和潤稿搶 CPU。
- 20:00–20:30 重新潤稿 (rewrite) 後端 A/B（同一版程式 9b73333，run_pe6.sh／run_pe7.sh；CER／事實召回）：
  | 資料／來源 | CPU qwen2.5:3b | Hailo qwen3:1.7b |
  |---|---|---|
  | 實錄 5 分 SV 稿（調） | 0.1802 → 0.1893，事實 0.896 → 0.866 | 0.1802 → 0.1781，事實不變 |
  | 實錄 5 分第二次錄 SV 稿（驗） | 0.1731 → 0.1751 | 0.1731 → 0.1680，事實不變 |
  | 實錄 5 分第二次錄 Hailo 即時稿 | 0.2561 → 0.2480 | 0.2561 → 0.2551 |
  CPU 掉的 2 個事實都是人名「李協理」被改掉（lost_facts.py）。預設來源是高精度稿 → d8cba86：fix 仍 CPU、rewrite 改回 Hailo 優先。
- 20:30 發現：網頁預設送的是帶「說話人N：」標籤的高精度稿，pe6／pe7 量測先拿掉了標籤，沒量到這條路徑。
  label_check.py（a5b 帶標籤，正式程式）：Hailo、CPU 都是 3/3 段被數字檢查擋下 → 網頁重新潤稿等於沒作用。
  rw_label_exp.py 原始輸出：帶標籤送模型時模型拿掉標籤（12/18、0/20、0/6）並漏內容（589 → 422、591 → 470 字）；
  不送標籤、一行一段話時 3 段數字全部保留，但模型會自己拆行（18 → 20、20 → 21、6 → 6）。
  修正 a8ab173：標籤不送模型；輸出用 difflib 對齊切回原本各行（cut_like）、接回標籤；數字被改或長度異常的那一行保留原文（rejected_lines）。
  20:45 部署 .228（備份 20261111_204542）。網頁實際路徑量測（run_pe9.sh，帶標籤高精度稿，rewrite 預設 Hailo）：
  | 資料 | 修正前 | 修正後 |
  |---|---|---|
  | 實錄 5 分（調） | 未量 | 0.1802 → 0.1791，事實不變，標籤 36／36 同序，0 行擋下 |
  | 實錄 5 分第二次錄（驗） | 3/3 段擋下、不變 | 0.1731 → 0.1700，事實不變，標籤 44／44 同序，0 行擋下 |
  | 實錄 10 分（驗） | 未量 | 0.1905 → 0.1900，事實 0.879 → 0.871，標籤 68／68 同序，0 行擋下，408 s |
  10 分掉的事實：「外殼刮傷」被改成「外殠刮傷」（形近字、不同音）。改動很少（5 分 1、3 處，10 分 5 處），網頁以藍色標出可看出。
  結論：重新潤稿從「預設來源下沒作用」變成小幅改善；仍可能改錯單字，所以維持只能手動觸發、標色顯示。
- 21:00 真實頁面（Playwright，m_1794396758，高精度稿，a8ab173）：重新潤稿完成 3 段 197 s、標籤 41／41，但「改寫 0 處」。
  一行對一行的提示詞讓 Hailo 幾乎照抄。離線重放（replay_cut.py：pe7 不帶標籤的 Hailo 輸出用 cut_like 切回帶標籤各行）：
  0.1781、0.1680，與不切相同、標籤同序、0 行擋下 → 0484940 改用原本提示詞＋cut_like，21:09 部署 .228（備份 20261111_210934）。
  網頁路徑量測（run_pe10.sh）：實錄 5 分 0.1802 → 0.1791；第二次錄 0.1731 → 0.1690；10 分 0.1905 → 0.1895（事實 0.879 → 0.871）。
- 10 分掉的事實兩版都是「外殼」被寫成「外殠」「外殔」：殼 E6 AE BC、殠 E6 AE A0、殔 E6 AE 94，只差最後一個位元組（模型逐位元組輸出罕用字出錯）。
  scan_byteerr.py：11 份重新潤稿輸出共 35 處單字替換，同一 64 字區塊的只有這 3 處，其餘 32 處（成→程、體→題、提→題…）都不同區塊。
  0cde038：重新潤稿把同區塊的單字替換改回原字（revert_byte_slips）。離線重放（replay_slip.py）：10 分 0.1895／0.871 → 0.1890／0.879，
  5 分兩份 0 處還原、不變。（規則是從 10 分驗證資料觀察到的，誤判檢查涵蓋 5 分與 10 分全部 32 處正常替換。）
  21:36 部署 0cde038 到 .228（備份 20261111_213632）。真實頁面（m_1794396758，高精度稿）：重新潤稿 3 段 197 s、
  改寫 1 處（一→議，藍色標示）、標籤 41／41、LLM Hailo。Hailo 重新潤稿在這份稿上改得很少，屬模型保守，不是被擋下。
- 21:23–21:33 #5 後半實驗「紀要改用高精度稿」（exp_summary_src.py，正式程式 0484940 的紀要產生＋同一串後處理，獨立行程、不動服務；
  高精度稿去標籤後加 fix_meeting_terms；tools/e2e/scoring.summary_checks）：
  | 資料 | 即時稿：逐字稿 CER → 紀要召回 | 高精度稿：逐字稿 CER → 紀要召回 |
  |---|---|---|
  | 實錄 5 分 | 0.2206 → 1.0 | 0.164 → 0.833（漏 T7 招募負責人） |
  | 實錄 5 分第二次錄 | 0.2561 → 1.0 | 0.1528 → 0.5（漏 T7、T13 出差人、T13 目的地） |
  | 實錄 10 分 | 0.2555 → 0.833 | 0.175 → 0.833 |
  議題覆蓋都是 1.0。逐字稿較準但紀要沒有變好（2 組變差、1 組持平）→ #5 後半不採用。
  22:25–22:47 再各跑 2 次（run_pe12.sh，53154ab）看變異，3 次紀要召回：
  | 資料 | 即時稿 | 高精度稿 |
  |---|---|---|
  | 實錄 5 分 | 1.0／0.833／1.0 | 0.833／0.833／0.833 |
  | 實錄 5 分第二次錄 | 1.0／1.0／1.0 | 0.5／0.833／0.833 |
  | 實錄 10 分 | 0.833×3 | 0.833×3 |
  高精度稿每次都漏「T7 招募負責人」＝標準答案「劉課長」：高精度稿寫「劉科長」（同音、也是正常職稱），逐字稿裡就沒有這個事實
  （recap_in_transcript 5 vs 6）；即時稿是靠 fix_meeting_terms 的職稱規則改成「課長」。結論維持不採用。
- 待使用者決定（21:45 發現，未改）：hailo_whisper/engine.py 的 fix_meeting_terms（即時稿每段都套）是依「84～95 份 e2e 逐字稿」
  統計寫的同音字規則，對準測試會議腳本的固定用語（「第 N 個議題是」、韌體、良率、招募、品質、協理／副理／課長…），
  與「不用測試專用詞表」的規則衝突（同類的「輪迴歸」修正已在 e9462b7 拿掉）。量測：同一份 SenseVoice 稿套用前後 CER
  實錄 5 分 0.1802 → 0.164、第二次錄 0.1731 → 0.1528、10 分 0.1905 → 0.175（低 1.5～2 個百分點）。
  所以即時稿的 CER 與紀要召回有吃到這組規則，SenseVoice 稿沒有（比較時對 SenseVoice 不利，SenseVoice 仍較準）。
  拿掉會改變所有既有指標並影響 .229，屬大型既有行為，留給使用者決定；高精度稿與潤稿都沒有套用它。
- 21:41–21:52 使用者 17:56 嫌「效果很不好」的那份真人錄音 m_1794389683（/dev/shm/audio_cache，沒有標準答案）用正式程式 0cde038 重跑
  （run_user.sh／user_sample.py，輸出 /home/pi/ln_e2e/polish_eval/user_m_1794389683/）：高精度稿 295 s 錄音、辨識 23.2 s、
  分說話人 16.8 s、89 句、5 人；同段「雨傘…鋁箔紙」正確（當時即時稿「魚傘我只用魚脖子」）。
  修同音字（CPU，346 s，4 段）：收 4 處——測施→測試、所→所以、畢竟是→畢竟還是（行中間補字，合理）；
  「在運」行尾補「動」與下一行開頭「動激」重複（錯）。
  → fb5d577：補字只收同一行兩字之間。scan_inserts.py：實錄 5／10 分 5 份 fix 輸出 16 處補字都在行中間，不受影響。
  （更正：fb5d577 的 commit 訊息寫「全文最後補『還』、2/2 錯」是我看差異時誤讀上下文；實際是行中間補字，行尾補字 1 處、錯 1 處。
  程式註解已在下一個 commit 更正。）
  重新潤稿（Hailo，4 段）：主要是去贅字（我我、哦、啊、哎、啊這個），但 cut_like 在「行尾沒有標點」時靠向逗號，
  把「所以你會」等字搬給下一位說話人。→ 53154ab：原文那行不以標點結尾就照對齊位置切。
  replay_moves.py：使用者實錄 30 行搬移 11 → 0；實錄 5／10 分三份新舊都是 0（每行都以標點結尾）。
  21:56 部署 53154ab 到 .228（備份 20261111_215620）。同一份高精度稿重跑（user_m_1794389683_v2，22:06 完成）：
  修同音字 3 處（測施→測試、所→所以、畢竟還是），行尾「動」已擋下；重新潤稿 7 處（去掉我我、哦、啊、哎、啊這個，補 2 個標點），
  跨行搬字 0 處、標籤不變。
- 22:08–22:20 部署後回歸（post_deploy_check.sh，deploy_53154ab，GS3 5 分 m_1794406112）：e2e 20 項 0 失敗；Hailo 即時 CER 0.25、
  SenseVoice 0.1741、事實 0.9254；紀要召回 1.0、議題覆蓋 1.0、紀要延遲 87 s；自動高精度逐字稿有跑，分說話人逐幀 1.0、4 人；
  /api/polish fix（來源 refine）282 s：0.1741 → 0.1731、事實不變、標籤 41／41。
- 22:49–23:19 新錄 10 分保留驗證資料（pdc10.sh，53154ab，m_1794408559，OUT 20261111_224915_10min）：e2e、自動高精度稿都正常；
  /api/polish fix 587 s：0.1845 → 0.1825、事實 0.893 → 0.900、標籤 80／80 同序；rewrite（Hailo）412 s：0.1845 → 0.1840、事實不變、
  標籤 80／80、revert_byte_slips 在新資料還原 2 字。
- 修同音字的上限分析（homophone_headroom.py，高精度稿 vs 標準答案）：錯字裡同長度同音替換 5 分 31／188、31／180 字，10 分 58／411 字；
  LLM fix 只修到約 1／10（任體→韌體、一提→議題、客速→客訴等明顯非詞仍漏）。瓶頸是模型沒提出，不是同音過濾太嚴。
- 23:15 實驗：現成的中文拼寫糾錯 MacBERT4CSC（shibing624/macbert4csc-base-chinese 的 ONNX，onnxruntime 1.31 CPU 4 執行緒，
  /home/pi/models/macbert4csc，474 MB，sha256 前 16 碼 a4d9d6807c0c8bc9；簡體模型：t2s → 模型 → 只取改到的位置轉回 s2twp）
  ＋同一道同音過濾（csc_eval.py／csc_stack.py）。信心門檻在實錄 5 分調（0～0.7 並列，取 0.7），其餘驗證：
  | 資料 | 原稿 | CSC（0.7） | LLM fix（CPU qwen2.5:3b） | LLM 後再 CSC |
  |---|---|---|---|---|
  | 實錄 5 分（調） | 0.1802 | 0.1781（4 s） | 0.1771（約 220 s） | 0.1761 |
  | 實錄 5 分第二次錄 | 0.1731 | 0.1690（4 s） | 0.1670 | 0.1680（事實 0.910 → 0.896） |
  | 實錄 10 分 | 0.1905 | 0.1875（8 s） | 0.1845（約 470 s） | 0.1845 |
  | 新錄 10 分 | 0.1845 | 0.1835（8 s） | 0.1825（587 s，事實 +1） | 0.1820 |
  事實召回 CSC 都不變；記憶體 RSS 814 MB。LLM 單獨最穩（4 組中 3 組最準），CSC 稍差但快 50～80 倍（60 分鐘會議 LLM 估約 1 小時，CSC 約 1 分鐘）；
  疊加不一致（一次掉事實）不採用。未改正式程式：換引擎要新增 474 MB 模型與新執行路徑，屬架構取捨，留給使用者決定。
- 23:23–00:47 新錄 30 分長會議（pdc10.sh 30，53154ab，m_1794410626，OUT 20261111_232341_30min）：e2e errors 0；
  Hailo 即時 CER 0.2694、事實 0.927；SenseVoice 0.2007、事實 0.908（辨識 101 s、分說話人 43.4 s、4 人）；紀要召回 0.667、議題覆蓋 1.0、紀要延遲 200 s。
  /api/polish fix 1587 s（13 段）：0.2007 → 0.1968、事實不變、標籤 246／246 同序（改 19 字、補 1 字）。
  CSC 對照（csc_stack.py）：CSC 0.1987（24.7 s）、LLM fix 0.1968、LLM 後再 CSC 0.1961，事實都不變。
  rewrite（Hailo）1165 s：0.2007 → 0.1994、事實不變、標籤 246／246 同序、rejected_lines 2。e2e junit 20 項 0 失敗。
- 00:52 25d946a（feat：修同音字可選 MacBERT4CSC，PI5_POLISH_FIX_ENGINE=csc；預設仍是 llm，行為不變）部署 .228（備份 20261112_005200）。
  tools/ci/setup_csc_model.sh 在 .228 重跑：套件已有、model.onnx／tokenizer.json sha256 相符。
  正式程式路徑整合驗證（csc_integ.py，PI5_POLISH_FIX_ENGINE=csc）：實錄 5 分 0.1802 → 0.1781、第二次錄 0.1731 → 0.1690、
  10 分 0.1905 → 0.1875（與 csc_eval.py 相同），事實不變、標籤同序，含載入 5.3／5.4／8.7 s。
  要切換：在 pi5-dispatcher-api.service 加 Environment=PI5_POLISH_FIX_ENGINE=csc 後重啟（待使用者決定）。
- 00:53–02:10 新錄 60 分長會議（run_acoustic.sh 60，25d946a，m_1794416006，OUT 20261112_005322_60min；pdc10.sh 的等待上限 2000 s
  不夠 60 分 fix，改由 pdc_follow.sh 接手、每模式最多等 2 h）：suite PASS（0/1 失敗）、errors 0；Hailo 即時 CER 0.2766、事實 0.936；
  SenseVoice 0.2153、事實 0.943（辨識 218.8 s、分說話人 87.6 s、4 人）；紀要召回 1.0、議題覆蓋 1.0、紀要延遲 485 s。
  /api/polish fix 3238 s（27 段，54 分鐘）：0.2153 → 0.2117、事實不變、標籤 448／448 同序（改 31 字、補 3 字）。
  CSC 對照（csc_stack.py）：CSC 0.2137（49.2 s）、LLM fix 0.2117、LLM 後再 CSC 0.2108，事實都不變。
  rewrite（Hailo）2410 s：0.2153 → 0.2133、事實不變、標籤 448／448 同序、rejected_lines 3、revert_byte_slips 還原 5 字。
  Windows pytest：tests 617 passed，3 個既有的 Windows 限定失敗（stt_worker／npu_share 子行程 socket），test_bt_link_stats 需 fcntl 略過。

## 排程輪次紀錄（2026-11-10 20:24 起，台北時間）
- 互動鎖：本輪 20:24 已過 19:50，忽略。Pi state=done、無 real_exp.py，允許評估；後續 #1（喇叭／耳麥）依排程指示不做。
- 後續 #2 長會議：60 分鐘完成（見上方量測紀錄，未 OOM）。240 分鐘：2026-11-10 20:28 起在 Pi 背景跑（.cc_scratch/sv/run_240.sh，音檔 /home/pi/ln_e2e/data/meeting_240min.wav，nice 10）；腳本會在 state 為 recording／processing 時自行 pkill。輸出 /tmp/refine_240min.jsonl、/tmp/refine_240min.err（結束行 EXIT n；ABORT／KILL 行表示沒跑完）。結果見量測紀錄（21:33）。120 分鐘未單獨跑。
- 後續 #3 句子合併（已部署 21:35）：code_dispatcher/refine_transcript.py 新增 MERGE_GAP_S = 0.6：同一人相鄰兩句停頓 ≤ 0.6 s 時，前句結尾的「。」改「，」；「？！」不改，跨人不併。tests/test_refine_transcript.py：2 個舊期望值依新規則更新，新增 4 個單測。Windows pytest：tests（同 CLAUDE.md 的 ignore 清單）558 passed。
  - 另修測試（與本改動無關）：Windows 上 3 個子行程測試因子行程 stdout 為 cp950 而失敗，已在測試用的子行程設 UTF-8（只改測試，production 路徑不變）。
  - 調參（10 分鐘 fixture，refine_result_10min.json，.cc_scratch/sv/gap_stats.py）：單句行內的句中停頓 27 處，0.224–0.544 s；相鄰行界（句界）62 處，最短 1.504 s → 取 0.6。
  - 驗證（60 分鐘，refine_60min.jsonl）：相鄰單句行界 359 處，最短 0.832 s → 0.6 下誤合併 0 處。句中樣本為 0（60 分鐘的行多為多句，無法判定句中斷點），所以召回率在 60 分鐘未驗證。多句行內的斷點也未以真值驗證。
  - 離線重放（同一份 refine 結果，只比較標點）：60 分鐘「。」696 → 552（改 144 處）；10 分鐘 160 → 122（改 38 處）。去掉標點後文字完全相同；CER 不變（0.3478、0.3530；此 CER 含說話人標籤字元，絕對值不可與上方表格比較）。
  - 已部署（21:35，見量測紀錄）；後續 #3 完成。
- 誤建檔（待使用者手動刪）：/home/pi/ln_stress/meeting_10min.wav（20 MB 複本，本輪誤建，未用到）。依規則不做刪除。

- 2026-11-10 22:28 排程最終輪（台北時間）：互動鎖 19:50 已過期。Pi：/api/status state=done、無 recording／processing；pgrep real_exp.py 無實際程序（只匹配到檢查指令本身）。git：未推送的只有 b2b1f34（文件）。
  - 後續改善清單：#1 需喇叭／耳麥（本排程指示目前不做）；#2–#4 已完成；#5 待使用者決定。無剩餘可做項目。
  - /health 回 status=degraded、redis_connected=false、ollama_running=true、queue_length=0。raspi678 的 redis-server 為 inactive，redis-cli 未安裝；自 2026-11-09 起即如此（ACTIVE_BACKLOG_AND_NEXT_STEPS.md 第 8 項）。本大改的 /api/refine、/api/polish 不依賴 redis，已實測通過。部署腳本的健康檢查只判斷 HTTP 200，故通過；嚴格的 status=healthy 未達成，屬第 8 項，不在本大改範圍，未處理。
  - 本輪未部署、未在 Pi 跑評估。推送 gitlab、origin 完成（bf18d83，含 b2b1f34）。
  - 排程停用未完成：update_trigger 將 trig_01XfezGs1zV3uroLZy1NZm4D 設為 enabled=false 被自動權限分類器拒絕（Cowork Scheduled Task Delete）。排程仍啟用；未以其他途徑繞過。每輪讀到本檔 DONE 且無可做項目時，只需回報、不需再改程式；是否停用由使用者決定。
  - 誤建檔 /home/pi/ln_stress/meeting_10min.wav（20 MB）仍在，待使用者手動刪除。

- 2026-11-10 22:35 互動 session：排程提示已改成「後續改善」版（名稱「claude_localnote 大改後續改善循環」）。新提示要求夜間（19:00–07:00）照 CLAUDE.md 流程做 #1 聲學實測；#1 完成後排程會再嘗試停用，若仍被權限拒絕，由使用者手動停用。

- 2026-11-10 23:24 排程輪次（台北，夜間窗）：互動鎖 19:50 已過期（已刪該行）。Pi：/api/status state=done；pgrep real_exp、refine_transcript、run_suite、speaker_selftest 無實際程序。
  - #1 聲學實測：未執行，阻塞於耳麥連線。GET /api/bt/status：耳麥 RichChipAN（A0:D1:2A:42:12:34）為受信任裝置、auto_connect 原本已是 true，本輪以 POST /api/bt/trusted/auto_connect 再次確認為啟用；connected=false。
  - POST /api/bt/connect 無回應（逾時，已 force_terminate）；Pi 上 bluetoothctl connect 回 org.bluez.Error.InProgress br-connection-busy；bluetoothctl scan 15 s 兩次（相隔約 2 分鐘）皆未看到該 MAC。推測：耳麥關機或超出範圍（未查證）。PC 端裝置清單無 RichChip（耳麥未連到 PC）。
  - 因未見耳麥，本輪未播放 10 分鐘會議、未錄音、未跑 /api/refine；PC 喇叭與耳麥位置未確認（需人工）。未改程式、未部署、未重啟、未 commit 程式。
  - 注意：GET /api/bt/trusted 不存在（404），信任清單請用 GET /api/bt/status 的 trusted_devices；連線端點是 POST /api/bt/connect（body {"mac": ...}）。
  - 排程仍啟用（#1 未完成）。耳麥開機並靠近 Pi 與喇叭後，下一個夜間窗輪次可照 CLAUDE.md 流程重試。
  - 寫入限制：Desktop Commander 的 write_file 只能寫入 F:\ 下的專案資料夾，暫存 JSON 放在 F:\14_prj_raspi5_localnote_asia\.cc_scratch\（未追蹤，不 commit）。

- 2026-11-11 00:26 排程輪次（台北，夜間窗）：Pi /api/status state=done；pgrep 檢查 real_exp、refine_transcript、run_suite、speaker_selftest、run_240、run_with_rss 無實際評估程序（唯一匹配為檢查指令本身）。
  - #1 聲學實測：仍阻塞於耳麥未連線。POST /api/bt/trusted/auto_connect（body {"mac": "A0:D1:2A:42:12:34", "auto_connect": true}）回 success，auto_connect 維持 true；POST /api/bt/connect（body {"target": "A0:D1:2A:42:12:34"}）回 400（連線失敗，回應內文未讀到）；bluetoothctl info：Paired／Bonded／Trusted yes、Connected no；bluetoothctl scan 15 s 未見 A0:D1:2A:42:12:34。推測：耳麥關機或不在範圍內（未查證）。
  - API 欄位更正：/api/bt/connect 的 body 是 {"target": ...}（main.py BTConnectRequest），不是 {"mac": ...}；23:24 紀錄的寫法有誤。
  - 本輪未播放、未錄音、未跑 /api/refine；未改程式、未部署、未重啟、未 commit；未發送任何權限請求。
  - 本輪 device_bash 回報「未連接資料夾」，改以 Desktop Commander start_process（PowerShell）執行 SSH 與 Pi HTTP。
  - 無新進度（阻塞與 23:24 相同），本輪不回報。排程仍啟用。耳麥開機並靠近 Pi 與喇叭後，下一個夜間窗輪次重試。
- 2026-11-11 01:24 排程輪次（台北，夜間窗）：互動鎖已無（標頭行已移除）。Pi：/api/status state=done（最後一場 m_1794309254，無錄音／處理）；pgrep real_exp、refine_transcript、run_suite、speaker_selftest、run_240、run_with_rss 無實際評估程序。
  - #1 聲學實測：仍阻塞於耳麥未連線。GET /api/bt/status：connected=false、trusted auto_connect=true；POST /api/bt/connect（body {"target": "A0:D1:2A:42:12:34"}）回 Page Timeout（連線超時），錯誤訊息要求確認耳麥已開機、未在充電倉、未被其他裝置佔線；bluetoothctl info：Paired yes、Trusted yes、Connected no。
  - 本輪 device_bash 因未連接資料夾無法使用，未請求資料夾權限；改用 Desktop Commander start_process 執行 SSH 與 Pi 指令。
  - 未播放、未錄音、未跑 /api/refine；未改程式、未部署、未重啟、未 commit；未發送任何權限請求。無新進度，本輪不回報。排程仍啟用。

## 工作規則
- 白天（07:00–19:00）：只做數位工作（pytest、離線重放、合成資料 E2E、程式與文件）；不用 PC 喇叭放音、不用藍牙耳麥。
- 例外（2026-11-11 10:43 使用者指定）：.228 上的 USB 音效卡 GS3（喇叭＋麥克風，放在關門的小房間）白天也可以整天測。
  聲學 e2e：tools/e2e/run_suite.py --play-sink alsa_output.usb-GS3_GS3_20180508-00.analog-stereo --source alsa_input.usb-GS3_GS3_20180508-00.analog-stereo；
  Pi 上的包裝腳本 /home/pi/ln_e2e/acoustic_gs3/run_acoustic.sh <分鐘> <repo 目錄>（e2e → 存錄音 → /api/refine → 兩套逐字稿評分）。
- 錄音或處理中（/api/status 的 state 為 recording 或 processing）：Pi 上不跑任何評估、不部署、不重啟。
- 部署前一律 commit；用 Desktop Commander 的 Windows git 做 add／commit。累積 3–5 個已驗證 commit 才推送。
- 不做刪除，不送需使用者確認的權限請求（包括內建瀏覽器的網站授權；要看前端用 PC 上的 Playwright 無頭模式）。
- .cc_scratch/ 為未追蹤暫存，不 commit。
- 不要測一次就停著等：長任務放背景，等待時做別的數位工作（2026-11-10 使用者指定）。


## 排程輪次紀錄（續）
- 2026-11-11 02:24 排程輪次（台北，夜間窗）：Pi /api/status state=done（最後一場 m_1794309254，無錄音／處理）。遠端 pgrep -fl 只匹配到檢查指令本身的 bash（PID 146941），無 real_exp、refine_transcript、run_suite、speaker_selftest 評估程序。
  - #1 聲學實測：仍阻塞於耳麥未連線。GET /api/bt/status：connected=false、auto_connect=true、paired／trusted 清單含 RichChipAN（A0:D1:2A:42:12:34）。POST /api/bt/trusted/auto_connect（body {"mac", "auto_connect": true}）回 success；POST /api/bt/connect（body {"target": ...}）回 400，錯誤為 Page Timeout，訊息要求確認耳麥已開機、未在充電倉、未被其他裝置佔線。
  - 本輪 device_bash 仍回報「未連接資料夾」，未請求資料夾權限；改用 Desktop Commander 的 PowerShell（bt_try.ps1）與 read_file／write_file 讀寫檔並呼叫 Pi HTTP。未發送任何刪除權限、資料夾權限、電腦控制請求。
  - 未播放、未錄音、未跑 /api/refine；未改程式、未部署、未重啟、未 commit。
  - 暫存腳本 F:\14_prj_raspi5_localnote_asia\.cc_scratch\bt_try.ps1（未追蹤，不 commit）。
  - 無新進度（與 23:24、00:26、01:24 相同阻塞），本輪不回報。排程仍啟用。耳麥開機並靠近 Pi 與喇叭後，下一個夜間窗輪次重試。
- 2026-11-11 03:24 排程輪次（台北，夜間窗）：Pi /api/status state=done（m_1794309254，無錄音／處理）；ps 比對 real_exp、refine_transcript、run_suite、speaker_selftest、run_240、run_with_rss 無評估程序。
  - 本輪 device_bash 仍回報「未連接資料夾」，未請求資料夾權限；改用 Desktop Commander 的 PowerShell 執行 SSH 與 Pi HTTP。未發送刪除、資料夾、電腦控制或內建瀏覽器授權請求。
  - #1 聲學實測：仍阻塞於耳麥未連線。POST /api/bt/trusted/auto_connect（body {"mac", "auto_connect": true}）回 success；POST /api/bt/connect（body {"target": ...}）逾時無回應（curl -m 60，以 force_terminate 結束）；GET /api/bt/status：controller_ok=true、connected=false、trusted 清單含 A0:D1:2A:42:12:34（auto_connect=true）。推測：耳麥關機或不在範圍內（未查證）。
  - 未播放、未錄音、未跑 /api/refine；未改程式、未部署、未重啟、未 commit。後續改善 #2–#4 已完成，#5 待使用者決定，#1 須待耳麥連線。
  - 無新進度（同上阻塞），本輪不回報。排程仍啟用。耳麥開機並靠近 Pi 與喇叭後，下一個夜間窗輪次重試。

- 2026-11-11 04:24 排程輪次（台北，夜間窗）：互動鎖無（標頭無該行）。Pi /api/status state=done（m_1794309254，無錄音／處理）；SSH pgrep real_exp、refine_transcript、run_suite、speaker_selftest、run_240、run_with_rss 無評估程序。
  - #1 聲學實測：仍阻塞於耳麥未連線。GET /api/bt/status：controller_ok=true、connected=false、auto_connect=true（RichChipAN，A0:D1:2A:42:12:34）。POST /api/bt/trusted/auto_connect（body {"mac", "auto_connect": true}）回 success；POST /api/bt/connect（body {"target": ...}）回 Page Timeout，訊息要求確認耳麥已開機、未在充電倉、未被其他裝置佔線。耳麥是否開機、位置是否在範圍內，本環境無法查證。
  - 本輪 device_bash 仍回報「未連接資料夾」，未請求資料夾權限；改用 Desktop Commander 執行 SSH、curl 與讀寫檔。JSON 請求 body 以 F:\14_prj_raspi5_localnote_asia\.cc_scratch\bt_auto.json、bt_connect.json 傳入（PowerShell 直接傳參會吃掉內層雙引號，回 json_invalid）。
  - 未播放、未錄音、未跑 /api/refine；未改程式、未部署、未重啟、未 commit。未發送任何刪除、資料夾、電腦控制或內建瀏覽器授權請求。
  - 無新進度（與 23:24 起相同阻塞），本輪不回報。後續改善 #2–#4 已完成，#5 待使用者決定，#1 須待耳麥開機並靠近 Pi 與喇叭（喇叭位置需人工確認）後，下一個夜間窗輪次重試。排程仍啟用。

- 2026-11-11 05:24 排程輪次（台北，夜間窗）：互動鎖無（標頭無該行）。Pi /api/status state=done（m_1794309254，無錄音／處理）；SSH ps 比對 real_exp、refine_transcript、run_suite、speaker_selftest、run_240、run_with_rss 無評估程序（none）。
  - #1 聲學實測：仍阻塞於耳麥未連線。GET /api/bt/status：connected=false、auto_connect=true（RichChipAN，A0:D1:2A:42:12:34）。POST /api/bt/trusted/auto_connect 回 success；POST /api/bt/connect（body {"target": ...}）回 Page Timeout，訊息要求確認耳麥已開機、未在充電倉、未被其他裝置佔線。
  - 本輪 device_bash 仍回報「未連接資料夾」，未請求資料夾權限；改用 Desktop Commander 的 PowerShell（暫存腳本 F:\14_prj_raspi5_localnote_asia\.cc_scratch\bt_round.ps1，未追蹤，不 commit）執行 SSH 與 Pi HTTP。未發送刪除、資料夾、電腦控制或內建瀏覽器授權請求。
  - 未播放、未錄音、未跑 /api/refine；未改程式、未部署、未重啟、未 commit。
  - 無新進度（與 23:24 起相同阻塞），本輪不回報。後續改善 #2–#4 已完成，#5 待使用者決定，#1 須待耳麥開機並靠近 Pi 與喇叭（喇叭位置需人工確認）後，下一個夜間窗輪次重試。排程仍啟用。
- 2026-11-11 06:24 排程輪次（台北 06:24 前後，夜間窗末段，07:00 進入白天）：互動鎖無（標頭無該行）。Pi /api/status state=done（m_1794309254，無錄音／處理）；SSH ps 比對 real_exp、refine_transcript、run_suite、speaker_selftest、run_240、run_with_rss 無評估程序。
  - #1 聲學實測：仍阻塞於耳麥未連線。GET /api/bt/status：controller_ok=true、connected=false、auto_connect=true（RichChipAN，A0:D1:2A:42:12:34）。POST /api/bt/trusted/auto_connect 回 success；POST /api/bt/connect（body {"target": ...}）回「連線失敗：請確認耳麥處於開機或待連線狀態後重試」。耳麥是否開機、是否在範圍內，本環境無法查證。
  - 未播放、未錄音、未跑 /api/refine；未改程式、未部署、未重啟、未 commit 程式；未發送任何刪除、資料夾、電腦控制或內建瀏覽器授權請求。device_bash 仍回報「未連接資料夾」，改用 Desktop Commander 的 PowerShell（暫存腳本 .cc_scratch\round_check.ps1、bt_round2.ps1，未追蹤，不 commit）。
  - 數位工作：清單 #2–#4 已完成，#1 需人工開機耳麥並確認喇叭位置，#5 待使用者決定，無其他可做的數位改善；本輪不改程式、不跑 pytest。
  - 無新進度，本輪不回報。排程仍啟用；耳麥開機並靠近 Pi 與喇叭後，下一個夜間窗（19:00 後）輪次重試 #1。

- 2026-11-11 07:24 排程輪次（台北，白天窗 07:00 起）：互動鎖無（標頭無該行）。Pi /api/status state=done（job m_1794309254，無錄音／處理）；SSH ps 比對 real_exp、refine_transcript、run_suite、speaker_selftest、run_240、run_with_rss 無評估程序。
  - #1 聲學實測：白天不做（只能在 19:00–07:00 進行）。耳麥仍未連線（06:24 紀錄為連線失敗），本輪未呼叫 /api/bt，未放音、未用耳麥。
  - 數位工作：清單 #2–#4 已完成，#5 待使用者決定，無剩餘可做的數位改善；本輪未改程式、未跑 pytest、未部署、未 commit。
  - device_bash 仍回報「未連接資料夾」，未請求資料夾權限；改用 Desktop Commander 的 PowerShell 執行 curl 與 SSH（其中一次 SSH 無輸出，已 force_terminate 後重試成功）。未發送刪除、資料夾、電腦控制或內建瀏覽器授權請求。
  - 無新進度，本輪不回報。排程仍啟用；#1 待耳麥開機並靠近 Pi 與喇叭（喇叭位置需人工確認）後，下一個夜間窗（19:00 後）輪次重試。

- 2026-11-11 08:24 排程輪次（台北 08:24，白天窗）：互動鎖無（標頭無該行）。Pi /api/status state=done（m_1794309254，無錄音／處理）；SSH ps 比對 python3 程序，僅見 key_led_driver 與 uvicorn，無評估程序。
  - #1 聲學實測：白天不做（須待 19:00 後）。未呼叫 /api/bt、未放音、未用耳麥。
  - 數位工作：清單 #2–#4 已完成，#5 待使用者決定；本輪重讀狀態檔與 CLAUDE.md，確認沒有剩餘可做的數位改善，未改程式、未跑 pytest、未部署、未 commit。
  - device_bash 仍回報「未連接資料夾」，未請求資料夾權限；改用 Desktop Commander 的 PowerShell 執行 curl 與 SSH。未發送刪除、資料夾、電腦控制或內建瀏覽器授權請求。
  - 無新進度，本輪不回報。排程仍啟用；#1 待耳麥開機並靠近 Pi 與喇叭（喇叭位置需人工確認）後，下一個夜間窗（19:00 後）輪次重試。

- 2026-11-11 09:24 排程輪次（台北，白天窗）：互動鎖無（標頭無該行）。Pi /api/status state=done（m_1794359755，無錄音／處理）；SSH pgrep real_exp、refine_transcript、run_suite、speaker_selftest 無評估程序。
  - #1 聲學實測：白天不做（須待 19:00 後）。未呼叫 /api/bt、未放音、未用耳麥。09:03 使用者手動測試時耳麥曾連線，本輪未查其目前狀態。
  - 數位工作：清單 #2–#4 已完成，#5 待使用者決定；本輪未改程式、未跑 pytest、未部署。
  - git：工作區有他人未提交的 claude_context/ACTIVE_BACKLOG_AND_NEXT_STEPS.md 修改，未併入本次 commit。
  - device_bash 仍回報「未連接資料夾」，未請求資料夾權限；改用 Desktop Commander 執行 SSH 與 Pi HTTP。未發送刪除、資料夾、電腦控制或內建瀏覽器授權請求。
  - 無新進度，本輪不回報。排程仍啟用；#1 待 19:00 後、耳麥開機並靠近 Pi 與喇叭（喇叭位置需人工確認）時重試。

- 2026-11-11 10:24 排程輪次（台北，白天窗）：互動鎖無（標頭無該行）。Pi /api/status state=done（job m_1794359755，無錄音／處理）；SSH pgrep real_exp、refine_transcript、run_suite、speaker_selftest、run_240、run_with_rss 無評估程序。
  - #1 聲學實測：白天不做（須待 19:00 後）；本輪未呼叫 /api/bt、未放音、未用耳麥。#2–#4 已完成，#5 待使用者決定；清單內無剩餘可做的數位改善，本輪未改程式、未跑 pytest、未部署。
  - device_bash 仍回報「未連接資料夾」，未請求資料夾權限；改用 Desktop Commander 的 PowerShell 執行 curl 與 SSH。未發送刪除、資料夾、電腦控制或內建瀏覽器授權請求。
  - git：工作區另有他人未提交的 claude_context/ACTIVE_BACKLOG_AND_NEXT_STEPS.md 修改，未併入；本輪只記錄本檔。
  - 無新進度，本輪不回報。排程仍啟用；#1 待 19:00 後、耳麥開機並靠近 Pi 與喇叭（喇叭位置需人工確認）時重試。

- 2026-11-11 11:25 排程輪次（台北，白天窗）：互動鎖無（標頭無該行）。Pi /api/status state=recording（job m_1794367149，錄音進度 61%，eta 約 243 s）→ 本輪不在 Pi 上跑評估、不部署、不重啟。
  - Pi ps 觀察：另有一個 run_suite.py --minutes 10 --no-fail --play-sink alsa_output.usb-GS3… --source alsa_input.usb-GS3…（輸出 /home/pi/ln_e2e/acoustic_gs3/20261111_111905_10min，11:19:05 起），與上述錄音同時進行。非本輪啟動，來源未查證（可能為使用者手動測試）；本輪未終止、未干預。pw-play 無程序。
  - #1 聲學實測：白天（07:00–19:00）不做，GS3 白天條款只在 Pi 非錄音時才適用；本輪未呼叫 /api/bt、未放音、未用耳麥。
  - 數位工作：清單 #2–#4 已完成，#5 待使用者決定，無剩餘可做的數位改善；本輪未改程式、未跑 pytest、未部署、未 commit。
  - device_bash 仍回報「未連接資料夾」，未請求資料夾權限；改用 Desktop Commander 的 PowerShell 執行 SSH 與 Pi HTTP。未發送刪除、資料夾、電腦控制或內建瀏覽器授權請求。
  - 無新進度，本輪不回報。排程仍啟用；#1 待 19:00 後、耳麥開機並靠近 Pi 與喇叭（喇叭位置需人工確認）時重試。

- 2026-11-11 12:24 排程輪次（台北 12:24，白天窗）：互動鎖無（標頭無該行）。Pi /api/status state=recording（job m_1794370929，錄音進度 45%，elapsed 142.7 s／total 316 s，非本輪啟動，來源未查證）→ 本輪不在 Pi 上跑評估、不部署、不重啟；未呼叫 /api/bt、未 SSH。
  - #1 聲學實測：白天不做（須待 19:00 後）；耳麥連線狀態本輪未查。
  - 數位工作：清單 #2–#4 已完成，#5 待使用者決定，無剩餘可做的數位改善；本輪未改程式、未跑 pytest、未部署、未 commit。
  - device_bash 仍回報「未連接資料夾」，未請求資料夾權限；改用 Desktop Commander 的 PowerShell 讀取 Pi /api/status。未發送刪除、資料夾、電腦控制或內建瀏覽器授權請求。
  - 無新進度，本輪不回報。排程仍啟用；#1 待 19:00 後、耳麥開機並靠近 Pi 與喇叭（喇叭位置需人工確認）時重試。

## 2026-11-12 排程輪次（台北 10:23–10:35，白天窗，最終輪：後續改善 6–8 全部完成）
- 互動鎖：無（標頭無該行）。.228 /api/status：state=done（job m_1794416006，無錄音／處理）；pgrep refine_transcript、run_suite.py、run_acoustic、compare_asr、merge_pi、vad_sweep 無評估程序。
- 版本：.228 服務程式為 0fd0396（/home/pi/ln_e2e/deploy_0fd0396 存在；pi5-dispatcher-api.service active）；git HEAD cb4fbd7（0fd0396 之後只有文件 commit）。/health：status=degraded、redis_connected=false、ollama_running=true；redis 問題屬 ACTIVE_BACKLOG 第 8 項，不屬本大改，未處理。
- 後續 #6：完成（11-11 13:07、13:35、11-11 23:23、11-12 00:53 量測紀錄）。
- 後續 #7：完成（08:30 分類紀錄；SenseVoice 替換錯誤以同音／近音為主，未實作熱詞，屬產品決定）。
- 後續 #8：完成（09:41 deploy c2f81a7、10:13 .228 與 10:15 .229 deploy 0fd0396，LN_DEPLOY_FORCE=1 僅用於 .229 ＝ 使用者 09:45 指定；fix_engines 兩台 default=llm、MacBERT 可用）。
  - 觀察（本輪，10:24）：.229 http://192.168.50.229:8000/health 回 HTTP 000（連不上）。此為本輪觀察，不影響 10:15 的部署與實測結果；.229 目前是否關機、網路是否異常，未查證。
- 後續 #5、#9：仍等使用者決定（不實作）。
- 依步驟 9：6–8 都完成、5 與 9 仍等使用者 → 本檔標記；推送 gitlab、origin；排程 trig_01XfezGs1zV3uroLZy1NZm4D 設 enabled=false（結果見下）。
- 本輪未改程式、未部署、未重啟、未跑 pytest、未在 Pi 上跑評估。未發送刪除、資料夾、電腦控制或內建瀏覽器授權請求。device_bash 仍回報「未連接資料夾」，改用 Desktop Commander 的 PowerShell 執行 SSH 與 curl。
- 工作區另有他人未提交的 claude_context/ACTIVE_BACKLOG_AND_NEXT_STEPS.md 修改，未併入本次 commit。
- 排程停用未完成：update_trigger 將 trig_01XfezGs1zV3uroLZy1NZm4D 設 enabled=false 被自動權限分類器拒絕（Cowork Scheduled Task Delete，與 11-10 22:22 相同）。排程仍啟用；未以其他途徑繞過。請使用者手動停用（Claude 桌面 App 的排程任務設定）。停用前每輪只會讀到本檔「後續改善 6–8 DONE、5 與 9 等使用者」並回報，無可做的改善。

- **11-30 Andrew 決定：** ① 會議詞彙存硬碟（e1e9602，已部署 .228；重啟服務後 24 詞一致。.229 未部署）② 熱點掉包結案：根因沒找到、沒有針對它的已驗證修正；同機對照熱點 2.4／5 GHz 到達 99.9%；.229 熱點下 11-27 為 99.3／99.5%、11-29 為 99.9%。再偏低時重開調查。
