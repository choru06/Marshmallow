"""Feed metadata and unread counts must come from one SQLite snapshot."""
from contextlib import closing
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from apps.native.reader_core import ReaderStore, MAX_FEEDS

FIRST = 'https://example.org/first'
SECOND = 'https://example.org/second'
THIRD = 'https://example.org/third'


def article(key):
    return dict(key=key, title=key, link='', body='', published='')


class FeedSnapshotTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / 'private/reader.sqlite3'
        self.store = ReaderStore(self.path)
        self.addCleanup(self.store.close)
        self.store.db.execute('PRAGMA journal_mode=WAL')
        self.a = self.store.merge(FIRST, 'B', [article('a'), article('b')])
        self.b = self.store.merge(SECOND, 'A', [])
        self.store.flag(self.store.articles(self.a)[0]['id'], 'unread', False)

    def test_single_statement_and_zero_unread(self):
        trace = []
        self.store.db.set_trace_callback(trace.append)
        try:
            self.assertEqual(self.store.feed_snapshot(), [
                dict(id=self.b, title='A', unread=0), dict(id=self.a, title='B', unread=1)])
        finally:
            self.store.db.set_trace_callback(None)
        self.assertEqual(len(trace), 1)
        self.assertTrue(trace[0].startswith('SELECT f.id,f.title'))

    def test_writer_between_rows_keeps_one_snapshot(self):
        with closing(ReaderStore(self.path)) as writer:
            def interleave(sql, args=()):
                self.store._storage.check()
                cursor = self.store.db.execute(sql, args)
                first = cursor.fetchone()
                aid = writer.articles(self.a, mode='unread')[0]['id']
                writer.flag(aid, 'unread', False)
                new = writer.merge(THIRD, 'C', [article('c')])
                self.assertTrue(new)
                rows = [first, *cursor.fetchall()]
                self.store._storage.check()
                return rows

            with patch.object(self.store, '_read_rows', side_effect=interleave):
                self.assertEqual(self.store.feed_snapshot(), [
                    dict(id=self.b, title='A', unread=0), dict(id=self.a, title='B', unread=1)])
            new = writer.feeds()[-1]['id']
            self.assertEqual(self.store.feed_snapshot(), [
                dict(id=self.b, title='A', unread=0), dict(id=self.a, title='B', unread=0),
                dict(id=new, title='C', unread=1)])
