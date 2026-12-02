"""Windows system controllers and pure parsing helpers for Origin Island."""

import os
import ctypes
import subprocess
import threading

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
WARP_CLI = r"C:\Program Files\Cloudflare\Cloudflare WARP\warp-cli.exe"

try:
    import screen_brightness_control as sbc
    HAS_SBC = True
except ImportError:
    HAS_SBC = False

try:
    from pycaw.pycaw import AudioUtilities
    from pycaw.constants import EDataFlow, DEVICE_STATE
    HAS_PYCAW = True
except ImportError:
    HAS_PYCAW = False


def get_desktop_tag() -> str:
    """Return a sanitized name of the active Windows desktop for isolated IPC."""
    try:
        u32 = ctypes.windll.user32
        h_desk = u32.GetThreadDesktop(ctypes.windll.kernel32.GetCurrentThreadId())
        buf = ctypes.create_unicode_buffer(256)
        needed = ctypes.c_ulong()
        if u32.GetUserObjectInformationW(h_desk, 2, buf, 512, ctypes.byref(needed)) and buf.value:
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
    """Cached pycaw audio controller for speakers, output switching, and microphone mute."""

    def __init__(self):
        self._spk_vol = None
        self._spk_name = "Default Speakers"
        self._mic_vol = None

    def refresh_speaker(self):
        if not HAS_PYCAW:
            return None
        try:
            dev = AudioUtilities.GetSpeakers()
            self._spk_vol = dev.EndpointVolume
            self._spk_name = dev.FriendlyName
            return self._spk_vol
        except Exception:
            self._spk_vol = None
            return None

    def get_speaker_state(self) -> tuple[int, bool, str]:
        if not HAS_PYCAW:
            return 50, False, "Unavailable"
        vol = self._spk_vol or self.refresh_speaker()
        if not vol:
            return 50, False, "Default Speakers"
        try:
            return int(round(vol.GetMasterVolumeLevelScalar() * 100)), bool(vol.GetMute()), self._spk_name
        except Exception:
            vol = self.refresh_speaker()
            if vol:
                try:
                    return int(round(vol.GetMasterVolumeLevelScalar() * 100)), bool(vol.GetMute()), self._spk_name
                except Exception:
                    pass
            return 50, False, self._spk_name

    def set_volume(self, pct: int) -> bool:
        if not HAS_PYCAW:
            return False
        vol = self._spk_vol or self.refresh_speaker()
        if not vol:
            return False
        try:
            vol.SetMasterVolumeLevelScalar(max(0.0, min(1.0, pct / 100.0)), None)
            return bool(vol.GetMute())
        except Exception:
            vol = self.refresh_speaker()
            if vol:
                try:
                    vol.SetMasterVolumeLevelScalar(max(0.0, min(1.0, pct / 100.0)), None)
                    return bool(vol.GetMute())
                except Exception:
                    pass
            return False

    def toggle_mute(self) -> bool | None:
        if not HAS_PYCAW:
            return None
        vol = self._spk_vol or self.refresh_speaker()
        if not vol:
            return None
        try:
            new_mute = not bool(vol.GetMute())
            vol.SetMute(new_mute, None)
            return new_mute
        except Exception:
            return None

    def list_output_devices(self) -> tuple[list[tuple[str, str]], str | None]:
        """Return ([(id, friendly_name), ...], active_default_id) for render devices only."""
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
            self.refresh_speaker()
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
            self._mic_vol = dev.EndpointVolume
            return True, bool(self._mic_vol.GetMute()), dev.FriendlyName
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
            gdi32 = ctypes.windll.gdi32
            ramp = (ctypes.c_ushort * 256 * 3)()
            for i in range(256):
                base = i * 257
                ramp[0][i] = min(65535, int(base * r_s))
                ramp[1][i] = min(65535, int(base * g_s))
                ramp[2][i] = min(65535, int(base * b_s))

            applied = False
            for dname in (r"\\.\DISPLAY1", r"\\.\DISPLAY2", r"\\.\DISPLAY3", r"\\.\DISPLAY4"):
                hdc = gdi32.CreateDCW(None, dname, None, None)
                if hdc:
                    gdi32.SetDeviceGammaRamp(hdc, ctypes.byref(ramp))
                    gdi32.DeleteDC(hdc)
                    applied = True
            if not applied:
                hdc = gdi32.CreateDCW(None, "DISPLAY", None, None)
                if hdc:
                    gdi32.SetDeviceGammaRamp(hdc, ctypes.byref(ramp))
                    gdi32.DeleteDC(hdc)
        except Exception:
            pass

    threading.Thread(target=_run, daemon=True).start()


def get_initial_brightness() -> int:
    if HAS_SBC:
        try:
            vals = sbc.get_brightness()
            if isinstance(vals, list) and vals:
                return int(vals[0])
            if isinstance(vals, (int, float)):
                return int(vals)
        except Exception:
            pass
    return 50


def set_brightness_value(val: int):
    if HAS_SBC:
        try:
            sbc.set_brightness(val)
        except Exception:
            pass


def trigger_snip():
    try:
        subprocess.Popen(["explorer.exe", "ms-screenclip:"])
    except Exception:
        pass


def trigger_clipboard_history():
    try:
        user32 = ctypes.windll.user32
        VK_LWIN, VK_V = 0x5B, 0x56
        user32.keybd_event(VK_LWIN, 0, 0, 0)
        user32.keybd_event(VK_V, 0, 0, 0)
        user32.keybd_event(VK_V, 0, 2, 0)
        user32.keybd_event(VK_LWIN, 0, 2, 0)
    except Exception:
        pass
