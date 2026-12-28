"""候選 ⑫ (proposal/sv-nospeech-garble，PC 12-24)：SenseVoice 標 <|nospeech|> 卻寫出假名／諺文亂碼的片，當成標 ja／ko 交給外語比對。

.228 v64 (整包試併頭 ac13af4，藍牙 GS3→耳麥，SV＋語系自動) 西文第 2 場第 2 片：SenseVoice 標 <|nospeech|>、寫「ネモズバリをテ.」(8 字)。
現行與 ⑦⑧⑨ 只當場比對標 en／yue、先記下標 ja／ko 的片，這片沒有 Whisper 文字；又超過底噪長度 (3 字)，亂碼進了逐字稿、蓋掉一整句。
修法：sv_lang_guard.guard_lang 把這種片換成 ja (假名多) 或 ko，voice_pipeline 交給外語比對的地方都用換過的標記；
底噪判斷 (sv_is_noise) 與切片紀錄照舊用 SenseVoice 的原標記；short_latin_garbage 也先換 (錄完補換、高精度稿讀切片紀錄的原標記)。

切片迴圈 harness 借 test_review_sv_early_p228 (真的 voice_pipeline.speech_to_text_live＋ForeignLangGuard，錄音中／錄完補換從
meeting_minutes 原始碼取出 exec)；這裡另加幾種切片 (只在測試期間加進 T.KINDS)。
重點性質：nospeech＋亂碼的片和「同樣文字、標 ja／ko」的片走完全相同的路 (Whisper 呼叫、逐字稿一字不差)；開關關掉＝原本行為。
"""
import re

import pytest

import test_review_sv_early_p228 as T
from test_review_sv_early_p228 import m  # noqa: F401  (module fixture)

ES_HEAD = "Tenemos varios temas que tratar. El primer tema es la formación."
JA_GARBLE = "ネモズバリをテ."        # v64 實錄那片
KO_GARBLE = "나비르손또의 리더."      # v64 同場標 ko 的亂碼
JA_REAL = "それでは今週の議題を始めます。"
EXTRA = {
    "ns_es": ("<|nospeech|>", JA_GARBLE, ES_HEAD, T.UNK),     # v64：西文被標 nospeech、寫假名亂碼
    "jx_es": ("<|ja|>", JA_GARBLE, ES_HEAD, T.UNK),           # 同一片、SenseVoice 標 ja (⑦ 已處理的那種)
    "nsk_es": ("<|nospeech|>", KO_GARBLE, T.ES_WH, T.UNK),    # 諺文亂碼
    "kx_es": ("<|ko|>", KO_GARBLE, T.ES_WH, T.UNK),
    "ns_en": ("<|nospeech|>", JA_GARBLE, T.EN, T.UNK),        # 英文會議裡的 nospeech 亂碼
    "jx_en": ("<|ja|>", JA_GARBLE, T.EN, T.UNK),
    "ns_ja": ("<|nospeech|>", JA_REAL, JA_REAL, T.UNK),       # 日文會議裡真日文被標 nospeech (Whisper 寫日文)
    "jx_ja": ("<|ja|>", JA_REAL, JA_REAL, T.UNK),
    "ns_short": ("<|nospeech|>", "ネ.", T.ES_WH, T.UNK),       # 底噪長度：照舊略過
    "ns_zh": ("<|nospeech|>", "あのですね", None, T.UNK),      # 中文會議裡的假名雜訊 (Whisper 寫中文)
    "ns_zhmix": ("<|nospeech|>", "我們下週二再開會の", None, T.UNK),   # 中文句子夾一個假名 (1/9)：不換
    "jx_zh": ("<|ja|>", "あのですね", None, T.UNK),
}
KANA_HANGUL = re.compile("[぀-ヿ가-힯]")


@pytest.fixture
def kinds(monkeypatch):
    for k, v in EXTRA.items():
        monkeypatch.setitem(T.KINDS, k, v)


def _run(m, monkeypatch, seq, on=True):
    monkeypatch.setattr(m.g, "NOSPEECH_AS_JAKO", on)
    return T._run_meeting(m, monkeypatch, seq)


# ------------------------------------------------------------------ guard_lang 本身

@pytest.mark.parametrize("lang,text,want", [
    ("<|nospeech|>", JA_GARBLE, "<|ja|>"),
    ("<|nospeech|>", KO_GARBLE, "<|ko|>"),
    ("<|nospeech|>", "엠 스타토미킹세ゴ.", "<|ko|>"),          # 諺文多於假名
    ("<|nospeech|>", "上のエ페セモスルを", "<|ja|>"),           # 假名多於諺文
    ("<|nospeech|>", "ネ.", "<|nospeech|>"),                  # 底噪長度
    ("<|nospeech|>", "ネモ。", "<|nospeech|>"),               # 去掉標點後 2 字
    ("<|nospeech|>", "嗯那個就是", "<|nospeech|>"),            # 中文字 (沒有假名／諺文)
    ("<|nospeech|>", "中文中文の", "<|nospeech|>"),            # 假名不到一半 (1/5，Mac dr P252 前提點 1)
    ("<|nospeech|>", "helloの", "<|nospeech|>"),               # 1/6
    ("<|nospeech|>", "中文中文テスト", "<|nospeech|>"),         # 3/7
    ("<|nospeech|>", "テスト1", "<|ja|>"),                     # 3/4
    ("<|nospeech|>", "上のエ페セモスルを4瀬マでおい。", "<|ja|>"),  # v64 第 1 片那種 (12/15)
    ("<|nospeech|>", "ネモズバ", "<|ja|>"),                    # 剛好 4 字 (Mac P252 M01：< 改 <= 要抓到)
    ("<|nospeech|>", "ネモ나비", "<|ja|>"),                    # 假名＝諺文平手 → ja (M02)
    ("<|nospeech|>", "\uff88\uff93\uff7d\uff9e\uff8a\uff9e\uff98", "<|ja|>"),                    # 半形片假名(跳脫寫法，免得被正規化成全形) 算假名 (M11)
    ("<|nospeech|>", "ーーーー", "<|ja|>"),                    # 長音算假名 (P252 提醒 ⑤，列已知限制)
    ("<|nospeech|>", "Hello there.", "<|nospeech|>"),         # 拉丁字母
    ("<|nospeech|>", "", "<|nospeech|>"),
    ("<|en|>", JA_GARBLE, "<|en|>"),                          # 其他標記一律不動
    ("<|zh|>", JA_GARBLE, "<|zh|>"),
    ("<|ja|>", JA_GARBLE, "<|ja|>"),
])
def test_guard_lang(m, lang, text, want):
    assert m.g.guard_lang(lang, text) == want


def test_guard_lang_switch_off(m, monkeypatch):
    monkeypatch.setattr(m.g, "NOSPEECH_AS_JAKO", False)
    assert m.g.guard_lang("<|nospeech|>", JA_GARBLE) == "<|nospeech|>"


def test_short_latin_garbage_sees_nospeech_garble(m, monkeypatch):
    """錄完補換／高精度稿用切片紀錄的原標記 (nospeech)：Whisper 只寫 1～2 個拉丁詞時，和標 ja 的同一片一樣判亂碼配短拉丁字。"""
    assert m.g.short_latin_garbage("<|nospeech|>", JA_GARBLE, "Tenemos varios") is True
    assert m.g.short_latin_garbage("<|ja|>", JA_GARBLE, "Tenemos varios") is True
    assert m.g.short_latin_garbage("<|nospeech|>", "ネ.", "Tenemos varios") is False
    monkeypatch.setattr(m.g, "NOSPEECH_AS_JAKO", False)
    assert m.g.short_latin_garbage("<|nospeech|>", JA_GARBLE, "Tenemos varios") is False


# ------------------------------------------------------------------ 切片迴圈 (真的 voice_pipeline＋guard＋meeting_minutes 補換)

V64_ES2 = ["ja_es", "ns_es", "en_es", "en_es", "ko_es", "ko_es", "en_es", "ko_es"]   # v64 西文第 2 場開頭的樣子 (簡化)


def test_v64_spanish_nospeech_garble_replaced(m, monkeypatch, kinds):
    """v64 重現：開關關掉 (＝現行) 亂碼「ネモズバリをテ」留在逐字稿、那句西文不見；打開後換成 Whisper 的西文、逐字稿沒有假名。"""
    off = _run(m, monkeypatch, V64_ES2, on=False)
    on = _run(m, monkeypatch, V64_ES2, on=True)
    assert off.fm and on.fm                                   # 兩邊都成立外語會議
    assert "ネモズバリをテ" in off.final and "Tenemos varios" not in off.final
    assert not KANA_HANGUL.search(on.final), on.final
    assert "Tenemos varios temas" in on.final
    assert len(on.segs) == len(off.segs)                      # 只換字、不加不減段落
    assert on.whisper_calls.count(1) == 1                     # 那片補比對一次 (之前 0 次)
    assert 1 not in off.whisper_calls


@pytest.mark.parametrize("seq,twin", [
    (["ns_es", "en_es", "en_es", "ko_es", "en_es"], "jx_es"),
    (["ja_es", "ns_es", "en_es", "en_es", "ko_es"], "jx_es"),
    (["ja_es", "ko_es", "en_es", "ns_es", "en_es", "en_es"], "jx_es"),      # 外語模式成立前後的位置
    (["nsk_es", "en_es", "en_es", "ko_es", "en_es"], "kx_es"),
    (["ns_en", "en", "en", "en", "en"], "jx_en"),                             # 英文會議 (外語模式不成立)
    (["ja", "ns_ja", "ja", "ja", "en", "ja"], "jx_ja"),                       # 日文會議中途一片英文
    (["zh", "zh", "ns_zh", "zh", "zh"], "jx_zh"),                             # 中文會議
    (["ko_es"] * 6 + ["ns_es", "en_es", "en_es", "en_es"], "jx_es"),         # 記片名額 (6) 滿了才來：名額外只留音訊
    (["ja", "ns_ja", "en", "ja", "ja"], "jx_ja"),                             # 日文會議：補比對判支援 → 不投票、不留 Whisper 文字
], ids=["es_first", "es_second", "es_late", "es_hangul", "en_meeting", "ja_meeting", "zh_meeting", "es_overflow", "ja_backfill_ok"])
def test_same_path_as_ja_ko_twin(m, monkeypatch, kinds, seq, twin):
    """nospeech＋亂碼的片和「同樣文字、標 ja／ko」的片走完全相同的路：每片 Whisper 呼叫、外語模式、即時稿／錄完逐字稿、
    高精度稿選片、每片留下的 Whisper 文字、名額外只留音訊的標記都一樣。"""
    ns_kind = next(k for k in seq if k.startswith("ns"))
    a = _run(m, monkeypatch, seq)
    b = _run(m, monkeypatch, [twin if k == ns_kind else k for k in seq])
    assert a.per_slice == b.per_slice
    assert a.fm == b.fm
    assert a.previews == b.previews and a.final == b.final
    assert a.refine == b.refine
    assert a.wtext == b.wtext
    assert [o.get("overflow_kept") for o in a.outs] == [o.get("overflow_kept") for o in b.outs]


def test_overflow_slot_taken_by_nospeech_garble(m, monkeypatch, kinds):
    """記片名額滿了之後才來的 nospeech 亂碼片：和標 ja 的片一樣只留音訊 (overflow_kept)，錄完是外語會議才補比對；開關關掉時不留。"""
    seq = ["ko_es"] * 6 + ["ns_es", "en_es", "en_es", "en_es"]
    assert _run(m, monkeypatch, seq, on=True).outs[6].get("overflow_kept") is True
    assert not _run(m, monkeypatch, seq, on=False).outs[6].get("overflow_kept")


@pytest.mark.parametrize("seq", [
    ["ja", "ns_ja", "ja", "ja", "ja"],         # 日文會議：記下的片不叫 Whisper
    ["zh", "zh", "ns_zh", "zh", "zh", "zh"],   # 中文會議
    ["en_es", "ns_short", "en_es", "en_es"],   # 底噪長度的 nospeech
], ids=["ja", "zh", "short"])
def test_no_extra_whisper_where_not_needed(m, monkeypatch, kinds, seq):
    """日／中文會議與底噪長度的 nospeech 片：Whisper 呼叫次數和逐字稿和開關關掉時相同。"""
    off = _run(m, monkeypatch, seq, on=False)
    on = _run(m, monkeypatch, seq, on=True)
    assert on.whisper_calls == off.whisper_calls
    assert on.final == off.final


@pytest.mark.parametrize("seq", [
    ["zh", "ns_zhmix", "zh", "ns_zhmix", "zh", "zh"],          # 中文會議：夾一個假名的 nospeech 句子不佔先記名額
    ["zh", "zh", "ns_zhmix", "ns_zhmix", "ns_zhmix", "zh"],
], ids=["spread", "run"])
def test_mixed_sentence_takes_no_defer_slot(m, monkeypatch, kinds, seq):
    """假名／諺文不到一半的 nospeech 片 (中文句子夾一個假名) 照舊：不先記下 (不佔 DEFER_MAX／EARLY_DEFER_MAX，⑩ 不會因它觸發卸 LLM)、
    Whisper 次數與逐字稿＝開關關掉。"""
    off = _run(m, monkeypatch, seq, on=False)
    on = _run(m, monkeypatch, seq, on=True)
    assert [o.get("probe_deferred") for o in on.outs] == [o.get("probe_deferred") for o in off.outs]
    assert not any(o.get("probe_deferred") for o in on.outs)
    assert on.whisper_calls == off.whisper_calls == []
    assert on.final == off.final


def test_slice_record_keeps_sensevoice_label(m, monkeypatch, kinds):
    """切片紀錄 (高精度稿、錄完插回讀的) 照舊記 SenseVoice 的原標記 nospeech；Whisper 文字照常寫回。"""
    r = _run(m, monkeypatch, V64_ES2)
    assert r.slices[1].get("lang") == "<|nospeech|>"
    assert r.slices[1].get("wtext") == ES_HEAD
