"""候選 ⑮ 的隨機比對 (借 Mac P253 的隨機外語會議產生器)：同一場 ⑮ 開／關 (DROPPED_EXTRA_KEEP)，⑫ 開、關各一輪。
外語會議：⑮ 開不能比關多留亂碼段 (只准變好或一樣)。12-24 統計 3 個種子 × ⑫ 開關 × 60 場＝360 場：變差 0、變好 92、
錄完淨多叫 Whisper 227 次 (每場平均 0.6、最多 4)；5 場少叫某片 (⑮ 的片先佔名額，後面 ⑧ 的片留不到) 但亂碼沒變多。
日／韓文會議 (後面都是真日／韓文)：⑮ 開關的 Whisper 次數、逐字稿一樣。"""
import random

import pytest

import test_review_integration_all_plus_p253 as P  # noqa: E402
from test_review_sv_early_p228 import m  # noqa: E402,F401  (module fixture)

SEEDS = (2533, 2534, 2535)
N = 60


@pytest.fixture(autouse=True)
def _kinds53(monkeypatch):
    """P253 的片種 (nsn_ty、g_<F>_yg、ns_<F>…) 加進片種表 (同 P253 的 autouse fixture)。"""
    for k, v in P.EXTRA.items():
        monkeypatch.setitem(P.R.X, k, v)


def _run(m, monkeypatch, kinds, jako, keep):
    with monkeypatch.context() as mp:
        mp.setattr(m.g, "DROPPED_EXTRA_KEEP", keep)
        return P._run_jako(m, mp, kinds, jako)


@pytest.mark.parametrize("jako", [True, False], ids=["nospeech_jako_on", "nospeech_jako_off"])
@pytest.mark.parametrize("seed", SEEDS)
def test_random_foreign_never_worse(m, monkeypatch, seed, jako):
    rng = random.Random(seed)
    better = 0
    for _ in range(N):
        kinds = P._rand_foreign(rng, 0.25)
        on, calls_on, _ = _run(m, monkeypatch, kinds, jako, True)
        off, calls_off, _ = _run(m, monkeypatch, kinds, jako, False)
        assert on <= off, (kinds, on, off)
        # 不斷言逐片 Whisper 子集合：⑮ 留的多記片會先佔 OVERFLOW_MAX，少數場次 (12-24 統計 360 場 5 場) 後面 ⑧ 的片留不到、
        # 少叫那片，但亂碼段數沒有一場變多 (上一行)。
        better += on < off
    assert better > 0


@pytest.mark.parametrize("L", ["ja", "ko"])
def test_ja_ko_meeting_same(m, monkeypatch, L):
    """日／韓文會議：開頭 10 片真日／韓文＋中間一片英文短詞＋後面真日／韓文 → ⑮ 開關的 Whisper 次數、逐字稿一樣。"""
    kinds = ["short"] + [L] * 10 + ["short"] + [L] * 4
    on = _run(m, monkeypatch, kinds, True, True)
    off = _run(m, monkeypatch, kinds, True, False)
    assert on == off
