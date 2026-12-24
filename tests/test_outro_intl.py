"""Whisper 西日韓阿影片片尾幻覺 (12-14，hailo_whisper.engine.strip_outro 的 _OUTRO_CJK_RE／_OUTRO_INTL_RE)。
例句取自 .228 已存 Whisper-Medium 輸出 (會議測資 ja／ko／es／ar_short、FLEURS)；參考稿裡 0 處。"""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from hailo_whisper.engine import strip_outro  # noqa: E402


@pytest.mark.parametrize("raw, want", [
    ("けが人はいませんでした 警告と箱設置しましたご視聴ありがとうございました!", "けが人はいませんでした 警告と箱設置しました"),
    ("ご視聴ありがとうございました!前年展開の前に100台で3日間動かします。", "前年展開の前に100台で3日間動かします。"),
    ("제이쿡 충격은 시청해주셔서 감사합니다.", "제이쿡 충격은"),
    ("구독과 좋아요는 큰 힘이 됩니다.아마도 현지 회사 주소를 제공해 줄 것입니다", "아마도 현지 회사 주소를 제공해 줄 것입니다"),
    ("왕과 왕비는 마차를 타고 구독과 좋아요 부탁드립니다!", "왕과 왕비는 마차를 타고"),
    ("구독! 좋아요! 부탁드립니다.", ""),
    ("구독, 좋아요, 알림설정 부탁드립니다.", ""),
    ("구독과 좋아요는 큰힘이 됩니다. 다음 영상에서 만나요", ""),
    ("como en todo el mundo, en particular en Polonia, ¡Suscríbete!", "como en todo el mundo, en particular en Polonia,"),
    ("fabricamos ropa ¡Gracias por ver el vídeo!", "fabricamos ropa"),
    ("¡Suscríbete al canal! La mayoría de los", "La mayoría de los"),
    ("¡SUSCRÍBETE!", ""),
    ("قمنا بتركيب ثمانية مصابيح تحذيرية اشتركوا في القناة اشتركوا في القناة", "قمنا بتركيب ثمانية مصابيح تحذيرية"),
])
def test_strips_outro(raw, want):
    assert strip_outro(raw) == want


@pytest.mark.parametrize("text", [
    "구독 서비스 가격을 다시 논의합니다.",              # 「구독」單獨 (訂閱服務) 是真話
    "이 디자인이 좋아요.",
    "Por favor, suscríbete al boletín de la empresa.",   # 沒有「¡…!」整句
    "Gracias por venir a la reunión.",
    "動画の視聴時間を確認します。",
    "شكرا لكم على الحضور",
])
def test_keeps_real_speech(text):
    assert strip_outro(text) == text


def test_idempotent():
    for t in ("警告と箱設置しましたご視聴ありがとうございました!", "fabricamos ropa ¡Gracias por ver!", "구독! 좋아요!"):
        once = strip_outro(t)
        assert strip_outro(once) == once


# ---- 12-24：字幕社群字樣 (Amara.org)，葡、義、德、西、法
@pytest.mark.parametrize("raw,want", [
    ("sarà responsabile dei test di regressione. Sottotitoli creati dalla comunità Amara.org", "sarà responsabile dei test di regressione."),
    ("dei test di regressione Sottotitoli creati dalla comunità Amara.org, e la proveremo", "dei test di regressione e la proveremo"),
    ("Obrigado a todos. Legendas pela comunidade Amara.org", "Obrigado a todos."),
    ("Vielen Dank. Untertitel der Amara.org-Community", "Vielen Dank."),
    ("Gracias. Subtítulos realizados por la comunidad de Amara.org", "Gracias."),
    ("Merci. Sous-titres réalisés para la communauté d'Amara.org", "Merci."),
    ("Legendas pela comunidade Amara.org", ""),
    ("campione dell'alimentatore entro il 28 febbraio. Sottotitoli e revisione a cura di QTSS, Pensano che il prezzo",
     "campione dell'alimentatore entro il 28 febbraio. Pensano che il prezzo"),                    # .228 v80 b_it_wh_fix
    ("Sottotitoli a cura di QTSS", ""),
])
def test_amara_subtitles_removed(raw, want):
    assert strip_outro(raw) == want
    assert strip_outro(strip_outro(raw)) == strip_outro(raw)


@pytest.mark.parametrize("text", [
    "Dobbiamo aggiungere i sottotitoli al video entro venerdì.", "As legendas do vídeo ficam prontas na quinta-feira.",
    "Die Untertitel für das Video fehlen noch.", "Los subtítulos los hace la comunidad.", "Les sous-titres seront prêts vendredi.",
    "Sottotitoli e revisione a cura di Marco Rossi, entro venerdì.", "I sottotitoli sono a cura di Maria.",
    "Amara será a responsável pelas vendas.", "I sottotitoli sono pronti. Il sito è amara.org",      # 不在同一句：不拿
])
def test_real_subtitle_talk_kept(text):
    assert strip_outro(text) == text
