import os
from pathlib import Path
import tempfile
import time
import unittest
import wave
from unittest.mock import patch
from apps.native.music_core import MusicLibrary, inspect_batch, inspect_folder, inspect_track


class MusicObservationTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.path = self.root/'private/library.sqlite3'
        self.library = MusicLibrary(self.path)
        self.addCleanup(self.library.close)

    def audio(self, path):
        with wave.open(str(path), 'wb') as audio:
            audio.setparams((1, 2, 8000, 0, 'NONE', 'not compressed'))
            audio.writeframes(b'\0\0' * 8000)
        return path

    def test_changed_batch_rolls_back_without_overwriting_existing_metadata(self):
        a = self.audio(self.root/'a.wav')
        b = self.audio(self.root/'b.wav')
        self.library.add([inspect_track(a)])
        before = self.library.rows()
        rows, _ = inspect_batch([a, b])
        rows[0]['title'] = 'stale metadata'
        b.write_bytes(b'new file')
        with self.assertRaises(ValueError):
            self.library.add(rows)
        self.assertEqual(self.library.rows(), before)

    def test_folder_replacement_is_rejected(self):
        folder = self.root/'audio'
        folder.mkdir()
        self.audio(folder/'a.wav')
        old = self.root/'old'
        def replace(paths, limit):
            folder.rename(old)
            folder.mkdir()
            self.audio(folder/'a.wav')
            return inspect_batch(paths, limit)
        with patch('apps.native.music_core.inspect_batch', side_effect=replace):
            with self.assertRaisesRegex(ValueError, 'changed-folder'):
                inspect_folder(folder)
        self.assertTrue((old/'a.wav').exists())

    def test_same_size_edit_and_legacy_fingerprint_compatibility(self):
        a = self.audio(self.root/'a.wav')
        row = inspect_track(a)
        self.library.add([row])
        track = self.library.rows()[0]['id']
        self.library.db.execute('UPDATE tracks SET identity=? WHERE id=?', (row['identity'].rsplit(':',1)[0], track))
        self.assertEqual(self.library.source(track)[0], str(a))
        self.library.add([inspect_track(a)])
        before = a.stat()
        time.sleep(.02)
        with a.open('r+b') as stream:
            stream.seek(-2, os.SEEK_END)
            stream.write(b'\1\1')
        os.utime(a, ns=(before.st_atime_ns, before.st_mtime_ns))
        self.assertNotEqual(a.stat().st_ctime_ns, before.st_ctime_ns)
        with self.assertRaisesRegex(ValueError, 'changed-file'):
            self.library.source(track)

    def test_track_replacement_after_pinning_rejected(self):
        a = self.audio(self.root/'a.wav')
        real = os.open
        def replace(path, flags, *args, **kwargs):
            fd = real(path, flags, *args, **kwargs)
            if path == a and flags & os.O_PATH:
                a.rename(a.with_suffix('.old'))
                self.audio(a)
            return fd
        with patch('apps.native.music_core.os.open', side_effect=replace):
            with self.assertRaisesRegex(ValueError, 'changed-file'):
                inspect_track(a)

    def test_stale_playlist_deletion_requires_new_confirmation(self):
        a = self.audio(self.root/'a.wav')
        self.library.add([inspect_track(a)])
        ids = [r['id'] for r in self.library.rows()]
        self.library.save_playlist('작업', ids)
        old = self.library.playlists()[0]
        other = MusicLibrary(self.path)
        self.addCleanup(other.close)
        other.update_playlist(old['id'], old['name'], old['trackIds'], '새 이름')
        with self.assertRaisesRegex(ValueError, 'conflict'):
            self.library.remove_playlist(old['id'], old['name'], old['trackIds'])
        new = self.library.playlists()[0]
        self.library.remove_playlist(new['id'], new['name'], new['trackIds'])
        self.assertEqual(other.playlists(), [])
        self.assertTrue(a.exists())

    def test_folder_normal_import_uses_original_paths(self):
        folder = self.root/'audio'
        folder.mkdir()
        a = self.audio(folder/'a.wav')
        rows, skipped = inspect_folder(folder)
        self.assertEqual((len(rows), skipped), (1,0))
        self.assertEqual(rows[0]['path'], str(a))
        self.library.add(rows)
        self.assertEqual(self.library.source(self.library.rows()[0]['id'])[0], str(a))
