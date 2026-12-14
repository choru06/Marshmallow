"""Run a single independent QML application; no shell process required."""
import argparse
from importlib import import_module
import sys
from pathlib import Path

sys.dont_write_bytecode = True
from .app_catalog import CATALOG, available_apps
from .bundle_guard import installed_bundle_guard


def main(argv=None, *, diagnostic=False):
    root = Path(__file__).resolve().parents[2]
    try:
        with installed_bundle_guard(root):
            return _main_locked(argv, root, diagnostic=diagnostic)
    except (BlockingIOError, FileNotFoundError) as error:
        print("설치 변경 중이거나 필요한 파일이 없습니다: " + str(error), file=sys.stderr)
        return 1


def _main_locked(argv, root, *, diagnostic=False):
    # Desktop entries use exactly one catalog id. Validate only its payload
    # and avoid constructing/parsing a full CLI for this common path. All
    # other invocations (including missing payloads) retain argparse errors.
    argv = sys.argv[1:] if argv is None else list(argv)
    # The registered photo desktop entry passes an absolute local path after
    # '--'. Keep ambiguous/option-like arguments on the full parser path.
    photo_path = (argv[2] if len(argv) == 3 and argv[:2] == ["photos", "--"]
                  and argv[2].startswith("/") else None)
    if len(argv) == 1 or photo_path is not None:
        selected = CATALOG.get(argv[0])
        if selected is not None and selected.is_available(root):
            return _run(argparse.Namespace(
                app=selected.id, list_apps=False, flavour=None, dark=False,
                light=False, radius=None, reduced_motion=False, ai_demo=False,
                check_runtime=False, app_id=None, photo_path=photo_path,
            ))

    from .core import FLAVOURS

    parser = argparse.ArgumentParser(description=__doc__)
    available = available_apps(root)
    parser.add_argument("app", nargs="?", choices=tuple(app.id for app in available))
    parser.add_argument("--list-apps", action="store_true", help="list bundled desktop apps without importing Qt")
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
    parser.add_argument("path", nargs="?", help="local photo (photos) or absolute directory path (files)")
    options = parser.parse_intermixed_args(argv)
    path = vars(options).pop("path")
    options.photo_path = path if options.app == "photos" else None
    if options.list_apps:
        if options.app is not None or options.app_id is not None:
            parser.error("--list-apps는 앱 이름이나 --app-id 없이 사용하세요.")
        for app in available:
            if app.menu:
                print(f"{app.id:12} 마시멜로 {app.ko}")
        return 0
    if options.app is None:
        parser.error("앱 이름을 입력하거나 --list-apps를 사용하세요.")
    if path is not None and options.app not in ("photos", "files"):
        parser.error("경로는 사진 앱과 파일 관리자에서만 사용할 수 있습니다.")
    if options.app_id is not None:
        from apps.compat.catalog import ID
        if options.app != "compat" or not ID.fullmatch(options.app_id):
            parser.error("--app-id는 호환 앱 센터의 등록 ID 전용입니다.")
    if options.check_runtime:
        if options.app in ("calendar", "tasks", "music", "reader", "reference", "fonts"):
            from tempfile import TemporaryDirectory
            with TemporaryDirectory(prefix="mallow-native-check-") as tmp:
                path_option = "board_path" if options.app == "reference" else options.app + "_path"
                return _run(options, **{path_option: Path(tmp) / "private/store.sqlite3"})
        if not diagnostic and options.app not in ("processes", "video", "archive", "clipboard", "disk", "photos", "pdf"):
            parser.error("--check-runtime은 작업 관리자, 캘린더, 할 일, 동영상, 음악, 리더, 압축, 레퍼런스, 클립보드, 디스크 공간, 사진, PDF, 글꼴 앱에서 지원합니다.")
    if options.app == "files" and path is not None:
        from .files_open import startup_directory
        try:
            directory = startup_directory(path)
        except (OSError, ValueError, RuntimeError):
            parser.error("존재하는 로컬 폴더의 절대 경로를 입력하세요.")
        return _run(options, files_start=directory)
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
    for module, package in CATALOG[options.app].optional:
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
    if options.app_id is None:
        from .app_catalog import artwork_path
        icon_file = artwork_path(Path(__file__).resolve().parents[2], options.app, "svg")
        if icon_file is not None:
            from PySide6.QtGui import QIcon
            app.setWindowIcon(QIcon(str(icon_file)))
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
    # A successful shell projection always contains appearance_settings.
    # Missing/invalid settings retain the existing independent startup path.
    host = make_host(options.app, ai_demo=options.ai_demo, compat_app_id=options.app_id,
                     prime_shell_snapshot="appearance_settings" in preferences, **preferences, **app_options)
    engine = None
    try:
        if options.check_runtime and options.app in ("calendar", "tasks") and not host.planningBackup.available:
            print("계획 앱 저장소를 열지 못했습니다.", file=sys.stderr)
            return 1
        if options.check_runtime and (
            (options.app == "notes" and not host.notesAvailable)
            or (options.app == "music" and not host.musicAvailable)
            or (options.app == "reader" and not host.readerAvailable)
            or (options.app == "reference" and not host.boardAvailable)
            or (options.app == "fonts" and not host.favoritesAvailable)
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
