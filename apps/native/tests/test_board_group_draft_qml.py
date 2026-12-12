"""Group editor draft and optimistic revision integration in the actual QML board."""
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


class GroupDraftQmlTests(unittest.TestCase):
    def test_geometry_and_external_group_changes_preserve_draft(self):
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
            QTest.qWait(100)

            def item(name):
                pending = [window.contentItem()]
                while pending:
                    candidate = pending.pop()
                    if candidate.objectName() == name:
                        return candidate
                    pending.extend(candidate.childItems())
                self.fail('missing visual item ' + name)

            def click(name):
                control = item(name)
                pos = control.mapToScene(control.boundingRect().center())
                QTest.mouseClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                                 QPoint(round(pos.x()), round(pos.y())))
                QTest.qWait(60)

            try:
                self.assertTrue(host.createBoard('작업'))
                self.assertTrue(host.importBoardImages(host.activeBoard, [QUrl.fromLocalFile(str(source))]))
                for _ in range(100):
                    if not host.boardBusy:
                        break
                    QTest.qWait(50)
                self.assertFalse(host.boardBusy)
                QTest.qWait(100)
                click('referenceCard0')
                field = item('boardGroup')
                self.assertFalse(item('boardApplyGroup').isEnabled())
                field.setProperty('text', '입력 중')
                click('referenceCard0')
                self.assertEqual(field.property('text'), '입력 중')
                click('boardGrow')
                self.assertEqual(field.property('text'), '입력 중')
                self.assertEqual(host.boardCards[0]['size'], 280)
                self.assertEqual(host.boardCards[0]['groupName'], '')
                click('boardApplyGroup')
                self.assertEqual(host.boardCards[0]['groupName'], '입력 중')
                self.assertFalse(item('boardApplyGroup').isEnabled())
                field.setProperty('text', '새 초안')
                row = host.boardCards[0]
                self.assertTrue(host.editBoardCard(row['id'], row['revision'],
                                                   row['x'], row['y'], row['size'], '다른 창'))
                QTest.qWait(60)
                self.assertEqual(field.property('text'), '새 초안')
                self.assertTrue(window.property('groupDraftConflict'))
                self.assertFalse(item('boardApplyGroup').isEnabled())
                click('boardResetGroupDraft')
                self.assertEqual(field.property('text'), '다른 창')
                self.assertFalse(window.property('groupDraftConflict'))
                field.setProperty('text', '최종 그룹')
                field.forceActiveFocus()
                QTest.keyClick(window, Qt.Key.Key_Return)
                QTest.qWait(60)
                self.assertEqual(host.boardCards[0]['groupName'], '최종 그룹')
                self.assertEqual(host.boardCards[0]['size'], 280)
                self.assertFalse(warnings, warnings)
            finally:
                window.close()
                dispose_native_host(host, engine)
