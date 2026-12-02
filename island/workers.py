"""Background QThread workers and WinRT controllers for Origin Island."""

import os
import time
import asyncio
import threading
import subprocess
import psutil

from PyQt6.QtCore import QThread, pyqtSignal

from .backend import NO_WINDOW, clean_app_name, parse_netsh_networks

try:
    from winsdk.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as MediaManager
    from winsdk.windows.storage.streams import DataReader
    from winsdk.windows.devices.radios import Radio, RadioKind, RadioState
    HAS_WINSDK = True
except ImportError:
    HAS_WINSDK = False


class MediaWorker(QThread):
    """Polls active Windows SMTC media session and reads artwork only on track change."""

    media_updated = pyqtSignal(dict)

    def __init__(self):
        super().__init__()
        self._running = True
        self._last_track_key = None

    def run(self):
        if not HAS_WINSDK:
            return
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)

        async def poll_media():
            while self._running:
                try:
                    manager = await MediaManager.request_async()
                    cur = manager.get_current_session()
                    if cur:
                        info = await cur.try_get_media_properties_async()
                        pb = cur.get_playback_info()
                        tl = cur.get_timeline_properties()

                        title = info.title if info and info.title else "Unknown Track"
                        artist = info.artist if info and info.artist else "Unknown Artist"
                        source_app = clean_app_name(getattr(cur, "source_app_user_model_id", ""))
                        is_playing = bool(pb and pb.playback_status == 4)

                        pos = tl.position.total_seconds() if tl and tl.position else 0.0
                        dur = tl.end_time.total_seconds() if tl and tl.end_time else 0.0

                        track_key = (title, artist, source_app)
                        track_changed = (track_key != self._last_track_key)
                        thumb_bytes = None
                        if track_changed:
                            self._last_track_key = track_key
                            if info and info.thumbnail:
                                try:
                                    stream = await info.thumbnail.open_read_async()
                                    reader = DataReader(stream)
                                    await reader.load_async(stream.size)
                                    buf = bytearray(stream.size)
                                    reader.read_bytes(buf)
                                    thumb_bytes = bytes(buf)
                                except Exception:
                                    pass

                        self.media_updated.emit({
                            "has_session": True,
                            "title": title,
                            "artist": artist,
                            "app": source_app,
                            "is_playing": is_playing,
                            "position": pos,
                            "duration": dur,
                            "track_changed": track_changed,
                            "thumb_bytes": thumb_bytes,
                        })
                    else:
                        had_session = self._last_track_key is not None
                        self._last_track_key = None
                        self.media_updated.emit({
                            "has_session": False,
                            "is_playing": False,
                            "track_changed": had_session,
                        })
                except Exception:
                    pass

                for _ in range(4):
                    if not self._running:
                        break
                    await asyncio.sleep(0.2)

        loop.run_until_complete(poll_media())
        loop.close()

    def stop(self):
        self._running = False


class TelemetryWorker(QThread):
    """Collects CPU, RAM, battery, storage, net throughput, and Wi-Fi state."""

    telemetry_updated = pyqtSignal(dict)

    def __init__(self):
        super().__init__()
        self._running = True
        self.last_net = psutil.net_io_counters()
        self.last_time = time.time()
        self._tick = 0
        self._sys_drive = os.environ.get("SystemDrive", "C:") + "\\"
        self._last_wifi = ("Checking...", False)

    def _read_wifi_status(self) -> tuple[str, bool]:
        try:
            res = subprocess.run(
                ["netsh", "wlan", "show", "interfaces"],
                capture_output=True, text=True, errors="ignore",
                timeout=2, creationflags=NO_WINDOW,
            )
            state, ssid, signal = "", "", ""
            for line in res.stdout.splitlines():
                if ":" not in line:
                    continue
                k, v = [p.strip() for p in line.split(":", 1)]
                if k == "State":
                    state = v.lower()
                elif k == "SSID":
                    ssid = v
                elif k == "Signal":
                    signal = v
            if state == "connected" and ssid:
                return (f"{ssid} ({signal})" if signal else ssid, True)
            if state == "disconnected":
                return ("Disconnected", False)
            return ("No Wi-Fi", False)
        except Exception:
            return ("Unavailable", False)

    def run(self):
        while self._running:
            try:
                cpu_pct = int(psutil.cpu_percent(interval=None))
                mem = psutil.virtual_memory()
                ram_used_gb = mem.used / (1024 ** 3)
                ram_tot_gb = mem.total / (1024 ** 3)
                ram_pct = int(mem.percent)

                bat = psutil.sensors_battery()
                bat_pct = int(bat.percent) if bat else 100
                bat_plugged = bat.power_plugged if bat else True
                bat_secs = getattr(bat, "secsleft", -1) if bat else -1

                disk = psutil.disk_usage(self._sys_drive)
                disk_free_gb = int(disk.free / (1024 ** 3))
                disk_pct = int(disk.percent)

                now = time.time()
                cur_net = psutil.net_io_counters()
                dt = max(0.1, now - self.last_time)
                down_speed = (cur_net.bytes_recv - self.last_net.bytes_recv) / dt
                up_speed = (cur_net.bytes_sent - self.last_net.bytes_sent) / dt
                self.last_net = cur_net
                self.last_time = now

                if self._tick % 3 == 0:
                    self._last_wifi = self._read_wifi_status()
                self._tick += 1

                def fmt_spd(b):
                    if b >= 1024 * 1024:
                        return f"{b / (1024 * 1024):.1f} MB/s"
                    return f"{int(b / 1024)} KB/s"

                self.telemetry_updated.emit({
                    "cpu_pct": cpu_pct,
                    "ram_pct": ram_pct,
                    "ram_txt": f"{ram_used_gb:.1f} / {ram_tot_gb:.1f} GB",
                    "bat_pct": bat_pct,
                    "bat_plugged": bat_plugged,
                    "bat_secs": bat_secs,
                    "disk_label": f"Storage {self._sys_drive[:2]}",
                    "disk_pct": disk_pct,
                    "disk_free": f"{disk_free_gb} GB Free",
                    "down_spd": fmt_spd(down_speed),
                    "up_spd": fmt_spd(up_speed),
                    "wifi_txt": self._last_wifi[0],
                    "wifi_ok": self._last_wifi[1],
                })
            except Exception:
                pass

            for _ in range(10):
                if not self._running:
                    return
                time.sleep(0.1)

    def stop(self):
        self._running = False


class WifiScanWorker(QThread):
    """Scans nearby Wi-Fi networks and marks saved Windows profiles."""

    scan_completed = pyqtSignal(list)

    def run(self):
        networks = []
        saved_profiles = set()
        try:
            prof_res = subprocess.run(
                ["netsh", "wlan", "show", "profiles"],
                capture_output=True, text=True, errors="ignore",
                timeout=2, creationflags=NO_WINDOW,
            )
            for line in prof_res.stdout.splitlines():
                if ":" in line and "Profile" in line:
                    name = line.split(":", 1)[1].strip()
                    if name:
                        saved_profiles.add(name)

            res = subprocess.run(
                ["netsh", "wlan", "show", "networks", "mode=bssid"],
                capture_output=True, text=True, errors="ignore",
                timeout=3, creationflags=NO_WINDOW,
            )
            networks = parse_netsh_networks(res.stdout)
            for n in networks:
                n["saved"] = n["ssid"] in saved_profiles
        except Exception:
            pass

        self.scan_completed.emit(networks)


def query_bluetooth_state(callback):
    """Query WinRT Bluetooth radio state asynchronously and pass (available, is_on) to callback."""
    if not HAS_WINSDK:
        callback(False, False)
        return

    def _run():
        try:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)

            async def _q():
                radios = await Radio.get_radios_async()
                for r in radios:
                    if r.kind == RadioKind.BLUETOOTH:
                        return True, (r.state == RadioState.ON)
                return False, False

            avail, is_on = loop.run_until_complete(_q())
            loop.close()
            callback(avail, is_on)
        except Exception:
            callback(False, False)

    threading.Thread(target=_run, daemon=True).start()


def toggle_bluetooth_radio(callback):
    """Toggle WinRT Bluetooth radio state asynchronously and pass (ok, new_is_on) to callback."""
    if not HAS_WINSDK:
        callback(False, False)
        return

    def _run():
        try:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)

            async def _t():
                await Radio.request_access_async()
                radios = await Radio.get_radios_async()
                for r in radios:
                    if r.kind == RadioKind.BLUETOOTH:
                        target = RadioState.OFF if r.state == RadioState.ON else RadioState.ON
                        await r.set_state_async(target)
                        return True, (target == RadioState.ON)
                return False, False

            ok, new_on = loop.run_until_complete(_t())
            loop.close()
            callback(ok, new_on)
        except Exception:
            callback(False, False)

    threading.Thread(target=_run, daemon=True).start()
