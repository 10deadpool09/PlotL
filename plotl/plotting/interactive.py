"""Interactive plot widget (pyqtgraph) drawing a PlotSpec."""

import html

import numpy as np
import pyqtgraph as pg

from plotl.core.values import DATETIME, NUMERIC, TEXT
from plotl.plotting.spec import PlotSpec, resolve

_SYMBOLS = {"circle": "o", "square": "s", "triangle": "t1", "diamond": "d", "plus": "+", "cross": "x"}


class PlotCanvas(pg.PlotWidget):
    def __init__(self, spec: PlotSpec, parent=None):
        super().__init__(parent, background="w")
        self.spec = spec
        self._date_axis = False
        self.plotItem.addLegend(offset=(-10, 10), labelTextColor="k")
        self.redraw()

    def _set_bottom_axis(self, is_date: bool):
        if is_date != self._date_axis:
            axis = pg.DateAxisItem(utcOffset=0) if is_date else pg.AxisItem("bottom")
            self.plotItem.setAxisItems({"bottom": axis})
            self._date_axis = is_date

    def redraw(self):
        spec, data, item = self.spec, resolve(self.spec), self.plotItem
        item.clear()
        item.legend.clear()
        item.setLogMode(False, False)
        self._set_bottom_axis(data.x_kind == DATETIME)
        x_log = spec.x_log and data.x_kind == NUMERIC

        for trace in data.traces:
            s = trace.series
            x = trace.x.astype("int64") / 1e9 if data.x_kind == DATETIME else trace.x
            y = trace.y
            if x_log:
                x = np.where(x > 0, x, np.nan)
            if spec.y_log:
                y = np.where(y > 0, y, np.nan)
            if s.style == "scatter":
                ok = np.isfinite(x) & np.isfinite(y)
                x, y = x[ok], y[ok]
            kwargs = {"name": html.escape(trace.label), "connect": "finite"}
            kwargs["pen"] = None if s.style == "scatter" else pg.mkPen(s.color, width=s.width)
            if s.style != "line":
                kwargs.update(symbol=_SYMBOLS[s.symbol], symbolSize=s.size * 1.3,
                              symbolBrush=s.color, symbolPen=pg.mkPen(s.color))
            item.plot(x, y, **kwargs)

        item.setLogMode(x_log, spec.y_log)
        item.legend.setVisible(spec.legend and bool(data.traces))
        item.showGrid(x=spec.grid, y=spec.grid, alpha=0.3)
        item.setTitle(html.escape(spec.title) if spec.title else None, color="k")
        for side, text in (("bottom", data.x_label), ("left", data.y_label)):
            axis = item.getAxis(side)
            axis.enableAutoSIPrefix(False)
            axis.setPen("k")
            axis.setTextPen("k")
            item.setLabel(side, html.escape(text), color="#000000")
        ticks = [list(enumerate(data.categories))] if data.x_kind == TEXT else None
        item.getAxis("bottom").setTicks(ticks)
        item.enableAutoRange()

    def wheelEvent(self, event):
        super().wheelEvent(event)
        event.accept()  # otherwise the MDI area scrolls as well
