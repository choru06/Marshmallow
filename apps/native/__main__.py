"""Run a single independent QML application; no shell process required."""
import argparse
import sys

from .core import FLAVOURS, ROOT, shell_preferences


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app", choices=("calculator", "gallery", "notes"))
    parser.add_argument("--flavour", choices=FLAVOURS)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--dark", action="store_true")
    modes.add_argument("--light", action="store_true")
    parser.add_argument("--radius", type=int, choices=range(8, 41), metavar="8..40")
    parser.add_argument("--reduced-motion", action="store_true")
    parser.add_argument("--ai-demo", action="store_true", help="show offline calculator proposal demo")
    options = parser.parse_args(argv)

    from PySide6.QtGui import QFontDatabase, QGuiApplication
    from PySide6.QtQuickControls2 import QQuickStyle
    from .host import make_host, create_engine

    QQuickStyle.setStyle("Basic")
    app = QGuiApplication([sys.argv[0]])
    app.setOrganizationName("Marshmallow")
    app.setApplicationName("Marshmallow " + options.app)
    app.setDesktopFileName("org.marshmallow." + options.app)
    family = ""
    for name in ("NanumSquareRoundR.ttf", "NanumSquareRoundB.ttf"):
        index = QFontDatabase.addApplicationFont(str(ROOT / "typography" / "rounded" / name))
        if index >= 0 and not family:
            families = QFontDatabase.applicationFontFamilies(index)
            family = families[0] if families else ""
    family = family or app.font().family()

    preferences = shell_preferences()
    if options.flavour is not None:
        preferences["flavour"] = options.flavour
    if options.dark or options.light:
        preferences["dark"] = options.dark
    if options.radius is not None:
        preferences["radius"] = options.radius
    if options.reduced_motion:
        preferences["reduced_motion"] = True
    host = make_host(options.app, font_family=family, ai_demo=options.ai_demo, **preferences)
    engine, url = create_engine(options.app, host)
    engine.load(url)
    if not engine.rootObjects():
        return 1
    try:
        return app.exec()
    finally:
        if options.app == "notes":
            host.close_store()


if __name__ == "__main__":
    sys.exit(main())
