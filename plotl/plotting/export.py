"""Publication-quality export with matplotlib (PNG, SVG, PDF)."""

from pathlib import Path

import matplotlib
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure

from plotl.core.values import NUMERIC, TEXT
from plotl.plotting.spec import PlotSpec, resolve

FORMATS = ("png", "svg", "pdf")
_MARKERS = {"circle": "o", "square": "s", "triangle": "^", "diamond": "D", "plus": "+", "cross": "x"}


def _rc(font_size: float) -> dict:
    return {
        "font.size": font_size,
        "svg.fonttype": "none",  # keep text editable in SVG
        "pdf.fonttype": 42,  # embed TrueType fonts in PDF
    }


def render_figure(spec: PlotSpec, width_cm=16.0, height_cm=11.0, font_size=10.0) -> Figure:
    data = resolve(spec)
    with matplotlib.rc_context(_rc(font_size)):
        fig = Figure(figsize=(width_cm / 2.54, height_cm / 2.54), layout="constrained")
        FigureCanvasAgg(fig)
        ax = fig.add_subplot()
        for trace in data.traces:
            s = trace.series
            ax.plot(
                trace.x, trace.y, label=trace.label, color=s.color, linewidth=s.width,
                linestyle="none" if s.style == "scatter" else "-",
                marker="" if s.style == "line" else _MARKERS[s.symbol],
                markersize=s.size,
            )
        if data.x_kind == TEXT:
            ax.set_xticks(range(len(data.categories)), data.categories)
        elif spec.x_log and data.x_kind == NUMERIC:
            ax.set_xscale("log", nonpositive="mask")
        if spec.y_log:
            ax.set_yscale("log", nonpositive="mask")
        ax.set_title(spec.title)
        ax.set_xlabel(data.x_label)
        ax.set_ylabel(data.y_label)
        if spec.grid:
            ax.grid(True, alpha=0.3)
        ax.tick_params(direction="in", which="both")
        if spec.legend and data.traces:
            ax.legend(frameon=False)
    return fig


def export(spec: PlotSpec, path, *, width_cm=16.0, height_cm=11.0, font_size=10.0,
           dpi=300, transparent=False) -> None:
    fmt = Path(path).suffix.lower().lstrip(".")
    if fmt not in FORMATS:
        raise ValueError(f"Unsupported export format: '{fmt}' (use png, svg or pdf)")
    fig = render_figure(spec, width_cm, height_cm, font_size)
    with matplotlib.rc_context(_rc(font_size)):
        fig.savefig(path, format=fmt, dpi=dpi, transparent=transparent)
