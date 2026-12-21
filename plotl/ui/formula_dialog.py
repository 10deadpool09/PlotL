"""Create a calculated column, picking columns and functions from lists."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QMessageBox, QVBoxLayout,
)

from plotl.core import formulas
from plotl.core.worksheet import Worksheet


class FormulaDialog(QDialog):
    """OK adds the column; the dialog stays open if the formula does not work."""

    def __init__(self, sheet: Worksheet, parent=None):
        super().__init__(parent)
        self.setWindowTitle("New formula column")
        self.sheet = sheet
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.long_name, self.unit = QLineEdit(), QLineEdit()
        self.formula = QLineEdit(placeholderText="e.g.  B / max(B)")
        form.addRow("Long name", self.long_name)
        form.addRow("Unit", self.unit)
        form.addRow("Formula", self.formula)
        layout.addLayout(form)

        layout.addWidget(QLabel("Double-click to insert. i is the row number."))
        lists = QHBoxLayout()
        self.columns, self.functions = QListWidget(), QListWidget()
        self.columns.addItems([f"{c.name}: {c.label()}" for c in sheet.columns])
        self.functions.addItems(sorted({*formulas.FUNCTIONS, *formulas.ROW_FUNCTIONS}))
        self.columns.itemDoubleClicked.connect(
            lambda item: self.formula.insert(item.text().split(":")[0]))
        self.functions.itemDoubleClicked.connect(self.insert_function)
        lists.addWidget(self.columns)
        lists.addWidget(self.functions)
        layout.addLayout(lists)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.resize(480, 460)
        self.formula.setFocus()

    def insert_function(self, item):
        self.formula.insert(item.text() + "()")
        self.formula.cursorBackward(False, 1)
        self.formula.setFocus()

    def accept(self):
        text = self.formula.text().strip()
        try:
            if not text:
                raise ValueError("Enter a formula")
            formulas.parse(text)
            column = self.sheet.add_column(long_name=self.long_name.text().strip(),
                                           unit=self.unit.text().strip())
            self.sheet.set_properties(column.name, formula=text)
            if column.error:
                message = column.error
                self.sheet.remove_column(column.name)
                raise ValueError(message)
        except ValueError as exc:
            QMessageBox.warning(self, "PlotL", str(exc))
            return
        super().accept()
