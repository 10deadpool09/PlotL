from __future__ import annotations

import numpy as np
import pytest

from plotl.core import importers, values
from plotl.core.formulas import FormulaError
from plotl.core.worksheet import Worksheet, short_name


@pytest.fixture
def sheet():
    s = Worksheet("s")
    s.add_column([3.0, 1.0, 2.0, np.nan], role="X")
    s.add_column([30.0, 10.0, 20.0, 40.0])
    return s


def test_short_names_and_no_reuse(sheet):
    assert [short_name(i) for i in (0, 25, 26, 27)] == ["A", "Z", "AA", "AB"]
    sheet.remove_column("B")
    assert sheet.add_column().name == "C"


def test_formula_recalculates_in_dependency_order(sheet):
    c, d = sheet.add_column(), sheet.add_column()
    sheet.set_properties(c.name, formula="D + 1")
    sheet.set_properties(d.name, formula="B^2")
    assert c.values[0] == 901
    sheet.set_cell(0, "B", "2")
    assert c.values[0] == 5


def test_formula_errors(sheet):
    c, d = sheet.add_column(), sheet.add_column()
    with pytest.raises(FormulaError):
        sheet.set_properties(c.name, formula="B +")
    sheet.set_properties(c.name, formula="__import__('os')")
    assert "Unknown function" in c.error
    sheet.set_properties(c.name, formula="D")
    sheet.set_properties(d.name, formula="C")
    assert "Circular" in c.error and "Circular" in d.error


def test_sort_moves_rows_and_masks_and_blanks_go_last(sheet):
    sheet.set_mask([(0, "B")], True)
    sheet.sort("A")
    assert sheet.column("B").values.tolist() == [10, 20, 30, 40]
    assert sheet.column("B").mask.tolist() == [False, False, True, False]
    sheet.sort("A", ascending=False)
    assert sheet.column("B").values.tolist() == [30, 20, 10, 40]


def test_filter(sheet):
    sheet.set_filter("B > 15 and A < 3")
    assert sheet.visible_rows().tolist() == [2]
    with pytest.raises(FormulaError):
        sheet.set_filter("B + 1")


def test_cell_types(sheet):
    with pytest.raises(ValueError):
        sheet.set_cell(0, "B", "abc")
    c = sheet.add_column()
    sheet.set_cell(0, c.name, "abc")
    assert c.kind == values.TEXT
    assert values.infer(["1,5", ""])[1][0] == 1.5
    assert values.infer(["31.01.2026"])[0] == values.DATETIME


def test_import_instrument_style_file(tmp_path):
    path = tmp_path / "scan.txt"
    path.write_text("Spectrometer X\nOperator: me\n\n"
                    "Wavelength;Counts\nnm;a.u.\n500,5;10\n501,0;12\n", encoding="utf-8")
    s = importers.import_file(path)
    a, b = s.columns
    assert (a.long_name, a.unit, a.role) == ("Wavelength", "nm", "X")
    assert a.values.tolist() == [500.5, 501.0] and b.values.tolist() == [10, 12]


@pytest.mark.parametrize("name, text", [
    ("a.csv", "Time (s),V\n0,1.5\n1,2.5\n"),
    ("a.tsv", "Time (s)\tV\n0\t1.5\n1\t2.5\n"),
    ("a.dat", "0   1.5\n1   2.5\n"),
    ("a.json", '[{"t": 0, "V": 1.5}, {"t": 1, "V": 2.5}]'),
])
def test_import_formats(tmp_path, name, text):
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    s = importers.import_file(path)
    assert s.n_rows == 2
    assert s.columns[1].values.tolist() == [1.5, 2.5]


def test_import_excel_and_csv_round_trip(tmp_path):
    import pandas as pd

    xlsx = tmp_path / "b.xlsx"
    pd.DataFrame({"T": [1, 2], "name": ["a", "b"]}).to_excel(xlsx, index=False)
    s = importers.import_file(xlsx)
    assert [c.kind for c in s.columns] == [values.NUMERIC, values.TEXT]

    s.set_properties("A", unit="K")
    out = tmp_path / "c.csv"
    importers.to_csv(s, out)
    back = importers.import_file(out)
    assert back.columns[0].unit == "K" and back.n_rows == 2
    assert back.columns[1].values.tolist() == ["a", "b"]


def test_mostly_numeric_columns_import_as_numeric():
    lenient = lambda cells: values.infer(cells, lenient=True)
    kind, data = lenient(["1", "2", "n/a", "-", "4"])
    assert kind == values.NUMERIC and np.isnan(data[2]) and data[4] == 4
    kind, data = lenient(["1,234.5", "2"])
    assert kind == values.NUMERIC and data[0] == 1234.5
    assert lenient(["1", "x", "y"])[0] == values.TEXT
    assert lenient(["a", "b", "n/a"])[0] == values.TEXT
    assert lenient(["2026-01-31", "2026-02-01"])[0] == values.DATETIME
    assert values.infer(["1", "n/a"])[0] == values.TEXT  # typing in a cell stays strict
