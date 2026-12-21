"""Conversion between cell text and typed column arrays."""

from __future__ import annotations

import re

import numpy as np
import pandas as pd

NUMERIC, TEXT, DATETIME = "numeric", "text", "datetime"
KINDS = (NUMERIC, TEXT, DATETIME)

_DECIMAL_COMMA = re.compile(r"^[+-]?\d+,\d+([eE][+-]?\d+)?$")
_ISO_DATE = re.compile(r"^\d{4}-\d{1,2}-\d{1,2}([ T]\d{1,2}:\d{2}(:\d{2}(\.\d+)?)?)?$")
_DMY_DATE = re.compile(r"^\d{1,2}\.\d{1,2}\.\d{4}( \d{1,2}:\d{2}(:\d{2}(\.\d+)?)?)?$")


def empty(kind: str, n: int) -> np.ndarray:
    if kind == NUMERIC:
        return np.full(n, np.nan)
    if kind == DATETIME:
        return np.full(n, np.datetime64("NaT", "ns"), dtype="datetime64[ns]")
    return np.full(n, "", dtype=object)


def parse(text: str, kind: str):
    """Parse one cell. Raises ValueError if the text does not fit the kind."""
    text = str(text).strip()
    if kind == TEXT:
        return text
    if kind == NUMERIC:
        if not text:
            return np.nan
        if _DECIMAL_COMMA.match(text):
            text = text.replace(",", ".")
        return float(text)
    if not text:
        return np.datetime64("NaT", "ns")
    if _ISO_DATE.match(text):
        stamp = pd.to_datetime(text, format="ISO8601")
    elif _DMY_DATE.match(text):
        stamp = pd.to_datetime(text, dayfirst=True)
    else:
        raise ValueError(f"'{text}' is not a date (use YYYY-MM-DD or DD.MM.YYYY)")
    return np.datetime64(stamp.to_datetime64(), "ns")


def format(value, kind: str) -> str:
    if kind == TEXT:
        return str(value)
    if kind == NUMERIC:
        return "" if np.isnan(value) else f"{value:.12g}"
    if np.isnat(value):
        return ""
    text = str(np.datetime64(value, "ns")).replace("T", " ")
    return text.rstrip("0").rstrip(".").removesuffix(" 00:00:00")


_THOUSANDS = re.compile(r"^[+-]?\d{1,3}(,\d{3}){2,}(\.\d+)?$|^[+-]?\d{1,3},\d{3}\.\d+$")
MISSING_TOKENS = frozenset({"", "-", "--", "?", "n/a", "na", "n.a.", "nan", "null", "none",
                            "missing", "#n/a", "#value!", "#div/0!"})


def _lenient_numeric(texts):
    """Numbers when most cells are numbers; stray text and placeholders become blank."""
    out = empty(NUMERIC, len(texts))
    good = bad = 0
    for i, text in enumerate(texts):
        if text.lower() in MISSING_TOKENS:
            continue
        try:
            out[i] = parse(_THOUSANDS.sub(lambda m: m.group().replace(",", ""), text), NUMERIC)
            good += 1
        except (ValueError, OverflowError):
            bad += 1
    return out if good and good >= bad else None


def infer(texts, lenient: bool = False) -> tuple[str, np.ndarray]:
    """Pick the narrowest kind that holds every cell, and convert.

    With lenient=True a column that is mostly numbers stays numeric: placeholders
    such as n/a or - and stray text cells become blank instead of making it text.
    """
    texts = ["" if t is None else str(t).strip() for t in texts]
    for kind in (NUMERIC, DATETIME):
        if kind == DATETIME and not any(texts):
            continue
        try:
            parsed = [parse(t, kind) for t in texts]
        except (ValueError, OverflowError):
            continue
        out = empty(kind, len(texts))
        out[:] = parsed
        return kind, out
    if lenient and (out := _lenient_numeric(texts)) is not None:
        return NUMERIC, out
    out = empty(TEXT, len(texts))
    out[:] = texts
    return TEXT, out
