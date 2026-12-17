"""多人同時連線 (12-16 Andrew：盒子可以多人同時開網頁，多人同時按會出問題)。

- 誰在操作：網頁每個請求帶 X-LN-Client (瀏覽器隨機 id) 與 X-LN-Client-Name (顯示名稱，URL 編碼)；
  WebSocket 用 query ?cid=&name=。腳本、舊頁面 (/bak01) 不帶 → 名稱「訪客」，照舊可以操作。
- 動態通知：錄音開始／取消／提前結束、改設定時廣播 WebSocket "activity"，其他人的網頁顯示是誰做了什麼、重讀設定。
- 同一個工作只做一次 (single flight)：兩個人同時按同一個翻譯，第二個等第一個的結果，不重複占 LLM。
"""
from __future__ import annotations

import asyncio
import logging
import re
import time
import unicodedata
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Dict, Hashable, Mapping, Optional, Set
from urllib.parse import unquote

_log = logging.getLogger(__name__)

GUEST_NAME = "訪客"
NAME_MAX = 24
_CID_RE = re.compile(r"^[A-Za-z0-9_-]{1,40}$")
# 名稱會顯示在別人的網頁上 (頁首名單、「這場由 ○○ 開始」、提示)：拿掉 C0／DEL／C1 控制字元、<>，
# 以及會讓顯示順序或內容騙人的字元 (12-17 P194 Mac 抽查)：雙向控制 (U+061C、U+200E／200F、U+202A–202E、U+2066–2069)、
# 行／段分隔 (U+2028／2029)、零寬空白 (U+200B) 與 BOM (U+FEFF)。ZWJ／ZWNJ (U+200C／200D) 保留：emoji 組合與部分文字要用。
# 落單的 surrogate (U+D800–DFFF) 也拿掉：和網頁一致，且進到 JSON 以 UTF-8 送出時會丟 UnicodeEncodeError (12-17)。
# 看不見的格式字元 (U+00AD、U+180E、U+2060–2064、U+206A–206F、U+FFF9–FFFB) 與畫出來是空白的字 (U+115F、U+1160、U+3164、U+FFA0、
# U+2800) 也拿掉，只用這些字當名稱會變成「這場錄音是  開始的」(12-17 subclaude 審)。tag 字元 (U+E0020–E007F) 旗子 emoji 要用，不擋。
_CTRL_RE = re.compile(r"[\x00-\x1f\x7f-\x9f<>\u061c\u200b\u200e\u200f\u2028-\u202e\u2066-\u2069\ufeff\u00ad\u115f\u1160\u180e\u2060-\u2064\u206a-\u206f\u2800\u3164\uffa0\ufff9-\ufffb\ud800-\udfff]")


@dataclass(frozen=True)
class Who:
    cid: str = ""
    name: str = GUEST_NAME

    def as_dict(self) -> Dict[str, str]:
        return {"cid": self.cid, "name": self.name}


def clean_cid(raw: Optional[str]) -> str:
    """前後空白先去掉 (12-17 決定：' abc ' 也算 abc；瀏覽器產生的 id 本來就沒有空白)，再只收 [A-Za-z0-9_-]{1,40}。"""
    raw = (raw or "").strip()
    return raw if _CID_RE.match(raw) else ""


_REPLACEMENT = chr(0xFFFD)


def _has_visible(name: str) -> bool:
    """有沒有看得見的字：組合記號 (M*)、格式字元 (Cf)、空白 (Z*) 以外的字。網頁 LN_CLIENT 的 clean() 用同一套 (Unicode 類別 M、Cf、Z)。"""
    return any(unicodedata.category(c)[0] not in "MZ" and unicodedata.category(c) != "Cf" for c in name)


def clean_name(raw: Optional[str], encoded: bool = True) -> str:
    """URL 解碼、拿掉控制字元、<> 與雙向／零寬等騙人字元 (_CTRL_RE)、最多 NAME_MAX 字；空的回「訪客」。
    encoded=False：raw 已經解碼過 (Starlette 的 query_params)，不再 unquote；否則名稱裡的「%41」會被解成「A」(12-17 subclaude 審)。"""
    if not encoded:
        name = raw or ""
        if _REPLACEMENT in name:     # Starlette 把無效的 % 序列換成 U+FFFD：當解碼失敗，和標頭那條一樣回訪客 (12-17 subclaude 複查)
            name = ""
    else:
        try:
            name = unquote(raw or "", errors="strict")
        except UnicodeDecodeError:
            name = ""
    name = _CTRL_RE.sub("", name).strip()[:NAME_MAX].strip()
    if not _has_visible(name):       # 只剩 tag 字元、異體字選擇符、組合記號這類看不見的字 (12-17 subclaude 複查)
        return GUEST_NAME
    return name


def who_from(mapping: Optional[Mapping[str, str]], cid_key: str = "x-ln-client", name_key: str = "x-ln-client-name",
             encoded: bool = True) -> Who:
    """從 HTTP headers (Starlette Headers 不分大小寫；名稱是網頁 encodeURIComponent 過的) 或
    WebSocket query params (Starlette 已解碼一次 → 傳 encoded=False) 取出 Who。"""
    if mapping is None:
        return Who()
    return Who(cid=clean_cid(mapping.get(cid_key)), name=clean_name(mapping.get(name_key), encoded=encoded))


# ---- 動態通知 (WebSocket "activity") ----
_pending: Set["asyncio.Task[None]"] = set()   # event loop 對 task 只有弱參照，留住到送完


def activity_payload(kind: str, who: Who, **extra: Any) -> Dict[str, Any]:
    return {"kind": kind, "by": who.name, "by_cid": who.cid, "ts": round(time.time(), 3), **extra}


def announce(kind: str, who: Who, **extra: Any) -> None:
    """廣播一筆動態給所有網頁；不等送完 (卡住的分頁最多拖 ws_manager.SEND_TIMEOUT_S，不拖慢 API 回應)。"""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        _log.debug("announce(%s) 不在 event loop，略過 (只給 async 端點用)", kind)
        return
    from ws_manager import ws_manager
    task = loop.create_task(ws_manager.broadcast("activity", activity_payload(kind, who, **extra)))
    _pending.add(task)
    task.add_done_callback(_pending.discard)


# ---- 同一個工作只做一次 ----
_inflight: Dict[Hashable, "asyncio.Future[Any]"] = {}


def _consume(fut: "asyncio.Future[Any]") -> None:
    if not fut.cancelled():
        fut.exception()   # 沒有人在等時也取走例外，避免 "exception was never retrieved"


async def single_flight(key: Hashable, factory: Callable[[], Awaitable[Any]]) -> Any:
    """同一個 key 正在做時，後來的呼叫等同一份結果 (成功或例外都一樣)，不再做一次。"""
    fut = _inflight.get(key)
    if fut is not None:
        return await asyncio.shield(fut)
    fut = asyncio.get_running_loop().create_future()
    fut.add_done_callback(_consume)
    _inflight[key] = fut
    try:
        result = await factory()
    except asyncio.CancelledError:
        fut.cancel()
        raise
    except Exception as exc:
        fut.set_exception(exc)
        raise
    else:
        fut.set_result(result)
        return result
    finally:
        _inflight.pop(key, None)


def inflight_count() -> int:
    return len(_inflight)
