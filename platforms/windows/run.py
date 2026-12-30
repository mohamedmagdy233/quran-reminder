#!/usr/bin/env python3
"""Windows entry point for Quran Reminder."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from desktop_qt import run_qt  # noqa: E402

if __name__ == "__main__":
    run_qt()
