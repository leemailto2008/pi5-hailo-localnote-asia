"""P171b（2026-12-12 localnote@mac）：residue_latin 的人名誤抓 (mac dr 抽查 P171)。
- 敬稱縮寫 (Mr. Dr. Sr. Mme. Dato'…) 的句點不是句尾；說話人標記「Yang:」不算功能詞；縮寫「est.」不算。
- 證據要對得上原文：原文有漢字／假名／韓文 (等非拉丁文字) 時不判 (乙)；其他只數原文裡也有的功能詞 (甲)。
全部是合成資料。環境變數：PI5_* 清掉。
"""
import json
import os
import sys
import types

import pytest

sys.modules.setdefault("config", types.SimpleNamespace(WHISPER_MODEL_SIZE="small", WHISPER_DEVICE="cpu", WHISPER_COMPUTE_TYPE="int8",
                                                       DEFAULT_TTS_VOICE="x", DATA_DIR=os.path.join(os.path.dirname(__file__), "_tmp_data")))

import translate_score as ts  # noqa: E402
from test_translate_score_p171 import NEGATIVE  # noqa: E402


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for k in list(os.environ):
        if k.startswith("PI5_"):
            monkeypatch.delenv(k)


# mac dr 在 84827bf 上重現的 7 句：(譯文, 中文原文, 外文原文, 外文原文下的預期)
MACDR = [
    ("Thanks to Mr. Yang and Ms. Dan for the update today.", "謝謝楊先生和丹小姐今天的更新。",
     "Terima kasih kepada Encik Yang dan Cik Dan atas maklumat hari ini.", None),
    ("Mr. Yang said the budget is fine and Mr. Yang will send it.", "楊先生說預算沒問題，楊先生會寄出。",
     "Encik Yang kata bajet itu baik dan Encik Yang akan hantar.", None),
    ("Dr. Di and Mr. Yang reviewed the plan.", "狄醫師和楊先生看過計畫了。",
     "Dr. Di dan Encik Yang telah menyemak rancangan itu.", None),
    ("Yang: the schedule is fixed. Dan: agreed, we proceed.", "楊：時程定了。丹：同意，我們進行。",
     "Yang: jadual sudah tetap. Dan: setuju, kita teruskan.", None),
    ("Q3 review. Yang will present. Dan will follow up.", "第三季檢討。楊會報告。丹會跟進。",
     "Semakan Q3. Yang akan bentang. Dan akan susul.", "ms"),              # 已知誤抓：馬來文原文本來就有 yang、dan
    ("The est. cost is 200 and the est. time is three days.", "預估成本 200，預估時間三天。",
     "Le coût est estimé à 200 et le délai est de trois jours.", None),
    ("We watched la la land yesterday evening.", "我們昨晚看了樂來越愛你。",
     "Nous avons regardé La La Land hier soir.", "fr"),                    # 已知誤抓：片名寫成小寫，原文也有 la
]

# P171 的正例配外文原文 (夾在譯文裡的原文是從原文抄過來的)
POSITIVE_SRC = [
    ("fr", "The rent increased by five percent, et le prix des maisons est très élevé dans la ville.",
     "Le loyer a augmenté de cinq pour cent, et le prix des maisons est très élevé dans la ville."),
    ("fr", "Le gouvernement a annoncé une nouvelle politique pour les jeunes.", "Le gouvernement a annoncé une nouvelle politique pour les jeunes."),
    ("fr", "We will discuss the budget, mais il faut que le comité valide.", "Nous allons discuter du budget, mais il faut que le comité valide."),
    ("fr", "Next quarter, nous allons augmenter la production dans les usines du nord.",
     "Le trimestre prochain, nous allons augmenter la production dans les usines du nord."),
    ("fr", "The meeting starts at nine, mais c'est pas possible pour moi.", "La réunion commence à neuf heures, mais c'est pas possible pour moi."),
    ("fr", "Kevin said that the samples qui sont dans le laboratoire are ready.", "Kevin a dit que les échantillons qui sont dans le laboratoire sont prêts."),
    ("fr", "Les ventes ont baissé de dix pour cent cette année.", "Les ventes ont baissé de dix pour cent cette année."),
    ("fr", "Il est important que tout le monde soit présent demain.", "Il est important que tout le monde soit présent demain."),
    ("es", "Sales went up, pero el precio de las casas es muy alto para la gente.", "Las ventas subieron, pero el precio de las casas es muy alto para la gente."),
    ("es", "El gobierno anunció una nueva política para los jóvenes.", "El gobierno anunció una nueva política para los jóvenes."),
    ("es", "We met the client, y hablamos con el director del banco.", "Nos reunimos con el cliente y hablamos con el director del banco."),
    ("es", "Thanks for coming, es un placer trabajar con ustedes.", "Gracias por venir, es un placer trabajar con ustedes."),
    ("es", "The order was delayed por el problema con los proveedores.", "El pedido se retrasó por el problema con los proveedores."),
    ("es", "Las ventas subieron un diez por ciento este año.", "Las ventas subieron un diez por ciento este año."),
    ("es", "Mary confirmed que el informe está listo para mañana.", "Mary confirmó que el informe está listo para mañana."),
    ("es", "Es muy importante que todos lleguen a tiempo mañana.", "Es muy importante que todos lleguen a tiempo mañana."),
    ("ms", "The housing price rose, dan kerajaan akan memberi bantuan untuk rakyat.", "Harga rumah naik, dan kerajaan akan memberi bantuan untuk rakyat."),
    ("ms", "Kerajaan mengumumkan dasar baru untuk golongan muda yang tidak bekerja.", "Kerajaan mengumumkan dasar baru untuk golongan muda yang tidak bekerja."),
    ("ms", "We agree, tetapi ini tidak boleh dilakukan dengan cepat.", "Kami setuju, tetapi ini tidak boleh dilakukan dengan cepat."),
    ("ms", "Please check the report itu yang saya hantar semalam.", "Sila semak laporan itu yang saya hantar semalam."),
    ("ms", "Harga rumah di bandar ini terlalu tinggi untuk orang muda.", "Harga rumah di bandar ini terlalu tinggi untuk orang muda."),
    ("ms", "The supplier said barang itu tidak sampai lagi.", "Pembekal kata barang itu tidak sampai lagi."),
    ("ms", "Kami akan berbincang dengan pihak bank minggu depan untuk pinjaman itu.", "Kami akan berbincang dengan pihak bank minggu depan untuk pinjaman itu."),
    ("ms", "Saya rasa projek ini tidak akan siap tepat pada masanya.", "Saya rasa projek ini tidak akan siap tepat pada masanya."),
]


@pytest.mark.parametrize("out,zh,src,want", MACDR, ids=[f"macdr{i}" for i in range(len(MACDR))])
def test_macdr_sentences_with_chinese_source(out, zh, src, want):
    assert ts.residue_latin(out, zh) is None


@pytest.mark.parametrize("out,zh,src,want", MACDR, ids=[f"macdr{i}" for i in range(len(MACDR))])
def test_macdr_sentences_with_foreign_source(out, zh, src, want):
    r = ts.residue_latin(out, src)
    assert (r and r["lang"]) == want, r


@pytest.mark.parametrize("out,zh,src,want", MACDR[:4] + MACDR[5:6], ids=[f"macdr{i}" for i in (0, 1, 2, 3, 5)])
def test_macdr_fixed_even_without_source(out, zh, src, want):
    """敬稱縮寫、說話人標記、est. 這 5 句，不看原文也不算 (P171 的條件本身修好)。"""
    assert ts.residue_latin(out) is None


@pytest.mark.parametrize("lang,out,src", POSITIVE_SRC, ids=[f"{lang}{i}" for i, (lang, *_) in enumerate(POSITIVE_SRC)])
def test_positive_with_source(lang, out, src):
    r = ts.residue_latin(out, src)
    assert r is not None and r["lang"] == lang, r


@pytest.mark.parametrize("text", NEGATIVE, ids=[f"neg{i}" for i in range(len(NEGATIVE))])
def test_negative_with_chinese_source(text):
    assert ts.residue_latin(text, "楊先生說這個計畫可以。") is None


@pytest.mark.parametrize("src", ["謝謝 Yang 和 Dan 今天的更新，dan 也同意。", "ヤンさんとダンさんに感謝します。", "양 씨와 댄 씨에게 감사합니다.",
                                 "Спасибо Ян и Дэн.", "شكرا يانغ ودان"])
def test_non_latin_source_never_residue_latin(src):
    """乙：原文有漢字、假名、韓文 (或泰、俄、阿拉伯文) 就不判：原文裡夾的英文人名 (Dan) 也不會變成證據。"""
    assert ts.residue_latin("yang and dan and di met the team about the plan.", src) is None


def test_only_words_in_source_count():
    """甲：原文沒有的功能詞不算。英文譯文碰巧有 la、pas，法文原文裡沒有就不算。"""
    out = "The hotel offers an a la carte menu, a real faux pas."
    assert ts.residue_latin(out) is not None                                   # P171 已知誤抓 (不看原文)
    assert ts.residue_latin(out, "L'hôtel propose un menu à volonté, une vraie gaffe.") is None
    assert ts.residue_latin(out, "L'hôtel propose un menu à la carte, un vrai faux pas.") is not None   # 原文也有：照算 (已知誤抓)


def test_source_match_is_case_insensitive():
    assert ts.residue_latin("Next quarter, nous allons augmenter la production dans les usines.", "NOUS ALLONS AUGMENTER LA PRODUCTION DANS LES USINES.")["hits"] == 3


def test_empty_source_never_residue_latin():
    """原文是空的 (舊檔沒有 src)：對不上原文，不判。"""
    assert ts.residue_latin("We will discuss the budget, mais il faut que le comité valide.", "") is None


@pytest.mark.parametrize("text", [
    "Thanks, Sr. Del Toro and Sra. Las Heras, for coming today.",
    "Mme. Le Pen and M. Le Maire were mentioned in the article today.",
    "Prof. Di Stefano and St. Le Grand are both on the panel.",
    "Dato' Yang and Mrs. Dan will join the call this afternoon.",
])
def test_honorifics_not_sentence_end(text):
    assert ts.residue_latin(text) is None


def test_honorific_table_at_top():
    assert {"mr", "ms", "mrs", "dr", "prof", "st", "sr", "sra", "m", "mme", "dato"} <= ts.HONORIFICS


def test_lowercase_sentence_end_still_counts():
    """縮寫只認 EN_ABBREVS：沒有大寫的辨識稿裡「pas. c'est」是真的句尾，pas 照算。"""
    assert ts.residue_latin("Il n'existe pas. c'est impossible.") is not None
    assert ts.residue_latin("See para. 3 and the est. cost of the new line today.") is None


def test_real_sentence_end_still_counts():
    """敬稱以外的句點照樣是句尾：整句沒翻的外文句首大寫照算。"""
    assert ts.residue_latin("Le prix est trop élevé. Les gens sont fâchés.", "Le prix est trop élevé. Les gens sont fâchés.") is not None


def test_kept_reason_v2_uses_source():
    seg = {"src": "謝謝楊先生和丹小姐今天的更新。", "out": "Yang: the update is fine. Dan: thanks to Mr. Yang and di team.", "target": "en"}
    assert ts.kept_reason_v2(seg) == ""
    seg = {"src": "Nous allons discuter du budget, mais il faut que le comité valide.", "out": "We will discuss the budget, mais il faut que le comité valide.",
           "target": "en"}
    assert ts.kept_reason_v2(seg) == "residue_latin"


def test_scan_v2_details_use_source(tmp_path, capsys):
    segs = [{"src": "Nous allons discuter du budget, mais il faut que le comité valide.", "out": "We will discuss the budget, mais il faut que le comité valide.",
             "target": "en"},
            {"src": "謝謝楊先生和丹小姐。", "out": "Yang: thanks. Dan: thanks to Mr. Yang and di team today.", "target": "en"}]
    (tmp_path / "j.live_tr.json").write_text(json.dumps({"segments": segs}, ensure_ascii=False), encoding="utf-8")
    assert ts.main([str(tmp_path), "--scan-v2", "--show-text"]) == 0
    out = capsys.readouterr().out
    assert "段 0 residue_latin" in out and "fr 功能詞 2 個、最長連續 2 個" in out and "que le" in out
    assert "段 1" not in out and "1 份檔、v2 新算進去 1 段" in out
