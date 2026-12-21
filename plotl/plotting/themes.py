"""Figure themes and style templates (a template is a figure's look without its data)."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path

from plotl.config import Settings
from plotl.plotting.spec import FONT_ROLES, TICK_ROLES, PlotSpec, TextStyle, TickStyle


@dataclass(frozen=True)
class Theme:
    background: str = "#ffffff"
    foreground: str = "#000000"
    font_family: str = "DejaVu Sans"
    frame: bool = True  # draw all four sides of each panel


THEMES = {
    "default": Theme(),
    "publication": Theme(font_family="Arial"),
    "serif": Theme(font_family="Times New Roman"),
    "open": Theme(frame=False),
    "dark": Theme(background="#1e1e1e", foreground="#e6e6e6"),
}


def theme_of(spec: PlotSpec) -> Theme:
    return THEMES.get(spec.theme, THEMES["default"])


# Titles, labels, limits and annotations describe the data, so are not templated.
_PANEL = ("x_log", "y_log", "y2_log", "grid", "legend", "legend_position")
_SERIES = ("style", "color", "width", "symbol", "size", "axis", "colormap", "levels")


def templates_dir() -> Path:
    return Settings.path().parent / "templates"


def to_template(spec: PlotSpec) -> dict:
    return {
        "theme": spec.theme, "font_family": spec.font_family, "columns": spec.columns,
        **{role: asdict(getattr(spec, role)) for role in FONT_ROLES},
        "panels": [{**{k: getattr(p, k) for k in _PANEL},
                    **{role: asdict(getattr(p, role)) for role in TICK_ROLES},
                    "series": [{k: getattr(s, k) for k in _SERIES} for s in p.series]}
                   for p in spec.panels],
    }


def apply_template(spec: PlotSpec, template: dict) -> None:
    """Restyle a figure. Extra panels or series reuse the template's in turn."""
    spec.theme = template.get("theme", spec.theme)
    spec.font_family = template.get("font_family", spec.font_family)
    spec.columns = template.get("columns", spec.columns)
    for role in FONT_ROLES:
        if role in template:
            setattr(spec, role, TextStyle(**template[role]))
    panels = template.get("panels") or []
    for i, panel in enumerate(spec.panels):
        if not panels:
            break
        source = panels[i % len(panels)]
        for key in _PANEL:
            if key in source:
                setattr(panel, key, source[key])
        for role in TICK_ROLES:
            if role in source:
                setattr(panel, role, TickStyle(**source[role]))
        styles = source.get("series") or []
        for j, series in enumerate(panel.series):
            if not styles:
                break
            style = styles[j % len(styles)]
            for key in _SERIES:
                # chart type stays: a template must not turn a map into a line
                if key in style and key != "style":
                    setattr(series, key, style[key])


def save_template(spec: PlotSpec, name: str) -> Path:
    safe = "".join(c for c in name if c.isalnum() or c in " -_").strip()
    if not safe:
        raise ValueError("Use letters or digits in the template name")
    path = templates_dir() / f"{safe}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(to_template(spec), indent=2), encoding="utf-8")
    return path


def list_templates() -> list[str]:
    return sorted(p.stem for p in templates_dir().glob("*.json"))


def load_template(name: str) -> dict:
    return json.loads((templates_dir() / f"{name}.json").read_text(encoding="utf-8"))
