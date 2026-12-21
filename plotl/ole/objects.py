"""COM objects: the clipboard data object and the embedded-figure server.

Methods take ``this`` so comtypes passes the raw COM arguments.
"""

from __future__ import annotations

import logging
from ctypes import byref, c_void_p

import comtypes.hresult as hr
from comtypes import CLSCTX_LOCAL_SERVER, COMError, COMObject, GUID

from plotl.ole import CLSID, winapi
from plotl.ole.figure import Figure
from plotl.ole.interfaces import (
    FORMATETC, IDataAdviseHolder, IDataObject, IOleAdviseHolder, IOleClientSite, IOleObject,
    IPersistStorage, adopt, hold,
)

log = logging.getLogger("plotl.ole")


def _signed(code: int) -> int:
    return code - (1 << 32) if code & 0x80000000 else code


DV_E_FORMATETC = _signed(0x80040064)
OLE_S_USEREG = 0x00040000  # "look it up in the registry"
S_OK, S_FALSE = 0, 1


class _DataMethods:
    """IDataObject over ``self.figure``; ``self.formats`` lists (format, tymed)."""

    figure: Figure

    def _format(self, etc) -> bool:
        return etc.dwAspect == 1 and any(
            etc.cfFormat == cf and etc.tymed & tymed for cf, tymed in self.formats)

    def _handle(self, cf) -> tuple[int, int]:
        width, height = self.figure.extent()
        if cf == winapi.CF_EMBEDSOURCE:
            storage = winapi.new_storage()
            winapi.write_storage(storage, self.figure.streams())
            return winapi.TYMED_ISTORAGE, storage
        if cf == winapi.CF_OBJECTDESCRIPTOR:
            return winapi.TYMED_HGLOBAL, winapi.object_descriptor(width, height)
        emf = winapi.metafile_from_rgb(self.figure.preview(), width, height)
        if cf == winapi.CF_ENHMETAFILE:
            return winapi.TYMED_ENHMF, emf
        try:
            return winapi.TYMED_MFPICT, winapi.metafile_picture(emf, width, height)
        finally:
            winapi.DeleteEnhMetaFile(emf)

    def GetData(self, this, format_pointer, medium_pointer):
        etc = format_pointer[0]
        log.debug("GetData format=%s tymed=%s", etc.cfFormat, etc.tymed)
        if not self._format(etc):
            return DV_E_FORMATETC
        medium = medium_pointer[0]
        medium.tymed, medium.handle = self._handle(etc.cfFormat)
        medium.pUnkForRelease = None  # the receiver frees it
        return S_OK

    def GetDataHere(self, this, format_pointer, medium_pointer):
        etc, medium = format_pointer[0], medium_pointer[0]
        if etc.cfFormat != winapi.CF_EMBEDSOURCE or medium.tymed != winapi.TYMED_ISTORAGE:
            return DV_E_FORMATETC
        winapi.write_storage(medium.handle, self.figure.streams())
        return S_OK

    def QueryGetData(self, this, format_pointer):
        return S_OK if self._format(format_pointer[0]) else DV_E_FORMATETC

    def GetCanonicalFormatEtc(self, this, given, result):
        return hr.E_NOTIMPL

    def SetData(self, this, format_pointer, medium_pointer, release):
        return hr.E_NOTIMPL

    def EnumFormatEtc(self, this, direction, result):
        if direction != 1:  # only "get"
            return hr.E_NOTIMPL
        array = (FORMATETC * len(self.formats))(
            *[FORMATETC(cf, None, 1, -1, tymed) for cf, tymed in self.formats])
        winapi.SHCreateStdEnumFmtEtc(len(array), array, result)
        return S_OK


class ClipboardFigure(_DataMethods, COMObject):
    _com_interfaces_ = [IDataObject]

    def __init__(self, figure: Figure):
        super().__init__()
        self.figure = figure
        self.formats = [(winapi.CF_EMBEDSOURCE, winapi.TYMED_ISTORAGE),
                        (winapi.CF_OBJECTDESCRIPTOR, winapi.TYMED_HGLOBAL),
                        (winapi.CF_ENHMETAFILE, winapi.TYMED_ENHMF)]

    def DAdvise(self, this, format_pointer, flags, sink, connection):
        return _signed(0x80040003)  # OLE_E_ADVISENOTSUPPORTED

    def DUnadvise(self, this, connection):
        return _signed(0x80040003)

    def EnumDAdvise(self, this, result):
        return _signed(0x80040003)


def copy_to_clipboard(figure: Figure) -> None:
    """Leave the figure on the clipboard, usable after this process exits."""
    winapi.OleInitialize(None)
    data = ClipboardFigure(figure)
    pointer = data.QueryInterface(IDataObject)
    winapi.OleSetClipboard(pointer)  # these raise OSError on failure
    winapi.OleFlushClipboard()


class FigureServer(_DataMethods, COMObject):
    """One embedded figure being served to its container.

    ``editor`` is the user interface: show(server), hide() and released().
    """

    _com_interfaces_ = [IOleObject, IPersistStorage, IDataObject]
    _reg_clsid_ = CLSID
    _reg_clsctx_ = CLSCTX_LOCAL_SERVER
    _regcls_ = 0  # single use: one process per object

    def __init__(self, editor):
        super().__init__()
        self.editor = editor
        self.figure = None
        self.dirty = False
        self.site = None
        self.host = ("", "")
        self.formats = [(winapi.CF_ENHMETAFILE, winapi.TYMED_ENHMF),
                        (winapi.CF_METAFILEPICT, winapi.TYMED_MFPICT),
                        (winapi.CF_EMBEDSOURCE, winapi.TYMED_ISTORAGE)]
        ole, data = c_void_p(), c_void_p()
        winapi.CreateOleAdviseHolder(byref(ole))
        winapi.CreateDataAdviseHolder(byref(data))
        self.ole_advise = adopt(ole.value, IOleAdviseHolder)
        self.data_advise = adopt(data.value, IDataAdviseHolder)

    def _final_release_(self):
        log.debug("final release")
        self.editor.released()

    # ---- called by the editor ------------------------------------------
    def update(self, figure: Figure) -> None:
        """Send new content to the document."""
        if self.site is None:
            raise ValueError("The document is no longer connected; use File > Save project as")
        figure.preview()  # fail here, not inside a callback from the container
        self.figure, self.dirty = figure, True
        data = self.QueryInterface(IDataObject)
        try:
            self.data_advise.SendOnDataChange(data, 0, 0)
            self.site.SaveObject()
            self.ole_advise.SendOnSave()
        except COMError as exc:
            raise OSError(f"The document did not accept the update ({exc.text})") from None

    def finish(self) -> None:
        """The editor window closed: tell the container and let go."""
        # take this first: the container may drop its last reference below
        unknown = self.QueryInterface(IOleObject)
        site, self.site = self.site, None
        if site is not None:
            try:
                if self.dirty:
                    site.SaveObject()
                site.OnShowWindow(False)
                self.ole_advise.SendOnClose()
            except (OSError, COMError):  # the container may already be gone
                log.exception("closing")
        winapi.CoDisconnectObject(unknown, 0)

    # ---- IPersistStorage -------------------------------------------------
    def IPersist_GetClassID(self, this, result):
        result[0] = GUID(CLSID)
        return S_OK

    def IsDirty(self, this):
        return S_OK if self.dirty else S_FALSE

    def InitNew(self, this, storage):
        return hr.E_NOTIMPL  # figures are created by copying from PlotL

    def Load(self, this, storage):
        self.figure = Figure.from_streams(lambda name: winapi.read_stream(storage, name))
        self.dirty = False
        log.debug("loaded figure")
        return S_OK

    def Save(self, this, storage, same_as_load):
        log.debug("Save same=%s", same_as_load)
        if self.figure is None:
            return hr.E_UNEXPECTED
        winapi.write_storage(storage, self.figure.streams())
        return S_OK

    def SaveCompleted(self, this, storage):
        self.dirty = False
        return S_OK

    def HandsOffStorage(self, this):
        return S_OK  # no storage pointer is kept

    # ---- IOleObject ------------------------------------------------------
    def SetClientSite(self, this, site):
        self.site = hold(site, IOleClientSite) if site else None
        return S_OK

    def GetClientSite(self, this, result):
        return hr.E_NOTIMPL

    def SetHostNames(self, this, application, document):
        self.host = (application or "", document or "")
        return S_OK

    def Close(self, this, option):
        log.debug("Close %s", option)
        if option != 1 and self.dirty and self.site is not None:  # 1 = don't save
            self.site.SaveObject()
        self.editor.hide()
        return S_OK

    def SetMoniker(self, this, which, moniker):
        return hr.E_NOTIMPL

    def GetMoniker(self, this, assign, which, result):
        return hr.E_NOTIMPL

    def InitFromData(self, this, data, creation, reserved):
        return hr.E_NOTIMPL

    def GetClipboardData(self, this, reserved, result):
        return hr.E_NOTIMPL

    def DoVerb(self, this, verb, message, site, index, window, rectangle):
        log.debug("DoVerb %s", verb)
        if verb == -3:  # hide
            self.editor.hide()
            return S_OK
        if self.figure is None:
            return hr.E_UNEXPECTED
        self.editor.show(self)
        if self.site is not None:
            self.site.OnShowWindow(True)
        return S_OK

    def EnumVerbs(self, this, result):
        return OLE_S_USEREG

    def Update(self, this):
        return S_OK

    def IsUpToDate(self, this):
        return S_OK

    def GetUserClassID(self, this, result):
        result[0] = GUID(CLSID)
        return S_OK

    def GetUserType(self, this, form, result):
        return OLE_S_USEREG

    def SetExtent(self, this, aspect, size):
        return S_OK  # the size is set in PlotL; the container just scales the picture

    def GetExtent(self, this, aspect, size):
        if self.figure is None or aspect != 1:
            return hr.E_FAIL
        size[0].cx, size[0].cy = self.figure.extent()
        return S_OK

    def Advise(self, this, sink, connection):
        self.ole_advise.Advise(sink, connection)
        return S_OK

    def Unadvise(self, this, connection):
        self.ole_advise.Unadvise(connection)
        return S_OK

    def EnumAdvise(self, this, result):
        return hr.E_NOTIMPL

    def GetMiscStatus(self, this, aspect, result):
        return OLE_S_USEREG

    def SetColorScheme(self, this, palette):
        return hr.E_NOTIMPL

    # ---- IDataObject change notifications ---------------------------------
    def DAdvise(self, this, format_pointer, flags, sink, connection):
        log.debug("DAdvise format=%s flags=%s", format_pointer[0].cfFormat, flags)
        self.data_advise.Advise(this, format_pointer, flags, sink, connection)
        return S_OK

    def DUnadvise(self, this, connection):
        self.data_advise.Unadvise(connection)
        return S_OK

    def EnumDAdvise(self, this, result):
        return hr.E_NOTIMPL
