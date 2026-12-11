"""Archive admission and completion ownership, including real executor failure."""
from concurrent.futures import Future
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
try:
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtCore import QUrl
except ImportError:
    QGuiApplication = None


@unittest.skipIf(QGuiApplication is None, 'PySide6 runtime required')
class ArchiveAdmissionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QGuiApplication.instance() or QGuiApplication([])

    def setUp(self):
        from apps.native import archive_host
        self.module = archive_host
        self.host = archive_host.ArchiveHost()
        self.addCleanup(self.host.close_archive)

    def test_rejected_archive_never_creates_file_after_recovery(self):
        host = self.host
        with TemporaryDirectory() as directory:
            root = Path(directory)
            host._source, host._expected = str(root / 'source'), (1, 2)
            host._destination, host._destination_id = directory, (1, 3)

            def create(source, expected, destination, dest_id, name, *args, **kwargs):
                (root / name).write_text('created')
                return True

            with patch.object(self.module, 'create_zip', side_effect=create) as worker:
                with patch.object(Thread, 'start', side_effect=RuntimeError('no thread')):
                    self.assertFalse(host.runArchive('rejected.zip', False))
                self.assertFalse(host.archiveBusy)
                self.assertTrue(host.archiveReady)
                self.assertFalse(host._poll.isActive())
                self.assertIn('시작하지 못했습니다', host.archiveStatus)
                worker.assert_not_called()
                self.assertTrue(host.runArchive('accepted.zip', False))
                host._future.result(timeout=5)
                host._finish()
                self.assertFalse((root / 'rejected.zip').exists())
                self.assertTrue((root / 'accepted.zip').exists())
                worker.assert_called_once()

    def test_failed_inspection_cannot_authorize_extraction(self):
        host = self.host
        host.setArchiveMode('extract')
        with patch.object(self.module, 'capture', return_value=(1, 2)), \
                patch.object(self.module, 'inspect_zip', return_value={'count': 1}) as worker:
            url = QUrl.fromLocalFile('/fixture/source.zip')
            with patch.object(Thread, 'start', side_effect=OSError('no thread')):
                self.assertFalse(host.chooseArchiveSource(url))
            self.assertIsNone(host._expected)
            self.assertFalse(host.archiveReady)
            self.assertEqual(host.archiveCatalog, {})
            worker.assert_not_called()
            self.assertTrue(host.chooseArchiveSource(url))
            host._future.result(timeout=5)
            host._finish()
            self.assertEqual(host.archiveCatalog, {'count': 1})
            worker.assert_called_once()

    def test_cancelled_completed_inspection_cannot_authorize_extraction(self):
        host = self.host
        host.setArchiveMode('extract')
        future = Future()
        future.set_result(((1, 2), {'count': 1}))
        host._future, host._kind = future, 'inspect'
        host._destination_id = (1, 3)
        host.cancelArchive()
        host._finish()
        self.assertIsNone(host._expected)
        self.assertEqual(host.archiveCatalog, {})
        self.assertFalse(host.archiveReady)
        self.assertIn('중단', host.archiveStatus)

    def test_reentrant_verify_keeps_new_status(self):
        host = self.host
        host.setArchiveMode('extract')
        host._source = '/fixture/source.zip'
        future = Future()
        future.set_result(((1, 2), {'count': 1}))
        host._future, host._kind = future, 'inspect'
        started = []
        host.archiveCatalogChanged.connect(lambda: started.append(host.verifyArchive()))
        with patch.object(self.module, 'verify_zip', return_value=1):
            host._finish()
            self.assertEqual(started, [True])
            self.assertTrue(host.archiveBusy)
            self.assertIn('CRC 검사 중', host.archiveStatus)
            host._future.result(timeout=5)
            host._finish()
        self.assertTrue(host.archiveVerified)

    def test_close_during_busy_publication_does_not_restart_poll(self):
        host = self.host
        observed = []

        def close_when_busy():
            if host.archiveBusy:
                observed.append(host._completion._future is host._future and host._poll.isActive())
                host.close_archive()

        host.archiveChanged.connect(close_when_busy)
        self.assertTrue(host._start('operation', lambda: True))
        self.assertEqual(observed, [True])
        self.assertFalse(host._poll.isActive())
        self.assertFalse(host.archiveBusy)
        self.assertFalse(host._start('operation', lambda: True))

    def test_late_cancel_keeps_committed_operation_result(self):
        host = self.host
        future = Future()
        future.set_result(True)
        host._future, host._kind = future, 'operation'
        host.cancelArchive()
        host._finish()
        self.assertEqual(host.archiveStatus, '작업 완료')

    def test_source_reset_notification_cannot_overwrite_nested_choice(self):
        host = self.host
        host._catalog = {'count': 1}
        host._source, host._expected = '/fixture/old', (1, 2)
        nested = []

        def choose_other():
            nested.append(host.chooseArchiveSource(QUrl.fromLocalFile('/fixture/other')))

        host.archiveCatalogChanged.connect(choose_other)
        with patch.object(self.module, 'capture', return_value=(1, 3)):
            self.assertTrue(host.chooseArchiveSource(QUrl.fromLocalFile('/fixture/outer')))
        self.assertEqual(nested, [True])
        self.assertEqual(host.archiveSource, '/fixture/other')
        self.assertEqual(host._expected, (1, 3))

    def test_cancelled_completed_crc_is_not_marked_verified(self):
        host = self.host
        host.setArchiveMode('extract')
        host._expected = (1, 2)
        future = Future()
        future.set_result(1)
        host._future, host._kind = future, 'verify'
        host.cancelArchive()
        host._finish()
        self.assertFalse(host.archiveVerified)
        self.assertIn('중단', host.archiveStatus)
