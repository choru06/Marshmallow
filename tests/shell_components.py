#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Exercise single shell components with real pointer events, off screen.

The components are copied next to the test with a small stand-in for the shell runtime,
then run with Qt's own test runner. Nothing is shown and no session is needed."""
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SHELL = ROOT / "companion-shell"
PARTS = ("Segmented.qml", "ListRow.qml", "AdjustRow.qml", "LevelBar.qml", "TouchButton.qml", "PressSurface.qml",
         "PointerPull.qml", "SurfaceShadow.qml", "ShellGlyph.qml", "Mascot.qml", "Island.qml", "design.js")


def main():
    # Prefer Qt 6's own runner. A bare qmltestrunner on PATH can be a wrapper that prints nothing.
    runner = next((path for path in ("/usr/lib/qt6/bin/qmltestrunner", "/usr/lib64/qt6/bin/qmltestrunner",
                                     shutil.which("qmltestrunner6"), shutil.which("qmltestrunner"))
                   if path and os.access(path, os.X_OK)), None)
    if not runner:
        print("건너뜀: qmltestrunner를 찾을 수 없습니다.")
        return 0
    with tempfile.TemporaryDirectory(prefix="mm-qml-") as folder:
        work = Path(folder)
        (work / "shell/icons").mkdir(parents=True)
        for name in PARTS:
            shutil.copy2(SHELL / name, work / "shell" / name)
        shutil.copy2(SHELL / "icons/Fluent.js", work / "shell/icons/Fluent.js")
        shutil.copy2(ROOT / "tests/qml/tst_components.qml", work / "tst_components.qml")
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software")
        result = subprocess.run([runner, "-input", str(work / "tst_components.qml"),
                                 "-import", str(ROOT / "tests/qml/stubs")],
                                env=env, cwd=work, text=True, capture_output=True, timeout=120)
        lines = [line for line in (result.stdout + result.stderr).splitlines()
                 if line.startswith(("PASS", "FAIL", "Totals", "   Loc", "   Actual", "   Expected", "QWARN", "  "))]
        print("\n".join(lines[-40:]) or (result.stdout + result.stderr)[-3000:])
        return result.returncode


if __name__ == "__main__":
    sys.exit(main())
