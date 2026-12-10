"""Real Qt Quick board interactions using private fixture data."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('QT_QUICK_BACKEND', 'software')
import tempfile
from contextlib import closing
import sqlite3
import unittest
from pathlib import Path
from PIL import Image
from PySide6.QtCore import QPoint, QUrl, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtTest import QTest
from apps.native.host import make_host, create_engine, dispose_native_host


class BoardQmlTests(unittest.TestCase):
    def test_import_drag_group_resize_and_reopen(self):
        app = QGuiApplication.instance()
        if app is None:
            QQuickStyle.setStyle('Basic')
            app = QGuiApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / 'sample.png'
            Image.new('RGB', (320, 240), 'red').save(source)
            host = make_host('reference', board_path=root / 'private/boards.sqlite3', reduced_motion=True)
            engine, url = create_engine('reference', host)
            warnings = []
            engine.warnings.connect(lambda errors: warnings.extend(e.toString() for e in errors))
            engine.load(url)
            self.assertTrue(engine.rootObjects(), warnings)
            window = engine.rootObjects()[0]
            window.resize(1100, 760)
            window.show()
            QTest.qWait(150)

            def item(name):
                pending = [window.contentItem()]
                while pending:
                    candidate = pending.pop()
                    if candidate.objectName() == name:
                        return candidate
                    pending.extend(candidate.childItems())
                self.fail('missing visual item ' + name)

            def point(name):
                control = item(name)
                pos = control.mapToScene(control.boundingRect().center())
                return QPoint(round(pos.x()), round(pos.y()))

            def click(name):
                QTest.mouseClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point(name))
                QTest.qWait(60)

            try:
                click('boardNew')
                item('boardName').setProperty('text', '작업 보드')
                click('confirmButton')
                board = host.activeBoard
                self.assertTrue(board)
                self.assertFalse(host.importBoardImages(board, [QUrl('https://example.invalid/image.png')]))
                self.assertTrue(host.importBoardImages(board, [QUrl.fromLocalFile(str(source))]))
                for _ in range(100):
                    if not host.boardBusy:
                        break
                    QTest.qWait(50)
                self.assertFalse(host.boardBusy)
                QTest.qWait(100)
                self.assertEqual(len(host.boardCards), 1)
                old = host.boardCards[0]
                from shiboken6 import isValid
                first_card = item('referenceCard0')
                start = point('referenceCard0')
                end = start + QPoint(48, 32)
                QTest.mousePress(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start)
                QTest.mouseMove(window, end, 80)
                QTest.mouseRelease(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, end)
                QTest.qWait(100)
                moved = host.boardCards[0]
                # A local metadata edit must not re-fetch immutable previews.
                trace = []
                host._store.db.set_trace_callback(trace.append)
                try:
                    host.refreshBoard()
                finally:
                    host._store.db.set_trace_callback(None)
                self.assertFalse(any('SELECT id,preview FROM' in sql for sql in trace))
                cached = Path(host.boardCards[0]['source'].toLocalFile())
                raw = cached.read_bytes()
                cached.unlink()
                host.refreshBoard()
                self.assertEqual(cached.read_bytes(), raw)
                self.assertGreater(moved['x'], old['x'])
                self.assertGreater(moved['y'], old['y'])
                self.assertTrue(isValid(first_card))
                self.assertIs(item('referenceCard0'), first_card)
                item('boardGroup').setProperty('text', '캐릭터')
                click('boardApplyGroup')
                self.assertEqual(host.boardCards[0]['groupName'], '캐릭터')
                click('boardGrow')
                self.assertEqual(host.boardCards[0]['size'], 280)
                self.assertIs(item('referenceCard0'), first_card)
                second = root / 'other.png'
                Image.new('RGB', (240, 320), 'blue').save(second)
                self.assertTrue(host.importBoardImages(board, [QUrl.fromLocalFile(str(second))]))
                for _ in range(100):
                    if not host.boardBusy:
                        break
                    QTest.qWait(50)
                self.assertFalse(host.boardBusy)
                self.assertEqual(len(host.boardCards), 2)
                self.assertIs(item('referenceCard0'), first_card)
                second_card = item('referenceCard1')
                before = [(r['x'], r['y']) for r in host.boardCards]
                click('boardLayout')
                click('confirmButton')
                arranged = [(r['x'], r['y']) for r in host.boardCards]
                self.assertNotEqual(arranged, before)
                self.assertEqual(arranged[0][1], arranged[1][1])
                self.assertIs(item('referenceCard0'), first_card)
                self.assertIs(item('referenceCard1'), second_card)
                self.assertTrue(host.canUndoLayout)
                QTest.keyClick(window, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
                QTest.qWait(60)
                self.assertEqual([(r['x'], r['y']) for r in host.boardCards], before)
                self.assertTrue(host.canRedoLayout)
                QTest.keyClick(window, Qt.Key.Key_Z,
                               Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
                QTest.qWait(60)
                self.assertEqual([(r['x'], r['y']) for r in host.boardCards], arranged)
                self.assertIs(item('referenceCard0'), first_card)
                self.assertIs(item('referenceCard1'), second_card)
                click('boardLayout')
                selector = item('boardLayoutMode')
                selector.setProperty('currentIndex', 5)
                self.assertEqual(selector.property('currentValue'), 'right')
                click('confirmButton')
                aligned = host.boardCards
                self.assertEqual(aligned[0]['x'] + aligned[0]['size'], aligned[1]['x'] + aligned[1]['size'])
                self.assertEqual([r['y'] for r in aligned], [y for _, y in arranged])
                QTest.keyClick(window, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
                QTest.qWait(60)
                self.assertEqual([(r['x'], r['y']) for r in host.boardCards], arranged)
                self.assertTrue(host.renameBoard(board, '작업 보드', '레퍼런스 작업'))
                self.assertEqual(host.boardList[0]['name'], '레퍼런스 작업')
                source.unlink()
                host.refreshBoard()
                self.assertTrue(Path(host.boardCards[0]['source'].toLocalFile()).is_file())
                click('boardFit')
                window.resize(320, 700)
                QTest.qWait(100)
                self.assertEqual(host.boardCards[0]['groupName'], '캐릭터')
                # Fit must include cards at opposite canvas edges on a narrow window.
                row = host.boardCards[1]
                self.assertTrue(host.editBoardCard(row['id'], row['revision'],
                                                   4096-row['size'], 4096-row['size'],
                                                   row['size'], row['groupName']))
                QTest.qWait(50)
                click('boardFit')
                view = item('boardViewport')
                self.assertLess(window.property('zoom'), 0.15)
                for card in (first_card, second_card):
                    start = card.mapToItem(view, card.boundingRect().topLeft())
                    end = card.mapToItem(view, card.boundingRect().bottomRight())
                    self.assertGreaterEqual(start.x(), -1)
                    self.assertGreaterEqual(start.y(), -1)
                    self.assertLessEqual(end.x(), view.width()+1)
                    self.assertLessEqual(end.y(), view.height()+1)
                # The selected-card control must show an edge card at a readable scale
                # without modifying the database. Navigation uses the filtered order.
                window.resize(1100, 760)
                QTest.qWait(100)
                window.setProperty('selectedId', host.boardCards[0]['id'])
                QTest.qWait(60)
                click('boardNextCard')
                self.assertEqual(window.property('selectedId'), host.boardCards[1]['id'])
                self.assertFalse(item('boardNextCard').isEnabled())
                self.assertGreater(window.property('zoom'), 0.15)
                start = second_card.mapToItem(view, second_card.boundingRect().topLeft())
                end = second_card.mapToItem(view, second_card.boundingRect().bottomRight())
                self.assertGreaterEqual(start.x(), -1)
                self.assertGreaterEqual(start.y(), -1)
                self.assertLessEqual(end.x(), view.width()+1)
                self.assertLessEqual(end.y(), view.height()+1)
                click('boardPreviousCard')
                self.assertEqual(window.property('selectedId'), host.boardCards[0]['id'])
                click('boardFitSelected')
                self.assertFalse(item('boardPreviousCard').isEnabled())
                self.assertEqual(host.boardCards[1]['x'], 4096-host.boardCards[1]['size'])
                window.setProperty('query', 'other.png')
                QTest.qWait(60)
                self.assertTrue(isValid(first_card))
                self.assertIs(item('referenceCard0'), first_card)
                self.assertFalse(first_card.isVisible())
                self.assertFalse(first_card.isEnabled())
                self.assertFalse(first_card.property('activeFocusOnTab'))
                self.assertTrue(second_card.isVisible())
                self.assertIs(item('referenceCard1'), second_card)
                self.assertFalse(item('boardFitSelected').isEnabled())
                click('boardNextCard')
                self.assertEqual(window.property('selectedId'), host.boardCards[1]['id'])
                window.setProperty('query', '')
                QTest.qWait(60)
                self.assertIs(item('referenceCard0'), first_card)
                self.assertTrue(first_card.isVisible())
                self.assertTrue(first_card.isEnabled())
                self.assertTrue(first_card.property('activeFocusOnTab'))
                self.assertIs(item('referenceCard1'), second_card)
                # Restore the saved arrangement for the reopen assertions.
                row = host.boardCards[1]
                self.assertTrue(host.editBoardCard(row['id'], row['revision'],
                                                   *arranged[1], row['size'], row['groupName']))
                # An external same-ID payload replacement must change the URL.
                from apps.native.board_core import preview_file
                old_url = Path(host.boardCards[0]['source'].toLocalFile())
                replacement = preview_file(second)[1]
                with closing(sqlite3.connect(root / 'private/boards.sqlite3', isolation_level=None)) as other:
                    other.execute('UPDATE cards SET preview=? WHERE id=?',
                                  (replacement, host.boardCards[0]['id']))
                host.refreshBoard()
                new_url = Path(host.boardCards[0]['source'].toLocalFile())
                self.assertNotEqual(new_url, old_url)
                self.assertEqual(new_url.read_bytes(), replacement)
                self.assertIs(item('referenceCard0'), first_card)
                self.assertFalse(warnings, warnings)
            finally:
                window.close()
                dispose_native_host(host, engine)
            reopened = make_host('reference', board_path=root / 'private/boards.sqlite3')
            try:
                self.assertTrue(reopened.selectBoard(board))
                self.assertEqual(reopened.boardList[0]['name'], '레퍼런스 작업')
                self.assertEqual(reopened.boardCards[0]['groupName'], '캐릭터')
                self.assertEqual([(r['x'], r['y']) for r in reopened.boardCards], arranged)
                self.assertTrue(Path(reopened.boardCards[0]['source'].toLocalFile()).is_file())
            finally:
                dispose_native_host(reopened)



class BoardPublicationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QGuiApplication.instance() or QGuiApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.host = make_host('reference', board_path=self.root / 'private/boards.sqlite3', reduced_motion=True)
        self.addCleanup(dispose_native_host, self.host)
        self.first = self.host._store.create('First')
        self.second = self.host._store.create('Second')
        self.a, self.b = self.root / 'a.png', self.root / 'b.png'
        Image.new('RGB', (40, 20), 'red').save(self.a)
        Image.new('RGB', (40, 20), 'blue').save(self.b)
        from apps.native.board_core import inspect_batch
        for board, source in ((self.first, self.a), (self.second, self.b)):
            rows, skipped = inspect_batch([str(source)])
            self.assertEqual(skipped, 0)
            self.host._store.add(board, rows)
        self.host._reload(self.first)

    def test_nested_board_selection_preserves_only_current_preview(self):
        host = self.host
        switches = []
        def changed():
            if host.activeBoard == self.first:
                switches.append(host.selectBoard(self.second))
        host.boardChanged.connect(changed)
        host._reload(self.first)
        self.assertEqual(switches, [True])
        self.assertEqual(host.activeBoard, self.second)
        paths = set(host._preview_paths.values())
        self.assertEqual(set(Path(host._temp.name).glob('*.jpg')), paths)
        self.assertEqual(len(paths), 1)
        with Image.open(next(iter(paths))) as preview:
            r, g, b = preview.getpixel((0, 0))
            self.assertGreater(b, r + 100)

    def test_import_publication_rejects_reentrant_board_switch_and_completion(self):
        host = self.host
        seen = []
        def changed():
            seen.append((host.boardBusy, host.selectBoard(self.second) if host.boardBusy else False))
            host._finish()
        host.boardChanged.connect(changed)
        self.assertTrue(host.importBoardImages(self.first, [QUrl.fromLocalFile(str(self.b))]))
        host._future.result(timeout=5)
        host._finish()
        self.assertEqual(seen, [(True, False)])
        self.assertEqual(host.activeBoard, self.first)
        self.assertEqual(len(host.boardCards), 2)
        self.assertEqual(len(host._store.cards(self.second)), 1)
        self.assertFalse(host.boardBusy)

    def test_rejected_import_is_not_decoded_on_retry(self):
        from threading import Thread
        from unittest.mock import patch
        from apps.native import board_host
        host = self.host
        with patch.object(board_host, 'inspect_batch', wraps=board_host.inspect_batch) as inspect:
            for error in (RuntimeError('thread'), OSError('thread')):
                with patch.object(Thread, 'start', side_effect=error):
                    self.assertFalse(host.importBoardImages(self.first, [QUrl.fromLocalFile(str(self.a))]))
                self.assertFalse(host.boardBusy)
                self.assertIn('다시 시도', host.boardStatus)
            self.assertTrue(host.importBoardImages(self.first, [QUrl.fromLocalFile(str(self.b))]))
            host._future.result(timeout=5)
            host._finish()
            inspect.assert_called_once_with([str(self.b)])
        self.assertEqual(len(host.boardCards), 2)

    def test_import_delivery_is_registered_before_status_observer_closes(self):
        host = self.host
        seen = []
        def changed():
            seen.append((host.boardBusy, host._completion._future is host._future))
            host.close_board()
        host.boardStateChanged.connect(changed)
        self.assertTrue(host.importBoardImages(self.first, [QUrl.fromLocalFile(str(self.b))]))
        self.assertEqual(seen, [(True, True)])
        self.assertFalse(host.boardBusy)


