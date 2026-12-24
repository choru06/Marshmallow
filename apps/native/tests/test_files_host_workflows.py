"""Qt host regressions, also runnable with the native app's Qt environment."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('QT_QUICK_BACKEND', 'software')
import tempfile
import time
import unittest
from pathlib import Path

try:
    from PySide6.QtCore import QCoreApplication
    from PySide6.QtGui import QGuiApplication
    from apps.native.files_host import FilesHost
except ModuleNotFoundError as error:
    if error.name != 'PySide6':
        raise
    FilesHost = None


@unittest.skipIf(FilesHost is None, 'requires PySide6 native Qt environment')
class FilesHostTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtQuickControls2 import QQuickStyle
        if QGuiApplication.instance() is None:
            QQuickStyle.setStyle('Basic')
        cls.app = QGuiApplication.instance() or QGuiApplication([])

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.left, self.right = self.root / 'left', self.root / 'right'
        self.left.mkdir()
        self.right.mkdir()
        self.source = self.left / 'scene.txt'
        self.source.write_text('scene data')
        self.host = FilesHost(files_home=self.left, favorites_path=self.root / 'places.json',
                              trash_root=self.root / 'trash', standard_trash_data_home=self.root / 'data')
        self.engine = None
        self.addCleanup(self.dispose)
        self.host.goHome()
        self.wait_idle()

    def dispose(self):
        from apps.native.host import dispose_native_host
        if self.engine is not None:
            for window in self.engine.rootObjects():
                window.close()
        dispose_native_host(self.host, self.engine)

    def wait_idle(self):
        deadline = time.monotonic() + 5
        while self.host.busy or self.host.previewBusy:
            QCoreApplication.processEvents()
            if time.monotonic() >= deadline:
                self.fail('host work did not finish')
            time.sleep(.001)


class FilesHostWorkflowTests(FilesHostTestCase):
    def test_properties_are_delivered_and_cancelled_without_polling(self):
        self.assertTrue(self.host.requestProperties(str(self.source)))
        self.wait_idle()
        self.assertEqual(self.host.preview['sizeBytes'], '10')
        self.assertFalse(self.host.requestPreview(str(self.source)))
        self.assertFalse(self.host._poll.isActive())
        self.host.cancelPreview()
        self.assertTrue(self.host.requestProperties(str(self.left)))
        self.host.cancelPreview()
        self.wait_idle()
        self.assertEqual(self.host.preview, {})

    def test_unsupported_format_reports_code_and_alternatives_without_launching(self):
        from unittest.mock import patch
        other = self.left / '보고서 #1 (최종).pdf'
        other.write_bytes(b'%PDF-1.7')
        self.host.goHome()
        self.wait_idle()
        apps = {'mime': 'application/pdf', 'apps': [{'id': 'viewer.desktop', 'name': '문서 보기',
                                                     'icon': '', 'default': True}]}
        with patch('apps.native.files_host.open_with_candidates', return_value=apps) as lookup:
            result = self.host.previewUnavailable(str(other))
        lookup.assert_called_once_with(str(other))
        self.assertEqual((result['kind'], result['code'], result['name']), ('error', 'unsupported', other.name))
        self.assertEqual(result['openWith'], apps)
        # Previewable and unlisted files use requestPreview or nothing.
        self.assertEqual(self.host.previewUnavailable(str(self.source)), {})
        self.assertEqual(self.host.previewUnavailable(str(self.root / 'x.pdf')), {})

    def test_split_copy_and_move_use_fresh_snapshots_in_both_directions(self):
        self.host.openSplit(str(self.right))
        self.wait_idle()
        token = self.host.prepareBetween(str(self.source), False, False)
        self.assertTrue(token)
        self.assertTrue(self.host.confirmBetween(token))
        self.wait_idle()
        target = self.right / self.source.name
        self.assertEqual(target.read_text(), 'scene data')
        self.assertTrue(self.source.exists())
        self.assertIn(str(target), [row['path'] for row in self.host.splitRows])
        target.rename(self.right / 'returned.txt')
        self.host.refreshSplit()
        self.wait_idle()
        token = self.host.prepareBetween(str(self.right / 'returned.txt'), True, True)
        self.assertTrue(self.host.confirmBetween(token))
        self.wait_idle()
        self.assertEqual((self.left / 'returned.txt').read_text(), 'scene data')
        self.assertFalse((self.right / 'returned.txt').exists())

    def test_rejected_mutation_is_not_replayed_on_refresh(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Thread
        from unittest.mock import patch
        self.host._pool.shutdown(wait=True)
        self.host._pool = ThreadPoolExecutor(max_workers=1)
        with patch.object(Thread, 'start', side_effect=RuntimeError('no thread')):
            self.assertTrue(self.host.mutateEntry(self.host.mutationToken, '', 'rejected'))
        self.wait_idle()
        self.assertFalse((self.left / 'rejected').exists())
        self.assertIn('시작하지 못했습니다', self.host.mutationMessage)
        self.assertTrue(self.host.mutateEntry(self.host.mutationToken, '', 'accepted'))
        self.wait_idle()
        self.assertTrue((self.left / 'accepted').is_dir())
        self.assertFalse((self.left / 'rejected').exists())

    def test_rejected_split_move_preserves_both_paths(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Thread
        from unittest.mock import patch
        self.host.openSplit(str(self.right))
        self.wait_idle()
        self.host._pool.shutdown(wait=True)
        self.host._pool = ThreadPoolExecutor(max_workers=1)
        token = self.host.prepareBetween(str(self.source), False, True)
        self.assertTrue(token)
        with patch.object(Thread, 'start', side_effect=OSError('no resources')):
            self.assertTrue(self.host.confirmBetween(token))
        self.wait_idle()
        self.assertTrue(self.source.exists())
        self.assertFalse((self.right / self.source.name).exists())
        self.assertIn('시작하지 못했습니다', self.host.copyMessage)
        self.assertFalse(self.host.confirmBetween(token))
        token = self.host.prepareBetween(str(self.source), False, True)
        self.assertTrue(token)
        self.assertTrue(self.host.confirmBetween(token))
        self.wait_idle()
        self.assertFalse(self.source.exists())
        self.assertEqual((self.right / self.source.name).read_text(), 'scene data')

    def test_rejected_preview_can_be_requested_again(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Thread
        from unittest.mock import patch
        self.host._preview_pool.shutdown(wait=True)
        self.host._preview_pool = ThreadPoolExecutor(max_workers=1)
        with patch.object(Thread, 'start', side_effect=RuntimeError('no thread')):
            self.assertTrue(self.host.requestPreview(str(self.source)))
        self.wait_idle()
        self.assertEqual(self.host.preview['kind'], 'error')
        self.assertIn('시작하지 못했습니다', self.host.preview['message'])
        self.host.cancelPreview()
        self.assertTrue(self.host.requestPreview(str(self.source)))
        self.wait_idle()
        self.assertNotEqual(self.host.preview['kind'], 'error')

    def test_split_approval_is_consumed_and_invalidated_by_filter_changes(self):
        self.host.openSplit(str(self.right))
        self.wait_idle()
        token = self.host.prepareBetween(str(self.source), False, False)
        self.host.filterSplit('changed', False, 'name')
        self.assertFalse(self.host.confirmBetween(token))
        self.assertFalse((self.right / self.source.name).exists())

    def load_window(self, width, height):
        from apps.native.host import create_engine
        from PySide6.QtTest import QTest
        engine, url = create_engine('files', self.host)
        self.engine = engine
        warnings = []
        engine.warnings.connect(lambda errors: warnings.extend(error.toString() for error in errors))
        engine.load(url)
        self.assertTrue(engine.rootObjects(), warnings)
        window = engine.rootObjects()[0]
        window.resize(width, height)
        window.show()
        self.wait_idle()
        QTest.qWait(100)
        return window, warnings, engine

    def item(self, window, name):
        pending = [window.contentItem()]
        while pending:
            item = pending.pop()
            if item.objectName() == name:
                return item
            pending.extend(item.childItems())
        self.fail('missing visual item: ' + name)

    def test_properties_qml_is_readable_at_phone_and_landscape_sizes(self):
        from PySide6.QtCore import QPoint, Qt
        from PySide6.QtTest import QTest
        window, warnings, engine = self.load_window(320, 700)
        button = self.item(window, 'filesProperties')
        self.assertGreaterEqual(button.width(), 48)
        self.assertGreaterEqual(button.height(), 48)
        point = button.mapToScene(button.boundingRect().center())
        QTest.mouseClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                         QPoint(round(point.x()), round(point.y())))
        self.wait_idle()
        QTest.qWait(100)
        details = self.item(window, 'filesPropertiesDetails')
        self.assertIn(str(self.left), details.property('text'))
        window.resize(1024, 700)
        QTest.qWait(100)
        self.assertEqual(warnings, [])

    def test_progressive_delivery_keeps_fast_geometry_and_quality_switches(self):
        import base64
        from threading import Event
        from unittest.mock import patch
        from apps.native.files_preview import channel_png
        source = self.left / 'texture.png'
        source.write_bytes(channel_png(bytes((255, 0, 0, 255)) * 2, 2, 1, 'r'))
        self.host.refreshFiles()
        self.wait_idle()
        fast = {'kind': 'image', 'width': 2, 'height': 1,
                'source': 'data:image/png;base64,' + base64.b64encode(source.read_bytes()).decode(),
                'imageInfo': {'sampling': 'nearest'}}
        final = dict(fast, source='data:image/png;base64,' + base64.b64encode(
            channel_png(bytes((0, 0, 255, 255)) * 2, 2, 1, 'r')).decode(),
                     imageInfo={'sampling': 'box'})
        release = Event()
        self.addCleanup(release.set)

        def decode(path, expected, *, publish, cancelled):
            publish(fast)
            if not release.wait(5):
                raise RuntimeError('test release timed out')
            return final

        with patch('apps.native.files_host.load_preview', side_effect=decode):
            self.assertTrue(self.host.requestPreview(str(source)))
            deadline = time.monotonic() + 3
            while not self.host.preview.get('refining'):
                QCoreApplication.processEvents()
                if time.monotonic() >= deadline:
                    self.fail('fast preview was not delivered')
                time.sleep(.001)
            self.assertTrue(self.host.previewBusy)
            self.assertFalse(self.host._poll.isActive())
            release.set()
            self.wait_idle()
        self.assertEqual(self.host.preview['source'], fast['source'])
        self.assertEqual(self.host.preview['refinedSource'], final['source'])
        self.assertEqual(self.host.preview['imageInfo']['sampling'], 'box')
        self.assertTrue(self.host.requestPreviewQuality('fast'))
        self.assertTrue(self.host.requestPreviewChannel('b'))
        self.wait_idle()
        self.assertIn('channelSource', self.host.preview)
        self.assertTrue(self.host.requestPreviewQuality('refined'))
        self.assertNotIn('channelSource', self.host.preview)
        self.assertEqual(self.host.preview['channelMode'], 'rgba')
        self.host.cancelPreview()
        self.host._apply_preview_progress((str(source), ()), fast)
        self.assertEqual(self.host.preview, {})

    def test_split_qml_confirmation_at_minimum_split_size(self):
        from PySide6.QtCore import QPoint, Qt, QObject
        from PySide6.QtTest import QTest
        window, warnings, engine = self.load_window(720, 720)
        window.setProperty('splitOpen', True)
        self.wait_idle()
        self.host.openSplit(str(self.right))
        self.wait_idle()
        listing = self.item(window, 'filesListing')
        listing.setProperty('currentIndex', next(i for i, row in enumerate(self.host.rows)
                                                if row['path'] == str(self.source)))
        QTest.qWait(50)
        button = self.item(window, 'filesCopyToRight')
        self.assertTrue(button.isEnabled())
        self.assertGreaterEqual(button.width(), 48)
        self.assertGreaterEqual(button.height(), 48)
        # Checking only the window bounds misses a split action that spills
        # into the sibling Open actions and cannot actually be clicked.
        pane = self.item(window, 'filesSplitLoader')
        pane_bounds = pane.mapRectToScene(pane.boundingRect())
        button_bounds = button.mapRectToScene(button.boundingRect())
        self.assertTrue(pane_bounds.contains(button_bounds),
                        f'split copy control {button_bounds} is outside pane {pane_bounds}')
        point = button.mapToScene(button.boundingRect().center())
        self.assertGreaterEqual(point.y(), 0)
        self.assertLess(point.y() + button.height() / 2, window.height())
        QTest.mouseClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                         QPoint(round(point.x()), round(point.y())))
        QTest.qWait(50)
        self.assertFalse(self.host.openWithInfo, 'copy click triggered the app chooser')
        dialog = window.findChild(QObject, 'filesCopyConfirm')
        self.assertIsNotNone(dialog)
        self.assertTrue(dialog.property('visible'))
        self.assertEqual(dialog.property('source'), str(self.source))
        self.assertEqual(dialog.property('destination'), str(self.right))
        self.assertFalse((self.right / self.source.name).exists())
        window.resize(720, 560)
        QTest.qWait(50)
        self.assertFalse(window.property('splitVisible'))
        self.assertTrue(window.property('splitOpen'))
        self.assertEqual(warnings, [])
