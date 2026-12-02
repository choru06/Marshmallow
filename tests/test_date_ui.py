#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Run the production date calculator with real Qt input events.

Requires PySide6-Essentials or a working Qt 6 qmltestrunner (probed by
tests/shell_components.py). The whole integrated shell is copied, so the
calculator uses the same TouchButton, PressSurface and motion files as the
running shell. Quickshell itself is stubbed only for icon lookup.
"""
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def main():
    result = subprocess.run([sys.executable, "-B", str(ROOT / "tests/shell_components.py"),
                             "--require-runtime", "--suite", "dates"], timeout=300)
    return result.returncode


if __name__ == "__main__":
    sys.exit(main())
