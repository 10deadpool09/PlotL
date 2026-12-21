"""Worksheet: typed columns with units, formulas, masking, sorting and filtering.

Columns have permanent short names (A, B, ... AA) that formulas and plots refer
to. A deleted name is never reused, so old references cannot silently rebind.
All changes go through Worksheet methods, which recalculate and notify.
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass

import numpy as np

from plotl.core import formulas, values
from plotl.core.values import DATETIME, NUMERIC, TEXT

ROLES = ("X", "Y", "Z", "yEr", "xEr", "")


def short_name(index: int) -> str:
    name = ""
    index += 1
    while index:
        index, rem = divmod(index - 1, 26)
        name = chr(ord("A") + rem) + name
    return name


@dataclass(eq=False)
class Column:
    name: str
    values: np.ndarray
    mask: np.ndarray
    kind: str = NUMERIC
    role: str = "Y"
    long_name: str = ""
    unit: str = ""
    formula: str = ""
    error: str = ""

    def label(self) -> str:
        """Human-readable axis/legend text."""
        text = self.long_name or self.name
        return f"{text} ({self.unit})" if self.unit else text

    def text(self, row: int) -> str:
        return values.format(self.values[row], self.kind)


class Worksheet:
    def __init__(self, name: str = "Sheet1", n_rows: int = 0):
        self.name = name
        self.n_rows = n_rows
        self.columns: list[Column] = []
        self.filter_expr = ""
        self.filter_error = ""
        self._next_index = 0
        self._listeners = []
        self._batch = 0

    @classmethod
    def blank(cls, name="Sheet1", n_cols=2, n_rows=32) -> "Worksheet":
        sheet = cls(name, n_rows)
        for i in range(n_cols):
            sheet.add_column(role="X" if i == 0 else "Y")
        return sheet

    # ---- notification -------------------------------------------------
    def subscribe(self, callback):
        self._listeners.append(callback)

    def unsubscribe(self, callback):
        if callback in self._listeners:
            self._listeners.remove(callback)

    @contextmanager
    def batch(self):
        """Group edits: recalculate and notify once, at the end."""
        self._batch += 1
        try:
            yield
        finally:
            self._batch -= 1
            self._changed()

    def _changed(self):
        if self._batch:
            return
        self.recalculate()
        for callback in list(self._listeners):
            callback()

    # ---- columns and rows ---------------------------------------------
    def column(self, name: str) -> Column:
        for col in self.columns:
            if col.name == name:
                return col
        raise KeyError(name)

    def has_column(self, name: str) -> bool:
        return any(c.name == name for c in self.columns)

    def add_column(self, data=None, kind=NUMERIC, role="Y", long_name="", unit="") -> Column:
        if data is not None and len(data) > self.n_rows:
            self._resize(len(data))
        array = values.empty(kind, self.n_rows)
        if data is not None:
            array[: len(data)] = data
        col = Column(short_name(self._next_index), array, np.zeros(self.n_rows, bool),
                     kind, role, long_name, unit)
        self._next_index += 1
        self.columns.append(col)
        self._changed()
        return col

    def remove_column(self, name: str):
        self.columns.remove(self.column(name))
        self._changed()

    def set_n_rows(self, n: int):
        self._resize(n)
        self._changed()

    def _resize(self, n: int):
        for col in self.columns:
            data = values.empty(col.kind, n)
            mask = np.zeros(n, bool)
            keep = min(n, self.n_rows)
            data[:keep], mask[:keep] = col.values[:keep], col.mask[:keep]
            col.values, col.mask = data, mask
        self.n_rows = n

    # ---- editing ------------------------------------------------------
    def set_cell(self, row: int, name: str, text: str):
        """Set a cell from text. Raises ValueError if it does not fit."""
        col = self.column(name)
        if col.formula:
            raise ValueError(f"Column {name} is calculated; edit its formula instead")
        try:
            value = values.parse(text, col.kind)
        except ValueError:
            is_blank = (col.kind == NUMERIC and np.isnan(col.values).all()
                        or col.kind == DATETIME and np.isnat(col.values).all())
            if not is_blank:
                raise
            # the first entry in an empty column decides its type
            kind, parsed = values.infer([text])
            col.kind, col.values = kind, values.empty(kind, self.n_rows)
            value = parsed[0]
        col.values[row] = value
        self._changed()

    def set_properties(self, name: str, *, long_name=None, unit=None, role=None,
                       kind=None, formula=None):
        col = self.column(name)
        if formula is not None and formula.strip():
            formulas.parse(formula)  # reject bad syntax before changing anything
        if role is not None:
            if role not in ROLES:
                raise ValueError(f"Unknown role {role!r}")
            col.role = role
        if long_name is not None:
            col.long_name = long_name
        if unit is not None:
            col.unit = unit
        if kind is not None and kind != col.kind:
            self._convert(col, kind)
        if formula is not None:
            col.formula, col.error = formula.strip(), ""
        self._changed()

    def _convert(self, col: Column, kind: str):
        new = values.empty(kind, self.n_rows)
        for row in range(self.n_rows):
            try:
                new[row] = values.parse(col.text(row), kind)
            except ValueError:
                pass  # unconvertible cells become empty
        col.kind, col.values = kind, new

    def set_mask(self, cells, masked: bool):
        """cells: iterable of (row, column name)."""
        for row, name in cells:
            self.column(name).mask[row] = masked
        self._changed()

    def sort(self, by: str, ascending: bool = True):
        """Reorder whole rows by one column; empty cells always go last."""
        col = self.column(by)
        rows = np.arange(self.n_rows)
        if col.kind == NUMERIC:
            blank = np.isnan(col.values)
        elif col.kind == DATETIME:
            blank = np.isnat(col.values)
        else:
            blank = col.values == ""
        filled = rows[~blank]
        keys = col.values[filled]
        if ascending:
            order = np.argsort(keys, kind="stable")
        else:  # stable descending: ties keep their original order
            order = len(keys) - 1 - np.argsort(keys[::-1], kind="stable")[::-1]
        order = np.concatenate((filled[order], rows[blank]))
        for c in self.columns:
            c.values, c.mask = c.values[order], c.mask[order]
        self._changed()

    # ---- formulas and filter ------------------------------------------
    def _variables(self) -> dict:
        out = {"i": np.arange(1, self.n_rows + 1, dtype=float)}
        for col in self.columns:
            if col.kind == DATETIME:  # seconds since 1970
                seconds = col.values.astype("int64") / 1e9
                out[col.name] = np.where(np.isnat(col.values), np.nan, seconds)
            elif col.kind == TEXT:
                out[col.name] = col.values.astype(str)
            else:
                out[col.name] = col.values
        return out

    def recalculate(self):
        done, active = set(), []

        def visit(col: Column):
            if col.name in done or not col.formula:
                return
            if col.name in active:
                cycle = active[active.index(col.name):]
                for name in cycle:
                    self.column(name).error = "Circular reference: " + " -> ".join(cycle)
                return
            active.append(col.name)
            try:
                tree = formulas.parse(col.formula)
                for name in sorted(formulas.names(tree)):
                    if self.has_column(name):
                        visit(self.column(name))
                if not col.error:
                    self._apply(col, formulas.evaluate(tree, self._variables()))
            except formulas.FormulaError as exc:
                col.error = str(exc)
            finally:
                active.pop()
                done.add(col.name)
                if col.error:
                    col.kind, col.values = NUMERIC, values.empty(NUMERIC, self.n_rows)

        for col in self.columns:
            col.error = ""
        for col in self.columns:
            visit(col)

    def _apply(self, col: Column, result):
        try:
            result = np.broadcast_to(np.asarray(result), (self.n_rows,))
        except ValueError:
            raise formulas.FormulaError("Result has the wrong number of rows") from None
        if result.dtype.kind in "USO":
            col.kind = TEXT
            col.values = np.array([str(v) for v in result], dtype=object)
        else:
            col.kind = NUMERIC
            col.values = np.array(result, dtype=float)

    def set_filter(self, expr: str):
        expr = expr.strip()
        if expr:
            self._evaluate_filter(expr)  # raises FormulaError if invalid
        self.filter_expr = expr
        self._changed()

    def _evaluate_filter(self, expr: str) -> np.ndarray:
        result = np.asarray(formulas.evaluate(formulas.parse(expr), self._variables()))
        if result.dtype != bool:
            raise formulas.FormulaError("A filter must be a condition, e.g. B > 0")
        return np.broadcast_to(result, (self.n_rows,))

    def visible_rows(self) -> np.ndarray:
        """Row indices that pass the filter (all rows if the filter is broken)."""
        rows = np.arange(self.n_rows)
        self.filter_error = ""
        if self.filter_expr:
            try:
                return rows[self._evaluate_filter(self.filter_expr)]
            except formulas.FormulaError as exc:
                self.filter_error = str(exc)
        return rows
