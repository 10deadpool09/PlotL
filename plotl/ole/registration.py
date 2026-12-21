"""Registry entries for the current user only (HKEY_CURRENT_USER\\Software\\Classes)."""

from __future__ import annotations

import sys
import winreg
from pathlib import Path

from plotl.ole import CLSID, PROG_ID, USER_TYPE
from plotl.project import SUFFIX

_ROOT = r"Software\Classes"
_PROJECT_ID = "PlotL.Project"
_OWNED_TREES = (PROG_ID, _PROJECT_ID, rf"CLSID\{CLSID}")


def command() -> str:
    python = Path(sys.executable).with_name("pythonw.exe")
    launcher = Path(__file__).parents[2] / "launch.pyw"
    return f'"{python}" "{launcher}"'


def entries() -> list[tuple[str, str, str]]:
    """(key below Software\\Classes, value name ("" = default), value)."""
    run = command()
    server = rf"CLSID\{CLSID}"
    return [
        (SUFFIX, "", _PROJECT_ID),
        (_PROJECT_ID, "", "PlotL project"),
        (rf"{_PROJECT_ID}\shell\open\command", "", f'{run} "%1"'),
        (PROG_ID, "", USER_TYPE),
        (rf"{PROG_ID}\CLSID", "", CLSID),
        (server, "", USER_TYPE),
        (rf"{server}\LocalServer32", "", f"{run} --ole"),
        (rf"{server}\InprocHandler32", "", "ole32.dll"),
        (rf"{server}\ProgID", "", PROG_ID),
        (rf"{server}\MiscStatus", "", "0"),
        (rf"{server}\AuxUserType\2", "", "PlotL"),
        (rf"{server}\verb\0", "", "&Edit,0,2"),
        (rf"{server}\verb\1", "", "&Open,0,2"),
    ]


def describe() -> str:
    lines = [r"Registry entries under HKEY_CURRENT_USER\Software\Classes:", ""]
    lines += [f"  {key}  {name or '(default)'} = {value}" for key, name, value in entries()]
    return "\n".join(lines)


def register() -> None:
    for key, name, value in entries():
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, rf"{_ROOT}\{key}") as handle:
            winreg.SetValueEx(handle, name, 0, winreg.REG_SZ, value)


def is_registered() -> bool:
    try:
        key = rf"{_ROOT}\CLSID\{CLSID}\LocalServer32"
        return winreg.QueryValue(winreg.HKEY_CURRENT_USER, key) == f"{command()} --ole"
    except OSError:
        return False


def _delete_tree(path: str) -> None:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as handle:
            children = [winreg.EnumKey(handle, i) for i in range(winreg.QueryInfoKey(handle)[0])]
    except FileNotFoundError:
        return
    for child in children:
        _delete_tree(rf"{path}\{child}")
    winreg.DeleteKey(winreg.HKEY_CURRENT_USER, path)


def unregister() -> None:
    """Remove only what register() creates."""
    for tree in _OWNED_TREES:
        _delete_tree(rf"{_ROOT}\{tree}")
    extension = rf"{_ROOT}\{SUFFIX}"
    try:
        if winreg.QueryValue(winreg.HKEY_CURRENT_USER, extension) == _PROJECT_ID:
            _delete_tree(extension)
    except OSError:
        pass
