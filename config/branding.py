"""Re-export of global configurable branding settings.

Edit `.env` (copied from `.env.example`) or override environment variables
to customize the platform name, logo text, copyright, and export headers.
"""

from __future__ import annotations

import sys
from pathlib import Path

_SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from researchstat.branding import BrandingConfig, get_branding

__all__ = ["BrandingConfig", "get_branding"]
