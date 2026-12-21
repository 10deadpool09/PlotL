"""The Origin conversion tools, tested with a stand-in for the originpro package."""

import importlib.util
import sys
from pathlib import Path

from plotl import project
from plotl.plotting import export

TOOLS = Path(__file__).resolve().parent.parent / "tools"


def load(name):
    spec = importlib.util.spec_from_file_location(name, TOOLS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


class Frame:
    def __init__(self, columns):
        self.columns = columns
        self.shape = (len(columns[0]), len(columns))

    @property
    def iloc(self):
        outer = self

        class _Iloc:
            def __getitem__(self, key):
                class _Series:
                    def tolist(inner):
                        return outer.columns[key[1]]
                return _Series()
        return _Iloc()


class FakeSheet:
    name = "Sheet1"

    def to_df(self):
        return Frame([[1.0, 2.0, 3.0, 4.0], [10.0, 20.0, 15.0, 5.0], [0.5, 0.5, 0.5, 0.5]])

    def get_labels(self, kind):
        return {"L": ["Time", "Signal", "Error"], "U": ["s", "V", ""]}[kind]


class FakePage(list):
    def __init__(self, name, items, lname=""):
        super().__init__(items)
        self.name, self.lname = name, lname


class FakeAxis:
    def __init__(self, title, limits, scale):
        self.title, self.limits, self.scale = title, limits, scale


class FakePlot:
    def __init__(self, range_, type_, color):
        self._range, self._type, self.color, self.symbol_size = range_, type_, color, 9

    def lt_range(self):
        return self._range

    def get_int(self, prop):
        return self._type


class FakeLayer:
    def __init__(self, plots, axes):
        self._plots, self._axes = plots, axes

    def axis(self, name):
        return self._axes[name]

    def plot_list(self):
        return self._plots


class FakeOrigin:
    def __init__(self, layer_plots):
        axes = {"x": FakeAxis("Time (s)", (0, 5, 1), 1), "y": FakeAxis("Signal", (1, 100, 1), 2)}
        self.graph = FakePage("Graph1", [FakeLayer(layer_plots, axes)], "Decay")

    def pages(self, kind):
        return [FakePage("Book1", [FakeSheet()])] if kind == "w" else [self.graph]


def test_opju_graph_becomes_plotl_graph(tmp_path):
    tool = load("convert_opju_to_plotl")
    plots = [FakePlot("[Book1]Sheet1!(1,2,3)", 202, (255, 0, 0)),
             FakePlot("[Book1]Sheet1!Col(2)", 201, (0, 0, 255)),
             FakePlot("[Missing]Sheet1!(1,2)", 200, (0, 0, 0))]
    notes = []
    description = tool.extract(FakeOrigin(plots), notes)
    document, notes = tool.build_project(description)

    sheet = document.sheets[0]
    assert sheet.name == "Book1" and len(sheet.columns) == 3
    assert sheet.columns[1].long_name == "Signal" and sheet.columns[1].unit == "V"
    assert sheet.columns[2].role == "yEr"

    (graph,) = document.graphs
    assert graph.title == "Decay"
    panel = graph.spec.panels[0]
    assert (panel.x_label, panel.y_label) == ("Time (s)", "Signal")
    assert panel.y_log and not panel.x_log and (panel.y_min, panel.y_max) == (1.0, 100.0)
    assert len(panel.series) == 2  # the one pointing at a missing book is skipped
    first, second = panel.series
    assert (first.x, first.y, first.yerr) == ("A", "B", "C")
    assert first.style == "line+symbol" and first.color == "#ff0000"
    assert second.x is None and second.style == "scatter"
    assert any("Missing" in n for n in notes)
    assert document.reports[0].title == "Conversion notes"

    # the project saves, reloads and draws
    path = tmp_path / "out.plotl"
    project.save(document, path)
    again = project.load(path)
    assert again.graphs[0].spec.panels[0].series[0].y == "B"
    export.export(again.graphs[0].spec, tmp_path / "fig.png", dpi=100)
    assert (tmp_path / "fig.png").stat().st_size > 1000


def test_conversion_never_overwrites(tmp_path):
    tool = load("convert_opju_to_plotl")
    (tmp_path / "a.plotl").write_text("keep")
    assert tool.free_path(tmp_path / "a.plotl").name == "a_2.plotl"
    assert (tmp_path / "a.plotl").read_text() == "keep"
    result = tool.convert(_Opener(), tmp_path / "a.opju", tmp_path)
    assert result.startswith("ok") and (tmp_path / "a_2.plotl").exists()


class _Opener(FakeOrigin):
    def __init__(self):
        super().__init__([FakePlot("[Book1]Sheet1!(1,2)", 200, None)])

    def open(self, path):
        pass


class _DatasetPlot(FakePlot):
    """What real Origin gives: lt_range is the plot's own address, the data set is separate."""

    def __init__(self, dataset, type_=202):
        super().__init__("[Graph1]1!1", type_, (0, 128, 0))
        self.obj = type("Obj", (), {"GetDatasetName": lambda _self: dataset})()


def test_plots_found_by_data_set_name():
    tool = load("convert_opju_to_plotl")
    plots = [_DatasetPlot("Book1_B"), _DatasetPlot("Book1_C"), _DatasetPlot("Nothing_Z")]
    notes = []
    description = tool.extract(FakeOrigin(plots), notes)
    document, notes = tool.build_project(description)
    series = document.graphs[0].spec.panels[0].series
    assert [(s.x, s.y) for s in series] == [("A", "B"), ("A", "C")]
    assert any("Nothing_Z" in n for n in notes)
