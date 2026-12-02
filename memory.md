# Project Memory — Windows Origin Island (`systemqs`)

Last updated: 2026-12-02

---

## 1. Project Overview
- **Goal:** Replace/augment Windows Quick Settings with an Apple Dynamic Island / OriginOS Origin Island floating cockpit that stays 100% in-app (no launching external `ms-settings:` windows), opens wide rather than tall, sits centered on the primary display, and stays lightweight in CPU/RAM.
- **Workspace Path:** `d:\antigravity\systemqs`
- **Entrypoint:** `quick_settings.pyw` → `island.window.main()`
- **Hardware / Display Environment:**
  - Primary monitor: `EK240Y P6` (24-inch, `1920x1080`, `x=0, y=0`, center `X=960`).
  - Secondary laptop monitor: extended to the right (`1536x864` at `x=1920, y=-121`).
  - Desktop shortcut (`C:\Users\FREAK\Desktop\Quick Settings.lnk`) launches `wscript.exe` → `run.vbs` silently with zero console flash.

---

## 2. Evolution & Key Architectural Decisions

### Phase 1: Tkinter / CustomTkinter → PyQt6 Migration
- **Problem:** Tkinter `geometry()` animation caused stepped resizing, squished child labels, and DWM frame drops due to synchronous GDI device-context recreation.
- **Solution:** Rebuilt on **PyQt6** (`WA_TranslucentBackground`, `FramelessWindowHint`, `WindowStaysOnTopHint`, `Tool`) using `QPainter` anti-aliased paths and `QPropertyAnimation(self, b"geometry")` with `QEasingCurve.Type.OutBack` (`290ms`, overshoot `1.28`) for expansion and `InOutCubic` (`220ms`) for collapse.

### Phase 2: Modular Overhaul (`island/` Package)
Split the monolithic 2,200-line `quick_settings.pyw` into a clean package and resolved major visual/functional defects:
1. **QSS Border-Bleed Fix (`island/theme.py`):** Bare `QFrame { border: 1px solid ... }` rules previously cascaded onto child `QLabel`s (since `QLabel` inherits `QFrame` in Qt). Fixed via explicit `#CardPanel`, `#BadgePill`, `#VitalsBadge`, `#ActionTile`, `#HeaderBtn`, `#CloseBtn`, `#PillBtn`, `#ToolBtn`, and `#GlassMenu` selectors plus global `QLabel { border: none; background: transparent; }`.
2. **Floating Positioning:** Moved from `y=0` (obscured by monitor bezel) to `y=8` (`compact`: `400x38`, `expanded`: `960x406`, centered on `QApplication.primaryScreen()`).
3. **Desktop-Scoped Single-Instance IPC (`island/backend.py`, `island/window.py`):** `QLocalServer` / `QLocalSocket` uses `OriginIsland_IPC_<desktop_tag>` (`_get_desktop_tag()` via `GetThreadDesktop` + `GetUserObjectInformationW`). Subsequent launches send `TOGGLE` to the existing instance on the same Windows desktop; sandboxed `exebox` test runs never hijack `WinSta0\Default`.
4. **Global Hotkey Safety:** Uses `QAbstractNativeEventFilter` (`_HotkeyFilter`) + `RegisterHotKey(None, 101, MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, ord("Q"))` with explicit `ctypes` `argtypes`/`restype` instead of `winId()` inside `__init__`, avoiding premature HWND creation crashes.

---

## 3. Codebase Map & Module Responsibilities

| File | Responsibility |
|---|---|
| `quick_settings.pyw` | Thin entrypoint calling `island.window.main()`. |
| `island/theme.py` | Dark-glass palette tokens (`GLASS_BG`), `BASE_STYLESHEET`, and `tile_stylesheet()` helper. |
| `island/widgets.py` | `ThickLiquidSlider` (drag, click, wheel `±4%`, `seekRequested`, custom label), `WaveformVisualizer` (sleeps at 0% CPU when paused), `ActionTile` (icon, status dot `●`, elided subtitle, right-click signal), `VitalGauge` (gradient `QProgressBar`). |
| `island/backend.py` | `NO_WINDOW` (`CREATE_NO_WINDOW`), `format_duration()`, `clean_app_name()`, `parse_netsh_networks()`, `AudioController` (`pycaw` render endpoint listing, `SetDefaultDevice`, cached `EndpointVolume`, mic mute), `apply_gamma_all_displays()` (multi-display `SetDeviceGammaRamp`), brightness getters/setters (`screen_brightness_control`), snip (`ms-screenclip:`), clipboard (`Win+V`). |
| `island/workers.py` | `MediaWorker` (`winsdk` SMTC polling with track-change-only thumbnail reads), `TelemetryWorker` (CPU, RAM, battery + ETA, system drive, net speed, live `netsh wlan show interfaces`), `WifiScanWorker` (available SSIDs + saved profiles), WinRT Bluetooth `Radio` query/toggle (`query_bluetooth_state`, `toggle_bluetooth_radio`). |
| `island/window.py` | `OriginIslandWindow` (3-column cockpit, smoked obsidian + radial aurora glass paint, inline toast `hdr_toast`, 2×3 quick tiles, Wi-Fi drawer, autosaved `scratchpad.txt`, power dock, `shutdown_app()`), `_HotkeyFilter`, `QLocalServer` IPC, `QSystemTrayIcon`. |
| `run.vbs` / `start.bat` | Silent (`wscript`) and fallback batch launchers targeting `pythonw.exe`. |
| `add_to_startup.bat` / `remove_from_startup.bat` | Manage `%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\QuickSettings.lnk` (points to `wscript.exe` → `run.vbs`). |
| `install.bat` / `requirements.txt` | Installs `PyQt6>=6.6.0`, `winsdk>=1.0.0b10`, `pycaw>=20230407`, `comtypes>=1.2.0`, `screen-brightness-control>=0.22.0`, `psutil>=5.9.0`. |
| `run_debug.py` | Diagnostic launcher logging startup/exceptions to `error.log`. |

---

## 4. Controls & Implemented Features
- **Compact Pill (`400x38`):** Mini rounded album art (`22x22` when active), 5-bar waveform, elided track title or `✦ ORIGIN ISLAND`, active VPN shield badge (`🛡️`), Pomodoro badge (`⏱ mm:ss`), live download speed, clock.
- **Summon / Dismiss:** Hover or click pill, double-click Desktop shortcut (IPC `TOGGLE`), `Ctrl + Alt + Q` globally, `Esc` when focused, `📌` Pin button, or Tray icon menu.
- **Column 1 — Media Studio:** Source app label (`Spotify`, `Chrome`, `Edge`, etc.), cached `74x74` rounded album art, `mm:ss / mm:ss` seekable timeline (`try_change_playback_position_async` in 100ns ticks), `⏮`/`▶/⏸`/`⏭`/`🔊/🔇`, active render output device switcher (`AudioUtilities.SetDefaultDevice`).
- **Column 2 — Sliders & 2×3 Quick Tiles:**
  - Master Volume & Debounced Screen Brightness (`55ms` `QTimer` + `threading.Lock`).
  - **VPN Shield:** Cloudflare WARP CLI (`C:\Program Files\Cloudflare\Cloudflare WARP\warp-cli.exe`, registered Free client) with fallback to `rasdial` and tunnel adapter inspection; adaptive polling (3s expanded / 8s collapsed).
  - **Wi-Fi:** Live connected SSID/signal + in-app scanner drawer marking saved profiles (`★`) and connecting via `netsh wlan connect`.
  - **Bluetooth:** Native WinRT `RadioKind.BLUETOOTH` state & 1-click toggle.
  - **Microphone:** Hardware capture endpoint mute toggle (`AudioUtilities.GetMicrophone()`).
  - **Night Light:** 4-stage multi-monitor hardware LUT (`6500K` / `4200K` / `3400K` / `2600K`; right-click resets to `6500K`).
  - **Focus Mode:** 25-minute Pomodoro timer (right-click resets to `25:00`).
- **Column 3 — Vitals, Scratchpad & Power Dock:** CPU, RAM, Battery (with remaining time), System Drive storage, `✂️ Snip`, `📝 Note` (autosaves to `scratchpad.txt`), `📋 Clip`, and Lock / Sleep / Restart / Shut Down (`✓?` 2.5s double-click guard on Restart & Shut Down).

---

## 5. Known Constraints & Gotchas
1. **Agent Terminal (`exebox` Desktop) vs. User Desktop:** Commands spawned inside the agent sandbox run on `WinSta0\exebox-...`, not `WinSta0\Default`. GUI windows launched from agent commands are invisible on the user's screen; always launch via Windows Explorer / Desktop shortcut / `run.vbs` for live desktop visibility.
2. **Qt6 High-DPI & `ctypes` Signatures:** Do not set deprecated `QT_AUTO_SCREEN_SCALE_FACTOR`. Always define explicit `argtypes`/`restype` for Win32 APIs (`RegisterHotKey`/`UnregisterHotKey`) on 64-bit Windows.
3. **Cloudflare WARP Headless Mode:** `warp-cli.exe` communicates directly with `warp-svc.exe`; avoid launching `Cloudflare WARP.exe` GUI to prevent duplicate setup popups.
4. **Hover + Popup Menu Guard:** `_check_auto_collapse()` must check `_menu_open`, `QApplication.activePopupWidget()`, and slider `_dragging` flags so popup menus and edge drags do not prematurely collapse the panel.
