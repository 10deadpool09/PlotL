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
- **Export** (Ctrl+E, with a graph active): PNG, SVG or PDF at a chosen size.

Projects cannot be saved yet: graphs are lost on exit. Keep worksheet data with
File > Save worksheet as CSV. There is no undo yet.

## Layout

    plotl/core/      data model, formulas, import (no Qt)
    plotl/plotting/  plot spec, screen renderer, export renderer
    plotl/ui/        Qt windows and dialogs
    tests/

## Roadmap

- [x] 1. Project skeleton
- [x] 2. Worksheet grid and import
- [x] 3. Line/scatter plotting, PNG/SVG/PDF export
- [x] 4. Other plot types (bar, histogram, box, area, heatmap, contour), error bars,
      dual Y, multi-panel, annotations, templates
- [ ] 5. Fitting, signal processing, statistics
- [ ] 6. Project files, undo/redo, scripting console, plugins, batch
- [ ] 7. OLE stage 1, then stage 2
