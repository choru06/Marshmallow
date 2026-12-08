"""Run a single independent QML application; no shell process required."""
import argparse
from importlib import import_module
import sys
from pathlib import Path

sys.dont_write_bytecode = True
from .native_package import installed_bundle_guard

MULTIMEDIA_RUNTIME = ("PySide6.QtMultimedia", "PySide6-Addons==6.12.1")
OPTIONAL_RUNTIME = {
    "video": (MULTIMEDIA_RUNTIME,),
    "music": (MULTIMEDIA_RUNTIME, ("mutagen", "mutagen==1.47.0"), ("PIL.Image", "Pillow==12.3.0")),
    "reference": (("PIL.Image", "Pillow==12.3.0"),),
    "pdf": (("pypdfium2", "pypdfium2==5.8.0"), ("PIL.Image", "Pillow==12.3.0")),
}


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
    parser.add_argument("app", choices=("clipboard", "calculator", "gallery", "notes", "processes", "files", "compat",
                                                "calendar", "tasks", "video", "music", "reader", "archive", "reference", "disk", "photos", "pdf"))
    parser.add_argument("--flavour", choices=FLAVOURS)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--dark", action="store_true")
    modes.add_argument("--light", action="store_true")
    parser.add_argument("--radius", type=int, choices=range(8, 41), metavar="8..40")
    parser.add_argument("--reduced-motion", action="store_true")
    parser.add_argument("--ai-demo", action="store_true", help="show offline calculator proposal demo")
    parser.add_argument("--check-runtime", action="store_true",
                        help="load the app QML, check warnings and exit")
    parser.add_argument("--app-id", help="open a registered compatibility app's launch plan")
    parser.add_argument("photo_path", nargs="?", help="local photo path (photos only)")
    options = parser.parse_intermixed_args(argv)
    if options.photo_path is not None and options.app != "photos":
        parser.error("사진 경로는 사진 앱 전용입니다.")
    if options.app_id is not None:
        from apps.compat.catalog import ID
        if options.app != "compat" or not ID.fullmatch(options.app_id):
            parser.error("--app-id는 호환 앱 센터의 등록 ID 전용입니다.")
    if options.check_runtime:
        if options.app in ("calendar", "tasks", "music", "reader", "reference"):
            from tempfile import TemporaryDirectory
            with TemporaryDirectory(prefix="mallow-native-check-") as tmp:
                path_option = "board_path" if options.app == "reference" else options.app + "_path"
                return _run(options, **{path_option: Path(tmp) / "private/store.sqlite3"})
        if options.app not in ("processes", "video", "archive", "clipboard", "disk", "photos", "pdf"):
            parser.error("--check-runtime은 작업 관리자, 캘린더, 할 일, 동영상, 음악, 리더, 압축, 레퍼런스, 클립보드, 디스크 공간, 사진, PDF 앱에서 지원합니다.")
    return _run(options)


def _run(options, **app_options):
    try:
        from PySide6.QtGui import QGuiApplication
        from PySide6.QtCore import Qt, QTimer, QUrl
        from PySide6.QtQuickControls2 import QQuickStyle
        from .host import make_host, create_engine, dispose_native_host
    except (ImportError, OSError) as error:
        print("PySide6 Qt Quick 런타임을 확인하세요: " + str(error), file=sys.stderr)
        return 1
    for module, package in OPTIONAL_RUNTIME.get(options.app, ()):
        try:
            import_module(module)
        except (ImportError, OSError):
            print(f"{options.app}: {module} 필요 (python -m pip install {package})", file=sys.stderr)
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
    host = make_host(options.app, ai_demo=options.ai_demo, compat_app_id=options.app_id,
                     **preferences, **app_options)
    engine = None
    try:
        if options.check_runtime and options.app in ("calendar", "tasks") and not host.planningBackup.available:
            print("계획 앱 저장소를 열지 못했습니다.", file=sys.stderr)
            return 1
        if options.check_runtime and (
            (options.app == "music" and not host.musicAvailable)
            or (options.app == "reader" and not host.readerAvailable)
            or (options.app == "reference" and not host.boardAvailable)
        ):
            print(f"{options.app}: 저장소를 열지 못했습니다.", file=sys.stderr)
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
            if options.photo_path is None:
                QTimer.singleShot(100, app.quit)
            else:
                # Wait for the startup photo worker and the resulting QML update.
                check_timer = QTimer()
                check_timer.setSingleShot(True)
                check_timer.timeout.connect(app.quit)

                def photo_finished():
                    if not host.busy:
                        check_timer.start(100)

                host.changed.connect(photo_finished)
                check_timer.start(10_000)
                photo_finished()
        result = app.exec()
        if options.check_runtime:
            if warnings:
                print("\n".join(warnings), file=sys.stderr)
                return 1
            if options.photo_path is not None and (host.busy or not host.ready):
                print("photos: " + host.status, file=sys.stderr)
                return 1
            if result == 0:
                print("runtime check: ok")
        return result
    finally:
        dispose_native_host(host, engine)


if __name__ == "__main__":
    sys.exit(main())
