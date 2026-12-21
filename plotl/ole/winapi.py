"""Win32 helpers: structured storage, clipboard memory and metafiles.

Every function declares its argument types; without that, 64-bit handles get
truncated.
"""

from __future__ import annotations

import ctypes
from ctypes import HRESULT, POINTER, byref, c_int, c_size_t, c_void_p
from ctypes.wintypes import BOOL, DWORD, LPCWSTR, RECT, SIZE, UINT, WORD

from comtypes import GUID, IUnknown

from plotl.ole import CLSID, USER_TYPE
from plotl.ole.interfaces import IStorage, IStream, adopt, hold

P = c_void_p
_ole32 = ctypes.OleDLL("ole32")
_gdi32 = ctypes.WinDLL("gdi32")
_user32 = ctypes.WinDLL("user32")
_kernel32 = ctypes.WinDLL("kernel32")
_shell32 = ctypes.WinDLL("shell32")


def _declare(library, name, restype, *argtypes):
    function = getattr(library, name)
    function.restype, function.argtypes = restype, argtypes
    return function


CreateILockBytesOnHGlobal = _declare(_ole32, "CreateILockBytesOnHGlobal", HRESULT, P, BOOL, P)
StgCreateDocfileOnILockBytes = _declare(
    _ole32, "StgCreateDocfileOnILockBytes", HRESULT, P, DWORD, DWORD, P)
WriteClassStg = _declare(_ole32, "WriteClassStg", HRESULT, P, POINTER(GUID))
WriteFmtUserTypeStg = _declare(_ole32, "WriteFmtUserTypeStg", HRESULT, P, WORD, LPCWSTR)
CreateOleAdviseHolder = _declare(_ole32, "CreateOleAdviseHolder", HRESULT, P)
CreateDataAdviseHolder = _declare(_ole32, "CreateDataAdviseHolder", HRESULT, P)
OleInitialize = _declare(_ole32, "OleInitialize", HRESULT, P)
OleSetClipboard = _declare(_ole32, "OleSetClipboard", HRESULT, P)
OleFlushClipboard = _declare(_ole32, "OleFlushClipboard", HRESULT)
CoDisconnectObject = _declare(_ole32, "CoDisconnectObject", HRESULT, P, DWORD)
ReleaseStgMedium = _declare(_ole32, "ReleaseStgMedium", None, P)
SHCreateStdEnumFmtEtc = _declare(_shell32, "SHCreateStdEnumFmtEtc", HRESULT, UINT, P, P)

RegisterClipboardFormatW = _declare(_user32, "RegisterClipboardFormatW", UINT, LPCWSTR)
GetDC = _declare(_user32, "GetDC", P, P)
ReleaseDC = _declare(_user32, "ReleaseDC", c_int, P, P)
GlobalAlloc = _declare(_kernel32, "GlobalAlloc", P, UINT, c_size_t)
GlobalLock = _declare(_kernel32, "GlobalLock", P, P)
GlobalUnlock = _declare(_kernel32, "GlobalUnlock", BOOL, P)
GlobalSize = _declare(_kernel32, "GlobalSize", c_size_t, P)

GetDeviceCaps = _declare(_gdi32, "GetDeviceCaps", c_int, P, c_int)
CreateEnhMetaFileW = _declare(_gdi32, "CreateEnhMetaFileW", P, P, LPCWSTR, POINTER(RECT), LPCWSTR)
CloseEnhMetaFile = _declare(_gdi32, "CloseEnhMetaFile", P, P)
CopyEnhMetaFileW = _declare(_gdi32, "CopyEnhMetaFileW", P, P, LPCWSTR)
DeleteEnhMetaFile = _declare(_gdi32, "DeleteEnhMetaFile", BOOL, P)
GetEnhMetaFileBits = _declare(_gdi32, "GetEnhMetaFileBits", UINT, P, UINT, P)
GetWinMetaFileBits = _declare(_gdi32, "GetWinMetaFileBits", UINT, P, UINT, P, c_int, P)
SetMetaFileBitsEx = _declare(_gdi32, "SetMetaFileBitsEx", P, UINT, P)
SetStretchBltMode = _declare(_gdi32, "SetStretchBltMode", c_int, P, c_int)
StretchDIBits = _declare(_gdi32, "StretchDIBits", c_int, P, c_int, c_int, c_int, c_int, c_int,
                         c_int, c_int, c_int, P, P, UINT, DWORD)

CF_METAFILEPICT, CF_ENHMETAFILE = 3, 14
TYMED_HGLOBAL, TYMED_ISTORAGE, TYMED_MFPICT, TYMED_ENHMF = 1, 8, 32, 64
CF_EMBEDSOURCE = RegisterClipboardFormatW("Embed Source")
CF_OBJECTDESCRIPTOR = RegisterClipboardFormatW("Object Descriptor")
_WRITE, _READ = 0x1011, 0x10  # STGM_CREATE|WRITE|EXCLUSIVE, STGM_READ|EXCLUSIVE


def global_memory(data: bytes) -> int:
    handle = GlobalAlloc(0x0042, len(data))  # movable, zeroed
    if not handle:
        raise MemoryError("GlobalAlloc failed")
    ctypes.memmove(GlobalLock(handle), data, len(data))
    GlobalUnlock(handle)
    return handle


# ---- structured storage ---------------------------------------------------
def new_storage() -> int:
    """An in-memory compound file; returns an IStorage address owned by the caller."""
    lockbytes, storage = c_void_p(), c_void_p()
    CreateILockBytesOnHGlobal(None, True, byref(lockbytes))
    bytes_pointer = adopt(lockbytes.value, IUnknown)  # released on return
    StgCreateDocfileOnILockBytes(bytes_pointer, 0x1012, 0, byref(storage))
    return storage.value


def write_storage(address: int, streams: dict[str, bytes]) -> None:
    storage = hold(address, IStorage)
    WriteClassStg(address, byref(GUID(CLSID)))
    WriteFmtUserTypeStg(address, CF_EMBEDSOURCE, USER_TYPE)
    for name, data in streams.items():
        stream = c_void_p()
        storage.CreateStream(name, _WRITE, 0, 0, byref(stream))
        pointer = adopt(stream.value, IStream)
        written = DWORD()
        buffer = ctypes.create_string_buffer(data, len(data))
        pointer.Write(buffer, len(data), byref(written))
        if written.value != len(data):
            raise OSError("Could not write the embedded data")


def read_stream(address: int, name: str) -> bytes:
    storage = hold(address, IStorage)
    stream = c_void_p()
    storage.OpenStream(name, None, _READ, 0, byref(stream))
    pointer = adopt(stream.value, IStream)
    chunks, buffer, count = [], ctypes.create_string_buffer(1 << 16), DWORD()
    while True:
        pointer.Read(buffer, len(buffer), byref(count))
        if not count.value:
            return b"".join(chunks)
        chunks.append(buffer.raw[: count.value])


# ---- metafiles ------------------------------------------------------------
class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", DWORD), ("biWidth", c_int), ("biHeight", c_int), ("biPlanes", WORD),
                ("biBitCount", WORD), ("biCompression", DWORD), ("biSizeImage", DWORD),
                ("biXPelsPerMeter", c_int), ("biYPelsPerMeter", c_int), ("biClrUsed", DWORD),
                ("biClrImportant", DWORD)]


def metafile_from_rgb(rgb, width_himetric: int, height_himetric: int) -> int:
    """An enhanced metafile showing an (h, w, 3) uint8 image at a physical size."""
    import numpy as np

    height, width = rgb.shape[:2]
    stride = (width * 3 + 3) // 4 * 4
    rows = np.zeros((height, stride), np.uint8)
    rows[:, : width * 3] = rgb[::-1, :, ::-1].reshape(height, -1)  # bottom-up, BGR
    pixels = rows.tobytes()
    header = _BITMAPINFOHEADER(ctypes.sizeof(_BITMAPINFOHEADER), width, height, 1, 24)

    screen = GetDC(None)
    try:
        # the metafile draws in the reference device's pixels
        x = GetDeviceCaps(screen, 8) / (GetDeviceCaps(screen, 4) * 100)
        y = GetDeviceCaps(screen, 10) / (GetDeviceCaps(screen, 6) * 100)
        bounds = RECT(0, 0, width_himetric, height_himetric)
        canvas = CreateEnhMetaFileW(screen, None, byref(bounds), None)
    finally:
        ReleaseDC(None, screen)
    if not canvas:
        raise OSError("Could not create the preview picture")
    SetStretchBltMode(canvas, 4)  # halftone
    StretchDIBits(canvas, 0, 0, round(width_himetric * x), round(height_himetric * y),
                  0, 0, width, height, pixels, byref(header), 0, 0x00CC0020)
    return CloseEnhMetaFile(canvas)


class _METAFILEPICT(ctypes.Structure):
    _fields_ = [("mm", c_int), ("xExt", c_int), ("yExt", c_int), ("hMF", P)]


def metafile_picture(emf: int, width_himetric: int, height_himetric: int) -> int:
    """The same picture in the old METAFILEPICT form, as a global handle."""
    screen = GetDC(None)
    try:
        size = GetWinMetaFileBits(emf, 0, None, 8, screen)
        buffer = ctypes.create_string_buffer(size)
        GetWinMetaFileBits(emf, size, buffer, 8, screen)
    finally:
        ReleaseDC(None, screen)
    picture = _METAFILEPICT(8, width_himetric, height_himetric,
                            SetMetaFileBitsEx(size, buffer))  # MM_ANISOTROPIC
    return global_memory(bytes(picture))


# ---- object descriptor ----------------------------------------------------
class _DESCRIPTOR(ctypes.Structure):
    _fields_ = [("cbSize", DWORD), ("clsid", GUID), ("dwDrawAspect", DWORD), ("sizel", SIZE),
                ("x", c_int), ("y", c_int), ("dwStatus", DWORD), ("dwFullUserTypeName", DWORD),
                ("dwSrcOfCopy", DWORD)]


def object_descriptor(width_himetric: int, height_himetric: int) -> int:
    name = (USER_TYPE + "\0").encode("utf-16-le")
    source = "PlotL\0".encode("utf-16-le")
    base = ctypes.sizeof(_DESCRIPTOR)
    head = _DESCRIPTOR(base + len(name) + len(source), GUID(CLSID), 1,
                       SIZE(width_himetric, height_himetric), 0, 0, 0, base, base + len(name))
    return global_memory(bytes(head) + name + source)
