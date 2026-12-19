"""Conversion between cell text and typed column arrays."""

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


def infer(texts) -> tuple[str, np.ndarray]:
    """Pick the narrowest kind that holds every cell, and convert."""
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
    out = empty(TEXT, len(texts))
    out[:] = texts
    return TEXT, out
