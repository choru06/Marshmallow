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

    def _compact_pdf(self, scale=1.3, high_contrast=True):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / '한글 문서.pdf'
        self.host = make_host('pdf', reduced_motion=True,
                              appearance_settings={'textScale': scale, 'highContrast': high_contrast,
                                                   'reduceTransparency': high_contrast})
        engine, url = create_engine('pdf', self.host)
        warnings = []
        engine.warnings.connect(lambda errors: warnings.extend(e.toString() for e in errors))
        self.addCleanup(self.assertFalse, warnings, warnings)
        self.addCleanup(dispose_native_host, self.host, engine)
        engine.load(url)
        self.assertTrue(engine.rootObjects(), warnings)
        self.window = engine.rootObjects()[0]
        self.addCleanup(self.window.close)
        self.window.resize(320, 540)
        self.window.requestActivate()
        self.assertTrue(QTest.qWaitForWindowActive(self.window))
        self._settle_pdf()

    def _settle_pdf(self):
        for _ in range(250):
            if not self.host.busy:
                break
            QTest.qWait(20)
        self.assertFalse(self.host.busy)
        QTest.qWait(50)  # Deliver queued layout and focus changes.

    def _pdf_item(self, name):
        from PySide6.QtCore import QObject
        item = self.window.findChild(QObject, name)
        self.assertIsNotNone(item, name)
        return item

    def _open_fixture(self, count, size=(595, 842)):
        data = fixture(*[size] * count)
        self.path.write_bytes(data)
        self.host.openPdf(QUrl.fromLocalFile(str(self.path)), False)
        self._settle_pdf()
        self.assertEqual(self.host.count, count, self.host.status)
        self._wait_for_pdf_page()
        return data

    def _wait_for_pdf_page(self):
        canvas = self._pdf_item('pdfCanvas')
        for _ in range(250):
            if canvas.property('pageReady') and canvas.property('appliedUrl') == self.host.pageUrl:
                break
            QTest.qWait(20)
        self.assertTrue(canvas.property('pageReady'))
        self.assertEqual(canvas.property('appliedUrl'), self.host.pageUrl)
        self.assertGreater(self._pdf_item('pdfPageImage').property('sourceSize').width(), 1)
        return canvas

    def _in_pdf_view(self, item):
        from PySide6.QtCore import QRectF
        # Text fields report the glyph bounds; check the entire control instead.
        bounds = item.mapRectToScene(QRectF(0, 0, item.width(), item.height()))
        self.assertTrue(item.isVisible() and not bounds.isEmpty(), item.objectName())
        parent = item.parentItem()
        while parent is not None:
            if parent.clip() or parent == self.window.contentItem():
                clip = parent.mapRectToScene(parent.boundingRect())
                self.assertTrue(clip.adjusted(-0.5, -0.5, 0.5, 0.5).contains(bounds),
                                (item.objectName(), bounds, clip))
            parent = parent.parentItem()
        return bounds

    def _click_pdf(self, name):
        item = self._pdf_item(name)
        bounds = self._in_pdf_view(item)
        self.assertTrue(item.isEnabled(), name)
        self.assertGreaterEqual(min(item.width(), item.height()), self.host.theme['target'])
        QTest.mouseClick(self.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                         bounds.center().toPoint())
        self._settle_pdf()

    def test_compact_pdf_empty_error_and_single_page_reading(self):
        self._compact_pdf()
        navigation = ('pdfPages', 'pdfPageJump', 'pdfPageTotal', 'pdfPreviousPage', 'pdfNextPage')
        reading = ('pdfOrganize', 'pdfSearch', 'pdfSearchSubmit', 'pdfZoomOut', 'pdfFit',
                   'pdfZoomIn', 'pdfSaveCopy', 'pdfStatus')

        def check_empty():
            self.assertEqual(self.host.count, 0)
            self._in_pdf_view(self._pdf_item('pdfOpen'))
            self.assertTrue(self._pdf_item('pdfOpen').isEnabled())
            self._in_pdf_view(self._pdf_item('pdfEmptyStatus'))
            self.assertEqual(self._pdf_item('pdfEmptyStatus').property('text'), self.host.status)
            pending = [self.window.contentItem()]
            copies = 0
            while pending:
                item = pending.pop()
                copies += item.isVisible() and item.property('text') == self.host.status
                pending.extend(item.childItems())
            self.assertEqual(copies, 1)
            for name in (*navigation, *reading):
                self.assertFalse(self._pdf_item(name).isVisible(), name)

        check_empty()
        welcome = self.host.status
        self.path.write_bytes(b'not a PDF')
        self.host.openPdf(QUrl.fromLocalFile(str(self.path)), False)
        self._settle_pdf()
        self.assertNotEqual(self.host.status, welcome)
        check_empty()
        zoom_in = QKeySequence.keyBindings(QKeySequence.StandardKey.ZoomIn)[0]
        QTest.keySequence(self.window, zoom_in)
        self.assertEqual(self.window.property('zoom'), 1)

        self._open_fixture(1)
        self.assertFalse(self._pdf_item('pdfEmptyStatus').isVisible())
        for name in navigation:
            self.assertFalse(self._pdf_item(name).isVisible(), name)
        for name in (*reading, 'pdfCanvas', 'pdfPageImage'):
            self._in_pdf_view(self._pdf_item(name))
        height = self._pdf_item('pdfCanvas').height()
        QTest.keySequence(self.window, QKeySequence.keyBindings(QKeySequence.StandardKey.Find)[0])
        self.assertTrue(self._pdf_item('pdfSearch').hasActiveFocus())
        QTest.keySequence(self.window, zoom_in)
        self.assertEqual(self.window.property('zoom'), 1)
        self._click_pdf('pdfZoomIn')
        self.assertGreater(self.window.property('zoom'), 1)
        QTest.keySequence(self.window, QKeySequence.keyBindings(QKeySequence.StandardKey.ZoomOut)[0])
        self.assertEqual(self.window.property('zoom'), 1)
        self._click_pdf('pdfZoomIn')
        self._click_pdf('pdfFit')
        self.assertEqual(self.window.property('zoom'), 1)
        QTest.keySequence(self.window, zoom_in)
        self.assertGreater(self.window.property('zoom'), 1)
        QTest.keySequence(self.window, QKeySequence('Ctrl+0'))
        self.assertEqual(self.window.property('zoom'), 1)
        self._click_pdf('pdfOrganize')
        self._in_pdf_view(self._pdf_item('pdfSaveCopy'))
        self._in_pdf_view(self._pdf_item('pdfEditScroll'))
        self._click_pdf('pdfOrganize')
        self._open_fixture(3)
        for name in navigation:
            self._in_pdf_view(self._pdf_item(name))
        self.assertLess(self._pdf_item('pdfCanvas').height(), height)

        # Replacing a multi-page document must release hidden field focus.
        field = self._pdf_item('pdfPageJump')
        field.forceActiveFocus(Qt.FocusReason.TabFocusReason)
        self.assertTrue(field.hasActiveFocus())
        QTest.keySequence(self.window, zoom_in)
        self.assertEqual(self.window.property('zoom'), 1)
        self._open_fixture(1)
        self.assertFalse(field.isVisible())
        self.assertFalse(field.hasActiveFocus())
        QTest.keySequence(self.window, zoom_in)
        self.assertGreater(self.window.property('zoom'), 1)

        # A focused thumbnail is destroyed when its strip disappears.
        self._click_pdf('pdfFit')
        self._open_fixture(14)
        self.host.select(13)
        self._wait_for_pdf_page()
        strip = self._pdf_item('pdfPages')
        thumb = strip.property('currentItem')
        self.assertIsNotNone(thumb)
        thumb.forceActiveFocus(Qt.FocusReason.TabFocusReason)
        self.assertTrue(thumb.hasActiveFocus())
        self._open_fixture(1)
        self.assertFalse(strip.isVisible())
        self.assertIsNotNone(self.window.activeFocusItem())
        self._in_pdf_view(self.window.activeFocusItem())
        QTest.keySequence(self.window, zoom_in)
        self.assertGreater(self.window.property('zoom'), 1)

    def test_compact_pdf_edit_tools_follow_tab_backtab_and_resize(self):
        self._compact_pdf()
        data = self._open_fixture(3)
        self._click_pdf('pdfOrganize')
        self.assertTrue(self.window.property('organize'))
        # Make both move directions and both history actions available.
        self.host.select(1)
        self.host.rotate()
        self.host.rotate()
        self.host.undo()
        self._settle_pdf()
        self.assertTrue(self.host.dirty)
        start = self._pdf_item('pdfOpen')
        for modifier in (Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.ShiftModifier):
            start.forceActiveFocus(Qt.FocusReason.TabFocusReason)
            pending = {'pdfMoveEarlier', 'pdfMoveLater', 'pdfRotate', 'pdfAppend', 'pdfExtract',
                       'pdfRemove', 'pdfUndo', 'pdfRedo', 'pdfRangeExtract', 'pdfMoveTo', 'pdfSaveCopy'}
            for _ in range(48):
                QTest.keyClick(self.window, Qt.Key.Key_Tab, modifier)
                item = self.window.activeFocusItem()
                self.assertIsNotNone(item)
                if item == start:
                    break
                if item.objectName() not in pending:
                    continue
                self._settle_pdf()
                self.assertTrue(item.hasActiveFocus())
                self._in_pdf_view(item)
                self.assertGreaterEqual(min(item.width(), item.height()), self.host.theme['target'])
                pending.remove(item.objectName())
                if item.objectName() == 'pdfMoveTo':
                    for size in ((720, 600), (320, 540)):
                        self.window.resize(*size)
                        self._settle_pdf()
                        self.assertTrue(item.hasActiveFocus())
                        self._in_pdf_view(item)
                        self._in_pdf_view(self._pdf_item('pdfSaveCopy'))
                if not pending:
                    break
            self.assertFalse(pending, (modifier, pending))
        self._click_pdf('pdfSaveCopy')
        self.assertTrue(self.window.property('modalActive'))
        self.assertEqual(self.window.property('approvedPage'), self.host.pageUrl)
        self.assertFalse(self.window.property('extractPage'))
        QTest.keySequence(self.window, QKeySequence.keyBindings(QKeySequence.StandardKey.ZoomIn)[0])
        self.assertEqual(self.window.property('zoom'), 1)
        QTest.keyClick(self.window, Qt.Key.Key_Escape)
        self._settle_pdf()
        self.assertFalse(self.window.property('modalActive'))
        self.assertTrue(self.host.dirty)
        self.host.undo()
        self.assertFalse(self.host.dirty)
        self.assertEqual(self.path.read_bytes(), data)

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

    def _resize_pdf_page(self, canvas, width, height):
        self.window.resize(width, height)
        self._settle_pdf()
        # Both axes can change again as Qt Quick relays out the thumbnail strip.
        for _ in range(100):
            QTest.qWait(20)
            if (canvas.property('appliedWidth') == canvas.width()
                    and canvas.property('appliedHeight') == canvas.height()):
                break
        self.assertEqual((self.window.width(), self.window.height()), (width, height))
        self.assertEqual(canvas.property('appliedWidth'), canvas.width())
        self.assertEqual(canvas.property('appliedHeight'), canvas.height())
        self.assertTrue(canvas.property('pageReady'))
        self._in_pdf_view(canvas)

    def _check_pdf_reflow(self, scale, high_contrast, anchor):
        self._compact_pdf(scale=scale, high_contrast=high_contrast)
        original = self._open_fixture(14)
        self.window.resize(1100, 760)
        self._settle_pdf()
        strip = self._pdf_item('pdfPages')
        canvas = self._pdf_item('pdfCanvas')
        image = self._pdf_item('pdfPageImage')

        self._click_pdf('pdfPageJump')
        QTest.keySequence(self.window, QKeySequence.keyBindings(QKeySequence.StandardKey.SelectAll)[0])
        QTest.keyClick(self.window, Qt.Key.Key_1)
        QTest.keyClick(self.window, Qt.Key.Key_4)
        QTest.keyClick(self.window, Qt.Key.Key_Return)
        self._wait_for_pdf_page()
        self.assertEqual(self.host.index, 13)
        selected = self.host.pageUrl
        self.window.setProperty('zoom', 2.5)
        self._settle_pdf()
        canvas.setProperty('contentY', image.height() * anchor - canvas.height() / 2)

        for editing in (False, True):
            if editing:
                self._click_pdf('pdfOrganize')
            self.assertEqual(self.window.property('organize'), editing)
            for width, height in ((1100, 760), (720, 540), (719, 540), (320, 540),
                                  (390, 700), (840, 660), (320, 600), (1100, 760)):
                with self.subTest(editing=editing, size=(width, height)):
                    self._resize_pdf_page(canvas, width, height)
                    self.assertEqual((self.host.index, self.host.pageUrl), (13, selected))
                    self.assertFalse(self.host.dirty)
                    self.assertEqual(self.window.property('zoom'), 2.5)
                    with self.subTest(control='thumbnail'):
                        self.assertEqual(strip.property('currentIndex'), 13)
                        thumb = strip.property('currentItem')
                        self.assertIsNotNone(thumb)
                        self.assertTrue(thumb.property('checked'))
                        self._in_pdf_view(thumb)
                        bounds = self._in_pdf_view(strip)
                        viewport = canvas.mapRectToScene(canvas.boundingRect())
                        if width >= 720:
                            self.assertLessEqual(bounds.right(), viewport.left())
                        else:
                            self.assertLessEqual(bounds.bottom(), viewport.top())
                        self.assertGreaterEqual(min(thumb.width(), thumb.height()), self.host.theme['target'])
                    with self.subTest(control='reading position'):
                        self.assertGreater(image.height(), canvas.height())
                        # Measure the actual page beneath the viewport center, not a cached offset.
                        center = image.mapFromItem(canvas, canvas.boundingRect().center())
                        self.assertAlmostEqual(center.y() / image.height(), anchor, delta=0.01)

        # Browsing the strip must not force the selection back into view.
        strip.positionViewAtBeginning()
        self._settle_pdf()
        self.assertEqual(self.host.pageUrl, selected)
        first = next((item for item in strip.property('contentItem').childItems()
                      if item.property('index') == 0), None)
        self.assertIsNotNone(first)
        self._in_pdf_view(first)
        QTest.mouseClick(self.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                         first.mapToScene(first.boundingRect().center()).toPoint())
        self._wait_for_pdf_page()
        self.assertEqual((self.host.index, strip.property('currentIndex')), (0, 0))
        self.assertAlmostEqual(canvas.property('contentY'), 0, delta=1)
        self.assertFalse(self.host.dirty)
        self.assertEqual(self.path.read_bytes(), original)

    def test_pdf_last_thumbnail_and_reading_center_survive_reflow(self):
        self._check_pdf_reflow(scale=1.0, high_contrast=False, anchor=0.5)

    def test_pdf_large_text_keeps_off_center_position_across_strip_axis_change(self):
        self._check_pdf_reflow(scale=1.3, high_contrast=True, anchor=0.37)

    def test_pdf_landscape_pan_returns_after_temporary_fit(self):
        self._compact_pdf()
        original = self._open_fixture(14, size=(842, 595))
        canvas = self._pdf_item('pdfCanvas')
        image = self._pdf_item('pdfPageImage')
        self._resize_pdf_page(canvas, 320, 720)
        for _ in range(3):
            self._click_pdf('pdfZoomIn')
        self.assertEqual(self.window.property('zoom'), 2.5)
        self.assertGreater(image.width(), canvas.width())
        canvas.setProperty('contentX', image.width() * 0.37 - canvas.width() / 2)

        def reading_x():
            return image.mapFromItem(canvas, canvas.boundingRect().center()).x() / image.width()

        self.assertAlmostEqual(reading_x(), 0.37, delta=0.01)
        self._resize_pdf_page(canvas, 720, 540)
        self._resize_pdf_page(canvas, 719, 540)
        self._click_pdf('pdfOrganize')
        self._resize_pdf_page(canvas, 719, 540)
        self.assertLess(image.width(), canvas.width())
        self.assertAlmostEqual(reading_x(), 0.5, delta=0.01)
        self._click_pdf('pdfOrganize')
        self._resize_pdf_page(canvas, 320, 540)
        self._resize_pdf_page(canvas, 320, 720)
        self.assertAlmostEqual(reading_x(), 0.37, delta=0.01)
        self.assertEqual(self.host.index, 0)
        self.assertFalse(self.host.dirty)
        self.assertEqual(self.path.read_bytes(), original)
