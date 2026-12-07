# Project Memory — Windows Origin Island (`systemqs`)

Last updated: 2026-12-07 (v3 Memory Optimization + Lazy Architecture)

---

## 1. Project Overview
- **Goal:** Provide a **NotchPixel-inspired**, hardware-accelerated Liquid Glass Dynamic Notch & Windows desktop customization suite for Windows 10 & Windows 11 (`24H2/25H2` build `26300`).
- **Workspace Path:** `d:\antigravity\systemqs`
- **Entrypoint:** `quick_settings.pyw` → `island.window.main()`
- **Standalone Setup Installer:** `dist\OriginIslandSetup.exe` (`123.9 MB` Inno Setup 6 + PyInstaller `--onedir` build via `installer\build.ps1`), bundling Python, PyQt6, `winsdk`, `pycaw`, `mpv.exe`, `vulkan-1.dll`, and `ffmpeg.exe`. Frozen installs store `config.json`, `scratchpad.txt`, and `error.log` in `%LOCALAPPDATA%\OriginIsland`.
- **Desktop Shortcut:** `C:\Users\FREAK\Desktop\Quick Settings.lnk` → `wscript.exe` → `run.vbs`
- **External Open-Source Tools Used:**
  - `mpv` (`mpv-player.mpv-CI.MSVC` v0.42.0 via WinGet) — GPU hardware live video wallpaper renderer via `--wid=<hwnd>` & named-pipe JSON IPC.
  - `ffmpeg` (`Gyan.FFmpeg` v9.0.2 via WinGet) — Instant `320×180` JPG video thumbnail generation.

---

## 2. v3 Architecture & Module Map

| File | Responsibility |
|---|---|
| `island/config.py` | Persistent `config.json` v3 schema (`appearance`, `taskbar`, `widgets`, `wallpaper`, `alt_hotkey`, `mic_hotkey`). |
| `island/glass.py` | Clean rounded window front-activation (`bring_window_to_front`), `trim_process_working_set()` (`SetProcessWorkingSetSize(-1, -1, -1)`), and `atexit`-guarded `set_stock_taskbar_visible` (`Shell_TrayWnd`), avoiding Win11 DWM square blur box artifacts on concave ARGB notch corners. |
| `island/theme.py` | 9 translucent/matte material presets (`glass`, `acrylic`, `black`, `pure_black`, `graphite`, `rose`, `lavender`, `peach`, `candy`) + scoped QSS. |
| `island/wallpaper.py` | Pure Win32 `STATIC` host `HWND` embedded into `Win11 24H2+ Progman -> child WorkerW` (or `Win10 top-level WorkerW` / `Progman` below `SHELLDLL_DefView`); `MpvVideoBackend` spawning `mpv.exe` directly with lean cache/scaler/thread flags, cached `ffmpeg` `1080p` proxy transcoding for `>1080p` sources on `<=2560p` screens, `15s` paused backend reclaim, lazy `QtVideoBackend` (`QtMultimedia`) fallback, + `ffmpeg` thumbs. |
| `island/desktop_widgets.py` | `DesktopDayClockWidget` (spaced typographic weekday/date/time, scale/color/drag), `DetachedWeatherWidget`, `DetachedStatsWidget` (CPU/GPU/RAM/Net), and `GameBarOverlay`. |
| `island/taskbar.py` | `FloatingTaskbarWindow` centered bottom glass pill dock (`EnumWindows` + `DWMWA_CLOAKED`), auto-hide over maximized/fullscreen apps. |
| `island/phone_bridge.py` | LAN `ThreadingHTTPServer` + lazy `qrcode` PNG pixmap for two-way streaming Phone ↔ PC transfers (`256 KB` chunked upload/download saving Phone → PC files to `Downloads\OriginIsland`), clipboard sync, and browser trackpad/media remote. |
| `island/settings_window.py` | Sidebar Settings window (`General`, `Appearance`, `Taskbar`, `Widgets`, `Live Wallpaper`, `Shortcuts`). |
| `island/widgets.py` | `paint_notch_surface` (Notch vs Floating Island + specular rim + glass blur), `TopNavStrip`, `CalendarBentoCard`, `DraggableBentoCard` (drag-out detach), wavy `ThickLiquidSlider`, `ToggleSwitch`, `DropChipWidget`, `EyedropperOverlay`. |
| `island/workers.py` | `TelemetryWorker` (added `nvidia-smi` GPU %/°C + fast audio polling), `WeatherWorker` (Open-Meteo Hi/Lo + `ok: True`), `MediaWorker`, `LyricsWorker`, `ClipboardMonitor`, `VpnController`, `BluetoothController`. |
| `island/window.py` | `OriginIslandWindow` (`196×28` idle / `320×28` media / `264×28` Mini HUD / `132×5` stealth / `564×258` 7-tab cockpit with eager Bento tab 0 and lazy Tabs `1..6`, lazy desktop companions & Settings, downscaled `160×80` album backdrop, no `QGraphicsOpacityEffect`, working-set trim), `Ctrl+Alt+Q`, `Alt+Space`, `Ctrl+Alt+M`. |

---

## 3. Why Live Wallpaper Failed Previously & How v3 Fixed It
1. **Windows 11 24H2/25H2 `Progman` Hierarchy + `WS_EX_LAYERED` Swapchain Conflict:** `v2.1` attached a Qt `QWidget` with `WS_EX_LAYERED` inside `Progman` BEFORE calling `self._host.show()`, which broke D3D11/WMF video presentation and let Qt reset styles/logical rect. `v3` creates a native Win32 child `HWND` (`CreateWindowExW`) strictly inside `Progman`'s child `WorkerW` (tier 1), top-level `WorkerW` (tier 2), or `Progman` below `SHELLDLL_DefView` (tier 3) without `WS_EX_LAYERED`, and renders via **`mpv --wid=<hwnd> --vo=gpu`** (with fixed `QtVideoBackend` fallback).
2. **`pause_on_battery: true` on Laptop:** Existing `config.json` had `pause_on_battery: true`, pausing playback whenever unplugged. Updated to `false`.
3. **Settings Label Background & `QFont` Types:** Ensure `QLabel { background: transparent; border: none; }` in sub-windows and pass `int` point sizes to `QFont(...)`.
4. **SMTC Wallpaper Isolation & Speed:** `mpv.exe` launches with `--media-controls=no --input-media-keys=no`, and `MediaWorker` caches `MediaManager.request_async()` + event hooks while ignoring `mpv`/`originisland`/`python`/wallpaper titles.
5. **Laptop WMI Brightness Isolation:** `get_initial_brightness` and `set_brightness_value` pass `method="wmi"` strictly so external DDC/CI `VCP` monitors (`Acer P6`) never receive flickering brightness writes.

---

## 4. RAM & Startup Footprint Optimizations
- **`pythonw.exe` UI & Lazy Modules:** Lazy-imports `desktop_widgets`, `taskbar`, `phone_bridge`, `settings_window`, `qrcode`, and `PyQt6.QtMultimedia`; builds Tabs `1..6` lazily on first open; caches metadata without keeping raw `thumb_bytes` (downscales backdrop to `160×80` and art thumbnail to `64×64`); removed `QGraphicsOpacityEffect` offscreen compositor buffer; trims process working set (`trim_process_working_set()`) 2.6s after startup and after collapse.
  - Measured `OriginIslandWindow` startup idle (after trim): **5.3–13.8 MB RSS / 55.8–55.9 MB Private** (down from **115.6–134.5 MB RSS / 64.3–75.1 MB Private**); after opening all 7 tabs: **45.5 MB RSS / 63.1 MB Private**.
- **`mpv.exe` Live Wallpaper:** Resolves `mpv.exe` directly (eliminating `mpv.com` wrapper), passes `--vo=gpu --gpu-api=d3d11 --hwdec=no --cache=no --demuxer-max-bytes=2MiB --demuxer-max-back-bytes=512KiB --scale=bilinear --dscale=bilinear --tscale=linear --sub=no --vd-lavc-threads=2`, generates a background cached `1080p` H.264 proxy for `>1920p` sources on `<=2560p` screens, and destroys/reclaims `mpv.exe` after 15s of pause (auto-respawning on resume).
  - Measured `10011.mp4` (`1920×1080`) active `mpv` decode inside a Win32 `STATIC` child `HWND`: **171.2 MB RSS / 169.4 MB Private (~4.8% CPU)** (down from **299.3 MB RSS / 300.1 MB Private** with `mpv.com` + `d3d11va` hwdec; drops to **0 MB** when paused >15s). Without live wallpaper, live `pythonw.exe` runs at **32.2 MB RSS / 87.1 MB Private** (and **5.3–13.8 MB RSS / 55.8–55.9 MB Private** at trimmed startup).
