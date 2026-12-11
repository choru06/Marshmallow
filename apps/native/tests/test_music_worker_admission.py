"""Exercise import admission with real executor queues and mocked metadata I/O."""
from concurrent.futures import ThreadPoolExecutor
from threading import Thread
import unittest
from unittest.mock import Mock, patch

from PySide6.QtCore import QUrl
from apps.native.music_host import MusicHost, MAX_BATCH, MAX_FOLDER_TRACKS


class HostHarness:
    def __init__(self):
        self._store = Mock()
        self._store.snapshot.return_value = ([], [])
        self._future = None
        self._pool = ThreadPoolExecutor(max_workers=1)
        self._inspection_cache = Mock()
        self._completion = Mock()
        self._import_limit = MAX_BATCH
        self._refresh_required = False
        self._status = ''
        self.musicChanged = Mock()
        self.musicStateChanged = Mock()
        self._art = Mock()

    @property
    def musicBusy(self):
        return self._future is not None


for name in ('importMusic', 'importMusicFolder', '_start_import', '_message',
             '_finish', '_refresh_snapshot', 'close_music'):
    if hasattr(MusicHost, name):
        setattr(HostHarness, name, getattr(MusicHost, name))


class MusicWorkerAdmissionTests(unittest.TestCase):
    def setUp(self):
        self.host = HostHarness()
        self.addCleanup(lambda: self.host._pool.shutdown(wait=True, cancel_futures=True))

    def test_rejected_file_batch_is_not_inspected_on_folder_retry(self):
        host = self.host
        with patch('apps.native.music_host.inspect_batch') as batch, \
                patch('apps.native.music_host.inspect_folder', return_value=([{'id': 'new'}], 0)) as folder:
            with patch.object(Thread, 'start', side_effect=RuntimeError('no thread')):
                self.assertFalse(host.importMusic([QUrl.fromLocalFile('/tmp/rejected.wav')]))
            self.assertFalse(host.musicBusy)
            self.assertIn('시작하지 못했습니다', host._status)
            host._completion.watch.assert_not_called()
            host._store.add.assert_not_called()
            self.assertTrue(host.importMusicFolder(QUrl.fromLocalFile('/tmp/accepted')))
            host._future.result(timeout=5)
            host._finish()
            batch.assert_not_called()
            folder.assert_called_once_with('/tmp/accepted', cache=host._inspection_cache)
            host._store.add.assert_called_once_with([{'id': 'new'}], MAX_FOLDER_TRACKS)

    def test_rejected_folder_is_not_inspected_on_file_retry(self):
        host = self.host
        with patch('apps.native.music_host.inspect_folder') as folder, \
                patch('apps.native.music_host.inspect_batch', return_value=([{'id': 'new'}], 0)) as batch:
            with patch.object(Thread, 'start', side_effect=OSError('no resources')):
                self.assertFalse(host.importMusicFolder(QUrl.fromLocalFile('/tmp/rejected')))
            self.assertFalse(host.musicBusy)
            self.assertTrue(host.importMusic([QUrl.fromLocalFile('/tmp/accepted.wav')]))
            host._future.result(timeout=5)
            host._finish()
            folder.assert_not_called()
            batch.assert_called_once_with(['/tmp/accepted.wav'], cache=host._inspection_cache)
            host._store.add.assert_called_once_with([{'id': 'new'}], MAX_BATCH)

    def test_delivery_registered_before_synchronous_close(self):
        host = self.host
        def close_on_busy():
            host._completion.watch.assert_called_once_with(host._future)
            host.close_music()
        host.musicStateChanged.emit.side_effect = close_on_busy
        with patch('apps.native.music_host.inspect_folder', return_value=([], 0)):
            self.assertTrue(host.importMusicFolder(QUrl.fromLocalFile('/tmp/accepted')))
        self.assertIsNone(host._future)
        self.assertIsNone(host._store)
        host._completion.close.assert_called_once()
        self.assertFalse(host.importMusicFolder(QUrl.fromLocalFile('/tmp/late')))

    def test_unexpected_submission_error_is_not_hidden(self):
        host = self.host
        with patch.object(host._pool, 'submit', side_effect=TypeError('unexpected')):
            with self.assertRaisesRegex(TypeError, 'unexpected'):
                host.importMusicFolder(QUrl.fromLocalFile('/tmp/accepted'))
        self.assertFalse(host.musicBusy)
        host._completion.watch.assert_not_called()
