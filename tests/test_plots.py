from __future__ import annotations

import os

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from plotl.core.worksheet import Worksheet  # noqa: E402
from plotl.plotting import export, themes  # noqa: E402
from plotl.plotting.interactive import PlotCanvas  # noqa: E402
from plotl.plotting.spec import (  # noqa: E402
    Annotation, PlotSpec, box_stats, double_y, grid_xyz, resolve_panel, series_from_selection,
    stacked,
)
from plotl.ui.plot_dialog import PlotDialog  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def make_sheet():
    s = Worksheet("s")
    s.add_column([1.0, 2.0, 3.0, 4.0], role="X")
    s.add_column([10.0, 20.0, 15.0, 90.0])
    s.add_column([1.0, 2.0, 1.0, 5.0], role="yEr")
    s.add_column([5.0, 3.0, 8.0, 2.0])
    return s


def test_error_columns_attach_to_the_y_on_their_left():
    first, second = series_from_selection(make_sheet(), [], "scatter")
    assert (first.y, first.yerr, second.y, second.yerr) == ("B", "C", "D", None)


def test_bars_sit_side_by_side():
    data = resolve_panel(PlotSpec.single(series_from_selection(make_sheet(), [], "bar")).panels[0])
    a, b = data.traces
    assert a.bar_width == pytest.approx(0.4)
    assert b.x[0] - a.x[0] == pytest.approx(0.4)


def test_box_and_histogram():
    stats = box_stats(np.array([1.0, 2, 3, 4, 100]))
    assert stats["median"] == 3 and stats["outliers"].tolist() == [100] and stats["high"] == 4
    panel = PlotSpec.single(series_from_selection(make_sheet(), ["B"], "histogram")).panels[0]
    data = resolve_panel(panel)
    assert data.traces[0].y.sum() == 4 and data.y_label == "Count"


def test_gridding():
    x, y = np.meshgrid([0.0, 1, 2], [0.0, 10])
    xs, ys, z = grid_xyz(x.ravel(), y.ravel(), (x + y).ravel())
    assert z.shape == (2, 3) and z[1, 2] == 12
    rng = np.random.default_rng(1)
    x, y = rng.random(200), rng.random(200) * 1000
    xs, ys, z = grid_xyz(x, y, x)  # scattered points are interpolated
    assert z.shape == (100, 100)
    assert np.nanmax(np.abs(z - xs)) < 1e-6


def every_figure():
    s = make_sheet()
    xyz = Worksheet("m")
    gx, gy = np.meshgrid(np.arange(1.0, 9), np.arange(1.0, 7))
    xyz.add_column(gx.ravel(), role="X")
    xyz.add_column(gy.ravel())
    xyz.add_column((gx * gy).ravel(), role="Z")
    for style in ("line", "scatter", "line+symbol", "bar", "area", "histogram", "box"):
        yield style, PlotSpec.single(series_from_selection(s, [], style))
        yield style + " log", PlotSpec.single(series_from_selection(s, [], style),
                                              x_log=True, y_log=True)
    for style in ("heatmap", "contour"):
        yield style, PlotSpec.single(series_from_selection(xyz, [], style))
        yield style + " matrix", PlotSpec.single(series_from_selection(s, ["B", "D"], style))
    yield "double y", PlotSpec.single(double_y(series_from_selection(s, [], "line")),
                                      y2_log=True)
    panels = stacked(series_from_selection(s, [], "line"))
    panels.theme, panels.columns = "dark", 2
    panels.panels[0].annotations = [Annotation("text", 2, 15, "peak"),
                                    Annotation("hline", y=20, text="{limit}"),
                                    Annotation("vline", x=3, text="t0")]
    panels.panels[0].x_min, panels.panels[0].y_max = 1.5, 50
    yield "panels", panels


@pytest.mark.parametrize("name, spec", list(every_figure()), ids=lambda v: str(v)[:20])
def test_both_renderers_draw(app, tmp_path, name, spec):
    assert all(resolve_panel(p).traces for p in spec.panels)
    canvas = PlotCanvas(spec)
    canvas.redraw()
    canvas.reset_zoom()
    export.export(spec, tmp_path / "f.png", dpi=60)
    PlotDialog(spec).accept()


def test_dialog_keeps_settings_and_cancel_changes_nothing(app):
    spec = PlotSpec.single(series_from_selection(make_sheet(), [], "line"), y_max=50.0,
                           annotations=[Annotation("vline", x=2.5, text="a")])
    before = spec.clone()
    PlotDialog(spec).accept()
    assert spec == before
    dialog = PlotDialog(spec)
    dialog.panel_fields.widgets["title"][0].setText("x")
    dialog.reject()
    assert spec == before


def test_templates(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    source = PlotSpec.single(series_from_selection(make_sheet(), [], "line"), grid=True)
    source.theme = "dark"
    source.panels[0].series[0].color = "#123456"
    themes.save_template(source, "mine")
    target = PlotSpec.single(series_from_selection(make_sheet(), [], "scatter"), title="keep")
    themes.apply_template(target, themes.load_template(themes.list_templates()[0]))
    panel = target.panels[0]
    assert target.theme == "dark" and panel.grid and panel.title == "keep"
    assert panel.series[0].color == "#123456" and panel.series[0].style == "scatter"


def test_bars_are_visible_on_a_log_axis():
    spec = PlotSpec.single(series_from_selection(make_sheet(), ["B"], "bar"), y_log=True)
    ax = export.render_figure(spec).axes[0]
    assert [p.get_y() for p in ax.patches] == [1.0] * 4
    assert [p.get_y() + p.get_height() for p in ax.patches] == pytest.approx([10, 20, 15, 90])
