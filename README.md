# PlotL

Local data analysis and graphing app for Windows. Clean-room project.

## Run

Double-click `run.bat`, or:

    python -m plotl [data files...]

Needs Python 3.11+ with the packages in `pyproject.toml` (`pip install -e .[dev]`).
Run the tests with `python -m pytest`.

## Using it

- **Import** (Ctrl+O): CSV, TXT/DAT/TSV, Excel (.xlsx/.xlsm), JSON. Delimiter, decimal
  comma, title lines and name/unit header rows are detected, with a preview to override.
- **Columns** (F4 or right-click a header): long name, unit, X/Y role, type, formula.
  Formulas use column letters and `i` (row number), e.g. `B / max(B)`.
- **Data**: mask cells (Ctrl+M), filter rows (`B > 0 and A < 10`), sort by the current column.
- **Plot**: select columns, then pick a type in the Plot menu: line, scatter, line + symbol,
  bar, area, histogram, box, heatmap, contour. Each Y uses the nearest X column to its
  left. Graphs follow edits to the data.
  - *Error bars*: set a column to "Y error" or "X error"; it attaches to the Y on its left.
  - *Heatmap/contour*: either X, Y and Z columns (set one to "Z"), or two or more Y
    columns treated as the rows of a matrix.
  - *Layouts*: Double Y axis, Stacked panels, or Merge all graphs into panels.
- **Plot properties** (F6): titles, labels, ranges, log axes, legend, series style,
  annotations, theme, font and panels per row.
- **Templates**: save a graph's style and apply it to another graph.
- **Curve fit** (Ctrl+F): linear, polynomial, peak shapes, exponentials, power law,
  sigmoid, sine, several peaks at once, or your own formula in `x`. Set starting values,
  limits or fixed values, and weight by an error column. You get a report, a table of the
  curve with its confidence band and residuals, and a graph.
- **Analysis > Signal processing**: smoothing, baseline correction, peak finding, FFT,
  frequency filters, interpolation, differentiation, integration.
- **Analysis > Statistics**: descriptive statistics, t-tests, one- and two-way ANOVA,
  correlation, normality and nonparametric tests.
- Analysis results are new worksheets and reports; they do not update when the source
  data changes. All analyses skip masked and filtered-out points.
- **Export** (Ctrl+E, with a graph active): PNG, SVG or PDF at a chosen size.

## Projects, undo, scripting

- **Projects** (Ctrl+S, Ctrl+Shift+O): a `.plotl` file keeps worksheets, graphs and reports.
  It holds data and settings only; opening one never runs code.
- **Undo/redo** (Ctrl+Z, Ctrl+Y): edits, plot settings, scripts, and closed windows, up to
  100 steps. History is not saved in the project.
- **Python console** (F12): `plotl` is the scripting interface, for example
  `plotl.fit(plotl.sheet(), "A", "B", "Gaussian")`. File > Run script runs a file the same way.
- **Without a window**: `python -m plotl --run script.py files...`
  (see `examples/batch_script.py`).
- **Batch** (File > Batch processing): fit many files into one summary table, and/or export
  the active graph's figure for each file. Columns are matched by letter.
- **Plugins**: `.py` files in `%APPDATA%\PlotL\plugins` (Tools > Open plugins folder), loaded
  at start. A plugin can add formula functions, fit models, signal operations and menu
  entries (see `examples/plugins/`). Plugins have full access to your computer, so only
  install ones you trust.

## Figures in Word and PowerPoint (OLE)

Once per computer (and again if you move the PlotL folder or change Python):

    python -m plotl --register-ole

This writes entries for your user only (add `--dry-run` to list them without writing) and
also makes `.plotl` files open in PlotL. `--unregister-ole` removes them.

1. Click a graph, then Edit > Copy figure for Word/PowerPoint (Ctrl+Shift+C).
2. Paste into the document (Ctrl+V).
3. Double-click the figure to edit it in PlotL. Ctrl+S updates the document; closing the
   window asks whether to update. Save the document itself as usual.

- The document holds **all columns of every worksheet the graph uses**, not only the
  plotted ones. Anyone you send the file to can read them.
- The picture is the first graph, at the export width, height and font size set when
  you copied it (Export figure sets them).
- Editing needs PlotL registered on that computer. Elsewhere the picture still displays.
- Not supported yet: editing inside the Word window, Insert > Object, linked figures.
- Problems are logged in `%APPDATA%\PlotL\ole.log`.

## Layout

    plotl/core/      data model, formulas, import (no Qt)
    plotl/plotting/  plot spec, screen renderer, export renderer
    plotl/analysis/  fitting, signal processing, statistics (no Qt)
    plotl/*.py       projects and undo, scripting API, plugins, batch
    plotl/ole/       Word/PowerPoint embedding (Windows)
    plotl/ui/        Qt windows and dialogs
    tests/

## Roadmap

- [x] 1. Project skeleton
- [x] 2. Worksheet grid and import
- [x] 3. Line/scatter plotting, PNG/SVG/PDF export
- [x] 4. Other plot types (bar, histogram, box, area, heatmap, contour), error bars,
      dual Y, multi-panel, annotations, templates
- [x] 5. Fitting, signal processing, statistics
- [x] 6. Project files, undo/redo, scripting console, plugins, batch
- [x] 7a. OLE stage 1: paste into Word/PowerPoint, double-click to edit
- [ ] 7b. OLE stage 2: in-place editing, live updates
