"""Choose files and what to do with each of them."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout,
    QLineEdit, QListWidget, QPushButton, QSpinBox,
)

from plotl import batch
from plotl.analysis import fitting
from plotl.core.worksheet import short_name
from plotl.ui.analysis_dialogs import _AnalysisDialog


class BatchDialog(_AnalysisDialog):
    def __init__(self, template, settings, file_filter, parent=None):
        """template: PlotSpec of the active graph, or None."""
        super().__init__("Batch processing", parent)
        self.template, self.settings, self.file_filter = template, settings, file_filter

        self.files = QListWidget()
        row = QHBoxLayout()
        row.addWidget(QPushButton("Add files...", clicked=self.add_files))
        row.addWidget(QPushButton("Clear", clicked=self.files.clear))
        row.addStretch()
        self.body.addLayout(row)
        self.body.addWidget(self.files)

        self.figures = QGroupBox("Export the active graph's figure for each file", checkable=True)
        form = QFormLayout(self.figures)
        self.folder = QLineEdit()
        browse = QPushButton("Browse...", clicked=self.pick_folder)
        folder_row = QHBoxLayout()
        folder_row.addWidget(self.folder)
        folder_row.addWidget(browse)
        form.addRow("Folder", folder_row)
        self.format = QComboBox()
        self.format.addItems(["png", "svg", "pdf"])
        form.addRow("Format", self.format)
        self.figures.setChecked(template is not None)
        self.figures.setEnabled(template is not None)
        self.body.addWidget(self.figures)

        self.fitting = QGroupBox("Fit each file", checkable=True)
        self.fitting.setChecked(False)
        form = QFormLayout(self.fitting)
        self.model = QComboBox()
        self.model.addItems([*fitting.MODELS, "Peaks", "Custom"])
        self.formula = QLineEdit(placeholderText="Custom formula in x")
        self.count = QSpinBox(minimum=1, maximum=20, value=1)
        letters = [short_name(i) for i in range(52)]
        self.x = QComboBox(editable=True)
        self.x.addItems(letters)
        self.y = QComboBox(editable=True)
        self.y.addItems(letters)
        self.y.setCurrentText("B")
        for label, widget in (("Model", self.model), ("Formula", self.formula),
                              ("Peaks", self.count), ("X column", self.x), ("Y column", self.y)):
            form.addRow(label, widget)
        self.no_header = QCheckBox("X is the row number")
        form.addRow("", self.no_header)
        self.body.addWidget(self.fitting)
        self.add_buttons()
        self.resize(520, 620)

    def add_files(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Data files", self.settings.last_dir, self.file_filter)
        self.files.addItems(paths)

    def pick_folder(self):
        if folder := QFileDialog.getExistingDirectory(self, "Output folder", self.settings.last_dir):
            self.folder.setText(folder)

    def compute(self):
        files = [self.files.item(i).text() for i in range(self.files.count())]
        fit = None
        if self.fitting.isChecked():
            fit = batch.FitSettings(
                self.model.currentText(),
                None if self.no_header.isChecked() else self.x.currentText().strip().upper(),
                self.y.currentText().strip().upper(), self.count.value(),
                self.formula.text().strip())
        export = self.figures.isChecked() and self.template is not None
        s = self.settings

        def progress(number, name):
            self.setWindowTitle(f"Batch processing: {number + 1}/{len(files)} {name}")
            QApplication.processEvents()

        self.setEnabled(False)  # no double start while events are processed
        try:
            return batch.run(
                files, template=self.template if export else None,
                output_dir=self.folder.text().strip(), image_format=self.format.currentText(),
                fit=fit, progress=progress,
                export_options={"width_cm": s.export_width_cm, "height_cm": s.export_height_cm,
                                "font_size": s.export_font_size, "dpi": s.export_dpi})
        except OSError as exc:
            raise ValueError(str(exc)) from None
        finally:
            self.setEnabled(True)
