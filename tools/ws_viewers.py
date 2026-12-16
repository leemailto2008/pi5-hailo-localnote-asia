"""12-16 晚：多人同時看網頁時，藍牙實錄會不會受影響。
開 N 個「旁觀者」：每個一條 WebSocket (/ws/status?cid=&name=，和網頁一樣) 收推播，錄音／整理中每 2.5 s 打一次 /api/status
(網頁 poll() 的雙軌保險)，其他時候每 10 s 一次。跑 minutes 分鐘後印每人收到的訊息數、HTTP 次數與錯誤。
usage: python ws_viewers.py <N> <minutes> [host]
"""
import asyncio
import json
import sys
import time
import urllib.parse

import aiohttp

N = int(sys.argv[1])
MINUTES = float(sys.argv[2])
HOST = sys.argv[3] if len(sys.argv) > 3 else "192.168.50.228:8000"


async def viewer(k: int, stats: dict) -> None:
    cid, name = f"viewer{k}", f"旁觀{k}"
    url = f"ws://{HOST}/ws/status?cid={cid}&name={urllib.parse.quote(name)}"
    st = stats[k] = {"msgs": 0, "types": {}, "http": 0, "http_err": 0, "ws_err": 0, "state": ""}
    end = time.time() + MINUTES * 60
    headers = {"X-LN-Client": cid, "X-LN-Client-Name": urllib.parse.quote(name)}
    async with aiohttp.ClientSession(headers=headers) as sess:
        async def poll():
            while time.time() < end:
                try:
                    async with sess.get(f"http://{HOST}/api/status", timeout=aiohttp.ClientTimeout(total=8)) as r:
                        d = await r.json()
                        st["http"] += 1
                        st["state"] = d.get("state", "")
                except (aiohttp.ClientError, asyncio.TimeoutError, json.JSONDecodeError):
                    st["http_err"] += 1
                await asyncio.sleep(2.5 if st["state"] in ("recording", "processing") else 10)

        async def listen():
            while time.time() < end:
                try:
                    async with sess.ws_connect(url, heartbeat=20) as ws:
                        while time.time() < end:
                            try:
                                msg = await ws.receive(timeout=5)
                            except asyncio.TimeoutError:
                                continue
                            if msg.type != aiohttp.WSMsgType.TEXT:
                                break
                            t = json.loads(msg.data).get("type", "?")
                            st["msgs"] += 1
                            st["types"][t] = st["types"].get(t, 0) + 1
                except (aiohttp.ClientError, asyncio.TimeoutError):
                    st["ws_err"] += 1
                    await asyncio.sleep(2)

        await asyncio.gather(poll(), listen())


async def main() -> None:
    stats: dict = {}
    t0 = time.time()
    await asyncio.gather(*(viewer(k, stats) for k in range(1, N + 1)))
    print(f"VIEWERS {N} 人 {round((time.time() - t0) / 60, 1)} 分")
    for k in sorted(stats):
        s = stats[k]
        print(f"  旁觀{k}: WS 訊息 {s['msgs']} {s['types']} HTTP {s['http']} (錯 {s['http_err']}) WS 重連 {s['ws_err']}")


asyncio.run(main())
