"""Run a single independent QML application; no shell process required."""
import argparse
import sys
from pathlib import Path

from .core import FLAVOURS, ROOT, theme_snapshot, calculate


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app", choices=("calculator", "gallery"))
    parser.add_argument("--flavour", choices=FLAVOURS, default="Strawberry")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--dark", action="store_true")
    modes.add_argument("--light", action="store_true")
    parser.add_argument("--radius", type=int, choices=range(8, 41), metavar="8..40")
    parser.add_argument("--reduced-motion", action="store_true")
    options = parser.parse_args(argv)

    from PySide6.QtCore import QObject, Property, Signal, Slot, QUrl
    from PySide6.QtGui import QFontDatabase, QGuiApplication
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtQuickControls2 import QQuickStyle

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

    class Host(QObject):
        themeChanged = Signal()

        def __init__(self):
            super().__init__()
            self._theme = theme_snapshot(options.flavour, options.dark, options.radius, options.reduced_motion)

        @Property("QVariantMap", notify=themeChanged)
        def theme(self):
            return dict(self._theme, fontFamily=family)

        @Slot(str, bool, int, bool, result=bool)
        def selectTheme(self, flavour, dark, radius, reduced_motion):
            try:
                new = theme_snapshot(flavour, dark, radius, reduced_motion)
            except (ValueError, KeyError, OSError):
                return False
            if new != self._theme:
                self._theme = new
                self.themeChanged.emit()
            return True

        @Slot(str, result="QVariantMap")
        def calculate(self, expression):
            return calculate(expression)

        @Slot(str)
        def copyText(self, text):
            if len(text) <= 256:
                app.clipboard().setText(text)

    host = Host()
    engine = QQmlApplicationEngine()
    directory = Path(__file__).resolve().parent / "qml"
    engine.addImportPath(str(directory))
    engine.setInitialProperties({"host": host})
    filename = {"calculator": "Calculator.qml", "gallery": "Gallery.qml"}[options.app]
    engine.load(QUrl.fromLocalFile(str(directory / filename)))
    if not engine.rootObjects():
        return 1
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
