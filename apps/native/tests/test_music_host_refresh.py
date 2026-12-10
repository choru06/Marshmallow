"""Exercise music write/readback ownership without running a multimedia player."""
from concurrent.futures import Future, ThreadPoolExecutor
import threading
import sqlite3
import unittest
from unittest.mock import Mock, patch

from PySide6.QtCore import QUrl

from apps.native.music_host import MusicHost, MAX_BATCH, MAX_FOLDER_TRACKS


class HostHarness:
    def __init__(self):
        self._store = Mock()
        self._store.snapshot.side_effect = sqlite3.OperationalError('readback unavailable')
        self._rows = [{'id': 'old'}]
        self._playlists = [{'id': 'old-list'}]
        self._refresh_required = False
        self._future = None
        self._status = ''
        self._inspection_cache = Mock()
        self._import_limit = 32
        self.musicChanged = Mock()
        self.musicStateChanged = Mock()

    @property
    def musicBusy(self):
        return self._future is not None

    def complete_import(self):
        self._future = Future()
        self._future.set_result(([{'id': 'new'}], 0))
        self._finish()


# Use the actual host methods, not a reimplementation of their control flow.
for name in ('_message', '_refresh_snapshot', 'refreshMusic', '_finish', 'removeMusic',
             'saveMusicPlaylist', 'updateMusicPlaylist', 'removeMusicPlaylist',
             '_start_import', 'importMusic', 'importMusicFolder'):
    if hasattr(MusicHost, name):
        setattr(HostHarness, name, getattr(MusicHost, name))


class MusicHostRefreshTests(unittest.TestCase):
    def test_import_committed_but_readback_failed_and_retry_only_reads(self):
        host = HostHarness()
        host.complete_import()
        host._store.add.assert_called_once_with([{'id': 'new'}], 32)
        self.assertTrue(host._refresh_required)
        self.assertIn('1개 추가 또는 갱신', host._status)
        self.assertIn('다시 읽지 못했습니다', host._status)
        self.assertEqual(host._rows, [{'id': 'old'}])
        self.assertEqual(host._playlists, [{'id': 'old-list'}])
        host.musicChanged.emit.assert_not_called()
        host._store.snapshot.side_effect = None
        host._store.snapshot.return_value = ([{'id': 'new'}], [])
        self.assertTrue(host.refreshMusic())
        self.assertFalse(host._refresh_required)
        self.assertEqual(host._rows, [{'id': 'new'}])
        self.assertEqual(host._playlists, [])
        self.assertIn('다시 읽었습니다', host._status)
        host.musicChanged.emit.assert_called_once()
        host._store.add.assert_called_once()

    def test_remove_is_committed_once_and_stale_view_blocks_another_removal(self):
        host = HostHarness()
        self.assertTrue(host.removeMusic('old'))
        self.assertTrue(host._refresh_required)
        self.assertIn('제거했습니다', host._status)
        self.assertIn('다시 읽지 못했습니다', host._status)
        self.assertFalse(host.removeMusic('old'))
        host._store.remove.assert_called_once_with('old')

    def test_playlist_mutations_distinguish_commit_and_refresh(self):
        operations = [('saveMusicPlaylist', ('new', ['old']), 'save_playlist'),
                      ('updateMusicPlaylist', ('id', 'old', ['old'], 'new', [], False), 'update_playlist'),
                      ('removeMusicPlaylist', ('id', 'old', ['old']), 'remove_playlist')]
        for action, args, write in operations:
            with self.subTest(action=action):
                host = HostHarness()
                result = getattr(host, action)(*args)
                self.assertEqual(result, {'ok': True, 'refreshed': False})
                self.assertTrue(host._refresh_required)
                self.assertIn('다시 읽지 못했습니다', host._status)
                self.assertFalse(getattr(host, action)(*args)['ok'])
                getattr(host._store, write).assert_called_once()
                host._store.snapshot.side_effect = None
                host._store.snapshot.return_value = ([], [])
                self.assertTrue(host.refreshMusic())
                self.assertEqual(getattr(host, action)(*args), {'ok': True, 'refreshed': True})

    def test_reentrant_new_worker_retains_its_status(self):
        host = HostHarness()
        host._store.snapshot.side_effect = None
        host._store.snapshot.return_value = ([{'id': 'new'}], [])
        def start_new_worker():
            host._future = Future()
            host._message('new worker')
        host.musicChanged.emit.side_effect = start_new_worker
        host.complete_import()
        self.assertTrue(host.musicBusy)
        self.assertEqual(host._status, 'new worker')

    def test_write_failure_does_not_publish_success_or_mark_readback_stale(self):
        host = HostHarness()
        host._store.add.side_effect = ValueError('changed-file')
        host.complete_import()
        self.assertFalse(host._refresh_required)
        self.assertIn('변경되었습니다', host._status)
        host._store.snapshot.assert_not_called()
        host.musicChanged.emit.assert_not_called()
        host._inspection_cache.clear.assert_called_once()

    def test_ordinary_refresh_failure_and_busy_retry(self):
        host = HostHarness()
        self.assertFalse(host.refreshMusic())
        self.assertTrue(host._refresh_required)
        host._future = Future()
        self.assertFalse(host.refreshMusic())
        host._store.snapshot.assert_called_once()
        self.assertTrue(host._refresh_required)
        host._future = None
        host._store.snapshot.side_effect = None
        host._store.snapshot.return_value = ([], [])
        self.assertTrue(host.refreshMusic())
        self.assertFalse(host._refresh_required)


class MusicImportStartTests(unittest.TestCase):
    def setUp(self):
        self.host = HostHarness()
        self.host._pool = ThreadPoolExecutor(max_workers=1)
        self.host._completion = Mock()
        self.host._store.snapshot.side_effect = None
        self.host._store.snapshot.return_value = ([], [])
        self.addCleanup(lambda: self.host._pool.shutdown(wait=True, cancel_futures=True))

    def finish(self):
        self.host._future.result(timeout=5)
        self.host._finish()

    def test_batch_start_failure_then_folder_retry(self):
        host = self.host
        with patch("apps.native.music_host.inspect_batch") as batch, \
             patch("apps.native.music_host.inspect_folder", return_value=([{"id": "folder"}], 0)) as folder:
            with patch.object(threading.Thread, "start", side_effect=RuntimeError("thread start")):
                self.assertFalse(host.importMusic([QUrl.fromLocalFile("/rejected.mp3")]))
            self.assertFalse(host.musicBusy)
            self.assertFalse(host._refresh_required)
            self.assertIn("다시 시도", host._status)
            host._completion.watch.assert_not_called()
            host._store.add.assert_not_called()
            self.assertTrue(host.importMusicFolder(QUrl.fromLocalFile("/retry")))
            self.finish()
            batch.assert_not_called()
            folder.assert_called_once_with("/retry", cache=host._inspection_cache)
            host._store.add.assert_called_once_with([{"id": "folder"}], MAX_FOLDER_TRACKS)

    def test_folder_start_failure_then_batch_retry(self):
        host = self.host
        with patch("apps.native.music_host.inspect_folder") as folder, \
             patch("apps.native.music_host.inspect_batch", return_value=([{"id": "batch"}], 0)) as batch:
            with patch.object(threading.Thread, "start", side_effect=OSError("thread start")):
                self.assertFalse(host.importMusicFolder(QUrl.fromLocalFile("/rejected")))
            self.assertEqual(host._import_limit, MAX_BATCH)
            self.assertTrue(host.importMusic([QUrl.fromLocalFile("/retry.mp3")]))
            self.finish()
            folder.assert_not_called()
            batch.assert_called_once_with(["/retry.mp3"], cache=host._inspection_cache)
            host._store.add.assert_called_once_with([{"id": "batch"}], MAX_BATCH)

    def test_delivery_registered_before_message(self):
        host = self.host
        observed = []
        def observe():
            if host.musicBusy:
                observed.append(host._completion.watch.call_args is not None
                                and host._completion.watch.call_args.args[0] is host._future)
        host.musicStateChanged.emit.side_effect = observe
        with patch("apps.native.music_host.inspect_batch", return_value=([], 0)):
            self.assertTrue(host.importMusic([QUrl.fromLocalFile("/ok.mp3")]))
            self.finish()
        self.assertEqual(observed, [True])

    def test_invalid_path_still_rejected(self):
        with patch("apps.native.music_host.inspect_batch") as batch:
            self.assertFalse(self.host.importMusic([QUrl("https://example.invalid/x")]))
            self.assertFalse(self.host.musicBusy)
            batch.assert_not_called()
