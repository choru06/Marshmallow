"""Real Qt Quick offscreen smoke with actual key/click events."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_BACKEND", "software")
import unittest
from pathlib import Path
from PySide6.QtCore import QObject, Property, Signal, Slot, QUrl, Qt, QPoint
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickItem
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtTest import QTest
from apps.native.core import theme_snapshot, calculate


class Host(QObject):
    themeChanged = Signal()

    def __init__(self):
        super().__init__()
        self.value = theme_snapshot(reduced_motion=True)
        self.copied = ""

    @Property("QVariantMap", notify=themeChanged)
    def theme(self):
        return dict(self.value, fontFamily="Sans Serif")

    @Slot(str, bool, int, bool, result=bool)
    def selectTheme(self, flavour, dark, radius, reduced):
        self.value = theme_snapshot(flavour, dark, radius, reduced)
        self.themeChanged.emit()
        return True

    @Slot(str, result="QVariantMap")
    def calculate(self, expression):
        return calculate(expression)

    @Slot(str)
    def copyText(self, text):
        self.copied = text


class QmlTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        QQuickStyle.setStyle("Basic")
        cls.app = QGuiApplication.instance() or QGuiApplication([])
        cls.directory = Path(__file__).resolve().parents[1] / "qml"

    def load(self, name):
        self.host = Host()
        self.engine = QQmlApplicationEngine()
        self.engine.addImportPath(str(self.directory))
        self.warnings = []
        self.engine.warnings.connect(lambda errors: self.warnings.extend(e.toString() for e in errors))
        self.engine.setInitialProperties({"host": self.host})
        self.engine.load(QUrl.fromLocalFile(str(self.directory / name)))
        self.assertTrue(self.engine.rootObjects(), self.warnings)
        self.window = self.engine.rootObjects()[0]
        self.window.resize(320, 700)
        self.window.show()
        QTest.qWait(150)
        self.addCleanup(self.close)

    def close(self):
        self.window.close()
        self.engine.deleteLater()
        QTest.qWait(30)

    def item(self, name):
        found = self.window.findChild(QQuickItem, name)
        self.assertIsNotNone(found, name)
        return found

    def click(self, name):
        item = self.item(name)
        p = item.mapToScene(item.boundingRect().center())
        self.assertGreaterEqual(item.width(), 48)
        self.assertGreaterEqual(item.height(), 48)
        QTest.mouseClick(self.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(round(p.x()), round(p.y())))
        QTest.qWait(30)

    def test_calculator(self):
        self.load("Calculator.qml")
        field = self.item("expression")
        field.forceActiveFocus()
        for key in (Qt.Key.Key_0, Qt.Key.Key_Period, Qt.Key.Key_1, Qt.Key.Key_Plus,
                    Qt.Key.Key_0, Qt.Key.Key_Period, Qt.Key.Key_2):
            QTest.keyClick(self.window, key)
        self.assertEqual(field.property("text"), "0.1+0.2")
        QTest.keyClick(self.window, Qt.Key.Key_Return)
        QTest.qWait(30)
        self.assertEqual(self.item("result").property("text"), "0.3")
        self.click("copy")
        self.assertEqual(self.host.copied, "0.3")
        field.setProperty("text", "")
        self.click("key7")
        self.click("key+")
        self.click("key2")
        self.click("key=")
        self.assertEqual(self.item("result").property("text"), "9")
        field.setProperty("text", "1/0")
        field.forceActiveFocus()
        QTest.keyClick(self.window, Qt.Key.Key_Return)
        QTest.qWait(30)
        self.assertTrue(self.item("error").property("text"))
        self.assertFalse(self.item("copy").property("enabled"))
        self.assertFalse(self.warnings, self.warnings)

    def test_gallery(self):
        self.load("Gallery.qml")
        self.click("paletteMint")
        self.assertEqual(self.host.value["flavour"], "Mint")
        self.click("toggleDark")
        self.assertTrue(self.host.value["dark"])
        self.assertFalse(self.warnings, self.warnings)


if __name__ == "__main__":
    unittest.main()
