"""Liquid Glass, Acrylic, and jet-black surface presets + strictly scoped QSS for Origin Island v3."""

NOTCH_BG = (5, 5, 7, 245)
STEALTH_BG = (5, 5, 7, 240)
DEFAULT_ACCENT = "#6366F1"

SURFACE_PRESETS: dict[str, dict] = {
    "glass": {
        "label": "Glass",
        "fill": (18, 20, 28, 138),
        "rim": (255, 255, 255, 42),
        "blur": "blur",
        "swatch": "#475569",
    },
    "acrylic": {
        "label": "Acrylic",
        "fill": (20, 22, 32, 178),
        "rim": (255, 255, 255, 36),
        "blur": "acrylic",
        "swatch": "#334155",
    },
    "black": {
        "label": "Black",
        "fill": (7, 7, 10, 242),
        "rim": (255, 255, 255, 24),
        "blur": "none",
        "swatch": "#0B0B10",
    },
    "pure_black": {
        "label": "Pure Black",
        "fill": (0, 0, 0, 255),
        "rim": (255, 255, 255, 12),
        "blur": "none",
        "swatch": "#000000",
    },
    "graphite": {
        "label": "Graphite",
        "fill": (34, 36, 46, 220),
        "rim": (255, 255, 255, 34),
        "blur": "blur",
        "swatch": "#3F3F46",
    },
    "rose": {
        "label": "Rosé",
        "fill": (58, 18, 34, 166),
        "rim": (251, 113, 133, 60),
        "blur": "blur",
        "swatch": "#BE123C",
    },
    "lavender": {
        "label": "Lavender",
        "fill": (34, 24, 62, 166),
        "rim": (167, 139, 250, 62),
        "blur": "blur",
        "swatch": "#7C3AED",
    },
    "peach": {
        "label": "Peach",
        "fill": (58, 30, 18, 166),
        "rim": (251, 146, 60, 58),
        "blur": "blur",
        "swatch": "#EA580C",
    },
    "candy": {
        "label": "Candy Glass",
        "fill": (44, 18, 52, 154),
        "rim": (244, 114, 182, 68),
        "blur": "acrylic",
        "swatch": "#DB2777",
    },
}

BASE_STYLESHEET = """
QLabel {
    border: none;
    background: transparent;
}
QFrame#NotchCard {
    background: rgba(16, 18, 26, 0.56);
    border: 1px solid rgba(255, 255, 255, 0.08);
    border-radius: 14px;
}
QFrame#BentoTile {
    background: rgba(255, 255, 255, 0.045);
    border: 1px solid rgba(255, 255, 255, 0.08);
    border-radius: 13px;
}
QFrame#BentoTile:hover {
    background: rgba(255, 255, 255, 0.075);
    border-color: rgba(255, 255, 255, 0.16);
}
QFrame#SubCard {
    background: rgba(255, 255, 255, 0.04);
    border: 1px solid rgba(255, 255, 255, 0.07);
    border-radius: 11px;
}
QPushButton#TopNavBtn {
    background: transparent;
    border: none;
    border-radius: 8px;
    padding: 0px;
}
QPushButton#TopNavBtn:hover {
    background: rgba(255, 255, 255, 0.10);
}
QPushButton#TopNavBtn[active="true"] {
    background: rgba(255, 255, 255, 0.15);
    border: 1px solid rgba(255, 255, 255, 0.22);
}
QPushButton#HeaderBtn {
    background: rgba(255, 255, 255, 0.06);
    border: 1px solid rgba(255, 255, 255, 0.09);
    border-radius: 11px;
}
QPushButton#HeaderBtn:hover {
    background: rgba(255, 255, 255, 0.16);
}
QPushButton#ToolBtn {
    background: rgba(255, 255, 255, 0.06);
    color: #CBD5E1;
    border: 1px solid rgba(255, 255, 255, 0.09);
    border-radius: 9px;
    font-size: 8pt;
    font-weight: 600;
    padding: 0 8px;
}
QPushButton#ToolBtn:hover {
    background: rgba(139, 92, 246, 0.24);
    border-color: rgba(167, 139, 250, 0.50);
    color: #F8FAFC;
}
QPushButton#ToolBtn[active="true"] {
    background: rgba(139, 92, 246, 0.28);
    border-color: rgba(167, 139, 250, 0.62);
    color: #F8FAFC;
}
QPushButton#DockBtn {
    background: transparent;
    border: none;
    border-radius: 10px;
    color: #94A3B8;
    font-size: 8pt;
    font-weight: 600;
    padding: 4px 10px;
}
QPushButton#DockBtn:hover {
    background: rgba(255, 255, 255, 0.08);
    color: #F8FAFC;
}
QPushButton#DockBtn[active="true"] {
    background: rgba(139, 92, 246, 0.24);
    border: 1px solid rgba(167, 139, 250, 0.45);
    color: #F8FAFC;
}
QScrollArea {
    background: transparent;
    border: none;
}
QScrollBar:vertical {
    background: transparent;
    width: 5px;
    margin: 2px 0;
}
QScrollBar::handle:vertical {
    background: rgba(255, 255, 255, 0.16);
    border-radius: 2px;
    min-height: 18px;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}
QMenu#GlassMenu {
    background: rgba(14, 15, 22, 0.96);
    color: #E2E8F0;
    border: 1px solid rgba(255, 255, 255, 0.14);
    border-radius: 10px;
    padding: 5px;
}
QMenu#GlassMenu::item {
    padding: 6px 18px 6px 12px;
    border-radius: 6px;
}
QMenu#GlassMenu::item:selected {
    background: rgba(139, 92, 246, 0.34);
    color: #FFFFFF;
}
"""


def tile_stylesheet(accent_rgba: str = "rgba(52, 211, 153, 0.42)", bg_rgba: str = "rgba(16, 185, 129, 0.14)", active: bool = False) -> str:
    bg = bg_rgba if active else "rgba(255, 255, 255, 0.045)"
    border = accent_rgba if active else "rgba(255, 255, 255, 0.08)"
    return f"""
        QPushButton#ActionTile {{
            background: {bg};
            border: 1px solid {border};
            border-radius: 11px;
            text-align: left;
        }}
        QPushButton#ActionTile:hover {{
            background: rgba(255, 255, 255, 0.10);
            border-color: rgba(255, 255, 255, 0.22);
        }}
    """
