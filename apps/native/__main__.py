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
    parser.add_argument("app", choices=("calculator", "gallery", "notes", "processes", "files", "photos", "pdf", "calendar", "tasks", "fonts", "disk", "clipboard", "reader", "video", "music", "reference", "archive"))
    parser.add_argument("--flavour", choices=FLAVOURS)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--dark", action="store_true")
    modes.add_argument("--light", action="store_true")
    parser.add_argument("--radius", type=int, choices=range(8, 41), metavar="8..40")
    parser.add_argument("--reduced-motion", action="store_true")
    parser.add_argument("--ai-demo", action="store_true", help="show offline calculator proposal demo")
    parser.add_argument("--check-runtime", action="store_true",
                        help="load supported app QML, check warnings and exit")
    parser.add_argument("photo_path", nargs="?", help="local photo path (photos only)")
    options = parser.parse_args(argv)
    if options.photo_path is not None and options.app != "photos":
        parser.error("사진 경로는 사진 앱 전용입니다.")
    if options.check_runtime and options.app not in ("processes", "photos", "pdf", "calendar", "tasks", "fonts", "disk", "clipboard", "reader", "video", "music", "reference", "archive"):
        parser.error("--check-runtime을 지원하지 않는 앱입니다.")
    stores = {"calendar": "calendar_path", "tasks": "tasks_path", "fonts": "fonts_path", "reader": "reader_path", "music": "music_path", "reference": "board_path"}
    if options.check_runtime and options.app in stores:
        from tempfile import TemporaryDirectory
        with TemporaryDirectory(prefix="mallow-native-check-") as tmp:
            return _run(options, **{stores[options.app]: Path(tmp) / "private/store.sqlite3"})
    return _run(options)


def _run(options, **app_options):
    try:
        from PySide6.QtGui import QGuiApplication
        from PySide6.QtCore import Qt, QTimer, QUrl
        from PySide6.QtQuickControls2 import QQuickStyle
        from .host import make_host, create_engine
    except ImportError as error:
        print("PySide6 Qt Quick 런타임을 확인하세요: " + str(error), file=sys.stderr)
        return 1
    from .core import shell_preferences
    from .app_runtime import require_app_runtime

    try:
        require_app_runtime(options.app)
    except ImportError as error:
        print("선택한 앱의 런타임을 확인하세요: " + str(error), file=sys.stderr)
        return 1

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
    try:
        host = make_host(options.app, ai_demo=options.ai_demo, **preferences, **app_options)
    except ImportError as error:
        print("선택한 앱의 런타임을 확인하세요: " + str(error), file=sys.stderr)
        return 1
    try:
        if options.check_runtime and options.app == "calendar" and not host.calendarAvailable:
            return 1
        if options.check_runtime and options.app == "tasks" and not host.tasksAvailable:
            return 1
        if options.check_runtime and options.app == "fonts" and not host.favoritesAvailable:
            return 1
        if options.check_runtime and options.app == "reader" and not host.readerAvailable:
            return 1
        if options.check_runtime and options.app == "music" and not host.musicAvailable:
            return 1
        if options.check_runtime and options.app == "reference" and not host.boardAvailable:
            return 1
        host.follow_shell(overrides=overrides)
        engine, url = create_engine(options.app, host)
        warnings = []
        if options.check_runtime:
            engine.warnings.connect(lambda errors: warnings.extend(e.toString() for e in errors))
        engine.load(url)
        if not engine.rootObjects():
            return 1
        if options.photo_path is not None:
            host.openFile(QUrl.fromLocalFile(str(Path(options.photo_path).absolute())))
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
        elif options.app == "photos":
            host.wait_for_photos()
        elif options.app == "pdf":
            host.wait_for_pdf()
        elif options.app == "calendar":
            host.close_calendar()
        elif options.app == "tasks":
            host.close_tasks()
        elif options.app == "fonts":
            host.close_fonts()
        elif options.app == "disk":
            host.close_disk()
        elif options.app == "clipboard":
            host.close_clipboard()
        elif options.app == "reader":
            host.close_reader()
        elif options.app == "music":
            host.close_music()
        elif options.app == "reference":
            host.close_board()
        elif options.app == "archive":
            host.close_archive()


if __name__ == "__main__":
    sys.exit(main())
