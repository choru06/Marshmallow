"""Native PDF Qt Quick smoke and safe export integration."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('QT_QUICK_BACKEND', 'software')
from pathlib import Path
import tempfile
import unittest

from PySide6.QtCore import QUrl, QPoint, Qt
from PySide6.QtGui import QGuiApplication, QKeySequence
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtTest import QTest
from apps.native.host import make_host, create_engine, dispose_native_host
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
                def item_named(name):
                    pending = [window.contentItem()]
                    while pending:
                        item = pending.pop()
                        if item.objectName() == name:
                            return item
                        pending.extend(item.childItems())
                    self.fail("Missing visual item: " + name)

                def click(name):
                    item = item_named(name)
                    self.assertGreaterEqual(item.width(), 48)
                    self.assertGreaterEqual(item.height(), 48)
                    point = item.mapToScene(item.boundingRect().center())
                    QTest.mouseClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                                     QPoint(round(point.x()), round(point.y())))
                    QTest.qWait(50)

                def standard_key(key):
                    QTest.keySequence(window, QKeySequence.keyBindings(key)[0])

                window.requestActivate()
                QTest.qWait(50)
                page_jump = item_named('pdfPageJump')
                page_jump.forceActiveFocus()
                standard_key(QKeySequence.StandardKey.SelectAll)
                QTest.keyClick(window, Qt.Key.Key_2)
                QTest.keyClick(window, Qt.Key.Key_Return)
                self.assertEqual(host.index, 1)
                host.select(0)

                click('pdfOrganize')
                click('pdfRotate')
                self.assertTrue(host.dirty)
                standard_key(QKeySequence.StandardKey.Find)
                search = window.activeFocusItem()
                self.assertEqual(search.property('placeholderText'), '문서 검색')
                QTest.keyClick(window, Qt.Key.Key_A)
                self.assertEqual(search.property('text'), 'a')
                standard_key(QKeySequence.StandardKey.Undo)
                self.assertEqual(search.property('text'), '')
                self.assertTrue(host.dirty)

                item_named('pdfRotate').forceActiveFocus()
                # Exercise all modifier-based desktop bindings. The dedicated
                # hardware Redo key has no printable input in QtTest.
                redos = [key for key in QKeySequence.keyBindings(QKeySequence.StandardKey.Redo)
                         if key[0].keyboardModifiers() != Qt.KeyboardModifier.NoModifier]
                self.assertTrue(redos)
                for redo in redos:
                    with self.subTest(redo=redo.toString()):
                        standard_key(QKeySequence.StandardKey.Undo)
                        self.assertFalse(host.dirty)
                        QTest.keySequence(window, redo)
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
                    total = item_named('pdfPageTotal')
                    self.assertTrue(total.isVisible())
                    self.assertEqual(total.property('text'), '/ 2')
                    self.assertEqual(page_jump.property('text'), '2')
                    self.assertGreaterEqual(page_jump.width(), 48)
                    self.assertGreaterEqual(page_jump.height(), 48)
                host.removePage()
                self.assertEqual(total.property('text'), '/ 1')
                self.assertEqual(page_jump.property('text'), '1')
                self.assertFalse(warnings, warnings)
            finally:
                window.close()
                dispose_native_host(host, engine)

    def test_search_navigation_uses_manually_selected_page(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'search.pdf'
            path.write_bytes(fixture(*[(100, 200)]*7))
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
                with patch('apps.native.pdf_host.search_pages', return_value=[1, 3, 5]):
                    host.search('fixture')
                    settle()
                self.assertEqual((host.index, host.matchPosition, host.matchCount), (1, 1, 3))
                for index, position, direction, expected, ordinal in (
                        (4, 0, 1, 5, 3), (4, 0, -1, 3, 2),
                        (3, 2, 1, 5, 3), (3, 2, -1, 1, 1),
                        (6, 0, 1, 1, 1), (0, 0, -1, 5, 3)):
                    host.select(index)
                    self.assertEqual(host.matchPosition, position)
                    host.nextMatch(direction)
                    self.assertEqual((host.index, host.matchPosition), (expected, ordinal))
                host.rotate()
                self.assertEqual((host.matchCount, host.matchPosition), (0, 0))
                self.assertFalse(warnings, warnings)
            finally:
                window.close()
                dispose_native_host(host, engine)
