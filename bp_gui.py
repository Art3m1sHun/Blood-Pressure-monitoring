#!/usr/bin/env python3
"""Entry point for the PyQt5 blood-pressure GUI.

Usage:
    python3 bp_gui.py [--calib SBP/DBP] [--fullscreen] [--autostart]

--autostart starts acquisition at launch, as if Start Acquisition were clicked.

./blood_pressure launches this by default; pass --no-gui there for the
terminal-only pipeline.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from bpmon_gui.app import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
