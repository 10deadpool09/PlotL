"""Toolkit-independent figure description, shared by the screen and export renderers.

A PlotSpec is a grid of Panels, each holding Series that point at worksheet
columns. ``resolve_panel`` turns the current data into plain arrays (bins, box
statistics, grids), so both renderers draw exactly the same numbers.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace

import numpy as np

from plotl.core.values import DATETIME, NUMERIC, TEXT
from plotl.core.worksheet import Worksheet

STYLES = ("line", "scatter", "line+symbol", "bar", "area", "histogram", "box", "band")
MAP_STYLES = ("heatmap", "contour")
SYMBOLS = ("circle", "square", "triangle", "diamond", "plus", "cross")
COLORS = ("#1f77b4", "#d62728", "#2ca02c", "#ff7f0e", "#9467bd", "#8c564b", "#17becf", "#000000")
COLORMAPS = ("viridis", "plasma", "inferno", "magma", "cividis")
LEGEND_POSITIONS = ("upper right", "upper center", "upper left", "lower left", "lower right")
ANNOTATIONS = ("text", "hline", "vline")


@dataclass
class Series:
    sheet: Worksheet
    y: str
    x: str | None = None  # None = row number
    style: str = "line"
    color: str = COLORS[0]
    width: float = 1.5
    symbol: str = "circle"
    size: float = 6.0
    label: str = ""  # empty = from the column
    axis: str = "left"  # "left" or "right"
    yerr: str | None = None
    xerr: str | None = None
    bins: int = 0  # histogram bins, 0 = automatic
    z: str | None = None  # heatmap/contour from X, Y, Z columns
    columns: tuple = ()  # heatmap/contour from a matrix of Y columns
    levels: int = 10  # contour levels
    colormap: str = "viridis"
    upper: str | None = None  # "band": y is the lower edge


DIRECTIONS = ("in", "out", "both")


@dataclass
class TextStyle:
    """Unset values follow the figure."""

    family: str = ""
    size: float = 0.0
    bold: bool = False
    italic: bool = False


@dataclass
class TickStyle:
    show: bool = True
    spacing: float = 0.0  # major ticks, 0 = automatic (linear axes)
    count: int = 4  # minor ticks between two major ones (linear axes)
    direction: str = "in"
    length: float = 5.0  # points
    width: float = 0.8
    color: str = ""  # empty = theme


def _minor() -> TickStyle:
    return TickStyle(length=3.0, width=0.6)


FONT_ROLES = ("title_font", "label_font", "tick_font", "legend_font")
TICK_ROLES = ("x_major", "x_minor", "y_major", "y_minor")


@dataclass
class Annotation:
    kind: str = "text"  # text, hline, vline
    x: float = 0.0
    y: float = 0.0
    text: str = ""
    color: str = "#444444"
    family: str = ""  # font: unset values follow the figure
    size: float = 0.0
    bold: bool = False
    italic: bool = False


@dataclass
class Panel:
    series: list[Series] = field(default_factory=list)
    annotations: list[Annotation] = field(default_factory=list)
    title: str = ""
    x_label: str = ""  # empty = from the column
    y_label: str = ""
    y2_label: str = ""
    x_log: bool = False
    y_log: bool = False
    y2_log: bool = False
    x_min: float | None = None  # None = automatic
    x_max: float | None = None
    y_min: float | None = None
    y_max: float | None = None
    grid: bool = False
    legend: bool = True
    legend_position: str = "upper right"
    x_major: TickStyle = field(default_factory=TickStyle)
    x_minor: TickStyle = field(default_factory=_minor)
    y_major: TickStyle = field(default_factory=TickStyle)
    y_minor: TickStyle = field(default_factory=_minor)


@dataclass
class PlotSpec:
    panels: list[Panel] = field(default_factory=lambda: [Panel()])
    columns: int = 1  # panels per row
    theme: str = "default"
    font_family: str = ""  # empty = theme default
    title_font: TextStyle = field(default_factory=TextStyle)
    label_font: TextStyle = field(default_factory=TextStyle)  # axis labels
    tick_font: TextStyle = field(default_factory=TextStyle)  # tick numbers
    legend_font: TextStyle = field(default_factory=TextStyle)

    @classmethod
    def single(cls, series, **panel) -> "PlotSpec":
        return cls([Panel(series, **panel)])

    def sheets(self) -> list[Worksheet]:
        return list({s.sheet: None for p in self.panels for s in p.series})

    def rows(self) -> int:
        return max(1, -(-len(self.panels) // max(self.columns, 1)))

    def clone(self) -> "PlotSpec":
        """Copy of all settings; the worksheets themselves are shared."""
        return replace(self, panels=[
            replace(p, series=[replace(s) for s in p.series],
                    annotations=[replace(a) for a in p.annotations],
                    **{role: replace(getattr(p, role)) for role in TICK_ROLES})
            for p in self.panels],
            **{role: replace(getattr(self, role)) for role in FONT_ROLES})


# ---- resolved data ----------------------------------------------------
@dataclass
class Trace:
    series: Series
    x: np.ndarray  # floats; datetimes are seconds since 1970
    y: np.ndarray  # for histograms: counts
    label: str
    yerr: np.ndarray | None = None
    xerr: np.ndarray | None = None
    bar_width: float = 0.0  # bar and histogram only
    box: dict | None = None  # q1, median, q3, low, high, outliers
    grid: tuple | None = None  # (x_edges, y_edges, z) for heatmap/contour
    upper: np.ndarray | None = None  # upper edge of a band


@dataclass
class Resolved:
    traces: list[Trace]
    x_kind: str
    categories: list[str]  # tick labels when x is text
    x_label: str
    y_label: str
    y2_label: str


def _column_values(sheet, name, rows):
    """Float values of a column at the given rows, masked cells as NaN."""
    col = sheet.column(name)
    if col.kind == DATETIME:
        data = col.values[rows]
        out = np.where(np.isnat(data), np.nan, data.astype("int64") / 1e9)
    else:
        out = col.values[rows].astype(float)
    return np.where(col.mask[rows], np.nan, out)


def box_stats(data: np.ndarray) -> dict:
    q1, median, q3 = np.percentile(data, [25, 50, 75])
    reach = 1.5 * (q3 - q1)
    inside = data[(data >= q1 - reach) & (data <= q3 + reach)]
    return {"q1": q1, "median": median, "q3": q3,
            "low": min(inside.min(), q1), "high": max(inside.max(), q3),
            "outliers": data[(data < q1 - reach) | (data > q3 + reach)]}


def edges(centers: np.ndarray) -> np.ndarray:
    """Cell boundaries around sorted cell centres."""
    if len(centers) == 1:
        return np.array([centers[0] - 0.5, centers[0] + 0.5])
    mid = (centers[1:] + centers[:-1]) / 2
    return np.concatenate(([2 * centers[0] - mid[0]], mid, [2 * centers[-1] - mid[-1]]))


def grid_xyz(x, y, z, size=100):
    """(x centres, y centres, z[ny, nx]). Exact for gridded data, else interpolated."""
    ok = np.isfinite(x) & np.isfinite(y) & np.isfinite(z)
    x, y, z = x[ok], y[ok], z[ok]
    xs, xi = np.unique(x, return_inverse=True)
    ys, yi = np.unique(y, return_inverse=True)
    if len(xs) < 2 or len(ys) < 2:
        return None
    if len(xs) * len(ys) <= 2 * len(z):  # already a (nearly) complete grid
        grid = np.full((len(ys), len(xs)), np.nan)
        grid[yi, xi] = z
        return xs, ys, grid
    from matplotlib.tri import LinearTriInterpolator, Triangulation

    # normalise so very different x and y scales still triangulate well
    nx, ny = (x - x.min()) / np.ptp(x), (y - y.min()) / np.ptp(y)
    try:
        interpolate = LinearTriInterpolator(Triangulation(nx, ny), z)
    except (RuntimeError, ValueError):  # all points on one line
        return None
    gx, gy = np.meshgrid(np.linspace(0, 1, size), np.linspace(0, 1, size))
    return (np.linspace(x.min(), x.max(), size), np.linspace(y.min(), y.max(), size),
            np.ma.filled(interpolate(gx, gy), np.nan))


def _resolve_map(s: Series, rows) -> Trace | None:
    sheet = s.sheet
    x = _column_values(sheet, s.x, rows) if s.x else rows.astype(float) + 1
    if s.z:
        grid = grid_xyz(x, _column_values(sheet, s.y, rows), _column_values(sheet, s.z, rows))
        if grid is None:
            return None
        xs, ys, z = grid
    else:  # each column is one row of the map
        names = [n for n in s.columns if sheet.has_column(n)]
        keep = np.isfinite(x)
        if len(names) < 2 or keep.sum() < 2:
            return None
        order = np.argsort(x[keep], kind="stable")
        xs = x[keep][order]
        ys = np.arange(1, len(names) + 1, dtype=float)
        z = np.array([_column_values(sheet, n, rows)[keep][order] for n in names])
    if not np.isfinite(z).any():
        return None
    label = s.label or (sheet.column(s.z).label() if s.z else "")
    return Trace(s, xs, ys, label, grid=(edges(xs), edges(ys), z))


def _family(style: str) -> str:
    """Styles that cannot share an x axis get different families."""
    return style if style in ("histogram", "box") else "map" if style in MAP_STYLES else "xy"


def resolve_panel(panel: Panel) -> Resolved:
    """Read current data, leaving out masked and filtered-out points.

    Empty y cells stay as NaN so lines show a gap there. Series whose columns
    were deleted, or that cannot share axes with the first one, are skipped.
    """
    traces, categories = [], []
    family, x_kind, x_label = None, None, ""
    labels = {"left": [], "right": []}
    units = {"left": [], "right": []}
    for s in panel.series:
        sheet = s.sheet
        needed = [n for n in (s.y, s.x, s.z) if n]
        if not all(sheet.has_column(n) for n in needed):
            continue
        if family not in (None, _family(s.style)):
            continue
        ycol = sheet.column(s.y)
        xcol = sheet.column(s.x) if s.x else None
        if ycol.kind == TEXT:
            continue
        rows = sheet.visible_rows()
        axis_label, unit = ycol.label(), ycol.unit

        if s.style in MAP_STYLES:
            if traces or (xcol and xcol.kind == TEXT):
                continue  # one map per panel
            trace = _resolve_map(s, rows)
            if trace is None:
                continue
            kind = xcol.kind if xcol else NUMERIC
            this_x_label = xcol.label() if xcol else "Row"
            axis_label, unit = (ycol.label(), ycol.unit) if s.z else ("Column", "")
        elif s.style in ("histogram", "box"):
            data = _column_values(sheet, s.y, rows)
            data = data[np.isfinite(data)]
            if not len(data):
                continue
            name = s.label or ycol.long_name or ycol.name
            if s.style == "box":
                position = len(categories)
                categories.append(name)
                trace = Trace(s, np.array([float(position)]), data, name, box=box_stats(data))
                kind, this_x_label = TEXT, ""
            else:
                counts, bounds = np.histogram(data, bins=s.bins or "auto")
                trace = Trace(s, (bounds[:-1] + bounds[1:]) / 2, counts.astype(float), name,
                              bar_width=float(bounds[1] - bounds[0]))
                kind, this_x_label = ycol.kind, ycol.label()
                axis_label, unit = "Count", ""
        else:
            kind = xcol.kind if xcol else NUMERIC
            if x_kind not in (None, kind):
                continue
            if xcol is not None:
                rows = rows[~xcol.mask[rows]]
            rows = rows[~ycol.mask[rows]]
            if xcol is None:
                x = rows.astype(float) + 1
            elif kind == TEXT:
                texts = xcol.values[rows]
                for text in texts:
                    if text not in categories:
                        categories.append(text)
                x = np.array([categories.index(t) for t in texts], float)
            else:
                x = _column_values(sheet, s.x, rows)
            ok = np.isfinite(x)
            errors = {}
            for attr in ("yerr", "xerr"):
                name = getattr(s, attr)
                if name and sheet.has_column(name) and sheet.column(name).kind == NUMERIC:
                    errors[attr] = np.abs(_column_values(sheet, name, rows))[ok]
            trace = Trace(s, x[ok], _column_values(sheet, s.y, rows)[ok],
                          s.label or ycol.long_name or ycol.name, **errors)
            if s.style == "band":
                if not (s.upper and sheet.has_column(s.upper)):
                    continue
                trace.upper = _column_values(sheet, s.upper, rows)[ok]
            this_x_label = xcol.label() if xcol else "Row"

        if x_kind not in (None, kind):
            continue
        family, x_kind = _family(s.style), kind
        traces.append(trace)
        x_label = x_label or this_x_label
        side = "right" if s.axis == "right" else "left"
        labels[side].append(axis_label)
        units[side].append(unit)

    _place_bars([t for t in traces if t.series.style == "bar"])

    def axis_text(side):
        if len(set(labels[side])) == 1:
            return labels[side][0]
        # different quantities sharing one unit
        return units[side][0] if len(set(units[side])) == 1 else ""

    return Resolved(traces, x_kind or NUMERIC, categories, panel.x_label or x_label,
                    panel.y_label or axis_text("left"), panel.y2_label or axis_text("right"))


def _place_bars(bars: list[Trace]):
    """Set bar widths, and put several bar series side by side."""
    if not bars:
        return
    xs = np.unique(np.concatenate([t.x for t in bars]))
    step = float(np.min(np.diff(xs))) if len(xs) > 1 else 1.0
    width = 0.8 * step / len(bars)
    for index, trace in enumerate(bars):
        trace.bar_width = width
        trace.x = trace.x + (index - (len(bars) - 1) / 2) * width


def baseline(traces: list[Trace], log: bool) -> float:
    """Where bars and area fills start: zero, or on a log axis the decade below the data."""
    if not log:
        return 0.0
    heights = [t.y[t.y > 0] for t in traces if t.series.style in ("bar", "histogram", "area")]
    heights = [h for h in heights if len(h)]
    if not heights:
        return 1.0
    return float(10 ** np.floor(np.log10(min(h.min() for h in heights) * 0.8)))


# ---- building series from a selection ----------------------------------
def _pair_x(sheet, order, name, selected_x):
    if len(selected_x) == 1:
        return selected_x[0]
    left = [n for n in order[: order.index(name)] if sheet.column(n).role == "X"]
    return left[-1] if left else None


def _styled(series: Series, index: int) -> Series:
    series.color = COLORS[index % len(COLORS)]
    series.symbol = SYMBOLS[index % len(SYMBOLS)]
    return series


def series_from_selection(sheet: Worksheet, selected: list[str], style: str) -> list[Series]:
    """Choose columns for a plot from the selected column names.

    Each Y pairs with the single selected X column if there is one, otherwise
    with the nearest X column to its left, otherwise with the row number. Error
    columns attach to the nearest Y to their left. With nothing selected, all
    Y columns are plotted.
    """
    order = [c.name for c in sheet.columns]
    role = {c.name: c.role for c in sheet.columns}
    numeric = {c.name for c in sheet.columns if c.kind != TEXT}
    defaults = ("Y", "Z") if style in MAP_STYLES else ("Y",)
    chosen = [n for n in order if n in selected] or [n for n in order if role[n] in defaults]
    selected_x = [n for n in chosen if role[n] == "X"]
    errors = ("yEr", "xEr")
    ys = [n for n in chosen if role[n] not in ("X", *errors) and n in numeric]

    if style in MAP_STYLES:
        z = [n for n in ys if role[n] == "Z"]
        plain = [n for n in chosen if n in numeric and role[n] not in errors]
        if z:
            y = [n for n in plain if role[n] not in ("Z", "X")]
            y = y[0] if y else next((n for n in order if role[n] == "Y"), None)
            if y is None:
                return []
            return [Series(sheet, y, _pair_x(sheet, order, y, selected_x), style, z=z[0])]
        if len(plain) == 3 and len(selected) == 3:  # X, Y, Z picked by hand
            return [Series(sheet, plain[1], plain[0], style, z=plain[2])]
        if len(ys) < 2:
            return []
        x = _pair_x(sheet, order, ys[0], selected_x)
        return [Series(sheet, ys[0], x, style, columns=tuple(ys))]

    out = []
    for name in ys:
        x = None if style in ("histogram", "box") else _pair_x(sheet, order, name, selected_x)
        series = _styled(Series(sheet, name, x, style), len(out))
        right = order[order.index(name) + 1:]
        for other in right:  # error columns up to the next data column
            if role[other] not in errors:
                break
            setattr(series, "yerr" if role[other] == "yEr" else "xerr", other)
        out.append(series)
    return out


def double_y(series: list[Series]) -> list[Series]:
    """Put every series after the first on the right axis."""
    for s in series[1:]:
        s.axis = "right"
    return series


def stacked(series: list[Series]) -> PlotSpec:
    """One panel per series."""
    return PlotSpec([Panel([s], legend=False) for s in series])
