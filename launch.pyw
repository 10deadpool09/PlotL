"""Start PlotL from any folder; used by the Windows file and OLE registrations."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from plotl.app import main  # noqa: E402

main()
