"""Dialogs: import preview, column properties, export."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout, QLabel,
    QLineEdit, QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from plotl.core import importers, values
from plotl.core.worksheet import Column


def _combo(items, current=None) -> QComboBox:
    """items: list of (label, value)."""
    box = QComboBox()
    for label, value in items:
        box.addItem(label, value)
    index = box.findData(current)
    box.setCurrentIndex(max(index, 0))
    return box


def _spin(value, low, high, step=1.0, suffix="") -> QDoubleSpinBox:
    box = QDoubleSpinBox()
    box.setRange(low, high)
    box.setSingleStep(step)
    box.setValue(value)
    box.setSuffix(suffix)
    return box


class _FormDialog(QDialog):
    def __init__(self, title, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.layout_ = QVBoxLayout(self)
        self.form = QFormLayout()
        self.layout_.addLayout(self.form)

    def add_buttons(self):
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.layout_.addWidget(buttons)


class ImportDialog(_FormDialog):
    """Shows the detected format of a text or Excel file and lets the user fix it."""

    def __init__(self, path: Path, parent=None):
        super().__init__(f"Import {path.name}", parent)
        self.path = path
        self.sheet = None
        self.excel = path.suffix.lower() in importers.EXCEL_SUFFIXES
        auto = [("Detect", None)]
        if self.excel:
            names = importers.excel_sheet_names(path)
            self.sheet_box = _combo([(n, n) for n in names])
            self.form.addRow("Excel sheet", self.sheet_box)
        else:
            self.delimiter = _combo(auto + [("Tab", "\t"), ("Semicolon", ";"), ("Comma", ","),
                                            ("Pipe", "|"), ("Spaces", " ")])
            self.decimal = _combo(auto + [("Point (1.5)", "."), ("Comma (1,5)", ",")])
            self.form.addRow("Delimiter", self.delimiter)
            self.form.addRow("Decimal mark", self.decimal)
        self.skip = QSpinBox()
        self.skip.setRange(-1, 100000)
        self.skip.setSpecialValueText("Detect")
        self.skip.setValue(-1)
        self.header = _combo(auto + [("None", 0), ("Names", 1), ("Names and units", 2)])
        self.form.addRow("Lines to skip", self.skip)
        self.form.addRow("Header rows", self.header)

        self.status = QLabel()
        self.preview = QTableWidget()
        self.layout_.addWidget(self.status)
        self.layout_.addWidget(self.preview)
        self.add_buttons()
        self.resize(720, 520)

        boxes = [self.header] + ([self.sheet_box] if self.excel else [self.delimiter, self.decimal])
        for box in boxes:
            box.currentIndexChanged.connect(self.reload)
        self.skip.valueChanged.connect(self.reload)
        self.reload()

    def options(self) -> importers.ImportOptions:
        skip = self.skip.value()
        opt = importers.ImportOptions(skip_lines=None if skip < 0 else skip,
                                      header_rows=self.header.currentData())
        if self.excel:
            opt.sheet = self.sheet_box.currentData()
        else:
            opt.delimiter = self.delimiter.currentData()
            opt.decimal = self.decimal.currentData()
        return opt

    def reload(self):
        try:
            self.sheet = importers.import_file(self.path, self.options())
        except Exception as exc:  # any parse failure is shown in the dialog
            self.sheet = None
            self.status.setText(f"Cannot read the file: {exc}")
            self.preview.setRowCount(0)
            return
        cols = self.sheet.columns
        rows = min(self.sheet.n_rows, 50)
        self.status.setText(f"{self.sheet.n_rows} rows, {len(cols)} columns (first {rows} shown)")
        self.preview.setColumnCount(len(cols))
        self.preview.setRowCount(rows)
        self.preview.setHorizontalHeaderLabels([f"{c.label()}\n{c.kind}" for c in cols])
        for j, col in enumerate(cols):
            for i in range(rows):
                self.preview.setItem(i, j, QTableWidgetItem(col.text(i)))

    def accept(self):
        if self.sheet is not None:
            super().accept()


class ColumnDialog(_FormDialog):
    def __init__(self, col: Column, parent=None):
        super().__init__(f"Column {col.name}", parent)
        self.long_name = QLineEdit(col.long_name)
        self.unit = QLineEdit(col.unit)
        self.role = _combo([("X", "X"), ("Y", "Y"), ("Z (map values)", "Z"),
                             ("Y error", "yEr"), ("X error", "xEr"), ("None", "")], col.role)
        self.kind = _combo([(k.title(), k) for k in values.KINDS], col.kind)
        self.formula = QLineEdit(col.formula)
        self.formula.setPlaceholderText("e.g.  B * 2 + sin(A)    (empty = typed data)")
        self.form.addRow("Long name", self.long_name)
        self.form.addRow("Unit", self.unit)
        self.form.addRow("Plot as", self.role)
        self.form.addRow("Type", self.kind)
        self.form.addRow("Formula", self.formula)
        hint = QLabel("Use column letters and i (row number). Functions: sin cos exp ln log10 "
                      "sqrt abs where cumsum diff mean median std min max sum")
        hint.setWordWrap(True)
        self.layout_.addWidget(hint)
        self.add_buttons()
        self.resize(460, 0)

    def properties(self) -> dict:
        return {"long_name": self.long_name.text().strip(), "unit": self.unit.text().strip(),
                "role": self.role.currentData(), "kind": self.kind.currentData(),
                "formula": self.formula.text()}


class ExportDialog(_FormDialog):
    def __init__(self, settings, parent=None):
        super().__init__("Export figure", parent)
        self.width_ = _spin(settings.export_width_cm, 2, 200, 1, " cm")
        self.height_ = _spin(settings.export_height_cm, 2, 200, 1, " cm")
        self.font = _spin(settings.export_font_size, 4, 72, 1, " pt")
        self.dpi = QSpinBox()
        self.dpi.setRange(50, 2400)
        self.dpi.setValue(settings.export_dpi)
        self.transparent = QCheckBox("Transparent background")
        self.form.addRow("Width", self.width_)
        self.form.addRow("Height", self.height_)
        self.form.addRow("Font size", self.font)
        self.form.addRow("PNG resolution (dpi)", self.dpi)
        self.form.addRow("", self.transparent)
        self.add_buttons()
