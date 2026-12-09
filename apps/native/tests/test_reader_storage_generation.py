"""Reader storage retirement is permanent; no stale rows or writes escape."""
from contextlib import closing
from pathlib import Path
import tempfile
import unittest

from apps.native.reader_core import ReaderStore

URL = 'https://example.org/feed'


def seed(store, title):
    return store.merge(URL, title, [dict(key='key', title=title, link='', body='한글', published='')])


class ReaderStorageTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.root / 'private' / 'reader.sqlite3'
        self.store = self.enterContext(closing(ReaderStore(self.path)))
        self.feed = seed(self.store, 'old')
        self.aid = self.store.articles()[0]['id']

    def reads(self):
        return (self.store.feeds, self.store.articles, self.store.article_page,
                lambda: self.store.article_page(query='한글', body_search=True),
                self.store.unread_counts, self.store.matching_unread_ids,
                lambda: self.store.detail(self.aid))

    def assert_retired(self):
        for action in self.reads() + (lambda: seed(self.store, 'bad'),
                lambda: self.store.flag(self.aid, 'starred', True),
                lambda: self.store.mark_read_batch([self.aid]),
                lambda: self.store.remove(self.feed)):
            with self.assertRaisesRegex(ValueError, 'unsafe-storage', msg=str(action)):
                action()
        self.assertFalse(self.store.db.in_transaction)

    def test_file_replacement_and_restoration(self):
        retired = self.path.with_name('retired.sqlite3')
        self.path.rename(retired)
        with closing(ReaderStore(self.path)) as fresh:
            seed(fresh, 'new')
            self.assert_retired()
            self.assertEqual(fresh.articles()[0]['title'], 'new')
        self.path.unlink()
        retired.rename(self.path)
        self.assert_retired()
        with closing(ReaderStore(self.path)) as fresh:
            self.assertEqual(fresh.articles()[0]['title'], 'old')

    def test_parent_replacement(self):
        self.path.parent.rename(self.root / 'retired')
        with closing(ReaderStore(self.path)) as fresh:
            seed(fresh, 'new')
            self.assert_retired()
            self.assertEqual(fresh.articles()[0]['title'], 'new')

    def test_permissions_and_permanent_retirement(self):
        self.path.chmod(0o644)
        self.assert_retired()
        self.path.chmod(0o600)
        self.assert_retired()

    def test_write_rollback_on_retirement_before_commit(self):
        with self.assertRaisesRegex(ValueError, 'unsafe-storage'):
            with self.store.transaction():
                self.store.db.execute('UPDATE articles SET title=?', ('bad',))
                self.path.chmod(0o644)
        self.assertFalse(self.store.db.in_transaction)
        self.path.chmod(0o600)
        self.assert_retired()
        with closing(ReaderStore(self.path)) as fresh:
            self.assertEqual(fresh.articles()[0]['title'], 'old')

    def test_each_read_checks_identity_after_query(self):
        # A trace callback changes the file during SQL execution, after the
        # initial identity check. Every materialized read must be rejected.
        for i in range(len(self.reads())):
            with self.subTest(read=i):
                self.store.close()
                self.path.chmod(0o600)
                self.store = ReaderStore(self.path)
                self.addCleanup(self.store.close)
                def retire(sql):
                    if sql.lstrip().upper().startswith(('SELECT', 'WITH')):
                        self.path.chmod(0o644)
                self.store.db.set_trace_callback(retire)
                with self.assertRaisesRegex(ValueError, 'unsafe-storage'):
                    self.reads()[i]()
                self.assertFalse(self.store.db.in_transaction)
                self.store.db.set_trace_callback(None)
                self.path.chmod(0o600)

    def test_current_store_supports_nested_read_and_other_connection(self):
        with self.store.transaction():
            self.assertEqual(self.store.feeds()[0]['title'], 'old')
            self.assertEqual(self.store.detail(self.aid)['title'], 'old')
            with closing(ReaderStore(self.path)) as other:
                self.assertEqual(other.article_page()['total'], 1)
        with closing(ReaderStore(self.path)) as other:
            seed(other, 'new')
        self.assertEqual(self.store.articles()[0]['title'], 'new')
        self.assertEqual(self.store.article_page(query='한글', body_search=True)['total'], 1)
        self.assertEqual(self.store.mark_read_batch([self.aid]), 1)
        self.assertEqual(self.store.unread_counts(), {})
