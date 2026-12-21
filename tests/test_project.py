from __future__ import annotations

import json
import zipfile
from pathlib import Path

import numpy as np
import pytest

from plotl import app, batch, plugins, project
from plotl.analysis import fitting, operations
from plotl.api import Api, Workspace
from plotl.core import formulas, values
from plotl.plotting.spec import Annotation

EXAMPLES = Path(__file__).parents[1] / "examples"


def document():
    api = Api(Workspace())
    sheet = api.new_sheet("s", t=[0.0, 1, 2], v=[1.0, np.nan, 3], name=["a", "", "c"])
    sheet.add_column([np.datetime64("2026-01-02", "ns")], values.DATETIME)
    sheet.add_column()
    sheet.set_properties("E", formula="B * 2")
    sheet.set_mask([(0, "B")], True)
    sheet.set_filter("A < 5")
    spec = api.plot(sheet, "v", title="T", x_min=0.5)
    spec.panels[0].annotations.append(Annotation("vline", x=1, text="here"))
    spec.theme = "dark"
    api.host.add_report("R", "text")
    return api.host.project()


def test_project_round_trip(tmp_path):
    original = document()
    path = tmp_path / "p.plotl"
    project.save(original, path)
    loaded = project.load(path)
    a, b = original.sheets[0], loaded.sheets[0]
    assert [(c.name, c.kind, c.formula) for c in a.columns] == \
           [(c.name, c.kind, c.formula) for c in b.columns]
    for x, y in zip(a.columns, b.columns):
        assert [x.text(i) for i in range(3)] == [y.text(i) for i in range(3)]
        assert x.mask.tolist() == y.mask.tolist()
    spec = loaded.graphs[0].spec
    assert spec.theme == "dark" and spec.panels[0].annotations[0].text == "here"
    assert spec.panels[0].title == "T" and spec.panels[0].x_min == 0.5
    assert spec.panels[0].series[0].sheet is b and loaded.reports[0].text == "text"
    assert b.add_column().name == "F"


def test_closed_sheet_used_by_a_graph_is_kept(tmp_path):
    original = document()
    original.sheets.clear()
    project.save(original, tmp_path / "p.plotl")
    loaded = project.load(tmp_path / "p.plotl")
    assert loaded.sheets == [] and loaded.graphs[0].spec.sheets()[0].n_rows == 3


@pytest.mark.parametrize("content", [b"junk", None])
def test_bad_project_files(tmp_path, content):
    path = tmp_path / "bad.plotl"
    if content:
        path.write_bytes(content)
    else:
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("project.json", json.dumps({"format": 1}))
    with pytest.raises(ValueError):
        project.load(path)


def test_history_shares_unchanged_data():
    doc = document()
    history = project.History(project.capture(doc))
    sheet = doc.sheets[0]
    assert not history.record(project.capture(doc, history.current))
    sheet.set_cell(0, "A", "9")
    assert history.record(project.capture(doc, history.current))
    old, new = history.done[-1].sheets[0][2], history.current.sheets[0][2]
    assert new["columns"][1]["values"] is old["columns"][1]["values"]
    project.restore_sheet(sheet, history.undo().sheets[0][2])
    assert sheet.column("A").text(0) == "0"
    project.restore_sheet(sheet, history.redo().sheets[0][2])
    assert sheet.column("A").text(0) == "9"


def test_plugins(tmp_path):
    registries = (operations.OPERATIONS, formulas.FUNCTIONS, fitting.MODELS)
    saved = [dict(r) for r in registries]
    (tmp_path / "good.py").write_text(
        (EXAMPLES / "plugins" / "example_plugin.py").read_text(encoding="utf-8"), encoding="utf-8")
    (tmp_path / "broken.py").write_text("def register(p):\n    1/0\n", encoding="utf-8")
    try:
        loaded = plugins.load(tmp_path)
        assert loaded.loaded == ["good"] and "ZeroDivisionError" in loaded.errors[0]
        api = Api(Workspace())
        sheet = api.new_sheet(x=[1.0, 2, 3], y=[2.0, 4, 6])
        out = api.run("Normalise 0-1", sheet, "x", "y")
        assert out.sheet.column("B").values.tolist() == [0, 0.5, 1]
        assert "Stretched exponential" in fitting.MODELS and "db" in formulas.FUNCTIONS
        assert len(plugins.load(tmp_path).errors) == 2  # names may not be taken twice
    finally:
        for registry, before in zip(registries, saved):
            registry.clear()
            registry.update(before)


def write_peak(path, centre):
    x = np.linspace(0, 10, 101)
    y = 5 * np.exp(-4 * np.log(2) * ((x - centre) / 2) ** 2) + 1
    path.write_text("x,y\n" + "".join(f"{a},{b}\n" for a, b in zip(x, y)), encoding="utf-8")


def test_batch(tmp_path):
    files = [tmp_path / "a.csv", tmp_path / "b.csv", tmp_path / "bad.csv"]
    write_peak(files[0], 4)
    write_peak(files[1], 6)
    files[2].write_text("only\n1\n", encoding="utf-8")
    api = Api(Workspace())
    spec = api.plot(api.import_file(files[0]), "B")
    out_dir = tmp_path / "figures"
    settings = batch.FitSettings("Gaussian", "A", "B")
    for _ in range(2):  # the second run must not overwrite the first
        out = batch.run(files, template=spec, output_dir=out_dir, fit=settings)
    assert sorted(p.name for p in out_dir.iterdir()) == ["a.png", "a_2.png", "b.png", "b_2.png"]
    centre = next(c for c in out.sheet.columns if c.long_name == "center")
    assert centre.values[:2] == pytest.approx([4, 6], abs=1e-4)
    assert "1 failed" in out.report


def test_run_script_headless(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    data = tmp_path / "a.csv"
    write_peak(data, 4)
    app.run_script(str(EXAMPLES / "batch_script.py"), [str(data)])
    assert "center=4" in capsys.readouterr().out and (tmp_path / "a.pdf").exists()
