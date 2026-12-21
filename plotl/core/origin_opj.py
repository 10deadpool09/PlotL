"""Reader for the worksheet data in Origin .opj project files.

This is a Python port of parts of liborigin, so it is a derivative work and carries
liborigin's licence: the GNU General Public License, version 2 or (at your option) any
later version. liborigin is copyright Knut Franke, Miquel Garriga, Stefan Gerlach,
Alex Kargovsky, Russell Standish and Ion Vasilief. The original functions are kept for
reference in third_party/liborigin/liborigin_reference.cpp (see UPSTREAM.txt there); each
function below names the one it comes from.

What is read: every worksheet column (name and values), grouped into books and sheets.
What is not read yet: graphs, notes, matrices, functions, and the column roles, long names
and comments, which Origin stores in the window, layer and curve sections that follow the
data. To add them, port more of OriginAnyParser.cpp (readWindowElement and what it calls).

The file is a sequence of blocks: a 4-byte little-endian size, a newline, ``size`` bytes of
data, a newline. A size of 0 ends a list.
"""

from __future__ import annotations

import re
import struct
from dataclasses import dataclass, field

import numpy as np

MISSING = -1.23456789e-300  # Origin's "no value" (_ONAN in OriginObj.h)
ENCODING = "cp1252"  # Origin writes names and text in the Windows code page


class OriginError(ValueError):
    """The file is not an .opj project this reader understands."""


@dataclass
class Column:
    name: str  # the column's short name in Origin, e.g. "A" or "Time"
    sheet: int = 0  # 0-based sheet of the book
    values: list | np.ndarray = field(default_factory=list)  # floats, or floats and strings
    declared_rows: int = 0


@dataclass
class Book:
    name: str
    columns: list[Column] = field(default_factory=list)

    def sheets(self) -> dict[int, list[Column]]:
        found: dict[int, list[Column]] = {}
        for column in self.columns:
            found.setdefault(column.sheet, []).append(column)
        return dict(sorted(found.items()))


@dataclass
class Project:
    version: float  # e.g. 9.5
    books: list[Book] = field(default_factory=list)
    skipped_matrices: int = 0
    skipped_functions: int = 0


# ---- OriginFile::OriginFile: build number -> file version -------------------
_BUILDS = (  # (build below which it applies, file version)
    (2624, 600), (2628, 601), (2635, 604), (2656, 610), (2659, 700), (2664, 701),
    (2672, 702), (2673, 703), (2766, 704), (2878, 750), (2881, 800), (2892, 801),
    (2944, 810), (2947, 850), (2962, 851), (2980, 860), (3025, 900), (3078, 910),
    (3117, 920), (3169, 930), (3172, 931), (3225, 940), (3228, 941), (3269, 950),
    (3296, 955), (3331, 960), (3360, 965),
)


def file_version(major: int, build: int) -> int:
    if major == 3:
        return 350 if build < 830 else 410
    if 110 <= build <= 141:
        return 410
    if build <= 210:
        return 500
    for below, version in _BUILDS:
        if build < below:
            return version
    return 966  # 2019b.1 or newer


class _Reader:
    """Sequential access to the blocks of a file held in memory."""

    def __init__(self, data: bytes):
        self.data = data
        self.pos = 0

    def line(self) -> bytes:
        """Everything up to and including the next newline (std::getline)."""
        end = self.data.find(b"\n", self.pos)
        if end < 0:
            raise OriginError("The file ends before its header is complete")
        line, self.pos = self.data[self.pos:end], end + 1
        return line

    def size(self) -> int:
        """OriginAnyParser::readObjectSize."""
        if self.pos + 5 > len(self.data):
            raise OriginError("The file ends in the middle of a block")
        (size,) = struct.unpack_from("<I", self.data, self.pos)
        if self.data[self.pos + 4] != 0x0A:
            raise OriginError(f"Unexpected data at byte {self.pos + 4}: not an .opj block")
        self.pos += 5
        return size

    def blob(self, size: int) -> bytes:
        """OriginAnyParser::readObjectAsString: ``size`` bytes plus a newline."""
        if size == 0:
            return b""
        if self.pos + size + 1 > len(self.data):  # also stops absurd sizes early
            raise OriginError("A block is larger than the rest of the file")
        blob = self.data[self.pos:self.pos + size]
        if self.data[self.pos + size] != 0x0A:
            raise OriginError(f"Unexpected data at byte {self.pos + size}: not an .opj block")
        self.pos += size + 1
        return blob


def _text(raw: bytes) -> str:
    """A C string: up to the first NUL byte."""
    return raw.split(b"\0", 1)[0].decode(ENCODING, errors="replace")


# ---- OriginAnyParser::readFileVersion / readGlobalHeader ---------------------
def _read_version(reader: _Reader) -> tuple[int, int, int]:
    first = reader.line()
    if first.startswith(b"CPYUA"):
        raise OriginError("This is a newer .opju project, which is not supported. "
                          "Export its worksheets to CSV or Excel in Origin.")
    if not first.startswith(b"CPYA"):
        raise OriginError("This is not an Origin .opj project file")
    try:
        major = int(chr(first[5]))
        build = int(re.match(rb"\d+", first[7:]).group())
    except (IndexError, ValueError, AttributeError):
        raise OriginError("The version line of this file is damaged") from None
    return major, build, file_version(major, build)


def _read_global_header(reader: _Reader, version: int) -> int:
    size = reader.size()
    header = reader.blob(size)
    if size > 0x1B + 8:
        (declared,) = struct.unpack_from("<d", header, 0x1B)
        if not np.isfinite(declared):
            raise OriginError("The global header is damaged")
        version = int(declared * 100) if declared > 8.5 else 10 * int(declared * 10)
    if reader.size() != 0:
        raise OriginError("The global header is not followed by the expected end mark")
    return version


# ---- OriginAnyParser::getColumnInfoAndData ---------------------------------
_NUMERIC = {  # data_type -> (struct code, byte size); as in getMatrixValues
    0x6001: ("d", 8), 0x6003: ("f", 4), 0x6801: ("i", 4), 0x6803: ("h", 2), 0x6821: ("b", 1),
}


def _numbers(data: bytes, rows: int, size: int, data_type: int, unsigned: bool) -> np.ndarray:
    if size == 8:  # liborigin reads every 8-byte column as double
        values = np.frombuffer(data, "<f8", rows)
    else:
        # liborigin reads doubles whatever the size says; this refuses what it cannot be
        # sure of instead of returning wrong numbers
        code, expected = _NUMERIC.get(data_type, ("", 0))
        if expected != size:
            raise OriginError(f"A column has an unsupported number format "
                              f"(type 0x{data_type & 0xFFFF:04X}, {size} bytes)")
        values = np.frombuffer(data, ("<" + (code.upper() if unsigned else code)), rows)
    values = values.astype(float)
    values[values == MISSING] = np.nan
    return values


def _mixed(data: bytes, rows: int, size: int) -> list:
    """Text & Numeric column: per cell a marker byte, then a number or text."""
    out = []
    for i in range(rows):
        cell = data[i * size:(i + 1) * size]
        if cell[0] != 1:
            (value,) = struct.unpack_from("<d", cell, 2)
            out.append(np.nan if value == MISSING else value)
        else:
            text = cell[2:]
            out.append("" if b"\x0e" in text else _text(text))  # liborigin's garbage test
    return out


def _texts(data: bytes, rows: int, size: int) -> list:
    out = []
    for i in range(rows):
        text = data[i * size:(i + 1) * size]
        out.append("" if b"\x0e" in text else _text(text))
    return out


def _read_column(header: bytes, data: bytes, version: int, project: Project) -> None:
    if len(header) < 0x58 + 25:
        raise OriginError("A column header is too short")
    (data_type,) = struct.unpack_from("<h", header, 0x16)
    unsigned = header[0x3F] == 8
    size = header[0x36] if version == 350 else header[0x3D]
    if size == 0:  # liborigin: "strange valuesize"
        size = 8
    name = _text(header[0x57:0x57 + 25] if version == 350 else header[0x58:0x58 + 25])
    total_rows, = struct.unpack_from("<i", header, 0x19)

    split = name.rfind("_")
    book_name, column_name = (name[:split], name[split + 1:]) if split >= 0 else (name, "")
    if not column_name:  # a matrix or a function: not worksheet data
        if data_type == 0x6081:
            project.skipped_functions += 1
        elif "@" not in book_name:
            project.skipped_matrices += 1
        return

    book = next((b for b in project.books if b.name == book_name), None)
    if book is None:
        book = Book(book_name)
        project.books.append(book)
    sheet = 0
    if "@" in column_name:  # "A@2" is column A of sheet 2
        base, _, number = column_name.rpartition("@")
        if number.isdigit() and int(number) >= 1:
            column_name, sheet = base, int(number) - 1

    rows = len(data) // size
    if size <= 8:
        values = _numbers(data, rows, size, data_type, unsigned)
    elif data_type & 0x100:
        values = _mixed(data, rows, size)
    else:
        values = _texts(data, rows, size)
    book.columns.append(Column(column_name, sheet, values, total_rows))


# ---- OriginAnyParser::parse and readDataSetElement ---------------------------
def parse(content: bytes) -> Project:
    try:
        return _parse(content)
    except (struct.error, IndexError, ValueError) as exc:  # damaged data that slipped through
        if isinstance(exc, OriginError):
            raise
        raise OriginError(f"The file is damaged ({exc})") from None


def _parse(content: bytes) -> Project:
    reader = _Reader(content)
    major, build, version = _read_version(reader)
    version = _read_global_header(reader, version)
    project = Project(version / 100)
    while True:  # readDataSetElement, until a header of size 0
        header_size = reader.size()
        if header_size == 0:
            break
        header = reader.blob(header_size)
        data = reader.blob(reader.size())
        reader.blob(reader.size())  # the mask of hidden cells; liborigin does not use it
        _read_column(header, data, version, project)
    return project


def read(path) -> Project:
    with open(path, "rb") as handle:
        return parse(handle.read())
