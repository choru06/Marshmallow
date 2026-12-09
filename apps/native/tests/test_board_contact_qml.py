"""Actual reference-card contact, with external zoom/metadata interruptions."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_BACKEND", "software")
import tempfile
import unittest
from pathlib import Path
from PIL import Image
from PySide6.QtCore import QPoint, QUrl, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtTest import QTest
from apps.native.host import make_host, create_engine, dispose_native_host


class ReferenceContactTests(unittest.TestCase):
    def test_contact_retires_on_coordinate_and_revision_change(self):
        app = QGuiApplication.instance()
        if app is None:
            QQuickStyle.setStyle("Basic")
            app = QGuiApplication([])
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            image = root / "contact.png"
            Image.new("RGB", (320, 240), "#ad5268").save(image)
            host = make_host("reference", board_path=root / "private/boards.sqlite3",
                             reduced_motion=False,
                             appearance_settings={"graphicsQuality":"detail","graphicsOnBattery":False,
                                                  "glossStrength":60,"textureStrength":45})
            engine, url = create_engine("reference", host)
            warnings = []
            engine.warnings.connect(lambda errors: warnings.extend(e.toString() for e in errors))
            engine.load(url)
            self.assertTrue(engine.rootObjects(), warnings)
            window = engine.rootObjects()[0]
            window.resize(1100, 760)
            window.show()
            window.requestActivate()
            QTest.qWait(150)

            def item(name):
                pending = [window.contentItem()]
                while pending:
                    candidate = pending.pop()
                    if candidate.objectName() == name:
                        return candidate
                    pending.extend(candidate.childItems())
                self.fail("missing visual item " + name)

            def point(card):
                pos = card.mapToScene(card.boundingRect().center())
                return QPoint(round(pos.x()), round(pos.y()))

            try:
                self.assertTrue(host.createBoard("Contact"))
                board = host.activeBoard
                self.assertTrue(host.importBoardImages(board,[QUrl.fromLocalFile(str(image))]))
                for _ in range(100):
                    if not host.boardBusy:
                        break
                    QTest.qWait(50)
                self.assertFalse(host.boardBusy)
                QTest.qWait(100)
                card = item("referenceCard0")
                light = item("referenceContactLight")
                self.assertFalse(light.isVisible())
                for change in ("zoom", "revision"):
                    before = host.boardCards[0]
                    start = point(card)
                    end = start + QPoint(32, 20)
                    QTest.mousePress(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start)
                    try:
                        self.assertTrue(card.property("contactActive"))
                        self.assertTrue(window.property("dragging"))
                        self.assertTrue(light.isVisible())
                        QTest.mouseMove(window, end, 50)
                        self.assertGreater(card.property("offsetX"), 0)
                        if change == "zoom":
                            window.setProperty("zoom", .85)
                        else:
                            self.assertTrue(host.editBoardCard(before["id"],before["revision"],
                                before["x"]+1,before["y"],before["size"],before["groupName"]))
                        QTest.qWait(30)
                        self.assertFalse(card.property("contactActive"))
                        self.assertFalse(window.property("dragging"))
                        self.assertEqual(card.property("offsetX"), 0)
                        self.assertFalse(light.isVisible())
                        expected = host.boardCards[0]
                    finally:
                        QTest.mouseRelease(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, end)
                    QTest.qWait(60)
                    self.assertEqual(host.boardCards[0], expected)
                self.assertFalse(warnings, warnings)
            finally:
                window.close()
                dispose_native_host(host,engine)
