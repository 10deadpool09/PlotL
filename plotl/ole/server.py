"""Run PlotL as the OLE server: Windows starts it when a figure is opened."""

from __future__ import annotations

import logging
import sys

from comtypes.server.localserver import ClassFactory
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from plotl import plugins, project
from plotl.config import Settings
from plotl.ole.figure import Figure
from plotl.ole.objects import FigureServer
from plotl.ole.winapi import OleInitialize
from plotl.ui.main_window import MainWindow

log = logging.getLogger("plotl.ole")


class Editor:
    """Connects a FigureServer to a PlotL window."""

    def __init__(self, app: QApplication, loaded_plugins):
        self.app, self.plugins = app, loaded_plugins
        self.server = None
        self.window = None

    # ---- called by the server, from inside COM calls --------------------
    def show(self, server):
        self.server = server
        if self.window is None:
            self.window = MainWindow(self.plugins)
            self.window.open_embedded(self, server.figure.document)
        self.window.showNormal()
        self.window.raise_()
        self.window.activateWindow()

    def hide(self):
        if self.window is not None:
            self.window.hide()

    def released(self):
        """The document let go of the object."""
        if self.server is not None:
            self.server.site = None
        if self.window is None or not self.window.isVisible():
            QTimer.singleShot(200, self.app.quit)

    # ---- called by the window --------------------------------------------
    @property
    def title(self) -> str:
        return f"Figure in {self.server.host[1] or self.server.host[0] or 'document'}"

    def update(self, document: project.Project) -> None:
        old = self.server.figure
        self.server.update(Figure(document, old.width_cm, old.height_cm, old.font_size))

    def closed(self) -> None:
        QTimer.singleShot(1000, self.app.quit)  # even if finishing fails
        self.server.finish()


def run() -> None:
    log_path = Settings.path().parent / "ole.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    handler = logging.FileHandler(log_path, mode="w", encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(name)s %(levelname)s %(message)s"))
    for name in ("plotl.ole", "comtypes.server", "comtypes._vtbl", "comtypes._comobject"):
        logger = logging.getLogger(name)
        logger.addHandler(handler)
        logger.setLevel(logging.DEBUG if name == "plotl.ole" else logging.ERROR)

    app = QApplication(sys.argv)
    app.setApplicationName("PlotL")
    app.setQuitOnLastWindowClosed(False)
    sys.excepthook = lambda *info: log.error("unhandled", exc_info=info)
    OleInitialize(None)
    editor = Editor(app, plugins.load())
    factory = ClassFactory(FigureServer, editor)
    log.debug("class registered")

    # started by COM but never asked for an object: do not linger
    QTimer.singleShot(120_000, lambda: editor.server or editor.window or app.quit())
    app.exec()
    factory._revoke_class()
    log.debug("exit")
