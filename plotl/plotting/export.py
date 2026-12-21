"""Publication-quality export with matplotlib (PNG, SVG, PDF)."""

from __future__ import annotations

from pathlib import Path

import matplotlib
import numpy as np
from matplotlib import font_manager
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from matplotlib.ticker import AutoMinorLocator, MultipleLocator, NullLocator

from plotl.core.values import DATETIME, NUMERIC, TEXT
from plotl.plotting.spec import MAP_STYLES, Panel, PlotSpec, baseline, resolve_panel
from plotl.plotting.themes import theme_of

FORMATS = ("png", "svg", "pdf")
_MARKERS = {"circle": "o", "square": "s", "triangle": "^", "diamond": "D", "plus": "+", "cross": "x"}
_DAY = 86400.0  # matplotlib dates are days since 1970


def _rc(spec: PlotSpec, font_size: float) -> dict:
    theme = theme_of(spec)
    family = spec.font_family or theme.font_family
    installed = {f.name for f in font_manager.fontManager.ttflist}
    fg, bg = theme.foreground, theme.background
    return {
        "font.size": font_size,
        "font.family": family if family in installed else "DejaVu Sans",
        "svg.fonttype": "none",  # keep text editable in SVG
        "pdf.fonttype": 42,  # embed TrueType fonts in PDF
        "text.color": fg, "axes.labelcolor": fg, "axes.edgecolor": fg,
        "xtick.color": fg, "ytick.color": fg, "grid.color": fg,
        "figure.facecolor": bg, "axes.facecolor": bg, "savefig.facecolor": bg,
        "axes.spines.top": theme.frame, "axes.spines.right": theme.frame,
    }


_DIRECTIONS = {"in": "in", "out": "out", "both": "inout"}


def _font(style, family: str = "") -> dict:
    """Keyword arguments for a matplotlib text; unset values are left to rcParams."""
    family = style.family or family
    out = {}
    if family and family in {f.name for f in font_manager.fontManager.ttflist}:
        out["fontfamily"] = family
    if style.size:
        out["fontsize"] = style.size
    if style.bold:
        out["fontweight"] = "bold"
    if style.italic:
        out["fontstyle"] = "italic"
    return out


def _ticks(ax, axis_name: str, major, minor, numeric_linear: bool, color: str):
    axis = getattr(ax, f"{axis_name}axis")
    if numeric_linear:
        low, high = sorted(axis.get_view_interval())
        if major.spacing > 0 and (high - low) / major.spacing <= 1000:
            axis.set_major_locator(MultipleLocator(major.spacing))
        axis.set_minor_locator(AutoMinorLocator(minor.count + 1) if minor.count else NullLocator())
    for which, style in (("major", major), ("minor", minor)):
        ax.tick_params(axis=axis_name, which=which, direction=_DIRECTIONS[style.direction],
                       length=style.length if style.show else 0, width=style.width,
                       color=style.color or color)


def _draw_trace(fig, ax, trace, scale, base):
    s = trace.series
    x, y = trace.x * scale, trace.y
    xerr = None if trace.xerr is None else trace.xerr * scale
    if s.style in MAP_STYLES:
        x_edges, y_edges, z = trace.grid
        if s.style == "heatmap":
            mappable = ax.pcolormesh(x_edges * scale, y_edges, np.ma.masked_invalid(z),
                                     cmap=s.colormap, rasterized=True)
        else:
            mappable = ax.contour(x, y, np.ma.masked_invalid(z), levels=s.levels,
                                  cmap=s.colormap, linewidths=s.width)
        fig.colorbar(mappable, ax=ax).set_label(trace.label)
        return
    if s.style == "box":
        stats = {"med": trace.box["median"], "q1": trace.box["q1"], "q3": trace.box["q3"],
                 "whislo": trace.box["low"], "whishi": trace.box["high"],
                 "fliers": trace.box["outliers"]}
        line = {"color": s.color, "linewidth": s.width}
        ax.bxp([stats], positions=[trace.x[0]], widths=0.6, manage_ticks=False,
               boxprops=line, medianprops=line, whiskerprops=line, capprops=line,
               flierprops={"marker": _MARKERS[s.symbol], "markeredgecolor": s.color,
                           "markersize": s.size})
        return
    if s.style in ("bar", "histogram"):
        ax.bar(x, y - base, bottom=base, width=trace.bar_width * scale, color=s.color, label=trace.label,
               alpha=0.7 if s.style == "histogram" else 1.0,
               linewidth=0.5, edgecolor=s.color)
    elif s.style == "band":
        ax.fill_between(x, y, trace.upper, color=s.color, alpha=0.2, linewidth=0,
                        label=trace.label)
    elif s.style == "area":
        ax.fill_between(x, y, base, color=s.color, alpha=0.3, linewidth=0)
        ax.plot(x, y, color=s.color, linewidth=s.width, label=trace.label)
    else:
        ax.plot(x, y, label=trace.label, color=s.color, linewidth=s.width,
                linestyle="none" if s.style == "scatter" else "-",
                marker="" if s.style == "line" else _MARKERS[s.symbol], markersize=s.size)
    if trace.yerr is not None or xerr is not None:
        ax.errorbar(x, y, yerr=trace.yerr, xerr=xerr, fmt="none", ecolor=s.color,
                    elinewidth=max(s.width * 0.6, 0.5), capsize=2.5)


def _draw_panel(fig, ax, panel: Panel, spec: PlotSpec, theme):
    data = resolve_panel(panel)
    is_date = data.x_kind == DATETIME
    scale = 1 / _DAY if is_date else 1.0
    right = ax.twinx() if any(t.series.axis == "right" for t in data.traces) else None
    for trace in data.traces:
        target = right if right is not None and trace.series.axis == "right" else ax
        log = panel.y2_log if target is right else panel.y_log
        _draw_trace(fig, target, trace, scale, baseline(data.traces, log))

    if is_date:
        ax.xaxis_date()
        for label in ax.get_xticklabels():
            label.set_rotation(30)
            label.set_horizontalalignment("right")
    if data.x_kind == TEXT:
        ax.set_xticks(range(len(data.categories)), data.categories)
    elif panel.x_log and data.x_kind == NUMERIC:
        ax.set_xscale("log", nonpositive="mask")
    if panel.y_log:
        ax.set_yscale("log", nonpositive="mask")
    if panel.x_min is not None or panel.x_max is not None:
        ax.set_xlim(None if panel.x_min is None else panel.x_min * scale,
                    None if panel.x_max is None else panel.x_max * scale)
    if panel.y_min is not None or panel.y_max is not None:
        ax.set_ylim(panel.y_min, panel.y_max)

    for note in panel.annotations:
        font = _font(note, spec.font_family)
        if note.kind == "hline":
            ax.axhline(note.y, color=note.color, linestyle="--", linewidth=1)
            if note.text:
                ax.annotate(note.text, (0.01, note.y), xycoords=("axes fraction", "data"),
                            color=note.color, va="bottom", **font)
        elif note.kind == "vline":
            ax.axvline(note.x * scale, color=note.color, linestyle="--", linewidth=1)
            if note.text:
                ax.annotate(note.text, (note.x * scale, 0.98), xycoords=("data", "axes fraction"),
                            color=note.color, va="top", rotation=90, **font)
        else:
            ax.text(note.x * scale, note.y, note.text, color=note.color, va="bottom", **font)

    label_font = _font(spec.label_font)
    ax.set_title(panel.title, **_font(spec.title_font))
    ax.set_xlabel(data.x_label, **label_font)
    ax.set_ylabel(data.y_label, **label_font)
    if panel.grid:
        ax.grid(True, alpha=0.3)
    linear_x = data.x_kind == NUMERIC and not panel.x_log
    _ticks(ax, "x", panel.x_major, panel.x_minor, linear_x, theme.foreground)
    _ticks(ax, "y", panel.y_major, panel.y_minor, not panel.y_log, theme.foreground)
    handles, labels = ax.get_legend_handles_labels()
    if right is not None:
        right.set_ylabel(data.y2_label, **label_font)
        right.spines["right"].set_visible(True)
        if panel.y2_log:
            right.set_yscale("log", nonpositive="mask")
        _ticks(right, "y", panel.y_major, panel.y_minor, not panel.y2_log, theme.foreground)
        more = right.get_legend_handles_labels()
        handles, labels = handles + more[0], labels + more[1]
    if panel.legend and handles:
        # on the top axes, so right-axis data cannot cover it
        legend = (right or ax).legend(handles, labels, frameon=False, loc=panel.legend_position)
        for text in legend.get_texts():
            text.set(**_font(spec.legend_font, spec.font_family))


def render_figure(spec: PlotSpec, width_cm=16.0, height_cm=11.0, font_size=10.0) -> Figure:
    theme = theme_of(spec)
    with matplotlib.rc_context(_rc(spec, font_size)):
        fig = Figure(figsize=(width_cm / 2.54, height_cm / 2.54), layout="constrained")
        FigureCanvasAgg(fig)
        for index, panel in enumerate(spec.panels):
            ax = fig.add_subplot(spec.rows(), max(spec.columns, 1), index + 1)
            _draw_panel(fig, ax, panel, spec, theme)
        tick_font = _font(spec.tick_font)
        if tick_font:  # tick labels only exist once the figure has been laid out
            fig.draw_without_rendering()
            for ax in fig.axes:
                for label in (*ax.get_xticklabels(which="both"), *ax.get_yticklabels(which="both")):
                    label.set(**tick_font)
    return fig


def export(spec: PlotSpec, path, *, width_cm=16.0, height_cm=11.0, font_size=10.0,
           dpi=300, transparent=False) -> None:
    fmt = Path(path).suffix.lower().lstrip(".")
    if fmt not in FORMATS:
        raise ValueError(f"Unsupported export format: '{fmt}' (use png, svg or pdf)")
    with matplotlib.rc_context(_rc(spec, font_size)):
        fig = render_figure(spec, width_cm, height_cm, font_size)
        fig.savefig(path, format=fmt, dpi=dpi, transparent=transparent)
