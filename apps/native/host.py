"""Qt reference host. Shared by the launcher and integration tests."""
from pathlib import Path
from PySide6.QtCore import QObject, Property, Signal, Slot, QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from .core import calculate, theme_snapshot


class AppHost(QObject):
    themeChanged = Signal()

    def __init__(self, flavour="Strawberry", dark=False, radius=None, reduced_motion=False,
                 font_family="Sans Serif"):
        super().__init__()
        self._theme = theme_snapshot(flavour, dark, radius, reduced_motion)
        self._font_family = font_family

    @Property("QVariantMap", notify=themeChanged)
    def theme(self):
        return dict(self._theme, fontFamily=self._font_family)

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
            QGuiApplication.clipboard().setText(text)


def create_engine(app_name, host):
    """No global context property or shell dependency. Load after attaching diagnostics."""
    directory = Path(__file__).resolve().parent / "qml"
    filename = {"calculator": "Calculator.qml", "gallery": "Gallery.qml"}[app_name]
    engine = QQmlApplicationEngine()
    engine.addImportPath(str(directory))
    engine.setInitialProperties({"host": host})
    return engine, QUrl.fromLocalFile(str(directory / filename))
