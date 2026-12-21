from __future__ import annotations

import os

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from plotl.core import values  # noqa: E402
from plotl.core.worksheet import Worksheet  # noqa: E402
from plotl.plotting import export  # noqa: E402
from plotl.plotting.spec import PlotSpec, resolve_panel, series_from_selection  # noqa: E402
from plotl.ui.dialogs import ColumnDialog, ImportDialog  # noqa: E402
from plotl.ui.main_window import MainWindow  # noqa: E402
from plotl.ui.plot_dialog import PlotDialog  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def make_sheet():
    s = Worksheet("s")
    s.add_column([1.0, 2.0, 3.0, 4.0], role="X", long_name="t", unit="s")
    s.add_column([1.0, np.nan, 100.0, -1.0], long_name="V")
    return s


def test_resolve_applies_mask_and_filter():
    s = make_sheet()
    panel = PlotSpec.single(series_from_selection(s, [], "line")).panels[0]
    assert resolve_panel(panel).x_label == "t (s)"
    s.set_mask([(0, "B")], True)
    s.set_filter("A < 4")
    trace = resolve_panel(panel).traces[0]
    assert trace.x.tolist() == [2, 3] and np.isnan(trace.y[0])
    s.remove_column("B")
    assert resolve_panel(panel).traces == []


@pytest.mark.parametrize("fmt, magic", [("png", b"\x89PNG"), ("svg", b"<?xml"), ("pdf", b"%PDF")])
def test_export(tmp_path, fmt, magic):
    spec = PlotSpec.single(series_from_selection(make_sheet(), [], "line+symbol"), y_log=True)
    path = tmp_path / f"f.{fmt}"
    export.export(spec, path)
    assert path.read_bytes().startswith(magic)
    with pytest.raises(ValueError):
        export.export(spec, tmp_path / "f.bmp")


def test_main_window(app, tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: warnings.append(a[2]))
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.StandardButton.Yes)

    window = MainWindow()
    view = window.add_sheet(make_sheet())
    model = view.model()
    canvases = [window.add_graph(PlotSpec.single(series_from_selection(view.sheet, [], style),
                                                 x_log=True, y_log=True))
                for style in ("line", "scatter", "line+symbol")]

    assert model.setData(model.index(0, 1), "5")  # redraws the graphs
    assert not model.setData(model.index(0, 1), "oops")
    assert warnings

    app.clipboard().setText("7\t8\t9\n10\t11\t12")
    view.setCurrentIndex(model.index(3, 0))
    view.paste()
    assert view.sheet.n_rows == 5 and len(view.sheet.columns) == 3
    assert model.rowCount() == 5 and model.columnCount() == 3

    view.sheet.set_properties("C", kind=values.TEXT)
    text_x = window.add_graph(PlotSpec.single(series_from_selection(view.sheet, ["B"], "line")))
    text_x.spec.panels[0].series[0].x = "C"
    text_x.redraw()
    view.sheet.set_properties("C", kind=values.DATETIME, formula="")
    view.sheet.set_cell(0, "C", "2026-01-02")
    text_x.redraw()

    PlotDialog(canvases[0].spec, window).accept()
    ColumnDialog(view.sheet.column("B"), window).properties()
    csv = tmp_path / "d.csv"
    csv.write_text("a,b\n1,2\n", encoding="utf-8")
    assert ImportDialog(csv, window).sheet.n_rows == 1

    for sub in window.mdi.subWindowList():
        sub.close()
    app.processEvents()
    view.sheet.set_n_rows(2)  # closed windows must no longer be notified
    window.close()
