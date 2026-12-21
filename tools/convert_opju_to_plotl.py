"""Convert Origin .opju projects (worksheets AND graphs) to PlotL .plotl projects.

Run with the Python that has the `originpro` package (it needs Origin installed)
and PlotL's own requirements (numpy, pandas, ...):

    python tools/convert_opju_to_plotl.py FOLDER_OR_FILE [more ...] [--out OUTPUT_FOLDER]

For every x.opju you get x.plotl (existing files are never overwritten). It holds
- every worksheet, with long names and units,
- every graph, rebuilt as a PlotL graph: its layers become panels, each plot
  becomes a series (columns, line/scatter/column type, colour, symbol size),
  plus axis titles, axis limits and log scales,
- a report called "Conversion notes" listing everything that could not be read or
  was guessed, so you know what to check.

Graph details beyond that (fonts, tick styles, annotations, fills, layer
positions) are not carried over. Graph reading uses Origin's documented
`originpro` calls but has NOT been tested against a real Origin installation:
look at the notes and compare each graph with the original.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np  # noqa: E402

from plotl import project  # noqa: E402
from plotl.core import values  # noqa: E402
from plotl.core.worksheet import Worksheet  # noqa: E402
from plotl.plotting.spec import COLORS, Panel, PlotSpec, Series  # noqa: E402

# ---- Settings: edit these two lines to choose the folders ---------------------
# INPUT_FOLDER: a folder (searched including subfolders) or a single .opju file.
# OUTPUT_FOLDER: where the results go; leave empty to put each next to its source.
# Command-line arguments, if you give any, take priority over these.
INPUT_FOLDER = r""
OUTPUT_FOLDER = r""
# --------------------------------------------------------------------------------

# Origin plot-type codes as I know them; anything else falls back to line+symbol.
PLOT_TYPES = {200: "line", 201: "scatter", 202: "line+symbol", 203: "bar"}
_RANGE = re.compile(r"^\[(?P<book>[^\]]*)\](?P<sheet>[^!]*)!(?P<cols>.*)$")


# ---------------------------------------------------------------- reading Origin
def _try(notes: list[str], what: str, function, default=None):
    """Call an Origin accessor; a failure becomes a note instead of stopping."""
    try:
        return function()
    except Exception as error:  # Origin raises many kinds of errors
        notes.append(f"Could not read {what}: {error}")
        return default


# Origin column designations (LabTalk column "type" numbers) -> PlotL roles
_DESIGNATIONS = {0: "Y", 2: "yEr", 3: "X", 5: "Z", 6: "xEr"}


def _short_name(wks, index: int) -> str:
    """Origin's own column name (A, B, ... or a renamed one); empty when unreadable."""
    try:
        return str(wks.obj.Columns(index).GetName())
    except Exception:
        return ""


def _designation(wks, index: int) -> str:
    """PlotL role from Origin's column designation; empty when unreadable."""
    for prop in ("type", "Type"):
        try:
            return _DESIGNATIONS.get(int(wks.obj.Columns(index).GetNumProp(prop)), "")
        except Exception:
            continue
    return ""


def _dataset_name(plot) -> str:
    """Name of the data set a plot draws, e.g. Book1_B."""
    try:
        return str(plot.obj.GetDatasetName())
    except Exception:
        return ""


def extract(op, notes: list[str]) -> dict:
    """Read every workbook and graph of the open project into plain data."""
    if not hasattr(op, "pages"):
        raise RuntimeError("This originpro version has no op.pages(); update originpro")
    sheets = []
    for page in op.pages("w"):
        for wks in page:
            frame = _try(notes, f"worksheet {page.name}/{wks.name}", wks.to_df)
            if frame is None:
                continue
            long_names = _try(notes, f"long names of {page.name}", lambda: wks.get_labels("L"), [])
            units = _try(notes, f"units of {page.name}", lambda: wks.get_labels("U"), [])
            columns = []
            for index in range(frame.shape[1]):
                columns.append({
                    "long_name": (long_names[index] if index < len(long_names) else "") or "",
                    "unit": (units[index] if index < len(units) else "") or "",
                    "values": frame.iloc[:, index].tolist(),
                    "short": _short_name(wks, index),
                    "role": _designation(wks, index),
                })
            sheets.append({"book": page.name, "sheet": wks.name, "columns": columns})
    graphs = []
    for page in op.pages("g"):
        layers = []
        for layer in page:
            info = {"plots": []}
            for axis in ("x", "y"):
                axis_obj = _try(notes, f"{axis} axis of {page.name}", lambda: layer.axis(axis))
                if axis_obj is None:
                    continue
                info[axis + "_title"] = _try(notes, f"{axis} title of {page.name}",
                                             lambda: axis_obj.title, "")
                limits = _try(notes, f"{axis} limits of {page.name}", lambda: axis_obj.limits)
                if limits:
                    info[axis + "_min"], info[axis + "_max"] = limits[0], limits[1]
                scale = _try(notes, f"{axis} scale of {page.name}", lambda: axis_obj.scale)
                info[axis + "_log"] = scale == 2  # 1 linear, 2 log10 (Origin documentation)
            for plot in _try(notes, f"plots of {page.name}", layer.plot_list, []):
                info["plots"].append({
                    "range": _try(notes, f"data range of a plot in {page.name}", plot.lt_range, ""),
                    "dataset": _dataset_name(plot),
                    "type": _try(notes, f"plot type in {page.name}", lambda: plot.get_int("type")),
                    "color": _try(notes, f"colour in {page.name}", lambda: plot.color),
                    "symbol_size": _try(notes, f"symbol size in {page.name}",
                                        lambda: plot.symbol_size),
                })
            layers.append(info)
        graphs.append({"name": page.lname or page.name, "layers": layers})
    return {"sheets": sheets, "graphs": graphs}


# -------------------------------------------------------------- building PlotL
def _typed(cells):
    """(kind, array) for one column of Python values from Origin."""
    cleaned = [None if cell is None or (isinstance(cell, float) and np.isnan(cell)) else cell
               for cell in cells]
    if all(c is None or isinstance(c, (int, float, np.integer, np.floating)) for c in cleaned):
        return values.NUMERIC, np.array([np.nan if c is None else float(c) for c in cleaned])
    return values.infer(["" if c is None else str(c) for c in cleaned], lenient=True)


def _unique(name: str, taken: set[str]) -> str:
    candidate, number = name, 2
    while candidate in taken:
        candidate, number = f"{name}_{number}", number + 1
    taken.add(candidate)
    return candidate


def build_sheets(description: dict) -> tuple[list[Worksheet], dict]:
    """PlotL sheets, and a map (book, sheet) -> (worksheet, [PlotL column names])."""
    books: dict[str, int] = {}
    for entry in description["sheets"]:
        books[entry["book"]] = books.get(entry["book"], 0) + 1
    taken: set[str] = set()
    sheets, lookup = [], {}
    for entry in description["sheets"]:
        name = entry["book"] if books[entry["book"]] == 1 else f"{entry['book']}_{entry['sheet']}"
        rows = max((len(c["values"]) for c in entry["columns"]), default=0)
        sheet = Worksheet(_unique(name, taken), rows)
        names = []
        with sheet.batch():
            for index, column in enumerate(entry["columns"]):
                kind, data = _typed(column["values"])
                role = column.get("role") or ("X" if index == 0 else "Y")
                col = sheet.add_column(data, kind, role, column["long_name"], column["unit"])
                names.append(col.name)
        sheets.append(sheet)
        lookup[(entry["book"], entry["sheet"])] = (sheet, names, entry["columns"])
    return sheets, lookup


def _column_index(token: str, columns: list[dict]) -> int | None:
    """Position of a column named by an Origin range token (1-based number or name)."""
    token = token.strip().strip('"\'')
    if token.isdigit() and 1 <= int(token) <= len(columns):
        return int(token) - 1
    if len(token) <= 3 and token.isalpha():  # Origin's own letters A, B, ... AA
        index = 0
        for char in token.upper():
            index = index * 26 + ord(char) - 64
        if 1 <= index <= len(columns):
            return index - 1
    for index, column in enumerate(columns):
        if column["long_name"] == token:
            return index
    return None


def _hex(color) -> str | None:
    try:
        red, green, blue = (int(v) for v in color)
        if all(0 <= v <= 255 for v in (red, green, blue)):
            return f"#{red:02x}{green:02x}{blue:02x}"
    except (TypeError, ValueError):
        pass
    return None


def _find_dataset(dataset: str, lookup: dict):
    """(lookup key, column position) for an Origin data set name such as Book1_B."""
    wanted = dataset.strip().lower()
    for key, (sheet, names, columns) in lookup.items():
        book, sheet_name = key
        for position, column in enumerate(columns):
            short = column.get("short") or short_origin_letters(position)
            if wanted in (f"{book}_{short}".lower(), f"{book}_{sheet_name}_{short}".lower()):
                return key, position
    return None


def short_origin_letters(position: int) -> str:
    """Origin's default column names: A..Z, AA, AB, ..."""
    text, number = "", position + 1
    while number:
        number, rest = divmod(number - 1, 26)
        text = chr(65 + rest) + text
    return text


def _x_for(y: int, columns: list[dict]) -> int | None:
    """The X column of a Y column: the nearest X-designated column to its left."""
    for position in range(y - 1, -1, -1):
        if columns[position].get("role") == "X":
            return position
    return 0 if y > 0 else None


def build_series(plot: dict, lookup: dict, index: int, where: str, notes: list[str]):
    dataset = plot.get("dataset") or ""
    found = _find_dataset(dataset, lookup) if dataset else None
    if found:
        key, y = found
        sheet, names, columns = lookup[key]
        x = _x_for(y, columns)
        err = y + 1 if y + 1 < len(columns) and columns[y + 1].get("role") == "yEr" else None
    else:
        match = _RANGE.match(plot.get("range") or "")
        key = (match["book"], match["sheet"]) if match else None
        if key and key not in lookup:
            of_book = [k for k in lookup if k[0] == key[0]]
            key = of_book[0] if len(of_book) == 1 else key
        if not match or key not in lookup:
            notes.append(f"{where}: plot {index + 1} skipped, its data could not be found "
                         f"(data set {dataset!r}, range {plot.get('range')!r})")
            return None
        sheet, names, columns = lookup[key]
        inner = match["cols"]
        inner = inner[inner.find("(") + 1: inner.rfind(")")] if "(" in inner else inner
        tokens = [t for t in re.split(r"[,\s]+", inner) if t]
        positions = [_column_index(t, columns) for t in tokens]
        if not positions or None in positions or len(positions) > 3:
            notes.append(f"{where}: plot {index + 1} skipped, its data could not be found "
                         f"(data set {dataset!r}, range {plot.get('range')!r})")
            return None
        if len(positions) == 1:
            x, y, err = None, positions[0], None
        else:
            x, y, err = positions[0], positions[1], positions[2] if len(positions) == 3 else None
    code = plot.get("type")
    style = PLOT_TYPES.get(code, "line+symbol")
    if code not in PLOT_TYPES:
        notes.append(f"{where}: plot {index + 1} has Origin plot type {code!r}; "
                     "drawn as line+symbol")
    series = Series(sheet, names[y], names[x] if x is not None else None, style=style,
                    color=_hex(plot.get("color")) or COLORS[index % len(COLORS)],
                    yerr=names[err] if err is not None else None)
    if plot.get("symbol_size"):
        try:
            series.size = max(2.0, float(plot["symbol_size"]))
        except (TypeError, ValueError):
            pass
    if err is not None:
        sheet.set_properties(names[err], role="yEr")
    return series


def build_graph(entry: dict, lookup: dict, notes: list[str]) -> project.Graph | None:
    panels = []
    for number, layer in enumerate(entry["layers"], 1):
        where = f"Graph '{entry['name']}' layer {number}"
        series = [s for i, p in enumerate(layer.get("plots", []))
                  if (s := build_series(p, lookup, i, where, notes))]
        if not series:
            notes.append(f"{where}: no plots could be converted; layer skipped")
            continue
        panel = Panel(series=series, x_label=layer.get("x_title") or "",
                      y_label=layer.get("y_title") or "",
                      x_log=bool(layer.get("x_log")), y_log=bool(layer.get("y_log")))
        for side in ("x", "y"):
            for end in ("min", "max"):
                value = layer.get(f"{side}_{end}")
                if isinstance(value, (int, float)) and np.isfinite(value):
                    setattr(panel, f"{side}_{end}", float(value))
        panels.append(panel)
    if not panels:
        return None
    if len(panels) > 1:
        notes.append(f"Graph '{entry['name']}': {len(panels)} layers became {len(panels)} "
                     "panels; layers that were overlaid in Origin (e.g. a right-hand Y axis) "
                     "are separate here")
    return project.Graph(entry["name"], PlotSpec(panels=panels, columns=1))


def build_project(description: dict) -> tuple[project.Project, list[str]]:
    """Turn the plain data read from Origin into a PlotL project and a list of notes."""
    notes: list[str] = list(description.get("notes", []))
    sheets, lookup = build_sheets(description)
    graphs = []
    for entry in description["graphs"]:
        graph = build_graph(entry, lookup, notes)
        if graph:
            graphs.append(graph)
        else:
            notes.append(f"Graph '{entry['name']}' could not be converted")
    document = project.Project(sheets=sheets, graphs=graphs)
    text = "\n".join(f"- {n}" for n in notes) or "Nothing to report."
    document.reports.append(project.Report("Conversion notes", text))
    return document, notes


# ------------------------------------------------------------------- the tool
def free_path(path: Path) -> Path:
    candidate, number = path, 2
    while candidate.exists():
        candidate = path.with_name(f"{path.stem}_{number}{path.suffix}")
        number += 1
    return candidate


def convert(op, source: Path, out_dir: Path) -> str:
    notes: list[str] = []
    op.open(str(source))
    description = extract(op, notes)
    description["notes"] = notes
    document, all_notes = build_project(description)
    target = free_path(out_dir / (source.stem + ".plotl"))
    project.save(document, target)
    try:
        project.load(target)  # prove the file opens again
    except Exception as error:
        import traceback
        return f"failed: {target} was written but cannot be loaded back: {error}\n" + \
            traceback.format_exc()
    return (f"ok: {target} ({len(document.sheets)} sheets, {len(document.graphs)} graphs, "
            f"{len(all_notes)} notes)")


def find_sources(inputs) -> list[Path]:
    found = []
    for item in inputs:
        path = Path(item)
        found += sorted(path.rglob("*.opju")) if path.is_dir() else [path]
    return found


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("inputs", nargs="*", help=".opju files or folders that contain them (default: INPUT_FOLDER at the top of this script)")
    parser.add_argument("--out", help="output folder (default: OUTPUT_FOLDER at the top of this script, else next to each source file)")
    args = parser.parse_args()
    try:
        import originpro as op
    except ImportError:
        print("The originpro package is not installed (pip install originpro), "
              "and Origin must be installed.")
        return 2
    inputs = args.inputs or ([INPUT_FOLDER] if INPUT_FOLDER else [])
    if not inputs:
        print("No input given: pass a folder or file, or set INPUT_FOLDER at the top of this script.")
        return 1
    sources = find_sources(inputs)
    if not sources:
        print("No .opju files found.")
        return 1
    failures = 0
    try:
        for source in sources:
            out_folder = args.out or OUTPUT_FOLDER
            out_dir = Path(out_folder) if out_folder else source.parent
            out_dir.mkdir(parents=True, exist_ok=True)
            try:
                result = convert(op, source, out_dir)
            except Exception as error:
                result = f"failed: {error}"
            failures += result.startswith("failed")
            print(f"{source}: {result}")
    finally:
        if hasattr(op, "exit"):
            op.exit()
    print(f"{len(sources) - failures} of {len(sources)} converted. "
          "Open the 'Conversion notes' report in each project.")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
