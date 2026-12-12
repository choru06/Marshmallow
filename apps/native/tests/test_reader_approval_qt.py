"""Real Qt confirmation, independent SQLite writers, and queued feed refresh."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('QT_QUICK_BACKEND', 'software')
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

try:
    from PySide6.QtCore import QObject, QMetaObject, Qt
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtQuick import QQuickItem
    from PySide6.QtTest import QTest
except ModuleNotFoundError as error:
    if error.name != 'PySide6':
        raise
    raise unittest.SkipTest('Reader approvals require Qt') from error

from apps.native.host import make_host, create_engine, dispose_native_host
from apps.native.reader_core import ReaderStore, parse_feed


class ReaderApprovalQtTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QGuiApplication.instance() or QGuiApplication([])

    def setUp(self):
        storage = TemporaryDirectory()
        self.addCleanup(storage.cleanup)
        self.path = Path(storage.name) / 'private/feeds.sqlite3'
        self.other = ReaderStore(self.path)
        self.addCleanup(self.other.close)
        self.link = 'https://example.org/path/' + 'segment-' * 180 + '?tail=visible'
        self.urls = ['https://example.org/a', 'https://example.org/b']
        self.ids = [self.other.merge(url, title, [dict(key=title, title=title,
                    link=self.link, body='Body', published='')])
                    for url, title in zip(self.urls, ('Feed A', 'Feed B'))]
        self.calls = []
        def fetch(url):
            self.calls.append(url)
            return parse_feed(b'<rss><channel><title>Fixture</title><item><guid>x</guid><title>Article</title></item></channel></rss>', url)
        self.host = make_host('reader', reader_path=self.path, reader_fetcher=fetch, reduced_motion=True)
        self.engine, url = create_engine('reader', self.host)
        self.addCleanup(dispose_native_host, self.host, self.engine)
        self.warnings = []
        self.engine.warnings.connect(lambda errors: self.warnings.extend(e.toString() for e in errors))
        self.engine.load(url)
        self.assertTrue(self.engine.rootObjects(), self.warnings)
        self.window = self.engine.rootObjects()[0]
        self.window.resize(900, 720)
        self.window.show()
        QTest.qWait(100)

    def dialog(self, name):
        dialog = self.window.findChild(QObject, name)
        self.assertIsNotNone(dialog, name)
        return dialog

    def test_approved_refresh_rechecks_an_unobserved_database_replacement(self):
        self.window.requestRefresh()
        dialog = self.dialog('readerRefreshAllDialog')
        QTest.qWait(80)
        self.assertTrue(dialog.property('confirmationEnabled'))
        self.assertIn('Feed A', dialog.property('message'))
        self.assertIn('Feed B', dialog.property('message'))
        self.other.remove(self.ids[1])
        new = 'https://example.org/c'
        self.other.merge(new, 'Feed C', [])
        self.assertTrue(dialog.property('confirmationEnabled'), 'No new UI observation yet')
        self.assertTrue(QMetaObject.invokeMethod(dialog, 'accept', Qt.ConnectionType.DirectConnection))
        QTest.qWait(100)
        self.assertFalse(self.host.readerBusy)
        self.assertEqual(self.calls, [])
        self.assertIn('구독 목록이 변경', self.host.readerStatus)

        self.host.reloadReader()
        self.window.requestRefresh()
        QTest.qWait(80)
        self.assertIn('Feed C', dialog.property('message'))
        self.assertTrue(dialog.property('confirmationEnabled'))
        self.assertTrue(QMetaObject.invokeMethod(dialog, 'accept', Qt.ConnectionType.DirectConnection))
        for _ in range(150):
            if not self.host.readerBusy:
                break
            QTest.qWait(20)
        self.assertFalse(self.host.readerBusy)
        self.assertEqual(set(self.calls), {self.urls[0], new})
        self.assertEqual(len(self.calls), 2)
        self.assertFalse(self.warnings, self.warnings)

    def test_original_confirmation_keeps_entire_url_and_revokes_changed_selection(self):
        rows = self.host.readerPage('', 'all', '', False, False, 0)['rows']
        self.window.select(rows[0]['id'])
        self.window.requestOriginal()
        dialog = self.dialog('readerOriginalDialog')
        QTest.qWait(80)
        self.assertTrue(dialog.property('confirmationEnabled'))
        self.assertIn(self.link, dialog.property('message'))
        view = dialog.property('contentItem')
        self.assertIsInstance(view, QQuickItem)
        self.assertEqual(view.objectName(), 'mallowDialogMessageView')
        self.window.resize(340, 560)
        QTest.qWait(80)
        self.assertGreater(view.property('contentHeight'), view.property('availableHeight'))
        self.window.select(rows[1]['id'])
        self.assertFalse(dialog.property('confirmationEnabled'))
        self.assertFalse(self.window.confirmOriginal())
        self.assertTrue(QMetaObject.invokeMethod(dialog, 'reject', Qt.ConnectionType.DirectConnection))
        self.assertFalse(self.warnings, self.warnings)
