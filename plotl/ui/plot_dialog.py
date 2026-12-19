"""Plot properties: figure, panel, series and annotation settings."""

from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox, QColorDialog, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
    QFontComboBox, QFormLayout, QHBoxLayout, QHeaderView, QLineEdit, QPushButton, QSpinBox,
    QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget,
)

from plotl.core import values
from plotl.plotting.spec import (
    ANNOTATIONS, COLORMAPS, LEGEND_POSITIONS, MAP_STYLES, STYLES, SYMBOLS, Annotation, PlotSpec,
)
from plotl.plotting.themes import THEMES


class ColorButton(QPushButton):
    def __init__(self):
        super().__init__()
        self.clicked.connect(self._pick)

    def set(self, color: str):
        self.setText(color)
        self.setStyleSheet(f"border-left: 24px solid {color}; padding: 3px;")

    def _pick(self):
        color = QColorDialog.getColor(QColor(self.text()), self)
        if color.isValid():
            self.set(color.name())


class Fields(QWidget):
    """A form bound to attributes of one object: load(obj), then store()."""

    def __init__(self, fields):
        """fields: (attribute, label, type, extra) tuples."""
        super().__init__()
        self.form = QFormLayout(self)
        self.target = None
        self.widgets = {}
        for attr, label, kind, extra in fields:
            widget = self._make(kind, extra)
            self.widgets[attr] = (widget, kind)
            self.form.addRow(label, widget)

    @staticmethod
    def _make(kind, extra):
        if kind == "bool":
            return QCheckBox()
        if kind == "color":
            return ColorButton()
        if kind == "choice":
            box = QComboBox()
            for item in extra:
                label, value = item if isinstance(item, tuple) else (item.title(), item)
                box.addItem(label, value)
            return box
        if kind in ("int", "float"):
            box = QSpinBox() if kind == "int" else QDoubleSpinBox()
            box.setRange(*extra)
            return box
        if kind == "font":
            box = QFontComboBox()
            box.setEditable(True)
            return box
        edit = QLineEdit()
        if extra:
            edit.setPlaceholderText(extra)
        return edit

    def load(self, target):
        self.target = target
        self.setEnabled(target is not None)
        if target is None:
            return
        for attr, (widget, kind) in self.widgets.items():
            value = getattr(target, attr)
            if kind == "bool":
                widget.setChecked(value)
            elif kind == "color":
                widget.set(value)
            elif kind == "choice":
                index = widget.findData(value)
                if index < 0:  # e.g. a column that is no longer numeric
                    widget.addItem(str(value), value)
                    index = widget.count() - 1
                widget.setCurrentIndex(index)
            elif kind in ("int", "float"):
                widget.setValue(value)
            elif kind == "font":
                widget.setCurrentText(value)
            elif kind == "limit":
                widget.setText("" if value is None else f"{value:.12g}")
            else:
                widget.setText(value)

    def store(self):
        if self.target is None:
            return
        for attr, (widget, kind) in self.widgets.items():
            if kind == "bool":
                value = widget.isChecked()
            elif kind == "choice":
                value = widget.currentData()
            elif kind in ("int", "float"):
                value = widget.value()
            elif kind == "font":
                value = widget.currentText().strip()
            elif kind == "limit":
                text = widget.text().strip()
                try:
                    value = None if not text else float(values.parse(text, values.NUMERIC))
                except ValueError:
                    continue  # keep the old limit if the text is not a number
            else:
                value = widget.text()
            setattr(self.target, attr, value)


def _columns_of(sheet, none_label="None"):
    return [(none_label, None)] + [
        (f"{c.name}: {c.label()}", c.name) for c in sheet.columns if c.kind == values.NUMERIC]


class PlotDialog(QDialog):
    """Edits a copy of the spec, and writes it back only when accepted."""

    def __init__(self, spec: PlotSpec, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Plot properties")
        self.original = spec
        self.spec = spec.clone()
        layout = QVBoxLayout(self)

        self.panel_box = QComboBox()
        self.panel_box.addItems([f"Panel {i + 1}" for i in range(len(self.spec.panels))])
        self.panel_box.setVisible(len(self.spec.panels) > 1)
        layout.addWidget(self.panel_box)

        tabs = QTabWidget()
        layout.addWidget(tabs)
        limit = ("limit", "Automatic")
        self.panel_fields = Fields([
            ("title", "Title", "text", None),
            ("x_label", "X label", "text", "From column"),
            ("y_label", "Y label", "text", "From column"),
            ("y2_label", "Right Y label", "text", "From column"),
            ("x_log", "Logarithmic X", "bool", None),
            ("y_log", "Logarithmic Y", "bool", None),
            ("y2_log", "Logarithmic right Y", "bool", None),
            ("x_min", "X from", *limit), ("x_max", "X to", *limit),
            ("y_min", "Y from", *limit), ("y_max", "Y to", *limit),
            ("grid", "Grid", "bool", None),
            ("legend", "Legend", "bool", None),
            ("legend_position", "Legend position", "choice", LEGEND_POSITIONS),
        ])
        tabs.addTab(self.panel_fields, "Axes")

        series_tab = QWidget()
        series_layout = QVBoxLayout(series_tab)
        self.series_box = QComboBox()
        series_layout.addWidget(self.series_box)
        self.series_area = QVBoxLayout()
        series_layout.addLayout(self.series_area)
        series_layout.addStretch()
        self.series_fields = None
        tabs.addTab(series_tab, "Series")

        notes_tab = QWidget()
        notes_layout = QVBoxLayout(notes_tab)
        self.notes = QTableWidget(0, 5)
        self.notes.setHorizontalHeaderLabels(["Type", "X", "Y", "Text", "Color"])
        self.notes.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        notes_layout.addWidget(self.notes)
        buttons = QHBoxLayout()
        buttons.addWidget(QPushButton("Add", clicked=lambda: self.add_note(Annotation())))
        buttons.addWidget(QPushButton("Remove",
                                      clicked=lambda: self.notes.removeRow(self.notes.currentRow())))
        buttons.addStretch()
        notes_layout.addLayout(buttons)
        tabs.addTab(notes_tab, "Annotations")

        self.figure_fields = Fields([
            ("theme", "Theme", "choice", tuple(THEMES)),
            ("font_family", "Font (empty = theme)", "font", None),
            ("columns", "Panels per row", "int", (1, 8)),
        ])
        tabs.addTab(self.figure_fields, "Figure")
        self.figure_fields.load(self.spec)

        box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        layout.addWidget(box)
        self.resize(520, 560)

        self.panel = None
        self.panel_box.currentIndexChanged.connect(self.select_panel)
        self.series_box.currentIndexChanged.connect(self.select_series)
        self.select_panel(0)

    # ---- panel, series, annotations -----------------------------------
    def select_panel(self, index: int):
        self.store()
        self.panel = self.spec.panels[index]
        self.panel_fields.load(self.panel)
        self.notes.setRowCount(0)
        for note in self.panel.annotations:
            self.add_note(note)
        self.series_box.blockSignals(True)
        self.series_box.clear()
        self.series_box.addItems([s.label or f"{s.sheet.name}: {s.z or s.y}"
                                  for s in self.panel.series])
        self.series_box.blockSignals(False)
        self.select_series(0 if self.panel.series else -1)

    def select_series(self, index: int):
        if self.series_fields is not None:
            self.series_fields.store()
            self.series_fields.setParent(None)
            self.series_fields = None
        if index < 0:
            return
        series = self.panel.series[index]
        fields = [("label", "Label", "text", "From column")]
        if series.style in MAP_STYLES:
            fields += [("style", "Style", "choice", MAP_STYLES),
                       ("colormap", "Color map", "choice", COLORMAPS),
                       ("levels", "Contour levels", "int", (2, 100)),
                       ("width", "Contour width", "float", (0.1, 20))]
        else:
            styles = STYLES if series.style == "band" else tuple(x for x in STYLES if x != "band")
            fields += [("style", "Style", "choice", styles),
                       ("color", "Color", "color", None),
                       ("width", "Line width", "float", (0.1, 20)),
                       ("symbol", "Symbol", "choice", SYMBOLS),
                       ("size", "Symbol size", "float", (1, 40))]
            if series.style == "histogram":
                fields.append(("bins", "Bins (0 = auto)", "int", (0, 10000)))
            fields += [("axis", "Y axis", "choice", ("left", "right")),
                       ("yerr", "Y error column", "choice", _columns_of(series.sheet)),
                       ("xerr", "X error column", "choice", _columns_of(series.sheet))]
        self.series_fields = Fields(fields)
        self.series_fields.load(series)
        self.series_area.addWidget(self.series_fields)

    def add_note(self, note: Annotation):
        row = self.notes.rowCount()
        self.notes.insertRow(row)
        kind = QComboBox()
        for name, label in zip(ANNOTATIONS, ("Text", "Horizontal line", "Vertical line")):
            kind.addItem(label, name)
        kind.setCurrentIndex(ANNOTATIONS.index(note.kind))
        self.notes.setCellWidget(row, 0, kind)
        for column, value in ((1, f"{note.x:.12g}"), (2, f"{note.y:.12g}"), (3, note.text)):
            self.notes.setItem(row, column, QTableWidgetItem(value))
        color = ColorButton()
        color.set(note.color)
        self.notes.setCellWidget(row, 4, color)

    def _read_notes(self) -> list[Annotation]:
        def number(row, column):
            try:
                value = float(values.parse(self.notes.item(row, column).text(), values.NUMERIC))
            except ValueError:
                return 0.0
            return 0.0 if value != value else value

        return [Annotation(self.notes.cellWidget(r, 0).currentData(), number(r, 1), number(r, 2),
                           self.notes.item(r, 3).text(), self.notes.cellWidget(r, 4).text())
                for r in range(self.notes.rowCount())]

    def store(self):
        if self.panel is None:
            return
        self.panel_fields.store()
        if self.series_fields is not None:
            self.series_fields.store()
        self.panel.annotations = self._read_notes()

    def accept(self):
        self.store()
        self.figure_fields.store()
        self.original.__dict__.update(self.spec.__dict__)
        super().accept()
