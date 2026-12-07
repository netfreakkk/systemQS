"""Persistent JSON configuration and AppData cache paths for Origin Island v3."""

import copy
import json
import os
import sys

IS_FROZEN = getattr(sys, "frozen", False)
ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP_DIR = os.path.dirname(os.path.abspath(sys.executable)) if IS_FROZEN else ROOT_DIR
APPDATA_DIR = os.path.join(os.environ.get("LOCALAPPDATA", ROOT_DIR), "OriginIsland")
DATA_DIR = APPDATA_DIR if IS_FROZEN else ROOT_DIR
CONFIG_PATH = os.path.join(DATA_DIR, "config.json")
LYRICS_CACHE_PATH = os.path.join(APPDATA_DIR, "lyrics_cache.json")
WALLPAPER_THUMBS_DIR = os.path.join(APPDATA_DIR, "wallpapers", "thumbs")

DEFAULT_CONFIG = {
    "notch_mode": "auto_stealth",  # "auto_stealth" | "always_visible"
    "idle_style": "clock",         # "clock" | "eyes"
    "appbar_reserve": False,
    "alt_hotkey": True,            # Alt+Space
    "mic_hotkey": True,            # Ctrl+Alt+M
    "weather_lat": None,
    "weather_lon": None,
    "weather_city": "",
    "appearance": {
        "shape": "notch",          # "notch" | "island"
        "distance_from_top": 6,    # px when shape == "island"
        "surface": "glass",        # "glass" | "acrylic" | "black" | "pure_black" | "graphite" | "rose" | "lavender" | "peach" | "candy"
        "corner_radius": 24,
        "blur_strength": 88,
        "accent_tint": True,
    },
    "taskbar": {
        "enabled": False,
        "hide_stock_taskbar": True,
        "hide_over_maximized": True,
        "show_tray_info": True,
        "pinned_apps": [],
    },
    "widgets": {
        "day_clock_enabled": False,
        "day_clock_scale": 100,
        "day_clock_color": "#FFFFFF",
        "day_clock_pos": [72, 180],
        "detached_weather": False,
        "detached_weather_pos": [72, 340],
        "detached_stats": False,
        "detached_stats_pos": [260, 340],
        "game_bar_enabled": False,
    },
    "wallpaper": {
        "enabled": False,
        "active_path": "",
        "monitor": "primary",      # "primary" | "secondary" | "all"
        "muted": True,
        "volume": 0,
        "pause_on_fullscreen": True,
        "pause_on_maximized": True,
        "pause_on_battery": False,
        "backend": "auto",         # "auto" | "mpv" | "qt"
        "library": [],
    },
}


def ensure_appdata_dirs():
    """Ensure local cache directories exist."""
    os.makedirs(DATA_DIR, exist_ok=True)
    os.makedirs(APPDATA_DIR, exist_ok=True)
    os.makedirs(WALLPAPER_THUMBS_DIR, exist_ok=True)


def _deep_merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def load_config() -> dict:
    """Load config.json merged with DEFAULT_CONFIG; create it if missing."""
    ensure_appdata_dirs()
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                raw = json.load(f)
            if isinstance(raw, dict):
                return _deep_merge(DEFAULT_CONFIG, raw)
        except Exception:
            pass
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    save_config(cfg)
    return cfg


def save_config(cfg: dict):
    """Persist user settings to config.json atomically."""
    try:
        tmp = CONFIG_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)
        os.replace(tmp, CONFIG_PATH)
    except Exception:
        pass
