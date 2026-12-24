# -*- coding: utf-8 -*-
"""
sv_lang_guard.py — SenseVoice 不支援的語言改用 Hailo Whisper 的文字（2026-11-18）。

SenseVoiceSmall 只認得中／英／粵／日／韓。德／西／法／印尼語被標成 <|en|> 寫出近似英文的亂碼
（德「Und dann haben wir hier Lemon und alles möglich」→「Then I' here, Limo on Alice Muley here.」），
泰／越語多被標成 <|yue|> 寫出亂碼中文；語言標記本身跟真英文／真粵語一樣，分不出來。
Hailo Whisper（NPU）支援這些語言，同一片會寫出原語言（德／西／法／印尼／越是拉丁字母、泰是泰文）。

做法：SenseVoice 標 en／yue 的片（或這場已判定是外語時的每一片），另外用 Hailo Whisper 解一次（stt_worker，NPU，
不在 CPU 上跑 Whisper，見 CLAUDE.md 重點一），比對兩邊的輸出（whisper_verdict）：
  - Whisper 寫泰文 → 外語。
  - Whisper 寫拉丁字母：SenseVoice 標 en 時看 Whisper 的英文單字有幾成出現在 SenseVoice 的輸出裡
    （真英文兩邊寫的是同一句；亂碼和原語言文字幾乎沒有共同單字）；SenseVoice 寫成中文字（標 yue／zh）→ 外語。
  - Whisper 寫中文／日文／韓文 → SenseVoice 支援的語言，照用 SenseVoice。
單片判斷會誤傷（台語偶爾被 Whisper 寫成泰文 5／106 片），所以記這場會議最近 8 片的判斷，
六成以上、至少 3 片是外語時，判外語的片才改用 Whisper 的文字（ForeignLangGuard）。
高精度逐字稿（refine_transcript）有整場的判斷，用前後各 REFINE_WINDOW 片（refine_whisper_choices）。

量測（.cc_scratch/sv_lang/，YouTube 真實外語 44 段×3 分＋中文 30 分 ×3 等對照，共 2,202 片；同一份切片的 SenseVoice 與 Whisper 輸出）：
  - Whisper 單字在 SenseVoice 輸出裡的比例（SenseVoice 標 en）：英文 196 片 q10 0.90、外國口音中文 q10 0.62；德／西／法／印尼 q90 ≤ 0.12。
  - 改用 Whisper 的片（即時稿／高精度稿）：德 94／102、西 93／101、法 90／98、印尼 80／88、泰 96／104、越 70／76（各約 100 片）；
    中文 854、中英夾雜 107、英文 196、粵 79、日 52、韓 104、台語 106、外國口音中文 103 片：0 片被換。
  - 中文會議要多叫 Whisper 的片：2／854（SenseVoice 標 en 的片）。英文／粵語會議每片都要比對：最近 8 片都判「支援」時改成每 OK_PROBE_EVERY 片比對一次。
限制：印尼語 Whisper 有時直接寫成英文翻譯（Whisper-Small 本身，見 BIG_CHANGE_STATUS #49），仍比 SenseVoice 的亂碼好。
PI5_SV_FOREIGN_GUARD=0 關閉。
"""

import os
import re
import sys
import threading
from collections import deque
from typing import Any, Callable, Dict, List, Optional, Sequence

_ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
if _ROOT not in sys.path:   # repo 裡 hailo_whisper 在上一層（Pi 上部署在同一層），同 voice_pipeline 的做法
    sys.path.append(_ROOT)
from hailo_whisper.engine import LanguageMemory  # noqa: E402

ENABLED = os.environ.get("PI5_SV_FOREIGN_GUARD", "1").strip() != "0"
PROBE_LANGS = frozenset({"<|en|>", "<|yue|>"})
# 12-21：外語會議成立前標日／韓的片也先記下來 (只 defer，不當場比對；之後有要比對的片時一起補比對；最多 EARLY_DEFER_MAX 片)。
# 法／西文會議的第一片 SenseVoice 常標 <|ko|>／<|ja|> 寫出韓文／假名亂碼 (.228 SV＋語系自動 fr_short 9 場開頭都是「본, 그 소라 해.」、
# 藍牙 es_short「上の エペセモスラル を…」)，原本這片從沒比對過 (沒有 Whisper 文字)，外語會議成立後也換不掉。
# 真的日／韓文會議：後面的片不會觸發比對，記下來的片不會叫 Whisper (不多花 NPU)。
EARLY_DEFER_LANGS = frozenset({"<|ja|>", "<|ko|>"})
OK_PROBE_EVERY = 4
DEFER_MAX = 2   # Whisper 還沒載好時最多先跳過幾片比對 (ForeignLangGuard.defer；12-19)
# 12-21 提案：外語會議成立前標日／韓的片最多記 EARLY_DEFER_MAX 片 (8ddcef1 只記 DEFER_MAX 片)。藍牙馬來文前 6 片都標 ko 時，
# 只記 2 片的話第 3～6 片的亂碼留著。前 DEFER_MAX 片以外是「多記的」，要兩個條件才補：(a) 觸發比對的片判外語 (判支援／看不出來／
# Whisper 不能用就丟，drop_extra_early)、(b) 這場補比對過的片已有判外語的 (extra_backfill_allowed)；兩個都成立前 Whisper 次數＝8ddcef1。
# 記下超過 EARLY_DEFER_TTL 秒也丟 (日／韓文會議很久以後才判外語時不用一次補一堆)。
# PI5_SV_EARLY_DEFER_MAX 覆寫 (設 2＝8ddcef1 的行為)。
try:
    EARLY_DEFER_MAX = min(6, max(DEFER_MAX, int(os.environ.get("PI5_SV_EARLY_DEFER_MAX", "6"))))   # 上限 6 (P230 R6：設 20 時同步 21 次 Whisper)
except ValueError:
    EARLY_DEFER_MAX = 6
EARLY_DEFER_TTL = 90.0
# 12-22 提案：外語會議成立前標日／韓、但記片名額 (EARLY_DEFER_MAX) 已滿的片，只留音訊 (keep_overflow，最多 OVERFLOW_MAX 片)，錄音中不叫 Whisper；
# 錄完 (切片都轉完) 是外語會議才補比對 (voice_pipeline.backfill_overflow，插回之前)，判外語就留 Whisper 文字給錄完的插回／補換。
# 錄完不是外語會議 (日／韓文會議) → 直接丟、不叫 Whisper，Whisper 次數和現在相同。.228 v36 藍牙馬來文 3 場有 2 場開頭標 ko 的片
# (含底噪片) 有 7 片，第 7 片沒記、外語會議成立後也沒有 Whisper 文字可換，留韓文亂碼。錄完每片多一次 Whisper (約 3–5 s)，所以設上限。
# PI5_SV_OVERFLOW_MAX 覆寫 (0＝不留，等於這個提案之前)。
try:
    OVERFLOW_MAX = min(6, max(0, int(os.environ.get("PI5_SV_OVERFLOW_MAX", "4"))))
except ValueError:
    OVERFLOW_MAX = 4
# 條件 (b) 要幾片補比對判外語才算佐證 (Mac P231 低1)：1 片時，日／韓文會議開頭一片誤判 (底噪片 Whisper 幻覺、真日／韓文被寫成英文翻譯)
# 就整場打開，之後判外語的觸發片照樣補 4 片多記的 (同步 7 次)。要 2 片 → 要兩次錯才誤開；真的外語會議 (藍牙／檔案直送馬來文、西法文、
# 英文會議被標 ko) 前 2 個記下的片都判外語，照樣成立。只有 1 片判外語時＝8ddcef1 (不更差)。
EXTRA_BACKFILL_MIN_FOREIGN = 2
REFINE_WINDOW = 4
OVERLAP_OK, OVERLAP_FOREIGN = 0.5, 0.3

_LETTER_RE = re.compile(r"[^\W\d_]")
_THAI_RE = re.compile(r"[฀-๿]")
_CJK_SCRIPT_RE = re.compile(r"[぀-ヿㇰ-ㇿ㐀-䶿一-鿿豈-﫿ᄀ-ᇿ가-힯]")   # 中、日假名、韓
_LATIN_RE = re.compile(r"[A-Za-zÀ-ɏḀ-ỿ]")
_LATIN_WORD_RE = re.compile(r"[A-Za-zÀ-ɏḀ-ỿ']+")
_ASCII_WORD_RE = re.compile(r"[a-z']+")


def _is_extra(item: Dict[str, Any]) -> bool:
    """多記的日／韓片：early 且是這場第 DEFER_MAX 個以後記下的 (8ddcef1 不會記)。"""
    return bool(item.get("early")) and int(item.get("seq", 0)) >= DEFER_MAX


def whisper_verdict(sv_lang: str, sv_text: str, whisper_text: str) -> Optional[str]:
    """同一片 SenseVoice（語言標記、原始文字）與 Whisper（自動偵測）的輸出 → "foreign"（SenseVoice 不支援的語言）／"ok"／None（看不出來）。"""
    w = whisper_text or ""
    letters = _LETTER_RE.findall(w)
    if len(letters) < 4:
        return None
    n_thai, n_latin = len(_THAI_RE.findall(w)), len(_LATIN_RE.findall(w))
    if n_thai >= 0.5 * len(letters):
        return "foreign"
    # 其他文字 (西里爾、阿拉伯、天城、希伯來、希臘…) 過半也是 SenseVoice 不支援的語言 (2026-11-23：原本「不是拉丁字母就 ok」，
    # 俄文、阿拉伯文會議永遠不改用 Whisper)。中日韓照舊 ok；中英夾雜不受影響 (拉丁字母＋中文不算「其他」)
    if len(letters) - n_thai - n_latin - len(_CJK_SCRIPT_RE.findall(w)) >= 0.5 * len(letters):
        return "foreign"
    if n_latin < 0.8 * len(letters):
        return "ok"   # 中文／日文／韓文
    if len(_LATIN_WORD_RE.findall(w)) < 3:
        return None
    if sv_lang != "<|en|>":
        return "foreign"   # SenseVoice 寫成中文字（標 yue／zh），Whisper 寫拉丁字母
    wh_words = set(_ASCII_WORD_RE.findall(w.lower()))
    if not wh_words:
        return "foreign"   # 全是帶附加符號的字母（越南文）
    overlap = len(wh_words & set(_ASCII_WORD_RE.findall((sv_text or "").lower()))) / len(wh_words)
    if overlap >= OVERLAP_OK:
        return "ok"
    return "foreign" if overlap < OVERLAP_FOREIGN else None


# 12-22 提案 (sv-foreign-shortlatin)：外語會議已成立時，SenseVoice 標日／韓、寫出假名／諺文亂碼，Whisper 寫拉丁字母但不到 3 個詞
# (whisper_verdict 判「看不出來」，例 藍牙馬來文「バイクはスバゲルムさん。」→ Whisper「Baikla, Sabagerumusana.」) 也換成 Whisper 的字。
# 只用在換字 (decide 的回傳、錄完補換、名額外補比對)，不投票；外語會議沒成立時不換。真的日／韓文 Whisper 會寫日／韓文，不會走到這裡。
# 假名 (平／片假名、片假名音標擴充、半形片假名)、諺文 (音節、Jamo、相容字母)；Mac P238 R6：原本只有平片假名＋諺文音節
_KANA_HANGUL_RE = re.compile("[\u3040-\u30ff\u31f0-\u31ff\uff66-\uff9f\uac00-\ud7af\u1100-\u11ff\u3130-\u318f]")
SHORT_LATIN_MIN_LETTERS = 8
# SenseVoice 原文去掉標點／空白後至少要有這麼多字 (Mac P238 低1)：3 個字以內是 sv_is_noise 判底噪的長度 (refine_transcript.SV_NOISE_MAX_CHARS)，
# 那種片 (「あ。」) 提案前不出字；Whisper 對它寫「Thank you.」這類短幻覺時換進去會多插一段字。即時稿、錄完補換、高精度稿都用這個函式，三條路一致。
SHORT_LATIN_MIN_SV_CHARS = 4


def short_latin_garbage(sv_lang: str, sv_text: str, whisper_text: str) -> bool:
    """SenseVoice 標日／韓、字裡有假名／諺文、去掉標點後 ≥ SHORT_LATIN_MIN_SV_CHARS 個字 (不是底噪長度)，
    Whisper 寫了 ≥ SHORT_LATIN_MIN_LETTERS 個拉丁字母，但被 whisper_verdict 判看不出來 (不到 3 個詞)。
    whisper_verdict 是 None 而且字母 ≥ 4 個時，拉丁字母一定已佔八成以上 (不然判 ok)，所以不另外檢查比例 (Mac P238 R7)。"""
    sv = sv_text or ""
    if guard_lang(sv_lang, sv) not in EARLY_DEFER_LANGS or not _KANA_HANGUL_RE.search(sv):
        return False
    if len(re.sub(r"[\W_]+", "", sv)) < SHORT_LATIN_MIN_SV_CHARS:
        return False
    if whisper_verdict(sv_lang, sv, whisper_text) is not None:
        return False
    # 只數真的字母裡的拉丁字母 (Mac P238 R7：_LATIN_RE 的 À–ɏ 含乘號 ×、除號 ÷)
    n_latin = sum(1 for ch in _LETTER_RE.findall(whisper_text or "") if _LATIN_RE.match(ch))
    return n_latin >= SHORT_LATIN_MIN_LETTERS


def replace_ok(sv_lang: str, sv_text: str, whisper_text: str) -> bool:
    """外語會議已成立時，這片要不要換成 Whisper 的字：判外語，或 short_latin_garbage。"""
    return whisper_verdict(sv_lang, sv_text, whisper_text) == "foreign" or short_latin_garbage(sv_lang, sv_text, whisper_text)


# 提案 svauto-lazy-npu (Mac P239 低1)：SenseVoice 原文去掉標點／空白後 ≤ 3 個字的片 (底噪長度，同 refine_transcript.SV_NOISE_MAX_CHARS；
# 中文會議裡標 en 的「.」「The.」「嗯。」這種) 照舊先記下，但不觸發卸 LLM、載 Whisper。.228 已存 139 份中文為主場次：
# 第 1 個要比對的片就觸發會卸 LLM 55 場，不算底噪長度的片 40 場 (第 2 片才觸發 29 場，但外語會議開頭的比對要多等約 6 s，沒採用)。
LAZY_NEED_MIN_CHARS = 4
# 12-23 提案 ⑪ (svauto-zh-yue-skip)：中文會議裡 SenseVoice 把國語句子標成 <|yue|> (.228 已存 139 份中文場次，⑩ 會卸 LLM 的 40 份
# 觸發片全是這種，例「已经加装8只警示灯，并在9月10日前完成全员复训。」)。這片比對 Whisper 也是寫國語 (判支援)，只是白卸 LLM／白叫 Whisper。
# 前 ZH_CONTEXT_SLICES 片至少 ZH_CONTEXT_MIN 片標 <|zh|>、這片標 <|yue|>、SenseVoice 文字沒有拉丁字母也沒有粵語專用字 → 不比對。
# 英文會議被標 yue 的片 60 片有 12 片也沒有拉丁字母／粵語字 (例「到德.」)，所以一定要看前面大多標 zh；外語模式成立後照舊全比對。
# la_all 模擬：中文觸發 40→4、跳過 144 片；英文 13 場、韓文 10 場 0 片跳過。PI5_LANG_GUARD_ZH_YUE_SKIP=0／false／off／no 關。
ZH_YUE_SKIP = os.environ.get("PI5_LANG_GUARD_ZH_YUE_SKIP", "1").strip().lower() not in ("0", "false", "off", "no")
ZH_CONTEXT_SLICES = 5
ZH_CONTEXT_MIN = 4
# Mac P245 低1：跳過的片改記成 zh 會連鎖 (外語來賓的片全被標 yue、又寫成國語樣亂碼時整段不比對、外語模式永遠不成立)。
# 連續標 yue 的片最多跳過 ZH_YUE_SKIP_MAX_RUN 片，之後這一串照比對；遇到不是 yue 的片才重新計數。
# .228 已存 139 份中文場次最長連續國語樣 yue 片：0 片 100 份、1 片 36 份、2 片 3 份 (沒有 ≥4)，上限 3 不會多比對任何一片。
ZH_YUE_SKIP_MAX_RUN = 3
# Mac P246 低1：連續上限會被中間的 zh 片歸 0。外語來賓的 yue 片寫成國語樣亂碼、每 ≤3 片夾一片主持人或口譯的 zh (逐段口譯) 時，
# 每串都跳滿又改記 zh，中文情境一直成立、外語模式不成立。再加：最近 ZH_YUE_SKIP_WINDOW 片 (含這片) 已跳過 ZH_YUE_SKIP_WINDOW_MAX 片就照比對。
# .228 已存中文 139 場任 8 片內國語樣 yue 最多 2 片 (12 場；0 片 100、1 片 27)，不會多比對任何一片。
ZH_YUE_SKIP_WINDOW = 8
ZH_YUE_SKIP_WINDOW_MAX = 3
# Mac P245 提醒3：SenseVoice 原文是簡體，yue_colloquial.YUE_ONLY_CHARS 是繁體寫法；補簡體「谂」「啰」和「唔」(不改共用的那張表)
# Mac P246 提醒2：再補簡體／粵語專用的「揾」(搵)、「㖞」(喎)、「乜」「啫」「嘥」(.228 已存中文場次 35,407 片都沒出現，不會讓國語多比對)
_ZH_YUE_EXTRA_CHARS = "谂啰唔揾㖞乜啫嘥"
_FULLWIDTH_LATIN_RE = re.compile(r"[\uff21-\uff3a\uff41-\uff5a]")


def mandarin_like_yue(sv_text: str) -> bool:
    """標 <|yue|> 的 SenseVoice 文字看起來是國語：有漢字、沒有拉丁字母、沒有假名／諺文 (日文漢字＋假名也有漢字)、
    沒有粵語專用字 (yue_colloquial.YUE_ONLY_CHARS＋簡體「谂」「啰」和「唔」)。全形拉丁字母也算拉丁 (Mac P245 提醒3)。"""
    from yue_colloquial import YUE_ONLY_CHARS
    t = sv_text or ""
    if _LATIN_RE.search(t) or _FULLWIDTH_LATIN_RE.search(t) or _KANA_HANGUL_RE.search(t) or not re.search(r"[\u3400-\u9fff]", t):
        return False
    return not any(c in YUE_ONLY_CHARS or c in _ZH_YUE_EXTRA_CHARS for c in t)


def need_triggers_npu(sv_text: str) -> bool:
    """這個要比對的片要不要觸發 on_first_need：SenseVoice 原文去標點後 ≥ LAZY_NEED_MIN_CHARS 個字。"""
    return len(re.sub(r"[\W_]+", "", sv_text or "")) >= LAZY_NEED_MIN_CHARS


class ForeignLangGuard:
    """一場會議的即時稿用：決定哪些片要另外用 Whisper 比對（should_probe），比對後要不要改用 Whisper 的文字（decide）。"""

    def __init__(self, clock=None) -> None:
        self._memory = LanguageMemory(clock=clock) if clock is not None else LanguageMemory()
        self._skipped = 0
        # 提案 ⑪：最近幾片 SenseVoice 標的語系 (should_probe 每片記一次)；_zh_context＝這片之前大多標 zh
        self._recent_langs: deque = deque(maxlen=ZH_CONTEXT_SLICES)
        self._zh_context = False
        self.zh_yue_skipped = 0
        self._yue_skip_run = 0   # 這一串連續標 yue 的片已經跳過幾片 (Mac P245 低1)
        self._recent_skips: deque = deque(maxlen=ZH_YUE_SKIP_WINDOW)   # 最近幾片是不是被 ⑪ 跳過 (Mac P246 低1)
        # 12-19：Whisper 載好了沒 (meeting_minutes 開錄預載 _warm_whisper_for_lang_guard 做完就 set，成功或放棄都 set)。
        # 還沒載好時要比對的片先照用 SenseVoice 的字、記進 _pending (最多 DEFER_MAX 片)，載好後下一個要比對的片先補比對這些
        # (投票＋Whisper 文字給 retro_foreign_segments)。原本第一片同步等 Whisper 載入，英文會議第一段字約 12 s；
        # 前兩片本來就不可能換字 (foreign_mode 要 ≥3 票)，所以晚一點比對不影響即時稿用哪個字。
        self.whisper_ready = threading.Event()
        # 12-23 提案 (svauto-lazy-npu)：第一次要用 Whisper (第一個要比對、或開頭標日／韓先記下的片) 時呼叫一次。
        # meeting_minutes 這時才卸 LLM、載 Whisper：中文會議多半整場不必比對 (.228 已存 139 份中文為主的場次 84 份沒有要比對的片)，
        # 輪流模式下 LLM 就能留在 NPU、錄音中照樣預先整理 (v43：語系自動紀要 220.8 s vs 固定中文 84.3 s)。
        self.on_first_need: Optional[Callable[[], None]] = None
        self._need_fired = False
        self._need_lock = threading.Lock()   # Mac P239 R9：看了再設要在鎖裡 (兩條執行緒同時進 defer 不會觸發兩次)
        self._pending: List[Dict[str, Any]] = []
        # 記片 (defer)、丟多記的 (drop_extra_early)、取出 (take_pending) 在同一把鎖裡 (Mac P231 R4／R2)：切片 worker 執行緒記片的同時，
        # 事件迴圈的外層 finally 設 tail_only＋take_pending，原本 defer 剛過 tail_only 檢查時會把這片 append 到 finally 換上的新 list
        # (留 1 片音訊到下一場)，換 list 時也可能掉片。鎖住之後：finally 先拿到鎖 → defer 進來時 tail_only 已是 True → 不記；
        # defer 先拿到鎖 → finally 的 take_pending 等它記完再一起取走。
        self._pending_lock = threading.Lock()
        self._deferred_total = 0   # 這場累計跳過幾片 (P221 #1：上限是每場不是每批)
        self._overflow: List[Dict[str, Any]] = []   # 記片名額滿後只留音訊的日／韓片 (keep_overflow；錄完才補比對，同一把 _pending_lock)
        # decide 裡投票造成外語會議成立的時間 (Mac P236 低2：名額外的片只補留下後 EARLY_DEFER_TTL 內就成立的)。
        # 舊的支援票過遺忘窗、不經 decide 變成外語模式時不記 (Mac P237 R2)：那時名額外的片不補＝⑦ 的行為，不會更差。
        self._foreign_on_times: List[float] = []
        # 這次觸發片叫 Whisper 之前的時間 (take_pending(now) 記下，觸發片自己 decide 完清掉)：同一次觸發中成立時記這個時間，
        # 和 ⑦ 多記片的 TTL (take_pending 的 now) 同一個基準 (Mac P237 R1：原本記 decide 時的 clock()，含觸發片和補比對片的 Whisper 時間，
        # Pi 上名額外片的時效實際少 12–16 s)
        self._trig_t: Optional[float] = None
        # 補比對過的片判外語幾片 (這場累計)：到 EXTRA_BACKFILL_MIN_FOREIGN 片多記的片才補 (extra_backfill_allowed；Mac P230 中1、P231 低1)
        self._backfill_foreign = 0
        # 錄音已結束、只剩尾端切片 (meeting_minutes 收尾時設)：還不是外語會議就不再比對。
        # 2026-11-18 21:56 podcast：最後一片底噪「.」標 <|en|> → 送比對，stt_worker 這時才載入 Whisper (5.2 s)，
        # 尾端等待 6.4 s (同一份 podcast 前 12 場 0.9–1.6 s)。最後一兩片少一票不影響即時稿；高精度稿用前後各 4 片判斷。
        self.tail_only = False

    def foreign_mode(self) -> bool:
        return self._memory.dominant() == "foreign"

    def window_sec(self) -> float:
        """投票的遺忘窗 (秒)：外語模式只看這段時間內的票 (LanguageMemory.forget_sec)。"""
        return float(self._memory.forget_sec)

    def should_probe(self, sv_lang: str) -> bool:
        self._zh_context = sum(1 for x in self._recent_langs if x == "<|zh|>") >= ZH_CONTEXT_MIN
        self._recent_langs.append(sv_lang)
        self._recent_skips.append(False)
        if sv_lang != "<|yue|>":
            self._yue_skip_run = 0
        if not ENABLED:
            return False
        if self.foreign_mode():
            return True
        if self.tail_only:
            return False
        if sv_lang not in PROBE_LANGS:
            return False
        if self._memory.dominant() == "ok" and self._memory_full_ok():
            self._skipped += 1
            if self._skipped < OK_PROBE_EVERY:
                return False
        self._skipped = 0
        return True

    def skip_mandarin_yue(self, sv_lang: str, sv_text: str) -> bool:
        """提案 ⑪：should_probe 說要比對之後呼叫。中文會議 (這片之前 ZH_CONTEXT_SLICES 片至少 ZH_CONTEXT_MIN 片標 zh) 裡
        標 <|yue|>、文字看起來是國語的片 → True (不比對、不記片、不觸發)。外語模式成立後、開關關掉時一律 False。"""
        if not (ZH_YUE_SKIP and sv_lang == "<|yue|>" and self._zh_context) or self.foreign_mode() or not mandarin_like_yue(sv_text):
            return False
        if self._yue_skip_run >= ZH_YUE_SKIP_MAX_RUN:
            return False   # 這一串已跳過上限片數：之後照比對 (外語來賓被標 yue 時外語模式還能成立)
        if sum(self._recent_skips) >= ZH_YUE_SKIP_WINDOW_MAX:
            return False   # 最近幾片已跳滿 (中間夾 zh 片時連續上限會被歸 0，Mac P246 低1)
        self._yue_skip_run += 1
        if self._recent_skips:
            self._recent_skips[-1] = True
        self.zh_yue_skipped += 1
        if self._recent_langs:
            self._recent_langs[-1] = "<|zh|>"   # 跳過的片當中文算：連續幾片國語被標 yue 時中文情境不會被吃掉
        return True

    def wants_early_defer(self, sv_lang: str) -> bool:
        """這片標日／韓、還不是外語會議、這場記下的片還沒到 EARLY_DEFER_MAX (含一般 defer；不看時間，中途標日／韓的片也算) → 先記下來
        (defer early=True)，之後一起補比對。前 DEFER_MAX 個記下的照 8ddcef1 補；之後的是「多記的」(_is_extra)，見 drop_extra_early、
        extra_backfill_allowed。不當場比對 (不叫 Whisper)；should_probe 為 True 的片照原本流程。"""
        return (ENABLED and sv_lang in EARLY_DEFER_LANGS and not self.tail_only and not self.foreign_mode()
                and self._deferred_total < EARLY_DEFER_MAX)

    def _memory_full_ok(self) -> bool:
        items = [lg for _, lg in self._memory._items]
        return len(items) >= self._memory.size and all(lg == "ok" for lg in items)

    def defer(self, audio: Any, sv_lang: str, sv_text: str, sv_out: Optional[Dict[str, Any]], early: bool = False) -> bool:
        """這場前 DEFER_MAX 個要比對的片 (early=True 時上限 EARLY_DEFER_MAX) 先不比對 (記下來，之後 take_pending 補比對)，回 True＝這片先照用 SenseVoice 的字。
        前兩票本來就不可能換字 (foreign_mode 要 ≥3 票)，晚一點比對結果完全一樣 (第 3 個要比對的片補比對＋當場比對，外語會議照樣從這片換字)。
        已跳滿、已判外語會議 (要當場換成 Whisper 的字)、錄音已結束 (tail_only：之後不會再有比對來補) → False (照原本當場比對)。
        12-19 Mac P221 #1：原本只看 len(_pending)，補完一批又能再跳 → 「跳、跳、當場、跳、跳…」，外語會議第 4、5 片即時稿
        出 SenseVoice 的亂碼、尾端那片永遠不補。12-19 晚：原本 Whisper 已載好 (whisper_ready) 就不跳，但載好後第一次推論慢，
        .228 那場第一段字 6.0 s → 改成不論載好沒都跳前兩片 (whisper_ready 留著給預載流程與測試看)。"""
        # 要比對 (或開頭記下) 的片一定先經過這裡 (voice_pipeline.speech_to_text_live；提案 svauto-lazy-npu)。
        # 底噪長度的片只先記下時不觸發 (P239 低1)，這片要當場叫 Whisper (名額滿或外語模式) 時照樣觸發；
        # 判斷在記片鎖裡、回呼在鎖外叫 (P239 R9／P240)，回 False (呼叫端當場叫 Whisper) 之前一定已觸發。
        long_enough = need_triggers_npu(sv_text)   # 鎖外算 (鎖內只呼叫不會再拿鎖的東西，P233 R4)
        with self._pending_lock:
            # 判斷順序同 ⑦：名額 → tail_only → foreign_mode() (P231 R4：停在 foreign_mode() 時 finally 才設 tail_only，這片照樣記下、被 finally 一起取走)
            full = self._deferred_total >= (EARLY_DEFER_MAX if early else DEFER_MAX)
            tail = self.tail_only
            fm = not full and not tail and self.foreign_mode()
            deferred = not (full or tail or fm)
            # Mac P241 低1／P242 低1：這片用掉最後一個 DEFER_MAX 名額 (之後一般要比對的片就要當場叫 Whisper) 時不管長度都觸發；
            # 只看長度時前兩片都是底噪會不觸發，觸發延到「同一片就要叫 Whisper」(零提前量：LLM 還在 NPU 上，補比對丟票或卡住，⑧ 的 90 s 時效被吃掉)。
            fills_quota = deferred and self._deferred_total + 1 >= DEFER_MAX
            fire = not tail and (full or fm or long_enough or fills_quota)
            if deferred:
                seq = self._deferred_total   # 這場第幾個記下的片 (0 起)；early 且 ≥ DEFER_MAX＝多記的 (_is_extra)
                self._deferred_total += 1
                self._pending.append({"audio": audio, "lang": sv_lang, "text": sv_text, "sv_out": sv_out, "t": self._memory.clock(),
                                      "early": bool(early), "seq": seq})   # early＝開頭標日／韓先記下的片 (wants_early_defer)；補比對判外語才投票、留 Whisper 文字
        if fire:
            self._fire_first_need()
        if not deferred:
            return False
        if sv_out is not None:
            sv_out["probe_deferred"] = True
        return True

    def _fire_first_need(self) -> None:
        """第一次要用 Whisper：呼叫 on_first_need 一次 (之後不再呼叫)。回呼丟例外只印出來 (即時切片照常)。"""
        with self._need_lock:
            cb = self.on_first_need
            if cb is None or self._need_fired:
                return
            self._need_fired = True
        try:   # 回呼在鎖外呼叫 (它只開執行緒，但不在鎖裡叫外部程式碼)
            cb()
        except Exception as e:   # noqa: BLE001 — 回呼失敗不能讓即時切片失敗；第一次比對時 stt_worker 照舊自己載 Whisper
            print(f"[LangGuard] 第一次要比對：載入 Whisper 的回呼失敗，照舊比對時才載：{e!r}")

    def drop_extra_early(self, sv_lang: str, sv_text: str, whisper_text: Optional[str]) -> int:
        """觸發比對的這片不是判外語 (判支援、看不出來、Whisper 不能用＝whisper_text 為 None) → 丟掉多記的日／韓片
        (這場第 DEFER_MAX 個以後記下的 early 片) 不補比對，回傳丟了幾片；前 DEFER_MAX 個記下的片 (含一般 defer) 照補，
        Whisper 次數和 8ddcef1 相同。判外語時多記的片也留著，補比對時還要 extra_backfill_allowed (前面補比對的片有判外語) 才真的補 (v3，P230 中1)。
        12-21 Mac P228 中1：原本只在判「支援」時丟，看不出來 (一兩個英文字、底噪片) 時 6 片全補＝同步 7 次 Whisper。
        低4：原本只數 early 片，中間夾一般 defer 的片會多補 1 片；現在照這場記下的順序 (seq) 算。"""
        if whisper_text is not None and whisper_verdict(sv_lang, sv_text, whisper_text) == "foreign":
            return 0
        with self._pending_lock:
            keep = [it for it in self._pending if not _is_extra(it)]
            n = len(self._pending) - len(keep)
            self._pending = keep
        return n

    def note_backfill_verdict(self, verdict: Optional[str]) -> None:
        """補比對的片判外語 → 記一片 (這場累計)，到 EXTRA_BACKFILL_MIN_FOREIGN 片之後多記的片才補 (extra_backfill_allowed)。"""
        if verdict == "foreign":
            self._backfill_foreign += 1

    def extra_backfill_allowed(self) -> bool:
        """多記的片要補，除了觸發片判外語 (drop_extra_early 沒丟)，還要有補比對的片 (這一波前面的或之前幾波) 判外語。
        Mac P230 中1：日／韓文會議遇到判外語的觸發片 (底噪片 Whisper 寫「Thank you for watching.」、口音英文、標 yue 的英文)，
        v2 會把 6 片真日／韓文全補 (同步 7 次 Whisper、結果和 8ddcef1 一樣)；前 DEFER_MAX 片補完都判支援就不補多記的 (＝8ddcef1 的 3 次，
        第二波＝1 次)。藍牙馬來文開頭全標 ko、英文會議被標 ko 時前 2 片就判外語，多記的照補。"""
        return self._backfill_foreign >= EXTRA_BACKFILL_MIN_FOREIGN

    def now(self) -> float:
        """這個 guard 用的時鐘 (票、TTL 同一個)。"""
        return self._memory.clock()

    def take_pending(self, now: Optional[float] = None) -> List[Dict[str, Any]]:
        """取出並清空待補比對的片 (照錄音順序)。多記的 early 片記下超過 EARLY_DEFER_TTL 秒就不補；
        前 DEFER_MAX 個記下的片不看時間 (＝8ddcef1；Mac P228 低5：原本連第一片都丟，外語會議第一片標 en 的片晚出現時開頭換不掉)。
        now：觸發片叫 Whisper 之前記的時間 (P230 R3：原本在觸發片 Whisper 之後才看時鐘，重載 5.5 s 時錄音上 85.5 s 的片也被丟)；沒給＝現在。"""
        with self._pending_lock:
            out, self._pending = self._pending, []
        self._trig_t = now
        if now is None:
            now = self._memory.clock()
        return [it for it in out
                if not (_is_extra(it) and it.get("t") is not None and now - float(it["t"]) > EARLY_DEFER_TTL)]

    def keep_overflow(self, audio: Any, sv_lang: str, sv_text: str, sv_out: Optional[Dict[str, Any]]) -> bool:
        """這片標日／韓、還不是外語會議、錄音還沒結束、但記片名額 (EARLY_DEFER_MAX) 已滿 → 只留音訊 (最多 OVERFLOW_MAX 片)，回 True。
        候選 ⑬：標 nospeech、只寫底噪長度的片 (nospeech_gap_keep) 不看名額也留 (不佔名額、不觸發 on_first_need)。
        Mac P254 低1 (候選 D)：⑬ 片名額沒滿就收、通常比 ⑧ 早，開場噪音片會先佔滿 OVERFLOW_MAX，⑧ 名額外的日／韓亂碼片留不到。
        所以 OVERFLOW_MAX 滿時，日／韓片擠掉最新一片 ⑬ 片 (總數仍 ≤ OVERFLOW_MAX、錄完 Whisper 上限不變)；⑬ 片不擠別人。
        沒有 ⑬ 片時擠最新一片 ⑮ 片 (keep_dropped_extra 留的，標 dek；Mac P256 低1)。
        錄音中不叫 Whisper、不投票；錄完 take_overflow 取出，是外語會議才補比對 (voice_pipeline.backfill_overflow)。"""
        gap = nospeech_gap_keep(sv_lang, sv_text)   # 純函式放鎖外 (鎖內呼叫照 Mac P233 靜態測試列的那幾個)
        old = None
        with self._pending_lock:
            ja_ko_full = sv_lang in EARLY_DEFER_LANGS and self._deferred_total >= EARLY_DEFER_MAX
            if not ENABLED or not (ja_ko_full or gap) or self.tail_only or self.foreign_mode():
                return False
            if len(self._overflow) >= OVERFLOW_MAX:
                # Mac P256 低1：先擠最新一片 ⑬ 片，沒有 ⑬ 片再擠最新一片 ⑮ 片 (dek)；⑮ 留的若是 Whisper 回空字串的底噪片，
                # 原本後面錄完會換掉的 ⑧ 片留不到 (5400 場掃描 MAX 4 有 2 場、3 有 4 場亂碼 +1)。⑬ 片不擠別人。
                gaps = ([i for i, it in enumerate(self._overflow) if it.get("gap")]
                        or [i for i, it in enumerate(self._overflow) if it.get("dek")])
                if gap or not gaps:
                    return False
                old = self._overflow.pop(gaps[-1])
            self._overflow.append({"audio": audio, "lang": sv_lang, "text": sv_text, "sv_out": sv_out, "t": self._memory.clock(),
                                   "gap": gap})
        if old is not None and old.get("sv_out") is not None:
            old["sv_out"]["overflow_kept"] = False   # 被擠掉的 ⑬ 片錄完不補；改 sv_out 放鎖外 (P233／P236 靜態測試看鎖內呼叫)
        if sv_out is not None:
            sv_out["overflow_kept"] = True   # meeting_minutes 看到就掛上切片紀錄 (_rec)，錄完補比對時把 Whisper 文字寫回
        return True

    def overflow_in_window(self, item: Dict[str, Any]) -> bool:
        """名額外的片留下後 EARLY_DEFER_TTL 秒內外語會議成立過 → 錄完才補比對 (和 ⑦ 多記的片同一個 TTL)。
        Mac P236 低2：原本只看錄完那刻的 foreign_mode；日／韓文會議結尾一段外語讓外語模式成立時，開頭名額外那幾片 (Whisper 寫成英文翻譯)
        會被補比對、錄完換成英文、高精度稿也選。"""
        t = item.get("t")
        return t is not None and any(float(t) <= on <= float(t) + EARLY_DEFER_TTL for on in self._foreign_on_times)

    def take_overflow(self) -> List[Dict[str, Any]]:
        """取出並清空 keep_overflow／keep_dropped_extra 留的片 (照留下的順序；⑮ 的片在觸發時才放進來，排在較晚錄的 ⑧ 片後面，
        所以不一定是錄音順序，Mac P256 提醒 ⑤；目前沒有程式依賴順序)。錄完補比對、外層 finally 丟音訊都用它。"""
        with self._pending_lock:
            out, self._overflow = self._overflow, []
        return out

    def keep_dropped_extra(self, item: Dict[str, Any]) -> bool:
        """候選 ⑮ (12-24)：⑦ v3b 觸發片判外語、但前面補比對判外語不到 EXTRA_BACKFILL_MIN_FOREIGN 片 (extra_backfill_allowed 不成立)
        而不補的多記日／韓片，不直接丟，改只留音訊 (和 ⑧ 名額外同一個 _overflow)，
        錄完是外語會議、EARLY_DEFER_TTL 內成立過才補比對 (voice_pipeline.backfill_overflow)。日／韓文會議錄完不叫 Whisper。
        v70：開頭噪音片 Whisper 回空字串、不算外語票，被推後的第 2 句那片 (ja「モズバリオ.」) 被丟掉，亂碼留在逐字稿。
        OVERFLOW_MAX 滿時和 ⑧ 的日／韓片一樣擠掉最新一片 ⑬ 片 (P254 候選 D)；錄音尾端 (tail_only) 不留。
        觸發片不是判外語 (drop_extra_early，多半是日／韓文會議) 丟的片不接：接了要改的審查測試多 27 條 (時效門檻、只留音訊的片)，v70 也用不到。"""
        if not ENABLED or not DROPPED_EXTRA_KEEP or not isinstance(item, dict):
            return False
        old = None
        with self._pending_lock:
            if self.tail_only:
                return False
            if len(self._overflow) >= OVERFLOW_MAX:
                gaps = [i for i, it in enumerate(self._overflow) if it.get("gap")]
                if not gaps:
                    return False
                old = self._overflow.pop(gaps[-1])
            self._overflow.append({"audio": item.get("audio"), "lang": item.get("lang", ""), "text": item.get("text", ""),
                                   "sv_out": item.get("sv_out"), "t": item.get("t"), "gap": False, "dek": True})
        if old is not None and old.get("sv_out") is not None:
            old["sv_out"]["overflow_kept"] = False   # 被擠掉的 ⑬ 片錄完不補 (鎖外改)
        out = item.get("sv_out")
        if out is not None:
            out["overflow_kept"] = True
        return True

    def decide(self, sv_lang: str, sv_text: str, whisper_text: str, at: Optional[float] = None) -> Optional[str]:
        """記下這片的判斷；回傳 "whisper"（改用 Whisper 的文字）或 None（照用 SenseVoice）。
        at：這片的時間 (補比對跳過的片時給 defer 記下的時間；沒給＝現在)。"""
        verdict = whisper_verdict(sv_lang, sv_text, whisper_text)
        was = self.foreign_mode()
        self._memory.add(verdict, at)
        now_fm = self.foreign_mode()
        if now_fm and not was:   # 外語會議成立的時間 (overflow_in_window 用)：同一次觸發中＝觸發片叫 Whisper 之前 (P237 R1)
            self._foreign_on_times.append(self._trig_t if self._trig_t is not None else self._memory.clock())
        if at is None:
            self._trig_t = None   # 觸發片自己的票 (沒給 at) 是這次觸發的最後一票
        if not now_fm:
            return None
        return "whisper" if verdict == "foreign" or short_latin_garbage(sv_lang, sv_text, whisper_text) else None


def retro_foreign_segments(guard: Optional["ForeignLangGuard"], segments: List[str], recs: Sequence[Dict[str, Any]],
                           clean: Callable[[str], str], min_s: Optional[int] = None) -> int:
    """錄音結束時這場是外語會議 (guard.foreign_mode())：前面比對過 (rec 有 wtext)、判成外語、但當時還不夠多數沒換的段落，
    就地換成 Whisper 的文字 (clean 是即時稿用的清理)。回傳換了幾段；不是外語會議或沒有這種段落時不動。
    segments 與 recs 一一對應 (meeting_minutes 的 live_segments／live_seg_recs)。"""
    if guard is None or not ENABLED or not guard.foreign_mode():
        return 0
    n = 0
    for k, rec in enumerate(recs):
        w = rec.get("wtext")
        if k >= len(segments) or not w or rec.get("src") != "sv" or rec.get("use") == "whisper":
            continue
        if min_s is not None and int(rec.get("s", 0) or 0) < min_s:   # 錄音中補換只看遺忘窗內的段落 (P223 #4)
            continue
        if not replace_ok(rec.get("lang", ""), rec.get("text", ""), w):   # 判外語，或日／韓標記的亂碼配短拉丁字 (12-22 提案)
            continue
        t = clean(w.strip())
        if t:
            segments[k] = t
            n += 1
    return n


def _foreignish(rec: Any) -> bool:
    """這段是不是外語段：用了 Whisper 的字，或有 Whisper 比對文字而且判外語 (insert_foreign_gaps 看前後段用)。"""
    if not isinstance(rec, dict):
        return False
    if rec.get("use") == "whisper":
        return True
    w = rec.get("wtext")
    return bool(w) and whisper_verdict(rec.get("lang", ""), rec.get("text", ""), w) == "foreign"


def insert_foreign_gaps(guard: Optional["ForeignLangGuard"], segments: List[str], recs: List[Dict[str, Any]],
                        gaps: Sequence[Any], clean: Callable[[str], str]) -> int:
    """錄音結束時這場是外語會議 (guard.foreign_mode())：SenseVoice 沒出字 (當底噪丟掉，沒進 segments) 的片，比對 (含補比對) 有 Whisper
    文字、判外語、清理後不是空的，就照記下的位置插回 segments／recs (兩個 list 同位置一起插，retro_foreign_segments 不會錯位)。
    gaps＝[(丟掉當時的 len(segments), 切片紀錄)…] 照時間順序。回傳插了幾段。錄音中不插 (錄音中翻譯照段落順序翻，中間插一段會對不上)。
    12-21 量 (.228 全部 *.live_asr.json 147 場)：SenseVoice 判底噪又有 Whisper 比對的 42 片，判外語 37 片的 Whisper 文字都是真句子
    (法／西／馬來文整句，沒有片尾幻覺)，5 片空字串；當時沒用 Whisper 的字、從即時稿掉了 25 片 (藍牙馬來文第 1 片
    「…Topik pertama ialah latihan.」就是這樣掉的；Mac P228 請看 2 的設計)。"""
    if guard is None or not ENABLED or not guard.foreign_mode():
        return 0
    n = 0
    for pos, rec in gaps:
        w = rec.get("wtext")
        if not w or rec.get("src") != "sv" or rec.get("use") == "whisper":
            continue
        if whisper_verdict(rec.get("lang", ""), rec.get("text", ""), w) != "foreign":
            continue
        t = clean(w.strip())
        if not t or t in ("-", ",", "，", "。", "、"):
            continue
        k = min(int(pos) + n, len(segments))
        near = [recs[j] for j in (k - 1, k) if 0 <= j < len(recs)]
        if near and not any(_foreignish(r) for r in near):
            # Mac P232 低1：前後段都是 SenseVoice 正常出字、沒有判外語的 Whisper 文字 (日／韓／英文段裡的底噪片：Whisper 翻譯或幻覺) → 不插。
            # 藍牙馬來文第 1 片、西文亂碼開頭這種，旁邊就是判外語的片，照插。
            continue
        segments.insert(k, t)
        recs.insert(k, rec)
        rec["use"] = "whisper"   # 這片用了 Whisper 的字 (retro_foreign_segments 跳過；插回在 save_live_asr 之前，存檔也照實記)
        n += 1
    return n


def refine_whisper_choices(slices: Sequence[Dict[str, Any]]) -> List[int]:
    """高精度逐字稿：slices = 即時切片（有比對過的片帶 sv_lang／sv_text／wtext）。
    回傳要改用 Whisper 文字的片索引：這片判外語，且前後各 REFINE_WINDOW 個有判斷的片（含自己）六成以上、至少 3 片判外語。"""
    if not ENABLED:
        return []
    judged = []
    short = []   # 12-22 提案：日／韓標記的假名／諺文亂碼配短拉丁字 (判看不出來，不算進別片的窗)
    for k, s in enumerate(slices):
        if s.get("wtext") is None:
            continue
        v = whisper_verdict(s.get("sv_lang", ""), s.get("sv_text", ""), s["wtext"])
        if v:
            judged.append((k, v))
        elif short_latin_garbage(s.get("sv_lang", ""), s.get("sv_text", ""), s["wtext"]):
            short.append(k)
    out = []
    for j, (k, v) in enumerate(judged):
        if v != "foreign":
            continue
        win = [x for _, x in judged[max(0, j - REFINE_WINDOW):j + REFINE_WINDOW + 1]]
        n = win.count("foreign")
        if n >= 3 and n >= 0.6 * len(win):
            out.append(k)
    for k in short:
        # 前後各 REFINE_WINDOW 個有判斷的片 (不含自己) 照同一個門檻：至少 3 片、六成以上判外語才換
        j = sum(1 for kk, _ in judged if kk < k)
        win = [x for _, x in judged[max(0, j - REFINE_WINDOW):j + REFINE_WINDOW]]
        n = win.count("foreign")
        if n >= 3 and n >= 0.6 * len(win):
            out.append(k)
    return sorted(out)


def pseudo_tokens(text: str, start: float, end: float):
    """Whisper 沒有逐字時間：依字（空白分隔的詞；泰文等沒有空白的就一個字一個字）平均分到 [start, end)，
    回傳 (tokens, times)，tokens 接起來 strip() 後等於 text.strip()（高精度稿依時間把字分回 VAD 句子用）。"""
    t = (text or "").strip()
    toks = re.findall(r"\s*\S+", t)
    if len(toks) <= 1 and len(t) > 1:
        toks = list(t)
    if not toks:
        return [], []
    first = toks[0][:1]
    if _LETTER_RE.match(first) and not _CJK_SCRIPT_RE.match(first) and not _THAI_RE.match(first):
        # 用空白分詞的文字 (拉丁、西里爾、阿拉伯、天城…) 接在前一片後面要有空白（字接起來 strip 後仍等於 text）；
        # 2026-11-23：原本只看拉丁字母，俄文、阿拉伯文的片跟前一片黏在一起
        toks[0] = " " + toks[0]
    step = max(0.0, end - start) / len(toks)
    return toks, [start + i * step for i in range(len(toks))]


# 12-24 候選 ⑫ (proposal/sv-nospeech-garble)：SenseVoice 標 <|nospeech|> 卻寫出假名／諺文亂碼的片，當成標 ja／ko 交給外語比對。
# .228 v64 藍牙西文第 2 場第 2 片「ネモズバリをテ.」(標 nospeech、8 字) 沒比對 (只有 en／yue 當場比、ja／ko 先記下)、又超過底噪長度，
# 亂碼留在逐字稿、蓋掉一整句 (「Tenemos varios temas…」約 12 詞；wer_num 比 v42 同場次 +2.07 點的主因)。.228 全部 187 份切片紀錄只有這 1 片。
# 換成 ja／ko 之後，先記下、名額外留音訊、短拉丁換字、日／韓片判支援不投票都照現有規則，和真的標 ja／ko 的片完全一樣：
# 日／韓／中文會議記下的片平常不叫 Whisper，但中途有標 en／yue 的片要比對時會一起補比對 (多 1 次 Whisper、on_first_need 提早)；
# 中文／粵語會議裡照換的片用掉最後一個 DEFER_MAX 名額時也會觸發 on_first_need (need_triggers_npu 只看字數) (Mac P252 提醒 ①③)。
# 外語會議開頭 2 片 nospeech 假名底噪佔掉 DEFER_MAX，後面標 ko 的亂碼變成「多記的」，補比對的片沒判外語時不補 (P252 提醒 ②)；
# 長音「ー」和半形長音 (U+FF70) 算假名，「ーーーー」也會換 (P252 提醒 ⑤)。都和真的標 ja 的片同樣處理；已存資料這種片只有 1 片 (v64)。
# 底噪長度 (去掉標點後 < SHORT_LATIN_MIN_SV_CHARS 字) 與沒有假名／諺文的片照舊。PI5_SV_NOSPEECH_AS_JAKO=0／false／off／no 關。
NOSPEECH_AS_JAKO = os.environ.get("PI5_SV_NOSPEECH_AS_JAKO", "1").strip().lower() not in ("0", "false", "off", "no")
# 假名／諺文要佔去掉標點後字數的一半以上 (Mac dr P252 前提點 1)：v64 那片「ネモズバリをテ」7/7、同場標 ko 的亂碼 8/8；
# 「中文中文の」(1/5)、「helloの」(1/6) 這種中文／英文句子夾一個假名的不換 (不然中文／英文會議多佔先記名額，用掉最後一個 DEFER_MAX 名額還會觸發 ⑩ 卸 LLM)。
NOSPEECH_GARBLE_MIN_RATIO = 0.5
_KANA_RE = re.compile("[\u3040-\u30ff\u31f0-\u31ff\uff66-\uff9f]")   # _KANA_HANGUL_RE 的假名那幾段


def guard_lang(sv_lang: str, sv_text: str) -> str:
    """給外語比對用的語言標記：<|nospeech|>、去掉標點後 ≥ SHORT_LATIN_MIN_SV_CHARS 字、假名／諺文佔一半以上 (NOSPEECH_GARBLE_MIN_RATIO)
    → <|ja|> (假名多) 或 <|ko|>；其他照原樣。
    用在 voice_pipeline 的「要不要先記下」「名額外留音訊」與 short_latin_garbage (錄完補換、高精度稿讀切片紀錄的原標記 nospeech)。
    放在檔案最後：class ForeignLangGuard 的行號不動 (Mac P247 test_s1_counter_sites_static 斷言行號)。"""
    if not NOSPEECH_AS_JAKO or sv_lang != "<|nospeech|>":
        return sv_lang
    core = re.sub(r"[\W_]+", "", sv_text or "")
    garble = len(_KANA_HANGUL_RE.findall(core))
    if len(core) < SHORT_LATIN_MIN_SV_CHARS or garble < NOSPEECH_GARBLE_MIN_RATIO * len(core):
        return sv_lang
    return "<|ja|>" if 2 * len(_KANA_RE.findall(core)) >= garble else "<|ko|>"

# 12-24 候選 ⑬ (proposal/sv-nospeech-gap-keep)：外語會議成立前，SenseVoice 標 <|nospeech|>、只寫底噪長度 (去標點 < SHORT_LATIN_MIN_SV_CHARS 字，
# 例「.」) 的片也只留音訊 (keep_overflow，和 ⑧ 名額外的日／韓片同一套；不佔記片名額、不觸發 on_first_need)。錄完是外語會議才補比對
# (backfill_overflow，判外語才寫 Whisper 文字)，⑦ 的 insert_foreign_gaps 才插得回這片 (原本這種片不比對，沒有 Whisper 文字、插不回)。
# .228 v66 S1／W2、v68 (現行) 藍牙西文第 2 句「Tenemos varios temas que tratar. El primer tema es la formación」整句掉，就是這種片；
# 離線把那段送 Whisper 24/24 寫對。.228 已存 193 份切片紀錄：外語會議成立前這種片 3 片 (西 2、阿 1)；非外語會議錄完丟掉、不叫 Whisper。
# 錄完每片多一次 Whisper (約 3–4 s)，和 ⑧ 共用 OVERFLOW_MAX 上限與 EARLY_DEFER_TTL；名額滿時 ⑧ 的日／韓片擠掉最新一片 ⑬ 片 (Mac P254 低1)。
# PI5_SV_NOSPEECH_GAP_KEEP=0／false／off／no 關。
NOSPEECH_GAP_KEEP = os.environ.get("PI5_SV_NOSPEECH_GAP_KEEP", "1").strip().lower() not in ("0", "false", "off", "no")


def nospeech_gap_keep(sv_lang: str, sv_text: str) -> bool:
    """標 <|nospeech|>、去掉標點後不到 SHORT_LATIN_MIN_SV_CHARS 字 (底噪長度，SenseVoice 不出字的那種片) → True。"""
    return (NOSPEECH_GAP_KEEP and sv_lang == "<|nospeech|>"
            and len(re.sub(r"[\W_]+", "", sv_text or "")) < SHORT_LATIN_MIN_SV_CHARS)

# 12-24 候選 ⑮ (proposal/sv-dropped-extra-keep)：⑦ v3b 觸發片判外語、但 extra_backfill_allowed 不成立而不補的多記日／韓片
# 改成只留音訊 (ForeignLangGuard.keep_dropped_extra，和 ⑧ 共用 OVERFLOW_MAX／EARLY_DEFER_TTL)，錄完是外語會議才補比對。
# .228 v70：開頭插 6 s 噪音 (真 Whisper 回空字串、不算外語票) 時，被推後的第 2 句那片 (ja「モズバリオ.」) 被丟掉、亂碼留著。
# 隨機外語會議 360 場 (Mac P253 的產生器)：變差 0、變好 92，錄完每場平均多叫 Whisper 0.6 次 (最多 4)；修掉 P252 提醒 ②／P253 提醒 ③ 的最壞序列。
# 日／韓文會議錄完不是外語會議 → 不叫 Whisper。PI5_SV_DROPPED_EXTRA_KEEP=0／false／off／no 關。
DROPPED_EXTRA_KEEP = os.environ.get("PI5_SV_DROPPED_EXTRA_KEEP", "1").strip().lower() not in ("0", "false", "off", "no")
