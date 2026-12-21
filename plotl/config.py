"""User settings, stored as JSON in %APPDATA%\\PlotL."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, fields
from pathlib import Path


@dataclass
class Settings:
    last_dir: str = ""
    export_width_cm: float = 16.0
    export_height_cm: float = 11.0
    export_dpi: int = 300
    export_font_size: float = 10.0
    dark_mode: bool = False

    @staticmethod
    def path() -> Path:
        base = os.environ.get("APPDATA") or str(Path.home() / ".config")
        return Path(base) / "PlotL" / "settings.json"

    @classmethod
    def load(cls) -> "Settings":
        try:
            data = json.loads(cls.path().read_text(encoding="utf-8"))
            known = {f.name for f in fields(cls)}
            return cls(**{k: v for k, v in data.items() if k in known})
        except (OSError, ValueError, AttributeError):
            return cls()

    def save(self) -> None:
        try:
            self.path().parent.mkdir(parents=True, exist_ok=True)
            self.path().write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")
        except OSError:
            pass  # settings are a convenience; never block the app on them
