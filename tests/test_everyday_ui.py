#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Real Qt Quick tests for tool input, clipboard boundary and surface navigation."""
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from everyday_fixtures import prepare


def main():
    if not importlib.util.find_spec("PySide6"):
        print("FAIL: PySide6-Essentials is required for everyday UI tests.", file=sys.stderr)
        return 1
    with tempfile.TemporaryDirectory(prefix="mm-everyday-") as directory:
        work = Path(directory)
        imports = prepare(work)
        command = [sys.executable, "-c", "import sys; from PySide6.QtQuickTest import QUICK_TEST_MAIN; "
                   "sys.exit(QUICK_TEST_MAIN('MarshmallowEveryday', sys.argv))",
                   "-input", str(work / "tst_everyday_tools.qml"), "-import", str(imports)]
        result = subprocess.run(command, env=dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software"),
                                capture_output=True, text=True, timeout=150)
        output = result.stdout + result.stderr
        print(output)
        return result.returncode or int("Totals:" not in output or "QWARN" in output or "QFATAL" in output)


if __name__ == "__main__":
    sys.exit(main())
