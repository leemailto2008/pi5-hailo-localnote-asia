# f:\12_prj_raspi5\code_dispatcher\hotspot_controller.py
"""
High-Reliability Atomic Hotspot Controller with Auto-Fallback Watchdog.
Prevents Raspberry Pi 5 from being bricked, trapped in offline state, or permanently disconnected.
"""

import os
import time
import subprocess
import threading
import logging
_log = logging.getLogger(__name__)

AP_PROFILE = "Pi5-Hotspot"
# 熱點頻段：先 5 GHz ch36，開不起來 (國家碼、驅動) 再用 2.4 GHz ch6。11-27 Andrew：熱點改 5G。
# 依據：.229 熱點 2.4 GHz ch6 時藍牙耳麥 SCO 到達只有 62–84%（Pi 5 的 CYW43455 Wi-Fi 與藍牙共用 2.4 GHz），
# .228 家用 5 GHz 同音檔 100%。
AP_BANDS = (("a", "36"), ("bg", "6"))
WATCHDOG_SCRIPT = "/home/pi/code_dispatcher/hotspot_watchdog.py"

NFT_GUARD_FILE = "/etc/nftables.hotspot_guard.nft"

def find_sta_profile() -> str:
    """離開熱點時要連回去的 Wi-Fi 設定檔 (執行時問 nmcli)；沒有存過、問不到回空字串。"""
    try:
        from hotspot_watchdog import parse_sta_profiles   # 與 watchdog 同一套規則 (2026-11-23："ap" 子字串誤判)
        res = subprocess.run(["nmcli", "-t", "-f", "NAME,TYPE", "connection", "show"], capture_output=True, text=True, timeout=5)
        profiles = parse_sta_profiles(res.stdout)
        if profiles:
            return profiles[0]
    except Exception as _exc:
        _log.debug("hotspot_controller.py:31 略過：%s", _exc)
    return ""

def enable_hotspot_guard():
    """Apply kernel-level nftables guard if file exists."""
    if os.path.exists(NFT_GUARD_FILE):
        try:
            subprocess.run(["sudo", "nft", "-f", NFT_GUARD_FILE], capture_output=True, timeout=5)
            print("[HotspotController] Applied kernel HotspotGuard.")
        except Exception as e:
            print(f"[HotspotController] Failed to apply HotspotGuard: {e}")

def disable_hotspot_guard():
    """Remove hotspot nftables guard when switching back to home Wi-Fi."""
    try:
        subprocess.run(["sudo", "nft", "delete", "table", "inet", "hotspot_guard"], capture_output=True, timeout=5)
        print("[HotspotController] Removed HotspotGuard.")
    except Exception as e:
        _log.debug("hotspot_controller.py:49 略過：%s", e)

def bring_up_ap() -> subprocess.CompletedProcess:
    """依 AP_BANDS 順序設定頻段並開熱點，第一個成功就停；全部失敗回傳最後一次的結果。"""
    res = None
    for band, channel in AP_BANDS:
        print(f"[HotspotController] Bringing up AP on band {band} channel {channel}...")
        # 逾時 (國家碼、驅動卡住) 當成這個頻段失敗、試下一個 (P1：原本 TimeoutExpired 往外拋，不試 2.4 GHz，
        # switch_to_ap 的執行緒也結束、不退回家用 Wi-Fi)
        try:
            subprocess.run(["sudo", "nmcli", "connection", "modify", AP_PROFILE,
                            "802-11-wireless.band", band, "802-11-wireless.channel", channel], capture_output=True, timeout=10)
            res = subprocess.run(["sudo", "nmcli", "connection", "up", AP_PROFILE], capture_output=True, text=True, timeout=25)
        except (subprocess.TimeoutExpired, OSError) as e:
            res = subprocess.CompletedProcess(["nmcli", "connection", "up", AP_PROFILE], 124, "", f"timeout/error: {e}")
        if res.returncode == 0:
            return res
        print(f"[HotspotController] AP on band {band} failed: {res.stderr.strip()}")
    return res


def switch_to_ap(timeout_sec: int = 180):
    """
    Safely switch to AP mode with Fail-Safe Watchdog protection and HotspotGuard.
    """
    def _worker():
        time.sleep(1.0)
        target_sta = find_sta_profile()
        print(f"[HotspotController] Spawning fail-safe watchdog (timeout={timeout_sec}s)...")
        subprocess.Popen(["sudo", "python3", WATCHDOG_SCRIPT, "--timeout", str(timeout_sec)])
        time.sleep(0.5)

        res = bring_up_ap()
        if res.returncode != 0:
            print(f"[HotspotController] AP startup FAILED ({res.stderr.strip()}). Auto-reverting back to {target_sta or 'home Wi-Fi (by watchdog)'}...")
            if target_sta:      # 問不到名稱就留給看門狗：時間到它會再問一次
                subprocess.run(["sudo", "nmcli", "connection", "up", target_sta], capture_output=True, timeout=25)
        else:
            enable_hotspot_guard()
            print("[HotspotController] AP successfully online and broadcasting Hotspot!")

    threading.Thread(target=_worker, daemon=True).start()

def switch_to_sta():
    """Immediately and cleanly revert back to home Wi-Fi."""
    def _worker():
        disable_hotspot_guard()
        print("[HotspotController] Reverting back to home Wi-Fi...")
        subprocess.run(["sudo", "python3", WATCHDOG_SCRIPT, "--revert"], capture_output=True, timeout=30)
    threading.Thread(target=_worker, daemon=True).start()

def touch_keepalive():
    """Signal watchdog that active web UI user is connected."""
    subprocess.run(["python3", WATCHDOG_SCRIPT, "--touch"], capture_output=True, timeout=5)
