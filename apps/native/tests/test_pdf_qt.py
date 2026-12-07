"""Native PDF Qt Quick smoke and safe export integration."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('QT_QUICK_BACKEND', 'software')
from pathlib import Path
import tempfile
import unittest

from PySide6.QtCore import QUrl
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
                host.rotate()
                host.move(1)
                self.assertEqual(host.index, 1)
                self.assertTrue(host.dirty)
                copy = Path(directory) / 'copy.pdf'
                host.saveCopy(QUrl.fromLocalFile(str(copy)), False)
                settle()
                self.assertTrue(copy.exists())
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
