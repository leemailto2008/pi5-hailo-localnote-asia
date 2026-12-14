"""韓文辨識稿：句末標點、逗號後面補空白 (12-14)。

SenseVoice 與 Qwen3-ASR 的韓文輸出在一片之內常寫成「시작하겠습니다.오늘은」「네,그럼」(標點後面沒有空白)；
韓文句子之間、逗號後面都要空一格 (Whisper 的輸出本來就有)。只補「諺文＋標點」後面緊接諺文或數字的地方，
「3.5」這種數字中間的點不動。評分的 CER 不看空白，分數不變。
"""
import re

_KO_PUNCT_NO_SPACE = re.compile(r"(?<=[가-힣][.?!,])(?=[가-힣0-9])")


def ko_punct_space(text: str) -> str:
    """諺文後面的「. ? ! ,」緊接諺文或數字時補一個空白；沒有要補的照原樣回傳。補過再補一次結果不變。"""
    if not text:
        return text
    return _KO_PUNCT_NO_SPACE.sub(" ", text)
