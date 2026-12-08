"""BridgeFinder - Streamlit entry point.

Run with:  streamlit run app.py
Run a single Streamlit process per graph store: Relate is embedded and a writable store has
exactly one owning process.
"""

import sys
from pathlib import Path

SRC = Path(__file__).resolve().parent / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from bridgefinder.ui.dashboard import main  # noqa: E402

main()
