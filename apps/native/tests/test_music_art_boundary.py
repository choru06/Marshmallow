# SPDX-License-Identifier: MIT
import tempfile
import unittest
import wave
from pathlib import Path
from apps.native.music_core import MusicLibrary, inspect_track


class MusicArtBoundary(unittest.TestCase):
    def test_playback_ignores_invalid_optional_artwork(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            path = root / 'clip.wav'
            with wave.open(str(path), 'wb') as audio:
                audio.setparams((1, 2, 8000, 0, 'NONE', 'not compressed'))
                audio.writeframes(b'\0\0' * 8000)
            library = MusicLibrary(root / 'private/library.sqlite3')
            try:
                library.add([inspect_track(path)])
                track = library.rows()[0]['id']
                for art, expected in ((b'valid', b'valid'), (b'', b''), (b'x' * 65537, b''),
                                      ('text', b''), (123, b''), (b'x' * 65536, b'x' * 65536)):
                    with self.subTest(kind=type(art), value_size=len(art) if isinstance(art, (str, bytes)) else None):
                        library.db.execute('UPDATE tracks SET art=? WHERE id=?', (art, track))
                        self.assertEqual(library.source(track), (str(path), expected))
                        self.assertEqual(library.db.execute('SELECT art FROM tracks WHERE id=?', (track,)).fetchone()[0], art)
                path.write_bytes(b'changed')
                with self.assertRaisesRegex(ValueError, 'changed-file'):
                    library.source(track)
            finally:
                library.close()

    def test_artwork_io_failure_does_not_block_audio_dispatch(self):
        from types import SimpleNamespace
        from unittest.mock import Mock, patch
        from apps.native.music_host import MusicHost
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            path = str(root / 'clip.wav')
            old = root / 'old.jpg'
            old.write_bytes(b'old')
            host = SimpleNamespace(_store=Mock(), _art=SimpleNamespace(name=folder), _art_path=old)
            host._store.source.return_value = (path, b'cover')
            with patch.object(Path, 'write_bytes', side_effect=OSError('disk full')):
                result = MusicHost.musicSource(host, 'track')
                self.assertTrue(result['ok'])
                self.assertEqual(result['url'].toLocalFile(), path)
                self.assertTrue(result['art'].isEmpty())
                self.assertIsNone(host._art_path)
                self.assertFalse(old.exists())
            old.write_bytes(b'old')
            host._art_path = old
            with patch.object(Path, 'unlink', side_effect=OSError('denied')):
                result = MusicHost.musicSource(host, 'track')
                self.assertTrue(result['ok'])
                self.assertFalse(result['art'].isEmpty())
                self.assertTrue(host._art_path.exists())
            host._store.source.side_effect = ValueError('changed-file')
            self.assertFalse(MusicHost.musicSource(host, 'track')['ok'])
