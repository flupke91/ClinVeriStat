"""Cross-platform single-command launcher for the clinical statistics platform."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from researchstat.web.__main__ import main


if __name__ == "__main__":
    main()
