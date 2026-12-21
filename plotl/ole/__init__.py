"""OLE embedding (Windows only; needs comtypes).

A figure copied from PlotL pastes into Word or PowerPoint as an embedded
object: a preview picture plus the project data. Double-clicking it starts
PlotL as an OLE server, and updating writes the data and picture back.
"""

from __future__ import annotations

# Identifies "PlotL Figure" objects inside documents. Never change it.
CLSID = "{6B0F3E52-9A1D-4C7B-8E35-2D4A91C7F0B6}"
PROG_ID = "PlotL.Figure"
USER_TYPE = "PlotL Figure"
