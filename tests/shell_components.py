#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Exercise single shell components with real pointer events, off screen.

The components are copied next to the test with a small stand-in for the shell runtime,
then run with Qt's own test runner. Nothing is shown and no session is needed."""
from pathlib import Path
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SHELL = ROOT / "companion-shell"
PARTS = ("Segmented.qml", "ListRow.qml", "AdjustRow.qml", "LevelBar.qml", "TouchButton.qml", "PressSurface.qml",
         "PointerPull.qml", "SurfaceShadow.qml", "ShellGlyph.qml", "Mascot.qml", "Island.qml", "design.js",
         "Launcher.qml", "LauncherLogic.js", "AppearanceSettings.qml", "ThemePreview.qml", "Group.qml")


def find_runner(env):
    """Reject stale qtchooser wrappers and Qt 5 before selecting a real Qt 6 runner."""
    paths = ("/usr/lib/qt6/bin/qmltestrunner", "/usr/lib64/qt6/bin/qmltestrunner",
             shutil.which("qmltestrunner6"), shutil.which("qmltestrunner"))
    candidates = [[path] for path in dict.fromkeys(paths) if path and os.access(path, os.X_OK)]
    candidates.append([sys.executable, "-c",
                       "import sys; from PySide6.QtQuickTest import QUICK_TEST_MAIN; "
                       "sys.exit(QUICK_TEST_MAIN('Marshmallow', sys.argv))"])
    failures = []
    with tempfile.TemporaryDirectory(prefix="mm-qml-probe-") as folder:
        probe = Path(folder) / "tst_runtime.qml"
        probe.write_text('import QtQuick\nimport QtTest\n'
                         'TestCase { name: "RuntimeProbe"; function test_runtime() { verify(true); } }\n',
                         encoding="utf-8")
        for command in candidates:
            label = command[0] if len(command) == 1 else f"{command[0]} (PySide6.QtQuickTest)"
            try:
                result = subprocess.run([*command, "-input", str(probe)], env=env,
                                        text=True, capture_output=True, timeout=15)
            except (OSError, subprocess.TimeoutExpired) as error:
                failures.append(f"{label}: {error}")
                continue
            output = result.stdout + result.stderr
            if result.returncode == 0 and re.search(r"Using QtTest library 6\.", output) and "Totals:" in output:
                return command
            failures.append(f"{label} (exit {result.returncode}):\n{output.strip()[-2000:]}")
    print("Qt 6 runtime probe diagnostics:\n" + "\n".join(failures), file=sys.stderr)
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--require-runtime", action="store_true",
                        help="fail instead of skipping when neither Qt 6 Quick Test nor PySide6 is available")
    args = parser.parse_args()
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software")
    runner = find_runner(env)
    if not runner:
        print(("실패" if args.require_runtime else "건너뜀") + ": Qt 6 Quick Test 또는 PySide6 런타임이 필요합니다.")
        return 1 if args.require_runtime else 0
    with tempfile.TemporaryDirectory(prefix="mm-qml-") as folder:
        work = Path(folder)
        (work / "shell/icons").mkdir(parents=True)
        for name in PARTS:
            shutil.copy2(SHELL / name, work / "shell" / name)
        shutil.copy2(SHELL / "icons/Fluent.js", work / "shell/icons/Fluent.js")
        for icon in (SHELL / "icons").glob("*.svg"):
            shutil.copy2(icon, work / "shell/icons" / icon.name)
        for test in (ROOT / "tests/qml").glob("*.qml"):
            shutil.copy2(test, work / test.name)
        # App discovery and execution belong to Quickshell. Exercise the actual
        # launcher UI against a fixed catalog without starting installed apps.
        for name in ("app-icons", "app-launch"):
            shutil.copytree(ROOT / "tests/qml/launcher" / name, work / "shell" / name)
        fixtures = ".pragma library\n"
        for name, file in (("light", "palettes.json"), ("dark", "dark-palettes.json")):
            palette = json.loads((ROOT / "source" / file).read_text(encoding="utf-8"))
            fixtures += f"var {name} = {json.dumps(palette, ensure_ascii=False)};\n"
        (work / "TestPalettes.js").write_text(fixtures, encoding="utf-8")
        result = subprocess.run([*runner, "-input", str(work),
                                 "-import", str(ROOT / "tests/qml/stubs")],
                                env=env, cwd=work, text=True, capture_output=True, timeout=120)
        lines = [line for line in (result.stdout + result.stderr).splitlines()
                 if line.startswith(("PASS", "FAIL", "Totals", "   Loc", "   Actual", "   Expected", "QWARN", "  "))]
        print("\n".join(lines) or (result.stdout + result.stderr)[-3000:])
        return result.returncode if "Totals:" in result.stdout + result.stderr else 1


if __name__ == "__main__":
    sys.exit(main())
