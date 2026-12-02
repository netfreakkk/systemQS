"""Visual tokens and scoped QSS styles for Origin Island.

All panel borders use explicit objectName selectors (#CardPanel, #ActionTile, etc.)
plus global `QLabel { border: none; background: transparent; }` so QFrame borders
never cascade onto child QLabels.
"""

GLASS_BG = (9, 13, 24, 232)
CARD_BG = "rgba(20, 27, 46, 0.72)"
CARD_BORDER = "rgba(255, 255, 255, 0.09)"

BASE_STYLESHEET = """
QLabel {
    border: none;
    background: transparent;
}
QFrame#CardPanel {
    background: rgba(20, 27, 46, 0.72);
    border: 1px solid rgba(255, 255, 255, 0.09);
    border-radius: 20px;
}
QFrame#BadgePill {
    background: rgba(139, 92, 246, 0.14);
    border: 1px solid rgba(167, 139, 250, 0.28);
    border-radius: 10px;
}
QPushButton#HeaderBtn {
    background: rgba(255, 255, 255, 0.07);
    color: #cbd5e1;
    border: 1px solid rgba(255, 255, 255, 0.12);
    border-radius: 14px;
    font-size: 11px;
}
QPushButton#HeaderBtn:hover {
    background: rgba(255, 255, 255, 0.18);
    color: #ffffff;
    border-color: rgba(255, 255, 255, 0.28);
}
QPushButton#HeaderBtn[pinned="true"] {
    background: rgba(139, 92, 246, 0.42);
    color: #ffffff;
    border: 1px solid rgba(167, 139, 250, 0.85);
}
QPushButton#CloseBtn {
    background: rgba(239, 68, 68, 0.16);
    color: #fca5a5;
    border: 1px solid rgba(239, 68, 68, 0.32);
    border-radius: 14px;
    font-size: 10px;
    font-weight: bold;
}
QPushButton#CloseBtn:hover {
    background: rgba(239, 68, 68, 0.45);
    color: #ffffff;
}
QPushButton#PillBtn {
    background: rgba(255, 255, 255, 0.06);
    color: #cbd5e1;
    border: 1px solid rgba(255, 255, 255, 0.10);
    border-radius: 14px;
    font-size: 8.5pt;
    padding: 0 10px;
    text-align: left;
}
QPushButton#PillBtn:hover {
    background: rgba(255, 255, 255, 0.13);
    color: #ffffff;
    border-color: rgba(255, 255, 255, 0.24);
}
QPushButton#ToolBtn {
    background: rgba(255, 255, 255, 0.06);
    color: #cbd5e1;
    border: 1px solid rgba(255, 255, 255, 0.10);
    border-radius: 13px;
    font-size: 8pt;
    font-weight: 600;
    padding: 0 8px;
}
QPushButton#ToolBtn:hover {
    background: rgba(139, 92, 246, 0.26);
    border-color: rgba(167, 139, 250, 0.55);
    color: #ffffff;
}
QMenu#GlassMenu {
    background: #101524;
    color: #e2e8f0;
    border: 1px solid rgba(255, 255, 255, 0.16);
    border-radius: 10px;
    padding: 6px;
}
QMenu#GlassMenu::item {
    padding: 6px 20px 6px 12px;
    border-radius: 6px;
}
QMenu#GlassMenu::item:selected {
    background: rgba(139, 92, 246, 0.35);
    color: #ffffff;
}
"""


def tile_stylesheet(accent_rgba: str = "rgba(52, 211, 153, 0.42)", bg_rgba: str = "rgba(16, 185, 129, 0.14)", active: bool = False) -> str:
    """Return clean scoped stylesheet for an ActionTile button."""
    bg = bg_rgba if active else "rgba(255, 255, 255, 0.045)"
    border = accent_rgba if active else "rgba(255, 255, 255, 0.08)"
    return f"""
        QPushButton#ActionTile {{
            background: {bg};
            border: 1px solid {border};
            border-radius: 13px;
            text-align: left;
        }}
        QPushButton#ActionTile:hover {{
            background: rgba(255, 255, 255, 0.11);
            border-color: rgba(255, 255, 255, 0.26);
        }}
    """
