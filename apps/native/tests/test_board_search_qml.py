"""Real Qt reference search preserves original labels and delegate identity."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('QT_QUICK_BACKEND', 'software')
import tempfile
import unicodedata
import unittest
from pathlib import Path

from PIL import Image
from PySide6.QtCore import QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtTest import QTest
from apps.native.host import make_host, create_engine, dispose_native_host


class BoardSearchQmlTests(unittest.TestCase):
    def test_canonical_search_retains_delegates_and_reindexes_after_group_edit(self):
        app = QGuiApplication.instance()
        if app is None:
            QQuickStyle.setStyle('Basic')
            app = QGuiApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            names = [unicodedata.normalize('NFD', '캐릭터.png'), 'other.png']
            for name in names:
                Image.new('RGB', (32, 32), 'red').save(root / name)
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
                self.assertTrue(host.importBoardImages(host.activeBoard, [
                    QUrl.fromLocalFile(str(root / name)) for name in names]))
                for _ in range(100):
                    if not host.boardBusy:
                        break
                    QTest.qWait(30)
                self.assertFalse(host.boardBusy)
                QTest.qWait(80)
                self.assertEqual(len(host.boardCards), 2)
                original = next(row for row in host.boardCards if row['name'] == names[0])

                def items():
                    result = {}
                    pending = [window.contentItem()]
                    while pending:
                        item = pending.pop()
                        if item.objectName().startswith('referenceCard') and item.property('cardKey'):
                            result[item.property('cardKey')] = item
                        pending.extend(item.childItems())
                    return result

                delegates = items()
                self.assertEqual(len(delegates), 2)
                selected = delegates[original['id']]
                for query in ('캐릭터', unicodedata.normalize('NFD', '캐릭터')):
                    window.setProperty('query', query)
                    QTest.qWait(30)
                    self.assertEqual([key for key, item in items().items() if item.isVisible()],
                                     [original['id']])
                    self.assertIs(items()[original['id']], selected)
                    self.assertEqual(selected.property('cardName'), names[0])
                window.setProperty('query', '새 그룹')
                QTest.qWait(30)
                self.assertFalse(any(item.isVisible() for item in items().values()))
                new_group = unicodedata.normalize('NFD', '새 그룹')
                self.assertTrue(host.editBoardCard(original['id'], original['revision'],
                                                  original['x'], original['y'], original['size'], new_group))
                QTest.qWait(50)
                self.assertTrue(selected.isVisible())
                self.assertIs(items()[original['id']], selected)
                window.setProperty('query', '')
                QTest.qWait(30)
                self.assertTrue(all(item.isVisible() for item in items().values()))
                self.assertFalse(warnings, warnings)
            finally:
                dispose_native_host(host, engine)
