"""Scripting interface, the same in the console and in ``--run`` batch scripts.

    s = plotl.import_file("data.csv")
    g = plotl.plot(s, "B", x="A")
    r = plotl.fit(s, "A", "B", "Gaussian")
    plotl.export(g, "figure.pdf")

Columns can be given by letter ("B") or by long name ("Sample A").
"""

from __future__ import annotations

from plotl import analysis, project
from plotl.analysis import fitting
from plotl.analysis.operations import OPERATIONS
from plotl.core import importers
from plotl.core.worksheet import Worksheet
from plotl.plotting import export
from plotl.plotting.spec import COLORS, PlotSpec, Series


class Workspace:
    """Where a script's sheets and graphs live when there is no window."""

    def __init__(self):
        self.document = project.Project()

    def project(self) -> project.Project:
        return self.document

    def add_sheet(self, sheet):
        self.document.sheets.append(sheet)

    def add_graph(self, spec):
        graph = project.Graph(f"Graph{len(self.document.graphs) + 1}", spec)
        self.document.graphs.append(graph)

    def add_report(self, title, text):
        self.document.reports.append(project.Report(title, text))


def column(sheet: Worksheet, reference: str | None) -> str | None:
    if reference is None or sheet.has_column(reference):
        return reference
    for col in sheet.columns:
        if col.long_name == reference:
            return col.name
    raise ValueError(f"{sheet.name} has no column '{reference}'")


class Api:
    def __init__(self, host):
        self.host = host

    # ---- worksheets ---------------------------------------------------
    def sheets(self) -> list[Worksheet]:
        return self.host.project().all_sheets()

    def sheet(self, name: str | None = None) -> Worksheet:
        """A sheet by name, or the first one."""
        for sheet in self.sheets():
            if name is None or sheet.name == name:
                return sheet
        raise ValueError(f"No worksheet named '{name}'" if name else "No worksheet is open")

    def new_sheet(self, sheet_name: str = "Data", /, **columns) -> Worksheet:
        """new_sheet("d", time=[0, 1], signal=[2, 3]); the first column is X."""
        sheet = analysis.make_sheet(sheet_name, [
            (label, "", "X" if i == 0 else "Y", data) for i, (label, data) in enumerate(columns.items())])
        self.host.add_sheet(sheet)
        return sheet

    def import_file(self, path, **options) -> Worksheet:
        sheet = importers.import_file(path, importers.ImportOptions(**options))
        self.host.add_sheet(sheet)
        return sheet

    def import_origin(self, path) -> list[Worksheet]:
        """All worksheets of an Origin .opj project (data only)."""
        sheets, _ = importers.import_origin(path)
        for sheet in sheets:
            self.host.add_sheet(sheet)
        return sheets

    # ---- graphs -------------------------------------------------------
    def plot(self, sheet: Worksheet, *ys: str, x: str | None = "A", style: str = "line",
             **panel) -> PlotSpec:
        x = column(sheet, x)
        ys = ys or [c.name for c in sheet.columns if c.role == "Y"]
        series = [Series(sheet, column(sheet, y), x, style) for y in ys]
        for i, s in enumerate(series):
            s.color = COLORS[i % len(COLORS)]
        spec = PlotSpec.single(series, **panel)
        self.host.add_graph(spec)
        return spec

    def export(self, spec: PlotSpec, path, **options):
        export.export(spec, path, **options)

    # ---- analysis -----------------------------------------------------
    def fit(self, sheet, x, y, model="Gaussian", *, count=1, error=None, show=True):
        """Fit a built-in model, "Peaks" (count=n), or your own formula in x.

        Returns a FitResult (values, stderr, r2, ...).
        """
        x, y, error = column(sheet, x), column(sheet, y), column(sheet, error)
        xs, ys, sigma = analysis.get_xy(sheet, x, y, error=error)
        if model == "Peaks":
            expression = fitting.peaks_model("Gaussian", count, "Constant")
        else:
            expression = fitting.MODELS.get(model, model)
        start = fitting.guess(model, expression, xs, ys, count=count)
        result = fitting.fit(expression, xs, ys, start, sigma)
        if show:
            out = fitting.run(sheet, x, y, expression, start, model=model, error=error)
            self.show(out)
        return result

    def run(self, operation: str, sheet, x=None, y=None, *, columns=None, show=True, **params):
        """Run a signal or statistics operation by its menu name."""
        if operation not in OPERATIONS:
            raise ValueError(f"Unknown operation. Choose from: {', '.join(OPERATIONS)}")
        op = OPERATIONS[operation]
        settings = {p.name: p.default for p in op.params} | params
        if op.inputs == "xy":
            out = op.run(sheet, column(sheet, x), column(sheet, y), None, None, **settings)
        else:
            out = op.run(sheet, [column(sheet, c) for c in columns or []], **settings)
        if show:
            self.show(out)
        return out

    def show(self, output):
        if output.sheet is not None:
            self.host.add_sheet(output.sheet)
        if output.plot is not None:
            self.host.add_graph(output.plot)
        self.host.add_report(output.title, output.report)

    # ---- projects -----------------------------------------------------
    def save_project(self, path):
        project.save(self.host.project(), path)
