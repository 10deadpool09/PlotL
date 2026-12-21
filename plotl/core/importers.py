"""Import CSV / TXT / Excel / JSON into a Worksheet, with format detection."""

from __future__ import annotations

import csv
import io
import json
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from plotl.core import origin_opj, values
from plotl.core.worksheet import Worksheet, short_name

EXCEL_SUFFIXES = {".xlsx", ".xlsm"}
ORIGIN_SUFFIXES = {".opj", ".opju"}
DELIMITERS = ("\t", ";", ",", "|", " ")  # " " means any run of whitespace


@dataclass
class ImportOptions:
    delimiter: str | None = None  # None = detect
    decimal: str | None = None  # "." or ",", None = detect
    skip_lines: int | None = None  # junk lines before the table
    header_rows: int | None = None  # 0, 1 (names) or 2 (names, units)
    sheet: str | None = None  # Excel sheet name


def read_text(path: Path) -> str:
    raw = path.read_bytes()
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace")


def split_line(line: str, delimiter: str) -> list[str]:
    if delimiter == " ":
        return line.split()
    return next(csv.reader([line], delimiter=delimiter), [])


def detect_delimiter(lines: list[str]) -> str:
    """The delimiter giving the most consistent field count over the last lines."""
    sample = [ln for ln in lines if ln.strip()][-50:]
    best, best_score = ",", 0.0
    for delim in DELIMITERS:
        counts = Counter(len(split_line(ln, delim)) for ln in sample)
        if not counts:
            break
        fields, hits = counts.most_common(1)[0]
        score = hits / len(sample)
        # earlier delimiters win ties, so "1,5;2,5" is read with ";" not ","
        if fields > 1 and score > best_score:
            best, best_score = delim, score
    return best


def detect_decimal(rows: list[list[str]], delimiter: str) -> str:
    if delimiter == ",":
        return "."
    cells = [c.strip() for row in rows[-50:] for c in row]
    commas = sum(bool(re.fullmatch(r"[+-]?\d+,\d+([eE][+-]?\d+)?", c)) for c in cells)
    points = sum(bool(re.fullmatch(r"[+-]?\d*\.\d+([eE][+-]?\d+)?", c)) for c in cells)
    return "," if commas > points else "."


def _is_data(cell: str) -> bool:
    for kind in (values.NUMERIC, values.DATETIME):
        try:
            values.parse(cell, kind)
            return bool(cell.strip())
        except (ValueError, OverflowError):
            pass
    return False


def detect_header_rows(rows: list[list[str]]) -> int:
    for index, row in enumerate(rows[:10]):
        if any(_is_data(c) for c in row):
            return min(index, 2)
    return 1 if len(rows) > 1 else 0  # all-text table


_NAME_UNIT = re.compile(r"^(.*?)\s*[\(\[]([^\(\)\[\]]*)[\)\]]$")


def build_sheet(name: str, rows: list[list[str]], header_rows: int) -> Worksheet:
    """Turn a table of strings into a typed worksheet."""
    width = max((len(r) for r in rows), default=0)
    rows = [r + [""] * (width - len(r)) for r in rows]
    header, body = rows[:header_rows], rows[header_rows:]
    sheet = Worksheet(name, len(body))
    with sheet.batch():
        for index in range(width):
            long_name = header[0][index].strip() if header else ""
            unit = header[1][index].strip() if len(header) > 1 else ""
            if not unit and (match := _NAME_UNIT.match(long_name)):
                long_name, unit = match.group(1), match.group(2)
            kind, data = values.infer([r[index] for r in body], lenient=True)
            sheet.add_column(data, kind, "X" if index == 0 else "Y", long_name, unit)
    return sheet


def parse_text_table(text: str, options: ImportOptions | None = None):
    """Split delimited text. Returns (rows, resolved options)."""
    opt = options or ImportOptions()
    lines = text.splitlines()
    delimiter = opt.delimiter or detect_delimiter(lines)
    split = [split_line(ln, delimiter) for ln in lines]

    skip = opt.skip_lines
    if skip is None:  # skip leading lines that do not look like the table
        widths = Counter(len(r) for r in split[-50:] if r)
        width = widths.most_common(1)[0][0] if widths else 0
        skip = next((i for i, r in enumerate(split) if len(r) == width), 0)
    rows = [r for r in split[skip:] if any(c.strip() for c in r)]

    header = opt.header_rows if opt.header_rows is not None else detect_header_rows(rows)
    decimal = opt.decimal or detect_decimal(rows, delimiter)
    if decimal == ",":
        number = re.compile(r"[+-]?\d*,?\d+([eE][+-]?\d+)?")
        rows = rows[:header] + [
            [c.strip().replace(",", ".") if number.fullmatch(c.strip()) else c for c in r]
            for r in rows[header:]
        ]
    return rows, ImportOptions(delimiter, decimal, skip, header, opt.sheet)


def excel_sheet_names(path) -> list[str]:
    with pd.ExcelFile(path) as book:
        return [str(n) for n in book.sheet_names]


def _excel_rows(path: Path, options: ImportOptions):
    frame = pd.read_excel(path, sheet_name=options.sheet or 0, header=None, dtype=object)

    def cell(value) -> str:
        if pd.isna(value):
            return ""
        if hasattr(value, "year"):  # date or datetime
            return value.isoformat()
        return str(value)

    rows = [[cell(v) for v in row] for row in frame.itertuples(index=False)]
    rows = [r for r in rows[options.skip_lines or 0:] if any(r)]
    header = options.header_rows
    return rows, detect_header_rows(rows) if header is None else header


def _json_sheet(path: Path) -> Worksheet:
    """Accepts a list of records, a list of rows, or a dict of columns."""
    data = json.loads(read_text(path))
    if isinstance(data, dict) and isinstance(data.get("data"), list):
        data = data["data"]
    try:
        if isinstance(data, list) and data and isinstance(data[0], dict):
            frame = pd.json_normalize(data)
        else:
            frame = pd.DataFrame(data)
    except (ValueError, TypeError) as exc:
        raise ValueError(f"JSON is not a table: {exc}") from None
    unnamed = all(isinstance(c, int) for c in frame.columns)
    header = [] if unnamed else [[str(c) for c in frame.columns]]
    body = [["" if pd.api.types.is_scalar(v) and pd.isna(v) else str(v) for v in row]
            for row in frame.astype(object).itertuples(index=False)]
    return build_sheet(path.stem, header + body, len(header))


def import_file(path, options: ImportOptions | None = None) -> Worksheet:
    path = Path(path)
    options = options or ImportOptions()
    suffix = path.suffix.lower()
    if suffix in ORIGIN_SUFFIXES:
        raise ValueError("An Origin project holds several worksheets: use import_origin")
    if suffix == ".json":
        return _json_sheet(path)
    if suffix in EXCEL_SUFFIXES:
        rows, header = _excel_rows(path, options)
    else:
        rows, used = parse_text_table(read_text(path), options)
        header = used.header_rows
    if not rows:
        raise ValueError("No data found in the file")
    return build_sheet(path.stem, rows, header)


def import_origin(path) -> tuple[list[Worksheet], list[str]]:
    """Every worksheet of an Origin .opj project, and notes about what was left out."""
    project = origin_opj.read(path)
    sheets = []
    for book in project.books:
        pages = book.sheets()
        for number, columns in pages.items():
            name = book.name if len(pages) == 1 else f"{book.name} sheet {number + 1}"
            sheet = Worksheet(name, max((len(c.values) for c in columns), default=0))
            with sheet.batch():
                for index, column in enumerate(columns):
                    sheet.add_column(*_origin_column(column.values),
                                     "X" if index == 0 else "Y",
                                     "" if column.name == short_name(index) else column.name)
            sheets.append(sheet)
    if not sheets:
        raise ValueError("The project contains no worksheets with data")
    notes = ["Origin's X/Y column roles were not read: the first column is X, the others Y."]
    if project.skipped_matrices:
        notes.append(f"{project.skipped_matrices} matrix sheet(s) were skipped.")
    if project.skipped_functions:
        notes.append(f"{project.skipped_functions} function(s) were skipped.")
    notes.append("Dates and times come in as Origin's numbers, not as dates. "
                 "Graphs and notes are not imported.")
    return sheets, notes


def _origin_column(data):
    """(values, kind) for one Origin column: numbers, or text when any cell is text."""
    if isinstance(data, np.ndarray) or not any(isinstance(v, str) for v in data):
        return np.asarray(data, float), values.NUMERIC
    return [v if isinstance(v, str) else values.format(v, values.NUMERIC) for v in data], values.TEXT


def to_csv(sheet: Worksheet, path) -> None:
    """Write a names row, a units row, then the data (import_file reads it back)."""
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow([c.long_name or c.name for c in sheet.columns])
    writer.writerow([c.unit for c in sheet.columns])
    for row in range(sheet.n_rows):
        writer.writerow([c.text(row) for c in sheet.columns])
    Path(path).write_text(out.getvalue(), encoding="utf-8-sig")
