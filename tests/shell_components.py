#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Exercise single shell components with real pointer events, off screen.

The components are copied next to the test with a small stand-in for the shell runtime,
then run with Qt's own test runner. Nothing is shown and no session is needed."""
from pathlib import Path
import argparse
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SHELL = ROOT / "companion-shell"
QML_TESTS = ROOT / "tests/qml"


def test_command():
    """Use a Qt 6 runner, including Qt for Python's official QuickTest entry point."""
    runner = next((path for path in ("/usr/lib/qt6/bin/qmltestrunner", "/usr/lib64/qt6/bin/qmltestrunner",
                                    shutil.which("qmltestrunner6"))
                   if path and os.access(path, os.X_OK)), None)
    if runner:
        return [runner]
    try:
        pyside = importlib.util.find_spec("PySide6.QtQuickTest")
    except ModuleNotFoundError:
        pyside = None
    if pyside:
        return [sys.executable, str(ROOT / "tests/qml_runner.py")]
    runner = shutil.which("qmltestrunner")
    return [runner] if runner else None


def main():
    suites = sorted(QML_TESTS.glob("tst_*.qml"))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", action="append", choices=[p.stem[4:] for p in suites],
                        help="Run only the named suite; repeat to select more than one.")
    parser.add_argument("--require-runtime", action="store_true",
                        help="Fail instead of skipping when Qt Quick Test is unavailable (for CI).")
    args = parser.parse_args()
    command = test_command()
    if not command:
        print("건너뜀: Qt 6 qmltestrunner 또는 PySide6.QtQuickTest를 찾을 수 없습니다.")
        return 1 if args.require_runtime else 0
    if not suites:
        print("실패: 실행할 QML 테스트가 없습니다.")
        return 1
    failed = False
    for suite in suites:
        name = suite.stem[4:]
        if args.suite and name not in args.suite:
            continue
        # Each suite gets its own runtime and optional page/service stand-ins.
        # Surface fixtures therefore cannot replace the real launcher in its tests.
        with tempfile.TemporaryDirectory(prefix="mm-qml-") as folder:
            work = Path(folder)
            shutil.copytree(SHELL, work / "shell")
            fixtures = QML_TESTS / (name + "-stubs")
            if fixtures.is_dir():
                shutil.copytree(fixtures, work / "shell", dirs_exist_ok=True)
            if name == "dock":
                from dock_fixture import prepare_dock_fixture
                prepare_dock_fixture(SHELL / "ScreenShell.qml", work / "shell/DockFixture.qml")
            if name == "toast_stack":
                from toast_stack_fixture import prepare_toast_stack_fixture
                prepare_toast_stack_fixture(SHELL / "ToastStack.qml", work / "shell/ToastStackFixture.qml")
            shutil.copy2(suite, work / suite.name)
            env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software")
            result = subprocess.run(command + ["-input", str(work / suite.name),
                                              "-import", str(QML_TESTS / "stubs")],
                                    env=env, cwd=work, text=True, capture_output=True, timeout=120)
            output = result.stdout + result.stderr
            lines = [line for line in output.splitlines()
                     if line.startswith(("PASS", "FAIL", "Totals", "   Loc", "   Actual", "   Expected", "QWARN", "  "))]
            # Some system qmltestrunner wrappers exit successfully without
            # executing anything. Such a run must not be reported as a pass.
            ran_tests = any(line.startswith("Totals:") for line in output.splitlines())
            print(f"[{name}]")
            if result.returncode != 0 or not ran_tests:
                # Startup/import errors often live outside Qt's test output
                # format. Preserve the complete traceback and loader message.
                print(output.rstrip() or "Qt Quick Test returned no output.")
            else:
                print("\n".join(lines))
            if not ran_tests:
                print("실패: Qt Quick Test 실행 결과를 확인할 수 없습니다.")
            failed = failed or result.returncode != 0 or not ran_tests
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
