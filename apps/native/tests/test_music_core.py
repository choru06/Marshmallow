import tempfile
import unittest
import wave
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from PIL import Image
from mutagen.wave import WAVE
from mutagen.id3 import TIT2, TPE1, TALB, APIC
from apps.native.music_core import MusicLibrary, inspect_track, inspect_batch, thumbnail


class MusicTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.path = self.root / 'private/library.sqlite3'
        self.library = MusicLibrary(self.path)
        self.addCleanup(self.library.close)

    def audio(self, name='clip.wav', tagged=True):
        path = self.root / name
        with wave.open(str(path), 'wb') as audio:
            audio.setparams((1, 2, 8000, 0, 'NONE', 'not compressed'))
            audio.writeframes(b'\0\0' * 8000)
        if tagged:
            media = WAVE(path)
            media.add_tags()
            media.tags.add(TIT2(encoding=3, text=['작업 음악']))
            media.tags.add(TPE1(encoding=3, text=['Artist']))
            media.tags.add(TALB(encoding=3, text=['Album']))
            art = BytesIO()
            Image.new('RGB', (300, 200), 'red').save(art, 'PNG')
            media.tags.add(APIC(encoding=3, mime='image/png', type=3, desc='', data=art.getvalue()))
            media.save()
        return path

    def test_metadata_and_embedded_art(self):
        row = inspect_track(self.audio())
        self.assertEqual((row['title'], row['artist'], row['album'], row['duration']), ('작업 음악', 'Artist', 'Album', 1000))
        with Image.open(BytesIO(row['art'])) as art:
            self.assertEqual(art.size, (256, 171))
        self.assertEqual(inspect_track(self.audio('plain.wav', False))['title'], 'plain')

    def test_reopen_and_refresh_preserves_id(self):
        path = self.audio()
        self.library.add([inspect_track(path)])
        row = self.library.rows()[0]
        other = MusicLibrary(self.path)
        self.addCleanup(other.close)
        self.assertEqual(other.rows(), [row])
        other.add([inspect_track(path)])
        self.assertEqual(other.rows()[0]['id'], row['id'])
        self.assertEqual(other.source(row['id'])[0], str(path))
        other.remove(row['id'])
        self.assertEqual(self.library.rows(), [])
        self.assertTrue(path.exists())

    def test_replaced_file_and_symlink(self):
        path = self.audio()
        self.library.add([inspect_track(path)])
        track = self.library.rows()[0]['id']
        path.write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'changed-file'):
            self.library.source(track)
        link = self.root / 'link.wav'
        link.symlink_to(path)
        with self.assertRaises(ValueError):
            inspect_track(link)
        self.assertEqual(thumbnail(b'broken'), b'')

    def test_batch_partial_failure_and_atomic_limit(self):
        a, b = self.audio('a.wav'), self.audio('b.wav')
        rows, skipped = inspect_batch([a, b, self.root / 'missing.wav', a])
        self.assertEqual((len(rows), skipped), (2, 1))
        with patch('apps.native.music_core.MAX_TRACKS', 1):
            with self.assertRaisesRegex(ValueError, 'library-limit'):
                self.library.add(rows)
        self.assertEqual(self.library.rows(), [])
