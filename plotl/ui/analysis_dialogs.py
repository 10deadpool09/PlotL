"""Dialogs for the analysis operations and curve fitting.

Both dialogs run the computation when OK is pressed and stay open on errors, so
the user can correct the input. The result is left in ``self.output``.
"""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QHeaderView, QLineEdit, QListWidget,
    QListWidgetItem, QMessageBox, QPushButton, QSpinBox, QTableWidget, QTableWidgetItem,
    QVBoxLayout,
)

from plotl.analysis import add_to_source, fitting, get_xy
from plotl.analysis.operations import Operation
from plotl.core import values
from plotl.core.worksheet import Worksheet
from plotl.plotting.spec import series_from_selection
from plotl.ui.plot_dialog import Fields


def _number(text: str, default=None):
    text = text.strip()
    if not text:
        return default
    value = float(values.parse(text, values.NUMERIC))
    return value


def _column_items(sheet, numeric=True):
    return [(f"{c.name}: {c.label()}", c.name) for c in sheet.columns
            if not numeric or c.kind != values.TEXT]


def _combo(items, current=None) -> QComboBox:
    box = QComboBox()
    for label, value in items:
        box.addItem(label, value)
    box.setCurrentIndex(max(box.findData(current), 0))
    return box


class _AnalysisDialog(QDialog):
    def __init__(self, title, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.output = None
        self.body = QVBoxLayout(self)

    def add_buttons(self):
        box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        self.body.addWidget(box)

    def compute(self):
        raise NotImplementedError

    def accept(self):
        try:
            self.output = self.compute()
        except (ValueError, ArithmeticError, np.linalg.LinAlgError) as exc:
            QMessageBox.warning(self, "PlotL", str(exc))
            return
        super().accept()


class _XYInputs(Fields):
    """X column, Y column and X range, preselected from the grid selection."""

    def __init__(self, sheet: Worksheet, selected, extra=()):
        suggestion = series_from_selection(sheet, selected, "line")
        x = suggestion[0].x if suggestion else None
        y = suggestion[0].y if suggestion else None
        columns = _column_items(sheet)
        if not columns:
            raise ValueError("The worksheet has no numeric columns")
        super().__init__([
            ("x", "X column", "choice", [("Row number", None)] + columns),
            ("y", "Y column", "choice", columns),
            *extra,
            ("x_from", "Use X from", "limit", "Start"),
            ("x_to", "Use X to", "limit", "End"),
        ])
        self.values = SimpleNamespace(x=x, y=y or columns[0][1], x_from=None, x_to=None,
                                      **{f[0]: None for f in extra})
        self.load(self.values)

    def read(self):
        self.store()
        return self.values


class OperationDialog(_AnalysisDialog):
    def __init__(self, op: Operation, sheet: Worksheet, selected, parent=None):
        super().__init__(op.name, parent)
        self.op, self.sheet = op, sheet
        if op.inputs == "xy":
            self.xy = _XYInputs(sheet, selected)
            self.body.addWidget(self.xy)
        elif op.inputs == "columns":
            self.list = QListWidget()
            for label, name in _column_items(sheet):
                item = QListWidgetItem(label, self.list)
                item.setData(Qt.ItemDataRole.UserRole, name)
                checked = name in selected if selected else sheet.column(name).role == "Y"
                item.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
            self.body.addWidget(self.list)
        else:  # value + two factor columns
            self.factors = Fields([
                ("value", "Value column", "choice", _column_items(sheet)),
                ("a", "Factor A", "choice", _column_items(sheet, numeric=False)),
                ("b", "Factor B", "choice", _column_items(sheet, numeric=False)),
            ])
            names = [c.name for c in sheet.columns]
            self.chosen = SimpleNamespace(
                value=next((c.name for c in sheet.columns if c.kind == values.NUMERIC), None),
                a=names[0], b=names[min(1, len(names) - 1)])
            self.factors.load(self.chosen)
            self.body.addWidget(self.factors)

        self.params = Fields([(p.name, p.label, p.kind, p.extra) for p in op.params])
        for p in op.params:  # decimals before value, or small numbers are rounded away
            if p.kind == "float":
                self.params.widgets[p.name][0].setDecimals(6)
        self.settings = SimpleNamespace(**{p.name: p.default for p in op.params})
        self.params.load(self.settings)
        self.body.addWidget(self.params)
        self.same_sheet = QCheckBox("Add the result as new column(s) of this worksheet")
        self.same_sheet.setChecked(True)
        self.same_sheet.setVisible(op.same_rows)
        self.body.addWidget(self.same_sheet)
        self.add_buttons()
        self.resize(460, 0)

    def checked_columns(self) -> list[str]:
        items = (self.list.item(i) for i in range(self.list.count()))
        return [i.data(Qt.ItemDataRole.UserRole) for i in items
                if i.checkState() == Qt.CheckState.Checked]

    def compute(self):
        self.params.store()
        params = vars(self.settings)
        if self.op.inputs == "xy":
            v = self.xy.read()
            output = self.op.run(self.sheet, v.x, v.y, v.x_from, v.x_to, **params)
            if self.op.same_rows and self.same_sheet.isChecked():
                output = add_to_source(output, self.sheet, v.x, v.y, v.x_from, v.x_to)
            return output
        if self.op.inputs == "columns":
            return self.op.run(self.sheet, self.checked_columns(), **params)
        self.factors.store()
        c = self.chosen
        return self.op.run(self.sheet, [c.value, c.a, c.b], **params)


class FitDialog(_AnalysisDialog):
    """Choose a model, review starting values and limits, then fit."""

    def __init__(self, sheet: Worksheet, selected, parent=None):
        super().__init__("Curve fit", parent)
        self.sheet = sheet
        self.xy = _XYInputs(sheet, selected,
                            [("error", "Weight by error column", "choice",
                              [("None", None)] + _column_items(sheet))])
        self.xy.values.error = None
        self.body.addWidget(self.xy)

        self.model = _combo([(n, n) for n in
                             [*fitting.MODELS, "Polynomial", "Peaks", "Custom"]], "Gaussian")
        self.degree = QSpinBox(minimum=1, maximum=10, value=2, prefix="Degree ")
        self.shape = _combo([("Gaussian", "Gaussian"), ("Lorentzian", "Lorentzian")])
        self.count = QSpinBox(minimum=1, maximum=20, value=2, suffix=" peak(s)")
        self.baseline = _combo([(f"Baseline: {n.lower()}", n) for n in fitting.BASELINES], "Constant")
        self.formula = QLineEdit(placeholderText="e.g.  a*exp(-x/tau) + c")
        for widget in (self.model, self.degree, self.shape, self.count, self.baseline,
                       self.formula):
            self.body.addWidget(widget)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Parameter", "Start", "Min", "Max", "Fixed"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.body.addWidget(self.table)
        self.body.addWidget(QPushButton("Estimate starting values", clicked=self.refresh))
        self.add_buttons()
        self.resize(560, 600)

        for box in (self.model, self.shape, self.baseline):
            box.currentIndexChanged.connect(self.refresh)
        for spin in (self.degree, self.count):
            spin.valueChanged.connect(self.refresh)
        self.formula.editingFinished.connect(self.refresh_if_changed)
        self._shown = None
        self.refresh()

    def expression(self) -> str:
        model = self.model.currentData()
        if model == "Polynomial":
            return fitting.polynomial(self.degree.value())
        if model == "Peaks":
            return fitting.peaks_model(self.shape.currentData(), self.count.value(),
                                       self.baseline.currentData())
        if model == "Custom":
            return self.formula.text().strip()
        return fitting.MODELS[model]

    def refresh_if_changed(self):
        if self.expression() != self._shown:
            self.refresh()

    def refresh(self, *_):
        model = self.model.currentData()
        self.degree.setVisible(model == "Polynomial")
        for widget in (self.shape, self.count, self.baseline):
            widget.setVisible(model == "Peaks")
        self.formula.setReadOnly(model != "Custom")
        if model != "Custom":
            self.formula.setText(self.expression())
        expression = self.expression()
        self._shown = expression
        self.table.setRowCount(0)
        if not expression:
            return
        try:
            v = self.xy.read()
            x, y, _ = get_xy(self.sheet, v.x, v.y, v.x_from, v.x_to)
            parameters = fitting.guess(model, expression, x, y, count=self.count.value())
        except (ValueError, ArithmeticError, TypeError, np.linalg.LinAlgError):
            try:  # no estimate possible: still list the parameters
                parameters = [fitting.Parameter(n) for n in fitting.parameter_names(expression)]
            except ValueError:
                return  # incomplete custom formula; reported on OK
        for p in parameters:
            row = self.table.rowCount()
            self.table.insertRow(row)
            name = QTableWidgetItem(p.name)
            name.setFlags(Qt.ItemFlag.ItemIsEnabled)
            self.table.setItem(row, 0, name)
            for column, value in ((1, p.value), (2, p.min), (3, p.max)):
                text = f"{value:.8g}" if np.isfinite(value) else ""
                self.table.setItem(row, column, QTableWidgetItem(text))
            box = QCheckBox()
            box.setChecked(not p.vary)
            self.table.setCellWidget(row, 4, box)

    def parameters(self) -> list[fitting.Parameter]:
        def read(row, column, default):
            return _number(self.table.item(row, column).text(), default)

        return [fitting.Parameter(
            self.table.item(r, 0).text(), read(r, 1, 1.0), read(r, 2, -np.inf),
            read(r, 3, np.inf), not self.table.cellWidget(r, 4).isChecked())
            for r in range(self.table.rowCount())]

    def compute(self):
        self.refresh_if_changed()
        expression = self.expression()
        if not expression:
            raise ValueError("Enter a formula in x")
        v = self.xy.read()
        model = self.model.currentData()
        components = []
        if model == "Peaks" and self.count.value() > 1:
            components = fitting.peak_components(
                self.shape.currentData(), self.count.value(), self.baseline.currentData())
        return fitting.run(self.sheet, v.x, v.y, expression, self.parameters(), model=model,
                           error=v.error, x_from=v.x_from, x_to=v.x_to, components=components)
