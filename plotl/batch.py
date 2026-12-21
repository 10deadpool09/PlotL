"""Process many data files the same way: fit each one and/or export a figure."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np

from plotl.analysis import Output, fitting, get_xy, make_sheet, table
from plotl.core import importers
from plotl.plotting import export
from plotl.plotting.spec import PlotSpec


@dataclass
class FitSettings:
    model: str
    x: str | None  # column letter
    y: str
    count: int = 1  # peaks
    formula: str = ""  # for model "Custom"

    def expression(self) -> str:
        if self.model == "Peaks":
            return fitting.peaks_model("Gaussian", self.count, "Constant")
        return self.formula if self.model == "Custom" else fitting.MODELS[self.model]


def apply_figure(template: PlotSpec, sheet) -> PlotSpec:
    """The template figure drawn from another sheet, matched by column letter."""
    if len(template.sheets()) != 1:
        raise ValueError("The template graph must use exactly one worksheet")
    spec = template.clone()
    for panel in spec.panels:
        for s in panel.series:
            needed = [n for n in (s.x, s.y, s.z, s.yerr, s.xerr, s.upper, *s.columns) if n]
            if missing := [n for n in needed if not sheet.has_column(n)]:
                raise ValueError(f"no column {', '.join(missing)}")
            s.sheet = sheet
    return spec


def _free_path(folder: Path, stem: str, suffix: str) -> Path:
    """A file name that does not overwrite anything."""
    path, number = folder / f"{stem}{suffix}", 2
    while path.exists():
        path, number = folder / f"{stem}_{number}{suffix}", number + 1
    return path


def run(files, *, template: PlotSpec | None = None, output_dir=None, image_format="png",
        fit: FitSettings | None = None, export_options=None, progress=None) -> Output:
    """One failing file is recorded in the summary; the others still run."""
    if not files:
        raise ValueError("Choose at least one data file")
    if template is None and fit is None:
        raise ValueError("Choose figure export, fitting, or both")
    if template is not None:
        if not output_dir:
            raise ValueError("Choose an output folder")
        if len(template.sheets()) != 1:
            raise ValueError("The template graph must use exactly one worksheet")
        Path(output_dir).mkdir(parents=True, exist_ok=True)
    names = fitting.parameter_names(fit.expression()) if fit else []
    rows = []
    for number, file in enumerate(map(Path, files)):
        if progress:
            progress(number, file.name)
        status, values, errors, r2 = "ok", {}, {}, np.nan
        try:
            sheet = importers.import_file(file)
            if fit:
                x, y, _ = get_xy(sheet, fit.x, fit.y)
                expression = fit.expression()
                start = fitting.guess(fit.model, expression, x, y, count=fit.count)
                result = fitting.fit(expression, x, y, start)
                values, errors, r2 = result.values, result.stderr, result.r2
                if not result.converged:
                    status = "fit did not converge"
                elif result.at_limit:
                    status = "parameter at limit"
            if template is not None:
                export.export(apply_figure(template, sheet),
                              _free_path(Path(output_dir), file.stem, "." + image_format),
                              **(export_options or {}))
        except Exception as exc:  # recorded per file
            status = f"failed: {exc}"
        rows.append([file.name, status, r2]
                    + [v for n in names for v in (values.get(n, np.nan), errors.get(n, np.nan))])

    header = ["File", "Status"] + (["R²"] + [h for n in names for h in (n, f"{n} error")]
                                   if fit else [])
    rows = [row[: len(header)] for row in rows]
    sheet = make_sheet("Batch summary", [
        (label, "", "X" if i == 0 else "Y", [row[i] for row in rows])
        for i, label in enumerate(header)])
    failed = sum(row[1].startswith("failed") for row in rows)
    report = f"Batch: {len(rows)} file(s), {failed} failed\n\n{table(rows, header)}"
    if template is not None:
        report += f"\n\nFigures written to {Path(output_dir)}"
    return Output("Batch summary", report, sheet)
