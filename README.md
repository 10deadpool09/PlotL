# PlotL

Local data analysis and graphing app for Windows. Clean-room project.

## Licence

PlotL is free software under the GNU General Public License, version 3: see [LICENSE](LICENSE).
You may use, change and share it under those terms; anyone you give it to gets the same
rights. It includes a port of parts of [liborigin](https://github.com/SciDAVis/liborigin)
(GPL version 2 or later), whose original code and notices are in `third_party/liborigin/`.

## Run

Double-click `run.bat`, or:

    python -m plotl [data files...]

Needs Python 3.11+ with the packages in `pyproject.toml` (`pip install -e .[dev]`).
Run the tests with `python -m pytest`.

## Using it

- **Import** (Ctrl+O): CSV, TXT/DAT/TSV, Excel (.xlsx/.xlsm), JSON, and the worksheets
  of Origin `.opj` projects (see below). Delimiter, decimal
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
  - *Fonts* tab: family, size, bold and italic for the title, axis labels, tick numbers and
    legend. Anything unset follows the figure font.
  - *Ticks* tab: major and minor ticks of X and Y, each with show/hide, spacing or number,
    direction, length, width and colour. Spacing and number apply to linear axes.
- **Text on a graph** (Ctrl+T): type it, choose font, size, style and colour, then click where
  it goes. Drag to move it, double-click to edit it, clear the text to remove it.
- **Templates**: save a graph's style and apply it to another graph.
- **Curve fit** (Ctrl+F): linear, polynomial, peak shapes, exponentials, power law,
  sigmoid, sine, several peaks at once, or your own formula in `x`. Set starting values,
  limits or fixed values, and weight by an error column. You get a report, a table of the
  curve with its confidence band and residuals, and a graph.
- **Analysis > Signal processing**: smoothing, baseline correction, peak finding, FFT,
  frequency filters, interpolation, differentiation, integration.
- **Analysis > Statistics**: descriptive statistics, t-tests, one- and two-way ANOVA,
  correlation, normality and nonparametric tests.
- Smoothing, baseline, filter, derivative and integral results can go into new columns of
  the source worksheet (on by default). Other results are new worksheets. Neither updates
  when the source data changes.
- **Copy between worksheets:** select whole columns or rows, Ctrl+C, then Ctrl+V at a cell,
  Ctrl+Shift+V to add as new columns, or Ctrl+Alt+V to add as new rows. Imported files are
  only ever read; File > Save worksheet as CSV writes a new file.
- **Dark mode:** View > Dark mode. Graphs keep their own theme (F6 > Figure). All analyses skip masked and filtered-out points.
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

## Column formulas

Column > New formula column (Ctrl+Shift+F) creates one and lists the columns and functions;
F4 edits an existing one. Refer to other columns by letter; `i` is the row number, from 1.

- **Operators:** `+ - * / // %`, power `^` or `**`, `== != < <= > >=`, `and or not`
- **Constants:** `pi e nan`
- **Trigonometry (radians):** `sin cos tan asin acos atan atan2 sinh cosh tanh asinh acosh
  atanh hypot degrees radians unwrap sinc` (`arcsin` and similar also work)
- **Exponents and powers:** `exp ln log` (natural) `log10 log2 log1p exp2 expm1 logaddexp
  logaddexp2 sqrt cbrt square power reciprocal i0`
- **Rounding and arithmetic:** `abs fabs sign round rint trunc fix floor ceil mod fmod
  remainder gcd lcm copysign heaviside`
- **Limits and conditions:** `where(condition, if_true, if_false) clip maximum minimum fmax
  fmin nan_to_num isnan isfinite isinf isclose signbit logical_xor`
- **Along the column:** `cumsum cumprod nancumsum nancumprod diff ediff1d gradient sort
  argsort flip roll interp(x, xp, fp) convolve correlate`
- **One number per column:** `mean median std var min max sum prod ptp average percentile
  quantile argmin argmax count_nonzero trapezoid` and the `nan...` forms
- **One value per row:** `linspace logspace geomspace arange hanning hamming blackman
  bartlett kaiser`

Examples: `B / max(B)`, `where(B > 100, B, nan)`, `gradient(B) / gradient(A)`,
`convolve(B, hanning(5) / 2)`, `1239.84 / A` (nm to eV).

Empty cells stay empty; whole-column functions skip them. `std` and `var` are sample values.
`argsort`, `argmin` and `argmax` count from 0, while `i` counts from 1. Date columns count as
seconds since 1970. NumPy functions that read files, reshape data or return several arrays
are not offered. Plugins can add functions.

## Origin projects (.opj)

File > Import data (or `plotl.import_origin(path)` in the console) reads every worksheet of an
Origin `.opj` project into PlotL worksheets, one per book or sheet.

- **Read:** column names and values, text columns, empty cells.
- **Not read:** graphs, notes, matrices, functions, and Origin's X/Y column roles, long names
  and units (the first column becomes X, the rest Y). Dates come in as Origin's numbers.
- **Not supported:** the newer `.opju` format. Export those worksheets to CSV or Excel.
- **Status: experimental.** It is tested on files built from liborigin's documented layout,
  not yet on a file written by Origin. Check the numbers against Origin before relying on them.

The reader, `plotl/core/origin_opj.py`, is a Python port of parts of
[liborigin](https://github.com/SciDAVis/liborigin). The C++ it comes from is kept in
`third_party/liborigin/liborigin_reference.cpp` (with the licence and the exact upstream
version in `UPSTREAM.txt`). To read more of the file, port the matching functions from there;
each function in the Python file names its C++ original.

liborigin is under the GNU General Public License (version 2 or later), which is why PlotL
as a whole is under the GPL (see Licence below).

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

## To do

- [x] Treat all-number columns as numeric by default on import (CSV, Excel, text), instead of keeping them as text.
