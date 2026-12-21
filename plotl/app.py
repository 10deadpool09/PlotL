"""Application entry point.

python -m plotl [files...]               open data files or a .plotl project
python -m plotl --run script.py [files]  run a script without any window
python -m plotl --register-ole           register for Word/PowerPoint and .plotl files
python -m plotl --unregister-ole         remove that registration
(add --dry-run to --register-ole to only list what would be written)
"""

from __future__ import annotations

import sys
import traceback
from pathlib import Path

from PySide6.QtWidgets import QApplication, QMessageBox

from plotl import plugins, project
from plotl.ui.main_window import MainWindow


def _show_error(kind, value, trace):
    text = "".join(traceback.format_exception(kind, value, trace))
    if sys.stderr:  # None under pythonw
        print(text, file=sys.stderr)
    box = QMessageBox(QMessageBox.Icon.Critical, "PlotL error", str(value) or kind.__name__)
    box.setDetailedText(text)
    box.exec()


def run_script(script: str, files: list[str]) -> None:
    """Headless batch mode: the script sees ``plotl``, ``np`` and ``files``."""
    import numpy as np

    from plotl.api import Api, Workspace

    for error in plugins.load().errors:
        print(error, file=sys.stderr)
    source = Path(script).read_text(encoding="utf-8-sig")
    exec(compile(source, script, "exec"),
         {"plotl": Api(Workspace()), "np": np, "files": files, "__name__": "__main__"})


def main():
    arguments = {a.lower() for a in sys.argv[1:]}
    if arguments & {"--ole", "-embedding", "/embedding"}:  # started by Windows for OLE
        from plotl.ole import server

        server.run()
        return
    if arguments & {"--register-ole", "--unregister-ole"}:
        from plotl.ole import registration

        if "--unregister-ole" in arguments:
            registration.unregister()
            print("PlotL registration removed.")
        else:
            print(registration.describe())
            if "--dry-run" not in arguments:
                registration.register()
                print("\nRegistered.")
        return
    if len(sys.argv) > 1 and sys.argv[1] == "--run":
        if len(sys.argv) < 3:
            sys.exit("usage: python -m plotl --run script.py [files...]")
        run_script(sys.argv[2], sys.argv[3:])
        return
    app = QApplication(sys.argv)
    app.setApplicationName("PlotL")
    sys.excepthook = _show_error
    loaded = plugins.load()
    window = MainWindow(loaded)
    window.show()
    paths = app.arguments()[1:]
    projects = [p for p in paths if p.lower().endswith(project.SUFFIX)]
    if projects:
        window.open_project(projects[0])
    for path in paths:
        if path not in projects:
            window.import_path(path)
    if not paths:
        window.new_worksheet()
        window.mark_saved()  # an untouched blank sheet is nothing to save
    if loaded.errors:
        window.error("Some plugins could not be loaded:\n\n" + "\n".join(loaded.errors))
    sys.exit(app.exec())
