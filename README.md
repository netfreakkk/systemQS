# 🏝️ Windows Origin Island — Liquid Glass Cockpit

A modular, hardware-accelerated **PyQt6** Origin Island / Apple Dynamic Island Quick Settings cockpit for Windows 10 & 11 (`d:\antigravity\systemqs`).

---

## 📁 Structure

- [quick_settings.pyw](file:///d:/antigravity/systemqs/quick_settings.pyw) — Silent launcher entrypoint
- [island/window.py](file:///d:/antigravity/systemqs/island/window.py) — Floating glass island window, `OutBack` spring morph, global hotkey (`Ctrl+Alt+Q`), IPC, and tray menu
- [island/widgets.py](file:///d:/antigravity/systemqs/island/widgets.py) — `ThickLiquidSlider` (drag + wheel), `WaveformVisualizer`, `ActionTile`, and `VitalGauge`
- [island/workers.py](file:///d:/antigravity/systemqs/island/workers.py) — `MediaWorker`, `TelemetryWorker`, `WifiScanWorker`, and WinRT Bluetooth radio controller
- [island/backend.py](file:///d:/antigravity/systemqs/island/backend.py) — `AudioController` (`pycaw`), multi-monitor hardware gamma Night Light, `parse_netsh_networks`, and Windows power/tool actions
- [island/theme.py](file:///d:/antigravity/systemqs/island/theme.py) — Scoped dark-glass tokens and QSS rules

---

## 🚀 Controls & Features

- **Summon / Collapse:** Hover or click the top-center capsule, press **`Ctrl + Alt + Q`** globally, press **`Esc`** when focused, or double-click the Desktop shortcut.
- **Media Studio (`winsdk`):** Source app detection, cached rounded album art (plus mini compact-pill art), dancing equalizer bars, `mm:ss / mm:ss` seekable timeline, transport controls, and active audio output switcher.
- **2×3 Quick Control Grid:**
  - **🛡️ VPN Shield:** 1-click Cloudflare WARP toggle + `rasdial`/tunnel detection.
  - **📶 Wi-Fi:** Live SSID/signal + in-app scanner with saved profile markers & click-to-connect.
  - **🔵 Bluetooth:** Native WinRT Bluetooth radio toggle.
  - **🎙️ Microphone:** 1-click hardware mic mute toggle.
  - **🌙 Night Light:** 4-stage multi-monitor hardware gamma (`6500K` → `2600K`; right-click resets to `6500K`).
  - **⏱️ Focus Mode:** 25-minute Pomodoro timer (right-click resets).
- **Vitals, Scratchpad & Power Dock:** CPU, RAM, Battery (with remaining time), System Drive, autosaved `scratchpad.txt`, Snip, Clipboard History, and double-click-guarded Restart / Shut Down.
