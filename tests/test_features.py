"""Fonts, ticks, placed text, same-sheet results, copy/paste, NumPy formulas, dark mode."""

from __future__ import annotations

import os

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from plotl import project  # noqa: E402
from plotl.analysis import add_to_source, make_sheet  # noqa: E402
from plotl.analysis.operations import OPERATIONS  # noqa: E402
from plotl.api import Api, Workspace  # noqa: E402
from plotl.core import formulas  # noqa: E402
from plotl.core.worksheet import Worksheet  # noqa: E402
from plotl.plotting import export, themes  # noqa: E402
from plotl.plotting.axis import Axis, log_positions, major_positions, minor_positions  # noqa: E402
from plotl.plotting.spec import (  # noqa: E402
    Annotation, PlotSpec, TextStyle, TickStyle, series_from_selection,
)
from plotl.ui import appearance  # noqa: E402
from plotl.ui.formula_dialog import FormulaDialog  # noqa: E402
from plotl.ui.main_window import MainWindow  # noqa: E402
from plotl.ui.plot_dialog import PlotDialog  # noqa: E402
from plotl.ui.worksheet_view import WorksheetView  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def data_sheet():
    x = np.arange(1.0, 21)
    return make_sheet("d", [("x", "s", "X", x), ("y", "V", "Y", x**2)])


def styled_spec():
    spec = PlotSpec.single(series_from_selection(data_sheet(), [], "line"), title="T")
    spec.title_font = TextStyle("Arial", 16, True, False)
    spec.label_font = TextStyle(size=13, italic=True)
    spec.tick_font = TextStyle(size=7, bold=True)
    spec.legend_font = TextStyle(size=11)
    panel = spec.panels[0]
    panel.x_major = TickStyle(spacing=5, direction="out", length=8, width=2, color="#ff0000")
    panel.x_minor = TickStyle(count=1, direction="both", length=3)
    panel.y_minor = TickStyle(show=False)
    panel.annotations.append(Annotation("text", 3, 100, "a\nb", family="Arial", size=15, bold=True))
    return spec


def test_export_uses_each_font_and_tick_setting():
    ax = export.render_figure(styled_spec()).axes[0]
    assert ax.title.get_fontsize() == 16 and ax.title.get_fontweight() == "bold"
    assert ax.xaxis.label.get_fontsize() == 13 and ax.xaxis.label.get_fontstyle() == "italic"
    assert ax.get_xticklabels()[0].get_fontsize() == 7
    assert ax.get_legend().get_texts()[0].get_fontsize() == 11
    note = ax.texts[0]
    assert note.get_fontsize() == 15 and note.get_fontweight() == "bold"
    steps = np.diff(ax.xaxis.get_majorticklocs())
    assert steps == pytest.approx(5)
    assert ax.xaxis.get_minorticklocs() % 5 == pytest.approx(2.5)  # halfway between majors
    line = ax.xaxis.get_major_ticks()[1].tick1line
    assert line.get_markersize() == 8 and line.get_color() == "#ff0000"


def test_tick_positions():
    majors = major_positions(0, 10, 2.5)
    assert majors.tolist() == [0, 2.5, 5, 7.5, 10]
    assert minor_positions(0, 10, majors, 1).tolist() == [1.25, 3.75, 6.25, 8.75]
    assert not len(minor_positions(0, 10, majors, 0))
    (_, decades), (_, minors) = log_positions(-0.3, 2.5)
    assert decades.tolist() == [0, 1, 2]
    assert minors[0] == pytest.approx(np.log10(6) - 1)  # 0.5 is just below the range


def test_screen_grid_gets_major_ticks_only(app):
    axis = Axis("bottom")
    axis.set_ticks(TickStyle(), TickStyle(count=4), "#000000")
    assert len(axis.tickValues(0, 10, 500)) == 2
    axis._majors_only = True
    assert len(axis.tickValues(0, 10, 500)) == 1


def test_new_settings_are_saved_copied_and_templated(app, tmp_path):
    spec = styled_spec()
    doc = project.Project(graphs=[project.Graph("g", spec)])
    loaded = project.loads(project.dumps(doc)).graphs[0].spec
    assert loaded.title_font == spec.title_font
    assert loaded.panels[0].x_major == spec.panels[0].x_major
    assert loaded.panels[0].annotations == spec.panels[0].annotations
    copy = spec.clone()
    copy.title_font.size = 99
    copy.panels[0].x_major.spacing = 99
    assert spec.title_font.size == 16 and spec.panels[0].x_major.spacing == 5

    target = PlotSpec.single(series_from_selection(data_sheet(), [], "line"))
    themes.apply_template(target, themes.to_template(spec))
    assert target.label_font == spec.label_font and target.panels[0].y_minor.show is False

    before = spec.clone()
    PlotDialog(spec).accept()
    assert spec == before


def test_place_move_edit_and_remove_text(app, tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    window = MainWindow()
    canvas = window.add_graph(PlotSpec.single(series_from_selection(data_sheet(), [], "line")))
    window.show()
    app.processEvents()
    window.mark_saved()
    canvas.place_text(Annotation("text", text="here", size=14))
    box = canvas.panel_painters[0].item.vb
    spot = canvas.mapFromScene(box.sceneBoundingRect().center())
    QTest.mouseClick(canvas.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(spot.x(), spot.y()))
    (note,) = canvas.spec.panels[0].annotations
    (low, high), _ = box.viewRange()
    assert note.x == pytest.approx((low + high) / 2, rel=0.05) and canvas.placing is None
    assert window.dirty

    canvas.panel_painters[0].store_position(note, 4.0, 50.0)
    assert (note.x, note.y) == (4.0, 50.0)
    canvas.update_note(note, Annotation("text", 4, 50, "changed", bold=True))
    assert canvas.spec.panels[0].annotations[0].text == "changed"
    canvas.update_note(canvas.spec.panels[0].annotations[0], Annotation("text", text=""))
    assert canvas.spec.panels[0].annotations == []
    window.commit()
    window.undo()
    assert canvas.spec.panels[0].annotations
    window.mark_saved()
    window.close()


def test_results_go_into_the_source_sheet_row_for_row():
    sheet = data_sheet()
    sheet.set_mask([(3, "B")], True)
    op = OPERATIONS["Differentiate"]
    out = add_to_source(op.run(sheet, "A", "B", 2, None, order=1), sheet, "A", "B", 2)
    new = sheet.columns[-1]
    assert new.long_name == "Derivative 1 of y of y" or new.long_name.endswith("of y")
    assert np.isnan(new.values[[0, 3]]).all() and new.values[10] == pytest.approx(22)
    assert out.sheet is None and out.plot.panels[0].series[0].sheet is sheet
    fft = OPERATIONS["FFT"].run(sheet, "A", "B", None, None, window="none", remove_mean=True)
    with pytest.raises(ValueError):
        add_to_source(fft, sheet, "A", "B")


def test_copy_columns_and_rows_between_sheets(app):
    source = data_sheet()
    first = WorksheetView(source, print)
    first.selectAll()
    first.copy()

    blank = Worksheet.blank("b", 2, 3)
    target = WorksheetView(blank, print)
    target.setCurrentIndex(target.model().index(0, 0))
    target.paste()
    assert [c.label() for c in blank.columns] == ["x (s)", "y (V)"] and blank.n_rows == 20

    other = make_sheet("o", [("t", "", "X", [1.0, 2])])
    view = WorksheetView(other, print)
    view.paste_columns()
    assert [c.label() for c in other.columns] == ["t", "x (s)", "y (V)"] and other.n_rows == 20

    first.clearSelection()
    first.selectRow(2)
    first.copy()
    rows = make_sheet("r", [("x", "", "X", [7.0]), ("y", "", "Y", [8.0])])
    WorksheetView(rows, print).paste_rows()
    assert rows.column("A").values.tolist() == [7, 3] and rows.column("B").values.tolist() == [8, 9]
    assert source.column("A").values[2] == 3  # the source is untouched
    # Qt's offscreen platform crashes at exit if this is left on its clipboard
    app.clipboard().clear()


def test_numpy_functions_in_formulas():
    sheet = data_sheet()
    column = sheet.add_column()

    def result(formula):
        sheet.set_properties(column.name, formula=formula)
        assert not column.error, (formula, column.error)
        return column.values

    n = sheet.n_rows
    for name in formulas.FUNCTIONS:
        assert callable(formulas.FUNCTIONS[name])
    assert result("percentile(A, 50)")[0] == 10.5
    assert result("interp(A, B, A)")[0] == 1
    assert result("clip(B, 0, 100)").max() == 100
    assert result("gcd(A, 4)")[7] == 4
    assert result("var(A)")[0] == pytest.approx(35)
    assert result("trapezoid(A, A)")[0] == pytest.approx((400 - 1) / 2)
    assert len(result("linspace(0, 1)")) == n and result("linspace(0, 1)")[-1] == 1
    assert len(result("convolve(B, hanning(5) / 2)")) == n
    assert len(result("gradient(B) + ediff1d(A) + roll(A, 2) + argsort(B) + hamming()")) == n
    for bad in ("linspace(0, 1, 1e12)", "gcd(A / 3, 2)", "arange(1e12)"):
        sheet.set_properties(column.name, formula=bad)
        assert column.error
    for unsafe in ("load", "save", "fromfile", "genfromtxt", "frompyfunc", "open", "eval"):
        assert unsafe not in formulas.FUNCTIONS and unsafe not in formulas.ROW_FUNCTIONS


def test_formula_column_dialog(app, monkeypatch):
    errors = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: errors.append(a[2]))
    sheet = data_sheet()
    dialog = FormulaDialog(sheet)
    dialog.formula.setText("nope(A)")
    dialog.accept()
    assert errors and len(sheet.columns) == 2
    dialog.long_name.setText("half")
    dialog.formula.setText("A / 2")
    dialog.accept()
    assert sheet.columns[-1].long_name == "half" and sheet.columns[-1].values[3] == 2


def test_dark_mode(app, tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    window = MainWindow()
    view = window.add_sheet(data_sheet())
    window.dark_action.setChecked(True)
    app.processEvents()
    assert appearance.is_dark(view) and window.settings.load().dark_mode
    window.dark_action.setChecked(False)
    app.processEvents()
    assert not appearance.is_dark(view)
    window.mark_saved()
    window.close()
    assert Api(Workspace())
