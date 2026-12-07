# 🏝️ Windows Origin Island v3 — Liquid Glass Notch & Desktop Ecosystem

A **PyQt6 + mpv** Dynamic Island / NotchPixel-inspired cockpit & desktop customization suite for Windows 10 & Windows 11 (`24H2/25H2`), featuring true **Liquid Glass / Acrylic** translucency, a compact top-icon Bento Dashboard, transient **Volume/Mic HUDs**, a **Floating Glass Pill Taskbar**, **Desktop Day Clock**, **Drag-Out Desktop Widgets**, **LAN Phone QR Bridge**, and a **Win11 24H2/25H2 `mpv` GPU Live Video Wallpaper Engine**.

---

## 📁 Architecture

- [quick_settings.pyw](quick_settings.pyw) — Thin launcher entrypoint (`island.window.main()`)
- [island/config.py](island/config.py) — Persistent `config.json` v3 settings (`appearance`, `taskbar`, `widgets`, `wallpaper`) + frozen-safe `%LOCALAPPDATA%\OriginIsland` paths
- [island/glass.py](island/glass.py) — Windows 10/11 DWM blur-behind & acrylic region helper, working-set trim, and `atexit`-safe stock taskbar visibility helper
- [island/theme.py](island/theme.py) — 9 material presets (`Glass`, `Acrylic`, `Black`, `Pure Black`, `Graphite`, `Rosé`, `Lavender`, `Peach`, `Candy Glass`) & scoped QSS
- [island/icons.py](island/icons.py) — High-DPI monochrome SVG vector icons (`QSvgRenderer`)
- [island/display.py](island/display.py) — Logical DIP vs physical pixel `DisplayManager`, hidden-anchor `AppBarManager`, and `WindowAwarenessMonitor` (`±180px`, `90ms` dwell, `d3d_fullscreen`)
- [island/wallpaper.py](island/wallpaper.py) — Pure Win32 child `HWND` desktop layer injector (`Win11 24H2/25H2 Progman -> child WorkerW -> SHELLDLL_DefView` + `Win10 WorkerW`), `MpvVideoBackend` (D3D11 + cached 1080p proxy + 15s pause reclaim + JSON IPC), lazy `QtVideoBackend` fallback, and `ffmpeg` fast thumbnail generator
- [island/desktop_widgets.py](island/desktop_widgets.py) — `DesktopDayClockWidget`, drag-out `DetachedWeatherWidget` & `DetachedStatsWidget`, and click-through `GameBarOverlay`
- [island/taskbar.py](island/taskbar.py) — Centered Floating Glass Pill Taskbar (`EnumWindows`, `DWMWA_CLOAKED` filtering, app switching, clock & net tooltip)
- [island/phone_bridge.py](island/phone_bridge.py) — On-demand LAN HTTP server + QR generator for two-way streaming Phone ↔ PC file transfers, clipboard sync, and wireless mobile trackpad
- [island/settings_window.py](island/settings_window.py) — Categorized sidebar Settings UI (`General`, `Appearance`, `Taskbar`, `Widgets`, `Live Wallpaper`, `Shortcuts`)
- [island/widgets.py](island/widgets.py) — `paint_notch_surface`, `TopNavStrip`, `CalendarBentoCard`, `DraggableBentoCard`, wavy `ThickLiquidSlider`, `ToggleSwitch`, `FocusRingWidget`, `EyedropperOverlay`
- [island/workers.py](island/workers.py) — `MediaWorker`, thread-isolated `TelemetryWorker` (CPU, `nvidia-smi` GPU %/°C, RAM, Net, Audio), `WeatherWorker` (Open-Meteo Hi/Lo), `LyricsWorker`, `ClipboardMonitor`, `VpnController`, `BluetoothController`
- [island/window.py](island/window.py) — Liquid Glass notch (`196×28` idle / `320×28` media / `264×28` Mini HUD / `132×5` stealth / `564×258` 7-tab cockpit with lazy Tabs `1..6`), hotkeys (`Ctrl+Alt+Q`, `Alt+Space`, `Ctrl+Alt+M`)
- [installer/build.ps1](installer/build.ps1) — PyInstaller + Inno Setup 6 pipeline to build standalone `dist/OriginIslandSetup.exe` (including bundled `mpv.exe` and `ffmpeg.exe`)

---

## 📦 Build Standalone Setup Installer (`OriginIslandSetup.exe`)

Requires Python 3.12+, `pyinstaller`, Inno Setup 6 (`ISCC.exe`), `mpv.exe`, and `ffmpeg.exe`:

```powershell
powershell -ExecutionPolicy Bypass -File installer\build.ps1
```
