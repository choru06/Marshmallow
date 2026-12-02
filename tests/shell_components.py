#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Exercise shell components with real Qt Quick pointer and keyboard events.

Service stand-ins keep these checks independent of the caller's desktop. Qt 6's
native runner or PySide6 can run them; CI requires a runtime instead of skipping.
"""
from pathlib import Path
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
from qml_fixtures import prepare_imports

ROOT = Path(__file__).resolve().parents[1]
SHELL = ROOT / "companion-shell"
PARTS = ("Segmented.qml", "ListRow.qml", "AdjustRow.qml", "LevelBar.qml", "TouchButton.qml", "PressSurface.qml",
         "PointerPull.qml", "SurfaceShadow.qml", "MaterialSurface.qml", "MaterialDecoration.qml", "ShellGlyph.qml", "Mascot.qml", "Island.qml", "MediaState.qml",
         "TimerState.qml", "WidgetBoard.qml", "CalendarWidget.qml", "TasksWidget.qml", "TasksState.qml",
         "MediaCard.qml", "MediaArtwork.qml", "MediaSeekBar.qml", "WeatherWidget.qml", "design.js")
COMPONENT_SUITES = ("tst_components.qml", "tst_island.qml", "tst_widgets.qml", "tst_media.qml")
SETTINGS_SUITES = ("tst_settings.qml", "tst_timer_persistence.qml", "tst_controls.qml", "tst_focus_scroll.qml",
                  "tst_island_theme.qml", "tst_appearance.qml", "tst_planner_widgets.qml",
                  "tst_themes.qml", "tst_theme_lab.qml", "tst_app_lab.qml", "tst_app_lab_transport.qml", "tst_lab_integration.qml",
                  "tst_weather.qml", "tst_weather_scene.qml", "tst_wallpaper.qml")
VIDEO_SUITES = ("tst_wallpaper_video.qml",)


def runner_command():
    # Use the pinned Python Qt runtime in CI even if an older system Qt is installed.
    try:
        available = importlib.util.find_spec("PySide6.QtQuickTest") is not None
    except (ModuleNotFoundError, ImportError):
        available = False
    if available:
        return [sys.executable, "-c", "import sys; from PySide6.QtQuickTest import QUICK_TEST_MAIN; "
                "sys.exit(QUICK_TEST_MAIN('Marshmallow', sys.argv))"]
    # A bare qmltestrunner on PATH can be a Qt 5 wrapper whose executable is absent.
    for path in ("/usr/lib/qt6/bin/qmltestrunner", "/usr/lib64/qt6/bin/qmltestrunner",
                 shutil.which("qmltestrunner6")):
        if path and os.access(path, os.X_OK):
            return [path]
    return None


def run_suite(runner, test, imports, cwd, env):
    import_args = [value for path in imports for value in ("-import", str(path))]
    result = subprocess.run([*runner, "-input", str(test), *import_args],
                            env=env, cwd=cwd, text=True, capture_output=True, timeout=120)
    output = result.stdout + result.stderr
    lines = [line for line in output.splitlines()
             if line.startswith(("PASS", "FAIL", "Totals", "   Loc", "   Actual", "   Expected", "QWARN", "  "))]
    # Qt can emit a final binding warning after QtTest has detached its message
    # handler. Those file:/qrc: diagnostics do not carry the usual QWARN prefix.
    warnings = any(line.startswith(("QWARN", "file:", "qrc:")) for line in output.splitlines())
    print(test.name + ":")
    # Import errors and missing shared libraries occur before QtTest can print a
    # summary. Keep the complete traceback instead of retaining only its frames.
    print(output[-8000:] if "Totals:" not in output or result.returncode or warnings else "\n".join(lines[-45:]))
    # Loading and binding warnings are regressions, even when QtTest exits with zero.
    return result.returncode or (1 if "Totals:" not in output or warnings else 0)


def main():
    runner = runner_command()
    if not runner:
        print("건너뜀: Qt 6 qmltestrunner 또는 PySide6.QtQuickTest를 찾을 수 없습니다.")
        return 1 if "--require-runtime" in sys.argv else 0
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software")
    failed = False
    with tempfile.TemporaryDirectory(prefix="mm-qml-") as folder:
        work = Path(folder)
        (work / "shell").mkdir()
        for name in PARTS:
            shutil.copy2(SHELL / name, work / "shell" / name)
        shutil.copytree(SHELL / "icons", work / "shell/icons")
        weather = Path("data/plasma/wallpapers/org.marshmallow.lockscreen/contents/ui/weather")
        shutil.copytree(ROOT / weather, work / weather)
        for name in COMPONENT_SUITES:
            shutil.copy2(ROOT / "tests/qml" / name, work / name)
            failed |= run_suite(runner, work / name, [ROOT / "tests/qml/stubs"], work, env) != 0
        # These tests deliberately control FileView completion, including failures.
        settings_imports = prepare_imports(work / "settings-imports")
        for name in SETTINGS_SUITES:
            failed |= run_suite(runner, ROOT / "tests/qml" / name,
                                [settings_imports], work, env) != 0
        # Use deterministic multimedia state stand-ins only in the video suite.
        # Weather, GIFs and the settings UI run with the real Qt Quick types.
        for name in VIDEO_SUITES:
            failed |= run_suite(runner, ROOT / "tests/qml" / name,
                                [ROOT / "tests/qml/video-stubs"], work, env) != 0
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
