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
                def item_named(name, visible_only=False):
                    pending = [window.contentItem()]
                    while pending:
                        item = pending.pop()
                        if item.objectName() == name and (not visible_only or item.isVisible()):
                            return item
                        pending.extend(item.childItems())
                    self.fail("Missing visual item: " + name)

                def click(name, visible_only=False):
                    item = item_named(name, visible_only)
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
                window.resize(1100, 760)
                canvas = item_named('pdfCanvas')
                for _ in range(250):
                    if canvas.property('pageReady') and canvas.property('paintedPageHeight') > 0:
                        break
                    QTest.qWait(20)
                self.assertTrue(canvas.property('pageReady'))
                window.setProperty('zoom', 2.0)
                QTest.qWait(100)
                h = canvas.property('paintedPageHeight')
                self.assertGreater(h, canvas.height())
                # The narrow portrait page needs no horizontal pan at this zoom.
                self.assertAlmostEqual(canvas.property('contentWidth'), canvas.width(), delta=1)
                canvas.setProperty('contentY', (h - canvas.height()) * 0.25)
                before = (canvas.property('contentY') + canvas.height() / 2) / h
                window.setProperty('zoom', 2.5)
                QTest.qWait(100)
                after = (canvas.property('contentY') + canvas.height() / 2) / canvas.property('paintedPageHeight')
                self.assertAlmostEqual(before, after, delta=0.01)
                window.resize(1000, 700)
                QTest.qWait(100)
                after_resize = (canvas.property('contentY') + canvas.height() / 2) / canvas.property('paintedPageHeight')
                self.assertAlmostEqual(before, after_resize, delta=0.01)
                host.select(1)
                for _ in range(250):
                    if canvas.property('appliedUrl') == host.pageUrl:
                        break
                    QTest.qWait(20)
                self.assertEqual(canvas.property('appliedUrl'), host.pageUrl)
                self.assertAlmostEqual(canvas.property('contentY'), 0, delta=1)
                host.select(0)
                window.setProperty('zoom', 1.0)
                QTest.qWait(100)
                page_jump = item_named('pdfPageJump')
                page_jump.forceActiveFocus()
                standard_key(QKeySequence.StandardKey.SelectAll)
                QTest.keyClick(window, Qt.Key.Key_2)
                QTest.keyClick(window, Qt.Key.Key_Return)
                self.assertEqual(host.index, 1)
                host.select(0)

                click('pdfOrganize')
                # Modal commands must not change the approved page behind the dialog.
                click('pdfRemove')
                QTest.keyClick(window, Qt.Key.Key_PageDown)
                QTest.qWait(50)
                self.assertEqual(host.index, 0)
                self.assertTrue(item_named('confirmButton', True).isEnabled())
                host.select(1)
                QTest.qWait(50)
                self.assertFalse(item_named('confirmButton', True).isEnabled())
                host.select(0)
                QTest.qWait(50)
                # Returning to the same page must not revive an old approval.
                self.assertFalse(item_named('confirmButton', True).isEnabled())
                click('confirmButton', True)
                self.assertEqual(host.count, 2)
                click('cancelButton', True)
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
                # Draft validation must not change the document status.
                status = host.status
                self.assertEqual(host.rangePageCount('2,1'), 2)
                self.assertEqual(host.rangePageCount('2,2'), 0)
                self.assertEqual(host.rangePageCount('마지막-1'), 2)
                self.assertEqual(host.rangePageCount('홀수,짝수'), 2)
                self.assertEqual(host.rangePageCount('짝수,2'), 0)
                self.assertEqual(host.status, status)
                click('pdfRangeExtract')
                field = item_named('pdfRange', True)
                confirm = item_named('confirmButton', True)
                self.assertTrue(confirm.isEnabled())
                field.setProperty('text', '2,2')
                QTest.qWait(50)
                self.assertFalse(confirm.isEnabled())
                self.assertIn('중복', item_named('pdfRangeFeedback', True).property('text'))
                click('confirmButton', True)
                self.assertTrue(field.isVisible())
                self.assertEqual(field.property('text'), '2,2')
                self.assertEqual(host.status, status)
                field.setProperty('text', '2, 1')
                QTest.qWait(50)
                self.assertTrue(confirm.isEnabled())
                self.assertIn('2개', item_named('pdfRangeFeedback', True).property('text'))
                click('cancelButton', True)
                self.assertFalse(field.isVisible())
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

    def test_discard_and_open_intents_follow_the_document_revision(self):
        from PySide6.QtCore import QObject
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'original.pdf'
            path.write_bytes(fixture((100, 200), (200, 300)))
            other = Path(directory) / 'other.pdf'
            other.write_bytes(fixture((300, 400)))
            host = make_host('pdf', reduced_motion=True)
            engine, url = create_engine('pdf', host)
            warnings = []
            engine.warnings.connect(lambda errors: warnings.extend(e.toString() for e in errors))
            engine.load(url)
            self.assertTrue(engine.rootObjects(), warnings)
            window = engine.rootObjects()[0]
            try:
                window.show()
                host.openPdf(QUrl.fromLocalFile(str(path)), False)
                for _ in range(250):
                    if not host.busy:
                        break
                    QTest.qWait(20)
                self.assertFalse(host.busy)
                self.assertEqual(host.count, 2)
                host.rotate()
                discard = window.findChild(QObject, 'pdfDiscardDialog')
                picker = window.findChild(QObject, 'pdfOpenDialog')
                self.assertIsNotNone(discard)
                self.assertIsNotNone(picker)
                self.assertFalse(window.close())
                QTest.qWait(50)
                self.assertTrue(discard.property('confirmationEnabled'))
                host.rotate()
                self.assertFalse(discard.property('confirmationEnabled'))
                # Even programmatic acceptance must not use a revoked lease.
                discard.accept()
                QTest.qWait(80)
                self.assertTrue(window.isVisible())
                self.assertTrue(host.dirty)

                window.openDocument(False)
                QTest.qWait(50)
                self.assertTrue(discard.property('confirmationEnabled'))
                discard.accept()
                host.rotate()
                QTest.qWait(80)
                self.assertFalse(picker.property('visible'))
                self.assertTrue(window.isVisible())
                self.assertEqual(host.count, 2)

                # A native picker can outlive a changed document. Selection
                # must not invoke openPdf with its earlier append permission.
                window.openDocument(True)
                QTest.qWait(50)
                self.assertTrue(picker.property('visible'))
                host.select(1)
                host.select(0)
                self.assertFalse(window.acceptOpenFile(QUrl.fromLocalFile(str(other))))
                self.assertFalse(host.busy)
                self.assertEqual(host.count, 2)
                picker.reject()
                QTest.qWait(80)
                self.assertFalse(window.close())
                QTest.qWait(50)
                self.assertTrue(discard.property('confirmationEnabled'))
                discard.accept()
                QTest.qWait(80)
                self.assertFalse(window.isVisible())
                self.assertFalse(warnings, warnings)
            finally:
                dispose_native_host(host, engine)

    def test_search_clear_does_not_erase_a_reentrant_worker_cache(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        from apps.native.pdf_core import SearchCache
        from apps.native.pdf_host import PdfHost

        cache = SearchCache()
        host = SimpleNamespace(busy=False, _pages=(object(),), _search_cache=cache,
                               changed=Mock())
        def start_other_search():
            host.busy = True
            cache.remember((0, 0), 'worker observation')
        host._clear_search = start_other_search
        PdfHost.search(host, '')
        self.assertEqual(cache.get((0, 0)), 'worker observation')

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
                # A new search starts at the reading page, then moves forward,
                # wrapping only when all matches precede the current page.
                for start, hits, expected, ordinal in (
                        (3, [1, 3, 5], 3, 2), (2, [1, 3, 5], 3, 2),
                        (4, [1, 3, 5], 5, 3), (6, [1, 3, 5], 1, 1),
                        (4, [], 4, 0), (0, [0], 0, 1)):
                    with self.subTest(start=start, hits=hits):
                        host.select(start)
                        selection_events = []
                        def observed_selection():
                            selection_events.append(host.index)
                        host.selectedChanged.connect(observed_selection)
                        try:
                            with patch('apps.native.pdf_host.search_pages', return_value=hits):
                                host.search('fixture')
                                settle()
                            self.assertEqual((host.index, host.matchPosition, host.matchCount),
                                             (expected, ordinal, len(hits)))
                            self.assertEqual(selection_events, [expected] if expected != start else [])
                        finally:
                            host.selectedChanged.disconnect(observed_selection)
                with patch('apps.native.pdf_host.search_pages', return_value=[1, 3, 5]):
                    host.search('fixture')
                    settle()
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
