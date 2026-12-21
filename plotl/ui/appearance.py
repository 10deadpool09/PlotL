"""Light or dark colours for the application windows.

Graphs keep their own figure theme, so what is on screen is what gets exported.
"""

from __future__ import annotations

from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

_ORIGINAL = {}


def _dark_palette() -> QPalette:
    palette = QPalette()
    colors = {
        "Window": "#2b2b2b", "WindowText": "#e6e6e6", "Base": "#1e1e1e",
        "AlternateBase": "#262626", "Text": "#e6e6e6", "Button": "#353535",
        "ButtonText": "#e6e6e6", "ToolTipBase": "#353535", "ToolTipText": "#e6e6e6",
        "Highlight": "#2a6fb0", "HighlightedText": "#ffffff", "Link": "#6cb0f0",
        "PlaceholderText": "#8a8a8a", "Light": "#4a4a4a", "Midlight": "#404040",
        "Mid": "#303030", "Dark": "#181818", "Shadow": "#000000",
    }
    for role, color in colors.items():
        palette.setColor(getattr(QPalette.ColorRole, role), QColor(color))
    for role in ("WindowText", "Text", "ButtonText"):
        palette.setColor(QPalette.ColorGroup.Disabled, getattr(QPalette.ColorRole, role),
                         QColor("#777777"))
    return palette


def set_dark(dark: bool) -> None:
    app = QApplication.instance()
    if not _ORIGINAL:
        _ORIGINAL.update(style=app.style().name(), palette=QPalette(app.palette()))
    elif not dark:
        app.setStyle(_ORIGINAL["style"])
        app.setPalette(_ORIGINAL["palette"])
    if dark:
        app.setStyle("Fusion")  # the native Windows style ignores a custom palette
        app.setPalette(_dark_palette())


def is_dark(widget) -> bool:
    return widget.palette().color(QPalette.ColorRole.Base).lightness() < 128
