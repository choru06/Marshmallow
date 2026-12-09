"""Retired library connections cannot publish tracks, artwork or playlists."""
from contextlib import closing
from pathlib import Path
import tempfile
import unittest

from apps.native.music_core import MusicLibrary, fingerprint


class MusicStorageTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.root / 'private' / 'library.sqlite3'
        self.audio = self.root / 'sample.wav'
        self.audio.write_bytes(b'fixture')
        self.store = self.enterContext(closing(MusicLibrary(self.path)))
        self.seed(self.store, 'old')
        self.track = self.store.rows()[0]['id']
        self.playlist = self.store.playlists()[0]

    def seed(self, store, title):
        store.add([dict(path=str(self.audio), identity=fingerprint(self.audio.lstat()),
                        title=title, artist='', album='', duration=1000, art=b'cover')])
        store.save_playlist(title, [store.rows()[0]['id']])

    def reads(self):
        return (self.store.rows, self.store.playlists, self.store.snapshot,
                lambda: self.store.source(self.track))

    def assert_retired(self):
        p = self.playlist
        for action in self.reads() + (lambda: self.seed(self.store, 'bad'),
                lambda: self.store.remove(self.track),
                lambda: self.store.save_playlist('bad', [self.track]),
                lambda: self.store.update_playlist(p['id'], p['name'], p['trackIds'], 'bad'),
                lambda: self.store.remove_playlist(p['id'], p['name'], p['trackIds'])):
            with self.assertRaisesRegex(ValueError, 'unsafe-storage', msg=str(action)):
                action()
        self.assertFalse(self.store.db.in_transaction)

    def test_replaced_database_cannot_resume_even_after_name_restored(self):
        retired = self.path.with_name('retired.sqlite3')
        self.path.rename(retired)
        with closing(MusicLibrary(self.path)) as fresh:
            self.seed(fresh, 'new')
            self.assert_retired()
            self.assertEqual(fresh.rows()[0]['title'], 'new')
        self.path.unlink()
        retired.rename(self.path)
        self.assert_retired()
        with closing(MusicLibrary(self.path)) as fresh:
            self.assertEqual(fresh.rows()[0]['title'], 'old')
            self.assertEqual(fresh.playlists()[0]['name'], 'old')

    def test_parent_and_permissions(self):
        self.path.chmod(0o644)
        self.assert_retired()
        self.path.chmod(0o600)
        self.assert_retired()
        with closing(MusicLibrary(self.path)) as current:
            self.path.parent.rename(self.root / 'retired')
            with closing(MusicLibrary(self.path)) as fresh:
                self.seed(fresh, 'new')
                with self.assertRaisesRegex(ValueError, 'unsafe-storage'):
                    current.snapshot()
                self.assertEqual(fresh.playlists()[0]['name'], 'new')

    def test_rollback_before_commit(self):
        with self.assertRaisesRegex(ValueError, 'unsafe-storage'):
            with self.store.transaction():
                self.store.db.execute("UPDATE playlists SET name='bad'")
                self.path.chmod(0o644)
        self.assertFalse(self.store.db.in_transaction)
        self.path.chmod(0o600)
        with closing(MusicLibrary(self.path)) as fresh:
            self.assertEqual(fresh.playlists()[0]['name'], 'old')

    def test_each_read_rechecks_after_sql(self):
        for i in range(len(self.reads())):
            with self.subTest(read=i):
                self.store.close()
                self.path.chmod(0o600)
                self.store = MusicLibrary(self.path)
                self.addCleanup(self.store.close)
                def retire(sql):
                    if sql.lstrip().upper().startswith('SELECT'):
                        self.path.chmod(0o644)
                self.store.db.set_trace_callback(retire)
                with self.assertRaisesRegex(ValueError, 'unsafe-storage'):
                    self.reads()[i]()
                self.assertFalse(self.store.db.in_transaction)
                self.path.chmod(0o600)

    def test_live_snapshot_nested_transaction_and_other_connection(self):
        with self.store.transaction():
            self.assertEqual(self.store.snapshot(), (self.store.rows(), self.store.playlists()))
            self.assertTrue(self.store.db.in_transaction)
            with closing(MusicLibrary(self.path)) as other:
                self.assertEqual(other.source(self.track), (str(self.audio), b'cover'))
        with closing(MusicLibrary(self.path)) as other:
            other.update_playlist(self.playlist['id'], 'old', [self.track], 'new')
        self.assertEqual(self.store.playlists()[0]['name'], 'new')
        self.assertEqual(self.store.source(self.track), (str(self.audio), b'cover'))
