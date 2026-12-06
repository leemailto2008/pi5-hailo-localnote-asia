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
- 12-05 輪流模式改善 (數字見 `.cc_scratch/hailo550/RESULTS.md`)：中文短會議 (4B) 也切兩半由 4B＋CPU 兩路整理 (657d715，3／5 分紀要含重載 4B 約 150 s)；
  Whisper HEF 先讀進頁快取 (39ecab6：服務啟動與「要先載入 LLM 的紀要」寫完後背景讀，錄音開始就停；Medium 載入 19.6 → 5.3 s、首段即時稿 24 → 10 s；
  `PI5_WHISPER_HEF_PREFETCH=0` 關)；「🧠 NPU 模型」照下一場用法標 (94ca37e：SenseVoice＋固定語系寫「qwen3:4b 常駐 NPU」)；
  LLM 閒置超過 keep_alive (1800 s) 被 hailo-ollama 卸掉時算「要先載入」(d023bd6)；中文逐段重點寫壞 (只列議題名稱／整理完太少) 重寫一次 (ebe2c18、f845d85)。
  錄音中預先整理 (只用 SenseVoice、LLM 還常駐、中文的場次) 預設開，`PI5_SUMMARY_PREMAP_ALT=0` 關 (30 分同逐字稿離線各 3 輪：
  facts 104–109 → 126–129、錄完 221–246 → 91.5 s；實錄只來得及預先整理 4 段，約 150–190 s；英文沒量過不開)。
  60 分 SV 實錄 (77bf714)：預先整理 11 段、錄完 73 s。進度條預估只算沿用預先整理後剩下的字數 (d1c6d36；原本照整份估 378 s)，
  CPU 那一路寫壞交回 4B 時網頁剩餘時間加一段。輪流模式預先整理到離結尾 300 字 (6846452，`PI5_SUMMARY_PREMAP_LAG_ALT`，共用模式照舊 1000；
  還沒整理的部分出現總結用語就回到 1000)：30 分實錄錄完 270 → 125 s、facts 104 → 125；沿用預先整理時照整份後 30% 找結尾總結 (長總結原本切不出來)。
  逐段重寫時網頁剩餘時間加上重寫時間 (cf1c90d)。藍牙 15 分 (GS3→耳麥，SV＋預先整理) 封包到達 100.0%、補靜音 0.0% → 預先整理不影響藍牙。
  Whisper-Medium (語系 auto；中文固定 SenseVoice) 30 分：cer 2.46%、錄完重載 4B＋7 段 336 s。
  60 分：cer 2.54／2.65%；CPU 那一路一段寫壞交回 4B 後繼續做別段、寫壞 2 段才收工 (aecadcb；原本交回後整路收工，4B 一個人做 12 段 1127 s → 586 s)；
  Hailo 多花的時間 (逐段重寫、CPU 交回) 加到網頁剩餘時間時照兩路分攤、不含載入 4B 那段 (2ac1c59；60 分原本多估約 170 s)。
  CPU 那一路每段請求留 qwen2.5:3b 20 s (`PI5_DUAL_MAP_CPU_KEEP_ALIVE`，0＝照舊用完即卸；原本每段重開 llama-server 約 5.3 s)、
  寫壞至少 2 段而且不比寫好的少才收工 (41d8e61；60 分同逐字稿重做紀要 794 → 459 s)。
  分段整理最後 (每段都有人在做) 網頁剩餘時間照兩路手上那段的平均秒數倒數 (fb45ffb；原本總預估偏低時停在「剩 1 秒」，30 分約 30 s)，
  CPU 平均不含 4B 載入期間開始的段 (e08199a；那段跟讀 5.6 GB HEF 同時跑，慢一倍)；錄完沿用預先整理時 Hailo 每段秒數從預先整理那幾段起算、
  一律用中位數 (208156f；SenseVoice 30 分錄完只剩 1 段，原本照先驗 75 s 倒數，停在「剩 1 秒」約 20 s)。
  不採用 (實驗過)：錄音中先讀 4B HEF 進快取、CPU 那一路等 4B 載完才開始、中文逐段提示拿掉「議題名稱：」。
- 12-06 輪流模式英文會議 (英文 30 分測資 `tools/e2e/meeting_gen_en.py`＋`gen_test_audio.py --lang en`、`run_suite.py --en en_30min`，48d0d40)：
  錄音中預先整理也做英文 (`PI5_SUMMARY_PREMAP_ALT_LANGS=zh,en`，110cf5e) 錄完 441.7 → 41.1 s，但同一份逐字稿離線各 3 輪紀要事實 131–137 → 114–117、
  topic 1.0 → 0.8 → 預設只做中文 (4df039e)。原因不在逐段重點本身，在組紀要挑條目：同一批 4B 輸出離線重放 (`.cc_scratch/hailo550/replay_assemble.py`)，
  換挑法就差 10 幾個事實。英文 4B 逐段的紀要預估改 0.0173 s／字 (658f92f；30 分原本估 979 s、實際 442 s)。
  英文組紀要前每段重點裡數字／大寫字多的條目排前面 (41c1377，`PI5_SUMMARY_EN_DENSE_FIRST=0` 關；逐字稿英文字母佔 5 成以上才套)：
  摘要多取每段第 1 條，英文 4B 第 1 條常是待辦句 (進待辦表後摘要那條又被拿掉)；3 輪 4B 輸出重放不預先整理 facts 平均 134 → 144、3 輪都變好；
  預先整理仍少約 18%，英文預先整理維持不開。中文同樣挑法 76 份有 12 份變差，不套。
  閒置保溫 (795f97f，`PI5_ALT_KEEP_LLM_WARM=0` 關)：下一場只用 SenseVoice (語系固定) 時，LLM 不在 NPU 上 (服務剛啟動、閒置超過 keep_alive) 就約 1 分鐘內載入、
  快到期就送 1 token 續命；重啟 hailo-ollama＋服務後第一場 SV 30 分錄完 300.8 → 92.4 s (原本錄音中不預先整理、錄完先載入 4B，網頁卻標「常駐」)。
  下一場用到 Whisper 時照舊不預熱；保溫後改 Whisper 馬上錄，錄音開始卸 4B 約 6 s (沒載入時 0.5–1 s)。
  錄音中續命 (077aed7，同一個開關)：只用 SenseVoice 的錄音、LLM 還在 NPU 上、5 分內到期才送 1 token (不在就不送，錄音中不載入)。
  英文錄音中不預先整理，原本 30 分錄音中 4B 到期被卸、錄完第 1 段 121.3 s (含重新載入)；續命後錄音中 1.6 s、第 1 段 55.4 s，紀要 441.7 → 377.5 s。
  英文段落「. 」當句尾試過不採用 (少一段、快 35 s，但 4B 5 輪事實平均 140.4 → 136.0；`.cc_scratch/hailo550/RESULTS.md`)。
  e4b2e1a：錄音中續命前問 hailo-ollama `/api/ps` 確認 4B 真的在 (服務自己記的閒置時間不知道別的行程送過 keep_alive=0：12-06 實際錄音中載入 67.6 s)，
  不在／問不到就不送；閒置保溫其實是載入 4B (> 15 s) 時接著把 Whisper HEF 讀回頁快取 (.228 實測 15.2 s、之後 97% 在快取；沒讀回時錄音開始 Whisper 載入 14.0 s)。
  藍牙 (GS3→耳麥) 30 分輪流模式 12-06 晚：SV＋en 到達 100%／補靜音 0.6 s、cer_num 1.62%、紀要 362 s；Whisper-Medium＋auto 中文 100%／0.56 s、4.17%、313 s；
  Whisper-Medium＋en 100%／0.51 s、1.23%、493 s (英文紀要全 4B)。
  英文紀要 CPU 分擔 (43cbf5d，`PI5_SUMMARY_DUAL_LANGS=zh,en`，預設只 zh)：英文 30 分 4 輪 413.5 → 200.3 s、紀要事實 −6.3% → 預設不開，待 Andrew 決定。
  Whisper 錄音中 CPU 預先整理 (e75a3cc／d81f622，`PI5_SUMMARY_PREMAP_WHISPER_CPU=1`，預設關)：qwen2.5:3b 2 執行緒、runner 綁 CPU 2、3＋nice 10、只做中文、寫壞重寫一次。
  12-07 藍牙 30 分錄音中 CPU 一直在算：到達 100%／補靜音 0.47 s、Whisper 每片耗時不變；數位 30 分 2 場錄完到紀要 135 s (沒開 282–341 s)、
  紀要事實 92／91 (98–121) → 快 2.1–2.5 倍、事實少約 17%，待 Andrew 決定。開法：drop-in 加 Environment 後 daemon-reload＋重啟；回復＝拿掉那行。
  7f50839：分段兩路 CPU 那一路寫壞 3 段才收工 (原本 2 段；藍牙 30 分 CPU 先拿的 2 段剛好都照抄範例標籤 → 4B 一個人做 6 段、紀要 625.7 s)。
  2d96eda：紀要裡逐字稿沒講的大陸用語換回逐字稿的台灣用語 (質量→品質、營銷→行銷)；60 分漏議題的 WH60 B／C 都是 4B 寫「質量異常」，重放 topic 0.8 → 1.0
  (存的 815 份紀要改 6 份、facts 不變)。Whisper 即時稿小聲 (整場 −62 dB) 仍整份空白：Silero VAD 原音量判不到語音、小聲放大不觸發 (VAD 先正規化救回很少又幻覺，不改)。
  443d055：語系自動＋Whisper-Medium，會議開頭輸出明確的日／韓文就照原樣 (原本前 3 片改用中文重解＝翻成中文)。Medium 自動偵測中文約 485 片 0 片誤判成日文；
  ja_short cer_num 0.226 → 0.0985、15 片全日文、紀要 recap 0.5 → 0.67、topic 0.25 → 0.5。`PI5_WHISPER_KEEP_JA_KO_AT_START=0` 關。
  日文會議的紀要仍是中文夾日文、照抄「議題名：」(紀要語言要 Andrew 決定)。
  83f9a43：日文紀要語言開關 `PI5_SUMMARY_JA_MINUTES` (不設＝照舊；zh＝提示詞要求全中文、日文不切兩半；ja＝日文提示詞＋日文標題)，
  都會拿掉照抄的「議題名稱／議題名：」(817 份存檔改 2 份)。同一份 ja_short 逐字稿 4B：照舊 53 s 事實 5/19、zh 147 s 8/19 (人名音譯，待辦負責人被清)、
  ja 148 s 15/19 (待辦有負責人)。開法：drop-in 加 Environment 後 daemon-reload＋重啟；回復＝拿掉那行。部署後數位中文 3 分冒煙 cer_num 1.62%、recap／topic 1.0。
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
