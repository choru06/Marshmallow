"""Native PDF Qt Quick smoke and safe export integration."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('QT_QUICK_BACKEND', 'software')
from pathlib import Path
import tempfile
import unittest

from PySide6.QtCore import QUrl, QPoint, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtTest import QTest
from apps.native.host import make_host, create_engine
from test_pdf_core import fixture


class PdfQtTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        QQuickStyle.setStyle('Basic')
        cls.app = QGuiApplication.instance() or QGuiApplication([])

    def test_document_edit_and_runtime(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'original.pdf'
            data = fixture((100, 200), (200, 300))
            path.write_bytes(data)
            host = make_host('pdf', reduced_motion=True)
            engine, url = create_engine('pdf', host)
            warnings = []
            engine.warnings.connect(lambda errors: warnings.extend(e.toString() for e in errors))
            engine.load(url)
            self.assertTrue(engine.rootObjects(), warnings)
            window = engine.rootObjects()[0]
            try:
                def settle():
                    for _ in range(250):
                        if not host.busy:
                            break
                        QTest.qWait(20)
                    self.assertFalse(host.busy)
                    QTest.qWait(80)

                host.openPdf(QUrl.fromLocalFile(str(path)), False)
                settle()
                self.assertEqual(host.count, 2)
                def click(name):
                    pending = [window.contentItem()]
                    while pending:
                        item = pending.pop()
                        if item.objectName() == name:
                            self.assertGreaterEqual(item.width(), 48)
                            self.assertGreaterEqual(item.height(), 48)
                            point = item.mapToScene(item.boundingRect().center())
                            QTest.mouseClick(window, Qt.MouseButton.LeftButton,
                                             Qt.KeyboardModifier.NoModifier,
                                             QPoint(round(point.x()), round(point.y())))
                            QTest.qWait(50)
                            return
                        pending.extend(item.childItems())
                    self.fail("Missing button: " + name)

                click('pdfOrganize')
                click('pdfRotate')
                self.assertTrue(host.dirty)
                host.move(1)
                self.assertEqual(host.index, 1)
                self.assertTrue(host.dirty)
                host.undo()
                self.assertEqual(host.index, 0)
                host.undo()
                self.assertFalse(host.dirty)
                host.redo()
                host.redo()
                self.assertEqual(host.index, 1)
                self.assertTrue(host.dirty)
                self.assertTrue(host.validateRange('2,1'))
                self.assertFalse(host.validateRange('2,2'))
                extract = Path(directory) / 'extract.pdf'
                host.saveRange(QUrl.fromLocalFile(str(extract)), '2,1')
                settle()
                self.assertTrue(extract.exists())
                self.assertTrue(host.dirty)
                from pypdfium2 import PdfDocument
                with PdfDocument(str(extract)) as document:
                    self.assertEqual(len(document), 2)
                copy = Path(directory) / 'copy.pdf'
                host.saveCopy(QUrl.fromLocalFile(str(copy)), False)
                settle()
                self.assertTrue(copy.exists())
                self.assertFalse(host.dirty)
                host.undo()
                self.assertTrue(host.dirty)
                host.redo()
                self.assertFalse(host.dirty)
                host.saveCopy(QUrl.fromLocalFile(str(path)), False)
                settle()
                self.assertEqual(path.read_bytes(), data)
                for width in (320, 1000):
                    window.resize(width, 700)
                    QTest.qWait(100)
                self.assertFalse(warnings, warnings)
            finally:
                window.close()
                host.wait_for_pdf()
                engine.deleteLater()
                QTest.qWait(30)
