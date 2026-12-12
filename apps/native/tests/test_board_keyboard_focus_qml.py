"""Offscreen Qt keyboard focus follows reference cards without changing selection."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('QT_QUICK_BACKEND', 'software')
import tempfile
import unittest
from pathlib import Path

from PIL import Image
from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtTest import QTest
from apps.native.host import make_host, create_engine, dispose_native_host


class BoardKeyboardFocusQmlTests(unittest.TestCase):
    def test_tab_to_offscreen_card_reveals_focus_without_selecting(self):
        app = QGuiApplication.instance()
        if app is None:
            QQuickStyle.setStyle('Basic')
            app = QGuiApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = [root / 'near.png', root / 'far.png']
            for path in paths:
                Image.new('RGB', (32, 32), 'red').save(path)
            host = make_host('reference', board_path=root / 'private/boards.sqlite3',
                             reduced_motion=True)
            engine, url = create_engine('reference', host)
            warnings = []
            engine.warnings.connect(lambda errors: warnings.extend(e.toString() for e in errors))
            try:
                engine.load(url)
                self.assertTrue(engine.rootObjects(), warnings)
                window = engine.rootObjects()[0]
                window.resize(1100, 760)
                window.show()
                self.assertTrue(host.createBoard('작업 보드'))
                self.assertTrue(host.importBoardImages(host.activeBoard,
                                [QUrl.fromLocalFile(str(path)) for path in paths]))
                for _ in range(100):
                    if not host.boardBusy:
                        break
                    QTest.qWait(30)
                self.assertFalse(host.boardBusy)
                rows = host.boardCards
                self.assertEqual(len(rows), 2)
                self.assertTrue(host.editBoardCard(rows[0]['id'], rows[0]['revision'],
                                                  0, 0, rows[0]['size'], rows[0]['groupName']))
                self.assertTrue(host.editBoardCard(rows[1]['id'], rows[1]['revision'],
                                                  4096-rows[1]['size'], 4096-rows[1]['size'],
                                                  rows[1]['size'], rows[1]['groupName']))
                QTest.qWait(100)

                def item(name, root_item=None):
                    pending = [root_item or window.contentItem()]
                    while pending:
                        candidate = pending.pop()
                        if candidate.objectName() == name:
                            return candidate
                        pending.extend(candidate.childItems())
                    self.fail('missing visual item: ' + name)

                near = item('referenceCard0')
                far = item('referenceCard1')
                viewport = item('boardViewport')
                window.setProperty('zoom', .75)
                window.setProperty('selectedId', rows[0]['id'])
                near.forceActiveFocus(Qt.FocusReason.TabFocusReason)
                QTest.qWait(40)
                self.assertTrue(near.hasActiveFocus())
                self.assertTrue(item('referenceFocusRing', near).isVisible())
                self.assertFalse(item('referenceFocusRing', far).isVisible())
                self.assertGreater(far.mapToItem(viewport, far.boundingRect().topLeft()).x(),
                                   viewport.width())
                QTest.keyClick(window, Qt.Key.Key_Tab)
                QTest.qWait(50)
                self.assertTrue(far.hasActiveFocus())
                self.assertTrue(item('referenceFocusRing', far).isVisible())
                self.assertFalse(item('referenceFocusRing', near).isVisible())
                self.assertEqual(window.property('selectedId'), rows[0]['id'])
                self.assertEqual(window.property('zoom'), .75)
                top = far.mapToItem(viewport, far.boundingRect().topLeft())
                bottom = far.mapToItem(viewport, far.boundingRect().bottomRight())
                self.assertGreaterEqual(top.x(), -1)
                self.assertGreaterEqual(top.y(), -1)
                self.assertLessEqual(bottom.x(), viewport.width()+1)
                self.assertLessEqual(bottom.y(), viewport.height()+1)
                QTest.keyClick(window, Qt.Key.Key_Return)
                self.assertEqual(window.property('selectedId'), rows[1]['id'])
                self.assertFalse(warnings, warnings)
            finally:
                dispose_native_host(host, engine)
