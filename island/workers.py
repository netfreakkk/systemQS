"""Signal-driven background workers: SMTC Media, Telemetry, Lyrics, Weather, and Clipboard."""

import asyncio
from datetime import datetime, timezone
import json
import os
import queue
import re
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import psutil

from PyQt6.QtCore import QObject, QThread, QTimer, pyqtSignal
from PyQt6.QtWidgets import QApplication

from .backend import NO_WINDOW, WARP_CLI, AudioController, clean_app_name, parse_netsh_networks
from .config import LYRICS_CACHE_PATH, ensure_appdata_dirs

try:
    from comtypes import CoInitialize, CoUninitialize
    HAS_COMTYPES = True
except ImportError:
    HAS_COMTYPES = False

try:
    from winsdk.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as MediaManager
    from winsdk.windows.storage.streams import DataReader
    from winsdk.windows.devices.radios import Radio, RadioKind, RadioState
    HAS_WINSDK = True
except ImportError:
    HAS_WINSDK = False


_IGNORED_MEDIA_APPS = ("mpv", "originisland", "python", "pythonw")


class MediaWorker(QThread):
    """Low-latency event-driven SMTC worker with late-thumbnail retry & track-skip grace."""

    media_updated = pyqtSignal(dict)

    def __init__(self, ignored_title_fn=None):
        super().__init__()
        self._running = True
        self._last_track_key = None
        self._thumb_done_for_key = None
        self._ignored_title_fn = ignored_title_fn
        self._cmd_queue: queue.Queue[tuple[str, int]] = queue.Queue()
        self._loop = None
        self._wake_ev = None
        self._skip_grace_until = 0.0

    def enqueue_command(self, action: str, arg: int = 0):
        if action in ("next", "prev"):
            self._skip_grace_until = time.monotonic() + 2.8
        self._cmd_queue.put((action, arg))
        if self._loop is not None and self._wake_ev is not None:
            try:
                self._loop.call_soon_threadsafe(self._wake_ev.set)
            except Exception:
                pass

    @staticmethod
    def _is_ignored_app(app_id: str) -> bool:
        low = (app_id or "").lower()
        return any(tok in low for tok in _IGNORED_MEDIA_APPS)

    def run(self):
        if not HAS_WINSDK:
            return
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._loop = loop

        async def _execute_pending(cur):
            did_cmd = False
            while True:
                try:
                    action, arg = self._cmd_queue.get_nowait()
                except queue.Empty:
                    break
                if not cur:
                    continue
                did_cmd = True
                try:
                    if action == "play_pause":
                        await cur.try_toggle_play_pause_async()
                    elif action == "next":
                        await cur.try_skip_next_async()
                    elif action == "prev":
                        await cur.try_skip_previous_async()
                    elif action == "seek":
                        tl = cur.get_timeline_properties()
                        base_ticks = int(tl.start_time.total_seconds() * 10_000_000) if (tl and tl.start_time) else 0
                        await cur.try_change_playback_position_async(base_ticks + int(arg))
                except Exception:
                    pass
            return did_cmd

        async def poll_media():
            wake_ev = asyncio.Event()
            self._wake_ev = wake_ev
            manager = None
            sess_tok = None
            cur_tok = None

            tracked_sess = None
            tracked_tokens: list[tuple[str, object]] = []
            info_cache: dict[str, tuple[object, float]] = {}
            props_dirty = True
            missing_since: float | None = None

            def _trigger_wake(*_args, dirty: bool = False):
                nonlocal props_dirty
                if dirty:
                    props_dirty = True
                try:
                    loop.call_soon_threadsafe(wake_ev.set)
                except Exception:
                    pass

            def _unhook_session():
                nonlocal tracked_sess, tracked_tokens
                if tracked_sess is not None:
                    for ev_name, tok in tracked_tokens:
                        try:
                            getattr(tracked_sess, f"remove_{ev_name}")(tok)
                        except Exception:
                            pass
                tracked_sess = None
                tracked_tokens = []

            def _hook_session(sess):
                nonlocal tracked_sess, tracked_tokens
                if sess is tracked_sess:
                    return
                _unhook_session()
                tracked_sess = sess
                if sess is None:
                    return
                for ev_name, dirty in (
                    ("media_properties_changed", True),
                    ("playback_info_changed", False),
                    ("timeline_properties_changed", False),
                ):
                    try:
                        tok = getattr(sess, f"add_{ev_name}")(lambda *_a, d=dirty: _trigger_wake(dirty=d))
                        tracked_tokens.append((ev_name, tok))
                    except Exception:
                        pass

            async def _get_info_cached(sess, force: bool):
                app_id = getattr(sess, "source_app_user_model_id", "") or str(id(sess))
                now_m = time.monotonic()
                cached = info_cache.get(app_id)
                if not force and cached and (now_m - cached[1]) < 3.0:
                    return cached[0]
                info = await asyncio.wait_for(sess.try_get_media_properties_async(), timeout=0.35)
                info_cache[app_id] = (info, now_m)
                return info

            async def _pick_real_session(mgr, force_props: bool):
                sessions = []
                try:
                    sessions = list(mgr.get_sessions())
                except Exception:
                    pass
                cur_s = mgr.get_current_session()
                if cur_s and cur_s not in sessions:
                    sessions.insert(0, cur_s)

                ignored_wp = ""
                if self._ignored_title_fn:
                    try:
                        ignored_wp = (self._ignored_title_fn() or "").strip().lower()
                    except Exception:
                        pass

                best_paused = None
                for sess in sessions:
                    try:
                        app_id = getattr(sess, "source_app_user_model_id", "") or ""
                        if self._is_ignored_app(app_id):
                            continue
                        pb = sess.get_playback_info()
                        is_playing = bool(pb and pb.playback_status == 4)
                        info = await _get_info_cached(sess, force_props or (sess is not tracked_sess))
                        title = (info.title if info and info.title else "").strip()
                        if ignored_wp and title and title.lower() == ignored_wp:
                            continue
                        if is_playing:
                            return sess, info, pb
                        if best_paused is None:
                            best_paused = (sess, info, pb)
                    except Exception:
                        continue
                return best_paused if best_paused is not None else (None, None, None)

            while self._running:
                try:
                    if manager is None:
                        manager = await MediaManager.request_async()
                        try:
                            sess_tok = manager.add_sessions_changed(lambda *_a: _trigger_wake(dirty=True))
                            cur_tok = manager.add_current_session_changed(lambda *_a: _trigger_wake(dirty=True))
                        except Exception:
                            pass

                    # Execute pending seek/play/next immediately on the tracked session first!
                    if not self._cmd_queue.empty():
                        target = tracked_sess
                        if target is None:
                            target, _, _ = await _pick_real_session(manager, False)
                        if await _execute_pending(target):
                            props_dirty = True

                    force_props = props_dirty
                    props_dirty = False
                    cur, info, pb = await _pick_real_session(manager, force_props)
                    _hook_session(cur)

                    if cur:
                        missing_since = None
                        tl = cur.get_timeline_properties()
                        raw_title = (info.title if info and info.title else "").strip()
                        # During track swap in browsers, title can momentarily empty before new properties land
                        if not raw_title and self._last_track_key is not None and time.monotonic() < self._skip_grace_until:
                            await asyncio.sleep(0.08)
                            continue

                        title = raw_title or "Unknown Track"
                        artist = (info.artist if info and info.artist else "").strip() or "Unknown Artist"
                        source_app = clean_app_name(getattr(cur, "source_app_user_model_id", ""))
                        is_playing = bool(pb and pb.playback_status == 4)

                        pos = tl.position.total_seconds() if tl and tl.position else 0.0
                        dur = tl.end_time.total_seconds() if tl and tl.end_time else 0.0
                        if is_playing and tl and getattr(tl, "last_updated_time", None):
                            try:
                                delta = (datetime.now(timezone.utc) - tl.last_updated_time).total_seconds()
                                if 0.0 < delta < 36000:
                                    pos = min(dur, pos + delta) if dur > 0 else pos + delta
                            except Exception:
                                pass

                        track_key = (title, artist, source_app)
                        track_changed = (track_key != self._last_track_key)
                        if track_changed:
                            self._last_track_key = track_key

                        # Read thumbnail both on track change AND on subsequent ticks if still pending for this track
                        thumb_bytes = None
                        need_thumb = (self._thumb_done_for_key != track_key)
                        if need_thumb and (not info or not info.thumbnail):
                            # Refresh properties once quickly to pick up late browser artwork
                            try:
                                info = await _get_info_cached(cur, True)
                            except Exception:
                                pass
                        if need_thumb and info and info.thumbnail:
                            try:
                                stream = await asyncio.wait_for(info.thumbnail.open_read_async(), timeout=0.45)
                                size_hint = int(getattr(stream, "size", 0) or 0)
                                if size_hint > 0:
                                    reader = DataReader(stream)
                                    loaded = await asyncio.wait_for(reader.load_async(size_hint), timeout=0.45)
                                    if loaded > 0:
                                        buf = bytearray(loaded)
                                        reader.read_bytes(buf)
                                        thumb_bytes = bytes(buf)
                                        self._thumb_done_for_key = track_key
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
                        # Grace window prevents transient "No Media Active" flash when skipping tracks
                        now_m = time.monotonic()
                        if self._last_track_key is not None:
                            if missing_since is None:
                                missing_since = now_m
                            grace_until = max(missing_since + 1.6, self._skip_grace_until)
                            if now_m < grace_until:
                                wake_ev.clear()
                                try:
                                    await asyncio.wait_for(wake_ev.wait(), timeout=0.15)
                                except asyncio.TimeoutError:
                                    pass
                                continue

                        missing_since = None
                        had_session = self._last_track_key is not None
                        self._last_track_key = None
                        self._thumb_done_for_key = None
                        self.media_updated.emit({
                            "has_session": False,
                            "is_playing": False,
                            "track_changed": had_session,
                        })
                except Exception:
                    manager = None
                    _unhook_session()
                    info_cache.clear()

                wake_ev.clear()
                try:
                    await asyncio.wait_for(wake_ev.wait(), timeout=0.45 if self._last_track_key else 0.75)
                except asyncio.TimeoutError:
                    pass

            _unhook_session()
            if manager is not None:
                try:
                    if sess_tok is not None:
                        manager.remove_sessions_changed(sess_tok)
                    if cur_tok is not None:
                        manager.remove_current_session_changed(cur_tok)
                except Exception:
                    pass

        loop.run_until_complete(poll_media())
        self._loop = None
        self._wake_ev = None
        loop.close()

    def stop(self):
        self._running = False
        if self._loop is not None and self._wake_ev is not None:
            try:
                self._loop.call_soon_threadsafe(self._wake_ev.set)
            except Exception:
                pass


class TelemetryWorker(QThread):
    """Collects telemetry using a thread-private AudioController after CoInitialize()."""

    telemetry_updated = pyqtSignal(dict)

    def __init__(self):
        super().__init__()
        self._running = True
        self._wake_event = threading.Event()
        self._sample_procs = False
        self._force_procs = False
        self._sample_audio = True
        self._sample_gpu = False
        self._nvidia_smi = shutil.which("nvidia-smi") if "shutil" in globals() else __import__("shutil").which("nvidia-smi")
        self._last_gpu = (0, 0)
        self.last_net = psutil.net_io_counters()
        self.last_time = time.time()
        self._tick = 0
        self._last_wifi = ("Checking...", False)
        self._last_procs: list[dict] = []

    def set_detail_flags(self, sample_audio: bool, sample_procs: bool, sample_gpu: bool = False):
        self._sample_audio = sample_audio
        self._sample_gpu = sample_gpu
        need_wake = sample_procs and not self._sample_procs
        self._sample_procs = sample_procs
        if need_wake:
            self._force_procs = True
            self._wake_event.set()

    def _read_gpu_stats(self) -> tuple[int, int]:
        if not self._nvidia_smi:
            return self._last_gpu
        try:
            res = subprocess.run(
                [self._nvidia_smi, "--query-gpu=utilization.gpu,temperature.gpu", "--format=csv,noheader,nounits"],
                capture_output=True, text=True, timeout=1.5, creationflags=NO_WINDOW,
            )
            line = (res.stdout or "").strip().splitlines()[0]
            parts = [p.strip() for p in line.split(",")]
            if len(parts) >= 2:
                self._last_gpu = (int(float(parts[0])), int(float(parts[1])))
        except Exception:
            pass
        return self._last_gpu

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

    def _read_drives(self) -> list[dict]:
        drives = []
        seen = set()
        for part in psutil.disk_partitions(all=False):
            if "fixed" not in part.opts.lower() and "rw" not in part.opts.lower():
                continue
            mp = part.mountpoint
            if mp in seen:
                continue
            seen.add(mp)
            try:
                usage = psutil.disk_usage(mp)
                drives.append({
                    "label": mp.rstrip("\\"),
                    "free_gb": int(usage.free / (1024 ** 3)),
                    "total_gb": max(1, int(usage.total / (1024 ** 3))),
                    "pct": int(usage.percent),
                })
            except Exception:
                pass
        return drives[:4]

    def _read_top_processes(self) -> list[dict]:
        procs = []
        cores = max(1, psutil.cpu_count(logical=True) or 1)
        for p in psutil.process_iter(["pid", "name", "cpu_percent", "memory_info"]):
            try:
                info = p.info
                name = info.get("name") or ""
                if not name or name.lower() in ("system idle process", "idle"):
                    continue
                mem_mb = int((info["memory_info"].rss if info.get("memory_info") else 0) / (1024 * 1024))
                cpu = min(100.0, (info.get("cpu_percent") or 0.0) / cores)
                procs.append({"name": name.removesuffix(".exe")[:18], "cpu": cpu, "mem_mb": mem_mb})
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
        procs.sort(key=lambda x: (x["cpu"] * 10 + x["mem_mb"] / 100.0), reverse=True)
        return procs[:4]

    def run(self):
        if HAS_COMTYPES:
            try:
                CoInitialize()
            except Exception:
                pass

        # Thread-private AudioController (never shared with GUI thread)
        worker_audio = AudioController()

        try:
            for p in psutil.process_iter():
                try:
                    p.cpu_percent(interval=None)
                except Exception:
                    pass
        except Exception:
            pass

        while self._running:
            self._wake_event.clear()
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

                now = time.time()
                cur_net = psutil.net_io_counters()
                dt = max(0.1, now - self.last_time)
                down_speed = (cur_net.bytes_recv - self.last_net.bytes_recv) / dt
                up_speed = (cur_net.bytes_sent - self.last_net.bytes_sent) / dt
                self.last_net = cur_net
                self.last_time = now

                if self._tick % 3 == 0:
                    self._last_wifi = self._read_wifi_status()

                drives = self._read_drives() if (self._tick % 5 == 0) else None

                if self._sample_procs and (self._force_procs or self._tick % 2 == 0):
                    self._force_procs = False
                    self._last_procs = self._read_top_processes()

                audio_info = None
                if self._sample_audio or (self._tick % 2 == 0):
                    spk_pct, spk_muted, spk_name = worker_audio.get_speaker_state()
                    mic_avail, mic_muted, _ = worker_audio.get_mic_state()
                    audio_info = {
                        "spk_pct": spk_pct,
                        "spk_muted": spk_muted,
                        "spk_name": spk_name,
                        "mic_avail": mic_avail,
                        "mic_muted": mic_muted,
                    }

                gpu_pct, gpu_temp = self._last_gpu
                if self._sample_gpu and self._tick % 2 == 0:
                    gpu_pct, gpu_temp = self._read_gpu_stats()

                self._tick += 1

                def fmt_spd(b):
                    if b >= 1024 * 1024:
                        return f"{b / (1024 * 1024):.1f} MB/s"
                    return f"{int(b / 1024)} KB/s"

                payload = {
                    "cpu_pct": cpu_pct,
                    "gpu_pct": gpu_pct,
                    "gpu_temp": gpu_temp,
                    "ram_pct": ram_pct,
                    "ram_txt": f"{ram_used_gb:.1f} / {ram_tot_gb:.1f} GB",
                    "bat_pct": bat_pct,
                    "bat_plugged": bat_plugged,
                    "bat_secs": bat_secs,
                    "down_spd": fmt_spd(down_speed),
                    "up_spd": fmt_spd(up_speed),
                    "wifi_txt": self._last_wifi[0],
                    "wifi_ok": self._last_wifi[1],
                }
                if drives is not None:
                    payload["drives"] = drives
                if self._sample_procs:
                    payload["top_procs"] = self._last_procs
                if audio_info is not None:
                    payload["audio"] = audio_info

                self.telemetry_updated.emit(payload)
            except Exception:
                pass

            self._wake_event.wait(1.0)

        if HAS_COMTYPES:
            try:
                CoUninitialize()
            except Exception:
                pass

    def stop(self):
        self._running = False
        self._wake_event.set()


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


class VpnController(QObject):
    """Signal-emitting VPN status checker and Cloudflare WARP / rasdial toggler."""

    status_changed = pyqtSignal(bool, str)
    toast_requested = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._busy = False
        self._last_cli_check = 0.0

    def check_status(self, force_cli: bool = False):
        if self._busy:
            return
        self._busy = True

        def _check():
            is_connected = False
            details = "Offline"
            try:
                keywords = ("vpn", "wireguard", "wintun", "tap", "tun", "warp", "tailscale", "proton", "nord")
                for name, stats in psutil.net_if_stats().items():
                    if stats.isup and any(k in name.lower() for k in keywords):
                        is_connected = True
                        details = "WARP Protected" if ("warp" in name.lower() or "cloudflare" in name.lower()) else f"Active ({name})"
                        break

                now = time.time()
                need_cli = force_cli or is_connected or (now - self._last_cli_check >= 15.0)
                if os.path.exists(WARP_CLI) and need_cli:
                    self._last_cli_check = now
                    try:
                        res = subprocess.run(
                            [WARP_CLI, "--accept-tos", "status"],
                            capture_output=True, text=True, timeout=2, creationflags=NO_WINDOW,
                        )
                        for line in res.stdout.splitlines():
                            if "Status update:" in line:
                                status = line.split("Status update:")[1].strip()
                                if status == "Connected":
                                    is_connected = True
                                    details = "WARP Protected"
                                    break
                                if status == "Connecting":
                                    is_connected = False
                                    details = "Connecting..."
                                    break
                                if status == "Disconnected":
                                    is_connected = False
                                    details = "Offline"
                                    break
                    except Exception:
                        pass

                if not is_connected and details == "Offline" and force_cli:
                    try:
                        res = subprocess.run(["rasdial"], capture_output=True, text=True, timeout=2, creationflags=NO_WINDOW)
                        lines = [l.strip() for l in res.stdout.splitlines() if l.strip()]
                        if len(lines) > 1 and "No connections" not in lines[0]:
                            is_connected = True
                            details = f"Active ({lines[0]})"
                    except Exception:
                        pass
            finally:
                self._busy = False
                self.status_changed.emit(is_connected, details)

        threading.Thread(target=_check, daemon=True).start()

    def toggle(self):
        if self._busy:
            return
        self._busy = True

        def _toggle():
            try:
                if os.path.exists(WARP_CLI):
                    res = subprocess.run(
                        [WARP_CLI, "--accept-tos", "status"],
                        capture_output=True, text=True, timeout=2, creationflags=NO_WINDOW,
                    )
                    is_connected = any("Status update: Connected" in l for l in res.stdout.splitlines())
                    if is_connected:
                        subprocess.run([WARP_CLI, "--accept-tos", "disconnect"], capture_output=True, timeout=3, creationflags=NO_WINDOW)
                        self.toast_requested.emit("WARP Disconnected")
                    else:
                        self.status_changed.emit(False, "Connecting...")
                        self.toast_requested.emit("Connecting WARP...")
                        subprocess.run([WARP_CLI, "--accept-tos", "connect"], capture_output=True, timeout=3, creationflags=NO_WINDOW)
                else:
                    res = subprocess.run(["rasdial"], capture_output=True, text=True, timeout=2, creationflags=NO_WINDOW)
                    if "No connections" not in res.stdout:
                        subprocess.run(["rasdial", "/disconnect"], capture_output=True, timeout=2, creationflags=NO_WINDOW)
                        self.toast_requested.emit("VPN Disconnected")
            except Exception:
                pass
            finally:
                self._busy = False
                time.sleep(0.4)
                self.check_status(force_cli=True)

        threading.Thread(target=_toggle, daemon=True).start()


class BluetoothController(QObject):
    """Signal-emitting WinRT Bluetooth radio controller."""

    state_changed = pyqtSignal(bool, bool)
    toast_requested = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._busy = False

    def refresh(self):
        if not HAS_WINSDK:
            self.state_changed.emit(False, False)
            return
        if self._busy:
            return
        self._busy = True

        def _run():
            avail, is_on = False, False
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
            except Exception:
                pass
            finally:
                self._busy = False
                self.state_changed.emit(avail, is_on)

        threading.Thread(target=_run, daemon=True).start()

    def toggle(self):
        if not HAS_WINSDK:
            self.state_changed.emit(False, False)
            return
        if self._busy:
            return
        self._busy = True

        def _run():
            ok, new_on = False, False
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
            except Exception:
                pass
            finally:
                self._busy = False
                if ok:
                    self.state_changed.emit(True, new_on)
                    self.toast_requested.emit("Bluetooth On" if new_on else "Bluetooth Off")
                else:
                    self.refresh()

        threading.Thread(target=_run, daemon=True).start()


_LRC_RE = re.compile(r"\[(\d{1,2}):(\d{2}(?:\.\d{1,3})?)\](.*)")


def parse_lrc_lines(synced_text: str) -> list[tuple[float, str]]:
    """Parse LRC timestamped lyrics into sorted (seconds, line) pairs."""
    lines: list[tuple[float, str]] = []
    for raw in synced_text.splitlines():
        m = _LRC_RE.match(raw.strip())
        if not m:
            continue
        mins = int(m.group(1))
        secs = float(m.group(2))
        lyric = m.group(3).strip()
        if lyric:
            lines.append((mins * 60.0 + secs, lyric))
    lines.sort(key=lambda x: x[0])
    return lines


def clean_artist_name(artist: str) -> str:
    """Strip common YouTube/channel suffixes so lyrics queries hit cleanly."""
    cleaned = re.sub(r"\s*-\s*Topic$", "", artist, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*VEVO$", "", cleaned, flags=re.IGNORECASE)
    return cleaned.strip() or artist


class LyricsWorker(QObject):
    """Fetches & caches synced lyrics from lrclib.net (only caching 200/404, with /api/search fallback)."""

    lyrics_ready = pyqtSignal(str, list, list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._lock = threading.Lock()
        self._cache: dict[str, dict] = {}
        self._load_cache()

    def _load_cache(self):
        ensure_appdata_dirs()
        if os.path.exists(LYRICS_CACHE_PATH):
            try:
                with open(LYRICS_CACHE_PATH, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict):
                    self._cache = data
            except Exception:
                pass

    def _save_cache(self):
        try:
            ensure_appdata_dirs()
            if len(self._cache) > 80:
                keys = list(self._cache.keys())[-60:]
                self._cache = {k: self._cache[k] for k in keys}
            with open(LYRICS_CACHE_PATH, "w", encoding="utf-8") as f:
                json.dump(self._cache, f)
        except Exception:
            pass

    @staticmethod
    def _extract_payload(payload: dict) -> tuple[list[tuple[float, str]], list[str]]:
        synced: list[tuple[float, str]] = []
        plain: list[str] = []
        if payload.get("syncedLyrics"):
            synced = parse_lrc_lines(payload["syncedLyrics"])
        elif payload.get("plainLyrics"):
            plain = [ln.strip() for ln in payload["plainLyrics"].splitlines() if ln.strip()]
        return synced, plain

    def fetch(self, artist: str, title: str):
        key = f"{artist}||{title}"

        def _run():
            with self._lock:
                cached = self._cache.get(key)
            if cached is not None:
                synced = [(float(t), txt) for t, txt in cached.get("synced", [])]
                plain = cached.get("plain", [])
                self.lyrics_ready.emit(key, synced, plain)
                return

            synced: list[tuple[float, str]] = []
            plain: list[str] = []
            should_cache = False

            clean_title = re.sub(r"\s*[\(\[].*?[\)\]]", "", title).strip() or title
            clean_artist = clean_artist_name(artist)
            headers = {"User-Agent": "OriginIsland/2.1"}

            try:
                q = urllib.parse.urlencode({"artist_name": clean_artist, "track_name": clean_title})
                req = urllib.request.Request(f"https://lrclib.net/api/get?{q}", headers=headers)
                with urllib.request.urlopen(req, timeout=3) as resp:
                    payload = json.loads(resp.read().decode("utf-8", errors="ignore"))
                if isinstance(payload, dict):
                    synced, plain = self._extract_payload(payload)
                should_cache = True
            except urllib.error.HTTPError as e:
                if e.code == 404:
                    # Fallback to /api/search?q=...
                    try:
                        sq = urllib.parse.urlencode({"q": f"{clean_artist} {clean_title}".strip()})
                        sreq = urllib.request.Request(f"https://lrclib.net/api/search?{sq}", headers=headers)
                        with urllib.request.urlopen(sreq, timeout=3) as sresp:
                            arr = json.loads(sresp.read().decode("utf-8", errors="ignore"))
                        if isinstance(arr, list) and arr:
                            best = next((item for item in arr if item.get("syncedLyrics")), arr[0])
                            synced, plain = self._extract_payload(best)
                        should_cache = True
                    except urllib.error.HTTPError as se:
                        if se.code == 404:
                            should_cache = True
                    except Exception:
                        pass
            except Exception:
                # Timeout or network offline: do NOT cache error state
                pass

            if should_cache:
                with self._lock:
                    self._cache[key] = {"synced": synced, "plain": plain}
                    self._save_cache()
            self.lyrics_ready.emit(key, synced, plain)

        threading.Thread(target=_run, daemon=True).start()


_HEX_COLOR_RE = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")
_RGB_COLOR_RE = re.compile(r"^rgba?\(\s*\d{1,3}\s*,\s*\d{1,3}\s*,\s*\d{1,3}(?:\s*,\s*[\d.]+)?\s*\)$", re.IGNORECASE)
_CODE_TOKENS = ("def ", "function ", "import ", "const ", "let ", "var ", "class ", "git ", "=>", "{", "}", "</")


def classify_clipboard_text(text: str) -> str:
    """Classify clipboard string as COLOR, LINK, CODE, or TEXT."""
    stripped = text.strip()
    if _HEX_COLOR_RE.match(stripped) or _RGB_COLOR_RE.match(stripped):
        return "COLOR"
    low = stripped.lower()
    if (low.startswith("http://") or low.startswith("https://")) and "\n" not in stripped:
        return "LINK"
    if "\n" in stripped or any(tok in stripped for tok in _CODE_TOKENS):
        return "CODE"
    return "TEXT"


class ClipboardMonitor(QObject):
    """Event-driven clipboard history watcher with timestamp-guarded self-copy dedup."""

    history_changed = pyqtSignal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.items: list[dict] = []
        self._last_internal_text = ""
        self._last_internal_ts = 0.0
        cb = QApplication.clipboard()
        if cb:
            cb.dataChanged.connect(self._on_changed)

    def _on_changed(self):
        cb = QApplication.clipboard()
        if not cb:
            return
        text = cb.text()
        if not text or not text.strip():
            return
        cleaned = text.strip()
        if cleaned == self._last_internal_text and (time.monotonic() - self._last_internal_ts) < 0.4:
            return
        kind = classify_clipboard_text(cleaned)
        self.items = [it for it in self.items if it["text"] != cleaned]
        self.items.insert(0, {"text": cleaned, "kind": kind})
        self.items = self.items[:30]
        self.history_changed.emit(self.items)

    def copy_back(self, text: str):
        cb = QApplication.clipboard()
        if cb:
            self._last_internal_text = text.strip()
            self._last_internal_ts = time.monotonic()
            cb.setText(text)


_WMO_CODES: dict[int, tuple[str, str]] = {
    0: ("Clear", "sun"),
    1: ("Mainly Clear", "sun"),
    2: ("Partly Cloudy", "cloud"),
    3: ("Overcast", "cloud"),
    45: ("Fog", "cloud"),
    48: ("Rime Fog", "cloud"),
    51: ("Drizzle", "cloud_rain"),
    53: ("Drizzle", "cloud_rain"),
    55: ("Dense Drizzle", "cloud_rain"),
    61: ("Light Rain", "cloud_rain"),
    63: ("Rain", "cloud_rain"),
    65: ("Heavy Rain", "cloud_rain"),
    71: ("Snow", "cloud"),
    80: ("Showers", "cloud_rain"),
    95: ("Thunderstorm", "cloud_rain"),
}


class WeatherWorker(QObject):
    """Fetches current weather via Open-Meteo using cached IP geolocation every 30 minutes."""

    weather_updated = pyqtSignal(dict)
    location_resolved = pyqtSignal(float, float, str)

    def __init__(self, cfg: dict, parent=None):
        super().__init__(parent)
        self._cfg = cfg
        self._timer = QTimer(self)
        self._timer.setInterval(30 * 60 * 1000)
        self._timer.timeout.connect(self.refresh)

    def start(self):
        self._timer.start()
        self.refresh()

    def stop(self):
        self._timer.stop()

    def refresh(self):
        lat = self._cfg.get("weather_lat")
        lon = self._cfg.get("weather_lon")
        city = self._cfg.get("weather_city", "")

        def _run():
            nonlocal lat, lon, city
            headers = {"User-Agent": "OriginIsland/2.1"}
            if lat is None or lon is None:
                try:
                    req = urllib.request.Request("http://ip-api.com/json/?fields=status,lat,lon,city", headers=headers)
                    with urllib.request.urlopen(req, timeout=4) as resp:
                        geo = json.loads(resp.read().decode("utf-8", errors="ignore"))
                    if geo.get("status") == "success":
                        lat = float(geo["lat"])
                        lon = float(geo["lon"])
                        city = str(geo.get("city", ""))
                        self.location_resolved.emit(lat, lon, city)
                except Exception:
                    return

            try:
                url = (
                    f"https://api.open-meteo.com/v1/forecast?"
                    f"latitude={lat}&longitude={lon}"
                    f"&current_weather=true&daily=temperature_2m_max,temperature_2m_min"
                    f"&timezone=auto&forecast_days=1"
                )
                req = urllib.request.Request(url, headers=headers)
                with urllib.request.urlopen(req, timeout=4) as resp:
                    data = json.loads(resp.read().decode("utf-8", errors="ignore"))
                cw = data.get("current_weather", {})
                daily = data.get("daily", {})
                if "temperature" in cw:
                    temp = round(float(cw["temperature"]))
                    hi_list = daily.get("temperature_2m_max") or []
                    lo_list = daily.get("temperature_2m_min") or []
                    temp_hi = round(float(hi_list[0])) if hi_list else temp
                    temp_lo = round(float(lo_list[0])) if lo_list else temp
                    code = int(cw.get("weathercode", 0))
                    cond, icon_name = _WMO_CODES.get(code, ("Clear" if code < 3 else "Cloudy", "sun" if code < 3 else "cloud"))
                    self.weather_updated.emit({
                        "ok": True,
                        "temp_c": temp,
                        "temp_hi": temp_hi,
                        "temp_lo": temp_lo,
                        "cond": cond,
                        "icon": icon_name,
                        "city": city,
                    })
            except Exception:
                pass

        threading.Thread(target=_run, daemon=True).start()
