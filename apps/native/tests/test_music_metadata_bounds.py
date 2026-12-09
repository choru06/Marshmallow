"""Reject oversized track metadata before it crosses the SQLite/Python boundary."""
from pathlib import Path
import sqlite3
import tempfile
import unittest
import wave

from apps.native.music_core import MusicLibrary, inspect_track


class TrackMetadataBoundsTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.root / 'clip.wav'
        with wave.open(str(self.path), 'wb') as audio:
            audio.setparams((1, 2, 8000, 0, 'NONE', 'not compressed'))
            audio.writeframes(b'\0\0' * 8000)
        self.store = MusicLibrary(self.root / 'private' / 'music.db')
        self.addCleanup(self.store.close)
        self.row = inspect_track(self.path)
        self.store.add([self.row])
        self.track = self.store.rows()[0]['id']
        self.observed = []
        def factory(cursor, values):
            self.observed.extend(len(v) for v in values if isinstance(v, (str, bytes)))
            return sqlite3.Row(cursor, values)
        self.store.db.row_factory = factory

    def test_rows_and_snapshot_reject_oversized_metadata(self):
        for field in ('id', 'path', 'title', 'artist', 'album', 'duration'):
            for value in ('x' * 2_000_000, b'x' * 2_000_000):
                with self.subTest(field=field, kind=type(value)):
                    self.store.db.execute(f'UPDATE tracks SET {field}=?', (value,))
                    try:
                        self.observed.clear()
                        with self.assertRaisesRegex(ValueError, 'invalid-track'):
                            self.store.snapshot()
                        self.assertLessEqual(max(self.observed, default=0), 4096)
                        self.assertFalse(self.store.db.in_transaction)
                        self.assertEqual(self.store.db.execute(f'SELECT {field} FROM tracks').fetchone()[0], value)
                    finally:
                        self.store.db.execute(f'UPDATE tracks SET {field}=?',
                            (self.track if field == 'id' else self.row[field],))
        self.assertEqual(self.store.snapshot()[0][0]['id'], self.track)

    def test_playlist_ids_and_playback_fields(self):
        for field in ('path', 'identity'):
            self.store.db.execute(f'UPDATE tracks SET {field}=?', ('x' * 2_000_000,))
            try:
                self.observed.clear()
                with self.assertRaisesRegex(ValueError, 'invalid-track'):
                    self.store.source(self.track)
                self.assertLessEqual(max(self.observed, default=0), 65536)
            finally:
                self.store.db.execute(f'UPDATE tracks SET {field}=?', (self.row[field],))
        self.store.db.execute('UPDATE tracks SET id=?', ('x' * 2_000_000,))
        try:
            self.observed.clear()
            with self.assertRaisesRegex(ValueError, 'invalid-track'):
                self.store.playlists()
            self.assertLessEqual(max(self.observed, default=0), 32)
        finally:
            self.store.db.execute('UPDATE tracks SET id=?', (self.track,))
        # A legacy identity and corrupt optional artwork must still play.
        self.store.db.execute('UPDATE tracks SET identity=?,art=?',
                              (self.row['identity'].rsplit(':', 1)[0], b'x' * 2_000_000))
        self.assertEqual(self.store.source(self.track), (str(self.path), b''))
        self.assertTrue(self.store.rows()[0]['hasArt'])

    def test_maximum_utf8_metadata_and_legacy_id(self):
        title = '😀' * 256
        path = '/' + 'x' * 4095
        self.store.db.execute('UPDATE tracks SET id=?,path=?,title=?,artist=?,album=?',
                              ('id', path, title, title, title))
        row = self.store.rows()[0]
        self.assertEqual((row['id'], row['path'], row['title'], row['artist'], row['album']),
                         ('id', path, title, title, title))
        self.assertEqual(self.store.playlists(), [])
