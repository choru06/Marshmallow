"""Run a single independent QML application; no shell process required."""
import argparse
import sys
from pathlib import Path

sys.dont_write_bytecode = True
from .native_package import installed_bundle_guard


def main(argv=None):
    root = Path(__file__).resolve().parents[2]
    try:
        with installed_bundle_guard(root):
            return _main_locked(argv)
    except (BlockingIOError, FileNotFoundError) as error:
        print("설치 변경 중이거나 필요한 파일이 없습니다: " + str(error), file=sys.stderr)
        return 1


def _main_locked(argv):
    from .core import FLAVOURS

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app", choices=("calculator", "gallery", "notes", "processes", "files", "music"))
    parser.add_argument("--flavour", choices=FLAVOURS)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--dark", action="store_true")
    modes.add_argument("--light", action="store_true")
    parser.add_argument("--radius", type=int, choices=range(8, 41), metavar="8..40")
    parser.add_argument("--reduced-motion", action="store_true")
    parser.add_argument("--ai-demo", action="store_true", help="show offline calculator proposal demo")
    parser.add_argument("--check-runtime", action="store_true",
                        help="load task manager QML, check warnings and exit")
    options = parser.parse_args(argv)
    if options.check_runtime and options.app not in ("processes", "music"):
        parser.error("--check-runtime은 작업 관리자 및 음악 앱 전용입니다.")
    return _run(options)


def _run(options):
    try:
        from PySide6.QtGui import QGuiApplication
        from PySide6.QtCore import Qt, QTimer
        from PySide6.QtQuickControls2 import QQuickStyle
        from .host import make_host, create_engine
        if options.app == "music":
            import PySide6.QtMultimedia
            import mutagen
            import PIL
    except ImportError as error:
        print("PySide6 Qt Quick 런타임을 확인하세요: " + str(error), file=sys.stderr)
        return 1
    from .core import shell_preferences

    QQuickStyle.setStyle("Basic")
    app = QGuiApplication([sys.argv[0]])
    app.setOrganizationName("Marshmallow")
    app.setApplicationName("Marshmallow " + options.app)
    app.setDesktopFileName("org.marshmallow." + options.app)
    preferences = shell_preferences(system_dark=app.styleHints().colorScheme() == Qt.ColorScheme.Dark)
    overrides = {}
    if options.flavour is not None:
        overrides["flavour"] = options.flavour
    if options.dark or options.light:
        overrides["dark"] = options.dark
    if options.radius is not None:
        overrides["radius"] = options.radius
    if options.reduced_motion:
        overrides["reduced_motion"] = True
    preferences.update(overrides)
    from contextlib import ExitStack
    from tempfile import TemporaryDirectory
    with ExitStack() as stack:
        if options.check_runtime and options.app == "music":
            temporary = stack.enter_context(TemporaryDirectory(prefix="mallow-music-smoke-"))
            preferences["music_path"] = Path(temporary) / "private/library.sqlite3"
        return _run_host(options, app, QTimer, make_host, create_engine, preferences, overrides)


def _run_host(options, app, QTimer, make_host, create_engine, preferences, overrides):
    host = make_host(options.app, ai_demo=options.ai_demo, **preferences)
    try:
        if options.check_runtime and options.app == "music" and not host.musicAvailable:
            print("테스트용 음악 라이브러리를 열 수 없습니다.", file=sys.stderr)
            return 1
        host.follow_shell(overrides=overrides)
        engine, url = create_engine(options.app, host)
        warnings = []
        if options.check_runtime:
            engine.warnings.connect(lambda errors: warnings.extend(e.toString() for e in errors))
        engine.load(url)
        if not engine.rootObjects():
            return 1
        if options.check_runtime:
            QTimer.singleShot(100, app.quit)
        result = app.exec()
        if options.check_runtime:
            if warnings:
                print("\n".join(warnings), file=sys.stderr)
                return 1
            if result == 0:
                print("runtime check: ok")
        return result
    finally:
        if options.app == "notes":
            host.close_store()
        elif options.app == "processes":
            host.wait_for_monitor()
        elif options.app == "files":
            host.wait_for_scan()
        elif options.app == "music":
            host.close_music()


if __name__ == "__main__":
    sys.exit(main())
