"""Fitting, signal processing and statistics. No Qt imports."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from plotl.core.values import DATETIME, NUMERIC, TEXT
from plotl.core.worksheet import Worksheet
from plotl.plotting.spec import COLORS, PlotSpec, Series


@dataclass
class Output:
    """What an analysis produces; any part may be missing."""

    title: str
    report: str
    sheet: Worksheet | None = None
    plot: PlotSpec | None = None
    curves: list | None = None  # (name, unit, x, y), if the result is a set of curves


def column_numbers(sheet: Worksheet, name: str) -> np.ndarray:
    """All rows of a numeric or date column, with masked cells as NaN."""
    col = sheet.column(name)
    if col.kind == TEXT:
        raise ValueError(f"Column {name} contains text")
    if col.kind == DATETIME:
        data = np.where(np.isnat(col.values), np.nan, col.values.astype("int64") / 1e9)
    else:
        data = col.values.astype(float)
    return np.where(col.mask, np.nan, data)


def get_xy(sheet, x, y, x_from=None, x_to=None, error=None):
    """Usable (x, y, sigma) sorted by x. x=None means row number.

    Filtered-out, masked and empty points are left out.
    """
    return _points(sheet, x, y, x_from, x_to, error)[:3]


def get_rows(sheet, x, y, x_from=None, x_to=None) -> np.ndarray:
    """The worksheet row of each point get_xy returns."""
    return _points(sheet, x, y, x_from, x_to, None)[3]


def _points(sheet, x, y, x_from, x_to, error):
    rows = sheet.visible_rows()
    xs = column_numbers(sheet, x)[rows] if x else rows + 1.0
    ys = column_numbers(sheet, y)[rows]
    es = column_numbers(sheet, error)[rows] if error else None
    ok = np.isfinite(xs) & np.isfinite(ys)
    if x_from is not None:
        ok &= xs >= x_from
    if x_to is not None:
        ok &= xs <= x_to
    if es is not None:
        ok &= np.isfinite(es) & (es > 0)
    order = np.argsort(xs[ok], kind="stable")
    xs, ys = xs[ok][order], ys[ok][order]
    if not len(xs):
        raise ValueError("No usable data points (check the columns and X range)")
    return xs, ys, None if es is None else es[ok][order], rows[ok][order]


def add_to_source(output: Output, sheet: Worksheet, x, y, x_from=None, x_to=None) -> Output:
    """Put a result's curves in new columns of the source sheet, row for row."""
    xs, _, _ = get_xy(sheet, x, y, x_from, x_to)
    rows = get_rows(sheet, x, y, x_from, x_to)
    curves = output.curves
    if not curves or any(len(cx) != len(xs) or not np.allclose(cx, xs) for _, _, cx, _ in curves):
        raise ValueError("This result is not on the same X points as the data, so it cannot "
                         "go in the same worksheet. Untick that option.")
    source = sheet.column(y).long_name or y
    added = []
    with sheet.batch():
        for name, unit, _, values in curves:
            data = np.full(sheet.n_rows, np.nan)
            data[rows] = values
            added.append(sheet.add_column(data, NUMERIC, "Y", f"{name} of {source}", unit).name)
    plot = PlotSpec.single([Series(sheet, y, x, "line", "#999999")]
                           + [Series(sheet, n, x, "line", COLORS[(i + 1) % len(COLORS)])
                              for i, n in enumerate(added)])
    report = f"{output.report}\n\nAdded column(s) {', '.join(added)} to {sheet.name}."
    return Output(output.title, report, None, plot, curves)


def make_sheet(name: str, columns) -> Worksheet:
    """columns: (long_name, unit, role, data). Shorter columns are padded."""
    sheet = Worksheet(name, max((len(c[3]) for c in columns), default=0))
    with sheet.batch():
        for long_name, unit, role, data in columns:
            array = np.asarray(data)
            kind = TEXT if array.dtype.kind in "USO" else NUMERIC
            sheet.add_column(array, kind, role, long_name, unit)
    return sheet


def table(rows: list[list], header: list[str] | None = None) -> str:
    """Plain-text aligned table for reports."""
    def cell(v):
        if isinstance(v, (float, np.floating)):
            return "-" if np.isnan(v) else f"{v:.6g}"
        return str(v)

    body = [[cell(v) for v in r] for r in rows]
    if header:
        body = [header] + body
    widths = [max(len(r[i]) for r in body) for i in range(len(body[0]))]
    lines = ["  ".join(v.ljust(w) for v, w in zip(r, widths)).rstrip() for r in body]
    if header:
        lines.insert(1, "  ".join("-" * w for w in widths))
    return "\n".join(lines)
