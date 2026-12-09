"""P126（2026-12-09 localnote@mac）：audio_splice 的 ZeroSplicer、pause_cut_index 性質測試。
音訊只用這裡自己產生的 PCM (numpy 固定種子)，不用任何實錄。
性質：
  1. 同一份輸入用不同的分塊大小餵 feed (1 byte、奇數 byte、空塊、剛好切在零段邊界前後、零段跨塊)，最後 flush：
     輸出的 bytes、removed_samples、runs、in_samples 必須和一次餵完相同；也和批次參考實作一致。
  2. pause_cut_index：輸入夠長 (≥ min＋一個視窗) 時回傳落在 [min, max]；不夠長時回傳 min(max, 長度) (既有測試的定義)。
  3. 輸入不足 (空的、1 byte、比門檻短、沒餵就 flush) 不出錯。
種子：ZeroSplicer 240 個 (10 組參數各 24 個)、pause_cut_index 240 個。
"""
import numpy as np
import pytest

from audio_splice import ZeroSplicer, pause_cut_index

DEFAULTS = dict(sr=16000, min_ms=5.0, thr=2, xfade_ms=3.0)
PARAMS = [dict(), dict(sr=8000), dict(sr=48000), dict(min_ms=0.01), dict(xfade_ms=0.01), dict(thr=0), dict(thr=100),
          dict(min_ms=12.5, xfade_ms=10.0), dict(sr=8000, min_ms=1.0, xfade_ms=20.0), dict(min_ms=3.0, xfade_ms=5.0)]
SPLICE_SEEDS = range(240)
CUT_SEEDS = range(240)


def lens(params):
    p = {**DEFAULTS, **params}
    return max(1, int(p["sr"] * p["min_ms"] / 1000)), max(1, int(p["sr"] * p["xfade_ms"] / 1000)), p["thr"]


def make_pcm(rng, params):
    """隨機 PCM，隨機插入：數位零段、門檻內的近零段、剛好在門檻上／門檻外一格的段；長度取門檻前後 (min-1、min、min+1)。
    另有：兩個零段中間只隔比交叉淡化還短的聲音、開頭／結尾就是零段、-32768。"""
    min_len, xf, thr = lens(params)
    n = int(rng.choice([0, 1, 2, xf, min_len, min_len + xf, int(rng.integers(3, 400)), int(rng.integers(400, 30000))]))
    x = np.clip(rng.standard_normal(n) * float(rng.choice([1, 3, 30, 300, 3000, 30000])), -32768, 32767).astype(np.int16)
    if not n:
        return x
    for _ in range(int(rng.integers(0, 12))):
        s = int(rng.integers(0, n))
        k = int(rng.choice([1, min_len - 1, min_len, min_len + 1, 2 * min_len, xf, xf + 1, 656, 1350, 5000]))
        kind = int(rng.integers(0, 4))
        if kind == 0:
            x[s:s + k] = 0
        elif kind == 1:
            x[s:s + k] = rng.integers(-thr, thr + 1, size=len(x[s:s + k]))
        else:
            x[s:s + k] = int(rng.choice([1, -1])) * (thr if kind == 2 else thr + 1)
    for _ in range(int(rng.integers(0, 4))):
        s, gap = int(rng.integers(0, n)), int(rng.integers(1, xf + 3))
        x[s:s + min_len + 3] = 0
        x[s + min_len + 3:s + min_len + 3 + gap] = 1000
        x[s + min_len + 3 + gap:s + 2 * min_len + 6 + gap] = 0
    if rng.random() < 0.3:
        x[:int(rng.integers(1, 3 * min_len + 1))] = 0
    if rng.random() < 0.3:
        x[-int(rng.integers(1, 3 * min_len + 1)):] = 0
    if rng.random() < 0.2:
        x[int(rng.integers(0, n))] = -32768
    return x


def chunkings(rng, raw, x, params):
    """同一份 bytes 的各種分塊：固定 1／2／3／7／160／161／4096 byte、隨機 (含空塊)、切在近零段邊界、邊界前後 1 byte。"""
    n = len(raw)
    for k in (1, 2, 3, 7, 160, 161, 4096):
        if n <= 6000 or k > 3:
            yield f"每塊 {k} byte", [raw[i:i + k] for i in range(0, n, k)]
    for name, hi in (("隨機 0–8 byte", 9), ("隨機 0–4999 byte", 5000)):
        if n <= 6000 or hi > 9:
            out, i = [], 0
            while i < n:
                k = int(rng.integers(0, hi))
                out.append(raw[i:i + k])
                i += k
            yield name, out
    small = np.abs(x.astype(np.int32)) <= lens(params)[2]
    edges = (np.flatnonzero(np.diff(small.astype(np.int8))) + 1) * 2
    for name, off in (("切在近零段邊界", 0), ("邊界後 1 byte", 1), ("邊界前 1 byte", -1)):
        b = [0] + sorted({int(min(max(e + off, 0), n)) for e in edges}) + [n]
        yield name, [raw[a:c] for a, c in zip(b[:-1], b[1:])]


def run(chunks, params):
    zs = ZeroSplicer(**params)
    out = b"".join([zs.feed(c) for c in chunks] + [zs.flush()])
    return out, zs.removed_samples, zs.runs, zs.in_samples, zs


def reference(x, params):
    """批次參考實作 (同 tests/test_audio_splice.py，min_len／xf 用和 ZeroSplicer 一樣的 max(1, …))。
    回傳 (輸出, 剪掉的樣本數, 零段數, 交叉淡化重疊的樣本數)。"""
    min_len, xf, thr = lens(params)
    q = (np.abs(x.astype(np.int32)) <= thr).astype(np.int8)
    d = np.diff(np.concatenate([[0], q, [0]]))
    st, en = np.where(d == 1)[0], np.where(d == -1)[0]
    keep = (en - st) >= min_len
    st, en = st[keep], en[keep]
    segs, prev = [], 0
    for s, e in zip(st, en):
        segs.append(x[prev:s].astype(np.float32))
        prev = e
    segs.append(x[prev:].astype(np.float32))
    y, overlap = segs[0], 0
    for seg in segs[1:]:
        k = min(xf, len(y), len(seg))
        overlap += k
        if k > 0:
            w = np.linspace(0, 1, k, dtype=np.float32)
            y = np.concatenate([y[:-k], y[-k:] * (1 - w) + seg[:k] * w, seg[k:]])
        else:
            y = np.concatenate([y, seg])
    return np.clip(np.round(y), -32768, 32767).astype(np.int16), int((en - st).sum()), int(len(st)), overlap


# ---------- 性質 1：分塊餵和一次餵完相同 ----------
@pytest.mark.parametrize("seed", SPLICE_SEEDS)
def test_chunked_feed_equals_one_shot(seed):
    rng = np.random.default_rng(seed)
    params = PARAMS[seed % len(PARAMS)]
    x = make_pcm(rng, params)
    raw = x.tobytes() + (b"\x07" if seed % 3 == 0 else b"")          # 三分之一的種子結尾多一個落單的 byte
    want = run([raw], params)
    for name, chunks in chunkings(rng, raw, x, params):
        assert b"".join(chunks) == raw
        got = run(chunks, params)
        assert got[1:4] == want[1:4], f"seed {seed} {params}「{name}」：(removed, runs, in) {got[1:4]} != 一次餵完 {want[1:4]}"
        assert got[0] == want[0], f"seed {seed} {params}「{name}」：輸出和一次餵完不同"
    # 和批次參考實作一致；計數彼此對得上
    out, removed, runs, in_samples, zs = want
    ref, ref_removed, ref_runs, overlap = reference(x, params)
    y = np.frombuffer(out, "<i2")
    assert (removed, runs, in_samples) == (ref_removed, ref_runs, len(x))
    assert len(y) == len(ref) == in_samples - removed - overlap
    if len(y):
        assert int(np.max(np.abs(y.astype(int) - ref.astype(int)))) <= 1
    assert overlap <= runs * lens(params)[1]
    assert 0.0 <= zs.dropout_pct <= 100.0
    assert zs.removed_ms == pytest.approx(removed * 1000.0 / {**DEFAULTS, **params}["sr"])
    if runs == 0:
        assert out == x.tobytes()                                     # 沒有夠長的零段：原樣通過


@pytest.mark.parametrize("params", PARAMS, ids=[",".join(f"{k}={v}" for k, v in p.items()) or "default" for p in PARAMS])
def test_zero_run_split_at_every_byte(params):
    """零段跨塊：剛好到門檻的零段、和差 1 個樣本不到門檻的近零段，切成兩塊餵，切點掃過零段裡每一個 byte (含奇數 byte)。"""
    min_len, xf, thr = lens(params)
    rng = np.random.default_rng(126)
    body = lambda k: np.where(rng.random(k) < 0.5, 1, -1).astype(np.int16) * (thr + 1 + rng.integers(0, 3000, k)).astype(np.int16)
    head, tail = body(2 * xf + 5), body(2 * xf + 5)
    for run_len, want_runs in ((min_len, 1), (min_len - 1, 0)):
        x = np.concatenate([head, np.zeros(run_len, np.int16), tail])
        raw = x.tobytes()
        want = run([raw], params)
        assert want[2] == want_runs and want[1] == run_len * want_runs
        a, b = 2 * len(head), 2 * (len(head) + run_len)
        step = max(1, (b - a) // 400)                                  # 零段很長 (sr 48000) 時抽樣，頭尾各 4 個 byte 一定測
        for cut in sorted(set(range(a - 4, b + 5, step)) | set(range(a - 4, a + 5)) | set(range(b - 4, b + 5))):
            got = run([raw[:cut], raw[cut:]], params)
            assert got[:4] == want[:4], f"{params} 零段 {run_len} 樣本，切在 byte {cut}"


def test_three_way_split_inside_zero_run():
    """一個零段被切成三塊以上 (每塊都不到門檻)，中間夾空塊。"""
    rng = np.random.default_rng(7)
    x = (rng.standard_normal(4000) * 3000).astype(np.int16)
    x[np.abs(x) <= 2] = 9
    x[1000:1090] = 0                                                   # 90 樣本 ≥ 門檻 80
    x[2000:2079] = 0                                                   # 79 樣本 < 門檻
    raw = x.tobytes()
    want = run([raw], {})
    assert (want[1], want[2]) == (90, 1)
    for cuts in ([2001, 2051, 2099, 2161], [2000, 2000, 2060, 2060, 2180], [1999, 2003, 2005, 2179, 2181], [4001, 4003, 4157]):
        b = [0] + cuts + [len(raw)]
        assert run([raw[i:j] for i, j in zip(b[:-1], b[1:])], {})[:4] == want[:4]


# ---------- 性質 3：輸入不足不出錯 ----------
@pytest.mark.parametrize("params", PARAMS, ids=[",".join(f"{k}={v}" for k, v in p.items()) or "default" for p in PARAMS])
def test_short_or_empty_input_does_not_raise(params):
    min_len, xf, thr = lens(params)
    zs = ZeroSplicer(**params)
    assert zs.flush() == b"" and zs.flush() == b""                    # 沒餵就 flush、flush 兩次
    assert (zs.runs, zs.removed_samples, zs.in_samples, zs.dropout_pct, zs.removed_ms) == (0, 0, 0, 0.0, 0.0)
    zs = ZeroSplicer(**params)
    assert zs.feed(b"") == b"" and zs.feed(b"\x01") == b"" and zs.flush() == b""     # 只有 1 個 byte：湊不成一個樣本
    assert zs.in_samples == 0
    for n in sorted({1, 2, xf - 1, xf, xf + 1, min_len - 1, min_len, min_len + 1} - {0}):
        loud = np.full(n, thr + 500, np.int16).tobytes()
        assert run([loud], params)[:4] == (loud, 0, 0, n)              # 比交叉淡化／門檻短的聲音：原樣
        zeros = np.zeros(n, np.int16).tobytes()
        out, removed, runs, in_samples, _zs = run([zeros], params)
        if n >= min_len:
            assert (out, removed, runs, in_samples) == (b"", n, 1, n)  # 整段都是零：全部剪掉
        else:
            assert (out, removed, runs, in_samples) == (zeros, 0, 0, n)   # 不到門檻的零：算真實音訊，原樣
        assert run([zeros[:1], zeros[1:]], params)[:4] == (out, removed, runs, in_samples)


def test_feed_accepts_bytearray_and_memoryview():
    x = (np.random.default_rng(3).standard_normal(3000) * 2000).astype(np.int16)
    x[500:700] = 0
    raw = x.tobytes()
    want = run([raw], {})
    assert run([bytearray(raw[:1001]), memoryview(raw)[1001:]], {})[:4] == want[:4]


# ---------- 性質 2：pause_cut_index ----------
def cut_case(rng):
    sr = int(rng.choice([8000, 16000]))
    min_s = float(rng.choice([0.0, 0.25, 0.5, 1.0, 3.0, 4.0]))
    max_s = min_s + float(rng.choice([0.05, 0.3, 0.5, 1.0, 2.0]))
    lo, hi = int(min_s * sr), int(max_s * sr)
    w = int(0.2 * sr)
    n = int(rng.choice([0, 1, 2, max(lo - 1, 0), lo, lo + 1, lo + w - 1, lo + w, lo + w + 1, hi - 1, hi, hi + 1,
                        int(rng.integers(0, hi + sr))]))
    dtype = str(rng.choice(["int16", "int16", "float32", "float64", "int32"]))
    x = np.clip(rng.standard_normal(n) * float(rng.choice([0, 1, 300, 30000])), -32768, 32767).astype(dtype)
    if n and rng.random() < 0.3:
        x[:] = 32767                                                   # 滿刻度：平方不能溢位
    if n and rng.random() < 0.5:
        s = int(rng.integers(0, n))
        x[s:s + int(rng.integers(1, sr))] = 0
    return x, sr, min_s, max_s, lo, hi, w


@pytest.mark.parametrize("seed", CUT_SEEDS)
def test_pause_cut_index_range(seed):
    x, sr, min_s, max_s, lo, hi, w = cut_case(np.random.default_rng(seed))
    r = pause_cut_index(x, sr, min_s, max_s)
    assert isinstance(r, int) and 0 <= r <= len(x)
    end = min(hi, len(x))
    if end - lo >= w:                                                  # 輸入夠長：落在 [min, max]
        assert lo <= r <= end, f"seed {seed}：回傳 {r} 不在 [{lo}, {end}]"
        assert lo + w // 2 <= r <= end - (w - w // 2)                  # 是某個完整視窗的中心
        y = x.copy()
        y[:lo] = 0
        y[end:] = 0
        assert pause_cut_index(y, sr, min_s, max_s) == r               # 範圍外的內容不影響
    else:                                                              # 輸入不足：回傳 min(max, 長度)，不出錯
        assert r == end
    if len(x) >= 1 and hi >= 1:
        assert r >= 1                                                  # 呼叫端用 buffer[cut:] 往前走，0 會卡住


@pytest.mark.parametrize("seed", range(40))
def test_pause_cut_index_finds_the_quiet_gap(seed):
    """[min, max] 內有一段比視窗長的安靜：切點落在那段安靜裡。"""
    rng = np.random.default_rng(1000 + seed)
    sr = 8000
    min_s, max_s = float(rng.choice([0.5, 1.0])), float(rng.choice([2.5, 3.0]))
    x = (rng.standard_normal(int((max_s + 0.5) * sr)) * 3000).astype(np.int16)
    gap = int(rng.integers(int(0.24 * sr), int(0.5 * sr)))
    a = int(rng.integers(int(min_s * sr), int(max_s * sr) - gap))
    x[a:a + gap] = (rng.standard_normal(gap) * 5).astype(np.int16)
    r = pause_cut_index(x, sr, min_s, max_s)
    assert a <= r <= a + gap, f"seed {seed}：切點 {r} 不在安靜段 [{a}, {a + gap}]"


@pytest.mark.parametrize("seed", range(20))
def test_slicing_loops_make_progress_and_cover(seed):
    """兩個呼叫端的迴圈寫法 (voice_pipeline：窗口剛好 max；refine_transcript.pause_slices：窗口 max＋1)：
    每一片都在 [min, max]、首尾相接、不會卡住。"""
    rng = np.random.default_rng(2000 + seed)
    sr, min_s, max_s = 8000, 1.0, 2.5
    lo, hi = int(min_s * sr), int(max_s * sr)
    x = (rng.standard_normal(int(rng.integers(0, 12 * sr))) * float(rng.choice([0, 20, 3000]))).astype(np.int16)
    for extra in (0, 1):
        pos, cuts = 0, []
        while len(x) - pos >= hi + extra:
            cut = pause_cut_index(x[pos:pos + hi + extra], sr, min_s, max_s)
            assert lo <= cut <= hi
            cuts.append(cut)
            pos += cut
        assert len(x) - pos < hi + extra and sum(cuts) == pos


@pytest.mark.parametrize("args", [(4.0, 9.5), (3.0, 7.0), (5.0, 7.0), (3.0, 4.5)])
def test_pause_cut_index_recorder_bounds_at_16k(args):
    """錄音實際用的範圍 (slice_bounds：4–9.5、3–7、第一片 5–7、3–4.5 s)，16 kHz、窗口剛好 max。"""
    min_s, max_s = args
    rng = np.random.default_rng(int(max_s * 10))
    x = (rng.standard_normal(int(max_s * 16000)) * 3000).astype(np.int16)
    r = pause_cut_index(x, 16000, min_s, max_s)
    assert int(min_s * 16000) + 1600 <= r <= int(max_s * 16000) - 1600
    assert pause_cut_index(x[:int(min_s * 16000) - 1], 16000, min_s, max_s) == int(min_s * 16000) - 1   # 比 min 短：回傳長度
    assert pause_cut_index(x[:0], 16000, min_s, max_s) == 0


def test_pause_cut_index_uses_energy_not_amplitude():
    """比的是能量 (平方的平均)：A 段每個樣本都是 ±10 (平方平均 100、絕對值平均 10)，
    B 段每 20 個樣本一個 100 (平方平均 500、絕對值平均 5)。能量最低的是 A。"""
    sr = 8000
    x = np.full(4 * sr, 3000, np.int16)
    x[::2] = -3000
    a, b = int(1.5 * sr), int(2.5 * sr)
    x[a:a + 3200] = 10
    x[a:a + 3200:2] = -10
    x[b:b + 3200] = 0
    x[b:b + 3200:20] = 100
    r = pause_cut_index(x, sr, 1.0, 3.5)
    assert a <= r <= a + 3200
