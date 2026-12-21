"""The content of an embedded figure: a project plus the size it is drawn at."""

from __future__ import annotations

import json
from dataclasses import dataclass, field

import numpy as np

from plotl import project
from plotl.plotting import export

PROJECT_STREAM, SIZE_STREAM = "PlotLProject", "PlotLFigure"
PREVIEW_DPI = 220


@dataclass
class Figure:
    document: project.Project
    width_cm: float = 16.0
    height_cm: float = 11.0
    font_size: float = 10.0
    _preview: np.ndarray | None = field(default=None, repr=False)

    def __post_init__(self):
        if not self.document.graphs:
            raise ValueError("The figure needs at least one graph")

    def extent(self) -> tuple[int, int]:
        """Size in 0.01 mm, the unit OLE uses."""
        return round(self.width_cm * 1000), round(self.height_cm * 1000)

    def preview(self) -> np.ndarray:
        """The first graph rendered as an RGB image."""
        if self._preview is None:
            figure = export.render_figure(self.document.graphs[0].spec, self.width_cm,
                                          self.height_cm, self.font_size)
            figure.set_dpi(PREVIEW_DPI)
            import matplotlib

            with matplotlib.rc_context(export._rc(self.document.graphs[0].spec, self.font_size)):
                figure.canvas.draw()
            self._preview = np.asarray(figure.canvas.buffer_rgba())[:, :, :3].copy()
        return self._preview

    def streams(self) -> dict[str, bytes]:
        size = {"width_cm": self.width_cm, "height_cm": self.height_cm,
                "font_size": self.font_size}
        return {PROJECT_STREAM: project.dumps(self.document),
                SIZE_STREAM: json.dumps(size).encode()}

    @classmethod
    def from_streams(cls, read) -> "Figure":
        """read(name) -> bytes."""
        size = json.loads(read(SIZE_STREAM))
        return cls(project.loads(read(PROJECT_STREAM)), float(size["width_cm"]),
                   float(size["height_cm"]), float(size["font_size"]))
