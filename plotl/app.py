"""Application entry point: python -m plotl [files...]"""

import sys
import traceback

from PySide6.QtWidgets import QApplication, QMessageBox

from plotl.ui.main_window import MainWindow


def _show_error(kind, value, trace):
    text = "".join(traceback.format_exception(kind, value, trace))
    if sys.stderr:  # None under pythonw
        print(text, file=sys.stderr)
    box = QMessageBox(QMessageBox.Icon.Critical, "PlotL error", str(value) or kind.__name__)
    box.setDetailedText(text)
    box.exec()


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("PlotL")
    sys.excepthook = _show_error
    window = MainWindow()
    window.show()
    for path in app.arguments()[1:]:
        window.import_path(path)
    if not window.sheet_windows():
        window.new_worksheet()
    sys.exit(app.exec())
