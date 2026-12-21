"""OLE pieces that can be tested without touching the registry or clipboard."""

from __future__ import annotations

import ctypes
import sys
from ctypes import byref, c_void_p

import numpy as np
import pytest

if sys.platform != "win32":
    pytest.skip("OLE is Windows only", allow_module_level=True)
pytest.importorskip("comtypes")

from comtypes import COMError, GUID  # noqa: E402

from plotl import project  # noqa: E402
from plotl.api import Api, Workspace  # noqa: E402
from plotl.ole import CLSID, objects, registration, winapi  # noqa: E402
from plotl.ole.figure import Figure  # noqa: E402
from plotl.ole.interfaces import (  # noqa: E402
    FORMATETC, STGMEDIUM, IDataObject, IOleObject, IPersistStorage, adopt, IStorage,
)


def figure(**size):
    api = Api(Workspace())
    sheet = api.new_sheet("d", x=[1.0, 2, 3], y=[2.0, 4, 3])
    spec = api.plot(sheet, "y", title="embedded")
    return Figure(project.Project(graphs=[project.Graph("Graph1", spec)]), **size)


def read_back(storage):
    return Figure.from_streams(lambda name: winapi.read_stream(storage, name))


def get(pointer, cf, tymed):
    medium = STGMEDIUM()
    pointer.GetData(byref(FORMATETC(cf, None, 1, -1, tymed)), byref(medium))
    return medium


def test_storage_round_trip():
    original = figure(width_cm=8, height_cm=5)
    storage = winapi.new_storage()
    owner = adopt(storage, IStorage)
    winapi.write_storage(storage, original.streams())
    loaded = read_back(storage)
    assert loaded.extent() == (8000, 5000)
    assert loaded.document.graphs[0].spec.panels[0].title == "embedded"
    assert loaded.document.all_sheets()[0].column("B").values.tolist() == [2, 4, 3]
    del owner


def test_clipboard_object_offers_data_and_picture():
    data = objects.ClipboardFigure(figure(width_cm=8, height_cm=5))
    pointer = data.QueryInterface(IDataObject)

    medium = get(pointer, winapi.CF_EMBEDSOURCE, winapi.TYMED_ISTORAGE)
    assert medium.tymed == winapi.TYMED_ISTORAGE and read_back(medium.handle)
    winapi.ReleaseStgMedium(byref(medium))

    medium = get(pointer, winapi.CF_ENHMETAFILE, winapi.TYMED_ENHMF)
    size = winapi.GetEnhMetaFileBits(medium.handle, 0, None)
    bits = ctypes.create_string_buffer(size)
    winapi.GetEnhMetaFileBits(medium.handle, size, bits)
    frame = np.frombuffer(bits.raw[24:40], np.int32)  # rclFrame, 0.01 mm
    assert frame[2] - frame[0] == pytest.approx(8000, abs=60)
    assert frame[3] - frame[1] == pytest.approx(5000, abs=60)
    assert size > 100_000  # the image is inside
    winapi.ReleaseStgMedium(byref(medium))

    medium = get(pointer, winapi.CF_OBJECTDESCRIPTOR, winapi.TYMED_HGLOBAL)
    raw = ctypes.string_at(winapi.GlobalLock(medium.handle), winapi.GlobalSize(medium.handle))
    assert bytes(GUID(CLSID)) in raw and "PlotL Figure".encode("utf-16-le") in raw
    winapi.GlobalUnlock(medium.handle)
    winapi.ReleaseStgMedium(byref(medium))

    with pytest.raises(COMError):
        get(pointer, winapi.CF_METAFILEPICT, winapi.TYMED_MFPICT)
    enumerator = c_void_p()
    pointer.EnumFormatEtc(1, byref(enumerator))
    assert enumerator.value


class FakeEditor:
    shown = released_count = 0

    def show(self, server):
        self.shown += 1

    def hide(self):
        pass

    def released(self):
        self.released_count += 1


def test_server_object_through_com():
    editor = FakeEditor()
    server = objects.FigureServer(editor)
    persist = server.QueryInterface(IPersistStorage)
    ole = server.QueryInterface(IOleObject)
    data = server.QueryInterface(IDataObject)

    source = winapi.new_storage()
    owner = adopt(source, IStorage)
    winapi.write_storage(source, figure().streams())
    class_id = GUID()
    persist.GetClassID(byref(class_id))
    assert class_id == GUID(CLSID)
    persist.Load(source)
    assert server.figure.document.graphs and not server.dirty

    ole.SetHostNames("Word", "report.docx")
    ole.DoVerb(0, None, None, 0, None, None)
    assert editor.shown == 1 and server.host == ("Word", "report.docx")

    target = winapi.new_storage()
    second = adopt(target, IStorage)
    persist.Save(target, False)
    assert read_back(target).extent() == server.figure.extent()

    for cf, tymed in ((winapi.CF_ENHMETAFILE, winapi.TYMED_ENHMF),
                      (winapi.CF_METAFILEPICT, winapi.TYMED_MFPICT)):
        medium = get(data, cf, tymed)
        assert medium.handle
        winapi.ReleaseStgMedium(byref(medium))
    with pytest.raises(ValueError):
        server.update(figure())  # no document connected
    server.finish()
    del persist, ole, data, owner, second
    assert editor.released_count == 1


def test_registration_stays_inside_its_own_keys():
    for key, _, value in registration.entries():
        assert key.split("\\")[0] in (".plotl", "PlotL.Figure", "PlotL.Project", "CLSID")
        if key.startswith("CLSID"):
            assert CLSID in key
    assert "--ole" in registration.describe()


def test_window_in_embedded_mode(tmp_path, monkeypatch):
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QMessageBox

    from plotl.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    monkeypatch.setenv("APPDATA", str(tmp_path))
    errors = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: errors.append(a[2]))
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.StandardButton.Save)

    class Embedded:
        title, updates, closed_count = "Figure in report.docx", [], 0

        def update(self, document):
            self.updates.append(project.dumps(document))

        def closed(self):
            self.closed_count += 1

    window = MainWindow()
    embedded = Embedded()
    window.open_embedded(embedded, figure().document)
    assert "report.docx" in window.windowTitle() and len(window.sheet_windows()) == 1
    window.project().sheets[0].set_cell(0, "B", "9")
    window.new_project()
    assert errors and len(window.sheet_windows()) == 1
    window.close()  # answers "yes, update"
    app.processEvents()
    assert embedded.closed_count == 1
    updated = project.loads(embedded.updates[0])
    assert updated.all_sheets()[0].column("B").text(0) == "9"
