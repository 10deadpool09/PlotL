"""Interactive figure widget (pyqtgraph) drawing a PlotSpec.

Log axes are handled here: data is converted with log10 before drawing and the
axis is told to label it accordingly. That way every item type (bars, error
bars, maps, annotations, the right-hand axis) behaves the same.
"""

from __future__ import annotations

import html

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont

from plotl.core.values import DATETIME, NUMERIC, TEXT
from plotl.plotting.axis import Axis, DateAxis
from plotl.plotting.spec import (
    MAP_STYLES, Annotation, Panel, PlotSpec, TextStyle, baseline, resolve_panel,
)
from plotl.plotting.themes import theme_of

_SYMBOLS = {"circle": "o", "square": "s", "triangle": "t1", "diamond": "d", "plus": "+", "cross": "x"}
_LEGEND_ANCHORS = {  # (corner of legend and of plot, offset)
    "upper right": ((1, 0), (-10, 10)), "upper center": ((0.5, 0), (0, 10)),
    "upper left": ((0, 0), (10, 10)),
    "lower left": ((0, 1), (10, -10)), "lower right": ((1, 1), (-10, -10)),
}


def _log(values, on: bool):
    if not on:
        return values
    values = np.asarray(values, float)
    with np.errstate(all="ignore"):
        return np.where(values > 0, np.log10(values), np.nan)


def _styled(text: str, style, family: str) -> str:
    """HTML for a piece of text in a given TextStyle (or Annotation)."""
    css = [f"font-family:'{style.family or family}'"]
    if style.size:
        css.append(f"font-size:{style.size:g}pt")
    if style.bold:
        css.append("font-weight:bold")
    if style.italic:
        css.append("font-style:italic")
    body = html.escape(text).replace("\n", "<br>")
    return f'<span style="{html.escape(";".join(css))}">{body}</span>'


def _qfont(style, family: str) -> QFont:
    font = QFont(style.family or family)
    if style.size:
        font.setPointSizeF(style.size)
    font.setBold(style.bold)
    font.setItalic(style.italic)
    return font


class _Note(pg.TextItem):
    """Free text on a graph: drag to move it, double-click to edit it."""

    def __init__(self, note: Annotation, painter):
        super().__init__(color=note.color, anchor=(0, 1))
        self.note, self.painter = note, painter
        self.apply()

    def apply(self):
        self.setFont(_qfont(self.note, self.painter.family))
        self.setColor(self.note.color)
        self.setText(self.note.text)

    def hoverEvent(self, event):
        if not event.isExit():
            event.acceptDrags(Qt.MouseButton.LeftButton)
            event.acceptClicks(Qt.MouseButton.LeftButton)

    def mouseDragEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return
        event.accept()  # otherwise the plot pans
        self.setPos(self.pos() + self.mapToParent(event.pos()) - self.mapToParent(event.lastPos()))
        if event.isFinish():
            self.painter.store_position(self.note, self.pos().x(), self.pos().y())

    def mouseClickEvent(self, event):
        if event.double():
            event.accept()
            self.painter.canvas.edit_requested.emit(self.note)


class _PanelPainter:
    """Draws one Panel into one PlotItem (plus a second ViewBox for the right axis)."""

    def __init__(self, item: pg.PlotItem, panel: Panel, theme, canvas):
        self.item, self.panel, self.theme, self.canvas = item, panel, theme, canvas
        self.spec = canvas.spec
        self.family = self.spec.font_family or theme.font_family
        self.note_items: list[_Note] = []
        self.data = resolve_panel(panel)
        self.x_log = panel.x_log and self.data.x_kind == NUMERIC
        self.right = None
        self.legend = item.addLegend(labelTextColor=theme.foreground) if panel.legend else None

    def draw(self):
        item, panel, data = self.item, self.panel, self.data
        if any(t.series.axis == "right" for t in data.traces):
            self._add_right_axis()
        for trace in data.traces:
            on_right = self.right is not None and trace.series.axis == "right"
            self._trace(trace, self.right if on_right else item,
                        panel.y2_log if on_right else panel.y_log)
        self._annotations()
        self._axes()
        if self.legend is not None:
            corner, offset = _LEGEND_ANCHORS[panel.legend_position]
            self.legend.anchor(corner, corner, offset)

    def _add_right_axis(self):
        item, box = self.item, pg.ViewBox()
        item.showAxis("right")
        item.scene().addItem(box)
        item.getAxis("right").linkToView(box)
        box.setXLink(item)

        def follow():
            box.setGeometry(item.vb.sceneBoundingRect())
            box.linkedViewChanged(item.vb, box.XAxis)

        item.vb.sigResized.connect(follow)
        follow()
        self.right = box

    def _add(self, target, graphics):
        target.addItem(graphics)
        return graphics

    def _trace(self, trace, target, y_log):
        s = trace.series
        if s.style in MAP_STYLES:
            return self._map(trace, target)
        if s.style == "box":
            return self._box(trace, target, y_log)
        pen = pg.mkPen(s.color, width=s.width)
        x, y = _log(trace.x, self.x_log), _log(trace.y, y_log)
        if s.style == "band":
            return self._band(trace, target, x, y, _log(trace.upper, y_log))

        if s.style in ("bar", "histogram"):
            half = trace.bar_width / 2
            left, right = _log(trace.x - half, self.x_log), _log(trace.x + half, self.x_log)
            height = _log(trace.y, y_log)
            base = float(_log(baseline(self.data.traces, y_log), y_log))
            ok = np.isfinite(left) & np.isfinite(right) & np.isfinite(height)
            color = pg.mkColor(s.color)
            if s.style == "histogram":
                color.setAlphaF(0.7)
            graphics = pg.BarGraphItem(x0=left[ok], x1=right[ok], y0=np.full(ok.sum(), base),
                                       y1=height[ok], brush=color, pen=pg.mkPen(s.color))
            self._add(target, graphics)
        else:
            if s.style == "scatter":
                ok = np.isfinite(x) & np.isfinite(y)
                x, y = x[ok], y[ok]
            kwargs = {"connect": "finite", "pen": None if s.style == "scatter" else pen}
            if s.style in ("scatter", "line+symbol"):
                kwargs.update(symbol=_SYMBOLS[s.symbol], symbolSize=s.size * 1.3,
                              symbolBrush=s.color, symbolPen=pg.mkPen(s.color))
            if s.style == "area":
                fill = pg.mkColor(s.color)
                fill.setAlphaF(0.3)
                base = float(_log(baseline(self.data.traces, y_log), y_log))
                kwargs.update(brush=fill, fillLevel=base)
                ok = np.isfinite(x) & np.isfinite(y)
                x, y = x[ok], y[ok]  # the fill cannot span gaps
            graphics = self._add(target, pg.PlotDataItem(x, y, **kwargs))

        if self.legend is not None:
            self.legend.addItem(graphics, _styled(trace.label, self.spec.legend_font, self.family))
        if trace.yerr is not None or trace.xerr is not None:
            self._errors(trace, target, y_log)

    def _band(self, trace, target, x, low, high):
        ok = np.isfinite(x) & np.isfinite(low) & np.isfinite(high)
        fill = pg.mkColor(trace.series.color)
        fill.setAlphaF(0.2)
        edge = pg.mkPen(None)
        curves = [pg.PlotCurveItem(x[ok], v[ok], pen=edge) for v in (low, high)]
        area = pg.FillBetweenItem(*curves, brush=fill)
        for curve in curves:
            self._add(target, curve)
        self._add(target, area)
        if self.legend is not None:
            self.legend.addItem(pg.PlotDataItem(pen=pg.mkPen(fill, width=8)),
                                _styled(trace.label, self.spec.legend_font, self.family))

    def _errors(self, trace, target, y_log):
        x, y = _log(trace.x, self.x_log), _log(trace.y, y_log)
        ok = np.isfinite(x) & np.isfinite(y)

        def arms(values, centre, error, log):
            upper = _log(values + error, log) - centre
            lower = centre - _log(values - error, log)
            return np.nan_to_num(upper[ok]), np.nan_to_num(lower[ok])

        kwargs = {"x": x[ok], "y": y[ok], "pen": pg.mkPen(trace.series.color, width=1)}
        if trace.yerr is not None:
            kwargs["top"], kwargs["bottom"] = arms(trace.y, y, trace.yerr, y_log)
        if trace.xerr is not None:
            kwargs["right"], kwargs["left"] = arms(trace.x, x, trace.xerr, self.x_log)
        self._add(target, pg.ErrorBarItem(**kwargs))

    def _line(self, target, x, y, pen):
        self._add(target, pg.PlotCurveItem(np.asarray(x, float), np.asarray(y, float),
                                           pen=pen, connect="finite"))

    def _box(self, trace, target, y_log):
        s, box = trace.series, trace.box
        pen = pg.mkPen(s.color, width=s.width)
        centre = trace.x[0]
        q1, median, q3, low, high = _log(
            np.array([box[k] for k in ("q1", "median", "q3", "low", "high")]), y_log)
        left, right, cap = centre - 0.3, centre + 0.3, 0.15
        self._line(target, [left, right, right, left, left], [q1, q1, q3, q3, q1], pen)
        self._line(target, [left, right], [median, median], pen)
        for end, start in ((low, q1), (high, q3)):
            self._line(target, [centre, centre], [start, end], pen)
            self._line(target, [centre - cap, centre + cap], [end, end], pen)
        outliers = _log(box["outliers"], y_log)
        outliers = outliers[np.isfinite(outliers)]
        if len(outliers):
            self._add(target, pg.ScatterPlotItem(
                np.full(len(outliers), centre), outliers, symbol=_SYMBOLS[s.symbol],
                size=s.size * 1.3, brush=None, pen=pg.mkPen(s.color)))

    def _map(self, trace, target):
        s = trace.series
        x_edges, y_edges, z = trace.grid
        finite = z[np.isfinite(z)]
        low, high = float(finite.min()), float(finite.max())
        if high <= low:
            high = low + 1.0
        cmap = pg.colormap.get(s.colormap)
        x_edges, y_edges = _log(x_edges, self.x_log), _log(y_edges, self.panel.y_log)

        if s.style == "heatmap":
            # resample onto a uniform image so uneven spacing is drawn correctly
            def pick(bounds, n):
                bounds = np.where(np.isfinite(bounds), bounds, np.nanmin(bounds))
                centres = bounds[0] + (np.arange(n) + 0.5) * (bounds[-1] - bounds[0]) / n
                return np.clip(np.searchsorted(bounds, centres) - 1, 0, len(bounds) - 2), bounds

            cols, xb = pick(x_edges, min(max(z.shape[1] * 4, 200), 1200))
            rows, yb = pick(y_edges, min(max(z.shape[0] * 4, 200), 1200))
            image = pg.ImageItem(z[np.ix_(rows, cols)], axisOrder="row-major")
            image.setColorMap(cmap)
            image.setLevels((low, high))
            image.setRect(xb[0], yb[0], xb[-1] - xb[0], yb[-1] - yb[0])
            self._add(target, image)
        else:
            import contourpy

            xc, yc = _log(trace.x, self.x_log), _log(trace.y, self.panel.y_log)
            lines = contourpy.contour_generator(xc, yc, np.ma.masked_invalid(z))
            for level in np.linspace(low, high, s.levels + 2)[1:-1]:
                color = cmap.map((level - low) / (high - low), mode="qcolor")
                for line in lines.lines(level):
                    self._line(target, line[:, 0], line[:, 1], pg.mkPen(color, width=s.width))

        bar = pg.ColorBarItem(values=(low, high), colorMap=cmap, interactive=False,
                              width=15)
        bar.axis.setLabel(html.escape(trace.label), color=self.theme.foreground)
        bar.axis.setPen(self.theme.foreground)
        bar.axis.setTextPen(self.theme.foreground)
        bar.axis.enableAutoSIPrefix(False)
        self.colorbar = bar

    def _annotations(self):
        panel = self.panel
        for note in panel.annotations:
            x = float(_log(note.x, self.x_log))
            y = float(_log(note.y, panel.y_log))
            pen = pg.mkPen(note.color, width=1, style=Qt.PenStyle.DashLine)
            label = {"color": note.color, "position": 0.9}
            if note.kind == "text":
                self.add_note(note)
                continue
            position = y if note.kind == "hline" else x
            if np.isfinite(position):
                line = pg.InfiniteLine(position, angle=0 if note.kind == "hline" else 90, pen=pen,
                                       label=note.text.replace("{", "{{").replace("}", "}}") or None,
                                       labelOpts=label)
                if note.text:
                    line.label.setFont(_qfont(note, self.family))
                self._add(self.item, line)

    def add_note(self, note: Annotation):
        x, y = float(_log(note.x, self.x_log)), float(_log(note.y, self.panel.y_log))
        if np.isfinite(x) and np.isfinite(y):
            item = _Note(note, self)
            item.setPos(x, y)
            self.item.addItem(item, ignoreBounds=True)  # text never changes the zoom
            self.note_items.append(item)

    def store_position(self, note: Annotation, x: float, y: float):
        """x, y in view coordinates."""
        note.x = float(10**x if self.x_log else x)
        note.y = float(10**y if self.panel.y_log else y)
        self.canvas.changed.emit()

    def _axes(self):
        item, panel, data, fg = self.item, self.panel, self.data, self.theme.foreground
        sides = ["bottom", "left"] + (["right"] if self.right is not None else [])
        if self.theme.frame:
            item.showAxis("top")
            sides.append("top")
            item.getAxis("top").setStyle(showValues=False)
            if self.right is None:
                item.showAxis("right")
                sides.append("right")
                item.getAxis("right").setStyle(showValues=False)
        frame_only = {"top"} | ({"right"} if self.right is None else set())
        for side in sides:
            axis = item.getAxis(side)
            axis.enableAutoSIPrefix(False)
            axis.setPen(fg)
            axis.setTextPen(fg)
            x_side = side in ("bottom", "top")
            axis.set_ticks(panel.x_major if x_side else panel.y_major,
                           panel.x_minor if x_side else panel.y_minor, fg,
                           mirror=side in frame_only)
            axis.setStyle(tickFont=_qfont(self.spec.tick_font, self.family))
        for side, log in (("bottom", self.x_log), ("top", self.x_log), ("left", panel.y_log),
                          ("right", panel.y2_log if self.right is not None else panel.y_log)):
            item.getAxis(side).setLogMode(log)
        labels = [("bottom", data.x_label), ("left", data.y_label)]
        if self.right is not None:
            labels.append(("right", data.y2_label))
        for side, text in labels:
            item.setLabel(side, _styled(text, self.spec.label_font, self.family), color=fg)
        if data.x_kind == TEXT:
            item.getAxis("bottom").setTicks([list(enumerate(data.categories))])
        if panel.title:
            item.setTitle(_styled(panel.title, self.spec.title_font, self.family), color=fg)
        item.showGrid(x=panel.grid, y=panel.grid, alpha=0.3)
        self.reset_range()

    def reset_range(self):
        panel, item = self.panel, self.item
        item.enableAutoRange()
        is_map = any(t.series.style in MAP_STYLES for t in self.data.traces)
        item.vb.autoRange(padding=0 if is_map else None)
        if self.right is not None:
            self.right.enableAutoRange(axis=pg.ViewBox.YAxis)
        limits = (
            (panel.x_min, panel.x_max, self.x_log, item.setXRange, 0),
            (panel.y_min, panel.y_max, panel.y_log, item.setYRange, 1),
        )
        for low, high, log, apply, index in limits:
            if low is None and high is None:
                continue
            current = item.viewRange()[index]
            low = current[0] if low is None else float(_log(low, log))
            high = current[1] if high is None else float(_log(high, log))
            if np.isfinite(low) and np.isfinite(high) and high > low:
                apply(low, high, padding=0)


class PlotCanvas(pg.GraphicsLayoutWidget):
    changed = Signal()  # text was placed or moved on the graph
    edit_requested = Signal(object)  # an Annotation was double-clicked

    def __init__(self, spec: PlotSpec, parent=None):
        super().__init__(parent)
        self.spec = spec
        self.placing: Annotation | None = None
        self.panel_painters: list[_PanelPainter] = []
        self.redraw()

    def redraw(self):
        spec, theme = self.spec, theme_of(self.spec)
        for painter in self.panel_painters:
            if painter.right is not None:
                painter.item.scene().removeItem(painter.right)
        self.clear()
        self.panel_painters = []
        self.setBackground(theme.background)
        columns = max(spec.columns, 1)
        for index, panel in enumerate(spec.panels):
            row, col = divmod(index, columns)
            date = resolve_panel(panel).x_kind == DATETIME
            axes = {side: Axis(side) for side in ("left", "right", "top")}
            axes["bottom"] = DateAxis(utcOffset=0) if date else Axis("bottom")
            if date:
                axes["top"] = DateAxis(orientation="top", utcOffset=0)
            item = pg.PlotItem(axisItems=axes)
            cell = self.addLayout(row=row, col=col)
            cell.setContentsMargins(0, 0, 0, 0)
            cell.addItem(item, row=0, col=0)
            painter = _PanelPainter(item, panel, theme, self)
            painter.colorbar = None
            painter.draw()
            if painter.colorbar is not None:
                cell.addItem(painter.colorbar, row=0, col=1)
            self.panel_painters.append(painter)

    def place_text(self, note: Annotation):
        """The next click in a panel puts the text there; Esc cancels."""
        self.placing = note
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setFocus()

    def cancel_placing(self):
        self.placing = None
        self.unsetCursor()

    def mousePressEvent(self, event):
        if self.placing is None or event.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return
        position = self.mapToScene(event.position().toPoint())
        for painter in self.panel_painters:
            box = painter.item.vb
            if box.sceneBoundingRect().contains(position):
                point = box.mapSceneToView(position)
                note, self.placing = self.placing, None
                self.unsetCursor()
                note.x = float(10 ** point.x() if painter.x_log else point.x())
                note.y = float(10 ** point.y() if painter.panel.y_log else point.y())
                painter.panel.annotations.append(note)
                painter.add_note(note)  # no full redraw, so the zoom is kept
                self.changed.emit()
                event.accept()
                return

    def keyPressEvent(self, event):
        if self.placing is not None and event.key() == Qt.Key.Key_Escape:
            self.cancel_placing()
            return
        super().keyPressEvent(event)

    def update_note(self, old: Annotation, new: Annotation):
        """Replace a text with its edited version; empty text removes it."""
        for painter in self.panel_painters:
            notes = painter.panel.annotations
            for index, note in enumerate(notes):
                if note is not old:
                    continue
                for item in [n for n in painter.note_items if n.note is old]:
                    painter.item.removeItem(item)
                    painter.note_items.remove(item)
                if new.text:
                    notes[index] = new
                    painter.add_note(new)
                else:
                    del notes[index]
                self.changed.emit()
                return

    def reset_zoom(self):
        for painter in self.panel_painters:
            painter.reset_range()

    def wheelEvent(self, event):
        super().wheelEvent(event)
        event.accept()  # otherwise the MDI area scrolls as well
