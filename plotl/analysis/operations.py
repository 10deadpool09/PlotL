"""Registry of signal and statistics operations.

Each Operation declares its inputs and settings, so the UI builds one dialog for
all of them and scripts can call ``run`` directly. Plugins can add entries.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

import numpy as np

from plotl.analysis import Output, column_numbers, get_xy, make_sheet, signals, statistics
from plotl.plotting.spec import COLORS, Panel, PlotSpec, Series


@dataclass
class Param:
    name: str
    label: str
    kind: str  # "int", "float", "bool", "choice"
    default: object
    extra: tuple = ()  # choices, or (low, high)


@dataclass
class Operation:
    name: str
    group: str  # "signal" or "statistics"
    inputs: str  # "xy", "columns" or "factors"
    run: Callable  # xy: (sheet, x, y, x_from, x_to, **params); else (sheet, names, **params)
    params: tuple = ()
    same_rows: bool = False  # result can be written back next to the data


def _labels(sheet, x, y):
    ycol = sheet.column(y)
    y_name, y_unit = ycol.long_name or ycol.name, ycol.unit
    if not x:
        return ("Row", ""), (y_name, y_unit)
    xcol = sheet.column(x)
    return (xcol.long_name or xcol.name, xcol.unit), (y_name, y_unit)


def _axis(label):
    name, unit = label
    return f"{name} ({unit})" if unit else name


def _result(title, report, x_label, curves, *, data=None, extra_columns=(), separate=False):
    """Sheet and graph for curves that share one x.

    curves: (name, unit, x, y); data: (name, x, y) drawn underneath.
    """
    xs = curves[0][2]
    columns = [(*x_label, "X", xs)]
    columns += [(name, unit, "Y", y) for name, unit, _, y in curves]
    columns += list(extra_columns)
    if data:
        columns += [(*x_label, "X", data[1]), (data[0], curves[0][1], "Y", data[2])]
    sheet = make_sheet(title, columns)
    names = [c.name for c in sheet.columns]
    series = [Series(sheet, names[i + 1], names[0], "line", COLORS[(i + 1) % len(COLORS)])
              for i in range(len(curves))]
    if data:
        series.insert(0, Series(sheet, names[-1], names[-2], "line", "#999999", label=data[0]))
    if separate:
        plot = PlotSpec([Panel([s], legend=False, x_label=_axis(x_label)) for s in series])
    else:
        plot = PlotSpec.single(series, x_label=_axis(x_label))
    return Output(title, report, sheet, plot, list(curves))


# ---- signal ---------------------------------------------------------------
def _smooth(sheet, x, y, x_from, x_to, **p):
    xs, ys, _ = get_xy(sheet, x, y, x_from, x_to)
    x_label, (name, unit) = _labels(sheet, x, y)
    out = signals.smooth(ys, **p)
    return _result(f"Smoothed {name}", f"Smoothing ({p['method']}) of {name}", x_label,
                   [("Smoothed", unit, xs, out)], data=(name, xs, ys))


def _baseline(sheet, x, y, x_from, x_to, **p):
    xs, ys, _ = get_xy(sheet, x, y, x_from, x_to)
    x_label, (name, unit) = _labels(sheet, x, y)
    base = signals.baseline(xs, ys, **p)
    result = _result(f"Baseline of {name}", f"Baseline ({p['method']}) removed from {name}",
                     x_label, [("Corrected", unit, xs, ys - base), ("Baseline", unit, xs, base)],
                     data=(name, xs, ys))
    return result


def _peaks(sheet, x, y, x_from, x_to, **p):
    xs, ys, _ = get_xy(sheet, x, y, x_from, x_to)
    x_label, (name, unit) = _labels(sheet, x, y)
    peaks = signals.find_peaks(xs, ys, **p)
    if not peaks:
        raise ValueError("No peaks found; try a lower minimum prominence")
    keys = [("position", "Position", x_label[1]), ("height", "Height", unit),
            ("prominence", "Prominence", unit), ("fwhm", "FWHM", x_label[1]), ("area", "Area", "")]
    out = make_sheet(f"Peaks of {name}", [
        (label, u, "X" if key == "position" else "Y", [pk[key] for pk in peaks])
        for key, label, u in keys] + [(*x_label, "X", xs), (name, unit, "Y", ys)])
    names = [c.name for c in out.columns]
    plot = PlotSpec.single([
        Series(out, names[-1], names[-2], "line", label=name),
        Series(out, names[1], names[0], "scatter", "#d62728", symbol="triangle", size=8,
               label="Peaks"),
    ], x_label=_axis(x_label), y_label=_axis((name, unit)))
    report = f"{len(peaks)} peak(s) in {name}\n\n{signals.peak_table(peaks)}"
    return Output(f"Peaks of {name}", report, out, plot)


def _fft(sheet, x, y, x_from, x_to, **p):
    xs, ys, _ = get_xy(sheet, x, y, x_from, x_to)
    (x_name, x_unit), (name, unit) = _labels(sheet, x, y)
    freq, amplitude, phase, resampled = signals.fft(xs, ys, **p)
    top = np.argmax(amplitude[1:]) + 1
    report = (f"FFT of {name}\n\nStrongest non-zero frequency: {freq[top]:.6g}"
              f" (amplitude {amplitude[top]:.6g})")
    if resampled:
        report += f"\nNote: {x_name} was unevenly spaced, so the data was linearly resampled."
    label = ("Frequency", f"1/{x_unit}" if x_unit else "")
    out = _result(f"FFT of {name}", report, label, [("Amplitude", unit, freq, amplitude)],
                  extra_columns=[("Phase", "rad", "Y", phase)])
    out.plot.panels[0].legend = False
    return out


def _filter(sheet, x, y, x_from, x_to, **p):
    xs, ys, _ = get_xy(sheet, x, y, x_from, x_to)
    x_label, (name, unit) = _labels(sheet, x, y)
    new_x, filtered, resampled = signals.butterworth(xs, ys, **p)
    report = f"Butterworth {p['kind']} filter of {name} (order {p['order']}, zero phase)"
    if resampled:
        report += "\nNote: X was unevenly spaced, so the data was linearly resampled."
    return _result(f"Filtered {name}", report, x_label, [("Filtered", unit, new_x, filtered)],
                   data=(name, xs, ys))


def _interpolate(sheet, x, y, x_from, x_to, **p):
    xs, ys, _ = get_xy(sheet, x, y, x_from, x_to)
    x_label, (name, unit) = _labels(sheet, x, y)
    new_x, new_y = signals.interpolate_data(xs, ys, **p)
    out = _result(f"Interpolated {name}", f"{p['method']} interpolation of {name}", x_label,
                  [("Interpolated", unit, new_x, new_y)], data=(name, xs, ys))
    out.plot.panels[0].series[0].style = "scatter"
    return out


def _differentiate(sheet, x, y, x_from, x_to, **p):
    xs, ys, _ = get_xy(sheet, x, y, x_from, x_to)
    x_label, (name, unit) = _labels(sheet, x, y)
    out = signals.differentiate(xs, ys, **p)
    title = f"Derivative {p['order']} of {name}"
    return _result(title, title, x_label, [(title, "", xs, out)])


def _integrate(sheet, x, y, x_from, x_to):
    xs, ys, _ = get_xy(sheet, x, y, x_from, x_to)
    x_label, (name, unit) = _labels(sheet, x, y)
    cumulative, total = signals.integrate_data(xs, ys)
    report = (f"Integral of {name} from {xs[0]:.6g} to {xs[-1]:.6g} (trapezoidal rule)\n\n"
              f"Area = {total:.10g}")
    return _result(f"Integral of {name}", report, x_label, [("Integral", "", xs, cumulative)])


# ---- statistics -----------------------------------------------------------
def _samples(sheet, names):
    """Column label -> values of the rows that pass the filter."""
    rows = sheet.visible_rows()
    out = {}
    for name in names:
        col = sheet.column(name)
        label = col.long_name or col.name
        if label in out:
            label = f"{label} [{name}]"
        out[label] = column_numbers(sheet, name)[rows]
    if not out:
        raise ValueError("Select at least one column")
    return out


def _describe(sheet, names):
    stats = statistics.describe(_samples(sheet, names))
    out = make_sheet("Descriptive statistics", [("Statistic", "", "X", statistics.DESCRIPTIVE)] + [
        (name, "", "Y", values) for name, values in stats.items()])
    from plotl.analysis import table

    rows = [[label] + [stats[n][i] for n in stats] for i, label in enumerate(statistics.DESCRIPTIVE)]
    return Output("Descriptive statistics", table(rows, ["Statistic", *stats]), out)


def _test(title, function):
    def run(sheet, names, **params):
        return Output(title, function(_samples(sheet, names), **params))

    return run


def _two_way(sheet, names, alpha):
    if len(names) != 3 or None in names:
        raise ValueError("Choose the value column and two factor columns")
    rows = sheet.visible_rows()
    value = column_numbers(sheet, names[0])[rows]
    factors = []
    for name in names[1:]:
        col = sheet.column(name)
        factors.append([col.text(r) if not col.mask[r] else "" for r in rows])
    labels = [sheet.column(n).long_name or n for n in names]
    return Output("Two-way ANOVA",
                  statistics.two_way_anova(value, *factors, labels, alpha=alpha))


_ALPHA = Param("alpha", "Significance level", "float", 0.05, (0.0001, 0.5))

OPERATIONS = {op.name: op for op in (
    Operation("Smooth", "signal", "xy", _smooth, (
        Param("method", "Method", "choice", "savgol",
              (("Savitzky-Golay", "savgol"), ("Moving average", "moving"),
               ("Median", "median"), ("Gaussian", "gaussian"))),
        Param("window", "Window (points)", "int", 11, (3, 100001)),
        Param("order", "Polynomial order (Savitzky-Golay)", "int", 3, (0, 10)),
        Param("sigma", "Sigma in points (Gaussian)", "float", 2.0, (0.1, 10000))), True),
    Operation("Baseline correction", "signal", "xy", _baseline, (
        Param("method", "Method", "choice", "als",
              (("Asymmetric least squares", "als"), ("Polynomial under peaks", "polynomial"),
               ("Line between end points", "line"))),
        Param("smoothness", "Smoothness (ALS)", "float", 1e5, (1, 1e12)),
        Param("asymmetry", "Asymmetry (ALS)", "float", 0.01, (0.0001, 0.5)),
        Param("degree", "Degree (polynomial)", "int", 3, (0, 10))), True),
    Operation("Find peaks", "signal", "xy", _peaks, (
        Param("prominence_percent", "Minimum prominence (% of range)", "float", 5.0, (0, 100)),
        Param("min_distance", "Minimum distance (X units)", "float", 0.0, (0, 1e12)),
        Param("negative", "Look for dips", "bool", False))),
    Operation("FFT", "signal", "xy", _fft, (
        Param("window", "Window", "choice", "none",
              (("None", "none"), ("Hann", "hann"), ("Hamming", "hamming"),
               ("Blackman", "blackman"))),
        Param("remove_mean", "Remove mean first", "bool", True))),
    Operation("Frequency filter", "signal", "xy", _filter, (
        Param("kind", "Type", "choice", "lowpass",
              (("Low pass", "lowpass"), ("High pass", "highpass"), ("Band pass", "bandpass"),
               ("Band stop", "bandstop"))),
        Param("low", "Cutoff, cycles per X unit", "float", 0.05, (0, 1e12)),
        Param("high", "Upper cutoff (band filters)", "float", 0.1, (0, 1e12)),
        Param("order", "Order", "int", 4, (1, 10))), True),
    Operation("Interpolate", "signal", "xy", _interpolate, (
        Param("method", "Method", "choice", "pchip",
              (("PCHIP", "pchip"), ("Linear", "linear"), ("Cubic spline", "cubic"),
               ("Akima", "akima"))),
        Param("points", "Number of points", "int", 500, (2, 1_000_000)))),
    Operation("Differentiate", "signal", "xy", _differentiate, (
        Param("order", "Derivative order", "int", 1, (1, 4)),), True),
    Operation("Integrate", "signal", "xy", _integrate, (), True),
    Operation("Descriptive statistics", "statistics", "columns", _describe),
    Operation("t-test", "statistics", "columns", _test("t-test", statistics.t_test), (
        Param("kind", "Test", "choice", "welch",
              (("Two-sample, Welch", "welch"), ("Two-sample, equal variances", "student"),
               ("Paired", "paired"), ("One-sample", "one"))),
        Param("mu", "Test mean (one-sample)", "float", 0.0, (-1e15, 1e15)), _ALPHA)),
    Operation("One-way ANOVA", "statistics", "columns",
              _test("One-way ANOVA", statistics.anova), (_ALPHA,)),
    Operation("Two-way ANOVA", "statistics", "factors", _two_way, (_ALPHA,)),
    Operation("Correlation", "statistics", "columns",
              _test("Correlation", statistics.correlation), (
                  Param("method", "Method", "choice", "pearson",
                        ("pearson", "spearman", "kendall")),)),
    Operation("Normality tests", "statistics", "columns",
              _test("Normality tests", statistics.normality), (_ALPHA,)),
    Operation("Nonparametric tests", "statistics", "columns",
              _test("Nonparametric test", statistics.nonparametric), (
                  Param("test", "Test", "choice", "mannwhitney",
                        (("Mann-Whitney U (2 columns)", "mannwhitney"),
                         ("Wilcoxon signed-rank (paired)", "wilcoxon"),
                         ("Kruskal-Wallis (groups)", "kruskal"),
                         ("Friedman (3+ paired)", "friedman"))), _ALPHA)),
)}
