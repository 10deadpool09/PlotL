"""The document: project files and undo history. No Qt imports.

A ``.plotl`` file is a zip holding ``project.json``. It contains data and
settings only, so opening one never runs code.
"""

from __future__ import annotations

import io
import json
import os
import zipfile
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

import numpy as np

from plotl.core.values import DATETIME, KINDS, NUMERIC, TEXT
from plotl.core.worksheet import Column, Worksheet
from plotl.plotting.spec import (
    FONT_ROLES, TICK_ROLES, Annotation, Panel, PlotSpec, Series, TextStyle, TickStyle,
)

FORMAT = 1
SUFFIX = ".plotl"
_ENTRY = "project.json"


@dataclass(eq=False)
class Graph:
    title: str
    spec: PlotSpec


@dataclass(eq=False)
class Report:
    title: str
    text: str


@dataclass
class Project:
    sheets: list[Worksheet] = field(default_factory=list)  # the ones shown
    graphs: list[Graph] = field(default_factory=list)
    reports: list[Report] = field(default_factory=list)

    def all_sheets(self) -> list[Worksheet]:
        """Shown sheets plus closed ones that a graph still uses."""
        found = dict.fromkeys(self.sheets)
        for graph in self.graphs:
            found.update(dict.fromkeys(graph.spec.sheets()))
        return list(found)


# ---- files ----------------------------------------------------------------
def _sheet_to_dict(sheet: Worksheet, shown: bool) -> dict:
    columns = []
    for c in sheet.columns:
        data = c.values.astype("int64") if c.kind == DATETIME else c.values
        columns.append({
            "name": c.name, "kind": c.kind, "role": c.role, "long_name": c.long_name,
            "unit": c.unit, "formula": c.formula, "values": data.tolist(),
            "masked": np.flatnonzero(c.mask).tolist()})
    return {"name": sheet.name, "shown": shown, "rows": sheet.n_rows,
            "filter": sheet.filter_expr, "next_column": sheet._next_index, "columns": columns}


def _sheet_from_dict(data: dict) -> Worksheet:
    n = int(data["rows"])
    sheet = Worksheet(str(data["name"]), n)
    for c in data["columns"]:
        kind = c["kind"]
        if kind not in KINDS or len(c["values"]) != n:
            raise ValueError("Damaged column data")
        if kind == DATETIME:
            array = np.array(c["values"], "int64").astype("datetime64[ns]")
        else:
            array = np.array(c["values"], float if kind == NUMERIC else object)
        mask = np.zeros(n, bool)
        mask[c["masked"]] = True
        sheet.columns.append(Column(c["name"], array, mask, kind, c["role"], c["long_name"],
                                    c["unit"], c["formula"]))
    sheet._next_index = int(data["next_column"])
    sheet.filter_expr = data["filter"]
    sheet.recalculate()
    return sheet


def _plain(obj, skip=()) -> dict:
    return {f.name: getattr(obj, f.name) for f in fields(obj) if f.name not in skip}


def _build(cls, data: dict, **extra):
    """Make a dataclass from saved values, ignoring settings this version lacks."""
    known = {f.name for f in fields(cls)}
    return cls(**{k: v for k, v in data.items() if k in known and k not in extra}, **extra)


def _spec_to_dict(spec: PlotSpec, index: dict) -> dict:
    fonts = {role: asdict(getattr(spec, role)) for role in FONT_ROLES}
    return {**_plain(spec, ("panels", *FONT_ROLES)), **fonts, "panels": [
        {**_plain(p, ("series", "annotations", *TICK_ROLES)),
         **{role: asdict(getattr(p, role)) for role in TICK_ROLES},
         "series": [{**_plain(s, ("sheet",)), "sheet": index[s.sheet]} for s in p.series],
         "annotations": [asdict(a) for a in p.annotations]}
        for p in spec.panels]}


def _spec_from_dict(data: dict, sheets: list[Worksheet]) -> PlotSpec:
    panels = []
    for p in data["panels"]:
        series = [_build(Series, {**s, "columns": tuple(s.get("columns", ()))},
                         sheet=sheets[s["sheet"]]) for s in p["series"]]
        annotations = [_build(Annotation, a) for a in p["annotations"]]
        ticks = {role: _build(TickStyle, p[role]) for role in TICK_ROLES if role in p}
        panels.append(_build(Panel, p, series=series, annotations=annotations, **ticks))
    fonts = {role: _build(TextStyle, data[role]) for role in FONT_ROLES if role in data}
    return _build(PlotSpec, data, panels=panels, **fonts)


def dumps(project: Project) -> bytes:
    sheets = project.all_sheets()
    index = {sheet: i for i, sheet in enumerate(sheets)}
    data = {
        "format": FORMAT,
        "sheets": [_sheet_to_dict(s, s in project.sheets) for s in sheets],
        "graphs": [{"title": g.title, "spec": _spec_to_dict(g.spec, index)}
                   for g in project.graphs],
        "reports": [asdict_report(r) for r in project.reports],
    }
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(_ENTRY, json.dumps(data))
    return buffer.getvalue()


def save(project: Project, path) -> None:
    path = Path(path)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_bytes(dumps(project))
    os.replace(temporary, path)  # a failed save never destroys the old file


def asdict_report(report: Report) -> dict:
    return {"title": report.title, "text": report.text}


def load(path) -> Project:
    return loads(Path(path).read_bytes())


def loads(content: bytes) -> Project:
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            data = json.loads(archive.read(_ENTRY).decode("utf-8"))
        if data["format"] > FORMAT:
            raise ValueError("The project was saved by a newer version of PlotL")
        sheets = [_sheet_from_dict(s) for s in data["sheets"]]
        return Project(
            [sheet for sheet, saved in zip(sheets, data["sheets"]) if saved["shown"]],
            [Graph(g["title"], _spec_from_dict(g["spec"], sheets)) for g in data["graphs"]],
            [Report(r["title"], r["text"]) for r in data["reports"]])
    except (zipfile.BadZipFile, KeyError, TypeError, IndexError, AttributeError) as exc:
        raise ValueError(f"Not a readable PlotL project ({type(exc).__name__})") from None


# ---- undo history ---------------------------------------------------------
@dataclass
class Snapshot:
    sheets: list  # (sheet, shown, state)
    graphs: list  # (graph, copy of its spec)
    reports: list  # Report objects (never edited)


_META = ("name", "kind", "role", "long_name", "unit", "formula")


def _same_array(a: np.ndarray, b: np.ndarray) -> bool:
    if a.dtype != b.dtype or a.shape != b.shape:
        return False
    return np.array_equal(a, b, equal_nan=a.dtype.kind in "fM")


def _sheet_state(sheet: Worksheet, previous: dict | None) -> dict:
    """Copy of a sheet's content, sharing unchanged arrays with ``previous``."""
    old = {c["name"]: c for c in previous["columns"]} if previous else {}
    columns = []
    for c in sheet.columns:
        entry = {key: getattr(c, key) for key in _META}
        for key in ("values", "mask"):
            current, before = getattr(c, key), old.get(c.name, {}).get(key)
            entry[key] = (before if before is not None and _same_array(before, current)
                          else current.copy())
        columns.append(entry)
    return {"name": sheet.name, "rows": sheet.n_rows, "filter": sheet.filter_expr,
            "next": sheet._next_index, "columns": columns}


def capture(project: Project, previous: Snapshot | None = None) -> Snapshot:
    old = {sheet: state for sheet, _, state in previous.sheets} if previous else {}
    return Snapshot(
        [(s, s in project.sheets, _sheet_state(s, old.get(s))) for s in project.all_sheets()],
        [(g, g.spec.clone()) for g in project.graphs],
        list(project.reports))


def restore_sheet(sheet: Worksheet, state: dict) -> None:
    """Put a sheet back, keeping the same object so windows and graphs stay linked."""
    sheet.name, sheet.n_rows = state["name"], state["rows"]
    sheet.filter_expr, sheet._next_index = state["filter"], state["next"]
    sheet.columns = [Column(values=c["values"].copy(), mask=c["mask"].copy(),
                            **{key: c[key] for key in _META}) for c in state["columns"]]
    sheet._changed()


def _signature(snapshot: Snapshot):
    sheets = {sheet: (shown, state["name"], state["rows"], state["filter"],
                      [(*(c[k] for k in _META), id(c["values"]), id(c["mask"]))
                       for c in state["columns"]])
              for sheet, shown, state in snapshot.sheets}
    graphs = {graph: spec for graph, spec in snapshot.graphs}
    return sheets, graphs, set(snapshot.reports)


def same(a: Snapshot, b: Snapshot) -> bool:
    return _signature(a) == _signature(b)


class History:
    def __init__(self, initial: Snapshot, limit: int = 100):
        self.current = initial
        self.limit = limit
        self.undone: list[Snapshot] = []
        self.done: list[Snapshot] = []

    def record(self, snapshot: Snapshot) -> bool:
        if same(snapshot, self.current):
            return False
        self.done = (self.done + [self.current])[-self.limit:]
        self.current, self.undone = snapshot, []
        return True

    def undo(self) -> Snapshot | None:
        if not self.done:
            return None
        self.undone.append(self.current)
        self.current = self.done.pop()
        return self.current

    def redo(self) -> Snapshot | None:
        if not self.undone:
            return None
        self.done.append(self.current)
        self.current = self.undone.pop()
        return self.current
