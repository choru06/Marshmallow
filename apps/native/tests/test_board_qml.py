"""Real Qt Quick board interactions using private fixture data."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('QT_QUICK_BACKEND', 'software')
import tempfile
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
                self.assertTrue(host.renameBoard(board, '작업 보드', '레퍼런스 작업'))
                self.assertEqual(host.boardList[0]['name'], '레퍼런스 작업')
                source.unlink()
                host.refreshBoard()
                self.assertTrue(Path(host.boardCards[0]['source'].toLocalFile()).is_file())
                click('boardFit')
                window.resize(320, 700)
                QTest.qWait(100)
                self.assertEqual(host.boardCards[0]['groupName'], '캐릭터')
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
