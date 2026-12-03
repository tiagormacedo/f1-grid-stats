"""Make the backend-layout package importable from the repository's CI cwd."""

import sys
from pathlib import Path

SRC = Path(__file__).resolve().parents[3] / "backend"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))
