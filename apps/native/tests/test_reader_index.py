"""Reader schema migration and index contracts, using real SQLite files."""
from contextlib import closing, contextmanager
import hashlib
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from apps.native import reader_core as reader

URL = 'https://example.org/feed'
FEED = hashlib.sha256(URL.encode()).hexdigest()


def item(i):
    return dict(key=str(i), title=f'Article {i}', link='', body='한글', published='')


class ReaderIndexTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'private/reader.sqlite3'

    def legacy(self):
        self.path.parent.mkdir(mode=0o700)
        with closing(sqlite3.connect(self.path)) as db:
            for schema in reader.SCHEMAS.values():
                db.execute(schema)
            db.execute('PRAGMA user_version=1')
            db.execute('INSERT INTO feeds VALUES (?,?,?)', (FEED, URL, 'Feed'))
            for i in range(200):
                aid = hashlib.sha256((FEED + str(i)).encode()).hexdigest()
                db.execute('INSERT INTO articles VALUES (?,?,?,?,?,?,?,?,?)',
                           (aid, FEED, f'Article {i}', '', '한글', '', i % 3, i % 2, int(i == 0)))
            db.commit()
            old = db.execute('SELECT * FROM articles ORDER BY id').fetchall()
        self.path.chmod(0o600)
        return old

    def test_migration_keeps_rows_and_stable_page_order(self):
        old = self.legacy()
        with closing(reader.ReaderStore(self.path)) as store:
            self.assertEqual(store.db.execute('PRAGMA user_version').fetchone()[0], 2)
            self.assertEqual([tuple(row) for row in store.db.execute('SELECT * FROM articles ORDER BY id')], old)
            for oldest in (False, True):
                expected = sorted(old, key=lambda row: (row[6] if oldest else -row[6], row[0]))
                ids = []
                for offset in (0, 100):
                    page = store.article_page(FEED, oldest=oldest, offset=offset)
                    self.assertEqual(page['total'], 200)
                    ids.extend(row['id'] for row in page['rows'])
                self.assertEqual(ids, [row[0] for row in expected])
            self.assertEqual(store.db.execute('PRAGMA integrity_check').fetchone()[0], 'ok')
            self.assertEqual(store.db.execute('PRAGMA foreign_key_check').fetchall(), [])
            with store.transaction():
                with closing(reader.ReaderStore(self.path)) as other:
                    self.assertEqual(other.article_page()['total'], 200)

    def test_unexpected_object_and_index_definition_are_rejected(self):
        self.legacy()
        with closing(sqlite3.connect(self.path)) as db:
            db.execute('CREATE TABLE sqliteXunexpected(x)')
            db.commit()
        with self.assertRaisesRegex(ValueError, 'unsupported-schema'):
            reader.ReaderStore(self.path)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0], 1)
            db.execute('DROP TABLE sqliteXunexpected')
            db.commit()
        with closing(reader.ReaderStore(self.path)) as store:
            store.db.execute('DROP INDEX articles_seen')
            store.db.execute('CREATE INDEX articles_seen ON articles(title)')
        with self.assertRaisesRegex(ValueError, 'unsupported-schema'):
            reader.ReaderStore(self.path)

    def test_migration_is_atomic_on_failure(self):
        old = self.legacy()
        with patch.dict(reader.INDEXES, {'articles_seen': 'invalid SQL'}):
            with self.assertRaises(sqlite3.Error):
                reader.ReaderStore(self.path)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0], 1)
            self.assertEqual(db.execute('SELECT * FROM articles ORDER BY id').fetchall(), old)
            self.assertEqual(db.execute("SELECT name FROM sqlite_master WHERE name='articles_feed_seen'").fetchall(), [])

    def test_concurrent_migration_rechecks_schema(self):
        self.legacy()
        path = self.path

        class InterleavedStore(reader.ReaderStore):
            @contextmanager
            def transaction(self, *, write=True):
                with super().transaction(write=write):
                    yield
                if not write:
                    with closing(reader.ReaderStore(path)):
                        pass

        with closing(InterleavedStore(path)) as store:
            self.assertEqual(store.article_page()['total'], 200)

    def test_pruning_preserves_starred_and_unsubscribe(self):
        with closing(reader.ReaderStore(self.path)) as store:
            feed = store.merge(URL, 'Feed', [item(i) for i in range(500)])
            aid = store.articles(feed, oldest=True)[0]['id']
            store.flag(aid, 'starred', True)
            store.merge(URL, 'Feed', [item(i) for i in range(500, 700)], existing=True)
            self.assertEqual(store.article_page(feed)['total'], 500)
            self.assertEqual(store.detail(aid)['starred'], 1)
            store.remove(feed)
            self.assertEqual(store.article_page()['total'], 0)

    def test_partial_index_tracks_read_flags_and_counts(self):
        with closing(reader.ReaderStore(self.path)) as store:
            first = store.merge(URL, 'Feed', [item(i) for i in range(200)])
            second = store.merge(URL + '/other', 'Other', [item(i) for i in range(20)])
            ids = [row['id'] for row in store.article_page(first, mode='unread')['rows']]
            self.assertEqual(store.mark_read_batch(ids), 100)
            self.assertEqual(store.unread_counts(), {first: 100, second: 20})
            self.assertEqual(store.article_page(mode='unread')['total'], 120)
            store.flag(ids[0], 'unread', True)
            self.assertEqual(store.unread_counts(), {first: 101, second: 20})
            self.assertEqual(store.article_page(first, mode='unread')['total'], 101)
