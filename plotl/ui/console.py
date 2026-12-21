"""Python console running inside the app."""

from __future__ import annotations

import codeop
import contextlib
import io
import traceback

import numpy as np
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFontDatabase, QTextCursor
from PySide6.QtWidgets import QPlainTextEdit, QSplitter

_BANNER = """Python console. Enter runs, Shift+Enter adds a line, Up/Down recall history.
plotl.sheet() is the first worksheet; try help(plotl) for the functions.
Everything a command changes can be undone with Ctrl+Z.
"""


class _Input(QPlainTextEdit):
    submitted = Signal(str)

    def __init__(self):
        super().__init__()
        self.history: list[str] = []
        self.position = 0

    def keyPressEvent(self, event):
        key, modifiers = event.key(), event.modifiers()
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            text = self.toPlainText()
            run = modifiers & Qt.KeyboardModifier.ControlModifier or (
                not modifiers & Qt.KeyboardModifier.ShiftModifier and self.is_complete(text))
            if run:
                if text.strip():
                    self.history.append(text)
                    self.position = len(self.history)
                    self.clear()
                    self.submitted.emit(text)
                return
        single_line = self.blockCount() == 1
        if key == Qt.Key.Key_Up and single_line and self.position > 0:
            self.position -= 1
            self.setPlainText(self.history[self.position])
            self.moveCursor(QTextCursor.MoveOperation.End)
            return
        if key == Qt.Key.Key_Down and single_line and self.position < len(self.history):
            self.position += 1
            self.setPlainText("" if self.position == len(self.history)
                              else self.history[self.position])
            self.moveCursor(QTextCursor.MoveOperation.End)
            return
        super().keyPressEvent(event)

    @staticmethod
    def is_complete(source: str) -> bool:
        last = source.split("\n")[-1]
        if "\n" in source and last[:1].isspace() and last.strip():
            return False  # still inside an indented block; a blank line ends it
        try:
            return codeop.compile_command(source, "<console>", "exec") is not None
        except (SyntaxError, ValueError, OverflowError):
            return True  # run it so the error is shown


class Console(QSplitter):
    ran = Signal()

    def __init__(self, api, parent=None):
        super().__init__(Qt.Orientation.Vertical, parent)
        self.namespace = {"plotl": api, "np": np, "__name__": "__console__"}
        font = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        self.output = QPlainTextEdit(readOnly=True)
        self.input = _Input()
        for widget in (self.output, self.input):
            widget.setFont(font)
            self.addWidget(widget)
        self.setSizes([180, 60])
        self.output.setPlainText(_BANNER)
        self.input.submitted.connect(self.run)

    def write(self, text: str):
        if text:
            self.output.appendPlainText(text.rstrip("\n"))

    def run(self, source: str, filename: str = "<console>", echo: bool = True) -> bool:
        """Execute code; returns False if it raised."""
        if echo:
            self.write(">>> " + source.replace("\n", "\n... "))
        buffer, ok = io.StringIO(), True
        with contextlib.redirect_stdout(buffer), contextlib.redirect_stderr(buffer):
            try:
                try:  # a single expression shows its value
                    code = compile(source, filename, "eval")
                except SyntaxError:
                    exec(compile(source, filename, "exec"), self.namespace)
                else:
                    value = eval(code, self.namespace)
                    if value is not None:
                        print(repr(value))
            except BaseException:  # also SystemExit: a script must not close the app
                ok = False
                traceback.print_exc()
        self.write(buffer.getvalue())
        self.ran.emit()
        return ok
