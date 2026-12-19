"""Main window: an MDI workspace holding worksheet and graph windows."""

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QFontDatabase, QKeySequence
from PySide6.QtWidgets import (
    QFileDialog, QInputDialog, QMainWindow, QMdiArea, QMdiSubWindow, QMessageBox, QPlainTextEdit,
)

from plotl.analysis import Output
from plotl.analysis.operations import OPERATIONS
from plotl.config import Settings
from plotl.core import importers
from plotl.core.worksheet import Worksheet
from plotl.plotting import export, themes
from plotl.plotting.interactive import PlotCanvas
from plotl.plotting.spec import PlotSpec, double_y, series_from_selection, stacked
from plotl.ui.analysis_dialogs import FitDialog, OperationDialog
from plotl.ui.dialogs import ColumnDialog, ExportDialog, ImportDialog
from plotl.ui.plot_dialog import PlotDialog
from plotl.ui.worksheet_view import WorksheetView

_FILE_FILTER = ("Data files (*.csv *.txt *.dat *.tsv *.asc *.xlsx *.xlsm *.json);;"
                "All files (*)")


class _SubWindow(QMdiSubWindow):
    def __init__(self, widget, title, can_close=None):
        super().__init__()
        self.can_close = can_close
        self.setWidget(widget)
        self.setWindowTitle(title)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)

    def closeEvent(self, event):
        if self.can_close and not self.can_close(self.widget()):
            event.ignore()
            return
        widget = self.widget()
        if isinstance(widget, QPlainTextEdit):  # a report: nothing to disconnect
            super().closeEvent(event)
            return
        sheets = ([widget.sheet] if isinstance(widget, WorksheetView)
                  else widget.spec.sheets())
        callback = (widget.model().refresh if isinstance(widget, WorksheetView)
                    else widget.redraw)
        for sheet in sheets:  # stop updating a window that is going away
            sheet.unsubscribe(callback)
        super().closeEvent(event)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.settings = Settings.load()
        self.dirty = False  # unsaved worksheet data
        self._sheet_count = 0
        self._graph_count = 0
        self.mdi = QMdiArea()
        self.setCentralWidget(self.mdi)
        self.setWindowTitle("PlotL")
        self.resize(1200, 800)
        self._build_menus()
        self.statusBar().showMessage("Ready")

    # ---- menus --------------------------------------------------------
    def _action(self, menu, text, slot, shortcut=None) -> QAction:
        action = QAction(text, self, triggered=lambda *_: slot())
        if shortcut:
            action.setShortcut(QKeySequence(shortcut))
        menu.addAction(action)
        return action

    def _build_menus(self):
        bar = self.menuBar()
        file = bar.addMenu("&File")
        self._action(file, "New worksheet", self.new_worksheet, "Ctrl+N")
        self._action(file, "Import data...", self.import_dialog, "Ctrl+O")
        self._action(file, "Save worksheet as CSV...", self.save_csv, "Ctrl+S")
        self._action(file, "Export figure...", self.export_figure, "Ctrl+E")
        file.addSeparator()
        self._action(file, "Exit", self.close, "Ctrl+Q")

        column = bar.addMenu("&Column")
        self.column_actions = [
            self._action(column, "Properties...", self.column_properties, "F4"),
            self._action(column, "Add column", self.add_column),
            self._action(column, "Delete selected columns", self.delete_columns),
            self._action(column, "Sort sheet ascending", lambda: self.sort(True)),
            self._action(column, "Sort sheet descending", lambda: self.sort(False)),
        ]

        data = bar.addMenu("&Data")
        self.data_actions = [
            self._action(data, "Mask selected cells", lambda: self.mask(True), "Ctrl+M"),
            self._action(data, "Unmask selected cells", lambda: self.mask(False), "Ctrl+Shift+M"),
        ]
        self._action(data, "Filter rows...", self.filter_rows)
        self._action(data, "Set number of rows...", self.set_rows)

        plot = bar.addMenu("&Plot")
        for style, text in (("line", "Line"), ("scatter", "Scatter"),
                            ("line+symbol", "Line + symbol"), ("bar", "Bar"), ("area", "Area"),
                            ("histogram", "Histogram"), ("box", "Box"),
                            ("heatmap", "Heatmap"), ("contour", "Contour")):
            self.column_actions.append(
                self._action(plot, text, lambda style=style: self.plot(style)))
        plot.addSeparator()
        self.column_actions += [
            self._action(plot, "Double Y axis", lambda: self.plot("line", "double_y")),
            self._action(plot, "Stacked panels", lambda: self.plot("line", "stacked")),
        ]
        self._action(plot, "Merge all graphs into panels...", self.merge_graphs)
        plot.addSeparator()
        self._action(plot, "Plot properties...", self.plot_properties, "F6")
        self._action(plot, "Save style as template...", self.save_template)
        self._action(plot, "Apply template...", self.apply_template)
        self._action(plot, "Reset zoom", self.reset_zoom, "Ctrl+R")

        analysis = bar.addMenu("&Analysis")
        self._action(analysis, "Curve fit...", self.fit, "Ctrl+F")
        analysis.addSeparator()
        signal_menu = analysis.addMenu("Signal processing")
        statistics_menu = analysis.addMenu("Statistics")
        for name, op in OPERATIONS.items():
            menu = signal_menu if op.group == "signal" else statistics_menu
            self._action(menu, f"{name}...", lambda name=name: self.run_operation(name))
        self._action(file, "Save report...", self.save_report)
        file.insertAction(file.actions()[-4], file.actions()[-1])

        window = bar.addMenu("&Window")
        self._action(window, "Tile", self.mdi.tileSubWindows)
        self._action(window, "Cascade", self.mdi.cascadeSubWindows)

    # ---- windows ------------------------------------------------------
    def sheet_windows(self) -> list[QMdiSubWindow]:
        return [w for w in self.mdi.subWindowList() if isinstance(w.widget(), WorksheetView)]

    def _show(self, window: QMdiSubWindow, width: int, height: int):
        self.mdi.addSubWindow(window)
        window.resize(width, height)
        window.show()
        self.mdi.setActiveSubWindow(window)

    def add_sheet(self, sheet: Worksheet) -> WorksheetView:
        taken = {w.widget().sheet.name for w in self.sheet_windows()}
        base, n = sheet.name, 2
        while sheet.name in taken:
            sheet.name, n = f"{base} ({n})", n + 1
        view = WorksheetView(sheet, self.error, self.data_actions + self.column_actions)
        sheet.subscribe(self._mark_dirty)
        self._show(_SubWindow(view, sheet.name, self._confirm_close_sheet), 620, 520)
        return view

    def add_graph(self, spec: PlotSpec) -> PlotCanvas:
        self._graph_count += 1
        canvas = PlotCanvas(spec)
        for sheet in spec.sheets():
            sheet.subscribe(canvas.redraw)
        self._show(_SubWindow(canvas, f"Graph{self._graph_count}"), 640, 480)
        return canvas

    def _active(self, kind):
        window = self.mdi.activeSubWindow() or self.mdi.currentSubWindow()
        widget = window.widget() if window else None
        return widget if isinstance(widget, kind) else None

    def active_sheet_view(self) -> WorksheetView | None:
        view = self._active(WorksheetView)
        if view is None:
            self.error("Click a worksheet window first")
        return view

    def active_graph(self) -> PlotCanvas | None:
        canvas = self._active(PlotCanvas)
        if canvas is None:
            self.error("Click a graph window first")
        return canvas

    def error(self, message: str):
        self.statusBar().showMessage(message, 8000)
        QMessageBox.warning(self, "PlotL", message)

    def _mark_dirty(self):
        self.dirty = True

    # ---- file ---------------------------------------------------------
    def new_worksheet(self):
        self._sheet_count += 1
        self.add_sheet(Worksheet.blank(f"Sheet{self._sheet_count}"))

    def import_dialog(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Import data", self.settings.last_dir, _FILE_FILTER)
        for path in paths:
            self.import_path(path, ask=True)

    def import_path(self, path, ask=False):
        path = Path(path)
        try:
            if ask and path.suffix.lower() != ".json":
                dialog = ImportDialog(path, self)
                if not dialog.exec():
                    return
                sheet = dialog.sheet
            else:
                sheet = importers.import_file(path)
        except Exception as exc:  # unreadable or malformed file
            self.error(f"Could not import {path.name}: {exc}")
            return
        self.settings.last_dir = str(path.parent)
        self.add_sheet(sheet)
        self.statusBar().showMessage(f"Imported {path.name}: {sheet.n_rows} rows", 8000)

    def _ask_save_path(self, title, name, filters):
        start = str(Path(self.settings.last_dir) / name)
        path, chosen = QFileDialog.getSaveFileName(self, title, start, filters)
        if path:
            self.settings.last_dir = str(Path(path).parent)
        return path, chosen

    def save_csv(self):
        view = self.active_sheet_view()
        if not view:
            return
        path, _ = self._ask_save_path("Save worksheet", view.sheet.name + ".csv", "CSV (*.csv)")
        if not path:
            return
        try:
            importers.to_csv(view.sheet, path)
        except OSError as exc:
            self.error(f"Could not save: {exc}")
            return
        self.dirty = False
        self.statusBar().showMessage(f"Saved {path}", 8000)

    def export_figure(self):
        canvas = self.active_graph()
        if not canvas:
            return
        options = ExportDialog(self.settings, self)
        if not options.exec():
            return
        s = self.settings
        s.export_width_cm, s.export_height_cm = options.width_.value(), options.height_.value()
        s.export_font_size, s.export_dpi = options.font.value(), options.dpi.value()
        path, chosen = self._ask_save_path(
            "Export figure", "figure.png", "PNG (*.png);;SVG (*.svg);;PDF (*.pdf)")
        if not path:
            return
        if not Path(path).suffix:
            path += "." + chosen.split()[0].lower()
        try:
            export.export(canvas.spec, path, width_cm=s.export_width_cm,
                          height_cm=s.export_height_cm, font_size=s.export_font_size,
                          dpi=s.export_dpi, transparent=options.transparent.isChecked())
        except (OSError, ValueError) as exc:
            self.error(f"Could not export: {exc}")
            return
        self.statusBar().showMessage(f"Exported {path}", 8000)

    # ---- column and data ----------------------------------------------
    def column_properties(self):
        view = self.active_sheet_view()
        name = view.current_column() if view else None
        if not name:
            return
        dialog = ColumnDialog(view.sheet.column(name), self)
        while dialog.exec():
            try:
                view.sheet.set_properties(name, **dialog.properties())
            except ValueError as exc:
                self.error(str(exc))
                continue  # reopen with the user's text intact
            if error := view.sheet.column(name).error:
                self.error(f"Formula error: {error}")
                continue
            break

    def add_column(self):
        if view := self.active_sheet_view():
            view.sheet.add_column()

    def delete_columns(self):
        view = self.active_sheet_view()
        names = view.selected_columns() if view else []
        if not names:
            return
        answer = QMessageBox.question(
            self, "Delete columns", f"Delete column(s) {', '.join(names)}? This cannot be undone.")
        if answer == QMessageBox.StandardButton.Yes:
            with view.sheet.batch():
                for name in names:
                    view.sheet.remove_column(name)

    def sort(self, ascending: bool):
        view = self.active_sheet_view()
        if view and (name := view.current_column()):
            view.sheet.sort(name, ascending)

    def mask(self, masked: bool):
        if view := self.active_sheet_view():
            view.sheet.set_mask(view.selected_cells(), masked)

    def filter_rows(self):
        view = self.active_sheet_view()
        if not view:
            return
        text = view.sheet.filter_expr
        while True:
            text, ok = QInputDialog.getText(
                self, "Filter rows",
                "Show and plot only rows where (e.g.  B > 0 and A < 10).\nEmpty = show all.",
                text=text)
            if not ok:
                return
            try:
                view.sheet.set_filter(text)
                return
            except ValueError as exc:
                self.error(str(exc))

    def set_rows(self):
        view = self.active_sheet_view()
        if not view:
            return
        n, ok = QInputDialog.getInt(
            self, "Rows", "Number of rows (extra rows at the end are deleted):",
            view.sheet.n_rows, 0, 10_000_000)
        if ok:
            view.sheet.set_n_rows(n)

    # ---- plot ---------------------------------------------------------
    def plot(self, style: str, layout: str = ""):
        view = self.active_sheet_view()
        if not view:
            return
        # a lone selected cell just marks where the cursor is, not a choice of columns
        selected = view.selected_columns() if len(view.selected_cells()) > 1 else []
        series = series_from_selection(view.sheet, selected, style)
        if not series:
            self.error("Nothing to plot. Select numeric Y columns (a map needs X, Y and Z "
                       "columns, or two or more Y columns).")
            return
        if layout and len(series) < 2:
            self.error("Select at least two Y columns")
            return
        if layout == "stacked":
            spec = stacked(series)
        else:
            spec = PlotSpec.single(double_y(series) if layout == "double_y" else series,
                                   legend=style not in ("box", "heatmap", "contour"),
                                   legend_position="upper center" if layout == "double_y"
                                   else "upper right")
        self.add_graph(spec)

    def graphs(self) -> list[PlotCanvas]:
        return [w.widget() for w in self.mdi.subWindowList() if isinstance(w.widget(), PlotCanvas)]

    def merge_graphs(self):
        graphs = self.graphs()
        if len(graphs) < 2:
            self.error("Open at least two graphs to merge")
            return
        columns, ok = QInputDialog.getInt(self, "Merge graphs", "Panels per row:", 1, 1, 8)
        if ok:
            panels = [p for canvas in graphs for p in canvas.spec.clone().panels]
            self.add_graph(PlotSpec(panels, columns, graphs[0].spec.theme,
                                    graphs[0].spec.font_family))

    def plot_properties(self):
        canvas = self.active_graph()
        if canvas and PlotDialog(canvas.spec, self).exec():
            canvas.redraw()

    def save_template(self):
        canvas = self.active_graph()
        if not canvas:
            return
        name, ok = QInputDialog.getText(self, "Save template", "Template name:")
        if not ok:
            return
        try:
            themes.save_template(canvas.spec, name)
        except (OSError, ValueError) as exc:
            self.error(f"Could not save the template: {exc}")

    def apply_template(self):
        canvas = self.active_graph()
        if not canvas:
            return
        names = themes.list_templates()
        if not names:
            self.error("No templates yet. Use Plot > Save style as template first.")
            return
        name, ok = QInputDialog.getItem(self, "Apply template", "Template:", names, 0, False)
        if not ok:
            return
        try:
            themes.apply_template(canvas.spec, themes.load_template(name))
        except (OSError, ValueError, AttributeError) as exc:
            self.error(f"Could not read the template: {exc}")
            return
        canvas.redraw()

    def reset_zoom(self):
        if canvas := self.active_graph():
            canvas.reset_zoom()

    # ---- analysis -----------------------------------------------------
    def _analyse(self, make_dialog):
        view = self.active_sheet_view()
        if not view:
            return
        selected = view.selected_columns() if len(view.selected_cells()) > 1 else []
        try:
            dialog = make_dialog(view.sheet, selected)
        except ValueError as exc:
            self.error(str(exc))
            return
        if dialog.exec():
            self.show_output(dialog.output)

    def fit(self):
        self._analyse(lambda sheet, selected: FitDialog(sheet, selected, self))

    def run_operation(self, name: str):
        self._analyse(lambda sheet, selected:
                      OperationDialog(OPERATIONS[name], sheet, selected, self))

    def show_output(self, output: Output):
        """Open the result sheet, graph and report of an analysis."""
        if output.sheet is not None:
            self.add_sheet(output.sheet)
            self.dirty = True
        if output.plot is not None:
            self.add_graph(output.plot)
        self.add_report(output.title, output.report)

    def add_report(self, title: str, text: str) -> QPlainTextEdit:
        box = QPlainTextEdit(text)
        box.setReadOnly(True)
        box.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        font = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        box.setFont(font)
        self._show(_SubWindow(box, title), 640, 380)
        return box

    def save_report(self):
        box = self._active(QPlainTextEdit)
        if box is None:
            self.error("Click a report window first")
            return
        path, _ = self._ask_save_path("Save report", "report.txt", "Text (*.txt)")
        if not path:
            return
        try:
            Path(path).write_text(box.toPlainText(), encoding="utf-8")
        except OSError as exc:
            self.error(f"Could not save: {exc}")

    # ---- closing ------------------------------------------------------
    def _confirm(self, message: str) -> bool:
        return QMessageBox.question(self, "PlotL", message) == QMessageBox.StandardButton.Yes

    def _confirm_close_sheet(self, view) -> bool:
        if not self.dirty or self._closing:
            return True
        return self._confirm(f"Close {view.sheet.name}? Data not saved as CSV will be lost.")

    _closing = False

    def closeEvent(self, event):
        if self.dirty and not self._confirm(
                "Quit PlotL? Changes not saved as CSV will be lost."):
            event.ignore()
            return
        self._closing = True
        self.settings.save()
        super().closeEvent(event)
