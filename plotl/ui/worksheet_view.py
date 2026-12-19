"""Spreadsheet grid for one Worksheet."""

from PySide6.QtCore import QAbstractTableModel, QItemSelectionModel, QModelIndex, Qt
from PySide6.QtGui import QAction, QColor, QGuiApplication, QKeySequence
from PySide6.QtWidgets import QAbstractItemView, QMenu, QTableView

from plotl.core import values
from plotl.core.worksheet import Worksheet

_MASKED = QColor("#f4b6b6")
_CALCULATED = QColor("#eef4ff")


class WorksheetModel(QAbstractTableModel):
    def __init__(self, sheet: Worksheet, on_error, parent=None):
        super().__init__(parent)
        self.sheet = sheet
        self.on_error = on_error
        self.rows = sheet.visible_rows()
        self._shape = self._current_shape()
        sheet.subscribe(self.refresh)

    def _current_shape(self):
        return (len(self.rows), tuple(c.name for c in self.sheet.columns))

    def refresh(self):
        self.rows = self.sheet.visible_rows()
        shape = self._current_shape()
        if shape != self._shape:
            self.beginResetModel()
            self._shape = shape
            self.endResetModel()
        elif shape[0] and shape[1]:
            # keeps the selection and scroll position
            self.dataChanged.emit(self.index(0, 0), self.index(shape[0] - 1, len(shape[1]) - 1))
            self.headerDataChanged.emit(Qt.Orientation.Horizontal, 0, len(shape[1]) - 1)
            self.headerDataChanged.emit(Qt.Orientation.Vertical, 0, shape[0] - 1)

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.sheet.columns)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        col = self.sheet.columns[index.column()]
        row = self.rows[index.row()]
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.EditRole):
            return col.text(row)
        if role == Qt.ItemDataRole.BackgroundRole:
            return _MASKED if col.mask[row] else _CALCULATED if col.formula else None
        if role == Qt.ItemDataRole.TextAlignmentRole and col.kind == values.NUMERIC:
            return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        return None

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Vertical:
            if role == Qt.ItemDataRole.DisplayRole and section < len(self.rows):
                return str(self.rows[section] + 1)
            return None
        if section >= len(self.sheet.columns):
            return None
        col = self.sheet.columns[section]
        if role == Qt.ItemDataRole.DisplayRole:
            title = f"{col.name}({col.role})" if col.role else col.name
            lines = [title, col.long_name, col.unit]
            if col.formula:
                lines.append(f"= {col.formula}")
            return "\n".join(lines)
        if role == Qt.ItemDataRole.ToolTipRole:
            return col.error or f"{col.kind} column"
        if role == Qt.ItemDataRole.ForegroundRole and col.error:
            return QColor("#c00000")
        return None

    def flags(self, index):
        flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        if not self.sheet.columns[index.column()].formula:
            flags |= Qt.ItemFlag.ItemIsEditable
        return flags

    def setData(self, index, value, role=Qt.ItemDataRole.EditRole):
        if role != Qt.ItemDataRole.EditRole:
            return False
        col = self.sheet.columns[index.column()]
        row = self.rows[index.row()]
        if str(value) == col.text(row):
            return False
        try:
            self.sheet.set_cell(row, col.name, str(value))
        except ValueError as exc:
            self.on_error(str(exc))
            return False
        return True


class WorksheetView(QTableView):
    def __init__(self, sheet: Worksheet, on_error, context_actions=(), parent=None):
        super().__init__(parent)
        self.sheet = sheet
        self.on_error = on_error
        self.context_actions = list(context_actions)
        self.setModel(WorksheetModel(sheet, on_error, self))
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.horizontalHeader().setDefaultSectionSize(110)
        self.verticalHeader().setDefaultSectionSize(22)
        self.horizontalHeader().setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.horizontalHeader().customContextMenuRequested.connect(self._header_menu)
        for text, key, slot in (
            ("Copy", QKeySequence.StandardKey.Copy, self.copy),
            ("Paste", QKeySequence.StandardKey.Paste, self.paste),
            ("Clear", QKeySequence.StandardKey.Delete, self.clear_cells),
        ):
            action = QAction(text, self, triggered=slot)
            action.setShortcut(key)
            action.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)
            self.addAction(action)

    # ---- selection ----------------------------------------------------
    def selected_cells(self) -> list[tuple[int, str]]:
        """(worksheet row, column name) for every selected cell."""
        model = self.model()
        return [(int(model.rows[i.row()]), self.sheet.columns[i.column()].name)
                for i in self.selectionModel().selectedIndexes()]

    def selected_columns(self) -> list[str]:
        chosen = {name for _, name in self.selected_cells()}
        return [c.name for c in self.sheet.columns if c.name in chosen]

    def current_column(self) -> str | None:
        index = self.currentIndex()
        if index.isValid():
            return self.sheet.columns[index.column()].name
        selected = self.selected_columns()
        return selected[0] if selected else None

    # ---- clipboard ----------------------------------------------------
    def copy(self):
        cells = self.selectionModel().selectedIndexes()
        if not cells:
            return
        rows = sorted({i.row() for i in cells})
        cols = sorted({i.column() for i in cells})
        chosen = {(i.row(), i.column()) for i in cells}
        model = self.model()
        text = "\n".join(
            "\t".join(model.data(model.index(r, c)) if (r, c) in chosen else "" for c in cols)
            for r in rows)
        QGuiApplication.clipboard().setText(text)

    def paste(self):
        """Paste tab-separated text at the current cell, growing the sheet."""
        text = QGuiApplication.clipboard().text()
        if not text:
            return
        block = [line.split("\t") for line in text.rstrip("\r\n").splitlines()]
        sheet, model = self.sheet, self.model()
        start = self.currentIndex()
        top, left = (start.row(), start.column()) if start.isValid() else (0, 0)
        failed = 0
        with sheet.batch():
            targets = [int(r) for r in model.rows[top : top + len(block)]]
            extra = len(block) - len(targets)
            if extra:
                targets += range(sheet.n_rows, sheet.n_rows + extra)
                sheet.set_n_rows(sheet.n_rows + extra)
            while len(sheet.columns) < left + max(map(len, block)):
                sheet.add_column()
            for row, line in zip(targets, block):
                for col, cell in zip(sheet.columns[left:], line):
                    try:
                        sheet.set_cell(row, col.name, cell)
                    except ValueError:
                        failed += 1
        if failed:
            self.on_error(f"{failed} cell(s) were not pasted (calculated column or wrong type)")

    def clear_cells(self):
        with self.sheet.batch():
            for row, name in self.selected_cells():
                if not self.sheet.column(name).formula:
                    self.sheet.set_cell(row, name, "")

    # ---- menus --------------------------------------------------------
    def contextMenuEvent(self, event):
        menu = QMenu(self)
        menu.addActions(self.actions())
        menu.addSeparator()
        menu.addActions(self.context_actions)
        menu.exec(event.globalPos())

    def _header_menu(self, pos):
        header = self.horizontalHeader()
        column = header.logicalIndexAt(pos)
        if column < 0:
            return
        if column not in {i.column() for i in self.selectionModel().selectedIndexes()}:
            self.selectColumn(column)
        self.selectionModel().setCurrentIndex(
            self.model().index(0, column), QItemSelectionModel.SelectionFlag.NoUpdate)
        menu = QMenu(self)
        menu.addActions(self.context_actions)
        menu.exec(header.mapToGlobal(pos))
