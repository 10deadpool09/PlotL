"""Screen axes with separate major and minor tick settings.

Tick positions on linear axes come from matplotlib's locators, so the screen and
the exported figure agree.
"""

from __future__ import annotations

import numpy as np
import pyqtgraph as pg
from matplotlib.ticker import MaxNLocator, MultipleLocator
from PySide6.QtCore import QPointF

from plotl.plotting.spec import TickStyle

_PIXELS = 96 / 72  # tick sizes are in points
_OUTWARD = {"bottom": (0, 1), "top": (0, -1), "left": (-1, 0), "right": (1, 0)}


def major_positions(low, high, spacing=0.0, count=6):
    if spacing > 0 and (high - low) / spacing <= 1000:
        values = MultipleLocator(spacing).tick_values(low, high)
    else:
        values = MaxNLocator(nbins=max(count, 2), steps=[1, 2, 2.5, 5, 10]).tick_values(low, high)
    return values[(values >= low) & (values <= high)]


def minor_positions(low, high, majors, per_interval):
    if per_interval < 1 or len(majors) < 2:
        return np.array([])
    step = (majors[1] - majors[0]) / (per_interval + 1)
    start = majors[0] - np.ceil((majors[0] - low) / step) * step
    values = np.arange(start, high + step / 2, step)
    values = values[(values >= low) & (values <= high)]
    return values[[np.abs(majors - v).min() > step / 4 for v in values]]


def log_positions(low, high):
    """Tick levels for a log axis, in log10 units: decades, then 2..9 between them."""
    step = max(1, int(np.ceil((high - low) / 8)))
    majors = np.arange(np.ceil(low), np.floor(high) + 1, step)
    minors = [d + np.log10(k) for d in np.arange(np.floor(low), np.floor(high) + 1)
              for k in range(2, 10)] if step == 1 else []
    return [(float(step), majors), (0.1, np.array([v for v in minors if low <= v <= high]))]


class _Ticks:
    """Mixed into pyqtgraph axis items. Call ``set_ticks`` before drawing."""

    major = minor = None
    tick_color = "#000000"
    mirror = False  # the frame side opposite an axis has no ticks
    fixed_numeric = True  # False for date axes, which keep their own positions
    _majors_only = False

    def set_ticks(self, major: TickStyle, minor: TickStyle, color: str, mirror=False):
        self.major, self.minor, self.tick_color, self.mirror = major, minor, color, mirror
        inward = max([t.length for t in (major, minor)
                      if t.show and t.direction != "out"] or [0])
        outward = max([t.length for t in (major, minor)
                       if t.show and t.direction != "in"] or [0])
        # negative lengths point into the plot; this also sizes the drawing area
        self.setStyle(tickLength=-int(round(inward * _PIXELS)),
                      tickTextOffset=int(round(outward * _PIXELS)) + 3,
                      maxTextLevel=0)
        self.picture = None
        self.update()

    def tickValues(self, low, high, size):
        levels = self._levels(low, high, size)
        return levels[:1] if self._majors_only else levels

    def _levels(self, low, high, size):
        if self.major is not None and self.logMode and np.floor(high) - np.ceil(low) >= 1:
            return log_positions(low, high)  # label whole decades only, like the export
        if self.major is None or not self.fixed_numeric or self.logMode or high <= low:
            return super().tickValues(low, high, size)
        horizontal = self.orientation in ("bottom", "top")
        majors = major_positions(low, high, self.major.spacing,
                                 int(size / (80 if horizontal else 45)))
        if len(majors) < 2:
            return [(high - low, majors)]
        step = majors[1] - majors[0]
        return [(step, majors),
                (step / (self.minor.count + 1),
                 minor_positions(low, high, majors, self.minor.count))]

    def generateDrawSpecs(self, painter):
        # pyqtgraph draws labels and grid lines from tickValues: give it the majors
        # only, so the grid follows the major ticks, as in the exported figure
        self._majors_only = self.major is not None
        try:
            specs = super().generateDrawSpecs(painter)
        finally:
            self._majors_only = False
        if specs is None or self.major is None:
            return specs
        axis_line, grid_lines, texts = specs
        if not self.grid:
            grid_lines = []
        if self.mirror:
            return axis_line, grid_lines, texts
        _, first, second = axis_line
        low, high = self.range
        horizontal = self.orientation in ("bottom", "top")
        dx, dy = _OUTWARD[self.orientation]
        levels = self.tickValues(low, high, abs(second.x() - first.x()) if horizontal
                                 else abs(second.y() - first.y()))
        lines = list(grid_lines)
        for index, (_, values) in enumerate(levels):
            style = self.major if index == 0 else self.minor
            if not style.show:
                continue
            pen = pg.mkPen(style.color or self.tick_color, width=style.width * _PIXELS)
            length = style.length * _PIXELS
            start = -length if style.direction in ("in", "both") else 0
            end = length if style.direction in ("out", "both") else 0
            for value in values:
                fraction = (value - low) / (high - low)
                if not -1e-9 <= fraction <= 1 + 1e-9:
                    continue
                if horizontal:
                    x = min(first.x(), second.x()) + fraction * abs(second.x() - first.x())
                    y = first.y()
                else:
                    x = first.x()
                    y = max(first.y(), second.y()) - fraction * abs(second.y() - first.y())
                lines.append((pen, QPointF(x + dx * start, y + dy * start),
                              QPointF(x + dx * end, y + dy * end)))
        return axis_line, lines, texts


class Axis(_Ticks, pg.AxisItem):
    pass


class DateAxis(_Ticks, pg.DateAxisItem):
    fixed_numeric = False
