#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Run the production date calculator with real Qt input events.

Requires PySide6-Essentials or a working Qt 6 qmltestrunner. Quickshell itself is
stubbed only for icon lookup; calculation, layouts, focus and controls are real.
"""
from pathlib import Path
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SHELL = ROOT / "companion-shell"
PARTS = ("CivilDate.js", "DateCalculator.qml", "ToolPage.qml", "ToolChoice.qml", "TouchButton.qml",
         "PressSurface.qml", "SurfaceShadow.qml", "PointerPull.qml", "ShellGlyph.qml", "design.js")


def main():
    if importlib.util.find_spec("PySide6"):
        command = [sys.executable, "-c", "import sys; from PySide6.QtQuickTest import QUICK_TEST_MAIN; "
                   "sys.exit(QUICK_TEST_MAIN('MarshmallowDates', sys.argv))"]
    else:
        runner = next((name for name in ("/usr/lib/qt6/bin/qmltestrunner", "/usr/lib64/qt6/bin/qmltestrunner",
                                         shutil.which("qmltestrunner6"), shutil.which("qmltestrunner"))
                       if name and os.access(name, os.X_OK)), None)
        if not runner:
            print("FAIL: date UI tests require PySide6-Essentials or Qt 6 qmltestrunner.", file=sys.stderr)
            return 1
        command = [runner]
    with tempfile.TemporaryDirectory(prefix="marshmallow-dates-") as folder:
        work = Path(folder)
        (work / "shell").mkdir()
        for name in PARTS:
            shutil.copy2(SHELL / name, work / "shell" / name)
        shutil.copytree(SHELL / "icons", work / "shell/icons")
        shutil.copy2(ROOT / "tests/qml/tst_dates.qml", work / "tst_dates.qml")
        environment = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software")
        result = subprocess.run(command + ["-input", str(work / "tst_dates.qml"), "-import", str(ROOT / "tests/qml/stubs")],
                                env=environment, text=True, capture_output=True, timeout=120)
        output = result.stdout + result.stderr
        print(output)
        if result.returncode:
            return result.returncode
        if "Totals:" not in output or "QWARN" in output or "QFATAL" in output:
            print("FAIL: no completed Qt test summary, or a QML warning was emitted.", file=sys.stderr)
            return 1
        return 0


if __name__ == "__main__":
    sys.exit(main())
