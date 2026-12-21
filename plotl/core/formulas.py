"""Safe column formulas: a small expression evaluator over numpy arrays.

Only the syntax handled in ``_eval`` is allowed; there is no ``eval()``, no
attribute access and no indexing.
"""

from __future__ import annotations

import ast
import operator
import re

import numpy as np

from plotl.core import numpy_functions


class FormulaError(ValueError):
    pass


def _diff(a):
    return np.concatenate(([np.nan], np.diff(np.asarray(a, float))))


FUNCTIONS = {
    "sin": np.sin, "cos": np.cos, "tan": np.tan,
    "asin": np.arcsin, "acos": np.arccos, "atan": np.arctan, "atan2": np.arctan2,
    "sinh": np.sinh, "cosh": np.cosh, "tanh": np.tanh,
    "exp": np.exp, "ln": np.log, "log": np.log, "log10": np.log10, "log2": np.log2,
    "sqrt": np.sqrt, "abs": np.abs, "round": np.round,
    "floor": np.floor, "ceil": np.ceil,
    "where": np.where, "isnan": np.isnan,
    "cumsum": np.nancumsum, "diff": _diff,
    "mean": np.nanmean, "median": np.nanmedian, "std": lambda a: np.nanstd(a, ddof=1),
    "min": np.nanmin, "max": np.nanmax, "sum": np.nansum,
}
FUNCTIONS.update({k: v for k, v in numpy_functions.FUNCTIONS.items() if k not in FUNCTIONS})
ROW_FUNCTIONS = numpy_functions.ROW_FUNCTIONS
CONSTANTS = {"pi": np.pi, "e": np.e, "nan": np.nan}

_BINARY = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
    ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod, ast.Pow: operator.pow,
    ast.BitAnd: np.logical_and, ast.BitOr: np.logical_or,
}
_UNARY = {
    ast.USub: operator.neg, ast.UAdd: operator.pos,
    ast.Not: np.logical_not, ast.Invert: np.logical_not,
}
_COMPARE = {
    ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Lt: operator.lt,
    ast.LtE: operator.le, ast.Gt: operator.gt, ast.GtE: operator.ge,
}


def parse(source: str) -> ast.expr:
    # "^" means power, as in spreadsheets; leave quoted strings untouched.
    source = re.sub(r"(\"[^\"]*\"|'[^']*')|\^", lambda m: m.group(1) or "**", source.strip())
    try:
        return ast.parse(source, mode="eval").body
    except (SyntaxError, ValueError) as exc:
        raise FormulaError(f"Syntax error: {getattr(exc, 'msg', exc)}") from None


def names(tree: ast.expr) -> set[str]:
    """Variable names used in the expression (function names excluded)."""
    called = {id(n.func) for n in ast.walk(tree) if isinstance(n, ast.Call)}
    return {n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and id(n) not in called}


def evaluate(tree: ast.expr, variables: dict):
    try:
        with np.errstate(all="ignore"):
            return _eval(tree, variables)
    except FormulaError:
        raise
    except Exception as exc:  # numpy type/shape errors become user messages
        raise FormulaError(str(exc)) from None


def _eval(node, variables):
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float, str)):
        # floats only: huge integer powers would otherwise hang the app
        return node.value if isinstance(node.value, str) else np.float64(node.value)
    if isinstance(node, ast.Name):
        if node.id in variables:
            return variables[node.id]
        if node.id in CONSTANTS:
            return np.float64(CONSTANTS[node.id])
        raise FormulaError(f"Unknown name '{node.id}'")
    if isinstance(node, ast.BinOp) and type(node.op) in _BINARY:
        return _BINARY[type(node.op)](_eval(node.left, variables), _eval(node.right, variables))
    if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY:
        return _UNARY[type(node.op)](_eval(node.operand, variables))
    if isinstance(node, ast.BoolOp):
        combine = np.logical_and if isinstance(node.op, ast.And) else np.logical_or
        result = _eval(node.values[0], variables)
        for value in node.values[1:]:
            result = combine(result, _eval(value, variables))
        return result
    if isinstance(node, ast.Compare) and all(type(op) in _COMPARE for op in node.ops):
        left = _eval(node.left, variables)
        result = np.bool_(True)
        for op, comparator in zip(node.ops, node.comparators):
            right = _eval(comparator, variables)
            result = np.logical_and(result, _COMPARE[type(op)](left, right))
            left = right
        return result
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and not node.keywords:
        arguments = [_eval(a, variables) for a in node.args]
        if node.func.id in ROW_FUNCTIONS:
            rows = variables["i"] if "i" in variables else variables["x"]
            return ROW_FUNCTIONS[node.func.id](len(rows), *arguments)
        if node.func.id not in FUNCTIONS:
            raise FormulaError(f"Unknown function '{node.func.id}'")
        return FUNCTIONS[node.func.id](*arguments)
    raise FormulaError("That syntax is not allowed in a formula")
