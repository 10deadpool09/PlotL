"""Text and font of one annotation."""

from __future__ import annotations

from dataclasses import replace

from PySide6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QPlainTextEdit, QVBoxLayout

from plotl.plotting.spec import Annotation
from plotl.ui.plot_dialog import Fields


class TextDialog(QDialog):
    """The edited copy is in ``self.note`` after OK."""

    def __init__(self, note: Annotation, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Text")
        self.note = replace(note)
        layout = QVBoxLayout(self)
        self.text = QPlainTextEdit(note.text)
        self.text.setMaximumHeight(90)
        layout.addWidget(self.text)
        self.fields = Fields([
            ("family", "Font (empty = figure)", "font", None),
            ("size", "Size in points (0 = figure)", "float", (0, 200)),
            ("bold", "Bold", "bool", None),
            ("italic", "Italic", "bool", None),
            ("color", "Color", "color", None),
        ])
        self.fields.load(self.note)
        layout.addWidget(self.fields)
        layout.addWidget(QLabel("Drag text on the graph to move it; double-click it to edit."))
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def accept(self):
        self.fields.store()
        self.note.text = self.text.toPlainText().rstrip()
        super().accept()
