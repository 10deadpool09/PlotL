from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from plotl.plotting.spec import PlotSpec, series_from_selection  # noqa: E402
from plotl.ui.batch_dialog import BatchDialog  # noqa: E402
from plotl.ui.main_window import MainWindow  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def window(app, tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    errors = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: errors.append(a[2]))
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.StandardButton.Discard)
    w = MainWindow()
    w.errors = errors
    yield w
    w.mark_saved()
    w.close()


def state(window):
    doc = window.project()
    return len(doc.sheets), len(doc.graphs), len(doc.reports)


def test_undo_redo_of_edits_windows_and_plot_settings(app, window):
    window.new_worksheet()
    app.processEvents()
    sheet = window.project().sheets[0]
    sheet.set_cell(0, "A", "1")
    window.commit()
    sheet.set_cell(0, "B", "2")
    window.commit()
    canvas = window.add_graph(PlotSpec.single(series_from_selection(sheet, [], "line")))
    window.commit()
    canvas.spec.panels[0].title = "new"
    window.commit()

    window.undo()
    assert canvas.spec.panels[0].title == ""
    window.undo()
    assert state(window) == (1, 0, 0)
    window.undo()
    assert sheet.column("B").text(0) == "" and sheet.column("A").text(0) == "1"
    for _ in range(3):
        window.redo()
    assert state(window) == (1, 1, 0) and window.graphs()[0].spec.panels[0].title == "new"
    assert window.graphs()[0].graph is canvas.graph

    # closing a sheet is undoable, and the reopened sheet still drives the graph
    window.sheet_windows()[0].close()
    app.processEvents()
    assert state(window) == (0, 1, 0)
    window.undo()
    assert state(window) == (1, 1, 0) and window.project().sheets[0] is sheet
    sheet.remove_column("B")
    window.commit()
    window.undo()
    assert sheet.column("B").text(0) == "2" and not window.errors


def test_console_and_script_are_undoable(app, window, tmp_path):
    window.mark_saved()
    window.console.run("s = plotl.new_sheet('made', a=[1,2], b=[3,4])\nplotl.plot(s, 'b')\nprint('hi')")
    window.commit()
    assert state(window) == (1, 1, 0) and window.dirty
    assert "hi" in window.console.output.toPlainText()
    window.undo()
    assert state(window) == (0, 0, 0) and not window.dirty

    assert window.console.run("1 + 1") and "2" in window.console.output.toPlainText()
    assert not window.console.run("raise SystemExit")
    script = tmp_path / "s.py"
    script.write_text("plotl.new_sheet('x', a=[1])\n", encoding="utf-8")
    window.run_script(str(script))
    window.commit()
    assert state(window) == (1, 0, 0)
    complete = window.console.input.is_complete
    assert complete("a = 1") and not complete("for i in x:") and not complete("for i in x:\n    i")
    assert complete("for i in x:\n    i\n")


def test_save_and_open_project(app, window, tmp_path):
    window.console.run("s = plotl.new_sheet('d', x=[1,2,3], y=[2,4,5])\n"
                       "plotl.plot(s, 'y')\nr = plotl.fit(s, 'x', 'y', 'Linear')")
    window.commit()
    before = state(window)
    window.path = tmp_path / "p.plotl"
    assert window.save_project() and not window.dirty

    other = MainWindow()
    assert other.open_project(window.path) and state(other) == before and not other.dirty
    sheet = next(s for s in other.project().sheets if s.name == "d")
    sheet.set_cell(0, "B", "7")  # graphs stay linked after loading
    assert other.dirty
    other.undo()
    assert sheet.column("B").text(0) == "2" and not other.dirty
    assert not other.open_project(tmp_path / "missing.plotl")
    other.mark_saved()
    other.close()


def test_batch_dialog(app, window, tmp_path):
    data = tmp_path / "a.csv"
    data.write_text("x,y\n1,2\n2,4\n3,6\n", encoding="utf-8")
    dialog = BatchDialog(None, window.settings, "")
    dialog.files.addItem(str(data))
    dialog.fitting.setChecked(True)
    dialog.model.setCurrentText("Linear")
    dialog.accept()
    assert "0 failed" in dialog.output.report
