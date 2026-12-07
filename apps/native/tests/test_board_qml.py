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
from apps.native.host import make_host, create_engine


class BoardQmlTests(unittest.TestCase):
    def test_import_drag_group_resize_and_reopen(self):
        QQuickStyle.setStyle('Basic')
        app = QGuiApplication.instance() or QGuiApplication([])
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
                start = point('referenceCard0')
                end = start + QPoint(48, 32)
                QTest.mousePress(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start)
                QTest.mouseMove(window, end, 80)
                QTest.mouseRelease(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, end)
                QTest.qWait(100)
                moved = host.boardCards[0]
                self.assertGreater(moved['x'], old['x'])
                self.assertGreater(moved['y'], old['y'])
                item('boardGroup').setProperty('text', '캐릭터')
                click('boardApplyGroup')
                self.assertEqual(host.boardCards[0]['groupName'], '캐릭터')
                click('boardGrow')
                self.assertEqual(host.boardCards[0]['size'], 280)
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
                engine.deleteLater()
                QTest.qWait(50)
                host.close_board()
