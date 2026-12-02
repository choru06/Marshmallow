#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Real Qt Quick tests for tool input, clipboard boundary and surface navigation.

The suite runs through tests/shell_components.py, so it uses the same Qt 6
runtime probe (PySide6 or qmltestrunner), the integrated shell copy and the
page stand-ins in tests/qml/everyday_tools-stubs. It fails instead of skipping
when no Qt 6 runtime is available.
"""
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def main():
    result = subprocess.run([sys.executable, "-B", str(ROOT / "tests/shell_components.py"),
                             "--require-runtime", "--suite", "everyday_tools", "--suite", "dates"],
                            timeout=300)
    return result.returncode


if __name__ == "__main__":
    sys.exit(main())
