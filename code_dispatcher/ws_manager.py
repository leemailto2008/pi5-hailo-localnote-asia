# code_dispatcher/ws_manager.py
"""
WebSocket Connection Manager for LocalNote
Handles real-time status push, client subscriptions, and broadcast distribution.
"""

import asyncio
import json
import logging
import time
from typing import Set, Dict, Any, Optional
from fastapi import WebSocket
_log = logging.getLogger(__name__)

logger = logging.getLogger("ws_manager")

# 2026-10-28 4 小時 e2e 實測：一個被瀏覽器凍結的分頁不再讀取 WebSocket，伺服器送出佇列卡住 192 KB，
# 而 broadcast() 的 await send_text() 沒有逾時 → 會議紀要流程在推送進度時永久卡住 (卡了 1 小時)。
# 每次送出最多等 SEND_TIMEOUT_S，逾時就視為斷線並移除，其他客戶端與呼叫端都不再被拖住。
SEND_TIMEOUT_S = 3.0
# 只送給明確訂閱的主題："*" 不涵蓋。bt_hub＝藍牙中心詳細狀態 (每 1.5 s)，只有開著藍牙中心的分頁送 subscribe_bt_hub。
# 2026-11-23 修正：原本每個連線預設有 "*"，bt_hub 送給所有分頁，取消訂閱也沒作用。
OPT_IN_TOPICS = frozenset({"bt_hub"})


class ConnectionManager:
    """Singleton manager controlling active WebSocket sessions and telemetry broadcasts."""

    def __init__(self):
        self.active_connections: Set[WebSocket] = set()
        self.subscriptions: Dict[WebSocket, Set[str]] = {}
        self._send_locks: Dict[WebSocket, asyncio.Lock] = {}
        self._lock = asyncio.Lock()
        # 關閉逾時連線的背景 task：event loop 對 task 只有弱參照，不留住的話可能還沒關完就被回收 (N8，asyncio 文件的警告)
        self._closing: Set["asyncio.Task[None]"] = set()
        # 每個連線是誰 (12-16 多人同時連線)：{"cid", "name", "since"}；網頁用 /ws/status?cid=&name= 帶，舊頁面沒帶＝訪客
        self.clients: Dict[WebSocket, Dict[str, Any]] = {}
        # 逾時被移除 (_drop) 後人數變了但沒有廣播：main.ws_telemetry_loop 下一輪 (1.5 s 內) 看到就補廣播 presence
        self.presence_dirty = False

    async def connect(self, websocket: WebSocket, client: Optional[Dict[str, Any]] = None):
        await websocket.accept()
        async with self._lock:
            self.active_connections.add(websocket)
            self.clients[websocket] = {"cid": "", "name": "訪客", **(client or {}), "since": time.time()}
            self._send_locks[websocket] = asyncio.Lock()
            self.subscriptions[websocket] = {
                "*", "system", "status", "bt", "vu",
                "audio_ready", "transcript_stream", "transcript_ready", "summary_stream"
            }
        logger.info(f"[WS] Client connected. Active clients: {len(self.active_connections)}")

    async def disconnect(self, websocket: WebSocket):
        async with self._lock:
            self.active_connections.discard(websocket)
            self.clients.pop(websocket, None)
            self._send_locks.pop(websocket, None)
            self.subscriptions.pop(websocket, None)
        logger.info(f"[WS] Client disconnected. Active clients: {len(self.active_connections)}")

    def presence(self) -> Dict[str, Any]:
        """目前連線的人：同一個 cid (同一個瀏覽器開多個分頁) 只算一次；沒帶 cid 的每個連線各算一位訪客。
        逾時被移除 (_drop) 的連線不在 broadcast 裡再 broadcast，只標記 presence_dirty，由 telemetry loop 補廣播。"""
        people: Dict[str, Dict[str, Any]] = {}
        for ws, info in sorted(self.clients.items(), key=lambda kv: kv[1].get("since", 0.0)):
            if ws not in self.active_connections:
                continue
            # 沒帶 cid 的連線用 ("ws", id) 當 key：cid 是字串，不會和它撞名 (原本 f"ws{id}" 理論上可撞，P196 O1)
            key = ("cid", info["cid"]) if info.get("cid") else ("ws", id(ws))
            if key not in people:
                people[key] = {"cid": info.get("cid", ""), "name": info.get("name") or "訪客", "tabs": 0}
            people[key]["tabs"] += 1
        return {"count": len(people), "clients": list(people.values())}

    async def broadcast_presence(self) -> None:
        await self.broadcast("presence", self.presence())

    def subscribe(self, websocket: WebSocket, topic: str, enable: bool = True):
        if websocket in self.subscriptions:
            if enable:
                self.subscriptions[websocket].add(topic)
            else:
                self.subscriptions[websocket].discard(topic)

    async def _send(self, websocket: WebSocket, payload: str) -> None:
        """送出單一訊息；同一連線的送出以鎖排序，含等鎖在內最多 SEND_TIMEOUT_S 秒 (逾時 raise asyncio.TimeoutError)。"""
        lock = self._send_locks.get(websocket)

        async def _do():
            if lock:
                async with lock:
                    await websocket.send_text(payload)
            else:
                await websocket.send_text(payload)

        await asyncio.wait_for(_do(), SEND_TIMEOUT_S)

    async def _drop(self, connections, reason: str = "") -> None:
        async with self._lock:
            # 已移除的不重複處理；同一條在清單裡重複時只處理一次 (不 close 兩次，P196 O2)
            connections = list(dict.fromkeys(ws for ws in connections if ws in self.active_connections))
            for ws in connections:
                self.active_connections.discard(ws)
                self.clients.pop(ws, None)
                self._send_locks.pop(ws, None)
                self.subscriptions.pop(ws, None)   # 原本在迴圈外：一次移除 N 條只清最後一條 (P196，12-17)
            if connections:
                self.presence_dirty = True
        if not connections:
            return
        for ws in connections:
            task = asyncio.create_task(self._close_quietly(ws))
            self._closing.add(task)
            task.add_done_callback(self._closing.discard)
        logger.warning(f"[WS] Dropped {len(connections)} unresponsive client(s) ({reason}). Active clients: {len(self.active_connections)}")

    @staticmethod
    async def _close_quietly(websocket: WebSocket) -> None:
        try:
            await asyncio.wait_for(websocket.close(code=1011), 1.0)
        except Exception as _exc:
            _log.debug("ws_manager.py:85 略過：%s", _exc)

    async def send_personal(self, websocket: WebSocket, event_type: str, data: Any):
        if websocket not in self.active_connections:   # 已因逾時被移除的連線不再送 (避免每次都再卡 SEND_TIMEOUT_S)
            return
        try:
            payload = json.dumps({"type": event_type, "data": data}, ensure_ascii=False)
            await self._send(websocket, payload)
        except asyncio.TimeoutError:
            await self._drop([websocket], f"send timeout {SEND_TIMEOUT_S:g}s")
        except Exception as e:
            logger.warning(f"[WS] Failed to send to single client: {e}")

    async def broadcast(self, event_type: str, data: Any, topic: Optional[str] = None):
        """Broadcast payload to all subscribed connected clients serialized non-blockingly."""
        if not self.active_connections:
            return

        payload = json.dumps({"type": event_type, "data": data}, ensure_ascii=False)
        target_topic = topic or event_type
        wildcard_ok = target_topic not in OPT_IN_TOPICS

        # Snapshot current connections
        async with self._lock:
            targets = [
                ws for ws in self.active_connections
                if target_topic in self.subscriptions.get(ws, set())
                or (wildcard_ok and "*" in self.subscriptions.get(ws, set()))
            ]

        if not targets:
            return

        # 各客戶端並行送出：一個卡住的連線最多拖 SEND_TIMEOUT_S，且不影響其他連線
        results = await asyncio.gather(*(self._send(ws, payload) for ws in targets), return_exceptions=True)
        dead_connections = [ws for ws, r in zip(targets, results) if isinstance(r, BaseException)]
        if dead_connections:
            reasons = sorted({f"send timeout {SEND_TIMEOUT_S:g}s" if isinstance(r, asyncio.TimeoutError) else type(r).__name__
                              for r in results if isinstance(r, BaseException)})
            await self._drop(dead_connections, ", ".join(reasons))


# Global singleton instance
ws_manager = ConnectionManager()
