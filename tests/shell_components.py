#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Run every QML suite with real Qt input and isolated native-service fixtures."""
from pathlib import Path
import argparse
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from qml_fixtures import prepare_imports, rebase_shell_path
from qml_test_result import TOLERATED_QT_WARNING, inspect_result, tolerated_warning, valid_case

ROOT = Path(__file__).resolve().parents[1]
SHELL = ROOT / "companion-shell"
QML_TESTS = ROOT / "tests/qml"


def runner_command(env):
    """Probe Qt 6, rejecting empty qtchooser wrappers and missing shared libraries."""
    commands = []
    try:
        if importlib.util.find_spec("PySide6.QtQuickTest"):
            commands.append([sys.executable, str(ROOT / "tests/qml_runner.py")])
    except (ModuleNotFoundError, ImportError):
        pass
    paths = ("/usr/lib/qt6/bin/qmltestrunner", "/usr/lib64/qt6/bin/qmltestrunner",
             shutil.which("qmltestrunner6"), shutil.which("qmltestrunner"))
    commands.extend([[p] for p in dict.fromkeys(paths) if p and os.access(p, os.X_OK)])
    diagnostics = []
    with tempfile.TemporaryDirectory(prefix="mm-qt-probe-") as folder:
        probe = Path(folder) / "tst_runtime.qml"
        probe.write_text('import QtQuick\nimport QtTest\n'
                         'TestCase { name: "RuntimeProbe"; function test_runtime() { verify(true); } }\n')
        for command in commands:
            try:
                result = subprocess.run([*command, "-input", str(probe)], env=env,
                                        capture_output=True, text=True, timeout=20)
            except (OSError, subprocess.TimeoutExpired) as error:
                diagnostics.append(f"{command[0]}: {error}")
                continue
            output = result.stdout + result.stderr
            if result.returncode == 0 and re.search(r"Using QtTest library 6\.", output) and "Totals:" in output:
                return command
            diagnostics.append(f"{command[0]} (exit {result.returncode}):\n{output[-2000:]}")
    if diagnostics:
        print("Qt 6 runtime probe diagnostics:\n" + "\n".join(diagnostics), file=sys.stderr)
    return None


def prepare_component(suite, work):
    name = suite.stem[4:]
    imports = QML_TESTS / "stubs"
    shutil.copytree(SHELL, work / "shell")
    # These suites measure Korean wrapping. Use the shipped face rather than
    # the runner's system sans/fallback glyph metrics (no font installation).
    if name in ("components", "widgets"):
        font = ROOT / "typography/rounded/NanumSquareRoundR.ttf"
        shutil.copy2(font, work / font.name)
    fixtures = QML_TESTS / (name + "-stubs")
    if name == "launcher_search":
        fixtures = QML_TESTS / "launcher"
    if fixtures.is_dir():
        shutil.copytree(fixtures, work / "shell", dirs_exist_ok=True)
    if name == "battery_chip":
        from battery_chip_fixture import prepare_battery_chip_fixture
        prepare_battery_chip_fixture(SHELL / "ScreenShell.qml", work / "shell/BatteryChipFixture.qml")
        imports = prepare_imports(work / "imports")
    if name == "dock":
        # The production scene is a Quickshell Scope. Give it a visual parent
        # for the offscreen DockWindow while keeping the other suites isolated.
        imports = shutil.copytree(imports, work / "imports")
        # The copied singleton no longer lives under the checkout.
        rebase_shell_path(imports, SHELL)
        shutil.copy2(QML_TESTS / "dock-imports/Scope.qml", imports / "Quickshell/Scope.qml")
    if name == "toast_stack":
        from toast_stack_fixture import prepare_toast_stack_fixture
        prepare_toast_stack_fixture(SHELL / "ToastStack.qml", work / "shell/ToastStackFixture.qml")
    if name == "native_switcher":
        from native_switcher_fixture import prepare_native_switcher_fixture
        prepare_native_switcher_fixture(SHELL / "standalone/NativeSwitcher.qml",
                                        work / "shell/standalone/NativeSwitcherFixture.qml")
    for helper in QML_TESTS.glob("*.qml"):
        if not helper.name.startswith("tst_"):
            shutil.copy2(helper, work / helper.name)
    palettes = ".pragma library\n"
    for key, filename in (("light", "palettes.json"), ("dark", "dark-palettes.json")):
        values = json.loads((ROOT / "source" / filename).read_text())
        palettes += f"var {key} = {json.dumps(values, ensure_ascii=False)};\n"
    (work / "TestPalettes.js").write_text(palettes, encoding="utf-8")
    destination = work / suite.name
    shutil.copy2(suite, destination)
    return destination, imports


def virtual_keyboard_available(env):
    folders = []
    for tool in ("qtpaths6", "qtpaths"):
        path = shutil.which(tool) or (f"/usr/lib/qt6/bin/{tool}" if Path(f"/usr/lib/qt6/bin/{tool}").exists() else None)
        if path:
            for query in ("QT_INSTALL_PLUGINS", "QT_INSTALL_QML"):
                result = subprocess.run([path, "--query", query], env=env, capture_output=True, text=True)
                folders.append(Path(result.stdout.strip()))
            break
    folders += [Path("/usr/lib/qt6/plugins"), Path("/usr/lib/qt6/qml"), Path("/usr/lib64/qt6/plugins"), Path("/usr/lib64/qt6/qml")]
    try:
        from PySide6.QtCore import QLibraryInfo
        folders += [Path(QLibraryInfo.path(location)) for location in
                    (QLibraryInfo.LibraryPath.PluginsPath, QLibraryInfo.LibraryPath.QmlImportsPath)]
    except ImportError:
        pass
    plugin = any((folder / "platforminputcontexts/libqtvirtualkeyboardplugin.so").exists() for folder in folders)
    module = any((folder / "QtQuick/VirtualKeyboard/qmldir").exists() for folder in folders)
    return plugin and module


def run_suite(command, suite, env, cases=(), native_backtrace=False, emit=print):
    """Run one suite in its own work folder and report through emit."""
    started = time.monotonic()
    passed = _run_suite(command, suite, env, cases, native_backtrace, emit)
    # Wall time per suite, so a slow or growing suite is visible in CI logs.
    emit(f"Suite time: {suite.stem[4:]} {time.monotonic() - started:.1f}s")
    return passed


def _run_suite(command, suite, env, cases, native_backtrace, emit):
    with tempfile.TemporaryDirectory(prefix="mm-qml-") as folder:
        work = Path(folder)
        text = suite.read_text()
        if re.search(r"^import QtMultimedia\b", text, re.M):
            # Deterministic multimedia state stand-ins, only for the video suite.
            # Weather, GIFs and the settings UI run with the real Qt Quick types.
            source, imports = suite, QML_TESTS / "video-stubs"
        elif re.search(r'^import "\.\./\.\./(?:companion-shell|data)[/"]', text, re.M):
            # Keep storage suites' production imports and delayed FileView completion.
            source, imports = suite, prepare_imports(work / "imports")
        else:
            source, imports = prepare_component(suite, work)
        if re.search(r"^import QtQuick\.VirtualKeyboard\b", text, re.M):
            # Real pre-edit (input-method composition) events, without a keyboard window.
            if not virtual_keyboard_available(env):
                emit(f"[{suite.stem[4:]}]\nSKIP: Qt Virtual Keyboard is not installed")
                return not (cases or native_backtrace)
            env = dict(env, QT_IM_MODULE="qtvirtualkeyboard", QT_VIRTUALKEYBOARD_DESKTOP_DISABLE="1")
        invocation = [*command, "-input", str(source), "-import", str(imports), *cases]
        if native_backtrace:
            invocation = ["gdb", "--batch", "--return-child-result", "-ex", "set pagination off",
                          "-ex", "run", "-ex", "thread apply all bt", "--args",
                          *invocation, "-nocrashhandler"]
        try:
            result = subprocess.run(invocation,
                                    env=env, cwd=work, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    text=True, timeout=120)
        except subprocess.TimeoutExpired as error:
            emit(f"[{suite.stem[4:]}]\nFAIL: suite exceeded 120 seconds\n{error}")
            # TimeoutExpired captures bytes even in text mode. Retain the
            # last test/warning lines so a hang can be diagnosed without
            # raising the time limit or discarding the failure.
            output = error.stdout or ""
            if isinstance(output, bytes):
                output = output.decode("utf-8", errors="replace")
            if output:
                emit(output[-16000:].rstrip())
            return False
        # Preserve warning/test order to locate the specific failing action.
        output = result.stdout
        failures = inspect_result(result.returncode, output, cases)
        passed = not failures
        emit(f"[{suite.stem[4:]}]")
        if passed:
            # Tolerated Qt warnings stay in the log so a rise is visible.
            emit("\n".join(line for line in output.splitlines()
                           if line.startswith(("PASS", "Totals:")) or tolerated_warning(line)))
        else:
            emit(output.rstrip() or "Qt Quick Test returned no output.")
            for failure in failures:
                emit("FAIL: " + failure)
        return passed


def available_cpus():
    try:
        return len(os.sched_getaffinity(0))
    except (AttributeError, OSError):
        return os.cpu_count() or 1


def main():
    suites = sorted(QML_TESTS.glob("tst_*.qml"))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", action="append", choices=[p.stem[4:] for p in suites],
                        help="Run a named suite; repeat to select several.")
    parser.add_argument("--require-runtime", action="store_true",
                        help="Fail instead of skipping when a working Qt 6 runtime is unavailable.")
    parser.add_argument("--case", action="append", default=[], metavar="TestCase::test_function",
                        help="Run named functions in exactly one --suite; repeat for multiple cases.")
    parser.add_argument("--native-backtrace", action="store_true",
                        help="Run an explicit suite or selected cases under gdb; never masks the test result.")
    parser.add_argument("--jobs", type=int, default=0, metavar="N",
                        help="Run up to N suites at once (default: available CPUs; 1 runs them in order).")
    args = parser.parse_args()
    if args.jobs < 0:
        parser.error("--jobs must be 0 (automatic) or a positive number")
    if args.case and (not args.suite or len(args.suite) != 1 or not all(map(valid_case, args.case))):
        parser.error("--case requires exactly one --suite and TestCase::test_function names")
    if args.native_backtrace and (not args.suite or len(args.suite) != 1 or not shutil.which("gdb")):
        parser.error("--native-backtrace requires exactly one --suite and gdb")
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software")
    command = runner_command(env)
    if not command:
        print("실패: Qt 6 테스트 런타임을 찾을 수 없습니다." if args.require_runtime
              else "건너뜀: Qt 6 테스트 런타임을 찾을 수 없습니다.")
        return int(args.require_runtime)
    selected = [suite for suite in suites if not args.suite or suite.stem[4:] in args.suite]
    if not selected:
        print("FAIL: no QML suites were discovered.")
        return 1
    # Every suite already runs in its own process and temporary folder, so
    # independent suites can share the machine. Targeted and gdb runs stay
    # serial; reports are printed in suite order as each one is ready.
    jobs = 1 if args.case or args.native_backtrace else (args.jobs or available_cpus())
    def collect(suite):
        report = []
        passed = run_suite(command, suite, env, args.case, args.native_backtrace, emit=report.append)
        return passed, report

    with ThreadPoolExecutor(max_workers=max(1, min(jobs, len(selected)))) as pool:
        pending = [pool.submit(collect, suite) for suite in selected]
        results = []
        tolerated = 0
        for future in pending:
            passed, report = future.result()
            if report:
                print("\n".join(report), flush=True)
            results.append(passed)
            tolerated += sum(tolerated_warning(line) for entry in report for line in entry.splitlines())
    print(f"Suites: {sum(results)} passed, {len(results) - sum(results)} failed, {len(results)} discovered")
    # Known Qt-internal race (see qml_test_result.py); counted, never hidden.
    print(f"Tolerated Qt warnings: {tolerated} ({TOLERATED_QT_WARNING})")
    return int(not all(results))


if __name__ == "__main__":
    sys.exit(main())
