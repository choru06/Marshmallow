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
