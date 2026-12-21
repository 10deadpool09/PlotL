from __future__ import annotations

import os

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from plotl.analysis import make_sheet  # noqa: E402
from plotl.analysis.operations import OPERATIONS  # noqa: E402
from plotl.ui.analysis_dialogs import FitDialog, OperationDialog  # noqa: E402
from plotl.ui.main_window import MainWindow  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def sheet():
    x = np.linspace(0, 10, 101)
    y = 5 * np.exp(-((x - 4) / 1.2) ** 2) + 3 * np.exp(-((x - 7) / 0.8) ** 2) + 1
    groups = np.array(["a", "b"] * 51)[:101]
    other = np.array((["p", "p", "q", "q"] * 26)[:101])
    return make_sheet("s", [("x", "", "X", x), ("y", "", "Y", y),
                            ("z", "", "Y", y + np.sin(x)), ("w", "", "Y", y + np.cos(x)),
                            ("g", "", "", groups), ("h", "", "", other)])


@pytest.mark.parametrize("name", list(OPERATIONS))
def test_operation_dialog_runs_with_defaults(app, name, monkeypatch):
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: warnings.append(a[2]))
    op = OPERATIONS[name]
    selected = ["B", "C"] if name in ("t-test", "Nonparametric tests") else []
    dialog = OperationDialog(op, sheet(), selected)
    if op.inputs == "factors":
        for key, value in (("value", "B"), ("a", "E"), ("b", "F")):
            box = dialog.factors.widgets[key][0]
            box.setCurrentIndex(box.findData(value))
    dialog.accept()
    assert not warnings and dialog.output.report


def test_fit_dialog_every_model_and_output_windows(app, tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: warnings.append(a[2]))
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.StandardButton.Yes)
    data = sheet()
    dialog = FitDialog(data, [])
    for index in range(dialog.model.count()):
        dialog.model.setCurrentIndex(index)
        if dialog.model.currentData() != "Custom":
            assert dialog.table.rowCount() >= 2

    dialog.model.setCurrentIndex(dialog.model.findData("Peaks"))
    dialog.accept()
    assert not warnings, warnings
    assert len(dialog.output.plot.panels[0].series) == 5  # data, band, fit, two peaks

    bad = FitDialog(data, [])
    bad.model.setCurrentIndex(bad.model.findData("Custom"))
    bad.formula.setText("a +")
    bad.accept()
    assert warnings and bad.output is None

    window = MainWindow()
    window.add_sheet(data)
    window.show_output(dialog.output)
    assert window.dirty and len(window.mdi.subWindowList()) == 4
    for sub in window.mdi.subWindowList():
        sub.close()
    window.mark_saved()
    window.close()
