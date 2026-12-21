"""The COM interfaces OLE embedding needs, which comtypes does not provide.

Method order is the binary vtable order and must not change. Pointer arguments
are declared as void pointers so reference counting stays explicit (see hold).
"""

from __future__ import annotations

from ctypes import HRESULT, POINTER, Structure, c_long, c_void_p, cast
from ctypes.wintypes import BOOL, DWORD, HWND, LPCWSTR, SIZE, ULONG, WORD

from comtypes import COMMETHOD, GUID, IUnknown

P = c_void_p


class FORMATETC(Structure):
    _fields_ = [("cfFormat", WORD), ("ptd", P), ("dwAspect", DWORD), ("lindex", c_long),
                ("tymed", DWORD)]


class STGMEDIUM(Structure):
    _fields_ = [("tymed", DWORD), ("handle", P), ("pUnkForRelease", P)]


def _method(name, *types):
    return COMMETHOD([], HRESULT, name, *((["in"], t, f"a{i}") for i, t in enumerate(types)))


class IStream(IUnknown):
    _iid_ = GUID("{0000000C-0000-0000-C000-000000000046}")
    _methods_ = [_method("Read", P, ULONG, P), _method("Write", P, ULONG, P)]


class IStorage(IUnknown):
    _iid_ = GUID("{0000000B-0000-0000-C000-000000000046}")
    _methods_ = [_method("CreateStream", LPCWSTR, DWORD, DWORD, DWORD, P),
                 _method("OpenStream", LPCWSTR, P, DWORD, DWORD, P)]


class IPersist(IUnknown):
    _iid_ = GUID("{0000010C-0000-0000-C000-000000000046}")
    _methods_ = [_method("GetClassID", POINTER(GUID))]


class IPersistStorage(IPersist):
    _iid_ = GUID("{0000010A-0000-0000-C000-000000000046}")
    _methods_ = [_method("IsDirty"), _method("InitNew", P), _method("Load", P),
                 _method("Save", P, BOOL), _method("SaveCompleted", P),
                 _method("HandsOffStorage")]


class IOleClientSite(IUnknown):
    _iid_ = GUID("{00000118-0000-0000-C000-000000000046}")
    _methods_ = [_method("SaveObject"), _method("GetMoniker", DWORD, DWORD, P),
                 _method("GetContainer", P), _method("ShowObject"),
                 _method("OnShowWindow", BOOL), _method("RequestNewObjectLayout")]


class IOleObject(IUnknown):
    _iid_ = GUID("{00000112-0000-0000-C000-000000000046}")
    _methods_ = [
        _method("SetClientSite", P), _method("GetClientSite", P),
        _method("SetHostNames", LPCWSTR, LPCWSTR), _method("Close", DWORD),
        _method("SetMoniker", DWORD, P), _method("GetMoniker", DWORD, DWORD, P),
        _method("InitFromData", P, BOOL, DWORD), _method("GetClipboardData", DWORD, P),
        _method("DoVerb", c_long, P, P, c_long, HWND, P), _method("EnumVerbs", P),
        _method("Update"), _method("IsUpToDate"), _method("GetUserClassID", POINTER(GUID)),
        _method("GetUserType", DWORD, P), _method("SetExtent", DWORD, POINTER(SIZE)),
        _method("GetExtent", DWORD, POINTER(SIZE)), _method("Advise", P, P),
        _method("Unadvise", DWORD), _method("EnumAdvise", P),
        _method("GetMiscStatus", DWORD, P), _method("SetColorScheme", P)]


class IDataObject(IUnknown):
    _iid_ = GUID("{0000010E-0000-0000-C000-000000000046}")
    _methods_ = [
        _method("GetData", POINTER(FORMATETC), POINTER(STGMEDIUM)),
        _method("GetDataHere", POINTER(FORMATETC), POINTER(STGMEDIUM)),
        _method("QueryGetData", POINTER(FORMATETC)),
        _method("GetCanonicalFormatEtc", POINTER(FORMATETC), POINTER(FORMATETC)),
        _method("SetData", POINTER(FORMATETC), POINTER(STGMEDIUM), BOOL),
        _method("EnumFormatEtc", DWORD, P),
        _method("DAdvise", POINTER(FORMATETC), DWORD, P, P),
        _method("DUnadvise", DWORD), _method("EnumDAdvise", P)]


class IOleAdviseHolder(IUnknown):
    _iid_ = GUID("{00000111-0000-0000-C000-000000000046}")
    _methods_ = [_method("Advise", P, P), _method("Unadvise", DWORD), _method("EnumAdvise", P),
                 _method("SendOnRename", P), _method("SendOnSave"), _method("SendOnClose")]


class IDataAdviseHolder(IUnknown):
    _iid_ = GUID("{00000110-0000-0000-C000-000000000046}")
    _methods_ = [_method("Advise", P, POINTER(FORMATETC), DWORD, P, P),
                 _method("Unadvise", DWORD), _method("EnumAdvise", P),
                 _method("SendOnDataChange", P, DWORD, DWORD)]


def hold(address, interface):
    """A counted pointer to a COM object given by address; released when dropped."""
    pointer = cast(c_void_p(address), POINTER(interface))
    pointer.AddRef()
    return pointer


def adopt(address, interface):
    """Take over the reference a creating function already gave us."""
    return cast(c_void_p(address), POINTER(interface))
