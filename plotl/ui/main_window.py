"""Main window: an MDI workspace holding worksheet, graph and report windows."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QDesktopServices, QFontDatabase, QKeySequence
from PySide6.QtWidgets import (
    QDockWidget, QFileDialog, QInputDialog, QMainWindow, QMdiArea, QMdiSubWindow, QMessageBox,
    QPlainTextEdit,
)

from plotl import plugins, project
from plotl.analysis import Output
from plotl.analysis.operations import OPERATIONS
from plotl.api import Api
from plotl.config import Settings
from plotl.core import importers
from plotl.core.worksheet import Worksheet
from plotl.plotting import export, themes
from plotl.plotting.interactive import PlotCanvas
from plotl.plotting.spec import Annotation, PlotSpec, double_y, series_from_selection, stacked
from plotl.ui import appearance
from plotl.ui.analysis_dialogs import FitDialog, OperationDialog
from plotl.ui.batch_dialog import BatchDialog
from plotl.ui.console import Console
from plotl.ui.dialogs import ColumnDialog, ExportDialog, ImportDialog
from plotl.ui.formula_dialog import FormulaDialog
from plotl.ui.plot_dialog import PlotDialog
from plotl.ui.text_dialog import TextDialog
from plotl.ui.worksheet_view import WorksheetView

_FILE_FILTER = ("Data files (*.csv *.txt *.dat *.tsv *.asc *.xlsx *.xlsm *.json *.opj);;"
                "All files (*)")
_PROJECT_FILTER = f"PlotL project (*{project.SUFFIX})"


class _SubWindow(QMdiSubWindow):
    def __init__(self, widget, title, on_closed):
        super().__init__()
        self.on_closed = on_closed
        self.closed = False
        self.setWidget(widget)
        self.setWindowTitle(title)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)

    def closeEvent(self, event):
        self.closed = True
        widget = self.widget()
        if isinstance(widget, WorksheetView):
            widget.sheet.unsubscribe(widget.model().refresh)
        elif isinstance(widget, PlotCanvas):
            for sheet in widget.spec.sheets():
                sheet.unsubscribe(widget.redraw)
        super().closeEvent(event)
        self.on_closed()


class MainWindow(QMainWindow):
    def __init__(self, loaded_plugins: plugins.PluginAPI | None = None):
        super().__init__()
        self.settings = Settings.load()
        if self.settings.dark_mode:
            appearance.set_dark(True)
        self.plugins = loaded_plugins or plugins.PluginAPI()
        self.api = Api(self)
        self.path: Path | None = None  # current project file
        self.embedded = None  # set when editing a figure inside a document
        self._sheet_count = 0
        self._graph_count = 0
        self._restoring = False
        self._pending = False
        self.mdi = QMdiArea()
        self.setCentralWidget(self.mdi)
        self.resize(1200, 800)

        self.console = Console(self.api)
        self.console.ran.connect(self.schedule_commit)
        self.console_dock = QDockWidget("Python console", self)
        self.console_dock.setWidget(self.console)
        self.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, self.console_dock)
        self.console_dock.hide()

        self.history = project.History(project.capture(self.project()))
        self.saved = self.history.current
        self._build_menus()
        self._update_title()
        self.statusBar().showMessage("Ready")

    # ---- document, undo, redo ----------------------------------------
    def _windows(self, kind) -> list:
        return [w for w in self.mdi.subWindowList() if not w.closed and isinstance(w.widget(), kind)]

    def project(self) -> project.Project:
        return project.Project(
            [w.widget().sheet for w in self._windows(WorksheetView)],
            [w.widget().graph for w in self._windows(PlotCanvas)],
            [w.widget().report for w in self._windows(QPlainTextEdit)])

    def schedule_commit(self):
        """Record an undo step once the current action has finished."""
        if not self._restoring and not self._pending:
            self._pending = True
            QTimer.singleShot(0, self.commit)

    def commit(self):
        self._pending = False
        if not self._restoring and self.history.record(
                project.capture(self.project(), self.history.current)):
            self._update_title()

    def undo(self):
        self.commit()  # anything not yet recorded
        if snapshot := self.history.undo():
            self._restore(snapshot)

    def redo(self):
        self.commit()
        if snapshot := self.history.redo():
            self._restore(snapshot)

    def _restore(self, snapshot: project.Snapshot):
        self._restoring = True
        try:
            wanted = {
                WorksheetView: ("sheet", {s for s, shown, _ in snapshot.sheets if shown}),
                PlotCanvas: ("graph", {g for g, _ in snapshot.graphs}),
                QPlainTextEdit: ("report", set(snapshot.reports)),
            }
            for kind, (attribute, keep) in wanted.items():
                for window in self._windows(kind):
                    if getattr(window.widget(), attribute) not in keep:
                        window.close()
            for graph, spec in snapshot.graphs:
                graph.spec.__dict__.update(spec.clone().__dict__)
            for sheet, _, state in snapshot.sheets:
                project.restore_sheet(sheet, state)
            current = self.project()
            for sheet, shown, _ in snapshot.sheets:
                if shown and sheet not in current.sheets:
                    self._open_sheet(sheet)
            for graph, _ in snapshot.graphs:
                if graph not in current.graphs:
                    self._open_graph(graph)
            for report in snapshot.reports:
                if report not in current.reports:
                    self._open_report(report)
            for window in self._windows(PlotCanvas):
                window.widget().redraw()
        finally:
            self._restoring = False
        self._update_title()

    @property
    def dirty(self) -> bool:
        self.commit()
        return not project.same(self.history.current, self.saved)

    def mark_saved(self):
        self.commit()
        self.saved = self.history.current
        self._update_title()

    def _update_title(self):
        name = self.path.name if self.path else "Untitled"
        if self.embedded:
            name = self.embedded.title
        star = "" if project.same(self.history.current, self.saved) else " *"
        self.setWindowTitle(f"{name}{star} - PlotL")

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
        self._action(file, "New project", self.new_project, "Ctrl+Shift+N")
        self._action(file, "Open project...", self.open_dialog, "Ctrl+Shift+O")
        self._action(file, "Save project", self.save_project, "Ctrl+S")
        self._action(file, "Save project as...", self.save_project_as, "Ctrl+Shift+S")
        file.addSeparator()
        self._action(file, "New worksheet", self.new_worksheet, "Ctrl+N")
        self._action(file, "Import data...", self.import_dialog, "Ctrl+O")
        self._action(file, "Save worksheet as CSV...", self.save_csv)
        self._action(file, "Export figure...", self.export_figure, "Ctrl+E")
        self._action(file, "Save report...", self.save_report)
        file.addSeparator()
        self._action(file, "Run script...", self.run_script)
        self._action(file, "Batch processing...", self.batch)
        file.addSeparator()
        self._action(file, "Exit", self.close, "Ctrl+Q")

        edit = bar.addMenu("&Edit")
        self._action(edit, "Undo", self.undo, "Ctrl+Z")
        self._action(edit, "Redo", self.redo, "Ctrl+Y")
        edit.addSeparator()
        self._action(edit, "Copy figure for Word/PowerPoint", self.copy_figure, "Ctrl+Shift+C")

        column = bar.addMenu("&Column")
        self.column_actions = [
            self._action(column, "Properties...", self.column_properties, "F4"),
            self._action(column, "Add column", self.add_column),
            self._action(column, "New formula column...", self.formula_column, "Ctrl+Shift+F"),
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
        self._action(plot, "Add text...", self.add_text, "Ctrl+T")
        self._action(plot, "Save style as template...", self.save_template)
        self._action(plot, "Apply template...", self.apply_template)
        self._action(plot, "Reset zoom", self.reset_zoom, "Ctrl+R")

        analysis = bar.addMenu("&Analysis")
        self._action(analysis, "Curve fit...", self.fit, "Ctrl+F")
        analysis.addSeparator()
        groups = {"signal": analysis.addMenu("Signal processing"),
                  "statistics": analysis.addMenu("Statistics")}
        for name, op in OPERATIONS.items():
            if op.group not in groups:
                groups[op.group] = analysis.addMenu(op.group.title())
            self._action(groups[op.group], f"{name}...",
                         lambda name=name: self.run_operation(name))

        tools = bar.addMenu("&Tools")
        console = self.console_dock.toggleViewAction()
        console.setShortcut(QKeySequence("F12"))
        tools.addAction(console)
        self._action(tools, "Open plugins folder", self.open_plugins_folder)
        if self.plugins.menu_actions:
            tools.addSeparator()
        for text, callback in self.plugins.menu_actions:
            self._action(tools, text, lambda callback=callback: self.run_plugin(callback))

        view_menu = bar.addMenu("&View")
        self.dark_action = QAction("Dark mode", self, checkable=True)
        self.dark_action.setChecked(self.settings.dark_mode)
        self.dark_action.toggled.connect(self.set_dark_mode)
        view_menu.addAction(self.dark_action)

        window = bar.addMenu("&Window")
        self._action(window, "Tile", self.mdi.tileSubWindows)
        self._action(window, "Cascade", self.mdi.cascadeSubWindows)

    # ---- windows ------------------------------------------------------
    def sheet_windows(self) -> list[QMdiSubWindow]:
        return self._windows(WorksheetView)

    def _show(self, window: QMdiSubWindow, width: int, height: int):
        self.mdi.addSubWindow(window)
        window.resize(width, height)
        window.show()
        self.mdi.setActiveSubWindow(window)

    def add_sheet(self, sheet: Worksheet) -> WorksheetView:
        taken = {w.widget().sheet.name for w in self._windows(WorksheetView)}
        base, n = sheet.name, 2
        while sheet.name in taken:
            sheet.name, n = f"{base} ({n})", n + 1
        view = self._open_sheet(sheet)
        self.schedule_commit()
        return view

    def _open_sheet(self, sheet: Worksheet) -> WorksheetView:
        view = WorksheetView(sheet, self.error, self.data_actions + self.column_actions)
        sheet.unsubscribe(self.schedule_commit)  # never subscribe twice
        sheet.subscribe(self.schedule_commit)
        self._show(_SubWindow(view, sheet.name, self.schedule_commit), 620, 520)
        return view

    def add_graph(self, spec: PlotSpec) -> PlotCanvas:
        self._graph_count += 1
        canvas = self._open_graph(project.Graph(f"Graph{self._graph_count}", spec))
        self.schedule_commit()
        return canvas

    def _open_graph(self, graph: project.Graph) -> PlotCanvas:
        canvas = PlotCanvas(graph.spec)
        canvas.graph = graph
        canvas.changed.connect(self.schedule_commit)
        # later, so the graph is not changed from inside its own mouse event
        canvas.edit_requested.connect(
            lambda note, c=canvas: QTimer.singleShot(0, lambda: self.edit_text(c, note)))
        for sheet in graph.spec.sheets():
            sheet.subscribe(canvas.redraw)
        self._show(_SubWindow(canvas, graph.title, self.schedule_commit), 640, 480)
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

    # ---- project files ------------------------------------------------
    def _may_discard(self) -> bool:
        """Offer to save unsaved work. False means: stop what you were doing."""
        if not self.dirty:
            return True
        buttons = QMessageBox.StandardButton
        question = ("Update the figure in the document with your changes?" if self.embedded
                    else "Save the changes to this project first?")
        answer = QMessageBox.question(
            self, "PlotL", question,
            buttons.Save | buttons.Discard | buttons.Cancel, buttons.Save)
        if answer == buttons.Cancel:
            return False
        return self.save_project() if answer == buttons.Save else True

    def _load(self, document: project.Project, path: Path | None):
        """Replace everything in the window; undo starts afresh."""
        self._restoring = True
        try:
            for window in self.mdi.subWindowList():
                window.close()
            for sheet in document.sheets:
                self._open_sheet(sheet)
            for graph in document.graphs:
                self._open_graph(graph)
            for report in document.reports:
                self._open_report(report)
            self.mdi.tileSubWindows()
        finally:
            self._restoring = False
        self.path = path
        numbers = [int(g.title[5:]) for g in document.graphs if g.title[5:].isdigit()]
        self._graph_count = max(numbers, default=0)
        self._sheet_count = len(document.sheets)
        self.history = project.History(project.capture(self.project()))
        self.saved = self.history.current
        self._update_title()

    def open_embedded(self, embedded, document: project.Project):
        """Edit the figure held by an embedded object; Save updates the document."""
        document.sheets = document.all_sheets()  # show the data too
        self._load(document, None)
        self.embedded = embedded
        self._update_title()

    def _refuse_when_embedded(self) -> bool:
        if self.embedded:
            self.error("This window edits a figure in a document. Start PlotL normally "
                       "to work on other projects.")
        return self.embedded is not None

    def new_project(self):
        if not self._refuse_when_embedded() and self._may_discard():
            self._load(project.Project(), None)
            self.new_worksheet()
            self.mark_saved()

    def open_dialog(self):
        if self._refuse_when_embedded():
            return
        path, _ = QFileDialog.getOpenFileName(
            self, "Open project", self.settings.last_dir, _PROJECT_FILTER)
        if path and self._may_discard():
            self.open_project(path)

    def open_project(self, path) -> bool:
        path = Path(path)
        try:
            document = project.load(path)
        except (OSError, ValueError) as exc:
            self.error(f"Could not open {path.name}: {exc}")
            return False
        self._load(document, path)
        self.settings.last_dir = str(path.parent)
        return True

    def save_project(self) -> bool:
        if self.embedded:
            try:
                self.embedded.update(self.project())
            except (OSError, ValueError) as exc:
                self.error(f"Could not update the document: {exc}")
                return False
            self.mark_saved()
            self.statusBar().showMessage("Figure updated in the document", 8000)
            return True
        if self.path is None:
            return self.save_project_as()
        try:
            project.save(self.project(), self.path)
        except (OSError, ValueError) as exc:
            self.error(f"Could not save: {exc}")
            return False
        self.mark_saved()
        self.statusBar().showMessage(f"Saved {self.path}", 8000)
        return True

    def save_project_as(self) -> bool:
        path, _ = self._ask_save_path("Save project", "project" + project.SUFFIX, _PROJECT_FILTER)
        if not path:
            return False
        if not path.lower().endswith(project.SUFFIX):
            path += project.SUFFIX
        if self.embedded:  # a copy on disk; the window stays tied to the document
            try:
                project.save(self.project(), path)
            except (OSError, ValueError) as exc:
                self.error(f"Could not save: {exc}")
                return False
            return True
        previous, self.path = self.path, Path(path)
        if not self.save_project():
            self.path = previous
            return False
        return True

    # ---- OLE ----------------------------------------------------------
    def copy_figure(self):
        canvas = self.active_graph()
        if not canvas:
            return
        try:
            from plotl.ole import objects, registration
            from plotl.ole.figure import Figure
        except ImportError:
            self.error("Copying to Word needs Windows and the comtypes package")
            return
        s = self.settings
        graph = project.Graph(canvas.graph.title, canvas.spec)
        try:
            objects.copy_to_clipboard(Figure(
                project.Project(graphs=[graph]), s.export_width_cm, s.export_height_cm,
                s.export_font_size))
        except (OSError, ValueError) as exc:
            self.error(f"Could not copy the figure: {exc}")
            return
        message = "Figure copied with the data of its worksheets."
        if not registration.is_registered():
            message += " To edit it by double-click, run: python -m plotl --register-ole"
        self.statusBar().showMessage(message, 15000)

    # ---- scripts, plugins, batch --------------------------------------
    def run_script(self, path: str | None = None):
        if not path:
            path, _ = QFileDialog.getOpenFileName(
                self, "Run script", self.settings.last_dir, "Python (*.py)")
        if not path:
            return
        try:
            source = Path(path).read_text(encoding="utf-8-sig")
        except (OSError, UnicodeDecodeError) as exc:
            self.error(f"Could not read the script: {exc}")
            return
        self.console_dock.show()
        self.console.write(f">>> # running {path}")
        self.console.run(source, path, echo=False)

    def run_plugin(self, callback):
        try:
            callback(self.api)
        except Exception as exc:  # third-party code
            self.error(f"Plugin failed: {exc}")
        self.schedule_commit()

    def open_plugins_folder(self):
        folder = plugins.plugins_dir()
        folder.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def batch(self):
        canvas = self._active(PlotCanvas)
        template = canvas.spec if canvas and len(canvas.spec.sheets()) == 1 else None
        dialog = BatchDialog(template, self.settings, _FILE_FILTER, self)
        if dialog.exec():
            self.show_output(dialog.output)

    # ---- data files ---------------------------------------------------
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
        if path.suffix.lower() in importers.ORIGIN_SUFFIXES:
            return self.import_origin(path)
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

    def import_origin(self, path: Path):
        try:
            sheets, notes = importers.import_origin(path)
        except (OSError, ValueError) as exc:
            self.error(f"Could not import {path.name}: {exc}")
            return
        self.settings.last_dir = str(path.parent)
        for sheet in sheets:
            self.add_sheet(sheet)
        self.statusBar().showMessage(f"Imported {len(sheets)} worksheet(s) from {path.name}. "
                                     + " ".join(notes), 30000)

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
        name, number = view.sheet.name + ".csv", 2
        while (Path(self.settings.last_dir) / name).exists():
            name, number = f"{view.sheet.name}_{number}.csv", number + 1
        path, _ = self._ask_save_path("Save worksheet", name, "CSV (*.csv)")
        if not path:
            return
        try:
            importers.to_csv(view.sheet, path)
        except OSError as exc:
            self.error(f"Could not save: {exc}")
            return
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

    def formula_column(self):
        if view := self.active_sheet_view():
            FormulaDialog(view.sheet, self).exec()

    def add_text(self):
        canvas = self.active_graph()
        if not canvas:
            return
        dialog = TextDialog(Annotation("text"), self)
        if dialog.exec() and dialog.note.text:
            canvas.place_text(dialog.note)
            self.statusBar().showMessage("Click in the graph to place the text (Esc cancels)", 10000)

    def edit_text(self, canvas, note):
        dialog = TextDialog(note, self)
        if dialog.exec():
            canvas.update_note(note, dialog.note)

    def set_dark_mode(self, dark: bool):
        self.settings.dark_mode = dark
        appearance.set_dark(dark)
        self.settings.save()

    def add_column(self):
        if view := self.active_sheet_view():
            view.sheet.add_column()

    def delete_columns(self):
        view = self.active_sheet_view()
        names = view.selected_columns() if view else []
        if not names:
            return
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
        return [w.widget() for w in self._windows(PlotCanvas)]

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
            self.schedule_commit()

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
        self.schedule_commit()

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
        if output.plot is not None:
            self.add_graph(output.plot)
        self.add_report(output.title, output.report)

    def add_report(self, title: str, text: str) -> QPlainTextEdit:
        box = self._open_report(project.Report(title, text))
        self.schedule_commit()
        return box

    def _open_report(self, report: project.Report) -> QPlainTextEdit:
        box = QPlainTextEdit(report.text)
        box.report = report
        box.setReadOnly(True)
        box.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        box.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self._show(_SubWindow(box, report.title, self.schedule_commit), 640, 380)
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
    def closeEvent(self, event):
        if not self._may_discard():
            event.ignore()
            return
        self.settings.save()
        super().closeEvent(event)
        if self.embedded:
            self.embedded.closed()
