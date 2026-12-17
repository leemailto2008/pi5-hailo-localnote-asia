"""P196：ws_manager 連線人數 (presence) 和逾時移除 (_drop) 的隨機序列測試 (ws_manager.py＝d46b51f)。

每個 seed 用新的 ConnectionManager 和新的事件迴圈 (asyncio.run)，不用全域 ws_manager。
random.Random(seed) 產生 STEPS 步，每步隨機一種操作：
  connect      有／沒有 cid (cid 從 CIDS 挑，可重複＝同一人多分頁)、有／沒有名稱、舊頁面不帶 client
  disconnect   多半是還連著的，有時是已移除的 (endpoint 收到斷線時，連線可能早被 _drop 了)
  stall／break 讓一條連線卡住 (send 永遠不完成) 或壞掉 (send 丟例外)
  broadcast    status／bt_hub (要明確訂閱)／自訂主題 (只靠 "*")／presence (broadcast_presence)
  drop         _drop 1～3 條，混已不在的、偶爾同一條重複
  presence     呼叫 presence()
  subscribe    開關 bt_hub／"*"／自訂主題 (也會對已不在的連線呼叫)
  personal     send_personal (卡住的會逾時被移除；壞掉的只記 log、不移除)
  burst        同時跑兩個 broadcast 和一個 disconnect (asyncio.gather)
預期結果由測試自己的模型 (誰連著、cid、名稱、訂閱、正常／卡住／壞掉) 推出來，不看 ws_manager 內部狀態抄答案。
每步前把 presence_dirty 隨機設成 True／False (模擬 telemetry loop 剛清掉或還沒清)，每步後檢查：
  I1 active_connections＝模型裡連著的；clients、_send_locks 的 key 和 active_connections 一樣
  I2 subscriptions：每條連著的都有，而且追蹤的主題和模型一樣；多出來的 key 另記 (見 P196 xfail)
  I3 presence()：count＝不同 cid 數＋沒 cid 的連線數；名單 (cid、名稱取最早那個分頁、tabs、順序) 和模型一樣
  I4 tabs 加總＝連著的數目；被移除的連線不再算進 presence
  I5 presence_dirty：_drop／broadcast／send_personal 移除了還連著的 → True；其他情況 (含 _drop 已不在的) 不變
  I6 broadcast：正常且有訂閱的連線剛好收到這一則，沒訂閱的沒收到；有卡住的最多拖 SEND_TIMEOUT_S (＋排程餘裕)
  I7 每步 STEP_GUARD_S 秒內結束 (卡死＝失敗，不是永遠等)；整段不丟例外，事件迴圈沒有未處理的例外
  I8 結束時 _closing 清空、沒有殘留 task；被 _drop 的都收到 close(1011)，只是 disconnect 的沒被 close
  I9 已移除的連線 (disconnect 或 _drop) 之後不再收到任何訊息 (send_personal、broadcast 都不送)
P196 找到：_drop 一次移除兩條以上時，subscriptions 只 pop 最後一條 (縮排在 for 外面)；12-17 已修 (localnote)，xfail 拿掉。
Mac 上跑過 (Python 3.12)；未在 Windows／Pi 驗證。
"""
import asyncio
import functools
import json
import os
import random
import sys
import time
import types
from collections import Counter

import pytest

try:
    import fastapi  # noqa: F401
except ImportError:   # CI unit job 不裝 fastapi；ws_manager 只拿它當型別 (同 test_ws_manager.py)
    stub = types.ModuleType("fastapi")
    stub.WebSocket = object
    stub.WebSocketDisconnect = type("WebSocketDisconnect", (Exception,), {})
    sys.modules["fastapi"] = stub

import ws_manager as wm  # noqa: E402

SEEDS = (1, 7, 196, 20261217)
STEPS = 240
SEND_TIMEOUT = 0.05
SLACK_S = 1.0            # 排程餘裕：負載下也不會誤判；卡死的情況由 STEP_GUARD_S 抓
STEP_GUARD_S = 3.0
CIDS = ("aaa1", "bbb2", "ccc3")
NAMES = ("Andrew", "iPhone", "會議室", "", "👩‍💻")
GUEST = "訪客"
OPT_IN = frozenset({"bt_hub"})                          # 規格：bt_hub 要明確訂閱，"*" 不涵蓋
TRACKED = frozenset({"*", "status", "bt_hub", "custom_p196", "presence"})
DEFAULT_TRACKED = frozenset({"*", "status"})            # 規格：新連線預設有 "*" 和 status，沒有 bt_hub
TOPICS = ("status", "bt_hub", "custom_p196", "presence")
OPS = ("connect", "disconnect", "stall", "break", "broadcast", "drop", "presence", "subscribe", "personal", "burst")
WEIGHTS = (20, 10, 7, 7, 18, 10, 6, 6, 6, 6)


@pytest.fixture(autouse=True)
def _clear_pi5_env(monkeypatch):
    for k in list(os.environ):
        if k.startswith("PI5_"):
            monkeypatch.delenv(k, raising=False)


class FakeWS:
    def __init__(self, n):
        self.n, self.mode, self.close_hangs = n, "ok", False
        self.sent, self.closes = [], []

    def __repr__(self):
        return f"ws{self.n}({self.mode})"

    async def accept(self):
        pass

    async def send_text(self, payload):
        if self.mode == "broken":
            raise RuntimeError("connection reset")
        if self.mode == "stuck":
            await asyncio.Event().wait()   # 永遠不完成 (瀏覽器凍結、TCP 送出佇列塞滿)
        self.sent.append(payload)

    async def close(self, code=1000):
        self.closes.append(code)
        if self.close_hangs:
            await asyncio.Event().wait()   # _close_quietly 最多等 1 秒
        if self.mode == "broken":
            raise RuntimeError("close on reset socket")


class Conn:
    def __init__(self, ws, client):
        c = client or {}
        self.ws, self.cid = ws, c.get("cid") or ""
        self.name = c.get("name") or GUEST
        self.subs = set(DEFAULT_TRACKED)


class Model:
    def __init__(self):
        self.live = {}          # ws → Conn，依連線先後 (dict 保留插入順序)
        self.gone = []          # 移除過的 (不管哪種方式)
        self.dropped = set()    # 被 _drop／broadcast／send_personal 移除的：應收到 close(1011)
        self.disconnected = set()
        self.close_either = set()   # burst 裡同時被 disconnect 又是壞的：誰先跑看排程，close 與否都接受
        self.all = []               # 建立過的每一條

    def targets(self, topic):
        return [c for c in self.live.values() if topic in c.subs or (topic not in OPT_IN and "*" in c.subs)]

    def people(self):
        out = {}
        for c in self.live.values():
            key = c.cid or ("guest", id(c.ws))
            if key not in out:
                out[key] = {"cid": c.cid, "name": c.name, "tabs": 0}
            out[key]["tabs"] += 1
        return list(out.values())

    def remove(self, ws, dropped):
        c = self.live.pop(ws)
        self.gone.append(ws)
        (self.dropped if dropped else self.disconnected).add(ws)
        return c


def _payload(event, data):
    return json.dumps({"type": event, "data": data}, ensure_ascii=False)


def _check(m, model, where, leaks):
    """I1～I4；失敗訊息帶 seed／步數／操作。subscriptions 多出來的 key 記進 leaks (不在這裡判失敗)。"""
    live = set(model.live)
    act = set(m.active_connections)
    assert act == live, f"{where} I1 active {sorted(map(repr, act))} != 模型 {sorted(map(repr, live))}"
    assert set(m.clients) == act, f"{where} I1 clients key {sorted(map(repr, m.clients))} != active"
    assert set(m._send_locks) == act, f"{where} I1 _send_locks key {sorted(map(repr, m._send_locks))} != active"
    for ws, c in model.live.items():
        assert ws in m.subscriptions, f"{where} I2 連著的 {ws!r} 沒有 subscriptions"
        assert m.subscriptions[ws] & TRACKED == c.subs, f"{where} I2 {ws!r} 訂閱 {m.subscriptions[ws] & TRACKED} != {c.subs}"
    extra = set(m.subscriptions) - act
    if extra:
        leaks.append((where, sorted(map(repr, extra))))
    p = m.presence()
    want = model.people()
    assert p["clients"] == want, f"{where} I3 presence {p['clients']} != 模型 {want}"
    assert p["count"] == len({c.cid for c in model.live.values() if c.cid}) + sum(1 for c in model.live.values() if not c.cid), f"{where} I3 count"
    assert sum(x["tabs"] for x in p["clients"]) == len(live), f"{where} I4 tabs 加總"


async def _scenario(seed, steps):
    rng = random.Random(seed)
    loop = asyncio.get_running_loop()
    loop_errors = []
    loop.set_exception_handler(lambda _l, ctx: loop_errors.append(ctx.get("message") or repr(ctx.get("exception"))))
    m = wm.ConnectionManager()
    model = Model()
    ops, leaks, n_ws = Counter(), [], 0
    stuck_bcasts = []

    def pick_any():
        pool = list(model.live) + model.gone[-6:]
        return rng.choice(pool) if pool else None

    for step in range(steps):
        op = rng.choices(OPS, WEIGHTS)[0]
        if op in ("disconnect", "stall", "break", "drop", "personal", "subscribe", "burst") and not model.live and not model.gone:
            op = "connect"
        if op == "connect" and len(model.live) >= 12:
            op = "disconnect"
        ops[op] += 1
        before = rng.random() < 0.5
        m.presence_dirty = before
        sent0 = {ws: len(ws.sent) for ws in model.all}   # 已移除的也要看：不能再收到任何東西
        live0 = set(model.live)
        burst_d = None
        expect_dirty = before
        dirty_either = False
        delivered = {}          # ws → 這步應該收到的 payload 清單 (順序不拘)
        stuck_hit = False
        where = f"seed={seed} step={step} op={op}"

        if op == "connect":
            n_ws += 1
            ws = FakeWS(n_ws)
            model.all.append(ws)
            kind = rng.randrange(6)
            client = [None, {}, {"cid": rng.choice(CIDS)}, {"cid": rng.choice(CIDS), "name": rng.choice(NAMES)},
                      {"cid": "", "name": rng.choice(NAMES)}, {"name": rng.choice(NAMES)}][kind]
            coro = m.connect(ws, client)
            model.live[ws] = Conn(ws, client)
        elif op == "disconnect":
            ws = rng.choice(list(model.live)) if model.live and rng.random() < 0.8 else pick_any()
            coro = m.disconnect(ws)
            if ws in model.live:
                model.remove(ws, dropped=False)
        elif op in ("stall", "break"):
            pool = [w for w in model.live if w.mode == "ok"] or list(model.live) or model.gone
            ws = rng.choice(pool)
            ws.mode = "stuck" if op == "stall" else "broken"
            ws.close_hangs = op == "stall" and rng.random() < 0.3
            coro = None
        elif op == "broadcast":
            topic = rng.choice(TOPICS)
            tg = model.targets(topic)
            dead = [c.ws for c in tg if c.ws.mode != "ok"]
            stuck_hit = any(w.mode == "stuck" for w in dead)
            if topic == "presence":
                pay = _payload("presence", {"count": len(model.people()), "clients": model.people()})
                coro = m.broadcast_presence()
            else:
                data = {"seed": seed, "step": step, "t": topic}
                pay = _payload(topic, data)
                coro = m.broadcast(topic, data)
            for c in tg:
                if c.ws.mode == "ok":
                    delivered[c.ws] = [pay]
            for w in dead:
                model.remove(w, dropped=True)
            expect_dirty = before or bool(dead)
        elif op == "drop":
            k = rng.randint(1, 3)
            conns = [pick_any() for _ in range(k)]
            if rng.random() < 0.15:
                conns.append(conns[0])                         # 同一條重複
            coro = m._drop(conns, "p196")
            live_in = [w for w in dict.fromkeys(conns) if w in model.live]
            for w in live_in:
                model.remove(w, dropped=True)
            expect_dirty = before or bool(live_in)
        elif op == "presence":
            coro = None   # 每步後 _check 都會呼叫 presence()；這裡另外多呼叫一次，確認連續呼叫不改狀態
            m.presence()
        elif op == "subscribe":
            ws = pick_any()
            topic = rng.choice(("bt_hub", "*", "custom_p196", "status"))
            enable = rng.random() < 0.5
            m.subscribe(ws, topic, enable)
            coro = None
            if ws in model.live:
                (model.live[ws].subs.add if enable else model.live[ws].subs.discard)(topic)
        elif op == "personal":
            ws = rng.choice(list(model.live)) if model.live and rng.random() < 0.85 else pick_any()
            data = {"seed": seed, "step": step}
            coro = m.send_personal(ws, "status", data)
            if ws in model.live:
                if ws.mode == "ok":
                    delivered[ws] = [_payload("status", data)]
                elif ws.mode == "stuck":
                    stuck_hit = True
                    model.remove(ws, dropped=True)
                    expect_dirty = True
                # broken：send_personal 只記 log，連線保留
        else:   # burst：兩個 broadcast 和一個 disconnect 同時跑
            t1, t2 = rng.choice(TOPICS[:3]), rng.choice(TOPICS[:3])
            d = burst_d = rng.choice(list(model.live)) if model.live else None
            d1, d2 = {"seed": seed, "step": step, "k": 1}, {"seed": seed, "step": step, "k": 2}
            p1, p2 = _payload(t1, d1), _payload(t2, d2)
            tg1, tg2 = model.targets(t1), model.targets(t2)
            dead = {c.ws for c in tg1 + tg2 if c.ws.mode != "ok" and c.ws is not d}
            stuck_hit = any(c.ws.mode == "stuck" for c in tg1 + tg2)
            for c, p in [(c, p1) for c in tg1] + [(c, p2) for c in tg2]:
                if c.ws.mode == "ok" and c.ws is not d:
                    delivered.setdefault(c.ws, []).append(p)
            d_dead_target = d is not None and d.mode != "ok" and any(c.ws is d for c in tg1 + tg2)
            coros = [m.broadcast(t1, d1), m.broadcast(t2, d2)] + ([m.disconnect(d)] if d is not None else [])
            coro = asyncio.gather(*coros)
            for w in dead:
                model.remove(w, dropped=True)
            if d is not None:
                model.remove(d, dropped=False)
            expect_dirty = before or bool(dead)
            dirty_either = not dead and d_dead_target   # d 被 disconnect 和 _drop 誰先，排程決定：兩種都接受
            if d_dead_target:
                model.close_either.add(d)

        t0 = time.monotonic()
        if coro is not None:
            try:
                await asyncio.wait_for(coro, STEP_GUARD_S)
            except asyncio.TimeoutError:
                pytest.fail(f"{where} I7 這步超過 {STEP_GUARD_S}s (卡死)")
        elapsed = time.monotonic() - t0

        _check(m, model, where, leaks)
        if dirty_either:
            assert m.presence_dirty in (before, True), f"{where} I5"
        else:
            assert m.presence_dirty is expect_dirty, f"{where} I5 presence_dirty={m.presence_dirty} 預期 {expect_dirty} (步前 {before})"
        for ws, n0 in sent0.items():
            got = ws.sent[n0:]
            want = delivered.get(ws, [])
            if ws is burst_d and ws.mode == "ok":
                assert len(got) <= 2, f"{where} I6 {ws!r} 收到 {got}"
                continue   # 同時被 disconnect 的那條：收不收得到看排程
            tag = "I6" if ws in live0 else "I9"
            assert sorted(got) == sorted(want), f"{where} {tag} {ws!r} 收到 {got} 預期 {want}"
        if op in ("broadcast", "personal", "burst"):
            assert elapsed < SEND_TIMEOUT + SLACK_S, f"{where} I6 拖了 {elapsed:.3f}s"
            if stuck_hit:
                stuck_bcasts.append(elapsed)

    for _ in range(300):                       # 卡住的 close 最多 1 秒 (_close_quietly)
        if not m._closing:
            break
        await asyncio.sleep(0.01)
    assert not m._closing, f"seed={seed} I8 _closing 沒清空：{len(m._closing)}"
    await asyncio.sleep(0)
    rest = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
    assert not rest, f"seed={seed} I8 殘留 task：{rest}"
    for ws in model.dropped:
        assert ws.closes and set(ws.closes) == {1011}, f"seed={seed} I8 {ws!r} 被移除卻沒 close(1011)：{ws.closes}"
    for ws in model.disconnected - model.dropped - model.close_either:
        assert ws.closes == [], f"seed={seed} I8 只是 disconnect 的 {ws!r} 被 close 了：{ws.closes}"
    assert not loop_errors, f"seed={seed} I7 事件迴圈有未處理的例外：{loop_errors}"
    return {"seed": seed, "steps": steps, "ops": dict(ops), "connections": n_ws, "leaks": leaks,
            "stuck_waits": len(stuck_bcasts), "max_stuck_wait": max(stuck_bcasts, default=0.0)}


@functools.lru_cache(maxsize=None)
def run_seed(seed, steps=STEPS):
    """每個 seed 只跑一次 (兩個測試共用結果)；自己換回 SEND_TIMEOUT_S 和 wm.time，不靠 monkeypatch 的範圍。"""
    clock = iter(range(1, 10 ** 9))
    old_timeout, old_time = wm.SEND_TIMEOUT_S, wm.time
    wm.SEND_TIMEOUT_S = SEND_TIMEOUT
    wm.time = types.SimpleNamespace(time=lambda: 1797400000.0 + next(clock))   # since 每次連線嚴格遞增
    try:
        return asyncio.run(_scenario(seed, steps))
    finally:
        wm.SEND_TIMEOUT_S, wm.time = old_timeout, old_time


@pytest.mark.parametrize("seed", SEEDS, ids=[f"s{s}" for s in SEEDS])
def test_fuzz_presence_and_drop(seed):
    r = run_seed(seed)
    assert r["steps"] >= 200
    for op in OPS:
        assert r["ops"].get(op, 0) > 0, f"seed={seed} 沒跑到 {op}：{r['ops']}"


@pytest.mark.parametrize("seed", SEEDS, ids=[f"s{s}" for s in SEEDS])
def test_fuzz_subscriptions_keys_in_sync(seed):
    r = run_seed(seed)
    assert r["leaks"] == [], f"seed={seed} subscriptions 有已移除的連線：第一次 {r['leaks'][0]}，共 {len(r['leaks'])} 步"


@pytest.mark.parametrize("how", ["drop", "broadcast"])
def test_drop_two_live_connections_clears_all_subscriptions(how):
    """最短重現：連兩條 → 一次移除兩條 (_drop 兩條，或 broadcast 時兩條都壞) → subscriptions 應該空，實際留一條。"""
    async def scenario():
        m = wm.ConnectionManager()
        a, b = FakeWS(1), FakeWS(2)
        await m.connect(a, {"cid": "aaa1", "name": "A"})
        await m.connect(b, {"cid": "bbb2", "name": "B"})
        if how == "drop":
            await m._drop([a, b], "p196")
        else:
            a.mode = b.mode = "broken"
            await m.broadcast("status", {"n": 1})
        await asyncio.sleep(0)
        return m

    m = asyncio.run(scenario())
    assert not m.active_connections and not m.clients and not m._send_locks
    assert set(m.subscriptions) == set(), f"留下 {list(m.subscriptions)}"


def test_many_stuck_connections_cost_one_timeout(monkeypatch):
    """8 條卡住＋2 條正常：broadcast 並行送出，只拖一個 SEND_TIMEOUT_S (一條一條送會拖 8 倍)。"""
    monkeypatch.setattr(wm, "SEND_TIMEOUT_S", 0.2)

    async def scenario():
        m = wm.ConnectionManager()
        good = [FakeWS(i) for i in range(2)]
        stuck = [FakeWS(10 + i) for i in range(8)]
        for w in good + stuck:
            await m.connect(w, {"cid": f"c{w.n}"})
        for w in stuck:
            w.mode = "stuck"
        t0 = time.monotonic()
        await asyncio.wait_for(m.broadcast("status", {"n": 1}), STEP_GUARD_S)   # 沒逾時的話 3 秒內失敗，不卡
        el = time.monotonic() - t0
        for _ in range(200):
            if not m._closing:
                break
            await asyncio.sleep(0.01)
        return m, good, el

    m, good, el = asyncio.run(scenario())
    assert 0.15 <= el < 0.2 * 3, el
    assert all(len(w.sent) == 1 for w in good)
    assert m.presence()["count"] == 2 and m.presence_dirty is True and not m._closing


def test_drop_same_connection_twice_closes_once():
    """P196 O2：同一條連線在 _drop 的清單裡重複，只移除、close 一次。"""
    async def scenario():
        m = wm.ConnectionManager()
        a = FakeWS(1)
        await m.connect(a, {"cid": "aaa1", "name": "A"})
        await m._drop([a, a], "p196-o2")
        for _ in range(200):
            if not m._closing:
                break
            await asyncio.sleep(0.01)
        return m, a

    m, a = asyncio.run(scenario())
    assert not m.active_connections and len(a.closes) == 1


def test_presence_guest_key_never_collides_with_cid():
    """P196 O1：沒帶 cid 的連線 key 不會和某個人的 cid 撞名 (原本 f"ws{id}")。"""
    async def scenario():
        m = wm.ConnectionManager()
        guest = FakeWS(1)
        await m.connect(guest, {"cid": "", "name": "訪客"})
        sneaky = FakeWS(2)
        await m.connect(sneaky, {"cid": f"ws{id(guest)}", "name": "B"})
        return m

    p = asyncio.run(scenario()).presence()
    assert p["count"] == 2 and sorted(c["name"] for c in p["clients"]) == ["B", "訪客"]
