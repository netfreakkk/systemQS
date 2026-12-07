"""Windows system controllers, 64-bit safe Win32 wrappers, and per-app audio mixer."""

import ctypes
from ctypes import wintypes
import os
import subprocess
import threading

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
WARP_CLI = r"C:\Program Files\Cloudflare\Cloudflare WARP\warp-cli.exe"

# ── Explicit 64-bit ctypes Win32 Signatures ──────────────────────────
_user32 = ctypes.windll.user32
_gdi32 = ctypes.windll.gdi32
_kernel32 = ctypes.windll.kernel32
_powrprof = ctypes.windll.powrprof

_user32.GetThreadDesktop.argtypes = [wintypes.DWORD]
_user32.GetThreadDesktop.restype = wintypes.HANDLE
_user32.GetUserObjectInformationW.argtypes = [
    wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)
]
_user32.GetUserObjectInformationW.restype = wintypes.BOOL
_user32.LockWorkStation.argtypes = []
_user32.LockWorkStation.restype = wintypes.BOOL
_user32.keybd_event.argtypes = [wintypes.BYTE, wintypes.BYTE, wintypes.DWORD, ctypes.c_size_t]
_user32.keybd_event.restype = None

_kernel32.GetCurrentThreadId.argtypes = []
_kernel32.GetCurrentThreadId.restype = wintypes.DWORD
_kernel32.SetThreadExecutionState.argtypes = [wintypes.DWORD]
_kernel32.SetThreadExecutionState.restype = wintypes.DWORD

_gdi32.CreateDCW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.c_void_p]
_gdi32.CreateDCW.restype = wintypes.HDC
_gdi32.SetDeviceGammaRamp.argtypes = [wintypes.HDC, ctypes.c_void_p]
_gdi32.SetDeviceGammaRamp.restype = wintypes.BOOL
_gdi32.DeleteDC.argtypes = [wintypes.HDC]
_gdi32.DeleteDC.restype = wintypes.BOOL

_powrprof.SetSuspendState.argtypes = [wintypes.BOOLEAN, wintypes.BOOLEAN, wintypes.BOOLEAN]
_powrprof.SetSuspendState.restype = wintypes.BOOLEAN

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001
ES_DISPLAY_REQUIRED = 0x00000002

try:
    import screen_brightness_control as sbc
    HAS_SBC = True
except ImportError:
    HAS_SBC = False

try:
    from pycaw.pycaw import AudioUtilities, ISimpleAudioVolume
    from pycaw.constants import EDataFlow, DEVICE_STATE
    HAS_PYCAW = True
except ImportError:
    HAS_PYCAW = False


def get_desktop_tag() -> str:
    """Return a sanitized name of the active Windows desktop for isolated IPC."""
    try:
        h_desk = _user32.GetThreadDesktop(_kernel32.GetCurrentThreadId())
        buf = ctypes.create_unicode_buffer(256)
        needed = wintypes.DWORD()
        if _user32.GetUserObjectInformationW(h_desk, 2, buf, 512, ctypes.byref(needed)) and buf.value:
            return "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in buf.value)
    except Exception:
        pass
    return "Default"


def format_duration(seconds: float) -> str:
    """Format seconds into mm:ss or h:mm:ss."""
    secs = max(0, int(seconds))
    mins, rem = divmod(secs, 60)
    hrs, mins = divmod(mins, 60)
    if hrs > 0:
        return f"{hrs}:{mins:02d}:{rem:02d}"
    return f"{mins:02d}:{rem:02d}"


def clean_app_name(app_id: str) -> str:
    """Turn a Windows AUMID into a clean human-readable app label."""
    if not app_id:
        return "System"
    low = app_id.lower()
    known = {
        "spotify": "Spotify",
        "chrome": "Chrome",
        "msedge": "Edge",
        "firefox": "Firefox",
        "brave": "Brave",
        "vlc": "VLC",
        "music": "Apple Music",
        "foobar": "foobar2000",
        "itunes": "iTunes",
    }
    for key, label in known.items():
        if key in low:
            return label
    base = app_id.split("!")[0].split("\\")[-1].removesuffix(".exe")
    return base[:16] if base else "Media"


def parse_netsh_networks(output: str) -> list[dict]:
    """Parse `netsh wlan show networks mode=bssid` keeping strongest BSSID per SSID."""
    networks: dict[str, dict] = {}
    cur_ssid = None
    cur_auth = "Open"
    cur_sig = None

    def _commit():
        if not cur_ssid:
            return
        sig_str = cur_sig or "0%"
        try:
            sig_num = int(sig_str.rstrip("%").strip())
        except ValueError:
            sig_num = 0
        existing = networks.get(cur_ssid)
        if existing is None or sig_num > existing["_sig_num"]:
            networks[cur_ssid] = {
                "ssid": cur_ssid,
                "signal": f"{sig_num}%" if cur_sig else "--",
                "auth": cur_auth,
                "_sig_num": sig_num,
            }

    for raw_line in output.splitlines():
        line = raw_line.strip()
        if ":" not in line:
            continue
        key, val = [part.strip() for part in line.split(":", 1)]
        if key.startswith("SSID") and not key.startswith("SSIDs"):
            _commit()
            cur_ssid = val if val else None
            cur_auth = "Open"
            cur_sig = None
        elif key == "Authentication" and cur_ssid:
            cur_auth = val
        elif key == "Signal" and cur_ssid:
            sig_num_new = int(val.rstrip("%").strip()) if val.rstrip("%").strip().isdigit() else 0
            sig_num_old = int(cur_sig.rstrip("%").strip()) if cur_sig and cur_sig.rstrip("%").strip().isdigit() else -1
            if sig_num_new > sig_num_old:
                cur_sig = val

    _commit()
    result = sorted(networks.values(), key=lambda n: n["_sig_num"], reverse=True)
    for item in result:
        item.pop("_sig_num", None)
    return result


class AudioController:
    """Thread-local COM pycaw controller for master volume, output switching, mic, and per-app sessions."""

    def __init__(self):
        self._spk_vol = None
        self._spk_id = None
        self._spk_name = "Default Speakers"

    def _ensure_current_speaker(self):
        if not HAS_PYCAW:
            return None
        try:
            dev = AudioUtilities.GetSpeakers()
            if not dev:
                self._spk_vol = None
                self._spk_id = None
                return None
            if dev.id != self._spk_id or self._spk_vol is None:
                self._spk_id = dev.id
                self._spk_vol = dev.EndpointVolume
                self._spk_name = dev.FriendlyName
            return self._spk_vol
        except Exception:
            self._spk_vol = None
            self._spk_id = None
            return None

    def get_speaker_state(self) -> tuple[int, bool, str]:
        """Return (volume_pct, is_muted, friendly_name), auto-detecting hot-plugged endpoints."""
        vol = self._ensure_current_speaker()
        if not vol:
            return 50, False, "Default Speakers"
        try:
            return int(round(vol.GetMasterVolumeLevelScalar() * 100)), bool(vol.GetMute()), self._spk_name
        except Exception:
            self._spk_vol = None
            vol = self._ensure_current_speaker()
            if vol:
                try:
                    return int(round(vol.GetMasterVolumeLevelScalar() * 100)), bool(vol.GetMute()), self._spk_name
                except Exception:
                    pass
            return 50, False, self._spk_name

    def set_volume(self, pct: int) -> bool:
        vol = self._ensure_current_speaker()
        if not vol:
            return False
        try:
            vol.SetMasterVolumeLevelScalar(max(0.0, min(1.0, pct / 100.0)), None)
            return bool(vol.GetMute())
        except Exception:
            self._spk_vol = None
            return False

    def toggle_mute(self) -> bool | None:
        vol = self._ensure_current_speaker()
        if not vol:
            return None
        try:
            new_mute = not bool(vol.GetMute())
            vol.SetMute(new_mute, None)
            return new_mute
        except Exception:
            self._spk_vol = None
            return None

    def list_output_devices(self) -> tuple[list[tuple[str, str]], str | None]:
        """Return ([(id, friendly_name), ...], active_default_id) for render endpoints only."""
        if not HAS_PYCAW:
            return [], None
        current_id = None
        try:
            current_id = AudioUtilities.GetSpeakers().id
        except Exception:
            pass
        devices = []
        try:
            enum = AudioUtilities.GetDeviceEnumerator()
            coll = enum.EnumAudioEndpoints(EDataFlow.eRender.value, DEVICE_STATE.ACTIVE.value)
            for i in range(coll.GetCount()):
                d = AudioUtilities.CreateDevice(coll.Item(i))
                devices.append((d.id, d.FriendlyName))
        except Exception:
            pass
        return devices, current_id

    def set_default_output(self, dev_id: str) -> bool:
        if not HAS_PYCAW:
            return False
        try:
            AudioUtilities.SetDefaultDevice(dev_id)
            self._spk_vol = None
            self._spk_id = None
            self._ensure_current_speaker()
            return True
        except Exception:
            return False

    def get_mic_state(self) -> tuple[bool, bool, str]:
        """Return (available, is_muted, friendly_name)."""
        if not HAS_PYCAW:
            return False, False, "No Mic"
        try:
            raw = AudioUtilities.GetMicrophone()
            if not raw:
                return False, False, "No Mic"
            dev = AudioUtilities.CreateDevice(raw)
            return True, bool(dev.EndpointVolume.GetMute()), dev.FriendlyName
        except Exception:
            return False, False, "No Mic"

    def toggle_mic_mute(self) -> tuple[bool, bool]:
        """Return (ok, is_muted)."""
        if not HAS_PYCAW:
            return False, False
        try:
            raw = AudioUtilities.GetMicrophone()
            if not raw:
                return False, False
            dev = AudioUtilities.CreateDevice(raw)
            vol = dev.EndpointVolume
            new_mute = not bool(vol.GetMute())
            vol.SetMute(new_mute, None)
            return True, new_mute
        except Exception:
            return False, False

    def list_app_sessions(self) -> list[dict]:
        """Return active audio sessions [{pid, name, volume_pct, muted}]."""
        if not HAS_PYCAW:
            return []
        sessions_by_pid: dict[int, dict] = {}
        own_pid = os.getpid()
        try:
            for sess in AudioUtilities.GetAllSessions():
                proc = getattr(sess, "Process", None)
                if not proc:
                    continue
                pid = proc.pid
                if pid == own_pid:
                    continue
                try:
                    raw_name = proc.name()
                except Exception:
                    continue
                vol_iface = sess._ctl.QueryInterface(ISimpleAudioVolume)
                vol_pct = int(round(vol_iface.GetMasterVolume() * 100))
                muted = bool(vol_iface.GetMute())
                clean = raw_name.removesuffix(".exe")
                if pid not in sessions_by_pid:
                    sessions_by_pid[pid] = {
                        "pid": pid,
                        "name": clean[:16],
                        "volume_pct": vol_pct,
                        "muted": muted,
                    }
        except Exception:
            pass
        return list(sessions_by_pid.values())

    def set_app_volume(self, pid: int, pct: int) -> bool:
        if not HAS_PYCAW:
            return False
        changed = False
        try:
            scalar = max(0.0, min(1.0, pct / 100.0))
            for sess in AudioUtilities.GetAllSessions():
                proc = getattr(sess, "Process", None)
                if proc and proc.pid == pid:
                    vol_iface = sess._ctl.QueryInterface(ISimpleAudioVolume)
                    vol_iface.SetMasterVolume(scalar, None)
                    changed = True
        except Exception:
            pass
        return changed

    def toggle_app_mute(self, pid: int) -> bool | None:
        if not HAS_PYCAW:
            return None
        new_mute = None
        try:
            for sess in AudioUtilities.GetAllSessions():
                proc = getattr(sess, "Process", None)
                if proc and proc.pid == pid:
                    vol_iface = sess._ctl.QueryInterface(ISimpleAudioVolume)
                    if new_mute is None:
                        new_mute = not bool(vol_iface.GetMute())
                    vol_iface.SetMute(new_mute, None)
        except Exception:
            pass
        return new_mute


def set_coffee_awake(enabled: bool) -> bool:
    """Keep display and system awake via SetThreadExecutionState."""
    try:
        flags = (ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_DISPLAY_REQUIRED) if enabled else ES_CONTINUOUS
        return bool(_kernel32.SetThreadExecutionState(flags))
    except Exception:
        return False


def apply_gamma_all_displays(mode: int):
    """Apply hardware gamma warmth LUT across all active display device contexts."""
    scales = {
        0: (1.00, 1.00, 1.00),  # 6500K Normal
        1: (1.00, 0.92, 0.80),  # 4200K Reading
        2: (1.00, 0.86, 0.68),  # 3400K Cozy
        3: (1.00, 0.78, 0.50),  # 2600K Candle
    }
    r_s, g_s, b_s = scales.get(mode, (1.0, 1.0, 1.0))

    def _run():
        try:
            ramp = (ctypes.c_ushort * 256 * 3)()
            for i in range(256):
                base = i * 257
                ramp[0][i] = min(65535, int(base * r_s))
                ramp[1][i] = min(65535, int(base * g_s))
                ramp[2][i] = min(65535, int(base * b_s))

            applied = False
            for dname in (r"\\.\DISPLAY1", r"\\.\DISPLAY2", r"\\.\DISPLAY3", r"\\.\DISPLAY4"):
                hdc = _gdi32.CreateDCW(None, dname, None, None)
                if hdc:
                    _gdi32.SetDeviceGammaRamp(hdc, ctypes.byref(ramp))
                    _gdi32.DeleteDC(hdc)
                    applied = True
            if not applied:
                hdc = _gdi32.CreateDCW(None, "DISPLAY", None, None)
                if hdc:
                    _gdi32.SetDeviceGammaRamp(hdc, ctypes.byref(ramp))
                    _gdi32.DeleteDC(hdc)
        except Exception:
            pass

    threading.Thread(target=_run, daemon=True).start()


def get_initial_brightness() -> int:
    """Read built-in laptop panel brightness via WMI only (never DDC/CI VCP on external monitors)."""
    if HAS_SBC:
        try:
            vals = sbc.get_brightness(method="wmi")
            if isinstance(vals, list) and vals:
                return int(vals[0])
            if isinstance(vals, (int, float)):
                return int(vals)
        except Exception:
            pass
    return 50


def set_brightness_value(val: int):
    """Set built-in laptop panel brightness via WMI only so external monitors never flicker."""
    if HAS_SBC:
        try:
            sbc.set_brightness(max(0, min(100, int(val))), method="wmi")
        except Exception:
            pass


def lock_workstation():
    _user32.LockWorkStation()


def sleep_workstation():
    """Put PC to sleep (Suspend, not Hibernate) via powrprof.SetSuspendState."""
    try:
        _powrprof.SetSuspendState(False, False, False)
    except Exception:
        pass


def restart_workstation():
    subprocess.Popen(["shutdown", "/r", "/t", "0"], creationflags=NO_WINDOW)


def shutdown_workstation():
    subprocess.Popen(["shutdown", "/s", "/t", "0"], creationflags=NO_WINDOW)


def trigger_snip():
    try:
        subprocess.Popen(["explorer.exe", "ms-screenclip:"])
    except Exception:
        pass


def trigger_clipboard_history():
    try:
        VK_LWIN, VK_V = 0x5B, 0x56
        _user32.keybd_event(VK_LWIN, 0, 0, 0)
        _user32.keybd_event(VK_V, 0, 0, 0)
        _user32.keybd_event(VK_V, 0, 2, 0)
        _user32.keybd_event(VK_LWIN, 0, 2, 0)
    except Exception:
        pass
