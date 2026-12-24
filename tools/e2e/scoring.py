"""LocalNote e2e 評分函式 (純函式，無硬體相依，可在 CI 離線測試)。"""
import functools
import os
import re
import unicodedata
import warnings
from decimal import Decimal
import logging
_log = logging.getLogger(__name__)

try:
    import opencc
    _CC = opencc.OpenCC("s2twp")
except Exception:  # CI 環境可能沒有 OpenCC
    _CC = None

try:
    import cn2an       # 中文數字 → 阿拉伯數字（cer_num 用；沒裝就不算 cer_num）
except ImportError:
    cn2an = None

PLACEHOLDERS = ("（核心重點", "若無具體待辦", "只寫真正定案", "不要重複規則", "每點 40 字以內", "依議題分點",
                "模型輸出長度不足", "the model ran out of output length")   # ensure_sections() 的截斷標記也算失敗
SECTIONS = ("## 摘要", "## 待辦", "## 決議")
SECTIONS_EN = ("## Summary", "## Action Items", "## Decisions")   # 英文會議的紀要 (2026-11-03 起跟著逐字稿語言)


# 嚴格模式 (P161，PI5_SCORING_STRICT_TW=1，預設關)：s2twp 對已經是正體的字也會再轉一次 (鄰里 → 鄰裡、干擾 → 幹擾)，
# 參考稿和辨識稿都被轉，所以這些字寫錯不算錯。嚴格模式把下面的字保留成原字，其他照舊。
# (正體字, s2twp 換成的字, 意思差在哪)。只收意思不同的；兩種寫法都有人用的 (占領／佔領、公布／公佈) 不收。
# 預設不開：會動到所有歷史 CER。限制：簡體輸入的「里面」「干净」也會留成「里」「干」，所以只適合兩邊都已經是正體的稿。
_STRICT_TW = (
    # 單獨一個字就會被換
    ("丑", "醜", "地支、小丑；醜是難看"),
    ("丰", "豐", "丰采（神態）；豐是多"),
    ("么", "麼", "么兒、么喝（ㄧㄠ）；麼是什麼"),
    ("于", "於", "姓于；於是介詞（「于是」是簡體寫法）"),
    ("云", "雲", "云云、人云亦云（說）；雲是天上的雲"),
    ("仆", "僕", "前仆後繼（倒下）；僕是僕人"),
    ("余", "餘", "姓余、我；餘是剩下"),
    ("佣", "傭", "佣金；傭是雇工"),
    ("准", "準", "准許；準是標準、準備"),
    ("几", "幾", "茶几；幾是數量"),
    ("划", "劃", "划船、划算；劃是計劃"),
    ("吁", "籲", "長吁短歎；籲是呼籲"),
    ("后", "後", "皇后；後是前後"),
    ("咸", "鹹", "咸豐、老少咸宜（都）；鹹是味道"),
    ("夸", "誇", "夸父、夸克；誇是誇獎"),
    ("岳", "嶽", "岳父、姓岳；嶽是高山（「五嶽」也寫「五岳」，這點有重疊）"),
    ("干", "幹", "干擾、干涉；幹是做事、樹幹"),
    ("征", "徵", "征服、遠征；徵是徵求、特徵"),
    ("斗", "鬥", "漏斗、北斗；鬥是打鬥"),
    ("朴", "樸", "姓朴、朴子市；樸是樸素"),
    ("游", "遊", "游泳、姓游；遊是旅遊"),
    ("筑", "築", "古樂器、貴陽簡稱；築是建築"),
    ("苧", "薴", "苧麻；薴是另一種植物（薴烯）"),
    ("范", "範", "姓范；範是模範、範圍"),
    ("辟", "闢", "復辟；闢是開闢"),
    ("郁", "鬱", "濃郁、姓郁；鬱是憂鬱"),
    ("采", "採", "風采、神采；採是採取"),
    ("里", "裡", "公里、鄰里；裡是裡面"),
    ("涂", "塗", "姓涂；塗是塗抹"),
    # 單獨不換，在某些詞裡才換 (一只 → 一隻、面包 → 麵包)
    ("只", "隻", "只有；隻是量詞（「一只」是錯字）"),
    ("系", "係", "系統；係是關係"),
    ("系", "繫", "系統；繫是聯繫、綁（「系上」在台灣也可能是「系所上」）"),
    ("面", "麵", "表面、吃面子；麵是麵條"),
    ("胡", "鬍", "胡說、姓胡；鬍是鬍子"),
    ("谷", "穀", "山谷；穀是穀物"),
    ("卷", "捲", "考卷、卷子；捲是捲起"),
    ("舍", "捨", "宿舍；捨是捨棄"),
    ("松", "鬆", "松樹；鬆是放鬆"),
    ("制", "製", "制度；製是製造"),
    ("表", "錶", "表格；錶是手錶"),
    ("姜", "薑", "姓姜；薑是生薑"),
    ("沈", "瀋", "姓沈；瀋是瀋陽"),
    ("回", "迴", "回來；迴是迂迴（P159 就列為不同；「回文／迴文」這類有重疊）"),
    ("出", "齣", "出去；齣是量詞"),
    ("干", "乾", "干涉；乾是乾燥"),
    ("御", "禦", "御用、皇帝的；禦是抵抗"),
    ("致", "緻", "致謝；緻是精緻"),
    ("曲", "麴", "歌曲；麴是酒麴"),
    ("苔", "薹", "青苔；薹是菜薹"),
)
_STRICT_PAIRS = {(c, t) for c, t, _ in _STRICT_TW}
_STRICT_RE = re.compile("[" + "".join(sorted({c for c, _, _ in _STRICT_TW})) + "]")


def _strict_restore(text: str, out: str) -> str:
    """out 是 text 轉完的結果：把 _STRICT_TW 的字換回原字。長度一樣就逐字對；詞彙轉換讓長度變了 (線程 → 執行緒) 才做對齊。"""
    res = list(out)
    if len(text) == len(out):
        spans = [(0, 0, len(out))]
    else:
        from difflib import SequenceMatcher
        spans = [(i1, j1, i2 - i1) for tag, i1, i2, j1, j2 in SequenceMatcher(None, text, out, autojunk=False).get_opcodes()
                 if tag == "replace" and i2 - i1 == j2 - j1]
    for i, j, n in spans:
        for k in range(n):
            if (text[i + k], res[j + k]) in _STRICT_PAIRS:
                res[j + k] = text[i + k]
    return "".join(res)


_STRICT_SPLIT_RE = re.compile(r"([^\u4e00-\u9fff]+)")


def _to_tw_strict(text: str) -> str:
    whole = _CC.convert(text)
    parts = _STRICT_SPLIT_RE.split(text)                 # 切成一段段中文各自對，別處的長度變化不會影響
    outs = [_CC.convert(x) if x else x for x in parts]
    if "".join(outs) != whole:                           # 切開會改變轉換結果 (詞跨過標點)：整份對
        return _strict_restore(text, whole)
    return "".join(_strict_restore(x, o) for x, o in zip(parts, outs))


def to_tw(text: str) -> str:
    if _CC and text:
        try:
            if os.environ.get("PI5_SCORING_STRICT_TW", "").strip() == "1" and _STRICT_RE.search(text):
                return _to_tw_strict(text)
            return _CC.convert(text)
        except Exception as _exc:
            _log.debug("scoring.py:27 略過：%s", _exc)
    return text or ""


# 阿拉伯文評分前的標準化 (阿拉伯文 ASR 評分的慣例，12-02 ar_short)：alef 的 hamza 寫法 (أ إ آ ٱ) 都算 ا、ى 算 ي，
# 東阿拉伯數字算阿拉伯數字；母音符號 (tashkeel) 本來就因 unicodedata 類別 M 不計。只影響阿拉伯字母，其他語言不變。
_AR_NORM = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ى": "ي",
                          **{chr(0x0660 + i): str(i) for i in range(10)}})


# 中文異體字 (P159，12-11 FLEURS 粵語：參考稿「說」、辨識稿「説」算成錯字)：只收「同一個字的兩種寫法」，
# 意思有一點不同的都不收 (煙／菸、乾／幹／干、回／迴、裡／里、台／臺／檯、著／着、週／周、嘆／歎……)；拿不準就不收。
# 不能用 OpenCC 的 hk2t／t2s 來回轉：會連煙／菸、乾／幹一起合併。(異體, 統一成, 理由)；統一成的字是 OpenCC s2twp 的寫法。
_ZH_VARIANTS = (
    ("説", "說", "港式／日式字形 (右上「兑／兌」)，HKVariants；FLEURS 粵語評分實測出現 5 次"),
    ("衞", "衛", "港式字形 (中間「帀／韋」)，HKVariants"),
    ("綫", "線", "港式寫法 (聲旁戔／泉)，HKVariantsRev；意思都是細長的絲或路線"),
    ("敍", "敘", "偏旁攴／攵，HKVariants"),
    ("兑", "兌", "新舊字形 (上面八／丷)，HKVariants"),
    ("悦", "悅", "新舊字形 (兌／兑)，HKVariants"),
    ("脱", "脫", "新舊字形 (兌／兑)，HKVariants"),
    ("税", "稅", "新舊字形 (兌／兑)，HKVariants"),
    ("鋭", "銳", "新舊字形 (兌／兑)，HKVariants"),
    ("閲", "閱", "新舊字形 (兌／兑)，HKVariants"),
    ("蜕", "蛻", "新舊字形 (兌／兑)，HKVariants"),
    ("温", "溫", "新舊字形 (右上囚／日)，HKVariants"),
    ("愠", "慍", "新舊字形 (囚／日)，HKVariants"),
    ("緼", "縕", "新舊字形 (囚／日)，HKVariants"),
    ("氲", "氳", "新舊字形 (囚／日)，HKVariants"),
    ("媪", "媼", "新舊字形 (囚／日)，HKVariants"),
    ("腽", "膃", "新舊字形 (囚／日)，HKVariants"),
    ("榅", "榲", "新舊字形 (囚／日)，HKVariants"),
    ("揾", "搵", "新舊字形 (囚／日)，HKVariants；粵語「搵食」兩種都寫"),
    ("醖", "醞", "新舊字形 (囚／日)，HKVariants"),
    ("藴", "蘊", "新舊字形 (囚／日)，HKVariants"),
    ("鰛", "鰮", "新舊字形 (囚／日)，HKVariants"),
    ("户", "戶", "新舊字形 (起筆撇／點)，HKVariants"),
    ("卧", "臥", "新舊字形 (右邊人／卜)，HKVariants"),
    ("葱", "蔥", "聲旁悤／匆的寫法，HKVariants"),
    ("鈎", "鉤", "偏旁句／勾，HKVariants；意思都是鉤子"),
    ("枱", "檯", "港式寫法，HKVariants；都是桌子 (「台」「臺」不收)"),
    ("柺", "枴", "右下刀／力，HKVariants；都是枴杖 (「拐」不收)"),
    ("溼", "濕", "HKVariants；都是潮濕"),
    ("糭", "粽", "HKVariantsRev；都是粽子"),
    ("糉", "粽", "TWVariants；都是粽子"),
    ("粧", "妝", "HKVariantsRev；都是化妝"),
    ("啓", "啟", "TWVariants；攴／攵 的位置"),
    ("爲", "為", "TWVariants；爪頭的寫法"),
    ("衆", "眾", "TWVariants；血／目的寫法"),
    ("羣", "群", "TWVariants；君、羊左右或上下"),
    ("牀", "床", "TWVariants；爿／广"),
    ("裏", "裡", "TWVariants；衣包在外面或在左邊 (「里」不收)"),
    ("峯", "峰", "TWVariants；山在左或在上"),
    ("麪", "麵", "TWVariants；聲旁面／丏 (「面」不收)"),
    ("麫", "麵", "同「麪」的舊寫法，OpenCC t2s 同一字"),
    ("祕", "秘", "TWVariants；偏旁示／禾"),
    ("癡", "痴", "TWVariants；聲旁疑／知"),
    ("鉢", "缽", "TWVariants；偏旁缶／金"),
    ("踊", "踴", "TWVariants；聲旁勇／甬"),
    ("脣", "唇", "TWVariants；偏旁口／肉"),
    ("竈", "灶", "TWVariants；會意字和舊字"),
    ("皁", "皂", "TWVariants；下面七／十"),
    ("僞", "偽", "TWVariants；為／爲"),
    ("污", "汙", "TWVariants；右邊于／亏的寫法"),
    ("産", "產", "新舊字形 (上面文／立的寫法)，t2s 同一字"),
    ("凈", "淨", "偏旁水／冰，t2s 同一字"),
    ("滙", "匯", "三點水在裡面或外面，t2s 同一字 (「彙」不收)"),
    ("卽", "即", "新舊字形，t2s 同一字"),
    ("旣", "既", "新舊字形，t2s 同一字"),
    ("厠", "廁", "偏旁广／厂，t2s 同一字"),
    ("墻", "牆", "偏旁爿／土，t2s 同一字"),
    ("奬", "獎", "下面犬／大，t2s 同一字"),
    ("嵗", "歲", "上面止／山，t2s 同一字"),
    ("録", "錄", "新舊字形 (彔／录)，t2s 同一字"),
    ("緑", "綠", "新舊字形 (彔／录)，t2s 同一字"),
    ("眞", "真", "新舊字形，t2s 同一字"),
    ("鎭", "鎮", "新舊字形 (真／眞)，t2s 同一字"),
    ("絶", "絕", "右上刀／色的寫法，t2s 同一字"),
    ("綉", "繡", "聲旁肅／秀，t2s 同一字"),
    ("綳", "繃", "聲旁崩／朋的寫法，t2s 同一字"),
    ("駡", "罵", "上面网／口口，t2s 同一字"),
    ("艷", "豔", "左邊豐／豊的寫法，t2s 同一字"),
    ("舘", "館", "偏旁食／舍，t2s 同一字"),
    ("証", "證", "聲旁登／正，t2s 同一字；現代都當證明用"),
    ("謡", "謠", "新舊字形，t2s 同一字"),
    ("贜", "贓", "聲旁臧／藏，t2s 同一字"),
    ("贋", "贗", "新舊字形，t2s 同一字"),
    ("鑒", "鑑", "金在左或在下，t2s 同一字"),
    ("銹", "鏽", "聲旁肅／秀，t2s 同一字"),
    ("鎌", "鐮", "聲旁廉／兼，t2s 同一字"),
    ("鷄", "雞", "偏旁隹／鳥，t2s 同一字"),
    ("頽", "頹", "左邊禿的寫法，t2s 同一字"),
    ("顔", "顏", "新舊字形 (彥／彦)，t2s 同一字"),
    ("鰐", "鱷", "聲旁噩／咢，t2s 同一字"),
    ("査", "查", "新舊字形 (旦／且)，t2s 同一字"),
    ("竪", "豎", "下面豆／立，t2s 同一字"),
    ("敎", "教", "新舊字形，t2s 同一字"),
    ("麽", "麼", "下面幺／么的寫法，t2s 同一字"),
    ("囱", "囪", "新舊字形，HKVariants"),
)
_ZH_VAR = str.maketrans({v: c for v, c, _ in _ZH_VARIANTS})
# OpenCC 之前先換一次：它的詞彙表只認標準寫法 (「線程」→「執行緒」，「綫程」不認)。OpenCC 自己會轉的字 (裏、温、爲……) 留給它：
# 那些也可能是簡體字 (户、卧)，先換會讓它的簡體詞對不上。
_ZH_VAR_PRE = str.maketrans({v: c for v, c, _ in _ZH_VARIANTS if to_tw(v) == v})


def zh_variant_norm(text: str) -> str:
    """轉台灣繁體並統一異體字 (_ZH_VARIANTS)。"""
    return to_tw((text or "").translate(_ZH_VAR_PRE)).translate(_ZH_VAR)


LATIN_LOWER = True       # CER、WER 不分英文大小寫 (P167)；False＝P167 之前的算法，只給 rescore_case.py 比較用


@functools.lru_cache(maxsize=None)
def _latin(c: str) -> str:
    """這個字元 NFKC 之後剛好是一個拉丁字母就回傳那個字母 (全形 Ｍ → M)，不是回傳空字串。
    逐字元看，不整串做 NFKC：①→1、㈱→(株)、半形片假名→全形、ﬁ→fi 會改到字數和數字。"""
    n = c if c.isascii() else unicodedata.normalize("NFKC", c)
    return n if len(n) == 1 and n.isalpha() and unicodedata.name(n, "").startswith("LATIN ") else ""


@functools.lru_cache(maxsize=None)
def _latin_lower(c: str) -> str:
    """拉丁字母 → 小寫 (É→é，重音留著)；一個字元進、一個字元出，小寫不是一個字元的 (İ) 和其他文字照原樣。"""
    low = _latin(c).lower()
    return low if len(low) == 1 else c


def latin_lower(text: str) -> str:
    """整串逐字元 _latin_lower；LATIN_LOWER 關掉時照原樣。CER (norm) 和中日韓粵的 WER (stage_cer.words，P167b) 共用。"""
    return "".join(map(_latin_lower, text)) if LATIN_LOWER else text


def norm(text: str) -> str:
    """CER 用：轉台灣繁體、統一中文異體字 (P159)，只留文字與數字 (阿拉伯文另做 _AR_NORM)，拉丁字母不分大小寫 (P167)。"""
    return latin_lower("".join(c for c in zh_variant_norm(text).translate(_AR_NORM) if unicodedata.category(c)[0] in ("L", "N")))


def _fact_norm(text: str) -> str:
    t = to_tw(text or "").translate(_AR_NORM).lower()     # 英文事實不分大小寫；中文不受影響
    return t.replace(" ", "").replace("　", "").replace("臺", "台").replace("％", "%").replace("，", ",")


def levenshtein(a: str, b: str) -> int:
    try:
        from rapidfuzz.distance import Levenshtein
        return Levenshtein.distance(a, b)
    except Exception as _exc:
        _log.debug("scoring.py:46 略過：%s", _exc)
    if len(a) < len(b):
        a, b = b, a
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def cer(ref: str, hyp: str, lang=None) -> float:
    """lang (P162，預設 None＝照原本)：ko 先去掉參考稿「(拉丁字)」(strip_ref_paren_latin；粵語實測會唸出來，不去)。"""
    r, h = norm(strip_ref_paren_latin(ref, lang) if lang else ref), norm(hyp)
    return round(levenshtein(r, h) / max(1, len(r)), 4)


_WAN_RE = re.compile(r"(\d+(?:\.\d+)?)([万亿])")
_NUM_T2S = str.maketrans("萬億兩點", "万亿两点")     # cn2an 只認簡體數字字；其他字不影響


def _wan_to_digits(m: "re.Match") -> str:
    v = Decimal(m.group(1)) * (10 ** 4 if m.group(2) == "万" else 10 ** 8)
    return str(int(v)) if v == v.to_integral_value() else format(v, "f")


def _cn_digits(s: str) -> str:
    # cn2an 轉不了的片段 (「三十三十三十」這類) 會發 UserWarning「不符合格式的数据」並照原文留著：結果不受影響，
    # 只是每場評分、pytest 都印一堆 (12-18 P214 後 pytest warnings 35→68)。這裡不顯示這類警告，其他警告照舊。
    try:
        with warnings.catch_warnings():
            warnings.filterwarnings("ignore", message="不符合格式的数据", category=UserWarning)
            return cn2an.transform(s, "cn2an")
    except ValueError:            # cn2an 只在少數怪輸入丟 ValueError：照原文比
        return s


_EN_ONES = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
            "seventeen eighteen nineteen").split()
_EN_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}
_EN_ORD_ONES = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "seventh": 7, "eighth": 8, "ninth": 9}
# 12-10：Qwen3-ASR 英文把日期寫成序數字 (fifteenth、twenty-eighth)，原本只認到 tenth → 「15th／fifteenth」「28／twenty-eighth」被當成錯字
_EN_ORD = dict(_EN_ORD_ONES, tenth=10, eleventh=11, twelfth=12, thirteenth=13, fourteenth=14, fifteenth=15, sixteenth=16,
               seventeenth=17, eighteenth=18, nineteenth=19, twentieth=20, thirtieth=30, fortieth=40, fiftieth=50,
               sixtieth=60, seventieth=70, eightieth=80, ninetieth=90)


def en_num_norm(text: str) -> str:
    """英文 wer_num 用 (12-04，同中文 num_norm 的用意)：數字寫法統一成阿拉伯數字再比——eight／8、15th／15、
    「92 percent」／「92%」、「800 thousand dollars」／「800,000」、twenty-two／22、fifteenth／twenty-eighth (12-10)。兩邊做同一套，只算寫法、不算對錯。
    .228 en_long Whisper-Medium：WER 5.65% 裡 36/41 個錯字是這種寫法差異，統一後 0.70%。
    不是 Whisper 論文的 EnglishTextNormalizer (拼法、縮寫不統一)；中文、其他語言的字不受影響。"""
    t = unicodedata.normalize("NFKC", text or "").lower()
    t = re.sub(r"(?<=\d),(?=\d{3}\b)", "", t)                      # 800,000 → 800000
    t = re.sub(r"\b(\d+)(?:st|nd|rd|th)\b", r"\1", t)              # 15th → 15
    t = re.sub(r"\b(" + "|".join(_EN_TENS) + r")[-\s](" + "|".join(_EN_ORD_ONES) + r")\b",
               lambda m: str(_EN_TENS[m.group(1)] + _EN_ORD_ONES[m.group(2)]), t)    # twenty-eighth → 28 (12-10)
    t = re.sub(r"\b(" + "|".join(_EN_TENS) + r")[-\s](" + "|".join(_EN_ONES[1:10]) + r")\b",
               lambda m: str(_EN_TENS[m.group(1)] + _EN_ONES.index(m.group(2))), t)   # twenty-two → 22
    t = re.sub(r"\b(" + "|".join(_EN_ONES + list(_EN_TENS) + list(_EN_ORD)) + r")\b",
               lambda m: str(_EN_ONES.index(m.group(1)) if m.group(1) in _EN_ONES else _EN_TENS.get(m.group(1)) or _EN_ORD[m.group(1)]), t)
    t = re.sub(r"\b(\d+)[-\s]hundred\b", lambda m: str(int(m.group(1)) * 100), t)
    t = re.sub(r"\b(\d+)[-\s]thousand\b", lambda m: str(int(m.group(1)) * 1000), t)
    t = re.sub(r"\b(\d+)[-\s]million\b", lambda m: str(int(m.group(1)) * 1000000), t)
    t = re.sub(r"\b(\d+)[-\s]billion\b", lambda m: str(int(m.group(1)) * 1000000000), t)   # 12-14：11 billion (紀要數字稽核)
    # 「數字 %」放在數字詞、序數換成數字之後 (P200：放前面時「ten %」只變「10 %」、% 不算詞，比參考稿「ten percent」少一個詞，也不冪等)
    t = re.sub(r"(\d)\s*%", r"\1 percent", t)
    return re.sub(r"\b(\d+) dollars?\b", r"\1", t)




# 法、西、馬來文的數字詞正規化放在 code_dispatcher/num_words.py (P156：翻譯的數字保護也用同一份)
# 一律先找自己這棵樹的 code_dispatcher (12-24)：.228 的 Python 路徑尾端掛著已安裝版 /home/pi/code_dispatcher，原本「import 得到就用」，
# 在 .228 用命令列評分時拿到的是當下安裝的那一版，不是這棵樹的 (新舊版規則不同時分數就不對；裝的那版沒有新模組時直接 ImportError)。
import os as _os  # noqa: E402
import sys as _sys  # noqa: E402
_PRODUCT_DIR = _os.path.abspath(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..", "..", "code_dispatcher"))
if _os.path.isdir(_PRODUCT_DIR) and _PRODUCT_DIR not in _sys.path:
    _sys.path.insert(0, _PRODUCT_DIR)
from num_words import (_num_runs, _FR_MULT, _FR_NUM_RUN_RE, _FR_UNITS, _fr_words_to_int, es_num_norm,  # noqa: E402,F401
                       fr_num_norm, mixed_cjk_int, ms_num_norm)
from num_words_eu import de_num_norm, it_num_norm, pt_num_norm  # noqa: E402  (12-24 葡、義、德文)


# ---- 西、法文 wer_num 用 (P173)：產品的 fr／es_num_norm (num_words.py，P109／P153) 再補它漏掉的寫法。只統一寫法、不判對錯，兩邊同一套。
ESFR_WER_NORM = True      # False＝照舊直接用 fr_num_norm／es_num_norm (rescore_esfr.py 在同一個樹裡切換新舊)
_FR_REGION = {"septante": "soixante-dix", "huitante": "quatre-vingt", "octante": "quatre-vingt", "nonante": "quatre-vingt-dix"}
_FR_ORD = {"unième": "un", "deuxième": "deux", "troisième": "trois", "quatrième": "quatre", "cinquième": "cinq", "sixième": "six",
           "septième": "sept", "huitième": "huit", "neuvième": "neuf", "dixième": "dix", "onzième": "onze", "douzième": "douze",
           "treizième": "treize", "quatorzième": "quatorze", "quinzième": "quinze", "seizième": "seize", "vingtième": "vingt",
           "trentième": "trente", "quarantième": "quarante", "cinquantième": "cinquante", "soixantième": "soixante",
           "centième": "cent", "millième": "mille"}
_FR_ORD_MARK = "\ue003"      # 序數詞換成基數後留的記號 (讓「vingt-deux」不接到後面)，數字轉完拿掉


def fr_wer_norm(text: str, keep_articles: bool = False) -> str:
    """法文 wer_num 用 (P173)：fr_num_norm 加 (1) septante／huitante／octante／nonante (比、瑞，換成 soixante-dix／quatre-vingt／quatre-vingt-dix 再轉，
    septante-cinq → 75)；(2) 序數詞 deuxième／vingt-deuxième／trente et unième／premier(ère)(s) → 數字 (premier ministre、second／seconde 不動：
    有一般字的意思)；(3) 「six %」(字後面接 %) → 6 pourcent，冪等。冠詞 un／une 照 fr_num_norm 兩邊都換 1 (不換的話，一邊寫 un 一邊寫 1 會多算錯字)；
    keep_articles=True 才照產品翻譯用的規則 (冠詞、序數詞原樣；vingt et un 仍是 21)。"""
    t = unicodedata.normalize("NFKC", text or "").lower().replace("\u2019", "'")
    if keep_articles:
        return fr_num_norm(t, required=True)
    t = re.sub(r"(?<![^\W\d_])(" + "|".join(_FR_REGION) + r")(?![^\W\d_])", lambda m: _FR_REGION[m.group(1)], t)
    t = re.sub(r"(?<![^\W\d_])([^\W\d_]+ièmes?)(?![^\W\d_])",
               lambda m: _FR_ORD[m.group(1).rstrip("s") if m.group(1).endswith("s") else m.group(1)] + _FR_ORD_MARK
               if (m.group(1).rstrip("s") if m.group(1).endswith("s") else m.group(1)) in _FR_ORD else m.group(1), t)
    t = re.sub(r"(?<![^\W\d_])premi(?:er|ère|ers|ères)(?![^\W\d_])(?!\s+ministres?\b)", "1", t)
    t = re.sub(r"\b(\d+)ere\b", r"\1", t)
    t = fr_num_norm(t).replace(_FR_ORD_MARK, "")
    t = re.sub(r"(?<=\d)\s*%", " pourcent", t)
    return re.sub(r" {2,}", " ", t).strip()


def es_wer_norm(text: str, keep_articles: bool = False) -> str:
    """西文 wer_num 用 (P173)：es_num_norm 加不換行空白、窄不換行空白、細空白的千分位 (800 000 → 800000)；一般空白不當千分位 (P153 的決定)。
    其他 (veintidós、treinta y dos、doscientas、primero／1.º、por ciento) es_num_norm 本來就有。冠詞 uno／un／una 照產品兩邊都換 1；
    keep_articles=True 才照產品翻譯用的規則 (冠詞、序數詞原樣)。"""
    t = re.sub(r"(?<=\d)[\u00a0\u202f\u2009](?=\d{3}\b)", "", text or "")
    return es_num_norm(t, required=keep_articles)


# ---- 阿拉伯文 (先做 _AR_NORM：hamza 的 alef 都算 ا、ى 算 ي、東阿拉伯數字算阿拉伯數字；母音符號拿掉)
_AR_HARAKAT_RE = re.compile(r"[ً-ْٰـ]")
_AR_PERSIAN_DIGITS = str.maketrans({chr(0x06F0 + i): str(i) for i in range(10)})


def _ar_forms(word: str) -> list:
    """詞尾 ة 也接受寫成 ه (ASR 常見)。"""
    return [word, word[:-1] + "ه"] if word.endswith("ة") else [word]


_AR_WORDS: dict = {}
for _w, _k, _v in ([(w, "u", v) for v, ws in ((1, "واحد واحدة"), (2, "اثنان اثنين اثنتان اثنتين"), (3, "ثلاثة ثلاث"),
                                                (4, "اربعة اربع"), (5, "خمسة خمس"), (6, "ستة ست"), (7, "سبعة سبع"),
                                                (8, "ثمانية ثماني ثمان"), (9, "تسعة تسع")) for w in ws.split()]
                   + [(w, "ten", 10) for w in ("عشرة", "عشر")]
                   + [(w, "ahad", 11) for w in ("احد", "احدى")] + [(w, "ithna", 12) for w in ("اثنا", "اثني", "اثنتا", "اثنتي")]
                   + [(w, "tens", v * 10) for v, ws in ((2, "عشرون عشرين"), (3, "ثلاثون ثلاثين"), (4, "اربعون اربعين"),
                                                         (5, "خمسون خمسين"), (6, "ستون ستين"), (7, "سبعون سبعين"),
                                                         (8, "ثمانون ثمانين"), (9, "تسعون تسعين")) for w in ws.split()]
                   + [(w, "h", 100) for w in ("مئة", "مائة")] + [(w, "h", 200) for w in ("مئتان", "مئتين", "مئتا", "مئتي", "مائتان", "مائتين", "مائتا", "مائتي")]
                   + [(p + m, "h", v * 100) for v, ps in ((3, "ثلاث"), (4, "اربع"), (5, "خمس"), (6, "ست"), (7, "سبع"),
                                                          (8, "ثمان ثماني"), (9, "تسع")) for p in ps.split() for m in ("مئة", "مائة")]
                   + [("الف", "th", 1000), ("الفا", "th", 1000), ("الاف", "th", 1000), ("الفان", "th2", 2000), ("الفين", "th2", 2000),
                      ("مليون", "mill", 10 ** 6), ("مليونا", "mill", 10 ** 6), ("ملايين", "mill", 10 ** 6), ("مليونان", "mill2", 2 * 10 ** 6),
                      ("مليونين", "mill2", 2 * 10 ** 6)]):
    for _f in _ar_forms(_w):
        _AR_WORDS[_f] = (_k, _v)
        _AR_WORDS[_f.translate(_AR_NORM)] = (_k, _v)   # 12-18 P217 F1：文字先做 ى→ي，「إحدى」要用「احدي」查得到


def _ar_lex(w: str):
    if w in _AR_WORDS:
        return _AR_WORDS[w] + (False,)
    if w.startswith("و") and w[1:] in _AR_WORDS:
        return _AR_WORDS[w[1:]] + (True,)                        # و＋數字詞：「وعشرون」
    if w == "و":
        return ("and", 0, False)
    return None


def _ar_parse(toks: list) -> list:
    # 「و」單獨一個詞時併到下一個詞 (「خمسة و عشرون」)；「احد／اثنا」＋「عشر」併成 11、12，「ثلاثة عشر」併成 13
    merged: list = []
    conj_next = False
    for kind, v, conj in toks:
        if kind == "and":
            if conj_next:
                merged.append(("word", "و", False))
            conj_next = True
            continue
        merged.append((kind, v, conj or conj_next))
        conj_next = False
    if conj_next:
        merged.append(("word", "و", False))
    toks2: list = []
    i = 0
    while i < len(merged):
        kind, v, conj = merged[i]
        nxt = merged[i + 1] if i + 1 < len(merged) else None
        if kind in ("u", "ahad", "ithna") and nxt is not None and nxt[0] == "ten" and not nxt[2] and (kind != "u" or v <= 9):
            if kind == "u" and v == 1 and not conj and toks2:
                conj = True          # 「وأحد عشر」做完 alef 正規化變成「واحد عشر」：前面有數字時是「و＋احد عشر」(和十一)
            toks2.append(("teen", 10 + (v if kind == "u" else v - 10), conj))
            i += 2
            continue
        if kind == "ahad" and nxt is not None and nxt[0] == "tens" and nxt[2]:
            toks2.append(("u", 1, conj))      # 「أحد／إحدى وعشرون」＝21 (12-18 P217：原本「احد」單獨當成字，變「احد و20」)
            i += 1
            continue
        if kind in ("ahad", "ithna"):
            toks2.append(("word", {11: "احد", 12: "اثنا"}[v], conj))   # 單獨的「احد」不是數字 (星期日、某人)
            i += 1
            continue
        toks2.append((kind if kind != "ten" else "u", v, conj))
        i += 1

    out: list = []
    st: dict = {}

    def val() -> int:
        return st["mill"] + st["th"] + st["h"] + st["t"] + st["u"]

    def after_big() -> bool:            # 剛接過百位或倍數詞，後面要用「و」接
        return st["any"] and not st["uset"] and not st["tset"]

    def can(kind: str, v: int, conj: bool) -> bool:
        if not st:
            return True
        if kind == "u" or kind == "teen":
            return conj and after_big()
        if kind == "tens":
            return (conj and st["uset"] and not st["teen"] and not st["tset"]) or (conj and after_big())
        if kind == "h":
            if not conj and v == 100 and st["uset"] and 3 <= st["u"] <= 9 and not st["tset"] and not st["hset"]:
                return True                                          # 「ثلاث مئة」分開寫
            return conj and after_big() and not st["hset"]
        if kind in ("th", "th2"):
            return not conj and not st["thset"] and not st["millset2"] and (kind == "th" or not (st["uset"] or st["tset"] or st["hset"]))
        if kind in ("mill", "mill2"):
            return not conj and not st["millset"] and (kind == "mill" or not (st["uset"] or st["tset"] or st["hset"] or st["thset"]))
        return False

    def take(kind: str, v: int) -> None:
        st["any"] = True
        if kind == "u":
            st["u"], st["uset"] = v, True
        elif kind == "teen":
            st["u"], st["uset"], st["teen"] = v, True, True
        elif kind == "tens":
            st["t"], st["tset"] = v, True
        elif kind == "h":
            if st["uset"] and not st["hset"] and v == 100 and not st["tset"] and st["u"] >= 3:
                st["h"], st["u"], st["uset"] = st["u"] * 100, 0, False
            else:
                st["h"] = v
            st["hset"] = True
        elif kind in ("th", "th2"):
            g = st["h"] + st["t"] + st["u"]
            st["th"] = v if kind == "th2" else (g or 1) * 1000
            st["thset"] = True
            st.update(h=0, t=0, u=0, hset=False, tset=False, uset=False, teen=False)
        else:
            g = st["th"] + st["h"] + st["t"] + st["u"]
            st["mill"] = v if kind == "mill2" else (g or 1) * 10 ** 6
            st["millset"] = True
            st.update(th=0, thset=False, h=0, t=0, u=0, hset=False, tset=False, uset=False, teen=False)

    def flush() -> None:
        nonlocal st
        if st:
            out.append(("و" if st["conj"] else "") + str(val()))
        st = {}

    for kind, v, conj in toks2:
        if kind == "word":
            flush()
            out.append(("و" if conj else "") + v)
            continue
        carry = None
        if st and not can(kind, v, conj):
            if kind in ("th", "mill") and not conj and (st["hset"] or st["tset"] or st["uset"]):
                # 「ألف ثلاثة آلاف」：倍數詞接不上時，前面這一組帶到新的數 → 1000 3000
                carry = {k: st[k] for k in ("h", "t", "u", "hset", "tset", "uset", "teen")}
                st.update(h=0, t=0, u=0)
                if val():
                    out.append(("و" if st["conj"] else "") + str(val()))
                st = {}
            else:
                flush()
        if not st:
            st = dict(mill=0, th=0, h=0, t=0, u=0, hset=False, tset=False, uset=False, teen=False, thset=False,
                      millset=False, millset2=False, any=False, conj=conj)
            if carry:
                st.update(carry, any=True, conj=False)
        take(kind, v)
    flush()
    return out


# 12-18 P217 F4／F5：不帶冠詞的「في مئة／بمئة」常是「在一百天／用一百元」，只在前面是數字時才算百分比
# (_AR_PERCENT_AFTER_NUM_RE，數字詞換完後再比一次)；口語「مية」在 lang 路徑會先變「ميه」，兩種都列。
_AR_PERCENT_RE = re.compile(r"(?:\bفي\s+|\bب)ال(?:مئة|مائة|مئه|مائه|مية|ميه)\b|(?<=\d)\s*%")
_AR_PERCENT_AFTER_NUM_RE = re.compile(r"(?<=\d)\s*(?:\bفي\s+(?:مئة|مائة|مئه|مائه|مية|ميه|100)\b|\bب(?:مئة|مائة|مئه|مائه|مية|ميه)\b)")
_AR_BI_HUNDRED_RE = re.compile(r"\bب(?=(?:مئة|مائة|مئه|مائه)\b)")     # 「بمئة دولار」→「ب مئة」，後面的數字詞才換得到
_AR_MULT_RE = re.compile(r"(?<![\w.])(\d+)(?:\.(\d+))?\s+(الف|الاف|مليون|ملايين|مليار|مليارات)(?!\w)")
_AR_MULT = {"الف": 1000, "الاف": 1000, "مليون": 10 ** 6, "ملايين": 10 ** 6, "مليار": 10 ** 9, "مليارات": 10 ** 9}   # 12-14 加 مليار (十億)


def ar_num_norm(text: str) -> str:
    """阿拉伯文 wer_num 用 (P153)：數字寫法統一成阿拉伯數字——٠～٩ (和 ۰～۹)／0～9、واحد…عشرة、أحد عشر／11、ثلاثة عشر／13、
    عشرون (عشرين)…تسعون、خمسة وعشرون (و 可以分開寫)／25、مئة (مائة)、مئتان、ثلاثمئة (ثلاث مئة)、ألف、ألفان、ثلاثة آلاف／3000、
    ألف وخمسمئة／1500、مليون；「٬」千分位、「٫」小數點；「6%」「٦٪」「ستة بالمئة」「في المئة」／6 بالمئة。
    先做 _AR_NORM (hamza 的 alef 都算 ا、ى 算 ي) 並拿掉母音符號，和 CER 的 norm 一樣。兩邊做同一套，只算寫法。"""
    t = unicodedata.normalize("NFKC", text or "")
    t = _AR_HARAKAT_RE.sub("", t).translate(_AR_NORM).translate(_AR_PERSIAN_DIGITS).lower()
    t = t.replace("٪", "%").replace("٫", ".")
    t = re.sub(r"(?<=\d)[٬,](?=\d{3}\b)", "", t)
    t = _AR_PERCENT_RE.sub(" بالمئة", t)
    t = _AR_PERCENT_AFTER_NUM_RE.sub(" بالمئة", t)       # 「6 في مئة」(阿拉伯數字＋不帶冠詞)
    t = _AR_BI_HUNDRED_RE.sub("ب ", t)
    t = _AR_MULT_RE.sub(lambda m: str(int(Decimal(m.group(1) + "." + (m.group(2) or "0")) * _AR_MULT[m.group(3)])), t)
    t = _num_runs(t, _ar_lex, _ar_parse)
    t = _AR_PERCENT_AFTER_NUM_RE.sub(" بالمئة", t)       # 「ستة في مئة」：數字詞換成 6 之後才看得出前面是數字
    return re.sub(r"(?<=\d)\s*%", " بالمئة", t)


# ---- 阿拉伯文書寫變體 (P154)：只統一寫法，不算辨識錯。逐條的理由與風險見 mac_reports/P154-localnote-ar-text-norm.md。
_AR_TASHKEEL_RE = re.compile(r"[\u0610-\u061a\u064b-\u065f\u0670\u06d6-\u06dc\u06df-\u06e8\u06ea-\u06ed]")   # 母音符號、Quran 標記
_AR_INVISIBLE_RE = re.compile(r"[\u200b-\u200f\u061c\u202a-\u202e\u2066-\u2069\ufeff]")   # RLM／LRM／ALM、ZWJ／ZWNJ、方向控制
_AR_PUNCT_RE = re.compile(r"[\u060c\u061b\u061f\u06d4]")                       # ، ؛ ؟ ۔ → 分隔
_AR_LETTERS = str.maketrans({"\u0640": None,                                        # tatweel
                             "أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا",                 # alef 變體
                             "ى": "ي",                                               # alef maqsura → yeh
                             "\u06cc": "ي", "\u06a9": "ك"})                         # 波斯字形 ی ک
_AR_TAA = str.maketrans({"ة": "ه"})
_AR_HAMZA = str.maketrans({"ؤ": "و", "ئ": "ي"})


def ar_text_norm(text: str, taa_marbuta: bool = True, hamza: bool = False) -> str:
    """阿拉伯文評分用的書寫變體統一 (P154)：NFKC (呈現形式、lam-alef 連字) → 拿掉看不見的格式字元、tashkeel、tatweel →
    alef 變體 أ إ آ ٱ → ا、ى → ي、波斯字形 ی ک → ي ك → (taa_marbuta) ة → ه → (hamza) ؤ → و、ئ → ي → 阿拉伯標點 ، ؛ ؟ ۔ 換成空白。
    taa_marbuta 預設開 (ASR 評分常見，但會把少數字合併，例 مدرسة 學校／مدرسه 他的老師)；hamza 預設關 (會合併 سئل 被問／سيل 洪水)。
    其他文字只轉小寫。兩邊做同一套，只算寫法。"""
    t = unicodedata.normalize("NFKC", text or "")
    t = _AR_INVISIBLE_RE.sub("", t)
    t = _AR_TASHKEEL_RE.sub("", t).translate(_AR_LETTERS)
    if taa_marbuta:
        t = t.translate(_AR_TAA)
    if hamza:
        t = t.translate(_AR_HAMZA)
    t = _AR_PUNCT_RE.sub(" ", t).lower()
    return re.sub(r"[ \t]{2,}", " ", t).strip()


# 序數十幾／幾十幾 (P182)：「الخامس عشر」(15 號)、「الثامن والعشرين」(28 號)。原本只有 عشر 被換成 10 →「الخامس 10」(值錯，也對不上參考稿的「15」)。
_AR_ORD_UNITS = {"حادي": 1, "ثاني": 2, "ثالث": 3, "رابع": 4, "خامس": 5, "سادس": 6, "سابع": 7, "ثامن": 8, "تاسع": 9}
_AR_ORD_RE = "|".join(_AR_ORD_UNITS)
_AR_ORD_TEEN = re.compile(r"(?<![^\W\d_])ال(" + _AR_ORD_RE + r")ه?\s+عشر(?:ه)?(?![^\W\d_])")
_AR_ORD_TENS = re.compile(r"(?<![^\W\d_])ال(" + _AR_ORD_RE + r")ه?\s+و\s*ال(عشرين|ثلاثين)(?![^\W\d_])")


# 日期 (P182c，12-14)：「الثاني من سبتمبر」(9 月 2 號) 對參考稿「2 سبتمبر」原本算錯 2 個詞 (.228 ar_short 70 場有 56 場)。
# 序數 1–10 後面 (可隔「من」) 接月份 → 數字；數字和月份中間的「من」拿掉。月份是 ar_text_norm 之後的寫法 (أ → ا)。
_AR_MONTHS = r"(يناير|فبراير|مارس|ابريل|مايو|يونيو|يوليو|اغسطس|سبتمبر|اكتوبر|نوفمبر|ديسمبر)"
_AR_ORD_DAY = {"اول": 1, **{k: v for k, v in _AR_ORD_UNITS.items() if k != "حادي"}, "عاشر": 10}
_AR_ORD_DATE = re.compile(r"(?<![^\W\d_])ال(" + "|".join(_AR_ORD_DAY) + r")\s+(?:من\s+)?" + _AR_MONTHS + r"(?![^\W\d_])")
_AR_NUM_MIN_MONTH = re.compile(r"(?<![^\W_])(\d{1,2})\s+من\s+" + _AR_MONTHS + r"(?![^\W\d_])")


def _ar_ordinal_num(t1: str) -> str:
    """t1＝ar_text_norm 之後 (ة 已是 ه)：序數＋عشر(ة) → 11–19；序數＋و＋ال(عشرين／ثلاثين) → 21–29、31–39；
    日期「序數 1–10 (من) 月份」→「數字 月份」、「數字 من 月份」→「數字 月份」(P182c)。其他單獨的序數不動 (الطابق الثاني＝二樓)。"""
    t = _AR_ORD_TEEN.sub(lambda m: str(10 + _AR_ORD_UNITS[m.group(1)]), t1)
    t = _AR_ORD_TENS.sub(lambda m: str((2 if m.group(2) == "عشرين" else 3) * 10 + _AR_ORD_UNITS[m.group(1)]), t)
    t = _AR_ORD_DATE.sub(lambda m: f"{_AR_ORD_DAY[m.group(1)]} {m.group(2)}", t)
    return _AR_NUM_MIN_MONTH.sub(lambda m: m.group(1) + " " + m.group(2), t)


def ar_wer_norm(text: str) -> str:
    """阿拉伯文 wer_num 用：書寫變體統一 (ar_text_norm，P154；ة → ه 開、hamza 座關) → 數字寫法統一 (ar_num_norm，P153) →
    再統一一次。前面那次：看不見的字元夾在數字和「%」之間 (「0\u200f%」) 時 ar_num_norm 認不出百分比 (hypothesis 冪等抓到)；
    後面那次：ar_num_norm 補上的「بالمئة」要再換成 ه。"""
    return ar_text_norm(ar_num_norm(_ar_ordinal_num(ar_text_norm(text))))


# ---- 韓文 (P162)：評分用，和 num_words.ko_num_norm (翻譯的數字保護用) 是兩份，這份比較嚴格。
# 韓文的漢字詞數字都是常用字的同形詞 (이＝這、삼＝人蔘、일＝工作、천＝布)，所以一律要「後面接量詞、量詞後面是詞尾或助詞」才換；拿不準就不換。
_KO_D = {c: i for i, c in enumerate("영일이삼사오육칠팔구")}
_KO_D.update({"공": 0, "륙": 6})
_KO_SMALL = {"십": 10, "백": 100, "천": 1000}
_KO_BIG = {"만": 10 ** 4, "억": 10 ** 8, "조": 10 ** 12}
_KO_SINO_RUN = re.compile(r"[일이삼사오육륙칠팔구십백천만억조]+(?: [일이삼사오육륙칠팔구십백천만억조]+)*")
# 詞尾：後面不是諺文，或是接了助詞再到詞尾
_KO_END = (r"(?=(?:에서|에게|에는|에도|에만|에|의|을|를|이나|이며|이고|이다|입니다|이었[가-힣]*|였[가-힣]*|이에요|예요|이라고|이라는|이라|인데|"
           r"이|가|은|는|과|와|으로|로|까지|부터|도|만|마다|씩|쯤|가량|정도|간|짜리|보다|당|들|동안|전|후|뒤|내){0,3}(?![가-힣]))")
_KO_PCT = r"(?:퍼센트|프로|%)"
_KO_SINO_UNIT = re.compile(r"(?:여)?\s?(?:명|개월|개|대|원|년대|년생|년경|년|분기|분|초|번째|번|회|" + _KO_PCT + r"|층|살|주년|주|권|장|건|마리|곳|배|달러|유로|엔|위안|세기|세|도|점|위|"
                           r"호실|호|인|석|킬로미터|킬로그램|킬로|미터|센티미터|밀리미터|그램|톤|리터|시간|쪽|페이지|차례|차|팀|평|일)" + _KO_END)
_KO_AFTER = r"\s?(?:전|후|뒤|동안|간|만에|이내|차)" + _KO_END
# 單獨一個漢字詞 (이、삼、일、천…)：只認不會和同形詞混淆的量詞
_KO_ONE_UNIT = {
    "일": r"\s?(?:년|분|층|개월|" + _KO_PCT + ")",
    "이": r"(?:\s?(?:개월|" + _KO_PCT + r")|층|\s?년(?=" + _KO_AFTER + "))",                       # 이 분、이 건、이 층 (這位、這件、這層) 不換
    "십": r"(?:여?\s?(?:년|명|개월|개|회|층|번|초|원|" + _KO_PCT + r")|\s?분(?=" + _KO_AFTER + "))",         # 십분 (充分) 不換
    "백": r"여?\s?(?:년|명|원|개|대|번|회|미터|달러|" + _KO_PCT + ")",
    "천": r"여?\s?(?:년|명|원|달러)",                                                              # 천 장、천 미터 (布) 不換
    "만": r"\s(?:원|명|달러)",
}
for _c in "삼사오육륙칠팔구":
    _KO_ONE_UNIT[_c] = (r"(?:\s?(?:년|개월|층|" + _KO_PCT + r")|\s분|\s?(?:주|일)(?=" + _KO_AFTER + ")"
                        + ("" if _c in "사육륙" else r"|\s?회") + ("" if _c == "사" else r"|\s?번") + ")")
_KO_ONE_UNIT = {c: re.compile(u + _KO_END) for c, u in _KO_ONE_UNIT.items()}
_KO_MONTH = re.compile(r"(십일|십이|[일이삼사오육유칠팔구시])월(?=\s?([일이삼사오육칠팔구십]+\s?일|\d{1,2}\s?일)" + _KO_END + r"|()" + _KO_END + ")")
_KO_MONTHS = {"일": 1, "이": 2, "삼": 3, "사": 4, "오": 5, "육": 6, "유": 6, "칠": 7, "팔": 8, "구": 9, "시": 10, "십일": 11, "십이": 12}
_KO_DAY = re.compile(r"([일이삼사오육칠팔구십]+?)\s?일" + _KO_END)
_KO_YEAR_DIGITS = re.compile(r"([일이][영공일이삼사오육칠팔구]{3})\s?년" + _KO_END)
_KO_DECIMAL = re.compile(r"([영공일이삼사오육칠팔구십백]+)\s?점\s?([영공일이삼사오육칠팔구]+)(?=\s?(?:" + _KO_PCT + r"|배|도|킬로|미터|점)" + _KO_END + ")")
_KO_FRACTION = re.compile(r"([삼사오육칠팔구십백천만]+)\s?분의\s?([일이삼사오육칠팔구십백]+)" + _KO_END)
_KO_N_TENS = {"열": 10, "스물": 20, "스무": 20, "서른": 30, "마흔": 40, "쉰": 50, "예순": 60, "일흔": 70, "여든": 80, "아흔": 90}
_KO_N_ONES = {"한": 1, "두": 2, "세": 3, "네": 4, "다섯": 5, "여섯": 6, "일곱": 7, "여덟": 8, "아홉": 9}
_KO_NATIVE = re.compile("(" + "|".join(_KO_N_TENS) + ")?(" + "|".join(_KO_N_ONES) + r")?(\s?)(명|개월|개|시간|시|번째|번|살|장|대|권|마리|잔|곳|가지|달|군데|건|배|"
                        r"분|차례|병|그루|켤레|송이|통|줄|팀|자리)" + _KO_END)
# 固有詞裡和別的詞同形的：(數詞, 有沒有空格) → 可以接的量詞；沒列的數詞不限
_KO_N_LIMIT = {("한", True): "명 개 시간 시 대 권 살 마리 잔 달", ("한", False): "명 시간",
               ("두", False): "명 개 시간 시 번째 번 달 가지", ("세", False): "명 개 시간 시 번째 번 가지", ("네", False): "명 개 시간 시 번째 번",
               ("네", True): "명 개 시간 시 번째 번 살 장 대 권 마리 잔 곳 가지 달 군데 건 배 분 병", ("열", False): "명 개 시간 시 번째 번 살 마리"}
_KO_DIGIT_SCALE = re.compile(r"(?<![\d.,가-힣])\d[\d,]*(?:\.\d+)?[십백천]?[만억조]?(?:\s?\d[\d,]*[십백천]?[만억조]?)*(?=여?\s?(?:명|개|대|원|년|달러|유로|엔|위안|톤|번|건|장|권|배)"
                             + _KO_END + "|" + _KO_END + ")")
_KO_MIXED = re.compile(r"(?<![\d.,가-힣])([1-9])([천만])(?=\s?[일이삼사오육칠팔구]?[천백십])")
_KO_DIGIT_HANGUL = "영일이삼사오육칠팔구"
_KO_JOINED = re.compile(r"\d\s?(?:년|월|시|시간|분)$")      # 「이천이십육년삼월십오일」：前面剛換成數字的日期、時間，可以直接接下去


def _ko_group(s: str):
    """「천이백삼십사」→ 1234；寫法不合 (천 백 십 要由大到小、兩個數字連著) 回 None。"""
    total, d, last = 0, None, 10 ** 4
    for c in s:
        if c in _KO_D:
            if d is not None or not _KO_D[c]:
                return None
            d = _KO_D[c]
        else:
            u = _KO_SMALL.get(c)
            if u is None or u >= last:
                return None
            total, d, last = total + (1 if d is None else d) * u, None, u
    return total + (d or 0)


def _ko_sino_int(s: str):
    """「일억 이천만」→ 120000000；不合數字寫法回 None。"""
    s = s.replace(" ", "")
    total, rest, last = 0, "", 10 ** 16
    for c in s:
        if c not in _KO_BIG:
            rest += c
            continue
        g = _ko_group(rest) if rest else 1
        if g is None or _KO_BIG[c] >= last:
            return None
        total, rest, last = total + g * _KO_BIG[c], "", _KO_BIG[c]
    g = _ko_group(rest)
    return None if g is None or not s else total + g


def _ko_sino_at(t: str, i: int):
    """t[i:] 是漢字詞數字＋量詞 → (數值, 數字的結尾)；不是回 None。"""
    m = _KO_SINO_RUN.match(t, i)
    if not m:
        return None
    run = m.group(0)
    for n in range(len(run), 0, -1):
        s = run[:n]
        if s[-1] == " ":
            continue
        chunks = s.split(" ")
        # 中間的空格：前一塊要以 만／억／조 結尾，或是兩個字以上、以 천／백 結尾 (「이 삼십 명」的 이 是「這」)；「오 조 원」也可以
        # P162b：單獨的 천／백 (也是「布」「包」) 後面是 ○백／○십 可以接 (천 구백구십 년)，條件在下面的 alone；「천구백 구십 구년」的 구십＋구 也可以
        if any(not (c[-1] in "만억조" or (len(c) > 1 and c[-1] in "천백") or (c in "삼사오육칠팔구" and d in "만억조")
                    or (c in "천백" and re.search("[백십]", d)) or (len(c) > 1 and c[-1] == "십" and d in "삼사오육칠팔구" and re.match("[일이삼사오육칠팔구]?[천백]", s)))
               for c, d in zip(chunks, chunks[1:])):
            continue
        alone = len(chunks) > 1 and chunks[0] in "천백"
        if alone and re.search(r"(?:^|[^가-힣])(?:이|그|저|몇|수)\s$", t[:i]):          # 이 천 (這塊布)、몇 천 (幾千)
            continue
        v = _ko_sino_int(s)
        if v is None:
            continue
        end = i + n
        if len(s) == 1:
            u = _KO_ONE_UNIT.get(s)
            if s in "십백천만" and re.search(r"(?:몇|수|이)\s$", t[:i]):           # 몇 천 명、수 백 명 (數不定)；이 백 명 (這一百名／兩百名)
                return None
            return (v, end) if u and u.match(t, end) else None
        u = _KO_SINO_UNIT.match(t, end)
        if not u:
            # 「이십일」：21 或 20 日分不出來 → 整串已經是數字時，不再拆最後的「일」
            if s[-1] == "일":
                return None
            # P162b：後面沒有量詞，但有兩個以上位數詞的 (천오백、만이천) 不會是別的詞。이／만 結尾可能是助詞：이 留給下一輪拆，만 不換
            if len(s) >= 3 and sum(c in "십백천만억조" for c in s) >= 2 and not alone and v >= 1000 and re.match(_KO_END, t[end:]):
                if s[-1] == "만":
                    return None
                if s[-1] != "이":
                    return v, end
            continue
        unit = u.group(0).strip()
        if alone and unit in ("장", "개", "건", "미터", "센티미터"):       # 천 이백 장 (布、包也用這些量詞)
            continue
        if len(s) == 2 and s[0] in "백천만" and s[1] in "일이":            # 백일 장 (作文比賽)、천이 (布＋助詞)、만일 (如果)
            return None
        if s[-1] == "조" and len(s) == 2 and (s == "구조" or unit not in ("원", "달러")):      # 구조 (救援)、백조 (天鵝)、이조 (李朝)
            return None
        if (s == "이만" and unit in ("일", "번", "분")) or (s == "오만" and unit == "가지"):
            return None
        return v, end
    return None


def ko_num_norm(text: str) -> str:
    """韓文 cer_num／wer_num 用 (P162)：數字寫法統一成阿拉伯數字——漢字詞 (삼십이 명／32명、이천이십육 년／2026년、3만 5천／35000)、
    固有詞 (서른두 명／32명、세 시／3시)、日期 (삼월 십오일／3월 15일)、百分比 (육 퍼센트、6프로／6%)、小數 (삼 점 오／3.5，統一成 3점5，
    否則 norm 拿掉小數點後 3.5 和 35 相同)、分數 (삼분의 일)。兩邊做同一套，只算寫法、不算對錯。
    同形詞 (이＝這、삼＝人蔘、일＝工作、천＝布、세대＝世代、열대＝熱帶…) 不換：沒有量詞的不換；單字的只認不會混淆的量詞 (「이 분」「천 장」照原文比)。"""
    t = unicodedata.normalize("NFKC", text or "")
    t = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", t)

    def mixed(m: "re.Match") -> str:                 # P162b：「1천 구백구십년」「3만 오천 원」→ 先換成全韓文，確定整串是數字＋量詞才換
        rest = t[m.end():]
        w = _KO_DIGIT_HANGUL[int(m.group(1))] + m.group(2) + rest
        r = _ko_sino_at(w, 0)
        return w[:len(w) - len(rest)] if r and r[1] > len(w) - len(rest) else m.group(0)

    def scale(m: "re.Match") -> str:
        run = m.group(0)
        if not re.search(r"[십백천만억조]", run) or re.fullmatch(r"\d{1,2}조", run) and not re.match(r"\s?(?:원|달러)", t[m.end():]):
            return run                                                            # 3조 (第 3 組)
        v = mixed_cjk_int("".join(_KO_SCALE_CJK.get(c, c) for c in run))
        return run if v is None else str(v)
    t = _KO_MIXED.sub(mixed, t)
    t = _KO_DIGIT_SCALE.sub(scale, t)
    t = re.sub(r"(?<![\d.])(\d+)\.(\d+)(?![\d.])", r"\1점\2", t)

    out, i = "", 0
    while i < len(t):
        c = t[i]
        if (c not in _KO_START or (out and "가" <= out[-1] <= "힣" and not _KO_JOINED.search(out)) or (out and out[-1].isdigit())):
            out += c
            i += 1
            continue
        m = _KO_DAY.match(t, i) if re.search(r"\d월\s?$", out) else None
        v = _ko_sino_int(m.group(1)) if m else None
        if v and v <= 31:
            out, i = out + str(v), m.end(1)
            continue
        m = _KO_MONTH.match(t, i)
        # 이월 (結轉)、일월 單獨出現不換：後面要有日，或前面剛是「N년」
        if m and (m.group(2) or m.group(1) not in "일이" or re.search(r"\d\s?년\s?$", out)):
            out, i = out + str(_KO_MONTHS[m.group(1)]), m.end(1)
            continue
        m = _KO_YEAR_DIGITS.match(t, i)
        if m and re.search("[영공]", m.group(1)):
            out, i = out + "".join(str(_KO_D[x]) for x in m.group(1)), m.end(1)
            continue
        m = _KO_DECIMAL.match(t, i)
        if m:
            v = 0 if m.group(1) in ("영", "공") else _ko_sino_int(m.group(1))
            if v is not None:
                out, i = out + f"{v}점" + "".join(str(_KO_D[x]) for x in m.group(2)), m.end(2)
                continue
        m = _KO_FRACTION.match(t, i)
        if m:
            a, b = _ko_sino_int(m.group(1)), _ko_sino_int(m.group(2))
            if a and b:
                out, i = out + f"{a}분의 {b}", m.end(2)
                continue
        r = _ko_sino_at(t, i)
        if r:
            out, i = out + str(r[0]), r[1]
            continue
        m = _KO_NATIVE.match(t, i)
        if m and (m.group(1) or m.group(2)):
            num = (m.group(1) or "") + (m.group(2) or "")
            ok = _KO_N_LIMIT.get((num, bool(m.group(3))))
            if ok is None or m.group(4) in ok.split():
                out += str(_KO_N_TENS.get(m.group(1) or "", 0) + _KO_N_ONES.get(m.group(2) or "", 0))
                i = m.start(3)
                continue
        out += c
        i += 1
    return re.sub(r"(?<=\d)\s?(?:%|퍼센트|프로" + _KO_END + ")", "퍼센트", out)


_KO_SCALE_CJK = {"십": "十", "백": "百", "천": "千", "만": "万", "억": "億", "조": "兆"}
_KO_START = set("".join(_KO_D) + "십백천만억유시") | {w[0] for w in list(_KO_N_TENS) + list(_KO_N_ONES)}


# 參考稿括號裡的拉丁字 (P162)：FLEURS 這類參考稿會寫「블루투스(Bluetooth)」，括號裡是原文標註、沒有唸出來
_PAREN_RE = re.compile(r"[(（]([^()（）]*)[)）]")
# 只對韓文 (12-11 .228 量過)：FLEURS 粵語的朗讀者會唸出括號裡的英文名 (Qwen／Whisper 照寫「MitchellGourley」)，去掉參考稿的會變成多插字
# (Qwen3-ASR-0.6B 5.29 → 7.10%、1.7B 4.63 → 6.36%、Whisper 14.12 → 15.90%)；日文、中文還沒有帶括號的測資，先不去
_PAREN_LANGS = ("ko",)


def _latin_only(s: str) -> bool:
    letters = [c for c in s if c.isalpha()]
    return bool(letters) and all("LATIN" in unicodedata.name(c, "") for c in letters)


def strip_ref_paren_latin(ref: str, lang) -> str:
    """CER 之前去掉參考稿「(拉丁字)」(連括號；可以帶數字和空白)。只對 ko (_PAREN_LANGS)；括號裡有別的文字、沒有拉丁字的不動。"""
    ref = ref or ""
    if (lang or "").lower() not in _PAREN_LANGS:
        return ref
    while True:
        new = _PAREN_RE.sub(lambda m: "" if _latin_only(m.group(1)) else m.group(0), ref)
        new = re.sub(r"[(（]\s*[)）]", "", new) if new != ref else new      # 外層剩下的空括號
        if new == ref:
            return ref
        ref = new


# ---- 日文 (P164)：評分用。和 num_words.ja_num_norm (翻譯的數字保護用，凡國字數字都換) 是兩份，這份只換後面接助數詞的。
_JA_RUN = re.compile(r"(?:[0-9〇零一二三四五六七八九十百千万億兆]|(?<=\d),(?=\d{3}(?!\d))|(?<=\d)\.(?=\d))+")
_JA_UNIT = re.compile(r"人|名|台|個|件|回|円|日|月|年|週|時|分|秒|割|倍|社|本|枚|階|歳|点|位|度|号|軒|冊|杯|匹|頭|番|部|つ|パーセント|%|ドル|ユーロ|元|メートル|キロ|グラム|トン|ページ|"
                      r"[ヶケカか箇](?:月|所|国|年)")
_JA_ONE_UNIT = re.compile(r"人|名|台|個|件|回|日|月|年|週|時(?=間|半|から|まで|頃|ごろ|過ぎ)|分(?=間|後|前)|秒|階|歳|位|つ目|番目|パーセント|%|ドル|メートル|キロ|トン|ページ|[ヶケカか箇](?:月|所|国|年)")
# 數字開頭、但不是在數的詞 (成語、地名、姓)
_JA_IDIOM = re.compile(r"[一二三]人(?:前|称|者|[一ひ])|一人(?:息子|娘|暮らし|ぼっち|旅|芝居)|二人三脚|十人十色|百人一首|[一二三四五六七八九十]日(?:市|町)|[三二]日(?:月|酔|坊主|天下)|一日(?:中|千)|"
                       r"一年(?:中|草)|一[位個]体|千日手|六本木|二階堂|二度と|二枚目俳|[二三]枚目(?!の)|五分五分|九分九厘|[七八]分(?:目|咲)|七五三|二本松|五月[雨晴]|万年|万歳|千本桜|三時のおやつ|八百万の")
_JA_KANA_TSU = {"ひとつ": 1, "ふたつ": 2, "みっつ": 3, "よっつ": 4, "いつつ": 5, "むっつ": 6, "ななつ": 7, "やっつ": 8, "ここのつ": 9}
_JA_KANA_TSU_RE = re.compile("(?<![ぁ-ん一-鿿])(" + "|".join(_JA_KANA_TSU) + r")(?=目|ずつ|以上|以下)")
_JA_KANA_RI_RE = re.compile(r"(?<!ひとり)(?<!一人)(ひとり|ふたり)(?=が|は|も|の|で(?!に)|だけ|ずつ|目|しか|とも|以上|[、。,.!?！？\s]|$)")


def _cjk_run_int(run: str):
    """國字／混寫的數字 → int；兩個以上國字逐位寫、又沒有〇的 (「二三人」＝兩三人) 回 None。"""
    run = re.sub(r"(?<=[十百千万萬億亿])[零〇](?=[一二三四五六七八九1-9])", "", run)
    if re.fullmatch(r"[一二三四五六七八九]{2}", run) or re.search(r"[一二三四五六七八九]{2}[十百千万萬億亿]", run):
        return None
    if re.search(r"[十百千万萬億亿兆]", run) and not re.fullmatch(  # 十 百 千 要由大到小
            r"(?:(?:G千)?(?:G百)?(?:G十)?D?[万萬億亿兆])*(?:G千)?(?:G百)?(?:G十)?D?".replace("G", "D?").replace("D", r"(?:[\d.,]+|[一二三四五六七八九])"), run):
        return None
    v = mixed_cjk_int(run)
    return v if v is None or v == int(v) else None


def ja_num_norm(text: str) -> str:
    """日文 cer_num／wer_num 用 (P164)：國字數字後面接助數詞的換成阿拉伯數字 (三十人／30人、二千二十六年／2026年、十二月三日／12月3日、
    3万5千円／35000円)；ふたつ目／2つ目、ふたりで／2人で (後面接助數詞、助詞才換)；六パーセント／6%。兩邊做同一套，只算寫法。
    一番、一緒、一人前、一部、十分 (足夠)、六本木、数十人、二三人… 不換；拿不準不換。"""
    t = unicodedata.normalize("NFKC", (text or "").replace("，", "、"))      # 全形逗號 NFKC 會變成千分位的逗號

    def frac(m: "re.Match") -> str:
        a, b = _cjk_run_int(m.group(1)), _cjk_run_int(m.group(2))
        return m.group(0) if a is None or b is None else f"{a}分の{b}"
    t = re.sub(r"(?<![数何幾])([0-9二三四五六七八九十百千]+)分の([0-9一二三四五六七八九十]+)", frac, t)

    def repl(m: "re.Match") -> str:
        run = m.group(0)
        end, prev = m.start() + len(run), t[max(0, m.start() - 1):m.start()]
        if not re.search(r"[〇零一二三四五六七八九十百千万億兆]", run) or _JA_IDIOM.match(t, m.start()) \
                or re.search("一人$|五分$", t[:m.start()]) or prev in tuple("数何幾"):
            return m.group(0)
        if run == "一":
            ok = prev not in tuple("統唯同随専単均万") and _JA_ONE_UNIT.match(t, end)
        elif run == "十" and t[end:end + 1] == "分":
            ok = re.match(r"分(?:間|後|前|以内|ほど|遅れ|おき)", t[end:]) or prev == "時"         # 十分 (足夠)
        elif run[0] in "万億兆":
            ok = False
        else:       # 有阿拉伯數字又有萬億 (3万、1億2千万) 不會是別的詞，沒有助數詞也換
            ok = _JA_UNIT.match(t, end) or (re.search(r"\d", run) and re.search("[万億兆]", run))
        v = _cjk_run_int(run) if ok else None
        return run if v is None else str(v)
    t = _JA_RUN.sub(repl, t)
    t = _JA_KANA_TSU_RE.sub(lambda m: f"{_JA_KANA_TSU[m.group(1)]}つ", t)
    t = _JA_KANA_RI_RE.sub(lambda m: "1人" if m.group(1) == "ひとり" else "2人", t)
    return re.sub(r"(?<=\d)\s?(?:%|パーセント)", "パーセント", t)


# ---- 粵語 (P164)：廿、卅、兩 ＋量詞、萬億混寫、「千五蚊」。其餘中文數字交給後面的 num_norm (cn2an)。
_YUE_RUN = re.compile(r"(?:[0-9零〇一二兩两三四五六七八九十廿卅百千萬万億亿]|(?<=\d),(?=\d{3}(?!\d))|(?<=\d)\.(?=\d))+")
_YUE_UNIT = re.compile(r"個|个|位|部(?!分)|台|臺|架|隻|只|張|张|條|条|間|间|份(?!子)|次(?!性)|日|號|号|月|年|點|点|分(?!之)|秒|蚊|元|毫|歲|岁|人(?!世界)|名|盞|盏|輪|轮|層|层|樓|楼|度|成|倍|套|"
                       r"件|塊|块|杯|枝|本|頁|页|米|公里|公斤|磅|厘|星期|%|月")
_YUE_ONE_UNIT = re.compile(r"個|个|位|部(?!分)|台|臺|架|隻|張|條|間|份(?!子)|次(?!性)|日|號|月|年|蚊|元|歲|名|盞|輪|層|樓|件|杯|頁")
_YUE_SURNAME = "陳陈李張张黃黄何王梁吳吴林劉刘鄭郑羅罗楊杨馮冯鄧邓許许趙赵徐周孫孙馬马朱胡郭高曹謝谢曾蕭萧葉叶蔡潘鍾钟余"
_YUE_IDIOM = re.compile(r"廿四(?:史|味|孝|節)|十萬火急|三位一體|百年|兩人世界")


def _yue_int(run: str):
    if re.search(r"[兩两](?![百千萬万億亿])", run) and run not in ("兩", "两"):      # 八兩、一兩 (個)、十兩
        return None
    s = re.sub("[兩两]", "二", run).replace("廿", "二十").replace("卅", "三十")
    m = re.fullmatch(r"(.*)([百千萬万億亿])([一二三四五六七八九])", s)               # 口語：三千五＝3500 (三千零五才是 3005)
    if m:
        v = _cjk_run_int(m.group(1) + m.group(2))
        return None if v is None else v + _cjk_run_int(m.group(3)) * {"百": 10, "千": 100, "萬": 1000, "万": 1000}.get(m.group(2), 10 ** 7)
    if re.search(r"[百千萬万億亿]\d{1,2}$", s):                                      # 「1萬5」：看不出是 15000 還是 10005
        return None
    return _cjk_run_int(s)


def yue_num_norm(text: str) -> str:
    """粵語 cer_num／wer_num 用 (P164)：廿五／25、卅／30、兩個／2個 (兩 後面接量詞才換)、3萬5千蚊／35000蚊、千五蚊／1500蚊、百分之廿五／25%。
    兩邊做同一套，只算寫法。兩邊、兩樣、一兩個、半斤八兩、姓後面的廿 (李廿三)、廿四史、萬一、千萬、十分 (很)… 不換。"""
    t = unicodedata.normalize("NFKC", (text or "").replace("，", "、"))      # 全形逗號 NFKC 會變成千分位的逗號

    def repl(m: "re.Match") -> str:
        run = m.group(0)
        end, prev = m.start() + len(run), t[max(0, m.start() - 1):m.start()]
        if not re.search(r"[^0-9,.]", run) or _YUE_IDIOM.match(t, m.start()) or prev in tuple("幾几數数") \
                or re.search(r"(?:星期|禮拜|礼拜|週)$", t[:m.start()]):
            return m.group(0)
        nian = re.fullmatch(r"[廿卅][一二三四五六七八九]?", run)
        unit = _YUE_UNIT.match(t, end)
        if t[max(0, m.start() - 3):m.start()] == "百分之":
            ok = True
        elif nian:
            # 前面是姓 (李廿三、陳廿) 不換；單獨的 廿 要接量詞或月份後面 (卅 只當數字用)
            name = prev in tuple(_YUE_SURNAME) and not re.search("[0-9一二兩三四五六七八九十呢嗰]張$", t[:m.start()])     # 一張卅部：張 是量詞
            ok = not name and (unit or len(run) == 2 or run == "卅")
        elif run == "一":
            ok = prev != "統" and _YUE_ONE_UNIT.match(t, end)
        elif run == "十" and t[end:end + 1] == "分":
            ok = re.match("分(?:鐘|钟)", t[end:])
        elif run[0] in "百千萬万億亿":
            ok = len(run) > 1 and re.match("蚊|元|銀", t[end:])                     # 千五蚊
        else:
            ok = unit or (re.search("[萬万億亿]", run) and run[0] not in "百千萬万億亿")
        v = _yue_int(run) if ok else None
        return run if v is None else str(v)
    t = _YUE_RUN.sub(repl, t)
    return re.sub(r"百分之\s?(\d+)", r"\1%", t)


_LANG_NUM_NORM = {"en": en_num_norm, "fr": fr_wer_norm, "es": es_wer_norm, "ms": ms_num_norm, "ar": ar_wer_norm, "ko": ko_num_norm,
                  "ja": ja_num_norm, "yue": yue_num_norm, "pt": pt_num_norm, "it": it_num_norm, "de": de_num_norm}
CER_NUM_LANGS = ("ko", "ja", "yue")      # 不用空白分字、cer_num 給 lang 時要先統一數字寫法的語系 (P162、P164)；中文沒有


def lang_num_norm(lang):
    """依語系挑 wer_num 的數字寫法統一 (P153)；不認得的語系照原本用 en_num_norm。阿拉伯文另外統一書寫變體 (ar_wer_norm，P154)。"""
    f = _LANG_NUM_NORM.get((lang or "").lower(), en_num_norm)
    if not ESFR_WER_NORM:                                   # P173 的新舊切換 (比較用)
        return {fr_wer_norm: fr_num_norm, es_wer_norm: es_num_norm}.get(f, f)
    return f


def num_norm(text: str) -> str:
    """cer_num 用：中文數字一律轉阿拉伯數字（十月十一日 → 10月11日、百分之十 → 10%、12萬 → 120000）後再 norm。"""
    s = (text or "").translate(_NUM_T2S)
    return norm(_WAN_RE.sub(_wan_to_digits, _cn_digits(s)))


def cer_num(ref: str, hyp: str, lang=None):
    """不計數字寫法的 CER：參考稿寫「十月十一日、一千五百台」、ASR 寫「10月11日、1500台」不算錯。
    2026-11-12 量測：GS3 實錄高精度稿的 cer 約 0.17–0.21，其中約 2/3 是這種寫法差異（cer_num 約 0.05–0.07）。
    lang (P162，預設 None＝照原本)：ko／ja／zh／yue 先去掉參考稿「(拉丁字)」；ko／ja／yue 兩邊再統一數字寫法 (lang_num_norm)。
    沒裝 cn2an 回傳 None。"""
    if cn2an is None:
        return None
    if lang:
        ref = strip_ref_paren_latin(ref, lang)
        if lang.lower() in CER_NUM_LANGS:
            f = lang_num_norm(lang)
            ref, hyp = f(ref), f(hyp)
    r, h = num_norm(ref), num_norm(hyp)
    return round(levenshtein(r, h) / max(1, len(r)), 4)


def _assign_min(cost):
    """方陣指派問題 (Hungarian，O(n^3)，整數代價)：回傳 (最小總代價, 每一列選的欄)。自己寫，不加套件 (scipy 沒有)。"""
    n = len(cost)
    if n == 0:
        return 0, []
    inf = float("inf")
    u, v, match, way = [0] * (n + 1), [0] * (n + 1), [0] * (n + 1), [0] * (n + 1)      # match[j]＝第 j 欄 (1 起算) 配到哪一列
    for i in range(1, n + 1):
        match[0], j0 = i, 0
        minv, used = [inf] * (n + 1), [False] * (n + 1)
        while True:
            used[j0] = True
            i0, delta, j1 = match[j0], inf, 0
            for j in range(1, n + 1):
                if not used[j]:
                    cur = cost[i0 - 1][j - 1] - u[i0] - v[j]
                    if cur < minv[j]:
                        minv[j], way[j] = cur, j0
                    if minv[j] < delta:
                        delta, j1 = minv[j], j
            for j in range(n + 1):
                if used[j]:
                    u[match[j]] += delta
                    v[j] -= delta
                else:
                    minv[j] -= delta
            j0 = j1
            if match[j0] == 0:
                break
        while j0:
            j1 = way[j0]
            match[j0] = match[j1]
            j0 = j1
    assign = [0] * n
    for j in range(1, n + 1):
        assign[match[j] - 1] = j - 1
    return sum(cost[i][assign[i]] for i in range(n)), assign


def _sent_fields(x):
    """一句的 (說話人, 文字)：dict (refine 結果的 sentences，鍵 speaker、text)、(說話人, 文字) 二元組／fixture 的 lines 項、有 speaker／text 屬性的物件。"""
    if isinstance(x, dict):
        return x.get("speaker"), x.get("text") or ""
    if isinstance(x, (list, tuple)) and len(x) == 2:
        return x[0], x[1] or ""
    return getattr(x, "speaker", None), getattr(x, "text", "") or ""


def _by_speaker(items):
    """依說話人把句子依輸入 (時間) 順序接起來：{說話人: 文字}。沒有說話人 (None) 的句子算同一個人。"""
    out = {}
    for x in items:
        spk, text = _sent_fields(x)
        out[spk] = out.get(spk, "") + text
    return out


def cp_cer_detail(ref_lines, hyp_sentences, lang=None):
    """cpCER (CHiME 的 cpWER 改成字：concatenated minimum-permutation)：參考稿、辨識稿各自把同一個說話人的字依輸入順序 (＝時間) 接成一串，
    試所有「參考說話人↔辨識說話人」的對應 (Hungarian 求最小，等於試過全部)，取總編輯距離最小的；說話人數不同時少的那邊補空字串；分母是參考稿總字數。
    ref_lines＝fixture 的 "lines" ([[說話人, 文字], …])；hyp_sentences＝refine 結果的 "sentences" ([{"speaker", "text"}, …]) 或 (說話人, 文字) 二元組。
    數字寫法統一同 cer_num (ko／ja／yue 先 lang_num_norm、去掉參考稿「(拉丁字)」，再 num_norm)；沒有 speaker 的句子算同一個人。
    說話人只有一位時等於 cer_num；多位時分組對齊和整份對齊不同，只有「說話人都對、錯只在替換」才等於 cer_num。沒裝 cn2an 回傳 None。
    回傳 dict：cer、distance、ref_chars、n_ref_speakers、n_hyp_speakers、mapping ({參考說話人: 辨識說話人或 None})。"""
    if cn2an is None:
        return None
    f = lang_num_norm(lang) if lang and lang.lower() in CER_NUM_LANGS else None

    def prep(text, is_ref):
        if lang and is_ref:
            text = strip_ref_paren_latin(text, lang)
        return num_norm(f(text) if f else text)
    rg = {k: prep(v, True) for k, v in _by_speaker(ref_lines).items()}
    hg = {k: prep(v, False) for k, v in _by_speaker(hyp_sentences).items()}
    rk, hk = list(rg), list(hg)
    n = max(len(rk), len(hk))
    rt = [rg[k] for k in rk] + [""] * (n - len(rk))
    ht = [hg[k] for k in hk] + [""] * (n - len(hk))
    total, assign = _assign_min([[levenshtein(r, h) for h in ht] for r in rt])
    ref_chars = sum(len(r) for r in rt)
    return {"cer": round(total / max(1, ref_chars), 4), "distance": total, "ref_chars": ref_chars,
            "n_ref_speakers": len(rk), "n_hyp_speakers": len(hk),
            "mapping": {rk[i]: (hk[assign[i]] if assign[i] < len(hk) else None) for i in range(len(rk))}}


def cp_cer(ref_lines, hyp_sentences, lang=None):
    """cp_cer_detail 的 cer (說明見那裡)；沒裝 cn2an 回傳 None。"""
    d = cp_cer_detail(ref_lines, hyp_sentences, lang)
    return None if d is None else d["cer"]


# 事實比對另加的數字寫法 (只用在 fact_hits，cer_num 不變)：cn2an 不轉單獨的「百台」，「2百台」也不轉 (12-02 日文測試會議
# SenseVoice 寫「百台で三日間」「サンプルを2百台」，事實「100台」「200」算沒抓到)。單獨的「千萬」「百萬」不換 (「千萬不要」)。
_FACT_BARE_UNIT_RE = re.compile(r"(?<![零〇一二兩两三四五六七八九十百千萬万億亿0-9])([百千])(?=[台臺人名個个件位家張张輛辆])")
_FACT_DIGIT_UNIT_RE = re.compile(r"(?<![0-9.零〇一二兩两三四五六七八九十百千萬万億亿])([0-9]{1,3})([十百千])"
                                 r"(?![零〇一二兩两三四五六七八九十百千萬万億亿0-9])")
_FACT_UNIT_MUL = {"十": 10, "百": 100, "千": 1000}


def _fact_num_variant(text: str) -> str:
    t = _FACT_BARE_UNIT_RE.sub(lambda m: "一" + m.group(1), text or "")
    t = _FACT_DIGIT_UNIT_RE.sub(lambda m: str(int(m.group(1)) * _FACT_UNIT_MUL[m.group(2)]), t)
    return _cn_digits(t)


def _in_whole_number(needle: str, hay: str) -> bool:
    """needle 出現在 hay，而且頭尾的數字不是更長一串數字的一部分 (「2000000」不算出現在「200000000」裡、「6percent」不算出現在「16percent」裡)。"""
    if not needle:
        return False
    pat = ("(?<![0-9])" if needle[0] in "0123456789" else "") + re.escape(needle) + ("(?![0-9])" if needle[-1] in "0123456789" else "")
    return re.search(pat, hay) is not None


def fact_hits(text: str, facts: dict) -> dict:
    """事實是否出現在 text。另比一份國字數字轉阿拉伯數字的版本 (12-02 日文測試會議：SenseVoice 寫「九月二日」「三十名」，
    事實是「9月2日」「30名」，原本全算沒抓到)；只會多算命中，不會少。
    英文數字也另比一份 (12-08)：兩邊都做 en_num_norm 再比——Qwen3-ASR 英文寫「thirty seats」「Twenty-two」「six percent」
    「September second」，事實是「30 seats」「22」「6%」「September 2」(.228 en_short 0.6B：19 個事實 5 個因為寫法算沒抓到)。
    這一份的數字要整串對上 (_in_whole_number)：Whisper 翻譯稿「200 million yuan」統一成 200000000，不能算有「2,000,000」。"""
    hays = [_fact_norm(text)]
    if cn2an is not None:
        try:
            hays += [_fact_norm(_cn_digits(text or "")), _fact_norm(_fact_num_variant(text))]
        except Exception as e:
            _log.debug("fact_hits 國字數字轉換略過：%s", e)
    en_hay = _fact_norm(en_num_norm(text))
    return {k: any(_fact_norm(v) in t for v in vs for t in hays) or any(_in_whole_number(_fact_norm(en_num_norm(v)), en_hay) for v in vs)
            for k, vs in facts.items()}


def recall(hits: dict) -> float:
    return round(sum(hits.values()) / len(hits), 4) if hits else 1.0


def summary_body(markdown: str) -> str:
    """去掉 app 匯出 markdown 中附帶的「## 逐字稿」段，只留 LLM 紀要本身。"""
    md = markdown or ""
    i = md.find("## 逐字稿")
    return md[:i] if i >= 0 else md


def summary_checks(summary: str, fixture: dict, transcript: str = None) -> dict:
    """transcript 有給時，另算 recap_recall_rel：只以逐字稿中確實出現的總結事實為分母 (ASR 聽錯的字 LLM 不可能寫對)。"""
    s = summary or ""
    kws = fixture.get("topic_keywords") or []
    # topic_keywords_alt：同順序的其他寫法 (外語會議的英文／中文紀要)，任一個出現就算這個議題有寫到
    alts = fixture.get("topic_keywords_alt") or []
    kw_hit = [k for i, k in enumerate(kws) if any(x.lower() in s.lower() for x in [k] + list(alts[i] if i < len(alts) else []))]
    denom = min(len(kws), 5) or 1
    lines = [l.strip() for l in s.splitlines() if l.strip() and not l.strip().startswith(("## ", "|---", "| ---"))]
    rh = fact_hits(s, fixture.get("recap_facts") or {})
    rel = {}
    if transcript is not None:
        possible = [k for k, v in fact_hits(transcript, fixture.get("recap_facts") or {}).items() if v]
        rel = {"recap_in_transcript": len(possible),
               "recap_recall_rel": round(sum(rh[k] for k in possible) / len(possible), 4) if possible else None}
    return {**rel,
        "summary_chars": len(s),
        "sections_ok": all(x in s for x in SECTIONS) or all(x in s for x in SECTIONS_EN),
        "placeholder_echo": any(p in s for p in PLACEHOLDERS),
        "duplicate_lines": len(lines) - len(set(lines)),
        "recap_recall": recall(rh),
        "recap_missing": [k for k, v in rh.items() if not v],
        "topic_coverage": round(min(1.0, len(kw_hit) / denom), 4),
        "topics_hit": kw_hit,
    }


_NO_SPACE_LANGS = ("zh", "ja", "ko", "yue")


def transcript_checks(transcript: str, fixture: dict, lang=None) -> dict:
    """英文等用空白分字的語言 (12-04)：cer_num 兩邊先 en_num_norm (eight／8、15th／15、percent／%、大小寫)，
    同 stage_cer 的英文算法；cer 保留原始值 (數字寫法照算)。
    lang (P165，預設 None＝照原本)：不用空白分字的語言，cer_num 用該語系的算法 (cer_num 的 lang)，結果多一欄 score_lang。"""
    spaced = (fixture.get("lang") or "zh") not in _NO_SPACE_LANGS
    ref = (" " if spaced else "").join(t for _, t in fixture["lines"])
    fh = fact_hits(transcript, fixture.get("facts") or {})
    return {
        "cer": cer(ref, transcript or ""),
        "cer_num": cer_num(en_num_norm(ref), en_num_norm(transcript or "")) if spaced else cer_num(ref, transcript or "", lang),
        "ref_chars": len(norm(ref)),
        "hyp_chars": len(norm(transcript or "")),
        "fact_recall": recall(fh),
        "facts_missing": [k for k, v in fh.items() if not v],
        **({"score_lang": lang} if lang and not spaced else {}),
    }


def evaluate(result: dict, th: dict) -> list:
    """回傳 [(check, value, limit, passed)]；result 為 e2e.run_case() 輸出。"""
    out = []

    def chk(name, value, limit, ok):
        out.append({"check": name, "value": value, "limit": limit, "passed": bool(ok)})

    t, s, r = result["transcript_eval"], result.get("summary_eval"), result.get("resources", {})
    chk("app_state_done", result.get("state"), "done", result.get("state") == "done")
    chk("transcript_cer", t["cer"], f"<= {th['transcript_cer_max']}", t["cer"] <= th["transcript_cer_max"])
    chk("transcript_fact_recall", t["fact_recall"], f">= {th['transcript_fact_recall_min']}", t["fact_recall"] >= th["transcript_fact_recall_min"])
    if th.get("summary_required", True):
        chk("summary_present", bool(s and s["summary_chars"] > 0), True, bool(s and s["summary_chars"] > 0))
        if s:
            chk("summary_sections", s["sections_ok"], True, s["sections_ok"])
            chk("summary_no_placeholder", not s["placeholder_echo"], True, not s["placeholder_echo"])
            chk("summary_no_duplicate_lines", s["duplicate_lines"], f"<= {th['summary_duplicate_lines_max']}", s["duplicate_lines"] <= th["summary_duplicate_lines_max"])
            rr = s["recap_recall_rel"] if s.get("recap_recall_rel") is not None else s["recap_recall"]
            chk("summary_recap_recall", rr, f">= {th['summary_recap_recall_min']}", rr >= th["summary_recap_recall_min"])
            chk("summary_topic_coverage", s["topic_coverage"], f">= {th['summary_topic_coverage_min']}", s["topic_coverage"] >= th["summary_topic_coverage_min"])
        lat = result.get("summary_latency_s")
        lim = th["summary_latency_base_s"] + th["summary_latency_per_min_s"] * result.get("audio_s", 0) / 60.0
        chk("summary_latency_s", lat, f"<= {lim:.0f}", lat is not None and lat <= lim)
    n_npu, n_cpu, n_sv = result.get("stt_npu_chunks", 0), result.get("stt_cpu_chunks", 0), result.get("stt_sv_chunks", 0)
    n_qwen = result.get("stt_qwen_chunks", 0)
    if n_qwen:   # 即時稿選 Qwen3-ASR (12-07)：同 SenseVoice 的算法，失敗改走 Whisper 的段數算進分母
        ratio = round(n_qwen / max(1, n_qwen + n_sv + n_npu + n_cpu), 4)
        chk("stt_qwen_ratio", ratio, f">= {th['stt_npu_ratio_min']}", ratio >= th["stt_npu_ratio_min"])
    elif n_sv:   # 即時稿選 SenseVoice (11-13)：看有多少段真的由 SenseVoice 轉 (失敗改走 Whisper 的段數算進分母)
        ratio = round(n_sv / max(1, n_sv + n_npu + n_cpu), 4)
        chk("stt_sv_ratio", ratio, f">= {th['stt_npu_ratio_min']}", ratio >= th["stt_npu_ratio_min"])
    else:
        ratio = round(n_npu / max(1, n_npu + n_cpu), 4)
        chk("stt_npu_ratio", ratio, f">= {th['stt_npu_ratio_min']}", ratio >= th["stt_npu_ratio_min"])
    chk("hailo_busy_errors", result.get("hailo_busy_errors", 0), f"<= {th['hailo_busy_errors_max']}", result.get("hailo_busy_errors", 0) <= th["hailo_busy_errors_max"])
    tail = (result.get("metrics") or {}).get("stt_tail_wait")
    chk("stt_tail_wait_s", tail, f"<= {th['stt_tail_wait_max_s']}", tail is not None and tail <= th["stt_tail_wait_max_s"])
    rec = r.get("rec_cpu_avg")
    chk("rec_cpu_avg_pct", rec, f"<= {th['rec_cpu_avg_max']}", rec is not None and rec <= th["rec_cpu_avg_max"])
    chk("cpu_temp_max_c", r.get("cpu_temp_max"), f"<= {th['cpu_temp_max']}", (r.get("cpu_temp_max") or 0) <= th["cpu_temp_max"])
    chk("ram_peak_mb", r.get("ram_peak_mb"), f"<= {th['ram_peak_mb_max']}", (r.get("ram_peak_mb") or 0) <= th["ram_peak_mb_max"])
    # 看換頁區最高總量，不看增量 (11-27 Andrew)：增量會在錄音結束那 1 分鐘、RAM 仍有 4 GB 以上可用時，因 zram 換出閒置頁而跳 70–120 MB，
    # 同環境 0211cda／430dae7 都是 93 MB → 不是記憶體不足。swap_growth_mb 仍記在 resources 供參考
    chk("swap_max_mb", r.get("swap_max_mb"), f"<= {th['swap_max_mb_max']}", (r.get("swap_max_mb") or 0) <= th["swap_max_mb_max"])
    thr_ok = r.get("throttled_start") in (None, "throttled=0x0") and r.get("throttled_end") in (None, "throttled=0x0")
    chk("not_throttled", f"{r.get('throttled_start')}/{r.get('throttled_end')}", "throttled=0x0", thr_ok)
    chk("no_app_errors", len(result.get("errors") or []), "== 0", not result.get("errors"))
    a = result.get("api")
    if a is not None and "api_max_gap_s_max" in th:
        gap = a.get("max_gap_s")
        chk("api_max_gap_s", gap, f"<= {th['api_max_gap_s_max']}", gap is not None and gap <= th["api_max_gap_s_max"])
    return out


def thresholds_for(cfg: dict, minutes: float) -> dict:
    th = dict(cfg["default"])
    th.update((cfg.get("per_minutes") or {}).get(f"{minutes:g}", {}))
    return th
