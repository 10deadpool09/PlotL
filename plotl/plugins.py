"""Plugins: .py files in %APPDATA%\\PlotL\\plugins with a ``register(plotl)`` function.

A plugin is ordinary Python with full access to the computer, so only install
ones you trust.
"""

from __future__ import annotations

import importlib.util
import traceback
from pathlib import Path

from plotl.analysis import fitting, get_xy
from plotl.analysis import operations as ops
from plotl.config import Settings
from plotl.core import formulas


def plugins_dir() -> Path:
    return Settings.path().parent / "plugins"


class PluginAPI:
    def __init__(self):
        self.menu_actions: list[tuple] = []  # (text, callback(api))
        self.loaded: list[str] = []
        self.errors: list[str] = []

    @staticmethod
    def _add(registry: dict, name: str, value):
        if name in registry:
            raise ValueError(f"'{name}' already exists")
        registry[name] = value

    def add_function(self, name, function):
        """A function usable in column formulas and fit formulas."""
        self._add(formulas.FUNCTIONS, name, function)

    def add_fit_model(self, name, expression):
        """A fit model, as a formula in x; other names are parameters."""
        fitting.parameter_names(expression)  # fail now if the formula is invalid
        self._add(fitting.MODELS, name, expression)

    def add_transform(self, name, function):
        """A signal operation: function(x, y) returns the new y."""

        def run(sheet, x, y, x_from, x_to):
            xs, ys, _ = get_xy(sheet, x, y, x_from, x_to)
            x_label, (y_name, unit) = ops._labels(sheet, x, y)
            return ops._result(f"{name} of {y_name}", f"{name} of {y_name}", x_label,
                               [(name, unit, xs, function(xs, ys))], data=(y_name, xs, ys))

        self.add_operation(ops.Operation(name, "signal", "xy", run, same_rows=True))

    def add_operation(self, operation):
        self._add(ops.OPERATIONS, operation.name, operation)

    def add_menu_action(self, text, callback):
        """A Tools menu entry: callback(plotl) gets the scripting interface."""
        self.menu_actions.append((text, callback))


def load(directory: Path | None = None) -> PluginAPI:
    """Load every plugin; a broken one is reported and skipped."""
    api = PluginAPI()
    directory = directory or plugins_dir()
    for path in sorted(directory.glob("*.py")) if directory.is_dir() else []:
        if path.name.startswith("_"):
            continue
        try:
            spec = importlib.util.spec_from_file_location(f"plotl_plugin_{path.stem}", path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            module.register(api)
            api.loaded.append(path.stem)
        except Exception:  # third-party code must never stop the app
            api.errors.append(f"{path.name}:\n{traceback.format_exc(limit=3)}")
    return api
