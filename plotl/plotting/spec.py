"""Toolkit-independent plot description, shared by the screen and export renderers."""

from dataclasses import dataclass, field

import numpy as np

from plotl.core.values import DATETIME, NUMERIC, TEXT
from plotl.core.worksheet import Worksheet

STYLES = ("line", "scatter", "line+symbol")
SYMBOLS = ("circle", "square", "triangle", "diamond", "plus", "cross")
COLORS = ("#1f77b4", "#d62728", "#2ca02c", "#ff7f0e", "#9467bd", "#8c564b", "#17becf", "#000000")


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


@dataclass
class PlotSpec:
    series: list[Series] = field(default_factory=list)
    title: str = ""
    x_label: str = ""  # empty = from the column
    y_label: str = ""
    x_log: bool = False
    y_log: bool = False
    grid: bool = False
    legend: bool = True


@dataclass
class Trace:
    series: Series
    x: np.ndarray  # float or datetime64[ns]
    y: np.ndarray
    label: str


@dataclass
class Resolved:
    traces: list[Trace]
    x_kind: str
    categories: list[str]  # tick labels when x is text
    x_label: str
    y_label: str


def resolve(spec: PlotSpec) -> Resolved:
    """Read current data, leaving out masked and filtered-out points.

    Empty y cells stay as NaN so lines show a gap there. Series whose columns
    were deleted, or whose x type does not match the first series, are skipped.
    """
    traces, categories = [], []
    x_kind, x_label, y_labels, y_units = None, "", [], []
    for s in spec.series:
        sheet = s.sheet
        if not sheet.has_column(s.y) or (s.x and not sheet.has_column(s.x)):
            continue
        ycol = sheet.column(s.y)
        xcol = sheet.column(s.x) if s.x else None
        if ycol.kind != NUMERIC:
            continue
        kind = xcol.kind if xcol else NUMERIC
        if x_kind not in (None, kind):
            continue
        x_kind = kind

        rows = sheet.visible_rows()
        keep = ~ycol.mask[rows]
        if xcol is not None:
            keep &= ~xcol.mask[rows]
        rows = rows[keep]
        y = ycol.values[rows].astype(float)

        if xcol is None:
            x = rows.astype(float) + 1
        elif kind == TEXT:
            for text in xcol.values[rows]:
                if text not in categories:
                    categories.append(text)
            x = np.array([categories.index(t) for t in xcol.values[rows]], float)
        else:
            x = xcol.values[rows]

        ok = ~np.isnat(x) if kind == DATETIME else np.isfinite(x)
        traces.append(Trace(s, x[ok], y[ok], s.label or ycol.long_name or ycol.name))
        x_label = x_label or (xcol.label() if xcol else "Row")
        y_labels.append(ycol.label())
        y_units.append(ycol.unit)

    y_label = y_labels[0] if len(set(y_labels)) == 1 else ""
    if not y_label and len(set(y_units)) == 1:
        y_label = y_units[0]  # different quantities sharing one unit
    return Resolved(traces, x_kind or NUMERIC, categories,
                    spec.x_label or x_label, spec.y_label or y_label)


def series_from_selection(sheet: Worksheet, selected: list[str], style: str) -> list[Series]:
    """Choose X and Y columns for a plot from the selected column names.

    Each Y pairs with the single selected X column if there is one, otherwise
    with the nearest X column to its left, otherwise with the row number.
    With nothing selected, all Y columns are plotted.
    """
    order = [c.name for c in sheet.columns]
    chosen = [n for n in order if n in selected] or [c.name for c in sheet.columns if c.role == "Y"]
    selected_x = [n for n in chosen if sheet.column(n).role == "X"]
    ys = [n for n in chosen if n not in selected_x and sheet.column(n).kind == NUMERIC]
    out = []
    for name in ys:
        left_x = [n for n in order[: order.index(name)] if sheet.column(n).role == "X"]
        if len(selected_x) == 1:
            x = selected_x[0]
        else:
            x = left_x[-1] if left_x else None
        out.append(Series(sheet, name, x, style, COLORS[len(out) % len(COLORS)],
                          symbol=SYMBOLS[len(out) % len(SYMBOLS)]))
    return out
