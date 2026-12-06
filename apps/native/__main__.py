"""Run a single independent QML application; no shell process required."""
import argparse
import sys

from .core import FLAVOURS, ROOT, shell_preferences
from .native_package import installed_bundle_guard


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app", choices=("calculator", "gallery", "notes", "processes"))
    parser.add_argument("--flavour", choices=FLAVOURS)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--dark", action="store_true")
    modes.add_argument("--light", action="store_true")
    parser.add_argument("--radius", type=int, choices=range(8, 41), metavar="8..40")
    parser.add_argument("--reduced-motion", action="store_true")
    parser.add_argument("--ai-demo", action="store_true", help="show offline calculator proposal demo")
    options = parser.parse_args(argv)
    try:
        with installed_bundle_guard(ROOT):
            return _run(options)
    except BlockingIOError:
        print("설치 또는 업데이트 중입니다. 완료 후 다시 실행하세요.", file=sys.stderr)
        return 1


def _run(options):
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtCore import Qt
    from PySide6.QtQuickControls2 import QQuickStyle
    from .host import make_host, create_engine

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
    host = make_host(options.app, ai_demo=options.ai_demo, **preferences)
    host.follow_shell(overrides=overrides)
    engine, url = create_engine(options.app, host)
    engine.load(url)
    if not engine.rootObjects():
        return 1
    try:
        return app.exec()
    finally:
        if options.app == "notes":
            host.close_store()
        elif options.app == "processes":
            host.closeMonitor()


if __name__ == "__main__":
    sys.exit(main())
