"""The Origin .opj reader, on files built byte by byte from liborigin's documented layout.

These show the port follows that layout and fails safely on damaged files. They cannot show
that a real Origin file matches: that needs a file written by Origin itself.
"""

from __future__ import annotations

import os
import struct

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from plotl.core import importers, origin_opj  # noqa: E402
from plotl.core.origin_opj import MISSING, OriginError  # noqa: E402


def block(data: bytes) -> bytes:
    """A size field and its newline, then the data and a newline (none when empty)."""
    return struct.pack("<I", len(data)) + b"\n" + (data + b"\n" if data else b"")


def column(name, data, *, data_type=0x6001, size=8, unsigned=False, rows=None, legacy=False):
    header = bytearray(0x73)
    struct.pack_into("<h", header, 0x16, data_type)
    struct.pack_into("<i", header, 0x19, rows if rows is not None else len(data) // size)
    header[0x36 if legacy else 0x3D] = size
    header[0x3F] = 8 if unsigned else 0
    start = 0x57 if legacy else 0x58
    header[start:start + 25] = name.encode("cp1252").ljust(25, b"\0")
    return block(bytes(header)) + block(data) + block(b"")  # header, data, empty mask


def doubles(*values):
    return struct.pack(f"<{len(values)}d", *values)


def project(columns=(), *, first=b"CPYA 4.2673 543 #\n", global_version=9.5):
    header = bytearray(0x40)
    struct.pack_into("<d", header, 0x1B, global_version)
    return first + block(bytes(header)) + block(b"") + b"".join(columns) + block(b"")


def test_reads_worksheets_books_and_sheets():
    data = project([
        column("Book1_A", doubles(1, 2, 3)),
        column("Book1_B", doubles(10, MISSING, 30)),
        column("Book1_Time@2", doubles(7, 8)),
        column("Other_A", doubles(5)),
    ])
    result = origin_opj.parse(data)
    assert result.version == 9.5
    assert [b.name for b in result.books] == ["Book1", "Other"]
    first = result.books[0].sheets()
    assert list(first) == [0, 1]
    assert first[0][0].values.tolist() == [1, 2, 3]
    assert np.isnan(first[0][1].values[1]) and first[0][1].values[2] == 30
    assert (first[1][0].name, first[1][0].values.tolist()) == ("Time", [7, 8])


def test_text_and_text_and_numeric_columns():
    size = 12
    cells = b"".join([bytes([1, 0]) + b"abc".ljust(size - 2, b"\0"),
                      bytes([0, 0]) + struct.pack("<d", 4.5) + b"\0\0"])
    plain = b"x".ljust(12, b"\0") + b"hello".ljust(12, b"\0")  # text needs more than 8 bytes
    result = origin_opj.parse(project([
        column("B_Mixed", cells, data_type=0x0100, size=size),
        column("B_Text", plain, data_type=0x0000, size=12),
    ]))
    mixed, text = result.books[0].columns
    assert mixed.values == ["abc", 4.5] and text.values == ["x", "hello"]


def test_number_sizes_and_unknown_formats():
    ints = struct.pack("<3i", 1, -2, 3)
    ok = origin_opj.parse(project([column("B_I", ints, data_type=0x6801, size=4)]))
    assert ok.books[0].columns[0].values.tolist() == [1, -2, 3]
    with pytest.raises(OriginError, match="unsupported number format"):
        origin_opj.parse(project([column("B_I", ints, data_type=0x1234, size=4)]))


def test_old_file_layout_and_version_numbers():
    old = project([column("Old_A", doubles(1.5), legacy=True)], first=b"CPYA 3.5 1 #\n",
                  global_version=0)
    assert origin_opj.parse(old).books[0].columns[0].values.tolist() == [1.5]
    assert origin_opj.file_version(3, 100) == 350 and origin_opj.file_version(4, 2673) == 704
    assert origin_opj.file_version(9, 9999) == 966 and origin_opj.file_version(4, 120) == 410


def test_matrices_and_functions_are_counted_not_imported():
    result = origin_opj.parse(project([
        column("Matrix1", doubles(1, 2, 3, 4)),
        column("Fn", b"x*2\0", data_type=0x6081, size=4),
        column("Book_A", doubles(1)),
    ]))
    assert (result.skipped_matrices, result.skipped_functions) == (1, 1)
    assert len(result.books) == 1


@pytest.mark.parametrize("content, message", [
    (b"", "ends before"),
    (b"not an origin file\n" + b"\0" * 40, "not an Origin"),
    (b"CPYUA 2.0 1 #\n", "opju"),
    (b"CPYA 4.2673 543 #\n", "middle of a block"),
])
def test_wrong_files(content, message):
    with pytest.raises(OriginError, match=message):
        origin_opj.parse(content)


def test_damaged_files_fail_cleanly():
    good = project([column("B_A", doubles(1, 2, 3)), column("B_B", doubles(4, 5, 6))])
    assert origin_opj.parse(good)
    for cut in range(0, len(good) - 1):  # every possible truncation
        with pytest.raises(OriginError):
            origin_opj.parse(good[:cut])
    huge = bytearray(good)
    huge[len(project()) - 5 - 5:len(project()) - 5 - 1] = struct.pack("<I", 4_000_000_000)
    with pytest.raises(OriginError):
        origin_opj.parse(bytes(huge))
    rng = np.random.default_rng(0)
    for _ in range(300):  # flipped bytes never crash or hang
        broken = bytearray(good)
        for position in rng.integers(0, len(good), 4):
            broken[position] = rng.integers(0, 256)
        try:
            origin_opj.parse(bytes(broken))
        except OriginError:
            pass


def test_import_into_worksheets(tmp_path):
    path = tmp_path / "p.opj"
    path.write_bytes(project([
        column("Run_A", doubles(1, 2)), column("Run_Signal", doubles(3, 4)),
        column("Run_Text", b"x".ljust(12, b"\0") + b"y".ljust(12, b"\0"), data_type=0, size=12),
    ]))
    sheets, notes = importers.import_origin(path)
    (sheet,) = sheets
    assert sheet.name == "Run" and sheet.n_rows == 2
    assert [c.role for c in sheet.columns] == ["X", "Y", "Y"]
    assert [c.long_name for c in sheet.columns] == ["", "Signal", "Text"]
    assert sheet.columns[2].values.tolist() == ["x", "y"] and notes
    with pytest.raises(ValueError):
        importers.import_file(path)  # one sheet cannot hold a whole project


def test_open_in_the_window_and_from_a_script(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication, QMessageBox

    from plotl.api import Api, Workspace
    from plotl.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    monkeypatch.setenv("APPDATA", str(tmp_path))
    errors = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: errors.append(a[2]))
    path = tmp_path / "p.opj"
    path.write_bytes(project([column("One_A", doubles(1)), column("Two_A", doubles(2))]))
    window = MainWindow()
    window.import_path(path)
    assert [w.widget().sheet.name for w in window.sheet_windows()] == ["One", "Two"]
    window.mark_saved()
    (tmp_path / "bad.opj").write_bytes(b"junk")
    window.import_path(tmp_path / "bad.opj")
    assert errors and len(window.sheet_windows()) == 2
    window.close()
    assert [s.name for s in Api(Workspace()).import_origin(path)] == ["One", "Two"]
    del app
